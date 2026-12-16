import re
import ssl

import httpx

from settings import MAX_API, UPDATE_TYPES


class MaxError(Exception):
    def __init__(self, status=None, retry_after=0):
        self.status = status
        self.retry_after = retry_after

    @property
    def retryable(self):
        return self.status is None or self.status in {408, 429} or self.status >= 500


class MaxClient:
    def __init__(self, settings, transport=None):
        context = ssl.create_default_context()
        if settings.root_ca:
            context.load_verify_locations(cafile=settings.root_ca)
        self.http = httpx.AsyncClient(
            base_url=MAX_API, headers={"Authorization": settings.token},
            timeout=httpx.Timeout(10, connect=5), verify=context, transport=transport,
        )
        self.username = None

    async def request(self, method, path, **kwargs):
        try:
            response = await self.http.request(method, path, **kwargs)
        except httpx.HTTPError:
            raise MaxError() from None
        if response.is_error or response.is_redirect:
            after = response.headers.get("Retry-After", "")
            delay = min(int(after), 3600) if re.fullmatch(r"[0-9]{1,10}", after) else 0
            raise MaxError(response.status_code, delay)
        try:
            data = response.json()
        except ValueError:
            raise MaxError() from None
        if not isinstance(data, dict) or data.get("success") is False:
            raise MaxError(response.status_code)
        return data

    async def bot_info(self):
        data = await self.request("GET", "/me")
        name = data.get("username")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_]+", name):
            raise MaxError(422)
        self.username = name
        return data

    async def send_welcome(self, user_id, text):
        if self.username is None:
            await self.bot_info()
        await self.request(
            "POST", "/messages", params={"user_id": user_id},
            json={
                "text": text,
                "attachments": [{
                    "type": "inline_keyboard",
                    "payload": {"buttons": [[
                        {"type": "open_app", "text": "Открыть мини-приложение", "web_app": self.username},
                    ]]},
                }],
            },
        )

    async def configure(self, settings, remove=False):
        if remove:
            await self.request("DELETE", "/subscriptions", params={"url": settings.webhook_url})
            return
        info = await self.bot_info()
        commands = info.get("commands") or []
        required = {"start": "Приветствие участника", "app": "Открыть мини-приложение"}
        commands = [item for item in commands if item["name"] not in required]
        commands.extend({"name": name, "description": description} for name, description in required.items())
        if len(commands) > 32:
            raise MaxError(422)
        await self.request("PATCH", "/me/commands", json={"commands": commands})
        current = await self.request("GET", "/subscriptions")
        if not any(item["url"] == settings.webhook_url for item in current.get("subscriptions", [])):
            await self.request("POST", "/subscriptions", json={
                "url": settings.webhook_url, "update_types": UPDATE_TYPES, "secret": settings.webhook_secret,
            })

    async def close(self):
        await self.http.aclose()
