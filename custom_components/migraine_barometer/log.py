"""The attack log: the integration's own storage, the master copy.

One store per place (config entry), at .storage/migraine_barometer.<entry
id> in the Home Assistant config folder, written with Home Assistant's
storage helper. It holds every entry of every person in the place. Each
entry has a stable ID that never changes, the person's sub-entry ID,
created and updated times, its fields and the conditions snapshot.

A person has at most one entry that isn't concluded: the
migraine in progress. It's open until it's saved, concluded or
discarded, which deletes it. The card leaves it open until it's
concluded. Concluding is a separate step that
ends the log: until then check-ins and doses can still be added to a
saved entry. Starting another attack concludes a saved one in the same
step. Every entry is concluded by itself 72 hours after its onset
(checkins.py). Until then the newest one can be reopened. Times are stored as ISO 8601 in UTC,
and the snapshot's values in metric.

Beside the entries the store holds the request IDs already applied, so a
save the card sends again isn't applied twice. Older versions ignore them
and drop them at their next save, so going back to one needs no conversion.

An imported entry (import_csv.py) also has "import": the import's ID, when
it was made and the entry's updated time then, so Undo last import can tell
which entries it added and which have been edited since. Older versions
keep it without using it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Final
import uuid

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .checkins import (
    ADDED_CONCLUDE_AFTER,
    CONCLUDED_BY_ADDED,
    CONCLUDED_BY_AUTO,
    CONCLUDED_BY_NEW,
    CONCLUDED_BY_USER,
    CONCLUDE_AFTER,
    EASED_PAIN,
    END_CHECKIN,
    END_SLEPT,
    END_USER,
    KIND_MANUAL,
    KIND_NEXT_DAY,
    SEVERITY_NOTED,
    Quiet,
    check_in_due,
    due_now,
    eased_from_checkins,
    morning_after,
    note_severity,
)
from .const import DOMAIN
from .log_fields import FIELDS_BY_KEY, GROUP_LABELS, TIME, enabled_groups

STORAGE_VERSION: Final = 1
STORAGE_MINOR_VERSION: Final = 2

STATUS_OPEN: Final = "open"
STATUS_SAVED: Final = "saved"
STATUS_DELETED: Final = "deleted"

# Applied request IDs are forgotten after this long, and beyond this many.
REQUEST_KEEP: Final = timedelta(days=7)
REQUEST_LIMIT: Final = 500

# A phone's clock can be a little ahead of Home Assistant's.
CLOCK_TOLERANCE: Final = timedelta(minutes=1)
# Medication may be taken before the onset (at the first sign, or a
# preventive dose), but not more than this long before it.
MEDICATION_LEAD: Final = timedelta(hours=24)
RECENT_DAYS: Final = 30
REASON_ADDED_LATER: Final = "Added after the fact"
# Sent after every stored change, with (place entry ID, person sub-entry
# ID, [entry IDs]). A dispatcher signal rather than a listener on this
# object, so the card's subscriptions keep working through a reload of
# the place, which makes a new AttackLog.
SIGNAL_LOG_CHANGED: Final = f"{DOMAIN}_log_changed"


# Messages that already say "The {field} time ...".
_TIME_MESSAGES: Final = ("time_in_future", "before_onset")


def _field_words(key: str, value: Any) -> str:
    """A field name as plain words: "headache severity", not
    "headache_severity". In a "The {field} time" message, a name ending in
    "time" drops it, so end_time reads "The end time", not "end time time"."""
    words = str(value).replace("_", " ")
    if key in _TIME_MESSAGES:
        words = words.removesuffix(" time")
    return words


def error(key: str, **placeholders: Any) -> ServiceValidationError:
    """A readable error for the person who called the action."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=key,
        translation_placeholders={
            k: _field_words(key, v) if k == "field" else str(v)
            for k, v in placeholders.items()
        },
    )


def _number(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def as_utc(value: datetime) -> datetime:
    """A time from an action; a time without a zone is Home Assistant's local time."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(value)


def check_not_future(value: datetime, what: str) -> datetime:
    value = as_utc(value)
    if value > dt_util.utcnow() + CLOCK_TOLERANCE:
        raise error("time_in_future", field=what)
    return value


def _check_medication_lead(value: datetime, onset: datetime) -> None:
    if value < onset - MEDICATION_LEAD:
        raise error(
            "medication_too_early", hours=int(MEDICATION_LEAD.total_seconds() // 3600)
        )


@dataclass(frozen=True, slots=True)
class LastImport:
    """What Undo last import would do."""

    import_id: str
    at: str  # UTC, ISO 8601
    remove: list[str]  # entry IDs
    edited: int  # changed since, so they stay


class _LogStore(Store[dict[str, Any]]):
    """The store, with the hook that upgrades older formats when loading."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        """Upgrade stored data from an older format.

        1.1 to 1.2: every entry gets concluded_at and concluded_by
        (a saved entry counts as concluded when it was last saved, by the
        user; an open one isn't concluded), end_time_source ("user" where
        an end time was entered), and an empty list of check-ins.
        Future format changes add a step here, so stored entries are never
        lost. Data from a newer version than this one is refused by Home
        Assistant before this is called.
        """
        if old_major_version == 1 and old_minor_version < 2:
            for entry in old_data.get("entries", []):
                saved = entry.get("status") == STATUS_SAVED
                entry.setdefault("concluded_at", entry.get("updated") if saved else None)
                entry.setdefault("concluded_by", CONCLUDED_BY_USER if saved else None)
                has_end = bool(entry.get("fields", {}).get("end_time"))
                entry.setdefault("end_time_source", END_USER if has_end else None)
                entry.setdefault("checkins", [])
                entry.setdefault("check_ins_notified", [])
        return old_data


class AttackLog:
    """Every logged attack in one place, and the rules for changing them."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self._store = _LogStore(
            hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{entry_id}",
            minor_version=STORAGE_MINOR_VERSION,
            atomic_writes=True,
        )
        self.entries: list[dict[str, Any]] = []
        # Request ID -> {person, action, content (a hash), at, result}.
        self.requests: dict[str, dict[str, Any]] = {}
        # The request being applied, until its change is made.
        self._applying: tuple[str, dict[str, Any]] | None = None
        self._listeners: list[CALLBACK_TYPE] = []

    async def async_load(self) -> None:
        data = await self._store.async_load()
        self.entries = list((data or {}).get("entries", []))
        self.requests = dict((data or {}).get("requests", {}))
        # Before 0.2.0 a person could have several that aren't concluded:
        # the newest one stays. On every load, as an older version may have
        # been used in between.
        older = [
            entry
            for person in {entry["person"] for entry in self.entries}
            for entry in self._unconcluded(person)[:-1]
        ]
        for entry in older:
            self._conclude(entry, CONCLUDED_BY_NEW)
        if older:
            await self._async_store()

    @callback
    def async_add_listener(self, update: CALLBACK_TYPE) -> Callable[[], None]:
        """Call update after every change; returns a function to stop."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    @callback
    def notify(self) -> None:
        """Tell the entities to refresh."""
        for update in list(self._listeners):
            update()

    async def _async_store(self) -> None:
        """Written straight away, not delayed: an entry must survive a crash.
        The entries and the request IDs go in one write, so there's never
        one without the other."""
        oldest = (dt_util.utcnow() - REQUEST_KEEP).isoformat()
        kept = [(key, item) for key, item in self.requests.items() if item["at"] > oldest]
        self.requests = dict(kept[-REQUEST_LIMIT:])
        data: dict[str, Any] = {"entries": self.entries}
        if self.requests:
            data["requests"] = self.requests
        await self._store.async_save(data)

    async def _async_on_disk(self) -> dict[str, str | None] | None:
        """The import ID of every entry in the file, by entry ID, or None if
        the file can't be read.

        Home Assistant's Store logs a failed write instead of raising it, so
        having saved isn't proof. A second Store reads the file itself.
        """
        store = _LogStore(
            self.hass,
            STORAGE_VERSION,
            f"{DOMAIN}.{self.entry_id}",
            minor_version=STORAGE_MINOR_VERSION,
            atomic_writes=True,
        )
        try:
            data = await store.async_load()
        except (HomeAssistantError, OSError):
            return None
        return {
            entry["id"]: (entry.get("import") or {}).get("id")
            for entry in (data or {}).get("entries", [])
        }

    async def async_once(
        self,
        request_id: str,
        person: str,
        action: str,
        content: str,
        apply: Callable[[], Awaitable[Any]],
    ) -> dict[str, Any]:
        """Apply a change, unless this request ID already was; returns the
        first call's result either way. A refused change isn't remembered.

        apply() must change the log before it first waits for anything (every
        action does). The ID is noted in that same step (_async_changed), so
        a second call with it always finds it.
        """
        if (known := self.requests.get(request_id)) is not None:
            if (known["person"], known["action"]) != (person, action) or (
                known["content"] not in (None, content)
            ):
                raise error("request_id_reused")
            # The first call may still be writing: only answer once it's stored.
            await self._async_store()
            return dict(known["result"])
        record = {
            "person": person,
            "action": action,
            "content": content,
            "at": dt_util.utcnow().isoformat(),
        }
        self._applying = (request_id, record)
        try:
            await apply()
        finally:
            self._applying = None
        return dict(record["result"])

    async def _async_changed(
        self, entry: dict[str, Any], also: tuple[str, ...] = (), **result: Any
    ) -> None:
        """Store a change and tell everyone. also: IDs of the person's other
        entries it changed. result: what the action returns besides the
        entry's ID and status."""
        if self._applying is not None:
            request_id, record = self._applying
            self._applying = None
            record["result"] = {
                "entry_id": entry["id"], "status": entry["status"], **result
            }
            self.requests[request_id] = record
        await self._async_store()
        for update in list(self._listeners):
            update()
        async_dispatcher_send(
            self.hass,
            SIGNAL_LOG_CHANGED,
            self.entry_id,
            entry["person"],
            [entry["id"], *also],
        )

    # --- Reading -------------------------------------------------------------

    def open_entry(self, person: str) -> dict[str, Any] | None:
        return next(
            (
                entry
                for entry in self.entries
                if entry["person"] == person and entry["status"] == STATUS_OPEN
            ),
            None,
        )

    def _unconcluded(self, person: str) -> list[dict[str, Any]]:
        """The person's entries that aren't concluded, oldest first: none or
        one, except in a log written by a version before 0.2.0."""
        return sorted(
            (
                entry
                for entry in self.entries
                if entry["person"] == person and not entry.get("concluded_at")
            ),
            key=lambda entry: (entry["onset"], entry["created"]),
        )

    def current_entry(self, person: str) -> dict[str, Any] | None:
        """The person's entry that isn't concluded (open or saved)."""
        found = self._unconcluded(person)
        return found[-1] if found else None

    def newest_entry(self, person: str) -> dict[str, Any] | None:
        found = [entry for entry in self.entries if entry["person"] == person]
        return max(found, key=lambda entry: entry["onset"]) if found else None

    def onsets(self, person: str) -> list[datetime]:
        """Onsets of a person's attacks, oldest first, with the one in
        progress: an attack counts from its start, which can be days before
        its log is concluded."""
        return sorted(
            dt_util.parse_datetime(entry["onset"])
            for entry in self.entries
            if entry["person"] == person
        )

    def last_attack(self, person: str) -> datetime | None:
        onsets = self.onsets(person)
        return onsets[-1] if onsets else None

    def days_since_last(self, person: str) -> int | None:
        """Calendar days in local time since the last attack's onset."""
        last = self.last_attack(person)
        if last is None:
            return None
        return (dt_util.now().date() - dt_util.as_local(last).date()).days

    def attacks_in_last_days(self, person: str, days: int = RECENT_DAYS) -> int:
        since = dt_util.utcnow() - timedelta(days=days)
        return sum(onset >= since for onset in self.onsets(person))

    # --- Changing ------------------------------------------------------------

    def _require_open(self, person: str) -> dict[str, Any]:
        if (entry := self.open_entry(person)) is None:
            raise error("no_open_entry")
        return entry

    def _touch(self, entry: dict[str, Any]) -> None:
        entry["updated"] = dt_util.utcnow().isoformat()

    def _require_current(self, person: str, missing: str) -> dict[str, Any]:
        if (entry := self.current_entry(person)) is None:
            raise error(missing)
        return entry

    async def async_start(
        self,
        person: str,
        onset: datetime,
        snapshot: dict[str, Any],
        seen: str | None = None,
    ) -> dict[str, Any]:
        """Open a new entry. A saved one that isn't concluded yet is
        concluded in the same step, and written in the same file write, so
        there's never only one of the two. An open one only if the call
        names it (seen: the one the person said isn't this migraine)."""
        going = self.open_entry(person)
        if going is not None and going["id"] != seen:
            raise error("already_open")
        before = self._unconcluded(person)
        for old in before:
            self._conclude(old, CONCLUDED_BY_NEW)
        now = dt_util.utcnow().isoformat()
        entry: dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "person": person,
            "status": STATUS_OPEN,
            "created": now,
            "updated": now,
            "onset": as_utc(onset).isoformat(),
            "aura_end": None,
            "medications": [],
            "fields": {},
            "snapshot": snapshot,
            **_new_entry_extras(),
        }
        self.entries.append(entry)
        await self._async_changed(entry, also=tuple(old["id"] for old in before))
        return entry

    async def async_medication(
        self, person: str, name: str, when: datetime
    ) -> dict[str, Any]:
        entry = self._require_open(person)
        name = name.strip()
        if not name:
            raise error("medication_name_missing")
        entry["medications"].append(
            {"name": name, "time": self._medication_time(entry, when).isoformat()}
        )
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    async def async_add_dose(
        self, person: str, name: str, when: datetime, entry_id: str | None = None
    ) -> dict[str, Any]:
        """One dose added to an entry (without entry_id, the newest that isn't
        concluded, open or saved), in one step: the card never sends the
        whole list for a new dose."""
        if entry_id is not None:
            entry = self.get_entry(person, entry_id)
        else:
            entry = self._require_current(person, "no_current_entry")
        name = name.strip()
        if not name:
            raise error("medication_name_missing")
        entry["medications"].append(
            {"name": name, "time": self._medication_time(entry, when).isoformat()}
        )
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    def _medication_time(self, entry: dict[str, Any], value: datetime) -> datetime:
        value = check_not_future(value, "medication")
        _check_medication_lead(value, dt_util.parse_datetime(entry["onset"]))
        return value

    def _after_onset(self, entry: dict[str, Any], value: datetime, what: str) -> datetime:
        value = check_not_future(value, what)
        if value < dt_util.parse_datetime(entry["onset"]):
            raise error("before_onset", field=what)
        return value

    async def async_aura_ended(
        self, person: str, when: datetime
    ) -> dict[str, Any]:
        entry = self._require_open(person)
        before = {**entry}
        entry["aura_end"] = self._after_onset(entry, when, "aura end").isoformat()
        _auto_eased(entry, before)
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    def _checked_fields(
        self, settings: dict[str, Any], values: dict[str, Any], onset: datetime
    ) -> dict[str, Any]:
        """Field values made ready to store, or a readable error."""
        groups = enabled_groups(settings)
        checked: dict[str, Any] = {}
        for key, value in values.items():
            field = FIELDS_BY_KEY[key]
            if field.group not in groups:
                raise error("group_off", field=key, group=GROUP_LABELS[field.group])
            if field.limits is not None:
                low, high = field.limits
                if value > high:
                    raise error("too_high", field=key, value=value, maximum=_number(high))
                if value < low:
                    raise error("too_low", field=key, value=value, minimum=_number(low))
            if field.validator == TIME:
                value = check_not_future(value, key)
                if key == "end_time" and value < onset:
                    raise error("before_onset", field=key)
                checked[key] = value.isoformat()
            else:
                checked[key] = value
        return checked

    async def async_update(
        self,
        person: str,
        settings: dict[str, Any],
        values: dict[str, Any],
        end_time_source: str | None = None,
        quiet: Quiet | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """now: when the person tapped, for a save sent again."""
        entry = self._require_open(person)
        onset = dt_util.parse_datetime(entry["onset"])
        values = _with_slept_end(values, end_time_source, onset, quiet)
        checked = self._checked_fields(settings, values, onset)
        severity = entry["fields"].get("headache_severity")
        entry["fields"].update(checked)
        note_severity(entry, severity, now or dt_util.utcnow())
        if "end_time" in checked:
            entry["end_time_source"] = end_time_source or END_USER
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    # --- Past entries (edit, add, delete) -------------------------------------

    def get_entry(self, person: str, entry_id: str) -> dict[str, Any]:
        """One of the person's entries, or a readable error."""
        for entry in self.entries:
            if entry["id"] == entry_id and entry["person"] == person:
                return entry
        raise error("entry_not_found", entry_id=entry_id)

    def _build(
        self,
        base: dict[str, Any],
        settings: dict[str, Any],
        onset: datetime | None,
        aura_end: datetime | None,
        medications: list[dict[str, Any]] | None,
        fields: dict[str, Any],
        clear: list[str],
        end_time_source: str | None = None,
        quiet: Quiet | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """A changed copy of an entry, checked as a whole.

        Nothing is changed unless every check passes, so a refused edit
        leaves the entry as it was.
        """
        entry = {**base, "fields": dict(base["fields"])}
        if onset is not None:
            entry["onset"] = check_not_future(onset, "onset").isoformat()
        start = dt_util.parse_datetime(entry["onset"])
        fields = _with_slept_end(fields, end_time_source, start, quiet)
        for key in clear:
            if key == "aura_end":
                entry["aura_end"] = None
            elif key == "medications":
                entry["medications"] = []
            else:
                entry["fields"].pop(key, None)
                if key == "end_time":
                    entry["end_time_source"] = None
        if aura_end is not None:
            entry["aura_end"] = check_not_future(aura_end, "aura end").isoformat()
        if medications is not None:
            entry["medications"] = [
                {
                    "name": item["name"].strip(),
                    "time": check_not_future(
                        item.get("time") or start, "medication"
                    ).isoformat(),
                }
                for item in medications
            ]
        # Medication may come up to MEDICATION_LEAD before the onset,
        # including times already stored when the onset moves.
        for item in entry["medications"]:
            _check_medication_lead(dt_util.parse_datetime(item["time"]), start)
        entry["fields"].update(self._checked_fields(settings, fields, start))
        if "end_time" in fields:
            entry["end_time_source"] = end_time_source or END_USER
        note_severity(
            entry, base["fields"].get("headache_severity"), now or dt_util.utcnow()
        )
        _auto_eased(entry, base)
        # Times already stored must still fit a moved onset.
        if entry["aura_end"] and dt_util.parse_datetime(entry["aura_end"]) < start:
            raise error("before_onset", field="aura end")
        end = entry["fields"].get("end_time")
        if end and dt_util.parse_datetime(end) < start:
            raise error("before_onset", field="end_time")
        return entry

    async def async_edit(
        self, person: str, entry_id: str, settings: dict[str, Any], **changes: Any
    ) -> dict[str, Any]:
        old = self.get_entry(person, entry_id)
        new = self._build(old, settings, **changes)
        new["updated"] = dt_util.utcnow().isoformat()
        self.entries[self.entries.index(old)] = new
        await self._async_changed(new)
        return new

    async def async_add(
        self,
        person: str,
        settings: dict[str, Any],
        snapshot: dict[str, Any] | None,
        **changes: Any,
    ) -> dict[str, Any]:
        """A past attack, added after the fact; saved straight away."""
        now = dt_util.utcnow().isoformat()
        base: dict[str, Any] = {
            "id": uuid.uuid4().hex,
            "person": person,
            "status": STATUS_SAVED,
            "created": now,
            "updated": now,
            "onset": now,
            "aura_end": None,
            "medications": [],
            "fields": {},
            "snapshot": snapshot,
            **_new_entry_extras(),
        }
        if snapshot is None:
            base["snapshot_reason"] = REASON_ADDED_LATER
        entry = self._build(base, settings, **changes)
        entry.pop(SEVERITY_NOTED, None)  # it says how the attack was, not how it is now
        onset = dt_util.parse_datetime(entry["onset"])
        utcnow = dt_util.utcnow()
        # Older than 72 hours: concluded straight away, as it would have been.
        if utcnow >= onset + CONCLUDE_AFTER:
            entry["concluded_at"] = (onset + CONCLUDE_AFTER).isoformat()
            entry["concluded_by"] = CONCLUDED_BY_AUTO
        # Concluded as it's added: 24 hours or more ago, Headache eased
        # given, or the person already has a log that isn't concluded (an
        # added attack never takes its place).
        elif (
            utcnow >= onset + ADDED_CONCLUDE_AFTER
            or entry["fields"].get("end_time")
            or self.current_entry(person) is not None
        ):
            entry["concluded_at"] = now
            entry["concluded_by"] = CONCLUDED_BY_ADDED
        # Check-ins already due when a past attack is added get no event.
        elif (quiet := changes.get("quiet")) is not None:
            entry["check_ins_notified"] = [
                due.key for due in due_now(entry, quiet, dt_util.utcnow())
            ]
        self.entries.append(entry)
        await self._async_changed(entry)
        return entry

    async def async_delete(self, person: str, entry_id: str) -> dict[str, Any]:
        """Remove an entry for good (open or saved)."""
        return await self._async_remove(self.get_entry(person, entry_id))

    async def _async_remove(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Remove an entry, and what its requests held about it: only that
        they were applied stays."""
        self.entries.remove(entry)
        for record in self.requests.values():
            if record["result"]["entry_id"] == entry["id"]:
                record["content"] = None
                record["result"].pop("check_in", None)
        await self._async_changed(entry, status=STATUS_DELETED)
        return entry

    # --- Importing (import_csv.py) ---------------------------------------------

    @callback
    def _tell(self, person: str, entry_ids: list[str]) -> None:
        """Tell everyone once about a change to many entries."""
        self.notify()
        async_dispatcher_send(
            self.hass, SIGNAL_LOG_CHANGED, self.entry_id, person, entry_ids
        )

    async def async_import(self, person: str, entries: list[dict[str, Any]]) -> None:
        """Add entries from a file, all in one write.

        The caller has just checked, without waiting for anything since,
        that none of them is in the log. Every one is concluded, so a
        migraine in progress isn't touched. If the file on disk doesn't have
        them afterwards, they're taken out again and it's an error: never
        say they're saved when a restart would lose them.
        """
        known = {entry["id"] for entry in self.entries}
        if any(entry["id"] in known or not entry["concluded_at"] for entry in entries):
            raise ValueError("Only new, concluded entries can be imported")
        import_id = uuid.uuid4().hex
        at = dt_util.utcnow().isoformat()
        new = [
            {
                **entry,
                "person": person,
                "import": {"id": import_id, "at": at, "updated": entry["updated"]},
            }
            for entry in entries
        ]
        self.entries.extend(new)
        await self._async_store()
        on_disk = await self._async_on_disk()
        ids = [entry["id"] for entry in new]
        if on_disk is None or any(on_disk.get(item) != import_id for item in ids):
            gone = set(ids)
            self.entries = [entry for entry in self.entries if entry["id"] not in gone]
            await self._async_store()
            self._tell(person, ids)
            raise error("import_not_saved")
        self._tell(person, ids)

    def last_import(self, person: str) -> LastImport | None:
        """The person's newest import with entries Undo can still remove:
        those not edited since."""
        imported = [
            entry
            for entry in self.entries
            if entry["person"] == person and entry.get("import")
        ]
        unedited = [e for e in imported if e["updated"] == e["import"]["updated"]]
        if not unedited:
            return None
        newest = max(unedited, key=lambda entry: entry["import"]["at"])["import"]
        remove = [e["id"] for e in unedited if e["import"]["id"] == newest["id"]]
        total = sum(entry["import"]["id"] == newest["id"] for entry in imported)
        return LastImport(newest["id"], newest["at"], remove, total - len(remove))

    async def async_undo_import(self, person: str, import_id: str) -> LastImport:
        """Remove what the last import added, except entries edited since.
        import_id: the one the person was shown."""
        last = self.last_import(person)
        if last is None or last.import_id != import_id:
            raise error("import_changed")
        gone = set(last.remove)
        removed = [entry for entry in self.entries if entry["id"] in gone]
        # As when one entry is deleted (_async_remove).
        for record in self.requests.values():
            if record["result"]["entry_id"] in gone:
                record["content"] = None
                record["result"].pop("check_in", None)
        self.entries = [entry for entry in self.entries if entry["id"] not in gone]
        await self._async_store()
        on_disk = await self._async_on_disk()
        if on_disk is None or gone & on_disk.keys():
            # Not removed from the file, so a restart would bring them back.
            self.entries.extend(removed)
            await self._async_store()
            self._tell(person, last.remove)
            raise error("undo_not_saved")
        self._tell(person, last.remove)
        return last

    def find(
        self,
        people: set[str] | None,
        start: datetime | None,
        end: datetime | None,
    ) -> list[dict[str, Any]]:
        """Entries for some people (None: everyone) with an onset in a range,
        oldest first."""
        found = []
        for entry in self.entries:
            onset = dt_util.parse_datetime(entry["onset"])
            if people is not None and entry["person"] not in people:
                continue
            if (start and onset < start) or (end and onset > end):
                continue
            found.append(entry)
        return sorted(found, key=lambda entry: entry["onset"])

    async def async_save(self, person: str) -> dict[str, Any]:
        entry = self._require_open(person)
        entry["status"] = STATUS_SAVED
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    async def async_discard(self, person: str) -> dict[str, Any]:
        return await self._async_remove(self._require_open(person))

    # --- Concluding and check-ins -------------------------------------

    def _conclude(self, entry: dict[str, Any], by: str) -> None:
        """End an entry's log now (an open one is saved), or 72 hours after
        the onset if that has passed. Never fills in Headache eased."""
        now = dt_util.utcnow()
        limit = dt_util.parse_datetime(entry["onset"]) + CONCLUDE_AFTER
        entry["status"] = STATUS_SAVED
        entry["concluded_at"] = min(now, limit).isoformat()
        entry["concluded_by"] = CONCLUDED_BY_AUTO if now >= limit else by
        self._touch(entry)

    async def async_conclude(self, person: str) -> dict[str, Any]:
        """End the log of the entry that isn't concluded; an open one is
        saved too."""
        entry = self._require_current(person, "nothing_to_conclude")
        self._conclude(entry, CONCLUDED_BY_USER)
        await self._async_changed(entry, concluded_at=local_iso(entry["concluded_at"]))
        return entry

    async def async_reopen(
        self, person: str, quiet: Quiet, entry_id: str | None = None
    ) -> dict[str, Any]:
        """Take back a conclusion: the entry is open again, with everything
        recorded in it. Only the person's newest entry (without entry_id,
        that one), within 72 hours of its onset, and only while nothing
        else is in progress."""
        newest = self.newest_entry(person)
        entry = newest if entry_id is None else self.get_entry(person, entry_id)
        if entry is None:
            raise error("nothing_to_reopen")
        if (going := self.current_entry(person)) is not None:
            raise error("reopen_not_concluded" if going is entry else "reopen_in_progress")
        if entry["onset"] < newest["onset"]:
            raise error("reopen_not_newest")
        now = dt_util.utcnow()
        if now >= dt_util.parse_datetime(entry["onset"]) + CONCLUDE_AFTER:
            raise error(
                "reopen_too_late", hours=int(CONCLUDE_AFTER.total_seconds() // 3600)
            )
        entry["status"] = STATUS_OPEN
        entry["concluded_at"] = entry["concluded_by"] = None
        # Check-ins that came due meanwhile get no event now. They can
        # still be answered.
        notified = entry.setdefault("check_ins_notified", [])
        notified.extend(
            due.key for due in due_now(entry, quiet, now) if due.key not in notified
        )
        self._touch(entry)
        await self._async_changed(entry)
        return entry

    async def async_auto_conclude(self, entry: dict[str, Any]) -> None:
        """Concluded 72 hours after the onset (an open entry is saved)."""
        self._conclude(entry, CONCLUDED_BY_AUTO)
        await self._async_changed(entry)

    async def async_mark_notified(self, entry: dict[str, Any], keys: list[str]) -> None:
        """Remember which due check-ins have had their event, so each fires
        once, also across a restart. Not a change the user made, so the
        entry's updated time stays."""
        entry.setdefault("check_ins_notified", []).extend(keys)
        await self._async_changed(entry)

    def check_in_entry(self, person: str, kind_given: bool) -> dict[str, Any]:
        """The entry a check-in goes to: the newest that isn't concluded;
        after concluding, the newest one, if a kind is given and it's
        within 72 hours of its onset."""
        if (entry := self.current_entry(person)) is not None:
            return entry
        entry = self.newest_entry(person)
        if (
            kind_given
            and entry is not None
            and dt_util.utcnow() - dt_util.parse_datetime(entry["onset"]) <= CONCLUDE_AFTER
        ):
            return entry
        raise error("no_current_entry")

    async def async_check_in(
        self,
        person: str,
        quiet: Quiet,
        pain: str,
        function: str,
        kind: str | None = None,
        back_to_normal: str | None = None,
        note: str | None = None,
        now: datetime | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Add a check-in; returns the entry and the check-in."""
        entry = self.check_in_entry(person, kind is not None)
        now = now or dt_util.utcnow()
        if kind is None:
            due = check_in_due(entry, quiet, now)
            kind = due.kind if due is not None else KIND_MANUAL
        if back_to_normal is not None and kind != KIND_NEXT_DAY:
            raise error("back_to_normal_next_day_only")
        item: dict[str, Any] = {
            "time": now.isoformat(),
            "kind": kind,
            "pain": pain,
            "function": function,
        }
        if back_to_normal is not None:
            item["back_to_normal"] = back_to_normal
        if note:
            item["note"] = note.strip()
        before = {**entry}
        entry["checkins"] = [*entry.get("checkins", []), item]
        _auto_eased(entry, before)
        self._touch(entry)
        await self._async_changed(
            entry, check_in={**item, "time": local_iso(item["time"])}
        )
        return entry, item


def _new_entry_extras() -> dict[str, Any]:
    return {
        "concluded_at": None,
        "concluded_by": None,
        "end_time_source": None,
        "checkins": [],
        "check_ins_notified": [],
    }


def _with_slept_end(
    values: dict[str, Any],
    source: str | None,
    onset: datetime,
    quiet: Quiet | None,
) -> dict[str, Any]:
    """"Slept it off" without a time: the end of quiet hours on the morning
    after the onset."""
    if source == END_SLEPT and "end_time" not in values and quiet is not None:
        return {**values, "end_time": morning_after(onset, quiet)}
    if source is not None and "end_time" not in values:
        raise error("end_time_source_without_time")
    return values


def _auto_eased(entry: dict[str, Any], before: dict[str, Any]) -> None:
    """Fill Headache eased (end_time) from check-ins, unless the user set it.
    A recurrence (moderate or severe pain later) clears it again.

    before: the entry as it was. A stored time stays when this change has
    nothing to do with it: older versions filled it in by a looser rule, and
    what's stored isn't rewritten.
    """
    if entry.get("end_time_source") not in (None, END_CHECKIN):
        return
    eased = eased_from_checkins(entry)
    stored = entry["fields"].get("end_time")
    if stored and eased == eased_from_checkins(before) and not _pain_after(entry, stored):
        return
    if eased is None:
        entry["fields"].pop("end_time", None)
        entry["end_time_source"] = None
    else:
        entry["fields"]["end_time"] = eased
        entry["end_time_source"] = END_CHECKIN


def _pain_after(entry: dict[str, Any], when: str) -> bool:
    """Whether a check-in with moderate or severe pain came after a time."""
    since = dt_util.parse_datetime(when)
    return any(
        item["pain"] not in EASED_PAIN and dt_util.parse_datetime(item["time"]) > since
        for item in entry.get("checkins", [])
    )


def _local_time(value: str) -> str:
    return dt_util.as_local(dt_util.parse_datetime(value)).strftime("%H:%M")


def summary(entry: dict[str, Any]) -> str:
    """A short, plain summary: severity, medications and aura end, in local
    time. Never coordinates, the city or snapshot values."""
    parts: list[str] = []
    severity = entry["fields"].get("headache_severity")
    if severity is not None:
        parts.append(f"Severity {severity}/10")
    if entry["medications"]:
        taken = ", ".join(
            f"{item['name']} {_local_time(item['time'])}" for item in entry["medications"]
        )
        parts.append(f"Medication: {taken}")
    if entry.get("aura_end"):
        parts.append(f"Aura ended {_local_time(entry['aura_end'])}")
    if not parts:
        parts.append("No severity or medication recorded")
    if entry["status"] == STATUS_OPEN:
        parts.append("In progress")
    return "; ".join(parts)


def conditions(entry: dict[str, Any]) -> str:
    """Whether the conditions at onset were recorded, and if not, why."""
    if entry.get("snapshot"):
        return "recorded"
    return f"not recorded: {entry.get('snapshot_reason') or 'unknown reason'}"


def local_iso(value: str | None) -> str | None:
    """A stored UTC time as Home Assistant's local time, ISO with the offset."""
    if not value:
        return None
    return dt_util.as_local(dt_util.parse_datetime(value)).isoformat()
