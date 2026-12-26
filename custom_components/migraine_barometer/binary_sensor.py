"""Outside home area: on while a person is beyond the place's travel radius.

Away pressure readings follow this sensor. It's off unless there's
evidence of travel (a position beyond the radius); see travel.py for the
hysteresis that stops it flipping at the edge.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.config_entries import ConfigSubentry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MigraineBarometerConfigEntry
from .entity import LogEntity, person_device
from .log import AttackLog, summary
from .person import PersonCoordinator
from .travel import display_unit, from_km

PARALLEL_UPDATES = 0

# Once called "Travelling" (key "travelling"); entities from then
# are moved to the new unique ID at setup (__init__.py), keeping their
# entity ID and history.
TRAVELLING_DESCRIPTION = BinarySensorEntityDescription(
    key="outside_home_area", translation_key="outside_home_area"
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MigraineBarometerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Outside home area and Attack in progress, for each person."""
    for subentry_id, person in entry.runtime_data.people.items():
        subentry = entry.subentries[subentry_id]
        async_add_entities(
            [
                TravellingSensor(
                    person, person_device(subentry), TRAVELLING_DESCRIPTION
                ),
                AttackInProgressSensor(entry.runtime_data.log, subentry),
            ],
            config_subentry_id=subentry_id,
        )


class AttackInProgressSensor(LogEntity, BinarySensorEntity):
    """On while the person has an open (unsaved) entry.

    This is also the entity the logging actions target.
    """

    def __init__(self, log: AttackLog, subentry: ConfigSubentry) -> None:
        super().__init__(log, subentry, "attack_in_progress")

    @property
    def is_on(self) -> bool:
        return self._log.open_entry(self._person) is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The open entry's ID, times and summary, for automations and the
        dashboard. Never coordinates, the city or snapshot values."""
        entry = self._log.open_entry(self._person)
        if entry is None:
            return dict.fromkeys(("entry_id", "onset", "end_time", "summary"))
        return {
            "entry_id": entry["id"],
            "onset": entry["onset"],
            "end_time": entry["fields"].get("end_time"),
            "summary": summary(entry),
        }


class TravellingSensor(
    CoordinatorEntity[PersonCoordinator], BinarySensorEntity, RestoreEntity
):
    """On while the person is beyond the travel radius."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: PersonCoordinator,
        device: DeviceInfo,
        description: BinarySensorEntityDescription,
    ) -> None:
        """Attach the entity to the person's device."""
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{coordinator.subentry_id}_{description.key}"
        self._attr_device_info = device

    async def async_added_to_hass(self) -> None:
        """Keep travelling over a restart while still past the stop distance."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_ON:
            self.coordinator.restore_travelling()

    @property
    def is_on(self) -> bool | None:
        """Whether the person is travelling."""
        snap = self.coordinator.data
        return snap.travelling if snap is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Distance from the place in whole km or mi, and the radius; never coordinates."""
        unit = display_unit(self.hass, self.coordinator.config_entry.options)
        snap = self.coordinator.data
        distance = None
        if snap is not None and snap.distance_km is not None:
            distance = round(from_km(snap.distance_km, unit))
        return {
            "distance_from_place": distance,
            "travel_radius": round(from_km(self.coordinator.radius_km, unit), 1),
            "unit": unit,
        }
