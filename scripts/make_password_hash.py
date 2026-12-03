"""Generate a PBKDF2 password hash for the Person 3 ``.env`` file.

Usage::

    python -m scripts.make_password_hash
    python -m scripts.make_password_hash --stdin < password.txt

The plaintext password is never echoed, logged or written to disk.  Copy the
printed hash into ``ADMIN_PASSWORD_HASH`` or ``VIEWER_PASSWORD_HASH``.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from backend.security import DEFAULT_ITERATIONS, MIN_PASSWORD_LENGTH, hash_password


def _prompt(label: str) -> str:
    try:
        return getpass.getpass(label)
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.", file=sys.stderr)
        raise SystemExit(1) from None


def _fail(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Create a PBKDF2-HMAC-SHA256 hash for a Person 3 account."
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=DEFAULT_ITERATIONS,
        help=f"PBKDF2 iterations (default: {DEFAULT_ITERATIONS})",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="read the password from standard input (one line, no confirmation)",
    )
    args = parser.parse_args(argv)

    if args.stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = _prompt("Password: ")
        if not password:
            _fail("the password must not be empty")
        confirmation = _prompt("Confirm password: ")
        if password != confirmation:
            _fail("passwords do not match")

    if len(password) < MIN_PASSWORD_LENGTH:
        _fail(f"the password must contain at least {MIN_PASSWORD_LENGTH} characters")

    try:
        encoded = hash_password(password, iterations=args.iterations)
    except (TypeError, ValueError) as exc:
        _fail(str(exc))

    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
