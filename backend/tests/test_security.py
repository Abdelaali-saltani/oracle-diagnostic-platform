"""Password hashing and authentication tests (Stage 4)."""

from __future__ import annotations

import pytest

from backend import security
from backend.security import (
    ROLE_ADMIN,
    ROLE_VIEWER,
    AuthenticatedUser,
    authenticate,
    get_configured_user,
    has_role,
    hash_password,
    needs_rehash,
    user_for_role,
    verify_password,
)

FAST_ITERATIONS = 2_000
PASSWORD = "correct-horse-battery"


@pytest.fixture
def configured_accounts(monkeypatch):
    admin_hash = hash_password("admin-secret", iterations=FAST_ITERATIONS)
    viewer_hash = hash_password("viewer-secret", iterations=FAST_ITERATIONS)
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", admin_hash)
    monkeypatch.setenv("VIEWER_USERNAME", "viewer")
    monkeypatch.setenv("VIEWER_PASSWORD_HASH", viewer_hash)
    return admin_hash, viewer_hash


# ----------------------------------------------------------------------
# Hashing
# ----------------------------------------------------------------------
def test_hash_format_and_roundtrip():
    encoded = hash_password(PASSWORD, iterations=FAST_ITERATIONS)
    parts = encoded.split("$")

    assert parts[0] == "pbkdf2_sha256"
    assert parts[1] == str(FAST_ITERATIONS)
    assert len(parts) == 4
    assert verify_password(PASSWORD, encoded) is True
    assert verify_password(PASSWORD + "x", encoded) is False
    assert verify_password("", encoded) is False


def test_hashes_use_unique_salts():
    first = hash_password(PASSWORD, iterations=FAST_ITERATIONS)
    second = hash_password(PASSWORD, iterations=FAST_ITERATIONS)
    assert first != second
    assert verify_password(PASSWORD, first)
    assert verify_password(PASSWORD, second)


def test_unicode_password_roundtrip():
    password = "p@ssw\u00f6rd-\u00e9\u00e8-\u4f60\u597d"
    encoded = hash_password(password, iterations=FAST_ITERATIONS)
    assert verify_password(password, encoded) is True
    assert verify_password(password[:-1], encoded) is False


def test_short_password_is_rejected():
    with pytest.raises(ValueError):
        hash_password("short", iterations=FAST_ITERATIONS)
    with pytest.raises(TypeError):
        hash_password(None, iterations=FAST_ITERATIONS)  # type: ignore[arg-type]


@pytest.mark.parametrize("iterations", [0, 10, 10_000_001])
def test_invalid_iteration_counts_are_rejected(iterations):
    with pytest.raises(ValueError):
        hash_password(PASSWORD, iterations=iterations)


@pytest.mark.parametrize(
    "encoded",
    [
        "",
        "plaintext",
        "pbkdf2_sha256$2000$not-base64!$not-base64!",
        "pbkdf2_sha256$not-a-number$c2FsdA$aGFzaA",
        "pbkdf2_sha256$2000$c2FsdA",
        "md5$2000$c2FsdA$aGFzaA",
        "pbkdf2_sha256$99999999999$c2FsdA$aGFzaA",
        "pbkdf2_sha256$2000$$",
    ],
)
def test_malformed_hashes_are_rejected_safely(encoded):
    assert verify_password(PASSWORD, encoded) is False


def test_tampered_hash_fails():
    encoded = hash_password(PASSWORD, iterations=FAST_ITERATIONS)
    algorithm, iterations, salt, derived = encoded.split("$")
    index = len(derived) // 2
    replacement = "A" if derived[index] != "A" else "B"
    tampered_derived = derived[:index] + replacement + derived[index + 1 :]
    tampered = "$".join([algorithm, iterations, salt, tampered_derived])
    assert verify_password(PASSWORD, tampered) is False


def test_needs_rehash():
    current = hash_password(PASSWORD, iterations=FAST_ITERATIONS)
    stronger_default = hash_password(PASSWORD, iterations=FAST_ITERATIONS + 1)

    assert needs_rehash(current, iterations=FAST_ITERATIONS) is False
    assert needs_rehash(current, iterations=FAST_ITERATIONS + 1) is True
    assert needs_rehash(stronger_default, iterations=FAST_ITERATIONS) is True
    assert needs_rehash("garbage") is True


# ----------------------------------------------------------------------
# Authentication
# ----------------------------------------------------------------------
def test_authenticate_admin(configured_accounts):
    user = authenticate("admin", "admin-secret")
    assert user is not None
    assert user.username == "admin"
    assert user.role == ROLE_ADMIN
    assert user.is_admin is True
    assert user.is_viewer is False


def test_authenticate_viewer(configured_accounts):
    user = authenticate("viewer", "viewer-secret")
    assert user is not None
    assert user.role == ROLE_VIEWER
    assert user.is_admin is False
    assert user.is_viewer is True


def test_authenticate_rejects_wrong_password(configured_accounts):
    assert authenticate("admin", "wrong-password") is None
    assert authenticate("viewer", "admin-secret") is None


def test_authenticate_rejects_unknown_user(configured_accounts, monkeypatch):
    monkeypatch.setattr(
        security,
        "_dummy_hash",
        lambda: hash_password("dummy-password", iterations=FAST_ITERATIONS),
    )
    assert authenticate("nobody", "whatever") is None
    assert authenticate("", "whatever") is None


def test_account_without_hash_cannot_log_in(monkeypatch):
    monkeypatch.setenv("ADMIN_USERNAME", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD_HASH", "")
    monkeypatch.setattr(
        security,
        "_dummy_hash",
        lambda: hash_password("dummy-password", iterations=FAST_ITERATIONS),
    )
    assert get_configured_user("admin") is None
    assert authenticate("admin", "anything") is None


def test_get_configured_user(configured_accounts):
    admin = get_configured_user("admin")
    viewer = get_configured_user("viewer")
    assert admin is not None and admin.role == ROLE_ADMIN
    assert viewer is not None and viewer.role == ROLE_VIEWER
    assert get_configured_user("unknown") is None


def test_authenticated_user_validates_role():
    assert AuthenticatedUser("admin", ROLE_ADMIN).role == ROLE_ADMIN
    with pytest.raises(ValueError):
        AuthenticatedUser("admin", "SUPERUSER")


def test_has_role():
    admin = AuthenticatedUser("admin", ROLE_ADMIN)
    viewer = AuthenticatedUser("viewer", ROLE_VIEWER)

    assert has_role(admin, ROLE_ADMIN) is True
    assert has_role(admin, ROLE_VIEWER) is True
    assert has_role(viewer, ROLE_VIEWER) is True
    assert has_role(viewer, ROLE_ADMIN) is False
    assert has_role(None, ROLE_VIEWER) is False
    with pytest.raises(ValueError):
        has_role(admin, "OWNER")


def test_user_for_role(configured_accounts):
    assert user_for_role(ROLE_ADMIN).role == ROLE_ADMIN
    assert user_for_role("viewer").role == ROLE_VIEWER
    with pytest.raises(ValueError):
        user_for_role("guest")
