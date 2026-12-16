import hashlib
import hmac
import json
import re
import time
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import HTTPException

MAX_AGE = 3600
FUTURE_SKEW = 60


def init_user_id(raw, token, now=None):
    """Verify the original MAX Bridge initData and return the signed user.id."""
    try:
        if not raw or len(raw) > 8192 or re.search(r"%(?![0-9A-Fa-f]{2})", raw):
            raise ValueError
        pairs = parse_qsl(raw, keep_blank_values=True, strict_parsing=True, errors="strict", max_num_fields=32)
        fields = dict(pairs)
        if len(pairs) != len(fields) or any(
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or "\n" in value or "\r" in value
            for key, value in pairs
        ):
            raise ValueError
        signature = fields.pop("hash")
        if not re.fullmatch(r"[a-fA-F0-9]{64}", signature):
            raise ValueError
        launch_params = "\n".join(f"{key}={fields[key]}" for key in sorted(fields))
        secret = hmac.digest(b"WebAppData", token.encode(), "sha256")
        expected = hmac.digest(secret, launch_params.encode(), "sha256")
        if not hmac.compare_digest(expected, bytes.fromhex(signature)):
            raise ValueError
        if not re.fullmatch(r"[0-9]{1,12}", fields["auth_date"]):
            raise ValueError
        age = (time.time() if now is None else now) - int(fields["auth_date"])
        if not -FUTURE_SKEW <= age <= MAX_AGE:
            raise ValueError
        user_id = json.loads(fields["user"])["id"]
        if type(user_id) is not int or not 0 < user_id < 2**63:
            raise ValueError
        return str(user_id)
    except (KeyError, TypeError, ValueError, RecursionError):
        raise HTTPException(401, "Откройте мини-приложение заново из чата MAX.") from None


def demo_user_id(value):
    try:
        parsed = UUID(value or "")
        if parsed.version != 4 or str(parsed) != value:
            raise ValueError
        return f"demo:{parsed}"
    except ValueError:
        raise HTTPException(401, "Не удалось открыть демонстрационный сеанс.") from None


def webhook_matches(received, secret):
    return bool(secret and received and hmac.compare_digest(received.encode(), secret.encode()))


def invitation_for(code, invites):
    if not code or not re.fullmatch(r"[A-Za-z0-9_-]{22,128}", code):
        raise HTTPException(403, "Проверьте индивидуальный код приглашения.")
    participant_id = invites.get(hashlib.sha256(code.encode()).hexdigest())
    if not participant_id:
        raise HTTPException(403, "Проверьте индивидуальный код приглашения.")
    return participant_id
