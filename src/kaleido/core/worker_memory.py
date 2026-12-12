"""Process-local hard limit and a separate resident memory observation.

Linux is the production target. A matching Windows job allows running the
isolation suite in a development checkout without any additional dependency.
"""

import os
import sys
from pathlib import Path

MIB = 1024 * 1024
DEFAULT_MEMORY_MIB = 256
MIN_MEMORY_MIB = 64
MAX_MEMORY_MIB = 4096


if sys.platform == "win32":
    import ctypes as c
    from ctypes.wintypes import DWORD, HANDLE

    class _BasicLimits(c.Structure):
        _fields_ = [
            ("process_time", c.c_longlong),
            ("job_time", c.c_longlong),
            ("flags", DWORD),
            ("minimum_working_set", c.c_size_t),
            ("maximum_working_set", c.c_size_t),
            ("active_process_limit", DWORD),
            ("affinity", c.c_size_t),
            ("priority", DWORD),
            ("scheduling", DWORD),
        ]

    class _ExtendedLimits(c.Structure):
        _fields_ = [
            ("basic", _BasicLimits),
            ("io_counters", c.c_ulonglong * 6),
            ("process_memory", c.c_size_t),
            ("job_memory", c.c_size_t),
            ("peak_process_memory", c.c_size_t),
            ("peak_job_memory", c.c_size_t),
        ]

    class _MemoryCounters(c.Structure):
        _fields_ = [
            ("size", DWORD),
            ("faults", DWORD),
            ("peak_working_set", c.c_size_t),
            ("working_set", c.c_size_t),
            ("other_counters", c.c_size_t * 6),
        ]

    _kernel = c.WinDLL("kernel32", use_last_error=True)
    _kernel.CreateJobObjectW.restype = HANDLE
    _kernel.OpenProcess.restype = HANDLE

    def _limit_commit(limit: int) -> None:
        # Keep the job handle open for the lifetime of this worker.
        job = HANDLE(_kernel.CreateJobObjectW(None, None))
        info = _ExtendedLimits()
        info.basic.flags = 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
        info.process_memory = limit
        if not (
            job
            and _kernel.SetInformationJobObject(job, 9, c.byref(info), c.sizeof(info))
            and _kernel.AssignProcessToJobObject(job, HANDLE(-1))
        ):
            raise c.WinError(c.get_last_error())

    def _working_set(pid: int) -> int | None:
        process = HANDLE(_kernel.OpenProcess(0x410, False, pid))
        if not process:
            return None
        try:
            stats = _MemoryCounters()
            stats.size = c.sizeof(stats)
            if _kernel.K32GetProcessMemoryInfo(process, c.byref(stats), stats.size):
                return int(stats.working_set)
            return None
        finally:
            _kernel.CloseHandle(process)


def limit_memory(limit: int) -> None:
    """Apply the limit before importing the plugin, retaining stricter host caps."""
    if sys.platform == "linux":
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = min(value for value in (soft, hard, limit) if value >= 0)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    elif sys.platform == "win32":
        _limit_commit(limit)
    else:
        raise OSError("Worker memory limit unavailable")


def resident_bytes(pid: int) -> int | None:
    """Sample from the parent. A vanishing worker is not evidence of an OOM."""
    if sys.platform == "win32":
        return _working_set(pid)
    if sys.platform == "linux":
        try:
            pages = Path(f"/proc/{pid}/statm").read_bytes().split()
            return int(pages[1]) * os.sysconf("SC_PAGE_SIZE")
        except OSError, ValueError, IndexError:
            return None
    return None
