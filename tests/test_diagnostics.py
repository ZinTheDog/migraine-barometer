"""Diagnostics: useful for support, with nothing personal in them.

People, places and sensors are made up.
"""

import json

from homeassistant.core import HomeAssistant

from custom_components.migraine_barometer.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import NOW, person, setup_place


async def test_diagnostics_hold_nothing_personal(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    freezer.move_to(NOW)
    hass.states.async_set("person.alex", "home")
    hass.states.async_set(
        "sensor.fake_station_pressure",
        "1013",
        {"unit_of_measurement": "hPa", "device_class": "atmospheric_pressure"},
    )
    entry = await setup_place(
        hass,
        people=[person("Alex", person_entity="person.alex"), person("Jordan")],
        pressure_sensors=["sensor.fake_station_pressure"],
    )
    await hass.services.async_call(
        "migraine_barometer",
        "add_entry",
        {
            "entity_id": "binary_sensor.alex_attack_in_progress",
            "onset": "2026-02-27T08:00:00+00:00",
            "notes": "made-up note",
        },
        blocking=True,
    )

    result = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(result)

    # Useful: setup shapes and source health.
    assert result["entry"]["options"]["pressure_sensors"] == "1 selected"
    assert len(result["people"]) == 2
    assert result["place"]["open_meteo"]["weather"]["last_update_success"] is True
    assert result["place"]["sources"]["pressure"] in ("sensor", "open_meteo")
    # Nothing personal: no names, entity IDs, zone, coordinates or log data.
    for private in (
        "Alex",
        "Jordan",
        "Home",
        "person.alex",
        "fake_station",
        "zone.home",
        "made-up note",
        "latitude",
        "2026-02-27",
        "travelling",
        "outside_home_area",
    ):
        assert private not in text, private
