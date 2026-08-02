from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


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
    priority: Priority = Priority.normal


class TodoUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    description: str | None = Field(default=None, max_length=4000)
    due_at: datetime | None = None
    clear_due_at: bool = False
    priority: Priority | None = None
    status: TodoStatus | None = None


class Todo(BaseModel):
    id: int
    title: str
    description: str
    due_at: datetime | None
    priority: Priority
    status: TodoStatus
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class VoiceRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    session_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9._:-]+$")
    client: str = Field(default="unknown", max_length=40)


class VoiceResponse(BaseModel):
    response: str
    session_id: str
    detected_language: str
    translated_text: str


class HealthResponse(BaseModel):
    status: str
    database: str
    llm_configured: bool
