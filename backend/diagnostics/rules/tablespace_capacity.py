"""R2 — permanent tablespace near capacity."""

from __future__ import annotations

from typing import Any, Mapping

from backend.diagnostics.base_rule import BaseRule, ValueEvaluation, setting
from backend.models import Severity

EXCLUDED_CONTENTS = {"TEMPORARY", "UNDO"}
_EXCLUDED_NAME_PREFIXES = ("TEMP", "UNDO")


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _read(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


def _excluded(row: Mapping[str, Any]) -> bool:
    contents = _text(_read(row, "contents", "tablespace_type")).upper()
    if contents in EXCLUDED_CONTENTS:
        return True
    name = _text(_read(row, "name", "tablespace_name")).upper()
    return any(name.startswith(prefix) for prefix in _EXCLUDED_NAME_PREFIXES)


class TablespaceCapacityRule(BaseRule):
    rule_id = "R2"
    incident_type = "TABLESPACE_NEAR_CAPACITY"
    required_metric = "storage.tablespaces"
    probable_causes = (
        "Rapid data growth",
        "Maximum datafile size reached",
        "Autoextend disabled",
        "Autoextend maximum reached",
        "Large test objects",
        "Data retention problems",
        "Unexpected index or segment growth",
    )

    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        if value is None:
            return ValueEvaluation(data_sufficient=False, message="No tablespace data")
        if not isinstance(value, (list, tuple)):
            return ValueEvaluation(data_sufficient=False, message="Malformed tablespace data")

        warn = float(setting(settings, "ts_warn_pct", 80.0))
        crit = float(setting(settings, "ts_crit_pct", 90.0))
        findings = []

        for row in value:
            if not isinstance(row, Mapping) or _excluded(row):
                continue

            name = _text(_read(row, "name", "tablespace_name"))
            if not name:
                continue

            used_bytes = _float(_read(row, "used_bytes", "used_space"))
            allocated = _float(_read(row, "allocated_bytes", "allocated_space"))
            maximum = _float(_read(row, "max_bytes", "maximum_bytes"))
            free_bytes = _float(_read(row, "free_bytes"))
            used_pct = _float(_read(row, "used_pct", "used_percent"))

            # A tablespace whose maximum capacity is unknown cannot be
            # classified safely; skip it instead of guessing.
            if maximum is None:
                continue
            if used_pct is None:
                if used_bytes is None or maximum <= 0:
                    continue
                used_pct = (used_bytes / maximum) * 100.0

            if used_pct >= crit:
                severity = Severity.CRITICAL
            elif used_pct >= warn:
                severity = Severity.WARNING
            else:
                continue

            evidence = {
                "tablespace_name": name,
                "contents": _text(_read(row, "contents")),
                "used_pct": round(used_pct, 2),
                "used_bytes": used_bytes,
                "allocated_bytes": allocated,
                "max_bytes": maximum,
                "free_bytes": free_bytes,
                "warning_threshold_pct": warn,
                "critical_threshold_pct": crit,
                "autoextend": _read(row, "autoextend", "autoextensible"),
            }
            findings.append(
                self.make_result(
                    severity=severity,
                    description=(
                        f"Tablespace {name} is {used_pct:.2f}% full "
                        f"(warning {warn:g}%, critical {crit:g}%)."
                    ),
                    evidence=evidence,
                    fingerprint=f"TABLESPACE_NEAR_CAPACITY:{name.upper()}",
                    settings=settings,
                )
            )

        return ValueEvaluation(findings=findings)
