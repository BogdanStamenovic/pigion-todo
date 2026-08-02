import asyncio
from datetime import datetime, timedelta
from typing import Protocol
from urllib.parse import quote
from zoneinfo import ZoneInfo

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

from .config import Settings
from .models import Todo, TodoStatus
from .store import Store, TodoNotFoundError

CALENDAR_SCOPE = "https://www.googleapis.com/auth/calendar"


class CalendarClient(Protocol):
    def upsert(self, todo: Todo) -> None: ...

    def delete(self, todo_id: int) -> None: ...


class GoogleCalendarClient:
    def __init__(self, settings: Settings) -> None:
        credentials_file = settings.google_calendar_credentials_file
        if credentials_file is None:
            raise ValueError("PIGION_GOOGLE_CALENDAR_CREDENTIALS_FILE is not configured")
        credentials = service_account.Credentials.from_service_account_file(
            str(credentials_file), scopes=[CALENDAR_SCOPE]
        )
        self.session = AuthorizedSession(credentials)
        self.calendar_id = settings.google_calendar_id
        self.timezone = settings.timezone
        self.duration_minutes = settings.calendar_event_duration_minutes

    @staticmethod
    def event_id(todo_id: int) -> str:
        return f"pigiontodo{todo_id:016d}"

    def _event_url(self, todo_id: int) -> str:
        calendar = quote(self.calendar_id, safe="")
        event = quote(self.event_id(todo_id), safe="")
        return f"https://www.googleapis.com/calendar/v3/calendars/{calendar}/events/{event}"

    def _collection_url(self) -> str:
        calendar = quote(self.calendar_id, safe="")
        return f"https://www.googleapis.com/calendar/v3/calendars/{calendar}/events"

    def event_body(self, todo: Todo) -> dict[str, object]:
        if todo.due_at is None:
            raise ValueError("a Google Calendar event requires due_at")
        start = todo.due_at
        description = f"Pigion todo ID: {todo.id}"
        if todo.estimated_minutes:
            description += f"\nEstimated time: {todo.estimated_minutes} minutes"
        if todo.description:
            description += f"\n\n{todo.description}"
        if todo.all_day:
            event_start: dict[str, str] = {"date": start.date().isoformat()}
            event_end: dict[str, str] = {"date": (start.date() + timedelta(days=1)).isoformat()}
        else:
            end = todo.end_at or start + timedelta(
                minutes=todo.estimated_minutes or self.duration_minutes
            )
            event_start = {"dateTime": start.isoformat(), "timeZone": self.timezone}
            event_end = {"dateTime": end.isoformat(), "timeZone": self.timezone}
        return {
            "id": self.event_id(todo.id),
            "summary": todo.title,
            "description": description,
            "start": event_start,
            "end": event_end,
            "reminders": {
                "useDefault": False,
                "overrides": [
                    {"method": "popup", "minutes": 60},
                    {"method": "popup", "minutes": 0},
                ],
            },
            "extendedProperties": {"private": {"pigionTodoId": str(todo.id)}},
        }

    def upsert(self, todo: Todo) -> None:
        body = self.event_body(todo)
        response = self.session.put(self._event_url(todo.id), json=body, timeout=30)
        if response.status_code == 404:
            response = self.session.post(self._collection_url(), json=body, timeout=30)
            if response.status_code == 409:
                response = self.session.put(self._event_url(todo.id), json=body, timeout=30)
        response.raise_for_status()

    def delete(self, todo_id: int) -> None:
        response = self.session.delete(self._event_url(todo_id), timeout=30)
        if response.status_code not in {404, 410}:
            response.raise_for_status()


class GoogleCalendarSync:
    def __init__(
        self,
        store: Store,
        settings: Settings,
        client: CalendarClient | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.client = client
        self._wake_event = asyncio.Event()
        self._stop_event = asyncio.Event()

    @property
    def configured(self) -> bool:
        return self.settings.google_calendar_enabled and (
            self.client is not None
            or (
                self.settings.google_calendar_credentials_file is not None
                and self.settings.google_calendar_credentials_file.is_file()
            )
        )

    def _client(self) -> CalendarClient:
        if self.client is None:
            self.client = GoogleCalendarClient(self.settings)
        return self.client

    def drain(self, limit: int = 100) -> tuple[int, int]:
        if not self.configured:
            return 0, self.store.calendar_sync_pending_count()
        succeeded = 0
        local_today = datetime.now(ZoneInfo(self.settings.timezone)).date()
        for item in self.store.calendar_sync_items(limit):
            todo_id = int(item["todo_id"])
            action = str(item["action"])
            try:
                client = self._client()
                if action == "upsert":
                    try:
                        todo = self.store.get_todo(todo_id)
                    except TodoNotFoundError:
                        client.delete(todo_id)
                    else:
                        if todo.due_at is None:
                            due_date = None
                        elif todo.due_at.tzinfo is None:
                            due_date = todo.due_at.replace(
                                tzinfo=ZoneInfo(self.settings.timezone)
                            ).date()
                        else:
                            due_date = todo.due_at.astimezone(
                                ZoneInfo(self.settings.timezone)
                            ).date()
                        if (
                            todo.status != TodoStatus.pending
                            or due_date is None
                            or due_date < local_today
                        ):
                            client.delete(todo_id)
                        else:
                            client.upsert(todo)
                else:
                    client.delete(todo_id)
                self.store.calendar_sync_succeeded(todo_id)
                succeeded += 1
            except Exception as exc:  # Keep later queue entries retryable after any client error.
                self.store.calendar_sync_failed(todo_id, str(exc))
        return succeeded, self.store.calendar_sync_pending_count()

    def wake(self) -> None:
        self._wake_event.set()

    async def run(self) -> None:
        while not self._stop_event.is_set():
            await asyncio.to_thread(self.drain)
            self._wake_event.clear()
            try:
                await asyncio.wait_for(
                    self._wake_event.wait(), timeout=self.settings.google_calendar_sync_seconds
                )
            except TimeoutError:
                pass

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_event.set()
