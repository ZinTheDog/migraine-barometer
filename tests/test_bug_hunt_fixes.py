"""Bugs that were found and fixed, with a test each.

All people, attacks, sensors and weather are made up.
"""

from __future__ import annotations

import asyncio
import csv
from datetime import date, timedelta
import io
import math
import random
from typing import Any
from unittest.mock import Mock, patch

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.migraine_barometer.export import (
    COLUMNS,
    TEXT_COLUMNS,
    VALUE_HEADERS,
    to_csv,
)
from custom_components.migraine_barometer.forecast_card import (
    GROUPS,
    Climate,
    label_for,
    past_points,
    pressure_fractions,
)
from custom_components.migraine_barometer.log_fields import FIELDS, TEXT
from custom_components.migraine_barometer.open_meteo import (
    API_URL,
    OpenMeteoClient,
    OpenMeteoError,
)
from custom_components.migraine_barometer.patterns import (
    PersonFit,
    Settings,
    fit_person,
)

from .conftest import setup_place

# --- 1. text cells a spreadsheet would run as a formula ----------------------

ONSET = "2026-12-13T13:55:00+00:00"
FORMULAS = [
    "=1+1",
    "+1+1",
    "-1+1",
    "@SUM(A1)",
    "\t=1",
    "\r=1",
    "\n=1",
    "  =1+1",
    "\u00a0=1+1",
    "\ufeff=1+1",
    "\uff1d1+1",
    '=HYPERLINK("http://example.invalid","x")',
    "-",
]
PLAIN = ["", "Took a nap", "2-3 hours of sleep", "a=b", "'quoted", "5", "(-) nothing"]


def entry(**changes: Any) -> dict[str, Any]:
    """A made-up logged attack."""
    return {
        "id": "abc123",
        "person": "p1",
        "status": "saved",
        "onset": ONSET,
        "medications": [],
        "created": ONSET,
        "updated": ONSET,
        "fields": {},
        **changes,
    }


def exported(item: dict[str, Any], name: str = "Alex") -> dict[str, str]:
    """The entry's cells as a spreadsheet would read them back."""
    rows = list(csv.reader(io.StringIO(to_csv([item], {"p1": name}), newline="")))
    return dict(zip(rows[0], rows[1], strict=True))


@pytest.mark.parametrize("text", FORMULAS)
def test_typed_text_is_never_a_formula(text: str) -> None:
    """Notes, names, medication, reasons, zone and sensor names."""
    row = exported(
        entry(
            fields={"notes": text},
            medications=[{"name": text, "time": ONSET}],
            snapshot_reason=text,
            snapshot={
                "location": text,
                "values": {"pressure": {"value": 1000.0, "source": text}},
            },
        ),
        name=text,
    )
    for column in ("person", "notes", "snapshot_reason", "location", "pressure source"):
        assert row[column] == f"'{text}", column
    assert row["medications"].startswith(f"'{text} 2026-12-13T")


@pytest.mark.parametrize("text", PLAIN)
def test_ordinary_text_is_left_alone(text: str) -> None:
    row = exported(
        entry(fields={"notes": text}, medications=[{"name": "Fakeprofen", "time": ONSET}])
    )
    assert row["notes"] == text
    assert row["medications"].startswith("Fakeprofen 2026-12-13T")


def test_every_medication_in_the_joined_cell_is_made_safe() -> None:
    """The names are joined with "; ", which is the column separator for a
    spreadsheet in many countries, so a later name can start a cell too."""
    row = exported(
        entry(
            medications=[
                {"name": "Fakeprofen", "time": ONSET},
                {"name": "=1+1", "time": ONSET},
            ]
        )
    )
    first, second = row["medications"].split("; ")
    assert first.startswith("Fakeprofen ") and second.startswith("'=1+1 ")


def test_negative_numbers_stay_numbers() -> None:
    values = {key: {"value": -3.2, "source": "Open-Meteo"} for key in VALUE_HEADERS}
    row = exported(entry(snapshot={"minutes_after_onset": -2, "values": values}))
    for header in VALUE_HEADERS.values():
        assert row[header] == "-3.2" and float(row[header]) == -3.2
    assert row["snapshot_minutes_after_onset"] == "-2"


def test_every_column_is_either_free_text_or_known_not_to_be() -> None:
    """A new column has to be put on one side or the other."""
    fixed = {
        # Written by the integration: IDs, times, numbers, yes/no, choices
        # from a fixed list, and JSON (which starts with a bracket).
        "entry_id", "status", "onset", "aura_end", "created", "updated",
        "snapshot_taken_at", "snapshot_late", "snapshot_minutes_after_onset",
        "location_assumed", "travelling", "distance_km", "concluded_at",
        "concluded_by", "end_time_source", "pain_2h", "function_2h",
        "pain_after_dose", "function_after_dose", "back_to_normal_next_day",
        "checkins_count", "checkins",
    }  # fmt: skip
    fixed |= {field.key for field in FIELDS if field.kind != TEXT}
    fixed |= set(VALUE_HEADERS.values())
    assert not fixed & TEXT_COLUMNS
    assert fixed | TEXT_COLUMNS == set(COLUMNS)
    assert {field.key for field in FIELDS if field.kind == TEXT} <= TEXT_COLUMNS


# --- 2. learning from a long log ----------------------------------------------


def fit_the_slow_way(
    scores: dict, attacks: list[tuple[date, bool]], settings: Settings
) -> PersonFit:
    """fit_person with a plain check of every attack for every day."""
    every_day = {day for day, _ in attacks}

    def near(_days: list[date], day: date) -> bool:
        return any(abs((day - attack).days) <= 1 for attack in every_day)

    with patch("custom_components.migraine_barometer.patterns.near_any", near):
        return fit_person(scores, attacks, settings)


def random_scores(rng: random.Random, first: date, days: int) -> dict:
    return {
        first + timedelta(days=i): {
            group: rng.choice([None, 0.0, 0.0, 0.0, 0.4, 1.0]) for group in GROUPS
        }
        for i in range(days)
        if rng.random() > 0.05
    }


@pytest.mark.parametrize("seed", range(25))
def test_faster_learning_gives_identical_results(seed: int) -> None:
    rng = random.Random(seed)
    first = date(2023, 12, 1)
    scores = random_scores(rng, first, 500)
    # From no attacks to most days; some outside the history, some repeated.
    attacks = [
        (first + timedelta(days=rng.randrange(-20, 520)), rng.random() < 0.2)
        for _ in range(rng.choice([0, 1, 5, 12, 40, 120, 400]))
    ]
    settings = Settings(True, rng.choice([6, 10]), rng.choice(["subtle", "moderate"]))
    assert fit_person(scores, attacks, settings) == fit_the_slow_way(
        scores, attacks, settings
    )


class CountedDate(date):
    """A date that counts how often it's compared or subtracted."""

    count = 0

    def _counted(name: str):  # type: ignore[misc]  # noqa: N805
        original = getattr(date, name)

        def method(self: date, other: Any) -> Any:
            CountedDate.count += 1
            return original(self, other)

        return method

    __sub__ = _counted("__sub__")
    __rsub__ = _counted("__rsub__")
    __lt__ = _counted("__lt__")
    __le__ = _counted("__le__")
    __gt__ = _counted("__gt__")
    __ge__ = _counted("__ge__")


def test_learning_does_not_scan_every_attack_for_every_day() -> None:
    """300 attacks: a few comparisons per day checked, not hundreds."""
    first = date(2020, 1, 1)
    scores = {first + timedelta(days=i): {"fall_6h": 0.0} for i in range(1300)}
    days = [first + timedelta(days=4 * i) for i in range(300)]
    attacks = [(CountedDate(d.year, d.month, d.day), False) for d in days]
    CountedDate.count = 0
    assert fit_person(scores, attacks, Settings()).attacks_compared == 300
    assert CountedDate.count < 300 * 31 * 25


# --- 3. a place whose usual range is flat --------------------------------------


@pytest.mark.parametrize("ends", [(0.0, 0.0), (0.0, 0.001), (2.0, 2.0)])
def test_a_tiny_change_over_a_flat_range_earns_almost_nothing(
    ends: tuple[float, float],
) -> None:
    climate = Climate(fall_6h=ends, daily_fall=ends)
    move = ends[0] + 0.01
    found = pressure_fractions(0.0, move, move, None, climate)
    assert 0 <= found["fall_6h"] < 0.05  # type: ignore[operator]
    assert 0 <= found["daily_fall"] < 0.05  # type: ignore[operator]
    # A real fall still counts in full.
    found = pressure_fractions(0.0, 8.0, 8.0, None, climate)
    assert found["fall_6h"] == found["daily_fall"] == 1.0


def _one_winter_day(mean: float) -> Any:
    day = date(2026, 1, 10)
    return Mock(weather={day: (mean, 1000.0)}, moves={}, air_quality={}), day


def test_flat_temperatures_need_a_real_difference() -> None:
    climate = Climate(warm=(10.0, 10.0), cold=(10.0, 10.0))
    for mean, warm, cold in ((10.01, 0.02, 0.0), (9.99, 0.0, 0.02), (12, 1, 0), (8, 0, 1)):
        history, day = _one_winter_day(mean)
        found = past_points(history, day, 45.0, climate)
        assert found["warmth"] == pytest.approx(warm)
        assert found["winter_cold"] == pytest.approx(cold)


def test_an_ordinary_range_scores_as_before() -> None:
    climate = Climate(fall_6h=(2.0, 6.0), warm=(10.0, 14.0), cold=(2.0, -4.0))
    assert pressure_fractions(None, 4.0, None, None, climate)["fall_6h"] == 0.5
    history, day = _one_winter_day(12.0)
    assert past_points(history, day, 45.0, climate)["warmth"] == 0.5
    history, day = _one_winter_day(-1.0)
    assert past_points(history, day, 45.0, climate)["winter_cold"] == 0.5


# --- 4. hardening --------------------------------------------------------------


def test_a_score_that_is_not_a_number_has_no_label() -> None:
    assert label_for(math.nan) is None


async def _get(hass: HomeAssistant) -> OpenMeteoError:
    client = OpenMeteoClient(async_get_clientsession(hass))
    with pytest.raises(OpenMeteoError) as caught:
        await client.async_get_hourly(45.12345, 7.98765)
    return caught.value


async def test_an_answer_that_is_not_json_is_called_that(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """Such as a hotel Wi-Fi sign-in page, sent with HTTP status 200."""
    request = Mock(real_url=f"{API_URL}?latitude=45.12&longitude=7.99")
    aioclient_mock.get(
        API_URL,
        exc=aiohttp.ContentTypeError(request, (), status=200, message="text/html"),
    )
    error = await _get(hass)
    assert "JSON" in str(error) and "200" not in str(error)
    assert error.cause == "Answer wasn't JSON"
    assert "45.12" not in str(error)

    aioclient_mock.clear_requests()
    aioclient_mock.get(API_URL, text="<html>Sign in</html>")
    assert (await _get(hass)).cause == "Answer wasn't JSON"


async def test_a_real_http_error_still_gives_its_status(
    hass: HomeAssistant, aioclient_mock
) -> None:
    aioclient_mock.get(API_URL, status=503, text="<html>Down</html>")
    assert (await _get(hass)).cause == "Server error (HTTP 503)"


# --- 5. setup when Open-Meteo doesn't answer -----------------------------------


async def test_setup_waits_for_both_services_at_once(hass: HomeAssistant) -> None:
    """Weather and air quality are asked for together, so a service that
    doesn't answer holds setup up for the longer wait, not both added up."""
    waiting = 0
    both = asyncio.Event()

    async def no_answer(*_args: Any) -> None:
        nonlocal waiting
        waiting += 1
        if waiting == 2:
            both.set()
        try:
            async with asyncio.timeout(1):
                await both.wait()
        except TimeoutError:
            pytest.fail("One request waited for the other to finish")
        raise OpenMeteoError("Open-Meteo did not answer in time", "No answer in time")

    client = "custom_components.migraine_barometer.OpenMeteoClient"
    with (
        patch(f"{client}.async_get_hourly", side_effect=no_answer),
        patch(f"{client}.async_get_air_quality", side_effect=no_answer),
    ):
        entry_ = await setup_place(hass)
    assert waiting == 2
    assert entry_.runtime_data.weather.online.keys() == {"weather", "air_quality"}
