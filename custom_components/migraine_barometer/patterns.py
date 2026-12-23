"""Fitting the forecast card's score to each person's log.

Provisional. In outline: default, conservative indicators; patterns looked
for after 6 attacks; subtle changes; configurable.

For each person and each sign of the score (the 6 h, 3 h and daily falls,
the big 24 h rise, warmth, winter cold, air quality), using the stored
history and the same rules as the score:

- For each attack's local onset day at home, did the sign score at all
  (above the bottom of its ramp)? Compare
  with the person's attack-free days in the same month and year (leaving
  out days within 1 day of any attack). Each day counts once; attacks
  while travelling, and days the history doesn't cover yet, are skipped.
- k = attack days where the group scored, n = attack days compared,
  E = the sum of each attack day's share of comparison days that scored,
  p = E / n. Multiplier = (k + a) / (E + a) with a = max(24p, 4): the
  default counts as 24 attacks' worth of evidence, but at least 4
  attacks' worth for a group that rarely scores. Capped at 0.75-1.25 (Subtle) or 0.5-1.5
  (Moderate). 1 when p is 0 or n is below the start count.
- The multiplier scales the sign's weight, not points: a 6 h
  fall worth up to 3.5 is worth up to 3.5 x the multiplier. Winter cold
  has no weight by default and earns one only from the log.

This only describes how often the conditions came before the person's
attacks compared with their other days. With few attacks most differences
are luck; nothing here is proof of a trigger. Only counts leave this
module: no dates, no health data, nothing logged.
"""

from __future__ import annotations

import asyncio
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import logging
from typing import Any, Final

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .climate_history import ClimateHistory
from .const import (
    CONF_LEARN,
    CONF_LEARN_START,
    CONF_LEARN_STRENGTH,
    DEFAULT_LEARN,
    DEFAULT_LEARN_START,
    DEFAULT_LEARN_STRENGTH,
    LEARN_START_MAX,
    LEARN_START_MIN,
    SIGNAL_FORECAST_CHANGED,
    STRENGTH_MODERATE,
    STRENGTH_SUBTLE,
    SUBENTRY_TYPE_PERSON,
)
from .forecast_card import (
    GROUP_FALL_6H,
    GROUP_WINTER_COLD,
    GROUPS,
    LEARNING_TARGET,
    climate_for,
    default_weight,
    past_points,
)
from .log import SIGNAL_LOG_CHANGED

_LOGGER = logging.getLogger(__name__)


# Winter cold scores 0 by default. It earns points only with at least this
# many winter attacks compared (or the start count, if higher) and this
# many of them on unusually cold days (the numbers are
# our judgement and may change).
WINTER_MIN_ATTACKS: Final = 6
WINTER_MIN_COLD: Final = 3
# The default counts as this many attacks' worth of evidence.
PRIOR_ATTACKS: Final = LEARNING_TARGET
# ...but never less than this in the formula, so a group that rarely
# scores doesn't move on no evidence (our judgement).
PRIOR_MIN: Final = 4.0
CAPS: Final = {STRENGTH_SUBTLE: (0.75, 1.25), STRENGTH_MODERATE: (0.5, 1.5)}
# "same" when the multiplier is within this of 1.
SAME_WITHIN: Final = 0.05
# Days this close to any attack aren't used for comparison.
NEAR_ATTACK_DAYS: Final = 1
# Recalculated every day at this local time (after the history top-up).
DAILY_AT: Final = (4, 10, 0)

STAGE_GENERAL: Final = "general"
STAGE_LEARNING: Final = "learning"
STAGE_PERSONAL: Final = "personal"


@dataclass(frozen=True, slots=True)
class Settings:
    """A person's "learn from my log" settings."""

    enabled: bool = DEFAULT_LEARN
    start_after: int = DEFAULT_LEARN_START
    strength: str = DEFAULT_LEARN_STRENGTH


def settings_of(data: dict[str, Any]) -> Settings:
    """Settings from a person's sub-entry data, with defaults for people
    added before they existed."""
    start = data.get(CONF_LEARN_START, DEFAULT_LEARN_START)
    try:
        start = min(max(int(start), LEARN_START_MIN), LEARN_START_MAX)
    except (TypeError, ValueError):
        start = DEFAULT_LEARN_START
    strength = data.get(CONF_LEARN_STRENGTH, DEFAULT_LEARN_STRENGTH)
    if strength not in CAPS:
        strength = DEFAULT_LEARN_STRENGTH
    return Settings(bool(data.get(CONF_LEARN, DEFAULT_LEARN)), start, strength)


@dataclass(frozen=True, slots=True)
class GroupFit:
    """One group's counts and multiplier for one person."""

    group: str
    attacks_with: int  # k
    attacks_compared: int  # n
    expected: float  # E
    multiplier: float
    counts: bool = False  # whether the multiplier is applied to the score

    @property
    def usual_share(self) -> float:
        """p: the share of comparison days on which the group scored."""
        return self.expected / self.attacks_compared if self.attacks_compared else 0.0

    @property
    def direction(self) -> str:
        if self.group == GROUP_WINTER_COLD:
            # Winter cold can only add points, and only when it counts.
            return "more" if self.counts and self.multiplier > 1 + SAME_WITHIN else "same"
        if abs(self.multiplier - 1) <= SAME_WITHIN:
            return "same"
        return "more" if self.multiplier > 1 else "less"

    def as_dict(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "attacks_with": self.attacks_with,
            "attacks_compared": self.attacks_compared,
            "usual_share": round(self.usual_share, 2),
            "multiplier": self.multiplier,
            "direction": self.direction,
            "default_weight": default_weight(self.group),
            "counts": self.counts,
        }

    def trend(self) -> dict[str, Any]:
        """The plain counts, for the card's early "what your log shows"."""
        return {
            "group": self.group,
            "attacks_with": self.attacks_with,
            "attacks_compared": self.attacks_compared,
            "usual_share": round(self.usual_share, 2),
        }


@dataclass(frozen=True, slots=True)
class PersonFit:
    """Everything fitted for one person."""

    attacks_compared: int  # home attack days compared for the 6 h fall
    groups: dict[str, GroupFit] = field(default_factory=dict)

    def multipliers(self) -> dict[str, float]:
        """The multipliers the score uses: 1 for a group that doesn't count."""
        return {
            group: fit.multiplier if fit.counts else 1.0
            for group, fit in self.groups.items()
        }


def multiplier(k: int, n: int, expected: float, start_after: int, strength: str) -> float:
    """(k + a) / (E + a) with a = max(24p, 4), capped; 1 below the start
    count or when p = 0."""
    if n < start_after or n == 0:
        return 1.0
    p = expected / n
    if p <= 0:
        return 1.0
    low, high = CAPS[strength]
    prior = max(PRIOR_ATTACKS * p, PRIOR_MIN)
    raw = (k + prior) / (expected + prior)
    return round(min(max(raw, low), high), 2)


# Each day's place on each sign's ramp (0 to 1; None: not compared).
type DayScores = dict[date, dict[str, float | None]]


def day_scores(history: ClimateHistory, latitude: float) -> DayScores:
    """Every stored day's place on each sign's ramp (slow: run it in an
    executor). Thresholds come from each day's own time of year."""
    return {
        day: past_points(history, day, latitude, climate_for(history, day))
        for day in list(history.weather)
    }


def near_any(days: list[date], day: date) -> bool:
    """Whether day is within NEAR_ATTACK_DAYS of any of the sorted days."""
    first = bisect_left(days, day - timedelta(days=NEAR_ATTACK_DAYS))
    return first < len(days) and (days[first] - day).days <= NEAR_ATTACK_DAYS


def fit_person(
    scores: DayScores,
    attacks: list[tuple[date, bool]],
    settings: Settings,
) -> PersonFit:
    """Fit one person. attacks are (local onset day, travelling) pairs."""
    every_day = sorted({day for day, _ in attacks})
    home_days = sorted({day for day, away in attacks if not away})

    groups: dict[str, GroupFit] = {}
    compared_pressure = 0
    for group in GROUPS:
        k = n = 0
        expected = 0.0
        for attack in home_days:
            scored = scores.get(attack, {}).get(group)
            if scored is None:
                continue
            first = attack.replace(day=1)
            comparison = []
            day = first
            while day.month == first.month:
                found = scores.get(day, {}).get(group)
                if found is not None and not near_any(every_day, day):
                    comparison.append(found > 0)
                day += timedelta(days=1)
            if not comparison:
                continue
            n += 1
            k += 1 if scored > 0 else 0
            expected += sum(comparison) / len(comparison)
        if group == GROUP_FALL_6H:
            compared_pressure = n
        m = multiplier(k, n, expected, settings.start_after, settings.strength)
        if group == GROUP_WINTER_COLD:
            counts = (
                settings.enabled
                and n >= max(WINTER_MIN_ATTACKS, settings.start_after)
                and k >= WINTER_MIN_COLD
                and m > 1
            )
        else:
            counts = n >= settings.start_after and expected > 0
        groups[group] = GroupFit(group, k, n, expected, m, counts)
    return PersonFit(compared_pressure, groups)


def local_day(onset: str) -> date | None:
    """The local calendar day of a stored (UTC) onset, in Home Assistant's
    time zone: the same days as the stored history and the live score."""
    parsed = dt_util.parse_datetime(onset)
    return dt_util.as_local(parsed).date() if parsed is not None else None


def stage_of(
    settings: Settings | None, attacks: int, fit: PersonFit | None
) -> dict[str, Any]:
    """The reply's stage object (None settings: a place)."""
    if settings is None:
        return {
            "stage": STAGE_GENERAL,
            "attacks": None,
            "attacks_compared": None,
            "start_after": None,
            "target": LEARNING_TARGET,
            "progress": None,
            "learning_enabled": None,
            "strength": None,
        }
    compared = fit.attacks_compared if fit else 0
    if not settings.enabled or compared < settings.start_after:
        stage = STAGE_GENERAL
    elif compared < LEARNING_TARGET:
        stage = STAGE_LEARNING
    else:
        stage = STAGE_PERSONAL
    return {
        "stage": stage,
        "attacks": attacks,
        "attacks_compared": compared,
        "start_after": settings.start_after,
        "target": LEARNING_TARGET,
        "progress": min(compared, LEARNING_TARGET),
        "learning_enabled": settings.enabled,
        "strength": settings.strength,
    }


def in_use(settings: Settings, fit: PersonFit | None) -> bool:
    """Whether the person's multipliers apply (on, and past the start)."""
    return bool(
        settings.enabled and fit is not None and fit.attacks_compared >= settings.start_after
    )


class PatternTracker:
    """Keeps every person's fit current for one place."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        history: ClimateHistory | None,
        entries: Callable[[], list[dict[str, Any]]],
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._history = history
        self._entries = entries
        self.fits: dict[str, PersonFit] = {}
        self.versions: dict[str, int] = {}
        self._lock = asyncio.Lock()
        self._again = False

    def settings(self, person: str) -> Settings:
        sub = self._entry.subentries.get(person)
        return settings_of(dict(sub.data)) if sub is not None else Settings()

    @callback
    def async_start(self) -> None:
        """Recalculate now, on log changes, when history arrives, daily."""
        entry_id = self._entry.entry_id

        @callback
        def _log_changed(changed_entry: str, *_args: Any) -> None:
            if changed_entry == entry_id:
                self._schedule()

        self._entry.async_on_unload(
            async_dispatcher_connect(self._hass, SIGNAL_LOG_CHANGED, _log_changed)
        )
        if self._history is not None:
            self._entry.async_on_unload(self._history.async_add_listener(self._schedule))

        async def _daily(_now: datetime) -> None:
            if self._history is not None:
                await self._history.async_top_up()
            self._schedule()

        hour, minute, second = DAILY_AT
        self._entry.async_on_unload(
            async_track_time_change(
                self._hass, _daily, hour=hour, minute=minute, second=second
            )
        )
        self._schedule()

    @callback
    def _schedule(self) -> None:
        self._entry.async_create_background_task(
            self._hass, self.async_recalculate(), "migraine_barometer patterns"
        )

    async def async_recalculate(self) -> None:
        """Fit every person again (the work runs in an executor)."""
        if self._lock.locked():
            self._again = True
            return
        async with self._lock:
            while True:
                self._again = False
                await self._async_fit_all()
                if not self._again:
                    break

    async def _async_fit_all(self) -> None:
        people = {
            sub_id: self.settings(sub_id)
            for sub_id, sub in self._entry.subentries.items()
            if sub.subentry_type == SUBENTRY_TYPE_PERSON
        }
        attacks: dict[str, list[tuple[date, bool]]] = {person: [] for person in people}
        for item in self._entries():
            if item["person"] not in attacks or not item.get("onset"):
                continue
            day = local_day(item["onset"])
            if day is None:
                continue
            snapshot = item.get("snapshot") or {}
            attacks[item["person"]].append((day, bool(snapshot.get("travelling"))))
        history = self._history
        latitude = self._hass.config.latitude

        def work() -> dict[str, PersonFit]:
            scores = day_scores(history, latitude) if history is not None else {}
            return {
                person: fit_person(scores, attacks[person], settings)
                for person, settings in people.items()
            }

        fits = await self._hass.async_add_executor_job(work)
        changed = False
        for person, fit in fits.items():
            if self.fits.get(person) != fit:
                self.versions[person] = self.versions.get(person, 0) + 1
                changed = True
        self.fits = fits
        if changed:
            async_dispatcher_send(self._hass, SIGNAL_FORECAST_CHANGED, self._entry.entry_id)
