"""Deterministic, rule-based incident detection and grouping engine."""

import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.enums import IncidentSeverity, IncidentStatus, LogLevel
from app.models.incident import Incident
from app.models.log_event import LogEvent

TRIGGERING_LEVELS: frozenset[LogLevel] = frozenset({LogLevel.ERROR, LogLevel.CRITICAL})
ACTIVE_STATUSES: tuple[IncidentStatus, ...] = (
    IncidentStatus.OPEN,
    IncidentStatus.INVESTIGATING,
)

LEVEL_TO_SEVERITY: dict[LogLevel, IncidentSeverity] = {
    LogLevel.ERROR: IncidentSeverity.HIGH,
    LogLevel.CRITICAL: IncidentSeverity.CRITICAL,
}

SEVERITY_RANK: dict[IncidentSeverity, int] = {
    IncidentSeverity.LOW: 0,
    IncidentSeverity.MEDIUM: 1,
    IncidentSeverity.HIGH: 2,
    IncidentSeverity.CRITICAL: 3,
}

_MAX_TITLE_LENGTH = 255

_WHITESPACE_RE = re.compile(r"\s+")
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_ISO_TIMESTAMP_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6_RE = re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}\b")
_LONG_HEX_ID_RE = re.compile(r"\b[0-9a-fA-F]{16,}\b")
# Preserve common HTTP/status numeric codes (e.g., "HTTP 500", "status 404") while
# normalizing dynamic numeric identifiers (order IDs, user IDs, retry counts, etc.).
_STANDALONE_NUMBER_RE = re.compile(r"(?<!\bhttp )(?<!\bstatus )\b\d+\b", re.IGNORECASE)


def normalize_error_message(message: str) -> str:
    """Normalize dynamic tokens in an error message while preserving meaning."""
    normalized = _WHITESPACE_RE.sub(" ", message).strip()
    normalized = _UUID_RE.sub("<uuid>", normalized)
    normalized = _ISO_TIMESTAMP_RE.sub("<timestamp>", normalized)
    normalized = _IPV4_RE.sub("<ip>", normalized)
    normalized = _IPV6_RE.sub("<ip>", normalized)
    normalized = _LONG_HEX_ID_RE.sub("<id>", normalized)
    normalized = normalized.lower()
    normalized = _STANDALONE_NUMBER_RE.sub("<num>", normalized)
    return normalized


def compute_incident_fingerprint(
    project_id: uuid.UUID,
    source: str | None,
    normalized_message: str,
) -> str:
    """Compute a deterministic SHA-256 fingerprint for incident grouping."""
    normalized_source = (source or "").strip().lower()
    key = f"{project_id}|{normalized_source}|{normalized_message}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def build_incident_title(normalized_message: str, source: str | None) -> str:
    """Build a concise incident title from the source and normalized message."""
    base = normalized_message[:1].upper() + normalized_message[1:] if normalized_message else "Error"
    raw_title = f"[{source}] {base}" if source else base
    if len(raw_title) <= _MAX_TITLE_LENGTH:
        return raw_title
    return raw_title[: _MAX_TITLE_LENGTH - 3].rstrip() + "..."


def build_incident_description(
    normalized_message: str,
    source: str | None,
    level: LogLevel,
) -> str:
    """Build a clear rule-based description for a newly detected incident."""
    source_clause = f" in source '{source}'" if source else ""
    return f"Auto-detected from {level.value} log events{source_clause}: {normalized_message}"


def _advisory_lock_key(project_id: uuid.UUID, fingerprint: str) -> int:
    """Derive a signed 64-bit integer key for PostgreSQL transaction advisory locking."""
    digest = hashlib.sha256(f"delogs-incident|{project_id}|{fingerprint}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _acquire_fingerprint_locks(
    db: Session,
    project_id: uuid.UUID,
    fingerprints: list[str],
) -> None:
    """Acquire PostgreSQL advisory locks in sorted order to prevent deadlocks."""
    for fingerprint in sorted(set(fingerprints)):
        db.execute(
            text("SELECT pg_advisory_xact_lock(:key)"),
            {"key": _advisory_lock_key(project_id, fingerprint)},
        )


def _get_grouping_window(grouping_window_minutes: int | None) -> timedelta:
    minutes = (
        grouping_window_minutes
        if grouping_window_minutes is not None
        else get_settings().incident_grouping_window_minutes
    )
    return timedelta(minutes=minutes)


def _find_matching_active_incident(
    db: Session,
    project_id: uuid.UUID,
    fingerprint: str,
    event_timestamp: datetime,
    window: timedelta,
) -> Incident | None:
    """Return the most recent active incident within the grouping window, locked for update."""
    stmt = (
        select(Incident)
        .where(
            Incident.project_id == project_id,
            Incident.fingerprint == fingerprint,
            Incident.status.in_(ACTIVE_STATUSES),
        )
        .order_by(Incident.last_seen.desc(), Incident.created_at.desc(), Incident.id.desc())
        .limit(1)
        .with_for_update()
    )
    incident = db.execute(stmt).scalar_one_or_none()
    if incident is None:
        return None

    if abs(event_timestamp - incident.last_seen) <= window:
        return incident
    return None


def _apply_log_to_incident(
    db: Session,
    log_event: LogEvent,
    normalized_message: str,
    fingerprint: str,
    window: timedelta,
    cached_active: dict[str, Incident] | None = None,
) -> Incident:
    """Attach a triggering log event to an active incident or create a new one."""
    event_ts = log_event.timestamp
    event_severity = LEVEL_TO_SEVERITY[log_event.level]
    incident: Incident | None = None

    if cached_active is not None and fingerprint in cached_active:
        candidate = cached_active[fingerprint]
        if candidate.status in ACTIVE_STATUSES and abs(event_ts - candidate.last_seen) <= window:
            incident = candidate

    if incident is None:
        incident = _find_matching_active_incident(
            db,
            log_event.project_id,
            fingerprint,
            event_ts,
            window,
        )

    now = datetime.now(timezone.utc)

    if incident is not None:
        incident.occurrence_count += 1
        if event_ts > incident.last_seen:
            incident.last_seen = event_ts
        if SEVERITY_RANK[event_severity] > SEVERITY_RANK[incident.severity]:
            incident.severity = event_severity
        incident.updated_at = now
    else:
        incident = Incident(
            id=uuid.uuid4(),
            project_id=log_event.project_id,
            fingerprint=fingerprint,
            title=build_incident_title(normalized_message, log_event.source),
            description=build_incident_description(
                normalized_message,
                log_event.source,
                log_event.level,
            ),
            status=IncidentStatus.OPEN,
            severity=event_severity,
            first_seen=event_ts,
            last_seen=event_ts,
            occurrence_count=1,
            created_at=now,
            updated_at=now,
        )
        db.add(incident)

    if cached_active is not None:
        cached_active[fingerprint] = incident

    log_event.incident = incident
    log_event.incident_id = incident.id
    return incident


def process_log_for_incident(
    db: Session,
    log_event: LogEvent,
    *,
    grouping_window_minutes: int | None = None,
) -> Incident | None:
    """Detect or update an incident for a single log event within the caller's transaction.

    Idempotent: logs already linked to an incident (incident_id is not None) and
    non-triggering levels (INFO, WARNING) are ignored without modifying counts.
    """
    if log_event.level not in TRIGGERING_LEVELS:
        return None
    if log_event.incident_id is not None:
        return None

    normalized_message = normalize_error_message(log_event.message)
    fingerprint = compute_incident_fingerprint(
        log_event.project_id,
        log_event.source,
        normalized_message,
    )
    window = _get_grouping_window(grouping_window_minutes)

    _acquire_fingerprint_locks(db, log_event.project_id, [fingerprint])
    return _apply_log_to_incident(
        db,
        log_event,
        normalized_message,
        fingerprint,
        window,
    )


def process_logs_for_incidents(
    db: Session,
    project_id: uuid.UUID,
    log_events: list[LogEvent],
    *,
    grouping_window_minutes: int | None = None,
) -> list[Incident]:
    """Process a batch of log events chronologically within the caller's transaction.

    Acquires advisory locks in sorted fingerprint order and caches active incidents
    in memory to avoid redundant lookups and deadlocks while keeping one transaction.
    """
    candidates: list[tuple[LogEvent, str, str]] = []
    for event in log_events:
        if event.level not in TRIGGERING_LEVELS or event.incident_id is not None:
            continue
        normalized_message = normalize_error_message(event.message)
        fingerprint = compute_incident_fingerprint(
            event.project_id,
            event.source,
            normalized_message,
        )
        candidates.append((event, normalized_message, fingerprint))

    if not candidates:
        return []

    window = _get_grouping_window(grouping_window_minutes)
    _acquire_fingerprint_locks(db, project_id, [fp for _, _, fp in candidates])

    # Process chronologically so grouping windows and first_seen/last_seen are deterministic.
    candidates.sort(key=lambda item: (item[0].timestamp, item[0].id))

    cached_active: dict[str, Incident] = {}
    touched: dict[uuid.UUID, Incident] = {}
    for event, normalized_message, fingerprint in candidates:
        incident = _apply_log_to_incident(
            db,
            event,
            normalized_message,
            fingerprint,
            window,
            cached_active=cached_active,
        )
        touched[incident.id] = incident

    return list(touched.values())
