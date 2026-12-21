from datetime import UTC, datetime

import pytest
from conftest import bearer
from test_analytics import day, status, weather

from app.route import along, choose_stop, estimate, project


def station(id, km=50, price=1.5, detour=0):
    return {"id": id, "km": km, "price": price, "detour_km": detour}


def price(id, lat, lon, diesel, offset=0):
    return {"station_id": id, "date": day(offset), "brand": id, "town": id, "region": "aragon", "diesel": diesel,
            "gas95": None, "gas98": None, "location": {"type": "Point", "coordinates": [lon, lat]},
            "updated_at": datetime.now(UTC)}


def test_no_stop_if_there_is_enough_to_go_and_come_back():
    # 200 km a 5 l/100 = 10 l; quedan 25 y la reserva son 5.
    assert choose_stop(100, [station("a")], 5, 50, 0.5)["status"] == "not_needed"


def test_stop_buys_what_is_missing_and_keeps_the_reserve():
    r = choose_stop(200, [station("a", km=50, price=1.5)], 5, 50, 0.3)  # viaje 20 l + reserva 5 - quedan 15
    assert r["status"] == "stop" and r["options"][0]["litres"] == 10 and r["options"][0]["pay_eur"] == 15
    assert r["options"][0]["covers_return"] is True


def test_plan_works_with_only_the_weather(api, mongo):
    mongo.weather_daily.insert_many([{"resort_id": r, "date": day(1), "kind": "forecast", "snow_depth_cm": 60,
                                      "snowfall_cm": 0, "wind_max_kmh": 10} for r in ("cerler", "masella")])
    r = api.get(f"/analytics/plan?origin=zaragoza&from={day(1)}&to={day(1)}&priority=price").json()
    assert r["open_known"] is False and r["price_from"] == "distance" and r["demo"] is False
    assert [i["resort"]["id"] for i in r["items"]] == ["cerler", "masella"]  # Cerler esta mas cerca
    assert r["items"][0]["trip"]["per_person_eur"] is None
    assert api.get("/analytics/overview").json()["available"] == ["meteo"]


def test_never_suggests_stopping_for_one_litre():
    r = choose_stop(200, [station("a")], 5, 50, 0.48)  # solo falta 1 litro
    assert r["options"][0]["litres"] == 5


def test_a_long_detour_is_not_worth_a_few_cents():
    r = choose_stop(200, [station("lejos", price=1.49, detour=40), station("cerca", price=1.50)], 6, 50, 0.4)
    assert [o["id"] for o in r["options"]] == ["cerca", "lejos"]


def test_only_stations_within_reach():
    r = choose_stop(200, [station("cerca", km=50, price=1.7), station("inalcanzable", km=180, price=1.2)], 10, 50, 0.3)
    assert [o["id"] for o in r["options"]] == ["cerca"]


def test_almost_empty_stops_at_the_first_one_or_says_there_is_none():
    r = choose_stop(200, [station("b", km=40, price=1.2), station("a", km=10, price=1.9)], 5, 50, 0.08)
    assert r["status"] == "urgent" and r["options"][0]["id"] == "a"
    assert choose_stop(200, [station("b", km=150)], 5, 50, 0.05)["status"] == "no_station"


def test_small_tank_says_it_does_not_cover_the_return():
    r = choose_stop(250, [station("a", km=50)], 10, 40, 0.5)  # 50 l de viaje no caben en 40
    assert r["options"][0]["covers_return"] is False and r["options"][0]["litres"] <= 40


def test_project_follows_the_shape_of_the_route():
    points = [(42.0, 0.0), (42.0, 1.0), (43.0, 1.0)]
    offset, at = project(points, 42.0, 0.5)
    assert offset == pytest.approx(0, abs=0.1) and at == pytest.approx(0.21, abs=0.02)
    assert project(points, 42.5, 1.0)[1] == pytest.approx(0.71, abs=0.02)
    route = estimate((41.62, 0.62), (42.59, 0.54))
    assert along(route, [{"id": "barcelona", "lat": 41.39, "lon": 2.17}]) == []


def test_route_endpoint(api, mongo):
    mongo.fuel_prices.insert_many([price("barata", 42.0, 0.59, 1.4), price("cara", 41.9, 0.60, 1.7),
                                   price("lejos", 41.39, 2.17, 1.0), price("ayer", 42.0, 0.59, 0.5, offset=-1)])
    mongo.resort_status.insert_one(status())
    body = {"resort_id": "cerler", "city": "lleida", "level_pct": 25, "people": 2}
    r = api.post("/analytics/route", json=body).json()
    assert r["route"]["estimated"] is True and r["stop"]["status"] == "stop"
    assert [o["id"] for o in r["stop"]["options"]] == ["barata", "cara"]
    assert {s["id"] for s in r["stations"]} == {"barata", "cara"}  # la de Barcelona no esta en el camino
    assert {"km", "detour_km", "price", "brand", "town", "lat", "lon"} <= set(r["stations"][0])
    assert r["trip"]["per_person_eur"] == pytest.approx(r["trip"]["total_eur"] / 2, abs=0.01)
    assert r["arrival"]["slopes"]["slopes_open_pct"] == 60


def test_position_is_not_stored_nor_logged(api, mongo, capfd):
    body = {"resort_id": "cerler", "position": {"lat": 41.6543, "lon": 0.6543}}
    assert api.post("/analytics/route", json=body).status_code == 200
    assert "0.6543" not in "".join(capfd.readouterr())
    assert "0.6543" not in str([list(mongo[n].find()) for n in mongo.list_collection_names()])


@pytest.mark.parametrize("origin", [{}, {"city": "lleida", "position": {"lat": 41, "lon": 0}},
                                    {"position": {"lat": 10, "lon": 100}}, {"position": {"lat": 200, "lon": 0}}])
def test_route_rejects_bad_origins(api, origin):
    assert api.post("/analytics/route", json={"resort_id": "cerler", **origin}).status_code == 400


def test_route_without_prices_still_works(api):
    r = api.post("/analytics/route", json={"resort_id": "grandvalira", "city": "lleida", "level_pct": 10}).json()
    assert r["stop"]["status"] == "no_station" and r["trip"]["total_eur"] is None
    assert r["missing"] == ["carburantes"] and "Andorra" in r["notes"][0]


def test_fuel_on_the_way_and_history(api, mongo):
    mongo.fuel_prices.insert_many([price("a", 42.0, 0.59, 1.4), price("b", 41.9, 0.6, 1.6), price("a", 42.0, 0.59, 1.3, -1)])
    r = api.get("/analytics/fuel/on-the-way?resort_id=cerler&origin=lleida").json()
    assert r["cheapest"] == "a" and r["avg_price"] == 1.5 and [s["id"] for s in r["stations"]] == ["b", "a"]
    assert [h["avg"] for h in r["history"]] == [1.3, 1.5]
    assert [s["id"] for s in api.get("/analytics/fuel/stations").json()["items"]] == ["a"]


def test_plan_ranks_excludes_closed_and_follows_the_priority(api, mongo):
    mongo.resort_status.insert_many([status(pct=80), status(is_open=False, resort="espot"), status(pct=30, resort="la-molina"),
                                     status(resort="masella")])
    mongo.weather_daily.insert_many([weather(i, depth=d, kind="forecast", resort=r) for i in (0, 1)
                                     for r, d in (("cerler", 90), ("espot", 200), ("la-molina", 20))])
    url = f"/analytics/plan?from={day(1)}&to={day(1)}&priority="
    r = api.get(url + "snow").json()
    assert [i["resort"]["id"] for i in r["items"]] == ["cerler", "la-molina"]
    assert r["items"][0]["date"] == day(1) and "price" not in r["items"][0]["missing"]
    reasons = {e["resort"]["id"]: e["reason"] for e in r["excluded"]}
    assert reasons["espot"] == "Está cerrada" and "previsión" in reasons["masella"]
    assert "No informa" in reasons["grandvalira"]
    mongo.crowds.insert_many([{"resort_id": rid, "date": day(-i), "level": level, "updated_at": datetime.now(UTC)}
                              for i in range(1, 15) for rid, level in (("cerler", 3), ("la-molina", 1))])
    assert api.get(url + "calm").json()["items"][0]["resort"]["id"] == "la-molina"
    assert api.get(f"/analytics/plan?from={day(-1)}").status_code == 400


def test_car_is_saved_in_the_account(api, user):
    me, auth = f"/users/{user['user_id']}", bearer(user)
    assert api.get(me, headers=auth).json()["car"] is None
    car = {"city": "girona", "fuel": "gas95", "consumption": 7.2, "tank": 45, "people": 4}
    assert api.put(me, headers=auth, json={"car": car}).json()["car"] == car
    assert api.put(me, headers=auth, json={"car": {**car, "tank": 5}}).status_code == 400
