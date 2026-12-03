# Person 3 — Authentication and Password Hashing

## Overview

`backend/security.py` provides credential hashing and authentication for the
two required roles, `VIEWER` and `ADMIN`. It uses the Python standard library
only (`hashlib.pbkdf2_hmac`, `hmac.compare_digest`, `secrets`) to avoid
`passlib`/`bcrypt` compatibility problems on Python 3.14.

## Responsibilities

- Hash passwords with PBKDF2-HMAC-SHA256 and a random 16-byte salt.
- Verify passwords in constant time and reject malformed hashes safely.
- Detect hashes that need re-hashing with stronger parameters.
- Authenticate the configured `ADMIN` and `VIEWER` accounts.
- Avoid disclosing whether a username exists through response timing.
- Never log, return or store plaintext passwords.

## Hash format

```
pbkdf2_sha256$<iterations>$<base64-salt>$<base64-derived-key>
```

- Default iterations: `600000` (OWASP recommendation for PBKDF2-SHA256).
- Key length: 32 bytes.
- Base64 uses the standard alphabet; `$` is the field separator.
- The value is safe to paste into `ADMIN_PASSWORD_HASH` or
  `VIEWER_PASSWORD_HASH` in `.env`.

Generate a hash with:

```powershell
python -m scripts.make_password_hash
```

For non-interactive use:

```powershell
Get-Content password.txt | python -m scripts.make_password_hash --stdin
```

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `ADMIN_USERNAME` | `admin` | Administrator login. |
| `ADMIN_PASSWORD_HASH` | empty | PBKDF2 hash; empty disables the account. |
| `VIEWER_USERNAME` | `viewer` | Read-only login. |
| `VIEWER_PASSWORD_HASH` | empty | PBKDF2 hash; empty disables the account. |

An account with an empty hash cannot authenticate. `.env` is ignored by Git
and must never contain a real hash in `.env.example`.

## Public API

| Symbol | Purpose |
| --- | --- |
| `hash_password(password, iterations=...)` | Produce a salted hash. |
| `verify_password(password, encoded)` | Constant-time check; `False` on malformed input. |
| `needs_rehash(encoded, iterations=...)` | Detect outdated parameters. |
| `get_configured_user(username)` | Return the principal or `None` (no password check). |
| `authenticate(username, password)` | Return an `AuthenticatedUser` or `None`. |
| `AuthenticatedUser` | Frozen `username` + `role`; `is_admin` / `is_viewer`. |
| `has_role(user, required)` | Role check; `ADMIN` satisfies every role. |
| `user_for_role(role)` | Build a system principal (scheduler/background jobs). |

## Roles

| Role | Meaning |
| --- | --- |
| `VIEWER` | Read-only access to incidents, metrics and approvals. |
| `ADMIN` | All viewer actions plus lifecycle changes and approvals. |

Roles are uppercase everywhere (API, tests and documentation).

## Security properties

- Random per-password salt, so identical passwords produce different hashes.
- Constant-time comparison via `hmac.compare_digest`.
- Malformed/absurd hashes are rejected; iteration counts are bounded
  (`1000 … 10,000,000`) to avoid denial-of-service via crafted hashes.
- Unknown usernames still perform a dummy PBKDF2 computation to reduce
  username-enumeration timing differences.
- No password material appears in audit logs or `repr()` output.

## Testing

```powershell
python -m pytest backend/tests/test_security.py -q
```

Tests cover hashing round-trips, salts, Unicode, malformed hashes, tampering,
re-hash detection, role checks, authentication success/failure, disabled
accounts and unknown users.
