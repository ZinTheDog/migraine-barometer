"""The generated dashboard (one view per person, each with the Migraine
Barometer card), the repository's example (which is the generated
dashboard for the test person "Alex") and the optional Calm theme file."""

import os
from pathlib import Path
from unittest.mock import patch

import yaml

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .conftest import NOW, person, setup_place

ROOT = Path(__file__).parent.parent / "dashboards"
EXAMPLE = ROOT / "migraine_barometer.yaml"
CARD = "custom:migraine-barometer-log-card"
ALL_GROUPS = {"basics": True, "common_triggers": True, "symptom_detail": True}
NOTIFY = "custom_components.migraine_barometer.download.persistent_notification.async_create"


async def get_dashboard(hass: HomeAssistant, **data) -> dict:
    with patch(NOTIFY) as notify:
        response = await hass.services.async_call(
            "migraine_barometer", "get_dashboard", data, blocking=True, return_response=True
        )
    response["notification"] = notify.call_args.args[1]
    return response


def all_cards(dashboard: dict) -> list[dict]:
    return [
        card
        for view in dashboard["views"]
        for section in view["sections"]
        for card in section["cards"]
    ]


async def test_example_is_the_generated_dashboard(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """dashboards/migraine_barometer.yaml must be exactly what get_dashboard
    makes for Alex. To refresh it after changing the generator, run the
    tests with UPDATE_DASHBOARD_EXAMPLE=1."""
    freezer.move_to(NOW)
    await setup_place(hass, people=[person("Alex", **ALL_GROUPS)])
    text = (await get_dashboard(hass))["yaml"]
    if os.environ.get("UPDATE_DASHBOARD_EXAMPLE"):
        EXAMPLE.write_text(text, encoding="utf-8")
    assert EXAMPLE.read_text(encoding="utf-8") == text


async def test_one_card_view_per_person(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """0.0.28: each person gets a view holding only the card, pointed at
    their Attack in progress entity. No built-in control entities, no
    theme lines, nothing private."""
    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("UTC")
    hass.states.async_set("person.alex", "not_home", {"latitude": -33.4567, "longitude": 151.2345})
    await setup_place(
        hass,
        people=[
            person("Alex", person_entity="person.alex", **ALL_GROUPS),
            person("Jordan", basics=False, symptom_detail=False),
        ],
    )
    response = await get_dashboard(hass)
    assert response["people"] == ["Alex", "Jordan"]
    text = response["yaml"]
    dashboard = yaml.safe_load(text)
    assert dashboard["title"] == "Migraine"
    assert [v["title"] for v in dashboard["views"]] == ["Alex", "Jordan"]
    assert [v["path"] for v in dashboard["views"]] == ["alex", "jordan"]
    for view in dashboard["views"]:
        assert view["type"] == "sections" and view["max_columns"] == 1
        assert "theme" not in view  # follows the user's theme
    assert all_cards(dashboard) == [
        {"type": CARD, "person": "binary_sensor.alex_attack_in_progress"},
        {"type": CARD, "person": "binary_sensor.jordan_attack_in_progress"},
    ]
    for card in all_cards(dashboard):
        assert hass.states.get(card["person"]) is not None
    # The notification says the card is needed, and where to get it.
    assert "needs the Migraine Barometer Log card" in response["notification"]
    assert "github.com/ZinTheDog/migraine-barometer-cards" in response["notification"]
    assert "theme:" not in text and "&" not in text
    # Nothing private: no coordinates or places.
    for private in ("-33.4", "151.2", "latitude", "longitude"):
        assert private not in text
    assert "Home" not in text.replace("Home Assistant", "")  # the place's name
    # The notification holds the same YAML, ready to copy.
    assert f"```yaml\n{text}```" in response["notification"]


async def test_one_person_and_calm_colors(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    freezer.move_to(NOW)
    await setup_place(hass, people=[person("Alex", **ALL_GROUPS), person("Jordan")])
    response = await get_dashboard(
        hass, people=["binary_sensor.jordan_attack_in_progress"], calm_theme=True
    )
    assert response["people"] == ["Jordan"]
    dashboard = yaml.safe_load(response["yaml"])
    assert all_cards(dashboard) == [
        {"type": CARD, "person": "binary_sensor.jordan_attack_in_progress", "calm": True}
    ]
    assert "theme" not in dashboard["views"][0]  # no theme to install


async def test_renamed_and_disabled_entities(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """The card's entity comes from the registry, not the person's name; a
    person whose Attack in progress is disabled gets no view."""
    freezer.move_to(NOW)
    await setup_place(hass, people=[person("Alex", **ALL_GROUPS), person("Jordan")])
    registry = er.async_get(hass)
    registry.async_update_entity(
        "binary_sensor.alex_attack_in_progress", new_entity_id="binary_sensor.made_up_attack"
    )
    registry.async_update_entity(
        "binary_sensor.jordan_attack_in_progress",
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    await hass.async_block_till_done()
    response = await get_dashboard(hass)
    assert response["people"] == ["Alex"]
    assert all_cards(yaml.safe_load(response["yaml"])) == [
        {"type": CARD, "person": "binary_sensor.made_up_attack"}
    ]


async def test_get_dashboard_button(hass: HomeAssistant, freezer, mock_open_meteo) -> None:
    """The place's Get dashboard button: the same, without Developer tools."""
    freezer.move_to(NOW)
    await setup_place(hass, people=[person("Alex", **ALL_GROUPS)])
    button = er.async_get(hass).async_get_entity_id(
        "button", "migraine_barometer", f"{hass.config_entries.async_entries('migraine_barometer')[0].entry_id}_get_dashboard"
    )
    assert er.async_get(hass).async_get(button).entity_category == "config"
    with patch(NOTIFY) as notify:
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True)
    assert "```yaml\n" in notify.call_args.args[1]
    assert f"type: {CARD}" in notify.call_args.args[1]
    assert "person: binary_sensor.alex_attack_in_progress" in notify.call_args.args[1]


def test_theme_file() -> None:
    themes = yaml.safe_load(
        (ROOT / "themes" / "migraine_barometer_calm.yaml").read_text(encoding="utf-8")
    )
    calm = themes["Migraine Barometer Calm"]
    assert float(calm["ha-font-size-scale"]) * 14 >= 16  # body text at least 16 px
    assert int(calm["ha-font-size-s"].removesuffix("px")) >= 15
    assert {calm["primary-color"], calm["accent-color"]} == {"#8FB6E0", "#F2A93B"}
    assert calm["ha-card-border-color"] == "#1F3A5F"
    # The big button's amber icon.
    assert themes["Migraine Barometer Calm amber icon"] == {"state-icon-color": "#F2A93B"}


async def test_yaml_has_no_comments_and_the_notification_has_the_guidance(
    hass: HomeAssistant, freezer, mock_open_meteo
) -> None:
    """0.0.33: Home Assistant warns that comments are lost when YAML with
    comments is pasted, so the guidance is in the notification instead."""
    freezer.move_to(NOW)
    await setup_place(hass, people=[person("Alex", **ALL_GROUPS)])
    response = await get_dashboard(hass)
    assert not [line for line in response["yaml"].splitlines() if "#" in line]
    assert response["yaml"].startswith("title: Migraine\n")
    note = response["notification"]
    assert "https://github.com/ZinTheDog/migraine-barometer-cards" in note
    assert "Custom element doesn't exist" in note
    assert "Calm colors" in note
