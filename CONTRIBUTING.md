# Contributing to LensNado

Thank you for your interest in improving LensNado.

## Licensing Notice

This repository is governed by a proprietary copyright notice (see [LICENSE](LICENSE)). All rights reserved by Jason Paul Edwards unless a separate written license applies. Before submitting substantial changes, ensure you are authorized to contribute under the repository's terms.

## Development Setup

LensNado targets Linux with Python 3.10+ and `PyQt5` (with zero additional runtime Python dependencies).

For local development and verification:

```bash
python3 -m venv .venv
.venv/bin/pip install PyQt5 ruff bandit
```

## Coding & Security Standards

- Follow the lint rules configured in [pyproject.toml](pyproject.toml) (`ruff check .`).
- Keep `lensnado.py` free of static security findings (`bandit -c pyproject.toml -r lensnado.py`).
- Keep `install.sh` POSIX/Bash safe (`set -euo pipefail`, `bash -n install.sh`, `shellcheck install.sh`).
- Preserve non-destructive editing guarantees: existing files must never be overwritten, and untrusted inputs (images, folders, dropped URLs, CLI flags) must be validated safely.
- Add or update tests in [test_viewer.py](test_viewer.py) for every behavior change or security fix.

## Verification Checklist

Run all checks locally before opening a pull request:

```bash
bash -n install.sh
shellcheck install.sh
ruff check .
bandit -c pyproject.toml -r lensnado.py
python3 -m compileall -q lensnado.py test_viewer.py
QT_QPA_PLATFORM=offscreen python3 -W error::ResourceWarning -m unittest -v test_viewer
```
