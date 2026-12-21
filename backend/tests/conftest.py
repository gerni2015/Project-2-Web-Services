"""Los tests usan el MongoDB y el Redis reales de Docker, en una base de datos aparte."""
import asyncio
import threading
import time

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient
from redis import Redis

from app import bootstrap, usage
from app.config import get_settings
from app.cache import create_redis
from app.db import create_client
from app.ingestion.server import serve
from app.main import app

PASSWORD = "una-clave-larga"


@pytest.fixture(scope="session")
def mongo():
    settings = get_settings()
    assert settings.mongo_db.endswith("_test"), "los tests borran la base de datos: usa una que acabe en _test"
    client = MongoClient(settings.mongo_url, tz_aware=True)
    client.drop_database(settings.mongo_db)

    async def prepare():
        async with create_client() as c:
            await bootstrap.prepare(c[settings.mongo_db])

    asyncio.run(prepare())
    yield client[settings.mongo_db]
    client.drop_database(settings.mongo_db)


@pytest.fixture(scope="session")
def ingestion(mongo):
    """El servicio de ingesta (gRPC) de verdad, en un hilo aparte con su propio bucle: sin contenedor."""
    settings, ready, box = get_settings(), threading.Event(), {}

    def main():
        async def go():
            async with create_client() as client:
                box["server"] = await serve(client[settings.mongo_db], create_redis(), settings.ingestion_port)
                ready.set()
                await box["server"].wait_for_termination()
        box["loop"] = asyncio.new_event_loop()
        box["loop"].run_until_complete(go())

    thread = threading.Thread(target=main, daemon=True)
    thread.start()
    assert ready.wait(15), "no ha arrancado el servicio de ingesta"
    yield box
    asyncio.run_coroutine_threadsafe(box["server"].stop(None), box["loop"]).result(10)
    thread.join(10)


@pytest.fixture(scope="session")
def api(mongo, ingestion):
    with TestClient(app) as client:
        yield client


@pytest.fixture(autouse=True)
def clean(mongo):
    """Cada test empieza solo con el administrador y las estaciones."""
    usage._buffer.clear()  # estadisticas del test anterior aun sin guardar
    for name in mongo.list_collection_names():
        if name == "users":
            mongo.users.delete_many({"email": {"$ne": get_settings().admin_email}})
        elif name != "resorts":
            mongo[name].delete_many({})
    Redis.from_url(get_settings().redis_url).flushdb()


def login(api, email, password=PASSWORD):
    response = api.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def wait_run(api, admin, source: str, run_id: str) -> dict:
    """Espera a que acabe una ejecucion del servicio de ingesta y la devuelve (GET /runs/{id}, por gRPC)."""
    for _ in range(300):
        run = api.get(f"/etl/{source}/runs/{run_id}", headers=bearer(admin)).json()
        if run["status"] != "running":
            return run
        time.sleep(0.05)
    raise AssertionError("la ejecucion no ha acabado en 15 s")


def run_etl(api, admin, source: str) -> dict:
    """Lanza un ETL a mano y devuelve su ejecucion, ya acabada.

    La API contesta 202 y el servicio de ingesta lo ejecuta aparte; el test espera a que acabe.
    """
    started = api.post(f"/etl/{source}/run", headers=bearer(admin))
    assert started.status_code == 202, started.text
    return wait_run(api, admin, source, started.json()["run_id"])


@pytest.fixture
def user(api):
    api.post("/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Ana"})
    return login(api, "ana@example.com")


@pytest.fixture
def admin(api):
    return login(api, get_settings().admin_email, get_settings().admin_password)
