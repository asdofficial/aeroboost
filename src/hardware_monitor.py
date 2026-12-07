"""
AeroBoost - Lightweight Hardware & System Monitor
Provides:
- CPU Usage (%)
- Real-time Disk Usage / Active Time % (0% - 100% via PDH) for all fixed/removable drives
- Real-time Multi-GPU Utilization, VRAM & Temp (NVIDIA via nvidia-smi + iGPU/AMD/Intel via PDH)
- Multi-Monitor Hardware Refresh Rate Detection
- RTSS In-Game FPS Shared Memory Hook Reader (if MSI Afterburner / RTSS is active)
- RAM Usage & Network Ping
"""
import ctypes
from ctypes import wintypes
import json
import re
import shutil
import socket
import subprocess
import threading
import time
from src.fps_engine import FPSEngine
from src.memory_manager import MemoryManager

# PDH Constants
PDH_FMT_DOUBLE = 0x00000200
PDH_MORE_DATA = 0x800007D2

DISPLAY_DEVICE_ATTACHED_TO_DESKTOP = 0x00000001
DISPLAY_DEVICE_PRIMARY_DEVICE = 0x00000004
FILE_MAP_READ = 0x0004
DRIVE_REMOVABLE = 2
DRIVE_FIXED = 3
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

PROCESS_QUERY_LIMITED = 0x1000
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010


class FILETIME(ctypes.Structure):
    _fields_ = [
        ('dwLowDateTime', wintypes.DWORD),
        ('dwHighDateTime', wintypes.DWORD)
    ]


class DISPLAY_DEVICEW(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD),
        ('DeviceName', ctypes.c_wchar * 32),
        ('DeviceString', ctypes.c_wchar * 128),
        ('StateFlags', wintypes.DWORD),
        ('DeviceID', ctypes.c_wchar * 128),
        ('DeviceKey', ctypes.c_wchar * 128),
    ]


class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ('dmDeviceName', ctypes.c_wchar * 32),
        ('dmSpecVersion', wintypes.WORD),
        ('dmDriverVersion', wintypes.WORD),
        ('dmSize', wintypes.WORD),
        ('dmDriverExtra', wintypes.WORD),
        ('dmFields', wintypes.DWORD),
        ('dmOrientation', ctypes.c_short),
        ('dmPaperSize', ctypes.c_short),
        ('dmPaperLength', ctypes.c_short),
        ('dmPaperWidth', ctypes.c_short),
        ('dmScale', ctypes.c_short),
        ('dmCopies', ctypes.c_short),
        ('dmDefaultSource', ctypes.c_short),
        ('dmPrintQuality', ctypes.c_short),
        ('dmColor', ctypes.c_short),
        ('dmDuplex', ctypes.c_short),
        ('dmYResolution', ctypes.c_short),
        ('dmTTOption', ctypes.c_short),
        ('dmCollate', ctypes.c_short),
        ('dmFormName', ctypes.c_wchar * 32),
        ('dmLogPixels', wintypes.WORD),
        ('dmBitsPerPel', wintypes.DWORD),
        ('dmPelsWidth', wintypes.DWORD),
        ('dmPelsHeight', wintypes.DWORD),
        ('dmDisplayFlags', wintypes.DWORD),
        ('dmDisplayFrequency', wintypes.DWORD),
        ('dmICMMethod', wintypes.DWORD),
        ('dmICMIntent', wintypes.DWORD),
        ('dmMediaType', wintypes.DWORD),
        ('dmDitherType', wintypes.DWORD),
        ('dmReserved1', wintypes.DWORD),
        ('dmReserved2', wintypes.DWORD),
        ('dmPanningWidth', wintypes.DWORD),
        ('dmPanningHeight', wintypes.DWORD),
    ]


class PDH_FMT_COUNTERVALUE(ctypes.Structure):
    _fields_ = [
        ("CStatus", wintypes.DWORD),
        ("padding", wintypes.DWORD),
        ("doubleValue", ctypes.c_double),
    ]


class PDH_FMT_COUNTERVALUE_ITEM_W(ctypes.Structure):
    _fields_ = [
        ("szName", ctypes.c_wchar_p),
        ("FmtValue", PDH_FMT_COUNTERVALUE),
    ]


class NVMLUtilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


class NVMLMemory(ctypes.Structure):
    _fields_ = [
        ("total", ctypes.c_uint64),
        ("free", ctypes.c_uint64),
        ("used", ctypes.c_uint64),
    ]


class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [
        ('cb', wintypes.DWORD),
        ('PageFaultCount', wintypes.DWORD),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
    ]


# Configure 64-bit Win32 & PDH signatures
_kernel32 = ctypes.windll.kernel32
_psapi = ctypes.windll.psapi
_user32 = ctypes.windll.user32
_pdh = ctypes.windll.pdh

_kernel32.GetSystemTimes.argtypes = [ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
_kernel32.GetSystemTimes.restype = wintypes.BOOL

_kernel32.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenFileMappingW.restype = wintypes.HANDLE

_kernel32.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
_kernel32.MapViewOfFile.restype = ctypes.c_void_p

_kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
_kernel32.UnmapViewOfFile.restype = wintypes.BOOL

_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE

_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

_kernel32.GetLogicalDrives.argtypes = []
_kernel32.GetLogicalDrives.restype = wintypes.DWORD

_kernel32.GetDriveTypeW.argtypes = [wintypes.LPCWSTR]
_kernel32.GetDriveTypeW.restype = wintypes.UINT

_kernel32.GetVolumeInformationW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD),
    ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR, wintypes.DWORD,
]
_kernel32.GetVolumeInformationW.restype = wintypes.BOOL

_kernel32.GetDiskFreeSpaceExW.argtypes = [
    wintypes.LPCWSTR,
    ctypes.POINTER(ctypes.c_ulonglong),
    ctypes.POINTER(ctypes.c_ulonglong),
    ctypes.POINTER(ctypes.c_ulonglong),
]
_kernel32.GetDiskFreeSpaceExW.restype = wintypes.BOOL

_psapi.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
_psapi.EnumProcesses.restype = wintypes.BOOL

_psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS), wintypes.DWORD]
_psapi.GetProcessMemoryInfo.restype = wintypes.BOOL

_user32.EnumDisplayDevicesW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DISPLAY_DEVICEW), wintypes.DWORD]
_user32.EnumDisplayDevicesW.restype = wintypes.BOOL

_user32.EnumDisplaySettingsW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(DEVMODEW)]
_user32.EnumDisplaySettingsW.restype = wintypes.BOOL

_pdh.PdhOpenQueryW.argtypes = [wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
_pdh.PdhOpenQueryW.restype = wintypes.LONG

_pdh.PdhAddEnglishCounterW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, ctypes.c_size_t, ctypes.POINTER(wintypes.HANDLE)]
_pdh.PdhAddEnglishCounterW.restype = wintypes.LONG

_pdh.PdhCollectQueryData.argtypes = [wintypes.HANDLE]
_pdh.PdhCollectQueryData.restype = wintypes.LONG

_pdh.PdhGetFormattedCounterValue.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(PDH_FMT_COUNTERVALUE)
]
_pdh.PdhGetFormattedCounterValue.restype = wintypes.LONG

_pdh.PdhGetFormattedCounterArrayW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p
]
_pdh.PdhGetFormattedCounterArrayW.restype = wintypes.LONG

_pdh.PdhCloseQuery.argtypes = [wintypes.HANDLE]
_pdh.PdhCloseQuery.restype = wintypes.LONG


def filetime_to_int(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def _make_gpu_short_name(full_name: str, is_nv: bool) -> str:
    """Derive a concise display name from Win32_VideoController.Name."""
    cleaned = re.sub(r"\(TM\)|\(R\)|Laptop GPU", "", full_name or "", flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if is_nv:
        cleaned = re.sub(r"^NVIDIA\s+GeForce\s+", "NVIDIA ", cleaned, flags=re.IGNORECASE)
        return cleaned[:20] if cleaned else "NVIDIA GPU"
    if "amd" in cleaned.lower() or "radeon" in cleaned.lower():
        cleaned = re.sub(r"^AMD\s+", "", cleaned, flags=re.IGNORECASE)
        return f"{cleaned[:16]} (iGPU)" if len(cleaned) <= 16 else "AMD Radeon (iGPU)"
    if "intel" in cleaned.lower():
        cleaned = re.sub(r"^Intel\s+", "", cleaned, flags=re.IGNORECASE)
        return f"Intel {cleaned[:14]}"
    return cleaned[:20] if cleaned else "Integrated GPU"


class HardwareMonitor:
    def __init__(self):
        self.mem_manager = MemoryManager()
        self.running = False
        self.lock = threading.Lock()
        self._pdh_lock = threading.Lock()

        # CPU state
        self.cpu_usage = 0.0
        self.cpu_temp_c = None
        self.last_idle = 0
        self.last_kernel = 0
        self.last_user = 0
        self._init_cpu_times()

        # Multi-Monitor Detection
        self.attached_monitors = self._detect_all_monitors()
        self.selected_monitor_index = 0
        for i, m in enumerate(self.attached_monitors):
            if m.get("is_primary"):
                self.selected_monitor_index = i
                break

        # Multi-GPU Detection
        self.nvidia_smi_path = shutil.which("nvidia-smi")
        self.gpus = self._detect_installed_gpus()
        self.selected_gpu_index = 0
        for i, g in enumerate(self.gpus):
            if g.get("is_nvidia"):
                self.selected_gpu_index = i
                break

        # Multi-Disk Detection
        self.drives = self._detect_installed_drives()
        self.selected_disk_index = 0

        # Cached values
        self.ram_info = {"total_gb": 16.0, "used_gb": 8.0, "avail_gb": 8.0, "load_percent": 50}
        self.ping_ms = -1
        self._sensor_tick = 0
        self.collect_top_processes = False
        self.fps_engine = FPSEngine()
        self.fps_info = self.fps_engine.get_fps_info()
        self.actual_game_fps = None
        self.top_processes = []

        # Direct NVML (in-memory GPU telemetry, zero subprocess spawning)
        self._nvml = None
        self._nvml_handle = ctypes.c_void_p()
        self._nvml_ready = False
        self._init_nvml()

        # Initialize PDH Performance Query
        self.pdh = _pdh
        self.hQuery = wintypes.HANDLE()
        self.pdh_available = False
        self.disk_counters = {}
        self.hGPUCounter = wintypes.HANDLE()
        self.hGPUMemCounter = wintypes.HANDLE()
        self.hCpuTempCounter = wintypes.HANDLE()
        self._init_pdh()

    def _init_nvml(self):
        """Load nvml.dll directly in-memory for <0.1ms NVIDIA telemetry."""
        if not any(g.get("is_nvidia") for g in self.gpus):
            return
        try:
            nvml = ctypes.CDLL("nvml.dll")
            nvml.nvmlInit_v2.argtypes = []
            nvml.nvmlInit_v2.restype = ctypes.c_int
            nvml.nvmlShutdown.argtypes = []
            nvml.nvmlShutdown.restype = ctypes.c_int
            nvml.nvmlDeviceGetHandleByIndex_v2.argtypes = [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)]
            nvml.nvmlDeviceGetHandleByIndex_v2.restype = ctypes.c_int
            nvml.nvmlDeviceGetUtilizationRates.argtypes = [ctypes.c_void_p, ctypes.POINTER(NVMLUtilization)]
            nvml.nvmlDeviceGetUtilizationRates.restype = ctypes.c_int
            nvml.nvmlDeviceGetMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(NVMLMemory)]
            nvml.nvmlDeviceGetMemoryInfo.restype = ctypes.c_int
            nvml.nvmlDeviceGetTemperature.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint)]
            nvml.nvmlDeviceGetTemperature.restype = ctypes.c_int

            if nvml.nvmlInit_v2() == 0:
                h = ctypes.c_void_p()
                if nvml.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(h)) == 0 and h:
                    self._nvml = nvml
                    self._nvml_handle = h
                    self._nvml_ready = True
        except Exception:
            self._nvml_ready = False

    def _read_nvml_stats(self):
        """Read (util_pct, vram_used_mb, vram_total_mb, temp_c) via direct NVML."""
        if not self._nvml_ready or not self._nvml:
            return None
        try:
            util = NVMLUtilization()
            mem = NVMLMemory()
            temp = ctypes.c_uint(0)
            if self._nvml.nvmlDeviceGetUtilizationRates(self._nvml_handle, ctypes.byref(util)) != 0:
                return None
            if self._nvml.nvmlDeviceGetMemoryInfo(self._nvml_handle, ctypes.byref(mem)) != 0:
                return None
            self._nvml.nvmlDeviceGetTemperature(self._nvml_handle, 0, ctypes.byref(temp))
            return (
                int(util.gpu),
                int(mem.used // (1024 * 1024)),
                int(mem.total // (1024 * 1024)),
                int(temp.value),
            )
        except Exception:
            return None

    def _init_cpu_times(self):
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
        self.last_idle = filetime_to_int(idle)
        self.last_kernel = filetime_to_int(kernel)
        self.last_user = filetime_to_int(user)

    def _detect_all_monitors(self) -> list:
        """Scan system for all attached monitors and query individual refresh rates."""
        monitors = []
        dev_index = 0
        while True:
            dd = DISPLAY_DEVICEW()
            dd.cb = ctypes.sizeof(DISPLAY_DEVICEW)
            if not _user32.EnumDisplayDevicesW(None, dev_index, ctypes.byref(dd), 0):
                break

            if dd.StateFlags & DISPLAY_DEVICE_ATTACHED_TO_DESKTOP:
                is_primary = bool(dd.StateFlags & DISPLAY_DEVICE_PRIMARY_DEVICE)
                dm = DEVMODEW()
                dm.dmSize = ctypes.sizeof(DEVMODEW)
                if _user32.EnumDisplaySettingsW(dd.DeviceName, 0xFFFFFFFF, ctypes.byref(dm)):
                    hz = dm.dmDisplayFrequency if dm.dmDisplayFrequency > 0 else 60
                    idx = len(monitors) + 1
                    monitors.append({
                        "index": idx - 1,
                        "id": idx,
                        "device": dd.DeviceName,
                        "label": f"Mon {idx}: {hz}Hz" + (" (Pri)" if is_primary else ""),
                        "full_label": f"Monitor {idx} ({dm.dmPelsWidth}x{dm.dmPelsHeight} @ {hz}Hz)",
                        "width": dm.dmPelsWidth,
                        "height": dm.dmPelsHeight,
                        "refresh_rate": hz,
                        "is_primary": is_primary
                    })
            dev_index += 1

        if not monitors:
            monitors.append({
                "index": 0,
                "id": 1,
                "device": "DISPLAY1",
                "label": "Mon 1: 60Hz (Pri)",
                "full_label": "Monitor 1 (1920x1080 @ 60Hz)",
                "width": 1920,
                "height": 1080,
                "refresh_rate": 60,
                "is_primary": True
            })
        return monitors

    def _detect_installed_gpus(self) -> list:
        """Scan system for all video controllers without shell=True."""
        gpus = []
        try:
            cmd = [
                "powershell",
                "-NoProfile",
                "-Command",
                "Get-CimInstance Win32_VideoController | Select-Object Name, DeviceID, AdapterRAM | ConvertTo-Json"
            ]
            out = subprocess.check_output(
                cmd,
                shell=False,
                text=True,
                stderr=subprocess.DEVNULL,
                timeout=4,
                creationflags=CREATE_NO_WINDOW,
            )
            data = json.loads(out)
            if isinstance(data, dict):
                data = [data]
            for i, item in enumerate(data):
                name = item.get("Name", f"GPU {i}")
                vram_raw = item.get("AdapterRAM") or 0
                vram_mb = vram_raw // (1024 * 1024)
                is_nv = "nvidia" in name.lower()
                if vram_mb <= 0 or vram_mb > 65536:
                    vram_mb = 4096 if is_nv else 512

                short = _make_gpu_short_name(name, is_nv)
                gpus.append({
                    "index": i,
                    "name": name,
                    "short_name": short,
                    "vram_total_mb": vram_mb,
                    "vram_used_mb": 0,
                    "utilization": 0,
                    "temp_c": 0,
                    "is_nvidia": is_nv,
                    "available": True
                })
        except Exception:
            pass
        if not gpus:
            gpus.append({
                "index": 0,
                "name": "Integrated Graphics",
                "short_name": "Integrated GPU",
                "vram_total_mb": 512,
                "vram_used_mb": 0,
                "utilization": 0,
                "temp_c": 0,
                "is_nvidia": False,
                "available": True
            })
        return gpus

    def _detect_installed_drives(self) -> list:
        """Scan system for fixed and removable drives."""
        drives = []
        try:
            bitmask = _kernel32.GetLogicalDrives()
            for letter_code in range(26):
                if bitmask & (1 << letter_code):
                    letter = chr(ord('A') + letter_code)
                    root_path = f"{letter}:\\"
                    dtype = _kernel32.GetDriveTypeW(root_path)
                    if dtype in (DRIVE_FIXED, DRIVE_REMOVABLE):
                        label_buf = ctypes.create_unicode_buffer(261)
                        fs_buf = ctypes.create_unicode_buffer(261)
                        _kernel32.GetVolumeInformationW(
                            root_path, label_buf, 260, None, None, None, fs_buf, 260
                        )
                        vol_name = label_buf.value or ("System" if letter == "C" else "Data")
                        drives.append({
                            "index": len(drives),
                            "letter": letter,
                            "path": root_path,
                            "label": f"Disk {len(drives)} ({letter}: {vol_name})",
                            "short_label": f"{letter}: [{vol_name}]",
                            "active_time_pct": 0.0,
                            "total_gb": 0.0,
                            "used_gb": 0.0,
                            "free_gb": 0.0,
                            "capacity_pct": 0.0
                        })
        except Exception:
            pass
        if not drives:
            drives.append({
                "index": 0,
                "letter": "C",
                "path": "C:\\",
                "label": "Disk 0 (C: System)",
                "short_label": "C: [System]",
                "active_time_pct": 0.0,
                "total_gb": 500.0,
                "used_gb": 250.0,
                "free_gb": 250.0,
                "capacity_pct": 50.0
            })
        return drives

    def _init_pdh(self):
        """Initialize Windows Performance Data Helper for Disk Time & GPU 3D Engines."""
        with self._pdh_lock:
            try:
                res = self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.hQuery))
                if res != 0:
                    return

                self.disk_counters = {}
                for d in self.drives:
                    hCounter = wintypes.HANDLE()
                    path = f"\\LogicalDisk({d['letter']}:)\\% Disk Time"
                    if self.pdh.PdhAddEnglishCounterW(self.hQuery, path, 0, ctypes.byref(hCounter)) == 0:
                        self.disk_counters[d["letter"]] = hCounter

                self.hGPUCounter = wintypes.HANDLE()
                self.pdh.PdhAddEnglishCounterW(self.hQuery, "\\GPU Engine(*)\\Utilization Percentage", 0, ctypes.byref(self.hGPUCounter))

                self.hGPUMemCounter = wintypes.HANDLE()
                self.pdh.PdhAddEnglishCounterW(self.hQuery, "\\GPU Adapter Memory(*)\\Dedicated Usage", 0, ctypes.byref(self.hGPUMemCounter))

                self.hCpuTempCounter = wintypes.HANDLE()
                if self.pdh.PdhAddEnglishCounterW(self.hQuery, "\\Thermal Zone Information(*)\\Temperature", 0, ctypes.byref(self.hCpuTempCounter)) != 0:
                    self.hCpuTempCounter = wintypes.HANDLE()

                self.pdh.PdhCollectQueryData(self.hQuery)
                self.pdh_available = True
            except Exception:
                self.pdh_available = False

    def calculate_cpu_usage(self) -> float:
        idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
        _kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))

        curr_idle = filetime_to_int(idle)
        curr_kernel = filetime_to_int(kernel)
        curr_user = filetime_to_int(user)

        idle_diff = curr_idle - self.last_idle
        kernel_diff = curr_kernel - self.last_kernel
        user_diff = curr_user - self.last_user

        self.last_idle = curr_idle
        self.last_kernel = curr_kernel
        self.last_user = curr_user

        total_diff = kernel_diff + user_diff
        if total_diff <= 0:
            return self.cpu_usage

        usage = 100.0 * (1.0 - (idle_diff / total_diff))
        return max(0.0, min(100.0, usage))

    def query_rtss_fps(self):
        """Read actual in-game FPS from RTSS Shared Memory safely on 64-bit Windows."""
        hMap = _kernel32.OpenFileMappingW(FILE_MAP_READ, False, "RTSSSharedMemoryV2")
        if not hMap:
            hMap = _kernel32.OpenFileMappingW(FILE_MAP_READ, False, "RTSSSharedMemory")
        if not hMap:
            return None

        pBuf = None
        try:
            pBuf = _kernel32.MapViewOfFile(hMap, FILE_MAP_READ, 0, 0, 0)
            if not pBuf:
                return None

            sig = ctypes.c_uint32.from_address(pBuf).value
            if sig != 0x53535452:  # 'RTSS'
                return None

            app_entry_size = ctypes.c_uint32.from_address(pBuf + 8).value
            app_arr_offset = ctypes.c_uint32.from_address(pBuf + 12).value
            app_arr_size = ctypes.c_uint32.from_address(pBuf + 16).value

            if app_arr_offset < 32 or app_entry_size < 280 or app_arr_size == 0 or app_arr_size > 256:
                return None

            for idx in range(app_arr_size):
                entry_ptr = pBuf + app_arr_offset + (idx * app_entry_size)
                pid = ctypes.c_uint32.from_address(entry_ptr).value
                if pid == 0:
                    continue
                instant_framerate = ctypes.c_uint32.from_address(entry_ptr + 276).value
                if 0 < instant_framerate < 10000:
                    return instant_framerate
        except Exception:
            pass
        finally:
            if pBuf:
                _kernel32.UnmapViewOfFile(pBuf)
            _kernel32.CloseHandle(hMap)
        return None

    def update_hardware_sensors(self):
        """Update Disk Active Time and GPU utilization via PDH & nvidia-smi."""
        disk_space_updates = {}
        for d in self.drives:
            free_b = ctypes.c_ulonglong()
            total_b = ctypes.c_ulonglong()
            free_tot_b = ctypes.c_ulonglong()
            if _kernel32.GetDiskFreeSpaceExW(
                d["path"],
                ctypes.byref(free_b),
                ctypes.byref(total_b),
                ctypes.byref(free_tot_b)
            ):
                tot_gb = total_b.value / (1024 ** 3)
                fr_gb = free_tot_b.value / (1024 ** 3)
                us_gb = tot_gb - fr_gb
                pct = (us_gb / tot_gb) * 100 if tot_gb > 0 else 0
                disk_space_updates[d["letter"]] = (tot_gb, us_gb, fr_gb, pct)

        disk_active_updates = {}
        igpu_3d_sum = 0.0
        igpu_vram_used = 0
        pdh_gpu_read = False
        cpu_temp_read = None

        with self._pdh_lock:
            if self.pdh_available and self.hQuery:
                try:
                    self.pdh.PdhCollectQueryData(self.hQuery)

                    for d in self.drives:
                        hC = self.disk_counters.get(d["letter"])
                        if hC:
                            val = PDH_FMT_COUNTERVALUE()
                            if self.pdh.PdhGetFormattedCounterValue(hC, PDH_FMT_DOUBLE, None, ctypes.byref(val)) == 0:
                                disk_active_updates[d["letter"]] = max(0.0, min(100.0, val.doubleValue))

                    if self.hGPUCounter:
                        bufSize = wintypes.DWORD(0)
                        itemCount = wintypes.DWORD(0)
                        self.pdh.PdhGetFormattedCounterArrayW(self.hGPUCounter, PDH_FMT_DOUBLE, ctypes.byref(bufSize), ctypes.byref(itemCount), None)
                        if bufSize.value > 0:
                            buf = ctypes.create_string_buffer(bufSize.value)
                            if self.pdh.PdhGetFormattedCounterArrayW(self.hGPUCounter, PDH_FMT_DOUBLE, ctypes.byref(bufSize), ctypes.byref(itemCount), buf) == 0:
                                items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
                                luid_3d_totals = {}
                                for i in range(itemCount.value):
                                    v = items[i].FmtValue.doubleValue
                                    if v <= 0:
                                        continue
                                    name = (items[i].szName or "").lower()
                                    if "engtype_3d" in name:
                                        m_luid = re.search(r"luid_(0x[0-9a-f]+_0x[0-9a-f]+)", name)
                                        luid_key = m_luid.group(1) if m_luid else "default"
                                        luid_3d_totals[luid_key] = luid_3d_totals.get(luid_key, 0.0) + v
                                if luid_3d_totals:
                                    # Prefer non-dedicated adapter if multiple LUIDs exist; otherwise sum
                                    igpu_3d_sum = max(luid_3d_totals.values()) if len(luid_3d_totals) == 1 else min(luid_3d_totals.values())
                                    pdh_gpu_read = True

                    if self.hGPUMemCounter:
                        memBufSize = wintypes.DWORD(0)
                        memItemCount = wintypes.DWORD(0)
                        self.pdh.PdhGetFormattedCounterArrayW(self.hGPUMemCounter, PDH_FMT_DOUBLE, ctypes.byref(memBufSize), ctypes.byref(memItemCount), None)
                        if memBufSize.value > 0:
                            memBuf = ctypes.create_string_buffer(memBufSize.value)
                            if self.pdh.PdhGetFormattedCounterArrayW(self.hGPUMemCounter, PDH_FMT_DOUBLE, ctypes.byref(memBufSize), ctypes.byref(memItemCount), memBuf) == 0:
                                memItems = ctypes.cast(memBuf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
                                vram_candidates = []
                                for i in range(memItemCount.value):
                                    mb = int(memItems[i].FmtValue.doubleValue / (1024 * 1024))
                                    if mb > 0:
                                        vram_candidates.append(mb)
                                if vram_candidates:
                                    igpu_vram_used = min(vram_candidates)

                    if self.hCpuTempCounter:
                        tBufSize = wintypes.DWORD(0)
                        tItemCount = wintypes.DWORD(0)
                        self.pdh.PdhGetFormattedCounterArrayW(self.hCpuTempCounter, PDH_FMT_DOUBLE, ctypes.byref(tBufSize), ctypes.byref(tItemCount), None)
                        if tBufSize.value > 0:
                            tBuf = ctypes.create_string_buffer(tBufSize.value)
                            if self.pdh.PdhGetFormattedCounterArrayW(self.hCpuTempCounter, PDH_FMT_DOUBLE, ctypes.byref(tBufSize), ctypes.byref(tItemCount), tBuf) == 0:
                                tItems = ctypes.cast(tBuf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_W))
                                valid_temps = []
                                for i in range(tItemCount.value):
                                    raw_val = tItems[i].FmtValue.doubleValue
                                    c_val = raw_val - 273.15 if raw_val > 150.0 else raw_val
                                    if 15.0 <= c_val <= 115.0:
                                        valid_temps.append(c_val)
                                if valid_temps:
                                    cpu_temp_read = int(round(max(valid_temps)))
                except Exception:
                    pass

        nv_stats = None
        if any(g.get("is_nvidia") for g in self.gpus):
            if self._nvml_ready:
                nv_stats = self._read_nvml_stats()
            elif self._sensor_tick % 2 == 0 and self.nvidia_smi_path:
                try:
                    cmd = [
                        self.nvidia_smi_path,
                        "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                        "--format=csv,noheader,nounits"
                    ]
                    out = subprocess.check_output(
                        cmd,
                        shell=False,
                        text=True,
                        stderr=subprocess.DEVNULL,
                        timeout=0.8,
                        creationflags=CREATE_NO_WINDOW,
                    ).strip()
                    parts = [p.strip() for p in out.splitlines()[0].split(",")]
                    if len(parts) >= 4:
                        nv_stats = (int(parts[0]), int(parts[1]), int(parts[2]), int(parts[3]))
                except Exception:
                    pass

        fps_info = self.fps_engine.get_fps_info()
        fps_val = fps_info.get("fps")

        with self.lock:
            for d in self.drives:
                if d["letter"] in disk_space_updates:
                    tot_gb, us_gb, fr_gb, pct = disk_space_updates[d["letter"]]
                    d["total_gb"] = tot_gb
                    d["used_gb"] = us_gb
                    d["free_gb"] = fr_gb
                    d["capacity_pct"] = pct
                if d["letter"] in disk_active_updates:
                    d["active_time_pct"] = disk_active_updates[d["letter"]]

            for g in self.gpus:
                if g["is_nvidia"]:
                    if nv_stats:
                        g["utilization"], g["vram_used_mb"], g["vram_total_mb"], g["temp_c"] = nv_stats
                elif pdh_gpu_read:
                    g["utilization"] = min(100, int(igpu_3d_sum))
                    if igpu_vram_used > 0:
                        g["vram_used_mb"] = igpu_vram_used

            self.cpu_temp_c = cpu_temp_read
            self.fps_info = fps_info
            self.actual_game_fps = fps_val

    def measure_ping(self) -> int:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(0.6)
                t0 = time.perf_counter()
                s.connect(("1.1.1.1", 53))
                return int((time.perf_counter() - t0) * 1000)
        except Exception:
            return -1

    def query_top_processes(self, limit=5) -> list:
        cb = wintypes.DWORD(2048 * ctypes.sizeof(wintypes.DWORD))
        pids = (wintypes.DWORD * 2048)()
        bytes_ret = wintypes.DWORD()

        if not _psapi.EnumProcesses(pids, cb, ctypes.byref(bytes_ret)):
            return []

        num = bytes_ret.value // ctypes.sizeof(wintypes.DWORD)
        procs = []

        for i in range(num):
            pid = pids[i]
            if pid <= 4:
                continue
            h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED | PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
            if not h:
                continue

            try:
                name_buf = ctypes.create_unicode_buffer(260)
                size = wintypes.DWORD(260)
                if _kernel32.QueryFullProcessImageNameW(h, 0, name_buf, ctypes.byref(size)):
                    exe = name_buf.value.split('\\')[-1]
                else:
                    exe = f"PID {pid}"

                pmc = PROCESS_MEMORY_COUNTERS()
                pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS)
                if _psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), ctypes.sizeof(pmc)):
                    mb = pmc.WorkingSetSize / (1024 * 1024)
                    if mb > 15:
                        procs.append({"name": exe, "ram_mb": mb, "pid": pid})
            finally:
                _kernel32.CloseHandle(h)

        procs.sort(key=lambda x: x["ram_mb"], reverse=True)
        return procs[:limit]

    def update_metrics(self):
        cpu = self.calculate_cpu_usage()
        ram = self.mem_manager.get_ram_info()
        self.update_hardware_sensors()

        if self.collect_top_processes or not self.top_processes:
            if self._sensor_tick % 3 == 0 or not self.top_processes:
                top = self.query_top_processes(5)
            else:
                top = self.top_processes
        else:
            top = self.top_processes
        self._sensor_tick += 1

        with self.lock:
            self.cpu_usage = cpu
            self.ram_info = ram
            self.top_processes = top

    def start_polling(self, interval=1.0):
        self.running = True
        self.fps_engine.start()
        with self.lock:
            self.fps_info = self.fps_engine.get_fps_info()

        def _worker():
            while self.running:
                self.update_metrics()
                time.sleep(interval)

        def _ping_worker():
            while self.running:
                p = self.measure_ping()
                with self.lock:
                    self.ping_ms = p
                for _ in range(30):
                    if not self.running:
                        break
                    time.sleep(0.1)

        threading.Thread(target=_worker, daemon=True).start()
        threading.Thread(target=_ping_worker, daemon=True).start()

    def stop_polling(self):
        self.running = False
        self.fps_engine.stop()
        if self._nvml_ready and self._nvml:
            try:
                self._nvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml_ready = False
        with self._pdh_lock:
            if self.pdh_available and self.hQuery:
                try:
                    self.pdh.PdhCloseQuery(self.hQuery)
                except Exception:
                    pass
                self.hQuery = wintypes.HANDLE()
                self.pdh_available = False

    def get_snapshot(self) -> dict:
        with self.lock:
            sel_gpu = self.gpus[self.selected_gpu_index] if self.selected_gpu_index < len(self.gpus) else (self.gpus[0] if self.gpus else {})
            sel_disk = self.drives[self.selected_disk_index] if self.selected_disk_index < len(self.drives) else (self.drives[0] if self.drives else {})
            sel_mon = self.attached_monitors[self.selected_monitor_index] if self.selected_monitor_index < len(self.attached_monitors) else (self.attached_monitors[0] if self.attached_monitors else {})

            return {
                "cpu_percent": self.cpu_usage,
                "cpu_temp_c": self.cpu_temp_c,
                "ram": dict(self.ram_info),
                "gpus": [dict(g) for g in self.gpus],
                "active_gpu": dict(sel_gpu),
                "drives": [dict(d) for d in self.drives],
                "active_disk": dict(sel_disk),
                "monitors": [dict(m) for m in self.attached_monitors],
                "active_monitor": dict(sel_mon),
                "display_hz": sel_mon.get("refresh_rate", 60),
                "actual_game_fps": self.actual_game_fps,
                "fps_info": dict(self.fps_info),
                "ping_ms": self.ping_ms,
                "top_processes": [dict(p) for p in self.top_processes]
            }
