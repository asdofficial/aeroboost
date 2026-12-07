"""
AeroBoost v2.0.0 - Main GUI Interface
3 Instant-Switchable High-Craft Themes:
- 01 Minimalist (Swiss Industrial Minimalist, Default)
- 02 Telemetry (Pro Telemetry Cockpit)
- 05 Bento (Modern Bento Grid Dark)
"""
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import messagebox
import urllib.parse
import urllib.request

from src.config import (
    THEMES, FONTS, APP_NAME, APP_VERSION, APP_UPDATE_TIME,
    REMOTE_VERSION_URL, DIRECT_UPDATE_URL,
    load_ui_settings, save_ui_settings,
)
from src.core_optimizer import OptimizerEngine, is_admin, get_available_power_schemes
from src.hardware_monitor import HardwareMonitor
from src.overlay_window import MiniGameOverlay


def _parse_version_tuple(ver_str: str) -> tuple:
    """Safely extract numeric version components."""
    nums = [int(x) for x in re.findall(r"\d+", ver_str or "")]
    return tuple(nums) if nums else (0,)


def _is_https_url(url: str) -> bool:
    """Enforce HTTPS scheme for all remote update endpoints."""
    try:
        parsed = urllib.parse.urlparse(url)
        return parsed.scheme.lower() == "https" and bool(parsed.netloc)
    except Exception:
        return False


def _validate_pe_binary(file_path: str, expected_len: int = 0) -> tuple:
    """Verify downloaded update is a valid Windows PE executable of reasonable size."""
    if not os.path.exists(file_path):
        return False, "Downloaded file is missing."
    size = os.path.getsize(file_path)
    if size < 1_000_000:
        return False, f"Downloaded file too small ({size} bytes)."
    if expected_len > 0 and size != expected_len:
        return False, f"Size mismatch ({size} != {expected_len})."
    with open(file_path, "rb") as f:
        header = f.read(2)
    if header != b"MZ":
        return False, "Downloaded file is not a valid Windows PE executable (missing MZ header)."
    return True, "OK"


def apply_dark_titlebar(root: tk.Tk):
    """Enable native Windows 11/10 dark window title bar."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id()) or root.winfo_id()
        val = ctypes.c_int(1)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res == 0:
                break
    except Exception:
        pass


class FlatProgressBar(tk.Canvas):
    """Crisp 4px flat progress bar."""
    def __init__(self, parent, width=140, height=4, bg="#17181C", track="#26282F", accent="#10B981", **kwargs):
        super().__init__(parent, width=width, height=height, bg=bg, highlightthickness=0, **kwargs)
        self.bar_w = width
        self.bar_h = height
        self.track = track
        self.bar_color = accent
        self.percent = 0.0
        self.bind("<Configure>", self._on_resize)
        self.draw()

    def _on_resize(self, event):
        if event.width > 10:
            self.bar_w = event.width
            self.draw()

    def set_value(self, percent: float, color=None):
        self.percent = max(0.0, min(100.0, float(percent)))
        if color:
            self.bar_color = color
        self.draw()

    def draw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.bar_w, self.bar_h, fill=self.track, outline="")
        fill_w = int((self.percent / 100.0) * self.bar_w)
        if fill_w > 0:
            self.create_rectangle(0, 0, fill_w, self.bar_h, fill=self.bar_color, outline="")


class SparklineCanvas(tk.Canvas):
    """Real-time FPS sparkline graph with subtle gridlines and emerald area fill."""
    def __init__(self, parent, palette: dict, height=110, **kwargs):
        super().__init__(
            parent,
            height=height,
            bg=palette["bg_card"],
            highlightthickness=0,
            **kwargs
        )
        self.palette = palette
        self.h = height
        self.w = 380
        self.values = []
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, event):
        if event.width > 20 and event.height > 20:
            self.w = event.width
            self.h = event.height
            self.redraw()

    def set_values(self, values: list):
        self.values = list(values)
        self.redraw()

    def redraw(self):
        self.delete("all")
        w = max(60, self.w)
        h = max(40, self.h)
        pad_y = 8

        # Subtle gridlines
        grid_col = self.palette["border"]
        for frac in (0.25, 0.5, 0.75):
            gy = int(pad_y + frac * (h - 2 * pad_y))
            self.create_line(0, gy, w, gy, fill=grid_col, width=1)
        for frac in (0.25, 0.5, 0.75):
            gx = int(frac * w)
            self.create_line(gx, 0, gx, h, fill=grid_col, width=1)

        if len(self.values) < 2:
            self.create_text(
                w // 2, h // 2,
                text="Waiting for 3D frame stream...",
                fill=self.palette["text_muted"],
                font=FONTS["small"]
            )
            return

        vmin = min(self.values)
        vmax = max(self.values)
        span = max(20.0, (vmax - vmin) * 1.4)
        low_bound = max(0.0, vmin - span * 0.2)
        high_bound = low_bound + span

        pts = []
        n = len(self.values)
        for idx, val in enumerate(self.values):
            x = int((idx / max(1, n - 1)) * (w - 4)) + 2
            norm = (val - low_bound) / max(1.0, high_bound - low_bound)
            norm = max(0.05, min(0.95, norm))
            y = int((h - pad_y) - norm * (h - 2 * pad_y))
            pts.append((x, y))

        poly_pts = [0, h]
        for x, y in pts:
            poly_pts.extend([x, y])
        poly_pts.extend([w, h])
        self.create_polygon(*poly_pts, fill=self.palette["accent_soft"], outline="")

        line_pts = []
        for x, y in pts:
            line_pts.extend([x, y])
        self.create_line(*line_pts, fill=self.palette["accent"], width=2, smooth=True)


class CircularGauge(tk.Canvas):
    """Minimalist circular utilization ring for Bento GPU card."""
    def __init__(self, parent, palette: dict, size=128, **kwargs):
        super().__init__(
            parent,
            width=size,
            height=size,
            bg=palette["bg_card"],
            highlightthickness=0,
            **kwargs
        )
        self.palette = palette
        self.size = size
        self.percent = 0.0
        self.color = palette["accent"]
        self.draw()

    def set_value(self, percent: float, color=None):
        self.percent = max(0.0, min(100.0, float(percent)))
        if color:
            self.color = color
        self.draw()

    def draw(self):
        self.delete("all")
        pad = 12
        s = self.size
        self.create_oval(pad, pad, s - pad, s - pad, outline=self.palette["border"], width=8)
        extent = -(self.percent / 100.0) * 359.9
        if abs(extent) >= 1.0:
            self.create_arc(
                pad, pad, s - pad, s - pad,
                start=90, extent=extent, style="arc",
                outline=self.color, width=8
            )
        self.create_text(
            s // 2, s // 2,
            text=f"{self.percent:.0f}%",
            fill=self.palette["text_primary"],
            font=("Segoe UI", 18, "bold")
        )


class DarkDropdown(tk.Frame):
    """Custom flat dark dropdown button opening a dark tk.Menu (replaces ttk.Combobox)."""
    def __init__(self, parent, palette: dict, options: list, initial_text: str, on_select, width_chars=22, **kwargs):
        super().__init__(
            parent,
            bg=palette["bg_elevated"],
            highlightthickness=1,
            highlightbackground=palette["border"],
            **kwargs
        )
        self.palette = palette
        self.options = list(options)
        self.on_select = on_select
        self.disabled = False

        self.btn = tk.Button(
            self,
            text=f"{initial_text}  v",
            font=FONTS["small"],
            fg=palette["text_primary"],
            bg=palette["bg_elevated"],
            activebackground=palette["border"],
            activeforeground=palette["text_primary"],
            relief="flat",
            bd=0,
            padx=10,
            pady=4,
            width=width_chars,
            anchor="w",
            cursor="hand2",
            command=self._open_menu,
        )
        self.btn.pack(fill="x", expand=True)

    def set_options(self, options: list, selected_text: str = None):
        self.options = list(options)
        if selected_text is not None:
            self.btn.configure(text=f"{selected_text}  v")

    def set_text(self, text: str):
        self.btn.configure(text=f"{text}  v")

    def set_disabled(self, disabled: bool):
        self.disabled = disabled
        self.btn.configure(state="disabled" if disabled else "normal")

    def _open_menu(self):
        if self.disabled or not self.options:
            return
        menu = tk.Menu(
            self,
            tearoff=0,
            bg=self.palette["bg_card"],
            fg=self.palette["text_primary"],
            activebackground=self.palette["bg_elevated"],
            activeforeground=self.palette["accent"],
            bd=0,
        )
        for opt in self.options:
            menu.add_command(label=opt, command=lambda v=opt: self._pick(v))
        x = self.winfo_rootx()
        y = self.winfo_rooty() + self.winfo_height() + 2
        try:
            menu.tk_popup(x, y)
        finally:
            menu.grab_release()

    def _pick(self, value: str):
        self.set_text(value)
        if self.on_select:
            self.on_select(value)


class AeroBoostApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_NAME} v{APP_VERSION}")
        self.root.geometry("960x660")
        self.root.minsize(900, 620)

        self._closing = False
        self._refresh_after_id = None

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        apply_dark_titlebar(self.root)

        # Core systems
        self.optimizer = OptimizerEngine()
        self.monitor = HardwareMonitor()
        self.memory_mgr = self.monitor.mem_manager
        self.overlay = MiniGameOverlay(self.root, self.monitor, on_hide_callback=self._sync_hud_button_state)

        # Shared persistent UI state across theme switches
        self.admin_mode = is_admin()
        self.power_schemes = get_available_power_schemes()
        self.selected_target_scheme_guid = "AUTO"
        self.selected_power_label = "AUTO (Recommended)"
        self._build_power_options()

        ui_cfg = load_ui_settings()
        self.current_theme_key = ui_cfg.get("theme", "minimalist")
        if self.current_theme_key not in THEMES:
            self.current_theme_key = "minimalist"

        self.active_nav_tab = "Overview"
        self.fps_history = []
        self.audit_history = [
            f"[INFO] AeroBoost v{APP_VERSION} ready. Zero-injection ETW + State Vault armed."
        ]
        if self.optimizer.recovered_unclean_vault:
            self.audit_history.append("[WARN] Previous active boost vault found; click Restore Defaults if needed.")

        # Dynamic widget references (rebound on each theme render)
        self._shell_frame = None
        self._nav_buttons = {}
        self._tab_frames = {}
        self._widgets = {}

        # Render active theme
        self._render_shell()

        # Start monitor & UI refresh loop
        self.monitor.start_polling(interval=1.0)
        fps_init = self.monitor.get_snapshot().get("fps_info", {})
        if fps_init.get("reason"):
            self.log_message(f"[FPS] {fps_init['reason']}")

        self._refresh_ui_loop()
        threading.Thread(target=self._check_update, daemon=True).start()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)

    @property
    def pal(self) -> dict:
        return THEMES[self.current_theme_key]

    def _build_power_options(self):
        self.power_options_map = {"AUTO (Recommended)": "AUTO"}
        for s in self.power_schemes:
            key = f"{s['name']} ({s['guid'][:8]})"
            self.power_options_map[key] = s["guid"]
            if "gaming mode" in s["name"].lower() and self.selected_target_scheme_guid == "AUTO":
                self.selected_target_scheme_guid = s["guid"]
                self.selected_power_label = key

    def _get_active_power_name(self) -> str:
        for s in self.power_schemes:
            if s.get("is_active"):
                return s["name"]
        return "Balanced"

    # -----------------------------------------------------------------------
    # Theme Switching (01 Minimalist / 02 Telemetry / 05 Bento)
    # -----------------------------------------------------------------------
    def switch_theme(self, theme_key: str):
        if theme_key not in THEMES or theme_key == self.current_theme_key:
            return
        self.current_theme_key = theme_key
        save_ui_settings({"theme": theme_key})
        self._render_shell()
        self._apply_snapshot_to_widgets(self.monitor.get_snapshot())

    def _on_theme_dropdown(self, label: str):
        for k, v in THEMES.items():
            if v["label"] == label:
                self.switch_theme(k)
                break

    def _make_theme_dropdown(self, parent) -> DarkDropdown:
        labels = [THEMES[k]["label"] for k in ("minimalist", "telemetry", "bento")]
        return DarkDropdown(
            parent,
            self.pal,
            options=labels,
            initial_text=self.pal["label"],
            on_select=self._on_theme_dropdown,
            width_chars=14,
        )

    def _render_shell(self):
        if self._shell_frame is not None:
            try:
                self._shell_frame.destroy()
            except Exception:
                pass
        self._nav_buttons = {}
        self._tab_frames = {}
        self._widgets = {}

        p = self.pal
        self.root.configure(bg=p["bg_main"])
        self._shell_frame = tk.Frame(self.root, bg=p["bg_main"])
        self._shell_frame.pack(fill="both", expand=True)

        if self.current_theme_key == "minimalist":
            self._build_minimalist_layout(self._shell_frame)
        elif self.current_theme_key == "telemetry":
            self._build_telemetry_layout(self._shell_frame)
        else:
            self._build_bento_layout(self._shell_frame)

        self._sync_boost_visuals()
        self._sync_hud_button_state()
        self._replay_audit_log()

    def _make_card(self, parent, padx=16, pady=14):
        p = self.pal
        return tk.Frame(
            parent,
            bg=p["bg_card"],
            highlightthickness=1,
            highlightbackground=p["border"],
            padx=padx,
            pady=pady,
        )

    def _make_btn(self, parent, text, command, primary=False, padx=14, pady=6):
        p = self.pal
        if primary:
            bg = p["accent"]
            fg = "#052E16"
            abg = "#059669"
            afg = "#FFFFFF"
        else:
            bg = p["bg_elevated"]
            fg = p["text_primary"]
            abg = p["border"]
            afg = p["text_primary"]
        return tk.Button(
            parent,
            text=text,
            font=FONTS["small"] if not primary else FONTS["body_bold"],
            fg=fg,
            bg=bg,
            activebackground=abg,
            activeforeground=afg,
            relief="flat",
            bd=0,
            padx=padx,
            pady=pady,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=p["border"] if not primary else p["accent"],
            command=command,
        )

    # -----------------------------------------------------------------------
    # Layout 1: 01 Swiss Industrial Minimalist (Default)
    # -----------------------------------------------------------------------
    def _build_minimalist_layout(self, container: tk.Frame):
        p = self.pal
        container.columnconfigure(0, minsize=195)
        container.columnconfigure(1, weight=1)
        container.rowconfigure(0, weight=1)

        # Left Sidebar
        sidebar = tk.Frame(container, bg=p["bg_sidebar"], padx=16, pady=20)
        sidebar.grid(row=0, column=0, sticky="nsew")
        tk.Frame(container, bg=p["border"], width=1).place(x=195, y=0, relheight=1.0)

        tk.Label(sidebar, text=APP_NAME, font=("Segoe UI", 15, "bold"), fg=p["text_primary"], bg=p["bg_sidebar"]).pack(anchor="w", pady=(0, 22))

        for tab_name in ("Overview", "Telemetry", "Power Plan", "Audit Log"):
            btn = tk.Button(
                sidebar,
                text=tab_name,
                font=FONTS["body_bold"] if tab_name == self.active_nav_tab else FONTS["body"],
                fg=p["text_primary"] if tab_name == self.active_nav_tab else p["text_secondary"],
                bg=p["bg_elevated"] if tab_name == self.active_nav_tab else p["bg_sidebar"],
                activebackground=p["bg_elevated"],
                activeforeground=p["text_primary"],
                relief="flat",
                bd=0,
                anchor="w",
                padx=12,
                pady=8,
                cursor="hand2",
                command=lambda t=tab_name: self._select_nav_tab(t),
            )
            btn.pack(fill="x", pady=2)
            self._nav_buttons[tab_name] = btn

        # Sidebar bottom controls
        sb_bottom = tk.Frame(sidebar, bg=p["bg_sidebar"])
        sb_bottom.pack(side="bottom", fill="x")

        tk.Label(sb_bottom, text="APPEARANCE", font=("Segoe UI", 7, "bold"), fg=p["text_muted"], bg=p["bg_sidebar"]).pack(anchor="w", pady=(0, 4))
        theme_dd = self._make_theme_dropdown(sb_bottom)
        theme_dd.pack(fill="x", pady=(0, 12))

        if not self.admin_mode:
            elev_btn = self._make_btn(sb_bottom, "Run As Admin (ETW)", self.restart_as_admin, padx=10, pady=5)
            elev_btn.pack(fill="x", pady=(0, 6))

        upd_btn = self._make_btn(sb_bottom, "Check Update", self.manual_check_update, padx=10, pady=5)
        upd_btn.pack(fill="x", pady=(0, 10))
        self._widgets["update_btn"] = upd_btn

        role_txt = f"v{APP_VERSION} • Admin" if self.admin_mode else f"v{APP_VERSION} • Standard"
        tk.Label(sb_bottom, text=role_txt, font=FONTS["small"], fg=p["text_muted"], bg=p["bg_sidebar"]).pack(anchor="w")

        # Right Content Area
        right = tk.Frame(container, bg=p["bg_main"], padx=24, pady=18)
        right.grid(row=0, column=1, sticky="nsew")
        right.rowconfigure(1, weight=1)
        right.columnconfigure(0, weight=1)

        # Top status bar
        topbar = tk.Frame(right, bg=p["bg_main"])
        topbar.grid(row=0, column=0, sticky="ew", pady=(0, 14))

        dot_lbl = tk.Label(topbar, text="●", font=("Segoe UI", 11), fg=p["text_muted"], bg=p["bg_main"])
        dot_lbl.pack(side="left", padx=(0, 8))
        status_lbl = tk.Label(topbar, text="Normal Mode", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_main"])
        status_lbl.pack(side="left")

        boost_btn = self._make_btn(topbar, "Enable Boost", self.toggle_gaming_boost, primary=True, padx=16, pady=6)
        boost_btn.pack(side="right")

        self._widgets["boost_dot"] = dot_lbl
        self._widgets["boost_status"] = status_lbl
        self._widgets["boost_btn"] = boost_btn

        # Content container for tabs
        tab_host = tk.Frame(right, bg=p["bg_main"])
        tab_host.grid(row=1, column=0, sticky="nsew")
        tab_host.rowconfigure(0, weight=1)
        tab_host.columnconfigure(0, weight=1)

        # --- Tab 1: Overview ---
        ov = tk.Frame(tab_host, bg=p["bg_main"])
        ov.rowconfigure(0, weight=3)
        ov.rowconfigure(1, weight=2)
        ov.rowconfigure(2, weight=0)
        ov.columnconfigure(0, weight=1)
        self._tab_frames["Overview"] = ov

        # Hero Live FPS & Frametime Card
        hero = self._make_card(ov, padx=22, pady=18)
        hero.grid(row=0, column=0, sticky="nsew", pady=(0, 14))
        hero.columnconfigure(0, weight=1)
        hero.columnconfigure(1, weight=2)
        hero.rowconfigure(0, weight=1)

        hero_left = tk.Frame(hero, bg=p["bg_card"])
        hero_left.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        tk.Label(hero_left, text="Live FPS & Frametime", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"]).pack(anchor="w")

        fps_big = tk.Label(hero_left, text="-- FPS", font=("Segoe UI", 34, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        fps_big.pack(anchor="w", pady=(6, 2))
        fps_ft = tk.Label(hero_left, text="-- ms frametime", font=FONTS["body"], fg=p["text_secondary"], bg=p["bg_card"])
        fps_ft.pack(anchor="w")
        fps_low = tk.Label(hero_left, text="1% Low: --", font=FONTS["body"], fg=p["text_secondary"], bg=p["bg_card"])
        fps_low.pack(anchor="w", pady=(2, 10))
        fps_src = tk.Label(
            hero_left, text="Source: Checking...", font=FONTS["small"],
            fg=p["text_secondary"], bg=p["bg_elevated"], padx=8, pady=3
        )
        fps_src.pack(anchor="w")

        spark = SparklineCanvas(hero, p, height=130)
        spark.grid(row=0, column=1, sticky="nsew")

        self._widgets["fps_big"] = fps_big
        self._widgets["fps_ft"] = fps_ft
        self._widgets["fps_low"] = fps_low
        self._widgets["fps_src"] = fps_src
        self._widgets["sparkline"] = spark

        # 4 Metric Cards
        cards_row = tk.Frame(ov, bg=p["bg_main"])
        cards_row.grid(row=1, column=0, sticky="nsew", pady=(0, 14))
        cards_row.columnconfigure((0, 1, 2, 3), weight=1, uniform="m4")
        cards_row.rowconfigure(0, weight=1)

        c_cpu = self._make_card(cards_row, padx=14, pady=12)
        c_cpu.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(c_cpu, text="CPU", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).pack(anchor="w")
        cpu_val = tk.Label(c_cpu, text="0%", font=("Segoe UI", 22, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        cpu_val.pack(anchor="w", pady=(6, 4))
        cpu_sub = tk.Label(c_cpu, text="15.6ms Timer", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        cpu_sub.pack(anchor="w")

        c_gpu = self._make_card(cards_row, padx=14, pady=12)
        c_gpu.grid(row=0, column=1, sticky="nsew", padx=6)
        gpu_title = tk.Label(c_gpu, text="GPU (Click to switch)", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"], cursor="hand2")
        gpu_title.pack(anchor="w")
        gpu_name_lbl = tk.Label(c_gpu, text="GPU 0", font=("Segoe UI", 13, "bold"), fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        gpu_name_lbl.pack(anchor="w", pady=(6, 4))
        gpu_sub = tk.Label(c_gpu, text="0% • 0C", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"], cursor="hand2")
        gpu_sub.pack(anchor="w")
        for w in (c_gpu, gpu_title, gpu_name_lbl, gpu_sub):
            w.bind("<Button-1>", lambda _e: self._cycle_gpu())

        c_ram = self._make_card(cards_row, padx=14, pady=12)
        c_ram.grid(row=0, column=2, sticky="nsew", padx=6)
        tk.Label(c_ram, text="RAM", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).pack(anchor="w")
        ram_val = tk.Label(c_ram, text="0.0 / 16 GB", font=("Segoe UI", 16, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        ram_val.pack(anchor="w", pady=(8, 4))
        ram_sub = tk.Label(c_ram, text="Load: 0%", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        ram_sub.pack(anchor="w")

        c_disk = self._make_card(cards_row, padx=14, pady=12)
        c_disk.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        disk_title = tk.Label(c_disk, text="DISK / PING", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"], cursor="hand2")
        disk_title.pack(anchor="w")
        disk_val = tk.Label(c_disk, text="C:", font=("Segoe UI", 18, "bold"), fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        disk_val.pack(anchor="w", pady=(6, 4))
        disk_sub = tk.Label(c_disk, text="C: 0% • -- ms", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"], cursor="hand2")
        disk_sub.pack(anchor="w")
        for w in (c_disk, disk_title, disk_val, disk_sub):
            w.bind("<Button-1>", lambda _e: self._cycle_disk())

        self._widgets.update({
            "cpu_val": cpu_val, "cpu_sub": cpu_sub,
            "gpu_name": gpu_name_lbl, "gpu_sub": gpu_sub,
            "ram_val": ram_val, "ram_sub": ram_sub,
            "disk_val": disk_val, "disk_sub": disk_sub,
        })

        # Bottom Control Bar
        bot_bar = self._make_card(ov, padx=16, pady=10)
        bot_bar.grid(row=2, column=0, sticky="ew")
        tk.Label(bot_bar, text="Power Plan", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"]).pack(side="left", padx=(0, 10))
        pp_dd = DarkDropdown(
            bot_bar, p, options=list(self.power_options_map.keys()),
            initial_text=self.selected_power_label,
            on_select=self._on_power_plan_picked, width_chars=26
        )
        pp_dd.pack(side="left")
        if self.optimizer.is_boosted:
            pp_dd.set_disabled(True)

        hud_btn = self._make_btn(bot_bar, "Toggle Mini HUD", self.toggle_overlay_clicked, padx=12, pady=5)
        hud_btn.pack(side="right", padx=(8, 0))
        ram_btn = self._make_btn(bot_bar, "Trim Memory", self.clean_ram_clicked, padx=12, pady=5)
        ram_btn.pack(side="right")

        self._widgets["power_dd"] = pp_dd
        self._widgets["hud_btn"] = hud_btn
        self._widgets["ram_btn"] = ram_btn

        # --- Tab 2: Telemetry ---
        tel = self._make_card(tab_host, padx=18, pady=16)
        self._tab_frames["Telemetry"] = tel
        tk.Label(tel, text="Hardware & Process Telemetry", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_card"]).pack(anchor="w", pady=(0, 10))

        sel_row = tk.Frame(tel, bg=p["bg_card"])
        sel_row.pack(fill="x", pady=(0, 12))
        gpu_opts = [f"GPU {g['index']}: {g['short_name']}" for g in self.monitor.gpus]
        disk_opts = [f"Disk {d['index']}: {d['letter']}:" for d in self.monitor.drives]
        mon_opts = [m["label"] for m in self.monitor.attached_monitors]

        gpu_dd = DarkDropdown(sel_row, p, gpu_opts, gpu_opts[self.monitor.selected_gpu_index], self._on_gpu_picked, width_chars=20)
        gpu_dd.pack(side="left", padx=(0, 8))
        disk_dd = DarkDropdown(sel_row, p, disk_opts, disk_opts[self.monitor.selected_disk_index], self._on_disk_picked, width_chars=14)
        disk_dd.pack(side="left", padx=(0, 8))
        mon_dd = DarkDropdown(sel_row, p, mon_opts, mon_opts[self.monitor.selected_monitor_index], self._on_mon_picked, width_chars=18)
        mon_dd.pack(side="left")

        proc_list = tk.Listbox(
            tel, bg=p["bg_main"], fg=p["text_secondary"],
            selectbackground=p["bg_elevated"], selectforeground=p["text_primary"],
            font=FONTS["mono"], relief="flat", highlightthickness=1, highlightbackground=p["border"]
        )
        proc_list.pack(fill="both", expand=True)
        self._widgets["proc_list"] = proc_list

        # --- Tab 3: Power Plan ---
        pp_tab = self._make_card(tab_host, padx=20, pady=18)
        self._tab_frames["Power Plan"] = pp_tab
        tk.Label(pp_tab, text="Dynamic Power Plan & State Restoration", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_card"]).pack(anchor="w", pady=(0, 8))
        init_lbl = tk.Label(
            pp_tab,
            text=f"Initial System Plan: {self._get_active_power_name()} (Auto-restored on Disable / Exit)",
            font=FONTS["body"], fg=p["accent"], bg=p["bg_card"]
        )
        init_lbl.pack(anchor="w", pady=(0, 14))
        pp_row = tk.Frame(pp_tab, bg=p["bg_card"])
        pp_row.pack(fill="x", pady=(0, 16))
        self._make_btn(pp_row, "Rescan Windows Power Plans", self._rescan_power_plans, padx=14, pady=6).pack(side="left", padx=(0, 10))
        self._make_btn(pp_row, "Restore System Defaults", self.restore_all_clicked, padx=14, pady=6).pack(side="left")
        self._widgets["init_plan_lbl"] = init_lbl

        # --- Tab 4: Audit Log ---
        aud_tab = self._make_card(tab_host, padx=18, pady=16)
        self._tab_frames["Audit Log"] = aud_tab
        tk.Label(aud_tab, text="Safety Vault & Restore Audit", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_card"]).pack(anchor="w", pady=(0, 8))
        log_txt = tk.Text(
            aud_tab, bg=p["bg_main"], fg=p["text_secondary"],
            font=FONTS["mono"], relief="flat", highlightthickness=1, highlightbackground=p["border"], wrap="word"
        )
        log_txt.pack(fill="both", expand=True)
        self._widgets["log_text"] = log_txt

        self._select_nav_tab(self.active_nav_tab)

    def _select_nav_tab(self, tab_name: str):
        self.active_nav_tab = tab_name
        p = self.pal
        for name, frame in self._tab_frames.items():
            if name == tab_name:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_forget()
        for name, btn in self._nav_buttons.items():
            if name == tab_name:
                btn.configure(fg=p["text_primary"], bg=p["bg_elevated"], font=FONTS["body_bold"])
            else:
                btn.configure(fg=p["text_secondary"], bg=p["bg_sidebar"], font=FONTS["body"])

    # -----------------------------------------------------------------------
    # Layout 2: 02 Pro Telemetry Cockpit
    # -----------------------------------------------------------------------
    def _build_telemetry_layout(self, container: tk.Frame):
        p = self.pal
        container.rowconfigure(1, weight=1)
        container.columnconfigure(0, weight=1)

        # Header
        hdr = tk.Frame(container, bg=p["bg_sidebar"], padx=22, pady=12)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(hdr, text=f"{APP_NAME}", font=FONTS["title"], fg=p["text_primary"], bg=p["bg_sidebar"]).pack(side="left")

        fps_src = tk.Label(hdr, text="ETW Ready", font=FONTS["small"], fg=p["accent"], bg=p["accent_soft"], padx=10, pady=4)
        fps_src.pack(side="left", padx=12)

        boost_btn = self._make_btn(hdr, "Enable Boost", self.toggle_gaming_boost, primary=True, padx=16, pady=6)
        boost_btn.pack(side="right")

        upd_btn = self._make_btn(hdr, "Update", self.manual_check_update, padx=10, pady=5)
        upd_btn.pack(side="right", padx=(0, 8))

        if not self.admin_mode:
            self._make_btn(hdr, "Run As Admin", self.restart_as_admin, padx=10, pady=5).pack(side="right", padx=(0, 8))

        theme_dd = self._make_theme_dropdown(hdr)
        theme_dd.pack(side="right", padx=(0, 10))

        self._widgets.update({"fps_src": fps_src, "boost_btn": boost_btn, "update_btn": upd_btn})

        # Main 60/40 Split
        body = tk.Frame(container, bg=p["bg_main"], padx=22, pady=16)
        body.grid(row=1, column=0, sticky="nsew")
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # Left 60%: Big Telemetry Chart
        left_card = self._make_card(body, padx=20, pady=18)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left_card.rowconfigure(2, weight=1)
        left_card.columnconfigure(0, weight=1)

        tk.Label(left_card, text="REAL-TIME FPS & FRAMETIME", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).grid(row=0, column=0, sticky="w")
        stats_row = tk.Frame(left_card, bg=p["bg_card"])
        stats_row.grid(row=1, column=0, sticky="ew", pady=(10, 14))
        stats_row.columnconfigure((0, 1, 2, 3), weight=1)

        fps_big = tk.Label(stats_row, text="-- FPS", font=("Segoe UI", 26, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        fps_big.grid(row=0, column=0, sticky="w")
        fps_low = tk.Label(stats_row, text="1% LOW: --", font=FONTS["mono_bold"], fg=p["warn"], bg=p["bg_card"])
        fps_low.grid(row=0, column=1, sticky="w")
        fps_ft = tk.Label(stats_row, text="-- ms", font=FONTS["mono_bold"], fg=p["text_secondary"], bg=p["bg_card"])
        fps_ft.grid(row=0, column=2, sticky="w")
        hz_lbl = tk.Label(stats_row, text="SYNC -- Hz", font=FONTS["mono_bold"], fg=p["info"], bg=p["bg_card"])
        hz_lbl.grid(row=0, column=3, sticky="e")

        spark = SparklineCanvas(left_card, p, height=260)
        spark.grid(row=2, column=0, sticky="nsew")

        self._widgets.update({"fps_big": fps_big, "fps_low": fps_low, "fps_ft": fps_ft, "hz_lbl": hz_lbl, "sparkline": spark})

        # Right 40%: Stacked Hardware Cards
        right_col = tk.Frame(body, bg=p["bg_main"])
        right_col.grid(row=0, column=1, sticky="nsew")
        right_col.rowconfigure((0, 1, 2, 3), weight=1)
        right_col.columnconfigure(0, weight=1)

        c_gpu = self._make_card(right_col, padx=16, pady=10)
        c_gpu.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        gpu_name_lbl = tk.Label(c_gpu, text="GPU 0 (Click to cycle)", font=FONTS["subheader"], fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        gpu_name_lbl.pack(anchor="w")
        gpu_sub = tk.Label(c_gpu, text="0% • 0C • VRAM 0/0 MB", font=FONTS["mono"], fg=p["text_secondary"], bg=p["bg_card"])
        gpu_sub.pack(anchor="w", pady=(4, 6))
        gpu_bar = FlatProgressBar(c_gpu, bg=p["bg_card"], track=p["border"], accent=p["accent"])
        gpu_bar.pack(fill="x")
        c_gpu.bind("<Button-1>", lambda _e: self._cycle_gpu())
        gpu_name_lbl.bind("<Button-1>", lambda _e: self._cycle_gpu())

        c_cpu = self._make_card(right_col, padx=16, pady=10)
        c_cpu.grid(row=1, column=0, sticky="nsew", pady=4)
        cpu_val = tk.Label(c_cpu, text="CPU 0%", font=FONTS["subheader"], fg=p["text_primary"], bg=p["bg_card"])
        cpu_val.pack(anchor="w")
        cpu_sub = tk.Label(c_cpu, text="15.6ms Standard Timer", font=FONTS["mono"], fg=p["text_secondary"], bg=p["bg_card"])
        cpu_sub.pack(anchor="w", pady=(4, 6))
        cpu_bar = FlatProgressBar(c_cpu, bg=p["bg_card"], track=p["border"], accent=p["info"])
        cpu_bar.pack(fill="x")

        c_ram = self._make_card(right_col, padx=16, pady=10)
        c_ram.grid(row=2, column=0, sticky="nsew", pady=4)
        ram_val = tk.Label(c_ram, text="RAM 0.0 / 16.0 GB", font=FONTS["subheader"], fg=p["text_primary"], bg=p["bg_card"])
        ram_val.pack(anchor="w")
        ram_sub = tk.Label(c_ram, text="Load: 0%", font=FONTS["mono"], fg=p["text_secondary"], bg=p["bg_card"])
        ram_sub.pack(anchor="w", pady=(4, 6))
        ram_bar = FlatProgressBar(c_ram, bg=p["bg_card"], track=p["border"], accent=p["accent"])
        ram_bar.pack(fill="x")

        c_dsk = self._make_card(right_col, padx=16, pady=10)
        c_dsk.grid(row=3, column=0, sticky="nsew", pady=(8, 0))
        disk_val = tk.Label(c_dsk, text="STORAGE & NET (Click to cycle disk)", font=FONTS["subheader"], fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        disk_val.pack(anchor="w")
        disk_sub = tk.Label(c_dsk, text="C: 0% • Ping -- ms", font=FONTS["mono"], fg=p["text_secondary"], bg=p["bg_card"])
        disk_sub.pack(anchor="w", pady=(4, 6))
        disk_bar = FlatProgressBar(c_dsk, bg=p["bg_card"], track=p["border"], accent=p["warn"])
        disk_bar.pack(fill="x")
        c_dsk.bind("<Button-1>", lambda _e: self._cycle_disk())
        disk_val.bind("<Button-1>", lambda _e: self._cycle_disk())

        self._widgets.update({
            "gpu_name": gpu_name_lbl, "gpu_sub": gpu_sub, "gpu_bar": gpu_bar,
            "cpu_val": cpu_val, "cpu_sub": cpu_sub, "cpu_bar": cpu_bar,
            "ram_val": ram_val, "ram_sub": ram_sub, "ram_bar": ram_bar,
            "disk_val": disk_val, "disk_sub": disk_sub, "disk_bar": disk_bar,
        })

        # Bottom Control Bar
        bot = tk.Frame(container, bg=p["bg_sidebar"], padx=22, pady=12)
        bot.grid(row=2, column=0, sticky="ew")
        pp_dd = DarkDropdown(bot, p, list(self.power_options_map.keys()), self.selected_power_label, self._on_power_plan_picked, width_chars=24)
        pp_dd.pack(side="left")
        if self.optimizer.is_boosted:
            pp_dd.set_disabled(True)

        tk.Label(bot, text="State Vault Protected", font=FONTS["small"], fg=p["accent"], bg=p["bg_sidebar"]).pack(side="left", padx=14)
        self._make_btn(bot, "Restore Defaults", self.restore_all_clicked, padx=12, pady=5).pack(side="right")
        hud_btn = self._make_btn(bot, "Toggle Mini HUD", self.toggle_overlay_clicked, padx=12, pady=5)
        hud_btn.pack(side="right", padx=(0, 8))
        ram_btn = self._make_btn(bot, "Trim Memory", self.clean_ram_clicked, padx=12, pady=5)
        ram_btn.pack(side="right", padx=(0, 8))

        self._widgets.update({"power_dd": pp_dd, "hud_btn": hud_btn, "ram_btn": ram_btn})

    # -----------------------------------------------------------------------
    # Layout 3: 05 Modern Bento Grid Dark
    # -----------------------------------------------------------------------
    def _build_bento_layout(self, container: tk.Frame):
        p = self.pal
        container.rowconfigure(1, weight=1)
        container.columnconfigure(0, weight=1)

        # Header
        hdr = tk.Frame(container, bg=p["bg_main"], padx=24, pady=14)
        hdr.grid(row=0, column=0, sticky="ew")
        tk.Label(hdr, text=f"{APP_NAME}  •  v{APP_VERSION}", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_main"]).pack(side="left")

        upd_btn = self._make_btn(hdr, "Check Update", self.manual_check_update, padx=10, pady=5)
        upd_btn.pack(side="right")
        if not self.admin_mode:
            self._make_btn(hdr, "Run As Admin", self.restart_as_admin, padx=10, pady=5).pack(side="right", padx=(0, 8))
        theme_dd = self._make_theme_dropdown(hdr)
        theme_dd.pack(side="right", padx=(0, 10))
        self._widgets["update_btn"] = upd_btn

        # Bento Grid Body
        grid = tk.Frame(container, bg=p["bg_main"], padx=24, pady=4)
        grid.grid(row=1, column=0, sticky="nsew")
        grid.columnconfigure(0, weight=2)
        grid.columnconfigure(1, weight=1)
        grid.rowconfigure(0, weight=0)
        grid.rowconfigure(1, weight=1)
        grid.rowconfigure(2, weight=0)

        # Top-Left: Boost + Power Plan Bento Tile
        top_left = self._make_card(grid, padx=18, pady=14)
        top_left.grid(row=0, column=0, sticky="ew", padx=(0, 12), pady=(0, 12))
        status_lbl = tk.Label(top_left, text="Normal Mode", font=FONTS["header"], fg=p["text_primary"], bg=p["bg_card"])
        status_lbl.pack(side="left")
        boost_btn = self._make_btn(top_left, "Enable Boost", self.toggle_gaming_boost, primary=True, padx=16, pady=6)
        boost_btn.pack(side="right")
        pp_dd = DarkDropdown(top_left, p, list(self.power_options_map.keys()), self.selected_power_label, self._on_power_plan_picked, width_chars=22)
        pp_dd.pack(side="right", padx=(0, 12))
        if self.optimizer.is_boosted:
            pp_dd.set_disabled(True)

        # Center-Left: Large FPS Bento Tile
        fps_card = self._make_card(grid, padx=20, pady=18)
        fps_card.grid(row=1, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        fps_card.rowconfigure(1, weight=1)
        fps_card.columnconfigure(0, weight=1)

        fps_hdr = tk.Frame(fps_card, bg=p["bg_card"])
        fps_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        fps_big = tk.Label(fps_hdr, text="-- FPS", font=("Segoe UI", 32, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        fps_big.pack(side="left")
        fps_meta = tk.Frame(fps_hdr, bg=p["bg_card"])
        fps_meta.pack(side="right", anchor="e")
        fps_ft = tk.Label(fps_meta, text="-- ms frametime", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        fps_ft.pack(anchor="e")
        fps_low = tk.Label(fps_meta, text="1% Low: --", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        fps_low.pack(anchor="e")
        fps_src = tk.Label(fps_meta, text="ETW", font=FONTS["small"], fg=p["accent"], bg=p["bg_card"])
        fps_src.pack(anchor="e")

        spark = SparklineCanvas(fps_card, p, height=160)
        spark.grid(row=1, column=0, sticky="nsew")

        # Right Tall Bento Tile: GPU Circular Gauge
        gpu_card = self._make_card(grid, padx=18, pady=18)
        gpu_card.grid(row=0, column=1, rowspan=2, sticky="nsew", pady=(0, 12))
        gpu_name_lbl = tk.Label(gpu_card, text="GPU 0 (Click to cycle)", font=FONTS["subheader"], fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        gpu_name_lbl.pack(anchor="w")
        gpu_ring = CircularGauge(gpu_card, p, size=144)
        gpu_ring.pack(expand=True, pady=12)
        gpu_sub = tk.Label(gpu_card, text="0C • VRAM 0 / 0 MB", font=FONTS["mono"], fg=p["text_secondary"], bg=p["bg_card"])
        gpu_sub.pack(anchor="center")
        for w in (gpu_card, gpu_name_lbl, gpu_ring):
            w.bind("<Button-1>", lambda _e: self._cycle_gpu())

        # Bottom 4 Compact Bento Tiles
        bot_row = tk.Frame(grid, bg=p["bg_main"])
        bot_row.grid(row=2, column=0, columnspan=2, sticky="ew")
        bot_row.columnconfigure((0, 1, 2, 3), weight=1, uniform="b4")

        b_cpu = self._make_card(bot_row, padx=14, pady=10)
        b_cpu.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(b_cpu, text="CPU", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).pack(anchor="w")
        cpu_val = tk.Label(b_cpu, text="0%", font=("Segoe UI", 16, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        cpu_val.pack(anchor="w")
        cpu_sub = tk.Label(b_cpu, text="15.6ms", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        cpu_sub.pack(anchor="w")

        b_ram = self._make_card(bot_row, padx=14, pady=10)
        b_ram.grid(row=0, column=1, sticky="nsew", padx=6)
        tk.Label(b_ram, text="RAM", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).pack(anchor="w")
        ram_val = tk.Label(b_ram, text="0.0 / 16 GB", font=("Segoe UI", 14, "bold"), fg=p["text_primary"], bg=p["bg_card"])
        ram_val.pack(anchor="w")
        ram_sub = tk.Label(b_ram, text="Load: 0%", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        ram_sub.pack(anchor="w")

        b_dsk = self._make_card(bot_row, padx=14, pady=10)
        b_dsk.grid(row=0, column=2, sticky="nsew", padx=6)
        tk.Label(b_dsk, text="DISK / PING", font=FONTS["small"], fg=p["text_muted"], bg=p["bg_card"]).pack(anchor="w")
        disk_val = tk.Label(b_dsk, text="C:", font=("Segoe UI", 14, "bold"), fg=p["text_primary"], bg=p["bg_card"], cursor="hand2")
        disk_val.pack(anchor="w")
        disk_sub = tk.Label(b_dsk, text="0% • --ms", font=FONTS["small"], fg=p["text_secondary"], bg=p["bg_card"])
        disk_sub.pack(anchor="w")
        b_dsk.bind("<Button-1>", lambda _e: self._cycle_disk())
        disk_val.bind("<Button-1>", lambda _e: self._cycle_disk())

        b_act = self._make_card(bot_row, padx=14, pady=10)
        b_act.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        ram_btn = self._make_btn(b_act, "Trim Memory", self.clean_ram_clicked, padx=10, pady=4)
        ram_btn.pack(fill="x", pady=(0, 6))
        hud_btn = self._make_btn(b_act, "Toggle Mini HUD", self.toggle_overlay_clicked, padx=10, pady=4)
        hud_btn.pack(fill="x")

        self._widgets.update({
            "boost_status": status_lbl, "boost_btn": boost_btn, "power_dd": pp_dd,
            "fps_big": fps_big, "fps_ft": fps_ft, "fps_low": fps_low, "fps_src": fps_src, "sparkline": spark,
            "gpu_name": gpu_name_lbl, "gpu_ring": gpu_ring, "gpu_sub": gpu_sub,
            "cpu_val": cpu_val, "cpu_sub": cpu_sub,
            "ram_val": ram_val, "ram_sub": ram_sub,
            "disk_val": disk_val, "disk_sub": disk_sub,
            "ram_btn": ram_btn, "hud_btn": hud_btn,
        })

    # -----------------------------------------------------------------------
    # Actions & Event Handlers
    # -----------------------------------------------------------------------
    def _on_power_plan_picked(self, selected_text: str):
        self.selected_power_label = selected_text
        self.selected_target_scheme_guid = self.power_options_map.get(selected_text, "AUTO")
        self.log_message(f"[PLAN] Target power plan: {selected_text}")

    def _rescan_power_plans(self):
        self.power_schemes = get_available_power_schemes()
        self._build_power_options()
        if "power_dd" in self._widgets:
            self._widgets["power_dd"].set_options(list(self.power_options_map.keys()), self.selected_power_label)
        if "init_plan_lbl" in self._widgets:
            self._widgets["init_plan_lbl"].configure(
                text=f"Initial System Plan: {self._get_active_power_name()} (Auto-restored on Disable / Exit)"
            )
        self.log_message(f"[PLAN] Rescanned power schemes: {len(self.power_schemes)} found.")

    def _on_gpu_picked(self, text: str):
        for i, g in enumerate(self.monitor.gpus):
            if text.startswith(f"GPU {g['index']}:"):
                self.monitor.selected_gpu_index = i
                self.log_message(f"[GPU] Switched to GPU {i} ({g['name']})")
                break

    def _on_disk_picked(self, text: str):
        for i, d in enumerate(self.monitor.drives):
            if text.startswith(f"Disk {d['index']}:"):
                self.monitor.selected_disk_index = i
                self.log_message(f"[DISK] Switched to {d['label']}")
                break

    def _on_mon_picked(self, text: str):
        for i, m in enumerate(self.monitor.attached_monitors):
            if m["label"] == text:
                self.monitor.selected_monitor_index = i
                self.log_message(f"[DISPLAY] Switched to {m['full_label']}")
                break

    def _cycle_gpu(self):
        if len(self.monitor.gpus) > 1:
            self.monitor.selected_gpu_index = (self.monitor.selected_gpu_index + 1) % len(self.monitor.gpus)
            self._apply_snapshot_to_widgets(self.monitor.get_snapshot())

    def _cycle_disk(self):
        if len(self.monitor.drives) > 1:
            self.monitor.selected_disk_index = (self.monitor.selected_disk_index + 1) % len(self.monitor.drives)
            self._apply_snapshot_to_widgets(self.monitor.get_snapshot())

    def _sync_boost_visuals(self):
        p = self.pal
        is_on = self.optimizer.is_boosted
        if "boost_dot" in self._widgets:
            self._widgets["boost_dot"].configure(fg=p["accent"] if is_on else p["text_muted"])
        if "boost_status" in self._widgets:
            self._widgets["boost_status"].configure(
                text="Gaming Boost: Active" if is_on else "Normal Mode",
                fg=p["accent"] if is_on else p["text_primary"]
            )
        if "boost_btn" in self._widgets:
            if is_on:
                self._widgets["boost_btn"].configure(
                    text="Disable Boost", bg=p["bg_elevated"], fg=p["text_primary"],
                    highlightbackground=p["border"]
                )
            else:
                self._widgets["boost_btn"].configure(
                    text="Enable Boost", bg=p["accent"], fg="#052E16",
                    highlightbackground=p["accent"]
                )
        if "power_dd" in self._widgets:
            self._widgets["power_dd"].set_disabled(is_on)

    def toggle_gaming_boost(self):
        if not self.optimizer.is_boosted:
            res = self.optimizer.enable_gaming_boost(target_power_guid=self.selected_target_scheme_guid)
            self.log_message("[BOOST] Gaming Mode Activated (1.0ms Timer, Power Plan, TCP).")
            if res.get("boosted_games"):
                self.log_message(f"[GAME] Elevated priority: {', '.join(res['boosted_games'])}")
        else:
            self.optimizer.safe_revert()
            self.log_message("[RESTORE] Restored initial power plan & default Windows settings.")
        self._sync_boost_visuals()

    def clean_ram_clicked(self):
        if "ram_btn" in self._widgets:
            self._widgets["ram_btn"].configure(text="Cleaning...", state="disabled")

        def _task():
            res = self.memory_mgr.safe_purge_ram()
            self._safe_ui_after(lambda: self._on_ram_cleaned(res["freed_mb"], res["trimmed_processes"]))

        threading.Thread(target=_task, daemon=True).start()

    def _on_ram_cleaned(self, freed_mb, count):
        if "ram_btn" in self._widgets:
            self._widgets["ram_btn"].configure(text="Trim Memory", state="normal")
        self.log_message(f"[RAM] Trimmed working sets across {count} processes (~{freed_mb:.1f} MB freed).")
        messagebox.showinfo(
            "Safe Memory Clean",
            f"Trimmed working sets across {count} processes.\n"
            f"Freed approximate: {freed_mb:.1f} MB\n\n"
            "No applications were closed."
        )

    def _sync_hud_button_state(self):
        if self._closing or "hud_btn" not in self._widgets:
            return
        p = self.pal
        try:
            if self.overlay.is_visible:
                self._widgets["hud_btn"].configure(text="Mini HUD: Active", fg=p["accent"], highlightbackground=p["accent"])
            else:
                self._widgets["hud_btn"].configure(text="Toggle Mini HUD", fg=p["text_primary"], highlightbackground=p["border"])
        except tk.TclError:
            pass

    def toggle_overlay_clicked(self):
        self.overlay.toggle()
        self._sync_hud_button_state()
        self.log_message("[HUD] Mini HUD opened." if self.overlay.is_visible else "[HUD] Mini HUD closed.")

    def restore_all_clicked(self):
        self.optimizer.safe_revert()
        self._sync_boost_visuals()
        self.log_message("[RESTORE] All settings restored to pre-boost defaults.")
        messagebox.showinfo("System Restore", "All system settings, power plans, and timer states have been restored.")

    def restart_as_admin(self):
        if self.admin_mode:
            return
        try:
            exe_or_py = sys.executable
            args = None if getattr(sys, "frozen", False) else f'"{os.path.abspath(sys.argv[0])}"'
            ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_or_py, args, None, 1)
            if int(ret) > 32:
                self.on_close()
            else:
                self.log_message("[INFO] Administrator elevation cancelled.")
        except Exception as e:
            messagebox.showerror("Elevation Error", f"Could not elevate: {e}")

    def log_message(self, text: str):
        self.audit_history.append(text)
        if len(self.audit_history) > 250:
            self.audit_history = self.audit_history[-250:]
        if "log_text" in self._widgets:
            try:
                self._widgets["log_text"].insert("end", f"{text}\n")
                self._widgets["log_text"].see("end")
            except tk.TclError:
                pass

    def _replay_audit_log(self):
        if "log_text" in self._widgets:
            w = self._widgets["log_text"]
            w.delete("1.0", "end")
            for line in self.audit_history:
                w.insert("end", f"{line}\n")
            w.see("end")

    # -----------------------------------------------------------------------
    # Live UI Refresh Loop
    # -----------------------------------------------------------------------
    def _apply_snapshot_to_widgets(self, snap: dict):
        p = self.pal
        w = self._widgets

        # 1. FPS & Sparkline
        fps_info = snap.get("fps_info", {})
        fps_status = fps_info.get("status", "")
        actual_fps = fps_info.get("fps") or snap.get("actual_game_fps")
        ft_ms = fps_info.get("frametime_ms")
        fps_1pct = fps_info.get("fps_1pct_low")
        fps_src = fps_info.get("source", "")
        fps_proc = fps_info.get("process_name", "")
        hz = snap.get("display_hz", 60)

        if fps_status == "LIVE" and actual_fps is not None and actual_fps > 0:
            self.fps_history.append(actual_fps)
            if len(self.fps_history) > 40:
                self.fps_history = self.fps_history[-40:]
            if "fps_big" in w:
                w["fps_big"].configure(text=f"{actual_fps} FPS", fg=p["accent"])
            if "fps_ft" in w:
                w["fps_ft"].configure(text=f"{ft_ms:.1f} ms frametime" if ft_ms else "-- ms")
            if "fps_low" in w:
                w["fps_low"].configure(text=f"1% Low: {fps_1pct}" if fps_1pct else "1% Low: --")
            if "fps_src" in w:
                proc_s = f" • {fps_proc}" if fps_proc else ""
                w["fps_src"].configure(text=f"Source: {fps_src} Native{proc_s}", fg=p["accent"])
        elif fps_status == "NEED_ADMIN":
            if "fps_big" in w:
                w["fps_big"].configure(text=f"{hz} Hz", fg=p["warn"])
            if "fps_ft" in w:
                w["fps_ft"].configure(text="Native ETW requires Admin")
            if "fps_low" in w:
                w["fps_low"].configure(text="Click 'Run As Admin'")
            if "fps_src" in w:
                w["fps_src"].configure(text="Source: Need Admin (ETW)", fg=p["warn"])
        elif fps_status == "STANDBY":
            if "fps_big" in w:
                w["fps_big"].configure(text=f"{hz} Hz", fg=p["text_primary"])
            if "fps_ft" in w:
                w["fps_ft"].configure(text="Waiting for 3D game...")
            if "fps_low" in w:
                w["fps_low"].configure(text="1% Low: Standby")
            if "fps_src" in w:
                w["fps_src"].configure(text="Source: ETW Ready", fg=p["info"])
        else:
            if "fps_big" in w:
                w["fps_big"].configure(text=f"{hz} Hz", fg=p["text_secondary"])

        if "hz_lbl" in w:
            w["hz_lbl"].configure(text=f"SYNC {hz} Hz")
        if "sparkline" in w:
            w["sparkline"].set_values(self.fps_history)

        # 2. CPU
        cpu = snap.get("cpu_percent", 0.0)
        timer_txt = "1.0ms Timer" if self.optimizer.timer_resolution_active else "15.6ms Timer"
        if "cpu_val" in w:
            txt = f"CPU {cpu:.0f}%" if self.current_theme_key == "telemetry" else f"{cpu:.0f}%"
            w["cpu_val"].configure(text=txt)
        if "cpu_sub" in w:
            w["cpu_sub"].configure(text=timer_txt)
        if "cpu_bar" in w:
            w["cpu_bar"].set_value(cpu, p["danger"] if cpu > 85 else p["info"])

        # 3. GPU
        gpu = snap.get("active_gpu", {})
        gpu_pct = gpu.get("utilization", 0)
        gpu_temp = gpu.get("temp_c", 0)
        gpu_vram = gpu.get("vram_used_mb", 0)
        gpu_tot = gpu.get("vram_total_mb", 4096)
        gpu_short = gpu.get("short_name", "GPU")
        if "gpu_name" in w:
            w["gpu_name"].configure(text=gpu_short)
        if "gpu_sub" in w:
            temp_part = f" • {gpu_temp}C" if gpu_temp > 0 else ""
            w["gpu_sub"].configure(text=f"{gpu_pct}%{temp_part} • {gpu_vram}/{gpu_tot} MB")
        if "gpu_bar" in w:
            w["gpu_bar"].set_value(gpu_pct, p["danger"] if gpu_temp > 80 else p["accent"])
        if "gpu_ring" in w:
            w["gpu_ring"].set_value(gpu_pct, p["danger"] if gpu_temp > 80 else p["accent"])

        # 4. RAM
        ram = snap.get("ram", {})
        used = ram.get("used_gb", 0.0)
        total = ram.get("total_gb", 16.0)
        load = ram.get("load_percent", 0)
        if "ram_val" in w:
            prefix = "RAM " if self.current_theme_key == "telemetry" else ""
            w["ram_val"].configure(text=f"{prefix}{used:.1f} / {total:.0f} GB")
        if "ram_sub" in w:
            w["ram_sub"].configure(text=f"Load: {load}%")
        if "ram_bar" in w:
            w["ram_bar"].set_value(load, p["warn"] if load > 80 else p["accent"])

        # 5. Disk & Ping
        disk = snap.get("active_disk", {})
        active_pct = disk.get("active_time_pct", 0.0)
        letter = disk.get("letter", "C")
        ping = snap.get("ping_ms", -1)
        ping_txt = f"{ping} ms" if ping > 0 else "-- ms"
        if "disk_val" in w:
            w["disk_val"].configure(text=f"DISK {letter}:" if self.current_theme_key == "telemetry" else f"{letter}:")
        if "disk_sub" in w:
            w["disk_sub"].configure(text=f"{letter}: {active_pct:.0f}% • {ping_txt}")
        if "disk_bar" in w:
            w["disk_bar"].set_value(active_pct, p["danger"] if active_pct > 80 else p["warn"])

        # 6. Top Processes
        if "proc_list" in w:
            procs = snap.get("top_processes", [])
            if procs:
                w["proc_list"].delete(0, "end")
                for pr in procs:
                    w["proc_list"].insert("end", f"  {pr['name'][:24]:<24}  {pr['ram_mb']:>6.1f} MB   PID {pr['pid']}")

    def _refresh_ui_loop(self):
        if self._closing:
            return
        snap = self.monitor.get_snapshot()
        self._apply_snapshot_to_widgets(snap)
        for entry in self.optimizer.pop_logs():
            self.log_message(entry)
        self._refresh_after_id = self.root.after(1000, self._refresh_ui_loop)

    def _safe_ui_after(self, fn):
        if self._closing:
            return
        try:
            self.root.after(0, fn)
        except (tk.TclError, RuntimeError):
            pass

    # -----------------------------------------------------------------------
    # Hardened Auto-Updater
    # -----------------------------------------------------------------------
    def manual_check_update(self):
        if "update_btn" in self._widgets:
            self._widgets["update_btn"].configure(state="disabled", text="Checking...")
        threading.Thread(target=self._check_update, args=(True,), daemon=True).start()

    def _check_update(self, manual=False):
        try:
            if not _is_https_url(REMOTE_VERSION_URL):
                raise ValueError("Insecure update URL scheme")

            req = urllib.request.Request(REMOTE_VERSION_URL, headers={"User-Agent": "AeroBoost-Updater"})
            with urllib.request.urlopen(req, timeout=6) as resp:
                remote_raw = resp.read().decode("utf-8").strip()
            remote_ver_str = remote_raw.split("|")[0].strip()
            remote_ts = remote_raw.split("|")[1].strip() if "|" in remote_raw else ""

            if _parse_version_tuple(remote_ver_str) > _parse_version_tuple(APP_VERSION):
                def _ask():
                    if self._closing:
                        return
                    msg = (
                        f"New version available: v{remote_ver_str}"
                        + (f" ({remote_ts})" if remote_ts else "")
                        + f"\nCurrent version: v{APP_VERSION}\n\nDownload and install update now?"
                    )
                    if messagebox.askyesno("Update Available", msg):
                        self._start_auto_update()
                self._safe_ui_after(_ask)
            elif manual:
                self._safe_ui_after(lambda: messagebox.showinfo("Check Update", f"AeroBoost is up to date (v{APP_VERSION})."))
        except Exception:
            if manual:
                self._safe_ui_after(lambda: messagebox.showwarning("Check Update", "Failed to check for updates. Verify internet connection."))
        finally:
            if manual:
                self._safe_ui_after(lambda: self._widgets.get("update_btn") and self._widgets["update_btn"].configure(state="normal", text="Check Update"))

    def _start_auto_update(self):
        if not getattr(sys, "frozen", False):
            messagebox.showinfo("Source Mode", "Auto-update .exe runs when launched from AeroBoost.exe.")
            return
        if not _is_https_url(DIRECT_UPDATE_URL):
            messagebox.showerror("Update Error", "Update URL must use HTTPS.")
            return

        p = self.pal
        win = tk.Toplevel(self.root)
        win.title("Downloading AeroBoost Update...")
        win.geometry("380x110")
        win.resizable(False, False)
        win.configure(bg=p["bg_main"])
        win.transient(self.root)
        win.grab_set()

        lbl = tk.Label(win, text="Connecting to GitHub Releases...", font=FONTS["body_bold"], fg=p["text_primary"], bg=p["bg_main"], pady=14)
        lbl.pack()
        pbar = FlatProgressBar(win, width=320, height=8, bg=p["bg_main"], track=p["border"], accent=p["accent"])
        pbar.pack(pady=4)

        def _download():
            tmp_dir = None
            try:
                current_exe = sys.executable
                tmp_dir = tempfile.mkdtemp(prefix="aeroboost_upd_")
                new_exe = os.path.join(tmp_dir, "AeroBoost_update.exe")
                bat_path = os.path.join(tmp_dir, "aeroboost_self_update.bat")

                req = urllib.request.Request(DIRECT_UPDATE_URL, headers={"User-Agent": "AeroBoost-Updater"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    total = int(resp.headers.get("Content-Length", 0) or 0)
                    downloaded = 0
                    with open(new_exe, "wb") as f:
                        while True:
                            chunk = resp.read(65536)
                            if not chunk:
                                break
                            f.write(chunk)
                            downloaded += len(chunk)
                            if total > 0:
                                pct = (downloaded / total) * 100.0
                                self._safe_ui_after(lambda pc=pct: (
                                    pbar.set_value(pc, p["accent"]),
                                    lbl.configure(text=f"Downloading update... {pc:.0f}%")
                                ))

                ok_pe, pe_reason = _validate_pe_binary(new_exe, expected_len=total)
                if not ok_pe:
                    raise ValueError(pe_reason)

                safe_new = new_exe.replace("%", "%%")
                safe_cur = current_exe.replace("%", "%%")
                safe_dir = tmp_dir.replace("%", "%%")

                bat_script = (
                    "@echo off\r\n"
                    "set /a tries=0\r\n"
                    "timeout /t 2 /nobreak >nul\r\n"
                    ":retry\r\n"
                    f"move /y \"{safe_new}\" \"{safe_cur}\" >nul 2>&1\r\n"
                    "if errorlevel 1 (\r\n"
                    "    set /a tries+=1\r\n"
                    "    if %tries% GEQ 15 goto cleanup\r\n"
                    "    timeout /t 1 /nobreak >nul\r\n"
                    "    goto retry\r\n"
                    ")\r\n"
                    f"start \"\" \"{safe_cur}\"\r\n"
                    ":cleanup\r\n"
                    f"rmdir /s /q \"{safe_dir}\" >nul 2>&1\r\n"
                )
                with open(bat_path, "w", encoding="utf-8") as bf:
                    bf.write(bat_script)

                def _launch_swap():
                    win.destroy()
                    self.on_close()
                    subprocess.Popen(["cmd", "/c", bat_path], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
                    sys.exit(0)

                self._safe_ui_after(_launch_swap)
            except Exception as e:
                if tmp_dir and os.path.exists(tmp_dir):
                    shutil.rmtree(tmp_dir, ignore_errors=True)
                err = str(e)
                self._safe_ui_after(lambda: (win.destroy(), messagebox.showerror("Update Failed", f"Download failed:\n{err}")))

        threading.Thread(target=_download, daemon=True).start()

    def on_close(self):
        self._closing = True
        if self._refresh_after_id is not None:
            try:
                self.root.after_cancel(self._refresh_after_id)
            except Exception:
                pass
            self._refresh_after_id = None
        try:
            self.optimizer.safe_revert()
            self.monitor.stop_polling()
            self.overlay.hide()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
