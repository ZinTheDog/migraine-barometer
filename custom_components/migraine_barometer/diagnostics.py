"""Diagnostics for support (Settings > Devices & services > Download diagnostics).

People share these files in public bug reports, so they hold only how the
integration is set up and whether its sources work. Never: names, entity
IDs (they often contain names), coordinates, the zone, the city, or anything about
logged attacks, not even how many. Each setting is reduced to its shape:
whether it's set, how many sources it lists, or a plain number or switch.
"""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import MigraineBarometerConfigEntry
from .coordinator import OpenMeteoCoordinator, OpenMeteoPool

REDACTED = "**REDACTED**"


def _shape(value: Any) -> Any:
    """A setting without anything that could identify a home or a person."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return value
    if isinstance(value, (list, tuple)):
        return f"{len(value)} selected"
    return REDACTED


def _shapes(data: Any) -> dict[str, Any]:
    return {key: _shape(value) for key, value in dict(data).items()}


def _online(coordinator: OpenMeteoCoordinator) -> dict[str, Any]:
    return {
        "last_update_success": coordinator.last_update_success,
        # Errors name only the HTTP status or error type (open_meteo.py).
        "last_error": str(coordinator.last_exception)
        if not coordinator.last_update_success and coordinator.last_exception
        else None,
        "failures_in_a_row": coordinator.failures,
        "update_interval_minutes": coordinator.update_interval.total_seconds() / 60
        if coordinator.update_interval
        else None,
    }


def _pool(pool: OpenMeteoPool | None) -> dict[str, Any] | None:
    if pool is None:
        return None
    return {"active_locations": pool.active_locations}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry
) -> dict[str, Any]:
    """The place's setup and source health, with nothing personal."""
    data = entry.runtime_data
    weather = data.weather.data
    place_online = {
        service: _online(coordinator)
        for service, coordinator in data.weather.online.items()
    }
    return {
        "entry": {
            "version": f"{entry.version}.{entry.minor_version}",
            "data": _shapes(entry.data),
            "options": _shapes(entry.options),
        },
        # Not whether anyone is travelling: that says who is away from home.
        "people": [
            {"data": _shapes(subentry.data)} for subentry in entry.subentries.values()
        ],
        "place": {
            "last_update_success": data.weather.last_update_success,
            # Which kind of source each measure uses right now (sensor,
            # weather or open_meteo), never which entity.
            "sources": {
                key: reading.source for key, reading in weather.readings.items()
            }
            if weather
            else None,
            "open_meteo": place_online,
        },
        "open_meteo_pools": {
            "weather": _pool(data.pool),
            "air_quality": _pool(data.air_quality_pool),
        },
    }
