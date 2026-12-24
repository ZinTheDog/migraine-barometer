"""Time-series maths for the rolling windows.

Pure functions with no Home Assistant dependencies, so they're easy to test.
Times are Unix timestamps in seconds; values are already converted to the
unit the caller wants (hPa for pressure).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo

HOUR = 3600.0

type Point = tuple[float, float | None]


@dataclass(frozen=True, slots=True)
class Series:
    """Timestamped values, oldest first.

    interpolate=False ("step"): each value holds until the next one. This is
    how Home Assistant sensor history works: a state lasts until it changes.
    A value of None marks a time when the source was unavailable.

    interpolate=True: values are samples of a smooth curve (hourly model
    data), so values between samples are interpolated in a straight line.
    Nothing is extrapolated past the last sample.
    """

    points: Sequence[Point]
    interpolate: bool

    def value_at(self, when: float) -> float | None:
        """Return the value at a time, or None if unknown."""
        points = self.points
        if not points or when < points[0][0]:
            return None
        # A key, not a list of times: that list was rebuilt on every call.
        index = bisect_right(points, when, key=lambda p: p[0]) - 1
        time_a, value_a = points[index]
        if not self.interpolate or time_a == when:
            return value_a
        if index + 1 >= len(points):
            return None
        time_b, value_b = points[index + 1]
        if value_a is None or value_b is None:
            return None
        return value_a + (value_b - value_a) * (when - time_a) / (time_b - time_a)


def change(series: Series, now: float, hours: float) -> float | None:
    """Signed change over the last `hours`: rises positive, drops negative."""
    current = series.value_at(now)
    earlier = series.value_at(now - hours * HOUR)
    if current is None or earlier is None:
        return None
    return current - earlier


def forecast_change(series: Series, now: float, hours: float) -> float | None:
    """Signed change from now to `hours` ahead."""
    current = series.value_at(now)
    later = series.value_at(now + hours * HOUR)
    if current is None or later is None:
        return None
    return later - current


def value_range(series: Series, now: float, hours: float) -> float | None:
    """Highest minus lowest value over the last `hours`.

    Needs a known value at both ends of the window. Short gaps in between
    (a sensor briefly unavailable) are skipped rather than failing the window.
    """
    start = now - hours * HOUR
    first = series.value_at(start)
    last = series.value_at(now)
    if first is None or last is None:
        return None
    values = [first, last]
    values.extend(
        value
        for when, value in series.points
        if start < when <= now and value is not None
    )
    return max(values) - min(values)


def value_max(series: Series, now: float, hours: float) -> float | None:
    """Highest value over the last `hours` (e.g. the strongest gust).

    Like value_range, needs a known value at both ends of the window and
    skips short gaps. For a step series the value in effect at the start
    counts; for sampled data only the samples inside the window count.
    """
    start = now - hours * HOUR
    first = series.value_at(start)
    last = series.value_at(now)
    if first is None or last is None:
        return None
    values = [
        value
        for when, value in series.points
        if start <= when <= now and value is not None
    ]
    if not series.interpolate:
        values.append(first)
    return max(values) if values else None


# A day's average needs at least this share of the day covered by data.
MIN_MEAN_COVERAGE = 0.75

# The pressure moves the forecast card ranks: the biggest 3 h
# and 6 h falls and the biggest 24 h rise.
MOVE_HOURS = (3, 6, 24)


def window_moves(
    values: dict[float, float], ends: Iterable[float]
) -> tuple[list[float], list[float], list[float]]:
    """For hourly values (time -> hPa), each window ending at one of ends:
    the 3 h fall, the 6 h fall and the 24 h rise (signed: a rise is a
    negative fall). A window needs a value at both of its ends."""
    found: tuple[list[float], list[float], list[float]] = ([], [], [])
    for end in ends:
        last = values.get(end)
        if last is None:
            continue
        for index, hours in enumerate(MOVE_HOURS):
            first = values.get(end - hours * HOUR)
            if first is None:
                continue
            found[index].append(last - first if hours == 24 else first - last)
    return found


def moves_by_day(
    points: Sequence[Point], zone: tzinfo
) -> dict[date, tuple[float | None, float | None, float | None]]:
    """Hourly pressure reduced to each local day's biggest 3 h fall, 6 h
    fall and 24 h rise, over the windows ending that day. Each needs
    windows ending in at least 75 % of the day's hours (23, 24 or 25)."""
    values = {when: value for when, value in points if value is not None}
    ends: dict[date, list[float]] = {}
    for when, _ in points:
        ends.setdefault(datetime.fromtimestamp(when, zone).date(), []).append(when)
    result: dict[date, tuple[float | None, float | None, float | None]] = {}
    for day, times in ends.items():
        # Through timestamps: subtracting two times in the same zone
        # ignores a clock change, so every day would be 24 hours.
        start = datetime.combine(day, time(0), zone).timestamp()
        end = datetime.combine(day + timedelta(days=1), time(0), zone).timestamp()
        hours = round((end - start) / HOUR)
        lists = window_moves(values, times)
        result[day] = tuple(  # type: ignore[assignment]
            round(max(found), 1) if len(found) >= MIN_MEAN_COVERAGE * hours else None
            for found in lists
        )
    return result


def time_weighted_mean(series: Series, start: float, end: float) -> float | None:
    """Time-weighted average from start to end (e.g. one calendar day).

    Step series: each value counts for as long as it held. Sampled series:
    straight lines between samples. Gaps (None) are left out, but at least
    MIN_MEAN_COVERAGE of the span must have data, and the data must reach
    back to the start; otherwise None.
    """
    if end <= start or series.value_at(start) is None:
        return None
    times = [start, *(t for t, _ in series.points if start < t < end), end]
    total = covered = 0.0
    for a, b in zip(times, times[1:], strict=False):
        value_a = series.value_at(a)
        if series.interpolate:
            value_b = series.value_at(b)
            if value_a is None or value_b is None:
                continue
            value = (value_a + value_b) / 2
        else:
            if value_a is None:
                continue
            value = value_a
        total += value * (b - a)
        covered += b - a
    if covered < MIN_MEAN_COVERAGE * (end - start):
        return None
    return total / covered
