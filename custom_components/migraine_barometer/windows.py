"""Time-series maths for the rolling windows.

Pure functions with no Home Assistant dependencies, so they're easy to test.
Times are Unix timestamps in seconds; values are already converted to the
unit the caller wants (hPa for pressure).
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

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
        index = bisect_right([p[0] for p in points], when) - 1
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
