"""R3 — invalid application objects with compilation errors."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from backend.collector._common import is_oracle_schema, parse_datetime
from backend.diagnostics.base_rule import BaseRule, ValueEvaluation, setting
from backend.models import Severity


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _read(row: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(row, Mapping):
            if name in row and row[name] is not None:
                return row[name]
        else:
            value = getattr(row, name, None)
            if value is not None:
                return value
    return default


def _grace_elapsed(created: Any, grace_minutes: int) -> bool:
    timestamp = parse_datetime(created)
    if timestamp is None:
        return True  # no creation time available: do not hide a real error
    return datetime.now(timezone.utc) - timestamp >= timedelta(minutes=grace_minutes)


class InvalidObjectsRule(BaseRule):
    rule_id = "R3"
    incident_type = "INVALID_OBJECTS"
    required_metric = "objects.invalid"
    probable_causes = (
        "Compilation syntax error",
        "Missing dependency",
        "Changed package specification",
        "Dropped or renamed object",
        "Invalid referenced column",
        "Failed application deployment",
        "Invalid synonym or view dependency",
    )

    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        # Metrics can be passed directly or as collected Metric objects.
        # Normalize both shapes before grouping invalid-object rows.
        if hasattr(value, "value"):
            value = getattr(value, "value")
        if isinstance(value, Mapping):
            value = value.get("value", value.get("objects", []))
        if value is None:
            return ValueEvaluation(data_sufficient=False, message="No invalid-object data")
        if not isinstance(value, (list, tuple)):
            return ValueEvaluation(data_sufficient=False, message="Malformed invalid-object data")

        grace_minutes = int(setting(settings, "invalid_grace_minutes", 2))
        crit_count = max(1, int(setting(settings, "invalid_crit_count", 10)))

        metadata = _read(metric, "metadata", None) if metric is not None else None
        errors_available = True
        if isinstance(metadata, Mapping):
            errors_available = bool(metadata.get("errors_available", True))

        grouped: dict[str, list[dict[str, Any]]] = {}
        for row in value:
            if not isinstance(row, Mapping):
                continue
            owner = _text(_read(row, "owner", "schema_name"))
            if not owner or is_oracle_schema(owner):
                continue
            if not _grace_elapsed(_read(row, "created", "created_at"), grace_minutes):
                continue

            errors = _read(row, "errors", default=[])
            if not isinstance(errors, list):
                errors = []
            grouped.setdefault(owner.upper(), []).append(
                {
                    "owner": owner,
                    "object_name": _text(_read(row, "object_name", "name")),
                    "object_type": _text(_read(row, "object_type", "type")),
                    "status": _text(_read(row, "status", default="INVALID")).upper(),
                    "created": _text(_read(row, "created", "created_at")),
                    "last_ddl_time": _text(
                        _read(row, "last_ddl_time", "last_ddl")
                    ),
                    "errors": errors,
                    "has_errors": bool(_read(row, "has_errors", default=False))
                    or bool(errors),
                }
            )

        findings = []
        for owner in sorted(grouped):
            objects = grouped[owner]
            with_errors = [obj for obj in objects if obj["has_errors"] or obj["errors"]]
            without_errors = [obj for obj in objects if obj not in with_errors]

            if not with_errors and not errors_available:
                # Cannot prove the absence of compilation errors.
                continue

            evidence = {
                "owner": objects[0]["owner"],
                "invalid_count": len(objects),
                "objects_with_errors": len(with_errors),
                "object_names": [obj["object_name"] for obj in objects],
                "object_types": [obj["object_type"] for obj in objects],
                "objects": [
                    {
                        "object_name": obj["object_name"],
                        "object_type": obj["object_type"],
                        "status": obj["status"],
                        "last_ddl_time": obj["last_ddl_time"],
                        "errors": obj["errors"],
                    }
                    for obj in objects
                ],
                "grace_period_minutes": grace_minutes,
                "warning_condition": "at least one object with compilation errors",
                "critical_condition": (
                    f"at least {crit_count} objects with compilation errors"
                ),
            }

            if with_errors:
                severity = (
                    Severity.CRITICAL
                    if len(with_errors) >= crit_count
                    else Severity.WARNING
                )
                description = (
                    f"Owner {objects[0]['owner']} has {len(with_errors)} invalid "
                    f"object(s) with compilation errors after the {grace_minutes}-minute "
                    "grace period."
                )
            else:
                severity = Severity.INFO
                description = (
                    f"Owner {objects[0]['owner']} has {len(without_errors)} invalid "
                    f"object(s) without compilation errors after the "
                    f"{grace_minutes}-minute grace period."
                )

            findings.append(
                self.make_result(
                    severity=severity,
                    description=description,
                    evidence=evidence,
                    fingerprint=f"INVALID_OBJECTS:{objects[0]['owner'].upper()}",
                    settings=settings,
                )
            )
        return ValueEvaluation(findings=findings)
