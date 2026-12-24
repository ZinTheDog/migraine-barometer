"""A person's entities and the Start button. All names and values are made
up.
"""

from collections import Counter
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from pytest_homeassistant.common import MockConfigEntry

from .conftest import NOW, person, set_fake_home, setup_place

ALEX = "person.alex"
ALL_GROUPS = {"basics": True, "common_triggers": True, "symptom_detail": True}
DOMAIN = "migraine_barometer"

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
