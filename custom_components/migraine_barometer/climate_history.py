"""Past years at the place, for the forecast card.

The card's score says how unusual the coming days look compared with
what's usual at the place for the time of year. "Usual" comes from:

- daily mean temperature and sea-level pressure for the last 10 years,
  from Open-Meteo's Historical Weather API (ERA5 reanalysis), and, from
  the same requests, hourly sea-level pressure reduced to each day's
  biggest 3 h fall, 6 h fall and 24 h rise (a file kept without
  them has its weather years fetched again, once);
- daily mean NO2 and ozone for as many of those years as Open-Meteo's
  air-quality archive has (about 10 in Europe, about 3 elsewhere: its
  global model starts in 2022), reduced from hourly values.

It's fetched once, in the background after Home Assistant has started,
one year per request with a pause between requests, and kept in the
integration's own storage. It's fetched again only after a year, or if
the place moves. Startup never waits for it. Requests send only the
rounded location (2 decimals, about 1 km), never a name or time zone.

Nothing is fetched for travellers' spots: away from home, the groups that
need history aren't compared (the card is told which).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta, tzinfo
import hashlib
import logging
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_FORECAST_CHANGED
from .open_meteo import OpenMeteoError
from .windows import moves_by_day

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION: Final = 1
# The stored days' format: 2 = local calendar days; without one, GMT
# days. A stored file in another format is downloaded again, once.
DATA_FORMAT: Final = 2
YEARS: Final = 10
DAYS_PER_CHUNK: Final = 365
# ERA5 daily values arrive about 5 days late; stay clear of the edge.
ARCHIVE_DELAY_DAYS: Final = 7
# A pause between requests, to stay polite.
REQUEST_SPACING: Final = 5.0  # seconds
# After a failure (including "too many requests"), wait and try again,
# doubling the wait up to 6 hours.
RETRY_FIRST: Final = 600.0  # seconds
RETRY_MAX: Final = 6 * 3600.0
REFRESH_AFTER: Final = timedelta(days=365)
# Recent days are added once at least a week of them has reached the archive.
TOP_UP_DAYS: Final = 7
# A day's air-quality mean needs 18 of its 24 hours (75 %).
DAY_MIN_HOURS: Final = 18
# A year of air quality counts only if at least a quarter of its days have
# a mean; going back further stops at the first year that doesn't.
AQ_MIN_COVERAGE: Final = 0.25

# Each stored day's biggest 3 h fall, 6 h fall and 24 h rise.
MOVES_KEYS: Final = ("fall_3h", "fall_6h", "rise_24h")

STATUS_WAITING: Final = "waiting"  # not started yet (Home Assistant starting)
STATUS_DOWNLOADING: Final = "downloading"
STATUS_FAILING: Final = "failing"
STATUS_READY: Final = "ready"

type Points = list[tuple[float, float | None]]
type FetchHistory = Callable[[float, float, str, str], Awaitable[dict[str, Points]]]


def location_hash(key: tuple[float, float]) -> str:
    """A fingerprint of the rounded location, so a move can be noticed
    without storing the coordinates themselves."""
    return hashlib.sha256(f"{key[0]:.2f},{key[1]:.2f}".encode()).hexdigest()[:16]


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def daily_means(points: Points, zone: tzinfo = UTC) -> dict[str, float | None]:
    """Hourly values reduced to local-day means (in zone, so clock-change
    days have 23 or 25 hours), each needing 18 hours."""
    days: dict[str, list[float]] = {}
    seen: dict[str, int] = {}
    for when, value in points:
        day = datetime.fromtimestamp(when, zone).date().isoformat()
        seen.setdefault(day, 0)
        if value is not None:
            days.setdefault(day, []).append(value)
    return {
        day: _round(sum(days[day]) / len(days[day]))
        if len(days.get(day, [])) >= DAY_MIN_HOURS
        else None
        for day in seen
    }


def daily_values(points: Points, zone: tzinfo = UTC) -> dict[str, float | None]:
    """Daily points keyed by local date. Open-Meteo stamps each day with
    its local midnight (timezone=auto); 12 hours later is midday of the
    same day in zone, even across a clock change or if Home Assistant's
    zone differs from the place's by a few hours."""
    return {
        datetime.fromtimestamp(when + 12 * 3600, zone).date().isoformat(): _round(value)
        for when, value in points
    }


class ClimateHistory:
    """The place's past years, downloaded once and kept in storage."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        key: tuple[float, float],
        fetch_weather: FetchHistory,
        fetch_air_quality: FetchHistory,
    ) -> None:
        """Remember what to fetch. Nothing happens until async_start."""
        self._hass = hass
        self._entry = entry
        self._key = key
        self._fetch_weather = fetch_weather
        self._fetch_air_quality = fetch_air_quality
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}.history"
        )
        self._data: dict[str, Any] = {}
        self.status = STATUS_WAITING
        self._listeners: list[Callable[[], None]] = []
        # forecast_card's per-day-of-year thresholds, kept until the index
        # changes.
        self.climate_cache: Any = None
        self.revision = 0
        self.last_cause: str | None = None
        self.requests = 0  # made since this place was set up
        # Indexes by ISO date: (temperature, pressure), (NO2, ozone), and
        # each day's biggest 3 h fall, 6 h fall and 24 h rise (hPa).
        self.weather: dict[date, tuple[float | None, float | None]] = {}
        self.air_quality: dict[date, tuple[float | None, float | None]] = {}
        self.moves: dict[date, tuple[float | None, float | None, float | None]] = {}

    # --- loading and saving ---------------------------------------------

    async def async_load(self) -> None:
        """Read what's stored; forget it if the place moved or it's a
        year old (it's then fetched again)."""
        stored = await self._store.async_load() or {}
        completed = stored.get("completed")
        if stored.get("location") != location_hash(self._key):
            stored = {}
        elif stored.get("format") != DATA_FORMAT:
            stored = {}
        elif completed and dt_util.utcnow() - datetime.fromisoformat(completed) > REFRESH_AFTER:
            stored = {}
        if not stored:
            end = dt_util.now().date() - timedelta(days=ARCHIVE_DELAY_DAYS)
            stored = {
                "format": DATA_FORMAT,
                "location": location_hash(self._key),
                "end": end.isoformat(),
                "weather": {},
                "air_quality": {},
                "air_quality_done": False,
                "completed": None,
            }
        elif any(MOVES_KEYS[0] not in chunk for chunk in stored["weather"].values()):
            # Kept without the hourly falls and rises:
            # fetch the weather years again (air quality is kept).
            stored["weather"] = {}
            for key in ("recent_weather", "recent_air_quality", "recent_end"):
                stored.pop(key, None)
            stored["completed"] = None
        self._data = stored
        self._index()
        if self.complete:
            self.status = STATUS_READY

    def _index(self) -> None:
        # Built aside and then swapped in, so a reader in another thread
        # (the pattern fitting) never sees a half-built index.
        weather: dict[date, tuple[float | None, float | None]] = {}
        moves: dict[date, tuple[float | None, float | None, float | None]] = {}
        for chunk in (
            *self._data["weather"].values(),
            *self._data.get("recent_weather", {}).values(),
        ):
            start = date.fromisoformat(chunk["start"])
            for offset, (temp, pressure) in enumerate(
                zip(chunk["temperature"], chunk["pressure"], strict=True)
            ):
                weather[start + timedelta(days=offset)] = (temp, pressure)
            if all(key in chunk for key in MOVES_KEYS):
                for offset, found in enumerate(
                    zip(*(chunk[key] for key in MOVES_KEYS), strict=True)
                ):
                    moves[start + timedelta(days=offset)] = found
        air_quality: dict[date, tuple[float | None, float | None]] = {}
        for chunk in (
            *self._data["air_quality"].values(),
            *self._data.get("recent_air_quality", {}).values(),
        ):
            start = date.fromisoformat(chunk["start"])
            for offset, (no2, ozone) in enumerate(
                zip(chunk["nitrogen_dioxide"], chunk["ozone"], strict=True)
            ):
                air_quality[start + timedelta(days=offset)] = (no2, ozone)
        self.weather = weather
        self.moves = moves
        self.air_quality = air_quality
        # Tells forecast_card's cached table that the days changed.
        self.revision += 1

    @property
    def complete(self) -> bool:
        """Whether everything wanted has been fetched."""
        return bool(self._data.get("completed"))

    @property
    def years(self) -> int:
        """How many years of weather history are kept."""
        return len(self._data.get("weather", {}))

    @property
    def air_quality_years(self) -> int:
        """How many years of air-quality history are kept."""
        return len(self._data.get("air_quality", {}))

    def _chunks(self) -> list[tuple[str, str]]:
        """(start, end) of each one-year request, newest first."""
        end = date.fromisoformat(self._data["end"])
        chunks = []
        for index in range(YEARS):
            chunk_end = end - timedelta(days=index * DAYS_PER_CHUNK)
            chunk_start = chunk_end - timedelta(days=DAYS_PER_CHUNK - 1)
            chunks.append((chunk_start.isoformat(), chunk_end.isoformat()))
        return chunks

    # --- downloading ----------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Download what's missing once Home Assistant has started."""
        if self.complete:
            return

        @callback
        def _started(_hass: HomeAssistant) -> None:
            self._entry.async_create_background_task(
                self._hass, self._async_download(), f"{DOMAIN} climate history"
            )

        self._entry.async_on_unload(async_at_started(self._hass, _started))

    async def _async_download(self) -> None:
        """Fetch the missing years, retrying with a growing wait."""
        wait = RETRY_FIRST
        failing = False
        while True:
            self.status = STATUS_DOWNLOADING
            try:
                await self._async_fetch_missing()
            except OpenMeteoError as err:
                if not failing:
                    failing = True
                    # Logged once per outage; never the location.
                    _LOGGER.warning(
                        "Couldn't download past weather for the forecast card (%s); "
                        "trying again later",
                        err.cause,
                    )
                self.status = STATUS_FAILING
                self.last_cause = err.cause
                self._changed()
                await asyncio.sleep(wait)
                wait = min(wait * 2, RETRY_MAX)
                continue
            self.status = STATUS_READY
            self.last_cause = None
            _LOGGER.info(
                "Past weather for the forecast card downloaded: %d years, "
                "%d of air quality, in %d requests",
                self.years,
                self.air_quality_years,
                self.requests,
            )
            self._changed()
            return

    async def _async_request(
        self, fetch: FetchHistory, start: str, end: str
    ) -> dict[str, Points]:
        if self.requests:
            await asyncio.sleep(REQUEST_SPACING)
        self.requests += 1
        return await fetch(self._key[0], self._key[1], start, end)

    async def _async_fetch_missing(self) -> None:
        for start, end in self._chunks():
            if start in self._data["weather"]:
                continue
            answer = await self._async_request(self._fetch_weather, start, end)
            self._data["weather"][start] = weather_chunk(answer, start, end)
            await self._store.async_save(self._data)
            self._index()
        if not self._data["air_quality_done"]:
            for start, end in self._chunks():
                if start in self._data["air_quality"]:
                    continue
                answer = await self._async_request(self._fetch_air_quality, start, end)
                no2 = daily_means(answer["nitrogen_dioxide"], dt_util.get_default_time_zone())
                ozone = daily_means(answer["ozone"], dt_util.get_default_time_zone())
                days = _days(start, end)
                known = sum(
                    1
                    for day in days
                    if no2.get(day) is not None or ozone.get(day) is not None
                )
                if known < AQ_MIN_COVERAGE * len(days):
                    # The archive doesn't go back this far here.
                    break
                self._data["air_quality"][start] = {
                    "start": start,
                    "nitrogen_dioxide": [no2.get(day) for day in days],
                    "ozone": [ozone.get(day) for day in days],
                }
                await self._store.async_save(self._data)
                self._index()
            self._data["air_quality_done"] = True
        self._data["completed"] = dt_util.utcnow().isoformat()
        await self._store.async_save(self._data)

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call update when days are added (download finished, or topped up)."""
        self._listeners.append(update)
        return lambda: self._listeners.remove(update)

    async def async_top_up(self) -> None:
        """Add the days that have reached the archive since the download, so
        recent attacks can be compared. At most
        once a week: one weather request, and one air-quality request if
        the archive has air quality here. A failure waits for the next day.
        """
        if not self.complete:
            return
        covered = date.fromisoformat(
            self._data.get("recent_end") or self._data["end"]
        )
        newest = dt_util.now().date() - timedelta(days=ARCHIVE_DELAY_DAYS)
        if (newest - covered).days < TOP_UP_DAYS:
            return
        start, end = (covered + timedelta(days=1)).isoformat(), newest.isoformat()
        days = _days(start, end)
        try:
            answer = await self._async_request(self._fetch_weather, start, end)
            air = None
            if self.air_quality_years:
                air = await self._async_request(self._fetch_air_quality, start, end)
        except OpenMeteoError as err:
            _LOGGER.debug("Couldn't add recent past weather (%s); trying tomorrow", err.cause)
            return
        self._data.setdefault("recent_weather", {})[start] = weather_chunk(answer, start, end)
        if air is not None:
            no2 = daily_means(air["nitrogen_dioxide"], dt_util.get_default_time_zone())
            ozone = daily_means(air["ozone"], dt_util.get_default_time_zone())
            self._data.setdefault("recent_air_quality", {})[start] = {
                "start": start,
                "nitrogen_dioxide": [no2.get(day) for day in days],
                "ozone": [ozone.get(day) for day in days],
            }
        self._data["recent_end"] = end
        await self._store.async_save(self._data)
        self._index()
        self._changed()

    def _changed(self) -> None:
        for update in list(self._listeners):
            update()
        async_dispatcher_send(self._hass, SIGNAL_FORECAST_CHANGED, self._entry.entry_id)

    def summary(self) -> dict[str, Any]:
        """What the card is told about the history (no location)."""
        return {
            "status": self.status,
            "years": self.years,
            "air_quality_years": self.air_quality_years,
        }


def weather_chunk(answer: dict[str, Points], start: str, end: str) -> dict[str, Any]:
    """One request's days as stored: daily mean temperature and pressure,
    and each day's biggest 3 h fall, 6 h fall and 24 h rise."""
    zone = dt_util.get_default_time_zone()
    temps = daily_values(answer["temperature_2m_mean"], zone)
    pressures = daily_values(answer["pressure_msl_mean"], zone)
    moves = moves_by_day(answer["pressure_msl"], zone)
    days = _days(start, end)
    chunk: dict[str, Any] = {
        "start": start,
        "temperature": [temps.get(day) for day in days],
        "pressure": [pressures.get(day) for day in days],
    }
    for index, key in enumerate(MOVES_KEYS):
        chunk[key] = [
            (moves.get(date.fromisoformat(day)) or (None, None, None))[index] for day in days
        ]
    return chunk


def _days(start: str, end: str) -> list[str]:
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    return [
        (first + timedelta(days=offset)).isoformat()
        for offset in range((last - first).days + 1)
    ]
