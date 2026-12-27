"""Charging questions for a voice assistant that uses a language model.

Home Assistant (2026.10 and newer) asks this platform for its tools when a
conversation agent with access to Assist handles a request. The model can
then answer "where is a fast charger free in Olten?" for any place in
Switzerland, not only for the areas set up. The tool only reads.

The name of an area that is set up is handed to the model only where its
sensor is exposed to the assistant: it usually is where someone lives, and
the model may run in a cloud.
"""
from __future__ import annotations

from typing import Any, override

import probatio

from homeassistant.components.homeassistant import async_should_expose
from homeassistant.components.llm import LLMTools
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.llm import (
    LLM_API_ASSIST,
    LLMContext,
    Tool,
    ToolAnnotations,
    ToolInput,
    ToolResult,
)

from .const import (
    CONF_ENTRY_TYPE,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    CONF_RADIUS_KM,
    DOMAIN,
    ENTRY_TYPE_RADIUS,
    MAX_RADIUS_KM,
    PLUG_TYPE_SHORT_LABELS,
    PLUG_TYPE_SLUGS,
)
from .coordinator import async_fetch_stations, group_by_location, lowest_price, site_status
from .ocpi import get_ocpi_cache
from .places import find_places, plain
from .prices import annotate_prices, energy_price, get_price_cache

DEFAULT_RADIUS_KM = 4.0
DEFAULT_SITES = 5
MAX_SITES = 15

# What a driver calls a plug, and the types of the source it stands for.
PLUGS = {
    "ccs": {"ccs1", "ccs2"},
    "chademo": {"chademo"},
    "tesla": {"tesla"},
    "type2": {"type2_cable", "type2_outlet"},
    "domestic": {"type_j"},
}

PROMPT = (
    "For questions about charging stations for electric cars in Switzerland use the ich_tanke_strom tool. "
    "Fast charging is 50 kW and more, and needs the plug ccs, chademo or tesla. Prices are for paying on the spot, "
    "without a subscription; without a price it is not published. Name the site, its street and the number of free charge points."
)


def _area_name(entry: ConfigEntry) -> str:
    return entry.title


@callback
def _areas(hass: HomeAssistant, assistant: str | None) -> list[ConfigEntry]:
    """The areas set up, of which the assistant may see a sensor."""
    if assistant is None:
        return []
    registry = er.async_get(hass)
    return [
        entry
        for entry in hass.config_entries.async_loaded_entries(DOMAIN)
        if entry.data.get(CONF_ENTRY_TYPE, ENTRY_TYPE_RADIUS) == ENTRY_TYPE_RADIUS
        and any(
            entity.domain == "sensor" and async_should_expose(hass, assistant, entity.entity_id)
            for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        )
    ]


def _site(site: dict[str, Any]) -> dict[str, Any]:
    """What an answer needs of a site; nothing that is empty."""
    connectors = list(site["connectors"].values())
    free = [connector for connector in connectors if connector.get("status") == "Available"]
    shown = free or connectors
    record = {
        "name": site.get("station_name"),
        "street": site.get("street"),
        "town": " ".join(str(part) for part in (site.get("postal_code"), site.get("city")) if part),
        "distance_km": site.get("distance_km"),
        "status": site_status(site),
        "free": len(free),
        "charge_points": len(connectors),
        "status_unknown": site.get("count_unknown") or None,
        "max_kw": max((connector.get("power_kw") or 0 for connector in shown), default=0) or None,
        "plugs": sorted({PLUG_TYPE_SHORT_LABELS.get(plug, plug) for connector in shown for plug in connector["plugs"]}),
        "price": lowest_price(connector.get("price") for connector in shown),
    }
    return {key: value for key, value in record.items() if value not in (None, "", [])}


class FindChargersTool(Tool):
    """Charging sites around a place."""

    name = f"{DOMAIN}__find_charging_stations"
    title = "Find charging stations"
    description = (
        "Find charging stations for electric cars around a place in Switzerland, with the number of free charge "
        "points, power, plugs and price right now. The answer names the place that was found; distances are from its centre."
    )
    annotations = ToolAnnotations(read_only=True, destructive=False, idempotent=True, open_world=True)
    integration = DOMAIN
    parameters = probatio.Schema(
        {
            probatio.Optional(
                "place", description="Town, postal code, or name of a site such as a motorway service area. Leave out for the user's own area."
            ): str,
            probatio.Optional("min_power_kw", default=0, description="50 for fast charging, 150 for very fast"): probatio.All(
                probatio.Coerce(float), probatio.Range(min=0, max=1000)
            ),
            probatio.Optional("plug", description="Only sites with this plug"): probatio.In(sorted(PLUGS)),
            probatio.Optional("only_free", default=True, description="False to include occupied ones"): bool,
            probatio.Optional("sort_by", default="distance"): probatio.In(["distance", "price", "power"]),
            probatio.Optional("radius_km", description=f"Default {DEFAULT_RADIUS_KM:g}, or the radius of the user's own area"): probatio.All(
                probatio.Coerce(float), probatio.Range(min=0.5, max=MAX_RADIUS_KM)
            ),
            probatio.Optional("limit", default=DEFAULT_SITES): probatio.All(probatio.Coerce(int), probatio.Range(min=1, max=MAX_SITES)),
        }
    )

    @override
    async def async_call(self, hass: HomeAssistant, tool_input: ToolInput, llm_context: LLMContext) -> ToolResult:
        """Read the charge points around the place."""
        args = self.parameters(tool_input.tool_args)
        query = (args.get("place") or "").strip()
        areas = _areas(hass, llm_context.assistant)
        area = next((entry for entry in areas if not query or plain(_area_name(entry)) == plain(query)), None)
        out: dict[str, Any] = {}
        if area is not None:
            out["place"] = _area_name(area)
            lat, lon = area.data[CONF_LATITUDE], area.data[CONF_LONGITUDE]
            radius = args.get("radius_km") or area.data[CONF_RADIUS_KM]
        elif not query:
            return ToolResult(data={"error": "The user's own area is not known here. Ask for a place."}, error=True)
        else:
            cache = get_ocpi_cache(hass)
            await cache.async_ensure_fresh(hass)
            sites = cache.locations()
            if not sites:
                raise HomeAssistantError("The list of charging stations cannot be read right now")
            places = await hass.async_add_executor_job(find_places, sites, query)
            if not places:
                return ToolResult(data={"error": f"No charging station found under the name {query!r}. Try the nearest town."}, error=True)
            out["place"] = places[0].name
            if len(places) > 1:
                out["other_places_of_that_name"] = [place.name for place in places[1:5]]
            lat, lon = places[0].latitude, places[0].longitude
            radius = args.get("radius_km") or DEFAULT_RADIUS_KM

        try:
            stations = await async_fetch_stations(hass, lat, lon, radius)
        except Exception as err:
            raise HomeAssistantError(f"The charging stations cannot be read right now: {err}") from err
        prices = get_price_cache(hass)
        await prices.async_ensure_fresh(hass)
        annotate_prices(prices, stations)

        slugs = PLUGS[args["plug"]] if args.get("plug") else None
        fitting = {
            key: station
            for key, station in stations.items()
            if station["power_kw"] >= args["min_power_kw"]
            and (slugs is None or any(PLUG_TYPE_SLUGS.get(plug) in slugs for plug in station["plugs"]))
        }
        records = [_site(site) for site in group_by_location(fitting).values()]
        free = [record for record in records if record["status"] == "available"]
        out |= {"radius_km": radius, "sites_found": len(records), "sites_with_a_free_charge_point": len(free)}
        if unknown := sum(record["status"] == "unknown" for record in records):
            out["sites_without_a_known_status"] = unknown
        chosen = free if args["only_free"] else records
        chosen.sort(key=_ORDER[args["sort_by"]])
        out["sites"] = chosen[: args["limit"]]
        return ToolResult(data=out)


def _far(record: dict[str, Any]) -> float:
    result: float = record.get("distance_km", float("inf"))
    return result


def _by_price(record: dict[str, Any]) -> tuple[float, float]:
    price = energy_price(record.get("price"))
    return (float("inf") if price is None else price, _far(record))


_ORDER: dict[str, Any] = {
    "distance": _far,
    "price": _by_price,
    "power": lambda record: (-record.get("max_kw", 0), _far(record)),
}


@callback
def async_get_tools(hass: HomeAssistant, llm_context: LLMContext, api_id: str) -> LLMTools | None:
    """The charging tool, for Assist."""
    if api_id != LLM_API_ASSIST or not hass.config_entries.async_loaded_entries(DOMAIN):
        return None
    prompt = PROMPT
    if areas := _areas(hass, llm_context.assistant):
        prompt += f" The user's own areas: {'; '.join(_area_name(entry) for entry in areas)}."
    return LLMTools(tools=[FindChargersTool()], prompt=prompt)
