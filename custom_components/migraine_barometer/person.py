"""Where each person is, and their travel readings.

A person (config sub-entry) follows a person entity or a device_tracker.
Two separate things are worked out from it:

- Location: what the tracker says, in words. The place's name while in its
  zone, another zone's name, or "Away". With no tracker, or while the
  tracker is unknown, the person is assumed to be at the place.
- Travelling: on only when the tracker reports a position beyond the
  travel radius from the place (with hysteresis; see travel.py). Away
  readings follow Travelling, not Location, so a nearby zone still uses
  the place's data.

Home is the default unless there's evidence of travel. Only the state and
attributes Home Assistant already has are read, through state-change
listeners: the device is never asked for its location. Coordinates are
used only to measure the distance and pick a rounded spot (about 1 km);
they're never shown or stored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
import logging

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import (
    ATTR_LATITUDE,
    ATTR_LONGITUDE,
    STATE_HOME,
    STATE_NOT_HOME,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import (
    AWAY_RELOCATE_INTERVAL,
    CONF_DEVICE_TRACKER,
    CONF_PERSON_ENTITY,
    DOMAIN,
    HOME_ZONE,
    LOCATION_AWAY,
    PRESSURE_RECOMPUTE_INTERVAL,
)
from .coordinator import LocationKey, OpenMeteoCoordinator, OpenMeteoPool, location_key
from .measures import WeatherSnapshot, open_meteo_snapshot
from .travel import distance_km, is_travelling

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
    ) -> None:
        """Remember who to follow. pools (one per Open-Meteo service) is
        None when online data is off.

        home_elevation gives the place's elevation, the base for a
        traveller's elevation change.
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
        self._place = place
        self._pools = pools
        self._home_elevation = home_elevation
        self._travelling = False
        # The spot in use and each service's coordinator for it.
        self._online_key: LocationKey | None = None
        self._online: dict[str, OpenMeteoCoordinator] = {}
        self._online_since = 0.0
        self._remove_online_listeners: list[Callable[[], None]] = []

    async def async_start(self) -> None:
        """Start listening for the tracker's state changes."""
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
                location=location,
                assumed=assumed,
                travelling=self._travelling,
                distance_km=None,
                away=None,
            )

        distance = None
        if position is not None:
            distance = distance_km(*position, *self._place.coordinates(self.hass))
        self._travelling = not in_place and is_travelling(
            self._travelling, distance, self.radius_km
        )

        if self._travelling and position is not None and self._pools is not None:
            self._use_online(location_key(*position), now)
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
            spot=location_key(*position)
            if self._travelling and position is not None
            else None,
        )

    def _tracker_not_loaded(self) -> bool:
        if not self.tracked_entity:
            return False
        state = self.hass.states.get(self.tracked_entity)
        return state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE)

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
        latitude = state.attributes.get(ATTR_LATITUDE)
        longitude = state.attributes.get(ATTR_LONGITUDE)
        position = (
            (float(latitude), float(longitude))
            if isinstance(latitude, (int, float))
            and isinstance(longitude, (int, float))
            else None
        )
        return location, False, False, position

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
