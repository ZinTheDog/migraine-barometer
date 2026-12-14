"""Lightning from the user's own sensors (there is no online source).

Two optional sensors: a strike counter and a strike distance. Values over
the last N hours (a place option, default 3 h: a user choice, not a study
value):

- Strikes in the window, from the counter. Counters differ between
  integrations, so the user can say how theirs counts, or leave it to
  detection (the default):
  - Running total: only goes up, resets allowed. Strikes are the rises
    within the window; a drop is a reset, after which the new value counts
    in full (Home Assistant's own meaning of total_increasing).
  - Strikes since the last update: each update is the number of strikes
    since the one before (often 0, then 1 for one observation, then 0
    again), so the window is the sum of the updates in it.
  Detection: total_increasing means a running total and measurement means
  per update. total is used both ways (e.g. a per-observation counter in
  the WeatherFlow local integration), so its history decides: if it
  returns to where the window started, it's per update; if it only rose,
  a running total. Anything still unclear is counted per update, and the
  entity says the mode was guessed. Never unavailable because of this.
  If history doesn't reach back to the window start (a new sensor, or one
  picked just now), strikes are counted from the first value seen, and the
  entity says since when (counted_since).
- Closest strike in the window: the smallest distance among the distance
  sensor's updates in the window (distance_updates says which updates
  count). If a counter is picked too, the closest strike is shown only
  when the counter counted strikes in the window.
"""

from __future__ import annotations

from collections.abc import Sequence

from homeassistant.components.sensor import SensorStateClass

from .windows import Point

COUNT_CUMULATIVE = "running_total"
COUNT_PER_UPDATE = "per_update"
COUNT_AUTO = "auto"
COUNT_MODES = (COUNT_AUTO, COUNT_CUMULATIVE, COUNT_PER_UPDATE)

DEFAULT_WINDOW_HOURS = 3
WINDOW_HOURS_RANGE = (1, 24)


def detect_count_type(
    state_class: str | None, points: Sequence[Point], start: float, now: float
) -> tuple[str, bool]:
    """How a strike counter counts, and whether that was detected (True)
    or is a guess (False)."""
    if state_class == SensorStateClass.TOTAL_INCREASING:
        return COUNT_CUMULATIVE, True
    if state_class == SensorStateClass.MEASUREMENT:
        return COUNT_PER_UPDATE, True
    if state_class == SensorStateClass.TOTAL:
        _, baseline = _baseline(points, start)
        values = [v for t, v in points if start < t <= now and v is not None]
        if baseline is None and values:
            baseline, values = values[0], values[1:]
        if baseline is not None and any(v != baseline for v in values):
            changed = next(i for i, v in enumerate(values) if v != baseline)
            if baseline in values[changed:]:
                return COUNT_PER_UPDATE, True
            if all(b >= a for a, b in zip([baseline, *values], values, strict=False)):
                return COUNT_CUMULATIVE, True
    return COUNT_PER_UPDATE, False


def _baseline(points: Sequence[Point], start: float) -> tuple[bool, float | None]:
    """Whether history reaches back to start, and the value in effect then."""
    covered, value = False, None
    for when, point_value in points:
        if when > start:
            break
        covered, value = True, point_value
    return covered, value


def strikes(
    points: Sequence[Point], start: float, now: float, kind: str
) -> tuple[int | None, float | None]:
    """Strikes between start and now, and when counting started.

    The second value is None when history covers the whole window. A
    sensor younger than the window (or picked just now) is counted from
    the first value seen, which itself isn't counted: it's whatever the
    sensor stood at, not a new strike. With no values at all, (None, None).

    Per update, each update counts once with its own value, so updates of
    0 add nothing and 0 -> 1 -> 0 is one strike.
    """
    covered, previous = _baseline(points, start)
    in_window = [(t, v) for t, v in points if start < t <= now]
    counted_since: float | None = None
    if not covered:
        if not in_window:
            return None, None
        (counted_since, previous), in_window = in_window[0], in_window[1:]
    values = [v for _, v in in_window if v is not None]
    # Strikes are whole numbers; a sensor may still report "2.0".
    if kind == COUNT_PER_UPDATE:
        return round(sum(values)), counted_since
    total = 0.0
    for value in values:
        if previous is None:
            previous = value
            continue
        total += value - previous if value >= previous else value
        previous = value
    return round(total), counted_since


def distance_updates(points: Sequence[Point]) -> list[Point]:
    """The distance values that are news of a strike.

    A distance sensor keeps showing its last strike's distance, so its
    value alone says nothing about when that strike was. A value counts
    only when the sensor changed to it from another known value. Not
    counted: the first value seen (the standing value when watching
    starts) and a value coming back after unavailable or unknown. A
    repeated identical distance is counted separately, from Home
    Assistant's "state reported" events (see the coordinator).
    """
    updates: list[Point] = []
    previous: float | None = None
    for index, (when, value) in enumerate(points):
        if index and value is not None and previous is not None and value != previous:
            updates.append((when, value))
        previous = value
    return updates


def closest(points: Sequence[Point], start: float, now: float) -> float | None:
    """The smallest distance among the updates between start and now."""
    values = [v for t, v in points if start < t <= now and v is not None]
    return min(values) if values else None
