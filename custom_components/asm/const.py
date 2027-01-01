"""Constants for the Austria Smartmeter integration."""
from __future__ import annotations

import logging

from homeassistant.const import (
    CONF_API_KEY,
    CONF_COUNTRY_CODE,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_TOKEN,
    CONF_USERNAME,
)

DOMAIN = "asm"
LOGGER = logging.getLogger(__package__)

# Configuration
CONF_PROVIDER = "provider"

# Credentials of the DSMR provider. The names match Home Assistant's own DSMR
# integration, so an entry of this integration is recognisable to anyone who
# knows that one.
CONF_DSMR_VERSION = "dsmr_version"
CONF_ENCRYPTION_KEY = "encryption_key"
# The P1 port's speed. "auto" (the default) uses the rate of the DSMR version.
CONF_BAUDRATE = "baudrate"

# The aWATTar market feed is selected by market area, not by a credential.
CONF_MARKET_AREA = "market_area"

# Selectra is a paid third-party tariff planning API. Every user brings a personal
# bearer token (CONF_TOKEN), and the offer the questionnaire qualified is stored
# with the entry, because re-qualifying would cost calls of the monthly quota.
CONF_POSTCODE = "postcode"
CONF_SELECTRA_INPUTS = "inputs"
CONF_SELECTRA_LABEL = "offer_label"

# The Salzburg Netz API is opened with a personal key from the service portal and
# the customer number it was issued for. The metering points are discovered from
# the API where possible and can be entered by hand otherwise.
CONF_GPNR = "gpnr"
CONF_METERING_POINTS = "metering_points"

# Wiener Netze can log in to the smart meter portal or use the official
# Wiener Netze developer API with OAuth2 client credentials.
CONF_AUTH_MODE = "auth_mode"
CONF_CLIENT_ID = "client_id"
CONF_CLIENT_SECRET = "client_secret"
AUTH_MODE_PORTAL = "portal"
AUTH_MODE_OFFICIAL = "official"
AUTH_MODE_CHOICES = (AUTH_MODE_PORTAL, AUTH_MODE_OFFICIAL)

# Small grid operators that use a white-label mein-portal.at customer portal.
# The customer enters the portal address shown on the operator's website.
CONF_PORTAL_HOST = "portal_host"
# Small grid operators that use an IDSpecto enVIEW customer portal. The customer
# enters the portal address shown on the operator's website.
CONF_ENVIEW_HOST = "enview_host"

# Salzburg Netz settings: how many past days each poll reads again, and how far back
# the first statistics import reads.
CONF_REREAD_DAYS = "reread_days"
CONF_HISTORY = "history"

# Providers
PROVIDER_WIENER_NETZE = "wiener_netze"
PROVIDER_NETZ_NOE = "netz_noe"
PROVIDER_ENERGIEDATEN = "energiedaten_at"
PROVIDER_ENERGYLIVE = "energylive"
PROVIDER_DSMR = "dsmr"
PROVIDER_AWATTAR = "awattar"
PROVIDER_SELECTRA = "selectra"
PROVIDER_SALZBURGNETZ = "salzburgnetz"
PROVIDER_EWERK_GOESTING = "ewerk_goesting"
PROVIDER_STADTWERKE_AMSTETTEN = "stadtwerke_amstetten"
PROVIDER_STROMNETZ_GRAZ = "stromnetz_graz"
PROVIDER_NETZ_BURGENLAND = "netz_burgenland"
PROVIDER_LINZ_NETZ = "linz_netz"
PROVIDER_NETZ_OBEROESTERREICH = "netz_oberoesterreich"
PROVIDER_MEIN_PORTAL = "mein_portal"
PROVIDER_ENVIEW_PORTAL = "enview_portal"

PROVIDERS = {
    PROVIDER_WIENER_NETZE: "Wiener Netze",
    PROVIDER_NETZ_NOE: "Netz Niederösterreich (EVN)",
    PROVIDER_ENERGIEDATEN: "energiedaten.at (API key)",
    PROVIDER_ENERGYLIVE: "energyLIVE (smartENERGY)",
    PROVIDER_DSMR: "DSMR / P1 meter (local)",
    PROVIDER_AWATTAR: "aWATTar market prices",
    PROVIDER_SELECTRA: "Selectra tariff planning",
    PROVIDER_SALZBURGNETZ: "Salzburg Netz",
    PROVIDER_EWERK_GOESTING: "E-Werk Gösting",
    PROVIDER_STADTWERKE_AMSTETTEN: "Stadtwerke Amstetten",
    PROVIDER_STROMNETZ_GRAZ: "Stromnetz Graz",
    PROVIDER_NETZ_BURGENLAND: "Netz Burgenland",
    PROVIDER_LINZ_NETZ: "LINZ NETZ",
    PROVIDER_NETZ_OBEROESTERREICH: "Netz Oberösterreich",
    PROVIDER_MEIN_PORTAL: "mein-portal.at (other grid operator)",
    PROVIDER_ENVIEW_PORTAL: "enVIEW portal (other grid operator)",
}

# Options
CONF_SCAN_INTERVAL = "scan_interval"
DEFAULT_SCAN_INTERVAL = 60 * 6  # 6 hours
MIN_SCAN_INTERVAL = 60

# A provider whose meter pushes its values - energyLIVE reads the interface
# attached to the meter, a DSMR customer interface sends a telegram every 10
# seconds - can be polled in seconds. Its interval is stored under a key of its
# own, so a stored value is never mistaken for the other unit.
CONF_SCAN_INTERVAL_SECONDS = "scan_interval_seconds"
MIN_LIVE_INTERVAL = 10  # seconds
LIVE_PROVIDERS = {PROVIDER_ENERGYLIVE, PROVIDER_DSMR}

# Attributes
ATTR_ZAEHLPUNKT = "zaehlpunkt"
ATTR_OBIS_CODE = "obis_code"
ATTR_UNIT = "unit"

# OBIS mappings
OBIS_NAMES = {
    "1-1:1.8.0": "Energy Consumption Total",
    "1-1:1.9.0": "Energy Consumption Interval",
    "1-1:2.8.0": "Energy Production Total",
    "1-1:2.9.0": "Energy Production Interval",
}

__all__ = [
    "ATTR_OBIS_CODE",
    "ATTR_UNIT",
    "ATTR_ZAEHLPUNKT",
    "AUTH_MODE_CHOICES",
    "AUTH_MODE_OFFICIAL",
    "AUTH_MODE_PORTAL",
    "CONF_API_KEY",
    "CONF_AUTH_MODE",
    "CONF_BAUDRATE",
    "CONF_CLIENT_ID",
    "CONF_CLIENT_SECRET",
    "CONF_COUNTRY_CODE",
    "CONF_DSMR_VERSION",
    "CONF_ENCRYPTION_KEY",
    "CONF_ENVIEW_HOST",
    "CONF_GPNR",
    "CONF_HISTORY",
    "CONF_MARKET_AREA",
    "CONF_METERING_POINTS",
    "CONF_PASSWORD",
    "CONF_PORTAL_HOST",
    "CONF_POSTCODE",
    "CONF_PROVIDER",
    "CONF_REREAD_DAYS",
    "CONF_SCAN_INTERVAL",
    "CONF_SCAN_INTERVAL_SECONDS",
    "CONF_SELECTRA_INPUTS",
    "CONF_SELECTRA_LABEL",
    "CONF_TOKEN",
    "CONF_USERNAME",
    "DEFAULT_SCAN_INTERVAL",
    "DOMAIN",
    "LIVE_PROVIDERS",
    "LOGGER",
    "MIN_LIVE_INTERVAL",
    "MIN_SCAN_INTERVAL",
    "OBIS_NAMES",
    "PROVIDERS",
    "PROVIDER_AWATTAR",
    "PROVIDER_DSMR",
    "PROVIDER_ENERGIEDATEN",
    "PROVIDER_ENERGYLIVE",
    "PROVIDER_ENVIEW_PORTAL",
    "PROVIDER_EWERK_GOESTING",
    "PROVIDER_LINZ_NETZ",
    "PROVIDER_MEIN_PORTAL",
    "PROVIDER_NETZ_BURGENLAND",
    "PROVIDER_NETZ_NOE",
    "PROVIDER_NETZ_OBEROESTERREICH",
    "PROVIDER_SALZBURGNETZ",
    "PROVIDER_SELECTRA",
    "PROVIDER_STADTWERKE_AMSTETTEN",
    "PROVIDER_STROMNETZ_GRAZ",
    "PROVIDER_WIENER_NETZE",
]
