"""A read-only calendar of each person's logged attacks.

A one-way view of the integration's own storage (the master copy):
entries are changed with the actions, never by editing calendar events,
so no create, update or delete features are offered. Events never hold
coordinates, the city or snapshot values.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MigraineBarometerConfigEntry
from .entity import LogEntity
from .log import STATUS_OPEN, AttackLog, summary

PARALLEL_UPDATES = 0

# Shown length of an attack with no end time recorded (display only; the
# stored entry has no end).
NO_END_SHOWN = timedelta(hours=1)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MigraineBarometerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One calendar per person."""
    for subentry_id, subentry in entry.subentries.items():
        if subentry_id in entry.runtime_data.people:
            async_add_entities(
                [AttackCalendar(entry.runtime_data.log, subentry)],
                config_subentry_id=subentry_id,
            )


def to_event(entry: dict[str, Any]) -> CalendarEvent:
    """One attack as a calendar event."""
    start = dt_util.parse_datetime(entry["onset"])
    if end_time := entry["fields"].get("end_time"):
        end = dt_util.parse_datetime(end_time)
    elif entry["status"] == STATUS_OPEN or not entry.get("concluded_at"):
        # Still going (open, or saved but not concluded): shown as running
        # until a little after now.
        end = dt_util.utcnow() + timedelta(minutes=1)
    else:
        end = start + NO_END_SHOWN
    end = max(end, start + timedelta(minutes=1))
    severity = entry["fields"].get("headache_severity")
    title = "Migraine" if severity is None else f"Migraine (severity {severity}/10)"
    return CalendarEvent(
        start=dt_util.as_local(start),
        end=dt_util.as_local(end),
        summary=title,
        description=summary(entry),
        uid=entry["id"],
    )


class AttackCalendar(LogEntity, CalendarEntity):
    """Read-only: no create, update or delete features."""

    def __init__(self, log: AttackLog, subentry: ConfigSubentry) -> None:
        super().__init__(log, subentry, "attacks")

    @property
    def event(self) -> CalendarEvent | None:
        """The attack in progress (open, or saved but not concluded), if any."""
        entry = self._log.current_entry(self._person)
        return to_event(entry) if entry else None

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        events = [
            to_event(entry)
            for entry in self._log.entries
            if entry["person"] == self._person
        ]
        return [
            event
            for event in events
            if event.end > start_date and event.start < end_date
        ]
