"""Fixtures of the Austria Smartmeter tests."""
import pytest

from custom_components.asm.api import client_salzburgnetz


@pytest.fixture(autouse=True)
def no_salzburgnetz_pauses():
    """Start every test without the pauses an earlier one left after an HTTP 429."""
    client_salzburgnetz._THROTTLED_UNTIL.clear()
    yield
    client_salzburgnetz._THROTTLED_UNTIL.clear()
