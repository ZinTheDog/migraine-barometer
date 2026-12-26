"""Request IDs: a save that's sent again is applied once.

People, medications and values are all made up.
"""

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.migraine_barometer.log import REQUEST_LIMIT
from custom_components.migraine_barometer.services import HANDLERS, READ_ONLY

from .conftest import NOW, person, setup_place
from .test_log_history import ATTACK, JORDAN_ATTACK, act, ago, entries, place



def stored(hass_storage, entry) -> dict[str, Any]:
    return hass_storage[f"migraine_barometer.{entry.entry_id}"]


def person_id(entry) -> str:
    """Alex's."""
    return next(key for key, item in entry.subentries.items() if item.title == "Alex")


def rid(number: int = 1) -> str:
    return f"request-for-tests-{number:04}"


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


@pytest.fixture
async def entry(hass: HomeAssistant, frozen, mock_open_meteo):
    return await place(hass)


def strip(data: Any) -> Any:
    """The log without IDs and saved times, to compare two of them."""
    text = json.dumps(data, sort_keys=True, default=str)
    return json.loads(text)


# Each action that changes the log: what comes first, and the call.
SAVES = {
    "start": ([], {}),
    "medication": (["start"], {"name": "Fakeprofen"}),
    "add_dose": (["start"], {"name": "Fakeprofen"}),
    "aura_ended": (["start"], {}),
    "update": (["start"], {"headache_severity": 4}),
    "save": (["start"], {}),
    "discard": (["start"], {}),
    "conclude": (["start"], {}),
    "reopen": (["start", "conclude"], {}),
    "check_in": (["start"], {"pain": "mild", "function": "slowed", "note": "made up"}),
    "add_entry": ([], {"onset": ago(days=3)}),
    "edit_entry": (["start"], {"notes": "made up"}),
    "delete_entry": (["start"], {}),
}


def test_every_action_that_changes_the_log_is_covered() -> None:
    assert set(SAVES) == set(HANDLERS) - READ_ONLY - {"add_medication"}


async def prepared(hass: HomeAssistant, entry, action: str) -> dict[str, Any]:
    first, data = SAVES[action]
    for name in first:
        await act(hass, name)
    if action in ("edit_entry", "delete_entry"):
        data = {**data, "entry_id": entries(entry)[-1]["id"]}
    return data


@pytest.mark.parametrize("action", SAVES)
async def test_a_repeat_changes_nothing_and_answers_the_same(
    hass: HomeAssistant, entry, frozen, action: str
) -> None:
    data = await prepared(hass, entry, action)
    first = await act(hass, action, request_id=rid(), **data)
    before = strip(entries(entry))
    frozen.tick(30)
    assert await act(hass, action, request_id=rid(), request_age=30, **data) == first
    assert strip(entries(entry)) == before


@pytest.mark.parametrize("action", SAVES)
async def test_the_answer_is_the_same_as_without_an_id(
    hass: HomeAssistant, entry, frozen, action: str
) -> None:
    data = await prepared(hass, entry, action)
    known = await act(hass, action, request_id=rid(), **data)
    if action in ("start", "add_entry"):
        await act(hass, "delete_entry", entry_id=known["entry_id"])
    elif action in ("discard", "delete_entry", "save", "conclude", "reopen"):
        for item in list(entries(entry)):
            await act(hass, "delete_entry", entry_id=item["id"])
        data = await prepared(hass, entry, action)
    plain = await act(hass, action, **data)
    assert {**plain, "entry_id": 0} == {**known, "entry_id": 0}


@pytest.mark.parametrize("action", SAVES)
async def test_two_at_once_apply_once(
    hass: HomeAssistant, entry, frozen, action: str, hass_storage
) -> None:
    data = await prepared(hass, entry, action)
    changes = []
    entry.runtime_data.log.async_add_listener(lambda: changes.append(1))
    one, two, three = await asyncio.gather(
        *(act(hass, action, request_id=rid(), **data) for _ in range(3))
    )
    assert one == two == three
    assert len(changes) == 1
    assert stored(hass_storage, entry)["data"]["entries"] == entries(entry)


async def test_a_repeat_waits_until_the_first_is_stored(
    hass: HomeAssistant, entry, frozen, monkeypatch
) -> None:
    """The second call mustn't say "saved" while the first is still writing."""
    await act(hass, "start")
    store = entry.runtime_data.log._store
    real, gate, order = store.async_save, asyncio.Event(), []

    async def slow(data):
        await gate.wait()
        await real(data)
        order.append("written")

    monkeypatch.setattr(store, "async_save", slow)
    calls = [
        hass.async_create_task(act(hass, "add_dose", request_id=rid(), name="Fakeprofen"))
        for _ in range(2)
    ]
    for call in calls:
        call.add_done_callback(lambda _: order.append("answered"))
    for _ in range(20):
        await asyncio.sleep(0)
    assert order == []
    gate.set()
    await asyncio.gather(*calls)
    assert order[0] == "written"
    assert len(entries(entry)[0]["medications"]) == 1


async def test_a_repeat_after_a_restart(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    await act(hass, "start")
    first = await act(hass, "add_dose", request_id=rid(), name="Fakeprofen")
    assert rid() in stored(hass_storage, entry)["data"]["requests"]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    frozen.tick(60)
    again = await act(hass, "add_dose", request_id=rid(), request_age=60, name="Fakeprofen")
    assert again == first
    assert len(entries(entry)[0]["medications"]) == 1


async def test_an_id_is_for_one_person_action_and_content(
    hass: HomeAssistant, entry, frozen
) -> None:
    await act(hass, "start")
    await act(hass, "start", JORDAN_ATTACK)
    await act(hass, "add_dose", request_id=rid(), name="Fakeprofen")
    before = strip(entries(entry))
    for action, target, data in (
        ("add_dose", ATTACK, {"name": "Examplitriptan"}),
        ("add_dose", ATTACK, {"name": "Fakeprofen", "time": ago(minutes=5)}),
        ("medication", ATTACK, {"name": "Fakeprofen"}),
        ("add_dose", JORDAN_ATTACK, {"name": "Fakeprofen"}),
        ("discard", ATTACK, {}),
    ):
        with pytest.raises(ServiceValidationError) as err:
            await act(hass, action, target, request_id=rid(), **data)
        assert err.value.translation_key == "request_id_reused"
        assert rid() not in str(err.value)
    assert strip(entries(entry)) == before


async def test_the_same_dose_with_a_new_id_is_a_new_dose(
    hass: HomeAssistant, entry, frozen
) -> None:
    """Four hours later, or from another device a second later."""
    await act(hass, "start")
    await act(hass, "add_dose", request_id=rid(1), name="Fakeprofen")
    frozen.tick(1)
    await act(hass, "add_dose", request_id=rid(2), name="Fakeprofen")
    frozen.tick(4 * 3600)
    await act(hass, "add_dose", request_id=rid(3), name="Fakeprofen")
    await act(hass, "add_dose", name="Fakeprofen")
    await act(hass, "add_dose", name="Fakeprofen")
    assert len(entries(entry)[0]["medications"]) == 5


async def test_a_refused_save_is_not_remembered(
    hass: HomeAssistant, entry, frozen
) -> None:
    with pytest.raises(ServiceValidationError):
        await act(hass, "add_dose", request_id=rid(), name="Fakeprofen")
    assert entry.runtime_data.log.requests == {}
    # What follows, without an ID, isn't taken for the refused one.
    await act(hass, "start")
    assert entry.runtime_data.log.requests == {}
    await act(hass, "add_dose", request_id=rid(), name="Fakeprofen")
    assert len(entries(entry)[0]["medications"]) == 1


async def test_a_late_repeat_is_logged_at_the_tap(
    hass: HomeAssistant, entry, frozen
) -> None:
    """The first try never arrived; the second says how long ago the tap was."""
    age = {"request_age": 90}
    tapped = (NOW - timedelta(seconds=90)).isoformat()
    await act(hass, "start", request_id=rid(1), request_age=600)
    await act(hass, "medication", request_id=rid(2), name="Fakeprofen", **age)
    await act(hass, "add_dose", request_id=rid(3), name="Fakeprofen", **age)
    await act(hass, "aura_ended", request_id=rid(4), **age)
    await act(hass, "check_in", request_id=rid(5), pain="mild", function="normal", **age)
    (log,) = entries(entry)
    assert log["onset"] == (NOW - timedelta(minutes=10)).isoformat()
    assert [dose["time"] for dose in log["medications"]] == [tapped, tapped]
    assert log["aura_end"] == log["checkins"][0]["time"] == tapped
    # A time the person chose isn't moved.
    chosen = ago(minutes=3)
    await act(hass, "add_dose", request_id=rid(6), name="Fakeprofen", time=chosen, **age)
    assert log["medications"][-1]["time"] == chosen


async def test_ids_are_limited_in_number_and_age(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    await act(hass, "start")
    log = entry.runtime_data.log
    old = {"person": "x", "action": "start", "content": "y", "result": {"entry_id": "z"}}
    log.requests = {rid(n): {**old, "at": NOW.isoformat()} for n in range(REQUEST_LIMIT)}
    await act(hass, "add_dose", request_id=rid(9999), name="Fakeprofen")
    kept = stored(hass_storage, entry)["data"]["requests"]
    assert len(kept) == REQUEST_LIMIT
    assert rid(9999) in kept and rid(0) not in kept
    frozen.tick(timedelta(days=7, minutes=1))
    await act(hass, "add_entry", onset=ago(days=30))
    assert "requests" not in stored(hass_storage, entry)["data"]


async def test_deleting_an_attack_leaves_nothing_about_it(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    started = await act(hass, "start", request_id=rid(1))
    await act(hass, "add_dose", request_id=rid(2), name="Fakeprofen")
    check_in = {"pain": "severe", "function": "lie_down", "note": "secret words"}
    await act(hass, "check_in", request_id=rid(3), **check_in)
    await act(hass, "discard", request_id=rid(4))
    text = json.dumps(stored(hass_storage, entry))
    for word in ("Fakeprofen", "severe", "lie_down", "secret words"):
        assert word not in text
    kept = stored(hass_storage, entry)["data"]["requests"]
    assert [kept[rid(n)]["content"] for n in (1, 2, 3)] == [None] * 3
    # A save that turns up late still changes nothing.
    again = await act(hass, "add_dose", request_id=rid(2), name="Fakeprofen")
    assert again["entry_id"] == started["entry_id"]
    await act(hass, "start", request_id=rid(1))
    assert entries(entry) == []


@pytest.mark.parametrize("action", ["discard", "save", "conclude", "add_dose", "medication", "check_in", "update", "aura_ended"])
async def test_a_save_for_an_attack_that_is_gone_never_changes_another(
    hass: HomeAssistant, entry, frozen, action: str
) -> None:
    data = SAVES[action][1]
    old = await act(hass, "start")
    await act(hass, "discard")
    for start_another in (False, True):
        if start_another:
            await act(hass, "start")
        before = strip(entries(entry))
        with pytest.raises(ServiceValidationError) as err:
            await act(hass, action, request_id=rid(), request_entry=old["entry_id"], **data)
        assert err.value.translation_key == "attack_changed"
        assert strip(entries(entry)) == before
    # For the right one it's applied; the repeat, after that, still is fine.
    right = entries(entry)[0]["id"]
    first = await act(hass, action, request_id=rid(), request_entry=right, **data)
    assert first["entry_id"] == right
    assert await act(hass, action, request_id=rid(), request_entry=right, **data) == first


async def test_a_bad_id_is_refused(hass: HomeAssistant, entry, frozen) -> None:
    for bad in ("", "short", "x" * 65, "has spaces in it, too many", rid() + "\n"):
        with pytest.raises(vol.Invalid):
            await act(hass, "start", request_id=bad)
    for bad in (-1, 10**9):
        with pytest.raises(vol.Invalid):
            await act(hass, "start", request_id=rid(), request_age=bad)
    with pytest.raises(vol.Invalid):
        await act(hass, "add_medication", name="Fakeprofen", request_id=rid())
    assert entries(entry) == []


async def test_ids_show_up_nowhere(
    hass: HomeAssistant, entry, frozen, hass_ws_client, caplog, tmp_path: Path
) -> None:
    from custom_components.migraine_barometer.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    hass.config.media_dirs = {"local": str(tmp_path / "media")}
    started = await act(hass, "start", request_id=rid(1))
    await act(hass, "add_dose", request_id=rid(2), name="Fakeprofen")
    await act(hass, "save", request_id=rid(3))
    with pytest.raises(ServiceValidationError):
        await act(hass, "add_dose", request_id=rid(1), name="Fakeprofen")
    exported = await act(hass, "export_csv", None)
    seen = [
        (tmp_path / "media" / exported["file"]).read_text(encoding="utf-8-sig"),
        json.dumps(await async_get_config_entry_diagnostics(hass, entry), default=str),
        json.dumps([state.as_dict() for state in hass.states.async_all()], default=str),
        json.dumps(await act(hass, "list_entries", None), default=str),
        # Ours only: the test tools log what's written to storage.
        "\n".join(
            record.getMessage()
            for record in caplog.records
            if "migraine_barometer" in record.name
        ),
    ]
    client = await hass_ws_client(hass)
    for extra in (
        {"type": "migraine_barometer/people"},
        {
            "type": "migraine_barometer/entry",
            "entity_id": ATTACK,
            "entry_id": started["entry_id"],
        },
    ):
        await client.send_json_auto_id(extra)
        seen.append(json.dumps(await client.receive_json()))
    events = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.alex_attacks",
            "start_date_time": ago(days=2),
            "end_date_time": (dt_util.utcnow() + timedelta(days=2)).isoformat(),
        },
        blocking=True,
        return_response=True,
    )
    seen.append(json.dumps(events, default=str))
    assert len(events["calendar.alex_attacks"]["events"]) == 1
    for text in seen:
        assert "request-for-tests" not in text


async def test_an_older_version_can_open_the_log(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    """0.1.0 reads only "entries" from the same format (1.2)."""
    await act(hass, "start", request_id=rid())
    file = stored(hass_storage, entry)
    assert (file["version"], file["minor_version"]) == (1, 2)
    assert file["data"]["entries"] == entries(entry)
    assert set(file["data"]) == {"entries", "requests"}
    # What such a version leaves behind opens here again.
    file["data"] = {"entries": file["data"]["entries"]}
    entry.runtime_data.log.requests = {rid(): 1}
    await entry.runtime_data.log.async_load()
    assert entry.runtime_data.log.requests == {}


# --- A dose for a chosen attack, and edits of an entry that changed ---


async def fetched(hass: HomeAssistant, client, entry_id: str) -> dict[str, Any]:
    """The entry as the card gets it."""
    await client.send_json_auto_id(
        {"type": "migraine_barometer/entry", "entity_id": ATTACK, "entry_id": entry_id}
    )
    return (await client.receive_json())["result"]


async def test_a_dose_can_go_to_a_chosen_attack(
    hass: HomeAssistant, entry, frozen
) -> None:
    older = (await act(hass, "start", onset=ago(hours=20)))["entry_id"]
    await act(hass, "save")
    newer = (await act(hass, "start"))["entry_id"]
    log = entry.runtime_data.log
    for number, name in enumerate(("Fakeprofen", "Examplitriptan")):
        call = {"entry_id": older, "request_entry": older, "request_id": rid(number), "name": name}
        first = await act(hass, "add_dose", **call)
        assert first["entry_id"] == older
        assert await act(hass, "add_dose", request_age=9, **call) == first
    names = [dose["name"] for dose in log.get_entry(person_id(entry), older)["medications"]]
    assert names == ["Fakeprofen", "Examplitriptan"]
    assert log.get_entry(person_id(entry), newer)["medications"] == []
    # Without one it goes to the newest, as before; also without an ID.
    await act(hass, "add_dose", name="Fakeprofen")
    assert len(log.get_entry(person_id(entry), newer)["medications"]) == 1
    await act(hass, "add_dose", entry_id=older, name="Fakeprofen")
    assert len(log.get_entry(person_id(entry), older)["medications"]) == 3


async def test_a_dose_for_an_attack_that_is_not_there(
    hass: HomeAssistant, entry, frozen
) -> None:
    other = (await act(hass, "start", JORDAN_ATTACK))["entry_id"]
    await act(hass, "start")
    before = strip(entries(entry))
    for missing in (other, "nothing"):
        with pytest.raises(ServiceValidationError) as err:
            await act(hass, "add_dose", entry_id=missing, name="Fakeprofen")
        assert err.value.translation_key == "entry_not_found"
    assert strip(entries(entry)) == before


async def test_an_edit_of_an_entry_that_changed_is_refused(
    hass: HomeAssistant, entry, frozen, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    entry_id = (await act(hass, "start"))["entry_id"]
    seen = (await fetched(hass, client, entry_id))["updated"]
    frozen.tick(1)
    await act(hass, "add_dose", name="Fakeprofen")
    edit = {"entry_id": entry_id, "medications": [{"name": "Examplitriptan"}]}
    with pytest.raises(ServiceValidationError) as err:
        await act(hass, "edit_entry", request_id=rid(), request_updated=seen, **edit)
    assert err.value.translation_key == "entry_changed"
    assert [m["name"] for m in entries(entry)[0]["medications"]] == ["Fakeprofen"]
    # The same ID can be used again for what replaces it.
    seen = (await fetched(hass, client, entry_id))["updated"]
    frozen.tick(1)
    edit["medications"].insert(0, {"name": "Fakeprofen"})
    first = await act(hass, "edit_entry", request_id=rid(), request_updated=seen, **edit)
    # A repeat is answered, though the entry has changed since.
    frozen.tick(1)
    await act(hass, "add_dose", name="Fakeprofen")
    assert await act(hass, "edit_entry", request_id=rid(), request_updated=seen, **edit) == first
    assert len(entries(entry)[0]["medications"]) == 3


async def test_the_card_can_tell_what_is_understood(
    hass: HomeAssistant, entry, frozen, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "migraine_barometer/people"})
    people = (await client.receive_json())["result"]["people"]
    assert [item["request_ids"] for item in people] == [2, 2]
