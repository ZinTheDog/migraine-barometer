"""Actions for logging an attack.

Registered once in async_setup, as Home Assistant's quality rules ask.
Each action targets a person through one of that person's entities,
normally "Attack in progress" (binary_sensor.<name>_attack_in_progress).
The target picker only offers this integration's entities; any entity of
the person's device identifies the same person.

Every action returns the entry's ID (and status) as response data.

When a signed-in user calls one, Home Assistant's own permissions are
checked first (_async_check_permission): control of the person's "Attack
in progress" entity to change the log, read to list or export it. Normal
accounts have both for everyone; read-only accounts can only read.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
import hashlib
import json
from typing import Any, Final

import voluptuous as vol

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.target import (
    TargetSelection,
    async_extract_referenced_entity_ids,
)
from homeassistant.util import dt as dt_util


from . import dashboard, download, export
from .checkins import (
    BACK_TO_NORMAL,
    END_SOURCES_FROM_USER,
    FUNCTION,
    KINDS,
    NOTE_MAX_LENGTH,
    PAIN,
    quiet_hours,
)
from .city import CITY_KEYS
from .const import DOMAIN
from .log import (
    REQUEST_KEEP,
    STATUS_DELETED,
    STATUS_OPEN,
    STATUS_SAVED,
    as_utc,
    check_not_future,
    conditions,
    error,
    local_iso,
    summary,
)
from .log_fields import CONF_MEDICATIONS, FIELDS, TIME, medication_list
from .snapshot import ON_TIME, build_snapshot

SERVICE_START: Final = "start"
SERVICE_MEDICATION: Final = "medication"
SERVICE_AURA_ENDED: Final = "aura_ended"
SERVICE_UPDATE: Final = "update"
SERVICE_SAVE: Final = "save"
SERVICE_DISCARD: Final = "discard"
SERVICE_EDIT_ENTRY: Final = "edit_entry"
SERVICE_ADD_ENTRY: Final = "add_entry"
SERVICE_DELETE_ENTRY: Final = "delete_entry"
SERVICE_LIST_ENTRIES: Final = "list_entries"
SERVICE_EXPORT_CSV: Final = "export_csv"
SERVICE_GET_DASHBOARD: Final = "get_dashboard"
SERVICE_ADD_MEDICATION: Final = "add_medication"
SERVICE_CONCLUDE: Final = "conclude"
SERVICE_REOPEN: Final = "reopen"
SERVICE_CHECK_IN: Final = "check_in"
SERVICE_ADD_DOSE: Final = "add_dose"
ATTR_CALM_THEME: Final = "calm_theme"
DASHBOARD_TITLE: Final = "Migraine Barometer dashboard"

ATTR_ONSET: Final = "onset"
ATTR_NAME: Final = "name"
ATTR_TIME: Final = "time"
ATTR_ENTRY_ID: Final = "entry_id"
ATTR_AURA_END: Final = "aura_end"
ATTR_MEDICATIONS: Final = "medications"
ATTR_CLEAR: Final = "clear"
ATTR_START: Final = "start"
ATTR_END: Final = "end"
ATTR_PEOPLE: Final = "people"
ATTR_STATUS: Final = "status"
ATTR_LIMIT: Final = "limit"
ATTR_END_TIME_SOURCE: Final = "end_time_source"
ATTR_PAIN: Final = "pain"
ATTR_FUNCTION: Final = "function"
ATTR_BACK_TO_NORMAL: Final = "back_to_normal"
ATTR_NOTE: Final = "note"
ATTR_KIND: Final = "kind"
ATTR_REQUEST_ID: Final = "request_id"
ATTR_REQUEST_AGE: Final = "request_age"
ATTR_REQUEST_ENTRY: Final = "request_entry"
ATTR_REQUEST_UPDATED: Final = "request_updated"

_FIELD_SCHEMA: Final = {
    vol.Optional(field.key): cv.datetime if field.validator == TIME else field.validator
    for field in FIELDS
}
_MEDICATIONS: Final = vol.All(
    cv.ensure_list,
    [
        vol.Schema(
            {
                vol.Required(ATTR_NAME): vol.All(cv.string, vol.Length(min=1, max=100)),
                vol.Optional(ATTR_TIME): cv.datetime,
            }
        )
    ],
)
CLEARABLE: Final = (ATTR_AURA_END, ATTR_MEDICATIONS, *(field.key for field in FIELDS))
_END_SOURCE: Final = {vol.Optional(ATTR_END_TIME_SOURCE): vol.In(END_SOURCES_FROM_USER)}
_ENTRY_SCHEMA: Final = {
    **_END_SOURCE,
    vol.Optional(ATTR_AURA_END): cv.datetime,
    vol.Optional(ATTR_MEDICATIONS): _MEDICATIONS,
    **_FIELD_SCHEMA,
}
# A date alone means the whole local day.
_DAY_OR_TIME: Final = vol.Any(cv.date, cv.datetime)
_RANGE_SCHEMA: Final = {
    # Optional: nobody picked means everyone.
    vol.Optional(ATTR_PEOPLE): cv.entity_ids,
    **cv.ENTITY_SERVICE_FIELDS,
    vol.Optional(ATTR_START): _DAY_OR_TIME,
    vol.Optional(ATTR_END): _DAY_OR_TIME,
}

# For the card, on every action that changes the log (add_medication, which
# adds a name only once anyway, isn't one). Not in services.yaml: automations
# and scripts don't need them.
_REQUEST: Final = {
    # A new one for each tap that saves something; sending the same save
    # again reuses it, and it's applied once (AttackLog.async_once).
    vol.Optional(ATTR_REQUEST_ID): vol.All(cv.string, vol.Match(r"[\w-]{16,64}\Z")),
    # Seconds since that tap, for a save sent again: "now" is the tap. A
    # number of seconds, so the phone's clock doesn't have to be right.
    vol.Optional(ATTR_REQUEST_AGE): vol.All(
        vol.Coerce(int), vol.Range(min=0, max=int(REQUEST_KEEP.total_seconds()))
    ),
    # The entry the person was looking at. If the action would now change
    # another one (that log was closed or deleted since), it's refused. For
    # start: the one that was in progress, which it concludes, also if it's
    # open ("": none).
    vol.Optional(ATTR_REQUEST_ENTRY): cv.string,
}
# Actions that go to the open entry, and to the newest that isn't concluded.
_TO_OPEN: Final = {
    SERVICE_MEDICATION, SERVICE_AURA_ENDED, SERVICE_UPDATE, SERVICE_SAVE, SERVICE_DISCARD
}
_TO_CURRENT: Final = {SERVICE_CONCLUDE, SERVICE_CHECK_IN, SERVICE_ADD_DOSE}


def _log_schema(fields: dict[Any, Any]) -> Any:
    return cv.make_entity_service_schema({**fields, **_REQUEST})


SCHEMAS: Final = {
    SERVICE_START: _log_schema(
        {vol.Optional(ATTR_ONSET): cv.datetime}
    ),
    SERVICE_MEDICATION: _log_schema(
        {
            vol.Required(ATTR_NAME): vol.All(cv.string, vol.Length(min=1, max=100)),
            vol.Optional(ATTR_TIME): cv.datetime,
        }
    ),
    SERVICE_AURA_ENDED: _log_schema(
        {vol.Optional(ATTR_TIME): cv.datetime}
    ),
    SERVICE_UPDATE: _log_schema({**_FIELD_SCHEMA, **_END_SOURCE}),
    SERVICE_SAVE: _log_schema({}),
    SERVICE_DISCARD: _log_schema({}),
    SERVICE_EDIT_ENTRY: _log_schema(
        {
            vol.Required(ATTR_ENTRY_ID): cv.string,
            vol.Optional(ATTR_ONSET): cv.datetime,
            vol.Optional(ATTR_CLEAR): vol.All(cv.ensure_list, [vol.In(CLEARABLE)]),
            # The entry's "updated" time the edit was made from. If it has
            # changed since, the edit is refused, so it can't undo that change.
            vol.Optional(ATTR_REQUEST_UPDATED): cv.datetime,
            **_ENTRY_SCHEMA,
        }
    ),
    SERVICE_ADD_ENTRY: _log_schema(
        {vol.Required(ATTR_ONSET): cv.datetime, **_ENTRY_SCHEMA}
    ),
    SERVICE_DELETE_ENTRY: _log_schema(
        {vol.Required(ATTR_ENTRY_ID): cv.string}
    ),
    SERVICE_LIST_ENTRIES: vol.Schema(
        {
            **_RANGE_SCHEMA,
            vol.Optional(ATTR_STATUS): vol.In([STATUS_SAVED, STATUS_OPEN]),
            vol.Optional(ATTR_LIMIT): vol.All(vol.Coerce(int), vol.Range(min=1)),
        }
    ),
    SERVICE_EXPORT_CSV: vol.Schema(_RANGE_SCHEMA),
    SERVICE_ADD_MEDICATION: cv.make_entity_service_schema(
        {
            vol.Required(ATTR_NAME): vol.All(
                cv.string, vol.Strip, vol.Length(min=1, max=100)
            ),
        }
    ),
    SERVICE_CONCLUDE: _log_schema({}),
    SERVICE_REOPEN: _log_schema({vol.Optional(ATTR_ENTRY_ID): cv.string}),
    SERVICE_CHECK_IN: _log_schema(
        {
            vol.Required(ATTR_PAIN): vol.In(PAIN),
            vol.Required(ATTR_FUNCTION): vol.In(FUNCTION),
            vol.Optional(ATTR_KIND): vol.In(KINDS),
            vol.Optional(ATTR_BACK_TO_NORMAL): vol.In(BACK_TO_NORMAL),
            vol.Optional(ATTR_NOTE): vol.All(cv.string, vol.Length(max=NOTE_MAX_LENGTH)),
        }
    ),
    SERVICE_ADD_DOSE: _log_schema(
        {
            # For the card: this entry, instead of the newest not concluded.
            vol.Optional(ATTR_ENTRY_ID): cv.string,
            vol.Required(ATTR_NAME): vol.All(cv.string, vol.Length(min=1, max=100)),
            vol.Optional(ATTR_TIME): cv.datetime,
        }
    ),
    SERVICE_GET_DASHBOARD: vol.Schema(
        {
            vol.Optional(ATTR_PEOPLE): cv.entity_ids,
            **cv.ENTITY_SERVICE_FIELDS,
            vol.Optional(ATTR_CALM_THEME, default=False): cv.boolean,
        }
    ),
}


def _people_of(hass: HomeAssistant, entity_ids: set[str]) -> set[tuple[str, str]]:
    """(place entry ID, person sub-entry ID) for each person's entity."""
    registry = er.async_get(hass)
    people: set[tuple[str, str]] = set()
    for entity_id in entity_ids:
        entity = registry.async_get(entity_id)
        if (
            entity is None
            or entity.platform != DOMAIN
            or entity.config_entry_id is None
            or entity.config_subentry_id is None
        ):
            raise error("not_a_person", entity_id=entity_id)
        people.add((entity.config_entry_id, entity.config_subentry_id))
    return people


def _loaded(hass: HomeAssistant, entry_id: str) -> Any:
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        raise error("not_loaded")
    return entry


def may(hass: HomeAssistant, user: User, person: str, policy: str) -> bool:
    """Whether the user may read or control a person's log: the same as for
    their Attack in progress entity, whichever entity was targeted."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{person}_attack_in_progress"
    )
    if entity_id is None:
        return user.permissions.access_all_entities(policy)
    return user.permissions.check_entity(entity_id, policy)


def _picked(hass: HomeAssistant, call: ServiceCall) -> set[str]:
    """The entities picked in "people" or as the target."""
    picked = set(call.data.get(ATTR_PEOPLE, []))
    if any(key in call.data for key in cv.ENTITY_SERVICE_FIELDS):
        selected = async_extract_referenced_entity_ids(hass, TargetSelection(call.data))
        picked |= selected.referenced | selected.indirectly_referenced
    return picked


async def _async_check_permission(call: ServiceCall, policy: str) -> None:
    """Refuse a user who may not do this to every person the call selects.

    Calls without a user (automations, scripts, the integration itself) are
    trusted, as Home Assistant does for its own actions. With nobody picked
    an action covers everyone, including people since removed, so it needs
    access to all entities.
    """
    if call.context.user_id is None:
        return
    user = await call.hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise UnknownUser(context=call.context, permission=policy)
    if picked := _picked(call.hass, call):
        allowed = all(
            may(call.hass, user, person, policy)
            for _, person in _people_of(call.hass, picked)
        )
    else:
        allowed = user.permissions.access_all_entities(policy)
    if not allowed:
        raise Unauthorized(context=call.context, permission=policy)


def _person(hass: HomeAssistant, call: ServiceCall) -> tuple[Any, str]:
    """The place entry and the person's sub-entry ID that the call targets."""
    selected = async_extract_referenced_entity_ids(hass, TargetSelection(call.data))
    people = _people_of(hass, selected.referenced | selected.indirectly_referenced)
    if len(people) != 1:
        raise error("one_person")
    ((entry_id, person),) = people
    return _loaded(hass, entry_id), person


def _changes(call: ServiceCall) -> dict[str, Any]:
    """The entry changes in an edit_entry or add_entry call."""
    return {
        "onset": call.data.get(ATTR_ONSET),
        "aura_end": call.data.get(ATTR_AURA_END),
        "medications": call.data.get(ATTR_MEDICATIONS),
        "fields": {f.key: call.data[f.key] for f in FIELDS if f.key in call.data},
        "clear": list(call.data.get(ATTR_CLEAR, [])),
        "end_time_source": call.data.get(ATTR_END_TIME_SOURCE),
    }


def _range(call: ServiceCall) -> tuple[datetime | None, datetime | None]:
    """The start and end of a date range, in UTC; a date is a whole local day."""

    def edge(value: Any, end: bool) -> datetime | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            return as_utc(value)
        day = dt_util.start_of_local_day(value)
        return dt_util.as_utc(day + timedelta(days=1) if end else day)

    return edge(call.data.get(ATTR_START), False), edge(call.data.get(ATTR_END), True)


def _selected_people(
    hass: HomeAssistant, call: ServiceCall
) -> list[tuple[Any, set[str] | None]]:
    """(place entry, people or None for all) for list_entries and export_csv.

    People are picked in the optional "people" field (any number of
    people's entities; a target is accepted too, for automations). With
    none picked, everyone.
    """
    if picked := _picked(hass, call):
        by_place: dict[str, set[str]] = {}
        for entry_id, person in _people_of(hass, picked):
            by_place.setdefault(entry_id, set()).add(person)
        return [(_loaded(hass, entry_id), people) for entry_id, people in by_place.items()]
    return [
        (entry, None)
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
    ]


def _now(call: ServiceCall) -> datetime:
    """When the person tapped: now, or earlier for a save sent again."""
    return dt_util.utcnow() - timedelta(seconds=call.data.get(ATTR_REQUEST_AGE, 0))


def _response(entry: dict[str, Any]) -> ServiceResponse:
    return {"entry_id": entry["id"], "status": entry["status"]}


async def _async_start(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    onset = check_not_future(call.data.get(ATTR_ONSET) or _now(call), "onset")
    data = entry.runtime_data
    snapshot = build_snapshot(
        data.weather.data, dict(entry.options), data.people[person], onset
    )
    return _response(
        await data.log.async_start(
            person, onset, snapshot, call.data.get(ATTR_REQUEST_ENTRY)
        )
    )


async def _async_medication(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    when = call.data.get(ATTR_TIME) or _now(call)
    return _response(
        await entry.runtime_data.log.async_medication(person, call.data[ATTR_NAME], when)
    )


async def _async_aura_ended(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    when = call.data.get(ATTR_TIME) or _now(call)
    return _response(await entry.runtime_data.log.async_aura_ended(person, when))


async def _async_update(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    values = {field.key: call.data[field.key] for field in FIELDS if field.key in call.data}
    if not values and ATTR_END_TIME_SOURCE not in call.data:
        raise error("nothing_to_update")
    settings = dict(entry.subentries[person].data)
    return _response(
        await entry.runtime_data.log.async_update(
            person,
            settings,
            values,
            call.data.get(ATTR_END_TIME_SOURCE),
            quiet_hours(settings),
            _now(call),
        )
    )


async def _async_save(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    return _response(await entry.runtime_data.log.async_save(person))


async def _async_conclude(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    concluded = await entry.runtime_data.log.async_conclude(person)
    return {**_response(concluded), "concluded_at": local_iso(concluded["concluded_at"])}


async def _async_reopen(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    quiet = quiet_hours(dict(entry.subentries[person].data))
    return _response(
        await entry.runtime_data.log.async_reopen(
            person, quiet, call.data.get(ATTR_ENTRY_ID)
        )
    )


async def _async_check_in(call: ServiceCall) -> ServiceResponse:
    """A check-in on the newest entry that isn't concluded. Without a kind,
    the check-in that's due now (or "manual")."""
    entry, person = _person(call.hass, call)
    quiet = quiet_hours(dict(entry.subentries[person].data))
    logged, item = await entry.runtime_data.log.async_check_in(
        person,
        quiet,
        call.data[ATTR_PAIN],
        call.data[ATTR_FUNCTION],
        kind=call.data.get(ATTR_KIND),
        back_to_normal=call.data.get(ATTR_BACK_TO_NORMAL),
        note=call.data.get(ATTR_NOTE),
        now=_now(call),
    )
    return {**_response(logged), "check_in": {**item, "time": local_iso(item["time"])}}


async def _async_add_dose(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    when = call.data.get(ATTR_TIME) or _now(call)
    return _response(
        await entry.runtime_data.log.async_add_dose(
            person, call.data[ATTR_NAME], when, call.data.get(ATTR_ENTRY_ID)
        )
    )


async def _async_discard(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    discarded = await entry.runtime_data.log.async_discard(person)
    # Deleted from storage, not kept with a status: health data the user
    # threw away isn't kept.
    return {"entry_id": discarded["id"], "status": STATUS_DELETED}


async def _async_edit_entry(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    settings = dict(entry.subentries[person].data)
    edited = await entry.runtime_data.log.async_edit(
        person,
        call.data[ATTR_ENTRY_ID],
        settings,
        quiet=quiet_hours(settings),
        now=_now(call),
        **_changes(call),
    )
    return _response(edited)


async def _async_add_entry(call: ServiceCall) -> ServiceResponse:
    """A past attack. A snapshot only if the onset is within the last hour;
    otherwise none (never made-up values), and the entry says why."""
    entry, person = _person(call.hass, call)
    onset = check_not_future(call.data[ATTR_ONSET], "onset")
    data = entry.runtime_data
    snapshot = None
    if dt_util.utcnow() - onset <= ON_TIME:
        snapshot = build_snapshot(
            data.weather.data, dict(entry.options), data.people[person], onset
        )
    settings = dict(entry.subentries[person].data)
    added = await data.log.async_add(
        person, settings, snapshot, quiet=quiet_hours(settings), **_changes(call)
    )
    return _response(added)


async def _async_delete_entry(call: ServiceCall) -> ServiceResponse:
    entry, person = _person(call.hass, call)
    deleted = await entry.runtime_data.log.async_delete(person, call.data[ATTR_ENTRY_ID])
    return {"entry_id": deleted["id"], "status": STATUS_DELETED}


def _found(
    hass: HomeAssistant,
    call: ServiceCall,
    selection: list[tuple[Any, set[str] | None]] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, str], list[str] | None]:
    """Matching entries, people's names by ID, and the picked people's names
    (None for everyone)."""
    start, end = _range(call)
    entries: list[dict[str, Any]] = []
    names: dict[str, str] = {}
    picked: list[str] | None = None
    if selection is None:
        selection = _selected_people(hass, call)
    for place, people in selection:
        names.update({sid: sub.title for sid, sub in place.subentries.items()})
        entries.extend(place.runtime_data.log.find(people, start, end))
    if all(people is not None for _, people in selection):
        picked = sorted(names[p] for _, people in selection for p in people or ())
    return sorted(entries, key=lambda e: e["onset"]), names, picked


async def _async_list_entries(call: ServiceCall) -> ServiceResponse:
    """Oldest first. Optional status (saved or open) and limit (keeps the
    newest entries, still oldest first), so the card needn't fetch years of
    entries to show ten."""
    entries, names, _ = _found(call.hass, call)
    if (status := call.data.get(ATTR_STATUS)) is not None:
        entries = [item for item in entries if item["status"] == status]
    if (limit := call.data.get(ATTR_LIMIT)) is not None:
        entries = entries[-limit:]
    return {
        "entries": [
            {
                "entry_id": item["id"],
                "person": names.get(item["person"], export.REMOVED_PERSON),
                "onset": local_iso(item["onset"]),
                "status": item["status"],
                "concluded_at": local_iso(item.get("concluded_at")),
                "conditions": conditions(item),
                "has_notes": bool(item["fields"].get("notes")),
                "summary": summary(item),
            }
            for item in entries
        ]
    }


async def async_export(
    hass: HomeAssistant,
    entries: list[dict[str, Any]],
    names: dict[str, str],
    person_names: list[str] | None,
    user_id: str | None,
) -> ServiceResponse:
    """Write the CSV, then tell the user where it is.

    When a signed-in user asked (an action or a button press from the
    app, not an automation), the notification and the response also hold
    a short-lived signed download link.
    """
    path = await export.async_write(hass, entries, names, person_names)
    relative = export.EXPORT_FOLDER / path.name
    response: dict[str, Any] = {"file": str(relative), "rows": len(entries)}
    where = (
        f"Saved {len(entries)} entries to `{relative}` in Home Assistant's "
        "media folder."
    )
    if any((item.get("snapshot") or {}).get(key) for item in entries for key in CITY_KEYS):
        where += " It names the city, state or country of some attacks."
    if user_id is None:
        message = (
            f"{where} No download link was made because no signed-in user "
            "asked for this export (for example, an automation ran it). "
            "Press Export to CSV in the app for a link, or open the file "
            "with a file-access app (Settings > Apps, such as File editor "
            "or Samba share)."
        )
        download.async_notify(hass, message, None)
    else:
        link = download.signed_link(hass, path)
        expires = dt_util.now() + download.LINK_LIFETIME
        until = expires.strftime("%H:%M")
        response["url"] = link
        response["link_expires"] = expires.isoformat()
        # target="_blank" so the app opens the file rather than treating the
        # link as one of its own pages.
        message = (
            f'{where}\n\nYour file is ready. Tap **<a href="{link}" '
            f'target="_blank">Download</a>** (works until {until}).\n\n'
            "The link works only for you, while you're signed in. The file "
            "isn't shared on the web in any other way."
        )
        expired = f"{where}\n\nLink expired — press Export to CSV again."
        download.async_notify(hass, message, expired)
    return response


@callback
def remember_export(hass: HomeAssistant, controls: Any, result: dict[str, Any]) -> None:
    """Show an export on the person's Last export and Download ready, and
    refresh them when the link expires. In memory only (controls.py)."""
    controls.last_export = {"at": dt_util.utcnow(), **result}
    if "url" in result:
        download.async_at_expiry(hass, controls.log.notify)
    controls.log.notify()


async def _async_export_csv(call: ServiceCall) -> ServiceResponse:
    """Like the person's Export to CSV button when a signed-in user exports
    exactly one person: that person's Last export and Download
    ready show the result, so the link survives a page reload. A file of
    several people or everyone isn't one person's export, so it changes no
    person's Last export; the notification and the response still have
    the link."""
    hass = call.hass
    selection = _selected_people(hass, call)
    entries, names, picked = _found(hass, call, selection)
    user_id = call.context.user_id
    result = await async_export(hass, entries, names, picked, user_id)
    if user_id is not None and len(selection) == 1:
        place, people = selection[0]
        if people is not None and len(people) == 1:
            (person,) = people
            remember_export(hass, place.runtime_data.controls[person], result)
    return result


async def async_get_dashboard(
    hass: HomeAssistant,
    places: list[tuple[Any, set[str] | None]],
    calm: bool,
    user_id: str | None = None,
) -> ServiceResponse:
    """Make the dashboard YAML; show it in a notification too, where it's
    easy to find without Developer tools.

    The YAML is long, so when a signed-in user asked, the notification also
    has a short-lived signed Download link to it as a file, the
    same mechanism as CSV exports.
    """
    text, names = await dashboard.async_dashboard(hass, places, calm)
    path = await export.async_write_dashboard(hass, text)
    response: dict[str, Any] = {
        "yaml": text,
        "people": names,
        "file": str(export.DASHBOARD_FOLDER / path.name),
    }
    who = f"Dashboard for {', '.join(names) or 'nobody yet'}. {dashboard.NOTE}"
    steps = (
        "Then: Settings > Dashboards > Add dashboard > New dashboard from "
        "scratch, open it, pencil > three dots > Raw configuration editor, "
        "paste over what's there, and Save. This is easiest on a computer."
    )
    box = f"```yaml\n{text}```"
    if user_id is None:
        message = f"{who} Copy everything in the box below. {steps}\n\n{box}"
        download.async_notify(
            hass, message, None,
            notification_id=download.DASHBOARD_NOTIFICATION_ID, title=DASHBOARD_TITLE,
        )
        return response
    link = download.signed_dashboard_link(hass)
    expires = dt_util.now() + download.LINK_LIFETIME
    response["url"] = link
    response["link_expires"] = expires.isoformat()
    message = (
        f'{who} Tap **<a href="{link}" target="_blank">Download</a>** '
        f"(works until {expires.strftime('%H:%M')}) to save "
        f"`{export.DASHBOARD_FILE}`, open it and copy everything in it; or "
        f"copy everything in the box below. {steps}\n\n{box}"
    )
    expired = (
        f"{who} Download link expired — press Get dashboard again for a new "
        f"one, or copy everything in the box below. {steps}\n\n{box}"
    )
    download.async_notify(
        hass, message, expired,
        notification_id=download.DASHBOARD_NOTIFICATION_ID, title=DASHBOARD_TITLE,
    )
    return response


async def _async_add_medication(call: ServiceCall) -> ServiceResponse:
    """Add a name to the person's medication list, unless it's already
    there (ignoring case). Doesn't reload the place, so it's safe during an
    attack (see _async_entry_updated in __init__.py)."""
    entry, person = _person(call.hass, call)
    name = call.data[ATTR_NAME]
    # The list is stored as comma-separated text (the setup form's format).
    if "," in name:
        raise error("medication_name_comma")
    subentry = entry.subentries[person]
    current = medication_list(subentry.data)
    if any(item.casefold() == name.casefold() for item in current):
        return {"medications": current, "added": False}
    medications = [*current, name]
    call.hass.config_entries.async_update_subentry(
        entry,
        subentry,
        data={**subentry.data, CONF_MEDICATIONS: ", ".join(medications)},
    )
    return {"medications": medications, "added": True}


async def _async_get_dashboard(call: ServiceCall) -> ServiceResponse:
    return await async_get_dashboard(
        call.hass,
        _selected_people(call.hass, call),
        call.data[ATTR_CALM_THEME],
        call.context.user_id,
    )


HANDLERS: Final = {
    SERVICE_START: _async_start,
    SERVICE_MEDICATION: _async_medication,
    SERVICE_AURA_ENDED: _async_aura_ended,
    SERVICE_UPDATE: _async_update,
    SERVICE_SAVE: _async_save,
    SERVICE_DISCARD: _async_discard,
    SERVICE_EDIT_ENTRY: _async_edit_entry,
    SERVICE_ADD_ENTRY: _async_add_entry,
    SERVICE_DELETE_ENTRY: _async_delete_entry,
    SERVICE_LIST_ENTRIES: _async_list_entries,
    SERVICE_EXPORT_CSV: _async_export_csv,
    SERVICE_GET_DASHBOARD: _async_get_dashboard,
    SERVICE_ADD_MEDICATION: _async_add_medication,
    SERVICE_CONCLUDE: _async_conclude,
    SERVICE_REOPEN: _async_reopen,
    SERVICE_CHECK_IN: _async_check_in,
    SERVICE_ADD_DOSE: _async_add_dose,
}

# Actions that only read the log; every other one changes something.
READ_ONLY: Final = {SERVICE_LIST_ENTRIES, SERVICE_EXPORT_CSV, SERVICE_GET_DASHBOARD}


async def _async_once(
    name: str, handler: Callable[[ServiceCall], Awaitable[ServiceResponse]], call: ServiceCall
) -> ServiceResponse:
    """The handler; with a request ID, only the first time it's used."""
    if (request_id := call.data.get(ATTR_REQUEST_ID)) is None:
        return await handler(call)
    place, person = _person(call.hass, call)
    log = place.runtime_data.log

    async def apply() -> None:
        entry_id = call.data.get(ATTR_ENTRY_ID)
        if (seen := call.data.get(ATTR_REQUEST_UPDATED)) is not None:
            if log.get_entry(person, entry_id)["updated"] != as_utc(seen).isoformat():
                raise error("entry_changed")
        wanted = call.data.get(ATTR_REQUEST_ENTRY)
        if name == SERVICE_START and wanted is not None:
            # The one the person saw in progress ("": none). Never conclude
            # another one, started and saved elsewhere since.
            current = log.current_entry(person)
            if current is not None and current["id"] != wanted:
                raise error("attack_changed" if log.open_entry(person) is None else "already_open")
        elif entry_id is None and wanted is not None:
            found = (
                log.open_entry(person) if name in _TO_OPEN
                else log.current_entry(person) if name in _TO_CURRENT
                else {"id": wanted}
            )
            if found is None or found["id"] != wanted:
                raise error("attack_changed")
        await handler(call)

    ignored = {
        ATTR_REQUEST_ID, ATTR_REQUEST_AGE, ATTR_REQUEST_ENTRY, ATTR_REQUEST_UPDATED,
        *map(str, cv.ENTITY_SERVICE_FIELDS),
    }
    content = {key: value for key, value in call.data.items() if key not in ignored}
    digest = hashlib.sha256(json.dumps(content, sort_keys=True, default=str).encode())
    return await log.async_once(request_id, person, name, digest.hexdigest(), apply)


def _checked(
    name: str, handler: Callable[[ServiceCall], Awaitable[ServiceResponse]]
) -> Callable[[ServiceCall], Awaitable[ServiceResponse]]:
    """The handler, after checking the calling user's permissions."""
    policy = POLICY_READ if name in READ_ONLY else POLICY_CONTROL

    async def handle(call: ServiceCall) -> ServiceResponse:
        await _async_check_permission(call, policy)
        return await _async_once(name, handler, call)

    return handle


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the logging actions."""
    for name, handler in HANDLERS.items():
        hass.services.async_register(
            DOMAIN,
            name,
            _checked(name, handler),
            schema=SCHEMAS[name],
            supports_response=SupportsResponse.OPTIONAL,
        )
