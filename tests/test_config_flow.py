"""Tests for the setup screens: place, Configure, Add person, Reconfigure,
plus setup/unload and the migration from version 1 entries.

All names and entity IDs here are made up.
"""

import pytest

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import entity_registry as er
from homeassistant.util.unit_system import METRIC_SYSTEM, US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.migraine_barometer.const import (
    CONF_DEVICE_TRACKER,
    CONF_PERSON_ENTITY,
    CONF_PRESSURE_SENSORS,
    CONF_TRAVEL_RADIUS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
    DOMAIN,
)

from .conftest import NOW, person, set_fake_home, setup_place

# The other measures' sensor lists, empty unless picked.
NO_OTHER_SENSORS = {
    "surface_pressure_sensors": [],
    "temperature_sensors": [],
    "humidity_sensors": [],
    "gust_sensors": [],
    "pm25_sensors": [],
    "nitrogen_dioxide_sensors": [],
    "ozone_sensors": [],
}
# Setup also stores the starting units, each following Home Assistant.
OTHER_DEFAULTS = {
    **NO_OTHER_SENSORS,
    "lightning_count_mode": "auto",
    "unit_temperature": "follow_ha",
    "unit_pressure": "follow_ha",
    "unit_wind": "follow_ha",
    "unit_elevation": "follow_ha",
    "unit_distance": "follow_ha",
}


async def _start_flow(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def _add_person(hass: HomeAssistant, entry, user_input):
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"), context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.subentries.async_configure(
        result["flow_id"], user_input
    )


# --- The place -------------------------------------------------------------


async def test_place_form_suggests_home(hass: HomeAssistant) -> None:
    result = await _start_flow(hass)

    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    schema_keys = {str(key): key for key in result["data_schema"].schema}
    assert schema_keys[CONF_NAME].description == {"suggested_value": "Home"}


async def test_creates_place_skipping_sources(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    """Skipping step 2 gives a place that uses online data."""
    result = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: " Home "}
    )
    assert result["step_id"] == "sources"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USE_ONLINE: True}
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Home"
    assert result["data"] == {CONF_NAME: "Home", "zone": "zone.home"}
    assert result["options"] == {
        CONF_PRESSURE_SENSORS: [],
        **OTHER_DEFAULTS,
        CONF_USE_ONLINE: True,
    }
    assert result["result"].version == 2


async def test_creates_place_with_own_sources(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    """Picked sensors keep their order."""
    result = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Cabin"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_PRESSURE_SENSORS: ["sensor.fake_b", "sensor.fake_a"],
            CONF_WEATHER_ENTITY: "weather.fake",
            CONF_USE_ONLINE: False,
        },
    )

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {
        CONF_PRESSURE_SENSORS: ["sensor.fake_b", "sensor.fake_a"],
        **OTHER_DEFAULTS,
        CONF_WEATHER_ENTITY: "weather.fake",
        CONF_USE_ONLINE: False,
    }


async def test_place_needs_at_least_one_source(hass: HomeAssistant) -> None:
    result = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "Home"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_USE_ONLINE: False}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_source"}


async def test_rejects_blank_place_name(hass: HomeAssistant) -> None:
    result = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_NAME: "  "}
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_NAME: "invalid_name"}


async def test_only_one_place(hass: HomeAssistant, mock_open_meteo) -> None:
    """A single place is supported."""
    await setup_place(hass)

    result = await _start_flow(hass)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"


async def test_configure_changes_sources_and_reloads(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    entry = await setup_place(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["step_id"] == "init"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_PRESSURE_SENSORS: ["sensor.fake_a"],
            CONF_USE_ONLINE: True,
            CONF_TRAVEL_RADIUS: 40,
        },
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {
        CONF_PRESSURE_SENSORS: ["sensor.fake_a"],
        **NO_OTHER_SENSORS,
        CONF_USE_ONLINE: True,
        CONF_TRAVEL_RADIUS: 40,
        "lightning_window_hours": 3,
        "lightning_count_mode": "auto",
    }
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.home_weather_source") is not None


def _suggested(result, key):
    for field in result["data_schema"].schema:
        if field == key:
            return field.description["suggested_value"]
    raise KeyError(key)


@pytest.mark.parametrize(
    ("units", "shown_default", "entered", "stored_km"),
    [
        (METRIC_SYSTEM, 32, 50, 50),
        (US_CUSTOMARY_SYSTEM, 20, 25, 40.2336),  # 25 mi = 40.2336 km
    ],
)
async def test_travel_radius_in_the_instance_unit(
    hass: HomeAssistant, mock_open_meteo, units, shown_default, entered, stored_km
) -> None:
    hass.config.units = units
    entry = await setup_place(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _suggested(result, CONF_TRAVEL_RADIUS) == shown_default
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_USE_ONLINE: True, CONF_TRAVEL_RADIUS: entered}
    )
    await hass.async_block_till_done()
    assert entry.options[CONF_TRAVEL_RADIUS] == pytest.approx(stored_km)

    # Shown again in the same unit, as entered.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert _suggested(result, CONF_TRAVEL_RADIUS) == entered


async def test_travel_radius_out_of_range(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    entry = await setup_place(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    with pytest.raises(InvalidData, match="travel_radius_km"):
        await hass.config_entries.options.async_configure(
            result["flow_id"], {CONF_USE_ONLINE: True, CONF_TRAVEL_RADIUS: 2}
        )


# --- People ----------------------------------------------------------------

LOG_DEFAULTS = {
    "basics": True,
    "common_triggers": False,
    "symptom_detail": False,
    "track_menstrual_cycle": False,
    # Quiet hours, with their defaults.
    "quiet_start": "22:00:00",
    "quiet_end": "07:00:00",
    # Learning from the log, with its defaults.
    "learn_from_log": True,
    "learn_start_after": 6,
    "learn_strength": "subtle",
}


async def test_person_logging_settings(hass: HomeAssistant, mock_open_meteo) -> None:
    """Basics on, the rest off; menstrual tracking is a yes/no question that
    is off by default (never a sex or gender question)."""
    entry = await setup_place(hass)
    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"), context={"source": config_entries.SOURCE_USER}
    )
    fields = {str(field): field for field in result["data_schema"].schema}
    assert fields["track_menstrual_cycle"].default() is False
    assert fields["basics"].default() is True
    assert not [name for name in fields if "sex" in name or "gender" in name]

    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            CONF_NAME: "Alex",
            "medications": " Fakeprofen ,, Testamol ",
            "common_triggers": True,
        },
    )
    (subentry,) = entry.subentries.values()
    assert subentry.data["medications"] == "Fakeprofen, Testamol"
    assert subentry.data["common_triggers"] is True
    assert subentry.data["track_menstrual_cycle"] is False
    await hass.async_block_till_done()  # adding a person reloads the place



async def test_add_person(hass: HomeAssistant, freezer, mock_open_meteo) -> None:
    freezer.move_to(NOW)
    entry = await setup_place(hass)

    result = await _add_person(
        hass, entry, {CONF_NAME: " Alex ", CONF_PERSON_ENTITY: "person.alex"}
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Alex"
    assert subentry.unique_id == "alex"
    assert dict(subentry.data) == {
        CONF_NAME: "Alex",
        CONF_PERSON_ENTITY: "person.alex",
        **LOG_DEFAULTS,
    }
    # The place reloaded, so the new person's device and entities exist.
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.alex_location") is not None


async def test_add_person_without_tracker(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    entry = await setup_place(hass)

    result = await _add_person(hass, entry, {CONF_NAME: "Jordan"})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    (subentry,) = entry.subentries.values()
    assert dict(subentry.data) == {CONF_NAME: "Jordan", **LOG_DEFAULTS}
    await hass.async_block_till_done()  # adding a person reloads the place


async def test_person_name_unique_within_place(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    entry = await setup_place(hass, people=[person("Alex")])

    result = await _add_person(hass, entry, {CONF_NAME: "ALEX"})

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_NAME: "name_taken"}


async def test_person_or_tracker_not_both(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    entry = await setup_place(hass)

    result = await _add_person(
        hass,
        entry,
        {
            CONF_NAME: "Alex",
            CONF_PERSON_ENTITY: "person.alex",
            CONF_DEVICE_TRACKER: "device_tracker.alex_phone",
        },
    )

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "one_tracker"}


async def test_reconfigure_person(hass: HomeAssistant, mock_open_meteo) -> None:
    entry = await setup_place(
        hass,
        people=[person("Alex", person_entity="person.alex"), person("Jordan")],
    )
    alex = next(s for s in entry.subentries.values() if s.title == "Alex")

    result = await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"),
        context={"source": config_entries.SOURCE_RECONFIGURE, "subentry_id": alex.subentry_id},
    )
    assert result["step_id"] == "reconfigure"

    # Another person's name is refused...
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {CONF_NAME: "Jordan"}
    )
    assert result["errors"] == {CONF_NAME: "name_taken"}

    # ...keeping your own name and switching to a device tracker is fine.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {CONF_NAME: "Alex", CONF_DEVICE_TRACKER: "device_tracker.alex_phone"},
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert dict(entry.subentries[alex.subentry_id].data) == {
        CONF_NAME: "Alex",
        CONF_DEVICE_TRACKER: "device_tracker.alex_phone",
        **LOG_DEFAULTS,
    }
    assert entry.state is ConfigEntryState.LOADED


async def test_setup_and_unload(hass: HomeAssistant, freezer, mock_open_meteo) -> None:
    freezer.move_to(NOW)
    entry = await setup_place(hass, people=[person("Alex")])

    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.home_pressure").state == "1010.0"
    assert hass.states.get("sensor.alex_location").state == "Home"

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


# --- Migration from version 1 (one entry per person) ------------------------


def _v1_entry(title: str, **data) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=title,
        unique_id=title.lower().replace(" ", "_"),
        version=1,
        data={CONF_NAME: title, **data},
        options={CONF_PRESSURE_SENSORS: ["sensor.fake_a"], CONF_USE_ONLINE: True},
    )


async def test_migrates_v1_entry_to_place_with_person(
    hass: HomeAssistant, entity_registry: er.EntityRegistry, mock_open_meteo
) -> None:
    await set_fake_home(hass)
    entry = _v1_entry("Alex tracker", tracked_entity="person.alex")
    entry.add_to_hass(hass)
    old = entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_pressure",
        config_entry=entry,
        suggested_object_id="alex_tracker_pressure",
    )
    assert old.entity_id == "sensor.alex_tracker_pressure"

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.LOADED
    assert entry.version == 2
    assert entry.title == "Home"
    assert dict(entry.data) == {CONF_NAME: "Home", "zone": "zone.home"}
    assert entry.options[CONF_PRESSURE_SENSORS] == ["sensor.fake_a"]
    (subentry,) = entry.subentries.values()
    assert subentry.title == "Alex tracker"
    assert dict(subentry.data) == {
        CONF_NAME: "Alex tracker",
        CONF_PERSON_ENTITY: "person.alex",
    }
    # Same entity (same history), now with the place's entity ID.
    assert entity_registry.async_get(old.entity_id) is None
    assert entity_registry.async_get("sensor.home_pressure").id == old.id


async def test_migrates_v1_device_tracker(hass: HomeAssistant, mock_open_meteo) -> None:
    await set_fake_home(hass)
    entry = _v1_entry("Alex", tracked_entity="device_tracker.alex_phone")
    entry.add_to_hass(hass)

    assert await hass.config_entries.async_setup(entry.entry_id)
    (subentry,) = entry.subentries.values()
    assert dict(subentry.data) == {
        CONF_NAME: "Alex",
        CONF_DEVICE_TRACKER: "device_tracker.alex_phone",
    }


async def test_second_v1_entry_is_not_migrated(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    """Only one place is supported, so a leftover old entry needs deleting."""
    await setup_place(hass)
    leftover = _v1_entry("Jordan")
    leftover.add_to_hass(hass)

    await hass.config_entries.async_setup(leftover.entry_id)

    assert leftover.state is ConfigEntryState.MIGRATION_ERROR
    assert leftover.version == 1


async def test_migration_logs_no_names(hass: HomeAssistant, mock_open_meteo) -> None:
    """Entry titles are people's names, so they never go in the log."""
    from unittest.mock import patch

    await set_fake_home(hass)
    entry = _v1_entry("Alex tracker", tracked_entity="person.alex")
    entry.add_to_hass(hass)
    leftover = _v1_entry("Jordan")
    leftover.add_to_hass(hass)
    with patch("custom_components.migraine_barometer._LOGGER") as logger:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    # Setting up the integration tried both entries; the second can't migrate.
    assert leftover.state is ConfigEntryState.MIGRATION_ERROR
    assert logger.info.called and logger.warning.called
    logged = repr(logger.mock_calls)
    assert "Alex" not in logged and "Jordan" not in logged


# --- Pickers ---------------------------------------------------------------


def _picker_config(result, key: str) -> dict:
    field = next(f for f in result["data_schema"].schema if f == key)
    return result["data_schema"].schema[field].config


async def test_pickers_never_offer_this_integrations_own_entities(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    hass.states.async_set("sensor.fake_pm25", "8", {"device_class": "pm25"})
    entry = await setup_place(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    for key in ("pm25_sensors", "pressure_sensors", "lightning_count_sensor"):
        excluded = _picker_config(result, key)["exclude_entities"]
        assert "sensor.home_pm2_5_previous_day_average" in excluded
        assert "sensor.home_pressure" in excluded
        assert "sensor.fake_pm25" not in excluded

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(
            result["flow_id"],
            {
                CONF_USE_ONLINE: True,
                CONF_TRAVEL_RADIUS: 32,
                "pm25_sensors": ["sensor.home_pm2_5_previous_day_average"],
            },
        )


async def test_strike_counter_picker_lists_counters_only(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    hass.states.async_set("sensor.fake_strikes", "3", {"state_class": "total_increasing"})
    hass.states.async_set("sensor.fake_station_count", "unavailable", {"state_class": "total"})
    hass.states.async_set("sensor.fake_label", "storm", {})
    hass.states.async_set("sensor.fake_no_class", "5", {})
    entry = await setup_place(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    offered = _picker_config(result, "lightning_count_sensor")["include_entities"]

    assert "sensor.fake_strikes" in offered
    assert "sensor.fake_station_count" in offered  # no value right now: still offered
    assert "sensor.fake_label" not in offered
    assert "sensor.fake_no_class" not in offered
    assert not [e for e in offered if e.startswith("sensor.home_")]  # our own
