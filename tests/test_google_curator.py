import unittest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx
from fastapi import HTTPException
from app.clients.places import GooglePlacesClient, PlaceCandidate
from app.services.curator import _select_candidate_place
from test_backend import connection, pool_for
from app.services.poi import populate_city
from app.services.enrichment import Enrichment, EnrichedFact

class GoogleCuratorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enrichment = Enrichment(tuple(EnrichedFact(f"Verified source fact number {i}.", "https://source.test") for i in range(3)), ({"url": "https://source.test", "title": "Source"},))
        self.research_patch = patch("app.services.curator.enrich_place", AsyncMock(return_value=self.enrichment))
        self.research = self.research_patch.start()
        self.addCleanup(self.research_patch.stop)

    async def test_history_preferred_and_fresh_description_used(self):
        conn = connection()
        conn.fetch.return_value = [
            {"id": "a", "source": "google", "external_id": "park", "category": "nature"},
            {"id": "b", "source": "google", "external_id": "museum", "category": "history|culture"}]
        details = PlaceCandidate("museum", "Sugar museum", -20, 57, "museum", "Former sugar factory", "Main St", "google")
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=details)) as get:
            result = await _select_candidate_place(conn, "user", "city", ["history"])
        self.assertEqual(get.call_args_list[0].args, ("museum",))
        self.assertIsNone(result["description"])
        self.assertIn("Verified source fact", result["facts"])
        self.assertEqual(result["source_references"][0]["url"], "https://source.test")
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

    async def test_structured_details_without_summary_are_eligible(self):
        conn = connection()
        conn.fetch.return_value = [{"id": "a", "source": "google", "external_id": "tea", "category": "history"}]
        details = PlaceCandidate("tea", "Tea Museum", -20, 57, "tea_store", None, "1st Floor, Marine Rd, Port Louis", "google", {"types": ["tea_store", "museum"]})
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=details)):
            result = await _select_candidate_place(conn, "u", "c", [])
        self.assertEqual(result["name"], "Tea Museum")
        self.assertIsNone(result["description"])
        self.assertIn("Verified source fact", result["facts"])

    async def test_missing_primary_type_falls_back_to_specific_type(self):
        response = httpx.Response(200, json={"displayName": {"text": "Tea Museum"}, "types": ["point_of_interest", "tea_store", "museum"], "location": {"latitude": -20, "longitude": 57}, "formattedAddress": "Marine Rd", "liveMusic": False}, request=httpx.Request("GET", "https://places.googleapis.com"))
        with patch("app.clients.places.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value.get = AsyncMock(return_value=response)
            result = await GooglePlacesClient().get_details("tea")
        self.assertEqual(result.category, "tea_store")
        self.assertEqual(result.facts["types"], ["tea_store", "museum"])
        self.assertNotIn("liveMusic", result.facts)
        self.assertNotIn("outdoorSeating", result.facts)

    async def test_unenriched_candidates_use_google_details(self):
        conn = connection()
        conn.fetch.return_value = [{"id": "a", "source": "google", "external_id": "tea", "category": "history"}]
        details = PlaceCandidate("tea", "Tea Museum", -20, 57, "tea_store", None, "Port Louis, Mauritius", "google")
        self.research.return_value = None
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=details)):
            result = await _select_candidate_place(conn, "u", "c", [])
            self.assertEqual(result["name"], "Tea Museum")
            self.assertEqual(result["source_references"], [])

    async def test_one_failed_candidate_does_not_discard_successful_research(self):
        conn = connection()
        conn.fetch.return_value = [{"id": str(i), "source": "google", "external_id": str(i), "category": "history"} for i in range(2)]
        details = PlaceCandidate("id", "Museum", -20, 57, "museum", None, "Port Louis, Mauritius", "google")
        self.research.side_effect = [httpx.ConnectError("down"), self.enrichment]
        with patch.object(GooglePlacesClient, "get_details", AsyncMock(return_value=details)):
            self.assertIsNotNone(await _select_candidate_place(conn, "u", "c", []))
