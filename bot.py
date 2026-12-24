"""Hamyon Bot — asosiy ishga tushirish fayli.

Kompyuterda: polling + SQLite. Render'da: webhook + PostgreSQL.
"""

import asyncio
import hashlib
import logging
import signal

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import ClientSession, ClientTimeout, web

from ai_parser import ExpenseAIParser
from config import Settings, load_settings
from db import Database
from handlers import router

logger = logging.getLogger(__name__)

WEBHOOK_PATH = "/webhook"
PING_INTERVAL_SECONDS = 10 * 60  # Render bepul servisni 15 daqiqa trafiksiz qolsa uxlatadi


def create_database(settings: Settings) -> Database:
    if settings.database_url:
        from db_postgres import PostgresDatabase

        return PostgresDatabase(settings.database_url)
    return Database(settings.db_path)


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


async def keep_awake(url: str) -> None:
    """Servis uxlab qolmasligi uchun o'zining ochiq manziliga so'rov yuborib turadi."""
    async with ClientSession(timeout=ClientTimeout(total=30)) as session:
        while True:
            await asyncio.sleep(PING_INTERVAL_SECONDS)
            try:
                async with session.get(url) as response:
                    await response.read()
            except Exception as exc:
                logger.warning("Ping xatosi: %s", exc)


def build_web_app(bot: Bot, dp: Dispatcher, settings: Settings) -> web.Application:
    # Telegram'dan boshqa hech kim soxta xabar yubora olmasligi uchun maxfiy kalit
    secret = hashlib.sha256(f"webhook:{settings.bot_token}".encode()).hexdigest()

    async def on_startup() -> None:
        await bot.set_webhook(
            url=f"{settings.webhook_base_url}{WEBHOOK_PATH}",
            secret_token=secret,
            allowed_updates=dp.resolve_used_update_types(),
        )
        logger.info("Webhook o'rnatildi: %s", settings.webhook_base_url)

    dp.startup.register(on_startup)

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)
    SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=secret).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)

    if settings.keep_awake:

        async def ping_context(_: web.Application):
            task = asyncio.create_task(keep_awake(f"{settings.webhook_base_url}/health"))
            yield
            task.cancel()

        app.cleanup_ctx.append(ping_context)
    return app


async def serve(app: web.Application, port: int) -> None:
    """Render SIGTERM yuborguncha ishlaydi, keyin toza to'xtaydi."""
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows
            pass

    runner = web.AppRunner(app)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
        await stop.wait()
    finally:
        await runner.cleanup()


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    settings = load_settings()
    db = create_database(settings)
    await db.init_db()

    parser = ExpenseAIParser(
        api_key=settings.gemini_api_key,
        model=settings.gemini_model,
    )

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    # Dependency injection: handlerlarga db, parser, tz uzatiladi
    dp = Dispatcher(db=db, parser=parser, tz=settings.timezone)
    dp.include_router(router)

    try:
        if settings.webhook_base_url:
            app = build_web_app(bot, dp, settings)
            await serve(app, settings.port)
        else:
            await dp.start_polling(bot)
    finally:
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
