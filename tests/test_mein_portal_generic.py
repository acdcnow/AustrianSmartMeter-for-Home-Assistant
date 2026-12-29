"""Tests of the configurable mein-portal.at client and host normalisation."""
from __future__ import annotations

import pytest

from custom_components.asm.api.client import get_client
from custom_components.asm.api.client_goesting import (
    EwerkGoestingClient,
    GenericMeinPortalClient,
    StadtwerkeAmstettenClient,
    normalise_portal_host,
)
from custom_components.asm.api.client_linznetz import LinzNetzClient
from custom_components.asm.api.client_netzburgenland import (
    GenericEnviewClient,
    NetzBurgenlandClient,
    normalise_enview_host,
)
from custom_components.asm.api.client_netzoberoesterreich import NetzOberoesterreichClient
from custom_components.asm.api.client_stromnetzgraz import StromnetzGrazClient
from custom_components.asm.api.errors import SmartmeterLoginError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("kindberg-davidvo.mein-portal.at/kundenportal", "https://kindberg-davidvo.mein-portal.at"),
        ("https://KINDberg-davidvo.mein-portal.at/Kundenportal/", "https://kindberg-davidvo.mein-portal.at"),
        (" http://ebnerstrom.mein-portal.at/kundenportal ", "https://ebnerstrom.mein-portal.at"),
        ("https://lugitsch.mein-portal.at/bkp/login", "https://lugitsch.mein-portal.at"),
    ],
)
def test_portal_host_is_normalised_to_its_https_origin(value: str, expected: str) -> None:
    assert normalise_portal_host(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "   ", "https://example.com/kundenportal", "ftp://kindberg.mein-portal.at", "https://user:pw@kindberg.mein-portal.at"],
)
def test_invalid_portal_hosts_are_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        normalise_portal_host(value)


def test_generic_client_uses_the_configured_portal() -> None:
    client = GenericMeinPortalClient(
        " me@example.at ", "pw", "kindberg-davidvo.mein-portal.at/kundenportal"
    )

    assert client.username == "me@example.at"
    assert client.portal_host == "https://kindberg-davidvo.mein-portal.at"
    assert client.portal_base == "https://kindberg-davidvo.mein-portal.at/bkp"
    assert client.login_url == "https://kindberg-davidvo.mein-portal.at/bkp/login"
    assert client.PROVIDER_NAME == "kindberg-davidvo.mein-portal.at"
    assert client.DEVICE_MODEL == "kindberg-davidvo.mein-portal.at 15-minute values"


def test_factory_builds_the_generic_mein_portal_client() -> None:
    client = get_client(
        "mein_portal",
        {
            "portal_host": "https://ebnerstrom.mein-portal.at/kundenportal",
            "username": "me",
            "password": "pw",
        },
    )

    assert isinstance(client, GenericMeinPortalClient)
    assert client.portal_host == "https://ebnerstrom.mein-portal.at"


def test_existing_mein_portal_providers_keep_their_hosts() -> None:
    assert EwerkGoestingClient("me", "pw").portal_host == "https://goesting-dav.mein-portal.at"
    assert (
        StadtwerkeAmstettenClient("me", "pw").portal_host
        == "https://amstetten-dav.mein-portal.at"
    )


def test_generic_client_needs_credentials() -> None:
    client = GenericMeinPortalClient("", "", "kindberg-davidvo.mein-portal.at")

    with pytest.raises(SmartmeterLoginError, match="e-mail address"):
        client.login()


@pytest.mark.parametrize(
    ("provider", "client_class"),
    [
        ("stromnetz_graz", StromnetzGrazClient),
        ("netz_burgenland", NetzBurgenlandClient),
        ("linz_netz", LinzNetzClient),
        ("netz_oberoesterreich", NetzOberoesterreichClient),
    ],
)
def test_factory_builds_each_new_provider(provider: str, client_class: type) -> None:
    client = get_client(provider, {"username": "me", "password": "pw"})

    assert isinstance(client, client_class)
    assert client.username == "me"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (
            "https://operator.example/enVIEW.Portal/Account/Login?ReturnUrl=%2FenVIEW.Portal%2F",
            "https://operator.example",
        ),
        ("operator.example/enVIEW.Portal/", "https://operator.example"),
        ("http://operator.example/", "https://operator.example"),
    ],
)
def test_enview_host_is_normalised(value: str, expected: str) -> None:
    assert normalise_enview_host(value) == expected


@pytest.mark.parametrize(
    "value",
    ["", "https://operator.example/other", "ftp://operator.example", "https://u:p@operator.example/enview/"],
)
def test_invalid_enview_hosts_are_rejected(value: str) -> None:
    with pytest.raises(ValueError):
        normalise_enview_host(value)


def test_generic_enview_client_uses_the_configured_portal() -> None:
    client = GenericEnviewClient("me", "pw", "operator.example/enVIEW.Portal/")

    assert client.portal_url == "https://operator.example/enVIEW/enView.Portal/"
    assert client.api_base == "https://operator.example/enVIEW/enVIEW.Portal.Api/"
    assert client.grid_operator == "operator.example"
    assert client.device_model == "operator.example smart meter"


def test_factory_builds_the_generic_enview_client() -> None:
    client = get_client(
        "enview_portal",
        {
            "enview_host": "https://operator.example/enVIEW.Portal/",
            "username": "me",
            "password": "pw",
            "reread_days": 6,
            "history": "month",
            "metering_points": "AT0090000000000000000000000000001",
        },
    )

    assert isinstance(client, GenericEnviewClient)
    assert client.portal_url == "https://operator.example/enVIEW/enView.Portal/"
    assert client.reread_days == 6
    assert client.history == "month"
    assert client.metering_points == (
        "AT0090000000000000000000000000001",
    )
