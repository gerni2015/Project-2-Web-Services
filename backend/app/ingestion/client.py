"""Lo que usa la API REST para hablar con el servicio de ingesta por gRPC.

Cada llamada lleva tiempo limite (GRPC_TIMEOUT_SECONDS) y el secreto compartido. Los errores gRPC se pasan a
HTTP aqui y en ningun otro sitio (`to_http`):

    INVALID_ARGUMENT     400  bad_request
    NOT_FOUND            404  not_found
    ABORTED              409  already_running        la fuente ya se esta actualizando
    FAILED_PRECONDITION  503  source_paused          circuit breaker abierto (con Retry-After)
    UNAVAILABLE          503  ingestion_unavailable  el servicio de ingesta no contesta (o no hay conexion en 1 s)
    DEADLINE_EXCEEDED    504  ingestion_timeout      no ha contestado a tiempo
    UNAUTHENTICATED      500  internal_error         el secreto no coincide: es un fallo de configuracion
    cualquier otro       502  ingestion_error
"""
import asyncio
import json
from collections.abc import AsyncIterator

import grpc
from ingestion.v1 import ingestion_pb2 as pb
from ingestion.v1 import ingestion_pb2_grpc as rpc

from ..errors import ApiError
from ..logs import request_id_var
from . import REQUEST_ID_HEADER, SECRET_HEADER

WATCH_TIMEOUT = 15 * 60  # el progreso de una ejecucion se puede seguir, como mucho, 15 minutos
CONNECT_TIMEOUT = 1.0  # sin conexion en 1 s, el servicio se da por caido (503), sin esperar al tiempo limite

_HTTP = {
    grpc.StatusCode.INVALID_ARGUMENT: (400, "bad_request"),
    grpc.StatusCode.NOT_FOUND: (404, "not_found"),
    grpc.StatusCode.ABORTED: (409, "already_running"),
    grpc.StatusCode.FAILED_PRECONDITION: (503, "source_paused"),
    grpc.StatusCode.UNAVAILABLE: (503, "ingestion_unavailable"),
    grpc.StatusCode.DEADLINE_EXCEEDED: (504, "ingestion_timeout"),
    grpc.StatusCode.UNAUTHENTICATED: (500, "internal_error"),
}
_MESSAGES = {
    "ingestion_unavailable": "El servicio de ingesta no está disponible. Los datos guardados se siguen viendo.",
    "ingestion_timeout": "El servicio de ingesta no ha contestado a tiempo.",
    "internal_error": "Ha fallado algo en el servidor.",
    "ingestion_error": "El servicio de ingesta ha devuelto un error.",
}


def _down() -> ApiError:
    return ApiError(503, "ingestion_unavailable", _MESSAGES["ingestion_unavailable"], {"Retry-After": "30"})


def to_http(exc: grpc.aio.AioRpcError) -> ApiError:
    status, code = _HTTP.get(exc.code(), (502, "ingestion_error"))
    headers = None
    if code == "source_paused":
        retry = dict(exc.trailing_metadata() or ()).get("retry-after")
        headers = {"Retry-After": retry} if retry else None
    message = _MESSAGES.get(code) or exc.details() or "Error del servicio de ingesta."
    return ApiError(status, code, message, headers)


def run_to_dict(run: pb.Run) -> dict:
    return {"run_id": run.run_id, "source": run.source, "status": run.status, "trigger": run.trigger or None,
            "fetched": None if run.fetched < 0 else run.fetched, "saved": run.stored, "error": run.error or None,
            "started_at": run.started_at or None, "finished_at": run.finished_at or None,
            "duration_ms": None if run.duration_ms < 0 else run.duration_ms}


def _stored(run: pb.Run) -> dict:
    """Una ejecucion con el formato de /history y de `last_run`: el id va en `_id`."""
    fields = run_to_dict(run)
    return {"_id": fields.pop("run_id"), **fields}


def runs_to_dict(page: pb.RunPage) -> dict:
    return {"items": [_stored(r) for r in page.runs], "total": page.total}


def results_to_dict(page: pb.ResultPage) -> dict:
    return {"last_run": _stored(page.last_run) if page.HasField("last_run") else None,
            "items": [json.loads(i) for i in page.items], "total": page.total}


def event_to_dict(ev: pb.RunEvent) -> dict:
    return {"run_id": ev.run_id, "status": ev.status, "fetched": None if ev.fetched < 0 else ev.fetched,
            "saved": ev.stored, "message": ev.message, "finished": ev.finished}


class IngestionClient:
    def __init__(self, url: str, secret: str, timeout: float):
        self.channel = grpc.aio.insecure_channel(url)
        self.stub = rpc.IngestionStub(self.channel)
        self.secret = secret
        self.timeout = timeout

    @property
    def metadata(self) -> tuple:
        """El secreto y el request_id: asi los logs de la ingesta llevan el de la peticion que la lanzo."""
        return (SECRET_HEADER, self.secret), (REQUEST_ID_HEADER, request_id_var.get() or "")

    async def _connected(self) -> None:
        """Si el contenedor esta parado, gRPC reintenta hasta el tiempo limite: aqui se corta antes, con 503."""
        if self.channel.get_state(try_to_connect=True) == grpc.ChannelConnectivity.READY:
            return
        try:
            async with asyncio.timeout(CONNECT_TIMEOUT):
                await self.channel.channel_ready()
        except TimeoutError:
            raise _down() from None

    async def _call(self, method, message):
        """Toda llamada normal pasa por aqui: conexion, tiempo limite, secreto y errores."""
        await self._connected()
        try:
            return await method(message, timeout=self.timeout, metadata=self.metadata)
        except grpc.aio.AioRpcError as exc:
            raise to_http(exc) from None

    async def start_run(self, source: str, request_key: str) -> dict:
        return run_to_dict(await self._call(self.stub.StartRun, pb.StartRunRequest(source=source, request_key=request_key)))

    async def get_run(self, run_id: str) -> dict:
        return run_to_dict(await self._call(self.stub.GetRun, pb.GetRunRequest(run_id=run_id)))

    async def runs_page(self, source: str, page: int, limit: int) -> pb.RunPage:
        return await self._call(self.stub.ListRuns, pb.PageRequest(source=source, page=page, limit=limit))

    async def results_page(self, source: str, page: int, limit: int) -> pb.ResultPage:
        return await self._call(self.stub.ListResults, pb.PageRequest(source=source, page=page, limit=limit))

    async def watch_run(self, run_id: str) -> AsyncIterator[dict]:
        """El progreso de una ejecucion, hasta que acaba. Los errores salen como ApiError."""
        await self._connected()
        call = self.stub.WatchRun(pb.GetRunRequest(run_id=run_id), timeout=WATCH_TIMEOUT, metadata=self.metadata)
        try:
            async for ev in call:
                yield event_to_dict(ev)
        except grpc.aio.AioRpcError as exc:
            raise to_http(exc) from None
        finally:
            call.cancel()

    async def ready(self, seconds: float = 1.0) -> bool:
        """Si el servicio contesta. Para /health: un servicio caido no tumba la API."""
        try:
            async with asyncio.timeout(seconds):
                await self.channel.channel_ready()
        except TimeoutError:
            return False
        return True

    async def close(self) -> None:
        await self.channel.close()
