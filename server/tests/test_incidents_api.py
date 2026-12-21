"""Integration tests for the Incident Detection & Grouping Engine against PostgreSQL."""

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_engine
from app.models.incident import Incident
from app.models.log_event import LogEvent
from app.models.project import Project
from app.schemas.log_event import LogEventCreate
from app.services.incident_detection_service import (
    normalize_error_message,
    process_log_for_incident,
)
from app.services.log_service import ingest_single_log


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def test_normalize_error_message_handles_dynamic_tokens_without_over_normalizing() -> None:
    msg1 = (
        "Timeout for request 550e8400-e29b-41d4-a716-446655440000 "
        "from 192.168.1.10 at 2026-12-21T10:00:00Z for order 12345"
    )
    msg2 = (
        "Timeout for request 999e8400-e29b-41d4-a716-446655449999 "
        "from 10.0.0.42 at 2026-12-21T10:05:12.500Z for order 67890"
    )
    assert normalize_error_message(msg1) == normalize_error_message(msg2)

    # Preserve meaningful error differences and HTTP status codes.
    assert normalize_error_message("Database connection timeout") != normalize_error_message(
        "Redis connection timeout"
    )
    assert normalize_error_message("HTTP 500 error") != normalize_error_message("HTTP 404 error")
    assert normalize_error_message("KeyError in OrderService") != normalize_error_message(
        "ValueError in OrderService"
    )


def test_error_log_creates_high_incident(
    client: TestClient,
    db_session: Session,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Database connection timeout for user 42",
            "source": "checkout-api",
            "timestamp": _iso(ts),
        },
    )
    assert response.status_code == 201
    log_body = response.json()
    assert log_body["incident_id"] is not None

    incident_resp = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{log_body['incident_id']}"
    )
    assert incident_resp.status_code == 200
    incident = incident_resp.json()
    assert incident["project_id"] == str(test_project.id)
    assert incident["status"] == "OPEN"
    assert incident["severity"] == "HIGH"
    assert incident["occurrence_count"] == 1
    assert incident["first_seen"] == incident["last_seen"]
    assert incident["fingerprint"]
    assert "checkout-api" in incident["title"]

    stored_log = db_session.execute(
        select(LogEvent).where(LogEvent.id == uuid.UUID(log_body["id"]))
    ).scalar_one()
    assert str(stored_log.incident_id) == incident["id"]


def test_critical_log_creates_critical_incident(
    client: TestClient,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    response = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "CRITICAL",
            "message": "Primary database unreachable",
            "source": "db-proxy",
            "timestamp": _iso(ts),
        },
    )
    assert response.status_code == 201
    incident_id = response.json()["incident_id"]
    assert incident_id is not None

    detail = client.get(f"/api/v1/projects/{test_project.id}/incidents/{incident_id}").json()
    assert detail["status"] == "OPEN"
    assert detail["severity"] == "CRITICAL"
    assert detail["occurrence_count"] == 1


def test_matching_logs_within_window_group_and_update_timestamps(
    client: TestClient,
    test_project: Project,
) -> None:
    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    t1 = t0 + timedelta(minutes=4)
    t2 = t0 + timedelta(minutes=9)

    r0 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Failed order 1001 from 192.168.1.1",
            "source": "billing",
            "timestamp": _iso(t0),
        },
    )
    r1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Failed order 2002 from 10.0.0.5",
            "source": "billing",
            "timestamp": _iso(t1),
        },
    )
    r2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Failed order 3003 from 172.16.0.9",
            "source": "billing",
            "timestamp": _iso(t2),
        },
    )
    assert r0.status_code == r1.status_code == r2.status_code == 201

    inc_id = r0.json()["incident_id"]
    assert r1.json()["incident_id"] == inc_id
    assert r2.json()["incident_id"] == inc_id

    detail = client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc_id}").json()
    assert detail["occurrence_count"] == 3
    assert datetime.fromisoformat(detail["first_seen"]) == t0
    assert datetime.fromisoformat(detail["last_seen"]) == t2


def test_different_projects_create_separate_incidents(
    client: TestClient,
    test_project: Project,
    second_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    payload = {
        "level": "ERROR",
        "message": "Shared failure message",
        "source": "api",
        "timestamp": _iso(ts),
    }

    r1 = client.post(f"/api/v1/projects/{test_project.id}/logs", json=payload)
    r2 = client.post(f"/api/v1/projects/{second_project.id}/logs", json=payload)
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["incident_id"] != r2.json()["incident_id"]

    # Cross-project incident lookup must return 404.
    cross_get = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{r2.json()['incident_id']}"
    )
    assert cross_get.status_code == 404


def test_different_sources_create_separate_incidents(
    client: TestClient,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    r1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Timeout reached", "source": "auth-api", "timestamp": _iso(ts)},
    )
    r2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Timeout reached", "source": "billing-api", "timestamp": _iso(ts)},
    )
    assert r1.json()["incident_id"] != r2.json()["incident_id"]


def test_different_normalized_messages_create_separate_incidents(
    client: TestClient,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    r1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Database connection timeout", "source": "api", "timestamp": _iso(ts)},
    )
    r2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Redis connection timeout", "source": "api", "timestamp": _iso(ts)},
    )
    assert r1.json()["incident_id"] != r2.json()["incident_id"]


def test_logs_outside_grouping_window_create_new_incident(
    client: TestClient,
    test_project: Project,
) -> None:
    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    t_later = t0 + timedelta(minutes=11)

    r1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Queue stalled", "source": "worker", "timestamp": _iso(t0)},
    )
    r2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Queue stalled", "source": "worker", "timestamp": _iso(t_later)},
    )
    assert r1.status_code == r2.status_code == 201
    assert r1.json()["incident_id"] != r2.json()["incident_id"]

    # Both incidents remain OPEN (no automated resolution).
    inc_list = client.get(f"/api/v1/projects/{test_project.id}/incidents").json()
    assert inc_list["total"] == 2
    assert all(item["status"] == "OPEN" for item in inc_list["items"])


def test_info_and_warning_logs_do_not_create_incidents(
    client: TestClient,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    for level in ("INFO", "WARNING"):
        resp = client.post(
            f"/api/v1/projects/{test_project.id}/logs",
            json={"level": level, "message": f"Non-incident {level}", "source": "api", "timestamp": _iso(ts)},
        )
        assert resp.status_code == 201
        assert resp.json()["incident_id"] is None

    inc_list = client.get(f"/api/v1/projects/{test_project.id}/incidents").json()
    assert inc_list["total"] == 0


def test_severity_escalates_to_critical_and_never_downgrades(
    client: TestClient,
    test_project: Project,
) -> None:
    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    r_err1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Payment gateway failure", "source": "pay", "timestamp": _iso(t0)},
    )
    inc_id = r_err1.json()["incident_id"]
    assert client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc_id}").json()["severity"] == "HIGH"

    r_crit = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "CRITICAL",
            "message": "Payment gateway failure",
            "source": "pay",
            "timestamp": _iso(t0 + timedelta(minutes=2)),
        },
    )
    assert r_crit.json()["incident_id"] == inc_id
    assert client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc_id}").json()["severity"] == "CRITICAL"

    r_err2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Payment gateway failure",
            "source": "pay",
            "timestamp": _iso(t0 + timedelta(minutes=4)),
        },
    )
    assert r_err2.json()["incident_id"] == inc_id
    detail = client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc_id}").json()
    assert detail["severity"] == "CRITICAL"
    assert detail["occurrence_count"] == 3


def test_resolved_incident_is_not_reused_and_lifecycle_patch_works(
    client: TestClient,
    test_project: Project,
) -> None:
    t0 = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    r1 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={"level": "ERROR", "message": "Cache miss storm", "source": "api", "timestamp": _iso(t0)},
    )
    inc1_id = r1.json()["incident_id"]

    # Transition OPEN -> INVESTIGATING: still receives matching logs.
    inv_resp = client.patch(
        f"/api/v1/projects/{test_project.id}/incidents/{inc1_id}",
        json={"status": "INVESTIGATING"},
    )
    assert inv_resp.status_code == 200
    assert inv_resp.json()["status"] == "INVESTIGATING"

    r2 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Cache miss storm",
            "source": "api",
            "timestamp": _iso(t0 + timedelta(minutes=2)),
        },
    )
    assert r2.json()["incident_id"] == inc1_id

    # Transition INVESTIGATING -> RESOLVED: new matching log must create a new incident.
    res_resp = client.patch(
        f"/api/v1/projects/{test_project.id}/incidents/{inc1_id}",
        json={"status": "RESOLVED"},
    )
    assert res_resp.status_code == 200
    assert res_resp.json()["status"] == "RESOLVED"

    r3 = client.post(
        f"/api/v1/projects/{test_project.id}/logs",
        json={
            "level": "ERROR",
            "message": "Cache miss storm",
            "source": "api",
            "timestamp": _iso(t0 + timedelta(minutes=3)),
        },
    )
    inc2_id = r3.json()["incident_id"]
    assert inc2_id != inc1_id

    inc1_detail = client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc1_id}").json()
    inc2_detail = client.get(f"/api/v1/projects/{test_project.id}/incidents/{inc2_id}").json()
    assert inc1_detail["occurrence_count"] == 2
    assert inc2_detail["occurrence_count"] == 1
    assert inc2_detail["status"] == "OPEN"

    # Invalid status rejected.
    bad_status = client.patch(
        f"/api/v1/projects/{test_project.id}/incidents/{inc2_id}",
        json={"status": "CLOSED"},
    )
    assert bad_status.status_code == 422


def test_reprocessing_same_log_is_idempotent(
    db_session: Session,
    test_project: Project,
) -> None:
    ts = datetime(2026, 12, 21, 10, 0, 0, tzinfo=timezone.utc)
    log_event = ingest_single_log(
        db_session,
        test_project.id,
        LogEventCreate(
            level="ERROR",
            message="Disk quota exceeded",
            source="storage",
            timestamp=ts,
        ),
    )
    assert log_event.incident_id is not None

    # Reprocess the already-linked log event.
    result = process_log_for_incident(db_session, log_event)
    db_session.commit()
    assert result is None

    incident = db_session.execute(
        select(Incident).where(Incident.id == log_event.incident_id)
    ).scalar_one()
    assert incident.occurrence_count == 1


def test_incident_list_filters_pagination_and_associated_logs(
    client: TestClient,
    test_project: Project,
) -> None:
    t0 = datetime(2026, 12, 21, 8, 0, 0, tzinfo=timezone.utc)
    events = [
        {"level": "ERROR", "message": "Alpha failure", "source": "svc-a", "timestamp": _iso(t0)},
        {"level": "ERROR", "message": "Alpha failure", "source": "svc-a", "timestamp": _iso(t0 + timedelta(minutes=2))},
        {"level": "CRITICAL", "message": "Beta failure", "source": "svc-b", "timestamp": _iso(t0 + timedelta(minutes=5))},
        {"level": "ERROR", "message": "Gamma failure", "source": "svc-c", "timestamp": _iso(t0 + timedelta(minutes=8))},
    ]
    batch_resp = client.post(
        f"/api/v1/projects/{test_project.id}/logs/batch",
        json={"events": events},
    )
    assert batch_resp.status_code == 201

    all_inc = client.get(f"/api/v1/projects/{test_project.id}/incidents").json()
    assert all_inc["total"] == 3
    # Most recently active first: Gamma (8m), Beta (5m), Alpha (2m)
    assert [i["title"] for i in all_inc["items"]] == [
        "[svc-c] Gamma failure",
        "[svc-b] Beta failure",
        "[svc-a] Alpha failure",
    ]

    # Resolve Gamma and filter by status.
    gamma_id = all_inc["items"][0]["id"]
    client.patch(
        f"/api/v1/projects/{test_project.id}/incidents/{gamma_id}",
        json={"status": "RESOLVED"},
    )
    open_inc = client.get(
        f"/api/v1/projects/{test_project.id}/incidents",
        params={"status": "OPEN"},
    ).json()
    assert open_inc["total"] == 2

    # Filter by severity.
    crit_inc = client.get(
        f"/api/v1/projects/{test_project.id}/incidents",
        params={"severity": "CRITICAL"},
    ).json()
    assert crit_inc["total"] == 1
    assert crit_inc["items"][0]["title"] == "[svc-b] Beta failure"

    # Pagination.
    page = client.get(
        f"/api/v1/projects/{test_project.id}/incidents",
        params={"limit": 1, "offset": 1},
    ).json()
    assert page["total"] == 3
    assert len(page["items"]) == 1
    assert page["items"][0]["title"] == "[svc-b] Beta failure"

    # Associated logs for Alpha, newest first with pagination.
    alpha_id = all_inc["items"][2]["id"]
    alpha_logs = client.get(
        f"/api/v1/projects/{test_project.id}/incidents/{alpha_id}/logs",
        params={"limit": 1, "offset": 0},
    ).json()
    assert alpha_logs["total"] == 2
    assert len(alpha_logs["items"]) == 1
    assert datetime.fromisoformat(alpha_logs["items"][0]["timestamp"]) == t0 + timedelta(minutes=2)


def test_invalid_incident_id_and_missing_project_errors(
    client: TestClient,
    test_project: Project,
) -> None:
    missing_project = uuid.uuid4()
    missing_incident = uuid.uuid4()

    assert client.get(f"/api/v1/projects/{missing_project}/incidents").status_code == 404
    assert (
        client.get(f"/api/v1/projects/{missing_project}/incidents/{missing_incident}").status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/projects/{test_project.id}/incidents/{missing_incident}").status_code
        == 404
    )
    assert (
        client.get(
            f"/api/v1/projects/{test_project.id}/incidents/{missing_incident}/logs"
        ).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/projects/{test_project.id}/incidents/{missing_incident}",
            json={"status": "RESOLVED"},
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/projects/{test_project.id}/incidents/not-a-uuid").status_code == 422
    )
    assert (
        client.patch(
            f"/api/v1/projects/{test_project.id}/incidents/not-a-uuid",
            json={"status": "RESOLVED"},
        ).status_code
        == 422
    )


def test_concurrent_matching_logs_group_into_single_active_incident(
    db_session: Session,
    test_project: Project,
) -> None:
    engine = get_engine()
    assert engine is not None
    ts = datetime(2026, 12, 21, 14, 0, 0, tzinfo=timezone.utc)

    def worker(idx: int) -> uuid.UUID:
        with Session(engine) as thread_session:
            event = ingest_single_log(
                thread_session,
                test_project.id,
                LogEventCreate(
                    level="ERROR",
                    message=f"Concurrent error for order {idx}",
                    source="concurrency-api",
                    timestamp=ts + timedelta(seconds=idx),
                ),
            )
            assert event.incident_id is not None
            return event.incident_id

    with ThreadPoolExecutor(max_workers=5) as pool:
        incident_ids = list(pool.map(worker, range(5)))

    assert len(set(incident_ids)) == 1
    incident_count = db_session.execute(
        select(func.count(Incident.id)).where(Incident.project_id == test_project.id)
    ).scalar_one()
    assert incident_count == 1

    incident = db_session.execute(
        select(Incident).where(Incident.id == incident_ids[0])
    ).scalar_one()
    assert incident.occurrence_count == 5
