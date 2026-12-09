from tools.search import web_health_search, search_hospitals
from tools.emergency import trigger_emergency_alert, call_family_contact
from tools.media_analysis import analyze_medical_media
from tools.image_generation import generate_health_image
from tools.profile import save_patient_profile

ALL_TOOLS = [
    web_health_search,
    search_hospitals,
    call_family_contact,
    trigger_emergency_alert,
    analyze_medical_media,
    generate_health_image,
    save_patient_profile,
]

__all__ = ["ALL_TOOLS"]
