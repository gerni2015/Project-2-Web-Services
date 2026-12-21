"""Carburantes, ruta y planificador: cruzan precios, posicion, pistas, meteo y afluencia."""
import asyncio
from collections import defaultdict
from datetime import date, timedelta

from .analytics import (WEATHER_FIELDS, _crowds, _latest_status, _weather, conditions, freshness, is_demo, pick,
                        public_resort, today, trip_cost)
from . import traffic
from .resorts import CITIES
from .route import along, choose_stop
from .routing import road_route
from .scoring import HOLIDAYS, days_between, expected_crowd, mean, plan_score

ANDORRA = "No hay precios de Andorra: solo salen gasolineras españolas, antes de la frontera."
# Zona del mapa: el Pirineo de Aragon y Catalunya.
MOUNTAINS = (41.95, -1.1, 42.95, 2.6)


async def _stations(db, box, fuel: str) -> tuple[list[dict], dict | None]:
    """Gasolineras con precio del ultimo dia dentro de un recuadro (lat, lon, lat, lon)."""
    latest = await db.fuel_prices.find_one(sort=[("date", -1)])
    if not latest:
        return [], None
    a, b, c, d = box
    ring = [[b, a], [d, a], [d, c], [b, c], [b, a]]
    query = {"date": latest["date"], fuel: {"$ne": None},
             "location": {"$geoWithin": {"$geometry": {"type": "Polygon", "coordinates": [ring]}}}}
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


async def fuel_on_the_way(db, resort: dict, origin: str, fuel: str) -> dict:
    name, lat, lon = CITIES[origin]
    route = await road_route((lat, lon), tuple(resort["access"]))
    stations, latest = await _on_route(db, route, fuel)
    prices = [s["price"] for s in stations]
    history = []
    if stations:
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
        "route": route, "fuel": fuel, "price_date": latest["date"] if latest else None,
        "avg_price": round(sum(prices) / len(prices), 3) if prices else None,
        "cheapest": min(stations, key=lambda s: s["price"])["id"] if stations else None,
        "stations": stations, "history": history,
        "missing": [] if stations else ["carburantes"],
        "notes": [ANDORRA] if resort["region"] == "andorra" else [],
        "sources": [freshness("carburantes", latest)], "demo": is_demo(latest),
    }


async def plan_route(db, resort: dict, origin: dict, car: dict) -> dict:
    """Ruta en coche, avisos de trafico por el camino, parada para repostar y como esta la estacion al llegar."""
    route = await road_route((origin["lat"], origin["lon"]), tuple(resort["access"]))
    stations, latest = await _on_route(db, route, car["fuel"])
    stop = choose_stop(route["km"], stations, car["consumption"], car["tank"], car["level_pct"] / 100)
    average = sum(s["price"] for s in stations) / len(stations) if stations else None

    def cost(price, extra_km=0):
        if price is None:
            return {"total_eur": None, "per_person_eur": None}
        total = (2 * route["km"] + extra_km) * car["consumption"] / 100 * price
        return {"total_eur": round(total, 2), "per_person_eur": round(total / car["people"], 2)}

    for o in stop["options"]:
        o["trip"] = cost(o["price"], o["detour_km"])
    arrival = (await conditions(db, [resort]))[0]
    return {
        "origin": origin, "resort": public_resort(resort), "route": route,
        "traffic": await traffic.on_route(db, route),
        "litres": round(2 * route["km"] * car["consumption"] / 100, 1),
        "trip": stop["options"][0]["trip"] if stop["options"] else cost(average),
        "stop": stop, "arrival": arrival,
        # Todas las gasolineras del camino, por km: el mapa las enseña y la parada elegida es una de ellas.
        "stations": stations,
        "missing": [] if stations else ["carburantes"],
        "notes": [ANDORRA] if resort["region"] == "andorra" else [],
        "sources": [freshness("carburantes", latest), *arrival["sources"]],
        "demo": is_demo(latest) or arrival["demo"],
    }


def _free_day(day: date) -> bool:
    return day.weekday() >= 5 or day in HOLIDAYS


async def plan(db, origin: str, start: date, end: date, priority: str, fuel: str, consumption: float,
               people: int) -> dict:
    """El mejor dia de cada estacion, ordenadas segun lo que mas importe."""
    resorts = await db.resorts.find().sort("lon", 1).to_list()
    ids, now = [r["_id"] for r in resorts], today()
    weather = await _weather(db, ids, start - timedelta(days=1), end)
    status = await _latest_status(db, ids)
    levels = defaultdict(list)  # gente habitual en laborable y en festivo, en los ultimos 30 dias
    for (rid, text), c in (await _crowds(db, ids, now - timedelta(days=30), now)).items():
        levels[rid, _free_day(date.fromisoformat(text))].append(c["level"])
    trips = await asyncio.gather(*(trip_cost(db, r, origin, fuel, consumption, people, None) for r in resorts))
    by_cost = any(t["per_person_eur"] is not None for t in trips)  # sin precios, gana la que esta mas cerca
    costs = [t["per_person_eur"] if by_cost else t["distance"]["one_way_km"] for t in trips]
    known = [c for c in costs if c is not None]

    items, excluded = [], []
    for resort, trip, cost in zip(resorts, trips, costs):
        rid, s = resort["_id"], status.get(resort["_id"]) or {}
        car = {"km": trip["distance"]["one_way_km"], "total_eur": trip["total_eur"],
               "per_person_eur": trip["per_person_eur"], "estimated": trip["distance"]["estimated"]}
        base = {"resort": public_resort(resort), "trip": car}
        if status and not s.get("is_open"):  # no se recomienda una estacion que podria estar cerrada
            excluded.append({**base, "reason": "Está cerrada" if s.get("is_open") is False
                             else "No informa de si está abierta"})
            continue
        cheap = None
        if cost is not None and max(known) > min(known):
            cheap = (max(known) - cost) / (max(known) - min(known))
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
                                w.get("wind_max_kmh"), crowd, cheap)
            days.append({"date": day, "crowd_level": crowd, "fresh_48h_cm": fresh,
                         "weather": pick(w, *WEATHER_FIELDS), **result})
        if not days:
            excluded.append({**base, "reason": "No hay previsión para esos días"})
            continue
        items.append({**base, "slopes_open_pct": s.get("slopes_open_pct"),
                      **max(days, key=lambda d: d["score"])})
    items.sort(key=lambda i: -i["score"])
    return {"origin": {"id": origin, "name": CITIES[origin][0]}, "from": start, "to": end, "priority": priority,
            "open_known": bool(status), "price_from": "cost" if by_cost else "distance",
            "items": items, "excluded": excluded,
            "demo": is_demo(*weather.values(), *status.values()) or any(t["demo"] for t in trips)}
