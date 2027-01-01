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
from custom_components.ich_tanke_strom.prices import (
    TARIFFS_URL,
    annotate_prices,
    get_price_cache,
    price_parts,
    tariff_text,
)

from .test_ocpi import (
    BERN,
    LOCATIONS_URL,
    STATUS_URL,
    evse,
    location,
    mock_sources,
    ocpi_answer,
    wfs_feature,
)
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

def tariff(tariff_id: str, elements: list[dict], kind: str | None = "AD_HOC_PAYMENT", **extra) -> dict:
    out = {"country_code": "CH", "party_id": "AAA", "id": tariff_id, "currency": "CHF", "elements": elements,
           "tax_included": "NO", **extra}
    if kind:
        out["type"] = kind
    return out


def element(restrictions: dict | None = None, **prices) -> dict:
    """element(ENERGY=0.444033, TIME=27.75) with the Swiss rate on every component."""
    out = {"price_components": [{"type": kind, "price": price, "step_size": 1, "vat": 8.1} for kind, price in prices.items()]}
    if restrictions:
        out["restrictions"] = restrictions
    return out


NOON = datetime(2026, 12, 18, 12, 0, tzinfo=ZoneInfo("Europe/Zurich"))  # a Friday


def test_a_net_tariff_is_shown_as_a_driver_pays_it() -> None:
    assert tariff_text(tariff("T", [element(ENERGY=0.444033)]), NOON) == "0.48 CHF/kWh"
    # The time fee is priced per hour; here it starts after the first hour.
    after_an_hour = tariff("T", [element(ENERGY=0.6383), element({"min_duration": 3600}, TIME=27.75208)])
    text = tariff_text(after_an_hour, NOON)
    assert text == "0.69 CHF/kWh + 0.50 CHF/Min (> 1h)"
    assert price_parts(text) == {"per_kwh": 0.69, "per_minute": 0.5, "per_minute_after_minutes": 60, "per_session": None,
                                 "parking_per_minute": None, "parking_after_minutes": None}
    # A free first period, then the fee; and a fee per session.
    free_first = tariff("T", [element({"max_duration": 2700}, TIME=0), element(TIME=5.55042, ENERGY=0.4625, FLAT=0.925069)])
    assert tariff_text(free_first, NOON) == "0.50 CHF/kWh + 0.10 CHF/Min (> 45 min) + 1 CHF/charge"


def test_a_parking_fee_is_shown_per_minute_and_marked() -> None:
    assert tariff_text(tariff("T", [element(ENERGY=0.555042, PARKING_TIME=11.1)]), NOON) == "0.60 CHF/kWh + parking 0.20 CHF/Min"
    # It starts later: by its own restriction, or after a free first period.
    later = tariff("T", [element(ENERGY=0.555042), element({"min_duration": 1800}, PARKING_TIME=4.625)])
    text = tariff_text(later, NOON)
    assert text == "0.60 CHF/kWh + parking 0.08 CHF/Min (> 30 min)"
    assert (price_parts(text)["parking_per_minute"], price_parts(text)["parking_after_minutes"]) == (0.08, 30)
    assert price_parts(text)["per_minute"] is None  # not mistaken for the fee while charging
    free_first = tariff("T", [element({"max_duration": 3600}, PARKING_TIME=0), element(ENERGY=0.555042, PARKING_TIME=5.55042)])
    assert tariff_text(free_first, NOON) == "0.60 CHF/kWh + parking 0.10 CHF/Min (> 1h)"
    # Both fees side by side; a parking fee of nothing or on its own gives no extra text.
    both = tariff("T", [element(ENERGY=0.6383, TIME=27.75208, PARKING_TIME=13.87604)])
    assert price_parts(tariff_text(both, NOON)) == {"per_kwh": 0.69, "per_minute": 0.5, "per_minute_after_minutes": None,
                                                    "per_session": None, "parking_per_minute": 0.25, "parking_after_minutes": None}
    assert tariff_text(tariff("T", [element(ENERGY=0.555042, PARKING_TIME=0.1)]), NOON) == "0.60 CHF/kWh"
    assert tariff_text(tariff("T", [element(PARKING_TIME=11.1)]), NOON) is None


def test_how_operators_declare_vat() -> None:
    no_rate = {"price_components": [{"type": "ENERGY", "price": 0.4643, "step_size": 1}]}
    with_rate = {"price_components": [{"type": "ENERGY", "price": 0.6383, "step_size": 1, "vat": 8.1}]}
    assert tariff_text(tariff("T", [no_rate]), NOON) == "0.50 CHF/kWh"  # "NO" without a rate: the standard rate
    assert tariff_text(tariff("T", [with_rate], tax_included="N/A"), NOON) == "0.69 CHF/kWh"  # a rate: net as well
    assert tariff_text(tariff("T", [no_rate], tax_included="N/A"), NOON) == "0.46 CHF/kWh"  # neither: as delivered
    assert tariff_text(tariff("T", [with_rate], tax_included="YES"), NOON) == "0.64 CHF/kWh"


def test_the_price_valid_right_now_is_shown() -> None:
    by_day = tariff("T", [
        element({"start_time": "08:00", "end_time": "20:00", "day_of_week": ["MONDAY", "FRIDAY"]}, ENERGY=0.555042),
        element({"start_time": "22:00", "end_time": "06:00"}, ENERGY=0.277521),
        element({"min_power": 150}, ENERGY=0.740056),  # a tier by charging speed: not known here
        element(ENERGY=0.370028),
    ])
    assert tariff_text(by_day, NOON) == "0.60 CHF/kWh"
    assert tariff_text(by_day, NOON.replace(hour=23)) == "0.30 CHF/kWh"  # over midnight
    assert tariff_text(by_day, NOON.replace(hour=5)) == "0.30 CHF/kWh"
    assert tariff_text(by_day, NOON.replace(hour=21)) == "0.40 CHF/kWh"
    assert tariff_text(by_day, NOON.replace(day=19)) == "0.40 CHF/kWh"  # Saturday
    seasonal = tariff("T", [element({"start_date": "2027-01-01", "end_date": "2027-02-01"}, ENERGY=0.9), element(ENERGY=0.5)])
    assert tariff_text(seasonal, NOON) == "0.54 CHF/kWh"
    assert tariff_text(seasonal, NOON.replace(year=2027, month=1, day=15)) == "0.97 CHF/kWh"


def test_tariffs_that_give_no_price() -> None:
    assert tariff_text(tariff("T", [element(ENERGY=0.5)], currency="EUR"), NOON) is None
    assert tariff_text(tariff("T", [element(ENERGY=0.5)], start_date_time="2027-01-01T00:00:00Z"), NOON) is None
    assert tariff_text(tariff("T", [element(ENERGY=0.5)], end_date_time="2026-12-01T00:00:00Z"), NOON) is None
    assert tariff_text(tariff("T", [element(FLAT=0)]), NOON) is None  # no amount at all
    assert tariff_text(tariff("T", [element(ENERGY=0), "broken", {"price_components": [{"type": "ENERGY"}]}]), NOON) is None
    assert tariff_text(tariff("T", [element({"min_duration": 600}, ENERGY=0.5)]), NOON) is None  # only later in a session


def priced_evse(uid: str, evse_id: str, *tariff_ids: str, **extra) -> dict:
    out = evse(uid, evse_id, **extra)
    out["connectors"][0]["tariff_ids"] = list(tariff_ids)
    out["connectors"].append("broken")
    return out


PRICED = [location("L1", "46.948", "7.447", [
    priced_evse("u1", "CH*AAA*E1*1", "CONTRACT", "ADHOC"),
    priced_evse("u2", "CH*AAA*E1*2", "CONTRACT"),
    priced_evse("u3", "FR*073*X", "EURO", "ADHOC", "ADHOC", physical_reference="CH*AAA*E1*3"),
    priced_evse("u4", "CH*AAA*E1*4", "GONE"),
])]
TARIFFS = [
    tariff("ADHOC", [element(ENERGY=0.444033)]),
    tariff("CONTRACT", [element(ENERGY=0.3)], kind="REGULAR"),
    tariff("EURO", [element(ENERGY=0.3)], currency="EUR"),
    tariff("UNTYPED", [element(ENERGY=0.3)], kind=None),
    "broken",
]


async def test_prices_come_from_the_ad_hoc_tariffs_and_are_read_once(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(PRICED))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([]))
    aioclient_mock.get(TARIFFS_URL, text=ocpi_answer(TARIFFS))
    cache = get_price_cache(hass)
    assert get_price_cache(hass) is cache
    assert cache.lookup("CH*AAA*E1*1") is None  # nothing read yet
    await cache.async_ensure_fresh(hass)
    assert cache.tariffs == 2  # the two ad-hoc ones; contract and untyped tariffs are not prices
    assert cache.lookup("CH*AAA*E1*1") == "0.48 CHF/kWh"
    assert cache.lookup("CHAAAE1*1", "any site") == "0.48 CHF/kWh"  # ids are compared without separators
    assert cache.lookup("CH*AAA*E1*2") is None  # a contract tariff only
    assert cache.lookup("CH*AAA*E1*3") == "0.48 CHF/kWh"  # found by the printed id; the euro tariff is skipped
    assert cache.lookup("CH*AAA*E1*4") is None  # names a tariff that is not delivered
    assert cache.lookup("unknown charge point") is None
    assert cache.lookup(None) is None
    calls = aioclient_mock.call_count
    await cache.async_ensure_fresh(hass)
    assert aioclient_mock.call_count == calls  # fresh for six hours
    stations = {"a": {"evse_id": "CH*AAA*E1*1"}, "b": {"evse_id": "CH*AAA*E1*2"}}
    annotate_prices(cache, stations)
    assert [s["price"] for s in stations.values()] == ["0.48 CHF/kWh", None]


async def test_price_source_down_means_no_prices_and_no_retry_storm(
    hass: HomeAssistant, aioclient_mock, freezer, caplog
) -> None:
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(PRICED))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([]))
    aioclient_mock.get(TARIFFS_URL, status=500)
    cache = get_price_cache(hass)
    await cache.async_ensure_fresh(hass)  # never raises: prices are an extra
    assert cache.lookup("CH*AAA*E1*1") is None
    calls = aioclient_mock.call_count
    await cache.async_ensure_fresh(hass)
    assert aioclient_mock.call_count == calls

    # Tried again after a quarter of an hour, not only after six hours.
    freezer.tick(timedelta(minutes=16))
    await cache.async_ensure_fresh(hass)
    assert caplog.text.count("Fetching charging price data failed") == 1  # one log entry per outage
    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(PRICED))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([]))
    aioclient_mock.get(TARIFFS_URL, text=ocpi_answer(TARIFFS))
    freezer.tick(timedelta(minutes=16))
    await cache.async_ensure_fresh(hass)
    assert cache.lookup("CH*AAA*E1*1") == "0.48 CHF/kWh"


def test_a_site_shows_its_lowest_price_per_kwh() -> None:
    def point(evse_id: str, price: str | None) -> dict:
        return {"evse_id": evse_id, "charging_station_id": "S", "status": "Available", "price": price,
                "latitude": 46.9, "longitude": 7.4, "operator": "CH*AAA", "street": "Weg 1", "city": "Bern", "postal_code": "3000"}

    points = {"a": point("a", "2 CHF/charge"), "b": point("b", "0.69 CHF/kWh"), "c": point("c", "0.48 CHF/kWh"), "d": point("d", None)}
    assert next(iter(group_by_location(points).values()))["price"] == "0.48 CHF/kWh"
    assert next(iter(group_by_location({"d": point("d", None)}).values()))["price"] is None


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
    entry = MockConfigEntry(domain=platform, title=name)
    entry.add_to_hass(hass)
    return er.async_get(hass).async_get_or_create(
        "sensor", platform, f"{entry.entry_id}_{kind}", config_entry=entry, suggested_object_id=name
    ).entity_id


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
