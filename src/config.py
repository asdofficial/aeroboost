"""
AeroBoost - Portable Game & System Optimizer
Config, Themes, and Persistent UI Settings
"""
import json
import os
import sys
import tempfile


def get_version_info():
    """Read version & build timestamp from VERSION.txt (supports PyInstaller _MEIPASS)."""
    candidates = []
    if getattr(sys, "frozen", False):
        candidates.append(os.path.join(os.path.dirname(sys.executable), "VERSION.txt"))
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "VERSION.txt"))
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(base_dir, "VERSION.txt"))

    for path in candidates:
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    raw = f.read().strip()
                parts = raw.split("|")
                ver = parts[0].strip()
                ts = parts[1].strip() if len(parts) > 1 else ""
                return ver, ts
            except Exception:
                pass
    return "2.0.0", "06 Dec 2026"


APP_NAME = "AeroBoost"
APP_VERSION, APP_UPDATE_TIME = get_version_info()
APP_SUBTITLE = "Non-Destructive Game Optimizer & ETW Telemetry"

# GitHub Auto-Update Config
GITHUB_REPO = "asdofficial/aeroboost"
REMOTE_VERSION_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/VERSION.txt"
REMOTE_MANIFEST_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/docs/product.json"
DIRECT_UPDATE_URL = f"https://github.com/{GITHUB_REPO}/releases/latest/download/AeroBoost.exe"

# 3 High-Craft Themes: Minimal (Default), Performance, Dashboard
THEMES = {
    "minimalist": {
        "label": "Minimal",
        "bg_main": "#111214",
        "bg_sidebar": "#0E0F12",
        "bg_card": "#17181C",
        "bg_elevated": "#1E2026",
        "border": "#26282F",
        "accent": "#10B981",
        "accent_soft": "#132A23",
        "warn": "#F59E0B",
        "danger": "#EF4444",
        "info": "#38BDF8",
        "text_primary": "#F4F4F5",
        "text_secondary": "#A1A1AA",
        "text_muted": "#71717A",
    },
    "telemetry": {
        "label": "Performance",
        "bg_main": "#0D0F12",
        "bg_sidebar": "#0A0C0F",
        "bg_card": "#14171D",
        "bg_elevated": "#1B1F28",
        "border": "#222731",
        "accent": "#10B981",
        "accent_soft": "#112922",
        "warn": "#F59E0B",
        "danger": "#EF4444",
        "info": "#38BDF8",
        "text_primary": "#F8FAFC",
        "text_secondary": "#94A3B8",
        "text_muted": "#64748B",
    },
    "bento": {
        "label": "Dashboard",
        "bg_main": "#09090B",
        "bg_sidebar": "#09090B",
        "bg_card": "#121215",
        "bg_elevated": "#1A1A1F",
        "border": "#27272A",
        "accent": "#10B981",
        "accent_soft": "#102820",
        "warn": "#F59E0B",
        "danger": "#EF4444",
        "info": "#38BDF8",
        "text_primary": "#FFFFFF",
        "text_secondary": "#A1A1AA",
        "text_muted": "#71717A",
    },
}

THEME = THEMES["minimalist"]

FONTS = {
    "title": ("Segoe UI", 15, "bold"),
    "subtitle": ("Segoe UI", 9),
    "header": ("Segoe UI", 12, "bold"),
    "subheader": ("Segoe UI", 9, "bold"),
    "body": ("Segoe UI", 9),
    "body_bold": ("Segoe UI", 9, "bold"),
    "small": ("Segoe UI", 8),
    "mono": ("Consolas", 9),
    "mono_bold": ("Consolas", 10, "bold"),
    "metric_value": ("Segoe UI", 20, "bold"),
}


def get_storage_dir():
    """Portable storage dir next to executable/project, with AppData & temp fallbacks."""
    if getattr(sys, "frozen", False):
        base_dir = os.path.dirname(os.path.abspath(sys.executable))
    else:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    local_data = os.path.join(base_dir, "data")
    try:
        os.makedirs(local_data, exist_ok=True)
        probe = os.path.join(local_data, ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return local_data
    except Exception:
        pass

    try:
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            appdata = os.path.join(local_app, "AeroBoost")
            os.makedirs(appdata, exist_ok=True)
            return appdata
    except Exception:
        pass

    return tempfile.gettempdir()


DATA_DIR = get_storage_dir()
STATE_BACKUP_FILE = os.path.join(DATA_DIR, "system_restore_vault.json")
UI_SETTINGS_FILE = os.path.join(DATA_DIR, "ui_settings.json")


HUD_POSITIONS = ("top-center", "top-left", "top-right", "bottom-left", "bottom-right")


def load_ui_settings() -> dict:
    """Load persisted UI settings (active theme, HUD position, auto-purge)."""
    default = {"theme": "minimalist", "hud_position": "top-center", "auto_purge": False}
    if not os.path.exists(UI_SETTINGS_FILE):
        return default
    try:
        with open(UI_SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {
                "theme": data["theme"] if data.get("theme") in THEMES else "minimalist",
                "hud_position": data["hud_position"] if data.get("hud_position") in HUD_POSITIONS else "top-center",
                "auto_purge": bool(data.get("auto_purge", False)),
            }
    except Exception:
        pass
    return default


def save_ui_settings(data: dict):
    """Persist UI settings safely."""
    try:
        current = load_ui_settings()
        theme = data.get("theme", current["theme"])
        hud_pos = data.get("hud_position", current["hud_position"])
        auto_purge = data.get("auto_purge", current["auto_purge"])
        payload = {
            "theme": theme if theme in THEMES else "minimalist",
            "hud_position": hud_pos if hud_pos in HUD_POSITIONS else "top-center",
            "auto_purge": bool(auto_purge),
        }
        with open(UI_SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
    except Exception:
        pass
