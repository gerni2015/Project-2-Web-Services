"""ETL: trae los datos de cada fuente, los convierte a nuestro formato y los guarda.

Cada fuente tiene su archivo en esta carpeta: `meteo.py` (Open-Meteo) y `pistas.py` (LiftRadar).
Para anadir otra: un archivo con su `extract` y su `transform`, que devuelva documentos como los de
`db.py`, y su linea en SOURCES.

El servicio `etl` de Docker ejecuta `python -m app.etl` (ver `__main__.py`), que las actualiza cada hora.
"""
import asyncio
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import httpx
from pymongo import UpdateOne
from pymongo.errors import PyMongoError
from redis.exceptions import RedisError

from ..analytics import today
from ..cache import clear_cache, create_redis
from ..config import get_settings
from ..db import create_client
from ..errors import ApiError
from ..logs import event, setup_logging
from .meteo import extract_weather, transform_weather
from .pistas import extract_slopes, transform_slopes

RETRY_MINUTES = 5


@dataclass(frozen=True)
class Source:
    collection: str
    key: tuple[str, ...]  # campos que identifican un documento: evitan duplicados
    extract: Callable[[], Awaitable[list[dict]]]
    transform: Callable[[list[dict], date, datetime], list[dict]]
    newest: str = "date"  # campo por el que se ordenan sus resultados, del mas nuevo al mas antiguo


SOURCES = {
    "meteo": Source("weather_daily", ("resort_id", "date", "kind"), extract_weather, transform_weather),
    "pistas": Source("resort_status", ("resort_id", "measured_at"), extract_slopes, transform_slopes, "measured_at"),
}


async def load(db, source: Source, docs: list[dict]) -> None:
    """Crea o actualiza. Los de ejemplo se borran al final: si algo falla antes, la web no se queda vacia."""
    await db[source.collection].bulk_write(
        [UpdateOne({k: d[k] for k in source.key}, {"$set": d, "$unset": {"demo": ""}}, upsert=True) for d in docs],
        ordered=False)
    await db[source.collection].delete_many({"demo": True})


async def run(db, redis, name: str, trigger: str) -> dict:
    """Ejecuta un ETL y apunta el resultado en `etl_runs`. Si falla, quedan los datos anteriores."""
    lock = f"etl:{name}"
    try:
        if not await redis.set(lock, "1", nx=True, ex=120):
            raise ApiError(409, "already_running", "Esa actualización ya está en marcha.")
    except RedisError:
        pass  # sin Redis no hay bloqueo, pero repetirlo no duplica nada
    source, started, clock = SOURCES[name], datetime.now(UTC), time.perf_counter()
    result = {"source": name, "trigger": trigger, "started_at": started, "status": "ok", "saved": 0, "error": None}
    try:
        docs = source.transform(await source.extract(), today(), started)
        if not docs:
            raise ValueError("la fuente no ha devuelto ningún dato")
        await load(db, source, docs)
        result["saved"] = len(docs)
    except (httpx.HTTPError, ssl.SSLError, KeyError, IndexError, TypeError, ValueError) as exc:
        result |= {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
    finally:
        try:
            await redis.delete(lock)
        except RedisError:
            pass
    result["duration_ms"] = round((time.perf_counter() - clock) * 1000)
    await db.etl_runs.insert_one(dict(result))
    if result["status"] == "ok":
        try:
            await clear_cache(redis)
        except RedisError:
            pass
    event("etl_finished", 20 if result["status"] == "ok" else 40,
          **{k: result[k] for k in ("source", "trigger", "status", "saved", "duration_ms", "error")})
    return result


async def last_runs(db) -> dict[str, dict]:
    """Por fuente: la ultima ejecucion y la ultima que salio bien."""
    out = {}
    for name in SOURCES:
        last = await db.etl_runs.find_one({"source": name}, sort=[("started_at", -1)])
        good = await db.etl_runs.find_one({"source": name, "status": "ok"}, sort=[("started_at", -1)])
        out[name] = {"status": last["status"] if last else "never", "last_run": last and last["started_at"],
                     "last_success": good and good["started_at"]}
    return out


def wait_seconds(state: dict, now: datetime) -> float:
    """Cuanto falta para la proxima: una hora despues de una buena, 5 minutos despues de un fallo."""
    if not state["last_run"]:
        return 0
    minutes = get_settings().etl_minutes if state["status"] == "ok" else RETRY_MINUTES
    return max(0.0, (state["last_run"] + timedelta(minutes=minutes) - now).total_seconds())


async def schedule() -> None:
    setup_logging()
    redis = create_redis()
    async with create_client() as client:
        db = client[get_settings().mongo_db]
        event("etl_scheduler_started", minutes=get_settings().etl_minutes)
        while True:
            try:
                for name, state in (await last_runs(db)).items():
                    if wait_seconds(state, datetime.now(UTC)) == 0:
                        await run(db, redis, name, "scheduled")
            except (PyMongoError, ApiError) as exc:  # sin base de datos, o ya en marcha: se prueba luego
                event("etl_postponed", 30, error=type(exc).__name__)
            await asyncio.sleep(30)
