"""ETL de la DGT: incidencias de trafico en DATEX II (XML de unos 4 MB, sin clave), cada 15 minutos.

La DGT lleva el trafico de casi toda Espana, pero no el de Cataluna (lo lleva el SCT, ver sct.py).
Cada `situation` puede traer varias filas: una nevada suele venir con cadenas, prohibido camiones
y velocidad limitada. Se juntan en una sola incidencia.
"""
from datetime import date, datetime
from xml.etree import ElementTree

from ..config import get_settings
from ..external import get_bytes
from .comun import Source
from .trafico import COLLECTION, MINUTES, TYPES, close_missing, count_tags, incident, local, to_float

REGIONS = {"Aragón", "Cataluña"}
SEVERITY = {"lowest": 1, "low": 2, "medium": 3, "high": 4, "highest": 5}
# Que pasa (la causa), en palabras
CAUSES = {
    "snowfall": "Nevada", "frost": "Hielo", "ice": "Hielo", "blackIce": "Hielo", "fog": "Niebla",
    "snowploughsInUse": "Quitanieves trabajando", "roadworks": "Obras", "accident": "Accidente",
    "vehicleStuck": "Vehículo detenido", "rockfalls": "Desprendimientos", "damagedRoadSurface": "Firme dañado",
    "slowTraffic": "Tráfico lento", "objectOnTheRoad": "Obstáculo en la calzada", "flooding": "Inundación",
    "vehicleCarryingHazardousMaterials": "Vehículo con mercancías peligrosas", "landslips": "Desprendimientos",
}
# Que hay que hacer (la medida), en palabras
ACTIONS = {
    "useSnowChainsOrTyres": "cadenas obligatorias", "roadClosed": "carretera cortada",
    "carriagewayClosures": "calzada cortada", "laneClosures": "carril cortado", "lanesDeviated": "carriles desviados",
    "narrowLanes": "carriles estrechos", "singleAlternateLineTraffic": "paso alternativo",
    "newRoadworksLayout": "desvío por obras", "noOvertaking": "prohibido adelantar",
    "speedRestrictionInOperation": "velocidad limitada", "slipperyRoad": "calzada deslizante",
}
WINTER = {"snowfall", "frost", "ice", "blackIce", "snowploughsInUse", "useSnowChainsOrTyres", "slipperyRoad"}
CAUSE_FIELDS = ("poorEnvironmentType", "roadMaintenanceType", "accidentType", "vehicleObstructionType",
                "environmentalObstructionType", "infrastructureDamageType", "obstructionType", "abnormalTrafficType")
ACTION_FIELDS = ("winterEquipmentManagementType", "roadOrCarriagewayOrLaneManagementType", "speedManagementType",
                 "generalInstructionToRoadUsersType", "nonWeatherRelatedRoadConditionType")
FORBIDDEN = {"heavyVehicle": "camiones", "bus": "autobuses"}


async def extract() -> bytes:
    return await get_bytes(get_settings().dgt_url, timeout=40)


def _fields(record) -> dict[str, str]:
    """El primer texto de cada etiqueta de una fila."""
    out: dict[str, str] = {}
    for node in record.iter():
        name = local(node.tag)
        if name not in out and node.text and node.text.strip():
            out[name] = node.text.strip()
    return out


def _read(f: dict[str, str]) -> tuple[str, str | None, str | None]:
    """Una fila: (tipo, causa en palabras, medida en palabras)."""
    cause = next((f[k] for k in CAUSE_FIELDS if k in f), f.get("causeType"))
    action = next((f[k] for k in ACTION_FIELDS if k in f and not f[k].startswith("_")), None)
    if action == "doNotUseSpecifiedLanesOrCarriageways":
        action_text = f"prohibido el paso a {FORBIDDEN.get(f.get('vehicleType'), 'algunos vehículos')}"
    else:
        action_text = ACTIONS.get(action)
    if action == "roadClosed":
        kind = "corte"
    elif cause in WINTER or action in WINTER:
        kind = "nieve"
    elif f.get("causeType") == "accident":
        kind = "accidente"
    elif f.get("causeType") == "abnormalTraffic":
        kind = "retencion"
    elif f.get("causeType") == "roadMaintenance":
        kind = "obras"
    else:
        kind = "otros"
    return kind, CAUSES.get(cause, "Incidencia" if cause else None), action_text


def _importance(action: str) -> int:
    """Primero lo que mas importa para llegar: cadenas y cortes."""
    order = ("cadenas", "carretera cortada", "calzada cortada", "prohibido el paso")
    return next((i for i, start in enumerate(order) if action.startswith(start)), len(order))


def transform(raw: bytes, day0: date, now: datetime) -> list[dict]:
    root = ElementTree.fromstring(raw)
    if local(root.tag) != "payload":
        raise ValueError("la DGT no ha devuelto un DATEX II")
    docs = []
    for situation in (n for n in root.iter() if local(n.tag) == "situation"):
        rows = [_fields(r) for r in situation if local(r.tag) == "situationRecord"]
        first = next((r for r in rows if "latitude" in r and "longitude" in r), None)
        if not first or not any(r.get("autonomousCommunity") in REGIONS for r in rows):
            continue
        read = [_read(r) for r in rows]
        causes = list(dict.fromkeys(c for _, c, _ in read if c))
        actions = sorted(dict.fromkeys(a for _, _, a in read if a), key=_importance)
        text = ", ".join(causes) or "Incidencia"
        if actions:
            text += ": " + ", ".join(actions)
        starts = [datetime.fromisoformat(r["overallStartTime"]) for r in rows if "overallStartTime" in r]
        docs.append(incident(
            "dgt", situation.get("id") or first.get("id", ""),
            road=first.get("roadName") or first.get("roadNumber"), km=to_float(first.get("kilometerPoint")),
            place=first.get("municipality") or first.get("province"),
            type=min((k for k, _, _ in read), key=TYPES.index), description=text,
            severity=max((SEVERITY.get(r.get("severity"), 2) for r in rows), default=2),
            lat=float(first["latitude"]), lon=float(first["longitude"]),
            started_at=min(starts) if starts else None, now=now))
    return [d for d in docs if d["incident_id"]]


SOURCE = Source(COLLECTION, ("source", "incident_id"), extract, transform, minutes=MINUTES,
                order=(("seen_at", -1), ("_id", 1)), after_load=close_missing,
                count=lambda raw: count_tags(raw, "situation"))
