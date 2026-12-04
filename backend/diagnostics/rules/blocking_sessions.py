"""R4 — blocking sessions and root blocker detection."""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any, Mapping

from backend.diagnostics.base_rule import BaseRule, ValueEvaluation, setting
from backend.models import Severity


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


def _normalize(value: Any) -> list[dict[str, Any]]:
    relationships = []
    if not isinstance(value, (list, tuple)):
        return relationships
    for row in value:
        if not isinstance(row, Mapping):
            continue
        blocker = _int(_read(row, "blocker_sid", "blocking_sid"))
        victim = _int(_read(row, "victim_sid", "sid"))
        if blocker is None or victim is None or blocker == victim:
            continue
        relationships.append(
            {
                "blocker_sid": blocker,
                "blocker_serial": _int(_read(row, "blocker_serial", "blocking_serial")),
                "blocker_user": _text(_read(row, "blocker_user", "blocking_user")),
                "blocker_sql_id": _text(
                    _read(row, "blocker_sql_id", "blocking_sql_id")
                ),
                "victim_sid": victim,
                "victim_serial": _int(_read(row, "victim_serial", "serial")),
                "victim_user": _text(_read(row, "victim_user", "username")),
                "event": _text(_read(row, "event", "wait_event")),
                "seconds_in_wait": max(
                    0, _int(_read(row, "seconds_in_wait", "wait_seconds")) or 0
                ),
                "sql_id": _text(_read(row, "sql_id")),
            }
        )
    return relationships


class BlockingSessionsRule(BaseRule):
    rule_id = "R4"
    incident_type = "BLOCKING_SESSIONS"
    required_metric = "sessions.blocking"
    probable_causes = (
        "Uncommitted transaction",
        "Long-running transaction",
        "Application session left open",
        "Conflicting updates",
        "Missing transaction handling",
        "Manual SQL session holding a lock",
    )

    def evaluate_value(
        self, value: Any, settings: Any, metric: Any = None
    ) -> ValueEvaluation:
        if value is None:
            return ValueEvaluation(data_sufficient=False, message="No blocking data")
        if not isinstance(value, (list, tuple)):
            return ValueEvaluation(data_sufficient=False, message="Malformed blocking data")

        relationships = _normalize(value)
        if not relationships:
            return ValueEvaluation(findings=[])

        warn_wait = int(setting(settings, "block_min_wait_seconds", 30))
        crit_wait = int(setting(settings, "block_crit_wait_seconds", 120))
        crit_victims = max(1, int(setting(settings, "block_crit_victims", 3)))

        edges: dict[int, list[dict[str, Any]]] = defaultdict(list)
        blockers: set[int] = set()
        victims: set[int] = set()
        for relation in relationships:
            edges[relation["blocker_sid"]].append(relation)
            blockers.add(relation["blocker_sid"])
            victims.add(relation["victim_sid"])

        root_blockers = blockers - victims
        if not root_blockers:  # defensive: a cycle has no natural root
            root_blockers = set(blockers)

        findings = []
        for root in sorted(root_blockers):
            reachable: list[dict[str, Any]] = []
            seen = {root}
            queue = deque([root])
            while queue:
                current = queue.popleft()
                for relation in edges.get(current, []):
                    reachable.append(relation)
                    if relation["victim_sid"] not in seen:
                        seen.add(relation["victim_sid"])
                        queue.append(relation["victim_sid"])

            victim_sids = sorted({relation["victim_sid"] for relation in reachable})
            victim_count = len(victim_sids)
            max_wait = max(
                (relation["seconds_in_wait"] for relation in reachable), default=0
            )

            if max_wait >= crit_wait or victim_count >= crit_victims:
                severity = Severity.CRITICAL
            elif max_wait >= warn_wait:
                severity = Severity.WARNING
            else:
                continue

            root_rows = [rel for rel in relationships if rel["blocker_sid"] == root]
            root_serial = root_rows[0]["blocker_serial"] if root_rows else None
            root_user = root_rows[0]["blocker_user"] if root_rows else ""
            root_sql_id = root_rows[0]["blocker_sql_id"] if root_rows else ""

            chain = [
                {
                    "blocker_sid": relation["blocker_sid"],
                    "victim_sid": relation["victim_sid"],
                    "event": relation["event"],
                    "seconds_in_wait": relation["seconds_in_wait"],
                }
                for relation in reachable
            ]
            evidence = {
                "root_blocker_sid": root,
                "root_blocker_serial": root_serial,
                "root_blocker_user": root_user,
                "root_blocker_sql_id": root_sql_id,
                "victim_sids": victim_sids,
                "victim_sessions": [
                    {
                        "sid": relation["victim_sid"],
                        "serial": relation["victim_serial"],
                        "user": relation["victim_user"],
                        "event": relation["event"],
                        "seconds_in_wait": relation["seconds_in_wait"],
                        "sql_id": relation["sql_id"],
                    }
                    for relation in reachable
                ],
                "wait_events": sorted(
                    {relation["event"] for relation in reachable if relation["event"]}
                ),
                "wait_durations": [
                    relation["seconds_in_wait"] for relation in reachable
                ],
                "sql_ids": sorted(
                    {relation["sql_id"] for relation in reachable if relation["sql_id"]}
                ),
                "victim_count": victim_count,
                "max_wait_seconds": max_wait,
                "warning_threshold_seconds": warn_wait,
                "critical_threshold_seconds": crit_wait,
                "critical_victim_count": crit_victims,
                "chain": chain,
            }
            serial_part = str(root_serial) if root_serial is not None else "NA"
            findings.append(
                self.make_result(
                    severity=severity,
                    description=(
                        f"Session {root} is the root blocker for {victim_count} "
                        f"victim session(s); maximum wait is {max_wait} seconds."
                    ),
                    evidence=evidence,
                    fingerprint=f"BLOCKING_SESSIONS:{root}:{serial_part}",
                    settings=settings,
                )
            )
        return ValueEvaluation(findings=findings)
