"""Datos de ejemplo, inventados y marcados con `demo: true`.

Sirven para ver la web mientras no hay datos reales. Se regeneran al arrancar; si
una coleccion ya tiene datos reales, los de ejemplo se borran y no vuelven.
A mano:  docker compose exec api python -m app.demo --clear
"""
import asyncio
import random
import sys
from datetime import UTC, date, datetime, time, timedelta
from math import sin

from .analytics import MADRID, today
from .config import get_settings
from .db import create_client
from .resorts import RESORTS

COLLECTIONS = ("resort_status", "weather_daily", "crowds", "fuel_prices")
PAST_DAYS, FUTURE_DAYS = 45, 10
NO_REPORT, CLOSED = "boi-taull", "port-aine"  # para ver como quedan estos casos
SLOPES = {"astun-candanchu": 116, "formigal-panticosa": 147, "cerler": 81, "boi-taull": 43, "baqueira-beret": 131,
          "espot": 25, "port-aine": 25, "pal-arinsal": 50, "ordino-arcalis": 29, "grandvalira": 138,
          "masella": 74, "la-molina": 68}
TOWNS = {
    "aragon": [("Zaragoza", 41.65, -0.89), ("Zuera", 41.87, -0.79), ("Almudévar", 42.04, -0.58), ("Huesca", 42.14, -0.41),
               ("Nueno", 42.26, -0.44), ("Sabiñánigo", 42.52, -0.36), ("Biescas", 42.63, -0.32), ("Jaca", 42.57, -0.55),
               ("Sariñena", 41.79, -0.16), ("Barbastro", 42.04, 0.13), ("Monzón", 41.91, 0.19), ("Binéfar", 41.85, 0.29),
               ("Graus", 42.19, 0.34), ("Campo", 42.41, 0.40), ("Benasque", 42.60, 0.52), ("Fraga", 41.52, 0.35)],
    "catalunya": [("Lleida", 41.62, 0.62), ("Alfarràs", 41.83, 0.57), ("Balaguer", 41.79, 0.81), ("Tremp", 42.17, 0.89),
                  ("La Pobla de Segur", 42.25, 0.97), ("Sort", 42.41, 1.13), ("El Pont de Suert", 42.41, 0.74),
                  ("Vielha", 42.70, 0.79), ("Artesa de Segre", 41.90, 1.05), ("Ponts", 41.92, 1.19), ("Oliana", 42.07, 1.31),
                  ("La Seu d'Urgell", 42.36, 1.46), ("Tàrrega", 41.65, 1.14), ("Cervera", 41.67, 1.27), ("Solsona", 41.99, 1.52),
                  ("Igualada", 41.58, 1.62), ("Manresa", 41.73, 1.83), ("Berga", 42.10, 1.85), ("Bagà", 42.25, 1.86),
                  ("Puigcerdà", 42.43, 1.93), ("Vic", 41.93, 2.25), ("Ripoll", 42.20, 2.19), ("Olot", 42.18, 2.49),
                  ("Girona", 41.98, 2.82), ("Barcelona", 41.39, 2.17), ("Granollers", 41.61, 2.29), ("Terrassa", 41.56, 2.01),
                  ("Tarragona", 41.12, 1.25), ("Valls", 41.29, 1.25), ("Montblanc", 41.38, 1.16)],
}


def generate(day0: date, now: datetime) -> dict[str, list[dict]]:
    rnd = random.Random(2026)  # siempre los mismos datos
    out = {name: [] for name in COLLECTIONS}
    days = [day0 + timedelta(days=i) for i in range(-PAST_DAYS, FUTURE_DAYS + 1)]
    storms = [rnd.random() < 0.28 for _ in days]  # la borrasca afecta a toda la cordillera

    for r in RESORTS:
        rid, depth, yesterday = r["_id"], rnd.uniform(5, 20), 0
        for day, storm in zip(days, storms):
            snow = round(rnd.uniform(3, 28), 1) if storm and rnd.random() < 0.85 else 0.0
            depth = max(0, depth * 0.985 + snow * 0.55 - rnd.uniform(0, 1.2))
            cold, wind = rnd.uniform(-11, -3), rnd.uniform(8, 38) + (rnd.uniform(10, 45) if storm else 0)
            out["weather_daily"].append({
                "resort_id": rid, "date": day.isoformat(), "kind": "forecast" if day >= day0 else "observed",
                "snowfall_cm": snow, "snow_depth_cm": round(depth), "temp_min_c": round(cold, 1),
                "temp_max_c": round(cold + rnd.uniform(4, 9), 1), "wind_max_kmh": round(wind),
                "updated_at": now, "demo": True})
            if day > day0:
                continue
            crowd = 1 + (day.weekday() >= 5) + (rnd.random() < (0.75 if yesterday > 8 else 0.25))
            yesterday = snow
            out["crowds"].append({
                "resort_id": rid, "date": day.isoformat(), "level": min(3, int(crowd)),
                "updated_at": min(now, datetime.combine(day, time(9), MADRID).astimezone(UTC)), "demo": True})
            pct = min(96, max(0, depth * 1.05 + rnd.uniform(-7, 7)))
            for hour in (time(8, 40), time(13, 40)):
                when = datetime.combine(day, hour, MADRID).astimezone(UTC)
                if when > now:
                    continue
                is_open = None if rid == NO_REPORT and day >= day0 - timedelta(days=1) else rid != CLOSED and pct > 12
                total, lifts = SLOPES[rid], max(4, SLOPES[rid] // 4)
                opened = None if is_open is None else round(total * pct / 100) if is_open else 0
                out["resort_status"].append({
                    "resort_id": rid, "measured_at": when, "is_open": is_open,
                    "slopes_open": opened, "slopes_total": total,
                    "slopes_open_pct": None if opened is None else round(100 * opened / total, 1),
                    "lifts_open": None if is_open is None else min(lifts, round(lifts * (pct + 12) / 100)) if is_open else 0,
                    "lifts_total": lifts, "demo": True})

    trend = {day: 0.05 * sin(i / 9) for i, day in enumerate(days)}  # sube y baja poco a poco
    places = [(region, *town) for region, towns in TOWNS.items() for town in towns]
    for i, (region, town, lat, lon) in enumerate(places):
        base = rnd.uniform(1.40, 1.62) + (0.06 if lat > 42.3 else 0)  # en la montana, algo mas cara
        for day in (d for d in days if day0 - timedelta(days=30) <= d <= day0):
            diesel = round(base + trend[day] + rnd.uniform(-0.008, 0.008), 3)
            out["fuel_prices"].append({
                "station_id": f"demo-{i}", "date": day.isoformat(), "brand": f"Gasolinera de ejemplo {i + 1}",
                "town": town, "region": region, "location": {"type": "Point", "coordinates": [lon, lat]},
                "diesel": diesel, "gas95": round(diesel + 0.07, 3),
                "gas98": round(diesel + 0.21, 3) if i % 3 else None, "updated_at": now, "demo": True})
    return out


async def load(db) -> list[str]:
    """Pone al dia los datos de ejemplo en las colecciones que no tienen datos reales."""
    loaded = []
    for name, docs in generate(today(), datetime.now(UTC)).items():
        await db[name].delete_many({"demo": True})
        if await db[name].find_one() is None:
            await db[name].insert_many(docs)
            loaded.append(name)
    return loaded


async def clear(db) -> None:
    for name in COLLECTIONS:
        await db[name].delete_many({"demo": True})


async def main() -> None:
    async with create_client() as client:
        db = client[get_settings().mongo_db]
        if "--clear" in sys.argv:
            await clear(db)
            print("Datos de ejemplo borrados")
        else:
            print("Cargados:", ", ".join(await load(db)) or "nada (ya hay datos reales)")


if __name__ == "__main__":
    asyncio.run(main())
