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

from .conftest import NOW
from .test_sensor import CHANGE, PRESSURE, RANGE, STATION_A, set_station, setup_tracker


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
    assert _value(hass, CHANGE.format(3)) == pytest.approx(-2.0)  # 1001 - 1003
    assert _value(hass, CHANGE.format(12)) == pytest.approx(-5.0)  # 1001 - 1006
    assert _value(hass, CHANGE.format(24)) == pytest.approx(-11.0)  # 1001 - 1012
    assert _value(hass, RANGE) == pytest.approx(11.0)  # 1012 down to 1001
    assert hass.states.get(CHANGE.format(48)).state == STATE_UNAVAILABLE


def _value(hass: HomeAssistant, entity_id: str) -> float:
    return float(hass.states.get(entity_id).state)
