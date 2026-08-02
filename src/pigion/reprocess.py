import argparse
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from .config import Settings
from .google_calendar import GoogleCalendarSync
from .store import Store


def run_google_calendar(settings: Settings, from_value: str, status: str) -> int:
    store = Store(settings.database_path)
    store.initialize()
    from_date = (
        datetime.now(ZoneInfo(settings.timezone)).date() if from_value == "current-date" else None
    )
    queued = store.reprocess_google_calendar(
        from_date=from_date,
        include_all_statuses=status == "all",
    )
    sync = GoogleCalendarSync(store, settings)
    if not sync.configured:
        raise RuntimeError(
            "Google Calendar is not configured; set its enabled, calendar ID, and "
            "service-account credentials settings"
        )

    processed = 0
    remaining = store.calendar_sync_pending_count()
    while remaining:
        succeeded, new_remaining = sync.drain(limit=100)
        processed += succeeded
        if succeeded == 0 or new_remaining >= remaining:
            break
        remaining = new_remaining

    print(f"Google Calendar reprocess: queued={queued}, synced={processed}, pending={remaining}")
    return 0 if remaining == 0 else 1


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a whitelisted Pigion reprocessing module")
    parser.add_argument("module", choices=("google-calendar",))
    parser.add_argument("--from", dest="from_value", choices=("current-date", "all"), required=True)
    parser.add_argument("--status", choices=("pending", "all"), required=True)
    parser.add_argument("--environment-file", type=Path, default=Path(".env"))
    args = parser.parse_args()

    settings = Settings(_env_file=args.environment_file)  # type: ignore[call-arg]
    if args.module == "google-calendar":
        raise SystemExit(run_google_calendar(settings, args.from_value, args.status))


if __name__ == "__main__":
    main()
