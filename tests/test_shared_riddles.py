import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from fastapi import HTTPException
from app.services.curator import _get_or_generate_riddle, _select_candidate_place
from test_backend import connection

PLACE = {'id': 'p', 'name': 'Museum', 'category': 'museum', 'description': None,
         'address': 'Main Road', 'facts': '{}', 'source_references': [{'url': 'https://en.wikipedia.org/wiki/Museum'}]}

class SharedRiddleTests(unittest.IsolatedAsyncioTestCase):
    async def test_cache_hit_preserves_provenance_without_model_call(self):
        conn = connection()
        conn.fetchrow.return_value = {'riddle': 'Shared riddle?', 'source_references': '[{"url":"source"}]'}
        with patch('app.services.curator.generate_riddle', AsyncMock()) as generate:
            result = await _get_or_generate_riddle(conn, PLACE)
        self.assertEqual(result, conn.fetchrow.return_value)
        generate.assert_not_awaited()
        self.assertEqual(conn.execute.await_count, 1)

    async def test_cache_miss_saves_validated_text_sources_and_model(self):
        conn = connection()
        conn.fetchrow.return_value = None
        with patch('app.services.curator.generate_riddle', AsyncMock(return_value='Where am I?')) as generate:
            result = await _get_or_generate_riddle(conn, PLACE)
        generate.assert_awaited_once()
        self.assertEqual(result['riddle'], 'Where am I?')
        write = conn.execute.call_args.args
        self.assertIn('insert into place_riddles', write[0])
        self.assertEqual(write[1:4], ('p', result['riddle'], result['source_references']))

    async def test_generation_failure_does_not_poison_cache(self):
        conn = connection()
        conn.fetchrow.return_value = None
        with patch('app.services.curator.generate_riddle', AsyncMock(side_effect=ValueError('bad riddle'))):
            with self.assertRaises(HTTPException):
                await _get_or_generate_riddle(conn, PLACE)
        self.assertEqual(conn.execute.await_count, 1)

    async def test_cached_google_candidate_skips_network_research(self):
        conn = connection()
        conn.fetch.return_value = [{**PLACE, 'source': 'google', 'external_id': 'google-id', 'cached_riddle': 'Cached?'}]
        with patch('app.services.curator.GooglePlacesClient.get_details', AsyncMock()) as details, patch('app.services.curator.enrich_place', AsyncMock()) as enrich:
            result = await _select_candidate_place(conn, 'another-user', 'city', ['history'])
        self.assertEqual(result['id'], 'p')
        details.assert_not_awaited()
        enrich.assert_not_awaited()

