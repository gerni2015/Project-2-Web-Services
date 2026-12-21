"""El ETL del tiempo, con Open-Meteo simulado: los tests no salen a internet."""
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from conftest import bearer, run_etl, wait_run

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
    run = run_etl(api, admin, "meteo")
    assert (run["status"], run["fetched"], run["saved"], run["trigger"]) == ("ok", 36, 36, "manual")
    now = api.get("/analytics/resorts/cerler/conditions").json()  # la cache se ha vaciado
    assert now["weather"] == {"snow_depth_cm": 58, "snowfall_cm": 5.1, "temp_min_c": -5, "temp_max_c": 1, "wind_max_kmh": 20}
    assert mongo.weather_daily.count_documents({"demo": {"$exists": True}}) == 0
    assert "meteo" not in api.get("/analytics/overview").json()["demo_sources"]


def test_running_twice_does_not_duplicate(api, mongo, admin, meteo):
    for _ in range(2):
        assert run_etl(api, admin, "meteo")["status"] == "ok"
    assert mongo.weather_daily.count_documents({}) == 36
    assert len(meteo[0]) == 2 and len(meteo[0][0]["latitude"].split(",")) == 12  # una peticion para todas
    assert api.get("/etl/meteo/history", headers=bearer(admin)).json()["total"] == 2
    assert api.get("/etl/meteo/results", headers=bearer(admin)).json()["total"] == 36


def test_past_days_are_observed_and_odd_values_are_empty():
    docs = [d for d in etl.transform_weather(answer(), today(), datetime.now(UTC)) if d["resort_id"] == "cerler"]
    assert [d["kind"] for d in docs] == ["observed", "forecast", "forecast"]
    assert docs[2]["snow_depth_cm"] is None and docs[2]["wind_max_kmh"] is None and docs[2]["temp_min_c"] == -6


@pytest.mark.parametrize("bad", [
    [httpx.ConnectError("sin red"), httpx.ConnectError("sin red")], [httpx.Response(429), httpx.Response(429)],
    [httpx.Response(404)],
    [httpx.Response(200, text="<html>")], [httpx.Response(200, json=answer()[:3])],
    [httpx.Response(200, json=[{"daily": {}}] * 12)]])
def test_a_failure_keeps_the_previous_data(api, mongo, admin, meteo, bad):
    run_etl(api, admin, "meteo")
    meteo[1].extend(bad)
    last = run_etl(api, admin, "meteo")
    assert last["status"] == "error" and last["error"] and last["saved"] == 0 and last["finished_at"]
    assert mongo.weather_daily.count_documents({}) == 36
    health = api.get("/health").json()["sources"]["meteo"]
    assert health["status"] == "error" and health["last_success"]
    assert health["last_error"] == {"at": last["started_at"], "message": last["error"]}


@pytest.mark.parametrize("status", [503, 429])
def test_retries_a_passing_failure(api, admin, meteo, status):
    meteo[1].append(httpx.Response(status))
    assert run_etl(api, admin, "meteo")["status"] == "ok" and len(meteo[0]) == 2


def test_a_client_error_is_not_retried(api, admin, meteo):
    meteo[1].append(httpx.Response(404))
    assert run_etl(api, admin, "meteo")["status"] == "error" and len(meteo[0]) == 1


def test_run_answers_202_at_once_with_the_run_id(api, mongo, admin, meteo):
    r = api.post("/etl/meteo/run", headers=bearer(admin))
    assert r.status_code == 202
    body = r.json()
    assert body["status"] == "running" and body["source"] == "meteo" and body["run_id"]
    wait_run(api, admin, "meteo", body["run_id"])
    run = api.get("/etl/meteo/history", headers=bearer(admin)).json()["items"][0]
    assert run["_id"] == body["run_id"] and run["status"] == "ok"
    assert run["finished_at"] >= run["started_at"] and run["duration_ms"] >= 0


def test_results_bring_the_last_run_and_the_data(api, admin, meteo):
    assert api.get("/etl/meteo/results", headers=bearer(admin)).json()["last_run"] is None
    run = run_etl(api, admin, "meteo")
    results = api.get("/etl/meteo/results", headers=bearer(admin)).json()
    assert results["last_run"]["_id"] == run["run_id"] and results["total"] == 36


def test_health_has_no_error_until_one_happens(api, admin, meteo):
    run_etl(api, admin, "meteo")
    assert api.get("/health").json()["sources"]["meteo"]["last_error"] is None


def test_a_run_left_running_is_closed_as_interrupted(api, mongo, admin, meteo):
    old = datetime.now(UTC) - timedelta(hours=1)
    mongo.etl_runs.insert_one({"source": "meteo", "trigger": "manual", "started_at": old, "status": "running"})
    run_etl(api, admin, "meteo")
    left = mongo.etl_runs.find_one({"started_at": old})
    assert left["status"] == "error" and "interrumpida" in left["error"]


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


def fail_three_times(api, admin, meteo):
    meteo[1].extend([httpx.Response(404)] * 3)  # un 404 no se reintenta: una llamada por ejecucion
    for _ in range(3):
        assert run_etl(api, admin, "meteo")["status"] == "error"
    assert len(meteo[0]) == 3


def test_after_three_failures_the_source_is_paused(api, mongo, admin, meteo):
    fail_three_times(api, admin, meteo)
    r = api.post("/etl/meteo/run", headers=bearer(admin))
    assert r.status_code == 503 and r.json()["error"]["code"] == "source_paused"
    assert 0 < int(r.headers["Retry-After"]) <= 30 * 60
    assert len(meteo[0]) == 3  # no se la ha llamado
    health = api.get("/health").json()["sources"]["meteo"]
    assert health["circuit"] == "open" and health["paused_until"]


def test_after_the_pause_one_trial_call_closes_it_if_it_works(api, mongo, admin, meteo):
    fail_three_times(api, admin, meteo)
    # pasan 31 minutos
    for run in mongo.etl_runs.find():
        mongo.etl_runs.update_one({"_id": run["_id"]}, {"$set": {"started_at": run["started_at"] - timedelta(minutes=31)}})
    assert api.get("/health").json()["sources"]["meteo"]["circuit"] == "half_open"
    assert run_etl(api, admin, "meteo")["status"] == "ok" and len(meteo[0]) == 4
    health = api.get("/health").json()["sources"]["meteo"]
    assert health["circuit"] == "closed" and health["paused_until"] is None


def test_one_success_in_between_keeps_it_closed(api, admin, meteo):
    meteo[1].extend([httpx.Response(404), httpx.Response(404), httpx.Response(200, json=answer()), httpx.Response(404)])
    assert [run_etl(api, admin, "meteo")["status"] for _ in range(4)] == ["error", "error", "ok", "error"]
    last = api.post("/etl/meteo/run", headers=bearer(admin))
    assert last.status_code == 202
    wait_run(api, admin, "meteo", last.json()["run_id"])


def test_the_scheduler_waits_out_the_pause():
    now = datetime.now(UTC)
    paused = {"status": "error", "last_run": now, "paused_until": now + timedelta(minutes=30)}
    assert etl.wait_seconds(paused, now) == 1800
    assert etl.wait_seconds({**paused, "paused_until": None}, now) == 300


def test_on_start_a_paused_source_is_tried_once():
    now = datetime.now(UTC)
    paused = {"status": "error", "last_run": now, "paused_until": now + timedelta(minutes=30)}
    assert etl.due(paused, now, None, starting=True)
    assert not etl.due(paused, now, None, starting=False)
    fresh = {"status": "ok", "last_run": now, "paused_until": None}
    assert not etl.due(fresh, now, None, starting=True)  # sin pausa, espera su turno como siempre
