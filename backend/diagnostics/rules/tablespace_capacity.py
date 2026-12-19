"""R2 — TABLESPACE_NEAR_CAPACITY: permanent tablespaces near maximum capacity."""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector.common import as_float
from backend.diagnostics.base_rule import BaseRule, field

_EXCLUDED_CONTENTS = {"TEMPORARY", "UNDO"}


class TablespaceCapacityRule(BaseRule):
    rule_id = "R2"
    incident_type = "TABLESPACE_NEAR_CAPACITY"
    metric_key = "storage.tablespaces"
    probable_causes = (
        "Rapid data growth",
        "Maximum datafile size reached",
        "Autoextend disabled or its maximum reached",
        "Large test objects",
        "Data retention problems",
        "Unexpected index or segment growth",
    )

    def check(self, metric: Any) -> list | None:
        tablespaces = field(metric, "value", None)
        if not isinstance(tablespaces, (list, tuple)):
            return None

        thresholds = self.thresholds
        findings = []
        permanent = 0
        evaluated = 0

        for item in tablespaces:
            if not isinstance(item, Mapping):
                continue
            contents = str(item.get("contents") or "PERMANENT").upper()
            if contents in _EXCLUDED_CONTENTS:
                continue
            permanent += 1

            used_pct = as_float(item.get("used_pct"))
            max_bytes = as_float(item.get("max_bytes"))
            if used_pct is None or not max_bytes:
                # Capacity is unknown: skip this tablespace, never assume healthy.
                continue

            evaluated += 1
            if used_pct >= thresholds.tablespace_critical_pct:
                severity = "CRITICAL"
            elif used_pct >= thresholds.tablespace_warning_pct:
                severity = "WARNING"
            else:
                continue

            name = str(item.get("name") or "UNKNOWN")
            evidence = {
                "tablespace": name,
                "contents": contents,
                "used_pct": used_pct,
                "used_bytes": item.get("used_bytes"),
                "allocated_bytes": item.get("allocated_bytes"),
                "max_bytes": item.get("max_bytes"),
                "free_bytes": item.get("free_bytes"),
                "autoextend": item.get("autoextend"),
                "datafile_count": item.get("datafile_count"),
                "warning_threshold_pct": thresholds.tablespace_warning_pct,
                "critical_threshold_pct": thresholds.tablespace_critical_pct,
            }
            findings.append(
                self.finding(
                    severity=severity,
                    description=(
                        f"Tablespace {name} is at {used_pct:g}% of its maximum "
                        f"capacity (warning {thresholds.tablespace_warning_pct:g}%, "
                        f"critical {thresholds.tablespace_critical_pct:g}%)."
                    ),
                    fingerprint=f"TABLESPACE_NEAR_CAPACITY:{name}",
                    evidence=evidence,
                    metric=metric,
                    detected_at=field(metric, "collected_at", None),
                )
            )

        if permanent and evaluated == 0:
            return None
        return findings
