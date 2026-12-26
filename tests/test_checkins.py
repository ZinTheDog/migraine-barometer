"""Concluding the log, check-ins, Headache eased and add_dose.

People, medications and times are all made up. Home Assistant's time
zone is UTC here and NOW is 12:00, so the default quiet hours (22:00 to
07:00) are easy to follow.
"""

import csv
from datetime import datetime, timedelta
from typing import Any

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.migraine_barometer.checkins import (
    EVENT_CHECK_IN_DUE,
    after_quiet,
    morning_after,
)
from custom_components.migraine_barometer.export import COLUMNS, to_csv

from .conftest import NOW, person, set_fake_home, setup_place

ALEX = "person.alex"
ATTACK = "binary_sensor.alex_attack_in_progress"
QUIET = (datetime.strptime("22:00", "%H:%M").time(), datetime.strptime("07:00", "%H:%M").time())


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


async def place(hass: HomeAssistant, **settings: Any):
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    return await setup_place(
        hass, people=[person("Alex", person_entity=ALEX, medications="Fakeprofen", **settings)]
    )


async def act(hass: HomeAssistant, action: str, **data: Any) -> dict[str, Any]:
    result = await hass.services.async_call(
        "migraine_barometer", action, {"entity_id": ATTACK, **data},
        blocking=True, return_response=True,
    )
    await hass.async_block_till_done()
    return result


async def error_key(hass: HomeAssistant, action: str, **data: Any) -> str:
    with pytest.raises(ServiceValidationError) as caught:
        await act(hass, action, **data)
    return caught.value.translation_key


async def at(hass: HomeAssistant, frozen, when: datetime) -> None:
    frozen.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


def only(entry) -> dict[str, Any]:
    (logged,) = entry.runtime_data.log.entries
    return logged


def iso(value: datetime) -> str:
    return value.isoformat()


# --- Save versus Conclude -------------------------------------------------


async def test_save_doesnt_conclude_and_conclude_does(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    assert only(entry)["concluded_at"] is None
    await act(hass, "save")
    assert only(entry)["status"] == "saved"
    assert only(entry)["concluded_at"] is None

    frozen.tick(timedelta(hours=5))
    result = await act(hass, "conclude")
    logged = only(entry)
    assert logged["concluded_at"] == iso(NOW + timedelta(hours=5))
    assert logged["concluded_by"] == "user"
    assert result["concluded_at"] == "2026-03-01T17:00:00+00:00"
    assert await error_key(hass, "conclude") == "nothing_to_conclude"


async def test_conclude_saves_an_open_entry(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "conclude")
    assert only(entry)["status"] == "saved"
    assert hass.states.get(ATTACK).state == "off"


async def test_only_an_open_entry_blocks_start(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    assert await error_key(hass, "start") == "already_open"
    await act(hass, "save")  # saved, not concluded: concluded by the start
    frozen.tick(timedelta(hours=1))
    await act(hass, "start")
    assert len(entry.runtime_data.log.entries) == 2


async def test_auto_conclude_after_72_hours(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")  # left open
    await at(hass, frozen, NOW + timedelta(hours=71, minutes=59))
    assert only(entry)["concluded_at"] is None

    await at(hass, frozen, NOW + timedelta(hours=72, seconds=1))
    logged = only(entry)
    assert logged["concluded_by"] == "auto"
    assert logged["concluded_at"] == iso(NOW + timedelta(hours=72))
    assert logged["status"] == "saved"
    assert hass.states.get(ATTACK).state == "off"


async def test_auto_conclude_catches_up_after_a_restart(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "save")
    await hass.config_entries.async_unload(entry.entry_id)
    frozen.move_to(NOW + timedelta(days=4))  # Home Assistant was off
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert only(entry)["concluded_by"] == "auto"


async def test_old_past_attack_is_concluded_when_added(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "add_entry", onset=iso(NOW - timedelta(days=5)))
    logged = only(entry)
    assert logged["concluded_by"] == "auto"
    assert logged["concluded_at"] == iso(NOW - timedelta(days=2))



async def test_past_attack_from_two_days_ago_is_concluded_as_added(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Left open, it would show as In progress and ask for
    check-ins until 72 hours after its onset."""
    entry = await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "add_entry", onset=iso(NOW - timedelta(days=2)))
    logged = only(entry)
    assert (logged["concluded_by"], logged["concluded_at"]) == ("added", iso(NOW))
    assert logged["status"] == "saved"
    assert hass.states.get(ATTACK).state == "off"
    for hours in (2, 24, 72):
        await at(hass, frozen, NOW + timedelta(hours=hours))
    assert events == []
    assert only(entry)["concluded_by"] == "added"
    names = {sid: sub.title for sid, sub in entry.subentries.items()}
    header, row = to_csv(entry.runtime_data.log.entries, names).splitlines()[:2]
    assert header.split(",") == list(COLUMNS)  # the CSV columns are unchanged
    cells = dict(zip(COLUMNS, next(csv.reader([row]))))
    assert cells["concluded_by"] == "added"


async def test_recent_past_attack_with_eased_time_is_concluded(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(
        hass, "add_entry", onset=iso(NOW - timedelta(hours=3)),
        end_time=iso(NOW - timedelta(hours=1)),
    )
    assert only(entry)["concluded_by"] == "added"
    await at(hass, frozen, NOW + timedelta(hours=24))
    assert events == []


async def test_recent_past_attack_without_an_end_stays_open_to_check_ins(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "add_entry", onset=iso(NOW - timedelta(hours=3)))
    logged = only(entry)
    assert logged["concluded_at"] is None and logged["concluded_by"] is None
    assert entry.runtime_data.log.current_entry(logged["person"]) is logged
    await at(hass, frozen, NOW + timedelta(hours=21))  # 24 h after the onset
    assert [e.data["kind"] for e in events] == ["next_day"]


@pytest.mark.parametrize("save", [False, True])
async def test_adding_a_past_attack_leaves_the_current_log_alone(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client, save
) -> None:
    """Open or saved but not concluded, the real log stays the current one."""
    entry = await place(hass)
    started = await act(hass, "start")
    if save:
        await act(hass, "save")
    await act(hass, "add_entry", onset=iso(NOW - timedelta(minutes=30)))
    log = entry.runtime_data.log
    real = log.get_entry(log.entries[0]["person"], started["entry_id"])
    added = next(item for item in log.entries if item is not real)
    assert real["concluded_at"] is None
    assert real["status"] == ("saved" if save else "open")
    assert added["concluded_by"] == "added"
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "migraine_barometer/people"})
    (alex,) = (await client.receive_json())["result"]["people"]
    assert alex["current_entry_id"] == started["entry_id"]


# --- Storage migration --------------------------------------------------------------


async def test_storage_1_1_entries_get_the_new_keys(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_storage
) -> None:
    await set_fake_home(hass)
    await hass.config.async_set_time_zone("UTC")
    entry = MockConfigEntry(
        domain="migraine_barometer", entry_id="fake_entry", title="Home",
        unique_id="home", version=2, minor_version=2,
        data={"name": "Home", "zone": "zone.home"},
        subentries_data=[person("Alex", person_entity=ALEX)],
    )
    entry.add_to_hass(hass)
    alex = next(iter(entry.subentries))
    base = {"person": alex, "aura_end": None, "medications": [], "snapshot": None}
    saved_at = iso(NOW - timedelta(days=10) + timedelta(hours=6))
    hass_storage["migraine_barometer.fake_entry"] = {
        "version": 1, "minor_version": 1, "key": "migraine_barometer.fake_entry",
        "data": {"entries": [
            {**base, "id": "a", "status": "saved", "onset": iso(NOW - timedelta(days=10)),
             "created": saved_at, "updated": saved_at,
             "fields": {"end_time": iso(NOW - timedelta(days=10) + timedelta(hours=5))}},
            {**base, "id": "b", "status": "open", "onset": iso(NOW - timedelta(hours=1)),
             "created": iso(NOW), "updated": iso(NOW), "fields": {}},
        ]},
    }
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    a, b = entry.runtime_data.log.entries
    assert a["concluded_at"] == saved_at and a["concluded_by"] == "user"
    assert a["end_time_source"] == "user" and a["checkins"] == []
    assert b["concluded_at"] is None and b["concluded_by"] is None
    assert b["end_time_source"] is None and b["checkins"] == []
    assert hass_storage["migraine_barometer.fake_entry"]["minor_version"] == 2


# --- The schedule -------------------------------------------------------------------


async def test_schedule_without_a_dose(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """2 h after the onset, then 24 h after it; each event fires once."""
    await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    started = await act(hass, "start")
    await act(hass, "save")

    await at(hass, frozen, NOW + timedelta(hours=1, minutes=59))
    assert events == []
    await at(hass, frozen, NOW + timedelta(hours=2))
    assert [e.data for e in events] == [{
        "person": "Alex", "entry_id": started["entry_id"],
        "kind": "two_hour", "due_at": "2026-03-01T14:00:00+00:00",
    }]
    await at(hass, frozen, NOW + timedelta(hours=3))
    assert len(events) == 1  # still due, but the event isn't repeated

    await at(hass, frozen, NOW + timedelta(hours=24))
    assert [e.data["kind"] for e in events] == ["two_hour", "next_day"]


async def test_schedule_follows_doses(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=1))
    await act(hass, "add_dose", name="Fakeprofen")
    await at(hass, frozen, NOW + timedelta(hours=2, minutes=30))
    assert events == []  # the 2-hour check-in now follows the first dose
    await at(hass, frozen, NOW + timedelta(hours=3))
    assert [e.data["kind"] for e in events] == ["two_hour"]

    await act(hass, "add_dose", name="Fakeprofen")  # 15:00
    await at(hass, frozen, NOW + timedelta(hours=4))
    await act(hass, "add_dose", name="Fakeprofen")  # 16:00 replaces 15:00's
    await at(hass, frozen, NOW + timedelta(hours=5, minutes=30))
    assert [e.data["kind"] for e in events] == ["two_hour"]
    await at(hass, frozen, NOW + timedelta(hours=6))
    assert [e.data for e in events][-1]["kind"] == "after_dose"
    assert events[-1].data["due_at"] == "2026-03-01T18:00:00+00:00"
    assert len(only(entry)["medications"]) == 3


async def test_quiet_hours_move_a_check_in(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place(hass, quiet_start="13:00:00", quiet_end="15:30:00")
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=2))  # 14:00, quiet
    assert events == []
    await at(hass, frozen, NOW + timedelta(hours=3, minutes=30))
    assert events[0].data["due_at"] == "2026-03-01T15:30:00+00:00"


async def test_quiet_hours_maths(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")

    def utc(text: str) -> datetime:
        return datetime.fromisoformat(text)

    assert after_quiet(utc("2026-03-01T21:59:00+00:00"), QUIET) == utc("2026-03-01T21:59:00+00:00")
    assert after_quiet(utc("2026-03-01T23:00:00+00:00"), QUIET) == utc("2026-03-02T07:00:00+00:00")
    assert after_quiet(utc("2026-03-02T03:00:00+00:00"), QUIET) == utc("2026-03-02T07:00:00+00:00")
    assert after_quiet(utc("2026-03-02T07:00:00+00:00"), QUIET) == utc("2026-03-02T07:00:00+00:00")
    assert morning_after(utc("2026-03-01T15:00:00+00:00"), QUIET) == utc("2026-03-02T07:00:00+00:00")
    assert morning_after(utc("2026-03-02T03:00:00+00:00"), QUIET) == utc("2026-03-02T07:00:00+00:00")


async def test_due_check_in_and_its_default_kind(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client
) -> None:
    entry = await place(hass)
    started = await act(hass, "start")
    await act(hass, "save")
    client = await hass_ws_client(hass)

    async def people() -> dict[str, Any]:
        await client.send_json_auto_id({"type": "migraine_barometer/people"})
        (alex,) = (await client.receive_json())["result"]["people"]
        return alex

    alex = await people()
    assert alex["current_entry_id"] == started["entry_id"]
    assert alex["check_in_due"] is None
    assert alex["next_check_in"]["kind"] == "two_hour"
    assert (alex["quiet_start"], alex["quiet_end"]) == ("22:00", "07:00")

    await at(hass, frozen, NOW + timedelta(hours=2, minutes=5))
    assert (await people())["check_in_due"]["kind"] == "two_hour"
    result = await act(hass, "check_in", pain="mild", function="slowed")
    assert result["check_in"] == {
        "time": "2026-03-01T14:05:00+00:00", "kind": "two_hour",
        "pain": "mild", "function": "slowed",
    }
    alex = await people()
    assert alex["check_in_due"] is None
    assert alex["next_check_in"]["kind"] == "next_day"

    # Nothing due: an extra ("manual") check-in.
    await act(hass, "check_in", pain="none", function="normal", note="Example note")
    assert only(entry)["checkins"][-1]["kind"] == "manual"
    assert only(entry)["checkins"][-1]["note"] == "Example note"


async def test_back_to_normal_is_for_the_next_day_only(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    key = await error_key(hass, "check_in", pain="none", function="normal", back_to_normal="yes")
    assert key == "back_to_normal_next_day_only"
    await act(
        hass, "check_in", pain="none", function="normal", kind="next_day",
        back_to_normal="mostly",
    )
    assert only(entry)["checkins"][0]["back_to_normal"] == "mostly"


async def test_check_in_after_concluding(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "start")
    await act(hass, "conclude")
    assert await error_key(hass, "check_in", pain="none", function="normal") == (
        "no_current_entry"
    )
    # With a kind, within 72 hours of the onset.
    await at(hass, frozen, NOW + timedelta(hours=24))
    assert events == []  # nothing is due on a concluded entry
    await act(hass, "check_in", pain="none", function="normal", kind="next_day")
    assert only(entry)["checkins"][0]["kind"] == "next_day"
    await at(hass, frozen, NOW + timedelta(hours=73))
    key = await error_key(hass, "check_in", pain="none", function="normal", kind="next_day")
    assert key == "no_current_entry"


# --- Headache eased (end_time) ------------------------------------------------------


async def test_headache_eased_from_check_ins_and_a_recurrence(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=1))
    await act(hass, "check_in", pain="severe", function="lie_down")
    assert "end_time" not in only(entry)["fields"]

    await at(hass, frozen, NOW + timedelta(hours=2))
    await act(hass, "check_in", pain="mild", function="slowed")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=2))
    assert only(entry)["end_time_source"] == "checkin"
    await at(hass, frozen, NOW + timedelta(hours=3))
    await act(hass, "check_in", pain="none", function="normal")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=2))

    await at(hass, frozen, NOW + timedelta(hours=5))
    await act(hass, "check_in", pain="moderate", function="slowed")  # it came back
    assert "end_time" not in only(entry)["fields"]
    assert only(entry)["end_time_source"] is None
    await at(hass, frozen, NOW + timedelta(hours=8))
    await act(hass, "check_in", pain="mild", function="normal")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=8))


async def check(hass: HomeAssistant, frozen, hours: float, pain: str) -> None:
    await at(hass, frozen, NOW + timedelta(hours=hours))
    await act(hass, "check_in", pain=pain, function="slowed")


async def test_no_headache_yet_isnt_eased(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    """Aura first: there's no pain yet, so there's nothing that eased."""
    entry = await place(hass)
    await act(hass, "start")
    await check(hass, frozen, 0.5, "none")
    await check(hass, frozen, 1, "mild")
    assert "end_time" not in only(entry)["fields"]
    # The headache comes. The pain-free check-ins before it stay what they were.
    await at(hass, frozen, NOW + timedelta(hours=2))
    await act(hass, "update", headache_severity=7)
    await act(hass, "update", headache_severity=8)
    await act(hass, "update", notes="made up")
    assert "end_time" not in only(entry)["fields"]
    assert only(entry)["end_time_source"] is None
    await check(hass, frozen, 5, "mild")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=5))


async def test_severity_a_dose_and_a_check_in_of_none(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "update", headache_severity=6)
    await act(hass, "medication", name="Fakeprofen")
    await check(hass, frozen, 2, "none")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=2))
    assert only(entry)["end_time_source"] == "checkin"


async def test_a_severity_of_0_isnt_a_headache(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "update", headache_severity=0)
    await check(hass, frozen, 2, "none")
    assert "end_time" not in only(entry)["fields"]


async def test_not_eased_while_the_aura_was_still_going(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "update", headache_severity=2)
    await check(hass, frozen, 1, "none")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=1))
    await at(hass, frozen, NOW + timedelta(hours=2))
    await act(hass, "aura_ended")  # so it was still going at that check-in
    assert "end_time" not in only(entry)["fields"]
    assert only(entry)["end_time_source"] is None
    await check(hass, frozen, 3, "none")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=3))


async def test_the_aura_never_changes_a_users_time(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=2))
    await act(hass, "update", end_time=iso(NOW + timedelta(hours=1)))
    await act(hass, "aura_ended")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=1))
    assert only(entry)["end_time_source"] == "user"


async def test_a_time_stored_by_an_older_version_stays(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """0.2 also counted a check-in before the headache. Other changes to
    such an entry leave that time alone; pain after it still clears it."""
    entry = await place(hass)
    await act(hass, "start")
    await check(hass, frozen, 1, "none")
    eased = iso(NOW + timedelta(hours=1))
    logged = only(entry)
    logged["fields"]["end_time"] = eased
    logged["end_time_source"] = "checkin"
    await act(hass, "edit_entry", entry_id=logged["id"], notes="made up")
    await act(hass, "update", headache_severity=5)
    assert only(entry)["fields"]["end_time"] == eased
    await check(hass, frozen, 2, "severe")
    assert "end_time" not in only(entry)["fields"]


async def test_severity_sent_again_counts_from_the_tap(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Tapped before the check-in, but it only got through after it."""
    entry = await place(hass)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=1))
    await act(hass, "update", headache_severity=5, request_id="made-up-request-0001", request_age=1800)
    assert only(entry)["severity_noted_at"] == iso(NOW + timedelta(minutes=30))


async def test_a_user_time_isnt_overwritten_by_check_ins(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await at(hass, frozen, NOW + timedelta(hours=3))
    await act(hass, "update", end_time=iso(NOW + timedelta(hours=1)))
    assert only(entry)["end_time_source"] == "user"
    await act(hass, "check_in", pain="none", function="normal")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=1))
    assert only(entry)["end_time_source"] == "user"


async def test_slept_it_off(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place(hass)
    await act(hass, "start")  # 12:00
    await at(hass, frozen, NOW + timedelta(hours=22))  # 10:00 next day
    await act(hass, "update", end_time_source="slept_it_off")
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=19))  # 07:00
    assert only(entry)["end_time_source"] == "slept_it_off"
    # Or with a time.
    await act(hass, "save")
    started = only(entry)["id"]
    await act(
        hass, "edit_entry", entry_id=started, end_time_source="slept_it_off",
        end_time=iso(NOW + timedelta(hours=20)),
    )
    assert only(entry)["fields"]["end_time"] == iso(NOW + timedelta(hours=20))
    assert await error_key(hass, "edit_entry", entry_id=started, end_time_source="user") == (
        "end_time_source_without_time"
    )


# --- add_dose -----------------------------------------------------------------------


async def test_add_dose_on_a_saved_entry_until_concluded(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    assert await error_key(hass, "add_dose", name="Fakeprofen") == "no_current_entry"
    await act(hass, "start")
    await act(hass, "save")
    await act(hass, "add_dose", name="Fakeprofen", time=iso(NOW + timedelta(minutes=-5)))
    await act(hass, "add_dose", name="Examplitriptan")
    assert [m["name"] for m in only(entry)["medications"]] == ["Fakeprofen", "Examplitriptan"]
    await act(hass, "conclude")
    assert await error_key(hass, "add_dose", name="Fakeprofen") == "no_current_entry"


# --- CSV ----------------------------------------------------------------------------


async def test_csv_check_in_columns(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place(hass)
    await act(hass, "start")
    await act(hass, "update", headache_severity=6)
    await at(hass, frozen, NOW + timedelta(hours=2))
    await act(hass, "check_in", pain="mild", function="slowed")
    await act(hass, "check_in", pain="none", function="normal", kind="after_dose")
    await act(
        hass, "check_in", pain="none", function="normal", kind="next_day",
        back_to_normal="yes",
    )
    await act(hass, "conclude")
    names = {sid: sub.title for sid, sub in entry.subentries.items()}
    header, row = to_csv(entry.runtime_data.log.entries, names).splitlines()[:2]
    import csv

    cells = dict(zip(COLUMNS, next(csv.reader([row]))))
    assert cells["concluded_by"] == "user"
    assert cells["concluded_at"] == "2026-03-01T14:00:00+00:00"
    assert cells["end_time_source"] == "checkin"
    assert (cells["pain_2h"], cells["function_2h"]) == ("mild", "slowed")
    assert (cells["pain_after_dose"], cells["function_after_dose"]) == ("none", "normal")
    assert cells["back_to_normal_next_day"] == "yes"
    assert cells["checkins_count"] == "3"
    assert cells["checkins"].startswith('[{"time":"2026-03-01T14:00:00+00:00","kind":"two_hour"')
