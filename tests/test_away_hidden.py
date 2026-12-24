"""A person's away readings are hidden by default, not disabled.

New installs register them hidden. All names and values are made up.
"""

from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from pytest_homeassistant.common import MockConfigEntry

from custom_components.migraine_barometer.sensor import AWAY_DESCRIPTIONS

from .conftest import NOW, person, set_fake_home, setup_place

ALEX = "person.alex"
DOMAIN = "migraine_barometer"
AWAY_KEYS = [d.key for d in AWAY_DESCRIPTIONS if not d.snapshot_only]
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
    """17 hidden, still enabled and updating; the 12 core entities and the
    place's entities stay visible."""
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    person_id = next(iter(entry.subentries))
    assert (entry.version, entry.minor_version) == (2, 2)

    entities = person_entities(hass, entry, person_id)
    away = [e for e in entities if is_away(e, person_id)]
    core = [e for e in entities if not is_away(e, person_id)]
    assert len(away) == 17 and len(core) == 12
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
