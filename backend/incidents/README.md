# Person 3 — Incident Lifecycle Manager

## Overview

`incident_manager.py` turns Person 2 `DiagnosticResult` findings into durable
incidents in the application SQLite database. It owns de-duplication,
occurrence counting, evidence history, status transitions, false-positive
marking and safe auto-clear. It does not collect Oracle metrics and does not
implement diagnostic rules.

## Responsibilities

- De-duplicate unresolved findings by a stable `fingerprint`.
- Increment `occurrence_count` on re-detection.
- Preserve the **FIRST** evidence snapshot and refresh the **CURRENT** one.
- Store recommendations without duplicating identical advice.
- Enforce the lifecycle `OPEN → ACKNOWLEDGED → UNDER_INVESTIGATION → RESOLVED`.
- Create a new incident when a resolved problem returns.
- Auto-resolve only after `AUTO_CLEAR_CYCLES` consecutive *evaluated* cycles.
- Write an `audit_logs` row for every important action.
- Refuse `automatic_execution=True` at every level.

## Architecture

```
backend/incidents/
├── incident_manager.py   # IncidentManager + module-level wrappers
└── README.md
```

The manager accepts dataclass-like objects (Person 2 models) **or** mappings.
It never imports Person 1/2 modules, which keeps the layers decoupled and lets
tests use small fakes.

## Public API

| Function | Purpose |
| --- | --- |
| `IncidentManager.process_finding(result, actor)` | Persist one finding; returns the incident id. |
| `IncidentManager.evaluate_cycle(results, evaluated_incident_types, cycles_required)` | Persist a whole monitoring cycle and apply auto-clear. |
| `IncidentManager.add_recommendations(incident_id, recommendations)` | Attach advice idempotently. |
| `IncidentManager.get_incident(incident_id)` | Full incident, evidence, recommendations, history, decisions. |
| `IncidentManager.list_incidents(...)` | Filter by status/severity/type, paginate, optionally include resolved. |
| `IncidentManager.acknowledge_incident(id, actor)` | `OPEN → ACKNOWLEDGED`. |
| `IncidentManager.start_investigation(id, actor)` | `OPEN/ACKNOWLEDGED → UNDER_INVESTIGATION`. |
| `IncidentManager.resolve_incident(id, actor, comment)` | `→ RESOLVED` (manual). |
| `IncidentManager.mark_false_positive(id, actor, comment)` | Flag with a mandatory comment. |
| `IncidentManager.auto_clear(evaluated_types, detected_fingerprints, cycles_required)` | Advance clear streaks safely. |

Module-level wrappers (`process_finding`, `get_incident`, `list_incidents`,
`acknowledge_incident`, `start_investigation`, `resolve_incident`,
`mark_false_positive`) use a default `IncidentManager` instance.

## Auto-clear safety rules

An incident is auto-resolved only when **all** of the following hold:

1. Its `incident_type` appears in `evaluated_incident_types` — the rule really
   ran with valid data.
2. Its `fingerprint` is absent from the detected fingerprints of the cycle.
3. The clear streak reaches `cycles_required` (default
   `AUTO_CLEAR_CYCLES=3`).

Skipped rules, unavailable/failed metrics and Oracle downtime must be omitted
from `evaluated_incident_types`; therefore they can never clear an incident.
A re-detection resets the streak to `0`.

## Data model

| Field | Meaning |
| --- | --- |
| `incident_type` | Rule family, e.g. `HIGH_CPU`. |
| `fingerprint` | Stable identity used for de-duplication. |
| `severity` | `INFO`, `WARNING` or `CRITICAL`. |
| `status` | `OPEN`, `ACKNOWLEDGED`, `UNDER_INVESTIGATION`, `RESOLVED`. |
| `occurrence_count` | Number of detections of the active incident. |
| `clear_cycles` | Consecutive evaluated cycles with no detection. |
| `resolution_source` | `MANUAL` or `AUTO_CLEARED`. |
| `automatic_execution` | Always `0` (database CHECK). |

## Testing

```powershell
python -m pytest backend/tests/test_incident_manager.py -q
```

The suite uses temporary SQLite databases (see `backend/tests/conftest.py`) and
never touches `data/incidents.db` or a live Oracle connection.

## Limitations

- Person 1 collectors and Person 2 rules are owned by other teammates; this
  module only consumes their output.
- The manager stores recommendations but does not execute them.
