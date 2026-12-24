"""PostgreSQL ombori (Render'da ishlaganda). Interfeysi db.Database bilan bir xil."""

from datetime import datetime
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import asyncpg

from db import Database, ExpenseRecord, PeriodSummary, build_summary

_COLUMNS = "id, user_id, amount, currency, category, description, source, created_at, created_ts"

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL,
    amount DOUBLE PRECISION NOT NULL,
    currency TEXT NOT NULL DEFAULT 'UZS',
    category TEXT NOT NULL,
    description TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'text',
    created_at TEXT NOT NULL,
    created_ts BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_expenses_user_ts ON expenses (user_id, created_ts);
CREATE INDEX IF NOT EXISTS idx_expenses_user_cat_ts ON expenses (user_id, category, created_ts);
"""


def clean_dsn(url: str) -> str:
    """asyncpg tushunmaydigan channel_binding parametrini olib tashlaydi (Neon qo'shib beradi)."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "channel_binding"]
    return urlunsplit(parts._replace(query=urlencode(query)))


class PostgresDatabase(Database):
    """Asinxron PostgreSQL xarajatlar ombori."""

    def __init__(self, database_url: str) -> None:
        self._dsn = clean_dsn(database_url)
        self._pool: asyncpg.Pool | None = None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError("Avval init_db() chaqirilishi kerak.")
        return self._pool

    async def init_db(self) -> None:
        # Neon 5 daqiqa bo'sh turganda uxlaydi: ulanishlarni undan oldin yopamiz.
        # statement_cache_size=0 — pooler (pgbouncer) bilan moslik uchun.
        self._pool = await asyncpg.create_pool(
            self._dsn,
            min_size=0,
            max_size=5,
            max_inactive_connection_lifetime=120,
            statement_cache_size=0,
            timeout=30,
            command_timeout=30,
        )
        await self._pool.execute(SCHEMA)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    async def add_expenses(
        self,
        user_id: int,
        items: Iterable[tuple[float, str, str, str]],
        source: str,
        tz: ZoneInfo,
        now: datetime | None = None,
    ) -> list[ExpenseRecord]:
        current = now.astimezone(tz) if now else datetime.now(tz)
        created_at = current.isoformat(timespec="seconds")
        created_ts = int(current.timestamp())

        records: list[ExpenseRecord] = []
        async with self.pool.acquire() as conn, conn.transaction():
            for amount, currency, category, description in items:
                row = await conn.fetchrow(
                    f"""
                    INSERT INTO expenses (
                        user_id, amount, currency, category, description,
                        source, created_at, created_ts
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7, $8)
                    RETURNING {_COLUMNS}
                    """,
                    user_id, float(amount), currency, category, description,
                    source, created_at, created_ts,
                )
                records.append(ExpenseRecord(**dict(row)))
        return records

    async def get_summary(self, user_id: int, start_ts: int, end_ts: int) -> PeriodSummary:
        rows = await self.pool.fetch(
            """
            SELECT category, currency, SUM(amount) AS total, COUNT(*) AS cnt
            FROM expenses
            WHERE user_id = $1 AND created_ts >= $2 AND created_ts < $3
            GROUP BY category, currency
            ORDER BY total DESC
            """,
            user_id, start_ts, end_ts,
        )
        return build_summary(rows)

    async def get_recent_expenses(self, user_id: int, limit: int = 10) -> list[ExpenseRecord]:
        rows = await self.pool.fetch(
            f"""
            SELECT {_COLUMNS} FROM expenses
            WHERE user_id = $1
            ORDER BY created_ts DESC, id DESC
            LIMIT $2
            """,
            user_id, limit,
        )
        return [ExpenseRecord(**dict(r)) for r in rows]

    async def delete_last_expense(self, user_id: int) -> ExpenseRecord | None:
        row = await self.pool.fetchrow(
            f"""
            DELETE FROM expenses WHERE id = (
                SELECT id FROM expenses WHERE user_id = $1
                ORDER BY created_ts DESC, id DESC LIMIT 1
            )
            RETURNING {_COLUMNS}
            """,
            user_id,
        )
        return ExpenseRecord(**dict(row)) if row else None

    async def delete_expense_by_id(self, user_id: int, expense_id: int) -> bool:
        if expense_id > 2**63 - 1:
            return False
        deleted = await self.pool.fetchval(
            "DELETE FROM expenses WHERE id = $1 AND user_id = $2 RETURNING id",
            expense_id, user_id,
        )
        return deleted is not None
