"""Bot konfiguratsiyasi va muhit o'zgaruvchilari."""

from dataclasses import dataclass
import os
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()


CATEGORIES: tuple[str, ...] = (
    "Oziq-ovqat",
    "Transport",
    "Uy-joy va kommunal",
    "Kiyim-kechak",
    "Sog'liq",
    "Ko'ngilochar",
    "Ta'lim",
    "Aloqa va internet",
    "Sovg'a va xayriya",
    "Boshqa",
)

CATEGORY_EMOJI: dict[str, str] = {
    "Oziq-ovqat": "🍔",
    "Transport": "🚕",
    "Uy-joy va kommunal": "🏠",
    "Kiyim-kechak": "👕",
    "Sog'liq": "💊",
    "Ko'ngilochar": "🎬",
    "Ta'lim": "📚",
    "Aloqa va internet": "📱",
    "Sovg'a va xayriya": "🎁",
    "Boshqa": "📦",
}


@dataclass(frozen=True)
class Settings:
    """Ilova sozlamalari."""

    bot_token: str
    gemini_api_key: str
    gemini_model: str
    timezone: ZoneInfo
    db_path: str
    database_url: str
    webhook_base_url: str
    port: int
    keep_awake: bool


def load_settings() -> Settings:
    """Muhit o'zgaruvchilaridan sozlamalarni yuklaydi va tekshiradi."""
    bot_token = os.getenv("BOT_TOKEN", "").strip()
    gemini_api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not bot_token:
        raise ValueError("BOT_TOKEN muhit o'zgaruvchisi topilmadi (.env faylini tekshiring).")
    if not gemini_api_key:
        raise ValueError("GEMINI_API_KEY muhit o'zgaruvchisi topilmadi (.env faylini tekshiring).")

    gemini_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    tz_name = os.getenv("TIMEZONE", "Asia/Tashkent").strip() or "Asia/Tashkent"
    db_path = os.getenv("DB_PATH", "hamyon.db").strip() or "hamyon.db"

    database_url = os.getenv("DATABASE_URL", "").strip()
    # RENDER_EXTERNAL_URL ni Render o'zi beradi. Kompyuterda bo'sh -> polling rejimi.
    webhook_base_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if webhook_base_url and not database_url:
        raise ValueError(
            "Render'da DATABASE_URL shart: SQLite fayli har qayta ishga tushganda o'chib ketadi."
        )

    return Settings(
        bot_token=bot_token,
        gemini_api_key=gemini_api_key,
        gemini_model=gemini_model,
        timezone=ZoneInfo(tz_name),
        db_path=db_path,
        database_url=database_url,
        webhook_base_url=webhook_base_url,
        port=int(os.getenv("PORT", "10000")),
        # Yoqilsa oyiga ~744 bepul soat ketadi (750 soat hamma servisga umumiy)
        keep_awake=os.getenv("KEEP_AWAKE", "").strip().lower() in ("1", "true", "yes"),
    )
