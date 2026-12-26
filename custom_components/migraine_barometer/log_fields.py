"""What can be logged for an attack, in groups.

Core is always on. The other groups are switched on or off per person in
the person's settings (Add person / Reconfigure). Menstrual cycle
tracking is asked as "Track menstrual cycle?", never as sex or gender,
and is off by default.

Each field has a voluptuous validator. Times are validated separately
(log.py), because they're checked against now and the onset.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final

import voluptuous as vol

from homeassistant.helpers import config_validation as cv

# Person settings (stored in the person sub-entry's data).
CONF_MEDICATIONS: Final = "medications"
# Core is always on and isn't a setting: onset, medications and aura end
# (top-level in an entry), and the end time ("Attack over").
GROUP_CORE: Final = "core"
GROUP_BASICS: Final = "basics"
GROUP_TRIGGERS: Final = "common_triggers"
GROUP_SYMPTOMS: Final = "symptom_detail"
GROUP_MENSTRUAL: Final = "track_menstrual_cycle"
GROUPS: Final = (GROUP_BASICS, GROUP_TRIGGERS, GROUP_SYMPTOMS, GROUP_MENSTRUAL)
GROUP_LABELS: Final = {
    GROUP_CORE: "Core",
    GROUP_BASICS: "Basics",
    GROUP_TRIGGERS: "Common triggers",
    GROUP_SYMPTOMS: "Symptom detail",
    GROUP_MENSTRUAL: "Menstrual cycle",
}
# For someone whose settings don't say (stored before a group existed).
GROUP_DEFAULTS: Final = {
    GROUP_BASICS: True,
    GROUP_TRIGGERS: False,
    GROUP_SYMPTOMS: False,
    GROUP_MENSTRUAL: False,
}
# What a new person starts with: every group but the menstrual cycle, which
# is only ever opt-in. The questions are optional and folded away, and one
# nobody knew about can't be answered weeks later.
NEW_PERSON_GROUPS: Final = {
    GROUP_BASICS: True,
    GROUP_TRIGGERS: True,
    GROUP_SYMPTOMS: True,
    GROUP_MENSTRUAL: False,
}

AURA_SIDES: Final = ("left", "right", "both", "none")
AURA_TYPES: Final = ("visual", "sensory", "speech")
HEADACHE_LOCATIONS: Final = (
    "left",
    "right",
    "forehead",
    "temples",
    "behind_eyes",
    "top",
    "back",
    "neck",
)
CYCLE_PHASES: Final = ("menstrual", "follicular", "ovulation", "luteal")

# Field kinds: "time" fields are datetimes, stored as ISO 8601 in UTC.
TIME: Final = "time"
# The other kinds, as the card API reports them.
NUMBER: Final = "number"
BOOLEAN: Final = "boolean"
TEXT: Final = "text"
SELECT: Final = "select"
MULTISELECT: Final = "multiselect"
NOTES_MAX_LENGTH: Final = 2000


@dataclass(frozen=True, slots=True)
class LogField:
    """One field of an entry."""

    key: str
    group: str
    validator: Any
    # (lowest, highest) for numbers. Checked in log.py, so a value out of
    # range gets a plain message instead of a schema error.
    limits: tuple[float, float] | None = None
    # What kind of input it is, for the card (see metadata()).
    kind: str = BOOLEAN
    options: tuple[str, ...] = ()
    step: float | None = None
    unit: str | None = None
    max_length: int | None = None

    def metadata(self) -> dict[str, Any]:
        """The field as the card API describes it: key, group, kind, and
        min/max/step/unit/options/max_length where they apply."""
        data: dict[str, Any] = {"key": self.key, "group": self.group, "kind": self.kind}
        if self.limits is not None:
            data["min"], data["max"] = self.limits
        if self.step is not None:
            data["step"] = self.step
        if self.unit is not None:
            data["unit"] = self.unit
        if self.options:
            data["options"] = list(self.options)
        if self.max_length is not None:
            data["max_length"] = self.max_length
        return data


FIELDS: Final[tuple[LogField, ...]] = (
    # Core (always on).
    LogField("end_time", GROUP_CORE, TIME, kind=TIME),
    # Basics
    LogField("aura_side", GROUP_BASICS, vol.In(AURA_SIDES), kind=SELECT, options=AURA_SIDES),
    LogField(
        "headache_severity", GROUP_BASICS, vol.Coerce(int), (0, 10), kind=NUMBER, step=1
    ),
    LogField("nausea", GROUP_BASICS, cv.boolean),
    LogField(
        "sleep_hours",
        GROUP_BASICS,
        vol.Coerce(float),
        (0, 24),
        kind=NUMBER,
        step=0.5,
        unit="h",
    ),
    LogField("last_meal", GROUP_BASICS, TIME, kind=TIME),
    LogField("stress", GROUP_BASICS, vol.Coerce(int), (0, 10), kind=NUMBER, step=1),
    LogField(
        "notes",
        GROUP_BASICS,
        vol.All(cv.string, vol.Length(max=NOTES_MAX_LENGTH)),
        kind=TEXT,
        max_length=NOTES_MAX_LENGTH,
    ),
    # Common triggers (yes/no each)
    *(
        LogField(key, GROUP_TRIGGERS, cv.boolean)
        for key in (
            "alcohol",
            "bright_light",
            "strong_smells",
            "skipped_caffeine",
            "screen_time",
            "dehydration",
        )
    ),
    # Symptom detail
    LogField("light_sensitivity", GROUP_SYMPTOMS, cv.boolean),
    LogField("sound_sensitivity", GROUP_SYMPTOMS, cv.boolean),
    LogField(
        "aura_type",
        GROUP_SYMPTOMS,
        vol.All(cv.ensure_list, [vol.In(AURA_TYPES)]),
        kind=MULTISELECT,
        options=AURA_TYPES,
    ),
    LogField(
        "headache_location",
        GROUP_SYMPTOMS,
        vol.All(cv.ensure_list, [vol.In(HEADACHE_LOCATIONS)]),
        kind=MULTISELECT,
        options=HEADACHE_LOCATIONS,
    ),
    # Menstrual cycle
    LogField("cycle_day", GROUP_MENSTRUAL, vol.Coerce(int), (1, 60), kind=NUMBER, step=1),
    LogField(
        "cycle_phase", GROUP_MENSTRUAL, vol.In(CYCLE_PHASES), kind=SELECT, options=CYCLE_PHASES
    ),
)
FIELDS_BY_KEY: Final = {field.key: field for field in FIELDS}


def enabled_groups(settings: dict[str, Any]) -> set[str]:
    """The groups switched on for a person (Core is always on)."""
    return {GROUP_CORE} | {
        group for group in GROUPS if settings.get(group, GROUP_DEFAULTS[group])
    }


def medication_list(settings: dict[str, Any]) -> list[str]:
    """The person's medication list, from comma-separated text."""
    text = settings.get(CONF_MEDICATIONS) or ""
    return [name.strip() for name in text.split(",") if name.strip()]
