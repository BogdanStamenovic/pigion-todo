import asyncio
import hmac
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status

from .assistant import AssistantUnavailableError, TodoAssistant
from .config import Settings, get_settings
from .google_calendar import GoogleCalendarSync
from .models import (
    HealthResponse,
    Todo,
    TodoCreate,
    TodoStatus,
    TodoUpdate,
    VoiceRequest,
    VoiceResponse,
)
from .store import SchedulingConflictError, Store, TodoNotFoundError


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved = settings or get_settings()
    store = Store(resolved.database_path, resolved.calendar_event_duration_minutes)
    assistant = TodoAssistant(store, resolved)
    calendar_sync = GoogleCalendarSync(store, resolved)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        store.initialize()
        calendar_task = (
            asyncio.create_task(calendar_sync.run()) if calendar_sync.configured else None
        )
        yield
        calendar_sync.stop()
        if calendar_task is not None:
            await calendar_task
        await assistant.close()

    app = FastAPI(
        title="Pigion Todo API",
        version="0.1.0",
        description="Private todo and natural-language voice API.",
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.assistant = assistant
    app.state.settings = resolved
    app.state.calendar_sync = calendar_sync

    def authenticate(x_pigion_key: str | None = Header(default=None)) -> None:
        if x_pigion_key is None or not hmac.compare_digest(x_pigion_key, resolved.api_key):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid API key")

    def todo_or_404(todo_id: int) -> Todo:
        try:
            return store.get_todo(todo_id)
        except TodoNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            database="ok",
            llm_configured=bool(resolved.gemini_api_key),
            google_calendar_configured=calendar_sync.configured,
            calendar_sync_pending=store.calendar_sync_pending_count(),
        )

    @app.get("/api/v1/todos", response_model=list[Todo], dependencies=[Depends(authenticate)])
    def list_todos(
        todo_status: Annotated[TodoStatus | None, Query(alias="status")] = TodoStatus.pending,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
    ) -> list[Todo]:
        return store.list_todos(todo_status, limit)

    @app.post(
        "/api/v1/todos",
        response_model=Todo,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(authenticate)],
    )
    def create_todo(todo: TodoCreate) -> Todo:
        try:
            created = store.create_todo(todo)
        except SchedulingConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        calendar_sync.wake()
        return created

    @app.get("/api/v1/todos/{todo_id}", response_model=Todo, dependencies=[Depends(authenticate)])
    def get_todo(todo_id: int) -> Todo:
        return todo_or_404(todo_id)

    @app.patch("/api/v1/todos/{todo_id}", response_model=Todo, dependencies=[Depends(authenticate)])
    def update_todo(todo_id: int, update: TodoUpdate) -> Todo:
        todo_or_404(todo_id)
        try:
            updated = store.update_todo(todo_id, update)
        except SchedulingConflictError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        calendar_sync.wake()
        return updated

    @app.delete(
        "/api/v1/todos/{todo_id}", response_model=Todo, dependencies=[Depends(authenticate)]
    )
    def delete_todo(todo_id: int) -> Todo:
        todo_or_404(todo_id)
        deleted = store.delete_todo(todo_id)
        calendar_sync.wake()
        return deleted

    @app.post("/api/v1/voice", response_model=VoiceResponse, dependencies=[Depends(authenticate)])
    async def voice(payload: VoiceRequest, request: Request) -> VoiceResponse:
        try:
            language = await request.app.state.assistant.normalize_language(payload.text)
            answer = await request.app.state.assistant.respond(
                language.english_text, payload.session_id
            )
            calendar_sync.wake()
        except AssistantUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Gemini request failed: {exc}") from exc
        return VoiceResponse(
            response=answer,
            session_id=payload.session_id,
            detected_language=language.language,
            translated_text=language.english_text,
            calendar_events=[],
        )

    return app
