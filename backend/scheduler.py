"""Non-blocking monitoring scheduler (Person 3).

A dedicated daemon thread runs the monitoring pipeline at the configured
interval.  A non-blocking :class:`threading.Lock` guarantees that cycles never
overlap; an overlapping trigger is recorded as ``SKIPPED_OVERLAP`` in
``collection_runs`` and the loop continues.

Every cycle is recorded as ``SUCCESS``, ``PARTIAL``, ``FAILED`` or
``SKIPPED_OVERLAP``.  Pipeline, database and upstream failures are caught so a
bad cycle never stops future cycles.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from typing import Any

from backend.database.sqlite_db import fetch_one, get_connection
from backend.incidents.incident_manager import IncidentManager
from backend.settings import get_settings
from backend.time_utils import utcnow_iso

log = logging.getLogger(__name__)

CYCLE_STATUSES = ("SUCCESS", "PARTIAL", "FAILED", "SKIPPED_OVERLAP")


def _get(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _default_run_cycle() -> Any:
    from backend import pipeline

    return pipeline.run_cycle()


def _normalize_result(raw: Any) -> dict[str, Any]:
    if raw is None:
        raise ValueError("monitoring pipeline returned no result")

    status = str(_get(raw, "status", "") or "").upper()
    if status not in CYCLE_STATUSES or status == "SKIPPED_OVERLAP":
        raise ValueError(f"unsupported monitoring status: {status!r}")

    findings = _get(raw, "findings", None)
    if findings is None:
        findings = _get(raw, "results", []) or []
    findings = list(findings)

    evaluated = (
        _get(raw, "evaluated_incident_types", None)
        or _get(raw, "evaluated_types", None)
        or []
    )
    evaluated = [str(item).upper() for item in evaluated]

    def _int(name: str) -> int:
        try:
            return max(0, int(_get(raw, name, 0) or 0))
        except (TypeError, ValueError):
            return 0

    return {
        "status": status,
        "cycle_id": str(_get(raw, "cycle_id", None) or uuid.uuid4().hex[:12]),
        "findings": findings,
        "evaluated_incident_types": evaluated,
        "error_message": _get(raw, "error_message", None),
        "oracle_ok": bool(_get(raw, "oracle_ok", False)),
        "metrics_ok": _int("metrics_ok"),
        "metrics_failed": _int("metrics_failed"),
    }


class MonitoringScheduler:
    """Run one pipeline cycle at a time, on a fixed interval."""

    def __init__(
        self,
        run_cycle: Callable[[], Any] | None = None,
        interval_s: int | None = None,
        *,
        enabled: bool | None = None,
        incident_manager: IncidentManager | None = None,
    ) -> None:
        settings = get_settings()
        self._run_cycle = run_cycle or _default_run_cycle
        self.interval_s = int(
            interval_s if interval_s is not None else settings.monitor_interval_s
        )
        if self.interval_s < 1:
            raise ValueError("interval_s must be >= 1")
        self.enabled = (
            bool(enabled) if enabled is not None else settings.monitoring_enabled
        )
        self._incident_manager = incident_manager or IncidentManager()

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

        self.last_cycle_id: str | None = None
        self.last_started_at: str | None = None
        self.last_finished_at: str | None = None
        self.last_status: str | None = None
        self.last_error: str | None = None
        self.last_result: dict[str, Any] | None = None
        self.last_skipped = 0
        self._last_oracle_ok = False

    # ------------------------------------------------------------------
    # Thread lifecycle
    # ------------------------------------------------------------------
    def start(self) -> bool:
        """Start the daemon loop; returns ``False`` when disabled/already up."""
        if not self.enabled:
            log.info("Monitoring scheduler is disabled")
            return False
        if self._thread is not None and self._thread.is_alive():
            return False

        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="monitoring-scheduler", daemon=True
        )
        self._thread.start()
        log.info("Monitoring scheduler started (interval=%ss)", self.interval_s)
        return True

    def stop(self, timeout: float = 15.0) -> bool:
        """Signal shutdown and wait for the current cycle to finish."""
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        joined = thread is None or not thread.is_alive()
        if joined:
            self._thread = None
        log.info("Monitoring scheduler stopped" if joined else "Scheduler stop timed out")
        return joined

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.trigger()
            if self._stop.wait(self.interval_s):
                break

    # ------------------------------------------------------------------
    # Cycle execution
    # ------------------------------------------------------------------
    def trigger(self) -> bool:
        """Run one cycle unless one is already running.

        Returns ``True`` when this call executed a cycle (even a failed one)
        and ``False`` when the overlap guard skipped it.
        """
        if not self._lock.acquire(blocking=False):
            self.last_skipped += 1
            self._record_skipped_overlap()
            log.warning("Monitoring cycle skipped: previous cycle still running")
            return False

        try:
            self._execute_cycle()
        except Exception:  # pragma: no cover - _execute_cycle is defensive
            log.exception("Unexpected scheduler error")
        finally:
            self._lock.release()
        return True

    def _execute_cycle(self) -> None:
        cycle_id = uuid.uuid4().hex[:12]
        started_at = utcnow_iso()
        started = time.perf_counter()

        status = "FAILED"
        findings: list[Any] = []
        evaluated: list[str] = []
        error_message: str | None = None
        oracle_ok = False
        metrics_ok = 0
        metrics_failed = 0

        try:
            raw = self._run_cycle()
            cycle = _normalize_result(raw)
            cycle_id = cycle["cycle_id"]
            status = cycle["status"]
            findings = cycle["findings"]
            evaluated = cycle["evaluated_incident_types"]
            error_message = cycle["error_message"]
            oracle_ok = cycle["oracle_ok"]
            metrics_ok = cycle["metrics_ok"]
            metrics_failed = cycle["metrics_failed"]

            if status in {"SUCCESS", "PARTIAL"}:
                self._incident_manager.evaluate_cycle(
                    findings,
                    evaluated_incident_types=evaluated,
                    actor="scheduler",
                )
            else:
                log.warning(
                    "Cycle %s failed; incident auto-clear skipped: %s",
                    cycle_id,
                    error_message,
                )
        except Exception as exc:
            status = "FAILED"
            error_message = f"{exc.__class__.__name__}: {exc}"
            log.exception("Monitoring cycle failed")

        finished_at = utcnow_iso()
        duration_ms = max(0, int((time.perf_counter() - started) * 1000))

        if error_message:
            error_message = str(error_message)[:500]

        self._record_run(
            cycle_id=cycle_id,
            started_at=started_at,
            finished_at=finished_at,
            status=status,
            duration_ms=duration_ms,
            findings_count=len(findings),
            error_message=error_message,
            oracle_ok=oracle_ok,
            metrics_ok=metrics_ok,
            metrics_failed=metrics_failed,
        )

        self.last_cycle_id = cycle_id
        self.last_started_at = started_at
        self.last_finished_at = finished_at
        self.last_status = status
        self.last_error = error_message
        self.last_result = {
            "cycle_id": cycle_id,
            "status": status,
            "started_at": started_at,
            "finished_at": finished_at,
            "duration_ms": duration_ms,
            "findings_count": len(findings),
            "error_message": error_message,
        }
        self._last_oracle_ok = oracle_ok

        log.info(
            "Cycle %s %s in %d ms (%d finding(s))",
            cycle_id,
            status,
            duration_ms,
            len(findings),
        )

    def _record_skipped_overlap(self) -> None:
        now = utcnow_iso()
        cycle_id = uuid.uuid4().hex[:12]
        message = "Previous monitoring cycle still running"
        self._record_run(
            cycle_id=cycle_id,
            started_at=now,
            finished_at=now,
            status="SKIPPED_OVERLAP",
            duration_ms=0,
            findings_count=0,
            error_message=message,
            oracle_ok=self._last_oracle_ok,
            metrics_ok=0,
            metrics_failed=0,
        )
        self.last_cycle_id = cycle_id
        self.last_started_at = now
        self.last_finished_at = now
        self.last_status = "SKIPPED_OVERLAP"
        self.last_error = message
        self.last_result = {
            "cycle_id": cycle_id,
            "status": "SKIPPED_OVERLAP",
            "started_at": now,
            "finished_at": now,
            "duration_ms": 0,
            "findings_count": 0,
            "error_message": message,
        }

    @staticmethod
    def _record_run(
        *,
        cycle_id: str,
        started_at: str,
        finished_at: str,
        status: str,
        duration_ms: int,
        findings_count: int,
        error_message: str | None,
        oracle_ok: bool,
        metrics_ok: int,
        metrics_failed: int,
    ) -> None:
        try:
            with get_connection() as conn:
                conn.execute(
                    "INSERT INTO collection_runs("
                    "cycle_id, started_at, finished_at, status, duration_ms, "
                    "findings_count, error_message, oracle_ok, metrics_ok, "
                    "metrics_failed) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        cycle_id,
                        started_at,
                        finished_at,
                        status,
                        int(duration_ms),
                        int(findings_count),
                        error_message,
                        1 if oracle_ok else 0,
                        int(metrics_ok),
                        int(metrics_failed),
                    ),
                )
        except Exception:  # pragma: no cover - never kill the loop over audit I/O
            log.exception("Could not record the monitoring cycle")

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------
    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "thread_alive": self.is_running,
            "cycle_in_progress": self._lock.locked(),
            "interval_s": self.interval_s,
            "last_cycle_id": self.last_cycle_id,
            "last_started_at": self.last_started_at,
            "last_finished_at": self.last_finished_at,
            "last_status": self.last_status,
            "last_error": self.last_error,
            "skipped_count": self.last_skipped,
        }

    @staticmethod
    def last_run() -> dict[str, Any] | None:
        try:
            return fetch_one(
                "SELECT * FROM collection_runs ORDER BY id DESC LIMIT 1"
            )
        except Exception:  # pragma: no cover - database may not exist yet
            return None


def get_scheduler() -> MonitoringScheduler:
    """Build a default scheduler bound to the real pipeline."""
    return MonitoringScheduler()
