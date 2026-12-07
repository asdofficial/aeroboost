# AeroBoost Documentation

Complete user and web-integration documentation for **AeroBoost** (`v2.2.2`).

---

## 1. Getting Started

1. Download **`AeroBoost.exe`** from [GitHub Releases](https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe).
2. Double-click `AeroBoost.exe` — no installation required. Settings and state backups are stored portably in a local `data/` folder next to the executable.
3. *(Optional, Recommended for Live FPS)* Click **Run As Admin** in the sidebar/header to unlock:
   - **Live Game FPS & Frame Time** via Windows Kernel Event Tracing (`Microsoft-Windows-DXGI` & `Microsoft-Windows-DxgKrnl`).
   - **Low-Latency Network Tuning** (`NetworkThrottlingIndex`, `TcpAckFrequency`, `TCPNoDelay`).

---

## 2. Features & Controls

### Gaming Boost & Auto-Restore
- Select your preferred target **Power Plan** (e.g. *Gaming Mode*, *Ultimate Performance*, or *AUTO*).
- Click **Enable Boost** to apply:
  - Target Windows Power Plan (your original plan is backed up first).
  - High-precision `1.0ms` system timer (`timeBeginPeriod(1)`).
  - High CPU priority for detected running games.
  - Low-latency TCP & Multimedia Class Scheduler settings (when running as Admin).
- Click **Disable Boost** or close AeroBoost at any time: all settings revert automatically to their exact pre-boost state.

### Compact Mini HUD
- Click **Toggle Mini HUD** to display the compact `400×28` floating bar (`FPS | CPU % + Temp | GPU % + Temp | RAM`).
- Choose from **5 screen positions** next to the toggle button: `Top Center`, `Top Left`, `Top Right`, `Bottom Left`, or `Bottom Right`.
- Tip: For games, use **Borderless Windowed** display mode so the Mini HUD stays visible on top.

### Appearance Themes
Switch anytime between **Minimal**, **Performance**, and **Dashboard** using the **Appearance** selector. Your choice is saved automatically.

### Free Up RAM
Safely trims idle working sets via Windows `psapi.EmptyWorkingSet` without terminating or crashing any running apps.

---

## 3. Pulling Product Data & Docs from the Web

Websites, storefronts, and portals can pull AeroBoost's latest metadata, screenshots, documentation, and direct `.exe` download URL straight from GitHub (CORS-enabled by default):

| Resource | URL |
| :--- | :--- |
| **Product JSON Manifest** | `https://raw.githubusercontent.com/asdofficial/aeroboost/main/docs/product.json` |
| **Latest `.exe` Direct Download** | `https://github.com/asdofficial/aeroboost/releases/latest/download/AeroBoost.exe` |
| **GitHub Latest Release API** | `https://api.github.com/repos/asdofficial/aeroboost/releases/latest` |
| **Markdown Documentation** | `https://raw.githubusercontent.com/asdofficial/aeroboost/main/docs/DOCUMENTATION.md` |
| **Version Check Endpoint** | `https://raw.githubusercontent.com/asdofficial/aeroboost/main/VERSION.txt` |

### Example JavaScript Fetch

```js
const res = await fetch(
  "https://raw.githubusercontent.com/asdofficial/aeroboost/main/docs/product.json"
);
const product = await res.json();

console.log(product.name, product.version);
console.log("Download:", product.download.url);
console.log("SHA-256:", product.download.sha256);
```
