"""Setup of Stromnetz Graz: the e-mail address and password of the web portal."""
from __future__ import annotations

from ..const import PROVIDER_STROMNETZ_GRAZ
from .regional import RegionalFlow


class StromnetzGrazFlow(RegionalFlow):
    """Stromnetz Graz logs in to its web portal with e-mail address and password."""

    provider = PROVIDER_STROMNETZ_GRAZ
