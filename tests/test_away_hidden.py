"""A person's away readings are hidden by default (0.0.29), not disabled.

New installs register them hidden; installs from 0.0.28 or earlier hide
them once on upgrade; a user's choice is never overridden. All names and
values are made up.
"""

from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.migraine_barometer.sensor import AWAY_DESCRIPTIONS

from .conftest import NOW, person, set_fake_home, setup_place

ALEX = "person.alex"
DOMAIN = "migraine_barometer"
AWAY_KEYS = [description.key for description in AWAY_DESCRIPTIONS]
HIDDEN = er.RegistryEntryHider.INTEGRATION


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def person_entities(hass: HomeAssistant, entry, person_id: str) -> list[er.RegistryEntry]:
    return [
        e
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.unique_id.startswith(f"{person_id}_")
    ]


def is_away(entity: er.RegistryEntry, person_id: str) -> bool:
    return entity.domain == "sensor" and entity.unique_id.startswith(f"{person_id}_away_")


async def test_new_install_hides_away_readings_only(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """23 hidden, still enabled and updating; the 10 core entities and the
    place's entities stay visible."""
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    person_id = next(iter(entry.subentries))
    assert (entry.version, entry.minor_version) == (2, 2)

    entities = person_entities(hass, entry, person_id)
    away = [e for e in entities if is_away(e, person_id)]
    core = [e for e in entities if not is_away(e, person_id)]
    assert len(away) == 23 and len(core) == 10
    for e in away:
        assert e.hidden_by is HIDDEN, e.entity_id
        assert e.disabled_by is None, e.entity_id
        assert hass.states.get(e.entity_id) is not None, e.entity_id
    assert all(e.hidden_by is None for e in core)

    place = [
        e
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.config_subentry_id is None
    ]
    assert place
    assert all(e.hidden_by is None and e.disabled_by is None for e in place)


async def upgrade_entry(hass: HomeAssistant) -> tuple[MockConfigEntry, str, dict[str, str]]:
    """An entry from 0.0.28 (version 2.1) whose entities are registered
    visible, one away reading already hidden by the user."""
    await set_fake_home(hass)
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        unique_id="home",
        version=2,
        minor_version=1,
        data={"name": "Home", "zone": "zone.home"},
        subentries_data=[person("Alex", person_entity=ALEX)],
    )
    entry.add_to_hass(hass)
    person_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    ids = {
        key: registry.async_get_or_create(
            "sensor", DOMAIN, f"{person_id}_{key}",
            config_entry=entry, config_subentry_id=person_id,
            suggested_object_id=f"alex_{key}",
        ).entity_id
        for key in [*AWAY_KEYS, "location"]
    }
    registry.async_update_entity(ids["away_ozone"], hidden_by=er.RegistryEntryHider.USER)
    return entry, person_id, ids


async def test_upgrade_hides_away_readings_once(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry, person_id, ids = await upgrade_entry(hass)
    registry = er.async_get(hass)
    assert all(registry.async_get(ids[k]).hidden_by is None for k in AWAY_KEYS if k != "away_ozone")

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.minor_version == 2
    for key in AWAY_KEYS:
        e = registry.async_get(ids[key])
        expected = er.RegistryEntryHider.USER if key == "away_ozone" else HIDDEN
        assert e.hidden_by is expected, key
        assert e.disabled_by is None, key
        assert hass.states.get(ids[key]) is not None, key
    assert registry.async_get(ids["location"]).hidden_by is None


async def test_user_unhide_survives_a_restart(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry, person_id, ids = await upgrade_entry(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    pressure = ids["away_pressure"]
    assert registry.async_get(pressure).hidden_by is HIDDEN

    registry.async_update_entity(pressure, hidden_by=None)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert registry.async_get(pressure).hidden_by is None
    assert registry.async_get(ids["away_humidity"]).hidden_by is HIDDEN
    assert entry.minor_version == 2
