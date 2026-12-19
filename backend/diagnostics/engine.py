"""Deterministic diagnostic engine (Person 2).

The engine evaluates every rule against the collected metrics, in a fixed
order, and returns a :class:`~backend.models.DiagnosticReport` containing the
findings and one outcome per incident type.  A failing rule never prevents the
other rules from running.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from backend.config import Thresholds, get_thresholds
from backend.diagnostics.base_rule import BaseRule
from backend.diagnostics.rules import ALL_RULES
from backend.models import (
    DiagnosticReport,
    DiagnosticResult,
    OutcomeState,
    RuleOutcome,
)

log = logging.getLogger(__name__)


def default_rules(thresholds: Thresholds | None = None) -> list[BaseRule]:
    """Instantiate the five rules in catalogue order."""
    thresholds = thresholds or get_thresholds()
    return [rule_class(thresholds) for rule_class in ALL_RULES]


class DiagnosticEngine:
    """Run the rule catalogue against one metric collection."""

    def __init__(
        self,
        rules: list[BaseRule] | None = None,
        thresholds: Thresholds | None = None,
    ) -> None:
        self.thresholds = thresholds or get_thresholds()
        self.rules = rules if rules is not None else default_rules(self.thresholds)

    def run(
        self, metrics: Mapping[str, Any] | None, settings: Any = None
    ) -> DiagnosticReport:
        report = DiagnosticReport()
        for rule in self.rules:
            try:
                findings, outcome = rule.evaluate(metrics or {})
            except Exception as exc:  # defensive: rules must never crash a cycle
                log.exception("Rule %s crashed", rule.rule_id)
                findings = []
                outcome = RuleOutcome(
                    rule.rule_id,
                    rule.incident_type,
                    OutcomeState.FAILED,
                    f"{exc.__class__.__name__}: {exc}",
                )
            report.results.extend(findings)
            report.outcomes[rule.incident_type] = outcome
        return report


def run_diagnostics(
    metrics: Mapping[str, Any] | None, settings: Any = None
) -> DiagnosticReport:
    """Convenience wrapper used by scripts and tests."""
    return DiagnosticEngine().run(metrics, settings)
