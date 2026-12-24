"""SQLite ma'lumotlar bazasi bilan ishlash (asinxron)."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import aiosqlite


@dataclass(frozen=True)
class ExpenseRecord:
    """Bitta xarajat yozuvi."""

    id: int
    user_id: int
    amount: float
    currency: str
    category: str
    description: str
    source: str
    created_at: str
    created_ts: int


@dataclass(frozen=True)
class CategoryTotal:
    """Kategoriya bo'yicha jamlanma."""

    category: str
    currency: str
    total: float
    count: int


@dataclass(frozen=True)
class PeriodSummary:
    """Tanlangan davr uchun xarajatlar hisoboti."""

    totals_by_currency: dict[str, float]
    categories: list[CategoryTotal]
    total_count: int


def get_period_bounds(period: str, tz: ZoneInfo, now: datetime | None = None) -> tuple[int, int, str]:
    """Davr uchun (start_ts, end_ts, sarlavha) qaytaradi.

    period: 'daily' | 'weekly' | 'monthly' | 'yearly'
    """
    current = now.astimezone(tz) if now else datetime.now(tz)
    start_of_today = current.replace(hour=0, minute=0, second=0, microsecond=0)

    if period == "daily":
        start = start_of_today
        end = start + timedelta(days=1)
        label = f"Bugungi ({start.strftime('%d.%m.%Y')})"
    elif period == "weekly":
        # Dushanbadan yakshanbagacha (ISO hafta)
        start = start_of_today - timedelta(days=start_of_today.weekday())
        end = start + timedelta(days=7)
        end_display = end - timedelta(days=1)
        label = f"Haftalik ({start.strftime('%d.%m')} – {end_display.strftime('%d.%m.%Y')})"
    elif period == "monthly":
        start = start_of_today.replace(day=1)
        if start.month == 12:
            end = start.replace(year=start.year + 1, month=1)
        else:
            end = start.replace(month=start.month + 1)
        label = f"Oylik ({start.strftime('%m.%Y')})"
    elif period == "yearly":
        start = start_of_today.replace(month=1, day=1)
        end = start.replace(year=start.year + 1)
        label = f"Yillik ({start.year}-yil)"
    else:
        raise ValueError(f"Noma'lum davr: {period}")

    return int(start.timestamp()), int(end.timestamp()), label


def build_summary(rows: Iterable[Any]) -> PeriodSummary:
    """SQL natijasidan (category, currency, total, cnt) hisobot tuzadi."""
    categories: list[CategoryTotal] = []
    totals_by_currency: dict[str, float] = {}
    total_count = 0

    for row in rows:
        cat_total = CategoryTotal(
            category=row["category"],
            currency=row["currency"],
            total=float(row["total"]),
            count=int(row["cnt"]),
        )
        categories.append(cat_total)
        totals_by_currency[cat_total.currency] = (
            totals_by_currency.get(cat_total.currency, 0.0) + cat_total.total
        )
        total_count += cat_total.count

    return PeriodSummary(
        totals_by_currency=totals_by_currency,
        categories=categories,
        total_count=total_count,
    )


class Database:
    """Asinxron SQLite xarajatlar ombori."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path

    async def close(self) -> None:
        """SQLite har so'rovda alohida ulanadi, yopiladigan narsa yo'q."""

    async def init_db(self) -> None:
        """Jadval va indekslarni yaratadi."""
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT 'UZS',
                    category TEXT NOT NULL,
                    description TEXT NOT NULL,
                    source TEXT NOT NULL DEFAULT 'text',
                    created_at TEXT NOT NULL,
                    created_ts INTEGER NOT NULL
                )
                """
            )
            await db.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_expenses_user_ts
                ON expenses (user_id, created_ts)
                """
            )
            await db.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_expenses_user_cat_ts
                ON expenses (user_id, category, created_ts)
                """
            )
            await db.commit()

    async def add_expenses(
        self,
        user_id: int,
        items: Iterable[tuple[float, str, str, str]],
        source: str,
        tz: ZoneInfo,
        now: datetime | None = None,
    ) -> list[ExpenseRecord]:
        """Bir yoki bir nechta xarajatni saqlaydi.

        items elementlari: (amount, currency, category, description)
        """
        current = now.astimezone(tz) if now else datetime.now(tz)
        created_at = current.isoformat(timespec="seconds")
        created_ts = int(current.timestamp())

        records: list[ExpenseRecord] = []
        async with aiosqlite.connect(self.db_path) as db:
            for amount, currency, category, description in items:
                cursor = await db.execute(
                    """
                    INSERT INTO expenses (
                        user_id, amount, currency, category, description,
                        source, created_at, created_ts
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, amount, currency, category, description, source, created_at, created_ts),
                )
                row_id = cursor.lastrowid or 0
                records.append(
                    ExpenseRecord(
                        id=row_id,
                        user_id=user_id,
                        amount=amount,
                        currency=currency,
                        category=category,
                        description=description,
                        source=source,
                        created_at=created_at,
                        created_ts=created_ts,
                    )
                )
            await db.commit()
        return records

    async def get_summary(self, user_id: int, start_ts: int, end_ts: int) -> PeriodSummary:
        """Davr bo'yicha umumiy va kategoriyalar kesimida hisobot qaytaradi."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT category, currency, SUM(amount) AS total, COUNT(*) AS cnt
                FROM expenses
                WHERE user_id = ? AND created_ts >= ? AND created_ts < ?
                GROUP BY category, currency
                ORDER BY total DESC
                """,
                (user_id, start_ts, end_ts),
            )
            rows = await cursor.fetchall()

        return build_summary(rows)

    async def get_recent_expenses(self, user_id: int, limit: int = 10) -> list[ExpenseRecord]:
        """Oxirgi kiritilgan xarajatlarni qaytaradi."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT id, user_id, amount, currency, category, description,
                       source, created_at, created_ts
                FROM expenses
                WHERE user_id = ?
                ORDER BY created_ts DESC, id DESC
                LIMIT ?
                """,
                (user_id, limit),
            )
            rows = await cursor.fetchall()

        return [
            ExpenseRecord(
                id=int(r["id"]),
                user_id=int(r["user_id"]),
                amount=float(r["amount"]),
                currency=r["currency"],
                category=r["category"],
                description=r["description"],
                source=r["source"],
                created_at=r["created_at"],
                created_ts=int(r["created_ts"]),
            )
            for r in rows
        ]

    async def delete_last_expense(self, user_id: int) -> ExpenseRecord | None:
        """Foydalanuvchining eng oxirgi xarajatini o'chiradi."""
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT id, user_id, amount, currency, category, description,
                       source, created_at, created_ts
                FROM expenses
                WHERE user_id = ?
                ORDER BY created_ts DESC, id DESC
                LIMIT 1
                """,
                (user_id,),
            )
            row = await cursor.fetchone()
            if row is None:
                return None

            record = ExpenseRecord(
                id=int(row["id"]),
                user_id=int(row["user_id"]),
                amount=float(row["amount"]),
                currency=row["currency"],
                category=row["category"],
                description=row["description"],
                source=row["source"],
                created_at=row["created_at"],
                created_ts=int(row["created_ts"]),
            )
            await db.execute("DELETE FROM expenses WHERE id = ? AND user_id = ?", (record.id, user_id))
            await db.commit()
            return record

    async def delete_expense_by_id(self, user_id: int, expense_id: int) -> bool:
        """Berilgan ID bo'yicha xarajatni o'chiradi."""
        async with aiosqlite.connect(self.db_path) as db:
            cursor = await db.execute(
                "DELETE FROM expenses WHERE id = ? AND user_id = ?",
                (expense_id, user_id),
            )
            await db.commit()
            return cursor.rowcount > 0
