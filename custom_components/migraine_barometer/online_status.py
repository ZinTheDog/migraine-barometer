"""The place's Online data status: whether Open-Meteo is answering, and why not.

Home Assistant drops an unavailable entity's attributes, so a measure that
is unavailable because Open-Meteo is down can't say why itself. This status, shown by a diagnostic sensor on the place's
device, says it instead: Working, Failing or Off, and while failing since
when, the cause, the next try, and which of the place's values are
unavailable because of it.

Nothing here holds a URL, coordinates or a person's name: travellers'
spots are only counted.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final

from homeassistant.util import dt as dt_util

from .const import SERVICE_AIR_QUALITY, SERVICE_WEATHER
from .measures import MEASURES

if TYPE_CHECKING:
    from .coordinator import OpenMeteoCoordinator, OpenMeteoPool
    from .measures import WeatherSnapshot

STATUS_WORKING: Final = "working"
STATUS_FAILING: Final = "failing"
STATUS_OFF: Final = "off"
STATUSES: Final = [STATUS_WORKING, STATUS_FAILING, STATUS_OFF]

# How the place's values are named in the status (lower case, mid-sentence).
_LABELS: Final = {
    "pressure": "pressure",
    "surface_pressure": "surface pressure",
    "temperature": "temperature",
    "humidity": "humidity",
    "gust": "wind gust",
    "pm25": "PM2.5",
    "nitrogen_dioxide": "nitrogen dioxide",
    "ozone": "ozone",
}
_SERVICE_NAMES: Final = {
    SERVICE_WEATHER: "weather",
    SERVICE_AIR_QUALITY: "air quality",
}


@dataclass(frozen=True, slots=True)
class OnlineStatus:
    """The status and, while failing, its details."""

    state: str
    since: datetime | None = None
    error: str | None = None
    next_try: datetime | None = None
    affected: list[str] = field(default_factory=list)
    away_spots_failing: int = 0
    message: str | None = None


def _when(moment: datetime) -> str:
    """A local time: "14:05" today, "Tue 8 Dec, 14:05" on another day."""
    local = dt_util.as_local(moment)
    if local.date() == dt_util.now().date():
        return local.strftime("%H:%M")
    return f"{local.strftime('%a')} {local.day} {local.strftime('%b, %H:%M')}"


def _join(items: list[str]) -> str:
    return ", ".join(items)


def online_status(
    place: dict[str, OpenMeteoCoordinator],
    pools: list[OpenMeteoPool],
    snapshot: WeatherSnapshot | None,
    weather_entity_picked: bool,
) -> OnlineStatus:
    """Work out the status from the place's Open-Meteo coordinators.

    place maps each service to the place's own coordinator (empty when the
    "Use online data" switch is off); pools are the per-service pools, used
    only to count travellers' spots that are failing.
    """
    if not place:
        return OnlineStatus(STATUS_OFF)
    away = sum(
        pool.failing_elsewhere(place.get(pool.service)) for pool in pools
    )
    failing = {
        service: coordinator
        for service, coordinator in place.items()
        if not coordinator.last_update_success
    }
    if not failing:
        message = None
        if away:
            message = (
                f"Open-Meteo is answering for this place. "
                f"Readings for {away} spot{'s' if away != 1 else ''} outside the home area "
                "aren't coming through right now."
            )
        return OnlineStatus(STATUS_WORKING, away_spots_failing=away, message=message)

    # The longest-running outage leads; its cause is the one shown.
    ordered = sorted(
        failing.values(),
        key=lambda c: c.failing_since or dt_util.utcnow(),
    )
    first = ordered[0]
    since = first.failing_since
    error = first.last_cause or "Unreadable answer"
    tries = [c.next_try for c in ordered if c.next_try is not None]
    next_try = min(tries) if tries else None

    affected: list[str] = []
    readings = snapshot.readings if snapshot is not None else {}
    for measure in MEASURES:
        if measure.service in failing and measure.key not in readings:
            affected.append(_LABELS.get(measure.key, measure.key))
    if SERVICE_WEATHER in failing and snapshot is not None:
        if snapshot.forecast_change_24h is None:
            affected.append("pressure forecast")
        if snapshot.elevation is None:
            affected.append("elevation")

    services = " and ".join(
        _SERVICE_NAMES[s] for s in (SERVICE_WEATHER, SERVICE_AIR_QUALITY) if s in failing
    )
    parts = [f"Open-Meteo {services} down" + (f" since {_when(since)}" if since else "")]
    parts[0] += f" — {error}."
    if next_try is not None:
        parts.append(f"Trying again at {_when(next_try)}.")
    if affected:
        parts.append(f"Unavailable now: {_join(affected)}.")
    else:
        parts.append("Other sources are filling in, so nothing is unavailable.")
    if not weather_entity_picked and any(
        label in affected for label in ("pressure", "temperature", "humidity")
    ):
        parts.append(
            "Tip: pick a weather entity under Configure as a backup for "
            "when online data is down."
        )
    if away:
        parts.append(
            f"Readings for {away} spot{'s' if away != 1 else ''} outside the home area "
            "aren't coming through either."
        )
    return OnlineStatus(
        STATUS_FAILING,
        since=since,
        error=error,
        next_try=next_try,
        affected=affected,
        away_spots_failing=away,
        message=" ".join(parts),
    )


def status_attributes(status: OnlineStatus) -> dict[str, Any]:
    """The sensor's attributes: details only while something is failing."""
    attributes: dict[str, Any] = {"away_spots_failing": status.away_spots_failing}
    if status.state == STATUS_FAILING:
        attributes |= {
            "since": status.since.isoformat() if status.since else None,
            "error": status.error,
            "next_try": status.next_try.isoformat() if status.next_try else None,
            "affected": status.affected,
        }
    if status.message:
        attributes["message"] = status.message
    return attributes
