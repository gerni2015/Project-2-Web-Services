"""Ruta y parada para repostar. Formulas puras, sin base de datos."""
from math import cos, hypot, radians

from .scoring import haversine_km

# La carretera de montana da muchas curvas: los km reales son unas 1,4 veces la linea recta.
ROAD_FACTOR = 1.4
AVERAGE_KMH = 70
MIN_LITRES = 5  # nadie para a poner un litro
RESERVE = 0.10  # parte del deposito que no se quiere gastar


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


def choose_stop(route_km: float, stations: list[dict], consumption: float, tank: float, level: float) -> dict:
    """Donde repostar para ir y volver. `level` es la parte del deposito que queda, de 0 a 1.

    1. Si con lo que queda se va y se vuelve sin tocar la reserva, no hace falta parar.
    2. Solo valen gasolineras a las que se llega sin tocar la reserva.
    3. Gana la mas barata contando los litros que cuesta desviarse: asi no se hacen
       15 km de mas para ahorrar un euro.
    """
    per_km, reserve, have = consumption / 100, tank * RESERVE, tank * level
    trip = 2 * route_km * per_km
    range_km = round(max(0.0, have - reserve) / per_km)
    if have - reserve >= trip:
        return {"status": "not_needed", "range_km": range_km, "options": []}

    def option(s):
        to_station = s["km"] + s["detour_km"] / 2
        left = max(0.0, have - to_station * per_km)
        need = trip + s["detour_km"] * per_km + reserve - have  # para volver a casa con la reserva entera
        litres = min(max(need, MIN_LITRES), tank - left)
        rest = route_km - s["km"] + s["detour_km"] / 2
        return {**s, "litres": round(litres, 1), "pay_eur": round(litres * s["price"], 2),
                "covers_return": need <= tank - left, "_cost": need * s["price"],
                "_arrives": left + litres >= rest * per_km}

    def reachable(litres):
        rows = [option(s) for s in stations if (s["km"] + s["detour_km"] / 2) * per_km <= litres]
        return [o for o in rows if o["_arrives"]]

    status = "stop"
    options = sorted(reachable(have - reserve), key=lambda o: (not o["covers_return"], o["_cost"]))
    if not options:  # va muy justo: se usa la reserva y se para en la primera que haya
        status = "urgent"
        options = sorted(reachable(have * 0.8), key=lambda o: o["km"])
    if not options:
        return {"status": "no_station", "range_km": range_km, "options": []}
    average = sum(o["price"] for o in options) / len(options)
    for o in options:
        saved = (average - o["price"]) * o["litres"] - o["detour_km"] * per_km * o["price"]
        o["saving_eur"] = round(max(0.0, saved), 2)
        del o["_cost"], o["_arrives"]
    return {"status": status, "range_km": range_km, "options": options[:3]}
