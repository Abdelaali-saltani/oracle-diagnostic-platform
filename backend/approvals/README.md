# Person 3 — Approval Workflow

## Overview

`approval_manager.py` records human decisions on corrective recommendations.
It is the only path that can move a recommendation from `PENDING` to
`APPROVED` or `REJECTED`. It **never executes SQL**: approvals are a governance
record, not an automation engine.

The `{id}` in `POST /api/approvals/{id}/approve` and `/reject` is the
**recommendation id**. Pending items have no approval row yet, so an approval
id cannot be used to decide them.

## Responsibilities

- List corrective recommendations awaiting a decision.
- Record exactly one decision per recommendation (database-enforced).
- Require an actor for every decision.
- Require a written reason when rejecting.
- Write `APPROVAL_APPROVED` / `APPROVAL_REJECTED` audit rows.
- Keep `execution_performed = 0` and `automatic_execution = 0` forever.

## Architecture

```
backend/approvals/
├── approval_manager.py   # decision workflow + queries
└── README.md
```

```
recommendations (PENDING)
        │  approve(id, admin, comment)
        ▼
approvals (APPROVED/REJECTED, execution_performed = 0)
        │
        └─ audit_logs (APPROVAL_APPROVED / APPROVAL_REJECTED)
```

## Public API

| Function | Purpose |
| --- | --- |
| `list_pending_approvals(limit, offset)` | Corrective recommendations with `requires_approval = 1` and status `PENDING`. |
| `list_decisions(limit, offset)` | Recorded decisions, newest first. |
| `get_approval(recommendation_id)` | Recommendation + `decision` (or `None`) + `pending`/`decided` flags. |
| `approve(recommendation_id, decided_by, comment="")` | Record an approval. |
| `reject(recommendation_id, decided_by, comment)` | Record a rejection; comment required. |

Aliases `list_pending`, `approve_recommendation`, `reject_recommendation` exist
for the mission function names.

## Error contract

| Exception | HTTP status (API layer) | Cause |
| --- | --- | --- |
| `NotFound` | 404 | Recommendation id does not exist. |
| `AlreadyDecided` | 409 | A decision (or non-pending status) already exists. |
| `NotApprovable` | 422 | The recommendation does not require approval. |
| `ValidationError` | 422 | Missing actor or missing rejection comment. |
| `ValueError` | 422 | Invalid pagination or decision value. |

## Guarantees

- `UNIQUE(recommendation_id)` on `approvals` prevents double decisions.
- Concurrent double submissions are caught as `AlreadyDecided`.
- `CHECK (execution_performed = 0)` and `CHECK (automatic_execution = 0)` make
  SQL execution impossible at the database level.
- Decisions do not change the incident status; resolving the incident is a
  separate lifecycle action.

## Testing

```powershell
python -m pytest backend/tests/test_approval_manager.py -q
```

Tests use temporary databases and verify approvals, rejections, idempotency
failure, audit rows, pagination and the non-approvable investigation case.

## Limitations

- No recommendation is executed by design.
- Only one decision per recommendation is supported.
