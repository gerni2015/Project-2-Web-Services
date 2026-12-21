"""El servicio de rutas, simulado: los tests no salen a internet."""
import httpx
import pytest

from app import external, routing
from app.config import get_settings
from app.resorts import CITIES, RESORTS
from app.route import simplify

REAL = httpx.AsyncClient
GOOD = {"routes": [{"distance": 159400, "duration": 8940, "geometry": {"coordinates": [[0.65, 41.65], [0.4, 42.1], [0.538, 42.588]]}}]}
BODY = {"resort_id": "cerler", "position": {"lat": 41.6543, "lon": 0.6543}}


@pytest.fixture
def osrm(monkeypatch):
    """Cambia OSRM por una lista de respuestas y apunta las llamadas."""
    calls, replies = [], []

    def handle(request):
        calls.append(str(request.url))
        reply = replies.pop(0) if replies else httpx.Response(200, json=GOOD)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(get_settings(), "routing_url", "https://osrm.test")
    monkeypatch.setattr(routing, "_down_until", 0.0)
    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(routing.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle), timeout=1))
    return calls, replies


def test_uses_the_real_road(api, osrm):
    r = api.post("/analytics/route", json=BODY).json()["route"]
    assert (r["km"], r["minutes"], r["estimated"]) == (159, 149, False) and r["points"][1] == [42.1, 0.4]


def test_retries_once_and_then_falls_back(api, osrm, capfd):
    calls, replies = osrm
    replies += [httpx.Response(503), httpx.Response(200, json=GOOD)]
    assert api.post("/analytics/route", json=BODY).json()["route"]["estimated"] is False and len(calls) == 2
    replies += [httpx.ConnectError("sin red 0.6543"), httpx.ConnectError("sin red 0.6543")]
    r = api.post("/analytics/route", json=BODY)
    assert r.status_code == 200 and r.json()["route"]["estimated"] is True and len(calls) == 4
    api.post("/analytics/route", json=BODY)
    assert len(calls) == 4  # acaba de fallar: no insiste
    assert "0.6543" not in "".join(capfd.readouterr())


@pytest.mark.parametrize("reply", [httpx.Response(200, json={"routes": []}), httpx.Response(200, text="<html>"), httpx.Response(400)])
def test_strange_answers_do_not_break_the_page(api, osrm, reply):
    osrm[1].append(reply)
    assert api.post("/analytics/route", json=BODY).json()["route"]["estimated"] is True and len(osrm[0]) == 1


def test_too_many_requests_is_retried_once(api, osrm):
    osrm[1].append(httpx.Response(429))
    assert api.post("/analytics/route", json=BODY).json()["route"]["estimated"] is False and len(osrm[0]) == 2


def test_line_goes_through_the_stop(api, osrm):
    body = {"resort_id": "cerler", "city": "lleida", "via": {"lat": 42.19, "lon": 0.34}}
    assert api.post("/analytics/route/line", json=body).json()["estimated"] is False
    assert "0.62,41.62;0.34,42.19;0.538,42.588" in osrm[0][0]


def test_every_city_route_is_saved(api, osrm):
    for _, lat, lon in CITIES.values():
        for resort in RESORTS:
            route = routing.saved()[routing.key((lat, lon), resort["access"])]
            assert route["estimated"] is False and len(route["points"]) > 50
    assert api.post("/analytics/route", json={"resort_id": "cerler", "city": "lleida"}).json()["route"]["estimated"] is False
    assert osrm[0] == []  # sin llamar a nadie


def test_simplify_keeps_the_shape():
    assert simplify([(0, 0), (0.00001, 1), (0, 2), (1, 2)]) == [(0, 0), (0, 2), (1, 2)]
