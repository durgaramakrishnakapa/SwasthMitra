from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=True)

    APP_NAME: str = "SwasthMitra"
    HOST: str = "0.0.0.0"
    PORT: int = 5000
    DEBUG: bool = False

    VONAGE_API_KEY: str = ""
    VONAGE_API_SECRET: str = ""
    VONAGE_APPLICATION_ID: str = ""
    VONAGE_PRIVATE_KEY: str = ""
    VONAGE_PRIVATE_KEY_PATH: str = "private.key"
    VONAGE_WHATSAPP_NUMBER: str = "14157386102"
    VONAGE_VOICE_NUMBER: str = ""
    VONAGE_MESSAGES_URL: str = "https://messages-sandbox.nexmo.com/v1/messages"
    EMERGENCY_CONTACT_NUMBER: str = ""

    # Free demo voice (Twilio trial) — Vonage 123456789 is rejected by CLI rules
    VOICE_PROVIDER: str = "twilio"
    TWILIO_ACCOUNT_SID: str = ""
    TWILIO_AUTH_TOKEN: str = ""
    TWILIO_VOICE_NUMBER: str = ""

    # Primary key (also first in fallback order). Prefer GEMINI_API_KEYS for a list.
    GEMINI_API_KEY: str = ""
    # Comma-separated keys — tried sequentially on failure
    GEMINI_API_KEYS: str = ""
    GEMINI_MODEL: str = "gemini-3.1-flash-lite"
    GROQ_API_KEY: str = ""

    TAVILY_API_KEY: str = ""
    SERPER_API_KEY: str = ""

    CLOUDFLARE_ACCOUNT_ID: str = ""
    CLOUDFLARE_API_TOKEN: str = ""
    CLOUDFLARE_MODEL: str = "@cf/black-forest-labs/flux-1-schnell"

    NGROK_AUTHTOKEN: str = ""
    NGROK_DOMAIN: str = ""

    MAX_HISTORY_TURNS: int = 16
    CHAT_HISTORY_FILE: str = "data/chat_histories.json"
    PROFILE_FILE: str = "data/user_profiles.json"
    IMAGE_DIR: str = "generated_images"
    # Chatbot reply language: en / english  OR  sw / swahili / kiswahili
    DEFAULT_LANGUAGE: str = "en"
    SUPPORTED_LANGUAGES: list[str] = ["en", "sw"]

    @property
    def vonage_configured(self) -> bool:
        has_key = bool(self.VONAGE_PRIVATE_KEY or self.VONAGE_PRIVATE_KEY_PATH)
        return bool(self.VONAGE_APPLICATION_ID and has_key and self.VONAGE_WHATSAPP_NUMBER)

    @property
    def cloudflare_configured(self) -> bool:
        return bool(self.CLOUDFLARE_ACCOUNT_ID and self.CLOUDFLARE_API_TOKEN)


settings = Settings()


def validate_settings() -> None:
    from services.gemini_keys import gemini_api_keys

    if not gemini_api_keys():
        raise ValueError("GEMINI_API_KEY or GEMINI_API_KEYS is required")
