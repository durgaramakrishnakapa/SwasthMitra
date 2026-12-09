import logging
import os

from flask import Flask, jsonify, request, send_from_directory

from api.whatsapp_webhook import WhatsAppWebhookAPI
from config.settings import settings, validate_settings
from graph import SwasthMitraGraph
from utils.ngrok import start_ngrok_tunnel

# Clean terminal: only show our app / agent logs by default
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
for noisy in ("httpx", "httpcore", "werkzeug", "pyngrok", "urllib3", "google"):
    logging.getLogger(noisy).setLevel(logging.WARNING)

logger = logging.getLogger("swasthmitra")

validate_settings()

app = Flask(__name__)
graph = SwasthMitraGraph()
whatsapp = WhatsAppWebhookAPI(graph)

os.makedirs(settings.IMAGE_DIR, exist_ok=True)


@app.route("/webhook", methods=["GET"])
def verify():
    return whatsapp.verify_webhook(request)


@app.route("/webhook", methods=["POST"])
def webhook():
    try:
        return whatsapp.handle_message(request)
    except Exception as exc:
        logger.exception("Webhook failed: %s", exc)
        return jsonify({"status": "error", "message": str(exc)}), 500


@app.route("/webhook/status", methods=["POST"])
def webhook_status():
    return whatsapp.handle_status(request)


# ~1 minute spoken scripts for Twilio <Say> (kept server-side — URL length limits)
_TWILIO_SAY_PRESETS = {
    "machine_learning": (
        "Hello. This is Swasth Mitra with a short lesson on machine learning. "
        "Machine learning is a field of artificial intelligence where computers learn patterns from data, "
        "instead of following only fixed hand-written rules. "
        "There are three common types. "
        "First, supervised learning, where we train a model with labeled examples, "
        "like teaching it which messages are spam and which are not. "
        "Second, unsupervised learning, where the model finds structure on its own, "
        "such as grouping similar customers without predefined labels. "
        "Third, reinforcement learning, where an agent learns by trying actions and receiving rewards, "
        "similar to how we learn from practice and feedback. "
        "A typical workflow looks like this. Collect clean data. Split it into training and test sets. "
        "Choose a model such as linear regression, decision trees, or neural networks. "
        "Train the model by adjusting its parameters to reduce error. "
        "Then evaluate it on unseen data using metrics like accuracy, precision, recall, or F one score. "
        "Finally, deploy the model carefully, and keep monitoring it, because real-world data can drift over time. "
        "Remember: more data helps, but good features and careful evaluation matter even more. "
        "That concludes this one-minute introduction to machine learning. Thank you for listening. Goodbye."
    ),
}


@app.route("/voice/twilio-say", methods=["GET", "POST"])
def voice_twilio_say():
    """TwiML for Twilio outbound calls (prefer ?key= from server cache)."""
    from xml.sax.saxutils import escape

    from services.voice_call import get_say_text

    preset = (request.values.get("preset") or "").strip().lower()
    key = (request.values.get("key") or "").strip()
    text = (
        get_say_text(key)
        or _TWILIO_SAY_PRESETS.get(preset)
        or request.values.get("text")
    )
    if not text:
        text = "Hello. This is Swasth Mitra, your health companion. Thank you."
    text = " ".join(text.split())[:4000]
    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Say voice="alice">{escape(text)}</Say></Response>'
    )
    return twiml, 200, {"Content-Type": "application/xml"}


@app.route("/voice/answer", methods=["GET", "POST"])
def voice_answer():
    from services.vonage_client import emergency_talk_ncco

    return jsonify(emergency_talk_ncco())


@app.route("/voice/event", methods=["GET", "POST"])
def voice_event():
    return jsonify({"status": "ok"})


@app.route("/health", methods=["GET"])
def health():
    return jsonify({
        "status": "healthy",
        "service": settings.APP_NAME,
        "model": settings.GEMINI_MODEL,
        "vonage": settings.vonage_configured,
        "voice_from": settings.TWILIO_VOICE_NUMBER or settings.VONAGE_VOICE_NUMBER or "",
    })


@app.route("/generated/<path:filename>")
def serve_image(filename):
    return send_from_directory(settings.IMAGE_DIR, filename)


@app.route("/chat", methods=["POST"])
def local_chat():
    data = request.get_json(force=True)
    message = data.get("message", "")
    user_id = data.get("user_id", "local-test-user")
    if not message:
        return jsonify({"error": "message required"}), 400

    result = graph.run(user_input=message, user_id=user_id)
    return jsonify({
        "reply": result["reply"],
        "image_url": result.get("generated_image_url", ""),
    })


if __name__ == "__main__":
    logger.info("Starting %s on %s:%s", settings.APP_NAME, settings.HOST, settings.PORT)
    public_url = start_ngrok_tunnel()
    if public_url:
        logger.info("Inbound:  %s/webhook", public_url)
        logger.info("Status:   %s/webhook/status", public_url)
        logger.info("Voice:    %s/voice/answer | %s/voice/event", public_url, public_url)
    app.run(host=settings.HOST, port=settings.PORT, debug=settings.DEBUG, use_reloader=False)
