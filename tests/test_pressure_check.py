"""The warning for a station pressure sensor picked as a sea-level one.

Setup and Configure warn, and let the user carry on. The synthetic home is
300 m up, where station pressure is about 35 hPa under sea level.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.migraine_barometer.const import DOMAIN
from custom_components.migraine_barometer.open_meteo import API_URL
from custom_components.migraine_barometer.pressure_check import (
    CHECK_TIMEOUT,
    looks_like_station,
    station_pressure,
)

from .conftest import (
    BASE_HPA,
    NOW,
    open_meteo_payload,
    set_fake_home,
    setup_place,
    weather_calls,
)

SENSOR = "sensor.synthetic_pressure"
ELEVATION = 300
# The mock sea-level pressure is 1010 hPa at NOW.
STATION = 974.5


@pytest.fixture(autouse=True)
async def _home(hass: HomeAssistant, freezer):
    freezer.move_to(NOW)
    await set_fake_home(hass)
    await hass.config.async_update(elevation=ELEVATION)


def _sensor(hass: HomeAssistant, state: Any, unit: str = "hPa") -> None:
    hass.states.async_set(
        SENSOR,
        str(state),
        {
            "friendly_name": "Synthetic pressure",
            "device_class": "atmospheric_pressure",
            "unit_of_measurement": unit,
        },
    )


async def _submit_sources(hass: HomeAssistant, **extra: Any):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"name": "Home"}
    )
    return await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"pressure_sensors": [SENSOR], "use_online": True, **extra},
    )


def _assert_warns(result) -> None:
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "station_pressure"
    assert result["description_placeholders"] == {"sensors": "Synthetic pressure"}


async def _assert_quiet(hass: HomeAssistant, result) -> None:
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["pressure_sensors"] == [SENSOR]
    await hass.async_block_till_done()


def test_station_pressure_formula() -> None:
    # Standard atmosphere: 898.76 hPa at 1000 m, from 1013.25 hPa at sea level.
    assert station_pressure(1013.25, 1000) == pytest.approx(898.76, abs=0.05)
    assert station_pressure(1013.25, 0) == 1013.25


@pytest.mark.parametrize(
    ("reading", "elevation", "expected"),
    [
        (974.5, 300, True),  # station pressure
        (968.0, 300, True),  # a bit under it
        (1010.0, 300, False),  # sea level
        (992.0, 300, False),  # in between: not clear enough
        (600.0, 300, False),  # neither: some other fault
        (1007.6, 20, False),  # near sea level, too close to judge
        (1004.0, 45, True),  # just over the smallest gap
        (1006.0, 35, False),  # just under it
    ],
)
def test_looks_like_station(reading: float, elevation: float, expected: bool) -> None:
    assert looks_like_station(reading, BASE_HPA, elevation) is expected


@pytest.mark.parametrize(
    ("state", "unit"), [(STATION, "hPa"), (28.78, "inHg"), (97450, "Pa")]
)
async def test_station_sensor_warns_and_can_be_kept(
    hass: HomeAssistant, mock_open_meteo, state: float, unit: str
) -> None:
    _sensor(hass, state, unit)

    result = await _submit_sources(hass)

    _assert_warns(result)
    assert result["menu_options"] == ["sources", "keep_sensors"]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "keep_sensors"}
    )
    await _assert_quiet(hass, result)


async def test_station_warning_can_go_back_to_the_sensors(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    _sensor(hass, STATION)
    result = await _submit_sources(hass)

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "sources"}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "sources"
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description and "suggested_value" in key.description
    }
    assert suggested["pressure_sensors"] == [SENSOR]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {"surface_pressure_sensors": [SENSOR], "use_online": True},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["surface_pressure_sensors"] == [SENSOR]
    assert result["options"]["pressure_sensors"] == []
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("state", "unit"),
    [
        (1010.0, "hPa"),
        (29.83, "inHg"),
        ("unavailable", "hPa"),
        ("unknown", "hPa"),
        (STATION, "bananas"),
    ],
)
async def test_quiet_for_a_correct_or_unreadable_sensor(
    hass: HomeAssistant, mock_open_meteo, state: Any, unit: str
) -> None:
    _sensor(hass, state, unit)

    await _assert_quiet(hass, await _submit_sources(hass))


async def test_quiet_near_sea_level(hass: HomeAssistant, mock_open_meteo) -> None:
    await hass.config.async_update(elevation=20)
    _sensor(hass, 1007.6)

    await _assert_quiet(hass, await _submit_sources(hass))


async def test_quiet_for_a_stale_reading(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    freezer.move_to(NOW - timedelta(hours=3))
    _sensor(hass, STATION)
    freezer.move_to(NOW)

    await _assert_quiet(hass, await _submit_sources(hass))


async def test_without_a_set_elevation_the_model_one_is_used(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    await hass.config.async_update(elevation=0)
    _sensor(hass, 980.3)  # station pressure at the model's 250 m

    _assert_warns(await _submit_sources(hass))


async def test_quiet_with_no_elevation_at_all(
    hass: HomeAssistant, aioclient_mock
) -> None:
    await hass.config.async_update(elevation=0)
    aioclient_mock.get(API_URL, json=open_meteo_payload(elevation=None))
    _sensor(hass, STATION)

    await _assert_quiet(hass, await _submit_sources(hass))


@pytest.mark.parametrize(
    "answer",
    [
        {"exc": aiohttp.ClientError()},
        {"exc": TimeoutError()},
        {"exc": RuntimeError("unexpected")},
        {"status": 500},
        {"json": {"nothing": "useful"}},
        # Data that ends long before now.
        {"json": open_meteo_payload(NOW - timedelta(days=30))},
    ],
)
async def test_quiet_when_online_data_fails(
    hass: HomeAssistant, aioclient_mock, answer: dict[str, Any]
) -> None:
    aioclient_mock.get(API_URL, **answer)
    _sensor(hass, STATION)

    await _assert_quiet(hass, await _submit_sources(hass))


async def test_a_slow_answer_does_not_hang_setup(
    hass: HomeAssistant, freezer
) -> None:
    asked = asyncio.Event()

    async def never(*args: Any) -> None:
        asked.set()
        await asyncio.Event().wait()

    _sensor(hass, STATION)
    with (
        patch(
            "custom_components.migraine_barometer.open_meteo.OpenMeteoClient"
            ".async_get_hourly",
            never,
        ),
        patch(
            "custom_components.migraine_barometer.async_setup_entry", return_value=True
        ),
    ):
        submit = asyncio.create_task(_submit_sources(hass))
        await asked.wait()
        freezer.tick(timedelta(seconds=CHECK_TIMEOUT + 1))
        await _assert_quiet(hass, await submit)


async def test_nothing_is_asked_with_online_data_off(
    hass: HomeAssistant, aioclient_mock
) -> None:
    _sensor(hass, STATION)

    await _assert_quiet(hass, await _submit_sources(hass, use_online=False))
    assert not weather_calls(aioclient_mock)


@pytest.mark.parametrize(("state", "warns"), [(STATION, True), (1010.0, False)])
async def test_configure_warns_too(
    hass: HomeAssistant, mock_open_meteo, state: float, warns: bool
) -> None:
    await hass.config.async_update(elevation=ELEVATION)
    entry = await setup_place(hass, use_online=True)
    await hass.config.async_update(elevation=ELEVATION)
    _sensor(hass, state)
    result = await hass.config_entries.options.async_init(entry.entry_id)

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "pressure_sensors": [SENSOR],
            "use_online": True,
            "travel_radius_km": 40,
            "lightning_window_hours": 3,
        },
    )

    if warns:
        _assert_warns(result)
        assert result["menu_options"] == ["init", "keep_sensors"]
        assert entry.options.get("pressure_sensors") is None
        # Back to the form, with what was entered still there.
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "init"}
        )
        suggested = {
            str(key): key.description["suggested_value"]
            for key in result["data_schema"].schema
            if key.description and "suggested_value" in key.description
        }
        assert suggested["pressure_sensors"] == [SENSOR]
        assert suggested["travel_radius_km"] == 40
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                "pressure_sensors": [SENSOR],
                "use_online": True,
                "travel_radius_km": 40,
                "lightning_window_hours": 3,
            },
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "keep_sensors"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["pressure_sensors"] == [SENSOR]
    assert entry.options["travel_radius_km"] == 40
    await hass.async_block_till_done()
