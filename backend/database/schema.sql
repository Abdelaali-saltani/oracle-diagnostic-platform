-- Person 3 application database (SQLite).
-- This DDL runs against data/incidents.db, never against the Oracle database.
-- It is executed by backend.database.sqlite_db.initialize_database().

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- incidents: one row per logical incident occurrence.
-- A partial unique index (below) prevents two UNRESOLVED incidents sharing a
-- fingerprint.  A resolved incident may be followed by a new one.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS incidents (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_type           TEXT    NOT NULL,
    rule_id                 TEXT    NOT NULL DEFAULT '',
    fingerprint             TEXT    NOT NULL,
    severity                TEXT    NOT NULL CHECK (severity IN ('INFO', 'WARNING', 'CRITICAL')),
    status                  TEXT    NOT NULL DEFAULT 'OPEN'
                                    CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'UNDER_INVESTIGATION', 'RESOLVED')),
    description             TEXT    NOT NULL,
    probable_causes         TEXT    NOT NULL DEFAULT '[]',          -- JSON array
    first_detected_at       TEXT    NOT NULL,                       -- ISO-8601 UTC
    last_detected_at        TEXT    NOT NULL,
    resolved_at             TEXT,
    resolution_source       TEXT    CHECK (resolution_source IN ('AUTO_CLEARED', 'MANUAL')),
    occurrence_count        INTEGER NOT NULL DEFAULT 1 CHECK (occurrence_count >= 1),
    clear_cycles            INTEGER NOT NULL DEFAULT 0 CHECK (clear_cycles >= 0),
    false_positive          INTEGER NOT NULL DEFAULT 0 CHECK (false_positive IN (0, 1)),
    false_positive_comment  TEXT,
    automatic_execution     INTEGER NOT NULL DEFAULT 0 CHECK (automatic_execution = 0),
    db_id                   TEXT,
    created_at              TEXT    NOT NULL,
    updated_at              TEXT    NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_incident_active
    ON incidents(fingerprint) WHERE status <> 'RESOLVED';
CREATE INDEX IF NOT EXISTS ix_incident_status ON incidents(status, severity);
CREATE INDEX IF NOT EXISTS ix_incident_type ON incidents(incident_type);
CREATE INDEX IF NOT EXISTS ix_incident_last_detected ON incidents(last_detected_at);
CREATE INDEX IF NOT EXISTS ix_incident_first_detected ON incidents(first_detected_at);

-- ---------------------------------------------------------------------------
-- incident_evidence: FIRST and CURRENT technical snapshots of an incident.
-- At most one row per (incident, snapshot).
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS incident_evidence (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id    INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    snapshot       TEXT    NOT NULL CHECK (snapshot IN ('FIRST', 'CURRENT')),
    evidence_json  TEXT    NOT NULL,
    captured_at    TEXT    NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_evidence_snapshot
    ON incident_evidence(incident_id, snapshot);
CREATE INDEX IF NOT EXISTS ix_evidence_incident ON incident_evidence(incident_id);

-- ---------------------------------------------------------------------------
-- recommendations: investigative / corrective / preventive advice.
-- Corrective recommendations always require human approval.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS recommendations (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id          INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    kind                 TEXT    NOT NULL CHECK (kind IN ('INVESTIGATE', 'CORRECTIVE', 'PREVENTIVE')),
    probable_cause       TEXT    NOT NULL DEFAULT '',
    recommended_action   TEXT    NOT NULL,
    risk                 TEXT    NOT NULL CHECK (risk IN ('LOW', 'MEDIUM', 'HIGH')),
    risk_explanation     TEXT    NOT NULL DEFAULT '',
    requires_approval    INTEGER NOT NULL CHECK (requires_approval IN (0, 1)),
    status               TEXT    NOT NULL DEFAULT 'PENDING'
                                 CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'NOT_REQUIRED')),
    automatic_execution  INTEGER NOT NULL DEFAULT 0 CHECK (automatic_execution = 0),
    created_at           TEXT    NOT NULL,
    CHECK (kind <> 'CORRECTIVE' OR requires_approval = 1)
);

CREATE INDEX IF NOT EXISTS ix_recommendation_incident ON recommendations(incident_id);
CREATE INDEX IF NOT EXISTS ix_recommendation_status ON recommendations(status);

-- ---------------------------------------------------------------------------
-- approvals: at most one human decision per recommendation.
-- execution_performed is permanently 0: the platform records decisions but
-- never executes corrective SQL.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS approvals (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    recommendation_id    INTEGER NOT NULL UNIQUE REFERENCES recommendations(id) ON DELETE CASCADE,
    decision             TEXT    NOT NULL CHECK (decision IN ('APPROVED', 'REJECTED')),
    decided_by           TEXT    NOT NULL,
    comment              TEXT    NOT NULL DEFAULT '',
    decided_at           TEXT    NOT NULL,
    execution_performed  INTEGER NOT NULL DEFAULT 0 CHECK (execution_performed = 0)
);

CREATE INDEX IF NOT EXISTS ix_approval_decided_at ON approvals(decided_at);

-- ---------------------------------------------------------------------------
-- audit_logs: append-only record of important actions.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_logs (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at   TEXT    NOT NULL,
    actor        TEXT    NOT NULL,
    action       TEXT    NOT NULL,
    entity_type  TEXT,
    entity_id    INTEGER,
    details_json TEXT    NOT NULL DEFAULT '{}',                    -- JSON, never secrets
    outcome      TEXT    NOT NULL DEFAULT 'SUCCESS'
                         CHECK (outcome IN ('SUCCESS', 'DENIED', 'ERROR'))
);

CREATE INDEX IF NOT EXISTS ix_audit_created_at ON audit_logs(created_at);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_logs(entity_type, entity_id);

-- ---------------------------------------------------------------------------
-- incident_status_history: every lifecycle transition.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS incident_status_history (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id  INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    old_status   TEXT,
    new_status   TEXT    NOT NULL,
    changed_by   TEXT    NOT NULL,
    comment      TEXT    NOT NULL DEFAULT '',
    changed_at   TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_status_history_incident
    ON incident_status_history(incident_id, changed_at);

-- ---------------------------------------------------------------------------
-- collection_runs: one row per monitoring cycle.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS collection_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id       TEXT    NOT NULL,
    started_at     TEXT    NOT NULL,
    finished_at    TEXT,
    status         TEXT    NOT NULL
                           CHECK (status IN ('SUCCESS', 'PARTIAL', 'FAILED', 'SKIPPED_OVERLAP')),
    duration_ms    INTEGER NOT NULL DEFAULT 0 CHECK (duration_ms >= 0),
    findings_count INTEGER NOT NULL DEFAULT 0 CHECK (findings_count >= 0),
    error_message  TEXT,
    oracle_ok      INTEGER NOT NULL DEFAULT 0 CHECK (oracle_ok IN (0, 1)),
    metrics_ok     INTEGER NOT NULL DEFAULT 0 CHECK (metrics_ok >= 0),
    metrics_failed INTEGER NOT NULL DEFAULT 0 CHECK (metrics_failed >= 0)
);

CREATE INDEX IF NOT EXISTS ix_collection_started_at ON collection_runs(started_at);
CREATE INDEX IF NOT EXISTS ix_collection_status ON collection_runs(status);
