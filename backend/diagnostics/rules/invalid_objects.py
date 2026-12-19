"""R3 — INVALID_OBJECTS: invalid application objects with compilation errors."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from backend.config import ORACLE_MAINTAINED_OWNERS
from backend.diagnostics.base_rule import BaseRule, field

_ORACLE_OWNERS = {owner.upper() for owner in ORACLE_MAINTAINED_OWNERS}


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


class InvalidObjectsRule(BaseRule):
    rule_id = "R3"
    incident_type = "INVALID_OBJECTS"
    metric_key = "objects.invalid"
    probable_causes = (
        "Compilation syntax error",
        "Missing dependency",
        "Changed package specification",
        "Dropped or renamed object",
        "Invalid referenced column",
        "Failed application deployment",
        "Invalid synonym or view dependency",
    )

    def check(self, metric: Any) -> list | None:
        objects = field(metric, "value", None)
        if not isinstance(objects, (list, tuple)):
            return None

        thresholds = self.thresholds
        grace = max(0, thresholds.invalid_grace_seconds)
        now = datetime.now(timezone.utc)

        grouped: dict[str, list[dict[str, Any]]] = {}
        for item in objects:
            if not isinstance(item, Mapping):
                continue
            owner = str(item.get("owner") or "").upper()
            if not owner or owner in _ORACLE_OWNERS or owner.startswith("APEX_"):
                continue

            last_ddl = _parse_time(item.get("last_ddl_time") or item.get("created"))
            if last_ddl is not None and (now - last_ddl).total_seconds() < grace:
                continue  # temporary invalidation during a deployment

            grouped.setdefault(owner, []).append(dict(item))

        findings = []
        for owner in sorted(grouped):
            owner_objects = grouped[owner]
            with_errors = [obj for obj in owner_objects if obj.get("errors")]
            count_with_errors = len(with_errors)

            if count_with_errors >= thresholds.invalid_critical_count:
                severity = "CRITICAL"
            elif count_with_errors > 0:
                severity = "WARNING"
            else:
                severity = "INFO"

            compilation_errors = [
                {
                    "object_name": obj.get("object_name"),
                    "object_type": obj.get("object_type"),
                    "errors": obj.get("errors"),
                }
                for obj in with_errors
            ]
            evidence = {
                "owner": owner,
                "invalid_object_count": len(owner_objects),
                "objects_with_compilation_errors": count_with_errors,
                "objects": [
                    {
                        "object_name": obj.get("object_name"),
                        "object_type": obj.get("object_type"),
                        "status": obj.get("status"),
                        "last_ddl_time": obj.get("last_ddl_time"),
                        "has_compilation_errors": bool(obj.get("errors")),
                    }
                    for obj in owner_objects
                ],
                "compilation_errors": compilation_errors,
                "grace_period_seconds": grace,
                "critical_count_threshold": thresholds.invalid_critical_count,
                "condition": (
                    "invalid object(s) with compilation errors after the grace period"
                ),
            }

            if count_with_errors:
                description = (
                    f"{count_with_errors} invalid object(s) with compilation errors "
                    f"in schema {owner} after the {grace}s grace period."
                )
            else:
                description = (
                    f"{len(owner_objects)} invalid object(s) without compilation "
                    f"errors in schema {owner} after the {grace}s grace period."
                )

            findings.append(
                self.finding(
                    severity=severity,
                    description=description,
                    fingerprint=f"INVALID_OBJECTS:{owner}",
                    evidence=evidence,
                    metric=metric,
                    detected_at=field(metric, "collected_at", None),
                )
            )

        return findings
