"""Device info shared by the sensor and binary_sensor platforms."""

from __future__ import annotations

from datetime import datetime

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_track_time_change

from .const import DOMAIN
from .controls import PersonControls
from .log import AttackLog


def place_device(entry: ConfigEntry) -> DeviceInfo:
    """The place's device: its own pressure readings."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        entry_type=DeviceEntryType.SERVICE,
    )


def person_device(subentry: ConfigSubentry) -> DeviceInfo:
    """A person's device: location, travel status and travel readings."""
    return DeviceInfo(
        identifiers={(DOMAIN, subentry.subentry_id)},
        name=subentry.title,
        entry_type=DeviceEntryType.SERVICE,
    )


class LogEntity(Entity):
    """A person's entity derived from the attack log (the stored entries).

    Nothing is restored from the entity's last state: after a restart the
    value comes from storage again. It's recalculated after every change
    and at the top of each hour, so day counts move on by themselves.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, log: AttackLog, subentry: ConfigSubentry, key: str
    ) -> None:
        self._log = log
        self._person = subentry.subentry_id
        self._attr_translation_key = key
        self._attr_unique_id = f"{subentry.subentry_id}_{key}"
        self._attr_device_info = person_device(subentry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._log.async_add_listener(self.async_write_ha_state))
        self.async_on_remove(
            async_track_time_change(
                self.hass, self._async_hourly, minute=0, second=0
            )
        )

    @callback
    def _async_hourly(self, _now: datetime) -> None:
        self.async_write_ha_state()


class ControlEntity(LogEntity):
    """A person's entity that shows their Last export (see controls.py)."""

    def __init__(self, controls: PersonControls, subentry: ConfigSubentry, key: str) -> None:
        super().__init__(controls.log, subentry, key)
        self._controls = controls
