import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi

from . import usage
from .cache import create_redis
from .config import get_settings
from .db import create_client
from .errors import register_handlers
from .ingestion.client import IngestionClient
from .logs import event, setup_logging
from .routers import admin, analytics, auth, etl, users, views


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    app.state.mongo = create_client()
    app.state.db = app.state.mongo[get_settings().mongo_db]
    app.state.redis = create_redis()
    settings = get_settings()
    # El servicio de ingesta (gRPC). Si esta caido, la API arranca igual y sigue sirviendo lo guardado.
    app.state.ingestion = IngestionClient(settings.ingestion_url, settings.ingestion_secret, settings.grpc_timeout_seconds)
    writer = asyncio.create_task(usage.flush_forever(app.state.db))
    event("api_started")
    yield
    writer.cancel()
    await usage.flush(app.state.db)
    await app.state.redis.aclose()
    await app.state.ingestion.close()
    await app.state.mongo.close()


app = FastAPI(title="Pyrenees Snow", version="1.0.0", lifespan=lifespan,
              description="Esquí en Aragón, Catalunya y Andorra. Entra con `POST /auth/login` y pega el "
                          "`access_token` en **Authorize**.")
register_handlers(app)
app.add_middleware(usage.RequestMiddleware)
app.add_middleware(CORSMiddleware, allow_origins=get_settings().origins, allow_methods=["GET", "POST", "PUT", "DELETE"],
                   allow_headers=["Authorization", "Content-Type", "Idempotency-Key"], expose_headers=["X-Request-ID", "X-Cache", "X-Served-By"])

for router in (auth.router, users.router, analytics.public, analytics.router, etl.router, admin.router, admin.health_router, views.router):
    app.include_router(router)


def openapi():
    """Quita el 422 que FastAPI documenta solo: aqui los datos no validos dan 400."""
    if not app.openapi_schema:
        schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        for path in schema["paths"].values():
            for operation in path.values():
                operation["responses"].pop("422", None)
        for name in ("HTTPValidationError", "ValidationError"):
            schema["components"]["schemas"].pop(name, None)
        app.openapi_schema = schema
    return app.openapi_schema


app.openapi = openapi
