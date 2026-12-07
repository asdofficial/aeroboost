"""
AeroBoost - Portable Game & System Optimizer
Entry point (Edge WebView2 primary UI with tkinter fallback)
"""
import ctypes
import signal
import sys


def set_high_dpi():
    """Enable per-monitor DPI awareness for sharp fonts on Windows."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    set_high_dpi()
    try:
        from src.web_ui import launch_webview_app
        launch_webview_app()
        return
    except Exception:
        pass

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
