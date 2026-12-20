"""El ETL del tiempo, con Open-Meteo simulado: los tests no salen a internet."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import bearer

from app import etl, external
from app.analytics import today
from app.resorts import RESORTS

REAL = httpx.AsyncClient


def answer(**changes):
    days = [(today() + timedelta(days=i)).isoformat() for i in (-1, 0, 1)]
    daily = {"time": days, "snowfall_sum": [0.0, 5.11, 2], "snow_depth_mean": [0.55, 0.58, None],
             "temperature_2m_min": [-3.4, -5, -6], "temperature_2m_max": [3.4, 1, 0],
             "wind_speed_10m_max": [18.4, 20, 9999], **changes}
    return [{"daily": daily} for _ in RESORTS]


@pytest.fixture
def meteo(monkeypatch):
    calls, replies = [], []

    def handle(request):
        calls.append(request.url.params)
        reply = replies.pop(0) if replies else httpx.Response(200, json=answer())
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle)))
    return calls, replies


def test_replaces_the_examples_and_reaches_the_web(api, mongo, admin, meteo):
    mongo.weather_daily.insert_many([
        {"resort_id": "cerler", "date": d, "kind": "forecast", "snow_depth_cm": 999, "demo": True}
        for d in (today().isoformat(), "2026-01-01")])
    assert api.get("/analytics/resorts/cerler/conditions").json()["weather"]["snow_depth_cm"] == 999
    run = api.post("/etl/meteo/run", headers=bearer(admin)).json()
    assert (run["status"], run["saved"], run["trigger"]) == ("ok", 36, "manual")
    now = api.get("/analytics/resorts/cerler/conditions").json()  # la cache se ha vaciado
    assert now["weather"] == {"snow_depth_cm": 58, "snowfall_cm": 5.1, "temp_min_c": -5, "temp_max_c": 1, "wind_max_kmh": 20}
    assert mongo.weather_daily.count_documents({"demo": {"$exists": True}}) == 0
    assert "meteo" not in api.get("/analytics/overview").json()["demo_sources"]


def test_running_twice_does_not_duplicate(api, mongo, admin, meteo):
    for _ in range(2):
        assert api.post("/etl/meteo/run", headers=bearer(admin)).status_code == 200
    assert mongo.weather_daily.count_documents({}) == 36
    assert len(meteo[0]) == 2 and len(meteo[0][0]["latitude"].split(",")) == 12  # una peticion para todas
    assert api.get("/etl/meteo/history", headers=bearer(admin)).json()["total"] == 2
    assert api.get("/etl/meteo/results", headers=bearer(admin)).json()["total"] == 36


def test_past_days_are_observed_and_odd_values_are_empty():
    docs = [d for d in etl.transform_weather(answer(), today(), datetime.now(UTC)) if d["resort_id"] == "cerler"]
    assert [d["kind"] for d in docs] == ["observed", "forecast", "forecast"]
    assert docs[2]["snow_depth_cm"] is None and docs[2]["wind_max_kmh"] is None and docs[2]["temp_min_c"] == -6


@pytest.mark.parametrize("bad", [
    [httpx.ConnectError("sin red"), httpx.ConnectError("sin red")], [httpx.Response(429)],
    [httpx.Response(200, text="<html>")], [httpx.Response(200, json=answer()[:3])],
    [httpx.Response(200, json=[{"daily": {}}] * 12)]])
def test_a_failure_keeps_the_previous_data(api, mongo, admin, meteo, bad):
    api.post("/etl/meteo/run", headers=bearer(admin))
    meteo[1].extend(bad)
    r = api.post("/etl/meteo/run", headers=bearer(admin))
    assert r.status_code == 502 and r.json()["error"]["code"] == "source_unavailable"
    assert mongo.weather_daily.count_documents({}) == 36
    last = api.get("/etl/meteo/history", headers=bearer(admin)).json()["items"][0]
    assert last["status"] == "error" and last["error"]
    health = api.get("/health").json()["sources"]["meteo"]
    assert health["status"] == "error" and health["last_success"]


def test_retries_a_passing_failure(api, admin, meteo):
    meteo[1].append(httpx.Response(503))
    assert api.post("/etl/meteo/run", headers=bearer(admin)).status_code == 200 and len(meteo[0]) == 2


def test_only_admins_and_known_sources(api, user, admin, meteo):
    assert api.post("/etl/meteo/run").status_code == 401
    assert api.post("/etl/meteo/run", headers=bearer(user)).status_code == 403
    assert api.post("/etl/otra/run", headers=bearer(admin)).status_code == 400
    assert meteo[0] == []


def test_not_twice_at_the_same_time(api, admin, meteo):
    from redis import Redis

    from app.config import get_settings
    Redis.from_url(get_settings().redis_url).set("etl:meteo", "1", ex=60)
    assert api.post("/etl/meteo/run", headers=bearer(admin)).status_code == 409 and meteo[0] == []


def test_scheduler_waits_an_hour_or_five_minutes_after_a_failure():
    now = datetime.now(UTC)
    assert etl.wait_seconds({"status": "never", "last_run": None}, now) == 0
    assert etl.wait_seconds({"status": "ok", "last_run": now}, now) == 3600
    assert etl.wait_seconds({"status": "error", "last_run": now}, now) == 300
    assert etl.wait_seconds({"status": "ok", "last_run": now - timedelta(hours=2)}, now) == 0
