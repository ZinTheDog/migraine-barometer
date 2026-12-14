"""The travel radius: when a person counts as travelling.

A person is "at home" for weather data unless there is evidence that
they're far away: a position beyond the travel radius from the place. The
radius is stored in km and shown in the Home Assistant instance's own
length unit (miles for US customary).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.util import location as location_util
from homeassistant.util.unit_conversion import DistanceConverter

from .units import CONF_UNIT_DISTANCE, chosen_unit

# Default radius in each unit system: 20 mi is about 32 km. It comes
# from how coarse online weather data is, not from migraine research.
DEFAULT_RADIUS: dict[str, float] = {
    UnitOfLength.KILOMETERS: 32,
    UnitOfLength.MILES: 20,
}

# Accepted range in each unit system (about 5-500 km).
RADIUS_LIMITS: dict[str, tuple[float, float]] = {
    UnitOfLength.KILOMETERS: (5, 500),
    UnitOfLength.MILES: (3, 300),
}

# Hysteresis: travelling starts beyond the radius and stops only once back
# inside this share of it, so it doesn't flip on and off at the edge.
STOP_FRACTION = 0.75


def display_unit(hass: HomeAssistant, options: Mapping[str, Any] | None = None) -> str:
    """The distance unit the user sees: the place's choice, else km, or mi
    for US customary."""
    if options and (chosen := chosen_unit(options, CONF_UNIT_DISTANCE)):
        return chosen
    unit = hass.config.units.length_unit
    return UnitOfLength.MILES if unit == UnitOfLength.MILES else UnitOfLength.KILOMETERS


def to_km(value: float, unit: str) -> float:
    """Convert a radius from the user's unit to km."""
    return DistanceConverter.convert(value, unit, UnitOfLength.KILOMETERS)


def from_km(value_km: float, unit: str) -> float:
    """Convert a radius in km to the user's unit."""
    return DistanceConverter.convert(value_km, UnitOfLength.KILOMETERS, unit)


def default_radius_km(
    hass: HomeAssistant, options: Mapping[str, Any] | None = None
) -> float:
    """The default radius in the unit the user sees, in km."""
    unit = display_unit(hass, options)
    return to_km(DEFAULT_RADIUS[unit], unit)


def distance_km(
    latitude: float, longitude: float, home_latitude: float, home_longitude: float
) -> float | None:
    """Distance between two points in km, using Home Assistant's helper."""
    meters = location_util.distance(latitude, longitude, home_latitude, home_longitude)
    return None if meters is None else meters / 1000


def is_travelling(was_travelling: bool, distance: float | None, radius_km: float) -> bool:
    """Travelling or not, with hysteresis.

    No distance (no usable position) means not travelling: home is the
    default unless there's evidence of travel.
    """
    if distance is None:
        return False
    if was_travelling:
        return distance >= radius_km * STOP_FRACTION
    return distance > radius_km
