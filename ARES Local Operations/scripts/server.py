#!/usr/bin/env python3
"""ARES Local Operations OS.

A loopback-only workstation command center. It serves the local UI and exposes
read-only system telemetry plus a small set of explicitly allowlisted local
operations. There is no remote bind mode and there is no arbitrary shell API.

Standard-library only.
"""

from __future__ import annotations

import argparse
import csv
import errno
import io
import json
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
import zipfile
from collections import deque
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
import urllib.error
import urllib.request
from urllib.parse import parse_qs, quote, urlparse
from xml.etree import ElementTree

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
DATA_DIR = ROOT / "data"
CONFIG_DIR = ROOT / "config"
BACKUP_DIR = ROOT / "backups"
STATE_FILE = DATA_DIR / "state.json"
EVENT_FILE = DATA_DIR / "events.jsonl"
ACTIONS_FILE = CONFIG_DIR / "actions.json"
PROCESS_STARTED = time.monotonic()
BIND_HOST = "127.0.0.1"
MAX_BODY = 1_000_000
SESSION_TOKEN = secrets.token_urlsafe(32)
STATE_LOCK = threading.RLock()
EVENT_LOCK = threading.Lock()
TELEMETRY_CACHE_SECONDS = 5.0
GIT_STATUS_CACHE_SECONDS = 15.0
GIT_STATUS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
GIT_STATUS_CACHE_LOCK = threading.Lock()
TELEMETRY_FILE = DATA_DIR / "telemetry.jsonl"
TELEMETRY_SAMPLE_SECONDS = 30.0
TELEMETRY_MAX_SAMPLES = 2880  # ~24h at the sample cadence above
TELEMETRY_LOCK = threading.Lock()
STORAGE_DEEP_CACHE_SECONDS = 60.0
STORAGE_DEEP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
STORAGE_DEEP_CACHE_LOCK = threading.Lock()
STALE_DOWNLOAD_DAYS = 30
DEEP_SCAN_MAX_FILES = 8000
TREEMAP_CHILD_SCAN_MAX_FILES = 6000
TREEMAP_MAX_CHILDREN = 60
TREEMAP_MAX_DIRECT_ENTRIES = 2000
TREEMAP_CACHE_SECONDS = 30.0
TREEMAP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
TREEMAP_CACHE_LOCK = threading.Lock()
WEATHER_CACHE_SECONDS = 1800.0
WEATHER_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
WEATHER_CACHE_LOCK = threading.Lock()
FEEDS_CACHE_SECONDS = 1200.0
FEEDS_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
FEEDS_CACHE_LOCK = threading.Lock()
FEEDS_MAX_COUNT = 8
FEEDS_MAX_ITEMS_PER_FEED = 8
OUTBOUND_TIMEOUT_SECONDS = 6
OUTBOUND_USER_AGENT = "ARES-Local-Operations-OS/1.0 (local workstation dashboard; no telemetry)"

for directory in (DATA_DIR, CONFIG_DIR, BACKUP_DIR):
    directory.mkdir(parents=True, exist_ok=True)


def atomic_write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


def load_state() -> dict[str, Any]:
    default = {
        "projects": [],
        "profile": {"callsign": "OPERATOR"},
        "weather": {"enabled": False, "location_name": None, "lat": None, "lon": None},
        "feeds": [],
    }
    with STATE_LOCK:
        if not STATE_FILE.exists():
            atomic_write_json(STATE_FILE, default)
            return default
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return default
            data.setdefault("projects", [])
            data.setdefault("profile", {"callsign": "OPERATOR"})
            data.setdefault("weather", {"enabled": False, "location_name": None, "lat": None, "lon": None})
            data.setdefault("feeds", [])
            return data
        except (OSError, json.JSONDecodeError):
            return default


def save_state(state: dict[str, Any]) -> None:
    with STATE_LOCK:
        atomic_write_json(STATE_FILE, state)


def log_event(kind: str, message: str, details: dict[str, Any] | None = None) -> None:
    record = {
        "time": time.time(),
        "kind": kind,
        "message": message,
        "details": details or {},
    }
    line = json.dumps(record, separators=(",", ":"))
    with EVENT_LOCK:
        try:
            with EVENT_FILE.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass


def recent_events(limit: int = 100) -> list[dict[str, Any]]:
    if not EVENT_FILE.exists():
        return []
    try:
        with EVENT_FILE.open("r", encoding="utf-8") as fh:
            lines = deque(fh, maxlen=max(1, min(limit, 500)))
        out: list[dict[str, Any]] = []
        for line in reversed(lines):
            try:
                item = json.loads(line)
                if isinstance(item, dict):
                    out.append(item)
            except json.JSONDecodeError:
                continue
        return out
    except OSError:
        return []


class SystemSampler:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_cpu: tuple[int, int] | None = None
        self._last_network: tuple[float, int, int] | None = None
        self._network_rate_cache: tuple[float, float, int, int] | None = None
        self._process_count_cache: tuple[float, int | None] | None = None

    @staticmethod
    def _read_cpu_times() -> tuple[int, int] | None:
        if Path("/proc/stat").exists():
            try:
                first = Path("/proc/stat").read_text(encoding="utf-8").splitlines()[0]
                fields = [int(value) for value in first.split()[1:]]
                idle = fields[3] + (fields[4] if len(fields) > 4 else 0)
                return sum(fields), idle
            except (OSError, ValueError, IndexError):
                return None
        if platform.system() == "Windows":
            try:
                import ctypes

                class FILETIME(ctypes.Structure):
                    _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

                idle_time = FILETIME()
                kernel_time = FILETIME()
                user_time = FILETIME()
                if not ctypes.windll.kernel32.GetSystemTimes(
                    ctypes.byref(idle_time), ctypes.byref(kernel_time), ctypes.byref(user_time)
                ):
                    return None

                def as_int(value: FILETIME) -> int:
                    return (int(value.high) << 32) | int(value.low)

                idle = as_int(idle_time)
                total = as_int(kernel_time) + as_int(user_time)
                return total, idle
            except (AttributeError, OSError):
                return None
        return None

    def cpu_percent(self) -> float:
        sample = self._read_cpu_times()
        if sample is None:
            try:
                load = os.getloadavg()[0]
                cores = max(1, os.cpu_count() or 1)
                return max(0.0, min(100.0, load / cores * 100.0))
            except (AttributeError, OSError):
                return 0.0
        with self._lock:
            previous = self._last_cpu
            self._last_cpu = sample
        if previous is None:
            return 0.0
        total_delta = sample[0] - previous[0]
        idle_delta = sample[1] - previous[1]
        if total_delta <= 0:
            return 0.0
        return max(0.0, min(100.0, (1.0 - idle_delta / total_delta) * 100.0))

    @staticmethod
    def memory() -> tuple[float, int, int]:
        if Path("/proc/meminfo").exists():
            try:
                values: dict[str, int] = {}
                for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
                    key, raw = line.split(":", 1)
                    values[key] = int(raw.strip().split()[0]) * 1024
                total = values.get("MemTotal", 0)
                available = values.get("MemAvailable", values.get("MemFree", 0))
                used = max(0, total - available)
                return (used / total * 100.0 if total else 0.0), total, used
            except (OSError, ValueError):
                pass
        if platform.system() == "Windows":
            try:
                import ctypes

                class MEMORYSTATUSEX(ctypes.Structure):
                    _fields_ = [
                        ("length", ctypes.c_ulong),
                        ("memory_load", ctypes.c_ulong),
                        ("total_phys", ctypes.c_ulonglong),
                        ("avail_phys", ctypes.c_ulonglong),
                        ("total_page_file", ctypes.c_ulonglong),
                        ("avail_page_file", ctypes.c_ulonglong),
                        ("total_virtual", ctypes.c_ulonglong),
                        ("avail_virtual", ctypes.c_ulonglong),
                        ("avail_extended_virtual", ctypes.c_ulonglong),
                    ]

                status = MEMORYSTATUSEX()
                status.length = ctypes.sizeof(MEMORYSTATUSEX)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                    total = int(status.total_phys)
                    used = max(0, total - int(status.avail_phys))
                    return float(status.memory_load), total, used
            except (AttributeError, OSError):
                pass
        if platform.system() == "Darwin":
            try:
                total = int(subprocess.check_output(
                    ["sysctl", "-n", "hw.memsize"], text=True, timeout=1
                ).strip())
                output = subprocess.check_output(["vm_stat"], text=True, timeout=1)
                page_size = 4096
                values: dict[str, int] = {}
                for line in output.splitlines():
                    if "page size of" in line:
                        page_size = int(line.split("page size of", 1)[1].split("bytes", 1)[0].strip())
                    elif ":" in line:
                        key, raw = line.split(":", 1)
                        values[key.strip()] = int(raw.strip().rstrip("."))
                available_pages = sum(values.get(key, 0) for key in (
                    "Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"
                ))
                available = available_pages * page_size
                used = max(0, total - available)
                return (used / total * 100.0 if total else 0.0), total, used
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        return 0.0, 0, 0

    @staticmethod
    def _network_totals() -> tuple[int, int]:
        rx_total = 0
        tx_total = 0
        if Path("/proc/net/dev").exists():
            try:
                for line in Path("/proc/net/dev").read_text(encoding="utf-8").splitlines()[2:]:
                    interface, raw = line.split(":", 1)
                    if interface.strip() == "lo":
                        continue
                    fields = raw.split()
                    rx_total += int(fields[0])
                    tx_total += int(fields[8])
                return rx_total, tx_total
            except (OSError, ValueError, IndexError):
                pass
        if platform.system() == "Windows":
            try:
                output = subprocess.check_output(
                    ["netstat", "-e"], text=True, timeout=1, errors="ignore"
                )
                for line in output.splitlines():
                    fields = line.split()
                    if fields and fields[0].lower() == "bytes" and len(fields) >= 3:
                        return int(fields[1]), int(fields[2])
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        if platform.system() == "Darwin":
            try:
                output = subprocess.check_output(
                    ["netstat", "-ibn"], text=True, timeout=1, errors="ignore"
                )
                lines = output.splitlines()
                header = next((line.split() for line in lines if "Ibytes" in line and "Obytes" in line), [])
                ibytes = header.index("Ibytes")
                obytes = header.index("Obytes")
                seen: set[str] = set()
                for line in lines:
                    fields = line.split()
                    if len(fields) <= max(ibytes, obytes) or len(fields) < 3:
                        continue
                    name = fields[0]
                    if name == "lo0" or name in seen or not fields[2].startswith("<Link#"):
                        continue
                    seen.add(name)
                    rx_total += int(fields[ibytes])
                    tx_total += int(fields[obytes])
            except (OSError, ValueError, StopIteration, subprocess.SubprocessError):
                pass
        return rx_total, tx_total

    def network_rate(self) -> tuple[float, int, int]:
        now = time.monotonic()
        with self._lock:
            cached = self._network_rate_cache
        if cached is not None and now - cached[0] < TELEMETRY_CACHE_SECONDS:
            return cached[1], cached[2], cached[3]
        rx_total, tx_total = self._network_totals()
        with self._lock:
            previous = self._last_network
            self._last_network = (now, rx_total, tx_total)
        if previous is None:
            mbps = 0.0
        else:
            elapsed = max(0.001, now - previous[0])
            bytes_per_second = max(0.0, (rx_total - previous[1] + tx_total - previous[2]) / elapsed)
            mbps = bytes_per_second * 8.0 / 1_000_000.0
        with self._lock:
            self._network_rate_cache = (now, mbps, rx_total, tx_total)
        return mbps, rx_total, tx_total

    @staticmethod
    def uptime_seconds() -> float:
        try:
            return float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
        except (OSError, ValueError, IndexError):
            pass
        if platform.system() == "Windows":
            try:
                import ctypes
                return float(ctypes.windll.kernel32.GetTickCount64()) / 1000.0
            except (AttributeError, OSError):
                pass
        if platform.system() == "Darwin":
            try:
                output = subprocess.check_output(["sysctl", "-n", "kern.boottime"], text=True, timeout=1)
                boot_epoch = float(output.split("sec =", 1)[1].split(",", 1)[0].strip())
                return max(0.0, time.time() - boot_epoch)
            except (OSError, ValueError, IndexError, subprocess.SubprocessError):
                pass
        return time.monotonic() - PROCESS_STARTED

    @staticmethod
    def temperature_c() -> float | None:
        readings: list[float] = []
        thermal_root = Path("/sys/class/thermal")
        try:
            for path in thermal_root.glob("thermal_zone*/temp"):
                raw = float(path.read_text(encoding="utf-8").strip())
                value = raw / 1000.0 if raw > 200 else raw
                if 0 < value < 140:
                    readings.append(value)
        except (OSError, ValueError):
            pass
        if not readings:
            return None
        return round(max(readings), 1)

    def process_count(self) -> int | None:
        if Path("/proc").exists():
            try:
                return sum(1 for path in Path("/proc").iterdir() if path.name.isdigit())
            except OSError:
                pass
        now = time.monotonic()
        with self._lock:
            cached = self._process_count_cache
        if cached is not None and now - cached[0] < TELEMETRY_CACHE_SECONDS:
            return cached[1]
        command = ["tasklist", "/FO", "CSV", "/NH"] if platform.system() == "Windows" else ["ps", "-ax", "-o", "pid="]
        try:
            output = subprocess.check_output(command, text=True, timeout=2, errors="ignore")
            count = sum(1 for line in output.splitlines() if line.strip())
        except (OSError, subprocess.SubprocessError):
            count = None
        with self._lock:
            self._process_count_cache = (now, count)
        return count

    def snapshot(self) -> dict[str, Any]:
        memory_percent, memory_total, memory_used = self.memory()
        disk = shutil.disk_usage(ROOT)
        network_mbps, network_rx, network_tx = self.network_rate()
        try:
            load = list(os.getloadavg())
        except (AttributeError, OSError):
            load = []
        return {
            "timestamp": time.time(),
            "hostname": socket.gethostname(),
            "platform": f"{platform.system()} {platform.release()}",
            "architecture": platform.machine(),
            "python": platform.python_version(),
            "logical_cores": os.cpu_count(),
            "cpu_percent": round(self.cpu_percent(), 2),
            "load_average": [round(value, 3) for value in load],
            "memory_percent": round(memory_percent, 2),
            "memory_total": memory_total,
            "memory_used": memory_used,
            "disk_percent": round(disk.used / disk.total * 100.0, 2) if disk.total else 0.0,
            "disk_total": disk.total,
            "disk_used": disk.used,
            "network_mbps": round(network_mbps, 3),
            "network_rx_bytes": network_rx,
            "network_tx_bytes": network_tx,
            "temperature_c": self.temperature_c(),
            "uptime_seconds": round(self.uptime_seconds(), 1),
            "process_count": self.process_count(),
        }


SAMPLER = SystemSampler()


class ProcessCpuTracker:
    """Per-process CPU% on Windows via GetProcessTimes deltas (no subprocess, no psutil).

    Only tracks whatever PID set it is asked about on each call, so it never grows
    unbounded and naturally forgets processes that scroll out of the visible list.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last: dict[int, tuple[float, float]] = {}

    @staticmethod
    def _process_seconds(pid: int) -> float | None:
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                return None
            try:
                class FILETIME(ctypes.Structure):
                    _fields_ = [("low", ctypes.c_ulong), ("high", ctypes.c_ulong)]

                creation, exit_time, kernel, user = FILETIME(), FILETIME(), FILETIME(), FILETIME()
                ok = ctypes.windll.kernel32.GetProcessTimes(
                    handle, ctypes.byref(creation), ctypes.byref(exit_time), ctypes.byref(kernel), ctypes.byref(user)
                )
                if not ok:
                    return None

                def as_int(value: FILETIME) -> int:
                    return (int(value.high) << 32) | int(value.low)

                return (as_int(kernel) + as_int(user)) / 10_000_000.0
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except (AttributeError, OSError):
            return None

    def sample(self, pids: list[int], cores: int) -> dict[int, float | None]:
        now = time.monotonic()
        with self._lock:
            previous = dict(self._last)
        results: dict[int, float | None] = {}
        current: dict[int, tuple[float, float]] = {}
        for pid in pids:
            total_seconds = self._process_seconds(pid)
            if total_seconds is None:
                results[pid] = None
                continue
            current[pid] = (total_seconds, now)
            prior = previous.get(pid)
            if prior is None:
                results[pid] = None
                continue
            prev_total, prev_time = prior
            elapsed = now - prev_time
            if elapsed <= 0 or total_seconds < prev_total:
                results[pid] = None
                continue
            percent = (total_seconds - prev_total) / elapsed / max(1, cores) * 100.0
            results[pid] = round(max(0.0, min(100.0, percent)), 1)
        with self._lock:
            self._last = current
        return results


PROCESS_CPU_TRACKER = ProcessCpuTracker()


def record_telemetry_sample() -> None:
    snapshot = SAMPLER.snapshot()
    record = {
        "time": snapshot["timestamp"],
        "cpu_percent": snapshot["cpu_percent"],
        "memory_percent": snapshot["memory_percent"],
        "disk_percent": snapshot["disk_percent"],
        "network_mbps": snapshot["network_mbps"],
    }
    line = json.dumps(record, separators=(",", ":"))
    with TELEMETRY_LOCK:
        try:
            with TELEMETRY_FILE.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            return
        _maybe_prune_telemetry_locked()


def _maybe_prune_telemetry_locked() -> None:
    try:
        if TELEMETRY_FILE.stat().st_size < 400_000:
            return
        lines = TELEMETRY_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    if len(lines) <= TELEMETRY_MAX_SAMPLES:
        return
    trimmed = lines[-TELEMETRY_MAX_SAMPLES:]
    tmp = TELEMETRY_FILE.with_suffix(TELEMETRY_FILE.suffix + ".tmp")
    try:
        tmp.write_text("\n".join(trimmed) + "\n", encoding="utf-8")
        tmp.replace(TELEMETRY_FILE)
    except OSError:
        pass


def telemetry_history(window_seconds: float | None) -> list[dict[str, Any]]:
    if not TELEMETRY_FILE.exists():
        return []
    try:
        lines = TELEMETRY_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    cutoff = time.time() - window_seconds if window_seconds else 0.0
    out: list[dict[str, Any]] = []
    for line in lines:
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(item, dict):
            continue
        if window_seconds and float(item.get("time") or 0) < cutoff:
            continue
        out.append(item)
    return out


def telemetry_sampler_loop(stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            record_telemetry_sample()
        except Exception:
            pass
        stop_event.wait(TELEMETRY_SAMPLE_SECONDS)


def low_space_forecast() -> dict[str, Any]:
    samples = telemetry_history(6 * 3600.0)
    points = sorted(
        (float(item["time"]), float(item["disk_percent"]))
        for item in samples
        if isinstance(item.get("disk_percent"), (int, float)) and item.get("time")
    )
    if len(points) < 2:
        return {"available": False, "message": "Not enough telemetry history yet. Check back in a few minutes."}
    (t0, p0), (t1, p1) = points[0], points[-1]
    elapsed_days = (t1 - t0) / 86400.0
    if elapsed_days <= 0 or p1 <= p0:
        return {"available": True, "trend_percent_per_day": 0.0, "days_until_full": None,
                "message": "Disk usage is flat or trending down. No near-term concern."}
    rate_per_day = (p1 - p0) / elapsed_days
    if rate_per_day <= 0.01:
        return {"available": True, "trend_percent_per_day": round(rate_per_day, 3), "days_until_full": None,
                "message": "Disk usage is essentially flat right now."}
    days_until_full = max(0.0, (100.0 - p1) / rate_per_day)
    message = (
        f"At the current trend, the primary drive reaches full in about {round(days_until_full)} day(s)."
        if days_until_full < 365 else "Growth trend is very slow; no near-term concern."
    )
    return {
        "available": True,
        "trend_percent_per_day": round(rate_per_day, 3),
        "days_until_full": round(days_until_full, 1),
        "message": message,
    }


def parse_windows_memory(value: str) -> int:
    digits = "".join(ch for ch in value if ch.isdigit())
    return int(digits or 0) * 1024


def process_snapshot(limit: int = 30) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 100))
    system = platform.system()
    try:
        if system == "Windows":
            output = subprocess.check_output(
                ["tasklist", "/FO", "CSV", "/NH"], text=True, timeout=3, errors="ignore"
            )
            rows = []
            for row in csv.reader(io.StringIO(output)):
                if len(row) < 5:
                    continue
                try:
                    pid = int(row[1])
                except ValueError:
                    continue
                rows.append({
                    "name": row[0],
                    "pid": pid,
                    "memory_bytes": parse_windows_memory(row[4]),
                    "cpu_percent": None,
                })
            rows.sort(key=lambda item: int(item.get("memory_bytes") or 0), reverse=True)
            top = rows[:limit]
            cpu_by_pid = PROCESS_CPU_TRACKER.sample([item["pid"] for item in top], os.cpu_count() or 1)
            for item in top:
                item["cpu_percent"] = cpu_by_pid.get(item["pid"])
            return top
        command = ["ps", "-axo", "pid=,comm=,rss=,%cpu=,%mem="]
        output = subprocess.check_output(command, text=True, timeout=3, errors="ignore")
        rows = []
        for line in output.splitlines():
            parts = line.strip().split(None, 4)
            if len(parts) < 5:
                continue
            try:
                rows.append({
                    "pid": int(parts[0]),
                    "name": parts[1],
                    "memory_bytes": int(float(parts[2])) * 1024,
                    "cpu_percent": float(parts[3]),
                    "memory_percent": float(parts[4]),
                })
            except ValueError:
                continue
        rows.sort(key=lambda item: int(item.get("memory_bytes") or 0), reverse=True)
        return rows[:limit]
    except (OSError, subprocess.SubprocessError):
        return []


def active_connections(limit: int = 40) -> list[dict[str, Any]]:
    limit = max(1, min(limit, 100))
    system = platform.system()
    rows: list[dict[str, Any]] = []
    try:
        if system == "Windows":
            output = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], text=True, timeout=3, errors="ignore")
            for line in output.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[0].upper() == "TCP":
                    rows.append({
                        "protocol": "TCP",
                        "local": parts[1],
                        "remote": parts[2],
                        "state": parts[3],
                        "pid": parts[4],
                    })
                if len(rows) >= limit:
                    break
        else:
            output = subprocess.check_output(["netstat", "-an"], text=True, timeout=3, errors="ignore")
            for line in output.splitlines():
                parts = line.split()
                if not parts or not parts[0].lower().startswith("tcp"):
                    continue
                if len(parts) >= 5:
                    rows.append({
                        "protocol": parts[0].upper(),
                        "local": parts[-3],
                        "remote": parts[-2],
                        "state": parts[-1],
                        "pid": None,
                    })
                if len(rows) >= limit:
                    break
    except (OSError, subprocess.SubprocessError):
        pass
    return rows


def user_folders() -> dict[str, Path]:
    home = Path.home()
    defaults = {
        "Desktop": home / "Desktop",
        "Documents": home / "Documents",
        "Downloads": home / "Downloads",
    }
    if platform.system() != "Windows":
        return defaults
    try:
        import winreg

        key_path = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
        value_names = {
            "Desktop": "Desktop",
            "Documents": "Personal",
            "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
        }
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            for label, value_name in value_names.items():
                try:
                    raw, _ = winreg.QueryValueEx(key, value_name)
                    if isinstance(raw, str) and raw.strip():
                        defaults[label] = Path(os.path.expandvars(raw)).expanduser()
                except OSError:
                    pass
    except (ImportError, OSError):
        pass
    return defaults


def bounded_folder_size(path: Path, max_files: int = 8000) -> tuple[int, int, bool]:
    total = 0
    count = 0
    truncated = False
    if not path.exists() or not path.is_dir():
        return 0, 0, False
    try:
        for root, dirs, files in os.walk(path):
            dirs[:] = [name for name in dirs if not name.startswith(".")]
            for name in files:
                count += 1
                if count > max_files:
                    truncated = True
                    return total, count - 1, truncated
                try:
                    total += (Path(root) / name).stat().st_size
                except OSError:
                    continue
    except OSError:
        pass
    return total, count, truncated


def treemap_level(path_text: str) -> dict[str, Any]:
    path = Path(path_text).expanduser()
    try:
        path = path.resolve()
    except OSError as exc:
        raise ValueError(f"That path could not be resolved: {exc}") from exc
    if not path.exists() or not path.is_dir():
        raise ValueError("Path must be an existing local directory.")

    key = os.path.normcase(str(path))
    now = time.monotonic()
    with TREEMAP_CACHE_LOCK:
        cached = TREEMAP_CACHE.get(key)
    if cached is not None and now - cached[0] < TREEMAP_CACHE_SECONDS:
        return cached[1]

    result = _treemap_level_uncached(path)
    with TREEMAP_CACHE_LOCK:
        TREEMAP_CACHE[key] = (now, result)
    return result


def _treemap_level_uncached(path: Path) -> dict[str, Any]:
    try:
        entries = list(os.scandir(path))
    except OSError as exc:
        raise ValueError(f"Could not read that folder: {exc}") from exc

    children: list[dict[str, Any]] = []
    truncated = False
    for entry in entries[:TREEMAP_MAX_DIRECT_ENTRIES]:
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                size, count, sampled = bounded_folder_size(Path(entry.path), max_files=TREEMAP_CHILD_SCAN_MAX_FILES)
                children.append({
                    "name": entry.name, "path": entry.path, "bytes": size,
                    "kind": "folder", "files": count, "sampled": sampled,
                })
                truncated = truncated or sampled
            elif entry.is_file():
                stat = entry.stat()
                children.append({"name": entry.name, "path": entry.path, "bytes": stat.st_size, "kind": "file"})
        except OSError:
            continue
    if len(entries) > TREEMAP_MAX_DIRECT_ENTRIES:
        truncated = True

    children.sort(key=lambda item: item["bytes"], reverse=True)
    visible = children[:TREEMAP_MAX_CHILDREN]
    remainder = children[TREEMAP_MAX_CHILDREN:]
    if remainder:
        visible.append({
            "name": f"{len(remainder)} more item(s)", "path": None,
            "bytes": sum(item["bytes"] for item in remainder), "kind": "other",
        })

    drive = shutil.disk_usage(path)
    return {
        "path": str(path),
        "parent": str(path.parent) if path.parent != path else None,
        "children": visible,
        "total_bytes": sum(item["bytes"] for item in children),
        "truncated": truncated,
        "drive_total": drive.total,
    }


def storage_summary() -> dict[str, Any]:
    folders = []
    for name, path in user_folders().items():
        size, count, truncated = bounded_folder_size(path)
        folders.append({
            "name": name,
            "path": str(path),
            "bytes": size,
            "files": count,
            "sampled": truncated,
            "exists": path.exists(),
        })
    drive = shutil.disk_usage(ROOT)
    return {
        "drive": {
            "path": str(ROOT.anchor or ROOT),
            "total": drive.total,
            "used": drive.used,
            "free": drive.free,
            "percent": round(drive.used / drive.total * 100, 2) if drive.total else 0,
        },
        "folders": folders,
        "known_paths": {name: str(path) for name, path in user_folders().items()} | {"ARES": str(ROOT)},
    }


def _collect_scanned_files(paths: list[Path], max_files: int = DEEP_SCAN_MAX_FILES) -> tuple[list[dict[str, Any]], bool]:
    files: list[dict[str, Any]] = []
    truncated = False
    count = 0
    for base in paths:
        if not base.exists() or not base.is_dir():
            continue
        try:
            for root, dirs, names in os.walk(base):
                dirs[:] = [name for name in dirs if not name.startswith(".")]
                for name in names:
                    count += 1
                    if count > max_files:
                        truncated = True
                        return files, truncated
                    full = Path(root) / name
                    try:
                        stat = full.stat()
                    except OSError:
                        continue
                    files.append({
                        "path": str(full),
                        "name": name,
                        "bytes": stat.st_size,
                        "modified": stat.st_mtime,
                        "root": base.name,
                    })
        except OSError:
            continue
    return files, truncated


def storage_deep_scan() -> dict[str, Any]:
    now = time.monotonic()
    with STORAGE_DEEP_CACHE_LOCK:
        cached = STORAGE_DEEP_CACHE.get("deep")
    if cached is not None and now - cached[0] < STORAGE_DEEP_CACHE_SECONDS:
        return cached[1]
    result = _storage_deep_scan_uncached()
    with STORAGE_DEEP_CACHE_LOCK:
        STORAGE_DEEP_CACHE["deep"] = (now, result)
    return result


def _storage_deep_scan_uncached() -> dict[str, Any]:
    folders = user_folders()
    scan_paths = [folders["Desktop"], folders["Documents"], folders["Downloads"]]
    files, truncated = _collect_scanned_files(scan_paths)

    largest_files = sorted(files, key=lambda item: item["bytes"], reverse=True)[:15]

    folder_totals: dict[str, int] = {}
    for item in files:
        parent_name = f"{item['root']}/{Path(item['path']).parent.name}" if Path(item["path"]).parent.name != item["root"] else item["root"]
        folder_totals[parent_name] = folder_totals.get(parent_name, 0) + item["bytes"]
    largest_folders = sorted(
        ({"name": name, "bytes": total} for name, total in folder_totals.items()),
        key=lambda item: item["bytes"], reverse=True,
    )[:15]

    stale_cutoff = time.time() - STALE_DOWNLOAD_DAYS * 86400
    downloads_root = str(folders["Downloads"])
    stale_downloads = sorted(
        (item for item in files if item["path"].startswith(downloads_root) and item["modified"] < stale_cutoff),
        key=lambda item: item["modified"],
    )[:30]

    duplicate_groups: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for item in files:
        if item["bytes"] <= 0:
            continue
        key = (item["name"].lower(), item["bytes"])
        duplicate_groups.setdefault(key, []).append(item)
    duplicates = [
        {"name": key[0], "bytes": key[1], "count": len(group), "paths": [entry["path"] for entry in group]}
        for key, group in duplicate_groups.items() if len(group) > 1
    ]
    duplicates.sort(key=lambda item: item["bytes"] * item["count"], reverse=True)

    return {
        "scanned_files": len(files),
        "truncated": truncated,
        "largest_files": largest_files,
        "largest_folders": largest_folders,
        "stale_downloads": stale_downloads,
        "stale_download_days": STALE_DOWNLOAD_DAYS,
        "duplicate_candidates": duplicates[:20],
        "low_space_forecast": low_space_forecast(),
    }


def recent_downloads(limit: int = 12) -> list[dict[str, Any]]:
    downloads = user_folders()["Downloads"]
    if not downloads.exists():
        return []
    items = []
    try:
        for path in downloads.iterdir():
            if not path.is_file():
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            items.append({
                "name": path.name,
                "bytes": stat.st_size,
                "modified": stat.st_mtime,
                "suffix": path.suffix.lower(),
            })
        items.sort(key=lambda item: item["modified"], reverse=True)
        return items[:max(1, min(limit, 50))]
    except OSError:
        return []


# --- Weather and RSS are ARES's only outbound-internet features. Both are
# opt-in (nothing fetches until the user sets a location / adds a feed),
# cached rather than polled, and fail gracefully instead of fabricating data.

WEATHER_CODES = {
    0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Freezing fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Light showers", 81: "Showers", 82: "Heavy showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm w/ hail", 99: "Severe thunderstorm",
}


def _outbound_get_json(url: str) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": OUTBOUND_USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=OUTBOUND_TIMEOUT_SECONDS) as response:
        return json.loads(response.read().decode("utf-8"))


def geocode_location(query: str) -> dict[str, Any]:
    query = query.strip()
    if not query:
        raise ValueError("Enter a city or place name.")
    url = f"https://geocoding-api.open-meteo.com/v1/search?name={quote(query)}&count=1&language=en&format=json"
    try:
        data = _outbound_get_json(url)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Could not reach the geocoding service: {exc}") from exc
    results = data.get("results") if isinstance(data, dict) else None
    if not results:
        raise ValueError(f"No location found for '{query}'.")
    match = results[0]
    label_parts = [match.get("name")]
    if match.get("admin1"):
        label_parts.append(match["admin1"])
    if match.get("country"):
        label_parts.append(match["country"])
    return {
        "location_name": ", ".join(part for part in label_parts if part),
        "lat": match.get("latitude"),
        "lon": match.get("longitude"),
    }


def set_weather_settings(enabled: bool, query: str | None) -> dict[str, Any]:
    state = load_state()
    weather_settings = dict(state.get("weather") or {})
    if enabled and query:
        weather_settings.update(geocode_location(query))
        weather_settings["enabled"] = True
    elif enabled:
        if weather_settings.get("lat") is None:
            raise ValueError("Set a location before enabling weather.")
        weather_settings["enabled"] = True
    else:
        weather_settings["enabled"] = False
    state["weather"] = weather_settings
    save_state(state)
    with WEATHER_CACHE_LOCK:
        WEATHER_CACHE.clear()
    log_event("settings", "Weather settings updated", {"enabled": weather_settings["enabled"], "location": weather_settings.get("location_name")})
    return weather_settings


def _weather_snapshot_uncached(lat: float, lon: float, location_name: str | None) -> dict[str, Any]:
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={lat}&longitude={lon}"
        "&current=temperature_2m,weather_code,relative_humidity_2m,wind_speed_10m"
        "&daily=temperature_2m_max,temperature_2m_min,weather_code"
        "&temperature_unit=fahrenheit&wind_speed_unit=mph&timezone=auto&forecast_days=4"
    )
    try:
        data = _outbound_get_json(url)
    except (urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
        return {"enabled": True, "configured": True, "available": False, "error": str(exc), "location_name": location_name}
    current = data.get("current", {}) if isinstance(data, dict) else {}
    daily = data.get("daily", {}) if isinstance(data, dict) else {}
    dates = daily.get("time", [])
    highs = daily.get("temperature_2m_max", [])
    lows = daily.get("temperature_2m_min", [])
    codes = daily.get("weather_code", [])
    days = [
        {
            "date": date,
            "high": highs[index] if index < len(highs) else None,
            "low": lows[index] if index < len(lows) else None,
            "condition": WEATHER_CODES.get(codes[index] if index < len(codes) else -1, "Unknown"),
        }
        for index, date in enumerate(dates)
    ]
    return {
        "enabled": True,
        "configured": True,
        "available": True,
        "location_name": location_name,
        "temperature_f": current.get("temperature_2m"),
        "condition": WEATHER_CODES.get(current.get("weather_code"), "Unknown"),
        "humidity_percent": current.get("relative_humidity_2m"),
        "wind_mph": current.get("wind_speed_10m"),
        "daily": days,
        "fetched_at": time.time(),
    }


def weather_snapshot() -> dict[str, Any]:
    state = load_state()
    weather_settings = state.get("weather") or {}
    if not weather_settings.get("enabled") or weather_settings.get("lat") is None or weather_settings.get("lon") is None:
        return {"enabled": bool(weather_settings.get("enabled")), "configured": weather_settings.get("lat") is not None}
    lat, lon = weather_settings["lat"], weather_settings["lon"]
    key = f"{lat:.3f},{lon:.3f}"
    now = time.monotonic()
    with WEATHER_CACHE_LOCK:
        cached = WEATHER_CACHE.get(key)
    if cached is not None and now - cached[0] < WEATHER_CACHE_SECONDS:
        return cached[1]
    result = _weather_snapshot_uncached(lat, lon, weather_settings.get("location_name"))
    with WEATHER_CACHE_LOCK:
        WEATHER_CACHE[key] = (now, result)
    return result


def _find_first(parent: ElementTree.Element, *paths: str) -> ElementTree.Element | None:
    for path in paths:
        found = parent.find(path)
        if found is not None:
            return found
    return None


def _parse_feed_xml(raw: bytes, feed_url: str, label: str | None) -> dict[str, Any]:
    root = ElementTree.fromstring(raw)
    items: list[dict[str, Any]] = []
    channel = root.find("channel")
    if channel is not None:
        title_el = channel.find("title")
        source_title = title_el.text.strip() if title_el is not None and title_el.text else None
        for item in channel.findall("item")[:FEEDS_MAX_ITEMS_PER_FEED]:
            title_el = item.find("title")
            link_el = item.find("link")
            date_el = item.find("pubDate")
            items.append({
                "title": title_el.text.strip() if title_el is not None and title_el.text else "(untitled)",
                "link": link_el.text.strip() if link_el is not None and link_el.text else None,
                "date": date_el.text.strip() if date_el is not None and date_el.text else None,
            })
    else:
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        title_el = _find_first(root, "atom:title", "title")
        source_title = title_el.text.strip() if title_el is not None and title_el.text else None
        entries = root.findall("atom:entry", ns) or root.findall("entry")
        for entry in entries[:FEEDS_MAX_ITEMS_PER_FEED]:
            title_el = _find_first(entry, "atom:title", "title")
            link_el = _find_first(entry, "atom:link", "link")
            date_el = _find_first(entry, "atom:updated", "atom:published", "updated", "published")
            if link_el is not None:
                link_value = link_el.get("href") or (link_el.text.strip() if link_el.text else None)
            else:
                link_value = None
            items.append({
                "title": title_el.text.strip() if title_el is not None and title_el.text else "(untitled)",
                "link": link_value,
                "date": date_el.text.strip() if date_el is not None and date_el.text else None,
            })
    return {"url": feed_url, "label": label or source_title or feed_url, "items": items, "error": None}


def _fetch_feed_uncached(url: str, label: str | None) -> dict[str, Any]:
    try:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": OUTBOUND_USER_AGENT,
                "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml",
            },
        )
        with urllib.request.urlopen(request, timeout=OUTBOUND_TIMEOUT_SECONDS) as response:
            raw = response.read()
        return _parse_feed_xml(raw, url, label)
    except (urllib.error.URLError, OSError, ElementTree.ParseError) as exc:
        return {"url": url, "label": label or url, "items": [], "error": str(exc)}


def fetch_feed(url: str, label: str | None) -> dict[str, Any]:
    now = time.monotonic()
    with FEEDS_CACHE_LOCK:
        cached = FEEDS_CACHE.get(url)
    if cached is not None and now - cached[0] < FEEDS_CACHE_SECONDS:
        return cached[1]
    result = _fetch_feed_uncached(url, label)
    with FEEDS_CACHE_LOCK:
        FEEDS_CACHE[url] = (now, result)
    return result


def feeds_snapshot() -> dict[str, Any]:
    state = load_state()
    feeds = state.get("feeds") or []
    results = []
    for feed in feeds:
        if not isinstance(feed, dict) or not feed.get("url"):
            continue
        fetched = fetch_feed(str(feed["url"]), feed.get("label"))
        fetched["id"] = feed.get("id")
        results.append(fetched)
    return {"feeds": results}


def add_feed(url: str, label: str | None) -> dict[str, Any]:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("Feed URL must start with http:// or https://.")
    state = load_state()
    feeds = state.setdefault("feeds", [])
    if len(feeds) >= FEEDS_MAX_COUNT:
        raise ValueError(f"Maximum of {FEEDS_MAX_COUNT} feeds. Remove one first.")
    if any(str(item.get("url")) == url for item in feeds if isinstance(item, dict)):
        raise ValueError("That feed is already added.")
    feed = {"id": secrets.token_hex(6), "url": url, "label": (label or "").strip()[:80] or None}
    feeds.append(feed)
    save_state(state)
    log_event("settings", f"Added feed: {feed['label'] or url}", {"url": url})
    return feed


def remove_feed(feed_id: str) -> bool:
    state = load_state()
    feeds = state.setdefault("feeds", [])
    before = len(feeds)
    state["feeds"] = [item for item in feeds if str(item.get("id")) != feed_id]
    if len(state["feeds"]) == before:
        return False
    save_state(state)
    log_event("settings", "Removed feed", {"id": feed_id})
    return True


def git_available() -> bool:
    return shutil.which("git") is not None


def git_project_status(path: Path) -> dict[str, Any]:
    key = os.path.normcase(str(path))
    now = time.monotonic()
    with GIT_STATUS_CACHE_LOCK:
        cached = GIT_STATUS_CACHE.get(key)
    if cached is not None and now - cached[0] < GIT_STATUS_CACHE_SECONDS:
        return cached[1]
    result = _git_project_status_uncached(path)
    with GIT_STATUS_CACHE_LOCK:
        GIT_STATUS_CACHE[key] = (now, result)
    return result


def _git_project_status_uncached(path: Path) -> dict[str, Any]:
    result: dict[str, Any] = {
        "is_git": False,
        "branch": None,
        "dirty": 0,
        "staged": 0,
        "unstaged": 0,
        "untracked": 0,
        "ahead": 0,
        "behind": 0,
        "recent": [],
        "last_commit_epoch": None,
        "error": None,
    }
    if not git_available():
        result["error"] = "git is not installed or not on PATH"
        return result
    try:
        probe = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
            capture_output=True, text=True, timeout=3, check=False
        )
        if probe.returncode != 0 or probe.stdout.strip() != "true":
            return result
        result["is_git"] = True
        branch = subprocess.run(
            ["git", "-C", str(path), "branch", "--show-current"],
            capture_output=True, text=True, timeout=3, check=False
        ).stdout.strip()
        result["branch"] = branch or "detached"
        status = subprocess.run(
            ["git", "-C", str(path), "status", "--porcelain=v1", "--branch"],
            capture_output=True, text=True, timeout=3, check=False
        ).stdout.splitlines()
        staged = unstaged = untracked = 0
        for line in status:
            if not line or line.startswith("##"):
                continue
            index_status, worktree_status = line[0], line[1] if len(line) > 1 else " "
            if index_status == "?" and worktree_status == "?":
                untracked += 1
                continue
            if index_status != " ":
                staged += 1
            if worktree_status != " ":
                unstaged += 1
        result["staged"] = staged
        result["unstaged"] = unstaged
        result["untracked"] = untracked
        result["dirty"] = sum(1 for line in status if line and not line.startswith("##"))
        if status and status[0].startswith("##"):
            header = status[0]
            if "ahead " in header:
                try:
                    result["ahead"] = int(header.split("ahead ", 1)[1].split("]", 1)[0].split(",", 1)[0])
                except (ValueError, IndexError):
                    pass
            if "behind " in header:
                try:
                    result["behind"] = int(header.split("behind ", 1)[1].split("]", 1)[0].split(",", 1)[0])
                except (ValueError, IndexError):
                    pass
        log = subprocess.run(
            ["git", "-C", str(path), "log", "-4", "--pretty=format:%h%x09%ad%x09%at%x09%s", "--date=short"],
            capture_output=True, text=True, timeout=3, check=False
        ).stdout
        for index, line in enumerate(log.splitlines()):
            parts = line.split("\t", 3)
            if len(parts) == 4:
                result["recent"].append({"hash": parts[0], "date": parts[1], "subject": parts[3]})
                if index == 0:
                    try:
                        result["last_commit_epoch"] = float(parts[2])
                    except ValueError:
                        pass
    except (OSError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    return result


STALE_PROJECT_DAYS = 30


def project_attention(git: dict[str, Any]) -> dict[str, Any]:
    if not git.get("is_git"):
        return {"score": 0, "level": "info", "reasons": [], "age_days": None}
    score = 0
    reasons: list[str] = []
    dirty_total = int(git.get("staged") or 0) + int(git.get("unstaged") or 0) + int(git.get("untracked") or 0)
    if dirty_total > 0:
        score += min(dirty_total, 20)
        reasons.append(f"{dirty_total} uncommitted change{'s' if dirty_total != 1 else ''}")
    ahead = int(git.get("ahead") or 0)
    if ahead > 0:
        score += 6
        reasons.append(f"{ahead} unpushed commit{'s' if ahead != 1 else ''}")
    behind = int(git.get("behind") or 0)
    if behind > 0:
        score += 6
        reasons.append(f"{behind} commit{'s' if behind != 1 else ''} behind")
    last_commit = git.get("last_commit_epoch")
    age_days = None
    if isinstance(last_commit, (int, float)):
        age_days = max(0.0, (time.time() - last_commit) / 86400.0)
        if age_days > STALE_PROJECT_DAYS:
            score += 10
            reasons.append(f"no commits in {int(age_days)} days")
    level = "critical" if score >= 25 else "warn" if score >= 8 else "ok"
    return {"score": score, "level": level, "reasons": reasons, "age_days": round(age_days, 1) if age_days is not None else None}


def project_list() -> list[dict[str, Any]]:
    state = load_state()
    items = []
    for project in state.get("projects", []):
        if not isinstance(project, dict):
            continue
        raw_path = str(project.get("path", ""))
        path = Path(raw_path).expanduser()
        item = {
            "id": project.get("id"),
            "name": project.get("name") or path.name or raw_path,
            "path": str(path),
            "exists": path.exists() and path.is_dir(),
        }
        item["git"] = git_project_status(path) if item["exists"] else {"is_git": False, "error": "path not found"}
        item["attention"] = project_attention(item["git"])
        items.append(item)
    return items


def add_project(path_text: str, name: str | None = None) -> dict[str, Any]:
    path = Path(path_text).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise ValueError("Project path must be an existing local directory.")
    with STATE_LOCK:
        state = load_state()
        projects = state.setdefault("projects", [])
        normalized = os.path.normcase(str(path))
        for existing in projects:
            if os.path.normcase(str(Path(str(existing.get("path", ""))).expanduser().resolve())) == normalized:
                raise ValueError("That project is already registered.")
        project = {
            "id": secrets.token_hex(6),
            "name": (name or path.name or "Project")[:80],
            "path": str(path),
            "added": time.time(),
        }
        projects.append(project)
        save_state(state)
    log_event("project", f"Registered project: {project['name']}", {"path": str(path)})
    return project


def remove_project(project_id: str) -> bool:
    with STATE_LOCK:
        state = load_state()
        projects = state.setdefault("projects", [])
        before = len(projects)
        state["projects"] = [item for item in projects if str(item.get("id")) != project_id]
        if len(state["projects"]) == before:
            return False
        save_state(state)
    log_event("project", "Removed registered project", {"id": project_id})
    return True


def open_path(path: Path) -> None:
    path = path.expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(str(path))
    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif system == "Darwin":
        subprocess.Popen(["open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def action_open_folder(key: str) -> dict[str, Any]:
    folders = {**user_folders(), "ARES": ROOT}
    path = folders[key]
    open_path(path)
    return {"ok": True, "message": f"Opened {key}."}


def action_task_manager() -> dict[str, Any]:
    system = platform.system()
    if system == "Windows":
        subprocess.Popen(["taskmgr.exe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": "Task Manager launched."}
    if system == "Darwin":
        subprocess.Popen(["open", "-a", "Activity Monitor"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": "Activity Monitor launched."}
    candidates = ["gnome-system-monitor", "ksysguard", "mate-system-monitor"]
    for candidate in candidates:
        if shutil.which(candidate):
            subprocess.Popen([candidate], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "message": f"{candidate} launched."}
    raise RuntimeError("No supported system monitor was found.")


def open_terminal_at(target: Path) -> dict[str, Any]:
    system = platform.system()
    if system == "Windows":
        safe_target = str(target).replace("'", "''")
        subprocess.Popen(
            ["powershell.exe", "-NoExit", "-Command", f"Set-Location -LiteralPath '{safe_target}'"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )
        return {"ok": True, "message": f"PowerShell opened at {target}."}
    if system == "Darwin":
        script = f'tell application "Terminal" to do script "cd {str(target)!r}"'
        subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True, "message": f"Terminal opened at {target}."}
    for candidate, args in (
        ("gnome-terminal", ["gnome-terminal", "--working-directory", str(target)]),
        ("konsole", ["konsole", "--workdir", str(target)]),
        ("xterm", ["xterm"]),
    ):
        if shutil.which(candidate):
            subprocess.Popen(args, cwd=str(target), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return {"ok": True, "message": f"{candidate} opened."}
    raise RuntimeError("No supported terminal application was found.")


def action_terminal() -> dict[str, Any]:
    return open_terminal_at(ROOT)


def open_project_terminal(project_id: str) -> dict[str, Any]:
    state = load_state()
    for project in state.get("projects", []):
        if str(project.get("id")) == project_id:
            path = Path(str(project.get("path", ""))).expanduser().resolve()
            if not path.exists() or not path.is_dir():
                raise FileNotFoundError(f"Project path no longer exists: {path}")
            result = open_terminal_at(path)
            name = str(project.get("name", path.name))
            log_event("project", f"Opened terminal for project: {name}", {"path": str(path)})
            return result
    raise KeyError("Unknown project.")


def action_backup() -> dict[str, Any]:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    destination = BACKUP_DIR / f"ares-data-{stamp}.zip"
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for folder in (DATA_DIR, CONFIG_DIR):
            for path in folder.rglob("*"):
                if path.is_file():
                    archive.write(path, path.relative_to(ROOT))
    return {"ok": True, "message": f"ARES data backup created: {destination.name}", "path": str(destination)}


def action_clear_archive() -> dict[str, Any]:
    try:
        EVENT_FILE.write_text("", encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(str(exc)) from exc
    return {"ok": True, "message": "Local ARES event archive cleared."}


BUILTIN_ACTIONS: dict[str, dict[str, Any]] = {
    "open_downloads": {"label": "Open Downloads", "description": "Open your local Downloads folder.", "group": "launch", "handler": lambda: action_open_folder("Downloads")},
    "open_documents": {"label": "Open Documents", "description": "Open your local Documents folder.", "group": "launch", "handler": lambda: action_open_folder("Documents")},
    "open_desktop": {"label": "Open Desktop", "description": "Open your local Desktop folder.", "group": "launch", "handler": lambda: action_open_folder("Desktop")},
    "open_ares": {"label": "Open ARES Folder", "description": "Open the ARES installation directory.", "group": "launch", "handler": lambda: action_open_folder("ARES")},
    "task_manager": {"label": "System Monitor", "description": "Launch the operating system task monitor.", "group": "system", "handler": action_task_manager},
    "terminal": {"label": "ARES Terminal", "description": "Open a terminal at the ARES directory.", "group": "system", "handler": action_terminal},
    "backup_ares": {"label": "Backup ARES Data", "description": "Create a local ZIP of ARES data and configuration.", "group": "maintenance", "handler": action_backup},
    "clear_archive": {"label": "Clear ARES Archive", "description": "Clear only ARES's local event log.", "group": "maintenance", "handler": action_clear_archive},
}


def load_custom_actions() -> list[dict[str, Any]]:
    if not ACTIONS_FILE.exists():
        return []
    try:
        payload = json.loads(ACTIONS_FILE.read_text(encoding="utf-8"))
        actions = payload.get("actions", []) if isinstance(payload, dict) else []
        return [item for item in actions if isinstance(item, dict)]
    except (OSError, json.JSONDecodeError):
        return []


def public_actions() -> list[dict[str, Any]]:
    out = []
    for action_id, item in BUILTIN_ACTIONS.items():
        out.append({
            "id": action_id,
            "label": item["label"],
            "description": item["description"],
            "group": item["group"],
            "enabled": True,
            "custom": False,
        })
    for item in load_custom_actions():
        action_id = str(item.get("id", ""))[:60]
        if not action_id or action_id in BUILTIN_ACTIONS:
            continue
        out.append({
            "id": action_id,
            "label": str(item.get("label", action_id))[:80],
            "description": str(item.get("description", "Local custom allowlisted action."))[:180],
            "group": str(item.get("group", "custom"))[:30],
            "enabled": bool(item.get("enabled", False)),
            "custom": True,
        })
    return out


def execute_custom_action(action_id: str) -> dict[str, Any]:
    for item in load_custom_actions():
        if str(item.get("id")) != action_id:
            continue
        if not item.get("enabled", False):
            raise PermissionError("That custom action is disabled in config/actions.json.")
        executable = item.get("executable")
        args = item.get("args", [])
        cwd = item.get("cwd")
        if not isinstance(executable, str) or not executable.strip():
            raise ValueError("Custom action has no executable.")
        if not isinstance(args, list) or not all(isinstance(value, str) for value in args):
            raise ValueError("Custom action args must be an array of strings.")
        command = [os.path.expandvars(executable), *[os.path.expandvars(value) for value in args]]
        subprocess.Popen(
            command,
            cwd=str(Path(os.path.expandvars(cwd)).expanduser()) if isinstance(cwd, str) and cwd else None,
            shell=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return {"ok": True, "message": f"Custom action launched: {item.get('label', action_id)}"}
    raise KeyError("Unknown action.")


def execute_action(action_id: str) -> dict[str, Any]:
    if action_id in BUILTIN_ACTIONS:
        handler: Callable[[], dict[str, Any]] = BUILTIN_ACTIONS[action_id]["handler"]
        result = handler()
    else:
        result = execute_custom_action(action_id)
    log_event("action", result.get("message", f"Executed {action_id}"), {"action": action_id})
    return result


def open_registered_project(project_id: str) -> dict[str, Any]:
    state = load_state()
    for project in state.get("projects", []):
        if str(project.get("id")) == project_id:
            path = Path(str(project.get("path", ""))).expanduser().resolve()
            open_path(path)
            name = str(project.get("name", path.name))
            log_event("project", f"Opened project: {name}", {"path": str(path)})
            return {"ok": True, "message": f"Opened {name}."}
    raise KeyError("Unknown project.")


def service_status() -> dict[str, Any]:
    docker = {"available": False, "running": None}
    if shutil.which("docker"):
        try:
            probe = subprocess.run(
                ["docker", "info", "--format", "{{json .ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            docker = {"available": True, "running": probe.returncode == 0}
        except (OSError, subprocess.SubprocessError):
            docker = {"available": True, "running": False}
    return {
        "ares": {"available": True, "version": "6.6.0"},
        "git": {"available": git_available()},
        "docker": docker,
        "local_only": True,
    }


def attention_items(system: dict[str, Any], storage: dict[str, Any], services: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    if float(system.get("cpu_percent") or 0) >= 85:
        items.append({"level": "warn", "title": "CPU pressure", "detail": f"CPU is at {system.get('cpu_percent')}%."})
    if float(system.get("memory_percent") or 0) >= 85:
        items.append({"level": "warn", "title": "Memory pressure", "detail": f"Memory is at {system.get('memory_percent')}%."})
    drive = storage.get("drive", {}) if isinstance(storage, dict) else {}
    if float(drive.get("percent") or 0) >= 90:
        items.append({"level": "critical", "title": "Storage pressure", "detail": f"Primary drive is {drive.get('percent')}% full."})
    if not git_available():
        items.append({"level": "info", "title": "Git unavailable", "detail": "Git project telemetry is disabled until git is on PATH."})
    if not items:
        items.append({"level": "ok", "title": "All quiet", "detail": "No local workstation thresholds need attention."})
    return items


def briefing_snapshot() -> dict[str, Any]:
    system = SAMPLER.snapshot()
    storage = storage_summary()
    services = service_status()
    return {
        "system": system,
        "storage": storage,
        "services": services,
        "downloads": recent_downloads(),
        "attention": attention_items(system, storage, services),
        "projects": project_list(),
        "events": recent_events(12),
    }


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        _, exc_value, _ = sys.exc_info()
        if isinstance(exc_value, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)


class AresHandler(SimpleHTTPRequestHandler):
    server_version = "ARES-LOCAL/6.6"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _host_allowed(self) -> bool:
        host = (self.headers.get("Host") or "").lower().split(":", 1)[0]
        return host in {"localhost", "127.0.0.1", ""}

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "connect-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"
        )
        if self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store, max-age=0")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def _reject_remote_host(self) -> bool:
        if self._host_allowed():
            return False
        self.send_json({"error": "ARES only accepts localhost host headers."}, HTTPStatus.FORBIDDEN)
        return True

    def do_GET(self) -> None:  # noqa: N802
        if self._reject_remote_host():
            return
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        path = parsed.path
        try:
            if path == "/api/session":
                self.send_json({"token": SESSION_TOKEN, "local_only": True, "version": "6.6.0"})
                return
            if path == "/api/system":
                self.send_json(SAMPLER.snapshot())
                return
            if path == "/api/processes":
                self.send_json({"processes": process_snapshot(int(query.get("limit", [30])[0]))})
                return
            if path == "/api/connections":
                self.send_json({"connections": active_connections(int(query.get("limit", [40])[0])), "mode": "local-host-only"})
                return
            if path == "/api/storage":
                self.send_json(storage_summary())
                return
            if path == "/api/storage/deep":
                self.send_json(storage_deep_scan())
                return
            if path == "/api/treemap":
                target = query.get("path", [str(ROOT)])[0]
                self.send_json(treemap_level(target))
                return
            if path == "/api/telemetry":
                try:
                    window_seconds = float(query.get("window", ["0"])[0])
                except ValueError:
                    window_seconds = 0.0
                self.send_json({
                    "samples": telemetry_history(window_seconds if window_seconds > 0 else None),
                    "sample_interval_seconds": TELEMETRY_SAMPLE_SECONDS,
                })
                return
            if path == "/api/downloads":
                self.send_json({"downloads": recent_downloads()})
                return
            if path == "/api/weather":
                self.send_json(weather_snapshot())
                return
            if path == "/api/feeds":
                self.send_json(feeds_snapshot())
                return
            if path == "/api/projects":
                self.send_json({"projects": project_list()})
                return
            if path == "/api/actions":
                self.send_json({"actions": public_actions()})
                return
            if path == "/api/events":
                self.send_json({"events": recent_events(int(query.get("limit", [100])[0]))})
                return
            if path == "/api/services":
                self.send_json(service_status())
                return
            if path == "/api/briefing":
                self.send_json(briefing_snapshot())
                return
            if path == "/api/health":
                self.send_json({"ok": True, "node": "ARES-LOCAL", "time": time.time(), "bind": BIND_HOST})
                return
            protected_prefixes = ("/config/", "/data/", "/backups/")
            if path.startswith(protected_prefixes):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if path.startswith("/scripts/") and path != "/scripts/app.js":
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            super().do_GET()
        except Exception as exc:  # keep API failures contained and legible
            self.send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:  # noqa: N802
        if self._reject_remote_host():
            return
        parsed = urlparse(self.path)
        path = parsed.path
        if not path.startswith("/api/"):
            self.send_json({"error": "Not found."}, HTTPStatus.NOT_FOUND)
            return
        token = self.headers.get("X-ARES-Token")
        if token != SESSION_TOKEN:
            self.send_json({"error": "Invalid local session token."}, HTTPStatus.FORBIDDEN)
            return
        try:
            payload = self.read_json_body()
            if path == "/api/action":
                action_id = str(payload.get("action", ""))
                self.send_json(execute_action(action_id))
                return
            if path == "/api/project/add":
                project = add_project(str(payload.get("path", "")), payload.get("name"))
                self.send_json({"ok": True, "project": project}, HTTPStatus.CREATED)
                return
            if path == "/api/project/remove":
                project_id = str(payload.get("id", ""))
                if not remove_project(project_id):
                    self.send_json({"error": "Unknown project."}, HTTPStatus.NOT_FOUND)
                else:
                    self.send_json({"ok": True})
                return
            if path == "/api/project/open":
                self.send_json(open_registered_project(str(payload.get("id", ""))))
                return
            if path == "/api/project/terminal":
                self.send_json(open_project_terminal(str(payload.get("id", ""))))
                return
            if path == "/api/settings/weather":
                self.send_json(set_weather_settings(bool(payload.get("enabled")), payload.get("query")))
                return
            if path == "/api/feeds/add":
                self.send_json(add_feed(str(payload.get("url", "")), payload.get("label")), HTTPStatus.CREATED)
                return
            if path == "/api/feeds/remove":
                if not remove_feed(str(payload.get("id", ""))):
                    self.send_json({"error": "Unknown feed."}, HTTPStatus.NOT_FOUND)
                else:
                    self.send_json({"ok": True})
                return
            self.send_json({"error": "Unknown endpoint."}, HTTPStatus.NOT_FOUND)
        except PermissionError as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.FORBIDDEN)
        except (ValueError, KeyError, FileNotFoundError) as exc:
            self.send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            log_event("error", "Backend operation failed", {"error": str(exc), "path": path})
            self.send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length < 0 or length > MAX_BODY:
            raise ValueError("Request body too large.")
        raw = self.rfile.read(length) if length else b"{}"
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("JSON object required.")
        return payload

    def send_json(self, payload: Any, status: HTTPStatus = HTTPStatus.OK) -> None:
        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def log_message(self, format_string: str, *args: Any) -> None:
        pass


def ensure_default_actions_file() -> None:
    if ACTIONS_FILE.exists():
        return
    example = {
        "_comment": [
            "Custom actions are disabled until you set enabled=true.",
            "They are launched with shell=false. There is intentionally no browser endpoint for arbitrary commands.",
            "Use absolute executable paths when practical.",
        ],
        "actions": [
            {
                "id": "example_work_mode",
                "label": "Example Work Mode",
                "description": "Disabled example. Edit this file locally to point at an application you trust.",
                "group": "custom",
                "enabled": False,
                "executable": "notepad.exe" if platform.system() == "Windows" else "echo",
                "args": [] if platform.system() == "Windows" else ["Configure config/actions.json"],
                "cwd": str(Path.home()),
            }
        ],
    }
    atomic_write_json(ACTIONS_FILE, example)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the ARES local-only workstation command center.")
    parser.add_argument("--port", type=int, default=8000, help="Starting TCP port. Default: 8000")
    parser.add_argument("--open", action="store_true", help="Open the command center in the default browser.")
    return parser.parse_args()


def main() -> int:
    ensure_default_actions_file()
    args = parse_args()
    server: QuietThreadingHTTPServer | None = None
    active_port = args.port
    for candidate in range(args.port, args.port + 20):
        try:
            server = QuietThreadingHTTPServer((BIND_HOST, candidate), AresHandler)
            active_port = candidate
            break
        except OSError as exc:
            if getattr(exc, "errno", None) != errno.EADDRINUSE and candidate == args.port:
                raise
    if server is None:
        print(f"Unable to find an open port between {args.port} and {args.port + 19}.", file=sys.stderr)
        return 2
    url = f"http://localhost:{active_port}"
    log_event("system", "ARES local node started", {"url": url})
    print("\nARES // LOCAL OPERATIONS NODE")
    print(f"Command deck: {url}")
    print("Bind: 127.0.0.1 only")
    print("Remote/LAN access: disabled by design")
    print("Press Ctrl+C to shut down.\n")
    telemetry_stop = threading.Event()
    telemetry_thread = threading.Thread(
        target=telemetry_sampler_loop, args=(telemetry_stop,), daemon=True, name="ares-telemetry-sampler"
    )
    telemetry_thread.start()
    if args.open:
        import webbrowser
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nARES node shutting down.")
    finally:
        telemetry_stop.set()
        log_event("system", "ARES local node stopped")
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
