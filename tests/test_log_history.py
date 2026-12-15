"""Tests for past entries, the calendar and CSV export.

People, medications and values are all made up.
"""

import csv
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util

from custom_components.migraine_barometer.export import media_folder

from .conftest import NOW, person, setup_place

ALEX = "person.alex"
ATTACK = "binary_sensor.alex_attack_in_progress"
JORDAN_ATTACK = "binary_sensor.jordan_attack_in_progress"
CALENDAR = "calendar.alex_attacks"
AWAY_SPOT = {"latitude": -33.4567, "longitude": 151.2345}


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


@pytest.fixture
def media(hass: HomeAssistant, tmp_path: Path) -> Path:
    folder = tmp_path / "media"
    hass.config.media_dirs = {"local": str(folder)}
    return folder


async def place(hass: HomeAssistant, **settings: Any):
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    return await setup_place(
        hass,
        people=[
            person("Alex", person_entity=ALEX, **settings),
            person("Jordan"),
        ],
    )


async def act(hass: HomeAssistant, action: str, target: str | None = ATTACK, **data):
    if target:
        data["entity_id"] = target
    return await hass.services.async_call(
        "migraine_barometer", action, data, blocking=True, return_response=True
    )


def ago(**kwargs) -> str:
    return (NOW - timedelta(**kwargs)).isoformat()


def entries(entry) -> list[dict[str, Any]]:
    return entry.runtime_data.log.entries


# --- add_entry -----------------------------------------------------------------


async def test_add_a_past_attack_stores_no_made_up_conditions(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    added = await act(
        hass,
        "add_entry",
        onset=ago(days=3),
        aura_end=ago(days=3, minutes=-30),
        medications=[{"name": "Fakeprofen", "time": ago(days=3, minutes=-10)}],
        headache_severity=5,
    )
    (stored,) = entries(entry)
    assert added == {"entry_id": stored["id"], "status": "saved"}
    assert stored["snapshot"] is None
    assert stored["snapshot_reason"] == "Added after the fact"
    assert stored["medications"][0]["name"] == "Fakeprofen"
    assert stored["fields"] == {"headache_severity": 5}
    assert hass.states.get(ATTACK).state == "off"  # saved, not open


async def test_add_within_the_hour_takes_a_snapshot(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    await act(hass, "add_entry", onset=ago(minutes=30))
    (stored,) = entries(entry)
    assert stored["snapshot"]["values"]["pressure"]["value"] is not None
    assert "snapshot_reason" not in stored


async def test_add_checks_like_logging(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    entry = await place(hass)
    for data, key in (
        ({"onset": ago(minutes=-10)}, "time_in_future"),
        ({"onset": ago(days=1), "aura_end": ago(days=2)}, "before_onset"),
        ({"onset": ago(days=1), "alcohol": True}, "group_off"),
        (  # medication more than 24 hours before the onset
            {
                "onset": ago(days=1),
                "medications": [{"name": "Fakeprofen", "time": ago(days=2, minutes=1)}],
            },
            "medication_too_early",
        ),
    ):
        with pytest.raises(ServiceValidationError) as caught:
            await act(hass, "add_entry", **data)
        assert caught.value.translation_key == key
    assert entries(entry) == []


# --- edit_entry ----------------------------------------------------------------


async def test_edit_changes_only_what_is_given(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    started = await act(hass, "start", onset=ago(hours=2))
    await act(hass, "update", headache_severity=4, notes="Made up")
    await act(hass, "save")
    before = dict(entries(entry)[0])

    frozen.tick(60)
    await act(
        hass,
        "edit_entry",
        entry_id=started["entry_id"],
        onset=ago(hours=3),
        headache_severity=7,
        clear=["notes"],
    )
    (after,) = entries(entry)
    assert after["id"] == before["id"]
    assert after["onset"] == ago(hours=3)
    assert after["fields"] == {"headache_severity": 7}
    assert after["snapshot"] == before["snapshot"]  # never retaken
    assert after["created"] == before["created"]
    assert after["updated"] > before["updated"]


async def test_a_refused_edit_changes_nothing(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass)
    started = await act(hass, "start", onset=ago(hours=2))
    await act(hass, "aura_ended", time=ago(hours=1))
    before = dict(entries(entry)[0])

    # Moving the onset after the stored aura end is refused as a whole.
    with pytest.raises(ServiceValidationError) as caught:
        await act(
            hass,
            "edit_entry",
            entry_id=started["entry_id"],
            onset=ago(minutes=30),
            headache_severity=9,
        )
    assert caught.value.translation_key == "before_onset"
    assert entries(entry)[0] == before


async def test_edit_keeps_times_after_the_onset(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    entry = await place(hass, symptom_detail=True)
    added = await act(
        hass,
        "add_entry",
        onset=ago(days=1),
        medications=[{"name": "Fakeprofen", "time": ago(days=1, minutes=-30)}],
    )
    before = dict(entries(entry)[0])
    for data, key in (
        (
            {"medications": [{"name": "Fakeprofen", "time": ago(days=2, minutes=1)}]},
            "medication_too_early",
        ),
        ({"end_time": ago(days=1, minutes=10)}, "before_onset"),
        ({"aura_end": ago(days=1, minutes=10)}, "before_onset"),
    ):
        with pytest.raises(ServiceValidationError) as caught:
            await act(hass, "edit_entry", entry_id=added["entry_id"], **data)
        assert caught.value.translation_key == key, data
    assert entries(entry)[0] == before

    # Moving the onset after the medication is fine now (within 24 hours).
    await act(hass, "edit_entry", entry_id=added["entry_id"], onset=ago(hours=1))


async def test_medication_before_the_onset(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    """Up to 24 hours before the onset is fine when logging, adding and
    editing, and the CSV shows the time as it is."""
    entry = await place(hass)
    added = await act(
        hass,
        "add_entry",
        onset=ago(days=1),
        medications=[{"name": "Fakeprofen", "time": ago(days=1, hours=1)}],
    )
    await act(
        hass,
        "edit_entry",
        entry_id=added["entry_id"],
        medications=[{"name": "Testamol", "time": ago(days=2)}],  # exactly 24 h
    )
    assert entries(entry)[0]["medications"][0]["time"] == ago(days=2)

    await act(hass, "start", onset=ago(minutes=5))
    await act(hass, "medication", name="Fakeprofen", time=ago(hours=3))
    await act(hass, "save")

    response = await act(hass, "export_csv", target=None)
    rows = list(csv.DictReader((media / response["file"]).open(encoding="utf-8-sig")))
    assert [row["medications"] for row in rows] == [
        "Testamol 2026-02-27T12:00:00+00:00",
        "Fakeprofen 2026-03-01T09:00:00+00:00",
    ]


async def test_entries_belong_to_their_person(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place(hass)
    added = await act(hass, "add_entry", onset=ago(days=1))
    for action, data in (
        ("edit_entry", {"entry_id": added["entry_id"], "headache_severity": 1}),
        ("delete_entry", {"entry_id": added["entry_id"]}),
    ):
        with pytest.raises(ServiceValidationError) as caught:
            await act(hass, action, target=JORDAN_ATTACK, **data)
        assert caught.value.translation_key == "entry_not_found"


# --- delete_entry ----------------------------------------------------------------


async def test_delete_removes_for_good(
    hass: HomeAssistant, frozen, mock_open_meteo, hass_storage
) -> None:
    entry = await place(hass)
    keep = await act(hass, "add_entry", onset=ago(days=2))
    gone = await act(hass, "add_entry", onset=ago(days=1))

    assert await act(hass, "delete_entry", entry_id=gone["entry_id"]) == {
        "entry_id": gone["entry_id"],
        "status": "deleted",
    }
    on_disk = hass_storage[f"migraine_barometer.{entry.entry_id}"]["data"]["entries"]
    assert [e["id"] for e in on_disk] == [keep["entry_id"]]
    assert hass.states.get("sensor.alex_attacks_in_last_30_days").state == "1"


# --- list_entries ----------------------------------------------------------------


async def test_list_entries(hass: HomeAssistant, frozen, mock_open_meteo) -> None:
    await place(hass)
    await act(hass, "add_entry", onset=ago(days=10), headache_severity=3)
    await act(hass, "add_entry", onset=ago(days=1))
    await act(hass, "add_entry", target=JORDAN_ATTACK, onset=ago(days=5))
    await act(hass, "start")

    everyone = (await act(hass, "list_entries", target=None))["entries"]
    assert [e["person"] for e in everyone] == ["Alex", "Jordan", "Alex", "Alex"]
    assert everyone[0]["summary"] == "Severity 3/10"
    assert everyone[-1]["status"] == "open"

    alex = (await act(hass, "list_entries"))["entries"]
    assert {e["person"] for e in alex} == {"Alex"}

    # A date range of whole local days.
    window = (
        await act(
            hass,
            "list_entries",
            target=None,
            start=(NOW - timedelta(days=6)).date().isoformat(),
            end=(NOW - timedelta(days=1)).date().isoformat(),
        )
    )["entries"]
    assert [e["person"] for e in window] == ["Jordan", "Alex"]


async def test_list_entries_status_and_limit(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place(hass)
    oldest = await act(hass, "add_entry", onset=ago(days=10))
    middle = await act(hass, "add_entry", onset=ago(days=5))
    newest = await act(hass, "add_entry", onset=ago(days=1))
    started = await act(hass, "start")

    def ids(found: dict) -> list[str]:
        return [e["entry_id"] for e in found["entries"]]

    saved = await act(hass, "list_entries", status="saved")
    assert ids(saved) == [oldest["entry_id"], middle["entry_id"], newest["entry_id"]]
    assert ids(await act(hass, "list_entries", status="open")) == [started["entry_id"]]
    # The newest two, still oldest first.
    two = await act(hass, "list_entries", status="saved", limit=2)
    assert ids(two) == [middle["entry_id"], newest["entry_id"]]
    assert len(ids(await act(hass, "list_entries", limit=50))) == 4
    # Without them, nothing changes.
    assert len(ids(await act(hass, "list_entries"))) == 4
    with pytest.raises(vol.Invalid):
        await act(hass, "list_entries", limit=0)
    with pytest.raises(vol.Invalid):
        await act(hass, "list_entries", status="deleted")


async def test_list_shows_conditions_notes_and_local_times(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place(hass)
    await hass.config.async_set_time_zone("Pacific/Auckland")  # UTC+13 in March
    await act(
        hass,
        "add_entry",
        onset=ago(days=2),
        notes="Made up",
        medications=[{"name": "Fakeprofen", "time": ago(days=2, minutes=-30)}],
    )
    await act(hass, "add_entry", onset=ago(minutes=10))

    old, recent = (await act(hass, "list_entries"))["entries"]
    assert old["onset"] == "2026-02-28T01:00:00+13:00"  # local, with the offset
    assert old["summary"] == "Medication: Fakeprofen 01:30"  # local too
    assert old["conditions"] == "not recorded: Added after the fact"
    assert old["has_notes"] is True
    assert recent["conditions"] == "recorded"
    assert recent["has_notes"] is False
    assert recent["summary"] == "No severity or medication recorded"
    assert "coordinates" not in str(old) + str(recent)


# --- Calendar ------------------------------------------------------------------


async def test_calendar_is_a_read_only_view(
    hass: HomeAssistant, frozen, mock_open_meteo
) -> None:
    await place(hass)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    await act(hass, "start", onset=ago(minutes=20))
    await act(hass, "medication", name="Fakeprofen", time=ago(minutes=10))
    await act(hass, "update", headache_severity=6)

    state = hass.states.get(CALENDAR)
    assert state.state == "on"  # an attack in progress
    # Named the Home Assistant way (has_entity_name): device name + "Attacks".
    assert state.attributes["friendly_name"] == "Alex Attacks"
    # No create, update or delete features.
    assert not state.attributes.get("supported_features")
    assert not hass.data["calendar"].get_entity(CALENDAR).supported_features
    assert state.attributes["message"] == "Migraine (severity 6/10)"
    description = state.attributes["description"]
    assert description == "Severity 6/10; Medication: Fakeprofen 11:50; In progress"
    assert "-33" not in description and "151" not in description

    await act(hass, "save")
    await act(hass, "add_entry", onset=ago(days=2))
    entity = hass.data["calendar"].get_entity(CALENDAR)
    events = await entity.async_get_events(
        hass, NOW - timedelta(days=3), NOW + timedelta(hours=1)
    )
    assert [e.summary for e in events] == ["Migraine (severity 6/10)", "Migraine"]
    # Saved but not concluded counts as still going (0.0.30); concluding
    # it ends it. The past attack was concluded as it was added (0.0.33).
    assert hass.states.get(CALENDAR).state == "on"
    await act(hass, "conclude")
    await hass.async_block_till_done()
    assert hass.states.get(CALENDAR).state == "off"


# --- CSV export ------------------------------------------------------------------


async def test_export_one_person(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    await place(hass)
    hass.states.async_set(ALEX, "not_home", AWAY_SPOT)
    await hass.async_block_till_done()
    await act(hass, "start", onset=ago(minutes=5))
    await act(hass, "medication", name="Fakeprofen")
    await act(hass, "save")
    await act(hass, "add_entry", target=JORDAN_ATTACK, onset=ago(days=1))

    with patch(
        "custom_components.migraine_barometer.download.persistent_notification.async_create"
    ) as notify:
        response = await act(hass, "export_csv")
    message = notify.call_args.args[1]
    assert "migraine_barometer/exports/migraine_2026-03-01_120000_alex.csv" in message
    assert "http" not in message and "/local" not in message  # a location, no link
    assert "add-on" not in message and "Settings > Apps" in message
    assert response == {
        "file": "migraine_barometer/exports/migraine_2026-03-01_120000_alex.csv",
        "rows": 1,
    }
    path = media / response["file"]
    rows = list(csv.DictReader(path.open(encoding="utf-8-sig")))
    (row,) = rows
    assert row["person"] == "Alex"
    assert row["travelling"] == "True"
    assert row["pressure (hPa)"] != ""
    assert row["pressure source"]
    assert row["lightning_strikes source"] == "Measured only at the place"
    assert row["medications"].startswith("Fakeprofen ")
    text = path.read_text(encoding="utf-8-sig")
    assert "latitude" not in text and "-33.46" not in text  # never coordinates


async def test_removed_persons_entries_are_kept_and_labelled(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    """Removing a person keeps their saved attacks (nothing is silently
    deleted); lists and exports for everyone show them as a removed person
    (review for 0.0.22)."""
    entry = await place(hass)
    await act(hass, "add_entry", onset=ago(days=2), headache_severity=4)
    await act(hass, "add_entry", target=JORDAN_ATTACK, onset=ago(days=1))
    alex_id = next(
        sid for sid, sub in entry.subentries.items() if sub.title == "Alex"
    )

    assert hass.config_entries.async_remove_subentry(entry, alex_id)
    await hass.async_block_till_done()

    listed = (await act(hass, "list_entries", target=None))["entries"]
    assert [e["person"] for e in listed] == ["(removed person)", "Jordan"]
    assert listed[0]["summary"] == "Severity 4/10"
    response = await act(hass, "export_csv", target=None)
    rows = list(csv.DictReader((media / response["file"]).open(encoding="utf-8-sig")))
    assert [row["person"] for row in rows] == ["(removed person)", "Jordan"]


async def test_export_columns_are_stable(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    """The documented columns, in order. New ones may only be added at the end."""
    await place(hass)
    response = await act(hass, "export_csv", target=None)
    header = (media / response["file"]).read_text(encoding="utf-8-sig").splitlines()[0]
    columns = header.split(",")
    assert response["file"].endswith("_everyone.csv")
    assert columns[:8] == [
        "entry_id",
        "person",
        "status",
        "onset",
        "aura_end",
        "medications",
        "aura_side",
        "headache_severity",
    ]
    assert "pressure_change_3h (hPa)" in columns
    assert "pm25_previous_day_average (µg/m³)" in columns or (
        "pm25_previous_day_average (μg/m³)" in columns
    )
    assert "elevation_change_from_home (m)" in columns
    assert "latitude" not in header


async def test_list_and_export_without_a_target_or_for_several(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    """No people picked means everyone; several people work too. Called
    exactly as the action form sends it: no target at all."""
    await place(hass)
    await act(hass, "add_entry", onset=ago(days=2))
    await act(hass, "add_entry", target=JORDAN_ATTACK, onset=ago(days=1))

    everyone = await hass.services.async_call(
        "migraine_barometer", "list_entries", {}, blocking=True, return_response=True
    )
    assert [e["person"] for e in everyone["entries"]] == ["Alex", "Jordan"]

    both = await act(hass, "export_csv", target=None, people=[ATTACK, JORDAN_ATTACK])
    assert both == {
        "file": "migraine_barometer/exports/migraine_2026-03-01_120000_alex_jordan.csv",
        "rows": 2,
    }
    one = await act(hass, "list_entries", target=None, people=[JORDAN_ATTACK])
    assert [e["person"] for e in one["entries"]] == ["Jordan"]

    with pytest.raises(ServiceValidationError):
        await act(hass, "list_entries", target=None, people=["sensor.home_pressure"])


async def test_exports_never_overwrite(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    await place(hass)
    first = await act(hass, "export_csv", target=None)
    second = await act(hass, "export_csv", target=None)  # same second
    frozen.tick(61)
    third = await act(hass, "export_csv", target=None)
    assert first["file"].endswith("migraine_2026-03-01_120000_everyone.csv")
    assert second["file"].endswith("migraine_2026-03-01_120000_everyone_2.csv")
    assert third["file"].endswith("migraine_2026-03-01_120101_everyone.csv")


async def test_export_button(hass: HomeAssistant, frozen, mock_open_meteo, media) -> None:
    await place(hass)
    await act(hass, "add_entry", onset=ago(days=1))
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.alex_export_to_csv"}, blocking=True
    )
    assert (media / "migraine_barometer/exports/migraine_2026-03-01_120000_alex.csv").exists()


async def test_export_is_never_under_www(hass: HomeAssistant, tmp_path: Path) -> None:
    """www is served at /local without signing in, so it's refused."""
    hass.config.config_dir = str(tmp_path)
    for media_dir in (tmp_path / "www", tmp_path / "www" / "media"):
        hass.config.media_dirs = {"local": str(media_dir)}
        with pytest.raises(HomeAssistantError) as caught:
            media_folder(hass)
        assert caught.value.translation_key == "export_in_www"
    hass.config.media_dirs = {}
    with pytest.raises(HomeAssistantError) as caught:
        media_folder(hass)
    # Translated, like every error a user can see (review for 0.0.22).
    assert caught.value.translation_key == "no_media_folder"
    hass.config.media_dirs = {"local": str(tmp_path / "media")}
    folder = media_folder(hass)
    assert (tmp_path / "www") not in folder.parents
    assert folder == (tmp_path / "media" / "migraine_barometer" / "exports").resolve()


async def test_export_file_starts_with_utf8_marker(hass, tmp_path):
    """Excel needs the byte order mark to read the units (°C, μg/m³) and
    typed notes as UTF-8; the first column name must still read cleanly."""
    from custom_components.migraine_barometer.export import (
        COLUMNS,
        async_write,
    )

    hass.config.media_dirs = {"local": str(tmp_path)}
    path = await async_write(hass, [], {}, None)
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\xef\xbb\xbf") == 1
    header = path.read_text(encoding="utf-8-sig").splitlines()[0]
    assert header.split(",")[0] == COLUMNS[0]
    assert "temperature (°C)" in header
