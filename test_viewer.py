import errno
import gzip
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from PyQt5.QtCore import QMimeData, QPoint, QSize, Qt, QUrl
from PyQt5.QtGui import QColor, QDragEnterEvent, QDropEvent, QImage, QImageReader
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QFileDialog, QMessageBox

import lensnado
from lensnado import (
    FORMATS,
    Viewer,
    listing,
    parse_args,
    read_image,
    write_copy,
)

app = QApplication.instance() or QApplication(['test_viewer'])


def _make_png_bytes(width: int, height: int) -> bytes:
    """Construct a minimal PNG byte stream with custom IHDR dimensions."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', crc)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b'\x00' * 64)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', idat) + chunk(b'IEND', b'')


class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.pic = QImage(120, 80, QImage.Format_ARGB32)
        self.pic.fill(QColor(255, 120, 70, 125))
        for name in ('pic2.png', 'pic10.png', 'pic1.png'):
            self.pic.save(str(self.folder / name))
        self.w = Viewer()
        self.w.show()
        app.processEvents()
        self.w.load([self.folder])
        app.processEvents()
        self.addCleanup(self.finish)

    def finish(self):
        self.w.dirty = False
        self.w.close()
        self.w.deleteLater()
        app.processEvents()

    def key(self, key):
        QTest.keyClick(self.w, key)
        QTest.qWait(50)

    def test_nav(self):
        self.assertEqual([p.name for p in self.w.paths], ['pic1.png', 'pic2.png', 'pic10.png'])
        self.key(Qt.Key_Left)
        self.assertEqual(self.w.index, 2)
        self.key(Qt.Key_Right)
        self.assertEqual(self.w.index, 0)

    def test_drop(self):
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.folder / 'pic2.png'))])
        for event_cls in (QDragEnterEvent, QDropEvent):
            e = event_cls(QPoint(20, 20), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(self.w, e)
            self.assertTrue(e.isAccepted())
        self.assertEqual(self.w.index, 1)

    def test_zoom_and_background(self):
        c = self.w.canvas
        self.key(Qt.Key_Equal)
        self.assertGreater(c.scale, 1)
        self.key(Qt.Key_F)
        self.assertEqual(c.scale, 1)
        for mode in (1, 2, 0):
            self.key(Qt.Key_B)
            self.assertEqual(c.mode, mode)

    def test_rotate_reset(self):
        self.key(Qt.Key_R)
        self.assertEqual(self.w.canvas.image.width(), 80)
        self.w.reset()
        self.assertEqual(self.w.canvas.image.width(), 120)

    def test_crop_save(self):
        c = self.w.canvas
        self.key(Qt.Key_C)
        self.assertTrue(c.cropping)
        xy = c.origin().toPoint()
        QTest.mousePress(c, Qt.LeftButton, pos=xy + QPoint(5, 5))
        QTest.mouseRelease(c, Qt.LeftButton, pos=xy + QPoint(55, 35))
        self.key(Qt.Key_Return)
        self.assertEqual((c.image.width(), c.image.height()), (50, 30))
        target = self.folder / 'export.png'
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(target), '')):
            self.assertTrue(self.w.save())
        self.assertEqual(read_image(target).pixelColor(0, 0).alpha(), 125)
        with self.assertRaises(FileExistsError):
            write_copy(self.pic, target)
        self.assertEqual(read_image(target).width(), 50)
        self.assertEqual(read_image(self.folder / 'pic1.png').width(), 120)

    def test_cancel(self):
        self.w.rotate()
        with patch.object(QMessageBox, 'question', return_value=QMessageBox.Cancel):
            self.w.step(1)
        self.assertTrue(self.w.dirty)
        self.assertEqual(self.w.index, 0)

    def test_invalid(self):
        file = self.folder / 'bad.png'
        file.write_bytes(b'bad')
        with self.assertRaises(ValueError):
            read_image(file)

    def test_read_image_limits_and_special_files(self):
        with self.assertRaises(FileNotFoundError):
            read_image(self.folder / 'missing.png')

        empty = self.folder / 'empty.png'
        empty.write_bytes(b'')
        with self.assertRaises(ValueError):
            read_image(empty)

        with self.assertRaises(ValueError):
            read_image(self.folder)

        if Path('/dev/null').exists():
            with self.assertRaises(ValueError):
                read_image('/dev/null')

        with self.assertRaises(ValueError):
            read_image('bad\x00path.png')

        bomb = self.folder / 'bomb.png'
        bomb.write_bytes(_make_png_bytes(20_000, 20_000))
        with self.assertRaisesRegex(ValueError, '100 megapixel'):
            read_image(bomb)

        zero = self.folder / 'zero.png'
        zero.write_bytes(_make_png_bytes(0, 10))
        with self.assertRaises(ValueError):
            read_image(zero)

        with patch.object(QImageReader, 'size', return_value=QSize(-1, -1)), self.assertRaises(ValueError):
            read_image(self.folder / 'pic1.png')

        with patch.object(lensnado, 'MAX_FILE_BYTES', 16), self.assertRaisesRegex(ValueError, 'size limit'):
            read_image(self.folder / 'pic1.png')

        svgz_bomb = self.folder / 'bomb.svgz'
        with gzip.open(svgz_bomb, 'wb') as gz:
            gz.write(b'<svg>' + b'A' * 4096 + b'</svg>')
        with patch.object(lensnado, 'MAX_SVG_UNCOMPRESSED_BYTES', 1024), self.assertRaisesRegex(ValueError, 'Compressed SVG'):
            read_image(svgz_bomb)

        bad_svgz = self.folder / 'bad.svgz'
        bad_svgz.write_bytes(b'not-gzip')
        with self.assertRaisesRegex(ValueError, 'Invalid compressed SVG'):
            read_image(bad_svgz)

        if 'svg' in FORMATS:
            svg = self.folder / 'valid.svg'
            svg.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" width="32" height="24">'
                '<rect width="32" height="24" fill="#77e4cb"/></svg>',
                encoding='utf-8',
            )
            im = read_image(svg)
            self.assertEqual((im.width(), im.height()), (32, 24))

    def test_listing_symlink_and_traversal_safety(self):
        with tempfile.TemporaryDirectory() as other_dir:
            outside = Path(other_dir) / 'secret.png'
            self.pic.save(str(outside))

            escape_link = self.folder / 'escape.png'
            escape_link.symlink_to(outside)

            broken_link = self.folder / 'broken.png'
            broken_link.symlink_to(self.folder / 'no_such_target.png')

            loop_link = self.folder / 'loop.png'
            loop_link.symlink_to(loop_link)

            internal_link = self.folder / 'pic3.png'
            internal_link.symlink_to(self.folder / 'pic1.png')

            hidden_file = self.folder / '.hidden.png'
            self.pic.save(str(hidden_file))

            items, idx = listing([self.folder])
            names = [p.name for p in items]
            self.assertNotIn('escape.png', names)
            self.assertNotIn('broken.png', names)
            self.assertNotIn('loop.png', names)
            self.assertNotIn('.hidden.png', names)
            self.assertIn('pic3.png', names)
            self.assertEqual(idx, 0)

            hidden_items, hidden_idx = listing([hidden_file])
            self.assertEqual(hidden_items[hidden_idx], hidden_file)

        with self.assertRaises(FileNotFoundError):
            listing([self.folder / 'missing.png'])

        empty_dir = self.folder / 'empty_dir'
        empty_dir.mkdir()
        with self.assertRaises(ValueError):
            listing([empty_dir])

        multi_items, _ = listing([self.folder / 'missing.png', self.folder / 'pic2.png'])
        self.assertEqual(multi_items, [self.folder / 'pic2.png'])

    def test_drag_drop_validation(self):
        invalid_urls = [
            QUrl('https://example.com/pic.png'),
            QUrl('http://127.0.0.1/pic.png'),
            QUrl('ftp://files.example/pic.png'),
            QUrl('javascript:alert(1)'),
            QUrl('data:image/png;base64,AA=='),
            QUrl('file://remote-host/share/pic.png'),
            QUrl.fromLocalFile(str(self.folder / 'nonexistent.png')),
        ]
        for url in invalid_urls:
            mime = QMimeData()
            mime.setUrls([url])
            for event_cls in (QDragEnterEvent, QDropEvent):
                ev = event_cls(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                QApplication.sendEvent(self.w, ev)
                self.assertFalse(ev.isAccepted(), f'Expected rejection for {url.toString()}')

        mixed = QMimeData()
        mixed.setUrls([
            QUrl('https://example.com/ignored.png'),
            QUrl.fromLocalFile(str(self.folder / 'pic10.png')),
        ])
        for event_cls in (QDragEnterEvent, QDropEvent):
            ev = event_cls(QPoint(10, 10), Qt.CopyAction, mixed, Qt.LeftButton, Qt.NoModifier)
            QApplication.sendEvent(self.w, ev)
            self.assertTrue(ev.isAccepted())
        self.assertEqual(self.w.paths[self.w.index].name, 'pic10.png')

        with patch.object(lensnado, 'MAX_DROP_URLS', 1):
            capped = QMimeData()
            capped.setUrls([
                QUrl.fromLocalFile(str(self.folder / 'pic1.png')),
                QUrl.fromLocalFile(str(self.folder / 'pic2.png')),
            ])
            extracted = self.w._extract_drop_paths(
                QDropEvent(QPoint(10, 10), Qt.CopyAction, capped, Qt.LeftButton, Qt.NoModifier)
            )
            self.assertEqual(len(extracted), 1)

    def test_write_copy_atomic_and_safe(self):
        with self.assertRaises(ValueError):
            write_copy(QImage(), self.folder / 'null.png')

        dangling_target = self.folder / 'never_created.png'
        dangling_link = self.folder / 'dangling.png'
        dangling_link.symlink_to(dangling_target)
        with self.assertRaises(FileExistsError):
            write_copy(self.pic, dangling_link)
        self.assertFalse(dangling_target.exists())

        with self.assertRaises(FileNotFoundError):
            write_copy(self.pic, self.folder / 'missing_parent' / 'out.png')

        failed_target = self.folder / 'failed.png'
        with patch('lensnado.os.link', side_effect=OSError(errno.EACCES, 'denied')), self.assertRaises(OSError):
            write_copy(self.pic, failed_target)
        self.assertFalse(failed_target.exists())
        self.assertEqual(list(self.folder.glob('.lensnado-*.tmp')), [])

        fallback_target = self.folder / 'fallback.png'
        with patch('lensnado.os.link', side_effect=OSError(errno.EPERM, 'not supported')):
            write_copy(self.pic, fallback_target)
            with self.assertRaises(FileExistsError):
                write_copy(self.pic, fallback_target)
        self.assertEqual(read_image(fallback_target).width(), 120)

    def test_empty_state_actions_safe(self):
        empty_viewer = Viewer()
        empty_viewer.show()
        app.processEvents()
        try:
            self.assertFalse(empty_viewer.has_image())
            self.assertFalse(empty_viewer.actions.isEnabled())
            self.assertFalse(empty_viewer.bottom.isEnabled())
            for fn in (
                empty_viewer.rotate,
                empty_viewer.crop,
                empty_viewer.apply_crop,
                empty_viewer.reset,
                empty_viewer.info,
                empty_viewer.save,
                empty_viewer.actual,
                empty_viewer.background,
                empty_viewer.escape,
            ):
                fn()
            empty_viewer.step(1)
            for key in (Qt.Key_R, Qt.Key_C, Qt.Key_I, Qt.Key_B, Qt.Key_1, Qt.Key_F):
                QTest.keyClick(empty_viewer, key)
            self.assertFalse(empty_viewer.has_image())
            self.assertFalse(empty_viewer.dirty)
        finally:
            empty_viewer.close()
            empty_viewer.deleteLater()
            app.processEvents()

    def test_invalid_crop_and_escape(self):
        c = self.w.canvas
        self.key(Qt.Key_C)
        self.assertTrue(c.cropping)
        xy = c.origin().toPoint()
        QTest.mousePress(c, Qt.LeftButton, pos=xy + QPoint(10, 10))
        QTest.mouseRelease(c, Qt.LeftButton, pos=xy + QPoint(10, 10))
        self.key(Qt.Key_Return)
        self.assertFalse(self.w.dirty)
        self.assertEqual((c.image.width(), c.image.height()), (120, 80))

        self.key(Qt.Key_Escape)
        self.assertFalse(c.cropping)
        self.assertIn('120 × 80', self.w.dimensions.text())

    def test_cli_args(self):
        parsed = parse_args(['--verbose', 'a.png', 'folder'])
        self.assertTrue(parsed.verbose)
        self.assertEqual(parsed.paths, ['a.png', 'folder'])

        for flag in ('--help', '--version'):
            with patch('sys.stdout'), self.assertRaises(SystemExit) as ctx:
                parse_args([flag])
            self.assertEqual(ctx.exception.code, 0)

        with patch('sys.stderr'), self.assertRaises(SystemExit) as ctx:
            parse_args(['--not-a-real-flag'])
        self.assertEqual(ctx.exception.code, 2)

    def test_accessibility_and_plain_text_dialogs(self):
        self.assertTrue(self.w.canvas.accessibleName())
        self.assertTrue(self.w.position.accessibleName())
        self.assertTrue(self.w.dimensions.accessibleName())
        self.assertEqual(self.w.percent.accessibleName(), 'Actual size')

        html_file = self.folder / '<b>injected.png'
        self.pic.save(str(html_file))
        self.w.load([html_file])
        app.processEvents()
        with patch.object(QMessageBox, 'exec_', return_value=QMessageBox.Ok) as mocked_exec:
            self.w.info()
            mocked_exec.assert_called_once()

    def test_close_clears_image_buffers(self):
        self.assertFalse(self.w.canvas.image.isNull())
        self.w.dirty = False
        self.w.close()
        self.assertTrue(self.w.canvas.image.isNull())
        self.assertTrue(self.w.original.isNull())
        self.assertEqual(self.w.paths, [])
