"""Trafico: lee las incidencias que guardan los ETL de la DGT y del SCT (ver etl/trafico.py).

La API nunca llama a la DGT ni al SCT: lee de MongoDB y dice de cuando son los datos.
"""
from datetime import UTC, date, datetime

from .analytics import MADRID, _weather, public_resort
from .etl.trafico import TYPES
from .route import project
from .scoring import days_between, haversine_km, mean, pearson

IMPORTANT = ("corte", "nieve")  # las que pueden impedir llegar: salen destacadas
SOURCES = ("dgt", "sct")
ROUTE_KM = 1  # a cuanto de la ruta tiene que estar una incidencia para avisar
STALE_HOURS = 1  # se actualizan cada 15 minutos: con una hora sin datos, algo falla
COVERAGE = "Solo hay avisos de tráfico de Aragón y Cataluña."
ANDORRA = "No hay datos de tráfico dentro de Andorra: solo de los accesos desde Cataluña."
NO_LINE = "Sin la ruta por carretera no se pueden buscar avisos por el camino: solo salen los del acceso a la estación."


async def freshness(db) -> list[dict]:
    """De cuando es la ultima carga buena de cada fuente de trafico."""
    out = []
    for name in SOURCES:
        good = await db.etl_runs.find_one({"source": name, "status": "ok"}, sort=[("started_at", -1)])
        when = good and good["started_at"]
        age = (datetime.now(UTC) - when).total_seconds() / 3600 if when else None
        out.append({"source": name, "updated_at": when, "age_hours": None if age is None else round(max(age, 0), 1),
                    "stale": age is None or age > STALE_HOURS})
    return out


def public(doc: dict, **extra) -> dict:
    lon, lat = doc["location"]["coordinates"]
    return {"id": f"{doc['source']}-{doc['incident_id']}", "sources": [doc["source"]], "road": doc["road"],
            "km": doc["km"], "place": doc["place"], "type": doc["type"], "important": doc["type"] in IMPORTANT,
            "description": doc["description"], "severity": doc["severity"], "lat": lat, "lon": lon,
            "started_at": doc["started_at"], "resorts": [r["id"] for r in doc["resorts"]], **extra}


def _road(name: str | None) -> str | None:
    """N-330a y N-330b son los dos sentidos de la N-330: para comparar, la misma carretera."""
    return name.rstrip("abcd") if name else None


def merge(items: list[dict]) -> list[dict]:
    """La misma incidencia contada dos veces sale una vez.

    Pasa en la frontera (la DGT y el SCT dan la misma) y en carreteras con dos sentidos (N-330a y N-330b):
    misma carretera y tipo, a menos de 1 km.
    """
    kept: list[dict] = []
    for item in items:
        twin = next((k for k in kept if k["road"] and _road(k["road"]) == _road(item["road"]) and k["type"] == item["type"]
                     and haversine_km(k["lat"], k["lon"], item["lat"], item["lon"]) <= 1), None)
        if twin:
            twin["sources"] = sorted(set(twin["sources"]) | set(item["sources"]))
            twin["severity"] = max(twin["severity"], item["severity"])
            twin["resorts"] = list(dict.fromkeys(twin["resorts"] + item["resorts"]))
        else:
            kept.append(dict(item))
    return kept


def _rank(item: dict) -> tuple:
    return (not item["important"], TYPES.index(item["type"]), -item["severity"])


async def resort_access(db, resort: dict) -> dict:
    """Incidencias activas a menos de 40 km del acceso: primero cortes y nieve, luego las mas cercanas."""
    rid = resort["_id"]
    items = [public(d, distance_km=next(r["km"] for r in d["resorts"] if r["id"] == rid))
             async for d in db.traffic_incidents.find({"resorts.id": rid, "active": True})]
    items = sorted(merge(sorted(items, key=lambda i: i["distance_km"])),
                   key=lambda i: (not i["important"], TYPES.index(i["type"]), i["distance_km"]))
    return {"resort": public_resort(resort),
            "important": [i for i in items if i["important"]], "others": [i for i in items if not i["important"]],
            "notes": [ANDORRA] if resort["region"] == "andorra" else [], "sources": await freshness(db)}


async def active(db, important_only: bool) -> dict:
    """Todas las incidencias activas, para el mapa."""
    query: dict = {"active": True}
    if important_only:
        query["type"] = {"$in": list(IMPORTANT)}
    items = merge([public(d) async for d in db.traffic_incidents.find(query)])
    return {"total": len(items), "items": sorted(items, key=_rank), "notes": [COVERAGE], "sources": await freshness(db)}


async def on_route(db, route: dict) -> dict:
    """Las incidencias activas a menos de 1 km de la ruta, en el orden en que te las encuentras."""
    if route["estimated"]:
        return {"checked": False, "items": [], "notes": [NO_LINE], "sources": await freshness(db)}
    points = route["points"]
    lats, lons = [p[0] for p in points], [p[1] for p in points]
    a, b, c, d = min(lats) - 0.02, min(lons) - 0.03, max(lats) + 0.02, max(lons) + 0.03
    box = {"type": "Polygon", "coordinates": [[[b, a], [d, a], [d, c], [b, c], [b, a]]]}
    found = []
    async for doc in db.traffic_incidents.find({"active": True, "location": {"$geoWithin": {"$geometry": box}}}):
        lon, lat = doc["location"]["coordinates"]
        offset, at = project(points, lat, lon)
        if offset <= ROUTE_KM:
            found.append(public(doc, route_km=round(at * route["km"])))
    items = merge(sorted(found, key=lambda i: i["route_km"]))
    return {"checked": True, "items": sorted(items, key=lambda i: (not i["important"], i["route_km"])),
            "notes": [COVERAGE], "sources": await freshness(db)}


def _local_day(moment: datetime) -> date:
    return moment.astimezone(MADRID).date()


async def snow_vs_traffic(db, resort: dict, start: date, end: date) -> dict:
    """Por dia: la nieve que cae en la estacion y cuantas incidencias de nieve o corte habia en sus accesos.

    Solo cuenta desde que hay historico de trafico (la primera carga buena del ETL).
    """
    rid = resort["_id"]
    weather = await _weather(db, [rid], start, end)
    first = await db.etl_runs.find_one({"source": {"$in": list(SOURCES)}, "status": "ok"}, sort=[("started_at", 1)])
    since = _local_day(first["started_at"]) if first else None
    spans = [(_local_day(d["started_at"]), d["ended_at"] and _local_day(d["ended_at"]))
             async for d in db.traffic_incidents.find({"resorts.id": rid, "type": {"$in": list(IMPORTANT)}})]
    series = []
    for day in days_between(start, end):
        snow = (weather.get((rid, day.isoformat())) or {}).get("snowfall_cm")
        known = since is not None and day >= since
        count = sum(1 for s, e in spans if s <= day and (e is None or e >= day)) if known else None
        series.append({"date": day, "snowfall_cm": snow, "incidents": count})
    pairs = [(p["snowfall_cm"], p["incidents"]) for p in series if p["snowfall_cm"] is not None and p["incidents"] is not None]
    return {
        "resort": public_resort(resort), "from": start, "to": end, "series": series,
        "correlation": pearson([a for a, _ in pairs], [b for _, b in pairs]), "paired_days": len(pairs),
        "avg_incidents": {"snow_days": mean(b for a, b in pairs if a >= 1), "dry_days": mean(b for a, b in pairs if a < 1)},
        "traffic_since": since,
        "missing": {"meteo": [p["date"] for p in series if p["snowfall_cm"] is None],
                    "trafico": [p["date"] for p in series if p["incidents"] is None]},
        "sources": await freshness(db),
    }
