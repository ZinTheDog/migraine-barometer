"""Tests for people: Location, Travelling and travel readings.

Names, entity IDs and coordinates are all made up. Distances are measured
from the fake home in conftest.py; test spots are placed due north of it
at an exact distance.
"""

from urllib.parse import parse_qs

import pytest

from homeassistant.const import EVENT_CALL_SERVICE, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CoreState, HomeAssistant, State
from homeassistant.util.unit_conversion import DistanceConverter
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import mock_restore_cache

from custom_components.migraine_barometer.const import CONF_TRAVEL_RADIUS, CONF_USE_ONLINE
from custom_components.migraine_barometer.travel import distance_km

from .conftest import FAKE_LATITUDE, FAKE_LONGITUDE, NOW, person, setup_place, weather_calls

ALEX = "person.alex"
JORDAN = "person.jordan"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}  # rounds to -33.46, 151.23
SAME_SPOT = {"latitude": -33.4612, "longitude": 151.2299}  # also -33.46, 151.23
AWAY_SENSORS = [
    "sensor.alex_away_pressure",
    "sensor.alex_away_pressure_change_24_h",
    "sensor.alex_away_forecast_pressure_change_next_24_h",
]


def spot_km(km: float) -> dict[str, float]:
    """A made-up spot exactly km due north of the fake home."""
    low, high = FAKE_LATITUDE, FAKE_LATITUDE + 10
    for _ in range(60):
        mid = (low + high) / 2
        if distance_km(mid, FAKE_LONGITUDE, FAKE_LATITUDE, FAKE_LONGITUDE) < km:
            low = mid
        else:
            high = mid
    return {"latitude": high, "longitude": FAKE_LONGITUDE}


def spot_mi(miles: float) -> dict[str, float]:
    return spot_km(DistanceConverter.convert(miles, "mi", "km"))


def requests_for(aioclient_mock, latitude: str) -> int:
    """How many Open-Meteo weather requests were made for a rounded latitude."""
    return sum(
        parse_qs(url.query_string)["latitude"] == [latitude]
        for _, url, _, _ in weather_calls(aioclient_mock)
    )


def set_tracker(hass, entity_id, state, **attributes):
    hass.states.async_set(entity_id, state, attributes)


async def move(hass, state, entity_id=ALEX, **attributes):
    set_tracker(hass, entity_id, state, **attributes)
    await hass.async_block_till_done()


def location(hass, name="alex"):
    return hass.states.get(f"sensor.{name}_location")


def travelling(hass, name="alex"):
    return hass.states.get(f"binary_sensor.{name}_outside_home_area")


def away_unavailable(hass) -> bool:
    return all(hass.states.get(e).state == STATE_UNAVAILABLE for e in AWAY_SENSORS)


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


# --- Home unless there's evidence of travel ---------------------------------


async def test_no_tracker_is_always_at_the_place(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await setup_place(hass, people=[person("Alex")])

    assert location(hass).state == "Home"
    assert location(hass).attributes["assumed"] is True
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)


@pytest.mark.parametrize("lost", [STATE_UNKNOWN, STATE_UNAVAILABLE])
async def test_unknown_tracker_means_home(
    hass: HomeAssistant, frozen, mock_open_meteo, lost
) -> None:
    """Unless they were travelling (test_bug_hunt_round2.py)."""
    set_tracker(hass, ALEX, "not_home", **spot_km(5))
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert travelling(hass).state == "off"

    await move(hass, lost)

    assert location(hass).state == "Home"
    assert location(hass).attributes["assumed"] is True
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)
    assert entry.runtime_data.pool.active_locations == 1  # only the place

    await move(hass, "home")
    assert location(hass).attributes["assumed"] is False


@pytest.mark.parametrize("state", ["not_home", "Office"])
async def test_no_coordinates_means_home_data(
    hass: HomeAssistant, frozen, mock_open_meteo, state
) -> None:
    """A tracker with no position (say, a router tracker) is no evidence."""
    set_tracker(hass, ALEX, state)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert location(hass).state == ("Away" if state == "not_home" else "Office")
    assert travelling(hass).state == "off"
    assert travelling(hass).attributes["distance_from_place"] is None
    assert away_unavailable(hass)
    assert len(weather_calls(mock_open_meteo)) == 1  # the place's own request


# --- The travel radius --------------------------------------------------------


async def test_inside_the_radius_uses_home_data(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **spot_km(25))
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert location(hass).state == "Away"
    assert travelling(hass).state == "off"
    assert travelling(hass).attributes["distance_from_place"] == 25
    assert travelling(hass).attributes["unit"] == "km"
    assert travelling(hass).attributes["travel_radius"] == 32
    assert away_unavailable(hass)
    assert len(weather_calls(mock_open_meteo)) == 1


async def test_outside_the_radius_and_back(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "home")
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    pool = entry.runtime_data.pool
    assert location(hass).state == "Home"
    assert travelling(hass).state == "off"

    await move(hass, "not_home", **AWAY_SPOT)
    assert location(hass).state == "Away"
    assert travelling(hass).state == "on"
    assert requests_for(mock_open_meteo, "-33.46") == 1
    assert float(hass.states.get("sensor.alex_away_pressure").state) == 1010.0
    away = entry.runtime_data.people[next(iter(entry.subentries))].data.away
    assert away.value("pressure", "change_3h") == 1.5
    attrs = hass.states.get("sensor.alex_away_pressure").attributes
    assert attrs["source"] == "Open-Meteo (~1 km)"
    assert pool.active_locations == 2

    await move(hass, "home")
    assert location(hass).state == "Home"
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)
    assert pool.active_locations == 1


async def test_named_zone_far_away_is_travelling(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "Hotel", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert location(hass).state == "Hotel"
    assert travelling(hass).state == "on"
    assert float(hass.states.get("sensor.alex_away_pressure").state) == 1010.0


async def test_named_zone_inside_the_radius_uses_home_data(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "Office", **spot_km(5))
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert location(hass).state == "Office"
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)
    assert len(weather_calls(mock_open_meteo)) == 1


async def test_hysteresis_in_miles(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Default 20 mi: start beyond 20 mi, stop only inside 15 mi."""
    hass.config.units = US_CUSTOMARY_SYSTEM
    set_tracker(hass, ALEX, "not_home", **spot_mi(16))
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    # 16 mi on the way out: not yet travelling.
    assert travelling(hass).state == "off"
    assert travelling(hass).attributes["distance_from_place"] == 16
    assert travelling(hass).attributes["unit"] == "mi"
    assert travelling(hass).attributes["travel_radius"] == 20

    await move(hass, "not_home", **spot_mi(20.2))
    assert travelling(hass).state == "on"

    # 16 mi on the way back: still travelling.
    await move(hass, "not_home", **spot_mi(16))
    assert travelling(hass).state == "on"
    assert not away_unavailable(hass)

    # 14 mi: inside 15 mi, so it stops.
    await move(hass, "not_home", **spot_mi(14))
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)


async def test_configured_radius(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    set_tracker(hass, ALEX, "not_home", **spot_km(25))
    await setup_place(
        hass,
        people=[person("Alex", person_entity=ALEX)],
        **{CONF_USE_ONLINE: True, CONF_TRAVEL_RADIUS: 10},
    )
    assert travelling(hass).state == "on"


async def test_travelling_survives_a_restart_inside_the_band(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.units = US_CUSTOMARY_SYSTEM
    mock_restore_cache(hass, [State("binary_sensor.alex_outside_home_area", "on")])
    set_tracker(hass, ALEX, "not_home", **spot_mi(16))

    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert travelling(hass).state == "on"
    assert not away_unavailable(hass)


async def test_restored_travelling_is_kept_while_tracker_unknown(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    mock_restore_cache(hass, [State("binary_sensor.alex_outside_home_area", "on")])
    set_tracker(hass, ALEX, STATE_UNKNOWN)

    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    assert location(hass).state == "Away"
    assert location(hass).attributes["assumed"] is True
    assert travelling(hass).state == "on"
    assert away_unavailable(hass)  # where isn't known


async def test_restored_travelling_waits_for_the_tracker_at_startup(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """During startup the tracker may load after this integration. Travelling
    is kept as restored until Home Assistant has started, then judged with
    the hysteresis (16 mi is inside the 20 mi radius but past 15 mi)."""
    hass.set_state(CoreState.not_running)
    mock_restore_cache(hass, [State("binary_sensor.alex_outside_home_area", "on")])

    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert travelling(hass).state == "on"  # tracker not loaded yet

    set_tracker(hass, ALEX, "not_home", **spot_mi(16))
    await hass.async_start()
    await hass.async_block_till_done()

    assert travelling(hass).state == "on"
    assert not away_unavailable(hass)


# --- Online data for travellers -----------------------------------------------


async def test_two_people_at_one_spot_share_a_request(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    set_tracker(hass, JORDAN, "not_home", **SAME_SPOT)
    entry = await setup_place(
        hass,
        people=[
            person("Alex", person_entity=ALEX),
            person("Jordan", device_tracker=JORDAN),
        ],
    )

    assert requests_for(mock_open_meteo, "-33.46") == 1
    assert entry.runtime_data.pool.active_locations == 2  # place + shared spot
    assert float(hass.states.get("sensor.alex_away_pressure").state) == 1010.0
    assert float(hass.states.get("sensor.jordan_away_pressure").state) == 1010.0

    # One goes home: the other keeps the shared fetch.
    await move(hass, "home")
    assert entry.runtime_data.pool.active_locations == 2
    assert float(hass.states.get("sensor.jordan_away_pressure").state) == 1010.0

    # Both home: the travel fetch stops.
    await move(hass, "home", entity_id=JORDAN)
    assert entry.runtime_data.pool.active_locations == 1


async def test_moving_while_travelling_relocates_at_most_hourly(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    await move(hass, "not_home", latitude=-34.0, longitude=151.0)
    assert requests_for(mock_open_meteo, "-34.00") == 0

    frozen.tick(3601)
    await move(hass, "not_home", latitude=-34.0, longitude=151.0, moved=True)
    assert requests_for(mock_open_meteo, "-34.00") == 1


async def test_same_spot_again_within_the_hour_is_not_fetched_again(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert requests_for(mock_open_meteo, "-33.46") == 1

    # Home (home data), then back at the same spot.
    await move(hass, "home")
    frozen.tick(600)
    await move(hass, "not_home", **AWAY_SPOT)
    assert travelling(hass).state == "on"
    assert not away_unavailable(hass)  # the data from 10 minutes ago
    assert requests_for(mock_open_meteo, "-33.46") == 1

    # More than an hour after the first request: asked again.
    await move(hass, "home")
    frozen.tick(3000)
    await move(hass, "not_home", **AWAY_SPOT)
    assert requests_for(mock_open_meteo, "-33.46") == 2


async def test_online_off_means_no_travel_requests(
    hass: HomeAssistant, frozen, aioclient_mock
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(
        hass,
        people=[person("Alex", person_entity=ALEX)],
        **{"pressure_sensors": [], "weather_entity": "weather.fake", CONF_USE_ONLINE: False},
    )

    assert travelling(hass).state == "on"
    assert aioclient_mock.call_count == 0
    assert away_unavailable(hass)


# --- Privacy ------------------------------------------------------------------


async def test_never_asks_the_device_and_never_shows_coordinates(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    calls = []
    hass.bus.async_listen(EVENT_CALL_SERVICE, calls.append)
    set_tracker(hass, ALEX, "home")
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    for state, spot in [
        ("not_home", AWAY_SPOT),
        ("Office", spot_km(5)),
        (STATE_UNKNOWN, {}),
        ("not_home", spot_km(40)),
        ("home", {}),
    ]:
        await move(hass, state, **spot)
        for entity_id in [
            "sensor.alex_location",
            "binary_sensor.alex_outside_home_area",
            *AWAY_SENSORS,
        ]:
            attributes = hass.states.get(entity_id).attributes
            assert "latitude" not in attributes
            assert "longitude" not in attributes

    # No service calls at all: no notify, no location update requests.
    assert calls == []


async def test_away_readings_include_every_measure_and_elevation(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    hass.config.elevation = 100  # the place, in metres
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    def away(name):
        return float(hass.states.get(f"sensor.alex_away_{name}").state)

    assert away("temperature") == pytest.approx(10.0)
    assert away("temperature_change_24_h") == pytest.approx(6.0)
    entry = hass.config_entries.async_entries("migraine_barometer")[0]
    snap = entry.runtime_data.people[next(iter(entry.subentries))].data.away
    assert snap.value("temperature", "range_24h") == pytest.approx(6.0)
    assert away("humidity") == pytest.approx(70)
    assert away("max_wind_gust_24_h") == pytest.approx(55.0)
    assert away("surface_pressure") == pytest.approx(980.0)
    assert away("surface_pressure_change_24_h") == pytest.approx(12.0)
    # Open-Meteo's model elevation for the spot (250 m), and the difference.
    assert away("elevation") == pytest.approx(250.0)
    assert away("elevation_change_from_home") == pytest.approx(150.0)
    assert "90 m elevation model" in hass.states.get(
        "sensor.alex_away_elevation"
    ).attributes["source"]

    # All of it from one request for that spot.
    assert requests_for(mock_open_meteo, "-33.46") == 1

    # Back home: all unavailable.
    await move(hass, "home")
    for name in ("temperature", "humidity", "elevation", "elevation_change_from_home"):
        assert hass.states.get(f"sensor.alex_away_{name}").state == STATE_UNAVAILABLE


async def test_still_one_request_per_spot_per_hour(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert len(weather_calls(mock_open_meteo)) == 2  # the place and the spot

    # Recomputing (the 5-minute timer) doesn't ask again.
    frozen.tick(1800)
    await entry.runtime_data.weather.async_refresh()
    await entry.runtime_data.people[
        next(iter(entry.runtime_data.people))
    ].async_refresh()
    await hass.async_block_till_done()
    assert len(weather_calls(mock_open_meteo)) == 2


async def test_elevation_change_uses_the_fallback_home_elevation(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """With HA's elevation unset, the base is Open-Meteo's for home."""
    hass.config.elevation = 0
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])

    # The synthetic data gives every spot 250 m, so the change is 0, not 250.
    assert float(
        hass.states.get("sensor.alex_away_elevation_change_from_home").state
    ) == pytest.approx(0.0)


async def test_travelling_sensor_keeps_its_entity_after_the_rename(
    hass: HomeAssistant, mock_open_meteo
) -> None:
    """Outside home area used to be called Travelling. An existing install
    keeps the same entity (ID and history), with the new unique ID, and
    doesn't get a second one; a second start changes nothing."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from .conftest import set_fake_home

    await set_fake_home(hass)
    hass.states.async_set(ALEX, "home")
    entry = MockConfigEntry(
        domain="migraine_barometer",
        title="Home",
        unique_id="home",
        version=2,
        minor_version=2,
        data={"name": "Home", "zone": "zone.home"},
        options={},
        subentries_data=[person("Alex", person_entity=ALEX)],
    )
    entry.add_to_hass(hass)
    subentry_id = next(iter(entry.subentries))
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "binary_sensor",
        "migraine_barometer",
        f"{subentry_id}_travelling",
        config_entry=entry,
        config_subentry_id=subentry_id,
        suggested_object_id="alex_travelling",
    )
    assert old.entity_id == "binary_sensor.alex_travelling"

    for _ in range(2):  # the first start migrates; the second finds it done
        if entry.state.name == "LOADED":
            assert await hass.config_entries.async_reload(entry.entry_id)
        else:
            assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        mine = [
            e
            for e in er.async_entries_for_config_entry(registry, entry.entry_id)
            if e.domain == "binary_sensor" and e.unique_id.startswith(subentry_id)
            and e.unique_id.endswith(("_travelling", "_outside_home_area"))
        ]
        assert [(e.entity_id, e.unique_id) for e in mine] == [
            ("binary_sensor.alex_travelling", f"{subentry_id}_outside_home_area")
        ]
        assert hass.states.get("binary_sensor.alex_travelling") is not None
        assert hass.states.get("binary_sensor.alex_outside_home_area") is None


async def test_new_install_gets_the_new_entity_id(hass: HomeAssistant, mock_open_meteo) -> None:
    hass.states.async_set(ALEX, "home")
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert hass.states.get("binary_sensor.alex_outside_home_area") is not None
    assert hass.states.get("binary_sensor.alex_travelling") is None


@pytest.mark.parametrize(("state", "attributes", "expected"), [
    ("not_home", {}, True),  # away, no position: home weather, and say so
    ("not_home", {"latitude": -33.4567, "longitude": 151.2345}, False),  # travelling
    ("home", {}, False),
])
async def test_home_fallback_when_away_without_a_position(
    hass: HomeAssistant, frozen, mock_open_meteo, state, attributes, expected
) -> None:
    """The forecast card says "Away, showing home weather" instead of "At
    home" when the tracker says away but gives no position."""
    from custom_components.migraine_barometer.forecast_api import forecast_state

    set_tracker(hass, ALEX, state, **attributes)
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    (subentry_id, who), = entry.runtime_data.people.items()
    assert who.data.home_fallback is expected
    assert forecast_state(hass, entry, subentry_id)["home_fallback"] is expected

    # Coming home clears it.
    await move(hass, "home")
    assert forecast_state(hass, entry, subentry_id)["home_fallback"] is False
