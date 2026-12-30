/* swiss-charging-stations-card — colored per-connector status boxes for a
 * favorite charging station or a whole favorite site (green = available,
 * red = occupied, gray = out of service).
 *
 * Ships with the integration, which serves this file at
 * /ich_tanke_strom_files/swiss-charging-stations-card.js. Add it once as a
 * Lovelace resource (Settings → Dashboards → Resources, type "JavaScript
 * module"); the README has the steps. The same file also carries the
 * dashboard strategy at the bottom, so that one resource covers both.
 *
 * Config:
 *   type: custom:swiss-charging-stations-card
 *   entity: sensor.charging_station_favorite_location_xxx   (site summary)
 *     — or —
 *   entity: sensor.charging_station_favorite_xxx            (single station)
 *   title: optional override for the card header
 *   plug_types: only the charge points with one of these plugs
 *   min_power: only the charge points with at least this power in kW
 *   distance_from: zone, person or device tracker the distance is measured
 *     from (a straight line), shown behind the address
 *   map_provider: google (default), apple, waze or none - what a tap on the
 *     address opens
 *   trend: false hides the bars of the last 24 hours; the card then reads
 *     no history at all
 */

const STATUS_COLORS = {
  Available: "var(--success-color, #2e7d32)",
  Occupied: "var(--error-color, #c62828)",
  OutOfService: "var(--disabled-text-color, #757575)",
  // Pseudo status used while the whole site is outside its opening hours —
  // distinct from the gray "broken" look and the green/red live states.
  Closed: "var(--info-color, #1565c0)",
};
const UNKNOWN_COLOR = "var(--warning-color, #f9a825)";

const AVAILABLE_WORD = { de: "frei", en: "available", fr: "libre", it: "liberi" };

const CLOSED_TODAY_WORDS = {
  de: "Heute geschlossen",
  en: "Closed today",
  fr: "Fermé aujourd'hui",
  it: "Chiuso oggi",
};

const SITE_STATUS_WORDS = {
  closed: { de: "Geschlossen", en: "Closed", fr: "Fermée", it: "Chiusa" },
  out_of_service: {
    de: "Ausser Betrieb",
    en: "Out of service",
    fr: "Hors service",
    it: "Fuori servizio",
  },
};

const TYPE_WORD = { de: "Typ", en: "Type", fr: "Type", it: "Tipo" };
const CABLE_WORD = { de: "Kabel", en: "cable", fr: "câble", it: "cavo" };
// "from 0.38 CHF/kWh" in the header where the charge points of a site have
// different prices.
const FROM_WORD = { de: "ab", en: "from", fr: "dès", it: "da" };

// The fee for a car that stays plugged in without charging; the price text
// itself is the same in every language and says "parking".
const PARKING_WORD = { de: "Parken", en: "parking", fr: "stationnement", it: "sosta" };

// "for 25 min" below the status of a charge point that is occupied or out
// of service.
const SINCE_WORD = { de: "seit", en: "for", fr: "depuis", it: "da" };
const OVER_WORD = { de: "über", en: "over", fr: "plus de", it: "oltre" };

// Above the bars: what they show, and that the present is on the right.
const TREND_WORD = {
  de: "Frei in den letzten 24 Stunden, je Stunde",
  en: "Free in the last 24 hours, by the hour",
  fr: "Libre ces dernières 24 heures, par heure",
  it: "Liberi nelle ultime 24 ore, per ora",
};
const NOW_WORD = { de: "jetzt", en: "now", fr: "maintenant", it: "adesso" };

const HISTORY_HOURS = 24;
// The history is read again after this time; in between the card works
// with what it has.
const HISTORY_REFRESH_MS = 5 * 60 * 1000;
const SINCE_STATUSES = ["Occupied", "OutOfService"];
const NO_STATE = ["unavailable", "unknown", ""];

/* "25 min", "2 h 10 min", "3 d 4 h" - the same in all four languages. */
function formatDuration(seconds) {
  const minutes = Math.max(0, Math.floor(seconds / 60));
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return minutes % 60 ? `${hours} h ${minutes % 60} min` : `${hours} h`;
  const days = Math.floor(hours / 24);
  return hours % 24 ? `${days} d ${hours % 24} h` : `${days} d`;
}

/* Straight-line distance in km between two points (haversine). */
function distanceKm(lat1, lon1, lat2, lon2) {
  const rad = (deg) => (deg * Math.PI) / 180;
  const a =
    Math.sin(rad(lat2 - lat1) / 2) ** 2 +
    Math.cos(rad(lat1)) * Math.cos(rad(lat2)) * Math.sin(rad(lon2 - lon1) / 2) ** 2;
  return 6371 * 2 * Math.asin(Math.min(1, Math.sqrt(a)));
}

function formatDistance(km, imperial) {
  const value = imperial ? km / 1.609344 : km;
  const text = value < 10 ? value.toFixed(1) : String(Math.round(value));
  return `${text} ${imperial ? "mi" : "km"}`;
}

/* Where a tap on the address leads. Coordinates when the source has them,
 * else the address as a search. Returns "" when there is nothing to open. */
function mapUrl(provider, latitude, longitude, address) {
  const lat = Number(latitude);
  const lon = Number(longitude);
  const hasPosition =
    latitude != null && longitude != null && Number.isFinite(lat) && Number.isFinite(lon);
  const where = hasPosition ? `${lat},${lon}` : encodeURIComponent(address || "");
  if (!where) return "";
  if (provider === "apple") {
    return `https://maps.apple.com/?daddr=${where}`;
  }
  if (provider === "waze") {
    return hasPosition
      ? `https://waze.com/ul?ll=${where}&navigate=yes`
      : `https://waze.com/ul?q=${where}&navigate=yes`;
  }
  return `https://www.google.com/maps/dir/?api=1&destination=${where}`;
}

/* One entity's rows of history/history_during_period as [{t, s, a}], t in
 * seconds, oldest first. */
function historyRows(list) {
  if (!Array.isArray(list)) return [];
  return list
    .map((row) => ({ t: Number(row.lc != null ? row.lc : row.lu), s: row.s, a: row.a }))
    .filter((row) => Number.isFinite(row.t))
    .sort((a, b) => a.t - b.t);
}

/* Since when the last value of `rows` ([{t, v}]) has been the same.
 * Returns {since, open}: `open` says that it was already so when the
 * history begins, so the real start lies before `since`. Rows without a
 * value (v === null: no data) neither end nor start a stretch. */
function sinceFromRows(rows) {
  const known = rows.filter((row) => row.v !== null && row.v !== undefined);
  if (!known.length) return null;
  const current = known[known.length - 1].v;
  let index = known.length - 1;
  while (index > 0 && known[index - 1].v === current) index -= 1;
  return { since: known[index].t, open: index === 0, value: current };
}

/* Time-weighted mean of `rows` ([{t, v}], v a number or null) for every
 * hour between `start` and `end` (seconds). An hour without any value is
 * null. A value holds until the next row. */
function hourlyMeans(rows, start, end) {
  const hours = Math.ceil((end - start) / 3600);
  const sums = new Array(hours).fill(0);
  const weights = new Array(hours).fill(0);
  for (let i = 0; i < rows.length; i += 1) {
    const value = rows[i].v;
    if (value === null || value === undefined || !Number.isFinite(value)) continue;
    let from = Math.max(rows[i].t, start);
    const to = Math.min(i + 1 < rows.length ? rows[i + 1].t : end, end);
    while (from < to) {
      const hour = Math.min(hours - 1, Math.floor((from - start) / 3600));
      const stop = Math.min(to, start + (hour + 1) * 3600);
      sums[hour] += value * (stop - from);
      weights[hour] += stop - from;
      from = stop;
    }
  }
  return sums.map((sum, hour) => (weights[hour] > 0 ? sum / weights[hour] : null));
}

function localPrice(text, lang) {
  return String(text).replace(/\bparking\b/g, PARKING_WORD[lang] || PARKING_WORD.en);
}

// The part of a price text a tile has room for: the price per kWh, or the
// first part where the tariff names none ("2 CHF/charge"). A "+" says that
// the full price has more parts (a time, session or parking fee).
function shortPrice(text) {
  if (!text) return "";
  const parts = String(text).split(" + ");
  const perKwh = /\d+(?:[.,]\d+)?\s*CHF\/kWh/i.exec(String(text));
  return (perKwh ? perKwh[0] : parts[0]) + (parts.length > 1 ? " +" : "");
}

/* Abbreviations stay short as long as they are unambiguous; only the two
 * Type-2 variants (socket vs. attached cable) need the distinction. */
function shortPlug(plug, lang) {
  if (!plug) return "";
  const type = TYPE_WORD[lang] || TYPE_WORD.en;
  if (plug.startsWith("CCS Combo 2")) return "CCS";
  if (plug.startsWith("CCS Combo 1")) return "CCS 1";
  if (plug.startsWith("CHAdeMO")) return "CHAdeMO";
  if (plug.startsWith("Tesla")) return "Tesla";
  if (plug.startsWith("Type 2 Outlet")) return `${type} 2`;
  if (plug.startsWith("Type 2 Connector"))
    return `${type} 2 ${CABLE_WORD[lang] || CABLE_WORD.en}`;
  if (plug.startsWith("Type 1")) return `${type} 1`;
  if (plug.startsWith("Type J")) return "T13";
  return plug;
}

function shortPlugs(plugs, lang) {
  if (!Array.isArray(plugs)) return "";
  const shorts = [...new Set(plugs.map((p) => shortPlug(p, lang)).filter(Boolean))];
  return shorts.join(" · ");
}

const EDITOR_LABELS = {
  entity: {
    de: "Favorit-Sensor (Standort oder einzelne Station)",
    en: "Favorite sensor (site or single station)",
    fr: "Capteur favori (site ou borne individuelle)",
    it: "Sensore preferito (sede o stazione singola)",
  },
  title: {
    de: "Titel (optional)",
    en: "Title (optional)",
    fr: "Titre (optionnel)",
    it: "Titolo (opzionale)",
  },
  plug_types: {
    de: "Sichtbare Steckertypen (leer = alle)",
    en: "Visible plug types (empty = all)",
    fr: "Types de prises visibles (vide = tous)",
    it: "Tipi di presa visibili (vuoto = tutti)",
  },
  hidden_badges: {
    de: "Badges ausblenden (leer = alle anzeigen)",
    en: "Hide badges (empty = show all)",
    fr: "Masquer les badges (vide = tout afficher)",
    it: "Nascondi badge (vuoto = mostra tutto)",
  },
  min_power: {
    de: "Mindestleistung in kW (leer = alle)",
    en: "Minimum power in kW (empty = all)",
    fr: "Puissance minimale en kW (vide = toutes)",
    it: "Potenza minima in kW (vuoto = tutte)",
  },
  distance_from: {
    de: "Distanz messen ab (Zone, Person oder Gerät)",
    en: "Measure the distance from (zone, person or device)",
    fr: "Mesurer la distance depuis (zone, personne ou appareil)",
    it: "Misurare la distanza da (zona, persona o dispositivo)",
  },
  map_provider: {
    de: "Tippen auf die Adresse öffnet",
    en: "A tap on the address opens",
    fr: "Un appui sur l'adresse ouvre",
    it: "Un tocco sull'indirizzo apre",
  },
  trend: {
    de: "Balken der letzten 24 Stunden anzeigen",
    en: "Show the bars of the last 24 hours",
    fr: "Afficher les barres des dernières 24 heures",
    it: "Mostrare le barre delle ultime 24 ore",
  },
};

const NO_MAP_WORD = { de: "Nichts", en: "Nothing", fr: "Rien", it: "Niente" };

const BADGE_LABELS = {
  availability: { de: "Frei-Badge", en: "Availability badge", fr: "Badge disponibilité", it: "Badge disponibilità" },
  accessibility: { de: "Zugangs-Badge", en: "Accessibility badge", fr: "Badge accès", it: "Badge accesso" },
  renewable: { de: "Grünstrom-Badge", en: "Renewable badge", fr: "Badge énergie verte", it: "Badge energia verde" },
};

// All plug-type values observed in the national data set — offered in the
// editor when the selected entity's own connector list isn't available yet.
const KNOWN_PLUG_TYPES = [
  "CCS Combo 1 Plug (Cable Attached)",
  "CCS Combo 2 Plug (Cable Attached)",
  "CHAdeMO",
  "Tesla Connector",
  "Type 1 Connector (Cable Attached)",
  "Type 2 Connector (Cable Attached)",
  "Type 2 Outlet",
  "Type J Swiss Standard",
];

/* The charge points of a site with the number of their sensors ("Charge
 * Point n"), in that order. A charge point that joined later has a number
 * after the others, whatever its place in the list. */
function numbered(connectors) {
  return connectors
    .map((c, i) => ({ c, num: Number(c.number) || i + 1 }))
    .sort((a, b) => a.num - b.num);
}

class SwissChargingStationsCardEditor extends HTMLElement {
  setConfig(config) {
    this._config = config;
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _render() {
    if (!this._hass || !this._config) return;
    if (!this._form) {
      this._form = document.createElement("ha-form");
      this._form.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        const config = { type: "custom:swiss-charging-stations-card", ...ev.detail.value };
        if (!config.title) delete config.title;
        if (!Array.isArray(config.plug_types) || !config.plug_types.length) {
          delete config.plug_types;
        }
        if (!Array.isArray(config.hidden_badges) || !config.hidden_badges.length) {
          delete config.hidden_badges;
        }
        if (!(Number(config.min_power) > 0)) delete config.min_power;
        if (!config.distance_from) delete config.distance_from;
        if (!config.map_provider || config.map_provider === "google") delete config.map_provider;
        if (config.trend !== false) delete config.trend;
        this.dispatchEvent(
          new CustomEvent("config-changed", {
            detail: { config },
            bubbles: true,
            composed: true,
          })
        );
      });
      this.appendChild(this._form);
    }
    const lang = ((this._hass.language || "en").split("-")[0]);
    this._form.hass = this._hass;
    this._form.data = {
      entity: this._config.entity || "",
      title: this._config.title || "",
      plug_types: this._config.plug_types || [],
      hidden_badges: this._config.hidden_badges || [],
      min_power: this._config.min_power,
      distance_from: this._config.distance_from || "",
      map_provider: this._config.map_provider || "google",
      trend: this._config.trend !== false,
    };
    // Offer only the plug types that actually exist at the selected site
    // (falling back to the full national list before an entity is picked).
    const stateObj = this._hass.states[this._config.entity];
    const sitePlugs =
      stateObj && Array.isArray(stateObj.attributes.connectors)
        ? [
            ...new Set(
              stateObj.attributes.connectors.flatMap((c) =>
                Array.isArray(c.plug_types) ? c.plug_types : []
              )
            ),
          ]
        : [];
    const plugOptions = (sitePlugs.length ? sitePlugs : KNOWN_PLUG_TYPES).map(
      (value) => ({ value, label: shortPlug(value, lang) || value })
    );
    this._form.schema = [
      {
        name: "entity",
        required: true,
        selector: { entity: { domain: "sensor", integration: "ich_tanke_strom" } },
      },
      { name: "title", selector: { text: {} } },
      {
        name: "plug_types",
        selector: {
          select: { multiple: true, mode: "dropdown", options: plugOptions },
        },
      },
      {
        name: "hidden_badges",
        selector: {
          select: { multiple: true, mode: "dropdown", options: [{ value: "availability", label: BADGE_LABELS.availability[lang] || BADGE_LABELS.availability.en }, { value: "accessibility", label: BADGE_LABELS.accessibility[lang] || BADGE_LABELS.accessibility.en }, { value: "renewable", label: BADGE_LABELS.renewable[lang] || BADGE_LABELS.renewable.en }] },
        },
      },
      {
        name: "min_power",
        selector: { number: { min: 0, max: 400, step: 1, mode: "box", unit_of_measurement: "kW" } },
      },
      {
        name: "distance_from",
        selector: { entity: { domain: ["zone", "person", "device_tracker"] } },
      },
      {
        name: "map_provider",
        selector: {
          select: {
            mode: "dropdown",
            options: [
              { value: "google", label: "Google Maps" },
              { value: "apple", label: "Apple Maps" },
              { value: "waze", label: "Waze" },
              { value: "none", label: NO_MAP_WORD[lang] || NO_MAP_WORD.en },
            ],
          },
        },
      },
      { name: "trend", selector: { boolean: {} } },
    ];
    this._form.computeLabel = (schema) =>
      (EDITOR_LABELS[schema.name] &&
        (EDITOR_LABELS[schema.name][lang] || EDITOR_LABELS[schema.name].en)) ||
      schema.name;
  }
}

customElements.define("swiss-charging-stations-card-editor", SwissChargingStationsCardEditor);

/* Writes a card's content. The <ha-card> stays in place and only what is in
 * it is replaced, and only when it differs: a new <ha-card> has no height
 * until it has rendered itself, the page would be shorter for that moment and
 * the browser would lose its scroll position. */
function paint(card, root, css, html) {
  if (!card._frame) {
    root.innerHTML = "<style></style><ha-card></ha-card>";
    card._frame = { style: root.querySelector("style"), body: root.querySelector("ha-card") };
  }
  const frame = card._frame;
  if (frame.css !== css) {
    frame.style.textContent = css;
    frame.css = css;
  }
  if (frame.html !== html) {
    frame.body.innerHTML = html;
    frame.html = html;
  }
}

class SwissChargingStationsCard extends HTMLElement {
  setConfig(config) {
    if (!config.entity) {
      throw new Error("swiss-charging-stations-card: 'entity' is required");
    }
    this._config = config;
  }

  static async getConfigElement() {
    // ha-form and the selector components are lazy-loaded by the frontend;
    // loading a core card editor first guarantees they are registered.
    if (window.loadCardHelpers) {
      const helpers = await window.loadCardHelpers();
      const entitiesCard = await helpers.createCardElement({ type: "entities", entities: [] });
      if (entitiesCard && entitiesCard.constructor.getConfigElement) {
        await entitiesCard.constructor.getConfigElement();
      }
    }
    return document.createElement("swiss-charging-stations-card-editor");
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return 3;
  }

  static getStubConfig(hass) {
    const candidate = Object.keys(hass.states).find((id) =>
      id.startsWith("sensor.charging_station_favorite")
    );
    return { entity: candidate || "" };
  }

  _lang() {
    const lang = (this._hass && this._hass.language) || "en";
    return lang.split("-")[0];
  }

  disconnectedCallback() {
    // A card that comes back (another view, the editor) reads afresh.
    this._historyAt = 0;
  }

  /* The status sensor of charge point `num` of a site. The sensors of a
   * site belong to one device, and their entity IDs end in
   * "_connector_<n>_status"; the part before that need not be the site's
   * own entity ID (entries from before the per-entry tag, renamed
   * entities), so they are looked up through the device. Where two match
   * one number (a leftover beside the live one), the one with a state
   * wins. The sensors name their charge point (attribute evse_id); that
   * decides, whatever number the entity ID carries. Null when there is
   * none - the tile then shows no "for 25 min". */
  _connectorEntity(num, evseId) {
    const registry = this._hass.entities;
    const site = registry && registry[this._config.entity];
    if (!site || !site.device_id) {
      const id = `${this._config.entity}_connector_${num}_status`;
      return this._usable(id) && this._isSensorOf(id, evseId) ? id : null;
    }
    if (this._connectorsOf !== registry || this._connectorsFor !== this._config.entity) {
      this._connectorsOf = registry;
      this._connectorsFor = this._config.entity;
      this._connectors = {};
      for (const entry of Object.values(registry)) {
        if (entry.device_id !== site.device_id) continue;
        const match = /_connector_(\d+)_status$/.exec(entry.entity_id);
        if (match) (this._connectors[match[1]] = this._connectors[match[1]] || []).push(entry.entity_id);
        (this._connectors.all = this._connectors.all || []).push(entry.entity_id);
      }
    }
    const own = (this._connectors.all || []).find(
      (id) => this._usable(id) && evseId && this._hass.states[id].attributes?.evse_id === evseId
    );
    return (
      own ||
      (this._connectors[String(num)] || []).find((id) => this._usable(id) && this._isSensorOf(id, evseId)) ||
      null
    );
  }

  /* False for a sensor that names another charge point as its own. */
  _isSensorOf(entityId, evseId) {
    const own = this._hass.states[entityId].attributes?.evse_id;
    return !own || !evseId || own === evseId;
  }

  _usable(entityId) {
    const stateObj = this._hass.states[entityId];
    return Boolean(stateObj) && !NO_STATE.includes(String(stateObj.state));
  }

  /* Reads the last 24 hours once and then every few minutes: the site's
   * number of free points for the bars, and the status of every charge
   * point for "occupied for". Runs beside the rendering; a failure (no
   * recorder, no rights) just leaves the card without bars. */
  _loadHistory(stateObj, isSite, connectors) {
    if (this._config.trend === false || !this._hass.callWS) return;
    const now = Date.now();
    if (this._historyFor === this._config.entity && now - (this._historyAt || 0) < HISTORY_REFRESH_MS) {
      return;
    }
    if (this._historyFor !== this._config.entity) this._history = null;
    this._historyFor = this._config.entity;
    this._historyAt = now;
    const ids = [this._config.entity];
    if (isSite) {
      for (const { c, num } of numbered(connectors)) {
        const id = this._connectorEntity(num, c.evse_id);
        if (id) ids.push(id);
      }
    }
    const entity = this._config.entity;
    this._hass
      .callWS({
        type: "history/history_during_period",
        start_time: new Date(now - HISTORY_HOURS * 3600 * 1000).toISOString(),
        end_time: new Date(now).toISOString(),
        entity_ids: ids,
        // A single station has its raw status in an attribute; a site's
        // sensors say all that is needed in their state.
        minimal_response: isSite,
        no_attributes: isSite,
        significant_changes_only: false,
      })
      .then((result) => {
        if (this._config.entity !== entity) return;
        this._history = { start: now / 1000 - HISTORY_HOURS * 3600, end: now / 1000, rows: {} };
        for (const id of ids) this._history.rows[id] = historyRows(result && result[id]);
        this._render();
      })
      .catch(() => {
        this._history = null;
      });
  }

  /* "for 25 min" of one charge point, or "". `rows` are [{t, v}] of its
   * status; `changed` is the entity's own last change, used where the
   * history says nothing or began with the present status. */
  _sinceText(rows, changed) {
    const now = Date.now() / 1000;
    const found = rows && rows.length ? sinceFromRows(rows) : null;
    let since = found ? found.since : null;
    let over = false;
    if (found && found.open) {
      // Unchanged in all the history there is: the entity may know better.
      if (changed !== null && changed < since) since = changed;
      else over = true;
    }
    if (since === null) since = changed;
    if (since === null || !Number.isFinite(since)) return "";
    const lang = this._lang();
    const word = SINCE_WORD[lang] || SINCE_WORD.en;
    // Unchanged for as long as the history reaches: "for over 24 h".
    if (over) return `${word} ${OVER_WORD[lang] || OVER_WORD.en} ${HISTORY_HOURS} h`;
    return `${word} ${formatDuration(now - since)}`;
  }

  _changed(entityId) {
    const stateObj = entityId ? this._hass.states[entityId] : null;
    const time = stateObj ? Date.parse(stateObj.last_changed) / 1000 : NaN;
    return Number.isFinite(time) ? time : null;
  }

  /* The bars: one per hour, as high as the share of free points. */
  _trend(isSite, total) {
    const history = this._history;
    if (this._config.trend === false || !history || this._historyFor !== this._config.entity) return "";
    const rows = (history.rows[this._config.entity] || []).map((row) => {
      if (isSite) {
        const value = NO_STATE.includes(String(row.s)) ? NaN : Number(row.s);
        return { t: row.t, v: Number.isFinite(value) ? value : null };
      }
      const raw = row.a && row.a.status_raw;
      return { t: row.t, v: raw === "Available" ? 1 : SINCE_STATUSES.includes(raw) ? 0 : null };
    });
    // Bars are hours of the clock: the last one is the hour that is running,
    // the first one the same hour yesterday plus one.
    const running = new Date(history.end * 1000);
    running.setMinutes(0, 0, 0);
    const first = running.getTime() / 1000 - (HISTORY_HOURS - 1) * 3600;
    const means = hourlyMeans(rows, first, history.end);
    if (means.filter((mean) => mean !== null).length < 2 || !(total > 0)) return "";
    const ticks = [];
    const bars = means.map((mean, index) => {
      const hour = new Date((first + index * 3600) * 1000).getHours();
      const label = `${String(hour).padStart(2, "0")}:00`;
      // Every third hour is named below the bars.
      ticks.push(`<div class="tick">${hour % 3 === 0 ? `<span>${String(hour).padStart(2, "0")}</span>` : ""}</div>`);
      if (mean === null) return `<div class="bar none" title="${label}"></div>`;
      const share = Math.max(0, Math.min(1, mean / total));
      const height = Math.max(12, Math.round(share * 100));
      const text = isSite ? `${Math.round(mean * 10) / 10}/${total}` : `${Math.round(share * 100)} %`;
      return `<div class="bar ${share > 0 ? "free" : "full"}" style="height:${height}%;" title="${label} · ${text}"></div>`;
    });
    const lang = this._lang();
    return `<div class="trend" aria-hidden="true">
      <div class="caption"><span>${this._escape(TREND_WORD[lang] || TREND_WORD.en)}</span><span>${this._escape(NOW_WORD[lang] || NOW_WORD.en)} →</span></div>
      <div class="bars">${bars.join("")}</div>
      <div class="ticks">${ticks.join("")}</div>
    </div>`;
  }

  _render() {
    if (!this._hass || !this._config) return;
    const stateObj = this._hass.states[this._config.entity];

    if (!this._root) {
      this._root = this.attachShadow({ mode: "open" });
      this._root.addEventListener("click", (ev) => this._openMoreInfo(ev));
    }

    if (!stateObj) {
      paint(this, this._root, "", `<div style="padding:16px;">
        Entity not found: ${this._escape(this._config.entity)}</div>`);
      return;
    }

    const attrs = stateObj.attributes;
    const isSite = Array.isArray(attrs.connectors);
    // Renewable-energy badge: shown when the operator declares green power —
    // for a site only when no connector explicitly says otherwise.
    // Accessibility badge: localized text from the sensor, color keyed off
    // the raw declaration (absent in sources without the field).
    const hiddenBadges = new Set(this._config.hidden_badges || []);
    const accText = attrs.accessibility_text;
    const accClass =
      attrs.accessibility === "Restricted access"
        ? "acc-restricted"
        : attrs.accessibility === "Paying publicly accessible"
          ? "acc-paying"
          : "acc-free";
    let renewable;
    if (isSite) {
      const flags = attrs.connectors.map((c) => c.renewable);
      renewable = flags.some((f) => f === true) && !flags.some((f) => f === false);
    } else {
      renewable = attrs.renewable_energy === true;
    }
    const title =
      this._config.title || attrs.friendly_name || this._config.entity;
    const addressParts = [
      attrs.street,
      [attrs.postal_code, attrs.city].filter(Boolean).join(" "),
    ].filter(Boolean);
    const address = addressParts.join(", ");
    // A tap on the address opens the maps app with the way there.
    const provider = this._config.map_provider || "google";
    const addressUrl =
      provider === "none" ? "" : mapUrl(provider, attrs.latitude, attrs.longitude, address);
    // Straight-line distance from a zone, a person or a device tracker.
    let distance = "";
    const origin = this._config.distance_from ? this._hass.states[this._config.distance_from] : null;
    if (origin && attrs.latitude != null && attrs.longitude != null) {
      const km = distanceKm(
        Number(origin.attributes.latitude),
        Number(origin.attributes.longitude),
        Number(attrs.latitude),
        Number(attrs.longitude)
      );
      if (Number.isFinite(km)) {
        const system = (this._hass.config && this._hass.config.unit_system) || {};
        distance = formatDistance(km, system.length === "mi");
      }
    }
    // Localized server-built weekly schedule ("Mo–Fr 08:00–20:00 · Sa
    // 07:30–18:00" / "24 h geöffnet"), absent when the source has no
    // schedule data for this site.
    const openingHours = attrs.opening_hours || "";
    // Published ad-hoc price ("0.57 CHF/kWh"), absent for operators that
    // publish none — language-neutral source text, shown as-is.
    let price = attrs.price ? localPrice(attrs.price, this._lang()) : "";
    // Prices belong to charge points. Where they differ within a site (AC
    // and DC), every tile carries its own and the header names the lowest.
    let tilePrices = false;

    // When the site is closed (outside opening hours) the operator may keep
    // reporting connectors as Available — technically correct, but you can't
    // charge right now, so the tiles must not stay green (user report).
    const siteClosed = attrs.site_status === "closed";
    const closedWord =
      SITE_STATUS_WORDS.closed[this._lang()] || SITE_STATUS_WORDS.closed.en;

    // Optional per-card plug-type filter (config `plug_types`, set in the
    // visual editor): purely visual — the favorite, its sensors, and the
    // dashboard row keep covering the whole site. Availability badge counts
    // only the visible connectors then. Tiles keep their original number so
    // they still match the per-connector sensors. If the filter matches
    // nothing (e.g. the operator renamed its plug strings), fall back to
    // showing everything rather than a dead card.
    const visiblePlugs =
      Array.isArray(this._config.plug_types) && this._config.plug_types.length
        ? this._config.plug_types
        : null;
    const plugMatch = (plugs) =>
      !visiblePlugs ||
      (Array.isArray(plugs) && plugs.some((p) => visiblePlugs.includes(p)));
    // Optional minimum power (config `min_power`, kW): the same kind of
    // filter, and with the same fallback when it matches nothing.
    const minPower = Number(this._config.min_power) > 0 ? Number(this._config.min_power) : 0;

    this._loadHistory(stateObj, isSite, isSite ? attrs.connectors : []);
    const history =
      this._history && this._historyFor === this._config.entity ? this._history.rows : {};
    let trendTotal = 1;

    let boxes;
    let badge = "";
    let badgeClass = "";
    if (isSite) {
      let shown = numbered(attrs.connectors);
      if (visiblePlugs) {
        const filtered = shown.filter(({ c }) => plugMatch(c.plug_types));
        if (filtered.length) shown = filtered;
      }
      if (minPower) {
        const filtered = shown.filter(({ c }) => Number(c.power_kw) >= minPower);
        if (filtered.length) shown = filtered;
      }
      trendTotal = attrs.count_total || attrs.connectors.length;
      const filtering = shown.length !== attrs.connectors.length;
      const total = filtering
        ? shown.length
        : attrs.count_total || attrs.connectors.length;
      const available = filtering
        ? shown.filter(({ c }) => c.status_raw === "Available").length
        : Number(stateObj.state) || 0;
      const siteWords = Object.prototype.hasOwnProperty.call(SITE_STATUS_WORDS, attrs.site_status) ? SITE_STATUS_WORDS[attrs.site_status] : undefined;
      if (siteWords) {
        // Whole site closed / out of service — show the reason instead of
        // "0/6". Full-day closures (e.g. Sundays) say "closed today" so the
        // schedule-driven closure reads differently from being outside
        // today's hours.
        badge =
          siteClosed && attrs.closed_all_day_today
            ? CLOSED_TODAY_WORDS[this._lang()] || CLOSED_TODAY_WORDS.en
            : siteWords[this._lang()] || siteWords.en;
        badgeClass = siteClosed ? "closed" : "alert";
      } else {
        // Availability badge mirrors the tile colors: green while something
        // is still free, red when every connector is taken.
        const word = AVAILABLE_WORD[this._lang()] || AVAILABLE_WORD.en;
        badge = `${available}/${total} ${word}`;
        badgeClass = available > 0 ? "ok" : "busy";
      }
      tilePrices = new Set(shown.map(({ c }) => c.price || "")).size > 1;
      if (tilePrices && price) {
        price = `${FROM_WORD[this._lang()] || FROM_WORD.en} ${price}`;
      }
      boxes = shown.map(({ c, num }) => {
        let since = "";
        if (!siteClosed && SINCE_STATUSES.includes(c.status_raw)) {
          const id = this._connectorEntity(num, c.evse_id);
          if (id) {
            const rows = (history[id] || []).map((row) => ({
              t: row.t,
              v: NO_STATE.includes(String(row.s)) ? null : row.s,
            }));
            since = this._sinceText(rows, this._changed(id));
          }
        }
        return this._box(
          siteClosed ? "Closed" : c.status_raw,
          siteClosed ? closedWord : c.status,
          c.power_kw,
          shortPlugs(c.plug_types, this._lang()),
          num,
          tilePrices ? shortPrice(c.price) : "",
          since
        );
      });
    } else {
      let since = "";
      if (!siteClosed && SINCE_STATUSES.includes(attrs.status_raw)) {
        const rows = (history[this._config.entity] || []).map((row) => ({
          t: row.t,
          v: (row.a && row.a.status_raw) || null,
        }));
        since = this._sinceText(rows, this._changed(this._config.entity));
      }
      boxes = [
        this._box(
          siteClosed ? "Closed" : attrs.status_raw,
          siteClosed ? closedWord : stateObj.state,
          attrs.power_kw,
          shortPlugs(attrs.plug_types, this._lang()),
          null,
          "",
          since
        ),
      ];
    }
    const trend = this._trend(isSite, trendTotal);
    const addressText = [address, distance].filter(Boolean).join(" · ");

    paint(this, this._root, `
        .wrap { padding: 12px 16px 16px; }
        .head {
          display: flex; align-items: flex-start; justify-content: space-between;
          gap: 8px; margin-bottom: 2px;
        }
        .badges {
          flex: none; display: flex; flex-direction: column;
          gap: 4px; align-items: stretch; min-width: 84px;
        }
        .title {
          font-size: 1.15em; font-weight: 500;
          color: var(--primary-text-color);
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .badge {
          font-size: 0.85em; font-weight: 500; text-align: center;
          padding: 2px 10px; border-radius: 12px;
          background: var(--secondary-background-color, rgba(127,127,127,.15));
          color: var(--primary-text-color);
        }
        .badge.acc-free,
        .badge.acc-restricted,
        .badge.acc-paying {
          background: #546e7a;
          color: #fff;
        }
        .badge.eco {
          background: #1B5E20;
          padding: 3px 8px;
          display: flex; align-items: center; justify-content: center;
        }
        .badge.alert {
          background: var(--disabled-text-color, #757575);
          color: #fff;
        }
        .badge.closed {
          background: var(--info-color, #1565c0);
          color: #fff;
        }
        .badge.ok {
          background: var(--success-color, #2e7d32);
          color: #fff;
        }
        .badge.busy {
          background: var(--error-color, #c62828);
          color: #fff;
        }
        .addr {
          font-size: 0.85em; color: var(--secondary-text-color);
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
        }
        .addr a { color: inherit; text-decoration: none; }
        .addr a:hover, .addr a:focus-visible { text-decoration: underline; }
        .subhead { margin-bottom: 12px; }
        .trend { margin: -4px 0 12px; }
        .caption {
          display: flex; justify-content: space-between;
          font-size: 0.75em; color: var(--secondary-text-color); margin-bottom: 3px;
        }
        .bars, .ticks { display: flex; gap: 2px; }
        .bars {
          align-items: flex-end; height: 32px;
          border-bottom: 1px solid var(--divider-color, rgba(127,127,127,.3));
        }
        .bar, .tick { flex: 1 1 0; min-width: 0; }
        .bar { border-radius: 2px 2px 0 0; }
        .bar.free { background: var(--success-color, #2e7d32); }
        .bar.full { background: var(--error-color, #c62828); }
        .bar.none { height: 0; }
        .tick {
          font-size: 0.7em; line-height: 1.5; color: var(--secondary-text-color);
          white-space: nowrap; overflow: visible;
        }
        .tick span {
          display: inline-block; padding-left: 2px;
          border-left: 1px solid var(--divider-color, rgba(127,127,127,.5));
        }
        .grid {
          display: grid; gap: 8px;
          grid-template-columns: repeat(auto-fill, minmax(110px, 1fr));
        }
        .box {
          border-radius: 8px; padding: 10px 8px; color: #fff;
          display: flex; flex-direction: column; align-items: center;
          gap: 2px; text-align: center; cursor: pointer;
          min-height: 64px; justify-content: center;
        }
        .box .num { font-size: 1em; font-weight: 700; opacity: 0.95; }
        .box .plug { font-size: 0.95em; font-weight: 600; }
        .box .power { font-size: 1.1em; font-weight: 600; }
        .box .status { font-size: 0.85em; font-weight: 500; }
        .box .since { font-size: 0.8em; font-weight: 400; opacity: 0.95; }
        .box .price { font-size: 0.8em; font-weight: 500; opacity: 0.95; }
      `, `
        <div class="wrap">
          <div class="head">
            <div class="title">${this._escape(title)}</div>
            <div class="badges">
            ${badge && !hiddenBadges.has("availability") ? `<div class="badge${badgeClass ? ` ${badgeClass}` : ""}">${this._escape(badge)}</div>` : ""}
            ${accText && !hiddenBadges.has("accessibility") ? `<div class="badge ${accClass}">${this._escape(accText)}</div>` : ""}
            ${renewable && !hiddenBadges.has("renewable") ? `<div class="badge eco" title="Renewable energy"><svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true"><path fill="#fff" d="M17,8C8,10 5.9,16.17 3.82,21.34L5.71,22L6.66,19.7C7.14,19.87 7.64,20 8,20C19,20 22,3 22,3C21,5 14,5.25 9,6.25C4,7.25 2,11.5 2,13.5C2,15.5 3.75,17.25 3.75,17.25C7,8 17,8 17,8Z"/></svg></div>` : ""}
            </div>
          </div>
          <div class="subhead">
            ${addressText ? `<div class="addr">${addressUrl ? `<a href="${this._escape(addressUrl)}" target="_blank" rel="noopener noreferrer">${this._escape(addressText)}</a>` : this._escape(addressText)}</div>` : ""}
            ${openingHours ? `<div class="addr">${this._escape(openingHours)}</div>` : ""}
            ${price ? `<div class="addr">${this._escape(price)}</div>` : ""}
          </div>
          ${trend}
          <div class="grid">${boxes.join("")}</div>
        </div>
      `);
  }

  _openMoreInfo(ev) {
    if (!this._hass.states[this._config.entity]) return;
    // The address is a link of its own and must not open the dialog too.
    if (ev.composedPath().some((node) => node.tagName === "A")) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        bubbles: true,
        composed: true,
        detail: { entityId: this._config.entity },
      })
    );
  }

  _box(statusRaw, statusText, powerKw, plugShort, num, priceShort = "", sinceText = "") {
    const color = Object.prototype.hasOwnProperty.call(STATUS_COLORS, statusRaw) ? STATUS_COLORS[statusRaw] : UNKNOWN_COLOR;
    const power = powerKw ? `${Number(powerKw)} kW` : "";
    return `<div class="box" style="background:${color};">
      ${num !== null ? `<div class="num">#${num}</div>` : ""}
      ${plugShort ? `<div class="plug">${this._escape(plugShort)}</div>` : ""}
      ${power ? `<div class="power">${this._escape(power)}</div>` : ""}
      <div class="status">${this._escape(statusText || "?")}</div>
      ${sinceText ? `<div class="since">${this._escape(sinceText)}</div>` : ""}
      ${priceShort ? `<div class="price">${this._escape(priceShort)}</div>` : ""}
    </div>`;
  }

  _escape(value) {
    // Attribute-safe as well: quotes are escaped too.
    return String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }
}

customElements.define("swiss-charging-stations-card", SwissChargingStationsCard);
// Backward-compatibility alias for cards created under the former element name.
customElements.define("ich-tanke-strom-card", class extends SwissChargingStationsCard {});

window.customCards = window.customCards || [];
window.customCards.push({
  type: "swiss-charging-stations-card",
  name: "Swiss Charging Stations Card",
  description:
    "Colored per-connector status boxes for a favorite charging station or site (ich-tanke-strom.ch).",
  preview: true,
});

/* ===================================================================== */
/* Everything below is the dashboard strategy — self-contained and kept   */
/* inside an IIFE so its names never collide with another integration     */
/* shipping the same core in the global scope.                            */
/* ===================================================================== */
(() => {
/* =====================================================================
 * Dashboard strategy core — shared building blocks
 * =====================================================================
 * A Lovelace dashboard strategy generates a dashboard in the browser at
 * render time. Nothing is written to .storage: the dashboard belongs to
 * the user, the integration only supplies the recipe.
 *
 * ⚠️ This block is duplicated into every integration that ships a
 * strategy. Each integration is its own HACS repository and must not
 * depend on another one being installed, so a shared file is not an
 * option. Keep the copies in sync and bump CORE_VERSION when the shared
 * part changes — it identifies which revision a copy was taken from.
 * ===================================================================== */

const CORE_VERSION = "1.1.1";

/* 1.1.1 - review follow-ups on the `strategy:` options
 *   (a) `map: false` only dropped the view with path "map". Where the map is
 *       a section inside another view (or a card in a panel view) it stayed
 *       visible. The option now also strips map cards out of every view: a
 *       section left with nothing but headings is dropped, and a view that
 *       ends up without any sections or cards is dropped as well.
 *   (b) The view flavour hardcoded max_columns: 2 and discarded the user's
 *       `max_columns`. It now uses the option when valid, else the value of
 *       the first sections view, else 2.
 *   (c) The view flavour copied only sections and cards, losing a view's
 *       `header` and `badges`. Both are carried over from the first view
 *       that has them. */

/* --- Registry access -------------------------------------------------
 * The registries are the only reliable way to find an integration's
 * entities: entity_id patterns are user-editable, unique_id is not.
 * Both calls are cheap and cached by the frontend for the render pass.
 */
async function loadRegistry(hass) {
  const [entities, devices] = await Promise.all([
    hass.callWS({ type: "config/entity_registry/list" }),
    hass.callWS({ type: "config/device_registry/list" }),
  ]);
  return { entities, devices };
}

/** All registry entries belonging to one integration (platform == domain). */
function entriesOfDomain(entities, domain) {
  return entities.filter((e) => e.platform === domain && !e.disabled_by);
}

/** Registry entries of one config entry, keyed by unique_id suffix.
 *  Mirrors the `f"{entry_id}_{suffix}"` convention the integrations use. */
function bySuffix(entities, configEntryId) {
  const out = {};
  const prefix = `${configEntryId}_`;
  for (const e of entities) {
    if (e.config_entry_id !== configEntryId) continue;
    if (typeof e.unique_id === "string" && e.unique_id.startsWith(prefix)) {
      out[e.unique_id.slice(prefix.length)] = e.entity_id;
    }
  }
  return out;
}

/** Group an integration's entities by the device they belong to.
 *  Returns [{device, entities:[registryEntry,...]}] sorted by device name. */
function groupByDevice(domainEntries, devices) {
  const byId = new Map(devices.map((d) => [d.id, d]));
  const groups = new Map();
  for (const e of domainEntries) {
    if (!e.device_id) continue;
    if (!groups.has(e.device_id)) groups.set(e.device_id, []);
    groups.get(e.device_id).push(e);
  }
  return [...groups.entries()]
    .map(([id, list]) => ({ device: byId.get(id), entities: list }))
    .filter((g) => g.device)
    .sort((a, b) => deviceName(a.device).localeCompare(deviceName(b.device)));
}

function deviceName(device) {
  return device.name_by_user || device.name || "";
}

/* --- Card helpers ---------------------------------------------------- */

const heading = (text, icon, badges) => {
  const card = { type: "heading", heading: text };
  if (icon) card.icon = icon;
  if (badges && badges.length) card.badges = badges;
  return card;
};

const grid = (cards, columnSpan) => {
  const section = { type: "grid", cards: cards.filter(Boolean) };
  if (columnSpan) section.column_span = columnSpan;
  return section;
};

const tile = (entity, extra = {}) => ({ type: "tile", entity, ...extra });

/** Map card fed from the integration's geo_location source.
 *  Deliberately uses geo_location_sources instead of an entity list: the
 *  markers are hidden entities, and the source keeps working when the
 *  set of markers changes between renders.
 *  labelAttribute writes the marker label into the source object, which is
 *  where the map card reads a geo-location source's label config from — the
 *  card-level label_mode only applies to `entities`. */
const mapCard = (domain, opts = {}) => ({
  type: "map",
  geo_location_sources: [
    opts.labelAttribute
      ? { source: domain, label_mode: "attribute", attribute: opts.labelAttribute }
      : domain,
  ],
  entities: opts.entities || ["zone.home"],
  default_zoom: opts.zoom ?? 8,
  theme_mode: "auto",
  grid_options: { columns: 12, rows: opts.rows ?? 6 },
});

/** Shown instead of an empty dashboard — an empty dashboard looks broken
 *  and gives the user nothing to act on. */
const emptyNotice = (text) => ({
  type: "markdown",
  content: text,
});

/* --- Localisation ----------------------------------------------------
 * Strategies run in the frontend, so hass.language is authoritative.
 * Falls back to English for any language the integration does not ship.
 */
function translator(strings, hass) {
  const lang = (hass.language || "en").split("-")[0];
  const table = strings[lang] || strings.en;
  return (key) => (table && table[key]) || (strings.en && strings.en[key]) || key;
}

/* --- Strategy base ---------------------------------------------------
 * Wraps the parts every strategy repeats: load registries, bail out
 * gracefully when the integration is not set up, and hand the concrete
 * strategy a prepared context.
 */

/* Options a user may put under `strategy:` in the raw configuration editor.
 * They are handled here in the core, so every integration supports the same
 * set without shipping its own option code:
 *
 *   map: false        drop the map: the full-screen map view as well as the
 *                     map cards inside section and panel views
 *   title: "..."      override the title
 *   max_columns: 3    column count of the generated section views (the view
 *                     flavour honours it too)
 *
 * Unknown keys are ignored on purpose - a strategy config is free-form, and a
 * typo should not take the dashboard down. */
const validColumns = (value) => {
  const cols = Number(value);
  return Number.isFinite(cols) && cols > 0 ? cols : undefined;
};

const isMapCard = (card) => Boolean(card) && card.type === "map";
const isHeadingCard = (card) => Boolean(card) && card.type === "heading";

/* Remove the map cards of one view. A section is dropped once only headings
 * remain - a heading merely labels the map that was just removed. Returns
 * null when nothing is left to show; views without a map card come back
 * untouched. */
const withoutMapCards = (view) => {
  let touched = false;
  const out = { ...view };
  if (Array.isArray(view.sections)) {
    out.sections = [];
    for (const section of view.sections) {
      const cards = Array.isArray(section.cards) ? section.cards : [];
      if (!cards.some(isMapCard)) {
        out.sections.push(section);
        continue;
      }
      touched = true;
      const rest = cards.filter((c) => !isMapCard(c));
      if (rest.some((c) => !isHeadingCard(c))) out.sections.push({ ...section, cards: rest });
    }
  }
  if (Array.isArray(view.cards) && view.cards.some(isMapCard)) {
    touched = true;
    out.cards = view.cards.filter((c) => !isMapCard(c));
  }
  if (!touched) return view;
  const empty = !(out.sections && out.sections.length) && !(out.cards && out.cards.length);
  return empty ? null : out;
};

const applyViewOptions = (views, config) => {
  const cfg = config || {};
  let out = views;
  if (cfg.map === false) {
    out = out
      .filter((v) => v.path !== "map")
      .map(withoutMapCards)
      .filter(Boolean);
  }
  const cols = validColumns(cfg.max_columns);
  if (cols) {
    out = out.map((v) => (v.type === "sections" ? { ...v, max_columns: cols } : v));
  }
  return out;
};

/* A view strategy must return exactly ONE view, while build() yields a list.
 * Section views are merged by concatenating their sections. A panel view (the
 * map) has no sections, so its cards become one full-width section instead -
 * that keeps the map visible rather than silently dropping it. */
const flattenToView = (views, title, icon, config) => {
  const sections = [];
  for (const v of views) {
    if (Array.isArray(v.sections) && v.sections.length) {
      sections.push(...v.sections);
    } else if (Array.isArray(v.cards) && v.cards.length) {
      sections.push(
        grid(
          v.cards.map((c) => ({
            ...c,
            grid_options: { columns: "full", rows: (c.grid_options || {}).rows ?? 8 },
          }))
        )
      );
    }
  }
  const sized = views.find((v) => v.type === "sections" && validColumns(v.max_columns));
  const view = {
    title,
    icon,
    type: "sections",
    max_columns: validColumns((config || {}).max_columns) ?? (sized ? validColumns(sized.max_columns) : 2),
    sections,
  };
  // header and badges live outside the sections and would be lost by the
  // merge above - keep the first ones the build produced.
  const withHeader = views.find((v) => v.header);
  if (withHeader) view.header = withHeader.header;
  const withBadges = views.find((v) => Array.isArray(v.badges) && v.badges.length);
  if (withBadges) view.badges = withBadges.badges;
  return view;
};

function defineDashboardStrategy(name, { domain, title, icon, build, strings, description }) {
  /* Shared by both strategy flavours: everything up to the finished view list. */
  const buildViews = async (config, hass) => {
    const t = translator(strings || {}, hass);
    let registry;
    try {
      registry = await loadRegistry(hass);
    } catch (err) {
      // Registry unreachable: render a readable message rather than
      // letting the dashboard fail with a blank screen.
      return [{ title: title, cards: [emptyNotice(`\u26a0\ufe0f ${err}`)] }];
    }
    const domainEntries = entriesOfDomain(registry.entities, domain);
    if (!domainEntries.length) {
      return [{ title: title, icon, cards: [emptyNotice(t("not_configured"))] }];
    }
    const views = await build({
      hass,
      config,
      t,
      domain,
      entities: domainEntries,
      devices: registry.devices,
      allEntities: registry.entities,
      helpers: { heading, grid, tile, mapCard, emptyNotice, bySuffix, groupByDevice, deviceName },
    });
    return applyViewOptions(views, config);
  };

  class Strategy extends HTMLElement {
    static async generate(config, hass) {
      const views = await buildViews(config, hass);
      return { title: (config && config.title) || title, views };
    }
  }

  /* The view flavour: fills a single view of a dashboard the user built
   * themselves, so adjusting the layout no longer requires "take control". */
  class ViewStrategy extends HTMLElement {
    static async generate(config, hass) {
      const views = await buildViews(config, hass);
      return flattenToView(views, (config && config.title) || title, icon, config);
    }
  }

  // getCreateSuggestions lets Home Assistant offer sensible defaults when the
  // strategy is picked from the "new dashboard" dialog.
  Strategy.getCreateSuggestions = () => ({ title, icon });

  customElements.define(`ll-strategy-dashboard-${name}`, Strategy);
  customElements.define(`ll-strategy-view-${name}`, ViewStrategy);

  // Announce the strategy to the frontend so it appears in the dashboard
  // creation dialog instead of having to be typed into the raw editor.
  window.customStrategies = window.customStrategies || [];
  if (!window.customStrategies.some((s) => s.type === name)) {
    window.customStrategies.push({
      type: name,
      strategyType: "dashboard",
      name: title,
      description: description || "",
    });
  }
  return Strategy;
}


/* =====================================================================
 * Dashboard strategy: Swiss Charging Stations
 * =====================================================================
 * Generates the dashboard in the browser at render time. Earlier versions
 * created a dashboard in the user's Lovelace storage and kept a card per
 * favorite in sync with it; a strategy produces the same layout without
 * writing anything into the user's configuration.
 *
 * It also keeps itself current: adding or removing a favorite changes the
 * dashboard on the next load, with no card to sync and no leftovers when a
 * favorite is deleted.
 *
 * Usage — create an empty dashboard, open the raw configuration editor and
 * replace its content with:
 *
 *     strategy:
 *       type: custom:swiss-charging-stations
 *     views: []
 * ===================================================================== */

const SCS_STRINGS = {
  en: {
    stations: "Charging stations",
    map: "Map",
    not_configured:
      "### Swiss Charging Stations is not set up yet\n\nAdd the integration under **Settings → Devices & services** first. This dashboard then fills itself — there is nothing to configure here.",
  },
  de: {
    stations: "Ladestationen",
    map: "Karte",
    not_configured:
      "### Swiss Charging Stations ist noch nicht eingerichtet\n\nFüge die Integration zuerst unter **Einstellungen → Geräte & Dienste** hinzu. Dieses Dashboard füllt sich danach von selbst — hier ist nichts einzustellen.",
  },
  fr: {
    stations: "Bornes de recharge",
    map: "Carte",
    not_configured:
      "### Swiss Charging Stations n'est pas encore configuré\n\nAjoutez d'abord l'intégration sous **Paramètres → Appareils et services**. Ce tableau de bord se remplit ensuite tout seul.",
  },
  it: {
    stations: "Stazioni di ricarica",
    map: "Mappa",
    not_configured:
      "### Swiss Charging Stations non è ancora configurato\n\nAggiungi prima l'integrazione in **Impostazioni → Dispositivi e servizi**. Questa dashboard si riempie poi da sola.",
  },
};

/* unique_id suffixes carrying a favorite's headline values. Everything else
 * a favorite produces is per-connector detail, which the bundled card below
 * already renders as status boxes — repeating it as tiles would bury the
 * summary. Mirrors the unique_id scheme of the sensor platform. */
const SCS_SUMMARY_SUFFIXES = new Set([
  "free",
  "available",
  "status",
  "site_status",
  "price",
  "price_kwh",
  "power",
  "plug_type",
  "operator",
  "station_id",
]);

const SCS_isSummary = (suffix) =>
  SCS_SUMMARY_SUFFIXES.has(suffix) ||
  suffix.startsWith("free_") ||
  suffix.startsWith("available_");

defineDashboardStrategy("swiss-charging-stations", {
  domain: "ich_tanke_strom",
  title: "Swiss Charging Stations",
  icon: "mdi:ev-station",
  description: "Map of every charging station in range plus one section per favorite, generated live from the integration.",
  strings: SCS_STRINGS,

  async build({ t, domain, entities, devices, allEntities, helpers }) {
    const { heading, grid, tile, mapCard, groupByDevice, deviceName, bySuffix } = helpers;
    const views = [];

    // --- Map ----------------------------------------------------------
    // The markers come from the radius entry; a setup with favorites only
    // has none, and an empty map would just look broken.
    const hasMarkers = entities.some((e) => e.entity_id.startsWith("geo_location."));
    if (hasMarkers) {
      views.push({
        title: t("map"),
        path: "map",
        icon: "mdi:map-marker-radius",
        type: "panel",
        cards: [mapCard(domain, { zoom: 11, rows: 12, labelAttribute: "status" })],
      });
    }

    // --- One section per config entry ---------------------------------
    // Each entry (the radius search and every favorite) is its own device,
    // so grouping by device gives exactly one section per entry.
    // The radius search goes first — it is the entry point, and its filter
    // entities are what a user reaches for. Favorites follow, alphabetically
    // as groupByDevice already returns them.
    const sections = [];
    const searchSections = [];
    for (const group of groupByDevice(entities, devices)) {
      const name = deviceName(group.device);
      const entryId = group.entities.find((e) => e.config_entry_id)?.config_entry_id;
      const ids = entryId ? bySuffix(allEntities, entryId) : {};

      // A favorite is driven by its status (single charge point) or its
      // available count (whole site). The radius entry carries the same two
      // suffixes as *filter* entities (select/number), which the bundled
      // card cannot render — hence the explicit sensor check.
      const cardEntity = [ids.status, ids.available].find(
        (entityId) => typeof entityId === "string" && entityId.startsWith("sensor.")
      );

      const cards = [heading(name, "mdi:ev-station")];
      if (cardEntity) {
        cards.push({ type: "custom:swiss-charging-stations-card", entity: cardEntity, title: name });
      }

      // Alongside the card only the headline values; without a card (the
      // radius entry) everything the entry offers, filters included.
      const summaryIds = new Set(
        Object.entries(ids)
          .filter(([suffix]) => SCS_isSummary(suffix))
          .map(([, entityId]) => entityId)
      );
      cards.push(
        ...group.entities
          .filter(
            (e) =>
              !e.hidden_by &&
              !e.entity_id.startsWith("geo_location.") &&
              e.entity_id !== cardEntity &&
              (cardEntity ? summaryIds.has(e.entity_id) : true)
          )
          .map((e) => e.entity_id)
          // Registry order is not stable — sort so the layout does not
          // reshuffle between reloads.
          .sort()
          .map((entityId) => tile(entityId, { grid_options: { columns: 6 } }))
      );

      (cardEntity ? sections : searchSections).push(grid(cards));
    }
    sections.unshift(...searchSections);

    if (sections.length) {
      views.push({
        title: t("stations"),
        path: "stations",
        icon: "mdi:star",
        type: "sections",
        max_columns: 2,
        sections,
      });
    }

    return views;
  },
});
})();
