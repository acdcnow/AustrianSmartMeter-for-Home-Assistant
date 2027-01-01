"""Base class for Smartmeter clients."""
from abc import ABC, abstractmethod
from datetime import date
from typing import Any, List, Dict

class SmartmeterClient(ABC):
    """Abstract base class for all Smartmeter providers."""

    # How many calendar months the statistics import reads with one call of
    # historical_data.
    history_months_per_read = 1

    # How many history reads one statistics import run makes before it leaves the
    # rest to the next poll; None reads the whole history in one run.
    history_reads_per_import = None

    def __init__(self, username, password):
        self.username = username
        self.password = password

    @abstractmethod
    def login(self):
        pass

    @abstractmethod
    def is_logged_in(self) -> bool:
        pass
    
    @abstractmethod
    def is_login_expired(self) -> bool:
        pass

    @abstractmethod
    def zaehlpunkte(self) -> List[Dict[str, Any]]:
        pass

    @abstractmethod
    def consumptions(self) -> List[Dict[str, Any]]:
        """Return statistic consumption data (yesterday, etc.)."""
        pass

    @abstractmethod
    def historical_data(
        self, 
        zaehlpunktnummer: str, 
        date_from: date = None, 
        date_until: date = None
    ) -> List[Dict[str, Any]]:
        pass

    def close(self) -> None:
        """Close any underlying HTTP session or transport."""
        session = getattr(self, "session", None)
        close = getattr(session, "close", None)
        if callable(close):
            close()
