from dataclasses import FrozenInstanceError

import pytest

from backend.recommendations import recommendation_engine as engine_module
from backend.recommendations.recommendation_engine import (
    CORRECTIVE,
    INVESTIGATE,
    SUPPORTED_INCIDENT_TYPES,
    Recommendation,
    RecommendationEngine,
    UnsupportedIncidentType,
)

INCIDENT_TYPES = [
    "HIGH_CPU",
    "TABLESPACE_NEAR_CAPACITY",
    "INVALID_OBJECTS",
    "BLOCKING_SESSIONS",
    "LONG_RUNNING_QUERY",
]
RISK_LEVELS = {"LOW", "MEDIUM", "HIGH"}
HIGH_CPU_NORMALIZATION_CASES = [
    "HIGH_CPU",
    "high_cpu",
    "High_Cpu",
    " high_cpu",
    "HIGH_CPU   ",
    "  High_Cpu  ",
]
OTHER_NORMALIZATION_CASES = [
    ("tablespace_near_capacity", "TABLESPACE_NEAR_CAPACITY"),
    ("Invalid_Objects", "INVALID_OBJECTS"),
    ("  blocking_sessions  ", "BLOCKING_SESSIONS"),
    ("long_running_query", "LONG_RUNNING_QUERY"),
]
UNSUPPORTED_VALUES = ["UNKNOWN", "", "   ", "CPU", None, 123, []]


@pytest.fixture
def engine():
    return RecommendationEngine()


def make_recommendation(**overrides):
    values = {
        "incident_type": "HIGH_CPU",
        "kind": INVESTIGATE,
        "probable_causes": ("cause",),
        "recommended_action": "Inspect the incident.",
        "risk": "LOW",
        "risk_explanation": "Read-only analysis.",
        "requires_approval": False,
        "status": "NOT_REQUIRED",
        "automatic_execution": False,
    }
    values.update(overrides)
    return Recommendation(**values)


def test_supported_incident_types_are_the_expected_five():
    assert set(SUPPORTED_INCIDENT_TYPES) == set(INCIDENT_TYPES)
    assert len(SUPPORTED_INCIDENT_TYPES) == 5


@pytest.mark.parametrize("incident_type", INCIDENT_TYPES)
def test_supported_incident_type_returns_recommendations(engine, incident_type):
    assert engine.recommend(incident_type)


@pytest.mark.parametrize("incident_type", INCIDENT_TYPES)
def test_supported_incident_type_has_investigate_and_corrective(engine, incident_type):
    kinds = {rec.kind for rec in engine.recommend(incident_type)}
    assert INVESTIGATE in kinds
    assert CORRECTIVE in kinds


@pytest.mark.parametrize("incident_type", INCIDENT_TYPES)
def test_every_recommendation_is_complete(engine, incident_type):
    for rec in engine.recommend(incident_type):
        assert rec.incident_type == incident_type
        assert rec.probable_causes
        assert rec.recommended_action.strip()
        assert rec.risk in RISK_LEVELS
        assert rec.risk_explanation.strip()
        assert rec.automatic_execution is False


@pytest.mark.parametrize("incident_type", INCIDENT_TYPES)
def test_investigate_recommendations_do_not_require_approval(engine, incident_type):
    investigate = [rec for rec in engine.recommend(incident_type) if rec.kind == INVESTIGATE]
    assert investigate
    for rec in investigate:
        assert rec.requires_approval is False
        assert rec.status == "NOT_REQUIRED"


@pytest.mark.parametrize("incident_type", INCIDENT_TYPES)
def test_corrective_recommendations_require_approval(engine, incident_type):
    corrective = [rec for rec in engine.recommend(incident_type) if rec.kind == CORRECTIVE]
    assert corrective
    for rec in corrective:
        assert rec.requires_approval is True
        assert rec.status == "PENDING"


@pytest.mark.parametrize("incident_type", UNSUPPORTED_VALUES)
def test_unsupported_incident_type_raises(engine, incident_type):
    with pytest.raises(UnsupportedIncidentType):
        engine.recommend(incident_type)


def test_unsupported_error_message_identifies_value_and_supported_types(engine):
    unsupported = "UNKNOWN_TYPE"
    with pytest.raises(UnsupportedIncidentType) as exc_info:
        engine.recommend(unsupported)
    message = str(exc_info.value)
    assert unsupported in message
    for incident_type in INCIDENT_TYPES:
        assert incident_type in message


@pytest.mark.parametrize("incident_type", HIGH_CPU_NORMALIZATION_CASES)
def test_high_cpu_input_is_normalized(engine, incident_type):
    recs = engine.recommend(incident_type)
    assert recs
    assert all(rec.incident_type == "HIGH_CPU" for rec in recs)


@pytest.mark.parametrize("incident_type,expected", OTHER_NORMALIZATION_CASES)
def test_other_incident_types_are_normalized(engine, incident_type, expected):
    recs = engine.recommend(incident_type)
    assert recs
    assert all(rec.incident_type == expected for rec in recs)


def test_recommend_returns_independent_lists(engine):
    first = engine.recommend("HIGH_CPU")
    second = engine.recommend("HIGH_CPU")
    assert first == second
    assert first is not second


def test_mutating_a_returned_list_does_not_affect_other_or_future_results(engine):
    catalogue_actions = engine_module._CATALOGUE["HIGH_CPU"].actions
    first = engine.recommend("HIGH_CPU")
    second = engine.recommend("HIGH_CPU")
    baseline = list(second)
    first.clear()
    assert second == baseline
    assert engine.recommend("HIGH_CPU") == baseline
    assert engine_module._CATALOGUE["HIGH_CPU"].actions is catalogue_actions


def test_recommendation_objects_are_immutable(engine):
    rec = engine.recommend("HIGH_CPU")[0]
    with pytest.raises(FrozenInstanceError):
        rec.risk = "HIGH"


def test_corrective_recommendation_without_approval_raises():
    with pytest.raises(ValueError):
        make_recommendation(kind=CORRECTIVE, requires_approval=False, status="PENDING")


def test_investigate_recommendation_with_approval_raises():
    with pytest.raises(ValueError):
        make_recommendation(kind=INVESTIGATE, requires_approval=True)


def test_automatic_execution_true_raises():
    with pytest.raises(ValueError):
        make_recommendation(automatic_execution=True)


def test_unsupported_kind_raises():
    with pytest.raises(ValueError):
        make_recommendation(kind="UNKNOWN")


def test_unsupported_risk_raises():
    with pytest.raises(ValueError):
        make_recommendation(risk="EXTREME")


def test_investigate_with_pending_status_raises():
    with pytest.raises(ValueError):
        make_recommendation(kind=INVESTIGATE, requires_approval=False, status="PENDING")


def test_corrective_with_not_required_status_raises():
    with pytest.raises(ValueError):
        make_recommendation(kind=CORRECTIVE, requires_approval=True, status="NOT_REQUIRED")


def test_empty_probable_causes_raises():
    with pytest.raises(ValueError):
        make_recommendation(probable_causes=())


def test_blank_recommended_action_raises():
    with pytest.raises(ValueError):
        make_recommendation(recommended_action="   ")


def test_blank_risk_explanation_raises():
    with pytest.raises(ValueError):
        make_recommendation(risk_explanation="   ")
