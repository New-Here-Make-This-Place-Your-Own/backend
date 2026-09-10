"""Validate access tokens with the configured Supabase Auth server.

This supports the project's current signing algorithm and rejects deleted users.
Authentication-service failures return 503, never a misleading invalid-session 401.
"""
from uuid import UUID

import httpx
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    if not settings.supabase_url or not settings.supabase_publishable_key:
        raise HTTPException(status_code=503, detail="Server authentication is not configured.")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                settings.supabase_url.rstrip("/") + "/auth/v1/user",
                headers={"apikey": settings.supabase_publishable_key,
                         "Authorization": f"Bearer {credentials.credentials}"},
            )
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail="Authentication service is unavailable. Please retry.") from None

    try:
        user = response.json()
    except ValueError:
        raise HTTPException(status_code=503, detail="Invalid response from authentication service.") from None
    if not isinstance(user, dict):
        raise HTTPException(status_code=503, detail="Invalid response from authentication service.")
    # API gateway misconfiguration is not an invalid user session.
    message = str(user.get("message", "")).lower()
    if "api key" in message or "apikey" in message:
        raise HTTPException(status_code=503, detail="Server authentication key is invalid.")
    if response.status_code in (401, 403) or user.get("code") == "user_not_found":
        raise HTTPException(status_code=401, detail="Your session is invalid or the account no longer exists.")
    if response.status_code != 200:
        raise HTTPException(status_code=503, detail="Authentication service is unavailable. Please retry.")
    if user.get("aud") != "authenticated":
        raise HTTPException(status_code=401, detail="An authenticated user session is required.")
    try:
        return str(UUID(user["id"]))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(status_code=503, detail="Invalid user returned by authentication service.") from None
