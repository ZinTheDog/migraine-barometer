"""What a person's device acts on: the "I'm having a migraine" button and
the last CSV export.

The log card (migraine-barometer-log-card) calls the actions directly, so
nothing here holds an entry: storage is the only copy.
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

# Each person's last export (when, file and rows), by sub-entry ID. Kept in
# hass.data, outside the config entry, so it survives a reload (saving
# Configure, adding a person). Memory only, so after a restart it's gone.
# The download link is never kept here.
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

    async def async_start(self) -> None:
        """Open an entry now, with the conditions snapshot."""
        now = dt_util.utcnow()
        await self.log.async_start(self.person, now, self._take_snapshot(now))
