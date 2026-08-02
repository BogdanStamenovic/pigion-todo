from datetime import UTC, datetime, timedelta

import pytest

from pigion.models import Priority, TodoCreate, TodoStatus, TodoUpdate
from pigion.store import Store, TodoNotFoundError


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
