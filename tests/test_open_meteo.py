"""Tests for the Open-Meteo client. The network is mocked throughout."""

from urllib.parse import parse_qs

import pytest

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.migraine_barometer.open_meteo import (
    API_URL,
    OpenMeteoClient,
    OpenMeteoError,
)

from .conftest import BASE_HPA, NOW, open_meteo_payload


async def test_sends_only_rounded_location_and_parameters(
    hass: HomeAssistant, aioclient_mock
) -> None:
    aioclient_mock.get(API_URL, json=open_meteo_payload())
    client = OpenMeteoClient(async_get_clientsession(hass))

    data = await client.async_get_hourly(45.12345, 7.98765)

    assert aioclient_mock.call_count == 1
    _, url, body, _ = aioclient_mock.mock_calls[0]
    assert body is None
    query = {k: v[0] for k, v in parse_qs(url.query_string).items()}
    assert query == {
        "latitude": "45.12",
        "longitude": "7.99",
        "hourly": "pressure_msl,surface_pressure,temperature_2m,"
        "relative_humidity_2m,wind_gusts_10m",
        "past_days": "2",
        "forecast_days": "2",
        "temperature_unit": "celsius",
        "wind_speed_unit": "kmh",
        "timezone": "GMT",
        "timeformat": "unixtime",
    }
    assert data.hourly["pressure_msl"].value_at(NOW.timestamp()) == BASE_HPA
    # The model elevation comes in the same response; no extra request.
    assert data.elevation == 250.0


async def test_missing_elevation_is_none(hass: HomeAssistant, aioclient_mock) -> None:
    payload = open_meteo_payload()
    del payload["elevation"]
    aioclient_mock.get(API_URL, json=payload)
    client = OpenMeteoClient(async_get_clientsession(hass))

    assert (await client.async_get_hourly(45.0, 7.0)).elevation is None


async def test_converts_pressure_using_reported_unit(
    hass: HomeAssistant, aioclient_mock
) -> None:
    payload = open_meteo_payload()
    payload["hourly_units"]["pressure_msl"] = "Pa"
    payload["hourly"]["pressure_msl"] = [101325.0] * len(payload["hourly"]["time"])
    aioclient_mock.get(API_URL, json=payload)
    client = OpenMeteoClient(async_get_clientsession(hass))

    data = await client.async_get_hourly(45.0, 7.0)

    assert data.hourly["pressure_msl"].value_at(NOW.timestamp()) == pytest.approx(
        1013.25
    )


def _with_bad_value(payload, value):
    payload["hourly"]["pressure_msl"][3] = value
    return payload


@pytest.mark.parametrize(
    "mock_kwargs",
    [
        {"status": 500},
        {"json": {"error": True, "reason": "made-up failure"}},
        {"json": open_meteo_payload(pressure_unit="furlongs")},
        {"exc": TimeoutError()},
        # Partly broken answers (review for 0.0.22): each must be a clean
        # OpenMeteoError, never an unexpected-error traceback.
        {"json": {**open_meteo_payload(), "hourly_units": ["not", "a", "dict"]}},
        {"json": {**open_meteo_payload(), "hourly": ["not", "a", "dict"]}},
        {"json": _with_bad_value(open_meteo_payload(), "not a number")},
        {"json": _with_bad_value(open_meteo_payload(), {"a": 1})},
        {"json": ["not", "an", "object"]},
        {"text": "<html>not json</html>"},
    ],
)
async def test_errors_are_reported(
    hass: HomeAssistant, aioclient_mock, mock_kwargs
) -> None:
    aioclient_mock.get(API_URL, **mock_kwargs)
    client = OpenMeteoClient(async_get_clientsession(hass))

    with pytest.raises(OpenMeteoError):
        await client.async_get_hourly(45.0, 7.0)


async def test_http_error_names_no_location(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """aiohttp's own error text holds the request URL, and with it the
    rounded location; the error that reaches the log must not."""
    aioclient_mock.get(API_URL, status=503)
    client = OpenMeteoClient(async_get_clientsession(hass))

    with pytest.raises(OpenMeteoError) as caught:
        await client.async_get_hourly(45.123, 7.987)

    text = str(caught.value)
    assert "503" in text
    assert "url" not in text and "45.1" not in text and "latitude" not in text
    assert caught.value.__cause__ is None


def air_quality_payload(now=NOW, no2_unit="μg/m³"):
    """Synthetic air quality: PM2.5 10, NO2 20, ozone 60, flat."""
    hours = range(-48, 24)
    start = int(now.timestamp())
    return {
        "latitude": 45.12,
        "longitude": 7.99,
        "hourly_units": {
            "time": "unixtime",
            "pm2_5": "μg/m³",
            "nitrogen_dioxide": no2_unit,
            "ozone": "μg/m³",
        },
        "hourly": {
            "time": [start + h * 3600 for h in hours],
            "pm2_5": [10.0 for _ in hours],
            "nitrogen_dioxide": [20.0 for _ in hours],
            "ozone": [60.0 for _ in hours],
        },
    }


async def test_air_quality_request_and_units(
    hass: HomeAssistant, aioclient_mock
) -> None:
    from custom_components.migraine_barometer.open_meteo import AIR_QUALITY_API_URL

    aioclient_mock.get(AIR_QUALITY_API_URL, json=air_quality_payload(no2_unit="ppb"))
    client = OpenMeteoClient(async_get_clientsession(hass))

    data = await client.async_get_air_quality(45.12345, 7.98765)

    _, url, _, _ = aioclient_mock.mock_calls[0]
    query = {k: v[0] for k, v in parse_qs(url.query_string).items()}
    assert query == {
        "latitude": "45.12",
        "longitude": "7.99",
        "hourly": "pm2_5,nitrogen_dioxide,ozone",
        "past_days": "2",
        "forecast_days": "1",
        "timezone": "GMT",
        "timeformat": "unixtime",
    }
    now = NOW.timestamp()
    assert data.hourly["pm2_5"].value_at(now) == 10.0
    # The response said ppb, so it's converted with HA's own converter.
    assert data.hourly["nitrogen_dioxide"].value_at(now) == pytest.approx(38.25, abs=0.01)


async def test_air_quality_micro_sign_is_accepted(
    hass: HomeAssistant, aioclient_mock
) -> None:
    from custom_components.migraine_barometer.open_meteo import AIR_QUALITY_API_URL

    payload = air_quality_payload()
    payload["hourly_units"]["pm2_5"] = "µg/m³"  # micro sign, not Greek mu
    aioclient_mock.get(AIR_QUALITY_API_URL, json=payload)
    client = OpenMeteoClient(async_get_clientsession(hass))

    data = await client.async_get_air_quality(45.0, 7.0)
    assert data.hourly["pm2_5"].value_at(NOW.timestamp()) == 10.0


async def test_failures_back_off_to_hourly(hass: HomeAssistant) -> None:
    """While Open-Meteo is down, the retry wait doubles from 10 minutes up to
    the normal hour, and one success resets it (review for 0.0.22)."""
    from datetime import timedelta

    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.migraine_barometer.const import DOMAIN
    from custom_components.migraine_barometer.coordinator import (
        OpenMeteoCoordinator,
    )

    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    answers: list = []

    async def fetch(latitude: float, longitude: float):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    coordinator = OpenMeteoCoordinator(hass, entry, fetch, (45.0, 7.0))
    waits = []
    for _ in range(5):
        answers.append(OpenMeteoError("down"))
        await coordinator.async_refresh()
        assert not coordinator.last_update_success
        assert coordinator.forecast is None
        waits.append(coordinator.update_interval)
    assert waits == [timedelta(minutes=m) for m in (10, 20, 40, 60, 60)]

    answers.append(object())
    await coordinator.async_refresh()
    assert coordinator.last_update_success
    assert coordinator.update_interval == timedelta(hours=1)

    answers.append(OpenMeteoError("down again"))
    await coordinator.async_refresh()
    assert coordinator.update_interval == timedelta(minutes=10)
    await coordinator.async_shutdown()


def test_non_finite_values_are_gaps() -> None:
    """NaN in an answer (Python's JSON reader accepts it) is a gap, not a value."""
    from custom_components.migraine_barometer.open_meteo import parse_response

    payload = open_meteo_payload()
    payload["hourly"]["pressure_msl"][2] = float("nan")
    payload["hourly"]["pressure_msl"][3] = float("inf")
    points = parse_response(payload).hourly["pressure_msl"].points
    assert points[2][1] is None and points[3][1] is None
    assert points[4][1] is not None
