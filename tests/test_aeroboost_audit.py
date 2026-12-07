"""
AeroBoost Security Audit, Bug-Hunt Regression, and Live Trial Run Test Suite.
"""
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from src import config
from src.core_optimizer import (
    OptimizerEngine,
    is_valid_guid,
    _is_allowed_registry_target,
    parse_power_schemes_output,
)
from src.fps_engine import (
    FPSEngine,
    compute_fps_metrics,
    compute_rtss_fps_from_entry,
    select_target_fps_pid,
)
from src.hardware_monitor import HardwareMonitor
from src.memory_manager import MemoryManager
from src.ui_main import AeroBoostApp, _is_https_url, _validate_pe_binary, _parse_version_tuple
from src.updater import verify_sha256, is_exe_dir_writable
from src.web_ui import AeroBoostBridge, get_web_dir, is_allowed_external_url


def get_active_power_guid() -> str:
    out = subprocess.check_output(["powercfg", "/getactivescheme"], shell=False, text=True)
    m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", out)
    return m.group(1).lower() if m else ""


class TestSecurityAudit(unittest.TestCase):
    def test_no_shell_true_in_src(self):
        """Static AST check: ensure shell=True is completely eliminated from src/*.py."""
        src_dir = os.path.join(PROJECT_ROOT, "src")
        for fname in os.listdir(src_dir):
            if not fname.endswith(".py"):
                continue
            fpath = os.path.join(src_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=fpath)
            for node in ast.walk(tree):
                if isinstance(node, ast.keyword) and node.arg == "shell":
                    if isinstance(node.value, ast.Constant) and node.value.value is True:
                        self.fail(f"Found shell=True in {fname}:{node.lineno}")

    def test_attacker_command_injection_in_vault_rejected(self):
        """Attacker injects '& calc.exe' into original_power_scheme in vault JSON."""
        self.assertFalse(is_valid_guid("381b4222-f694-41f0-9685-ff5bb260df2e & calc.exe"))
        self.assertFalse(is_valid_guid("381b4222-f694-41f0-9685-ff5bb260df2e | whoami"))
        self.assertTrue(is_valid_guid("381b4222-f694-41f0-9685-ff5bb260df2e"))

        with tempfile.TemporaryDirectory() as td:
            vault_path = os.path.join(td, "vault.json")
            with open(vault_path, "w", encoding="utf-8") as f:
                json.dump({
                    "is_boosted": True,
                    "original_power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e & calc.exe",
                    "registry_backups": {},
                }, f)
            with patch("src.core_optimizer.STATE_BACKUP_FILE", vault_path):
                eng = OptimizerEngine()
                self.assertIsNone(eng.original_power_scheme)

    def test_attacker_arbitrary_registry_lpe_in_vault_rejected(self):
        """Attacker tampers vault to write to HKLM\\...\\Run on next Admin revert."""
        self.assertFalse(_is_allowed_registry_target(
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "EvilBackdoor"
        ))
        self.assertFalse(_is_allowed_registry_target(
            r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\..\Evil", "TcpAckFrequency"
        ))
        self.assertTrue(_is_allowed_registry_target(
            r"SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\{12345678-1234-1234-1234-1234567890AB}",
            "TcpAckFrequency"
        ))

        with tempfile.TemporaryDirectory() as td:
            vault_path = os.path.join(td, "vault.json")
            with open(vault_path, "w", encoding="utf-8") as f:
                json.dump({
                    "is_boosted": True,
                    "original_power_scheme": "381b4222-f694-41f0-9685-ff5bb260df2e",
                    "registry_backups": {
                        "evil": {
                            "exists": True,
                            "type": 1,
                            "val": "cmd.exe /c evil",
                            "sub_path": r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run",
                            "val_name": "EvilBackdoor"
                        }
                    },
                }, f)
            with patch("src.core_optimizer.STATE_BACKUP_FILE", vault_path):
                eng = OptimizerEngine()
                self.assertEqual(eng.registry_backups, {})

    def test_updater_https_and_pe_validation(self):
        """Verify updater rejects non-HTTPS URLs and non-PE/truncated downloads."""
        self.assertTrue(_is_https_url("https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe"))
        self.assertFalse(_is_https_url("http://github.com/evil.exe"))
        self.assertFalse(_is_https_url("file:///C:/evil.exe"))

        self.assertEqual(_parse_version_tuple("1.0.2"), (1, 0, 2))
        self.assertEqual(_parse_version_tuple("1.0.10-rc1"), (1, 0, 10, 1))

        with tempfile.TemporaryDirectory() as td:
            fake_html = os.path.join(td, "fake.exe")
            with open(fake_html, "wb") as f:
                f.write(b"<html>404 Not Found</html>" * 100_000)
            ok, _ = _validate_pe_binary(fake_html)
            self.assertFalse(ok)

            tiny_mz = os.path.join(td, "tiny.exe")
            with open(tiny_mz, "wb") as f:
                f.write(b"MZ" + b"\x00" * 100)
            ok2, _ = _validate_pe_binary(tiny_mz)
            self.assertFalse(ok2)

            valid_mz = os.path.join(td, "valid.exe")
            with open(valid_mz, "wb") as f:
                f.write(b"MZ" + b"\x00" * 1_200_000)
            ok3, _ = _validate_pe_binary(valid_mz, expected_len=1_200_002)
            self.assertTrue(ok3)

            import hashlib
            digest = hashlib.sha256(b"MZ" + b"\x00" * 1_200_000).hexdigest()
            ok_sha, _ = verify_sha256(valid_mz, digest)
            self.assertTrue(ok_sha)
            bad_sha, _ = verify_sha256(valid_mz, "0" * 64)
            self.assertFalse(bad_sha)
            self.assertTrue(is_exe_dir_writable(valid_mz))


class TestCoreAndHardware(unittest.TestCase):
    def test_multilingual_powercfg_parser_with_parens(self):
        sample = (
            "Skema Daya yang Ada (* Aktif)\n"
            "-----------------------------------\n"
            "GUID Skema Daya: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced (Default)) *\n"
            "GUID Skema Daya: 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c  (High performance)\n"
        )
        parsed = parse_power_schemes_output(sample)
        self.assertEqual(len(parsed), 2)
        self.assertTrue(parsed[0]["is_active"])
        self.assertEqual(parsed[0]["name"], "Balanced (Default)")
        self.assertFalse(parsed[1]["is_active"])

    def test_non_admin_revert_preserves_pending_registry_vault(self):
        with tempfile.TemporaryDirectory() as td:
            vault_path = os.path.join(td, "vault.json")
            with patch("src.core_optimizer.STATE_BACKUP_FILE", vault_path), \
                 patch("src.core_optimizer.is_admin", return_value=False):
                eng = OptimizerEngine()
                eng.is_boosted = True
                eng.registry_backups = {
                    "k": {
                        "exists": False,
                        "sub_path": r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Multimedia\SystemProfile",
                        "val_name": "NetworkThrottlingIndex",
                    }
                }
                eng.safe_revert()
                self.assertTrue(os.path.exists(vault_path))
                self.assertEqual(len(eng.registry_backups), 1)

    def test_memory_and_hardware_monitor_snapshot(self):
        ram = MemoryManager.get_ram_info()
        self.assertGreater(ram["total_gb"], 1.0)
        self.assertGreaterEqual(ram["load_percent"], 0)

        mon = HardwareMonitor()
        try:
            mon.update_metrics()
            snap = mon.get_snapshot()
            self.assertIn("cpu_percent", snap)
            self.assertGreaterEqual(len(snap["drives"]), 1)
            self.assertGreaterEqual(len(snap["monitors"]), 1)
            self.assertGreaterEqual(len(snap["gpus"]), 1)
            # Ensure snapshot returns independent copies
            snap["ram"]["load_percent"] = 999
            self.assertNotEqual(mon.get_snapshot()["ram"]["load_percent"], 999)
            # Ensure RTSS query does not crash on 64-bit
            _ = mon.query_rtss_fps()
        finally:
            mon.stop_polling()

    def test_fps_engine_math_and_diagnostics(self):
        """Test exact 60 FPS + 1% Low QPC math, RTSS v2 math, and diagnostic statuses."""
        qpc_freq = 10_000_000  # 10 MHz
        now_qpc = 100_000_000_000
        # 60 FPS stream: 60 frames over 1 second (16.6667ms each)
        step = int(qpc_freq / 60)
        ts_60 = [now_qpc - (60 - i) * step for i in range(61)]
        res = compute_fps_metrics(ts_60, qpc_freq, now_qpc)
        self.assertIsNotNone(res)
        fps, ft_ms, low_1pct = res
        self.assertEqual(fps, 60)
        self.assertAlmostEqual(ft_ms, 16.67, delta=0.1)
        self.assertEqual(low_1pct, 60)

        # Inject a 50ms stutter frame (20 FPS 1% low) into 100-frame stream
        ts_stutter = [now_qpc - (100 - i) * step for i in range(100)]
        ts_stutter.append(ts_stutter[-1] + int(0.050 * qpc_freq))
        res_stutter = compute_fps_metrics(ts_stutter, qpc_freq, ts_stutter[-1])
        self.assertIsNotNone(res_stutter)
        self.assertEqual(res_stutter[2], 20)

        # RTSS v2 entry math (500ms interval with 72 frames = 144 FPS)
        rtss_res = compute_rtss_fps_from_entry(1000, 1500, 72, 0)
        self.assertEqual(rtss_res, (144, 6.94))
        # Fallback to dwFrameTime (8333 us = 120 FPS)
        rtss_fb = compute_rtss_fps_from_entry(0, 0, 0, 8333)
        self.assertEqual(rtss_fb, (120, 8.33))

        # Diagnostic statuses & safe start/stop lifecycle
        eng = FPSEngine()
        eng.etw_state = "NEED_ADMIN"
        with patch.object(eng, "query_rtss_fps", return_value=None):
            info = eng.get_fps_info()
            self.assertEqual(info["status"], "NEED_ADMIN")
            self.assertIn("Admin", info["reason"])

        eng.etw_state = "ACTIVE"
        with patch.object(eng, "query_rtss_fps", return_value=None):
            info2 = eng.get_fps_info()
            self.assertEqual(info2["status"], "STANDBY")

        # Real start/stop call (either ACTIVE if Admin or NEED_ADMIN if standard user; must never crash)
        eng_real = FPSEngine()
        eng_real.start()
        self.assertIn(eng_real.etw_state, ("ACTIVE", "NEED_ADMIN", "ERROR"))
        eng_real.stop()

    def test_fps_ignores_chrome_and_sticks_to_game(self):
        """Chrome 165Hz frames must be ignored and eFootball 90Hz must stay sticky-locked."""
        qpc_freq = 10_000_000
        now_qpc = 100_000_000_000
        # Chrome emits newer 165Hz frames, eFootball emits 90Hz frames slightly earlier
        ts_chrome = [now_qpc - int(i * qpc_freq / 165) for i in range(60, -1, -1)]
        ts_game = [now_qpc - int(0.2 * qpc_freq) - int(i * qpc_freq / 90) for i in range(45, -1, -1)]
        candidates = {101: ts_chrome, 202: ts_game}
        pid_names = {101: "chrome.exe", 202: "eFootball.exe"}

        # Even if Chrome is foreground, Chrome is filtered out and eFootball is picked
        ordered = select_target_fps_pid(candidates, pid_names, fg_pid=101, locked_pid=None, now_qpc=now_qpc, qpc_freq=qpc_freq)
        self.assertEqual(ordered, [202])

        # If another non-ignored process (303) also appears while foreground is AeroBoost/Chrome,
        # sticky locked_pid=202 stays first
        ts_other = [now_qpc - int(i * qpc_freq / 60) for i in range(30, -1, -1)]
        candidates[303] = ts_other
        pid_names[303] = "blender.exe"
        ordered_sticky = select_target_fps_pid(candidates, pid_names, fg_pid=101, locked_pid=202, now_qpc=now_qpc, qpc_freq=qpc_freq)
        self.assertEqual(ordered_sticky[0], 202)

    def test_open_external_url_allowlist_and_help_tab(self):
        """Ensure open_external_url only allows official GitHub URLs and Help tab exists in UI."""
        self.assertTrue(is_allowed_external_url("https://github.com/asdofficial/aeroboost"))
        self.assertTrue(is_allowed_external_url("https://github.com/asdofficial/aeroboost/releases"))
        self.assertTrue(is_allowed_external_url("https://github.com/asdofficial/aeroboost/issues"))
        self.assertFalse(is_allowed_external_url("http://github.com/asdofficial/aeroboost"))
        self.assertFalse(is_allowed_external_url("file:///C:/Windows/System32/calc.exe"))
        self.assertFalse(is_allowed_external_url("javascript:alert(1)"))
        self.assertFalse(is_allowed_external_url("https://evil.com/aeroboost"))
        self.assertFalse(is_allowed_external_url("https://github.com/asdofficial/aeroboost-fake"))

        index_path = os.path.join(get_web_dir(), "index.html")
        with open(index_path, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertIn('data-nav="Help"', html)
        self.assertIn('id="tab-Help"', html)
        self.assertIn("open_external_url", html)


class TestLiveTrialRun(unittest.TestCase):
    def test_live_gui_boost_hud_and_full_restoration(self):
        """Full live trial run: launch GUI, poll sensors, toggle HUD, boost ON -> OFF, verify power scheme restored."""
        initial_guid = get_active_power_guid()
        self.assertTrue(is_valid_guid(initial_guid))

        root = tk.Tk()
        root.withdraw()
        app = AeroBoostApp(root)
        try:
            # Let polling and UI refresh run for ~2.5s
            deadline = time.time() + 2.5
            while time.time() < deadline:
                root.update()
                time.sleep(0.05)

            # Verify HUD open & hide callback sync
            app.toggle_overlay_clicked()
            root.update()
            self.assertTrue(app.overlay.is_visible)
            self.assertIn("Active", app._widgets["hud_btn"].cget("text"))

            app.overlay.hide()
            root.update()
            self.assertFalse(app.overlay.is_visible)
            self.assertIn("Toggle Mini HUD", app._widgets["hud_btn"].cget("text"))

            # Verify instant theme switching across all 3 layouts + persistence
            for th in ("telemetry", "bento", "minimalist"):
                app.switch_theme(th)
                root.update()
                self.assertEqual(app.current_theme_key, th)
                self.assertEqual(config.load_ui_settings().get("theme"), th)

            # Toggle Gaming Boost ON
            app.toggle_gaming_boost()
            root.update()
            self.assertTrue(app.optimizer.is_boosted)
            self.assertTrue(app.optimizer.timer_resolution_active)

            # Toggle Gaming Boost OFF (Restore)
            app.toggle_gaming_boost()
            root.update()
            self.assertFalse(app.optimizer.is_boosted)
            self.assertFalse(app.optimizer.timer_resolution_active)
        finally:
            app.on_close()

        after_guid = get_active_power_guid()
        self.assertEqual(initial_guid, after_guid, "Windows active power scheme was not restored!")

    def test_webview_bridge_state_themes_and_boost_restore(self):
        """Verify WebView2 HTML assets, AeroBoostBridge state, theme persistence, and boost restore."""
        web_dir = get_web_dir()
        index_path = os.path.join(web_dir, "index.html")
        hud_path = os.path.join(web_dir, "hud.html")
        self.assertTrue(os.path.exists(index_path))
        self.assertTrue(os.path.exists(hud_path))

        # Verify v2.2.0 branding, clean theme labels, and compact Mini HUD
        self.assertEqual(config.THEMES["minimalist"]["label"], "Minimal")
        self.assertEqual(config.THEMES["telemetry"]["label"], "Performance")
        self.assertEqual(config.THEMES["bento"]["label"], "Dashboard")

        with open(index_path, "r", encoding="utf-8") as f:
            index_html = f.read()
        self.assertIn("aeroLogoGrad", index_html)
        self.assertNotIn("01 Minimalist", index_html)
        self.assertNotIn("05 Bento", index_html)
        # XSS safety: no raw innerHTML interpolation of process/device names
        self.assertNotIn("${p.name", index_html)
        self.assertNotIn("${it.label", index_html)
        self.assertNotIn("${it.value", index_html)

        with open(hud_path, "r", encoding="utf-8") as f:
            hud_html = f.read()
        self.assertNotIn(">AERO<", hud_html)
        self.assertNotIn("h-ping", hud_html)
        self.assertIn("h-cpu", hud_html)
        self.assertIn("h-ram", hud_html)

        initial_guid = get_active_power_guid()
        bridge = AeroBoostBridge()
        bridge.start_backend()
        try:
            time.sleep(1.2)
            state = bridge.get_state()
            self.assertIn("fps_info", state)
            self.assertIn("power_options", state)
            cpu_temp = state.get("cpu_temp_c")
            if cpu_temp is not None:
                self.assertTrue(15 <= cpu_temp <= 115, f"Unexpected CPU temp: {cpu_temp}")

            hud_state = bridge.get_hud_state()
            self.assertIn("fps_text", hud_state)
            self.assertIn("CPU ", hud_state["cpu_text"])
            self.assertIn("°C", hud_state["cpu_text"])
            self.assertNotIn("ping_text", hud_state)

            for th in ("telemetry", "bento", "minimalist"):
                self.assertEqual(bridge.switch_theme(th), th)
                self.assertEqual(config.load_ui_settings().get("theme"), th)

            for pos in config.HUD_POSITIONS:
                self.assertEqual(bridge.set_hud_position(pos), pos)
                self.assertEqual(config.load_ui_settings().get("hud_position"), pos)
                hx, hy = bridge._compute_hud_coords(pos)
                self.assertGreaterEqual(hx, 0)
                self.assertGreaterEqual(hy, 0)
                # Verify coordinates stay inside 1920x1080 logical bounds even at 125% DPI
                with patch("src.web_ui._get_dpi_scale", return_value=1.25), \
                     patch("src.web_ui.get_system_monitors", return_value=[{"x": 0, "y": 0, "w": 1920, "h": 1080}]):
                    lx, ly = bridge._compute_hud_coords(pos)
                    self.assertLessEqual(lx + 400, 1536)
                    self.assertLessEqual(ly + 28, 864)
            bridge.set_hud_position("top-center")

            bridge.cycle_gpu()
            bridge.cycle_disk()
            self.assertTrue(bridge.set_auto_purge(True))
            self.assertTrue(config.load_ui_settings().get("auto_purge"))
            self.assertFalse(bridge.set_auto_purge(False))
            trim_res = bridge.trim_memory()
            self.assertIn("trimmed_processes", trim_res)

            # Verify direct NVML & boosted_pids dict structure
            _ = bridge.monitor._read_nvml_stats()
            self.assertIsInstance(bridge.optimizer.boosted_pids, dict)

            res_on = bridge.toggle_boost()
            self.assertTrue(res_on["is_boosted"])
            bridge.optimizer.check_and_boost_foreground_game()
            res_off = bridge.toggle_boost()
            self.assertFalse(res_off["is_boosted"])
        finally:
            bridge.stop_backend()

        self.assertEqual(initial_guid, get_active_power_guid())


if __name__ == "__main__":
    unittest.main()
