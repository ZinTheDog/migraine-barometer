"""Tests for air quality: PM2.5, nitrogen dioxide and ozone.

Sensor names, entity IDs and values are all made up. Synthetic Open-Meteo
air quality is in conftest.py.
"""

from datetime import timedelta
from urllib.parse import parse_qs

import pytest

from homeassistant.const import ATTR_ATTRIBUTION, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from custom_components.migraine_barometer.const import (
    CONF_OZONE_SENSORS,
    CONF_PM25_SENSORS,
    CONF_USE_ONLINE,
)

from .conftest import NOW, air_quality_calls, person, setup_place

PM25 = "sensor.home_pm2_5"
PM25_YESTERDAY = "sensor.home_pm2_5_previous_day_average"
NO2 = "sensor.home_nitrogen_dioxide"
NO2_YESTERDAY = "sensor.home_nitrogen_dioxide_previous_day_average"
OZONE = "sensor.home_ozone"
OZONE_YESTERDAY = "sensor.home_ozone_previous_day_average"
ALL = [PM25, PM25_YESTERDAY, NO2, NO2_YESTERDAY, OZONE, OZONE_YESTERDAY]
AQ_LABEL = "Open-Meteo air quality (CAMS)"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def value(hass, entity_id) -> float:
    return float(hass.states.get(entity_id).state)


def source(hass, entity_id) -> str:
    return hass.states.get(entity_id).attributes["source"]


def set_sensor(hass, entity_id, value, unit, device_class):
    hass.states.async_set(
        entity_id,
        value,
        {
            "unit_of_measurement": unit,
            "device_class": device_class,
            "friendly_name": entity_id.split(".")[1].replace("_", " ").title(),
        },
    )


async def test_air_quality_out_of_the_box(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await hass.config.async_set_time_zone("UTC")
    await setup_place(hass)

    assert value(hass, PM25) == pytest.approx(10.0)
    assert value(hass, NO2) == pytest.approx(20.0)
    assert value(hass, OZONE) == pytest.approx(60.0)
    assert value(hass, NO2_YESTERDAY) == pytest.approx(20.0)
    for entity_id in ALL:
        state = hass.states.get(entity_id)
        assert state.attributes["source"] == AQ_LABEL
        assert "Copernicus" in state.attributes[ATTR_ATTRIBUTION]
        assert state.attributes["unit_of_measurement"] == "μg/m³"


@pytest.mark.parametrize(
    ("time_zone", "expected"),
    [
        # Yesterday = 28 Feb 00:00-24:00 UTC: 11 h at 10, 1 h rising to 30,
        # 12 h at 30.
        ("UTC", (11 * 10 + 1 * 20 + 12 * 30) / 24),
        # 13 h ahead of UTC: yesterday (1 Mar local) runs 11:00-11:00 UTC,
        # so it catches the rise, 12 h at 30, the fall, and 10 h at 10.
        ("Pacific/Auckland", (1 * 20 + 12 * 30 + 1 * 20 + 10 * 10) / 24),
    ],
)
async def test_previous_day_average_uses_local_midnight(
    hass: HomeAssistant, frozen, mock_open_meteo, time_zone, expected
) -> None:
    await hass.config.async_set_time_zone(time_zone)
    await setup_place(hass)

    assert value(hass, PM25_YESTERDAY) == pytest.approx(expected)


async def test_previous_day_average_from_own_sensor(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    await hass.config.async_set_time_zone("UTC")
    own = "sensor.fake_pm25"
    # From just before yesterday's midnight: 10, then 40 from 18:00.
    freezer.move_to(NOW - timedelta(hours=37))
    set_sensor(hass, own, "10", "μg/m³", "pm25")
    await setup_place(hass, **{CONF_PM25_SENSORS: [own]})
    freezer.move_to(NOW - timedelta(hours=18))
    set_sensor(hass, own, "40", "μg/m³", "pm25")
    freezer.move_to(NOW)
    set_sensor(hass, own, "25", "μg/m³", "pm25")
    await hass.async_block_till_done()

    assert value(hass, PM25) == pytest.approx(25.0)
    assert value(hass, PM25_YESTERDAY) == pytest.approx((18 * 10 + 6 * 40) / 24)
    assert source(hass, PM25_YESTERDAY) == "Sensor: Fake Pm25"


async def test_each_pollutant_falls_back_on_its_own(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """A PM2.5-only air quality sensor: NO2 and ozone come from online data."""
    own = "sensor.fake_pm25"
    set_sensor(hass, own, "7", "µg/m³", "pm25")  # micro sign: accepted
    await setup_place(hass, **{CONF_PM25_SENSORS: [own]})

    assert value(hass, PM25) == pytest.approx(7.0)
    assert source(hass, PM25) == "Sensor: Fake Pm25"
    assert ATTR_ATTRIBUTION not in hass.states.get(PM25).attributes
    assert source(hass, NO2) == AQ_LABEL
    assert source(hass, OZONE) == AQ_LABEL

    hass.states.async_set(own, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert value(hass, PM25) == pytest.approx(10.0)
    assert source(hass, PM25) == AQ_LABEL


async def test_ppb_ozone_sensor_is_converted(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """HA's own converter turns ppb into µg/m³ (at 20 °C, 1 atm)."""
    own = "sensor.fake_ozone"
    set_sensor(hass, own, "30", "ppb", "ozone")
    await setup_place(hass, **{CONF_OZONE_SENSORS: [own]})

    assert value(hass, OZONE) == pytest.approx(59.86, abs=0.01)
    assert source(hass, OZONE) == "Sensor: Fake Ozone"


async def test_no_air_quality_requests_when_online_is_off(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    await setup_place(hass, **{CONF_USE_ONLINE: False})

    assert aioclient_mock.call_count == 0
    for entity_id in ALL:
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE


async def test_travellers_at_one_spot_share_one_request_per_hour(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.states.async_set("person.alex", "not_home", AWAY_SPOT)
    hass.states.async_set("person.jordan", "not_home", AWAY_SPOT)
    entry = await setup_place(
        hass,
        people=[
            person("Alex", person_entity="person.alex"),
            person("Jordan", person_entity="person.jordan"),
        ],
    )

    def spot_requests() -> int:
        return sum(
            parse_qs(url.query_string)["latitude"] == ["-33.46"]
            for _, url, _, _ in air_quality_calls(mock_open_meteo)
        )

    assert spot_requests() == 1
    assert len(air_quality_calls(mock_open_meteo)) == 2  # home and the spot

    # Recomputing within the hour doesn't ask again.
    frozen.tick(1800)
    for coordinator in entry.runtime_data.people.values():
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert spot_requests() == 1


async def test_away_air_quality_only_while_travelling(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.states.async_set("person.alex", "not_home", AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity="person.alex")])

    for name, expected in (("pm2_5", 10.0), ("nitrogen_dioxide", 20.0), ("ozone", 60.0)):
        state = hass.states.get(f"sensor.alex_away_{name}")
        assert float(state.state) == pytest.approx(expected)
        assert "Copernicus" in state.attributes[ATTR_ATTRIBUTION]
    assert hass.states.get("sensor.alex_away_pm2_5_previous_day_average").state != (
        STATE_UNAVAILABLE
    )

    hass.states.async_set("person.alex", "home")
    await hass.async_block_till_done()
    for name in ("pm2_5", "nitrogen_dioxide", "ozone", "pm2_5_previous_day_average"):
        assert hass.states.get(f"sensor.alex_away_{name}").state == STATE_UNAVAILABLE


async def test_previous_day_average_says_why_it_has_no_value(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """A sensor first seen today has no yesterday to average: unknown, with
    a reason, rather than unavailable with no explanation."""
    own = "sensor.fake_pm25"
    set_sensor(hass, own, "12", "μg/m³", "pm25")
    await setup_place(hass, **{CONF_PM25_SENSORS: [own]})

    state = hass.states.get(PM25_YESTERDAY)
    assert state.state == "unknown"
    assert state.attributes["reason"] == "Not enough history from this source yet"
    assert state.attributes["source"] == "Sensor: Fake Pm25"
    assert "reason" not in hass.states.get(PM25).attributes


async def test_no_source_is_still_unavailable(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    await setup_place(hass, **{CONF_USE_ONLINE: False})
    assert hass.states.get(PM25_YESTERDAY).state == STATE_UNAVAILABLE
