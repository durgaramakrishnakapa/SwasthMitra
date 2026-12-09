"""Outbound voice via Twilio Voice trial.

Trial Create Call: To + Url (+ From from Try out Voice).
NEVER use ngrok for the call Url — Twilio often cannot fetch ngrok-free
("An application error has occurred" / "could not reach your server").

Custom speech is hosted on Twilio's Twimlets echo (public, always reachable).
Fallback: official trial TTS template URL.
"""

from __future__ import annotations

import logging
import re
import time
from urllib.parse import quote
from xml.sax.saxutils import escape

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from config.settings import settings

logger = logging.getLogger(__name__)

_TRIAL_TTS_URL = "https://webhooks.twilio.com/v1/Voice/Template/voice_text_to_speech"


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def _e164(number: str) -> str:
    number = (number or "").strip()
    if number.startswith("+"):
        return number
    return f"+{_digits(number)}"


def _http_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=0.8,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["POST", "GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def _twimlets_say_url(text: str) -> str:
    """Host <Say> TwiML on twimlets.com so Twilio does not need our ngrok."""
    spoken = escape(" ".join((text or "").split())[:1200])
    twiml = f"<Response><Say voice=\"alice\">{spoken}</Say></Response>"
    return f"https://twimlets.com/echo?Twiml={quote(twiml)}"


# Kept for /voice/twilio-say route compatibility (tests / optional)
_SAY_CACHE: dict[str, tuple[float, str]] = {}
_SAY_TTL_SEC = 600


def store_say_text(text: str) -> str:
    import uuid

    key = uuid.uuid4().hex[:16]
    _SAY_CACHE[key] = (time.time(), " ".join((text or "").split())[:3500])
    return key


def get_say_text(key: str) -> str | None:
    item = _SAY_CACHE.get(key or "")
    if not item:
        return None
    ts, text = item
    if time.time() - ts > _SAY_TTL_SEC:
        _SAY_CACHE.pop(key, None)
        return None
    return text


def build_say_twiml(text: str) -> str:
    spoken = escape(" ".join((text or "").split())[:3500])
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<Response><Say voice="alice">{spoken}</Say></Response>'
    )


def make_voice_call(to_number: str, text: str) -> dict:
    provider = (settings.VOICE_PROVIDER or "twilio").strip().lower()
    if provider == "vonage":
        from services.vonage_client import make_vonage_voice_call

        return make_vonage_voice_call(to_number, text)
    return make_twilio_voice_call(to_number, text)


def make_twilio_voice_call(to_number: str, text: str) -> dict:
    """Create Call with To + From + Url only. Url is Twimlets (custom) or trial template."""
    sid = settings.TWILIO_ACCOUNT_SID.strip()
    token = settings.TWILIO_AUTH_TOKEN.strip()
    from_number = (settings.TWILIO_VOICE_NUMBER or "").strip()

    if not sid or not token:
        raise RuntimeError("Set TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN in .env")

    to_e164 = _e164(to_number)
    if not _digits(to_number):
        raise RuntimeError("EMERGENCY_CONTACT_NUMBER is invalid")

    api = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Calls.json"
    spoken = " ".join((text or "").split())[:1200]

    # 1) Twimlets = custom Swasth Mitra speech, no ngrok
    # 2) Official trial template = always works
    urls = [_twimlets_say_url(spoken), _TRIAL_TTS_URL]

    session = _http_session()
    last_error = ""

    for say_url in urls:
        data: dict[str, str] = {"To": to_e164, "Url": say_url}
        if from_number:
            data["From"] = _e164(from_number)

        for attempt in range(1, 4):
            try:
                kind = "twimlets-custom" if "twimlets.com" in say_url else "trial-template"
                logger.info(
                    "Twilio call attempt %s TO %s FROM %s via %s",
                    attempt,
                    to_e164,
                    data.get("From", "(auto)"),
                    kind,
                )
                response = session.post(api, data=data, auth=(sid, token), timeout=25)
                if response.status_code < 400:
                    body = response.json()
                    logger.info(
                        "Twilio call OK sid=%s status=%s from=%s via %s",
                        body.get("sid"),
                        body.get("status"),
                        body.get("from"),
                        kind,
                    )
                    return body
                last_error = f"{response.status_code}: {response.text[:500]}"
                logger.warning("Twilio rejected (%s): %s", kind, last_error)
                if response.status_code in (400, 401, 403, 404):
                    break
            except (requests.ConnectionError, requests.Timeout, ConnectionResetError) as exc:
                last_error = str(exc)
                logger.warning("Twilio network error attempt %s: %s", attempt, exc)
                time.sleep(0.6 * attempt)

    raise RuntimeError(f"Twilio voice failed — {last_error}")
