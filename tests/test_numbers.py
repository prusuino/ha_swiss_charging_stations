"""The numbers of the charge points of a favorite site ("Charge Point n"): a
charge point keeps its number, and one that joins later gets a number of its
own. Unique ids and entity ids of the charge points there were do not change."""
from __future__ import annotations

import gc
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE_LOCATION,
)

from .test_prices import CCS, COORD, _Prices, _station

CHADEMO = "CHAdeMO"
DATA = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S", CONF_FAVORITE_NAME: "Mitte"}


def _site(*evse_ids: str) -> dict[str, dict]:
    return {evse_id: _station(evse_id, "S", "Mitte", "Weg 1") for evse_id in evse_ids}


def _status_ids(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    """EvseID -> what follows the site's name in the entity id of the status sensor."""
    prefix = f"{entry.entry_id}_"
    return {
        e.unique_id[len(prefix):-len("_status")]: e.entity_id.split("_connector_")[1]
        for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if "_connector_" in e.entity_id and e.unique_id.endswith("_status")
    }


def _names(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, str]:
    registry = er.async_get(hass)
    return {
        evse_id: registry.async_get(registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{evse_id}_status")).original_name
        for evse_id in _status_ids(hass, entry)
    }


def _tiles(hass: HomeAssistant, entry: MockConfigEntry) -> dict[str, int]:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_available")
    return {c["evse_id"]: c["number"] for c in hass.states.get(entity_id).attributes["connectors"]}


async def test_a_charge_point_that_joins_gets_a_number_of_its_own(hass: HomeAssistant, enable_custom_integrations) -> None:
    site = _site("A", "C")
    entry = MockConfigEntry(domain=DOMAIN, title="Test", data=DATA)
    entry.add_to_hass(hass)
    with (
        patch(COORD + "async_fetch_station_location", side_effect=lambda *args: {k: dict(v) for k, v in site.items()}),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert _status_ids(hass, entry) == {"A": "1_status", "C": "2_status"}
        assert _tiles(hass, entry) == {"A": 1, "C": 2}

        site.update(_site("B"))
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        ids = {"A": "1_status", "C": "2_status", "B": "3_status"}
        assert _status_ids(hass, entry) == ids
        assert _tiles(hass, entry) == {"A": 1, "B": 3, "C": 2}
        states = {s.attributes["evse_id"]: s.entity_id for s in hass.states.async_all("sensor") if "evse_id" in s.attributes}
        assert {evse_id: entity_id.split("_connector_")[1] for evse_id, entity_id in states.items()} == ids

        # A leaves, Home Assistant restarts, D joins: nobody takes the number of A.
        del site["A"]
        site.update(_site("D"))
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert _status_ids(hass, entry) == {**ids, "D": "4_status"}
        assert _tiles(hass, entry) == {"B": 3, "C": 2, "D": 4}
        assert _names(hass, entry)["C"] == "Charge Point 2 Status"


async def test_only_the_charge_point_with_a_double_number_gets_another(hass: HomeAssistant, enable_custom_integrations) -> None:
    """What earlier versions registered: B joined A and C as a second number 2.
    The entity ids stay, B is shown as number 3. A renamed sensor keeps its place."""
    entry = MockConfigEntry(domain=DOMAIN, title="Test", data=DATA)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    before = {"A": "x_connector_1_status", "C": "x_connector_2_status", "B": "x_connector_2_status_2", "D": "garage"}
    for evse_id, object_id in before.items():
        registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_{evse_id}_status", config_entry=entry, suggested_object_id=object_id)
    with (
        patch(COORD + "async_fetch_station_location", side_effect=lambda *args: _site("A", "B", "C", "D")),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    for evse_id, object_id in before.items():
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{evse_id}_status") == f"sensor.{object_id}"
    assert _tiles(hass, entry) == {"A": 1, "B": 3, "C": 2, "D": 4}


async def test_a_disabled_plug_sensor_that_is_no_longer_needed(hass: HomeAssistant, enable_custom_integrations, caplog) -> None:
    site = {**_site("A"), "B": {**_site("B")["B"], "plugs": [CHADEMO]}}
    entry = MockConfigEntry(domain=DOMAIN, title="Test", data=DATA)
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_available_chademo", config_entry=entry, disabled_by=er.RegistryEntryDisabler.USER
    )
    with (
        patch(COORD + "async_fetch_station_location", side_effect=lambda *args: {k: dict(v) for k, v in site.items()}),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        site["B"]["plugs"] = [CCS]
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        gc.collect()  # a failed task is reported when it is thrown away
        await hass.async_block_till_done()
    assert "exception was never retrieved" not in caplog.text
