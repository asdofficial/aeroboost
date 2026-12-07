# Security Policy

## Supported Versions

| Version | Supported |
| ------- | --------- |
| 2.2.x   | Yes       |
| < 2.2.0 | No        |

## Design Guarantees

- **Zero DLL Injection:** AeroBoost reads FPS via Windows Kernel Event Tracing (ETW) or RTSS Shared Memory without injecting code into any game process.
- **Reversible System Tuning:** All power scheme and network registry changes are snapshotted to `data/system_restore_vault.json` and automatically restored when boost is disabled or the app exits.
- **Verified Auto-Updates:** Update checks and downloads enforce `https://` and validate Windows PE (`MZ`) headers and expected byte lengths before swapping executables.

## Reporting a Vulnerability

If you discover a security issue, please open a private security advisory on GitHub at [asdofficial/aeroboost/security](https://github.com/asdofficial/aeroboost/security) instead of posting exploit details publicly.
