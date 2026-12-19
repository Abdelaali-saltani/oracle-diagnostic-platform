"""R4 — BLOCKING_SESSIONS: root blocker and its blocked victims."""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector.common import as_float, as_int
from backend.diagnostics.base_rule import BaseRule, field


class BlockingSessionsRule(BaseRule):
    rule_id = "R4"
    incident_type = "BLOCKING_SESSIONS"
    metric_key = "sessions.blocking"
    probable_causes = (
        "Uncommitted transaction",
        "Long-running transaction",
        "Application session left open",
        "Conflicting updates",
        "Missing transaction handling",
        "Manual SQL session holding a lock",
    )

    def check(self, metric: Any) -> list | None:
        relationships = field(metric, "value", None)
        if not isinstance(relationships, (list, tuple)):
            return None

        thresholds = self.thresholds
        grouped: dict[tuple[int, int | None], list[dict[str, Any]]] = {}
        valid_rows = 0

        for item in relationships:
            if not isinstance(item, Mapping):
                continue
            root_sid = as_int(item.get("root_sid"))
            if root_sid is None:
                continue
            valid_rows += 1
            key = (root_sid, as_int(item.get("root_serial")))
            grouped.setdefault(key, []).append(dict(item))

        if relationships and valid_rows == 0:
            return None

        findings = []
        for (root_sid, root_serial), rows in sorted(
            grouped.items(), key=lambda pair: (pair[0][0], pair[0][1] or 0)
        ):
            victims: dict[tuple[int | None, int | None], dict[str, Any]] = {}
            max_wait = 0.0
            for row in rows:
                key = (as_int(row.get("victim_sid")), as_int(row.get("victim_serial")))
                wait = as_float(row.get("wait_seconds")) or 0.0
                max_wait = max(max_wait, wait)
                victims.setdefault(
                    key,
                    {
                        "sid": key[0],
                        "serial": key[1],
                        "username": row.get("victim_username"),
                        "wait_seconds": wait,
                        "event": row.get("event"),
                        "sql_id": row.get("sql_id"),
                    },
                )

            victim_count = len(victims)
            if (
                max_wait >= thresholds.blocking_critical_seconds
                or victim_count >= thresholds.blocking_critical_victims
            ):
                severity = "CRITICAL"
            elif max_wait >= thresholds.blocking_warning_seconds:
                severity = "WARNING"
            else:
                continue

            first = rows[0]
            evidence = {
                "root_sid": root_sid,
                "root_serial": root_serial,
                "root_username": first.get("root_username"),
                "root_event": first.get("root_event"),
                "root_sql_id": first.get("root_sql_id"),
                "victim_count": victim_count,
                "victims": list(victims.values()),
                "max_wait_seconds": round(max_wait, 1),
                "blocking_chain": first.get("chain"),
                "warning_threshold_seconds": thresholds.blocking_warning_seconds,
                "critical_threshold_seconds": thresholds.blocking_critical_seconds,
                "critical_victim_count": thresholds.blocking_critical_victims,
            }
            findings.append(
                self.finding(
                    severity=severity,
                    description=(
                        f"Session {root_sid},{root_serial} blocks {victim_count} "
                        f"session(s) for up to {max_wait:g}s."
                    ),
                    fingerprint=f"BLOCKING_SESSIONS:{root_sid}:{root_serial}",
                    evidence=evidence,
                    metric=metric,
                    detected_at=field(metric, "collected_at", None),
                )
            )

        return findings
