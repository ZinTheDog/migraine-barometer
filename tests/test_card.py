"""The dashboard cards that come with the integration."""

import json
from pathlib import Path
import re

import pytest

from homeassistant.components.frontend import DATA_EXTRA_MODULE_URL
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.migraine_barometer import async_unload_entry
from custom_components.migraine_barometer.card import CARD_FILE, STATIC_DIR, STATIC_URL
from custom_components.migraine_barometer.const import DOMAIN

from .conftest import setup_place

MANIFEST = json.loads((STATIC_DIR.parent / "manifest.json").read_text())
ROOT = Path(__file__).parent.parent
URL = f"/migraine_barometer/migraine-barometer-cards.js?v={MANIFEST['version']}"


@pytest.fixture(autouse=True)
def open_meteo_down(aioclient_mock):
    """The cards have to load without the internet too."""
    aioclient_mock.get(re.compile(r"https://.*open-meteo\.com/.*"), exc=TimeoutError)


def scripts(hass: HomeAssistant) -> list[str]:
    return sorted(hass.data[DATA_EXTRA_MODULE_URL].urls)


def test_the_card_has_the_integrations_version() -> None:
    source = (STATIC_DIR / CARD_FILE).read_text()
    assert re.findall(r'^const CARD_VERSION = "(.+)";$', source, re.M) == [
        MANIFEST["version"]
    ]


def test_only_the_card_is_served() -> None:
    """Everything in www can be read without signing in."""
    assert [p.name for p in STATIC_DIR.rglob("*")] == [CARD_FILE]


def test_the_manifest_asks_for_what_the_card_needs() -> None:
    assert {"frontend", "http"} <= set(MANIFEST["dependencies"])


async def test_the_script_follows_the_integration(hass: HomeAssistant) -> None:
    """Added at setup, once; still once after a reload; gone after an
    unload, a disable or a delete."""
    entry = await setup_place(hass)
    assert scripts(hass) == [URL]
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert scripts(hass) == [URL]
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert scripts(hass) == []
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert scripts(hass) == [URL]
    await hass.config_entries.async_set_disabled_by(
        entry.entry_id, ConfigEntryDisabler.USER
    )
    assert scripts(hass) == []
    await hass.config_entries.async_set_disabled_by(entry.entry_id, None)
    assert scripts(hass) == [URL]
    await hass.config_entries.async_remove(entry.entry_id)
    assert scripts(hass) == []


async def test_a_failed_unload_keeps_the_script(hass: HomeAssistant, monkeypatch) -> None:
    entry = await setup_place(hass)

    async def refuse(*_args):
        return False

    with monkeypatch.context() as patched:
        patched.setattr(hass.config_entries, "async_unload_platforms", refuse)
        assert not await async_unload_entry(hass, entry)
    assert scripts(hass) == [URL]


async def test_the_script_is_there_while_setup_waits(
    hass: HomeAssistant, aioclient_mock
) -> None:
    """A page opened while Open-Meteo is slow to answer has the cards."""
    aioclient_mock.clear_requests()
    seen = []

    async def slow(*_args):
        seen.append(scripts(hass))
        raise TimeoutError

    aioclient_mock.get(re.compile(r"https://.*open-meteo\.com/.*"), side_effect=slow)
    await setup_place(hass)
    assert seen
    assert all(urls == [URL] for urls in seen)


async def test_no_script_before_there_is_an_entry(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert scripts(hass) == []


async def test_the_file_is_served_and_nothing_else(
    hass: HomeAssistant, hass_client_no_auth
) -> None:
    await setup_place(hass)
    client = await hass_client_no_auth()
    response = await client.get(URL)
    assert response.status == 200
    assert response.content_type in ("text/javascript", "application/javascript")
    assert "Cache-Control" not in response.headers
    assert await response.read() == (STATIC_DIR / CARD_FILE).read_bytes()
    for path in (
        "",
        "/",
        "/manifest.json",
        "/../manifest.json",
        "/%2e%2e/manifest.json",
        "/..%2fmanifest.json",
        "/www/" + CARD_FILE,
        "/translations/en.json",
    ):
        response = await client.get(STATIC_URL + path)
        assert response.status in (400, 403, 404), path


def test_the_texts_mention_no_separate_download() -> None:
    texts = [
        ROOT / "README.md",
        ROOT / "docs/install.md",
        ROOT / "docs/setup.md",
        *(STATIC_DIR.parent).rglob("*.py"),
        *(STATIC_DIR.parent).rglob("*.json"),
        STATIC_DIR / CARD_FILE,
    ]
    for path in texts:
        text = path.read_text()
        for wrong in (
            "ZinTheDog/migraine-barometer-cards",
            "Dashboard category",
            "Update both",
        ):
            assert wrong not in text, (path.name, wrong)
