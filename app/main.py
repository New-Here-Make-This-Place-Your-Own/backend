from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.db import connect, disconnect
from app.routers import cities, onboarding, places, quests


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect()
    yield
    await disconnect()


app = FastAPI(title="New Here API", lifespan=lifespan)

app.include_router(onboarding.router, prefix="/api/v1")
app.include_router(places.router, prefix="/api/v1")
app.include_router(cities.router, prefix="/api/v1")
app.include_router(quests.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}
