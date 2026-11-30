"""The bundled card: served under its documented URL and checked by the
browser for a new version on every page load."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component

from custom_components.ich_tanke_strom.frontend import CARD_URL_BASE, async_serve_card


async def test_the_card_is_checked_on_every_load(hass: HomeAssistant, hass_client_no_auth) -> None:
    assert await async_setup_component(hass, "http", {})
    await async_serve_card(hass)
    client = await hass_client_no_auth()

    assert CARD_URL_BASE == "/ich_tanke_strom_files/swiss-charging-stations-card.js"
    card = await client.get(CARD_URL_BASE)
    assert card.status == 200
    assert card.headers["Cache-Control"] == "no-cache"
    assert "swiss-charging-stations-card" in await card.text()
    # a resource entry with a version at its end keeps working
    assert (await client.get(CARD_URL_BASE + "?v=1.0.0")).status == 200
    # nothing but the card is reachable
    assert (await client.get("/ich_tanke_strom_files/other.js")).status == 404


async def test_the_card_is_registered_once_per_run(hass: HomeAssistant) -> None:
    with patch("custom_components.ich_tanke_strom.frontend.async_serve_files") as serve:
        await async_serve_card(hass)
        await async_serve_card(hass)
    assert serve.call_count == 1
    assert serve.call_args.kwargs["files"] == ["swiss-charging-stations-card.js"]
