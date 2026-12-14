"""A person's buttons: "I'm having a migraine" and Export to CSV (all of
that person's entries); the place's Get dashboard button."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MigraineBarometerConfigEntry
from .controls import PersonControls
from .entity import person_device, place_device
from .services import async_export, async_get_dashboard, remember_export

PARALLEL_UPDATES = 0


START_ATTACK = ButtonEntityDescription(key="start_attack", translation_key="start_attack")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MigraineBarometerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    data = entry.runtime_data
    async_add_entities([GetDashboardButton(entry)])
    for subentry_id, controls in data.controls.items():
        subentry = entry.subentries[subentry_id]
        async_add_entities(
            [
                StartAttackButton(controls, subentry),
                ExportButton(controls, subentry),
            ],
            config_subentry_id=subentry_id,
        )


class StartAttackButton(ButtonEntity):
    """"I'm having a migraine": opens an entry now, with the conditions
    snapshot (the start action). Kept for the device page, voice and a
    phone widget; the card calls the action itself."""

    _attr_has_entity_name = True
    entity_description = START_ATTACK

    def __init__(self, controls: PersonControls, subentry: ConfigSubentry) -> None:
        self._controls = controls
        self._attr_unique_id = f"{subentry.subentry_id}_{START_ATTACK.key}"
        self._attr_device_info = person_device(subentry)

    async def async_press(self) -> None:
        await self._controls.async_start()


class ExportButton(ButtonEntity):
    """Writes this person's entries to a CSV in the media folder, and keeps
    the result (with the download link) for the dashboard's Last export."""

    _attr_has_entity_name = True
    _attr_translation_key = "export_csv"

    def __init__(self, controls: PersonControls, subentry: ConfigSubentry) -> None:
        self._controls = controls
        self._log = controls.log
        self._subentry = subentry
        self._attr_unique_id = f"{subentry.subentry_id}_export_csv"
        self._attr_device_info = person_device(subentry)

    async def async_press(self) -> None:
        person = self._subentry.subentry_id
        result = await async_export(
            self.hass,
            self._log.find({person}, None, None),
            {person: self._subentry.title},
            [self._subentry.title],
            self._context.user_id if self._context else None,
        )
        remember_export(self.hass, self._controls, result)


class GetDashboardButton(ButtonEntity):
    """On the place's device: shows the ready-to-paste dashboard for all its
    people in a notification (the get_dashboard action, without Developer
    tools). Follows the user's theme; the Calm theme is an action option."""

    _attr_has_entity_name = True
    _attr_translation_key = "get_dashboard"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_get_dashboard"
        self._attr_device_info = place_device(entry)

    async def async_press(self) -> None:
        await async_get_dashboard(
            self.hass,
            [(self._entry, None)],
            calm=False,
            user_id=self._context.user_id if self._context else None,
        )
