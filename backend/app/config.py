"""Configuracion: todo llega por variables de entorno (ver .env.example)."""
from functools import lru_cache

from pydantic import EmailStr, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    mongo_url: str = "mongodb://localhost:27017"
    mongo_db: str = "pyrenees"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = Field(min_length=32)
    access_token_minutes: int = 15
    refresh_token_days: int = 7

    admin_email: EmailStr
    admin_password: str = Field(min_length=8)

    # Vacio: sin rutas reales, solo la estimacion en linea recta (asi van los tests).
    routing_url: str = "https://router.project-osrm.org"

    weather_url: str = "https://api.open-meteo.com/v1/forecast"
    slopes_url: str = "https://liftradar.eu/json/index.json"
    etl_minutes: int = Field(60, ge=15)  # cada cuanto se actualizan el tiempo y las pistas
    # Trafico (cada 15 minutos): la DGT para Aragon y el Servei Catala de Transit para Cataluna.
    dgt_url: str = "https://nap.dgt.es/datex2/v3/dgt/SituationPublication/datex2_v37.xml"
    sct_url: str = "https://www.gencat.cat/transit/opendata/incidenciesGML.xml"
    # Precios de las gasolineras (cada 6 horas), del Ministerio para la Transicion Ecologica.
    fuel_url: str = "https://energia.serviciosmin.gob.es/ServiciosRestCarburantes/PreciosCarburantes"
    # Puntos de recarga electrica (una vez al dia), de la DGT y el MITERD.
    charging_url: str = "https://nap.dgt.es/datex2/v3/miterd/EnergyInfrastructureTablePublication/electrolineras.xml"

    # Servicio de ingesta (los ETL) por gRPC, solo en la red interna de Docker. El secreto lo comparten la API y
    # el servicio; vacio, el servicio no acepta ninguna llamada.
    ingestion_url: str = "etl:50051"
    ingestion_secret: str = ""
    ingestion_port: int = 50051
    grpc_timeout_seconds: float = 5.0
    ingestion_reads: bool = True  # false: /history y /results van directos a MongoDB, para medir lo que cuesta gRPC

    load_demo_data: bool = False
    cache_enabled: bool = True
    cache_ttl_seconds: int = 60
    rate_limit_per_minute: int = 300
    login_limit_per_minute: int = 10
    cors_origins: str = "http://localhost:3000"

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
