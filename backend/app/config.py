import os
from dotenv import load_dotenv
load_dotenv()

class Settings:
    DATABASE_URL = os.getenv("DATABASE_URL", "")
    BOT_TOKEN = os.getenv("BOT_TOKEN", "")
    BOT_USERNAME = os.getenv("BOT_USERNAME", "")
    JWT_SECRET = os.getenv("JWT_SECRET", "")
    JWT_TTL_SECONDS = int(os.getenv("JWT_TTL_SECONDS", "86400"))
    INITDATA_MAX_AGE = int(os.getenv("INITDATA_MAX_AGE_SECONDS", "86400"))
    MONETAG_ZONE_ID = os.getenv("MONETAG_ZONE_ID", "").strip()
    MONETAG_SDK_URL = os.getenv("MONETAG_SDK_URL", "").strip()
    MONETAG_POSTBACK_SECRET = os.getenv("MONETAG_POSTBACK_SECRET", "")
    CORS_ORIGINS = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]
    REQUIRED_CHANNEL = os.getenv("REQUIRED_CHANNEL", "@skadsrevenue").strip()
    ADMIN_TELEGRAM_ID = os.getenv("ADMIN_TELEGRAM_ID", "").strip()
    ADMIN_USERNAME = (os.getenv("ADMIN_USERNAME", "") or os.getenv("ADMIN_USER", "")).strip()
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
    RAZORPAYX_KEY_ID = os.getenv("RAZORPAYX_KEY_ID", "")
    RAZORPAYX_KEY_SECRET = os.getenv("RAZORPAYX_KEY_SECRET", "")
    RAZORPAYX_ACCOUNT_NUMBER = os.getenv("RAZORPAYX_ACCOUNT_NUMBER", "")
    RAZORPAYX_WEBHOOK_SECRET = os.getenv("RAZORPAYX_WEBHOOK_SECRET", "")

    @property
    def monetag_configured(self): return bool(self.MONETAG_ZONE_ID and self.MONETAG_SDK_URL)
    @property
    def razorpayx_configured(self):
        return bool(self.RAZORPAYX_KEY_ID and self.RAZORPAYX_KEY_SECRET and self.RAZORPAYX_ACCOUNT_NUMBER)

settings = Settings()
