import asyncio
import json
import logging

from conftest import bearer

from app import demo
from app.config import get_settings
from app.db import create_client
from app.logs import JsonFormatter


def test_health_lists_the_three_nodes(api):
    r = api.get("/health")
    assert r.status_code == 200 and len(r.json()["database"]["nodes"]) == 3


def test_every_response_carries_a_request_id(api):
    r = api.get("/no-existe", headers={"X-Request-ID": "prueba-12345"})
    assert r.status_code == 404
    assert r.headers["X-Request-ID"] == r.json()["error"]["request_id"] == "prueba-12345"
    assert api.get("/no-existe", headers={"X-Request-ID": "x\"; drop"}).headers["X-Request-ID"] != "x\"; drop"


def test_logs_are_json_and_hide_secrets():
    record = logging.LogRecord("x", 20, "", 0, "hola", None, None)
    record.fields = {"password": "secreta", "route": "/a"}
    line = json.loads(JsonFormatter().format(record))
    assert line["password"] == "***" and line["route"] == "/a" and "secreta" not in json.dumps(line)


def test_usage_counts_requests_users_and_errors(api, user, admin):
    api.get("/resorts", headers=bearer(user))
    api.get("/analytics/overview", headers=bearer(user))
    api.get("/analytics/resorts/nada/conditions", headers=bearer(user))
    r = api.get("/admin/usage", headers=bearer(admin)).json()
    routes = {e["route"]: e for e in r["endpoints"]}
    assert routes["/analytics/overview"]["requests"] == 1
    assert routes["/analytics/resorts/{resort_id}/conditions"]["error_pct"] == 100
    assert any(u["email"] == "ana@example.com" for u in r["users"])
    assert api.get("/admin/usage", headers=bearer(user)).status_code == 403


def test_cors_only_allows_our_web(api):
    def allowed(origin):
        return api.get("/resorts", headers={"Origin": origin}).headers.get("access-control-allow-origin")
    assert allowed("http://localhost:3000") == "http://localhost:3000"
    assert allowed("https://otra-web.example") is None


def test_demo_data_never_mixes_with_real_data(api, mongo, admin):
    real = {"resort_id": "cerler", "date": "2026-12-01", "level": 2}
    mongo.crowds.insert_one(dict(real))

    async def load():
        async with create_client() as client:
            return await demo.load(client[get_settings().mongo_db])

    assert "crowds" not in asyncio.run(load())
    assert mongo.crowds.count_documents({"demo": True}) == 0
    assert mongo.weather_daily.count_documents({"demo": True}) > 0
    r = api.get("/analytics/overview", headers=bearer(admin)).json()
    assert r["demo"] is True and {i["light"]["color"] for i in r["items"]} >= {"unknown", "red"}
    raw = api.get("/admin/data/weather_daily?resort_id=cerler&limit=2", headers=bearer(admin)).json()
    assert len(raw["items"]) == 2 and raw["total"] > 40
