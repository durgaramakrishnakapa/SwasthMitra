import logging
import re
import threading
import time
from collections import OrderedDict

from flask import jsonify

from config.settings import settings
from services.language import LanguageService
from services.vonage_client import send_whatsapp_message

logger = logging.getLogger(__name__)

# Prevent Vonage retries / duplicate deliveries from sending many replies
_RECENT_MSG_IDS: OrderedDict[str, float] = OrderedDict()
_RECENT_LOCK = threading.Lock()
_DEDUP_TTL_SEC = 120


def _digits(number: str) -> str:
    """Normalize to digits only (E.164 without +)."""
    return re.sub(r"\D", "", number or "")


def _strip_stars(text: str) -> str:
    if not text:
        return text
    text = re.sub(r"IMAGE_URL:\S+\s*", "", text)
    text = re.sub(r"https?://\S*generated/\S+", "", text, flags=re.IGNORECASE)
    text = re.sub(r"https?://\S*ngrok[^\s]*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"https?://\S+\.(?:png|jpg|jpeg|webp|gif)\S*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"\*(.+?)\*", r"\1", text)
    text = text.replace("*", "").replace("＊", "")
    text = re.sub(r"(?m)^\s*[\-\*•]\s*", "• ", text)
    text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
    for pat in (
        r"(?i)please remember that i am an ai[, ]*.*?(?:\n|$)",
        r"(?i)i am an ai[, ]*not a doctor.*?(?:\n|$)",
        r"(?i)i'?m an ai[, ]*not a doctor.*?(?:\n|$)",
        r"(?i)this is (?:for )?guidance only.*?(?:\n|$)",
        r"(?i)disclaimer\s*:.*?(?:\n|$)",
        r"(?i)not a substitute for (?:professional )?medical advice.*?(?:\n|$)",
    ):
        text = re.sub(pat, "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _already_seen(msg_id: str) -> bool:
    if not msg_id:
        return False
    now = time.time()
    with _RECENT_LOCK:
        expired = [k for k, ts in _RECENT_MSG_IDS.items() if now - ts > _DEDUP_TTL_SEC]
        for k in expired:
            _RECENT_MSG_IDS.pop(k, None)
        if msg_id in _RECENT_MSG_IDS:
            return True
        _RECENT_MSG_IDS[msg_id] = now
        return False


class WhatsAppWebhookAPI:
    """Handles incoming WhatsApp messages via Vonage Messages API sandbox."""

    def __init__(self, graph) -> None:
        self.graph = graph
        self.language = LanguageService()

    def verify_webhook(self, request):
        return "success"

    def handle_status(self, request):
        """Acknowledge Vonage message-status callbacks quickly (no processing)."""
        return jsonify({"status": "ok"})

    def handle_message(self, request):
        """Ack immediately, process in background — stops Vonage retries / duplicate replies."""
        try:
            data = request.get_json(silent=True) or {}

            if data.get("status") and not data.get("message_type"):
                return jsonify({"status": "ok"})

            msg_id = str(data.get("message_uuid") or "")
            if not msg_id:
                # Fallback dedupe key
                msg_id = f"{data.get('from')}:{data.get('text')}:{data.get('timestamp')}"

            if _already_seen(msg_id):
                logger.info("Skipping duplicate webhook message_uuid=%s", msg_id)
                return jsonify({"status": "duplicate"})

            from_number = _digits(str(data.get("from", ""))) or "local-user"
            message_type = (data.get("message_type") or "text").lower()

            media_url = ""
            media_type = ""
            original_msg = ""

            if message_type == "text":
                original_msg = (data.get("text") or "").strip()
            elif message_type in ("image", "file", "audio", "video"):
                media_obj = data.get(message_type) or {}
                media_url = media_obj.get("url") or ""
                media_type = message_type
                original_msg = (media_obj.get("caption") or "").strip()
                if not original_msg:
                    original_msg = f"Please analyze my medical {message_type} report."
            else:
                original_msg = (data.get("text") or "").strip()

            if not original_msg and not media_url:
                return jsonify({"status": "empty"})

            logger.info("Incoming WhatsApp from %s: %s", from_number, (original_msg or media_type)[:120])

            thread = threading.Thread(
                target=self._process_and_reply,
                args=(original_msg, from_number, media_url, media_type),
                daemon=True,
            )
            thread.start()
            return jsonify({"status": "accepted"}), 200

        except Exception as exc:
            logger.exception("Webhook error: %s", exc)
            return jsonify({"status": "error", "message": str(exc)}), 500

    def _process_and_reply(
        self,
        original_msg: str,
        from_number: str,
        media_url: str,
        media_type: str,
    ) -> None:
        try:
            prepared, lang = self.language.prepare_input(original_msg)
            result = self.graph.run(
                user_input=prepared,
                user_id=from_number,
                media_url=media_url,
                media_type=media_type,
            )
            reply = _strip_stars(self.language.localize_output(result["reply"], lang))
            image_url = result.get("generated_image_url") or self._extract_image(reply)
            reply = _strip_stars(re.sub(r"IMAGE_URL:\S+\s*", "", reply))
            logger.info(
                "Sending reply to %s (lang=%s image=%s)",
                from_number,
                lang,
                bool(image_url),
            )
            self._send(reply, from_number, image_url)
        except Exception as exc:
            logger.exception("Background processing failed: %s", exc)
            try:
                err = self.language.localize_output(
                    "Sorry, something went wrong on my side. Please send your message again. 🙏"
                )
                self._send(err, from_number, None)
            except Exception:
                pass

    def _send(self, body: str, to_number: str, media_url: str | None = None) -> None:
        body = _strip_stars(body)
        if not settings.vonage_configured:
            logger.info("[Vonage not configured] To %s: %s", to_number, body[:200])
            return

        to_digits = _digits(to_number)
        from_digits = _digits(settings.VONAGE_WHATSAPP_NUMBER)
        # Keep WhatsApp replies to ONE message to avoid spam
        max_len = 3500
        text = body[:max_len]

        try:
            if media_url:
                send_whatsapp_message(
                    {
                        "to": to_digits,
                        "from": from_digits,
                        "channel": "whatsapp",
                        "message_type": "image",
                        "image": {"url": media_url, "caption": text[:1024]},
                    }
                )
                return

            send_whatsapp_message(
                {
                    "to": to_digits,
                    "from": from_digits,
                    "channel": "whatsapp",
                    "message_type": "text",
                    "text": text,
                }
            )
        except Exception as exc:
            logger.error("Failed to send WhatsApp message: %s", exc)

    @staticmethod
    def _extract_image(text: str) -> str | None:
        match = re.search(r"IMAGE_URL:(\S+)", text or "")
        return match.group(1) if match else None
