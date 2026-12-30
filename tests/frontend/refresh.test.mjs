// When the card writes to the page — run:
//   node tests/frontend/refresh.test.mjs
//
// Home Assistant hands a new `hass` to every card with each state change of any
// entity. A card that rebuilds its <ha-card> then has no height for a moment,
// and the dashboard can jump back to the top. So: the <ha-card> is made once,
// and its content is written only when it differs.

import assert from "node:assert/strict";

const defined = {};
class ElementShim {
  attachShadow() {
    const root = { frames: 0, writes: 0, css: 0, clicks: [] };
    let html = "";
    const body = { get innerHTML() { return html; }, set innerHTML(v) { html = v; root.writes += 1; } };
    const style = { set textContent(v) { root.css += 1; } };
    root.querySelector = (sel) => ({ style, "ha-card": body })[sel] || null;
    root.addEventListener = (name, fn) => root.clicks.push(fn);
    Object.defineProperty(root, "innerHTML", { get: () => html, set: () => { root.frames += 1; } });
    return (this.shadowRoot = root);
  }
  dispatchEvent(ev) { (this.events = this.events || []).push(ev); }
}
globalThis.HTMLElement = ElementShim;
globalThis.customElements = { define: (name, cls) => (defined[name] = cls), get: (name) => defined[name] };
globalThis.window = globalThis;
globalThis.document = { createElement: () => ({}), querySelector: () => null };

await import("../../custom_components/ich_tanke_strom/frontend/swiss-charging-stations-card.js");

const ID = "sensor.charging_station_favorite_a";
const state = (more = {}) => ({ state: "Available", attributes: { friendly_name: "Station A", status_raw: "Available", power_kw: 50, plug_types: [], ...more } });
const hassWith = (own, extra = {}) => ({ language: "en", states: { ...(own ? { [ID]: own } : {}), ...extra } });

const card = new defined["swiss-charging-stations-card"]();
card.setConfig({ entity: ID });
const own = state();
card.hass = hassWith(own);
const root = card.shadowRoot;
assert.equal(root.frames, 1);
assert.equal(root.writes, 1);
assert.ok(root.innerHTML.includes("Station A"));

// Another entity changes: nothing is written.
for (let i = 0; i < 5; i++) card.hass = hassWith(own, { "sensor.other": { state: String(i), attributes: {} } });
assert.equal(root.writes, 1, "another entity's change writes nothing");

// Its own entity changes: the content is written, the frame stays.
card.hass = hassWith(state({ friendly_name: "Station B" }));
assert.equal(root.writes, 2, "its own change is shown");
assert.ok(root.innerHTML.includes("Station B"));

// The entity is gone and comes back.
card.hass = hassWith(null);
assert.equal(root.writes, 3);
card.hass = hassWith(own);
assert.equal(root.writes, 4);
assert.ok(root.innerHTML.includes("Station A"));
assert.equal(root.frames, 1, "still the same frame");

// One click opens the dialog once, however often the card was written.
globalThis.CustomEvent = class { constructor(type, init) { this.type = type; this.detail = init.detail; } };
assert.equal(root.clicks.length, 1);
root.clicks[0]({ composedPath: () => [{ tagName: "DIV" }] });
assert.equal(card.events.length, 1);
assert.deepEqual(card.events[0].detail, { entityId: ID });
root.clicks[0]({ composedPath: () => [{ tagName: "A" }] });
assert.equal(card.events.length, 1, "the address link does not open it too");
card.hass = hassWith(null);
root.clicks[0]({ composedPath: () => [] });
assert.equal(card.events.length, 1, "nothing to open for an entity that is not there");

console.log("refresh: ok");
