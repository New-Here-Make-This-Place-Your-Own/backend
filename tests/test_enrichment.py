import unittest
from unittest.mock import AsyncMock, patch
import httpx
from app.clients.places import PlaceCandidate
from app.services.enrichment import choose_entity, structured_facts, wikipedia_context, enrich_place

PLACE = PlaceCandidate('id', 'Blue Penny Museum', -20.1609, 57.4975, 'museum', None, 'Port Louis, Mauritius', 'google')
def entity(qid='Q495247', name='Blue Penny Museum'):
    return {'id': qid, 'labels': {'en': {'value': name}}, 'sitelinks': {'enwiki': {'title': 'Blue Penny Museum'}}}
def claim(v, rank='normal', qualifiers=None):
    return {'rank': rank, 'qualifiers': qualifiers or {}, 'mainsnak': {'snaktype': 'value', 'datavalue': {'value': v}}}

class KnowledgeTests(unittest.IsolatedAsyncioTestCase):
    def test_nearby_name_match(self):
        e = entity()
        self.assertEqual(choose_entity(PLACE.name, [(e['id'], 99)], {e['id']: e}, 100), e)
        self.assertIsNone(choose_entity(PLACE.name, [(e['id'], 101)], {e['id']: e}, 100))

    def test_nearest_wrong_name_rejected(self):
        e = entity(name='Another Museum')
        self.assertIsNone(choose_entity(PLACE.name, [(e['id'], 1)], {e['id']: e}, 100))

    def test_alias_and_accents_match(self):
        e = entity(name='Musée différent')
        e['aliases'] = {'fr': [{'value': 'Blue Penny Museum'}]}
        self.assertEqual(choose_entity(PLACE.name, [(e['id'], 50)], {e['id']: e}, 100), e)

    def test_ambiguous_matching_entities_skipped(self):
        self.assertIsNone(choose_entity(PLACE.name, [('Q1', 1), ('Q2', 2)], {'Q1': entity('Q1'), 'Q2': entity('Q2')}, 100))

    def test_dates_precision_deprecated_and_related_labels(self):
        e = entity(); e['claims'] = {'P571': [claim({'time': '+1800-00-00T00:00:00Z', 'precision': 7}), claim({'time': '+2001-11-01T00:00:00Z', 'precision': 11})],
            'P84': [claim({'id': 'Q2'}, 'deprecated'), claim({'id': 'Q3'})],
            'P366': [claim({'id': 'Q4'}, qualifiers={'P582': [{}]})]}
        facts = structured_facts(e, {'Q2': entity(name='Wrong architect'), 'Q3': entity(name='Correct architect'), 'Q4': entity(name='sugar factory')})
        self.assertEqual(facts, ['Inception year: 2001.', 'Architect: Correct architect.', 'Former use: sugar factory.'])

    async def test_wikipedia_follows_sitelink_and_checks_backlink(self):
        page = {'title': PLACE.name, 'extract': 'First paragraph.\n\nSecond paragraph.\n\nThird paragraph.', 'pageprops': {'wikibase_item': 'Q495247'}}
        with patch('app.services.enrichment.get_json', AsyncMock(return_value={'query': {'pages': [page]}})) as get:
            result = await wikipedia_context(None, entity())
            self.assertEqual(result[0], 'First paragraph. Second paragraph.')
            self.assertEqual(get.call_args.args[2]['titles'], PLACE.name)
            page['pageprops']['wikibase_item'] = 'Q9'
            self.assertIsNone(await wikipedia_context(None, entity()))

    async def test_no_match_and_outage_are_optional(self):
        for result in ({'results': {'bindings': []}}, httpx.ConnectError('offline'), ValueError('invalid JSON')):
            get = AsyncMock(side_effect=result) if isinstance(result, Exception) else AsyncMock(return_value=result)
            with patch('app.services.enrichment.get_json', get):
                self.assertIsNone(await enrich_place(PLACE))

    async def test_end_to_end_free_knowledge_lookup(self):
        e = entity(); e['claims'] = {'P571': [claim({'time': '+2001-00-00T00:00:00Z', 'precision': 9})]}
        replies = [{'results': {'bindings': [{'item': {'value': 'http://www.wikidata.org/entity/Q495247'}, 'km': {'value': '0.05'}}]}},
                   {'entities': {'Q495247': e}},
                   {'query': {'pages': [{'title': PLACE.name, 'pageprops': {'wikibase_item': 'Q495247'}, 'extract': 'Museum context with no keyword gate.'}]}}]
        with patch('app.services.enrichment.get_json', AsyncMock(side_effect=replies)) as get:
            result = await enrich_place(PLACE)
            self.assertEqual(len(result.facts), 2)
            self.assertEqual(result.sources[1]['evidence'], 'wikipedia_sitelink')
            self.assertIn('Point(57.4975 -20.1609)', get.call_args_list[0].args[2]['query'])
            self.assertIn('"0.1"', get.call_args_list[0].args[2]['query'])
            self.assertTrue(all('openrouter' not in call.args[1] for call in get.call_args_list))

    async def test_retains_wikidata_when_wikipedia_unavailable(self):
        e = entity(); e['claims'] = {'P571': [claim({'time': '+2001-00-00T00:00:00Z', 'precision': 9})]}
        with patch('app.services.enrichment.get_json', AsyncMock(return_value={'results': {'bindings': [{'item': {'value': 'http://www.wikidata.org/entity/Q495247'}, 'km': {'value': '0.05'}}]}})), patch('app.services.enrichment.get_entities', AsyncMock(return_value={'Q495247': e})), patch('app.services.enrichment.wikipedia_context', AsyncMock(side_effect=httpx.ReadTimeout('offline'))):
            result = await enrich_place(PLACE)
            self.assertEqual(result.facts[0].text, 'Inception year: 2001.')
