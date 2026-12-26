"""Websocket commands for the custom card.

Read-only commands, alongside the actions:

- migraine_barometer/people: each person's settings and the fields of
  their enabled groups, from log_fields.py.
- migraine_barometer/entry: one entry's full data, for History editing.
- migraine_barometer/subscribe: a push naming the entry IDs whenever a
  person's log changes.

All changes still go through the actions. Like list_entries, these need
Home Assistant's read permission for the person's "Attack in progress"
entity (for a place, the entity asked about), not an admin. Every ordinary
account has it for everyone, read-only accounts included, so any signed-in
user can read every person's entries.

They never return coordinates, the city or the conditions snapshot's values;
only whether conditions were recorded.
"""

from __future__ import annotations

from typing import Any, Final

import voluptuous as vol

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from homeassistant.util import dt as dt_util

from .checkins import (
    CONF_QUIET_END,
    CONF_QUIET_START,
    Quiet,
    check_in_due,
    next_check_in,
    quiet_hours,
)
from .const import DOMAIN, SIGNAL_FORECAST_CHANGED, SUBENTRY_TYPE_PERSON
from .forecast_api import forecast_reply, forecast_state
from .log import SIGNAL_LOG_CHANGED, conditions, local_iso, summary
from .log_fields import (
    FIELDS,
    GROUPS,
    TIME,
    enabled_groups,
    medication_list,
)
from .services import _loaded, _people_of, may

ATTACK_KEY: Final = "attack_in_progress"

# Error codes the card can rely on.
ERR_NOT_A_PERSON: Final = "not_a_person"
ERR_NOT_FOUND: Final = "not_found"
ERR_NOT_LOADED: Final = "not_loaded"


@callback
def async_setup_websocket(hass: HomeAssistant) -> None:
    """Register the card's commands (once, not per place)."""
    websocket_api.async_register_command(hass, ws_people)
    websocket_api.async_register_command(hass, ws_entry)
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_forecast)
    websocket_api.async_register_command(hass, ws_subscribe_forecast)


def _person_of(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, entity_id: str
) -> tuple[Any, str]:
    """The loaded place and person sub-entry ID for one of a person's
    entities. Raises ServiceValidationError with the same keys as the
    actions (not_a_person, not_loaded), and Unauthorized (Home Assistant
    sends the card its usual "unauthorized") if the user may not read them."""
    ((entry_id, person),) = _people_of(hass, {entity_id})
    if not may(hass, connection.user, person, POLICY_READ):
        raise Unauthorized(entity_id=entity_id, permission=POLICY_READ)
    return _loaded(hass, entry_id), person


def _send_validation_error(
    connection: websocket_api.ActiveConnection, msg_id: int, err: ServiceValidationError
) -> None:
    code = {
        "not_a_person": ERR_NOT_A_PERSON,
        "not_loaded": ERR_NOT_LOADED,
        "entry_not_found": ERR_NOT_FOUND,
    }.get(err.translation_key or "", "invalid")
    placeholders = err.translation_placeholders or {}
    messages = {
        ERR_NOT_A_PERSON: f"{placeholders.get('entity_id')} isn't a person's entity "
        "from Migraine Barometer.",
        ERR_NOT_LOADED: "That person's place isn't loaded.",
        ERR_NOT_FOUND: "This person has no entry with that ID.",
    }
    connection.send_error(msg_id, code, messages.get(code, str(err)))


def _person_info(
    hass: HomeAssistant, place: Any, subentry_id: str, settings: dict[str, Any], name: str
) -> dict[str, Any]:
    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    attack_entity = entities.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{subentry_id}_{ATTACK_KEY}"
    )
    if attack_entity is not None:
        registered = entities.async_get(attack_entity)
        if registered is None or registered.disabled_by is not None:
            attack_entity = None
    device = devices.async_get_device_by_identifier(
        (DOMAIN, subentry_id), place.entry_id
    )
    groups = enabled_groups(settings)
    quiet = quiet_hours(settings)
    return {
        "subentry_id": subentry_id,
        "place_entry_id": place.entry_id,
        "name": name,
        "device_id": device.id if device else None,
        "attack_entity": attack_entity,
        "medications": medication_list(settings),
        # 2: the actions take a request_id, add_dose an entry_id, and edits a
        # request_updated. Older versions refuse what they don't know.
        "request_ids": 2,
        # start concludes a saved attack in the same step.
        "one_at_a_time": True,
        "groups": {group: group in groups for group in GROUPS},
        "fields": [field.metadata() for field in FIELDS if field.group in groups],
        CONF_QUIET_START: quiet[0].strftime("%H:%M"),
        CONF_QUIET_END: quiet[1].strftime("%H:%M"),
        **check_in_state(place.runtime_data.log, subentry_id, quiet),
    }


def _due(due: Any, entry_id: str) -> dict[str, Any] | None:
    return due.as_dict(entry_id) if due is not None else None


def check_in_state(log: Any, person: str, quiet: Quiet) -> dict[str, Any]:
    """The person's entry that isn't concluded, and its check-ins:
    the one due now and the next one (each {entry_id, kind, due_at}, or
    None)."""
    current = log.current_entry(person)
    if current is None:
        return {"current_entry_id": None, "check_in_due": None, "next_check_in": None}
    now = dt_util.utcnow()
    return {
        "current_entry_id": current["id"],
        "check_in_due": _due(check_in_due(current, quiet, now), current["id"]),
        "next_check_in": _due(next_check_in(current, quiet, now), current["id"]),
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/people"})
@callback
def ws_people(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Every person in every loaded place that the user may read, with
    their settings and fields."""
    people = [
        _person_info(hass, place, subentry_id, dict(sub.data), sub.title)
        for place in hass.config_entries.async_loaded_entries(DOMAIN)
        for subentry_id, sub in place.subentries.items()
        if sub.subentry_type == SUBENTRY_TYPE_PERSON
        and may(hass, connection.user, subentry_id, POLICY_READ)
    ]
    connection.send_result(msg["id"], {"people": people})


def entry_data(item: dict[str, Any], quiet: Quiet) -> dict[str, Any]:
    """One entry for the card: times in local ISO with the offset; never
    the snapshot or coordinates, only whether conditions were recorded."""
    time_keys = {field.key for field in FIELDS if field.kind == TIME}
    now = dt_util.utcnow()
    return {
        "entry_id": item["id"],
        "status": item["status"],
        "onset": local_iso(item["onset"]),
        "aura_end": local_iso(item.get("aura_end")),
        "medications": [
            {"name": med["name"], "time": local_iso(med["time"])}
            for med in item["medications"]
        ],
        "fields": {
            key: local_iso(value) if key in time_keys else value
            for key, value in item["fields"].items()
        },
        "created": local_iso(item["created"]),
        "updated": local_iso(item["updated"]),
        "conditions": conditions(item),
        "summary": summary(item),
        "concluded_at": local_iso(item.get("concluded_at")),
        "concluded_by": item.get("concluded_by"),
        "end_time_source": item.get("end_time_source"),
        "checkins": [
            {**checkin, "time": local_iso(checkin["time"])}
            for checkin in item.get("checkins", [])
        ],
        "check_in_due": _due(check_in_due(item, quiet, now), item["id"]),
        "next_check_in": _due(next_check_in(item, quiet, now), item["id"]),
    }


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/entry",
        vol.Required("entity_id"): cv.entity_id,
        vol.Required("entry_id"): cv.string,
    }
)
@callback
def ws_entry(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One of a person's entries, in full (without the snapshot)."""
    try:
        place, person = _person_of(hass, connection, msg["entity_id"])
        item = place.runtime_data.log.get_entry(person, msg["entry_id"])
    except ServiceValidationError as err:
        _send_validation_error(connection, msg["id"], err)
        return
    quiet = quiet_hours(dict(place.subentries[person].data))
    connection.send_result(msg["id"], entry_data(item, quiet))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Required("entity_id"): cv.entity_id,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Push {"changed": [entry IDs], "current_entry_id", "check_in_due",
    "next_check_in"} whenever this person's log changes, including when a
    check-in becomes due.

    Follows the person through a reload of their place (the signal isn't
    tied to one AttackLog object). Stops when the card unsubscribes or the
    connection closes.
    """
    try:
        place, person = _person_of(hass, connection, msg["entity_id"])
    except ServiceValidationError as err:
        _send_validation_error(connection, msg["id"], err)
        return
    place_id = place.entry_id

    @callback
    def changed(entry_id: str, who: str, entry_ids: list[str]) -> None:
        if entry_id != place_id or who != person:
            return
        event: dict[str, Any] = {"changed": entry_ids}
        current = hass.config_entries.async_get_entry(place_id)
        if current is not None and hasattr(current, "runtime_data"):
            sub = current.subentries.get(person)
            quiet = quiet_hours(dict(sub.data) if sub is not None else {})
            event.update(check_in_state(current.runtime_data.log, person, quiet))
        connection.send_message(websocket_api.event_message(msg["id"], event))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_LOG_CHANGED, changed
    )
    connection.send_result(msg["id"])



def _target_of(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, entity_id: str
) -> tuple[Any, str | None]:
    """The loaded place, and the person's sub-entry ID (None for one of
    the place's own entities)."""
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform != DOMAIN or entity.config_entry_id is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="not_a_person",
            translation_placeholders={"entity_id": entity_id},
        )
    person = entity.config_subentry_id
    if not (
        may(hass, connection.user, person, POLICY_READ)
        if person is not None
        else connection.user.permissions.check_entity(entity_id, POLICY_READ)
    ):
        raise Unauthorized(entity_id=entity_id, permission=POLICY_READ)
    return _loaded(hass, entity.config_entry_id), person


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/forecast",
        vol.Required("entity_id"): cv.entity_id,
    }
)
@callback
def ws_forecast(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The forecast card's data for a person (any of their entities) or the
    place (any of its own entities)."""
    try:
        place, person = _target_of(hass, connection, msg["entity_id"])
    except ServiceValidationError as err:
        _send_validation_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], forecast_reply(hass, place, person))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe_forecast",
        vol.Required("entity_id"): cv.entity_id,
    }
)
@callback
def ws_subscribe_forecast(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Push {"forecast_time", "stale", "location", "history_status"} when
    any of them changes: a new forecast, the forecast going stale, the
    person leaving or coming home, or the history download finishing.
    The card then asks for migraine_barometer/forecast again."""
    try:
        place, person = _target_of(hass, connection, msg["entity_id"])
    except ServiceValidationError as err:
        _send_validation_error(connection, msg["id"], err)
        return
    place_id = place.entry_id
    last: dict[str, Any] = {"state": forecast_state(hass, place, person)}

    @callback
    def changed(entry_id: str) -> None:
        if entry_id != place_id:
            return
        current = hass.config_entries.async_get_entry(place_id)
        if current is None or not hasattr(current, "runtime_data"):
            return
        state = forecast_state(hass, current, person)
        if state != last["state"]:
            last["state"] = state
            connection.send_message(websocket_api.event_message(msg["id"], state))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_FORECAST_CHANGED, changed
    )
    connection.send_result(msg["id"])
