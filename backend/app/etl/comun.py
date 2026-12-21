"""Lo que comparten todos los ETL: guardar, ejecutar, apuntar el resultado y programarlos.

Cada fuente tiene su archivo (meteo.py, dgt.py, sct.py) con su `extract` y su `transform`,
y se apunta en la lista SOURCES de __init__.py.
"""
import asyncio
import ssl
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from xml.etree.ElementTree import ParseError

import httpx
from pymongo import UpdateOne
from pymongo.errors import DuplicateKeyError, PyMongoError
from redis.exceptions import RedisError

from ..analytics import today
from ..cache import clear_cache, create_redis
from ..config import get_settings
from ..db import create_client
from ..errors import ApiError
from ..logs import event, setup_logging

RETRY_MINUTES = 5
LOCK_SECONDS = 120  # lo que puede durar, como mucho, una ejecucion (la DGT: 2 intentos de 40 s)
# Circuit breaker: tras 3 fallos seguidos, la fuente se deja en paz 30 minutos (se sirven los datos guardados).
# Pasado ese rato se permite una sola llamada de prueba: si sale bien, todo sigue normal; si no, otra pausa.
FAILURES_TO_PAUSE, PAUSE_MINUTES = 3, 30


@dataclass(frozen=True)
class Source:
    collection: str
    key: tuple[str, ...]  # campos que identifican un documento: evitan duplicados
    extract: Callable[[], Awaitable]
    transform: Callable[..., list[dict]]  # (lo extraido, hoy, ahora) -> documentos
    minutes: int | None = None  # cada cuanto se actualiza; sin poner, ETL_MINUTES
    order: tuple = (("date", -1), ("_id", 1))  # orden de /etl/{source}/results
    after_load: Callable[..., Awaitable] | None = None  # (db, nombre, ahora): p. ej. cerrar lo que ya no esta
    count: Callable[..., int] = len  # cuantos registros ha traido la fuente, antes de filtrar


SOURCES: dict[str, Source] = {}  # se rellena en __init__.py


async def load(db, name: str, docs: list[dict], now: datetime) -> None:
    """Crea o actualiza. Los de ejemplo se borran al final: si algo falla antes, la web no se queda vacia."""
    source = SOURCES[name]
    await db[source.collection].bulk_write(
        [UpdateOne({k: d[k] for k in source.key}, {"$set": d, "$unset": {"demo": ""}}, upsert=True) for d in docs],
        ordered=False)
    await db[source.collection].delete_many({"demo": True})
    if source.after_load:
        await source.after_load(db, name, now)


async def circuit(db, name: str, now: datetime) -> dict:
    """El estado del circuit breaker de una fuente, sacado de su historial (vale para la API y el programador).

    closed: se la llama normal. open: ha fallado 3 veces seguidas y no se la llama hasta `paused_until`.
    half_open: la pausa ha pasado y la siguiente llamada es la de prueba.
    """
    recent = await db.etl_runs.find({"source": name, "status": {"$in": ["ok", "error"]}}) \
        .sort("started_at", -1).limit(FAILURES_TO_PAUSE).to_list()
    if len(recent) < FAILURES_TO_PAUSE or any(r["status"] == "ok" for r in recent):
        return {"circuit": "closed", "paused_until": None}
    until = recent[0]["started_at"] + timedelta(minutes=PAUSE_MINUTES)
    return {"circuit": "open", "paused_until": until} if now < until else {"circuit": "half_open", "paused_until": None}


async def start(db, redis, name: str, trigger: str, ignore_pause: bool = False, request_key: str | None = None) -> dict:
    """Reserva la fuente y apunta la ejecucion en `etl_runs` como "running".

    Da 503 si la fuente esta en pausa (circuit breaker) y 409 si ya esta en marcha. `ignore_pause`: la prueba
    que hace el programador al arrancar (ver `due`).
    """
    paused_until = None if ignore_pause else (await circuit(db, name, datetime.now(UTC)))["paused_until"]
    if paused_until:
        wait = max(1, round((paused_until - datetime.now(UTC)).total_seconds()))
        raise ApiError(503, "source_paused",
                       f"Esta fuente ha fallado {FAILURES_TO_PAUSE} veces seguidas y está en pausa: se volverá a "
                       f"probar dentro de {-(-wait // 60)} minutos. Mientras, se enseñan sus últimos datos buenos.",
                       headers={"Retry-After": str(wait)})
    try:
        if not await redis.set(f"etl:{name}", "1", nx=True, ex=LOCK_SECONDS):
            raise ApiError(409, "already_running", "Esa actualización ya está en marcha.")
    except RedisError:
        pass  # sin Redis no hay bloqueo, pero repetirlo no duplica nada
    now = datetime.now(UTC)
    # Si el proceso se paro a medias (un reinicio), la ejecucion se quedo "running": se cierra.
    await db.etl_runs.update_many(
        {"source": name, "status": "running", "started_at": {"$lt": now - timedelta(seconds=LOCK_SECONDS)}},
        {"$set": {"status": "error", "error": "Ejecución interrumpida: el proceso se paró antes de acabar."}})
    run = {"source": name, "trigger": trigger, "started_at": now, "finished_at": None, "status": "running",
           "stage": "Descargando los datos de la fuente", "fetched": None, "saved": 0, "duration_ms": None, "error": None}
    if request_key:  # la clave de idempotencia del servicio de ingesta (gRPC): ver ingestion/server.py
        run["request_key"] = request_key
    try:
        run["_id"] = (await db.etl_runs.insert_one(dict(run))).inserted_id
    except DuplicateKeyError:  # esa clave ya tiene su ejecucion: se suelta la reserva que se acaba de hacer
        try:
            await redis.delete(f"etl:{name}")
        except RedisError:
            pass
        raise
    return run


async def execute(db, redis, run: dict) -> dict:
    """Trae, convierte y guarda; luego apunta el final. Si falla, quedan los datos anteriores."""
    name, clock = run["source"], time.perf_counter()
    source, result = SOURCES[name], {"status": "ok"}
    try:
        raw = await source.extract()
        result["fetched"] = source.count(raw)
        # Progreso a medias, para quien siga la ejecucion en directo (WatchRun)
        await db.etl_runs.update_one({"_id": run["_id"]}, {"$set": {
            "fetched": result["fetched"], "stage": "Convirtiendo y guardando los datos"}})
        docs = source.transform(raw, today(), run["started_at"])
        if not docs:
            raise ValueError("la fuente no ha devuelto ningún dato")
        await load(db, name, docs, run["started_at"])
        result["saved"] = len(docs)
    except (httpx.HTTPError, ssl.SSLError, ParseError, KeyError, IndexError, TypeError, ValueError) as exc:
        result |= {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
    finally:
        try:
            await redis.delete(f"etl:{name}")
        except RedisError:
            pass
    result |= {"finished_at": datetime.now(UTC), "duration_ms": round((time.perf_counter() - clock) * 1000),
               "stage": "Acabada" if result["status"] == "ok" else "Ha fallado"}
    await db.etl_runs.update_one({"_id": run["_id"]}, {"$set": result})
    run = run | result
    if run["status"] == "ok":
        try:
            await clear_cache(redis)
        except RedisError:
            pass
    event("etl_finished", 20 if run["status"] == "ok" else 40,
          **{k: run[k] for k in ("source", "trigger", "status", "fetched", "saved", "duration_ms", "error")})
    return run


async def run(db, redis, name: str, trigger: str, ignore_pause: bool = False) -> dict:
    """Ejecuta un ETL de principio a fin (el programador). La API usa start y execute por separado."""
    return await execute(db, redis, await start(db, redis, name, trigger, ignore_pause))


async def last_runs(db) -> dict[str, dict]:
    """Por fuente: la ultima ejecucion, la ultima que salio bien, el ultimo error y el circuit breaker."""
    out, now = {}, datetime.now(UTC)
    for name in SOURCES:
        newest = [("started_at", -1)]
        last = await db.etl_runs.find_one({"source": name}, sort=newest)
        good = await db.etl_runs.find_one({"source": name, "status": "ok"}, sort=newest)
        bad = await db.etl_runs.find_one({"source": name, "status": "error"}, sort=newest)
        out[name] = {"status": last["status"] if last else "never", "last_run": last and last["started_at"],
                     "last_success": good and good["started_at"],
                     "last_error": bad and {"at": bad["started_at"], "message": bad["error"]},
                     **await circuit(db, name, now)}
    return out


def wait_seconds(state: dict, now: datetime, minutes: int | None = None) -> float:
    """Cuanto falta para la proxima: su periodo despues de una buena, 5 minutos despues de un fallo,
    o lo que quede de pausa si ha fallado 3 veces seguidas (circuit breaker)."""
    if state.get("paused_until"):
        return max(0.0, (state["paused_until"] - now).total_seconds())
    if not state["last_run"]:
        return 0
    every = (minutes or get_settings().etl_minutes) if state["status"] == "ok" else RETRY_MINUTES
    return max(0.0, (state["last_run"] + timedelta(minutes=every) - now).total_seconds())


def due(state: dict, now: datetime, minutes: int | None, starting: bool) -> bool:
    """Si toca ejecutarla ya. Al arrancar el servicio, una fuente en pausa se prueba una vez: la pausa sale del
    historial y sobrevive al reinicio, y quien reinicia suele haber cambiado algo (la direccion, la red)."""
    return bool(starting and state.get("paused_until")) or wait_seconds(state, now, minutes) == 0


async def schedule() -> None:
    setup_logging()
    redis = create_redis()
    async with create_client() as client:
        db = client[get_settings().mongo_db]
        event("etl_scheduler_started", sources={n: s.minutes or get_settings().etl_minutes for n, s in SOURCES.items()})
        starting = True
        while True:
            for name, state in (await _states(db)).items():
                if due(state, datetime.now(UTC), SOURCES[name].minutes, starting):
                    try:
                        await run(db, redis, name, "scheduled", ignore_pause=starting)
                    except (PyMongoError, ApiError) as exc:  # sin base de datos, o ya en marcha: se prueba luego
                        event("etl_postponed", 30, source=name, error=type(exc).__name__)
            starting = False
            await asyncio.sleep(30)


async def _states(db) -> dict[str, dict]:
    try:
        return await last_runs(db)
    except PyMongoError as exc:
        event("etl_postponed", 30, error=type(exc).__name__)
        return {}
