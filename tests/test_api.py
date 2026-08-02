from pathlib import Path

from fastapi.testclient import TestClient

from pigion.api import create_app
from pigion.config import Settings
from pigion.models import VoiceResponse

KEY = "test-key-that-is-long-enough"


def settings(path: Path) -> Settings:
    return Settings(api_key=KEY, database_path=path, timezone="UTC")


def test_health_is_public_and_todos_require_auth(tmp_path):
    with TestClient(create_app(settings(tmp_path / "api.db"))) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert client.get("/api/v1/todos").status_code == 401


def test_crud(tmp_path):
    headers = {"X-Pigion-Key": KEY}
    with TestClient(create_app(settings(tmp_path / "api.db"))) as client:
        created = client.post(
            "/api/v1/todos",
            headers=headers,
            json={"title": "Buy beans", "priority": "high"},
        )
        assert created.status_code == 201
        todo_id = created.json()["id"]
        assert client.get("/api/v1/todos", headers=headers).json()[0]["title"] == "Buy beans"
        updated = client.patch(
            f"/api/v1/todos/{todo_id}",
            headers=headers,
            json={"status": "completed"},
        )
        assert updated.json()["completed_at"] is not None
        assert client.delete(f"/api/v1/todos/{todo_id}", headers=headers).status_code == 200
        assert client.get(f"/api/v1/todos/{todo_id}", headers=headers).status_code == 404


def test_voice_requires_gemini_key(tmp_path):
    with TestClient(create_app(settings(tmp_path / "api.db"))) as client:
        response = client.post(
            "/api/v1/voice",
            headers={"X-Pigion-Key": KEY},
            json={"text": "list my todos", "session_id": "test-session"},
        )
        assert response.status_code == 503


def test_voice_response_keeps_calendar_events_optional_for_existing_clients():
    response = VoiceResponse(
        response="Done.",
        session_id="test-session",
        detected_language="English",
        translated_text="Done.",
    )

    assert response.calendar_events == []


def test_api_rejects_overlap_unless_explicitly_allowed(tmp_path):
    headers = {"X-Pigion-Key": KEY}
    payload = {
        "title": "First",
        "due_at": "2099-01-01T09:00:00+00:00",
        "estimated_minutes": 60,
    }
    with TestClient(create_app(settings(tmp_path / "api.db"))) as client:
        assert client.post("/api/v1/todos", headers=headers, json=payload).status_code == 201
        blocked = client.post("/api/v1/todos", headers=headers, json={**payload, "title": "Second"})
        allowed = client.post(
            "/api/v1/todos",
            headers=headers,
            json={**payload, "title": "Second", "allow_overlap": True},
        )

    assert blocked.status_code == 409
    assert allowed.status_code == 201
