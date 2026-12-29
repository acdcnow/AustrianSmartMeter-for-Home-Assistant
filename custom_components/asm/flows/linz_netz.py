"""Setup of LINZ NETZ: the username and password of the Serviceportal."""
from __future__ import annotations

from ..const import PROVIDER_LINZ_NETZ
from .regional import RegionalFlow


class LinzNetzFlow(RegionalFlow):
    """LINZ NETZ logs in to its Serviceportal with username and password."""

    provider = PROVIDER_LINZ_NETZ
    default_reread_days = 7
    supports_metering_points = False
