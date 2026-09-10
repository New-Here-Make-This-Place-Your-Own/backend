import asyncpg

# Match normalized name and country as well as spatial proximity.
_DEDUP_RADIUS_M = 15_000


async def get_or_create_city(
    conn: asyncpg.Connection,
    name: str,
    country: str,
    latitude: float,
    longitude: float,
) -> tuple[str, str, bool]:
    """Returns (city_id, status, was_created)."""

    name = " ".join(name.split())
    country = " ".join(country.split())
    async with conn.transaction():
        await conn.execute("select pg_advisory_xact_lock(hashtextextended($1, 1))", name.lower() + ":" + country.lower())
        existing = await conn.fetchrow(
            """
            select id, status
            from cities
            where lower(name) = lower($4) and lower(country) = lower($5)
            and ST_DWithin(
                location,
                ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography,
                $3
            )
            order by ST_Distance(
                location,
                ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
            ) asc
            limit 1
            """,
            longitude,
            latitude,
            _DEDUP_RADIUS_M,
            name,
            country,
        )

        if existing:
            return str(existing["id"]), existing["status"], False

        row = await conn.fetchrow(
            """
            insert into cities (name, country, latitude, longitude, location, status)
            values ($1, $2, $3, $4, ST_SetSRID(ST_MakePoint($4, $3), 4326)::geography, 'initializing')
            returning id, status
            """,
            name,
            country,
            latitude,
            longitude,
        )
        return str(row["id"]), row["status"], True
