import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4
import httpx
from fastapi import BackgroundTasks, HTTPException
from app.clients.places import OverpassPlacesClient
from app.routers.cities import retry_city_discovery
from test_backend import connection, pool_for


class DiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_overpass_identifies_app_and_sends_raw_query(self):
        response = httpx.Response(200, json={"elements": []}, request=httpx.Request("POST", "https://overpass-api.de/api/interpreter"))
        client = MagicMock()
        client.post = AsyncMock(return_value=response)
        with patch("app.clients.places.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            self.assertEqual(await OverpassPlacesClient().search_area(-20, 57, 60000), [])
        args = client.post.call_args.kwargs
        self.assertIn("NewHere", args["headers"]["User-Agent"])
        self.assertEqual(args["headers"]["Accept"], "application/json")
        self.assertIn("around:60000,-20,57", args["content"])
        self.assertNotIn("data", args)

    async def test_partial_provider_response_is_not_success(self):
        response = httpx.Response(200, json={"elements": [], "remark": "runtime error: timeout"}, request=httpx.Request("POST", "https://overpass-api.de/api/interpreter"))
        client = MagicMock()
        client.post = AsyncMock(return_value=response)
        with patch("app.clients.places.httpx.AsyncClient") as factory:
            factory.return_value.__aenter__.return_value = client
            with self.assertRaises(ValueError):
                await OverpassPlacesClient().search_area(-20, 57, 60000)

    async def test_failed_city_retry_enqueues_discovery(self):
        conn = connection()
        city = uuid4()
        conn.fetchrow.return_value = {"id": city, "name": "Grand Baie", "status": "initializing"}
        tasks = BackgroundTasks()
        with patch("app.routers.cities.get_pool", return_value=pool_for(conn)):
            result = await retry_city_discovery(city, tasks, "user")
        self.assertEqual(result.status, "initializing")
        self.assertEqual(len(tasks.tasks), 1)
        self.assertEqual(conn.fetchrow.call_args.args[-1], "user")

    async def test_running_discovery_is_not_enqueued_twice(self):
        conn = connection()
        city = uuid4()
        conn.fetchrow.side_effect = [None, {"id": city, "name": "Grand Baie", "status": "initializing"}]
        tasks = BackgroundTasks()
        with patch("app.routers.cities.get_pool", return_value=pool_for(conn)):
            await retry_city_discovery(city, tasks, "user")
        self.assertEqual(len(tasks.tasks), 0)

    async def test_other_users_city_is_not_retried(self):
        conn = connection()
        conn.fetchrow.return_value = None
        tasks = BackgroundTasks()
        with patch("app.routers.cities.get_pool", return_value=pool_for(conn)):
            with self.assertRaises(HTTPException) as caught:
                await retry_city_discovery(uuid4(), tasks, "user")
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(len(tasks.tasks), 0)
