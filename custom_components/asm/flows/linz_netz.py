"""Setup of LINZ NETZ: the username and password of the Serviceportal."""
from __future__ import annotations

from ..const import PROVIDER_LINZ_NETZ
from .base import ProviderFlow


class LinzNetzFlow(ProviderFlow):
    """LINZ NETZ logs in to its Serviceportal with username and password."""

    provider = PROVIDER_LINZ_NETZ
