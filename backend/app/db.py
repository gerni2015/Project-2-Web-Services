"""Conexion con MongoDB (replica set de 3 nodos) e indices.

Contrato de datos: quien rellene estas colecciones debe usar estos campos.

resorts         _id, name, short, region, lat, lon, base_m, top_m
resort_status   resort_id, measured_at, is_open (None = no se sabe), lifts_open,
                lifts_total, slopes_open, slopes_total, slopes_open_pct, slopes_open_km,
                slopes_total_km, avalanche_level (1-5), credits (webs a citar), updated_at
weather_daily   resort_id, date, kind (observed|forecast), snowfall_cm,
                snow_depth_cm, temp_min_c, temp_max_c, wind_max_kmh, updated_at
crowds          resort_id, date, level (1 baja, 2 media, 3 alta), updated_at
fuel_prices     station_id, date, brand, town, region (aragon|catalunya|None),
                location (GeoJSON), diesel, gas95, gas98 (None = no lo vende), measured_at
                (hora de la lista del Ministerio), updated_at
charging_points site_id, name, address, town, province, region (aragon|catalunya), operator, max_kw,
                points, connectors (tipos, en palabras), hours, location (GeoJSON), last_updated (de la fuente),
                updated_at (ver etl/recarga.py)
traffic_incidents  source (dgt|sct), incident_id, road, km, place, type, description, severity (1-5),
                location (GeoJSON), resorts [{id, km}], started_at, seen_at, active, ended_at
                (ver etl/trafico.py)
etl_runs        source, trigger (scheduled|manual), started_at, duration_ms, status (running|ok|error),
                stage (en que paso va), request_key (idempotencia de StartRun),
                saved, error

`date` es siempre texto "AAAA-MM-DD"; `measured_at` y `updated_at`, fecha en UTC.
Los datos de ejemplo llevan ademas `demo: true`.
"""
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from .config import get_settings


def create_client() -> AsyncMongoClient:
    return AsyncMongoClient(
        get_settings().mongo_url,
        tz_aware=True,
        serverSelectionTimeoutMS=4000,
        connectTimeoutMS=2000,
        socketTimeoutMS=10000,
        # Si cae el nodo principal, se lee de una copia mientras se elige otro.
        readPreference="primaryPreferred",
        # Una escritura se da por buena cuando la tienen al menos 2 de los 3 nodos.
        w="majority",
    )


async def create_indexes(db: AsyncDatabase) -> None:
    # El email es unico solo entre cuentas activas: al borrar una, queda libre.
    await db.users.create_index("email", unique=True, partialFilterExpression={"active": True})
    await db.refresh_tokens.create_index("user_id")
    await db.refresh_tokens.create_index("expires_at", expireAfterSeconds=0)

    await db.resort_status.create_index(
        [("resort_id", ASCENDING), ("measured_at", DESCENDING)], unique=True
    )
    await db.weather_daily.create_index(
        [("resort_id", ASCENDING), ("date", ASCENDING), ("kind", ASCENDING)], unique=True
    )
    await db.crowds.create_index([("resort_id", ASCENDING), ("date", ASCENDING)], unique=True)
    await db.fuel_prices.create_index([("station_id", ASCENDING), ("date", DESCENDING)], unique=True)
    await db.fuel_prices.create_index([("location", "2dsphere")])
    await db.fuel_prices.create_index([("date", DESCENDING)])
    await db.charging_points.create_index("site_id", unique=True)
    await db.charging_points.create_index([("location", "2dsphere")])

    # Trafico: una por incidencia y fuente. Las acabadas se borran solas a los 90 dias.
    await db.traffic_incidents.create_index([("source", ASCENDING), ("incident_id", ASCENDING)], unique=True)
    await db.traffic_incidents.create_index([("location", "2dsphere")])
    await db.traffic_incidents.create_index([("resorts.id", ASCENDING), ("active", ASCENDING)])
    await db.traffic_incidents.create_index("ended_at", expireAfterSeconds=90 * 24 * 3600)

    # Historial de los ETL: se borra solo a los 90 dias.
    await db.etl_runs.create_index("started_at", expireAfterSeconds=90 * 24 * 3600)
    await db.etl_runs.create_index([("source", ASCENDING), ("started_at", DESCENDING)])
    # Idempotencia de StartRun (gRPC): una clave, una ejecucion. Las del programador no llevan clave.
    await db.etl_runs.create_index([("source", ASCENDING), ("request_key", ASCENDING)], unique=True,
                                   partialFilterExpression={"request_key": {"$type": "string"}})

    # Estadisticas de uso: se borran solas a los 30 dias.
    await db.request_logs.create_index("ts", expireAfterSeconds=30 * 24 * 3600)
