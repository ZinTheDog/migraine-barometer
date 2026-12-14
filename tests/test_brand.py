"""The integration's own icon, served by Home Assistant's brands component."""

from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

BRAND = Path(__file__).parent.parent / "custom_components" / "migraine_barometer" / "brand"


def test_brand_images_are_square_pngs() -> None:
    for name, size in (
        ("icon.png", 256),
        ("icon@2x.png", 512),
        ("dark_icon.png", 256),
        ("dark_icon@2x.png", 512),
    ):
        data = (BRAND / name).read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        width = int.from_bytes(data[16:20], "big")
        height = int.from_bytes(data[20:24], "big")
        assert (width, height) == (size, size)


async def test_home_assistant_serves_the_icon(
    hass: HomeAssistant, hass_client, enable_custom_integrations
) -> None:
    assert await async_setup_component(hass, "brands", {})
    client = await hass_client()
    for name in ("icon.png", "icon@2x.png", "dark_icon.png", "dark_icon@2x.png"):
        response = await client.get(f"/api/brands/integration/migraine_barometer/{name}")
        assert response.status == 200, name
        # The file itself: dark mode gets the dark variant, not the light
        # icon Home Assistant falls back to when there's none.
        assert await response.read() == (BRAND / name).read_bytes(), name
