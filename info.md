# Austria Smartmeter for Home Assistant

Custom integration for Austrian smart meters. It reads consumption, feed-in,
instantaneous power and market prices from grid operator portals, API platforms, a local
P1 interface and public price feeds, and provides the entities and long-term statistics
used by the Home Assistant Energy dashboard.

Requires Home Assistant 2026.9 or newer.

## Supported providers

- Wiener Netze
- Netz Niederösterreich (EVN), including energy community data
- Salzburg Netz
- E-Werk Gösting
- Stadtwerke Amstetten
- energyLIVE (smartENERGY)
- energiedaten.at
- DSMR / P1 customer interface
- aWATTar market prices
- Selectra tariff planning

## Installation

Home Assistant 2026.11 and newer: open **Settings → Marketplace**, search for **Austria
Smartmeter** and install the integration, or use the
[Marketplace link](https://my.home-assistant.io/redirect/marketplace_repository/?owner=acdcnow&repository=AustrianSmartMeter-for-Home-Assistant&category=integration).

Home Assistant 2026.9 and 2026.10: copy `custom_components/asm` to
`/config/custom_components/asm` and restart Home Assistant.

## Configuration

Open **Settings → Devices & services → Add integration**, search for **Austria
Smartmeter**, select the provider and enter the required credentials or connection
settings.

## Documentation

The complete documentation, including provider-specific setup, options, sensors and
troubleshooting, is in [README.md](README.md). Changes are listed in
[CHANGELOG.md](CHANGELOG.md).

## License

GNU General Public License v3.0. See [LICENSE](LICENSE).
