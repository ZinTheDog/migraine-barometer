"""The forecast card's websocket reply.

Builds the reply for a person (following them when they travel) or for
the place. Read-only: nothing here changes anything. The reply never
holds coordinates or anything from the attack log except how many
attacks the person has logged (for the learning stage).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfPressure, UnitOfSpeed, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .const import DOMAIN, SERVICE_AIR_QUALITY, SERVICE_WEATHER
from .coordinator import OpenMeteoCoordinator
from .forecast_card import (
    PRESSURE_DIGITS,
    Inputs,
    Units,
    build_changes,
    build_days,
    is_stale,
)
from .patterns import in_use, stage_of
from .person import SOURCE_RECORDED

SOURCE: Final = "Open-Meteo"
LOCATION_HOME: Final = "home"
LOCATION_AWAY: Final = "away"

REASON_ONLINE_OFF: Final = "online_data_off"
REASON_NO_DATA_YET: Final = "no_data_yet"
REASON_FAILING: Final = "failing"
REASON_TOO_OLD: Final = "too_old"



def _unit_of(hass: HomeAssistant, entry: ConfigEntry, key: str) -> str | None:
    """The unit the place's own entity for this measure is shown in."""
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_{key}"
    )
    state = hass.states.get(entity_id) if entity_id else None
    return state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None


def units_for(hass: HomeAssistant, entry: ConfigEntry) -> Units:
    """Units from the place's Pressure, Highest wind gust and Temperature
    entities (whatever the user chose for them), metric if unknown."""
    pressure = _unit_of(hass, entry, "pressure")
    if pressure not in PressureConverter.VALID_UNITS:
        pressure = UnitOfPressure.HPA
    speed = _unit_of(hass, entry, "max_wind_gust_24h")
    if speed not in SpeedConverter.VALID_UNITS:
        speed = UnitOfSpeed.KILOMETERS_PER_HOUR
    temperature = _unit_of(hass, entry, "temperature")
    if temperature not in TemperatureConverter.VALID_UNITS:
        temperature = UnitOfTemperature.CELSIUS
    daily, hourly = PRESSURE_DIGITS.get(pressure, (2, 3))
    return Units(
        pressure_digits=daily,
        pressure_hourly_digits=hourly,
        pressure=pressure,
        speed=speed,
        temperature=temperature,
        to_pressure=PressureConverter.converter_factory(UnitOfPressure.HPA, pressure),
        to_speed=SpeedConverter.converter_factory(
            UnitOfSpeed.KILOMETERS_PER_HOUR, speed
        ),
        to_temperature=TemperatureConverter.converter_factory(
            UnitOfTemperature.CELSIUS, temperature
        ),
        to_temperature_delta=TemperatureConverter.converter_factory_allow_none(
            UnitOfTemperature.CELSIUS, temperature
        ),
    )


def _sources(
    entry: ConfigEntry, person: str | None
) -> tuple[dict[str, OpenMeteoCoordinator], bool]:
    """The Open-Meteo coordinators to read and whether they're a
    traveller's own."""
    data = entry.runtime_data
    if person is not None and (who := data.people.get(person)) is not None:
        away = who.away_online()
        if away:
            return away, True
    return data.weather.online, False


def _unavailable(
    weather: OpenMeteoCoordinator | None, online_on: bool, now: datetime
) -> dict[str, Any]:
    if not online_on:
        return {"code": REASON_ONLINE_OFF, "since": None, "cause": None}
    if weather is None or weather.fetched_at is None:
        if weather is not None and weather.failing_since is not None:
            return {
                "code": REASON_FAILING,
                "since": dt_util.as_local(weather.failing_since).isoformat(),
                "cause": weather.last_cause,
            }
        return {"code": REASON_NO_DATA_YET, "since": None, "cause": None}
    if weather.failing_since is not None:
        return {
            "code": REASON_FAILING,
            "since": dt_util.as_local(weather.failing_since).isoformat(),
            "cause": weather.last_cause,
        }
    return {"code": REASON_TOO_OLD, "since": None, "cause": None}


def _measured(entry: ConfigEntry, person: str | None) -> dict[int, float | None]:
    """The pressure change just measured, in hPa over the last 3 and 6
    hours: where the person is (Pressure where you are), else the place's.

    A window that started before the person arrived where they are now
    (recorded across a trip) is left out: its change is mostly the move
    up or down in elevation, not the weather, and would read as a huge
    fall. Today then uses the forecast's own past hours for the spot."""
    data = entry.runtime_data
    values: dict[str, float | None] | None = None
    who = data.people.get(person) if person is not None else None
    snapshot = who.data if who is not None else None
    if snapshot is not None and snapshot.experienced is not None:
        experienced = snapshot.experienced
        values = {
            name: None if experienced.sources.get(name) == SOURCE_RECORDED else value
            for name, value in experienced.values.items()
        }
    elif who is not None and who.away_online():
        # Away, but Pressure where you are has no value for the spot yet
        # (its first forecast only just arrived): the place's change at
        # home says nothing about the spot, so today uses the forecast.
        return {}
    elif data.weather is not None and data.weather.data is not None and (
        reading := data.weather.data.readings.get("pressure")
    ) is not None:
        values = reading.values
    if not values:
        return {}
    return {hours: values.get(f"change_{hours}h") for hours in (3, 6)}


def forecast_state(
    hass: HomeAssistant, entry: ConfigEntry, person: str | None
) -> dict[str, Any]:
    """The small part of the reply that tells the card to fetch again:
    when the forecast was fetched, whether it's stale, home or away, the
    history's status, and the version of the person's fit."""
    sources, away = _sources(entry, person)
    weather = sources.get(SERVICE_WEATHER)
    fetched_at = weather.fetched_at if weather is not None else None
    history = entry.runtime_data.history
    who = entry.runtime_data.people.get(person) if person is not None else None
    snapshot = who.data if who is not None else None
    return {
        # Away with no position to go by: the place's weather is shown
        # (the card says so rather than "At home").
        "home_fallback": bool(snapshot is not None and snapshot.home_fallback and not away),
        "forecast_time": dt_util.as_local(
            dt_util.utc_from_timestamp(fetched_at)
        ).isoformat()
        if fetched_at is not None
        else None,
        "stale": is_stale(fetched_at, dt_util.utcnow()),
        "location": LOCATION_AWAY if away else LOCATION_HOME,
        "history_status": history.status if history is not None else None,
        # Goes up when the person's fit to their log changes.
        "patterns_version": entry.runtime_data.patterns.versions.get(person, 0)
        if person is not None and entry.runtime_data.patterns is not None
        else None,
    }


def forecast_reply(
    hass: HomeAssistant, entry: ConfigEntry, person: str | None
) -> dict[str, Any]:
    """The whole reply for a person, or for the place when person is None."""
    data = entry.runtime_data
    now = dt_util.utcnow()
    sources, away = _sources(entry, person)
    weather = sources.get(SERVICE_WEATHER)
    air = sources.get(SERVICE_AIR_QUALITY)
    fetched_at = weather.fetched_at if weather is not None else None
    stale = is_stale(fetched_at, now)
    history = data.history
    units = units_for(hass, entry)

    multipliers: dict[str, float] | None = None
    patterns: list[dict[str, Any]] | None = None
    trends: list[dict[str, Any]] | None = None
    measured = _measured(entry, person)
    if person is not None:
        sub = entry.subentries[person]
        attacks = sum(1 for item in data.log.entries if item["person"] == person)
        tracker = data.patterns
        settings = tracker.settings(person) if tracker else None
        fit = tracker.fits.get(person) if tracker else None
        stage = stage_of(settings, attacks, fit)
        # Plain counts from the log, shown before the start count is
        # reached (they don't change the score until then).
        trends = (
            [group.trend() for group in fit.groups.values() if group.attacks_compared]
            if fit is not None
            else []
        )
        if settings is not None and in_use(settings, fit):
            assert fit is not None
            multipliers = fit.multipliers()
            # Winter cold is listed once its own winter attacks reach the
            # start count.
            patterns = [
                group.as_dict()
                for group in fit.groups.values()
                if group.group != "winter_cold"
                or group.attacks_compared >= settings.start_after
            ]
        scope, name = "person", sub.title
    else:
        stage = stage_of(None, 0, None)
        scope, name = "place", entry.title

    days: list[dict[str, Any]] = []
    hourly: list[dict[str, Any]] = []
    changes: dict[str, Any] | None = None
    if not stale and weather is not None and weather.data is not None:
        air_data = air.data if air is not None else None
        if air is not None and is_stale(air.fetched_at, now):
            air_data = None
        inputs = Inputs(
            now=now,
            zone=dt_util.get_default_time_zone(),
            latitude=hass.config.latitude,
            units=units,
            weather=weather.data,
            weather_fetched_at=fetched_at,
            air_quality=air_data,
            away=away,
            history=history,
            multipliers=multipliers,
            measured=measured,
        )
        days, hourly = build_days(inputs)
        changes = build_changes(inputs)
    online_on = data.pool is not None
    return {
        "scope": scope,
        "name": name,
        **forecast_state(hass, entry, person),
        "source": SOURCE,
        "units": {
            "pressure": units.pressure,
            "speed": units.speed,
            "temperature": units.temperature,
            "air_quality": "µg/m³",
        },
        "days": days,
        "hourly": hourly,
        "pressure_changes": changes,
        "stage": stage,
        "patterns": patterns,
        "trends": trends,
        "history": history.summary() if history is not None and not away else None,
        "unavailable_reason": _unavailable(weather, online_on, now) if stale else None,
    }
