"""Bugs found in a code review and fixed, one test each.

All places, people and weather are made up.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.migraine_barometer.climate_history import ClimateHistory
from custom_components.migraine_barometer.const import DOMAIN
from custom_components.migraine_barometer.forecast_api import _measured
from custom_components.migraine_barometer.forecast_card import (
    Climate,
    _in_window,
    climate_for,
    label_frequency,
)
from custom_components.migraine_barometer.windows import moves_by_day


def _falling_hours(zone: ZoneInfo, day: date, ends_on_day: int) -> list[tuple[float, float]]:
    """Hourly pressure falling 0.1 hPa an hour: the 24 hours before day,
    then ends_on_day hours of day itself."""
    start = datetime.combine(day, time(0), zone).timestamp()
    return [
        (start - 24 * 3600 + i * 3600, 1000.0 - 0.1 * i)
        for i in range(24 + ends_on_day)
    ]


def test_a_25_hour_day_needs_75_percent_of_its_25_hours() -> None:
    """Clocks go back: the day has 25 hours, so 19 window ends are needed,
    not 18 (subtracting two times in one zone gave 24 hours every day)."""
    zone = ZoneInfo("Europe/London")
    day = date(2026, 10, 25)
    assert moves_by_day(_falling_hours(zone, day, 18), zone)[day] == (None, None, None)
    fall3, fall6, _ = moves_by_day(_falling_hours(zone, day, 19), zone)[day]
    assert fall3 == 0.3 and fall6 == 0.6


def test_a_23_hour_day_needs_75_percent_of_its_23_hours() -> None:
    """Clocks go forward: 23 hours, so 18 ends are enough (17.25 rounded up)."""
    zone = ZoneInfo("Europe/London")
    day = date(2026, 3, 29)
    assert moves_by_day(_falling_hours(zone, day, 17), zone)[day] == (None, None, None)
    assert moves_by_day(_falling_hours(zone, day, 18), zone)[day][0] == 0.3


class _WinterHistory:
    """Two made-up years of 16 November to 31 December, 5 °C every day,
    with 6 h falls alternating between 3 and 8 hPa."""

    def __init__(self) -> None:
        self.weather: dict = {}
        self.moves: dict = {}
        for year in (2024, 2025):
            day = date(year, 11, 16)
            while day.year == year:
                self.weather[day] = (5.0, 1013.0)
                self.moves[day] = (0.0, 8.0 if day.day % 2 else 3.0, 0.0)
                day += timedelta(days=1)
        self.air_quality: dict = {}
        self.years = 2
        self.air_quality_years = 0
        self.climate_cache = None


def test_label_frequency_keeps_late_november_days_in_winter() -> None:
    """Early December: the window reaches back into November, where winter
    cold doesn't count. Those days score 0 for it rather than dropping
    out of "how often", which left too few days to say anything."""
    history = _WinterHistory()
    target = date(2026, 12, 1)
    climate = Climate(warm=(10.0, 20.0), cold=(0.0, -5.0))
    found = label_frequency(history, target, climate, {"fall_6h", "winter_cold"}, 45.0)
    assert found is not None
    in_window = sum(1 for day in history.weather if _in_window(day, target))
    assert found["days"] == in_window
    # Only the December days could count winter cold before the fix.
    assert in_window > sum(
        1 for day in history.weather if _in_window(day, target) and day.month == 12
    )


def test_away_with_no_reading_yet_does_not_borrow_home_pressure() -> None:
    """Just arrived somewhere, Pressure where you are has no value yet:
    the change measured at home isn't the spot's, so nothing is measured
    (today then uses the spot's forecast). At home the place's is used."""
    home_reading = SimpleNamespace(values={"change_3h": -3.0, "change_6h": -5.0})
    weather = SimpleNamespace(data=SimpleNamespace(readings={"pressure": home_reading}))

    def entry_for(away: dict) -> SimpleNamespace:
        who = SimpleNamespace(
            data=SimpleNamespace(experienced=None), away_online=lambda: away
        )
        return SimpleNamespace(runtime_data=SimpleNamespace(people={"alex": who}, weather=weather))

    assert _measured(entry_for({"weather": object()}), "alex") == {}
    assert _measured(entry_for({}), "alex") == {3: -3.0, 6: -5.0}


def test_the_climate_table_follows_the_revision() -> None:
    """The cached table is rebuilt when the history is re-indexed, even if
    a new dict happens to get an old one's id."""
    history = _WinterHistory()
    history.revision = 1
    first = climate_for(history, date(2026, 12, 1))
    for day in list(history.moves):
        history.moves[day] = (0.0, 20.0, 0.0)  # same dict, new values
    assert climate_for(history, date(2026, 12, 1)) is first  # cached
    history.revision = 2
    assert climate_for(history, date(2026, 12, 1)).fall_6h == (20.0, 20.0)


async def test_reindexing_the_history_bumps_its_revision(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Home")

    async def never(*_args):
        raise AssertionError("no download in this test")

    history = ClimateHistory(hass, entry, (12.34, 56.78), never, never)
    history._data = {"weather": {}, "air_quality": {}}
    history._index()
    before = history.revision
    history._index()
    assert history.revision == before + 1
