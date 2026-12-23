"""A person's entities: what's kept, the Start button, and
the clean-up of the old built-in dashboard's control entities on upgrade.
All names and values are made up.
"""

from collections import Counter
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from pytest_homeassistant_custom_component.common import MockConfigEntry

from .conftest import NOW, person, set_fake_home, setup_place

ALEX = "person.alex"
ALL_GROUPS = {"basics": True, "common_triggers": True, "symptom_detail": True}
DOMAIN = "migraine_barometer"

# The old dashboard's control entities (since removed), by key.
OLD_CONTROLS = {
    "select": ["medication", "past_entry"],
    "number": ["severity", "entry_severity"],
    "text": ["notes", "entry_notes"],
    "datetime": ["medication_time", "entry_onset", "entry_aura_end", "past_attack_onset"],
    "button": [
        "took_medication", "aura_ended", "attack_over", "save_attack",
        "discard_attack", "save_entry_changes", "add_past_attack", "delete_entry",
    ],
    "binary_sensor": ["download_ready"],
}
KEPT = {
    ("binary_sensor", "attack_in_progress"),
    ("binary_sensor", "outside_home_area"),
    ("button", "start_attack"),
    ("button", "export_csv"),
    ("calendar", "attacks"),
    ("sensor", "location"),
    ("sensor", "last_attack"),
    ("sensor", "days_since_last_attack"),
    ("sensor", "attacks_last_30_days"),
    ("sensor", "last_export"),
    ("sensor", "pressure_where_you_are"),
    ("sensor", "pressure_where_you_are_change_24h"),
}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


async def place(hass: HomeAssistant, **settings: Any):
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    return await setup_place(
        hass,
        people=[
            person(
                "Alex",
                person_entity=ALEX,
                medications="Fakeprofen, Testamol",
                **{**ALL_GROUPS, **settings},
            )
        ],
    )


def person_entities(hass: HomeAssistant, entry, person_id: str) -> list[er.RegistryEntry]:
    return [
        e
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if e.unique_id.startswith(f"{person_id}_")
    ]


async def test_person_has_core_and_away_entities_only(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """29 per person: 12 core (log, travel, Start, Export, Pressure where
    you are) and 17 away
    readings. No select, number, text or date-time entities at all."""
    entry = await place(hass)
    person_id = next(iter(entry.subentries))
    entities = person_entities(hass, entry, person_id)
    keys = {(e.domain, e.unique_id.removeprefix(f"{person_id}_")) for e in entities}
    away = {k for k in keys if k[1].startswith("away_")}
    assert keys - away == KEPT
    assert all(domain == "sensor" for domain, _ in away)
    assert len(entities) == 29
    assert len([e for e in entities if "_away_" in e.unique_id]) == 17
    assert set(Counter(e.domain for e in entities)) == {
        "binary_sensor", "button", "calendar", "sensor",
    }
    for domain, names in OLD_CONTROLS.items():
        for key in names:
            assert (domain, key) not in keys


async def test_start_button_opens_an_attack(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """The person's "I'm having a migraine" button stays: it opens an entry
    now, with the conditions snapshot, like the start action."""
    entry = await place(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.alex_i_m_having_a_migraine"}, blocking=True
    )
    attack = hass.states.get("binary_sensor.alex_attack_in_progress")
    assert attack.state == "on"
    assert attack.attributes["summary"] == "No severity or medication recorded; In progress"
    (logged,) = entry.runtime_data.log.entries
    assert logged["onset"] == NOW.isoformat()
    assert logged["snapshot"]["values"]["pressure"]["value"] is not None


async def test_upgrade_removes_the_old_dashboard_controls(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """An entry from the old dashboard's time has the control entities in the
    entity registry. After setup none are left (no "unavailable" leftovers),
    while the kept entities and anything not the integration's own stay."""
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
        subentries_data=[person("Alex", person_entity=ALEX, **ALL_GROUPS)],
    )
    entry.add_to_hass(hass)
    person_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    old = [
        registry.async_get_or_create(
            domain, DOMAIN, f"{person_id}_{key}",
            config_entry=entry, config_subentry_id=person_id,
            suggested_object_id=f"alex_{key}",
        ).entity_id
        for domain, keys in OLD_CONTROLS.items()
        for key in keys
    ]
    # A kept entity from before the upgrade keeps its entity ID.
    start = registry.async_get_or_create(
        "button", DOMAIN, f"{person_id}_start_attack",
        config_entry=entry, config_subentry_id=person_id,
        suggested_object_id="alex_start_from_before",
    ).entity_id
    # Not the integration's own entity: never touched.
    other_entry = MockConfigEntry(domain="other_made_up")
    other_entry.add_to_hass(hass)
    other = registry.async_get_or_create(
        "select", "other_made_up", f"{person_id}_medication",
        config_entry=other_entry, suggested_object_id="not_ours",
    ).entity_id
    assert len(old) == 19

    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in old:
        assert registry.async_get(entity_id) is None, entity_id
        assert hass.states.get(entity_id) is None, entity_id
    assert registry.async_get(start) is not None
    assert hass.states.get(start).state == "unknown"  # a working button
    assert registry.async_get(other) is not None
    entities = person_entities(hass, entry, person_id)
    assert len(entities) == 29
    assert all(hass.states.get(e.entity_id) is not None for e in entities)

    # A reload finds nothing more to remove.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert len(person_entities(hass, entry, person_id)) == 29
