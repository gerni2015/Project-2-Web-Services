"""ETL del Servei Catala de Transit (SCT): incidencias de Cataluna en GML (XML, sin clave), cada 15 minutos.

Los textos vienen en catalan y se guardan tal cual ("Obligatori cadenes").
"""
from datetime import date, datetime
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree

from ..config import get_settings
from ..external import get_bytes
from .comun import Source
from .trafico import COLLECTION, MINUTES, close_missing, count_tags, incident, local, to_float

WINTER = ("neu", "gel", "cadenes")


async def extract() -> bytes:
    return await get_bytes(get_settings().sct_url, timeout=30)


def _type(group: str, cause: str, text: str) -> str:
    """El tipo comun a partir de su grupo (Obres, Retencio, Meteorologia...), la causa y el texto."""
    words = f"{cause} {text}".lower()
    if "tallad" in words or "tancat" in words:
        return "corte"
    if any(w in words for w in WINTER):
        return "nieve"
    if "accident" in words:
        return "accidente"
    group = group.lower()
    if group.startswith("reten"):
        return "retencion"
    if group.startswith("obres"):
        return "obras"
    return "otros"


def transform(raw: bytes, day0: date, now: datetime) -> list[dict]:
    root = ElementTree.fromstring(raw)
    if local(root.tag) != "FeatureCollection":
        raise ValueError("el SCT no ha devuelto un GML")
    docs = []
    for member in (n for n in root if local(n.tag) == "featureMember"):
        feature = next(iter(member), None)
        if feature is None:
            continue
        f = {local(n.tag): (n.text or "").strip() for n in feature}
        point = next((n.text for n in feature.iter() if local(n.tag) == "coordinates" and n.text), None)
        if not point or not f.get("identificador"):
            continue
        lon, lat = (float(v) for v in point.split(",")[:2])
        cause, text, towards = f.get("causa", ""), f.get("descripcio", ""), f.get("cap_a", "")
        description = ": ".join(p for p in (cause, text) if p) or "Incidència"
        if towards:
            description += f" ({towards.capitalize()})"
        try:
            started = parsedate_to_datetime(f["data"]) if f.get("data") else None
        except (TypeError, ValueError):
            started = None
        level = to_float(f.get("nivell"))
        docs.append(incident(
            "sct", f["identificador"], road=f.get("carretera") or None, km=to_float(f.get("pk_inici")), place=None,
            type=_type(f.get("descripcio_tipus", ""), cause, text), description=description,
            severity=int(level) if level else 2, lat=lat, lon=lon, started_at=started, now=now))
    return docs


SOURCE = Source(COLLECTION, ("source", "incident_id"), extract, transform, minutes=MINUTES,
                order=(("seen_at", -1), ("_id", 1)), after_load=close_missing,
                count=lambda raw: count_tags(raw, "featureMember"))
