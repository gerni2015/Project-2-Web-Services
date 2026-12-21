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


def _lines(caplog, message):
    return [r.fields for r in caplog.records if r.getMessage() == message]


def test_page_views_say_who_opened_what(api, user, caplog):
    view = {"page": "estacion", "detail": "cerler", "visit": "abc12345"}
    with caplog.at_level("INFO", logger="pyrenees"):
        assert api.post("/views", json=view).status_code == 204
        assert api.post("/views", json={**view, "page": "mapa", "detail": None}, headers=bearer(user)).status_code == 204
        assert api.post("/views", json={**view, "page": "<script>"}).status_code == 400
    anonymous, ana = _lines(caplog, "page_view")
    assert anonymous["page"] == "estacion" and anonymous["detail"] == "cerler" and anonymous["user"] is None
    assert ana["page"] == "mapa" and ana["user"] == "ana@example.com" and ana["role"] == "user"
    assert _lines(caplog, "request") == []  # no cuenta como uso de la API


def test_request_logs_say_the_user_and_the_load_test(api, user, caplog):
    with caplog.at_level("INFO", logger="pyrenees"):
        api.get("/resorts", headers={"X-Load-Test": "con-cache-50"})
        api.get("/analytics/overview", headers={**bearer(user), "X-Load-Test": "con espacios"})
    load, ana = _lines(caplog, "request")
    assert load["test"] == "con-cache-50" and load["user"] is None
    assert ana["test"] is None and ana["user"] == "ana@example.com"


def test_every_endpoint_has_examples_in_openapi(api):
    docs = api.get("/openapi.json").json()
    without = []
    for path, methods in docs["paths"].items():
        for method, op in methods.items():
            good = next(r for code, r in op["responses"].items() if code.startswith("2"))
            if not all("example" in c for c in good.get("content", {}).values()):
                without.append(f"{method} {path}: respuesta")
            if body := op.get("requestBody"):
                schema = docs["components"]["schemas"][body["content"]["application/json"]["schema"]["$ref"].split("/")[-1]]
                if not any("examples" in field for field in schema["properties"].values()):
                    without.append(f"{method} {path}: envio")
    assert without == []


def test_admins_see_the_raw_data_of_traffic_and_chargers(api, mongo, admin):
    mongo.traffic_incidents.insert_many([
        {"source": "dgt", "incident_id": str(n), "resorts": [{"id": r, "km": 3}], "started_at": None}
        for n, r in enumerate(["cerler", "grandvalira"])])
    mongo.charging_points.insert_one({"site_id": "1", "name": "Uno", "location": {"type": "Point", "coordinates": [0.5, 42.5]}})
    everything = api.get("/admin/data/traffic_incidents", headers=bearer(admin)).json()
    cerler = api.get("/admin/data/traffic_incidents?resort_id=cerler", headers=bearer(admin)).json()
    assert everything["total"] == 2 and [i["incident_id"] for i in cerler["items"]] == ["0"]
    assert api.get("/admin/data/charging_points", headers=bearer(admin)).json()["items"][0]["name"] == "Uno"
