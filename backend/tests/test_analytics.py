from datetime import UTC, datetime, timedelta

import pytest
from conftest import bearer

from app.analytics import today
from app.config import get_settings
from app.scoring import day_score, pearson, traffic_light


def day(offset):
    return (today() + timedelta(days=offset)).isoformat()


def weather(offset, depth=80, snow=0.0, wind=20, kind="observed", resort="cerler"):
    return {"resort_id": resort, "date": day(offset), "kind": kind, "snow_depth_cm": depth, "snowfall_cm": snow,
            "temp_min_c": -8, "temp_max_c": -1, "wind_max_kmh": wind, "updated_at": datetime.now(UTC)}


def status(offset=0, pct=60.0, is_open=True, resort="cerler"):
    return {"resort_id": resort, "measured_at": datetime.now(UTC) + timedelta(days=offset), "is_open": is_open,
            "slopes_open": round(pct), "slopes_total": 100, "slopes_open_pct": pct, "lifts_open": 5, "lifts_total": 10}


def test_conditions_combine_the_three_sources(api, mongo, user):
    mongo.resort_status.insert_one(status())
    mongo.weather_daily.insert_one(weather(0))
    mongo.crowds.insert_one({"resort_id": "cerler", "date": day(0), "level": 1, "updated_at": datetime.now(UTC)})
    r = api.get("/analytics/resorts/cerler/conditions", headers=bearer(user)).json()
    assert r["light"]["color"] == "green" and r["missing"] == [] and r["crowd_level"] == 1
    assert r["slopes"]["slopes_open_pct"] == 60 and r["weather"]["snow_depth_cm"] == 80
    assert r["demo"] is False


def test_conditions_show_km_avalanche_and_credits(api, mongo):
    mongo.resort_status.insert_one({**status(), "slopes_open_km": 12.5, "slopes_total_km": 81, "avalanche_level": 3,
                                    "credits": ["https://www.cerler.com/"]})
    slopes = api.get("/analytics/resorts/cerler/conditions").json()["slopes"]
    assert (slopes["slopes_open_km"], slopes["slopes_total_km"], slopes["avalanche_level"]) == (12.5, 81, 3)
    assert slopes["credits"] == ["https://www.cerler.com/"]


def test_conditions_say_what_is_missing_and_how_old_it_is(api, mongo, user):
    mongo.resort_status.insert_one(status(offset=-3))
    r = api.get("/analytics/resorts/cerler/conditions", headers=bearer(user)).json()
    assert r["missing"] == ["meteo", "afluencia"]
    slopes = r["sources"][0]
    assert slopes["stale"] is True and slopes["age_hours"] == pytest.approx(72, abs=0.2)


def test_best_day_prefers_fresh_snow_and_lists_gaps(api, mongo, user):
    mongo.weather_daily.insert_many([weather(-1, 50), weather(0, 50, kind="forecast"),
                                     weather(1, 50, snow=30, kind="forecast"), weather(2, 50, wind=90, kind="forecast")])
    r = api.get("/analytics/resorts/cerler/best-day?days=4", headers=bearer(user)).json()
    assert r["best"] == day(1) and r["missing_days"] == [day(3)]


def test_snow_vs_slopes_correlates_day_by_day(api, mongo, user):
    for i in range(1, 8):
        mongo.weather_daily.insert_one(weather(-i, depth=100 - 10 * i))
        if i != 7:
            mongo.resort_status.insert_one(status(-i, pct=90 - 10 * i))
    url = f"/analytics/snow-vs-open-slopes?resort_id=cerler&from={day(-7)}&to={day(-1)}"
    r = api.get(url, headers=bearer(user)).json()
    assert len(r["series"]) == 7 and r["paired_days"] == 6
    assert r["correlation"] == 1.0 and r["missing"] == {"meteo": [], "pistas": [day(-7)]}


def test_crowds_vs_snow_uses_the_snow_of_the_day_before(api, mongo, user):
    mongo.weather_daily.insert_one(weather(-3, snow=20))
    mongo.crowds.insert_many([{"resort_id": "cerler", "date": day(-2), "level": 3, "updated_at": datetime.now(UTC)},
                              {"resort_id": "cerler", "date": day(-1), "level": 1, "updated_at": datetime.now(UTC)}])
    r = api.get("/analytics/crowds-vs-snow?region=aragon", headers=bearer(user)).json()
    heavy = r["groups"][2]
    assert heavy["weekday"]["days"] + heavy["weekend"]["days"] == 1
    assert r["missing"]["meteo_days"] == 1


def test_regions_compare_reports_coverage(api, mongo, user):
    mongo.weather_daily.insert_many([weather(-1, depth=40), weather(-1, depth=60, resort="formigal-panticosa")])
    r = api.get(f"/analytics/regions/compare?from={day(-1)}&to={day(-1)}", headers=bearer(user)).json()
    aragon, _, andorra = r["regions"]
    assert aragon["avg_snow_depth_cm"] == 50 and aragon["coverage_pct"]["meteo"] == 67
    assert andorra["avg_snow_depth_cm"] is None


def test_trip_cost_math_and_missing_prices(api, mongo, user):
    url = "/analytics/trip-cost?resort_id=cerler&km=100&consumption=5&people=2"
    empty = api.get(url, headers=bearer(user)).json()
    assert empty["total_eur"] is None and empty["missing"] == ["carburantes"]
    near, far = [0.52, 42.60], [2.17, 41.39]
    mongo.fuel_prices.insert_many([
        {"station_id": i, "date": day(0), "brand": i, "town": i, "diesel": p, "gas95": None,
         "location": {"type": "Point", "coordinates": c}, "updated_at": datetime.now(UTC)}
        for i, p, c in (("a", 1.4, near), ("b", 1.6, near), ("lejos", 9.0, far))])
    r = api.get(url + "&origin=lleida", headers=bearer(user)).json()
    assert r["litres"] == 10 and r["avg_price_per_litre"] == 1.5
    assert r["total_eur"] == 15 and r["per_person_eur"] == 7.5


@pytest.mark.parametrize("query", ["from=2026-12-10&to=2026-12-01", "from=ayer", "from=2020-01-01&to=2026-01-01"])
def test_bad_dates_give_400(api, user, query):
    r = api.get(f"/analytics/regions/compare?{query}", headers=bearer(user))
    assert r.status_code == 400 and r.json()["error"]["message"]


def test_second_request_comes_from_the_cache(api, user):
    first, second = (api.get("/analytics/overview?region=andorra", headers=bearer(user)) for _ in range(2))
    assert (first.headers["X-Cache"], second.headers["X-Cache"]) == ("MISS", "HIT")
    assert first.json() == second.json() and first.json()["total"] == 3


def test_analytics_are_public_but_limited(api, monkeypatch):
    assert api.get("/analytics/overview").status_code == 200
    assert api.get("/analytics/regions/compare").status_code == 200
    assert api.get("/users").status_code == 401 and api.get("/admin/usage").status_code == 401
    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 3)
    codes = [api.get("/analytics/overview").status_code for _ in range(8)]
    assert 429 in codes


def test_formulas():
    assert traffic_light({"is_open": True, "slopes_open_pct": 90}, {"wind_max_kmh": 85})["color"] == "red"
    assert traffic_light({"is_open": None}, None)["color"] == "unknown"
    assert day_score(100, 30, 10, "low")["score"] == 100
    assert day_score(None, None, None, "low")["score"] is None
    assert day_score(100, None, 10, "low") ["missing"] == ["fresh_snow"]
    assert pearson([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) == -1
    assert pearson([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]) is None
