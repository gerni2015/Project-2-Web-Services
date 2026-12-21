"""El ETL de puntos de recarga, con el XML de la DGT simulado: los tests no salen a internet."""
from datetime import UTC, datetime

import httpx
import pytest
from conftest import bearer, run_etl

from app import external
from app.analytics import today
from app.etl import SOURCES, recarga

REAL = httpx.AsyncClient
HEAD = ('<?xml version="1.0" encoding="UTF-8"?><d2:payload xmlns:d2="http://datex2.eu/schema/3/d2Payload" '
        'xmlns:com="http://datex2.eu/schema/3/common" xmlns:loc="http://datex2.eu/schema/3/locationReferencing" '
        'xmlns:egi="http://datex2.eu/schema/3/energyInfrastructure" xmlns:fac="http://datex2.eu/schema/3/facilities" '
        'xmlns:locx="http://datex2.eu/schema/3/locationExtension" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><egi:energyInfrastructureTable>')
TAIL = "</egi:energyInfrastructureTable></d2:payload>"


def text(value):
    return f'<com:values><com:value lang="es">{value}</com:value></com:values>'


def site(id, name, lat, lon, town, province, region, powers=(("iec62196T2", 7000.0),), operator="IBERDROLA CLIENTES S.A.U"):
    lines = "".join(f'<locx:addressLine order="{n}"><locx:type>generalTextLine</locx:type><locx:text>{text(t)}</locx:text></locx:addressLine>'
                    for n, t in enumerate(["Dirección: Calle Mayor,1", f"Municipio: {town}", f"Provincia: {province}",
                                           f"Comunidad Autónoma: {region}"], 1))
    points = "".join(f'<egi:refillPoint xsi:type="egi:ElectricChargingPoint" id="{id}-{n}"><fac:name>{text("p")}</fac:name>'
                     f'<egi:connector><egi:connectorType>{kind}</egi:connectorType>'
                     f'<egi:maxPowerAtSocket>{watts}</egi:maxPowerAtSocket></egi:connector></egi:refillPoint>'
                     for n, (kind, watts) in enumerate(powers))
    return (f'<egi:energyInfrastructureSite id="{id}" version=""><fac:name>{text(name)}</fac:name>'
            f'<fac:lastUpdated>2026-11-30T10:00:00.000+01:00</fac:lastUpdated>'
            f'<fac:operatingHours><fac:label>Lunes (00:00 - 23:59) </fac:label></fac:operatingHours>'
            f'<fac:locationReference xsi:type="loc:PointLocation"><loc:_locationReferenceExtension><loc:facilityLocation>'
            f'<locx:address>{lines}</locx:address></loc:facilityLocation></loc:_locationReferenceExtension>'
            f'<loc:coordinatesForDisplay><loc:latitude>{lat}</loc:latitude><loc:longitude>{lon}</loc:longitude>'
            f'</loc:coordinatesForDisplay></fac:locationReference>'
            f'<fac:operator id="ES*IBD"><fac:name>{text(operator)}</fac:name></fac:operator>'
            f'<egi:typeOfSite>openSpace</egi:typeOfSite><egi:energyInfrastructureStation id="{id}_1">{points}'
            f'</egi:energyInfrastructureStation></egi:energyInfrastructureSite>')


JACA = site("1", "HU-Jaca-001", 42.57, -0.55, "Jaca", "Huesca", "Aragón",
            powers=(("iec62196T2COMBO", 150000.0), ("chademo", 50000.0), ("iec62196T2", 22000.0)))
VIELHA = site("2", "L-Vielha-001", 42.70, 0.79, "Vielha e Mijaran", "Lleida", "Cataluña", operator="ENDESA X")
PAMPLONA = site("3", "NA-Pamplona-001", 42.81, -1.64, "Pamplona", "Navarra", "Navarra, Comunidad Foral de")


def feed(*sites):
    return (HEAD + "".join(sites) + TAIL).encode()


@pytest.fixture
def dgt(monkeypatch):
    """Contesta con el XML de `replies[0]` (o los tres sitios). Una excepcion o respuesta se usa una vez."""
    calls, replies = [], []

    def handle(request):
        calls.append(request)
        answer = replies.pop(0) if replies else feed(JACA, VIELHA, PAMPLONA)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, content=answer)

    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle), **kw))
    return calls, replies


def test_saves_the_chargers_of_aragon_and_catalonia(api, mongo, admin, dgt):
    last = run_etl(api, admin, "recarga")
    assert last["status"] == "ok" and last["fetched"] == 3 and last["saved"] == 2
    jaca = mongo.charging_points.find_one({"site_id": "1"})
    assert jaca["town"] == "Jaca" and jaca["province"] == "Huesca" and jaca["region"] == "aragon"
    assert jaca["max_kw"] == 150 and jaca["points"] == 3 and jaca["connectors"] == ["CCS", "CHAdeMO", "Tipo 2"]
    assert jaca["operator"] == "Iberdrola Clientes S.A.U" and jaca["address"] == "Calle Mayor,1"
    assert jaca["location"] == {"type": "Point", "coordinates": [-0.55, 42.57]}
    assert jaca["last_updated"] == datetime(2026, 11, 30, 9, tzinfo=UTC) and jaca["hours"] == "Lunes (00:00 - 23:59)"
    assert mongo.charging_points.find_one({"site_id": "2"})["region"] == "catalunya"


def test_twice_is_the_same_and_what_disappears_is_removed(api, mongo, admin, dgt):
    run_etl(api, admin, "recarga")
    run_etl(api, admin, "recarga")
    assert mongo.charging_points.count_documents({}) == 2
    dgt[1].append(feed(JACA))
    run_etl(api, admin, "recarga")
    assert [d["site_id"] for d in mongo.charging_points.find()] == ["1"]


def test_odd_sites_are_skipped():
    no_place = site("4", "X", "", "", "Jaca", "Huesca", "Aragón")
    far = site("5", "X", 10.0, 10.0, "Jaca", "Huesca", "Aragón")
    docs = recarga.transform(feed(no_place, far, VIELHA), today(), datetime.now(UTC))
    assert [d["site_id"] for d in docs] == ["2"] and docs[0]["max_kw"] == 7


def test_runs_once_a_day():
    assert SOURCES["recarga"].minutes == 24 * 60


@pytest.mark.parametrize("bad", [
    [httpx.Response(503, text="<html>")] * 2,
    [httpx.Response(200, text="<html>no es xml")],
    [httpx.Response(200, content=feed())],  # sin ningun punto: algo va mal, no se borra todo
])
def test_a_failure_keeps_the_previous_chargers(api, mongo, admin, dgt, bad):
    run_etl(api, admin, "recarga")
    dgt[1].extend(bad)
    last = run_etl(api, admin, "recarga")
    assert last["status"] == "error" and last["error"]
    assert mongo.charging_points.count_documents({}) == 2
    assert api.get("/etl/recarga/history", headers=bearer(admin)).json()["total"] == 2
