"""Makes the README pictures from the demo board. Run: python tools/screenshots.py docs"""

import sys
import tempfile
import time

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from solderscope import theme
from solderscope.app import open_window
from solderscope.shapes import Shape


def main(out):
    QApplication.setOrganizationName("solderscope")
    QApplication.setApplicationName("solderscope")
    app = QApplication([])
    theme.apply(app)
    with tempfile.TemporaryDirectory() as tmp:
        QSettings.setPath(QSettings.NativeFormat, QSettings.UserScope, tmp)
        win = open_window(demo=True, folder=tmp + "/captures")
        win.folder_label.setText("~/Pictures/Solderscope")
        win.resize(1280, 820)

        def spin(seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)

        def shot(name):
            win.toast.hide()
            spin(.4)
            win.grab().save(f"{out}/{name}.png")

        spin(2)
        win.capture()
        spin(1.1)
        k = 80
        view = win.view

        def at(*pts):
            return [[x * k - 40, y * k - 40] for x, y in pts]

        view.load_shapes([
            Shape("distance", at((2.4, 3.1), (6.55, 3.1))),
            Shape("distance", at((2.85, 2.25), (3.5, 2.25))),
            Shape("diameter", at((6.6, .7), (7.2, .7))),
            Shape("box", at((.5, 4.4), (2.1, 5.2))),
            Shape("arrow", at((5.4, 5.35), (4.5, 4.85)), "Solder bridge"),
        ])
        view.select(view.shapes[0])
        spin(.3)
        win.capture()
        shot("measure")

        view.load_shapes([])
        win.tabs.setCurrentIndex(1)
        win._set_mode("Difference")
        shot("compare")
        win._set_mode("Wipe")
        view.wipe = .52
        shot("wipe")
        win._set_mode("Off")
        win.tabs.setCurrentIndex(2)
        win.ring.setValue(28)
        spin(1)
        shot("focus")
        win.ring.setValue(0)
        win.source.stop()
        spin(.3)
        for state in ("missing", "no_access"):
            win._state(state, "")
            shot(state)
        win.close()


main(sys.argv[1] if len(sys.argv) > 1 else "docs")
