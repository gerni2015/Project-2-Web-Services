import json
from enum import StrEnum
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from fastapi.responses import StreamingResponse

from .. import etl
from ..config import get_settings
from ..errors import ApiError, errors, example
from ..ingestion import reads
from ..ingestion.client import results_to_dict, runs_to_dict
from ..logs import event
from ..security import Db, admin_user

router = APIRouter(prefix="/etl", tags=["etl"], dependencies=[Depends(admin_user)])
SourceName = StrEnum("SourceName", {k: k for k in etl.SOURCES})
Page = Annotated[int, Query(ge=1, le=10_000)]
Limit = Annotated[int, Query(ge=1, le=100)]
RunId = Annotated[str, Path(pattern=r"^[0-9a-f]{24}$", description="El `run_id` que da `POST /etl/{source}/run`")]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=100,
                                              pattern=r"^[A-Za-z0-9_.:-]+$")]


# Ejemplos para OpenAPI
_RUN = {"source": "recarga", "status": "ok", "trigger": "manual", "fetched": 12221, "saved": 2787, "error": None,
        "started_at": "2026-12-21T21:02:00Z", "finished_at": "2026-12-21T21:02:05Z", "duration_ms": 5362}
_ID = "6b2993643c273fe15425fc0e"


async def _read(name: str, request: Request, response: Response, db, source: str, page: int, limit: int):
    """Una lectura (`runs_page` o `results_page`) por gRPC. Si el servicio de ingesta esta caido o no contesta a
    tiempo, la misma lectura directamente de MongoDB. `X-Served-By` dice quien ha contestado."""
    if get_settings().ingestion_reads:
        try:
            answer = await getattr(request.app.state.ingestion, name)(source, page, limit)
            response.headers["X-Served-By"] = "ingestion"
            return answer
        except ApiError as exc:
            if exc.code not in ("ingestion_unavailable", "ingestion_timeout"):
                raise
            event("ingestion_fallback", 30, read=name, source=source, reason=exc.code)
    response.headers["X-Served-By"] = "mongodb"
    return await getattr(reads, name)(db, source, page, limit)


@router.post("/{source}/run", status_code=202, responses=example(
    {"run_id": _ID, "source": "recarga", "status": "running", "started_at": "2026-12-21T21:02:00Z"}, status=202) | errors(
    400, 401, 403, 409, 503, 504))
async def run_now(source: SourceName, request: Request, idempotency_key: IdempotencyKey = None):
    """Lanza ahora el ETL de la fuente y contesta al momento (202) con el id de la ejecución.

    Lo hace el servicio de ingesta, por gRPC (`StartRun`). Con la cabecera `Idempotency-Key`, repetir la
    petición (por ejemplo, tras un corte de red) devuelve la misma ejecución en vez de lanzar otra; sin ella,
    cada petición es una ejecución nueva. El progreso se sigue en `/runs/{run_id}/events` y el resultado sale
    en `/runs/{run_id}`, `/history` y `/results`.

    Errores: 409 si esa fuente ya se está actualizando; 503 `source_paused` (con `Retry-After`) si está en pausa
    porque ha fallado 3 veces seguidas (circuit breaker); 503 `ingestion_unavailable` si el servicio de ingesta
    está caído (los datos guardados se siguen viendo); 504 si no contesta a tiempo.
    """
    run = await request.app.state.ingestion.start_run(source.value, idempotency_key or uuid4().hex)
    return {"run_id": run["run_id"], "source": run["source"], "status": run["status"], "started_at": run["started_at"]}


async def _run(request: Request, source: SourceName, run_id: str) -> dict:
    run = await request.app.state.ingestion.get_run(run_id)
    if run["source"] != source.value:
        raise ApiError(404, "not_found", "No existe esa ejecución en esta fuente.")
    return run


@router.get("/{source}/runs/{run_id}", responses=example({"run_id": _ID, **_RUN}, 400, 401, 403, 404, 503, 504))
async def run_detail(source: SourceName, run_id: RunId, request: Request):
    """Una ejecución, preguntada al servicio de ingesta por gRPC (`GetRun`).

    `status`: running, ok o error. `fetched`: lo que trajo la fuente (null mientras no se sabe); `saved`: lo que
    se guardó. Si el servicio de ingesta está caído da 503: el historial (`/history`) se sigue viendo.
    """
    return await _run(request, source, run_id)


@router.get("/{source}/runs/{run_id}/events", response_class=StreamingResponse, responses=errors(400, 401, 403, 404, 503, 504) | {
    200: {"content": {"text/event-stream": {"example": 'event: progress\ndata: {"status": "running", "fetched": 1928, '
                                                       '"saved": 0, "message": "Convirtiendo y guardando los datos", '
                                                       '"finished": false}\n\n'}}}})
async def run_events(source: SourceName, run_id: RunId, request: Request):
    """El progreso de una ejecución en directo, como eventos del servidor (SSE), desde `WatchRun` (gRPC).

    Cada evento `progress` lleva `status`, `fetched`, `saved`, `message` (en qué paso va) y `finished`. El último
    lleva `finished: true`. Si el servicio de ingesta se cae a medias llega un evento `error` y se cierra.
    Pide el token como cualquier otra llamada: desde el navegador se lee con `fetch`, no con `EventSource`.
    """
    await _run(request, source, run_id)  # antes de abrir el flujo: un id que no existe da 404 normal
    ingestion = request.app.state.ingestion

    async def stream():
        try:
            async for ev in ingestion.watch_run(run_id):
                yield f"event: progress\ndata: {json.dumps(ev)}\n\n"
        except ApiError as exc:
            yield f"event: error\ndata: {json.dumps({'code': exc.code, 'message': exc.message})}\n\n"

    # X-Accel-Buffering: que nginx no se guarde los eventos y los mande de golpe al final
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/{source}/results", responses=example(
    {"last_run": {"_id": _ID, **_RUN}, "items": [
        {"site_id": "2024000415", "name": "HU-Jaca-003", "town": "Jaca", "max_kw": 150, "connectors": ["CCS", "CHAdeMO"]}],
     "total": 2787, "page": 1, "limit": 25}, 400, 401, 403, 503))
async def results(source: SourceName, request: Request, response: Response, db: Db, page: Page = 1, limit: Limit = 25):
    """La última ejecución (`last_run`, o null si no ha habido ninguna) y los datos que hay guardados de
    esa fuente, ya transformados, los más nuevos primero y por páginas.

    Lo contesta el servicio de ingesta, por gRPC (`ListResults`). Si está caído, se lee lo guardado directamente
    de MongoDB. La cabecera `X-Served-By` dice cuál de los dos ha sido: `ingestion` o `mongodb`."""
    found = await _read("results_page", request, response, db, source.value, page, limit)
    return {**results_to_dict(found), "page": page, "limit": limit}


@router.get("/{source}/history", responses=example(
    {"items": [{"_id": _ID, **_RUN}], "total": 1, "page": 1, "limit": 25}, 400, 401, 403, 503))
async def history(source: SourceName, request: Request, response: Response, db: Db, page: Page = 1, limit: Limit = 25):
    """Las ejecuciones: cuándo, cuánto tardaron, cuántos datos guardaron y el error, si lo hubo.

    Como `/results`: por gRPC (`ListRuns`) y, si el servicio de ingesta está caído, directamente de MongoDB."""
    found = await _read("runs_page", request, response, db, source.value, page, limit)
    return {**runs_to_dict(found), "page": page, "limit": limit}
