# Changelog

All notable changes to LensNado are documented in this file.

## [1.1.0] - 2026-12-24

### Added
- Structured CLI argument parsing (`--help`, `--version`, `--verbose`) and environment-configurable logging (`LENSNADO_LOG_LEVEL`).
- Graceful shutdown handling for `SIGINT` and `SIGTERM`, plus a safe global exception hook that logs diagnostics without leaking tracebacks into dialogs.
- `pyproject.toml`, `.gitignore`, [SECURITY.md](SECURITY.md), [CONTRIBUTING.md](CONTRIBUTING.md), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
- Expanded `test_viewer.py` regression suite covering image dimension/size/SVGZ limits, symlink traversal filtering, drag-and-drop URL validation, atomic non-clobbering PNG export, empty-state action guards, CLI parsing, and accessibility metadata.
- CI checks in `.github/workflows/desktop-tests.yml` for `shellcheck`, `ruff`, `bandit`, `compileall`, `desktop-file-validate`, `-W error::ResourceWarning`, and headless installer smoke testing.

### Changed
- Hardened `read_image()` with regular-file checks, file size bounds (256 MiB), compressed/uncompressed SVG bounds (32 MiB), per-dimension bounds (65,535 px), invalid `QSize` pre-read validation, and post-decode verification.
- Hardened `listing()` and `_scan_folder()` using `os.scandir`, bounded folder enumeration (50,000 entries), broken/cyclic symlink protection, and rejection of symlinks resolving outside the scanned folder.
- Upgraded `write_copy()` to encode in memory, flush and `fsync` a temporary file in the destination directory, and atomically create the target via `os.link` (with `O_CREAT | O_EXCL | O_NOFOLLOW` fallback) so existing files and dangling symlinks are never overwritten or partially written.
- Restricted drag-and-drop handling to existing local `file://` URLs with empty hosts, capped at 1,000 URLs.
- Hardened `Viewer` and `Canvas` state guards so shortcuts and editing actions safely no-op when no image is loaded, empty crop selections are ignored, `QPainter` is always closed in `finally`, dialogs render as `Qt.PlainText`, and closing clears image buffers.
- Improved accessibility with explicit `accessibleName` attributes, tooltips, `StrongFocus` on the canvas, and visible `:focus` button styling.
- Hardened `install.sh` with `--help`, strict path/dependency checks, safe non-interactive fallback instead of unconditional `sudo`, atomic temp file creation/cleanup, and `desktop-file-validate` verification.

## [1.0.0] - 2026-12-14

### Added
- Initial LensNado PyQt5 Linux desktop image viewer (`lensnado.py`), desktop installer (`install.sh`), regression tests (`test_viewer.py`), GitHub Actions offscreen test workflow, project artwork, and proprietary license.
