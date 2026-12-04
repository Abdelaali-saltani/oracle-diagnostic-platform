from dataclasses import dataclass, replace

INVESTIGATE = "INVESTIGATE"
CORRECTIVE = "CORRECTIVE"

SUPPORTED_INCIDENT_TYPES = (
    "HIGH_CPU",
    "TABLESPACE_NEAR_CAPACITY",
    "INVALID_OBJECTS",
    "BLOCKING_SESSIONS",
    "LONG_RUNNING_QUERY",
)

_RISK_LEVELS = ("LOW", "MEDIUM", "HIGH")


class UnsupportedIncidentType(ValueError):
    """Raised when no recommendation template exists for an incident type."""


def _unsupported_error(incident_type: object) -> UnsupportedIncidentType:
    supported = ", ".join(SUPPORTED_INCIDENT_TYPES)
    return UnsupportedIncidentType(
        f"Unsupported incident type: {incident_type!r}. Supported types: {supported}"
    )


@dataclass(frozen=True)
class Recommendation:
    incident_type: str
    kind: str
    probable_causes: tuple[str, ...]
    recommended_action: str
    risk: str
    risk_explanation: str
    requires_approval: bool
    status: str
    automatic_execution: bool = False

    def __post_init__(self) -> None:
        if self.kind not in (INVESTIGATE, CORRECTIVE):
            raise ValueError(f"Unsupported recommendation kind: {self.kind!r}")
        if self.kind == INVESTIGATE:
            if self.requires_approval:
                raise ValueError("Investigative recommendations must not require approval")
            if self.status != "NOT_REQUIRED":
                raise ValueError("Investigative recommendations must have status NOT_REQUIRED")
        else:
            if not self.requires_approval:
                raise ValueError("Corrective recommendations must require human approval")
            if self.status != "PENDING":
                raise ValueError("Corrective recommendations must have status PENDING")
        if not self.probable_causes:
            raise ValueError("Recommendations must include at least one probable cause")
        if not isinstance(self.recommended_action, str) or not self.recommended_action.strip():
            raise ValueError("Recommendations must include a recommended action")
        if not isinstance(self.risk_explanation, str) or not self.risk_explanation.strip():
            raise ValueError("Recommendations must include a risk explanation")
        if self.automatic_execution:
            raise ValueError("Automatic execution must always be false")
        if self.risk not in _RISK_LEVELS:
            raise ValueError(f"Unsupported risk level: {self.risk!r}")

    def to_dict(self) -> dict:
        return {
            "incident_type": self.incident_type,
            "kind": self.kind,
            "probable_causes": list(self.probable_causes),
            "recommended_action": self.recommended_action,
            "risk": self.risk,
            "risk_explanation": self.risk_explanation,
            "requires_approval": self.requires_approval,
            "status": self.status,
            "automatic_execution": self.automatic_execution,
        }


@dataclass(frozen=True)
class _ActionTemplate:
    kind: str
    action: str
    risk: str
    risk_explanation: str


@dataclass(frozen=True)
class _IncidentTemplate:
    probable_causes: tuple[str, ...]
    actions: tuple[_ActionTemplate, ...]


_CATALOGUE: dict[str, _IncidentTemplate] = {
    "HIGH_CPU": _IncidentTemplate(
        probable_causes=(
            "Expensive SQL statements",
            "Excessive concurrent workload",
            "Inefficient execution plans",
            "Missing or ineffective indexes",
            "PL/SQL calculation loops",
            "Multiple simultaneous batch jobs",
        ),
        actions=(
            _ActionTemplate(
                INVESTIGATE,
                "Display the execution plan of the top CPU statement and identify the owning application.",
                "LOW",
                "Read-only analysis.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "After plan review, tune the top CPU statement through statistics, indexing or a "
                "controlled rewrite in a change window.",
                "MEDIUM",
                "Plan changes can improve one query and degrade others.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "As a last resort, request that the DBA on call cancel the offending session through "
                "an authorized manual procedure.",
                "HIGH",
                "Terminating a session rolls back its work and may interrupt a business process.",
            ),
        ),
    ),
    "TABLESPACE_NEAR_CAPACITY": _IncidentTemplate(
        probable_causes=(
            "Rapid data growth",
            "Maximum datafile size reached",
            "Autoextend disabled or its maximum reached",
            "Large test objects",
            "Data retention problems",
            "Unexpected index or segment growth",
        ),
        actions=(
            _ActionTemplate(
                INVESTIGATE,
                "List the largest segments in the affected tablespace and review recent growth.",
                "LOW",
                "Read-only analysis.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "Add capacity to the tablespace, or raise the maximum size of an autoextensible file, "
                "after verifying free disk space.",
                "MEDIUM",
                "Consumes disk space; a wrong size can fill the file system.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "Archive or purge obsolete data in the tablespace according to the retention policy.",
                "HIGH",
                "Deleting data is irreversible without backup.",
            ),
        ),
    ),
    "INVALID_OBJECTS": _IncidentTemplate(
        probable_causes=(
            "Compilation syntax error",
            "Missing dependency",
            "Changed package specification",
            "Dropped or renamed object",
            "Invalid referenced column",
            "Failed application deployment",
        ),
        actions=(
            _ActionTemplate(
                INVESTIGATE,
                "Read the compilation errors for the affected owner and review dependent objects.",
                "LOW",
                "Read-only analysis.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "Fix the source of the failing object or objects and recompile them after review.",
                "MEDIUM",
                "Changing code affects dependent applications.",
            ),
        ),
    ),
    "BLOCKING_SESSIONS": _IncidentTemplate(
        probable_causes=(
            "Uncommitted transaction",
            "Long-running transaction",
            "Application session left open",
            "Conflicting updates",
            "Missing transaction handling",
            "Manual session holding a lock",
        ),
        actions=(
            _ActionTemplate(
                INVESTIGATE,
                "Inspect the root blocker session, what it last executed, and whether its transaction "
                "is still open.",
                "LOW",
                "Read-only analysis.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "Contact the owner of the root blocker session and ask them to commit or roll back the "
                "transaction.",
                "LOW",
                "Organisational action; no database change by the platform.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "If the owner is unreachable, the DBA may terminate the blocker through an authorized "
                "manual procedure.",
                "HIGH",
                "The blocker's uncommitted work is rolled back.",
            ),
        ),
    ),
    "LONG_RUNNING_QUERY": _IncidentTemplate(
        probable_causes=(
            "Inefficient execution plan",
            "Full table scan or missing index",
            "Stale optimizer statistics",
            "Large data volume",
            "Blocking or resource wait",
            "Unexpected application workload",
        ),
        actions=(
            _ActionTemplate(
                INVESTIGATE,
                "Show the execution plan of the long-running statement and check whether the session "
                "is waiting on a lock.",
                "LOW",
                "Read-only analysis.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "Review optimizer statistics and indexes for the tables used by the statement.",
                "MEDIUM",
                "Gathering statistics can change plans of other statements.",
            ),
            _ActionTemplate(
                CORRECTIVE,
                "If the statement is not business-critical, cancel it through an authorized manual "
                "procedure.",
                "HIGH",
                "Rollback of a long statement can itself take a long time.",
            ),
        ),
    ),
}


class RecommendationEngine:
    """Deterministic recommendations selected by incident type."""

    def recommend(self, incident_type: str) -> list[Recommendation]:
        """Return independent recommendation objects for the given incident type."""
        if not isinstance(incident_type, str):
            raise _unsupported_error(incident_type)
        normalized = incident_type.strip().upper()
        template = _CATALOGUE.get(normalized)
        if template is None:
            raise _unsupported_error(incident_type)
        return [
            Recommendation(
                incident_type=normalized,
                kind=action.kind,
                probable_causes=template.probable_causes,
                recommended_action=action.action,
                risk=action.risk,
                risk_explanation=action.risk_explanation,
                requires_approval=action.kind == CORRECTIVE,
                status="PENDING" if action.kind == CORRECTIVE else "NOT_REQUIRED",
                automatic_execution=False,
            )
            for action in template.actions
        ]

    def recommend_for(self, finding) -> list[Recommendation]:
        """Return recommendations enriched with a finding's evidence.

        The generic incident-type catalogue remains the source of actions.  If
        the finding carries probable causes in its evidence, those causes are
        placed first so the operator sees the context that triggered the rule.
        """
        if isinstance(finding, dict):
            incident_type = finding.get("incident_type")
            evidence = finding.get("evidence") or {}
        else:
            incident_type = getattr(finding, "incident_type", None)
            evidence = getattr(finding, "evidence", None) or {}

        base = self.recommend(incident_type)
        if not isinstance(evidence, dict):
            return base

        extra = evidence.get("probable_causes") or evidence.get("causes") or []
        if isinstance(extra, str):
            extra = [extra]
        extra_causes = tuple(
            str(cause).strip() for cause in extra if str(cause).strip()
        )
        if not extra_causes:
            return base

        enriched = []
        for recommendation in base:
            causes = tuple(
                dict.fromkeys((*extra_causes, *recommendation.probable_causes))
            )
            enriched.append(replace(recommendation, probable_causes=causes))
        return enriched
