"""Setup of Netz Burgenland: the username or e-mail address and the portal password."""
from __future__ import annotations

from ..const import PROVIDER_NETZ_BURGENLAND
from .regional import RegionalFlow


class NetzBurgenlandFlow(RegionalFlow):
    """Netz Burgenland logs in to its smart meter portal with username and password."""

    provider = PROVIDER_NETZ_BURGENLAND
