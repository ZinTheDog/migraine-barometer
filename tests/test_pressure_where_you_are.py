"""Pressure where you are, and the trimmed window entities."""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.migraine_barometer.const import (
    CONF_SURFACE_PRESSURE_SENSORS,
    DOMAIN,
)

from .conftest import NOW, person, set_fake_home
from .test_log import act

ALEX = "person.alex"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}
HOME_STATION = "sensor.home_station_surface"
WHERE = "sensor.alex_pressure_where_you_are"
WHERE_24H = "sensor.alex_pressure_where_you_are_change_24_h"
SAVED_KEYS = [
    "pressure_where_you_are",
    *(f"pressure_where_you_are_change_{h}h" for h in (3, 6, 12, 24, 48)),
]


def set_station(hass: HomeAssistant, value: str) -> None:
    hass.states.async_set(
        HOME_STATION,
        value,
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure",
         "friendly_name": "Home station"},
    )


async def add_place(hass: HomeAssistant, **options) -> MockConfigEntry:
    await set_fake_home(hass)
    entry = MockConfigEntry(
        domain=DOMAIN, title="Home", unique_id="home", version=2, minor_version=2,
        data={"name": "Home", "zone": "zone.home"}, options=options,
        subentries_data=[person("Alex", person_entity=ALEX)],
    )
    entry.add_to_hass(hass)
    return entry


async def start(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def tick(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Recompute the person now (as the 5-minute timer would)."""
    await entry.runtime_data.people[next(iter(entry.subentries))].async_refresh()
    await hass.async_block_till_done()


async def test_at_home_it_follows_the_place(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """At home: the place's surface pressure and its gap-free windows."""
    freezer.move_to(NOW)
    hass.states.async_set(ALEX, "home")
    entry = await add_place(hass)
    await start(hass, entry)

    state = hass.states.get(WHERE)
    assert float(state.state) == pytest.approx(980.0)
    assert state.attributes["at"] == "home"
    assert state.attributes["source"] == "Open-Meteo (~1 km)"
    assert "latitude" not in state.attributes
    # Synthetic surface pressure rises 0.5 hPa an hour.
    assert float(hass.states.get(WHERE_24H).state) == pytest.approx(12.0)


async def test_a_trip_counts_the_change_from_travelling(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """Home at 1000 hPa (own sensor), then away where Open-Meteo says 980:
    the person experienced a 20 hPa drop, and windows that start before the
    move say so. Every window is saved with an attack and in the CSV."""
    from custom_components.migraine_barometer.export import COLUMNS

    freezer.move_to(NOW - timedelta(hours=4))
    hass.states.async_set(ALEX, "home")
    set_station(hass, "1000.0")
    entry = await add_place(hass, **{CONF_SURFACE_PRESSURE_SENSORS: [HOME_STATION]})
    await start(hass, entry)
    assert float(hass.states.get(WHERE).state) == pytest.approx(1000.0)

    freezer.move_to(NOW)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    await tick(hass, entry)

    state = hass.states.get(WHERE)
    assert float(state.state) == pytest.approx(980.0)
    assert state.attributes["at"] == "away"
    assert state.attributes["since"] == NOW.isoformat()
    # 24 h ago isn't in the record (it started 4 h ago): unknown, not 0.
    assert hass.states.get(WHERE_24H).state == "unknown"
    assert hass.states.get(WHERE_24H).attributes["reason"]

    await act(hass, "start")
    (item,) = entry.runtime_data.log.entries
    values = item["snapshot"]["values"]
    assert values["pressure_where_you_are"]["value"] == pytest.approx(980.0)
    assert values["pressure_where_you_are_change_3h"] == {
        "value": pytest.approx(-20.0),
        "unit": "hPa",
        "source": "Recorded by Pressure where you are",
    }
    assert values["pressure_where_you_are_change_24h"]["value"] is None
    for key in SAVED_KEYS:
        assert f"{key} (hPa)" in COLUMNS and f"{key} source" in COLUMNS
    # The removed windows are still saved, for the away spot.
    assert values["pressure_change_3h"]["value"] == pytest.approx(1.5)
    assert "pressure_range_24h" in values and "temperature_range_24h" in values


async def test_update_removes_the_trimmed_window_entities(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """An install from 0.1 loses the 3, 6, 12 and 48 h pressure change and
    24 h range entities (place and away), and keeps everything else."""
    freezer.move_to(NOW)
    hass.states.async_set(ALEX, "home")
    entry = await add_place(hass)
    person_id = next(iter(entry.subentries))
    registry = er.async_get(hass)

    def old(unique_id: str, subentry: str | None = None) -> str:
        return registry.async_get_or_create(
            "sensor", DOMAIN, unique_id, config_entry=entry,
            config_subentry_id=subentry,
        ).entity_id

    removed = [
        *(old(f"{entry.entry_id}_pressure_change_{h}h") for h in (3, 6, 12, 48)),
        old(f"{entry.entry_id}_pressure_range_24h"),
        old(f"{entry.entry_id}_temperature_range_24h"),
        *(old(f"{person_id}_away_pressure_change_{h}h", person_id) for h in (3, 6, 12, 48)),
        old(f"{person_id}_away_pressure_range_24h", person_id),
        old(f"{person_id}_away_temperature_range_24h", person_id),
    ]
    kept = [
        old(f"{entry.entry_id}_pressure_change_24h"),
        old(f"{person_id}_away_pressure_change_24h", person_id),
    ]
    await start(hass, entry)

    for entity_id in removed:
        assert registry.async_get(entity_id) is None, entity_id
        assert hass.states.get(entity_id) is None, entity_id
    for entity_id in kept:
        assert registry.async_get(entity_id) is not None, entity_id
