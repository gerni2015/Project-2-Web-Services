"""El ETL de carburantes, con el Ministerio simulado: los tests no salen a internet."""
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from conftest import bearer, run_etl

from app import external
from app.analytics import today
from app.etl import carburantes

REAL = httpx.AsyncClient
FECHA = "20/12/2026 10:15:30"


def station(ideess, town, lat, lon, ccaa, diesel="1,459", gas95="1,529", gas98="", brand="REPSOL"):
    """Una gasolinera como las da el Ministerio: textos, con coma decimal y vacio si no lo vende."""
    return {"IDEESS": ideess, "Rótulo": brand, "Municipio": town, "Localidad": town.upper(), "IDCCAA": ccaa,
            "Provincia": "HUESCA" if ccaa == "02" else "LLEIDA", "Latitud": lat, "Longitud (WGS84)": lon,
            "Precio Gasoleo A": diesel, "Precio Gasolina 95 E5": gas95, "Precio Gasolina 98 E5": gas98,
            "Precio Gasoleo B": "1,100", "Horario": "L-D: 24H"}


ARAGON = [station("1001", "JACA", "42,571833", "-0,549167", "02"),
          station("1002", "Benasque", "42,603611", "0,523056", "02", diesel="1,499", gas95="", gas98="1,699")]
CATALUNYA = [station("2001", "Vielha e Mijaran", "42,701944", "0,795833", "09", diesel="1,489", brand="BP"),
             station("2002", "Sort", "42,413333", "1,130556", "09", diesel="", gas95="", gas98="")]  # sin precios


def reply(stations, fecha=FECHA):
    return {"Fecha": fecha, "ListaEESSPrecio": stations, "Nota": "", "ResultadoConsulta": "OK"}


@pytest.fixture
def ministry(monkeypatch):
    """Contesta por comunidad (02 Aragon, 09 Cataluna). `replies` cambia lo que dara la siguiente llamada."""
    calls, replies = [], []

    def handle(request):
        calls.append(request)
        if replies:
            answer = replies.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        code = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=reply(ARAGON if code == "02" else CATALUNYA))

    monkeypatch.setattr(external, "PAUSE", 0)
    monkeypatch.setattr(external.httpx, "AsyncClient", lambda **kw: REAL(transport=httpx.MockTransport(handle), **kw))
    return calls, replies


def transform(*replies):
    return carburantes.transform(list(replies), today(), datetime.now(UTC))


def test_saves_the_stations_of_aragon_and_catalonia(api, mongo, admin, ministry):
    mongo.fuel_prices.insert_one({"station_id": "demo-1", "date": "2026-12-20", "diesel": 1.2, "demo": True})
    run = run_etl(api, admin, "carburantes")
    assert (run["status"], run["fetched"], run["saved"]) == ("ok", 4, 3)  # la de Sort no tiene precios
    assert [c.url.path.rsplit("/", 1)[-1] for c in ministry[0]] == ["02", "09"]
    jaca = mongo.fuel_prices.find_one({"station_id": "1001"})
    assert (jaca["date"], jaca["brand"], jaca["town"], jaca["region"]) == ("2026-12-20", "REPSOL", "Jaca", "aragon")
    assert (jaca["diesel"], jaca["gas95"], jaca["gas98"]) == (1.459, 1.529, None)
    assert jaca["location"] == {"type": "Point", "coordinates": [-0.549167, 42.571833]}
    assert jaca["measured_at"] == datetime(2026, 12, 20, 9, 15, 30, tzinfo=UTC)  # 10:15:30 en Madrid
    assert mongo.fuel_prices.find_one({"station_id": "2001"})["region"] == "catalunya"
    assert mongo.fuel_prices.count_documents({"demo": True}) == 0
    assert "carburantes" in api.get("/analytics/overview").json()["available"]


def test_same_day_twice_keeps_the_last_price(api, mongo, admin, ministry):
    run_etl(api, admin, "carburantes")
    cheaper = [station("1001", "JACA", "42,571833", "-0,549167", "02", diesel="1,399")]
    ministry[1].extend([httpx.Response(200, json=reply(cheaper)), httpx.Response(200, json=reply(CATALUNYA))])
    assert run_etl(api, admin, "carburantes")["status"] == "ok"
    assert mongo.fuel_prices.count_documents({"station_id": "1001"}) == 1
    assert mongo.fuel_prices.find_one({"station_id": "1001"})["diesel"] == 1.399


def test_each_day_is_kept_and_old_days_are_forgotten(api, mongo, admin, ministry):
    old = (today() - timedelta(days=60)).isoformat()
    mongo.fuel_prices.insert_one({"station_id": "1001", "date": old, "diesel": 1.3})
    mongo.fuel_prices.insert_one({"station_id": "1001", "date": "2026-12-19", "diesel": 1.47})
    run_etl(api, admin, "carburantes")
    assert sorted(d["date"] for d in mongo.fuel_prices.find({"station_id": "1001"})) == ["2026-12-19", "2026-12-20"]


def test_an_empty_list_uses_yesterday_from_the_history(api, mongo, admin, ministry):
    ministry[1].extend([httpx.Response(200, json=reply([])),
                        httpx.Response(200, json=reply(ARAGON, "19/12/2026 0:00:00")),
                        httpx.Response(200, json=reply([])),
                        httpx.Response(200, json=reply(CATALUNYA, "19/12/2026 0:00:00"))])
    run = run_etl(api, admin, "carburantes")
    assert (run["status"], run["saved"]) == ("ok", 3)
    paths = [c.url.path for c in ministry[0]]
    assert "/EstacionesTerrestresHist/FiltroCCAA/" in paths[1] and paths[1].endswith("/02")
    assert {d["date"] for d in mongo.fuel_prices.find()} == {"2026-12-19"}
    assert mongo.fuel_prices.find_one()["measured_at"] == datetime(2026, 12, 18, 23, 0, tzinfo=UTC)  # 0:00 en Madrid


def test_odd_values_are_empty_or_skipped():
    docs = {d["station_id"]: d for d in transform(reply([
        station("1", "Jaca", "42,57", "-0,55", "02", diesel="9,999", gas95="abc"),  # sin ningun precio creible
        station("2", "Jaca", "", "-0,55", "02"),  # sin coordenadas
        station("3", "Madrid", "40,41", "-3,70", "02"),  # fuera de la zona
        station("4", "Jaca", "42,57", "-0,55", "02", diesel="1,45", gas95="0,10"),
        {**station("5", "Jaca", "42,57", "-0,55", "02"), "IDEESS": ""}]))}
    assert list(docs) == ["4"]
    assert (docs["4"]["diesel"], docs["4"]["gas95"]) == (1.45, None)


def test_the_date_comes_from_the_list_or_today():
    assert transform(reply(ARAGON, "02/01/2027 08:00:00"))[0]["date"] == "2027-01-02"
    assert transform(reply(ARAGON, None))[0]["date"] == today().isoformat()
    assert carburantes._day("mañana", date(2026, 12, 20)) == "2026-12-20"


def test_runs_every_six_hours():
    assert carburantes.SOURCE.minutes == 360


@pytest.mark.parametrize("bad", [
    [httpx.Response(503, text="<html>Service Unavailable</html>")] * 2,
    [httpx.Response(200, text="<html>")],
    [httpx.Response(200, json={"ResultadoConsulta": "ERROR", "ListaEESSPrecio": []})],
    [httpx.Response(200, json=reply([]))] * 4,  # vacia hoy y tambien en el historico
    [httpx.ConnectError("sin red"), httpx.ConnectError("sin red")]])
def test_a_failure_keeps_the_previous_prices(api, mongo, admin, ministry, bad):
    run_etl(api, admin, "carburantes")
    ministry[1].extend(bad)
    last = run_etl(api, admin, "carburantes")
    assert last["status"] == "error" and last["error"]
    assert mongo.fuel_prices.count_documents({}) == 3
    health = api.get("/health").json()["sources"]["carburantes"]
    assert health["status"] == "error" and health["last_success"]
    assert api.get("/etl/carburantes/history", headers=bearer(admin)).json()["total"] == 2
