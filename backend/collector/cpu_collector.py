"""CPU collector (Person 1).

Metrics:

* ``cpu.instance_usage_pct`` — a chronological list of instance CPU
  percentage samples used by the sustained-high-CPU rule (R1).
* ``cpu.host_utilization_pct`` — host CPU utilization used as supporting
  evidence by R1.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from typing import Any, Mapping

from backend.collector._common import (
    first_value,
    iso_datetime,
    normalize_rows,
    parse_datetime,
    to_float,
    to_int,
)
from backend.config import Settings, get_settings
from backend.database.oracle_connection import OracleUnavailable, run_query
from backend.models import Metric, MetricStatus, utcnow_iso

METRIC_NAME = "cpu.instance_usage_pct"
HOST_METRIC_NAME = "cpu.host_utilization_pct"
ORACLE_PROCESS_METRIC_NAME = "cpu.oracle_process_usage_pct"
_PROCESS_CPU_SNAPSHOT: dict[int, tuple[float, float]] = {}

# ``V$SYSMETRIC_HISTORY`` is empty when queried from a PDB; the container-aware
# view exposes the current container's history both in a PDB and in the CDB
# root.  The legacy view remains the fallback for non-CDB deployments.
# "CPU Usage Per Sec" is measured in centiseconds per second (100 = one fully
# busy CPU).  Dividing by CPU_COUNT converts it to a percentage of the whole
# instance, matching the R1 thresholds.
_CPU_PERCENT = (
    "ROUND({alias}.value / NVL(NULLIF("
    "(SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'cpu_count'), 0), 1), 2)"
)

CPU_CON_HISTORY_SQL = f"""
SELECT {_CPU_PERCENT.format(alias='h')} AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$con_sysmetric_history h
WHERE h.metric_name = 'CPU Usage Per Sec'
  AND h.con_id = SYS_CONTEXT('USERENV', 'CON_ID')
ORDER BY h.begin_time DESC
""".strip()

CPU_HISTORY_SQL = f"""
SELECT {_CPU_PERCENT.format(alias='h')} AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$sysmetric_history h
WHERE h.metric_name = 'CPU Usage Per Sec'
ORDER BY h.begin_time DESC
""".strip()

HOST_CPU_SQL = """
SELECT value AS usage_pct,
       intsize_csec
FROM v$sysmetric
WHERE metric_name = 'Host CPU Utilization (%)'
ORDER BY intsize_csec DESC
FETCH FIRST 1 ROWS ONLY
""".strip()

HOST_CPU_CON_HISTORY_SQL = """
SELECT h.value AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$con_sysmetric_history h
WHERE h.metric_name = 'Host CPU Utilization (%)'
  AND h.con_id = SYS_CONTEXT('USERENV', 'CON_ID')
ORDER BY h.begin_time DESC
FETCH FIRST 1 ROWS ONLY
""".strip()

HOST_CPU_HISTORY_SQL = """
SELECT h.value AS usage_pct,
       TO_CHAR(h.begin_time, 'YYYY-MM-DD"T"HH24:MI:SS') AS sample_time
FROM v$sysmetric_history h
WHERE h.metric_name = 'Host CPU Utilization (%)'
ORDER BY h.begin_time DESC
FETCH FIRST 1 ROWS ONLY
""".strip()

CPU_COUNT_SQL = """
SELECT TO_NUMBER(value) AS cpu_count
FROM v$parameter
WHERE name = 'cpu_count'
""".strip()

OS_CPU_COUNT_SQL = """
SELECT value AS cpu_count
FROM v$osstat
WHERE stat_name = 'NUM_CPUS'
""".strip()

HOST_CPU_OSSTAT_SQL = """
SELECT stat_name, value
FROM v$osstat
WHERE stat_name IN ('BUSY_TIME', 'IDLE_TIME')
""".strip()

_PROCESS_CPU_HISTORY: list[dict[str, Any]] = []
_PROCESS_HISTORY_LIMIT = 12


def _sample(row: Mapping[str, Any]) -> dict[str, Any] | None:
    usage = to_float(first_value(row, "usage_pct", "cpu_pct", "percent"))
    if usage is None:
        raw = to_float(first_value(row, "value", "cpu_usage", "usage"))
        if raw is None:
            return None
        usage = raw / 100.0 if raw > 100.0 else raw

    timestamp = iso_datetime(
        first_value(row, "sample_time", "begin_time", "timestamp", "collected_at")
    )
    return {"value": round(float(usage), 2), "timestamp": timestamp}


def parse_cpu_samples(rows: Any) -> list[dict[str, Any]]:
    """Convert raw CPU rows into ``[{"value": float, "timestamp": str}]``."""
    samples: list[dict[str, Any]] = []
    for row in normalize_rows(rows):
        sample = _sample(row)
        if sample is not None:
            samples.append(sample)

    if samples and all(sample.get("timestamp") for sample in samples):
        parsed = [(parse_datetime(sample["timestamp"]), sample) for sample in samples]
        if all(item[0] is not None for item in parsed):
            parsed.sort(key=lambda item: item[0])
            samples = [sample for _, sample in parsed]

    return samples


def parse_host_cpu(rows: Any) -> float | None:
    """Return the first numeric host CPU utilization percentage."""
    for row in normalize_rows(rows):
        usage = to_float(
            first_value(row, "usage_pct", "host_cpu_pct", "value")
        )
        if usage is not None:
            return round(float(usage), 2)
    return None


def parse_cpu_count(rows: Any) -> int | None:
    """Return the first positive CPU count from parameter or OS stat rows."""
    for row in normalize_rows(rows):
        count = to_int(first_value(row, "cpu_count", "value"))
        if count is not None and count > 0:
            return count
    return None


def parse_os_cpu_snapshot(rows: Any) -> tuple[float, float] | None:
    """Parse a BUSY_TIME/IDLE_TIME snapshot from V$OSSTAT."""
    values: dict[str, float] = {}
    for row in normalize_rows(rows):
        name = str(first_value(row, "stat_name", "name") or "").upper()
        value = to_float(first_value(row, "value", "cumulative_value"))
        if name in {"BUSY_TIME", "IDLE_TIME"} and value is not None:
            values[name] = float(value)
    if "BUSY_TIME" not in values or "IDLE_TIME" not in values:
        return None
    return values["BUSY_TIME"], values["IDLE_TIME"]


def parse_oracle_process_cpu(output: str | list[dict[str, Any]]):
    """Parse PowerShell JSON output or normalized Oracle process rows."""
    if isinstance(output, list):
        samples: list[dict[str, Any]] = []
        for row in output:
            if not isinstance(row, dict):
                continue
            usage = to_float(first_value(row, "value", "usage_pct", "PercentProcessorTime"))
            if usage is None:
                continue
            timestamp = iso_datetime(first_value(row, "begin_time", "sample_time", "timestamp"))
            samples.append({"value": round(float(usage), 2), "timestamp": timestamp})
        return samples

    try:
        payload = json.loads(output)
    except (json.JSONDecodeError, TypeError):
        return None, [], []

    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return None, [], []

    pids: list[int] = []
    names: list[str] = []
    usage_values: list[float] = []
    for row in payload:
        if not isinstance(row, dict):
            continue
        pid = to_int(row.get("pid", row.get("IDProcess", row.get("id_process"))))
        if pid is not None:
            pids.append(pid)
        name = row.get("name", row.get("Name", row.get("process_name")))
        if name:
            names.append(str(name))
        usage = to_float(row.get("usage_pct", row.get("PercentProcessorTime")))
        if usage is not None:
            usage_values.append(max(0.0, min(100.0, float(usage))))

    if not usage_values:
        return None, sorted(set(pids)), sorted(set(names))

    # Sum Oracle process instances, so service threads/kernel workers all count.
    usage = round(sum(usage_values), 2)
    usage = max(0.0, min(100.0, usage))
    return usage, sorted(set(pids)), sorted(set(names))


def collect_oracle_process_cpu() -> tuple[float | None, list[int], list[str], str]:
    """Read Oracle RDBMS process CPU using direct Windows APIs first."""
    direct_usage, direct_pids, direct_names = _oracle_windows_process_cpu()
    if direct_usage is not None:
        return direct_usage, direct_pids, direct_names, "Windows process counters"

    if os.name != "nt":
        return None, [], [], "Windows process counters unavailable on this OS"

    counter_script = r"""
Get-Counter '\Process(oracle*)\% Processor Time' -ErrorAction SilentlyContinue |
    ForEach-Object { $_.CounterSamples } |
    Where-Object { $null -ne $_.InstanceName } |
    ForEach-Object {
        [pscustomobject]@{
            name = [string]$_.InstanceName
            usage_pct = [math]::Round([math]::Max(0.0, [double]$_.CookedValue), 2)
        }
    } | ConvertTo-Json -Compress -Depth 3
"""

    for _ in range(2):
        try:
            completed = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", counter_script],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            if completed.returncode == 0:
                usage, pids, names = parse_oracle_process_cpu(completed.stdout.strip())
                if usage is not None:
                    return usage, pids, names, "Windows process counters"
        except (OSError, subprocess.SubprocessError):
            continue

    process_script = r"""
Get-Process | Where-Object { $_.ProcessName -match '^(oracle|Oracle)' } |
    ForEach-Object {
        [pscustomobject]@{
            pid = [int]$_.Id
            name = [string]$_.ProcessName
            cpu_seconds = [double]$_.CPU
        }
    } | ConvertTo-Json -Compress -Depth 3
"""
    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", process_script],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 0.0, [], ["oracle"], "Oracle process visible but CPU sample timed out"

    if completed.returncode != 0:
        return 0.0, [], ["oracle"], "Oracle process visible but CPU sample failed"

    try:
        payload = json.loads(completed.stdout.strip())
    except json.JSONDecodeError:
        payload = None
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not payload:
        return 0.0, [], ["oracle"], "Oracle process not currently visible"

    now = time.monotonic()
    pids: list[int] = []
    names: list[str] = []
    usage_values: list[float] = []
    for row in payload:
        pid = to_int(row.get("pid"))
        cpu_seconds = to_float(row.get("cpu_seconds"))
        name = row.get("name")
        if pid is not None:
            pids.append(pid)
        if name:
            names.append(str(name))
        if pid is None or cpu_seconds is None:
            continue

        previous = _PROCESS_CPU_SNAPSHOT.get(pid)
        if previous is not None:
            previous_cpu, previous_time = previous
            elapsed = max(0.001, now - previous_time)
            cpu_delta = max(0.0, cpu_seconds - previous_cpu)
            logical_cpus = max(1, os.cpu_count() or 1)
            usage_values.append((cpu_delta / elapsed) * (100.0 / logical_cpus))
        _PROCESS_CPU_SNAPSHOT[pid] = (cpu_seconds, now)

    if not usage_values:
        return 0.0, sorted(set(pids)), sorted(set(names)), "Windows process counters"

    usage = round(max(0.0, min(100.0, sum(usage_values))), 2)
    return usage, sorted(set(pids)), sorted(set(names)), "Windows process counters"


def _oracle_windows_process_cpu() -> tuple[float | None, list[int], list[str]]:
    """Sample Oracle process CPU directly through Windows process APIs."""
    if os.name != "nt":
        return None, [], []

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

    psapi.EnumProcesses.argtypes = [ctypes.POINTER(ctypes.c_uint32), ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    psapi.EnumProcesses.restype = ctypes.c_int
    kernel32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = ctypes.c_int

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]

    psapi.GetProcessImageFileNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint32]
    psapi.GetProcessImageFileNameW.restype = ctypes.c_uint32
    kernel32.GetProcessTimes.argtypes = [ctypes.c_void_p, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
    kernel32.GetProcessTimes.restype = ctypes.c_int

    pid_buffer = (ctypes.c_uint32 * 4096)()
    bytes_needed = ctypes.c_uint32()
    if not psapi.EnumProcesses(pid_buffer, ctypes.sizeof(pid_buffer), ctypes.byref(bytes_needed)):
        return None, [], []

    now = time.monotonic()
    pids: list[int] = []
    names: list[str] = []
    usage_values: list[float] = []
    logical_cpus = max(1, os.cpu_count() or 1)

    for pid in pid_buffer[: bytes_needed.value // ctypes.sizeof(ctypes.c_uint32)]:
        if pid == 0:
            continue
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue
        try:
            image = ctypes.create_unicode_buffer(32768)
            length = psapi.GetProcessImageFileNameW(handle, image, 32768)
            if length == 0:
                continue
            process_name = os.path.basename(image.value).lower()
            if not process_name.startswith("oracle"):
                continue

            creation = FILETIME()
            exit_time = FILETIME()
            kernel = FILETIME()
            user = FILETIME()
            if not kernel32.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel), ctypes.byref(user)):
                continue

            kernel_ticks = (kernel.dwHighDateTime << 32) | kernel.dwLowDateTime
            user_ticks = (user.dwHighDateTime << 32) | user.dwLowDateTime
            cpu_ticks = kernel_ticks + user_ticks

            pids.append(pid)
            names.append("oracle")

            previous = _PROCESS_CPU_SNAPSHOT.get(pid)
            if previous is not None:
                previous_ticks, previous_time = previous
                elapsed = max(0.001, now - previous_time)
                cpu_delta = max(0.0, cpu_ticks - previous_ticks)
                cpu_seconds = cpu_delta / 10_000_000.0
                usage_values.append((cpu_seconds / elapsed) * (100.0 / logical_cpus))
            _PROCESS_CPU_SNAPSHOT[pid] = (cpu_ticks, now)
        finally:
            kernel32.CloseHandle(handle)

    if not pids:
        return None, [], []
    if not usage_values:
        return 0.0, sorted(set(pids)), sorted(set(names))

    usage = round(max(0.0, min(100.0, sum(usage_values))), 2)
    return usage, sorted(set(pids)), sorted(set(names))


class CpuCollector:
    """Collect instance CPU history and supporting host CPU information."""

    name = "cpu"
    metric_name = METRIC_NAME
    metric_names = (METRIC_NAME, HOST_METRIC_NAME, ORACLE_PROCESS_METRIC_NAME)
    required_metrics = metric_names

    def collect(self, settings: Settings | None = None) -> Metric:
        return self._instance_metric(settings)

    def _instance_metric(
        self, settings: Settings | None = None, cpu_count: int | None = None
    ) -> Metric:
        settings = settings or get_settings()
        limit = max(12, settings.cpu_sustained_samples * 4)

        source = "V$CON_SYSMETRIC_HISTORY"
        try:
            rows = run_query(CPU_CON_HISTORY_SQL, fetch_limit=limit, settings=settings)
        except OracleUnavailable:
            rows = []
        if not rows:
            source = "V$SYSMETRIC_HISTORY"
            rows = run_query(CPU_HISTORY_SQL, fetch_limit=limit, settings=settings)

        samples = parse_cpu_samples(rows)
        if not samples:
            metadata: dict[str, Any] = {
                "reason": "No CPU history samples were returned",
                "instance_id": settings.oracle_db_id,
            }
            if cpu_count is not None:
                metadata["cpu_count"] = cpu_count
            return Metric(
                name=METRIC_NAME,
                value=[],
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata=metadata,
            )

        metadata = {
            "samples": samples,
            "sample_count": len(samples),
            "instance_id": settings.oracle_db_id,
            "source": source,
        }
        if cpu_count is not None:
            metadata["cpu_count"] = cpu_count
        return Metric(
            name=METRIC_NAME,
            value=[sample["value"] for sample in samples],
            status=MetricStatus.OK,
            unit="%",
            metadata=metadata,
        )

    def _cpu_count(self, settings: Settings) -> int | None:
        try:
            rows = run_query(CPU_COUNT_SQL, fetch_limit=1, settings=settings)
            count = parse_cpu_count(rows)
            if count is not None:
                return count
        except Exception:
            pass

        try:
            rows = run_query(OS_CPU_COUNT_SQL, fetch_limit=1, settings=settings)
            return parse_cpu_count(rows)
        except Exception:
            return None

    def _host_metric(
        self, settings: Settings, cpu_count: int | None = None
    ) -> Metric:
        metadata: dict[str, Any] = {
            "instance_id": settings.oracle_db_id,
        }
        if cpu_count is not None:
            metadata["cpu_count"] = cpu_count

        query_error: Exception | None = None
        usage: float | None = None
        source = "V$SYSMETRIC"

        try:
            rows = run_query(HOST_CPU_SQL, fetch_limit=1, settings=settings)
            usage = parse_host_cpu(rows)
        except Exception as exc:
            query_error = exc

        if usage is None:
            try:
                rows = run_query(
                    HOST_CPU_CON_HISTORY_SQL,
                    fetch_limit=1,
                    settings=settings,
                )
                usage = parse_host_cpu(rows)
                if usage is not None:
                    source = "V$CON_SYSMETRIC_HISTORY"
            except Exception as exc:
                if query_error is None:
                    query_error = exc

        if usage is None:
            try:
                rows = run_query(
                    HOST_CPU_HISTORY_SQL,
                    fetch_limit=1,
                    settings=settings,
                )
                usage = parse_host_cpu(rows)
                if usage is not None:
                    source = "V$SYSMETRIC_HISTORY"
            except Exception as exc:
                if query_error is None:
                    query_error = exc

        if usage is None:
            try:
                first_rows = run_query(
                    HOST_CPU_OSSTAT_SQL,
                    fetch_limit=10,
                    settings=settings,
                )
                first = parse_os_cpu_snapshot(first_rows)
                if first is not None:
                    time.sleep(1)
                    second_rows = run_query(
                        HOST_CPU_OSSTAT_SQL,
                        fetch_limit=10,
                        settings=settings,
                    )
                    second = parse_os_cpu_snapshot(second_rows)
                    if second is not None:
                        busy_delta = second[0] - first[0]
                        idle_delta = second[1] - first[1]
                        total_delta = busy_delta + idle_delta
                        if total_delta > 0:
                            usage = round((busy_delta / total_delta) * 100.0, 2)
                            usage = max(0.0, min(100.0, usage))
                            source = "V$OSSTAT"
            except Exception as exc:
                if query_error is None:
                    query_error = exc

        oracle_home = getattr(settings, "oracle_home", "")
        if usage is None and oracle_home and settings.oracle_db_id:
            try:
                cmd = [
                    "sqlplus",
                    "-S",
                    f"{settings.oracle_db_id}/@{oracle_home}",
                    "SELECT value FROM v$parameter WHERE name='cpu_count';",
                ]
                output = subprocess.check_output(cmd, stderr=subprocess.DEVNULL)
                cpu_count = int(output.decode().strip())
                if cpu_count > 0:
                    cmd = [
                        "sqlplus",
                        "-S",
                        f"{settings.oracle_db_id}/@{oracle_home}",
                        "SELECT ROUND(100 * (VALUE - IDLE_TIME) / VALUE, 2) "
                        "FROM v$sys_time_model WHERE stat_name='DB CPU';",
                    ]
                    output = subprocess.check_output(cmd, stderr=subprocess.DEVNULL)
                    usage = float(output.decode().strip())
                    if 0 <= usage <= 100:
                        source = "V$SYS_TIME_MODEL"
            except Exception as exc:
                if query_error is None:
                    query_error = exc

        metadata["source"] = source
        if usage is None:
            if query_error is not None:
                return Metric(
                    name=HOST_METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{query_error.__class__.__name__}: {query_error}",
                    unit="%",
                    metadata={
                        **metadata,
                        "reason": "Host CPU queries failed",
                    },
                )
            return Metric(
                name=HOST_METRIC_NAME,
                value=None,
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata={
                    **metadata,
                    "reason": "No host CPU utilization sample was returned",
                },
            )

        return Metric(
            name=HOST_METRIC_NAME,
            value=usage,
            status=MetricStatus.OK,
            unit="%",
            metadata=metadata,
        )

    def _process_metric(self, settings: Settings) -> Metric:
        usage, pids, names, detail = collect_oracle_process_cpu()
        timestamp = utcnow_iso()

        if usage is not None:
            _PROCESS_CPU_HISTORY.append({"value": usage, "timestamp": timestamp})
            del _PROCESS_CPU_HISTORY[:-_PROCESS_HISTORY_LIMIT]

        if usage is None:
            metadata = {
                "instance_id": settings.oracle_db_id,
                "source": "Windows process counters",
                "reason": detail,
            }
            if pids:
                metadata["process_pids"] = pids
            if names:
                metadata["process_names"] = names
            return Metric(
                name=ORACLE_PROCESS_METRIC_NAME,
                value=None,
                status=MetricStatus.UNAVAILABLE,
                unit="%",
                metadata=metadata,
            )

        samples = list(_PROCESS_CPU_HISTORY)
        return Metric(
            name=ORACLE_PROCESS_METRIC_NAME,
            value=[sample["value"] for sample in samples],
            status=MetricStatus.OK,
            unit="%",
            metadata={
                "instance_id": settings.oracle_db_id,
                "source": "Windows process counters",
                "process_pids": pids,
                "process_names": names,
                "samples": samples,
                "sample_count": len(samples),
                "latest_sample_pct": usage,
            },
        )

    def collect_metrics(
        self, settings: Settings | None = None
    ) -> list[Metric]:
        settings = settings or get_settings()
        cpu_count = self._cpu_count(settings)
        metrics: list[Metric] = []

        try:
            metrics.append(self._instance_metric(settings, cpu_count))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "V$CON_SYSMETRIC_HISTORY",
                    },
                )
            )

        try:
            metrics.append(self._host_metric(settings, cpu_count))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=HOST_METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "V$SYSMETRIC",
                    },
                )
            )

        try:
            metrics.append(self._process_metric(settings))
        except Exception as exc:
            metrics.append(
                Metric(
                    name=ORACLE_PROCESS_METRIC_NAME,
                    value=None,
                    status=MetricStatus.FAILED,
                    error=f"{exc.__class__.__name__}: {exc}",
                    metadata={
                        "instance_id": settings.oracle_db_id,
                        "source": "Windows process counters",
                    },
                )
            )

        return metrics
