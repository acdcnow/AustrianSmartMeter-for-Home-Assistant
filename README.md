<div align="center">

<img src="docs/assets/austria-smartmeter-hero.jpeg" alt="Austria Smartmeter integration illustration" width="360">

# Austria Smartmeter for Home Assistant

**Electricity, gas, prices and tariffs for your Home Assistant Energy dashboard.**

[![Version](https://img.shields.io/badge/version-1.6.1-brightgreen?style=flat-square)](CHANGELOG.md)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.12%2B-41BDF5?style=flat-square)](https://www.home-assistant.io/)
[![License](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE)

[Install](#topic-install) · [Providers](#topic-providers) · [Sensors](#topic-sensors) · [Energy dashboard](#topic-energy) · [Troubleshooting](#topic-help) · [Architecture](#topic-architecture)

</div>

> **Release 1.6.1 — Home Assistant 2026.12 & Marketplace readiness.**
> Updates the minimum requirement to **Home Assistant 2026.12.0**, adds the Home Assistant
> Marketplace category (`energy.meters_monitoring`), aligns dependencies and translations
> with **Hassfest**, and migrates the test suite to `pytest-homeassistant`. Includes all
> **1.6.0** features: **quarter-hour Wiener Netze values with hourly long-term statistics**,
> **energy-community grid/community split**, **Wiener Netze options, re-authentication and
> official developer API mode (preview)**, **six regional portal providers** (Stromnetz
> Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich, generic `mein-portal.at` and
> `enVIEW`), and **Salzburg Netz reliability fixes and gas metering**. See the
> [supported providers](#topic-providers) and the [changelog](CHANGELOG.md).

<a id="topic-start" name="topic-start"></a>

## Jump to a topic

| I want to… | Go to |
| :--- | :--- |
| Install the integration | [Installation](#topic-install) |
| See what the integration reads | [Supported providers](#topic-providers) |
| Add my meter account | [Quick start](#topic-configure) |
| Change polling, Wiener Netze or Salzburg settings | [Options](#topic-options) |
| Look up an entity | [Sensors and entities](#topic-sensors) |
| Configure the Energy dashboard | [Long-term statistics](#topic-energy) · [Energy community data](#topic-community) |
| Fix an error or empty sensor | [Troubleshooting](#topic-help) |
| Run tests or contribute | [Development](#topic-development) |
| Understand the architecture | [Documentation map](#topic-architecture) |

<details>
<summary><strong>Interactive provider finder — click to choose your data source</strong></summary>

| Your data source | What you need | Details |
| :--- | :--- | :--- |
| Wiener Netze portal or official API | Portal e-mail and password, or official API client ID, secret and API key | [Wiener Netze](#provider-wiener-netze) |
| Netz Niederösterreich (EVN) portal | User name and password | [Netz Niederösterreich](#provider-netz-noe) |
| Salzburg Netz API | API key + 8-digit customer number (GPNR) | [Salzburg Netz](#provider-salzburg) |
| Stromnetz Graz portal | Portal e-mail and password | [Stromnetz Graz](#provider-stromnetz-graz) |
| Netz Burgenland portal | Username or e-mail and password | [Netz Burgenland](#provider-netz-burgenland) |
| LINZ NETZ Serviceportal | Serviceportal username and password | [LINZ NETZ](#provider-linz-netz) |
| Netz Oberösterreich eService | eService username and password | [Netz Oberösterreich](#provider-netz-oberoesterreich) |
| Other small grid operator on mein-portal.at | Portal address, e-mail and password | [mein-portal.at](#provider-mein-portal) |
| Other small grid operator on enVIEW | Portal address, username and password | [enVIEW portal](#provider-enview) |
| energyLIVE (smartENERGY) | API key | [energyLIVE](#provider-energylive) |
| energiedaten.at | API key with `smart-meters:read` and `data:read` | [energiedaten.at](#provider-energiedaten) |
| Local P1 / DSMR port | Port, DSMR version, optional decryption key | [DSMR / P1](#provider-dsmr) |
| E-Werk Gösting or Stadtwerke Amstetten | Portal e-mail and password | [mein-portal providers](#provider-mein-portal) |
| aWATTar market prices | Market area (Austria or Germany) | [aWATTar](#provider-awattar) |
| Selectra tariff planning | Selectra API token, country, postcode | [Selectra](#provider-selectra) |

</details>

<a id="topic-install" name="topic-install"></a>

## Installation

**Requirements:** Home Assistant **2026.12** or newer, and an account/API key/local
connection for at least one supported provider.

### Home Assistant Marketplace

1. Open **Settings → Marketplace**.
2. Search for **Austria Smartmeter** and select **Install**.
3. Restart Home Assistant.

You can also use the
[Home Assistant Marketplace repository link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration).

### Manual installation

1. Copy `custom_components/asm` from this repository into `/config/custom_components/asm`.
2. Restart Home Assistant.

<a id="topic-configure" name="topic-configure"></a>

## Quick start

1. Open **Settings → Devices & services → Add integration**.
2. Search for **Austria Smartmeter**.
3. Select your provider and enter its credentials or connection settings.
4. Complete the provider-specific step. The integration creates one device per metering
   point or active Anlage.

The integration is read-only by design: it never changes contracts, meter settings or
portal data.

<a id="topic-providers" name="topic-providers"></a>

## Supported providers

| Provider | Kind | Credentials | Main data |
| :--- | :--- | :--- | :--- |
| [Wiener Netze](#provider-wiener-netze) | Grid operator portal or official developer API (preview) | Portal e-mail and password, or OAuth2 client ID/secret + API key | Cumulative sensors plus quarter-hour/hourly statistics and energy-community split |
| [Netz Niederösterreich (EVN)](#provider-netz-noe) | Grid operator portal | User name, password | Daily consumption (Wh), energy community split |
| [Salzburg Netz](#provider-salzburg) | Grid operator API | API key, customer number (GPNR) | 15-minute load profiles; gas readings and bills |
| [Stromnetz Graz](#provider-stromnetz-graz) | Grid operator portal (unofficial JSON API) | Portal e-mail, password | 15-minute or daily consumption (Wh) |
| [Netz Burgenland](#provider-netz-burgenland) | Grid operator portal (enVIEW API) | Username or e-mail, password | 15-minute/daily consumption and feed-in (Wh) |
| [LINZ NETZ](#provider-linz-netz) | Grid operator portal (Keycloak/JSF CSV) | Serviceportal username, password | 15-minute or daily consumption (Wh) |
| [Netz Oberösterreich](#provider-netz-oberoesterreich) | Grid operator portal (Keycloak/JSON API) | eService username, password | 15-minute consumption (and gas in kWh where available) |
| [mein-portal.at (other grid operator)](#provider-mein-portal) | White-label portal | Portal address, e-mail, password | Settled daily values and 15-minute statistics |
| [enVIEW portal (other grid operator)](#provider-enview) | White-label portal | Portal address, username, password | 15-minute/daily consumption and feed-in (Wh) |
| [energyLIVE (smartENERGY)](#provider-energylive) | Meter gateway API | API key | Cumulative consumption/feed-in, instantaneous power |
| [energiedaten.at](#provider-energiedaten) | Data platform API | API key | Daily consumption/feed-in (Wh) |
| [DSMR / P1](#provider-dsmr) | Local interface | Port, DSMR version, optional key | Cumulative registers and instantaneous power |
| [E-Werk Gösting](#provider-mein-portal) / [Stadtwerke Amstetten](#provider-mein-portal) | mein-portal.at | Portal e-mail and password | Settled daily values and 15-minute statistics |
| [aWATTar](#provider-awattar) | Market price feed | Market area | Current day-ahead price (ct/kWh) |
| [Selectra](#provider-selectra) | Tariff planning API | Token, country, postcode | Current tariff band (ct/kWh) |

Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich and the configurable
mein-portal.at and enVIEW portal options were introduced in the **1.6.0** line. They
use undocumented or white-label portal endpoints rather than a documented public API. Their
adapters are developed and tested with mocked portal responses; a portal redesign can
break them, in which case the integration logs a clear error instead of publishing wrong
values.

<a id="provider-wiener-netze" name="provider-wiener-netze"></a>

### Wiener Netze

Reads the smart meter portal's cumulative registers and the portal's quarter-hour
`bewegungsdaten`:

* **Energy Consumption Total** (OBIS `1.8.0`) and **Energy Production Total** (OBIS
  `2.8.0`) in Wh — cumulative sensors, kept for compatibility and existing users.
* **Energy Consumption Interval** / **Energy Production Interval** — 15-minute intervals
  imported into the hourly long-term statistics `asm:<metering point>_consumption` and
  `asm:<metering point>_production`; the sensor shows the newest complete day's total in Wh
  and carries `statistic_id`, `history_start` and `data_until`.
* When quarter-hour values are empty, a **Daily** reading is shown as a sensor-only fallback
  (no `statistic_id`, so no artificial hourly distribution is created).
* For an active energy community, statistic-only readings add grid and community shares:
  `asm:<metering point>_grid` / `_eeg` (and `_production_grid` / `_production_eeg` for
  feed-in).

<details>
<summary><strong>Setup and details</strong></summary>

1. Add the integration and select **Wiener Netze**.
2. Choose the authentication mode:
   * **Smart meter portal** (default): enter the e-mail address and password of the smart
     meter portal. The client uses PKCE, reads the public app-config at runtime for URLs and
     gateway keys, refreshes tokens and retries one re-login on HTTP 401/403. HTTP 429 maps to
     the shared rate-limit pause using `Retry-After`.
   * **Official developer API (preview)**: enter the `client_id`, `client_secret` and API
     key from the Wiener Netze developer portal. OAuth2 `client_credentials` obtains a token
     and requests use the `x-Gateway-APIKey` header. The reference API is not live-tested
     everywhere, so portal login remains the recommended default.
3. After setup, open the integration's **Configure** dialog to choose metering points,
   re-read days (`2–14`, default `4`), first-import history (`none`, `month`, `year`
   default, `maximum` up to three years) and the scan interval.
4. The client caches contracts, metering-point metadata, bewegungsdaten and consumption
   statistics. The default poll reads a short cumulative window instead of three years of
   `METER_READ`; an empty result widens the search. If yesterday is still missing before
   12:00 Vienna, the reading carries `settles_at` and the coordinator schedules one refresh
   at noon.

**Energy dashboard:** choose the `asm:<metering point>_consumption` statistic (or
`_production` for feed-in). For an active energy community choose either the total
statistic or the two split statistics (`_grid` + `_eeg`, or `_production_grid` +
`_production_eeg`), never all three. Cumulative sensors remain available for dashboards
that selected them before 1.6.0.

**Diagnostics and logs:** tokens, passwords, client secrets and API keys are redacted;
warning/debug logs name response field names and use masked metering point hints instead of
full identifiers. A failed energy-community grid request does not break the total reading;
the last readings stay visible and `last_error` / `last_error_at` are recorded in
diagnostics until a later poll succeeds.

</details>

<a id="provider-netz-noe" name="provider-netz-noe"></a>

### Netz Niederösterreich (EVN)

The portal returns the energy of one day, not a cumulative meter register:

* **Daily Consumption** in Wh (`state_class: total`) — the newest complete day, normally
  yesterday.
* Energy-community meters get two additional sensors: **Daily Grid Consumption** and
  **Daily Energy Community Consumption**.

<details>
<summary><strong>Setup and details</strong></summary>

1. Add the integration and select **Netz Niederösterreich (EVN)**.
2. Enter your portal user name and password.

The portal publishes a day only after it has ended, and the energy-community split can
arrive a day later. The integration therefore never requests the current day. If the split
is not available yet, the two split sensors stay empty until a later poll receives it.

See [Energy community data](#topic-community) for the Energy dashboard choice — select
either the total or the two split sensors, never all three.

</details>

<a id="provider-salzburg" name="provider-salzburg"></a>

### Salzburg Netz

The service portal provides a 15-minute load profile for electricity metering points and
meter readings/billed consumption for gas metering points.

<details open>
<summary><strong>Electricity load profiles — setup and details</strong></summary>

1. In the service portal, open **Mein Benutzerkonto → API Schlüssel** and create a key.
2. Add the integration, select **Salzburg Netz** and enter the API key and the customer
   number (GPNR, eight digits starting with 1).
3. Select the metering points to read. The integration lists the points with energy type
   (Strom/Gas), facility type, product, address and meter numbers. Ended contracts are
   listed last and are not ticked by default.
4. Configure how many days each update re-reads and how much history the first import
   covers.

Each electricity metering point and register gets a load profile sensor with 15-minute
values in Wh and the day's total as an attribute. Consumption and feed-in are imported into
the long-term statistics `asm:<metering point>_consumption` and
`asm:<metering point>_production` with their real timestamps.

* **Days each update reads again** — default 3, range 2–14. Corrects days that Salzburg
  Netz publishes late; more days make responses larger, not requests more frequent.
* If the configured re-read window holds no record at all — for example during a
  publication pause over a holiday — the integration reads back up to 14 days once, so the
  sensors keep showing the newest published day instead of becoming empty.
* Salzburg Netz publishes a day between 10:00 and 12:00 the next day. A poll before 12:00
  that still lacks yesterday is cached only until 12:00 and refreshed after the publication
  window closes.
* Each load profile sensor carries `data_until` (the end of its newest quarter hour); the
  diagnostic **Latest Data** sensor shows the same timestamp. If a request fails or yields
  no readings, the last readings stay on the sensors and the reason is stored as
  `last_error` / `last_error_at` in the entry diagnostics.
* **History of the first import** — none, one month, one year (default) or three years.
  Only used while a metering point has no statistics yet. Long first imports are read in
  chunks of up to four history requests per poll and continue with the next poll, staying
  below the API's daily request limit.
* For energy-community members, `profile_eg` is read first. If it has no rows for a
  completed day, `profile` fills the missing quarter hours. Community shares are not
  imported; only the metering point's measured total is used.

</details>

<details>
<summary><strong>Gas metering points — new in 1.5.0</strong></summary>

Gas metering points have no load profile and are never sent to `profile_eg` or `profile`.
The integration reads the customer-wide `readings` and `consumption` categories once per
day (no `ZP` in the request), caches the answers for the day and filters the rows by
metering point.

* **Gas Meter Reading** sensor in m³: newest reading of the grid operator, usually one a
  year. The attribute `latest_consumption_since_previous_m3` shows consumption since the
  previous reading (only for the same meter and non-decreasing values).
* Latest bill attributes on the sensor: `billed_energy_kwh`, `billed_from`,
  `billed_until`, `billed_kwh_per_day` and — when the bill ends on the day of the newest
  meter reading — `kwh_per_m3`.
* Every billing period from `consumption` (`Gesamtverbrauch Gas`) is imported into the
  long-term statistic `asm:<metering point>_gas_energy`, named **Gas Consumption**, in kWh.
  Each period is booked at noon Vienna on its last day, so the Energy dashboard shows one
  block per bill. Use this statistic as the gas source in the Energy dashboard.
* The Gas Meter Reading sensor has no state class; it is shown only. Home Assistant computes
  costs only for entities, so no costs are shown for the external statistic.
* If `consumption` cannot be read, the meter reading sensor keeps working. If it has no
  reading, warnings name response field names, never personal values.

The **Days each update reads again** and **History of the first import** settings apply to
electricity load profiles only. Gas readings and bills are read once a day.

</details>

<a id="provider-stromnetz-graz" name="provider-stromnetz-graz"></a>

### Stromnetz Graz

Stromnetz Graz (Graz, network area `AT008100`) publishes smart meter values in its
customer web portal. The integration uses the portal's own JSON endpoints; this is an
unofficial API without a public specification.

<details>
<summary><strong>Setup and details</strong></summary>

1. Log in to the [Stromnetz Graz web portal](https://webportal.stromnetz-graz.at/) and
   check the smart meter opt-in state of your meter point.
2. Add the integration, select **Stromnetz Graz** and enter the portal e-mail address and
   password.

* **Opt-in (15-minute values):** every metering point becomes a device. Quarter-hour
  consumption is imported as `asm:<meterPointID>_consumption` with its real timestamps.
  The first import reaches as far back as the history option says (one year by default,
  at most the portal's `readingsAvailableSince` boundary and three years).
* **Opt-middle (daily values only):** the sensor shows the latest daily consumption in
  Wh, but no long-term statistic is created. Enable 15-minute values in the portal to use
  the meter in the Energy dashboard.
* **Opt-out or no opt state:** the metering point is still listed with its state, but no
  values are read.
* Electricity only. The portal publishes values about once a day, so the newest complete
  day usually lags by one day.

The portal may reject requests that start before `readingsAvailableSince`; the client
rounds the start up to the next quarter hour. If the portal changes its responses, the
log names the failing endpoint instead of showing wrong consumption values.

</details>

<a id="provider-netz-burgenland" name="provider-netz-burgenland"></a>

### Netz Burgenland

Netz Burgenland (network area `AT009000`) uses the enVIEW smart meter portal. The
integration reads the portal's linked accounts, metering points and value series through
its internal API.

<details>
<summary><strong>Setup and details</strong></summary>

1. Check in the [Netz Burgenland smart meter portal](https://smartmeter.netzburgenland.at/enview/enView.Portal/)
   that your smart meter is active and, for 15-minute values, that **Aktivierung Opt-In**
   is enabled under **Zustimmungen**.
2. Add the integration, select **Netz Burgenland** and enter the portal username or
   e-mail address and password.

The adapter reads all linked accounts and metering points of the login. It supports:

* consumption values (`1-0:1.8.*`) and feed-in values (`1-0:2.8.*`) when the portal
  lists them;
* 15-minute series (`*H15` / 900 seconds) imported as
  `asm:<metering point>_consumption` and `asm:<metering point>_production` with real
  timestamps;
* daily series (`*H24` / 86400 seconds) as the fallback when a metering point has no
  15-minute series. The sensor then shows the latest daily value in Wh, without a
  long-term statistic.

If the portal asks for a new password, the login fails with a message naming the portal
address. After changing the password, Home Assistant asks you to re-authenticate the
entry; the new password is stored without removing the entry or its statistics. The
portal tokens are refreshed automatically and multi-account logins are supported.

</details>

<a id="provider-linz-netz" name="provider-linz-netz"></a>

### LINZ NETZ

LINZ NETZ (network area `AT003100`) offers no API. Its Serviceportal is a Jakarta Faces
application behind Keycloak SSO; the integration signs in like a browser, selects the
period and downloads the portal's CSV export with the quarter-hour or daily values.

<details>
<summary><strong>Setup and details</strong></summary>

1. Log in to the [LINZ NETZ Serviceportal](https://services.linznetz.at/verbrauchsdateninformation/consumption.jsf)
   and activate **Viertelstundenwerte aktivieren** if you want 15-minute values in the
   Energy dashboard.
2. Add the integration, select **LINZ NETZ** and enter the Serviceportal username and
   password.

* With quarter-hour values enabled, the CSV is imported as the long-term statistic
  `asm:linznetz_<hash>_consumption` (quarter-hour intervals with real timestamps). The
  first import requests up to the configured history depth (one year by default, at most
  three years); the portal returns whatever it has.
* Without quarter-hour values, the portal only offers daily values. The sensor shows the
  latest daily consumption in Wh, without a long-term statistic; enable quarter-hour
  values in the portal to use the Energy dashboard.
* LINZ NETZ publishes values about once a day, usually in the morning. A portal redesign
  can produce a clear “portal changed” error naming the failing step (for example
  `kind-field` or `csv-format`).

</details>

<a id="provider-netz-oberoesterreich" name="provider-netz-oberoesterreich"></a>

### Netz Oberösterreich

Netz Oberösterreich (network area `AT003000`) provides its eService portal as a
single-page application with an internal JSON API. The integration signs in through
Keycloak (OpenID Connect authorization code flow with PKCE) and reads the dashboard, the
point-of-delivery details and consumption profiles.

<details>
<summary><strong>Setup and details</strong></summary>

1. Log in to [Netz Oberösterreich eService](https://eservice.netzooe.at/app/) and confirm
   that the smart meter of your metering point is active.
2. Add the integration, select **Netz Oberösterreich** and enter the eService username
   and password.

* Each point of delivery (`meterPointAdministrationNumber`) becomes a device. Electricity
  consumption is imported as `asm:<metering point>_consumption`; gas metering points whose
  portal offers `GAS_IN_KWH` profiles are imported as `asm:<metering point>_gas_consumption`.
* Values are requested as a 15-minute profile (`QUARTER_OF_AN_HOUR`); hourly or daily
  profiles returned by the portal are shown as sensor values, and daily values are not
  imported as long-term statistics.
* A metering point without an active smart meter is listed but returns no values until
  the portal activates it.
* The first statistics import reads up to 12 months of history; later polls re-read the
  last seven days by default to pick up corrections (both adjustable in the options). The
  portal publishes values about once a day.

The endpoints are unofficial and may change; a change produces a clear query error
rather than guessed values.

</details>

<a id="provider-energylive" name="provider-energylive"></a>

### energyLIVE (smartENERGY)

energyLIVE reads a smart meter through an interface attached to the meter, optionally
forwarded by a gateway. It is not a grid operator portal.

<details>
<summary><strong>Setup and details</strong></summary>

1. Create an API key in the smartENERGY app or customer portal under **API Key verwalten**.
   Being a smartENERGY customer is not required.
2. Add the integration, select **energyLIVE (smartENERGY)** and enter the key.

Paired devices are discovered automatically. They report cumulative consumption
(OBIS `1.7.0` power and `1.8.0` consumption) and feed-in (`2.7.0`/`2.8.0`) values. The
device list and its measurement keys are cached for six hours, so a poll costs one request
per metering device. A gateway that only forwards the interface's data is not queried.

</details>

<a id="provider-energiedaten" name="provider-energiedaten"></a>

### energiedaten.at

energiedaten.at collects smart meter data from Austrian grid operators and republishes it
through a REST API. It is a data platform, not a grid operator.

<details>
<summary><strong>Setup and details</strong></summary>

1. Create an API key in the energiedaten.at dashboard under **Integrations → API Keys**
   with the scopes `smart-meters:read` and `data:read`.
2. Add the metering point under **Smart Meters** and request consent. Data starts flowing
   after the grid operator accepts the request.
3. Add the integration, select **energiedaten.at (API key)** and enter the key.

A poll reads the last seven days in one request and reports the newest day that contains
data. The platform publishes 15-minute values; the integration sums them per local day and
reports daily consumption and feed-in in Wh. The platform's measured total (`G.01`) is
preferred over the grid figure (`P.01`); the two are never added together.

The sensor attributes name the reported day (`day`), the data window (`period_from`,
`period_to`) and the source register (`source_obis_code`).

</details>

<a id="provider-dsmr" name="provider-dsmr"></a>

### DSMR / P1 customer interface

Many Austrian meters provide a local P1 port (6-pin RJ12) that sends a DSMR telegram every
10 seconds.

<details>
<summary><strong>Setup and details</strong></summary>

1. Add the integration and select **DSMR / P1 meter (local)**.
2. Enter the port: `/dev/ttyUSB0`, a `/dev/serial/by-id/…` path, or
   `socket://<host>:<port>` for a network P1 reader.
3. Select the DSMR version. The Austrian Sagemcom T210-D-R is listed by name.
4. For an encrypted meter, enter the decryption key provided by the grid operator.
5. Leave the baud rate on **Automatic** unless a converter or unusual meter requires
   another value.

Automatic serial settings follow the DSMR version:

| DSMR version | Baud rate | Framing |
| :--- | :--- | :--- |
| DSMR 2.2 | 9600 | 7E1 |
| DSMR 4 / 4+ | 115200 | 7E1 |
| DSMR 5 and later dialects (incl. Q3D, Sagemcom T210-D-R) | 115200 | 8N1 |

The integration reports cumulative registers (`1.8.0` consumption and `2.8.0` feed-in in
Wh) and instantaneous power (`1.7.0`/`2.7.0` in W). Gas and water values carried over M-Bus
are not exposed.

> **Important:** Do not run Home Assistant's own DSMR integration against the same port.
> Only one process can open the P1 interface.

</details>

<a id="provider-mein-portal" name="provider-mein-portal"></a>

### E-Werk Gösting, Stadtwerke Amstetten and other mein-portal.at operators

E-Werk Gösting and Stadtwerke Amstetten have dedicated entries. Many other small Austrian
grid operators use the same white-label **mein-portal.at** application; for those select
**mein-portal.at (other grid operator)** and enter the portal address shown on the
operator's website, for example `https://kindberg-davidvo.mein-portal.at/kundenportal`.
The address must be on `*.mein-portal.at`; the client adds the application path `/bkp`
itself.

<details>
<summary><strong>Setup and details</strong></summary>

1. Make sure the account can log in to the customer portal in a browser.
2. Add the integration:
   * for **E-Werk Gösting** or **Stadtwerke Amstetten**, select the provider and enter
     the e-mail address and password;
   * for another operator, select **mein-portal.at (other grid operator)**, enter the
     portal address, the portal e-mail address and the password.

Operators known to use a mein-portal.at customer portal include Bad Gleichenberger
Energie, Ebner Strom, E-Werk Kindberg, E-Werk Eisenhuber, E-Werk Mariahof, E-Werk Schöder,
Florian Lugitsch Gruppe and others. Operators using a different portal (for example
enVIEW or `verbrauch.at`) cannot be added through the generic mein-portal option; enVIEW
operators can use the [enVIEW portal](#provider-enview) option instead.

Every active Anlage becomes a device named after the address and Anlagennummer, for
example `Musterstraße 1/2 (Anlage 20001234)`, and exposes:

* **Consumption Latest Day** in Wh
* **Production Latest Day** in Wh, when the portal reports feed-in

A day counts as final from 12:00 on the following day. Until then the sensors report the
latest settled day. If a poll before 12:00 holds yesterday's values back, the integration
refreshes once at 12:05.

The 15-minute values are imported into long-term statistics
`asm:<Zählpunkt>_consumption` and `asm:<Zählpunkt>_production`; the first import loads
available history from the contract start, bounded by the history option (one year by
default).

After a password change, Home Assistant asks you to re-authenticate the entry. You can
change the portal address and the metering points to read under **Configure**.

</details>

<a id="provider-enview" name="provider-enview"></a>

### enVIEW portal (other grid operator)

Netz Burgenland has a dedicated entry. Other small Austrian grid operators that use an
IDSpecto **enVIEW** customer portal can be added with **enVIEW portal (other grid
operator)**: enter the portal address shown on the operator's website, for example
`https://<operator>/enVIEW.Portal/`, and the portal username and password.

<details>
<summary><strong>Setup and details</strong></summary>

1. Make sure the account can log in to the operator's enVIEW customer portal in a browser
   and that the smart meter is active (and 15-minute opt-in enabled if you want
   quarter-hour values).
2. Add the integration, select **enVIEW portal (other grid operator)** and enter the
   portal address, username and password.
3. In **Configure**, optionally choose the metering points to read, the re-read window
   and the history depth; the portal address can also be changed later.

The client derives the portal API from the address origin (`/enVIEW/enVIEW.Portal.Api/`)
and reads all linked accounts and metering points of the login. It supports consumption
(`1-0:1.8.*`) and feed-in (`1-0:2.8.*`) as 15-minute series
(`asm:<metering point>_consumption` / `_production`); a daily-only fallback is shown as a
sensor without a long-term statistic.

</details>

<a id="provider-awattar" name="provider-awattar"></a>

### aWATTar

aWATTar publishes EPEX Spot day-ahead prices for the Austrian and German market over a
public API. No account is required.

<details>
<summary><strong>Setup and details</strong></summary>

Add the integration, select **aWATTar market prices** and choose the market area. The
integration adds a **Market Price** sensor in ct/kWh for the current hour. Attributes
contain the next hour, the cheapest upcoming hour, the minimum, maximum and average of the
remaining day, and the raw value from the API.

aWATTar asks for fair use of 100 requests per day. The default scan interval of six hours
uses four requests per day.

</details>

<a id="provider-selectra" name="provider-selectra"></a>

### Selectra

Selectra's tariff planning API qualifies a household's provider, offer and network area and
returns the priced time bands of that contract.

<details>
<summary><strong>Setup and details</strong></summary>

1. Create a token at [api.selectra.com](https://api.selectra.com).
2. Add the integration, select **Selectra tariff planning** and enter the token, country
   code (`at`) and postcode.
3. Answer the questionnaire returned by the API until Selectra reports it is satisfied.
   The selected offer is stored with the config entry.

The integration adds a **Tariff Price** sensor in ct/kWh for the current band. Attributes
contain the next band, the cheapest upcoming band, the remaining minimum, maximum and
average, the feed-in price and the time of the next plan update.

The free tier allows 60 calls per calendar month. The integration caches a price plan until
the `next_update` timestamp it contains, so a household normally uses one or two calls per
day. When the monthly quota is exhausted, the last plan remains available and its reading
is marked `plan_expired`.

</details>

<a id="topic-options" name="topic-options"></a>

## Options

Open **Configure** on the integration entry to change its options.

| Provider group | Unit | Default | Minimum |
| :--- | :--- | :--- | :--- |
| Portals: Wiener Netze, Netz NÖ, Salzburg Netz, energiedaten.at, E-Werk Gösting, Stadtwerke Amstetten, Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich, mein-portal.at, enVIEW, Selectra, aWATTar | Minutes | 360 (6 hours) | 60 |
| Live meters: energyLIVE, DSMR / P1 | Seconds | 360 minutes until changed | 10 |

A stored interval is never reinterpreted across units: an entry that had minutes keeps its
minute value until a seconds value is saved.

A provider that answers HTTP 429 is paused for the `Retry-After` period it names, or 15
minutes when none is named, for at most six hours. The next successful poll returns to the
configured interval.

<details>
<summary><strong>Salzburg Netz options in detail</strong></summary>

* **Metering points** — checkboxes of points the loaded entry knows; untick a point to stop
  reading it. Its statistics stay and its device can then be deleted on the device page.
  If the integration is not loaded, enter 33-character metering points (`AT…`) or 10-digit
  facility numbers (`003…`), separated by commas.
* **Days each update reads again** — 2–14, default 3. If the window holds no record, the
  client falls back to the last 14 days to keep the newest published day visible.
* **History of the first import** — none, one month, one year (default) or three years.
  A long first import continues over several polls, at most four history requests per poll.
* **Update Interval (minutes)** — minimum 60.

The re-read and history settings apply to electricity load profiles; gas readings and
bills are read once a day.

</details>

<details>
<summary><strong>Regional provider options in detail</strong></summary>

The regional providers — Wiener Netze, Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz
Oberösterreich, E-Werk Gösting, Stadtwerke Amstetten and the configurable
mein-portal.at/enVIEW portals — offer:

* **Metering points** — checkboxes of the metering points the loaded entry knows; untick a
  point to stop reading it. Leave empty to read all. The list comes from the last
  successful update; if the integration is not loaded, enter identifiers separated by
  commas.
* **Days each update reads again** — 2–14 days. Default 4 (Wiener Netze, Graz, Burgenland,
  mein-portal), 3 (Salzburg), or 7 (LINZ NETZ, Netz Oberösterreich).
* **History of the first import** — none, one month, one year (default) or the maximum
  the portal provides. The portal boundary is respected (Graz `readingsAvailableSince`,
  three years for Burgenland and LINZ NETZ, 12 months for Netz Oberösterreich, contract
  start for mein-portal.at).
* **Portal address** — for mein-portal.at and enVIEW only; change the operator portal later
  without removing the entry.
* **Update Interval (minutes)** — minimum 60.

Changing these options reloads the entry. A metering point unticked here stops polling;
its existing statistics remain and its device can then be deleted on the device page.

</details>

<a id="topic-sensors" name="topic-sensors"></a>

## Sensors and entities

The integration creates a device for each metering point or active Anlage. Entities depend
on the provider and on the data the portal or meter returns.

### Main sensors

| Sensor | Providers | Meaning |
| :--- | :--- | :--- |
| Energy Consumption Total | Wiener Netze, energyLIVE, DSMR | Cumulative consumption in Wh |
| Energy Production Total | Wiener Netze, energyLIVE, DSMR | Cumulative feed-in in Wh |
| Daily Consumption | Netz Niederösterreich, energiedaten.at | Consumption of the newest complete day in Wh |
| Daily Grid Consumption | Netz Niederösterreich (energy community) | Remaining grid usage in Wh |
| Daily Energy Community Consumption | Netz Niederösterreich (energy community) | Community coverage in Wh |
| Consumption Latest Day | E-Werk Gösting, Stadtwerke Amstetten | Settled 15-minute values of the newest final day in Wh |
| Production Latest Day | E-Werk Gösting, Stadtwerke Amstetten | Settled feed-in of the newest final day in Wh |
| Load profile | Salzburg Netz (electricity) | Newest 15-minute value in Wh |
| Energy Consumption Interval / Energy Production Interval | Wiener Netze | Newest complete day's total in Wh; 15-minute intervals drive long-term statistics |
| Energy Consumption Daily / Energy Production Daily | Wiener Netze (fallback) | Latest daily value in Wh; sensor-only, no statistic |
| Gas Meter Reading | Salzburg Netz (gas) | Newest meter reading in m³ |
| Market Price | aWATTar | Current market price in ct/kWh |
| Tariff Price | Selectra | Current tariff band in ct/kWh |

### Statistics sensors

Where a provider supplies ready-made daily figures, the entry can add **Consumption
Yesterday** and **Consumption Day Before Yesterday**.

### Diagnostic entities

Supplied where the provider makes the data available:

* Metering Point ID
* Customer ID
* Address, including street, number, stair, door, postal code and city
* Market Ready
* Contract Active
* Smart Meter Type
* Facility Type
* Consumption Visible
* Latest Data — timestamp of the newest reading

<details>
<summary><strong>Sensor attributes and external statistic IDs</strong></summary>

Main sensors expose `zaehlpunkt`, `obis_code`, `raw_unit`, `last_reading_date` and the
latest reading as `latest_<field>`. Readings that drive long-term statistics carry
`statistic_id` and may expose `history_start`, `data_until`, `held_back` or `settles_at`.

Salzburg gas readings additionally expose `billed_energy_kwh`, `billed_from`,
`billed_until`, `billed_kwh_per_day`, `kwh_per_m3` (when the bill matches the reading date)
and `latest_consumption_since_previous_m3`.

Diagnostics can be downloaded from the integration entry under **Download diagnostics**.
The file contains the config entry with credentials redacted and the last payload.

</details>

<a id="topic-energy" name="topic-energy"></a>

## Long-term statistics and the Energy dashboard

Some providers publish values a day late. Recording those values at poll time would put
them at the wrong timestamp, so the integration imports them into Home Assistant's
long-term statistics with their real timestamps.

The statistics are hourly, because Home Assistant's long-term statistics are hourly. The
four 15-minute values of an hour are summed, and a value belongs to the hour in which its
interval starts. Each statistic is named after its device:

* `<device> Consumption` — `asm:<Zählpunkt>_consumption`
* `<device> Production` — `asm:<Zählpunkt>_production`
* `<device> Grid Consumption` / `<device> Energy Community Consumption` —
  `asm:<Zählpunkt>_grid` / `asm:<Zählpunkt>_eeg` (Wiener Netze active energy community);
  `_production_grid` / `_production_eeg` for feed-in
* `<device> Gas Consumption` — `asm:<Zählpunkt>_gas_energy` (Salzburg Netz gas) or
  `asm:<metering point>_gas_consumption` (Netz Oberösterreich gas profile in kWh)

Gas billing periods are recorded once at the end of each billing period in kWh, so the
Energy dashboard shows one block per bill rather than a daily load profile.

<details>
<summary><strong>Energy dashboard picker — which source should I choose?</strong></summary>

| Provider | Electricity dashboard source | Notes |
| :--- | :--- | :--- |
| Wiener Netze | `asm:<metering point>_consumption` / `_production` **or** the two split statistics (`_grid` + `_eeg`, or `_production_grid` + `_production_eeg`) | Quarter-hour values imported hourly. Never select the total and both split statistics together. Cumulative total sensors remain available for older dashboards. |
| Netz Niederösterreich | Daily Consumption **or** the two split sensors | Never select total and both splits together; they would double count |
| energyLIVE / DSMR | Energy Consumption Total | Cumulative Wh; power sensors are instantaneous only |
| energiedaten.at | Daily Consumption | Daily summed Wh |
| Salzburg Netz electricity | `asm:<metering point>_consumption` / `_production` | 15-minute profile imported with real timestamps |
| Salzburg Netz gas | `asm:<metering point>_gas_energy` | Billed kWh per billing period, booked on its last day |
| Stromnetz Graz | `asm:<meterPointID>_consumption` | 15-minute values after opt-in; opt-middle daily values are sensor-only |
| Netz Burgenland | `asm:<metering point>_consumption` / `_production` | 15-minute series after opt-in; daily fallback is sensor-only |
| LINZ NETZ | `asm:linznetz_<hash>_consumption` | Quarter-hour values after activation in the Serviceportal; daily fallback is sensor-only |
| Netz Oberösterreich | `asm:<metering point>_consumption` / `_gas_consumption` | Interval profiles from eService; daily fallback is sensor-only |
| E-Werk Gösting / Stadtwerke Amstetten / other mein-portal.at | `asm:<Zählpunkt>_consumption` / `_production` | Settled 15-minute values |
| aWATTar / Selectra | Not an energy source | Price/tariff sensors only |

</details>

The imported history does not appear in an entity's History panel. It is available in
**Settings → Dashboards → Energy**, under **Developer tools → Statistics** and in
statistics graph cards:

```yaml
type: statistics-graph
title: Consumption
entities:
  - asm:at0082100000000000000000000012345_consumption
stat_types:
  - change
period: day
days_to_show: 30
```

Home Assistant cannot attach a fixed price or a price entity to an external statistic such
as `asm:…_consumption`, so costs cannot be tracked for it in the Energy dashboard.

A missing hour holds the import back while the portal may still deliver it. After seven
days without the value, the gap is skipped and a warning is logged. Corrections for recent
values are written automatically when the provider publishes updated values.

<a id="topic-community" name="topic-community"></a>

## Energy community data (Netz Niederösterreich, Wiener Netze)

### Netz Niederösterreich

For a meter in an energy community (Energiegemeinschaft), the Netz Niederösterreich portal
returns three values for each day:

| Portal field | Meaning | Sensor |
| :--- | :--- | :--- |
| `meteredValues` | Total consumption | Daily Consumption |
| `gridUsageLeftoverValues` | Remaining grid usage (Restnetzbezug) | Daily Grid Consumption |
| `selfCoverageValues` | Energy covered by the community (Eigendeckung) | Daily Energy Community Consumption |

The total is the sum of the two components. The integration reports all three as daily
values in Wh with `state_class: total`.

The portal publishes a day only after it has ended, and the community split can appear a
day later. The integration therefore never requests the current day. If the split is not
available yet, the two split sensors stay empty until a later poll receives it.

**Energy dashboard:** select either the Daily Consumption sensor, or the two split sensors
Daily Grid Consumption and Daily Energy Community Consumption. Do not select all three,
because the split values are already included in the total.

### Wiener Netze

The Wiener Netze client detects an active energy community automatically from the
`eagTeilnahmen` metadata of the portal's `zaehlwerke` endpoint (or from `G001`/`U001`/`G003`
roles). It reads the quarter-hour total (`V002` consumption or `E002` feed-in) and the grid
residual (`G001`/`U001`), and imports:

* `<device> Grid Consumption` — `asm:<Zählpunkt>_grid` (or `_production_grid`);
* `<device> Energy Community Consumption` — `asm:<Zählpunkt>_eeg` (or `_production_eeg`),
  computed per timestamp as `total - grid` and clamped to zero when negative.

The split uses statistic-only readings so no entity unique IDs collide. If the grid role is
missing or a timestamp has only one side, that side is skipped and the total keeps working.
Daily fallback values are never combined with quarter-hour statistics.

**Energy dashboard:** select either the total `asm:<Zählpunkt>_consumption` statistic or the
two split statistics (`_grid` + `_eeg`); do not select all three. The same applies to
feed-in with `_production`, `_production_grid` and `_production_eeg`.

<a id="topic-help" name="topic-help"></a>

## Troubleshooting

Enable debug logging before reporting a problem:

```yaml
logger:
  default: info
  logs:
    custom_components.asm: debug
```

The debug log contains HTTP status codes and response snippets. It never contains
passwords or session cookies, but it can contain metering point numbers, e-mail addresses
and street addresses. Review it before publishing it.

<details>
<summary><strong>No metering points found in this account</strong></summary>

The login worked, but the account has no active contract or is not enabled for the smart
meter portal. Check the account in the provider's portal; for Salzburg Netz you can enter
metering points manually in the options if automatic listing is unavailable.
</details>

<details>
<summary><strong>Connection failed</strong></summary>

The provider could not be reached, or it answered with a non-JSON response such as an HTML
error page. The debug log contains the URL, status code and a response snippet. For local
DSMR interfaces, check the port, cable and baud rate; the error message names what was
tried.
</details>

<details>
<summary><strong>Check username and password (Netz Niederösterreich)</strong></summary>

The portal rejected the session with HTTP 401/403 or answered the login with
`success: false`. Verify the credentials in the portal; after a password change, Home
Assistant asks you to re-authenticate the entry. If the entry cannot be re-authenticated
(for example after changing the account name), remove and re-add it.
</details>

<details>
<summary><strong>energiedaten.at: no data / data window truncated</strong></summary>

* **No data for … between … and …** — the API answered the window without a record. The
  metering point's consent is not `connected` yet, or the grid operator has not delivered
  that period.
* **The data window … was truncated** — a warning, not an error. The integration continued
  with the cursor returned by the API.
</details>

<details>
<summary><strong>Salzburg Netz gas meter or empty load profile</strong></summary>

Gas points (`AT900…` / `Sparte: Gas`) have no load profile and must not be requested from
`profile_eg`/`profile`; they use `readings` and `consumption` instead. If a gas sensor has
no value, check the debug log for `/readings` and `/consumption` responses and confirm the
metering point is selected under the integration options. If `consumption` is refused, the
gas meter reading sensor still works; billed energy is imported again with the next poll.

Salzburg Netz publishes a day between 10:00 and 12:00 the next day and can pause for
several days around holidays. The integration then reads back up to 14 days so the sensors
keep showing the newest published day; **Latest Data** shows how far the data reaches, and
`last_error` / `last_error_at` in the entry diagnostics name a refused request (for example
an HTTP 429 pause). If the load profile is still empty, make sure the point is an
electricity metering point starting with `AT004000`, the metering point is ticked in the
options, and the selected history/re-read settings and API key are valid.
</details>

<details>
<summary><strong>Stromnetz Graz, Netz Burgenland, LINZ NETZ or Netz Oberösterreich: no values or portal changed</strong></summary>

These four adapters read unofficial portal endpoints rather than a documented API. If a
request fails with `portal changed`, `unexpected response` or an HTTP error, the portal
was most likely redesigned; include the debug log with the failing endpoint or step in the
issue report.

* **Stromnetz Graz:** check the meter point's opt-in state. Only `OptIn` provides 15-minute
  values for long-term statistics; `OptMiddle` shows daily values only, and `OptOut`
  returns no values.
* **Netz Burgenland:** activate **Opt-In** in the portal for 15-minute values. If only
  daily values are listed, the sensor shows the latest day without a long-term statistic.
  Check that the linked account actually contains the metering point.
* **LINZ NETZ:** activate quarter-hour values in the Serviceportal. Without them the
  portal exports daily values only; the sensor works, but the Energy dashboard statistic
  is not created.
* **Netz Oberösterreich:** make sure the smart meter is active for the metering point. The
  client uses Keycloak sign-in; after a password change, Home Assistant asks you to
  re-authenticate the entry. Daily or hourly profiles are shown as sensors without
  interval statistics.
* For all four, data is published about once a day and the newest complete day can lag.
  If a password change does not trigger the re-authentication dialog (for example because
  the account name changed), remove and re-add the entry.

</details>

<details>
<summary><strong>mein-portal.at / enVIEW: portal address rejected or login fails</strong></summary>

Copy the portal address from your grid operator's website. For mein-portal.at, only
addresses on `mein-portal.at` are accepted; the integration strips paths such as
`/kundenportal` and adds `/bkp` itself. For enVIEW, enter the operator's enVIEW portal
address (the path must contain enVIEW, or use the portal root). E-Werk Gösting and
Stadtwerke Amstetten have their own entries, so use those instead of the generic option.
After a password change, Home Assistant asks you to re-authenticate the entry; the portal
address can also be changed under **Configure**. The mein-portal client finds the portal's
current login action automatically; if the portal still reports an unexpected login
response, open an issue with the debug log.

</details>

<details>
<summary><strong>Wiener Netze: empty quarter-hour values or daily fallback</strong></summary>

* The portal only returns quarter-hour `V002`/`E002` values after the quarter-hour option
  is enabled for the meter; otherwise the integration shows the daily fallback sensor and
  creates no hourly statistic.
* If the portal returns an empty `bewegungsdaten` answer, the total reading keeps working
  and the last readings stay visible; before 12:00 Vienna a missing yesterday is refreshed
  once at noon.
* HTTP 429 pauses the entry for `Retry-After` (or 15 minutes, capped at six hours); a
  failed energy-community grid role is skipped without dropping the total statistic.
* Official developer API mode is a preview: the reference API description was not live-tested
  everywhere. If it rejects requests, switch the entry back to portal login.

</details>

<details>
<summary><strong>No DSMR telegram</strong></summary>

The port is wrong, the meter is not sending, or the baud rate does not match. The message
names the port and baud rate that were tried. For encrypted meters, check the decryption
key. Do not run Home Assistant's own DSMR integration against the same port.
</details>

If a problem persists, open an issue at
[github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant/issues](https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant/issues)
and include the debug log and downloaded diagnostics with credentials and personal data
removed.

<a id="topic-development" name="topic-development"></a>

## Development

The tests use Home Assistant's test harness (`pytest-homeassistant-custom-component`).
They run under Linux; the harness imports Unix-only modules. Client tests that do not need
Home Assistant can also run on Windows with the plugin disabled.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

The test suite covers:

* config and options flows of every provider
* scan intervals in minutes and seconds
* energyLIVE, DSMR, energiedaten.at and Netz Niederösterreich clients
* the Salzburg Netz client, flow, limits, history handling and gas support
* the Wiener Netze portal and official API clients, auth/refresh/429 handling, options,
  diagnostics, quarter-hour statistics and energy-community split
* mocked client tests for Stromnetz Graz, Netz Burgenland, LINZ NETZ, Netz Oberösterreich
  and the configurable mein-portal.at/enVIEW clients, including CSV parsing and portal
  errors
* re-authentication, regional options, metering-point selection and history builders
* coordinator and recorder statistics path for regional readings, including daily fallback
  exclusion
* long-term statistics, including billed gas periods

<a id="topic-architecture" name="topic-architecture"></a>

## Architecture and documentation

| Document | What it contains |
| :--- | :--- |
| [README.md](README.md) | This interactive user guide |
| [docs/ACD.md](docs/ACD.md) | Architecture Concept Document — context, drivers, decisions, constraints |
| [docs/SDD.md](docs/SDD.md) | Software Design Document — modules, contracts, data shapes, entities, tests |
| [CHANGELOG.md](CHANGELOG.md) | Release history, including 1.6.1 |
| [info.md](info.md) | Short Home Assistant Marketplace summary |
| [LICENSE](LICENSE) | GNU General Public License v3.0 |

<details>
<summary><strong>Architecture at a glance</strong></summary>

```mermaid
flowchart LR
    HA[Home Assistant] --> FLOW[Config / Options flow]
    FLOW --> ENTRY[Config entry]
    ENTRY --> COORD[AustriaSmartMeterCoordinator]
    COORD --> CLIENT[Provider client]
    CLIENT --> SRC[Portal / API / P1 / price feed]
    COORD --> STATS[StatisticsImporter]
    STATS --> REC[(Recorder external statistics)]
    COORD --> SENS[Sensors and diagnostics]
```

1. The config/options flow validates the provider and stores the config entry.
2. The coordinator polls the provider through a `SmartmeterClient` in the HA executor.
3. Readings become sensor entities and, when they carry `statistic_id`, external long-term
   statistics with their real timestamps.
4. Diagnostics are exposed redacted; provider-specific details live in the
   [ACD](docs/ACD.md) and [SDD](docs/SDD.md).

</details>

---

<div align="center">

[Back to top](#topic-start) · [Report an issue](https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant/issues) · [Changelog](CHANGELOG.md)

Licensed under **GNU General Public License v3.0**. See [LICENSE](LICENSE).

</div>
