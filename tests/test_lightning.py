"""Tests for lightning from the user's own sensors.

Sensor names, entity IDs and values are all made up.
"""

from datetime import timedelta

import pytest

from homeassistant.core import HomeAssistant

from custom_components.migraine_barometer.const import (
    CONF_LIGHTNING_COUNT,
    CONF_LIGHTNING_DISTANCE,
    CONF_USE_ONLINE,
)

from .conftest import NOW, setup_place

COUNT = "sensor.fake_strike_count"
DISTANCE = "sensor.fake_strike_distance"
STRIKES = "sensor.home_lightning_strikes_last_3_h"
CLOSEST = "sensor.home_closest_lightning_last_3_h"
OFFLINE = {CONF_USE_ONLINE: False, "weather_entity": "weather.fake"}


async def _refresh(hass: HomeAssistant) -> None:
    """Recompute the place now (as the 5-minute timer would)."""
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries("migraine_barometer")[0]
    await entry.runtime_data.weather.async_refresh()
    await hass.async_block_till_done()


def set_count(hass, value, state_class="total_increasing"):
    attributes = {"friendly_name": "Fake strike count"}
    if state_class:
        attributes["state_class"] = state_class
    hass.states.async_set(COUNT, value, attributes)


def set_distance(hass, value, unit="mi"):
    hass.states.async_set(
        DISTANCE,
        value,
        {"unit_of_measurement": unit, "device_class": "distance"},
    )


async def test_no_lightning_entities_without_sensors(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW)
    await setup_place(hass, **OFFLINE)

    assert not [s for s in hass.states.async_entity_ids("sensor") if "lightning" in s]


async def test_running_total_with_a_reset(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "100")
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_COUNT: COUNT})

    for hours_ago, value in ((2, "104"), (1, "2"), (0, "5")):  # reset at -1 h
        freezer.move_to(NOW - timedelta(hours=hours_ago))
        set_count(hass, value)
    await hass.async_block_till_done()

    state = hass.states.get(STRIKES)
    assert float(state.state) == 9  # +4, +2 after the reset, +3
    assert state.attributes["count_mode"] == "running_total"
    assert state.attributes["count_mode_detected"] is True
    assert state.attributes["window_hours"] == 3


async def test_per_update_counts_include_repeated_values(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "0", state_class="measurement")
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_COUNT: COUNT})

    # Two updates of 2 strikes each: the second is the same value, which
    # Home Assistant reports without a state change.
    for hours_ago in (2, 1):
        freezer.move_to(NOW - timedelta(hours=hours_ago))
        set_count(hass, "2", state_class="measurement")
    freezer.move_to(NOW)
    set_count(hass, "1", state_class="measurement")
    await hass.async_block_till_done()

    assert float(hass.states.get(STRIKES).state) == 5
    assert hass.states.get(STRIKES).attributes["count_mode"] == "per_update"


async def test_total_class_per_observation_counter(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """Like a weather station's lightning count: 0, then 1 for one
    observation, then 0 again, with state_class total."""
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "0", state_class="total")
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_COUNT: COUNT})

    for minutes_ago, value in ((120, "1"), (119, "0"), (60, "2"), (59, "0")):
        freezer.move_to(NOW - timedelta(minutes=minutes_ago))
        set_count(hass, value, state_class="total")
    freezer.move_to(NOW)
    await hass.async_block_till_done()
    await _refresh(hass)

    state = hass.states.get(STRIKES)
    assert float(state.state) == 3
    assert state.attributes["count_mode"] == "per_update"
    assert state.attributes["count_mode_detected"] is True


async def test_unclear_counter_is_guessed_not_unavailable(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "0", state_class=None)
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_COUNT: COUNT})
    freezer.move_to(NOW)
    await _refresh(hass)

    state = hass.states.get(STRIKES)
    assert float(state.state) == 0
    assert state.attributes["count_mode"] == "per_update"
    assert state.attributes["count_mode_detected"] is False
    assert state.attributes["count_mode_source"] == "guessed"


async def test_your_setting_wins_over_detection(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """measurement would mean per update, but the user said running total."""
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "10", state_class="measurement")
    await setup_place(
        hass,
        **OFFLINE,
        **{CONF_LIGHTNING_COUNT: COUNT, "lightning_count_mode": "running_total"},
    )
    freezer.move_to(NOW - timedelta(hours=1))
    set_count(hass, "14", state_class="measurement")
    freezer.move_to(NOW)
    await _refresh(hass)

    state = hass.states.get(STRIKES)
    assert float(state.state) == 4  # a rise of 4, not a sum of 14
    assert state.attributes["count_mode"] == "running_total"
    assert state.attributes["count_mode_source"] == "your setting"


async def test_closest_strike_is_converted(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=5))
    set_distance(hass, "1")  # older than the window: ignored
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_DISTANCE: DISTANCE})

    freezer.move_to(NOW - timedelta(hours=2))
    set_distance(hass, "10")
    freezer.move_to(NOW - timedelta(hours=1))
    set_distance(hass, "5")
    freezer.move_to(NOW)
    set_distance(hass, "12")
    await hass.async_block_till_done()

    state = hass.states.get(CLOSEST)
    assert float(state.state) == pytest.approx(8.047, abs=0.001)  # 5 mi in km
    assert state.attributes["unit_of_measurement"] == "km"
    assert hass.states.get(STRIKES) is None  # no counter picked


async def test_window_is_a_place_option(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "100")
    await setup_place(
        hass,
        **OFFLINE,
        **{CONF_LIGHTNING_COUNT: COUNT, "lightning_window_hours": 1},
    )
    freezer.move_to(NOW - timedelta(hours=2))
    set_count(hass, "110")
    freezer.move_to(NOW - timedelta(minutes=30))
    set_count(hass, "113")
    freezer.move_to(NOW)
    await _refresh(hass)

    assert float(hass.states.get("sensor.home_lightning_strikes_last_1_h").state) == 3


async def _pick_in_configure(hass: HomeAssistant, entry, **picked) -> None:
    """Pick lightning sensors the way a user does: Configure, then Submit."""
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_USE_ONLINE: False, "weather_entity": "weather.fake", "travel_radius_km": 32, **picked},
    )
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()


async def test_counter_picked_in_configure_then_strikes(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """The live flow: a brand-new counter at 0 is picked in Configure, then
    counts 3, resets to 0, and counts 1. Nothing is dated before setup."""
    freezer.move_to(NOW)
    entry = await setup_place(hass, **OFFLINE)
    set_count(hass, "0")
    await _pick_in_configure(hass, entry, **{CONF_LIGHTNING_COUNT: COUNT})

    state = hass.states.get(STRIKES)
    assert float(state.state) == 0  # counted from the value seen at pick time
    assert state.attributes["count_mode"] == "running_total"
    assert state.attributes["counted_since"] == NOW.isoformat()

    for value in ("1", "2", "3", "0", "1"):
        freezer.tick(60)
        set_count(hass, value)
        await hass.async_block_till_done()

    state = hass.states.get(STRIKES)
    assert state.state == "4"  # 3, then 1 after the reset: a whole number
    assert state.attributes["count_mode_detected"] is True


async def test_per_update_chosen_in_configure(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW)
    entry = await setup_place(hass, **OFFLINE)
    set_count(hass, "0")
    await _pick_in_configure(
        hass, entry, **{CONF_LIGHTNING_COUNT: COUNT, "lightning_count_mode": "per_update"}
    )
    for value in ("1", "0", "1", "1"):
        freezer.tick(60)
        set_count(hass, value)
        await hass.async_block_till_done()

    state = hass.states.get(STRIKES)
    assert float(state.state) == 3
    assert state.attributes["count_mode_source"] == "your setting"


async def test_standing_distance_is_not_a_strike(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    """Straight after setup the distance sensor still shows an old strike."""
    freezer.move_to(NOW)
    set_distance(hass, "10")
    entry = await setup_place(hass, **OFFLINE)
    await _pick_in_configure(hass, entry, **{CONF_LIGHTNING_DISTANCE: DISTANCE})

    state = hass.states.get(CLOSEST)
    assert state.state == "unknown"
    assert state.attributes["reason"] == "No new strike distance in the last 3 h"

    freezer.tick(60)
    set_distance(hass, "4")
    await hass.async_block_till_done()
    assert float(hass.states.get(CLOSEST).state) == pytest.approx(6.437, abs=0.001)

    # A value coming back after unavailable may be an old strike: ignored.
    # The strike at 4 mi is still in the window, so it's still shown.
    hass.states.async_set(DISTANCE, "unavailable")
    freezer.tick(60)
    set_distance(hass, "2")
    await hass.async_block_till_done()
    assert float(hass.states.get(CLOSEST).state) == pytest.approx(6.437, abs=0.001)


async def test_same_distance_again_is_a_new_strike(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=5))
    set_distance(hass, "10")
    await setup_place(hass, **OFFLINE, **{CONF_LIGHTNING_DISTANCE: DISTANCE})
    freezer.move_to(NOW - timedelta(hours=4))
    set_distance(hass, "5")  # a strike, but before the window
    freezer.move_to(NOW)
    set_distance(hass, "5")  # the same value reported again: a new strike
    await hass.async_block_till_done()

    assert float(hass.states.get(CLOSEST).state) == pytest.approx(8.047, abs=0.001)


async def test_closest_needs_strikes_when_a_counter_is_picked(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    freezer.move_to(NOW - timedelta(hours=4))
    set_count(hass, "7")
    set_distance(hass, "10")
    await setup_place(
        hass,
        **OFFLINE,
        **{CONF_LIGHTNING_COUNT: COUNT, CONF_LIGHTNING_DISTANCE: DISTANCE},
    )
    freezer.move_to(NOW - timedelta(hours=1))
    set_distance(hass, "6")  # the distance changed, but the counter didn't
    freezer.move_to(NOW)
    await _refresh(hass)

    state = hass.states.get(CLOSEST)
    assert state.state == "unknown"
    assert state.attributes["reason"] == "No strikes counted in the last 3 h"

    set_count(hass, "8")
    await hass.async_block_till_done()
    assert float(hass.states.get(CLOSEST).state) == pytest.approx(9.656, abs=0.001)


async def test_unpicking_a_sensor_removes_its_entity(
    hass: HomeAssistant, freezer, aioclient_mock
) -> None:
    from homeassistant.helpers import entity_registry as er

    freezer.move_to(NOW)
    set_count(hass, "0")
    set_distance(hass, "10")
    entry = await setup_place(
        hass,
        **OFFLINE,
        **{CONF_LIGHTNING_COUNT: COUNT, CONF_LIGHTNING_DISTANCE: DISTANCE},
    )
    registry = er.async_get(hass)
    assert registry.async_get(STRIKES) and registry.async_get(CLOSEST)

    await _pick_in_configure(hass, entry, **{CONF_LIGHTNING_DISTANCE: DISTANCE})

    assert registry.async_get(STRIKES) is None
    assert hass.states.get(STRIKES) is None
    assert registry.async_get(CLOSEST) is not None  # still picked: kept
    # Nothing else of this place was removed.
    assert registry.async_get("sensor.home_pressure") is not None
