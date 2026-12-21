"""Ruta y parada para repostar o cargar. Formulas puras, sin base de datos."""
from math import cos, hypot, radians

from .scoring import haversine_km

# La carretera de montana da muchas curvas: los km reales son unas 1,4 veces la linea recta.
ROAD_FACTOR = 1.4
AVERAGE_KMH = 70
SHORT_DETOUR_KM = 5  # entre ida y vuelta: mas, y no compensa por unos centimos
FAST_KW = 50  # desde aqui, una carga rapida: en media hora da para el viaje


def estimate(*points) -> dict:
    """Cuando no hay ruta real: linea recta por 1,4."""
    km = sum(haversine_km(*a, *b) for a, b in zip(points, points[1:])) * ROAD_FACTOR
    return {"km": round(km), "minutes": round(km / AVERAGE_KMH * 60), "points": list(points), "estimated": True}


def simplify(points: list[tuple[float, float]], tolerance: float = 0.0002) -> list[tuple[float, float]]:
    """Quita los puntos que no cambian el dibujo (Douglas-Peucker, unos 20 metros).

    Una ruta de OSRM trae unos 5.000 puntos; asi quedan unos cientos y se ve igual.
    """
    keep, pending = {0, len(points) - 1}, [(0, len(points) - 1)]
    while pending:
        first, last = pending.pop()
        (y1, x1), (y2, x2) = points[first], points[last]
        dx, dy = x2 - x1, y2 - y1
        length = dx * dx + dy * dy
        worst, at = tolerance, None
        for i in range(first + 1, last):
            y, x = points[i]
            t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / length)) if length else 0.0
            away = hypot(x - x1 - t * dx, y - y1 - t * dy)
            if away > worst:
                worst, at = away, i
        if at is not None:
            keep.add(at)
            pending += [(first, at), (at, last)]
    return [points[i] for i in sorted(keep)]


def project(points: list[tuple[float, float]], lat: float, lon: float) -> tuple[float, float]:
    """A cuantos km de la ruta esta un punto, y a que altura de ella (de 0 a 1)."""
    k = cos(radians(lat))
    flat = [((b - lon) * 111.32 * k, (a - lat) * 110.57) for a, b in points]  # km, con el punto en (0, 0)
    best, done = (float("inf"), 0.0), 0.0
    for (x1, y1), (x2, y2) in zip(flat, flat[1:]):
        dx, dy = x2 - x1, y2 - y1
        length = hypot(dx, dy)
        t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / length**2)) if length else 0.0
        best = min(best, (hypot(x1 + t * dx, y1 + t * dy), done + t * length))
        done += length
    return best[0], best[1] / done if done else 0.0


def along(route: dict, stations: list[dict]) -> list[dict]:
    """Las gasolineras cercanas a la ruta, con su km y lo que obligan a desviarse (ida y vuelta)."""
    corridor = 15 if route["estimated"] else 5  # sin trazado real hay que abrir mas la mano
    points = route["points"]
    found = []
    for s in stations:
        offset, at = project(points, s["lat"], s["lon"])
        if offset <= corridor:
            found.append({**s, "km": round(at * route["km"]), "detour_km": round(2 * offset * ROAD_FACTOR)})
    return sorted(found, key=lambda s: s["km"])


def _power(charger: dict) -> float:
    return charger.get("max_kw") or 0


def choose_stop(stations: list[dict], fuel: str) -> dict:
    """Donde parar por el camino. Da las tres mejores opciones, la primera es la recomendada.

    Gasolina: la mas barata de las que piden menos de 5 km de desvio (empate: menos desvio).
    Si todas quedan lejos, la de menos desvio.
    Electrico: el cargador rapido (50 kW o mas) que menos te desvia. Si no hay, el mas potente.
    """
    if fuel == "electric":
        fast = [s for s in stations if _power(s) >= FAST_KW]
        options = sorted(fast, key=lambda s: (s["detour_km"], -_power(s))) if fast \
            else sorted(stations, key=lambda s: (-_power(s), s["detour_km"]))
    else:
        near = [s for s in stations if s["detour_km"] < SHORT_DETOUR_KM]
        options = sorted(near, key=lambda s: (s["price"], s["detour_km"])) if near \
            else sorted(stations, key=lambda s: (s["detour_km"], s["price"]))
    return {"status": "stop" if options else "no_station", "options": options[:3]}
