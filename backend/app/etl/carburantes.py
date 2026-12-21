"""Fuente `carburantes`: precios de las gasolineras del Ministerio para la Transicion Ecologica, sin clave.

Es la lista oficial: cada gasolinera de Espana esta obligada a comunicar sus precios. Se piden las de
Aragon (comunidad 02) y Cataluna (09), que es por donde se va a las estaciones; de Andorra no hay.

Se guarda un documento por gasolinera y dia (`date`): si se lee varias veces el mismo dia, se queda el
ultimo precio. Asi sale la evolucion de los ultimos 30 dias. Lo de hace mas de 45 dias se borra.
"""
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from ..config import get_settings
from ..external import get_json
from .comun import Source

COLLECTION = "fuel_prices"
MINUTES = 6 * 60  # cambian a lo largo del dia; con 4 lecturas basta
KEEP_DAYS = 45  # la web mira 30 dias atras
REGIONS = {"02": "aragon", "09": "catalunya"}
# campo del Ministerio -> campo nuestro. Viene como texto con coma decimal ("1,459"), o vacio si no lo vende.
PRICES = {"Precio Gasoleo A": "diesel", "Precio Gasolina 95 E5": "gas95", "Precio Gasolina 98 E5": "gas98"}
LOW, HIGH = 0.5, 4.0  # euros por litro creibles
MADRID = ZoneInfo("Europe/Madrid")


async def _region(path: str, code: str) -> dict:
    data = await get_json(f"{get_settings().fuel_url}/{path}/{code}", {}, timeout=60)
    if not isinstance(data, dict) or data.get("ResultadoConsulta") != "OK" \
            or not isinstance(data.get("ListaEESSPrecio"), list):
        raise ValueError(f"el Ministerio no ha devuelto la lista de gasolineras de la comunidad {code}")
    return data


async def extract() -> list[dict]:
    """Una peticion por comunidad. Cada respuesta trae su fecha y la lista de gasolineras.

    Si la lista de ahora viene vacia (al Ministerio le pasa a veces), se piden los precios de ayer, del
    historico: mejor el precio de ayer que ninguno. Se guardan con su fecha, la de ayer.
    """
    out = []
    for code in REGIONS:
        data = await _region("EstacionesTerrestres/FiltroCCAA", code)
        if not data["ListaEESSPrecio"]:
            yesterday = (datetime.now(MADRID).date() - timedelta(days=1)).strftime("%d-%m-%Y")
            data = await _region(f"EstacionesTerrestresHist/FiltroCCAA/{yesterday}", code)
        out.append(data)
    return out


def count(raw: list[dict]) -> int:
    return sum(len(r["ListaEESSPrecio"]) for r in raw)


def _number(value) -> float | None:
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _price(value) -> float | None:
    price = _number(value)
    return round(price, 3) if price is not None and LOW <= price <= HIGH else None


def _when(fecha, now: datetime) -> datetime:
    """La hora de la lista ("20/12/2026 10:15:30", o "20/12/2026 0:00:00" en el historico), hora de Madrid, en UTC.

    Es la que dice de cuando son los precios: los de ayer no se hacen pasar por nuevos. Sin ella, ahora.
    """
    try:
        return datetime.strptime(fecha, "%d/%m/%Y %H:%M:%S").replace(tzinfo=MADRID).astimezone(UTC)
    except (TypeError, ValueError):
        return now


def _day(fecha, day0: date) -> str:
    """La fecha de la lista como "AAAA-MM-DD"."""
    try:
        return datetime.strptime(fecha, "%d/%m/%Y %H:%M:%S").date().isoformat()
    except (TypeError, ValueError):
        return day0.isoformat()


def _town(text) -> str | None:
    """El Ministerio da algunos pueblos en mayusculas ("JACA"): se dejan como "Jaca"."""
    text = " ".join(str(text or "").split())
    return text.title() if text.isupper() else text or None


def transform(raw: list[dict], day0: date, now: datetime) -> list[dict]:
    """Un documento por gasolinera con al menos un precio y coordenadas creibles."""
    docs = []
    for data in raw:
        day, measured_at = _day(data.get("Fecha"), day0), _when(data.get("Fecha"), now)
        for s in data["ListaEESSPrecio"]:
            lat, lon = _number(s.get("Latitud")), _number(s.get("Longitud (WGS84)"))
            prices = {field: _price(s.get(source)) for source, field in PRICES.items()}
            if not s.get("IDEESS") or lat is None or lon is None or not (40 <= lat <= 43.5 and -2.5 <= lon <= 3.5) \
                    or all(v is None for v in prices.values()):
                continue
            docs.append({
                "station_id": str(s["IDEESS"]), "date": day, "brand": " ".join(str(s.get("Rótulo") or "").split()) or "Sin nombre",
                "town": _town(s.get("Municipio") or s.get("Localidad")), "region": REGIONS.get(s.get("IDCCAA")),
                "location": {"type": "Point", "coordinates": [round(lon, 6), round(lat, 6)]},
                **prices, "measured_at": measured_at, "updated_at": now})
    return docs


async def forget_old(db, name: str, now: datetime) -> None:
    """Borra los precios de hace mas de KEEP_DAYS dias."""
    oldest = (now.astimezone(MADRID).date() - timedelta(days=KEEP_DAYS)).isoformat()
    await db[COLLECTION].delete_many({"date": {"$lt": oldest}, "demo": {"$ne": True}})


SOURCE = Source(COLLECTION, ("station_id", "date"), extract, transform, minutes=MINUTES, after_load=forget_old,
                count=count)
