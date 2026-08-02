import json
from datetime import datetime
from zoneinfo import ZoneInfo

from pigion.calendar import calendar_information

NOW = datetime(2026, 8, 2, 23, 30, tzinfo=ZoneInfo("Europe/Belgrade"))


def get_info(**kwargs):
    return json.loads(calendar_information("Europe/Belgrade", now=NOW, **kwargs))


def test_reports_current_local_date_and_weekday():
    info = get_info()

    assert info["timezone"] == "Europe/Belgrade"
    assert info["current_local_datetime"] == "2026-08-02T23:30:00+02:00"
    assert info["today"]["date"] == "2026-08-02"
    assert info["today"]["weekday"] == "Sunday"
    assert info["result"] == info["today"]


def test_reports_weekday_and_applies_positive_or_negative_offsets():
    later = get_info(date_value="2028-02-28", offset_days=1)
    earlier = get_info(date_value="2026-08-02", offset_days=-2)

    assert later["result"]["date"] == "2028-02-29"
    assert later["result"]["weekday"] == "Tuesday"
    assert earlier["result"]["date"] == "2026-07-31"
    assert earlier["result"]["weekday"] == "Friday"


def test_compares_dates_in_both_directions():
    info = get_info(date_value="2026-08-10", compare_to="2026-08-03")

    assert info["days_from_today"] == 8
    assert info["comparison"]["weekday"] == "Monday"
    assert info["comparison"]["days_from_result"] == -7


def test_invalid_date_is_a_tool_error():
    info = get_info(date_value="next Thursday")

    assert "error" in info
    assert info["expected_format"].startswith("Dates must use YYYY-MM-DD")
