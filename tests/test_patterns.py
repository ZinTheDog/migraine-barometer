"""Tests for fitting the forecast score to a person's log.

All people, attacks and weather are made up.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import pytest

from homeassistant.core import HomeAssistant

from custom_components.migraine_barometer.forecast_card import (
    LABEL_TEXT,
    Climate,
    label_for,
    label_frequency,
    weight,
)
from custom_components.migraine_barometer.patterns import (
    Settings,
    fit_person,
    in_use,
    multiplier,
    settings_of,
    stage_of,
)

from .test_forecast import (  # noqa: F401
    JORDAN,
    fake_history,
    falling_payload,
    forecast,
    frozen,
    place,
)
from .test_log import ALEX, ATTACK, act

pytestmark = pytest.mark.usefixtures("mock_open_meteo")

YEAR = 2025


def scores_for(
    pressure_days: set[date], start: date = date(YEAR, 1, 1), days: int = 365
) -> dict[date, dict[str, int | None]]:
    """A year in which pressure scores 1 on pressure_days and 0 otherwise;
    temperature always 0; air quality never comparable."""
    found = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        found[day] = {
            "fall_6h": 1 if day in pressure_days else 0,
            "warmth": 0,
            "winter_cold": None,
            "air_quality": None,
        }
    return found


def attack_days(count: int) -> list[date]:
    """count attack days, 14 days apart from 5 January (always 3+ apart)."""
    return [date(YEAR, 1, 5) + timedelta(days=14 * i) for i in range(count)]


def every_fifth_day() -> set[date]:
    """Pressure scores on every fifth day of the year: a usual share of
    about 20 %."""
    start = date(YEAR, 1, 1)
    return {start + timedelta(days=i) for i in range(0, 365, 5)}


# --- the formula ---------------------------------------------------------------


def test_multiplier_formula_and_worked_example() -> None:
    # 6 attacks compared, pressure scored before 3, usual share 20 %:
    # E = 6 x 0.2 = 1.2; (3 + 24 x 0.2) / (1.2 + 24 x 0.2) = 7.8 / 6.0 = 1.3,
    # capped at 1.25 (Subtle) and kept at 1.3 (Moderate).
    assert multiplier(3, 6, 1.2, 6, "subtle") == 1.25
    assert multiplier(3, 6, 1.2, 6, "moderate") == 1.3
    # 1 of 6: (1 + 4.8) / 6.0 = 0.97.
    assert multiplier(1, 6, 1.2, 6, "subtle") == 0.97


@pytest.mark.parametrize(
    ("k", "n", "expected_mult"),
    [
        # A rare group (usual share 0.04): with 24p alone, k = 0 gave
        # 24 / (24 + n) whatever little was expected.
        (0, 6, 0.94),  # 4 / (0.24 + 4)
        (0, 12, 0.89),  # 4 / (0.48 + 4)
        (0, 24, 0.81),  # 4 / (0.96 + 4)
        (1, 6, 1.18),  # 5 / 4.24
    ],
)
def test_rare_group_needs_evidence(k: int, n: int, expected_mult: float) -> None:
    assert multiplier(k, n, 0.04 * n, 6, "moderate") == expected_mult


def test_common_groups_unchanged_by_the_floor() -> None:
    # p = 1/6: 24p = 4, the floor changes nothing.
    assert multiplier(0, 6, 1.0, 6, "moderate") == round(4 / 5, 2)


def test_caps() -> None:
    assert multiplier(20, 24, 2.4, 6, "subtle") == 1.25
    assert multiplier(20, 24, 2.4, 6, "moderate") == 1.5
    assert multiplier(0, 24, 12.0, 6, "subtle") == 0.75
    assert multiplier(0, 24, 12.0, 6, "moderate") == 0.5


def test_no_change_with_p_zero_or_too_few() -> None:
    assert multiplier(3, 6, 0.0, 6, "subtle") == 1.0  # p = 0
    assert multiplier(3, 5, 1.0, 6, "subtle") == 1.0  # n below the start
    assert multiplier(3, 9, 1.0, 10, "moderate") == 1.0


# --- fitting -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("count", "stage", "progress"),
    [
        (0, "general", 0),
        (5, "general", 5),
        (6, "learning", 6),
        (23, "learning", 23),
        (24, "personal", 24),
        (25, "personal", 24),
    ],
)
def test_stages_by_attacks_compared(count: int, stage: str, progress: int) -> None:
    days = attack_days(count)
    # Pressure scored before every attack: more often than usual.
    scores = scores_for(every_fifth_day() | set(days))
    fit = fit_person(scores, [(d, False) for d in days], Settings())
    assert fit.attacks_compared == count
    result = stage_of(Settings(), count, fit)
    assert result["stage"] == stage and result["progress"] == progress
    assert result["attacks_compared"] == count and result["target"] == 24
    pressure = fit.groups["fall_6h"]
    if count >= 6:
        assert pressure.multiplier > 1 and pressure.direction == "more"
        assert pressure.attacks_with == count
    else:
        assert pressure.multiplier == 1.0 and pressure.direction == "same"
    assert in_use(Settings(), fit) is (count >= 6)


def test_usual_share_leaves_out_days_near_attacks() -> None:
    day = date(YEAR, 3, 10)
    # Pressure scores the day before and after the attack only: those
    # days are left out, so the usual share in March is 0.
    scores = scores_for({day - timedelta(days=1), day + timedelta(days=1)})
    fit = fit_person(scores, [(day, False)], Settings())
    assert fit.groups["fall_6h"].usual_share == 0.0
    assert fit.groups["fall_6h"].attacks_with == 0


def test_attacks_the_history_does_not_cover() -> None:
    days = attack_days(6)
    later = [date(YEAR + 1, 6, 1) + timedelta(days=3 * i) for i in range(4)]
    scores = scores_for(every_fifth_day())
    fit = fit_person(scores, [(d, False) for d in days + later], Settings())
    assert fit.attacks_compared == 6
    assert stage_of(Settings(), 10, fit)["attacks"] == 10


def test_travel_attacks_are_skipped() -> None:
    days = attack_days(7)
    attacks = [(d, i == 0) for i, d in enumerate(days)]  # the first while away
    fit = fit_person(scores_for(every_fifth_day()), attacks, Settings())
    assert fit.attacks_compared == 6


def test_two_attacks_on_one_day_count_once() -> None:
    days = attack_days(6)
    attacks = [(d, False) for d in days] + [(days[0], False)]
    fit = fit_person(scores_for(every_fifth_day()), attacks, Settings())
    assert fit.attacks_compared == 6


def test_temperature_and_air_quality_fitted_apart() -> None:
    days = attack_days(8)
    scores = scores_for(every_fifth_day())
    fit = fit_person(scores, [(d, False) for d in days], Settings())
    # Summer warmth never scored: p = 0, so 1. Air quality: never compared.
    assert fit.groups["warmth"].multiplier == 1.0
    assert fit.groups["warmth"].attacks_compared == 8
    assert not fit.groups["warmth"].counts
    assert fit.groups["air_quality"].attacks_compared == 0
    assert fit.groups["air_quality"].as_dict()["direction"] == "same"


def test_settings() -> None:
    # Off: back to the default, whatever the fit.
    days = attack_days(8)
    scores = scores_for(every_fifth_day() | set(days))
    off = Settings(enabled=False)
    fit = fit_person(scores, [(d, False) for d in days], off)
    assert not in_use(off, fit)
    assert stage_of(off, 8, fit)["stage"] == "general"
    assert stage_of(off, 8, fit)["learning_enabled"] is False
    # Start after 10: 8 compared isn't enough.
    late = Settings(start_after=10)
    fit = fit_person(scores, [(d, False) for d in days], late)
    assert fit.groups["fall_6h"].multiplier == 1.0
    assert stage_of(late, 8, fit)["stage"] == "general"
    # Moderate allows more change than Subtle.
    subtle = fit_person(scores, [(d, False) for d in days], Settings())
    moderate = fit_person(scores, [(d, False) for d in days], Settings(strength="moderate"))
    assert subtle.groups["fall_6h"].multiplier == 1.25
    assert moderate.groups["fall_6h"].multiplier == 1.5


def test_existing_people_get_the_defaults() -> None:
    assert settings_of({"name": "Alex"}) == Settings(True, 6, "subtle")
    assert settings_of({"learn_start_after": 99, "learn_strength": "huge"}) == Settings(
        True, 50, "subtle"
    )


def test_weights_not_points() -> None:
    assert weight("fall_6h", None) == 3.5
    assert weight("fall_6h", {"fall_6h": 1.25}) == pytest.approx(4.375)
    assert weight("air_quality", {"air_quality": 0.75}) == pytest.approx(0.9375)
    # Subtle alone can't take a full 6 h fall from Notable to Very notable
    # or back.
    assert label_for(3.5 * 0.75) == label_for(3.5) == "notable"


def test_label_cut_offs() -> None:
    assert label_for(1.99) == "typical" and label_for(2) == "notable"
    assert label_for(3.99) == "notable" and label_for(4) == "very_notable"
    assert LABEL_TEXT[label_for(4)] == "Very notable"


class _History:
    """A stand-in for ClimateHistory: 40 March days whose biggest 6 h fall
    is 3 hPa (scores 0) or 8 hPa (the whole 3.5), alternating."""

    def __init__(self) -> None:
        self.weather: dict[date, tuple[float | None, float | None]] = {}
        self.moves: dict[date, tuple[float | None, float | None, float | None]] = {}
        start = date(YEAR, 2, 20)
        for i in range(40):
            self.weather[start + timedelta(days=i)] = (5.0, 1013.0)
            self.moves[start + timedelta(days=i)] = (0.0, 8.0 if i % 2 else 3.0, 0.0)
        self.air_quality: dict = {}
        self.years = 1
        self.air_quality_years = 0
        self.climate_cache = None


def test_label_frequency_uses_the_same_multipliers() -> None:
    history = _History()
    climate = Climate()  # the fixed steps
    target = date(YEAR, 3, 10)
    default = label_frequency(history, target, climate, {"fall_6h"}, 45.0)
    assert default["notable"] == pytest.approx(0.5, abs=0.05)
    # Moderate 0.5 on the 6 h fall: 3.5 becomes 1.75, typical.
    halved = label_frequency(history, target, climate, {"fall_6h"}, 45.0, {"fall_6h": 0.5})
    assert halved["notable"] == 0
    assert halved["typical"] == 1.0


# --- in Home Assistant ---------------------------------------------------------


def onsets(count: int) -> list[str]:
    """Made-up onsets in 2025, 14 days apart, at 10:00 UTC."""
    return [
        (datetime(YEAR, 1, 5, 10, 0) + timedelta(days=14 * i)).strftime("%Y-%m-%d %H:%M:%S")
        for i in range(count)
    ]


async def log_attacks(hass: HomeAssistant, entry, count: int) -> list[str]:
    ids = []
    for onset in onsets(count):
        response = await act(hass, "add_entry", onset=onset)
        ids.append(response["entry_id"])
    await hass.async_block_till_done(wait_background_tasks=True)
    return ids


@pytest.mark.history
async def test_fitted_reply_and_two_people(
    hass: HomeAssistant, frozen, hass_ws_client, fake_history, aioclient_mock
) -> None:
    entry = await place(hass, aioclient_mock, falling_payload(-0.25))
    await hass.async_block_till_done(wait_background_tasks=True)
    await log_attacks(hass, entry, 6)
    result = await forecast(hass_ws_client, hass)
    stage = result["stage"]
    assert stage["attacks"] == 6 and stage["attacks_compared"] == 6
    assert stage["stage"] == "learning" and stage["start_after"] == 6
    patterns = {p["group"]: p for p in result["patterns"]}
    # Spring attacks in the made-up history's winter months: winter cold
    # is listed only once 6 winter attacks are compared.
    assert {"fall_6h", "fall_3h", "daily_fall", "warmth", "air_quality"} <= set(patterns)
    assert all("counts" in p and "default_weight" in p for p in patterns.values())
    assert patterns["fall_6h"]["attacks_compared"] == 6
    assert patterns["fall_6h"]["default_weight"] == 3.5
    assert 0.75 <= patterns["fall_6h"]["multiplier"] <= 1.25
    # The plain counts are in the reply too.
    trends = {t["group"]: t for t in result["trends"]}
    assert trends["fall_6h"] == {
        key: patterns["fall_6h"][key]
        for key in ("group", "attacks_with", "attacks_compared", "usual_share")
    }
    score = result["days"][0]["score"]
    by_group = {g["group"]: g for g in score["groups"]}
    assert by_group["fall_6h"]["multiplier"] == patterns["fall_6h"]["multiplier"]
    assert score["default_index"] == pytest.approx(
        sum(g["default_points"] for g in score["groups"]), abs=0.06
    )
    assert score["index"] == pytest.approx(
        sum(g["default_points"] * g["multiplier"] for g in score["groups"]), abs=0.06
    )
    # Jordan's log is empty: no patterns, the default score.
    jordan = await forecast(hass_ws_client, hass, "binary_sensor.jordan_attack_in_progress")
    assert jordan["patterns"] is None and jordan["stage"]["attacks"] == 0
    assert jordan["trends"] == []
    assert all(g["multiplier"] == 1.0 for g in jordan["days"][0]["score"]["groups"])
    # The place has no stage or patterns of its own.
    home = await forecast(hass_ws_client, hass, "sensor.home_pressure")
    assert home["patterns"] is None and home["stage"]["attacks"] is None

    # A restart fits again from the stored log and history.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    again = await forecast(hass_ws_client, hass)
    assert again["patterns"] == result["patterns"]


@pytest.mark.history
async def test_deleting_back_below_the_start(
    hass: HomeAssistant, frozen, hass_ws_client, fake_history, aioclient_mock
) -> None:
    entry = await place(hass, aioclient_mock, falling_payload(-0.25))
    await hass.async_block_till_done(wait_background_tasks=True)
    ids = await log_attacks(hass, entry, 6)
    assert (await forecast(hass_ws_client, hass))["patterns"] is not None
    await act(hass, "delete_entry", entry_id=ids[0])
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await forecast(hass_ws_client, hass)
    assert result["patterns"] is None
    assert result["stage"]["stage"] == "general" and result["stage"]["attacks_compared"] == 5
    # Before the start count: the plain trends still show.
    assert {t["group"]: t["attacks_compared"] for t in result["trends"]}["fall_6h"] == 5
    assert all(g["multiplier"] == 1.0 for g in result["days"][0]["score"]["groups"])


@pytest.mark.history
async def test_turning_learning_off_returns_the_default(
    hass: HomeAssistant, frozen, hass_ws_client, fake_history, aioclient_mock
) -> None:
    entry = await place(hass, aioclient_mock, falling_payload(-0.25))
    await hass.async_block_till_done(wait_background_tasks=True)
    await log_attacks(hass, entry, 6)
    alex = next(s for s in entry.subentries.values() if s.title == "Alex")
    hass.config_entries.async_update_subentry(
        entry, alex, data={**alex.data, "learn_from_log": False}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    result = await forecast(hass_ws_client, hass)
    assert result["patterns"] is None
    assert result["stage"]["stage"] == "general"
    assert result["stage"]["learning_enabled"] is False
    assert result["stage"]["attacks_compared"] == 6
    day = result["days"][0]["score"]
    assert day["index"] == day["default_index"] and day["label"] == day["default_label"]


async def test_subscription_pushes_when_the_fit_changes(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    entry = await place(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "migraine_barometer/subscribe_forecast", "entity_id": ATTACK}
    )
    assert (await client.receive_json())["success"]
    tracker = entry.runtime_data.patterns
    alex = next(s for s, sub in entry.subentries.items() if sub.title == "Alex")
    before = tracker.versions.get(alex, 0)
    tracker.fits[alex] = None  # forces a change on the next fit
    await tracker.async_recalculate()
    await hass.async_block_till_done()
    event = (await client.receive_json())["event"]
    assert event["patterns_version"] == before + 1


# --- local days ------------------------------------------------------


from zoneinfo import ZoneInfo  # noqa: E402

from custom_components.migraine_barometer.climate_history import (  # noqa: E402
    DATA_FORMAT,
    daily_means,
    daily_values,
)
from custom_components.migraine_barometer.patterns import local_day  # noqa: E402


def local_midnights(zone: ZoneInfo, first: date, days: int) -> list[float]:
    """How Open-Meteo stamps daily values with timezone=auto."""
    return [
        datetime.combine(first + timedelta(days=i), datetime.min.time(), zone).timestamp()
        for i in range(days)
    ]


@pytest.mark.parametrize(
    ("zone_name", "first"),
    [
        ("America/Los_Angeles", date(2026, 3, 6)),  # clocks go forward 8 March
        ("America/Los_Angeles", date(2026, 10, 30)),  # back 1 November
        ("Asia/Tokyo", date(2026, 3, 6)),
        ("Pacific/Kiritimati", date(2026, 3, 6)),
        ("Europe/London", date(2026, 3, 27)),  # forward 29 March
    ],
)
def test_daily_values_keep_local_dates(zone_name: str, first: date) -> None:
    zone = ZoneInfo(zone_name)
    stamps = local_midnights(zone, first, 5)
    found = daily_values([(t, float(i)) for i, t in enumerate(stamps)], zone)
    assert list(found) == [(first + timedelta(days=i)).isoformat() for i in range(5)]


def test_hourly_air_quality_grouped_into_local_days() -> None:
    zone = ZoneInfo("Europe/London")
    # 28 to 30 March 2026, local hours: 29 March has only 23.
    start = datetime(2026, 3, 28, tzinfo=zone).timestamp()
    end = datetime(2026, 3, 31, tzinfo=zone).timestamp()
    points = [(t, 10.0) for t in range(int(start), int(end), 3600)]
    means = daily_means(points, zone)
    assert list(means) == ["2026-03-28", "2026-03-29", "2026-03-30"]
    assert all(v == 10.0 for v in means.values())
    # West of Greenwich, an evening hour belongs to that local day, not
    # the next GMT day.
    la = ZoneInfo("America/Los_Angeles")
    evening = datetime(2026, 1, 5, 20, tzinfo=la).timestamp()
    assert list(daily_means([(evening, 1.0)], la)) == ["2026-01-05"]


@pytest.mark.parametrize(
    ("zone_name", "onset", "day"),
    [
        # 20:00 in Los Angeles is 04:00 GMT the next day.
        ("America/Los_Angeles", "2025-01-06T04:00:00+00:00", date(2025, 1, 5)),
        # 21:00 in Tokyo is 12:00 GMT the same day; 08:00 in Tokyo is
        # 23:00 GMT the day before.
        ("Asia/Tokyo", "2025-01-05T12:00:00+00:00", date(2025, 1, 5)),
        ("Asia/Tokyo", "2025-01-04T23:00:00+00:00", date(2025, 1, 5)),
        # 23:30 on the day the clocks go forward in Los Angeles.
        ("America/Los_Angeles", "2026-03-09T06:30:00+00:00", date(2026, 3, 8)),
    ],
)
async def test_evening_attacks_land_on_their_local_day(
    hass: HomeAssistant, zone_name: str, onset: str, day: date
) -> None:
    await hass.config.async_set_time_zone(zone_name)
    assert local_day(onset) == day


@pytest.mark.history
async def test_old_gmt_history_is_downloaded_again_once(
    hass: HomeAssistant, frozen, fake_history, hass_storage
) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry  # noqa: F401

    entry = await place(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    key = f"migraine_barometer.{entry.entry_id}.history"
    stored = hass_storage[key]["data"]
    assert stored["format"] == DATA_FORMAT
    calls = len(fake_history.weather_calls)
    # A file with GMT days (no format): fetched again.
    hass_storage[key]["data"] = {k: v for k, v in stored.items() if k != "format"}
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(fake_history.weather_calls) == calls + 10
    # And not again after that.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(fake_history.weather_calls) == calls + 10


@pytest.mark.history
async def test_weekly_top_up_uses_local_days(
    hass: HomeAssistant, frozen, fake_history
) -> None:
    await hass.config.async_set_time_zone("America/Los_Angeles")
    entry = await place(hass)
    await hass.config.async_set_time_zone("America/Los_Angeles")
    await hass.async_block_till_done(wait_background_tasks=True)
    history = entry.runtime_data.history
    newest = max(history.weather)
    frozen.move_to(datetime(2026, 3, 9, 20, 0))  # 9 March, 12:00 local
    await history.async_top_up()
    start, end = fake_history.weather_calls[-1]
    assert start == (newest + timedelta(days=1)).isoformat()
    assert end == "2026-03-02"  # 7 days before the local date
    assert max(history.weather) == date(2026, 3, 2)


# --- winter cold: 0 unless the log supports it -----------------------


from custom_components.migraine_barometer.forecast_card import (  # noqa: E402
    Inputs,
    Units,
    build_days,
    past_points,
    weight,
)
from custom_components.migraine_barometer.open_meteo import (  # noqa: E402
    FORECAST_DAYS,
    OPTIONAL_HOURLY_VARIABLES,
    parse_response,
)

from .test_forecast import gmt_payload  # noqa: E402


WINTERS = [(date(2023, 12, 1), 91), (date(2024, 12, 1), 90)]


def winter_attacks(count: int) -> list[date]:
    """Winter attack days, 7 days apart, over two winters."""
    days = []
    for start, length in WINTERS:
        days += [start + timedelta(days=d) for d in range(2, length - 1, 7)]
    return days[:count]


def winter_scores(
    cold_days: set[date], attacks: list[date]
) -> dict[date, dict[str, int | None]]:
    """Two winters: winter cold on cold_days (attack days) and on every
    10th other day (a usual share of about 10 %); summer not compared."""
    found = {}
    for start, length in WINTERS:
        for offset in range(length):
            day = start + timedelta(days=offset)
            if day in attacks:
                hit = 1 if day in cold_days else 0
            else:
                hit = 1 if offset % 10 == 5 else 0
            found[day] = {
                "fall_6h": 0,
                "warmth": None,
                "winter_cold": hit,
                "air_quality": None,
            }
    return found


def winter_fit(count: int, cold: int, settings: Settings = Settings()):
    days = winter_attacks(count)
    return fit_person(
        winter_scores(set(days[:cold]), days), [(d, False) for d in days], settings
    )


@pytest.mark.parametrize(
    ("count", "cold", "counts"),
    [(5, 3, False), (6, 2, False), (6, 3, True), (7, 5, True)],
)
def test_winter_cold_needs_six_winter_attacks_and_three_cold(
    count: int, cold: int, counts: bool
) -> None:
    fit = winter_fit(count, cold)
    group = fit.groups["winter_cold"]
    assert group.attacks_compared == count and group.attacks_with == cold
    assert group.counts is counts
    assert group.as_dict()["default_weight"] == 0
    assert group.as_dict()["direction"] == ("more" if counts else "same")
    w = weight("winter_cold", fit.multipliers())
    assert (w > 0) is counts
    assert 0 <= w <= 0.625


def test_winter_cold_strengths() -> None:
    subtle = winter_fit(6, 3).multipliers()
    moderate = winter_fit(6, 3, Settings(strength="moderate")).multipliers()
    assert weight("winter_cold", subtle) == pytest.approx(0.625)
    assert 0.625 < weight("winter_cold", moderate) <= 1.25
    capped = winter_fit(8, 8, Settings(strength="moderate")).multipliers()
    assert weight("winter_cold", capped) == pytest.approx(1.25)
    # Cold alone never makes a day Notable.
    assert label_for(weight("winter_cold", capped)) == "typical"


def test_winter_cold_off_and_start_count() -> None:
    assert not winter_fit(6, 6, Settings(enabled=False)).groups["winter_cold"].counts
    assert not winter_fit(8, 6, Settings(start_after=10)).groups["winter_cold"].counts
    assert winter_fit(10, 6, Settings(start_after=10)).groups["winter_cold"].counts


def test_deleting_back_below_six_winter_attacks() -> None:
    assert winter_fit(6, 3).groups["winter_cold"].counts
    assert not winter_fit(5, 3).groups["winter_cold"].counts


def test_summer_attacks_do_not_count_for_winter() -> None:
    days = [date(2025, 7, 3) + timedelta(days=4 * i) for i in range(8)]
    scores = {
        date(2025, 7, 1) + timedelta(days=i): {
            "fall_6h": 0,
            "warmth": 0,
            "winter_cold": None,
            "air_quality": None,
        }
        for i in range(31)
    }
    fit = fit_person(scores, [(d, False) for d in days], Settings())
    assert fit.groups["winter_cold"].attacks_compared == 0
    assert fit.groups["warmth"].attacks_compared == 8


def test_winter_never_goes_below_zero() -> None:
    assert weight("winter_cold", {"winter_cold": 0.75}) == 0
    assert weight("winter_cold", None) == 0  # a new person: default 0


class _Winters:
    """Stand-in history: every day warm (30 °C), so any forecast day below
    that is unusually cold; no air quality."""

    def __init__(self) -> None:
        self.weather = {
            date(2016, 1, 1) + timedelta(days=i): (30.0 + (i % 7) / 10, 1013.0)
            for i in range(3650)
        }
        self.moves: dict = {}
        self.air_quality: dict = {}
        self.years = 10
        self.air_quality_years = 0
        self.climate_cache = None


def test_seasons_swap_in_the_south() -> None:
    history = _Winters()
    climate = Climate(cold=(40.0, 39.0), warm=(20.0, 21.0))
    north_jan = past_points(history, date(2020, 1, 15), 45.0, climate)
    south_jan = past_points(history, date(2020, 1, 15), -33.0, climate)
    south_jul = past_points(history, date(2020, 7, 15), -33.0, climate)
    # Warmth counts in any season; winter cold only in winter.
    assert north_jan["winter_cold"] == 1 and north_jan["warmth"] == 1
    assert south_jan["warmth"] == 1 and south_jan["winter_cold"] is None
    assert south_jul["winter_cold"] == 1
    spring = past_points(history, date(2020, 4, 15), -33.0, climate)
    assert spring["winter_cold"] is None and spring["warmth"] == 1


def winter_day(multipliers=None, latitude: float = 45.0):
    now = datetime(2026, 1, 15, 12, 0).astimezone()
    from datetime import UTC

    now = datetime(2026, 1, 15, 12, 0, tzinfo=UTC)
    weather = parse_response(gmt_payload(now, FORECAST_DAYS), optional=OPTIONAL_HOURLY_VARIABLES)
    days, _ = build_days(
        Inputs(
            now=now,
            zone=UTC,
            latitude=latitude,
            units=Units(),
            weather=weather,
            weather_fetched_at=now.timestamp(),
            air_quality=None,
            away=False,
            history=_Winters(),
            multipliers=multipliers,
        )
    )
    return days[0]["score"]


def test_cold_winter_day_scores_zero_by_default() -> None:
    score = winter_day()
    cold = next(g for g in score["groups"] if g["group"] == "winter_cold")
    assert (cold["points"], cold["default_points"], cold["weight"]) == (0, 0, 0)
    assert not any(r["group"] == "winter_cold" for r in score["reasons"])
    warmth = next(g for g in score["groups"] if g["group"] == "warmth")
    assert warmth["points"] == 0


def test_cold_winter_day_counts_with_the_log() -> None:
    score = winter_day({"winter_cold": 1.25, "fall_6h": 1.0})
    cold = next(g for g in score["groups"] if g["group"] == "winter_cold")
    assert cold["points"] == pytest.approx(0.625, abs=0.01) and cold["default_points"] == 0
    (reason,) = [r for r in score["reasons"] if r["group"] == "winter_cold"]
    assert reason["basis"] == ["your_log", "portt_2026"]
    assert "your log" in reason["text"]
    assert reason["text"].startswith("Colder than usual for January here today:")
    assert score["index"] == pytest.approx(score["default_index"] + 0.6, abs=0.06)


def test_southern_january_has_no_winter_cold() -> None:
    score = winter_day(latitude=-33.0)
    groups = {g["group"] for g in score["groups"]}
    assert "warmth" in groups and "winter_cold" not in groups
