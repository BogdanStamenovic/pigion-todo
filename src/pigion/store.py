import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from .models import Priority, Todo, TodoCreate, TodoStatus, TodoUpdate


class TodoNotFoundError(LookupError):
    pass


class SchedulingConflictError(ValueError):
    def __init__(self, conflicting: list[Todo]) -> None:
        self.conflicting = conflicting
        ids = ", ".join(str(todo.id) for todo in conflicting)
        super().__init__(f"Schedule overlaps pending todo(s): {ids}")


class Store:
    def __init__(self, path: Path, default_duration_minutes: int = 30) -> None:
        self.path = path
        self.default_duration_minutes = default_duration_minutes

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 10000")
        try:
            yield connection
            connection.commit()
        finally:
            connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS todos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    due_at TEXT,
                    end_at TEXT,
                    all_day INTEGER NOT NULL DEFAULT 0,
                    estimated_minutes INTEGER,
                    priority TEXT NOT NULL DEFAULT 'normal',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_todos_status_due
                    ON todos(status, due_at);
                CREATE TABLE IF NOT EXISTS session_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session
                    ON session_messages(session_id, id DESC);
                CREATE TABLE IF NOT EXISTS calendar_sync_queue (
                    todo_id INTEGER PRIMARY KEY,
                    action TEXT NOT NULL CHECK(action IN ('upsert', 'delete')),
                    attempts INTEGER NOT NULL DEFAULT 0,
                    last_error TEXT,
                    updated_at TEXT NOT NULL
                );
                """
            )
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(todos)")}
            if "end_at" not in columns:
                connection.execute("ALTER TABLE todos ADD COLUMN end_at TEXT")
            if "all_day" not in columns:
                connection.execute(
                    "ALTER TABLE todos ADD COLUMN all_day INTEGER NOT NULL DEFAULT 0"
                )
            if "estimated_minutes" not in columns:
                connection.execute("ALTER TABLE todos ADD COLUMN estimated_minutes INTEGER")

    @staticmethod
    def _todo(row: sqlite3.Row) -> Todo:
        return Todo.model_validate(dict(row))

    def create_todo(self, todo: TodoCreate) -> Todo:
        now = datetime.now(UTC).isoformat()
        due_at = todo.due_at.isoformat() if todo.due_at else None
        end_at = self._resolved_end(todo.due_at, todo.end_at, todo.all_day, todo.estimated_minutes)
        if not todo.allow_overlap:
            self._ensure_available(todo.due_at, end_at, todo.all_day)
        with self.connection() as connection:
            cursor = connection.execute(
                """INSERT INTO todos(title, description, due_at, end_at, all_day,
                   estimated_minutes, priority, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (
                    todo.title.strip(),
                    todo.description.strip(),
                    due_at,
                    end_at.isoformat() if end_at else None,
                    int(todo.all_day),
                    todo.estimated_minutes,
                    todo.priority,
                    now,
                    now,
                ),
            )
            row = connection.execute(
                "SELECT * FROM todos WHERE id = ?", (cursor.lastrowid,)
            ).fetchone()
            self._enqueue_calendar_sync(connection, int(cursor.lastrowid), "upsert")
        return self._todo(row)

    def get_todo(self, todo_id: int) -> Todo:
        with self.connection() as connection:
            row = connection.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
        if row is None:
            raise TodoNotFoundError(f"Todo {todo_id} does not exist")
        return self._todo(row)

    def list_todos(
        self, status: TodoStatus | None = TodoStatus.pending, limit: int = 100
    ) -> list[Todo]:
        query = "SELECT * FROM todos"
        parameters: list[object] = []
        if status is not None:
            query += " WHERE status = ?"
            parameters.append(status)
        query += """ ORDER BY CASE priority
            WHEN 'urgent' THEN 0 WHEN 'high' THEN 1
            WHEN 'normal' THEN 2 ELSE 3 END,
            due_at IS NULL, due_at, created_at LIMIT ?"""
        parameters.append(limit)
        with self.connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
        return [self._todo(row) for row in rows]

    def update_todo(self, todo_id: int, update: TodoUpdate) -> Todo:
        existing = self.get_todo(todo_id)
        values = update.model_dump(exclude_unset=True)
        values.pop("clear_due_at", None)
        values.pop("clear_end_at", None)
        values.pop("allow_overlap", None)
        if update.clear_due_at:
            values["due_at"] = None
            values["end_at"] = None
            values["all_day"] = False
        if update.clear_end_at:
            values["end_at"] = None
        prospective_due = values.get("due_at", existing.due_at)
        prospective_all_day = bool(values.get("all_day", existing.all_day))
        schedule_changed = bool({"due_at", "estimated_minutes", "all_day"}.intersection(values))
        prospective_end = values.get(
            "end_at", None if schedule_changed or update.clear_end_at else existing.end_at
        )
        if prospective_all_day:
            prospective_end = None
            values["end_at"] = None
        elif prospective_due is not None:
            prospective_end = self._resolved_end(
                prospective_due,
                prospective_end,
                False,
                values.get("estimated_minutes", existing.estimated_minutes),
            )
            values["end_at"] = prospective_end
        if prospective_all_day and prospective_due is None:
            raise ValueError("all-day todos require due_at")
        if prospective_end is not None and (
            prospective_due is None or prospective_end <= prospective_due
        ):
            raise ValueError("end_at must be later than due_at")
        prospective_status = values.get("status", existing.status)
        if (
            prospective_status == TodoStatus.pending
            and not update.allow_overlap
            and not prospective_all_day
        ):
            self._ensure_available(
                prospective_due, prospective_end, prospective_all_day, exclude_ids={todo_id}
            )
        if not values:
            return existing
        now = datetime.now(UTC)
        if values.get("status") == TodoStatus.completed and existing.status != TodoStatus.completed:
            values["completed_at"] = now
        elif "status" in values and values["status"] != TodoStatus.completed:
            values["completed_at"] = None
        values["updated_at"] = now
        for key, value in values.items():
            if isinstance(value, datetime):
                values[key] = value.isoformat()
        assignments = ", ".join(f"{key} = ?" for key in values)
        with self.connection() as connection:
            connection.execute(
                f"UPDATE todos SET {assignments} WHERE id = ?",  # noqa: S608 - keys are model fields
                (*values.values(), todo_id),
            )
            row = connection.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            action = (
                "upsert"
                if row["due_at"] is not None and row["status"] == TodoStatus.pending
                else "delete"
            )
            self._enqueue_calendar_sync(connection, todo_id, action)
        return self._todo(row)

    def _resolved_end(
        self,
        due_at: datetime | None,
        end_at: datetime | None,
        all_day: bool,
        estimated_minutes: int | None = None,
    ) -> datetime | None:
        if due_at is None or all_day:
            return None
        return end_at or due_at + timedelta(
            minutes=estimated_minutes or self.default_duration_minutes
        )

    def _ensure_available(
        self,
        due_at: datetime | None,
        end_at: datetime | None,
        all_day: bool,
        exclude_ids: set[int] | None = None,
    ) -> None:
        if due_at is None or all_day:
            return
        candidate_end = self._resolved_end(due_at, end_at, False)
        candidate_start_comparable = self._comparable(due_at)
        candidate_end_comparable = self._comparable(candidate_end)
        conflicts = []
        for todo in self.list_todos(status=TodoStatus.pending, limit=1000):
            if todo.id in (exclude_ids or set()) or todo.due_at is None or todo.all_day:
                continue
            existing_end = self._resolved_end(
                todo.due_at, todo.end_at, False, todo.estimated_minutes
            )
            if (
                existing_end is not None
                and candidate_start_comparable < self._comparable(existing_end)
                and self._comparable(todo.due_at) < candidate_end_comparable
            ):
                conflicts.append(todo)
        if conflicts:
            raise SchedulingConflictError(conflicts)

    @staticmethod
    def _comparable(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    def merge_todos(
        self,
        todo_ids: list[int],
        due_at: datetime,
        end_at: datetime | None = None,
        all_day: bool = False,
        allow_overlap: bool = False,
        title: str = "",
        estimated_minutes: int | None = None,
    ) -> Todo:
        unique_ids = list(dict.fromkeys(todo_ids))
        if len(unique_ids) < 2:
            raise ValueError("merge_todos requires at least two different todo IDs")
        todos = [self.get_todo(todo_id) for todo_id in unique_ids]
        if any(todo.status != TodoStatus.pending for todo in todos):
            raise ValueError("only pending todos can be merged")
        merged_estimate = (
            None
            if all_day
            else estimated_minutes
            or sum(todo.estimated_minutes or self.default_duration_minutes for todo in todos)
        )
        resolved_end = self._resolved_end(due_at, end_at, all_day, merged_estimate)
        if not allow_overlap:
            self._ensure_available(due_at, resolved_end, all_day, set(unique_ids))
        priority_order = {Priority.low: 0, Priority.normal: 1, Priority.high: 2, Priority.urgent: 3}
        merged_title = (title.strip() or " + ".join(todo.title for todo in todos))[:300]
        merged_description = "\n\n".join(
            f"{todo.title}: {todo.description}" if todo.description else todo.title
            for todo in todos
        )[:4000]
        now = datetime.now(UTC).isoformat()
        with self.connection() as connection:
            cursor = connection.execute(
                """INSERT INTO todos(title, description, due_at, end_at, all_day,
                   estimated_minutes, priority, status, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)""",
                (
                    merged_title,
                    merged_description,
                    due_at.isoformat(),
                    resolved_end.isoformat() if resolved_end else None,
                    int(all_day),
                    merged_estimate,
                    max((todo.priority for todo in todos), key=priority_order.get),
                    now,
                    now,
                ),
            )
            merged_id = int(cursor.lastrowid)
            for todo_id in unique_ids:
                connection.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
                self._enqueue_calendar_sync(connection, todo_id, "delete")
            self._enqueue_calendar_sync(connection, merged_id, "upsert")
            row = connection.execute("SELECT * FROM todos WHERE id = ?", (merged_id,)).fetchone()
        return self._todo(row)

    def delete_todo(self, todo_id: int) -> Todo:
        todo = self.get_todo(todo_id)
        with self.connection() as connection:
            connection.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            self._enqueue_calendar_sync(connection, todo_id, "delete")
        return todo

    @staticmethod
    def _enqueue_calendar_sync(connection: sqlite3.Connection, todo_id: int, action: str) -> None:
        connection.execute(
            """INSERT INTO calendar_sync_queue(todo_id, action, attempts, last_error, updated_at)
               VALUES (?, ?, 0, NULL, ?)
               ON CONFLICT(todo_id) DO UPDATE SET action = excluded.action,
                   attempts = 0, last_error = NULL, updated_at = excluded.updated_at""",
            (todo_id, action, datetime.now(UTC).isoformat()),
        )

    def calendar_sync_items(self, limit: int = 100) -> list[dict[str, object]]:
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT todo_id, action, attempts, last_error
                   FROM calendar_sync_queue ORDER BY updated_at, todo_id LIMIT ?""",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def calendar_sync_succeeded(self, todo_id: int) -> None:
        with self.connection() as connection:
            connection.execute("DELETE FROM calendar_sync_queue WHERE todo_id = ?", (todo_id,))

    def calendar_sync_failed(self, todo_id: int, error: str) -> None:
        with self.connection() as connection:
            connection.execute(
                """UPDATE calendar_sync_queue SET attempts = attempts + 1,
                   last_error = ?, updated_at = ? WHERE todo_id = ?""",
                (error[:1000], datetime.now(UTC).isoformat(), todo_id),
            )

    def calendar_sync_pending_count(self) -> int:
        with self.connection() as connection:
            row = connection.execute("SELECT COUNT(*) AS count FROM calendar_sync_queue").fetchone()
        return int(row["count"])

    def reprocess_google_calendar(self, from_date: date | None, include_all_statuses: bool) -> int:
        query = "SELECT id, status FROM todos WHERE due_at IS NOT NULL"
        parameters: list[object] = []
        if from_date is not None:
            query += " AND substr(due_at, 1, 10) >= ?"
            parameters.append(from_date.isoformat())
        if not include_all_statuses:
            query += " AND status = ?"
            parameters.append(TodoStatus.pending)
        with self.connection() as connection:
            rows = connection.execute(query, parameters).fetchall()
            for row in rows:
                action = "upsert" if row["status"] == TodoStatus.pending else "delete"
                self._enqueue_calendar_sync(connection, int(row["id"]), action)
        return len(rows)

    def add_message(self, session_id: str, role: str, content: str, keep: int) -> None:
        with self.connection() as connection:
            connection.execute(
                """INSERT INTO session_messages(session_id, role, content, created_at)
                   VALUES (?, ?, ?, ?)""",
                (session_id, role, content, datetime.now(UTC).isoformat()),
            )
            connection.execute(
                """DELETE FROM session_messages WHERE session_id = ? AND id NOT IN (
                   SELECT id FROM session_messages WHERE session_id = ?
                   ORDER BY id DESC LIMIT ?)""",
                (session_id, session_id, keep),
            )

    def session_history(self, session_id: str, limit: int) -> list[dict[str, str]]:
        with self.connection() as connection:
            rows = connection.execute(
                """SELECT role, content FROM session_messages
                   WHERE session_id = ? ORDER BY id DESC LIMIT ?""",
                (session_id, limit),
            ).fetchall()
        return [dict(row) for row in reversed(rows)]

    def tool_list(self, include_completed: bool = False) -> str:
        status = None if include_completed else TodoStatus.pending
        todos = self.list_todos(status=status, limit=100)
        return json.dumps([todo.model_dump(mode="json") for todo in todos])
