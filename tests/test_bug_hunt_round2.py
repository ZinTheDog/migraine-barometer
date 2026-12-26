"""More bugs that were found and fixed, with tests.

People, places, readings and coordinates are all made up.
"""

from __future__ import annotations

from datetime import time, timedelta
import json
from pathlib import Path
from typing import Any

import pytest

from homeassistant.auth.const import GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.auth.permissions import PolicyPermissions
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Context, CoreState, HomeAssistant, State
from homeassistant.exceptions import (
    ServiceValidationError,
    Unauthorized,
    UnknownUser,
)
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant.common import mock_restore_cache

from custom_components.migraine_barometer import measures
from custom_components.migraine_barometer.checkins import (
    DEFAULT_QUIET_END,
    DEFAULT_QUIET_START,
)
from custom_components.migraine_barometer.const import (
    CONF_SURFACE_PRESSURE_SENSORS,
    CONF_USE_ONLINE,
    OPEN_METEO_UPDATE_INTERVAL,
)
from custom_components.migraine_barometer.forecast_api import forecast_state
from custom_components.migraine_barometer.measures import (
    GUST,
    HUMIDITY,
    MEASURES,
    NITROGEN_DIOXIDE,
    OZONE,
    PM25,
    PRESSURE,
    SURFACE_PRESSURE,
    TEMPERATURE,
)
from custom_components.migraine_barometer.open_meteo import API_URL
from custom_components.migraine_barometer.services import HANDLERS

from .conftest import NOW, person, place_value, setup_place, weather_calls
from .test_log import ALEX, ATTACK, act, frozen, stored  # noqa: F401
from .test_person import (
    AWAY_SPOT,
    away_unavailable,
    location,
    move,
    requests_for,
    set_tracker,
    spot_km,
    travelling,
)
from .test_websocket import place, send

JORDAN_ATTACK = "binary_sensor.jordan_attack_in_progress"
DOMAIN = "migraine_barometer"

# --- R1: Home Assistant's own permissions ------------------------------------


async def make_user(hass: HomeAssistant, group: str) -> User:
    """A made-up account. Home Assistant makes the very first one the owner
    (an admin), so there's always one before it."""
    if all(u.system_generated for u in await hass.auth.async_get_users()):
        assert (await hass.auth.async_create_user("Owner")).is_owner
    user = await hass.auth.async_create_user("Made-up", group_ids=[group])
    assert not user.is_admin
    return user


async def only_alex(hass: HomeAssistant) -> User:
    """A user whose policy covers Alex's entity and nothing else."""
    user = await make_user(hass, GROUP_ID_USER)
    user.__dict__["permissions"] = PolicyPermissions(
        {"entities": {"entity_ids": {ATTACK: True}}}, None
    )
    assert user.permissions.check_entity(ATTACK, "control")
    assert not user.permissions.check_entity(JORDAN_ATTACK, "read")
    return user


async def client_for(hass: HomeAssistant, hass_ws_client, user: User):
    refresh = await hass.auth.async_create_refresh_token(
        user, "https://example.invalid/", credential=None
    )
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def call_as(
    hass: HomeAssistant, user_id: str | None, action: str, data: dict[str, Any]
) -> Any:
    return await hass.services.async_call(
        DOMAIN,
        action,
        data,
        blocking=True,
        return_response=True,
        context=Context(user_id=user_id),
    )


def writes(entry_id: str) -> dict[str, dict[str, Any]]:
    """A valid call of every action that changes something."""
    who = {"entity_id": ATTACK}
    past = (NOW - timedelta(days=3)).isoformat()
    return {
        "start": who,
        "medication": {**who, "name": "Fakeprofen"},
        "aura_ended": who,
        "update": {**who, "headache_severity": 5},
        "save": who,
        "conclude": who,
        "reopen": who,
        "discard": who,
        "check_in": {**who, "pain": "none", "function": "normal"},
        "add_dose": {**who, "name": "Fakeprofen"},
        "edit_entry": {**who, "entry_id": entry_id, "headache_severity": 5},
        "add_entry": {**who, "onset": past},
        "delete_entry": {**who, "entry_id": entry_id},
        "add_medication": {**who, "name": "Another"},
    }


READS = ("list_entries", "export_csv", "get_dashboard")


async def logged(hass: HomeAssistant) -> tuple[Any, str]:
    entry = await place(hass)
    added = await act(
        hass, "add_entry", onset=(NOW - timedelta(days=2)).isoformat()
    )
    return entry, added["entry_id"]


def test_every_action_is_covered() -> None:
    """A new action must be added to one of these lists."""
    assert {*writes("x"), *READS} == set(HANDLERS)


@pytest.mark.parametrize("action", sorted(writes("x")))
async def test_read_only_user_cannot_change_anything(
    hass: HomeAssistant, frozen, mock_open_meteo, action
) -> None:
    entry, entry_id = await logged(hass)
    user = await make_user(hass, GROUP_ID_READ_ONLY)
    before = [dict(item) for item in stored(hass, entry)]
    with pytest.raises(Unauthorized):
        await call_as(hass, user.id, action, writes(entry_id)[action])
    assert stored(hass, entry) == before


async def test_read_only_user_cannot_delete_over_the_websocket(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client
) -> None:
    """The hunt's own example, as the card calls it."""
    entry, entry_id = await logged(hass)
    client = await client_for(
        hass, hass_ws_client, await make_user(hass, GROUP_ID_READ_ONLY)
    )
    reply = await send(
        client,
        type="call_service",
        domain=DOMAIN,
        service="delete_entry",
        service_data={"entity_id": ATTACK, "entry_id": entry_id},
    )
    assert not reply["success"]
    assert reply["error"]["message"] == "Unauthorized"
    assert len(stored(hass, entry)) == 1


@pytest.mark.parametrize("action", READS)
async def test_read_only_user_can_still_read(
    hass: HomeAssistant, frozen, mock_open_meteo, action, tmp_path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    await logged(hass)
    user = await make_user(hass, GROUP_ID_READ_ONLY)
    assert await call_as(hass, user.id, action, {})
    assert await call_as(hass, user.id, action, {"people": [ATTACK]})


async def test_read_only_user_can_read_over_the_websocket(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client
) -> None:
    _, entry_id = await logged(hass)
    client = await client_for(
        hass, hass_ws_client, await make_user(hass, GROUP_ID_READ_ONLY)
    )
    assert len((await send(client, type=f"{DOMAIN}/people"))["result"]["people"]) == 2
    for msg in (
        {"type": f"{DOMAIN}/entry", "entry_id": entry_id},
        {"type": f"{DOMAIN}/subscribe"},
        {"type": f"{DOMAIN}/forecast"},
        {"type": f"{DOMAIN}/subscribe_forecast"},
    ):
        assert (await send(client, entity_id=ATTACK, **msg))["success"], msg


@pytest.mark.parametrize("group", [GROUP_ID_USER, None])
async def test_normal_users_and_automations_can_do_everything(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client, group, tmp_path
) -> None:
    """A household member who isn't an admin, and a call with no user (an
    automation or script)."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry, entry_id = await logged(hass)
    if group:
        user = await make_user(hass, group)
        client = await client_for(hass, hass_ws_client, user)

    async def call(action: str, data: dict[str, Any]) -> Any:
        """Over the websocket for a user, as the card does: download links
        need a real sign-in."""
        if not group:
            return await call_as(hass, None, action, data)
        reply = await send(
            client, type="call_service", domain=DOMAIN, service=action,
            service_data=data, return_response=True,
        )
        assert reply["success"], (action, reply)
        return reply["result"]["response"]

    calls = writes(entry_id)
    for action in (
        "start", "medication", "aura_ended", "update", "save", "check_in", "add_dose",
        "conclude", "edit_entry", "add_entry", "add_medication", "delete_entry",
    ):
        assert await call(action, calls[action]), action
    await call("start", calls["start"])
    await call("discard", calls["discard"])
    for action in READS:
        assert await call(action, {}), action
    assert entry_id not in [item["id"] for item in stored(hass, entry)]


@pytest.mark.parametrize("action", ["start", "list_entries"])
async def test_an_unknown_user_is_refused(
    hass: HomeAssistant, frozen, mock_open_meteo, action
) -> None:
    await place(hass)
    data = {"entity_id": ATTACK} if action == "start" else {}
    with pytest.raises(UnknownUser):
        await call_as(hass, "no-such-user", action, data)


@pytest.mark.parametrize("action", READS)
async def test_every_selected_person_is_checked(
    hass: HomeAssistant, frozen, mock_open_meteo, action, tmp_path
) -> None:
    """May read Alex but not Jordan: Alex alone works; both, or everyone
    (nobody picked), is refused."""
    hass.config.media_dirs = {"local": str(tmp_path)}
    await logged(hass)
    user = await only_alex(hass)
    assert await call_as(hass, user.id, action, {"people": [ATTACK]})
    for data in (
        {"people": [ATTACK, JORDAN_ATTACK]},
        {"people": [ATTACK], "entity_id": JORDAN_ATTACK},
        {},
    ):
        with pytest.raises(Unauthorized):
            await call_as(hass, user.id, action, data)


async def test_any_of_a_persons_entities_leads_to_the_same_check(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """Control of one of Jordan's lesser entities isn't control of the log."""
    await place(hass)
    user = await only_alex(hass)
    other = "sensor.jordan_location"
    user.__dict__["permissions"] = PolicyPermissions(
        {"entities": {"entity_ids": {other: True}}}, None
    )
    with pytest.raises(Unauthorized):
        await call_as(hass, user.id, "start", {"entity_id": other})


async def test_websocket_commands_check_reading(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client
) -> None:
    _, entry_id = await logged(hass)
    user = await only_alex(hass)
    client = await client_for(hass, hass_ws_client, user)
    people = (await send(client, type=f"{DOMAIN}/people"))["result"]["people"]
    assert [p["name"] for p in people] == ["Alex"]
    assert (
        await send(client, type=f"{DOMAIN}/entry", entity_id=ATTACK, entry_id=entry_id)
    )["success"]
    place_entity = next(
        e.entity_id
        for e in er.async_get(hass).entities.values()
        if e.platform == DOMAIN and e.config_subentry_id is None and e.domain == "sensor"
    )
    for msg in (
        {"type": f"{DOMAIN}/entry", "entry_id": entry_id, "entity_id": JORDAN_ATTACK},
        {"type": f"{DOMAIN}/subscribe", "entity_id": JORDAN_ATTACK},
        {"type": f"{DOMAIN}/forecast", "entity_id": JORDAN_ATTACK},
        {"type": f"{DOMAIN}/subscribe_forecast", "entity_id": JORDAN_ATTACK},
        {"type": f"{DOMAIN}/forecast", "entity_id": place_entity},
        {"type": f"{DOMAIN}/subscribe_forecast", "entity_id": place_entity},
    ):
        reply = await send(client, **msg)
        assert not reply["success"], msg
        assert reply["error"]["code"] == "unauthorized", msg


async def test_buttons_follow_home_assistants_own_check(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_ws_client, tmp_path
) -> None:
    hass.config.media_dirs = {"local": str(tmp_path)}
    entry = await place(hass)
    buttons = [
        e.entity_id
        for e in er.async_get(hass).entities.values()
        if e.platform == DOMAIN and e.domain == "button"
    ]
    assert len(buttons) == 5
    for group, works in ((GROUP_ID_READ_ONLY, False), (GROUP_ID_USER, True)):
        client = await client_for(hass, hass_ws_client, await make_user(hass, group))
        for button in buttons:
            reply = await send(
                client, type="call_service", domain="button", service="press",
                service_data={"entity_id": button},
            )
            assert reply["success"] is works, (group, button, reply)
        assert len(stored(hass, entry)) == (2 if works else 0)


# --- R2: readings that can't be real ------------------------------------------

STATION = "sensor.station_surface"


def set_surface(hass: HomeAssistant, value: Any, unit: str = "hPa") -> None:
    hass.states.async_set(
        STATION,
        str(value),
        {"unit_of_measurement": unit, "device_class": "atmospheric_pressure"},
    )


@pytest.mark.parametrize(
    ("measure", "value", "unit"),
    [
        (SURFACE_PRESSURE, 0, "hPa"),
        (SURFACE_PRESSURE, 0, "inHg"),
        (SURFACE_PRESSURE, -5, "hPa"),
        (SURFACE_PRESSURE, 65535, "hPa"),
        (SURFACE_PRESSURE, 1013, "Pa"),  # 10 hPa: the range is after converting
        (PRESSURE, 0, "hPa"),
        (PRESSURE, 1013, "kPa"),
        (TEMPERATURE, -127, "°C"),  # a DS18B20's "not connected"
        (TEMPERATURE, 85, "°C"),  # and its power-on value
        (TEMPERATURE, 200, "°F"),
        (HUMIDITY, -1, "%"),
        (HUMIDITY, 255, "%"),
        (GUST, -1, "km/h"),
        (GUST, 6553.5, "m/s"),
        (PM25, 65535, "μg/m³"),
        (OZONE, 65535, "μg/m³"),
        (NITROGEN_DIOXIDE, -999, "μg/m³"),
    ],
)
def test_impossible_readings_are_no_reading(measure, value, unit) -> None:
    assert measure.convert(value, unit) is None


@pytest.mark.parametrize(
    ("measure", "value", "unit"),
    [
        (SURFACE_PRESSURE, 330, "hPa"),  # the top of Everest
        (SURFACE_PRESSURE, 540, "hPa"),  # the highest town
        (SURFACE_PRESSURE, 1080, "hPa"),  # the Dead Sea shore
        (SURFACE_PRESSURE, 29.92, "inHg"),
        (SURFACE_PRESSURE, 101325, "Pa"),
        (SURFACE_PRESSURE, 14.7, "psi"),
        (PRESSURE, 870, "hPa"),  # the lowest on record, in a typhoon
        (PRESSURE, 1085, "hPa"),  # about the highest
        (PRESSURE, 760, "mmHg"),
        (PRESSURE, 830, "hPa"),  # a station-pressure sensor picked in a high town
        (TEMPERATURE, -89.2, "°C"),
        (TEMPERATURE, 56.7, "°C"),
        (TEMPERATURE, 134.1, "°F"),
        (HUMIDITY, 0, "%"),
        (HUMIDITY, 100, "%"),
        (HUMIDITY, 101.5, "%"),  # common in fog
        (GUST, 0, "km/h"),
        (GUST, 408, "km/h"),  # the record outside a tornado
        (GUST, 254, "mph"),
        (PM25, 0, "μg/m³"),
        (PM25, -2, "μg/m³"),  # a reference monitor's noise in clean air
        (PM25, 3000, "μg/m³"),  # heavy smoke
        (OZONE, 0.6, "ppm"),
        (NITROGEN_DIOXIDE, 1, "ppm"),
    ],
)
def test_real_weather_is_never_rejected(measure, value, unit) -> None:
    assert measure.convert(value, unit) is not None


def test_every_measure_has_a_range() -> None:
    for measure in MEASURES:
        low, high = measure.plausible
        assert low < high


async def steady_then(hass: HomeAssistant, frozen, last: Any):
    """7 hours at 1000 hPa, then one more reading now."""
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    frozen.move_to(NOW - timedelta(hours=7))
    set_surface(hass, 1000)
    entry = await setup_place(
        hass,
        people=[person("Alex", person_entity=ALEX)],
        **{CONF_SURFACE_PRESSURE_SENSORS: [STATION], CONF_USE_ONLINE: False},
    )
    frozen.move_to(NOW)
    set_surface(hass, last)
    await hass.async_block_till_done()
    return entry


@pytest.mark.parametrize("glitch", [0.0, -1, 65535])
async def test_a_glitch_now_is_not_a_pressure_fall(
    hass: HomeAssistant, frozen, glitch
) -> None:
    await steady_then(hass, frozen, glitch)
    assert place_value(hass, "surface_pressure", "current") is None
    assert place_value(hass, "surface_pressure", "change_3h") is None
    assert (
        hass.states.get("sensor.alex_pressure_where_you_are").state == STATE_UNAVAILABLE
    )

    # And no trace of it once the sensor is back.
    frozen.tick(60)
    set_surface(hass, 999)
    await hass.async_block_till_done()
    assert place_value(hass, "surface_pressure", "change_3h") == pytest.approx(-1)
    assert place_value(hass, "surface_pressure", "range_24h") in (None, pytest.approx(1))
    frozen.tick(3 * 3600 - 30)  # the window now starts during the glitch
    entry = hass.config_entries.async_entries(DOMAIN)[0]
    await entry.runtime_data.weather.async_refresh()
    assert place_value(hass, "surface_pressure", "change_3h") is None


# --- R3: the tracker goes silent on a trip --------------------------------------

LOST = [STATE_UNAVAILABLE, STATE_UNKNOWN]


@pytest.mark.parametrize("lost", LOST)
async def test_travelling_is_kept_while_the_tracker_is_silent(
    hass: HomeAssistant, frozen, mock_open_meteo, lost
) -> None:
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    ((subentry_id, who),) = entry.runtime_data.people.items()
    distance = who.data.distance_km

    await move(hass, lost)
    frozen.tick(3 * 86400)  # no time limit
    await who.async_refresh()
    await hass.async_block_till_done()

    assert travelling(hass).state == "on"
    assert location(hass).state == "Away"
    assert location(hass).attributes["assumed"] is True
    assert who.data.spot == (-33.46, 151.23)
    assert who.data.distance_km == distance
    assert who.away_online()
    assert forecast_state(hass, entry, subentry_id)["location"] == "away"

    # An attack logged now is a travel attack, which learning skips.
    await act(hass, "start")
    snapshot = stored(hass, entry)[0]["snapshot"]
    assert snapshot["travelling"] is True
    assert snapshot["location_assumed"] is True

    await move(hass, "home")
    assert travelling(hass).state == "off"
    assert away_unavailable(hass)
    assert location(hass).attributes["assumed"] is False


async def test_the_stop_distance_still_holds_after_silence(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    set_tracker(hass, ALEX, "not_home", **spot_km(40))
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    await move(hass, STATE_UNAVAILABLE)
    # 28 km: inside the 32 km radius, beyond the 24 km stop distance.
    await move(hass, "not_home", **spot_km(28))
    assert travelling(hass).state == "on"
    await move(hass, STATE_UNAVAILABLE)
    await move(hass, "not_home", **spot_km(20))
    assert travelling(hass).state == "off"


@pytest.mark.parametrize("lost", LOST)
async def test_silence_at_home_still_means_home(
    hass: HomeAssistant, frozen, mock_open_meteo, lost
) -> None:
    set_tracker(hass, ALEX, "home")
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    await move(hass, lost)
    assert travelling(hass).state == "off"
    assert location(hass).state == "Home"


async def test_a_removed_tracker_ends_travelling(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """An entity that no longer exists will never report again."""
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    hass.states.async_remove(ALEX)
    await hass.async_block_till_done()
    assert travelling(hass).state == "off"


@pytest.mark.parametrize("lost", LOST)
async def test_restart_while_the_tracker_is_silent(
    hass: HomeAssistant, frozen, mock_open_meteo, lost
) -> None:
    """Travelling comes back from before the restart. The spot doesn't (it's
    never saved), so there are no away readings, and the forecast says it's
    showing the home weather, until the tracker reports."""
    hass.set_state(CoreState.not_running)
    mock_restore_cache(hass, [State("binary_sensor.alex_outside_home_area", "on")])
    set_tracker(hass, ALEX, lost)
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    await hass.async_start()
    await hass.async_block_till_done()
    ((subentry_id, who),) = entry.runtime_data.people.items()

    assert travelling(hass).state == "on"
    assert location(hass).state == "Away"
    assert away_unavailable(hass)
    assert who.data.spot is None
    assert who.data.experienced is None  # not the home pressure
    state = forecast_state(hass, entry, subentry_id)
    assert (state["location"], state["home_fallback"]) == ("home", True)
    assert len(weather_calls(mock_open_meteo)) == 1  # only the place's

    await move(hass, "not_home", **AWAY_SPOT)
    assert travelling(hass).state == "on"
    assert not away_unavailable(hass)
    state = forecast_state(hass, entry, subentry_id)
    assert (state["location"], state["home_fallback"]) == ("away", False)


# --- R4: a very long outage --------------------------------------------------------


async def test_a_long_outage_never_overflows(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await setup_place(hass)
    online = entry.runtime_data.weather.online["weather"]
    mock_open_meteo.clear_requests()
    mock_open_meteo.get(API_URL, status=503)
    for failures in (45, 5000):
        online.failures = failures
        online.next_try = None
        await online.async_refresh()
        assert online.failures == failures + 1
        assert online.update_interval == OPEN_METEO_UPDATE_INTERVAL
        assert online.last_cause
        assert online.next_try is not None


# --- R5: positions that can't be real ------------------------------------------------

BAD_POSITIONS = [
    (1000, 1000),
    (91, 10),
    (-90.5, 10),
    (10, 180.5),
    (True, True),
    (False, 100),
    (0, 0),
    (0.0, 0.0),
    (float("nan"), 10),
    (float("inf"), 10),
]


@pytest.mark.parametrize(("latitude", "longitude"), BAD_POSITIONS)
async def test_impossible_positions_are_no_position(
    hass: HomeAssistant, frozen, mock_open_meteo, latitude, longitude
) -> None:
    set_tracker(hass, ALEX, "not_home", latitude=latitude, longitude=longitude)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert travelling(hass).state == "off"
    assert travelling(hass).attributes["distance_from_place"] is None
    assert len(weather_calls(mock_open_meteo)) == 1  # only the place's


@pytest.mark.parametrize(("latitude", "longitude"), [(0, 0), (1000, 1000)])
async def test_an_impossible_position_on_a_trip_keeps_the_last_spot(
    hass: HomeAssistant, frozen, mock_open_meteo, latitude, longitude
) -> None:
    """A phone that loses its GPS fix abroad hasn't come home."""
    set_tracker(hass, ALEX, "not_home", **AWAY_SPOT)
    entry = await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    (who,) = entry.runtime_data.people.values()
    await move(hass, "not_home", latitude=latitude, longitude=longitude)
    assert travelling(hass).state == "on"
    assert who.data.spot == (-33.46, 151.23)
    assert not away_unavailable(hass)


@pytest.mark.parametrize(
    ("latitude", "longitude"), [(0, 100), (10.5, 0), (-90, 180), (0.01, 0.01)]
)
async def test_real_positions_near_the_edges_still_count(
    hass: HomeAssistant, frozen, mock_open_meteo, latitude, longitude
) -> None:
    set_tracker(hass, ALEX, "not_home", latitude=latitude, longitude=longitude)
    await setup_place(hass, people=[person("Alex", person_entity=ALEX)])
    assert travelling(hass).state == "on"
    assert requests_for(mock_open_meteo, f"{latitude:.2f}") == 1


async def test_an_allowed_user_still_gets_the_plain_errors(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    """The existing plain errors still reach a user who's allowed."""
    await place(hass)
    user = await make_user(hass, GROUP_ID_USER)
    with pytest.raises(ServiceValidationError) as caught:
        await call_as(hass, user.id, "start", {"entity_id": [ATTACK, JORDAN_ATTACK]})
    assert caught.value.translation_key == "one_person"


# --- help text -----------------------------------------------------------


def _person_steps() -> list[dict[str, Any]]:
    """The add and change person screens' text."""
    path = Path(measures.__file__).parent / "translations" / "en.json"
    steps = json.loads(path.read_text(encoding="utf-8"))["config_subentries"]["person"]["step"]
    return [step for step in steps.values() if "quiet_start" in json.dumps(step)]


def test_person_screens_say_what_a_silent_tracker_does() -> None:
    steps = _person_steps()
    assert len(steps) == 2
    for step in steps:
        assert "or while the tracker is unknown, they're treated" not in step["description"]
        assert "they stay away until it reports again" in step["description"]


def test_quiet_hours_help_gives_the_defaults_in_both_clocks() -> None:
    for step in _person_steps():
        text = json.dumps(step, ensure_ascii=False)
        for default in (DEFAULT_QUIET_START, DEFAULT_QUIET_END):
            when = time.fromisoformat(default)
            twelve = when.strftime("%I:%M %p").lstrip("0")
            assert f"Default {twelve} ({when.strftime('%H:%M')})." in text
