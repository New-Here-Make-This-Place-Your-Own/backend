import unittest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx
from fastapi import HTTPException
from app.clients.places import GooglePlacesClient, PlaceCandidate
from app.services.curator import _select_candidate_place
from test_backend import connection, pool_for
from app.services.poi import populate_city

class GoogleCuratorTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_preferred_and_fresh_description_used(self):
        conn = connection()
        conn.fetch.return_value = [
            {"id": "a", "source": "google", "external_id": "park", "category": "nature"},
            {"id": "b", "source": "google", "external_id": "museum", "category": "history|culture"}]
        details = PlaceCandidate("museum", "Sugar museum", -20, 57, "museum", "Former sugar factory", "Main St", "google")
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=details)) as get:
            result = await _select_candidate_place(conn, "user", "city", ["history"])
        self.assertEqual(get.call_args_list[0].args, ("museum",))
        self.assertEqual(result["description"], "Former sugar factory")
        self.assertIn("not exists", conn.fetch.call_args.args[0])
        self.assertEqual(conn.fetch.call_args.args[1:], ("city", "user"))

    async def test_thin_candidates_are_skipped(self):
        conn = connection()
        conn.fetch.return_value = [{"id": str(i), "source": "google", "external_id": str(i), "category": "history"} for i in range(9)]
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=None)) as get:
            self.assertIsNone(await _select_candidate_place(conn, "u", "c", []))
        self.assertEqual(get.await_count, 9)

    async def test_provider_failure_is_retryable(self):
        conn = connection()
        conn.fetch.return_value = [{"id": "a", "source": "google", "external_id": "a", "category": "art"}]
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(side_effect=httpx.ConnectError("down"))):
            with self.assertRaises(HTTPException) as caught:
                await _select_candidate_place(conn, "u", "c", [])
        self.assertEqual(caught.exception.status_code, 503)

    async def test_closed_place_not_selected(self):
        response = httpx.Response(200, json={"businessStatus": "CLOSED_PERMANENTLY"}, request=httpx.Request("GET", "https://places.googleapis.com"))
        with patch("app.clients.places.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value.get = AsyncMock(return_value=response)
            self.assertIsNone(await GooglePlacesClient().get_details("id"))

    async def test_empty_discovery_preserves_active_catalogue(self):
        conn = connection()
        conn.fetchrow.return_value = {"latitude": -20, "longitude": 57}
        provider = MagicMock()
        provider.search_area = AsyncMock(return_value=[])
        with patch("app.services.poi.get_places_client", return_value=provider):
            await populate_city(pool_for(conn), "city")
        self.assertFalse(any("active = false" in c.args[0] for c in conn.execute.call_args_list))
