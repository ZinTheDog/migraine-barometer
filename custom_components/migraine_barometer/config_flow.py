"""Setup screens for Migraine Barometer.

- Config flow: step 1 names the place (default "Home"); step 2 (optional)
  picks the place's own sources. Skipping step 2 means public online data
  for the home location. Step 2's choices are stored as options.
- Options flow (Configure on the place): change the sources later, and
  set the travel radius (shown in the instance's km or mi, stored in km).
- Sub-entry flow (Add person / Reconfigure): the people in the place.
  Reconfigure is a menu: change the settings, import attacks from a CSV
  export (import_csv.py), or undo the last import. Home Assistant lets
  only administrators start or continue any of these flows.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final

import voluptuous as vol

from homeassistant.components.file_upload import process_uploaded_file
from homeassistant.components.sensor import ATTR_STATE_CLASS, SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigEntryState,
    ConfigSubentry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_NAME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.util import dt as dt_util, slugify

from . import import_csv
from .checkins import (
    CONF_QUIET_END,
    CONF_QUIET_START,
    DEFAULT_QUIET_END,
    DEFAULT_QUIET_START,
)
from .city import CONF_SAVE_CITY, DEFAULT_SAVE_CITY
from .const import (
    CONF_LEARN,
    CONF_LEARN_START,
    CONF_LEARN_STRENGTH,
    DEFAULT_LEARN,
    DEFAULT_LEARN_START,
    DEFAULT_LEARN_STRENGTH,
    LEARN_START_MAX,
    LEARN_START_MIN,
    STRENGTH_MODERATE,
    STRENGTH_SUBTLE,
    CONF_DEVICE_TRACKER,
    CONF_LIGHTNING_COUNT,
    CONF_LIGHTNING_COUNT_MODE,
    CONF_LIGHTNING_DISTANCE,
    CONF_LIGHTNING_WINDOW_HOURS,
    CONF_PERSON_ENTITY,
    CONF_TRAVEL_RADIUS,
    CONF_USE_ONLINE,
    CONF_WEATHER_ENTITY,
    CONF_ZONE,
    DEFAULT_OPTIONS,
    DEFAULT_PLACE_NAME,
    DOMAIN,
    HOME_ZONE,
    SUBENTRY_TYPE_PERSON,
)
from .lightning import (
    COUNT_AUTO,
    COUNT_MODES,
    DEFAULT_WINDOW_HOURS,
    WINDOW_HOURS_RANGE,
)
from .log import AttackLog
from .log_fields import CONF_MEDICATIONS, GROUP_DEFAULTS, GROUPS, NEW_PERSON_GROUPS, medication_list
from .measures import MEASURES, PRESSURE
from .pressure_check import async_station_sensors
from .units import DEFAULT_UNITS, FOLLOW_HA, UNIT_CHOICES
from .travel import RADIUS_LIMITS, display_unit, default_radius_km, from_km, to_km

STEP_USER_SCHEMA = vol.Schema({vol.Required(CONF_NAME): selector.TextSelector()})

PERSON_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_NAME): selector.TextSelector(),
        vol.Optional(CONF_PERSON_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="person")
        ),
        vol.Optional(CONF_DEVICE_TRACKER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="device_tracker")
        ),
        # The city, state and country in each attack's log (city.py): off
        # unless the person turns it on.
        vol.Optional(CONF_SAVE_CITY, default=DEFAULT_SAVE_CITY): selector.BooleanSelector(),
        # Logging: the medication list, and which field groups to record
        # (Core is always on). Menstrual tracking is asked as "Track
        # menstrual cycle?", never as sex or gender; it's off by default.
        vol.Optional(CONF_MEDICATIONS): selector.TextSelector(),
        **{
            vol.Optional(group, default=NEW_PERSON_GROUPS[group]): selector.BooleanSelector()
            for group in GROUPS
        },
        # Quiet hours: a check-in due inside them waits until
        # they end.
        vol.Optional(CONF_QUIET_START, default=DEFAULT_QUIET_START): selector.TimeSelector(),
        vol.Optional(CONF_QUIET_END, default=DEFAULT_QUIET_END): selector.TimeSelector(),
        # Fitting the forecast card's score to this person's log.
        vol.Optional(CONF_LEARN, default=DEFAULT_LEARN): selector.BooleanSelector(),
        vol.Optional(
            CONF_LEARN_START, default=DEFAULT_LEARN_START
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=LEARN_START_MIN,
                max=LEARN_START_MAX,
                step=1,
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Optional(
            CONF_LEARN_STRENGTH, default=DEFAULT_LEARN_STRENGTH
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[STRENGTH_SUBTLE, STRENGTH_MODERATE],
                translation_key=CONF_LEARN_STRENGTH,
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
    }
)

CONF_FILE: Final = "file"
CONF_FROM: Final = "import_from"
IMPORT_FILE_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_FILE): selector.FileSelector(
            selector.FileSelectorConfig(accept=".csv,text/csv")
        )
    }
)


def _own_entities(hass: HomeAssistant) -> list[str]:
    """Every entity this integration created (any place), so no picker can
    offer one: the integration must never read its own output."""
    return sorted(
        entry.entity_id
        for entry in er.async_get(hass).entities.values()
        if entry.platform == DOMAIN
    )


def _strike_counters(hass: HomeAssistant, own: list[str], saved: str | None) -> list[str]:
    """Sensors that can be strike counters: a state class, and a number as
    state (or no value right now). The entity selector can't filter by state
    class, so this list is made each time the form opens."""
    counters = {
        state.entity_id
        for state in hass.states.async_all("sensor")
        if state.attributes.get(ATTR_STATE_CLASS)
        and state.entity_id not in own
        and (
            state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN)
            or _is_number(state.state)
        )
    }
    if saved:
        counters.add(saved)  # keep the current pick selectable
    return sorted(counters)


def _is_number(value: str) -> bool:
    try:
        float(value)
    except ValueError:
        return False
    return True


def _entity_picker(own: list[str], **config: Any) -> selector.EntitySelector:
    if own:
        config["exclude_entities"] = own
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def _sources_schema(hass: HomeAssistant, saved: Mapping[str, Any]) -> vol.Schema:
    """The source pickers, without this integration's own entities."""
    own = _own_entities(hass)
    counters = _strike_counters(hass, own, saved.get(CONF_LIGHTNING_COUNT))
    count_filter: dict[str, Any] = {"include_entities": counters} if counters else {}
    return vol.Schema(
        {
            **{
                # Sensors of one device class, in order of preference.
                vol.Optional(measure.option): _entity_picker(
                    own,
                    domain="sensor",
                    device_class=measure.device_class,
                    multiple=True,
                    reorder=True,
                )
                for measure in MEASURES
            },
            vol.Optional(CONF_WEATHER_ENTITY): _entity_picker(own, domain="weather"),
            # Lightning: own sensors only (there's no online source).
            vol.Optional(CONF_LIGHTNING_COUNT): _entity_picker(
                own, domain="sensor", **count_filter
            ),
            vol.Optional(
                CONF_LIGHTNING_COUNT_MODE, default=COUNT_AUTO
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(COUNT_MODES),
                    translation_key=CONF_LIGHTNING_COUNT_MODE,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            ),
            vol.Optional(CONF_LIGHTNING_DISTANCE): _entity_picker(
                own, domain="sensor", device_class=SensorDeviceClass.DISTANCE
            ),
            vol.Required(CONF_USE_ONLINE): selector.BooleanSelector(),
        }
    )


# Starting display units (setup only): each "Follow Home Assistant" by
# default. They set new sensors' suggested unit; after that, users change a
# sensor's unit in its own settings, so Configure doesn't offer them.
UNITS_SCHEMA = vol.Schema(
    {
        **{
            vol.Optional(key, default=FOLLOW_HA): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[FOLLOW_HA, *choices],
                    translation_key=key,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
            for key, choices in UNIT_CHOICES.items()
        },
    }
)


def _options_schema(
    hass: HomeAssistant, unit: str, saved: Mapping[str, Any]
) -> vol.Schema:
    """Sources plus the travel radius, shown in unit."""
    low, high = RADIUS_LIMITS[unit]
    return _sources_schema(hass, saved).extend(
        {
            vol.Required(
                CONF_LIGHTNING_WINDOW_HOURS, default=DEFAULT_WINDOW_HOURS
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=WINDOW_HOURS_RANGE[0],
                    max=WINDOW_HOURS_RANGE[1],
                    step=1,
                    unit_of_measurement="h",
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
            vol.Required(CONF_TRAVEL_RADIUS): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=low,
                    max=high,
                    step=0.5,
                    unit_of_measurement=unit,
                    mode=selector.NumberSelectorMode.BOX,
                )
            ),
        }
    )


def _clean_sources(user_input: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """Tidy step-2 input into options, or return an error if nothing is usable."""
    options: dict[str, Any] = {
        measure.option: list(user_input.get(measure.option) or [])
        for measure in MEASURES
    }
    options[CONF_USE_ONLINE] = bool(user_input.get(CONF_USE_ONLINE, True))
    if weather := user_input.get(CONF_WEATHER_ENTITY):
        options[CONF_WEATHER_ENTITY] = weather
    for key in (CONF_LIGHTNING_COUNT, CONF_LIGHTNING_DISTANCE):
        if entity_id := user_input.get(key):
            options[key] = entity_id
    mode = user_input.get(CONF_LIGHTNING_COUNT_MODE, COUNT_AUTO)
    options[CONF_LIGHTNING_COUNT_MODE] = mode if mode in COUNT_MODES else COUNT_AUTO
    return _check_sources(options)


def _clean_units(user_input: dict[str, Any]) -> dict[str, str]:
    """The starting display units picked at setup."""
    units: dict[str, str] = {}
    for key, choices in UNIT_CHOICES.items():
        unit = user_input.get(key, FOLLOW_HA)
        units[key] = unit if unit in choices else FOLLOW_HA
    return units


def _check_sources(
    options: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    """Return an error if no source at all is usable."""
    if not (
        any(options[measure.option] for measure in MEASURES)
        or CONF_WEATHER_ENTITY in options
        or options[CONF_USE_ONLINE]
    ):
        return options, {"base": "no_source"}
    return options, {}


async def _station_sensors(
    hass: HomeAssistant, options: Mapping[str, Any]
) -> list[str]:
    """Sensors picked as sea-level pressure that look like station ones."""
    return await async_station_sensors(
        hass, options[PRESSURE.option], options[CONF_USE_ONLINE]
    )


class MigraineBarometerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a place. Version 2: places with people as sub-entries."""

    VERSION = 2
    MINOR_VERSION = 2

    def __init__(self) -> None:
        """Start with nothing entered."""
        self._data: dict[str, Any] = {}
        # What was entered on the sources screen, and the options made from
        # it, kept while the pressure warning is shown.
        self._input: dict[str, Any] | None = None
        self._options: dict[str, Any] = {}
        self._station_names = ""

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlowHandler:
        """Return the Configure screen."""
        return OptionsFlowHandler()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """People are added to a place as sub-entries."""
        return {SUBENTRY_TYPE_PERSON: PersonFlowHandler}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 1: name the place. It uses HA's home location and zone."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            if not slugify(name):
                errors[CONF_NAME] = "invalid_name"
            else:
                await self.async_set_unique_id(slugify(name))
                self._abort_if_unique_id_configured()
                self._data = {CONF_NAME: name, CONF_ZONE: HOME_ZONE}
                return await self.async_step_sources()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                STEP_USER_SCHEMA, user_input or {CONF_NAME: DEFAULT_PLACE_NAME}
            ),
            errors=errors,
        )

    async def async_step_sources(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Step 2 (optional): the user's own sensors, then online data."""
        errors: dict[str, str] = {}
        if user_input is not None:
            options, errors = _clean_sources(user_input)
            if not errors:
                self._input = user_input
                self._options = {**options, **_clean_units(user_input)}
                if names := await _station_sensors(self.hass, options):
                    self._station_names = ", ".join(names)
                    return await self.async_step_station_pressure()
                return await self.async_step_keep_sensors()

        return self.async_show_form(
            step_id="sources",
            data_schema=self.add_suggested_values_to_schema(
                _sources_schema(self.hass, {}).extend(UNITS_SCHEMA.schema),
                user_input or self._input or {**DEFAULT_OPTIONS, **DEFAULT_UNITS},
            ),
            errors=errors,
        )

    async def async_step_station_pressure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A warning, not a block: change the sensors or keep them."""
        return self.async_show_menu(
            step_id="station_pressure",
            menu_options=["sources", "keep_sensors"],
            description_placeholders={"sensors": self._station_names},
        )

    async def async_step_keep_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add the place with the sources as picked."""
        return self.async_create_entry(
            title=self._data[CONF_NAME], data=self._data, options=self._options
        )


class OptionsFlowHandler(OptionsFlow):
    """The Configure screen: change sources later.

    Saving reloads the place through its update listener (in __init__.py).
    """

    def __init__(self) -> None:
        """Start with nothing entered."""
        # As in the setup flow: kept while the pressure warning is shown.
        self._input: dict[str, Any] | None = None
        self._options: dict[str, Any] = {}
        self._station_names = ""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show and save the source choices."""
        errors: dict[str, str] = {}
        # The radius is entered in the unit shown on this form, which is the
        # one in effect before saving, even if the distance unit changes.
        unit = display_unit(self.hass, self.config_entry.options)
        if user_input is not None:
            options, errors = _clean_sources(user_input)
            low, high = RADIUS_LIMITS[unit]
            radius = float(user_input[CONF_TRAVEL_RADIUS])
            if not low <= radius <= high:
                errors[CONF_TRAVEL_RADIUS] = "radius_out_of_range"
            if not errors:
                options[CONF_TRAVEL_RADIUS] = to_km(radius, unit)
                options[CONF_LIGHTNING_WINDOW_HOURS] = int(
                    user_input.get(CONF_LIGHTNING_WINDOW_HOURS, DEFAULT_WINDOW_HOURS)
                )
                # Keep the starting units chosen at setup (not shown here).
                for key in UNIT_CHOICES:
                    if key in self.config_entry.options:
                        options[key] = self.config_entry.options[key]
                self._input = user_input
                self._options = options
                if names := await _station_sensors(self.hass, options):
                    self._station_names = ", ".join(names)
                    return await self.async_step_station_pressure()
                return await self.async_step_keep_sensors()

        if (entered := user_input or self._input) is not None:
            current = entered
        else:
            current = {**DEFAULT_OPTIONS, **self.config_entry.options}
            radius_km = current.get(CONF_TRAVEL_RADIUS) or default_radius_km(
                self.hass, self.config_entry.options
            )
            current[CONF_TRAVEL_RADIUS] = round(from_km(radius_km, unit), 1)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                _options_schema(self.hass, unit, self.config_entry.options), current
            ),
            errors=errors,
        )

    async def async_step_station_pressure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A warning, not a block: change the sensors or keep them."""
        return self.async_show_menu(
            step_id="station_pressure",
            menu_options=["init", "keep_sensors"],
            description_placeholders={"sensors": self._station_names},
        )

    async def async_step_keep_sensors(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the sources as picked."""
        return self.async_create_entry(data=self._options)


class PersonFlowHandler(ConfigSubentryFlow):
    """Add a person to a place, or reconfigure one: their settings, and
    importing attacks into their log."""

    def __init__(self) -> None:
        """Start with no file."""
        # What the picked file holds, in memory until this flow ends.
        self._file: import_csv.CsvFile | None = None
        self._from = ""
        self._undo_id = ""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add person."""
        return await self._async_person_form("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """What to do for this person."""
        options = ["settings", "import_file"]
        if (log := self._log()) is not None and log.last_import(self._person.subentry_id):
            options.append("undo_import")
        return self.async_show_menu(
            step_id="reconfigure",
            menu_options=options,
            description_placeholders={"person": import_csv.shown_name(self._person.title)},
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change a person: name, who to follow, and what to log."""
        return await self._async_person_form("settings", user_input, self._person)

    @property
    def _person(self) -> ConfigSubentry:
        return self._get_reconfigure_subentry()

    def _log(self) -> AttackLog | None:
        """The place's log as it is now (a reload makes a new one)."""
        entry = self._get_entry()
        if entry.state is not ConfigEntryState.LOADED:
            return None
        return entry.runtime_data.log

    async def async_step_import_file(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Import, step 1: pick the file. Nothing is saved yet."""
        errors: dict[str, str] = {}
        if self._log() is None:
            return self.async_abort(reason="not_loaded")
        if user_input is not None:
            try:
                self._file = await self.hass.async_add_executor_job(
                    _read_upload, self.hass, user_input[CONF_FILE]
                )
            except import_csv.CsvError as err:
                errors["base"] = err.key
            else:
                return await self.async_step_import_person()
        return self.async_show_form(
            step_id="import_file",
            data_schema=IMPORT_FILE_SCHEMA,
            errors=errors,
            description_placeholders={"person": import_csv.shown_name(self._person.title)},
        )

    async def async_step_import_person(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Step 2, for a file with several people: whose attacks. A matching
        name is only picked in advance."""
        assert self._file is not None
        people = self._file.people()
        names = list(people)
        if len(names) <= 1:
            self._from = names[0] if names else ""
            return await self.async_step_import_preview()
        if user_input is not None:
            self._from = names[int(user_input[CONF_FROM])]
            return await self.async_step_import_preview()
        title = self._person.title.casefold()
        match = next((i for i, name in enumerate(names) if name.casefold() == title), None)
        schema = vol.Schema(
            {
                vol.Required(CONF_FROM): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[
                            selector.SelectOptionDict(
                                value=str(index), label=f"{name} ({people[name]})"
                            )
                            for index, name in enumerate(names)
                        ],
                        mode=selector.SelectSelectorMode.LIST,
                    )
                )
            }
        )
        return self.async_show_form(
            step_id="import_person",
            data_schema=self.add_suggested_values_to_schema(
                schema, {} if match is None else {CONF_FROM: str(match)}
            ),
            description_placeholders={"person": import_csv.shown_name(self._person.title)},
        )

    async def async_step_import_preview(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Step 3: what would happen; Submit adds the attacks."""
        assert self._file is not None
        person = self._person
        if (log := self._log()) is None:
            return self.async_abort(reason="not_loaded")
        # Worked out again when saving: the log may have changed since the
        # preview. Nothing is waited for between this and adding them.
        plan = import_csv.make_plan(
            self._file, self._from, person.subentry_id, log.entries
        )
        if not plan.add:
            return self.async_abort(
                reason="import_nothing",
                description_placeholders={
                    "summary": import_csv.preview(plan, self._from, person.title)
                },
            )
        if user_input is None:
            return self.async_show_form(
                step_id="import_preview",
                data_schema=vol.Schema({}),
                description_placeholders={
                    "summary": import_csv.preview(plan, self._from, person.title)
                },
            )
        try:
            await log.async_import(person.subentry_id, [row.entry for row in plan.add])
        except HomeAssistantError:
            return self.async_abort(reason="import_not_saved")
        return self.async_abort(
            reason="import_done",
            description_placeholders={"summary": import_csv.result(plan, person.title)},
        )

    async def async_step_undo_import(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Undo last import: say what it would remove, then do it."""
        person = self._person
        if (log := self._log()) is None:
            return self.async_abort(reason="not_loaded")
        last = log.last_import(person.subentry_id)
        if last is None or (user_input is not None and last.import_id != self._undo_id):
            return self.async_abort(reason="import_changed")
        placeholders = {
            "person": import_csv.shown_name(person.title),
            "when": dt_util.as_local(
                dt_util.parse_datetime(last.at, raise_on_error=True)
            ).strftime("%Y-%m-%d %H:%M"),
            "count": str(len(last.remove)),
            "edited": str(last.edited),
        }
        if user_input is None:
            self._undo_id = last.import_id
            return self.async_show_form(
                step_id="undo_import",
                data_schema=vol.Schema({}),
                description_placeholders=placeholders,
            )
        try:
            await log.async_undo_import(person.subentry_id, last.import_id)
        except HomeAssistantError:
            return self.async_abort(reason="undo_not_saved")
        return self.async_abort(reason="undo_done", description_placeholders=placeholders)

    async def _async_person_form(
        self,
        step_id: str,
        user_input: dict[str, Any] | None,
        existing: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            name = user_input[CONF_NAME].strip()
            person = user_input.get(CONF_PERSON_ENTITY)
            tracker = user_input.get(CONF_DEVICE_TRACKER)
            unique_id = slugify(name)
            taken = {
                sub.unique_id
                for sub in self._get_entry().subentries.values()
                if sub.subentry_type == SUBENTRY_TYPE_PERSON
                and (existing is None or sub.subentry_id != existing.subentry_id)
            }
            if not unique_id:
                errors[CONF_NAME] = "invalid_name"
            elif unique_id in taken:
                errors[CONF_NAME] = "name_taken"
            elif person and tracker:
                errors["base"] = "one_tracker"
            else:
                data: dict[str, Any] = {CONF_NAME: name}
                data[CONF_SAVE_CITY] = bool(user_input.get(CONF_SAVE_CITY, DEFAULT_SAVE_CITY))
                medications = ", ".join(medication_list(user_input))
                if medications:
                    data[CONF_MEDICATIONS] = medications
                for group in GROUPS:
                    data[group] = bool(user_input[group])  # the form fills in its default
                data[CONF_QUIET_START] = user_input.get(CONF_QUIET_START, DEFAULT_QUIET_START)
                data[CONF_QUIET_END] = user_input.get(CONF_QUIET_END, DEFAULT_QUIET_END)
                data[CONF_LEARN] = bool(user_input.get(CONF_LEARN, DEFAULT_LEARN))
                data[CONF_LEARN_START] = min(
                    max(int(user_input.get(CONF_LEARN_START, DEFAULT_LEARN_START)), LEARN_START_MIN),
                    LEARN_START_MAX,
                )
                strength = user_input.get(CONF_LEARN_STRENGTH, DEFAULT_LEARN_STRENGTH)
                data[CONF_LEARN_STRENGTH] = (
                    strength
                    if strength in (STRENGTH_SUBTLE, STRENGTH_MODERATE)
                    else DEFAULT_LEARN_STRENGTH
                )
                if person:
                    data[CONF_PERSON_ENTITY] = person
                if tracker:
                    data[CONF_DEVICE_TRACKER] = tracker
                if existing is None:
                    return self.async_create_entry(
                        title=name, data=data, unique_id=unique_id
                    )
                return self.async_update_and_abort(
                    self._get_entry(),
                    existing,
                    title=name,
                    data=data,
                    unique_id=unique_id,
                )

        suggested = user_input if user_input is not None else (
            {
                **GROUP_DEFAULTS,
                CONF_SAVE_CITY: DEFAULT_SAVE_CITY,
                CONF_QUIET_START: DEFAULT_QUIET_START,
                CONF_QUIET_END: DEFAULT_QUIET_END,
                CONF_LEARN: DEFAULT_LEARN,
                CONF_LEARN_START: DEFAULT_LEARN_START,
                CONF_LEARN_STRENGTH: DEFAULT_LEARN_STRENGTH,
                **existing.data,
            }
            if existing is not None
            else {}
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(
                _person_schema(existing), suggested
            ),
            errors=errors,
        )


def _person_schema(existing: ConfigSubentry | None) -> vol.Schema:
    """The person form. For someone already set up, a question group left out
    keeps their own setting: the defaults are only for new people."""
    if existing is None:
        return PERSON_SCHEMA
    groups = {**GROUP_DEFAULTS, **existing.data}
    return vol.Schema(
        {
            vol.Optional(key.schema, default=groups[key.schema])
            if key.schema in GROUPS
            else key: value
            for key, value in PERSON_SCHEMA.schema.items()
        }
    )


def _read_upload(hass: HomeAssistant, file_id: str) -> import_csv.CsvFile:
    """Read the uploaded file. Home Assistant deletes it straight after."""
    try:
        with process_uploaded_file(hass, file_id) as path:
            if path.stat().st_size > import_csv.MAX_BYTES:
                raise import_csv.CsvError("import_too_big")
            data = path.read_bytes()
    except (ValueError, OSError) as err:
        raise import_csv.CsvError("import_no_file") from err
    return import_csv.read_csv(data)
