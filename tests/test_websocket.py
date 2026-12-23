"""Tests for the card's websocket commands.

People, medications and places are all made up.
"""

from __future__ import annotations

from datetime import timedelta
import json
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.migraine_barometer.log_fields import FIELDS

from .conftest import FAKE_LATITUDE, FAKE_LONGITUDE, NOW, person, setup_place
from .test_log import ALEX, ALL_GROUPS, ATTACK, act, frozen  # noqa: F401

pytestmark = pytest.mark.usefixtures("mock_open_meteo")


async def place(hass: HomeAssistant, **alex: Any):
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    hass.states.async_set("person.jordan", "home")
    return await setup_place(
        hass,
        people=[
            person(
                "Alex",
                person_entity=ALEX,
                medications="Fakeprofen, Examplitriptan",
                **alex,
            ),
            person("Jordan", person_entity="person.jordan"),
        ],
    )


async def send(client, **msg: Any) -> dict[str, Any]:
    await client.send_json_auto_id(msg)
    return await client.receive_json()


def no_coordinates_or_snapshot(data: Any) -> None:
    text = json.dumps(data)
    for forbidden in ("latitude", "longitude", "snapshot", "hpa", "pressure"):
        assert forbidden not in text.lower(), forbidden
    for number in (FAKE_LATITUDE, FAKE_LONGITUDE, round(FAKE_LATITUDE, 2)):
        assert str(number) not in text


# --- people ----------------------------------------------------------------------


async def test_people_shape(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    entry = await place(hass, symptom_detail=True)
    client = await hass_ws_client(hass)
    reply = await send(client, type="migraine_barometer/people")
    assert reply["success"]
    people = {p["name"]: p for p in reply["result"]["people"]}
    assert set(people) == {"Alex", "Jordan"}

    alex = people["Alex"]
    subentry_id = next(s for s, sub in entry.subentries.items() if sub.title == "Alex")
    device = dr.async_get(hass).async_get_device_by_identifier(
        ("migraine_barometer", subentry_id), entry.entry_id
    )
    assert alex["subentry_id"] == subentry_id
    assert alex["place_entry_id"] == entry.entry_id
    assert alex["device_id"] == device.id
    assert alex["attack_entity"] == ATTACK
    assert alex["medications"] == ["Fakeprofen", "Examplitriptan"]
    assert alex["groups"] == {
        "basics": True,
        "common_triggers": False,
        "symptom_detail": True,
        "track_menstrual_cycle": False,
    }
    # Only enabled groups' fields, in log_fields order (the single source).
    keys = [f["key"] for f in alex["fields"]]
    assert keys == [
        f.key for f in FIELDS if f.group in ("core", "basics", "symptom_detail")
    ]
    assert keys[0] == "end_time"
    by_key = {f["key"]: f for f in alex["fields"]}
    assert by_key["headache_severity"] == {
        "key": "headache_severity", "group": "basics", "kind": "number",
        "min": 0, "max": 10, "step": 1,
    }
    assert by_key["sleep_hours"]["unit"] == "h"
    assert by_key["sleep_hours"]["step"] == 0.5
    assert by_key["aura_side"]["kind"] == "select"
    assert by_key["aura_side"]["options"] == ["left", "right", "both", "none"]
    assert by_key["aura_type"]["kind"] == "multiselect"
    assert by_key["nausea"]["kind"] == "boolean"
    assert by_key["last_meal"]["kind"] == "time"
    assert by_key["notes"] == {
        "key": "notes", "group": "basics", "kind": "text", "max_length": 2000,
    }
    assert {f["kind"] for f in alex["fields"]} <= {
        "number", "boolean", "time", "text", "select", "multiselect"
    }
    # Jordan has the defaults: Basics only, no medications.
    jordan = people["Jordan"]
    assert jordan["medications"] == []
    assert {f["group"] for f in jordan["fields"]} == {"core", "basics"}
    assert {"key": "end_time", "group": "core", "kind": "time"} in jordan["fields"]
    no_coordinates_or_snapshot(reply["result"])


async def test_people_follows_a_renamed_or_disabled_attack_entity(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    await place(hass)
    registry = er.async_get(hass)
    registry.async_update_entity(ATTACK, new_entity_id="binary_sensor.alex_attack")
    client = await hass_ws_client(hass)
    reply = await send(client, type="migraine_barometer/people")
    alex = next(p for p in reply["result"]["people"] if p["name"] == "Alex")
    assert alex["attack_entity"] == "binary_sensor.alex_attack"

    registry.async_update_entity(
        "binary_sensor.alex_attack", disabled_by=er.RegistryEntryDisabler.USER
    )
    reply = await send(client, type="migraine_barometer/people")
    alex = next(p for p in reply["result"]["people"] if p["name"] == "Alex")
    assert alex["attack_entity"] is None


# --- entry -----------------------------------------------------------------------


async def test_entry_shape_without_coordinates_or_snapshot(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    entry = await place(hass, **ALL_GROUPS)
    await hass.config.async_set_time_zone("Europe/Paris")
    onset = NOW - timedelta(minutes=30)
    started = await act(hass, "start", onset=onset.isoformat())
    await act(hass, "medication", name="Fakeprofen", time=(NOW - timedelta(minutes=10)).isoformat())
    await act(
        hass, "update", headache_severity=6, notes="Example note",
        last_meal=(NOW - timedelta(hours=3)).isoformat(), aura_type=["visual"],
    )
    stored = entry.runtime_data.log.entries[0]
    assert stored["snapshot"], "the test needs a real snapshot to leave out"

    client = await hass_ws_client(hass)
    reply = await send(
        client, type="migraine_barometer/entry",
        entity_id=ATTACK, entry_id=started["entry_id"],
    )
    assert reply["success"]
    result = reply["result"]
    assert set(result) == {
        "entry_id", "status", "onset", "aura_end", "medications", "fields",
        "created", "updated", "conditions", "summary",
        # Concluding, Headache eased's source, and check-ins.
        "concluded_at", "concluded_by", "end_time_source", "checkins",
        "check_in_due", "next_check_in",
    }
    assert result["entry_id"] == started["entry_id"]
    assert result["status"] == "open"
    # Local ISO with the offset (Paris is UTC+1 in March).
    assert result["onset"] == "2026-03-01T12:30:00+01:00"
    assert result["aura_end"] is None
    assert result["medications"] == [
        {"name": "Fakeprofen", "time": "2026-03-01T12:50:00+01:00"}
    ]
    assert result["fields"] == {
        "headache_severity": 6,
        "notes": "Example note",
        "last_meal": "2026-03-01T10:00:00+01:00",
        "aura_type": ["visual"],
    }
    assert result["created"] == "2026-03-01T13:00:00+01:00"
    assert result["conditions"] == "recorded"
    assert "Severity 6/10" in result["summary"]
    assert result["concluded_at"] is None and result["concluded_by"] is None
    assert result["end_time_source"] is None
    assert result["checkins"] == []
    assert result["check_in_due"] is None
    # Two hours after the first dose (12:50).
    assert result["next_check_in"] == {
        "entry_id": started["entry_id"],
        "kind": "two_hour",
        "due_at": "2026-03-01T14:50:00+01:00",
    }
    no_coordinates_or_snapshot(result)


async def test_entry_errors(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    started = await act(hass, "start")
    client = await hass_ws_client(hass)

    reply = await send(
        client, type="migraine_barometer/entry", entity_id=ATTACK, entry_id="nope"
    )
    assert not reply["success"]
    assert reply["error"]["code"] == "not_found"

    # Alex's entry asked for through Jordan's entity: not Jordan's, so not found.
    reply = await send(
        client, type="migraine_barometer/entry",
        entity_id="binary_sensor.jordan_attack_in_progress",
        entry_id=started["entry_id"],
    )
    assert reply["error"]["code"] == "not_found"

    hass.states.async_set("sensor.outdoor", "5")
    reply = await send(
        client, type="migraine_barometer/entry",
        entity_id="sensor.outdoor", entry_id=started["entry_id"],
    )
    assert reply["error"]["code"] == "not_a_person"

    reply = await send(client, type="migraine_barometer/entry", entity_id=ATTACK)
    assert reply["error"]["code"] == "invalid_format"


# --- subscribe -------------------------------------------------------------------


async def test_subscribe_fires_on_every_change_and_unsubscribes(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    await place(hass)
    client = await hass_ws_client(hass)
    reply = await send(client, type="migraine_barometer/subscribe", entity_id=ATTACK)
    assert reply["success"]
    sub_id = reply["id"]

    async def next_change() -> list[str]:
        event = await client.receive_json()
        assert event["id"] == sub_id
        assert event["type"] == "event"
        assert set(event["event"]) == {
            "changed", "current_entry_id", "check_in_due", "next_check_in",
        }
        return event["event"]["changed"]

    started = await act(hass, "start")
    assert await next_change() == [started["entry_id"]]
    await act(hass, "update", headache_severity=4)
    assert await next_change() == [started["entry_id"]]
    await act(hass, "save")
    assert await next_change() == [started["entry_id"]]
    await act(hass, "edit_entry", entry_id=started["entry_id"], headache_severity=5)
    assert await next_change() == [started["entry_id"]]
    added = await act(hass, "add_entry", onset=(NOW - timedelta(days=3)).isoformat())
    assert await next_change() == [added["entry_id"]]
    await act(hass, "delete_entry", entry_id=added["entry_id"])
    assert await next_change() == [added["entry_id"]]
    second = await act(hass, "start")
    # The saved one was concluded by it.
    assert await next_change() == [second["entry_id"], started["entry_id"]]
    await act(hass, "discard")
    assert await next_change() == [second["entry_id"]]

    # Another person's change isn't sent to Alex's subscription.
    await hass.services.async_call(
        "migraine_barometer", "start",
        {"entity_id": "binary_sensor.jordan_attack_in_progress"},
        blocking=True,
    )
    reply = await send(client, type="ping")
    assert reply["type"] == "pong", "no event for Jordan's change came first"

    reply = await send(
        client, type="unsubscribe_events", subscription=sub_id
    )
    assert reply["success"]
    await act(hass, "start")
    reply = await send(client, type="ping")
    assert reply["type"] == "pong", "no event after unsubscribing"


async def test_subscribe_survives_a_reload_and_stops_on_close(
    hass: HomeAssistant, frozen, hass_ws_client
) -> None:
    entry = await place(hass)
    client = await hass_ws_client(hass)
    reply = await send(client, type="migraine_barometer/subscribe", entity_id=ATTACK)
    sub_id = reply["id"]

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    started = await act(hass, "start")
    event = await client.receive_json()
    assert event["id"] == sub_id
    assert event["event"]["changed"] == [started["entry_id"]]
    assert event["event"]["current_entry_id"] == started["entry_id"]

    from custom_components.migraine_barometer.log import SIGNAL_LOG_CHANGED

    def listeners() -> int:
        return len(hass.data.get("dispatcher", {}).get(SIGNAL_LOG_CHANGED, {}))

    # The subscription, and the forecast card's pattern tracker.
    assert listeners() == 2
    await client.close()
    await hass.async_block_till_done()
    assert listeners() == 1


async def test_subscribe_unknown_entity(hass: HomeAssistant, frozen, hass_ws_client) -> None:
    await place(hass)
    client = await hass_ws_client(hass)
    reply = await send(
        client, type="migraine_barometer/subscribe", entity_id="sensor.nothing_here"
    )
    assert not reply["success"]
    assert reply["error"]["code"] == "not_a_person"
