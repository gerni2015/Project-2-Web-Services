"""Consultas que cruzan las colecciones. Solo leen de MongoDB."""
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from .resorts import CITIES, REGIONS
from .routing import road_route
from .scoring import (HOLIDAYS, day_score, days_between, expected_crowd, mean, pearson,
                      traffic_light)

MADRID = ZoneInfo("Europe/Madrid")
# Horas a partir de las que un dato se considera viejo.
STALE_HOURS = {"pistas": 24, "meteo": 24, "afluencia": 36, "carburantes": 48}
WEATHER_FIELDS = ("snow_depth_cm", "snowfall_cm", "temp_min_c", "temp_max_c", "wind_max_kmh")


def today() -> date:
    return datetime.now(MADRID).date()


def freshness(source: str, doc: dict | None) -> dict:
    """De cuando es el dato de una fuente, para no hacer pasar por nuevo uno viejo."""
    when = doc and (doc.get("measured_at") or doc.get("updated_at"))
    if not when:
        return {"source": source, "updated_at": None, "age_hours": None, "stale": True}
    age = (datetime.now(UTC) - when).total_seconds() / 3600
    return {"source": source, "updated_at": when, "age_hours": round(max(age, 0), 1), "stale": age > STALE_HOURS[source]}


def public_resort(r: dict) -> dict:
    return {"id": r["_id"], **{k: r[k] for k in ("name", "short", "region", "lat", "lon", "base_m", "top_m", "access")}}


def pick(doc: dict | None, *fields) -> dict | None:
    return {f: doc.get(f) for f in fields} if doc else None


def is_demo(*docs) -> bool:
    return any(d and d.get("demo") for d in docs)


DATA = {"pistas": "resort_status", "meteo": "weather_daily", "afluencia": "crowds", "carburantes": "fuel_prices",
        "trafico": "traffic_incidents"}


async def demo_sources(db) -> list[str]:
    """Que fuentes son todavia de ejemplo."""
    return [name for name, collection in DATA.items() if await db[collection].find_one({"demo": True}, {"_id": 1})]


async def available(db) -> list[str]:
    """Que fuentes tienen datos. La web solo ensena las partes que los tienen."""
    return [name for name, collection in DATA.items() if await db[collection].find_one({}, {"_id": 1})]


# --- Lectura -----------------------------------------------------------------

async def _latest_status(db, ids) -> dict[str, dict]:
    cursor = await db.resort_status.aggregate([
        {"$match": {"resort_id": {"$in": ids}}},
        {"$sort": {"resort_id": 1, "measured_at": -1}},
        {"$group": {"_id": "$resort_id", "doc": {"$first": "$$ROOT"}}},
    ])
    return {row["_id"]: row["doc"] async for row in cursor}


async def _daily_status(db, ids, start: date, end: date) -> dict[tuple[str, str], dict]:
    """La ultima lectura de cada dia, en hora de Madrid."""
    lo = datetime.combine(start, datetime.min.time(), MADRID)
    hi = datetime.combine(end + timedelta(days=1), datetime.min.time(), MADRID)
    out = {}
    cursor = db.resort_status.find({"resort_id": {"$in": ids}, "measured_at": {"$gte": lo, "$lt": hi}})
    async for doc in cursor.sort("measured_at", 1):
        out[(doc["resort_id"], doc["measured_at"].astimezone(MADRID).date().isoformat())] = doc
    return out


def _by_days(ids, start: date, end: date) -> dict:
    return {"resort_id": {"$in": ids}, "date": {"$gte": start.isoformat(), "$lte": end.isoformat()}}


async def _weather(db, ids, start: date, end: date) -> dict[tuple[str, str], dict]:
    """Un documento por estacion y dia. Si hay observado y previsto, gana el observado."""
    out = {}
    async for doc in db.weather_daily.find(_by_days(ids, start, end)):
        key = (doc["resort_id"], doc["date"])
        if key not in out or doc["kind"] == "observed":
            out[key] = doc
    return out


async def _crowds(db, ids, start: date, end: date) -> dict[tuple[str, str], dict]:
    return {(d["resort_id"], d["date"]): d async for d in db.crowds.find(_by_days(ids, start, end))}


# --- Analiticos --------------------------------------------------------------

async def conditions(db, resorts: list[dict]) -> list[dict]:
    """Pistas + meteo + afluencia de hoy, con semaforo."""
    ids, day = [r["_id"] for r in resorts], today()
    status = await _latest_status(db, ids)
    weather = await _weather(db, ids, day, day)
    crowds = await _crowds(db, ids, day, day)
    result = []
    for r in resorts:
        key = (r["_id"], day.isoformat())
        s, w, c = status.get(r["_id"]), weather.get(key), crowds.get(key)
        result.append({
            "resort": public_resort(r),
            "light": traffic_light(s, w),
            "slopes": pick(s, "is_open", "slopes_open", "slopes_total", "slopes_open_pct", "lifts_open", "lifts_total",
                           "slopes_open_km", "slopes_total_km", "avalanche_level", "credits"),
            "weather": pick(w, *WEATHER_FIELDS),
            "crowd_level": c["level"] if c else None,
            "missing": [n for n, d in (("pistas", s), ("meteo", w), ("afluencia", c)) if d is None],
            "sources": [freshness("pistas", s), freshness("meteo", w), freshness("afluencia", c)],
            "demo": is_demo(s, w, c),
        })
    return result


async def best_day(db, resort: dict, days: int) -> dict:
    rid, start = resort["_id"], today()
    end = start + timedelta(days=days - 1)
    weather = await _weather(db, [rid], start - timedelta(days=1), end)
    status = (await _latest_status(db, [rid])).get(rid)
    rows = []
    for day in days_between(start, end):
        w = weather.get((rid, day.isoformat())) or {}
        prev = weather.get((rid, (day - timedelta(days=1)).isoformat())) or {}
        snow = [w.get("snowfall_cm"), prev.get("snowfall_cm")]
        fresh = None if None in snow else round(sum(snow), 1)
        crowd = expected_crowd(day)
        rows.append({
            "date": day, "expected_crowd": crowd, "fresh_48h_cm": fresh, "weather": pick(w, *WEATHER_FIELDS),
            **day_score(w.get("snow_depth_cm"), fresh, w.get("wind_max_kmh"), crowd),
        })
    scored = [r for r in rows if r["score"] is not None]
    return {
        "resort": public_resort(resort),
        "best": max(scored, key=lambda r: r["score"])["date"] if scored else None,
        "open_now": status.get("is_open") if status else None,
        "days": rows,
        "missing_days": [r["date"] for r in rows if r["weather"] is None],
        "sources": [freshness("pistas", status), freshness("meteo", weather.get((rid, start.isoformat())))],
        "demo": is_demo(status, *weather.values()),
    }


async def snow_vs_slopes(db, resort: dict, start: date, end: date) -> dict:
    rid = resort["_id"]
    weather, status = await _weather(db, [rid], start, end), await _daily_status(db, [rid], start, end)
    series = []
    for day in days_between(start, end):
        w, s = weather.get((rid, day.isoformat())) or {}, status.get((rid, day.isoformat())) or {}
        series.append({"date": day, "snow_depth_cm": w.get("snow_depth_cm"), "snowfall_cm": w.get("snowfall_cm"),
                       "slopes_open_pct": s.get("slopes_open_pct")})
    pairs = [(p["snow_depth_cm"], p["slopes_open_pct"]) for p in series
             if p["snow_depth_cm"] is not None and p["slopes_open_pct"] is not None]
    return {
        "resort": public_resort(resort), "from": start, "to": end, "series": series,
        "correlation": pearson([a for a, _ in pairs], [b for _, b in pairs]), "paired_days": len(pairs),
        "missing": {"meteo": [p["date"] for p in series if p["snow_depth_cm"] is None],
                    "pistas": [p["date"] for p in series if p["slopes_open_pct"] is None]},
        "demo": is_demo(*weather.values(), *status.values()),
    }


SNOW_BUCKETS = [("Sin nieve nueva", 0, 0.5), ("Hasta 10 cm", 0.5, 10), ("Más de 10 cm", 10, float("inf"))]


async def crowds_vs_snow(db, resorts: list[dict], start: date, end: date) -> dict:
    """Afluencia media segun la nieve caida la vispera, separando festivo y laborable."""
    ids = [r["_id"] for r in resorts]
    weather = await _weather(db, ids, start - timedelta(days=1), end)
    crowds = await _crowds(db, ids, start, end)
    groups, snows, levels, unpaired = defaultdict(list), [], [], 0
    for (rid, text), c in crowds.items():
        day = date.fromisoformat(text)
        snow = (weather.get((rid, (day - timedelta(days=1)).isoformat())) or {}).get("snowfall_cm")
        if snow is None:
            unpaired += 1
            continue
        bucket = next(name for name, lo, hi in SNOW_BUCKETS if lo <= snow < hi)
        groups[bucket, day.weekday() >= 5 or day in HOLIDAYS].append(c["level"])
        snows.append(snow)
        levels.append(c["level"])

    def summary(name, weekend):
        return {"crowd_level": mean(groups[name, weekend]), "days": len(groups[name, weekend])}

    return {
        "from": start, "to": end, "resorts": ids,
        "groups": [{"snowfall": name, "weekday": summary(name, False), "weekend": summary(name, True)}
                   for name, _, _ in SNOW_BUCKETS],
        "correlation": pearson(snows, levels), "paired_days": len(snows),
        "missing": {"afluencia_days": len(ids) * ((end - start).days + 1) - len(crowds), "meteo_days": unpaired},
        "demo": is_demo(*weather.values(), *crowds.values()),
    }


async def compare_regions(db, start: date, end: date) -> dict:
    resorts = [r async for r in db.resorts.find()]
    ids = [r["_id"] for r in resorts]
    weather = await _weather(db, ids, start, end)
    status = await _daily_status(db, ids, start, end)
    crowds = await _crowds(db, ids, start, end)
    latest = await db.fuel_prices.find_one(sort=[("date", -1)])
    diesel = {}
    if latest:
        cursor = await db.fuel_prices.aggregate([{"$match": {"date": latest["date"], "diesel": {"$ne": None}}},
                                                 {"$group": {"_id": "$region", "avg": {"$avg": "$diesel"}}}])
        diesel = {r["_id"]: round(r["avg"], 3) async for r in cursor}
    rows = []
    for region, name in REGIONS.items():
        mine = {r["_id"] for r in resorts if r["region"] == region}

        def values(docs, field):
            return [d[field] for (rid, _), d in docs.items() if rid in mine and d.get(field) is not None]

        found = {"pistas": values(status, "slopes_open_pct"), "meteo": values(weather, "snow_depth_cm"),
                 "afluencia": values(crowds, "level")}
        snowfall, expected = values(weather, "snowfall_cm"), len(mine) * ((end - start).days + 1)
        rows.append({
            "region": region, "name": name, "resorts": len(mine),
            "avg_slopes_open_pct": mean(found["pistas"]), "avg_snow_depth_cm": mean(found["meteo"]),
            # Nieve total caida, de media, en cada estacion.
            "snowfall_per_resort_cm": round(sum(snowfall) / len(mine), 1) if snowfall else None,
            "avg_crowd_level": mean(found["afluencia"]),
            "avg_diesel": diesel.get(region),  # ultimo dia; Andorra no tiene
            "coverage_pct": {k: round(100 * len(v) / expected) if expected else 0 for k, v in found.items()},
        })
    return {"from": start, "to": end, "regions": rows,
            "demo": is_demo(latest, *weather.values(), *status.values(), *crowds.values())}


async def trip_cost(db, resort: dict, origin: str, fuel: str, consumption: float, people: int,
                    km: float | None) -> dict:
    city, lat, lon = CITIES[origin]
    route = None if km else await road_route((lat, lon), tuple(resort["access"]))
    one_way = km or route["km"]
    latest = await db.fuel_prices.find_one(sort=[("date", -1)])
    stations = []
    if latest:
        cursor = await db.fuel_prices.aggregate([
            {"$geoNear": {"near": {"type": "Point", "coordinates": [resort["lon"], resort["lat"]]},
                          "distanceField": "distance_m", "maxDistance": 50_000, "key": "location",
                          "query": {"date": latest["date"], fuel: {"$ne": None}}}},
            {"$sort": {fuel: 1}},
        ])
        stations = await cursor.to_list()
    status = (await _latest_status(db, [resort["_id"]])).get(resort["_id"])
    litres = round(one_way * 2 * consumption / 100, 1)
    price = round(sum(s[fuel] for s in stations) / len(stations), 3) if stations else None
    total = round(litres * price, 2) if price else None
    notes = []
    if resort["region"] == "andorra":
        notes.append("No hay precios de Andorra: se usan las gasolineras españolas más cercanas.")
    return {
        "resort": public_resort(resort), "origin": {"id": origin, "name": city},
        "distance": {"one_way_km": one_way, "round_trip_km": one_way * 2, "estimated": bool(route and route["estimated"])},
        "fuel": fuel, "litres": litres, "avg_price_per_litre": price,
        "total_eur": total, "per_person_eur": round(total / people, 2) if total else None,
        "cheapest": [{"brand": s["brand"], "town": s["town"], "price": s[fuel],
                      "distance_km": round(s["distance_m"] / 1000, 1)} for s in stations[:3]],
        "open_now": status.get("is_open") if status else None,
        "missing": [] if stations else ["carburantes"], "notes": notes,
        "sources": [freshness("carburantes", latest), freshness("pistas", status)],
        "demo": is_demo(latest, status),
    }
