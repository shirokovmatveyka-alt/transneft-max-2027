import asyncio
import concurrent.futures
import hashlib
import hmac
import json
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from bot import parse_update
from database import Database, RegistrationConflict
from main import create_app
from max_client import MaxClient
from settings import ROOT, Content, Settings

TOKEN = "local-test-token"
SECRET = "local-test-webhook-secret-1234567890"
ORG = "demo-ost-nord"
PERSON = "demo-person-01"


def signed(user_id=67890, auth_date=None, **extras):
    data = {
        "user": json.dumps({"id": user_id, "first_name": "Имя из MAX + &"}, ensure_ascii=False),
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "query_id": "fixture",
        **extras,
    }
    string = "\n".join(f"{key}={value}" for key, value in sorted(data.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, string.encode(), hashlib.sha256).hexdigest()
    return urlencode({**data, "hash": signature})


class AppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings = Settings(
            False, TOKEN, "https://conference.example.org", 8000, Path(self.temp.name), ROOT / "config",
            ZoneInfo("Europe/Moscow"), SECRET, False, "",
        )

    def test_security_and_persistence(self):
        headers = {"X-MAX-Init-Data": signed()}
        with TestClient(create_app(self.settings)) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            self.assertEqual(client.get("/").status_code, 200)
            self.assertIn("https://st.max.ru", client.get("/").headers["content-security-policy"])
            for path in ["/api/bootstrap", "/api/profile", "/api/organizations"]:
                self.assertEqual(client.get(path, headers={"X-Demo-Session": str(uuid4())}).status_code, 401)
            self.assertEqual(client.post("/api/register", json={}).status_code, 401)
            for invalid in [
                signed() + "&user=duplicate",
                signed() + "&hash=" + "0" * 64,
                signed().replace("67890", "67891"),
                signed(auth_date=int(time.time()) - 3601),
                signed(auth_date=int(time.time()) + 61),
                signed(user_id=True),
                signed(user_id="67890"),
            ]:
                self.assertEqual(client.get("/api/bootstrap", headers={"X-MAX-Init-Data": invalid}).status_code, 401)
            for path in ["/config/participants.json", "/static/participants.json", "/data/conference.sqlite3"]:
                self.assertEqual(client.get(path).status_code, 404)
            initial = client.get("/api/bootstrap", headers=headers)
            self.assertEqual(initial.headers["cache-control"], "no-store")
            self.assertIsNone(initial.json()["profile"])
            schedule = initial.json()["schedule"]
            self.assertEqual([len(day["items"]) for day in schedule], [5, 12, 6, 4])
            self.assertEqual(sum(bool(item["featured"]) for day in schedule for item in day["items"]), 1)
            self.assertTrue(all(item["start_time"] is None for day in schedule for item in day["items"]))
            self.assertEqual(client.post(f"/api/organizations/{ORG}/participants", headers=headers, json={}).status_code, 200)
            payload = {"organization_id": ORG, "participant_id": PERSON, "max_user_id": "999"}
            bad = {**payload, "organization_id": "demo-rnu-mayak"}
            self.assertEqual(client.post("/api/register", headers=headers, json=bad).status_code, 400)
            response = client.post("/api/register", headers=headers, json=payload)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Александр Сергеевич", response.json()["greeting"])
            self.assertNotIn("max_user_id", response.json()["profile"])
            self.assertEqual(client.post("/api/register", headers=headers, json=payload).json(), response.json())
            self.assertEqual(client.post("/api/register", headers=headers, json={**payload, "participant_id": "demo-person-02"}).status_code, 409)
            other = {"X-MAX-Init-Data": signed(999)}
            self.assertEqual(client.post("/api/register", headers=other, json=payload).status_code, 409)
            self.assertIsNone(client.get("/api/profile", headers=other).json()["profile"])
        with TestClient(create_app(self.settings)) as restarted:
            self.assertEqual(restarted.get("/api/bootstrap", headers=headers).json()["profile"], response.json()["profile"])

    def test_demo_isolated(self):
        demo = replace(self.settings, demo=True, token="")
        headers = {"X-Demo-Session": str(uuid4())}
        with TestClient(create_app(demo)) as client:
            self.assertTrue(client.get("/api/mode").json()["demo"])
            self.assertEqual(client.get("/api/bootstrap").status_code, 401)
            self.assertEqual(client.post("/webhook", json={}).status_code, 404)
            self.assertEqual(client.post("/api/register", headers=headers, json={
                "organization_id": ORG, "participant_id": "demo-person-04",
            }).json()["greeting"], "Добро пожаловать, Ольга!")
        self.assertTrue((self.settings.data_dir / "demo.sqlite3").exists())
        self.assertFalse((self.settings.data_dir / "conference.sqlite3").exists())

    def test_invitation_limits_lookup_and_registration(self):
        fixture = self.settings.data_dir / "config"
        fixture.mkdir()
        for path in self.settings.config_dir.glob("*.json"):
            (fixture / path.name).write_bytes(path.read_bytes())
        entries = json.loads((fixture / "participants.json").read_bytes())
        code = "local-test-invitation-00-confirmed"
        for index, person in enumerate(entries):
            secret = code if index == 0 else f"local-test-invitation-{index}-confirmed"
            person["invite_sha256"] = hashlib.sha256(secret.encode()).hexdigest()
        (fixture / "participants.json").write_text(json.dumps(entries), encoding="utf-8")
        settings = replace(self.settings, config_dir=fixture, invite_required=True)
        headers = {"X-MAX-Init-Data": signed()}
        with TestClient(create_app(settings)) as client:
            lookup = f"/api/organizations/{ORG}/participants"
            self.assertEqual(client.post(lookup, headers=headers, json={}).status_code, 403)
            self.assertEqual(client.post(lookup, headers=headers, json={"invite": code + "bad"}).status_code, 403)
            answer = client.post(lookup, headers=headers, json={"invite": code})
            self.assertEqual([person["id"] for person in answer.json()["items"]], [PERSON])
            payload = {"organization_id": ORG, "participant_id": "demo-person-02", "invite": code}
            self.assertEqual(client.post("/api/register", headers=headers, json=payload).status_code, 403)
            self.assertEqual(client.post("/api/register", headers=headers, json={**payload, "participant_id": PERSON}).status_code, 200)

    def test_concurrent_claim(self):
        db = Database(self.settings.data_dir / "race.sqlite3")
        db.initialize()
        person = Content(self.settings).participants[PERSON]

        def claim(index):
            try:
                db.register(str(index), person)
                return True
            except RegistrationConflict:
                return False

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(claim, range(1, 9))), 1)

    def test_max_configuration(self):
        paths = []
        subscriptions = []

        def respond(request):
            route = request.method, request.url.path
            paths.append(route)
            if route == ("GET", "/me"):
                return httpx.Response(200, json={"username": "conference_bot", "commands": [{"name": "help"}]})
            if route == ("PATCH", "/me/commands"):
                self.assertEqual([item["name"] for item in json.loads(request.content)["commands"]],
                                 ["help", "start", "app"])
                return httpx.Response(200, json={})
            if route == ("GET", "/subscriptions"):
                return httpx.Response(200, json={"subscriptions": subscriptions})
            if route == ("POST", "/subscriptions"):
                data = json.loads(request.content)
                self.assertEqual(data, {
                    "url": self.settings.webhook_url, "update_types": ["bot_started", "message_created"],
                    "secret": SECRET,
                })
                subscriptions.append({"url": data["url"]})
                return httpx.Response(200, json={"success": True})
            if route == ("DELETE", "/subscriptions"):
                self.assertEqual(request.url.params["url"], self.settings.webhook_url)
                subscriptions.clear()
                return httpx.Response(200, json={"success": True})
            raise AssertionError(f"Unexpected route: {route}")

        async def configure():
            client = MaxClient(self.settings, httpx.MockTransport(respond))
            try:
                await client.configure(self.settings)
                await client.configure(self.settings)
                await client.configure(self.settings, remove=True)
            finally:
                await client.close()

        asyncio.run(configure())
        self.assertEqual(paths.count(("POST", "/subscriptions")), 1)
        self.assertEqual(subscriptions, [])

    def test_webhook_delivery_and_personalization(self):
        outgoing = []

        def respond(request):
            self.assertEqual(request.url.host, "platform-api2.max.ru")
            self.assertEqual(request.headers["Authorization"], TOKEN)
            if request.url.path == "/me":
                return httpx.Response(200, json={"username": "conference_bot"})
            if request.url.path == "/messages":
                outgoing.append((request.url.params["user_id"], json.loads(request.content)))
                return httpx.Response(200, json={"message": {}})
            raise AssertionError(f"Unexpected request: {request.url.path}")

        def wait_for(count):
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and len(outgoing) < count:
                time.sleep(.02)
            self.assertEqual(len(outgoing), count)

        transport = httpx.MockTransport(respond)
        with TestClient(create_app(self.settings, transport=transport)) as client:
            event = {"update_type": "bot_started", "timestamp": 1780000000000, "chat_id": 541,
                     "user": {"user_id": 67890, "first_name": "Из аккаунта", "is_bot": False}}
            headers = {"X-Max-Bot-Api-Secret": SECRET}
            self.assertEqual(client.post("/webhook", json=event).status_code, 403)
            self.assertEqual(client.post("/webhook", headers=headers, content="{").status_code, 400)
            self.assertEqual(client.post("/webhook", headers=headers, content=b"x" * 262145).status_code, 413)
            self.assertEqual(client.post("/webhook", headers=headers, json=event).status_code, 200)
            self.assertEqual(client.post("/webhook", headers=headers, json=event).status_code, 200)
            wait_for(1)
            user, message = outgoing[0]
            self.assertEqual(user, "67890")
            self.assertTrue(message["text"].startswith("Уважаемый участник"))
            self.assertEqual(message["attachments"][0]["payload"]["buttons"][0][0], {
                "type": "open_app", "text": "Открыть мини-приложение", "web_app": "conference_bot",
            })
            self.assertEqual(client.post("/api/register", headers={"X-MAX-Init-Data": signed()}, json={
                "organization_id": ORG, "participant_id": PERSON,
            }).status_code, 200)
            message_update = {"update_type": "message_created", "message": {
                "sender": event["user"], "recipient": {"chat_type": "dialog"}, "body": {"text": "/app", "mid": "mid.123"},
            }}
            self.assertEqual(client.post("/webhook", headers=headers, json=message_update).status_code, 200)
            wait_for(2)
            self.assertIn("Александр Сергеевич", outgoing[1][1]["text"])
            self.assertNotIn("Из аккаунта", outgoing[1][1]["text"])
            message_update["message"]["recipient"]["chat_type"] = "chat"
            self.assertIsNone(parse_update(message_update))


if __name__ == "__main__":
    unittest.main()
