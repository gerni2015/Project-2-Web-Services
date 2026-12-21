"""Las lecturas de /etl/{source}/history y /results.

Las hace el servicio de ingesta (gRPC). Si esta caido, las hace la API con estas mismas funciones: por eso la
respuesta es igual venga de donde venga.
"""
import json

from bson import ObjectId
from fastapi.encoders import jsonable_encoder
from ingestion.v1 import ingestion_pb2 as pb

from .. import etl


def _iso(when) -> str:
    return when.isoformat() if when else ""


def to_run(doc: dict) -> pb.Run:
    return pb.Run(
        run_id=str(doc["_id"]), source=doc["source"], status=doc["status"],
        fetched=-1 if doc.get("fetched") is None else doc["fetched"], stored=doc.get("saved") or 0,
        error=doc.get("error") or "", trigger=doc.get("trigger", ""), started_at=_iso(doc.get("started_at")),
        finished_at=_iso(doc.get("finished_at")),
        duration_ms=-1 if doc.get("duration_ms") is None else doc["duration_ms"])


async def _page(collection, query: dict, order: list, page: int, limit: int) -> tuple[list, int]:
    rows = await collection.find(query).sort(order).skip((page - 1) * limit).limit(limit).to_list()
    return rows, await collection.count_documents(query)


async def runs_page(db, source: str, page: int, limit: int) -> pb.RunPage:
    rows, total = await _page(db.etl_runs, {"source": source}, [("started_at", -1)], page, limit)
    return pb.RunPage(runs=[to_run(r) for r in rows], total=total)


async def results_page(db, source: str, page: int, limit: int) -> pb.ResultPage:
    chosen = etl.SOURCES[source]
    query = {"demo": {"$ne": True}}
    if chosen.collection == "traffic_incidents":  # la DGT y el SCT guardan en la misma coleccion
        query["source"] = source
    last = await db.etl_runs.find_one({"source": source}, sort=[("started_at", -1)])
    rows, total = await _page(db[chosen.collection], query, list(chosen.order), page, limit)
    items = [json.dumps(jsonable_encoder(r, custom_encoder={ObjectId: str}), ensure_ascii=False) for r in rows]
    return pb.ResultPage(last_run=to_run(last) if last else None, items=items, total=total)
