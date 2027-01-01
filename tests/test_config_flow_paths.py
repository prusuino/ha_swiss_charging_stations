"""Config flow, the less travelled paths: a favorite confirmed by its id, a
site id instead of an EvseID, a site only the address merge sees, a charge
point without an EvseID, reconfiguring a favorite and the Configure dialog."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.config_flow import CONF_FAVORITE_SCOPE, MODE_FAVORITE, SCOPE_SINGLE
from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_RADIUS_KM,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_EVSE_IDS,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
    ENTRY_TYPE_RADIUS,
)
from custom_components.ich_tanke_strom.coordinator import group_by_location

from .test_config_flow import FLOW, SITE, STATIONS, _mode, _station, fake_api  # noqa: F401 - fake_api is a fixture

LONE = _station("CH*OPX*E7", "CH*OPX*S7")
LONE_SITE = group_by_location({"CH*OPX*E7": LONE})["CH*OPX*S7"]
# Two poles with a site id each at one address: only the address merge sees the whole site.
POLES = {"CH*OPX*P1": _station("CH*OPX*P1", "CH*OPX*POLE1"), "CH*OPX*P2": _station("CH*OPX*P2", "CH*OPX*POLE2")}
MERGED = next(iter(group_by_location(POLES).values()))


async def test_favorite_by_id_at_a_single_charge_point_site_is_confirmed(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    with (
        patch(FLOW + "async_fetch_station_by_id", return_value=LONE),
        patch(FLOW + "async_resolve_site", return_value=LONE_SITE),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E7"})
    assert result["step_id"] == "favorite_confirm"
    assert "CH*OPX*E7" in result["description_placeholders"]["what"]
    assert "Parkhaus Mitte" in result["description_placeholders"]["what"]
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_FAVORITE_NAME: " Büro "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*OPX*E7", CONF_FAVORITE_NAME: "Büro"}
    assert "Büro" in result["title"]


async def test_a_site_that_cannot_be_resolved_falls_back_to_the_charge_point(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    with patch(FLOW + "async_resolve_site", side_effect=OSError("down")):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E1"})
    assert result["step_id"] == "favorite_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["result"].unique_id == "favorite_CH*OPX*E1"
    assert "Parkhaus Mitte" in result["title"]  # no name given: the station's


async def test_unreachable_service_on_the_id_path(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    with patch(FLOW + "async_fetch_station_by_id", side_effect=OSError("down")):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E1"})
    assert (result["type"], result["errors"]) == (FlowResultType.FORM, {"base": "cannot_connect"})


async def test_a_site_id_pins_the_whole_site(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    with patch(FLOW + "async_fetch_station_location", return_value=STATIONS):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*S1"})
    assert result["step_id"] == "favorite_confirm"
    what = result["description_placeholders"]["what"]
    assert "Parkhaus Mitte" in what and "2" in what
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "CH*OPX*S1", CONF_FAVORITE_NAME: None,
    }


async def test_a_site_id_of_one_pole_is_widened_to_the_address(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    one_pole = {"CH*OPX*P1": POLES["CH*OPX*P1"]}
    with (
        patch(FLOW + "async_fetch_station_location", return_value=one_pole),
        patch(FLOW + "async_resolve_site", return_value=MERGED),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*POLE1"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_FAVORITE_NAME: "Markt"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_STATION_LOCATION_ID] == MERGED["location_id"]
    assert MERGED["location_id"].startswith("addr_")
    # No single site id covers both poles: the charge points are pinned.
    assert result["data"][CONF_STATION_LOCATION_EVSE_IDS] == ["CH*OPX*P1", "CH*OPX*P2"]


async def test_a_site_id_whose_surroundings_cannot_be_read(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    with (
        patch(FLOW + "async_fetch_station_location", return_value=STATIONS),
        patch(FLOW + "async_resolve_site", side_effect=OSError("down")),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*S1"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["result"].unique_id == "favorite_location_CH*OPX*S1"


async def test_a_charge_point_without_an_evse_id_cannot_be_a_favorite(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    nameless = {**LONE, "evse_id": None}
    with (
        patch(FLOW + "async_fetch_station_by_id", return_value=nameless),
        patch(FLOW + "async_resolve_site", return_value=None),
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "feature-1"})
        assert "?" in result["description_placeholders"]["what"]
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert (result["type"], result["step_id"], result["errors"]) == (FlowResultType.FORM, "favorite", {"base": "no_evse_id"})


async def test_a_single_charge_point_picked_near_a_location(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    result = await _mode(hass, MODE_FAVORITE)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_STATION_ID: "", CONF_LATITUDE: 46.95, CONF_LONGITUDE: 7.45, CONF_RADIUS_KM: 5}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E2", CONF_FAVORITE_NAME: "Zwei"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*OPX*E2", CONF_FAVORITE_NAME: "Zwei"}


async def test_reconfigure_a_favorite_to_another_charge_point(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN, unique_id="favorite_CH*OPX*E2", title="Fav",
        data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*OPX*E2", CONF_FAVORITE_NAME: None},
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_status", config_entry=entry, suggested_object_id="old_favorite")
    with patch("custom_components.ich_tanke_strom.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
        assert result["step_id"] == "favorite"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E1"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_FAVORITE_SCOPE: SCOPE_SINGLE})
        await hass.async_block_till_done()
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reconfigure_successful")
    assert (entry.unique_id, entry.data[CONF_STATION_ID]) == ("favorite_CH*OPX*E1", "CH*OPX*E1")
    # The sensor has the same unique id for the new charge point: its row,
    # and with it the entity id, stays.
    assert registry.async_get(old.entity_id) is not None


async def test_reconfigure_cannot_take_the_place_of_another_entry(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    MockConfigEntry(domain=DOMAIN, unique_id="favorite_CH*OPX*E1", title="One", data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*OPX*E1"}).add_to_hass(hass)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="favorite_CH*OPX*E2", title="Two", data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*OPX*E2"})
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STATION_ID: "CH*OPX*E1"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_FAVORITE_SCOPE: SCOPE_SINGLE})
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")
    assert entry.data[CONF_STATION_ID] == "CH*OPX*E2"


async def test_reconfigure_with_unchanged_values_keeps_the_entities(hass: HomeAssistant, enable_custom_integrations, fake_api) -> None:
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_RADIUS, CONF_LATITUDE: 46.948, CONF_LONGITUDE: 7.447, CONF_RADIUS_KM: 15.0}
    entry = MockConfigEntry(domain=DOMAIN, unique_id="radius_46.95_7.45_15.0", title="Radius", data=data)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    kept = registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_free", config_entry=entry)
    with patch("custom_components.ich_tanke_strom.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_LATITUDE: 46.948, CONF_LONGITUDE: 7.447, CONF_RADIUS_KM: 15})
        await hass.async_block_till_done()
    assert result["reason"] == "reconfigure_successful"
    assert registry.async_get(kept.entity_id) is not None
