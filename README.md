# ![LensNado — Linux Image Viewer](assets/cover.png)

[![Desktop regression tests](https://github.com/cuzzaintit321/lensnado/actions/workflows/desktop-tests.yml/badge.svg)](https://github.com/cuzzaintit321/lensnado/actions/workflows/desktop-tests.yml)

Browse local folders, zoom to inspect pixel details, preview transparent artwork against checkerboard, black, or white backgrounds, and save rotated or cropped edits atomically as new PNG files without overwriting originals.

![LensNado displaying the PulseNado banner](assets/preview.png)

## Features

- **Folder & multi-file browsing**: Natural filename sorting (`pic1`, `pic2`, `pic10`) with drag-and-drop and CLI launch support.
- **Transparency inspection**: Toggle checkerboard, solid black, or solid white backgrounds behind transparent artwork without modifying pixels.
- **Smooth zoom & pan**: Scroll-wheel zoom anchored at the pointer, drag-to-pan, double-click fit/100% toggle, and automatic fit-to-window scaling.
- **Non-destructive editing**: Rotate 90° clockwise, crop with rule-of-thirds overlay, reset back to the loaded image, and export copies as new PNG files (`O_EXCL` / `os.link` atomic creation; existing files are never overwritten).
- **Accessible Linux desktop UI**: Keyboard shortcuts, explicit accessible names and tooltips on controls, visible keyboard focus styling, and plain-text dialog rendering.

## Installation

Run these commands as your normal desktop user:

```bash
git clone https://github.com/cuzzaintit321/lensnado.git
cd lensnado
bash install.sh
~/.local/bin/lensnado
```

`install.sh` installs `lensnado.py` and `lensnado.png` to `~/.local/share/lensnado/`, creates the launcher at `~/.local/bin/lensnado`, and writes a desktop entry to `~/.local/share/applications/lensnado.desktop` (validating with `desktop-file-validate` when available). Your default image viewer stays unchanged.

### Runtime Dependencies

- Python 3.10+
- `PyQt5` (`python3-pyqt5` on Debian/Ubuntu, `python3-qt5` on Fedora, `python-pyqt5` on Arch)
- Optional Qt 5 image format plugins (`qt5-image-formats-plugins`, `libqt5svg5`) for WebP, TIFF, TGA, and SVG/SVGZ support

When run interactively with `sudo` available, `install.sh` offers to install missing system bindings via `dnf`, `apt-get`, or `pacman`. In non-interactive environments, it exits with the exact manual package command instead of prompting. You can override the target Python binary via `LENSNADO_PYTHON=/path/to/python3`.

## Usage & CLI

```bash
lensnado [OPTIONS] [PATHS...]
```

| Flag / Argument | Description |
| --- | --- |
| `PATHS...` | Optional image files or folders to open on launch |
| `-h`, `--help` | Show CLI usage and exit |
| `-V`, `--version` | Show LensNado version and exit |
| `-v`, `--verbose` | Enable diagnostic `DEBUG` logging to stderr |

Environment variables:

- `LENSNADO_LOG_LEVEL`: Override logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`).
- `QT_QPA_PLATFORM`: Standard Qt platform selector (e.g., `offscreen` for headless testing).

## Keyboard Shortcuts & Controls

| Action | Shortcut / Control |
| --- | --- |
| Open image files | `Ctrl+O` |
| Open folder | `Ctrl+Shift+O` |
| Previous / Next image | `Left` / `Right` |
| Zoom in / out | `+` or `=` / `-` or Mouse wheel |
| Actual size (100%) / Fit | `1` / `F` or Double-click |
| Pan image | Drag with left mouse button |
| Cycle transparency background | `B` (Checkerboard → Black → White) |
| Rotate 90° clockwise | `R` |
| Start crop / Apply crop | `C` → Drag selection → `Enter` (or `C`) |
| Cancel crop / Exit full screen | `Esc` |
| Reset edits | `Ctrl+R` |
| Image info | `I` |
| Save new PNG copy | `Ctrl+Shift+S` |
| Toggle full screen | `F11` |
| Quit | `Ctrl+Q` |

## Security & Reliability

- **Resource limits**: Rejects non-regular files, empty files, files larger than 256 MiB, SVG/SVGZ documents exceeding 32 MiB uncompressed, images exceeding 65,535 px on either dimension, and images exceeding 100 megapixels before pixel allocation when header dimensions are available (and again after decode).
- **Folder & symlink safety**: Directory scans skip hidden files (unless explicitly opened), broken or cyclic symlinks, non-regular files, and symlinks pointing outside the scanned folder. Scans are bounded to 50,000 entries.
- **Drag-and-drop validation**: Only existing local `file://` URLs with empty hosts are accepted; remote schemes (`http://`, `https://`, `ftp://`, `javascript:`, `data:`) and remote UNC hosts are rejected, and drop batches are bounded to 1,000 URLs.
- **Atomic non-clobbering PNG export**: `write_copy()` encodes to memory, flushes and `fsync`s a private temporary file in the destination directory, and atomically links it with `os.link` (falling back to `O_CREAT | O_EXCL | O_NOFOLLOW` on filesystems without hardlink support). Existing files and dangling symlinks are never overwritten.
- **EXIF orientation & safe UI**: Applies `QImageReader.setAutoTransform(True)` on load, normalizes orientation on PNG export, disables image-editing actions when no image is loaded, renders dialogs in plain text (`Qt.PlainText`), and shuts down cleanly on `SIGINT`/`SIGTERM`.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for component design and data flow, and [SECURITY.md](SECURITY.md) for vulnerability reporting.

## Testing & Verification

Run the automated checks locally with an offscreen Qt environment:

```bash
bash -n install.sh
shellcheck install.sh
ruff check .
bandit -c pyproject.toml -r lensnado.py
python3 -m compileall -q lensnado.py test_viewer.py
QT_QPA_PLATFORM=offscreen python3 -W error::ResourceWarning -m unittest -v test_viewer
```

## Uninstall

Close any running LensNado window and remove only the user-installed files:

```bash
rm -f ~/.local/bin/lensnado ~/.local/share/applications/lensnado.desktop ~/.local/share/lensnado/{lensnado.py,lensnado.png}
```

## License

Copyright © 2026 Jason Paul Edwards. All rights reserved. See [LICENSE](LICENSE) for terms and licensing inquiries.
