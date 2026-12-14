"""The ready-to-paste dashboard.

Home Assistant doesn't let an integration create a dashboard, so the
get_dashboard action (and the place's Get dashboard button) writes the
dashboard YAML for the user to paste into a new dashboard's raw
configuration editor. Since 0.0.28 it's one view per person, each holding
the Migraine Barometer Log card (custom:migraine-barometer-log-card, a separate
Marketplace download) for that person. The card is required for this
dashboard; the actions work without it. The repository's
dashboards/migraine_barometer.yaml is this, generated for the test person
"Alex" (a test keeps the two the same).

The person's Attack in progress entity ID is looked up in the entity
registry by its unique ID, so a renamed entity still works; nothing is
guessed from names. The output holds only entity IDs, the people's names
and the layout: no coordinates or other data.
"""

from __future__ import annotations

from typing import Any, Final

import yaml

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

from .const import DOMAIN

TITLE: Final = "Migraine"
CARD: Final = "custom:migraine-barometer-log-card"
CARD_URL: Final = "https://github.com/ZinTheDog/migraine-barometer-cards"
# What the user needs to know goes in the notification (services.py), not
# in the YAML: Home Assistant warns that comments are lost when YAML with
# comments is pasted into the raw configuration editor (0.0.33).
NOTE: Final = (
    "It needs the Migraine Barometer Log card: install the cards first from "
    f"the Marketplace (Dashboard category), {CARD_URL}. Without the card the "
    "views show \"Custom element doesn't exist\"; the integration's actions "
    "still work. The dashboard follows your Home Assistant theme; "
    "\"calm: true\" on a card uses the Calm colors inside that card only."
)


def attack_entity(hass: HomeAssistant, subentry: ConfigSubentry) -> str | None:
    """The person's enabled Attack in progress entity, the card's `person`."""
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{subentry.subentry_id}_attack_in_progress"
    )
    if entity_id is None:
        return None
    entry = registry.async_get(entity_id)
    return entity_id if entry is not None and entry.disabled_by is None else None


def person_view(name: str, slug: str, entity_id: str, calm: bool) -> dict[str, Any]:
    """One person's view: the card, one column wide (phone first)."""
    card: dict[str, Any] = {"type": CARD, "person": entity_id}
    if calm:
        card["calm"] = True
    return {
        "title": name,
        "path": slug,
        "type": "sections",
        "max_columns": 1,
        "sections": [{"type": "grid", "cards": [card]}],
    }


class _Dumper(yaml.SafeDumper):
    """Plain YAML: no &anchors."""

    def ignore_aliases(self, data: Any) -> bool:
        return True


def to_yaml(dashboard: dict[str, Any]) -> str:
    body = yaml.dump(
        dashboard, Dumper=_Dumper, sort_keys=False, allow_unicode=True, width=10_000
    )
    return body


async def async_dashboard(
    hass: HomeAssistant,
    places: list[tuple[ConfigEntry, set[str] | None]],
    calm: bool,
) -> tuple[str, list[str]]:
    """The dashboard YAML for the chosen people (None: everyone), and their
    names. A person whose Attack in progress entity is missing or disabled
    gets no view (the card would have nothing to show)."""
    views: list[dict[str, Any]] = []
    names: list[str] = []
    slugs: set[str] = set()
    for entry, people in places:
        for subentry_id, subentry in entry.subentries.items():
            if people is not None and subentry_id not in people:
                continue
            if subentry_id not in entry.runtime_data.controls:
                continue  # not a person
            entity_id = attack_entity(hass, subentry)
            if entity_id is None:
                continue
            base = slugify(subentry.title, separator="-") or "person"
            slug, number = base, 2
            while slug in slugs:
                slug, number = f"{base}-{number}", number + 1
            slugs.add(slug)
            views.append(person_view(subentry.title, slug, entity_id, calm))
            names.append(subentry.title)
    return to_yaml({"title": TITLE, "views": views}), names
