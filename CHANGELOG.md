# Changelog

All notable changes to **AeroBoost** are documented in this file.

## [2.3.1] - 2026-12-07
### Fixed
- Eliminated FPS sensor flip-flopping between background browsers/overlays (such as `chrome.exe`, `msedge.exe`, `discord.exe`, `msedgewebview2.exe`) and active games (`eFootball.exe`, etc.) via expanded `IGNORED_PROCESS_NAMES` filtering and a Sticky Game PID Lock (`2.5s` TTL).

### Added
- Added a **Help** tab in the Minimal sidebar (and quick `Help` buttons in **Performance** and **Dashboard** headers) with validated external links to GitHub Repository, Releases, Documentation, Bug Reports, and a concise Quick Guide / FAQ.
- Added `open_external_url()` in `src/web_ui.py` with a strict `https://github.com/asdofficial/aeroboost` allowlist.

## [2.3.0] - 2026-12-07
### Security & Architecture
- Eliminated DOM XSS vectors in `src/web/index.html` by replacing raw `innerHTML` interpolation with safe `textContent` DOM nodes.
- Extracted shared `src/updater.py` with mandatory SHA-256 manifest verification and read-only folder permission checks before downloading updates.
- Added fallback traceback logging (`data/startup_error.log`) in `main.py` and strict upper bounds on RTSS Shared Memory pointers in `src/fps_engine.py`.

### Performance & Optimization
- Replaced periodic `nvidia-smi.exe` subprocess spawning with direct in-memory `nvml.dll` `ctypes` telemetry (<0.1 ms, zero micro-stutter).
- Decoupled network ping into its own thread and gated 2048-PID process scanning to run only while the `Telemetry` tab is active.
- Added continuous foreground game detection, exact original priority preservation (`GetPriorityClass`), active-IP TCP adapter filtering, Windows 11 `ProcessPowerThrottling` timer protection, and an **Auto-Free RAM (85%)** toggle (excluding active game PIDs).
- Added Win32 `WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE` + periodic `HWND_TOPMOST` re-assertion to the WebView2 Mini HUD.

## [2.2.3] - 2026-12-07
### Changed
- Replaced lightning icon with the new geometric delta-wing "A" AeroBoost emblem in the Title Bar, in-app headers, and Windows `.exe` icon (`assets/icon.ico`).
- Upgraded the **Performance** theme to match Concept 02: hairline stat dividers, smooth cubic-bezier FPS + frame-time dual-line chart with time/FPS axes, dual-bar GPU card (Load + VRAM), mini CPU sparkline, 10-segment Memory bar, `Stability` indicator, and Mini HUD toggle switch.

## [2.2.2] - 2026-12-07
### Fixed
- Fixed DPI-scaled Mini HUD positioning on 125% / 150% Windows scaling so all 5 positions (`Top Center`, `Top Left`, `Top Right`, `Bottom Left`, `Bottom Right`) stay accurately aligned inside the screen.
- Fixed Mini HUD width (`400x28` px) so RAM and FPS values are never cropped.
- Eliminated Mini HUD toggle lag by pre-creating a hidden WebView2 window and toggling via `.show()` / `.hide()`.
- Throttled background process and `nvidia-smi` polling intervals to keep CPU overhead minimal.

### Changed
- Migrated official repository and auto-updater endpoints to `asdofficial/aeroboost`.

## [2.2.0] - 2026-12-07
### Added
- Blue lightning SVG branding on the frameless Title Bar and in-app headers.
- Real-time CPU Temperature monitoring via Windows PDH Thermal Zone counters (with `--°C` fallback when hardware sensors are unavailable).
- Compact Mini HUD (`FPS | CPU % + Temp | GPU % + Temp | RAM`) without clutter.

### Changed
- Simplified user-facing terminology across all screens for non-technical users.
- Renamed appearance themes cleanly to `Minimal`, `Performance`, and `Dashboard`.

## [2.1.0] - 2026-12-06
### Added
- Modern Edge WebView2 (`pywebview`) HTML/CSS/SVG interface with 3 instant-switchable themes and native frameless dark title bar.
- Real-time SVG FPS sparkline and circular GPU ring gauge.

## [1.0.3] - 2026-12-06
### Added
- Native Windows ETW (`Microsoft-Windows-DXGI` & `Microsoft-Windows-DxgKrnl`) FPS, frame time, and 1% Low telemetry engine with zero DLL injection.
- Upgraded RTSS Shared Memory v2 fallback and clear diagnostic messages.

## [1.0.2] - 2026-12-06
### Security & Reliability
- Removed all `shell=True` subprocess calls and added strict GUID & HKLM registry allowlists for the State Restore Vault.
- Hardened HTTPS + PE binary validation in the 1-click auto-updater.
- Fixed portable `data/` storage resolution in frozen PyInstaller builds.
