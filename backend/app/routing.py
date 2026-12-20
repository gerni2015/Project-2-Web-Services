"""Rutas reales por carretera, con OSRM (carreteras de OpenStreetMap, sin clave).

Las rutas de las ciudades a las estaciones no cambian: estan guardadas en `routes.json`.
Solo se pregunta a OSRM al salir de una ubicacion propia o al pasar por una gasolinera.
Si OSRM falla, se devuelve una estimacion en linea recta y la web lo avisa.

Para rehacer el fichero (al cambiar ciudades, estaciones o accesos):
    docker compose run --rm -v ./backend/app:/srv/app -u root api python -m app.routing
"""
import asyncio
import json
import ssl
import time
from functools import lru_cache
from pathlib import Path

import httpx

from .config import get_settings
from .external import get_json
from .logs import event
from .resorts import CITIES, RESORTS
from .route import estimate, simplify

FILE = Path(__file__).with_name("routes.json")
TIMEOUT = 5
REST = 30  # segundos sin insistir despues de un fallo, para no dejar la web esperando

_down_until = 0.0


def key(*points) -> str:
    return ">".join(f"{lat:.4f},{lon:.4f}" for lat, lon in points)


@lru_cache
def saved() -> dict[str, dict]:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


async def _ask(points: list[tuple[float, float]]) -> dict:
    """Una ruta de OSRM."""
    path = ";".join(f"{lon},{lat}" for lat, lon in points)
    url = f"{get_settings().routing_url}/route/v1/driving/{path}"
    data = await get_json(url, {"overview": "full", "geometries": "geojson"}, TIMEOUT)
    best = data["routes"][0]
    line = simplify([(lat, lon) for lon, lat in best["geometry"]["coordinates"]])
    return {"km": round(best["distance"] / 1000), "minutes": round(best["duration"] / 60),
            "points": [(round(lat, 5), round(lon, 5)) for lat, lon in line], "estimated": False}


async def road_route(*points: tuple[float, float]) -> dict:
    """Ruta en coche por los puntos dados: salida, (parada) y destino."""
    global _down_until
    if not get_settings().routing_url:
        return estimate(*points)
    if route := saved().get(key(*points)):
        return route
    if time.monotonic() < _down_until:
        return estimate(*points)
    try:
        return await _ask(list(points))
    except (httpx.HTTPError, ssl.SSLError, KeyError, IndexError, ValueError) as exc:
        _down_until = time.monotonic() + REST
        # Solo el tipo de error: el texto lleva la direccion, y en ella va la ubicacion de la persona.
        event("routing_unavailable", 30, error=type(exc).__name__)
        return estimate(*points)


async def build() -> None:
    routes = {}
    for name, lat, lon in CITIES.values():
        for resort in RESORTS:
            routes[key((lat, lon), resort["access"])] = route = await _ask([(lat, lon), resort["access"]])
            print(f"{name} - {resort['name']}: {route['km']} km, {route['minutes']} min, {len(route['points'])} puntos")
            await asyncio.sleep(1.1)  # es un servidor gratuito y compartido
    FILE.write_text(json.dumps(routes, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(build())
