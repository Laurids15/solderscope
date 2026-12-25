"""Drives the real window on the demo board, to check a build end to end."""

import sys
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QSettings, Qt
from PySide6.QtTest import QTest


def run(app, folder):
    from . import usbcam
    from .app import open_window
    from .recorder import AviRecorder  # noqa: F401
    from .shapes import length, load

    QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, folder)
    win = open_window(demo=True, folder=folder)

    def wait(what, cond, seconds=10):
        end = time.monotonic() + seconds
        while not cond():
            if time.monotonic() > end:
                raise AssertionError(f"timed out: {what}")
            app.processEvents()
            time.sleep(0.005)
        print("ok  ", what)

    try:
        assert usbcam.backend() is not None, "libusb did not load"
        print("ok   libusb")
        wait("live picture", lambda: win.view.image is not None)

        # measure the chip body, 4.15 mm wide in the drawing
        win.view.set_tool("distance")
        k = 1 / 0.0125
        ends = [win.view.to_view(QPointF(x * k - 40, 3.3 * k - 40)).toPoint()
                for x in (2.4, 6.55)]
        QTest.mousePress(win.view, Qt.LeftButton, Qt.NoModifier, ends[0])
        QTest.mouseMove(win.view, (ends[0] + ends[1]) / 2)
        QTest.mouseMove(win.view, ends[1])
        QTest.mouseRelease(win.view, Qt.LeftButton, Qt.NoModifier, ends[1] + QPoint(0, 0))
        mm = length(win.view.shapes[0]) * win.view.scale.mm_per_px
        assert abs(mm - 4.15) < 0.05, f"measured {mm} mm, expected 4.15"
        print("ok   measuring")

        png = win.capture()
        from PySide6.QtGui import QImage
        shapes, fov = load(QImage(str(png)).text("Solderscope"))
        assert len(shapes) == 1 and fov, "capture lost its measurements"
        print("ok   capture")

        win.record_button.setChecked(True)
        wait("recording", lambda: win.recorder and len(win.recorder.index) > 5)
        win.record_button.setChecked(False)
        assert list(Path(folder).glob("*.avi")), "no video file"
        assert win.export(), "export failed"
        print("ok   video and export")
    except AssertionError as e:
        print("FAIL", e, file=sys.stderr)
        return 1
    finally:
        win.close()
    print("Self-test passed")
    return 0
