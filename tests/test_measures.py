"""Tests for the place's other measures: surface pressure, temperature,
humidity, max wind gust and elevation.

Sensor names, entity IDs and values are all made up.
"""

from datetime import timedelta

import pytest

from homeassistant.const import ATTR_ATTRIBUTION, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from custom_components.migraine_barometer.const import (
    CONF_GUST_SENSORS,
    CONF_HUMIDITY_SENSORS,
    CONF_PRESSURE_SENSORS,
    CONF_SURFACE_PRESSURE_SENSORS,
    CONF_TEMPERATURE_SENSORS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
)

from .conftest import NOW, setup_place, weather_calls

WEATHER = "weather.fake_forecast"
OPEN_METEO = "Open-Meteo (~1 km)"

TEMPERATURE = "sensor.home_temperature"
TEMPERATURE_CHANGE = "sensor.home_temperature_change_24_h"
TEMPERATURE_RANGE = "sensor.home_temperature_range_24_h"
HUMIDITY = "sensor.home_humidity"
GUST = "sensor.home_max_wind_gust_24_h"
SURFACE = "sensor.home_surface_pressure"
SURFACE_CHANGE = "sensor.home_surface_pressure_change_24_h"
PRESSURE = "sensor.home_pressure"
ELEVATION = "sensor.home_elevation"


def set_sensor(hass, entity_id, value, unit, device_class, name=None):
    hass.states.async_set(
        entity_id,
        value,
        {
            "unit_of_measurement": unit,
            "device_class": device_class,
            "friendly_name": name or entity_id.split(".")[1].replace("_", " ").title(),
        },
    )


def set_weather(hass, state="cloudy", **attributes):
    hass.states.async_set(
        WEATHER, state, {"friendly_name": "Fake forecast", **attributes}
    )


def value(hass, entity_id) -> float:
    return float(hass.states.get(entity_id).state)


def source(hass, entity_id) -> str:
    return hass.states.get(entity_id).attributes["source"]


async def _refresh(hass: HomeAssistant) -> None:
    """Recompute the place now (as the 5-minute timer would)."""
    entry = hass.config_entries.async_entries("migraine_barometer")[0]
    await entry.runtime_data.weather.async_refresh()
    await hass.async_block_till_done()


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


async def test_every_measure_works_out_of_the_box(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.elevation = 120
    await setup_place(hass)

    assert value(hass, TEMPERATURE) == pytest.approx(10.0)
    assert value(hass, TEMPERATURE_CHANGE) == pytest.approx(6.0)  # 0.25 °C x 24 h
    assert value(hass, TEMPERATURE_RANGE) == pytest.approx(6.0)
    assert value(hass, HUMIDITY) == pytest.approx(70)
    assert value(hass, GUST) == pytest.approx(55.0)  # the 90 is 30 h ago
    assert value(hass, SURFACE) == pytest.approx(980.0)
    assert value(hass, SURFACE_CHANGE) == pytest.approx(12.0)
    assert value(hass, ELEVATION) == 120
    assert source(hass, ELEVATION) == "Home Assistant setting"
    for entity_id in (TEMPERATURE, HUMIDITY, GUST, SURFACE):
        assert source(hass, entity_id) == OPEN_METEO
        assert hass.states.get(entity_id).attributes[ATTR_ATTRIBUTION]
    assert hass.states.get(SURFACE).attributes["pressure_type"] == "surface"


async def test_nothing_without_sources_is_unavailable_not_zero(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    await setup_place(hass, **{CONF_USE_ONLINE: False})

    assert aioclient_mock.call_count == 0
    for entity_id in (
        TEMPERATURE,
        TEMPERATURE_CHANGE,
        TEMPERATURE_RANGE,
        HUMIDITY,
        GUST,
        SURFACE,
        SURFACE_CHANGE,
    ):
        assert hass.states.get(entity_id).state == STATE_UNAVAILABLE, entity_id


# Each measure: own sensor, then the weather entity, then Open-Meteo.
CHAINS = [
    pytest.param(
        CONF_TEMPERATURE_SENSORS, TEMPERATURE, "temperature", "°C",
        {"temperature": 12.0, "temperature_unit": "°C"}, 12.0, 10.0,
        id="temperature",
    ),
    pytest.param(
        CONF_HUMIDITY_SENSORS, HUMIDITY, "humidity", "%",
        {"humidity": 55}, 55.0, 70.0,
        id="humidity",
    ),
    pytest.param(
        CONF_GUST_SENSORS, GUST, "wind_speed", "km/h",
        {"wind_gust_speed": 40.0, "wind_speed_unit": "km/h"}, 40.0, 55.0,
        id="gust",
    ),
]


@pytest.mark.parametrize(
    ("option", "entity_id", "device_class", "unit", "weather", "from_weather", "online"),
    CHAINS,
)
async def test_fallback_chain(
    hass: HomeAssistant,
    frozen,
    mock_open_meteo,
    option,
    entity_id,
    device_class,
    unit,
    weather,
    from_weather,
    online,
) -> None:
    own = "sensor.fake_own"
    # Readings since 25 h ago, so the 24 h gust maximum has a full window.
    frozen.move_to(NOW - timedelta(hours=25))
    set_sensor(hass, own, "30", unit, device_class, name="Fake own")
    set_weather(hass, **weather)
    await setup_place(hass, **{option: [own], CONF_WEATHER_ENTITY: WEATHER})
    frozen.move_to(NOW)
    await _refresh(hass)

    assert value(hass, entity_id) == pytest.approx(30.0)
    assert source(hass, entity_id) == "Sensor: Fake own"

    hass.states.async_set(own, STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert value(hass, entity_id) == pytest.approx(from_weather)
    assert source(hass, entity_id) == "Weather entity: Fake forecast"

    set_weather(hass, state=STATE_UNAVAILABLE, **weather)
    await hass.async_block_till_done()
    assert value(hass, entity_id) == pytest.approx(online)
    assert source(hass, entity_id) == OPEN_METEO


async def test_weather_without_gusts_is_skipped(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_weather(hass, temperature=12.0, temperature_unit="°C")
    await setup_place(hass, **{CONF_WEATHER_ENTITY: WEATHER})

    assert source(hass, TEMPERATURE) == "Weather entity: Fake forecast"
    assert source(hass, GUST) == OPEN_METEO


async def test_surface_pressure_is_kept_apart_from_sea_level(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """The weather entity's (sea-level) pressure is never used as surface."""
    set_sensor(hass, "sensor.fake_msl", "1015", "hPa", "atmospheric_pressure")
    set_weather(hass, pressure=1012.0, pressure_unit="hPa")
    await setup_place(
        hass,
        **{CONF_PRESSURE_SENSORS: ["sensor.fake_msl"], CONF_WEATHER_ENTITY: WEATHER},
    )
    assert value(hass, PRESSURE) == pytest.approx(1015.0)
    assert value(hass, SURFACE) == pytest.approx(980.0)
    assert source(hass, SURFACE) == OPEN_METEO

    hass.states.async_set("sensor.fake_msl", STATE_UNAVAILABLE)
    await hass.async_block_till_done()
    assert value(hass, PRESSURE) == pytest.approx(1012.0)  # weather entity
    assert source(hass, SURFACE) == OPEN_METEO


async def test_own_surface_pressure_sensor(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_sensor(hass, "sensor.fake_station", "28.50", "inHg", "atmospheric_pressure")
    await setup_place(
        hass, **{CONF_SURFACE_PRESSURE_SENSORS: ["sensor.fake_station"]}
    )
    assert value(hass, SURFACE) == pytest.approx(965.1, abs=0.1)  # 28.50 inHg
    assert value(hass, PRESSURE) == pytest.approx(1010.0)  # still Open-Meteo


async def test_units_are_converted_from_metadata(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_sensor(hass, "sensor.fake_temp_f", "50", "°F", "temperature")
    set_sensor(hass, "sensor.fake_gust_mph", "10", "mph", "wind_speed")
    await setup_place(
        hass,
        **{
            CONF_TEMPERATURE_SENSORS: ["sensor.fake_temp_f"],
            CONF_GUST_SENSORS: ["sensor.fake_gust_mph"],
            CONF_USE_ONLINE: False,
        },
    )

    assert value(hass, TEMPERATURE) == pytest.approx(10.0)  # 50 °F
    assert hass.states.get(TEMPERATURE).attributes["unit_of_measurement"] == "°C"
    # Only one reading so far: the 24 h max needs a full window.
    assert hass.states.get(GUST).state == STATE_UNAVAILABLE


async def test_us_customary_display(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    hass.config.elevation = 100
    await setup_place(hass)

    assert value(hass, ELEVATION) == pytest.approx(328.08, abs=0.01)  # 100 m
    assert hass.states.get(ELEVATION).attributes["unit_of_measurement"] == "ft"
    assert value(hass, TEMPERATURE) == pytest.approx(50.0)  # 10 °C
    # A 6 °C change is 10.8 °F: no 32° offset for differences.
    assert value(hass, TEMPERATURE_CHANGE) == pytest.approx(10.8)
    assert hass.states.get(TEMPERATURE_CHANGE).attributes["unit_of_measurement"] == "°F"
    assert value(hass, GUST) == pytest.approx(34.18, abs=0.01)  # 55 km/h
    assert hass.states.get(GUST).attributes["unit_of_measurement"] == "mph"


async def test_temperature_change_range_and_gust_max_from_sensors(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """Windows from a sensor's own history, never mixed with other sources."""
    temp, gust = "sensor.fake_temp", "sensor.fake_gust"
    freezer.move_to(NOW - timedelta(hours=26))
    set_sensor(hass, temp, "8", "°C", "temperature")
    set_sensor(hass, gust, "70", "km/h", "wind_speed")
    await setup_place(
        hass,
        **{
            CONF_TEMPERATURE_SENSORS: [temp],
            CONF_GUST_SENSORS: [gust],
            CONF_USE_ONLINE: False,
        },
    )

    freezer.move_to(NOW - timedelta(hours=20))
    set_sensor(hass, temp, "3", "°C", "temperature")
    set_sensor(hass, gust, "45", "km/h", "wind_speed")
    freezer.move_to(NOW - timedelta(hours=6))
    set_sensor(hass, temp, "15", "°C", "temperature")
    set_sensor(hass, gust, "30", "km/h", "wind_speed")
    freezer.move_to(NOW)
    set_sensor(hass, temp, "12", "°C", "temperature")
    set_sensor(hass, gust, "25", "km/h", "wind_speed")
    await hass.async_block_till_done()

    assert value(hass, TEMPERATURE_CHANGE) == pytest.approx(4.0)  # 12 - 8
    assert value(hass, TEMPERATURE_RANGE) == pytest.approx(12.0)  # 15 - 3
    # 70 was still the reading when the window began 24 h ago.
    assert value(hass, GUST) == pytest.approx(70.0)


async def test_elevation_falls_back_to_open_meteo_when_unset(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.elevation = 0  # the default when nobody filled it in
    await setup_place(hass)

    assert value(hass, ELEVATION) == pytest.approx(250.0)
    assert source(hass, ELEVATION) == "Open-Meteo, 90 m elevation model"
    assert hass.states.get(ELEVATION).attributes[ATTR_ATTRIBUTION]
    assert len(weather_calls(mock_open_meteo)) == 1  # from the same request


async def test_elevation_from_home_assistant_when_set(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.elevation = 120
    await setup_place(hass)

    assert value(hass, ELEVATION) == 120
    assert source(hass, ELEVATION) == "Home Assistant setting"
    assert ATTR_ATTRIBUTION not in hass.states.get(ELEVATION).attributes


async def test_elevation_unavailable_without_either(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    hass.config.elevation = 0
    await setup_place(hass, **{CONF_USE_ONLINE: False})

    assert hass.states.get(ELEVATION).state == STATE_UNAVAILABLE


@pytest.mark.parametrize("value", ["nan", "inf", "-inf", "NaN"])
def test_non_finite_sensor_value_is_no_reading(value: str) -> None:
    """A template sensor can report "nan" or "inf"; that's no reading, never
    a number to compute with (review for 0.0.22)."""
    from homeassistant.core import State

    from custom_components.migraine_barometer.measures import PRESSURE

    state = State("sensor.fake_pressure", value, {"unit_of_measurement": "hPa"})
    assert PRESSURE.read_sensor(state) is None
    assert PRESSURE.read_sensor(
        State("sensor.fake_pressure", "1013", {"unit_of_measurement": "hPa"})
    ) == 1013.0
