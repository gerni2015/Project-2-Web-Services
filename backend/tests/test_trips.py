from datetime import UTC, datetime

import pytest
from conftest import bearer
from test_analytics import day, status, weather

from bson import ObjectId

from app.route import along, choose_stop, estimate, project


def station(id, km=50, price=1.5, detour=0):
    return {"id": id, "km": km, "price": price, "detour_km": detour}


def price(id, lat, lon, diesel, offset=0):
    return {"station_id": id, "date": day(offset), "brand": id, "town": id, "region": "aragon", "diesel": diesel,
            "gas95": None, "gas98": None, "location": {"type": "Point", "coordinates": [lon, lat]},
            "updated_at": datetime.now(UTC)}


def charger(id, lat, lon, kw):
    return {"site_id": id, "name": id, "address": "Calle Mayor, 1", "town": id, "province": "Huesca", "region": "aragon",
            "operator": "Endesa X", "max_kw": kw, "points": 2, "connectors": ["CCS", "Tipo 2"], "hours": "24 h",
            "location": {"type": "Point", "coordinates": [lon, lat]}, "last_updated": None, "updated_at": datetime.now(UTC)}


def plug(id, kw, detour=0):
    return {"id": id, "km": 50, "max_kw": kw, "detour_km": detour}


def test_fuel_stop_is_the_cheapest_with_a_short_detour():
    stations = [station("lejos", price=1.30, detour=12), station("cara", price=1.6), station("barata", price=1.45, detour=4),
                station("igual", price=1.45, detour=2)]
    r = choose_stop(stations, "diesel")
    assert r["status"] == "stop" and [o["id"] for o in r["options"]] == ["igual", "barata", "cara"]


def test_with_every_station_far_away_the_least_detour_wins():
    r = choose_stop([station("a", price=1.3, detour=20), station("b", price=1.6, detour=8)], "gas95")
    assert [o["id"] for o in r["options"]] == ["b", "a"]


def test_electric_stop_is_the_fast_charger_with_the_least_detour():
    r = choose_stop([plug("lento", 22), plug("rapido", 150, detour=4), plug("justo", 50, detour=2)], "electric")
    assert [o["id"] for o in r["options"]] == ["justo", "rapido"]


def test_without_fast_chargers_the_most_powerful_wins():
    r = choose_stop([plug("a", 7), plug("b", 22, detour=6), plug("c", None)], "electric")
    assert [o["id"] for o in r["options"]] == ["b", "a", "c"]


def test_nothing_on_the_way_says_so():
    assert choose_stop([], "electric") == {"status": "no_station", "options": []}


def test_plan_works_with_only_the_weather(api, mongo):
    mongo.weather_daily.insert_many([{"resort_id": r, "date": day(1), "kind": "forecast", "snow_depth_cm": 60,
                                      "snowfall_cm": 0, "wind_max_kmh": 10} for r in ("cerler", "masella")])
    r = api.get(f"/analytics/plan?origin=zaragoza&from={day(1)}&to={day(1)}&priority=near").json()
    assert r["open_known"] is False and r["demo"] is False
    assert [i["resort"]["id"] for i in r["items"]] == ["cerler", "masella"]  # Cerler esta mas cerca
    assert set(r["items"][0]["trip"]) == {"km", "minutes", "estimated"}
    assert r["items"][0]["parts"]["near"] > r["items"][1]["parts"]["near"]
    assert api.get("/analytics/overview").json()["available"] == ["meteo"]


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
    r = api.post("/analytics/route", json={"resort_id": "cerler", "city": "lleida"}).json()
    assert r["route"]["estimated"] is True and r["stop"]["status"] == "stop" and r["fuel"] == "diesel"
    assert [o["id"] for o in r["stop"]["options"]][0] == "barata"
    assert not {"trip", "litres"} & set(r) and "pay_eur" not in r["stop"]["options"][0]
    assert {s["id"] for s in r["stations"]} == {"barata", "cara"}  # la de Barcelona no esta en el camino
    assert {"km", "detour_km", "price", "brand", "town", "lat", "lon"} <= set(r["stations"][0])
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
    r = api.post("/analytics/route", json={"resort_id": "grandvalira", "city": "lleida"}).json()
    assert r["stop"]["status"] == "no_station"
    assert r["missing"] == ["carburantes"] and "Andorra" in r["notes"][0]
    r = api.post("/analytics/route", json={"resort_id": "grandvalira", "city": "lleida", "fuel": "electric"}).json()
    assert r["stop"]["status"] == "no_station" and r["missing"] == ["recarga"]


def test_electric_route_shows_the_chargers_on_the_way(api, mongo):
    mongo.charging_points.insert_many([charger("lento", 42.0, 0.59, 22), charger("rapido", 41.9, 0.60, 150),
                                       charger("barcelona", 41.39, 2.17, 300)])
    r = api.post("/analytics/route", json={"resort_id": "cerler", "city": "lleida", "fuel": "electric"}).json()
    assert {s["id"] for s in r["stations"]} == {"lento", "rapido"} and r["stop"]["options"][0]["id"] == "rapido"
    assert {"km", "detour_km", "max_kw", "connectors", "operator", "town", "lat", "lon"} <= set(r["stations"][0])
    assert r["missing"] == [] and r["sources"][0]["source"] == "recarga"
    assert api.post("/analytics/route", json={"resort_id": "cerler", "city": "lleida", "tank": 50}).status_code == 400


def test_chargers_for_the_map_most_powerful_first(api, mongo):
    mongo.charging_points.insert_many([charger("a", 42.5, 0.5, 22), charger("b", 42.4, 1.0, 150),
                                       charger("barcelona", 41.39, 2.17, 300)])
    r = api.get("/analytics/chargers").json()
    assert [c["id"] for c in r["items"]] == ["b", "a"] and r["total"] == 2
    assert [c["id"] for c in api.get("/analytics/chargers?min_kw=50").json()["items"]] == ["b"]


def test_fuel_on_the_way_and_history(api, mongo):
    mongo.fuel_prices.insert_many([price("a", 42.0, 0.59, 1.4), price("b", 41.9, 0.6, 1.6), price("a", 42.0, 0.59, 1.3, -1)])
    r = api.get("/analytics/fuel/on-the-way?resort_id=cerler&origin=lleida").json()
    assert r["cheapest"] == "a" and r["avg_price"] == 1.5 and [s["id"] for s in r["stations"]] == ["b", "a"]
    assert [h["avg"] for h in r["history"]] == [1.3, 1.5]
    assert [s["id"] for s in api.get("/analytics/fuel/stations").json()["items"]] == ["a"]
    mongo.charging_points.insert_many([charger("c", 42.0, 0.59, 50)])
    r = api.get("/analytics/fuel/on-the-way?resort_id=cerler&origin=lleida&fuel=electric").json()
    assert [s["id"] for s in r["stations"]] == ["c"] and r["recommended"] == "c" and r["history"] == []


def test_plan_ranks_excludes_closed_and_follows_the_priority(api, mongo):
    mongo.resort_status.insert_many([status(pct=80), status(is_open=False, resort="espot"), status(pct=30, resort="la-molina"),
                                     status(resort="masella")])
    mongo.weather_daily.insert_many([weather(i, depth=d, kind="forecast", resort=r) for i in (0, 1)
                                     for r, d in (("cerler", 90), ("espot", 200), ("la-molina", 20))])
    url = f"/analytics/plan?from={day(1)}&to={day(1)}&priority="
    r = api.get(url + "snow").json()
    assert [i["resort"]["id"] for i in r["items"]] == ["cerler", "la-molina"]
    assert r["items"][0]["date"] == day(1) and "near" not in r["items"][0]["missing"]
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
    car = {"city": "girona", "fuel": "electric"}
    assert api.put(me, headers=auth, json={"car": car}).json()["car"] == car
    assert api.put(me, headers=auth, json={"car": {**car, "people": 4}}).status_code == 400


def test_a_car_saved_with_the_old_fields_still_reads(api, mongo, user):
    old = {"city": "girona", "fuel": "gas95", "consumption": 7.2, "tank": 45, "people": 4}
    mongo.users.update_one({"_id": ObjectId(user["user_id"])}, {"$set": {"car": old}})
    assert api.get(f"/users/{user['user_id']}", headers=bearer(user)).json()["car"] == {"city": "girona", "fuel": "gas95"}
