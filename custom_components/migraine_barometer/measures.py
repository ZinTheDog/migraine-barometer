"""The weather measures and how each is read from its sources.

Every measure has the same chain of sources: the user's own sensors in the
order picked, then the weather entity (if it has that value), then
Open-Meteo (weather or air quality service). Values are converted to one internal unit per measure using
each source's own unit metadata, never guessed from the number.

Values for one measure always come from a single source's series, so a
window never mixes two sources.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import math
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.components.weather import (
    ATTR_WEATHER_HUMIDITY,
    ATTR_WEATHER_PRESSURE,
    ATTR_WEATHER_PRESSURE_UNIT,
    ATTR_WEATHER_TEMPERATURE,
    ATTR_WEATHER_TEMPERATURE_UNIT,
    ATTR_WEATHER_WIND_GUST_SPEED,
    ATTR_WEATHER_WIND_SPEED_UNIT,
)
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    PERCENTAGE,
    UnitOfDensity,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.core import State
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    NitrogenDioxideConcentrationConverter,
    OzoneConcentrationConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .const import (
    ELEVATION_SOURCE_OPEN_METEO,
    CONF_GUST_SENSORS,
    CONF_HUMIDITY_SENSORS,
    CONF_NO2_SENSORS,
    CONF_OZONE_SENSORS,
    CONF_PM25_SENSORS,
    CONF_PRESSURE_SENSORS,
    CONF_SURFACE_PRESSURE_SENSORS,
    CONF_TEMPERATURE_SENSORS,
    FORECAST_WINDOW_HOURS,
    OPEN_METEO_AQ_LABEL,
    OPEN_METEO_LABEL,
    PRESSURE_CHANGE_WINDOWS,
    RANGE_WINDOW_HOURS,
    SERVICE_AIR_QUALITY,
    SERVICE_WEATHER,
    SOURCE_OPEN_METEO,
)
from .open_meteo import OpenMeteoForecast, normalize_unit
from .windows import (
    Series,
    change,
    forecast_change,
    time_weighted_mean,
    value_max,
    value_range,
)


@dataclass(frozen=True, slots=True)
class Measure:
    """One weather measure and where its values can come from."""

    key: str
    # Config option holding the user's own sensors for this measure.
    option: str
    device_class: SensorDeviceClass
    unit: str
    converter: type[BaseUnitConverter] | None
    open_meteo_variable: str
    # Weather entity attribute and the attribute naming its unit. With no
    # unit attribute the unit is fixed (humidity is always %). None for
    # measures a weather entity doesn't have.
    weather_attribute: str | None
    weather_unit_attribute: str | None
    # Which Open-Meteo service has it.
    service: str = SERVICE_WEATHER
    # Also compute yesterday's calendar-day average (local time).
    previous_day_average: bool = False

    def convert(self, value: Any, unit: Any) -> float | None:
        """Convert a raw value to this measure's unit, or None if unusable."""
        if value is None:
            return None
        unit = normalize_unit(unit)
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number):
            # "nan" or "inf" (a template sensor can report them) is no
            # reading, not a number to compute with.
            return None
        if self.converter is None:
            return number if unit == self.unit else None
        if unit not in self.converter.VALID_UNITS:
            return None
        return self.converter.convert(number, unit, self.unit)

    def read_sensor(self, state: State | None) -> float | None:
        """A sensor's value in this measure's unit, from its own unit metadata."""
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return self.convert(state.state, state.attributes.get(ATTR_UNIT_OF_MEASUREMENT))

    def read_weather(self, state: State | None) -> float | None:
        """A weather entity's value for this measure, or None if it lacks one."""
        if (
            self.weather_attribute is None
            or state is None
            or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ):
            return None
        unit = (
            state.attributes.get(self.weather_unit_attribute)
            if self.weather_unit_attribute
            else self.unit
        )
        return self.convert(state.attributes.get(self.weather_attribute), unit)


PRESSURE = Measure(
    key="pressure",
    option=CONF_PRESSURE_SENSORS,
    device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
    unit=UnitOfPressure.HPA,
    converter=PressureConverter,
    open_meteo_variable="pressure_msl",
    weather_attribute=ATTR_WEATHER_PRESSURE,
    weather_unit_attribute=ATTR_WEATHER_PRESSURE_UNIT,
)
# Station (surface) pressure: what the person is actually exposed to. A
# weather entity's pressure is sea-level, so it isn't used here.
SURFACE_PRESSURE = Measure(
    key="surface_pressure",
    option=CONF_SURFACE_PRESSURE_SENSORS,
    device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
    unit=UnitOfPressure.HPA,
    converter=PressureConverter,
    open_meteo_variable="surface_pressure",
    weather_attribute=None,
    weather_unit_attribute=None,
)
TEMPERATURE = Measure(
    key="temperature",
    option=CONF_TEMPERATURE_SENSORS,
    device_class=SensorDeviceClass.TEMPERATURE,
    unit=UnitOfTemperature.CELSIUS,
    converter=TemperatureConverter,
    open_meteo_variable="temperature_2m",
    weather_attribute=ATTR_WEATHER_TEMPERATURE,
    weather_unit_attribute=ATTR_WEATHER_TEMPERATURE_UNIT,
)
HUMIDITY = Measure(
    key="humidity",
    option=CONF_HUMIDITY_SENSORS,
    device_class=SensorDeviceClass.HUMIDITY,
    unit=PERCENTAGE,
    converter=None,
    open_meteo_variable="relative_humidity_2m",
    weather_attribute=ATTR_WEATHER_HUMIDITY,
    weather_unit_attribute=None,
)
GUST = Measure(
    key="gust",
    option=CONF_GUST_SENSORS,
    device_class=SensorDeviceClass.WIND_SPEED,
    unit=UnitOfSpeed.KILOMETERS_PER_HOUR,
    converter=SpeedConverter,
    open_meteo_variable="wind_gusts_10m",
    weather_attribute=ATTR_WEATHER_WIND_GUST_SPEED,
    weather_unit_attribute=ATTR_WEATHER_WIND_SPEED_UNIT,
)

# Air quality: no weather entity step. NO2 and ozone sensors in ppb or ppm
# are converted with Home Assistant's own converters (at 20 °C, 1 atm).
PM25 = Measure(
    key="pm25",
    option=CONF_PM25_SENSORS,
    device_class=SensorDeviceClass.PM25,
    unit=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
    converter=None,
    open_meteo_variable="pm2_5",
    weather_attribute=None,
    weather_unit_attribute=None,
    service=SERVICE_AIR_QUALITY,
    previous_day_average=True,
)
NITROGEN_DIOXIDE = Measure(
    key="nitrogen_dioxide",
    option=CONF_NO2_SENSORS,
    device_class=SensorDeviceClass.NITROGEN_DIOXIDE,
    unit=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
    converter=NitrogenDioxideConcentrationConverter,
    open_meteo_variable="nitrogen_dioxide",
    weather_attribute=None,
    weather_unit_attribute=None,
    service=SERVICE_AIR_QUALITY,
    previous_day_average=True,
)
OZONE = Measure(
    key="ozone",
    option=CONF_OZONE_SENSORS,
    device_class=SensorDeviceClass.OZONE,
    unit=UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
    converter=OzoneConcentrationConverter,
    open_meteo_variable="ozone",
    weather_attribute=None,
    weather_unit_attribute=None,
    service=SERVICE_AIR_QUALITY,
    previous_day_average=True,
)

MEASURES: tuple[Measure, ...] = (
    PRESSURE,
    SURFACE_PRESSURE,
    TEMPERATURE,
    HUMIDITY,
    GUST,
    PM25,
    NITROGEN_DIOXIDE,
    OZONE,
)


@dataclass(frozen=True, slots=True)
class Reading:
    """One measure's values at one moment, all from one source.

    values holds "current", "change_<h>h", "range_24h" and "max_24h". None
    means unavailable, never 0.
    """

    source: str
    source_label: str
    source_entity_id: str | None
    values: dict[str, float | None]


@dataclass(frozen=True, slots=True)
class WeatherSnapshot:
    """Every measure at one moment, for a place or a traveller's spot."""

    readings: dict[str, Reading] = field(default_factory=dict)
    # Pressure forecast for the next 24 h: always from Open-Meteo.
    forecast_change_24h: float | None = None
    # Elevation in metres and where it came from: Home Assistant's setting,
    # or Open-Meteo's model elevation for the spot.
    elevation: float | None = None
    elevation_source: str | None = None
    # A traveller's elevation minus the place's, in metres.
    elevation_change_from_home: float | None = None
    # Lightning over the place's window (own sensors only).
    lightning_strikes: int | None = None
    lightning_closest_km: float | None = None
    lightning_window_hours: int | None = None
    # How the strike counter is read (lightning.py), and how that was
    # decided: "detected", "guessed" or "your setting".
    lightning_count_mode: str | None = None
    lightning_count_mode_source: str | None = None
    # When strike counting started, if history doesn't cover the whole
    # window (a new sensor, or one picked just now); a timestamp.
    lightning_counted_since: float | None = None
    # Whether the distance sensor has a value right now (if not, the
    # closest-strike entity is unavailable rather than unknown).
    lightning_distance_known: bool = False

    def value(self, measure: str, name: str) -> float | None:
        """One value, or None if that measure has no source right now."""
        reading = self.readings.get(measure)
        return reading.values.get(name) if reading else None


# The latest data from each Open-Meteo service, or None if unavailable.
type Forecasts = dict[str, OpenMeteoForecast | None]

CHANGE_WINDOWS = tuple(sorted({*PRESSURE_CHANGE_WINDOWS, 24}))


def previous_day(now: float) -> tuple[float, float]:
    """Start and end of yesterday, as a calendar day in local time."""
    local_now = dt_util.as_local(dt_util.utc_from_timestamp(now))
    today = dt_util.start_of_local_day(local_now)
    yesterday = dt_util.start_of_local_day(local_now - timedelta(days=1))
    return yesterday.timestamp(), today.timestamp()


def build_reading(
    measure: Measure,
    source: str,
    label: str,
    entity_id: str | None,
    series: Series,
    now: float,
) -> Reading | None:
    """Compute every window from one source's series, or None if no value now."""
    current = series.value_at(now)
    if current is None:
        return None
    values: dict[str, float | None] = {"current": current}
    for hours in CHANGE_WINDOWS:
        values[f"change_{hours}h"] = change(series, now, hours)
    values["range_24h"] = value_range(series, now, RANGE_WINDOW_HOURS)
    values["max_24h"] = value_max(series, now, RANGE_WINDOW_HOURS)
    if measure.previous_day_average:
        values["previous_day_average"] = time_weighted_mean(
            series, *previous_day(now)
        )
    return Reading(source, label, entity_id, values)


def open_meteo_reading(
    measure: Measure, forecasts: Forecasts, now: float
) -> Reading | None:
    """One measure from its Open-Meteo service alone, or None if missing."""
    forecast = forecasts.get(measure.service)
    if forecast is None:
        return None
    series = forecast.hourly.get(measure.open_meteo_variable)
    if series is None:
        return None
    label = (
        OPEN_METEO_AQ_LABEL
        if measure.service == SERVICE_AIR_QUALITY
        else OPEN_METEO_LABEL
    )
    return build_reading(measure, SOURCE_OPEN_METEO, label, None, series, now)


def pressure_forecast(forecast: OpenMeteoForecast | None, now: float) -> float | None:
    """Sea-level pressure change over the next 24 h, from Open-Meteo."""
    if forecast is None:
        return None
    return forecast_change(
        forecast.hourly[PRESSURE.open_meteo_variable], now, FORECAST_WINDOW_HOURS
    )


def open_meteo_snapshot(forecasts: Forecasts, now: float) -> WeatherSnapshot | None:
    """Every measure from Open-Meteo alone (a traveller's readings)."""
    forecast = forecasts.get(SERVICE_WEATHER)
    if forecast is None:
        return None
    readings = {
        measure.key: reading
        for measure in MEASURES
        if (reading := open_meteo_reading(measure, forecasts, now)) is not None
    }
    return WeatherSnapshot(
        readings=readings,
        forecast_change_24h=pressure_forecast(forecast, now),
        elevation=forecast.elevation,
        elevation_source=(
            ELEVATION_SOURCE_OPEN_METEO if forecast.elevation is not None else None
        ),
    )
