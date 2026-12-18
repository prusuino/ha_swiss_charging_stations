"""Entity names, error messages and defaults that come from the translation
files: every entity keeps the entity id, the unique id and the name it had
while the names were built in Python, in all four languages; the failures
of a refresh carry a translation key; the fixed icons are in icons.json;
and the per-charge-point details few people need start disabled on a new
installation only."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.ich_tanke_strom.const import (
    CONF_ENTRY_TYPE,
    CONF_FAVORITE_NAME,
    CONF_PLUG_TYPE_SENSORS,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_ID,
    DOMAIN,
    ENTRY_TYPE_FAVORITE,
    ENTRY_TYPE_FAVORITE_LOCATION,
)

from .test_prices import CCS, COORD, PRICES, RADIUS, _Prices, _station, _stations

LANGUAGES = ("en", "de", "fr", "it")
COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN

RADIUS_ID = "01JTESTENTRY0000000000RA01"
FAVORITE_ID = "01JTESTENTRY0000000000FA02"
SITE_ID = "01JTESTENTRY0000000000SI03"

# The radius device is named by the integration (unchanged), a favorite's by the entry title.
RADIUS_DEVICE = {
    "en": "Charging Stations Switzerland (Radius 15.0 km)",
    "de": "Ladestationen Schweiz (Umkreis 15.0 km)",
    "fr": "Bornes de recharge Suisse (Rayon 15.0 km)",
    "it": "Stazioni di ricarica Svizzera (Raggio 15.0 km)",
}
FAVORITE_DEVICE = "Charging Station Parkhaus Mitte"
SITE_DEVICE = "Charging Site Mitte"

# unique id (without the entry id) -> entity id, and the entity's own name in en, de, fr, it:
# exactly what the integration produced before the names moved to the translation files.
RADIUS_ENTITIES = {
    "number:min_power_kw": ("number.charging_stations_min_power_kw_15km_ra01", (
        "Charging Stations Minimum Power", "Ladestationen Mindestleistung",
        "Bornes de recharge puissance minimale", "Stazioni di ricarica potenza minima")),
    "select:plug_type": ("select.charging_stations_plug_type_15km_ra01", (
        "Charging Stations Plug Type", "Ladestationen Steckertyp",
        "Bornes de recharge type de connecteur", "Stazioni di ricarica tipo di connettore")),
    "select:status": ("select.charging_stations_status_15km_ra01", (
        "Charging Stations Status", "Ladestationen Status", "Bornes de recharge statut", "Stazioni di ricarica stato")),
    "select:operator": ("select.charging_stations_operator_15km_ra01", (
        "Charging Stations Operator", "Ladestationen Betreiber",
        "Bornes de recharge exploitant", "Stazioni di ricarica gestore")),
    "sensor:free": ("sensor.charging_stations_available_15km_ra01", (
        "Charging Stations Free", "Ladestationen frei", "Bornes de recharge libres", "Stazioni di ricarica libere")),
    "sensor:free_ccs2": ("sensor.charging_stations_available_15km_ra01_ccs2", (
        "Charging Stations Free CCS Combo 2", "Ladestationen frei CCS Combo 2",
        "Bornes de recharge libres CCS Combo 2", "Stazioni di ricarica libere CCS Combo 2")),
    "sensor:cheapest": ("sensor.charging_stations_cheapest_15km_ra01", (
        "Cheapest Available Charging Station", "Günstigste freie Ladestation",
        "Borne libre la moins chère", "Stazione libera più economica")),
}
FAVORITE_STEM = "sensor.charging_station_favorite_parkhaus_mitte_fa02"
FAVORITE_ENTITIES = {
    "sensor:status": (FAVORITE_STEM, ("Status", "Status", "Statut", "Stato")),
    "sensor:power": (f"{FAVORITE_STEM}_power_kw", (
        "Charging Power", "Ladeleistung", "Puissance de charge", "Potenza di ricarica")),
    "sensor:plug_type": (f"{FAVORITE_STEM}_plug_type", (
        "Plug Type", "Steckertyp", "Type de connecteur", "Tipo di connettore")),
    "sensor:operator": (f"{FAVORITE_STEM}_operator", ("Operator", "Betreiber", "Exploitant", "Gestore")),
    "sensor:station_id": (f"{FAVORITE_STEM}_station_id", ("Station ID", "Station-ID", "ID de la borne", "ID stazione")),
    "sensor:price": (f"{FAVORITE_STEM}_price", ("Price", "Preis", "Prix", "Prezzo")),
    "sensor:price_kwh": (f"{FAVORITE_STEM}_price_kwh", ("Price per kWh", "Preis pro kWh", "Prix par kWh", "Prezzo per kWh")),
}
SITE_STEM = "sensor.charging_station_favorite_location_mitte_si03"
POINT = ("Charge Point", "Ladepunkt", "Point de charge", "Punto di ricarica")
SITE_ENTITIES = {
    "sensor:available": (SITE_STEM, (
        "Available Charge Points", "Freie Ladepunkte", "Points de charge disponibles", "Punti di ricarica disponibili")),
    "sensor:available_ccs2": (f"{SITE_STEM}_available_ccs2", (
        "Available Charge Points CCS Combo 2", "Freie Ladepunkte CCS Combo 2",
        "Points de charge disponibles CCS Combo 2", "Punti di ricarica disponibili CCS Combo 2")),
    "sensor:site_status": (f"{SITE_STEM}_status", ("Status", "Status", "Statut", "Stato")),
    "sensor:price": (f"{SITE_STEM}_price", ("Price", "Preis", "Prix", "Prezzo")),
    "sensor:price_kwh": (f"{SITE_STEM}_price_kwh", ("Price per kWh", "Preis pro kWh", "Prix par kWh", "Prezzo per kWh")),
}
for _n, _evse in ((1, "E1"), (2, "E2")):
    for _part, _object, _names in (
        ("status", "status", ("Status", "Status", "Statut", "Stato")),
        ("power", "power_kw", ("Charging Power", "Ladeleistung", "Puissance de charge", "Potenza di ricarica")),
        ("plug_type", "plug_type", ("Plug Type", "Steckertyp", "Type de connecteur", "Tipo di connettore")),
        ("operator", "operator", ("Operator", "Betreiber", "Exploitant", "Gestore")),
        ("station_id", "station_id", ("Station ID", "Station-ID", "ID de la borne", "ID stazione")),
    ):
        SITE_ENTITIES[f"sensor:{_evse}_{_part}"] = (
            f"{SITE_STEM}_connector_{_n}_{_object}",
            tuple(f"{point} {_n} {name}" for point, name in zip(POINT, _names)),
        )

# Map markers have no device; their entity id follows their name, so it depends on the language.
MARKER_WORD = ("Charging Station", "Ladestation", "Borne de recharge", "Stazione di ricarica")
MARKER_FALLBACK = ("Charging station", "Ladestation", "Borne de recharge", "Stazione di ricarica")
MARKER_OBJECT = ("charging_station", "ladestation", "borne_de_recharge", "stazione_di_ricarica")
MARKERS = {
    "S-MITTE": ("150kw_parkhaus_mitte", "150kW – Parkhaus Mitte"),
    "S-WEST": ("150kw_raststatte_west", "150kW – Raststätte West"),
    "S-FULL": ("150kw_billig_und_besetzt", "150kW – Billig und besetzt"),
    "S-NOPRICE": ("150kw_ohne_preis", "150kW – Ohne Preis"),
    "S-SLOW": ("22kw_quartier_langsam", "22kW – Quartier langsam"),
    "S-ODD": (None, None),  # neither a name nor a town nor a power: "Charging Station – Charging station"
}

DISABLED_BY_DEFAULT = {f"sensor:{evse}_{part}" for evse in ("E1", "E2") for part in ("operator", "station_id")}


def _site() -> dict[str, dict]:
    return {
        "E1": _station("E1", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1"),
        "E2": _station("E2", "S-MITTE", "Parkhaus Mitte", "Bahnhofstrasse 1", status="Occupied"),
    }


def _radius_stations() -> dict[str, dict]:
    return {**_stations(), "E10": {**_station("E10", "S-ODD", None, "Feldweg 8", power=0), "city": None}}


def _patches():
    return (
        patch(COORD + "async_fetch_stations", side_effect=lambda *args: _radius_stations()),
        patch(COORD + "async_fetch_station_by_id", side_effect=lambda hass, evse_id: _site()["E1"]),
        patch(COORD + "async_fetch_station_location", side_effect=lambda hass, location_id: _site()),
        patch(COORD + "get_price_cache", return_value=_Prices(PRICES)),
    )


def _entries() -> dict[str, MockConfigEntry]:
    return {
        "radius": MockConfigEntry(
            domain=DOMAIN, unique_id="radius", title="Radius", data=RADIUS, entry_id=RADIUS_ID,
            options={CONF_PLUG_TYPE_SENSORS: [CCS]},
        ),
        "favorite": MockConfigEntry(
            domain=DOMAIN, unique_id="favorite", title=FAVORITE_DEVICE, entry_id=FAVORITE_ID,
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE, CONF_STATION_ID: "E1", CONF_FAVORITE_NAME: None},
        ),
        "site": MockConfigEntry(
            domain=DOMAIN, unique_id="site", title=SITE_DEVICE, entry_id=SITE_ID,
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S-MITTE", CONF_FAVORITE_NAME: "Mitte"},
        ),
    }


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _rows(hass: HomeAssistant, entry: MockConfigEntry, *, markers: bool) -> dict[str, er.RegistryEntry]:
    rows = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    prefix = f"{entry.entry_id}_"
    return {
        f"{row.domain}:{row.unique_id.removeprefix(prefix)}": row
        for row in rows
        if (row.domain == "geo_location") is markers
    }


@pytest.mark.parametrize("language", LANGUAGES)
async def test_entity_ids_unique_ids_and_names_are_unchanged(hass: HomeAssistant, enable_custom_integrations, language) -> None:
    hass.config.language = language
    index = LANGUAGES.index(language)
    entries = _entries()
    p1, p2, p3, p4 = _patches()
    with p1, p2, p3, p4:
        for entry in entries.values():
            await _setup(hass, entry)

    devices = dr.async_get(hass)
    for kind, expected, device_name in (
        ("radius", RADIUS_ENTITIES, RADIUS_DEVICE[language]),
        ("favorite", FAVORITE_ENTITIES, FAVORITE_DEVICE),
        ("site", SITE_ENTITIES, SITE_DEVICE),
    ):
        entry = entries[kind]
        (device,) = dr.async_entries_for_config_entry(devices, entry.entry_id)
        assert (device.name, device.identifiers) == (device_name, {(DOMAIN, entry.entry_id)})
        rows = _rows(hass, entry, markers=False)
        assert set(rows) == set(expected)  # the same unique ids as before, none added, none lost
        for key, (entity_id, names) in expected.items():
            row = rows[key]
            assert row.entity_id == entity_id
            assert (row.has_entity_name, row.original_name, row.device_id) == (True, names[index], device.id)
            state = hass.states.get(entity_id)
            if key in DISABLED_BY_DEFAULT and kind == "site":
                assert state is None
            else:
                # Home Assistant puts the device name in front, as it did before.
                assert state.attributes["friendly_name"] == f"{device_name} {names[index]}"

    markers = _rows(hass, entries["radius"], markers=True)
    assert set(markers) == {f"geo_location:{DOMAIN}_loc_{RADIUS_ID}_{site}" for site in MARKERS}
    for site, (object_id, label) in MARKERS.items():
        row = markers[f"geo_location:{DOMAIN}_loc_{RADIUS_ID}_{site}"]
        if label is None:
            object_id, label = MARKER_OBJECT[index], f"– {MARKER_FALLBACK[index]}"
        assert row.entity_id == f"geo_location.{MARKER_OBJECT[index]}_{object_id}"
        assert hass.states.get(row.entity_id).attributes["friendly_name"] == f"{MARKER_WORD[index]} {label}"


async def test_names_as_a_user_reads_them(hass: HomeAssistant, enable_custom_integrations) -> None:
    """A few complete names, spelled out as they stood before the change."""
    hass.config.language = "de"
    p1, p2, p3, p4 = _patches()
    with p1, p2, p3, p4:
        for entry in _entries().values():
            await _setup(hass, entry)
    names = {
        "sensor.charging_stations_available_15km_ra01": "Ladestationen Schweiz (Umkreis 15.0 km) Ladestationen frei",
        "sensor.charging_stations_available_15km_ra01_ccs2": "Ladestationen Schweiz (Umkreis 15.0 km) Ladestationen frei CCS Combo 2",
        "number.charging_stations_min_power_kw_15km_ra01": "Ladestationen Schweiz (Umkreis 15.0 km) Ladestationen Mindestleistung",
        f"{FAVORITE_STEM}_power_kw": "Charging Station Parkhaus Mitte Ladeleistung",
        f"{SITE_STEM}_connector_2_status": "Charging Site Mitte Ladepunkt 2 Status",
        f"{SITE_STEM}_available_ccs2": "Charging Site Mitte Freie Ladepunkte CCS Combo 2",
        "geo_location.ladestation_150kw_parkhaus_mitte": "Ladestation 150kW – Parkhaus Mitte",
    }
    for entity_id, name in names.items():
        assert hass.states.get(entity_id).attributes["friendly_name"] == name


async def test_details_per_charge_point_start_disabled_on_a_new_installation_only(
    hass: HomeAssistant, enable_custom_integrations
) -> None:
    entries = _entries()
    registry = er.async_get(hass)
    p1, p2, p3, p4 = _patches()
    with p1, p2, p3, p4:
        for entry in entries.values():
            await _setup(hass, entry)
        for kind, entry in entries.items():
            for key, row in {**_rows(hass, entry, markers=False), **_rows(hass, entry, markers=True)}.items():
                disabled = kind == "site" and key in DISABLED_BY_DEFAULT
                assert (row.disabled_by is er.RegistryEntryDisabler.INTEGRATION) is disabled, key
                assert (hass.states.get(row.entity_id) is None) is disabled, key
        # What they would show is in the summary sensor all the same.
        summary = hass.states.get(SITE_STEM)
        assert summary.attributes["operator"] == "CH*OPX"
        assert [c["evse_id"] for c in summary.attributes["connectors"]] == ["E1", "E2"]

        # An installation that already has these sensors keeps them: Home Assistant
        # applies the default only when it registers an entity for the first time.
        await hass.config_entries.async_remove(SITE_ID)
        await hass.async_block_till_done()
        existing = MockConfigEntry(
            domain=DOMAIN, unique_id="existing", title="Charging Site Alt", entry_id="01JTESTENTRY0000000000EX04",
            data={CONF_ENTRY_TYPE: ENTRY_TYPE_FAVORITE_LOCATION, CONF_STATION_LOCATION_ID: "S-MITTE", CONF_FAVORITE_NAME: "Alt"},
        )
        existing.add_to_hass(hass)
        for part in ("operator", "station_id"):
            registry.async_get_or_create(
                "sensor", DOMAIN, f"{existing.entry_id}_E1_{part}", config_entry=existing, suggested_object_id=f"old_{part}"
            )
        assert await hass.config_entries.async_setup(existing.entry_id)
        await hass.async_block_till_done()
        assert (hass.states.get("sensor.old_operator").state, hass.states.get("sensor.old_station_id").state) == ("CH*OPX", "E1")
        assert registry.async_get("sensor.old_operator").disabled_by is None


async def test_failed_refreshes_carry_a_translation(hass: HomeAssistant, enable_custom_integrations) -> None:
    entries = _entries()
    p1, p2, p3, p4 = _patches()
    with p1 as stations, p2 as station, p3 as site, p4:
        for entry in entries.values():
            await _setup(hass, entry)

        for kind, fetch in (("radius", stations), ("favorite", station), ("site", site)):
            fetch.side_effect = OSError("down")
            coordinator = entries[kind].runtime_data
            await coordinator.async_refresh()
            failure = coordinator.last_exception
            assert (failure.translation_domain, failure.translation_key) == (DOMAIN, "unreachable")
            assert failure.translation_placeholders == {"error": "down"}
            assert str(failure) == "ich-tanke-strom.ch unreachable: down"  # the log line stays as it was

        station.side_effect = lambda hass, evse_id: None
        coordinator = entries["favorite"].runtime_data
        await coordinator.async_refresh()
        failure = coordinator.last_exception
        assert (failure.translation_key, failure.translation_placeholders) == ("favorite_missing", {"station": "E1"})
        assert str(failure) == "Station E1 no longer found in ich-tanke-strom.ch data"

        site.side_effect = lambda hass, location_id: {}
        coordinator = entries["site"].runtime_data
        await coordinator.async_refresh()
        failure = coordinator.last_exception
        assert (failure.translation_key, failure.translation_placeholders) == ("site_missing", {"station": "S-MITTE"})
        assert str(failure) == "Location S-MITTE no longer has any connectors in ich-tanke-strom.ch data"
        await hass.async_block_till_done()


@pytest.mark.parametrize("name", ["strings.json", *(f"translations/{language}.json" for language in LANGUAGES)])
def test_every_language_has_the_messages_and_names(name) -> None:
    texts = json.loads((COMPONENT / name).read_text(encoding="utf-8"))
    messages = {key: value["message"] for key, value in texts["exceptions"].items()}
    assert set(messages) == {"unreachable", "favorite_missing", "site_missing", "favorite_not_in_api"}
    assert "{error}" in messages["unreachable"]
    assert "{station}" in messages["favorite_missing"] and "{station}" in messages["site_missing"]
    assert "{station}" in messages["favorite_not_in_api"]
    names = texts["entity"]
    assert "{site}" in names["geo_location"]["site"]["name"]
    assert all("{plug}" in names["sensor"][key]["name"] for key in ("free_plug", "available_plug"))
    assert all("{n}" in value["name"] for key, value in names["sensor"].items() if key.startswith("connector_"))


# The icons that never change, as they were set in code before. The status sensors and the
# map markers are missing on purpose: their icon follows the status, and their state is a
# localized text icons.json cannot key on, so those three keep their icon in code.
FIXED_ICONS = {
    "number": {"min_power": "mdi:ev-station"},
    "select": {"plug_type": "mdi:power-plug-outline", "status": "mdi:ev-plug-ccs2", "operator": "mdi:domain"},
    "sensor": {
        "free": "mdi:ev-station",
        "free_plug": "mdi:ev-plug-ccs2",
        "cheapest": "mdi:cash",
        "price": "mdi:cash",
        "price_kwh": "mdi:cash",
        "power": "mdi:lightning-bolt",
        "plug_type": "mdi:power-plug-outline",
        "operator": "mdi:domain",
        "station_id": "mdi:identifier",
        "available": "mdi:ev-station",
        "available_plug": "mdi:ev-plug-ccs2",
        "connector_power": "mdi:lightning-bolt",
        "connector_plug_type": "mdi:power-plug-outline",
        "connector_operator": "mdi:domain",
        "connector_station_id": "mdi:identifier",
    },
}
ICON_IN_CODE = {("sensor", "status"), ("sensor", "connector_status"), ("geo_location", "site")}


def test_fixed_icons_are_in_the_icon_file() -> None:
    icons = json.loads((COMPONENT / "icons.json").read_text(encoding="utf-8"))["entity"]
    assert {p: {key: value["default"] for key, value in keys.items()} for p, keys in icons.items()} == FIXED_ICONS
    # Every named entity has its icon in the file or is one of the three that follow the status.
    names = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))["entity"]
    named = {(platform, key) for platform, keys in names.items() for key in keys}
    assert named == {(p, key) for p, keys in FIXED_ICONS.items() for key in keys} | ICON_IN_CODE


async def test_only_the_icons_that_follow_the_status_stay_a_state_attribute(
    hass: HomeAssistant, enable_custom_integrations
) -> None:
    entries = _entries()
    p1, p2, p3, p4 = _patches()
    with p1, p2, p3, p4:
        for entry in entries.values():
            await _setup(hass, entry)
    seen = set()
    for entry in entries.values():
        for row in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
            state = hass.states.get(row.entity_id)
            if state is None:  # disabled by default
                continue
            seen.add((row.domain, row.translation_key))
            if (row.domain, row.translation_key) in ICON_IN_CODE:
                assert state.attributes["icon"].startswith("mdi:"), row.entity_id
            else:
                assert "icon" not in state.attributes, row.entity_id
                assert row.translation_key in FIXED_ICONS[row.domain], row.entity_id
    assert ICON_IN_CODE <= seen
    assert hass.states.get(FAVORITE_STEM).attributes["icon"] == "mdi:ev-station"  # available
    assert hass.states.get(f"{SITE_STEM}_connector_2_status").attributes["icon"] == "mdi:car-electric"  # occupied
