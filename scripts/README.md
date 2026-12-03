# Person 3 — Operational Scripts

Run these modules from the repository root so `backend` is importable.

## `make_password_hash.py`

Creates a PBKDF2-HMAC-SHA256 hash in the format
`pbkdf2_sha256$<iterations>$<salt>$<key>`.

```powershell
python -m scripts.make_password_hash
python -m scripts.make_password_hash --iterations 600000
Get-Content .\password.txt | python -m scripts.make_password_hash --stdin
```

- Interactive mode asks twice and never echoes the password.
- `--stdin` reads one line (useful for CI); the plaintext is not echoed.
- Passwords shorter than 8 characters are rejected.
- Copy the printed hash into `ADMIN_PASSWORD_HASH` or `VIEWER_PASSWORD_HASH`.
- Never commit plaintext passwords or generated hashes with real credentials.

## `benchmark_api.py`

Measures the running application over real HTTP. It never invents values.

```powershell
# terminal 1
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000

# terminal 2
$env:BENCHMARK_USERNAME = "admin"
$env:BENCHMARK_PASSWORD = "<password>"
python -m scripts.benchmark_api --requests 50 --prepare-cycle
```

Options:

| Option | Default | Meaning |
| --- | --- | --- |
| `--base-url` | `http://127.0.0.1:8000` | Running server. |
| `--username` | `BENCHMARK_USERNAME`, `ADMIN_USERNAME`, `admin` | Basic auth user. |
| `--password` | `BENCHMARK_PASSWORD` or prompt | Basic auth password. |
| `--requests` | `50` | Measured requests per endpoint. |
| `--warmup` | `3` | Unmeasured warm-up requests per endpoint. |
| `--prepare-cycle` | off | POST `/api/metrics/collect` so `/api/metrics/latest` has a result. |
| `--output` | none | Write the JSON evidence file. |
| `--json-only` | off | Print only the JSON summary. |

Endpoints: `/api/health`, `/api/metrics/latest`, `/api/incidents`,
`/api/approvals/pending`. Output includes request count, successes, failures,
average, median, p95 and maximum latency. Non-2xx responses are counted as
failures; connection errors are counted and reported by exception class.

Example evidence:

```powershell
python -m scripts.benchmark_api --requests 50 --prepare-cycle `
  --output docs/benchmark_results.json
```

`docs/benchmark_results.json` is generated from an actual run and is not
hand-edited.
