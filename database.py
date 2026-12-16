import sqlite3
import time
from contextlib import contextmanager
from datetime import UTC, datetime


class RegistrationConflict(Exception):
    pass


class Database:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(mode=0o600, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS profiles (
                    max_user_id TEXT PRIMARY KEY NOT NULL,
                    participant_id TEXT UNIQUE NOT NULL,
                    last_name TEXT NOT NULL,
                    first_name TEXT NOT NULL,
                    patronymic TEXT NOT NULL,
                    position TEXT NOT NULL,
                    organization_id TEXT NOT NULL,
                    registered_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS bot_jobs (
                    event_key TEXT PRIMARY KEY NOT NULL,
                    user_id TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    available_at INTEGER NOT NULL,
                    finished_at INTEGER
                );
                CREATE INDEX IF NOT EXISTS bot_jobs_ready
                    ON bot_jobs(available_at) WHERE finished_at IS NULL;
            """)

    def profile(self, user_id):
        with self.connect() as db:
            row = db.execute("SELECT * FROM profiles WHERE max_user_id = ?", (user_id,)).fetchone()
            return dict(row) if row else None

    def taken(self, user_id):
        with self.connect() as db:
            return {
                row["participant_id"] for row in db.execute(
                    "SELECT participant_id FROM profiles WHERE max_user_id != ?", (user_id,)
                )
            }

    def register(self, user_id, person):
        profile = {
            "max_user_id": user_id,
            "participant_id": person["id"],
            **{key: person[key] for key in ("last_name", "first_name", "patronymic", "position", "organization_id")},
            "registered_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        try:
            with self.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                existing = db.execute("SELECT * FROM profiles WHERE max_user_id = ?", (user_id,)).fetchone()
                if existing:
                    if existing["participant_id"] != person["id"]:
                        raise RegistrationConflict("Ваш профиль уже зарегистрирован. Для изменений обратитесь к организатору.")
                    return dict(existing)
                db.execute("""
                    INSERT INTO profiles (max_user_id, participant_id, last_name, first_name, patronymic,
                                          position, organization_id, registered_at)
                    VALUES (:max_user_id, :participant_id, :last_name, :first_name, :patronymic,
                            :position, :organization_id, :registered_at)
                """, profile)
        except sqlite3.IntegrityError:
            raise RegistrationConflict("Этот участник уже зарегистрирован. Обратитесь к организатору.") from None
        return profile

    def enqueue(self, key, user_id):
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO bot_jobs(event_key, user_id, available_at) VALUES (?, ?, ?)",
                (key, user_id, int(time.time())),
            )

    def next_job(self):
        with self.connect() as db:
            return db.execute("""
                SELECT event_key, user_id, attempts FROM bot_jobs
                WHERE finished_at IS NULL AND available_at <= ? ORDER BY available_at, rowid LIMIT 1
            """, (int(time.time()),)).fetchone()

    def finish_job(self, key):
        with self.connect() as db:
            db.execute(
                "UPDATE bot_jobs SET finished_at = ?, user_id = NULL WHERE event_key = ?",
                (int(time.time()), key),
            )

    def retry_job(self, key, delay):
        with self.connect() as db:
            db.execute(
                "UPDATE bot_jobs SET attempts = attempts + 1, available_at = ? WHERE event_key = ?",
                (int(time.time()) + delay, key),
            )

    def prune_jobs(self):
        with self.connect() as db:
            db.execute("DELETE FROM bot_jobs WHERE finished_at < ?", (int(time.time()) - 172800,))
