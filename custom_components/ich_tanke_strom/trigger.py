"""Triggers for Swiss Charging Stations.

"Favorite station became available", "Favorite station became occupied"
and "Available count crossed a threshold" for the automation editor's
trigger list. The status triggers watch the derived site status of a
favorite (a single charge point or a whole site: available / occupied /
closed / out_of_service), the count trigger the available-count sensors of
a radius overview or a site. A target that expands to other entities (a
device, an area) is narrowed to the sensors that carry what the trigger
watches.

The trigger platform API arrived in Home Assistant 2026.10. On an older
version the module still imports, but offers no triggers.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN

_FAVORITE_STATUS_KEYS = ("status", "available", "site_status")


def favorite_status_entities(hass: HomeAssistant, entities: set[str]) -> set[str]:
    """Keep only the sensors of this integration that carry the derived
    status of a favorite: the status sensor of a favorite charge point
    ("<entry>_status") and, for a favorite site, its available-count sensor
    ("<entry>_available") or its status sensor ("<entry>_site_status").

    A device or an area as target brings every sensor of a favorite. The
    sensors of the single charge points of a site ("<entry>_<EvseID>_status")
    and the counts per plug type have no derived status: they would never
    match, so "all" could never be true. The two sensors of a site always
    show the same status, so one change would count twice; when both are
    targeted only the available-count sensor is kept."""
    registry = er.async_get(hass)
    found: dict[tuple[str, str], str] = {}
    for entity_id in entities:
        entry = registry.async_get(entity_id)
        if entry is None or entry.platform != DOMAIN or entry.domain != SENSOR_DOMAIN or not entry.config_entry_id:
            continue
        key = (entry.unique_id or "").removeprefix(f"{entry.config_entry_id}_")
        if key in _FAVORITE_STATUS_KEYS:
            found[(entry.config_entry_id, key)] = entity_id
    return {
        entity_id
        for (config_entry_id, key), entity_id in found.items()
        if key != "site_status" or (config_entry_id, "available") not in found
    }


if TYPE_CHECKING:
    from homeassistant.helpers.trigger import EntityTargetStateTriggerBase, NotTriggeredReasonReporter, TriggerConfig

try:
    from homeassistant.helpers.automation import DomainSpec
    from homeassistant.helpers.trigger import (
        Trigger,
        make_entity_numerical_state_crossed_threshold_trigger,
        make_entity_target_state_trigger,
    )
except ImportError:  # Home Assistant before 2026.10: no trigger platform API
    TRIGGERS: dict[str, type[Trigger]] = {}
else:
    # The derived status lives in the site_status attribute of the favorite
    # sensors (status sensor of a charge point, available-count sensor of a
    # site); the available-count sensors carry the count as their state.
    SITE_STATUS_SPECS = {SENSOR_DOMAIN: DomainSpec(value_source="site_status")}
    COUNT_SPECS = {SENSOR_DOMAIN: DomainSpec()}

    def _own_entities(hass: HomeAssistant, entities: set[str], suffixes: tuple[str, ...]) -> set[str]:
        """Keep only entities created by this integration whose unique id
        ends with one of the suffixes (or contains it for the per-plug-type
        count sensors)."""
        registry = er.async_get(hass)
        kept: set[str] = set()
        for entity_id in entities:
            entry = registry.async_get(entity_id)
            if entry is None or entry.platform != DOMAIN:
                continue
            unique_id = entry.unique_id or ""
            if any(unique_id.endswith(s) or f"{s}_" in unique_id for s in suffixes):
                kept.add(entity_id)
        return kept

    _GAP = (STATE_UNAVAILABLE, STATE_UNKNOWN)

    # Mixed into the core's target-state triggers; the type checker sees
    # their base here, at run time it is a plain class.
    if TYPE_CHECKING:
        _TargetStateBase = EntityTargetStateTriggerBase
    else:
        _TargetStateBase = object

    class _AcrossGaps(_TargetStateBase):
        """Lets a target-state trigger see a change that follows a gap.

        The core skips every change out of "unavailable" or "unknown". While
        the source cannot be reached the entities are unavailable, so
        whatever began during the outage would switch an entity from
        unavailable straight to its new state, and the core would not fire.
        Such a change is let through here and judged against the last state
        seen before the gap (the tracked value, which can be an attribute): it
        fires when that value was not already the
        target. With nothing known from before the gap, a trigger that
        announces something (`_fire_without_history`) fires, the others
        stay quiet. The core asks is_valid_state for every state with a
        value and only then is_valid_transition, so the states are
        remembered there.
        """

        _excluded_from_states = frozenset()
        _fire_without_history = False

        def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
            super().__init__(hass, config)
            self._last_state: dict[str, str] = {}
            self._previous_state: dict[str, str | None] = {}

        def entity_filter(self, entities: set[str]) -> set[str]:
            # Start from what the entities show now, so that a gap right
            # after the automation starts is judged against a known state.
            kept = super().entity_filter(entities)
            for entity_id in kept:
                state = self._hass.states.get(entity_id)
                if entity_id not in self._last_state and state is not None and state.state not in _GAP:
                    self._last_state[entity_id] = self._get_tracked_value(state)
            return kept

        def is_valid_state(self, state: State, report_not_triggered: NotTriggeredReasonReporter) -> bool:
            self._previous_state[state.entity_id] = self._last_state.get(state.entity_id)
            self._last_state[state.entity_id] = self._get_tracked_value(state)
            result: bool = super().is_valid_state(state, report_not_triggered)
            return result

        def is_valid_transition(self, from_state: State, to_state: State) -> bool:
            if from_state.state not in _GAP:
                result: bool = super().is_valid_transition(from_state, to_state)
                return result
            before = self._previous_state.get(to_state.entity_id)
            if before is None:
                return self._fire_without_history
            return before not in self._to_states

    class _FavoriteBecameAvailable(_AcrossGaps, make_entity_target_state_trigger(SITE_STATUS_SPECS, "available")):  # type: ignore[misc]
        """A favorite charge point or site becomes available; after an outage
        when it was not available before it."""

        def entity_filter(self, entities: set[str]) -> set[str]:
            return favorite_status_entities(self._hass, super().entity_filter(entities))

    class _FavoriteBecameOccupied(_AcrossGaps, make_entity_target_state_trigger(SITE_STATUS_SPECS, "occupied")):  # type: ignore[misc]
        """A favorite charge point or site becomes occupied; after an outage
        when it was not occupied before it."""

        def entity_filter(self, entities: set[str]) -> set[str]:
            return favorite_status_entities(self._hass, super().entity_filter(entities))

    class _AvailableCountCrossed(make_entity_numerical_state_crossed_threshold_trigger(COUNT_SPECS, None)):  # type: ignore[misc]
        """The number of available charge points of a radius overview, a
        plug type or a site crosses the configured threshold."""

        def entity_filter(self, entities: set[str]) -> set[str]:
            return _own_entities(self._hass, super().entity_filter(entities), ("_free", "_available"))

    TRIGGERS = {
        "favorite_became_available": _FavoriteBecameAvailable,
        "favorite_became_occupied": _FavoriteBecameOccupied,
        "available_count_crossed_threshold": _AvailableCountCrossed,
    }


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return the triggers of this integration."""
    return TRIGGERS
