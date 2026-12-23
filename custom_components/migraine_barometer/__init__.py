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
import logging
from types import MappingProxyType
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import CONF_NAME, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import slugify

from .card import add_card, async_setup_card, remove_card
from .checkins import CheckInScheduler, Quiet, quiet_hours
from .climate_history import ClimateHistory
from .patterns import PatternTracker
from .const import (
    CONF_DEVICE_TRACKER,
    CONF_LIGHTNING_COUNT,
    CONF_LIGHTNING_COUNT_MODE,
    CONF_LIGHTNING_DISTANCE,
    CONF_LIGHTNING_WINDOW_HOURS,
    CONF_PERSON_ENTITY,
    CONF_TRAVEL_RADIUS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
    CONF_ZONE,
    DEFAULT_OPTIONS,
    DEFAULT_PLACE_NAME,
    DOMAIN,
    HOME_ZONE,
    LEGACY_CONF_TRACKED_ENTITY,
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

_LOGGER = logging.getLogger(__name__)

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
    _remove_dashboard_controls(hass, entry)
    _rename_travelling(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


# The built-in dashboard's control entities, removed
# because the card calls the actions directly: every select, number, text and
# date-time entity, plus these buttons and binary sensor.
REMOVED_PLATFORMS = frozenset({"datetime", "number", "select", "text"})
REMOVED_KEYS = frozenset(
    {
        ("button", "took_medication"),
        ("button", "aura_ended"),
        ("button", "attack_over"),
        ("button", "save_attack"),
        ("button", "discard_attack"),
        ("button", "save_entry_changes"),
        ("button", "add_past_attack"),
        ("button", "delete_entry"),
        ("binary_sensor", "download_ready"),
    }
)


def _remove_dashboard_controls(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove this place's leftover dashboard control entities from the
    entity registry, so an upgraded install has no "unavailable" ones.

    Only this config entry's own entities, matched by their unique ID
    ("<person sub-entry ID>_<key>"); nothing else is touched. Runs at every
    setup and does nothing once they're gone.
    """
    registry = er.async_get(hass)
    removed = {
        (domain, f"{subentry_id}_{key}")
        for subentry_id in entry.subentries
        for domain, key in REMOVED_KEYS
    }
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.platform != DOMAIN:
            continue
        if entity.domain in REMOVED_PLATFORMS or (entity.domain, entity.unique_id) in removed:
            registry.async_remove(entity.entity_id)


# The Outside home area sensor used to be called Travelling.
OLD_TRAVELLING_KEY: Final = "travelling"
NEW_TRAVELLING_KEY: Final = "outside_home_area"


def _rename_travelling(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give each person's Travelling sensor its new unique ID, so an
    upgraded install keeps the same entity, entity ID and history instead
    of getting a second one. Runs at every setup and does nothing once
    done (or if the new one somehow already exists)."""
    registry = er.async_get(hass)
    for subentry_id in entry.subentries:
        old = registry.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{subentry_id}_{OLD_TRAVELLING_KEY}"
        )
        if old is None:
            continue
        new_unique_id = f"{subentry_id}_{NEW_TRAVELLING_KEY}"
        if registry.async_get_entity_id("binary_sensor", DOMAIN, new_unique_id):
            continue
        registry.async_update_entity(old, new_unique_id=new_unique_id)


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


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring an older entry up to version 2.2.

    2.1 to 2.2 hides each person's away readings once.

    Version 1 to 2: turn an entry (one per person) into a place with that person.
    The version 1 entry becomes the
    place "Home", keeping its source options and its pressure entities'
    history; the old name and tracker become its first person. Only one
    place is supported, so any further version 1 entries are left for the
    user to delete.
    """
    if entry.version > 2:
        return False
    if entry.version == 1 and not _migrate_from_version_1(hass, entry):
        return False
    if entry.minor_version < 2:
        _hide_away_readings(hass, entry)
        hass.config_entries.async_update_entry(entry, minor_version=2)
    return True


def _hide_away_readings(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Hide each person's away readings once, on the upgrade to entry version 2.2.

    New installs get them hidden through entity_registry_visible_default;
    that applies only when an entity is first registered, so those of
    older entries are hidden here. They stay enabled and recorded. Only
    entities nobody has hidden yet are changed, and this runs once (the
    minor version records it), so a user who unhides one keeps it visible.
    """
    away_prefixes = tuple(f"{subentry_id}_away_" for subentry_id in entry.subentries)
    if not away_prefixes:
        return
    ent_reg = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if (
            entity.platform == DOMAIN
            and entity.domain == "sensor"
            and entity.unique_id.startswith(away_prefixes)
            and entity.hidden_by is None
        ):
            ent_reg.async_update_entity(
                entity.entity_id, hidden_by=er.RegistryEntryHider.INTEGRATION
            )


def _migrate_from_version_1(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Make a version 1 entry a place with its person (see async_migrate_entry)."""
    others = [
        other
        for other in hass.config_entries.async_entries(DOMAIN)
        if other.entry_id != entry.entry_id and other.version >= 2
    ]
    if others:
        # No title in the log: titles are people's names.
        _LOGGER.warning(
            "Migraine Barometer now has one place with people inside it, and "
            "a place already exists. Delete the old tracker entry (shown as "
            "failed to migrate) and add it again as a person with \"Add person\""
        )
        return False

    old_title = entry.title
    person_data: dict[str, str] = {CONF_NAME: entry.data.get(CONF_NAME, old_title)}
    tracked = entry.data.get(LEGACY_CONF_TRACKED_ENTITY)
    if tracked:
        key = CONF_PERSON_ENTITY if tracked.startswith("person.") else CONF_DEVICE_TRACKER
        person_data[key] = tracked

    hass.config_entries.async_update_entry(
        entry,
        title=DEFAULT_PLACE_NAME,
        data={CONF_NAME: DEFAULT_PLACE_NAME, CONF_ZONE: HOME_ZONE},
        unique_id=slugify(DEFAULT_PLACE_NAME),
        version=2,
        minor_version=1,
    )
    hass.config_entries.async_add_subentry(
        entry,
        ConfigSubentry(
            data=MappingProxyType(person_data),
            subentry_type=SUBENTRY_TYPE_PERSON,
            title=person_data[CONF_NAME],
            unique_id=slugify(person_data[CONF_NAME]),
        ),
    )

    # The place's entities keep their history; give them the place's
    # entity IDs (sensor.home_...) where those are free.
    ent_reg = er.async_get(hass)
    old_prefix = f"sensor.{slugify(old_title)}_"
    new_prefix = f"sensor.{slugify(DEFAULT_PLACE_NAME)}_"
    for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id):
        if entity.entity_id.startswith(old_prefix):
            new_id = new_prefix + entity.entity_id.removeprefix(old_prefix)
            if ent_reg.async_get(new_id) is None:
                ent_reg.async_update_entity(entity.entity_id, new_entity_id=new_id)

    _LOGGER.info("Migrated an old tracker entry to a place with one person")
    return True
