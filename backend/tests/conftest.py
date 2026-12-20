"""Los tests usan el MongoDB y el Redis reales de Docker, en una base de datos aparte."""
import asyncio

import pytest
from fastapi.testclient import TestClient
from pymongo import MongoClient
from redis import Redis

from app import bootstrap, usage
from app.config import get_settings
from app.db import create_client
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
def api(mongo):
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


def run_etl(api, admin, source: str) -> dict:
    """Lanza un ETL a mano y devuelve su ejecucion, ya acabada.

    La API contesta 202 y lo ejecuta en segundo plano; el cliente de los tests espera a que acabe.
    """
    started = api.post(f"/etl/{source}/run", headers=bearer(admin))
    assert started.status_code == 202, started.text
    run = api.get(f"/etl/{source}/results", headers=bearer(admin)).json()["last_run"]
    assert run["_id"] == started.json()["run_id"]
    return run


@pytest.fixture
def user(api):
    api.post("/auth/register", json={"email": "ana@example.com", "password": PASSWORD, "name": "Ana"})
    return login(api, "ana@example.com")


@pytest.fixture
def admin(api):
    return login(api, get_settings().admin_email, get_settings().admin_password)
