import json
from datetime import datetime
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types
from pydantic import BaseModel

from .calendar import calendar_information
from .config import Settings
from .models import (
    Priority,
    TodoCreate,
    TodoStatus,
    TodoUpdate,
)
from .store import SchedulingConflictError, Store, TodoNotFoundError


class LanguageResult(BaseModel):
    language: str
    english_text: str


class AssistantUnavailableError(RuntimeError):
    pass


class TodoAssistant:
    def __init__(self, store: Store, settings: Settings) -> None:
        self.store = store
        self.settings = settings
        self.client = (
            genai.Client(api_key=settings.gemini_api_key) if settings.gemini_api_key else None
        )

    @staticmethod
    def _conflict_result(exc: SchedulingConflictError) -> str:
        return json.dumps(
            {
                "error": str(exc),
                "conflicts": [
                    {
                        "id": todo.id,
                        "title": todo.title,
                        "start_at": todo.due_at.isoformat() if todo.due_at else None,
                        "end_at": todo.end_at.isoformat() if todo.end_at else None,
                    }
                    for todo in exc.conflicting
                ],
                "resolution": (
                    "Ask whether to choose another time, explicitly overlap, or merge tasks."
                ),
            }
        )

    async def normalize_language(self, text: str) -> LanguageResult:
        if self.client is None:
            raise AssistantUnavailableError("GEMINI_API_KEY is not configured")
        response = await self.client.aio.models.generate_content(
            model=self.settings.gemini_model,
            contents=text,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "Identify the input language. If it is English, copy it unchanged. "
                    "Otherwise translate it faithfully into natural English. "
                    "Do not answer the request."
                ),
                response_mime_type="application/json",
                response_schema=LanguageResult,
                temperature=0,
            ),
        )
        if response.parsed is not None:
            return LanguageResult.model_validate(response.parsed)
        return LanguageResult.model_validate_json(response.text)

    async def respond(self, english_text: str, session_id: str) -> str:
        if self.client is None:
            raise AssistantUnavailableError("GEMINI_API_KEY is not configured")

        def list_todos(include_completed: bool = False) -> str:
            """List todos, ordered by priority and due date.

            Args:
                include_completed: Whether completed and cancelled items should be included.
            """
            return self.store.tool_list(include_completed)

        def add_todo(
            title: str,
            estimated_minutes: int = 0,
            description: str = "",
            due_date: str = "",
            start_at: str = "",
            end_at: str = "",
            priority: str = "normal",
            allow_overlap: bool = False,
        ) -> str:
            """Create one todo. Timed todos require a user-supplied duration estimate.

            Args:
                title: Short actionable title.
                estimated_minutes: User-supplied minutes for a timed task; zero for all-day.
                description: Useful details, or an empty string.
                due_date: ISO date for an all-day task; empty defaults to today's local date.
                start_at: ISO-8601 start including UTC offset; only use for a stated clock time.
                end_at: Optional ISO-8601 end including UTC offset.
                priority: One of low, normal, high, urgent.
                allow_overlap: True only when the user explicitly requests an overlap.
            """
            if due_date and start_at:
                return json.dumps({"error": "Use due_date or start_at, not both"})
            if start_at and estimated_minutes <= 0:
                return json.dumps(
                    {"error": "Ask the user how many minutes the timed task will take"}
                )
            all_day = not bool(start_at)
            parsed_due = (
                datetime.combine(
                    (
                        datetime.fromisoformat(due_date).date()
                        if due_date
                        else datetime.now(ZoneInfo(self.settings.timezone)).date()
                    ),
                    datetime.min.time(),
                    tzinfo=ZoneInfo(self.settings.timezone),
                )
                if all_day
                else datetime.fromisoformat(start_at)
            )
            try:
                todo = self.store.create_todo(
                    TodoCreate(
                        title=title,
                        description=description,
                        due_at=parsed_due,
                        end_at=datetime.fromisoformat(end_at) if end_at else None,
                        all_day=all_day,
                        allow_overlap=allow_overlap,
                        estimated_minutes=estimated_minutes or None,
                        priority=Priority(priority),
                    )
                )
                return todo.model_dump_json()
            except SchedulingConflictError as exc:
                return self._conflict_result(exc)

        def update_todo(
            todo_id: int,
            title: str = "",
            description: str = "",
            due_date: str = "",
            start_at: str = "",
            end_at: str = "",
            estimated_minutes: int = 0,
            priority: str = "",
            status: str = "",
            clear_due_at: bool = False,
            allow_overlap: bool = False,
        ) -> str:
            """Update, complete, or cancel an existing todo; empty fields are left unchanged.

            Args:
                todo_id: Exact numeric ID from list_todos.
                title: Replacement title or empty string.
                description: Replacement detail or empty string.
                due_date: Replacement ISO date; makes this an all-day task.
                start_at: Replacement timed ISO-8601 start including UTC offset.
                end_at: Replacement timed ISO-8601 end including UTC offset.
                estimated_minutes: Replacement user-supplied estimate, or zero to retain it.
                priority: Replacement low, normal, high, urgent, or empty string.
                status: Replacement pending, completed, cancelled, or empty string.
                clear_due_at: Set true to remove the existing deadline.
                allow_overlap: True only when the user explicitly requests an overlap.
            """
            if due_date and start_at:
                return json.dumps({"error": "Use due_date or start_at, not both"})
            payload: dict[str, object] = {
                "clear_due_at": clear_due_at,
                "allow_overlap": allow_overlap,
            }
            if title:
                payload["title"] = title
            if description:
                payload["description"] = description
            if due_date:
                payload["due_at"] = datetime.combine(
                    datetime.fromisoformat(due_date).date(),
                    datetime.min.time(),
                    tzinfo=ZoneInfo(self.settings.timezone),
                )
                payload["all_day"] = True
            elif start_at:
                payload["due_at"] = datetime.fromisoformat(start_at)
                payload["all_day"] = False
            if end_at:
                payload["end_at"] = datetime.fromisoformat(end_at)
            if estimated_minutes:
                payload["estimated_minutes"] = estimated_minutes
            if priority:
                payload["priority"] = Priority(priority)
            if status:
                payload["status"] = TodoStatus(status)
            try:
                todo = self.store.update_todo(todo_id, TodoUpdate(**payload))
                return todo.model_dump_json()
            except TodoNotFoundError as exc:
                return json.dumps({"error": str(exc)})
            except SchedulingConflictError as exc:
                return self._conflict_result(exc)

        def merge_todos(
            todo_ids: list[int],
            estimated_minutes: int = 0,
            title: str = "",
            due_date: str = "",
            start_at: str = "",
            end_at: str = "",
            allow_overlap: bool = False,
        ) -> str:
            """Replace at least two pending todos with one combined scheduled todo.

            Args:
                todo_ids: Exact IDs from list_todos to combine.
                estimated_minutes: User-supplied minutes for a timed merge; zero for all-day.
                title: Optional replacement title; empty combines the original titles.
                due_date: ISO date for an all-day merged task; empty defaults to today.
                start_at: ISO-8601 timed start, only when the user stated a clock time.
                end_at: Optional ISO-8601 timed end.
                allow_overlap: True only when the user explicitly requests an overlap.
            """
            if due_date and start_at:
                return json.dumps({"error": "Use due_date or start_at, not both"})
            if start_at and estimated_minutes <= 0:
                return json.dumps(
                    {"error": "Ask the user how many minutes the timed task will take"}
                )
            all_day = not bool(start_at)
            due = (
                datetime.combine(
                    (
                        datetime.fromisoformat(due_date).date()
                        if due_date
                        else datetime.now(ZoneInfo(self.settings.timezone)).date()
                    ),
                    datetime.min.time(),
                    tzinfo=ZoneInfo(self.settings.timezone),
                )
                if all_day
                else datetime.fromisoformat(start_at)
            )
            try:
                return self.store.merge_todos(
                    todo_ids,
                    due,
                    datetime.fromisoformat(end_at) if end_at else None,
                    all_day,
                    allow_overlap,
                    title,
                    estimated_minutes or None,
                ).model_dump_json()
            except (TodoNotFoundError, ValueError) as exc:
                if isinstance(exc, SchedulingConflictError):
                    return self._conflict_result(exc)
                return json.dumps({"error": str(exc)})

        def delete_todo(todo_id: int) -> str:
            """Permanently delete one todo by its exact numeric ID.

            Args:
                todo_id: Exact numeric ID from list_todos.
            """
            try:
                return self.store.delete_todo(todo_id).model_dump_json()
            except TodoNotFoundError as exc:
                return json.dumps({"error": str(exc)})

        def check_date(
            date: str = "",
            offset_days: int = 0,
            compare_to: str = "",
        ) -> str:
            """Check local dates and perform reliable calendar calculations.

            Args:
                date: ISO date (YYYY-MM-DD) to inspect, or empty for today's local date.
                offset_days: Whole days to add to or subtract from date.
                compare_to: Optional ISO date to compare with the resulting date.
            """
            return calendar_information(
                self.settings.timezone,
                date_value=date,
                offset_days=offset_days,
                compare_to=compare_to,
            )

        history = self.store.session_history(session_id, self.settings.max_session_messages)
        now = datetime.now(ZoneInfo(self.settings.timezone))
        prompt = (
            f"Current local date/time: {now.isoformat()} ({self.settings.timezone}).\n"
            f"Recent conversation JSON: {json.dumps(history)}\n"
            f"Current user request in English: {english_text}"
        )
        response = await self.client.aio.models.generate_content(
            model=self.settings.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are Pigion, a concise voice-first todo assistant. Use the provided "
                    "tools for every read or mutation; never claim a change without a "
                    "successful tool result. Resolve relative dates from the supplied local "
                    "time. Use check_date for calendar questions and calendar arithmetic, "
                    "including when resolving relative todo dates. For a timed task only, require "
                    "the user to state how long they estimate it will take; ask one short question "
                    "if that estimate is missing. Never request a duration estimate for an all-day "
                    "task. A task without an explicit "
                    "clock time is all-day by default, using today if no date was stated. Never "
                    "invent a clock time. "
                    "Timed todos "
                    "are mirrored by the server to Google Calendar with alerts one hour before "
                    "and at their start time. Scheduling conflicts are rejected. Only retry with "
                    "allow_overlap=true if the user explicitly asks to overlap or confirms it "
                    "after you report the conflict. Use merge_todos when the user asks to "
                    "combine existing "
                    "tasks into one time block. Never ask the user for a todo ID. Call list_todos "
                    "and resolve a uniquely matching title or description yourself. If multiple "
                    "todos plausibly match, ask which one using their human-readable titles. Use "
                    "recent conversation history to finish a pending action when the user answers "
                    "a clarification; do not merely acknowledge their answer. Ask a short "
                    "clarifying question when a destructive request remains ambiguous after "
                    "listing. If asked to explain a todo, expand it "
                    "into practical steps "
                    "without changing it unless asked. Responses are spoken aloud: use plain "
                    "sentences and avoid markdown, URLs, tables, and long enumerations."
                ),
                tools=[
                    list_todos,
                    add_todo,
                    update_todo,
                    merge_todos,
                    delete_todo,
                    check_date,
                ],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=8
                ),
                temperature=0.2,
            ),
        )
        answer = (response.text or "I couldn't produce a response. Please try again.").strip()
        self.store.add_message(session_id, "user", english_text, self.settings.max_session_messages)
        self.store.add_message(session_id, "assistant", answer, self.settings.max_session_messages)
        return answer

    async def close(self) -> None:
        if self.client is not None:
            await self.client.aio.aclose()
            self.client.close()
