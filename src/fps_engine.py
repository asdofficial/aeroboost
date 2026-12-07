"""
AeroBoost - Native Windows ETW (PresentMon-style) & RTSS v2 FPS Engine
Zero DLL injection, 100% anti-cheat safe (no hooks into game processes).
Reads kernel/DXGI present events directly via Windows Event Tracing (ETW)
when running as Administrator, with upgraded RTSS Shared Memory v2 fallback.
"""
import atexit
import collections
import ctypes
from ctypes import wintypes
import os
import threading
import time

# ---------------------------------------------------------------------------
# Win32 / ETW Constants
# ---------------------------------------------------------------------------
SESSION_NAME = "AeroBoost_FPS_ETW"

WNODE_FLAG_TRACED_GUID = 0x00020000
EVENT_TRACE_REAL_TIME_MODE = 0x00000100
EVENT_TRACE_CONTROL_STOP = 1
EVENT_CONTROL_CODE_ENABLE_PROVIDER = 1
TRACE_LEVEL_INFORMATION = 4

PROCESS_TRACE_MODE_REAL_TIME = 0x00000100
PROCESS_TRACE_MODE_EVENT_RECORD = 0x10000000
INVALID_PROCESSTRACE_HANDLE = ctypes.c_uint64(-1).value

ERROR_SUCCESS = 0
ERROR_ACCESS_DENIED = 5
ERROR_ALREADY_EXISTS = 183
ERROR_WMI_INSTANCE_NOT_FOUND = 4201

FILE_MAP_READ = 0x0004
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

# DXGI Present Event IDs (Microsoft-Windows-DXGI)
DXGI_PRESENT_EVENT_IDS = {42, 55, 64}
# DxgKrnl Present Event ID (DX9 / OpenGL / Vulkan fallback)
DXGKRNL_PRESENT_EVENT_IDS = {184}

IGNORED_PROCESS_NAMES = {
    "dwm.exe",
    "explorer.exe",
    "aeroboost.exe",
    "searchhost.exe",
    "shellexperiencehost.exe",
    "startmenuexperiencehost.exe",
    "textinputhost.exe",
    "applicationframehost.exe",
    "lockapp.exe",
    "taskmgr.exe",
    "system",
    "idle",
    # Browsers & WebViews (prevent 165Hz compositor/browser FPS flip-flopping)
    "chrome.exe",
    "msedge.exe",
    "msedgewebview2.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "vivaldi.exe",
    "arc.exe",
    # Chat, media, launchers & overlays
    "discord.exe",
    "spotify.exe",
    "whatsapp.root.exe",
    "telegram.exe",
    "steamwebhelper.exe",
    "epicwebhelper.exe",
    # Editors, terminals, recording & GPU/audio helpers
    "code.exe",
    "antigravity.exe",
    "windowsterminal.exe",
    "openconsole.exe",
    "obs64.exe",
    "radeonsoftware.exe",
    "nvcontainer.exe",
    "nvidia share.exe",
    "nvidia overlay.exe",
    "nahimic3.exe",
    "rtss.exe",
    "electron.exe",
}

try:
    from src.core_optimizer import POPULAR_GAMES as _POPULAR_GAMES
except ImportError:
    _POPULAR_GAMES = set()

KNOWN_GAME_EXES = {g.lower() for g in _POPULAR_GAMES}


# ---------------------------------------------------------------------------
# Win32 / ETW Structures (64-bit safe)
# ---------------------------------------------------------------------------
class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


DXGI_PROVIDER_GUID = GUID(
    0xCA11C036, 0x0102, 0x4A2D,
    (ctypes.c_ubyte * 8)(0xA6, 0xAD, 0xF0, 0x3C, 0xFE, 0xD5, 0xD3, 0xC9)
)
DXGKRNL_PROVIDER_GUID = GUID(
    0x802EC45A, 0x1E99, 0x4B83,
    (ctypes.c_ubyte * 8)(0x99, 0x20, 0x87, 0xC9, 0x82, 0x77, 0xBA, 0x9D)
)
SESSION_GUID = GUID(
    0xA3B00571, 0xF951, 0x4E8A,
    (ctypes.c_ubyte * 8)(0x91, 0x22, 0x4C, 0x3D, 0xE8, 0x9F, 0x10, 0x01)
)


class WNODE_HEADER(ctypes.Structure):
    _fields_ = [
        ("BufferSize", wintypes.ULONG),
        ("ProviderId", wintypes.ULONG),
        ("HistoricalContext", ctypes.c_uint64),
        ("TimeStamp", ctypes.c_int64),
        ("Guid", GUID),
        ("ClientContext", wintypes.ULONG),
        ("Flags", wintypes.ULONG),
    ]


class EVENT_TRACE_PROPERTIES(ctypes.Structure):
    _fields_ = [
        ("Wnode", WNODE_HEADER),
        ("BufferSize", wintypes.ULONG),
        ("MinimumBuffers", wintypes.ULONG),
        ("MaximumBuffers", wintypes.ULONG),
        ("MaximumFileSize", wintypes.ULONG),
        ("LogFileMode", wintypes.ULONG),
        ("FlushTimer", wintypes.ULONG),
        ("EnableFlags", wintypes.ULONG),
        ("AgeLimit", wintypes.LONG),
        ("NumberOfBuffers", wintypes.ULONG),
        ("FreeBuffers", wintypes.ULONG),
        ("EventsLost", wintypes.ULONG),
        ("BuffersWritten", wintypes.ULONG),
        ("LogBuffersLost", wintypes.ULONG),
        ("RealTimeBuffersLost", wintypes.ULONG),
        ("LoggerThreadId", wintypes.HANDLE),
        ("LogFileNameOffset", wintypes.ULONG),
        ("LoggerNameOffset", wintypes.ULONG),
        ("LoggerNameBuf", ctypes.c_wchar * 256),
    ]


class EVENT_DESCRIPTOR(ctypes.Structure):
    _fields_ = [
        ("Id", wintypes.WORD),
        ("Version", ctypes.c_ubyte),
        ("Channel", ctypes.c_ubyte),
        ("Level", ctypes.c_ubyte),
        ("Opcode", ctypes.c_ubyte),
        ("Task", wintypes.WORD),
        ("Keyword", ctypes.c_uint64),
    ]


class EVENT_HEADER(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.WORD),
        ("HeaderType", wintypes.WORD),
        ("Flags", wintypes.WORD),
        ("EventProperty", wintypes.WORD),
        ("ThreadId", wintypes.ULONG),
        ("ProcessId", wintypes.ULONG),
        ("TimeStamp", ctypes.c_int64),
        ("ProviderId", GUID),
        ("EventDescriptor", EVENT_DESCRIPTOR),
        ("KernelTime", wintypes.ULONG),
        ("UserTime", wintypes.ULONG),
        ("ActivityId", GUID),
    ]


class ETW_BUFFER_CONTEXT(ctypes.Structure):
    _fields_ = [
        ("ProcessorNumber", ctypes.c_ubyte),
        ("Alignment", ctypes.c_ubyte),
        ("LoggerId", wintypes.WORD),
    ]


class EVENT_RECORD(ctypes.Structure):
    _fields_ = [
        ("EventHeader", EVENT_HEADER),
        ("BufferContext", ETW_BUFFER_CONTEXT),
        ("ExtendedDataCount", wintypes.WORD),
        ("UserDataLength", wintypes.WORD),
        ("ExtendedData", ctypes.c_void_p),
        ("UserData", ctypes.c_void_p),
        ("UserContext", ctypes.c_void_p),
    ]


class EVENT_TRACE_HEADER(ctypes.Structure):
    _fields_ = [
        ("Size", wintypes.WORD),
        ("FieldTypeFlags", wintypes.WORD),
        ("Type", ctypes.c_ubyte),
        ("Level", ctypes.c_ubyte),
        ("Version", wintypes.WORD),
        ("ThreadId", wintypes.ULONG),
        ("ProcessId", wintypes.ULONG),
        ("TimeStamp", ctypes.c_int64),
        ("Guid", GUID),
        ("ClientContext", wintypes.ULONG),
        ("Flags", wintypes.ULONG),
    ]


class EVENT_TRACE(ctypes.Structure):
    _fields_ = [
        ("Header", EVENT_TRACE_HEADER),
        ("InstanceId", wintypes.ULONG),
        ("ParentInstanceId", wintypes.ULONG),
        ("ParentGuid", GUID),
        ("MofData", ctypes.c_void_p),
        ("MofLength", wintypes.ULONG),
        ("ClientContext", wintypes.ULONG),
    ]


class SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wintypes.WORD),
        ("wMonth", wintypes.WORD),
        ("wDayOfWeek", wintypes.WORD),
        ("wDay", wintypes.WORD),
        ("wHour", wintypes.WORD),
        ("wMinute", wintypes.WORD),
        ("wSecond", wintypes.WORD),
        ("wMilliseconds", wintypes.WORD),
    ]


class TIME_ZONE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("Bias", wintypes.LONG),
        ("StandardName", ctypes.c_wchar * 32),
        ("StandardDate", SYSTEMTIME),
        ("StandardBias", wintypes.LONG),
        ("DaylightName", ctypes.c_wchar * 32),
        ("DaylightDate", SYSTEMTIME),
        ("DaylightBias", wintypes.LONG),
    ]


class TRACE_LOGFILE_HEADER(ctypes.Structure):
    _fields_ = [
        ("BufferSize", wintypes.ULONG),
        ("Version", wintypes.ULONG),
        ("ProviderVersion", wintypes.ULONG),
        ("NumberOfProcessors", wintypes.ULONG),
        ("EndTime", ctypes.c_int64),
        ("TimerResolution", wintypes.ULONG),
        ("MaximumFileSize", wintypes.ULONG),
        ("LogFileMode", wintypes.ULONG),
        ("BuffersWritten", wintypes.ULONG),
        ("LogInstanceGuid", GUID),
        ("LoggerName", wintypes.LPWSTR),
        ("LogFileName", wintypes.LPWSTR),
        ("TimeZone", TIME_ZONE_INFORMATION),
        ("BootTime", ctypes.c_int64),
        ("PerfFreq", ctypes.c_int64),
        ("StartTime", ctypes.c_int64),
        ("ReservedFlags", wintypes.ULONG),
        ("BuffersLost", wintypes.ULONG),
    ]


EVENT_RECORD_CALLBACK = ctypes.WINFUNCTYPE(None, ctypes.POINTER(EVENT_RECORD))
BUFFER_CALLBACK = ctypes.WINFUNCTYPE(wintypes.ULONG, ctypes.c_void_p)


class EVENT_TRACE_LOGFILEW(ctypes.Structure):
    _fields_ = [
        ("LogFileName", wintypes.LPWSTR),
        ("LoggerName", wintypes.LPWSTR),
        ("CurrentTime", ctypes.c_int64),
        ("BuffersRead", wintypes.ULONG),
        ("ProcessTraceMode", wintypes.ULONG),
        ("CurrentEvent", EVENT_TRACE),
        ("LogfileHeader", TRACE_LOGFILE_HEADER),
        ("BufferCallback", BUFFER_CALLBACK),
        ("BufferSize", wintypes.ULONG),
        ("Filled", wintypes.ULONG),
        ("EventsLost", wintypes.ULONG),
        ("EventRecordCallback", EVENT_RECORD_CALLBACK),
        ("IsKernelTrace", wintypes.ULONG),
        ("Context", ctypes.c_void_p),
    ]


# Configure 64-bit Win32 / Advapi32 signatures
_advapi32 = ctypes.windll.advapi32
_kernel32 = ctypes.windll.kernel32
_user32 = ctypes.windll.user32

_advapi32.StartTraceW.argtypes = [
    ctypes.POINTER(ctypes.c_uint64), wintypes.LPCWSTR, ctypes.POINTER(EVENT_TRACE_PROPERTIES)
]
_advapi32.StartTraceW.restype = wintypes.ULONG

_advapi32.ControlTraceW.argtypes = [
    ctypes.c_uint64, wintypes.LPCWSTR, ctypes.POINTER(EVENT_TRACE_PROPERTIES), wintypes.ULONG
]
_advapi32.ControlTraceW.restype = wintypes.ULONG

_advapi32.EnableTraceEx2.argtypes = [
    ctypes.c_uint64, ctypes.POINTER(GUID), wintypes.ULONG, ctypes.c_ubyte,
    ctypes.c_uint64, ctypes.c_uint64, wintypes.ULONG, ctypes.c_void_p
]
_advapi32.EnableTraceEx2.restype = wintypes.ULONG

_advapi32.OpenTraceW.argtypes = [ctypes.POINTER(EVENT_TRACE_LOGFILEW)]
_advapi32.OpenTraceW.restype = ctypes.c_uint64

_advapi32.ProcessTrace.argtypes = [
    ctypes.POINTER(ctypes.c_uint64), wintypes.ULONG, ctypes.c_void_p, ctypes.c_void_p
]
_advapi32.ProcessTrace.restype = wintypes.ULONG

_advapi32.CloseTrace.argtypes = [ctypes.c_uint64]
_advapi32.CloseTrace.restype = wintypes.ULONG

_kernel32.QueryPerformanceFrequency.argtypes = [ctypes.POINTER(ctypes.c_int64)]
_kernel32.QueryPerformanceFrequency.restype = wintypes.BOOL

_kernel32.QueryPerformanceCounter.argtypes = [ctypes.POINTER(ctypes.c_int64)]
_kernel32.QueryPerformanceCounter.restype = wintypes.BOOL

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

_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND

_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD


# ---------------------------------------------------------------------------
# Pure Math Helpers (unit-tested)
# ---------------------------------------------------------------------------
def compute_fps_metrics(timestamps, qpc_freq: int, now_qpc: int, window_sec: float = 1.5):
    """
    Compute FPS, average frametime (ms), and 1% Low FPS from QPC timestamps.
    Returns (fps, avg_ft_ms, fps_1pct_low) or None if insufficient recent frames.
    """
    if not timestamps or qpc_freq <= 0:
        return None

    cutoff = now_qpc - int(window_sec * qpc_freq)
    recent = [t for t in timestamps if t >= cutoff]
    if len(recent) < 2:
        return None

    recent.sort()
    deltas_ms = []
    for i in range(1, len(recent)):
        dt_ms = (recent[i] - recent[i - 1]) * 1000.0 / qpc_freq
        if 0.05 <= dt_ms <= 1000.0:
            deltas_ms.append(dt_ms)

    if not deltas_ms:
        return None

    avg_ft = sum(deltas_ms) / len(deltas_ms)
    fps = max(1, round(1000.0 / avg_ft))

    sorted_desc = sorted(deltas_ms, reverse=True)
    worst_count = max(1, int(len(sorted_desc) * 0.01))
    worst_1pct_avg = sum(sorted_desc[:worst_count]) / worst_count
    fps_1pct_low = max(1, round(1000.0 / worst_1pct_avg))

    return fps, round(avg_ft, 2), fps_1pct_low


def compute_rtss_fps_from_entry(dw_time0: int, dw_time1: int, dw_frames: int, dw_frame_time: int):
    """
    Compute exact FPS and frametime (ms) from RTSS v2 app entry fields.
    Returns (fps, frametime_ms) or None.
    """
    if dw_time1 > dw_time0 and dw_frames > 0:
        ft_ms = (dw_time1 - dw_time0) / float(dw_frames)
        if 0.05 <= ft_ms <= 2000.0:
            return max(1, round(1000.0 / ft_ms)), round(ft_ms, 2)
    if dw_frame_time > 0:
        ft_ms = dw_frame_time / 1000.0
        if 0.05 <= ft_ms <= 2000.0:
            return max(1, round(1000.0 / ft_ms)), round(ft_ms, 2)
    return None


def select_target_fps_pid(
    candidates: dict,
    pid_names: dict,
    fg_pid: int,
    locked_pid,
    now_qpc: int,
    qpc_freq: int,
    ignored_names=IGNORED_PROCESS_NAMES,
    known_games=KNOWN_GAME_EXES,
    lock_ttl_sec: float = 2.5,
) -> list:
    """
    Order candidate PIDs for FPS reporting:
    1. Exclude ignored non-game processes (browsers, WebViews, overlays, system shells).
    2. Prefer active foreground PID if it emitted recent frames.
    3. Otherwise keep sticky locked_pid if still emitting frames within lock_ttl_sec.
    4. Otherwise prefer known game executables, then remaining active processes by frame activity.
    """
    valid = {
        pid: ts for pid, ts in candidates.items()
        if ts and pid_names.get(pid, "").lower() not in ignored_names
    }
    if not valid:
        return []

    ttl_cutoff = now_qpc - int(lock_ttl_sec * max(1, qpc_freq))
    ordered = []
    seen = set()

    if fg_pid in valid and valid[fg_pid][-1] >= ttl_cutoff:
        ordered.append(fg_pid)
        seen.add(fg_pid)

    if locked_pid in valid and locked_pid not in seen and valid[locked_pid][-1] >= ttl_cutoff:
        ordered.append(locked_pid)
        seen.add(locked_pid)

    remaining = [p for p in valid if p not in seen]
    known_rem = sorted(
        (p for p in remaining if pid_names.get(p, "").lower() in known_games),
        key=lambda p: valid[p][-1],
        reverse=True,
    )
    ordered.extend(known_rem)
    seen.update(known_rem)

    other_rem = sorted(
        (p for p in remaining if p not in seen),
        key=lambda p: (sum(1 for t in valid[p] if t >= ttl_cutoff), valid[p][-1]),
        reverse=True,
    )
    ordered.extend(other_rem)
    return ordered


def _build_session_properties() -> EVENT_TRACE_PROPERTIES:
    props = EVENT_TRACE_PROPERTIES()
    props.Wnode.BufferSize = ctypes.sizeof(EVENT_TRACE_PROPERTIES)
    props.Wnode.Flags = WNODE_FLAG_TRACED_GUID
    props.Wnode.ClientContext = 1  # QPC timestamps
    props.Wnode.Guid = SESSION_GUID
    props.BufferSize = 64  # KB
    props.MinimumBuffers = 4
    props.MaximumBuffers = 32
    props.LogFileMode = EVENT_TRACE_REAL_TIME_MODE
    props.FlushTimer = 1
    props.LoggerNameOffset = EVENT_TRACE_PROPERTIES.LoggerNameBuf.offset
    props.LoggerNameBuf = SESSION_NAME
    return props


class FPSEngine:
    """
    Unified FPS & Frametime engine:
    1. Native Windows ETW (Microsoft-Windows-DXGI + DxgKrnl) - works on any DX11/12/Vulkan/GL game.
    2. RTSS Shared Memory v2 fallback - works even without Admin if RTSS is running.
    3. Clear diagnostic state when neither is available.
    """
    def __init__(self):
        self._lock = threading.Lock()
        self._dxgi_frames = {}     # pid -> deque[qpc]
        self._dxgkrnl_frames = {}  # pid -> deque[qpc]
        self._pid_names = {}       # pid -> exe basename
        self._own_pid = os.getpid()
        self._locked_pid = None

        freq = ctypes.c_int64()
        _kernel32.QueryPerformanceFrequency(ctypes.byref(freq))
        self.qpc_freq = freq.value or 10_000_000

        self._session_handle = ctypes.c_uint64(0)
        self._trace_handle = ctypes.c_uint64(INVALID_PROCESSTRACE_HANDLE)
        self._thread = None
        self._running = False
        self._event_cb_ref = None
        self._buffer_cb_ref = None

        self.etw_state = "STOPPED"   # STOPPED, ACTIVE, NEED_ADMIN, ERROR
        self.etw_error_code = 0

        atexit.register(self.stop)

    def _get_exe_name(self, pid: int) -> str:
        if pid in self._pid_names:
            return self._pid_names[pid]
        name = f"PID {pid}"
        h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            try:
                buf = ctypes.create_unicode_buffer(260)
                sz = wintypes.DWORD(260)
                if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                    name = buf.value.split("\\")[-1]
            finally:
                _kernel32.CloseHandle(h)
        self._pid_names[pid] = name
        return name

    @staticmethod
    def _get_foreground_pid() -> int:
        try:
            hwnd = _user32.GetForegroundWindow()
            if hwnd:
                pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                return pid.value
        except Exception:
            pass
        return 0

    @staticmethod
    def _guid_equals(g1: GUID, g2: GUID) -> bool:
        return (
            g1.Data1 == g2.Data1
            and g1.Data2 == g2.Data2
            and g1.Data3 == g2.Data3
            and bytes(g1.Data4) == bytes(g2.Data4)
        )

    def _on_etw_event(self, p_record):
        if not self._running or not p_record:
            return
        try:
            rec = p_record.contents
            hdr = rec.EventHeader
            pid = hdr.ProcessId
            if pid <= 4 or pid == self._own_pid:
                return

            eid = hdr.EventDescriptor.Id
            prov = hdr.ProviderId
            ts = hdr.TimeStamp
            if ts <= 0:
                return

            if eid in DXGI_PRESENT_EVENT_IDS and self._guid_equals(prov, DXGI_PROVIDER_GUID):
                with self._lock:
                    dq = self._dxgi_frames.get(pid)
                    if dq is None:
                        dq = collections.deque(maxlen=400)
                        self._dxgi_frames[pid] = dq
                    dq.append(ts)
            elif eid in DXGKRNL_PRESENT_EVENT_IDS and self._guid_equals(prov, DXGKRNL_PROVIDER_GUID):
                with self._lock:
                    dq = self._dxgkrnl_frames.get(pid)
                    if dq is None:
                        dq = collections.deque(maxlen=400)
                        self._dxgkrnl_frames[pid] = dq
                    dq.append(ts)
        except Exception:
            pass

    def _on_etw_buffer(self, _p_logfile) -> int:
        return 1 if self._running else 0

    def start(self) -> bool:
        """Start real-time ETW trace session (requires Administrator privileges)."""
        if self._running:
            return self.etw_state == "ACTIVE"

        # Clean up any stale session from a previous crash
        stop_props = _build_session_properties()
        _advapi32.ControlTraceW(0, SESSION_NAME, ctypes.byref(stop_props), EVENT_TRACE_CONTROL_STOP)

        props = _build_session_properties()
        h_session = ctypes.c_uint64(0)
        err = _advapi32.StartTraceW(ctypes.byref(h_session), SESSION_NAME, ctypes.byref(props))

        if err == ERROR_ACCESS_DENIED:
            self.etw_state = "NEED_ADMIN"
            self.etw_error_code = err
            return False
        if err != ERROR_SUCCESS:
            self.etw_state = "ERROR"
            self.etw_error_code = err
            return False

        self._session_handle = h_session

        # Enable Microsoft-Windows-DXGI (Events keyword 0x2)
        err_dxgi = _advapi32.EnableTraceEx2(
            self._session_handle,
            ctypes.byref(DXGI_PROVIDER_GUID),
            EVENT_CONTROL_CODE_ENABLE_PROVIDER,
            TRACE_LEVEL_INFORMATION,
            0x2,
            0,
            0,
            None,
        )
        # Enable Microsoft-Windows-DxgKrnl (Base keyword 0x1) for DX9/OGL/Vulkan
        _advapi32.EnableTraceEx2(
            self._session_handle,
            ctypes.byref(DXGKRNL_PROVIDER_GUID),
            EVENT_CONTROL_CODE_ENABLE_PROVIDER,
            TRACE_LEVEL_INFORMATION,
            0x1,
            0,
            0,
            None,
        )

        if err_dxgi != ERROR_SUCCESS:
            self.etw_state = "ERROR"
            self.etw_error_code = err_dxgi
            self.stop()
            return False

        self._event_cb_ref = EVENT_RECORD_CALLBACK(self._on_etw_event)
        self._buffer_cb_ref = BUFFER_CALLBACK(self._on_etw_buffer)

        logfile = EVENT_TRACE_LOGFILEW()
        logfile.LoggerName = SESSION_NAME
        logfile.ProcessTraceMode = PROCESS_TRACE_MODE_REAL_TIME | PROCESS_TRACE_MODE_EVENT_RECORD
        logfile.EventRecordCallback = self._event_cb_ref
        logfile.BufferCallback = self._buffer_cb_ref

        h_trace = _advapi32.OpenTraceW(ctypes.byref(logfile))
        if h_trace == INVALID_PROCESSTRACE_HANDLE:
            self.etw_state = "ERROR"
            self.etw_error_code = ctypes.GetLastError()
            self.stop()
            return False

        self._trace_handle = ctypes.c_uint64(h_trace)
        self._running = True
        self.etw_state = "ACTIVE"
        self.etw_error_code = 0

        def _consume():
            arr = (ctypes.c_uint64 * 1)(self._trace_handle.value)
            _advapi32.ProcessTrace(arr, 1, None, None)

        self._thread = threading.Thread(target=_consume, daemon=True)
        self._thread.start()
        return True

    def stop(self):
        """Stop ETW consumer and tear down kernel trace session cleanly."""
        self._running = False
        if self._trace_handle.value != INVALID_PROCESSTRACE_HANDLE:
            try:
                _advapi32.CloseTrace(self._trace_handle.value)
            except Exception:
                pass
            self._trace_handle = ctypes.c_uint64(INVALID_PROCESSTRACE_HANDLE)

        if self._session_handle.value != 0:
            try:
                props = _build_session_properties()
                _advapi32.ControlTraceW(
                    self._session_handle.value, SESSION_NAME, ctypes.byref(props), EVENT_TRACE_CONTROL_STOP
                )
            except Exception:
                pass
            self._session_handle = ctypes.c_uint64(0)

        if self.etw_state == "ACTIVE":
            self.etw_state = "STOPPED"

    def _query_etw_fps(self):
        """Evaluate live ETW frame queues and pick the active game process."""
        if self.etw_state != "ACTIVE":
            return None

        now_qpc_c = ctypes.c_int64()
        _kernel32.QueryPerformanceCounter(ctypes.byref(now_qpc_c))
        now_qpc = now_qpc_c.value

        with self._lock:
            # Snapshot candidate PIDs (prefer DXGI over DxgKrnl per PID)
            all_pids = set(self._dxgi_frames.keys()) | set(self._dxgkrnl_frames.keys())
            candidates = {}
            stale_cutoff = now_qpc - int(5.0 * self.qpc_freq)
            for pid in list(all_pids):
                dq_dxgi = self._dxgi_frames.get(pid)
                dq_k = self._dxgkrnl_frames.get(pid)
                ts_list = list(dq_dxgi) if (dq_dxgi and len(dq_dxgi) >= 2 and dq_dxgi[-1] >= stale_cutoff) else (
                    list(dq_k) if (dq_k and len(dq_k) >= 2) else []
                )
                if not ts_list or ts_list[-1] < stale_cutoff:
                    self._dxgi_frames.pop(pid, None)
                    self._dxgkrnl_frames.pop(pid, None)
                    continue
                candidates[pid] = ts_list

        if not candidates:
            self._locked_pid = None
            return None

        fg_pid = self._get_foreground_pid()
        pid_names = {pid: self._get_exe_name(pid) for pid in candidates}
        ordered_pids = select_target_fps_pid(
            candidates, pid_names, fg_pid, self._locked_pid, now_qpc, self.qpc_freq
        )

        for pid in ordered_pids:
            exe = pid_names[pid]
            metrics = compute_fps_metrics(candidates[pid], self.qpc_freq, now_qpc)
            if metrics:
                self._locked_pid = pid
                fps, ft_ms, fps_1pct = metrics
                return {
                    "fps": fps,
                    "frametime_ms": ft_ms,
                    "fps_1pct_low": fps_1pct,
                    "process_name": exe,
                }
        self._locked_pid = None
        return None

    def query_rtss_fps(self):
        """Read actual in-game FPS from RTSS Shared Memory v2 safely on 64-bit Windows."""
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

            if not (32 <= app_arr_offset <= 65536) or not (284 <= app_entry_size <= 4096) or app_arr_size == 0 or app_arr_size > 256:
                return None

            fg_pid = self._get_foreground_pid()
            best = None
            for idx in range(app_arr_size):
                entry_ptr = pBuf + app_arr_offset + (idx * app_entry_size)
                pid = ctypes.c_uint32.from_address(entry_ptr).value
                if pid == 0:
                    continue
                dw_time0 = ctypes.c_uint32.from_address(entry_ptr + 268).value
                dw_time1 = ctypes.c_uint32.from_address(entry_ptr + 272).value
                dw_frames = ctypes.c_uint32.from_address(entry_ptr + 276).value
                dw_frame_time = ctypes.c_uint32.from_address(entry_ptr + 280).value

                res = compute_rtss_fps_from_entry(dw_time0, dw_time1, dw_frames, dw_frame_time)
                if res:
                    fps, ft_ms = res
                    exe = self._get_exe_name(pid)
                    if exe.lower() in IGNORED_PROCESS_NAMES:
                        continue
                    item = {"fps": fps, "frametime_ms": ft_ms, "process_name": exe}
                    if pid == fg_pid:
                        return item
                    if best is None:
                        best = item
            return best
        except Exception:
            pass
        finally:
            if pBuf:
                _kernel32.UnmapViewOfFile(pBuf)
            _kernel32.CloseHandle(hMap)
        return None

    def get_fps_info(self) -> dict:
        """
        Return structured FPS telemetry + clear diagnostic status:
        status in {'LIVE', 'STANDBY', 'NEED_ADMIN', 'ERROR'}
        """
        etw_hit = self._query_etw_fps()
        if etw_hit:
            return {
                "fps": etw_hit["fps"],
                "frametime_ms": etw_hit["frametime_ms"],
                "fps_1pct_low": etw_hit["fps_1pct_low"],
                "source": "ETW",
                "status": "LIVE",
                "process_name": etw_hit["process_name"],
                "reason": f"Live FPS • {etw_hit['process_name']} • {etw_hit['frametime_ms']:.1f} ms",
            }

        rtss_hit = self.query_rtss_fps()
        if rtss_hit:
            return {
                "fps": rtss_hit["fps"],
                "frametime_ms": rtss_hit["frametime_ms"],
                "fps_1pct_low": None,
                "source": "RTSS",
                "status": "LIVE",
                "process_name": rtss_hit["process_name"],
                "reason": f"Live FPS • {rtss_hit['process_name']} • {rtss_hit['frametime_ms']:.1f} ms",
            }

        if self.etw_state == "ACTIVE":
            return {
                "fps": None,
                "frametime_ms": None,
                "fps_1pct_low": None,
                "source": "ETW",
                "status": "STANDBY",
                "process_name": "",
                "reason": "Game FPS sensor ready — launch a game to view live FPS",
            }

        if self.etw_state == "NEED_ADMIN":
            return {
                "fps": None,
                "frametime_ms": None,
                "fps_1pct_low": None,
                "source": "NONE",
                "status": "NEED_ADMIN",
                "process_name": "",
                "reason": "Run as Admin to enable live in-game FPS",
            }

        return {
            "fps": None,
            "frametime_ms": None,
            "fps_1pct_low": None,
            "source": "NONE",
            "status": "ERROR",
            "process_name": "",
            "reason": f"FPS sensor unavailable (code {self.etw_error_code}) — try Run as Admin",
        }
