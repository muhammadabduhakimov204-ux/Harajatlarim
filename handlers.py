"""Aiogram xabar va callback handlerlari."""

from datetime import datetime
import html
import io
import logging
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from ai_parser import ExpenseAIParser
from config import CATEGORY_EMOJI
from db import Database, ExpenseRecord, PeriodSummary, get_period_bounds
from keyboards import (
    BTN_DAILY,
    BTN_HELP,
    BTN_MONTHLY,
    BTN_RECENT,
    BTN_WEEKLY,
    BTN_YEARLY,
    main_menu_keyboard,
    report_period_keyboard,
    undo_last_keyboard,
)

logger = logging.getLogger(__name__)

router = Router()


def format_amount(amount: float) -> str:
    """Summani o'qishga qulay ko'rinishga keltiradi (masalan, 45 000)."""
    if amount.is_integer():
        return f"{int(amount):,}".replace(",", " ")
    return f"{amount:,.2f}".replace(",", " ")


def format_saved_expenses(records: list[ExpenseRecord], transcript: str | None = None) -> str:
    """Saqlangan xarajatlar uchun javob matnini tuzadi."""
    lines: list[str] = []
    if transcript:
        lines.append(f"🎙 <i>\"{html.escape(transcript)}\"</i>\n")

    lines.append("✅ <b>Saqlandi:</b>")
    for rec in records:
        emoji = CATEGORY_EMOJI.get(rec.category, "📦")
        desc = html.escape(rec.description)
        cat = html.escape(rec.category)
        lines.append(
            f"• {emoji} <b>{format_amount(rec.amount)} {html.escape(rec.currency)}</b> "
            f"— {desc} <i>({cat})</i>"
        )
    return "\n".join(lines)


def format_period_report(label: str, summary: PeriodSummary) -> str:
    """Davr bo'yicha hisobot matnini tuzadi."""
    if summary.total_count == 0:
        return (
            f"📊 <b>{html.escape(label)}</b>\n\n"
            "Bu davrda hali xarajatlar kiritilmagan."
        )

    lines: list[str] = [f"📊 <b>{html.escape(label)}</b>\n"]

    # Umumiy summa(lar)
    for currency, total in summary.totals_by_currency.items():
        lines.append(f"💰 Jami: <b>{format_amount(total)} {html.escape(currency)}</b>")
    lines.append(f"🧾 Xarajatlar soni: <b>{summary.total_count} ta</b>\n")

    lines.append("<b>Kategoriyalar bo'yicha:</b>")
    for item in summary.categories:
        emoji = CATEGORY_EMOJI.get(item.category, "📦")
        cur_total = summary.totals_by_currency.get(item.currency, 0.0)
        pct = (item.total / cur_total * 100) if cur_total > 0 else 0.0
        lines.append(
            f"{emoji} {html.escape(item.category)}: "
            f"<b>{format_amount(item.total)} {html.escape(item.currency)}</b> "
            f"({pct:.1f}%, {item.count} ta)"
        )
    return "\n".join(lines)


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    """Boshlang'ich salomlashuv."""
    await message.answer(
        "👋 <b>Hamyon Botga xush kelibsiz!</b>\n\n"
        "Menga har kuni xarajatlaringizni <b>matn</b> yoki <b>ovozli xabar</b> orqali yuboring.\n"
        "Masalan:\n"
        "• <i>\"Tushlikka 45 ming so'm\"</i>\n"
        "• <i>\"Taksiga 20000, non va sutga 18 ming sarfladim\"</i>\n"
        "• Yoki shunchaki mikrofonni bosib ovozli xabar yuboring 🎙\n\n"
        "Hisobotlarni ko'rish uchun pastdagi tugmalardan foydalaning.",
        reply_markup=main_menu_keyboard(),
    )


@router.message(Command("help"))
@router.message(F.text == BTN_HELP)
async def cmd_help(message: Message) -> None:
    """Yordam xabari."""
    await message.answer(
        "ℹ️ <b>Qanday foydalanish kerak?</b>\n\n"
        "1. <b>Xarajat qo'shish:</b> oddiy matn yoki ovozli xabar yuboring. "
        "Bitta xabarda bir nechta xarajat aytishingiz ham mumkin.\n"
        "2. <b>Hisobotlar:</b> /daily (kunlik), /weekly (haftalik), "
        "/monthly (oylik), /yearly (yillik) yoki menyu tugmalari.\n"
        "3. <b>Oxirgi xarajatlar:</b> /recent\n"
        "4. <b>Xarajatni o'chirish:</b> /del &lt;id&gt; (ID ni /recent orqali ko'rasiz).",
        reply_markup=main_menu_keyboard(),
    )


async def _send_report(message: Message, db: Database, tz: ZoneInfo, period: str) -> None:
    if not message.from_user:
        return
    start_ts, end_ts, label = get_period_bounds(period, tz)
    summary = await db.get_summary(message.from_user.id, start_ts, end_ts)
    await message.answer(
        format_period_report(label, summary),
        reply_markup=report_period_keyboard(period),
    )


@router.message(Command("daily"))
@router.message(F.text == BTN_DAILY)
async def cmd_daily(message: Message, db: Database, tz: ZoneInfo) -> None:
    await _send_report(message, db, tz, "daily")


@router.message(Command("weekly"))
@router.message(F.text == BTN_WEEKLY)
async def cmd_weekly(message: Message, db: Database, tz: ZoneInfo) -> None:
    await _send_report(message, db, tz, "weekly")


@router.message(Command("monthly"))
@router.message(F.text == BTN_MONTHLY)
async def cmd_monthly(message: Message, db: Database, tz: ZoneInfo) -> None:
    await _send_report(message, db, tz, "monthly")


@router.message(Command("yearly"))
@router.message(F.text == BTN_YEARLY)
async def cmd_yearly(message: Message, db: Database, tz: ZoneInfo) -> None:
    await _send_report(message, db, tz, "yearly")


@router.callback_query(F.data.startswith("report:"))
async def cb_switch_report(callback: CallbackQuery, db: Database, tz: ZoneInfo) -> None:
    """Hisobot xabaridagi davr tugmalarini almashtiradi."""
    if not callback.data or not callback.message or not callback.from_user:
        return
    period = callback.data.split(":", 1)[1]
    if period not in ("daily", "weekly", "monthly", "yearly"):
        await callback.answer("Noma'lum davr.")
        return

    start_ts, end_ts, label = get_period_bounds(period, tz)
    summary = await db.get_summary(callback.from_user.id, start_ts, end_ts)
    text = format_period_report(label, summary)
    try:
        await callback.message.edit_text(text, reply_markup=report_period_keyboard(period))
    except TelegramBadRequest as exc:
        if "message is not modified" not in str(exc):
            raise
    await callback.answer()


@router.message(Command("recent"))
@router.message(F.text == BTN_RECENT)
async def cmd_recent(message: Message, db: Database, tz: ZoneInfo) -> None:
    """Oxirgi 10 ta xarajatni ko'rsatadi."""
    if not message.from_user:
        return
    records = await db.get_recent_expenses(message.from_user.id, limit=10)
    if not records:
        await message.answer("Hali birorta ham xarajat kiritilmagan.")
        return

    lines = ["🧾 <b>Oxirgi 10 ta xarajat:</b>\n"]
    for rec in records:
        emoji = CATEGORY_EMOJI.get(rec.category, "📦")
        dt = datetime.fromtimestamp(rec.created_ts, tz=tz).strftime("%d.%m %H:%M")
        lines.append(
            f"<code>#{rec.id}</code> [{dt}] {emoji} "
            f"<b>{format_amount(rec.amount)} {html.escape(rec.currency)}</b> — "
            f"{html.escape(rec.description)} <i>({html.escape(rec.category)})</i>"
        )
    lines.append("\nO'chirish uchun: <code>/del ID</code>")
    await message.answer("\n".join(lines))


@router.message(Command("del"))
async def cmd_delete(message: Message, command: CommandObject, db: Database) -> None:
    """ID bo'yicha xarajatni o'chiradi."""
    if not message.from_user:
        return
    arg = (command.args or "").strip().lstrip("#")
    if not arg.isdigit():
        await message.answer("Foydalanish: <code>/del 12</code> (ID raqamini /recent dan ko'ring).")
        return

    deleted = await db.delete_expense_by_id(message.from_user.id, int(arg))
    if deleted:
        await message.answer(f"🗑 <code>#{arg}</code> raqamli xarajat o'chirildi.")
    else:
        await message.answer(f"❌ <code>#{arg}</code> raqamli xarajat topilmadi.")


@router.callback_query(F.data == "undo_last")
async def cb_undo_last(callback: CallbackQuery, db: Database) -> None:
    """Oxirgi kiritilgan xarajatni o'chiradi."""
    if not callback.from_user or not callback.message:
        return
    removed = await db.delete_last_expense(callback.from_user.id)
    if removed is None:
        await callback.answer("O'chirish uchun xarajat topilmadi.", show_alert=True)
        return

    await callback.message.edit_text(
        f"🗑 O'chirildi: <b>{format_amount(removed.amount)} {html.escape(removed.currency)}</b> "
        f"— {html.escape(removed.description)}"
    )
    await callback.answer("Oxirgi xarajat o'chirildi")


@router.message(F.voice)
async def handle_voice(
    message: Message,
    db: Database,
    parser: ExpenseAIParser,
    tz: ZoneInfo,
) -> None:
    """Ovozli xabarni Gemini orqali tahlil qilib saqlaydi."""
    if not message.from_user or not message.voice or not message.bot:
        return

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    buffer = io.BytesIO()
    await message.bot.download(message.voice, destination=buffer)
    audio_bytes = buffer.getvalue()
    mime_type = message.voice.mime_type or "audio/ogg"

    try:
        result = await parser.parse_voice(audio_bytes, mime_type=mime_type)
    except Exception:
        logger.exception("Gemini ovozli xabarni tahlil qilishda xatolik")
        await message.answer("⚠️ Ovozli xabarni tahlil qilishda xatolik yuz berdi. Qayta urinib ko'ring.")
        return

    if not result.expenses:
        transcript_note = (
            f"\n🎙 <i>\"{html.escape(result.transcript)}\"</i>" if result.transcript else ""
        )
        await message.answer(
            f"🤔 Ovozli xabarda xarajat summasi topilmadi.{transcript_note}\n"
            "Masalan: <i>\"Bugun tushlikka 45 ming so'm sarfladim\"</i>."
        )
        return

    records = await db.add_expenses(
        user_id=message.from_user.id,
        items=[(e.amount, e.currency, e.category, e.description) for e in result.expenses],
        source="voice",
        tz=tz,
    )
    await message.answer(
        format_saved_expenses(records, transcript=result.transcript),
        reply_markup=undo_last_keyboard(),
    )


@router.message(F.text & ~F.text.startswith("/"))
async def handle_text_expense(
    message: Message,
    db: Database,
    parser: ExpenseAIParser,
    tz: ZoneInfo,
) -> None:
    """Matnli xabardan xarajatni ajratib saqlaydi."""
    if not message.from_user or not message.text or not message.bot:
        return

    await message.bot.send_chat_action(message.chat.id, ChatAction.TYPING)

    try:
        result = await parser.parse_text(message.text)
    except Exception:
        logger.exception("Gemini matnni tahlil qilishda xatolik")
        await message.answer("⚠️ Xabarni tahlil qilishda xatolik yuz berdi. Qayta urinib ko'ring.")
        return

    if not result.expenses:
        await message.answer(
            "🤔 Bu xabardan xarajat summasini topa olmadim.\n"
            "Masalan: <i>\"Taksiga 20 ming\"</i> yoki <i>\"Kofe 25000\"</i> deb yozing."
        )
        return

    records = await db.add_expenses(
        user_id=message.from_user.id,
        items=[(e.amount, e.currency, e.category, e.description) for e in result.expenses],
        source="text",
        tz=tz,
    )
    await message.answer(
        format_saved_expenses(records),
        reply_markup=undo_last_keyboard(),
    )
