"""Tests of the shared reading/history builders used by the regional providers."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from custom_components.asm.api.reading_builders import (
    VIENNA,
    daily_reading,
    history_start_for,
    interval_reading,
    local_midnight,
    metering_point_selected,
    normalise_metering_points,
)


def test_history_start_follows_the_setting_and_the_portal_boundary() -> None:
    today = date(2026, 12, 29)

    assert history_start_for(today, "none", 4) == date(2026, 12, 25)
    assert history_start_for(today, "month", 4) == date(2026, 11, 29)
    assert history_start_for(today, "year", 4) == date(2025, 12, 29)
    assert history_start_for(today, "maximum", 4, date(2024, 1, 1)) == date(2024, 1, 1)
    assert history_start_for(today, "year", 4, date(2026, 12, 27)) == date(2026, 12, 27)
    assert history_start_for(today, "none", 99) == date(2026, 12, 15)


def test_metering_point_selection_is_normalised_and_matched() -> None:
    selected = normalise_metering_points(" at0020000000000000000000000000001, AT0020000000000000000000000000002, ")

    assert selected == (
        "at0020000000000000000000000000001",
        "AT0020000000000000000000000000002",
    )
    assert metering_point_selected("AT0020000000000000000000000000001", selected)
    assert not metering_point_selected("AT0020000000000000000000000000009", selected)
    assert metering_point_selected("anything", ())


def test_interval_reading_contains_complete_day_totals_and_intervals() -> None:
    day = date(2026, 12, 1)
    start = local_midnight(day)
    points = [
        (start + timedelta(minutes=15 * index), 100.0, "VALID")
        for index in range(96)
    ]

    reading = interval_reading(
        zaehlpunkt="AT0020000000000000000000000000001",
        meter_name="Meter",
        points=points,
        interval_minutes=15,
        register="consumption",
        history_start=date(2026, 11, 1),
    )

    assert reading is not None
    assert reading["statistic_id"] == "asm:at0020000000000000000000000000001_consumption"
    assert reading["interval_minutes"] == 15
    assert len(reading["intervals"]) == 96
    assert reading["intervals"][0]["start"] == start.isoformat()
    assert reading["intervals"][0]["end"] == (start + timedelta(minutes=15)).isoformat()
    assert reading["messwerte"][0]["messwert"] == 9600.0
    assert reading["messwerte"][0]["intervals"] == 96
    assert reading["data_until"] == (start + timedelta(days=1)).isoformat()
    assert reading["history_start"] == "2026-11-01"


def test_daily_reading_has_no_statistic_or_intervals() -> None:
    day = date(2026, 12, 1)
    start = local_midnight(day)

    reading = daily_reading(
        zaehlpunkt="METER",
        meter_name="Meter",
        points=[(start, 1500.0, "VALID")],
        history_start=date(2026, 11, 1),
    )

    assert reading is not None
    assert reading["wertetyp"] == "DAY"
    assert "statistic_id" not in reading
    assert "intervals" not in reading
    assert reading["messwerte"][0]["messwert"] == 1500.0
    assert reading["data_until"] == (start + timedelta(days=1)).isoformat()
