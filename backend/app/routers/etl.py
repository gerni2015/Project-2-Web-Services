from enum import StrEnum
from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request
from fastapi.encoders import jsonable_encoder

from .. import etl
from ..errors import ApiError, errors
from ..security import Db, admin_user

router = APIRouter(prefix="/etl", tags=["etl"], dependencies=[Depends(admin_user)])
SourceName = StrEnum("SourceName", {k: k for k in etl.SOURCES})
Page = Annotated[int, Query(ge=1, le=10_000)]
Limit = Annotated[int, Query(ge=1, le=100)]


async def _page(collection, query: dict, order: list, page: int, limit: int) -> dict:
    rows = await collection.find(query).sort(order).skip((page - 1) * limit).limit(limit).to_list()
    return {"items": jsonable_encoder(rows, custom_encoder={ObjectId: str}), "page": page, "limit": limit,
            "total": await collection.count_documents(query)}


@router.post("/{source}/run", responses=errors(400, 401, 403, 409, 502))
async def run_now(source: SourceName, request: Request, db: Db):
    """Trae ahora los datos de la fuente. Si falla da 502 y se conservan los datos anteriores."""
    result = await etl.run(db, request.app.state.redis, source.value, "manual")
    if result["status"] == "error":
        raise ApiError(502, "source_unavailable", "La fuente no responde bien. Se mantienen los datos anteriores.")
    return result


@router.get("/{source}/results", responses=errors(400, 401, 403))
async def results(source: SourceName, db: Db, page: Page = 1, limit: Limit = 25):
    """Los datos ya transformados y guardados de esa fuente, los más nuevos primero."""
    chosen = etl.SOURCES[source.value]
    query = {"demo": {"$ne": True}}
    if chosen.collection == "traffic_incidents":  # la DGT y el SCT guardan en la misma coleccion
        query["source"] = source.value
    return await _page(db[chosen.collection], query, list(chosen.order), page, limit)


@router.get("/{source}/history", responses=errors(400, 401, 403))
async def history(source: SourceName, db: Db, page: Page = 1, limit: Limit = 25):
    """Las ejecuciones: cuándo, cuánto tardaron, cuántos datos guardaron y el error, si lo hubo."""
    return await _page(db.etl_runs, {"source": source.value}, [("started_at", -1)], page, limit)
