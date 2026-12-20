"""Formulas puras, sin base de datos. Son las que hay que saber explicar."""
from datetime import date, timedelta
from math import asin, cos, radians, sin, sqrt

# Festivos de ambito nacional en Espana, temporada 2026-27.
HOLIDAYS = {date(2026, 12, 8), date(2026, 12, 25), date(2027, 1, 1), date(2027, 1, 6), date(2027, 3, 26)}
# Semanas de mucha gente: Navidad y Semana Santa.
PEAK_WEEKS = [(date(2026, 12, 24), date(2027, 1, 6)), (date(2027, 3, 20), date(2027, 3, 29))]


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def traffic_light(status: dict | None, weather: dict | None) -> dict:
    """Semaforo de una estacion. Gana siempre la peor condicion.

    Rojo: cerrada, menos del 20 % de pistas o viento de 80 km/h o mas.
    Amarillo: menos del 50 % de pistas, menos de 40 cm de nieve o viento de 50 km/h o mas.
    Verde: el resto. Gris: no se sabe si esta abierta.
    """
    is_open = status.get("is_open") if status else None
    if is_open is None:
        return {"color": "unknown", "reasons": ["La estación no ha informado de si está abierta"]}
    if not is_open:
        return {"color": "red", "reasons": ["Cerrada"]}

    red, yellow = [], []
    if (pct := status.get("slopes_open_pct")) is not None:
        text = f"{pct:.0f} % de las pistas abiertas"
        if pct < 20:
            red.append(text)
        elif pct < 50:
            yellow.append(text)
    if weather:
        if (wind := weather.get("wind_max_kmh")) is not None:
            text = f"Viento de hasta {wind:.0f} km/h"
            if wind >= 80:
                red.append(text)
            elif wind >= 50:
                yellow.append(text)
        if (depth := weather.get("snow_depth_cm")) is not None and depth < 40:
            yellow.append(f"Solo {depth:.0f} cm de nieve" if depth else "Sin nieve a media altura")
    if red:
        return {"color": "red", "reasons": red + yellow}
    if yellow:
        return {"color": "yellow", "reasons": yellow}
    return {"color": "green", "reasons": ["Buena parte abierta, con nieve y poco viento"]}


def expected_crowd(day: date) -> str:
    """Gente prevista segun el calendario: no existe prevision de afluencia."""
    if day in HOLIDAYS or any(a <= day <= b for a, b in PEAK_WEEKS):
        return "high"
    return "medium" if day.weekday() >= 5 else "low"


def day_score(depth_cm, fresh_48h_cm, wind_kmh, crowd: str) -> dict:
    """Nota de 0 a 100 de un dia.

    Espesor (35 puntos, maximo con 100 cm) + nieve nueva en 48 h (30, maximo con 30 cm)
    + poco viento (20: todos hasta 20 km/h, ninguno a partir de 80) + poca gente (15).
    Si falta un dato, se reparte la nota entre los que si hay.
    """
    parts = {
        "snow_depth": (35, None if depth_cm is None else _clamp(depth_cm / 100)),
        "fresh_snow": (30, None if fresh_48h_cm is None else _clamp(fresh_48h_cm / 30)),
        "wind": (20, None if wind_kmh is None else 1 - _clamp((wind_kmh - 20) / 60)),
        "crowd": (15, {"low": 1.0, "medium": 0.4, "high": 0.0}[crowd]),
    }
    known = {k: (w, v) for k, (w, v) in parts.items() if v is not None}
    missing = [k for k in parts if k not in known]
    if set(known) == {"crowd"}:  # solo con el calendario no se puede puntuar un dia
        return {"score": None, "points": {}, "missing": missing}
    weight = sum(w for w, _ in known.values())
    total = sum(w * v for w, v in known.values())
    return {"score": round(100 * total / weight), "points": {k: round(w * v, 1) for k, (w, v) in known.items()},
            "missing": missing}


# Cuanto pesa cada cosa en el planificador, segun lo que mas le importe a la persona.
PLAN_WEIGHTS = {
    "balanced": {"snow": 45, "wind": 15, "crowd": 15, "price": 25},
    "snow": {"snow": 65, "wind": 15, "crowd": 10, "price": 10},
    "calm": {"snow": 30, "wind": 10, "crowd": 50, "price": 10},
    "price": {"snow": 30, "wind": 10, "crowd": 10, "price": 50},
}


def plan_score(priority: str, depth_cm, fresh_48h_cm, slopes_pct, wind_kmh, crowd_level: float, cheap) -> dict:
    """Nota de 0 a 100 de ir a una estacion un dia concreto.

    Nieve = espesor (40 %) + pistas abiertas hoy (35 %) + nieve nueva (25 %). `cheap` va de
    0 (el viaje mas caro de todos) a 1 (el mas barato). Lo que falta no cuenta, ni a favor
    ni en contra, y sale en `missing`.
    """
    snow = [(w, v) for w, v in ((40, None if depth_cm is None else _clamp(depth_cm / 100)),
                                (35, None if slopes_pct is None else _clamp(slopes_pct / 100)),
                                (25, None if fresh_48h_cm is None else _clamp(fresh_48h_cm / 30))) if v is not None]
    values = {
        "snow": sum(w * v for w, v in snow) / sum(w for w, _ in snow) if snow else None,
        "wind": None if wind_kmh is None else 1 - _clamp((wind_kmh - 20) / 60),
        "crowd": _clamp((3 - crowd_level) / 2),
        "price": cheap,
    }
    weights = PLAN_WEIGHTS[priority]
    known = {k: v for k, v in values.items() if v is not None}
    total = sum(weights[k] * v for k, v in known.items()) / sum(weights[k] for k in known)
    return {"score": round(100 * total), "parts": {k: round(100 * v) for k, v in known.items()},
            "missing": [k for k in values if k not in known]}


def pearson(xs: list[float], ys: list[float]) -> float | None:
    """Correlacion de -1 a 1. None con menos de 5 pares o si una serie no varia."""
    n = len(xs)
    if n < 5:
        return None
    mx, my = sum(xs) / n, sum(ys) / n
    sx = sqrt(sum((x - mx) ** 2 for x in xs))
    sy = sqrt(sum((y - my) ** 2 for y in ys))
    if sx == 0 or sy == 0:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 2)


def mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return round(sum(values) / len(values), 1) if values else None


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    a = (sin(radians(lat2 - lat1) / 2) ** 2
         + cos(radians(lat1)) * cos(radians(lat2)) * sin(radians(lon2 - lon1) / 2) ** 2)
    return 2 * 6371 * asin(sqrt(a))


def days_between(start: date, end: date) -> list[date]:
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]
