# Changelog

## 1.22.3 — 2027-01-01

- **Reconfigure keeps the entities.** Changing the radius, the place or the favourite of an entry removed all its entities and created them anew. They now stay, with their entity ids, names, settings and history, so dashboards and automations go on working; an entity id that shows the old radius or the old name stays as it is, and the name of the device follows the change. Only the map markers of sites outside the new radius and the sensors of charge points the new site does not have are removed.

## 1.22.2 — 2027-01-01

- **Fixed: map markers of sites that are gone stayed for ever.** A site that left the radius, or changed its id with the new data source, stayed in Home Assistant as an unavailable entity. Such markers are now removed at the start. A site that is only hidden by a filter keeps its marker.
- **Fixed: *closed* for a site that is out of service.** A site with all charge points out of service was shown as closed whenever its opening hours were unknown. *Closed* now only comes from opening hours that are known and say so; otherwise the site is *out of service*.
- Fixed: the triggers and conditions for favourites also took the sensors of the single charge points, so one change could fire twice and *all are available* on a device could never be true.

## 1.22.1 — 2026-12-30

- **Fixed: a dashboard with the card could jump back to the top while scrolling.** Every state change of any entity rebuilt the card, and for a moment it had no height. The card now stays in place, and its content is written only when it changes.

## 1.22.0 — 2026-12-27

- **New: ask your voice assistant for a free charger.** "Where is a fast charger free in Olten?", "What is the cheapest place to charge near Chur?" If your assistant uses a language model with access to Assist, it can now search the charging stations of any place in Switzerland by power, plug, price and distance. The place is found by the addresses of the sites, no other service is asked. Nothing to set up; it needs Home Assistant 2026.10 or newer. The name of your own area is only told where you have exposed one of its sensors.

## 1.21.3 — 2026-12-24

- **Quality scale: Platinum.** The whole code is typed and checked by mypy in strict mode on every push (the last open rule, `strict-typing`). Nothing changes in what the integration does: entities, ids, attributes and settings are as before.

## 1.21.2 — 2026-12-22

- **Fixed: all sensors could go unavailable for about 25 minutes after a single failed request** to ich-tanke-strom.ch. The request is now repeated after a minute, and the status read before stays in use meanwhile.
- **Fixed: a newly listed charge point showed "Unknown"** until its status next changed. It now gets its status right away.
- **Fixed: a favorite was reported as "no longer listed"** while ich-tanke-strom.ch was merely unreachable.
- **Fixed: prices said "Not published" for six hours** after one failed read. They are read again after 15 minutes.
- **Fixed: opening hours past midnight.** Such a site was shown as open or closed on the wrong night, and hours ending at 00:00 counted as closed.
- **Fixed: two charge points of a site could have the same number.** When a site grew, a new charge point could get the number of another one, and the card showed the wrong "occupied for". Every charge point now keeps a number of its own; entity ids do not change.
- Fixed: deselecting a plug type whose sensor was disabled left the sensor behind.
- The diagnostics download no longer contains addresses and station names.

## 1.21.1 — 2026-12-21

- **Fixed in the card: "for 25 min" at a site whose sensors are named differently.** The card looked for the status sensor of each charge point under the site sensor's own entity ID. At a favourite site from before the per-entry tag, or one whose entities were renamed, it found none, or a leftover without a state, and then counted from the last restart. The sensors are now found through the site's device, whatever their entity IDs begin with.

## 1.21.0 — 2026-12-21

- **New in the card: when a site is busy, and for how long a charge point has been taken.** One bar per hour of the last 24 hours shows the share of free charge points, and a charge point that is occupied or out of service says since when ("for 25 min"). Both are read from Home Assistant's history, so they survive a restart. `trend: false` turns the bars off.
- **New in the card: the way there, the distance, and a filter by power.** A tap on the address opens Google Maps, Apple Maps or Waze (`map_provider`). `distance_from` names a zone, a person or a device tracker, and the straight-line distance from there is shown behind the address. `min_power` shows only the charge points with at least that many kW. All of it is in the visual editor, and a card you already have looks as before, plus the bars and the link.
- **New: the raw status as an attribute of every charge point status sensor.** The state of `…_connector_<n>_status` is a text in the language of your Home Assistant ("Frei", "Occupied", "Hors service"). The sensor now also has the attribute `status_raw` with the value as the data source gives it (`Available`, `Occupied`, `OutOfService`, `Unknown`), the same as on the favourite station sensor and in the site's `connectors` list. An automation or a card can test it in every language. The state itself is unchanged. Thanks to @timmaurice for the suggestion ([#4](https://github.com/prusuino/ha_swiss_charging_stations/issues/4)).

## 1.20.1 — 2026-12-18

- **The cheapest station is one you can use right now.** Since prices belong to charge points, the cheapest-station sensor could name the price of a charge point that is in use, as long as another one at the site was free. It now takes the lowest price among the free charge points of each site.
- A favorite site the new API delivers in several parts shows the lowest price per kWh among them, as the other sites do, not the first one found.
- Card: a tile marks a price that has more parts (a time, session or parking fee) with a "+", the full price is in the header; the word for the parking fee follows the language there ("Parken", "stationnement", "sosta").

## 1.20.0 — 2026-12-18

- **A price on every tile.** The charge points of a site often have different prices, typically AC and DC. Where they differ, the bundled card now shows the price per kWh on each tile and the header names the lowest ("from 0.38 CHF/kWh"). The `connectors` attribute of the site sensor carries the `price` of each charge point.
- **Parking fees are shown.** Some operators charge a fee while the car is plugged in without charging. It is now part of the price text, per minute and marked as such ("0.60 CHF/kWh + parking 0.08 CHF/Min (> 30 min)"), and the price-per-kWh sensors carry it as the attributes `parking_per_minute` and `parking_after_minutes`.

## 1.19.0 — 2026-12-18

- **Prices are back.** With the platform switch of ich-tanke-strom.ch the price file the integration read lost its prices, so every price sensor and the cheapest-station sensor had no value. The prices now come from the ad-hoc tariffs the operators deliver to the registry's new API. Only tariffs marked as ad-hoc (direct payment) are taken, the ones ich-tanke-strom.ch itself shows; about a fifth of the charge points have one.
- **Prices as a driver pays them.** The tariffs are billing data: amounts delivered net are shown including VAT, a time fee priced per hour is shown per minute with the time from which it is charged ("0.69 CHF/kWh + 0.50 CHF/Min (> 1h)"), and of a tariff that changes over the day the price valid right now is shown. Parking fees for a car that is no longer charging are not part of the price.
- Prices belong to charge points and can differ within a site (AC and DC): a site shows the lowest price per kWh among its charge points.
- The `attribution` of the price sensors names the new source; the diagnostics show how many ad-hoc tariffs were read (`price_tariffs`).
- The known limitation of 1.18.2 is resolved with this.

## 1.18.2 — 2026-12-18

On 18 December 2026 the previous platform behind ich-tanke-strom.ch stopped delivering: the GeoServer's name no longer resolves, and the two OICP files on data.geo.admin.ch are published without a single charge point. Only the new API of the Swiss Federal Office of Energy is left, which lists about 10,000 of the former 19,000 charge points so far. This release makes the integration run on that API alone ([#2](https://github.com/prusuino/ha_swiss_charging_stations/issues/2)).

- **Favorites stay.** Since the switch every favorite was reported as "no longer listed" and became unavailable. A favorite charge point is now found on the new API by its EvseID, also where the API lists the hardware under another id. A favorite site is found by the charge points it had, which Home Assistant still knows from their sensors; entity ids and history are kept. A favorite the new API does not list (yet) gets a notice of its own that says so, instead of "no longer listed".
- **Far fewer charge points with an unknown status.** The first status read of the new API stopped at 5,000 records, the limit of one answer, and missed about a quarter of the charge points. It is now continued until every status is read: measured on the day of the switch, 9,681 of 10,204 charge points have a live status.
- **Unknown is no longer shown as occupied.** A map marker of a site where no charge point reports a status says "Unknown" instead of "0/14 available". New attributes count the charge points without a status: `count_unknown` on map markers and favorite sites, `unknown_after_filter` on the radius sensor.
- An OICP file without charge points counts as not read, the files are then left alone for 30 minutes like the GeoServer, and a status that could not be renewed for 15 minutes is no longer shown. Should the previous sources return, they are used again without a restart.
- Names and addresses from the new API are shown without the tabs and trailing blanks some operators deliver.
- README: the number of charge points, the troubleshooting chapter and the notes follow the new platform.
- **Known limitation: prices.** The price file on data.geo.admin.ch changed its format with the switch, so price sensors and the cheapest-station sensor have no value in this version (resolved in 1.19.0).

## 1.18.1 — 2026-12-15

- **README rewritten.** Short highlights at the top, the features as chapters of their own before the installation, then automations and troubleshooting. All links are full links, so they also work where the README is shown outside GitHub.
- New screenshots.
- Nothing changes in how the integration works.

## 1.18.0 — 2026-12-01

- **Quality scale: Gold.** The integration now meets the Gold rules of the Home Assistant integration quality scale (before: Silver). The names of all sensors, the number, the selects and the map markers moved from the integration's own code to Home Assistant's translation files, the icons that never change moved to `icons.json`, the messages of a failed update (ich-tanke-strom.ch unreachable, a favorite charge point or site no longer listed) are translated into German, English, French and Italian, and the tests check that every entity kept its entity id, unique id and name in all four languages.
- **What you notice: next to nothing on an existing installation.** Names keep starting with the device name and read as before (*Charging Site Mitte Charge Point 2 Status*, *Charging Site Mitte Available Charge Points CCS Combo 2*); entity ids, values and history are unchanged, and a name you set yourself is kept. One attribute is gone: the entities whose icon never changes (the counts, prices, power, plug type, operator and EvseID sensors, the minimum-power number and the three filter selects) no longer carry an `icon` state attribute, because Home Assistant now takes their icon from `icons.json` — they look the same everywhere, but a template that read `state_attr(…, 'icon')` of one of them gets nothing. The status sensors and the map markers keep the attribute, their icon still follows the status. On a **new** installation the two per-connector detail sensors of a favorite site, *Charge Point n Operator* and *Charge Point n Station ID*, start disabled: the site's summary sensor already carries the operator and every EvseID. Enable them on the device page if you want them; sensors you already have stay enabled.

## 1.17.1 — 2026-11-30

- **The card updates itself.** The card file is now served so that the browser asks Home Assistant on every page load whether it has changed, and gets a short "not modified" until an update of the integration brings a new one. Until now the browser decided by itself how long to keep its copy and could show an old card for hours or days after an update. The resource URL needs no `?v=…`; existing resource entries keep working.

## 1.17.0 — 2026-11-29

- **Quality scale Silver.** The test suite now covers the whole integration (complete entries from setup to unload for a radius overview, a favorite charge point and a favorite site; the live filters, the map markers and their migration, the per-plug sensors, every path of the setup and reconfigure dialogs, the price cache, the diagnostics download and the conditions): 98 % of statements and branches, and the test workflow fails below 95 %. The entities declare `has_entity_name` and `PARALLEL_UPDATES`; the manifest declares the **silver** tier. Entity ids stay as they are. Entity names stay as they are on Home Assistant 2026.10 and newer; on an older version the device name is now put in front of the name of the sensors, the number and the selects. Map markers keep their name on every version.

## 1.16.0 — 2026-11-29

- **Cheapest available charging station.** Every radius entry has a new sensor with the lowest published price per kWh among the sites that have a free charge point right now. It follows the minimum-power, plug-type and operator filters; its attributes name the site (name, operator, address, price text, free charge points, distance) and list the five cheapest sites. Only the energy price is compared: a time fee or a fee per session stays visible in the price text.
- **Price per kWh as a number.** Every favorite station and favorite site has a second price sensor in CHF/kWh, read from the published price text, so the price can be graphed, compared and used in automations. The time fee, from when it applies and the fee per session are attributes. The existing price sensor with the full text stays as it is.
- No additional requests: both use the price data the integration already loads.

## 1.15.2 — 2026-11-24

- **Diagnostics without distances.** The diagnostics download no longer contains distances: the state of the map markers (their distance from the home zone), distance sensors and every distance field are redacted, like the coordinates already were. The points they lead to are public, so a handful of distances was enough to work out where they were measured from. If you posted a diagnostics file publicly, consider removing it.

## 1.15.1 — 2026-11-23

- **Fixed: a favorite that changed during an outage did not fire the triggers.** While the status cannot be read the favorite's sensors are unavailable, and Home Assistant ignores every change out of "unavailable". A charge point that was occupied before the outage and available after it did not fire *Favorite became available* (and the other way round for *occupied*). Both triggers now compare with the status before the outage; a favorite that comes back unchanged does not fire.
- Tests for the triggers with real automations.

## 1.15.0 — 2026-11-22

- **Live status from the new ich-tanke-strom.ch API where it has it.** The Swiss Federal Office of Energy connects the operators to its new platform (OCPI 2.3) one by one; in November 2026 it knows about a third of the charge points. For those the integration now takes the live status from the new API — in a comparison it agreed with the previous source for 99.8 % of the charge points and carried recent changes earlier — and it adds charge points only the new API lists. Everything else comes from the previous source as before, so nothing disappears, and the share taken from the new API grows by itself as operators are connected. Entity ids, favourites and sites stay as they are. A charge point is not added when the previous source already has one at the same spot or one with the same plug within 150 m, because operators list re-branded sites under new ids. Prices still come from the price atlas: the tariffs of the new API are net of VAT, mostly carry no tariff type and often differ from the published ad-hoc price. If the new API cannot be read, the status of the previous source is shown.
- **Keeps working when the ich-tanke-strom.ch server goes away.** The Swiss Federal Office of Energy is moving ich-tanke-strom.ch to a new platform (OCPI 2.3) from December 2026; the GeoServer this integration reads is no longer mentioned in its documentation, and the new API covers only about a third of the charge points so far. When the GeoServer fails, the integration now reads the same data from the OICP files the office publishes on data.geo.admin.ch over HTTPS — every charge point and its status, regenerated about every minute — and filters them locally. The GeoServer is tried again every 30 minutes and used as soon as it answers. Compared live for five Swiss cities (5,300 charge points), both sources give the same charge points and, apart from changes between the two reads, the same status. Only the payment options are missing in the files.
- **Diagnostics** show which source is in use (`wfs` or `oicp_files`) and how many charge points the new API lists and supplies a live status for.

## 1.14.4 — 2026-11-19

- The Home Assistant Marketplace lists the integration under *Energy → EV charging* and *Vehicles & transport → Cars & EVs*. The repository is marked as made for Switzerland. Nothing changes in how the integration works.

## 1.14.3 — 2026-11-10

- **New icon and logo.** The integration has a new icon and a new logo, now with a variant for the dark theme. They appear under Settings → Devices & services and in the Marketplace. The README gained a header image.

## 1.14.2 — 2026-11-09

- **Card hardening.** The escaping helper also escapes quotes and the status lookups match own table keys only; attribute values are never trusted. Follow-up to the HACS review of Swiss Lottery by @frenck.

## 1.14.1 — 2026-11-09

- **Version on the service card.** The integration's version now appears on its service card under Settings → Devices & services, where the entities are listed.

## 1.14.0 — 2026-11-09

- **Quality scale Bronze.** The integration keeps its coordinator in the config entry's runtime data, the README gained removal instructions and a quality-scale section, and the manifest declares the **bronze** tier. A test suite (station parsing, site grouping and merging, opening hours and site status, filters, published prices, config flow with radius, favorite by EvseID, nearby pick, duplicate, unreachable service and reconfigure) runs on every push. No change to entities or configuration.

## 1.13.0 — 2026-11-08

- **New: repair notices.** A notice under **Settings → Repairs** when the ich-tanke-strom.ch service has not answered for three refreshes in a row (it clears itself with the next successful refresh), and when a favorite charge point or site is no longer in its data, with a pointer to *Reconfigure*. In all four languages.
- **New: reconfigure an entry in place.** The entry's menu under **Settings → Devices & services** now offers *Reconfigure*, which runs the same steps as the setup: a new location or radius for an overview, another charge point or site for a favorite. The entry keeps its id and the user's options; entities of a selection that stays keep their ids and history, entities of one that is replaced are recreated. A change that would duplicate another entry is refused.
- **New: triggers and conditions in the automation editor** (Home Assistant 2026.10 / 2026.11 or newer). Triggers: *Favorite station became available*, *Favorite station became occupied* (both on the derived status of a favorite charge point or site, which also respects opening hours) and *Available count crossed a threshold* (radius overviews, plug-type sensors and favorite sites). Conditions: *Favorite station is available* and *Favorite station is occupied*. In all four languages; on older versions the entries are simply not offered.
- **New: a blueprint, *notify when a favorite station becomes available*.** One-click import from the README: picks your favorite stations and your phone, and sends name, street and city once when a favorite becomes available again; an action field takes your own steps with the text as `{{ message }}`.

## 1.12.1 — 2026-11-06

- **Fixed: the diagnostics download could contain private values.** The entry's unique id went out unredacted: depending on the integration it holds the coordinates of the entry or, for a VKF entry of Swiss Hail Protection, the device serial. The text of the last error could also repeat a request URL. The unique id, the entry title and the entry's name and location fields are now redacted, and only the type of the last error is reported. If you have shared a diagnostics file from the previous version, consider it exposed.

## 1.12.0 — 2026-11-06

- **New: diagnostics download.** The entry menu under **Settings → Devices & services** offers *Download diagnostics*: the entry's configuration, what was last fetched and the current state of its entities, with coordinates, credentials and other personal values redacted and long lists cut. Attach it to an issue report.

## 1.11.1 — 2026-11-05

- **Maintenance release for the Home Assistant Marketplace.** Home Assistant 2026.11 replaces HACS with the built-in Marketplace (Settings → Marketplace); the README now describes installation and updates through it. The release ships the integration as a zip asset, which the Marketplace (and HACS) download in one piece.
- Internal: `DeviceInfo` is imported from the device registry helper and config-flow results are typed as `ConfigFlowResult`, following current Home Assistant conventions. No behaviour changes.
- No functional changes. Existing entities, their ids and your configuration are unchanged.

## 1.11.0 — 2026-08-29

- **Changed: suggested entity ids now carry a short tag of the config entry**, so the entities of two entries can no longer end up with the same suggested id. Version 1.10 put the radius into the ids of a radius entry's filter entities, matching the availability sensor, which keeps a 10 km and a 15 km entry apart — but the flow allows two entries at different locations with the same radius, and two favorite sites may share a name, and in both cases the entities suggested identical ids again (`select.charging_stations_status_15km` twice), which Home Assistant resolves by appending `_2` to whichever entry loads second; an automation copied between them silently targets the wrong one. Every suggested id now has the last four characters of the entry's id, lower-cased, after its radius or name: `sensor.charging_stations_available_15km_7f3a`, `select.charging_stations_status_15km_7f3a`, `sensor.charging_station_favorite_migros_aarau_7f3a_power_kw`, `sensor.charging_station_favorite_location_migros_aarau_7f3a_connector_1_status`. The tag stays fixed for the life of the entry; the README entity tables show the pattern. A suggested id only applies when an entity is first created, so **the entities of existing entries keep the ids they have**, unique ids are unchanged, and there is nothing to do on upgrade.
- Documented in the code: when a site leaves the radius (or a favorite site's connector disappears from the source), its map marker or sensors are removed from the state machine but their registry rows are kept on purpose — the site usually comes back on a later refresh or filter change and gets its entity id, history, and whatever you changed on it (name, area, visibility) back. Only the per-plug-type sensors of a radius entry drop their registry row, because there the plug type was deselected deliberately in the Configure dialog. No change in behavior.

## 1.10.0 — 2026-08-29

- **Fixed: the map markers of two overlapping radius entries no longer collide.** A marker's unique id was the site's id alone, so when a second radius entry covered some of the same sites (a home and a work radius that overlap, say), Home Assistant rejected that entry's markers for the shared sites as duplicates — they were silently missing from its map, with nothing but a log line. The unique id now includes the config entry. **Existing markers are migrated automatically on the first start**: each radius entry's registry entries are moved to the new unique id in place, so entity ids, history, and anything you changed on a marker (name, visibility, area) are kept. Nothing to do on your side.
- **Fixed: map markers go unavailable while the data source is unreachable**, as the sensors already did. Until now a marker kept showing its last known label ("6/7 available") indefinitely, however stale the data behind it was.
- **Changed: the filter entities' suggested entity ids now carry the radius**, matching the availability sensor: `number.charging_stations_min_power_kw_15km`, `select.charging_stations_plug_type_15km`, `select.charging_stations_status_15km` and `select.charging_stations_operator_15km` for a 15 km entry. The previous fixed ids were shared by every radius entry, which Home Assistant resolved by appending `_2` to the second — an automation copied from one entry silently targeted the other. A suggested id only applies when an entity is first created, so **the entities of existing entries keep the ids they have**; only newly added radius entries get the new form.
- **New: strategy options.** Keys under `strategy:` are now honoured — `map: false`, `title`, `max_columns`. Unknown keys are ignored, so a typo cannot break the dashboard.
- **New: view strategy.** Next to the dashboard strategy the card file now also registers `ll-strategy-view-...`, so a single view of your own dashboard can be filled by the strategy (`views: - strategy: {type: custom:...}`) while every other view stays hand-editable. Until now the only way to change anything was *Take control*, which permanently stops the dashboard from following your config entries.
- Documented: a map marker's entity id follows its localized name (`geo_location.ladestation_…` on a German instance, `geo_location.charging_station_…` on an English one), so it differs between installations. The README now shows how to address markers independently of the language — the map card's `geo_location_sources` and the `source` attribute in templates.
- README: the installation instructions now describe the HACS default listing, with a My Home Assistant button that opens the integration directly in HACS.
- Changed: the minimum Home Assistant version is now **2025.4.0**. The strategy labels each map marker with its live availability (`label_mode: attribute` on the map card's geo-location sources), and that option only exists in the map card since 2025.4; on an older release the markers render without labels. The integration itself still runs on 2024.12, the floor states what the generated dashboard needs.

## 1.9.0 — 2026-08-29

- **Changed: the integration no longer creates a dashboard or writes cards into your Lovelace configuration.** It previously created a "Charging Stations" dashboard on first setup, kept an entities card per favorite in sync with it, and registered its own Lovelace resource. Dashboards, cards and resources are the user's configuration, and an integration should not be writing into them — so all of that is gone. The old code also **deleted foreign resource entries** that pointed at the previous card filename; that is gone too, so no resource entry of yours is touched any more.
- **New: a dashboard strategy** as the replacement. A strategy is a recipe Home Assistant renders in the browser: it stores nothing, overwrites nothing, and reflects your current setup on every page load — add a favorite and its section appears, delete one and it is gone, with no stale card left behind. It ships inside the card file, so no extra resource is needed. Setup is in the README; in short, a new dashboard with:

  ```yaml
  strategy:
    type: custom:swiss-charging-stations
  views: []
  ```

  It renders a full-screen map of the stations in range (markers labeled with live availability), then the radius search with its filter entities, then one section per favorite with the bundled card and that favorite's headline sensors.
- **Upgrading:** nothing breaks and nothing is removed from your configuration. The dashboard and cards created by earlier versions stay exactly as they are — they are now plain dashboards of yours, to keep, edit or delete as you like, and no longer touched or re-synced on restart. The card resource registered by earlier versions also stays and keeps working, so the card continues to render; you only need the manual resource step (see README) for a fresh installation. The strategy is entirely optional.
- **Fixed: map markers you made visible by hand are no longer hidden again on every restart.** The old code re-applied its "hidden" flag to any entity that had none — which is exactly what unhiding one leaves behind, so the choice never survived a restart. New markers are still hidden by default so they do not flood Home Assistant's auto-generated overview map; existing ones are left alone.
- Changed: the minimum Home Assistant version is now **2024.12.0** (previously 2024.1.0), matching the APIs actually in use.
- Added: `translations/en.json`, so the config and options dialogs show proper English text instead of raw translation keys.
- Documented: the ich-tanke-strom.ch GeoServer endpoint is plain HTTP because the operator offers no TLS listener on any port. The data is public and read-only, and the requests carry no credentials — see the note in `const.py`.

## 1.8.0 — 2026-07-20

- New: **charging prices**. For operators that publish their ad-hoc (direct payment) price to the Swiss eMobility price atlas — about a quarter of all Swiss sites, including Swisscharge, MOVE, Energie 360°, IWB, AVIA VOLT, GOFAST, M-Charge, PLUG'N ROLL, ewz, Electra, and Fastned — the integration now shows it:
  - a **Price sensor** per favorite (single charge point and whole site), e.g. "0.57 CHF/kWh"; the source's free-text is kept as-is since some operators add time components ("+ 0.25 CHF/Min (> 1h)"). Sites without a published price show a localized "Not published". The raw value (or `None`) is available as a `price` attribute for automations.
  - a price line on the **bundled card** header, below the address and opening hours (only when a price is published).
  - a price row on the **auto-generated dashboard cards**.
  - the price after the distance in the **favorite picker** labels ("📍 Migros Möhlin (4 charge points) · 1.2 km · 0.45 CHF/kWh").
  - a `price` attribute on the radius map markers.
- Prices come from the "Ladepreiskarte Swiss eMobility" open dataset (price atlas by chargeprice.app), republished by the SFOE on data.geo.admin.ch — the same values ich-tanke-strom.ch and map.geo.admin.ch display. They are fetched at most every 6 hours by one shared cache; a price fetch failure never affects the availability data.

## 1.7.5 — 2026-07-19

- New: the card's header badges now stack vertically at a uniform size: availability, accessibility, renewable energy. A new **hide badges** multi-select in the visual editor (`hidden_badges` in YAML) hides individual ones.
- New: the source's **Accessibility** declaration is read and shown as a badge — "Publicly accessible" (neutral), "Restricted access" (amber), "Paid access" (gray-blue), localized; also exposed as `accessibility` (raw) and `accessibility_text` attributes on the favorite status and site overview sensors.
- New: the source's **RenewableEnergy** declaration is now read and exposed — as a `renewable_energy` attribute on the favorite status sensor, per connector in the site overview's `connectors` attribute (`renewable`), and as a dark-green leaf badge in the bundled card's header next to the availability badge (for a whole site only when no connector explicitly reports otherwise).

## 1.7.1 — 2026-07-19

- Changed: the auto-created dashboard is now titled **"Ladestationen CH"** / "Charging Stations CH" (localized) instead of the unsuffixed name, so it stays distinguishable next to sibling integrations for other countries. Existing installations are migrated automatically on the next restart — but only if the dashboard still carries the exact old default title; a title you customized yourself is never touched.

## 1.7.0 — 2026-07-19

- New: **per-plug-type availability sensors for favorite sites** — every plug type present at a site automatically gets its own sensor counting the currently available charge points of that type (e.g. `sensor.charging_station_favorite_location_<name>_available_ccs2` / `..._available_chademo`), matching the bundled card's visible-plug-types filter. The auto-generated dashboard card lists them as rows below the overall count — also for single-type sites, where naming the plug type makes the card easier to read. The site overview sensor additionally exposes the counts as an `available_by_plug_type` dictionary attribute.
- New: **per-plug-type availability sensors** for radius entries — the integration now has a Configure dialog (it previously had none) with a multi-select of plug types, and each selected type gets its own sensor counting the available charge points of that type within the radius (e.g. `sensor.charging_stations_available_15km_ccs2`). These sensors respect the minimum-power and operator filters but deliberately ignore the live plug-type and status filters, so filtering the map to Type 2 no longer makes your "free CCS" count drop to 0. Selecting/deselecting types adds/removes the sensors live, no restart needed.
- New: the radius availability sensor has an `available_by_plug_type` attribute — the same per-type counts as a dictionary, for templates without a dedicated sensor.

## 1.6.5 — 2026-07-19

- Fixed: the card's tile order now matches the "Charge Point 1/2/3" sections of the entities card — the tiles followed the API's response order while the sections are numbered by sorted charge-point ID, so tile #1 could describe a different connector than "Charge Point 1" right below it.
- Fixed: customizations made on an auto-generated favorite card (e.g. the new plug-type filter, or a changed title) no longer get wiped by the restart sync — the sync now only refreshes what the integration manages (the entity lists), keeping your edits on the graphic card.
- Fixed: deleting a favorite could leave its auto-generated dashboard card behind when Lovelace wasn't ready at that exact moment (e.g. right after a restart) — the one-shot cleanup silently no-oped. A sweep on every start now removes leftover cards whose favorite no longer exists.
- Fixed: the auto-generated favorite cards now support Home Assistant's **visual editor** — the internal marker key that identified each card for syncing/removal made the editor refuse the card ("visual editor not supported"). Cards are now identified through the integration's persistent store instead, keeping the card config clean; existing cards are migrated automatically on the next restart.
- New: the bundled card has an optional **visible plug types** filter (multi-select in the visual editor, `plug_types` in YAML) — tiles of other plug types are hidden and the availability badge counts only the visible connectors (e.g. "1/2 available" for just the CCS chargers of a 3-connector site). Purely visual: the favorite, its sensors, and the dashboard entities card keep covering the whole site. The editor offers the plug types actually present at the selected site; tiles keep their original numbering so they still match the per-connector sensors; a filter matching nothing falls back to showing everything.

## 1.6.4 — 2026-07-19

- Changed: the availability badge ("2/3 available") is now colored like the tiles — green while at least one connector is free, red when every connector is taken (previously always gray).
- Changed: the card badge distinguishes full-day closures from being outside today's hours — "Closed today" (localized) when the schedule has no opening periods for today at all (e.g. Sundays), plain "Closed" otherwise. Exposed as a `closed_all_day_today` attribute on the favorite status/overview sensors.
- Changed: while a site is closed (outside its opening hours), the bundled card now shows every connector tile in blue with "Closed" instead of green "Available" (user report: the operator keeps reporting Available, which is technically correct from the API's perspective, but you can't charge right now — misleading if you only glance at the green tiles). Blue is a distinct fourth color next to green (available), red (occupied), and gray (out of service); the closed badge uses it too. The underlying sensors keep reporting the raw operator status for automations; single-favorite cards get the same treatment via a new `site_status` attribute on the favorite status sensor.
- Changed: the opening-hours line now shows the full weekly schedule with consecutive days collapsed ("Mon–Fri 08:00–20:00 · Sat 07:30–18:00", localized weekday names) instead of only today's hours — the current open/closed state is already covered by the status. The sensor attribute is renamed from `opening_hours_today` to `opening_hours` accordingly.

## 1.6.1 — 2026-07-19

- Fixed: adding a favorite by ID no longer under-counts the site (user report: 2 of 4, 1 of 3, 1 of 8 charge points shown). Several operators give each pole (e.g. `CH*MIG*P*1797` vs `*1813`) or even each connector (aggregators, where the site ID equals the EvseID) its own ID, so a direct ID lookup only ever saw a slice of the site. The ID path now resolves the full physical site through the same operator+address merge the search picker has used since v1.2.1: a site ChargingStationId expands to all connectors at that address automatically, and an EvseID whose site has more charge points opens a new choice step — pin just that charge point, or the whole site (default).
- New: adding a favorite by ID now ends in a **confirmation step** showing what was resolved (the site with its charge-point count, or the single charge point) with an optional **custom name** field — previously the ID path created the favorite immediately and never offered naming (that only existed in the location search picker).
- New: today's opening hours are shown on the bundled card below the address ("Today 07:30–20:00" / "Closed today" / "Open 24 h", localized) and as an "Opening hours" row on the auto-generated dashboard card, plus as an `opening_hours_today` attribute on the favorite status/overview sensors for use in automations. Sites without schedule data simply omit the line.
- Improved: site status now evaluates the source's structured `OpeningTimes` schedule (present for some operators, e.g. Migros; evaluated in the Swiss timezone). A site outside its opening hours shows as "Closed" even while its connectors still report "Available" — previously closed sites could look available. Sites without schedule data keep the existing every-connector-out-of-service heuristic; 24h sites are unaffected.

## 1.5.0 — 2026-07-18

- New: whole-site favorites get a derived **overall status** — "Available", "Occupied", "Closed", or "Out of service". The source has no opening-hours data, but "every connector out of service at a non-24h site" reliably means closed outside opening hours, distinct from a genuinely broken 24h site. Shown as its own status sensor (localized state, raw `site_status` attribute for automations) listed right below the available-count on the auto-generated dashboard card, as a badge on the bundled card (replacing "0/6 available"), and as the map marker label on the radius view.
- New: a favorite can now be added by **site ID** — the ID field of the favorite setup accepts a whole-site ChargingStationId in addition to a single charge point's EvseID, creating a whole-site favorite directly without searching by location.
- Fixed: the auto-created dashboard came back after a restart if you had deleted it. It is now created only once — deleting it sticks. Note that removing its sidebar entry additionally needs one restart (a Home Assistant limitation for integration-registered panels).

## 1.4.0 — 2026-07-17

- Changed: the radius map now shows **one marker per charging site** instead of one per charge point — connectors at the same location are grouped (same logic as the favorite picker), so multi-charger sites no longer stack indistinguishable markers on identical coordinates. Multi-connector sites are labeled with their availability ("6/7 available", localized), single chargers keep their plain status label. Markers are now refreshed in place on every update, so the labels stay live. Leftover per-connector marker entities from earlier versions are cleaned up automatically.
- Changed: the radius is now capped at **30 km** in the setup (radius overview and favorite search) — larger areas make the source server slow (20–40+ seconds per fetch) and would flood Home Assistant with thousands of entities. Existing entries with a larger radius keep working. Independently, at most the 500 nearest sites get a map marker; the availability sensor always counts the full filtered set.
- Fixed: a radius fetch could fail entirely (integration setup aborting with "unreachable: 0") when the source returned a station with a malformed single-element field — observed live for 2 of ~6,000 stations reporting `ChargingStationNames` as an object instead of a list. Parsing now normalizes these fields, and a malformed station is skipped instead of breaking the whole refresh.
- Improved: large-radius fetches are much faster and no longer time out — the request now asks only for the needed properties (roughly halves response size and server time) and uses a more generous timeout (90 s instead of 30 s).

## 1.3.3 — 2026-07-17

- Changed: the bundled card is renamed to `swiss-charging-stations-card` (matching the integration name); use `type: custom:swiss-charging-stations-card` going forward. The former `custom:ich-tanke-strom-card` keeps working as a compatibility alias, auto-generated dashboard cards migrate automatically on restart, and the stale resource entry for the old file name is cleaned up.

## 1.3.2 — 2026-07-17

- Fixed: declare the `http` component as a manifest dependency (used since v1.3.0 to serve the bundled card) — resolves the hassfest validation error. No functional change.

## 1.3.1 — 2026-07-17

- New: the bundled card now has a visual config editor — when adding it from the card picker or editing an existing one, a form with an entity dropdown (filtered to this integration's sensors) and an optional title field appears instead of the YAML editor. Editor labels are localized in all four languages.

## 1.3.0 — 2026-07-17

- New: bundled Lovelace card `ich-tanke-strom-card` — colored per-connector status boxes (green = available, red = occupied, gray = out of service), each showing plug type, charging power, and status, plus site name, address, and an available/total badge. Works for whole-site favorites (one box per connector) and single favorite stations. Registers itself as a Lovelace resource automatically — no manual setup — and appears in the card picker as "Swiss Charging Stations Card". Clicking the card opens the entity's more-info dialog.
- New: the auto-generated "Favorites" dashboard cards now show the graphical card on top of the existing per-connector entities list.
- New: favorite sensors expose the raw API status (`status_raw`) as an attribute alongside the localized display text, so the card's colors work independently of the active language.
- Plug-type abbreviations on the card stay short where unambiguous (CCS, CCS 1, CHAdeMO, Tesla, T13); the two Type 2 variants are distinguished as "Type 2" (outlet — bring your own cable) and "Type 2 cable" (attached cable), localized in all four languages.

## 1.2.2 — 2026-07-17

- Improved: whole-site entries (📍) in the favorite picker now show the distance in km, matching what individual charge points already display.

## 1.2.1 — 2026-07-17

- Fixed: charging sites that the data source reports as several separate stations are now merged into one location when they share the same operator and address. This affects two real-world data patterns: operators that report no shared site ID at all (each connector listed as its own station — e.g. Tesla Superchargers, various e-mobility aggregator stations, MOVE), and operators that assign each charging pole at one site its own ID (e.g. a Migros site listed as "Migros | Möhlin 1" and "Migros | Möhlin 2"). A Tesla site with 10 charge points now appears as one location with 10 charge points instead of 10 single-connector entries, and the Migros example becomes one location with 4 charge points instead of two with 2. Correctly grouped sites are unaffected.
- Fixed: favoriting such a merged location now works reliably — since no single station ID covers the merged site in the source data, the individual charge-point IDs are pinned instead and refreshed together.
- Changed: setup wording now says "Pin a single station or location" to make clear that whole sites can be favorited, not just single connectors (all four languages).

## 1.2.0 — 2026-07-17

- New: when picking a favorite, you can now also favorite an entire physical charging site instead of a single connector — useful for sites with several charge points at the same address (e.g. multiple CCS chargers at one Migros). Pick a location from the setup dropdown (marked with 📍 and the number of charge points) instead of an individual connector, and one device is created with a summary sensor (available/total count) plus a `connectors` attribute listing every charge point's status, power, and plug type. Each connector also gets its own status/power/plug-type/operator/ID sensors, mirroring what a single favorite station provides.
- New: favoriting a station or a whole site automatically adds a pre-filled card to the "Favorites" view of the auto-generated dashboard, showing status, power, plug type, operator, and EvseID (grouped per connector for a site) — no manual dashboard setup needed. Removing a favorite removes its card again (and the "Favorites" view itself once empty); the card also stays in sync with connector changes on every restart.
- Fixed: radius-view station markers no longer show up on Home Assistant's own auto-generated default dashboard map (which draws every `geo_location` entity in the system) — they remain fully visible on this integration's own dedicated map card. Applies retroactively to entities that already existed before this fix, not just newly created ones.
- Changed: favorite entries (single connector or whole site) no longer create a `geo_location` map marker — favorites are tracked via their sensors, and the radius view already covers map display, so a separate marker was just visual clutter.

## 1.1.1 — 2026-07-17

- Fixed: the plug-type filter on the favorite-station search form was missing two real connector types (CCS Combo 1, Type J Swiss Standard) — verified against a near-complete national query (18,881 of ~19,000 stations), all 8 plug types that actually occur are now selectable.

## 1.1.0 — 2026-07-17

- New setup mode: pin a single favorite charging station, independent of any location or radius — repeatable, add the integration again for another favorite. Either enter the station's EvseID directly (e.g. from a QR code on the charger), or search near a location (with optional minimum-power and plug-type filters applied upfront) and pick from a distance-sorted list.
- Each favorite gets its own status sensor (available/occupied/out of service), a dedicated charging-power sensor, a plug-type sensor, an operator sensor, a station-ID sensor, and a `geo_location` map marker (distance shown relative to your Home Assistant home zone) — all refreshed live, independent of the radius view.

## 1.0.0 — 2026-07-16

Initial public release.

- `geo_location` entities for charging stations within a configurable radius, sourced from the ich-tanke-strom.ch WFS API (~19,000 charging points nationwide)
- `sensor.charging_stations_available_<radius>km` — count of currently available stations matching the active filters
- Live-adjustable filters via `number`/`select` entities: minimum power, plug type, availability status, operator — changes apply immediately, no restart needed
- Automatic dashboard setup with a native Map card showing live station status
- Multi-language support (German, English, French, Italian) for entity names, device info, dashboard, and filter dropdown values, based on the Home Assistant language setting
- Data refreshed every 5 minutes
- All entities carry the required Open Data attribution
