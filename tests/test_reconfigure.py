"""Reconfigure of complete entries: what stays in the entity registry when the
radius, the centre or the favorite changes. The unique ids of the entities
start with the config entry id, so the entities keep their entity ids, names,
settings and history; only what the new selection no longer has is removed.
The reads from ich-tanke-strom.ch are faked."""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.config_flow import CONF_FAVORITE_SCOPE, CONF_MODE, MODE_RADIUS, SCOPE_SINGLE, SCOPE_SITE
from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_PLUG_TYPE_SENSORS,
    CONF_RADIUS_KM,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
)
from custom_components.ich_tanke_strom.coordinator import group_by_location
from custom_components.ich_tanke_strom.localization import t

from .test_config_flow import FLOW
from .test_prices import CCS, COORD, RADIUS, _Prices, _station, _stations

CHADEMO = "CHAdeMO"
PLACE = {CONF_LATITUDE: 46.948, CONF_LONGITUDE: 7.447}

# Two favorite sites. The first one has a CHAdeMO charge point, the second has none.
MITTE = {
    "E1": _station("E1", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1"),
    "E2": {**_station("E2", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1", status="Occupied"), "plugs": [CHADEMO]},
}
WEST = {
    "W1": _station("W1", "S-WEST", "Raststätte West", "Weststrasse 9"),
    "W2": _station("W2", "S-WEST", "Raststätte West", "Weststrasse 9"),
    "W3": _station("W3", "S-WEST", "Raststätte West", "Weststrasse 9", status="Occupied"),
}
CHARGE_POINTS = {**MITTE, **WEST}
SITES = {"S-MITTE": MITTE, "S-WEST": WEST}


def _rows(hass: HomeAssistant, entry: MockConfigEntry, *, markers: bool = False) -> dict[str, str]:
    """Unique id -> entity id of the entry's registry rows, with or without the map markers."""
    return {
        row.unique_id: row.entity_id
        for row in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
        if (row.domain == "geo_location") == markers
    }


def _removed(hass: HomeAssistant) -> list[str]:
    """The entity ids whose registry row is removed from now on. A removed
    row that is registered again gets its entity id back from Home Assistant,
    so the rows alone do not show whether one was removed in between."""
    removed: list[str] = []
    hass.bus.async_listen(
        er.EVENT_ENTITY_REGISTRY_UPDATED,
        lambda event: removed.append(event.data["entity_id"]) if event.data["action"] == "remove" else None,
    )
    return removed


def _marker_id(hass: HomeAssistant, entry: MockConfigEntry, site: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("geo_location", DOMAIN, f"{DOMAIN}_loc_{entry.entry_id}_{site}")


def _devices(hass: HomeAssistant, entry: MockConfigEntry) -> list[dr.DeviceEntry]:
    return dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)


async def _setup(hass: HomeAssistant, data: dict, unique_id: str, **kwargs) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, unique_id=unique_id, title="Test", data=data, **kwargs)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _reconfigure(hass: HomeAssistant, entry: MockConfigEntry, *steps: dict) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    for step in steps:
        result = await hass.config_entries.flow.async_configure(result["flow_id"], step)
    await hass.async_block_till_done()
    return result


def _favorite_sources():
    """The reads of the flow and of the coordinators, from the two sites above."""

    async def _resolve_site(hass, station):
        return group_by_location(SITES[station["charging_station_id"]])[station["charging_station_id"]]

    prices = patch(FLOW + "get_price_cache")
    return (
        patch(FLOW + "async_fetch_station_by_id", side_effect=lambda hass, evse_id: CHARGE_POINTS.get(evse_id)),
        patch(FLOW + "async_fetch_station_location", return_value=None),
        patch(FLOW + "async_resolve_site", side_effect=_resolve_site),
        prices,
        patch(COORD + "async_fetch_station_by_id", side_effect=lambda hass, evse_id: dict(CHARGE_POINTS[evse_id])),
        patch(
            COORD + "async_fetch_station_location",
            side_effect=lambda hass, location_id: {k: dict(v) for k, v in SITES[location_id].items()},
        ),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    )


class _Sources:
    """Context manager around _favorite_sources()."""

    def __enter__(self) -> None:
        self._patches = _favorite_sources()
        for number, item in enumerate(self._patches):
            mock = item.start()
            if number == 3:
                mock.return_value.async_ensure_fresh = AsyncMock()

    def __exit__(self, *exc) -> None:
        for item in self._patches:
            item.stop()


# ----- radius overview -----------------------------------------------------------


async def test_a_new_radius_keeps_the_entities_and_the_device(hass: HomeAssistant, enable_custom_integrations) -> None:
    answer = {"stations": _stations()}
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: dict(answer["stations"])),
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        entry = await _setup(hass, RADIUS, "radius_46.95_7.45_15.0", options={CONF_PLUG_TYPE_SENSORS: [CCS]})
        registry = er.async_get(hass)
        suffix = entry.entry_id[-4:].lower()
        before = _rows(hass, entry)
        # Two sensors, the sensor of the chosen plug type, the number and the three selects.
        assert len(before) == 7
        free = before[f"{entry.entry_id}_free"]
        assert free == f"sensor.charging_stations_available_15km_{suffix}"
        assert all("_15km_" in entity_id for entity_id in before.values())
        (device,) = _devices(hass, entry)
        assert device.name == t("device_name", hass, radius=15.0)

        # What a user changes on an entity: a name, and an entity id of their own.
        registry.async_update_entity(free, name="Chargers near me")
        registry.async_update_entity(before[f"{entry.entry_id}_min_power_kw"], new_entity_id="number.my_minimum_power")
        await hass.async_block_till_done()
        before = _rows(hass, entry)
        inside, outside = _marker_id(hass, entry, "S-MITTE"), _marker_id(hass, entry, "S-WEST")
        assert inside and outside
        registry.async_update_entity(inside, name="My garage")

        # The new radius no longer holds one site and holds a new one.
        del answer["stations"]["E3"]
        answer["stations"]["E20"] = _station("E20", "S-NEW", "Neu im Umkreis", "Ringstrasse 2", distance=18.0)
        removed = _removed(hass)
        result = await _reconfigure(hass, entry, {**PLACE, CONF_RADIUS_KM: 20})
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reconfigure_successful")

        assert (entry.unique_id, entry.data[CONF_RADIUS_KM]) == ("radius_46.95_7.45_20.0", 20.0)
        assert entry.options == {CONF_PLUG_TYPE_SENSORS: [CCS]}
        # Every sensor, the number and the selects: the same rows under the same entity ids.
        assert _rows(hass, entry) == before
        assert before[f"{entry.entry_id}_min_power_kw"] == "number.my_minimum_power"
        assert registry.async_get(free).name == "Chargers near me"
        state = hass.states.get(free)
        assert (state.state, state.attributes["radius_km"]) == ("4", 20.0)
        assert not [s for s in hass.states.async_all() if s.attributes.get("restored")]

        # The same device, under the name of the new radius; the names of the entities follow it.
        (after,) = _devices(hass, entry)
        assert (after.id, after.identifiers) == (device.id, {(DOMAIN, entry.entry_id)})
        assert (after.name, entry.title) == (t("device_name", hass, radius=20.0), t("device_name", hass, radius=20.0))
        cheapest = hass.states.get(before[f"{entry.entry_id}_cheapest"])
        assert cheapest.name.startswith(t("device_name", hass, radius=20.0))

        # Markers: the site outside the new radius is gone, the one inside keeps its row.
        assert removed == [outside]
        assert registry.async_get(outside) is None
        assert _marker_id(hass, entry, "S-MITTE") == inside
        assert registry.async_get(inside).name == "My garage"
        assert hass.states.get(inside).state == "1.0"
        assert hass.states.get(_marker_id(hass, entry, "S-NEW")).state == "18.0"


async def test_a_new_centre_keeps_the_entities_and_replaces_the_markers(hass: HomeAssistant, enable_custom_integrations) -> None:
    elsewhere = {"E30": _station("E30", "S-ELSEWHERE", "Am anderen Ort", "Hauptstrasse 1", distance=2.0)}
    answer = {"stations": _stations()}
    with (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: dict(answer["stations"])) as fetch,
        patch(COORD + "get_price_cache", return_value=_Prices({})),
    ):
        entry = await _setup(hass, RADIUS, "radius_46.95_7.45_15.0")
        before = _rows(hass, entry)
        (device,) = _devices(hass, entry)
        old_markers = _rows(hass, entry, markers=True)
        assert len(old_markers) == 5

        answer["stations"] = elsewhere
        removed = _removed(hass)
        result = await _reconfigure(hass, entry, {CONF_LATITUDE: 47.05, CONF_LONGITUDE: 8.31, CONF_RADIUS_KM: 15})
        assert result["reason"] == "reconfigure_successful"

        assert entry.unique_id == "radius_47.05_8.31_15.0"
        assert fetch.call_args.args[1:4] == (47.05, 8.31, 15.0)
        assert _rows(hass, entry) == before
        assert hass.states.get(before[f"{entry.entry_id}_free"]).state == "1"
        assert [d.id for d in _devices(hass, entry)] == [device.id]
        assert list(_rows(hass, entry, markers=True)) == [f"{DOMAIN}_loc_{entry.entry_id}_S-ELSEWHERE"]
        assert sorted(removed) == sorted(old_markers.values())


async def test_place_and_radius_of_another_entry_are_still_refused(hass: HomeAssistant, enable_custom_integrations) -> None:
    def _entry(radius: float) -> MockConfigEntry:
        entry = MockConfigEntry(
            domain=DOMAIN, unique_id=f"radius_46.95_7.45_{radius}", title="Radius", data={**RADIUS, CONF_RADIUS_KM: radius}
        )
        entry.add_to_hass(hass)
        return entry

    async def _add(radius: float) -> dict:
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_MODE: MODE_RADIUS})
        return await hass.config_entries.flow.async_configure(result["flow_id"], {**PLACE, CONF_RADIUS_KM: radius})

    first, second = _entry(15.0), _entry(20.0)
    registry = er.async_get(hass)
    kept = registry.async_get_or_create("sensor", DOMAIN, f"{first.entry_id}_free", config_entry=first).entity_id
    with patch("custom_components.ich_tanke_strom.async_setup_entry", return_value=True):
        # Reconfigure cannot take the radius of the second entry at the same place.
        result = await _reconfigure(hass, first, {**PLACE, CONF_RADIUS_KM: 20})
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "already_configured")
        assert (first.unique_id, first.data[CONF_RADIUS_KM]) == ("radius_46.95_7.45_15.0", 15.0)
        assert registry.async_get(kept) is not None

        # After a change the entry is known under its new radius, and the old one is free again.
        result = await _reconfigure(hass, first, {**PLACE, CONF_RADIUS_KM: 25})
        assert result["reason"] == "reconfigure_successful"
        assert first.unique_id == "radius_46.95_7.45_25.0"
        assert registry.async_get(kept) is not None
        assert (await _add(25))["reason"] == "already_configured"
        assert (await _add(20))["reason"] == "already_configured"
        result = await _add(15)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["result"].unique_id == "radius_46.95_7.45_15.0"
        assert second.unique_id == "radius_46.95_7.45_20.0"


# ----- favorites -----------------------------------------------------------------


async def test_another_favorite_charge_point_keeps_the_entities(hass: HomeAssistant, enable_custom_integrations) -> None:
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "E1", CONF_FAVORITE_NAME: None}
    with _Sources():
        entry = await _setup(hass, data, "favorite_E1")
        registry = er.async_get(hass)
        before = _rows(hass, entry)
        assert len(before) == 7
        status = before[f"{entry.entry_id}_status"]
        assert status == f"sensor.charging_station_favorite_parkhaus_mitte_{entry.entry_id[-4:].lower()}"
        registry.async_update_entity(status, name="Charger at work")
        (device,) = _devices(hass, entry)
        removed = _removed(hass)

        result = await _reconfigure(hass, entry, {CONF_STATION_ID: "W1"}, {CONF_FAVORITE_SCOPE: SCOPE_SINGLE})
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reconfigure_successful")

        assert (entry.unique_id, entry.data[CONF_STATION_ID]) == ("favorite_W1", "W1")
        # The same rows: the entity ids still carry the name of the first charge point.
        assert _rows(hass, entry) == before
        assert removed == []
        assert registry.async_get(status).name == "Charger at work"
        assert hass.states.get(before[f"{entry.entry_id}_station_id"]).state == "W1"
        assert not [s for s in hass.states.async_all() if s.attributes.get("restored")]
        (after,) = _devices(hass, entry)
        assert (after.id, after.name) == (device.id, entry.title)
        assert "Raststätte West" in after.name


async def test_another_favorite_site_keeps_the_site_sensors_only(hass: HomeAssistant, enable_custom_integrations) -> None:
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S-MITTE", CONF_FAVORITE_NAME: None}
    with _Sources():
        entry = await _setup(hass, data, "favorite_location_S-MITTE")
        registry = er.async_get(hass)
        stem = f"sensor.charging_station_favorite_location_parkhaus_mitte_{entry.entry_id[-4:].lower()}"
        before = _rows(hass, entry)
        site_keys = ("available", "site_status", "price", "price_kwh", "available_ccs2")
        assert before[f"{entry.entry_id}_available"] == stem
        assert before[f"{entry.entry_id}_E2_status"] == f"{stem}_connector_2_status"
        assert f"{entry.entry_id}_available_chademo" in before
        registry.async_update_entity(stem, name="Chargers at the shop")
        (device,) = _devices(hass, entry)
        removed = _removed(hass)

        result = await _reconfigure(hass, entry, {CONF_STATION_ID: "W2"}, {CONF_FAVORITE_SCOPE: SCOPE_SITE})
        assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "reconfigure_successful")

        assert (entry.unique_id, entry.data[CONF_STATION_LOCATION_ID]) == ("favorite_location_S-WEST", "S-WEST")
        after = _rows(hass, entry)
        # The sensors of the site, and the count of the plug type both sites have, keep their rows.
        for key in site_keys:
            assert after[f"{entry.entry_id}_{key}"] == before[f"{entry.entry_id}_{key}"]
        assert registry.async_get(stem).name == "Chargers at the shop"
        assert (hass.states.get(stem).state, hass.states.get(stem).attributes["count_total"]) == ("2", 3)
        # The charge points of the first site and its CHAdeMO count are gone, not left as orphans.
        assert not [unique_id for unique_id in after if "_E1_" in unique_id or "_E2_" in unique_id]
        assert f"{entry.entry_id}_available_chademo" not in after
        gone = [entity_id for unique_id, entity_id in before.items() if unique_id not in after]
        assert len(gone) == 11 and sorted(removed) == sorted(gone)
        assert not [s for s in hass.states.async_all() if s.attributes.get("restored")]
        # The charge points of the new site are numbered from one.
        new_stem = f"sensor.charging_station_favorite_location_raststatte_west_{entry.entry_id[-4:].lower()}"
        assert [after[f"{entry.entry_id}_{evse_id}_status"] for evse_id in ("W1", "W2", "W3")] == [
            f"{new_stem}_connector_{number}_status" for number in (1, 2, 3)
        ]
        assert [d.id for d in _devices(hass, entry)] == [device.id]


async def test_a_favorite_changed_between_charge_point_and_site(hass: HomeAssistant, enable_custom_integrations) -> None:
    data = {CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "E1", CONF_FAVORITE_NAME: None}
    with _Sources():
        entry = await _setup(hass, data, "favorite_E1")
        before = _rows(hass, entry)
        (device,) = _devices(hass, entry)
        removed = _removed(hass)

        # Charge point -> its whole site: only the two price sensors exist for both.
        result = await _reconfigure(hass, entry, {CONF_STATION_ID: "E1"}, {CONF_FAVORITE_SCOPE: SCOPE_SITE})
        assert result["reason"] == "reconfigure_successful"
        assert entry.data[CONF_ENTRY_TYPE] == ENTRY_TYPE_FAVORITE_LOCATION
        site = _rows(hass, entry)
        for key in ("price", "price_kwh"):
            assert site[f"{entry.entry_id}_{key}"] == before[f"{entry.entry_id}_{key}"]
        for key in ("status", "power", "plug_type", "operator", "station_id"):
            assert f"{entry.entry_id}_{key}" not in site
        assert {f"{entry.entry_id}_available", f"{entry.entry_id}_site_status", f"{entry.entry_id}_E2_status"} <= set(site)
        assert sorted(removed) == sorted(before[f"{entry.entry_id}_{key}"] for key in ("status", "power", "plug_type", "operator", "station_id"))
        assert not [s for s in hass.states.async_all() if s.attributes.get("restored")]

        # And back to a single charge point: the sensors of the site are gone.
        result = await _reconfigure(hass, entry, {CONF_STATION_ID: "E2"}, {CONF_FAVORITE_SCOPE: SCOPE_SINGLE})
        assert result["reason"] == "reconfigure_successful"
        single = _rows(hass, entry)
        assert set(single) == set(before)
        for key in ("price", "price_kwh"):
            assert single[f"{entry.entry_id}_{key}"] == before[f"{entry.entry_id}_{key}"]
        assert not [s for s in hass.states.async_all() if s.attributes.get("restored")]
        assert [d.id for d in _devices(hass, entry)] == [device.id]
