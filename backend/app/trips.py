"""Carburantes, recarga, ruta y planificador: cruzan precios, cargadores, posicion, pistas, meteo y afluencia."""
import asyncio
from collections import defaultdict
from datetime import date, timedelta

from .analytics import (WEATHER_FIELDS, _crowds, _latest_status, _weather, conditions, freshness, is_demo, last_data,
                        pick, public_resort, today)
from . import traffic
from .resorts import CITIES
from .route import along, choose_stop
from .routing import road_route
from .scoring import HOLIDAYS, days_between, expected_crowd, mean, plan_score

ANDORRA = {False: "No hay precios de Andorra: solo salen gasolineras españolas, antes de la frontera.",
           True: "No hay puntos de recarga de Andorra: solo salen los españoles, antes de la frontera."}
# Zona del mapa: el Pirineo de Aragon y Catalunya.
MOUNTAINS = (41.95, -1.1, 42.95, 2.6)
CHARGER_FIELDS = ("name", "operator", "town", "address", "max_kw", "points", "connectors", "hours")


def _source(fuel: str) -> str:
    """De que fuente salen las paradas: gasolineras o puntos de recarga."""
    return "recarga" if fuel == "electric" else "carburantes"


def _notes(resort: dict, fuel: str) -> list[str]:
    return [ANDORRA[fuel == "electric"]] if resort["region"] == "andorra" else []


async def _stations(db, box, fuel: str) -> tuple[list[dict], dict | None]:
    """Gasolineras con precio del ultimo dia, o cargadores si `fuel` es electric, en un recuadro (lat, lon, lat, lon)."""
    a, b, c, d = box
    ring = [[b, a], [d, a], [d, c], [b, c], [b, a]]
    inside = {"location": {"$geoWithin": {"$geometry": {"type": "Polygon", "coordinates": [ring]}}}}
    if fuel == "electric":
        latest = await db.charging_points.find_one(sort=[("updated_at", -1)])
        return [{"id": p["site_id"], **pick(p, *CHARGER_FIELDS),
                 "lat": p["location"]["coordinates"][1], "lon": p["location"]["coordinates"][0]}
                async for p in db.charging_points.find(inside)], latest
    latest = await db.fuel_prices.find_one(sort=[("date", -1)])
    if not latest:
        return [], None
    query = {"date": latest["date"], fuel: {"$ne": None}, **inside}
    return [{"id": s["station_id"], "brand": s["brand"], "town": s["town"], "price": s[fuel],
             "lat": s["location"]["coordinates"][1], "lon": s["location"]["coordinates"][0]}
            async for s in db.fuel_prices.find(query)], latest


async def _on_route(db, route: dict, fuel: str) -> tuple[list[dict], dict | None]:
    lats, lons = [p[0] for p in route["points"]], [p[1] for p in route["points"]]
    box = (min(lats) - 0.2, min(lons) - 0.25, max(lats) + 0.2, max(lons) + 0.25)
    stations, latest = await _stations(db, box, fuel)
    return along(route, stations), latest


async def mountain_stations(db, fuel: str, limit: int) -> dict:
    stations, latest = await _stations(db, MOUNTAINS, fuel)
    return {"fuel": fuel, "total": len(stations), "items": sorted(stations, key=lambda s: s["price"])[:limit],
            "sources": [freshness("carburantes", latest)], "demo": is_demo(latest)}


async def mountain_chargers(db, min_kw: int, limit: int) -> dict:
    found, latest = await _stations(db, MOUNTAINS, "electric")
    found = [c for c in found if (c["max_kw"] or 0) >= min_kw]
    return {"min_kw": min_kw, "total": len(found), "items": sorted(found, key=lambda c: -(c["max_kw"] or 0))[:limit],
            "sources": [freshness("recarga", latest)], "demo": False}


async def fuel_on_the_way(db, resort: dict, origin: str, fuel: str) -> dict:
    """Gasolineras (con su precio de 30 dias) o cargadores entre una ciudad y una estacion."""
    name, lat, lon = CITIES[origin]
    route = await road_route((lat, lon), tuple(resort["access"]))
    stations, latest = await _on_route(db, route, fuel)
    stop = choose_stop(stations, fuel)
    prices = [s["price"] for s in stations if "price" in s]
    history = []
    if prices:
        start = date.fromisoformat(latest["date"]) - timedelta(days=29)
        cursor = await db.fuel_prices.aggregate([
            {"$match": {"station_id": {"$in": [s["id"] for s in stations]}, "date": {"$gte": start.isoformat()},
                        fuel: {"$ne": None}}},
            {"$group": {"_id": "$date", "avg": {"$avg": f"${fuel}"}, "min": {"$min": f"${fuel}"}}},
            {"$sort": {"_id": 1}},
        ])
        history = [{"date": r["_id"], "avg": round(r["avg"], 3), "min": round(r["min"], 3)} async for r in cursor]
    return {
        "resort": public_resort(resort), "origin": {"id": origin, "name": name, "lat": lat, "lon": lon},
        "route": route, "fuel": fuel, "price_date": latest["date"] if prices else None,
        "avg_price": round(sum(prices) / len(prices), 3) if prices else None,
        "cheapest": min(stations, key=lambda s: s["price"])["id"] if prices else None,
        "recommended": stop["options"][0]["id"] if stop["options"] else None,
        "stations": stations, "history": history,
        "missing": [] if stations else [_source(fuel)], "notes": _notes(resort, fuel),
        "sources": [freshness(_source(fuel), latest)], "demo": is_demo(latest),
    }


async def plan_route(db, resort: dict, origin: dict, fuel: str) -> dict:
    """Ruta en coche, avisos de trafico por el camino, donde repostar o cargar y como esta la estacion al llegar."""
    route = await road_route((origin["lat"], origin["lon"]), tuple(resort["access"]))
    stations, latest = await _on_route(db, route, fuel)
    arrival = (await conditions(db, [resort]))[0]
    return {
        "origin": origin, "resort": public_resort(resort), "route": route, "fuel": fuel,
        "traffic": await traffic.on_route(db, route),
        "stop": choose_stop(stations, fuel), "arrival": arrival,
        # Todas las del camino, por km: el mapa las enseña y la parada elegida es una de ellas.
        "stations": stations,
        "missing": [] if stations else [_source(fuel)], "notes": _notes(resort, fuel),
        "sources": [freshness(_source(fuel), latest), *arrival["sources"]],
        "demo": is_demo(latest) or arrival["demo"],
    }


def _free_day(day: date) -> bool:
    return day.weekday() >= 5 or day in HOLIDAYS


async def plan(db, origin: str, start: date, end: date, priority: str) -> dict:
    """El mejor dia de cada estacion, ordenadas segun lo que mas importe."""
    resorts = await db.resorts.find().sort("lon", 1).to_list()
    ids, now = [r["_id"] for r in resorts], today()
    weather = await _weather(db, ids, start - timedelta(days=1), end)
    status = await _latest_status(db, ids)
    levels = defaultdict(list)  # gente habitual en laborable y en festivo, en los ultimos 30 dias
    for (rid, text), c in (await _crowds(db, ids, now - timedelta(days=30), now)).items():
        levels[rid, _free_day(date.fromisoformat(text))].append(c["level"])
    _, lat, lon = CITIES[origin]
    routes = await asyncio.gather(*(road_route((lat, lon), tuple(r["access"])) for r in resorts))
    kms = [r["km"] for r in routes]

    items, excluded = [], []
    for resort, route in zip(resorts, routes):
        rid, s = resort["_id"], status.get(resort["_id"]) or {}
        base = {"resort": public_resort(resort), "trip": pick(route, "km", "minutes", "estimated")}
        if status and not s.get("is_open"):  # no se recomienda una estacion que podria estar cerrada
            excluded.append({**base, "reason": "Está cerrada" if s.get("is_open") is False
                             else "No informa de si está abierta"})
            continue
        near = (max(kms) - route["km"]) / (max(kms) - min(kms)) if max(kms) > min(kms) else None
        days = []
        for day in days_between(start, end):
            w = weather.get((rid, day.isoformat()))
            if not w:
                continue
            prev = weather.get((rid, (day - timedelta(days=1)).isoformat())) or {}
            snow = [w.get("snowfall_cm"), prev.get("snowfall_cm")]
            fresh = None if None in snow else round(sum(snow), 1)
            calendar = expected_crowd(day)
            usual = mean(levels[rid, _free_day(day)])
            crowd = 3 if calendar == "high" else usual or {"low": 1, "medium": 2}[calendar]
            result = plan_score(priority, w.get("snow_depth_cm"), fresh, s.get("slopes_open_pct"),
                                w.get("wind_max_kmh"), crowd, near)
            days.append({"date": day, "crowd_level": crowd, "fresh_48h_cm": fresh,
                         "weather": pick(w, *WEATHER_FIELDS), **result})
        if not days:
            excluded.append({**base, "reason": "No hay previsión para esos días"})
            continue
        items.append({**base, "slopes_open_pct": s.get("slopes_open_pct"),
                      **max(days, key=lambda d: d["score"])})
    items.sort(key=lambda i: -i["score"])
    return {"origin": {"id": origin, "name": CITIES[origin][0]}, "from": start, "to": end, "priority": priority,
            "open_known": bool(status), "items": items, "excluded": excluded,
            "sources": await last_data(db, "pistas", "meteo", "afluencia"),
            "demo": is_demo(*weather.values(), *status.values())}
