"""18 December 2026: the GeoServer no longer resolves and the OICP files are
published without a single charge point. The integration then runs on the
new API alone, and favorites are found there by their charge points."""
from __future__ import annotations

import json
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom import coordinator, ocpi, oicp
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
    WFS_URL,
)
from custom_components.ich_tanke_strom.diagnostics import async_get_config_entry_diagnostics
from custom_components.ich_tanke_strom.localization import localized_status
from custom_components.ich_tanke_strom.ocpi import OCPI_BASE_URL, get_ocpi_cache
from custom_components.ich_tanke_strom.oicp import OICP_DATA_URL, OICP_STATUS_URL

from .test_ocpi import BERN, LOCATIONS, LOCATIONS_URL, STATUS, STATUS_URL, evse, location, ocpi_answer, status_record
from .test_oicp import DATA
from .test_oicp import STATUS as FILE_STATUS
from .test_prices import COORD, _Prices

EMPTY_DATA = {"EVSEData": []}
EMPTY_STATUS = {"EVSEStatuses": []}


def _switched_off(aioclient_mock, locations=LOCATIONS, status=STATUS) -> None:
    """The sources as they answer since the switch."""
    aioclient_mock.get(WFS_URL, exc=OSError("name does not resolve"))
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(EMPTY_DATA))
    aioclient_mock.get(OICP_STATUS_URL, text=json.dumps(EMPTY_STATUS))
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(locations))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer(status))


def _calls(aioclient_mock, url: str) -> int:
    return sum(str(call[1]).startswith(url) for call in aioclient_mock.mock_calls)


async def _setup(hass: HomeAssistant, data: dict, unique_id: str = "test") -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=unique_id, title="Test", data=data)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _refresh(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


# ----- the fetch functions -------------------------------------------------------


async def test_without_the_previous_sources_the_new_api_is_the_source(hass: HomeAssistant, aioclient_mock, caplog) -> None:
    _switched_off(aioclient_mock)
    stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    # Every charge point of the new API within the radius.
    assert set(stations) == {"CH*AAA*E1*1", "CHAAAE1*2", "FR*073*X", "CH*NEW*E7*1", "CH*ZZZ*E9", "CH*NEW*E6*1"}
    assert stations["CH*AAA*E1*1"]["status"] == "Occupied"
    assert stations["FR*073*X"]["status"] == "Unknown"  # no live status delivered
    assert coordinator.previous_source_delivers(hass) is False
    assert caplog.text.count("deliver no charge points either") == 1

    # Empty files are left alone for a while, like the WFS.
    await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert (_calls(aioclient_mock, WFS_URL), _calls(aioclient_mock, OICP_DATA_URL)) == (1, 1)
    assert caplog.text.count("deliver no charge points either") == 1

    # They are tried again after the rest, and used again once they deliver.
    aioclient_mock.clear_requests()
    aioclient_mock.get(WFS_URL, exc=OSError("name does not resolve"))
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(DATA))
    aioclient_mock.get(OICP_STATUS_URL, text=json.dumps(FILE_STATUS))
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(LOCATIONS))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer(STATUS))
    with patch.object(oicp, "WFS_RETRY_MINUTES", 0):
        stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert "CH*AAA*E1*2" in stations
    assert coordinator.previous_source_delivers(hass) is True
    assert "deliver charge points again" in caplog.text


async def test_favorites_are_read_from_the_new_api_under_the_id_they_were_pinned_with(
    hass: HomeAssistant, aioclient_mock
) -> None:
    _switched_off(aioclient_mock)
    # The API lists this charge point as FR*073*X; the printed id the
    # favorite was pinned with is its physical_reference.
    station = await coordinator.async_fetch_station_by_id(hass, "CH*AAA*E1*3")
    assert (station["id"], station["evse_id"]) == ("CH*AAA*E1*3", "CH*AAA*E1*3")
    assert await coordinator.async_fetch_station_by_id(hass, "CH*OLD*E5") is None

    several = await coordinator.async_fetch_stations_by_evse_ids(hass, ["CH*AAA*E1*1", "CH*AAA*E1*3", "CH*OLD*E5"])
    assert set(several) == {"CH*AAA*E1*1", "CH*AAA*E1*3"}
    # The new API does not know the site ids of the previous source.
    assert await coordinator.async_fetch_station_location(hass, "SITE-1") == {}


async def test_with_no_source_at_all_the_refresh_fails(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(WFS_URL, exc=OSError("name does not resolve"))
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(EMPTY_DATA))
    aioclient_mock.get(OICP_STATUS_URL, text=json.dumps(EMPTY_STATUS))
    aioclient_mock.get(LOCATIONS_URL, status=503)
    for fetch in (
        coordinator.async_fetch_stations(hass, *BERN, 5),
        coordinator.async_fetch_station_by_id(hass, "CH*AAA*E1*1"),
        coordinator.async_fetch_stations_by_evse_ids(hass, ["CH*AAA*E1*1"]),
        coordinator.async_fetch_station_location(hass, "SITE-1"),
    ):
        with pytest.raises(ConnectionError):
            await fetch


# ----- the files -----------------------------------------------------------------


async def test_files_that_turn_empty_keep_the_charge_points_but_not_their_status(
    hass: HomeAssistant, aioclient_mock
) -> None:
    aioclient_mock.get(WFS_URL, status=502)
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(DATA))
    aioclient_mock.get(OICP_STATUS_URL, text=json.dumps(FILE_STATUS))
    aioclient_mock.get(LOCATIONS_URL, status=503)
    stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert stations["CH*AAA*E1*2"]["status"] == "Occupied"

    aioclient_mock.clear_requests()
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(EMPTY_DATA))
    aioclient_mock.get(OICP_STATUS_URL, text=json.dumps(EMPTY_STATUS))
    with patch.object(oicp, "DATA_MAX_AGE_HOURS", 0), patch.object(oicp, "STATUS_MAX_AGE_SECONDS", 0):
        stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
        assert stations["CH*AAA*E1*2"]["status"] == "Occupied"  # read a moment ago
        with patch.object(oicp, "STATUS_STALE_AFTER_SECONDS", 0):
            stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
        assert set(stations) == {"CH*AAA*E1*1", "CH*AAA*E1*2"}
        assert stations["CH*AAA*E1*2"]["status"] == "Unknown"  # too old to show

        # Kept charge points are dropped in the end; with the new API down
        # too, nothing is left to show.
        with patch.object(oicp, "DATA_KEEP_HOURS", 0), pytest.raises(ConnectionError):
            await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert coordinator.previous_source_delivers(hass) is False


# ----- the status of the new API -------------------------------------------------


async def test_a_full_status_answer_is_continued_from_its_newest_change(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(WFS_URL, exc=OSError("name does not resolve"))
    aioclient_mock.get(OICP_DATA_URL, text=json.dumps(EMPTY_DATA))
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(LOCATIONS))
    status = OCPI_BASE_URL + "status?date_from={}&limit=2"
    aioclient_mock.get(status.format("2020-01-01T00:00:00Z"), text=ocpi_answer([
        status_record("L1", "u1", "CHARGING", "2026-12-18T10:00:00Z"),
        status_record("L1", "u2", "OUTOFORDER", "2026-12-18T11:00:00Z"),
    ]))
    aioclient_mock.get(status.format("2026-12-18T11:00:00Z"), text=ocpi_answer([
        status_record("L1", "u2", "OUTOFORDER", "2026-12-18T11:00:00Z"),
        status_record("L3", "u4", "CHARGING", "2026-12-18T12:00:00Z"),
    ]))
    aioclient_mock.get(status.format("2026-12-18T12:00:00Z"), text=ocpi_answer([
        status_record("L2", "u3", "AVAILABLE", "2026-12-18T12:00:00Z"),
    ]))
    with patch.object(ocpi, "STATUS_LIMIT", 2):
        stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert get_ocpi_cache(hass).with_live_status == 4
    assert stations["FR*073*X"]["status"] == "Available"
    assert stations["CH*NEW*E7*1"]["status"] == "Occupied"


@pytest.mark.parametrize("newest", ["2020-01-01T00:00:00Z", "no date"])
async def test_a_full_status_answer_that_cannot_be_continued_ends_the_read(
    hass: HomeAssistant, aioclient_mock, newest
) -> None:
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(LOCATIONS))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([
        status_record("L1", "u1", "CHARGING", newest), status_record("L1", "u2", "CHARGING", newest),
    ]))
    with patch.object(ocpi, "STATUS_LIMIT", 2):
        await get_ocpi_cache(hass).async_ensure_fresh(hass)
    assert _calls(aioclient_mock, OCPI_BASE_URL + "status") == 1
    assert get_ocpi_cache(hass).usable()


async def test_the_status_read_ends_after_its_maximum_of_requests(hass: HomeAssistant, aioclient_mock) -> None:
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(LOCATIONS))
    stamps = iter(f"2026-12-18T{hour:02d}:00:00Z" for hour in range(24))

    async def answer(method, url, data):
        from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMockResponse

        stamp = next(stamps)
        records = [status_record("L1", "u1", "CHARGING", stamp), status_record("L1", "u2", "CHARGING", stamp)]
        return AiohttpClientMockResponse(method, url, text=ocpi_answer(records))

    aioclient_mock.get(STATUS_URL, side_effect=answer)
    with patch.object(ocpi, "STATUS_LIMIT", 2):
        await get_ocpi_cache(hass).async_ensure_fresh(hass)
    assert _calls(aioclient_mock, OCPI_BASE_URL + "status") == ocpi.STATUS_MAX_REQUESTS


def test_tabs_and_blanks_in_names_and_addresses_are_tidied() -> None:
    untidy = {**location("N1", "46.948", "7.447", []), "name": "Beispielstrasse 5\t9999\tMusterdorf",
              "address": "Beispielstrasse 5\t", "city": "Musterdorf ", "postal_code": "9999\t"}
    station = ocpi.station_from_ocpi(untidy, evse("u1", "CH*AAA*E1"), None, None)
    assert (station["station_name"], station["street"], station["city"], station["postal_code"]) == (
        "Beispielstrasse 5 9999 Musterdorf", "Beispielstrasse 5", "Musterdorf", "9999")
    nameless = {**untidy, "name": " ", "operator": {}, "postal_code": None}
    assert ocpi.station_from_ocpi(nameless, evse("u1", "CH*AAA*E1"), None, None)["station_name"] is None


# ----- the entries ---------------------------------------------------------------


async def test_a_favorite_the_new_api_does_not_list_is_not_reported_as_gone(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations
) -> None:
    _switched_off(aioclient_mock)
    issues = ir.async_get(hass)
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*AAA*E1*3"})
        status = hass.states.get(er.async_get(hass).async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_status"))
        assert status.attributes["status_raw"] == "Unknown"

        # Its operator is taken off the new API: not listed, which is not "gone".
        aioclient_mock.clear_requests()
        _switched_off(aioclient_mock, locations=[LOCATIONS[0]])
        with patch.object(ocpi, "LOCATIONS_MAX_AGE_HOURS", 0), patch.object(ocpi, "STATUS_MIN_INTERVAL_SECONDS", 0):
            await _refresh(hass, entry)
        failure = entry.runtime_data.last_exception
        assert (failure.translation_key, failure.translation_placeholders) == (
            "favorite_not_in_api", {"station": "CH*AAA*E1*3"})
        assert issues.async_get_issue(DOMAIN, f"favorite_not_in_api_{entry.entry_id}") is not None
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is None

        # Listed again: the notice goes.
        aioclient_mock.clear_requests()
        _switched_off(aioclient_mock)
        with patch.object(ocpi, "LOCATIONS_MAX_AGE_HOURS", 0), patch.object(ocpi, "STATUS_MIN_INTERVAL_SECONDS", 0):
            await _refresh(hass, entry)
        assert issues.async_get_issue(DOMAIN, f"favorite_not_in_api_{entry.entry_id}") is None

        # The previous sources are back and do not know it either: gone.
        aioclient_mock.clear_requests()
        aioclient_mock.get(WFS_URL, text=json.dumps({"features": []}))
        aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer([LOCATIONS[0]]))
        aioclient_mock.get(STATUS_URL, text=ocpi_answer(STATUS))
        with (
            patch.object(oicp, "WFS_RETRY_MINUTES", 0),
            patch.object(ocpi, "LOCATIONS_MAX_AGE_HOURS", 0),
            patch.object(ocpi, "STATUS_MIN_INTERVAL_SECONDS", 0),
        ):
            await _refresh(hass, entry)
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is not None
        assert issues.async_get_issue(DOMAIN, f"favorite_not_in_api_{entry.entry_id}") is None


async def test_a_favorite_site_is_found_again_by_the_charge_points_it_had(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations
) -> None:
    """A site pinned by its ChargingStationId stores no EvseIDs; the entity
    registry still knows the sensors of its charge points."""
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "SITE-1", CONF_FAVORITE_NAME: "Bern"}
    wfs = {"features": [oicp.to_feature(record, operator, FILE_STATUS_BY_ID.get(evse_id))
                        for evse_id, (record, operator) in oicp.parse_data(DATA).items()
                        if record.get("ChargingStationId") == "SITE-1"]}
    aioclient_mock.get(WFS_URL, text=json.dumps(wfs))
    aioclient_mock.get(LOCATIONS_URL, status=503)
    issues = ir.async_get(hass)
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, data)
        registry = er.async_get(hass)
        summary_id = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_available")
        assert hass.states.get(summary_id).attributes["count_total"] == 2
        assert entry.runtime_data._registered_evse_ids() == ["CH*AAA*E1*1", "CH*AAA*E1*2"]

        # The switch: the new API lists the two charge points at two of its
        # own sites, the second under another id.
        aioclient_mock.clear_requests()
        _switched_off(
            aioclient_mock,
            locations=[
                location("N1", "46.948", "7.447", [evse("u1", "CH*AAA*E1*1")]),
                location("N2", "46.948", "7.447", [evse("u2", "FR*073*Y", physical_reference="CH*AAA*E1*2")], party="BBB"),
            ],
            status=[status_record("N1", "u1", "AVAILABLE"), status_record("N2", "u2", "CHARGING", party="BBB")],
        )
        with patch.object(oicp, "WFS_RETRY_MINUTES", 0), patch.object(ocpi, "RETRY_MINUTES", 0):
            await _refresh(hass, entry)
        summary = hass.states.get(summary_id)
        assert (summary.state, summary.attributes["count_total"], summary.attributes["count_unknown"]) == ("1", 2, 0)
        assert [c["evse_id"] for c in summary.attributes["connectors"]] == ["CH*AAA*E1*1", "CH*AAA*E1*2"]
        assert entry.runtime_data.data["location_id"] == "SITE-1"
        assert not issues.issues

        # None of its charge points is listed any more.
        aioclient_mock.clear_requests()
        _switched_off(aioclient_mock, locations=[LOCATIONS[4]])
        with patch.object(ocpi, "LOCATIONS_MAX_AGE_HOURS", 0), patch.object(ocpi, "STATUS_MIN_INTERVAL_SECONDS", 0):
            await _refresh(hass, entry)
        assert hass.states.get(summary_id).state == "unavailable"
        assert issues.async_get_issue(DOMAIN, f"favorite_not_in_api_{entry.entry_id}") is not None
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is None


FILE_STATUS_BY_ID = oicp.parse_status(FILE_STATUS)


async def test_a_site_without_known_charge_points_stays_unavailable(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations
) -> None:
    """Set up after the switch: the registry has no charge points to go by."""
    _switched_off(aioclient_mock)
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "SITE-1"}
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, data)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"favorite_not_in_api_{entry.entry_id}") is not None


async def test_a_site_pinned_by_its_charge_points_is_one_site_on_the_new_api(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations
) -> None:
    _switched_off(
        aioclient_mock,
        locations=[
            location("N1", "46.948", "7.447", [evse("u1", "CH*AAA*E1*1"), evse("u2", "CH*AAA*E1*2")]),
            {**location("N2", "46.948", "7.447", [evse("u3", "CH*AAA*E1*3")]), "address": "Another street 1"},
        ],
        status=[status_record("N1", "u1", "AVAILABLE"), status_record("N2", "u3", "AVAILABLE")],
    )
    data = {
        CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION,
        CONF_STATION_LOCATION_ID: "addr_0123456789ab",
        CONF_STATION_LOCATION_EVSE_IDS: ["CH*AAA*E1*1", "CH*AAA*E1*2", "CH*AAA*E1*3"],
    }
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, data)
    site = entry.runtime_data.data
    assert (site["location_id"], site["count_total"], site["count_available"], site["count_unknown"]) == (
        "addr_0123456789ab", 3, 2, 1)


def test_charge_points_at_several_addresses_still_form_the_one_site() -> None:
    def station(evse_id: str, street: str | None, status: str) -> dict:
        return {"evse_id": evse_id, "charging_station_id": f"ocpi:{evse_id}", "status": status, "street": street,
                "city": None, "postal_code": None, "operator": "CH*AAA", "price": "0.5 CHF/kWh" if street else None}

    site = coordinator.site_of("S", {"E1": station("E1", None, "Available"), "E2": station("E2", "A-Strasse", "Unknown")})
    assert (site["location_id"], site["count_total"], site["count_available"], site["count_unknown"]) == ("S", 2, 1, 1)
    assert site["price"] == "0.5 CHF/kWh"
    # Each part carries a price: the site names the lowest, not the first found.
    parts = {"E1": {**station("E1", "A-Strasse", "Available"), "price": "0.6 CHF/kWh"},
             "E2": {**station("E2", "B-Strasse", "Available"), "price": "0.4 CHF/kWh"}}
    assert coordinator.site_of("S", parts)["price"] == "0.4 CHF/kWh"


async def test_a_site_without_any_status_is_not_shown_as_occupied(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations
) -> None:
    _switched_off(
        aioclient_mock,
        locations=[
            location("N1", "46.948", "7.447", [evse("u1", "CH*AAA*E1*1"), evse("u2", "CH*AAA*E1*2")]),
            location("N2", "46.950", "7.450", [evse("u3", "CH*BBB*E1"), evse("u4", "CH*BBB*E2")], party="BBB"),
        ],
        status=[status_record("N2", "u3", "CHARGING", party="BBB")],
    )
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_RADIUS, CONF_LATITUDE: BERN[0], CONF_LONGITUDE: BERN[1], CONF_RADIUS_KM: 5}
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, data)
        registry = er.async_get(hass)

        def marker(site: str):
            return hass.states.get(
                registry.async_get_entity_id("geo_location", DOMAIN, f"{DOMAIN}_loc_{entry.entry_id}_{site}"))

        silent, partly = marker("ocpi:CH:AAA:N1"), marker("ocpi:CH:BBB:N2")
        assert silent.attributes["status"] == localized_status("Unknown", hass)
        assert (silent.attributes["count_available"], silent.attributes["count_unknown"]) == (0, 2)
        assert partly.attributes["status"].startswith("0/2") and partly.attributes["count_unknown"] == 1
        free = hass.states.get(registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_free"))
        assert (free.state, free.attributes["unknown_after_filter"]) == ("0", 3)

        diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["source"] == "ocpi_only"
