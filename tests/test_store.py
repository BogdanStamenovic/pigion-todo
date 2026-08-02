import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from pigion.models import Priority, TodoCreate, TodoStatus, TodoUpdate
from pigion.store import SchedulingConflictError, Store, TodoNotFoundError


def test_todo_lifecycle_and_ordering(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    later = datetime.now(UTC) + timedelta(days=2)
    normal = store.create_todo(TodoCreate(title="Normal", due_at=later))
    urgent = store.create_todo(TodoCreate(title="Urgent", priority=Priority.urgent))

    assert [todo.id for todo in store.list_todos()] == [urgent.id, normal.id]
    completed = store.update_todo(normal.id, TodoUpdate(status=TodoStatus.completed))
    assert completed.completed_at is not None
    assert [todo.id for todo in store.list_todos()] == [urgent.id]
    assert store.delete_todo(urgent.id).title == "Urgent"
    with pytest.raises(TodoNotFoundError):
        store.get_todo(urgent.id)


def test_session_history_is_bounded(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    for index in range(5):
        store.add_message("session", "user", str(index), keep=3)
    assert [message["content"] for message in store.session_history("session", 10)] == [
        "2",
        "3",
        "4",
    ]


def test_timed_overlap_requires_explicit_permission(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    start = datetime.now(UTC) + timedelta(days=2)
    first = store.create_todo(TodoCreate(title="First", due_at=start, estimated_minutes=60))

    with pytest.raises(SchedulingConflictError) as error:
        store.create_todo(
            TodoCreate(
                title="Blocked",
                due_at=start + timedelta(minutes=30),
                estimated_minutes=30,
            )
        )

    assert error.value.conflicting[0].id == first.id
    overlapping = store.create_todo(
        TodoCreate(
            title="Allowed",
            due_at=start + timedelta(minutes=30),
            estimated_minutes=30,
            allow_overlap=True,
        )
    )
    assert overlapping.end_at == start + timedelta(minutes=60)


def test_all_day_tasks_do_not_block_timed_tasks(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    day = datetime.now(UTC) + timedelta(days=3)
    all_day = store.create_todo(
        TodoCreate(title="Conference", due_at=day, all_day=True, estimated_minutes=480)
    )
    timed = store.create_todo(
        TodoCreate(title="Call", due_at=day + timedelta(hours=10), estimated_minutes=30)
    )

    assert all_day.all_day is True
    assert all_day.end_at is None
    assert timed.all_day is False


def test_rescheduling_recalculates_end_from_estimate(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    start = datetime.now(UTC) + timedelta(days=3)
    todo = store.create_todo(TodoCreate(title="Focus", due_at=start, estimated_minutes=45))

    moved = store.update_todo(todo.id, TodoUpdate(due_at=start + timedelta(hours=2)))

    assert moved.end_at == start + timedelta(hours=2, minutes=45)


def test_merge_replaces_sources_with_one_task_and_queues_calendar_deletes(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    first = store.create_todo(TodoCreate(title="Draft", estimated_minutes=20))
    second = store.create_todo(TodoCreate(title="Review", estimated_minutes=10))
    start = datetime.now(UTC) + timedelta(days=4)

    merged = store.merge_todos(
        [first.id, second.id], start, estimated_minutes=45, title="Prepare proposal"
    )

    assert merged.title == "Prepare proposal"
    assert merged.estimated_minutes == 45
    assert merged.end_at == start + timedelta(minutes=45)
    with pytest.raises(TodoNotFoundError):
        store.get_todo(first.id)
    actions = {int(item["todo_id"]): item["action"] for item in store.calendar_sync_items()}
    assert actions == {first.id: "delete", second.id: "delete", merged.id: "upsert"}


def test_all_day_merge_does_not_invent_a_duration_estimate(tmp_path):
    store = Store(tmp_path / "todos.db")
    store.initialize()
    first = store.create_todo(TodoCreate(title="Packing"))
    second = store.create_todo(TodoCreate(title="Travel documents"))
    day = datetime.now(UTC) + timedelta(days=5)

    merged = store.merge_todos([first.id, second.id], day, all_day=True)

    assert merged.all_day is True
    assert merged.estimated_minutes is None
    assert merged.end_at is None


def test_initialize_migrates_existing_database_without_losing_todos(tmp_path):
    path = tmp_path / "old.db"
    connection = sqlite3.connect(path)
    connection.execute(
        """CREATE TABLE todos (
        id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL,
        due_at TEXT, priority TEXT NOT NULL, status TEXT NOT NULL,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, completed_at TEXT)"""
    )
    stamp = datetime.now(UTC).isoformat()
    connection.execute(
        """INSERT INTO todos VALUES
        (1, 'Keep me', '', NULL, 'normal', 'pending', ?, ?, NULL)""",
        (stamp, stamp),
    )
    connection.commit()
    connection.close()

    store = Store(path)
    store.initialize()

    todo = store.get_todo(1)
    assert todo.title == "Keep me"
    assert todo.end_at is None
    assert todo.all_day is False
    assert todo.estimated_minutes is None
