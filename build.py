"""
AeroBoost - Build Script
Compiles AeroBoost into a single standalone portable executable (AeroBoost.exe)
"""
import os
import subprocess
import sys


def build():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    main_py = os.path.join(base_dir, "main.py")
    icon_ico = os.path.join(base_dir, "assets", "icon.ico")
    version_txt = os.path.join(base_dir, "VERSION.txt")
    web_dir = os.path.join(base_dir, "src", "web")
    dist_dir = os.path.join(base_dir, "dist")
    build_dir = os.path.join(base_dir, "build")

    cmd = [
        sys.executable,
        "-m", "PyInstaller",
        "--noconfirm",
        "--onefile",
        "--windowed",
        "--name=AeroBoost",
        f"--icon={icon_ico}",
        f"--add-data={version_txt};.",
        f"--add-data={web_dir};src/web",
        f"--distpath={dist_dir}",
        f"--workpath={build_dir}",
        "--clean",
        "--hidden-import=ctypes",
        "--hidden-import=ctypes.wintypes",
        "--hidden-import=winreg",
        "--hidden-import=socket",
        "--hidden-import=threading",
        "--hidden-import=subprocess",
        "--hidden-import=urllib.request",
        "--hidden-import=webview",
        "--hidden-import=src.web_ui",
        "--hidden-import=src.fps_engine",
        "--hidden-import=tkinter",
        "--hidden-import=tkinter.ttk",
        "--hidden-import=tkinter.messagebox",
        main_py
    ]

    print("Running PyInstaller...")
    ret = subprocess.run(cmd, cwd=base_dir)
    if ret.returncode == 0:
        exe_path = os.path.join(dist_dir, "AeroBoost.exe")
        print("\n==================================================")
        print(" BUILD SUCCEEDED!")
        print(f" Portable executable ready at: {exe_path}")
        print(" File size: ~", f"{os.path.getsize(exe_path) / (1024*1024):.2f} MB")
        print("==================================================")
    else:
        print("\n[ERROR] PyInstaller build failed with returncode:", ret.returncode)


if __name__ == "__main__":
    build()
