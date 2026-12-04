import os
import unittest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
os.environ.setdefault("SUPABASE_JWT_SECRET", "test")

from fastapi import HTTPException
from pydantic import ValidationError
from app.schemas import OnboardingRequest, CompleteQuestRequest, CompleteCuratorRequest
from app.services.quest_time import daily_period
from app.services.curator import get_or_issue_curator_quest
from app.routers import quests
from app.services.city import get_or_create_city
from app.services.poi import populate_city
from app.clients.places import PlaceCandidate, GooglePlacesClient


def connection():
    conn = MagicMock()
    conn.fetch = AsyncMock()
    conn.fetchrow = AsyncMock()
    conn.execute = AsyncMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    return conn


def pool_for(conn):
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool


class TimeAndSchemaTests(unittest.TestCase):
    def test_mauritius_refresh(self):
        before = datetime(2026, 9, 10, 3, 59, tzinfo=timezone.utc)
        day, expiry = daily_period(before, "Indian/Mauritius")
        self.assertEqual(str(day), "2026-09-09")
        self.assertEqual(expiry.hour, 4)
        day, expiry = daily_period(before + timedelta(minutes=1), "Indian/Mauritius")
        self.assertEqual(str(day), "2026-09-10")
        self.assertEqual(expiry, datetime(2026, 9, 11, 4, tzinfo=timezone.utc))

    def test_dst_refresh(self):
        _, spring = daily_period(datetime(2026, 3, 7, 14, tzinfo=timezone.utc), "America/New_York")
        _, fall = daily_period(datetime(2026, 10, 31, 14, tzinfo=timezone.utc), "America/New_York")
        self.assertEqual(spring.hour, 12)
        self.assertEqual(fall.hour, 13)

    def test_coordinate_validation(self):
        for model in (CompleteQuestRequest, CompleteCuratorRequest):
            for lat, lon in ((91, 0), (0, -181), (float("nan"), 0)):
                with self.assertRaises(ValidationError):
                    model(photo_path="photo", latitude=lat, longitude=lon)
            with self.assertRaises(ValidationError):
                model(photo_path="photo")

    def test_invalid_timezone(self):
        with self.assertRaises(ValidationError):
            OnboardingRequest(first_name="A", last_name="B", date_of_birth="2000-01-01",
                              latitude=0, longitude=0, timezone="Invalid/Zone")


class BackendTests(unittest.IsolatedAsyncioTestCase):
    async def test_selection_excludes_all_assignments(self):
        conn = connection()
        conn.fetchrow.return_value = {"interests": []}
        conn.fetch.side_effect = [[{"quest_id": "a"}], [
            {"id": "a", "category": "park", "prompt": "A"},
            {"id": "b", "category": "park", "prompt": "B"}]]
        self.assertEqual([q["id"] for q in await quests._select_two_quests(conn, "u")], ["b"])
        self.assertNotIn("completed", conn.fetch.call_args_list[0].args[0])

    async def test_exhaustion(self):
        conn = connection()
        conn.fetchrow.return_value = None
        conn.fetch.side_effect = [[], []]
        self.assertEqual(await quests._select_two_quests(conn, "u"), [])

    async def test_daily_issues_two(self):
        conn = connection()
        conn.fetchrow.return_value = {"timezone": "UTC"}
        conn.fetch.side_effect = [[], []]
        with patch.object(quests, "get_pool", return_value=pool_for(conn)), patch.object(
                quests, "_select_two_quests", AsyncMock(return_value=[{"id": "a"}, {"id": "b"}])):
            await quests.get_daily_quests("u")
        inserts = [c for c in conn.execute.call_args_list if "insert into" in c.args[0]]
        self.assertEqual(len(inserts), 2)
        self.assertIn("pg_advisory_xact_lock", conn.execute.call_args_list[0].args[0])

    async def test_past_daily_completion_saves_pin(self):
        conn = connection()
        conn.fetchrow.side_effect = [{"id": "q", "status": "assigned"}, {"id": "memory"}]
        body = CompleteQuestRequest(photo_path="photo", latitude=-20, longitude=57)
        with patch.object(quests, "get_pool", return_value=pool_for(conn)):
            result = await quests.complete_daily_quest("q", body, "u")
        self.assertEqual(result.memory_id, "memory")
        self.assertEqual(conn.fetchrow.call_args.args[-3:], (-20, 57, False))
        self.assertEqual(conn.execute.call_args.args[1:], ("q", "u"))
        self.assertIn("for update", conn.fetchrow.call_args_list[0].args[0])

    async def test_past_curator_completion(self):
        conn = connection()
        conn.fetchrow.side_effect = [{"id": "q", "status": "assigned", "place_id": "p", "distance_meters": 250000}, {"id": "m"}]
        with patch.object(quests, "get_pool", return_value=pool_for(conn)):
            result = await quests.complete_curator_quest("q", CompleteCuratorRequest(photo_path="p", latitude=0, longitude=0), "u")
        self.assertEqual(result.status, "completed")

    async def test_duplicate_completion_rejected(self):
        conn = connection()
        conn.fetchrow.return_value = {"status": "completed"}
        with patch.object(quests, "get_pool", return_value=pool_for(conn)):
            with self.assertRaises(HTTPException) as caught:
                await quests.complete_daily_quest("q", CompleteQuestRequest(photo_path="p", latitude=0, longitude=0), "u")
        self.assertEqual(caught.exception.status_code, 409)
        conn.execute.assert_not_awaited()

    async def test_curator_renews_after_week(self):
        conn = connection()
        conn.fetchrow.side_effect = [None, {"city_id": "c", "interests": []}, {"status": "ready"},
                                   {"issued_at": datetime.now(timezone.utc)-timedelta(days=8)}, None, {"id": "new"}]
        place = {"id": "p", "name": "Museum", "category": "museum", "description": "Historic fort", "address": "Main St", "facts": "{}"}
        with patch("app.services.curator._select_candidate_place", AsyncMock(return_value=place)), patch(
                "app.services.curator.generate_riddle", AsyncMock(return_value="Riddle")):
            result = await get_or_issue_curator_quest(conn, "u")
        self.assertEqual(result["quest"]["id"], "new")
        self.assertIn("expires_at > now()", conn.fetchrow.call_args_list[0].args[0])

    async def test_curator_completed_early_waits(self):
        conn = connection()
        conn.fetchrow.side_effect = [None, {"city_id": "c", "interests": []}, {"status": "ready"},
                                   {"issued_at": datetime.now(timezone.utc)-timedelta(days=1)}]
        self.assertEqual((await get_or_issue_curator_quest(conn, "u"))["reason"], "not_yet")

    async def test_city_identity_and_lock(self):
        conn = connection()
        conn.fetchrow.return_value = {"id": "c", "status": "ready"}
        self.assertEqual(await get_or_create_city(conn, " Port  Louis ", "Mauritius", -20, 57), ("c", "ready", False))
        self.assertEqual(conn.fetchrow.call_args.args[-2:], ("Port Louis", "Mauritius"))
        self.assertIn("pg_advisory_xact_lock", conn.execute.call_args.args[0])

    async def test_poi_uses_saved_center_and_persists_facts(self):
        conn = connection()
        conn.fetchrow.return_value = {"latitude": -20, "longitude": 57}
        provider = MagicMock()
        provider.search_area = AsyncMock(return_value=[PlaceCandidate("1", "Museum", -20, 57, "museum", "A fort", "Main St", "osm", {"historic": "fort"})])
        with patch("app.services.poi.get_places_client", return_value=provider):
            await populate_city(pool_for(conn), "city")
        provider.search_area.assert_awaited_once_with(latitude=-20, longitude=57, radius_m=25000)
        args = next(c.args for c in conn.execute.call_args_list if "insert into curated_places" in c.args[0])
        self.assertEqual(args[-2], "Main St")
        self.assertIn("fort", args[-1])

    async def test_google_provider_parses_and_deduplicates(self):
        response = MagicMock()
        response.json.return_value = {"places": [{"id": "1", "displayName": {"text": "Museum"}, "location": {"latitude": 0, "longitude": 1}, "editorialSummary": {"text": "Historic fort"}}]}
        client = MagicMock()
        client.post = AsyncMock(return_value=response)
        with patch("app.clients.places.settings.google_places_api_key", "key"), patch("app.clients.places.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            results = await GooglePlacesClient().search_area(0, 1, 60000)
        self.assertEqual(len(results), 1)
        self.assertIsNone(results[0].description)
        self.assertIsNone(results[0].latitude)
        self.assertIn("history", results[0].category)
        self.assertEqual(client.post.call_args.kwargs["json"]["locationRestriction"]["circle"]["radius"], 50000)


class CorsTests(unittest.TestCase):
    def test_expo_web_preflight(self):
        from fastapi.testclient import TestClient
        from app.main import app
        client = TestClient(app)
        response = client.options("/api/v1/quests/daily", headers={
            "Origin": "http://localhost:8081",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization,content-type"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:8081")

    def test_unknown_origin_is_not_allowed(self):
        from fastapi.testclient import TestClient
        from app.main import app
        response = TestClient(app).options("/api/v1/quests/daily", headers={
            "Origin": "https://unconfigured.example", "Access-Control-Request-Method": "GET"})
        self.assertEqual(response.status_code, 400)
