# LensNado Architecture

LensNado is a single-process, offline Linux desktop application built on Python 3 and `PyQt5`. It intentionally minimizes runtime dependencies and avoids network access or persistent state databases.

## System Overview

```mermaid
flowchart TD
    CLI["CLI Entrypoint (parse_args / main)"] --> Viewer["Viewer (QMainWindow)"]
    DnD["Drag & Drop (_extract_drop_paths)"] --> Viewer
    FileDlg["Open File / Folder Dialog"] --> Viewer
    Viewer --> Listing["Folder & Path Resolver (listing / _scan_folder)"]
    Listing --> Reader["Safe Image Decoder (read_image / _check_svg_bounds)"]
    Reader --> Canvas["Canvas Widget (QWidget Pan / Zoom / Crop / Paint)"]
    Canvas --> Writer["Atomic Non-Clobber PNG Writer (write_copy)"]
```

## Core Components

### 1. CLI & Process Lifecycle (`parse_args`, `configure_logging`, `main`)
- Parses `--help`, `--version`, `--verbose`, and positional file/folder paths before creating a `QApplication`.
- Configures `lensnado` logging (`WARNING` by default, `DEBUG` with `--verbose`, or overridden by `LENSNADO_LOG_LEVEL`).
- Registers `SIGINT` and `SIGTERM` handlers polled via a 200 ms `QTimer` so termination signals trigger `window.close()` and respect unsaved-edit prompts.
- Installs an exception hook that records tracebacks to the logger and presents a plain-text summary dialog.

### 2. Path Enumeration & Symlink Safety (`listing`, `_scan_folder`)
- Normalizes input paths via `os.path.abspath` while rejecting empty or NUL-byte strings.
- Uses `os.scandir` with a 50,000-entry bound to enumerate supported image formats in natural sort order (`pic1`, `pic2`, `pic10`).
- Skips hidden files (unless explicitly selected by the user), non-regular files, broken/cyclic symlinks, and symlinks whose `resolve(strict=True)` target escapes the scanned folder.

### 3. Bounded Image Decoding (`read_image`, `_check_svg_bounds`)
- Verifies `stat.S_ISREG`, non-empty file size, and `MAX_FILE_BYTES` (256 MiB) before touching `QImageReader`.
- Validates `.svg` and `.svgz` byte budgets (`MAX_SVG_UNCOMPRESSED_BYTES`, 32 MiB) to mitigate gzip/XML expansion bombs.
- Enables EXIF auto-orientation (`setAutoTransform(True)`).
- Inspects `QImageReader.size()` when `QImageIOHandler.Size` is supported to reject invalid (`<= 0`), oversized single-axis (`> 65,535 px`), or decompression-bomb (`> 100,000,000 px`) images prior to pixel allocation, then re-checks the decoded `QImage`.

### 4. Interactive Canvas (`Canvas`) & Window Controller (`Viewer`)
- `Viewer` manages a `QStackedWidget` switching between the empty-state prompt and `Canvas`, keeping edit/navigation controls disabled whenever `has_image()` is `False`.
- `Canvas` maintains only the active `QImage` (plus `Viewer.original` for `Ctrl+R` reset) with no unbounded pixmap cache, renders transparency backgrounds (`Checkerboard`, `Black`, `White`), and maps widget-space pointer events to clamped image coordinates for pan/zoom/crop.
- `closeEvent` clears `Canvas.image`, `Viewer.original`, and `Viewer.paths` to release memory buffers promptly.

### 5. Atomic Non-Destructive Export (`write_copy`)
- Encodes the edited `QImage` to PNG in an in-memory `QBuffer` and refuses null images or existing destination files/symlinks.
- Writes and `fsync`s the payload to a private temporary file in the target folder (`tempfile.NamedTemporaryFile`), sets mode `0644`, and links it atomically with `os.link`.
- On filesystems lacking hardlink support (`EPERM`, `ENOTSUP`, `EOPNOTSUPP`, `EXDEV`), falls back to `os.open(..., os.O_WRONLY | os.O_CREAT | os.O_EXCL | O_NOFOLLOW, 0o644)` so existing files are never overwritten.
