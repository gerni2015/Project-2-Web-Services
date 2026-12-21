"""El servicio de ingesta por gRPC. Corre en el contenedor `etl`, junto al programador, y no publica ningun
puerto: solo se le llega desde la red interna de Docker, y solo con el secreto compartido.

Usa las mismas piezas que el programador (etl.start y etl.execute) y la misma coleccion `etl_runs`, asi que
una ejecucion lanzada por gRPC se ve igual en el historial que una automatica.
"""
import asyncio
import hmac

import grpc
from bson import ObjectId
from bson.errors import InvalidId
from ingestion.v1 import ingestion_pb2 as pb
from ingestion.v1 import ingestion_pb2_grpc as rpc
from pymongo.errors import DuplicateKeyError, PyMongoError

from .. import etl
from ..config import get_settings
from ..errors import ApiError
from ..logs import event, request_id_var
from . import REQUEST_ID_HEADER, SECRET_HEADER
from .reads import results_page, runs_page, to_run

WATCH_EVERY = 0.25  # cada cuanto se mira la ejecucion para mandar el progreso
HEARTBEAT = 5.0  # aunque no cambie nada, se manda algo cada 5 s: asi se sabe que sigue viva
WATCH_LIMIT = 15 * 60  # ninguna ejecucion dura tanto


def to_event(doc: dict) -> pb.RunEvent:
    return pb.RunEvent(
        run_id=str(doc["_id"]), fetched=-1 if doc.get("fetched") is None else doc["fetched"],
        stored=doc.get("saved") or 0, status=doc["status"], finished=doc["status"] != "running",
        message=doc.get("error") or doc.get("stage") or "")


async def _check_secret(context) -> None:
    """Sin el secreto compartido (o si el servicio no tiene ninguno configurado) no se atiende nada.

    Tambien apunta el request_id de la API: lo llevan todos los logs de esta llamada y del ETL que lance."""
    expected = get_settings().ingestion_secret
    metadata = dict(context.invocation_metadata() or ())
    sent = metadata.get(SECRET_HEADER, "")
    if not expected or not hmac.compare_digest(sent.encode(), expected.encode()):
        await context.abort(grpc.StatusCode.UNAUTHENTICATED, "Falta el secreto del servicio de ingesta o no es valido.")
    request_id_var.set(metadata.get(REQUEST_ID_HEADER) or None)


class Ingestion(rpc.IngestionServicer):
    def __init__(self, db, redis):
        self.db, self.redis, self.running = db, redis, set()

    async def _find(self, run_id: str, context) -> dict:
        try:
            doc = await self.db.etl_runs.find_one({"_id": ObjectId(run_id)})
        except InvalidId:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "El id de la ejecucion no es valido.")
        if not doc:
            await context.abort(grpc.StatusCode.NOT_FOUND, "No existe esa ejecucion.")
        return doc

    async def _same_key(self, source: str, key: str) -> dict | None:
        return await self.db.etl_runs.find_one({"source": source, "request_key": key})

    async def _wait_same_key(self, source: str, key: str) -> dict | None:
        """La fuente esta ocupada: puede ser esta misma peticion, repetida a la vez y aun sin apuntar."""
        for _ in range(10):
            if found := await self._same_key(source, key):
                return found
            await asyncio.sleep(0.05)
        return None

    async def StartRun(self, request, context):  # noqa: N802 (nombre fijado por el contrato)
        await _check_secret(context)
        source, key = request.source, request.request_key.strip()
        if source not in etl.SOURCES:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"No existe la fuente {source!r}.")
        if not key or len(key) > 100:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Falta la clave de idempotencia (request_key).")
        if found := await self._same_key(source, key):  # repetida: la misma ejecucion, no otra
            return to_run(found)
        try:
            run = await etl.start(self.db, self.redis, source, "manual", request_key=key)
        except DuplicateKeyError:  # la misma clave, a la vez: gana la primera
            return to_run(await self._same_key(source, key))
        except ApiError as exc:
            if exc.code == "source_paused":
                retry = (exc.headers or {}).get("Retry-After", "60")
                await context.abort(grpc.StatusCode.FAILED_PRECONDITION, exc.message,
                                    trailing_metadata=(("retry-after", retry),))
            if found := await self._wait_same_key(source, key):
                return to_run(found)
            await context.abort(grpc.StatusCode.ABORTED, exc.message)
        # Se ejecuta aparte: la llamada contesta ya y el progreso se sigue con WatchRun.
        task = asyncio.create_task(etl.execute(self.db, self.redis, run))
        self.running.add(task)
        task.add_done_callback(self.running.discard)
        event("ingestion_run_started", source=source, run_id=str(run["_id"]))
        return to_run(run)

    async def GetRun(self, request, context):  # noqa: N802
        await _check_secret(context)
        return to_run(await self._find(request.run_id, context))

    async def _read(self, read, request, context):
        await _check_secret(context)
        if request.source not in etl.SOURCES or request.page < 1 or not 1 <= request.limit <= 100:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Fuente o pagina no validas.")
        try:
            return await read(self.db, request.source, request.page, request.limit)
        except PyMongoError:
            await context.abort(grpc.StatusCode.UNAVAILABLE, "La base de datos no responde.")

    async def ListRuns(self, request, context):  # noqa: N802
        return await self._read(runs_page, request, context)

    async def ListResults(self, request, context):  # noqa: N802
        return await self._read(results_page, request, context)

    async def WatchRun(self, request, context):  # noqa: N802
        """Manda el progreso cada vez que cambia (y un latido cada 5 s) hasta que la ejecucion acaba."""
        await _check_secret(context)
        doc = await self._find(request.run_id, context)
        last, quiet, waited = None, 0.0, 0.0
        while True:
            now = to_event(doc)
            if now != last or quiet >= HEARTBEAT:
                yield now
                last, quiet = now, 0.0
            if now.finished or waited >= WATCH_LIMIT:
                return
            await asyncio.sleep(WATCH_EVERY)
            quiet, waited = quiet + WATCH_EVERY, waited + WATCH_EVERY
            doc = await self.db.etl_runs.find_one({"_id": doc["_id"]}) or doc


async def serve(db, redis, port: int):
    """Arranca el servidor gRPC en el puerto interno. Devuelve el servidor, ya escuchando."""
    server = grpc.aio.server()
    rpc.add_IngestionServicer_to_server(Ingestion(db, redis), server)
    server.add_insecure_port(f"[::]:{port}")  # sin TLS: solo dentro de la red de Docker (ver README)
    await server.start()
    if not get_settings().ingestion_secret:
        event("ingestion_without_secret", 30, detail="INGESTION_SECRET vacio: se rechazan todas las llamadas")
    event("ingestion_started", port=port)
    return server
