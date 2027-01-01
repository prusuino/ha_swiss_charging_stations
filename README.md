# Swiss Charging Stations (ich-tanke-strom.ch)

[![marketplace_badge](https://img.shields.io/badge/Marketplace-Default-41BDF5.svg)](https://hacs.xyz/docs/marketplace/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/prusuino/ha_swiss_charging_stations/blob/main/LICENSE)
[![Release](https://img.shields.io/github/v/release/prusuino/ha_swiss_charging_stations)](https://github.com/prusuino/ha_swiss_charging_stations/releases)
[![Validate](https://github.com/prusuino/ha_swiss_charging_stations/actions/workflows/validate.yml/badge.svg)](https://github.com/prusuino/ha_swiss_charging_stations/actions/workflows/validate.yml)
[![Tests](https://github.com/prusuino/ha_swiss_charging_stations/actions/workflows/tests.yml/badge.svg)](https://github.com/prusuino/ha_swiss_charging_stations/actions/workflows/tests.yml)
[![Home Assistant](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2Fprusuino%2Fha_swiss_charging_stations%2Fmain%2Fhacs.json&query=%24.homeassistant&label=Home%20Assistant&suffix=%2B&color=41BDF5)](https://www.home-assistant.io/)
[![Quality scale](https://img.shields.io/badge/Quality%20Scale-Platinum-e5e4e2.svg)](https://developers.home-assistant.io/docs/core/integration-quality-scale/)
[![Downloads](https://img.shields.io/github/downloads/prusuino/ha_swiss_charging_stations/total?label=Downloads&color=brightgreen)](https://github.com/prusuino/ha_swiss_charging_stations/releases)
<a href="https://www.buymeacoffee.com/prusuino"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me a Coffee" height="20"></a>

![Swiss Charging Stations](readme_header.png)

A Home Assistant custom integration that shows real-time availability of public EV charging stations in Switzerland, sourced from the official **ich-tanke-strom.ch** platform (BFE / EnergieSchweiz / swisstopo).

## Highlights

- **Live status of public charging points all over Switzerland**: from ich-tanke-strom.ch, refreshed every 5 minutes
- **Radius overview**: map markers and an available count around any location
- **Favorite station or site**: your regular charger, with a sensor for every connector
- **Live filters**: minimum power, plug type, status and operator as entities on the dashboard
- **Prices where published**: the ad-hoc price per kWh, and the cheapest station with a free charge point in your radius
- **Bundled card**: status boxes per connector, opening hours, accessibility and renewable energy
- **Triggers and conditions**: favorite became available or occupied, available count crossed a threshold, and a blueprint
- **Dashboard strategy**: Map and Charging stations views without building a card
- **Ask your voice assistant**: with a language model behind it, it finds a free charger at any place in Switzerland ([how it works](https://github.com/prusuino/ha_swiss_charging_stations#voice-assistant))

![Three favorite sites in Zurich shown with the bundled card: address, opening hours and price in the header, an availability badge, and one status box per connector with plug type and power](docs/card-example.png)

[![Open in Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=prusuino&repository=ha_swiss_charging_stations&category=integration)

No account or key is needed. Setup starts from your Home Assistant location, a favorite is found by its EvseID or by a search nearby, and names are in German, English, French and Italian.

## Background

ich-tanke-strom.ch, the charging-station registry of the Swiss Federal Office of Energy, publishes the public charging points across Switzerland as open data, with live status (available / occupied / out of service) for each one — no authentication required. The registry moved to a new platform on 18 December 2026 and operators are being connected to it one by one; at the end of December 2026 it listed about 18,600 charge points, against about 19,000 before the move (see [Data source & license](https://github.com/prusuino/ha_swiss_charging_stations#data-source--license)). This integration offers two independent ways to use that data, chosen when you add the integration:

- **Radius overview** — every station within a configurable radius around a location, each as a `geo_location` entity so they show up automatically on any Map card, plus live-adjustable filters.
- **Favorite station** — pin exactly one specific charge point you care about (e.g. your regular charger), independent of any location or radius. Repeatable — add the integration again for another favorite.
- **Favorite site** — pin an entire physical charging site (all its charge points combined into one device), useful for sites with several connectors at the same address. Repeatable, same as above.

## What it provides

### Radius overview

| Entity | Type | Description |
|---|---|---|
| `geo_location.charging_station_...` (English) / `geo_location.ladestation_...` (German) — see [Addressing the map markers](https://github.com/prusuino/ha_swiss_charging_stations#addressing-the-map-markers) | Geo-location | One per matching charging **site** (connectors at the same location are grouped, so multi-charger sites don't stack indistinguishable markers). State = distance from your configured location (km). The map label shows availability — "6/7 available" for multi-connector sites, the plain status for single chargers — refreshed live on every update; the marker goes unavailable while the data source is unreachable. Attributes: available/total count, max power (kW), plug types, operator, address, opening hours. |
| `sensor.charging_stations_available_<radius>km_<id>` | Sensor | Count of currently available stations matching the active filters within the radius. Attributes include totals, active filter values, the plug types/operators found in range, and `available_by_plug_type` — the available count per plug type as a dictionary. |
| `sensor.charging_stations_available_<radius>km_<id>_<plug>` | Sensor | Optional, one per plug type selected in the integration's **Configure** dialog (e.g. `..._ccs2`, `..._type2_cable`): count of available charge points offering that plug type. Respects the minimum-power and operator filters but ignores the live plug-type/status filters — filtering the map to Type 2 doesn't zero your "free CCS" count. |
| `sensor.charging_stations_cheapest_<radius>km_<id>` | Sensor | The lowest published price per kWh (CHF/kWh) among the sites within the radius that have a free charge point right now and pass the minimum-power, plug-type and operator filters. Attributes: `station_name`, `operator`, `street`, `city`, `price` (the full price text), `available`, `distance_km`, `sites_with_price` and `cheapest`, the five cheapest sites as a list. Unknown while no such site publishes a price. Of each site the lowest price among its free charge points counts. Only the energy price is compared: a time fee or a fee per session shows in the price text. |
| `number.charging_stations_min_power_kw_<radius>km_<id>` | Number | Minimum power filter (kW) — e.g. set to 50 to only show fast chargers. Takes effect immediately. |
| `select.charging_stations_plug_type_<radius>km_<id>` | Select | Plug type filter, options discovered dynamically from stations in range (e.g. CCS, Type 2, CHAdeMO). |
| `select.charging_stations_status_<radius>km_<id>` | Select | Availability filter: all / available only / occupied only. |
| `select.charging_stations_operator_<radius>km_<id>` | Select | Operator filter, options discovered dynamically from stations in range. |

`<radius>` is the entry's radius in km and `<id>` a four-character tag of the entry itself (the last four characters of its config entry id, lower-cased) — `sensor.charging_stations_available_15km_7f3a`, `select.charging_stations_status_15km_7f3a`. The radius alone does not tell two entries apart, since two entries at different locations may well share one; the tag does, and it stays fixed for the life of the entry. You find it in the entity ids on the entry's device page after setup. These are the ids suggested when an entity is first created; entities of a radius entry set up with version 1.10 or earlier keep the ids they already have (without the tag; the filter entities of an entry from before 1.10 also without the radius), and any entity can be renamed in its settings at any time.

Filter changes via the `number`/`select` entities apply immediately — no waiting for the next poll. Data is refreshed every 5 minutes.

The per-plug-type sensors are enabled in the integration's **Configure** dialog (Settings → Devices & services → Swiss Charging Stations → Configure): a multi-select of the plug types found in the Swiss network. Selecting or deselecting a type adds or removes its sensor immediately, no restart needed.

The radius is capped at **30 km**: larger areas make the source server slow (20–40+ seconds per fetch) and would flood Home Assistant with thousands of entities. Independently of the radius, at most the **500 nearest sites** get a map marker — the availability count sensor always covers the full filtered set.

### Favorite station

| Entity | Type | Description |
|---|---|---|
| `sensor.charging_station_favorite_<name>_<id>` | Sensor | Current status (available / occupied / out of service). |
| `sensor.charging_station_favorite_<name>_<id>_power_kw` | Sensor | Charging power (kW), as its own graphable sensor. |
| `sensor.charging_station_favorite_<name>_<id>_plug_type` | Sensor | Plug type(s) available at the station. |
| `sensor.charging_station_favorite_<name>_<id>_operator` | Sensor | The station's operator. |
| `sensor.charging_station_favorite_<name>_<id>_station_id` | Sensor | The station's EvseID (diagnostic). |
| `sensor.charging_station_favorite_<name>_<id>_price` | Sensor | The published ad-hoc (direct payment) price including VAT, e.g. "0.57 CHF/kWh" — kept as a text since some operators add a time fee ("+ 0.25 CHF/Min (> 1h)"), a fee per session or a parking fee for a car that stays plugged in without charging ("+ parking 0.10 CHF/Min (> 30 min)"). Only some operators publish an ad-hoc tariff; the rest show a localized "Not published". Raw value (or none) as a `price` attribute. See [Data source & license](https://github.com/prusuino/ha_swiss_charging_stations#data-source--license). |
| `sensor.charging_station_favorite_<name>_<id>_price_kwh` | Sensor | The price per kWh as a number (CHF/kWh), read from the price text, for graphs, comparisons and automations. Attributes: `price` (the full text), `per_minute` and `per_minute_after_minutes` (the time fee while charging and from when it applies), `per_session`, `parking_per_minute` and `parking_after_minutes` (the fee while the car is plugged in without charging, and from when). Unknown while the operator publishes no price. |

`<name>` is the favorite's name as a slug (`migros_aarau`) and `<id>` the entry's four-character tag, as for the radius entities above — two favorites can share a name, the tag keeps their entities apart: `sensor.charging_station_favorite_migros_aarau_7f3a_power_kw`. Suggested on first creation only; favorites set up with version 1.10 or earlier keep their ids.

The [dashboard strategy](https://github.com/prusuino/ha_swiss_charging_stations#dashboard) below lays all of them out for you, without you building a card by hand.

### Favorite site

| Entity | Type | Description |
|---|---|---|
| `sensor.charging_station_favorite_location_<name>_<id>` | Sensor | State = number of currently available charge points at the site. Attributes: total charge point count, `available_by_plug_type` (available count per plug type as a dictionary), derived site status, address, and a `connectors` list with each charge point's EvseID, number (`number`, the `<n>` of its sensors), own status, power (kW), and plug type. |
| `sensor.charging_station_favorite_location_<name>_<id>_available_<plug>` | Sensor | One per plug type present at the site (e.g. `..._available_ccs2`, `..._available_chademo`): number of currently available charge points offering that plug type — free CCS vs free CHAdeMO at a mixed site. Created automatically. |
| `sensor.charging_station_favorite_location_<name>_<id>_status` | Sensor | Derived overall site status: available / occupied / **closed** (outside the opening hours the operator published) / out of service (every connector out of service, also when no opening hours are known). Localized state; raw `site_status` attribute for automations. |
| `sensor.charging_station_favorite_location_<name>_<id>_connector_<n>_status` | Sensor | Current status of connector `<n>` at the site (available / occupied / out of service). Localized state; raw `status_raw` attribute (`Available`, `Occupied`, `OutOfService`, `Unknown`) for automations and cards, and the charge point's `evse_id`. |
| `sensor.charging_station_favorite_location_<name>_<id>_connector_<n>_power_kw` | Sensor | Charging power (kW) of connector `<n>`. |
| `sensor.charging_station_favorite_location_<name>_<id>_connector_<n>_plug_type` | Sensor | Plug type(s) of connector `<n>`. |
| `sensor.charging_station_favorite_location_<name>_<id>_connector_<n>_operator` | Sensor | Operator of connector `<n>`. Disabled by default on new installations (the site's summary sensor carries the operator); enable it on the device page if you want it. |
| `sensor.charging_station_favorite_location_<name>_<id>_connector_<n>_station_id` | Sensor | The connector's own EvseID (diagnostic). Disabled by default on new installations (the summary sensor lists every EvseID in its `connectors` attribute); enable it on the device page if you want it. |
| `sensor.charging_station_favorite_location_<name>_<id>_price` | Sensor | The site's published ad-hoc price — same behavior as the single-favorite price sensor above. |
| `sensor.charging_station_favorite_location_<name>_<id>_price_kwh` | Sensor | The site's price per kWh as a number — same behavior as the single-favorite sensor above. |

`<name>` and `<id>` as for a favorite station: the site's name as a slug plus the entry's four-character tag, e.g. `sensor.charging_station_favorite_location_migros_aarau_7f3a_connector_1_status`. One set of these five per connector is created automatically (e.g. a site with 6 connectors gets 6×5 = 30 connector sensors, plus the summary sensor above). A connector keeps its number; one that joins the site later gets the next free number. The [dashboard strategy](https://github.com/prusuino/ha_swiss_charging_stations#dashboard) below renders the site's summary and per-connector state without you building a card by hand.

Favorites (station or site) intentionally have no `geo_location` map marker — the radius overview already covers map display, so a favorite is tracked purely via its sensors, keeping the map free of clutter.

All favorite entities refresh live (every 5 minutes), independent of any radius overview you may also have configured.

## Addressing the map markers

The map markers are the one kind of entity without a fixed entity id: Home Assistant derives the object id from the entity's name, and that name is localized. The same site is `geo_location.ladestation_50kw_migros_aarau` on a German instance and `geo_location.charging_station_50kw_migros_aarau` on an English one (French `geo_location.borne_de_recharge_…`, Italian `geo_location.stazione_di_ricarica_…`). A card or template written against one language finds nothing on the other, so do not address markers by entity id — use their `source` attribute, which is always `ich_tanke_strom`:

- **Map card** — `geo_location_sources` draws every marker of this integration (also the ones hidden from the auto-generated overview) and follows sites as they come and go, and it can put the live availability on the marker label:

  ```yaml
  type: map
  geo_location_sources:
    - source: ich_tanke_strom
      label_mode: attribute
      attribute: status
  ```

- **Templates** — filter the `geo_location` domain on the `source` attribute instead of naming entities:

  ```jinja
  {{ states.geo_location
     | selectattr('attributes.source', 'eq', 'ich_tanke_strom')
     | selectattr('attributes.count_available', 'gt', 0)
     | map(attribute='name') | list }}
  ```

  This lists the sites in range with at least one free charger, in any language.

## Voice assistant

If your voice assistant uses a language model (one of Home Assistant's conversation integrations for cloud or local models, with **Assist** selected under *Control Home Assistant*), it can look for charging stations by itself, from Home Assistant 2026.10 on. There is nothing to configure. Ask for example:

- "Where is a fast charger free in Olten?"
- "What is the cheapest place to charge near Chur?"
- "Is a CHAdeMO plug free at the Würenlos service area?"

It works for every place in Switzerland, not only for the areas you have set up. Good to know:

- **How it finds a place.** By the addresses of the sites themselves: town, postal code or name of the site. No map service is asked. Distances are from the middle of the sites found there. A name that exists more than once (Buchs) is answered for the one with the most sites, and the others are named.
- **What it can filter.** Minimum power, plug, only free ones or all, radius, and the order: distance, price or power.
- **Your own area.** If you expose a sensor of a radius overview to the assistant (**Settings → Voice assistants → Expose**), the language model is told its name, so "is a charger free near me?" works. Without that, it is not passed on. What you ask, and the answers, go to the model you have chosen.
- **Only reading.** The tool reads the public data and changes nothing.
- **Not without a language model.** Home Assistant's built-in assistant only understands fixed sentences and does not use this.

## Automations

The integration brings a blueprint for the commonest case and its own triggers and conditions for the automation editor; the sensors work with the standard triggers as well.

### Blueprint: notify when a favorite station becomes available

The repository ships a blueprint that sends a notification to your phone when one of your favorite charging stations (a single charge point or a whole site) becomes available again: name, street and city, once when the status changes. Import it once, then create an automation from it:

[![Import blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fprusuino%2Fha_swiss_charging_stations%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fswiss_charging_station_available.yaml)

An action field takes your own steps; the text is available there as `{{ message }}`.

### Triggers and conditions in the automation editor

On Home Assistant 2026.10 or newer the integration adds its own entries to the automation editor's trigger list, on 2026.11 or newer also to the condition list. They target the integration's own sensors (pick an entity, a favorite's device or an area); the usual *for* duration and behaviour options apply.

| Trigger | Fires when |
|---|---|
| **Favorite station became available** | the derived status of a favorite charge point or site changes to available (opening hours respected) |
| **Favorite station became occupied** | the derived status changes to occupied |
| **Available count crossed a threshold** | the number of available charge points of a radius overview, a plug-type sensor or a favorite site crosses the threshold you set |

**After an outage.** Home Assistant ignores a change that comes out of "unavailable", which is what an entity shows while the status of the charge points cannot be reached. These triggers compare with the state before the outage instead: what began in the meantime still fires, and what was already there does not fire a second time; a favorite that comes back unchanged stays quiet.

| Condition | Passes while |
|---|---|
| **Favorite station is available** | a favorite charge point or site is available |
| **Favorite station is occupied** | a favorite charge point or site is occupied |

```yaml
triggers:
  - trigger: ich_tanke_strom.favorite_became_available
    target:
      entity_id: sensor.charging_station_favorite_gofast_luzern_7f3a
  - trigger: ich_tanke_strom.available_count_crossed_threshold
    target:
      entity_id: sensor.charging_stations_available_15km_7f3a
    options:
      threshold:
        type: below
        value:
          number: 3
conditions:
  - condition: ich_tanke_strom.is_favorite_available
    target:
      entity_id: sensor.charging_station_favorite_gofast_luzern_7f3a
```

**Tell me when a station with a free charge point nearby gets cheap** (numeric state trigger on the cheapest-station sensor of a radius overview; the attribute `station_name` names the site):

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.charging_stations_cheapest_15km_7f3a
    below: 0.45
```

## Bundled Lovelace card

The integration ships its own Lovelace card, `swiss-charging-stations-card`, showing colored per-connector status boxes — green for available, red for occupied, gray for out of service, blue while the site is closed (outside its opening hours), yellow when the operator reports no usable status — each box with the connector's plug type (abbreviated, e.g. "CCS" for CCS Combo 2), charging power, and status. Clicking a box opens the connector's more-info dialog.

The header shows the site name, its address, the weekly opening hours with consecutive days collapsed ("Mon–Fri 08:00–20:00 · Sat 07:30–18:00", or "Open 24 h"; omitted when the source has no schedule data), and the published price ("0.57 CHF/kWh"; omitted when the operator publishes none). Where the charge points of a site have different prices, typically AC and DC, every tile carries its own price per kWh and the header names the lowest ("from 0.38 CHF/kWh"); a "+" behind the price on a tile says that a time, session or parking fee comes on top. Up to three uniform badges stack vertically in the corner:

- **Availability** — "3/8 available" (green while at least one connector is free, red when all are taken), switching to "Closed" outside opening hours, "Closed today" on full-day closures, or "Out of service" when nothing at the site is in service.
- **Accessibility** (gray-blue) — the source's access declaration: "Publicly accessible", "Restricted access", or "Paid access" (localized). Also exposed as `accessibility` (raw) and `accessibility_text` attributes on the favorite status and site overview sensors.
- **Renewable energy** (dark green leaf) — shown when the operator declares green power; for a whole site only when no connector explicitly reports otherwise. Also exposed as a `renewable_energy` attribute on the favorite status sensor and per connector (`renewable`) in the site overview's `connectors` attribute.

Each badge can be hidden individually via the visual editor (`hidden_badges` in YAML).

Below the header the card draws one bar per hour of the last 24 hours, as high as the share of charge points that were free in that hour (red where none was), with the hours of the clock named below and the present on the right, so you see when the site is usually busy. A charge point that is occupied or out of service says since when ("for 25 min"); both come from Home Assistant's own history, so they survive a restart. A tap on the address opens the way there in a maps app.

| Option | Default | Effect |
|---|---|---|
| `plug_types` | all | Show only the charge points with one of these plugs. |
| `min_power` | all | Show only the charge points with at least this power in kW, e.g. `50` for fast chargers. |
| `distance_from` | none | A zone, a person or a device tracker (`zone.home`, your car): the straight-line distance from there is shown behind the address, in miles where Home Assistant uses them. |
| `map_provider` | `google` | What a tap on the address opens: `google`, `apple`, `waze`, or `none` for no link. |
| `trend` | `true` | `false` hides the bars; the card then reads no history, and "for 25 min" counts from the last change Home Assistant knows of. |
| `hidden_badges` | none | Badges to hide: `availability`, `accessibility`, `renewable`. |

All of them are in the visual editor. The filters only change what this card shows; the sensors keep covering the whole site.

It works for both favorite kinds: a whole site shows one box per connector; a single favorite station shows one box.

![Three favorite sites in Zurich shown with the bundled card: address, opening hours and price in the header, an availability badge, and one status box per connector with plug type and power](docs/card-example.png)

### Adding the card as a resource

The integration serves the card file, but registering it as a Lovelace resource is left to you — the resource list is part of your dashboard configuration, and an integration has no business writing into it. It is a one-time step:

**Settings → Dashboards → ⋮ (top right) → Resources → + Add resource**

| Field | Value |
|---|---|
| URL | `/ich_tanke_strom_files/swiss-charging-stations-card.js` |
| Resource type | JavaScript module |

Then reload the page (Ctrl/Cmd+Shift+R). The same file also contains the [dashboard strategy](https://github.com/prusuino/ha_swiss_charging_stations#dashboard), so this one resource covers both.

Afterwards the card appears in the card picker as **Swiss Charging Stations Card**, with a visual editor for all options:

```yaml
type: custom:swiss-charging-stations-card
entity: sensor.charging_station_favorite_location_<name>_<id>  # or a single favorite's status sensor
title: My charging site  # optional
plug_types:  # optional: show only these plug types (multi-select in the visual editor)
  - CCS Combo 2 Plug (Cable Attached)
hidden_badges:  # optional: hide individual header badges (availability / accessibility / renewable)
  - accessibility
```

With a `plug_types` filter, boxes of other plug types are hidden and the availability badge counts only the visible connectors (e.g. "1/2 available" for just the CCS chargers of a mixed site). The filter is purely visual — the favorite and its sensors keep covering the whole site.

## Dashboard

The integration ships a **dashboard strategy**: a recipe Home Assistant renders in the browser, rather than a dashboard written into your configuration. Nothing is stored, nothing is overwritten, and the result follows your setup — add a favorite and it appears on the next page load; delete one and it is gone, with no leftover card.

Requires the card [registered as a resource](https://github.com/prusuino/ha_swiss_charging_stations#adding-the-card-as-a-resource) (the strategy ships in the same file). Then:

1. **Settings → Dashboards → + Add dashboard → New dashboard from scratch**, give it a name.
2. Open it, then **✏️ (edit) → ⋮ → Raw configuration editor**.
3. Replace the entire content with:

```yaml
strategy:
  type: custom:swiss-charging-stations
views: []
```

4. Save.

You get:

- a **Map** view — every station in range on a full-screen map, each marker labeled with its live availability (only shown when a radius search is configured);
- a **Charging stations** view — the radius search with its filter controls first, then one section per favorite: the bundled card with its per-connector status boxes, plus that favorite's headline sensors as tiles.

![A map of the radius search around Zurich main station, as the strategy's map view draws it: one marker per charging site, labeled with live availability](docs/map-example.png)

The strategy also appears under **+ Add dashboard** as *Swiss Charging Stations*, which does the same thing without the raw editor.

Everything the strategy produces is a normal Home Assistant dashboard. If you would rather arrange things yourself, build your own dashboard with the bundled card and the entities above — the strategy is an offer, not a requirement.


### Adjusting the strategy

A strategy dashboard has no card editor — the layout is generated fresh on every load. You still have two ways to shape it without giving that up:

**Options.** Anything you add under `strategy:` is passed to the recipe:

```yaml
strategy:
  type: custom:swiss-charging-stations
  title: My title
  max_columns: 3
views: []
```

| Option | Effect |
|---|---|
| `title` | dashboard title |
| `max_columns` | column count of the generated section views |
| `map: false` | leave out the full-screen map view |

**One view inside your own dashboard.** Instead of a separate dashboard, let the strategy fill a single view of one you already have. Open your dashboard's raw configuration editor and add a view:

```yaml
views:
  - title: Home
    # ... your own cards ...
  - title: Swiss Charging Stations
    strategy:
      type: custom:swiss-charging-stations
```

That view is regenerated like the full dashboard is, so new config entries still appear by themselves, while every other view stays yours to edit. The same options work here too.

> **Take control** (⋮ menu) turns a strategy dashboard into a static one you can edit card by card — but it is one-way: the dashboard stops following your config entries from then on. Prefer the two approaches above.

## Language

Entity names, the device name, and the dropdown filter values adapt automatically to your Home Assistant language setting — German, English, French, and Italian are supported, with English as the fallback for any other language. Raw plug type / operator names from the source data are shown as-is (they are not translatable identifiers).

## Installation

### Home Assistant Marketplace (recommended)

1. Open **Settings → Marketplace** (Home Assistant 2026.11 or newer; on older versions open **HACS**), search for **"Swiss Charging Stations"** and download it — or use the button, which opens the integration directly in your Marketplace:

   [![Open in Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=prusuino&repository=ha_swiss_charging_stations&category=integration)

2. Restart Home Assistant.

The integration is listed in the Marketplace default catalog (formerly the HACS default store), so no custom repository is needed.

### Manual

1. Copy the `custom_components/ich_tanke_strom` folder into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

## Setup

1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for **"Swiss Charging Stations (ich-tanke-strom.ch)"**.
3. Choose a mode:
   - **Radius overview**: latitude/longitude default to your Home Assistant home location, set the radius (km). Done — add the integration again for a different location or radius. Adjust the filters afterwards via the `number`/`select` entities.
   - **Favorite station**: enter the station's EvseID directly (e.g. from a QR code on the charger, or looked up on ich-tanke-strom.ch) — the same field also accepts a whole-site ChargingStationId, creating a favorite site directly — or leave it empty and search near a location instead — optionally narrowed by minimum power and plug type — then pick one from the resulting list. The list also includes whole sites (marked with 📍 and their charge point count) alongside individual connectors — pick one of those instead to favorite the entire site. Add the integration again for another favorite.

4. Optional: register the [bundled card](https://github.com/prusuino/ha_swiss_charging_stations#adding-the-card-as-a-resource) as a resource and set up the [dashboard](https://github.com/prusuino/ha_swiss_charging_stations#dashboard). The integration works fully without it — this only saves you building the cards yourself.

**Changing an entry later.** Open the entry's menu (⋮) under **Settings → Devices & Services** and choose **Reconfigure**: a radius overview takes a new location or radius, a favorite runs the station search again so you can pick another charge point or site. The entry keeps its id and your options, and its entities keep their entity ids, names, settings and history, so dashboards and automations keep working. An entity id that shows the previous radius or the name of the previous favorite therefore stays as it is (rename it in the entity's settings if you like), while the device name follows the new radius or favorite. Only what the new selection no longer has is removed: the map markers of sites outside the new radius, and the sensors of charge points that do not belong to the newly chosen favorite site.

## Removal

1. **Settings → Devices & services → Swiss Charging Stations**, open the entry's menu (⋮) and choose **Delete**; repeat for every radius overview and favorite. The entities, their history, the map markers and the device go with the entry.
2. If you registered the bundled card as a dashboard resource, remove it under **Settings → Dashboards → Resources** and delete the dashboard built with it.
3. Remove the integration itself in the **Marketplace** (or HACS), then restart Home Assistant. With a manual installation, delete `custom_components/ich_tanke_strom` instead.

## Troubleshooting

- **The card is not in the card picker, or the strategy is not offered under + Add dashboard.** The card file is not registered as a dashboard resource, or the page was not reloaded since. See [Adding the card as a resource](https://github.com/prusuino/ha_swiss_charging_stations#adding-the-card-as-a-resource).
- **A card or template that names a `geo_location.…` entity finds nothing.** The entity ids of the map markers follow the language of the instance. Address the markers by their `source` attribute instead (see [Addressing the map markers](https://github.com/prusuino/ha_swiss_charging_stations#addressing-the-map-markers)).
- **Not every station in my radius has a marker.** The markers follow the filters, and at most the 500 nearest sites get one; the availability count covers the full filtered set (see [Radius overview](https://github.com/prusuino/ha_swiss_charging_stations#radius-overview)).
- **The price says "Not published" and the price per kWh is unknown.** The operator publishes no ad-hoc tariff; about a fifth of the charge points have one (see [Data source & license](https://github.com/prusuino/ha_swiss_charging_stations#data-source--license)).
- **The cheapest-station sensor is unknown.** No site within the radius that has a free charge point right now and passes the minimum-power, plug-type and operator filters publishes a price.
- **A sensor I expect is missing.** The sensors per plug type of a radius overview are chosen in the entry's **Configure** dialog (see [Radius overview](https://github.com/prusuino/ha_swiss_charging_stations#radius-overview)). The operator and EvseID sensors of the single connectors of a favorite site are created disabled; enable them on the device page (see [Favorite site](https://github.com/prusuino/ha_swiss_charging_stations#favorite-site)).
- **The integration's triggers or conditions are not in the automation editor.** The triggers need Home Assistant 2026.10 or newer, the conditions 2026.11 or newer (see [Triggers and conditions](https://github.com/prusuino/ha_swiss_charging_stations#triggers-and-conditions-in-the-automation-editor)).
- **Everything is "unavailable".** The data source cannot be reached; the sensors and map markers do not show stale data. They recover on their own, and after three failed refreshes in a row a notice appears under **Settings → Repairs** (see [Notes](https://github.com/prusuino/ha_swiss_charging_stations#notes)).
- **One favorite stays "unavailable" and a repair notice says it is no longer listed.** The charge point or site was removed or renumbered at the source. Pick another one with **Reconfigure** in the entry's menu (see [Setup](https://github.com/prusuino/ha_swiss_charging_stations#setup)), or delete the entry.
- **A favorite stays "unavailable" and a repair notice says it is not listed by the new platform.** The previous data sources deliver nothing at the moment, and the operator of this charge point or site is not connected to the new platform yet. Nothing needs to be changed: the favorite comes back on its own once it is listed. If its operator stays away, pick another one with **Reconfigure**.
- **Something else.** Switch on debug logging on the integration's page (**Enable debug logging**), reproduce the problem, switch it off again and attach the log and the entry's **Download diagnostics** file (coordinates are redacted, see [Notes](https://github.com/prusuino/ha_swiss_charging_stations#notes)) to an [issue](https://github.com/prusuino/ha_swiss_charging_stations/issues).

## Quality scale

The integration declares **Platinum** on the [Home Assistant integration quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/). Bronze: a config flow with tests, unique ids for every entity, brand images, installation and removal instructions, a connection check before an entry is created, no duplicate entries, runtime data on the config entry. Silver on top of it: the entities and map markers go unavailable and say so in the log while ich-tanke-strom.ch cannot be reached, entries unload cleanly, every setup and Configure parameter is documented, parallel updates are declared, and the tests cover more than 95 % of the code (the test workflow fails below that). Gold on top of that: a device per entry, a diagnostics download, repair notices, a Reconfigure flow, entity names and error messages from the translation files in German, English, French and Italian, the fixed entity icons in `icons.json` (the status sensors and map markers keep the icon that follows their status), the rarely needed per-connector details disabled by default, and documentation of the data updates, use cases, examples, known limitations and troubleshooting. Platinum on top of that: no Python dependencies and Home Assistant's own web session for every request, and the whole code is typed and checked by mypy in strict mode on every push. The tier is self-assessed, as it is for every custom integration; the per-rule status is in `custom_components/ich_tanke_strom/quality_scale.yaml`.

## Notes

- **Repairs.** When the ich-tanke-strom.ch service has not answered for three refreshes in a row, or when a favorite charge point or site is no longer in its data or not listed by the new platform yet, a notice appears under **Settings → Repairs** that says what happened and what to do; it disappears on its own once the data is back.
- Only relevant for locations in or near Switzerland.
- Data quality/freshness varies by charging network operator — some feeds update within minutes, others less frequently. This reflects the operators' own reporting, not a limitation of this integration.
- This integration is unofficial and not affiliated with, endorsed by, or supported by the BFE, EnergieSchweiz, swisstopo, or ich-tanke-strom.ch. It only reads their published Open Data.
- If the source API is unreachable, the sensors and map markers become unavailable instead of showing stale data.
- **Download diagnostics** (entry menu under **Settings → Devices & services**) gives the entry's configuration, what the integration last fetched and the current state of its entities, with coordinates, distances, station names and addresses, credentials and the entry's title and unique id redacted. Entity ids and entity names stay readable and can contain a place or stop name, so look through the file before attaching it to a public issue.

## Data source & license

This integration reads live data from the official ich-tanke-strom.ch WFS API. Should that server fail, it reads the same data from the two OICP files the Swiss Federal Office of Energy publishes on data.geo.admin.ch (`…/data/oicp/…` for the charge points, `…/status/oicp/…` for their status, regenerated about every minute) and tries the server again every 30 minutes; the log says when this happens, and the diagnostics show the source in use. Only the payment options are missing in the files. For the charge points the office's new API (OCPI 2.3) already knows — operators are being connected one by one — the live status is taken from that API, and charge points only it lists are added; the rest keeps coming from the sources above. Since 18 December 2026 neither the server nor the files deliver charge points: the integration then runs on the new API alone, which listed about 10,000 charge points at the move and about 18,600 at the end of December 2026 (about 19,000 before), finds favorites there by their EvseIDs, and tries the previous sources again every 30 minutes. Citing the source is required whenever this data is displayed — see [NOTICE.md](https://github.com/prusuino/ha_swiss_charging_stations/blob/main/NOTICE.md) for details. Every entity sets Home Assistant's `attribution` attribute accordingly.

Charging prices come from the same registry: the tariffs the operators deliver to it, read from its API at most every 6 hours. Only tariffs an operator marks as ad-hoc (direct payment) are shown — the prices ich-tanke-strom.ch itself displays; contract and roaming tariffs are left out. The tariffs are billing data, so the integration turns them into what a driver pays: amounts delivered net are shown including VAT, a time fee priced per hour is shown per minute together with the time from which it is charged, and of a tariff that changes over the day the price valid right now is shown. A site shows the lowest price per kWh among its charge points; the `connectors` attribute of the site sensor carries the price of each charge point. A parking fee, charged while the car is plugged in without charging, is shown per minute as well and marked as such ("+ parking 0.10 CHF/Min (> 30 min)"). About a fifth of the charge points carry an ad-hoc tariff. A price fetch failure never affects the availability data.

## Disclaimer

This integration is provided **as-is, without any warranty**. Data is retrieved from a third-party published source and may be inaccurate, delayed, incomplete, or unavailable. Do not rely on it as your sole source for trip planning or safety-critical decisions — always verify availability directly at the charging station or via the operator's own app before relying on it. The author(s) accept **no responsibility or liability** for any damage, financial loss, incorrect readings, or other issues arising from using this integration, whether it stops working, behaves unexpectedly, or never worked correctly for your setup in the first place.

## License

Source code: MIT — see [LICENSE](https://github.com/prusuino/ha_swiss_charging_stations/blob/main/LICENSE). Charging station data: see [NOTICE.md](https://github.com/prusuino/ha_swiss_charging_stations/blob/main/NOTICE.md) for the required attribution.

## Related integrations

More Home Assistant integrations from the same author:

- [Swiss Waters](https://github.com/prusuino/ha_swiss_waters) — live water temperature, water level, discharge and flood danger levels of Swiss rivers and lakes
- [Austrian Charging Stations](https://github.com/prusuino/ha_austrian_charging_stations) — real-time availability of public EV charging stations in Austria
- [Swiss Transport](https://github.com/prusuino/ha_swiss_transport) — live public-transport departure boards and saved connections
- [Swiss Parking](https://github.com/prusuino/ha_swiss_parking) — live free parking spaces in Swiss cities
- [Swiss Electricity Price](https://github.com/prusuino/ha_swiss_electricity_price) — electricity tariffs of any Swiss grid operator (ElCom)
- [Swiss Solar Reference Price](https://github.com/prusuino/ha_swiss_solar_reference_price) — the Swiss solar reference market price (SFOE)
- [Swiss Earthquakes](https://github.com/prusuino/ha_swiss_earthquakes) — recent Swiss earthquakes on the built-in map
- [Swiss Public Alerts](https://github.com/prusuino/ha_swiss_public_alerts) — official Swiss public alerts (Alertswiss) with home-location matching
- [Swiss Avalanche Bulletin](https://github.com/prusuino/ha_swiss_avalanche_bulletin) — the official SLF avalanche bulletin for your location
- [Innoxel Master 3](https://github.com/prusuino/ha_innoxel_master3) — local control of the Innoxel Master 3 home-automation system
- [Swiss Hail Protection](https://github.com/prusuino/ha_swiss_hail_protection) — Swiss hail warnings for your blinds: the official VKF hail-protection signal or the MeteoSwiss hail radar around your location
- [Swiss Lottery](https://github.com/prusuino/ha_swiss_lottery) — the latest Swiss Lotto, EuroMillions and EuroDreams draws from Swisslos, your tickets checked against every draw, with a dashboard card
- [Swiss Meteo](https://github.com/prusuino/ha_swiss_meteo) — MeteoSwiss open data: local forecast, live station values, official warnings, pollen, station history and dashboard cards
- [Swiss Solar Forecast](https://github.com/prusuino/ha_swiss_solar_forecast) — PV production forecast from the MeteoSwiss local forecast and the Sonnendach solar cadastre
- [Marstek Venus Surplus Control](https://github.com/prusuino/ha_venus_surplus_control) — runs a Marstek Venus battery from PV surplus, also next to an inverter battery
- [Swiss Shared Mobility](https://github.com/prusuino/ha_swiss_shared_mobility) — shared bikes, e-scooters and cars available near you in Switzerland
- [RD30 Digital Interface](https://github.com/prusuino/ha_rd30) — 30 contact inputs of an AK MODUL-BUS RD30 over a serial device server
- [Swiss Webcams](https://github.com/prusuino/ha_swiss_webcams) — the weather cameras of MeteoSwiss and any webcam of your own, with a card for panoramas

## Support

If this integration is useful to you, you can support its development:

<a href="https://www.buymeacoffee.com/prusuino"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" height="41"></a>
