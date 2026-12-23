"""Tests for the forecast card's data and starting score (0.2).

All places, people and weather are made up. No real network: Open-Meteo
answers come from aioclient_mock, and the history download from a fake.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
import json
import logging
import math
import re
from typing import Any
from unittest.mock import patch
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.core import HomeAssistant
from homeassistant.util.unit_conversion import PressureConverter

from custom_components.migraine_barometer import climate_history
from custom_components.migraine_barometer.climate_history import (
    STATUS_READY,
    daily_means,
)
from custom_components.migraine_barometer.export import COLUMNS, to_csv
from custom_components.migraine_barometer.forecast_card import (
    AIR_MIN_DAYS,
    PRESSURE_DIGITS,
    Inputs,
    Units,
    build_days,
    pressure_text,
    similar_days_text,
    LABEL_TEXT,
    WEIGHTS,
    Climate,
    air_points,
    day_stats,
    index_of,
    label_for,
    pressure_fractions,
    ramp,
    rank,
    season,
)
from custom_components.migraine_barometer.windows import moves_by_day
from custom_components.migraine_barometer.open_meteo import (
    API_URL,
    ARCHIVE_API_URL,
    FORECAST_DAYS,
    OPTIONAL_HOURLY_VARIABLES,
    PAST_DAYS,
    parse_response,
    OpenMeteoClient,
    OpenMeteoError,
)
from custom_components.migraine_barometer.windows import Series

from .conftest import (
    FAKE_LATITUDE,
    FAKE_LONGITUDE,
    NOW,
    open_meteo_payload,
    person,
    setup_place,
)
from .test_log import ALEX, ATTACK, act

pytestmark = pytest.mark.usefixtures("mock_open_meteo")

JORDAN = "person.jordan"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}  # made up, far away
FORBIDDEN = ("45.12", "7.99", "-33.46", "151.23", "latitude", "longitude")


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def falling_payload(slope: float = -0.5, now: datetime = NOW) -> dict[str, Any]:
    """Like open_meteo_payload, but 96 hours ahead and with pressure
    changing by slope hPa an hour (so each day's mean moves 24 * slope)."""
    payload = open_meteo_payload(now)
    hours = range(-48, 96)
    start = int(now.timestamp())
    for key, values in payload["hourly"].items():
        if key == "time":
            payload["hourly"][key] = [start + h * 3600 for h in hours]
        elif key == "pressure_msl":
            payload["hourly"][key] = [1010.0 + slope * h for h in hours]
        else:
            payload["hourly"][key] = [values[-1] for _ in hours]
    return payload


def long_air_quality_payload(now: datetime = NOW) -> dict[str, Any]:
    """Like the conftest air-quality answer, but 3 days back and 4 ahead,
    as the request now asks."""
    from .conftest import air_quality_payload

    payload = air_quality_payload(now)
    hours = range(-72, 96)
    start = int(now.timestamp())
    for key in payload["hourly"]:
        payload["hourly"][key] = (
            [start + h * 3600 for h in hours]
            if key == "time"
            else [payload["hourly"][key][-1] for _ in hours]
        )
    return payload


async def place(hass: HomeAssistant, aioclient_mock=None, payload=None):
    await hass.config.async_set_time_zone("UTC")
    if aioclient_mock is not None and payload is not None:
        aioclient_mock.clear_requests()
        aioclient_mock.get(API_URL, json=payload)
        from custom_components.migraine_barometer.open_meteo import AIR_QUALITY_API_URL

        from .conftest import air_quality_payload

        aioclient_mock.get(AIR_QUALITY_API_URL, json=long_air_quality_payload())
    hass.states.async_set(ALEX, "home")
    hass.states.async_set(JORDAN, "home")
    return await setup_place(
        hass,
        people=[
            person("Alex", person_entity=ALEX),
            person("Jordan", person_entity=JORDAN),
        ],
    )


async def forecast(hass_ws_client, hass: HomeAssistant, entity_id: str = ATTACK, client=None):
    client = client or await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "migraine_barometer/forecast", "entity_id": entity_id})
    reply = await client.receive_json()
    assert reply["success"], reply
    return reply["result"]


class LogCatcher(logging.Handler):
    """Collects log records (caplog is off when pytest runs with -p no:logging)."""

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    @property
    def text(self) -> str:
        """Messages from this integration (Home Assistant's own test setup
        logs the test home's made-up location)."""
        return "\n".join(
            r.getMessage() for r in self.records if "migraine_barometer" in r.name
        )


@pytest.fixture
def logs():
    catcher = LogCatcher()
    root = logging.getLogger()
    old = root.level
    root.addHandler(catcher)
    root.setLevel(logging.DEBUG)
    yield catcher
    root.removeHandler(catcher)
    root.setLevel(old)


def failing_weather(aioclient_mock) -> None:
    """Make the weather service fail from now on (air quality still works)."""
    from custom_components.migraine_barometer.open_meteo import AIR_QUALITY_API_URL

    from .conftest import air_quality_payload

    aioclient_mock.clear_requests()
    aioclient_mock.get(API_URL, status=503)
    aioclient_mock.get(AIR_QUALITY_API_URL, json=air_quality_payload())


def assert_private(data: Any) -> None:
    text = json.dumps(data)
    for forbidden in FORBIDDEN:
        assert forbidden not in text, forbidden


# --- pure rules --------------------------------------------------------------


def test_ramps() -> None:
    assert ramp(80.0, 80.0, 99.0) == 0.0
    assert ramp(89.5, 80.0, 99.0) == pytest.approx(0.5)
    assert ramp(120.0, 80.0, 99.0) == 1.0
    assert ramp(5.0, 10.0, 0.0) == pytest.approx(0.5)  # colder is lower
    assert ramp(3.0, 2.0, 2.0) == 1.0 and ramp(1.0, 2.0, 2.0) == 0.0


def test_weights_add_up_to_ten() -> None:
    assert sum(WEIGHTS.values()) == pytest.approx(10.0)
    assert WEIGHTS["winter_cold"] == 0.0
    every = {group: 1.0 for group in WEIGHTS}
    assert index_of(every, None) == pytest.approx(10.0)
    # Never above 10, whatever the multipliers.
    assert index_of(every, {group: 1.5 for group in WEIGHTS}) == 10.0


def test_pressure_signs() -> None:
    # Without past weather: the rough fixed steps.
    fixed = pressure_fractions(3.0, 5.0, 8.5, 25.0, None)
    assert fixed["fall_3h"] == pytest.approx(0.5)  # 2 to 4 hPa
    assert fixed["fall_6h"] == pytest.approx(0.5)  # 3 to 7 hPa
    assert fixed["daily_fall"] == pytest.approx(0.5)  # 5 to 12 hPa
    assert fixed["rise_24h"] == pytest.approx(0.5)  # 20 to 30 hPa
    # Ranked against the place when it has past weather.
    here = Climate(fall_6h=(2.0, 6.0), daily_fall=(3.0, 9.0), rise_24h=(5.0, 10.0))
    found = pressure_fractions(1.0, 4.0, 6.0, 25.0, here)
    assert found["fall_6h"] == pytest.approx(0.5)
    assert found["daily_fall"] == pytest.approx(0.5)
    assert found["fall_3h"] == 0.0  # always 2 to 4 hPa
    assert found["rise_24h"] == 1.0
    # A rise counts only from about 20 hPa, however unusual here.
    assert pressure_fractions(None, None, None, 19.9, here)["rise_24h"] == 0.0
    # A rise isn't a fall.
    assert pressure_fractions(-3.0, -5.0, -8.0, None, here) == {
        "fall_3h": 0.0,
        "fall_6h": 0.0,
        "daily_fall": 0.0,
        "rise_24h": None,
    }


def test_labels_and_text() -> None:
    assert [label_for(n) for n in (0, 1.99, 2, 3.99, 4, 10)] == [
        "typical",
        "typical",
        "notable",
        "notable",
        "very_notable",
        "very_notable",
    ]
    assert LABEL_TEXT["typical"] == "Typical"


def test_moves_by_day() -> None:
    zone = ZoneInfo("UTC")
    start = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    # Flat, then 1 hPa an hour down from 06:00 to 12:00 on 2 January,
    # then 1 hPa an hour up for 30 hours.
    points = []
    value = 1010.0
    for h in range(96):
        if 30 <= h < 36:
            value -= 1.0
        elif 36 <= h < 66:
            value += 1.0
        points.append((start + h * 3600, value))
    found = moves_by_day(points, zone)
    assert found[date(2026, 1, 2)] == (3.0, 6.0, 6.0)
    fall3, fall6, rise = found[date(2026, 1, 3)]
    assert rise == 24.0 and fall6 == 0.0  # only rising or flat
    # The first day has no 24 h windows: not enough to say.
    assert found[date(2026, 1, 1)][2] is None


def test_seasons_follow_the_hemisphere() -> None:
    assert season(date(2026, 1, 15), 45.0) == "winter"
    assert season(date(2026, 1, 15), -33.0) == "summer"
    assert season(date(2026, 7, 15), -33.0) == "winter"
    assert season(date(2026, 4, 15), -33.0) is None


def hourly(day: date, zone: ZoneInfo, hours: int = 26, skip: set[int] | None = None):
    start = datetime(day.year, day.month, day.day, tzinfo=zone).astimezone(UTC)
    points = []
    for h in range(-2, hours):
        when = start + timedelta(hours=h)
        value = None if skip and h in skip else 1000.0 + h
        points.append((when.timestamp(), value))
    return Series(points=tuple(points), interpolate=True)


def test_day_stats_on_dst_days() -> None:
    zone = ZoneInfo("Europe/London")
    short = date(2026, 3, 29)  # 23 hours
    stats = day_stats(hourly(short, zone), short, zone)
    assert stats is not None and stats.low == 1000.0 and stats.high == 1022.0
    long = date(2026, 10, 25)  # 25 hours
    stats = day_stats(hourly(long, zone), long, zone)
    assert stats is not None and stats.high == 1024.0


def test_day_stats_needs_most_hours() -> None:
    zone = ZoneInfo("UTC")
    day = date(2026, 3, 1)
    # 7 hours missing of 24: fewer than 75 % left.
    assert day_stats(hourly(day, zone, skip=set(range(7))), day, zone) is None
    # 6 missing: 18 of 24 is enough.
    assert day_stats(hourly(day, zone, skip=set(range(6))), day, zone) is not None
    # A day the data doesn't reach (partial forecast).
    later = day + timedelta(days=2)
    assert day_stats(hourly(day, zone), later, zone) is None


def test_air_rule() -> None:
    usual = sorted(float(v) for v in range(100))  # ranks: value / 100
    climate = Climate(no2=usual, ozone=usual)
    # Ozone: the mean rank of the two days before, 0.80 to 0.99.
    result = air_points((95.0, 86.0), 10.0, climate)  # (0.955 + 0.865) / 2
    assert result.fraction == pytest.approx((0.91 - 0.80) / 0.19)
    assert not air_points((75.0, 80.0), 10.0, climate).point
    # NO2: the day before only; the higher of the two ranks counts.
    assert air_points((10.0, 10.0), 92.0, climate).point
    assert air_points((99.5, 99.5), 92.0, climate).fraction == 1.0
    # Missing data: a point still counts, but 0 needs both known.
    assert air_points((None, 10.0), 92.0, climate).point
    result = air_points((None, 10.0), 10.0, climate)
    assert not result.compared
    # Too few days to compare with.
    short = Climate(no2=usual[: AIR_MIN_DAYS - 1])
    assert not air_points((99.0, 99.0), 10.0, short).compared
    assert rank(50.0, usual) == pytest.approx(0.505)


def test_daily_means_need_18_hours() -> None:
    day = datetime(2026, 1, 1, tzinfo=UTC).timestamp()
    points = [(day + h * 3600, 10.0 if h < 18 else None) for h in range(24)]
    points += [(day + 86400 + h * 3600, 5.0 if h < 17 else None) for h in range(24)]
    assert daily_means(points) == {"2026-01-01": 10.0, "2026-01-02": None}


async def test_history_request_sends_only_rounded_location(
    hass: HomeAssistant, aioclient_mock
) -> None:
    aioclient_mock.get(
        ARCHIVE_API_URL,
        json={
            "daily_units": {
                "time": "unixtime",
                "temperature_2m_mean": "°C",
                "pressure_msl_mean": "hPa",
            },
            "daily": {
                "time": [1767225600],
                "temperature_2m_mean": [3.0],
                "pressure_msl_mean": [1015.0],
            },
            "hourly_units": {"time": "unixtime", "pressure_msl": "hPa"},
            "hourly": {"time": [1767225600, 1767229200], "pressure_msl": [1015.0, 1014.5]},
        },
    )
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    client = OpenMeteoClient(async_get_clientsession(hass))
    answer = await client.async_get_history(
        FAKE_LATITUDE, FAKE_LONGITUDE, "2026-01-01", "2026-01-01"
    )
    assert answer["pressure_msl_mean"] == [(1767225600.0, 1015.0)]
    assert answer["pressure_msl"][1] == (1767229200.0, 1014.5)
    _, url, _, _ = aioclient_mock.mock_calls[-1]
    query = {k: v[0] for k, v in parse_qs(url.query_string).items()}
    assert query["latitude"] == "45.12" and query["longitude"] == "7.99"
    assert query["timezone"] == "auto"
    assert query["hourly"] == "pressure_msl"


# --- the websocket reply -----------------------------------------------------


async def test_first_run_without_history(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    result = await forecast(hass_ws_client, hass)
    assert result["scope"] == "person" and result["name"] == "Alex"
    assert result["location"] == "home" and result["stale"] is False
    assert result["units"]["pressure"] == "hPa"
    assert result["stage"] == {
        "stage": "general",
        "attacks": 0,
        "attacks_compared": 0,
        "start_after": 6,
        "target": 24,
        "progress": 0,
        "learning_enabled": True,
        "strength": "subtle",
    }
    assert result["patterns"] is None
    assert result["history"] == {"status": "waiting", "years": 0, "air_quality_years": 0}
    assert [d["date"] for d in result["days"]] == ["2026-03-01", "2026-03-02"] + [
        "2026-03-03"
    ]
    today = result["days"][0]
    # The conftest payload rises 0.5 hPa an hour: no fall, and a 12 hPa
    # rise is too small to count.
    assert today["pressure_change_to_next"] == pytest.approx(12.0)
    score = today["score"]
    assert {g["group"] for g in score["groups"]} == {
        "fall_6h",
        "fall_3h",
        "daily_fall",
        "rise_24h",
    }
    assert all(g["points"] == 0 and not g["relative"] for g in score["groups"])
    assert score["index"] == 0 and score["max"] == 10
    assert score["default_index"] == 0 and score["default_label"] == "typical"
    # No past weather yet: warmth and air quality wait for it. 1 March is
    # spring here, so there's no winter cold.
    assert {g["group"]: g["why"] for g in score["groups_not_compared"]} == {
        "warmth": "no_history",
        "air_quality": "no_history",
    }
    assert score["reasons"] == []
    assert score["label"] == "typical" and score["label_frequency"] is None
    # The conftest payload ends 48 hours ahead, so the last day isn't whole.
    last = result["days"][2]["score"]["groups_not_compared"]
    assert {"group": "pressure", "why": "no_forecast"} in last
    assert result["hourly"][0]["time"] == "2026-03-01T12:00:00+00:00"
    assert_private(result)


async def test_a_big_fall_is_very_notable(
    hass: HomeAssistant, frozen, hass_ws_client, aioclient_mock
) -> None:
    await place(hass, aioclient_mock, falling_payload(-1.0))
    result = await forecast(hass_ws_client, hass)
    assert len(result["days"]) == 3
    assert len(result["hourly"]) == 73  # now to 72 hours ahead
    for day in result["days"]:
        score = day["score"]
        assert day["pressure_change_to_next"] == pytest.approx(-24.0)
        # No past weather: the fixed steps. 6 hPa in 6 h: 3/4 of 3.5;
        # 3 hPa in 3 h: half of 1; 24 hPa to the next day: all of 1.5.
        assert score["index"] == pytest.approx(4.6)
        assert score["label"] == "very_notable" and score["label_text"] == "Very notable"
        kinds = [r["kind"] for r in score["reasons"]]
        assert kinds == ["fall_6h", "daily_fall", "fall_3h"]  # biggest first
        assert all(r["basis"] == ["kimoto_2011", "katsuki_2023", "portt_2026"] for r in score["reasons"])
        assert all(r["relative"] is False for r in score["reasons"])
    tomorrow = result["days"][1]["score"]["reasons"]
    assert tomorrow[0]["text"] == (
        "Air pressure is forecast to fall about 6.0 hPa in 6 hours tomorrow, "
        "large by general standards (no past weather here to compare with)."
    )
    assert tomorrow[0]["points"] == pytest.approx(2.62, abs=0.01)
    assert tomorrow[0]["max_points"] == 3.5
    assert "fall about 24.0 hPa from tomorrow to" in tomorrow[1]["text"]
    assert tomorrow[2]["text"].endswith("in 3 hours tomorrow, a sharp fall.")


async def test_a_small_fall_is_typical(
    hass: HomeAssistant, frozen, hass_ws_client, aioclient_mock
) -> None:
    await place(hass, aioclient_mock, falling_payload(-0.5))
    day = (await forecast(hass_ws_client, hass))["days"][1]
    assert day["score"]["index"] == pytest.approx(1.5)
    assert day["score"]["label"] == "typical"
    assert [r["kind"] for r in day["score"]["reasons"]] == ["daily_fall"]


async def test_place_and_errors(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    result = await forecast(hass_ws_client, hass, "sensor.home_pressure")
    assert result["scope"] == "place" and result["name"] == "Home"
    assert result["stage"]["attacks"] is None
    client = await hass_ws_client(hass)
    hass.states.async_set("sensor.not_ours", "1")
    await client.send_json_auto_id(
        {"type": "migraine_barometer/forecast", "entity_id": "sensor.not_ours"}
    )
    reply = await client.receive_json()
    assert not reply["success"] and reply["error"]["code"] == "not_a_person"


async def test_stage_counts_attacks(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    await act(hass, "start")
    result = await forecast(hass_ws_client, hass)
    # One attack, today: not in the history, so nothing compared yet.
    assert result["stage"]["stage"] == "general"
    assert result["stage"]["attacks"] == 1 and result["stage"]["attacks_compared"] == 0
    jordan = await forecast(hass_ws_client, hass, "binary_sensor.jordan_attack_in_progress")
    assert jordan["stage"]["attacks"] == 0


def reply_for(hass: HomeAssistant, entry) -> dict[str, Any]:
    """Alex's reply, built directly: a websocket connection doesn't survive
    the test clock jumping hours ahead."""
    from custom_components.migraine_barometer.forecast_api import forecast_reply

    alex = next(s for s, sub in entry.subentries.items() if sub.title == "Alex")
    return json.loads(json.dumps(forecast_reply(hass, entry, alex)))


async def test_stale_forecast_shows_nothing(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    entry = await place(hass)
    failing_weather(aioclient_mock)
    for hours in range(1, 8):
        frozen.move_to(NOW + timedelta(hours=hours))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    result = reply_for(hass, entry)
    assert result["stale"] is True
    assert result["days"] == [] and result["hourly"] == []
    reason = result["unavailable_reason"]
    assert reason["code"] == "failing"
    assert reason["cause"] == "Server error (HTTP 503)"


async def test_forecast_within_six_hours_still_shows(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    entry = await place(hass)
    failing_weather(aioclient_mock)
    for hours in range(1, 6):
        frozen.move_to(NOW + timedelta(hours=hours))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    result = reply_for(hass, entry)
    assert result["stale"] is False and result["days"]


async def test_traveller_and_two_people(
    hass: HomeAssistant, frozen, hass_ws_client, logs
) -> None:
    await place(hass)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    alex = await forecast(hass_ws_client, hass)
    assert alex["location"] == "away" and alex["history"] is None
    why = {g["group"]: g["why"] for g in alex["days"][0]["score"]["groups_not_compared"]}
    assert why == {"warmth": "away", "air_quality": "away"}  # spring: no winter cold
    jordan = await forecast(hass_ws_client, hass, "binary_sensor.jordan_attack_in_progress")
    assert jordan["location"] == "home"
    assert_private(alex)
    assert_private(jordan)
    for forbidden in ("45.12", "-33.46", "151.23"):
        assert forbidden not in logs.text


async def test_subscription_pushes_on_new_forecast(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    await place(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "migraine_barometer/subscribe_forecast", "entity_id": ATTACK}
    )
    assert (await client.receive_json())["success"]
    frozen.move_to(NOW + timedelta(hours=1, minutes=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    event = (await client.receive_json())["event"]
    assert event["forecast_time"] == "2026-03-01T13:01:00+00:00"
    assert event["stale"] is False and event["location"] == "home"
    # Leaving home pushes too.
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    event = (await client.receive_json())["event"]
    assert event["location"] == "away"


# --- sunlight in the snapshot ------------------------------------------------


async def test_sunlight_in_snapshot_and_csv(hass: HomeAssistant, frozen) -> None:
    entry = await place(hass)
    await act(hass, "start")
    (item,) = entry.runtime_data.log.entries
    values = item["snapshot"]["values"]
    # 12 of the last 24 hours had 30 minutes of sunshine and 200 W/m².
    assert values["sunshine_24h"] == {"value": 6.0, "unit": "h", "source": "Open-Meteo"}
    assert values["shortwave_radiation_24h"]["value"] == 100.0
    header, row = to_csv([item], {item["person"]: "Alex"}).splitlines()[:2]
    assert (
        "sunshine_24h (h),shortwave_radiation_24h (W/m²),"
        "sunshine_24h source,shortwave_radiation_24h source,"
    ) in header
    assert "6.0,100.0,Open-Meteo,Open-Meteo," in row
    assert "shortwave_radiation_24h source" in COLUMNS


# --- the history download ----------------------------------------------------


class FakeHistory:
    """Made-up past years: 10 of weather, 3 of air quality."""

    def __init__(self, failures: int = 0) -> None:
        self.weather_calls: list[tuple[str, str]] = []
        self.air_calls: list[tuple[str, str]] = []
        self.failures = failures

    async def weather(self, lat: float, lon: float, start: str, end: str):
        if self.failures:
            self.failures -= 1
            raise OpenMeteoError("HTTP 429", "Too many requests (HTTP 429)")
        assert (lat, lon) == (45.12, 7.99)
        self.weather_calls.append((start, end))
        days = _range(start, end)
        stamp = [datetime.combine(d, datetime.min.time(), UTC).timestamp() for d in days]
        temps = [8 + 10 * math.sin((d.timetuple().tm_yday - 100) / 58) for d in days]
        press = [1013 + 7 * math.sin(i * 1.7) for i, _ in enumerate(days)]
        hours = [stamp[0] + h * 3600 for h in range(len(days) * 24)]
        return {
            "temperature_2m_mean": list(zip(stamp, temps, strict=True)),
            "pressure_msl_mean": list(zip(stamp, press, strict=True)),
            "pressure_msl": [
                (t, 1013 + 6 * math.sin(h / 9) + 3 * math.sin(h / 2.3))
                for h, t in enumerate(hours)
            ],
        }

    async def air(self, lat: float, lon: float, start: str, end: str):
        self.air_calls.append((start, end))
        have = len(self.air_calls) <= 3
        hours = []
        first = datetime.combine(date.fromisoformat(start), datetime.min.time(), UTC)
        for h in range(len(_range(start, end)) * 24):
            hours.append((first + timedelta(hours=h)).timestamp())
        value = (lambda i: 20.0 + (i % 240) / 10) if have else (lambda i: None)
        return {
            "nitrogen_dioxide": [(t, value(i)) for i, t in enumerate(hours)],
            "ozone": [(t, value(i)) for i, t in enumerate(hours)],
        }


def _range(start: str, end: str) -> list[date]:
    a, b = date.fromisoformat(start), date.fromisoformat(end)
    return [a + timedelta(days=i) for i in range((b - a).days + 1)]


@pytest.fixture
def fake_history(monkeypatch):
    fake = FakeHistory()
    monkeypatch.setattr(OpenMeteoClient, "async_get_history", lambda self, *a: fake.weather(*a))
    monkeypatch.setattr(
        OpenMeteoClient, "async_get_air_quality_history", lambda self, *a: fake.air(*a)
    )
    monkeypatch.setattr(climate_history, "REQUEST_SPACING", 0)
    monkeypatch.setattr(climate_history, "RETRY_FIRST", 0)
    return fake


@pytest.mark.history
async def test_history_downloads_once(
    hass: HomeAssistant, frozen, hass_ws_client, fake_history, hass_storage, aioclient_mock
) -> None:
    # A flat forecast reaching 96 hours ahead, so each day has a next day.
    entry = await place(hass, aioclient_mock, falling_payload(0.0))
    await hass.async_block_till_done(wait_background_tasks=True)
    history = entry.runtime_data.history
    assert history.status == STATUS_READY
    assert len(fake_history.weather_calls) == 10
    # Air quality stops at the first year the archive doesn't have.
    assert len(fake_history.air_calls) == 4
    assert (history.years, history.air_quality_years) == (10, 3)
    stored = hass_storage[f"migraine_barometer.{entry.entry_id}.history"]["data"]
    assert "45.12" not in json.dumps(stored)

    result = await forecast(hass_ws_client, hass)
    assert result["history"] == {"status": "ready", "years": 10, "air_quality_years": 3}
    # With 3 days back and 4 ahead, every day has its two days before.
    for day in result["days"]:
        compared = {g["group"] for g in day["score"]["groups"]}
        assert compared == {
            "fall_6h",
            "fall_3h",
            "daily_fall",
            "rise_24h",
            "warmth",
            "air_quality",
        }  # spring: no winter cold
        ranked = {g["group"] for g in day["score"]["groups"] if g["relative"]}
        assert ranked == compared - {"fall_3h"}
    score = result["days"][1]["score"]
    freq = score["label_frequency"]
    assert freq["years"] == 3  # air quality was compared: its 3 years
    assert freq["typical"] + freq["notable"] + freq["very_notable"] == pytest.approx(
        1, abs=0.02
    )

    # A restart (reload) reads it from storage: no new requests.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(fake_history.weather_calls) == 10
    assert entry.runtime_data.history.status == STATUS_READY


@pytest.mark.history
async def test_history_retries_after_rate_limit(
    hass: HomeAssistant, frozen, fake_history, logs
) -> None:
    fake_history.failures = 2
    entry = await place(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.history.status == STATUS_READY
    assert len(fake_history.weather_calls) == 10
    warnings = [r for r in logs.records if "past weather" in r.getMessage().lower()]
    assert len(warnings) == 2  # one warning for the outage, one "downloaded"
    assert "HTTP 429" in warnings[0].getMessage()
    # The two refused requests count too.
    assert "10 years, 3 of air quality, in 16 requests" in warnings[1].getMessage()
    assert "45.12" not in logs.text


@pytest.mark.history
async def test_history_is_skipped_with_online_data_off(
    hass: HomeAssistant, frozen, fake_history
) -> None:
    await hass.config.async_set_time_zone("UTC")
    entry = await setup_place(hass, use_online=False)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.history is None
    assert fake_history.weather_calls == []


@pytest.mark.history
async def test_setup_does_not_wait_for_history(hass: HomeAssistant, frozen, monkeypatch) -> None:
    started: list[bool] = []

    async def slow(*_args):
        started.append(True)
        raise OpenMeteoError("down", "Couldn't reach the server")

    monkeypatch.setattr(OpenMeteoClient, "async_get_history", lambda self, *a: slow(*a))
    with patch.object(climate_history, "RETRY_FIRST", 3600):
        entry = await place(hass)
        # Setup finished, and the download (failing) is still going.
        assert entry.runtime_data.history.status in ("downloading", "failing", "waiting")


# --- precision, stage and wording ----------------------------


@pytest.mark.parametrize("unit", sorted(PRESSURE_DIGITS))
def test_no_reason_reads_about_zero(unit: str) -> None:
    """A small fall that scores (a 3 h fall just over 2 hPa) never reads "0"."""
    to_unit = PressureConverter.converter_factory("hPa", unit)
    daily, hourly = PRESSURE_DIGITS[unit]
    assert hourly >= daily
    for fall_hpa in (2.01, 5.5, 10.0, 25.0):
        fall = to_unit(1013.0) - to_unit(1013.0 - fall_hpa)
        text = pressure_text(fall, unit, daily)
        number = float(text.split()[0])
        assert number > 0, text
        assert not re.fullmatch(r"0(\.0*)?", text.split()[0]), text
    # And it still shows a half-hPa step.
    step = to_unit(1013.5) - to_unit(1013.0)
    assert round(step, daily) > 0, unit


def test_every_ha_pressure_unit_has_decimals() -> None:
    assert set(PRESSURE_DIGITS) == {str(u) for u in PressureConverter.VALID_UNITS}


async def test_inhg_reply_keeps_its_precision(
    hass: HomeAssistant, frozen, hass_ws_client, aioclient_mock
) -> None:
    await place(hass, aioclient_mock, falling_payload(-0.5))
    with patch(
        "custom_components.migraine_barometer.forecast_api._unit_of",
        side_effect=lambda hass, entry, key: "inHg" if key == "pressure" else None,
    ):
        result = await forecast(hass_ws_client, hass)
    day = result["days"][0]
    assert result["units"]["pressure"] == "inHg"
    assert day["pressure_change_to_next"] == pytest.approx(-0.35, abs=0.005)
    assert day["score"]["index"] == pytest.approx(1.5)  # worked out on hPa
    (reason,) = day["score"]["reasons"]
    assert "fall about 0.35 inHg from today to tomorrow" in reason["text"]
    assert reason["value"] == -0.35 and reason["unit"] == "inHg"
    assert result["hourly"][1]["pressure"] == pytest.approx(29.811, abs=0.0005)  # 1009.5 hPa


def test_rank_in_plain_words() -> None:
    assert similar_days_text(0.953) == "higher than about 95 of 100 days at this time of year here"
    assert similar_days_text(1.0) == "higher than almost every day at this time of year here"


# --- whole days in every time zone, and no label without pressure ------------


def gmt_payload(now: datetime, forecast_days: int) -> dict[str, Any]:
    """Shaped like a real answer: whole GMT days, 2 back and forecast_days
    ahead (today counts as one), pressure falling 0.25 hPa an hour."""
    payload = open_meteo_payload(now)
    first = datetime.combine(now.astimezone(UTC).date(), datetime.min.time(), UTC)
    first -= timedelta(days=PAST_DAYS)
    hours = range((PAST_DAYS + forecast_days) * 24)
    for key, values in payload["hourly"].items():
        if key == "time":
            payload["hourly"][key] = [int((first + timedelta(hours=h)).timestamp()) for h in hours]
        elif key == "pressure_msl":
            payload["hourly"][key] = [1030.0 - 0.25 * h for h in hours]
        else:
            payload["hourly"][key] = [values[-1] for _ in hours]
    return payload


def days_in(zone_name: str, local: datetime, forecast_days: int):
    zone = ZoneInfo(zone_name)
    now = local.replace(tzinfo=zone).astimezone(UTC)
    weather = parse_response(
        gmt_payload(now, forecast_days), optional=OPTIONAL_HOURLY_VARIABLES
    )
    return build_days(
        Inputs(
            now=now,
            zone=zone,
            latitude=-20.0,
            units=Units(),
            weather=weather,
            weather_fetched_at=now.timestamp(),
            air_quality=None,
            away=False,
            history=None,
        )
    )


ZONES = ("Etc/GMT+12", "Pacific/Honolulu", "UTC", "Asia/Tokyo", "Pacific/Kiritimati")
LOCAL_TIMES = (datetime(2026, 3, 1, 0, 5), datetime(2026, 3, 1, 23, 55))


@pytest.mark.parametrize("zone_name", ZONES)
@pytest.mark.parametrize("local", LOCAL_TIMES)
def test_third_day_has_its_next_day_in_any_zone(zone_name: str, local: datetime) -> None:
    days, hourly = days_in(zone_name, local, FORECAST_DAYS)
    assert len(days) == 3
    for day in days:
        assert day["pressure_change_to_next"] == pytest.approx(-6.0), (zone_name, day["date"])
        assert "daily_fall" in {g["group"] for g in day["score"]["groups"]}
        assert day["score"]["label"] == "typical"
    assert len(hourly) == 73


def test_four_gmt_days_were_too_few_west_of_greenwich() -> None:
    """The cause of the live bug: with 4 GMT days, the third local day far
    west had no whole next day."""
    days, _ = days_in("Pacific/Honolulu", datetime(2026, 3, 1, 12, 0), 4)
    assert days[2]["pressure_change_to_next"] is None
    score = days[2]["score"]
    # The falls within the day are still compared; the daily one isn't.
    assert {"group": "daily_fall", "why": "no_next_day"} in score["groups_not_compared"]
    assert score["label"] == "typical"


async def test_travel_request_asks_for_the_same_days(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    await place(hass)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    away = [
        parse_qs(url.query_string)
        for _, url, _, _ in aioclient_mock.mock_calls
        if str(url).startswith(API_URL) and parse_qs(url.query_string)["latitude"] == ["-33.46"]
    ]
    assert away and all(q["forecast_days"] == [str(FORECAST_DAYS)] for q in away)


async def test_no_label_without_pressure(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    """The conftest forecast ends 48 hours ahead: the third day can't
    compare pressure, and nothing else scores, so there's no label."""
    await place(hass)
    score = (await forecast(hass_ws_client, hass))["days"][2]["score"]
    assert score["index"] == 0
    assert score["label"] is None
    assert score["label_text"] == "Not enough data to compare"
    assert score["label_frequency"] is None
    assert {"group": "pressure", "why": "no_forecast"} in score["groups_not_compared"]


@pytest.mark.history
async def test_other_groups_keep_their_label_without_pressure(
    hass: HomeAssistant, frozen, hass_ws_client, fake_history, aioclient_mock
) -> None:
    """Short weather forecast, long air-quality one: on the third day only
    air quality is compared, and its score still gives a label."""
    await place(hass, aioclient_mock, open_meteo_payload())
    await hass.async_block_till_done(wait_background_tasks=True)
    score = (await forecast(hass_ws_client, hass))["days"][2]["score"]
    (group,) = score["groups"]
    assert group["group"] == "air_quality" and group["points"] == 1.25
    # Something was compared and scored, so there's a label.
    assert score["label"] == "typical"
    assert {"group": "pressure", "why": "no_forecast"} in score["groups_not_compared"]


# --- the 0-10 index ----------------------------------------


class _Usual:
    """Stand-in history: 10 made-up years in which 6 h falls are 0 to 4 hPa,
    daily means move up to 3 hPa and the daily mean temperature is 5 to
    9 °C; no air quality."""

    def __init__(self) -> None:
        first = date(2016, 1, 1)
        self.weather = {
            first + timedelta(days=i): (5.0 + (i % 5), 1013.0 + (i % 4)) for i in range(3650)
        }
        self.moves = {
            first + timedelta(days=i): (1.0, (i % 41) / 10, 5.0 + (i % 7)) for i in range(3650)
        }
        self.air_quality: dict = {}
        self.years = 10
        self.air_quality_years = 0
        self.climate_cache = None


def plan2_days(slope: float, measured=None, now: datetime = NOW, history=None):
    weather = parse_response(falling_payload(slope, now), optional=OPTIONAL_HOURLY_VARIABLES)
    days, _ = build_days(
        Inputs(
            now=now,
            zone=UTC,
            latitude=45.0,
            units=Units(),
            weather=weather,
            weather_fetched_at=now.timestamp(),
            air_quality=None,
            away=False,
            history=history,
            measured=measured or {},
        )
    )
    return days


def test_falls_are_ranked_against_the_place() -> None:
    days = plan2_days(-1.0, history=_Usual())
    score = days[1]["score"]
    by_group = {g["group"]: g for g in score["groups"]}
    # A 6 hPa fall in 6 hours is beyond anything in the made-up March
    # history: the whole 3.5.
    assert by_group["fall_6h"]["points"] == 3.5 and by_group["fall_6h"]["relative"]
    reason = next(r for r in score["reasons"] if r["kind"] == "fall_6h")
    assert reason["text"] == (
        "Air pressure is forecast to fall about 6.0 hPa in 6 hours tomorrow, "
        "rare for March here."
    )
    assert score["label"] == "very_notable"
    assert score["label_frequency"] is not None
    assert_private(days)


def test_warmth_counts_in_any_season() -> None:
    # 1 March (spring here); the conftest forecast is far warmer than the
    # made-up history's 5-9 °C.
    score = plan2_days(0.0, history=_Usual())[1]["score"]
    (reason,) = [r for r in score["reasons"] if r["group"] == "warmth"]
    assert reason["kind"] == "unusually_warm" and reason["points"] == 1.25
    assert reason["text"].startswith("Warmer than usual for March here tomorrow: a daily average of")
    assert "where 8 in 10 days stay below 8.0 °C" in reason["text"]


def test_today_uses_what_was_just_measured() -> None:
    # A flat forecast, but 3 hPa measured falling over the last 3 hours.
    score = plan2_days(0.0, measured={3: -3.0, 6: -2.0})[0]["score"]
    fall3 = next(r for r in score["reasons"] if r["kind"] == "fall_3h")
    assert fall3["source"] == "measured" and fall3["points"] == 0.5
    assert fall3["text"] == (
        "Air pressure has fallen about 3.0 hPa in the last 3 hours, a sharp fall."
    )
    # The 6 h fall joins the last 3 measured hours to the next 3 forecast.
    fall6 = next(g for g in score["groups"] if g["group"] == "fall_6h")
    assert fall6["points"] == 0.0  # 3 hPa: the bottom of the fixed 3-7 step
    # Tomorrow is the forecast alone.
    assert plan2_days(0.0, measured={3: -3.0, 6: -2.0})[1]["score"]["reasons"] == []


def test_today_joins_measured_and_forecast() -> None:
    days = plan2_days(-1.0, measured={3: -3.0, 6: -2.0})
    reason = next(r for r in days[0]["score"]["reasons"] if r["kind"] == "fall_6h")
    # 3 hPa measured + 3 hPa forecast in the next 3 hours = 6; the forecast
    # alone also reaches 6, and it came first.
    assert reason["source"] == "forecast"
    days = plan2_days(-0.5, measured={3: -4.0, 6: -4.5})
    reason = next(r for r in days[0]["score"]["reasons"] if r["kind"] == "fall_6h")
    assert reason["source"] == "measured_and_forecast"
    assert "about 5.5 hPa over 6 hours around now (measured and forecast)" in reason["text"]


def test_a_big_rise_counts_only_from_20_hpa() -> None:
    days = plan2_days(1.0)  # 24 hPa in 24 hours
    (reason,) = days[1]["score"]["reasons"]
    assert reason["kind"] == "rise_24h"
    assert reason["text"].startswith("Air pressure is forecast to rise about 24.0 hPa in 24 hours tomorrow")
    assert reason["value"] == 24.0
    assert plan2_days(0.75)[1]["score"]["reasons"] == []  # 18 hPa


@pytest.mark.history
async def test_history_from_before_b11_fetches_weather_again(
    hass: HomeAssistant, frozen, fake_history, hass_storage
) -> None:
    entry = await place(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    key = f"migraine_barometer.{entry.entry_id}.history"
    stored = hass_storage[key]["data"]
    assert all("fall_6h" in chunk for chunk in stored["weather"].values())
    weather, air = len(fake_history.weather_calls), len(fake_history.air_calls)
    for chunk in stored["weather"].values():
        for name in ("fall_3h", "fall_6h", "rise_24h"):
            del chunk[name]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    history = entry.runtime_data.history
    assert history.status == STATUS_READY and history.moves
    assert len(fake_history.weather_calls) == weather + 10
    assert len(fake_history.air_calls) == air  # air quality is kept

def test_running_changes_for_the_chart() -> None:
    weather = parse_response(falling_payload(-1.0), optional=OPTIONAL_HOURLY_VARIABLES)
    from custom_components.migraine_barometer.forecast_card import build_changes

    inputs = Inputs(
        now=NOW,
        zone=UTC,
        latitude=45.0,
        units=Units(),
        weather=weather,
        weather_fetched_at=NOW.timestamp(),
        air_quality=None,
        away=False,
        history=None,
    )
    changes = build_changes(inputs)
    points = changes["points"]
    # 12 hours back to 72 ahead, hour by hour.
    assert len(points) == 12 + 72 + 1
    assert points[0]["time"] == "2026-03-01T00:00:00+00:00"
    assert {p["change_3h"] for p in points} == {-3.0}
    assert {p["change_6h"] for p in points} == {-6.0}
    # The pressure itself too, falling 1 hPa an hour, for the pressure strip.
    assert all(isinstance(p["pressure"], float) for p in points)
    assert points[0]["pressure"] - points[1]["pressure"] == pytest.approx(1.0)
    # No past weather: the fixed step; a 3 h fall turns sharp at 2 hPa.
    assert changes["fall_6h_from"] == -3.0 and changes["relative"] is False
    assert changes["fall_3h_from"] == -2.0
    # Against the place's own history, it's where a fall becomes unusual.
    ranked = build_changes(replace(inputs, history=_Usual()))
    assert ranked["relative"] is True
    assert -4.0 < ranked["fall_6h_from"] < -2.0
    assert_private(changes)


async def test_reply_has_the_running_changes(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    result = await forecast(hass_ws_client, hass)
    changes = result["pressure_changes"]
    assert changes["points"] and changes["fall_6h_from"] < 0
    # The conftest payload rises 0.5 hPa an hour.
    assert {p["change_3h"] for p in changes["points"]} == {1.5}


def test_measured_leaves_out_windows_across_a_trip() -> None:
    """A 6 h window that spans driving up to Denver is the elevation, not
    the weather: it's left out, and a window wholly at the spot is kept."""
    from types import SimpleNamespace

    from custom_components.migraine_barometer.forecast_api import _measured
    from custom_components.migraine_barometer.person import (
        SOURCE_RECORDED,
        Experienced,
    )

    experienced = Experienced(
        at="away",
        since=0.0,
        values={"current": 840.0, "change_3h": -1.2, "change_6h": -180.0},
        sources={
            "current": "Open-Meteo",
            "change_3h": "Open-Meteo",
            "change_6h": SOURCE_RECORDED,
        },
    )
    who = SimpleNamespace(data=SimpleNamespace(experienced=experienced))
    entry = SimpleNamespace(
        runtime_data=SimpleNamespace(people={"traveler": who}, weather=None)
    )
    assert _measured(entry, "traveler") == {3: -1.2, 6: None}
