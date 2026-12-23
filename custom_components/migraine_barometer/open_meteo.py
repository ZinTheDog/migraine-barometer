"""Minimal client for Open-Meteo's services (https://open-meteo.com).

- Forecast API: weather (pressure, temperature, humidity, gusts), plus
  sunshine and solar radiation for the attack snapshot (0.2).
- Air Quality API: PM2.5, nitrogen dioxide and ozone (CAMS models).
- Historical Weather API (ERA5) and the Air Quality API's archive: the
  past years the forecast card compares with (climate_history.py, 0.2).

Open-Meteo is free and needs no account or key. Each request sends only
rounded coordinates and the list of values wanted; nothing about the user.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from json import JSONDecodeError
import math
from typing import Any

import aiohttp

from homeassistant.const import (
    PERCENTAGE,
    UnitOfDensity,
    UnitOfIrradiance,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.util.unit_conversion import (
    BaseUnitConverter,
    DurationConverter,
    NitrogenDioxideConcentrationConverter,
    OzoneConcentrationConverter,
    PressureConverter,
    SpeedConverter,
    TemperatureConverter,
)

from .windows import Series

API_URL = "https://api.open-meteo.com/v1/forecast"
AIR_QUALITY_API_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
ARCHIVE_API_URL = "https://archive-api.open-meteo.com/v1/archive"
REQUEST_TIMEOUT = 15  # seconds
AIR_QUALITY_TIMEOUT = 10  # seconds
HISTORY_TIMEOUT = 60  # seconds: a year of data per request

# Two days back and five ahead: the 48 h windows and the next-24 h forecast
# change work from the first request, without waiting to collect history.
# Days are GMT days, so five are needed for the forecast card's third local
# day to have its whole next day in any time zone (up to 12 hours west of
# Greenwich, the fourth local day ends at noon GMT on the fifth day).
PAST_DAYS = 2
FORECAST_DAYS = 5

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

# Asked for in the same request, but optional: if Open-Meteo leaves one out,
# the rest of the answer is still used. Sunlight for the attack snapshot:
# sunshine duration (time with sunshine in the hour before each time,
# converted to hours) and
# shortwave radiation (the mean solar radiation over that hour).
OPTIONAL_HOURLY_VARIABLES: Variables = {
    "sunshine_duration": (UnitOfTime.HOURS, DurationConverter),
    "shortwave_radiation": (UnitOfIrradiance.WATTS_PER_SQUARE_METER, None),
}

# Daily history from the Historical Weather API, for the forecast card's
# "usual for the time of year".
HISTORY_DAILY_VARIABLES: Variables = {
    "temperature_2m_mean": (UnitOfTemperature.CELSIUS, TemperatureConverter),
    "pressure_msl_mean": (UnitOfPressure.HPA, PressureConverter),
}
# ...and hourly sea-level pressure in the same request, for the usual
# 3 h and 6 h falls and 24 h rises.
HISTORY_HOURLY_VARIABLES: Variables = {
    "pressure_msl": (UnitOfPressure.HPA, PressureConverter),
}

# Air quality: three days back, so the forecast card has whole local days
# for yesterday and the day before even west of Greenwich (requests use
# GMT days), and 4 ahead (the service offers up to 7), so the day after
# tomorrow has its day before.
AIR_QUALITY_PAST_DAYS = 3
AIR_QUALITY_FORECAST_DAYS = 4
AIR_QUALITY_VARIABLES: Variables = {
    "pm2_5": (UnitOfDensity.MICROGRAMS_PER_CUBIC_METER, None),
    "nitrogen_dioxide": (
        UnitOfDensity.MICROGRAMS_PER_CUBIC_METER,
        NitrogenDioxideConcentrationConverter,
    ),
    "ozone": (UnitOfDensity.MICROGRAMS_PER_CUBIC_METER, OzoneConcentrationConverter),
}
# The air-quality history the forecast card's score needs: NO2 and ozone.
HISTORY_AIR_QUALITY_VARIABLES: Variables = {
    key: AIR_QUALITY_VARIABLES[key] for key in ("nitrogen_dioxide", "ozone")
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
            "hourly": ",".join([*HOURLY_VARIABLES, *OPTIONAL_HOURLY_VARIABLES]),
            "past_days": str(PAST_DAYS),
            "forecast_days": str(FORECAST_DAYS),
            "temperature_unit": "celsius",
            "wind_speed_unit": "kmh",
            "timezone": "GMT",
            "timeformat": "unixtime",
        }
        payload = await self._async_get(API_URL, params, REQUEST_TIMEOUT)
        return parse_response(payload, optional=OPTIONAL_HOURLY_VARIABLES)

    async def async_get_history(
        self, latitude: float, longitude: float, start: str, end: str
    ) -> dict[str, list[tuple[float, float | None]]]:
        """Daily mean temperature and sea-level pressure, and hourly
        sea-level pressure, from the ERA5 archive, from start to end
        (dates, YYYY-MM-DD). Days are the place's
        local calendar days: timezone=auto makes Open-Meteo work the zone
        out from the rounded location already sent, so nothing more leaves
        the house."""
        params = {
            "latitude": f"{round_coordinate(latitude):.2f}",
            "longitude": f"{round_coordinate(longitude):.2f}",
            "start_date": start,
            "end_date": end,
            "daily": ",".join(HISTORY_DAILY_VARIABLES),
            "hourly": ",".join(HISTORY_HOURLY_VARIABLES),
            "temperature_unit": "celsius",
            "timezone": "auto",
            "timeformat": "unixtime",
        }
        payload = await self._async_get(ARCHIVE_API_URL, params, HISTORY_TIMEOUT)
        return {
            **parse_series(payload, "daily", HISTORY_DAILY_VARIABLES),
            **parse_series(payload, "hourly", HISTORY_HOURLY_VARIABLES),
        }

    async def async_get_air_quality_history(
        self, latitude: float, longitude: float, start: str, end: str
    ) -> dict[str, list[tuple[float, float | None]]]:
        """Hourly NO2 and ozone from the Air Quality API's archive, from
        start to end (local dates, timezone=auto as above). Hours it has no
        data for are None."""
        params = {
            "latitude": f"{round_coordinate(latitude):.2f}",
            "longitude": f"{round_coordinate(longitude):.2f}",
            "start_date": start,
            "end_date": end,
            "hourly": ",".join(HISTORY_AIR_QUALITY_VARIABLES),
            "timezone": "auto",
            "timeformat": "unixtime",
        }
        payload = await self._async_get(AIR_QUALITY_API_URL, params, HISTORY_TIMEOUT)
        return parse_series(payload, "hourly", HISTORY_AIR_QUALITY_VARIABLES)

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
        except (aiohttp.ContentTypeError, JSONDecodeError):
            # Answered, but not by Open-Meteo's API: a sign-in page or a
            # proxy, say. ContentTypeError is a ClientResponseError with
            # status 200, so it has to be caught before those. An HTTP
            # error with a web page as its body never gets this far.
            raise OpenMeteoError(
                "Open-Meteo's answer wasn't JSON", "Answer wasn't JSON"
            ) from None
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
    payload: Any,
    variables: Variables = HOURLY_VARIABLES,
    optional: Variables | None = None,
) -> OpenMeteoForecast:
    """Turn an Open-Meteo JSON response into series, checking units.

    Anything malformed (wrong types, values that aren't numbers) becomes an
    OpenMeteoError, so the coordinator reports a clean failure and retries
    later instead of logging an unexpected error.
    """
    try:
        return _parse(payload, variables, optional or {})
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


def _converter(
    variable: str, unit: Any, target_unit: str, converter: type[BaseUnitConverter] | None
) -> Callable[[float], float]:
    """Convert from the unit Open-Meteo says it used; never assume it."""
    if converter is None:
        if unit != target_unit:
            raise OpenMeteoError(f"Unexpected unit {unit!r} for {variable}")
        return float
    if unit not in converter.VALID_UNITS:
        raise OpenMeteoError(f"Unexpected unit {unit!r} for {variable}")
    return converter.converter_factory(unit, target_unit)


def _points(
    block: dict[str, Any],
    units: dict[str, Any],
    times: list[float],
    variable: str,
    target: tuple[str, type[BaseUnitConverter] | None],
) -> tuple[tuple[float, float | None], ...] | None:
    """One variable's (time, value) points, or None if it's missing."""
    raw = block.get(variable)
    if not isinstance(raw, list) or len(raw) != len(times):
        return None
    convert = _converter(variable, normalize_unit(units.get(variable)), *target)
    return tuple(
        (when, _number(value, convert)) for when, value in zip(times, raw, strict=True)
    )


def parse_series(
    payload: Any, block_name: str, variables: Variables
) -> dict[str, list[tuple[float, float | None]]]:
    """A history answer's points per variable ("daily" or "hourly"
    block), checking units like parse_response."""
    try:
        block = payload[block_name]
        units = payload[f"{block_name}_units"]
        times = [float(t) for t in block["time"]]
        result: dict[str, list[tuple[float, float | None]]] = {}
        for variable, target in variables.items():
            points = _points(block, units, times, variable, target)
            if points is None:
                raise OpenMeteoError(f"Open-Meteo sent no usable {variable} data")
            result[variable] = list(points)
    except OpenMeteoError:
        raise
    except (AttributeError, KeyError, TypeError, ValueError) as err:
        raise OpenMeteoError(
            f"Unexpected Open-Meteo response ({type(err).__name__})"
        ) from None
    return result


def _parse(
    payload: Any, variables: Variables, optional: Variables
) -> OpenMeteoForecast:
    try:
        hourly = payload["hourly"]
        units = payload["hourly_units"]
        times = [float(t) for t in hourly["time"]]
    except (KeyError, TypeError, ValueError) as err:
        raise OpenMeteoError(f"Unexpected Open-Meteo response: {err}") from err

    series: dict[str, Series] = {}
    for variable, target in variables.items():
        points = _points(hourly, units, times, variable, target)
        if points is None:
            raise OpenMeteoError(f"Open-Meteo sent no usable {variable} data")
        series[variable] = Series(points=points, interpolate=True)
    for variable, target in optional.items():
        try:
            points = _points(hourly, units, times, variable, target)
        except OpenMeteoError:
            points = None  # an unexpected unit: leave this one out
        if points is not None:
            series[variable] = Series(points=points, interpolate=True)
    elevation = payload.get("elevation")
    return OpenMeteoForecast(
        hourly=series,
        elevation=float(elevation) if isinstance(elevation, (int, float)) else None,
    )
