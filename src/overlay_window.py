"""
AeroBoost - Floating In-Game Mini HUD (Anti-Sink Always-On-Top)
Clean Swiss Minimalist translucent bar with zero emojis and continuous Win32 HWND_TOPMOST.
"""
import ctypes
from ctypes import wintypes
import tkinter as tk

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
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.SetWindowPos.restype = wintypes.BOOL

_GetWindowLongPtrW = getattr(_user32, "GetWindowLongPtrW", _user32.GetWindowLongW)
_SetWindowLongPtrW = getattr(_user32, "SetWindowLongPtrW", _user32.SetWindowLongW)
_GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_GetWindowLongPtrW.restype = ctypes.c_ssize_t
_SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_SetWindowLongPtrW.restype = ctypes.c_ssize_t


class RECT(ctypes.Structure):
    _fields_ = [
        ('left', wintypes.LONG),
        ('top', wintypes.LONG),
        ('right', wintypes.LONG),
        ('bottom', wintypes.LONG),
    ]


MonitorEnumProc = ctypes.WINFUNCTYPE(
    wintypes.BOOL,
    wintypes.HMONITOR,
    wintypes.HDC,
    ctypes.POINTER(RECT),
    wintypes.LPARAM
)


def get_system_monitors():
    monitors = []

    def _cb(hMonitor, hdcMonitor, lprcMonitor, dwData):
        r = lprcMonitor.contents
        monitors.append({
            "x": r.left,
            "y": r.top,
            "w": r.right - r.left,
            "h": r.bottom - r.top
        })
        return True

    try:
        cb = MonitorEnumProc(_cb)
        _user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:
        pass
    if not monitors:
        monitors.append({"x": 0, "y": 0, "w": 1920, "h": 1080})
    return monitors


class MiniGameOverlay:
    """
    Compact, draggable, translucent Always-On-Top Mini HUD.
    Features Continuous Topmost Re-Assertion without stealing game focus.
    """
    def __init__(self, root, monitor, on_hide_callback=None):
        self.root = root
        self.monitor = monitor
        self.on_hide_callback = on_hide_callback
        self.window = None
        self.hwnd = 0
        self.is_visible = False
        self.opacity = 0.92
        self._after_id = None

        self._drag_start_x = 0
        self._drag_start_y = 0

    def toggle(self):
        if self.is_visible:
            self.hide()
        else:
            self.show()

    def show(self):
        if self.window is not None:
            return

        self.window = tk.Toplevel(self.root)
        self.window.title("AeroBoost Mini HUD")
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-alpha", self.opacity)
        self.window.configure(bg="#111214")

        monitors = get_system_monitors()
        primary = monitors[0]
        hud_w = 430
        hud_h = 32
        pos_x = primary["x"] + primary["w"] - hud_w - 30
        pos_y = primary["y"] + 24
        self.window.geometry(f"{hud_w}x{hud_h}+{pos_x}+{pos_y}")

        self.window.bind("<Button-1>", self._on_drag_start)
        self.window.bind("<B1-Motion>", self._on_drag_motion)
        self.window.bind("<Button-3>", self._show_context_menu)

        self.canvas = tk.Canvas(
            self.window,
            width=hud_w,
            height=hud_h,
            bg="#111214",
            highlightthickness=1,
            highlightbackground="#26282F"
        )
        self.canvas.pack(fill="both", expand=True)

        self.canvas.bind("<Button-1>", self._on_drag_start)
        self.canvas.bind("<B1-Motion>", self._on_drag_motion)
        self.canvas.bind("<Button-3>", self._show_context_menu)

        self.lbl_fps = self.canvas.create_text(
            68, 16, text="-- Hz", fill="#10B981", font=("Consolas", 10, "bold")
        )
        self.lbl_cpu = self.canvas.create_text(
            182, 16, text="CPU 0% --°C", fill="#E4E4E7", font=("Consolas", 9, "bold")
        )
        self.lbl_gpu = self.canvas.create_text(
            292, 16, text="GPU 0%", fill="#E4E4E7", font=("Consolas", 9, "bold")
        )
        self.lbl_ram = self.canvas.create_text(
            386, 16, text="RAM 0.0G", fill="#A1A1AA", font=("Consolas", 9, "bold")
        )

        self.window.update_idletasks()
        self.hwnd = self.window.winfo_id()

        try:
            ex_style = _GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
            _SetWindowLongPtrW(
                self.hwnd,
                GWL_EXSTYLE,
                ex_style | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            )
        except Exception:
            pass

        self.is_visible = True
        self._update_loop()

    def hide(self):
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

        if self.window is not None:
            try:
                self.window.destroy()
            except Exception:
                pass
            self.window = None
            self.hwnd = 0

        was_visible = self.is_visible
        self.is_visible = False
        if was_visible and self.on_hide_callback:
            try:
                self.on_hide_callback()
            except Exception:
                pass

    def _on_drag_start(self, event):
        self._drag_start_x = event.x
        self._drag_start_y = event.y

    def _on_drag_motion(self, event):
        if not self.window:
            return
        x = self.window.winfo_x() - self._drag_start_x + event.x
        y = self.window.winfo_y() - self._drag_start_y + event.y
        self.window.geometry(f"+{x}+{y}")

    def snap_to_monitor(self, mon_index: int):
        monitors = get_system_monitors()
        if mon_index < len(monitors) and self.window:
            m = monitors[mon_index]
            hud_w = 430
            pos_x = m["x"] + m["w"] - hud_w - 30
            pos_y = m["y"] + 24
            self.window.geometry(f"+{pos_x}+{pos_y}")

    def _show_context_menu(self, event):
        menu = tk.Menu(
            self.window,
            tearoff=0,
            bg="#17181C",
            fg="#F4F4F5",
            activebackground="#26282F",
            activeforeground="#FFFFFF",
            bd=0,
        )

        monitors = get_system_monitors()
        if len(monitors) > 1:
            for idx, m in enumerate(monitors):
                menu.add_command(
                    label=f"Snap to Monitor {idx+1} ({m['w']}x{m['h']})",
                    command=lambda i=idx: self.snap_to_monitor(i)
                )
            menu.add_separator()

        menu.add_command(label="Opacity: 100%", command=lambda: self._set_opacity(1.0))
        menu.add_command(label="Opacity: 92%", command=lambda: self._set_opacity(0.92))
        menu.add_command(label="Opacity: 75%", command=lambda: self._set_opacity(0.75))
        menu.add_separator()
        menu.add_command(label="Close Mini HUD", command=self.hide)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _set_opacity(self, alpha):
        self.opacity = alpha
        if self.window:
            self.window.attributes("-alpha", alpha)

    def _update_loop(self):
        if not self.is_visible or self.window is None:
            return

        try:
            if self.hwnd:
                _user32.SetWindowPos(
                    self.hwnd,
                    HWND_TOPMOST,
                    0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW
                )
        except Exception:
            pass

        snap = self.monitor.get_snapshot()

        fps_info = snap.get("fps_info", {})
        fps_status = fps_info.get("status", "")
        actual_fps = fps_info.get("fps") or snap.get("actual_game_fps")
        ft_ms = fps_info.get("frametime_ms")
        hz = snap.get("display_hz", 60)

        if fps_status == "LIVE" and actual_fps is not None and actual_fps > 0:
            fps_color = "#10B981" if actual_fps >= 60 else ("#F59E0B" if actual_fps >= 30 else "#EF4444")
            ft_txt = f" {ft_ms:.1f}ms" if ft_ms else ""
            self.canvas.itemconfig(self.lbl_fps, text=f"{actual_fps} FPS{ft_txt}", fill=fps_color)
        elif fps_status == "NEED_ADMIN":
            self.canvas.itemconfig(self.lbl_fps, text="Need Admin", fill="#F59E0B")
        elif fps_status == "STANDBY":
            self.canvas.itemconfig(self.lbl_fps, text=f"{hz} Hz", fill="#38BDF8")
        else:
            self.canvas.itemconfig(self.lbl_fps, text=f"{hz} Hz", fill="#A1A1AA")

        cpu = snap.get("cpu_percent", 0.0)
        cpu_temp = snap.get("cpu_temp_c")
        cpu_color = "#EF4444" if cpu > 85 else ("#F59E0B" if cpu > 65 else "#E4E4E7")
        cpu_txt = f"CPU {cpu:.0f}% {cpu_temp}°C" if cpu_temp is not None else f"CPU {cpu:.0f}% --°C"
        self.canvas.itemconfig(self.lbl_cpu, text=cpu_txt, fill=cpu_color)

        gpu = snap.get("active_gpu", {})
        gpu_pct = gpu.get("utilization", 0)
        gpu_temp = gpu.get("temp_c", 0)
        gpu_name = (gpu.get("name") or "").lower()
        if gpu.get("is_nvidia"):
            tag = "NV"
            temp_str = f" {gpu_temp}°C" if gpu_temp > 0 else ""
            self.canvas.itemconfig(self.lbl_gpu, text=f"{tag} {gpu_pct}%{temp_str}")
        else:
            tag = "AMD" if "amd" in gpu_name or "radeon" in gpu_name else ("INT" if "intel" in gpu_name else "GPU")
            self.canvas.itemconfig(self.lbl_gpu, text=f"{tag} {gpu_pct}%")

        ram = snap.get("ram", {})
        used = ram.get("used_gb", 0.0)
        ram_pct = ram.get("load_percent", 0)
        ram_color = "#EF4444" if ram_pct > 88 else ("#F59E0B" if ram_pct > 75 else "#A1A1AA")
        self.canvas.itemconfig(self.lbl_ram, text=f"RAM {used:.1f}G", fill=ram_color)

        self._after_id = self.root.after(1000, self._update_loop)
