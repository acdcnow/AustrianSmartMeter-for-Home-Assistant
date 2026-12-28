# Austria Smartmeter for Home Assistant

**Version 1.5.0** · Requires Home Assistant **2026.9** or newer

Custom integration for Austrian smart meters. It reads electricity and gas consumption,
feed-in, instantaneous power, market prices and tariff planning data from grid operator
portals, API platforms, a local P1 interface and public price feeds, and provides the
entities and long-term statistics used by the Home Assistant Energy dashboard.

## New in 1.5.0

- **Salzburg Netz gas metering support (issue #19):** gas metering points (`AT900…`) use
  the customer-wide `readings` and `consumption` categories instead of electricity load
  profiles.
- **Gas Meter Reading** sensor in m³ with consumption since the previous reading and latest
  bill attributes.
- Billed gas energy in kWh imported as `asm:<metering point>_gas_energy` for the Energy
  dashboard.
- **New interactive [README](README.md)** with topic jump navigation and expandable
  provider/troubleshooting sections, plus new architecture and design documents:
  [ACD](docs/ACD.md) and [SDD](docs/SDD.md).

## Supported providers

- Wiener Netze
- Netz Niederösterreich (EVN), including energy community data
- Salzburg Netz — electricity load profiles and gas meter readings/bills
- E-Werk Gösting
- Stadtwerke Amstetten
- energyLIVE (smartENERGY)
- energiedaten.at
- DSMR / P1 customer interface (local)
- aWATTar market prices
- Selectra tariff planning

## Installation

**Home Assistant 2026.11 and newer:** open **Settings → Marketplace**, search for
**Austria Smartmeter** and install the integration, or use the
[Marketplace link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration).

**Home Assistant 2026.9 and 2026.10:** copy `custom_components/asm` to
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
