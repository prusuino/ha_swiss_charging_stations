"""Outages of the new API, the only source since 18 December 2026: a failed
request is made up for soon, the locations and the status fail separately,
and an outage is never reported as a favorite that is gone."""
from __future__ import annotations

import json
import re
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.ich_tanke_strom import coordinator, ocpi
from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
    WFS_URL,
)
from custom_components.ich_tanke_strom.ocpi import OCPI_BASE_URL, get_ocpi_cache

from .test_ocpi import BERN, LOCATIONS, LOCATIONS_URL, STATUS, STATUS_URL, evse, location, ocpi_answer, status_record
from .test_platform_switch import _calls, _refresh, _setup, _switched_off
from .test_prices import COORD, _Prices

HOUR = 3600


@pytest.fixture
def clock():
    """The monotonic clock of ocpi.py, moved by hand."""
    now = SimpleNamespace(value=100_000.0)
    with patch.object(ocpi, "time", SimpleNamespace(monotonic=lambda: now.value)):
        yield now


def _api_down(aioclient_mock) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, status=503)
    aioclient_mock.get(STATUS_URL, status=503)


def _api_up(aioclient_mock, locations=LOCATIONS, status=STATUS) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer(locations))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer(status))


async def test_one_failed_request_is_made_up_for_at_the_next_refresh(hass: HomeAssistant, aioclient_mock, clock) -> None:
    _switched_off(aioclient_mock)
    await coordinator.async_fetch_stations(hass, *BERN, 5)

    clock.value += 300
    _api_down(aioclient_mock)
    await coordinator.async_fetch_stations(hass, *BERN, 5)  # the status read five minutes ago still counts

    clock.value += 300
    _api_up(aioclient_mock)
    stations = await coordinator.async_fetch_stations(hass, *BERN, 5)
    assert stations["CH*AAA*E1*1"]["status"] == "Occupied"


async def test_a_start_without_network_recovers_within_a_minute(hass: HomeAssistant, aioclient_mock, clock) -> None:
    _switched_off(aioclient_mock)
    _api_down(aioclient_mock)
    aioclient_mock.get(WFS_URL, exc=OSError("name does not resolve"))
    with pytest.raises(ConnectionError):
        await coordinator.async_fetch_stations(hass, *BERN, 5)
    _api_up(aioclient_mock)
    clock.value += 61
    assert await coordinator.async_fetch_stations(hass, *BERN, 5)


@pytest.mark.parametrize(("delivering", "minutes"), [(False, [1, 2, 4, 5, 5, 5]), (True, [1, 2, 4, 8, 16, 30, 30])])
async def test_the_waits_grow_and_stay_short_while_the_api_is_the_only_source(
    hass: HomeAssistant, aioclient_mock, clock, caplog, delivering, minutes
) -> None:
    _api_down(aioclient_mock)
    cache = get_ocpi_cache(hass)
    with patch.object(ocpi, "get_oicp_cache", return_value=SimpleNamespace(delivering=delivering)):
        await cache.async_ensure_fresh(hass)
        for wait in minutes:
            calls = aioclient_mock.call_count
            clock.value += wait * 60 - 1
            await cache.async_ensure_fresh(hass)
            assert aioclient_mock.call_count == calls
            clock.value += 1
            await cache.async_ensure_fresh(hass)
            assert aioclient_mock.call_count == calls + 1
    assert caplog.text.count("API could not be read") == 1  # one log entry per outage


async def test_failing_locations_do_not_hold_up_the_status(hass: HomeAssistant, aioclient_mock, clock, caplog) -> None:
    _api_up(aioclient_mock)
    cache = get_ocpi_cache(hass)
    await cache.async_ensure_fresh(hass)
    assert cache.status_of("CH*AAA*E1*1")[0] == "Occupied"

    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, status=503)
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([status_record("L1", "u1", "AVAILABLE", "2026-11-22T21:00:00Z")]))
    for _ in range(3):
        clock.value += 6 * HOUR + 60 if _ == 0 else 300
        await cache.async_ensure_fresh(hass)
    assert cache.usable() and cache.status_of("CH*AAA*E1*1")[0] == "Available"
    # The locations are left alone for a while, the status is read each time.
    assert (_calls(aioclient_mock, LOCATIONS_URL), _calls(aioclient_mock, OCPI_BASE_URL + "status")) == (1, 3)
    assert caplog.text.count("could not be read again") == 1

    clock.value += 30 * 60
    _api_up(aioclient_mock, locations=LOCATIONS[:1])
    await cache.async_ensure_fresh(hass)
    assert cache.charge_points == 2


async def test_new_charge_points_get_the_status_they_already_had(hass: HomeAssistant, aioclient_mock, clock) -> None:
    _api_up(aioclient_mock, locations=LOCATIONS[:1])
    cache = get_ocpi_cache(hass)
    await cache.async_ensure_fresh(hass)

    # A new operator, whose idle charge point reported its status long ago.
    everything = re.compile(re.escape(OCPI_BASE_URL) + r"status\?date_from=2020-01-01.*")
    aioclient_mock.clear_requests()
    aioclient_mock.get(LOCATIONS_URL, text=ocpi_answer([LOCATIONS[0], location("N1", "46.95", "7.45", [evse("n1", "CH*NEW*E1")])]))
    aioclient_mock.get(everything, text=ocpi_answer([*STATUS, status_record("N1", "n1", "AVAILABLE", "2026-11-01T00:00:00Z")]))
    aioclient_mock.get(STATUS_URL, text=ocpi_answer([]))  # no change since the last read
    clock.value += 6 * HOUR + 60
    await cache.async_ensure_fresh(hass)
    assert cache.status_of("CH*NEW*E1") == ("Available", "2026-11-01T00:00:00Z")

    # Nothing new: only the changes are asked for again.
    aioclient_mock.mock_calls.clear()
    clock.value += 6 * HOUR + 60
    await cache.async_ensure_fresh(hass)
    assert not any("date_from=2020" in str(call[1]) for call in aioclient_mock.mock_calls)


@pytest.mark.parametrize("data", [
    {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "ocpi:CH:AAA:L3"},
    {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "CH*NEW*E7*1"},
])
async def test_an_outage_is_not_reported_as_a_favorite_that_is_gone(
    hass: HomeAssistant, aioclient_mock, enable_custom_integrations, clock, data
) -> None:
    """Charge points only the new API lists, with a previous source that
    still counts as delivering."""
    _api_up(aioclient_mock)
    aioclient_mock.get(WFS_URL, text=json.dumps({"features": []}))
    issues = ir.async_get(hass)
    with patch(COORD + "get_price_cache", return_value=_Prices({})):
        entry = await _setup(hass, data)
        assert entry.runtime_data.last_update_success

        _api_down(aioclient_mock)
        aioclient_mock.get(WFS_URL, text=json.dumps({"features": []}))
        for refresh in range(5):
            clock.value += 300
            await _refresh(hass, entry)
        assert entry.runtime_data.last_exception.translation_key == "unreachable"
        assert {issue_id for _, issue_id in issues.issues} == {f"unreachable_{entry.entry_id}"}

        # The API answers and does not list it any more: gone.
        _api_up(aioclient_mock, locations=LOCATIONS[:1])
        aioclient_mock.get(WFS_URL, text=json.dumps({"features": []}))
        with patch.object(ocpi, "LOCATIONS_MAX_AGE_HOURS", 0):
            clock.value += 31 * 60
            await _refresh(hass, entry)
        assert issues.async_get_issue(DOMAIN, f"favorite_missing_{entry.entry_id}") is not None


async def test_charge_points_pinned_together_need_the_api_only_when_none_is_found(
    hass: HomeAssistant, aioclient_mock
) -> None:
    aioclient_mock.get(WFS_URL, text=json.dumps({"features": []}))
    aioclient_mock.get(LOCATIONS_URL, status=503)
    with pytest.raises(ConnectionError):
        await coordinator.async_fetch_stations_by_evse_ids(hass, ["CH*NEW*E7*1"])
