"""What the forecast card shows.

From the Open-Meteo answers the place (or a travelling person) already
gets each hour, this works out, for today and the next two days:

- each local calendar day's mean, lowest and highest sea-level pressure,
  temperature and top gust, and the change in daily mean pressure from
  one day to the next (how Kimoto 2011 measured it);
- the score: an index from 0 to 10.
  Each sign is scored by how unusual it is at the place for the time of
  year: 0 below a percentile of the place's usual values (the same
  calendar day ±15 days over the years kept), rising in a straight line
  to the sign's full weight at a higher percentile:

  - the biggest 6 h pressure fall: up to 3.5 (80th to 99th percentile);
  - a sharp 3 h fall: up to 1 (2 hPa to 4 hPa, the same everywhere);
  - the fall in daily mean pressure to the next day: up to 1.5 (85th to
    99th percentile);
  - a very large 24 h rise: up to 1.5 (97th to 99.8th percentile), and
    only for rises of 20 hPa or more;
  - unusual warmth for the time of year, any season: up to 1.25 (80th to
    99th percentile of daily mean temperature);
  - air quality: up to 1.25, from the higher of the ozone rank (averaged
    over the two days before) and the NO2 rank (the day before), 0.80 to
    0.99;
  - unusual winter cold: 0 unless the person's own log supports it.

  Below 2 is "typical", 2 up to 4 "notable", 4 and above "very notable".
  The weights and cut-offs are our judgement, not from a study, and
  may change. It describes the conditions, not anyone's
  chance of a migraine: no percentage, and never the word "risk".

Today's 3 h and 6 h falls use the hours just measured (the place's or
the person's pressure) and the forecast for the rest of the day; the
next two days use the hourly forecast. Without past weather (a travel
spot, or before the download) the pressure signs use rough fixed steps
instead, and the reasons say so.

Nothing comes from a forecast more than 6 hours old: the card is told it
isn't available instead. Nothing here holds coordinates.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
import math
from typing import Any, Final

from .climate_history import ClimateHistory
from .open_meteo import OpenMeteoForecast
from .windows import HOUR, Series, moves_by_day, window_moves

LOOKAHEAD_DAYS: Final = 3  # today, tomorrow, the day after
HOURLY_HOURS: Final = 72
STALE_AFTER: Final = timedelta(hours=6)
# A day's values need 75 % of its hours (23, 24 or 25 on DST days).
DAY_COVERAGE: Final = 0.75

# "Usual" for a calendar day: the same day ±15 days across the years kept.
WINDOW_DAYS: Final = 15
# A sign is ranked against the place only with this many usual values.
MIN_CLIMATE_DAYS: Final = 60
# Air quality: ranks need at least 60 days to compare.
AIR_MIN_DAYS: Final = 60
# Fewer historical days than this and the label frequency isn't given.
MIN_FREQUENCY_DAYS: Final = 30
LEARNING_TARGET: Final = 24

INDEX_MAX: Final = 10.0
# Cut-offs between labels (our judgement; they may change).
CUT_NOTABLE: Final = 2.0
CUT_VERY_NOTABLE: Final = 4.0

TYPICAL: Final = "typical"
NOTABLE: Final = "notable"
VERY_NOTABLE: Final = "very_notable"
LABELS: Final = (TYPICAL, NOTABLE, VERY_NOTABLE)
# The labels' wording, kept in one place so a rename is one change.
LABEL_TEXT: Final = {
    TYPICAL: "Typical",
    NOTABLE: "Notable",
    VERY_NOTABLE: "Very notable",
}
# When pressure couldn't be compared and nothing else scored.
NO_LABEL_TEXT: Final = "Not enough data to compare"

# The signs ("groups" in the reply).
GROUP_FALL_6H: Final = "fall_6h"
GROUP_FALL_3H: Final = "fall_3h"
GROUP_DAILY_FALL: Final = "daily_fall"
GROUP_RISE_24H: Final = "rise_24h"
GROUP_WARMTH: Final = "warmth"
# Unusual winter cold scores 0 unless the person's own log supports it.
GROUP_WINTER_COLD: Final = "winter_cold"
GROUP_AIR_QUALITY: Final = "air_quality"
# Only in groups_not_compared: no pressure forecast for the day at all.
GROUP_PRESSURE: Final = "pressure"
PRESSURE_GROUPS: Final = (GROUP_FALL_6H, GROUP_FALL_3H, GROUP_DAILY_FALL, GROUP_RISE_24H)

# Full weights; they add up to 10 (winter cold is learnable only).
WEIGHTS: Final = {
    GROUP_FALL_6H: 3.5,
    GROUP_FALL_3H: 1.0,
    GROUP_DAILY_FALL: 1.5,
    GROUP_RISE_24H: 1.5,
    GROUP_WARMTH: 1.25,
    GROUP_AIR_QUALITY: 1.25,
    GROUP_WINTER_COLD: 0.0,
}
GROUPS: Final = tuple(WEIGHTS)

# Each ramp: (scores from, full at), as percentiles of the usual values.
RAMP_FALL_6H: Final = (80.0, 99.0)
RAMP_DAILY_FALL: Final = (85.0, 99.0)
RAMP_RISE_24H: Final = (97.0, 99.8)
RAMP_WARM: Final = (80.0, 99.0)
RAMP_COLD: Final = (20.0, 1.0)  # colder is lower
# The same everywhere, in hPa.
RAMP_FALL_3H_HPA: Final = (2.0, 4.0)
RISE_MIN_HPA: Final = 20.0
# Air quality: percentile ranks.
RAMP_AIR: Final = (0.80, 0.99)
# Without past weather: rough fixed steps in hPa (our judgement).
FIXED_FALL_6H_HPA: Final = (3.0, 7.0)
FIXED_DAILY_FALL_HPA: Final = (5.0, 12.0)
FIXED_RISE_24H_HPA: Final = (20.0, 30.0)
# Winter cold, once the log supports it: (multiplier - 1) x this, capped.
COLD_LEARN_SCALE: Final = 2.5
COLD_MAX_WEIGHT: Final = 1.25
# The two ends of a place's own range are treated as at least this far apart
# (hPa or °C), so where they're the same or nearly so (very steady weather,
# or a sensor that rounds) a tiny change can't score in full.
MIN_RANGE: Final = 0.5
# A sign this far up its ramp reads "rare" rather than "unusual".
RARE_FROM: Final = 0.5

# Why a group wasn't compared for a day.
WHY_NO_HISTORY: Final = "no_history"
WHY_AWAY: Final = "away"
WHY_NO_FORECAST: Final = "no_forecast"
WHY_NO_NEXT_DAY: Final = "no_next_day"
WHY_NO_DATA: Final = "no_air_quality_data"

BASIS_PRESSURE: Final = ("kimoto_2011", "katsuki_2023", "portt_2026")
BASIS_COLD: Final = ("your_log", "portt_2026")
BASIS_WARM: Final = ("portt_2026", "li_2025", "mukamal_2009")
BASIS_AIR: Final = ("portt_2026", "li_2025")

PRESSURE_VAR: Final = "pressure_msl"
TEMPERATURE_VAR: Final = "temperature_2m"
GUST_VAR: Final = "wind_gusts_10m"
NO2_VAR: Final = "nitrogen_dioxide"
OZONE_VAR: Final = "ozone"


# Decimal places for pressure in each unit (daily values, changes and
# reasons; hourly values), so a 0.5 hPa step still shows: a 5 hPa fall is
# 0.15 inHg, 3.8 mmHg, 0.07 psi, 0.50 kPa or 0.0049 atm. Scores are always
# worked out on unrounded hPa.
PRESSURE_DIGITS: Final = {
    "Pa": (0, 0),
    "mPa": (0, 0),
    "hPa": (1, 1),
    "mbar": (1, 1),
    "cbar": (1, 2),
    "kPa": (2, 3),
    "bar": (4, 5),
    "atm": (4, 5),
    "mmHg": (1, 1),
    "inHg": (2, 3),
    "psi": (2, 3),
    "inH₂O": (1, 1),
}


def pressure_text(fall: float, unit: str, digits: int) -> str:
    """The amount of a change as shown in a reason (never "0")."""
    return f"{fall:.{digits}f} {unit}"


def similar_days_text(rank_value: float) -> str:
    """A percentile rank in plain words."""
    if rank_value >= 0.995:
        return "higher than almost every day at this time of year here"
    return f"higher than about {round(rank_value * 100)} of 100 days at this time of year here"


@dataclass(frozen=True, slots=True)
class Units:
    """The units the card is sent, each with a converter from metric."""

    pressure: str = "hPa"
    speed: str = "km/h"
    temperature: str = "°C"
    to_pressure: Callable[[float], float] = float
    to_speed: Callable[[float], float] = float
    to_temperature: Callable[[float], float] = float
    # A temperature difference: °F differences have no 32° offset.
    to_temperature_delta: Callable[[float], float] = float
    pressure_digits: int = 1
    pressure_hourly_digits: int = 1

    def pressure_delta(self, hpa: float) -> float:
        """A pressure change in hPa, in the card's unit."""
        return self.to_pressure(1013.25 + hpa) - self.to_pressure(1013.25)


@dataclass(frozen=True, slots=True)
class DayStats:
    """One local calendar day's values from hourly data."""

    mean: float
    low: float
    high: float


def day_bounds(day: date, zone: tzinfo) -> tuple[float, float]:
    """Start and end of a local calendar day, as timestamps (DST-aware)."""
    start = datetime.combine(day, time(0), zone)
    end = datetime.combine(day + timedelta(days=1), time(0), zone)
    return start.timestamp(), end.timestamp()


def day_stats(
    series: Series | None, day: date, zone: tzinfo, ending: bool = False
) -> DayStats | None:
    """Mean, lowest and highest of a series over one local day, or None
    if fewer than 75 % of the day's hours have a value.

    ending=True for values that describe the hour before their time stamp
    (gusts), so the hour stamped at midnight belongs to the day before.
    """
    if series is None:
        return None
    start, end = day_bounds(day, zone)
    expected = round((end - start) / 3600)
    if ending:
        values = [v for t, v in series.points if start < t <= end and v is not None]
    else:
        values = [v for t, v in series.points if start <= t < end and v is not None]
    if not values or len(values) < DAY_COVERAGE * expected:
        return None
    return DayStats(sum(values) / len(values), min(values), max(values))


def season(day: date, latitude: float) -> str | None:
    """'winter', 'summer' or None, following the hemisphere."""
    north = latitude >= 0
    if day.month in (12, 1, 2):
        return "winter" if north else "summer"
    if day.month in (6, 7, 8):
        return "summer" if north else "winter"
    return None


def percentile(values: list[float], pct: float) -> float | None:
    """Linear-interpolated percentile, or None for no values."""
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * pct / 100
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


def ramp(value: float, start: float, full: float) -> float:
    """0 at or below start, 1 at or beyond full, a straight line between.
    full may be below start (colder is lower)."""
    if full == start:
        return 1.0 if value >= start else 0.0
    return min(max((value - start) / (full - start), 0.0), 1.0)


def usual_ramp(value: float, ends: tuple[float, float], colder: bool = False) -> float:
    """ramp() along a place's own usual range, at least MIN_RANGE wide.
    colder: the full end is the lower one."""
    start, full = ends
    full = min(full, start - MIN_RANGE) if colder else max(full, start + MIN_RANGE)
    return ramp(value, start, full)


def _in_window(day: date, target: date) -> bool:
    """Whether day falls within ±WINDOW_DAYS of target's calendar day."""
    diff = abs(day.timetuple().tm_yday - target.timetuple().tm_yday)
    return min(diff, 366 - diff) <= WINDOW_DAYS


def label_for(index: float) -> str | None:
    """Below 2 typical, below 4 notable, else very notable. None (no
    label) for a score that isn't a number."""
    if math.isnan(index):
        return None
    if index < CUT_NOTABLE:
        return TYPICAL
    return NOTABLE if index < CUT_VERY_NOTABLE else VERY_NOTABLE


def default_weight(group: str) -> float:
    """A sign's full weight by default."""
    return WEIGHTS.get(group, 0.0)


def weight(group: str, multipliers: dict[str, float] | None) -> float:
    """A sign's full weight for a person: the default times the
    multiplier, except winter cold, which earns only what its multiplier
    is above 1 (never below 0)."""
    m = (multipliers or {}).get(group, 1.0)
    if group == GROUP_WINTER_COLD:
        return min(max(0.0, m - 1.0) * COLD_LEARN_SCALE, COLD_MAX_WEIGHT)
    return default_weight(group) * m


def index_of(fractions: dict[str, float], multipliers: dict[str, float] | None) -> float:
    """The 0-10 index from each sign's place on its ramp (0 to 1)."""
    total = sum(frac * weight(group, multipliers) for group, frac in fractions.items())
    return min(total, INDEX_MAX)


@dataclass(frozen=True, slots=True)
class Climate:
    """The usual values for one calendar day, from the history: each
    ramp's two ends, and sorted air-quality means for ranks."""

    fall_6h: tuple[float, float] | None = None
    daily_fall: tuple[float, float] | None = None
    rise_24h: tuple[float, float] | None = None
    warm: tuple[float, float] | None = None
    cold: tuple[float, float] | None = None
    no2: list[float] | None = None
    ozone: list[float] | None = None


def _doy(day: date) -> int:
    return day.timetuple().tm_yday


def _window(target_doy: int) -> list[int]:
    """Days of the year within WINDOW_DAYS of target_doy (as _in_window)."""
    found = []
    for doy in range(1, 367):
        diff = abs(doy - target_doy)
        if min(diff, 366 - diff) <= WINDOW_DAYS:
            found.append(doy)
    return found


def _ends(values: list[float], pcts: tuple[float, float]) -> tuple[float, float] | None:
    if len(values) < MIN_CLIMATE_DAYS:
        return None
    ordered = sorted(values)
    return percentile(ordered, pcts[0]), percentile(ordered, pcts[1])  # type: ignore[return-value]


def _climate_table(history: ClimateHistory) -> dict[int, Climate]:
    """Climate for every day of the year, in one pass over the history,
    cached until the history changes."""
    # The revision goes up each time the history is re-indexed: Python can
    # give a new dict the id of a freed one, so ids alone could match a
    # table built from older days.
    key = (
        getattr(history, "revision", 0),
        id(history.weather),
        id(history.air_quality),
        id(history.moves),
    )
    cached = history.climate_cache
    if cached is not None and cached[0] == key:
        return cached[1]
    by_doy: dict[str, dict[int, list[float]]] = {
        name: {} for name in ("temp", "daily", "fall6", "rise24", "no2", "ozone")
    }

    def add(name: str, day: date, value: float | None) -> None:
        if value is not None:
            by_doy[name].setdefault(_doy(day), []).append(value)

    for day, (t, p) in history.weather.items():
        add("temp", day, t)
        following = history.weather.get(day + timedelta(days=1), (None, None))[1]
        if p is not None and following is not None:
            add("daily", day, p - following)
    for day, (_, fall6, rise24) in history.moves.items():
        add("fall6", day, fall6)
        add("rise24", day, rise24)
    for day, (n, o) in history.air_quality.items():
        add("no2", day, n)
        add("ozone", day, o)
    table: dict[int, Climate] = {}
    for target in range(1, 367):
        near = _window(target)

        def gather(name: str) -> list[float]:
            return [v for doy in near for v in by_doy[name].get(doy, ())]  # noqa: B023

        temps = gather("temp")
        no2 = gather("no2")
        ozone = gather("ozone")
        table[target] = Climate(
            fall_6h=_ends(gather("fall6"), RAMP_FALL_6H),
            daily_fall=_ends(gather("daily"), RAMP_DAILY_FALL),
            rise_24h=_ends(gather("rise24"), RAMP_RISE_24H),
            warm=_ends(temps, RAMP_WARM),
            cold=_ends(temps, RAMP_COLD),
            no2=sorted(no2) if len(no2) >= AIR_MIN_DAYS else None,
            ozone=sorted(ozone) if len(ozone) >= AIR_MIN_DAYS else None,
        )
    history.climate_cache = (key, table)
    return table


def climate_for(history: ClimateHistory, target: date) -> Climate:
    """The usual range for target's time of year at the place."""
    return _climate_table(history)[_doy(target)]


def rank(value: float, ordered: list[float]) -> float:
    """Percentile rank (0 to 1) of value among sorted values; ties count
    half."""
    below = bisect_left(ordered, value)
    equal = bisect_right(ordered, value) - below
    return (below + equal / 2) / len(ordered)


@dataclass(frozen=True, slots=True)
class AirResult:
    """The air-quality sign for one day."""

    compared: bool
    fraction: float  # 0 to 1 along RAMP_AIR
    ozone_rank: float | None  # averaged over the two days before
    no2_rank: float | None  # the day before

    @property
    def point(self) -> bool:
        """Whether it scored at all."""
        return self.fraction > 0


def air_points(
    ozone_days: tuple[float | None, float | None],
    no2_yesterday: float | None,
    climate: Climate,
) -> AirResult:
    """The higher of the ozone rank (mean of the two days before) and the
    NO2 rank (the day before), along RAMP_AIR. It scores as soon as one
    pollutant is high; scoring 0 needs both to be known."""
    ozone_rank = None
    if climate.ozone is not None and None not in ozone_days:
        ozone_rank = sum(rank(v, climate.ozone) for v in ozone_days) / 2  # type: ignore[arg-type]
    no2_rank = None
    if climate.no2 is not None and no2_yesterday is not None:
        no2_rank = rank(no2_yesterday, climate.no2)
    known = [r for r in (ozone_rank, no2_rank) if r is not None]
    fraction = ramp(max(known), *RAMP_AIR) if known else 0.0
    compared = fraction > 0 or len(known) == 2
    return AirResult(compared, fraction, ozone_rank, no2_rank)


def pressure_fractions(
    fall_3h: float | None,
    fall_6h: float | None,
    daily_fall: float | None,
    rise_24h: float | None,
    climate: Climate | None,
) -> dict[str, float | None]:
    """Each pressure sign's place on its ramp (None: not known). Ranked
    against the place when climate has it, else the fixed steps."""

    def ends(found: tuple[float, float] | None, fixed: tuple[float, float]):
        return found if found is not None else fixed

    c = climate or Climate()
    result: dict[str, float | None] = {
        GROUP_FALL_3H: None if fall_3h is None else ramp(fall_3h, *RAMP_FALL_3H_HPA),
        GROUP_FALL_6H: None,
        GROUP_DAILY_FALL: None,
        GROUP_RISE_24H: None,
    }
    if fall_6h is not None:
        result[GROUP_FALL_6H] = (
            usual_ramp(fall_6h, ends(c.fall_6h, FIXED_FALL_6H_HPA)) if fall_6h > 0 else 0.0
        )
    if daily_fall is not None:
        result[GROUP_DAILY_FALL] = (
            usual_ramp(daily_fall, ends(c.daily_fall, FIXED_DAILY_FALL_HPA))
            if daily_fall > 0
            else 0.0
        )
    if rise_24h is not None:
        result[GROUP_RISE_24H] = (
            usual_ramp(rise_24h, ends(c.rise_24h, FIXED_RISE_24H_HPA))
            if rise_24h >= RISE_MIN_HPA
            else 0.0
        )
    return result


def past_points(
    history: ClimateHistory, day: date, latitude: float, climate: Climate
) -> dict[str, float | None]:
    """A past day's place on each sign's ramp (0 to 1), from the stored
    history and the same rules as the score (None: that sign can't be
    compared)."""
    temp, pressure = history.weather.get(day, (None, None))
    following = history.weather.get(day + timedelta(days=1), (None, None))[1]
    fall3, fall6, rise24 = history.moves.get(day, (None, None, None))
    daily = pressure - following if pressure is not None and following is not None else None
    result: dict[str, float | None] = {
        **pressure_fractions(fall3, fall6, daily, rise24, climate),
        GROUP_WARMTH: None,
        GROUP_WINTER_COLD: None,
        GROUP_AIR_QUALITY: None,
    }
    if temp is not None and climate.warm is not None:
        result[GROUP_WARMTH] = usual_ramp(temp, climate.warm)
        if season(day, latitude) == "winter" and climate.cold is not None:
            result[GROUP_WINTER_COLD] = usual_ramp(temp, climate.cold, colder=True)
    if history.air_quality:
        one = history.air_quality.get(day - timedelta(days=1), (None, None))
        two = history.air_quality.get(day - timedelta(days=2), (None, None))
        air = air_points((one[1], two[1]), one[0], climate)
        if air.compared:
            result[GROUP_AIR_QUALITY] = air.fraction
    return result


def label_frequency(
    history: ClimateHistory,
    target: date,
    climate: Climate,
    groups: set[str],
    latitude: float,
    multipliers: dict[str, float] | None = None,
) -> dict[str, Any] | None:
    """How often each label came up at the place around this time of year,
    scoring past days with the same rules, the signs compared today and
    the same multipliers as today's label. None with too little history."""
    if not history.weather or not groups & set(PRESSURE_GROUPS):
        return None
    counts = dict.fromkeys(LABELS, 0)
    for day in history.weather:
        if not _in_window(day, target):
            continue
        found = past_points(history, day, latitude, climate)
        if (
            GROUP_WINTER_COLD in groups
            and found[GROUP_WINTER_COLD] is None
            and season(day, latitude) != "winter"
        ):
            # A late-November or early-March day in a winter target's
            # window: cold counts only in winter, so it scores 0 there
            # (as today's score outside winter), rather than dropping the
            # day from the comparison.
            found[GROUP_WINTER_COLD] = 0.0
        if any(found[group] is None for group in groups):
            continue
        fractions = {group: found[group] or 0.0 for group in groups}
        if (label := label_for(index_of(fractions, multipliers))) is not None:
            counts[label] += 1
    total = sum(counts.values())
    if total < MIN_FREQUENCY_DAYS:
        return None
    return {
        **{label: round(count / total, 2) for label, count in counts.items()},
        "days": total,
        # Years of history behind it: the shortest group compared.
        "years": history.air_quality_years
        if GROUP_AIR_QUALITY in groups
        else history.years,
        "groups": sorted(groups),
    }


def _day_name(day: date, today: date) -> str:
    if day == today:
        return "today"
    if day == today + timedelta(days=1):
        return "tomorrow"
    return day.strftime("%A")


def _on_day(day: date, today: date) -> str:
    """"today", "tomorrow" or "on Friday"."""
    name = _day_name(day, today)
    return name if day <= today + timedelta(days=1) else f"on {name}"


def _r(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


@dataclass(frozen=True, slots=True)
class Inputs:
    """Everything one reply is built from."""

    now: datetime
    zone: tzinfo
    latitude: float
    units: Units
    weather: OpenMeteoForecast | None
    weather_fetched_at: float | None
    air_quality: OpenMeteoForecast | None
    away: bool
    history: ClimateHistory | None
    # Per-group multipliers fitted to the person's log (None: the default).
    multipliers: dict[str, float] | None = None
    # The pressure change just measured where the person (or place) is,
    # in hPa over the last 3 and 6 hours: {3: -1.2, 6: -2.5}.
    measured: dict[int, float | None] = field(default_factory=dict)


def is_stale(fetched_at: float | None, now: datetime) -> bool:
    """Whether a forecast is missing or more than 6 hours old."""
    return fetched_at is None or now.timestamp() - fetched_at > STALE_AFTER.total_seconds()


@dataclass(slots=True)
class _Falls:
    """A day's biggest 3 h and 6 h falls and 24 h rise, in hPa, and
    whether today's falls came from what was just measured."""

    fall_3h: float | None = None
    fall_6h: float | None = None
    rise_24h: float | None = None
    source_3h: str = "forecast"
    source_6h: str = "forecast"


def _today_falls(
    pressure: Series, values: dict[float, float], day: date, inputs: Inputs
) -> _Falls:
    """Today: the hours just measured, then the forecast for the rest of
    the day. Without a measurement, the forecast's own past hours."""
    start, end = day_bounds(day, inputs.zone)
    now = inputs.now.timestamp()
    measured_3 = inputs.measured.get(3)
    measured_6 = inputs.measured.get(6)
    have_measured = measured_3 is not None or measured_6 is not None
    times = [t for t in values if start <= t < end]
    ahead = [t for t in times if t > now] if have_measured else times
    falls3, falls6, _ = window_moves(values, ahead)
    _, _, rises = window_moves(values, times)
    found = _Falls(
        fall_3h=max(falls3) if falls3 else None,
        fall_6h=max(falls6) if falls6 else None,
        rise_24h=max(rises) if rises else None,
    )

    def better(current: float | None, candidate: float) -> bool:
        return current is None or candidate > current

    if measured_3 is not None and better(found.fall_3h, -measured_3):
        found.fall_3h, found.source_3h = -measured_3, "measured"
    if measured_6 is not None and better(found.fall_6h, -measured_6):
        found.fall_6h, found.source_6h = -measured_6, "measured"
    if measured_3 is not None:
        at_now = pressure.value_at(now)
        later = pressure.value_at(now + 3 * HOUR)
        if at_now is not None and later is not None:
            spliced = -measured_3 + (at_now - later)
            if better(found.fall_6h, spliced):
                found.fall_6h, found.source_6h = spliced, "measured_and_forecast"
    return found


def _rarity(fraction: float, day: date, relative: bool) -> str:
    if not relative:
        return "large by general standards (no past weather here to compare with)"
    word = "rare" if fraction >= RARE_FROM else "unusual"
    return f"{word} for {day.strftime('%B')} here"


def _fall_text(
    hours: int, amount: str, source: str, when: str, today: bool, tail: str
) -> str:
    if source == "measured":
        return f"Air pressure has fallen about {amount} in the last {hours} hours, {tail}."
    if source == "measured_and_forecast":
        return (
            f"Air pressure is falling about {amount} over {hours} hours around now "
            f"(measured and forecast), {tail}."
        )
    verb = "falls" if today else "is forecast to fall"
    return f"Air pressure {verb} about {amount} in {hours} hours {when}, {tail}."


# The running 3 h and 6 h pressure changes start this long before now.
CHANGES_BACK_HOURS: Final = 12


def build_changes(inputs: Inputs) -> dict[str, Any] | None:
    """The running 3 h and 6 h pressure change, hour by hour, from 12 hours
    ago to 72 hours ahead (falls negative), in the card's unit, with the
    level where a 6 h fall starts to count today (unusual for the place,
    or the fixed step without past weather) and where a 3 h fall turns
    sharp. From Open-Meteo's hourly pressure, which covers the past two
    days as well. None without pressure."""
    units = inputs.units
    pressure = inputs.weather.hourly.get(PRESSURE_VAR) if inputs.weather else None
    if pressure is None:
        return None
    values = {t: v for t, v in pressure.points if v is not None}
    now_hour = inputs.now.replace(minute=0, second=0, microsecond=0).timestamp()
    first = now_hour - CHANGES_BACK_HOURS * HOUR
    last = now_hour + HOURLY_HOURS * HOUR
    digits = units.pressure_hourly_digits

    def change(end: float, hours: int) -> float | None:
        before = values.get(end - hours * HOUR)
        if before is None:
            return None
        return _r(units.pressure_delta(values[end] - before), digits)

    points = [
        {
            "time": datetime.fromtimestamp(when, UTC).astimezone(inputs.zone).isoformat(),
            "change_3h": change(when, 3),
            "change_6h": change(when, 6),
            # The pressure itself, so the card's pressure strip can start
            # 12 hours back too and line up with this chart.
            "pressure": _r(units.to_pressure(values[when]), digits),
        }
        for when in sorted(values)
        if first <= when <= last
    ]
    history = None if inputs.away else inputs.history
    today = inputs.now.astimezone(inputs.zone).date()
    climate = climate_for(history, today) if history is not None and history.weather else None
    relative = climate is not None and climate.fall_6h is not None
    unusual = climate.fall_6h[0] if relative else FIXED_FALL_6H_HPA[0]  # type: ignore[union-attr]
    return {
        "points": points,
        "fall_6h_from": _r(-units.pressure_delta(unusual), digits),
        "fall_3h_from": _r(-units.pressure_delta(RAMP_FALL_3H_HPA[0]), digits),
        "relative": relative,
    }


def build_days(inputs: Inputs) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The days (with their scores) and the hourly strip."""
    units = inputs.units
    zone = inputs.zone
    weather = inputs.weather
    assert weather is not None
    today = inputs.now.astimezone(zone).date()
    pressure = weather.hourly.get(PRESSURE_VAR)
    temperature = weather.hourly.get(TEMPERATURE_VAR)
    gusts = weather.hourly.get(GUST_VAR)
    no2 = inputs.air_quality.hourly.get(NO2_VAR) if inputs.air_quality else None
    ozone = inputs.air_quality.hourly.get(OZONE_VAR) if inputs.air_quality else None
    history = None if inputs.away else inputs.history
    have_history = history is not None and bool(history.weather)
    have_air_history = history is not None and bool(history.air_quality)
    multipliers = inputs.multipliers

    pressure_by_day = {
        today + timedelta(days=offset): day_stats(pressure, today + timedelta(days=offset), zone)
        for offset in range(-1, LOOKAHEAD_DAYS + 1)
    }
    moves = moves_by_day(pressure.points, zone) if pressure else {}
    values = {t: v for t, v in pressure.points if v is not None} if pressure else {}

    def amount(hpa: float) -> str:
        return pressure_text(units.pressure_delta(hpa), units.pressure, units.pressure_digits)

    days: list[dict[str, Any]] = []
    for offset in range(LOOKAHEAD_DAYS):
        day = today + timedelta(days=offset)
        is_today = day == today
        when = _on_day(day, today)
        press = pressure_by_day[day]
        before = pressure_by_day[day - timedelta(days=1)]
        after = pressure_by_day[day + timedelta(days=1)]
        temp = day_stats(temperature, day, zone)
        gust = day_stats(gusts, day, zone, ending=True)
        change = press.mean - before.mean if press and before else None
        change_next = after.mean - press.mean if press and after else None
        climate = climate_for(history, day) if history is not None and have_history else None

        fractions: dict[str, float] = {}
        relative: dict[str, bool] = {}
        not_compared: list[dict[str, str]] = []
        reasons: list[dict[str, Any]] = []

        def add_reason(group: str, kind: str, text: str, **extra: Any) -> None:
            reasons.append(
                {
                    "group": group,
                    "kind": kind,
                    "points": round(fractions[group] * weight(group, multipliers), 2),
                    "max_points": round(weight(group, multipliers), 2),
                    "day": day.isoformat(),
                    "text": text,
                    **extra,
                }
            )

        # Pressure: falls within the day, the next day's mean, a big rise.
        if pressure is not None and is_today:
            falls = _today_falls(pressure, values, day, inputs)
        else:
            fall3, fall6, rise24 = moves.get(day, (None, None, None))
            falls = _Falls(fall3, fall6, rise24)
        daily_fall = -change_next if change_next is not None else None
        found = pressure_fractions(
            falls.fall_3h, falls.fall_6h, daily_fall, falls.rise_24h, climate
        )
        raw = {
            GROUP_FALL_3H: falls.fall_3h,
            GROUP_FALL_6H: falls.fall_6h,
            GROUP_DAILY_FALL: daily_fall,
            GROUP_RISE_24H: falls.rise_24h,
        }
        if all(found[g] is None for g in (GROUP_FALL_3H, GROUP_FALL_6H, GROUP_RISE_24H)) and press is None:
            not_compared.append({"group": GROUP_PRESSURE, "why": WHY_NO_FORECAST})
        else:
            if found[GROUP_DAILY_FALL] is None:
                not_compared.append(
                    {"group": GROUP_DAILY_FALL, "why": WHY_NO_FORECAST if press is None else WHY_NO_NEXT_DAY}
                )
            ranked = {
                GROUP_FALL_6H: climate is not None and climate.fall_6h is not None,
                GROUP_DAILY_FALL: climate is not None and climate.daily_fall is not None,
                GROUP_RISE_24H: climate is not None and climate.rise_24h is not None,
                GROUP_FALL_3H: False,
            }
            for group in PRESSURE_GROUPS:
                if found[group] is None:
                    continue
                fractions[group] = found[group]  # type: ignore[assignment]
                relative[group] = ranked[group]
            for group in PRESSURE_GROUPS:
                if fractions.get(group, 0) <= 0 or weight(group, multipliers) <= 0:
                    continue
                hpa = raw[group]
                assert hpa is not None
                tail = _rarity(fractions[group], day, ranked[group])
                extra = {
                    "value": _r(units.pressure_delta(-hpa if group != GROUP_RISE_24H else hpa), units.pressure_digits),
                    "unit": units.pressure,
                    "relative": ranked[group],
                    "basis": list(BASIS_PRESSURE),
                }
                if group == GROUP_FALL_6H:
                    text = _fall_text(6, amount(hpa), falls.source_6h, when, is_today, tail)
                    add_reason(group, group, text, source=falls.source_6h, **extra)
                elif group == GROUP_FALL_3H:
                    text = _fall_text(3, amount(hpa), falls.source_3h, when, is_today, "a sharp fall")
                    add_reason(group, group, text, source=falls.source_3h, **{**extra, "relative": False})
                elif group == GROUP_DAILY_FALL:
                    text = (
                        f"Air pressure is forecast to fall about {amount(hpa)} from "
                        f"{_day_name(day, today)} to {_day_name(day + timedelta(days=1), today)} "
                        f"(daily average), {tail}."
                    )
                    add_reason(
                        group,
                        group,
                        text,
                        from_day=day.isoformat(),
                        to_day=(day + timedelta(days=1)).isoformat(),
                        **extra,
                    )
                else:
                    verb = "rises" if is_today else "is forecast to rise"
                    text = f"Air pressure {verb} about {amount(hpa)} in 24 hours {when}, {tail}."
                    add_reason(group, group, text, **extra)

        # Temperature: unusual warmth (any season), and unusual winter cold
        # (which counts only when the person's log supports it).
        cold_season = season(day, inputs.latitude) == "winter"
        temp_groups = [GROUP_WARMTH] + ([GROUP_WINTER_COLD] if cold_season else [])
        for group in temp_groups:
            if inputs.away:
                not_compared.append({"group": group, "why": WHY_AWAY})
                continue
            ends = None if climate is None else climate.warm if group == GROUP_WARMTH else climate.cold
            if ends is None:
                not_compared.append({"group": group, "why": WHY_NO_HISTORY})
                continue
            if temp is None:
                not_compared.append({"group": group, "why": WHY_NO_FORECAST})
                continue
            fractions[group] = usual_ramp(
                temp.mean, ends, colder=group == GROUP_WINTER_COLD
            )
            relative[group] = True
            if fractions[group] <= 0 or weight(group, multipliers) <= 0:
                continue
            warm = group == GROUP_WARMTH
            shown = units.to_temperature(temp.mean)
            usual = units.to_temperature(ends[0])
            text = (
                f"{'Warmer' if warm else 'Colder'} than usual for "
                f"{day.strftime('%B')} here {when}: a daily average of "
                f"{shown:.1f} {units.temperature}, where 8 in 10 days stay "
                f"{'below' if warm else 'above'} {usual:.1f} {units.temperature}."
            )
            if not warm:
                text += " It counts because your log shows attacks on cold days."
            add_reason(
                group,
                "unusually_warm" if warm else "unusually_cold",
                text,
                value=_r(shown),
                threshold=_r(usual),
                unit=units.temperature,
                relative=True,
                basis=list(BASIS_WARM if warm else BASIS_COLD),
            )

        # Air quality: ozone (two days before) or NO2 (the day before).
        if inputs.away:
            not_compared.append({"group": GROUP_AIR_QUALITY, "why": WHY_AWAY})
        elif climate is None or not have_air_history or (
            climate.ozone is None and climate.no2 is None
        ):
            not_compared.append({"group": GROUP_AIR_QUALITY, "why": WHY_NO_HISTORY})
        else:
            def _mean(series: Series | None, back: int) -> float | None:
                stats = day_stats(series, day - timedelta(days=back), zone)
                return stats.mean if stats else None

            ozone_days = (_mean(ozone, 1), _mean(ozone, 2))
            no2_yesterday = _mean(no2, 1)
            result = air_points(ozone_days, no2_yesterday, climate)
            if not result.compared:
                not_compared.append({"group": GROUP_AIR_QUALITY, "why": WHY_NO_DATA})
            else:
                fractions[GROUP_AIR_QUALITY] = result.fraction
                relative[GROUP_AIR_QUALITY] = True
                if result.point and weight(GROUP_AIR_QUALITY, multipliers) > 0:
                    ozone_higher = (result.ozone_rank or 0) >= (result.no2_rank or 0)
                    if ozone_higher and result.ozone_rank is not None:
                        kind, rank_value = "ozone_high", result.ozone_rank
                        text = (
                            "Ozone over the two days before "
                            f"{_day_name(day, today)} was "
                            f"{similar_days_text(rank_value)}."
                        )
                        value = sum(ozone_days) / 2  # type: ignore[arg-type]
                    else:
                        kind, rank_value = "nitrogen_dioxide_high", result.no2_rank
                        text = (
                            "Nitrogen dioxide the day before "
                            f"{_day_name(day, today)} was "
                            f"{similar_days_text(rank_value)}."
                        )
                        value = no2_yesterday
                    add_reason(
                        GROUP_AIR_QUALITY,
                        kind,
                        text,
                        value=_r(value),
                        rank=_r(rank_value, 2),
                        unit="µg/m³",
                        relative=True,
                        basis=list(BASIS_AIR),
                    )

        compared = set(fractions)
        frequency = (
            label_frequency(history, day, climate, compared, inputs.latitude, multipliers)
            if history is not None and climate is not None
            else None
        )
        groups = [
            {
                "group": group,
                "points": round(frac * weight(group, multipliers), 2),
                "default_points": round(frac * default_weight(group), 2),
                "weight": round(weight(group, multipliers), 2),
                "default_weight": default_weight(group),
                "multiplier": (multipliers or {}).get(group, 1.0),
                "relative": relative.get(group, False),
            }
            for group, frac in fractions.items()
        ]
        personal = round(index_of(fractions, multipliers), 1)
        general = round(index_of(fractions, None), 1)
        # Without pressure, 0 doesn't mean "typical": we don't know.
        unknown = not compared & set(PRESSURE_GROUPS)
        label = None if unknown and personal == 0 else label_for(personal)
        default_label = None if unknown and general == 0 else label_for(general)
        label_text = LABEL_TEXT[label] if label is not None else NO_LABEL_TEXT
        reasons.sort(key=lambda r: -r["points"])
        days.append(
            {
                "date": day.isoformat(),
                "pressure_mean": _r(units.to_pressure(press.mean), units.pressure_digits)
                if press
                else None,
                "pressure_change": _r(units.pressure_delta(change), units.pressure_digits)
                if change is not None
                else None,
                "pressure_change_to_next": _r(
                    units.pressure_delta(change_next), units.pressure_digits
                )
                if change_next is not None
                else None,
                "gust_max": _r(units.to_speed(gust.high), 0) if gust else None,
                "temperature_min": _r(units.to_temperature(temp.low)) if temp else None,
                "temperature_max": _r(units.to_temperature(temp.high)) if temp else None,
                "temperature_mean": _r(units.to_temperature(temp.mean)) if temp else None,
                "score": {
                    "index": personal,
                    "default_index": general,
                    "max": INDEX_MAX,
                    "label": label,
                    "default_label": default_label,
                    "label_text": label_text,
                    "groups": groups,
                    "groups_not_compared": not_compared,
                    "reasons": reasons,
                    "label_frequency": frequency if label is not None else None,
                },
            }
        )

    hourly: list[dict[str, Any]] = []
    start = inputs.now.replace(minute=0, second=0, microsecond=0).timestamp()
    end = start + HOURLY_HOURS * 3600
    gust_at = dict(gusts.points) if gusts else {}
    for when, value in pressure.points if pressure else ():
        if start <= when <= end:
            gust = gust_at.get(when)
            hourly.append(
                {
                    "time": datetime.fromtimestamp(when, UTC).astimezone(zone).isoformat(),
                    "pressure": _r(units.to_pressure(value), units.pressure_hourly_digits)
                    if value is not None
                    else None,
                    "gust": _r(units.to_speed(gust), 0) if gust is not None else None,
                }
            )
    return days, hourly
