"""Fuente `pistas`: estado de las estaciones, remontes, pistas y aludes de LiftRadar, sin clave.

Leen los partes de las propias estaciones. Datos CC BY 4.0: hay que citar "LiftRadar (liftradar.eu)".
Piden no leerlos mas de una vez por hora.
"""
from datetime import UTC, date, datetime

from ..config import get_settings
from ..external import get_json
from ..resorts import RESORTS
from .comun import Source


async def extract_slopes() -> list[dict]:
    """Una sola peticion: el indice de LiftRadar trae todas las estaciones de Europa."""
    data = await get_json(get_settings().slopes_url, {}, timeout=20)
    if not isinstance(data, dict) or not isinstance(data.get("resorts"), list):
        raise ValueError("LiftRadar no ha devuelto la lista de estaciones")
    return data["resorts"]


def _count(value) -> int | None:
    """Un numero de pistas o remontes creible, o None."""
    return value if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 1000 else None


def _km(value) -> float | None:
    ok = isinstance(value, int | float) and not isinstance(value, bool) and 0 <= value <= 1000
    return round(value, 1) if ok else None


def _open_and_total(counts, is_open) -> tuple[int | None, int | None]:
    counts = counts if isinstance(counts, dict) else {}
    total, opened = _count(counts.get("total")), _count(counts.get("open"))
    if is_open is None or (total is not None and opened is not None and opened > total):
        opened = None  # sin parte no se sabe cuantas hay abiertas: no es lo mismo que 0
    return opened, total


def _measured_at(value) -> datetime | None:
    try:
        when = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return when.astimezone(UTC) if when.tzinfo else None


def transform_slopes(raw: list[dict], day0: date, now: datetime) -> list[dict]:
    """Un documento por estacion nuestra. Una que no viene, o sin hora de lectura, no se guarda."""
    found = {r.get("id"): r for r in raw if isinstance(r, dict)}
    docs = []
    for resort in RESORTS:
        r = found.get(resort["_id"])
        measured_at = r and _measured_at(r.get("checked_at"))
        if not measured_at:
            continue
        is_open = {"open": True, "closed": False}.get(r.get("status"))
        lifts_open, lifts_total = _open_and_total(r.get("lifts"), is_open)
        slopes_open, slopes_total = _open_and_total(r.get("slopes"), is_open)
        slopes = r.get("slopes") if isinstance(r.get("slopes"), dict) else {}
        avalanche = (r.get("avalanche") or {}).get("danger_level") if isinstance(r.get("avalanche"), dict) else None
        conditions = (r.get("source_details") or {}).get("conditions") or []
        docs.append({
            "resort_id": resort["_id"], "measured_at": measured_at, "is_open": is_open,
            "lifts_open": lifts_open, "lifts_total": lifts_total,
            "slopes_open": slopes_open, "slopes_total": slopes_total,
            "slopes_open_pct": round(100 * slopes_open / slopes_total, 1)
            if slopes_open is not None and slopes_total else None,
            "slopes_open_km": _km(slopes.get("open_km")) if is_open is not None else None,
            "slopes_total_km": _km(slopes.get("total_km")),
            "avalanche_level": avalanche if _count(avalanche) and 1 <= avalanche <= 5 else None,
            # las fuentes que piden que se las cite (true) o no lo han dicho aun (null)
            "credits": [c["url"] for c in conditions
                        if isinstance(c, dict) and str(c.get("url")).startswith(("https://", "http://"))
                        and c.get("attribution_required") is not False],
            "updated_at": now})
    return docs


SOURCE = Source("resort_status", ("resort_id", "measured_at"), extract_slopes, transform_slopes,
                order=(("measured_at", -1), ("_id", 1)))
