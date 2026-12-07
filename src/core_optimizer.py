"""
AeroBoost - Core Optimizer and State Restoration Engine
Safe, Non-Destructive System Tuning with Dynamic Power Scheme Selection & Auto Restoration
"""
import atexit
import ctypes
from ctypes import wintypes
import json
import os
import re
import subprocess
import threading
import winreg
from src.config import STATE_BACKUP_FILE

# Win32 Constants
HIGH_PRIORITY_CLASS = 0x00000080
NORMAL_PRIORITY_CLASS = 0x00000020
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_INFORMATION = 0x0400
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

GUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
BRACED_OR_PLAIN_GUID_RE = re.compile(
    r"^\{?[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\}?$"
)
POWER_SCHEME_LINE_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})\s+\((.+?)\)\s*(\*?)\s*$",
    re.MULTILINE,
)

ALLOWED_REG_STATIC = {
    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile": {
        "NetworkThrottlingIndex",
        "SystemResponsiveness",
    },
    r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games": {
        "GPU Priority",
        "Priority",
        "Scheduling Category",
    },
}
TCP_IFACE_PREFIX = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces" + "\\"
ALLOWED_TCP_VALUES = {"TcpAckFrequency", "TCPNoDelay"}

PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION = 0x4
ProcessPowerThrottling = 4


class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [
        ("Version", wintypes.ULONG),
        ("ControlMask", wintypes.ULONG),
        ("StateMask", wintypes.ULONG),
    ]


# Configure 64-bit Win32 signatures
_kernel32 = ctypes.windll.kernel32
_psapi = ctypes.windll.psapi
_shell32 = ctypes.windll.shell32
_winmm = ctypes.windll.winmm
_user32 = ctypes.windll.user32

_shell32.IsUserAnAdmin.argtypes = []
_shell32.IsUserAnAdmin.restype = wintypes.BOOL

_winmm.timeBeginPeriod.argtypes = [wintypes.UINT]
_winmm.timeBeginPeriod.restype = wintypes.UINT
_winmm.timeEndPeriod.argtypes = [wintypes.UINT]
_winmm.timeEndPeriod.restype = wintypes.UINT

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.LPWSTR,
    ctypes.POINTER(wintypes.DWORD),
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel32.SetPriorityClass.restype = wintypes.BOOL
_kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
_kernel32.GetPriorityClass.restype = wintypes.DWORD
_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
_kernel32.SetProcessInformation.restype = wintypes.BOOL

_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD

_psapi.EnumProcesses.argtypes = [
    ctypes.POINTER(wintypes.DWORD),
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
_psapi.EnumProcesses.restype = wintypes.BOOL

# Common game executable names to auto-detect and boost
POPULAR_GAMES = {
    "wwz.exe", "worldwarz.exe", "wwz-retail.exe",
    "fortniteclient-win64-shipping.exe", "fortnite.exe",
    "valorant.exe", "valorant-win64-shipping.exe",
    "cs2.exe", "csgo.exe",
    "dota2.exe", "league of legends.exe",
    "r5apex.exe", "apex.exe",
    "overwatch.exe", "gta5.exe", "cyberpunk2077.exe",
    "genshinimpact.exe", "starrail.exe",
    "client-win64-shipping.exe", "wuthering waves.exe", "efootball.exe",
    "minecraft.exe", "javaw.exe",
    "rocketleague.exe", "pubg.exe", "tslgame.exe",
    "rainbowsix.exe", "cod.exe", "modernwarfare.exe"
}


def is_valid_guid(guid: str) -> bool:
    """Validate strict canonical Windows GUID format (no shell metacharacters)."""
    return isinstance(guid, str) and bool(GUID_RE.match(guid.strip()))


def _is_allowed_registry_target(sub_path: str, val_name: str) -> bool:
    """Strict HKLM allowlist for backup/restore to prevent tampered-vault LPE."""
    if not isinstance(sub_path, str) or not isinstance(val_name, str):
        return False
    norm_path = sub_path.strip()
    if norm_path in ALLOWED_REG_STATIC:
        return val_name in ALLOWED_REG_STATIC[norm_path]
    if norm_path.startswith(TCP_IFACE_PREFIX):
        iface_id = norm_path[len(TCP_IFACE_PREFIX):]
        if "\\" not in iface_id and BRACED_OR_PLAIN_GUID_RE.match(iface_id):
            return val_name in ALLOWED_TCP_VALUES
    return False


def _run_silent(args: list, timeout: int = 10) -> subprocess.CompletedProcess:
    """Execute system binary safely without shell=True or visible console window."""
    return subprocess.run(
        args,
        shell=False,
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def is_admin() -> bool:
    """Check if current process has Administrator privileges."""
    try:
        return bool(_shell32.IsUserAnAdmin())
    except Exception:
        return False


def parse_power_schemes_output(out: str) -> list:
    """Parse 'powercfg /list' output across Windows languages and plan names with parens."""
    schemes = []
    if not out:
        return schemes
    for match in POWER_SCHEME_LINE_RE.finditer(out):
        guid = match.group(1).strip()
        name = match.group(2).strip()
        is_active = bool(match.group(3) and "*" in match.group(3))
        if is_valid_guid(guid):
            schemes.append({
                "guid": guid,
                "name": name,
                "is_active": is_active,
            })
    return schemes


def get_available_power_schemes() -> list:
    """
    Parse all existing Windows power schemes via 'powercfg /list'.
    Returns list of dicts: [{'guid': ..., 'name': ..., 'is_active': bool}]
    """
    try:
        res = _run_silent(["powercfg", "/list"], timeout=5)
        if res.returncode == 0:
            return parse_power_schemes_output(res.stdout)
    except Exception:
        pass
    return []


class OptimizerEngine:
    """
    Manages system optimizations with a strict 'Snapshot & Restore' architecture.
    Every setting modified is recorded with its prior value and restored on disable/exit.
    """
    def __init__(self):
        self.is_boosted = False
        self.timer_resolution_active = False
        self.original_power_scheme = None
        self.active_power_scheme = None
        self.selected_target_scheme_guid = "AUTO"  # "AUTO" or custom GUID
        self.registry_backups = {}
        self.boosted_pids = {}  # pid -> original priority class
        self._log_lock = threading.Lock()
        self.logs = []
        self.recovered_unclean_vault = False

        # Load any previous unclean shutdown state if available
        self._load_saved_vault()

        # Register atexit failsafe to guarantee restoration on application exit
        atexit.register(self.safe_revert)

    def log(self, message: str):
        """Append log entry in a thread-safe way."""
        with self._log_lock:
            self.logs.append(message)

    def pop_logs(self) -> list:
        """Atomically drain pending log entries."""
        with self._log_lock:
            if not self.logs:
                return []
            items = list(self.logs)
            self.logs.clear()
            return items

    def _save_vault(self):
        """Persist state backup to disk."""
        data = {
            "is_boosted": self.is_boosted,
            "original_power_scheme": self.original_power_scheme,
            "selected_target_scheme_guid": self.selected_target_scheme_guid,
            "registry_backups": self.registry_backups,
            "timer_resolution_active": self.timer_resolution_active,
        }
        try:
            with open(STATE_BACKUP_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            self.log(f"[WARN] Failed to write vault backup: {e}")

    def _load_saved_vault(self):
        """Load and validate state backup from disk if exists."""
        if not os.path.exists(STATE_BACKUP_FILE):
            return
        try:
            with open(STATE_BACKUP_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict) or not data.get("is_boosted"):
                return

            self.recovered_unclean_vault = True
            self.log("[INFO] Detected previous active session backup in vault.")

            orig_guid = data.get("original_power_scheme")
            if orig_guid:
                if is_valid_guid(orig_guid):
                    self.original_power_scheme = orig_guid.strip()
                else:
                    self.log("[SECURITY] Ignored invalid power scheme GUID in vault.")

            raw_reg = data.get("registry_backups", {})
            if isinstance(raw_reg, dict):
                validated_reg = {}
                for reg_id, item in raw_reg.items():
                    if not isinstance(item, dict):
                        continue
                    sub_path = item.get("sub_path")
                    val_name = item.get("val_name")
                    if not _is_allowed_registry_target(sub_path, val_name):
                        self.log(f"[SECURITY] Ignored unauthorized registry entry in vault: {reg_id}")
                        continue
                    if item.get("exists"):
                        vtype = item.get("type")
                        val = item.get("val")
                        if vtype == winreg.REG_DWORD and not isinstance(val, int):
                            continue
                        if vtype == winreg.REG_SZ and not isinstance(val, str):
                            continue
                        if vtype not in (winreg.REG_DWORD, winreg.REG_SZ):
                            continue
                    validated_reg[reg_id] = item
                self.registry_backups = validated_reg
        except Exception:
            pass

    # -------------------------------------------------------------
    # 1. Timer Resolution (Input Delay Reduction)
    # -------------------------------------------------------------
    def _set_win11_timer_throttling(self, ignore_throttling: bool):
        """Ensure Windows 11 does not throttle 1.0ms timer resolution when minimized."""
        try:
            state = PROCESS_POWER_THROTTLING_STATE(
                Version=PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                ControlMask=PROCESS_POWER_THROTTLING_IGNORE_TIMER_RESOLUTION if ignore_throttling else 0,
                StateMask=0,
            )
            _kernel32.SetProcessInformation(
                _kernel32.GetCurrentProcess(),
                ProcessPowerThrottling,
                ctypes.byref(state),
                ctypes.sizeof(state),
            )
        except Exception:
            pass

    def enable_high_precision_timer(self) -> bool:
        """
        Request 1.0 ms multimedia timer interrupt resolution (default Windows is ~15.6 ms).
        Significantly reduces mouse/keyboard polling jitter and micro-stutters.
        Works without Administrator privileges.
        """
        try:
            self._set_win11_timer_throttling(True)
            res = _winmm.timeBeginPeriod(1)
            if res == 0:  # TIMERR_NOERROR
                self.timer_resolution_active = True
                self.log("[OK] High-Precision Timer (1.0ms resolution) activated.")
                return True
            else:
                self.log(f"[WARN] timeBeginPeriod returned code: {res}")
        except Exception as e:
            self.log(f"[ERROR] Timer resolution error: {e}")
        return False

    def disable_high_precision_timer(self):
        """Restore standard Windows timer resolution."""
        if self.timer_resolution_active:
            try:
                _winmm.timeEndPeriod(1)
                self._set_win11_timer_throttling(False)
                self.timer_resolution_active = False
                self.log("[OK] Timer resolution restored to standard Windows default.")
            except Exception as e:
                self.log(f"[ERROR] Failed to restore timer: {e}")

    # -------------------------------------------------------------
    # 2. Dynamic Power Plan Management (User Choice or Auto)
    # -------------------------------------------------------------
    def get_current_power_scheme(self) -> tuple:
        """Get (GUID, Name) of current active Windows power plan."""
        schemes = get_available_power_schemes()
        for s in schemes:
            if s["is_active"]:
                return s["guid"], s["name"]
        return "381b4222-f694-41f0-9685-ff5bb260df2e", "Balanced"

    def apply_power_scheme(self, target_guid="AUTO") -> bool:
        """
        Saves the current active power plan, then activates either:
        - A user-specified existing power plan (e.g. custom 'Gaming Mode')
        - OR 'AUTO': AeroBoost recommended Ultimate/High Performance
        """
        curr_guid, curr_name = self.get_current_power_scheme()
        if not self.original_power_scheme and is_valid_guid(curr_guid):
            self.original_power_scheme = curr_guid
            self.log(f"[BACKUP] Saved initial power plan: '{curr_name}' ({curr_guid[:8]}...)")

        # Case 1: Specific GUID chosen by user
        if target_guid and target_guid != "AUTO":
            if not is_valid_guid(target_guid):
                self.log("[SECURITY] Rejected invalid target power scheme GUID.")
                return False
            try:
                ret = _run_silent(["powercfg", "/setactive", target_guid.strip()])
                if ret.returncode == 0:
                    self.active_power_scheme = target_guid.strip()
                    schemes = get_available_power_schemes()
                    t_name = next((s["name"] for s in schemes if s["guid"].lower() == target_guid.lower()), "Selected Plan")
                    self.log(f"[OK] Switched to user selected power plan: '{t_name}'.")
                    return True
            except Exception as e:
                self.log(f"[WARN] Failed applying user power plan: {e}")

        # Case 2: AUTO - find or activate Ultimate / High Performance
        schemes = get_available_power_schemes()
        preferred_order = ["gaming", "ultimate", "high performance"]
        for pref in preferred_order:
            for s in schemes:
                if pref in s["name"].lower() and is_valid_guid(s["guid"]):
                    try:
                        ret = _run_silent(["powercfg", "/setactive", s["guid"]])
                        if ret.returncode == 0:
                            self.active_power_scheme = s["guid"]
                            self.log(f"[OK] Activated system plan: '{s['name']}' ({s['guid'][:8]}...).")
                            return True
                    except Exception:
                        continue

        # Standard GUID fallbacks
        fallback_guids = [
            ("f92e9274-3b41-46b7-8394-b012925ba738", "Ultimate Performance"),
            ("e9a42b02-d5df-448d-aa00-03f14749eb61", "Ultimate Performance OEM"),
            ("8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "High Performance")
        ]
        for guid, name in fallback_guids:
            try:
                ret = _run_silent(["powercfg", "/setactive", guid])
                if ret.returncode == 0:
                    self.active_power_scheme = guid
                    self.log(f"[OK] Activated fallback plan: {name}.")
                    return True
            except Exception:
                continue

        self.log("[INFO] Maintained existing power scheme.")
        return False

    def restore_power_scheme(self) -> bool:
        """Restore original power scheme before boost."""
        if not self.original_power_scheme:
            return True
        if not is_valid_guid(self.original_power_scheme):
            self.log("[SECURITY] Blocked invalid original power scheme GUID restore.")
            self.original_power_scheme = None
            return False
        try:
            ret = _run_silent(["powercfg", "/setactive", self.original_power_scheme])
            if ret.returncode == 0:
                schemes = get_available_power_schemes()
                orig_name = next((s["name"] for s in schemes if s["guid"].lower() == self.original_power_scheme.lower()), "Default")
                self.log(f"[OK] Restored initial power scheme: '{orig_name}' ({self.original_power_scheme[:8]}...).")
                self.original_power_scheme = None
                return True
            else:
                self.log(f"[WARN] powercfg /setactive exited with code {ret.returncode}")
                return False
        except Exception as e:
            self.log(f"[ERROR] Failed restoring power scheme: {e}")
            return False

    # -------------------------------------------------------------
    # 3. Network & Gaming Latency Tweaks (with safe rollback)
    # -------------------------------------------------------------
    def apply_network_tweaks(self) -> bool:
        """
        Apply safe gaming network tweaks:
        - NetworkThrottlingIndex: 0xffffffff (disable background network throttling during games)
        - SystemResponsiveness: 0 (prioritize game traffic and GPU scheduling)
        - TcpAckFrequency & TCPNoDelay on network interfaces
        - DNS Cache Flush
        All previous values are backed up.
        """
        try:
            _run_silent(["ipconfig", "/flushdns"], timeout=5)
            self.log("[OK] DNS Resolver Cache flushed.")
        except Exception:
            pass

        if not is_admin():
            self.log("[INFO] Deep TCP registry optimizations require 'Run as Administrator'. Standard user mode active.")
            return False

        try:
            # 1. SystemProfile Network Throttling
            sys_profile_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile"
            self._backup_and_set_reg(
                winreg.HKEY_LOCAL_MACHINE,
                sys_profile_key,
                "NetworkThrottlingIndex",
                winreg.REG_DWORD,
                0xffffffff
            )
            self._backup_and_set_reg(
                winreg.HKEY_LOCAL_MACHINE,
                sys_profile_key,
                "SystemResponsiveness",
                winreg.REG_DWORD,
                0
            )

            # 2. MMCSS Game priority
            game_task_key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile\Tasks\Games"
            self._backup_and_set_reg(winreg.HKEY_LOCAL_MACHINE, game_task_key, "GPU Priority", winreg.REG_DWORD, 8)
            self._backup_and_set_reg(winreg.HKEY_LOCAL_MACHINE, game_task_key, "Priority", winreg.REG_DWORD, 6)
            self._backup_and_set_reg(winreg.HKEY_LOCAL_MACHINE, game_task_key, "Scheduling Category", winreg.REG_SZ, "High")

            # 3. TCP Latency tweaks on active interfaces only
            tcp_interfaces_path = r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, tcp_interfaces_path, 0, winreg.KEY_READ) as iface_key:
                num_subkeys = winreg.QueryInfoKey(iface_key)[0]
                for i in range(num_subkeys):
                    sub_name = winreg.EnumKey(iface_key, i)
                    sub_path = f"{tcp_interfaces_path}\\{sub_name}"
                    if not self._is_active_tcp_interface(sub_path):
                        continue
                    self._backup_and_set_reg(winreg.HKEY_LOCAL_MACHINE, sub_path, "TcpAckFrequency", winreg.REG_DWORD, 1)
                    self._backup_and_set_reg(winreg.HKEY_LOCAL_MACHINE, sub_path, "TCPNoDelay", winreg.REG_DWORD, 1)

            self.log("[OK] Low-latency TCP & MMCSS prioritization applied.")
            return True
        except Exception as e:
            self.log(f"[WARN] Error applying network tweaks: {e}")
            return False

    @staticmethod
    def _is_active_tcp_interface(sub_path: str) -> bool:
        """Check whether a TCP interface subkey has an active IPv4 address."""
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub_path, 0, winreg.KEY_READ) as k:
                for val_name in ("DhcpIPAddress", "IPAddress"):
                    try:
                        val, _ = winreg.QueryValueEx(k, val_name)
                        if isinstance(val, list):
                            val = next((x for x in val if x and x != "0.0.0.0"), "")
                        if isinstance(val, str) and val.strip() and val.strip() != "0.0.0.0":
                            return True
                    except FileNotFoundError:
                        continue
        except Exception:
            pass
        return False

    def _backup_and_set_reg(self, root_key, sub_path, val_name, val_type, new_val):
        """Read original registry value, save in backup dictionary, then set new value."""
        if not _is_allowed_registry_target(sub_path, val_name):
            self.log(f"[SECURITY] Blocked write to non-allowlisted registry target: {sub_path}\\{val_name}")
            return

        reg_id = f"{sub_path}\\{val_name}"
        if reg_id not in self.registry_backups:
            try:
                with winreg.OpenKey(root_key, sub_path, 0, winreg.KEY_READ) as k:
                    val, vtype = winreg.QueryValueEx(k, val_name)
                    self.registry_backups[reg_id] = {"exists": True, "type": vtype, "val": val, "sub_path": sub_path, "val_name": val_name}
            except FileNotFoundError:
                self.registry_backups[reg_id] = {"exists": False, "sub_path": sub_path, "val_name": val_name}
            except Exception:
                return

        # Write new value
        try:
            with winreg.CreateKeyEx(root_key, sub_path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, val_name, 0, val_type, new_val)
        except Exception:
            pass

    def restore_network_tweaks(self) -> bool:
        """Restore all registry values to their exact pre-boost states."""
        if not self.registry_backups:
            return True

        if not is_admin():
            self.log("[WARN] Pending registry backups require 'Run as Administrator' to restore. Vault preserved.")
            return False

        restored_count = 0
        failed_items = {}
        for reg_id, item in list(self.registry_backups.items()):
            sub_path = item.get("sub_path")
            val_name = item.get("val_name")
            if not _is_allowed_registry_target(sub_path, val_name):
                self.log(f"[SECURITY] Skipped unauthorized registry restore target: {reg_id}")
                continue
            try:
                if item.get("exists"):
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub_path, 0, winreg.KEY_SET_VALUE) as k:
                        winreg.SetValueEx(k, val_name, 0, item["type"], item["val"])
                        restored_count += 1
                else:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, sub_path, 0, winreg.KEY_SET_VALUE) as k:
                        try:
                            winreg.DeleteValue(k, val_name)
                        except FileNotFoundError:
                            pass
                        restored_count += 1
            except Exception:
                failed_items[reg_id] = item

        self.registry_backups = failed_items
        self.log(f"[OK] Restored {restored_count} network registry entries to default.")
        return len(failed_items) == 0

    # -------------------------------------------------------------
    # 4. Game Process Priority Optimization
    # -------------------------------------------------------------
    def _elevate_pid_if_game(self, pid: int):
        """Elevate pid to HIGH_PRIORITY_CLASS if it matches POPULAR_GAMES, saving original priority."""
        if pid <= 4 or pid in self.boosted_pids:
            return None
        h_proc = _kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_SET_INFORMATION, False, pid)
        if not h_proc:
            return None
        try:
            name_buf = ctypes.create_unicode_buffer(260)
            size = wintypes.DWORD(260)
            if _kernel32.QueryFullProcessImageNameW(h_proc, 0, name_buf, ctypes.byref(size)):
                exe_name = name_buf.value.split("\\")[-1].lower()
                if exe_name in POPULAR_GAMES:
                    orig_prio = _kernel32.GetPriorityClass(h_proc) or NORMAL_PRIORITY_CLASS
                    if _kernel32.SetPriorityClass(h_proc, HIGH_PRIORITY_CLASS):
                        self.boosted_pids[pid] = orig_prio
                        self.log(f"[OK] Game process priority elevated: {exe_name} (PID: {pid})")
                        return exe_name
        finally:
            _kernel32.CloseHandle(h_proc)
        return None

    def check_and_boost_foreground_game(self):
        """Continuously detect newly opened foreground games while Boost is active."""
        if not self.is_boosted:
            return None
        try:
            hwnd = _user32.GetForegroundWindow()
            if not hwnd:
                return None
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value:
                return self._elevate_pid_if_game(pid.value)
        except Exception:
            pass
        return None

    def boost_running_games(self) -> list:
        """
        Scan running processes. If a known game is found,
        temporarily set its CPU priority class to High and record original priority.
        """
        boosted = []
        try:
            cb = wintypes.DWORD(2048 * ctypes.sizeof(wintypes.DWORD))
            pids = (wintypes.DWORD * 2048)()
            bytes_ret = wintypes.DWORD()

            if not _psapi.EnumProcesses(pids, cb, ctypes.byref(bytes_ret)):
                return boosted

            num_procs = bytes_ret.value // ctypes.sizeof(wintypes.DWORD)
            for i in range(num_procs):
                exe = self._elevate_pid_if_game(pids[i])
                if exe:
                    boosted.append(exe)
        except Exception as e:
            self.log(f"[WARN] Game priority scan error: {e}")
        return boosted

    def restore_game_priorities(self):
        """Restore boosted game processes back to their exact original priority class."""
        for pid, orig_prio in list(self.boosted_pids.items()):
            try:
                h_proc = _kernel32.OpenProcess(PROCESS_SET_INFORMATION, False, pid)
                if h_proc:
                    try:
                        _kernel32.SetPriorityClass(h_proc, orig_prio or NORMAL_PRIORITY_CLASS)
                    finally:
                        _kernel32.CloseHandle(h_proc)
            except Exception:
                pass
        self.boosted_pids.clear()

    # -------------------------------------------------------------
    # Master Activate / Revert
    # -------------------------------------------------------------
    def enable_gaming_boost(self, target_power_guid="AUTO") -> dict:
        """
        Activate all safe optimizations and back up original states.
        """
        self.is_boosted = True
        self.selected_target_scheme_guid = target_power_guid if is_valid_guid(target_power_guid) else "AUTO"
        self.log("=== ENABLING SAFE GAMING BOOST ===")

        timer_ok = self.enable_high_precision_timer()
        power_ok = self.apply_power_scheme(target_power_guid)
        net_ok = self.apply_network_tweaks()
        boosted_games = self.boost_running_games()

        self._save_vault()

        return {
            "timer": timer_ok,
            "power": power_ok,
            "network": net_ok,
            "boosted_games": boosted_games
        }

    def safe_revert(self):
        """
        100% Safe Restoration:
        Reverts every setting changed during optimization to exact original state.
        Called automatically on disable or application exit.
        """
        if not self.is_boosted and not self.original_power_scheme and not self.registry_backups and not self.timer_resolution_active:
            return

        self.log("=== RESTORING ORIGINAL SYSTEM STATE ===")
        self.disable_high_precision_timer()
        power_restored = self.restore_power_scheme()
        net_restored = self.restore_network_tweaks()
        self.restore_game_priorities()
        self.is_boosted = False

        if power_restored and net_restored:
            try:
                if os.path.exists(STATE_BACKUP_FILE):
                    os.remove(STATE_BACKUP_FILE)
            except Exception:
                pass
            self.log("[OK] All settings safely reverted to pre-boost defaults.")
        else:
            self._save_vault()
            self.log("[WARN] Some settings remain in vault pending Administrator restore.")
