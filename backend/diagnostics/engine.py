"""Deterministic diagnostic engine (Person 2).

Runs every rule against the collected metrics exactly once.  A rule that raises
is isolated: it becomes a ``FAILED`` outcome and cannot stop the other rules.
Outcomes are keyed by incident type because that is what the application uses
to decide whether an incident may be auto-cleared.
"""

from __future__ import annotations

import logging
from typing import Any, Iterable, Mapping

from backend.config import get_settings
from backend.diagnostics.base_rule import RuleOutcome
from backend.diagnostics.rules.blocking_sessions import BlockingSessionsRule
from backend.diagnostics.rules.high_cpu import HighCpuRule
from backend.diagnostics.rules.invalid_objects import InvalidObjectsRule
from backend.diagnostics.rules.long_running_queries import LongRunningQueryRule
from backend.diagnostics.rules.tablespace_capacity import TablespaceCapacityRule
from backend.models import DiagnosticReport, RuleState

log = logging.getLogger(__name__)

DEFAULT_RULES = (
    HighCpuRule,
    TablespaceCapacityRule,
    InvalidObjectsRule,
    BlockingSessionsRule,
    LongRunningQueryRule,
)


class DiagnosticEngine:
    """Apply all configured rules to one metrics mapping."""

    def __init__(self, rules: Iterable[Any] | None = None) -> None:
        self.rules = [
            rule_class() if isinstance(rule_class, type) else rule_class
            for rule_class in (rules if rules is not None else DEFAULT_RULES)
        ]

    def run(
        self,
        metrics: Mapping[str, Any],
        settings: Any = None,
    ) -> DiagnosticReport:
        settings = settings or get_settings()
        report = DiagnosticReport()
        for rule in self.rules:
            incident_type = getattr(rule, "incident_type", "") or getattr(
                rule, "rule_id", "UNKNOWN"
            )
            try:
                evaluation = rule.evaluate(metrics or {}, settings)
            except Exception as exc:
                log.exception("Diagnostic rule %s failed", getattr(rule, "rule_id", rule))
                report.outcomes[incident_type] = RuleOutcome(
                    rule_id=getattr(rule, "rule_id", ""),
                    incident_type=incident_type,
                    state=RuleState.FAILED,
                    metric_name=getattr(rule, "required_metric", ""),
                    message="rule crashed while evaluating",
                    error=f"{exc.__class__.__name__}: {exc}",
                )
                continue

            report.results.extend(evaluation.findings)
            report.outcomes[incident_type] = evaluation.outcome
        return report

    def run_cycle(
        self, metrics: Mapping[str, Any], settings: Any = None
    ) -> DiagnosticReport:
        """Alias used by scripts and the roadmap."""
        return self.run(metrics, settings)
