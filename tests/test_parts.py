"""Smaller parts: what the reads skip, the site around a charge point,
opening hours in odd shapes, the price cache, the diagnostics download, the
conditions, and the behavior on a Home Assistant too old for triggers and
conditions."""
from __future__ import annotations

import importlib
import json
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.ich_tanke_strom import condition, coordinator, trigger
from custom_components.ich_tanke_strom.const import DOMAIN
from custom_components.ich_tanke_strom.coordinator import (
    group_by_location,
    icon_for_status,
    is_closed_all_day_today,
    is_open_now,
    weekly_opening_periods,
)
from custom_components.ich_tanke_strom.diagnostics import (
    MAX_ITEMS,
    MAX_TEXT,
    REDACTED,
    _compact,
    _coordinator_info,
    async_get_config_entry_diagnostics,
)
from custom_components.ich_tanke_strom.prices import PRICE_DATA_URL, get_price_cache

from .test_ocpi import BERN, mock_sources, wfs_feature
from .test_prices import COORD, PRICES, RADIUS, _Prices, _stations

ZURICH = ZoneInfo("Europe/Zurich")
MONDAY_NOON = datetime(2026, 11, 23, 12, 0, tzinfo=ZURICH)
MONDAY_NIGHT = datetime(2026, 11, 23, 23, 30, tzinfo=ZURICH)

# ----- reads ---------------------------------------------------------------------


def _unusable() -> list[dict]:
    """A charge point without a position, one without an EvseID and one whose record is broken."""
    no_place = {**wfs_feature("CH*AAA*E2*1", "Available"), "geometry": {"coordinates": None}}
    no_id = wfs_feature("CH*AAA*E3*1", "Available")
    no_id["properties"]["EvseID"] = None
    return [no_place, no_id]


async def test_radius_read_skips_what_it_cannot_use(hass: HomeAssistant, aioclient_mock) -> None:
    far = wfs_feature("CH*AAA*E9*9", "Available", lat=46.99, lon=7.50)  # in the corner of the bounding box, outside the circle
    broken = {"id": "broken", "geometry": {"coordinates": [7.447, 46.948]}, "properties": None}
    mock_sources(aioclient_mock, [wfs_feature("CH*AAA*E1*1", "Available"), far, _unusable()[0], broken], locations=[], status=[])
    stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert list(stations) == ["CH*AAA*E1*1"]


async def test_reads_by_id_skip_what_has_no_evse_id_or_position(hass: HomeAssistant, aioclient_mock) -> None:
    mock_sources(aioclient_mock, [wfs_feature("CH*AAA*E1*1", "Occupied"), *_unusable()], locations=[], status=[])
    assert list(await coordinator.async_fetch_stations_by_evse_ids(hass, ["CH*AAA*E1*1", "CH*AAA*E3*1"])) == ["CH*AAA*E1*1"]
    assert list(await coordinator.async_fetch_station_location(hass, "SITE-1")) == ["CH*AAA*E1*1"]


async def test_a_charge_point_without_a_position_is_not_found_by_its_id(hass: HomeAssistant, aioclient_mock) -> None:
    mock_sources(aioclient_mock, [_unusable()[0]], locations=[], status=[])
    assert await coordinator.async_fetch_station_by_id(hass, "CH*AAA*E2*1") is None


async def test_the_site_around_a_charge_point(hass: HomeAssistant, aioclient_mock) -> None:
    mock_sources(
        aioclient_mock,
        [wfs_feature("CH*AAA*E1*1", "Available"), wfs_feature("CH*AAA*E1*2", "Occupied", site="POLE-2")],
        locations=[], status=[],
    )
    station = {"evse_id": "CH*AAA*E1*1", "latitude": BERN[0], "longitude": BERN[1]}
    site = await coordinator.async_resolve_site(hass, station)
    # Two poles with an id each at one address: one site.
    assert (site["is_synthetic"], sorted(site["connectors"])) == (True, ["CH*AAA*E1*1", "CH*AAA*E1*2"])
    assert await coordinator.async_resolve_site(hass, {**station, "evse_id": "CH*ZZZ*E0"}) is None  # not in the data there
    assert await coordinator.async_resolve_site(hass, {"evse_id": "CH*AAA*E1*1", "latitude": None, "longitude": None}) is None
    assert await coordinator.async_resolve_site(hass, {"evse_id": None, "latitude": 46.9, "longitude": 7.4}) is None


def test_charge_points_without_an_address_are_never_merged() -> None:
    bare = {"status": "Available", "operator": "CH*AAA", "street": None, "postal_code": " ", "city": ""}
    groups = group_by_location({"E1": {**bare, "charging_station_id": "S1"}, "E2": {**bare, "charging_station_id": "S2"}})
    assert sorted(groups) == ["S1", "S2"]
    assert not any(group["is_synthetic"] for group in groups.values())


# ----- opening hours -------------------------------------------------------------


def test_opening_hours_in_odd_shapes() -> None:
    night = [{"on": "Monday", "Period": ["no period", {"begin": "soon", "end": "20:00"}, {"begin": "22:00", "end": "06:00"}]}]
    assert is_open_now(night, MONDAY_NIGHT) is True  # a period over midnight
    assert is_open_now(night, MONDAY_NOON) is False
    assert is_open_now(["no entry", {"on": "Tuesday", "Period": []}], MONDAY_NOON) is False
    assert is_open_now(7, MONDAY_NOON) is None  # nothing a schedule could be read from

    assert weekly_opening_periods(None) is None
    assert weekly_opening_periods(7) is None
    assert weekly_opening_periods(["no entry", {"on": "Someday", "Period": []}]) is None
    week = weekly_opening_periods([{"on": "Tuesday", "Period": [{"begin": "13:00", "end": "18:00"}, {"begin": "08:00"}, {"begin": "08:00", "end": "12:00"}]}])
    assert week == {1: ["08:00–12:00", "13:00–18:00"]}

    assert is_closed_all_day_today({"open_24h": True, "opening_times": night}, MONDAY_NOON) is False
    assert is_closed_all_day_today({"open_24h": False, "opening_times": []}, MONDAY_NOON) is False  # no schedule: unknown, not closed
    assert is_closed_all_day_today({"open_24h": False, "opening_times": night}, MONDAY_NOON) is False
    assert is_closed_all_day_today({"open_24h": False, "opening_times": night}, MONDAY_NOON + timedelta(days=1)) is True


def test_icon_per_status() -> None:
    assert [icon_for_status(s) for s in ("Available", "Occupied", "OutOfService", "Reserved", None)] == [
        "mdi:ev-station", "mdi:car-electric", "mdi:alert-circle-outline", "mdi:help-circle-outline", "mdi:help-circle-outline",
    ]


# ----- price cache ---------------------------------------------------------------

ROW = '<tr><td><a href="https://ladepreiskarte.ch/?stationids={ids}" target="_blank">Preis</a></td><td> {price} </td></tr>'
NO_IDS = '<tr><td><a href="https://ladepreiskarte.ch/" target="_blank">Preis</a></td><td>0.61 CHF/kWh</td></tr>'


async def test_price_cache_is_read_once_and_shared(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(PRICE_DATA_URL, json={"features": [
        {"id": "S1", "properties": {"description": ROW.format(ids="CH*A*E1,,CH*A*E2", price="0.55 CHF/kWh")}},
        {"properties": {"description": ROW.format(ids="CH*B*E9", price="0.49 CHF/kWh")}},  # no site id
        {"id": "S3", "properties": {"description": NO_IDS}},  # no charge point ids
    ]})
    cache = get_price_cache(hass)
    assert get_price_cache(hass) is cache
    await cache.async_ensure_fresh(hass)
    assert cache.lookup("CH*A*E2", None) == "0.55 CHF/kWh"
    assert cache.lookup("CH*B*E9", "unknown site") == "0.49 CHF/kWh"
    assert cache.lookup("unknown charge point", "S3") == "0.61 CHF/kWh"
    assert cache.lookup("unknown charge point", "unknown site") is None
    assert cache.lookup(None, None) is None
    await cache.async_ensure_fresh(hass)
    assert aioclient_mock.call_count == 1  # fresh for six hours


async def test_price_source_down_means_no_prices_and_no_retry_storm(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(PRICE_DATA_URL, status=500)
    cache = get_price_cache(hass)
    await cache.async_ensure_fresh(hass)  # never raises: prices are an extra
    assert cache.lookup("CH*A*E1", "S1") is None
    await cache.async_ensure_fresh(hass)
    assert aioclient_mock.call_count == 1


# ----- diagnostics ---------------------------------------------------------------


async def test_diagnostics_download_of_a_radius_entry(hass: HomeAssistant, enable_custom_integrations) -> None:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="radius", title="At home", data={**RADIUS, "name": "At home", "location": ""})
    entry.add_to_hass(hass)
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()),
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    result = await async_get_config_entry_diagnostics(hass, entry)
    text = json.dumps(result)  # the download is a JSON file
    assert "At home" not in text and "46.948" not in text
    assert (result["entry"]["title"], result["entry"]["unique_id"]) == (REDACTED, REDACTED)
    assert result["entry"]["data"]["latitude"] == REDACTED and result["entry"]["data"]["name"] == REDACTED
    assert result["entry"]["data"]["location"] == ""
    info = result["coordinators"]["coordinator"]
    assert (info["last_update_success"], info["last_exception"], info["update_interval_seconds"] > 0) == (True, None, True)
    assert info["data"]["count_total"] == 6
    entities = {e["entity_id"]: e for e in result["entities"]}
    markers = [e for entity_id, e in entities.items() if entity_id.startswith("geo_location.")]
    assert len(markers) == 5 and {m["state"] for m in markers} == {REDACTED}  # the state of a marker is a distance
    free = next(e for e in result["entities"] if e["unique_id"] == f"{entry.entry_id}_free")
    assert free["state"] == "4"


async def test_diagnostics_download_of_an_entry_that_is_not_loaded(hass: HomeAssistant, enable_custom_integrations) -> None:
    entry = MockConfigEntry(domain=DOMAIN, title="Test", data=RADIUS)
    entry.add_to_hass(hass)
    er.async_get(hass).async_get_or_create("sensor", DOMAIN, f"{entry.entry_id}_free", config_entry=entry)
    result = await async_get_config_entry_diagnostics(hass, entry)
    assert (result["entry"]["unique_id"], result["coordinators"]) == (None, {})
    assert [(e["state"], e["attributes"]) for e in result["entities"]] == [(None, None)]


def test_diagnostics_values_are_json_safe_and_short() -> None:
    @dataclass
    class _Point:
        latitude: float
        label: str

    assert _compact(_Point(46.9, "x")) == {"latitude": REDACTED, "label": "x"}
    assert _compact({"favorite_name": "Büro", 7: "seven"}) == {"favorite_name": REDACTED, "7": "seven"}
    assert _compact(datetime(2026, 4, 1, 12, tzinfo=timezone.utc)) == "2026-04-01T12:00:00+00:00"
    assert _compact(date(2026, 4, 1)) == "2026-04-01"
    assert _compact(timedelta(minutes=2)) == 120.0
    assert _compact((1, 2.5, True, None)) == [1, 2.5, True, None]
    assert _compact(b"raw") == "b'raw'"
    text = _compact("x" * (MAX_TEXT + 50))
    assert (len(text), text[-1]) == (MAX_TEXT + 1, "…")
    many = _compact(list(range(MAX_ITEMS + 5)))
    assert (len(many), many[-1]) == (MAX_ITEMS + 1, f"… 5 more ({MAX_ITEMS + 5} total)")
    keys = _compact({f"k{n}": n for n in range(MAX_ITEMS + 2)})
    assert (len(keys), keys["…"]) == (MAX_ITEMS + 1, f"2 more keys ({MAX_ITEMS + 2} total)")
    nested: dict = {}
    level = nested
    for _ in range(12):
        level["deeper"] = {}
        level = level["deeper"]
    assert "…" in json.dumps(_compact(nested), ensure_ascii=False)

    class _Coordinator:
        last_update_success = False
        last_exception = OSError("https://example.invalid/?key=secret")
        update_interval = None
        data = None

    assert _coordinator_info(_Coordinator()) == {
        "last_update_success": False, "last_exception": "OSError", "update_interval_seconds": None, "data": None,
    }


# ----- conditions ----------------------------------------------------------------


def _favorite(hass: HomeAssistant, platform: str = DOMAIN, name: str = "favorite", kind: str = "status") -> str:
    return er.async_get(hass).async_get_or_create("sensor", platform, f"entry_{name}_{kind}", suggested_object_id=name).entity_id


async def _passes(hass: HomeAssistant, name: str, entity_ids) -> list:
    calls = async_mock_service(hass, "test", name)
    assert await async_setup_component(hass, "automation", {"automation": {
        "alias": name, "trigger": {"trigger": "event", "event_type": "check_now"},
        "condition": {"condition": f"ich_tanke_strom.{name}", "target": {"entity_id": entity_ids}},
        "action": {"action": f"test.{name}"},
    }})
    await hass.async_block_till_done()
    assert hass.states.get(f"automation.{name}") is not None, "the automation was rejected"
    return calls


async def _check(hass: HomeAssistant, calls: list) -> bool:
    before = len(calls)
    hass.bus.async_fire("check_now")
    await hass.async_block_till_done()
    return len(calls) > before


async def test_condition_favorite_available_ignores_other_entities(hass: HomeAssistant, enable_custom_integrations) -> None:
    assert set(await condition.async_get_conditions(hass)) == {"is_favorite_available", "is_favorite_occupied"}
    favorite = _favorite(hass)
    foreign = _favorite(hass, "another_integration", "foreign")
    price = _favorite(hass, name="price", kind="price")  # ours, but not a status
    hass.states.async_set(favorite, "Occupied", {"site_status": "occupied"})
    hass.states.async_set(foreign, "Available", {"site_status": "available"})
    hass.states.async_set(price, "0.5 CHF/kWh", {"site_status": "available"})
    calls = await _passes(hass, "is_favorite_available", [favorite, foreign, price])
    assert await _check(hass, calls) is False
    hass.states.async_set(favorite, "Available", {"site_status": "available"})
    assert await _check(hass, calls) is True


async def test_condition_favorite_occupied(hass: HomeAssistant, enable_custom_integrations) -> None:
    site = _favorite(hass, name="site", kind="available")  # the summary sensor of a favorite site
    hass.states.async_set(site, "2", {"site_status": "available"})
    calls = await _passes(hass, "is_favorite_occupied", site)
    assert await _check(hass, calls) is False
    hass.states.async_set(site, "0", {"site_status": "occupied"})
    assert await _check(hass, calls) is True


# ----- an older Home Assistant ---------------------------------------------------


@pytest.mark.parametrize(("module", "attribute"), [(trigger, "TRIGGERS"), (condition, "CONDITIONS")])
def test_old_home_assistant_offers_nothing_and_still_loads(monkeypatch, module, attribute: str) -> None:
    try:
        monkeypatch.setitem(sys.modules, "homeassistant.helpers.automation", None)  # the import fails
        assert getattr(importlib.reload(module), attribute) == {}
    finally:
        monkeypatch.undo()
        assert getattr(importlib.reload(module), attribute)
