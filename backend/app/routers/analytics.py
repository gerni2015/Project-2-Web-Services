from datetime import date, timedelta
from enum import StrEnum
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from .. import analytics as a
from .. import traffic, trips
from ..cache import cached
from ..errors import ApiError, example
from ..resorts import CITIES, REGIONS
from ..routing import road_route
from ..schemas import City, Fuel, LineIn, Liquid, RouteIn
from ..scoring import haversine_km
from ..security import Db, visitor

public = APIRouter(tags=["resorts"])
router = APIRouter(prefix="/analytics", tags=["analytics"], dependencies=[Depends(visitor)])
Region = StrEnum("Region", {k: k for k in REGIONS})
MAX_ROUTE_KM = 900


async def find_resort(resort_id: str, db: Db) -> dict:
    if (resort := await db.resorts.find_one({"_id": resort_id})) is None:
        raise ApiError(404, "resort_not_found", "Esa estación no existe.")
    return resort


def date_range(
    start: Annotated[date | None, Query(alias="from", description="Primer día. Por defecto, 30 días antes del último.")] = None,
    end: Annotated[date | None, Query(alias="to", description="Último día. Por defecto, hoy.")] = None,
) -> tuple[date, date]:
    end = end or a.today()
    if not date(2000, 1, 1) <= end <= date(2100, 1, 1):
        raise ApiError(400, "invalid_range", "La fecha está fuera de lo posible.")
    start = start or end - timedelta(days=30)
    if start > end:
        raise ApiError(400, "invalid_range", "La fecha inicial es posterior a la final.")
    if (end - start).days > 366:
        raise ApiError(400, "invalid_range", "El periodo no puede pasar de un año.")
    return start, end


Resort = Annotated[dict, Depends(find_resort)]
Range = Annotated[tuple[date, date], Depends(date_range)]


@public.get("/resorts", responses=example({"items": [
    {"id": "cerler", "name": "Cerler", "short": "Cerler", "region": "aragon", "lat": 42.565, "lon": 0.55,
     "base_m": 1500, "top_m": 2630, "access": [42.588, 0.538]}]}))
async def list_resorts(db: Db):
    """Estaciones de oeste a este. No hace falta iniciar sesión."""
    return {"items": [a.public_resort(r) async for r in db.resorts.find().sort("lon", 1)]}


@public.get("/cities", responses=example({"items": [{"id": "lleida", "name": "Lleida", "lat": 41.62, "lon": 0.62}]}))
async def list_cities():
    """Ciudades de salida que admiten la ruta, el planificador y los carburantes."""
    return {"items": [{"id": k, "name": v[0], "lat": v[1], "lon": v[2]} for k, v in CITIES.items()]}


_CONDITIONS = {
    "resort": {"id": "cerler", "name": "Cerler", "region": "aragon"},
    "light": {"color": "yellow", "reasons": ["42 % de las pistas abiertas"]},
    "slopes": {"is_open": True, "slopes_open": 34, "slopes_total": 81, "slopes_open_pct": 42.0,
               "lifts_open": 10, "lifts_total": 20, "slopes_open_km": 35.6, "slopes_total_km": 81,
               "avalanche_level": 2, "credits": ["https://www.cerler.com/"]},
    "weather": {"snow_depth_cm": 55, "snowfall_cm": 4.0, "temp_min_c": -7.5, "temp_max_c": -1.0, "wind_max_kmh": 30},
    "crowd_level": 2, "missing": [],
    "sources": [{"source": "pistas", "updated_at": "2026-12-15T12:40:00Z", "age_hours": 1.2, "stale": False}],
    "demo": True,
}


@router.get("/overview", responses=example(
    {"items": [_CONDITIONS], "page": 1, "limit": 50, "total": 12, "demo": True,
     "demo_sources": ["pistas", "afluencia"], "available": ["pistas", "meteo", "afluencia"]}, 400, 429))
async def overview(
    request: Request, db: Db, region: Region | None = None,
    page: Annotated[int, Query(ge=1, le=1000)] = 1, limit: Annotated[int, Query(ge=1, le=100)] = 50,
):
    """Cómo están hoy todas las estaciones. **Cruza pistas, meteo y afluencia.**

    `light.color`: `green` buen día; `yellow` con pegas; `red` cerrada o mal día;
    `unknown` la estación no informa. `reasons` explica por qué.
    """
    async def compute():
        query = {"region": region.value} if region else {}
        rows = await db.resorts.find(query).sort("lon", 1).skip((page - 1) * limit).limit(limit).to_list()
        items = await a.conditions(db, rows)
        return {"items": items, "page": page, "limit": limit, "total": await db.resorts.count_documents(query),
                "demo": any(i["demo"] for i in items), "demo_sources": await a.demo_sources(db), "available": await a.available(db)}
    return await cached(request, compute)


@router.get("/resorts/{resort_id}/conditions", responses=example(_CONDITIONS, 404, 429))
async def resort_conditions(request: Request, db: Db, resort: Resort):
    """Cómo está hoy una estación. **Cruza pistas, meteo y afluencia.**

    `crowd_level`: 1 poca gente, 2 media, 3 mucha. `sources` dice de cuándo es cada
    dato; con `stale: true`, la fuente lleva demasiado sin actualizarse.
    """
    async def compute():
        return (await a.conditions(db, [resort]))[0]
    return await cached(request, compute)


@router.get("/resorts/{resort_id}/best-day", responses=example(
    {"best": "2026-12-17", "open_now": True, "missing_days": [], "days": [
        {"date": "2026-12-17", "score": 78, "expected_crowd": "low", "fresh_48h_cm": 18.0,
         "points": {"snow_depth": 24.5, "fresh_snow": 18.0, "wind": 20.0, "crowd": 15.0}, "missing": []}]},
    400, 404, 429))
async def resort_best_day(request: Request, db: Db, resort: Resort, days: Annotated[int, Query(ge=1, le=10)] = 7):
    """Qué día ir, con nota de 0 a 100. **Cruza meteo, pistas y calendario.**

    Nota = espesor (35) + nieve nueva en 48 h (30) + poco viento (20) + poca gente (15).
    La gente se estima con fines de semana y festivos: no hay previsión de afluencia.
    """
    return await cached(request, lambda: a.best_day(db, resort, days))


_INCIDENT = {"id": "sct-153440", "sources": ["sct"], "road": "C-28", "km": 23.5, "place": None, "type": "nieve",
             "important": True, "description": "Neu: Obligatori cadenes (Port de la bonaigua)", "severity": 3,
             "lat": 42.66, "lon": 0.99, "started_at": "2026-12-20T09:16:00Z"}
_SNOW_SOURCES = [{"source": "pistas", "updated_at": "2026-12-20T12:40:00Z", "age_hours": 6.1, "stale": False},
                 {"source": "meteo", "updated_at": "2026-12-20T18:06:00Z", "age_hours": 0.7, "stale": False}]
_TRAFFIC_SOURCES = [{"source": "dgt", "updated_at": "2026-12-20T18:45:00Z", "age_hours": 0.1, "stale": False},
                    {"source": "sct", "updated_at": "2026-12-20T18:45:00Z", "age_hours": 0.1, "stale": False}]


@router.get("/resorts/{resort_id}/access", responses=example(
    {"resort": {"id": "baqueira-beret", "name": "Baqueira Beret"}, "important": [{**_INCIDENT, "distance_km": 8.2}],
     "others": [], "notes": [], "sources": _TRAFFIC_SOURCES}, 404, 429))
async def resort_access(request: Request, db: Db, resort: Resort):
    """Avisos de tráfico a menos de 40 km del acceso de la estación. **Cruza tráfico (DGT + SCT) y estaciones.**

    `important`: carreteras cortadas y nieve (cadenas, hielo), que pueden impedir llegar. `others`: obras,
    retenciones y demás. Si la DGT y el SCT dan la misma incidencia, sale una vez con las dos en `sources`.
    """
    return await cached(request, lambda: traffic.resort_access(db, resort))


@router.get("/traffic", responses=example(
    {"total": 1, "items": [_INCIDENT], "notes": ["Solo hay avisos de tráfico de Aragón y Cataluña."],
     "sources": _TRAFFIC_SOURCES}, 429))
async def traffic_now(request: Request, db: Db,
                      important: Annotated[bool, Query(description="Solo cortes y nieve")] = False):
    """Todas las incidencias de tráfico activas en Aragón y Cataluña, para el mapa."""
    return await cached(request, lambda: traffic.active(db, important))


@router.get("/snow-vs-traffic", responses=example(
    {"resort": {"id": "baqueira-beret"}, "from": "2026-12-01", "to": "2026-12-20",
     "series": [{"date": "2026-12-20", "snowfall_cm": 12.4, "incidents": 3}], "correlation": 0.64, "paired_days": 14,
     "avg_incidents": {"snow_days": 2.5, "dry_days": 0.4}, "traffic_since": "2026-12-20",
     "missing": {"meteo": [], "trafico": ["2026-12-01"]}, "sources": _TRAFFIC_SOURCES}, 400, 404, 429))
async def snow_vs_traffic(request: Request, db: Db, resort: Resort, period: Range):
    """¿Cuando nieva hay más problemas para llegar? **Cruza meteo (Open-Meteo) y tráfico (DGT + SCT).**

    Por día: nieve caída en la estación e incidencias de nieve o corte que había en sus accesos.
    El tráfico solo se sabe desde que funciona su ETL (`traffic_since`): los días de antes van en `missing.trafico`.
    """
    return await cached(request, lambda: traffic.snow_vs_traffic(db, resort, *period))


@router.get("/snow-vs-open-slopes", responses=example(
    {"correlation": 0.86, "paired_days": 31, "missing": {"meteo": [], "pistas": []}, "series": [
        {"date": "2026-12-14", "snow_depth_cm": 62, "snowfall_cm": 0.0, "slopes_open_pct": 64.2}],
     "sources": _SNOW_SOURCES},
    400, 404, 429))
async def snow_vs_open_slopes(request: Request, db: Db, resort: Resort, period: Range):
    """¿Más nieve significa más pistas abiertas? **Cruza meteo y pistas**, día a día.

    `correlation` (Pearson) va de -1 a 1: cerca de 1, suben juntas; cerca de 0, no hay
    relación. Es `null` con menos de 5 días completos. No demuestra causa.
    """
    return await cached(request, lambda: a.snow_vs_slopes(db, resort, *period))


@router.get("/crowds-vs-snow", responses=example(
    {"correlation": 0.21, "paired_days": 360, "missing": {"afluencia_days": 12, "meteo_days": 0}, "groups": [
        {"snowfall": "Más de 10 cm", "weekday": {"crowd_level": 1.9, "days": 40},
         "weekend": {"crowd_level": 2.8, "days": 15}}]}, 400, 429))
async def crowds_vs_snow(request: Request, db: Db, period: Range, region: Region | None = None):
    """¿Hay más gente el día después de nevar? **Cruza afluencia y meteo.**

    Separa laborables de fines de semana y festivos, para no confundir el efecto de la
    nieve con el del calendario.
    """
    async def compute():
        rows = await db.resorts.find({"region": region.value} if region else {}).to_list()
        return await a.crowds_vs_snow(db, rows, *period)
    return await cached(request, compute)


@router.get("/regions/compare", responses=example(
    {"regions": [{"region": "aragon", "name": "Aragón", "resorts": 3, "avg_slopes_open_pct": 51.3,
                  "avg_snow_depth_cm": 58.0, "snowfall_per_resort_cm": 74.2, "avg_crowd_level": 1.8,
                  "coverage_pct": {"pistas": 100, "meteo": 100, "afluencia": 97}}],
     "sources": _SNOW_SOURCES}, 400, 429))
async def regions_compare(request: Request, db: Db, period: Range):
    """Aragón, Catalunya y Andorra en un periodo. **Cruza pistas, meteo y afluencia.**

    `coverage_pct` es el % de días con dato: con una cobertura baja, la media es poco fiable.
    """
    return await cached(request, lambda: a.compare_regions(db, *period))


@router.get("/fuel/stations", responses=example(
    {"fuel": "diesel", "total": 18, "items": [{"id": "demo-5", "brand": "Gasolinera de ejemplo 6", "town": "Sabiñánigo",
                                               "price": 1.489, "lat": 42.52, "lon": -0.36}]}, 400, 429))
async def fuel_stations(request: Request, db: Db, fuel: Liquid = "diesel",
                        limit: Annotated[int, Query(ge=1, le=500)] = 300):
    """Gasolineras del Pirineo de Aragón y Catalunya, de más barata a más cara. Para el mapa."""
    return await cached(request, lambda: trips.mountain_stations(db, fuel, limit))


@router.get("/chargers", responses=example(
    {"min_kw": 0, "total": 412, "items": [{"id": "2024000415", "name": "HU-Jaca-003", "operator": "Iberdrola Clientes S.A.U",
                                           "town": "Jaca", "max_kw": 150, "points": 4, "connectors": ["CCS", "CHAdeMO"],
                                           "hours": "24 h", "lat": 42.57, "lon": -0.55}]}, 400, 429))
async def chargers(request: Request, db: Db, min_kw: Annotated[int, Query(ge=0, le=400, description="Potencia mínima.")] = 0,
                   limit: Annotated[int, Query(ge=1, le=1000)] = 500):
    """Puntos de recarga eléctrica del Pirineo de Aragón y Catalunya, de más a menos potencia. Para el mapa.

    `max_kw` es la potencia del mejor conector; 50 kW o más es una carga rápida. No hay precios: la fuente no los da.
    """
    return await cached(request, lambda: trips.mountain_chargers(db, min_kw, limit))


@router.get("/fuel/on-the-way", responses=example(
    {"avg_price": 1.552, "cheapest": "demo-9", "recommended": "demo-9", "price_date": "2026-12-16", "stations": [
        {"id": "demo-9", "town": "Barbastro", "price": 1.452, "km": 70, "detour_km": 12}],
     "history": [{"date": "2026-12-16", "avg": 1.552, "min": 1.452}]}, 400, 404, 429))
async def fuel_on_the_way(request: Request, db: Db, resort: Resort, origin: City = City.lleida, fuel: Fuel = "diesel"):
    """Gasolineras entre una ciudad y una estación, y cómo ha ido el precio en 30 días; con `fuel=electric`,
    los puntos de recarga (sin precio ni historia). **Cruza carburantes o recarga con la posición de la estación.**

    `km` es a qué altura de la ruta está; `detour_km`, lo que obliga a desviarse entre ida y vuelta.
    `recommended` es donde conviene parar (ver `POST /analytics/route`).
    """
    return await cached(request, lambda: trips.fuel_on_the_way(db, resort, origin.value, fuel))


@router.get("/plan", responses=example(
    {"priority": "snow", "items": [{"resort": {"id": "la-molina", "name": "La Molina"}, "date": "2026-12-19", "score": 74,
                                    "parts": {"snow": 68, "wind": 95, "crowd": 50, "near": 80},
                                    "trip": {"km": 190, "minutes": 165, "estimated": False}}],
     "excluded": [{"resort": {"id": "port-aine"}, "reason": "Está cerrada"}], "sources": _SNOW_SOURCES}, 400, 429))
async def plan(
    request: Request, db: Db, origin: City = City.lleida,
    start: Annotated[date | None, Query(alias="from", description="Primer día posible. Por defecto, hoy.")] = None,
    end: Annotated[date | None, Query(alias="to", description="Último día posible. Por defecto, 6 días después.")] = None,
    priority: Annotated[Literal["balanced", "snow", "calm", "near"], Query(
        description="Qué importa más: todo, la nieve, que haya poca gente o ir cerca.")] = "balanced",
):
    """A dónde ir y qué día. **Cruza meteo, pistas, afluencia y distancia por carretera.**

    De cada estación se queda el mejor día. `parts` va de 0 a 100: nieve, poco viento, poca gente
    y cerca (100 la más cercana, 0 la más lejana). `excluded` dice qué estaciones no entran y por qué.
    Sin datos de pistas de ninguna estación, `open_known` es `false` y entran todas: hay que comprobar si abren.
    """
    now = a.today()
    start = start or now
    end = end or min(start + timedelta(days=6), now + timedelta(days=9))
    if not now <= start <= end <= now + timedelta(days=9):
        raise ApiError(400, "invalid_range", "Elige días entre hoy y dentro de 9 días.")
    return await cached(request, lambda: trips.plan(db, origin.value, start, end, priority))


async def _ends(body: RouteIn | LineIn, db) -> tuple[dict, dict]:
    """Comprueba la salida y la estacion."""
    if (body.city is None) == (body.position is None):
        raise ApiError(400, "invalid_origin", "Indica una ciudad o tu posición, solo una de las dos.")
    resort = await find_resort(body.resort_id, db)
    if body.city:
        name, lat, lon = CITIES[body.city.value]
    else:
        name, lat, lon = "Tu ubicación", body.position.lat, body.position.lon
    if haversine_km(lat, lon, resort["lat"], resort["lon"]) > MAX_ROUTE_KM:
        raise ApiError(400, "too_far", "Estás demasiado lejos para ir en coche. Elige una ciudad de salida.")
    return resort, {"name": name, "lat": lat, "lon": lon}


@router.post("/route", responses=example(
    {"route": {"km": 151, "minutes": 130, "estimated": True, "points": [[41.62, 0.62], [42.59, 0.54]]},
     "fuel": "diesel",
     "stop": {"status": "stop", "options": [{"id": "4512", "town": "Graus", "price": 1.46, "km": 90, "detour_km": 4}]},
     "stations": [{"id": "4512", "brand": "REPSOL", "town": "Graus", "price": 1.46, "km": 90, "detour_km": 8,
                   "lat": 42.19, "lon": 0.34}]},
    400, 404, 429))
async def route(body: RouteIn, db: Db):
    """Tu ruta, los avisos de tráfico por el camino y dónde repostar o cargar. **Cruza carburantes o recarga, tráfico,
    posición, pistas, meteo y afluencia.**

    `traffic.items`: incidencias activas a menos de 1 km de la ruta (DGT y SCT), primero cortes y nieve, con
    `route_km`, el km de la ruta en que te las encuentras. Sin ruta real (`route.estimated`), `traffic.checked` es false.

    Es un POST para que tu posición no quede en direcciones ni en logs; tampoco se guarda en caché.
    `stations`: las gasolineras con precio (o, con `fuel=electric`, los puntos de recarga) a menos de 5 km del
    camino, por km de la ruta. `stop.options`: las tres mejores paradas, la primera es la recomendada.
    Gasolina: la más barata con menos de 5 km de desvío. Eléctrico: el cargador rápido (50 kW o más) que menos
    te desvía o, si no hay, el más potente. `stop.status` es `no_station` si no hay ninguna. No calcula el gasto.
    """
    resort, origin = await _ends(body, db)
    return await trips.plan_route(db, resort, origin, body.fuel)


@router.post("/route/line", responses=example(
    {"km": 166, "minutes": 158, "estimated": False, "points": [[41.62, 0.62], [42.19, 0.34], [42.588, 0.538]]}, 400, 404, 429))
async def route_line(body: LineIn, db: Db):
    """El camino por carretera parando en una gasolinera o un cargador, para dibujarlo en el mapa."""
    resort, origin = await _ends(body, db)
    if haversine_km(body.via.lat, body.via.lon, resort["lat"], resort["lon"]) > MAX_ROUTE_KM:
        raise ApiError(400, "too_far", "Esa parada está demasiado lejos.")
    return await road_route((origin["lat"], origin["lon"]), (body.via.lat, body.via.lon), tuple(resort["access"]))
