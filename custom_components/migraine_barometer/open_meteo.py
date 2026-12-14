"""Minimal client for two Open-Meteo services (https://open-meteo.com).

- Forecast API: weather (pressure, temperature, humidity, gusts).
- Air Quality API: PM2.5, nitrogen dioxide and ozone (CAMS models).

Open-Meteo is free and needs no account or key. Each request sends only
rounded coordinates and the list of values wanted; nothing about the user.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import math
from typing import Any

import aiohttp

from homeassistant.const import (
    PERCENTAGE,
    UnitOfDensity,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
)
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    NitrogenDioxideConcentrationConverter,
    OzoneConcentrationConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .windows import Series

API_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
REQUEST_TIMEOUT = 15  # seconds
AIR_QUALITY_TIMEOUT = 10  # seconds

# Two days back and two ahead: the 48 h windows and the next-24 h forecast
# change work from the first request, without waiting to collect history.
PAST_DAYS = 2
FORECAST_DAYS = 2

# Hourly variables requested, with the unit we convert each one to. The
# response says which unit it used; we read that and convert, never assume.
type Variables = dict[str, tuple[str, type[BaseUnitConverter] | None]]

HOURLY_VARIABLES: Variables = {
    "pressure_msl": (UnitOfPressure.HPA, PressureConverter),
    "surface_pressure": (UnitOfPressure.HPA, PressureConverter),
    "temperature_2m": (UnitOfTemperature.CELSIUS, TemperatureConverter),
    "relative_humidity_2m": (PERCENTAGE, None),
    "wind_gusts_10m": (UnitOfSpeed.KILOMETERS_PER_HOUR, SpeedConverter),
}

# Air quality: two days back for the previous-day averages, one ahead.
AIR_QUALITY_PAST_DAYS = 2
AIR_QUALITY_FORECAST_DAYS = 1
AIR_QUALITY_VARIABLES: Variables = {
    "pm2_5": (UnitOfDensity.MICROGRAMS_PER_CUBIC_METER, None),
    "nitrogen_dioxide": (
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        NitrogenDioxideConcentrationConverter,
    ),
    "ozone": (UnitOfDensity.MICROGRAMS_PER_CUBIC_METER, OzoneConcentrationConverter),
}


def normalize_unit(unit: Any) -> Any:
    """Treat the micro sign (U+00B5) and Greek mu (U+03BC) as the same.

    Home Assistant's µg/m³ uses Greek mu; some sources use the micro sign.
    """
    return unit.replace("\u00b5", "\u03bc") if isinstance(unit, str) else unit


class OpenMeteoError(Exception):
    """Open-Meteo could not be reached or sent something unusable.

    cause is a short, plain-English reason for the Online data sensor. Like
    the message, it never holds the request URL or the location.
    """

    def __init__(self, message: str, cause: str = "Unreadable answer") -> None:
        """Keep the log message and the short cause."""
        super().__init__(message)
        self.cause = cause


def _http_cause(status: int) -> str:
    """A short cause for an HTTP error status."""
    if status >= 500:
        return f"Server error (HTTP {status})"
    if status == 429:
        return "Too many requests (HTTP 429)"
    return f"Request refused (HTTP {status})"


def round_coordinate(value: float) -> float:
    """Round a coordinate to 2 decimal places (about 1 km)."""
    return round(value, 2)


@dataclass(frozen=True, slots=True)
class OpenMeteoForecast:
    """Hourly series from one Open-Meteo response, in HOURLY_VARIABLES units.

    elevation is the model elevation of the rounded spot in metres, which
    Open-Meteo returns with every response (from a 90 m elevation model),
    or None if missing.
    """

    hourly: dict[str, Series]
    elevation: float | None = None


class OpenMeteoClient:
    """Fetches hourly data for one location."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Use Home Assistant's shared aiohttp session."""
        self._session = session

    async def async_get_hourly(
        self, latitude: float, longitude: float
    ) -> OpenMeteoForecast:
        """Fetch past and forecast weather, rounding the location first."""
        params = {
            "latitude": f"{round_coordinate(latitude):.2f}",
            "longitude": f"{round_coordinate(longitude):.2f}",
            "hourly": ",".join(HOURLY_VARIABLES),
            "past_days": str(PAST_DAYS),
            "forecast_days": str(FORECAST_DAYS),
            "temperature_unit": "celsius",
            "wind_speed_unit": "kmh",
            "timezone": "GMT",
            "timeformat": "unixtime",
        }
        payload = await self._async_get(API_URL, params, REQUEST_TIMEOUT)
        return parse_response(payload)

    async def async_get_air_quality(
        self, latitude: float, longitude: float
    ) -> OpenMeteoForecast:
        """Fetch past and forecast air quality, rounding the location first."""
        params = {
            "latitude": f"{round_coordinate(latitude):.2f}",
            "longitude": f"{round_coordinate(longitude):.2f}",
            "hourly": ",".join(AIR_QUALITY_VARIABLES),
            "past_days": str(AIR_QUALITY_PAST_DAYS),
            "forecast_days": str(AIR_QUALITY_FORECAST_DAYS),
            "timezone": "GMT",
            "timeformat": "unixtime",
        }
        payload = await self._async_get(
            AIR_QUALITY_API_URL, params, AIR_QUALITY_TIMEOUT
        )
        return parse_response(payload, AIR_QUALITY_VARIABLES)

    async def _async_get(
        self, url: str, params: dict[str, str], timeout: float
    ) -> Any:
        try:
            async with self._session.get(
                url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)
            ) as response:
                response.raise_for_status()
                return await response.json()
        except aiohttp.ClientResponseError as err:
            # Only the status: the error's own text holds the request URL,
            # and with it the (rounded) location, which never goes in logs.
            raise OpenMeteoError(
                f"Open-Meteo answered with HTTP status {err.status}",
                _http_cause(err.status),
            ) from None
        except TimeoutError:
            raise OpenMeteoError(
                "Open-Meteo did not answer in time", "No answer in time"
            ) from None
        except aiohttp.ClientError as err:
            raise OpenMeteoError(
                f"Request to Open-Meteo failed ({type(err).__name__})",
                "Couldn't reach the server",
            ) from None
        except ValueError as err:
            raise OpenMeteoError(
                f"Request to Open-Meteo failed ({type(err).__name__})"
            ) from None


def parse_response(
    payload: Any, variables: Variables = HOURLY_VARIABLES
) -> OpenMeteoForecast:
    """Turn an Open-Meteo JSON response into series, checking units.

    Anything malformed (wrong types, values that aren't numbers) becomes an
    OpenMeteoError, so the coordinator reports a clean failure and retries
    later instead of logging an unexpected error.
    """
    try:
        return _parse(payload, variables)
    except OpenMeteoError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        raise OpenMeteoError(
            f"Unexpected Open-Meteo response ({type(err).__name__})"
        ) from None


def _number(value: Any, convert: Callable[[float], float]) -> float | None:
    """A value in the target unit; None (a gap) for null, NaN or infinity."""
    if value is None:
        return None
    number = float(value)
    return convert(number) if math.isfinite(number) else None


def _parse(payload: Any, variables: Variables) -> OpenMeteoForecast:
    try:
        hourly = payload["hourly"]
        units = payload["hourly_units"]
        times = [float(t) for t in hourly["time"]]
    except (KeyError, TypeError, ValueError) as err:
        raise OpenMeteoError(f"Unexpected Open-Meteo response: {err}") from err

    series: dict[str, Series] = {}
    for variable, (target_unit, converter) in variables.items():
        raw = hourly.get(variable)
        unit = normalize_unit(units.get(variable))
        if not isinstance(raw, list) or len(raw) != len(times):
            raise OpenMeteoError(f"Open-Meteo sent no usable {variable} data")
        if converter is None:
            if unit != target_unit:
                raise OpenMeteoError(f"Unexpected unit {unit!r} for {variable}")
            convert: Callable[[float], float] = float
        else:
            if unit not in converter.VALID_UNITS:
                raise OpenMeteoError(f"Unexpected unit {unit!r} for {variable}")
            convert = converter.converter_factory(unit, target_unit)

        series[variable] = Series(
            points=tuple(
                (when, _number(value, convert))
                for when, value in zip(times, raw, strict=True)
            ),
            interpolate=True,
        )
    elevation = payload.get("elevation")
    return OpenMeteoForecast(
        hourly=series,
        elevation=float(elevation) if isinstance(elevation, (int, float)) else None,
    )
