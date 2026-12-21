import asyncio
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated

from bson import ObjectId
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError

from .. import etl, usage
from ..demo import COLLECTIONS
from ..errors import errors
from ..security import Db, admin_user

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(admin_user)])
health_router = APIRouter(tags=["health"])
Collection = StrEnum("Collection", {k: k for k in ("resorts", *COLLECTIONS)})


def _count_from(status: int) -> dict:
    return {"$sum": {"$cond": [{"$gte": ["$status", status]}, 1, 0]}}


@router.get("/usage", responses=errors(400, 401, 403))
async def usage_stats(db: Db, hours: Annotated[int, Query(ge=1, le=720)] = 24):
    """Uso de la plataforma: por endpoint, por usuario y por hora.

    `error_pct` cuenta las respuestas 4xx y 5xx. `p95_ms`: el 95 % tardó menos que eso.
    """
    await usage.flush(db)
    since = datetime.now(UTC) - timedelta(hours=hours)
    unit = "hour" if hours <= 72 else "day"
    stats = {"requests": {"$sum": 1}, "errors": _count_from(400), "server_errors": _count_from(500),
             "avg_ms": {"$avg": "$duration_ms"},
             "p95": {"$percentile": {"input": "$duration_ms", "p": [0.95], "method": "approximate"}}}
    cursor = await db.request_logs.aggregate([
        {"$match": {"ts": {"$gte": since}}},
        {"$facet": {
            "total": [{"$group": {"_id": None, **stats, "users": {"$addToSet": "$user_id"}}}],
            "endpoints": [{"$group": {"_id": {"method": "$method", "route": "$route"}, **stats}},
                          {"$sort": {"requests": -1, "_id": 1}}, {"$limit": 50}],
            "users": [{"$group": {"_id": "$user_id", **stats, "last_seen": {"$max": "$ts"}}},
                      {"$sort": {"requests": -1, "_id": 1}}, {"$limit": 50}],
            "timeline": [{"$group": {"_id": {"$dateTrunc": {"date": "$ts", "unit": unit, "timezone": "Europe/Madrid"}},
                                     "requests": {"$sum": 1}, "errors": _count_from(400)}}, {"$sort": {"_id": 1}}],
        }},
    ])
    data = (await cursor.to_list())[0]

    def row(g):
        return {"requests": g["requests"], "errors": g["errors"], "server_errors": g["server_errors"],
                "error_pct": round(100 * g["errors"] / g["requests"], 1),
                "avg_ms": round(g["avg_ms"], 1), "p95_ms": round(g["p95"][0], 1)}

    ids = [ObjectId(u["_id"]) for u in data["users"] if u["_id"]]
    emails = {str(u["_id"]): u["email"] async for u in db.users.find({"_id": {"$in": ids}}, {"email": 1})}
    total = data["total"][0] if data["total"] else None
    return {
        "since": since, "unit": unit,
        "total": {**row(total), "active_users": len([u for u in total["users"] if u])} if total else None,
        "endpoints": [{**g["_id"], **row(g)} for g in data["endpoints"]],
        "users": [{"user_id": g["_id"], "email": emails.get(g["_id"]), "last_seen": g["last_seen"], **row(g)}
                  for g in data["users"]],
        "timeline": [{"time": g["_id"], "requests": g["requests"], "errors": g["errors"]} for g in data["timeline"]],
    }


@router.get("/data/{collection}", responses=errors(400, 401, 403))
async def raw_data(
    collection: Collection, db: Db, resort_id: Annotated[str | None, Query(max_length=60)] = None,
    page: Annotated[int, Query(ge=1, le=10_000)] = 1, limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    """Los datos tal y como están guardados, del más nuevo al más antiguo."""
    name = collection.value
    query = {"_id" if name == "resorts" else "resort_id": resort_id} if resort_id else {}
    order = {"resort_status": ("measured_at", -1), "resorts": ("lon", 1)}.get(name, ("date", -1))
    cursor = db[name].find(query).sort([order, ("_id", 1)]).skip((page - 1) * limit).limit(limit)
    rows = [doc async for doc in cursor]
    return {"items": jsonable_encoder(rows, custom_encoder={ObjectId: str}), "page": page, "limit": limit,
            "total": await db[name].count_documents(query)}


@health_router.get("/health")
async def health(request: Request, response: Response):
    """Estado de la base de datos (cada nodo) y de Redis. Da 503 si la base de datos no responde.

    `sources` dice cuándo se actualizó cada fuente externa. Si una falla, se siguen viendo sus últimos datos.
    `ingestion`: si contesta el servicio de ingesta (gRPC). Caído, no se pueden lanzar ETL a mano, pero todo lo
    guardado se sigue viendo. Con un nodo o la ingesta caídos el estado es `degraded`, pero la plataforma funciona.
    """
    state = request.app.state
    database: dict = {"status": "down", "primary": None, "nodes": []}
    try:
        async with asyncio.timeout(3):
            info = await state.mongo.admin.command("replSetGetStatus")
        nodes = [{"name": m["name"], "state": m["stateStr"].lower() if m["health"] else "down"} for m in info["members"]]
        primary = next((n["name"] for n in nodes if n["state"] == "primary"), None)
        healthy = all(n["state"] in ("primary", "secondary") for n in nodes)
        database = {"status": "down" if not primary else "ok" if healthy else "degraded", "primary": primary, "nodes": nodes}
    except (PyMongoError, TimeoutError):
        pass
    sources: dict = {}
    try:
        async with asyncio.timeout(2):
            sources = await etl.last_runs(state.db)
    except (PyMongoError, TimeoutError):
        pass
    try:
        async with asyncio.timeout(1):
            await state.redis.ping()
        cache = "ok"
    except (RedisError, TimeoutError):
        cache = "down"
    ingestion = "ok" if await state.ingestion.ready(1.0) else "unavailable"
    if database["status"] == "down":
        response.status_code, overall = 503, "down"
    else:
        overall = "ok" if database["status"] == cache == "ok" and ingestion == "ok" else "degraded"
    return {"status": overall, "database": database, "cache": {"status": cache},
            "ingestion": {"status": ingestion, "protocol": "gRPC"}, "sources": sources}
