"""Tests of the Netz Niederösterreich client and its energy community readings."""
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock

from custom_components.asm.api.client_noe import (
    OBIS_COMMUNITY_CONSUMPTION,
    OBIS_CONSUMPTION,
    OBIS_GRID_CONSUMPTION,
    NetzNoeClient,
)

METER = "AT0020000000000000001000000654321"


def _response(payload) -> MagicMock:
    """Return a response mock in the shape the client reads."""
    response = MagicMock(status_code=200, text="")
    response.json.return_value = payload
    return response


def _client(*responses: MagicMock) -> NetzNoeClient:
    """Return a client with an established session and the given answers."""
    client = NetzNoeClient("user", "password")
    client._login_time = datetime.now()
    client.session.request = MagicMock(side_effect=list(responses))
    return client


def _yesterday() -> date:
    """Return the newest day the portal can answer."""
    return date.today() - timedelta(days=1)


def _readings(payload, day: date | None = None) -> list[dict]:
    """Return the readings of one day from a consumption answer."""
    return _client(_response(payload)).historical_data(
        METER, date_from=day or _yesterday()
    )


def test_an_energy_community_meter_gets_the_split_as_readings() -> None:
    """The total, the remaining grid usage and the community share are reported."""
    readings = _readings(
        {
            "meteredValues": [1.0, 2.0],
            "gridUsageLeftoverValues": [0.5, 1.5],
            "selfCoverageValues": [0.5, 0.5],
        }
    )

    assert [reading["obisCode"] for reading in readings] == [
        OBIS_CONSUMPTION,
        OBIS_GRID_CONSUMPTION,
        OBIS_COMMUNITY_CONSUMPTION,
    ]
    values = [reading["messwerte"][0]["messwert"] for reading in readings]
    assert values == [3000.0, 2000.0, 1000.0]
    assert all(reading["wertetyp"] == "DAY" for reading in readings)
    assert all(reading["einheit"] == "Wh" for reading in readings)


def test_a_meter_outside_an_energy_community_gets_one_reading() -> None:
    """Without a split only the daily total is reported."""
    readings = _readings({"meteredValues": [1.25]})

    assert len(readings) == 1
    assert readings[0]["obisCode"] == OBIS_CONSUMPTION
    assert readings[0]["messwerte"][0]["messwert"] == 1250.0


def test_empty_split_arrays_add_no_reading() -> None:
    """The portal sends the split as null outside a community; that is not a value."""
    readings = _readings(
        {
            "meteredValues": [1.0],
            "gridUsageLeftoverValues": None,
            "selfCoverageValues": [None, None],
        }
    )

    assert [reading["obisCode"] for reading in readings] == [OBIS_CONSUMPTION]


def test_the_meters_own_record_wins_over_a_community_record() -> None:
    """A record per community precedes the meter's own; only the own one is read."""
    readings = _readings(
        [
            {
                "ec_id": "EC-1",
                "meteredValues": [9.0],
                "gridUsageLeftoverValues": [9.0],
                "selfCoverageValues": [0.0],
            },
            {
                "ec_id": None,
                "meteredValues": [1.0],
                "gridUsageLeftoverValues": [0.5],
                "selfCoverageValues": [0.5],
            },
        ]
    )

    values = [reading["messwerte"][0]["messwert"] for reading in readings]
    assert values == [1000.0, 500.0, 500.0]


def test_the_current_day_is_never_requested() -> None:
    """The portal publishes no energy community data for the current day."""
    client = _client(_response({"meteredValues": [1.0]}))

    client.historical_data(METER, date_from=date.today())

    params = client.session.request.call_args.kwargs["params"]
    assert params["day"] == _yesterday().isoformat()


def test_the_older_consumption_records_shape_still_counts() -> None:
    """A portal revision answers a ``consumptionRecords`` list instead of an array."""
    readings = _readings({"consumptionRecords": [{"value": 0.25}, {"value": 0.75}]})

    assert len(readings) == 1
    assert readings[0]["messwerte"][0]["messwert"] == 1000.0


def test_an_answer_without_any_value_adds_no_reading() -> None:
    """An empty answer is not an error, it simply has no values."""
    assert _readings({}) == []
