"""Compatibility shim for the shared application settings.

Historically Person 3 kept its own settings module.  The project now has a
single configuration source in :mod:`backend.config`; this module simply
re-exports it so older imports keep working and no duplicate configuration can
drift apart.
"""

from __future__ import annotations

from backend.config import REPO_ROOT, Settings, get_settings

__all__ = ["REPO_ROOT", "Settings", "get_settings"]
