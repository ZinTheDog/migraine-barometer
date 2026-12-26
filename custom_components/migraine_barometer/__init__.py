"""The Migraine Barometer integration.

One config entry per place (one is supported, normally "Home"), with one
device for the place's readings. Each person is a config sub-entry of the
place, with their own device for their location, travel status and
travel readings. The
integration creates no helpers.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType

from .card import add_card, async_setup_card, remove_card
from .checkins import CheckInScheduler, Quiet, quiet_hours
from .city import async_note_start
from .climate_history import ClimateHistory
from .patterns import PatternTracker
from .const import (
    CONF_LIGHTNING_COUNT,
    CONF_LIGHTNING_COUNT_MODE,
    CONF_LIGHTNING_DISTANCE,
    CONF_LIGHTNING_WINDOW_HOURS,
    CONF_TRAVEL_RADIUS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
    CONF_ZONE,
    DEFAULT_OPTIONS,
    DOMAIN,
    HOME_ZONE,
    SERVICE_AIR_QUALITY,
    SERVICE_WEATHER,
    SUBENTRY_TYPE_PERSON,
)
from .coordinator import (
    OpenMeteoCoordinator,
    OpenMeteoPool,
    PlaceCoordinator,
    location_key,
)
from .lightning import COUNT_AUTO, DEFAULT_WINDOW_HOURS
from .controls import PersonControls, last_exports
from .download import async_setup_download
from .log import AttackLog
from .log_fields import CONF_MEDICATIONS
from .measures import MEASURES
from .open_meteo import OpenMeteoClient
from .person import PersonCoordinator, Place
from .services import async_setup_services
from .snapshot import build_snapshot
from .travel import default_radius_km
from .websocket import async_setup_websocket

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.SENSOR,
]
PLACE_POOL_USER = "place"

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


@dataclass
class MigraineBarometerData:
    """What one running place keeps in memory."""

    pool: OpenMeteoPool | None
    air_quality_pool: OpenMeteoPool | None
    weather: PlaceCoordinator
    people: dict[str, PersonCoordinator]
    log: AttackLog
    controls: dict[str, PersonControls]
    # What a change must differ in to need a reload (see _reload_key).
    reload_key: dict[str, Any] | None = None
    # Past years at the place, for the forecast card (None when online
    # data is off).
    history: ClimateHistory | None = None
    # Each person's fit of the score to their log.
    patterns: PatternTracker | None = None


type MigraineBarometerConfigEntry = ConfigEntry[MigraineBarometerData]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the logging actions and serve the cards (once, not per place)."""
    await async_setup_card(hass)
    async_setup_services(hass)
    async_setup_download(hass)
    async_setup_websocket(hass)
    async_note_start(hass)
    return True


async def async_setup_entry(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry
) -> bool:
    """Set up a place and the people in it."""
    # First, not last: a page opened while the rest waits (for Open-Meteo,
    # say) would have no cards until it's reloaded.
    add_card(hass)
    options = {**DEFAULT_OPTIONS, **entry.options}
    place = Place(name=entry.title, zone=entry.data.get(CONF_ZONE, HOME_ZONE))
    radius_km = options.get(CONF_TRAVEL_RADIUS) or default_radius_km(hass, options)

    pool: OpenMeteoPool | None = None
    air_quality_pool: OpenMeteoPool | None = None
    place_online: dict[str, OpenMeteoCoordinator] = {}
    history: ClimateHistory | None = None
    if options[CONF_USE_ONLINE]:
        client = OpenMeteoClient(async_get_clientsession(hass))
        pool = OpenMeteoPool(hass, entry, client.async_get_hourly)
        air_quality_pool = OpenMeteoPool(
            hass, entry, client.async_get_air_quality, SERVICE_AIR_QUALITY
        )
        key = location_key(*place.coordinates(hass))
        for service, service_pool in (
            (SERVICE_WEATHER, pool),
            (SERVICE_AIR_QUALITY, air_quality_pool),
        ):
            online, _ = service_pool.acquire(key, PLACE_POOL_USER)
            place_online[service] = online
        # Not the "first refresh" variant on purpose: if Open-Meteo is
        # down, setup still finishes, the user's own sensors still work,
        # and anything without a source shows as unavailable until it's
        # back. Both at once: Home Assistant's startup waits for this, so
        # no answer costs the longer timeout, not the two added up.
        await asyncio.gather(
            *(online.async_refresh() for online in place_online.values())
        )
        # Read from storage only; any download waits until Home Assistant
        # has started and runs in the background.
        history = ClimateHistory(
            hass,
            entry,
            key,
            client.async_get_history,
            client.async_get_air_quality_history,
        )
        await history.async_load()

    weather = PlaceCoordinator(
        hass,
        entry,
        {m.key: list(options.get(m.option) or []) for m in MEASURES},
        options.get(CONF_WEATHER_ENTITY),
        place_online,
        options.get(CONF_LIGHTNING_COUNT),
        options.get(CONF_LIGHTNING_DISTANCE),
        int(options.get(CONF_LIGHTNING_WINDOW_HOURS, DEFAULT_WINDOW_HOURS)),
        options.get(CONF_LIGHTNING_COUNT_MODE, COUNT_AUTO),
    )
    await weather.async_start()
    await weather.async_refresh()

    people: dict[str, PersonCoordinator] = {}
    for subentry in entry.get_subentries_of_type(SUBENTRY_TYPE_PERSON):
        person = PersonCoordinator(
            hass,
            entry,
            subentry,
            place,
            radius_km,
            {SERVICE_WEATHER: pool, SERVICE_AIR_QUALITY: air_quality_pool}
            if pool and air_quality_pool
            else None,
            weather.home_elevation,
            lambda: weather.data,
        )
        entry.async_on_unload(weather.async_add_listener(person.place_updated))
        await person.async_start()
        await person.async_refresh()
        people[subentry.subentry_id] = person

    log = AttackLog(hass, entry.entry_id)
    await log.async_load()

    def snapshot_for(person: PersonCoordinator) -> Callable[[datetime], dict[str, Any]]:
        return lambda onset: build_snapshot(
            weather.data, dict(entry.options), person, onset
        )

    exports = last_exports(hass)
    controls = {
        subentry_id: PersonControls(
            log, entry.subentries[subentry_id], snapshot_for(person), exports
        )
        for subentry_id, person in people.items()
    }
    # A download link made before a reload still works: refresh Last export
    # and Download ready when it expires, as the Export button does.
    @callback
    def _link_expired(_now: datetime) -> None:
        log.notify()

    for person_controls in controls.values():
        if (left := person_controls.link_seconds_left()) is not None:
            entry.async_on_unload(async_call_later(hass, left, _link_expired))

    entry.runtime_data = MigraineBarometerData(
        pool,
        air_quality_pool,
        weather,
        people,
        log,
        controls,
        _reload_key(entry),
        history,
        PatternTracker(hass, entry, history, lambda: log.entries),
    )
    if history is not None:
        history.async_start()
    entry.runtime_data.patterns.async_start()
    # Adding, changing or removing a person, or saving Configure, reloads
    # the place so everything picks up the change; a change to medication
    # lists alone doesn't (see _async_entry_updated).
    entry.async_on_unload(entry.add_update_listener(_async_entry_updated))

    # Check-ins and the 72-hour conclusion. Quiet hours are read
    # from the sub-entry each time; changing them reloads the place.
    def _quiet(person: str) -> Quiet:
        sub = entry.subentries.get(person)
        return quiet_hours(dict(sub.data) if sub is not None else {})

    def _name(person: str) -> str | None:
        sub = entry.subentries.get(person)
        return sub.title if sub is not None else None

    scheduler = CheckInScheduler(hass, log, _quiet, _name)
    entry.async_on_unload(scheduler.async_stop)
    await scheduler.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


def _reload_key(entry: ConfigEntry) -> dict[str, Any]:
    """Everything about a place whose change needs a reload: all of it
    except people's medication lists."""
    return {
        "title": entry.title,
        "data": dict(entry.data),
        "options": dict(entry.options),
        "people": {
            subentry_id: (
                sub.subentry_type,
                sub.title,
                sub.unique_id,
                {k: v for k, v in sub.data.items() if k != CONF_MEDICATIONS},
            )
            for subentry_id, sub in entry.subentries.items()
        },
    }


async def _async_entry_updated(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry
) -> None:
    """Reload the place, unless only medication lists changed.

    A medication can be added to the list mid-attack (the add_medication
    action), so that mustn't reload the place and make the person's
    entities go unavailable for a moment. Nothing in memory holds the
    list: the actions and the card API read the sub-entry directly.
    """
    data = entry.runtime_data
    if data.reload_key is not None and _reload_key(entry) == data.reload_key:
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(
    hass: HomeAssistant, entry: MigraineBarometerConfigEntry
) -> bool:
    """Unload a place."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    remove_card(hass)
    return True
