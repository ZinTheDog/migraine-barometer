"""Where each person is, and their travel readings.

A person (config sub-entry) follows a person entity or a device_tracker.
Two separate things are worked out from it:

- Location: what the tracker says, in words. The place's name while in its
  zone, another zone's name, or "Away". With no tracker, or while the
  tracker is unknown, the person is assumed to be at the place, unless
  they were travelling.
- Travelling: on only when the tracker reports a position beyond the
  travel radius from the place (with hysteresis; see travel.py). Away
  readings follow Travelling, not Location, so a nearby zone still uses
  the place's data.

Home is the default unless there's evidence of travel. A tracker that goes
silent on a trip (phone off, flight mode) isn't evidence of coming home:
Travelling and the last spot are kept until it reports again.

Only the state and attributes Home Assistant already has are read, through
state-change listeners: the device is never asked for its location.
Coordinates are used only to measure the distance, pick a rounded spot (about 1 km)
and, if the person saves the city with each attack, check that the phone's
city is from the same spot (city.py). They're never shown, and stored only
rounded, in the log of an attack that starts while travelling. So after a restart during such a silence
Travelling is kept but the spot isn't known.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
import logging
from typing import Final

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    ATTR_LATITUDE,
    ATTR_LONGITUDE,
    STATE_HOME,
    STATE_NOT_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .city import CONF_SAVE_CITY, DEFAULT_SAVE_CITY, city_now
from .const import (
    AWAY_RELOCATE_INTERVAL,
    CONF_DEVICE_TRACKER,
    CONF_PERSON_ENTITY,
    DOMAIN,
    HOME_ZONE,
    LOCATION_AWAY,
    PRESSURE_CHANGE_WINDOWS,
    PRESSURE_RECOMPUTE_INTERVAL,
    SIGNAL_FORECAST_CHANGED,
    SOURCE_OPEN_METEO,
)
from .coordinator import LocationKey, OpenMeteoCoordinator, OpenMeteoPool, location_key
from .measures import SURFACE_PRESSURE, Reading, WeatherSnapshot, open_meteo_snapshot
from .travel import distance_km, is_travelling
from .windows import HOUR, Point, Series, change

_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Place:
    """The place a person belongs to: its name and the zone it covers."""

    name: str
    zone: str

    def contains(self, hass: HomeAssistant, tracker_state: str) -> bool:
        """Whether a person or device_tracker state means "in this zone".

        Trackers report "home" for zone.home and the zone's name for others.
        """
        if self.zone == HOME_ZONE:
            return tracker_state == STATE_HOME
        zone_state = hass.states.get(self.zone)
        return zone_state is not None and tracker_state == zone_state.name

    def coordinates(self, hass: HomeAssistant) -> tuple[float, float]:
        """The place's position: Home Assistant's home location for zone.home."""
        if self.zone != HOME_ZONE and (state := hass.states.get(self.zone)):
            return state.attributes[ATTR_LATITUDE], state.attributes[ATTR_LONGITUDE]
        return hass.config.latitude, hass.config.longitude


# Pressure where you are (0.2): the surface pressure a person is exposed
# to, following them from home to an away spot and back.
EXPERIENCED_KEY: Final = "pressure_where_you_are"
EXPERIENCED_HISTORY_HOURS: Final = max(PRESSURE_CHANGE_WINDOWS) + 1
SOURCE_RECORDED: Final = "Recorded by Pressure where you are"
AT_HOME: Final = "home"
AT_AWAY: Final = "away"


@dataclass(frozen=True, slots=True)
class Experienced:
    """The pressure a person is exposed to, and its changes.

    values holds "current" and "change_<h>h" for each pressure window, in
    hPa; None means not known, never 0. A window that started where the
    person is now comes from that source's own hourly record (gap-free);
    one that spans a move (home to away, or to a new away spot) comes
    from what this sensor recorded, so it includes the change from the
    move itself.
    """

    at: str  # AT_HOME or AT_AWAY
    # When the person arrived at this source (a timestamp); 0 when at
    # home with no record of being away.
    since: float
    values: dict[str, float | None]
    # Where each value came from.
    sources: dict[str, str] = field(default_factory=dict)
    open_meteo: bool = False


@dataclass(frozen=True, slots=True)
class PersonSnapshot:
    """A person's location, travel status and away readings at one moment."""

    location: str
    # True when no tracker reported where the person is (no tracker, or it
    # is unknown or unavailable), so they're assumed to be at the place.
    assumed: bool
    travelling: bool
    # Distance from the place in km, or None without a usable position.
    distance_km: float | None
    away: WeatherSnapshot | None
    # While travelling, the position rounded to about 1 km (2 decimals), for
    # the attack log's snapshot. Never shown on an entity. None at home.
    spot: LocationKey | None = None
    # Pressure where the person is, or None without a pressure source.
    experienced: Experienced | None = None
    # Away with no position to go by (a tracker that says not_home without
    # GPS, or one still silent after a restart on a trip), so the place's
    # weather is used: the forecast card says so instead of "At home".
    home_fallback: bool = False


type _LastAway = tuple[str, float | None, LocationKey | None]
NOWHERE_KNOWN: Final[_LastAway] = (LOCATION_AWAY, None, None)


class PersonCoordinator(DataUpdateCoordinator[PersonSnapshot]):
    """Follows one person's tracker and fetches their travel readings."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        subentry: ConfigSubentry,
        place: Place,
        radius_km: float,
        pools: dict[str, OpenMeteoPool] | None,
        home_elevation: Callable[[], tuple[float | None, str | None]],
        place_data: Callable[[], WeatherSnapshot | None] = lambda: None,
    ) -> None:
        """Remember who to follow. pools (one per Open-Meteo service) is
        None when online data is off.

        home_elevation gives the place's elevation, the base for a
        traveller's elevation change; place_data the place's readings,
        for Pressure where you are while at home.
        """
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} person",
            update_interval=PRESSURE_RECOMPUTE_INTERVAL,
        )
        self.subentry_id = subentry.subentry_id
        self.tracked_entity: str | None = subentry.data.get(
            CONF_PERSON_ENTITY
        ) or subentry.data.get(CONF_DEVICE_TRACKER)
        self.radius_km = radius_km
        self.save_city = bool(subentry.data.get(CONF_SAVE_CITY, DEFAULT_SAVE_CITY))
        self._place = place
        self._pools = pools
        self._home_elevation = home_elevation
        self._place_data = place_data
        # Pressure where you are: what was recorded (hPa, step series),
        # the source in use and since when, and what the record said at
        # the last restart.
        self._experienced_points: list[Point] = []
        self._experienced_key: tuple[str, LocationKey | None] | None = None
        self._experienced_since = 0.0
        self._restored_at: tuple[str, float] | None = None
        self._travelling = False
        self._home_fallback = False
        # Where the tracker last put them while travelling: the location's
        # name, the distance and the rounded spot. In memory only.
        self._last_away: _LastAway = NOWHERE_KNOWN
        # The spot in use and each service's coordinator for it.
        self._online_key: LocationKey | None = None
        self._online: dict[str, OpenMeteoCoordinator] = {}
        self._online_since = 0.0
        self._remove_online_listeners: list[Callable[[], None]] = []

    async def async_start(self) -> None:
        """Start listening for the tracker's state changes."""
        await self._async_load_experienced()
        if self.tracked_entity:
            self.config_entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, [self.tracked_entity], self._async_tracker_changed
                )
            )
        self.config_entry.async_on_unload(self._stop_online)
        # Trackers may load after this integration while Home Assistant
        # starts, so look again once it has started, not only on changes.
        self.config_entry.async_on_unload(
            async_at_started(self.hass, self._async_started)
        )

    async def _async_load_experienced(self) -> None:
        """Load Pressure where you are's recent record from the recorder,
        so windows that span a move survive a restart."""
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.subentry_id}_{EXPERIENCED_KEY}"
        )
        if entity_id is None or "recorder" not in self.hass.config.components:
            return
        # Imported here so the integration still loads without a recorder.
        from homeassistant.components.recorder import get_instance, history

        start = dt_util.utcnow() - timedelta(hours=EXPERIENCED_HISTORY_HOURS)
        try:
            loaded = await get_instance(self.hass).async_add_executor_job(
                lambda: history.get_significant_states(
                    self.hass, start, None, [entity_id], None, True, False
                )
            )
        except Exception as err:  # noqa: BLE001 - a busy or broken database
            # Never let the recorder stop the person loading: start a new
            # record instead (windows across a trip before the restart are
            # then unknown for a while).
            _LOGGER.warning(
                "Couldn't read Pressure where you are's recent history (%s); "
                "starting a new record",
                type(err).__name__,
            )
            return
        states = [s for s in loaded.get(entity_id, []) if isinstance(s, State)]
        self._experienced_points = [
            (state.last_updated.timestamp(), _read_hpa(state)) for state in states
        ]
        for state in reversed(states):
            at = state.attributes.get("at")
            since = state.attributes.get("since")
            if at in (AT_HOME, AT_AWAY):
                parsed = dt_util.parse_datetime(since) if isinstance(since, str) else None
                self._restored_at = (at, parsed.timestamp() if parsed else 0.0)
                break

    def _experience(
        self, now: float, away: WeatherSnapshot | None
    ) -> Experienced | None:
        """Pressure where the person is, and its change over each window."""
        if self._travelling and self._last_away[2] is None:
            # Travelling, but where isn't known (a silent tracker after a
            # restart): no reading, and no new source until it reports.
            if self._experienced_points and self._experienced_points[-1][1] is not None:
                self._experienced_points.append((now, None))
            return None
        reading: Reading | None
        if self._travelling:
            at, key = AT_AWAY, (AT_AWAY, self._online_key)
            reading = away.readings.get("surface_pressure") if away else None
        else:
            place = self._place_data()
            at, key = AT_HOME, (AT_HOME, None)
            reading = place.readings.get("surface_pressure") if place else None
        if key != self._experienced_key:
            if self._experienced_key is None and self._restored_at is not None:
                # First look after a restart: still where the record says?
                restored_at, restored_since = self._restored_at
                self._experienced_since = (
                    restored_since if restored_at == at else now
                )
            elif self._experienced_key is None:
                # No record: home is the default unless there's evidence
                # of travel.
                self._experienced_since = 0.0 if at == AT_HOME else now
            else:
                self._experienced_since = now
            self._experienced_key = key

        current = reading.values.get("current") if reading else None
        points = self._experienced_points
        if not points or points[-1][1] != current:
            points.append((now, current))
        cutoff = now - EXPERIENCED_HISTORY_HOURS * HOUR
        while len(points) > 1 and points[1][0] <= cutoff:
            points.pop(0)
        if reading is None or current is None:
            return None

        series = Series(points, interpolate=False)
        values: dict[str, float | None] = {"current": current}
        sources = {"current": reading.source_label}
        for hours in PRESSURE_CHANGE_WINDOWS:
            name = f"change_{hours}h"
            if now - self._experienced_since >= hours * HOUR:
                values[name] = reading.values.get(name)
                sources[name] = reading.source_label
            else:
                values[name] = change(series, now, hours)
                sources[name] = SOURCE_RECORDED
        return Experienced(
            at=at,
            since=self._experienced_since,
            values=values,
            sources=sources,
            open_meteo=reading.source == SOURCE_OPEN_METEO,
        )

    @callback
    def _async_started(self, _hass: HomeAssistant) -> None:
        self._async_recompute()

    @callback
    def restore_travelling(self) -> None:
        """Carry Travelling over a restart, so the hysteresis still holds."""
        if not self._travelling:
            self._travelling = True
            self._async_recompute()

    @callback
    def _async_tracker_changed(self, event: Event[EventStateChangedData]) -> None:
        self._async_recompute()

    @callback
    def _async_recompute(self) -> None:
        self.async_set_updated_data(self.compute())

    async def _async_update_data(self) -> PersonSnapshot:
        """Periodic recompute, so the away windows keep moving forward."""
        return self.compute()

    def compute(self) -> PersonSnapshot:
        """Work out the location and travel status, then readings if travelling."""
        now = dt_util.utcnow().timestamp()
        location, assumed, in_place, position = self._read_tracker()
        if not self.hass.is_running and self._tracker_not_loaded():
            # Still starting, and the tracker isn't back yet: keep Travelling
            # as it was (restored) until there's something to judge by.
            return PersonSnapshot(
                location=self._last_away[0] if self._travelling else location,
                assumed=assumed,
                travelling=self._travelling,
                distance_km=None,
                away=None,
            )

        distance = None
        spot: LocationKey | None = None
        was_travelling = self._travelling
        was_fallback = self._home_fallback
        silent = self._tracker_silent()
        if self._travelling and (
            silent or (not in_place and self._position_unusable())
        ):
            # No news on a trip: still travelling, at the last known spot.
            last_location, distance, spot = self._last_away
            if silent:
                location = last_location
            self._home_fallback = spot is None
        else:
            if position is not None:
                distance = distance_km(*position, *self._place.coordinates(self.hass))
            self._travelling = not in_place and is_travelling(
                self._travelling, distance, self.radius_km
            )
            if self._travelling and position is not None:
                spot = location_key(*position)
                self._last_away = (location, distance, spot)
            else:
                self._last_away = NOWHERE_KNOWN
            self._home_fallback = (
                not in_place
                and not assumed
                and position is None
                and not self._travelling
            )
        if self._travelling != was_travelling or self._home_fallback != was_fallback:
            # The forecast card switches between home and away.
            async_dispatcher_send(
                self.hass, SIGNAL_FORECAST_CHANGED, self.config_entry.entry_id
            )

        if spot is not None and self._pools is not None:
            self._use_online(spot, now)
        else:
            self._stop_online()

        away = None
        if self._travelling and self._online:
            away = open_meteo_snapshot(
                {service: online.forecast for service, online in self._online.items()},
                now,
            )
            home, _ = self._home_elevation()
            if away is not None and away.elevation is not None and home is not None:
                away = replace(
                    away, elevation_change_from_home=away.elevation - home
                )
        return PersonSnapshot(
            location=location,
            assumed=assumed,
            travelling=self._travelling,
            distance_km=distance,
            away=away,
            spot=spot,
            experienced=self._experience(now, away),
            home_fallback=self._home_fallback,
        )

    @callback
    def place_updated(self) -> None:
        """The place's readings changed: Pressure where you are follows
        them while at home."""
        if not self._travelling and self.data is not None:
            self._async_recompute()

    def city(self) -> dict[str, str]:
        """City, state and country where the person is now, for an attack's
        snapshot: empty unless they turned it on and it's sure (city.py)."""
        if not self.save_city:
            return {}
        state = self.hass.states.get(self.tracked_entity or "")
        position = _position(state) if state is not None else None
        return city_now(self.hass, self.tracked_entity, self._place, position)

    def _tracker_not_loaded(self) -> bool:
        if not self.tracked_entity:
            return False
        return (
            self.hass.states.get(self.tracked_entity) is None
            or self._tracker_silent()
        )

    def _tracker_silent(self) -> bool:
        """The tracker exists but says nothing right now. One that no longer
        exists will never report again, so it isn't waited for."""
        if not self.tracked_entity:
            return False
        state = self.hass.states.get(self.tracked_entity)
        return state is not None and state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE)

    def _position_unusable(self) -> bool:
        """The tracker gives a position, but one that can't be real."""
        state = self.hass.states.get(self.tracked_entity or "")
        return (
            state is not None
            and state.attributes.get(ATTR_LATITUDE) is not None
            and state.attributes.get(ATTR_LONGITUDE) is not None
            and _position(state) is None
        )

    def _read_tracker(
        self,
    ) -> tuple[str, bool, bool, tuple[float, float] | None]:
        """Return (location, assumed, in the place's zone, position or None)."""
        if not self.tracked_entity:
            return self._place.name, True, True, None
        state = self.hass.states.get(self.tracked_entity)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return self._place.name, True, True, None

        if self._place.contains(self.hass, state.state):
            return self._place.name, False, True, None

        location = LOCATION_AWAY if state.state == STATE_NOT_HOME else state.state
        return location, False, False, _position(state)

    def _use_online(self, key: LocationKey, now: float) -> None:
        """Use Open-Meteo for this rounded spot, sharing with others there.

        While travelling, the spot changes at most once an hour, so a moving
        person doesn't cause a request for every kilometre.
        """
        if self._online_key is not None:
            if self._online_key == key:
                return
            if now - self._online_since < AWAY_RELOCATE_INTERVAL.total_seconds():
                return
            self._stop_online()

        assert self._pools is not None
        self._online_key = key
        self._online_since = now
        for service, pool in self._pools.items():
            coordinator, created = pool.acquire(key, self.subentry_id)
            self._online[service] = coordinator
            self._remove_online_listeners.append(
                coordinator.async_add_listener(self._async_recompute)
            )
            if created:
                self.config_entry.async_create_background_task(
                    self.hass,
                    coordinator.async_refresh(),
                    f"{DOMAIN} travel {service} first fetch",
                )

    def away_online(self) -> dict[str, OpenMeteoCoordinator]:
        """This person's own Open-Meteo coordinators while travelling (one
        per service), or an empty dict at home."""
        return dict(self._online) if self._travelling else {}

    @callback
    def _stop_online(self) -> None:
        """Stop travel fetches for this person (back in range, or unload)."""
        if self._online_key is None:
            return
        for remove in self._remove_online_listeners:
            remove()
        self._remove_online_listeners.clear()
        if self._pools is not None:
            for pool in self._pools.values():
                pool.release(self._online_key, self.subentry_id)
        self._online.clear()
        self._online_key = None


def _position(state: State) -> tuple[float, float] | None:
    """A tracker's position, or None without one that could be real.

    Exactly 0, 0 (in the sea off Africa) is what some phones report without
    a GPS fix.
    """
    latitude = state.attributes.get(ATTR_LATITUDE)
    longitude = state.attributes.get(ATTR_LONGITUDE)
    if (
        isinstance(latitude, bool)
        or isinstance(longitude, bool)
        or not isinstance(latitude, (int, float))
        or not isinstance(longitude, (int, float))
        # Also False for NaN.
        or not (abs(latitude) <= 90 and abs(longitude) <= 180)
        or (latitude == 0 and longitude == 0)
    ):
        return None
    return float(latitude), float(longitude)


def _read_hpa(state: State) -> float | None:
    """A recorded Pressure where you are state, in hPa (the user may have
    picked another display unit), or None without a number that could be
    real (a sensor's fault may have been recorded)."""
    return SURFACE_PRESSURE.convert(
        state.state, state.attributes.get("unit_of_measurement") or "hPa"
    )
