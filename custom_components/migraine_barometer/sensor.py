"""Sensors for Migraine Barometer.

- The place's device: weather readings from the place's sources, plus the
  place's elevation.
- Each person's device: Location, and away readings that are available
  only while that person is travelling (binary_sensor.py).

A value with no source is reported as unavailable, never as 0.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfDensity,
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MigraineBarometerConfigEntry
from .const import (
    CONF_LIGHTNING_COUNT,
    CONF_LIGHTNING_DISTANCE,
    CONF_LIGHTNING_WINDOW_HOURS,
    CONF_WEATHER_ENTITY,
    DOMAIN,
    ELEVATION_SOURCE_OPEN_METEO,
    OPEN_METEO_AQ_ATTRIBUTION,
    OPEN_METEO_ATTRIBUTION,
    OPEN_METEO_LABEL,
    PRESSURE_CHANGE_WINDOWS,
    SERVICE_AIR_QUALITY,
    SOURCE_OPEN_METEO,
)
from .coordinator import PlaceCoordinator
from .controls import PersonControls
from .entity import ControlEntity, LogEntity, person_device, place_device
from .lightning import DEFAULT_WINDOW_HOURS
from .measures import MEASURES, WeatherSnapshot
from .online_status import STATUSES, online_status, status_attributes
from .person import EXPERIENCED_KEY, Experienced, PersonCoordinator
from .units import (
    CONF_UNIT_DISTANCE,
    CONF_UNIT_ELEVATION,
    CONF_UNIT_PRESSURE,
    CONF_UNIT_TEMPERATURE,
    CONF_UNIT_WIND,
    chosen_unit,
)

MEASURES_BY_KEY = {measure.key: measure for measure in MEASURES}
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class WeatherSensorDescription(SensorEntityDescription):
    """Describes one weather entity and how to read its value."""

    value_fn: Callable[[WeatherSnapshot], float | str | None]
    # The measure whose source the attributes describe (None: elevation).
    measure: str | None = None
    # True for values that always come from Open-Meteo, whatever the
    # current source (the forecast).
    open_meteo_only: bool = False
    # Temperature changes and ranges are differences, not temperatures:
    # shown in °F on US customary systems without the 32° offset.
    temperature_delta: bool = False
    # Which display-unit option applies (units.py), if any.
    unit_option: str | None = None
    # Saved with each attack (and in the CSV) but not an entity: the
    # extra pressure windows and the 24 h ranges, removed as entities
    # in 0.2.0 to cut clutter.
    snapshot_only: bool = False


@dataclass(frozen=True, kw_only=True)
class ExperiencedSensorDescription(WeatherSensorDescription):
    """A "Pressure where you are" entity, read from the person's
    experienced values (person.py) rather than a weather snapshot."""

    experienced_name: str
    value_fn: Callable[[WeatherSnapshot], float | str | None] = (
        lambda _snap: None
    )


def _value(measure: str, name: str) -> Callable[[WeatherSnapshot], float | None]:
    return lambda snap: snap.value(measure, name)


_PRESSURE: dict[str, Any] = {
    "unit_option": CONF_UNIT_PRESSURE,
    "device_class": SensorDeviceClass.ATMOSPHERIC_PRESSURE,
    "native_unit_of_measurement": UnitOfPressure.HPA,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 1,
}
_TEMPERATURE: dict[str, Any] = {
    "unit_option": CONF_UNIT_TEMPERATURE,
    "device_class": SensorDeviceClass.TEMPERATURE,
    "native_unit_of_measurement": UnitOfTemperature.CELSIUS,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 1,
}
_TEMPERATURE_DELTA: dict[str, Any] = {
    "unit_option": CONF_UNIT_TEMPERATURE,
    "device_class": SensorDeviceClass.TEMPERATURE_DELTA,
    "native_unit_of_measurement": UnitOfTemperature.CELSIUS,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 1,
    "temperature_delta": True,
}
_CONCENTRATION: dict[str, Any] = {
    "native_unit_of_measurement": UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 1,
}
_ELEVATION: dict[str, Any] = {
    "unit_option": CONF_UNIT_ELEVATION,
    "device_class": SensorDeviceClass.DISTANCE,
    "native_unit_of_measurement": UnitOfLength.METERS,
    "suggested_display_precision": 0,
}


def _descriptions(prefix: str) -> tuple[WeatherSensorDescription, ...]:
    """The weather set. prefix is "" for the place and "away_" for a person."""

    def desc(key: str, **kwargs: Any) -> WeatherSensorDescription:
        kwargs.setdefault("translation_key", f"{prefix}{key}")
        return WeatherSensorDescription(key=f"{prefix}{key}", **kwargs)

    return (
        # Sea-level pressure (the keys never change: history depends on them).
        desc(
            "pressure",
            measure="pressure",
            value_fn=_value("pressure", "current"),
            **_PRESSURE,
        ),
        *(
            desc(
                f"pressure_change_{hours}h",
                translation_key=f"{prefix}pressure_change",
                translation_placeholders={"hours": str(hours)},
                measure="pressure",
                value_fn=_value("pressure", f"change_{hours}h"),
                snapshot_only=hours != 24,
                **_PRESSURE,
            )
            for hours in PRESSURE_CHANGE_WINDOWS
        ),
        desc(
            "pressure_range_24h",
            measure="pressure",
            value_fn=_value("pressure", "range_24h"),
            snapshot_only=True,
            **_PRESSURE,
        ),
        desc(
            "pressure_forecast_change_24h",
            measure="pressure",
            value_fn=lambda snap: snap.forecast_change_24h,
            open_meteo_only=True,
            **_PRESSURE,
        ),
        # Surface (station) pressure: what the person is exposed to.
        desc(
            "surface_pressure",
            measure="surface_pressure",
            value_fn=_value("surface_pressure", "current"),
            **_PRESSURE,
        ),
        desc(
            "surface_pressure_change_24h",
            measure="surface_pressure",
            value_fn=_value("surface_pressure", "change_24h"),
            **_PRESSURE,
        ),
        desc(
            "temperature",
            measure="temperature",
            value_fn=_value("temperature", "current"),
            **_TEMPERATURE,
        ),
        desc(
            "temperature_change_24h",
            measure="temperature",
            value_fn=_value("temperature", "change_24h"),
            **_TEMPERATURE_DELTA,
        ),
        desc(
            "temperature_range_24h",
            measure="temperature",
            value_fn=_value("temperature", "range_24h"),
            snapshot_only=True,
            **_TEMPERATURE_DELTA,
        ),
        desc(
            "humidity",
            measure="humidity",
            value_fn=_value("humidity", "current"),
            device_class=SensorDeviceClass.HUMIDITY,
            native_unit_of_measurement=PERCENTAGE,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
        ),
        desc(
            "max_wind_gust_24h",
            measure="gust",
            value_fn=_value("gust", "max_24h"),
            unit_option=CONF_UNIT_WIND,
            device_class=SensorDeviceClass.WIND_SPEED,
            native_unit_of_measurement=UnitOfSpeed.KILOMETERS_PER_HOUR,
            state_class=SensorStateClass.MEASUREMENT,
            suggested_display_precision=0,
        ),
        desc("elevation", value_fn=lambda snap: snap.elevation, **_ELEVATION),
        # Air quality: current, and yesterday's average (Portt 2026: NO2 and
        # ozone associated at a 1-day lag).
        *(
            item
            for key, device_class in (
                ("pm25", SensorDeviceClass.PM25),
                ("nitrogen_dioxide", SensorDeviceClass.NITROGEN_DIOXIDE),
                ("ozone", SensorDeviceClass.OZONE),
            )
            for item in (
                desc(
                    key,
                    measure=key,
                    value_fn=_value(key, "current"),
                    device_class=device_class,
                    **_CONCENTRATION,
                ),
                desc(
                    f"{key}_previous_day_average",
                    measure=key,
                    value_fn=_value(key, "previous_day_average"),
                    device_class=device_class,
                    **_CONCENTRATION,
                ),
            )
        ),
    )


PLACE_DESCRIPTIONS: tuple[WeatherSensorDescription, ...] = (
    *_descriptions(""),
    WeatherSensorDescription(
        key="weather_source",
        translation_key="weather_source",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda snap: (
            snap.readings["pressure"].source_label
            if "pressure" in snap.readings
            else None
        ),
    ),
)
AWAY_DESCRIPTIONS: tuple[WeatherSensorDescription, ...] = (
    *_descriptions("away_"),
    WeatherSensorDescription(
        key="away_elevation_change",
        translation_key="away_elevation_change",
        value_fn=lambda snap: snap.elevation_change_from_home,
        **_ELEVATION,
    ),
)
# Pressure where you are (0.2): the surface pressure each person is
# exposed to, at the place or at their away spot, and its 24 h change.
# Every window is saved with each attack (snapshot.py).
EXPERIENCED_DESCRIPTIONS: tuple[ExperiencedSensorDescription, ...] = (
    ExperiencedSensorDescription(
        key=EXPERIENCED_KEY,
        translation_key=EXPERIENCED_KEY,
        experienced_name="current",
        **_PRESSURE,
    ),
    ExperiencedSensorDescription(
        key=f"{EXPERIENCED_KEY}_change_24h",
        translation_key=f"{EXPERIENCED_KEY}_change_24h",
        experienced_name="change_24h",
        **_PRESSURE,
    ),
)


def _lightning_descriptions(
    options: Mapping[str, Any],
) -> tuple[WeatherSensorDescription, ...]:
    """Lightning entities, only for the sensors the user picked.

    There's no online source for lightning, so without a picked sensor the
    entity would only ever be unavailable; it isn't created at all.
    """
    hours = str(int(options.get(CONF_LIGHTNING_WINDOW_HOURS, DEFAULT_WINDOW_HOURS)))
    descriptions: list[WeatherSensorDescription] = []
    if options.get(CONF_LIGHTNING_COUNT):
        descriptions.append(
            WeatherSensorDescription(
                key="lightning_strikes",
                translation_key="lightning_strikes",
                translation_placeholders={"hours": hours},
                value_fn=lambda snap: snap.lightning_strikes,
                state_class=SensorStateClass.MEASUREMENT,
                suggested_display_precision=0,
            )
        )
    if options.get(CONF_LIGHTNING_DISTANCE):
        descriptions.append(
            WeatherSensorDescription(
                key="lightning_closest",
                translation_key="lightning_closest",
                translation_placeholders={"hours": hours},
                value_fn=lambda snap: snap.lightning_closest_km,
                unit_option=CONF_UNIT_DISTANCE,
                device_class=SensorDeviceClass.DISTANCE,
                native_unit_of_measurement=UnitOfLength.KILOMETERS,
                state_class=SensorStateClass.MEASUREMENT,
                suggested_display_precision=1,
            )
        )
    return tuple(descriptions)


LOCATION_DESCRIPTION = SensorEntityDescription(
    key="location", translation_key="location"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MigraineBarometerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Create the place's entities, then each person's."""
    data = entry.runtime_data
    device = place_device(entry)
    lightning = _lightning_descriptions(entry.options)
    _remove_unpicked(hass, entry, {description.key for description in lightning})
    _remove_snapshot_only(hass, entry)
    async_add_entities(
        PlaceWeatherSensor(data.weather, entry.entry_id, device, description)
        for description in (*PLACE_DESCRIPTIONS, *lightning)
        if not description.snapshot_only
    )
    async_add_entities([OnlineDataSensor(entry, device)])

    for subentry_id, person in data.people.items():
        subentry = entry.subentries[subentry_id]
        device = person_device(subentry)
        async_add_entities(
            [
                PersonLocationSensor(person, device, LOCATION_DESCRIPTION),
                LastAttackSensor(data.log, subentry, "last_attack"),
                DaysSinceLastAttackSensor(data.log, subentry, "days_since_last_attack"),
                RecentAttacksSensor(data.log, subentry, "attacks_last_30_days"),
                LastExportSensor(data.controls[subentry_id], subentry, "last_export"),
                *(
                    PersonExperiencedSensor(person, device, description)
                    for description in EXPERIENCED_DESCRIPTIONS
                ),
                *(
                    PersonAwaySensor(person, device, description)
                    for description in AWAY_DESCRIPTIONS
                    if not description.snapshot_only
                ),
            ],
            config_subentry_id=subentry_id,
        )


# Entities that exist only while their sensor is picked (lightning has no
# online source; every other measure falls back to Open-Meteo).
OPTIONAL_KEYS = ("lightning_strikes", "lightning_closest")


def _remove_unpicked(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry, created: set[str]
) -> None:
    """Remove this place's own entities for sensors that were unpicked.

    Uses the entity registry's documented async_remove, and only for
    entities this config entry created (found by their unique ID).
    """
    registry = er.async_get(hass)
    for key in OPTIONAL_KEYS:
        if key in created:
            continue
        entity_id = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}"
        )
        if entity_id is not None:
            registry.async_remove(entity_id)


def _remove_snapshot_only(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry
) -> None:
    """Remove the window and range entities dropped in 0.2.0 (the 3, 6,
    12 and 48 h pressure changes and the 24 h ranges, at the place and
    away). Their values are still saved with each attack.

    Only this config entry's own entities, found by their unique ID,
    through the entity registry's documented async_remove. Does nothing
    once they're gone."""
    registry = er.async_get(hass)
    unique_ids = {
        f"{entry.entry_id}_{description.key}"
        for description in PLACE_DESCRIPTIONS
        if description.snapshot_only
    } | {
        f"{subentry_id}_{description.key}"
        for subentry_id in entry.subentries
        for description in AWAY_DESCRIPTIONS
        if description.snapshot_only
    }
    for unique_id in sorted(unique_ids):
        entity_id = registry.async_get_entity_id("sensor", DOMAIN, unique_id)
        if entity_id is not None:
            registry.async_remove(entity_id)


def _source_attributes(
    snap: WeatherSnapshot, description: WeatherSensorDescription
) -> dict[str, Any]:
    """Say where a number comes from (never coordinates)."""
    if description.open_meteo_only:
        return {"source": OPEN_METEO_LABEL}
    if description.key.startswith("lightning_"):
        attributes: dict[str, Any] = {
            "window_hours": snap.lightning_window_hours,
            "source": "Own sensor",
        }
        if description.key == "lightning_strikes":
            attributes["count_mode"] = snap.lightning_count_mode
            attributes["count_mode_detected"] = (
                snap.lightning_count_mode_source == "detected"
            )
            attributes["count_mode_source"] = snap.lightning_count_mode_source
            if snap.lightning_counted_since is not None:
                attributes["counted_since"] = dt_util.utc_from_timestamp(
                    snap.lightning_counted_since
                ).isoformat()
        return attributes
    if description.measure is None:  # elevation and elevation change
        return {"source": snap.elevation_source} if snap.elevation_source else {}
    reading = snap.readings.get(description.measure)
    if reading is None:
        return {}
    attributes: dict[str, Any] = {"source": reading.source_label}
    if reading.source_entity_id:
        attributes["source_entity_id"] = reading.source_entity_id
    if reading.source == SOURCE_OPEN_METEO:
        if description.measure == "pressure":
            attributes["pressure_type"] = "mean sea level"
        elif description.measure == "surface_pressure":
            attributes["pressure_type"] = "surface"
    return attributes


REASON_NO_HISTORY = "Not enough history from this source yet"


def _reason(snap: WeatherSnapshot, description: WeatherSensorDescription) -> str | None:
    """Why there's no value although the source works, or None.

    With a reason, the entity is unknown and says why in a reason
    attribute; without one, it's unavailable (no source). Home Assistant
    hides an unavailable entity's attributes, so a reason needs unknown.
    """
    if description.value_fn(snap) is not None:
        return None
    if description.key.endswith("previous_day_average"):
        return REASON_NO_HISTORY if description.measure in snap.readings else None
    if description.key == "lightning_closest" and snap.lightning_distance_known:
        hours = snap.lightning_window_hours
        if snap.lightning_strikes == 0:
            return f"No strikes counted in the last {hours} h"
        return f"No new strike distance in the last {hours} h"
    return None


def _attributes(
    snap: WeatherSnapshot, description: WeatherSensorDescription
) -> dict[str, Any]:
    """The source attributes, and a reason when the value is unknown."""
    attributes = _source_attributes(snap, description)
    if reason := _reason(snap, description):
        attributes["reason"] = reason
    return attributes


def _attribution(
    snap: WeatherSnapshot | None, description: WeatherSensorDescription
) -> str | None:
    """Credit Open-Meteo (and CAMS for air quality) when its data is shown."""
    if snap is None:
        return None
    if description.open_meteo_only:
        return OPEN_METEO_ATTRIBUTION
    if description.key.startswith("lightning_"):
        return None
    if description.measure is None:  # elevation
        if snap.elevation_source == ELEVATION_SOURCE_OPEN_METEO:
            return OPEN_METEO_ATTRIBUTION
        return None
    reading = snap.readings.get(description.measure)
    if reading is None or reading.source != SOURCE_OPEN_METEO:
        return None
    if MEASURES_BY_KEY[description.measure].service == SERVICE_AIR_QUALITY:
        return OPEN_METEO_AQ_ATTRIBUTION
    return OPEN_METEO_ATTRIBUTION


class _WeatherSensor(SensorEntity):
    """Shared unit handling for the place's and travellers' readings."""

    _attr_has_entity_name = True
    entity_description: WeatherSensorDescription
    coordinator: PlaceCoordinator | PersonCoordinator

    @property
    def suggested_unit_of_measurement(self) -> str | None:
        """The starting unit chosen at setup, if any.

        Home Assistant applies this once, when the sensor is first created;
        after that the user changes the unit in the sensor's own settings.
        With "Follow Home Assistant", the unit system decides, except that
        temperature differences (which Home Assistant doesn't convert by
        unit system) start in °F on US customary systems.
        """
        description = self.entity_description
        if description.unit_option and (
            chosen := chosen_unit(
                self.coordinator.config_entry.options, description.unit_option
            )
        ):
            return chosen
        if (
            description.temperature_delta
            and self.hass.config.units.temperature_unit
            == UnitOfTemperature.FAHRENHEIT
        ):
            return UnitOfTemperature.FAHRENHEIT
        return super().suggested_unit_of_measurement

class PlaceWeatherSensor(CoordinatorEntity[PlaceCoordinator], _WeatherSensor):
    """One weather value for the place."""

    def __init__(
        self,
        coordinator: PlaceCoordinator,
        unique_prefix: str,
        device: DeviceInfo,
        description: WeatherSensorDescription,
    ) -> None:
        """Attach the entity to the place's device."""
        super().__init__(coordinator)
        self.entity_description = description
        # Always "<entry id>_<key>", so history carries over.
        self._attr_unique_id = f"{unique_prefix}_{description.key}"
        self._attr_device_info = device

    @property
    def _current(self) -> float | str | None:
        snap = self.coordinator.data
        return self.entity_description.value_fn(snap) if snap is not None else None

    @property
    def available(self) -> bool:
        """Unavailable whenever there is no source, so it never shows 0.

        With a working source but no value yet, it's unknown and says why.
        """
        snap = self.coordinator.data
        return super().available and snap is not None and (
            self._current is not None or _reason(snap, self.entity_description) is not None
        )

    @property
    def native_value(self) -> float | str | None:
        """The current value."""
        return self._current

    @property
    def attribution(self) -> str | None:
        """Credit Open-Meteo when its data is shown, as its terms ask."""
        return _attribution(self.coordinator.data, self.entity_description)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Say where the number comes from."""
        snap = self.coordinator.data
        if snap is None or self.entity_description.key == "weather_source":
            return None
        return _attributes(snap, self.entity_description)


class PersonAwaySensor(CoordinatorEntity[PersonCoordinator], _WeatherSensor):
    """One away value for a person; available only while travelling.

    Hidden by default (still enabled and recorded, for pattern analysis);
    users can unhide any of them in the entity settings.
    """

    _attr_entity_registry_visible_default = False

    def __init__(
        self,
        coordinator: PersonCoordinator,
        device: DeviceInfo,
        description: WeatherSensorDescription,
    ) -> None:
        """Attach the entity to the person's device."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.subentry_id}_{description.key}"
        self._attr_device_info = device

    @property
    def _away(self) -> WeatherSnapshot | None:
        snap = self.coordinator.data
        return snap.away if snap is not None else None

    @property
    def available(self) -> bool:
        """Only while travelling and online data for that spot is in."""
        away = self._away
        return (
            super().available
            and away is not None
            and (
                self.entity_description.value_fn(away) is not None
                or _reason(away, self.entity_description) is not None
            )
        )

    @property
    def native_value(self) -> float | str | None:
        """The current value."""
        away = self._away
        return self.entity_description.value_fn(away) if away else None

    @property
    def attribution(self) -> str | None:
        """Credit Open-Meteo (and CAMS for air quality)."""
        return _attribution(self._away, self.entity_description)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Where the number comes from (never the coordinates)."""
        away = self._away
        if away is None:
            return None
        return _attributes(away, self.entity_description)


class PersonExperiencedSensor(CoordinatorEntity[PersonCoordinator], _WeatherSensor):
    """Pressure where the person is: the place's surface pressure at
    home, the away spot's while travelling. Shown by default, and kept
    by Home Assistant's long-term statistics, so any window can be
    worked out later."""

    entity_description: ExperiencedSensorDescription

    def __init__(
        self,
        coordinator: PersonCoordinator,
        device: DeviceInfo,
        description: ExperiencedSensorDescription,
    ) -> None:
        """Attach the entity to the person's device."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.subentry_id}_{description.key}"
        self._attr_device_info = device

    @property
    def _experienced(self) -> Experienced | None:
        snap = self.coordinator.data
        return snap.experienced if snap is not None else None

    @property
    def available(self) -> bool:
        """Available whenever there's a pressure source where the person
        is; a change with too little history yet is unknown, with a
        reason."""
        return super().available and self._experienced is not None

    @property
    def native_value(self) -> float | None:
        """The current value."""
        experienced = self._experienced
        if experienced is None:
            return None
        return experienced.values.get(self.entity_description.experienced_name)

    @property
    def attribution(self) -> str | None:
        """Credit Open-Meteo when its data is shown."""
        experienced = self._experienced
        if experienced is None or not experienced.open_meteo:
            return None
        return OPEN_METEO_ATTRIBUTION

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Home or away, since when, and where the number comes from
        (never coordinates)."""
        experienced = self._experienced
        if experienced is None:
            return None
        name = self.entity_description.experienced_name
        attributes: dict[str, Any] = {
            "at": experienced.at,
            "since": dt_util.utc_from_timestamp(experienced.since).isoformat()
            if experienced.since
            else None,
            "source": experienced.sources.get(name),
        }
        if experienced.values.get(name) is None:
            attributes["reason"] = REASON_NO_HISTORY
        return attributes


class PersonLocationSensor(CoordinatorEntity[PersonCoordinator], SensorEntity):
    """Where the tracker says the person is: the place, another zone, or "Away".

    For display only: the weather data follows Travelling instead.
    """

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PersonCoordinator,
        device: DeviceInfo,
        description: SensorEntityDescription,
    ) -> None:
        """Attach the entity to the person's device."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.subentry_id}_{description.key}"
        self._attr_device_info = device

    @property
    def native_value(self) -> str | None:
        """The location's name."""
        snap = self.coordinator.data
        return snap.location if snap is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Say whether the location is assumed, and what is followed."""
        snap = self.coordinator.data
        return {
            "assumed": bool(snap and snap.assumed),
            "following": self.coordinator.tracked_entity,
        }


class LastAttackSensor(LogEntity, SensorEntity):
    """Onset of the person's last attack, also one in progress (unknown before the first)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self) -> datetime | None:
        return self._log.last_attack(self._person)


class DaysSinceLastAttackSensor(LogEntity, SensorEntity):
    """Calendar days since the last attack (unknown before the first)."""

    _attr_native_unit_of_measurement = UnitOfTime.DAYS
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int | None:
        return self._log.days_since_last(self._person)


class RecentAttacksSensor(LogEntity, SensorEntity):
    """Attacks with an onset in the last 30 days."""

    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> int:
        return self._log.attacks_in_last_days(self._person)


class LastExportSensor(ControlEntity, SensorEntity):
    """When the person's data was last exported with Export to CSV, the file
    and its row count, and the download link while it works.

    The link is in an attribute that the recorder never stores, so it
    never reaches the database; it's dropped from the state when it
    expires. Like the export notification, anyone signed in to this Home
    Assistant can see it while it works, and it only works for the user
    who pressed Export (it's signed with their sign-in). Kept in memory
    only (controls.DATA_LAST_EXPORTS): it survives a reload of the place,
    but not a restart, after which it's unknown. Deliberately not a
    RestoreSensor: restore state is saved to a file, and the link must
    never be written anywhere.
    """

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _unrecorded_attributes = frozenset({"url"})

    def __init__(self, controls: PersonControls, subentry, key: str) -> None:
        super().__init__(controls, subentry, key)

    @property
    def native_value(self) -> datetime | None:
        export = self._controls.last_export
        return export["at"] if export else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        export = self._controls.last_export or {}
        return {
            "file": export.get("file"),
            "rows": export.get("rows"),
            "url": self._controls.download_link(),
            "link_expires": export.get("link_expires") if export.get("url") else None,
        }


class OnlineDataSensor(CoordinatorEntity[PlaceCoordinator], SensorEntity):
    """Whether Open-Meteo is answering for the place, and if not, why.

    A diagnostic sensor: Working, Failing or Off.
    While failing, its attributes say since when, the cause, the next try
    and which of the place's values are unavailable because of it. It
    updates with the place's coordinator, which recomputes whenever an
    Open-Meteo request for the place finishes or fails.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "online_data"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    # The retry time and the sentence built from it change with each retry;
    # keep them out of the database so an outage adds few recorder rows.
    _unrecorded_attributes = frozenset({"next_try", "message"})

    def __init__(self, entry: MigraineBarometerConfigEntry, device: DeviceInfo) -> None:
        """Attach the sensor to the place's device."""
        super().__init__(entry.runtime_data.weather)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_online_data"
        self._attr_device_info = device

    def _status(self):
        data = self._entry.runtime_data
        pools = [pool for pool in (data.pool, data.air_quality_pool) if pool]
        return online_status(
            self.coordinator.online,
            pools,
            self.coordinator.data,
            bool(self._entry.options.get(CONF_WEATHER_ENTITY)),
        )

    @property
    def available(self) -> bool:
        """Always available: its job is to explain the others."""
        return True

    @property
    def native_value(self) -> str:
        """working, failing or off (translated in the app)."""
        return self._status().state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Since when, why, the next try and what's affected."""
        return status_attributes(self._status())
