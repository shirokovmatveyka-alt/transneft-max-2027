import asyncio
import json
from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

from bot import parse_update
from database import RegistrationConflict
from security import demo_user_id, init_user_id, invitation_for, webhook_matches
from settings import WEBHOOK_PATH, full_name, given_names


class Registration(BaseModel):
    organization_id: str = Field(min_length=1, max_length=80)
    participant_id: str = Field(min_length=1, max_length=80)
    invite: str | None = Field(default=None, max_length=128)


def make_router(settings, content, db):
    router = APIRouter()

    def identity(
        max_init: str | None = Header(default=None, alias="X-MAX-Init-Data"),
        demo_id: str | None = Header(default=None, alias="X-Demo-Session"),
    ):
        return demo_user_id(demo_id) if settings.demo else init_user_id(max_init, settings.token)

    def public_profile(profile):
        if not profile:
            return None
        organization = content.organizations.get(profile["organization_id"])
        return {
            "full_name": full_name(profile),
            "name": given_names(profile),
            "position": profile["position"],
            "organization": organization["name"] if organization else profile["organization_id"],
            "registered_at": profile["registered_at"],
        }

    @router.get("/api/mode")
    def mode():
        return {"demo": settings.demo}

    @router.get("/api/bootstrap")
    def bootstrap(user_id: str = Depends(identity)):
        profile = public_profile(db.profile(user_id))
        welcome = {key: content.welcome[key] for key in ("speech", "thanks")}
        if profile:
            welcome["greeting"] = content.welcome["greeting"].format(name=profile["name"])
        return {
            "event": content.event, "welcome": welcome, "profile": profile, "schedule": content.schedule,
            "invite_required": settings.invite_required, "timezone": settings.timezone.key,
            "now": datetime.now(settings.timezone).isoformat(timespec="seconds"),
        }

    @router.get("/api/profile")
    def profile(user_id: str = Depends(identity)):
        return {"profile": public_profile(db.profile(user_id))}

    @router.get("/api/organizations")
    def organizations(user_id: str = Depends(identity)):
        return {"items": [{"id": org["id"], "name": org["name"]} for org in content.organizations.values()]}

    @router.post("/api/organizations/{organization_id}/participants")
    def participants(organization_id: str, body: dict, user_id: str = Depends(identity)):
        if organization_id not in content.organizations:
            raise HTTPException(404, "Организация не найдена.")
        if db.profile(user_id):
            raise HTTPException(409, "Ваш профиль уже зарегистрирован.")
        code = body.get("invite")
        if code is not None and (not isinstance(code, str) or len(code) > 128):
            raise HTTPException(400, "Проверьте код приглашения.")
        allowed = invitation_for(code, content.invites) if settings.invite_required else None
        if allowed and content.participants[allowed]["organization_id"] != organization_id:
            raise HTTPException(403, "Код приглашения относится к другой организации.")
        taken = db.taken(user_id)
        return {"items": [
            {"id": person["id"], "full_name": full_name(person), "position": person["position"]}
            for person in content.participants.values()
            if person["organization_id"] == organization_id and (not allowed or person["id"] == allowed)
            and person["id"] not in taken
        ]}

    @router.post("/api/register")
    def register(body: Registration, user_id: str = Depends(identity)):
        if settings.invite_required and invitation_for(body.invite, content.invites) != body.participant_id:
            raise HTTPException(403, "Код приглашения относится к другому участнику.")
        person = content.participants.get(body.participant_id)
        if not person or person["organization_id"] != body.organization_id:
            raise HTTPException(400, "Проверьте организацию и участника.")
        try:
            profile = public_profile(db.register(user_id, person))
        except RegistrationConflict as error:
            raise HTTPException(409, str(error)) from None
        return {"profile": profile, "greeting": content.welcome["greeting"].format(name=profile["name"])}

    if not settings.demo:
        @router.post(WEBHOOK_PATH)
        async def webhook(
            request: Request, secret: str | None = Header(default=None, alias="X-Max-Bot-Api-Secret"),
        ):
            if not webhook_matches(secret, settings.webhook_secret):
                raise HTTPException(403, "Webhook отклонён.")
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 262144:
                    raise HTTPException(413, "Запрос слишком большой.")
                raw.extend(chunk)
            try:
                update = json.loads(raw)
            except (ValueError, RecursionError):
                raise HTTPException(400, "Некорректный JSON.") from None
            job = parse_update(update)
            if job:
                await asyncio.to_thread(db.enqueue, *job)
                request.app.state.bot.wake.set()
            return {"ok": True}

    return router
