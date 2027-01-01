# Austria Smartmeter for Home Assistant

**Version 1.6.1** · Requires Home Assistant **2026.12** or newer

Custom integration for Austrian smart meters. It reads electricity and gas consumption,
feed-in, instantaneous power, market prices and tariff planning data from grid operator
portals, API platforms, a local P1 interface and public price feeds, and provides the
entities and long-term statistics used by the Home Assistant Energy dashboard.

## New in 1.6.1

- **Home Assistant 2026.12 & Marketplace readiness:** raised minimum requirement to Home
  Assistant **2026.12.0**, added the Marketplace category (`energy.meters_monitoring`),
  aligned requirements (`dsmr-parser>=1.12.0`, `lxml>=6.1.3`), cleaned translation strings
  and duplicate brand images for Hassfest, migrated tests to `pytest-homeassistant`, and
  updated documentation for the Home Assistant Marketplace.

## Included from 1.6.0

- **Packaging, privacy & lifecycle hardening:** tightened diagnostics PII redaction
  (customer number/GPNR, postcode, address fields and embedded title identifiers), added
  HTTP session cleanup on coordinator shutdown, and added GitHub Actions CI (`pytest`,
  Hassfest, Home Assistant Marketplace validation).

- **Wiener Netze quarter-hour data:** the portal client reads quarter-hour `bewegungsdaten`
  (`V002`/`E002`), imports complete hours as `asm:<metering point>_consumption` /
  `_production`, keeps the cumulative sensors and falls back to a sensor-only daily value
  when quarter-hour values are empty.
- **Wiener Netze energy-community split:** active `eagTeilnahmen` are detected and grid /
  community statistics (`_grid`, `_eeg`, `_production_grid`, `_production_eeg`) are added
  without mixing daily and quarter-hour values.
- **Robust Wiener Netze client:** runtime app-config URLs/keys, timeout and 401/403 refresh
  retry, HTTP 429 `Retry-After` mapping, caches, active-contract selection, response
  metering-point validation, safe masked logs and redacted OAuth secrets.
- **Wiener Netze options and official API preview:** select metering points, re-read days,
  history depth and scan interval; optionally use the official developer API with OAuth2
  client credentials (`auth_mode: official`).

This includes the 1.5.1-beta.3 Salzburg fixes:
- **Salzburg Netz reliability (issue #20):** a publication pause or API throttle no longer
  blanks the load profile sensors; the last published day stays visible, polls before the
  12:00 publication window refresh afterwards, and a long history import is spread over
  several polls.
- **Latest Data for Salzburg load profiles:** the diagnostic sensor shows how far the
  electricity data reaches (`data_until`), and failed polls keep the previous readings and
  record `last_error` / `last_error_at` in diagnostics.

This includes the 1.5.1-beta.2 additions:
- **enVIEW portal (other grid operator):** enter the portal address to use the white-label
  enVIEW client for more small Austrian grid operators.
- **Re-authentication:** after a password change, Home Assistant asks you to
  re-authenticate the existing entry instead of requiring removal and re-adding.
- **Regional provider options:** choose metering points, re-read days and history depth;
  edit the portal address for mein-portal.at/enVIEW later.
- **Coordinator/recorder and re-authentication tests** added; daily-only fallbacks are
  verified to stay out of long-term statistics.

and the 1.5.1-beta.1 provider additions:
- **Stromnetz Graz:** unofficial portal client with 15-minute values after opt-in and a
  daily sensor fallback.
- **Netz Burgenland:** enVIEW portal client for 15-minute/daily consumption and feed-in
  across linked accounts.
- **LINZ NETZ:** Keycloak/JSF CSV export client for quarter-hour values (or daily
  fallback) and long-term statistics.
- **Netz Oberösterreich:** eService Keycloak client for 15-minute consumption profiles
  and gas profiles in kWh.
- **mein-portal.at (other grid operator):** enter the portal address to use the existing
  white-label client for more small Austrian grid operators.
- **Mocked client and flow tests** for all new providers; no live portal credentials are
  used.
- Updated interactive [README](README.md), [ACD](docs/ACD.md) and [SDD](docs/SDD.md).

The Salzburg Netz gas metering support from 1.5.0 remains included: gas points (`AT900…`)
use the customer-wide `readings` and `consumption` categories, expose a **Gas Meter
Reading** sensor in m³ and import billed gas energy as
`asm:<metering point>_gas_energy`.

## Supported providers

- Wiener Netze
- Netz Niederösterreich (EVN), including energy community data
- Salzburg Netz — electricity load profiles and gas meter readings/bills
- Stromnetz Graz
- Netz Burgenland
- LINZ NETZ
- Netz Oberösterreich
- E-Werk Gösting
- Stadtwerke Amstetten
- mein-portal.at (other small grid operators, configurable portal address)
- enVIEW portal (other small grid operators, configurable portal address)
- energyLIVE (smartENERGY)
- energiedaten.at
- DSMR / P1 customer interface (local)
- aWATTar market prices
- Selectra tariff planning

## Installation

**Home Assistant Marketplace (2026.12 and newer):** open **Settings → Marketplace**, search for
**Austria Smartmeter** and install the integration, or use the
[Marketplace link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration).

**Manual installation:** copy `custom_components/asm` to
`/config/custom_components/asm` and restart Home Assistant.

## Configuration

Open **Settings → Devices & services → Add integration**, search for **Austria
Smartmeter**, select the provider and enter the required credentials or connection
settings.

## Documentation

- [README.md](README.md) — interactive setup, providers, sensors, Energy dashboard,
  troubleshooting and development guide
- [docs/ACD.md](docs/ACD.md) — Architecture Concept Document
- [docs/SDD.md](docs/SDD.md) — Software Design Document
- [CHANGELOG.md](CHANGELOG.md) — release history

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
