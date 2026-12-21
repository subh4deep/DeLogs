"""Automated tests for the DeLogs Log Ingestion API against PostgreSQL."""

import uuid
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.log_event import LogEvent
from app.models.project import Project
from app.schemas.log_event import MAX_BATCH_SIZE
from app.services.log_service import ingest_log_batch


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def test_health_endpoint_stays_connected(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "connected"


def test_ingest_single_log_and_verify_persisted(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 30, 0, tzinfo=timezone.utc)
    payload = {
        "level": "ERROR",
        "message": "Database connection pool exhausted",
        "source": "payment-api",
        "timestamp": _iso(ts),
        "metadata": {"service": "payments", "retry_count": 3},
    }

    response = client.post(f"/api/v1/projects/{test_project.id}/logs", json=payload)
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["project_id"] == str(test_project.id)
    assert body["level"] == "ERROR"
    assert body["message"] == "Database connection pool exhausted"
    assert body["source"] == "payment-api"
    assert body["metadata"] == {"service": "payments", "retry_count": 3}
    assert "id" in body
    assert "created_at" in body

    stored = db_session.execute(
        select(LogEvent).where(LogEvent.id == uuid.UUID(body["id"]))
    ).scalar_one_or_none()
    assert stored is not None
    assert stored.project_id == test_project.id
    assert stored.event_metadata == {"service": "payments", "retry_count": 3}


def test_ingest_single_log_defaults_metadata_and_normalizes_source(
    client: TestClient,
    test_project: Project,
) -> None:
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "INFO",
            "message": "  Service started  ",
            "source": "   ",
            "timestamp": "2026-12-21T10:00:00Z",
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["message"] == "Service started"
    assert body["source"] is None
    assert body["metadata"] == {}


def test_ingest_batch_all_valid_single_transaction(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    base_ts = datetime(2026, 12, 21, 11, 0, 0, tzinfo=timezone.utc)
    events = [
        {
            "level": "INFO",
            "message": f"Batch event {i}",
            "source": "worker",
            "timestamp": _iso(base_ts + timedelta(seconds=i)),
            "metadata": {"idx": i},
        }
        for i in range(5)
    ]

    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={"events": events},
    )
    assert response.status_code == 201, response.text

    body = response.json()
    assert body["total_count"] == 5
    assert body["accepted_count"] == 5
    assert body["rejected_count"] == 0
    assert len(body["ingested_ids"]) == 5
    assert body["errors"] == []

    stored_count = db_session.execute(
        select(func.count(LogEvent.id)).where(LogEvent.project_id == test_project.id)
    ).scalar_one()
    assert stored_count == 5


def test_batch_service_commits_once_for_multiple_events(
    db_session: Session,
    test_project: Project,
    monkeypatch,
) -> None:
    commit_calls = 0
    original_commit = db_session.commit

    def counting_commit() -> None:
        nonlocal commit_calls
        commit_calls += 1
        original_commit()

    monkeypatch.setattr(db_session, "commit", counting_commit)

    base_ts = datetime(2026, 12, 21, 11, 30, 0, tzinfo=timezone.utc)
    result = ingest_log_batch(
        db_session,
        test_project.id,
        [
            {"level": "WARNING", "message": "Slow query 1", "timestamp": _iso(base_ts)},
            {"level": "ERROR", "message": "Timeout 2", "timestamp": _iso(base_ts)},
            {"level": "CRITICAL", "message": "Crash 3", "timestamp": _iso(base_ts)},
        ],
    )
    assert result.accepted_count == 3
    assert result.rejected_count == 0
    assert commit_calls == 1


def test_ingest_batch_partial_validation(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    base_ts = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)
    payload = {
        "events": [
            {"level": "INFO", "message": "Valid 1", "timestamp": _iso(base_ts)},
            {"level": "DEBUG", "message": "Invalid level", "timestamp": _iso(base_ts)},
            {"level": "ERROR", "message": "   ", "timestamp": _iso(base_ts)},
            {"level": "WARNING", "message": "Bad ts", "timestamp": "not-a-timestamp"},
            {"level": "CRITICAL", "message": "Valid 2", "timestamp": _iso(base_ts)},
        ]
    }

    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json=payload,
    )
    assert response.status_code == 207, response.text

    body = response.json()
    assert body["total_count"] == 5
    assert body["accepted_count"] == 2
    assert body["rejected_count"] == 3
    assert len(body["ingested_ids"]) == 2

    rejected_indices = [err["index"] for err in body["errors"]]
    assert rejected_indices == [1, 2, 3]

    stored_count = db_session.execute(
        select(func.count(LogEvent.id)).where(LogEvent.project_id == test_project.id)
    ).scalar_one()
    assert stored_count == 2


def test_ingest_batch_all_invalid_returns_422(
    client: TestClient,
    test_project: Project,
) -> None:
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={
            "events": [
                {"level": "TRACE", "message": "Nope", "timestamp": "2026-12-21T12:00:00Z"},
            ]
        },
    )
    assert response.status_code == 422
    body = response.json()
    assert body["accepted_count"] == 0
    assert body["rejected_count"] == 1


def test_ingest_batch_rejects_empty_and_oversized(
    client: TestClient,
    test_project: Project,
) -> None:
    empty_resp = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={"events": []},
    )
    assert empty_resp.status_code == 422

    oversized = [
        {"level": "INFO", "message": "x", "timestamp": "2026-12-21T12:00:00Z"}
        for _ in range(MAX_BATCH_SIZE + 1)
    ]
    oversized_resp = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={"events": oversized},
    )
    assert oversized_resp.status_code == 422


def test_invalid_log_level_rejected(
    client: TestClient,
    test_project: Project,
) -> None:
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "DEBUG",
            "message": "Invalid level message",
            "timestamp": "2026-12-21T10:00:00Z",
        },
    )
    assert response.status_code == 422


def test_empty_message_rejected(
    client: TestClient,
    test_project: Project,
) -> None:
    for bad_message in ("", "   \n\t "):
        response = client.post(
            f"/api/v1/projects/{test_project.id}/logs",
            json={
                "level": "ERROR",
                "message": bad_message,
                "timestamp": "2026-12-21T10:00:00Z",
            },
        )
        assert response.status_code == 422


def test_invalid_timestamp_rejected(
    client: TestClient,
    test_project: Project,
) -> None:
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Bad timestamp",
            "timestamp": "not-a-real-timestamp",
        },
    )
    assert response.status_code == 422


def test_missing_project_returns_404(client: TestClient) -> None:
    missing_id = uuid.uuid4()
    event = {
        "level": "INFO",
        "message": "Hello",
        "timestamp": "2026-12-21T10:00:00Z",
    }

    assert client.post(f"/api/v1/projects/{missing_id}/logs", json=event).status_code == 404
    assert (
        client.post(f"/api/v1/projects/{missing_id}/logs/batch", json={"events": [event]}).status_code
        == 404
    )
    assert client.get(f"/api/v1/projects/{missing_id}/logs").status_code == 404


def test_invalid_project_uuid_returns_422(client: TestClient) -> None:
    event = {
        "level": "INFO",
        "message": "Hello",
        "timestamp": "2026-12-21T10:00:00Z",
    }

    assert client.post("/api/v1/projects/not-a-uuid/logs", json=event).status_code == 422
    assert (
        client.post("/api/v1/projects/not-a-uuid/logs/batch", json={"events": [event]}).status_code
        == 422
    )
    assert client.get("/api/v1/projects/not-a-uuid/logs").status_code == 422


def test_list_logs_pagination_ordering_and_filters(
    client: TestClient,
    test_project: Project,
) -> None:
    base_ts = datetime(2026, 12, 21, 9, 0, 0, tzinfo=timezone.utc)
    events = [
        {"level": "INFO", "message": "log-0", "timestamp": _iso(base_ts + timedelta(minutes=0))},
        {"level": "WARNING", "message": "log-1", "timestamp": _iso(base_ts + timedelta(minutes=10))},
        {"level": "ERROR", "message": "log-2", "timestamp": _iso(base_ts + timedelta(minutes=20))},
        {"level": "ERROR", "message": "log-3", "timestamp": _iso(base_ts + timedelta(minutes=30))},
        {"level": "CRITICAL", "message": "log-4", "timestamp": _iso(base_ts + timedelta(minutes=40))},
    ]
    ingest = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={"events": events},
    )
    assert ingest.status_code == 201

    # Newest first + pagination
    page1 = client.get(f"/api/v1/projects/{test_project.id}/logs", params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    body1 = page1.json()
    assert body1["total"] == 5
    assert body1["limit"] == 2
    assert body1["offset"] == 0
    assert [item["message"] for item in body1["items"]] == ["log-4", "log-3"]

    page2 = client.get(f"/api/v1/projects/{test_project.id}/logs", params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    assert [item["message"] for item in page2.json()["items"]] == ["log-2", "log-1"]

    # Level filter
    errors_resp = client.get(
        f"/api/v1/projects/{test_project.id}/logs",
        params={"level": "ERROR"},
    )
    assert errors_resp.status_code == 200
    errors_body = errors_resp.json()
    assert errors_body["total"] == 2
    assert [item["message"] for item in errors_body["items"]] == ["log-3", "log-2"]

    # Time range filter
    window_resp = client.get(
        f"/api/v1/projects/{test_project.id}/logs",
        params={
            "start_time": _iso(base_ts + timedelta(minutes=10)),
            "end_time": _iso(base_ts + timedelta(minutes=30)),
        },
    )
    assert window_resp.status_code == 200
    window_body = window_resp.json()
    assert window_body["total"] == 3
    assert [item["message"] for item in window_body["items"]] == ["log-3", "log-2", "log-1"]

    # Combined filter
    combined_resp = client.get(
        f"/api/v1/projects/{test_project.id}/logs",
        params={
            "level": "ERROR",
            "start_time": _iso(base_ts + timedelta(minutes=25)),
        },
    )
    assert combined_resp.status_code == 200
    combined_body = combined_resp.json()
    assert combined_body["total"] == 1
    assert combined_body["items"][0]["message"] == "log-3"

    # Invalid time range
    invalid_range = client.get(
        f"/api/v1/projects/{test_project.id}/logs",
        params={
            "start_time": _iso(base_ts + timedelta(minutes=30)),
            "end_time": _iso(base_ts + timedelta(minutes=10)),
        },
    )
    assert invalid_range.status_code == 422
