from datetime import datetime

from pigion.config import Settings
from pigion.google_calendar import GoogleCalendarClient, GoogleCalendarSync
from pigion.models import Priority, Todo, TodoCreate, TodoStatus
from pigion.store import Store


def make_todo(todo_id=7, due_at=None, status=TodoStatus.pending):
    stamp = datetime.fromisoformat("2026-08-02T12:00:00+02:00")
    return Todo(
        id=todo_id,
        title="Dentist",
        description="Bring the X-rays",
        due_at=due_at or datetime.fromisoformat("2099-08-03T09:00:00+02:00"),
        priority=Priority.normal,
        status=status,
        created_at=stamp,
        updated_at=stamp,
        completed_at=None,
    )


def test_google_event_is_deterministic_and_has_two_notifications():
    client = object.__new__(GoogleCalendarClient)
    client.timezone = "Europe/Belgrade"
    client.duration_minutes = 45

    body = client.event_body(make_todo())

    assert body["id"] == "pigiontodo0000000000000007"
    assert body["start"]["dateTime"] == "2099-08-03T09:00:00+02:00"
    assert body["end"]["dateTime"] == "2099-08-03T09:45:00+02:00"
    assert body["reminders"]["overrides"] == [
        {"method": "popup", "minutes": 60},
        {"method": "popup", "minutes": 0},
    ]
    assert body["extendedProperties"]["private"]["pigionTodoId"] == "7"


class FakeCalendarClient:
    def __init__(self):
        self.upserted = []
        self.deleted = []

    def upsert(self, todo):
        self.upserted.append(todo.id)

    def delete(self, todo_id):
        self.deleted.append(todo_id)


def test_durable_queue_mirrors_mutations_and_survives_deleted_todos(tmp_path):
    store = Store(tmp_path / "calendar.db")
    store.initialize()
    pending = store.create_todo(TodoCreate(title="Future", due_at=make_todo().due_at))
    removed = store.create_todo(
        TodoCreate(title="Remove", due_at=make_todo().due_at, allow_overlap=True)
    )
    store.delete_todo(removed.id)
    fake = FakeCalendarClient()
    settings = Settings(
        api_key="test-key-that-is-long-enough",
        database_path=store.path,
        timezone="Europe/Belgrade",
        google_calendar_enabled=True,
    )

    synced, remaining = GoogleCalendarSync(store, settings, client=fake).drain()

    assert synced == 2
    assert remaining == 0
    assert fake.upserted == [pending.id]
    assert fake.deleted == [removed.id]


def test_reprocess_enqueues_current_and_future_records(tmp_path):
    store = Store(tmp_path / "calendar.db")
    store.initialize()
    old = datetime.fromisoformat("2025-01-01T09:00:00+00:00")
    future = datetime.fromisoformat("2099-01-01T09:00:00+00:00")
    store.create_todo(TodoCreate(title="Old", due_at=old))
    current = store.create_todo(TodoCreate(title="Future", due_at=future))
    store.calendar_sync_succeeded(1)
    store.calendar_sync_succeeded(current.id)

    queued = store.reprocess_google_calendar(
        from_date=datetime.fromisoformat("2026-01-01T00:00:00+00:00").date(),
        include_all_statuses=True,
    )

    assert queued == 1
    assert store.calendar_sync_items()[0]["todo_id"] == current.id


def test_google_all_day_event_uses_exclusive_date_end():
    client = object.__new__(GoogleCalendarClient)
    client.timezone = "Europe/Belgrade"
    client.duration_minutes = 30
    todo = make_todo(due_at=datetime.fromisoformat("2099-08-03T00:00:00+02:00"))
    todo.all_day = True
    todo.estimated_minutes = 120

    body = client.event_body(todo)

    assert body["start"] == {"date": "2099-08-03"}
    assert body["end"] == {"date": "2099-08-04"}
    assert "Estimated time: 120 minutes" in body["description"]
