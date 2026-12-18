"""Prices as numbers: the parts of a published price text, the price per
kWh of a favorite, and the cheapest site with a free charge point within a
radius."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MIN_POWER_KW,
    CONF_OPERATOR,
    CONF_RADIUS_KM,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
    ENTRY_TYPE_RADIUS,
)
from custom_components.ich_tanke_strom.coordinator import cheapest_sites, group_by_location
from custom_components.ich_tanke_strom.prices import annotate_prices, energy_price, price_parts

COORD = "custom_components.ich_tanke_strom.coordinator."
CCS = "CCS Combo 2 Plug (Cable Attached)"

# ----- the numbers in a price text ---------------------------------------------


@pytest.mark.parametrize(
    ("text", "per_kwh", "per_minute", "after", "per_session", "parking", "parking_after"),
    [
        ("0.57 CHF/kWh", 0.57, None, None, None, None, None),
        ("0.69 CHF/kWh + 0.25 CHF/Min (> 1h)", 0.69, 0.25, 60, None, None, None),
        ("0.6 CHF/kWh + 0.02 CHF/Min (> 2 min)", 0.6, 0.02, 2, None, None, None),
        ("0.45 CHF/kWh + 0.05 CHF/Min", 0.45, 0.05, None, None, None, None),
        ("0.5 CHF/kWh + 1.5 CHF/charge", 0.5, None, None, 1.5, None, None),
        ("0.4 CHF/kWh + 0.1 CHF/Min + 2 CHF/charge", 0.4, 0.1, None, 2.0, None, None),
        ("6 CHF/Min (> 1h)", None, 6.0, 60, None, None, None),  # billed by time only: no price per kWh
        ("0,55 CHF/kWh", 0.55, None, None, None, None, None),
        ("0.6 CHF/kWh + parking 0.08 CHF/Min (> 30 min)", 0.6, None, None, None, 0.08, 30),
        ("0.69 CHF/kWh + 0.50 CHF/Min (> 1h) + parking 0.25 CHF/Min", 0.69, 0.5, 60, None, 0.25, None),
        ("Bitte beim Anbieter nachfragen", None, None, None, None, None, None),
        (None, None, None, None, None, None, None),
    ],
)
def test_parts_of_a_price_text(text, per_kwh, per_minute, after, per_session, parking, parking_after) -> None:
    assert price_parts(text) == {
        "per_kwh": per_kwh,
        "per_minute": per_minute,
        "per_minute_after_minutes": after,
        "per_session": per_session,
        "parking_per_minute": parking,
        "parking_after_minutes": parking_after,
    }
    assert energy_price(text) == per_kwh


# ----- the cheapest sites --------------------------------------------------------


def _station(evse_id, site, name, street, *, status="Available", distance=1.0, power=150, operator="CH*OPX"):
    return {
        "id": f"f-{evse_id}", "evse_id": evse_id, "charging_station_id": site, "latitude": 46.95, "longitude": 7.45,
        "distance_km": distance, "status": status, "power_kw": power, "plugs": [CCS],
        "operator": operator, "station_name": name, "street": street, "city": "Bern", "postal_code": "3011",
        "last_update": None, "open_24h": True, "opening_times": [], "payment_options": [], "renewable_energy": None, "accessibility": None,
    }


PRICES = {
    "S-MITTE": "0.55 CHF/kWh",
    "S-WEST": "0.39 CHF/kWh + 0.1 CHF/Min (> 4h)",
    "S-FULL": "0.20 CHF/kWh",
    "S-SLOW": "0.39 CHF/kWh",
}


def _stations() -> dict[str, dict]:
    """Five sites: two free ones at the same price, one cheaper but occupied, one without a price."""
    return {
        "E1": _station("E1", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1", distance=1.0),
        "E2": _station("E2", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1", status="Occupied", distance=1.0),
        "E3": _station("E3", "S-WEST", "Raststätte West", "Weststrasse 9", distance=4.0, operator="CH*FAST"),
        "E4": _station("E4", "S-FULL", "Billig und besetzt", "Marktgasse 3", status="Occupied", distance=0.5),
        "E5": _station("E5", "S-NOPRICE", "Ohne Preis", "Seeweg 7", distance=0.2),
        "E6": _station("E6", "S-SLOW", "Quartier langsam", "Lindenweg 4", distance=2.0, power=22),
    }


class _Prices:
    """Stands in for the price cache: a price per site."""

    async_ensure_fresh = AsyncMock()

    def __init__(self, prices: dict[str, str]) -> None:
        self._prices = prices

    def lookup(self, evse_id, charging_station_id):
        return self._prices.get(charging_station_id)


def _priced(stations: dict[str, dict], prices: dict[str, str] = PRICES) -> dict[str, dict]:
    annotate_prices(_Prices(prices), stations)
    return stations


def test_cheapest_sites_need_a_free_charge_point_and_a_price() -> None:
    sites = cheapest_sites(group_by_location(_priced(_stations())))
    assert [(s["name"], s["price_kwh"]) for s in sites] == [
        ("Quartier langsam", 0.39),  # the nearer one of two equal prices
        ("Raststätte West", 0.39),
        ("Parkhaus Mitte", 0.55),
    ]
    assert sites[1]["price"] == "0.39 CHF/kWh + 0.1 CHF/Min (> 4h)"  # the time fee stays readable
    assert sites[2]["available"] == 1
    assert cheapest_sites({}) == []


def test_the_cheapest_price_is_one_of_a_free_charge_point() -> None:
    def site(cheap_status: str) -> dict:
        stations = {"A": _station("A", "S", "Zentrum", "Weg 1", status=cheap_status), "B": _station("B", "S", "Zentrum", "Weg 1")}
        stations["A"]["price"], stations["B"]["price"] = "0.48 CHF/kWh", "0.55 CHF/kWh + 0.1 CHF/Min"
        return group_by_location(stations)

    assert [(s["price_kwh"], s["price"]) for s in cheapest_sites(site("Available"))] == [(0.48, "0.48 CHF/kWh")]
    in_use = site("Occupied")
    assert next(iter(in_use.values()))["price"] == "0.48 CHF/kWh"  # the site still names its lowest price
    assert [(s["price_kwh"], s["price"], s["available"]) for s in cheapest_sites(in_use)] == [(0.55, "0.55 CHF/kWh + 0.1 CHF/Min", 1)]


def test_site_without_a_distance_comes_last_among_equals() -> None:
    stations = _priced(_stations())
    stations["E6"]["distance_km"] = None
    assert [s["name"] for s in cheapest_sites(group_by_location(stations))][:2] == ["Raststätte West", "Quartier langsam"]


# ----- entities ------------------------------------------------------------------


def _state(hass: HomeAssistant, entry: MockConfigEntry, part: str) -> State:
    entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{part}")
    assert entity_id is not None, f"no sensor for {part}"
    return hass.states.get(entity_id)


async def _setup(hass: HomeAssistant, data: dict, **patches) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id="test", title="Test", data=data)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


RADIUS = {CONF_ENTRY_TYPE: ENTRY_TYPE_RADIUS, CONF_LATITUDE: 46.948, CONF_LONGITUDE: 7.447, CONF_RADIUS_KM: 15.0}


async def test_cheapest_station_sensor_follows_the_filters(hass: HomeAssistant, enable_custom_integrations) -> None:
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _stations()) as fetch,
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    ):
        entry = await _setup(hass, RADIUS)
        cheapest = _state(hass, entry, "cheapest")
        assert cheapest.entity_id == f"sensor.charging_stations_cheapest_15km_{entry.entry_id[-4:].lower()}"
        assert cheapest.state == "0.39"
        assert cheapest.attributes["unit_of_measurement"] == "CHF/kWh"
        assert (cheapest.attributes["station_name"], cheapest.attributes["city"]) == ("Quartier langsam", "Bern")
        assert (cheapest.attributes["available"], cheapest.attributes["distance_km"]) == (1, 2.0)
        assert cheapest.attributes["sites_with_price"] == 3
        assert [site["name"] for site in cheapest.attributes["cheapest"]] == ["Quartier langsam", "Raststätte West", "Parkhaus Mitte"]

        # fast chargers only: the 22 kW site drops out
        hass.config_entries.async_update_entry(entry, options={CONF_MIN_POWER_KW: 50})
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        cheapest = _state(hass, entry, "cheapest")
        assert (cheapest.state, cheapest.attributes["station_name"]) == ("0.39", "Raststätte West")
        assert cheapest.attributes["price"] == "0.39 CHF/kWh + 0.1 CHF/Min (> 4h)"

        hass.config_entries.async_update_entry(entry, options={CONF_MIN_POWER_KW: 50, CONF_OPERATOR: "CH*OPX"})
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
        assert _state(hass, entry, "cheapest").state == "0.55"

        # everything occupied: nothing to recommend
        fetch.side_effect = lambda *args: {key: {**station, "status": "Occupied"} for key, station in _stations().items()}
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    cheapest = _state(hass, entry, "cheapest")
    assert cheapest.state == "unknown"
    assert (cheapest.attributes["station_name"], cheapest.attributes["sites_with_price"], cheapest.attributes["cheapest"]) == (None, 0, [])


async def test_favorite_station_price_per_kwh(hass: HomeAssistant, enable_custom_integrations) -> None:
    prices = {"S-MITTE": "0.69 CHF/kWh + 0.25 CHF/Min (> 1h)"}
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "E1", CONF_FAVORITE_NAME: "Mitte"}
    with (
        patch(COORD + "async_fetch_station_by_id", side_effect=lambda hass, evse_id: _stations()[evse_id]),
        patch(COORD + "get_price_cache", return_value=_Prices(prices)),
    ):
        entry = await _setup(hass, data)
        number = _state(hass, entry, "price_kwh")
        assert number.entity_id == f"sensor.charging_station_favorite_mitte_{entry.entry_id[-4:].lower()}_price_kwh"
        assert (number.state, number.attributes["unit_of_measurement"], number.attributes["state_class"]) == ("0.69", "CHF/kWh", "measurement")
        assert (number.attributes["per_minute"], number.attributes["per_minute_after_minutes"], number.attributes["per_session"]) == (0.25, 60, None)
        assert number.attributes["price"] == "0.69 CHF/kWh + 0.25 CHF/Min (> 1h)"
        assert _state(hass, entry, "price").state == "0.69 CHF/kWh + 0.25 CHF/Min (> 1h)"  # the text sensor stays as it is

        prices.clear()  # the operator withdrew the price
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    number = _state(hass, entry, "price_kwh")
    assert (number.state, number.attributes["price"], number.attributes["per_minute"]) == ("unknown", None, None)
    assert _state(hass, entry, "price").state == "Not published"


async def test_favorite_site_price_per_kwh(hass: HomeAssistant, enable_custom_integrations) -> None:
    site = {key: station for key, station in _stations().items() if station["charging_station_id"] == "S-MITTE"}
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S-MITTE", CONF_FAVORITE_NAME: "Mitte"}
    with (
        patch(COORD + "async_fetch_station_location", side_effect=lambda hass, location_id: {k: dict(v) for k, v in site.items()}),
        patch(COORD + "get_price_cache", return_value=_Prices({"S-MITTE": "0.5 CHF/kWh + 1.5 CHF/charge"})),
    ):
        entry = await _setup(hass, data)
    number = _state(hass, entry, "price_kwh")
    assert number.entity_id.startswith("sensor.charging_station_favorite_location_") and number.entity_id.endswith("_price_kwh")
    assert (number.state, number.attributes["per_session"], number.attributes["per_minute"]) == ("0.5", 1.5, None)
    assert (number.attributes["parking_per_minute"], number.attributes["parking_after_minutes"]) == (None, None)
    # Every charge point of the site carries its own price, for the tiles of the card.
    summary = next(s for s in hass.states.async_all("sensor") if isinstance(s.attributes.get("connectors"), list))
    assert {c["price"] for c in summary.attributes["connectors"]} == {"0.5 CHF/kWh + 1.5 CHF/charge"}
