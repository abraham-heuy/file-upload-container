"""
This service never authenticates anyone itself — that's the auth-container's
job (see the registry). It only ever needs to know *who is asking*, so this
module gives it one thing: a `get_current_user` dependency that resolves a
`CurrentUser`, with two swappable strategies.

- AUTH_MODE=header (default, dev/local):
    Trusts an `X-User-Id` header, forwarded by whatever's in front of you
    (an API gateway, or the auth-container itself after it validates a
    token). Zero network calls, easy to test with curl.

- AUTH_MODE=introspect (production):
    Takes the caller's bearer token and asks the auth-container's
    /introspect endpoint whether it's valid and who it belongs to. This is
    the real path once the auth-container from the registry is wired in.

Swapping modes is one env var — no route or business logic changes either
way, because every route just depends on `get_current_user` and gets a
`CurrentUser` back regardless of how it was resolved.
"""

import httpx
from fastapi import Header, HTTPException, status
from pydantic import BaseModel

from app.config import settings


class CurrentUser(BaseModel):
    user_id: str


async def _resolve_via_header(x_user_id: str | None) -> CurrentUser:
    if not x_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-User-Id header (AUTH_MODE=header). "
            "In production, set AUTH_MODE=introspect and front this service "
            "with the auth-container.",
        )
    return CurrentUser(user_id=x_user_id)


async def _resolve_via_introspect(authorization: str | None) -> CurrentUser:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed Authorization: Bearer <token> header.",
        )
    token = authorization.removeprefix("Bearer ").strip()

    async with httpx.AsyncClient(timeout=3.0) as client:
        try:
            resp = await client.post(settings.auth_introspect_url, json={"token": token})
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"auth-container unreachable: {exc}",
            ) from exc

    if resp.status_code != 200 or not resp.json().get("active"):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired token")

    return CurrentUser(user_id=resp.json()["user_id"])


async def get_current_user(
    x_user_id: str | None = Header(default=None),
    authorization: str | None = Header(default=None),
) -> CurrentUser:
    if settings.auth_mode == "introspect":
        return await _resolve_via_introspect(authorization)
    return await _resolve_via_header(x_user_id)
