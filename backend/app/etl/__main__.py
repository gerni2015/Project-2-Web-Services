"""`python -m app.etl`: el servicio de ingesta. Hace dos cosas a la vez:

- el programador: actualiza cada fuente cuando le toca;
- el servidor gRPC (ingestion/server.py): la API le pide ejecuciones a mano y sigue su progreso.
"""
import asyncio

from ..cache import create_redis
from ..config import get_settings
from ..db import create_client
from ..ingestion.server import serve
from ..logs import setup_logging
from . import schedule


async def main() -> None:
    setup_logging()
    settings = get_settings()
    async with create_client() as client:
        server = await serve(client[settings.mongo_db], create_redis(), settings.ingestion_port)
        try:
            await asyncio.gather(schedule(), server.wait_for_termination())
        finally:
            await server.stop(grace=5)


asyncio.run(main())
