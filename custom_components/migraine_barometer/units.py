"""Starting display units, chosen when the place is set up (step 2).

Calculations and storage stay metric (hPa, °C, km/h, m, km). Each choice
defaults to following Home Assistant's unit system.

Sensor units are applied only the documented way: as each sensor's
suggested_unit_of_measurement, which Home Assistant uses when the sensor
is first created. After that, the user changes a sensor's unit in its own
settings; the integration never rewrites it. The distance choice also sets
the unit of the travel radius and the Travelling sensor's attributes,
which are the integration's own values.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

from homeassistant.const import (
    UnitOfLength,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)

FOLLOW_HA: Final = "follow_ha"

CONF_UNIT_TEMPERATURE: Final = "unit_temperature"
CONF_UNIT_PRESSURE: Final = "unit_pressure"
CONF_UNIT_WIND: Final = "unit_wind"
CONF_UNIT_ELEVATION: Final = "unit_elevation"
CONF_UNIT_DISTANCE: Final = "unit_distance"

# The choices for each option, after "Follow Home Assistant".
UNIT_CHOICES: Final[dict[str, tuple[str, ...]]] = {
    CONF_UNIT_TEMPERATURE: (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT),
    CONF_UNIT_PRESSURE: (
        UnitOfPressure.HPA,
        UnitOfPressure.INHG,
        UnitOfPressure.MBAR,
        UnitOfPressure.MMHG,
    ),
    CONF_UNIT_WIND: (
        UnitOfSpeed.KILOMETERS_PER_HOUR,
        UnitOfSpeed.MILES_PER_HOUR,
        UnitOfSpeed.METERS_PER_SECOND,
    ),
    CONF_UNIT_ELEVATION: (UnitOfLength.METERS, UnitOfLength.FEET),
    CONF_UNIT_DISTANCE: (UnitOfLength.KILOMETERS, UnitOfLength.MILES),
}

DEFAULT_UNITS: Final = {key: FOLLOW_HA for key in UNIT_CHOICES}


def chosen_unit(options: Mapping[str, Any], key: str) -> str | None:
    """The unit picked for one kind of value, or None to follow Home Assistant."""
    unit = options.get(key, FOLLOW_HA)
    return unit if unit in UNIT_CHOICES[key] else None

