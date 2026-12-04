"""R5 — active SQL executions exceeding the configured duration."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from backend.collector._common import iso_datetime, parse_datetime
from backend.diagnostics.base_rule import BaseRule, ValueEvaluation, setting
from backend.models import Severity


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _read(row: Mapping[str, Any], *names: str) -> Any:
    for name in names:
        if name in row and row[name] is not None:
            return row[name]
    return None


class LongRunningQueryRule(BaseRule):
    rule_id = "R5"
    incident_type = "LONG_RUNNING_QUERY"
    required_metric = "query.long_running"
    probable_causes = (
        "Inefficient execution plan",
        "Full table scan or missing index",
        "Stale optimizer statistics",
        "Large data volume",
        "Blocking or resource wait",
        "Expensive aggregation or join",
        "Unexpected application workload",
    )

    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        if value is None:
            return ValueEvaluation(data_sufficient=False, message="No query data")
        if not isinstance(value, (list, tuple)):
            return ValueEvaluation(data_sufficient=False, message="Malformed query data")

        warn = int(setting(settings, "long_query_warn_seconds", 300))
        crit = int(setting(settings, "long_query_crit_seconds", 900))
        monitor_user = _text(setting(settings, "oracle_user", "")).upper()
        now = datetime.now(timezone.utc)

        findings = []
        for row in value:
            if not isinstance(row, Mapping):
                continue
            sid = _int(_read(row, "sid"))
            start_raw = _read(row, "sql_exec_start", "exec_start")
            start = parse_datetime(start_raw)
            if sid is None or start is None:
                continue

            username = _text(_read(row, "username", "user"))
            if monitor_user and username.upper() == monitor_user:
                continue

            exec_seconds = _float(
                _read(row, "exec_seconds", "duration_seconds")
            )
            if exec_seconds is None:
                exec_seconds = (now - start).total_seconds()
            exec_seconds = max(0.0, round(float(exec_seconds), 1))

            if exec_seconds >= crit:
                severity = Severity.CRITICAL
            elif exec_seconds >= warn:
                severity = Severity.WARNING
            else:
                continue

            start_iso = iso_datetime(start_raw) or iso_datetime(start)
            serial = _int(_read(row, "serial", "serial#"))
            sql_id = _text(_read(row, "sql_id"))
            evidence = {
                "sid": sid,
                "serial": serial,
                "username": username,
                "sql_id": sql_id,
                "sql_exec_start": start_iso,
                "exec_seconds": exec_seconds,
                "status": _text(_read(row, "status")).upper(),
                "event": _text(_read(row, "event", "wait_event")),
                "sql_text": _text(_read(row, "sql_text", "sql_preview")),
                "warning_threshold_seconds": warn,
                "critical_threshold_seconds": crit,
            }
            findings.append(
                self.make_result(
                    severity=severity,
                    description=(
                        f"SQL {sql_id or 'unknown'} on session {sid} has been "
                        f"executing for {exec_seconds:g} seconds."
                    ),
                    evidence=evidence,
                    fingerprint=(
                        f"LONG_RUNNING_QUERY:{sid}:{serial if serial is not None else 'NA'}:"
                        f"{sql_id or 'NA'}:{start_iso}"
                    ),
                    settings=settings,
                )
            )
        return ValueEvaluation(findings=findings)
