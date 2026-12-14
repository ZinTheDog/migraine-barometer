"""Tests for the place's Online data sensor.

Everything is made up: the place "Home", the person "Alex", the spots.
"""

from datetime import timedelta

import pytest

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.migraine_barometer.const import CONF_USE_ONLINE
from custom_components.migraine_barometer.open_meteo import (
    AIR_QUALITY_API_URL,
    API_URL,
)
from custom_components.migraine_barometer.sensor import OnlineDataSensor

from .conftest import NOW, air_quality_payload, open_meteo_payload, person, setup_place

STATUS = "sensor.home_online_data"
PRESSURE = "sensor.home_pressure"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def answer(aioclient_mock, weather=None, air=None) -> None:
    """Answer both services: a payload, or an HTTP status for a failure."""
    aioclient_mock.clear_requests()
    if weather is None:
        aioclient_mock.get(API_URL, json=open_meteo_payload())
    else:
        aioclient_mock.get(API_URL, status=weather)
    if air is None:
        aioclient_mock.get(AIR_QUALITY_API_URL, json=air_quality_payload())
    else:
        aioclient_mock.get(AIR_QUALITY_API_URL, status=air)


async def refresh_place(hass: HomeAssistant, entry, service="weather") -> None:
    await entry.runtime_data.weather.online[service].async_refresh()
    await hass.async_block_till_done()


async def test_working_out_of_the_box(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await hass.config.async_set_time_zone("UTC")
    await setup_place(hass)

    state = hass.states.get(STATUS)
    assert state.state == "working"
    assert state.attributes["away_spots_failing"] == 0
    assert "message" not in state.attributes
    assert "since" not in state.attributes
    entry = er.async_get(hass).async_get(STATUS)
    assert entry.entity_category == er.EntityCategory.DIAGNOSTIC
    assert state.attributes["options"] == ["working", "failing", "off"]


async def test_off_when_online_data_is_off(hass: HomeAssistant, frozen) -> None:
    await setup_place(hass, **{CONF_USE_ONLINE: False})
    assert hass.states.get(STATUS).state == "off"


async def test_failing_says_why_and_recovers(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    """Weather down with HTTP 503."""
    await hass.config.async_set_time_zone("UTC")
    answer(aioclient_mock)
    entry = await setup_place(hass)

    frozen.tick(timedelta(hours=2))  # 14:05 in the example; 14:00 here
    answer(aioclient_mock, weather=503)
    await refresh_place(hass, entry)

    state = hass.states.get(STATUS)
    assert state.state == "failing"
    assert hass.states.get(PRESSURE).state == STATE_UNAVAILABLE
    attrs = state.attributes
    assert attrs["error"] == "Server error (HTTP 503)"
    assert attrs["since"] == "2026-03-01T14:00:00+00:00"
    assert attrs["next_try"] == "2026-03-01T14:10:00+00:00"  # first retry: 10 min
    for name in ("pressure", "surface pressure", "temperature", "pressure forecast"):
        assert name in attrs["affected"]
    assert "PM2.5" not in attrs["affected"]  # air quality still answers
    assert attrs["message"].startswith(
        "Open-Meteo weather down since 14:00 — Server error (HTTP 503). "
        "Trying again at 14:10. Unavailable now: pressure, surface pressure,"
    )
    assert "Tip: pick a weather entity under Configure" in attrs["message"]
    assert "45.1" not in str(attrs) and "latitude" not in str(attrs)

    # A second failure keeps the state and the start of the outage; only
    # the next try moves (the wait doubles).
    frozen.tick(timedelta(minutes=10))
    await refresh_place(hass, entry)
    attrs = hass.states.get(STATUS).attributes
    assert hass.states.get(STATUS).state == "failing"
    assert attrs["since"] == "2026-03-01T14:00:00+00:00"
    assert attrs["next_try"] == "2026-03-01T14:30:00+00:00"

    # Recovery clears the details.
    frozen.tick(timedelta(minutes=20))
    answer(aioclient_mock)
    await refresh_place(hass, entry)
    state = hass.states.get(STATUS)
    assert state.state == "working"
    assert "error" not in state.attributes and "message" not in state.attributes


@pytest.mark.parametrize(
    ("status", "error"),
    [(429, "Too many requests (HTTP 429)"), (400, "Request refused (HTTP 400)")],
)
async def test_air_quality_failure_names_its_measures(
    hass: HomeAssistant, frozen, aioclient_mock, status, error
) -> None:
    await hass.config.async_set_time_zone("UTC")
    answer(aioclient_mock)
    entry = await setup_place(hass)

    answer(aioclient_mock, air=status)
    await refresh_place(hass, entry, "air_quality")

    attrs = hass.states.get(STATUS).attributes
    assert attrs["error"] == error
    assert attrs["affected"] == ["PM2.5", "nitrogen dioxide", "ozone"]
    assert attrs["message"].startswith("Open-Meteo air quality down since 12:00")
    assert "Tip:" not in attrs["message"]


async def test_travelling_spots_are_only_counted(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    """A traveller's failing spot is a count; never where it is or who."""
    await hass.config.async_set_time_zone("UTC")
    answer(aioclient_mock)
    entry = await setup_place(
        hass, [person("Alex", person_entity="person.alex")]
    )
    answer(aioclient_mock, weather=503)
    hass.states.async_set("person.alex", "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    await entry.runtime_data.weather.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(STATUS)
    # The place's own data is still the earlier good answer.
    assert state.state == "working"
    assert state.attributes["away_spots_failing"] == 1
    assert "1 spot outside the home area" in state.attributes["message"]
    assert "Alex" not in str(state.attributes)
    assert "33.4" not in str(state.attributes)


def test_retry_details_stay_out_of_the_database() -> None:
    assert {"next_try", "message"} <= OnlineDataSensor._unrecorded_attributes
