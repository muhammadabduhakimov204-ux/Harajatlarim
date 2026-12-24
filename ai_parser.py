"""Gemini API orqali ovozli va matnli xabarlardan xarajatlarni ajratib olish."""

from dataclasses import dataclass
from typing import Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from config import CATEGORIES


class _GeminiExpenseItem(BaseModel):
    amount: float = Field(description="Xarajat summasi (masalan, '45 ming' -> 45000).")
    currency: str = Field(
        default="UZS",
        description="Valyuta kodi: UZS, USD, EUR, RUB va hokazo. Agar aytilmasa UZS.",
    )
    category: Literal[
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
    ] = Field(description="Xarajat kategoriyasi.")
    description: str = Field(description="Qisqa va tushunarli izoh (masalan, 'Tushlik', 'Taksi').")


class _GeminiExtractionResult(BaseModel):
    transcript: str = Field(
        default="",
        description="Ovozli xabar matni (transkripsiya) yoki asl matn.",
    )
    expenses: list[_GeminiExpenseItem] = Field(
        default_factory=list,
        description="Aniqlangan xarajatlar ro'yxati. Xarajat topilmasa bo'sh ro'yxat.",
    )


@dataclass(frozen=True)
class ParsedExpense:
    """Normalizatsiya qilingan xarajat."""

    amount: float
    currency: str
    category: str
    description: str


@dataclass(frozen=True)
class ParseResult:
    """Tahlil natijasi."""

    transcript: str
    expenses: list[ParsedExpense]


_SYSTEM_PROMPT = f"""Sen foydalanuvchining kundalik xarajatlarini aniqlaydigan moliyaviy yordamchisan.
Foydalanuvchi o'zbek, rus yoki ingliz tilida matn yoki ovozli xabar yuboradi.
Sening vazifang:
1. Ovozli xabar bo'lsa, uni aniq transkripsiya qil (`transcript`).
2. Xabar ichidan barcha xarajatlarni ajratib ol (`expenses`). Bitta xabarda bir nechta xarajat bo'lishi mumkin.
3. O'zbek tilidagi og'zaki sonlarni to'g'ri raqamga aylantir:
   - "45 ming" / "45k" / "45 ming so'm" -> 45000, currency="UZS"
   - "1 yarim million" / "1.5 mln" -> 1500000, currency="UZS"
   - "200 dollar" / "200$" -> 200, currency="USD"
   - Agar valyuta aytilmasa, default "UZS" deb ol.
4. Har bir xarajat uchun faqat quyidagi kategoriyalardan eng mosini tanla:
   {", ".join(CATEGORIES)}
5. Agar xabarda hech qanday xarajat haqida gap bo'lmasa, `expenses` ro'yxatini bo'sh qoldir.
"""


def normalize_currency(raw: str) -> str:
    """Valyuta nomini standart ISO kodga keltiradi."""
    val = (raw or "").strip().upper()
    if val in ("", "SO'M", "SOM", "SUM", "СУМ", "СЎМ", "UZS"):
        return "UZS"
    if val in ("$", "DOLLAR", "DOLLARS", "ДОЛЛАР", "USD"):
        return "USD"
    if val in ("€", "EURO", "EVRO", "ЕВРО", "EUR"):
        return "EUR"
    if val in ("₽", "RUB", "RUBL", "РУБЛЬ", "РУБ"):
        return "RUB"
    return val[:10]


def normalize_category(raw: str) -> str:
    """Kategoriyani ruxsat etilgan ro'yxatga moslaydi."""
    if raw in CATEGORIES:
        return raw
    return "Boshqa"


class ExpenseAIParser:
    """Gemini API yordamida matn va ovozdan xarajat ajratuvchi."""

    def __init__(self, api_key: str, model: str = "gemini-3.5-flash-lite") -> None:
        self._client = genai.Client(api_key=api_key)
        self._model = model

    async def parse_text(self, text: str) -> ParseResult:
        """Matnli xabardan xarajatlarni ajratadi."""
        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=f"Foydalanuvchi xabari: {text}",
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=_GeminiExtractionResult,
                temperature=0.1,
            ),
        )
        return self._to_parse_result(response.parsed, fallback_transcript=text)

    async def parse_voice(self, audio_bytes: bytes, mime_type: str = "audio/ogg") -> ParseResult:
        """Ovozli xabardan xarajatlarni ajratadi."""
        audio_part = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
        response = await self._client.aio.models.generate_content(
            model=self._model,
            contents=[
                audio_part,
                "Ushbu ovozli xabarni tinglab, matnini yozib ol va undagi barcha xarajatlarni ajratib ber.",
            ],
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=_GeminiExtractionResult,
                temperature=0.1,
            ),
        )
        return self._to_parse_result(response.parsed, fallback_transcript="")

    @staticmethod
    def _to_parse_result(parsed: object, fallback_transcript: str) -> ParseResult:
        if not isinstance(parsed, _GeminiExtractionResult):
            return ParseResult(transcript=fallback_transcript, expenses=[])

        items: list[ParsedExpense] = []
        for item in parsed.expenses:
            if item.amount <= 0:
                continue
            items.append(
                ParsedExpense(
                    amount=float(item.amount),
                    currency=normalize_currency(item.currency),
                    category=normalize_category(item.category),
                    description=(item.description or item.category).strip()[:120],
                )
            )
        transcript = (parsed.transcript or fallback_transcript).strip()
        return ParseResult(transcript=transcript, expenses=items)
