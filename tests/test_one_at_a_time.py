"""One migraine in progress per person.

People, medications and values are all made up.
"""

import asyncio
import copy
import csv
from datetime import timedelta
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import (
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.migraine_barometer.checkins import EVENT_CHECK_IN_DUE
from custom_components.migraine_barometer.export import to_csv

from .conftest import NOW
from .test_log_history import ATTACK, JORDAN_ATTACK, act, ago, entries, place
from .test_request_ids import person_id, rid, stored

CHECK_IN = {"pain": "mild", "function": "slowed"}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


@pytest.fixture
async def entry(hass: HomeAssistant, frozen, mock_open_meteo):
    return await place(hass)


def of(entry, title: str) -> list[dict[str, Any]]:
    who = next(key for key, item in entry.subentries.items() if item.title == title)
    return [item for item in entries(entry) if item["person"] == who]


def going(entry, title: str = "Alex") -> list[str]:
    return [item["id"] for item in of(entry, title) if not item["concluded_at"]]


def by_id(entry, entry_id: str) -> dict[str, Any]:
    return next(item for item in entries(entry) if item["id"] == entry_id)


async def refused(hass: HomeAssistant, action: str, *who: str, **data: Any) -> str:
    with pytest.raises(ServiceValidationError) as err:
        await act(hass, action, *who, **data)
    return err.value.translation_key


async def saved(hass: HomeAssistant, *who: str, **data: Any) -> str:
    """A saved attack: not concluded."""
    entry_id = (await act(hass, "start", *who, **data))["entry_id"]
    await act(hass, "save", *who)
    return entry_id


# --- One person ---------------------------------------------------------------------


async def test_starting_another_concludes_the_saved_one(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    old = await saved(hass)
    await act(hass, "add_dose", name="Fakeprofen")
    frozen.tick(timedelta(hours=3))
    writes = []
    store = entry.runtime_data.log._store
    save = store.async_save

    async def count(data: Any) -> None:
        writes.append(copy.deepcopy(data))
        await save(data)

    store.async_save = count
    new = (await act(hass, "start"))["entry_id"]
    before = by_id(entry, old)
    assert before["status"] == "saved"
    assert before["concluded_at"] == (NOW + timedelta(hours=3)).isoformat()
    assert before["concluded_by"] == "new_attack"
    assert [dose["name"] for dose in before["medications"]] == ["Fakeprofen"]
    # No end time is made up.
    assert "end_time" not in before["fields"]
    assert before["end_time_source"] is None
    assert going(entry) == [new]
    assert hass.states.get(ATTACK).attributes["entry_id"] == new
    # One write holds both: a crash can't leave only one of them.
    (first, *_) = writes
    assert [bool(item["concluded_at"]) for item in first["entries"]] == [True, False]


@pytest.mark.parametrize("source", ["user", "checkin"])
async def test_headache_eased_stays_as_it_was(
    hass: HomeAssistant, entry, frozen, source: str
) -> None:
    old = (await act(hass, "start"))["entry_id"]
    frozen.tick(timedelta(hours=1))
    if source == "user":
        await act(hass, "update", end_time=frozen().isoformat() + "+00:00")
    else:
        await act(hass, "update", headache_severity=6)
        await act(hass, "check_in", **CHECK_IN)
    await act(hass, "save")
    end = by_id(entry, old)["fields"]["end_time"]
    frozen.tick(timedelta(hours=1))
    await act(hass, "start")
    assert by_id(entry, old)["fields"]["end_time"] == end
    assert by_id(entry, old)["end_time_source"] == source


async def test_an_open_one_still_refuses_a_start(hass: HomeAssistant, entry) -> None:
    await act(hass, "start")
    before = copy.deepcopy(entries(entry))
    assert await refused(hass, "start") == "already_open"
    assert entries(entry) == before


async def test_a_refused_start_concludes_nothing(hass: HomeAssistant, entry) -> None:
    old = await saved(hass)
    assert await refused(hass, "start", onset=(NOW + timedelta(hours=1)).isoformat()) == "time_in_future"
    assert going(entry) == [old]


async def test_the_start_button_concludes_too(hass: HomeAssistant, entry) -> None:
    await saved(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.alex_i_m_having_a_migraine"}, blocking=True
    )
    assert len(going(entry)) == 1
    assert len(entries(entry)) == 2


async def test_the_old_one_gets_no_more_check_ins(
    hass: HomeAssistant, entry, frozen
) -> None:
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    old = await saved(hass)
    frozen.tick(timedelta(hours=1))
    new = (await act(hass, "start"))["entry_id"]
    await hass.async_block_till_done()
    for hours in (2, 3, 25, 26):
        when = NOW + timedelta(hours=hours, seconds=1)
        frozen.move_to(when)
        async_fire_time_changed(hass, when)
        await hass.async_block_till_done()
    assert {event.data["entry_id"] for event in events} == {new}
    assert old not in going(entry)


async def test_a_repeat_concludes_and_starts_once(
    hass: HomeAssistant, entry, frozen
) -> None:
    old = await saved(hass)
    frozen.tick(60)
    first = await act(hass, "start", request_id=rid(), request_entry=old)
    # Saved, and another check-in later, the same start arrives again.
    await act(hass, "save")
    before = copy.deepcopy(entries(entry))
    frozen.tick(60)
    assert await act(hass, "start", request_id=rid(), request_entry=old, request_age=60) == first
    assert entries(entry) == before
    assert going(entry) == [first["entry_id"]]


async def test_two_devices_start_at_the_same_moment(hass: HomeAssistant, entry) -> None:
    old = await saved(hass)
    results = await asyncio.gather(
        *(act(hass, "start", request_id=rid(n), request_entry=old) for n in range(2)),
        return_exceptions=True,
    )
    assert sorted(type(item).__name__ for item in results) == ["ServiceValidationError", "dict"]
    assert len(entries(entry)) == 2
    assert len(going(entry)) == 1


async def test_a_start_never_concludes_one_the_person_has_not_seen(
    hass: HomeAssistant, entry, frozen
) -> None:
    """A start held up on one phone, while another one was started and saved."""
    old = await saved(hass)
    frozen.tick(60)
    newer = await saved(hass)
    before = copy.deepcopy(entries(entry))
    for seen in (old, ""):  # "": there was none
        assert await refused(hass, "start", request_id=rid(), request_entry=seen) == "attack_changed"
        assert entries(entry) == before
    # The one they saw was concluded since: nothing is in the way.
    await act(hass, "conclude")
    await act(hass, "start", request_id=rid(), request_entry=newer)
    assert len(going(entry)) == 1


async def test_a_dose_for_the_old_one_after_the_new_one_started(
    hass: HomeAssistant, entry, frozen
) -> None:
    old = await saved(hass)
    frozen.tick(600)
    new = (await act(hass, "start"))["entry_id"]
    await act(
        hass, "add_dose", entry_id=old, request_entry=old, request_id=rid(),
        request_age=900, name="Fakeprofen",
    )
    assert [dose["time"] for dose in by_id(entry, old)["medications"]] == [
        (NOW - timedelta(seconds=300)).isoformat()
    ]
    assert by_id(entry, new)["medications"] == []
    assert going(entry) == [new]


async def test_other_ways_to_end_up_with_two(hass: HomeAssistant, entry, frozen) -> None:
    current = await saved(hass, onset=ago(hours=5))
    # A past attack, also a newer one.
    for onset in (ago(hours=20), ago(minutes=5)):
        added = await act(hass, "add_entry", onset=onset)
        assert by_id(entry, added["entry_id"])["concluded_by"] == "added"
    # An edit, a check-in or a dose on a concluded one.
    past = added["entry_id"]
    await act(hass, "edit_entry", entry_id=past, onset=ago(minutes=2), notes="made up")
    await act(hass, "add_dose", entry_id=past, name="Fakeprofen")
    await act(hass, "check_in", kind="manual", **CHECK_IN)
    assert going(entry) == [current]
    # An added one that is in progress itself is concluded by the next start.
    await act(hass, "conclude")
    recent = (await act(hass, "add_entry", onset=ago(hours=1)))["entry_id"]
    assert going(entry) == [recent]
    await act(hass, "start")
    assert len(going(entry)) == 1
    assert by_id(entry, recent)["concluded_by"] == "new_attack"


async def test_the_card_hears_about_both(
    hass: HomeAssistant, entry, hass_ws_client
) -> None:
    client = await hass_ws_client(hass)
    old = await saved(hass)
    await client.send_json_auto_id({"type": "migraine_barometer/people"})
    people = (await client.receive_json())["result"]["people"]
    assert [item["one_at_a_time"] for item in people] == [True, True]
    await client.send_json_auto_id({"type": "migraine_barometer/subscribe", "entity_id": ATTACK})
    await client.receive_json()
    new = (await act(hass, "start"))["entry_id"]
    event = (await client.receive_json())["event"]
    assert set(event["changed"]) == {old, new}
    assert event["current_entry_id"] == new


# --- A log from before, with several ----------------------------------------------------


async def test_several_from_before_become_one(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    for hours in (30, 20, 10):
        await saved(hass, onset=ago(hours=hours))
        await act(hass, "add_dose", name="Fakeprofen")
    jordans = await saved(hass, JORDAN_ATTACK, onset=ago(hours=40))
    file = stored(hass_storage, entry)
    for item in file["data"]["entries"]:
        item.update(concluded_at=None, concluded_by=None)  # as b18 left them
    before = copy.deepcopy(file["data"]["entries"])
    assert await hass.config_entries.async_unload(entry.entry_id)
    frozen.tick(60)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    first, second, newest = of(entry, "Alex")
    assert going(entry) == [newest["id"]]
    assert going(entry, "Jordan") == [jordans]
    # (Only its check-in, due since, has had its event.)
    assert {**newest, "check_ins_notified": []} == {**before[2], "check_ins_notified": []}
    marks = {"status", "concluded_at", "concluded_by", "updated", "check_ins_notified"}
    for now, was in ((first, before[0]), (second, before[1])):
        assert {k: v for k, v in now.items() if k not in marks} == {
            k: v for k, v in was.items() if k not in marks
        }
        assert now["concluded_by"] == "new_attack"
        assert "end_time" not in now["fields"]
    # Written straight away, in the same format, so an older version can open it.
    assert stored(hass_storage, entry)["data"]["entries"] == entries(entry)
    assert stored(hass_storage, entry)["minor_version"] == 2
    row = next(csv.DictReader(to_csv(entries(entry), {}).lstrip("\ufeff").splitlines()))
    assert "new_attack" in row.values()


async def test_a_very_old_one_ends_at_72_hours(
    hass: HomeAssistant, entry, frozen, hass_storage
) -> None:
    onset = NOW - timedelta(hours=71)
    old = await saved(hass, onset=onset.isoformat())
    await saved(hass)
    by_id(entry, old).update(concluded_at=None, concluded_by=None)
    log = entry.runtime_data.log
    await log._async_store()
    frozen.tick(timedelta(hours=5))
    await log.async_load()
    assert by_id(entry, old)["concluded_at"] == (onset + timedelta(hours=72)).isoformat()
    assert by_id(entry, old)["concluded_by"] == "auto"
    # And written at once: here nothing else (a check-in's event) stores it.
    assert stored(hass_storage, entry)["data"]["entries"] == entries(entry)


async def test_a_normal_log_is_not_written_when_it_loads(
    hass: HomeAssistant, entry
) -> None:
    await saved(hass)
    log = entry.runtime_data.log
    before = copy.deepcopy(log.entries)

    async def never(data: Any) -> None:
        raise AssertionError("written")

    log._store.async_save = never
    await log.async_load()
    assert log.entries == before


# --- Two people -------------------------------------------------------------------------


async def test_two_people_at_once_never_touch_each_other(
    hass: HomeAssistant, entry, frozen
) -> None:
    jordan = (await act(hass, "start", JORDAN_ATTACK, onset=ago(minutes=30)))["entry_id"]
    alex = (await act(hass, "start"))["entry_id"]
    assert going(entry) == [alex]
    assert going(entry, "Jordan") == [jordan]

    def others() -> Any:
        states = [
            (state.entity_id, state.state, dict(state.attributes))
            for state in hass.states.async_all()
            if "jordan" in state.entity_id
        ]
        return copy.deepcopy((of(entry, "Jordan"), states))

    before = others()
    assert hass.states.get("calendar.jordan_attacks").state == "on"
    await act(hass, "add_dose", entry_id=alex, name="Fakeprofen", request_id=rid(1))
    await act(hass, "check_in", request_id=rid(2), request_entry=alex, **CHECK_IN)
    await act(hass, "aura_ended")
    await act(hass, "save")
    second = await act(hass, "start", request_id=rid(3), request_entry=alex)
    await act(hass, "start", request_id=rid(3), request_entry=alex)
    await act(hass, "conclude")
    await saved(hass)
    await act(hass, "start")
    await act(hass, "discard")
    await hass.async_block_till_done()
    assert others() == before
    assert by_id(entry, second["entry_id"])["concluded_by"] == "user"
    # Not even with the other person's entry in the call.
    await act(hass, "start")
    for call in (
        ("add_dose", {"entry_id": jordan, "name": "Fakeprofen"}),
        ("edit_entry", {"entry_id": jordan, "notes": "x"}),
        ("delete_entry", {"entry_id": jordan}),
    ):
        assert await refused(hass, call[0], **call[1]) == "entry_not_found"
    assert await refused(
        hass, "conclude", request_id=rid(4), request_entry=jordan
    ) == "attack_changed"
    assert others() == before
    # And Jordan's new attack leaves Alex's alone.
    alexs = copy.deepcopy(of(entry, "Alex"))
    await act(hass, "save", JORDAN_ATTACK)
    await act(hass, "start", JORDAN_ATTACK)
    assert of(entry, "Alex") == alexs
    assert len(going(entry, "Jordan")) == 1
