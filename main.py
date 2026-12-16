import argparse
import asyncio
import logging
import sqlite3
from contextlib import asynccontextmanager
from html import escape
from string import Template

import uvicorn
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api import make_router
from bot import Bot
from database import Database
from max_client import MaxClient, MaxError
from settings import ROOT, Content, Settings

log = logging.getLogger("conference")


def create_app(settings, content=None, transport=None):
    content = content or Content(settings)
    path = settings.data_dir / ("demo.sqlite3" if settings.demo else "conference.sqlite3")
    db = Database(path)

    @asynccontextmanager
    async def lifespan(app):
        db.initialize()
        if settings.demo:
            yield
            return
        client = MaxClient(settings, transport)
        app.state.bot = Bot(db, client, content.welcome)
        worker = asyncio.create_task(app.state.bot.work())
        try:
            yield
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            await client.close()

    index_template = Template((ROOT / "static" / "index.html").read_text(encoding="utf-8"))
    index_html = index_template.substitute(
        project=escape(content.event["project"]),
        splash_title=escape(content.event["splash_title"]),
        city=escape(content.event["city"]),
    )
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.db = db
    app.include_router(make_router(settings, content, db))

    @app.middleware("http")
    async def response_headers(request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            log.error("Не удалось обработать запрос.")
            response = JSONResponse({"detail": "Временная ошибка сервера. Повторите попытку."}, status_code=503)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self' https://st.max.ru; style-src 'self'; "
            "img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'self' https://max.ru https://*.max.ru"
        )
        if not settings.demo:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if request.url.path.startswith("/api/") or request.url.path in {"/", "/health", "/webhook"}:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, error):
        return JSONResponse({"detail": "Проверьте данные запроса."}, status_code=422)

    @app.get("/health")
    def health():
        try:
            with db.connect() as connection:
                connection.execute("SELECT 1 FROM profiles LIMIT 1").fetchone()
        except sqlite3.Error:
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    @app.get("/")
    def index():
        return HTMLResponse(index_html)

    for directory in ("css", "js", "images"):
        app.mount(f"/static/{directory}", StaticFiles(directory=ROOT / "static" / directory), name=directory)
    return app


async def configure_max(settings, remove):
    client = MaxClient(settings)
    try:
        await client.configure(settings, remove)
    finally:
        await client.close()


def main():
    parser = argparse.ArgumentParser(description="Совещание 2027 — Транснефть-Балтика")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--configure-max", action="store_true", help="Подключить webhook и команды MAX")
    group.add_argument("--remove-webhook", action="store_true", help="Отключить webhook для WEBAPP_URL")
    group.add_argument("--sync-profile", metavar="PARTICIPANT_ID", help="Обновить профиль из справочника")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    try:
        settings = Settings.load()
        content = Content(settings)
        if args.configure_max or args.remove_webhook:
            if settings.demo:
                raise ValueError("Команды MAX доступны после настройки токена и отключения DEMO_MODE")
            asyncio.run(configure_max(settings, args.remove_webhook))
            print("Webhook отключён." if args.remove_webhook else "Команды настроены, webhook подключён.")
        elif args.sync_profile:
            person = content.participants.get(args.sync_profile)
            if not person:
                raise ValueError("Участник не найден в справочнике")
            db = Database(settings.data_dir / ("demo.sqlite3" if settings.demo else "conference.sqlite3"))
            db.initialize()
            with db.connect() as connection:
                updated = connection.execute("""
                    UPDATE profiles SET last_name=:last_name, first_name=:first_name, patronymic=:patronymic,
                                        position=:position, organization_id=:organization_id
                    WHERE participant_id=:id
                """, person)
                if not updated.rowcount:
                    raise ValueError("У участника ещё нет профиля")
            print("Профиль обновлён.")
        else:
            uvicorn.run(create_app(settings, content), host="0.0.0.0", port=settings.port, access_log=False)
    except MaxError as error:
        parser.exit(1, f"MAX Bot API недоступен или отклонил операцию. HTTP: {error.status or 'нет ответа'}. См. README.\n")
    except (ValueError, OSError, sqlite3.Error):
        # Exception text from external inputs can contain private values.
        parser.exit(1, "Не удалось запустить операцию. Проверьте переменные, JSON и доступ к SQLite по README.\n")


if __name__ == "__main__":
    main()
