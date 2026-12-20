"""Lo comun a los dos ETL de trafico (DGT y SCT): el formato de una incidencia y el historico.

Las dos fuentes dan formatos distintos, pero se guardan igual en `traffic_incidents`:

    source, incident_id   de donde viene y su numero alli (juntos, unicos)
    road, km, place       carretera, punto kilometrico y sitio
    type                  corte | nieve | accidente | retencion | obras | otros
    description           que pasa, con las palabras de la fuente
    severity              de 1 (leve) a 5 (muy grave)
    location              punto GeoJSON
    resorts               estaciones a menos de 40 km de su acceso: [{id, km}]
    started_at            desde cuando, segun la fuente
    seen_at               la ultima vez que salio en la fuente
    active, ended_at      si sigue; cuando una deja de salir, se cierra y se borra a los 90 dias

Solo se guardan las de Aragon y Cataluna: de ahi salen las rutas a las estaciones.
"""
import re
from datetime import datetime

from ..resorts import RESORTS
from ..scoring import haversine_km

COLLECTION = "traffic_incidents"
MINUTES = 15
RESORT_KM = 40
# De mas a menos importante para ir a esquiar. Las dos primeras salen destacadas en la web.
TYPES = ("corte", "nieve", "accidente", "retencion", "obras", "otros")


def near_resorts(lat: float, lon: float) -> list[dict]:
    """Las estaciones cuyo acceso queda a menos de 40 km en linea recta, de la mas cercana a la mas lejana."""
    found = [{"id": r["_id"], "km": round(haversine_km(lat, lon, *r["access"]), 1)} for r in RESORTS]
    return sorted((f for f in found if f["km"] <= RESORT_KM), key=lambda f: f["km"])


def incident(source: str, incident_id: str, *, road: str | None, km: float | None, place: str | None,
             type: str, description: str, severity: int, lat: float, lon: float, started_at: datetime | None,
             now: datetime) -> dict:
    return {
        "source": source, "incident_id": incident_id, "road": road, "km": km, "place": place,
        "type": type, "description": description[:200], "severity": max(1, min(5, severity)),
        "location": {"type": "Point", "coordinates": [round(lon, 5), round(lat, 5)]},
        "resorts": near_resorts(lat, lon), "started_at": started_at or now,
        "seen_at": now, "active": True, "ended_at": None,
    }


async def close_missing(db, name: str, now: datetime) -> None:
    """Las que ya no salen en la fuente se han acabado: se marcan, no se borran (son el historico).

    Solo se llega aqui si la descarga ha ido bien: si la fuente falla, no se cierra nada.
    """
    await db[COLLECTION].update_many({"source": name, "active": True, "seen_at": {"$lt": now}},
                                     {"$set": {"active": False, "ended_at": now}})


def to_float(value: str | None) -> float | None:
    try:
        return float(value) if value not in (None, "") else None
    except ValueError:
        return None


def count_tags(raw: bytes, tag: str) -> int:
    """Cuantas etiquetas <tag> (con o sin prefijo) trae el XML, sin leerlo entero otra vez."""
    return len(re.findall(rb"<(?:[\w.-]+:)?" + tag.encode() + rb"[\s>/]", raw))


def local(tag: str) -> str:
    """El nombre de una etiqueta XML sin su espacio de nombres."""
    return tag.rsplit("}", 1)[-1]
