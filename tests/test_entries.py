"""Complete entries, from setup to unload: a radius overview with its
filters, map markers and per-plug sensors, a favorite charge point and a
favorite site whose charge points come and go. The reads from
ich-tanke-strom.ch are faked."""
from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_MIN_POWER_KW,
    CONF_OPERATOR,
    CONF_PLUG_TYPE,
    CONF_PLUG_TYPE_SENSORS,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_EVSE_IDS,
    CONF_STATION_LOCATION_ID,
    CONF_STATUS,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
    FILTER_ALL,
    STATUS_AVAILABLE,
    STATUS_OCCUPIED,
)
from custom_components.ich_tanke_strom.localization import localized_site_status, localized_status, t

from .test_prices import CCS, COORD, PRICES, RADIUS, _Prices, _station, _stations

CHADEMO = "CHAdeMO"
WEEK = [
    *({"on": day, "Period": [{"begin": "08:00", "end": "20:00"}]} for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")),
    {"on": "Saturday", "Period": [{"begin": "07:30", "end": "12:00"}, {"begin": "13:00", "end": "18:00"}]},
]


def _entity_id(hass: HomeAssistant, domain: str, entry: MockConfigEntry, part: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{entry.entry_id}_{part}")
    assert entity_id is not None, f"no {domain} for {part}"
    return entity_id


def _state(hass: HomeAssistant, domain: str, entry: MockConfigEntry, part: str) -> State | None:
    return hass.states.get(_entity_id(hass, domain, entry, part))


def _marker(hass: HomeAssistant, entry: MockConfigEntry, site: str) -> State | None:
    entity_id = er.async_get(hass).async_get_entity_id("geo_location", DOMAIN, f"{DOMAIN}_loc_{entry.entry_id}_{site}")
    return hass.states.get(entity_id) if entity_id else None


async def _setup(hass: HomeAssistant, data: dict, **kwargs) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=kwargs.pop("unique_id", "test"), title="Test", data=data, **kwargs)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _radius_stations() -> dict[str, dict]:
    """The sites of test_prices plus the odd ones a map has to label."""
    stations = _stations()
    stations["E7"] = {**_station("E7", "S-SHOP", "Einkaufszentrum", "Ladenweg 2", status="OutOfService", distance=3.0), "open_24h": False}
    stations["E8"] = _station("E8", "S-BROKEN", "Defekt", "Werkstrasse 5", status="OutOfService", distance=5.0)
    stations["E9"] = _station("E9", "S-BROKEN", "Defekt", "Werkstrasse 5", status="OutOfService", distance=5.0)
    stations["E10"] = {**_station("E10", "S-ODD", None, "Feldweg 8", status="Reserved", distance=6.0), "operator": None, "plugs": [CHADEMO]}
    never_open = [{"on": day, "Period": [{"begin": "12:00", "end": "12:00"}]} for day in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")]
    stations["E11"] = {**_station("E11", "S-NIGHT", "Nachts zu", "Ladenweg 4", status="OutOfService", distance=7.0), "open_24h": False, "opening_times": never_open}
    stations["E12"] = {**_station("E12", "S-PAIR", "Zwei defekt", "Ladenweg 6", status="OutOfService", distance=8.0), "open_24h": None}
    stations["E13"] = {**_station("E13", "S-PAIR", "Zwei defekt", "Ladenweg 6", status="OutOfService", distance=8.0), "open_24h": None}
    return stations


# ----- radius overview -----------------------------------------------------------


async def test_radius_entry_with_its_filters(hass: HomeAssistant, enable_custom_integrations) -> None:
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _radius_stations()),
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        entry = await _setup(hass, RADIUS)
        assert entry.state is ConfigEntryState.LOADED
        suffix = entry.entry_id[-4:].lower()
        free = _state(hass, "sensor", entry, "free")
        assert (free.entity_id, free.state) == (f"sensor.charging_stations_available_15km_{suffix}", "4")

        # minimum power, as a number entity
        number = _entity_id(hass, "number", entry, "min_power_kw")
        assert number == f"number.charging_stations_min_power_kw_15km_{suffix}"
        assert hass.states.get(number).state == "0.0"
        await hass.services.async_call("number", "set_value", {"entity_id": number, "value": 50}, blocking=True)
        await _refresh(hass, entry)
        assert entry.options[CONF_MIN_POWER_KW] == 50.0
        assert hass.states.get(number).state == "50.0"
        assert _state(hass, "sensor", entry, "free").state == "3"  # the 22 kW site is out

        # plug type
        plug = _entity_id(hass, "select", entry, "plug_type")
        everything = t("option_all", hass)
        assert hass.states.get(plug).attributes["options"] == [everything, CCS, CHADEMO]
        assert hass.states.get(plug).state == everything
        await hass.services.async_call("select", "select_option", {"entity_id": plug, "option": CHADEMO}, blocking=True)
        await _refresh(hass, entry)
        assert entry.options[CONF_PLUG_TYPE] == CHADEMO
        assert (hass.states.get(plug).state, _state(hass, "sensor", entry, "free").state) == (CHADEMO, "0")
        await hass.services.async_call("select", "select_option", {"entity_id": plug, "option": everything}, blocking=True)
        await _refresh(hass, entry)
        assert entry.options[CONF_PLUG_TYPE] == FILTER_ALL

        # status
        status = _entity_id(hass, "select", entry, "status")
        _, only_free, only_occupied = hass.states.get(status).attributes["options"]
        for option, stored in ((only_free, STATUS_AVAILABLE), (only_occupied, STATUS_OCCUPIED), (everything, FILTER_ALL)):
            await hass.services.async_call("select", "select_option", {"entity_id": status, "option": option}, blocking=True)
            await _refresh(hass, entry)
            assert entry.options[CONF_STATUS] == stored
            assert hass.states.get(status).state == option

        # operator
        operator = _entity_id(hass, "select", entry, "operator")
        assert hass.states.get(operator).attributes["options"] == [everything, "CH*FAST", "CH*OPX"]
        await hass.services.async_call("select", "select_option", {"entity_id": operator, "option": "CH*FAST"}, blocking=True)
        await _refresh(hass, entry)
        assert entry.options[CONF_OPERATOR] == "CH*FAST"
        assert (hass.states.get(operator).state, _state(hass, "sensor", entry, "free").state) == ("CH*FAST", "1")
        await hass.services.async_call("select", "select_option", {"entity_id": operator, "option": everything}, blocking=True)
        await _refresh(hass, entry)
        assert (entry.options[CONF_OPERATOR], hass.states.get(operator).state) == (FILTER_ALL, everything)


async def test_map_markers_one_per_site(hass: HomeAssistant, enable_custom_integrations) -> None:
    stations = _radius_stations()
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: {k: dict(v) for k, v in stations.items()}) as fetch,
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        entry = await _setup(hass, RADIUS)
        registry = er.async_get(hass)
        markers = [e for e in er.async_entries_for_config_entry(registry, entry.entry_id) if e.domain == "geo_location"]
        assert len(markers) == 10  # thirteen charge points at ten sites
        assert all(e.hidden_by is er.RegistryEntryHider.INTEGRATION for e in markers)

        mitte = _marker(hass, entry, "S-MITTE")  # one of two free
        assert mitte.state == "1.0"
        assert mitte.attributes["status"] == t("map_label_free", hass, free=1, total=2)
        assert (mitte.attributes["count_available"], mitte.attributes["count_total"]) == (1, 2)
        assert (mitte.attributes["max_power_kw"], mitte.attributes["plug_types"]) == (150, [CCS])
        assert (mitte.attributes["price"], mitte.attributes["icon"]) == ("0.55 CHF/kWh", "mdi:ev-station")
        assert "150kW" in mitte.attributes["friendly_name"] and "Parkhaus Mitte" in mitte.attributes["friendly_name"]

        full = _marker(hass, entry, "S-FULL")  # a single occupied charge point
        assert (full.attributes["status"], full.attributes["icon"]) == (localized_status("Occupied", hass), "mdi:car-electric")
        shop = _marker(hass, entry, "S-SHOP")  # out of service, opening hours not known: not "closed"
        assert (shop.attributes["status"], shop.attributes["icon"]) == (localized_status("OutOfService", hass), "mdi:alert-circle-outline")
        night = _marker(hass, entry, "S-NIGHT")  # out of service outside its opening hours: closed
        assert night.attributes["status"] == localized_site_status("closed", hass)
        pair = _marker(hass, entry, "S-PAIR")  # two broken charge points, opening hours not known
        assert pair.attributes["status"] == localized_site_status("out_of_service", hass)
        broken = _marker(hass, entry, "S-BROKEN")  # everything out of service at a 24 h site
        assert broken.attributes["status"] == localized_site_status("out_of_service", hass)
        odd = _marker(hass, entry, "S-ODD")  # a status the map has no picture for, no operator, no name
        assert (odd.attributes["icon"], odd.attributes["operator"]) == ("mdi:help-circle-outline", t("unknown_operator", hass))
        assert "Bern" in odd.attributes["friendly_name"]

        # A charge point becomes free: the label follows without a new entity.
        stations["E2"]["status"] = "Available"
        await _refresh(hass, entry)
        assert _marker(hass, entry, "S-MITTE").attributes["status"] == t("map_label_free", hass, free=2, total=2)

        # The source fails: the markers go unavailable, like the sensors.
        fetch.side_effect = OSError("down")
        await _refresh(hass, entry)
        assert _marker(hass, entry, "S-MITTE").state == "unavailable"
        assert _state(hass, "sensor", entry, "free").state == "unavailable"
        fetch.side_effect = lambda *args: {k: dict(v) for k, v in stations.items()}
        await _refresh(hass, entry)
        assert _marker(hass, entry, "S-MITTE").state == "1.0"

        # A site that no longer passes the filters loses its marker, not its registry row.
        hass.config_entries.async_update_entry(entry, options={CONF_MIN_POWER_KW: 50})
        await _refresh(hass, entry)
        assert _marker(hass, entry, "S-SLOW") is None
        assert registry.async_get_entity_id("geo_location", DOMAIN, f"{DOMAIN}_loc_{entry.entry_id}_S-SLOW") is not None
        assert _marker(hass, entry, "S-MITTE") is not None


async def test_only_the_nearest_sites_get_a_marker(hass: HomeAssistant, enable_custom_integrations) -> None:
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
        patch("custom_components.ich_tanke_strom.geo_location.MAX_MAP_MARKERS", 2),
    ):
        entry = await _setup(hass, RADIUS)
    assert _marker(hass, entry, "S-NOPRICE") is not None and _marker(hass, entry, "S-FULL") is not None  # 0.2 and 0.5 km
    assert _marker(hass, entry, "S-MITTE") is None
    assert _state(hass, "sensor", entry, "free").state == "4"  # the count covers every site


async def test_markers_of_older_versions_are_migrated(hass: HomeAssistant, enable_custom_integrations) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test", title="Test", data=RADIUS)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    scoped = f"{DOMAIN}_loc_{entry.entry_id}_"
    per_connector = registry.async_get_or_create("geo_location", DOMAIN, "feature-old-1", config_entry=entry, suggested_object_id="old_connector")
    unscoped = registry.async_get_or_create("geo_location", DOMAIN, f"{DOMAIN}_loc_S-MITTE", config_entry=entry, suggested_object_id="mitte_kept")
    registry.async_get_or_create("geo_location", DOMAIN, f"{scoped}S-WEST", config_entry=entry, suggested_object_id="west_new")
    duplicate = registry.async_get_or_create("geo_location", DOMAIN, f"{DOMAIN}_loc_S-WEST", config_entry=entry, suggested_object_id="west_old")
    registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_free", config_entry=entry, suggested_object_id="kept_sensor")
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert registry.async_get(per_connector.entity_id) is None  # one marker per connector: gone
    assert registry.async_get(duplicate.entity_id) is None  # its migrated twin exists already
    assert registry.async_get(unscoped.entity_id).unique_id == f"{scoped}S-MITTE"  # same entity id, new unique id
    assert hass.states.get("geo_location.mitte_kept") is not None
    assert hass.states.get("geo_location.west_new") is not None
    assert hass.states.get("sensor.kept_sensor").state == "4"


async def test_plug_type_sensors_follow_the_configure_dialog(hass: HomeAssistant, enable_custom_integrations) -> None:
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _radius_stations()),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        entry = await _setup(hass, RADIUS, options={CONF_MIN_POWER_KW: 50.0, CONF_PLUG_TYPE: CHADEMO})
        registry = er.async_get(hass)
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_free_ccs2") is None

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "init")
        result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_PLUG_TYPE_SENSORS: [CCS, "Type 2 Outlet"]})
        await hass.async_block_till_done()
        assert result["type"] is FlowResultType.CREATE_ENTRY
        # The live filters stored by the number and select entities survive the dialog.
        assert entry.options == {CONF_MIN_POWER_KW: 50.0, CONF_PLUG_TYPE: CHADEMO, CONF_PLUG_TYPE_SENSORS: [CCS, "Type 2 Outlet"]}

        ccs = _state(hass, "sensor", entry, "free_ccs2")
        assert ccs.entity_id == f"sensor.charging_stations_available_15km_{entry.entry_id[-4:].lower()}_ccs2"
        # Free CCS charge points from 50 kW: the plug-type filter of the map (CHAdeMO) does not count here.
        assert (ccs.state, ccs.attributes["plug_type"]) == ("3", CCS)
        outlet = _state(hass, "sensor", entry, "free_type2_outlet")  # a plug type no site here has
        assert (outlet.state, outlet.attributes["plug_type"]) == ("0", "Type 2 Outlet")

        # Deselected again: the sensor and its registry row go.
        result = await hass.config_entries.options.async_init(entry.entry_id)
        await hass.config_entries.options.async_configure(result["flow_id"], {CONF_PLUG_TYPE_SENSORS: ["Type 2 Outlet"]})
        await hass.async_block_till_done()
        assert registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_free_ccs2") is None
        assert hass.states.get(ccs.entity_id) is None
        assert _state(hass, "sensor", entry, "free_type2_outlet") is not None


async def test_a_disabled_plug_type_sensor_can_be_deselected(hass: HomeAssistant, enable_custom_integrations, caplog) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Test", data=RADIUS, options={CONF_PLUG_TYPE_SENSORS: [CCS]})
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    unique_id = f"{entry.entry_id}_free_ccs2"
    registry.async_get_or_create("sensor", DOMAIN, unique_id, config_entry=entry, disabled_by=er.RegistryEntryDisabler.USER)
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        hass.config_entries.async_update_entry(entry, options={CONF_PLUG_TYPE_SENSORS: []})
        await hass.async_block_till_done()
    assert registry.async_get_entity_id("sensor", DOMAIN, unique_id) is None
    assert "Traceback" not in caplog.text


async def test_radius_entry_survives_a_card_that_cannot_be_served_and_unloads(hass: HomeAssistant, enable_custom_integrations) -> None:
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()) as fetch,
        patch(COORD + "get_price_cache", return_value=_Prices({})),
        patch("custom_components.ich_tanke_strom.async_serve_card", side_effect=RuntimeError("no http")),
    ):
        entry = await _setup(hass, RADIUS)
        assert entry.state is ConfigEntryState.LOADED

        fetch.side_effect = OSError("down")
        for _ in range(3):
            await _refresh(hass, entry)
        issues = ir.async_get(hass)
        assert issues.async_get_issue(DOMAIN, f"unreachable_{entry.entry_id}") is not None
        ir.async_create_issue(
            hass, "other_domain", f"unreachable_{entry.entry_id}", is_fixable=False,
            severity=ir.IssueSeverity.WARNING, translation_key="unreachable",
        )
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert issues.async_get_issue(DOMAIN, f"unreachable_{entry.entry_id}") is None
    assert issues.async_get_issue("other_domain", f"unreachable_{entry.entry_id}") is not None
    assert _state(hass, "sensor", entry, "free").state == "unavailable"


async def test_setup_is_retried_while_the_source_is_down(hass: HomeAssistant, enable_custom_integrations) -> None:
    with patch(COORD + "async_fetch_stations", side_effect=OSError("down")):
        entry = await _setup(hass, RADIUS)
    assert entry.state is ConfigEntryState.SETUP_RETRY


# ----- favorite charge point -----------------------------------------------------


async def test_favorite_charge_point(hass: HomeAssistant, enable_custom_integrations) -> None:
    station = {**_station("E1", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1"), "open_24h": False, "opening_times": WEEK}
    answer: dict = {"station": station}
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "E1", CONF_FAVORITE_NAME: None}
    with (
        patch(COORD + "async_fetch_station_by_id", side_effect=lambda hass, evse_id: answer["station"] and dict(answer["station"])),
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        entry = await _setup(hass, data)
        suffix = entry.entry_id[-4:].lower()
        status = _state(hass, "sensor", entry, "status")
        assert status.entity_id == f"sensor.charging_station_favorite_parkhaus_mitte_{suffix}"  # named after the station
        assert status.attributes["status_raw"] == "Available"
        # Monday to Friday share their hours and are shown as one range; Sunday is closed and left out.
        hours = status.attributes["opening_hours"]
        assert hours.count(" · ") == 1 and "08:00–20:00" in hours and "07:30–12:00, 13:00–18:00" in hours
        assert status.attributes["opening_hours_text"] == hours
        assert _state(hass, "sensor", entry, "power").state == "150"
        assert _state(hass, "sensor", entry, "price").state == "0.55 CHF/kWh"

        answer["station"] = {**station, "open_24h": True, "opening_times": []}
        await _refresh(hass, entry)
        assert _state(hass, "sensor", entry, "status").attributes["opening_hours"] == t("opening_24h", hass)

        answer["station"] = {**station, "open_24h": None, "opening_times": []}  # no schedule published
        await _refresh(hass, entry)
        attributes = _state(hass, "sensor", entry, "status").attributes
        assert (attributes["opening_hours"], attributes["opening_hours_text"]) == (None, t("opening_unknown", hass))

        # The charge point disappears from the data: a repair notice at once, not after three tries.
        answer["station"] = None
        await _refresh(hass, entry)
        issues = ir.async_get(hass)
        assert _state(hass, "sensor", entry, "status").state == "unavailable"
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is not None

        answer["station"] = station
        await _refresh(hass, entry)
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is None
        assert _state(hass, "sensor", entry, "status").attributes["status_raw"] == "Available"

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "no_options")


# ----- favorite site -------------------------------------------------------------


async def test_favorite_site_follows_its_charge_points(hass: HomeAssistant, enable_custom_integrations) -> None:
    site = {
        "E1": _station("E1", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1"),
        "E2": _station("E2", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1", status="Occupied"),
    }
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S-MITTE", CONF_FAVORITE_NAME: "Mitte"}
    with (
        patch(COORD + "async_fetch_station_location", side_effect=lambda hass, location_id: {k: dict(v) for k, v in site.items()}),
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        entry = await _setup(hass, data)
        registry = er.async_get(hass)
        stem = f"sensor.charging_station_favorite_location_mitte_{entry.entry_id[-4:].lower()}"
        summary = _state(hass, "sensor", entry, "available")
        assert (summary.entity_id, summary.state, summary.attributes["count_total"]) == (stem, "1", 2)
        assert [c["evse_id"] for c in summary.attributes["connectors"]] == ["E1", "E2"]
        assert hass.states.get(f"{stem}_connector_2_status").attributes["status_raw"] == "Occupied"
        assert hass.states.get(f"{stem}_connector_2_power_kw").state == "150"
        assert _state(hass, "sensor", entry, "available_ccs2").state == "1"

        # A CHAdeMO charge point is added, the second CCS one is taken away.
        site["E3"] = {**_station("E3", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1"), "plugs": [CHADEMO]}
        del site["E2"]
        await _refresh(hass, entry)
        assert hass.states.get(f"{stem}_connector_2_status") is None  # E2's sensors are gone
        assert registry.async_get(f"{stem}_connector_2_status") is not None  # its registry row is kept
        assert _state(hass, "sensor", entry, "E3_status") is not None
        assert _state(hass, "sensor", entry, "available_chademo").state == "1"
        assert _state(hass, "sensor", entry, "available").state == "2"

        # The CHAdeMO charge point goes again: no CHAdeMO count without a CHAdeMO plug.
        del site["E3"]
        await _refresh(hass, entry)
        chademo = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_available_chademo")
        assert hass.states.get(chademo) is None
        assert _state(hass, "sensor", entry, "available_ccs2").state == "1"

        # The whole site disappears from the data.
        site.clear()
        await _refresh(hass, entry)
        assert _state(hass, "sensor", entry, "available").state == "unavailable"
        assert ir.async_get(hass).async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is not None

        entry.runtime_data.async_set_updated_data({})  # nothing known at all
        await hass.async_block_till_done()
        summary = _state(hass, "sensor", entry, "available")
        assert summary.state == "0" and "connectors" not in summary.attributes
        assert hass.states.get(f"{stem}_connector_1_status") is None


async def test_favorite_site_merged_by_address(hass: HomeAssistant, enable_custom_integrations) -> None:
    """Two poles with an id each at one address: the site is pinned by its
    charge points, since no single site id covers it."""
    poles = {
        "P1": _station("P1", "POLE-1", "Supermarkt", "Dorfstrasse 3"),
        "P2": _station("P2", "POLE-2", "Supermarkt", "Dorfstrasse 3", status="Occupied"),
        "X9": _station("X9", "ELSEWHERE", "Anderswo", "Seeweg 1"),
    }
    data = {
        CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "addr_0123456789ab",
        CONF_STATION_LOCATION_EVSE_IDS: ["P1", "P2"], CONF_FAVORITE_NAME: None,
    }
    with (
        patch(COORD + "async_fetch_stations_by_evse_ids", return_value=poles) as fetch,
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        entry = await _setup(hass, data)
    assert fetch.call_args.args[1] == ["P1", "P2"]
    summary = _state(hass, "sensor", entry, "available")
    assert "supermarkt" in summary.entity_id  # named after the site
    assert (summary.state, summary.attributes["count_total"]) == ("1", 2)
    assert [c["evse_id"] for c in summary.attributes["connectors"]] == ["P1", "P2"]


# ----- markers of sites that are gone -------------------------------------------


def _marker_row(registry: er.EntityRegistry, entry: MockConfigEntry, site: str, name: str) -> str:
    return registry.async_get_or_create(
        "geo_location", DOMAIN, f"{DOMAIN}_loc_{entry.entry_id}_{site}", config_entry=entry, suggested_object_id=name
    ).entity_id


async def test_markers_of_sites_that_left_the_source_are_removed_at_setup(hass: HomeAssistant, enable_custom_integrations) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test", title="Test", data=RADIUS, options={CONF_MIN_POWER_KW: 50})
    entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, unique_id="other", title="Other", data=RADIUS, disabled_by=ConfigEntryDisabler.USER)
    other.add_to_hass(hass)
    registry = er.async_get(hass)
    gone = _marker_row(registry, entry, "S-GONE", "gone")
    old_source = _marker_row(registry, entry, "CHOPXE000123", "old_source")
    filtered_out = _marker_row(registry, entry, "S-SLOW", "slow")  # still in the radius, hidden by the power filter
    shown = _marker_row(registry, entry, "S-MITTE", "mitte")
    foreign = _marker_row(registry, other, "S-GONE", "gone_elsewhere")
    sensor = registry.async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_free_gone", config_entry=entry).entity_id
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert registry.async_get(gone) is None
    assert registry.async_get(old_source) is None
    assert registry.async_get(filtered_out) is not None
    assert hass.states.get(shown).state == "1.0"
    assert registry.async_get(foreign) is not None  # another entry's marker
    assert registry.async_get(sensor) is not None  # not a marker
    assert not [state for state in hass.states.async_all("geo_location") if state.attributes.get("restored") and state.entity_id in (gone, old_source)]


async def test_markers_stay_when_the_first_answer_is_empty(hass: HomeAssistant, enable_custom_integrations) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test", title="Test", data=RADIUS)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    kept = _marker_row(registry, entry, "S-MITTE", "mitte")
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: {}),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert registry.async_get(kept) is not None
