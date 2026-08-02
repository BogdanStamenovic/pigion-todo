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
from .store import Store, TodoNotFoundError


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
            description: str = "",
            due_at: str = "",
            priority: str = "normal",
        ) -> str:
            """Create one todo. Use an ISO-8601 due_at with timezone, or an empty string.

            Args:
                title: Short actionable title.
                description: Useful details, or an empty string.
                due_at: ISO-8601 deadline including UTC offset, or an empty string.
                priority: One of low, normal, high, urgent.
            """
            parsed_due = datetime.fromisoformat(due_at) if due_at else None
            todo = self.store.create_todo(
                TodoCreate(
                    title=title,
                    description=description,
                    due_at=parsed_due,
                    priority=Priority(priority),
                )
            )
            return todo.model_dump_json()

        def update_todo(
            todo_id: int,
            title: str = "",
            description: str = "",
            due_at: str = "",
            priority: str = "",
            status: str = "",
            clear_due_at: bool = False,
        ) -> str:
            """Update, complete, or cancel an existing todo; empty fields are left unchanged.

            Args:
                todo_id: Exact numeric ID from list_todos.
                title: Replacement title or empty string.
                description: Replacement detail or empty string.
                due_at: Replacement ISO-8601 deadline with timezone or empty string.
                priority: Replacement low, normal, high, urgent, or empty string.
                status: Replacement pending, completed, cancelled, or empty string.
                clear_due_at: Set true to remove the existing deadline.
            """
            payload: dict[str, object] = {"clear_due_at": clear_due_at}
            if title:
                payload["title"] = title
            if description:
                payload["description"] = description
            if due_at:
                payload["due_at"] = datetime.fromisoformat(due_at)
            if priority:
                payload["priority"] = Priority(priority)
            if status:
                payload["status"] = TodoStatus(status)
            try:
                todo = self.store.update_todo(todo_id, TodoUpdate(**payload))
                return todo.model_dump_json()
            except TodoNotFoundError as exc:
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
                    "including when resolving relative todo deadlines. Ask a short clarifying "
                    "question if a requested reminder has no specific start time. Timed todos "
                    "are mirrored by the server to Google Calendar with alerts one hour before "
                    "and at their start time. Ask a short clarifying question when a "
                    "destructive request is ambiguous. If asked to explain a todo, expand it "
                    "into practical steps "
                    "without changing it unless asked. Responses are spoken aloud: use plain "
                    "sentences and avoid markdown, URLs, tables, and long enumerations."
                ),
                tools=[list_todos, add_todo, update_todo, delete_todo, check_date],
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
