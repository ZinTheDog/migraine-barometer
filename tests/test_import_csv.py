"""Importing attacks from our own CSV export, and undoing it.

The one rule before all others: an import never changes, loses or replaces
an attack that's already in the log. People and answers are made up.
"""

from contextlib import contextmanager
import copy
import csv
from datetime import timedelta
import io
import json
from pathlib import Path
import re
from typing import Any
from unittest.mock import patch
import uuid

import pytest

from homeassistant import config_entries
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import storage
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.migraine_barometer.export import COLUMNS, to_csv
from custom_components.migraine_barometer.import_csv import (
    MAX_BYTES,
    MAX_ROWS,
    CsvError,
    make_plan,
    read_csv,
    shown_name,
)
from custom_components.migraine_barometer.log import SIGNAL_LOG_CHANGED

from .conftest import NOW, person, setup_place

ALEX = "person.alex"
ATTACK = "binary_sensor.alex_attack_in_progress"
JORDAN_ATTACK = "binary_sensor.jordan_attack_in_progress"
FLOW = "custom_components.migraine_barometer.config_flow"
ALL_GROUPS = {"common_triggers": True, "symptom_detail": True, "track_menstrual_cycle": True}


@pytest.fixture(autouse=True)
async def frozen(hass: HomeAssistant, freezer):
    freezer.move_to(NOW)
    # A zone with daylight saving time, so offsets differ through the year.
    await hass.config.async_set_time_zone("America/New_York")
    return freezer


async def place(hass: HomeAssistant, **settings: Any):
    hass.states.async_set(ALEX, "home")
    return await setup_place(
        hass, people=[person("Alex", person_entity=ALEX, **settings), person("Jordan")]
    )


def who(entry, name: str = "Alex") -> str:
    return next(s.subentry_id for s in entry.subentries.values() if s.title == name)


def names(entry) -> dict[str, str]:
    return {s.subentry_id: s.title for s in entry.subentries.values()}


async def act(hass: HomeAssistant, action: str, target: str = ATTACK, **data: Any):
    return await hass.services.async_call(
        "migraine_barometer", action, {"entity_id": target, **data},
        blocking=True, return_response=True,
    )


def ago(**kwargs: float) -> str:
    return (NOW - timedelta(**kwargs)).isoformat()


def made(onset: str, who_: str = "alex", **changes: Any) -> dict[str, Any]:
    """A concluded entry as the log stores it."""
    return {
        "id": uuid.uuid4().hex, "person": who_, "status": "saved",
        "created": onset, "updated": onset, "onset": onset, "aura_end": None,
        "medications": [], "fields": {}, "snapshot": None,
        "snapshot_reason": "Added after the fact",
        "concluded_at": onset, "concluded_by": "user", "end_time_source": None,
        "checkins": [], "check_ins_notified": [], **changes,
    }  # fmt: skip


def as_file(entries: list[dict[str, Any]], people: dict[str, str] | None = None) -> bytes:
    """What async_write writes: UTF-8 with a byte order mark."""
    return to_csv(entries, people or {"alex": "Alex", "jordan": "Jordan"}).encode("utf-8-sig")


def edited(data: bytes, change) -> bytes:
    """The file with change(rows) applied; rows[0] is the header."""
    rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"), newline="")))
    change(rows)
    out = io.StringIO()
    csv.writer(out).writerows(rows)
    return out.getvalue().encode()


def put(data: bytes, column: str, text: str, row: int = 1) -> bytes:
    def change(rows: list[list[str]]) -> None:
        rows[row][rows[0].index(column)] = text

    return edited(data, change)


async def configure(hass: HomeAssistant, flow: dict[str, Any], data: dict[str, Any]):
    return await hass.config_entries.subentries.async_configure(flow["flow_id"], data)


async def menu(hass: HomeAssistant, entry, name: str = "Alex"):
    return await hass.config_entries.subentries.async_init(
        (entry.entry_id, "person"),
        context={
            "source": config_entries.SOURCE_RECONFIGURE,
            "subentry_id": who(entry, name),
        },
    )


async def pick(hass: HomeAssistant, entry, data: bytes, tmp_path: Path, name: str = "Alex"):
    """Reconfigure > Import attacks > this file."""
    path = tmp_path / "file.csv"
    path.write_bytes(data)

    @contextmanager
    def uploaded(_hass, _file_id):
        yield path

    flow = await configure(hass, await menu(hass, entry, name), {"next_step_id": "import_file"})
    assert flow["step_id"] == "import_file"
    with patch(f"{FLOW}.process_uploaded_file", uploaded):
        return await configure(hass, flow, {"file": str(uuid.uuid4())})


async def do_import(hass: HomeAssistant, entry, data: bytes, tmp_path: Path, name="Alex"):
    flow = await pick(hass, entry, data, tmp_path, name)
    assert flow["step_id"] == "import_preview", flow
    done = await configure(hass, flow, {})
    await hass.async_block_till_done()
    assert (done["type"], done["reason"]) == (FlowResultType.ABORT, "import_done")
    return done


def unmarked(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Entries without what an import adds or can't know."""
    return [
        {k: v for k, v in e.items() if k not in ("import", "check_ins_notified")}
        for e in sorted(entries, key=lambda e: e["onset"])
    ]


# --- Round trip ------------------------------------------------------------------


async def test_round_trip_of_everything(
    hass: HomeAssistant, mock_open_meteo, frozen, tmp_path
) -> None:
    """Log with every field, export, import into an empty log, export again:
    the same file, and the same entries."""
    entry = await place(hass, **ALL_GROUPS)
    log = entry.runtime_data.log
    await act(
        hass, "add_entry", onset=ago(days=40), aura_end=ago(days=39.99),
        end_time=ago(days=39.8), end_time_source="user",
        medications=[
            {"name": "=Sumatriptan", "time": ago(days=40.5)},
            {"name": "A; B 2; 'C'", "time": ago(days=39.9)},
        ],
        aura_side="left", headache_severity=7, nausea=False, sleep_hours=6.5,
        last_meal=ago(days=41), stress=0, notes="=1+1\nline \"two\", é; 雨\r\n'last'",
        alcohol=True, bright_light=False, strong_smells=True, skipped_caffeine=False,
        screen_time=True, dehydration=False, light_sensitivity=True,
        sound_sensitivity=False, aura_type=["visual", "speech"],
        headache_location=["left", "behind_eyes"], cycle_day=3, cycle_phase="luteal",
    )  # fmt: skip
    # A live one with a snapshot and check-ins, then one while travelling.
    await act(hass, "start")
    await act(hass, "medication", name="Ibuprofen")
    frozen.tick(timedelta(hours=2, microseconds=1234))
    await act(hass, "check_in", pain="moderate", function="slowed", note="so, \"so\"")
    frozen.tick(timedelta(hours=22))
    await act(hass, "check_in", pain="none", function="normal", kind="next_day",
              back_to_normal="mostly")  # fmt: skip
    await act(hass, "conclude")
    hass.states.async_set(ALEX, "not_home", {"latitude": 48.85, "longitude": 2.35})
    await hass.async_block_till_done()
    await act(hass, "start", onset=(NOW + timedelta(hours=20)).isoformat())
    await act(hass, "conclude")
    away = log.entries[-1]
    away["snapshot"].update(city="Paris", state="=Île-de-France", country="France")
    assert away["snapshot"]["travelling"] and away["snapshot"].pop("coordinates")

    before = copy.deepcopy(log.entries)
    first = as_file(before, names(entry))
    log.entries = []
    await do_import(hass, entry, first, tmp_path)

    assert unmarked(log.entries) == unmarked(before)
    assert as_file(sorted(log.entries, key=lambda e: e["onset"]), names(entry)) == first
    # And what's on disk is what's in memory.
    await log.async_load()
    assert unmarked(log.entries) == unmarked(before)


async def test_importing_twice_adds_nothing(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    data = as_file([made(ago(days=n)) for n in (3, 5, 9)])
    done = await do_import(hass, entry, data, tmp_path)
    assert "3 attacks were added" in done["description_placeholders"]["summary"]
    before = copy.deepcopy(entry.runtime_data.log.entries)
    again = await pick(hass, entry, data, tmp_path)
    assert again["reason"] == "import_nothing"
    assert "3 are already in the log" in again["description_placeholders"]["summary"]
    assert entry.runtime_data.log.entries == before


# --- Never touching what's there ----------------------------------------------------


async def test_attack_in_progress_is_untouched(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    log = entry.runtime_data.log
    await act(hass, "start")
    going = copy.deepcopy(log.entries[0])
    # Two that weren't concluded when exported: one long ago, one just now.
    old = made(ago(days=30), status="open", concluded_at=None, concluded_by=None)
    new = made(ago(hours=5), concluded_at=None, concluded_by=None)
    flow = await pick(hass, entry, as_file([old, new]), tmp_path)
    assert "2 of those were still going" in flow["description_placeholders"]["summary"]
    await configure(hass, flow, {})
    await hass.async_block_till_done()
    assert log.entries[0] == going
    assert log.current_entry(who(entry))["id"] == going["id"]
    assert hass.states.get(ATTACK).state == "on"
    added = {e["id"]: e for e in log.entries[1:]}
    assert all(e["status"] == "saved" for e in added.values())
    assert added[old["id"]]["concluded_by"] == "auto"
    assert added[old["id"]]["concluded_at"] == ago(days=27)
    assert added[new["id"]]["concluded_by"] == "added"
    assert added[new["id"]]["concluded_at"] == NOW.isoformat()


async def test_existing_attack_is_never_overwritten(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    log = entry.runtime_data.log
    await act(hass, "add_entry", onset=ago(days=9), headache_severity=5)
    data = as_file(log.entries, names(entry))
    await act(hass, "edit_entry", entry_id=log.entries[0]["id"], headache_severity=8)
    before = copy.deepcopy(log.entries)
    extra = made(ago(days=3), who(entry))
    both = as_file([extra], names(entry)).decode("utf-8-sig").split("\r\n", 1)[1]
    flow = await pick(hass, entry, data + both.encode(), tmp_path)
    summary = flow["description_placeholders"]["summary"]
    assert "1 is already in the log and stays as it is. 1 of them is different" in summary
    await configure(hass, flow, {})
    assert log.entries[0] == before[0]
    assert [e["id"] for e in log.entries] == [before[0]["id"], extra["id"]]


async def test_log_that_changed_during_the_preview(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    """Duplicates are worked out again when saving."""
    entry = await place(hass)
    log = entry.runtime_data.log
    one, two = made(ago(days=3)), made(ago(days=5))
    data = as_file([one, two])
    flow = await pick(hass, entry, data, tmp_path)
    assert "**2 will be added.**" in flow["description_placeholders"]["summary"]
    await do_import(hass, entry, as_file([one]), tmp_path)
    done = await configure(hass, flow, {})
    assert "1 attack was added" in done["description_placeholders"]["summary"]
    assert [e["id"] for e in log.entries] == [one["id"], two["id"]]


def test_same_minute_is_left_out_and_listed() -> None:
    known = made("2026-02-01T10:20:05+00:00")
    twin = made("2026-02-01T10:20:59+00:00")
    later = made("2026-02-01T10:21:00+00:00")
    plan = make_plan(read_csv(as_file([twin, later])), "Alex", "alex", [known])
    assert [row.number for row in plan.alike] == [2]
    assert [row.entry["id"] for row in plan.add] == [later["id"]]
    # Someone else's attack at that minute is no reason to skip it.
    plan = make_plan(read_csv(as_file([twin])), "Alex", "jordan", [known])
    assert len(plan.add) == 1


def test_attack_of_someone_else_in_the_log() -> None:
    known = made(ago(days=2), "jordan")
    plan = make_plan(read_csv(as_file([known])), "Jordan", "alex", [known])
    assert not plan.add and "someone else" in plan.problems[0].text


async def test_only_the_picked_name_is_imported(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    mine, theirs = made(ago(days=3)), made(ago(days=4), "jordan")
    flow = await pick(hass, entry, as_file([theirs, mine]), tmp_path)
    assert flow["step_id"] == "import_person"
    key = next(iter(flow["data_schema"].schema))
    assert key.description == {"suggested_value": "1"}  # Alex, only suggested
    options = flow["data_schema"].schema[key].config["options"]
    assert [o["label"] for o in options] == ["Jordan (1)", "Alex (1)"]
    flow = await configure(hass, flow, {"import_from": "0"})
    summary = flow["description_placeholders"]["summary"]
    assert "Attacks of **Jordan** in the file will be added to **Alex**" in summary
    await configure(hass, flow, {})
    (added,) = entry.runtime_data.log.entries
    assert (added["id"], added["person"]) == (theirs["id"], who(entry))


# --- Saving -------------------------------------------------------------------------


async def test_one_write_and_one_signal(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    signals: list[Any] = []
    async_dispatcher_connect(hass, SIGNAL_LOG_CHANGED, lambda *args: signals.append(args))
    items = [made(ago(days=n)) for n in range(2, 42)]
    log = entry.runtime_data.log
    with patch.object(log, "_async_store", wraps=log._async_store) as store:
        await do_import(hass, entry, as_file(items), tmp_path)
    assert store.call_count == 1
    ((place_id, whose, ids),) = signals
    assert (place_id, whose) == (entry.entry_id, who(entry))
    assert set(ids) == {item["id"] for item in items}
    assert hass.states.get("sensor.alex_days_since_last_attack").state == "2"


async def test_failed_write_imports_nothing(
    hass: HomeAssistant, mock_open_meteo, tmp_path, caplog
) -> None:
    """Home Assistant only logs a failed write, so the file is read back."""
    entry = await place(hass)
    log = entry.runtime_data.log
    await act(hass, "add_entry", onset=ago(days=9), notes="kept")
    before = copy.deepcopy(log.entries)
    flow = await pick(hass, entry, as_file([made(ago(days=3))]), tmp_path)
    with patch.object(
        storage.Store, "_async_write_data", side_effect=storage.WriteError("disk full")
    ):
        done = await configure(hass, flow, {})
    assert done["reason"] == "import_not_saved"
    assert log.entries == before
    await log.async_load()
    assert log.entries == before


async def test_failed_write_undoes_nothing(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    log = entry.runtime_data.log
    await do_import(hass, entry, as_file([made(ago(days=3)), made(ago(days=4))]), tmp_path)
    before = unmarked(log.entries)
    flow = await configure(hass, await menu(hass, entry), {"next_step_id": "undo_import"})
    with patch.object(
        storage.Store, "_async_write_data", side_effect=storage.WriteError("disk full")
    ):
        done = await configure(hass, flow, {})
    assert done["reason"] == "undo_not_saved"
    assert unmarked(log.entries) == before


# --- Undo ---------------------------------------------------------------------------


async def test_undo_removes_only_what_was_imported(
    hass: HomeAssistant, mock_open_meteo, tmp_path, frozen
) -> None:
    entry = await place(hass)
    log = entry.runtime_data.log
    await act(hass, "add_entry", onset=ago(days=20), notes="mine")
    earlier, one, two, three = (made(ago(days=n)) for n in (15, 3, 5, 7))
    await do_import(hass, entry, as_file([earlier]), tmp_path)
    frozen.tick(60)
    await do_import(hass, entry, as_file([one, two, three]), tmp_path)
    frozen.tick(60)
    await act(hass, "edit_entry", entry_id=two["id"], notes="changed since")

    # Jordan has no import to undo.
    assert "undo_import" not in (await menu(hass, entry, "Jordan"))["menu_options"]
    flow = await menu(hass, entry)
    assert flow["menu_options"] == ["settings", "import_file", "undo_import"]
    flow = await configure(hass, flow, {"next_step_id": "undo_import"})
    shown = flow["description_placeholders"]
    assert (shown["count"], shown["edited"]) == ("2", "1")
    assert (await configure(hass, flow, {}))["reason"] == "undo_done"
    kept = [e["id"] for e in log.entries]
    assert kept[1:] == [earlier["id"], two["id"]] and log.entries[0]["fields"]["notes"] == "mine"
    # It's gone from disk too, and the import before it is next.
    await log.async_load()
    assert [e["id"] for e in log.entries] == kept
    assert log.last_import(who(entry)).remove == [earlier["id"]]


async def test_undo_shown_for_another_import_is_refused(
    hass: HomeAssistant, mock_open_meteo, tmp_path, frozen
) -> None:
    entry = await place(hass)
    await do_import(hass, entry, as_file([made(ago(days=3))]), tmp_path)
    flow = await configure(hass, await menu(hass, entry), {"next_step_id": "undo_import"})
    frozen.tick(60)
    await do_import(hass, entry, as_file([made(ago(days=4))]), tmp_path)
    assert (await configure(hass, flow, {}))["reason"] == "import_changed"
    assert len(entry.runtime_data.log.entries) == 2


# --- Reading ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "last", ["checkins", "pressure_where_you_are_change_48h source"]
)
def test_exports_of_0_1_and_0_2(last: str) -> None:
    """0.1.0 and 0.1.1 ended at checkins; 0.2.x before the city."""
    item = made(ago(days=3), fields={"headache_severity": 4}, end_time_source=None)
    keep = COLUMNS.index(last) + 1
    data = edited(as_file([item]), lambda rows: [row.__delitem__(slice(keep, None)) for row in rows])
    found = read_csv(data)
    assert not found.problems
    assert unmarked([found.rows[0].entry | {"person": "alex"}]) == unmarked([item])


def test_export_from_before_concluding() -> None:
    """The same rule as for a log stored back then."""
    end = {"end_time": ago(days=2.5)}
    saved = made(ago(days=3), updated=ago(days=2), fields=end)
    still_open = made(ago(hours=3), status="open")
    keep = COLUMNS.index("concluded_at")
    data = edited(
        as_file([saved, still_open]),
        lambda rows: [row.__delitem__(slice(keep, None)) for row in rows],
    )
    first, second = read_csv(data).rows
    assert first.entry["concluded_at"] == ago(days=2)
    assert (first.entry["concluded_by"], first.entry["end_time_source"]) == ("user", "user")
    assert not first.unfinished
    assert second.unfinished and second.entry["concluded_by"] == "added"


def test_daylight_saving() -> None:
    """01:30 happens twice when the clocks go back; the offset tells which."""
    times = ["2025-11-02T05:30:00+00:00", "2025-11-02T06:30:00+00:00"]
    data = as_file([made(t) for t in times])
    assert b"01:30:00-04:00" in data and b"01:30:00-05:00" in data
    assert [row.entry["onset"] for row in read_csv(data).rows] == times


def test_saved_again_by_excel() -> None:
    """Excel writes TRUE and FALSE, and drops trailing zeros."""
    snapshot = {
        "version": 1, "taken_at": ago(days=3), "late": False, "minutes_after_onset": 0,
        "location": "Home", "location_assumed": False, "travelling": True,
        "distance_km": 50, "values": {"pressure": {"value": 1010.0, "unit": "hPa", "source": "x"}},
    }
    item = made(ago(days=3), fields={"nausea": True, "sleep_hours": 7.0}, snapshot=snapshot)
    item.pop("snapshot_reason")

    def excel(rows: list[list[str]]) -> None:
        swap = {"True": "TRUE", "False": "FALSE", "7.0": "7", "1010.0": "1010"}
        rows[1] = [swap.get(cell, cell) for cell in rows[1]]

    (row,) = read_csv(edited(as_file([item]), excel)).rows
    assert unmarked([row.entry | {"person": "alex"}]) == unmarked([item])
    # An ID that Excel took for a number can't be put back: refused.
    broken = read_csv(put(as_file([item]), "entry_id", "1.23E+31"))
    assert not broken.rows and broken.problems[0].number == 2


@pytest.mark.parametrize(
    ("column", "text", "says"),
    [
        ("onset", "secret", "onset isn't a valid time"),
        ("onset", "", "onset isn't a valid time"),
        ("onset", "2026-02-01T10:00:00", "onset isn't a valid time"),
        ("onset", "2026-02-30T10:00:00+00:00", "onset isn't a valid time"),
        ("onset", "0001-01-01T00:00:00+14:00", "onset isn't a valid time"),
        ("onset", "2027-02-01T10:00:00+00:00", "onset is in the future"),
        ("status", "deleted", "status isn't one of the known answers"),
        ("aura_end", "2020-02-01T10:00:00+00:00", "aura end is before the onset"),
        ("end_time", "2020-02-01T10:00:00+00:00", "end time is before the onset"),
        ("headache_severity", "11", "headache severity isn't between 0 and 10"),
        ("headache_severity", "4.5", "headache severity isn't a whole number"),
        ("headache_severity", "secret", "headache severity isn't a number"),
        ("sleep_hours", "nan", "sleep hours isn't a number"),
        ("nausea", "yes", "nausea isn't True or False"),
        ("aura_type", "visual;speech", "aura type isn't one of the known answers"),
        ("notes", "x" * 2001, "notes is too long"),
        ("medications", "Secret", "medications can't be split into names and times"),
        ("medications", "Secret 2020-01-01T00:00:00+00:00", "more than 24 hours before"),
        ("checkins", "{secret", "checkins can't be read"),
        ("checkins", '[{"time":"x"}]', "checkins isn't a valid time"),
        ("checkins", "[" * 5000, "checkins can't be read"),
        ("concluded_by", "secret", "concluded by isn't one of the known answers"),
        ("pressure (hPa)", "1010", "the row has conditions"),
        ("city", "Paris", "the row has conditions"),
        ("person", "", "person is empty"),
        ("entry_id", "secret", "entry id isn't one of ours"),
    ],
)
def test_unreadable_row_is_left_out_and_named(column: str, text: str, says: str) -> None:
    good = made(ago(days=9))
    found = read_csv(put(as_file([made(ago(days=3)), good]), column, text))
    assert [row.entry["id"] for row in found.rows] == [good["id"]]
    (problem,) = found.problems
    assert problem.number == 2 and says in problem.text
    assert "secret" not in problem.text.lower()  # never what's in the cell


def test_repeated_and_cut_off_rows() -> None:
    item = made(ago(days=3))
    data = as_file([item, {**item, "onset": ago(days=5)}])
    found = read_csv(data)
    assert len(found.rows) == 1 and "same entry id as row 2" in found.problems[0].text
    # A download that stopped halfway through its last row.
    cut = as_file([item, made(ago(days=5))])
    found = read_csv(cut[: cut.rindex(b"saved") + 20])
    assert len(found.rows) == 1 and "number of cells" in found.problems[0].text


def test_formula_apostrophes_are_undone() -> None:
    texts = ["=1+1", "-3", " @x", "'quoted'", "don't", "\tx", "plain"]
    items = [made(ago(days=n + 2), fields={"notes": t}) for n, t in enumerate(texts)]
    assert [r.entry["fields"]["notes"] for r in read_csv(as_file(items)).rows] == texts


@pytest.mark.parametrize(
    ("data", "key"),
    [
        (b"", "import_not_ours"),
        (b"date,pain\r\n2026-01-01,5\r\n", "import_not_ours"),
        (as_file([])[3:].replace(b"aura_end", b"onset", 1), "import_not_ours"),
        (as_file([]), "import_empty"),
        (as_file([]).decode("utf-8-sig").encode("cp1252", "replace"), "import_not_csv"),
        (b"\xff\xfe" + "entry_id".encode("utf-16-le"), "import_not_csv"),
        (b"x" * (MAX_BYTES + 1), "import_too_big"),
        (b"entry_id,person,status,onset\r\n" + b"a,b,c,d\r\n" * (MAX_ROWS + 1), "import_too_many"),
    ],
)
def test_refused_files(data: bytes, key: str) -> None:
    with pytest.raises(CsvError) as err:
        read_csv(data)
    assert err.value.key == key


async def test_refused_file_can_be_picked_again(
    hass: HomeAssistant, mock_open_meteo, tmp_path
) -> None:
    entry = await place(hass)
    flow = await pick(hass, entry, b"date,pain\r\n", tmp_path)
    assert (flow["step_id"], flow["errors"]) == ("import_file", {"base": "import_not_ours"})
    assert entry.runtime_data.log.entries == []


def test_names_from_a_file_cannot_load_anything() -> None:
    shown = shown_name("![x](http://example.com/a.png)\n<img src=x>" + "y" * 100)
    assert "![" not in shown and "](" not in shown and "\n" not in shown
    assert "\\<img" in shown and len(shown) < 130


# --- Who may, and going through Home Assistant's own API -------------------------------


async def test_only_an_administrator_can_import(
    hass: HomeAssistant, mock_open_meteo, hass_client, hass_admin_user, caplog
) -> None:
    """The real upload and setup screens, as the app uses them."""
    entry = await place(hass)
    assert await async_setup_component(hass, "config", {})
    client = await hass_client()
    url = "/api/config/config_entries/subentries/flow"
    start = {"handler": [entry.entry_id, "person"], "subentry_id": who(entry)}
    item = made(ago(days=3), fields={"notes": "private words"})

    async def post(address: str, status: int = 200, **data: Any) -> dict[str, Any]:
        response = await client.post(address, **data)
        assert response.status == status, await response.text()
        return await response.json() if status == 200 else {}

    flow = await post(url, json=start)
    step = f"{url}/{flow['flow_id']}"
    await post(step, json={"next_step_id": "import_file"})
    file_id = (await post("/api/file_upload", data={"file": io.BytesIO(as_file([item]))}))["file_id"]
    preview = await post(step, json={"file": file_id})
    assert preview["step_id"] == "import_preview"
    assert entry.runtime_data.log.entries == []

    # Someone who isn't an administrator can't start one or finish this one.
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    assert not hass_admin_user.is_admin
    await post(url, 401, json=start)
    await post(step, 401, json={})
    assert (await client.get(step)).status == 401
    assert entry.runtime_data.log.entries == []

    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_ADMIN)]
    done = await post(step, json={})
    assert done["reason"] == "import_done"
    assert [e["id"] for e in entry.runtime_data.log.entries] == [item["id"]]
    assert "private words" not in caplog.text
    # The uploaded copy is gone.
    assert (await client.delete("/api/file_upload", json={"file_id": file_id})).status == 404


async def test_not_running(hass: HomeAssistant, mock_open_meteo) -> None:
    entry = await place(hass)
    await hass.config_entries.async_unload(entry.entry_id)
    flow = await menu(hass, entry)
    assert flow["menu_options"] == ["settings", "import_file"]
    flow = await configure(hass, flow, {"next_step_id": "import_file"})
    assert flow["reason"] == "not_loaded"


def test_every_message_is_translated() -> None:
    root = Path(__file__).parent.parent / "custom_components" / "migraine_barometer"
    text = json.loads((root / "translations" / "en.json").read_text(encoding="utf-8"))
    flow = text["config_subentries"]["person"]
    source = (root / "config_flow.py").read_text() + (root / "import_csv.py").read_text()
    assert set(re.findall(r'CsvError\("(\w+)"', source)) <= flow["error"].keys()
    person_flow = source[source.index("class PersonFlowHandler") :]
    assert set(re.findall(r'reason="(\w+)"', person_flow)) <= flow["abort"].keys()
    assert set(re.findall(r'step_id="(\w+)"', person_flow)) <= flow["step"].keys()
