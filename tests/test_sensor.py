"""Tests for the place's pressure entities: sources, fallback, units, windows.

Sensor names, entity IDs and values are all made up.
"""

from datetime import timedelta

import pytest

from homeassistant.const import ATTR_ATTRIBUTION, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.migraine_barometer.const import (
    CONF_PRESSURE_SENSORS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
)
from custom_components.migraine_barometer.open_meteo import AIR_QUALITY_API_URL, API_URL

from .conftest import NOW, place_value, setup_place

PRESSURE = "sensor.home_pressure"
CHANGE = "sensor.home_pressure_change_{}_h"
FORECAST = "sensor.home_forecast_pressure_change_next_24_h"
SOURCE = "sensor.home_weather_source"
ALL = [PRESSURE, CHANGE.format(24), FORECAST, SOURCE]

STATION_A = "sensor.fake_station_a"
STATION_B = "sensor.fake_station_b"
WEATHER = "weather.fake_forecast"


def set_station(hass, entity_id, value, unit="hPa", name=None):
    hass.states.async_set(
        entity_id,
        value,
        {
            "unit_of_measurement": unit,
            "device_class": "atmospheric_pressure",
            "friendly_name": name or entity_id.split(".")[1].replace("_", " ").title(),
        },
    )


def set_weather(hass, pressure, unit="hPa", state="cloudy"):
    hass.states.async_set(
        WEATHER,
        state,
        {"pressure": pressure, "pressure_unit": unit, "friendly_name": "Fake forecast"},
    )


async def setup_tracker(hass: HomeAssistant, **options) -> MockConfigEntry:
    return await setup_place(hass, **options)


def value(hass, entity_id) -> float:
    return float(hass.states.get(entity_id).state)


async def test_works_out_of_the_box_on_open_meteo(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """With no sensors picked, everything comes from Open-Meteo."""
    freezer.move_to(NOW)
    await setup_tracker(hass)

    assert value(hass, PRESSURE) == pytest.approx(1010.0)
    for hours in (3, 6, 12, 24, 48):
        # Synthetic data rises 0.5 hPa per hour.
        assert place_value(hass, "pressure", f"change_{hours}h") == pytest.approx(
            0.5 * hours
        )
    assert value(hass, CHANGE.format(24)) == pytest.approx(12.0)
    assert place_value(hass, "pressure", "range_24h") == pytest.approx(12.0)
    assert value(hass, FORECAST) == pytest.approx(12.0)
    assert hass.states.get(SOURCE).state == "Open-Meteo (~1 km)"

    attrs = hass.states.get(PRESSURE).attributes
    assert attrs["source"] == "Open-Meteo (~1 km)"
    assert attrs["pressure_type"] == "mean sea level"
    assert attrs["unit_of_measurement"] == "hPa"
    assert attrs[ATTR_ATTRIBUTION] == "Weather data by Open-Meteo.com"


async def test_open_meteo_failure_is_unavailable_not_zero(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW)
    aioclient_mock.get(API_URL, status=500)
    aioclient_mock.get(AIR_QUALITY_API_URL, status=500)
    entry = await setup_tracker(hass)

    assert entry.state.name == "LOADED"
    for entity_id in ALL:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id


async def test_no_online_requests_when_switched_off(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW)
    await setup_tracker(hass, **{CONF_USE_ONLINE: False})

    assert aioclient_mock.call_count == 0
    for entity_id in ALL:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id


async def test_inhg_sensor_is_converted_to_hpa(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    freezer.move_to(NOW)
    set_station(hass, STATION_A, "29.92", unit="inHg", name="Fake station A")
    await setup_tracker(hass, **{CONF_PRESSURE_SENSORS: [STATION_A]})

    assert value(hass, PRESSURE) == pytest.approx(1013.21, abs=0.01)
    attrs = hass.states.get(PRESSURE).attributes
    assert attrs["source"] == "Sensor: Fake station A"
    assert attrs["source_entity_id"] == STATION_A
    assert "pressure_type" not in attrs
    assert ATTR_ATTRIBUTION not in attrs
    # The forecast still comes from Open-Meteo, and says so.
    assert value(hass, FORECAST) == pytest.approx(12.0)
    assert hass.states.get(FORECAST).attributes["source"] == "Open-Meteo (~1 km)"


async def test_fallback_order_and_switch_back(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """Sensors in order, then the weather entity, then Open-Meteo."""
    freezer.move_to(NOW)
    set_station(hass, STATION_A, "1001.0")
    set_station(hass, STATION_B, "1002.0")
    set_weather(hass, 1003.0)
    await setup_tracker(
        hass,
        **{CONF_PRESSURE_SENSORS: [STATION_A, STATION_B], CONF_WEATHER_ENTITY: WEATHER},
    )

    async def check(expected_value, expected_source):
        await hass.async_block_till_done()
        assert value(hass, PRESSURE) == pytest.approx(expected_value)
        assert hass.states.get(SOURCE).state == expected_source

    await check(1001.0, "Sensor: Fake Station A")
    hass.states.async_set(STATION_A, STATE_UNAVAILABLE)
    await check(1002.0, "Sensor: Fake Station B")
    hass.states.async_set(STATION_B, "unknown")
    await check(1003.0, "Weather entity: Fake forecast")
    set_weather(hass, 1003.0, state=STATE_UNAVAILABLE)
    await check(1010.0, "Open-Meteo (~1 km)")
    set_station(hass, STATION_A, "1001.5")
    await check(1001.5, "Sensor: Fake Station A")


async def test_sensor_windows_from_live_changes(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """Windows use the sensor's own history and never mix in other sources."""
    freezer.move_to(NOW - timedelta(hours=4))
    set_station(hass, STATION_A, "1000.0")
    await setup_tracker(
        hass, **{CONF_PRESSURE_SENSORS: [STATION_A], CONF_USE_ONLINE: False}
    )

    freezer.move_to(NOW - timedelta(hours=1))
    set_station(hass, STATION_A, "1008.0")
    freezer.move_to(NOW)
    set_station(hass, STATION_A, "1004.0")
    await hass.async_block_till_done()

    assert place_value(hass, "pressure", "change_3h") == pytest.approx(4.0)
    # Only 4 hours of history: longer windows are unknown, not 0.
    for hours in (6, 12, 24, 48):
        assert place_value(hass, "pressure", f"change_{hours}h") is None
    assert hass.states.get(CHANGE.format(24)).state == STATE_UNAVAILABLE
    assert place_value(hass, "pressure", "range_24h") is None
    assert hass.states.get(FORECAST).state == STATE_UNAVAILABLE

