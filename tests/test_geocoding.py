import os
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from fastapi import HTTPException

os.environ.setdefault("DATABASE_URL", "postgresql://test:test@localhost/test")
from app.clients import geocoding

CITY = {"name": "Grand Baie", "country": "Mauritius", "latitude": -20.018, "longitude": 57.58, "feature_code": "PPL"}
FEATURE = {"properties": {"name": "Grand Baie", "country": "Mauritius"}, "geometry": {"coordinates": [57.58, -20.018]}}


def forbidden():
    request = httpx.Request("GET", "https://photon.komoot.io/api")
    return httpx.HTTPStatusError("Forbidden", request=request, response=httpx.Response(403, request=request))


class GeocodingTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        geocoding._photon_retry_at = 0
        geocoding._verified_selections.clear()

    async def test_photon_success_preserves_canonical_coordinates(self):
        with patch.object(geocoding, "_get_json", AsyncMock(return_value={"features": [FEATURE]})):
            result = await geocoding.search_places("Grand Baie")
        self.assertEqual(result[0].latitude, -20.018)

    async def test_forbidden_photon_falls_back_and_pauses_photon(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=[forbidden(), {"results": [CITY]}, {"results": [CITY]}])) as request:
            result = await geocoding.search_places("Grand Baie")
            second = await geocoding.search_places("Grand Baie, Mauritius")
        self.assertEqual(result, second)
        self.assertEqual(request.await_count, 3)
        self.assertIn("open-meteo", request.call_args_list[2].args[0])
        self.assertEqual(request.call_args_list[2].args[1]["name"], "Grand Baie, Mauritius")

    async def test_both_providers_fail_with_readable_503(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=forbidden())):
            with self.assertRaises(HTTPException) as caught:
                await geocoding.search_places("Grand Baie")
        self.assertEqual(caught.exception.status_code, 503)

    async def test_gps_failure_requests_manual_city_search(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=forbidden())):
            with self.assertRaises(HTTPException) as caught:
                await geocoding.reverse_geocode(-20, 57)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIn("search for your city", caught.exception.detail)

    async def test_empty_search_makes_no_request(self):
        with patch.object(geocoding, "_get_json", AsyncMock()) as request:
            self.assertEqual(await geocoding.search_places("g"), [])
        request.assert_not_awaited()

    async def test_bad_features_are_skipped(self):
        with patch.object(geocoding, "_get_json", AsyncMock(return_value={"features": [None, {"geometry": {"coordinates": [57]}}, FEATURE]})):
            self.assertEqual(len(await geocoding.search_places("Grand")), 1)

    async def test_invalid_fallback_coordinates_are_skipped(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=[forbidden(), {"results": [{**CITY, "latitude": 200}, CITY]}])):
            self.assertEqual(len(await geocoding.search_places("Grand")), 1)

    async def test_empty_fallback_results_are_not_an_error(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=[forbidden(), {}])):
            self.assertEqual(await geocoding.search_places("Nothing"), [])

    async def test_selected_search_result_survives_provider_outage(self):
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=[forbidden(), {"results": [CITY]}])):
            selected = (await geocoding.search_places("grand baie"))[0]
        with patch.object(geocoding, "_get_json", AsyncMock(side_effect=forbidden())) as provider:
            resolved = await geocoding.resolve_selected_place(selected.name, selected.country, selected.latitude, selected.longitude)
        self.assertEqual(resolved, selected)
        provider.assert_not_awaited()

    async def test_altered_selection_does_not_trust_client_coordinates(self):
        canonical = geocoding.GeocodedPlace("Grand Baie", "Mauritius", -20.018, 57.58)
        geocoding._remember_places([canonical])
        with patch.object(geocoding, "search_places", AsyncMock(return_value=[canonical])) as search:
            result = await geocoding.resolve_selected_place("Grand Baie", "Mauritius", 0, 0)
        search.assert_awaited_once()
        self.assertEqual(result.latitude, canonical.latitude)

    async def test_expired_selection_rechecks_provider(self):
        canonical = geocoding.GeocodedPlace("Grand Baie", "Mauritius", -20.018, 57.58)
        with patch.object(geocoding.time, "monotonic", return_value=1):
            geocoding._remember_places([canonical])
        with patch.object(geocoding.time, "monotonic", return_value=1000), patch.object(
                geocoding, "search_places", AsyncMock(return_value=[canonical])) as search:
            await geocoding.resolve_selected_place(canonical.name, canonical.country, canonical.latitude, canonical.longitude)
        search.assert_awaited_once()

    async def test_same_name_in_other_country_cannot_reuse_selection(self):
        geocoding._remember_places([geocoding.GeocodedPlace("Grand Baie", "Mauritius", -20.018, 57.58)])
        with patch.object(geocoding, "search_places", AsyncMock(return_value=[])) as search:
            result = await geocoding.resolve_selected_place("Grand Baie", "France", -20.018, 57.58)
        self.assertIsNone(result)
        search.assert_awaited_once()

    def test_selection_cache_is_bounded(self):
        with patch.object(geocoding, "_SELECTION_CACHE_LIMIT", 2):
            geocoding._remember_places([geocoding.GeocodedPlace(str(i), "Mauritius", -20, 57) for i in range(3)])
        self.assertEqual(len(geocoding._verified_selections), 2)


class RegionTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_named_cities_keep_distinct_regions_and_coordinates(self):
        items = [{**CITY, "admin1": "Rivière du Rempart District"},
                 {**CITY, "admin1": "Rodrigues", "latitude": -19.67778, "longitude": 63.44861}]
        with patch.object(geocoding, "_photon_retry_at", float("inf")), patch.object(
                geocoding, "_get_json", AsyncMock(return_value={"results": items})):
            places = await geocoding.search_places("Grand Baie")
        self.assertEqual([p.region for p in places], ["Rivière du Rempart District", "Rodrigues"])
        for place in places:
            resolved = await geocoding.resolve_selected_place(place.name, place.country, place.latitude, place.longitude)
            self.assertEqual(resolved, place)
