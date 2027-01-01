# Architecture Concept Document (ACD)

**Project:** Austria Smartmeter for Home Assistant  
**Integration domain:** `asm`  
**Repository:** `acdcnow/AustrianSmartMeter-for-Home-Assistant`  
**Version:** `1.6.0-beta.1`  
**Status:** Pre-release  
**Last updated:** 2027-01-01

---

## 1. Purpose and scope

This document describes the architecture of the Austria Smartmeter integration: the
components, the boundaries between them, the runtime flow of a poll and a statistics
import, and the constraints that shaped the design. It is the entry point for
maintainers and contributors who need to change the integration.

The companion [Software Design Document (SDD)](SDD.md) specifies modules, data shapes,
contracts and entity rules. The user-facing documentation is the
[README](../README.md); changes are recorded in the [CHANGELOG](../CHANGELOG.md).

### 1.1 Scope

Covered:

* One Home Assistant integration (`asm`) that reads Austrian energy meter data through
  sixteen configured provider adapters.
* Cloud portals and APIs, local DSMR/P1 customer interfaces, market-price feeds and tariff
  planning.
* Normalisation into the integration reading contract, sensor entities, long-term
  statistics and the Energy dashboard.
* Configuration and options flows, diagnostics and device lifecycle.

Out of scope:

* Changing data in a provider portal or meter. The integration is read-only.
* A provider SDK or a public Python API for other integrations.
* Gas/water values carried inside DSMR M-Bus telegrams.
* Grid operators without a usable customer portal or community-verified adapter (for
  example portals that require market-partner/EDA access).

### 1.2 Audience

Maintainers, contributors, reviewers evaluating integration behaviour, and operators who
need to understand why the integration makes the requests and records the statistics it
does.

---

## 2. Goals and non-goals

### 2.1 Goals

| # | Goal | How it is met |
|---|------|---------------|
| G1 | Support multiple Austrian energy data sources in one integration | Provider factory (`get_client`), one config entry per account/connection |
| G2 | Keep Home Assistant's event loop responsive | All synchronous HTTP, portal and serial work is executed in the HA executor |
| G3 | Present a stable entity contract regardless of provider quirks | Normalised reading dictionaries and provider metadata in `zaehlpunkte()` payloads |
| G4 | Feed the Energy dashboard with correct timestamps | Hourly external statistics for interval data and billed periods for gas |
| G5 | Work within provider rate limits and daily publication rhythms | Per-day caches, rate-limit pauses, re-read windows and bounded history requests |
| G6 | Be diagnosable without leaking credentials | Redacted config-entry diagnostics, safe log messages, hashed identifiers |
| G7 | Support both cloud and local meters | Portal/API clients plus DSMR/P1 and energyLIVE polling paths |
| G8 | Support Salzburg Netz gas meters without breaking electricity load profiles | Gas routing in the Salzburg client, gas sensor and billed-energy statistic |
| G9 | Cover regional grid operators and small white-label portals | Dedicated adapters for Stromnetz Graz, Netz Burgenland, LINZ NETZ and Netz Oberösterreich plus a configurable mein-portal.at host |

### 2.2 Non-goals

* **Multi-account aggregation per entry.** One config entry represents one provider account
  or local connection; multiple accounts are multiple entries.
* **Write operations or control.** The integration never changes contracts, consents or
  meter configurations.
* **Universal gas metering.** Gas support depends on the portal: Salzburg Netz provides
  m³ readings and billed kWh periods, Netz Oberösterreich can provide gas profiles in kWh
  where the portal exposes `GAS_IN_KWH`; DSMR M-Bus gas/water values remain unexposed.
* **Energy-dashboard cost modelling for external statistics.** Home Assistant cannot attach
  entity prices to an external `asm:<metering point>_*` statistic.
* **Supporting every historical provider API revision.** Tolerant parsers handle known
  variations, but an undocumented shape can still yield a warning and no value.

---

## 3. System context

```
                         Home Assistant
        +-----------------------------------------------+
        |  Config flow / Options flow                   |
        |        | creates / updates                   |
        |        v                                       |
        |  Config Entry (provider, credentials, options)|
        |        |                                       |
        |        v                                       |
        |  AustriaSmartMeterCoordinator                 |
        |        |                  |                    |
        |        | sync client      | background import  |
        |        v                  v                    |
        |  Provider adapter    StatisticsImporter        |
        |  (SmartmeterClient)       |                    |
        |        |                  v                    |
        |        |            Home Assistant Recorder     |
        |        |            (external statistics)      |
        |        v                                       |
        |  Sensor platform (entities, diagnostics)      |
        +-----------------------------------------------+
               |                       |
               | HTTP / serial         | Recorder read/write
               v                       v
      Provider portals/APIs       Home Assistant database
      (Wiener Netze, EVN, etc.)
```

The integration sits between Home Assistant and a heterogeneous set of external
contracts:

* **Grid-operator portals and APIs** — Wiener Netze, Netz Niederösterreich (EVN), Salzburg
  Netz, Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich and small operators
  on mein-portal.at or enVIEW portals.
* **Data aggregators and platforms** — energiedaten.at, energyLIVE (smartENERGY), Selectra.
* **Local meter interfaces** — DSMR/P1 serial or network readers.
* **Market prices** — aWATTar (no meter; market data feed).

Every provider is accessed through the same `SmartmeterClient` interface, and every
provider's data is normalised into the same reading model before sensor and statistics
layers see it.

---

## 4. Architectural drivers

| Driver | Architectural consequence |
|--------|---------------------------|
| Providers differ in authentication, transport, data shape and publication cadence | `SmartmeterClient` ABC plus provider-specific adapters and `ProviderFlow` definitions |
| Home Assistant's event loop must not block on network or serial I/O | All client calls happen through `hass.async_add_executor_job`; one async `client_lock` serialises client access |
| Portal data is often daily, late or corrected retroactively | Daily caches, re-read windows, `history_start`, `data_until`, `settles_at`, and a statistics importer that writes real timestamps |
| Providers enforce request quotas and return HTTP 429 | Provider-local caching and throttles, coordinator pause with `Retry-After`, bounded history windows |
| Provider JSON shapes are sometimes undocumented or unstable | Tolerant record lookup, field folding, conservative "no value rather than wrong value" parsing |
| Credentials and personal data must not leak | Unique IDs hash API keys/connection strings; diagnostics redact secrets; warnings log field names rather than values |
| Home Assistant integration APIs change across releases | Explicit compatibility with Home Assistant 2026.9+; `entry.runtime_data`, `ConfigFlowResult`, `DataUpdateCoordinator`, recorder statistics APIs |
| Gas meters have no load profile but still belong to an account | Separate gas route inside the Salzburg client, a m³ sensor and billed-period statistics path |

---

## 5. Key architectural decisions

### DEC-1 — One integration, provider adapters behind a common client contract

**Context.** Austrian meter data is exposed through very different interfaces: ASP.NET
portals, Next.js server actions, public REST feeds, personal API keys, local serial
devices and market-price APIs.

**Decision.** Keep one Home Assistant domain (`asm`) and select the provider in the config
flow. `api/client.py:get_client` constructs the matching `SmartmeterClient` subclass from
entry data. The coordinator, sensor platform and statistics importer never branch on
provider-specific wire formats; they consume the common contract.

**Consequences.** New providers are primarily a new adapter and flow module. Provider
constraints remain encapsulated in the adapter and its cached state.

### DEC-2 — Normalised reading contract between adapters and entities

**Context.** Providers return cumulative registers, daily sums, quarter-hour arrays,
tariffs, prices and gas bills.

**Decision.** Each client returns a list of reading dictionaries with common keys
(`obisCode`, `name`, `wertetyp`, `einheit`, `messwerte`, optional statistics fields and
metadata). `zaehlpunkte()` returns `{"zaehlpunkte": [...]}` records with device and
metering-point metadata. The sensor platform and statistics importer work from these
shapes.

**Consequences.** The sensor platform can map units, device classes and state classes
uniformly. Provider quirks stay in adapters; diagnostics can expose the normalised last
payload.

### DEC-3 — Coordinator owns polling, serialisation and background work

**Context.** Provider clients are synchronous and hold session state. Home Assistant sensors
must update asynchronously, and long history imports must not block a poll.

**Decision.** `AustriaSmartMeterCoordinator` extends `DataUpdateCoordinator`. It logs in when
needed, reads metering points, reads each point's historical/current data, and starts a
`StatisticsImporter` task in the background for readings carrying statistic information.
An `asyncio.Lock` serialises the synchronous client between polls and history reads.

**Consequences.** Sensors receive a single coordinator snapshot. Statistics work does not
delay entity updates. Errors in one metering point's historical read are logged, keep that
point's previous readings and leave the rest of the poll usable; the snapshot records
`last_error` and `last_error_at` for diagnostics, and the next successful read clears them.

### DEC-4 — Real timestamps through external long-term statistics

**Context.** Portals publish late and may correct previous days. Recording values at poll
time on an entity would put values at the wrong hour and lose history imported before the
integration was installed.

**Decision.** Readings that represent interval energy carry `statistic_id`, `intervals`
and `history_start`. `StatisticsImporter` writes them as external `asm:<metering point>_*`
statistics with real timestamps, summing complete hours. Sensors with a `statistic_id`
receive `state_class = None` so Home Assistant does not compile duplicate entity
statistics. Gas billing periods use a separate `billed_periods` path, booked at the end of
each period.

**Consequences.** The Energy dashboard reads consistent hourly or billing-period data.
External statistic costs cannot be modelled in the Energy dashboard.

### DEC-5 — Provider-specific config and options flow via mixins

**Context.** Credentials and extra setup steps vary: portal logins, API keys, DSMR port and
decryption key, Salzburg metering-point checkboxes and settings, Selectra questionnaire.

**Decision.** `ConfigFlow` and `OptionsFlow` handle common steps and the credential check
pipeline. Provider modules in `flows/` define a `ProviderFlow` (schema, entry data, unique
ID, check, options) and optional flow mixins for extra steps. `flows/__init__.py` registers
all providers.

**Consequences.** Adding provider-specific UI does not duplicate the shared error handling,
unique-ID logic or reload behaviour.

### DEC-6 — Daily caches, re-reads and bounded history

**Context.** Portals update once a day and often limit how often a period may be queried.
Some providers can return placeholder values before corrected values.

**Decision.** Providers cache daily or time-window responses where the API allows it (for
example Salzburg profile periods, equipment details, readings and consumption rows).
Salzburg's electricity path re-reads a configurable window (`reread_days`, 2–14 days) and
imports a configurable history range (`none`, `month`, `year`, `maximum`), reading history
in manageable chunks. When the re-read window holds no record (for example a holiday
publication pause), the client falls back to the last 14 days so the newest published day
stays visible. A poll result that lacks yesterday before the 12:00 Vienna publication close
is cached only until 12:00 and re-read once after it. Salzburg limits a statistics import
run to four history chunks and continues on the next poll, leaving room within the daily
request quota. Missing hours hold the import back for up to seven days before a gap is
skipped.

**Consequences.** Polling a portal at short intervals does not multiply API requests.
Corrected late data reaches statistics on the next poll. Historical reads cost more
requests only for missing periods, and a multi-year first import spreads over several
polls instead of exhausting the daily quota and blanking polls behind a 429 pause.

### DEC-7 — Rate-limit handling as an explicit pause

**Context.** Several providers refuse requests temporarily with HTTP 429 and may send
`Retry-After`. Repeating a refused poll immediately burns quota and can cause repeated
log noise.

**Decision.** Provider clients map rate limits to `SmartmeterRateLimitError` or an internal
throttle state. The coordinator pauses the update interval for `Retry-After` (default 15
minutes, capped at six hours) and resumes the configured interval after a successful poll.
Salzburg also keeps per-category/per-metering-point pauses and waits out short retries.

**Consequences.** Polls stay within provider quotas. A long pause temporarily overrides the
configured scan interval without rewriting the user's options.

### DEC-8 — Tolerant parsing with conservative failure

**Context.** Several provider endpoints are undocumented or change shape; especially
Salzburg Netz JSON, energiedaten.at records and mein-portal.at RSC payloads.

**Decision.** Adapters use case/space/umlaut-insensitive field lookup, multiple envelope
strategies, flexible date/timestamp parsing and defensive numeric conversion. If a shape
cannot be recognised, the adapter returns no value and logs a warning rather than
guessing. Required fields are validated before publishing a reading.

**Consequences.** Minor API shape changes can keep working. Unknown shapes fail visibly in
logs without corrupting statistics.

### DEC-9 — Dedicated gas path without changing electricity load profiles

**Context.** Salzburg Netz gas meters (`AT900…`, `Sparte: Gas`) have no electricity load
profile. Sending them to `profile_eg`/`profile` with `ZP` returns HTTP 400.

**Decision.** The Salzburg client detects gas points by identifier prefix and contract
`Sparte`. Gas points bypass load-profile endpoints and use customer-wide `/readings` and
`/consumption` answers (no `ZP`), cached once per day and filtered by metering point.
Meter readings become a m³ `Gas Meter Reading` sensor. `consumption` rows become
`billed_periods` in a statistic-only reading imported as
`asm:<metering point>_gas_energy`.

**Consequences.** Electricity load-profile code stays intact. Gas points get a sensor and
Energy dashboard statistic without daily load-profile requests.

### DEC-10 — Local DSMR support loaded on demand

**Context.** DSMR support depends on `dsmr-parser` (and `serialx`); not every user needs a
local serial interface. Loading those packages must not break other providers.

**Decision.** `client_dsmr.py` is imported lazily inside `get_client` for the DSMR provider.
DSMR version metadata and serial settings live in a dependency-light `dsmr_versions.py`.
The adapter translates the meter's cumulative registers and instantaneous power into the
common reading contract and uses the version-specific baud rate/framing.

**Consequences.** Other integrations/tests do not require serial libraries. The P1 port is
opened with the correct settings for the selected meter dialect; only one process may open
the port.

### DEC-11 — Safe diagnostics and device lifecycle

**Context.** Debugging a user's setup requires config-entry data and coordinator state, but
credentials and personal data must not leak.

**Decision.** `diagnostics.py` redacts API keys, tokens, usernames, passwords, encryption
keys and OAuth client credentials (`client_id`, `client_secret`) before returning entry
data and last payload. Log messages mask secrets and provider identifiers; Wiener Netze
logs name status codes and field names only. Devices are created per metering point/Anlage
and can be deleted only when the entry no longer reads that identifier.

**Consequences.** Users can share diagnostics for support. Removed/unticked metering points
leave deletable devices rather than stale permanently registered devices.

### DEC-12 — Regional adapters share normalised reading builders

**Context.** Stromnetz Graz, Netz Burgenland, LINZ NETZ and Netz Oberösterreich each
publish different JSON, HTML/CSV or token-based portal protocols, yet the sensor and
statistics layers must receive identical reading shapes. Many small network operators
share the same white-label mein-portal.at application with different host names.

**Decision.** Regional adapters are separate `SmartmeterClient` subclasses that build
readings through the shared `api/reading_builders.py` helpers. Daily-only fallbacks carry
no `statistic_id` and no intervals, so they cannot invent hourly distributions. The
generic mein-portal provider validates and normalises a user-entered `*.mein-portal.at`
host and reuses `MeinPortalClient` with per-instance branding. All new adapters are
tested with mocked HTTP fixtures only.

**Consequences.** Portal-specific authentication and parsing stay isolated, long-term
statistics remain consistent across providers, and adding another white-label small
operator needs no new adapter. A portal redesign fails visibly with a query error rather
than writing wrong values; daily-only meters need 15-minute opt-in for the Energy
dashboard.

### DEC-13 — Re-authentication and configurable regional options

**Context.** Portal passwords change, and removing an entry to re-enter credentials loses
its entity IDs, options and history association. Regional accounts can contain several
metering points and need a balance between fresh corrections and history depth.

**Decision.** The shared config flow implements Home Assistant's re-authentication step.
`ProviderFlow` exposes hooks for the re-auth schema, updating existing entry data and
checking the new credentials; a successful re-auth updates the entry and reloads it while
preserving options and statistics. `RegionalFlow` adds shared options for metering-point
selection, re-read days, history depth and, for white-label providers, the portal address.
The clients consume the same helpers from `api/reading_builders.py`.

**Consequences.** Password changes keep entities and statistics; multi-meter accounts can
hide unwanted points without deleting devices permanently; history imports stay bounded and
portal-specific limits remain the upper bound.

### DEC-14 — Wiener Netze portal and official API modes

**Context.** The Wiener Netze portal returns quarter-hour `bewegungsdaten`, supports an
active energy-community split and has an optional official developer API. Its web portal
was initially read with a minimal login and a fixed three-year `METER_READ` query per poll.

**Decision.** `WienerNetzeClient` reads the public app-config at runtime, logs in with PKCE
and refresh tokens, caches contracts/metadata/bewegungsdaten, validates returned metering
points, selects the active duplicate contract and reads a short cumulative window by
default. Quarter-hour values (`V002`/`E002`) drive hourly statistics; empty quarter-hour
values fall back to a sensor-only daily reading. Active `eagTeilnahmen` add statistic-only
grid/community readings (`G001`/`U001`, `V002-G001`, `E002-U001`, clamped). An optional
`WienerNetzeOfficialClient` (`auth_mode: official`, preview) uses OAuth2 client credentials
and `x-Gateway-APIKey`. Both modes share the `RegionalFlow` options and re-authentication.

**Consequences.** Existing portal entries and cumulative sensors keep working. The Energy
dashboard can use hourly quarter-hour statistics and, for community members, grid/community
split statistics without daily/quarter-hour double counting. The portal remains the
recommended default; the official API is isolated and clearly marked preview.

---

## 6. Runtime architecture

### 6.1 Setup and first refresh

1. `async_setup_entry` constructs `AustriaSmartMeterCoordinator`, which builds the provider
   client from `entry.data` merged with `entry.options`.
2. `async_config_entry_first_refresh` runs.
3. If needed, the client logs in (provider-specific authentication). `zaehlpunkte()`
   returns the configured/discovered metering records.
4. `consumptions()` is optionally called for ready-made daily statistics.
5. For each metering point, `historical_data(zaehlpunktnummer)` supplies readings.
6. The sensor platform receives the coordinator's data and creates:
   * main sensors from reading dictionaries with an `obisCode`;
   * diagnostic entities from metadata keys;
   * statistic sensors from ready-made statistics (for example yesterday consumption).
7. If any reading carries `statistic_id`/`intervals` or `billed_periods`, the statistics
   importer runs in the background after the poll.

### 6.2 Poll cycle

```
Coordinator._async_update_data()
  -> acquire client_lock
  -> login if not logged in / session expired
  -> contracts = client.zaehlpunkte()
  -> consumption stats = client.consumptions()
  -> for each metering point:
        info = metadata
        readings = client.historical_data(zp)
  -> release lock
  -> pause/resume interval on rate limit
  -> schedule background statistics import
  -> schedule settle refresh if readings carry settles_at
  -> return data snapshot to sensors
```

Provider errors are mapped:

* `SmartmeterLoginError` → `ConfigEntryAuthFailed` (re-authentication);
* `SmartmeterRateLimitError` → pause interval and `UpdateFailed`;
* other `SmartmeterError` → `UpdateFailed`;
* unexpected exceptions are logged and become `UpdateFailed`.

A failure while reading one metering point's `historical_data` is caught inside
`_async_read_portal` and logged, leaving the point's info and other points intact. The
point keeps its previous readings, and `last_error` / `last_error_at` are stored in the
snapshot for diagnostics until a later poll succeeds. An empty reading list also keeps the
previous readings.

### 6.3 Settle refresh

Some providers publish a day only after a later publication time (for example E-Werk
Gösting/Stadtwerke Amstetten: settled at 12:00 on the following day; Salzburg Netz and
Wiener Netze: published around the next day up to 12:00). A reading can carry `settles_at`. The
coordinator schedules one refresh at the earliest `settles_at` plus five minutes,
regardless of the scan interval, so held-back values are fetched promptly. Salzburg
readings that still lack yesterday before 12:00 carry `settles_at` at 12:00 Vienna, which
also matches the publication-aware poll cache reopening at that time.

### 6.4 Options changes

`entry.add_update_listener` reloads the entry after options are saved. Provider clients are
recreated from merged `entry.data`/`entry.options`; the new scan interval and any
provider-specific options (for example Salzburg `reread_days`/`history`) take effect.

### 6.5 Statistics import flow

`StatisticsImporter` accepts the poll snapshot asynchronously:

* It guards against overlapping imports and missing recorder.
* For each metering point, it processes readings with `error` first, then billed-period
  readings, then interval readings.
* Interval readings load the last stored hour, read missing history in month chunks within
  the history window (at most `history_reads_per_import` per run when the client sets it,
  e.g. four for Salzburg; the next poll resumes), compare poll hours with stored hours,
  correct changed/missing hours, hold or skip gaps, and write hourly `StatisticData`
  batches.
* Billed gas readings merge stored rows with newly listed periods, book each period at noon
  Vienna on its last day (subsequent periods ending the same day use following hours), and
  rewrite cumulative rows.
* Failures are logged and retried with the next poll without corrupting existing data.

---

## 7. Provider architecture summary

| Provider | Transport / auth | Primary data | Special architecture |
|----------|------------------|--------------|----------------------|
| Wiener Netze | Portal login (PKCE + refresh, runtime app-config) or official OAuth2 client credentials (preview) | Cumulative sensors; quarter-hour/hourly statistics; EEG grid/community split; daily fallback | Cached contracts/metadata/bewegungsdaten, masked logs, 401/403 retry, 429 pause, three-year floor, four history reads per poll |
| Netz Niederösterreich (EVN) | ASP.NET JSON login, session cookie | Daily consumption and energy-community split | Never requests current day; `context=2`; handles empty login body |
| energiedaten.at | REST API key (`X-API-Key`/Bearer) | Daily aggregated interval data in Wh | Reads a multi-day window, prefers total `G.01` over `P.01`, cursor pagination |
| energyLIVE | API key (`X-API-KEY`) | Cumulative Wh + instantaneous W | Device/measurement discovery cached for six hours; gateway ignored |
| DSMR / P1 | Local serial / `socket://` | Cumulative registers + instantaneous power | Lazy import, version-specific serial settings, encrypted telegrams via dsmr-parser |
| aWATTar | Public REST | Day-ahead market price (ct/kWh) | No meter; one response serves all price sensors; fair-use caching |
| Selectra | Bearer token | Tariff price bands (ct/kWh) | Questionnaire qualification; prices cached until `next_update`; quota aware |
| Salzburg Netz | POST-only API key + GPNR | 15-minute load profiles + gas readings/bills | Checkbox metering points, tolerant JSON, publication-aware per-day caches, 14-day fallback, kept readings on errors, throttle pauses, four history reads per poll, gas route |
| Stromnetz Graz | Portal JSON API, JWT login | 15-minute consumption; daily fallback | `readingsAvailableSince` rounding, 31-day request chunks, opt-state routing |
| Netz Burgenland | enVIEW API, linked-account tokens | 15-minute/daily consumption and feed-in | Token refresh, multi-account/multi-meter discovery, value-identifier classification |
| LINZ NETZ | Keycloak SSO + JSF page/CSV export | Quarter-hour consumption; daily fallback | Portal form flow, CSV parsing with DST fold, stable portal-change error codes |
| Netz Oberösterreich | Keycloak OIDC PKCE + JSON API | 15-minute consumption; gas kWh profiles | Dashboard/pod detail discovery, CSRF token from session cookie, 7-day re-read |
| E-Werk Gösting | mein-portal.at Next.js login | Latest settled day + interval statistics | RSC payloads, action-ID discovery, 30-day request windows |
| Stadtwerke Amstetten | Same mein-portal platform | Same as E-Werk Gösting | Thin subclass with provider branding/portal URL |
| mein-portal.at (generic) | Same white-label platform, configurable host | Same as E-Werk Gösting | Host validation/normalisation in the flow; per-instance provider branding |
| enVIEW portal (generic) | IDSpecto enVIEW API, configurable host | 15-minute/daily consumption and feed-in | Host validation/normalisation; reuses the Burgenland enVIEW client with operator branding |

Detailed provider contracts and module-level data shapes are in the [SDD](SDD.md).

---

## 8. Quality attributes and constraints

### 8.1 Reliability and correctness

* Numeric parsing accepts decimal commas, thousands separators and units; invalid values
  are skipped rather than coerced to zero.
* Complete-hour checks prevent partial hours from entering long-term statistics.
* Corrections and re-reads are idempotent; duplicate periods/intervals are deduplicated by
  timestamp.
* Provider-specific windows avoid asking for dates beyond API limits (Wiener Netze and
  Salzburg three-year floor, Gösting 30-day QH window, NÖ never current day, Graz 31-day
  chunks, Netz OÖ 12-month history floor).
* Wiener Netze daily fallbacks never carry `statistic_id`, and a cumulative reading is
  suppressed when the same OBIS is emitted as an interval/daily reading in the same poll.

### 8.2 Performance and rate limits

* Synchronous clients run in the HA executor; no blocking I/O on the event loop.
* Multiple metering points share customer-wide responses where the API allows (Salzburg
  daily rows; aWATTar price response; energyLIVE discovery caches).
* Poll intervals: portals default 360 minutes, minimum 60; live providers poll in seconds,
  default still 360 minutes until user changes it, minimum 10.
* HTTP 429 pauses scan intervals and provider-local categories; history reads are chunked
  and, for Wiener Netze and Salzburg, capped per poll so a first import leaves request
  headroom for polls.
* Wiener Netze caches contracts, profile metadata, bewegungsdaten and consumption stats and
  reads a short cumulative window by default instead of three years of `METER_READ` every
  poll.
* A metering point read that fails or returns nothing keeps the previous readings, so a
  transient refusal or publication pause does not blank sensors.

### 8.3 Security and privacy

* API keys/tokens/passwords/OAuth client secrets are redacted from diagnostics and masked
  in logs; Wiener Netze logs never include tokens or client secrets.
* Unique IDs for API-key/connection providers and the Wiener Netze official client ID are
  hashed rather than embedding secrets.
* Gas/meter warning logs name response field names, not personal values.
* Integration never writes to provider portals.

### 8.4 Compatibility and maintainability

* Home Assistant 2026.9 or newer; config entry version 1; manifest version `1.6.0-beta.1`
  (pre-release).
* Provider flows and clients are separate modules; tests cover flows, intervals, clients,
  gas parsing/statistics, statistics history and mocked regional portal flows.
* Documentation set: README (user), ACD (architecture), SDD (design), CHANGELOG (release
  history), info.md (HACS/Marketplace summary).

---

## 9. Known limitations and risks

| Risk / limitation | Impact | Mitigation |
|-------------------|--------|------------|
| Undocumented provider JSON/portal shapes (Wiener Netze, Salzburg, mein-portal, Graz, Burgenland, LINZ NETZ, Netz OÖ) | Shape changes can yield empty readings, warnings or a stable portal-change error | Tolerant field lookup, field-name logging, focused mocked tests and fake fixtures; no live credentials in tests |
| Official Wiener Netze developer API preview | Reference API description was not live-tested everywhere; units/endpoints may differ | Optional `auth_mode: official`, documented preview wording, tolerant parsing/unit conversion, mocked tests, portal login default |
| API quotas (Salzburg, Selectra, energiedaten.at, energyLIVE, regional portals) | Repeated polls could exhaust quota | Daily/time-window caches, bounded history, rate-limit pauses, quota-aware Selectra cache |
| External statistics costs | Energy dashboard cannot attach entity prices to external statistics | Documented; users select external statistic as source without costs |
| Local DSMR port exclusivity | Two processes opening the P1 port cause no telegram | Documented: do not run HA's own DSMR integration against the same port |
| Gas support depends on portal profiles | Salzburg gas offers m³ readings/bills; Netz OÖ gas offers kWh profiles where exposed; other portals and DSMR M-Bus gas are not universal | Documented per provider; daily-only or missing gas profiles are not imported as invented statistics |
| Daily-only portal fallback | Without 15-minute opt-in, a meter has a sensor but no Energy dashboard statistic | Documented opt-in steps; daily readings deliberately carry no `statistic_id` |
| HA test harness depends on Unix modules | Full suite cannot run natively on Windows | README documents Linux requirement; client tests can run with plugin disabled/validation stubs |
| Configuration reloads on option change | Poll cycle restarts | Accepted; options are rare and reload keeps state consistent |

---

## 10. Related documents

* [Software Design Document (SDD)](SDD.md) — modules, contracts, data model and test map.
* [README](../README.md) — installation, provider setup, sensors, Energy dashboard and
  troubleshooting.
* [CHANGELOG](../CHANGELOG.md) — release history, including 1.5.0 gas support, the
  1.5.1-beta.1/1.5.1-beta.2 provider and UX additions, the 1.5.1-beta.3 Salzburg
  reliability fixes and the 1.6.0-beta.1 Wiener Netze improvements.
* [info.md](../info.md) — short Marketplace/HACS summary.
