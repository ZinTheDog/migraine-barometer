"""Check-ins after an attack starts, and concluding the log.

A check-in records how the person is doing, on the scales used by the
International Headache Society's guidelines for trials of acute migraine
treatment: pain on the 4-point scale (none, mild, moderate, severe) and
how well they can function (here 3 points: normal, slowed, has to lie
down). See docs/research.md.

When check-ins are due is worked out from the entry, never polled:

- two_hour: 2 h after the first dose, if that dose was taken by 2 h after
  the onset; otherwise 2 h after the onset.
- after_dose: 2 h after the latest later dose (a newer dose replaces it).
- next_day: 24 h after the onset.

A time inside the person's quiet hours moves to the end of them. Nothing
is due once the entry is concluded; every entry is concluded by itself 72
hours after its onset, the longest a migraine attack lasts in the ICHD-3
criteria (longer is status migrainosus).

The scheduler sets one timer for the next moment anything happens (a
check-in becoming due, or an automatic conclusion), so nothing polls, and
on start it catches up with anything that happened while Home Assistant
was off. When a check-in becomes due it fires the event
migraine_barometer_check_in_due once ({person, entry_id, kind, due_at};
the person's name is the only personal detail).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, time, timedelta
import logging
from typing import Any, Final

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

EVENT_CHECK_IN_DUE: Final = f"{DOMAIN}_check_in_due"

# Person settings (sub-entry data), as "HH:MM:SS" like Home Assistant's
# time selector stores them.
CONF_QUIET_START: Final = "quiet_start"
CONF_QUIET_END: Final = "quiet_end"
DEFAULT_QUIET_START: Final = "22:00:00"
DEFAULT_QUIET_END: Final = "07:00:00"

KIND_TWO_HOUR: Final = "two_hour"
KIND_AFTER_DOSE: Final = "after_dose"
KIND_NEXT_DAY: Final = "next_day"
KIND_MANUAL: Final = "manual"
KINDS: Final = (KIND_TWO_HOUR, KIND_AFTER_DOSE, KIND_NEXT_DAY, KIND_MANUAL)
PAIN: Final = ("none", "mild", "moderate", "severe")
EASED_PAIN: Final = ("none", "mild")
# An entry's key for when its severity became 1 or more (UTC, ISO 8601).
# Not a field: it isn't shown or exported.
SEVERITY_NOTED: Final = "severity_noted_at"
FUNCTION: Final = ("normal", "slowed", "lie_down")
BACK_TO_NORMAL: Final = ("yes", "mostly", "not_yet")
NOTE_MAX_LENGTH: Final = 500

TWO_HOURS: Final = timedelta(hours=2)
NEXT_DAY: Final = timedelta(hours=24)
# ICHD-3: a migraine attack lasts 4-72 hours.
CONCLUDE_AFTER: Final = timedelta(hours=72)

CONCLUDED_BY_USER: Final = "user"
CONCLUDED_BY_AUTO: Final = "auto"
# A past attack concluded as it was added.
CONCLUDED_BY_ADDED: Final = "added"
# Concluded because the person's next attack was started.
CONCLUDED_BY_NEW: Final = "new_attack"
# A past attack this long ago (or with Headache eased given) is concluded
# as it's added, so it never asks for check-ins.
ADDED_CONCLUDE_AFTER: Final = timedelta(hours=24)
END_USER: Final = "user"
END_CHECKIN: Final = "checkin"
END_SLEPT: Final = "slept_it_off"
# What a user may say about the end time; "checkin" is only ever set here.
END_SOURCES_FROM_USER: Final = (END_USER, END_SLEPT)

Quiet = tuple[time, time]


@dataclass(frozen=True, slots=True)
class Due:
    """One check-in on the schedule."""

    kind: str
    due_at: datetime  # UTC, after quiet hours
    anchor: datetime  # what it follows: the onset or a dose (UTC)

    @property
    def key(self) -> str:
        """Stable while the schedule doesn't change; used so the event fires once."""
        return f"{self.kind}|{self.due_at.isoformat()}"

    def as_dict(self, entry_id: str) -> dict[str, Any]:
        local = dt_util.as_local(self.due_at).isoformat()
        return {"entry_id": entry_id, "kind": self.kind, "due_at": local}


def quiet_hours(settings: dict[str, Any]) -> Quiet:
    """A person's quiet hours, with the defaults (22:00 to 07:00)."""
    start = dt_util.parse_time(settings.get(CONF_QUIET_START) or DEFAULT_QUIET_START)
    end = dt_util.parse_time(settings.get(CONF_QUIET_END) or DEFAULT_QUIET_END)
    return (start or time(22), end or time(7))


def _at_local(day: Any, when: time) -> datetime:
    return dt_util.as_utc(
        datetime.combine(day, when).replace(tzinfo=dt_util.get_default_time_zone())
    )


def after_quiet(value: datetime, quiet: Quiet) -> datetime:
    """value, or the end of the quiet hours it falls in."""
    start, end = quiet
    if start == end:
        return value
    local = dt_util.as_local(value)
    now = local.time()
    inside = start <= now < end if start < end else (now >= start or now < end)
    if not inside:
        return value
    day = local.date() if now < end else local.date() + timedelta(days=1)
    return _at_local(day, end)


def morning_after(onset: datetime, quiet: Quiet) -> datetime:
    """The first end of quiet hours after the onset ("slept it off")."""
    local = dt_util.as_local(onset)
    candidate = _at_local(local.date(), quiet[1])
    if candidate <= onset:
        candidate = _at_local(local.date() + timedelta(days=1), quiet[1])
    return candidate


def _parse(value: str) -> datetime:
    parsed = dt_util.parse_datetime(value)
    assert parsed is not None
    return parsed


def schedule(entry: dict[str, Any], quiet: Quiet) -> list[Due]:
    """Every check-in on the entry's schedule (answered or not)."""
    onset = _parse(entry["onset"])
    doses = sorted(_parse(item["time"]) for item in entry.get("medications", []))
    first = doses[0] if doses and doses[0] <= onset + TWO_HOURS else None
    later = doses[1:] if first is not None else doses
    anchor = first or onset
    found = [Due(KIND_TWO_HOUR, after_quiet(anchor + TWO_HOURS, quiet), anchor)]
    if later:
        dose = later[-1]
        found.append(Due(KIND_AFTER_DOSE, after_quiet(dose + TWO_HOURS, quiet), dose))
    found.append(Due(KIND_NEXT_DAY, after_quiet(onset + NEXT_DAY, quiet), onset))
    return found


def answered(entry: dict[str, Any], due: Due) -> bool:
    for item in entry.get("checkins", []):
        if item["kind"] != due.kind:
            continue
        if due.kind != KIND_AFTER_DOSE or _parse(item["time"]) >= due.anchor:
            return True
    return False


def pending(entry: dict[str, Any], quiet: Quiet) -> list[Due]:
    """Unanswered check-ins of an entry that isn't concluded."""
    if entry.get("concluded_at"):
        return []
    return [due for due in schedule(entry, quiet) if not answered(entry, due)]


def due_now(entry: dict[str, Any], quiet: Quiet, now: datetime) -> list[Due]:
    return [due for due in pending(entry, quiet) if due.due_at <= now]


def check_in_due(entry: dict[str, Any], quiet: Quiet, now: datetime) -> Due | None:
    """The check-in to ask for now: the most recently due unanswered one."""
    due = due_now(entry, quiet, now)
    return max(due, key=lambda d: d.due_at) if due else None


def next_check_in(entry: dict[str, Any], quiet: Quiet, now: datetime) -> Due | None:
    later = [due for due in pending(entry, quiet) if due.due_at > now]
    return min(later, key=lambda d: d.due_at) if later else None


def auto_conclude_at(entry: dict[str, Any]) -> datetime:
    return _parse(entry["onset"]) + CONCLUDE_AFTER


def eased_from_checkins(entry: dict[str, Any]) -> str | None:
    """Headache eased, from check-ins: the first check-in with pain none or
    mild after the last one with moderate or severe pain (a recurrence
    starts it again). None if there's no such check-in.

    A headache can only ease once there was one, and the aura often comes
    first. So a check-in counts only if a headache was recorded by then (a
    check-in with moderate or severe pain, or a severity of 1 or more), and
    not if the aura was still going (it's before a recorded aura end).
    """
    known = _headache_from(entry)
    aura_end = _parse(entry["aura_end"]) if entry.get("aura_end") else None
    eased: str | None = None
    for item in sorted(entry.get("checkins", []), key=lambda c: _parse(c["time"])):
        when = _parse(item["time"])
        if item["pain"] not in EASED_PAIN:
            known = min(known or when, when)
            eased = None
        elif known and known <= when and not (aura_end and when < aura_end):
            eased = eased or item["time"]
    return eased


def _headache_from(entry: dict[str, Any]) -> datetime | None:
    """When a severity of 1 or more was first recorded, or None if it
    wasn't. An entry that doesn't say when (from before 0.3, imported, or
    added with its severity) counts from its onset."""
    if not entry["fields"].get("headache_severity"):
        return None
    return _parse(entry.get(SEVERITY_NOTED) or entry["onset"])


def note_severity(entry: dict[str, Any], before: Any, now: datetime) -> None:
    """Remember when a headache's severity was first recorded, after a
    change to the fields. before: the severity until then."""
    if not entry["fields"].get("headache_severity"):
        entry.pop(SEVERITY_NOTED, None)
    elif not before:
        entry[SEVERITY_NOTED] = now.isoformat()


class CheckInScheduler:
    """Fires due check-ins and concludes entries after 72 hours, for one place."""

    def __init__(
        self,
        hass: HomeAssistant,
        log: Any,
        quiet: Callable[[str], Quiet],
        name: Callable[[str], str | None],
    ) -> None:
        self.hass = hass
        self._log = log
        self._quiet = quiet
        self._name = name
        self._timer: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._stopped = False
        self._remove_listener: Callable[[], None] | None = None

    async def async_start(self) -> None:
        """Catch up (things due while Home Assistant was off), then listen."""
        await self.async_run()
        self._remove_listener = self._log.async_add_listener(self._changed)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._timer is not None:
            self._timer()
            self._timer = None
        if self._remove_listener is not None:
            self._remove_listener()
            self._remove_listener = None

    @callback
    def _changed(self) -> None:
        if not self._stopped:
            self.hass.async_create_task(self.async_run(), eager_start=False)

    async def async_run(self, _now: datetime | None = None) -> None:
        async with self._lock:
            if self._stopped:
                return
            now = dt_util.utcnow()
            for entry in list(self._log.entries):
                if entry.get("concluded_at"):
                    continue
                if auto_conclude_at(entry) <= now:
                    await self._log.async_auto_conclude(entry)
                    continue
                quiet = self._quiet(entry["person"])
                new = [
                    due
                    for due in due_now(entry, quiet, now)
                    if due.key not in entry.get("check_ins_notified", [])
                ]
                if not new:
                    continue
                await self._log.async_mark_notified(entry, [due.key for due in new])
                if (name := self._name(entry["person"])) is None:
                    continue
                for due in new:
                    self.hass.bus.async_fire(
                        EVENT_CHECK_IN_DUE, {"person": name, **due.as_dict(entry["id"])}
                    )
            self._arm(now)

    @callback
    def _arm(self, now: datetime) -> None:
        if self._timer is not None:
            self._timer()
            self._timer = None
        moments: list[datetime] = []
        for entry in self._log.entries:
            if entry.get("concluded_at"):
                continue
            moments.append(auto_conclude_at(entry))
            quiet = self._quiet(entry["person"])
            moments.extend(
                due.due_at for due in pending(entry, quiet) if due.due_at > now
            )
        if moments:
            self._timer = async_track_point_in_utc_time(
                self.hass, self._fire, min(moments)
            )

    @callback
    def _fire(self, now: datetime) -> None:
        self._timer = None
        if not self._stopped:
            self.hass.async_create_task(self.async_run(), eager_start=False)
