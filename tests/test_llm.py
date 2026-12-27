"""The tool for a voice assistant with a language model: any place, found by
the addresses of the sites; the user's own area only where it is exposed; and
the errors the model gets to read. Everything goes through Home Assistant's
Assist API, where a conversation agent finds the tools."""
from __future__ import annotations

import pytest
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import llm
from homeassistant.setup import async_setup_component

from custom_components.ich_tanke_strom.const import CONF_LATITUDE, CONF_LONGITUDE, CONF_RADIUS_KM, DOMAIN
from custom_components.ich_tanke_strom.places import find_places, plain
from custom_components.ich_tanke_strom.prices import TARIFFS_URL

from .test_ocpi import evse, location, ocpi_answer, status_record
from .test_platform_switch import _setup, _switched_off

TOOL = "ich_tanke_strom__find_charging_stations"
AREA = {CONF_LATITUDE: 47.35, CONF_LONGITUDE: 7.905, CONF_RADIUS_KM: 3}


def site(number: str, city: str, code: int, lat: float, lon: float, kw: int = 150, points: int = 1, **more) -> dict:
    evses = [evse(f"{number}-{i}", f"CH*TST*{number}*{i}") for i in range(points)]
    for each in evses:
        each["connectors"][0] |= {"max_electric_power": kw * 1000, "tariff_ids": [number]}
        if kw < 50:
            each["connectors"][0] |= {"standard": "IEC_62196_T2", "format": "SOCKET"}
    return {**location(number, str(lat), str(lon), evses), "city": city, "postal_code": code, "address": f"Street {number}", **more}


SITES = [
    site("A", "Olten", 4600, 47.350, 7.900, points=2),
    site("B", "Olten", 4600, 47.355, 7.910, kw=22),
    site("C", "Olten", 4600, 47.360, 7.915),
    site("D", "4600 Olten", 4600, 47.349, 7.905, kw=50),
    site("E", "Buchs", 9470, 47.164, 9.473),
    site("F", "Buchs", 9470, 47.165, 9.474),
    site("G", "Buchs", 5033, 47.396, 8.068),
    site("H", "Biel/Bienne", 2502, 47.140, 7.250),
    site("I", "Würenlos", 5436, 47.439, 8.348, name="Raststätte"),
    site("J", "Olten", 4600, 35.9, 14.4),  # a mistake of the source: not in Switzerland
]
STATUS = [
    status_record("A", "A-0", "AVAILABLE"),
    status_record("A", "A-1", "CHARGING"),
    status_record("B", "B-0", "AVAILABLE"),
    status_record("C", "C-0", "CHARGING"),
    status_record("E", "E-0", "AVAILABLE"),
]


def tariff(number: str, price: float) -> dict:
    return {
        "country_code": "CH", "party_id": "AAA", "id": number, "type": "AD_HOC_PAYMENT", "currency": "CHF", "tax_included": "YES",
        "elements": [{"price_components": [{"type": "ENERGY", "price": price, "step_size": 1}]}],
    }


@pytest.fixture
async def assist(hass: HomeAssistant, enable_custom_integrations, aioclient_mock):
    _switched_off(aioclient_mock, SITES, STATUS)
    aioclient_mock.get(TARIFFS_URL, text=ocpi_answer([tariff("A", 0.69), tariff("B", 0.45)]))
    for component in ("homeassistant", "llm"):
        assert await async_setup_component(hass, component, {})
    return aioclient_mock


def _expose(hass: HomeAssistant, entry, exposed: bool) -> None:
    for entity in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        async_expose_entity(hass, "conversation", entity.entity_id, exposed)


async def _instance(hass: HomeAssistant, assistant: str | None = "conversation") -> llm.APIInstance:
    context = llm.LLMContext(platform="test", context=Context(), language="de", assistant=assistant, device_id=None)
    return await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)


async def _call(hass: HomeAssistant, **args) -> llm.ToolResult:
    instance = await _instance(hass)
    chosen = next(item for item in instance.tools if item.name == TOOL)
    return await chosen.async_call(hass, llm.ToolInput(TOOL, args), instance.llm_context)


def _names(result: llm.ToolResult) -> list[str]:
    return [found["name"] for found in result.data["sites"]]


def test_places_are_found_by_what_people_call_them() -> None:
    def names(query: str) -> list[str]:
        return [place.name for place in find_places(SITES, query)]

    assert names("Olten") == names("4600") == names("4600 Olten") == names("olten bahnhof") == ["Olten"]
    assert find_places(SITES, "Olten")[0].sites == 4  # not the one with coordinates elsewhere
    assert names("Buchs") == ["9470 Buchs", "5033 Buchs"]  # two places, the one with more sites first
    assert names("5033 Buchs") == ["Buchs"]
    assert names("Bienne") == names("Biel") == ["Biel/Bienne"]
    assert names("Raststätte Würenlos") == names("wuren") == ["Würenlos"]
    assert names("Atlantis") == names("") == names("!") == []
    assert plain("Genève") == plain("Genf") == plain("GENEVA") == "geneve"
    assert find_places([{"city": "Olten", "coordinates": None}], "Olten") == []


async def test_the_tool_is_offered_once_the_integration_is_set_up(hass: HomeAssistant, assist) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert not [tool for tool in (await _instance(hass)).tools if tool.name.startswith(DOMAIN)]
    entry = await _setup(hass, AREA)
    tools = [tool for tool in (await _instance(hass)).tools if tool.name.startswith(DOMAIN)]
    assert [tool.name for tool in tools] == [TOOL]
    assert tools[0].annotations.read_only and tools[0].integration == DOMAIN
    await hass.config_entries.async_unload(entry.entry_id)
    assert not [tool for tool in (await _instance(hass)).tools if tool.name.startswith(DOMAIN)]


async def test_the_own_area_is_named_only_where_it_is_exposed(hass: HomeAssistant, assist) -> None:
    entry = await _setup(hass, AREA)
    _expose(hass, entry, False)
    prompt = (await _instance(hass)).api_prompt
    assert "ich_tanke_strom tool" in prompt and "own areas" not in prompt
    result = await _call(hass)
    assert result.error and "Ask for a place" in result.data["error"]

    _expose(hass, entry, True)
    assert "The user's own areas: Test." in (await _instance(hass)).api_prompt
    assert "own areas" not in (await _instance(hass, assistant=None)).api_prompt
    result = await _call(hass)
    assert (result.data["place"], result.data["radius_km"]) == ("Test", 3)
    assert _names(result) == ["Site A", "Site B"]
    assert (await _call(hass, place="test")).data["place"] == "Test"


async def test_free_chargers_at_any_place(hass: HomeAssistant, assist) -> None:
    await _setup(hass, AREA)
    result = await _call(hass, place="Olten")
    assert not result.error
    assert (result.data["place"], result.data["radius_km"]) == ("Olten", 4)
    assert (result.data["sites_found"], result.data["sites_with_a_free_charge_point"]) == (4, 2)
    assert result.data["sites_without_a_known_status"] == 1
    assert "other_places_of_that_name" not in result.data
    nearest = next(found for found in result.data["sites"] if found["name"] == "Site A")
    assert nearest.pop("distance_km") < 1
    # only what an answer needs, and nothing that is empty
    assert nearest == {
        "name": "Site A", "street": "Street A", "town": "4600 Olten", "status": "available", "free": 1,
        "charge_points": 2, "max_kw": 150, "plugs": ["CCS Combo 2"], "price": "0.69 CHF/kWh",
    }

    result = await _call(hass, place="Buchs")
    assert (result.data["place"], result.data["other_places_of_that_name"]) == ("9470 Buchs", ["5033 Buchs"])


async def test_power_plug_order_and_occupied_ones(hass: HomeAssistant, assist) -> None:
    await _setup(hass, AREA)
    assert _names(await _call(hass, place="Olten", min_power_kw=50)) == ["Site A"]
    assert _names(await _call(hass, place="Olten", plug="type2")) == ["Site B"]
    assert _names(await _call(hass, place="Olten", plug="chademo")) == []
    assert _names(await _call(hass, place="Olten", sort_by="price")) == ["Site B", "Site A"]
    everything = await _call(hass, place="Olten", only_free=False, sort_by="power", limit=15)
    assert set(_names(everything)[:2]) == {"Site A", "Site C"} and _names(everything)[2:] == ["Site D", "Site B"]
    status = {found["name"]: found["status"] for found in everything.data["sites"]}
    assert (status["Site C"], status["Site D"]) == ("occupied", "unknown")
    assert len(_names(await _call(hass, place="Olten", only_free=False, limit=1))) == 1
    assert _names(await _call(hass, place="Olten", only_free=False, sort_by="price", limit=1)) == ["Site B"]


async def test_what_the_model_reads_when_it_does_not_work(hass: HomeAssistant, assist, monkeypatch) -> None:
    await _setup(hass, AREA)
    result = await _call(hass, place="Atlantis")
    assert result.error and "Atlantis" in result.data["error"]

    async def fails(*_args):
        raise ConnectionError("no answer")

    monkeypatch.setattr("custom_components.ich_tanke_strom.llm.async_fetch_stations", fails)
    with pytest.raises(HomeAssistantError, match="no answer"):
        await _call(hass, place="Olten")
    monkeypatch.setattr("custom_components.ich_tanke_strom.ocpi.OcpiCache.locations", lambda self: [])
    with pytest.raises(HomeAssistantError, match="cannot be read"):
        await _call(hass, place="Olten")
