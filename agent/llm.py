import logging
from typing import Any

from langchain_google_genai import ChatGoogleGenerativeAI

from config.settings import settings
from services.gemini_keys import call_with_gemini_fallback, gemini_api_keys

logger = logging.getLogger(__name__)


class GeminiFallbackLLM:
    """LangChain-compatible wrapper: on invoke failure, retry with the next Gemini key."""

    def __init__(self, tools: list | None = None) -> None:
        self._tools = tools or []

    def bind_tools(self, tools: list) -> "GeminiFallbackLLM":
        return GeminiFallbackLLM(tools=list(tools))

    def _build(self, api_key: str) -> Any:
        llm = ChatGoogleGenerativeAI(
            model=settings.GEMINI_MODEL,
            google_api_key=api_key,
            temperature=0.35,
            convert_system_message_to_human=True,
        )
        if self._tools:
            return llm.bind_tools(self._tools)
        return llm

    def invoke(self, messages: Any, **kwargs: Any) -> Any:
        def _once(api_key: str) -> Any:
            return self._build(api_key).invoke(messages, **kwargs)

        return call_with_gemini_fallback(_once, action="Agent LLM")


def get_llm() -> GeminiFallbackLLM:
    keys = gemini_api_keys()
    logger.info("Gemini LLM ready with %s API key(s) (sequential fallback)", len(keys))
    return GeminiFallbackLLM()
