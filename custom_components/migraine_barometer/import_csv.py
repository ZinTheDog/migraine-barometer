"""Reading attacks back from one of our own CSV exports.

It only ever adds attacks: one that's already in the log is skipped, even
if the file differs, because the log is the master copy. Only an
administrator can reach it, through the person's Reconfigure screen
(config_flow.py). Three steps: read_csv() turns the file into entries,
make_plan() compares them with the log without changing anything (the
preview, and again at the moment of saving), and AttackLog.async_import()
stores them.

An entry holds what the file says, so this doesn't use the log's own
checks for new entries, which refuse switched-off question groups and can
work out a new end time. It has its own, with the same limits. A row that
doesn't pass is left out and named; nothing in it is guessed or repaired.

What the file can't bring back: coordinates, which are never exported, and
an attack still in progress. Every imported attack is concluded, so an
import never starts or replaces a migraine in progress.

Messages name the row and the column, never what's in the cell.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
import csv
from dataclasses import dataclass, field
from datetime import datetime
import io
import json
import math
import re
from typing import Any, Final

from homeassistant.util import dt as dt_util

from .checkins import (
    BACK_TO_NORMAL,
    CONCLUDE_AFTER,
    CONCLUDED_BY_ADDED,
    CONCLUDED_BY_AUTO,
    CONCLUDED_BY_NEW,
    CONCLUDED_BY_USER,
    END_CHECKIN,
    END_SLEPT,
    END_USER,
    FUNCTION,
    KINDS,
    NOTE_MAX_LENGTH,
    PAIN,
)
from .city import CITY_KEYS, NAME_MAX_LENGTH
from .export import COLUMNS, VALUE_HEADERS, safe_text
from .log import CLOCK_TOLERANCE, MEDICATION_LEAD, STATUS_OPEN, STATUS_SAVED
from .log_fields import BOOLEAN, FIELDS, MULTISELECT, NUMBER, SELECT, TEXT, TIME, LogField
from .snapshot import SNAPSHOT_VERSION

# Our judgement: far more than a lifetime of attacks (one a day for 27
# years; a row is well under 5 kB), and small enough for a Raspberry Pi.
MAX_BYTES: Final = 5 * 1024 * 1024
MAX_ROWS: Final = 10_000
# Rows named in a message; any more are only counted.
MAX_LISTED: Final = 10
# As long as the medication action accepts.
MEDICATION_MAX_LENGTH: Final = 100
# Anything earlier is a damaged date, and the years around 1 can't be
# converted between time zones.
FIRST_YEAR: Final = 1900

REQUIRED: Final = ("entry_id", "person", "status", "onset")
CONCLUDED_BY: Final = (
    CONCLUDED_BY_USER, CONCLUDED_BY_AUTO, CONCLUDED_BY_ADDED, CONCLUDED_BY_NEW
)
END_SOURCES: Final = (END_USER, END_CHECKIN, END_SLEPT)
SNAPSHOT_CELLS: Final = (
    "snapshot_late", "snapshot_minutes_after_onset", "location", "location_assumed",
    "travelling", "distance_km", *CITY_KEYS, *VALUE_HEADERS.values(),
    *(f"{key} source" for key in VALUE_HEADERS),
)  # fmt: skip

_ENTRY_ID: Final = re.compile(r"[0-9a-f]{32}")
_NUMBER: Final = re.compile(r"-?[0-9]{1,30}(\.[0-9]{1,30})?([eE][+-]?[0-9]{1,3})?")
_ISO: Final = (
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?"
    r"[+-][0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
)
_TIME: Final = re.compile(_ISO)
# "name time", then "; " or the end. A name may hold "; " itself, so the
# list is split after each full time, not at semicolons.
_DOSE: Final = re.compile(rf"(.*?) ({_ISO})(?:; |\Z)", re.DOTALL)
_UNIT: Final = re.compile(r"\(([^)]+)\)\Z")


class CsvError(Exception):
    """The whole file is refused. key: an error in the translations."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


class _RowError(Exception):
    """One row is left out. The text never holds the cell's contents."""


@dataclass(frozen=True, slots=True)
class Row:
    """One readable attack. number: its row in a spreadsheet (header = 1)."""

    number: int
    person: str
    entry: dict[str, Any]
    # It wasn't concluded when it was exported.
    unfinished: bool


@dataclass(frozen=True, slots=True)
class Problem:
    """A row that's left out. person is None if that's what is missing."""

    number: int
    person: str | None
    text: str


@dataclass(slots=True)
class CsvFile:
    """What a file holds."""

    rows: list[Row] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    def people(self) -> dict[str, int]:
        """Each name in the file with its number of attacks, in file order."""
        found = sorted(
            [(row.number, row.person) for row in self.rows]
            + [(p.number, p.person) for p in self.problems if p.person is not None]
        )
        return dict(Counter(name for _, name in found))


@dataclass(slots=True)
class Plan:
    """What importing one person's attacks would do."""

    add: list[Row] = field(default_factory=list)
    same: list[Row] = field(default_factory=list)
    # Of those already in the log, how many the file has differently.
    differ: int = 0
    # Another ID, but the same person and minute as one in the log.
    alike: list[Row] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


# --- Cells ---------------------------------------------------------------


def _label(column: str) -> str:
    return column.replace("_", " ")


def _bad(column: str, what: str) -> _RowError:
    return _RowError(f"{_label(column)} {what}")


def plain_text(text: str) -> str:
    """Undo safe_text: drop the apostrophe it put in front. A text that
    really began with '= loses its apostrophe; the two look the same."""
    if text.startswith("'") and safe_text(text[1:]) == text:
        return text[1:]
    return text


def _time(text: Any, column: str) -> datetime:
    """A time as we write them, always with the UTC offset."""
    if not isinstance(text, str) or not _TIME.fullmatch(text):
        raise _bad(column, "isn't a valid time")
    try:
        parsed = dt_util.parse_datetime(text)
        value = dt_util.as_utc(parsed) if parsed is not None else None
    except (ValueError, OverflowError):
        value = None
    if value is None or value.year < FIRST_YEAR:
        raise _bad(column, "isn't a valid time")
    if value > dt_util.utcnow() + CLOCK_TOLERANCE:
        raise _bad(column, "is in the future")
    return value


def _number(text: str, column: str) -> int | float:
    if not _NUMBER.fullmatch(text):
        raise _bad(column, "isn't a number")
    try:
        return int(text)
    except ValueError:
        value = float(text)
    if not math.isfinite(value):
        raise _bad(column, "isn't a number")
    return value


def _yes_no(text: str, column: str) -> bool:
    # Excel writes TRUE for True.
    if (value := {"true": True, "false": False}.get(text.lower())) is None:
        raise _bad(column, "isn't True or False")
    return value


def _choice(text: Any, column: str, options: tuple[str, ...]) -> str:
    if not isinstance(text, str) or text not in options:
        raise _bad(column, "isn't one of the known answers")
    return text


def _limited(text: str, column: str, longest: int) -> str:
    if len(text) > longest:
        raise _bad(column, "is too long")
    return text


def _field(item: LogField, text: str) -> Any:
    """A logged answer, within the same limits as when it's logged."""
    column = item.key
    if item.kind == BOOLEAN:
        return _yes_no(text, column)
    if item.kind == SELECT:
        return _choice(text, column, item.options)
    if item.kind == MULTISELECT:
        return [_choice(part, column, item.options) for part in text.split("; ")]
    if item.kind == TEXT:
        return _limited(plain_text(text), column, item.max_length or NOTE_MAX_LENGTH)
    assert item.kind == NUMBER and item.limits is not None
    value = _number(text, column)
    low, high = item.limits
    if not low <= value <= high:
        raise _bad(column, f"isn't between {low} and {high}")
    if item.step == 1:
        if value != int(value):
            raise _bad(column, "isn't a whole number")
        return int(value)
    return float(value)


# --- One row ---------------------------------------------------------------


def _medications(text: str, onset: datetime) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    at = 0
    while at < len(text):
        if (match := _DOSE.match(text, at)) is None:
            raise _bad("medications", "can't be split into names and times")
        when = _time(match[2], "medications")
        if when < onset - MEDICATION_LEAD:
            raise _bad("medications", "has a time more than 24 hours before the onset")
        name = _limited(plain_text(match[1]), "medications", MEDICATION_MAX_LENGTH)
        found.append({"name": name, "time": when.isoformat()})
        at = match.end()
    return found


def _checkins(text: str) -> list[dict[str, Any]]:
    if not text:
        return []
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, list) or not all(isinstance(item, dict) for item in data):
        raise _bad("checkins", "can't be read")
    found = []
    for item in data:
        checkin: dict[str, Any] = {
            "time": _time(item.pop("time", None), "checkins").isoformat(),
            "kind": _choice(item.pop("kind", None), "checkins", KINDS),
            "pain": _choice(item.pop("pain", None), "checkins", PAIN),
            "function": _choice(item.pop("function", None), "checkins", FUNCTION),
        }
        if "back_to_normal" in item:
            checkin["back_to_normal"] = _choice(
                item.pop("back_to_normal"), "checkins", BACK_TO_NORMAL
            )
        if "note" in item:
            note = item.pop("note")
            if not isinstance(note, str):
                raise _bad("checkins", "can't be read")
            checkin["note"] = _limited(note, "checkins", NOTE_MAX_LENGTH)
        if item:  # something this version doesn't know: don't drop it silently
            raise _bad("checkins", "has something this version doesn't know")
        found.append(checkin)
    return found


def _snapshot(get: Callable[[str], str]) -> dict[str, Any] | None:
    """The conditions, or None for an attack added after the fact."""
    if not get("snapshot_taken_at"):
        if any(get(column) for column in SNAPSHOT_CELLS):
            raise _bad("snapshot_taken_at", "is empty, but the row has conditions")
        return None
    values: dict[str, dict[str, Any]] = {}
    for key, column in VALUE_HEADERS.items():
        text, source = get(column), plain_text(get(f"{key} source"))
        if text:
            item: dict[str, Any] = {"value": _number(text, column)}
            if unit := _UNIT.search(column):
                item["unit"] = unit[1]
            if source:
                item["source"] = source
        elif source:
            # Without a value, that column says why there is none.
            item = {"value": None, "reason": source}
        else:
            continue
        values[key] = item

    def known(column: str, read: Callable[[str, str], Any]) -> Any:
        return read(text, column) if (text := get(column)) else None

    travelling = known("travelling", _yes_no)
    if travelling is None:
        # Learning leaves attacks logged while travelling out.
        raise _bad("travelling", "is empty")
    snapshot: dict[str, Any] = {
        "version": SNAPSHOT_VERSION,
        "taken_at": _time(get("snapshot_taken_at"), "snapshot_taken_at").isoformat(),
        "late": known("snapshot_late", _yes_no),
        "minutes_after_onset": known("snapshot_minutes_after_onset", _number),
        "location": plain_text(get("location")) or None,
        "location_assumed": known("location_assumed", _yes_no),
        "travelling": travelling,
        "distance_km": known("distance_km", _number),
        "values": values,
    }
    for key in CITY_KEYS:
        if text := plain_text(get(key)):
            snapshot[key] = _limited(text, key, NAME_MAX_LENGTH)
    return snapshot


def _read_row(
    get: Callable[[str], str], has: Callable[[str], bool]
) -> tuple[dict[str, Any], bool]:
    """The entry in a row, and whether it was still going when exported."""
    now = dt_util.utcnow()
    status = _choice(get("status"), "status", (STATUS_OPEN, STATUS_SAVED))
    onset = _time(get("onset"), "onset")

    def time_or_none(column: str, not_before_onset: bool = False) -> str | None:
        if not (text := get(column)):
            return None
        value = _time(text, column)
        if not_before_onset and value < onset:
            raise _bad(column, "is before the onset")
        return value.isoformat()

    fields: dict[str, Any] = {}
    for item in FIELDS:
        if item.kind == TIME:
            if (value := time_or_none(item.key, item.key == "end_time")) is not None:
                fields[item.key] = value
        elif text := get(item.key):
            fields[item.key] = _field(item, text)

    created = time_or_none("created") or now.isoformat()
    entry: dict[str, Any] = {
        "id": get("entry_id"),
        "status": STATUS_SAVED,
        "created": created,
        "updated": time_or_none("updated") or created,
        "onset": onset.isoformat(),
        "aura_end": time_or_none("aura_end", True),
        "medications": _medications(get("medications"), onset),
        "fields": fields,
        "snapshot": _snapshot(get),
        "concluded_at": time_or_none("concluded_at"),
        "concluded_by": None,
        "end_time_source": None,
        "checkins": _checkins(get("checkins")),
        "check_ins_notified": [],
    }
    if entry["snapshot"] is None and (reason := plain_text(get("snapshot_reason"))):
        entry["snapshot_reason"] = reason
    if "end_time" in fields:
        source = get("end_time_source")
        entry["end_time_source"] = (
            _choice(source, "end_time_source", END_SOURCES) if source else END_USER
        )
    if by := get("concluded_by"):
        entry["concluded_by"] = _choice(by, "concluded_by", CONCLUDED_BY)
    if not has("concluded_at") and status == STATUS_SAVED:
        # An export from before logs were concluded: the same rule as for a
        # log stored back then (log.py, _LogStore).
        entry["concluded_at"] = entry["updated"]
        entry["concluded_by"] = CONCLUDED_BY_USER
    unfinished = entry["concluded_at"] is None
    if unfinished:
        limit = onset + CONCLUDE_AFTER
        entry["concluded_at"] = min(now, limit).isoformat()
        entry["concluded_by"] = CONCLUDED_BY_AUTO if now >= limit else CONCLUDED_BY_ADDED
    return entry, unfinished


# --- The file ----------------------------------------------------------------


def read_csv(data: bytes) -> CsvFile:
    """Read a whole file. Runs in an executor; changes nothing."""
    if len(data) > MAX_BYTES:
        raise CsvError("import_too_big")
    try:
        text = data.decode("utf-8-sig")
        lines = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error) as err:
        raise CsvError("import_not_csv") from err
    header = lines[0] if lines else []
    ours = [name for name in header if name in COLUMNS]
    if any(name not in header for name in REQUIRED) or len(set(ours)) != len(ours):
        raise CsvError("import_not_ours")
    if len(lines) - 1 > MAX_ROWS:
        raise CsvError("import_too_many")
    where = {name: header.index(name) for name in ours}

    found = CsvFile()
    seen: dict[str, int] = {}
    for number, cells in enumerate(lines[1:], start=2):
        if not any(cells):
            continue

        def get(column: str, cells: list[str] = cells) -> str:
            index = where.get(column)
            return cells[index] if index is not None and index < len(cells) else ""

        person = plain_text(get("person")).strip() or None
        try:
            # Too few: the file was cut off. Too many: the cells have moved.
            if len(cells) < len(header) or any(cells[len(header) :]):
                raise _RowError("it doesn't have the same number of cells as the header")
            entry_id = get("entry_id")
            if not _ENTRY_ID.fullmatch(entry_id):
                raise _bad("entry_id", "isn't one of ours")
            if (first := seen.setdefault(entry_id, number)) != number:
                raise _RowError(f"it has the same entry id as row {first}")
            if person is None:
                raise _bad("person", "is empty")
            entry, unfinished = _read_row(get, where.__contains__)
        except _RowError as err:
            found.problems.append(Problem(number, person, str(err)))
        else:
            found.rows.append(Row(number, person, entry, unfinished))
    if not found.rows and not found.problems:
        raise CsvError("import_empty")
    return found


# --- Comparing with the log ----------------------------------------------------


def _content(entry: dict[str, Any]) -> list[Any]:
    """What someone logged. Empty answers count as missing: the file can't
    tell them apart."""
    return [
        entry["onset"],
        entry.get("aura_end"),
        entry["medications"],
        {k: v for k, v in entry["fields"].items() if v not in (None, "", [])},
        entry.get("checkins") or [],
    ]


def _minute(entry: dict[str, Any]) -> datetime:
    onset = dt_util.as_utc(dt_util.parse_datetime(entry["onset"], raise_on_error=True))
    return onset.replace(second=0, microsecond=0)


def make_plan(
    found: CsvFile, name: str, person: str, entries: list[dict[str, Any]]
) -> Plan:
    """What adding the attacks of a name in the file to a person would do,
    given the log's entries now. Changes nothing."""
    plan = Plan(problems=[p for p in found.problems if p.person in (name, None)])
    by_id = {entry["id"]: entry for entry in entries}
    minutes = {_minute(entry) for entry in entries if entry["person"] == person}
    for row in found.rows:
        if row.person != name:
            continue
        if (known := by_id.get(row.entry["id"])) is not None:
            if known["person"] != person:
                plan.problems.append(
                    Problem(
                        row.number, name,
                        "it's already in the log of someone else, or of a person who "
                        "was removed",
                    )
                )
            else:
                plan.same.append(row)
                plan.differ += _content(known) != _content(row.entry)
        elif _minute(row.entry) in minutes:
            # Probably typed in again by hand. The minute is our judgement:
            # the card enters times to the minute.
            plan.alike.append(row)
        else:
            plan.add.append(row)
    plan.problems.sort(key=lambda problem: problem.number)
    return plan


# --- Wording -------------------------------------------------------------------


def shown_name(name: str) -> str:
    """A name from a file, safe to show: on one line, not too long, and with
    nothing Home Assistant's markdown would turn into a link or picture."""
    line = " ".join(name.split())
    line = line if len(line) <= 60 else f"{line[:60]}…"
    return re.sub(r"([\\`*_{}\[\]()<>#+\-.!|~:/@&])", r"\\\1", line)


def _count(number: int, one: str, many: str) -> str:
    return f"{number} {one if number == 1 else many}"


def _rows(numbers: list[int]) -> str:
    listed = ", ".join(str(number) for number in numbers[:MAX_LISTED])
    more = len(numbers) - MAX_LISTED
    return f"{'row' if len(numbers) == 1 else 'rows'} {listed}" + (
        f" and {more} more" if more > 0 else ""
    )


def _month(value: str) -> str:
    return dt_util.as_local(dt_util.parse_datetime(value, raise_on_error=True)).strftime("%B %Y")


def _left_out(plan: Plan) -> list[str]:
    """The lines about everything that isn't added, shared by both texts."""
    lines = []
    if plan.same:
        line = (
            f"- {_count(len(plan.same), 'is', 'are')} already in the log and "
            f"{'stays as it is' if len(plan.same) == 1 else 'stay as they are'}."
        )
        if plan.differ:
            line += (
                f" {plan.differ} of them {'is' if plan.differ == 1 else 'are'} "
                "different in the file; the log's version is kept."
            )
        lines.append(line)
    if plan.alike:
        lines.append(
            f"- {_count(len(plan.alike), 'starts', 'start')} at the same time as an attack "
            f"already in the log, so {'it is' if len(plan.alike) == 1 else 'they are'} "
            f"left out: {_rows([row.number for row in plan.alike])}."
        )
    if plan.problems:
        lines.append(f"- {_count(len(plan.problems), 'row', 'rows')} can't be imported:")
        lines += [
            f"  - Row {problem.number}: {problem.text}."
            for problem in plan.problems[:MAX_LISTED]
        ]
        if (more := len(plan.problems) - MAX_LISTED) > 0:
            lines.append(f"  - And {more} more.")
    return lines


def preview(plan: Plan, name: str, person: str) -> str:
    """The preview, before anything is saved."""
    rows = [*plan.add, *plan.same, *plan.alike]
    head = f"{_count(len(rows) + len(plan.problems), 'attack', 'attacks')} in the file"
    if rows:
        onsets = sorted(row.entry["onset"] for row in rows)
        first, last = _month(onsets[0]), _month(onsets[-1])
        head += f", {first}" if first == last else f", {first} to {last}"
    lines = [
        f"Attacks of **{shown_name(name)}** in the file will be added to "
        f"**{shown_name(person)}**.",
        "",
        f"{head}:",
        "",
        f"- **{len(plan.add)} will be added.**",
    ]
    if unfinished := sum(row.unfinished for row in plan.add):
        lines.append(
            f"- {unfinished} of those {'was' if unfinished == 1 else 'were'} still going "
            "when the file was made, and will be saved as concluded."
        )
    if cities := sum(_has_city(row) for row in plan.add):
        lines.append(
            f"- {cities} of those {'has' if cities == 1 else 'have'} a city, state or "
            "country, which will be saved too."
        )
    return "\n".join([*lines, *_left_out(plan)])


def _has_city(row: Row) -> bool:
    return any((row.entry["snapshot"] or {}).get(key) for key in CITY_KEYS)


def result(plan: Plan, person: str) -> str:
    """What was done."""
    added = _count(len(plan.add), "attack was", "attacks were")
    return "\n".join(
        [f"**{added} added to {shown_name(person)}'s log.**", "", *_left_out(plan)]
    )
