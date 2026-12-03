# `backend/tests` — Person 3 Test Suite

Run from the repository root:

```powershell
python -m pytest backend/tests -q
```

No Oracle instance, running server or network access is required. SQLite tests
use a temporary database via the `temp_db` fixture in `conftest.py`; API/page
tests use `fastapi.testclient.TestClient` with low-cost PBKDF2 hashes
(2,000 iterations) and mocked pipeline output.

| File | Covers |
| --- | --- |
| `test_database.py` | Schema, foreign keys, unique/partial indexes, check constraints, audit, transactions, UTC timestamps. |
| `test_incident_manager.py` | Deduplication, recurrence, transition rules, false positives, evidence FIRST/CURRENT, auto-clear safety, audit. |
| `test_security.py` | Hash format, verification, rehash policy, unknown user, roles, 401/403 dependencies. |
| `test_approval_manager.py` | Pending list, approve/reject, duplicate decisions, non-approvable kinds, rejection comment, no execution. |
| `test_pipeline.py` | Success/partial/failed cycles, missing upstream modules, evaluated-type filtering, recommendation attachment, latest cache. |
| `test_scheduler.py` | Immediate/periodic runs, overlap skip, failure survival, statuses, start/stop, last run. |
| `test_api.py` | Auth, status codes, endpoint contracts, incident/approval flows, health degradation, exception mapping. |
| `test_pages.py` | Page authentication, rendering, role controls, HTML escaping, 404 page, history content, offline assets. |

Measured result (this repository, Python 3.14.4): see the final
`python -m pytest backend/tests -q` output in `docs/person3_report.md`.
