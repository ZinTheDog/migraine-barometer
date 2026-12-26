"""The city, state and country an attack started in (off unless a person
turns on "Save the city with each attack").

They come from the Home Assistant phone app's geocoded location sensor, on
the same device as the person's tracker. The phone has already worked them
out, so nothing is looked up here, no service is contacted and the phone
is never asked. Only these three names are read into the log: never the
street, postal code or full address, which the sensor also has.

They're saved only in the attack's snapshot and written to CSV exports.
They never go on an entity, in the calendar, in diagnostics or in logs.

Nothing is guessed. All three stay empty unless the sensor describes where
the person is now:

- At the place: the sensor's own position is within MATCH_KM of the
  place. How old it is doesn't matter then: a spot next to home is in the
  same city whenever the phone was there.
- Anywhere else: its position is within MATCH_KM of the tracker's, and the
  phone sent it within MAX_AGE and since Home Assistant started (on a
  restart, Home Assistant fills in the old value with a new time).

Attribute names, checked in the apps' source on 2026-12-24
(home-assistant/iOS GeocoderSensor.swift, home-assistant/android
GeocodeSensorManager.kt): "Locality", "Administrative Area", "Country" and
"Location" on iPhone, the same in lower case with underscores on Android.
An iPhone writes "N/A" for a part it doesn't know, Android null.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .travel import distance_km

if TYPE_CHECKING:
    from .person import Place

CONF_SAVE_CITY: Final = "save_city"
DEFAULT_SAVE_CITY: Final = False

# The snapshot's keys (and CSV columns), and the sensor attribute of each.
CITY_KEYS: Final = {
    "city": "locality",
    "state": "administrative_area",
    "country": "country",
}
# Our judgement: the same "about 1 km" the integration uses for a location
# everywhere else. A phone sends both positions from the same fix, so a
# bigger gap means the address is from somewhere it was before.
MATCH_KM: Final = 1.0
# The app's documentation says an iPhone that stays put still reports after
# "usually a couple hours", and sooner when it moves (Location > Location
# tracking when outside a Home Assistant zone). Silent for longer than that,
# it may have been offline on the way to somewhere else.
MAX_AGE: Final = timedelta(hours=2)
NAME_MAX_LENGTH: Final = 100

_PHONE_APP: Final = "mobile_app"
_SENSOR_ID: Final = "_geocoded_location"
_NOT_KNOWN: Final = ("", "n/a", "null", "none", STATE_UNKNOWN, STATE_UNAVAILABLE)
_STARTED: Final[HassKey[datetime]] = HassKey(f"{DOMAIN}_started")


@callback
def async_note_start(hass: HomeAssistant) -> None:
    """Remember when Home Assistant finished starting (once per run)."""

    @callback
    def started(_hass: HomeAssistant) -> None:
        hass.data[_STARTED] = dt_util.utcnow()

    async_at_started(hass, started)


def _sensor(hass: HomeAssistant, tracker: State) -> State | None:
    """The geocoded location sensor of the phone the tracker belongs to."""
    # A person entity names the tracker it's using now as its source.
    tracker_id = (
        tracker.attributes.get("source")
        if tracker.domain == "person"
        else tracker.entity_id
    )
    registry = er.async_get(hass)
    if not isinstance(tracker_id, str) or not (entry := registry.async_get(tracker_id)):
        return None
    if entry.platform != _PHONE_APP or entry.device_id is None:
        return None
    for item in er.async_entries_for_device(registry, entry.device_id):
        if (
            item.domain == "sensor"
            and item.platform == _PHONE_APP
            and item.unique_id.endswith(_SENSOR_ID)
        ):
            return hass.states.get(item.entity_id)
    return None


def _spot(attributes: Mapping[str, Any]) -> tuple[float, float] | None:
    location = attributes.get("location")
    if (
        not isinstance(location, (list, tuple))
        or len(location) != 2
        or any(isinstance(n, bool) or not isinstance(n, (int, float)) for n in location)
    ):
        return None
    return float(location[0]), float(location[1])


def _name(value: Any) -> str | None:
    if not isinstance(value, str) or (name := value.strip()).lower() in _NOT_KNOWN:
        return None
    return name[:NAME_MAX_LENGTH]


def city_now(
    hass: HomeAssistant,
    tracked_entity: str | None,
    place: Place,
    position: tuple[float, float] | None,
) -> dict[str, str]:
    """City, state and country where the person is now: those that are
    known, or none at all if it isn't sure. position: the tracker's."""
    tracker = hass.states.get(tracked_entity) if tracked_entity else None
    if tracker is None or tracker.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
        return {}
    sensor = _sensor(hass, tracker)
    if sensor is None or sensor.state == STATE_UNAVAILABLE:
        return {}
    attributes = {
        str(key).lower().replace(" ", "_"): value
        for key, value in sensor.attributes.items()
    }
    if (spot := _spot(attributes)) is None:
        return {}
    if place.contains(hass, tracker.state):
        here: tuple[float, float] | None = place.coordinates(hass)
    else:
        here = position
        started = hass.data.get(_STARTED)
        if (
            started is None
            or sensor.last_reported < started
            or dt_util.utcnow() - sensor.last_reported > MAX_AGE
        ):
            return {}
    if here is None:
        return {}
    gap = distance_km(*spot, *here)
    # Written this way round so that a NaN is refused too.
    if gap is None or not gap <= MATCH_KM:
        return {}
    found = {key: _name(attributes.get(name)) for key, name in CITY_KEYS.items()}
    return {key: name for key, name in found.items() if name is not None}
