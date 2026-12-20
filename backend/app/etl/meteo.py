"""ETL del tiempo: Open-Meteo, sin clave. Una peticion para las 12 estaciones, cada hora."""
from datetime import date, datetime

from ..config import get_settings
from ..external import get_json
from ..resorts import RESORTS
from .comun import Source

PAST_DAYS, FORECAST_DAYS = 45, 11  # la web mira 30 dias atras y 10 adelante
# campo de Open-Meteo -> (campo nuestro, multiplicar por, decimales, minimo y maximo creibles)
WEATHER = {
    "snowfall_sum": ("snowfall_cm", 1, 1, 0, 300),
    "snow_depth_mean": ("snow_depth_cm", 100, 0, 0, 1000),  # viene en metros
    "temperature_2m_min": ("temp_min_c", 1, 1, -50, 45),
    "temperature_2m_max": ("temp_max_c", 1, 1, -50, 45),
    "wind_speed_10m_max": ("wind_max_kmh", 1, 0, 0, 300),
}


async def extract_weather() -> list[dict]:
    """Una sola peticion para las 12 estaciones, a media altura entre la base y la cima."""
    def join(values):
        return ",".join(str(v) for v in values)

    data = await get_json(get_settings().weather_url, {
        "latitude": join(r["lat"] for r in RESORTS), "longitude": join(r["lon"] for r in RESORTS),
        "elevation": join((r["base_m"] + r["top_m"]) // 2 for r in RESORTS),
        "daily": join(WEATHER), "past_days": PAST_DAYS, "forecast_days": FORECAST_DAYS,
        "timezone": "Europe/Madrid", "wind_speed_unit": "kmh"}, timeout=20)
    if not isinstance(data, list) or len(data) != len(RESORTS):
        raise ValueError("Open-Meteo no ha devuelto todas las estaciones")
    return data


def transform_weather(raw: list[dict], day0: date, now: datetime) -> list[dict]:
    """Un documento por estacion y dia. Un valor que falta o no es creible queda en None."""
    docs = []
    for resort, place in zip(RESORTS, raw, strict=True):
        daily = place["daily"]
        for i, day in enumerate(daily["time"]):
            values = {}
            for source, (field, factor, decimals, low, high) in WEATHER.items():
                value = daily[source][i]
                value = None if value is None else round(value * factor, decimals or None)
                values[field] = value if value is not None and low <= value <= high else None
            if all(v is None for v in values.values()):
                continue
            docs.append({"resort_id": resort["_id"], "date": date.fromisoformat(day).isoformat(),
                         "kind": "observed" if day < day0.isoformat() else "forecast",
                         **values, "updated_at": now})
    return docs


def count_days(raw: list[dict]) -> int:
    """Lo que trae Open-Meteo: un dia de cada estacion es un registro."""
    return sum(len(place["daily"]["time"]) for place in raw)


SOURCE = Source("weather_daily", ("resort_id", "date", "kind"), extract_weather, transform_weather,
                count=count_days)
