"""El ETL de pistas, con LiftRadar simulado: los tests no salen a internet."""
from datetime import UTC, datetime

import httpx
import pytest
from conftest import bearer

from app import etl, external
from app.analytics import today
from app.resorts import RESORTS

REAL = httpx.AsyncClient
CHECKED = "2026-12-20T13:41:41.861390+01:00"


def entry(resort_id, **changes):
    """Una estacion del indice de LiftRadar, como la de Baqueira el 20 de diciembre."""
    return {
        "id": resort_id, "country": "es", "name": resort_id, "status": "open", "checked_at": CHECKED,
        "lifts": {"open": 16, "total": 36},
        "slopes": {"open": 36, "total": 133, "open_km": 53.4, "total_km": 175, "open_km_estimated": True},
        "avalanche": {"danger_level": 2, "danger": "moderate"},
        "source_details": {"conditions": [{"url": "https://www.baqueira.es/", "attribution_required": None},
                                          {"url": "https://www.intermaps.com/", "attribution_required": False}]},
        **changes}


def index(*entries):
    entries = entries or [entry(r["_id"]) for r in RESORTS]
    return {"generated_at": CHECKED, "resorts": [entry("hintertux", country="at"), *entries]}


@pytest.fixture
def liftradar(monkeypatch):
    calls, replies = [], []

    def handle(request):
        calls.append(request)
        reply = replies.pop(0) if replies else httpx.Response(200, json=index())
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle), **kw))
    return calls, replies


def transform(*entries):
    return {d["resort_id"]: d for d in etl.transform_slopes(index(*entries)["resorts"], today(), datetime.now(UTC))}


def test_saves_our_resorts_and_replaces_the_examples(api, mongo, admin, liftradar):
    mongo.resort_status.insert_one({"resort_id": "cerler", "measured_at": datetime.now(UTC), "is_open": False,
                                    "demo": True})
    run = api.post("/etl/pistas/run", headers=bearer(admin)).json()
    assert (run["status"], run["saved"]) == ("ok", 12)  # la de fuera (hintertux) no se guarda
    doc = mongo.resort_status.find_one({"resort_id": "baqueira-beret"})
    assert (doc["is_open"], doc["slopes_open"], doc["slopes_total"], doc["slopes_open_pct"]) == (True, 36, 133, 27.1)
    assert (doc["lifts_open"], doc["lifts_total"]) == (16, 36)
    assert (doc["slopes_open_km"], doc["slopes_total_km"], doc["avalanche_level"]) == (53.4, 175, 2)
    assert doc["credits"] == ["https://www.baqueira.es/"]
    assert doc["measured_at"] == datetime(2026, 12, 20, 12, 41, 41, 861000, tzinfo=UTC)
    assert mongo.resort_status.count_documents({"demo": True}) == 0
    assert api.get("/analytics/resorts/baqueira-beret/conditions").json()["slopes"]["slopes_open"] == 36
    assert liftradar[0][0].headers["user-agent"].startswith("pyrenees-snow/")


def test_same_report_twice_is_one_document(api, mongo, admin, liftradar):
    for _ in range(2):
        assert api.post("/etl/pistas/run", headers=bearer(admin)).status_code == 200
    assert mongo.resort_status.count_documents({}) == 12
    assert api.get("/etl/pistas/history", headers=bearer(admin)).json()["total"] == 2
    assert api.get("/etl/pistas/results", headers=bearer(admin)).json()["total"] == 12


def test_closed_is_closed_and_no_report_is_unknown_not_zero():
    docs = transform(entry("cerler", status="closed", lifts={"open": 0, "total": 19},
                           slopes={"open": 0, "total": 75, "open_km": 0.0, "total_km": 81}),
                     entry("espot", status="no_report", lifts={"open": 0, "total": 5},
                           slopes={"open": None, "total": 22, "open_km": None, "total_km": 25}))
    assert (docs["cerler"]["is_open"], docs["cerler"]["slopes_open"], docs["cerler"]["slopes_open_pct"]) == (False, 0, 0)
    espot = docs["espot"]
    assert espot["is_open"] is None and espot["slopes_total"] == 22 and espot["lifts_total"] == 5
    assert [espot[k] for k in ("slopes_open", "lifts_open", "slopes_open_pct", "slopes_open_km")] == [None] * 4


def test_odd_numbers_are_empty():
    docs = transform(entry("cerler", lifts={"open": 50, "total": 20}, slopes={"open": 10, "total": -3},
                           avalanche={"danger_level": 7}),
                     entry("espot", lifts={"open": "3", "total": 5}, slopes={"open": 4, "total": 0}, avalanche=None))
    cerler, espot = docs["cerler"], docs["espot"]
    assert (cerler["lifts_open"], cerler["lifts_total"]) == (None, 20)
    assert (cerler["slopes_total"], cerler["slopes_open_pct"], cerler["avalanche_level"]) == (None, None, None)
    assert (espot["lifts_open"], espot["slopes_open_pct"], espot["avalanche_level"]) == (None, None, None)


def test_only_web_addresses_are_credited():
    details = {"conditions": [{"url": "javascript:alert(1)", "attribution_required": True},
                              {"url": "http://cerler.com", "attribution_required": True}, {"url": 5}, "x"]}
    assert transform(entry("cerler", source_details=details))["cerler"]["credits"] == ["http://cerler.com"]


def test_a_missing_resort_or_report_time_is_skipped():
    docs = transform(*[entry(r["_id"]) for r in RESORTS if r["_id"] != "cerler"])
    assert len(docs) == 11 and "cerler" not in docs
    assert list(transform(entry("cerler", checked_at=None), entry("espot", checked_at="ayer"), entry("masella"))) == ["masella"]


@pytest.mark.parametrize("bad", [
    [httpx.Response(404, text="<html>")], [httpx.Response(200, text="<html>")],
    [httpx.Response(200, json={"x": 1})], [httpx.Response(200, json={"resorts": []})],
    [httpx.ConnectError("sin red"), httpx.ConnectError("sin red")]])
def test_a_failure_keeps_the_previous_data(api, mongo, admin, liftradar, bad):
    api.post("/etl/pistas/run", headers=bearer(admin))
    liftradar[1].extend(bad)
    r = api.post("/etl/pistas/run", headers=bearer(admin))
    assert r.status_code == 502 and r.json()["error"]["code"] == "source_unavailable"
    assert mongo.resort_status.count_documents({}) == 12
    last = api.get("/etl/pistas/history", headers=bearer(admin)).json()["items"][0]
    assert last["status"] == "error" and last["error"]
    health = api.get("/health").json()["sources"]["pistas"]
    assert health["status"] == "error" and health["last_success"]
