"""The favorite triggers with real automations, on a registered favorite
sensor whose state is set by hand: a change, a change during an outage, a
favorite that comes back unchanged."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service

from custom_components.ich_tanke_strom import trigger
from custom_components.ich_tanke_strom.const import DOMAIN


def _favorite(hass: HomeAssistant, platform: str = DOMAIN, name: str = "favorite") -> str:
    entry = MockConfigEntry(domain=platform, title=name)
    entry.add_to_hass(hass)
    return er.async_get(hass).async_get_or_create(
        "sensor", platform, f"{entry.entry_id}_status", config_entry=entry, suggested_object_id=name
    ).entity_id


async def _play(hass: HomeAssistant, entity_id: str, *statuses: str) -> None:
    for status in statuses:
        if status in ("unavailable", "unknown"):
            hass.states.async_set(entity_id, status)
        else:
            hass.states.async_set(entity_id, status.capitalize(), {"site_status": status})
        await hass.async_block_till_done()


async def _automation(hass: HomeAssistant, name: str, entity_ids) -> list:
    calls = async_mock_service(hass, "test", name)
    assert await async_setup_component(hass, "automation", {"automation": {
        "alias": name, "trigger": {"trigger": f"ich_tanke_strom.{name}", "target": {"entity_id": entity_ids}},
        "action": {"action": f"test.{name}"},
    }})
    await hass.async_block_till_done()
    assert hass.states.get(f"automation.{name}") is not None, "the automation was rejected"
    return calls


async def test_became_available_and_other_integrations_are_ignored(hass: HomeAssistant, enable_custom_integrations) -> None:
    assert set(await trigger.async_get_triggers(hass)) == {"favorite_became_available", "favorite_became_occupied", "available_count_crossed_threshold"}
    favorite = _favorite(hass)
    foreign = _favorite(hass, "another_integration", "wallbox")
    await _play(hass, favorite, "occupied")
    await _play(hass, foreign, "occupied")
    calls = await _automation(hass, "favorite_became_available", [favorite, foreign])
    await _play(hass, foreign, "available")  # not ours
    assert len(calls) == 0
    await _play(hass, favorite, "available")
    assert len(calls) == 1
    await _play(hass, favorite, "occupied", "available")
    assert len(calls) == 2


async def test_a_change_during_an_outage_fires_and_an_unchanged_return_does_not(hass: HomeAssistant, enable_custom_integrations) -> None:
    favorite = _favorite(hass)
    await _play(hass, favorite, "occupied")
    calls = await _automation(hass, "favorite_became_available", favorite)
    await _play(hass, favorite, "unavailable", "available")  # occupied before the outage, free after it
    assert len(calls) == 1
    await _play(hass, favorite, "unavailable", "available")  # back unchanged
    assert len(calls) == 1
    await _play(hass, favorite, "out_of_service", "unknown", "available")
    assert len(calls) == 2


async def test_nothing_known_before_the_outage_stays_quiet(hass: HomeAssistant, enable_custom_integrations) -> None:
    favorite = _favorite(hass)
    await _play(hass, favorite, "unavailable")
    calls = await _automation(hass, "favorite_became_available", favorite)
    await _play(hass, favorite, "available")  # it may have been free all along
    assert len(calls) == 0
    await _play(hass, favorite, "occupied", "available")
    assert len(calls) == 1


async def test_became_occupied_after_an_outage(hass: HomeAssistant, enable_custom_integrations) -> None:
    favorite = _favorite(hass)
    await _play(hass, favorite, "available")
    calls = await _automation(hass, "favorite_became_occupied", favorite)
    await _play(hass, favorite, "unavailable", "occupied")
    assert len(calls) == 1
    await _play(hass, favorite, "unavailable", "occupied")
    assert len(calls) == 1


# ----- only the sensors that carry the status of a favorite ----------------------


def _site_sensors(hass: HomeAssistant, name: str = "site") -> dict[str, str]:
    """The sensors of a favorite site as a device or area target brings them."""
    entry = MockConfigEntry(domain=DOMAIN, title=name)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    return {
        key: registry.async_get_or_create(
            "sensor", DOMAIN, f"{entry.entry_id}_{key}", config_entry=entry, suggested_object_id=f"{name}_{key}"
        ).entity_id
        for key in ("available", "site_status", "CHABCE1_status", "CHABCE2_status", "available_ccs", "price")
    }


def _set_site(hass: HomeAssistant, sensors: dict[str, str], status: str) -> None:
    hass.states.async_set(sensors["available"], "1" if status == "available" else "0", {"site_status": status})
    hass.states.async_set(sensors["site_status"], status.capitalize(), {"site_status": status})
    for key in ("CHABCE1_status", "CHABCE2_status"):
        hass.states.async_set(sensors[key], status.capitalize(), {"status_raw": status.capitalize()})
    hass.states.async_set(sensors["available_ccs"], "0", {"plug_type": "CCS"})
    hass.states.async_set(sensors["price"], "0.5")


async def test_a_favorite_site_fires_once_for_one_change(hass: HomeAssistant, enable_custom_integrations) -> None:
    sensors = _site_sensors(hass)
    _set_site(hass, sensors, "occupied")
    await hass.async_block_till_done()
    calls = await _automation(hass, "favorite_became_available", list(sensors.values()))
    _set_site(hass, sensors, "available")
    await hass.async_block_till_done()
    assert len(calls) == 1
    _set_site(hass, sensors, "occupied")
    _set_site(hass, sensors, "available")
    await hass.async_block_till_done()
    assert len(calls) == 2


async def test_the_status_sensor_of_a_favorite_site_works_on_its_own(hass: HomeAssistant, enable_custom_integrations) -> None:
    sensors = _site_sensors(hass)
    _set_site(hass, sensors, "available")
    await hass.async_block_till_done()
    calls = await _automation(hass, "favorite_became_occupied", sensors["site_status"])
    _set_site(hass, sensors, "occupied")
    await hass.async_block_till_done()
    assert len(calls) == 1


async def test_sensors_of_single_charge_points_and_plug_types_are_left_out(hass: HomeAssistant, enable_custom_integrations) -> None:
    sensors = _site_sensors(hass)
    favorites = trigger.favorite_status_entities(hass, set(sensors.values()))
    assert favorites == {sensors["available"]}
    assert trigger.favorite_status_entities(hass, {sensors["site_status"], sensors["CHABCE1_status"]}) == {sensors["site_status"]}
    other = _site_sensors(hass, "other")
    assert trigger.favorite_status_entities(hass, {sensors["site_status"], other["available"]}) == {
        sensors["site_status"],
        other["available"],
    }
    assert trigger.favorite_status_entities(hass, {"sensor.unknown_to_the_registry"}) == set()


async def test_condition_all_can_be_true_for_a_favorite_site(hass: HomeAssistant, enable_custom_integrations) -> None:
    sensors = _site_sensors(hass)
    _set_site(hass, sensors, "available")
    calls = async_mock_service(hass, "test", "all_free")
    assert await async_setup_component(hass, "automation", {"automation": {
        "alias": "all_free", "trigger": {"trigger": "event", "event_type": "check_now"},
        "condition": {
            "condition": "ich_tanke_strom.is_favorite_available",
            "target": {"entity_id": list(sensors.values())},
            "options": {"behavior": "all"},
        },
        "action": {"action": "test.all_free"},
    }})
    await hass.async_block_till_done()
    assert hass.states.get("automation.all_free") is not None, "the automation was rejected"
    hass.bus.async_fire("check_now")
    await hass.async_block_till_done()
    assert len(calls) == 1
    _set_site(hass, sensors, "occupied")
    hass.bus.async_fire("check_now")
    await hass.async_block_till_done()
    assert len(calls) == 1
