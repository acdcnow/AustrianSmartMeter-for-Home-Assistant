# Changelog

All notable changes to the **Austria Smartmeter** integration are documented in this
file. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

The current line requires **Home Assistant 2026.12** or newer.

## [1.6.1] - 2027-01-01

### Changed

* **Minimum Home Assistant version raised to `2026.12.0`** in `hacs.json`, `README.md`,
  `info.md`, `docs/ACD.md`, and `CHANGELOG.md`.
* **Home Assistant Marketplace alignment:** added `"categories": ["energy.meters_monitoring"]`
  to `manifest.json`, configured GitHub repository topics for Marketplace validation, and
  replaced legacy HACS wording across documentation and CI with **Home Assistant
  Marketplace**.

### Fixed

* **Hassfest requirement compatibility:** switched `manifest.json` requirements to minimum
  version constraints (`dsmr-parser>=1.12.0`, `lxml>=6.1.3`) matching Home Assistant 2026.12
  Core dependencies.
* **Hassfest translations and brand assets:** removed HTML-like angle-bracket placeholders
  and hardcoded `https://` URLs across `strings.json` and all 5 translations (`de`, `en`,
  `es`, `fr`, `it`), and removed duplicate `brand/dark_logo*.png` images identical to the
  light logos.
* **Test suite migration:** migrated `requirements_test.txt`, `tests/conftest.py`, and all
  test modules from the deprecated `pytest-homeassistant-custom-component` package to
  Home Assistant's official `pytest-homeassistant==2026.12.3` (with `habluetooth<10.0.0`).

## [1.6.0] - 2027-01-01

Full release promoting all changes from `1.5.1-beta.1` through `1.6.0-beta.1` (Wiener Netze
quarter-hour data, energy-community split, options and official API preview; Salzburg Netz
reliability fixes; regional portal providers for Stromnetz Graz, Netz Burgenland, LINZ NETZ,
Netz Oberösterreich, `mein-portal.at` and `enVIEW`; and re-authentication flows), plus the
following hardening fixes:

### Added

* **GitHub Actions CI workflow** (`.github/workflows/ci.yml`) running `pytest` on Python
  3.14, Home Assistant **Hassfest** validation, and **Home Assistant Marketplace**
  validation on pushes and pull requests.
* **Client session cleanup on unload.** `SmartmeterClient.close()` closes any persistent
  `requests.Session`, and `AustriaSmartMeterCoordinator.async_shutdown()` invokes it in the
  executor when an entry unloads or reloads.

### Fixed

* **Pinned `lxml` requirement** in `manifest.json` and `requirements_test.txt`.
* **Tightened diagnostics PII redaction.** Diagnostics now also redact `gpnr`, `postcode`,
  customer/address fields inside `coordinator.data` (`geschaeftspartner`, `adresse`,
  `address`, `strasse`, `hausnummer`, `stiege`, `tuer`, `postleitzahl`, `ort`), and any
  username or GPNR embedded in `entry.title`, while keeping `last_error` and metering point
  keys intact.

### Tests and documentation

* Added unit tests in `tests/test_diagnostics_and_cleanup.py` covering diagnostics PII
  redaction and client session cleanup on shutdown.
* Updated `README.md`, `info.md`, `CHANGELOG.md`, and `docs/ACD.md` for the `1.6.0` full
  release.

## [1.6.0-beta.1] - 2027-01-01

### Added

* **Wiener Netze quarter-hour data and long-term statistics.** The portal client reads the
  quarter-hour `bewegungsdaten` series (`V002` consumption, `E002` feed-in) using the
  portal's `zaehlwerke` role metadata, imports complete hours as `asm:<metering point>_consumption`
  and `asm:<metering point>_production`, and falls back to a sensor-only daily reading when
  quarter-hour values are empty. Cumulative consumption/feed-in sensors remain available.
* **Wiener Netze energy-community split.** Active `eagTeilnahmen` are detected from
  `zaehlwerke`; grid residual (`G001`/`U001`) and community share (`V002 - G001` /
  `E002 - U001`, clamped to zero) are imported as statistic-only readings
  `asm:<metering point>_grid` / `_eeg` and `_production_grid` / `_production_eeg` without
  mixing daily and quarter-hour values.
* **Optional official Wiener Netze developer API auth mode** (`auth_mode: official`,
  preview): OAuth2 client credentials plus `x-Gateway-APIKey`, `$rootArray` metering point
  discovery and `METER_READ` / `DAY` / `QUARTER_HOUR` readings. Portal login remains the
  default.
* **Wiener Netze options and re-authentication.** Metering point selection, re-read days,
  history depth and scan interval are editable; re-authentication updates portal or OAuth
  credentials while keeping options and statistics.

### Fixed

* **Wiener Netze request URL and runtime configuration.** API paths preserve the `/1.0`
  version segment; URLs, gateway keys and Keycloak settings are read from the public
  app-config at runtime with safe fallbacks.
* **Wiener Netze session and error handling.** Requests use timeouts; token refresh and one
  re-login retry on HTTP 401/403, HTTP 429 mapped to `SmartmeterRateLimitError` with
  `Retry-After`, and status/error mapping for 400/404/5xx. Logs mask identifiers and never
  contain tokens, passwords or client secrets; diagnostics redact `client_id` and
  `client_secret`.
* **Wiener Netze polling efficiency and fail-safety.** Contracts, metering-point metadata,
  bewegungsdaten and consumption statistics are cached; duplicate metering points prefer the
  active contract; response metering-point numbers are validated; the default poll reads a
  short window instead of three years of `METER_READ` on every poll; a failed grid/community
  role does not break the total reading; publication-aware `settles_at` refreshes at noon
  while yesterday is missing; `data_until` powers the **Latest Data** sensor.
* **Wiener Netze device names** use `customLabel` (`zaehlpunktName`) and expose the
  `QUARTER_HOUR` granularity in the device model.

### Tests and documentation

* New mocked Wiener Netze client, flow, options, diagnostics and recorder/statistics tests;
  no live credentials are used. Full suite passes with 307 tests.
* README, `info.md`, ACD and SDD document the Wiener Netze data modes, options, statistics,
  Energy dashboard choices and official API preview.

## [1.5.1-beta.3] - 2027-01-01

### Added

* Salzburg electricity readings now carry `data_until` (end of the newest quarter hour), so
  the **Latest Data** diagnostic sensor shows how far the data reaches.

### Fixed

* **Salzburg Netz: empty readings after a publication pause (issue #20).** A re-read window
  that holds no record at all (for example over a holiday when Salzburg Netz publishes
  nothing for several days) now falls back to the last 14 days, so the sensors keep showing
  the newest published day instead of becoming empty. The fallback days are included in the
  reading's `history_start`, so the statistics import accepts them even with
  `history: none`.
* **Salzburg Netz: new days appear after the publication window.** A poll before 12:00 that
  still lacks yesterday is cached only until 12:00 Vienna and refreshed afterwards; the
  reading carries `settles_at` at 12:00 so the coordinator schedules the refresh. A result
  cached before noon no longer hides the new day until the next day.
* **Salzburg Netz: failed or empty polls keep the last readings.** When a metering point's
  read fails with a `SmartmeterError` (for example an HTTP 429 pause) or returns no
  readings, the coordinator keeps the previous readings and records `last_error` /
  `last_error_at` in the entry diagnostics; a successful poll clears the error.
* **Salzburg Netz: a three-year first import no longer exhausts the daily request limit.**
  History reads stop after four chunks (about 12 months) per poll and continue with the
  next poll, so `history: maximum` does not trip the API's ~25 requests per 24 hours and
  leave polls empty behind a 429 pause.

## [1.5.1-beta.2] - 2026-12-29

### Added

* **Configurable enVIEW portal provider** (`enview_portal`). Small grid operators using
  an IDSpecto enVIEW customer portal can be added by entering the portal address; the
  existing enVIEW client is reused with the operator's host and branding, and the address
  is validated and normalised.
* **Re-authentication flow.** When a portal rejects the stored credentials, Home Assistant
  now offers to re-authenticate the existing config entry instead of showing an update
  error until the entry is removed and added again. Existing options and statistics are
  preserved; Selectra re-authenticates with a new token only.
* **Options for the regional providers.** Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz
  Oberösterreich, E-Werk Gösting, Stadtwerke Amstetten, mein-portal.at and enVIEW can
  select metering points, configure the re-read window and history depth, and change the
  portal address for the configurable white-label providers.
* **Shared history and selection helpers** in `api/reading_builders.py`; the clients now
  accept `reread_days`, `history` and `metering_points` from entry options.
* **Tests for re-authentication, regional options, metering-point selection, history
  builders and the coordinator/recorder statistics path.** Daily-only fallback readings
  are verified to stay out of the long-term statistics.

### Changed

* `LINZ NETZ` metering-point metadata no longer exposes the portal username.
* Regional providers default to a one-year first statistics import (bounded by the portal
  history boundary) while the poll window remains adjustable.
* README, `info.md`, ACD and SDD document the enVIEW portal, re-authentication and the new
  options.

## [1.5.1-beta.1] - 2026-12-29

### Added

* **Stromnetz Graz** (`stromnetz_graz`). Unofficial web-portal client with JWT login,
  installation and meter-point discovery, `readingsAvailableSince` handling, quarter-hour
  readings after opt-in (`asm:<meterPointID>_consumption`) and a daily sensor fallback for
  `OptMiddle` meters.
* **Netz Burgenland** (`netz_burgenland`). enVIEW portal client with linked-account
  discovery, bearer-token refresh, 15-minute and daily consumption/feed-in series
  (`asm:<metering point>_consumption` / `_production`) and multi-meter support.
* **LINZ NETZ** (`linz_netz`). Keycloak/JSF portal client that downloads the CSV export,
  parses quarter-hour values including the repeated October hour, falls back to daily
  values and reports portal changes with a stable step name.
* **Netz Oberösterreich** (`netz_oberoesterreich`). eService client using the Keycloak
  OpenID Connect authorization-code flow with PKCE, dashboard and POD detail discovery,
  consumption profile requests (electricity and `GAS_IN_KWH` gas profiles), interval
  statistics and a daily/hourly sensor fallback.
* **Configurable mein-portal.at provider** (`mein_portal`). Other small grid operators on
  a `*.mein-portal.at` portal can be added by entering the portal address; the address is
  validated and normalised, and the existing white-label client is reused with the
  operator's branding.
* **Shared reading builders** (`api/reading_builders.py`) for the normalised reading
  contract, complete-day totals and long-term statistic IDs.
* **Mocked client and flow tests** for all new providers and the configurable mein-portal
  client. No live portal credentials are used.

### Changed

* `PROVIDER_STROMNETZ_GRAZ` is now registered in `PROVIDERS` and `PROVIDER_FLOWS`.
* Config and options translations include the `portal_host` field and `invalid_host`
  error in all languages.
* README, `info.md`, ACD and SDD document the new providers beyond the 1.5.0 release.

## [1.5.0] - 2026-12-29

### Added

* **Salzburg Netz gas metering points (issue #19).** Gas metering points (`AT900…`) are
  no longer sent to the electricity load-profile endpoints, which refused them with HTTP
  400. The integration reads the customer-wide `readings` and `consumption` categories once
  a day, filters rows by metering point, exposes a **Gas Meter Reading** sensor in m³ with
  the latest bill as attributes, and imports every billed gas period in kWh as the
  long-term statistic `asm:<metering point>_gas_energy` (Gas Consumption) for the Energy
  dashboard.
* **Documentation set.** New interactive README with topic navigation, refreshed
  `info.md`, and new [Architecture Concept Document](docs/ACD.md) and
  [Software Design Document](docs/SDD.md).

## [1.4.0] - 2026-12-04

### Added

* **Netz Niederösterreich reports the energy community split (issue #17).** A meter in an
  energy community is answered with its total consumption (`meteredValues`), the
  remaining grid usage (`gridUsageLeftoverValues`) and the community coverage
  (`selfCoverageValues`). The portal's total remains the *Daily Consumption* sensor; the
  split is reported as *Daily Grid Consumption* and *Daily Energy Community Consumption*,
  both in Wh as daily values. The documentation states that either the total or the two
  split sensors belong in the Energy dashboard, never all three.

### Changed

* **Netz Niederösterreich never requests the current day.** The portal publishes a day
  only after it has ended and adds the energy community split later still, so a request
  for today, or for a later date, reads the newest complete day instead.
* **The README describes installation through the Home Assistant Marketplace**
  (2026.11 and newer) and uses a factual style without decorative icons or badges.

### Fixed

* **The energy community values are no longer discarded.** The client summed only
  `meteredValues` and ignored the two split arrays; meters in an energy community now
  receive all three readings.

## [1.3.0] - 2026-11-24

### Added

* **A scan interval in seconds for the providers whose meter pushes its values.**
  energyLIVE and the DSMR customer interface are now polled in **seconds** (options form:
  *Update Interval (seconds)*, minimum 10); the portals keep minutes with a 60-minute
  floor. A stored interval is never reinterpreted in the other unit: an entry that had
  minutes keeps the interval it had (6 hours by default) until it is changed in the
  options.
* **HTTP 429 handling.** A provider that refuses a poll because too many requests arrived
  is left alone for the pause its `Retry-After` names - 15 minutes when the answer names
  none, at most 6 hours. The next successful poll returns to the configured interval.

### Changed

* **An energyLIVE poll costs one request per metering device.** The device list, the
  device details and the measurement keys are cached for six hours instead of being
  re-read on every poll (three requests per device), and a device that reports no energy
  or power register - the gateway that only forwards the interface's data - is not asked
  for readings at all. A 404 on a reading drops the cache, so a re-paired device is found
  again with the next poll.

### Fixed

* **The DSMR / P1 port is opened at the meter's own baud rate and framing.** Every port
  was opened at serialx's default of 9600 8N1, so the Austrian Sagemcom T210-D-R (115200
  8N1) never answered and its setup failed with *No DSMR telegram from /dev/ttyUSB1 within
  30 seconds*. The settings now follow the DSMR version and mirror dsmr-parser's own
  `SERIAL_SETTINGS`: 115200 8N1 for DSMR 5 and every later dialect (including Q3D and the
  T210-D-R), 115200 7E1 for DSMR 4/4+, 9600 7E1 for DSMR 2.2. A new **Baud rate** field
  of the DSMR setup keeps *Automatic* by default and lets a converter or an unusual meter
  override the speed.
* **A local interface no longer fails with "check your internet connection".** A DSMR
  setup that cannot reach its port shows a hint about the port, the cable and the baud
  rate, and the *no telegram* message itself names the baud rate that was tried.
* **A throttled energyLIVE answer no longer looks like a revoked API key.** A 403 that
  names a pause (`Retry-After`) or reports `X-RateLimit-Remaining: 0` is treated as a
  rate limit, so it does not start a reauthorisation flow.
* **Stadtwerke Amstetten has its own flow module.** The provider added in #14 was missing
  `flows/stadtwerke_amstetten.py`, which `test_every_provider_has_its_flow` asserts (the
  generic portal login worked through the fallback); it now follows the same pattern as
  E-Werk Gösting.

## [1.2.2] - 2026-10-23

### Added

* **Salzburg Netz imports its load profile into the long-term statistics.** The 15-minute
  values are summed per hour and written with their real timestamps, so a day that the
  operator publishes late (once a day, between 10:00 and 12:00) appears in the Energy
  dashboard at the right time instead of at poll time. The first import covers one year of
  history, three months per request and metering point.

### Fixed

* **Salzburg Netz waits after HTTP 429.** A refused request pauses its category for six
  hours - ending just before the next scheduled poll - instead of being repeated, and a
  short `Retry-After` is waited out before the request is sent again.

## [1.2.1] - 2026-10-10

### Fixed

* **energiedaten.at returned no readings (issue #6).** The adapter sent an `obis_codes[]`
  filter that the documented data endpoint does not have, and asked for one hard-coded day
  per poll. A poll now reads the last seven days in one request — `from`, `to` and the
  `order` parameter the platform's own Home Assistant integration sends — follows the
  `is_truncated`/`next_cursor` pagination of the server's record cap, selects the OBIS
  codes client-side, and reports the newest day that actually carries readings. A grid
  operator that delivers a day late no longer leaves the sensors empty.
* **The Netz Niederösterreich login (issue #5).** The portal answers
  `POST /orchestration/Authentication/Login` with HTTP 200 and an *empty* body while it
  sets the session cookie. Requiring JSON of that body made every setup attempt fail with
  `returned a non-JSON response (HTTP 200): ''`. HTTP 200 is now accepted as the success
  it is; only a non-200 status, a 401/403 or an explicit `{"success": false}` is a failed
  login.
* An unauthenticated data call is reported as a credentials problem instead of a
  connection problem, so the config flow shows *invalid authentication* where it used to
  show *could not connect*.
* The Netz Niederösterreich metering point endpoints are asked with `context=2`, the
  context both independent third-party clients of this portal use (`5` was not).
* A Netz Niederösterreich meter that is in an energy community no longer has its own
  record and its community records summed up together, which counted the same energy
  twice.

### Changed

* The **newest day** is reported for `energiedaten.at` instead of a fixed "yesterday",
  and each reading carries the day it belongs to (`day`, `period_from`, `period_to`).
* **`energiedaten.at` reads one OBIS code per register**, preferring the meter-wide total
  (`G.01`) over the grid figure (`P.01`) — as the platform's own analyses do — instead of
  the other way round. The two are never added up.
* A "no data" debug line names the whole window that was read, not a single day.
* The `energiedaten.at` adapter documents the data endpoint's contract (window, `order`,
  cursor, client-side code selection, Vienna days) in its module docstring.

### Documentation

* **`CHANGELOG.md`** (this file) and a reworked `README.md` with the project banner, a
  table of contents, per-provider setup notes, troubleshooting entries for both reported
  issues and a roadmap.
* The README explains how the `energiedaten.at` sensor attributes name the reported day
  and the OBIS code the value was read from.
* The README's licence statement now matches the `LICENSE` file the repository ships
  (**GPL-3.0**). It said MIT, which contradicted the licence file that was added on
  2026-09-23.

### Brand

* New brand images built from the project banner (`austria_smartmeter.jpg`): the icon is a
  square around the smart meter with the Austrian flag, the logo a 4:1 band through the
  banner. `dark_logo` is identical to `logo`, because the banner is dark.

## [1.2.0] - 2026-09-23

The first stable 1.2.x release. On top of the 1.2.0-beta.1 foundation (Home Assistant
2026.9 compatibility, the repaired Netz Niederösterreich login, brand images) it adds
**six providers** to one integration:

### Added

* **energiedaten.at** — an API platform that republishes Austrian smart meter data.
  Configured with an API key; its 15-minute interval readings are summed up per local day.
* **energyLIVE (smartENERGY)** — meter reader hardware with an API key, reporting
  cumulative meter readings (`1.8.0`/`2.8.0`) and the current power in W.
* **DSMR / P1 customer interface** — the meter's own interface, read over a serial cable
  or a network P1 reader, encrypted meters included (twelve DSMR dialects, among them the
  Austrian *Sagemcom T210-D-R*).
* **aWATTar market prices** — the public EPEX day-ahead feed of Austria and Germany in
  `ct/kWh`, which is what makes load shifting automatable. No account required.
* **Selectra tariff planning** — the tariff a household actually pays, with its time bands
  and its feed-in price. Commercial API with a personal token and a free tier of 60 calls
  per month, which the adapter spends carefully.
* **Salzburg Netz** — the grid operator's own POST-only interface with 15-minute load
  profiles, read with an API key from the service portal plus the customer number. One
  request per metering point per day.

### Documentation

* The providers that are not grid operators (energyLIVE, energiedaten.at, aWATTar,
  Selectra) and the APIs that could not be checked against a live service
  (energiedaten.at, Selectra, Salzburg Netz) say so in their section of the README.

## [1.2.0-beta.1] - 2026-09-19

### Fixed

* **The Netz Niederösterreich login endpoint (issue #1)** was misspelled, so the portal
  answered an HTML error page and every setup attempt failed with the unhelpful
  `Connection error: Expecting value: line 1 column 1 (char 0)`. The typo is fixed, and
  the client now reports the HTTP status plus a snippet of the response instead.
* Login failures (wrong credentials) are distinguished from connection failures (portal
  unreachable), so the config flow shows the right message.
* Metering points are read from the current portal endpoint
  (`GetMeteringPointsByBusinesspartnerId`), with an automatic fallback to the older two
  step API.
* The short lived portal session is refreshed proactively, and a session that expires
  mid-update no longer aborts the whole refresh.
* Day consumption values are parsed from the current API response shape and converted
  from kWh to Wh.
* Because the Netz NÖ portal only exposes the consumption of a period, that value is no
  longer advertised as a cumulative `total_increasing` meter reading. It is exposed as a
  `Daily Consumption` sensor with `state_class: total`.

### Changed

* **Home Assistant 2026.9 compatibility:** the coordinator is stored in
  `entry.runtime_data` instead of `hass.data`; the config and options flows use
  `ConfigFlowResult` and the read only `OptionsFlow.config_entry` property; the manifest
  declares `integration_type`; the integration name typo (`Home Asssistant`) is fixed.
* `requests` and `python-dateutil` were removed from the requirements — both are provided
  by Home Assistant Core, and the `dateutil` usage was replaced with stdlib date
  arithmetic. Only `lxml` remains.
* Typed `DataUpdateCoordinator`, lazy logging and assorted cleanup.

### Added

* **Brand images** in `custom_components/asm/brand/` (`icon`, `icon@2x`, `logo`,
  `logo@2x`, `dark_logo`, `dark_logo@2x`). Custom integrations can ship brand images
  locally since Home Assistant 2026.3, so no `home-assistant/brands` pull request is
  needed.
* **Diagnostics** with credential redaction, downloadable from the integration page
  (*Settings → Devices & Services → Austria Smartmeter → Download diagnostics*).
* A documentation wiki with an Architecture Design Document, a Software Design Document
  and workflow diagrams.

### Documentation

* The pre-2026.9 design documentation was archived in the wiki.

## [1.1.8] - 2026-01-09

### Fixed

* Config flow and option handling, which crashed the "Configure" dialog with a
  `500 Internal Server Error`.

## [1.1.7] - 2026-01-03

* Version bump on top of 1.1.6; the changelog below was published with it.

## [1.1.6] - 2026-01-03

### Added

* **Internationalization (i18n):** full translation support for the config flow and the
  options — English (`en`), German (`de`), French (`fr`), Italian (`it`) and Spanish
  (`es`).
* **Diagnostic sensors:** detailed address (street, ZIP, city, stair, door), metering
  point ID and customer ID, facility type (*consumption* / *feed-in*), market readiness
  and contract status.
* **Statistic sensors:** `Consumption Yesterday` and `Consumption Day Before Yesterday`,
  where the API provides them.
* **Device info:** serial number, hardware version, manufacturer, model and a link to the
  provider's portal.
* **Feed-in support:** production sensors (OBIS 2.8.0) next to consumption.

### Changed

* **Entity naming:** entities use the friendly name set in the web portal instead of the
  long metering point ID.
* **Unit of measurement:** **Wh** is enforced as the native unit, so the Energy dashboard
  and the long-term statistics stay consistent.

### Fixed

* `AttributeError` crashes when the API returned `null` for statistic values.
* Consumption statistics were not always assigned to the right meter when the API's
  response structure varied (list vs. dict).

### Breaking

* **Entity IDs changed** with the naming cleanup. Dashboards and automations that used
  `sensor.smart_meter_at…` have to be pointed at the new entity IDs.
