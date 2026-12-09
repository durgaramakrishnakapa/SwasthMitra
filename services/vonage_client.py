import logging
import time
import uuid
from pathlib import Path

import jwt
import requests

from config.settings import settings

logger = logging.getLogger(__name__)

VONAGE_VOICE_URL = "https://api.nexmo.com/v1/calls"


def _load_private_key() -> str:
    raw = (settings.VONAGE_PRIVATE_KEY or "").strip()
    if raw:
        return raw.replace("\\n", "\n")

    path = (settings.VONAGE_PRIVATE_KEY_PATH or "").strip()
    if path:
        return Path(path).read_text(encoding="utf-8")

    raise RuntimeError(
        "Vonage private key missing. Set VONAGE_PRIVATE_KEY or VONAGE_PRIVATE_KEY_PATH in .env"
    )


def create_vonage_jwt() -> str:
    """Create a short-lived JWT for Vonage Messages / Voice APIs."""
    if not settings.VONAGE_APPLICATION_ID:
        raise RuntimeError("VONAGE_APPLICATION_ID is required")

    now = int(time.time())
    payload = {
        "application_id": settings.VONAGE_APPLICATION_ID,
        "iat": now,
        "exp": now + 60 * 14,
        "jti": str(uuid.uuid4()),
    }
    return jwt.encode(payload, _load_private_key(), algorithm="RS256")


def send_whatsapp_message(payload: dict) -> None:
    token = create_vonage_jwt()
    response = requests.post(
        settings.VONAGE_MESSAGES_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        timeout=30,
    )
    if response.status_code >= 400:
        logger.error("Vonage send failed %s: %s", response.status_code, response.text)
        response.raise_for_status()


def make_voice_call(to_number: str, text: str) -> dict:
    """Backward-compatible export — routes to Twilio/Vonage via voice_call module."""
    from services.voice_call import make_voice_call as _dispatch

    return _dispatch(to_number, text)


def make_vonage_voice_call(to_number: str, text: str) -> dict:
    """Place an outbound TTS voice call via Vonage Voice API (needs real Vonage FROM number)."""
    raw_from = (settings.VONAGE_VOICE_NUMBER or "").strip()
    from_number = "".join(c for c in raw_from if c.isdigit())
    to_digits = "".join(c for c in (to_number or "") if c.isdigit())
    if not from_number or from_number == "123456789":
        raise RuntimeError(
            "Vonage rejected test CLI 123456789 (unknown CLI rules). "
            "Buy a Vonage number or set VOICE_PROVIDER=twilio for free demo calls."
        )
    if not to_digits:
        raise RuntimeError("Emergency contact number is invalid")

    token = create_vonage_jwt()
    spoken = " ".join((text or "").split())[:500]

    payload = {
        "to": [{"type": "phone", "number": to_digits}],
        "from": {"type": "phone", "number": from_number},
        "ncco": [
            {
                "action": "talk",
                "text": spoken,
                "language": "en-IN",
                "style": 0,
                "premium": False,
            }
        ],
    }
    logger.info("Placing Vonage voice call FROM %s TO %s", from_number, to_digits)
    response = requests.post(
        VONAGE_VOICE_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        timeout=30,
    )
    body = response.text
    if response.status_code >= 400:
        logger.error("Vonage voice call failed %s: %s", response.status_code, body)
        raise RuntimeError(f"Vonage voice {response.status_code}: {body[:300]}")

    data = response.json() if response.content else {}
    logger.info("Vonage voice call accepted: %s", data)
    return data


def emergency_talk_ncco(text: str | None = None) -> list[dict]:
    """NCCO returned when Vonage hits the Voice Answer URL."""
    spoken = text or (
        "This is an emergency alert from Swasth Mitra. "
        "Please contact the patient immediately. "
        "If this is a medical emergency, call your local emergency services."
    )
    return [
        {
            "action": "talk",
            "text": spoken,
            "language": "en-IN",
            "style": 0,
            "premium": False,
        }
    ]
