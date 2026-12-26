"""CSV export of logged attacks.

Files are written only under Home Assistant's media folder, in
migraine_barometer/exports/, never under www (which Home Assistant serves
to anyone at /local without signing in). File names hold only the date
and the person's name. The only web address for them is the signed,
short-lived download link for signed-in users in download.py.

Columns are stable: new ones are only ever added at the end, never
renamed or reordered (COLUMNS below). Times are local,
ISO 8601 with the UTC offset. Snapshot values are metric, with the unit
in the header. Coordinates are never exported, even for entries made
while travelling. The city, state and country are, for attacks that have
them: those started while the person's "Save the city with each attack"
was on (city.py).

Free text (TEXT_COLUMNS) that a spreadsheet would run as a formula gets a
leading apostrophe, so it opens as text. Numbers are never changed.
"""

from __future__ import annotations

import csv
from datetime import datetime
import io
import json
from pathlib import Path
from typing import Any, Final

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util, slugify

from .city import CITY_KEYS
from .const import DOMAIN
from .log import local_iso, summary
from .log_fields import FIELDS, TIME

EXPORT_FOLDER: Final = Path("migraine_barometer", "exports")
# The dashboard YAML for downloading: one file, replaced each time.
DASHBOARD_FOLDER: Final = Path("migraine_barometer", "dashboard")
DASHBOARD_FILE: Final = "migraine_barometer_dashboard.yaml"
# Entries of a person who was removed from the place are kept (deleting
# health data needs a deliberate step), and labelled with this instead of
# their name, which went with them.
REMOVED_PERSON: Final = "(removed person)"

# Every CSV column, in file order: the header row. APPEND-ONLY.
#
# People open these files in spreadsheets and scripts that find columns by
# position, so an existing column never moves, is never renamed and is
# never removed. Any new column (a new log field, a new measure's value and
# its "<key> source" column, anything) goes at the END of this list, even
# if it would read better next to similar ones. The list is written out,
# not built from the field and sensor definitions, so changing those can't
# move a column. tests/test_export_columns.py pins this exact header and
# fails if a log field or snapshot value has no column.
COLUMNS: Final = (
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
    # Concluding, Headache eased's source, and check-ins.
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
    # 0.2: sunlight over the 24 hours before the snapshot.
    "sunshine_24h (h)",
    "shortwave_radiation_24h (W/m²)",
    "sunshine_24h source",
    "shortwave_radiation_24h source",
    # 0.2: pressure where the person was, across travel.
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
    # 0.3: where the attack started, if the person saves it (city.py).
    "city",
    "state",
    "country",
)
# Header of each snapshot value's column, by its key in the stored
# snapshot: the key and the unit it's stored in (always metric). Its
# source column is "<key> source". Order here doesn't matter; COLUMNS
# decides where each goes.
VALUE_HEADERS: Final = {
    "pressure": "pressure (hPa)",
    "pressure_change_3h": "pressure_change_3h (hPa)",
    "pressure_change_6h": "pressure_change_6h (hPa)",
    "pressure_change_12h": "pressure_change_12h (hPa)",
    "pressure_change_24h": "pressure_change_24h (hPa)",
    "pressure_change_48h": "pressure_change_48h (hPa)",
    "pressure_range_24h": "pressure_range_24h (hPa)",
    "pressure_forecast_change_24h": "pressure_forecast_change_24h (hPa)",
    "surface_pressure": "surface_pressure (hPa)",
    "surface_pressure_change_24h": "surface_pressure_change_24h (hPa)",
    "temperature": "temperature (°C)",
    "temperature_change_24h": "temperature_change_24h (°C)",
    "temperature_range_24h": "temperature_range_24h (°C)",
    "humidity": "humidity (%)",
    "max_wind_gust_24h": "max_wind_gust_24h (km/h)",
    "elevation": "elevation (m)",
    "elevation_change_from_home": "elevation_change_from_home (m)",
    "pm25": "pm25 (μg/m³)",
    "pm25_previous_day_average": "pm25_previous_day_average (μg/m³)",
    "nitrogen_dioxide": "nitrogen_dioxide (μg/m³)",
    "nitrogen_dioxide_previous_day_average": "nitrogen_dioxide_previous_day_average (μg/m³)",
    "ozone": "ozone (μg/m³)",
    "ozone_previous_day_average": "ozone_previous_day_average (μg/m³)",
    "lightning_strikes": "lightning_strikes",
    "lightning_closest": "lightning_closest (km)",
    "lightning_window_hours": "lightning_window_hours (h)",
    "sunshine_24h": "sunshine_24h (h)",
    "shortwave_radiation_24h": "shortwave_radiation_24h (W/m²)",
    "pressure_where_you_are": "pressure_where_you_are (hPa)",
    "pressure_where_you_are_change_3h": "pressure_where_you_are_change_3h (hPa)",
    "pressure_where_you_are_change_6h": "pressure_where_you_are_change_6h (hPa)",
    "pressure_where_you_are_change_12h": "pressure_where_you_are_change_12h (hPa)",
    "pressure_where_you_are_change_24h": "pressure_where_you_are_change_24h (hPa)",
    "pressure_where_you_are_change_48h": "pressure_where_you_are_change_48h (hPa)",
}


# The columns that can hold text someone typed, here or elsewhere in Home
# Assistant (a zone's or a sensor's name), or a name
# from the phone (the city). Everything else is an ID, a
# time, a number, yes/no, a choice from a fixed list or JSON.
# tests/test_bug_hunt_fixes.py fails if a new column is on neither side.
TEXT_COLUMNS: Final = frozenset(
    {
        "person",
        "medications",
        "notes",
        "summary",
        "snapshot_reason",
        "location",
        *CITY_KEYS,
        *(f"{key} source" for key in VALUE_HEADERS),
    }
)
# A cell starting with one of these is run as a formula by Excel, Google
# Sheets or LibreOffice; the last four are their full-width forms.
FORMULA_STARTS: Final = ("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")
# These on their own can also start a new cell or a formula.
CONTROL_STARTS: Final = ("\t", "\r", "\n")
# Invisible characters str.lstrip() doesn't count as spaces.
INVISIBLE: Final = "\ufeff\u200b"


def media_folder(hass: HomeAssistant, subfolder: Path = EXPORT_FOLDER) -> Path:
    """The export (or dashboard) folder inside Home Assistant's media folder.

    Refuses anything inside the config folder's www, which is served
    without signing in.
    """
    media_dirs = hass.config.media_dirs
    base = media_dirs.get("local") or next(iter(media_dirs.values()), None)
    if base is None:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_media_folder")
    folder = (Path(base) / subfolder).resolve()
    www = Path(hass.config.path("www")).resolve()
    if folder == www or www in folder.parents:
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="export_in_www")
    return folder


def _local(value: str | None) -> str:
    return local_iso(value) or ""


def safe_text(text: str) -> str:
    """Text that can't start a formula: with a leading apostrophe, which
    makes a spreadsheet treat the cell as text, if it could."""
    start = text
    while (stripped := start.lstrip().lstrip(INVISIBLE)) != start:
        start = stripped
    if text.startswith(CONTROL_STARTS) or start.startswith(FORMULA_STARTS):
        return f"'{text}"
    return text


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return "; ".join(str(item) for item in value)
    return str(value)


def _row(entry: dict[str, Any], names: dict[str, str]) -> list[str]:
    """One entry's cells, looked up by column name, so the order comes only
    from COLUMNS."""
    snap = entry.get("snapshot") or {}
    snap_values = snap.get("values", {})
    cells: dict[str, str] = {
        "entry_id": entry["id"],
        "person": names.get(entry["person"], REMOVED_PERSON),
        "status": entry["status"],
        "onset": _local(entry["onset"]),
        "aura_end": _local(entry.get("aura_end")),
        "medications": "; ".join(
            # Each name, not just the first: "; " separates the columns
            # for spreadsheets in many countries.
            f"{safe_text(item['name'])} {_local(item['time'])}"
            for item in entry["medications"]
        ),
        "created": _local(entry["created"]),
        "updated": _local(entry["updated"]),
        "summary": summary(entry),
        "snapshot_taken_at": _local(snap.get("taken_at")),
        "snapshot_late": _cell(snap.get("late")),
        "snapshot_minutes_after_onset": _cell(snap.get("minutes_after_onset")),
        "snapshot_reason": entry.get("snapshot_reason", ""),
        "location": _cell(snap.get("location")),
        "location_assumed": _cell(snap.get("location_assumed")),
        "travelling": _cell(snap.get("travelling")),
        "distance_km": _cell(snap.get("distance_km")),
        **{key: _cell(snap.get(key)) for key in CITY_KEYS},
    }
    for field in FIELDS:
        value = entry["fields"].get(field.key)
        cells[field.key] = _local(value) if field.validator == TIME else _cell(value)
    for key, column in VALUE_HEADERS.items():
        value = snap_values.get(key, {})
        cells[column] = _cell(value.get("value"))
        cells[f"{key} source"] = _cell(value.get("source") or value.get("reason"))
    cells.update(_checkin_cells(entry))
    return [
        safe_text(cells[column]) if column in TEXT_COLUMNS else cells[column]
        for column in COLUMNS
    ]


def _last_of(entry: dict[str, Any], kind: str) -> dict[str, Any]:
    found = [item for item in entry.get("checkins", []) if item["kind"] == kind]
    return max(found, key=lambda item: item["time"]) if found else {}


def _checkin_cells(entry: dict[str, Any]) -> dict[str, str]:
    """The 2-hour check-in, the last after-dose one, the next-day one, and
    every check-in as compact JSON (local times)."""
    two_hour = _last_of(entry, "two_hour")
    after_dose = _last_of(entry, "after_dose")
    next_day = _last_of(entry, "next_day")
    checkins = entry.get("checkins", [])
    return {
        "concluded_at": _local(entry.get("concluded_at")),
        "concluded_by": _cell(entry.get("concluded_by")),
        "end_time_source": _cell(entry.get("end_time_source")),
        "pain_2h": _cell(two_hour.get("pain")),
        "function_2h": _cell(two_hour.get("function")),
        "pain_after_dose": _cell(after_dose.get("pain")),
        "function_after_dose": _cell(after_dose.get("function")),
        "back_to_normal_next_day": _cell(next_day.get("back_to_normal")),
        "checkins_count": str(len(checkins)),
        "checkins": json.dumps(
            [{**item, "time": _local(item["time"])} for item in checkins],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if checkins
        else "",
    }


def to_csv(entries: list[dict[str, Any]], names: dict[str, str]) -> str:
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(COLUMNS)
    for entry in entries:
        writer.writerow(_row(entry, names))
    return out.getvalue()


def file_name(when: datetime, person_names: list[str] | None) -> str:
    """Only the local date and time (so exports never overwrite each other)
    and the people's names, or "everyone"."""
    who = "_".join(slugify(name) for name in person_names) if person_names else "everyone"
    return f"migraine_{when.strftime('%Y-%m-%d_%H%M%S')}_{who}.csv"


async def async_write(
    hass: HomeAssistant,
    entries: list[dict[str, Any]],
    names: dict[str, str],
    person_names: list[str] | None,
) -> Path:
    """Write the CSV and return its path."""
    folder = media_folder(hass)
    name = file_name(dt_util.now(), person_names)
    text = to_csv(entries, names)

    def write() -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        # "x" (create only): never overwrite an earlier export, even two in
        # the same second.
        for number in range(1, 100):
            path = folder / (name if number == 1 else name.replace(".csv", f"_{number}.csv"))
            try:
                # utf-8-sig starts the file with a byte order mark, so
                # Excel reads it as UTF-8 (°C, μg/m³ and typed notes).
                with path.open("x", encoding="utf-8-sig", newline="") as file:
                    file.write(text)
            except FileExistsError:
                continue
            return path
        raise HomeAssistantError(translation_domain=DOMAIN, translation_key="too_many_exports")

    return await hass.async_add_executor_job(write)


async def async_write_dashboard(hass: HomeAssistant, text: str) -> Path:
    """Save the dashboard YAML for downloading, replacing the last one.

    It holds only the layout, entity IDs and people's names, never health
    data, so replacing it is fine.
    """
    folder = media_folder(hass, DASHBOARD_FOLDER)

    def write() -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / DASHBOARD_FILE
        path.write_text(text, encoding="utf-8")
        return path

    return await hass.async_add_executor_job(write)
