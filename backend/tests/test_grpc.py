"""El servicio de ingesta por gRPC (modulo E): idempotencia, consulta, progreso en directo y que pasa si se cae.

El servidor gRPC es el de verdad, arrancado dentro de los tests (fixture `ingestion` de conftest.py).
"""
import io
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import grpc
import httpx
import pytest
from conftest import bearer, run_etl, wait_run
from ingestion.v1 import ingestion_pb2 as pb
from ingestion.v1 import ingestion_pb2_grpc as rpc
from test_etl import answer

from app import external
from app.config import get_settings
from app.ingestion.client import IngestionClient
from app.logs import JsonFormatter
from app.main import app

REAL = httpx.AsyncClient


@pytest.fixture
def meteo(monkeypatch):
    """Open-Meteo simulado: siempre contesta bien."""
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=answer())

    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handler), **kw))
    return calls


@pytest.fixture
def ingestion_down(api):
    """La API habla con un servicio de ingesta que no existe (nadie escucha en ese puerto)."""
    async def broken():  # el canal gRPC se crea en el bucle de la API
        return IngestionClient("localhost:1", "x", 1.0)

    working, app.state.ingestion = app.state.ingestion, api.portal.call(broken)
    yield
    api.portal.call(app.state.ingestion.close)
    app.state.ingestion = working


def test_the_same_idempotency_key_gives_the_same_run(api, mongo, admin, meteo):
    headers = {**bearer(admin), "Idempotency-Key": "boton-1"}
    first = api.post("/etl/meteo/run", headers=headers)
    assert first.status_code == 202
    wait_run(api, admin, "meteo", first.json()["run_id"])
    again = api.post("/etl/meteo/run", headers=headers)  # repetida: no lanza otra
    assert again.status_code == 202 and again.json()["run_id"] == first.json()["run_id"]
    assert mongo.etl_runs.count_documents({"source": "meteo"}) == 1 and len(meteo) == 1
    other = api.post("/etl/meteo/run", headers={**bearer(admin), "Idempotency-Key": "boton-2"})
    assert other.json()["run_id"] != first.json()["run_id"]
    wait_run(api, admin, "meteo", other.json()["run_id"])


def test_the_same_key_at_the_same_time_gives_the_same_run(api, mongo, admin, meteo):
    headers = {**bearer(admin), "Idempotency-Key": "doble-clic"}
    with ThreadPoolExecutor(8) as pool:
        answers = list(pool.map(lambda _: api.post("/etl/meteo/run", headers=headers), range(8)))
    assert [r.status_code for r in answers] == [202] * 8
    assert len({r.json()["run_id"] for r in answers}) == 1 == mongo.etl_runs.count_documents({})
    wait_run(api, admin, "meteo", answers[0].json()["run_id"])


def test_a_bad_idempotency_key_is_400(api, admin):
    r = api.post("/etl/meteo/run", headers={**bearer(admin), "Idempotency-Key": "con espacios"})
    assert r.status_code == 400


def test_a_run_is_read_through_grpc(api, admin, meteo):
    run = run_etl(api, admin, "meteo")
    assert run["status"] == "ok" and run["source"] == "meteo" and run["trigger"] == "manual"
    assert run["fetched"] == run["saved"] == 36 and run["duration_ms"] >= 0 and run["finished_at"]


def test_an_unknown_run_is_404_and_a_bad_id_400(api, admin, meteo):
    assert api.get("/etl/meteo/runs/" + "0" * 24, headers=bearer(admin)).status_code == 404
    assert api.get("/etl/meteo/runs/nada", headers=bearer(admin)).status_code == 400
    run = run_etl(api, admin, "meteo")
    assert api.get(f"/etl/pistas/runs/{run['run_id']}", headers=bearer(admin)).status_code == 404  # de otra fuente
    assert api.get(f"/etl/meteo/runs/{run['run_id']}").status_code == 401


def test_the_progress_arrives_as_server_sent_events(api, admin, meteo):
    started = api.post("/etl/meteo/run", headers=bearer(admin)).json()
    with api.stream("GET", f"/etl/meteo/runs/{started['run_id']}/events", headers=bearer(admin)) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = [json.loads(line[6:]) for line in r.iter_lines() if line.startswith("data: ")]
    assert events and events[-1]["finished"] is True and events[-1]["status"] == "ok"
    assert events[-1]["saved"] == 36 and all(not e["finished"] for e in events[:-1])


def test_without_the_secret_the_service_answers_nothing(ingestion):
    async def call(secret):
        async with grpc.aio.insecure_channel(f"localhost:{get_settings().ingestion_port}") as channel:
            return await rpc.IngestionStub(channel).GetRun(pb.GetRunRequest(run_id="0" * 24), timeout=3,
                                                           metadata=(("x-ingestion-secret", secret),))
    import asyncio
    for secret in ("", "otro"):
        with pytest.raises(grpc.aio.AioRpcError) as failed:
            asyncio.run(call(secret))
        assert failed.value.code() == grpc.StatusCode.UNAUTHENTICATED


def test_with_ingestion_down_the_web_keeps_the_stored_data(api, admin, meteo, ingestion_down):
    r = api.post("/etl/meteo/run", headers=bearer(admin))
    assert r.status_code == 503 and r.json()["error"]["code"] == "ingestion_unavailable"
    assert api.get("/etl/meteo/runs/" + "0" * 24, headers=bearer(admin)).status_code == 503
    # lo guardado no depende del servicio de ingesta: se lee de MongoDB
    for path in ("history", "results"):
        r = api.get(f"/etl/meteo/{path}", headers=bearer(admin))
        assert r.status_code == 200 and r.headers["X-Served-By"] == "mongodb"
    assert api.get("/resorts").status_code == 200
    health = api.get("/health")
    assert health.status_code == 200 and health.json()["ingestion"]["status"] == "unavailable"
    assert health.json()["status"] == "degraded"


def test_history_and_results_are_the_same_through_grpc_and_from_mongodb(api, admin, meteo, monkeypatch):
    run_etl(api, admin, "meteo")
    paths = ("/etl/meteo/history", "/etl/meteo/results?page=2&limit=10", "/etl/pistas/results", "/etl/pistas/history")
    through = [api.get(p, headers=bearer(admin)) for p in paths]
    monkeypatch.setattr(get_settings(), "ingestion_reads", False)
    direct = [api.get(p, headers=bearer(admin)) for p in paths]
    assert {r.headers["X-Served-By"] for r in through} == {"ingestion"}
    assert {r.headers["X-Served-By"] for r in direct} == {"mongodb"}
    assert [r.json() for r in through] == [r.json() for r in direct]
    page = through[1].json()
    assert len(page["items"]) == 10 and page["total"] == 36 and page["page"] == 2 and page["last_run"]["saved"] == 36
    assert through[2].json()["last_run"] is None  # nunca se ha actualizado


def test_only_a_down_service_uses_the_fallback(api, admin, monkeypatch):
    """Un secreto mal puesto es un fallo de configuracion: se ve, no se tapa con el respaldo."""
    monkeypatch.setattr(app.state.ingestion, "secret", "otro")
    assert api.get("/etl/meteo/history", headers=bearer(admin)).status_code == 500


def test_health_says_when_ingestion_is_up(api):
    assert api.get("/health").json()["ingestion"] == {"status": "ok", "protocol": "gRPC"}


class Failed(grpc.aio.AioRpcError):
    def __init__(self, code, trailing=()):
        super().__init__(code, grpc.aio.Metadata(), grpc.aio.Metadata(*trailing), details="detalle")


def test_grpc_errors_become_http_in_one_place():
    from app.ingestion.client import to_http
    cases = {grpc.StatusCode.INVALID_ARGUMENT: 400, grpc.StatusCode.NOT_FOUND: 404, grpc.StatusCode.ABORTED: 409,
             grpc.StatusCode.FAILED_PRECONDITION: 503, grpc.StatusCode.UNAVAILABLE: 503,
             grpc.StatusCode.DEADLINE_EXCEEDED: 504, grpc.StatusCode.INTERNAL: 502}
    assert {code: to_http(Failed(code)).status for code in cases} == cases
    paused = to_http(Failed(grpc.StatusCode.FAILED_PRECONDITION, [("retry-after", "120")]))
    assert paused.code == "source_paused" and paused.headers == {"Retry-After": "120"}


def test_the_request_id_reaches_the_logs_of_the_ingestion_service(api, admin, meteo):
    out = io.StringIO()
    handler = logging.StreamHandler(out)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("pyrenees")
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel("INFO")
    try:
        r = api.post("/etl/meteo/run", headers=bearer(admin))
        wait_run(api, admin, "meteo", r.json()["run_id"])
        time.sleep(0.2)  # la linea etl_finished se escribe justo despues de apuntar el final
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    lines = [json.loads(line) for line in out.getvalue().splitlines()]
    for message in ("ingestion_run_started", "etl_finished"):
        assert [x["request_id"] for x in lines if x["message"] == message] == [r.headers["X-Request-ID"]]
