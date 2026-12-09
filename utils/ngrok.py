import logging
import os
from pathlib import Path

import requests
from pyngrok import conf, ngrok

from config.settings import settings

logger = logging.getLogger(__name__)

# Prefer the local ngrok.exe in the project root when present
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_LOCAL_NGROK = _PROJECT_ROOT / ("ngrok.exe" if os.name == "nt" else "ngrok")


def _existing_public_url() -> str | None:
    """Reuse a tunnel if ngrok is already running (e.g. started in another terminal)."""
    try:
        resp = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=2)
        if resp.status_code != 200:
            return None
        tunnels = resp.json().get("tunnels") or []
        for tunnel in tunnels:
            url = tunnel.get("public_url") or ""
            if url.startswith("https://"):
                return url.rstrip("/")
        for tunnel in tunnels:
            url = tunnel.get("public_url") or ""
            if url.startswith("http://"):
                return url.replace("http://", "https://", 1).rstrip("/")
    except requests.RequestException:
        return None
    return None


def start_ngrok_tunnel() -> str | None:
    """Start ngrok tunnel (or reuse an existing one) and return the public HTTPS URL."""
    existing = _existing_public_url()
    if existing:
        logger.info("Reusing existing ngrok tunnel: %s", existing)
        logger.info("Vonage Inbound webhook: %s/webhook", existing)
        logger.info("Vonage Status webhook:  %s/webhook/status", existing)
        logger.info("Vonage Voice Answer URL: %s/voice/answer", existing)
        logger.info("Vonage Voice Event URL:  %s/voice/event", existing)
        return existing

    if not settings.NGROK_AUTHTOKEN:
        logger.info("NGROK_AUTHTOKEN not set — skipping tunnel")
        return None

    conf.get_default().auth_token = settings.NGROK_AUTHTOKEN
    if _LOCAL_NGROK.is_file():
        conf.get_default().ngrok_path = str(_LOCAL_NGROK)
        logger.info("Using local ngrok binary: %s", _LOCAL_NGROK)

    try:
        options: dict = {"addr": settings.PORT}
        if settings.NGROK_DOMAIN:
            options["domain"] = settings.NGROK_DOMAIN

        tunnel = ngrok.connect(**options)
        public_url = tunnel.public_url
        if public_url.startswith("http://"):
            public_url = public_url.replace("http://", "https://", 1)

        logger.info("ngrok tunnel active: %s", public_url)
        logger.info("Vonage Inbound webhook: %s/webhook", public_url)
        logger.info("Vonage Status webhook:  %s/webhook/status", public_url)
        logger.info("Vonage Voice Answer URL: %s/voice/answer", public_url)
        logger.info("Vonage Voice Event URL:  %s/voice/event", public_url)
        return public_url
    except Exception as exc:
        logger.warning(
            "ngrok not started (%s). Run manually in a separate terminal: .\\ngrok.exe http %s",
            exc,
            settings.PORT,
        )
        return None
