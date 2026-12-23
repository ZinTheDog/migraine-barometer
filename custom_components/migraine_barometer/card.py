"""The dashboard cards, which come with the integration.

One JavaScript file holds both cards. Home Assistant serves the www folder
and adds the script to every page, so there's nothing else to download and no
dashboard resource to add:
https://contributors.home-assistant.io/marketplace/guides/integrations/#bring-your-own-frontend-code

Everything in www can be read without signing in, so it holds the card file
and nothing else.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from homeassistant.components.frontend import add_extra_js_url, remove_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_loaded_integration

from .const import DOMAIN

STATIC_URL: Final = f"/{DOMAIN}"
STATIC_DIR: Final = Path(__file__).parent / "www"
CARD_FILE: Final = "migraine-barometer-cards.js"


def script_url(hass: HomeAssistant) -> str:
    """The card's address. The integration's version is in it, so a browser
    loads the new file after an update."""
    version = async_get_loaded_integration(hass, DOMAIN).version
    return f"{STATIC_URL}/{CARD_FILE}?v={version}"


async def async_setup_card(hass: HomeAssistant) -> None:
    """Serve the card file, once for as long as Home Assistant runs."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(STATIC_DIR), False)]
    )


def add_card(hass: HomeAssistant) -> None:
    """Load the cards on every page, from the next time a page is opened."""
    add_extra_js_url(hass, script_url(hass))


def remove_card(hass: HomeAssistant) -> None:
    """Stop loading them (the integration is unloaded, disabled or deleted)."""
    remove_extra_js_url(hass, script_url(hass))
