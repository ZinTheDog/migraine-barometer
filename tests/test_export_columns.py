"""The CSV header is pinned.

THE RULE: columns are append-only. People open exports in spreadsheets and
scripts that find columns by position, so an existing column never moves,
is never renamed and is never removed. A new column goes at the end of
export.COLUMNS, and then at the end of PINNED_HEADER below.

If this test fails because you changed the order or a name in PINNED_HEADER
or in COLUMNS, undo that: put the change back and add the new column at the
end instead. The only valid change to PINNED_HEADER is new lines at its end.
"""

import csv
import io

from custom_components.migraine_barometer.export import (
    COLUMNS,
    VALUE_HEADERS,
    to_csv,
)
from custom_components.migraine_barometer.log_fields import FIELDS

# The header, exactly. Append only.
PINNED_HEADER = [
    "entry_id",
    "person",
    "status",
    "onset",
    "aura_end",
    "medications",
    "aura_side",
    "headache_severity",
    "nausea",
    "sleep_hours",
    "last_meal",
    "stress",
    "notes",
    "alcohol",
    "bright_light",
    "strong_smells",
    "skipped_caffeine",
    "screen_time",
    "dehydration",
    "light_sensitivity",
    "sound_sensitivity",
    "aura_type",
    "headache_location",
    "end_time",
    "cycle_day",
    "cycle_phase",
    "created",
    "updated",
    "summary",
    "snapshot_taken_at",
    "snapshot_late",
    "snapshot_minutes_after_onset",
    "snapshot_reason",
    "location",
    "location_assumed",
    "travelling",
    "distance_km",
    "pressure (hPa)",
    "pressure_change_3h (hPa)",
    "pressure_change_6h (hPa)",
    "pressure_change_12h (hPa)",
    "pressure_change_24h (hPa)",
    "pressure_change_48h (hPa)",
    "pressure_range_24h (hPa)",
    "pressure_forecast_change_24h (hPa)",
    "surface_pressure (hPa)",
    "surface_pressure_change_24h (hPa)",
    "temperature (°C)",
    "temperature_change_24h (°C)",
    "temperature_range_24h (°C)",
    "humidity (%)",
    "max_wind_gust_24h (km/h)",
    "elevation (m)",
    "elevation_change_from_home (m)",
    "pm25 (μg/m³)",
    "pm25_previous_day_average (μg/m³)",
    "nitrogen_dioxide (μg/m³)",
    "nitrogen_dioxide_previous_day_average (μg/m³)",
    "ozone (μg/m³)",
    "ozone_previous_day_average (μg/m³)",
    "lightning_strikes",
    "lightning_closest (km)",
    "lightning_window_hours (h)",
    "pressure source",
    "pressure_change_3h source",
    "pressure_change_6h source",
    "pressure_change_12h source",
    "pressure_change_24h source",
    "pressure_change_48h source",
    "pressure_range_24h source",
    "pressure_forecast_change_24h source",
    "surface_pressure source",
    "surface_pressure_change_24h source",
    "temperature source",
    "temperature_change_24h source",
    "temperature_range_24h source",
    "humidity source",
    "max_wind_gust_24h source",
    "elevation source",
    "elevation_change_from_home source",
    "pm25 source",
    "pm25_previous_day_average source",
    "nitrogen_dioxide source",
    "nitrogen_dioxide_previous_day_average source",
    "ozone source",
    "ozone_previous_day_average source",
    "lightning_strikes source",
    "lightning_closest source",
    "lightning_window_hours source",
    "concluded_at",
    "concluded_by",
    "end_time_source",
    "pain_2h",
    "function_2h",
    "pain_after_dose",
    "function_after_dose",
    "back_to_normal_next_day",
    "checkins_count",
    "checkins",
    "sunshine_24h (h)",
    "shortwave_radiation_24h (W/m²)",
    "sunshine_24h source",
    "shortwave_radiation_24h source",
    "pressure_where_you_are (hPa)",
    "pressure_where_you_are_change_3h (hPa)",
    "pressure_where_you_are_change_6h (hPa)",
    "pressure_where_you_are_change_12h (hPa)",
    "pressure_where_you_are_change_24h (hPa)",
    "pressure_where_you_are_change_48h (hPa)",
    "pressure_where_you_are source",
    "pressure_where_you_are_change_3h source",
    "pressure_where_you_are_change_6h source",
    "pressure_where_you_are_change_12h source",
    "pressure_where_you_are_change_24h source",
    "pressure_where_you_are_change_48h source",
    "city",
    "state",
    "country",
]


def test_header_is_pinned() -> None:
    assert list(COLUMNS) == PINNED_HEADER


def test_written_header_matches() -> None:
    text = to_csv([], {})
    assert next(csv.reader(io.StringIO(text))) == PINNED_HEADER


def test_no_duplicate_columns() -> None:
    assert len(set(COLUMNS)) == len(COLUMNS)


def test_every_log_field_has_a_column() -> None:
    """A new log field needs a column (at the end), or it would be left
    out of exports without anyone noticing."""
    missing = [field.key for field in FIELDS if field.key not in COLUMNS]
    assert not missing, f"Add these at the end of export.COLUMNS: {missing}"


def test_every_snapshot_value_has_its_columns() -> None:
    """Every value a snapshot can store has a value and a source column."""
    from custom_components.migraine_barometer.sensor import (
        AWAY_DESCRIPTIONS,
        PLACE_DESCRIPTIONS,
        _lightning_descriptions,
    )

    stored = {d.key for d in PLACE_DESCRIPTIONS if d.key != "weather_source"}
    stored |= {
        d.key.removeprefix("away_").replace("elevation_change", "elevation_change_from_home")
        for d in AWAY_DESCRIPTIONS
    }
    stored |= {
        d.key
        for d in _lightning_descriptions(
            {"lightning_count_sensor": "x", "lightning_distance_sensor": "x"}
        )
    }
    stored |= {"elevation_change_from_home", "lightning_window_hours"}
    missing = sorted(stored - VALUE_HEADERS.keys())
    assert not missing, f"Add a value header and columns for: {missing}"
    for key, header in VALUE_HEADERS.items():
        assert header in COLUMNS and f"{key} source" in COLUMNS, key
