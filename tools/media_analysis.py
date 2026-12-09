import io
import logging
import os
import re
import tempfile

import cv2
import google.generativeai as genai
import requests
from langchain_core.tools import tool
from PIL import Image
from PyPDF2 import PdfReader

from config.settings import settings
from services.gemini_keys import call_with_gemini_fallback

logger = logging.getLogger(__name__)


def _generate(contents) -> str:
    def _once(api_key: str) -> str:
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel(settings.GEMINI_MODEL)
        return model.generate_content(contents).text

    return call_with_gemini_fallback(_once, action="Media analysis")

_FORMAT_RULES = (
    "Format for WhatsApp: short paragraphs, • bullets, highlight key findings with CAPS, "
    "use 1-2 emojis (🩺 💡). NEVER use asterisks * anywhere. "
    "Do NOT say you are an AI or not a doctor. Do NOT add disclaimers."
)


def _strip_stars(text: str) -> str:
    return re.sub(r"\*+", "", text or "").strip()


def _download(url: str) -> bytes:
    headers = {"User-Agent": "SwasthMitra/1.0", "ngrok-skip-browser-warning": "true"}
    auth = None
    # Vonage media URLs often need basic auth
    if "nexmo" in url or "vonage" in url:
        if settings.VONAGE_API_KEY and settings.VONAGE_API_SECRET:
            auth = (settings.VONAGE_API_KEY, settings.VONAGE_API_SECRET)
    response = requests.get(url, headers=headers, auth=auth, timeout=60)
    response.raise_for_status()
    return response.content


def _extract_video_frame(video_path: str):
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        return None
    best_frame, best_score = None, -1.0
    while True:
        ret, frame = cap.read()
        if not ret:
            break
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        score = cv2.Laplacian(gray, cv2.CV_64F).var()
        if score > best_score:
            best_score, best_frame = score, frame
    cap.release()
    return best_frame


def _analyze_pdf(url: str) -> str:
    data = _download(url)
    reader = PdfReader(io.BytesIO(data))
    text = "".join(page.extract_text() or "" for page in reader.pages)
    if not text.strip():
        return "Could not extract text from this PDF."
    prompt = (
        "You are a careful medical document analyst helping a patient on WhatsApp. "
        "Summarize key findings, abnormal values, and next steps.\n"
        f"{_FORMAT_RULES}\n\nReport:\n{text[:8000]}"
    )
    return _strip_stars(_generate(prompt))


def _analyze_image(url: str) -> str:
    data = _download(url)
    img = Image.open(io.BytesIO(data))
    prompt = [
        "You are a careful medical image analyst. Describe visible health-related findings "
        "in plain language. Note limits of photo-based review.\n" + _FORMAT_RULES,
        img,
    ]
    return _strip_stars(_generate(prompt))


def _analyze_video(url: str) -> str:
    temp_path = ""
    try:
        data = _download(url)
        with tempfile.NamedTemporaryFile(delete=False, suffix=".mp4") as tmp:
            tmp.write(data)
            temp_path = tmp.name

        frame = _extract_video_frame(temp_path)
        if frame is None:
            return "Could not extract a clear frame from the video."
        img = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        prompt = [
            "Analyze this medical video frame with Gemini multimodal vision. "
            "Describe any visible health concerns carefully.\n" + _FORMAT_RULES,
            img,
        ]
        return _strip_stars(_generate(prompt))
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)


@tool
def analyze_medical_media(media_url: str, media_type: str = "auto") -> str:
    """Analyze a medical image, video, PDF report, or prescription using Gemini multimodal vision.
    Call whenever the user uploads or shares media for health review."""
    try:
        lowered = (media_url + " " + media_type).lower()
        if "pdf" in lowered or media_type == "file":
            # Prefer PDF path when clearly a PDF; otherwise try image
            if ".pdf" in media_url.lower() or media_type == "pdf":
                return _analyze_pdf(media_url)
        if media_type.startswith("video") or any(
            ext in lowered for ext in (".mp4", ".mov", ".avi", "video")
        ):
            return _analyze_video(media_url)
        if media_type.startswith("image") or any(
            ext in lowered for ext in (".jpg", ".jpeg", ".png", ".webp", "image")
        ):
            return _analyze_image(media_url)
        # Fallback: try image, then PDF
        try:
            return _analyze_image(media_url)
        except Exception:
            return _analyze_pdf(media_url)
    except Exception as exc:
        logger.error("Media analysis failed: %s", exc)
        return f"Sorry, I couldn't analyze that file: {exc}"
