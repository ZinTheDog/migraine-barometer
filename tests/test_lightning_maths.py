"""Tests for the lightning window maths (no Home Assistant needed)."""

from custom_components.migraine_barometer.lightning import (
    COUNT_CUMULATIVE,
    COUNT_PER_UPDATE,
    closest,
    distance_updates,
    detect_count_type,
    strikes,
)

H = 3600.0
NOW = 1_000_000.0
START = NOW - 3 * H


def test_detection_from_state_class() -> None:
    assert detect_count_type("total_increasing", [], START, NOW) == (COUNT_CUMULATIVE, True)
    assert detect_count_type("measurement", [], START, NOW) == (COUNT_PER_UPDATE, True)


def test_total_that_returns_to_its_baseline_is_per_update() -> None:
    """A per-observation counter: 0, then 1 for one observation, then 0."""
    points = [(START - H, 0.0), (START + H, 1.0), (START + H + 60, 0.0)]
    assert detect_count_type("total", points, START, NOW) == (COUNT_PER_UPDATE, True)


def test_total_that_only_rises_is_a_running_total() -> None:
    points = [(START - H, 40.0), (START + H, 41.0), (NOW, 44.0)]
    assert detect_count_type("total", points, START, NOW) == (COUNT_CUMULATIVE, True)


def test_unclear_counters_are_counted_per_update_and_flagged() -> None:
    flat = [(START - H, 0.0)]
    assert detect_count_type("total", flat, START, NOW) == (COUNT_PER_UPDATE, False)
    assert detect_count_type(None, flat, START, NOW) == (COUNT_PER_UPDATE, False)


def test_per_update_zero_one_zero_is_one_strike() -> None:
    points = [(START - H, 0.0), (START + H, 1.0), (START + H + 60, 0.0)]
    assert strikes(points, START, NOW, COUNT_PER_UPDATE) == (1, None)


def test_cumulative_counts_rises_in_the_window() -> None:
    points = [(START - H, 100.0), (START + H, 104.0), (NOW - 10, 110.0)]
    assert strikes(points, START, NOW, COUNT_CUMULATIVE) == (10, None)


def test_cumulative_handles_a_reset() -> None:
    # 100 -> 104 (+4), reset to 2 (+2), then 5 (+3).
    points = [(START - H, 100.0), (START + H, 104.0), (START + 2 * H, 2.0), (NOW, 5.0)]
    assert strikes(points, START, NOW, COUNT_CUMULATIVE) == (9, None)


def test_cumulative_ignores_rises_before_the_window() -> None:
    points = [(START - 2 * H, 1.0), (START - H, 50.0), (START + H, 50.0)]
    assert strikes(points, START, NOW, COUNT_CUMULATIVE) == (0, None)


def test_per_update_sums_updates_in_the_window() -> None:
    points = [(START - H, 9.0), (START + H, 2.0), (START + H + 60, 2.0), (NOW, 1.0)]
    assert strikes(points, START, NOW, COUNT_PER_UPDATE) == (5, None)


def test_a_sensor_younger_than_the_window_counts_from_its_first_value() -> None:
    """The live case: picked or created inside the window. The first value
    is a starting point, not strikes."""
    points = [(START + H, 0.0), (START + H + 60, 3.0), (START + H + 120, 0.0), (NOW, 1.0)]
    assert strikes(points, START, NOW, COUNT_CUMULATIVE) == (4, START + H)
    assert strikes(points, START, NOW, COUNT_PER_UPDATE) == (4, START + H)
    assert strikes([(START + H, 3.0)], START, NOW, COUNT_CUMULATIVE) == (0, START + H)


def test_no_values_at_all_is_unknown() -> None:
    assert strikes([], START, NOW, COUNT_CUMULATIVE) == (None, None)


def test_a_standing_distance_is_not_a_strike() -> None:
    """What the sensor showed when watching started, and a value coming back
    after unavailable, say nothing about when that strike was."""
    assert distance_updates([(START + H, 16.0)]) == []
    points = [(START + H, 16.0), (START + 2 * H, None), (START + 2 * H + 60, 16.0)]
    assert distance_updates(points) == []
    points = [(START + H, 16.0), (START + 2 * H, 8.0), (NOW, 12.0)]
    assert distance_updates(points) == [(START + 2 * H, 8.0), (NOW, 12.0)]


def test_closest_uses_updates_in_the_window_only() -> None:
    points = [(START - H, 1.0), (START + H, 12.0), (NOW - 60, 8.0)]
    assert closest(points, START, NOW) == 8.0
    assert closest([(START - H, 1.0)], START, NOW) is None
