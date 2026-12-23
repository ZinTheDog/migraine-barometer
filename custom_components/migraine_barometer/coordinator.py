"""Data coordinators for Migraine Barometer.

OpenMeteoCoordinator fetches public weather data for one rounded location
once an hour. OpenMeteoPool hands those out so that everyone at the same
rounded location (the place, or people away at the same spot) shares one
request. PlaceCoordinator picks the place's best source for each measure
right now (the user's sensors in order, then a weather entity, then
Open-Meteo) and computes the current value and rolling windows from it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.components.sensor import ATTR_STATE_CLASS
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfLength,
)
from homeassistant.core import (
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import DistanceConverter

from .const import (
    DOMAIN,
    ELEVATION_SOURCE_HA,
    ELEVATION_SOURCE_OPEN_METEO,
    OPEN_METEO_RETRY_INTERVAL,
    OPEN_METEO_UPDATE_INTERVAL,
    PRESSURE_CHANGE_WINDOWS,
    PRESSURE_RECOMPUTE_INTERVAL,
    SERVICE_WEATHER,
    SIGNAL_FORECAST_CHANGED,
    SOURCE_SENSOR,
    SOURCE_WEATHER,
)
from .lightning import (
    COUNT_AUTO,
    COUNT_CUMULATIVE,
    COUNT_PER_UPDATE,
    DEFAULT_WINDOW_HOURS,
    closest,
    detect_count_type,
    distance_updates,
    strikes,
)
from .measures import (
    MEASURES,
    Forecasts,
    Measure,
    Reading,
    WeatherSnapshot,
    build_reading,
    open_meteo_reading,
    pressure_forecast,
    sunlight,
)
from .open_meteo import (
    OpenMeteoError,
    OpenMeteoForecast,
    round_coordinate,
)
from .windows import HOUR, Point, Series

_LOGGER = logging.getLogger(__name__)

# Keep a little more than the longest window of history in memory: 48 h
# changes, and yesterday's average (up to 48 h back, 49 across a DST change).
HISTORY_HOURS = max(*PRESSURE_CHANGE_WINDOWS, 48) + 2


type LocationKey = tuple[float, float]
# A history is kept per (measure key, entity ID).
type _Source = tuple[str, str]

LIGHTNING_COUNT = "lightning_count"
LIGHTNING_DISTANCE = "lightning_distance"


def _read_count(state: State | None) -> float | None:
    """A strike counter's number, or None."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    try:
        return float(state.state)
    except ValueError:
        return None


def _read_distance_km(state: State | None) -> float | None:
    """A strike distance in km, using the sensor's own unit."""
    value = _read_count(state)
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
    if value is None or unit not in DistanceConverter.VALID_UNITS:
        return None
    return DistanceConverter.convert(value, unit, UnitOfLength.KILOMETERS)


def location_key(latitude: float, longitude: float) -> LocationKey:
    """Round a location to about 1 km; equal keys share one request."""
    return (round_coordinate(latitude), round_coordinate(longitude))


type Fetch = Callable[[float, float], Awaitable[OpenMeteoForecast]]


class OpenMeteoCoordinator(DataUpdateCoordinator[OpenMeteoForecast]):
    """Fetches hourly data from one Open-Meteo service for one rounded spot."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        fetch: Fetch,
        key: LocationKey,
        recent: tuple[float, OpenMeteoForecast] | None = None,
        service: str = "weather",
    ) -> None:
        """Set up hourly updates. The location is never put in log names.

        recent is data fetched for this spot less than an hour ago by an
        earlier coordinator; the first update reuses it instead of asking
        again.
        """
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} Open-Meteo {service}",
            update_interval=OPEN_METEO_UPDATE_INTERVAL,
        )
        self._fetch = fetch
        self.key = key
        self._recent = recent
        self.fetched_at: float | None = None
        self.failures = 0
        # For the Online data sensor: when the current outage started, its
        # last cause, and when the next try is due. None while working.
        self.failing_since: datetime | None = None
        self.last_cause: str | None = None
        self.next_try: datetime | None = None

    async def _async_update_data(self) -> OpenMeteoForecast:
        """Fetch new data; after a failure, retry with a growing wait.

        The wait doubles from OPEN_METEO_RETRY_INTERVAL up to the normal
        hourly interval, so an outage never causes more requests than a
        few in its first hour, then one an hour.
        """
        if self._recent is not None:
            fetched_at, data = self._recent
            self._recent = None
            age = dt_util.utcnow().timestamp() - fetched_at
            if age < OPEN_METEO_UPDATE_INTERVAL.total_seconds():
                self.fetched_at = fetched_at
                return data
        try:
            data = await self._fetch(*self.key)
        except OpenMeteoError as err:
            now = dt_util.utcnow()
            self.failures += 1
            self.update_interval = min(
                # The power is capped too: after a day or two of failures it
                # would be too large a number for a time span.
                OPEN_METEO_RETRY_INTERVAL * 2 ** min(self.failures - 1, 6),
                OPEN_METEO_UPDATE_INTERVAL,
            )
            if self.failing_since is None:
                self.failing_since = now
            self.last_cause = err.cause
            self.next_try = now + self.update_interval
            raise UpdateFailed(str(err)) from None
        self.failures = 0
        self.failing_since = self.last_cause = self.next_try = None
        self.update_interval = OPEN_METEO_UPDATE_INTERVAL
        self.fetched_at = dt_util.utcnow().timestamp()
        return data

    @property
    def forecast(self) -> OpenMeteoForecast | None:
        """The latest data, or None if the last request failed."""
        return self.data if self.last_update_success else None


class OpenMeteoPool:
    """One Open-Meteo coordinator per rounded location, shared and counted.

    Each user (the place, or a person while travelling) acquires the
    location it needs and releases it when done. The last user to leave
    shuts the coordinator down, so nothing is fetched for a location nobody
    needs. Its last data is kept for up to an hour, so someone coming back
    to that spot soon after doesn't cause a new request: each rounded
    location is asked for at most once an hour.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        fetch: Fetch,
        service: str = "weather",
    ) -> None:
        """Start empty. One pool per Open-Meteo service."""
        self._hass = hass
        self._entry = entry
        self._fetch = fetch
        self.service = service
        self._coordinators: dict[LocationKey, OpenMeteoCoordinator] = {}
        self._users: dict[LocationKey, set[str]] = {}
        self._recent: dict[LocationKey, tuple[float, OpenMeteoForecast]] = {}
        self._unlisten: dict[LocationKey, Callable[[], None]] = {}

    def acquire(
        self, key: LocationKey, user: str
    ) -> tuple[OpenMeteoCoordinator, bool]:
        """Return the coordinator for a location, and whether it is new."""
        created = key not in self._coordinators
        if created:
            now = dt_util.utcnow().timestamp()
            max_age = OPEN_METEO_UPDATE_INTERVAL.total_seconds()
            self._recent = {
                k: v for k, v in self._recent.items() if now - v[0] < max_age
            }
            self._coordinators[key] = OpenMeteoCoordinator(
                self._hass,
                self._entry,
                self._fetch,
                key,
                self._recent.pop(key, None),
                self.service,
            )
            self._users[key] = set()
            entry_id = self._entry.entry_id

            @callback
            def _updated() -> None:
                # The forecast card's subscription checks what changed.
                async_dispatcher_send(self._hass, SIGNAL_FORECAST_CHANGED, entry_id)

            self._unlisten[key] = self._coordinators[key].async_add_listener(_updated)
        self._users[key].add(user)
        return self._coordinators[key], created

    def release(self, key: LocationKey, user: str) -> None:
        """Stop using a location; shut its coordinator down if unused."""
        users = self._users.get(key)
        if users is None:
            return
        users.discard(user)
        if not users:
            del self._users[key]
            if (unlisten := self._unlisten.pop(key, None)) is not None:
                unlisten()
            coordinator = self._coordinators.pop(key)
            if coordinator.fetched_at is not None and coordinator.data is not None:
                self._recent[key] = (coordinator.fetched_at, coordinator.data)
            self._hass.async_create_task(coordinator.async_shutdown())

    def failing_elsewhere(self, place: OpenMeteoCoordinator | None) -> int:
        """How many locations other than the place's are failing right now."""
        return sum(
            1
            for coordinator in self._coordinators.values()
            if coordinator is not place and not coordinator.last_update_success
        )

    def coordinator(self, key: LocationKey) -> OpenMeteoCoordinator | None:
        """The coordinator for a location in use, or None."""
        return self._coordinators.get(key)

    @property
    def active_locations(self) -> int:
        """How many locations are being fetched (for tests and diagnostics)."""
        return len(self._coordinators)


class PlaceCoordinator(DataUpdateCoordinator[WeatherSnapshot]):
    """Chooses each measure's source and computes the windows.

    For the user's own sensors and weather entity, history comes from the
    recorder at startup and is then kept up to date from live state changes.
    For Open-Meteo, the hourly data already covers the past two days.
    """

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        sensors: dict[str, list[str]],
        weather_entity: str | None,
        open_meteo: dict[str, OpenMeteoCoordinator],
        lightning_count: str | None = None,
        lightning_distance: str | None = None,
        lightning_window_hours: int = DEFAULT_WINDOW_HOURS,
        lightning_count_mode: str = COUNT_AUTO,
    ) -> None:
        """Remember each measure's sources in fallback order.

        sensors maps a measure key to the user's sensors for it; open_meteo
        maps each Open-Meteo service to its coordinator for the place
        (empty when online data is off).
        """
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} place",
            update_interval=PRESSURE_RECOMPUTE_INTERVAL,
        )
        self._sensors = {m.key: list(sensors.get(m.key, [])) for m in MEASURES}
        self._weather = weather_entity
        self._open_meteo = open_meteo
        # One history per (measure, entity): a weather entity gives several.
        self._readers: dict[_Source, Callable[[State | None], float | None]] = {}
        for measure in MEASURES:
            for entity_id in self._sensors[measure.key]:
                self._readers[(measure.key, entity_id)] = measure.read_sensor
            if weather_entity and measure.weather_attribute:
                self._readers[(measure.key, weather_entity)] = measure.read_weather
        self._lightning_count = lightning_count
        self._lightning_distance = lightning_distance
        self._lightning_hours = lightning_window_hours
        self._lightning_count_mode = lightning_count_mode
        if lightning_count:
            self._readers[(LIGHTNING_COUNT, lightning_count)] = _read_count
        if lightning_distance:
            self._readers[(LIGHTNING_DISTANCE, lightning_distance)] = _read_distance_km
        self._history: dict[_Source, list[Point]] = {src: [] for src in self._readers}
        # Same-value updates of the distance sensor (a new strike at the
        # same distance as the last), from "state reported" events.
        self._distance_reports: list[Point] = []
        # Open-Meteo's model elevation for the place, kept if a later
        # request fails (it doesn't change).
        self._open_meteo_elevation: float | None = None

    @property
    def _entity_ids(self) -> list[str]:
        return list(dict.fromkeys(entity_id for _, entity_id in self._readers))

    @property
    def online(self) -> dict[str, OpenMeteoCoordinator]:
        """The place's Open-Meteo coordinator per service (for diagnostics)."""
        return dict(self._open_meteo)

    async def async_start(self) -> None:
        """Start listening for source changes and load recorded history."""
        entry = self.config_entry
        if self._readers:
            entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, self._entity_ids, self._async_source_changed
                )
            )
            await self._async_load_history()
        # A per-update strike counter can report the same number twice in a
        # row (two updates of 1 strike); those come as "state reported"
        # events, not changes.
        lightning = [e for e in (self._lightning_count, self._lightning_distance) if e]
        if lightning:
            entry.async_on_unload(
                async_track_state_report_event(
                    self.hass, lightning, self._async_source_reported
                )
            )
        for online in self._open_meteo.values():
            entry.async_on_unload(online.async_add_listener(self._async_recompute))

    async def _async_load_history(self) -> None:
        """Load the last HISTORY_HOURS of each source from the recorder."""
        now = dt_util.utcnow()
        entity_ids = self._entity_ids
        loaded: dict[str, list[State]] = {}
        if "recorder" in self.hass.config.components:
            # Imported here so the integration still loads without a recorder.
            from homeassistant.components.recorder import get_instance, history

            loaded = await get_instance(self.hass).async_add_executor_job(
                lambda: history.get_significant_states(
                    self.hass,
                    now - timedelta(hours=HISTORY_HOURS),
                    None,
                    entity_ids,
                    None,
                    True,  # include the state in effect at the start
                    False,  # every change, including weather attributes
                )
            )
        for source, reader in self._readers.items():
            entity_id = source[1]
            points = [
                (state.last_updated.timestamp(), reader(state))
                for state in loaded.get(entity_id, [])
                if isinstance(state, State)
            ]
            # Keep any live changes that arrived while history was loading,
            # and make sure the current state is included.
            newest = points[-1][0] if points else float("-inf")
            points.extend(p for p in self._history[source] if p[0] > newest)
            current = self.hass.states.get(entity_id)
            if current is not None and current.last_updated.timestamp() > (
                points[-1][0] if points else float("-inf")
            ):
                points.append((current.last_updated.timestamp(), reader(current)))
            self._history[source] = points

    @callback
    def _async_source_changed(self, event: Event[EventStateChangedData]) -> None:
        """Record a source's new values and recompute straight away."""
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        when = (
            new_state.last_updated.timestamp()
            if new_state is not None
            else event.time_fired.timestamp()
        )
        for source, reader in self._readers.items():
            if source[1] == entity_id:
                self._history[source].append((when, reader(new_state)))
        self._async_recompute()

    @callback
    def _async_source_reported(self, event: Event[EventStateReportedData]) -> None:
        """Record a same-value update of a lightning sensor."""
        entity_id = event.data["entity_id"]
        new_state = event.data["new_state"]
        when = event.data["last_reported"].timestamp()
        for source, reader in self._readers.items():
            if source[1] != entity_id:
                continue
            value = reader(new_state)
            if source[0] == LIGHTNING_DISTANCE:
                if value is not None:
                    self._distance_reports.append((when, value))
            else:
                self._history[source].append((when, value))
        self._async_recompute()

    @callback
    def _async_recompute(self) -> None:
        """Push freshly computed values to the entities."""
        self.async_set_updated_data(self.compute())

    async def _async_update_data(self) -> WeatherSnapshot:
        """Periodic recompute, so windows move forward even without changes."""
        return self.compute()

    def compute(self) -> WeatherSnapshot:
        """For each measure, pick the first working source and compute from it."""
        now = dt_util.utcnow().timestamp()
        self._prune(now)
        forecasts: Forecasts = {
            service: online.forecast for service, online in self._open_meteo.items()
        }
        forecast = forecasts.get(SERVICE_WEATHER)
        readings: dict[str, Reading] = {}
        for measure in MEASURES:
            if (reading := self._reading(measure, forecasts, now)) is not None:
                readings[measure.key] = reading
        if forecast is not None and forecast.elevation is not None:
            self._open_meteo_elevation = forecast.elevation
        elevation, elevation_source = self.home_elevation()
        return WeatherSnapshot(
            readings=readings,
            forecast_change_24h=pressure_forecast(forecast, now),
            elevation=elevation,
            elevation_source=elevation_source,
            **self._lightning(now),
            **sunlight(forecast, now),
        )

    def _lightning(self, now: float) -> dict[str, Any]:
        """Strikes and the closest strike over the window."""
        start = now - self._lightning_hours * HOUR
        values: dict[str, Any] = {"lightning_window_hours": self._lightning_hours}
        if self._lightning_count:
            points = self._history[(LIGHTNING_COUNT, self._lightning_count)]
            if self._lightning_count_mode in (COUNT_CUMULATIVE, COUNT_PER_UPDATE):
                kind, how = self._lightning_count_mode, "your setting"
            else:
                state = self.hass.states.get(self._lightning_count)
                kind, detected = detect_count_type(
                    state.attributes.get(ATTR_STATE_CLASS) if state else None,
                    points,
                    start,
                    now,
                )
                how = "detected" if detected else "guessed"
            values["lightning_count_mode"] = kind
            values["lightning_count_mode_source"] = how
            count, since = strikes(points, start, now, kind)
            values["lightning_strikes"] = count
            values["lightning_counted_since"] = since
        if self._lightning_distance:
            history = self._history[(LIGHTNING_DISTANCE, self._lightning_distance)]
            values["lightning_distance_known"] = bool(history) and (
                history[-1][1] is not None
            )
            if values.get("lightning_strikes") == 0:
                # The counter saw no strikes, so no distance is current.
                values["lightning_closest_km"] = None
            else:
                values["lightning_closest_km"] = closest(
                    sorted([*distance_updates(history), *self._distance_reports]),
                    start,
                    now,
                )
        return values

    def home_elevation(self) -> tuple[float | None, str | None]:
        """The place's elevation in metres, and its source.

        Home Assistant's own setting, unless it's unset or 0 (the default
        when nobody filled it in); then Open-Meteo's model elevation for the
        place, from the same hourly request.
        """
        if self.hass.config.elevation:
            return float(self.hass.config.elevation), ELEVATION_SOURCE_HA
        if self._open_meteo_elevation is not None:
            return self._open_meteo_elevation, ELEVATION_SOURCE_OPEN_METEO
        return None, None

    def _reading(
        self, measure: Measure, forecasts: Forecasts, now: float
    ) -> Reading | None:
        candidates: list[tuple[str, str]] = [
            (SOURCE_SENSOR, entity_id) for entity_id in self._sensors[measure.key]
        ]
        if (measure.key, self._weather) in self._readers:
            candidates.append((SOURCE_WEATHER, self._weather))
        for kind, entity_id in candidates:
            source = (measure.key, entity_id)
            state = self.hass.states.get(entity_id)
            if self._readers[source](state) is None:
                continue
            label = "Sensor" if kind == SOURCE_SENSOR else "Weather entity"
            reading = build_reading(
                measure,
                kind,
                f"{label}: {state.name}",
                entity_id,
                Series(self._history[source], interpolate=False),
                now,
            )
            if reading is not None:
                return reading
        return open_meteo_reading(measure, forecasts, now)

    def _prune(self, now: float) -> None:
        """Drop history older than needed, keeping the last point before it."""
        cutoff = now - HISTORY_HOURS * HOUR
        self._distance_reports = [p for p in self._distance_reports if p[0] >= cutoff]
        for source, points in self._history.items():
            keep_from = 0
            for index, (when, _) in enumerate(points):
                if when <= cutoff:
                    keep_from = index
                else:
                    break
            if keep_from:
                self._history[source] = points[keep_from:]
