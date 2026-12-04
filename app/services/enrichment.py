"""Optional request-local Wikidata/Wikipedia enrichment. No LLM calls."""
import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
import logging
import math
import re
import unicodedata
from urllib.parse import quote
import httpx
from app.clients.places import PlaceCandidate
from app.config import settings

logger = logging.getLogger(__name__)
QID = re.compile(r"Q[1-9][0-9]*\Z")
PROPERTIES = {"P31": "Type", "P84": "Architect", "P149": "Architectural style", "P366": "Use", "P1435": "Heritage designation"}

@dataclass(frozen=True)
class EnrichedFact:
    text: str
    source_url: str

@dataclass(frozen=True)
class Enrichment:
    facts: tuple[EnrichedFact, ...]
    sources: tuple[dict, ...]

def normalize(text):
    text = unicodedata.normalize("NFKD", text.casefold())
    words = re.findall(r"\w+", "".join(c for c in text if not unicodedata.combining(c)))
    return " ".join(w for w in words if w not in {"the", "of", "de", "du", "des", "le", "la", "les", "l", "and", "et"})

def similarity(a, b):
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return 0
    left, right = set(a.split()), set(b.split())
    return max(len(left & right) / len(left | right), SequenceMatcher(None, a, b).ratio())

def choose_entity(name, candidates, entities, radius):
    ranked = []
    for qid, distance in candidates:
        if not math.isfinite(distance) or not 0 <= distance <= radius:
            continue
        entity = entities.get(qid, {})
        names = [v.get("value", "") for lang, v in entity.get("labels", {}).items() if lang in ("en", "fr")]
        names += [v.get("value", "") for lang, values in entity.get("aliases", {}).items() if lang in ("en", "fr") for v in values]
        score = max((similarity(name, label) for label in names), default=0)
        if score >= .8:
            ranked.append((score, distance, qid, entity))
    ranked.sort(key=lambda r: (-r[0], r[1], r[2]))
    if not ranked or (len(ranked) > 1 and ranked[0][0] - ranked[1][0] < .05):
        return None
    return ranked[0][3]

async def get_json(client, url, params):
    response = await client.get(url, params=params)
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("Invalid Wikimedia response")
    return data

async def get_entities(client, ids):
    if not ids:
        return {}
    data = await get_json(client, "https://www.wikidata.org/w/api.php", {"action": "wbgetentities", "format": "json",
        "ids": "|".join(ids[:50]), "props": "labels|aliases|claims|sitelinks", "languages": "en|fr"})
    return data.get("entities", {})

def claims(entity, prop):
    rows = [c for c in entity.get("claims", {}).get(prop, []) if c.get("rank") != "deprecated" and c.get("mainsnak", {}).get("snaktype") == "value"]
    return [c for c in rows if c.get("rank") == "preferred"] or rows

def value(claim):
    return claim.get("mainsnak", {}).get("datavalue", {}).get("value")

def label(entity):
    return next((entity.get("labels", {}).get(lang, {}).get("value") for lang in ("en", "fr") if entity.get("labels", {}).get(lang, {}).get("value")), None)

def structured_facts(entity, related):
    facts = []
    for prop, name in (("P571", "Inception"), ("P1619", "Official opening")):
        for claim in claims(entity, prop):
            v = value(claim)
            if isinstance(v, dict) and v.get("precision", 0) >= 9 and re.match(r"\+\d{4}-", v.get("time", "")):
                facts.append(f"{name} year: {v['time'][1:5]}.")
    for prop, name in PROPERTIES.items():
        for claim in claims(entity, prop):
            v = value(claim)
            resolved = label(related.get(v.get("id"), {})) if isinstance(v, dict) else None
            if resolved:
                prefix = "Former " if "P582" in claim.get("qualifiers", {}) else ""
                facts.append(f"{prefix}{name.lower() if prefix else name}: {resolved}.")
    return list(dict.fromkeys(facts))[:12]

async def wikipedia_context(client, entity):
    for lang in ("en", "fr"):
        title = entity.get("sitelinks", {}).get(lang + "wiki", {}).get("title")
        if not title:
            continue
        data = await get_json(client, f"https://{lang}.wikipedia.org/w/api.php", {"action": "query", "format": "json", "formatversion": 2,
            "prop": "extracts|pageprops", "titles": title, "exintro": 1, "explaintext": 1, "exlimit": 1, "redirects": 1, "ppprop": "wikibase_item"})
        for page in data.get("query", {}).get("pages", []):
            if page.get("pageprops", {}).get("wikibase_item") != entity.get("id"):
                continue
            text = "\n\n".join(p.strip() for p in page.get("extract", "").split("\n") if p.strip())
            text = "\n\n".join(text.split("\n\n")[:2])
            if text:
                title = page.get("title", title)
                return " ".join(text.split()[:350]), f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'), safe='')}", title
    return None

def reference(url, title, kind):
    return {"url": url, "title": title, "retrieved_at": datetime.now(timezone.utc).isoformat(), "evidence": kind}

async def enrich_place(place: PlaceCandidate) -> Enrichment | None:
    lat, lon = place.latitude, place.longitude
    if not isinstance(lat, (float, int)) or not isinstance(lon, (float, int)):
        return None
    if not math.isfinite(lat) or not math.isfinite(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    radius = settings.wikidata_match_radius_m
    query = f'''PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX bd: <http://www.bigdata.com/rdf#>
PREFIX geo: <http://www.opengis.net/ont/geosparql#>
SELECT ?item (MIN(?distance) AS ?km) WHERE {{ SERVICE wikibase:around {{
?item wdt:P625 ?coord . bd:serviceParam wikibase:center "Point({lon} {lat})"^^geo:wktLiteral .
bd:serviceParam wikibase:radius "{radius / 1000}" . bd:serviceParam wikibase:distance ?distance .
}} }} GROUP BY ?item ORDER BY ?km ?item LIMIT 50'''
    facts, sources = [], []
    try:
        # Leave room for Google Details and the outer curator deadline so an
        # optional lookup timeout still reaches the structured-fields fallback.
        async with asyncio.timeout(min(settings.enrichment_timeout_seconds, 10)):
            async with httpx.AsyncClient(timeout=6, headers={"User-Agent": "NewHere/1.0 (POI knowledge lookup)", "Accept": "application/json"}) as client:
                data = await get_json(client, "https://query.wikidata.org/sparql", {"query": query, "format": "json"})
                candidates = []
                for row in data.get("results", {}).get("bindings", []):
                    qid = row.get("item", {}).get("value", "").rsplit("/", 1)[-1]
                    if QID.fullmatch(qid):
                        candidates.append((qid, float(row["km"]["value"]) * 1000))
                entity = choose_entity(place.name, candidates, await get_entities(client, [qid for qid, _ in candidates]), radius)
                if entity is None:
                    return None
                
                url = "https://www.wikidata.org/wiki/" + entity["id"]
                sources.append(reference(url, label(entity) or entity["id"], "wikidata"))
                facts.extend(EnrichedFact(t, url) for t in structured_facts(entity, {}))
                ids = list(dict.fromkeys(v["id"] for prop in PROPERTIES for claim in claims(entity, prop)
                    if isinstance((v := value(claim)), dict) and QID.fullmatch(v.get("id", ""))))
                try:
                    related = await get_entities(client, ids)
                    facts[:] = [EnrichedFact(t, url) for t in structured_facts(entity, related)]
                except (httpx.HTTPError, ValueError):
                    pass
                context = await wikipedia_context(client, entity)
                if context:
                    text, wiki_url, title = context
                    facts.append(EnrichedFact(text, wiki_url))
                    sources.append(reference(wiki_url, title, "wikipedia_sitelink"))
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError):
        logger.debug("Optional knowledge lookup unavailable for %s", place.external_id)
    return Enrichment(tuple(facts), tuple(sources)) if facts else None
