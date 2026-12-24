"""Tests for the rolling-window maths (no Home Assistant needed)."""

from bisect import bisect_right
import random

import pytest

from custom_components.migraine_barometer.windows import (
    HOUR,
    Series,
    change,
    forecast_change,
    value_max,
    value_range,
)

NOW = 1_000_000.0


def step(*points):
    return Series(points=points, interpolate=False)


def line(*points):
    return Series(points=points, interpolate=True)


def test_step_value_holds_until_next_reading() -> None:
    series = step((NOW - 10 * HOUR, 1000.0), (NOW - 2 * HOUR, 1004.0))
    assert series.value_at(NOW - 11 * HOUR) is None  # before any reading
    assert series.value_at(NOW - 5 * HOUR) == 1000.0
    assert series.value_at(NOW) == 1004.0


def test_interpolated_value_is_a_straight_line_and_not_extrapolated() -> None:
    series = line((NOW - HOUR, 1000.0), (NOW, 1002.0))
    assert series.value_at(NOW - HOUR / 2) == pytest.approx(1001.0)
    assert series.value_at(NOW + 1) is None


def test_change_is_signed() -> None:
    rising = step((NOW - 4 * HOUR, 1000.0), (NOW - HOUR, 1003.5))
    falling = step((NOW - 4 * HOUR, 1010.0), (NOW - HOUR, 1004.0))
    assert change(rising, NOW, 3) == pytest.approx(3.5)
    assert change(falling, NOW, 3) == pytest.approx(-6.0)


def test_change_unavailable_without_enough_history() -> None:
    series = step((NOW - 2 * HOUR, 1000.0))
    assert change(series, NOW, 3) is None


def test_change_unavailable_when_source_was_unavailable_then() -> None:
    series = step((NOW - 4 * HOUR, None), (NOW - HOUR, 1000.0))
    assert change(series, NOW, 3) is None


def test_range_catches_swings_that_net_out() -> None:
    series = step(
        (NOW - 25 * HOUR, 1010.0),
        (NOW - 12 * HOUR, 1002.0),
        (NOW - 6 * HOUR, None),  # brief outage is skipped
        (NOW - 5 * HOUR, 1010.0),
    )
    assert change(series, NOW, 24) == 0.0
    assert value_range(series, NOW, 24) == pytest.approx(8.0)


def test_range_unavailable_without_full_window() -> None:
    assert value_range(step((NOW - 2 * HOUR, 1000.0)), NOW, 24) is None


def test_forecast_change() -> None:
    series = line((NOW, 1000.0), (NOW + 24 * HOUR, 994.0))
    assert forecast_change(series, NOW, 24) == pytest.approx(-6.0)
    assert forecast_change(series, NOW, 48) is None


def test_max_of_step_series_counts_the_value_at_the_start() -> None:
    series = step((NOW - 30 * HOUR, 70.0), (NOW - 10 * HOUR, 20.0), (NOW - HOUR, 35.0))
    # 70 was still in effect when the 24 h window began.
    assert value_max(series, NOW, 24) == 70.0
    assert value_max(series, NOW, 5) == 35.0


def test_max_of_sampled_series_uses_samples_in_the_window() -> None:
    series = line(
        (NOW - 25 * HOUR, 90.0),
        (NOW - 24 * HOUR, 10.0),
        (NOW - 12 * HOUR, 40.0),
        (NOW, 15.0),
    )
    assert value_max(series, NOW, 24) == 40.0


def test_max_unavailable_without_full_window() -> None:
    assert value_max(step((NOW - 2 * HOUR, 30.0)), NOW, 24) is None


def test_mean_of_step_series_weights_by_time() -> None:
    from custom_components.migraine_barometer.windows import time_weighted_mean

    start, end = NOW - 24 * HOUR, NOW
    series = step((start - HOUR, 10.0), (start + 6 * HOUR, 30.0))
    # 10 for 6 h, then 30 for 18 h.
    assert time_weighted_mean(series, start, end) == pytest.approx(25.0)


def test_mean_of_sampled_series_and_coverage() -> None:
    from custom_components.migraine_barometer.windows import time_weighted_mean

    start, end = NOW - 24 * HOUR, NOW
    assert time_weighted_mean(line((start, 0.0), (end, 48.0)), start, end) == 24.0
    # Data only for the last 2 h: not enough of the day.
    assert time_weighted_mean(step((end - 2 * HOUR, 5.0)), start, end) is None
    # A gap of 12 h (half the day) is too much.
    gappy = step((start, 5.0), (start + 6 * HOUR, None), (start + 18 * HOUR, 7.0))
    assert time_weighted_mean(gappy, start, end) is None


def _value_at_the_long_way(series: Series, when: float) -> float | None:
    """Series.value_at as it was in 0.2.0, building a list of times."""
    points = series.points
    if not points or when < points[0][0]:
        return None
    index = bisect_right([p[0] for p in points], when) - 1
    time_a, value_a = points[index]
    if not series.interpolate or time_a == when:
        return value_a
    if index + 1 >= len(points):
        return None
    time_b, value_b = points[index + 1]
    if value_a is None or value_b is None:
        return None
    return value_a + (value_b - value_a) * (when - time_a) / (time_b - time_a)


@pytest.mark.parametrize("interpolate", [False, True])
def test_value_at_matches_the_long_way(interpolate: bool) -> None:
    """On random series with gaps, at, between and outside the samples."""
    rng = random.Random(20261224)
    for size in [0, 1, 2, 3, *(rng.randint(4, 60) for _ in range(200))]:
        times = sorted(rng.sample(range(1000, 5000), size))
        points = [
            (float(t), None if rng.random() < 0.2 else rng.uniform(950, 1050))
            for t in times
        ]
        if points and rng.random() < 0.3:
            # Two samples at one moment: the later one counts.
            points.insert(rng.randrange(size), points[rng.randrange(size)])
            points.sort(key=lambda p: p[0])
        series = Series(points=points, interpolate=interpolate)
        asked = [0.0, 999.5, 6000.0, *(rng.uniform(900, 5100) for _ in range(40))]
        for time, _ in points:
            asked += [time - 0.5, time, time + 0.5]
        for when in asked:
            assert series.value_at(when) == _value_at_the_long_way(series, when)
