"""Se ejecuta una vez antes de arrancar la API: indices, estaciones y primer admin."""
import asyncio
from datetime import UTC, datetime

from pymongo.errors import DuplicateKeyError

from . import demo
from .config import get_settings
from .db import create_client, create_indexes
from .logs import event, setup_logging
from .resorts import RESORTS
from .security import hash_password


async def prepare(db) -> None:
    settings = get_settings()
    await create_indexes(db)
    for resort in RESORTS:
        await db.resorts.replace_one({"_id": resort["_id"]}, resort, upsert=True)

    if await db.users.find_one({"role": "admin", "active": True}) is None:
        try:
            await db.users.insert_one({
                "email": settings.admin_email.lower(), "name": "Administrador", "role": "admin", "active": True,
                "favorites": [], "password_hash": await hash_password(settings.admin_password),
                "created_at": datetime.now(UTC)})
            event("admin_created")
        except DuplicateKeyError:
            event("admin_not_created", 30, reason="ese email ya lo usa otra cuenta")

    if settings.load_demo_data:
        event("demo_data_loaded", collections=await demo.load(db))


async def main() -> None:
    setup_logging()
    settings = get_settings()
    if settings.jwt_secret.startswith("cambia-"):
        event("insecure_config", 30, detail="JWT_SECRET es el de ejemplo: cambialo en .env")
    async with create_client() as client:
        await prepare(client[settings.mongo_db])


if __name__ == "__main__":
    asyncio.run(main())
