"""The city, state and country saved with an attack (off by default).

The people, phones and positions are made up; the phone's positions are in
the sea or in well-known cities.
"""

import csv
from datetime import timedelta
import io
import json
from typing import Any
from unittest.mock import patch

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant.common import MockConfigEntry

from custom_components.migraine_barometer.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.migraine_barometer.export import to_csv

from .conftest import FAKE_LATITUDE, FAKE_LONGITUDE, NOW, person, setup_place

ATTACK = "binary_sensor.alex_attack_in_progress"
TRACKER = "device_tracker.alex_phone"
SENSOR = "sensor.alex_phone_geocoded_location"
HOME = (FAKE_LATITUDE, FAKE_LONGITUDE)
PARIS = (48.8566, 2.3522)
PARIS_NAMES = {"city": "Paris", "state": "Île-de-France", "country": "France"}
STREET = "1 Made-up Street"


@pytest.fixture(autouse=True)
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


def phone(hass: HomeAssistant, name: str = "alex") -> None:
    """A phone with the Home Assistant app: a tracker and the sensor."""
    config = MockConfigEntry(domain="mobile_app", title=name)
    config.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=config.entry_id, identifiers={("mobile_app", name)}
    )
    for domain, unique_id, object_id in (
        ("device_tracker", f"{name}-hook", f"{name}_phone"),
        ("sensor", f"{name}-hook_battery_level", f"{name}_phone_battery"),
        ("sensor", f"{name}-hook_geocoded_location", f"{name}_phone_geocoded_location"),
    ):
        er.async_get(hass).async_get_or_create(
            domain, "mobile_app", unique_id, suggested_object_id=object_id,
            config_entry=config, device_id=device.id,
        )


def track(hass: HomeAssistant, state: str, spot: tuple[float, float] | None) -> None:
    where = {"latitude": spot[0], "longitude": spot[1]} if spot else {}
    hass.states.async_set(TRACKER, state, where)


def geocode(
    hass: HomeAssistant, spot: Any = PARIS, android: bool = False, **changes: Any
) -> None:
    attributes = {
        "Locality": "Paris",
        "Administrative Area": "Île-de-France",
        "Country": "France",
        "ISO Country Code": "FR",
        "Postal Code": "75000",
        "Thoroughfare": STREET,
        "Location": list(spot) if isinstance(spot, tuple) else spot,
        **changes,
    }
    if android:
        attributes = {k.lower().replace(" ", "_"): v for k, v in attributes.items()}
    hass.states.async_set(SENSOR, f"{STREET}\n75000 Paris", attributes, force_update=True)


async def start(hass: HomeAssistant, entry, **data: Any) -> dict[str, Any]:
    await hass.async_block_till_done()
    await hass.services.async_call(
        "migraine_barometer", "start", {"entity_id": ATTACK, **data}, blocking=True
    )
    return entry.runtime_data.log.entries[-1]


def saved(item: dict[str, Any]) -> dict[str, str]:
    return {k: v for k, v in item["snapshot"].items() if k in PARIS_NAMES}


async def alex(hass: HomeAssistant, on: bool = True, **data: Any):
    data = data or {"device_tracker": TRACKER}
    return await setup_place(hass, people=[person("Alex", save_city=on, **data)])


@pytest.mark.parametrize("android", [False, True])
async def test_city_is_saved_away(hass: HomeAssistant, mock_open_meteo, android) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass, android=android)
    item = await start(hass, entry)
    assert saved(item) == PARIS_NAMES
    # Never the street, the postal code or the whole address.
    assert STREET not in json.dumps(item) and "75000" not in json.dumps(item)
    row = next(csv.DictReader(io.StringIO(to_csv([item], {}))))
    assert {key: row[key] for key in PARIS_NAMES} == PARIS_NAMES
    assert STREET not in str(row) and "48.8" not in str(row)


@pytest.mark.parametrize("data", [{}, {"save_city": False}])
async def test_off_saves_nothing(hass: HomeAssistant, mock_open_meteo, data) -> None:
    phone(hass)
    entry = await setup_place(
        hass, people=[person("Alex", device_tracker=TRACKER, **data)]
    )
    track(hass, "not_home", PARIS)
    geocode(hass)
    item = await start(hass, entry)
    assert saved(item) == {}
    row = next(csv.DictReader(io.StringIO(to_csv([item], {}))))
    assert row["city"] == row["state"] == row["country"] == ""


async def test_at_home_the_age_does_not_matter(
    hass: HomeAssistant, mock_open_meteo, frozen
) -> None:
    phone(hass)
    entry = await alex(hass)
    geocode(hass, HOME)
    track(hass, "home", None)
    frozen.tick(timedelta(hours=20))
    assert saved(await start(hass, entry)) == PARIS_NAMES


async def test_at_home_an_address_from_a_trip_is_not_used(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    phone(hass)
    entry = await alex(hass)
    geocode(hass, PARIS)
    track(hass, "home", HOME)
    assert saved(await start(hass, entry)) == {}


@pytest.mark.parametrize(("hours", "used"), [(1.9, True), (2.1, False)])
async def test_away_an_old_address_is_not_used(
    hass: HomeAssistant, mock_open_meteo, frozen, hours, used
) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass)
    frozen.tick(timedelta(hours=hours))
    assert bool(saved(await start(hass, entry))) is used


async def test_same_address_sent_again_counts_as_new(
    hass: HomeAssistant, mock_open_meteo, frozen
) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass)
    frozen.tick(timedelta(hours=3))
    state = hass.states.get(SENSOR)
    hass.states.async_set(SENSOR, state.state, state.attributes)
    assert hass.states.get(SENSOR).last_updated == NOW
    assert saved(await start(hass, entry)) == PARIS_NAMES


async def test_address_restored_at_startup_is_not_used(
    hass: HomeAssistant, mock_open_meteo, frozen
) -> None:
    """On a restart the phone's old address comes back with a new time."""
    phone(hass)
    geocode(hass)
    frozen.tick(timedelta(minutes=1))
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    assert saved(await start(hass, entry)) == {}


async def test_address_from_somewhere_else_is_not_used(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    phone(hass)
    entry = await alex(hass)
    geocode(hass)
    track(hass, "not_home", (PARIS[0] + 0.02, PARIS[1]))  # about 2 km on
    assert saved(await start(hass, entry)) == {}


@pytest.mark.parametrize("spot", ["N/A", None, (float("nan"), 2.0), [48.8], ["a", "b"]])
async def test_address_without_a_position_is_not_used(
    hass: HomeAssistant, mock_open_meteo, spot
) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass, spot)
    assert saved(await start(hass, entry)) == {}


async def test_no_sensor_no_position_or_silent_tracker(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    phone(hass)
    entry = await alex(hass)
    city = entry.runtime_data.people[next(iter(entry.subentries))].city
    track(hass, "not_home", PARIS)
    assert city() == {}  # no address yet
    hass.states.async_set(SENSOR, "unavailable")
    assert city() == {}
    geocode(hass)
    assert city() == PARIS_NAMES
    track(hass, "not_home", None)  # "zone name only" in the app
    assert city() == {}
    track(hass, "unavailable", None)
    assert city() == {}
    hass.states.async_remove(TRACKER)
    assert city() == {}


async def test_unknown_parts_stay_empty(hass: HomeAssistant, mock_open_meteo) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass, Locality="N/A", **{"Administrative Area": None})
    assert saved(await start(hass, entry)) == {"country": "France"}


async def test_person_entity_uses_its_current_tracker(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    phone(hass)
    entry = await alex(hass, person_entity="person.alex")
    geocode(hass)
    where = {"latitude": PARIS[0], "longitude": PARIS[1]}
    # Followed by something that isn't the phone app: nothing to go by.
    hass.states.async_set("person.alex", "not_home", {**where, "source": "device_tracker.car"})
    city = entry.runtime_data.people[next(iter(entry.subentries))].city
    assert city() == {}
    hass.states.async_set("person.alex", "not_home", {**where, "source": TRACKER})
    assert city() == PARIS_NAMES


async def test_another_phone_is_never_read(hass: HomeAssistant, mock_open_meteo) -> None:
    phone(hass, "jordan")
    hass.states.async_set(
        "sensor.jordan_phone_geocoded_location", "x",
        {"Locality": "Paris", "Location": list(PARIS)},
    )
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    assert saved(await start(hass, entry)) == {}


async def test_added_later_has_no_city(hass: HomeAssistant, mock_open_meteo) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass)
    await hass.async_block_till_done()
    for hours in (30, 0.5):
        await hass.services.async_call(
            "migraine_barometer", "add_entry",
            {"entity_id": ATTACK, "onset": (NOW - timedelta(hours=hours)).isoformat()},
            blocking=True,
        )
    old, recent = entry.runtime_data.log.entries
    assert old["snapshot"] is None
    # Within the hour an added attack gets the same snapshot as a start.
    assert saved(recent) == PARIS_NAMES


async def test_city_is_nowhere_but_the_log_and_export(
    hass: HomeAssistant, mock_open_meteo, caplog, hass_ws_client
) -> None:
    phone(hass)
    entry = await alex(hass)
    track(hass, "not_home", PARIS)
    geocode(hass)
    item = await start(hass, entry)
    assert saved(item) == PARIS_NAMES
    listed = await hass.services.async_call(
        "migraine_barometer", "list_entries", {}, blocking=True, return_response=True
    )
    events = await hass.services.async_call(
        "calendar", "get_events",
        {
            "entity_id": "calendar.alex_attacks",
            "start_date_time": (NOW - timedelta(days=1)).isoformat(),
            "end_date_time": (NOW + timedelta(days=1)).isoformat(),
        },
        blocking=True, return_response=True,
    )
    assert events["calendar.alex_attacks"]["events"]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "migraine_barometer/entry", "entity_id": ATTACK, "entry_id": item["id"]}
    )
    shown = (await client.receive_json())["result"]
    states = [
        s.as_dict() for s in hass.states.async_all() if s.entity_id not in (SENSOR, TRACKER)
    ]
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    everything = json.dumps([listed, events, shown, states, diagnostics], default=str)
    for name in PARIS_NAMES.values():
        assert name not in everything
        assert name.encode("ascii", "backslashreplace").decode() not in everything
        assert name not in caplog.text


@pytest.mark.parametrize("on", [True, False])
async def test_export_message_says_when_it_names_cities(
    hass: HomeAssistant, mock_open_meteo, tmp_path, on
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    phone(hass)
    entry = await alex(hass, on)
    track(hass, "not_home", PARIS)
    geocode(hass)
    await start(hass, entry)
    with patch(
        "custom_components.migraine_barometer.download.async_notify"
    ) as notify:
        await hass.services.async_call(
            "migraine_barometer", "export_csv", {}, blocking=True
        )
    message = notify.call_args.args[1]
    assert ("names the city" in message) is on
    assert "Paris" not in message
