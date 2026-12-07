<div align="center">

# AeroBoost

**Portable, Non-Destructive Game Optimizer & Native In-Game FPS HUD for Windows**

[![Latest Release](https://img.shields.io/github/v/release/asdofficial/aeroboost?style=flat-square&color=10b981&label=Release)](https://github.com/asdofficial/aeroboost/releases/latest)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-2563eb?style=flat-square)](https://github.com/asdofficial/aeroboost/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-71717a?style=flat-square)](LICENSE)
[![Zero Injection](https://img.shields.io/badge/Anti--Cheat-Zero%20DLL%20Injection-10b981?style=flat-square)](#native-fps--frame-time-telemetry)

[Download Latest (`AeroBoost.exe`)](https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe) · [Documentation](docs/DOCUMENTATION.md) · [Product JSON Manifest](docs/product.json) · [Changelog](CHANGELOG.md)

</div>

---

**AeroBoost** is a lightweight, standalone Windows utility (`single .exe`, zero installation) built for gamers who want cleaner frame pacing, real-time hardware telemetry, and **100% reversible** system tuning. Every power plan and network tweak is backed up before applying and automatically restored when you disable boost or close the app.

![AeroBoost Minimal Theme Preview](docs/images/preview_minimal.jpg)

---

## Key Features

### Native FPS & Frame Time Telemetry
* **Zero DLL Injection:** Reads live FPS, frame time (`ms`), and `1% Low` directly from Windows Kernel Event Tracing (`Microsoft-Windows-DXGI` / `Microsoft-Windows-DxgKrnl`) when elevated, with upgraded RTSS Shared Memory v2 fallback.
* **Anti-Cheat Safe:** Works safely alongside games without hooks (tested on *Wuthering Waves*, *Genshin Impact*, *eFootball*, *Valorant*, etc.).
* **Clear Diagnostics:** Automatically informs you if Administrator privileges are needed for kernel FPS capture or if the sensor is waiting for an active 3D game.

### Compact Always-On-Top Mini HUD
* **Ultra-Slim `400×28` Bar:** Displays only essential metrics (`FPS | CPU % + Temp | GPU % + Temp | RAM`) without cluttering your screen.
* **5 Instant Screen Positions:** Snap to `Top Center`, `Top Left`, `Top Right`, `Bottom Left`, or `Bottom Right` (DPI-aware across 100%, 125%, and 150% Windows scaling).

### 1-Click Gaming Boost & Auto-Restore
* **Dynamic Power Plan Engine:** Scans all Windows power schemes (including custom plans like *Gaming Mode* or *Ultimate Performance*) and restores your original plan automatically on disable or exit.
* **1.0ms Fast Timer Response:** Reduces input/frame-pacing jitter via `timeBeginPeriod(1)`.
* **Low-Latency Network & Game Priority:** Optimizes `NetworkThrottlingIndex`, `TcpAckFrequency`, and `TCPNoDelay` (with full HKLM backup & allowlist validation) and elevates running game priority.

### Safe RAM Optimizer & Hardware Sensors
* **Free Up RAM:** Uses Windows `psapi.EmptyWorkingSet` to trim idle background memory safely without closing apps.
* **Multi-GPU, Multi-Disk & CPU Temp:** Monitors dedicated & integrated GPUs, active disk usage %, CPU load & Thermal Zone temperature, and network ping.
* **1-Click Auto-Update:** Built-in HTTPS + PE binary-verified updater via GitHub Releases.

---

## 3 Instant-Switchable Themes

Switch anytime from the **Appearance** menu without restarting:

| Minimal (Default) | Performance | Dashboard |
| :---: | :---: | :---: |
| ![Minimal](docs/images/preview_minimal.jpg) | ![Performance](docs/images/preview_performance.jpg) | ![Dashboard](docs/images/preview_dashboard.jpg) |

---

## Quick Start

1. Download **[`AeroBoost.exe`](https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe)** from [Releases](https://github.com/asdofficial/aeroboost/releases/latest).
2. Run `AeroBoost.exe` anywhere (e.g., `Downloads` or USB drive). Settings are stored portably in `data/`.
3. Click **Run As Admin** *(optional, recommended)* to enable Live In-Game FPS and network latency tuning.
4. Select your target **Power Plan**, click **Enable Boost**, and toggle **Mini HUD** if you want the in-game overlay *(use Borderless Windowed mode in games)*.

**Verification (`v2.2.2`):**
* **File:** `AeroBoost.exe` (`18,792,796` bytes / ~17.92 MB)
* **SHA-256:** `18be47bc740f7167117ec274a2a6e46937d7447b56e5e9a1f4d20ceeafaaef8d`

---

## Web Integration & Documentation API

External websites and product portals can fetch AeroBoost's latest metadata, screenshots, checksums, documentation, and direct `.exe` download link directly from GitHub:

* **Product JSON Manifest:** `https://raw.githubusercontent.com/asdofficial/aeroboost/main/docs/product.json`
* **Full Documentation:** `https://raw.githubusercontent.com/asdofficial/aeroboost/main/docs/DOCUMENTATION.md`
* **Direct Latest `.exe`:** `https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe`
* **GitHub Releases API:** `https://api.github.com/repos/asdofficial/aeroboost/releases/latest`

---

## Development & Testing

```bash
git clone https://github.com/asdofficial/aeroboost.git
cd aeroboost
pip install pywebview pyinstaller
python -m unittest discover -s tests -v
python build.py
```

See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md) for details. Licensed under the [MIT License](LICENSE).
