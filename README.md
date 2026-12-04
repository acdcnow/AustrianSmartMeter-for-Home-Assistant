# Austria Smartmeter for Home Assistant

A custom integration that imports Austrian electricity meter data into Home Assistant. It
reads consumption, feed-in, instantaneous power and market prices from grid operator
portals, API platforms, a local P1 interface and public price feeds, and provides the
entities and long-term statistics used by the Home Assistant Energy dashboard.

The integration is a private community project. It is not affiliated with or endorsed by
any grid operator or the providers listed below. Their APIs can change without notice;
use the integration at your own risk.

## Requirements

- Home Assistant 2026.9 or newer.
- An account, API key or local connection for at least one supported provider.

## Supported providers

| Provider | Type | Credentials |
| :--- | :--- | :--- |
| Wiener Netze | Grid operator portal | User name and password |
| Netz Niederösterreich (EVN) | Grid operator portal | User name and password |
| Salzburg Netz | Grid operator API | API key and customer number (GPNR) |
| E-Werk Gösting | Grid operator portal | E-mail address and password |
| Stadtwerke Amstetten | Grid operator portal | E-mail address and password |
| energyLIVE (smartENERGY) | Meter gateway API | API key |
| energiedaten.at | Data platform API | API key |
| DSMR / P1 customer interface | Local interface | Port, DSMR version, optional key |
| aWATTar | Market price feed | Market area |
| Selectra | Tariff planning API | Token, country code, postcode |

Stromnetz Graz is not implemented yet.

## Installation

### Marketplace (Home Assistant 2026.11 and newer)

Home Assistant 2026.11 ships the Marketplace as a built-in feature. Open this repository
in the Marketplace with
[this link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration),
select **Install** and restart Home Assistant.

Alternatively, open **Settings → Marketplace**, search for **Austria Smartmeter** and
install it from there.

### Manual installation

Home Assistant 2026.9 and 2026.10 do not include the Marketplace. Install the integration
manually there:

1. Copy `custom_components/asm` from this repository to
   `/config/custom_components/asm` in your Home Assistant configuration.
2. Restart Home Assistant.

## Configuration

1. Open **Settings → Devices & services** and select **Add integration**.
2. Search for **Austria Smartmeter**.
3. Select the provider and enter its credentials (see the table above and the provider
   sections below).
4. Complete the setup. The integration creates one device per metering point, or one
   device per active Anlage for the mein-portal.at providers.

Most providers are read-only integrations. The integration never changes data in a
provider portal.

## Providers

### Wiener Netze

The integration logs in to the Wiener Netze smart meter portal and reads the meter's
cumulative registers:

- Energy Consumption Total (OBIS 1.8.0), in Wh
- Energy Production Total (OBIS 2.8.0), in Wh

Both sensors use `state_class: total_increasing` and can be selected directly in the
Energy dashboard. Where the portal provides ready-made daily statistics, the integration
also adds Consumption Yesterday and Consumption Day Before Yesterday.

### Netz Niederösterreich (EVN)

The portal returns the energy of one day, not a cumulative meter register, so the main
sensor is **Daily Consumption** in Wh with `state_class: total`. The newest complete day
is reported, normally yesterday.

A meter that belongs to an energy community receives two additional daily sensors. See
[Energy community data](#netz-niederösterreich-energy-community-data) below.

### energyLIVE (smartENERGY)

energyLIVE reads a smart meter through an interface that is attached to the meter and can
be paired with a gateway. It is not a grid operator portal.

1. Create an API key in the smartENERGY app or customer portal under **API Key
   verwalten**. Being a smartENERGY customer is not required.
2. Add the integration, select **energyLIVE (smartENERGY)** and enter the key.

The paired devices are discovered automatically. They report cumulative consumption
(OBIS 1.7.0 power and 1.8.0 consumption) and feed-in (2.7.0/2.8.0) values. The device
list and its measurement keys are cached for six hours, so a poll costs one request per
metering device. A gateway that only forwards the interface's data is not queried.

### energiedaten.at

energiedaten.at collects smart meter data from Austrian grid operators and republishes it
through a REST API. It is a data platform, not a grid operator.

1. Create an API key in the energiedaten.at dashboard under **Integrations → API Keys**
   with the scopes `smart-meters:read` and `data:read`.
2. Add the metering point under **Smart Meters** and request its consent. Data starts
   flowing after the grid operator accepts the request.
3. Add the integration, select **energiedaten.at (API key)** and enter the key.

A poll reads the last seven days in one request and reports the newest day that contains
data. The platform publishes 15-minute values; the integration sums them per local day
and reports daily consumption and feed-in in Wh. The platform's measured total (`G.01`)
is preferred over the grid figure (`P.01`); the two are never added together.

The sensor attributes name the reported day (`day`), the data window (`period_from`,
`period_to`) and the source register (`source_obis_code`).

### DSMR / P1 customer interface

Many Austrian meters provide a local P1 port (6-pin RJ12) that sends a DSMR telegram
every 10 seconds.

1. Add the integration and select **DSMR / P1 meter (local)**.
2. Enter the port: `/dev/ttyUSB0`, a `/dev/serial/by-id/…` path, or
   `socket://<host>:<port>` for a network P1 reader.
3. Select the DSMR version. The Austrian Sagemcom T210-D-R is listed by name.
4. For an encrypted meter, enter the decryption key provided by the grid operator.
5. Leave the baud rate on **Automatic** unless a converter or an unusual meter requires
   another value. The integration uses 115200 baud and 8N1 from DSMR 5 on, 115200 baud
   and 7E1 for DSMR 4/4+, and 9600 baud and 7E1 for DSMR 2.2.

The integration reports the cumulative registers (1.8.0 consumption and 2.8.0 feed-in in
Wh) and instantaneous power (1.7.0/2.7.0 in W). Gas and water values carried over M-Bus
are not exposed.

Do not run Home Assistant's own DSMR integration against the same port at the same time:
only one process can open it.

### aWATTar

aWATTar publishes the EPEX Spot day-ahead prices for the Austrian and German market over
a public API. No account is required.

Add the integration, select **aWATTar market prices** and choose the market area. The
integration adds a **Market Price** sensor in ct/kWh for the current hour. The attributes
contain the next hour, the cheapest upcoming hour, the minimum, maximum and average of
the remaining day, and the raw value from the API.

aWATTar asks for fair use of 100 requests per day. The default scan interval of six hours
uses four requests per day.

### Selectra

Selectra provides a tariff planning API that qualifies a household's provider, offer and
network area and returns the priced time bands of that contract.

1. Create a token at [api.selectra.com](https://api.selectra.com).
2. Add the integration, select **Selectra tariff planning** and enter the token, the
   country code (`at`) and the postcode.
3. Answer the questionnaire returned by the API until Selectra reports that it is
   satisfied. The selected offer is stored with the config entry.

The integration adds a **Tariff Price** sensor in ct/kWh for the current band. Its
attributes contain the next band, the cheapest upcoming band, the remaining minimum,
maximum and average, the feed-in price and the time of the next plan update.

The free tier allows 60 calls per calendar month. The integration caches a price plan
until the `next_update` timestamp it contains, so a household normally uses one or two
calls per day. When the monthly quota is exhausted, the last plan remains available and
its reading is marked `plan_expired`.

### Salzburg Netz

The Salzburg Netz service portal provides a 15-minute load profile for each metering
point.

1. In the service portal, open **Mein Benutzerkonto → API Schlüssel** and create a key.
2. Add the integration, select **Salzburg Netz** and enter the API key and the customer
   number (GPNR, eight digits starting with 1).
3. Select the metering points to read. The integration lists the metering points of the
   customer number with their energy type, facility type, product, address and meter
   numbers. Ended contracts are listed last and are not selected by default.
4. Configure how many days each update reads again and how much history the first import
   covers.

Each metering point and register gets a load profile sensor with the 15-minute values in
Wh and the day's total as an attribute. Consumption and feed-in are also imported into
the long-term statistics `asm:<metering point>_consumption` and
`asm:<metering point>_production` with their real timestamps.

**Days each update reads again** (default 3, range 2–14) controls how many past days are
read to correct values that Salzburg Netz publishes late. **History of the first import**
(default one year) can be set to none, one month, one year or three years. The first
import runs only while a metering point has no statistics yet.

For members of an energy community, the integration reads the `profile_eg` load profile,
which contains the metering point's measured total next to the community's rows. Where
`profile_eg` has no values, it falls back to `profile`. The community's own rows are not
imported.

### E-Werk Gösting and Stadtwerke Amstetten

Both providers use a mein-portal.at customer portal. The integration logs in with the
portal account and reads the same 15-minute values that the portal's consumption and
production pages show.

1. Make sure the account can log in to the customer portal in a browser.
2. Add the integration, select the provider and enter the e-mail address and password.

Every active Anlage becomes a device of its own. A device is named after the address and
the Anlagenummer, for example `Musterstraße 1/2 (Anlage 20001234)`, and exposes:

- Consumption Latest Day, in Wh
- Production Latest Day, in Wh, when the portal reports feed-in

A day counts as final from 12:00 on the following day. Until then the sensors report the
latest settled day. If a poll before 12:00 already holds yesterday's values back, the
integration refreshes once at 12:05.

The 15-minute values are imported into the long-term statistics
`asm:<Zählpunkt>_consumption` and `asm:<Zählpunkt>_production`. The first import loads
the available history from the contract start.

After a password change, remove the config entry and add it again.

## Options

Open **Configure** on the integration entry to change the scan interval.

- Portals (Wiener Netze, Netz Niederösterreich, Salzburg Netz, energiedaten.at, E-Werk
  Gösting, Stadtwerke Amstetten, Selectra, aWATTar): the interval is given in minutes,
  defaults to 360 (six hours) and has a minimum of 60.
- energyLIVE and the DSMR interface poll a meter that pushes its values: their interval
  is given in seconds with a minimum of 10. The default remains six hours until a value
  is saved.

A stored interval is never reinterpreted in the other unit. A provider that answers HTTP
429 is paused for the `Retry-After` period it names, or 15 minutes when the answer names
none, for at most six hours. The next successful poll returns to the configured interval.

## Sensors and entities

The integration creates a device for each metering point or Anlage. Which entities exist
depends on the provider and on the data the portal returns.

Main sensors:

| Sensor | Providers | Meaning |
| :--- | :--- | :--- |
| Energy Consumption Total | Wiener Netze, energyLIVE, DSMR | Cumulative consumption in Wh |
| Energy Production Total | Wiener Netze, energyLIVE, DSMR | Cumulative feed-in in Wh |
| Daily Consumption | Netz Niederösterreich, energiedaten.at | Consumption of the newest complete day in Wh |
| Daily Grid Consumption | Netz Niederösterreich, energy community only | Remaining grid usage in Wh |
| Daily Energy Community Consumption | Netz Niederösterreich, energy community only | Community coverage in Wh |
| Consumption Latest Day | E-Werk Gösting, Stadtwerke Amstetten | Settled 15-minute values of the latest final day in Wh |
| Production Latest Day | E-Werk Gösting, Stadtwerke Amstetten | Settled feed-in of the latest final day in Wh |
| Load profile | Salzburg Netz | Newest 15-minute value in Wh |
| Market Price | aWATTar | Current market price in ct/kWh |
| Tariff Price | Selectra | Current tariff band in ct/kWh |

Statistics sensors:

- Consumption Yesterday
- Consumption Day Before Yesterday

Diagnostic entities, where the provider supplies the data:

- Metering Point ID
- Customer ID
- Address, including street, street number, stair, door, postal code and city
- Market Ready
- Contract Active
- Smart Meter Type
- Facility Type
- Consumption Visible
- Latest Data, the timestamp of the newest reading

Diagnostics can be downloaded from the integration entry under **Download diagnostics**.
The file contains the config entry with credentials redacted and the last payload.

## Netz Niederösterreich: energy community data

For a meter in an energy community (Energiegemeinschaft), the Netz Niederösterreich portal
returns three values for each day:

| Portal field | Meaning | Sensor |
| :--- | :--- | :--- |
| `meteredValues` | Total consumption | Daily Consumption |
| `gridUsageLeftoverValues` | Remaining grid usage (Restnetzbezug) | Daily Grid Consumption |
| `selfCoverageValues` | Energy covered by the community (Eigendeckung) | Daily Energy Community Consumption |

The total is the sum of the two components. The integration reports all three as daily
values in Wh with `state_class: total`.

The portal publishes a day only after it has ended, and the energy community split can
appear one day later. The integration therefore never requests the current day: a request
for today, or for a later date, reads the newest complete day instead. If the split is not
available yet, the two split sensors remain empty until a later poll receives it.

**Energy dashboard:** select either the Daily Consumption sensor, or the two split
sensors Daily Grid Consumption and Daily Energy Community Consumption. Do not select all
three, because the split values are already included in the total.

## Long-term statistics and the Energy dashboard

Some providers publish values a day late. Recording those values at poll time would put
them at the wrong timestamp, so the integration imports them into Home Assistant's
long-term statistics with their real timestamps.

The statistics are hourly, because Home Assistant's long-term statistics are hourly. The
four 15-minute values of an hour are summed, and a value belongs to the hour in which its
interval starts. Each statistic is named after its device:

- `<device> Consumption`, statistic ID `asm:<Zählpunkt>_consumption`
- `<device> Production`, statistic ID `asm:<Zählpunkt>_production`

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

Home Assistant cannot attach a fixed price or a price entity to an external statistic
such as `asm:…_consumption`, so costs cannot be tracked for it in the Energy dashboard.

A missing hour holds the import back while the portal may still deliver it. After seven
days without the value, the gap is skipped and a warning is logged.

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

Common messages:

- **No metering points found in this account** – the login worked, but the account has no
  active contract or is not enabled for the smart meter portal.
- **Connection failed** – the provider could not be reached, or it answered with a
  non-JSON response such as an HTML error page. The debug log contains the URL, status
  code and a response snippet.
- **Check username and password** (Netz Niederösterreich) – the portal rejected the
  session with HTTP 401/403 or answered the login with `success: false`.
- **energiedaten.at: no data for … between … and …** – the API answered the window
  without a record. The metering point's consent is not `connected` yet, or the grid
  operator has not delivered that period.
- **energiedaten.at: the data window … was truncated** – a warning, not an error. The
  integration continued with the cursor returned by the API.
- **No DSMR telegram** – the port is wrong, the meter is not sending, or the baud rate
  does not match. The message names the port and baud rate that were tried. For encrypted
  meters, check the decryption key.

If a problem persists, open an issue at
[github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant/issues](https://github.com/acdcnow/AustrianSmartMeter-for-Home-Assistant/issues)
and include the debug log and the downloaded diagnostics, with credentials and personal
data removed.

## Development

The tests use Home Assistant's test harness
(`pytest-homeassistant-custom-component`). They run under Linux; the harness imports
Unix-only modules. The client tests that do not need Home Assistant can also run on
Windows with the plugin disabled.

```bash
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest
```

The test suite covers:

- the config and options flow of every provider
- the scan interval in minutes and seconds
- the energyLIVE, DSMR, energiedaten.at and Netz Niederösterreich clients
- the Salzburg Netz client, flow, limits and history handling
- the statistics import

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
