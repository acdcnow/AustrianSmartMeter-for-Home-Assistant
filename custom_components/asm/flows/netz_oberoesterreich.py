"""Setup of Netz Oberösterreich: the username and password of the eService portal."""
from __future__ import annotations

from ..const import PROVIDER_NETZ_OBEROESTERREICH
from .regional import RegionalFlow


class NetzOberoesterreichFlow(RegionalFlow):
    """Netz Oberösterreich logs in to its eService portal with username and password."""

    provider = PROVIDER_NETZ_OBEROESTERREICH
    default_reread_days = 7
