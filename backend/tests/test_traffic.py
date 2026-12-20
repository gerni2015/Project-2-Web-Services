"""Los ETL de trafico (DGT y SCT) y sus endpoints, con las fuentes simuladas: no salen a internet."""
import asyncio
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from conftest import bearer, run_etl

from app import etl, external, traffic
from app.analytics import today
from app.config import get_settings
from app.db import create_client
from app.etl import dgt, sct

REAL = httpx.AsyncClient
NOW = datetime(2026, 12, 20, 18, 0, tzinfo=UTC)


def record(**fields) -> str:
    return "<sit:situationRecord>" + "".join(f"<sit:{k}>{v}</sit:{k}>" for k, v in fields.items()) + "</sit:situationRecord>"


def dgt_xml(*situations: tuple[str, list[str]]) -> bytes:
    body = "".join(f'<sit:situation id="{sid}">{"".join(rows)}</sit:situation>' for sid, rows in situations)
    return (f'<?xml version="1.0" encoding="UTF-8"?><d2:payload xmlns:d2="http://levelC/schema/3/d2Payload" '
            f'xmlns:sit="http://levelC/schema/3/situation">{body}</d2:payload>').encode()


# Nevada en la N-260 cerca de Formigal: tres filas que son una sola incidencia
SNOW = ("S1", [
    record(autonomousCommunity="Aragón", latitude="42.62", longitude="-0.31", roadName="N-260", kilometerPoint="505",
           municipality="Biescas", severity="high", overallStartTime="2026-12-20T09:00:00+01:00", causeType="poorEnvironment",
           poorEnvironmentType="snowfall", vehicleType="heavyVehicle", roadOrCarriagewayOrLaneManagementType="doNotUseSpecifiedLanesOrCarriageways"),
    record(autonomousCommunity="Aragón", latitude="42.62", longitude="-0.31", roadName="N-260", severity="medium",
           causeType="poorEnvironment", poorEnvironmentType="snowfall", speedManagementType="speedRestrictionInOperation"),
    record(autonomousCommunity="Aragón", latitude="42.62", longitude="-0.31", roadName="N-260", causeType="poorEnvironment",
           poorEnvironmentType="snowfall", winterEquipmentManagementType="useSnowChainsOrTyres"),
])
WORKS = ("S2", [record(autonomousCommunity="Aragón", latitude="42.13", longitude="-0.40", roadName="A-23", severity="low",
                       causeType="roadMaintenance", roadMaintenanceType="roadworks", roadOrCarriagewayOrLaneManagementType="laneClosures")])
MADRID = ("S3", [record(autonomousCommunity="Madrid, Comunidad de", latitude="40.4", longitude="-3.7", roadName="M-30",
                        causeType="accident", accidentType="accident")])
# La misma nevada de la Bonaigua que da el SCT, pero desde la DGT
TWIN = ("S4", [record(autonomousCommunity="Cataluña", latitude="42.6605", longitude="0.9905", roadName="C-28",
                      causeType="poorEnvironment", poorEnvironmentType="snowfall", winterEquipmentManagementType="useSnowChainsOrTyres")])


def feature(fid, road, lon, lat, group, cause, text, level="3", towards="", when="Sun, 20 Dec 2026 09:16:00 GMT") -> str:
    return (f"<gml:featureMember><cite:mct2><cite:geom><gml:Point><gml:coordinates>{lon},{lat}</gml:coordinates></gml:Point>"
            f"</cite:geom><cite:identificador>{fid}</cite:identificador><cite:carretera>{road}</cite:carretera>"
            f"<cite:pk_inici>23.50</cite:pk_inici><cite:causa>{cause}</cite:causa><cite:cap_a>{towards}</cite:cap_a>"
            f"<cite:data>{when}</cite:data><cite:nivell>{level}</cite:nivell><cite:descripcio>{text}</cite:descripcio>"
            f"<cite:descripcio_tipus>{group}</cite:descripcio_tipus></cite:mct2></gml:featureMember>")


def sct_xml(*features: str) -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8"?><wfs:FeatureCollection xmlns:wfs="http://www.opengis.net/wfs" '
            'xmlns:gml="http://www.opengis.net/gml" xmlns:cite="http://www.opengeospatial.net/cite">'
            + "".join(features) + "</wfs:FeatureCollection>").encode()


CHAINS = feature("100", "C-28", 0.99, 42.66, "Meterologia", "Neu", "Obligatori cadenes", towards="PORT DE LA BONAIGUA")
CLOSED = feature("101", "C-28", 0.95, 42.75, "Obres", "Estabilització de talús", "Calçada tallada", level="5")
CITY = feature("102", "C-33", 2.18, 41.48, "Retenció", "Circulació", "Circulació amb retencions", level="2")


@pytest.fixture
def feeds(monkeypatch):
    """Lo que responden la DGT y el SCT. Se cambia en cada test; una excepcion simula un fallo."""
    replies = {"dgt": dgt_xml(SNOW, WORKS, MADRID, TWIN), "sct": sct_xml(CHAINS, CLOSED, CITY)}

    def handle(request):
        reply = replies["dgt" if "dgt" in request.url.host else "sct"]
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, content=reply)

    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle)))
    return replies


def load_both(api, admin):
    for name in ("dgt", "sct"):
        assert run_etl(api, admin, name)["status"] == "ok"


def test_runs_count_what_the_feeds_bring(api, admin, feeds):
    assert run_etl(api, admin, "dgt")["fetched"] == 4  # 4 situaciones; Madrid no se guarda
    assert run_etl(api, admin, "sct")["fetched"] == 3


def test_dgt_joins_the_rows_of_a_situation_and_keeps_aragon_and_catalonia():
    docs = dgt.transform(dgt_xml(SNOW, WORKS, MADRID, TWIN), today(), NOW)
    assert [d["incident_id"] for d in docs] == ["S1", "S2", "S4"]  # Madrid no
    snow = docs[0]
    assert (snow["type"], snow["road"], snow["km"], snow["place"], snow["severity"]) == ("nieve", "N-260", 505, "Biescas", 4)
    assert snow["description"] == ("Nevada: cadenas obligatorias, prohibido el paso a camiones, velocidad limitada")
    assert [r["id"] for r in snow["resorts"]] == ["formigal-panticosa", "astun-candanchu"]
    assert snow["started_at"] == datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
    assert docs[1]["type"] == "obras" and docs[1]["resorts"] == []  # cerca de Huesca, lejos de las estaciones
    assert snow["location"] == {"type": "Point", "coordinates": [-0.31, 42.62]}


def test_sct_classifies_snow_closures_and_jams():
    docs = sct.transform(sct_xml(CHAINS, CLOSED, CITY), today(), NOW)
    assert [d["type"] for d in docs] == ["nieve", "corte", "retencion"]
    assert docs[0]["description"] == "Neu: Obligatori cadenes (Port de la bonaigua)"
    assert docs[0]["resorts"][0]["id"] == "baqueira-beret" and docs[2]["resorts"] == []
    assert docs[1]["severity"] == 5 and docs[0]["started_at"] == datetime(2026, 12, 20, 9, 16, tzinfo=UTC)


@pytest.mark.parametrize("bad", [b"<html>no</html>", b"<roto", httpx.ConnectError("sin red")])
def test_a_broken_feed_keeps_the_incidents(api, mongo, admin, feeds, bad):
    load_both(api, admin)
    feeds["dgt"] = bad
    assert run_etl(api, admin, "dgt")["status"] == "error"
    # Si la DGT falla, sus incidencias no se dan por acabadas
    assert mongo.traffic_incidents.count_documents({"source": "dgt", "active": True}) == 3
    assert api.get("/health").json()["sources"]["dgt"]["status"] == "error"


def test_what_disappears_is_closed_and_kept(api, mongo, admin, feeds):
    load_both(api, admin)
    assert run_etl(api, admin, "sct")["status"] == "ok"  # otra vez: no duplica
    assert mongo.traffic_incidents.count_documents({"source": "sct"}) == 3
    feeds["sct"] = sct_xml(CLOSED, CITY)  # ya no hace falta poner cadenas
    api.post("/etl/sct/run", headers=bearer(admin))
    gone = mongo.traffic_incidents.find_one({"source": "sct", "incident_id": "100"})
    assert gone["active"] is False and gone["ended_at"] is not None
    assert mongo.traffic_incidents.count_documents({"active": True}) == 5
    results = api.get("/etl/sct/results", headers=bearer(admin)).json()
    assert results["total"] == 3 and {i["source"] for i in results["items"]} == {"sct"}


def test_resort_access_puts_closures_and_snow_first_and_joins_twins(api, mongo, admin, feeds):
    load_both(api, admin)
    data = api.get("/analytics/resorts/baqueira-beret/access").json()
    assert [(i["type"], i["road"]) for i in data["important"]] == [("corte", "C-28"), ("nieve", "C-28")]
    assert data["important"][1]["sources"] == ["dgt", "sct"]  # la misma nevada, una vez
    assert data["others"] == [] and data["important"][1]["distance_km"] < 10
    assert {s["source"] for s in data["sources"]} == {"dgt", "sct"} and not data["sources"][0]["stale"]
    andorra = api.get("/analytics/resorts/grandvalira/access").json()
    assert andorra["important"] == [] and "Andorra" in andorra["notes"][0]


def test_traffic_for_the_map_and_the_favorites(api, admin, feeds):
    load_both(api, admin)
    everything = api.get("/analytics/traffic").json()
    assert everything["total"] == 5  # 6 guardadas, con la nevada de la Bonaigua contada una vez
    hot = api.get("/analytics/traffic?important=true").json()["items"]
    assert [i["type"] for i in hot] == ["corte", "nieve", "nieve"]
    assert "baqueira-beret" in hot[0]["resorts"]
    assert "trafico" in api.get("/analytics/overview").json()["available"]


def test_incidents_along_the_route_in_order():
    """A menos de 1 km de la linea, en el orden del camino; lo que queda lejos no sale."""
    route = {"estimated": False, "km": 100, "points": [(42.0, 0.0), (42.0, 1.0)]}
    near = lambda iid, lon, kind: {  # noqa: E731
        "source": "sct", "incident_id": iid, "road": "X", "km": None, "place": None, "type": kind, "description": "",
        "severity": 3, "location": {"type": "Point", "coordinates": [lon, 42.004]}, "resorts": [],
        "started_at": NOW, "seen_at": NOW, "active": True, "ended_at": None}

    async def check():
        async with create_client() as client:
            db = client[get_settings().mongo_db]
            await db.traffic_incidents.insert_many([
                near("a", 0.8, "obras"), near("b", 0.2, "nieve"), near("c", 0.6, "corte"),
                {**near("d", 0.5, "corte"), "location": {"type": "Point", "coordinates": [0.5, 42.2]}},  # a 22 km
                {**near("e", 0.4, "corte"), "active": False}])
            found = await traffic.on_route(db, route)
            straight = await traffic.on_route(db, {**route, "estimated": True})
        return found, straight

    found, straight = asyncio.run(check())
    assert [(i["id"], i["route_km"]) for i in found["items"]] == [("sct-b", 20), ("sct-c", 60), ("sct-a", 80)]
    assert found["checked"] and not straight["checked"] and straight["items"] == []


def test_the_route_says_when_it_cannot_check_the_road(api):
    """En los tests no hay OSRM: la ruta es una linea recta y no se buscan avisos por el camino."""
    body = {"resort_id": "cerler", "city": "lleida", "fuel": "diesel", "consumption": 6, "tank": 50, "level_pct": 50, "people": 2}
    data = api.post("/analytics/route", json=body).json()
    assert data["traffic"]["checked"] is False and data["traffic"]["notes"]


def test_snow_vs_traffic_counts_only_since_there_is_history(api, mongo, admin, feeds):
    load_both(api, admin)
    day0 = today()
    mongo.weather_daily.insert_many([
        {"resort_id": "baqueira-beret", "date": (day0 - timedelta(days=1)).isoformat(), "kind": "observed", "snowfall_cm": 0},
        {"resort_id": "baqueira-beret", "date": day0.isoformat(), "kind": "observed", "snowfall_cm": 20}])
    url = f"/analytics/snow-vs-traffic?resort_id=baqueira-beret&from={day0 - timedelta(days=1)}&to={day0}"
    data = api.get(url).json()
    assert [p["incidents"] for p in data["series"]] == [None, 3]  # ayer aun no habia ETL de trafico
    assert data["missing"]["trafico"] == [str(day0 - timedelta(days=1))] and data["traffic_since"] == str(day0)
    assert api.get(url.replace("baqueira-beret", "no-existe")).status_code == 404


def test_traffic_is_every_fifteen_minutes():
    now = datetime.now(UTC)
    assert etl.SOURCES["dgt"].minutes == etl.SOURCES["sct"].minutes == 15
    assert etl.wait_seconds({"status": "ok", "last_run": now}, now, 15) == 900
    assert etl.wait_seconds({"status": "ok", "last_run": now}, now) == 3600  # el tiempo, cada hora


def test_started_at_is_local_day():
    assert traffic._local_day(datetime(2026, 12, 20, 23, 30, tzinfo=UTC)) == date(2026, 12, 21)
