# Contributing to AeroBoost

Thank you for your interest in improving **AeroBoost**!

## Development Setup

1. Clone the repository:
   ```bash
   git clone https://github.com/asdofficial/aeroboost.git
   cd aeroboost
   ```
2. Ensure Python 3.12+ and `pywebview` / `pyinstaller` are installed:
   ```bash
   pip install pywebview pyinstaller
   ```
3. Run the application from source:
   ```bash
   python main.py
   ```
4. Run the automated security, unit, and live-restoration test suite:
   ```bash
   python -m unittest discover -s tests -v
   ```
5. Build the standalone Windows executable:
   ```bash
   python build.py
   ```

## Pull Request Guidelines

- Keep all system optimizations strictly non-destructive and reversible.
- Never introduce `shell=True` or unvalidated registry/command inputs.
- Ensure all tests in `tests/test_aeroboost_audit.py` pass before submitting changes.
