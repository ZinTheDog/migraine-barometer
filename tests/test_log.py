"""Tests for the attack log: actions, storage, the snapshot and counters.

People, medications, places and values are all made up.
"""

from datetime import timedelta
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.migraine_barometer.const import CONF_USE_ONLINE
from custom_components.migraine_barometer.log import STORAGE_VERSION

from .conftest import NOW, person, setup_place

ALEX = "person.alex"
ATTACK = "binary_sensor.alex_attack_in_progress"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}
ALL_GROUPS = {
    "basics": True,
    "common_triggers": True,
    "symptom_detail": True,
    "track_menstrual_cycle": True,
}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


async def place_with_alex(hass: HomeAssistant, **settings: Any):
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    return await setup_place(
        hass,
        people=[person("Alex", person_entity=ALEX, medications="Fakeprofen", **settings)],
    )


async def act(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    return await hass.services.async_call(
        "migraine_barometer",
        action,
        {"entity_id": ATTACK, **data},
        blocking=True,
        return_response=True,
    )


def stored(hass: HomeAssistant, entry) -> list[dict[str, Any]]:
    return entry.runtime_data.log.entries


async def error_key(hass: HomeAssistant, action: str, **data: Any) -> str:
    with pytest.raises(ServiceValidationError) as caught:
        await act(hass, action, **data)
    return caught.value.translation_key


# --- Actions: happy path --------------------------------------------------------


async def test_whole_attack(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place_with_alex(hass, **ALL_GROUPS)
    assert hass.states.get(ATTACK).state == "off"

    started = await act(hass, "start", onset=(NOW - timedelta(minutes=20)).isoformat())
    assert started["status"] == "open"
    state = hass.states.get(ATTACK)
    assert state.state == "on"
    assert state.attributes["entry_id"] == started["entry_id"]

    frozen.tick(600)
    await act(hass, "medication", name="Fakeprofen")
    await act(hass, "medication", name="Something else", time=NOW.isoformat())
    await act(hass, "aura_ended")
    await act(
        hass,
        "update",
        headache_severity=6,
        nausea=True,
        alcohol=False,
        aura_type=["visual", "speech"],
        cycle_day=12,
        notes="Made-up note",
    )
    saved = await act(hass, "save")

    assert saved == {"entry_id": started["entry_id"], "status": "saved"}
    (logged,) = stored(hass, entry)
    assert logged["id"] == started["entry_id"]
    assert logged["person"] == next(iter(entry.subentries))
    assert logged["onset"] == (NOW - timedelta(minutes=20)).isoformat()
    assert [m["name"] for m in logged["medications"]] == ["Fakeprofen", "Something else"]
    assert logged["aura_end"] == (NOW + timedelta(minutes=10)).isoformat()
    assert logged["fields"] == {
        "headache_severity": 6,
        "nausea": True,
        "alcohol": False,
        "aura_type": ["visual", "speech"],
        "cycle_day": 12,
        "notes": "Made-up note",
    }
    assert logged["created"] < logged["updated"]
    assert hass.states.get(ATTACK).state == "off"


async def test_discard_deletes_only_the_open_entry(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_storage
) -> None:
    entry = await place_with_alex(hass)
    first = await act(hass, "start")
    await act(hass, "save")
    frozen.tick(3600)
    second = await act(hass, "start")

    assert await act(hass, "discard") == {
        "entry_id": second["entry_id"],
        "status": "deleted",
    }
    assert [e["id"] for e in stored(hass, entry)] == [first["entry_id"]]
    # Gone from the file too, not kept with a status.
    on_disk = hass_storage[f"migraine_barometer.{entry.entry_id}"]["data"]["entries"]
    assert [e["id"] for e in on_disk] == [first["entry_id"]]


# --- Actions: errors -----------------------------------------------------------


async def test_one_open_entry_per_person(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    await place_with_alex(hass)
    await act(hass, "start")
    assert await error_key(hass, "start") == "already_open"


@pytest.mark.parametrize(
    ("action", "data"),
    [
        ("medication", {"name": "Fakeprofen"}),
        ("aura_ended", {}),
        ("update", {"nausea": True}),
        ("save", {}),
        ("discard", {}),
    ],
)
async def test_nothing_open(
    hass: HomeAssistant, frozen, mock_open_meteo, action, data
) -> None:
    await place_with_alex(hass)
    assert await error_key(hass, action, **data) == "no_open_entry"


async def test_update_rejects_fields_from_groups_that_are_off(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Defaults: Basics on; triggers, symptom detail and menstrual off."""
    entry = await place_with_alex(hass)
    await act(hass, "start")

    for field, value in (
        ("alcohol", True),
        ("light_sensitivity", True),
        ("cycle_day", 3),
    ):
        with pytest.raises(ServiceValidationError) as caught:
            await act(hass, "update", **{field: value})
        assert caught.value.translation_key == "group_off"
        assert caught.value.translation_placeholders["field"] == field.replace("_", " ")

    await act(hass, "update", stress=4)
    assert stored(hass, entry)[0]["fields"] == {"stress": 4}


async def test_field_values_are_checked(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    await place_with_alex(hass)
    await act(hass, "start")
    with pytest.raises(Exception):  # not one of the choices: the schema refuses
        await act(hass, "update", aura_side="up")
    for data, key, words in (
        ({"headache_severity": 15}, "too_high", {"maximum": "10", "value": "15"}),
        ({"stress": -1}, "too_low", {"minimum": "0", "value": "-1"}),
        ({"sleep_hours": 30}, "too_high", {"maximum": "24", "value": "30.0"}),
    ):
        with pytest.raises(ServiceValidationError) as caught:
            await act(hass, "update", **data)
        assert caught.value.translation_key == key
        placeholders = caught.value.translation_placeholders
        assert {k: placeholders[k] for k in words} == words


async def test_times(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    await place_with_alex(hass, **ALL_GROUPS)
    future = (NOW + timedelta(minutes=5)).isoformat()
    assert await error_key(hass, "start", onset=future) == "time_in_future"

    await act(hass, "start", onset=(NOW - timedelta(hours=1)).isoformat())
    before = (NOW - timedelta(hours=2)).isoformat()
    assert await error_key(hass, "aura_ended", time=before) == "before_onset"
    assert await error_key(hass, "update", end_time=before) == "before_onset"
    assert await error_key(hass, "aura_ended", time=future) == "time_in_future"
    # Medication may be up to 24 hours before the onset, not more.
    too_early = (NOW - timedelta(hours=25, minutes=1)).isoformat()
    assert await error_key(hass, "medication", name="Fakeprofen", time=too_early) == (
        "medication_too_early"
    )
    assert await error_key(hass, "medication", name="Fakeprofen", time=future) == (
        "time_in_future"
    )
    # A time without a zone is Home Assistant's local time (UTC here).
    await act(hass, "aura_ended", time="2026-03-01 11:30:00")


async def test_target_must_be_a_persons_entity(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place_with_alex(hass)
    with pytest.raises(ServiceValidationError) as caught:
        await hass.services.async_call(
            "migraine_barometer",
            "start",
            {"entity_id": "sensor.home_pressure"},
            blocking=True,
            return_response=True,
        )
    assert caught.value.translation_key == "not_a_person"


# --- Snapshot ------------------------------------------------------------------


async def test_snapshot_at_home_has_no_coordinates(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place_with_alex(hass)
    await act(hass, "start")
    snapshot = stored(hass, entry)[0]["snapshot"]

    assert "coordinates" not in snapshot
    assert snapshot["travelling"] is False
    assert snapshot["location"] == "Home"
    assert snapshot["late"] is False
    values = snapshot["values"]
    shown = hass.states.get("sensor.home_pressure")
    assert values["pressure"]["value"] == pytest.approx(float(shown.state))
    assert values["pressure"]["unit"] == "hPa"
    assert values["pressure"]["source"] == shown.attributes["source"]
    assert "pressure_change_3h" in values
    assert "pm25_previous_day_average" in values
    # Nothing available is null with a reason, never 0.
    assert values["lightning_strikes"] == {
        "value": None,
        "reason": "No lightning sensor picked",
    }
    assert values["elevation_change_from_home"]["value"] is None


async def test_snapshot_without_a_source_stores_null_and_a_reason(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    await hass.config.async_set_time_zone("UTC")
    entry = await setup_place(
        hass, people=[person("Alex")], **{CONF_USE_ONLINE: False}
    )
    await act(hass, "start")
    values = stored(hass, entry)[0]["snapshot"]["values"]
    assert values["pressure"] == {"value": None, "reason": "No source available"}
    assert all(item["value"] is None for item in values.values())
    assert all(item["reason"] for item in values.values())


async def test_snapshot_short_history_is_not_no_source(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    """A sensor first seen just now has a value but no 3-hour change yet."""
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(
        "sensor.fake_pressure",
        "1012",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    entry = await setup_place(
        hass,
        people=[person("Alex")],
        **{CONF_USE_ONLINE: False, "pressure_sensors": ["sensor.fake_pressure"]},
    )
    await act(hass, "start")
    values = stored(hass, entry)[0]["snapshot"]["values"]
    assert values["pressure"]["value"] == 1012
    assert values["pressure_change_3h"] == {
        "value": None,
        "reason": "Not enough history from this source yet",
    }


async def test_snapshot_while_travelling(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place_with_alex(hass)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()

    await act(hass, "start")
    snapshot = stored(hass, entry)[0]["snapshot"]

    assert snapshot["travelling"] is True
    assert snapshot["location"] == "Away"
    assert snapshot["coordinates"] == {"latitude": -33.46, "longitude": 151.23}
    assert isinstance(snapshot["distance_km"], int)
    values = snapshot["values"]
    shown = hass.states.get("sensor.alex_away_pressure")
    # Hidden by default; the snapshot still captures it.
    hidden = er.async_get(hass).async_get("sensor.alex_away_pressure").hidden_by
    assert hidden is er.RegistryEntryHider.INTEGRATION
    assert values["pressure"]["value"] == pytest.approx(float(shown.state))
    assert values["pressure"]["source"] == shown.attributes["source"]
    assert values["elevation"]["value"] == pytest.approx(250)
    assert values["lightning_closest"]["reason"] == "Measured only at the place"


async def test_late_onset_is_flagged(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place_with_alex(hass)
    await act(hass, "start", onset=(NOW - timedelta(hours=3)).isoformat())
    snapshot = stored(hass, entry)[0]["snapshot"]
    assert snapshot["late"] is True
    assert snapshot["minutes_after_onset"] == 180
    assert snapshot["taken_at"] == NOW.isoformat()


# --- Storage -------------------------------------------------------------------


async def test_storage_survives_a_restart(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_storage
) -> None:
    entry = await place_with_alex(hass)
    started = await act(hass, "start")
    key = f"migraine_barometer.{entry.entry_id}"
    assert hass_storage[key]["version"] == STORAGE_VERSION
    assert hass_storage[key]["data"]["entries"][0]["id"] == started["entry_id"]

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()

    assert hass.states.get(ATTACK).state == "on"  # still open, from storage
    await act(hass, "save")


async def test_older_storage_goes_through_the_migration_hook(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_storage
) -> None:
    from pytest_homeassistant.common import MockConfigEntry

    from custom_components.migraine_barometer.log import _LogStore

    called: list[tuple[int, int]] = []
    original = _LogStore._async_migrate_func

    async def spy(self, major, minor, data):
        called.append((major, minor))
        return await original(self, major, minor, data)

    _LogStore._async_migrate_func = spy
    try:
        hass_storage["migraine_barometer.fake_entry"] = {
            "version": 1,
            "minor_version": 0,
            "key": "migraine_barometer.fake_entry",
            "data": {"entries": []},
        }
        entry = MockConfigEntry(
            domain="migraine_barometer",
            entry_id="fake_entry",
            title="Home",
            unique_id="home",
            version=2,
            minor_version=1,
            data={"name": "Home", "zone": "zone.home"},
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
    finally:
        _LogStore._async_migrate_func = original
    assert called == [(1, 0)]


# --- Counters ------------------------------------------------------------------


async def test_counters_count_an_attack_from_its_start(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place_with_alex(hass)
    assert hass.states.get("sensor.alex_attacks_in_last_30_days").state == "0"
    assert hass.states.get("sensor.alex_last_attack").state == "unknown"

    for days_ago in (40, 10, 2):
        await act(hass, "start", onset=(NOW - timedelta(days=days_ago)).isoformat())
        await act(hass, "save")
    # One in progress counts from its start; deleted, it never happened.
    await act(hass, "start")
    assert hass.states.get("sensor.alex_attacks_in_last_30_days").state == "3"
    assert hass.states.get("sensor.alex_days_since_last_attack").state == "0"
    assert dt_util.parse_datetime(hass.states.get("sensor.alex_last_attack").state) == NOW
    await act(hass, "discard")

    assert hass.states.get("sensor.alex_attacks_in_last_30_days").state == "2"
    assert hass.states.get("sensor.alex_days_since_last_attack").state == "2"
    assert dt_util.parse_datetime(hass.states.get("sensor.alex_last_attack").state) == (
        NOW - timedelta(days=2)
    )

    # Days move on by themselves.
    frozen.tick(timedelta(days=1))
    from pytest_homeassistant.common import async_fire_time_changed

    async_fire_time_changed(hass, NOW + timedelta(days=1))
    await hass.async_block_till_done()
    assert hass.states.get("sensor.alex_days_since_last_attack").state == "3"


async def test_end_time_is_core_for_everyone(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Attack over (end_time) works with every optional group off."""
    entry = await place_with_alex(
        hass, basics=False, common_triggers=False, symptom_detail=False
    )
    started = await act(hass, "start", onset=(NOW - timedelta(minutes=40)).isoformat())
    await act(hass, "update", end_time=(NOW - timedelta(minutes=5)).isoformat())
    await act(hass, "save")
    assert stored(hass, entry)[0]["fields"] == {
        "end_time": (NOW - timedelta(minutes=5)).isoformat()
    }
    await act(
        hass, "edit_entry", entry_id=started["entry_id"],
        end_time=(NOW - timedelta(minutes=2)).isoformat(),
    )
    added = await act(
        hass, "add_entry", onset=(NOW - timedelta(days=2)).isoformat(),
        end_time=(NOW - timedelta(days=2) + timedelta(hours=3)).isoformat(),
    )
    assert added["status"] == "saved"
    # Fields from optional groups that are off are still refused.
    await act(hass, "start")
    assert await error_key(hass, "update", light_sensitivity=True) == "group_off"


async def test_two_people_attacks_never_interfere(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Two people with an open attack each, logged and saved on their own."""
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    entry = await setup_place(
        hass,
        people=[
            person("Alex", person_entity=ALEX, medications="Fakeprofen"),
            person("Jordan", medications="Examplitriptan"),
        ],
    )
    jordan = "binary_sensor.jordan_attack_in_progress"

    async def jordan_act(action: str, **data: Any) -> dict[str, Any]:
        return await hass.services.async_call(
            "migraine_barometer", action, {"entity_id": jordan, **data},
            blocking=True, return_response=True,
        )

    a = await act(hass, "start", onset=(NOW - timedelta(minutes=30)).isoformat())
    j = await jordan_act("start", onset=(NOW - timedelta(minutes=20)).isoformat())
    assert a["entry_id"] != j["entry_id"]
    assert hass.states.get(ATTACK).state == "on"
    assert hass.states.get(jordan).state == "on"

    await act(hass, "medication", name="Fakeprofen")
    await jordan_act("medication", name="Examplitriptan")
    await act(hass, "update", headache_severity=7)
    await jordan_act("update", headache_severity=3, notes="Made up")
    await jordan_act("aura_ended")
    await act(hass, "update", end_time=NOW.isoformat())

    by_id = {e["id"]: e for e in stored(hass, entry)}
    alex_entry, jordan_entry = by_id[a["entry_id"]], by_id[j["entry_id"]]
    assert [m["name"] for m in alex_entry["medications"]] == ["Fakeprofen"]
    assert [m["name"] for m in jordan_entry["medications"]] == ["Examplitriptan"]
    assert alex_entry["fields"] == {"headache_severity": 7, "end_time": NOW.isoformat()}
    assert jordan_entry["fields"] == {"headache_severity": 3, "notes": "Made up"}
    assert alex_entry["aura_end"] is None and jordan_entry["aura_end"] is not None

    # Saving Alex's leaves Jordan's open, and the other way round.
    await act(hass, "save")
    assert hass.states.get(ATTACK).state == "off"
    assert hass.states.get(jordan).state == "on"
    assert by_id[j["entry_id"]]["status"] == "open"
    await jordan_act("discard")
    assert hass.states.get(jordan).state == "off"
    assert [e["id"] for e in stored(hass, entry)] == [a["entry_id"]]
    assert stored(hass, entry)[0]["status"] == "saved"


async def test_time_messages_name_the_field_once(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client
) -> None:
    """The message the app shows: "The end time can't be in the future",
    never "end time time"."""
    await place_with_alex(hass, symptom_detail=True)
    await act(hass, "start", onset=(NOW - timedelta(minutes=30)).isoformat())
    client = await hass_ws_client(hass)

    async def message(**data: Any) -> str:
        await client.send_json_auto_id({
            "type": "call_service", "domain": "migraine_barometer",
            "service": "update", "target": {"entity_id": ATTACK},
            "service_data": data,
        })
        reply = await client.receive_json()
        assert not reply["success"]
        return reply["error"]["message"]

    future = (NOW + timedelta(hours=1)).isoformat()
    # Home Assistant puts "Validation error: " in front.
    assert "The end time can't be in the future" in await message(end_time=future)
    assert "The last meal time can't be in the future" in await message(
        last_meal=future
    )
    early = (NOW - timedelta(hours=2)).isoformat()
    assert "The end time can't be before the onset" in await message(end_time=early)
    for text in (await message(end_time=future), await message(end_time=early)):
        assert "time time" not in text
