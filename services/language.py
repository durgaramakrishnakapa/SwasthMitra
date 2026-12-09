import logging
import re

from deep_translator import GoogleTranslator

from config.settings import settings

logger = logging.getLogger(__name__)

_LANG_ALIASES = {
    "en": "en",
    "eng": "en",
    "english": "en",
    "sw": "sw",
    "swa": "sw",
    "swahili": "sw",
    "kiswahili": "sw",
}

_LANG_NAMES = {
    "en": "English",
    "sw": "Kiswahili",
}


def normalize_language(value: str | None) -> str:
    key = (value or "en").strip().lower()
    return _LANG_ALIASES.get(key, "en")


def language_display_name(code: str | None = None) -> str:
    return _LANG_NAMES.get(normalize_language(code or settings.DEFAULT_LANGUAGE), "English")


class LanguageService:
    """Force chatbot replies to DEFAULT_LANGUAGE from .env (en or sw / Kiswahili)."""

    def response_language(self) -> str:
        return normalize_language(settings.DEFAULT_LANGUAGE)

    def prepare_input(self, text: str) -> tuple[str, str]:
        """Keep user text as-is; always target the configured reply language."""
        return text or "", self.response_language()

    def localize_output(self, text: str, lang: str | None = None) -> str:
        """Ensure final WhatsApp reply is in the configured language only."""
        target = normalize_language(lang or self.response_language())
        if not text:
            return text
        if target == "sw":
            return self._ensure_kiswahili(text)
        return self._ensure_english(text)

    def _ensure_kiswahili(self, text: str) -> str:
        # If already largely Kiswahili / mixed, still translate for consistency
        # when the reply looks English-heavy.
        if self._looks_mostly_english(text):
            return self._translate(text, source="en", target="sw")
        # Soft pass: translate anyway so English tool scraps become Kiswahili
        return self._translate(text, source="auto", target="sw")

    def _ensure_english(self, text: str) -> str:
        if self._looks_mostly_english(text):
            return text
        return self._translate(text, source="auto", target="en")

    @staticmethod
    def _looks_mostly_english(text: str) -> bool:
        letters = re.findall(r"[A-Za-zÀ-ÿ]", text)
        if len(letters) < 12:
            return True
        # Heuristic: common English function words
        sample = f" {text.lower()} "
        hits = sum(
            1
            for w in (" the ", " and ", " you ", " your ", " with ", " please ", " today ")
            if w in sample
        )
        return hits >= 2

    @staticmethod
    def _translate(text: str, source: str, target: str) -> str:
        try:
            return GoogleTranslator(source=source, target=target).translate(text)
        except Exception as exc:
            logger.warning("Translation to %s failed: %s", target, exc)
            return text
