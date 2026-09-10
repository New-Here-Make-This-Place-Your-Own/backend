"""
The only place in the codebase that calls an LLM. Takes a POI the backend
has already selected (see services/curator.py) and turns it into a riddle.

Deliberately narrow prompt: the model is never asked to find or suggest a
place — only to phrase one we've already picked, using only the facts we
give it. This keeps output grounded and avoids the model inventing
locations or details that don't exist.
"""

import httpx

from app.config import settings

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# A small, cheap model is plenty for constrained rephrasing — this isn't a
# reasoning-heavy task. At weekly-per-user issuance frequency, real cost
# here is negligible regardless of which model you pick.
_MODEL = "anthropic/claude-haiku-4.5"

_SYSTEM_PROMPT = """You turn a single, already-selected place into a short riddle for a walking exploration game.

Rules, all mandatory:
- The answer must be the place described below.
- Do not mention the place's name anywhere in the riddle.
- Use only the facts provided. Do not invent details, history, or facts not given.
- Give enough clues that someone who explores or researches their city could reasonably identify the place.
- Maximum 80 words.
- Output only the riddle text. No preamble, no explanation, no quotation marks."""


async def generate_riddle(
    name: str,
    category: str | None,
    description: str | None,
    address: str | None = None,
    trusted_facts: str | None = None,
) -> str:
    facts = [f"Category: {category}" if category else None, description, f"Address: {address}" if address else None, trusted_facts]
    facts_block = "\n".join(f"- {f}" for f in facts if f)

    user_prompt = f"""Place (for your reference only — never mention this name in the riddle):
{name}

Known facts (use only these):
{facts_block or "- No additional facts available beyond the category."}

Write the riddle now."""

    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            _OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": _MODEL,
                "messages": [
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "max_tokens": 200,
                "temperature": 0.8,
            },
        )
        response.raise_for_status()
        data = response.json()

    return data["choices"][0]["message"]["content"].strip()
