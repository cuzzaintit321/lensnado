#!/usr/bin/env python3
"""LensNado — local image viewer and non-destructive crop tool."""

from __future__ import annotations

import argparse
import errno
import gzip
import logging
import os
import re
import signal
import stat
import sys
import tempfile
import zlib
from contextlib import suppress
from pathlib import Path

from PyQt5.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QIcon,
    QImage,
    QImageIOHandler,
    QImageReader,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QShortcut,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

__version__ = '1.1.0'

FORMATS = {bytes(f).decode('ascii', 'ignore').lower() for f in QImageReader.supportedImageFormats()}
FILTER = 'Images (' + ' '.join('*.' + f for f in sorted(FORMATS)) + ')'
ACCENT = '#77e4cb'

MAX_IMAGE_PIXELS = 100_000_000
MAX_IMAGE_DIMENSION = 65_535
MAX_FILE_BYTES = 256 * 1024 * 1024
MAX_SVG_UNCOMPRESSED_BYTES = 32 * 1024 * 1024
MAX_FOLDER_ENTRIES = 50_000
MAX_DROP_URLS = 1_000

logger = logging.getLogger('lensnado')
logger.addHandler(logging.NullHandler())


def configure_logging(verbose: bool = False) -> None:
    """Configure stderr logging for CLI launches."""
    level = logging.DEBUG if verbose else logging.WARNING
    env_level = os.environ.get('LENSNADO_LOG_LEVEL', '').strip().upper()
    if env_level in {'DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'}:
        level = getattr(logging, env_level)
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    logger.handlers = [handler]
    logger.setLevel(level)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line options and positional image/folder paths."""
    parser = argparse.ArgumentParser(
        prog='lensnado',
        description='LensNado — local image viewer and non-destructive PNG crop tool.',
    )
    parser.add_argument(
        '--version',
        '-V',
        action='version',
        version=f'LensNado {__version__}',
    )
    parser.add_argument(
        '--verbose',
        '-v',
        action='store_true',
        help='Enable diagnostic logging to stderr.',
    )
    parser.add_argument(
        'paths',
        nargs='*',
        help='Image files or folders to open on launch.',
    )
    return parser.parse_args(argv)


def logo(size: int) -> QPixmap:
    """Render the LensNado vector icon into a transparent QPixmap."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(QPainter.Antialiasing)
        p.scale(size / 64, size / 64)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(QRectF(1, 1, 62, 62), 17, 17)
        p.setBrush(QColor('#10202a'))
        p.drawEllipse(QPointF(32, 32), 21, 21)
        p.setBrush(QColor(ACCENT))
        p.drawEllipse(QPointF(32, 32), 12, 12)
        p.setBrush(QColor('#10202a'))
        p.drawEllipse(QPointF(32, 32), 8, 8)
        p.setBrush(Qt.white)
        p.drawEllipse(QPointF(39, 24), 4, 4)
    finally:
        p.end()
    return pm


def natural_sort_key(path: Path) -> list[int | str]:
    """Return a case-insensitive natural sorting key for a file path."""
    return [
        int(v) if v.isdigit() else v
        for v in re.split(r'(\d+)', path.name.casefold())
    ]


def _validate_path_string(item: str | os.PathLike[str]) -> Path:
    raw = os.fspath(item)
    if not raw or '\x00' in raw:
        raise ValueError('Invalid file path.')
    return Path(os.path.abspath(raw))


def _is_regular_file(path: Path) -> bool:
    try:
        return stat.S_ISREG(path.stat().st_mode)
    except OSError:
        return False


def _scan_folder(folder: Path, selected: Path | None = None) -> list[Path]:
    """Enumerate supported regular image files inside folder without symlink escapes."""
    folder_real = folder.resolve(strict=True)
    selected_resolved: Path | None = None
    if selected is not None:
        with suppress(OSError, RuntimeError):
            selected_resolved = selected.resolve(strict=True)

    items: list[Path] = []
    with os.scandir(folder) as entries:
        for count, entry in enumerate(entries, start=1):
            if count > MAX_FOLDER_ENTRIES:
                logger.warning(
                    'Folder scan stopped after %d entries in %s',
                    MAX_FOLDER_ENTRIES,
                    folder,
                )
                break
            name = entry.name
            candidate = folder / name
            is_selected = selected is not None and candidate == selected
            if name.startswith('.') and not is_selected:
                continue
            if Path(name).suffix[1:].lower() not in FORMATS and not is_selected:
                continue
            try:
                if entry.is_symlink():
                    resolved = candidate.resolve(strict=True)
                    if not resolved.is_relative_to(folder_real) and resolved != selected_resolved:
                        logger.debug('Skipping external symlink in folder: %s', candidate)
                        continue
                    if not stat.S_ISREG(resolved.stat().st_mode):
                        continue
                elif not entry.is_file(follow_symlinks=False):
                    continue
            except (OSError, RuntimeError):
                continue
            items.append(candidate)
    return items


def listing(paths: list[str | os.PathLike[str]]) -> tuple[list[Path], int]:
    """Resolve input files/folders into a sorted list of image paths and starting index."""
    if not paths:
        raise ValueError('No input paths provided.')

    result: list[Path] = []
    selected: Path | None = None

    for item in paths:
        path = _validate_path_string(item)
        if path.is_dir():
            items = _scan_folder(path)
            result.extend(sorted(items, key=natural_sort_key))
            continue

        if len(paths) == 1:
            if not path.exists():
                raise FileNotFoundError(errno.ENOENT, f'Path does not exist: {path}', str(path))
            if not _is_regular_file(path):
                raise ValueError(f'Not a regular image file: {path}')
            selected = path
            try:
                items = _scan_folder(path.parent, selected=selected)
            except OSError:
                items = []
            if selected not in items:
                items.append(selected)
            result.extend(sorted(items, key=natural_sort_key))
        elif _is_regular_file(path):
            result.append(path)

    deduped = list(dict.fromkeys(result))
    if not deduped:
        raise ValueError('No supported images found in this folder.')
    return deduped, deduped.index(selected) if selected is not None else 0


def _check_svg_bounds(path: Path, file_size: int) -> None:
    suffix = path.suffix.lower()
    if suffix == '.svg' and file_size > MAX_SVG_UNCOMPRESSED_BYTES:
        raise ValueError(
            f'SVG exceeds the {MAX_SVG_UNCOMPRESSED_BYTES // (1024 * 1024)} MiB size limit.'
        )
    if suffix == '.svgz':
        total = 0
        try:
            with gzip.open(path, 'rb') as gz:
                while True:
                    chunk = gz.read(65_536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_SVG_UNCOMPRESSED_BYTES:
                        raise ValueError(
                            f'Compressed SVG exceeds the '
                            f'{MAX_SVG_UNCOMPRESSED_BYTES // (1024 * 1024)} MiB limit.'
                        )
        except (OSError, zlib.error, EOFError) as exc:
            raise ValueError(f'Invalid compressed SVG: {exc}') from exc


def read_image(path: str | os.PathLike[str]) -> QImage:
    """Validate file safety and pixel limits before decoding an image."""
    target = _validate_path_string(path)
    st = target.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError('Not a regular file.')
    if st.st_size <= 0:
        raise ValueError('Image file is empty.')
    if st.st_size > MAX_FILE_BYTES:
        raise ValueError(
            f'File exceeds the {MAX_FILE_BYTES // (1024 * 1024)} MiB size limit.'
        )

    _check_svg_bounds(target, st.st_size)

    reader = QImageReader(str(target))
    reader.setAutoTransform(True)
    if reader.supportsOption(QImageIOHandler.Size):
        size = reader.size()
        if not size.isValid() or size.width() <= 0 or size.height() <= 0:
            raise ValueError(reader.errorString() or 'Invalid or unreadable image dimensions.')
        if size.width() > MAX_IMAGE_DIMENSION or size.height() > MAX_IMAGE_DIMENSION:
            raise ValueError(f'Image dimensions exceed the {MAX_IMAGE_DIMENSION:,} px limit.')
        if size.width() * size.height() > MAX_IMAGE_PIXELS:
            raise ValueError('Image exceeds the 100 megapixel limit.')

    image = reader.read()
    if image.isNull():
        raise ValueError(reader.errorString() or 'Unable to decode image.')
    if image.width() <= 0 or image.height() <= 0:
        raise ValueError('Decoded image has invalid dimensions.')
    if image.width() > MAX_IMAGE_DIMENSION or image.height() > MAX_IMAGE_DIMENSION:
        raise ValueError(f'Image dimensions exceed the {MAX_IMAGE_DIMENSION:,} px limit.')
    if image.width() * image.height() > MAX_IMAGE_PIXELS:
        raise ValueError('Image exceeds the 100 megapixel limit.')
    return image


def write_copy(image: QImage, path: str | os.PathLike[str]) -> None:
    """Atomically write image as a new PNG file without overwriting existing targets."""
    if image.isNull():
        raise ValueError('Cannot save an empty image.')
    target = _validate_path_string(path)
    if target.exists() or target.is_symlink():
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
    if not target.parent.is_dir():
        raise FileNotFoundError(
            errno.ENOENT,
            f'Destination folder does not exist: {target.parent}',
            str(target.parent),
        )

    buf = QBuffer()
    if not buf.open(QIODevice.WriteOnly):
        raise OSError('Could not open memory buffer for PNG encoding.')
    try:
        if not image.save(buf, 'PNG'):
            raise OSError('Could not encode PNG.')
        payload = bytes(buf.data())
    finally:
        buf.close()

    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode='wb',
            dir=target.parent,
            prefix='.lensnado-',
            suffix='.tmp',
            delete=False,
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.chmod(tmp_path, 0o644)
        try:
            os.link(tmp_path, target)
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EXDEV):
                raise
            no_follow = getattr(os, 'O_NOFOLLOW', 0)
            fd = os.open(
                target,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL | no_follow,
                0o644,
            )
            try:
                view = memoryview(payload)
                written = 0
                while written < len(view):
                    written += os.write(fd, view[written:])
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning('Failed to remove temporary file %s: %s', tmp_path, exc)


class Canvas(QWidget):
    """Interactive pan, zoom, transparency preview, and crop canvas."""

    def __init__(self, owner: Viewer) -> None:
        super().__init__()
        self.owner = owner
        self.image = QImage()
        self.mode = 0
        self.auto = True
        self.offset = QPointF()
        self.scale = 1.0
        tile = QPixmap(24, 24)
        tile.fill(QColor('#414750'))
        p = QPainter(tile)
        try:
            for i in (0, 12):
                p.fillRect(i, i, 12, 12, QColor('#343941'))
        finally:
            p.end()
        self.pattern = QBrush(tile)
        self.drag: QPointF | None = None
        self.selection: QRectF | None = None
        self.cropping = False
        self.setAccessibleName('Image canvas')
        self.setAccessibleDescription(
            'Displays the active image. Drag to pan or select a crop region.'
        )
        self.setFocusPolicy(Qt.StrongFocus)
        self.fit()

    def fit(self) -> None:
        """Reset pan offset and fit the image within the canvas without upscaling."""
        self.auto = True
        self.offset = QPointF()
        self.scale = 1.0
        self.reflow()

    def reflow(self) -> None:
        """Recompute automatic zoom scale and update zoom percentage label."""
        if self.image.isNull():
            return
        if self.auto:
            self.scale = max(
                1e-4,
                min(
                    1.0,
                    max(1, self.width() - 48) / self.image.width(),
                    max(1, self.height() - 48) / self.image.height(),
                ),
            )
        self.owner.percent.setText(f'{self.scale * 100:.1f}%'.replace('.0%', '%'))
        self.update()

    def resizeEvent(self, event) -> None:
        self.reflow()

    def origin(self) -> QPointF:
        """Return top-left pixel coordinate of the image in widget coordinates."""
        return QPointF(
            (self.width() - self.image.width() * self.scale) / 2,
            (self.height() - self.image.height() * self.scale) / 2,
        ) + self.offset

    def zoom(self, factor: float, at: QPointF | None = None) -> None:
        """Zoom by factor around a given widget coordinate or canvas center."""
        if self.image.isNull() or self.scale <= 0 or factor <= 0:
            return
        center = QPointF(self.width() / 2, self.height() / 2)
        rel = (at if at is not None else center) - center
        new = max(min(0.01, self.scale), min(32.0, self.scale * factor))
        self.offset = rel - (rel - self.offset) * (new / self.scale)
        self.auto = False
        self.scale = new
        self.reflow()

    def wheelEvent(self, e) -> None:
        if self.image.isNull():
            e.ignore()
            return
        delta = e.angleDelta().y()
        if delta == 0:
            e.ignore()
            return
        self.zoom(1.2 ** max(-5, min(5, delta / 120)), e.posF())

    def image_point(self, pos: QPointF) -> QPointF:
        """Map widget coordinates to clamped image pixel coordinates."""
        if self.scale <= 0:
            return QPointF()
        mapped = (pos - self.origin()) / self.scale
        return QPointF(
            max(0.0, min(mapped.x(), float(self.image.width()))),
            max(0.0, min(mapped.y(), float(self.image.height()))),
        )

    def mousePressEvent(self, e) -> None:
        if self.image.isNull():
            return
        if e.button() == Qt.LeftButton:
            self.drag = self.image_point(e.localPos()) if self.cropping else e.localPos()
            if self.cropping:
                self.selection = None
                self.update()
            else:
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e) -> None:
        if self.image.isNull() or self.drag is None:
            return
        if self.cropping:
            self.selection = QRectF(self.drag, self.image_point(e.localPos())).normalized()
        else:
            self.offset += e.localPos() - self.drag
            self.drag = e.localPos()
            self.auto = False
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self.drag is not None and e.button() == Qt.LeftButton:
            self.mouseMoveEvent(e)
            self.drag = None
            if not self.cropping:
                self.unsetCursor()

    def mouseDoubleClickEvent(self, e) -> None:
        if self.image.isNull():
            return
        if e.button() == Qt.LeftButton and not self.cropping:
            if not self.auto:
                self.fit()
            else:
                self.zoom(1 / max(1e-4, self.scale), e.localPos())

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        try:
            p.fillRect(self.rect(), QColor('#101217'))
            if self.image.isNull() or self.scale <= 0:
                return
            p.translate(self.origin())
            p.scale(self.scale, self.scale)
            bounds = QRectF(self.image.rect())
            if self.mode == 0:
                brush = QBrush(self.pattern)
                brush.setTransform(QTransform().scale(1 / self.scale, 1 / self.scale))
                p.fillRect(bounds, brush)
            else:
                p.fillRect(bounds, QColor('black' if self.mode == 1 else 'white'))
            p.setRenderHint(QPainter.SmoothPixmapTransform, self.scale < 3)
            p.drawImage(QPointF(), self.image)
            if self.cropping and self.selection and self.selection.isValid():
                mask = QPainterPath()
                mask.addRect(bounds)
                mask.addRect(self.selection)
                p.fillPath(mask, QColor(0, 0, 0, 150))
                p.setPen(QPen(QColor(ACCENT), 2 / self.scale))
                p.drawRect(self.selection)
                p.setPen(QPen(QColor(255, 255, 255, 140), 1 / self.scale))
                r = self.selection
                for f in (1 / 3, 2 / 3):
                    x, y = r.left() + r.width() * f, r.top() + r.height() * f
                    p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                    p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
        finally:
            p.end()


class Viewer(QMainWindow):
    """Main LensNado window providing browsing, preview, and PNG export controls."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle('LensNado')
        self.setWindowIcon(QIcon(logo(128)))
        self.resize(1030, 730)
        self.setMinimumSize(800, 480)
        self.setAcceptDrops(True)
        self.paths: list[Path] = []
        self.index = 0
        self.original = QImage()
        self.dirty = False

        root = QWidget()
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setSpacing(0)
        layout.setContentsMargins(0, 0, 0, 0)

        top = QWidget()
        top.setObjectName('bar')
        row = QHBoxLayout(top)
        row.setContentsMargins(18, 12, 18, 12)
        row.setSpacing(6)
        layout.addWidget(top)

        mark = QLabel()
        mark.setPixmap(logo(30))
        mark.setAccessibleName('LensNado icon')
        row.addWidget(mark)
        row.addWidget(QLabel('<b style="font-size:17px">LensNado</b>'))
        row.addSpacing(15)
        self.button(row, 'Open', self.open_files, 'Ctrl+O')
        self.button(row, 'Folder', self.open_folder, 'Ctrl+Shift+O')
        row.addStretch()

        self.actions = QWidget()
        edits = QHBoxLayout(self.actions)
        edits.setContentsMargins(0, 0, 0, 0)
        edits.setSpacing(5)
        self.button(edits, 'Rotate', self.rotate, 'R')
        self.crop_button = self.button(edits, 'Crop', self.crop, 'C')
        self.reset_button = self.button(edits, 'Reset', self.reset, 'Ctrl+R')
        self.reset_button.setEnabled(False)
        self.button(edits, 'Info', self.info, 'I')
        self.button(edits, 'Save copy', self.save, 'Ctrl+Shift+S', 'primary')
        row.addWidget(self.actions)
        self.button(row, 'Full screen', self.fullscreen, 'F11')

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        empty = QWidget()
        empty.setObjectName('empty')
        column = QVBoxLayout(empty)
        column.setSpacing(14)
        column.addStretch()
        hero = QLabel()
        hero.setPixmap(logo(86))
        hero.setAccessibleName('LensNado logo')
        column.addWidget(hero, 0, Qt.AlignCenter)
        column.addSpacing(8)
        column.addWidget(QLabel('<b style="font-size:26px">Open an image</b>'), 0, Qt.AlignCenter)
        column.addWidget(
            QLabel('<span style="color:#adb6c5">Drop images or a folder here to start browsing</span>'),
            0,
            Qt.AlignCenter,
        )
        column.addSpacing(10)
        launch = QPushButton('Choose images…')
        launch.setObjectName('primary')
        launch.setAccessibleName('Choose images')
        launch.setToolTip('Choose images  (Ctrl+O)')
        launch.clicked.connect(self.open_files)
        column.addWidget(launch, 0, Qt.AlignCenter)
        column.addStretch()
        self.stack.addWidget(empty)

        self.canvas = Canvas(self)
        self.stack.addWidget(self.canvas)

        self.bottom = QWidget()
        self.bottom.setObjectName('bar')
        controls = QHBoxLayout(self.bottom)
        controls.setContentsMargins(15, 11, 15, 11)
        controls.setSpacing(5)
        self.button(
            controls,
            '‹',
            lambda: self.step(-1),
            'Left',
            accessible_name='Previous image',
        )
        self.position = QLabel()
        self.position.setTextFormat(Qt.PlainText)
        self.position.setAccessibleName('Image position')
        controls.addWidget(self.position)
        self.button(
            controls,
            '›',
            lambda: self.step(1),
            'Right',
            accessible_name='Next image',
        )
        controls.addSpacing(10)
        self.dimensions = QLabel()
        self.dimensions.setTextFormat(Qt.PlainText)
        self.dimensions.setAccessibleName('Image dimensions')
        controls.addWidget(self.dimensions)
        controls.addStretch()
        self.bg = self.button(controls, 'Checkerboard', self.background, 'B')
        self.button(
            controls,
            '−',
            lambda: self.canvas.zoom(0.8),
            '-',
            accessible_name='Zoom out',
        )
        self.percent = self.button(
            controls,
            '100%',
            self.actual,
            '1',
            accessible_name='Actual size',
        )
        self.percent.setMinimumWidth(76)
        self.button(
            controls,
            '+',
            lambda: self.canvas.zoom(1.25),
            '+',
            accessible_name='Zoom in',
        )
        self.button(controls, 'Fit', self.canvas.fit, 'F')
        layout.addWidget(self.bottom)

        self.actions.setEnabled(False)
        self.actions.hide()
        self.bottom.setEnabled(False)
        self.bottom.hide()

        for key, fn in (
            ('Escape', self.escape),
            ('Return', self.apply_crop),
            ('=', lambda: self.canvas.zoom(1.25)),
            ('Ctrl+Q', self.close),
        ):
            QShortcut(QKeySequence(key), self, activated=fn)

        self.setStyleSheet("""
        QWidget {background:#191d25; color:#edf0f6; font:14px 'Inter','Noto Sans',sans-serif}
        QWidget#empty, QWidget#empty QLabel {background:#101217}
        QPushButton {background:#282e39;border:1px solid #333b49; border-radius:8px;
                     min-width:14px; padding:8px 12px}
        QPushButton:hover {background:#394354}
        QPushButton:pressed {background:#464f60}
        QPushButton:focus {outline:none; border:1px solid #77e4cb}
        QPushButton:disabled {color:#8994a6}
        QPushButton#primary {background:#77e4cb;color:#10251f;font-weight:600;border:none;padding:10px 17px}
        QPushButton#primary:hover {background:#a3f1df}
        QPushButton#primary:focus {border:2px solid #ffffff}
        """)

    def has_image(self) -> bool:
        """Return True when an image is actively loaded in the canvas."""
        return bool(self.paths) and not self.canvas.image.isNull()

    def _show_message(self, icon: QMessageBox.Icon, title: str, text: str) -> None:
        box = QMessageBox(icon, title, text, QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        box.exec_()

    def button(
        self,
        layout: QHBoxLayout,
        title: str,
        function,
        key: str,
        name: str = '',
        accessible_name: str | None = None,
    ) -> QPushButton:
        """Create a toolbar button with keyboard shortcut, tooltip, and accessible name."""
        label = accessible_name or title
        b = QPushButton(title)
        b.setObjectName(name)
        b.setAccessibleName(label)
        b.setToolTip(f'{label}  ({key})')
        QShortcut(QKeySequence(key), self, activated=b.click)
        b.clicked.connect(function)
        layout.addWidget(b)
        return b

    def open_files(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self,
            'Open images',
            '',
            FILTER + ';;All files (*)',
        )
        if files:
            self.load(files)

    def open_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, 'Browse folder')
        if folder:
            self.load([folder])

    def _extract_drop_paths(self, event) -> list[str]:
        mime = event.mimeData()
        if mime is None or not mime.hasUrls():
            return []
        urls = mime.urls()
        if len(urls) > MAX_DROP_URLS:
            logger.warning(
                'Truncating dropped URL count from %d to %d',
                len(urls),
                MAX_DROP_URLS,
            )
            urls = urls[:MAX_DROP_URLS]

        paths: list[str] = []
        for url in urls:
            if not url.isLocalFile():
                continue
            if url.scheme().lower() != 'file' or url.host():
                continue
            local_path = url.toLocalFile()
            if not local_path or '\x00' in local_path:
                continue
            try:
                if Path(local_path).exists():
                    paths.append(local_path)
            except OSError:
                continue
        return paths

    def dragEnterEvent(self, event) -> None:
        if self._extract_drop_paths(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        paths = self._extract_drop_paths(event)
        if paths:
            event.acceptProposedAction()
            self.load(paths)
        else:
            event.ignore()

    def load(self, paths: list[str | os.PathLike[str]]) -> None:
        try:
            self.display(*listing(paths))
        except (OSError, ValueError) as error:
            logger.warning('Failed to load path(s): %s', error)
            self._show_message(QMessageBox.Warning, 'Open images', str(error))

    def display(self, paths: list[Path], index: int) -> None:
        try:
            image = read_image(paths[index])
        except (OSError, ValueError) as error:
            logger.warning('Cannot open %s: %s', paths[index], error)
            self._show_message(
                QMessageBox.Warning,
                'Cannot open image',
                f'{paths[index].name}\n{error}',
            )
            return
        if not self.leave():
            return
        self.paths, self.index = paths, index
        self.original = image
        self.stack.setCurrentWidget(self.canvas)
        self.actions.setEnabled(True)
        self.actions.show()
        self.bottom.setEnabled(True)
        self.bottom.show()
        self.reset()

    def step(self, delta: int) -> None:
        if self.has_image() and len(self.paths) > 1:
            self.display(self.paths, (self.index + delta) % len(self.paths))

    def refresh(self) -> None:
        if not self.has_image():
            return
        im = self.canvas.image
        self.setWindowTitle(
            ('* ' if self.dirty else '') + self.paths[self.index].name + ' — LensNado'
        )
        self.position.setText(f'  {self.index + 1} / {len(self.paths)}  ')
        self.dimensions.setText(f'{im.width()} × {im.height()} px')
        self.reset_button.setEnabled(self.dirty)
        self.canvas.fit()

    def reset(self) -> None:
        if not self.paths or self.original.isNull():
            return
        self.cancel_crop()
        self.canvas.image = self.original
        self.dirty = False
        self.refresh()

    def actual(self) -> None:
        if not self.has_image():
            return
        self.canvas.fit()
        if self.canvas.scale > 0:
            self.canvas.zoom(1 / self.canvas.scale)

    def background(self) -> None:
        if not self.has_image():
            return
        self.canvas.mode = (self.canvas.mode + 1) % 3
        self.bg.setText(['Checkerboard', 'Black', 'White'][self.canvas.mode])
        self.canvas.update()

    def rotate(self) -> None:
        if not self.has_image():
            return
        self.cancel_crop()
        self.canvas.image = self.canvas.image.transformed(QTransform().rotate(90))
        self.dirty = True
        self.refresh()

    def cancel_crop(self) -> None:
        c = self.canvas
        c.cropping = False
        c.selection = c.drag = None
        c.unsetCursor()
        self.crop_button.setText('Crop')
        c.update()

    def crop(self) -> None:
        if not self.has_image():
            return
        if self.canvas.cropping:
            self.apply_crop()
            return
        self.canvas.cropping = True
        self.canvas.setCursor(Qt.CrossCursor)
        self.crop_button.setText('Apply crop')
        self.dimensions.setText('Drag to crop  ·  Esc cancels')

    def apply_crop(self) -> None:
        if not self.has_image():
            return
        c = self.canvas
        if not (c.cropping and c.selection and c.selection.isValid()):
            return
        crop_rect = c.selection.toAlignedRect().intersected(c.image.rect())
        if crop_rect.isEmpty() or crop_rect.width() < 1 or crop_rect.height() < 1:
            return
        cropped = c.image.copy(crop_rect)
        if cropped.isNull():
            return
        c.image = cropped
        self.cancel_crop()
        self.dirty = True
        self.refresh()

    def escape(self) -> None:
        if self.canvas.cropping:
            self.cancel_crop()
            if self.has_image():
                im = self.canvas.image
                self.dimensions.setText(f'{im.width()} × {im.height()} px')
        elif self.isFullScreen():
            self.showNormal()

    def fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def info(self) -> None:
        if not self.has_image():
            return
        path = self.paths[self.index]
        im = self.canvas.image
        try:
            size = f'{path.stat().st_size:,} bytes'
        except OSError:
            size = 'File unavailable'
        self._show_message(
            QMessageBox.Information,
            'Image information',
            f'{path}\n\nSource size  ·  {size}\nCurrent dimensions  ·  '
            f'{im.width()} × {im.height()} px\n'
            f'Alpha channel  ·  {"Yes" if im.hasAlphaChannel() else "No"}',
        )

    def save(self) -> bool:
        if not self.has_image():
            return False
        if self.canvas.cropping:
            self._show_message(
                QMessageBox.Information,
                'Crop active',
                'Apply the crop or press Esc before saving.',
            )
            return False
        src = self.paths[self.index]
        filename, _ = QFileDialog.getSaveFileName(
            self,
            'Save a new PNG',
            str(src.with_name(src.stem + '-copy.png')),
            'PNG (*.png)',
            options=QFileDialog.DontConfirmOverwrite,
        )
        if not filename:
            return False
        target = Path(filename if filename.lower().endswith('.png') else filename + '.png')
        try:
            write_copy(self.canvas.image, target)
        except FileExistsError:
            self._show_message(
                QMessageBox.Warning,
                'File exists',
                'Choose a new filename. Existing files are never replaced.',
            )
            return False
        except (OSError, ValueError) as error:
            logger.warning('Unable to save copy to %s: %s', target, error)
            self._show_message(QMessageBox.Warning, 'Unable to save', str(error))
            return False
        self.dirty = False
        target_norm = _validate_path_string(target)
        if target_norm not in self.paths:
            self.paths.insert(self.index + 1, target_norm)
        self.index = self.paths.index(target_norm)
        self.original = self.canvas.image
        self.refresh()
        return True

    def leave(self) -> bool:
        if not self.dirty:
            return True
        choice = QMessageBox.question(
            self,
            'Unsaved edits',
            'Save your edits as a new PNG before leaving?',
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return choice == QMessageBox.Discard or (choice == QMessageBox.Save and self.save())

    def closeEvent(self, event) -> None:
        if not self.leave():
            event.ignore()
            return
        self.cancel_crop()
        self.canvas.image = QImage()
        self.original = QImage()
        self.paths = []
        event.accept()


def main(argv: list[str] | None = None) -> int:
    """Launch the LensNado GUI event loop with graceful signal handling."""
    args = parse_args(argv)
    configure_logging(args.verbose)

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    app = QApplication([sys.argv[0]])
    app.setApplicationName('LensNado')
    app.setApplicationVersion(__version__)
    app.setDesktopFileName('lensnado')

    window = Viewer()
    shutdown_requested = False

    def _handle_signal(signum: int, _frame) -> None:
        nonlocal shutdown_requested
        logger.info('Received signal %d; closing cleanly', signum)
        shutdown_requested = True

    signal_timer = QTimer()
    signal_timer.setInterval(200)

    def _poll_shutdown() -> None:
        if shutdown_requested:
            signal_timer.stop()
            window.close()
            if not window.isVisible():
                app.quit()

    signal_timer.timeout.connect(_poll_shutdown)
    signal_timer.start()
    app.aboutToQuit.connect(signal_timer.stop)

    for sig in (signal.SIGINT, signal.SIGTERM):
        with suppress(OSError, ValueError):
            signal.signal(sig, _handle_signal)

    def _excepthook(exc_type, exc_value, exc_tb) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            _handle_signal(signal.SIGINT, None)
            return
        logger.error('Unhandled exception', exc_info=(exc_type, exc_value, exc_tb))
        window._show_message(
            QMessageBox.Critical,
            'Unexpected error',
            'An unexpected error occurred. Run with --verbose for diagnostic logs.',
        )

    previous_hook = sys.excepthook
    sys.excepthook = _excepthook
    try:
        window.show()
        if args.paths:
            window.load(args.paths)
        return app.exec_()
    finally:
        sys.excepthook = previous_hook


if __name__ == '__main__':
    sys.exit(main())
