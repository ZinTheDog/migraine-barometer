"""Tests for the signed CSV download link.

The export is asked for over the websocket, as the app does it, so the
link is signed for that signed-in user. Then the link is tried signed out,
tampered with, expired, and for files outside the exports folder. A
refused link without a sign-in header gets 403 (not 401), so it isn't
counted as a failed login by the IP ban. All names and values are made up.
"""

from datetime import timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from yarl import URL

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import NOW, person, setup_place

ALEX = "person.alex"
NOTIFY = "custom_components.migraine_barometer.download.persistent_notification.async_create"
PREFIX = "/api/migraine_barometer/exports/"


@pytest.fixture
def frozen(freezer):
    freezer.move_to(NOW)
    return freezer


@pytest.fixture
def media(hass: HomeAssistant, tmp_path: Path) -> Path:
    folder = tmp_path / "media"
    hass.config.media_dirs = {"local": str(folder)}
    return folder


async def place(hass: HomeAssistant):
    # Always loaded in a real Home Assistant.
    assert await async_setup_component(hass, "persistent_notification", {})
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set(ALEX, "home")
    return await setup_place(hass, people=[person("Alex", person_entity=ALEX)])


async def ws_call(hass, hass_ws_client, domain: str, service: str, data=None) -> Any:
    """Call an action as the signed-in admin user, like the app does."""
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "call_service",
            "domain": domain,
            "service": service,
            "service_data": data or {},
            "return_response": domain == "migraine_barometer",
        }
    )
    message = await client.receive_json()
    await client.close()
    assert message["success"], message
    return message["result"].get("response")


async def signed_export(hass, hass_ws_client) -> tuple[str, str]:
    """Export as a signed-in user; return the link and the notification."""
    with patch(NOTIFY) as notify:
        response = await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    return response["url"], notify.call_args.args[1]


async def test_signed_in_user_gets_a_working_link(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client, hass_client_no_auth
) -> None:
    await place(hass)
    link, message = await signed_export(hass, hass_ws_client)

    assert link.startswith(PREFIX + "migraine_2026-03-01_120000_everyone.csv?authSig=")
    # A real link the app opens itself (not as one of its pages), with no
    # long-lived token in it.
    assert f'<a href="{link}" target="_blank">Download</a>' in message
    assert "Your file is ready. Tap **<a href=" in message
    assert "</a>** (works until 12:05)." in message

    client = await hass_client_no_auth()  # a browser: no sign-in header
    response = await client.get(link)
    assert response.status == HTTPStatus.OK
    assert response.headers["Content-Disposition"].startswith("attachment;")
    assert response.headers["Cache-Control"] == "no-store"
    # The download keeps the UTF-8 marker that Excel needs.
    assert (await response.text()).startswith("\ufeffentry_id,person,status,onset")


async def test_export_button_link(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    await place(hass)
    with patch(NOTIFY) as notify:
        await ws_call(
            hass,
            hass_ws_client,
            "button",
            "press",
            {"entity_id": "button.alex_export_to_csv"},
        )
    assert f'href="{PREFIX}migraine_2026-03-01_120000_alex.csv?authSig=' in (
        notify.call_args.args[1]
    )


async def test_refused_signed_out_tampered_or_expired(
    hass: HomeAssistant,
    frozen,
    mock_open_meteo,
    media,
    hass_ws_client,
    hass_client_no_auth,
    hass_admin_user,
) -> None:
    await place(hass)
    link, _ = await signed_export(hass, hass_ws_client)
    url = URL(link)
    client = await hass_client_no_auth()

    # Signed out: no signature at all. 403 with a page saying what to do.
    response = await client.get(url.path)
    assert response.status == HTTPStatus.FORBIDDEN
    assert "press Export to CSV again" in await response.text()
    # Tampered signature.
    signature = url.query["authSig"]
    bad = url.with_query(authSig=signature[:-2] + ("AA" if signature[-2:] != "AA" else "BB"))
    assert (await client.get(str(bad))).status == HTTPStatus.FORBIDDEN
    # The signature is for one file only.
    other = URL(PREFIX + "migraine_2026-03-01_120000_alex.csv").with_query(authSig=signature)
    assert (await client.get(str(other))).status == HTTPStatus.FORBIDDEN

    # Expired after five minutes.
    assert (await client.get(link)).status == HTTPStatus.OK
    frozen.tick(timedelta(minutes=5, seconds=1))
    assert (await client.get(link)).status == HTTPStatus.FORBIDDEN

    # A sign-in header that fails is a real failed login: 401, as everywhere.
    response = await client.get(link, headers={"Authorization": "Bearer made-up"})
    assert response.status == HTTPStatus.UNAUTHORIZED


async def test_link_dies_when_the_user_is_signed_out(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client, hass_client_no_auth,
    hass_access_token,
) -> None:
    await place(hass)
    link, _ = await signed_export(hass, hass_ws_client)
    token = hass.auth.async_validate_access_token(hass_access_token)
    hass.auth.async_remove_refresh_token(token)
    client = await hass_client_no_auth()
    assert (await client.get(link)).status == HTTPStatus.FORBIDDEN


async def test_only_csvs_in_the_exports_folder(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_client
) -> None:
    """Even signed in, nothing but an export file is served."""
    await place(hass)
    exports = media / "migraine_barometer" / "exports"
    exports.mkdir(parents=True)
    (exports / "migraine_ok.csv").write_text("made,up\n", encoding="utf-8")
    (exports / "notes.txt").write_text("made up\n", encoding="utf-8")
    (media / "migraine_outside.csv").write_text("made,up\n", encoding="utf-8")
    (exports / "migraine_dir.csv").mkdir()

    client = await hass_client()  # signed in as the admin user
    assert (await client.get(PREFIX + "migraine_ok.csv")).status == HTTPStatus.OK
    for name in (
        "notes.txt",
        "migraine_missing.csv",
        "migraine_dir.csv",
        "..%2Fmigraine_outside.csv",
        "%2E%2E%2F%2E%2E%2Fmigraine_outside.csv",
        "..%5Cmigraine_outside.csv",
    ):
        response = await client.get(PREFIX + name)
        # Home Assistant's own security filter already refuses encoded
        # "../" (400); anything else is "not found".
        assert response.status in (HTTPStatus.BAD_REQUEST, HTTPStatus.NOT_FOUND), name
    # A path with real slashes doesn't even reach the view.
    response = await client.get(PREFIX + "../../migraine_outside.csv")
    assert response.status == HTTPStatus.NOT_FOUND


async def test_no_link_without_a_signed_in_user(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    """An automation's export has no link: nobody signed in asked for it."""
    await place(hass)
    with patch(NOTIFY) as notify:
        response = await hass.services.async_call(
            "migraine_barometer", "export_csv", {}, blocking=True, return_response=True
        )
    assert "url" not in response
    assert "authSig" not in notify.call_args.args[1]


async def notifications(hass, hass_ws_client) -> dict[str, str]:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "persistent_notification/get"})
    message = await client.receive_json()
    await client.close()
    return {n["notification_id"]: n["message"] for n in message["result"]}


async def test_notification_drops_the_link_when_it_expires(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    await place(hass)
    await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    shown = await notifications(hass, hass_ws_client)
    assert "authSig" in shown["migraine_barometer_export"]

    frozen.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    shown = await notifications(hass, hass_ws_client)
    message = shown["migraine_barometer_export"]
    assert "authSig" not in message and "href" not in message
    assert "Link expired — press Export to CSV again." in message


async def test_dismissed_notification_stays_dismissed(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    await place(hass)
    await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    await hass.services.async_call(
        "persistent_notification",
        "dismiss",
        {"notification_id": "migraine_barometer_export"},
        blocking=True,
    )
    frozen.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert "migraine_barometer_export" not in await notifications(hass, hass_ws_client)


async def test_a_newer_export_keeps_its_own_link(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    """The first export's expiry doesn't remove the second export's link."""
    await place(hass)
    await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    frozen.tick(timedelta(minutes=3))
    await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    frozen.tick(timedelta(minutes=3))  # the first link has expired by now
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert "authSig" in (await notifications(hass, hass_ws_client))[
        "migraine_barometer_export"
    ]


async def test_last_export_shows_the_link_but_never_records_it(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    """The History card reads Last export: file, rows and the link while it
    works. The link is never written to the recorder, and is dropped at
    expiry."""
    await place(hass)
    assert hass.states.get("sensor.alex_last_export").state == "unknown"
    await ws_call(
        hass, hass_ws_client, "button", "press", {"entity_id": "button.alex_export_to_csv"}
    )
    last = hass.states.get("sensor.alex_last_export")
    assert last.state == "2026-03-01T12:00:00+00:00"
    assert last.attributes["file"].endswith("migraine_2026-03-01_120000_alex.csv")
    assert last.attributes["rows"] == 0
    assert last.attributes["url"].startswith(PREFIX + "migraine_2026-03-01_120000_alex.csv?authSig=")
    assert last.attributes["link_expires"] == "2026-03-01T12:05:00+00:00"
    assert "url" in last.state_info["unrecorded_attributes"]
    assert "file" not in last.state_info["unrecorded_attributes"]

    frozen.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    last = hass.states.get("sensor.alex_last_export")
    assert last.attributes["url"] is None
    assert last.attributes["file"].endswith("_alex.csv")  # "Link expired"


async def test_no_link_on_last_export_for_an_automation(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    await place(hass)
    await hass.services.async_call(
        "button", "press", {"entity_id": "button.alex_export_to_csv"}, blocking=True
    )
    attributes = hass.states.get("sensor.alex_last_export").attributes
    assert attributes["url"] is None and attributes["link_expires"] is None
    # Download ready was removed in 0.0.28 (the card reads Last export).
    assert hass.states.get("binary_sensor.alex_download_ready") is None


DASHBOARD_PREFIX = "/api/migraine_barometer/dashboard/"


async def test_dashboard_download_link(
    hass: HomeAssistant,
    frozen,
    mock_open_meteo,
    media,
    hass_ws_client,
    hass_client_no_auth,
) -> None:
    """0.0.23: Get dashboard gives a signed 5-minute link to the YAML as a
    file, saved in the media folder (never www), for the signed-in user."""
    await place(hass)
    response = await ws_call(hass, hass_ws_client, "migraine_barometer", "get_dashboard")
    link = response["url"]
    assert link.startswith(DASHBOARD_PREFIX + "migraine_barometer_dashboard.yaml?authSig=")
    assert response["file"] == "migraine_barometer/dashboard/migraine_barometer_dashboard.yaml"
    assert (media / response["file"]).read_text(encoding="utf-8") == response["yaml"]

    shown = await notifications(hass, hass_ws_client)
    message = shown["migraine_barometer_dashboard"]
    assert f'<a href="{link}" target="_blank">Download</a>' in message
    assert "(works until 12:05)" in message
    assert "easiest on a computer" in message
    assert "```yaml\n" in message  # the box is still there

    client = await hass_client_no_auth()
    answer = await client.get(link)
    assert answer.status == HTTPStatus.OK
    assert answer.headers["Content-Disposition"] == (
        'attachment; filename="migraine_barometer_dashboard.yaml"'
    )
    assert answer.headers["Cache-Control"] == "no-store"
    assert await answer.text() == response["yaml"]

    # Unsigned, tampered or for another name: refused without a 401.
    assert (await client.get(URL(link).path)).status == HTTPStatus.FORBIDDEN
    tampered = link[:-3] + ("aaa" if not link.endswith("aaa") else "bbb")
    gone = await client.get(tampered)
    assert gone.status == HTTPStatus.FORBIDDEN
    assert "press Get dashboard again" in await gone.text()

    # After 5 minutes the link is dead and the notification drops it.
    frozen.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert (await client.get(link)).status == HTTPStatus.FORBIDDEN
    message = (await notifications(hass, hass_ws_client))["migraine_barometer_dashboard"]
    before_box = message.split("```yaml")[0]
    assert "authSig" not in before_box and "href" not in before_box
    assert "Download link expired — press Get dashboard again" in message
    assert "```yaml\n" in message


async def test_dashboard_view_serves_only_its_file(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_client
) -> None:
    await place(hass)
    await hass.services.async_call(
        "migraine_barometer", "get_dashboard", {}, blocking=True, return_response=True
    )
    (media / "migraine_barometer" / "dashboard" / "other.yaml").write_text("x")
    client = await hass_client()  # signed in as the admin user
    ok = await client.get(DASHBOARD_PREFIX + "migraine_barometer_dashboard.yaml")
    assert ok.status == HTTPStatus.OK
    for name in ("other.yaml", "secrets.yaml", "..%2Fexports"):
        # ".." is refused by Home Assistant's own filter (400) before the view.
        status = (await client.get(DASHBOARD_PREFIX + name)).status
        assert status in (HTTPStatus.NOT_FOUND, HTTPStatus.BAD_REQUEST)


async def test_dashboard_from_an_automation_has_no_link(
    hass: HomeAssistant, frozen, mock_open_meteo, media
) -> None:
    await place(hass)
    response = await hass.services.async_call(
        "migraine_barometer", "get_dashboard", {}, blocking=True, return_response=True
    )
    assert "url" not in response


async def test_reload_keeps_a_live_export_until_it_expires(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client, hass_storage
) -> None:
    """0.0.24: saving Configure reloads the place. A link that still works
    keeps showing on Last export until it expires, and
    then shows as expired, as without a reload. The link is never stored."""
    import json

    entry = await place(hass)
    last = "sensor.alex_last_export"
    await ws_call(
        hass, hass_ws_client, "button", "press", {"entity_id": "button.alex_export_to_csv"}
    )
    link = hass.states.get(last).attributes["url"]
    assert link

    frozen.tick(timedelta(minutes=2))
    async_fire_time_changed(hass, dt_util.utcnow())
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(last).state == "2026-03-01T12:00:00+00:00"
    assert hass.states.get(last).attributes["url"] == link

    frozen.tick(timedelta(minutes=3, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    attributes = hass.states.get(last).attributes
    assert attributes["url"] is None
    assert attributes["file"].endswith("_alex.csv")  # the card says "Link expired"

    # Nothing written by Home Assistant's storage helper holds the link.
    assert "authSig" not in json.dumps(hass_storage, default=str)


async def test_restart_shows_nothing_stale(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client, hass_storage
) -> None:
    """A restart clears memory, and nothing restores the export: Last export
    is unknown, never an old link."""
    import json

    from homeassistant.helpers import restore_state

    from custom_components.migraine_barometer.controls import DATA_LAST_EXPORTS
    from custom_components.migraine_barometer.sensor import LastExportSensor

    assert not issubclass(LastExportSensor, restore_state.RestoreEntity)
    entry = await place(hass)
    await ws_call(
        hass, hass_ws_client, "button", "press", {"entity_id": "button.alex_export_to_csv"}
    )
    await restore_state.async_get(hass).async_dump_states()
    assert "authSig" not in json.dumps(hass_storage, default=str)

    # What a restart does to memory, then setting the place up again.
    assert await hass.config_entries.async_unload(entry.entry_id)
    hass.data.pop(DATA_LAST_EXPORTS)
    frozen.tick(timedelta(minutes=6))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get("sensor.alex_last_export")
    assert state.state == "unknown" and state.attributes["url"] is None


async def test_export_action_for_one_person_shows_on_last_export(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client, hass_storage
) -> None:
    """0.0.27: the card exports with the action. For a signed-in user and
    exactly one person, Last export and its expiry timer
    behave as after the button. The link is still never stored or recorded."""
    import json

    from homeassistant.helpers import restore_state

    await place(hass)
    last = "sensor.alex_last_export"
    response = await ws_call(
        hass, hass_ws_client, "migraine_barometer", "export_csv",
        {"people": ["binary_sensor.alex_attack_in_progress"]},
    )
    state = hass.states.get(last)
    assert state.state == "2026-03-01T12:00:00+00:00"
    assert state.attributes["url"] == response["url"]
    assert state.attributes["link_expires"] == "2026-03-01T12:05:00+00:00"
    assert "url" in state.state_info["unrecorded_attributes"]
    await restore_state.async_get(hass).async_dump_states()
    assert "authSig" not in json.dumps(hass_storage, default=str)

    frozen.tick(timedelta(minutes=5, seconds=1))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert hass.states.get(last).attributes["url"] is None


async def test_export_action_for_everyone_or_an_automation_changes_no_last_export(
    hass: HomeAssistant, frozen, mock_open_meteo, media, hass_ws_client
) -> None:
    """A file of everyone isn't one person's export; an automation (no
    signed-in user) gets no link and changes nothing either."""
    await place(hass)
    last = "sensor.alex_last_export"
    everyone = await ws_call(hass, hass_ws_client, "migraine_barometer", "export_csv")
    assert "url" in everyone
    assert hass.states.get(last).state == "unknown"

    with patch(NOTIFY):
        response = await hass.services.async_call(
            "migraine_barometer", "export_csv",
            {"people": ["binary_sensor.alex_attack_in_progress"]},
            blocking=True, return_response=True,
        )
    assert "url" not in response
    assert hass.states.get(last).state == "unknown"
