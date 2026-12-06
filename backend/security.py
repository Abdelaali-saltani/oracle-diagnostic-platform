"""Authentication and password hashing for the Person 3 application.

The platform deliberately avoids ``passlib``/``bcrypt`` and uses the Python
standard library (PBKDF2-HMAC-SHA256) so it stays dependency-light and works
on the project's Python 3.14 interpreter.

Hash format (single line, safe for ``.env`` values)::

    pbkdf2_sha256$<iterations>$<base64-salt>$<base64-derived-key>

Roles are the two uppercase roles required by the mission: ``VIEWER`` and
``ADMIN``.  Passwords are never logged, stored in source or returned by the
API.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import logging
import secrets
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, HTTPException, Request
from fastapi import status as http_status
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from backend.settings import get_settings

log = logging.getLogger(__name__)

HASH_ALGORITHM = "pbkdf2_sha256"
HASH_NAME = "sha256"
DEFAULT_ITERATIONS = 600_000
MIN_ITERATIONS = 1_000
MAX_ITERATIONS = 10_000_000
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 8

ROLE_VIEWER = "VIEWER"
ROLE_ADMIN = "ADMIN"
ROLES = (ROLE_VIEWER, ROLE_ADMIN)


class SecurityError(Exception):
    """Base class for authentication configuration errors."""


@dataclass(frozen=True)
class AuthenticatedUser:
    """A successfully authenticated principal."""

    username: str
    role: str

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise ValueError(f"unsupported role: {self.role!r}")

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def is_viewer(self) -> bool:
        return self.role == ROLE_VIEWER


# ----------------------------------------------------------------------
# Encoding helpers
# ----------------------------------------------------------------------
def _b64encode(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii").rstrip("=")


def _b64decode(text: str) -> bytes:
    padding = "=" * (-len(text) % 4)
    return base64.b64decode(text + padding, validate=True)


# ----------------------------------------------------------------------
# Password hashing
# ----------------------------------------------------------------------
def hash_password(
    password: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    salt: bytes | None = None,
) -> str:
    """Return a salted PBKDF2-HMAC-SHA256 hash for *password*.

    ``salt`` is injectable for deterministic tests only; production callers
    should rely on the default cryptographically secure random salt.
    """
    if not isinstance(password, str):
        raise TypeError("password must be a string")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(
            f"password must contain at least {MIN_PASSWORD_LENGTH} characters"
        )
    if not MIN_ITERATIONS <= int(iterations) <= MAX_ITERATIONS:
        raise ValueError(
            f"iterations must be between {MIN_ITERATIONS} and {MAX_ITERATIONS}"
        )

    iterations = int(iterations)
    salt = secrets.token_bytes(SALT_BYTES) if salt is None else bytes(salt)
    if not salt:
        raise ValueError("salt must not be empty")

    derived = hashlib.pbkdf2_hmac(
        HASH_NAME, password.encode("utf-8"), salt, iterations, dklen=KEY_BYTES
    )
    return f"{HASH_ALGORITHM}${iterations}${_b64encode(salt)}${_b64encode(derived)}"


def _parse_hash(encoded: str) -> tuple[int, bytes, bytes] | None:
    if not isinstance(encoded, str):
        return None
    parts = encoded.strip().split("$")
    if len(parts) != 4 or parts[0] != HASH_ALGORITHM:
        return None
    try:
        iterations = int(parts[1])
        salt = _b64decode(parts[2])
        derived = _b64decode(parts[3])
    except (TypeError, ValueError, binascii.Error):
        return None
    if not MIN_ITERATIONS <= iterations <= MAX_ITERATIONS:
        return None
    if not salt or not derived:
        return None
    return iterations, salt, derived


def verify_password(password: str, encoded: str) -> bool:
    """Constant-time password verification; malformed hashes return ``False``."""
    if not isinstance(password, str) or not password:
        return False
    parsed = _parse_hash(encoded)
    if parsed is None:
        return False
    iterations, salt, expected = parsed
    if len(expected) != KEY_BYTES:
        return False

    candidate = hashlib.pbkdf2_hmac(
        HASH_NAME, password.encode("utf-8"), salt, iterations, dklen=KEY_BYTES
    )
    return hmac.compare_digest(candidate, expected)


def needs_rehash(encoded: str, *, iterations: int = DEFAULT_ITERATIONS) -> bool:
    """Return ``True`` when a stored hash uses outdated parameters."""
    parsed = _parse_hash(encoded)
    if parsed is None:
        return True
    stored_iterations, salt, derived = parsed
    return (
        stored_iterations != iterations
        or len(salt) != SALT_BYTES
        or len(derived) != KEY_BYTES
    )


# ----------------------------------------------------------------------
# User lookup and authentication
# ----------------------------------------------------------------------
@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    """A cached hash used to equalise timing for unknown usernames."""
    return hash_password(secrets.token_urlsafe(32))


def _matches(expected: str, provided: str) -> bool:
    return hmac.compare_digest(
        expected.encode("utf-8"), (provided or "").encode("utf-8")
    )


def _configured_accounts() -> list[tuple[str, str, str]]:
    settings = get_settings()
    return [
        (settings.admin_username, settings.admin_password_hash, ROLE_ADMIN),
        (settings.viewer_username, settings.viewer_password_hash, ROLE_VIEWER),
    ]


def get_configured_user(username: str) -> AuthenticatedUser | None:
    """Return the configured principal for *username* (no password check)."""
    if not username:
        return None
    for configured_username, password_hash, role in _configured_accounts():
        if not configured_username:
            continue
        if _matches(configured_username, username):
            if not password_hash:
                return None
            return AuthenticatedUser(username=configured_username, role=role)
    return None


def authenticate(username: str, password: str) -> AuthenticatedUser | None:
    """Validate credentials and return the principal, or ``None``.

    Unknown usernames and accounts without a configured hash still perform a
    dummy PBKDF2 computation so response time does not disclose which
    usernames exist.
    """
    user = get_configured_user(username)
    if user is None:
        verify_password(password or "", _dummy_hash())
        return None

    stored_hash = ""
    for configured_username, password_hash, role in _configured_accounts():
        if _matches(configured_username, username) and role == user.role:
            stored_hash = password_hash
            break

    if not verify_password(password or "", stored_hash):
        return None
    return user


def user_for_role(role: str) -> AuthenticatedUser | None:
    """Build a principal for *role* without a password (scheduler/system use)."""
    role = (role or "").upper()
    if role not in ROLES:
        raise ValueError(f"unsupported role: {role!r}")
    settings = get_settings()
    username = (
        settings.admin_username if role == ROLE_ADMIN else settings.viewer_username
    )
    return AuthenticatedUser(username=username or role.lower(), role=role)


def has_role(user: AuthenticatedUser | None, required: str) -> bool:
    """Return whether *user* satisfies *required* (``ADMIN`` implies all)."""
    if user is None:
        return False
    required = (required or "").upper()
    if required not in ROLES:
        raise ValueError(f"unsupported role: {required!r}")
    if user.role == ROLE_ADMIN:
        return True
    return user.role == required

# ----------------------------------------------------------------------
# FastAPI dependencies (session login for pages; HTTP Basic compatibility for APIs)
# ----------------------------------------------------------------------
_basic_auth = HTTPBasic(auto_error=False)


def _authentication_error(detail: str = "Invalid authentication credentials") -> HTTPException:
    return HTTPException(
        status_code=http_status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Basic"},
    )


def get_current_user(
    request: Request,
    credentials: HTTPBasicCredentials | None = Depends(_basic_auth),
) -> AuthenticatedUser:
    """Return the session principal for pages or validate HTTP Basic for APIs."""
    if request.url.path.startswith("/api/"):
        if credentials is not None:
            user = authenticate(credentials.username, credentials.password)
            if user is not None:
                return user
        raise _authentication_error(
            "Authentication required" if credentials is None else "Invalid authentication credentials"
        )

    session = getattr(request, "session", None)
    if session:
        username = session.get("username")
        role = session.get("role")
        user = get_configured_user(username)
        if user is not None and user.role == role:
            return user

    raise HTTPException(
        status_code=http_status.HTTP_303_SEE_OTHER,
        detail="Login required",
        headers={"Location": "/login"},
    )


def require_viewer(
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Allow VIEWER and ADMIN; raise HTTP 403 for any other role."""
    if not has_role(user, ROLE_VIEWER):
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Viewer role required",
        )
    return user


def require_admin(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
) -> AuthenticatedUser:
    """Allow ADMIN only; audit the attempt and raise HTTP 403 for viewers."""
    if not has_role(user, ROLE_ADMIN):
        _audit_denied_admin(user, request)
        raise HTTPException(
            status_code=http_status.HTTP_403_FORBIDDEN,
            detail="Administrator role required",
        )
    return user


def _audit_denied_admin(user: AuthenticatedUser, request: Request) -> None:
    """Record a denied administrative attempt without exposing credentials."""
    route = request.scope.get("route")
    route_path = getattr(route, "path", None) or request.url.path
    attempted_action = f"{request.method} {request.url.path}"
    try:
        from backend.database.sqlite_db import audit_action

        audit_action(
            actor=user.username[:50],
            action="ADMIN_REQUIRED",
            entity_type="HTTP_ROUTE",
            details={
                "attempted_action": attempted_action,
                "method": request.method,
                "path": request.url.path,
                "route": route_path,
                "required_role": ROLE_ADMIN,
                "user_role": user.role,
            },
            outcome="DENIED",
        )
    except Exception:
        log.exception("Could not record denied administrative access")
