"""Shared test setup and synthetic data.

Home Assistant's test harness ignores custom_components/ unless told
otherwise, so this turns custom integrations on for every test. No test
touches the real network: Open-Meteo is mocked with aioclient_mock.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import patch

import pytest

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL, UrlManager
from homeassistant.core import HomeAssistant

from custom_components.migraine_barometer.open_meteo import (
    AIR_QUALITY_API_URL,
    API_URL,
)

# A made-up moment, exactly on the hour.
NOW = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)

# A made-up home location; the client should send it rounded to 2 decimals.
FAKE_LATITUDE = 45.12345
FAKE_LONGITUDE = 7.98765

# Synthetic Open-Meteo pressure: a straight line rising 0.5 hPa per hour and
# reading exactly 1010 hPa at NOW. So any N-hour change is 0.5 * N hPa.
BASE_HPA = 1010.0
SLOPE_HPA_PER_HOUR = 0.5

# Synthetic temperature rises 0.25 °C per hour from 10 °C at NOW; humidity
# is a flat 70 %. Gusts are 20 km/h, with a 55 km/h gust 5 hours ago and a
# 90 km/h one 30 hours ago (outside the 24 h window).
BASE_C = 10.0
SLOPE_C_PER_HOUR = 0.25
GUSTS = {-5: 55.0, -30: 90.0}

# Synthetic model elevation Open-Meteo reports for every spot, in metres.
OPEN_METEO_ELEVATION = 250.0


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Let tests load integrations from custom_components/."""
    return


@pytest.fixture(autouse=True)
def no_history_download(request):
    """The forecast card's history download is off unless a test asks for
    it (mark it with @pytest.mark.history), so other tests' request counts
    stay as they were."""
    if request.node.get_closest_marker("history"):
        yield
        return
    with patch(
        "custom_components.migraine_barometer.climate_history.ClimateHistory.async_start"
    ):
        yield


@pytest.fixture
def hass(hass: HomeAssistant) -> HomeAssistant:
    """Home Assistant with a stand-in for its frontend.

    The integration needs the frontend to add its cards to. The real one is
    a big separate package that the tests don't install; all they need is
    its list of scripts. The cards are checked by hand in a real Home
    Assistant.
    """
    hass.data[DATA_EXTRA_MODULE_URL] = UrlManager(lambda change, url: None, [])
    hass.config.components.add("frontend")
    return hass


async def set_fake_home(hass: HomeAssistant) -> None:
    """Put the test Home Assistant at a made-up location.

    A helper, not an autouse fixture: the recorder fixture must start
    before the hass fixture, and an autouse fixture would start hass first.
    """
    await hass.config.async_update(latitude=FAKE_LATITUDE, longitude=FAKE_LONGITUDE)


def open_meteo_payload(
    now: datetime = NOW, pressure_unit: str = "hPa", **overrides: Any
) -> dict[str, Any]:
    """Build a synthetic Open-Meteo response: 48 h back, 48 h ahead."""
    hours = range(-48, 48)
    start = int(now.timestamp())
    payload: dict[str, Any] = {
        "latitude": 45.12,
        "longitude": 7.99,
        "elevation": OPEN_METEO_ELEVATION,
        "hourly_units": {
            "time": "unixtime",
            "pressure_msl": pressure_unit,
            "surface_pressure": pressure_unit,
            "temperature_2m": "°C",
            "relative_humidity_2m": "%",
            "wind_gusts_10m": "km/h",
            "sunshine_duration": "s",
            "shortwave_radiation": "W/m²",
        },
        "hourly": {
            "time": [start + h * 3600 for h in hours],
            "pressure_msl": [BASE_HPA + SLOPE_HPA_PER_HOUR * h for h in hours],
            "surface_pressure": [BASE_HPA - 30 + SLOPE_HPA_PER_HOUR * h for h in hours],
            "temperature_2m": [BASE_C + SLOPE_C_PER_HOUR * h for h in hours],
            "relative_humidity_2m": [70 for _ in hours],
            "wind_gusts_10m": [GUSTS.get(h, 20.0) for h in hours],
            # Sunshine: 1800 s in each of the 12 hours ending 06:00-17:00
            # UTC (6 h a day); radiation 200 W/m² then, 0 otherwise.
            "sunshine_duration": [
                1800.0 if 6 <= (start // 3600 + h) % 24 <= 17 else 0.0 for h in hours
            ],
            "shortwave_radiation": [
                200.0 if 6 <= (start // 3600 + h) % 24 <= 17 else 0.0 for h in hours
            ],
        },
    }
    payload.update(overrides)
    return payload


# Synthetic air quality: flat PM2.5 10, NO2 20 and ozone 60 µg/m³, except
# PM2.5 reads 30 from 12:00 to 24:00 UTC the day before NOW.
PM25_BASE = 10.0
PM25_HIGH = 30.0


def air_quality_payload(now: datetime = NOW, no2_unit: str = "μg/m³") -> dict[str, Any]:
    """Build a synthetic Open-Meteo air quality response: 48 h back, 24 ahead."""
    hours = range(-48, 24)
    start = int(now.timestamp())
    return {
        "latitude": 45.12,
        "longitude": 7.99,
        "hourly_units": {
            "time": "unixtime",
            "pm2_5": "μg/m³",
            "nitrogen_dioxide": no2_unit,
            "ozone": "μg/m³",
        },
        "hourly": {
            "time": [start + h * 3600 for h in hours],
            "pm2_5": [PM25_HIGH if -24 <= h <= -12 else PM25_BASE for h in hours],
            "nitrogen_dioxide": [20.0 for _ in hours],
            "ozone": [60.0 for _ in hours],
        },
    }


def weather_calls(aioclient_mock) -> list:
    """Requests made to the Open-Meteo weather (forecast) service."""
    return [c for c in aioclient_mock.mock_calls if str(c[1]).startswith(API_URL)]


def air_quality_calls(aioclient_mock) -> list:
    """Requests made to the Open-Meteo air quality service."""
    return [
        c for c in aioclient_mock.mock_calls if str(c[1]).startswith(AIR_QUALITY_API_URL)
    ]


@pytest.fixture
def mock_open_meteo(aioclient_mock):
    """Answer Open-Meteo requests (both services) with synthetic payloads."""
    aioclient_mock.get(API_URL, json=open_meteo_payload())
    aioclient_mock.get(AIR_QUALITY_API_URL, json=air_quality_payload())
    return aioclient_mock


def person(name: str, **data: str) -> dict[str, Any]:
    """Sub-entry data for a made-up person."""
    return {
        "data": {"name": name, **data},
        "subentry_type": "person",
        "title": name,
        "unique_id": name.lower(),
    }


async def setup_place(
    hass: HomeAssistant, people: list[dict[str, Any]] | None = None, **options: Any
):
    """Add and set up a place called "Home", with optional people."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    await set_fake_home(hass)
    entry = MockConfigEntry(
        domain="migraine_barometer",
        title="Home",
        unique_id="home",
        version=2,
        minor_version=2,
        data={"name": "Home", "zone": "zone.home"},
        options=options,
        subentries_data=people or [],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def place_value(hass: HomeAssistant, measure: str, name: str) -> float | None:
    """A value the place works out, such as a pressure window that's saved
    with each attack but isn't an entity."""
    entry = hass.config_entries.async_entries("migraine_barometer")[0]
    return entry.runtime_data.weather.data.value(measure, name)
