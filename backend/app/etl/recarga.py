"""ETL de puntos de recarga electrica: el catalogo de la DGT y el MITERD en DATEX II, una vez al dia.

Es un XML de unos 85 MB con los 12.000 puntos de Espana. Se lee por partes (`iterparse`), soltando
cada sitio al acabar: el arbol entero ocuparia mas de 1 GB. Solo se guardan Aragon y Cataluna.
No trae precios. Cada sitio tiene uno o mas puntos (`refillPoint`) con su conector y su potencia.
"""
from datetime import date, datetime
from io import BytesIO
from xml.etree import ElementTree

from ..config import get_settings
from ..external import get_bytes
from .comun import Source
from .trafico import count_tags, local, to_float

COLLECTION = "charging_points"
MINUTES = 24 * 60  # el catalogo cambia poco
REGIONS = {"Aragón": "aragon", "Cataluña": "catalunya"}
SITE = "energyInfrastructureSite"
CONNECTORS = {
    "iec62196T2": "Tipo 2", "iec62196T2COMBO": "CCS", "chademo": "CHAdeMO", "iec62196T1": "Tipo 1",
    "iec62196T1COMBO": "CCS1", "domesticF": "Schuko", "domesticE": "Enchufe doméstico",
    "domesticA": "Enchufe doméstico", "domesticL": "Enchufe doméstico", "iec60309x2single16": "CEE industrial",
    "iec60309x2three32": "CEE industrial", "iec62196T3A": "Tipo 3", "iec62196T3C": "Tipo 3",
}
ALL_DAY = "(00:00 - 23:59)"


async def extract() -> bytes:
    return await get_bytes(get_settings().charging_url, timeout=120)


def count(raw: bytes) -> int:
    return count_tags(raw, SITE)


def _child(elem, name: str):
    return next((c for c in elem if local(c.tag) == name), None)


def _value(elem) -> str | None:
    """El texto de un <com:values><com:value> dentro de `elem`."""
    if elem is None:
        return None
    found = next((e.text for e in elem.iter() if local(e.tag) == "value" and e.text), None)
    return " ".join(found.split()) if found else None


def _upper_to_title(text: str | None) -> str | None:
    return text.title() if text and text.isupper() else text


def _hours(label: str | None) -> str | None:
    label = " ".join((label or "").split())
    return "24 h" if label.count(ALL_DAY) == 7 else label or None


def _site(elem, now: datetime) -> dict | None:
    lines = {}
    for line in (e for e in elem.iter() if local(e.tag) == "addressLine"):
        key, _, value = (_value(line) or "").partition(": ")
        lines[key] = value.strip() or None
    region = REGIONS.get(lines.get("Comunidad Autónoma"))
    lat = lon = None
    for e in elem.iter():
        if local(e.tag) == "latitude":
            lat = to_float(e.text)
        elif local(e.tag) == "longitude":
            lon = to_float(e.text)
    if not region or lat is None or lon is None or not (40 <= lat <= 43.5 and -2.5 <= lon <= 3.5):
        return None
    points = [e for e in elem.iter() if local(e.tag) == "refillPoint"]
    watts = [to_float(e.text) or 0 for e in elem.iter() if local(e.tag) == "maxPowerAtSocket"]
    kinds = {e.text for e in elem.iter() if local(e.tag) == "connectorType" and e.text}
    operator = _child(elem, "operator")
    hours = _child(elem, "operatingHours")
    label = _child(hours, "label") if hours is not None else None
    updated = _child(elem, "lastUpdated")
    try:
        last_updated = datetime.fromisoformat(updated.text) if updated is not None else None
    except (TypeError, ValueError):
        last_updated = None
    return {
        "site_id": elem.get("id"), "name": _value(_child(elem, "name")),
        "address": lines.get("Dirección"), "town": lines.get("Municipio"), "province": lines.get("Provincia"),
        "region": region, "operator": _upper_to_title(_value(_child(operator, "name")) if operator is not None else None),
        "max_kw": round(max(watts) / 1000) if watts and max(watts) > 0 else None, "points": len(points),
        "connectors": sorted({CONNECTORS.get(k, k) for k in kinds}),
        "hours": _hours(label.text if label is not None else None),
        "location": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
        "last_updated": last_updated, "updated_at": now,
    }


def transform(raw: bytes, day0: date, now: datetime) -> list[dict]:
    """Un documento por sitio de Aragon o Cataluna con coordenadas creibles."""
    docs, seen = [], 0
    for _, elem in ElementTree.iterparse(BytesIO(raw), events=("end",)):
        if local(elem.tag) != SITE:
            continue
        seen += 1
        if elem.get("id") and (doc := _site(elem, now)):
            docs.append(doc)
        elem.clear()
    if not seen:
        raise ValueError("El XML no trae ningún punto de recarga.")
    return docs


async def forget_missing(db, name: str, now: datetime) -> None:
    """Los que ya no salen en el catalogo se han quitado: se borran (no se guarda su historia)."""
    await db[COLLECTION].delete_many({"updated_at": {"$lt": now}})


SOURCE = Source(COLLECTION, ("site_id",), extract, transform, minutes=MINUTES, order=(("site_id", 1),),
                after_load=forget_missing, count=count)
