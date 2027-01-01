"""Factory for Smartmeter clients."""
from collections.abc import Mapping
from typing import Any

from .base import SmartmeterClient
from .client_awattar import AwattarClient
from .client_energiedaten import EnergiedatenAtClient
from .client_energylive import EnergyliveClient
from .client_goesting import (
    EwerkGoestingClient,
    GenericMeinPortalClient,
    StadtwerkeAmstettenClient,
)
from .client_linznetz import LinzNetzClient
from .client_netzburgenland import GenericEnviewClient, NetzBurgenlandClient
from .client_netzoberoesterreich import NetzOberoesterreichClient
from .client_noe import NetzNoeClient
from .client_salzburgnetz import SalzburgNetzClient
from .client_selectra import SelectraClient
from .client_stromnetzgraz import StromnetzGrazClient
from .client_wn import WienerNetzeClient, WienerNetzeOfficialClient
from ..const import (
    AUTH_MODE_OFFICIAL,
    AUTH_MODE_PORTAL,
    CONF_API_KEY,
    CONF_AUTH_MODE,
    CONF_CLIENT_ID,
    CONF_CLIENT_SECRET,
    CONF_DSMR_VERSION,
    CONF_ENCRYPTION_KEY,
    CONF_ENVIEW_HOST,
    CONF_GPNR,
    CONF_HISTORY,
    CONF_MARKET_AREA,
    CONF_METERING_POINTS,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_PORTAL_HOST,
    CONF_REREAD_DAYS,
    CONF_SELECTRA_INPUTS,
    CONF_SELECTRA_LABEL,
    CONF_TOKEN,
    CONF_USERNAME,
    PROVIDER_AWATTAR,
    PROVIDER_DSMR,
    PROVIDER_ENERGIEDATEN,
    PROVIDER_ENERGYLIVE,
    PROVIDER_ENVIEW_PORTAL,
    PROVIDER_EWERK_GOESTING,
    PROVIDER_LINZ_NETZ,
    PROVIDER_MEIN_PORTAL,
    PROVIDER_NETZ_BURGENLAND,
    PROVIDER_NETZ_NOE,
    PROVIDER_NETZ_OBEROESTERREICH,
    PROVIDER_SALZBURGNETZ,
    PROVIDER_SELECTRA,
    PROVIDER_STADTWERKE_AMSTETTEN,
    PROVIDER_STROMNETZ_GRAZ,
    PROVIDER_WIENER_NETZE,
)

# Re-export errors for compatibility
from .errors import SmartmeterLoginError, SmartmeterConnectionError, SmartmeterQueryError

def get_client(
    provider: str, data: Mapping[str, Any] | None = None
) -> SmartmeterClient:
    """Return the client of a provider, built from its config entry data.

    The factory takes the entry data itself rather than a growing list of
    keyword arguments: every provider stores something different (portal
    credentials, an API key, or a port and a key).
    """
    data = data or {}
    portal_options = {
        "reread_days": data.get(CONF_REREAD_DAYS),
        "history": data.get(CONF_HISTORY),
        "metering_points": data.get(CONF_METERING_POINTS),
    }

    if provider == PROVIDER_NETZ_NOE:
        return NetzNoeClient(data.get(CONF_USERNAME), data.get(CONF_PASSWORD))

    if provider == PROVIDER_EWERK_GOESTING:
        return EwerkGoestingClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_STADTWERKE_AMSTETTEN:
        return StadtwerkeAmstettenClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_STROMNETZ_GRAZ:
        return StromnetzGrazClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_NETZ_BURGENLAND:
        return NetzBurgenlandClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_LINZ_NETZ:
        return LinzNetzClient(
            data.get(CONF_USERNAME),
            data.get(CONF_PASSWORD),
            reread_days=data.get(CONF_REREAD_DAYS),
            history=data.get(CONF_HISTORY),
        )

    if provider == PROVIDER_NETZ_OBEROESTERREICH:
        return NetzOberoesterreichClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_MEIN_PORTAL:
        return GenericMeinPortalClient(
            data.get(CONF_USERNAME),
            data.get(CONF_PASSWORD),
            data.get(CONF_PORTAL_HOST),
            **portal_options,
        )

    if provider == PROVIDER_ENVIEW_PORTAL:
        return GenericEnviewClient(
            data.get(CONF_USERNAME),
            data.get(CONF_PASSWORD),
            data.get(CONF_ENVIEW_HOST),
            **portal_options,
        )

    if provider == PROVIDER_ENERGYLIVE:
        return EnergyliveClient(data.get(CONF_API_KEY))

    if provider == PROVIDER_ENERGIEDATEN:
        return EnergiedatenAtClient(data.get(CONF_API_KEY))

    if provider == PROVIDER_AWATTAR:
        return AwattarClient(data.get(CONF_MARKET_AREA))

    if provider == PROVIDER_SELECTRA:
        return SelectraClient(
            data.get(CONF_TOKEN),
            data.get(CONF_SELECTRA_INPUTS),
            data.get(CONF_SELECTRA_LABEL),
        )

    if provider == PROVIDER_SALZBURGNETZ:
        return SalzburgNetzClient(
            data.get(CONF_API_KEY),
            data.get(CONF_GPNR),
            data.get(CONF_METERING_POINTS),
            reread_days=data.get(CONF_REREAD_DAYS),
            history=data.get(CONF_HISTORY),
        )

    if provider == PROVIDER_WIENER_NETZE:
        auth_mode = str(data.get(CONF_AUTH_MODE) or AUTH_MODE_PORTAL).strip().lower()
        if auth_mode == AUTH_MODE_OFFICIAL:
            return WienerNetzeOfficialClient(
                data.get(CONF_CLIENT_ID),
                data.get(CONF_CLIENT_SECRET),
                data.get(CONF_API_KEY),
                **portal_options,
            )
        return WienerNetzeClient(
            data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
        )

    if provider == PROVIDER_DSMR:
        # Imported on demand: this provider needs dsmr-parser and serialx, and a
        # requirement that cannot be installed must not break the other ones.
        from .client_dsmr import DsmrClient

        return DsmrClient(
            data.get(CONF_PORT),
            data.get(CONF_DSMR_VERSION),
            data.get(CONF_ENCRYPTION_KEY),
            baudrate=data.get(CONF_BAUDRATE),
        )

    # Default to Wiener Netze
    return WienerNetzeClient(
        data.get(CONF_USERNAME), data.get(CONF_PASSWORD), **portal_options
    )

# For backward compatibility with existing imports in config_flow (initially)
Smartmeter = WienerNetzeClient
