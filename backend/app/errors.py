"""Un unico formato de error para toda la API."""
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from pymongo.errors import PyMongoError
from starlette.exceptions import HTTPException as StarletteHTTPException

from .logs import event, request_id_var


class ErrorDetail(BaseModel):
    field: str
    message: str


class ErrorBody(BaseModel):
    code: str
    message: str
    details: list[ErrorDetail] = []
    request_id: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        self.status, self.code, self.message, self.headers = status, code, message, headers


def error_response(status, code, message, details=None, headers=None) -> JSONResponse:
    body = {"code": code, "message": message, "details": details or [], "request_id": request_id_var.get()}
    return JSONResponse({"error": body}, status_code=status, headers=headers)


def register_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return error_response(exc.status, exc.code, exc.message, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        details = [
            {"field": ".".join(str(p) for p in e["loc"][1:]) or str(e["loc"][0]), "message": e["msg"]}
            for e in exc.errors()
        ]
        return error_response(400, "invalid_request", "Hay datos que no son válidos.", details)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException):
        texts = {404: ("not_found", "Esa dirección no existe."), 405: ("method_not_allowed", "Método no permitido.")}
        code, message = texts.get(exc.status_code, ("http_error", str(exc.detail)))
        return error_response(exc.status_code, code, message, headers=exc.headers)

    @app.exception_handler(PyMongoError)
    async def database_error(_: Request, exc: PyMongoError):
        event("database_error", 40, error=type(exc).__name__, detail=str(exc)[:300])
        return error_response(
            503, "database_unavailable", "La base de datos no responde. Vuelve a probar en unos segundos.",
            headers={"Retry-After": "5"},
        )


_TEXTS = {400: "Datos no válidos", 401: "Falta el token, ha caducado o no es válido",
          403: "Sin permiso", 404: "No existe", 409: "Conflicto", 429: "Demasiadas peticiones",
          502: "La fuente externa falla",
          503: "No disponible ahora (base de datos caída, fuente en pausa o servicio de ingesta caído)",
          504: "El servicio de ingesta no ha contestado a tiempo"}


def errors(*codes: int) -> dict:
    """Documenta los errores posibles de un endpoint en OpenAPI."""
    return {c: {"model": ErrorResponse, "description": _TEXTS[c]} for c in codes}


def example(body: dict, *codes: int, status: int = 200) -> dict:
    """Documenta en OpenAPI un ejemplo de respuesta y los errores posibles."""
    return {status: {"content": {"application/json": {"example": body}}}, **errors(*codes)}
