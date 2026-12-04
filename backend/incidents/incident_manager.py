"""Incident lifecycle manager (Person 3).

Turns Person 2 ``DiagnosticResult`` objects into durable incidents:

* de-duplicates unresolved findings by stable fingerprint;
* increments the occurrence count on re-detection;
* keeps both the FIRST and the CURRENT evidence snapshot;
* stores recommendations and the complete status history;
* creates a new incident when a resolved problem returns;
* auto-resolves only after the configured number of *evaluated* clear cycles.

The manager accepts either dataclass-like objects (the Person 2 models) or
mappings, so it does not need to import Person 2's module and does not
duplicate any diagnostic rule.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from backend.database.sqlite_db import audit, get_connection
from backend.settings import get_settings
from backend.time_utils import utcnow_iso

SEVERITIES = ("INFO", "WARNING", "CRITICAL")
STATUSES = ("OPEN", "ACKNOWLEDGED", "UNDER_INVESTIGATION", "RESOLVED")
RECOMMENDATION_KINDS = ("INVESTIGATE", "CORRECTIVE", "PREVENTIVE")
RISK_LEVELS = ("LOW", "MEDIUM", "HIGH")

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "OPEN": {"ACKNOWLEDGED", "UNDER_INVESTIGATION", "RESOLVED"},
    "ACKNOWLEDGED": {"UNDER_INVESTIGATION", "RESOLVED"},
    "UNDER_INVESTIGATION": {"RESOLVED"},
    "RESOLVED": set(),
}


class IncidentError(Exception):
    """Base class for incident-domain errors."""


class NotFound(IncidentError):
    """Raised when an incident id does not exist."""


class InvalidTransition(IncidentError):
    """Raised when a status transition is not allowed."""


class ValidationError(IncidentError):
    """Raised when an administrative action is missing required data."""


class InvalidFinding(IncidentError, ValueError):
    """Raised when a DiagnosticResult cannot be persisted safely."""


def _read(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from a mapping or an object."""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    value = getattr(value, "value", value)
    return str(value).strip()


def _json(value: Any) -> str:
    return json.dumps(value, default=str)


class IncidentManager:
    """Create, update and resolve incidents in SQLite."""

    # ------------------------------------------------------------------
    # Finding ingestion
    # ------------------------------------------------------------------
    def process_finding(self, result: Any, actor: str = "system") -> int:
        """Persist one diagnostic finding and return its incident id."""
        finding = self._normalize_finding(result)
        with get_connection() as conn:
            incident_id, _ = self._upsert(conn, finding, actor)
            return incident_id

    def evaluate_cycle(
        self,
        results: Iterable[Any],
        evaluated_incident_types: Iterable[str] | None = None,
        *,
        cycles_required: int | None = None,
        actor: str = "system",
    ) -> dict:
        """Persist a cycle's findings and apply safe auto-clear.

        ``evaluated_incident_types`` must contain only the incident types whose
        rule actually ran with valid data.  A type that is absent (rule
        skipped, metric unavailable/failed, Oracle down) is never auto-cleared.
        """
        findings = [self._normalize_finding(item) for item in results]
        if evaluated_incident_types is None:
            evaluated = {finding["incident_type"] for finding in findings}
        else:
            evaluated = {_as_text(item).upper() for item in evaluated_incident_types}

        detected: set[str] = set()
        created: list[int] = []
        updated: list[int] = []

        with get_connection() as conn:
            for finding in findings:
                incident_id, was_created = self._upsert(conn, finding, actor)
                detected.add(finding["fingerprint"])
                (created if was_created else updated).append(incident_id)

            resolved = self._auto_clear(
                conn,
                evaluated,
                detected,
                cycles_required if cycles_required is not None
                else get_settings().auto_clear_cycles,
                actor,
            )

        return {
            "created": created,
            "updated": updated,
            "resolved": resolved,
            "detected": sorted(detected),
        }

    def add_recommendations(
        self,
        incident_id: int,
        recommendations: Iterable[Any],
        actor: str = "system",
    ) -> dict:
        """Attach recommendations to an existing incident (idempotent)."""
        normalized = [self._normalize_recommendation(item) for item in recommendations]
        with get_connection() as conn:
            row = conn.execute(
                "SELECT id FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if row is None:
                raise NotFound(f"incident {incident_id} not found")
            inserted = self._insert_missing_recommendations(
                conn, incident_id, normalized, utcnow_iso()
            )
            if inserted:
                audit(
                    conn,
                    actor,
                    "RECOMMENDATIONS_ADDED",
                    "incident",
                    incident_id,
                    {"count": inserted},
                )
        return self.get_incident(incident_id)

    def _upsert(
        self, conn, finding: Mapping[str, Any], actor: str
    ) -> tuple[int, bool]:
        now = utcnow_iso()
        row = conn.execute(
            "SELECT id, severity FROM incidents "
            "WHERE fingerprint = ? AND status <> 'RESOLVED'",
            (finding["fingerprint"],),
        ).fetchone()

        if row is None:
            cursor = conn.execute(
                "INSERT INTO incidents("
                "incident_type, rule_id, fingerprint, severity, status, description, "
                "probable_causes, first_detected_at, last_detected_at, occurrence_count, "
                "clear_cycles, false_positive, automatic_execution, db_id, "
                "created_at, updated_at"
                ") VALUES (?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, 1, 0, 0, 0, ?, ?, ?)",
                (
                    finding["incident_type"],
                    finding["rule_id"],
                    finding["fingerprint"],
                    finding["severity"],
                    finding["description"],
                    _json(finding["probable_causes"]),
                    finding["detected_at"],
                    finding["detected_at"],
                    finding["db_id"],
                    now,
                    now,
                ),
            )
            incident_id = int(cursor.lastrowid)
            self._store_evidence(conn, incident_id, "FIRST", finding["evidence"], now)
            self._store_evidence(conn, incident_id, "CURRENT", finding["evidence"], now)
            self._insert_missing_recommendations(
                conn, incident_id, finding["recommendations"], now
            )
            conn.execute(
                "INSERT INTO incident_status_history("
                "incident_id, old_status, new_status, changed_by, comment, changed_at"
                ") VALUES (?, NULL, 'OPEN', ?, ?, ?)",
                (
                    incident_id,
                    actor,
                    f"Detected by rule {finding['rule_id'] or 'unknown'}",
                    now,
                ),
            )
            audit(
                conn,
                actor,
                "INCIDENT_CREATED",
                "incident",
                incident_id,
                {
                    "incident_type": finding["incident_type"],
                    "severity": finding["severity"],
                    "fingerprint": finding["fingerprint"],
                },
            )
            return incident_id, True

        incident_id = int(row["id"])
        conn.execute(
            "UPDATE incidents SET "
            "last_detected_at = ?, occurrence_count = occurrence_count + 1, "
            "clear_cycles = 0, severity = ?, description = ?, probable_causes = ?, "
            "updated_at = ? WHERE id = ?",
            (
                finding["detected_at"],
                finding["severity"],
                finding["description"],
                _json(finding["probable_causes"]),
                now,
                incident_id,
            ),
        )
        conn.execute(
            "DELETE FROM incident_evidence "
            "WHERE incident_id = ? AND snapshot = 'CURRENT'",
            (incident_id,),
        )
        self._store_evidence(conn, incident_id, "CURRENT", finding["evidence"], now)
        self._insert_missing_recommendations(
            conn, incident_id, finding["recommendations"], now
        )

        if row["severity"] != finding["severity"]:
            audit(
                conn,
                actor,
                "SEVERITY_CHANGED",
                "incident",
                incident_id,
                {"from": row["severity"], "to": finding["severity"]},
            )
        audit(
            conn,
            actor,
            "INCIDENT_UPDATED",
            "incident",
            incident_id,
            {"fingerprint": finding["fingerprint"]},
        )
        return incident_id, False

    @staticmethod
    def _store_evidence(conn, incident_id: int, snapshot: str, evidence, now: str) -> None:
        conn.execute(
            "INSERT INTO incident_evidence("
            "incident_id, snapshot, evidence_json, captured_at"
            ") VALUES (?, ?, ?, ?)",
            (incident_id, snapshot, _json(evidence), now),
        )

    @staticmethod
    def _insert_missing_recommendations(
        conn, incident_id: int, recommendations: list[dict], now: str
    ) -> int:
        inserted = 0
        for rec in recommendations:
            exists = conn.execute(
                "SELECT 1 FROM recommendations "
                "WHERE incident_id = ? AND kind = ? AND recommended_action = ?",
                (incident_id, rec["kind"], rec["recommended_action"]),
            ).fetchone()
            if exists is not None:
                continue
            conn.execute(
                "INSERT INTO recommendations("
                "incident_id, kind, probable_cause, recommended_action, risk, "
                "risk_explanation, requires_approval, status, automatic_execution, "
                "created_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)",
                (
                    incident_id,
                    rec["kind"],
                    rec["probable_cause"],
                    rec["recommended_action"],
                    rec["risk"],
                    rec["risk_explanation"],
                    rec["requires_approval"],
                    rec["status"],
                    now,
                ),
            )
            inserted += 1
        return inserted

    @staticmethod
    def _normalize_finding(result: Any) -> dict:
        if bool(_read(result, "automatic_execution", False)):
            raise InvalidFinding("automatic_execution must always be false")

        incident_type = _as_text(_read(result, "incident_type", "")).upper()
        if not incident_type:
            raise InvalidFinding("incident_type is required")

        fingerprint = _as_text(_read(result, "fingerprint", ""))
        if not fingerprint:
            raise InvalidFinding("fingerprint is required for de-duplication")

        severity = _as_text(_read(result, "severity", "")).upper()
        if severity not in SEVERITIES:
            raise InvalidFinding(f"unsupported severity: {severity!r}")

        evidence = _read(result, "evidence", {}) or {}
        if not isinstance(evidence, Mapping):
            evidence = {"value": evidence}

        causes = _read(result, "probable_causes", []) or []
        if isinstance(causes, str):
            causes = [causes]
        else:
            causes = list(causes)

        raw_recommendations = _read(result, "recommendations", []) or []
        recommendations = [
            IncidentManager._normalize_recommendation(rec)
            for rec in raw_recommendations
        ]

        detected_at = _read(result, "detected_at", None) or utcnow_iso()
        description = _as_text(_read(result, "description", "")) or (
            f"{incident_type} detected"
        )
        rule_id = _as_text(_read(result, "rule_id", ""))
        db_id = _read(result, "db_id", None)
        if db_id is None:
            context = evidence.get("context") if isinstance(evidence, Mapping) else None
            if isinstance(context, Mapping):
                db_id = context.get("db_id")

        return {
            "incident_type": incident_type,
            "fingerprint": fingerprint,
            "severity": severity,
            "description": description,
            "evidence": dict(evidence),
            "probable_causes": causes,
            "recommendations": recommendations,
            "detected_at": str(detected_at),
            "rule_id": rule_id,
            "db_id": db_id,
        }

    @staticmethod
    def _normalize_recommendation(rec: Any) -> dict:
        if bool(_read(rec, "automatic_execution", False)):
            raise InvalidFinding("recommendation automatic_execution must be false")

        kind = _as_text(_read(rec, "kind", "")).upper()
        if kind not in RECOMMENDATION_KINDS:
            raise InvalidFinding(f"unsupported recommendation kind: {kind!r}")

        causes = _read(rec, "probable_causes", None)
        cause = _read(rec, "probable_cause", None)
        if not cause:
            if isinstance(causes, (list, tuple)) and causes:
                cause = causes[0]
            elif causes:
                cause = causes
            else:
                cause = ""
        cause = _as_text(cause)

        action = _read(rec, "recommended_action", None) or _read(rec, "description", None)
        action = _as_text(action)
        if not action:
            raise InvalidFinding("recommendation recommended_action is required")

        risk = _as_text(_read(rec, "risk", "LOW")).upper()
        if risk not in RISK_LEVELS:
            raise InvalidFinding(f"unsupported risk level: {risk!r}")

        explanation = _as_text(_read(rec, "risk_explanation", ""))
        requires_approval = bool(_read(rec, "requires_approval", kind == "CORRECTIVE"))
        if kind == "CORRECTIVE":
            requires_approval = True
        status = "PENDING" if requires_approval else "NOT_REQUIRED"

        return {
            "kind": kind,
            "probable_cause": cause,
            "recommended_action": action,
            "risk": risk,
            "risk_explanation": explanation,
            "requires_approval": 1 if requires_approval else 0,
            "status": status,
        }

    # ------------------------------------------------------------------
    # Auto-clear safety
    # ------------------------------------------------------------------
    def auto_clear(
        self,
        evaluated_incident_types: Iterable[str],
        detected_fingerprints: Iterable[str] = (),
        *,
        cycles_required: int | None = None,
        actor: str = "system",
    ) -> list[int]:
        """Increment clear streaks only for rules that were genuinely evaluated.

        Missing metrics, collector failures, Oracle unavailability and skipped
        rules must not appear in ``evaluated_incident_types``; their incidents
        therefore keep their current clear streak and are never resolved.
        """
        evaluated = {_as_text(item).upper() for item in evaluated_incident_types}
        detected = {str(item) for item in detected_fingerprints}
        required = (
            cycles_required
            if cycles_required is not None
            else get_settings().auto_clear_cycles
        )
        with get_connection() as conn:
            return self._auto_clear(conn, evaluated, detected, required, actor)

    def _auto_clear(self, conn, evaluated: set[str], detected: set[str],
                    cycles_required: int, actor: str) -> list[int]:
        if cycles_required <= 0:
            return []

        rows = conn.execute(
            "SELECT id, incident_type, fingerprint, clear_cycles "
            "FROM incidents WHERE status <> 'RESOLVED'"
        ).fetchall()

        resolved: list[int] = []
        for row in rows:
            if row["incident_type"] not in evaluated:
                continue
            if row["fingerprint"] in detected:
                continue

            cycles = int(row["clear_cycles"]) + 1
            if cycles >= cycles_required:
                self._transition(
                    conn,
                    int(row["id"]),
                    "RESOLVED",
                    actor,
                    f"Condition cleared for {cycles} consecutive evaluated cycle(s)",
                    resolution_source="AUTO_CLEARED",
                )
                resolved.append(int(row["id"]))
            else:
                conn.execute(
                    "UPDATE incidents SET clear_cycles = ?, updated_at = ? WHERE id = ?",
                    (cycles, utcnow_iso(), int(row["id"])),
                )
        return resolved

    # ------------------------------------------------------------------
    # Administrative status changes
    # ------------------------------------------------------------------
    def acknowledge_incident(self, incident_id: int, actor: str, comment: str = "") -> dict:
        return self._change_status(incident_id, "ACKNOWLEDGED", actor, comment)

    def start_investigation(self, incident_id: int, actor: str, comment: str = "") -> dict:
        return self._change_status(incident_id, "UNDER_INVESTIGATION", actor, comment)

    def resolve_incident(self, incident_id: int, actor: str, comment: str = "") -> dict:
        return self._change_status(incident_id, "RESOLVED", actor, comment)

    def mark_false_positive(self, incident_id: int, actor: str, comment: str) -> dict:
        comment = (comment or "").strip()
        if not comment:
            raise ValidationError(
                "A comment is required to mark an incident as a false positive"
            )
        with get_connection() as conn:
            row = conn.execute(
                "SELECT id FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if row is None:
                raise NotFound(f"incident {incident_id} not found")
            now = utcnow_iso()
            conn.execute(
                "UPDATE incidents SET false_positive = 1, false_positive_comment = ?, "
                "updated_at = ? WHERE id = ?",
                (comment, now, incident_id),
            )
            audit(
                conn,
                actor,
                "FALSE_POSITIVE_MARKED",
                "incident",
                incident_id,
                {"comment": comment},
            )
        return self.get_incident(incident_id)

    def _change_status(
        self,
        incident_id: int,
        new_status: str,
        actor: str,
        comment: str = "",
    ) -> dict:
        with get_connection() as conn:
            self._transition(conn, incident_id, new_status, actor, comment)
        return self.get_incident(incident_id)

    @staticmethod
    def _transition(
        conn,
        incident_id: int,
        new_status: str,
        actor: str,
        comment: str = "",
        resolution_source: str | None = None,
    ) -> tuple[str, str]:
        row = conn.execute(
            "SELECT status FROM incidents WHERE id = ?", (incident_id,)
        ).fetchone()
        if row is None:
            raise NotFound(f"incident {incident_id} not found")

        old_status = row["status"]
        if new_status not in ALLOWED_TRANSITIONS.get(old_status, set()):
            raise InvalidTransition(
                f"cannot change incident {incident_id} from {old_status} to {new_status}"
            )

        now = utcnow_iso()
        if new_status == "RESOLVED":
            conn.execute(
                "UPDATE incidents SET status = ?, resolved_at = ?, "
                "resolution_source = ?, updated_at = ? WHERE id = ?",
                (new_status, now, resolution_source or "MANUAL", now, incident_id),
            )
        else:
            conn.execute(
                "UPDATE incidents SET status = ?, updated_at = ? WHERE id = ?",
                (new_status, now, incident_id),
            )

        conn.execute(
            "INSERT INTO incident_status_history("
            "incident_id, old_status, new_status, changed_by, comment, changed_at"
            ") VALUES (?, ?, ?, ?, ?, ?)",
            (incident_id, old_status, new_status, actor, comment, now),
        )
        audit(
            conn,
            actor,
            "STATUS_CHANGED",
            "incident",
            incident_id,
            {"from": old_status, "to": new_status, "comment": comment},
        )
        return old_status, new_status

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def get_incident(self, incident_id: int) -> dict:
        with get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM incidents WHERE id = ?", (incident_id,)
            ).fetchone()
            if row is None:
                raise NotFound(f"incident {incident_id} not found")

            incident = dict(row)
            incident["probable_causes"] = json.loads(
                incident.get("probable_causes") or "[]"
            )

            evidence = {
                "first": {},
                "current": {},
                "captured_at": {"first": None, "current": None},
            }
            for item in conn.execute(
                "SELECT snapshot, evidence_json, captured_at FROM incident_evidence "
                "WHERE incident_id = ? ORDER BY id",
                (incident_id,),
            ).fetchall():
                key = item["snapshot"].lower()
                evidence[key] = json.loads(item["evidence_json"])
                evidence["captured_at"][key] = item["captured_at"]
            incident["evidence"] = evidence

            incident["recommendations"] = [
                dict(rec)
                for rec in conn.execute(
                    "SELECT * FROM recommendations WHERE incident_id = ? ORDER BY id",
                    (incident_id,),
                ).fetchall()
            ]
            incident["status_history"] = [
                dict(change)
                for change in conn.execute(
                    "SELECT * FROM incident_status_history "
                    "WHERE incident_id = ? ORDER BY id",
                    (incident_id,),
                ).fetchall()
            ]
            incident["decisions"] = [
                dict(decision)
                for decision in conn.execute(
                    "SELECT a.* FROM approvals a "
                    "JOIN recommendations r ON r.id = a.recommendation_id "
                    "WHERE r.incident_id = ? ORDER BY a.id",
                    (incident_id,),
                ).fetchall()
            ]
            return incident

    def get_incidents(self, incident_ids: Iterable[int]) -> list[dict]:
        """Return several incidents with children using a bounded number of queries.

        This avoids the N+1 pattern in the history endpoint while preserving
        the same shape as :meth:`get_incident`.
        """
        ids = [int(item) for item in incident_ids]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)

        with get_connection() as conn:
            incidents: dict[int, dict] = {}
            for row in conn.execute(
                f"SELECT * FROM incidents WHERE id IN ({placeholders})", ids
            ).fetchall():
                incident = dict(row)
                incident["probable_causes"] = json.loads(
                    incident.get("probable_causes") or "[]"
                )
                incident["evidence"] = {
                    "first": {},
                    "current": {},
                    "captured_at": {"first": None, "current": None},
                }
                incident["recommendations"] = []
                incident["status_history"] = []
                incident["decisions"] = []
                incidents[int(incident["id"])] = incident

            for item in conn.execute(
                f"SELECT * FROM incident_evidence WHERE incident_id IN ({placeholders}) "
                "ORDER BY id",
                ids,
            ).fetchall():
                incident = incidents.get(int(item["incident_id"]))
                if incident is None:
                    continue
                key = item["snapshot"].lower()
                incident["evidence"][key] = json.loads(item["evidence_json"])
                incident["evidence"]["captured_at"][key] = item["captured_at"]

            for item in conn.execute(
                f"SELECT * FROM recommendations WHERE incident_id IN ({placeholders}) "
                "ORDER BY id",
                ids,
            ).fetchall():
                incident = incidents.get(int(item["incident_id"]))
                if incident is not None:
                    incident["recommendations"].append(dict(item))

            for item in conn.execute(
                f"SELECT * FROM incident_status_history "
                f"WHERE incident_id IN ({placeholders}) ORDER BY id",
                ids,
            ).fetchall():
                incident = incidents.get(int(item["incident_id"]))
                if incident is not None:
                    incident["status_history"].append(dict(item))

            for item in conn.execute(
                f"SELECT a.*, r.incident_id AS incident_id FROM approvals a "
                f"JOIN recommendations r ON r.id = a.recommendation_id "
                f"WHERE r.incident_id IN ({placeholders}) ORDER BY a.id",
                ids,
            ).fetchall():
                incident = incidents.get(int(item["incident_id"]))
                if incident is not None:
                    incident["decisions"].append(dict(item))

        return [incidents[item] for item in ids if item in incidents]

    def list_incidents(
        self,
        status: str | None = None,
        severity: str | None = None,
        incident_type: str | None = None,
        limit: int = 100,
        offset: int = 0,
        include_resolved: bool = False,
    ) -> list[dict]:
        limit = int(limit)
        offset = int(offset)
        if not 1 <= limit <= 1000:
            raise ValueError("limit must be between 1 and 1000")
        if offset < 0:
            raise ValueError("offset must be >= 0")

        sql = "SELECT * FROM incidents WHERE 1 = 1"
        args: list[Any] = []
        if status:
            status = _as_text(status).upper()
            if status not in STATUSES:
                raise ValueError(f"unsupported status: {status!r}")
            sql += " AND status = ?"
            args.append(status)
        elif not include_resolved:
            sql += " AND status <> 'RESOLVED'"

        if severity:
            severity = _as_text(severity).upper()
            if severity not in SEVERITIES:
                raise ValueError(f"unsupported severity: {severity!r}")
            sql += " AND severity = ?"
            args.append(severity)

        if incident_type:
            sql += " AND incident_type = ?"
            args.append(_as_text(incident_type).upper())

        sql += " ORDER BY last_detected_at DESC, id DESC LIMIT ? OFFSET ?"
        args.extend([limit, offset])

        with get_connection() as conn:
            rows = [dict(row) for row in conn.execute(sql, args).fetchall()]

        for row in rows:
            row["probable_causes"] = json.loads(row.get("probable_causes") or "[]")
        return rows


# ----------------------------------------------------------------------
# Module-level convenience wrappers (mission function names)
# ----------------------------------------------------------------------
_default_manager = IncidentManager()


def process_finding(result: Any, actor: str = "system") -> int:
    return _default_manager.process_finding(result, actor)


def get_incident(incident_id: int) -> dict:
    return _default_manager.get_incident(incident_id)


def list_incidents(*args, **kwargs) -> list[dict]:
    return _default_manager.list_incidents(*args, **kwargs)


def acknowledge_incident(incident_id: int, actor: str, comment: str = "") -> dict:
    return _default_manager.acknowledge_incident(incident_id, actor, comment)


def start_investigation(incident_id: int, actor: str, comment: str = "") -> dict:
    return _default_manager.start_investigation(incident_id, actor, comment)


def resolve_incident(incident_id: int, actor: str, comment: str = "") -> dict:
    return _default_manager.resolve_incident(incident_id, actor, comment)


def mark_false_positive(incident_id: int, actor: str, comment: str) -> dict:
    return _default_manager.mark_false_positive(incident_id, actor, comment)
