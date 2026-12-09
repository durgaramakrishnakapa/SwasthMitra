import logging
import re

from langchain_core.tools import tool

from config.settings import settings
from services.voice_call import make_voice_call

logger = logging.getLogger(__name__)


def _digits(number: str) -> str:
    return re.sub(r"\D", "", number or "")


def _notify_contact(spoken: str, user_id: str, label: str) -> str:
    """PHONE CALL only to EMERGENCY_CONTACT_NUMBER (parents).

    WhatsApp replies stay with the chatting user (webhook) — never send WhatsApp
    to the parent number.
    """
    contact = settings.EMERGENCY_CONTACT_NUMBER
    if not contact:
        return (
            "No PARENT contact number is saved yet (EMERGENCY_CONTACT_NUMBER). "
            "Please set your parents' number in .env, then ask me again. 📱"
        )

    contact_digits = _digits(contact)
    try:
        result = make_voice_call(contact, spoken)
        logger.info("%s voice call OK to %s result=%s", label, contact_digits, result)
        return (
            f"✅ I placed a PHONE CALL to your parents now ({contact_digits}). "
            f"They should hear Swasth Mitra shortly. 📞🙏"
        )
    except Exception as exc:
        logger.error("%s voice call failed to %s: %s", label, contact_digits, exc)
        return (
            f"I could not complete the phone call to your parents ({exc}). "
            f"Please dial them directly at {contact}. 📱"
        )


@tool
def call_family_contact(message: str, user_id: str = "unknown") -> str:
    """Call the user's PARENTS on the saved parent number (EMERGENCY_CONTACT_NUMBER).
    ALWAYS use when user asks to call parents/mom/dad/family. Never ask for another number.
    Does NOT send WhatsApp to parents — only a phone call."""
    spoken = (
        "Hello. This is Swasth Mitra, a health assistant calling about your child. "
        f"{message} "
        "Please check on them and help them see a doctor if needed. Thank you."
    )
    return _notify_contact(spoken, user_id, "Parent notify")


@tool
def trigger_emergency_alert(reason: str, user_id: str = "unknown") -> str:
    """EMERGENCY phone call to the same saved PARENT number for life-threatening situations.
    Does NOT send WhatsApp to parents — only a phone call."""
    spoken = (
        "This is an EMERGENCY alert from Swasth Mitra. "
        f"Reason: {reason}. "
        "Please contact them immediately. If needed, call emergency services one zero eight."
    )
    return _notify_contact(spoken, user_id, "Emergency")
