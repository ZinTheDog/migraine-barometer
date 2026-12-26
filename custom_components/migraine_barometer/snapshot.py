"""The conditions snapshot taken when an attack is logged.

At home it holds the place device's values; while the person is
travelling, their away readings instead. Each value is stored in metric
(the entities' native units) with its source. A value with no number is
stored as null with a reason, never as 0. Coordinates, rounded to 2
decimals (about 1 km), are stored only while travelling. The city, state
and country are stored only for a person who turned that on, and only when
the phone app's own answer is sure to be for where they are (city.py).

Timing: the values are the current ones when the start action runs.
When the onset is within the last hour, that's the onset. For an onset
logged later than that, the current values are the closest available;
the snapshot says so ("late": true, with the gap in minutes) so analysis
can leave them out or weigh them.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Final

from homeassistant.util import dt as dt_util

from .measures import WeatherSnapshot
from .const import PRESSURE_CHANGE_WINDOWS
from .person import EXPERIENCED_KEY, PersonCoordinator, PersonSnapshot

SNAPSHOT_VERSION: Final = 1
ON_TIME: Final = timedelta(hours=1)

REASON_NO_SOURCE: Final = "No source available"
REASON_NO_LIGHTNING: Final = "No lightning sensor picked"
REASON_PLACE_ONLY: Final = "Measured only at the place"
REASON_AT_PLACE: Final = "At the place"
REASON_NO_DATA: Final = "No data yet"


def _value(snap: WeatherSnapshot | None, description: Any) -> dict[str, Any]:
    # Imported here: sensor.py imports this package's __init__.
    from .sensor import REASON_NO_HISTORY, _reason, _source_attributes

    if snap is None:
        return {"value": None, "reason": REASON_NO_DATA}
    value = description.value_fn(snap)
    if value is None:
        reason = _reason(snap, description)
        if reason is None and description.measure in snap.readings:
            # The source works, but its history is too short for this window.
            reason = REASON_NO_HISTORY
        return {"value": None, "reason": reason or REASON_NO_SOURCE}
    item: dict[str, Any] = {"value": value}
    if description.native_unit_of_measurement:
        item["unit"] = description.native_unit_of_measurement
    if source := _source_attributes(snap, description).get("source"):
        item["source"] = source
    return item


def build_snapshot(
    place_data: WeatherSnapshot | None,
    options: dict[str, Any],
    person: PersonCoordinator,
    onset: datetime,
) -> dict[str, Any]:
    """The snapshot for one person at the moment the start action runs."""
    from .sensor import AWAY_DESCRIPTIONS, PLACE_DESCRIPTIONS, _lightning_descriptions

    now = dt_util.utcnow()
    who: PersonSnapshot | None = person.data
    travelling = bool(who and who.travelling)
    gap = max(now - onset, timedelta(0))

    values: dict[str, dict[str, Any]] = {}
    away = who.away if who else None
    if travelling:
        for description in AWAY_DESCRIPTIONS:
            key = description.key.removeprefix("away_")
            if key == "elevation_change":
                key = "elevation_change_from_home"
            values[key] = _value(away, description)
        for key in ("lightning_strikes", "lightning_closest"):
            values[key] = {"value": None, "reason": REASON_PLACE_ONLY}
    else:
        for description in PLACE_DESCRIPTIONS:
            if description.key != "weather_source":
                values[description.key] = _value(place_data, description)
        values["elevation_change_from_home"] = {"value": None, "reason": REASON_AT_PLACE}
        lightning = {d.key: d for d in _lightning_descriptions(options)}
        for key in ("lightning_strikes", "lightning_closest"):
            values[key] = (
                _value(place_data, lightning[key])
                if key in lightning
                else {"value": None, "reason": REASON_NO_LIGHTNING}
            )
        if lightning and place_data is not None:
            values["lightning_window_hours"] = {
                "value": place_data.lightning_window_hours,
                "unit": "h",
            }

    # Sunlight over the last 24 hours (0.2): Open-Meteo only, no entities.
    source = away if travelling else place_data
    for key, unit in (("sunshine_24h", "h"), ("shortwave_radiation_24h", "W/m²")):
        value = getattr(source, key) if source is not None else None
        values[key] = (
            {"value": value, "unit": unit, "source": "Open-Meteo"}
            if value is not None
            else {"value": None, "reason": REASON_NO_SOURCE if source else REASON_NO_DATA}
        )

    # Pressure where you are (0.2): what the person was exposed to, with
    # every window, including the change from travelling itself.
    from .sensor import REASON_NO_HISTORY

    experienced = who.experienced if who else None
    for name in ("current", *(f"change_{h}h" for h in PRESSURE_CHANGE_WINDOWS)):
        key = EXPERIENCED_KEY if name == "current" else f"{EXPERIENCED_KEY}_{name}"
        if experienced is None:
            values[key] = {
                "value": None,
                "reason": REASON_NO_SOURCE if who else REASON_NO_DATA,
            }
        elif (value := experienced.values.get(name)) is None:
            values[key] = {"value": None, "reason": REASON_NO_HISTORY}
        else:
            values[key] = {
                "value": value,
                "unit": "hPa",
                "source": experienced.sources[name],
            }

    snapshot: dict[str, Any] = {
        "version": SNAPSHOT_VERSION,
        "taken_at": now.isoformat(),
        "late": gap > ON_TIME,
        "minutes_after_onset": round(gap.total_seconds() / 60),
        "location": who.location if who else None,
        "location_assumed": bool(who.assumed) if who else True,
        "travelling": travelling,
        "distance_km": round(who.distance_km)
        if who and who.distance_km is not None
        else None,
        "values": values,
    }
    if travelling and who and who.spot is not None:
        snapshot["coordinates"] = {"latitude": who.spot[0], "longitude": who.spot[1]}
    snapshot.update(person.city())
    return snapshot
