"""Tests for the place's display-unit choices.

Values are calculated and stored in metric; the choices only change how
entities are shown. All entity IDs and values are made up.
"""

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.migraine_barometer.const import (
    CONF_TRAVEL_RADIUS,
    CONF_USE_ONLINE,
)

from .conftest import NOW, person, setup_place

TEMPERATURE = "sensor.home_temperature"
TEMPERATURE_CHANGE = "sensor.home_temperature_change_24_h"


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def shown(hass, entity_id) -> tuple[float, str]:
    state = hass.states.get(entity_id)
    return float(state.state), state.attributes["unit_of_measurement"]


async def configure(hass: HomeAssistant, entry) -> None:
    """Save Configure (sources and radius only; no unit choices there)."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_USE_ONLINE: True, CONF_TRAVEL_RADIUS: 32}
    )
    await hass.async_block_till_done()


async def test_fahrenheit_on_a_metric_system(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await setup_place(hass, **{CONF_USE_ONLINE: True, "unit_temperature": "°F"})

    assert shown(hass, TEMPERATURE) == (pytest.approx(50.0), "°F")  # 10 °C
    # A difference: 6 °C is 10.8 °F, without the 32° offset.
    assert shown(hass, TEMPERATURE_CHANGE) == (pytest.approx(10.8), "°F")


async def test_every_unit_choice(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    hass.config.elevation = 100
    await setup_place(
        hass,
        **{
            CONF_USE_ONLINE: True,
            "unit_pressure": "inHg",
            "unit_wind": "m/s",
            "unit_elevation": "ft",
        },
    )

    assert shown(hass, "sensor.home_pressure") == (pytest.approx(29.83, abs=0.01), "inHg")
    assert shown(hass, "sensor.home_pressure_change_3_h")[1] == "inHg"
    assert shown(hass, "sensor.home_surface_pressure")[1] == "inHg"
    assert shown(hass, "sensor.home_max_wind_gust_24_h") == (
        pytest.approx(15.28, abs=0.01),  # 55 km/h
        "m/s",
    )
    assert shown(hass, "sensor.home_elevation") == (pytest.approx(328.08, abs=0.01), "ft")


async def test_suggested_unit_applies_only_when_created(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Changing the stored choice later doesn't re-convert existing sensors."""
    entry = await setup_place(hass)
    assert shown(hass, TEMPERATURE)[1] == "°C"

    hass.config_entries.async_update_entry(
        entry, options={**entry.options, "unit_temperature": "°F"}
    )
    await hass.async_block_till_done()  # reloads the place

    assert shown(hass, TEMPERATURE)[1] == "°C"


async def test_configure_has_no_unit_choices_and_keeps_setup_ones(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await setup_place(hass, **{CONF_USE_ONLINE: True, "unit_temperature": "°F"})

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert not any(str(f).startswith("unit_") for f in result["data_schema"].schema)
    await configure(hass, entry)

    assert entry.options["unit_temperature"] == "°F"


async def test_a_unit_set_by_hand_survives_configure(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await setup_place(hass, **{CONF_USE_ONLINE: True, "unit_temperature": "°F"})
    # The user picks kelvin on this one entity in its settings (this is
    # what Home Assistant's UI does; the integration itself never does).
    er.async_get(hass).async_update_entity_options(
        TEMPERATURE, "sensor", {"unit_of_measurement": "K"}
    )
    await hass.async_block_till_done()
    assert shown(hass, TEMPERATURE)[1] == "K"

    await configure(hass, entry)

    assert shown(hass, TEMPERATURE)[1] == "K"  # the user's choice is kept
    assert shown(hass, TEMPERATURE_CHANGE)[1] == "°F"  # still the starting unit


async def test_travel_radius_in_the_chosen_distance_unit(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.states.async_set("person.alex", "not_home", {"latitude": 45.4, "longitude": 7.98765})
    entry = await setup_place(
        hass,
        people=[person("Alex", person_entity="person.alex")],
        **{CONF_USE_ONLINE: True, "unit_distance": "mi"},
    )

    attributes = hass.states.get("binary_sensor.alex_outside_home_area").attributes
    assert attributes["unit"] == "mi"
    assert attributes["travel_radius"] == 20  # the miles default

    result = await hass.config_entries.options.async_init(entry.entry_id)
    radius = next(
        field for field in result["data_schema"].schema if field == CONF_TRAVEL_RADIUS
    )
    assert radius.description["suggested_value"] == 20
    selector = result["data_schema"].schema[radius]
    assert selector.config["unit_of_measurement"] == "mi"


async def test_follow_home_assistant_tracks_a_unit_system_change(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    from homeassistant.components.sensor import async_update_suggested_units
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    await setup_place(hass)
    assert shown(hass, TEMPERATURE)[1] == "°C"

    # What Home Assistant does when the user changes the unit system.
    hass.config.units = US_CUSTOMARY_SYSTEM
    async_update_suggested_units(hass)
    await hass.async_block_till_done()

    assert shown(hass, TEMPERATURE) == (pytest.approx(50.0), "°F")
    assert shown(hass, TEMPERATURE_CHANGE)[1] == "°F"
    assert shown(hass, "sensor.home_max_wind_gust_24_h")[1] == "mph"


def test_no_entity_registry_internals() -> None:
    """The integration never writes entity registry options or private keys."""
    from pathlib import Path

    package = Path(__file__).parent.parent / "custom_components" / "migraine_barometer"
    for path in package.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for forbidden in (
            "sensor.private",
            "async_update_entity_options",
            "refresh_initial_entity_options",
            "async_update_suggested_units",
        ):
            assert forbidden not in text, f"{path.name} uses {forbidden}"


async def test_temperature_differences_are_not_converted_as_temperatures(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Regression for 0.0.23 (fix 6). On a US customary system, 10 °C is
    50 °F, but a 6 °C change or range is 10.8 °F (×1.8, no 32° offset),
    never 42.8 °F. Synthetic data: 10 °C now, rising 0.25 °C an hour.

    The mixed units seen in testing came from a unit set by hand on
    Temperature alone (in its entity settings): that choice is the user's
    and is kept, and the change and range keep following Home Assistant.
    """
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    hass.config.units = US_CUSTOMARY_SYSTEM
    await setup_place(hass)

    assert shown(hass, TEMPERATURE) == (pytest.approx(50.0), "°F")
    assert shown(hass, TEMPERATURE_CHANGE) == (pytest.approx(10.8), "°F")
    assert shown(hass, "sensor.home_temperature_range_24_h") == (
        pytest.approx(10.8),
        "°F",
    )
    for entity_id in (TEMPERATURE_CHANGE, "sensor.home_temperature_range_24_h"):
        assert hass.states.get(entity_id).attributes["device_class"] == (
            "temperature_delta"
        )

    # The case seen in testing: Temperature alone set to °C by hand.
    er.async_get(hass).async_update_entity_options(
        TEMPERATURE, "sensor", {"unit_of_measurement": "°C"}
    )
    await hass.async_block_till_done()
    assert shown(hass, TEMPERATURE) == (pytest.approx(10.0), "°C")
    assert shown(hass, TEMPERATURE_CHANGE) == (pytest.approx(10.8), "°F")
