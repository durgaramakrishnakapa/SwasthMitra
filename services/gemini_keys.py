"""Sequential Gemini API key fallback — try next key immediately on failure."""

from __future__ import annotations

import logging
from typing import Any, Callable, TypeVar

from config.settings import settings

logger = logging.getLogger(__name__)

T = TypeVar("T")


def gemini_api_keys() -> list[str]:
    """Ordered list of Gemini keys from GEMINI_API_KEYS / GEMINI_API_KEY."""
    raw = (getattr(settings, "GEMINI_API_KEYS", "") or "").strip()
    keys: list[str] = []
    if raw:
        keys.extend(k.strip() for k in raw.replace("\n", ",").split(",") if k.strip())
    primary = (settings.GEMINI_API_KEY or "").strip()
    if primary and primary not in keys:
        keys.insert(0, primary)
    # de-dupe preserve order
    seen: set[str] = set()
    out: list[str] = []
    for k in keys:
        if k not in seen:
            seen.add(k)
            out.append(k)
    return out


def call_with_gemini_fallback(fn: Callable[[str], T], *, action: str = "Gemini call") -> T:
    """Run fn(api_key) for each key until one succeeds."""
    keys = gemini_api_keys()
    if not keys:
        raise RuntimeError("No Gemini API keys configured (GEMINI_API_KEY / GEMINI_API_KEYS)")

    last_exc: Exception | None = None
    for i, key in enumerate(keys, start=1):
        try:
            return fn(key)
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "%s failed on key %s/%s (...%s): %s — trying next",
                action,
                i,
                len(keys),
                key[-6:],
                exc,
            )
    assert last_exc is not None
    raise last_exc
