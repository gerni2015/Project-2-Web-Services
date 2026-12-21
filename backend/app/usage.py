"""Middleware: request_id, log de cada peticion y estadisticas de uso.

Las estadisticas se guardan en memoria y se escriben en MongoDB cada 2 segundos,
para no anadir una escritura a cada peticion.
"""
import asyncio
import re
import time
from datetime import UTC, datetime
from uuid import uuid4

from pymongo.errors import PyMongoError

from .errors import error_response
from .logs import event, log, request_id_var

_VALID_ID = re.compile(rb"^[A-Za-z0-9-]{8,64}$")
_VALID_TEST = re.compile(rb"^[A-Za-z0-9-]{1,40}$")  # nombre de la prueba de carga (cabecera X-Load-Test)
_NOT_COUNTED = ("/health", "/views")  # no son uso de la API: el vigilante de Docker y el aviso de pagina vista
_buffer: list[dict] = []
MAX_BUFFER = 5000


class RequestMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        headers = dict(scope["headers"])
        incoming, test = headers.get(b"x-request-id", b""), headers.get(b"x-load-test", b"")
        request_id = incoming.decode() if _VALID_ID.match(incoming) else uuid4().hex
        token = request_id_var.set(request_id)
        start, status, started = time.perf_counter(), 500, False

        async def send_with_id(message):
            nonlocal status, started
            if message["type"] == "http.response.start":
                status, started = message["status"], True
                message["headers"] = [*message["headers"], (b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            log.exception("unhandled_error")
            if started:
                raise
            response = error_response(500, "internal_error", "Ha fallado algo en el servidor.")
            await response(scope, receive, send_with_id)
        finally:
            route = getattr(scope.get("route"), "path", None) or "(ruta desconocida)"
            if route not in _NOT_COUNTED:
                state = scope.get("state", {})
                entry = {"method": scope["method"], "route": route, "status": status,
                         "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                         "user_id": state.get("user_id")}
                event("request", 40 if status >= 500 else 20, path=scope["path"], user=state.get("user"),
                      role=state.get("role"), test=test.decode() if _VALID_TEST.match(test) else None, **entry)
                if len(_buffer) < MAX_BUFFER:
                    _buffer.append({"ts": datetime.now(UTC), "request_id": request_id, **entry})
            request_id_var.reset(token)


async def flush(db) -> None:
    if not _buffer:
        return
    batch, _buffer[:] = _buffer[:], []
    try:
        await db.request_logs.insert_many(batch, ordered=False)
    except PyMongoError as exc:
        event("usage_not_saved", 30, lost=len(batch), error=type(exc).__name__)


async def flush_forever(db) -> None:
    while True:
        await asyncio.sleep(2)
        await flush(db)
