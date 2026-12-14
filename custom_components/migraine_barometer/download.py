"""Download links for CSV exports and the dashboard YAML, for signed-in
users only.

Uses only Home Assistant's own authenticated web mechanisms:

- The download address is a `HomeAssistantView` that serves a file only
  when Home Assistant's own auth middleware has accepted the request (a
  valid sign-in or signature). It checks this itself, as core's brands
  views do: a failed sign-in header gets 401 (counted by the IP ban like
  any wrong login), while a link with an expired, tampered or wrong-file
  signature gets 403 and a short page saying to export again. So tapping
  an old link from a notification can't get a phone's address banned.
- The link handed out is signed with `async_sign_path`, the same short-lived
  signature Home Assistant uses for media and camera links. It's tied to
  the signed-in user who asked for the export, covers only that one file,
  and stops working after LINK_LIFETIME. No long-lived token is ever put in
  a link, and nothing is placed in the public www folder.
- Only CSV files directly inside the exports folder are served, by exact
  file name; anything else (other folders, "..", other file types) is
  "not found". The dashboard address serves only
  migraine_barometer_dashboard.yaml from its own folder in the media
  folder (0.0.23).
- When the link expires, the notification is replaced by one without the
  link (unless it was dismissed or a newer one replaced it).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http import HTTPStatus
from pathlib import Path
import re
from typing import Final

from aiohttp import hdrs, web

from homeassistant.components import persistent_notification
from homeassistant.components.http import (
    KEY_AUTHENTICATED,
    KEY_HASS,
    HomeAssistantView,
)
from homeassistant.components.http.auth import async_sign_path
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util.hass_dict import HassKey

from . import export
from .const import DOMAIN

LINK_LIFETIME: Final = timedelta(minutes=5)
URL_PREFIX: Final = "/api/migraine_barometer/exports"
# The names export.file_name makes: letters, digits, "_" and "-" only.
SAFE_NAME: Final = re.compile(r"migraine_[A-Za-z0-9_-]+\.csv")
DASHBOARD_URL_PREFIX: Final = "/api/migraine_barometer/dashboard"
NOTIFICATION_ID: Final = f"{DOMAIN}_export"
DASHBOARD_NOTIFICATION_ID: Final = f"{DOMAIN}_dashboard"
TITLE: Final = "Migraine Barometer export"


def _link_gone_page(button: str) -> str:
    return (
        "<!doctype html><meta charset=utf-8>"
        '<meta name=viewport content="width=device-width, initial-scale=1">'
        "<title>Link expired</title>"
        "<p style=\"font: 18px/1.4 sans-serif; margin: 2em\">"
        "This download link has expired or isn't valid. Go back to Home "
        f"Assistant and press {button} again for a new link.</p>"
    )


LINK_GONE_PAGE: Final = _link_gone_page("Export to CSV")
DASHBOARD_LINK_GONE_PAGE: Final = _link_gone_page("Get dashboard")


@dataclass
class _Notice:
    """The export notification currently showing, if any."""

    generation: int = 0
    showing: bool = False
    cancel_expiry: CALLBACK_TYPE | None = None
    # Other things to do when a link expires (see async_at_expiry).
    timers: set[CALLBACK_TYPE] = field(default_factory=set)


# One per notification that can carry a link: the export's and the dashboard's.
DATA_NOTICE: HassKey[_Notice] = HassKey(f"{DOMAIN}_export_notice")
DATA_DASHBOARD_NOTICE: HassKey[_Notice] = HassKey(f"{DOMAIN}_dashboard_notice")
_NOTICES: Final = {
    NOTIFICATION_ID: DATA_NOTICE,
    DASHBOARD_NOTIFICATION_ID: DATA_DASHBOARD_NOTICE,
}


@callback
def async_setup_download(hass: HomeAssistant) -> None:
    """Register the download addresses and follow the notifications."""
    hass.http.register_view(ExportDownloadView())
    hass.http.register_view(DashboardDownloadView())
    notices = {
        notification_id: hass.data.setdefault(key, _Notice())
        for notification_id, key in _NOTICES.items()
    }

    @callback
    def _updated(
        update_type: persistent_notification.UpdateType,
        notifications: dict[str, persistent_notification.Notification],
    ) -> None:
        if update_type != persistent_notification.UpdateType.REMOVED:
            return
        for notification_id, notice in notices.items():
            if notification_id in notifications:
                notice.showing = False  # dismissed: don't bring it back

    persistent_notification.async_register_callback(hass, _updated)

    @callback
    def _stop(_event: Event) -> None:
        for notice in notices.values():
            if notice.cancel_expiry:
                notice.cancel_expiry()
            for cancel in list(notice.timers):
                cancel()
            notice.timers.clear()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)


@callback
def async_notify(
    hass: HomeAssistant,
    message: str,
    expired_message: str | None,
    *,
    notification_id: str = NOTIFICATION_ID,
    title: str = TITLE,
) -> None:
    """Show a notification. With expired_message, it's replaced by that
    when the link expires (if it's still the one showing)."""
    notice = hass.data[_NOTICES[notification_id]]
    if notice.cancel_expiry:
        notice.cancel_expiry()
        notice.cancel_expiry = None
    notice.generation += 1
    persistent_notification.async_create(
        hass, message, title=title, notification_id=notification_id
    )
    notice.showing = True
    if expired_message is None:
        return
    generation = notice.generation

    @callback
    def _expire(_now: datetime) -> None:
        notice.cancel_expiry = None
        if notice.showing and notice.generation == generation:
            persistent_notification.async_create(
                hass, expired_message, title=title, notification_id=notification_id
            )

    notice.cancel_expiry = async_call_later(hass, LINK_LIFETIME, _expire)


@callback
def async_at_expiry(hass: HomeAssistant, action: Callable[[], None]) -> None:
    """Run action when a link made now expires (not if Home Assistant stops first)."""
    notice = hass.data[DATA_NOTICE]

    @callback
    def _run(_now: datetime) -> None:
        notice.timers.discard(cancel)
        action()

    cancel = async_call_later(hass, LINK_LIFETIME, _run)
    notice.timers.add(cancel)


def signed_link(hass: HomeAssistant, path: Path) -> str:
    """A link to one export file that works for LINK_LIFETIME.

    Call it while handling a signed-in user's request (an action or a
    button press from the app): the signature is tied to that user's
    sign-in, so it stops working if they're signed out or removed.
    """
    return async_sign_path(hass, f"{URL_PREFIX}/{path.name}", LINK_LIFETIME)


def signed_dashboard_link(hass: HomeAssistant) -> str:
    """A link to the dashboard YAML that works for LINK_LIFETIME (same rules)."""
    return async_sign_path(
        hass, f"{DASHBOARD_URL_PREFIX}/{export.DASHBOARD_FILE}", LINK_LIFETIME
    )


def _dashboard_file(hass: HomeAssistant, name: str) -> Path | None:
    """The dashboard YAML, only by its exact name, or None."""
    if name != export.DASHBOARD_FILE:
        return None
    folder = export.media_folder(hass, export.DASHBOARD_FOLDER)
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file():
        return None
    return path


def _refused(request: web.Request, page: str) -> web.Response:
    """401 for a failed sign-in header (the IP ban counts it); otherwise a
    403 page saying the link expired."""
    if hdrs.AUTHORIZATION in request.headers:
        raise web.HTTPUnauthorized
    return web.Response(
        status=HTTPStatus.FORBIDDEN,
        text=page,
        content_type="text/html",
        headers={hdrs.CACHE_CONTROL: "no-store"},
    )


def _export_file(hass: HomeAssistant, name: str) -> Path | None:
    """The export file with this exact name, or None."""
    if not SAFE_NAME.fullmatch(name):
        return None
    folder = export.media_folder(hass)
    path = (folder / name).resolve()
    if path.parent != folder or not path.is_file():
        return None
    return path


class ExportDownloadView(HomeAssistantView):
    """Serves one export file to a signed-in user."""

    url = URL_PREFIX + "/{name}"
    name = "api:migraine_barometer:export"
    # Checked below instead, so an expired link isn't counted as a wrong
    # login (the same approach as core's brands views).
    requires_auth = False

    async def get(self, request: web.Request, name: str) -> web.StreamResponse:
        if not request[KEY_AUTHENTICATED]:
            return _refused(request, LINK_GONE_PAGE)
        hass = request.app[KEY_HASS]
        path = await hass.async_add_executor_job(_export_file, hass, name)
        if path is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(
            path,
            headers={
                hdrs.CONTENT_TYPE: "text/csv; charset=utf-8",
                hdrs.CONTENT_DISPOSITION: f'attachment; filename="{path.name}"',
                hdrs.CACHE_CONTROL: "no-store",
            },
        )


class DashboardDownloadView(HomeAssistantView):
    """Serves the dashboard YAML to a signed-in user (0.0.23)."""

    url = DASHBOARD_URL_PREFIX + "/{name}"
    name = "api:migraine_barometer:dashboard"
    requires_auth = False  # checked below, as for exports

    async def get(self, request: web.Request, name: str) -> web.StreamResponse:
        if not request[KEY_AUTHENTICATED]:
            return _refused(request, DASHBOARD_LINK_GONE_PAGE)
        hass = request.app[KEY_HASS]
        path = await hass.async_add_executor_job(_dashboard_file, hass, name)
        if path is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(
            path,
            headers={
                hdrs.CONTENT_TYPE: "text/yaml; charset=utf-8",
                hdrs.CONTENT_DISPOSITION: f'attachment; filename="{path.name}"',
                hdrs.CACHE_CONTROL: "no-store",
            },
        )
