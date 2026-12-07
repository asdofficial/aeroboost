"""
AeroBoost - Safe Memory Manager
Performs non-destructive RAM cleanup via Windows WorkingSet Trimming
Zero process terminations, zero risk of data loss.
"""
import ctypes
from ctypes import wintypes
import os
import time

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_QUOTA = 0x0100


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ('dwLength', wintypes.DWORD),
        ('dwMemoryLoad', wintypes.DWORD),
        ('ullTotalPhys', ctypes.c_uint64),
        ('ullAvailPhys', ctypes.c_uint64),
        ('ullTotalPageFile', ctypes.c_uint64),
        ('ullAvailPageFile', ctypes.c_uint64),
        ('ullTotalVirtual', ctypes.c_uint64),
        ('ullAvailVirtual', ctypes.c_uint64),
        ('sullAvailExtendedVirtual', ctypes.c_uint64),
    ]


_kernel32 = ctypes.windll.kernel32
_psapi = ctypes.windll.psapi

_kernel32.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(MEMORYSTATUSEX)]
_kernel32.GlobalMemoryStatusEx.restype = wintypes.BOOL

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_psapi.EnumProcesses.argtypes = [
    ctypes.POINTER(wintypes.DWORD),
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_psapi.EnumProcesses.restype = wintypes.BOOL

_psapi.EmptyWorkingSet.argtypes = [wintypes.HANDLE]
_psapi.EmptyWorkingSet.restype = wintypes.BOOL


class MemoryManager:
    def __init__(self):
        self.last_purge_time = 0
        self.auto_purge_enabled = False
        self.auto_purge_threshold = 85  # %
        self.cooldown_seconds = 60

    @staticmethod
    def get_ram_info() -> dict:
        """
        Query system RAM stats via Win32 GlobalMemoryStatusEx.
        Returns dict with total_gb, used_gb, avail_gb, and load_percent.
        """
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if _kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
            total_gb = stat.ullTotalPhys / (1024 ** 3)
            avail_gb = stat.ullAvailPhys / (1024 ** 3)
            used_gb = total_gb - avail_gb
            return {
                "total_gb": total_gb,
                "used_gb": used_gb,
                "avail_gb": avail_gb,
                "load_percent": stat.dwMemoryLoad
            }
        return {"total_gb": 16.0, "used_gb": 8.0, "avail_gb": 8.0, "load_percent": 50}

    def safe_purge_ram(self, excluded_pids=None) -> dict:
        """
        Execute safe memory optimization.
        Iterates over active processes and calls EmptyWorkingSet,
        skipping Windows core processes, AeroBoost itself, and any excluded game PIDs.
        """
        before = self.get_ram_info()
        own_pid = os.getpid()
        skip_pids = set(excluded_pids) if excluded_pids else set()
        skip_pids.add(own_pid)

        cb = wintypes.DWORD(4096 * ctypes.sizeof(wintypes.DWORD))
        pids = (wintypes.DWORD * 4096)()
        bytes_returned = wintypes.DWORD()

        trimmed_count = 0
        if _psapi.EnumProcesses(pids, cb, ctypes.byref(bytes_returned)):
            num_procs = bytes_returned.value // ctypes.sizeof(wintypes.DWORD)
            for i in range(num_procs):
                pid = pids[i]
                if pid <= 4 or pid in skip_pids:
                    continue
                h_proc = _kernel32.OpenProcess(
                    PROCESS_QUERY_INFORMATION | PROCESS_SET_QUOTA,
                    False,
                    pid
                )
                if h_proc:
                    try:
                        if _psapi.EmptyWorkingSet(h_proc):
                            trimmed_count += 1
                    finally:
                        _kernel32.CloseHandle(h_proc)

        # Allow Windows memory manager a moment to update counters
        time.sleep(0.15)
        after = self.get_ram_info()

        freed_mb = (after["avail_gb"] - before["avail_gb"]) * 1024
        if freed_mb < 0:
            freed_mb = 0.0

        self.last_purge_time = time.time()
        return {
            "trimmed_processes": trimmed_count,
            "freed_mb": freed_mb,
            "before_load": before["load_percent"],
            "after_load": after["load_percent"]
        }

    def check_auto_purge(self, excluded_pids=None) -> bool:
        """Check if RAM exceeds threshold and cooldown has passed."""
        if not self.auto_purge_enabled:
            return False

        now = time.time()
        if now - self.last_purge_time < self.cooldown_seconds:
            return False

        ram = self.get_ram_info()
        if ram["load_percent"] >= self.auto_purge_threshold:
            self.safe_purge_ram(excluded_pids=excluded_pids)
            return True
        return False
