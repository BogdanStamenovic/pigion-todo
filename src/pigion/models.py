from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class Priority(StrEnum):
    low = "low"
    normal = "normal"
    high = "high"
    urgent = "urgent"


class TodoStatus(StrEnum):
    pending = "pending"
    completed = "completed"
    cancelled = "cancelled"


class TodoCreate(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    description: str = Field(default="", max_length=4000)
    due_at: datetime | None = None
    end_at: datetime | None = None
    all_day: bool = False
    allow_overlap: bool = Field(default=False, exclude=True)
    estimated_minutes: int | None = Field(default=None, ge=1, le=10080)
    priority: Priority = Priority.normal

    @model_validator(mode="after")
    def validate_schedule(self):
        if self.all_day and self.due_at is None:
            raise ValueError("all-day todos require due_at")
        if self.all_day and self.end_at is not None:
            raise ValueError("all-day todos cannot have end_at")
        if self.end_at is not None and (self.due_at is None or self.end_at <= self.due_at):
            raise ValueError("end_at must be later than due_at")
        return self


class TodoUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    due_at: datetime | None = None
    end_at: datetime | None = None
    clear_due_at: bool = False
    clear_end_at: bool = False
    all_day: bool | None = None
    allow_overlap: bool = Field(default=False, exclude=True)
    estimated_minutes: int | None = Field(default=None, ge=1, le=10080)
    priority: Priority | None = None
    status: TodoStatus | None = None


class Todo(BaseModel):
    id: int
    title: str
    description: str
    due_at: datetime | None
    end_at: datetime | None = None
    all_day: bool = False
    estimated_minutes: int | None = None
    priority: Priority
    status: TodoStatus
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class VoiceRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    session_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")
    client: str = Field(default="unknown", max_length=40)


class CalendarEventAction(StrEnum):
    upsert = "upsert"
    delete = "delete"


class CalendarEventInstruction(BaseModel):
    action: CalendarEventAction
    todo_id: int
    title: str
    description: str = ""
    start_at: datetime | None = None
    end_at: datetime | None = None
    timezone: str
    notification_minutes_before: list[int] = Field(default_factory=lambda: [60, 0])


class VoiceResponse(BaseModel):
    response: str
    session_id: str
    detected_language: str
    translated_text: str
    calendar_events: list[CalendarEventInstruction] = Field(default_factory=list)


class HealthResponse(BaseModel):
    status: str
    database: str
    llm_configured: bool
    google_calendar_configured: bool = False
    calendar_sync_pending: int = 0
