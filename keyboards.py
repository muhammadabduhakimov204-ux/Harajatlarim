"""Telegram bot klaviaturalari."""

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

BTN_DAILY = "📅 Kunlik"
BTN_WEEKLY = "📆 Haftalik"
BTN_MONTHLY = "🗓 Oylik"
BTN_YEARLY = "📊 Yillik"
BTN_RECENT = "🧾 Oxirgi xarajatlar"
BTN_HELP = "❓ Yordam"


def main_menu_keyboard() -> ReplyKeyboardMarkup:
    """Asosiy menyu tugmalari."""
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_DAILY), KeyboardButton(text=BTN_WEEKLY)],
            [KeyboardButton(text=BTN_MONTHLY), KeyboardButton(text=BTN_YEARLY)],
            [KeyboardButton(text=BTN_RECENT), KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
        input_field_placeholder="Xarajat yozing yoki ovozli xabar yuboring...",
    )


def report_period_keyboard(active_period: str) -> InlineKeyboardMarkup:
    """Hisobot davrini almashtirish uchun inline tugmalar."""
    periods = [
        ("daily", "Kunlik"),
        ("weekly", "Haftalik"),
        ("monthly", "Oylik"),
        ("yearly", "Yillik"),
    ]
    buttons = [
        InlineKeyboardButton(
            text=f"• {label} •" if key == active_period else label,
            callback_data=f"report:{key}",
        )
        for key, label in periods
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons[:2], buttons[2:]])


def undo_last_keyboard() -> InlineKeyboardMarkup:
    """Oxirgi xarajatni bekor qilish tugmasi."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Oxirgisini o'chirish", callback_data="undo_last")]
        ]
    )
