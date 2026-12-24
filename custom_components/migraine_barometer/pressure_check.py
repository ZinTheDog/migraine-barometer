"""Spot a station pressure sensor picked as a sea-level one.

Used by the setup and Configure screens to warn, never to refuse. It
compares each sensor picked as sea-level pressure with Open-Meteo's
sea-level pressure for home now, and with the station pressure expected at
home's elevation. Whenever that can't be judged (online data off or
unreachable, no elevation, no recent reading, or the two expected values
too close) it says nothing.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .measures import PRESSURE
from .open_meteo import OpenMeteoClient

_LOGGER = logging.getLogger(__name__)

# The longest a setup screen waits for Open-Meteo, in seconds.
CHECK_TIMEOUT = 10

# An older reading isn't compared with the pressure now. Weather stations
# report every few minutes; over 2 hours the pressure rarely moves by more
# than the margins below.
MAX_READING_AGE = timedelta(hours=2)

# The smallest difference between sea-level and station pressure that can be
# judged, in hPa (about 40 m of elevation). A home weather sensor and the
# online model can each be a hPa or two out, so with less than this a
# correct sea-level sensor could look like a station one.
MIN_GAP_HPA = 5.0

# How close to the expected station pressure a reading has to be, as a share
# of that difference. A quarter means it's at least three times nearer to
# station pressure than to sea level, which also covers the estimate below
# being a few percent out on hot or cold days.
STATION_SHARE = 0.25


def station_pressure(sea_level_hpa: float, elevation_m: float) -> float:
    """The pressure expected at an elevation, from the sea-level pressure.

    The barometric formula of the ICAO standard atmosphere (Doc 7488).
    """
    return sea_level_hpa * (1 - 2.25577e-5 * elevation_m) ** 5.25588


def looks_like_station(reading: float, sea_level: float, elevation_m: float) -> bool:
    """Whether a reading (hPa) is clearly station, not sea-level, pressure."""
    station = station_pressure(sea_level, elevation_m)
    gap = abs(sea_level - station)
    return gap >= MIN_GAP_HPA and abs(reading - station) <= STATION_SHARE * gap


async def async_station_sensors(
    hass: HomeAssistant, entity_ids: list[str], use_online: bool
) -> list[str]:
    """Names of the picked sea-level sensors that look like station ones.

    Never raises: a check that fails must not stop setup.
    """
    if not use_online:
        # Online data is off, so nothing is sent to Open-Meteo.
        return []
    try:
        oldest = dt_util.utcnow() - MAX_READING_AGE
        readings = {
            state.name: value
            for entity_id in entity_ids
            if (state := hass.states.get(entity_id)) is not None
            and state.last_reported >= oldest
            and (value := PRESSURE.read_sensor(state)) is not None
        }
        if not readings:
            return []
        client = OpenMeteoClient(async_get_clientsession(hass))
        async with asyncio.timeout(CHECK_TIMEOUT):
            forecast = await client.async_get_hourly(
                hass.config.latitude, hass.config.longitude
            )
        sea_level = forecast.hourly[PRESSURE.open_meteo_variable].value_at(
            dt_util.utcnow().timestamp()
        )
        # The same rule as the Elevation sensor: Home Assistant's setting,
        # unless it's unset or 0, then Open-Meteo's elevation for home.
        elevation = hass.config.elevation or forecast.elevation
        if sea_level is None or elevation is None:
            return []
        return [
            name
            for name, value in readings.items()
            if looks_like_station(value, sea_level, elevation)
        ]
    except Exception as err:  # noqa: BLE001 - only a warning depends on it
        # The type only: an error's text could hold the location.
        _LOGGER.debug("Pressure sensor check skipped (%s)", type(err).__name__)
        return []
