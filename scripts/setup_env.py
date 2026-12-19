"""Prepare a runnable local ``.env`` (idempotent, never commits secrets).

Usage (from the repository root, with the project virtualenv python)::

    python -m scripts.setup_env           # prompts for missing passwords
    python -m scripts.setup_env --help

Behaviour:
- copies ``.env.example`` to ``.env`` when ``.env`` does not exist;
- fills ``ADMIN_PASSWORD_HASH`` / ``VIEWER_PASSWORD_HASH`` only when they
  are empty (existing hashes are never overwritten, no ``--force`` flag);
- creates the SQLite data directory so the first start cannot fail on it;
- plaintext passwords are prompted with ``getpass`` and never printed,
  logged or written to disk.

The Oracle password is intentionally *not* prompted for here: Oracle is
optional at startup (the app runs ``degraded`` without it) and each
collaborator fills ``ORACLE_PASSWORD`` in their own ``.env``.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from backend.security import MIN_PASSWORD_LENGTH, hash_password

REPO_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = REPO_ROOT / ".env"
EXAMPLE_FILE = REPO_ROOT / ".env.example"


def _read_values(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, _, value = stripped.partition("=")
            values[key.strip()] = value.strip()
    return values


def _set_value(lines: list[str], key: str, value: str) -> list[str]:
    prefix = f"{key}="
    result, replaced = [], False
    for line in lines:
        if line.startswith(prefix):
            result.append(f"{key}={value}")
            replaced = True
        else:
            result.append(line)
    if not replaced:
        result.append(f"{key}={value}")
    return result


def _prompt_password(label: str) -> str:
    try:
        password = getpass.getpass(label)
        if not password:
            confirmation = ""
        else:
            confirmation = getpass.getpass(f"Confirm {label[0].lower()}{label[1:]}")
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.", file=sys.stderr)
        raise SystemExit(1) from None
    if password != confirmation:
        print(f"Error: passwords for {label} do not match.", file=sys.stderr)
        raise SystemExit(1)
    return password


def _hash_for(label: str, provided: str | None, *, interactive: bool) -> str:
    password = provided
    if password is None and interactive:
        password = _prompt_password(label)
    if not password:  # pragma: no cover - guarded by caller
        return ""
    if len(password) < MIN_PASSWORD_LENGTH:
        print(
            f"Error: {label.lower()} must contain at least "
            f"{MIN_PASSWORD_LENGTH} characters.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    return hash_password(password)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create/update .env next steps: copy .env.example, "
        "generate missing ADMIN/VIEWER password hashes, create data dir.",
    )
    parser.add_argument("--admin-password", default=None,
                        help="admin password (prefer the interactive prompt)")
    parser.add_argument("--viewer-password", default=None,
                        help="viewer password (prefer the interactive prompt)")
    parser.add_argument("--no-prompt", action="store_true",
                        help="never prompt; fail if a required hash is missing")
    args = parser.parse_args(argv)
    interactive = not args.no_prompt and sys.stdin.isatty()

    if not ENV_FILE.exists():
        if not EXAMPLE_FILE.exists():
            print(f"Error: {EXAMPLE_FILE} is missing from the repository.",
                  file=sys.stderr)
            return 1
        ENV_FILE.write_text(
            EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8"
        )
        print("Created .env from .env.example")

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    values = _read_values(lines)

    for key, label, provided in (
        ("ADMIN_PASSWORD_HASH", "Admin password: ", args.admin_password),
        ("VIEWER_PASSWORD_HASH", "Viewer password: ", args.viewer_password),
    ):
        if values.get(key):
            continue
        hashed = _hash_for(label, provided, interactive=interactive)
        if not hashed:
            print(
                f"Error: {key} is empty in .env and no password was provided. "
                "Re-run interactively or pass the matching --*-password option.",
                file=sys.stderr,
            )
            return 1
        lines = _set_value(lines, key, hashed)
        print(f"Generated {key} in .env")

    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

    sqlite_path = values.get("SQLITE_PATH", "data/incidents.db")
    data_dir = (REPO_ROOT / Path(sqlite_path).parent).resolve()
    data_dir.mkdir(parents=True, exist_ok=True)

    print("Setup OK. Start the project with start_front.bat")
    print("(or: python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
