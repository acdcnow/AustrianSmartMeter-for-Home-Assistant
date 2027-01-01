# Software Design Document (SDD)

**Project:** Austria Smartmeter for Home Assistant  
**Integration domain:** `asm`  
**Version:** `1.6.0-beta.1`  
**Status:** Pre-release  
**Last updated:** 2027-01-01

This document specifies how the integration is built: modules, data models, provider
contracts, reading shapes, statistics, entities, flows, and tests. Read the
[Architecture Concept Document (ACD)](ACD.md) first for the architectural rationale.

---

## 1. Module inventory

| Module | Responsibility | Depends on |
|--------|----------------|------------|
| `custom_components/asm/__init__.py` | Config entry setup/unload, coordinator creation, platform forwarding, update listener, device removal guard | `const`, `coordinator`, `homeassistant.*` |
| `custom_components/asm/const.py` | Domain, provider IDs/names, option keys, defaults, OBIS names, scan interval constants | `homeassistant.const` |
| `custom_components/asm/config_flow.py` | Shared provider-choice and credentials steps, unique-ID handling, options flow dispatch | `flows`, `api.errors`, `const` |
| `custom_components/asm/coordinator.py` | Poll orchestration, client lock, error mapping, rate-limit pause, statistics scheduling, settle refresh | `api.client`, `api.errors`, `interval`, `statistics` |
| `custom_components/asm/sensor.py` | Entity generation, main/statistics/diagnostic/timestamp sensors, device info, unit/device-class/state-class mapping | `coordinator`, `const`, `homeassistant.components.sensor` |
| `custom_components/asm/statistics.py` | External long-term statistics for interval readings and billed gas periods | recorder statistics APIs, `api.errors`, `const` |
| `custom_components/asm/interval.py` | Scan interval resolution in minutes or seconds, legacy compatibility, options field builder | `const`, HA config validation |
| `custom_components/asm/diagnostics.py` | Redacted config-entry diagnostics | HA diagnostics, `const` |
| `custom_components/asm/flows/base.py` | `ProviderFlow`, `ApiKeyProviderFlow`, shared credential/options behaviours | HA config flow, `api.client`, `api.base` |
| `custom_components/asm/flows/__init__.py` | Registers provider flows, config-flow mixins and options-flow mixins | provider flow modules |
| `custom_components/asm/flows/regional.py` | Shared regional options: metering-point selection, re-read days, history depth and optional portal-address editing | `flows.base`, `api.reading_builders`, `const`, `interval` |
| `custom_components/asm/flows/<provider>.py` | Provider-specific credentials, extra steps, entry data, checks and options | `flows.base`, `flows.regional`, provider clients |
| `custom_components/asm/api/base.py` | `SmartmeterClient` abstract interface | stdlib |
| `custom_components/asm/api/client.py` | `get_client(provider, data)` factory | provider clients, `const` |
| `custom_components/asm/api/reading_builders.py` | Shared reading dictionaries, complete-day totals, interval/daily builders and statistic IDs | stdlib only |
| `custom_components/asm/api/errors.py` | Exception hierarchy | stdlib |
| `custom_components/asm/api/constants.py` | Wiener Netze endpoints, roles, OBIS codes and enums | stdlib |
| `custom_components/asm/api/dsmr_versions.py` | DSMR version/label/serial-setting tables | stdlib only |
| `custom_components/asm/api/client_*.py` | Provider-specific adapters (including regional and white-label portal clients) | `base`, `errors`, `reading_builders`, stdlib, provider dependencies |
| `custom_components/asm/manifest.json` | Integration metadata, requirements and version | — |
| `custom_components/asm/strings.json`, `translations/*.json` | Config/options UI text in English, German, Spanish, French, Italian | — |
| `docs/ACD.md`, `docs/SDD.md` | Architecture and design documentation | — |
| `tests/` | Client, flow, interval, statistics and gas regression tests | pytest, HA test harness |

---

## 2. Configuration data model

### 2.1 Config entry

`AustriaSmartMeterConfigFlow.VERSION = 1`. There is no migration currently; existing
entries from 1.2.2 and later load with the same data/options shape.

Every entry has:

* `data["provider"]` — one of the provider IDs in `const.PROVIDERS`.
* Provider-specific credentials/connection fields.
* Optional provider-specific data written during setup.
* `options` — user-editable values; merged over `data` when constructing the client
  (`{**entry.data, **entry.options}`), so options win.

### 2.2 Provider IDs and entry fields

| Provider | ID | Credentials / identity | Additional data | Unique ID |
|----------|----|------------------------|-----------------|-----------|
| Wiener Netze | `wiener_netze` | portal: username, password; official: auth_mode, client_id, client_secret, api_key | metering_points | portal: `wiener_netze_<username lower>`; official: `wiener_netze_official_<sha256("official:" + client_id)[:16]>` |
| Netz Niederösterreich (EVN) | `netz_noe` | username, password | — | `netz_noe_<username lower>` |
| energiedaten.at | `energiedaten_at` | api_key | — | `energiedaten_at_<sha256(key)[:16]>` |
| energyLIVE | `energylive` | api_key | — | `energylive_<sha256(key)[:16]>` |
| DSMR / P1 | `dsmr` | port | dsmr_version, encryption_key, baudrate | `dsmr_<sha256(port)[:16]>` |
| aWATTar | `awattar` | market_area (`at`/`de`) | — | `awattar_<market_area>` |
| Selectra | `selectra` | token, country_code, postcode | inputs, offer_label | `selectra_<sha256(token)[:16]>` |
| Salzburg Netz | `salzburgnetz` | api_key, gpnr | metering_points | `salzburgnetz_<gpnr lower>` |
| E-Werk Gösting | `ewerk_goesting` | username, password | — | `ewerk_goesting_<username lower>` |
| Stadtwerke Amstetten | `stadtwerke_amstetten` | username, password | — | `stadtwerke_amstetten_<username lower>` |
| Stromnetz Graz | `stromnetz_graz` | username, password | — | `stromnetz_graz_<username lower>` |
| Netz Burgenland | `netz_burgenland` | username, password | — | `netz_burgenland_<username lower>` |
| LINZ NETZ | `linz_netz` | username, password | — | `linz_netz_<username lower>` |
| Netz Oberösterreich | `netz_oberoesterreich` | username, password | — | `netz_oberoesterreich_<username lower>` |
| mein-portal.at (other operator) | `mein_portal` | portal_host, username, password | — | `mein_portal_<hostname>_<username lower>` |
| enVIEW portal (other operator) | `enview_portal` | enview_host, username, password | — | `enview_portal_<hostname>_<username lower>` |

Every provider in `PROVIDERS` is registered in `PROVIDER_FLOWS`; `portal_host` is
normalised to the `https://<host>` origin of a `*.mein-portal.at` address and `enview_host`
to the `https://<host>` origin of an enVIEW portal address before the entry is stored.
Re-authentication updates the provider-specific credential fields in `entry.data` while
leaving `entry.options` and statistics untouched.

### 2.3 Options

| Key | Used by | Meaning | Default / range |
|-----|---------|---------|-----------------|
| `scan_interval` | Non-live providers | Poll interval in minutes | Default 360, min 60 |
| `scan_interval_seconds` | energyLIVE, DSMR | Poll interval in seconds | Default 360 min until set, min 10 s |
| `metering_points` | Wiener Netze, Salzburg Netz and the regional providers | Comma-separated selected metering point/facility identifiers | Discovered/listed active points when empty/absent |
| `reread_days` | Wiener Netze, Salzburg Netz and the regional providers | Days re-read on each poll to correct late values | Default 4 (Wiener Netze, Graz/Burgenland/mein-portal), 3 (Salzburg), 7 (LINZ/OÖ), range 2–14 |
| `history` | Wiener Netze, Salzburg Netz and the regional providers | First-import history depth | `none`, `month`, `year` (default), `maximum` bounded by the portal history |
| `portal_host` / `enview_host` | mein-portal.at / enVIEW | Portal address; editable under options | Validated and normalised to the https origin |

The minutes and seconds keys are intentionally separate. A live provider entry that stored
`scan_interval` before seconds support existed keeps polling at that minute value until the
user saves a seconds value; the interval is never reinterpreted across units.

Salzburg `input` fields:

* `metering_points` accepts 33-character `AT…` metering points or 10-digit `003…` facility
  numbers, separated by commas; values are normalised to uppercase and deduplicated.
* `history` values map to first-import start:
  * `none` → re-read window only;
  * `month` → previous calendar month (clamped to the shorter month);
  * `year` → one year back plus one day;
  * `maximum` → three years back plus one day (API maximum).
* `reread_days` is coerced through `limit_reread_days()` (clamped to 2–14).

---

## 3. Client abstraction

### 3.1 `SmartmeterClient` interface

`api/base.py` defines an abstract base class with:

| Method | Contract |
|--------|----------|
| `login()` | Establish/validate the session or API key. Raises `SmartmeterLoginError` for rejected credentials, `SmartmeterConnectionError`/`SmartmeterQueryError` for other failures. |
| `is_logged_in() -> bool` | Whether the current session/key is valid. |
| `is_login_expired() -> bool` | Whether the coordinator should log in before the next poll. |
| `zaehlpunkte() -> list[dict]` | Return meter records wrapped as `[{"zaehlpunkte": [...]}]`; each item carries `zaehlpunktnummer` and provider metadata. |
| `consumptions() -> list[dict]` | Optional ready-made daily/period statistics; defaults to `[]`. |
| `historical_data(zaehlpunktnummer, date_from=None, date_until=None) -> list[dict]` | Read current/historical readings for one metering point. |

`history_months_per_read` defaults to 1; Salzburg and Netz Burgenland set 3, LINZ NETZ
sets 36 (one CSV export covers up to three years).

### 3.2 Client factory

`api/client.py:get_client(provider, data)` dispatches to:

* `NetzNoeClient`, `EwerkGoestingClient`, `StadtwerkeAmstettenClient`,
  `StromnetzGrazClient`, `NetzBurgenlandClient`, `LinzNetzClient`,
  `NetzOberoesterreichClient` — username/password portal clients;
* `GenericMeinPortalClient` — configurable `portal_host` + username/password for
  `*.mein-portal.at` portals;
* `GenericEnviewClient` — configurable `enview_host` + username/password for enVIEW
  portals;
* `EnergyliveClient`, `EnergiedatenAtClient` — API-key clients;
* `AwattarClient` — market-area client;
* `SelectraClient` — token + qualified inputs/label;
* `SalzburgNetzClient` — API key + GPNR + metering points + re-read/history settings;
* `WienerNetzeClient` / `WienerNetzeOfficialClient` — portal username/password or
  `auth_mode: official` with client ID, client secret and API key, plus metering points and
  re-read/history settings;
* `DsmrClient` — imported lazily inside the function; port, DSMR version, key, baud rate;
* fallback `WienerNetzeClient` for unknown/default providers.

### 3.3 Error hierarchy

```
SmartmeterError
├── SmartmeterConnectionError
├── SmartmeterLoginError
├── SmartmeterQueryError
│   └── SmartmeterNotFoundError
└── SmartmeterRateLimitError(retry_after: float | None)
```

Coordinator mapping:

* `SmartmeterRateLimitError` → pause interval, raise `UpdateFailed`;
* `SmartmeterLoginError` → raise `ConfigEntryAuthFailed`;
* other `SmartmeterError` → raise `UpdateFailed`;
* unexpected exceptions → log traceback, raise `UpdateFailed`.

---

## 4. Provider adapter contracts

| Adapter | Source and transport | Reading output | Caching / limits / special behaviour |
|---------|----------------------|----------------|--------------------------------------|
| `WienerNetzeClient` | Smart Meter Portal web session/API (PKCE login, runtime app-config URLs/keys, refresh token) | Cumulative meter readings; quarter-hour `bewegungsdaten` consumption/feed-in (`QUARTER_HOUR`, Wh) or sensor-only daily fallback (`DAY`); statistic-only grid/community split; ready-made daily stats | Contracts/metadata/profile/bewegungsdaten caches, active-contract selection, response metering-point validation, 30 s timeouts, one re-login on 401/403, 429 `Retry-After`, masked logs, three-year floor, four history reads per poll |
| `WienerNetzeOfficialClient` | Official developer API: OAuth2 `client_credentials`, `x-Gateway-APIKey`, `$rootArray` discovery, `/messwerte` (`METER_READ`/`DAY`/`QUARTER_HOUR`) | Same normalised reading shapes (preview; units assumed Wh/kWh) | Optional `auth_mode: official`; token cache with safety margin; retry once on 401/403; 429 `Retry-After`; no EEG split unless API exposes roles |
| `NetzNoeClient` | `/orchestration` ASP.NET JSON login + session cookie; `ConsumptionRecord/Day` | Daily consumption (`wertetyp=DAY`) in Wh; energy-community total, grid leftover and self-coverage readings | Never requests current day; handles empty login body; `context=2` on metering point requests; sums own community record only |
| `EnergiedatenAtClient` | REST API key (`smart-meters:read`, `data:read`) | Daily aggregated consumption/feed-in from 15-minute values (`DAY`, Wh) | Reads 7-day window with `from`/`to`/`order=asc`; paginates cursor; prefers `G.01` over `P.01`; client-side OBIS filtering; Vienna day boundaries; attributes `day`, `period_from`, `period_to`, `source_obis_code` |
| `EnergyliveClient` | `X-API-KEY`; `/devices`, `/devices/{id}`, `/measurements`, `/measurements/latest` | Cumulative meter readings (`METER_READ`, Wh) and instantaneous power (W) | Device/detail/measurement caches for six hours; 404 clears cache; gateways without electrical registers skipped; 403 with rate-limit hints mapped to rate limit |
| `DsmrClient` | Local serial port or `socket://` via `dsmr-parser`/`serialx` | Cumulative `1.8.0`/`2.8.0` in Wh; `1.7.0`/`2.7.0` in W | Lazy import; version-specific baud/framing from `dsmr_versions.py`; encrypted telegram key; M-Bus gas/water not exposed; exclusive port use |
| `AwattarClient` | Public `GET /v1/marketdata` for `at`/`de` | Current hourly price in ct/kWh; attributes for next hour/min/max/avg and raw value | One response serves all price readings; fair-use cache; no credentials; negative prices preserved |
| `SelectraClient` | Bearer token; qualification questionnaire + `/planning/prices` | Tariff price in ct/kWh with next band and period attributes; feed-in price | Plan cached until `next_update`; quota headers parsed; expired plan still served with `plan_expired`; questionnaire driven by flow |
| `SalzburgNetzClient` | POST-only Bearer API; GPNR + optional ZP/AB/BIS/FORMAT | Electricity: 15-minute profile readings (`QUARTER_HOUR`, Wh), interval statistics. Gas: yearly m³ meter reading + billed periods | Checkbox metering points, tolerant JSON/field lookup, publication-aware daily caches, 14-day fallback when the re-read window is empty, per-point/category throttles, login/key checks once/day, three-year history floor, four history reads per poll, gas routing described below |
| `EwerkGoestingClient` / `StadtwerkeAmstettenClient` | mein-portal.at Next.js RSC login and pages; action-ID discovery | Latest settled day consumption/production in Wh; 15-minute interval statistics for long-term history | RSC `Next-Action` login, session cookie refresh, assets discovery, 30-day QH windows, `settles_at` at 12:00 next day, 12:05 refresh, history from contract start |
| `GenericMeinPortalClient` | Same mein-portal.at Next.js RSC flow with a user-entered `portal_host` | Same as E-Werk Gösting | Host validated/normalised to a `*.mein-portal.at` https origin; per-instance branding; no separate parser |
| `StromnetzGrazClient` | Web portal JSON API, email/password login, JWT bearer token | `OptIn`: 15-minute consumption intervals (`QUARTER_HOUR`, Wh); `OptMiddle`: daily consumption (`DAY`, Wh, no statistic) | JWT expiry parsing and re-login once on 401/403; `readingsAvailableSince` metadata rounded up to a quarter; 31-day request chunks; `interval_minutes=15`; `asm:<meterPointID>_consumption` |
| `NetzBurgenlandClient` | enVIEW API, `POST api/account/login`, linked-account bearer tokens | 15-minute consumption/feed-in intervals (`QUARTER_HOUR`, Wh); daily series fallback (`DAY`, Wh, no statistic) | Multi-account/multi-meter discovery; value identifiers classified by `1.8`/`2.8` prefix and `H15`/`H24`/interval; token re-login on 401/403; `asm:<metering point>_consumption`/`_production` |
| `GenericEnviewClient` | Same enVIEW client with a user-entered host (`/enVIEW/enVIEW.Portal.Api/`) | Same as Netz Burgenland | Host validated/normalised; per-instance branding; reuses all Burgenland parsing and token handling |
| `LinzNetzClient` | Keycloak SSO login, JSF/PrimeFaces page, CSV export | Quarter-hour consumption intervals (`QUARTER_HOUR`, Wh); daily CSV fallback (`DAY`, Wh, no statistic) | Portal form flow (`open`/`login`/`switch`/`show`/`export`); CSV parsing with DST fold; stable `portal changed (<code>)` errors; `asm:linznetz_<hash>_consumption`; 3-year history |
| `NetzOberoesterreichClient` | Keycloak OIDC authorization-code flow with PKCE, session XSRF cookie, JSON API | 15-minute/hourly consumption intervals (`QUARTER_HOUR`/`CONSUMPTION`, Wh); gas profiles in kWh; daily fallback (`DAY`, Wh, no statistic) | Dashboard/POD-detail discovery; active contract account; `ACTIVE_CURRENT` or `GAS_IN_KWH` profile types; 7-day poll re-read; 12-month history; `asm:<metering point>_consumption`/`_gas_consumption` |

### 4.1 Regional providers and daily fallback

* `Stromnetz Graz` uses `getMeterReadingMetaData` to honour the portal's
  `readingsAvailableSince` boundary and filters interval starts so a quarter ending at the
  request start cannot overwrite the previous hour. `OptMiddle` meters receive a daily
  reading only.
* `Netz Burgenland` maps each value identifier to consumption (`1-0:1.8.*`) or feed-in
  (`1-0:2.8.*`) and prefers a 15-minute series; when no 15-minute values exist it sums the
  daily series per local day and builds a `DAY` reading.
* `LINZ NETZ` parses export CSV files locally. Quarter-hour timestamps are Vienna local
  time without offset; a repeated October hour is resolved by row order. The export always
  returns the last shown result, so the client switches, shows and then exports.
* `NetzOberoesterreichClient` logs in through Keycloak PKCE, obtains the `XSRF-TOKEN`
  cookie from `GET service/v1.0/session`, discovers active points of delivery through the
  dashboard and `podDetail`, and requests profile values in the
  `[{"profileValues": [...]}]` shape. Granularity is inferred from timestamp spacing.
* All four use `api/reading_builders.py`. Readings with 15-minute or hourly intervals carry
  `statistic_id` and complete-day `messwerte`; daily fallbacks carry no `statistic_id` and
  no intervals, so no artificial hourly distribution reaches the Energy dashboard.
* `history_start_for()` maps `none`/`month`/`year`/`maximum` to the first import day and
  clamps it to the portal's own history boundary. The same helper is used by the generic
  mein-portal and enVIEW clients. `normalise_metering_points()` and
  `metering_point_selected()` implement the optional per-account metering-point selection.

### 4.2 Salzburg Netz gas extension (1.5.0)

* **Detection:** `_is_gas_metering_point(identifier, info)` is true when a 33-character
  metering point does not start with `AT004000`, or when known contract rows have
  `Sparte: Gas` and no `Strom`. Gas devices receive `GAS_DEVICE_MODEL`.
* **Routing:** `historical_data()` sends gas identifiers to `_meter_readings()` instead of
  the load-profile path. `profile_eg`/`profile` are never called for gas.
* **Requests:** `/readings` and `/consumption` use `self._body()` with `GPNR` and `FORMAT`
  only (no `ZP`). Each request's records are cached per calendar day per client; multiple
  gas points share the cached customer-wide rows.
* **Readings parsing:** `_gas_readings()` filters by `Zählpunkt`, parses `Ablesedatum`,
  `Zählerstand`, `Maßeinheit` (`m³`/`M3`), and `Gerätenummer`, sorts by timestamp with
  high-to-low tie-break for same-day meter replacement, computes
  `consumption_since_previous_m3` only for the same meter and non-decreasing value, and
  returns `obisCode="7-0:3.0.0"`, `name="Gas Meter Reading"`, `wertetyp="METER_READ"`,
  `einheit="m³"`.
* **Billed periods:** `_billed_periods()` filters by `Zählpunkt` and normalized
  `Art_der_Energiedaten` starting with `Gesamtverbrauch`, requires start/end dates, numeric
  value and kWh unit, deduplicates identical periods and sorts oldest first.
* **Attachment:** `_with_billed_energy()` puts the latest bill on the meter reading
  (`billed_energy_kwh`, `billed_from`, `billed_until`, `billed_kwh_per_day`, and
  `kwh_per_m3` only if the bill end equals the newest reading date), then appends a
  statistic-only reading without `obisCode` carrying `statistic_id =
  asm:<metering point>_gas_energy`, `statistic_name = "<name> Gas Consumption (<zp>)"`,
  and `billed_periods`.
* **Failure handling:** `/readings` errors propagate (coordinator logs a historical-data
  warning). `/consumption` errors are caught and logged; the meter reading remains usable.
  Login errors are re-raised. No-usable-data warnings log response field names only, not
  values.

### 4.3 Wiener Netze data modes (1.6.0-beta.1)

* **Portal session:** `_perform_full_login()` fetches `/assets/app-config.json` for
  Keycloak (`url`, `realm`, `clientId`), `b2cApiUrl`, `b2bApiUrl`, `wnsmApiUrl`,
  `b2cApiKey` and `b2bApiKey`. PKCE (`S256`) plus `state`/`nonce`; form parsing handles
  hidden fields and both Keycloak steps; fragment/query codes are read with `parse_qs`;
  error pages raise `SmartmeterLoginError` without exposing text. Tokens use
  `time.monotonic()` expiry with a 30 s safety margin; refresh token grant is used first
  and full login only after rejection.
* **Request hardening:** every HTTP call has a 30 s timeout. `_request_json()` maps
  401/403 to one token refresh/re-login retry and then `SmartmeterLoginError`, 429 to
  `SmartmeterRateLimitError` (seconds or HTTP-date `Retry-After`), 404 to
  `SmartmeterNotFoundError`, 400/422 to `SmartmeterQueryError`, 5xx to
  `SmartmeterConnectionError`. URLs are joined with `_join_url()` so the `/1.0` gateway
  path segment is preserved. Logs name endpoint/status/field names only; identifiers are
  masked (`…last4`).
* **Caching and selection:** contracts are cached per day; duplicate metering points prefer
  the contract/point with `isActive`; `metering_points_to_read()` applies the options
  selection or all active points; `describe_metering_points()` returns cached metadata
  without a request; info sets `zaehlpunktName` from `customLabel`, `zaehlpunktAnlagentyp`
  from `anlage.typ` and `device_model` including the `idexStatus.granularity.status`.
* **Data flow:** a poll reads cumulative `METER_READ` over a 60-day look-back (falling back
  to the three-year window only when empty), `zaehlwerke` role/`eagTeilnahmen` metadata and
  `bewegungsdaten` with UTC day boundaries (`zeitpunktVon`/`zeitpunktBis`, `aggregat=NONE`,
  `wandler=false`). `V002`/`E002` quarter-hour points become `interval_reading` with
  `statistic_id` `asm:<zp>_consumption`/`_production`; when empty, `V001`/`E001` points
  become a sensor-only `daily_reading`. Values are converted to Wh from `descriptor.einheit`
  or per-record units; unknown units are skipped with a warning; `geschaetzt` marks
  `ESTIMATED`. Long reads are chunked (31 days quarter-hour, 366 days daily); poll results
  cache per day and reopen at 12:00 Vienna when yesterday is missing.
* **Energy community split:** active `eagTeilnahmen` (`status: A` and date range covering
  today) or `G001`/`U001`/`G003` roles set `eeg_active`. `G001`/`U001` quarter-hour points
  and per-timestamp `V002 - G001` / `E002 - U001` (negative clamped to 0, missing side
  skipped) become statistic-only readings (`obisCode` omitted): `_grid`/`_eeg`,
  `_production_grid`/`_production_eeg`. Grid failure is logged and non-fatal; daily values
  are never used for split roles.
* **Deduplication/publication:** `_without_shadowed_cumulative()` removes a cumulative
  reading whose OBIS is also emitted as an interval/daily reading in the same poll, so the
  sensor platform creates no duplicate unique IDs. `_apply_settles_at()` adds `settles_at`
  at 12:00 Vienna while yesterday is missing before noon; `data_until` drives the Latest
  Data entity.
* **Official API mode:** `WienerNetzeOfficialClient` uses OAuth2 `client_credentials`
  against the runtime Keycloak token endpoint; requests send `Authorization: Bearer` and
  `x-Gateway-APIKey` to `WN_SMART_METER_API/1.0`. `GET /zaehlpunkte` accepts a list or
  `$rootArray`; `GET /zaehlpunkte/{zp}/messwerte` takes `datumVon`, `datumBis`,
  `wertetyp`. Responses are split by OBIS direction (`:1.` consumption, `:2.` feed-in) and
  converted to the shared reading builders. The API description is marked preview/not
  live-tested in the reference implementation.

### 4.4 Salzburg Netz electricity publication handling (issue #20)

* **Fallback window:** a poll reads `[today - reread_days, api_today]`. If that window
  returns no records, `historical_data()` reads once more with `FALLBACK_REREAD_DAYS`
  (14 days, clamped to the three-year API floor and `api_today`) and caches the fallback
  separately. `history_start` is widened to the oldest returned record day so the
  statistics import accepts fallback days even with `history: none`.
* **Publication-aware cache:** `_profiles` entries hold `(cached_day, records,
  recheck_after)`. A poll result that lacks the newest completed day (yesterday) before
  `PUBLISHED_BY_HOUR` (12:00 Vienna) gets `recheck_after` at today 12:00: polls before noon
  use the cache, and the first poll after 12:00 refetches once. Polls after 12:00 cache a
  still-incomplete result for the rest of the day, so a holiday pause does not trigger
  repeated requests.
* **Freshness metadata:** electricity readings carry `data_until` (newest interval start +
  15 minutes, so the existing DataUntil diagnostic entity is created) and, when yesterday
  is missing before 12:00, `settles_at` at today 12:00 Vienna; the coordinator's settle
  refresh then runs at 12:05.
* **Kept readings and error visibility:** `_async_read_portal()` keeps the previous
  readings of a metering point when `historical_data()` raises `SmartmeterError` or returns
  an empty list. On error the snapshot gains `last_error` and `last_error_at` (UTC ISO);
  both are removed by the next successful read and exposed through the diagnostics file.
  This also applies to other providers routed through the same coordinator path.
* **History request budget:** `SalzburgNetzClient.history_reads_per_import = 4` is passed
  to `StatisticsImporter`; an import run stops after four history chunks (about 12 months,
  2 requests each for a non-community meter) and the next poll resumes after the last
  imported hour. This keeps a three-year `history: maximum` first import below the API's
  ~25 profile requests per 24 hours per metering point instead of triggering a 429 pause
  that blanks polls.

---

## 5. Normalised coordinator data and reading contract

### 5.1 Coordinator snapshot

`coordinator.data` maps metering point/facility ID to:

```python
{
    "info": {
        # provider metadata, e.g.
        "zaehlpunktnummer": "AT...",
        "zaehlpunktName": "...",
        "zaehlpunktAnlagentyp": "...",
        "verbrauchsstelle": {...},
        "vertraege": [...],          # Salzburg discovered contracts
        "geschaeftspartner": "...",
        "gpnr": "...",
        "device_model": "...",
        "geraetNumber": "...",
        # provider-specific fields (market area, device serial, ...)
    },
    "readings": [reading, ...],
    "stats": {
        # provider ready-made statistics, e.g. consumptionYesterday
    },
    "last_error": "...",          # optional: why historical_data failed (last poll)
    "last_error_at": "ISO UTC",   # optional: when the error was recorded
}
```

Provider `zaehlpunkte()` may return several contract groups; the coordinator flattens all
`zaehlpunkte` lists into this mapping.

### 5.2 Reading dictionary

A reading is a dictionary with:

| Key | Type | Meaning |
|-----|------|---------|
| `obisCode` | str | Register identifier (for example `1-1:1.9.0`, `7-0:3.0.0`); absent for statistic-only readings |
| `name` | str | Human-readable sensor/statistic name |
| `wertetyp` | str | `METER_READ`, `DAY`, `QUARTER_HOUR`, or provider-specific period type |
| `einheit` | str | Normalised unit: `Wh`, `W`, `m³`, `ct/kWh`, etc. |
| `messwerte` | list[dict] | Values, usually with `zeitpunkt` (ISO timestamp) and `messwert`; may carry `status`, `day_total_wh`, `source_unit`, `meter_number`, `consumption_since_previous_m3` |
| `interval_minutes` | int | Interval width for statistics (typically 15) |
| `source_format` | str | Optional API response format metadata |
| `data_until` | ISO str | Optional newest data boundary for diagnostic timestamps |
| `settles_at` | ISO str | Optional moment held-back values become final |
| `held_back` | any | Optional held-back value markers |
| `statistic_id` | str | External long-term statistic ID; when present the entity gets no state class |
| `statistic_name` | str | Display name for statistic metadata |
| `history_start` | ISO date | First day from which first import reads history |
| `intervals` | list[dict] | `{"start": ISO, "end": ISO, "wh": float, "status": ...}` for interval statistics |
| `billed_periods` | list[dict] | `{"from": ISO date, "until": ISO date, "kwh": float}` for gas statistics |
| `error` | str | Optional per-reading error marker for importer |

For gas, the meter reading has `obisCode=7-0:3.0.0` and no `statistic_id`; the billed
reading has `statistic_id`/`statistic_name`/`billed_periods` and no `obisCode`.

---

## 6. Coordinator lifecycle

1. **Creation:** `AustriaSmartMeterCoordinator(hass, entry)` builds the client, a
   `StatisticsImporter` with `_async_read_history`, `asyncio.Lock`, and `_base_interval`
   from `interval.scan_interval_seconds(entry)`.
2. **First refresh:** `async_setup_entry` calls `async_config_entry_first_refresh()` before
   forwarding the sensor platform, so entities start with data.
3. **Update:** `_async_update_data` holds `_client_lock`, calls `_async_read_portal`, maps
   errors, resets or pauses interval, starts statistics import in background, schedules a
   settle refresh, and returns the snapshot.
4. **Shutdown:** `async_shutdown` marks `_shut_down`, cancels settle refresh, and prevents
   new background imports.
5. **Options change:** an update listener reloads the config entry.
6. **Device removal:** `async_remove_config_entry_device` allows deletion only if the
   device identifier is no longer present in the coordinator's data.

---

## 7. Statistics importer

### 7.1 Entry and selection

`statistic_readings(data)` yields `(zaehlpunkt, reading)` for every reading with a
`statistic_id` and either an `intervals` list or a `billed_periods` list. The coordinator
starts `StatisticsImporter.async_import(data)` only if the recorder is loaded and no
import is already running.

### 7.2 Interval statistics

* `interval_minutes` determines intervals per hour (`60 // minutes`, requiring an exact
  divisor ≤ 60).
* `complete_hours()` sums intervals by UTC hour and accepts an hour only with exactly
  `per_hour` distinct starts.
* `plan_hours()` skips missing/incomplete hours only after `GAP_LIMIT` (7 days) from the
  newest complete hour and reports gaps.
* First import starts at `history_start` (clamped to 3 years back) and reads in chunks of
  `history_months_per_read` months (3 for Salzburg, 1 for others). Empty leading months
  are remembered during the loaded session so a refused import resumes after them.
* When the client sets `history_reads_per_import` (Salzburg: 4), one import run reads at
  most that many chunks; the remaining chunks are read by the next poll after the last
  imported hour.
* `plan_corrections()` compares poll values with stored hours and rewrites from the earliest
  stale/missing hour to the last imported hour with running sums continuing from the stored
  prior total.
* Writing uses `async_add_external_statistics` with metadata: source `asm`, unit kWh,
  `EnergyConverter.UNIT_CLASS`, `has_sum=True`, `mean_type=StatisticMeanType.NONE`, name
  `statistic_name`. Rows are written in month batches to yield to the event loop.
* `statistic_id` must pass `valid_statistic_id()` and start with `asm:`.

### 7.3 Billed gas statistics

`_async_import_billed(reading)` handles `billed_periods` readings:

1. Validate `statistic_id` and `statistic_name`.
2. Read existing hourly rows from epoch via `statistics_during_period`.
3. Reconstruct prior energy per hour from differences between stored running `sum` values.
4. Merge the poll's periods into that map:
   * each period books `kwh` at 12:00 Vienna on its `until` date;
   * additional periods ending on the same day book subsequent hours;
   * invalid periods (bad date, non-finite kWh) are skipped.
5. Sort all timestamps, recompute cumulative `state` and `sum` in kWh, and call
   `async_add_external_statistics` with unit kWh and `has_sum=True`.

Merging preserves old stored periods when the API stops listing them; repeated polls are
idempotent; corrected kWh values replace the period's energy and recompute later sums.

---

## 8. Sensor platform

### 8.1 Entity generation

For each metering point, `_entities(coordinator)` creates:

* **Main sensors** (`AustriaSmartMeterSensor`) for every reading containing `obisCode`.
* **DataUntil** diagnostic if any reading contains `data_until` (one per metering point).
* **Diagnostic sensors** (`AustriaSmartMeterDiagnostic`) for supplied metadata keys:
  * `zaehlpunktnummer` → *Metering Point ID*
  * `geschaeftspartner` → *Customer ID*
  * `isSmartMeterMarketReady` → *Market Ready*
  * `isActive` → *Contract Active*
  * `smartMeterType` → *Smart Meter Type*
  * `showConsumption` → *Consumption Visible*
  * `anlage.typ` → *Facility Type*
  * `verbrauchsstelle` → *Address* plus street/number/stair/door/postal code/city/longitude/latitude where present.
* **Statistic sensors** (`AustriaSmartMeterStatistic`) for `consumptionYesterday` and
  `consumptionDayBeforeYesterday` in `stats`.

Entities are added lazily when a later poll brings new readings (listener re-runs
`_entities` and tracks already-added unique IDs).

### 8.2 Unit, device class and state class rules

`AustriaSmartMeterSensor.__init__`:

| Condition | Device class | Unit | State class |
|-----------|--------------|------|-------------|
| `einheit == "W"` | `POWER` | W | `MEASUREMENT` |
| `einheit == "m³"` | `GAS` | `m³` (`UnitOfVolume.CUBIC_METERS`) | `None` (billed gas statistic is the dashboard source) |
| known energy OBIS or unit `kWh`/`Wh` | `ENERGY` | Wh | `TOTAL` for `DAY`/`CONSUMPTION`/`QUARTER_HOUR`; otherwise `TOTAL_INCREASING` |
| any other unit (e.g. `ct/kWh`) | none | original unit | `MEASUREMENT` |
| reading has `statistic_id` | unchanged | unchanged | forced to `None` (external statistics avoid duplicate entity statistics) |

Names use the display name from `info["zaehlpunktName"]` (fallback `Smart Meter`) plus the
reading name or `OBIS_NAMES` mapping. Unique IDs:

* main sensor: `{zaehlpunkt}_{obisCode}`
* diagnostic: `{zaehlpunkt}_diag_{key}`
* data-until: `{zaehlpunkt}_data_until`
* statistic: `{zaehlpunkt}_stat_{key_id}`

### 8.3 Attributes

Main sensor attributes include `zaehlpunkt`, `obis_code`, `raw_unit`, optional
`statistic_id`/`history_start`, `data_until`, `held_back`, `settles_at`, gas bill fields
(`billed_energy_kwh`, `billed_from`, `billed_until`, `billed_kwh_per_day`, `kwh_per_m3`),
flattened metadata, `last_reading_date`, `validation_status`, and `latest_<key>` for the
latest reading entry (skipping internal fields).

Gas sensor attributes therefore include `latest_consumption_since_previous_m3` and
`latest_meter_number` via the latest-entry loop.

### 8.4 Gas meter reading entity

For Salzburg gas points the main sensor is named `<device> Gas Meter Reading` with unique
ID `{zaehlpunkt}_7-0:3.0.0`, state value latest m³ reading, no `state_class`, and device
model `Salzburg Netz gas meter (meter readings)`.

---

## 9. Config and options flow

### 9.1 Shared config flow

`AustriaSmartMeterConfigFlow`:

1. `async_step_user` — select provider from `PROVIDERS`.
2. `async_step_credentials` — delegate schema/entry data to the provider's `ProviderFlow`;
   `async_submit_credentials` may intercept (Selectra questionnaire); compute unique ID,
   abort if already configured, check credentials via `async_check`, map errors
   (`invalid_auth`, `cannot_connect`/`cannot_connect_local`, `unknown`), then let
   `async_checked` continue (default: create entry; Salzburg: metering-point step).
3. `async_step_reauth` / `async_step_reauth_confirm` — re-authenticate an existing entry:
   the provider's `reauth_schema` builds the form, `reauth_data` merges the new credentials
   into the existing data, `async_reauth_check` validates them, then the entry is updated
   and reloaded when loaded; `entry.options` and statistics are preserved.
4. Options flow `async_step_init` delegates to the provider's `async_options`.

`ProviderFlow` defaults provide username/password credentials, entry data
`{**user_input, provider}`, unique ID `provider_<identifier.lower()>`, login+`zaehlpunkte`
check, and scan-interval-only options. `ApiKeyProviderFlow` uses a single API-key field,
hashes the key for the unique ID and masks the entry label.

### 9.2 Provider-specific flows

* **Wiener Netze** — `WienerNetzeFlow(RegionalFlow)` offers `auth_mode` (`portal` default or
  `official` preview), portal username/password or `client_id`/`client_secret`/`api_key`,
  validates only the fields of the selected mode, hashes the official client identifier in
  the unique ID, supports re-authentication for both modes (a blank secret keeps the stored
  one) and offers `RegionalFlow` options (metering points, `reread_days`, `history`, scan
  interval). Existing portal entries need no migration.
* **Netz Niederösterreich** — defaults (username and password).
* **Regional providers (Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich,
  E-Werk Gösting, Stadtwerke Amstetten, mein-portal.at, enVIEW)** — `RegionalFlow`
  supplies options for metering-point selection, `reread_days`, `history` and the scan
  interval; `mein-portal.at` and enVIEW also expose their portal address field. The
  metering-point checkboxes come from the cached `describe_metering_points()` discovery;
  when the entry is not loaded, a comma-separated text field is shown. LINZ NETZ is a
  single-meter client and omits the metering-point field.
* **mein-portal.at (other grid operator)** — `portal_host`, username and password; the
  host is validated as a `*.mein-portal.at` URL and normalised to its https origin; an
  invalid address shows the `invalid_host` error on the field. Entry title and unique ID
  use the portal hostname (and username), never the password.
* **enVIEW portal (other grid operator)** — `enview_host`, username and password; the
  address must contain an enVIEW path or be a portal root and is normalised to its https
  origin; `GenericEnviewClient` derives the portal API path from that origin.
* **energiedaten.at / energyLIVE** — `ApiKeyProviderFlow`.
* **aWATTar** — market-area dropdown; entry label is market name.
* **DSMR** — port, version dropdown (`VERSION_LABELS`), optional encryption key, baud rate
  (`AUTO_BAUDRATE` or common rates); hashed unique ID; connection error key
  `cannot_connect_local`.
* **Selectra** — token/country/postcode, then questionnaire loop; `inputs` and
  `offer_label` stored with entry; token hashed in unique ID.
* **Salzburg Netz** — API key + GPNR; `async_check` logs in and returns
  `describe_metering_points()`. `SalzburgNetzConfigFlowMixin` renders discovered metering
  points as checkboxes with labels from API metadata (energy, facility type, product,
  address, meters, contract period; ended contracts last/unticked), plus `reread_days` and
  `history` settings. If none are listed, manual comma-separated entry is validated with
  `invalid_metering_points`. `SalzburgNetzOptionsFlowMixin` exposes loaded-entry checkboxes
  without a request, settings, and scan interval; manual text fallback when unloaded.
  Gas and electricity metering points are both accepted.

### 9.3 Error keys

* `invalid_auth`, `cannot_connect`, `cannot_connect_local`, `unknown`, `no_contracts`.
* `invalid_metering_points`, `no_metering_points`, `metering_points_not_listed`,
  `customer_number_refused` (Salzburg).
* `invalid_host` (mein-portal.at/enVIEW portal address field, in setup and options).
* Re-auth aborts: `reauth_successful`, `reauth_failed`.
* Selectra qualification-specific errors are defined in its flow/texts.

Translations live in `strings.json` and `translations/{en,de,es,fr,it}.json`; English
`translations/en.json` must match `strings.json`.

---

## 10. Diagnostics and privacy

`diagnostics.py` returns:

```python
{
    "entry": {
        "title": entry.title,
        "data": async_redact_data(entry.data, TO_REDACT),
        "options": async_redact_data(entry.options, TO_REDACT),
    },
    "provider": coordinator.provider,
    "last_update_success": coordinator.last_update_success,
    "meters": coordinator.data,
}
```

`TO_REDACT = {api_key, encryption_key, password, token, username, client_id, client_secret}`.
Entry titles never contain credentials. Log messages mask secrets and gas/Wiener Netze
warnings name response fields only.

---

## 11. Testing

Test files (pytest, `pytest-homeassistant-custom-component`):

| File | Focus |
|------|-------|
| `test_config_flow_providers.py` | Provider list/flows, unique IDs, scan interval options, DSMR flow, Selectra helper, provider registration |
| `test_scan_interval.py` | Minutes/seconds interval compatibility and options forms |
| `test_dsmr_client.py` | Serial settings per DSMR version, framing, error message |
| `test_energylive_client.py` | Device discovery/cache, measurement parsing, rate-limit handling |
| `test_noe_client.py` | Login edge cases, daily consumption, energy-community split |
| `test_salzburgnetz_client.py` | Metering point discovery, profiles, caching, publication-aware recheck, 14-day fallback, history start, API date limits |
| `test_salzburgnetz_limits.py` | Throttle pauses, 429 handling, failed listing retry, equipment details, kept readings and `last_error` diagnostics |
| `test_salzburgnetz_flow.py` | Setup/options checkboxes, labels, validation, device removal, translations, history read settings |
| `test_salzburgnetz_earlier_entries.py` | Backward compatibility of 1.2.2 entries |
| `test_salzburgnetz_gas.py` | Gas detection/routing, readings/bills parsing, caching, gas sensor, recorder-backed billed statistics |
| `test_salzburgnetz_issue20.py` | Issue #20 timeline: empty re-read window, fallback day kept, sensor/DataUntil values, recorder statistics and full recovery |
| `test_stromnetzgraz_client.py` | Graz JWT login, installation listing, opt-state routing, interval/daily readings, metadata quarter rounding |
| `test_netzburgenland_client.py` | enVIEW login, linked accounts, 15-minute/daily values, feed-in, token re-login |
| `test_linznetz_client.py` | Keycloak form login, JSF switch/show/export sequence, CSV DST parsing, daily fallback, portal-change errors |
| `test_netzoberoesterreich_client.py` | Keycloak PKCE flow, XSRF session, dashboard/pod discovery, profile parsing, daily fallback, gas profile |
| `test_mein_portal_generic.py` | Host validation/normalisation for mein-portal.at and enVIEW, generic client construction, existing provider hosts, factory |
| `test_reading_builders.py` | History/re-read helper, metering-point selection, interval/daily reading builders |
| `test_reauth_and_options.py` | Re-authentication, credential update, regional history/re-read/metering-point options, portal-address validation |
| `test_wienernetze_client.py` | Portal PKCE/login/refresh, runtime app-config URLs/keys, status/429 mapping, masked logs, contract cache/active duplicate, ZP validation, quarter-hour/daily fallback, EEG split, caching/settling, consumption stats, official API client |
| `test_wienernetze_flow.py` | Portal/official setup, mode validation, re-auth, metering point/reread/history options, coordinator options, diagnostics redaction |
| `test_wienernetze_statistics.py` | Wiener Netze coordinator → quarter-hour + EEG statistic-only readings → recorder statistics |
| `test_regional_statistics.py` | Coordinator poll → reading builders → recorder statistics; daily fallback is not imported |
| `test_statistics_history.py` | History read chunking, empty/refused months, per-poll read cap and resumption, statistic billing acceptance |

Commands:

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

The HA test harness imports Unix-only modules; full suite runs under Linux/WSL. On
Windows, individual client tests that avoid HA fixtures can run with
`--noconftest -p no:homeassistant`; the HA-dependent suite requires compatibility stubs.
At the 1.6.0-beta.1 pre-release the suite contains 307 tests and passes (263 at
1.5.1-beta.3, 254 at 1.5.1-beta.2, 230 at 1.5.1-beta.1, 170 at 1.5.0).

---

## 12. Release and versioning

* The version lives in `custom_components/asm/manifest.json`; the current pre-release sets
  `"version": "1.6.0-beta.1"`.
* `CHANGELOG.md` follows Keep a Changelog and Semantic Versioning; the 1.6.0-beta.1 entry
  records the Wiener Netze quarter-hour/statistics, energy-community split, hardening and
  official API preview, the 1.5.1-beta.1 entry the regional provider adapters and
  configurable mein-portal.at support, the 1.5.1-beta.2 entry enVIEW, re-authentication and
  regional options, the 1.5.1-beta.3 entry the Salzburg Netz issue #20 fixes, and the 1.5.0
  entry the Salzburg Netz gas support (issue #19) and documentation set.
* Release tags use the bare version (`1.5.0`, `1.5.1-beta.1`, `1.5.1-beta.2`,
  `1.5.1-beta.3`, `1.6.0-beta.1`) like previous releases; GitHub releases are created from
  the tag with release notes derived from the changelog. A version with a `-beta.N` suffix
  is published as a GitHub pre-release.
* Documentation files to keep in sync for a release:
  * `README.md` — interactive user guide with topic jump links.
  * `info.md` — short Home Assistant Marketplace summary.
  * `docs/ACD.md` and `docs/SDD.md` — architecture and software design.
  * `CHANGELOG.md` — user-visible changes and release date.
