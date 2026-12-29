"""本機工作空間的派送預算。以 SQLite 租約為預留依據，不改動系統設定。"""
from contextlib import closing
import ctypes
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import time

from . import B3DError, store


_MIB = 1024 * 1024
_RAM = 512 * _MIB
_DISK = 128 * _MIB
_RAM_MARGIN = 512 * _MIB
_DISK_MARGIN = 256 * _MIB
_KEYS = ("slots", "ram_mb", "cpu_threads")


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS resource_policy(
        id INTEGER PRIMARY KEY CHECK (id=1),
        slots INTEGER NOT NULL DEFAULT 2 CHECK(slots>0),
        ram_mb INTEGER CHECK(ram_mb>0),
        cpu_threads INTEGER CHECK(cpu_threads>0)
    )""")


def _memory():
    if os.name == "nt":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                        ("total", ctypes.c_uint64), ("available", ctypes.c_uint64),
                        ("other", ctypes.c_uint64 * 5)]
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            raise OSError("GlobalMemoryStatusEx")
        return status.total, status.available
    if Path("/proc/meminfo").exists():
        data = {k: int(v.split()[0]) * 1024
                for k, v in (line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
                if k in ("MemTotal", "MemAvailable")}
        if len(data) == 2:
            return data["MemTotal"], data["MemAvailable"]
    size = os.sysconf("SC_PAGE_SIZE")
    return os.sysconf("SC_PHYS_PAGES") * size, os.sysconf("SC_AVPHYS_PAGES") * size


def _sample(root):
    cpu = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    try:
        total, available = _memory()
    except (OSError, ValueError, AttributeError):
        total = available = None
    try:
        disk = shutil.disk_usage(root)
        capacity, free = disk.total, disk.free
    except OSError:
        capacity = free = None
    return max(1, cpu or 1), total, available, capacity, free


def _occupancy(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'").fetchone():
        return 0, 0
    # 已取消但尚未退出的工作程序在交還租約前仍佔用預算。
    active = db.execute("SELECT count(*) FROM tasks WHERE lease>?", (time.time(),)).fetchone()[0]
    queued = db.execute("SELECT count(*) FROM tasks WHERE status='queued'").fetchone()[0]
    return active, queued


def budget(db, root: Path) -> dict:
    """傳回可並行的總槽數。調度器在派送交易內呼叫並扣除 active。"""
    row = db.execute("SELECT slots,ram_mb,cpu_threads FROM resource_policy WHERE id=1").fetchone()
    policy = dict(row) if row else dict(slots=2, ram_mb=None, cpu_threads=None)
    cpu, total, available, capacity, free = _sample(root)
    active, queued = _occupancy(db)
    cpu_limit = min(cpu, policy["cpu_threads"] or cpu)
    # 無程序用量明細時，視所有有效租約仍可能用完其預留。不可把每次重新採樣
    # 看見的剩餘 RAM 全部當作新容量，否則連續提交時會在載入前超派。
    memory_limit = min(max(0, (total or 0) - _RAM_MARGIN),
                       policy["ram_mb"] * _MIB if policy["ram_mb"] else total or 0)
    limits = {
        "slots": policy["slots"],
        "cpu_threads": cpu_limit,
        "ram_mb": memory_limit // _RAM,
        "ram_available": max(0, (available or 0) - _RAM_MARGIN) // _RAM,
        "disk_available": max(0, (free or 0) - _DISK_MARGIN) // _DISK,
    }
    slots = min(limits.values())
    threads = max(1, min(8, cpu_limit // policy["slots"]))
    blocked = sorted((k for k, v in limits.items() if v <= active), key=limits.get)
    impossible = ((policy["ram_mb"] is not None and policy["ram_mb"] * _MIB < _RAM)
                  or (total is not None and total < _RAM + _RAM_MARGIN)
                  or (capacity is not None and capacity < _DISK + _DISK_MARGIN))
    return {
        "host_id": "host_local",
        "sampled_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "policy": policy,
        "slots": slots, "active": active, "queued": queued,
        "available_slots": max(0, slots - active),
        "reason": blocked[0] if blocked else None, "impossible": impossible,
        "blocked_by": blocked, "limits": limits, "worker_threads": threads,
        "cpu": {"logical": cpu, "limit": cpu_limit},
        "ram": {"capacity_bytes": total, "available_bytes": available,
                "margin_bytes": _RAM_MARGIN, "per_worker_bytes": _RAM,
                "reserved_bytes": active * _RAM},
        "disk": {"capacity_bytes": capacity, "available_bytes": free,
                 "margin_bytes": _DISK_MARGIN, "per_worker_bytes": _DISK,
                 "reserved_bytes": active * _DISK},
        "gpu_scheduling": False,
    }


def dispatch(root: Path, request: dict) -> dict:
    op = request["operation"]
    if op not in ("resource.list", "resource.inspect", "resource.configure"):
        raise B3DError("CAPABILITY_UNAVAILABLE", "不支援此資源操作。")
    if request.get("targets") and request["targets"] != ["host_local"]:
        raise B3DError("NOT_FOUND", "找不到指定主機。", {"available": ["host_local"]})
    params = request.get("parameters", {})
    for key, value in params.items():
        if (op != "resource.configure" or key not in _KEYS or
                type(value) is not int or not 0 < value < 2**63):
            raise B3DError("INVALID_ARGUMENT", "資源配額必須是正整數。", {"field": key})
    with closing(store.connect(root)) as db:
        ensure(db)
        with store.transaction(db):
            if params:
                db.execute("INSERT OR IGNORE INTO resource_policy(id) VALUES(1)")
                for key in _KEYS:
                    if key in params:
                        db.execute(f"UPDATE resource_policy SET {key}=? WHERE id=1", (params[key],))
            result = budget(db, root)
    if op == "resource.list":
        return {"items": [result], "next_cursor": None}
    return result
