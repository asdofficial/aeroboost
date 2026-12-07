"""
AeroBoost v2.1.0 - Edge WebView2 UI Bridge & Window Host
Connects the HTML/CSS/SVG frontend (Concepts 01, 02, 05) to the native Python backend.
"""
import ctypes
from ctypes import wintypes
import os
import sys
import threading
import time
import webbrowser
import webview

from src.config import (
    APP_NAME, APP_VERSION, THEMES, HUD_POSITIONS,
    load_ui_settings, save_ui_settings,
)
from src.core_optimizer import OptimizerEngine, is_admin, get_available_power_schemes
from src.hardware_monitor import HardwareMonitor
from src.overlay_window import get_system_monitors
from src.updater import check_for_update, download_and_apply_update, request_admin_elevation, is_https_url

ALLOWED_EXTERNAL_URL_PREFIX = "https://github.com/asdofficial/aeroboost"


def is_allowed_external_url(url: str) -> bool:
    """Only allow HTTPS links pointing to the official AeroBoost GitHub repository."""
    if not isinstance(url, str):
        return False
    clean = url.strip()
    if not is_https_url(clean):
        return False
    return clean == ALLOWED_EXTERNAL_URL_PREFIX or clean.startswith(ALLOWED_EXTERNAL_URL_PREFIX + "/")

HWND_TOPMOST = ctypes.c_void_p(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

_user32 = ctypes.windll.user32
_GetWindowLongPtrW = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
_SetWindowLongPtrW = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
_GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_GetWindowLongPtrW.restype = ctypes.c_ssize_t
_SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.SetWindowPos.restype = wintypes.BOOL

HUD_WIDTH = 400
HUD_HEIGHT = 28


def _get_dpi_scale() -> float:
    """Return Windows system DPI scale factor (e.g. 1.25 at 125%)."""
    try:
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi and dpi > 0:
            return dpi / 96.0
    except Exception:
        pass
    return 1.0


def get_web_dir() -> str:
    """Locate src/web directory in both source and PyInstaller frozen mode."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        cand = os.path.join(sys._MEIPASS, "src", "web")
        if os.path.exists(cand):
            return cand
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


class AeroBoostBridge:
    """JS-accessible Python API exposed via pywebview."""
    def __init__(self):
        self.optimizer = OptimizerEngine()
        self.monitor = HardwareMonitor()
        self.memory_mgr = self.monitor.mem_manager

        self.admin_mode = is_admin()
        self.power_schemes = get_available_power_schemes()
        self.selected_power_guid = "AUTO"
        for s in self.power_schemes:
            if "gaming mode" in s["name"].lower():
                self.selected_power_guid = s["guid"]
                break

        cfg = load_ui_settings()
        self.theme = cfg.get("theme", "minimalist")
        if self.theme not in THEMES:
            self.theme = "minimalist"
        self.hud_position = cfg.get("hud_position", "top-center")
        if self.hud_position not in HUD_POSITIONS:
            self.hud_position = "top-center"
        self.auto_purge = bool(cfg.get("auto_purge", False))
        self.memory_mgr.auto_purge_enabled = self.auto_purge

        self.fps_history = []
        self.audit_logs = [
            f"[INFO] AeroBoost v{APP_VERSION} ready. Zero-injection ETW + State Vault armed."
        ]
        if self.optimizer.recovered_unclean_vault:
            self.audit_logs.append("[WARN] Previous active boost vault found; click Restore Defaults if needed.")

        self._main_win = None
        self._hud_win = None
        self._hud_hwnd = 0
        self.hud_visible = False
        self._running = False
        self._maximized = False
        self._lock = threading.Lock()

    def attach_window(self, win):
        self._main_win = win

    def attach_hud_window(self, hud_win):
        self._hud_win = hud_win
        self._hud_win.events.closed += self._on_hud_closed

    def start_backend(self):
        self._running = True
        self.monitor.start_polling(interval=1.0)
        fps_init = self.monitor.get_snapshot().get("fps_info", {})
        if fps_init.get("reason"):
            self._append_log(f"[FPS] {fps_init['reason']}")
        threading.Thread(target=self._maintenance_loop, daemon=True).start()
        threading.Thread(target=self._hud_topmost_loop, daemon=True).start()

    def _maintenance_loop(self):
        """Continuously boost newly opened games and run Auto-Purge RAM safely."""
        while self._running:
            try:
                if self.optimizer.is_boosted:
                    self.optimizer.check_and_boost_foreground_game()
                if self.auto_purge:
                    excluded = set(self.optimizer.boosted_pids.keys())
                    if self.memory_mgr.check_auto_purge(excluded_pids=excluded):
                        self._append_log("[RAM] Auto-Free RAM triggered (usage >= 85%).")
            except Exception:
                pass
            for _ in range(40):
                if not self._running:
                    break
                time.sleep(0.1)

    def _apply_hud_win32_styles(self):
        """Ensure HUD stays Always-On-Top, hidden from Alt+Tab, and never steals focus."""
        if not self._hud_win:
            return
        try:
            native = getattr(self._hud_win, "native", None)
            if native is not None and hasattr(native, "Handle"):
                hwnd = int(native.Handle.ToInt64())
                if hwnd:
                    self._hud_hwnd = hwnd
                    ex_style = _GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
                    _SetWindowLongPtrW(
                        hwnd,
                        GWL_EXSTYLE,
                        ex_style | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                    )
        except Exception:
            pass

    def _hud_topmost_loop(self):
        """Periodic HWND_TOPMOST re-assertion so Mini HUD stays over borderless games."""
        while self._running:
            if self.hud_visible and self._hud_win is not None:
                if not self._hud_hwnd:
                    self._apply_hud_win32_styles()
                if self._hud_hwnd:
                    try:
                        _user32.SetWindowPos(
                            self._hud_hwnd,
                            HWND_TOPMOST,
                            0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                        )
                    except Exception:
                        pass
            for _ in range(15):
                if not self._running:
                    break
                time.sleep(0.1)

    def stop_backend(self):
        self._running = False
        try:
            self.optimizer.safe_revert()
        except Exception:
            pass
        try:
            self.monitor.stop_polling()
        except Exception:
            pass
        if self._hud_win is not None:
            try:
                self._hud_win.destroy()
            except Exception:
                pass
            self._hud_win = None

    def _append_log(self, msg: str):
        with self._lock:
            self.audit_logs.append(msg)
            if len(self.audit_logs) > 250:
                self.audit_logs = self.audit_logs[-250:]

    def _drain_optimizer_logs(self):
        for entry in self.optimizer.pop_logs():
            self._append_log(entry)

    # -------------------------------------------------------------------
    # State Queries
    # -------------------------------------------------------------------
    def get_state(self) -> dict:
        self._drain_optimizer_logs()
        snap = self.monitor.get_snapshot()
        fi = snap.get("fps_info", {})
        if fi.get("status") == "LIVE" and fi.get("fps"):
            self.fps_history.append(fi["fps"])
            if len(self.fps_history) > 40:
                self.fps_history = self.fps_history[-40:]

        power_options = [{"value": "AUTO", "label": "AUTO (Recommended)"}]
        active_name = "Balanced"
        for s in self.power_schemes:
            power_options.append({"value": s["guid"], "label": f"{s['name']} ({s['guid'][:8]})"})
            if s.get("is_active"):
                active_name = s["name"]

        return {
            "version": APP_VERSION,
            "is_admin": self.admin_mode,
            "theme": self.theme,
            "is_boosted": self.optimizer.is_boosted,
            "timer_active": self.optimizer.timer_resolution_active,
            "selected_power_guid": self.selected_power_guid,
            "active_power_name": active_name,
            "power_options": power_options,
            "hud_visible": self.hud_visible,
            "hud_position": self.hud_position,
            "auto_purge": self.auto_purge,
            "fps_info": fi,
            "fps_history": list(self.fps_history),
            "display_hz": snap.get("display_hz", 60),
            "cpu_percent": snap.get("cpu_percent", 0.0),
            "cpu_temp_c": snap.get("cpu_temp_c"),
            "active_gpu": snap.get("active_gpu", {}),
            "ram": snap.get("ram", {}),
            "active_disk": snap.get("active_disk", {}),
            "ping_ms": snap.get("ping_ms", -1),
            "top_processes": snap.get("top_processes", []),
            "gpu_options": [{"value": str(g["index"]), "label": f"GPU {g['index']}: {g['short_name']}"} for g in self.monitor.gpus],
            "disk_options": [{"value": str(d["index"]), "label": f"Disk {d['index']}: {d['letter']}:"} for d in self.monitor.drives],
            "mon_options": [{"value": str(m["index"]), "label": m["label"]} for m in self.monitor.attached_monitors],
            "selected_gpu_index": self.monitor.selected_gpu_index,
            "selected_disk_index": self.monitor.selected_disk_index,
            "selected_monitor_index": self.monitor.selected_monitor_index,
            "audit_logs": list(self.audit_logs),
        }

    def get_hud_state(self) -> dict:
        snap = self.monitor.get_snapshot()
        fi = snap.get("fps_info", {})
        hz = snap.get("display_hz", 60)
        fps = fi.get("fps")
        ft = fi.get("frametime_ms")

        if fi.get("status") == "LIVE" and fps:
            fps_text = f"{fps} FPS" + (f" {ft:.1f}ms" if ft else "")
            fps_class = "ok" if fps >= 60 else ("warn" if fps >= 30 else "danger")
        elif fi.get("status") == "NEED_ADMIN":
            fps_text = "Need Admin"
            fps_class = "warn"
        elif fi.get("status") == "STANDBY":
            fps_text = f"{hz} Hz"
            fps_class = "info"
        else:
            fps_text = f"{hz} Hz"
            fps_class = "muted"

        cpu = snap.get("cpu_percent", 0.0)
        cpu_temp = snap.get("cpu_temp_c")
        cpu_class = "danger" if cpu > 85 else ("warn" if cpu > 65 else "")
        cpu_text = f"CPU {cpu:.0f}% {cpu_temp}°C" if cpu_temp is not None else f"CPU {cpu:.0f}% --°C"

        g = snap.get("active_gpu", {})
        g_pct = g.get("utilization", 0)
        g_temp = g.get("temp_c", 0)
        g_name = (g.get("name") or "").lower()
        tag = "NV" if g.get("is_nvidia") else ("AMD" if "amd" in g_name or "radeon" in g_name else "GPU")
        gpu_text = f"{tag} {g_pct}%" + (f" {g_temp}°C" if g_temp > 0 else "")

        ram = snap.get("ram", {})
        ram_text = f"RAM {ram.get('used_gb', 0.0):.1f}G"

        return {
            "fps_text": fps_text,
            "fps_class": fps_class,
            "cpu_text": cpu_text,
            "cpu_class": cpu_class,
            "gpu_text": gpu_text,
            "ram_text": ram_text,
        }

    # -------------------------------------------------------------------
    # Controls & Actions
    # -------------------------------------------------------------------
    def switch_theme(self, theme_key: str) -> str:
        if theme_key in THEMES:
            self.theme = theme_key
            save_ui_settings({"theme": theme_key, "hud_position": self.hud_position})
        return self.theme

    def _compute_hud_coords(self, position: str) -> tuple:
        monitors = get_system_monitors()
        idx = self.monitor.selected_monitor_index
        mon = monitors[idx] if 0 <= idx < len(monitors) else monitors[0]
        scale = _get_dpi_scale()
        lx = int(mon["x"] / scale)
        ly = int(mon["y"] / scale)
        lw = int(mon["w"] / scale)
        lh = int(mon["h"] / scale)

        if position == "top-left":
            return lx + 12, ly + 10
        if position == "top-right":
            return lx + max(0, lw - HUD_WIDTH - 12), ly + 10
        if position == "bottom-left":
            return lx + 12, ly + max(0, lh - HUD_HEIGHT - 44)
        if position == "bottom-right":
            return lx + max(0, lw - HUD_WIDTH - 12), ly + max(0, lh - HUD_HEIGHT - 44)
        return lx + max(0, (lw - HUD_WIDTH) // 2), ly + 10

    def set_hud_position(self, position: str) -> str:
        if position in HUD_POSITIONS:
            self.hud_position = position
            save_ui_settings({"theme": self.theme, "hud_position": position})
            if self._hud_win is not None and self.hud_visible:
                hx, hy = self._compute_hud_coords(position)
                try:
                    self._hud_win.move(hx, hy)
                except Exception:
                    pass
        return self.hud_position

    def toggle_boost(self) -> dict:
        if not self.optimizer.is_boosted:
            res = self.optimizer.enable_gaming_boost(target_power_guid=self.selected_power_guid)
            self._append_log("[BOOST] Gaming Mode Activated (1.0ms Timer, Power Plan, TCP).")
            if res.get("boosted_games"):
                self._append_log(f"[GAME] Elevated priority: {', '.join(res['boosted_games'])}")
        else:
            self.optimizer.safe_revert()
            self._append_log("[RESTORE] Restored initial power plan & default Windows settings.")
        self._drain_optimizer_logs()
        return {"is_boosted": self.optimizer.is_boosted}

    def set_power_scheme(self, guid: str):
        self.selected_power_guid = guid or "AUTO"
        self._append_log(f"[PLAN] Target power plan updated: {self.selected_power_guid}")

    def rescan_power_plans(self) -> int:
        self.power_schemes = get_available_power_schemes()
        self._append_log(f"[PLAN] Rescanned power schemes: {len(self.power_schemes)} found.")
        return len(self.power_schemes)

    def select_gpu(self, idx: int):
        if 0 <= idx < len(self.monitor.gpus):
            self.monitor.selected_gpu_index = idx

    def select_disk(self, idx: int):
        if 0 <= idx < len(self.monitor.drives):
            self.monitor.selected_disk_index = idx

    def select_monitor(self, idx: int):
        if 0 <= idx < len(self.monitor.attached_monitors):
            self.monitor.selected_monitor_index = idx

    def cycle_gpu(self):
        if len(self.monitor.gpus) > 1:
            self.monitor.selected_gpu_index = (self.monitor.selected_gpu_index + 1) % len(self.monitor.gpus)

    def cycle_disk(self):
        if len(self.monitor.drives) > 1:
            self.monitor.selected_disk_index = (self.monitor.selected_disk_index + 1) % len(self.monitor.drives)

    def set_auto_purge(self, enabled: bool) -> bool:
        self.auto_purge = bool(enabled)
        self.memory_mgr.auto_purge_enabled = self.auto_purge
        save_ui_settings({"theme": self.theme, "hud_position": self.hud_position, "auto_purge": self.auto_purge})
        self._append_log(f"[RAM] Auto-Free RAM {'enabled (85%)' if self.auto_purge else 'disabled'}.")
        return self.auto_purge

    def set_process_scan_enabled(self, enabled: bool):
        self.monitor.collect_top_processes = bool(enabled)

    def trim_memory(self) -> dict:
        excluded = set(self.optimizer.boosted_pids.keys())
        res = self.memory_mgr.safe_purge_ram(excluded_pids=excluded)
        self._append_log(f"[RAM] Trimmed working sets across {res['trimmed_processes']} processes (~{res['freed_mb']:.1f} MB freed).")
        return res

    def restore_defaults(self):
        self.optimizer.safe_revert()
        self._drain_optimizer_logs()
        self._append_log("[RESTORE] All settings restored to pre-boost defaults.")

    def toggle_hud(self) -> bool:
        if self.hud_visible and self._hud_win is not None:
            try:
                self._hud_win.hide()
            except Exception:
                pass
            self.hud_visible = False
            self._append_log("[HUD] Mini HUD hidden.")
            return False

        hx, hy = self._compute_hud_coords(self.hud_position)
        if self._hud_win is not None:
            try:
                self._hud_win.move(hx, hy)
                self._hud_win.show()
                self.hud_visible = True
                self._apply_hud_win32_styles()
                self._append_log("[HUD] Mini HUD shown.")
                return True
            except Exception:
                self._hud_win = None

        hud_url = os.path.join(get_web_dir(), "hud.html")
        self._hud_win = webview.create_window(
            "AeroBoost Mini HUD",
            url=hud_url,
            js_api=self,
            width=HUD_WIDTH,
            height=HUD_HEIGHT,
            min_size=(340, 24),
            x=hx,
            y=hy,
            resizable=False,
            frameless=True,
            on_top=True,
            focus=False,
            background_color="#111214",
        )
        self._hud_win.events.closed += self._on_hud_closed
        self.hud_visible = True
        self._append_log("[HUD] Mini HUD opened (Always-On-Top).")
        return True

    def _on_hud_closed(self):
        self._hud_win = None
        self.hud_visible = False

    def open_external_url(self, url: str) -> bool:
        """Open a validated official GitHub URL in the system default browser."""
        if not is_allowed_external_url(url):
            self._append_log("[SEC] Blocked external URL outside official GitHub repo.")
            return False
        try:
            webbrowser.open(url.strip())
            self._append_log(f"[INFO] Opened link: {url.strip()}")
            return True
        except Exception as e:
            self._append_log(f"[WARN] Could not open browser: {e}")
            return False

    def restart_as_admin(self):
        if self.admin_mode:
            return False
        try:
            if request_admin_elevation():
                self.close_window()
                return True
            self._append_log("[INFO] Administrator elevation cancelled.")
        except Exception as e:
            self._append_log(f"[WARN] Elevation failed: {e}")
        return False

    def check_update(self, manual: bool = True) -> dict:
        try:
            res = check_for_update()
            if res.get("error"):
                return {"update": False, "message": res["error"]}
            if res.get("update"):
                remote_ver = res["remote_version"]
                if getattr(sys, "frozen", False):
                    self._start_auto_update(remote_ver)
                    return {"update": True, "message": f"Downloading & verifying v{remote_ver}..."}
                return {"update": True, "message": f"New version v{remote_ver} available on GitHub."}
            return {"update": False, "message": f"AeroBoost is up to date (v{APP_VERSION})."}
        except Exception:
            return {"update": False, "message": "Update check failed. Check internet connection."}

    def _start_auto_update(self, target_version: str):
        def _worker():
            try:
                download_and_apply_update(
                    target_version=target_version,
                    on_before_swap=self.stop_backend,
                )
                os._exit(0)
            except Exception as e:
                self._append_log(f"[WARN] Auto-update failed: {e}")

        threading.Thread(target=_worker, daemon=True).start()

    # Window Controls
    def minimize_window(self):
        if self._main_win:
            self._main_win.minimize()

    def toggle_maximize(self):
        if not self._main_win:
            return
        if self._maximized:
            self._main_win.restore()
            self._maximized = False
        else:
            self._main_win.maximize()
            self._maximized = True

    def close_window(self):
        self.stop_backend()
        if self._main_win:
            try:
                self._main_win.destroy()
            except Exception:
                pass


def launch_webview_app():
    """Start AeroBoost with modern Edge WebView2 UI."""
    bridge = AeroBoostBridge()
    index_path = os.path.join(get_web_dir(), "index.html")
    win = webview.create_window(
        f"{APP_NAME} v{APP_VERSION}",
        url=index_path,
        js_api=bridge,
        width=980,
        height=660,
        min_size=(900, 620),
        frameless=True,
        easy_drag=False,
        background_color="#111214",
    )
    bridge.attach_window(win)
    win.events.closed += bridge.stop_backend

    # Pre-create hidden Mini HUD so Toggle Mini HUD is instant (<10ms)
    hx, hy = bridge._compute_hud_coords(bridge.hud_position)
    hud_url = os.path.join(get_web_dir(), "hud.html")
    hud_win = webview.create_window(
        "AeroBoost Mini HUD",
        url=hud_url,
        js_api=bridge,
        width=HUD_WIDTH,
        height=HUD_HEIGHT,
        min_size=(340, 24),
        x=hx,
        y=hy,
        hidden=True,
        resizable=False,
        frameless=True,
        on_top=True,
        focus=False,
        background_color="#111214",
    )
    bridge.attach_hud_window(hud_win)

    bridge.start_backend()
    webview.start(debug=False)
