from enum import StrEnum
from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.encoders import jsonable_encoder

from .. import etl
from ..errors import errors
from ..security import Db, admin_user

router = APIRouter(prefix="/etl", tags=["etl"], dependencies=[Depends(admin_user)])
SourceName = StrEnum("SourceName", {k: k for k in etl.SOURCES})
Page = Annotated[int, Query(ge=1, le=10_000)]
Limit = Annotated[int, Query(ge=1, le=100)]


async def _page(collection, query: dict, order: list, page: int, limit: int) -> dict:
    rows = await collection.find(query).sort(order).skip((page - 1) * limit).limit(limit).to_list()
    return {"items": _encode(rows), "page": page, "limit": limit,
            "total": await collection.count_documents(query)}


def _encode(doc):
    return jsonable_encoder(doc, custom_encoder={ObjectId: str})


@router.post("/{source}/run", status_code=202, responses=errors(400, 401, 403, 409, 503))
async def run_now(source: SourceName, request: Request, db: Db, background: BackgroundTasks):
    """Lanza ahora el ETL de la fuente y contesta al momento (202) con el id de la ejecución.

    El ETL sigue en segundo plano: su resultado sale en `/history` y en `/results` (`last_run`), con
    `status` "running" mientras dura y luego "ok" o "error". Si falla, se conservan los datos anteriores.
    Da 409 si esa fuente ya se está actualizando, y 503 (con `Retry-After`) si está en pausa porque ha fallado
    3 veces seguidas (circuit breaker): pasados 30 minutos se permite una llamada de prueba.
    """
    redis = request.app.state.redis
    run = await etl.start(db, redis, source.value, "manual")
    background.add_task(etl.execute, db, redis, run)
    return {"run_id": str(run["_id"]), "source": run["source"], "status": run["status"],
            "started_at": run["started_at"]}


@router.get("/{source}/results", responses=errors(400, 401, 403))
async def results(source: SourceName, db: Db, page: Page = 1, limit: Limit = 25):
    """La última ejecución (`last_run`, o null si no ha habido ninguna) y los datos que hay guardados de
    esa fuente, ya transformados, los más nuevos primero y por páginas."""
    chosen = etl.SOURCES[source.value]
    query = {"demo": {"$ne": True}}
    if chosen.collection == "traffic_incidents":  # la DGT y el SCT guardan en la misma coleccion
        query["source"] = source.value
    last = await db.etl_runs.find_one({"source": source.value}, sort=[("started_at", -1)])
    return {"last_run": _encode(last), **await _page(db[chosen.collection], query, list(chosen.order), page, limit)}


@router.get("/{source}/history", responses=errors(400, 401, 403))
async def history(source: SourceName, db: Db, page: Page = 1, limit: Limit = 25):
    """Las ejecuciones: cuándo, cuánto tardaron, cuántos datos guardaron y el error, si lo hubo."""
    return await _page(db.etl_runs, {"source": source.value}, [("started_at", -1)], page, limit)
