import json
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo


def _describe(value: date) -> dict[str, int | str]:
    return {
        "date": value.isoformat(),
        "weekday": value.strftime("%A"),
        "day": value.day,
        "month": value.month,
        "year": value.year,
        "iso_week": value.isocalendar().week,
        "day_of_year": value.timetuple().tm_yday,
    }


def calendar_information(
    timezone: str,
    date_value: str = "",
    offset_days: int = 0,
    compare_to: str = "",
    *,
    now: datetime | None = None,
) -> str:
    """Return deterministic local calendar information as JSON.

    ``now`` is injectable so callers can test date-boundary and timezone behavior.
    Invalid model-supplied inputs are returned as tool errors instead of failing the
    entire assistant request.
    """
    local_now = now.astimezone(ZoneInfo(timezone)) if now else datetime.now(ZoneInfo(timezone))
    today = local_now.date()

    try:
        base_date = date.fromisoformat(date_value) if date_value else today
        result_date = base_date + timedelta(days=offset_days)
        comparison_date = date.fromisoformat(compare_to) if compare_to else None
    except (OverflowError, ValueError) as exc:
        return json.dumps(
            {
                "error": str(exc),
                "expected_format": "Dates must use YYYY-MM-DD, for example 2026-08-02.",
            }
        )

    result: dict[str, object] = {
        "timezone": timezone,
        "current_local_datetime": local_now.isoformat(),
        "today": _describe(today),
        "base_date": _describe(base_date),
        "offset_days": offset_days,
        "result": _describe(result_date),
        "days_from_today": (result_date - today).days,
    }
    if comparison_date is not None:
        result["comparison"] = {
            **_describe(comparison_date),
            "days_from_result": (comparison_date - result_date).days,
        }
    return json.dumps(result)
