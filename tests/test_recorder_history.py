"""Pressure windows built from recorder history (e.g. after a restart).

In its own file because the recorder must start before Home Assistant does,
so this file's version of the autouse fixture asks for the recorder first.
"""

from datetime import timedelta

import pytest

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.migraine_barometer.const import (
    CONF_PRESSURE_SENSORS,
    CONF_USE_ONLINE,
)

from .conftest import NOW, place_value
from .test_sensor import CHANGE, PRESSURE, STATION_A, set_station, setup_tracker


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations):
    """Start the recorder, then allow custom integrations."""
    return


async def test_sensor_windows_from_recorder_history(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """History recorded before setup (e.g. before a restart) is used."""
    readings = [(-30, "1012.0"), (-20, "1006.0"), (-7, "1003.0"), (-2, "1001.0")]
    for hours_ago, reading in readings:
        freezer.move_to(NOW + timedelta(hours=hours_ago))
        set_station(hass, STATION_A, reading)
        await async_wait_recording_done(hass)

    freezer.move_to(NOW)
    await setup_tracker(
        hass, **{CONF_PRESSURE_SENSORS: [STATION_A], CONF_USE_ONLINE: False}
    )

    assert _value(hass, PRESSURE) == pytest.approx(1001.0)
    assert place_value(hass, "pressure", "change_3h") == pytest.approx(-2.0)  # 1001 - 1003
    assert place_value(hass, "pressure", "change_12h") == pytest.approx(-5.0)  # 1001 - 1006
    assert _value(hass, CHANGE.format(24)) == pytest.approx(-11.0)  # 1001 - 1012
    assert place_value(hass, "pressure", "range_24h") == pytest.approx(11.0)  # 1012 down to 1001
    assert place_value(hass, "pressure", "change_48h") is None


def _value(hass: HomeAssistant, entity_id: str) -> float:
    return float(hass.states.get(entity_id).state)


async def test_pressure_where_you_are_remembers_a_trip_over_a_restart(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """Away since an hour ago; after a reload it still knows when the
    person got there, so windows keep counting the change from the trip."""
    from .conftest import person, setup_place

    freezer.move_to(NOW - timedelta(hours=1))
    hass.states.async_set("person.alex", "not_home", {"latitude": -33.4567, "longitude": 151.2345})
    entry = await setup_place(hass, people=[person("Alex", person_entity="person.alex")])
    where = "sensor.alex_pressure_where_you_are"
    since = hass.states.get(where).attributes["since"]
    assert hass.states.get(where).attributes["at"] == "away"
    await async_wait_recording_done(hass)

    freezer.move_to(NOW)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(where).attributes["since"] == since


async def test_a_broken_recorder_read_does_not_stop_setup(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """If reading Pressure where you are's history fails (a busy or broken
    database), the place still loads and a new record starts."""
    from unittest.mock import patch

    from homeassistant.config_entries import ConfigEntryState

    from .conftest import person, setup_place

    freezer.move_to(NOW - timedelta(hours=1))
    hass.states.async_set("person.alex", "not_home", {"latitude": -33.4567, "longitude": 151.2345})
    entry = await setup_place(hass, people=[person("Alex", person_entity="person.alex")])
    where = "sensor.alex_pressure_where_you_are"
    since = hass.states.get(where).attributes["since"]
    await async_wait_recording_done(hass)

    freezer.move_to(NOW)
    with patch(
        "homeassistant.components.recorder.history.get_significant_states",
        side_effect=RuntimeError("database is locked"),
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    state = hass.states.get(where)
    assert state.attributes["at"] == "away"
    assert state.attributes["since"] != since  # a new record


async def test_old_impossible_readings_are_dropped_from_history(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """A sensor's faults that were already recorded don't count either."""
    for hours_ago, reading in [(-20, "1006.0"), (-10, "0.0"), (-9.9, "1004.0"),
                               (-5, "65535"), (-4.9, "1003.0"), (-1, "1001.0")]:
        freezer.move_to(NOW + timedelta(hours=hours_ago))
        set_station(hass, STATION_A, reading)
        await async_wait_recording_done(hass)

    freezer.move_to(NOW)
    await setup_tracker(
        hass, **{CONF_PRESSURE_SENSORS: [STATION_A], CONF_USE_ONLINE: False}
    )
    assert _value(hass, PRESSURE) == pytest.approx(1001.0)
    assert place_value(hass, "pressure", "change_3h") == pytest.approx(-2.0)
    history = hass.config_entries.async_entries("migraine_barometer")[0]
    (points,) = [
        p for p in history.runtime_data.weather._history.values() if p
    ]
    assert {v for _, v in points if v is not None} == {1006.0, 1004.0, 1003.0, 1001.0}


def test_recorded_pressure_where_you_are_drops_faults() -> None:
    """A 0 already recorded in Pressure where you are, from a sensor's fault."""
    from homeassistant.core import State

    from custom_components.migraine_barometer.person import _read_hpa

    def read(value: str, unit: str | None = "hPa") -> float | None:
        return _read_hpa(State("sensor.made_up", value, {"unit_of_measurement": unit}))

    assert read("0.0") is None
    assert read("0", "inHg") is None
    assert read("unavailable") is None
    assert read("1000", "nonsense") is None
    assert read("980.5") == 980.5
    assert read("980.5", None) == 980.5
    assert read("29.92", "inHg") == pytest.approx(1013.2, abs=0.1)
