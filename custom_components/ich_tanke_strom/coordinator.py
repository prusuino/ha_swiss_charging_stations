"""DataUpdateCoordinator for charging stations from ich-tanke-strom.ch (BFE/EnergieSchweiz).

Uses the official WFS/GeoServer REST API, no authentication required. Bbox
query (rough server-side pre-filtering) plus exact Haversine distance
filtering in code — a tested DWITHIN radius query did not return correctly
filtered results on this server. When the WFS fails, the same data is read
from the OICP files on data.geo.admin.ch and filtered locally (oicp.py).
When neither delivers, as since 18 December 2026, the stations come from the
new API alone (ocpi.py), which does not list every charge point yet.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Any

from aiohttp import ClientTimeout

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .issues import IssueReporter
from .const import (
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_MIN_POWER_KW,
    CONF_OPERATOR,
    CONF_PLUG_TYPE,
    CONF_RADIUS_KM,
    CONF_STATION_ID,
    CONF_STATION_LOCATION_EVSE_IDS,
    CONF_STATION_LOCATION_ID,
    CONF_STATUS,
    DEFAULT_MIN_POWER_KW,
    DOMAIN,
    FETCH_TIMEOUT_SECONDS,
    FILTER_ALL,
    KM_PER_DEGREE,
    KNOWN_PLUG_TYPES,
    STATUS_AVAILABLE,
    STATUS_OCCUPIED,
    UPDATE_INTERVAL_MINUTES,
    WFS_URL,
)
from .ocpi import OcpiCache, get_ocpi_cache
from .oicp import OicpCache, get_oicp_cache
from .prices import annotate_prices, energy_price, get_price_cache

_LOGGER = logging.getLogger(__name__)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _parse_station(feature: dict[str, Any], lat: float | None = None, lon: float | None = None) -> dict[str, Any] | None:
    props = feature.get("properties", {})
    geom = feature.get("geometry", {})
    coords = geom.get("coordinates")
    if not coords or len(coords) < 2:
        return None
    station_lon, station_lat = coords[0], coords[1]

    # The source serializes single-element complex fields inconsistently —
    # a handful of stations return these as a bare dict instead of a list
    # (observed live for ChargingStationNames, 2 of ~6,000 stations), which
    # used to crash the whole radius refresh. Normalize everything.
    facilities = [f for f in _as_list(props.get("ChargingFacilities")) if isinstance(f, dict)]
    power_kw = max(((f.get("Power") or 0) for f in facilities), default=0)

    plugs = list(_as_list(props.get("Plugs")))
    names = [n for n in _as_list(props.get("ChargingStationNames")) if isinstance(n, dict)]

    address = props.get("Address", {}) or {}
    evse_id = props.get("EvseID")
    station_id = feature.get("id") or evse_id
    distance_km = (
        round(haversine_km(lat, lon, station_lat, station_lon), 2) if lat is not None and lon is not None else None
    )

    return {
        "id": station_id,
        "evse_id": evse_id,
        "charging_station_id": props.get("ChargingStationId"),
        "latitude": station_lat,
        "longitude": station_lon,
        "distance_km": distance_km,
        "status": props.get("EvseStatus") or "Unknown",
        "power_kw": power_kw,
        "plugs": plugs,
        "operator": props.get("OperatorID"),
        "station_name": names[0].get("value") if names else None,
        "street": address.get("Street"),
        "city": address.get("City"),
        "postal_code": address.get("PostalCode"),
        "last_update": props.get("lastUpdate"),
        "open_24h": props.get("IsOpen24Hours"),
        "opening_times": [o for o in _as_list(props.get("OpeningTimes")) if isinstance(o, dict)],
        "payment_options": props.get("PaymentOptions") or [],
        "renewable_energy": props.get("RenewableEnergy"),
        "accessibility": props.get("Accessibility"),
    }


# Errors that mean "the WFS did not deliver": network, HTTP status, timeout,
# or a body that is not the expected JSON.
_WFS_ERRORS = (aiohttp.ClientError, TimeoutError, OSError, ValueError)


async def _wfs_features(hass: HomeAssistant, params: dict[str, Any], timeout: int) -> list[dict[str, Any]] | None:
    """Features from the WFS, or None when it failed or is resting after a
    failure; the caller then answers from the OICP files (see oicp.py)."""
    cache = get_oicp_cache(hass)
    if not cache.wfs_usable():
        return None
    session = async_get_clientsession(hass)
    try:
        async with session.get(WFS_URL, params=params, timeout=ClientTimeout(total=timeout)) as resp:
            resp.raise_for_status()
            data = await resp.json(content_type=None)
        features = data.get("features")
        if not isinstance(features, list):
            raise ValueError("WFS answer has no feature list")
    except _WFS_ERRORS as err:
        cache.wfs_failed(err)
        return None
    cache.wfs_ok()
    return features


async def _previous_features(hass: HomeAssistant, params: dict[str, Any], timeout: int, from_files: Callable[[OicpCache], list[dict[str, Any]]]) -> list[dict[str, Any]] | None:
    """Features of the previous source: from the WFS, else from the OICP
    files through `from_files(cache)`. None when neither delivers; the
    caller then goes on with the new API alone."""
    features = await _wfs_features(hass, params, timeout)
    if features is not None:
        return features
    cache = get_oicp_cache(hass)
    try:
        await cache.async_ensure_fresh(hass)
    except Exception as err:  # noqa: BLE001 - whatever the reason, the files did not deliver
        cache.files_failed(err)
        return None
    cache.files_ok()
    result: list[dict[str, Any]] | None = from_files(cache)
    return result


def previous_source_delivers(hass: HomeAssistant) -> bool:
    """False while neither the WFS nor the OICP files deliver charge points.
    A favorite that is not found then is not gone: the new API, the only
    source left, just does not list it."""
    return get_oicp_cache(hass).delivering


def _need_the_api(ocpi: OcpiCache) -> None:
    """Raises while the new API cannot be read: whether it lists a charge
    point or a site is then not known, and "not listed" would be wrong."""
    if not ocpi.usable():
        raise ConnectionError("the new API of ich-tanke-strom.ch does not deliver data")


def _need_a_source(features: list[dict[str, Any]] | None, ocpi: OcpiCache) -> list[dict[str, Any]]:
    """The features to go on with; raises when no source delivered at all."""
    if features is not None:
        return features
    if not ocpi.usable():
        raise ConnectionError("neither the previous sources nor the new API of ich-tanke-strom.ch deliver data")
    return []


async def _ocpi(hass: HomeAssistant) -> OcpiCache:
    """The new API of ich-tanke-strom.ch, brought up to date (see ocpi.py).
    Never raises; while it cannot be read it simply contributes nothing."""
    cache = get_ocpi_cache(hass)
    await cache.async_ensure_fresh(hass)
    return cache


async def async_fetch_stations(hass: HomeAssistant, lat: float, lon: float, radius_km: float) -> dict[str, dict[str, Any]]:
    lat_delta = radius_km / KM_PER_DEGREE
    lon_delta = radius_km / (KM_PER_DEGREE * max(0.1, math.cos(math.radians(lat))))
    bbox = f"{lon - lon_delta},{lat - lat_delta},{lon + lon_delta},{lat + lat_delta}"

    params = {
        "service": "WFS",
        "version": "1.0.0",
        "request": "GetFeature",
        "typeName": "ich-tanke-strom:evse",
        "outputFormat": "application/json",
        # Only the properties _parse_station actually reads — roughly halves
        # response size and server time on large radii. Feature ids (used as
        # stable entity unique_ids) are unaffected, verified against the
        # unslimmed response.
        "propertyName": (
            "EvseID,ChargingStationId,EvseStatus,ChargingFacilities,Plugs,"
            "Address,ChargingStationNames,OperatorID,lastUpdate,IsOpen24Hours,"
            "OpeningTimes,PaymentOptions,RenewableEnergy,Accessibility,geometry"
        ),
        "cql_filter": f"bbox(geometry,{bbox})",
    }
    features = await _previous_features(
        hass, params, FETCH_TIMEOUT_SECONDS, lambda files: files.features_in_area(lat, lon, radius_km)
    )
    ocpi = await _ocpi(hass)
    features = _need_a_source(features, ocpi)

    stations: dict[str, dict[str, Any]] = {}
    for feature in features:
        try:
            station = _parse_station(feature, lat, lon)
        except Exception:  # noqa: BLE001 - one malformed feature must never kill the whole refresh
            _LOGGER.debug("Skipping malformed station feature %s", feature.get("id"), exc_info=True)
            continue
        if station is None:
            continue
        if station["distance_km"] > radius_km:
            continue
        stations[station["id"]] = station

    # Live status from the new API for the charge points it knows, and the
    # charge points only it lists.
    ocpi.apply_status(stations)
    for station_id, station in ocpi.additional_stations(lat, lon, radius_km, stations).items():
        station["distance_km"] = round(haversine_km(lat, lon, station["latitude"], station["longitude"]), 2)
        if station["distance_km"] <= radius_km:
            stations[station_id] = station
    return stations


async def async_fetch_station_by_id(hass: HomeAssistant, evse_id: str) -> dict[str, Any] | None:
    """Fetch a single station's current data by its EvseID — the stable,
    human/QR-code-facing identifier printed on the charger itself and shown
    on ich-tanke-strom.ch, as opposed to the opaque WFS feature id used to
    key the radius view's stations dict. Independent of any location/radius,
    used both to validate a favorite during setup and to refresh it
    afterwards. Returns None if no station matches."""
    escaped_id = evse_id.replace("'", "''")  # CQL string-literal escaping
    params = {
        "service": "WFS",
        "version": "1.0.0",
        "request": "GetFeature",
        "typeName": "ich-tanke-strom:evse",
        "outputFormat": "application/json",
        "cql_filter": f"EvseID='{escaped_id}'",
    }
    features = await _previous_features(hass, params, 30, lambda files: files.features_by_evse_ids([evse_id]))
    ocpi = await _ocpi(hass)
    features = _need_a_source(features, ocpi)
    if not features:
        # A charge point only the new API lists.
        _need_the_api(ocpi)
        return ocpi.station_by_evse_id(evse_id)
    station = _parse_station(features[0])
    if station is not None:
        ocpi.apply_status({station["id"]: station})
    return station


async def async_fetch_stations_by_evse_ids(hass: HomeAssistant, evse_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Fetch specific connectors by their EvseIDs. Used to refresh a location
    favorite whose group was formed via the address fallback in
    group_by_location, where no single ChargingStationId covers the whole
    site. Returns a dict keyed by evse_id, empty if none of them exist
    anymore."""
    escaped = ",".join(f"'{e.replace(chr(39), chr(39) * 2)}'" for e in evse_ids)
    params = {
        "service": "WFS",
        "version": "1.0.0",
        "request": "GetFeature",
        "typeName": "ich-tanke-strom:evse",
        "outputFormat": "application/json",
        "cql_filter": f"EvseID IN ({escaped})",
    }
    features = await _previous_features(hass, params, 30, lambda files: files.features_by_evse_ids(evse_ids))
    ocpi = await _ocpi(hass)
    features = _need_a_source(features, ocpi)
    stations: dict[str, dict[str, Any]] = {}
    for feature in features:
        station = _parse_station(feature)
        if station is None or not station.get("evse_id"):
            continue
        stations[station["evse_id"]] = station
    ocpi.apply_status(stations)
    for evse_id in evse_ids:
        if evse_id not in stations:
            station = ocpi.station_by_evse_id(evse_id)
            if station is not None:
                stations[station["evse_id"]] = station
    if not stations:
        _need_the_api(ocpi)
    return stations


async def async_fetch_station_location(hass: HomeAssistant, charging_station_id: str) -> dict[str, dict[str, Any]]:
    """Fetch every charge point (EVSE) sharing the given ChargingStationId —
    i.e. every connector at one physical site. Returns a dict keyed by
    evse_id, empty if the location no longer has any connectors."""
    ocpi = await _ocpi(hass)
    if charging_station_id.startswith("ocpi:"):
        # A site only the new API lists.
        _need_the_api(ocpi)
        return ocpi.stations_of_site(charging_station_id)
    escaped_id = charging_station_id.replace("'", "''")  # CQL string-literal escaping
    params = {
        "service": "WFS",
        "version": "1.0.0",
        "request": "GetFeature",
        "typeName": "ich-tanke-strom:evse",
        "outputFormat": "application/json",
        "cql_filter": f"ChargingStationId='{escaped_id}'",
    }
    features = await _previous_features(
        hass, params, 30, lambda files: files.features_by_station_id(charging_station_id)
    )
    features = _need_a_source(features, ocpi)
    stations: dict[str, dict[str, Any]] = {}
    for feature in features:
        station = _parse_station(feature)
        if station is None or not station.get("evse_id"):
            continue
        stations[station["evse_id"]] = station
    ocpi.apply_status(stations)
    return stations


SITE_RESOLVE_RADIUS_KM = 0.3


async def async_resolve_site(hass: HomeAssistant, station: dict[str, Any]) -> dict[str, Any] | None:
    """Expand one resolved connector to its full physical site.

    A direct EvseID or ChargingStationId lookup can under-count a site:
    several operators give each pole (Migros: CH*MIG*P*1797 vs *1813) or even
    each connector (aggregators, where ChargingStationId == EvseID) its own
    id, so only the operator+address merge in group_by_location sees the
    whole site. Fetch everything within a small radius around the connector's
    coordinates, group it, and return the merged group containing the
    connector — or None if it can't be resolved (caller falls back to the
    ungrouped result).
    """
    lat, lon = station.get("latitude"), station.get("longitude")
    evse_id = station.get("evse_id")
    if lat is None or lon is None or not evse_id:
        return None
    nearby = await async_fetch_stations(hass, lat, lon, SITE_RESOLVE_RADIUS_KM)
    for group in group_by_location(nearby).values():
        if evse_id in group["connectors"]:
            return group
    return None


def _address_key(street: str | None, postal_code: str | None, city: str | None) -> str | None:
    parts = [(street or "").strip().lower(), (postal_code or "").strip().lower(), (city or "").strip().lower()]
    if not any(parts):
        return None
    return "|".join(parts)


def lowest_price(prices: Any) -> str | None:
    """The price text with the lowest price per kWh; a text that names no
    price per kWh comes last."""
    priced = [text for text in prices if isinstance(text, str) and text]
    return min(priced, key=lambda text: (energy_price(text) is None, energy_price(text) or 0), default=None)


def group_by_location(stations: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Group EVSE-level station dicts by their physical site — many real
    charging sites have several connectors that all sit at identical GPS
    coordinates, so treating each one as its own map marker/entity produces
    stacked, indistinguishable results.

    Primary key is the API's ChargingStationId. That alone isn't enough
    though — verified against live data on 2026-07-17, two distinct cases
    still split one physical site into several groups: (1) several smaller
    operators (Tesla, various e-mobility CH aggregator IDs, MOVE/CCC) report
    no shared site ID at all, each connector echoing its own EvseID back as
    its ChargingStationId; (2) some operators (e.g. Migros/Migrol — reported
    by a user: "Migros | Möhlin 1" / "Migros | Möhlin 2") give each pole at
    one site its own real, distinct ChargingStationId. Both cases are caught
    by a second pass: any of the primary groups that share the same
    operator + street + postal_code + city get merged together. Groups whose
    key is unique already (the common case — GOFAST, Shell evpass, Migrol,
    Lidl, Energie 360°, ... — one real shared ChargingStationId, nothing else
    at that address+operator) pass through untouched, keeping their real
    ChargingStationId as location_id.

    Returns one summary dict per location: connector list plus aggregated
    count/availability, keyed by charging_station_id — or, for a merged
    group, a synthetic `addr_<hash>` id (flagged `is_synthetic: True`, since
    no single ChargingStationId covers the merged group anymore; see
    async_fetch_stations_by_evse_ids)."""
    groups: dict[str, dict[str, Any]] = {}
    for evse_id, s in stations.items():
        location_id = s.get("charging_station_id") or evse_id
        groups.setdefault(location_id, {"location_id": location_id, "connectors": {}})["connectors"][evse_id] = s

    merged: dict[str, dict[str, Any]] = {}
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for location_id, g in groups.items():
        first = next(iter(g["connectors"].values()))
        addr_key = _address_key(first.get("street"), first.get("postal_code"), first.get("city"))
        if addr_key is None:
            merged[location_id] = g
            continue
        key = (addr_key, (first.get("operator") or "").strip().lower())
        by_key.setdefault(key, []).append(g)

    for key, group_list in by_key.items():
        if len(group_list) == 1:
            g = group_list[0]
            merged[g["location_id"]] = g
            continue
        synthetic_id = f"addr_{hashlib.md5('|'.join(key).encode()).hexdigest()[:12]}"
        combined_connectors: dict[str, dict[str, Any]] = {}
        for g in group_list:
            combined_connectors.update(g["connectors"])
        merged[synthetic_id] = {"location_id": synthetic_id, "connectors": combined_connectors, "is_synthetic": True}

    for location_id, g in merged.items():
        connectors = g["connectors"]
        first = next(iter(connectors.values()))
        g["station_name"] = first.get("station_name")
        g["street"] = first.get("street")
        g["city"] = first.get("city")
        g["postal_code"] = first.get("postal_code")
        g["operator"] = first.get("operator")
        g["latitude"] = first.get("latitude")
        g["longitude"] = first.get("longitude")
        g["distance_km"] = first.get("distance_km")
        g["open_24h"] = first.get("open_24h")
        g["opening_times"] = first.get("opening_times") or []
        g["count_total"] = len(connectors)
        g["count_available"] = sum(1 for c in connectors.values() if c.get("status") == "Available")
        # Charge points without a reported status: not free, but not known
        # to be occupied either.
        g["count_unknown"] = sum(1 for c in connectors.values() if (c.get("status") or "Unknown") == "Unknown")
        # Published ad-hoc price, when the coordinator annotated one (see
        # prices.py). Prices belong to charge points and can differ within a
        # site (AC and DC): the site carries the lowest price per kWh.
        g["price"] = lowest_price(c.get("price") for c in connectors.values())
        g.setdefault("is_synthetic", False)
    return merged


def _parse_hhmm(value: Any) -> int | None:
    """'HH:MM' -> minutes since midnight, None if unparseable."""
    try:
        hours, minutes = str(value).split(":")
        return int(hours) * 60 + int(minutes)
    except (ValueError, AttributeError):
        return None


def is_open_now(opening_times: list[Any] | None, now: datetime | None = None) -> bool | None:
    """Evaluate the source's structured OpeningTimes schedule.

    Format (observed live, e.g. Migros):
    [{"on": "Saturday", "Period": [{"begin": "07:30", "end": "20:00"}]}, ...]

    Stations are all in Switzerland, so the schedule is evaluated in
    Europe/Zurich regardless of the HA instance's timezone. Returns None
    when no schedule data is present (24h sites leave OpeningTimes empty) —
    callers must treat that as "unknown", not "closed". A weekday absent
    from a non-empty schedule counts as closed on that day, except for the
    hours after midnight of a period that began the evening before.
    """
    if not opening_times:
        return None
    try:
        now = now or datetime.now(ZoneInfo("Europe/Zurich"))
        today, yesterday = API_WEEKDAYS[now.weekday()], API_WEEKDAYS[now.weekday() - 1]
        minutes = now.hour * 60 + now.minute
        for entry in opening_times:
            if not isinstance(entry, dict) or entry.get("on") not in (today, yesterday):
                continue
            for period in _as_list(entry.get("Period")):
                if not isinstance(period, dict):
                    continue
                begin = _parse_hhmm(period.get("begin"))
                end = _parse_hhmm(period.get("end"))
                if begin is None or end is None:
                    continue
                if end == 0:
                    end = 24 * 60  # "00:00" as an end is the midnight after, not the one before
                # An overnight period (e.g. 22:00-06:00) belongs to the day it
                # begins on: its hours after midnight are the next day's.
                overnight = begin > end
                if entry["on"] == today:
                    if begin <= minutes and (overnight or minutes < end):
                        return True
                elif overnight and minutes < end:
                    return True
        return False
    except Exception:  # noqa: BLE001 - malformed schedule data must never break a refresh
        return None


API_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def weekly_opening_periods(opening_times: list[Any] | None) -> dict[int, list[str]] | None:
    """The source's OpeningTimes schedule as weekday index (0 = Monday) ->
    sorted display periods ('07:30–20:00'). Days the schedule omits are
    absent (closed all day). Returns None when there is no usable schedule
    data at all (e.g. 24h sites leave OpeningTimes empty)."""
    if not opening_times:
        return None
    try:
        week: dict[int, list[str]] = {}
        for entry in opening_times:
            if not isinstance(entry, dict) or entry.get("on") not in API_WEEKDAYS:
                continue
            index = API_WEEKDAYS.index(entry["on"])
            for period in _as_list(entry.get("Period")):
                if isinstance(period, dict) and period.get("begin") and period.get("end"):
                    week.setdefault(index, []).append(f"{period['begin']}–{period['end']}")
        for periods in week.values():
            periods.sort()
        return week or None
    except Exception:  # noqa: BLE001 - malformed schedule data must never break a refresh
        return None


def is_closed_all_day_today(location: dict[str, Any], now: datetime | None = None) -> bool:
    """True when the schedule marks today as fully closed (no opening
    periods at all, e.g. Sundays at supermarket sites) — lets UIs say
    "closed today" instead of just "closed" (which also covers being
    outside today's hours)."""
    if location.get("open_24h"):
        return False
    week = weekly_opening_periods(location.get("opening_times"))
    if not week:
        return False
    now = now or datetime.now(ZoneInfo("Europe/Zurich"))
    return not week.get(now.weekday())


def site_status(location: dict[str, Any]) -> str:
    """Derived overall status of a whole site. Returns one of:
    available / occupied / closed / out_of_service / unknown.

    Closed means: the opening hours are known and the site is outside them
    at this moment. That wins even over Available connectors, since some
    operators keep reporting Available while the site is inaccessible (user
    report, 2026-07-19). A site where every connector is OutOfService is
    out of service, also when nothing is known about its opening hours."""
    connectors = location.get("connectors", {})
    statuses = {c.get("status") for c in connectors.values()}
    if not location.get("open_24h") and is_open_now(location.get("opening_times")) is False:
        return "closed"
    if "Available" in statuses:
        return "available"
    if "Occupied" in statuses:
        return "occupied"
    if statuses and statuses <= {"OutOfService"}:
        # Not "closed": the opening hours, where they are known, were
        # asked above. A site whose hours are not known is not closed
        # because nothing works there.
        return "out_of_service"
    return "unknown"


def icon_for_status(status: str | None) -> str:
    if status == "Available":
        return "mdi:ev-station"
    if status == "Occupied":
        return "mdi:car-electric"
    if status == "OutOfService":
        return "mdi:alert-circle-outline"
    return "mdi:help-circle-outline"


def apply_filters(
    stations: dict[str, dict[str, Any]],
    min_power_kw: float,
    plug_type: str,
    status: str,
    operator: str,
) -> dict[str, dict[str, Any]]:
    """Filter stations using canonical (language-independent) filter values."""
    result = {}
    for station_id, s in stations.items():
        if s["power_kw"] < min_power_kw:
            continue
        if plug_type != FILTER_ALL and plug_type not in s["plugs"]:
            continue
        if status == STATUS_AVAILABLE and s["status"] != "Available":
            continue
        if status == STATUS_OCCUPIED and s["status"] != "Occupied":
            continue
        if operator != FILTER_ALL and s["operator"] != operator:
            continue
        result[station_id] = s
    return result


CHEAPEST_LIST_LENGTH = 5


def cheapest_sites(locations: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Sites with a free charge point and a published price per kWh, the
    cheapest first and the nearer one first among equals.

    The price is the lowest among the charge points that are free: prices
    differ within a site, and the cheapest charge point may be the one in use.

    Only the energy price is compared: a time fee or a fee per session is
    part of the price text, not of the order."""
    sites = []
    for location_id, site in locations.items():
        if not site.get("count_available"):
            continue
        price = lowest_price(
            c.get("price") for c in (site.get("connectors") or {}).values() if c.get("status") == "Available"
        )
        per_kwh = energy_price(price)
        if per_kwh is None:
            continue
        sites.append(
            {
                "location_id": location_id,
                "name": site.get("station_name"),
                "operator": site.get("operator"),
                "street": site.get("street"),
                "city": site.get("city"),
                "price_kwh": per_kwh,
                "price": price,
                "available": site.get("count_available"),
                "distance_km": site.get("distance_km"),
            }
        )
    sites.sort(key=lambda s: (s["price_kwh"], s["distance_km"] if s["distance_km"] is not None else float("inf")))
    return sites


def site_of(location_id: str, connectors: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The connectors as one site under the given id, whatever site ids they
    carry: a favorite site read from the new API arrives under that API's
    own site ids, sometimes more than one."""
    one = {evse_id: {**c, "charging_station_id": location_id} for evse_id, c in connectors.items()}
    groups = group_by_location(one)
    if location_id in groups:
        return groups[location_id]
    merged = {evse_id: c for g in groups.values() for evse_id, c in g["connectors"].items()}
    first = next(iter(groups.values()))
    return {
        **first,
        "location_id": location_id,
        "connectors": merged,
        "count_total": len(merged),
        "count_available": sum(g["count_available"] for g in groups.values()),
        "count_unknown": sum(g["count_unknown"] for g in groups.values()),
        "price": lowest_price(g.get("price") for g in groups.values()),
    }


def _not_found(
    hass: HomeAssistant, issues: IssueReporter, station: str, missing_key: str, message: str
) -> UpdateFailed:
    """The failure for a favorite no source lists. While the previous
    sources deliver, it is gone from the data (`missing_key`). While they do
    not, it is only not listed by the new API, which says nothing about the
    station itself."""
    if previous_source_delivers(hass):
        issues.clear("favorite_not_in_api")
        issues.raise_now("favorite_missing", {"station": station})
        return _failed(missing_key, message, station=station)
    issues.clear("favorite_missing")
    issues.raise_now("favorite_not_in_api", {"station": station})
    return _failed(
        "favorite_not_in_api",
        f"{station} is not listed by the new ich-tanke-strom.ch API, and the previous sources deliver no data",
        station=station,
    )


def _failed(key: str, message: str, **placeholders: str) -> UpdateFailed:
    """A failed refresh: the plain message for the log, the key for the translated one."""
    return UpdateFailed(message, translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders)


class IchTankeStromCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches charging stations within the configured radius and applies the
    current (live-adjustable) filters from the config entry's options."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )
        self._entry = entry
        self.issues = IssueReporter(hass, entry.entry_id)

    async def _async_update_data(self) -> dict[str, Any]:
        data = self._entry.data
        try:
            all_stations = await async_fetch_stations(
                self.hass,
                data[CONF_LATITUDE],
                data[CONF_LONGITUDE],
                data[CONF_RADIUS_KM],
            )
        except Exception as err:
            self.issues.failure("unreachable", {"host": "ich-tanke-strom.ch"})
            raise _failed("unreachable", f"ich-tanke-strom.ch unreachable: {err}", error=str(err)) from err
        self.issues.clear("unreachable")

        price_cache = get_price_cache(self.hass)
        await price_cache.async_ensure_fresh(self.hass)
        annotate_prices(price_cache, all_stations)

        options = self._entry.options
        filtered = apply_filters(
            all_stations,
            options.get(CONF_MIN_POWER_KW, DEFAULT_MIN_POWER_KW),
            options.get(CONF_PLUG_TYPE, FILTER_ALL),
            options.get(CONF_STATUS, FILTER_ALL),
            options.get(CONF_OPERATOR, FILTER_ALL),
        )

        plug_types = sorted({p for s in all_stations.values() for p in s["plugs"]})
        operators = sorted({s["operator"] for s in all_stations.values() if s["operator"]})

        # Available count per plug type. Respects the min-power and operator
        # filters but deliberately ignores the plug-type and status filters —
        # those only shape the map view, and a "free CCS" sensor must not
        # drop to 0 just because the map is currently filtered to Type 2.
        # A station listing several plug types counts once per type.
        base = apply_filters(
            all_stations,
            options.get(CONF_MIN_POWER_KW, DEFAULT_MIN_POWER_KW),
            FILTER_ALL,
            FILTER_ALL,
            options.get(CONF_OPERATOR, FILTER_ALL),
        )
        available_by_plug_type = {p: 0 for p in KNOWN_PLUG_TYPES}
        for s in base.values():
            if s["status"] != "Available":
                continue
            for p in s["plugs"]:
                available_by_plug_type[p] = available_by_plug_type.get(p, 0) + 1

        # The cheapest sites with a free charge point. Like the per-plug
        # counts they ignore the status filter (free is what is asked for),
        # but keep the plug type: a cheaper site is of no use without a
        # plug that fits.
        chargeable = apply_filters(
            all_stations,
            options.get(CONF_MIN_POWER_KW, DEFAULT_MIN_POWER_KW),
            options.get(CONF_PLUG_TYPE, FILTER_ALL),
            FILTER_ALL,
            options.get(CONF_OPERATOR, FILTER_ALL),
        )
        priced_sites = cheapest_sites(group_by_location(chargeable))

        return {
            "all_stations": all_stations,
            "filtered_stations": filtered,
            "cheapest_sites": priced_sites[:CHEAPEST_LIST_LENGTH],
            "count_priced_available_sites": len(priced_sites),
            # One entry per physical site (connectors that pass the filters,
            # grouped) — the map shows these instead of per-connector markers.
            "filtered_locations": group_by_location(filtered),
            "plug_types": plug_types,
            "operators": operators,
            "available_by_plug_type": available_by_plug_type,
            "count_total": len(all_stations),
            "count_filtered": len(filtered),
            "count_available_filtered": sum(
                1 for s in filtered.values() if s["status"] == "Available"
            ),
            "count_unknown_filtered": sum(1 for s in filtered.values() if s["status"] == "Unknown"),
        }


class FavoriteStationCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches a single pinned favorite station's current status by its
    EvseID — independent of any location or radius."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )
        self._entry = entry
        self.issues = IssueReporter(hass, entry.entry_id)

    async def _async_update_data(self) -> dict[str, Any]:
        evse_id = self._entry.data[CONF_STATION_ID]
        try:
            station = await async_fetch_station_by_id(self.hass, evse_id)
        except Exception as err:
            self.issues.failure("unreachable", {"host": "ich-tanke-strom.ch"})
            raise _failed("unreachable", f"ich-tanke-strom.ch unreachable: {err}", error=str(err)) from err
        self.issues.clear("unreachable")
        if station is None:
            raise _not_found(
                self.hass,
                self.issues,
                evse_id,
                "favorite_missing",
                f"Station {evse_id} no longer found in ich-tanke-strom.ch data",
            )
        self.issues.clear("favorite_missing")
        self.issues.clear("favorite_not_in_api")
        price_cache = get_price_cache(self.hass)
        await price_cache.async_ensure_fresh(self.hass)
        station["price"] = price_cache.lookup(station.get("evse_id"), station.get("charging_station_id"))
        return station


# The number of a charge point in the entity id of its status sensor.
_CONNECTOR_NUMBER = re.compile(r"_connector_(\d+)_status$")


class FavoriteLocationCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetches every charge point at a single pinned physical site by its
    ChargingStationId — independent of any search location or radius."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )
        self._entry = entry
        self.issues = IssueReporter(hass, entry.entry_id)
        self._numbers: dict[str, int] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        location_id = self._entry.data[CONF_STATION_LOCATION_ID]
        evse_ids = self._entry.data.get(CONF_STATION_LOCATION_EVSE_IDS)
        try:
            if evse_ids:
                # Synthetic (address-merged) location — no single ChargingStationId
                # covers the whole site, so refetch by the pinned EvseIDs instead.
                connectors = await async_fetch_stations_by_evse_ids(self.hass, evse_ids)
            else:
                connectors = await async_fetch_station_location(self.hass, location_id)
                if not connectors and not previous_source_delivers(self.hass):
                    known = self._registered_evse_ids()
                    if known:
                        connectors = await async_fetch_stations_by_evse_ids(self.hass, known)
        except Exception as err:
            self.issues.failure("unreachable", {"host": "ich-tanke-strom.ch"})
            raise _failed("unreachable", f"ich-tanke-strom.ch unreachable: {err}", error=str(err)) from err
        self.issues.clear("unreachable")
        if not connectors:
            raise _not_found(
                self.hass,
                self.issues,
                location_id,
                "site_missing",
                f"Location {location_id} no longer has any connectors in ich-tanke-strom.ch data",
            )
        self.issues.clear("favorite_missing")
        self.issues.clear("favorite_not_in_api")

        price_cache = get_price_cache(self.hass)
        await price_cache.async_ensure_fresh(self.hass)
        annotate_prices(price_cache, connectors)

        groups = group_by_location(connectors)
        if location_id in groups:
            return groups[location_id]
        if evse_ids and previous_source_delivers(self.hass):
            return max(groups.values(), key=lambda g: len(g["connectors"]))
        return site_of(location_id, connectors)

    def _registered_evse_ids(self) -> list[str]:
        """The EvseIDs of this site as the entity registry knows them, from
        the status sensor of each charge point ("<entry>_<EvseID>_status").
        A site pinned by its ChargingStationId stores no EvseIDs, and the
        new API does not know the ids of the previous source's sites: its
        charge points are the only way to find the site there."""
        return sorted(self._registered_status_sensors())

    def _registered_status_sensors(self) -> dict[str, str]:
        """EvseID -> entity id of the status sensors of this site's charge
        points, those included that are not in the data at the moment."""
        prefix, suffix = f"{self._entry.entry_id}_", "_status"
        sensors = {}
        for entity in er.async_entries_for_config_entry(er.async_get(self.hass), self._entry.entry_id):
            unique_id = entity.unique_id
            if entity.domain == "sensor" and unique_id.startswith(prefix) and unique_id.endswith(suffix):
                evse_id = unique_id[len(prefix):-len(suffix)]
                if evse_id and evse_id != "site":
                    sensors[evse_id] = entity.entity_id
        return sensors

    def connector_numbers(self, connectors: dict[str, dict[str, Any]]) -> dict[str, int]:
        """The number of each charge point ("Charge Point n"), given once and
        never to another one. A charge point keeps the number in the entity id
        its status sensor is registered under. The others are numbered by
        sorted EvseID; where that number is taken, because the site has grown
        since, the charge point gets the next one after the highest."""
        if not connectors.keys() <= self._numbers.keys():
            registered = self._registered_status_sensors()
            for evse_id, entity_id in sorted(registered.items()):
                match = _CONNECTOR_NUMBER.search(entity_id)
                if match and evse_id not in self._numbers and int(match[1]) not in self._numbers.values():
                    self._numbers[evse_id] = int(match[1])
            # Registered under an entity id without a number of its own
            # (renamed, or numbered twice by an earlier version) first, so
            # that a new charge point does not take their place.
            for ordered in (sorted(registered), sorted(connectors)):
                for position, evse_id in enumerate(ordered, 1):
                    if evse_id not in self._numbers:
                        taken = self._numbers.values()
                        self._numbers[evse_id] = position if position not in taken else max(taken) + 1
        return self._numbers
