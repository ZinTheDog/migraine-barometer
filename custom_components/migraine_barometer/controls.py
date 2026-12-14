"""What a person's device acts on: the "I'm having a migraine" button and
the last CSV export.

Until 0.0.28 this also held the built-in dashboard's drafts (medication
picker, past-entry picker, times, severity and notes) for its select,
number, text and date-time entities. The log card (migraine-barometer-log-card)
calls the actions directly, so those entities were removed; storage is
the only copy of an entry.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN
from .log import AttackLog

# Each person's last export, by sub-entry ID. Kept in hass.data, outside
# the config entry, so it survives a reload (saving Configure, adding a
# person) while its link still works (0.0.24). It's memory only: the
# signed link is never written to storage, the recorder or Home
# Assistant's restore-state file, so after a restart it's gone.
DATA_LAST_EXPORTS: HassKey[dict[str, dict[str, Any]]] = HassKey(
    f"{DOMAIN}_last_exports"
)


def last_exports(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """The shared, in-memory record of each person's last export."""
    return hass.data.setdefault(DATA_LAST_EXPORTS, {})


class PersonControls:
    """One person's Start button and Last export."""

    def __init__(
        self,
        log: AttackLog,
        subentry: ConfigSubentry,
        take_snapshot: Callable[[datetime], dict[str, Any]],
        exports: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        self.log = log
        self._exports = exports if exports is not None else {}
        self._take_snapshot = take_snapshot
        self.person = subentry.subentry_id
        self.title = subentry.title

    @property
    def last_export(self) -> dict[str, Any] | None:
        """The person's last CSV export (in memory only)."""
        return self._exports.get(self.person)

    @last_export.setter
    def last_export(self, value: dict[str, Any] | None) -> None:
        if value is None:
            self._exports.pop(self.person, None)
        else:
            self._exports[self.person] = value

    def link_seconds_left(self) -> float | None:
        """Seconds until the last export's link expires, if it still works."""
        export = self.last_export or {}
        expires = export.get("link_expires")
        if not (export.get("url") and expires):
            return None
        left = (dt_util.parse_datetime(expires) - dt_util.utcnow()).total_seconds()
        return left if left > 0 else None

    def download_link(self) -> str | None:
        """The last export's download link while it still works."""
        export = self.last_export or {}
        expires = export.get("link_expires")
        if export.get("url") and expires and dt_util.utcnow() < dt_util.parse_datetime(expires):
            return export["url"]
        return None

    async def async_start(self) -> None:
        """Open an entry now, with the conditions snapshot."""
        now = dt_util.utcnow()
        await self.log.async_start(self.person, now, self._take_snapshot(now))
