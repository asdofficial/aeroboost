"""
AeroBoost - Shared Updater & Elevation Utilities
Used by both WebView2 UI (web_ui.py) and tkinter fallback (ui_main.py).
Enforces HTTPS, PE binary validation, SHA-256 verification, and writable-dir checks.
"""
import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request

from src.config import (
    APP_VERSION,
    REMOTE_VERSION_URL,
    REMOTE_MANIFEST_URL,
    DIRECT_UPDATE_URL,
)


def parse_version_tuple(ver_str: str) -> tuple:
    """Safely extract numeric version components."""
    nums = [int(x) for x in re.findall(r"\d+", ver_str or "")]
    return tuple(nums) if nums else (0,)


def is_https_url(url: str) -> bool:
    """Enforce HTTPS scheme for all remote update endpoints."""
    try:
        parsed = urllib.parse.urlparse(url)
        return parsed.scheme.lower() == "https" and bool(parsed.netloc)
    except Exception:
        return False


def validate_pe_binary(file_path: str, expected_len: int = 0) -> tuple:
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


def verify_sha256(file_path: str, expected_hex: str) -> tuple:
    """Verify SHA-256 digest of a downloaded file against an expected hex string."""
    if not expected_hex or not isinstance(expected_hex, str):
        return False, "Missing expected SHA-256 digest."
    norm_expected = expected_hex.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", norm_expected):
        return False, "Invalid expected SHA-256 format."
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    actual = h.hexdigest().lower()
    if actual != norm_expected:
        return False, f"SHA-256 mismatch ({actual[:12]} != {norm_expected[:12]})."
    return True, "OK"


def is_exe_dir_writable(exe_path: str = None) -> bool:
    """Check if the directory containing AeroBoost.exe allows file replacement."""
    target_dir = os.path.dirname(os.path.abspath(exe_path or sys.executable))
    probe = os.path.join(target_dir, f".aeroboost_write_probe_{os.getpid()}")
    try:
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def fetch_expected_sha256(target_version: str) -> str:
    """Fetch expected SHA-256 for target_version from product.json manifest."""
    if not is_https_url(REMOTE_MANIFEST_URL):
        return ""
    try:
        req = urllib.request.Request(REMOTE_MANIFEST_URL, headers={"User-Agent": "AeroBoost-Updater"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            manifest = json.loads(resp.read().decode("utf-8"))
        if str(manifest.get("version", "")).strip() == str(target_version).strip():
            return str(manifest.get("download", {}).get("sha256", "")).strip()
    except Exception:
        pass
    return ""


def check_for_update() -> dict:
    """Check GitHub VERSION.txt for a newer release."""
    if not is_https_url(REMOTE_VERSION_URL):
        return {"update": False, "error": "Insecure update URL scheme."}
    req = urllib.request.Request(REMOTE_VERSION_URL, headers={"User-Agent": "AeroBoost-Updater"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        remote_raw = resp.read().decode("utf-8").strip()
    remote_ver = remote_raw.split("|")[0].strip()
    remote_ts = remote_raw.split("|")[1].strip() if "|" in remote_raw else ""
    has_update = parse_version_tuple(remote_ver) > parse_version_tuple(APP_VERSION)
    return {
        "update": has_update,
        "remote_version": remote_ver,
        "remote_ts": remote_ts,
    }


def download_and_apply_update(target_version: str, on_progress=None, on_before_swap=None):
    """
    Download AeroBoost.exe, verify PE header + size + SHA-256, and launch swap script.
    Raises ValueError/RuntimeError on validation or permission failure.
    """
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Auto-update .exe only runs when launched from AeroBoost.exe.")
    if not is_https_url(DIRECT_UPDATE_URL):
        raise ValueError("Update URL must use HTTPS.")
    current_exe = sys.executable
    if not is_exe_dir_writable(current_exe):
        raise PermissionError(
            "Folder AeroBoost.exe bersifat read-only. Jalankan sebagai Administrator atau unduh manual dari GitHub Releases."
        )

    expected_sha = fetch_expected_sha256(target_version)
    if not expected_sha:
        raise ValueError("SHA-256 checksum untuk versi terbaru tidak ditemukan di manifest.")

    tmp_dir = tempfile.mkdtemp(prefix="aeroboost_upd_")
    try:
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
                    if total > 0 and on_progress:
                        on_progress((downloaded / total) * 100.0, downloaded, total)

        ok_pe, pe_reason = validate_pe_binary(new_exe, expected_len=total)
        if not ok_pe:
            raise ValueError(pe_reason)

        ok_sha, sha_reason = verify_sha256(new_exe, expected_sha)
        if not ok_sha:
            raise ValueError(sha_reason)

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

        if on_before_swap:
            on_before_swap()
        subprocess.Popen(
            ["cmd", "/c", bat_path],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
    except Exception:
        if os.path.exists(tmp_dir):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        raise


def request_admin_elevation() -> bool:
    """Prompt UAC elevation for current executable/script. Returns True if launched."""
    exe_or_py = sys.executable
    args = None if getattr(sys, "frozen", False) else f'"{os.path.abspath(sys.argv[0])}"'
    ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe_or_py, args, None, 1)
    return int(ret) > 32
