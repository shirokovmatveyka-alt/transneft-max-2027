import json
import os
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
MAX_API = "https://platform-api2.max.ru"
WEBHOOK_PATH = "/webhook"
UPDATE_TYPES = ["bot_started", "message_created"]


def flag(name, default=False):
    value = os.getenv(name, str(default)).lower()
    if value not in {"true", "false"}:
        raise ValueError(f"{name}: укажите true или false")
    return value == "true"


@dataclass(frozen=True)
class Settings:
    demo: bool
    token: str
    url: str
    port: int
    data_dir: Path
    config_dir: Path
    timezone: ZoneInfo
    webhook_secret: str
    invite_required: bool
    root_ca: str

    @property
    def webhook_url(self):
        return self.url + WEBHOOK_PATH

    @classmethod
    def load(cls):
        load_dotenv(ROOT / ".env")
        environment = os.getenv("APP_ENV", "development")
        if environment not in {"development", "production"}:
            raise ValueError("APP_ENV: укажите development или production")
        demo = flag("DEMO_MODE", environment == "development")
        token = os.getenv("MAX_BOT_TOKEN", "").strip()
        url = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
        secret = os.getenv("MAX_WEBHOOK_SECRET", "").strip()
        root_ca = os.getenv("MAX_ROOT_CA_PATH", "").strip()
        invite_required = flag("INVITE_REQUIRED")
        port = int(os.getenv("PORT", "8000"))
        if not 1 <= port <= 65535:
            raise ValueError("PORT должен быть от 1 до 65535")
        if demo and (environment == "production" or token or invite_required):
            raise ValueError("DEMO_MODE несовместим с production, токеном и приглашениями")
        if not demo:
            parts = urlsplit(url)
            if (parts.scheme != "https" or not parts.hostname or "." not in parts.hostname
                    or not re.fullmatch(r"[A-Za-z0-9.-]+", parts.netloc)
                    or parts.path or parts.query or parts.fragment or len(url) > 1024):
                raise ValueError("WEBAPP_URL: укажите публичный домен https:// без порта и пути")
            if not token or any(ord(char) < 33 or ord(char) > 126 for char in token):
                raise ValueError("Укажите корректный MAX_BOT_TOKEN")
            if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}", secret) or secret == token:
                raise ValueError("MAX_WEBHOOK_SECRET: отдельный секрет из 32–256 символов A–Z, a–z, 0–9, _ или -")
            if root_ca and not Path(root_ca).is_file():
                raise ValueError("Файл MAX_ROOT_CA_PATH не найден")
        try:
            timezone = ZoneInfo(os.getenv("TZ", "Europe/Moscow"))
        except ZoneInfoNotFoundError:
            raise ValueError("TZ: укажите известный часовой пояс") from None
        return cls(
            demo, token, url, port,
            ROOT / os.getenv("DATA_DIR", "./data"),
            ROOT / os.getenv("CONFIG_DIR", "./config"),
            timezone,
            secret, invite_required, root_ca,
        )


class Content:
    def __init__(self, settings):
        def read(name):
            try:
                return json.loads((settings.config_dir / f"{name}.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise ValueError(f"Проверьте доступность и формат {name}.json") from None

        self.event = read("event")
        self.welcome = read("welcome")
        self.organizations = self.index(read("organizations"))
        self.participants = self.index(read("participants"))
        self.schedule = read("schedule")
        self.invites = {}

        def require(condition):
            if not condition:
                raise ValueError("Проверьте поля и связи в JSON-файлах программы и справочников")

        try:
            arrival, start, end, departure = (
                date.fromisoformat(self.event[key]) for key in ("arrival", "start", "end", "departure")
            )
            require(arrival <= start <= end <= departure)
            for key in ("start_time", "end_time"):
                self.check_time(self.event[key])
            if start == end and self.event["start_time"] and self.event["end_time"]:
                require(self.event["start_time"] < self.event["end_time"])
            for key in ("project", "organizer", "title", "subtitle", "full_title", "city", "splash_title"):
                require(isinstance(self.event[key], str) and self.event[key])
            for key in ("bot_first", "bot_registered", "greeting", "thanks"):
                require(isinstance(self.welcome[key], str) and self.welcome[key])
            require(len(self.welcome["bot_first"]) <= 4000)
            for key in ("bot_registered", "greeting"):
                require(self.welcome[key].count("{name}") == 1)
                require(not set(self.welcome[key].replace("{name}", "")) & {"{", "}"})
            require(isinstance(self.welcome["speech"], list))
            require(all(isinstance(item, str) for item in self.welcome["speech"]))
            require(isinstance(self.schedule, list))
            for org in self.organizations.values():
                require(isinstance(org["name"], str) and org["name"])
            for person in self.participants.values():
                require(person["organization_id"] in self.organizations)
                require(all(isinstance(person[key], str) and person[key] for key in ("last_name", "first_name", "position")))
                require(isinstance(person["patronymic"], str))
                code_hash = person.get("invite_sha256")
                if code_hash:
                    require(re.fullmatch(r"[0-9a-f]{64}", code_hash) and code_hash not in self.invites)
                    self.invites[code_hash] = person["id"]
                elif settings.invite_required:
                    raise ValueError("При включённых приглашениях у каждого участника должен быть invite_sha256")
            ids = set()
            last = None
            for day in self.schedule:
                day_date = date.fromisoformat(day["date"])
                require(arrival <= day_date <= departure and (last is None or day_date > last))
                last = day_date
                require(isinstance(day["title"], str) and isinstance(day["items"], list))
                for item in day["items"]:
                    require(isinstance(item["id"], str) and item["id"] and item["id"] not in ids)
                    require(item["date"] == day["date"])
                    ids.add(item["id"])
                    for key in ("title", "description", "category"):
                        require(isinstance(item[key], str) and item[key])
                    for key in ("place", "address"):
                        require(item[key] is None or isinstance(item[key], str))
                    require(item["status"] in {"preliminary", "confirmed"})
                    self.check_time(item["start_time"])
                    self.check_time(item["end_time"])
                    if item["start_time"] and item["end_time"]:
                        require(item["start_time"] < item["end_time"])
        except (TypeError, KeyError):
            raise ValueError("Проверьте поля и связи в JSON-файлах программы и справочников") from None

    @staticmethod
    def index(items):
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise ValueError("Справочник должен быть массивом объектов")
        indexed = {}
        for item in items:
            key = item.get("id")
            if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key) or key in indexed:
                raise ValueError("В справочнике найден пустой, недопустимый или повторный идентификатор")
            indexed[key] = item
        return indexed

    @staticmethod
    def check_time(value):
        if value is None:
            return
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value):
            raise ValueError("Время должно быть в формате ЧЧ:ММ или null")


def full_name(person):
    return " ".join(person[key] for key in ("last_name", "first_name", "patronymic") if person[key])


def given_names(person):
    return " ".join(person[key] for key in ("first_name", "patronymic") if person[key])
