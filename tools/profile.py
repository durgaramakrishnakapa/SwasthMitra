import logging

from langchain_core.tools import tool

from services.memory import MemoryService

logger = logging.getLogger(__name__)
_memory = MemoryService()


@tool
def save_patient_profile(
    user_id: str = "unknown",
    name: str = "",
    location: str = "",
    symptoms: str = "",
) -> str:
    """Save patient profile details ONLY when you are confident from conversation.
    Call this when the user clearly shares their real name, city/location, or ongoing symptoms.
    Do NOT guess. Do NOT save symptom words as a name (e.g. never save Suffering/Pain/Fever as name).
    Only fill fields you newly learned; leave others empty."""
    fields = {}
    if name.strip():
        fields["name"] = name.strip().title()
    if location.strip():
        fields["location"] = location.strip().title()
    if symptoms.strip():
        fields["symptoms"] = symptoms.strip()[:300]

    if not fields:
        return "Nothing to save."

    _memory.update_profile(user_id, **fields)
    logger.info("Profile saved for %s: %s", user_id, fields)
    saved = ", ".join(f"{k}={v}" for k, v in fields.items())
    return f"Saved patient profile: {saved}"
