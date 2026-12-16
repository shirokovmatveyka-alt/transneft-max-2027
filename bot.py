import asyncio
import hashlib
import json
import logging
import time

from max_client import MaxError
from settings import given_names

log = logging.getLogger("conference")


def parse_update(update):
    """Extract only the routing data required to answer supported private updates."""
    if not isinstance(update, dict):
        return None
    kind = update.get("update_type")
    try:
        if kind == "bot_started":
            user = update["user"]
            moment = update["timestamp"]
            if type(moment) is not int or type(update["chat_id"]) is not int:
                return None
            event = (kind, update["chat_id"], moment, user["user_id"])
        elif kind == "message_created":
            message = update["message"]
            user = message["sender"]
            recipient = message["recipient"]
            if recipient.get("chat_type") != "dialog" or user.get("is_bot"):
                return None
            text = message["body"].get("text") or ""
            if not isinstance(text, str) or text.strip().lower() not in {"/start", "/app"}:
                return None
            mid = message["body"]["mid"]
            if not isinstance(mid, str) or not mid:
                return None
            event = (kind, mid)
        else:
            return None
        user_id = user["user_id"]
        if type(user_id) is not int or not 0 < user_id < 2**63 or user.get("is_bot"):
            return None
    except (AttributeError, KeyError, TypeError):
        return None
    return hashlib.sha256(json.dumps(event).encode()).hexdigest(), str(user_id)


class Bot:
    def __init__(self, db, client, welcome):
        self.db = db
        self.client = client
        self.welcome = welcome
        self.wake = asyncio.Event()

    async def process(self, job):
        key, user_id, attempts = job
        profile = await asyncio.to_thread(self.db.profile, user_id)
        text = self.welcome["bot_first"]
        if profile:
            text = self.welcome["bot_registered"].format(name=given_names(profile))
        try:
            await self.client.send_welcome(user_id, text)
        except MaxError as error:
            if error.retryable and attempts < 9:
                delay = max(error.retry_after, min(5 * 2**attempts, 900))
                await asyncio.to_thread(self.db.retry_job, key, delay)
                log.warning("MAX Bot API временно недоступен. Код HTTP: %s", error.status or "нет ответа")
                return
            log.error("Ответ бота не доставлен. Код HTTP: %s", error.status or "нет ответа")
        await asyncio.to_thread(self.db.finish_job, key)

    async def work(self):
        next_cleanup = 0
        while True:
            try:
                if time.monotonic() >= next_cleanup:
                    await asyncio.to_thread(self.db.prune_jobs)
                    next_cleanup = time.monotonic() + 3600
                self.wake.clear()
                job = await asyncio.to_thread(self.db.next_job)
                if job:
                    await self.process(job)
                    await asyncio.sleep(0.05)
                    continue
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=2)
                except TimeoutError:
                    pass
            except Exception:
                log.error("Ошибка обработки очереди бота. Повтор через 5 секунд.")
                await asyncio.sleep(5)
