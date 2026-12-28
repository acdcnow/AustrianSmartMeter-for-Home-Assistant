<div align="center">

<img src="docs/assets/austria-smartmeter-hero.jpeg" alt="Austria Smartmeter integration illustration" width="360">

# Austria Smartmeter for Home Assistant

**Electricity, gas, prices and tariffs for your Home Assistant Energy dashboard.**

[![Version](https://img.shields.io/badge/version-1.5.0-2ea44f?style=flat-square)](CHANGELOG.md)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.9%2B-41BDF5?style=flat-square)](https://www.home-assistant.io/)
[![License](https://img.shields.io/badge/license-GPL--3.0-blue?style=flat-square)](LICENSE)

[Install](#topic-install) · [Providers](#topic-providers) · [Sensors](#topic-sensors) · [Energy dashboard](#topic-energy) · [Troubleshooting](#topic-help) · [Architecture](#topic-architecture)

</div>

> **New in 1.5.0 — Salzburg Netz gas metering is here.** Gas meters (`AT900…`) no longer
> hit electricity load-profile endpoints. They get a **Gas Meter Reading** sensor in m³ and
> their billed gas periods are imported as the long-term statistic
> `asm:<metering point>_gas_energy` for the Energy dashboard. See
> [Salzburg Netz](#provider-salzburg) and the [1.5.0 changelog](CHANGELOG.md#150---2026-12-29).

<a id="topic-start" name="topic-start"></a>

## Jump to a topic

| I want to… | Go to |
| :--- | :--- |
| Install the integration | [Installation](#topic-install) |
| See what the integration reads | [Supported providers](#topic-providers) |
| Add my meter account | [Quick start](#topic-configure) |
| Change polling or Salzburg settings | [Options](#topic-options) |
| Look up an entity | [Sensors and entities](#topic-sensors) |
| Configure the Energy dashboard | [Long-term statistics](#topic-energy) · [Energy community data](#topic-community) |
| Fix an error or empty sensor | [Troubleshooting](#topic-help) |
| Run tests or contribute | [Development](#topic-development) |
| Understand the architecture | [Documentation map](#topic-architecture) |

<details>
<summary><strong>Interactive provider finder — click to choose your data source</strong></summary>

| Your data source | What you need | Details |
| :--- | :--- | :--- |
| Wiener Netze portal | User name and password | [Wiener Netze](#provider-wiener-netze) |
| Netz Niederösterreich (EVN) portal | User name and password | [Netz Niederösterreich](#provider-netz-noe) |
| Salzburg Netz API | API key + 8-digit customer number (GPNR) | [Salzburg Netz](#provider-salzburg) |
| energyLIVE (smartENERGY) | API key | [energyLIVE](#provider-energylive) |
| energiedaten.at | API key with `smart-meters:read` and `data:read` | [energiedaten.at](#provider-energiedaten) |
| Local P1 / DSMR port | Port, DSMR version, optional decryption key | [DSMR / P1](#provider-dsmr) |
| E-Werk Gösting or Stadtwerke Amstetten | Portal e-mail and password | [mein-portal providers](#provider-mein-portal) |
| aWATTar market prices | Market area (Austria or Germany) | [aWATTar](#provider-awattar) |
| Selectra tariff planning | Selectra API token, country, postcode | [Selectra](#provider-selectra) |

</details>

<a id="topic-install" name="topic-install"></a>

## Installation

**Requirements:** Home Assistant **2026.9** or newer, and an account/API key/local
connection for at least one supported provider.

### Marketplace (Home Assistant 2026.11 and newer)

1. Open **Settings → Marketplace**.
2. Search for **Austria Smartmeter** and select **Install**.
3. Restart Home Assistant.

You can also use the
[Home Assistant Marketplace repository link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration).

### Manual installation (Home Assistant 2026.9 and 2026.10)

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
| [Wiener Netze](#provider-wiener-netze) | Grid operator portal | User name, password | Cumulative consumption/feed-in (Wh) |
| [Netz Niederösterreich (EVN)](#provider-netz-noe) | Grid operator portal | User name, password | Daily consumption (Wh), energy community split |
| [Salzburg Netz](#provider-salzburg) | Grid operator API | API key, customer number (GPNR) | 15-minute load profiles; gas readings and bills |
| [energyLIVE (smartENERGY)](#provider-energylive) | Meter gateway API | API key | Cumulative consumption/feed-in, instantaneous power |
| [energiedaten.at](#provider-energiedaten) | Data platform API | API key | Daily consumption/feed-in (Wh) |
| [DSMR / P1](#provider-dsmr) | Local interface | Port, DSMR version, optional key | Cumulative registers and instantaneous power |
| [E-Werk Gösting](#provider-mein-portal) / [Stadtwerke Amstetten](#provider-mein-portal) | mein-portal.at | Portal e-mail and password | Settled daily values and 15-minute statistics |
| [aWATTar](#provider-awattar) | Market price feed | Market area | Current day-ahead price (ct/kWh) |
| [Selectra](#provider-selectra) | Tariff planning API | Token, country, postcode | Current tariff band (ct/kWh) |

Stromnetz Graz is not implemented yet.

<a id="provider-wiener-netze" name="provider-wiener-netze"></a>

### Wiener Netze

Reads the smart meter portal's cumulative registers:

* **Energy Consumption Total** (OBIS `1.8.0`) in Wh
* **Energy Production Total** (OBIS `2.8.0`) in Wh

<details>
<summary><strong>Setup and details</strong></summary>

1. Add the integration and select **Wiener Netze**.
2. Enter your smart meter portal user name and password.

Both main sensors use `state_class: total_increasing` and can be selected directly in the
Energy dashboard. Where the portal supplies ready-made daily values, the integration also
adds **Consumption Yesterday** and **Consumption Day Before Yesterday** statistics sensors.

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
* **History of the first import** — none, one month, one year (default) or three years.
  Only used while a metering point has no statistics yet.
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

### E-Werk Gösting and Stadtwerke Amstetten

Both providers use a mein-portal.at customer portal. The integration logs in with the
portal account and reads the same 15-minute values that the portal's consumption and
production pages show.

<details>
<summary><strong>Setup and details</strong></summary>

1. Make sure the account can log in to the customer portal in a browser.
2. Add the integration, select the provider and enter the e-mail address and password.

Every active Anlage becomes a device named after the address and Anlagennummer, for
example `Musterstraße 1/2 (Anlage 20001234)`, and exposes:

* **Consumption Latest Day** in Wh
* **Production Latest Day** in Wh, when the portal reports feed-in

A day counts as final from 12:00 on the following day. Until then the sensors report the
latest settled day. If a poll before 12:00 holds yesterday's values back, the integration
refreshes once at 12:05.

The 15-minute values are imported into long-term statistics
`asm:<Zählpunkt>_consumption` and `asm:<Zählpunkt>_production`; the first import loads
available history from the contract start.

After a password change, remove the config entry and add it again.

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
| Portals: Wiener Netze, Netz NÖ, Salzburg Netz, energiedaten.at, E-Werk Gösting, Stadtwerke Amstetten, Selectra, aWATTar | Minutes | 360 (6 hours) | 60 |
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
* **Days each update reads again** — 2–14, default 3.
* **History of the first import** — none, one month, one year (default) or three years.
* **Update Interval (minutes)** — minimum 60.

The re-read and history settings apply to electricity load profiles; gas readings and
bills are read once a day.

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
* `<device> Gas Consumption` — `asm:<Zählpunkt>_gas_energy` (Salzburg Netz gas)

Gas billing periods are recorded once at the end of each billing period in kWh, so the
Energy dashboard shows one block per bill rather than a daily load profile.

<details>
<summary><strong>Energy dashboard picker — which source should I choose?</strong></summary>

| Provider | Electricity dashboard source | Notes |
| :--- | :--- | :--- |
| Wiener Netze | Energy Consumption Total | Cumulative Wh; feed-in total available too |
| Netz Niederösterreich | Daily Consumption **or** the two split sensors | Never select total and both splits together; they would double count |
| energyLIVE / DSMR | Energy Consumption Total | Cumulative Wh; power sensors are instantaneous only |
| energiedaten.at | Daily Consumption | Daily summed Wh |
| Salzburg Netz electricity | `asm:<metering point>_consumption` / `_production` | 15-minute profile imported with real timestamps |
| Salzburg Netz gas | `asm:<metering point>_gas_energy` | Billed kWh per billing period, booked on its last day |
| E-Werk Gösting / Stadtwerke Amstetten | `asm:<Zählpunkt>_consumption` / `_production` | Settled 15-minute values |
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

## Energy community data (Netz Niederösterreich)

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
`success: false`. Verify the credentials in the portal; a password change means removing
and re-adding the config entry for portal providers.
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

If a load profile is empty, make sure the point is an electricity metering point starting
with `AT004000` and that the selected history/re-read settings and API key are valid.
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
* long-term statistics, including billed gas periods

<a id="topic-architecture" name="topic-architecture"></a>

## Architecture and documentation

| Document | What it contains |
| :--- | :--- |
| [README.md](README.md) | This interactive user guide |
| [docs/ACD.md](docs/ACD.md) | Architecture Concept Document — context, drivers, decisions, constraints |
| [docs/SDD.md](docs/SDD.md) | Software Design Document — modules, contracts, data shapes, entities, tests |
| [CHANGELOG.md](CHANGELOG.md) | Release history and changes in 1.5.0 |
| [info.md](info.md) | Short Marketplace/HACS summary |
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
