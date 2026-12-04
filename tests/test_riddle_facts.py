import json
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from app.clients.openrouter import generate_riddle

class RiddleFactTests(unittest.IsolatedAsyncioTestCase):
    async def call_model(self, text):
        response = MagicMock()
        response.json.return_value = {"choices": [{"message": {"content": text}}]}
        with patch("app.clients.openrouter.httpx.AsyncClient") as factory:
            client = factory.return_value.__aenter__.return_value
            client.post = AsyncMock(return_value=response)
            result = await generate_riddle("Tea Museum", "tea_store", None, "Marine Rd", '{"types":["tea_store","museum"]}')
        return result, client.post.call_args_list[0].kwargs["json"]

    async def test_model_receives_structured_facts_without_summary(self):
        result, body = await self.call_model("On Marine Road, leaves meet a museum. Where am I?")
        payload = json.loads(body["messages"][1]["content"].split("\n", 1)[1])
        self.assertNotIn("description", payload)
        self.assertEqual(payload["attributes"]["types"], ["tea_store", "museum"])
        self.assertNotIn("name", payload)
        self.assertIn("outside knowledge", body["messages"][0]["content"])

    async def test_rejects_invalid_riddles(self):
        for text in ("", "INSUFFICIENT_FACTS", "Visit Tea Museum today", "word " * 81):
            with self.subTest(text=text), self.assertRaises(ValueError):
                await self.call_model(text)

    async def test_place_name_is_not_used_to_invent_extra_facts(self):
        result, body = await self.call_model("On Marine Road, a tea store meets a museum. Where am I?")
        payload = json.loads(body["messages"][1]["content"].split("\n", 1)[1])
        self.assertNotIn("Tea Museum", body["messages"][1]["content"])
        self.assertEqual(payload["category"], "tea_store")

    async def test_free_router_requests_text_with_sufficient_token_budget(self):
        with patch("app.clients.openrouter.settings.riddle_model", "openrouter/free"):
            _, body = await self.call_model("On Marine Road, a museum awaits. Where am I?")
        self.assertEqual(body["model"], "openrouter/free")
        self.assertEqual(body["max_tokens"], 2048)
        self.assertEqual(body["reasoning"], {"enabled": False})
