// Tests of the bundled card with a minimal stand-in for the browser. Run: node tests/card_test.js
const fs = require("fs");
const assert = require("assert");
const src = fs.readFileSync(require("path").join(__dirname, "..", "custom_components", "ich_tanke_strom", "frontend", "swiss-charging-stations-card.js"), "utf8");
const registry = {};
class HTMLElement {
  attachShadow() { const root = { innerHTML: "", listeners: {}, querySelector: () => ({ addEventListener: (n, f) => { root.listeners[n] = f; } }) }; return root; }
  dispatchEvent(ev) { this.events = (this.events || []).concat(ev); }
}
const window = { customCards: [] };
const env = new Function("HTMLElement", "customElements", "window", "document", "CustomEvent",
  src + "; return { formatDuration, distanceKm, formatDistance, mapUrl, historyRows, sinceFromRows, hourlyMeans };");
const api = env(HTMLElement, { define: (n, c) => { registry[n] = c; }, get: (n) => registry[n] }, window, { createElement: () => ({}) }, class { constructor(t, o) { this.type = t; Object.assign(this, o); } });

// pure helpers
assert.equal(api.formatDuration(59), "0 min");
assert.equal(api.formatDuration(25 * 60), "25 min");
assert.equal(api.formatDuration(3600), "1 h");
assert.equal(api.formatDuration(2 * 3600 + 600), "2 h 10 min");
assert.equal(api.formatDuration(3 * 86400 + 4 * 3600 + 5), "3 d 4 h");
const km = api.distanceKm(47.3769, 8.5417, 46.948, 7.4474); // Zurich - Bern
assert.ok(km > 94 && km < 97, km);
assert.equal(api.formatDistance(3.24, false), "3.2 km");
assert.equal(api.formatDistance(95.4, false), "95 km");
assert.equal(api.formatDistance(16.09344, true), "10 mi");
assert.equal(api.mapUrl("google", 47.1, 8.2, "x"), "https://www.google.com/maps/dir/?api=1&destination=47.1,8.2");
assert.equal(api.mapUrl("apple", 47.1, 8.2, "x"), "https://maps.apple.com/?daddr=47.1,8.2");
assert.equal(api.mapUrl("waze", 47.1, 8.2, "x"), "https://waze.com/ul?ll=47.1,8.2&navigate=yes");
assert.equal(api.mapUrl("google", null, null, "Bahnhofstrasse 1, 8001 Zürich"), "https://www.google.com/maps/dir/?api=1&destination=Bahnhofstrasse%201%2C%208001%20Z%C3%BCrich");
assert.equal(api.mapUrl("google", "\"><script>", 8, ""), "");
assert.equal(api.mapUrl("google", null, null, ""), "");
assert.deepEqual(api.sinceFromRows([{ t: 1, v: "a" }, { t: 5, v: "b" }, { t: 7, v: null }, { t: 9, v: "b" }]), { since: 5, open: false, value: "b" });
assert.deepEqual(api.sinceFromRows([{ t: 1, v: "b" }, { t: 9, v: "b" }]), { since: 1, open: true, value: "b" });
assert.equal(api.sinceFromRows([{ t: 1, v: null }]), null);
// 3 hours: 2 free for 1.5 h, then 0 for 0.5 h, then no data, then 4 for the last half hour
const means = api.hourlyMeans([{ t: 0, v: 2 }, { t: 5400, v: 0 }, { t: 7200, v: null }, { t: 9000, v: 4 }], 0, 10800);
assert.deepEqual(means, [2, 1, 4]);
assert.deepEqual(api.hourlyMeans([], 0, 7200), [null, null]);
assert.deepEqual(api.historyRows([{ s: "1", lu: 20 }, { s: "2", lu: 10, lc: 5 }]).map((r) => [r.t, r.s]), [[5, "2"], [20, "1"]]);

// rendering
const Card = registry["swiss-charging-stations-card"];
const now = Date.now();
const iso = (minAgo) => new Date(now - minAgo * 60000).toISOString();
const site = "sensor.charging_station_favorite_location_mitte_ab12";
function hass(extra = {}) {
  const calls = [];
  const states = {
    [site]: { state: "1", last_changed: iso(10), attributes: { friendly_name: "Mitte", street: "Bahnhofstrasse 1", postal_code: "8001", city: "Zürich", latitude: 47.3769, longitude: 8.5417, count_total: 3, price: "0.45 CHF/kWh",
      connectors: [
        { evse_id: "E1", status: "Frei", status_raw: "Available", plug_types: ["CCS Combo 2 Plug (Cable Attached)"], power_kw: 150 },
        { evse_id: "E2", status: "Besetzt", status_raw: "Occupied", plug_types: ["CCS Combo 2 Plug (Cable Attached)"], power_kw: 150 },
        { evse_id: "E3", status: "Ausser Betrieb", status_raw: "OutOfService", plug_types: ["Type 2 Outlet"], power_kw: 22 },
      ] } },
    [site + "_connector_1_status"]: { state: "Frei", last_changed: iso(10) },
    [site + "_connector_2_status"]: { state: "Besetzt", last_changed: iso(3) },
    [site + "_connector_3_status"]: { state: "Ausser Betrieb", last_changed: iso(3) },
    "zone.home": { state: "0", attributes: { latitude: 46.948, longitude: 7.4474 } },
    ...extra.states,
  };
  return { language: "de", states, config: { unit_system: { length: "km" } }, calls,
    callWS: (msg) => { calls.push(msg); return extra.ws ? extra.ws(msg) : new Promise(() => {}); } };
}
async function render(config, h) {
  const card = new Card(); card.setConfig({ entity: site, ...config }); card.hass = h;
  await new Promise((r) => setTimeout(r, 5));
  return card;
}
(async () => {
  // without history: since from the entity's last change; link; no distance; no bars
  let h = hass(); let card = await render({}, h); let html = card._root.innerHTML;
  assert.ok(html.includes('<div class="since">seit 3 min</div>'), "since from last_changed");
  assert.equal((html.match(/class="since"/g) || []).length, 2, "occupied and out of service only");
  assert.ok(html.includes('href="https://www.google.com/maps/dir/?api=1&amp;destination=47.3769,8.5417" target="_blank" rel="noopener noreferrer">Bahnhofstrasse 1, 8001 Zürich</a>'));
  assert.ok(!html.includes('class="trend"'));
  assert.equal(h.calls.length, 1); assert.equal(h.calls[0].entity_ids.length, 4); assert.equal(h.calls[0].minimal_response, true);
  card.hass = h; assert.equal(h.calls.length, 1, "history is not read on every update");
  // the click on the link does not open more-info, a click elsewhere does
  card._root.listeners.click({ composedPath: () => [{ tagName: "A" }, { tagName: "DIV" }] }); assert.ok(!card.events);
  card._root.listeners.click({ composedPath: () => [{ tagName: "DIV" }] }); assert.equal(card.events.length, 1);

  // with history: bars, since from the recorder (survives a restart), "over" when unchanged all along
  const t0 = now / 1000 - 86400;
  const ws = (msg) => Promise.resolve({
    [site]: [{ s: "3", lu: t0 }, { s: "1", lu: t0 + 12 * 3600 }, { s: "unavailable", lu: t0 + 20 * 3600 }, { s: "1", lu: t0 + 20.5 * 3600 }],
    [site + "_connector_2_status"]: [{ s: "Frei", lu: t0 }, { s: "Besetzt", lu: now / 1000 - 5400 }, { s: "unavailable", lu: now / 1000 - 600 }, { s: "Besetzt", lu: now / 1000 - 590 }],
    [site + "_connector_3_status"]: [{ s: "Ausser Betrieb", lu: t0 }],
  });
  h = hass({ ws }); card = await render({ distance_from: "zone.home", map_provider: "waze", min_power: 50 }, h); html = card._root.innerHTML;
  assert.ok(html.includes("seit 1 h 30 min"), "since from history, gap ignored: " + (html.match(/class="since">[^<]*/g) || []));
  assert.equal((html.match(/class="box"/g) || []).length, 2, "min_power hides the 22 kW point");
  assert.ok(html.includes("Bahnhofstrasse 1, 8001 Zürich · 95 km"), "distance");
  assert.ok(html.includes("https://waze.com/ul?ll=47.3769,8.5417&amp;navigate=yes"));
  assert.equal((html.match(/class="bar /g) || []).length, 24);
  assert.ok(html.includes('class="bar free" style="height:100%;"') && html.includes('style="height:33%;"'), "bar heights");
  assert.ok(/title="\d\d:\d\d · 3\/3"/.test(html) && /title="\d\d:\d\d · 1\/3"/.test(html));
  // out of service all along and the entity changed only 3 minutes ago (restart): "over 24 h"
  h = hass({ ws }); card = await render({}, h); html = card._root.innerHTML;
  assert.ok(html.includes("seit über 24 h"), "open-ended: " + (html.match(/class="since">[^<]*/g) || []));
  // options that switch things off
  h = hass({ ws }); card = await render({ trend: false, map_provider: "none" }, h); html = card._root.innerHTML;
  assert.equal(h.calls.length, 0); assert.ok(!html.includes("<a ") && !html.includes('class="trend"'));
  assert.ok(html.includes("seit 3 min"));
  // min_power that matches nothing shows everything
  card = await render({ min_power: 400 }, hass()); assert.equal((card._root.innerHTML.match(/class="box"/g) || []).length, 3);
  // a history call that fails leaves a working card
  card = await render({}, hass({ ws: () => Promise.reject(new Error("no recorder")) })); assert.ok(card._root.innerHTML.includes("seit 3 min"));

  // the charge point sensors are found through the device, whatever their entity IDs
  // begin with; a leftover without a state beside the live one is passed over
  const other = "sensor.charging_station_favorite_location_mitte_ab12_q97x";
  const reg = { [site]: { entity_id: site, device_id: "d1" }, "sensor.elsewhere_connector_2_status": { entity_id: "sensor.elsewhere_connector_2_status", device_id: "d2" } };
  const regStates = { "sensor.elsewhere_connector_2_status": { state: "Besetzt", last_changed: iso(500) } };
  for (const n of [1, 2, 3]) {
    reg[`${site}_connector_${n}_status`] = { entity_id: `${site}_connector_${n}_status`, device_id: "d1" };
    reg[`${other}_connector_${n}_status`] = { entity_id: `${other}_connector_${n}_status`, device_id: "d1" };
    regStates[`${site}_connector_${n}_status`] = { state: "unavailable", last_changed: iso(1) };
    regStates[`${other}_connector_${n}_status`] = { state: "x", last_changed: iso(n === 2 ? 17 : 44) };
  }
  h = hass({ states: regStates }); h.entities = reg; card = await render({ trend: false }, h); html = card._root.innerHTML;
  assert.ok(html.includes("seit 17 min") && html.includes("seit 44 min"), "by device: " + (html.match(/class="since">[^<]*/g) || []));
  h = hass({ states: regStates }); h.entities = reg; card = await render({}, h);
  assert.deepEqual(h.calls[0].entity_ids, [site, `${other}_connector_1_status`, `${other}_connector_2_status`, `${other}_connector_3_status`]);
  // without the registry: a leftover without a state gives no time at all
  const stale = {}; for (const n of [1, 2, 3]) stale[`${site}_connector_${n}_status`] = { state: "unavailable", last_changed: iso(1) };
  card = await render({ trend: false }, hass({ states: stale })); assert.ok(!card._root.innerHTML.includes('class="since"'));

  // a charge point that joined later: E2 is number 3, its sensor says so; the
  // tiles carry the numbers of the sensors, and each one its own time
  h = hass(); const list = h.states[site].attributes.connectors;
  list[0].number = 1; list[1].number = 3; list[2].number = 2;
  h.states[`${site}_connector_3_status`] = { state: "Besetzt", last_changed: iso(25), attributes: { evse_id: "E2" } };
  h.states[`${site}_connector_2_status`] = { state: "Ausser Betrieb", last_changed: iso(50), attributes: { evse_id: "E3" } };
  card = await render({ trend: false }, h); html = card._root.innerHTML;
  const order = (html.match(/class="since">[^<]*/g) || []).map((text) => text.split(">")[1]);
  assert.deepEqual(order, ["seit 50 min", "seit 25 min"], "each tile its own time");
  // by the device: the EvseID decides, not the number in the entity ID
  h.states[`${site}_connector_3_status`].attributes.evse_id = "E3";
  h.states[`${site}_connector_2_status`].attributes.evse_id = "E2";
  h.entities = { [site]: { entity_id: site, device_id: "d1" } };
  for (const n of [1, 2, 3]) h.entities[`${site}_connector_${n}_status`] = { entity_id: `${site}_connector_${n}_status`, device_id: "d1" };
  card = await render({ trend: false }, h); html = card._root.innerHTML;
  assert.deepEqual((html.match(/class="since">[^<]*/g) || []).map((text) => text.split(">")[1]), ["seit 25 min", "seit 50 min"]);
  // without the device, a sensor of another charge point is not taken
  delete h.entities;
  card = await render({ trend: false }, h); assert.ok(!card._root.innerHTML.includes('class="since"'));

  // single station: raw status from the attribute
  const one = "sensor.charging_station_favorite_one_ab12";
  const single = { [one]: { state: "Occupied", last_changed: iso(2), attributes: { friendly_name: "One", status_raw: "Occupied", power_kw: 50, plug_types: ["CHAdeMO"], street: "Weg 2", city: "Bern" } } };
  h = hass({ states: single, ws: () => Promise.resolve({ [one]: [{ s: "Available", a: { status_raw: "Available" }, lu: t0 }, { s: "Occupied", a: { status_raw: "Occupied" }, lu: now / 1000 - 40 * 60 }] }) });
  card = new Card(); card.setConfig({ entity: one }); card.hass = h; await new Promise((r) => setTimeout(r, 5)); html = card._root.innerHTML; card.hass = h; html = card._root.innerHTML;
  h.language = "en";
  assert.equal(h.calls[0].no_attributes, false);
  assert.ok(html.includes("seit 40 min"), "single: " + (html.match(/class="since">[^<]*/g) || []));
  assert.equal((html.match(/class="bar /g) || []).length, 24);
  assert.ok(html.includes("destination=Weg%202%2C%20Bern"), "address search without coordinates");
  card.hass = h; assert.ok(card._root.innerHTML.includes("for 40 min"), "english");
  console.log("all card tests passed");
})().catch((e) => { console.error(e); process.exit(1); });
