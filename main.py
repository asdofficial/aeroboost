"""
AeroBoost - Portable Game & System Optimizer
Entry point (Edge WebView2 primary UI with logged tkinter fallback)
"""
import ctypes
from datetime import datetime
import os
import signal
import sys
import traceback


def set_high_dpi():
    """Enable per-monitor DPI awareness for sharp fonts on Windows."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _log_startup_error(err_trace: str):
    try:
        from src.config import DATA_DIR
        log_path = os.path.join(DATA_DIR, "startup_error.log")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now().isoformat(timespec='seconds')}] WebView2 fallback triggered:\n{err_trace}\n")
    except Exception:
        pass


def main():
    set_high_dpi()
    try:
        from src.web_ui import launch_webview_app
        launch_webview_app()
        return
    except Exception:
        _log_startup_error(traceback.format_exc())

    import tkinter as tk
    from src.ui_main import AeroBoostApp

    root = tk.Tk()
    app = AeroBoostApp(root)

    def signal_handler(sig, frame):
        app.on_close()
        sys.exit(0)

    try:
        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)
    except Exception:
        pass

    root.mainloop()


if __name__ == "__main__":
    main()
