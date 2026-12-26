"""Taking back a conclusion, and starting another while a log is open.

People, medications and values are all made up.
"""

import copy
from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant
from pytest_homeassistant.common import (
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.migraine_barometer.checkins import EVENT_CHECK_IN_DUE

from .conftest import NOW
from .test_log_history import ATTACK, JORDAN_ATTACK, act, ago, entries
from .test_one_at_a_time import by_id, entry, frozen, going, refused  # noqa: F401
from .test_request_ids import rid


async def concluded(hass: HomeAssistant, *who: str) -> str:
    entry_id = (await act(hass, "start", *who))["entry_id"]
    await act(hass, "conclude", *who)
    return entry_id


async def later(hass: HomeAssistant, frozen, **hours: float) -> None:
    frozen.move_to(NOW + timedelta(**hours))
    async_fire_time_changed(hass, NOW + timedelta(**hours))
    await hass.async_block_till_done()


async def test_reopen_keeps_everything_recorded(hass: HomeAssistant, entry, frozen) -> None:
    old = (await act(hass, "start"))["entry_id"]
    await act(hass, "medication", name="Fakeprofen")
    await act(hass, "update", headache_severity=6, notes="made up")
    await later(hass, frozen, hours=2)
    await act(hass, "check_in", pain="none", function="normal")
    await act(hass, "aura_ended", time=(NOW + timedelta(minutes=30)).isoformat())
    before = copy.deepcopy(by_id(entry, old))
    await act(hass, "conclude")
    assert hass.states.get(ATTACK).state == "off"

    frozen.tick(timedelta(hours=1))
    assert await act(hass, "reopen") == {"entry_id": old, "status": "open"}
    after = by_id(entry, old)
    changed = {"updated", "check_ins_notified"}
    assert {k: v for k, v in after.items() if k not in changed} == {
        k: v for k, v in before.items() if k not in changed
    }
    assert after["end_time_source"] == "checkin"
    assert hass.states.get(ATTACK).state == "on"
    assert hass.states.get(ATTACK).attributes["entry_id"] == old


async def test_an_eased_time_can_be_changed_after_reopening(
    hass: HomeAssistant, entry, frozen
) -> None:
    old = (await act(hass, "start"))["entry_id"]
    await later(hass, frozen, hours=2)
    await act(hass, "update", end_time=(NOW + timedelta(hours=1)).isoformat())
    await act(hass, "conclude")
    await act(hass, "reopen", entry_id=old)
    assert by_id(entry, old)["end_time_source"] == "user"
    await act(hass, "edit_entry", entry_id=old, clear=["end_time"])
    assert "end_time" not in by_id(entry, old)["fields"]


async def test_only_the_newest_log(hass: HomeAssistant, entry, frozen) -> None:
    first = await concluded(hass)
    await later(hass, frozen, hours=1)
    second = await concluded(hass)
    assert await refused(hass, "reopen", entry_id=first) == "reopen_not_newest"
    assert going(entry) == []
    assert (await act(hass, "reopen"))["entry_id"] == second


async def test_not_while_one_is_in_progress(hass: HomeAssistant, entry, frozen) -> None:
    first = await concluded(hass)
    await later(hass, frozen, hours=1)
    second = (await act(hass, "start"))["entry_id"]
    before = copy.deepcopy(entries(entry))
    assert await refused(hass, "reopen", entry_id=first) == "reopen_in_progress"
    assert await refused(hass, "reopen") == "reopen_not_concluded"
    await act(hass, "save")  # saved is still in progress
    assert await refused(hass, "reopen", entry_id=first) == "reopen_in_progress"
    assert await refused(hass, "reopen", entry_id=second) == "reopen_not_concluded"
    assert by_id(entry, first) == before[0]


async def test_other_people_dont_matter(hass: HomeAssistant, entry, frozen) -> None:
    old = await concluded(hass)
    await later(hass, frozen, hours=1)
    await act(hass, "start", JORDAN_ATTACK)
    assert (await act(hass, "reopen"))["entry_id"] == old


async def test_only_within_72_hours_of_the_onset(hass: HomeAssistant, entry, frozen) -> None:
    old = await concluded(hass)
    await later(hass, frozen, hours=71, minutes=59)
    await act(hass, "reopen")
    await act(hass, "conclude")
    await later(hass, frozen, hours=72)
    assert await refused(hass, "reopen") == "reopen_too_late"
    assert by_id(entry, old)["concluded_by"] == "user"


async def test_nothing_to_reopen(hass: HomeAssistant, entry) -> None:
    assert await refused(hass, "reopen") == "nothing_to_reopen"
    assert await refused(hass, "reopen", entry_id="missing") == "entry_not_found"


async def test_no_burst_of_check_ins_and_later_ones_still_come(
    hass: HomeAssistant, entry, frozen
) -> None:
    events = async_capture_events(hass, EVENT_CHECK_IN_DUE)
    await act(hass, "start")
    await act(hass, "medication", name="Fakeprofen")
    await act(hass, "conclude")
    await later(hass, frozen, hours=5)  # the 2-hour and after-dose ones pass
    assert events == []
    await act(hass, "reopen")
    for minutes in range(1, 60, 7):
        await later(hass, frozen, hours=5, minutes=minutes)
    assert events == []
    await later(hass, frozen, hours=26)
    assert [event.data["kind"] for event in events] == ["next_day"]


async def test_a_reopened_log_is_concluded_after_72_hours(
    hass: HomeAssistant, entry, frozen
) -> None:
    old = await concluded(hass)
    await later(hass, frozen, hours=5)
    await act(hass, "reopen")
    await later(hass, frozen, hours=71, minutes=59)
    assert going(entry) == [old]
    await later(hass, frozen, hours=72, seconds=1)
    assert by_id(entry, old)["concluded_by"] == "auto"
    assert by_id(entry, old)["status"] == "saved"


async def test_a_late_repeat_doesnt_reopen_it_again(hass: HomeAssistant, entry, frozen) -> None:
    """Reopened, concluded, and then the first tap arrives once more."""
    await concluded(hass)
    first = await act(hass, "reopen", request_id=rid())
    await act(hass, "conclude")
    assert await act(hass, "reopen", request_id=rid(), request_age=30) == first
    assert going(entry) == []


async def test_start_concludes_the_open_log_it_names(
    hass: HomeAssistant, entry, frozen
) -> None:
    old = (await act(hass, "start"))["entry_id"]
    await act(hass, "medication", name="Fakeprofen")
    frozen.tick(timedelta(hours=3))
    new = (await act(hass, "start", request_entry=old))["entry_id"]
    before = by_id(entry, old)
    assert (before["status"], before["concluded_by"]) == ("saved", "new_attack")
    assert "end_time" not in before["fields"]  # no end time is made up
    assert [dose["name"] for dose in before["medications"]] == ["Fakeprofen"]
    assert going(entry) == [new]


async def test_start_naming_another_log_is_refused(hass: HomeAssistant, entry, frozen) -> None:
    old = (await act(hass, "start"))["entry_id"]
    for named in ("", "another"):
        await refused(hass, "start", request_entry=named)
    assert going(entry) == [old]
