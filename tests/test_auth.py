import os
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
import httpx
from app.auth import get_current_user_id


class AuthTests(unittest.IsolatedAsyncioTestCase):
    async def call_auth(self, status, body):
        response = httpx.Response(status, json=body)
        client = MagicMock()
        client.get = AsyncMock(return_value=response)
        with patch("app.auth.settings.supabase_url", "https://project.supabase.co"), patch(
                "app.auth.settings.supabase_publishable_key", "public-key"), patch("app.auth.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            result = await get_current_user_id(HTTPAuthorizationCredentials(scheme="Bearer", credentials="supabase-access-token"))
        client.get.assert_awaited_once_with("https://project.supabase.co/auth/v1/user", headers={
            "apikey": "public-key", "Authorization": "Bearer supabase-access-token"})
        return result

    async def test_valid_user_verified_by_supabase_without_hs256_assumption(self):
        uid = str(uuid4())
        self.assertEqual(await self.call_auth(200, {"id": uid, "aud": "authenticated"}), uid)

    async def test_deleted_user_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await self.call_auth(403, {"code": "user_not_found"})
        self.assertEqual(caught.exception.status_code, 401)

    async def test_expired_or_invalid_token_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await self.call_auth(401, {"code": "bad_jwt"})
        self.assertEqual(caught.exception.status_code, 401)

    async def test_invalid_server_api_key_is_not_a_session_failure(self):
        with self.assertRaises(HTTPException) as caught:
            await self.call_auth(401, {"message": "Invalid API key"})
        self.assertEqual(caught.exception.status_code, 503)

    async def test_auth_outage_does_not_sign_user_out(self):
        with self.assertRaises(HTTPException) as caught:
            await self.call_auth(500, {"message": "Unavailable"})
        self.assertEqual(caught.exception.status_code, 503)

    async def test_missing_bearer_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await get_current_user_id(None)
        self.assertEqual(caught.exception.status_code, 401)

    async def test_non_user_audience_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            await self.call_auth(200, {"id": str(uuid4()), "aud": "anon"})
        self.assertEqual(caught.exception.status_code, 401)
