"""R5 — LONG_RUNNING_QUERY: active SQL exceeding the configured duration."""

from __future__ import annotations

from typing import Any, Mapping

from backend.collector.common import as_float, as_int
from backend.config import get_oracle_config
from backend.diagnostics.base_rule import BaseRule, field


class LongRunningQueryRule(BaseRule):
    rule_id = "R5"
    incident_type = "LONG_RUNNING_QUERY"
    metric_key = "query.long_running"
    probable_causes = (
        "Inefficient execution plan",
        "Full table scan or missing index",
        "Stale optimizer statistics",
        "Large data volume",
        "Blocking or resource wait",
        "Expensive aggregation or join",
        "Unexpected application workload",
    )

    def check(self, metric: Any) -> list | None:
        queries = field(metric, "value", None)
        if not isinstance(queries, (list, tuple)):
            return None

        thresholds = self.thresholds
        monitor_user = get_oracle_config().user.upper()
        valid_rows = 0
        findings = []

        for item in queries:
            if not isinstance(item, Mapping):
                continue

            username = str(item.get("username") or "")
            if username.upper() == monitor_user:
                continue

            sid = as_int(item.get("sid"))
            serial = as_int(item.get("serial"))
            sql_id = item.get("sql_id")
            started = item.get("sql_exec_start")
            seconds = as_float(item.get("exec_seconds"))

            if sid is None or not sql_id or not started or seconds is None:
                continue

            valid_rows += 1
            if seconds >= thresholds.query_critical_seconds:
                severity = "CRITICAL"
            elif seconds >= thresholds.query_warning_seconds:
                severity = "WARNING"
            else:
                continue

            evidence = {
                "sid": sid,
                "serial": serial,
                "username": username,
                "sql_id": sql_id,
                "sql_exec_start": started,
                "exec_seconds": seconds,
                "status": item.get("status"),
                "event": item.get("event"),
                "seconds_in_wait": item.get("seconds_in_wait"),
                "sql_text_preview": item.get("sql_text_preview"),
                "warning_threshold_seconds": thresholds.query_warning_seconds,
                "critical_threshold_seconds": thresholds.query_critical_seconds,
            }
            findings.append(
                self.finding(
                    severity=severity,
                    description=(
                        f"SQL {sql_id} has been executing for {seconds:g}s "
                        f"(warning {thresholds.query_warning_seconds:g}s, "
                        f"critical {thresholds.query_critical_seconds:g}s)."
                    ),
                    fingerprint=(
                        f"LONG_RUNNING_QUERY:{sid}:{serial}:{sql_id}:{started}"
                    ),
                    evidence=evidence,
                    metric=metric,
                    detected_at=field(metric, "collected_at", None),
                )
            )

        if queries and valid_rows == 0:
            return None
        return findings
