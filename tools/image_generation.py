import base64
import logging
import os
import re
import time

import google.generativeai as genai
import requests
from langchain_core.tools import tool

from config.settings import settings
from services.gemini_keys import call_with_gemini_fallback

logger = logging.getLogger(__name__)


def _gemini_caption(prompt: str) -> str:
    def _once(api_key: str) -> str:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(settings.GEMINI_MODEL)
        return model.generate_content(prompt).text.strip()

    return call_with_gemini_fallback(_once, action="Image caption")


def _public_base_url() -> str:
    try:
        resp = requests.get("http://127.0.0.1:4040/api/tunnels", timeout=3)
        if resp.status_code == 200:
            for tunnel in resp.json().get("tunnels", []):
                if tunnel.get("proto") == "https":
                    return tunnel["public_url"].rstrip("/")
            tunnels = resp.json().get("tunnels", [])
            if tunnels:
                return tunnels[0]["public_url"].rstrip("/")
    except requests.RequestException:
        pass
    return f"http://localhost:{settings.PORT}"


def _strip_stars(text: str) -> str:
    return re.sub(r"\*+", "", text or "").strip()


@tool
def generate_health_image(prompt: str, user_id: str = "user") -> str:
    """Generate a health visual (diet food plate, meal plan image, exercise diagram, infographic).
    Call for diet plans / food visuals so the user receives an actual image with a short caption."""
    if not settings.cloudflare_configured:
        return (
            "Image generation requires CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN. "
            "Please add them to your .env file."
        )

    os.makedirs(settings.IMAGE_DIR, exist_ok=True)
    health_prompt = (
        "Photorealistic healthy food plate / educational health visual, "
        "clean bright lighting, appetizing real foods clearly arranged, "
        "no text overlay, no watermark, professional nutrition photo: "
        f"{prompt}"
    )

    try:
        url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{settings.CLOUDFLARE_ACCOUNT_ID}/ai/run/{settings.CLOUDFLARE_MODEL}"
        )
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {settings.CLOUDFLARE_API_TOKEN}",
                "Content-Type": "application/json",
            },
            json={"prompt": health_prompt},
            timeout=90,
        )
        response.raise_for_status()
        payload = response.json()

        if not payload.get("success"):
            errors = payload.get("errors") or payload
            raise RuntimeError(f"Cloudflare AI error: {errors}")

        image_b64 = (payload.get("result") or {}).get("image")
        if not image_b64:
            raise RuntimeError("Cloudflare AI returned no image data")

        safe_id = "".join(c for c in user_id if c.isalnum())[:20] or "user"
        filename = f"{safe_id}_{int(time.time())}.png"
        filepath = os.path.join(settings.IMAGE_DIR, filename)
        with open(filepath, "wb") as f:
            f.write(base64.b64decode(image_b64))

        image_url = f"{_public_base_url()}/generated/{filename}"

        caption_prompt = (
            f"Write a short WhatsApp caption for a health food image about: {prompt}.\n"
            "Rules: max 5 lines, use • bullets, highlight key foods with CAPS, "
            "1-2 emojis (🥗 💡), NEVER use asterisks * anywhere. "
            "Do NOT include any URL or link. Do NOT say you are an AI."
        )
        caption = _strip_stars(_gemini_caption(caption_prompt))

        return f"IMAGE_URL:{image_url}\n\n{caption}"
    except Exception as exc:
        logger.error("Image generation failed: %s", exc)
        return f"Sorry, I couldn't generate the image: {exc}"
