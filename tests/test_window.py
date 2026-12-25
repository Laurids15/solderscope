import time

import numpy as np
import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from solderscope import shapes as sh
from solderscope import vision
from solderscope.selftest import run
from solderscope.source import UsbSource, demo_board
from solderscope.window import Window


@pytest.fixture
def win(app, settings, tmp_path):
    source = UsbSource()                    # never started: tests push frames by hand
    w = Window(source, tmp_path / "captures")
    w.show()
    app.processEvents()
    w.push = lambda: w._frame(None, demo_board())
    w._state("live", "")
    w.push()
    yield w
    w.close()


def drag(win, a, b, mod=Qt.NoModifier):
    a, b = (win.view.to_view(QPointF(*p)).toPoint() for p in (a, b))
    QTest.mousePress(win.view, Qt.LeftButton, mod, a)
    QTest.mouseMove(win.view, (a + b) / 2)
    QTest.mouseMove(win.view, b)
    QTest.mouseRelease(win.view, Qt.LeftButton, mod, b)


def click(win, p):
    QTest.mouseMove(win.view, win.view.to_view(QPointF(*p)).toPoint())
    QTest.mouseClick(win.view, Qt.LeftButton, Qt.NoModifier,
                     win.view.to_view(QPointF(*p)).toPoint())


def test_self_test(app, settings, tmp_path):
    assert run(app, str(tmp_path)) == 0


def test_draw_by_drag_and_by_click(win):
    win.view.set_tool("distance")
    drag(win, (100, 100), (300, 100))
    click(win, (100, 200))
    click(win, (300, 200))
    win.view.set_tool("angle")
    for p in ((300, 300), (200, 300), (200, 400)):
        click(win, p)
    kinds = [s.kind for s in win.view.shapes]
    assert kinds == ["distance", "distance", "angle"]
    assert sh.length(win.view.shapes[0]) == pytest.approx(200, abs=3)
    assert sh.length(win.view.shapes[1]) == pytest.approx(200, abs=3)
    assert sh.angle(win.view.shapes[2]) == pytest.approx(90, abs=2)
    assert win.table.topLevelItemCount() == 3


def test_move_handle_and_undo(win):
    win.view.set_tool("distance")
    drag(win, (100, 100), (300, 100))
    win.view.set_tool("select")
    drag(win, (300, 100), (400, 100))
    assert sh.length(win.view.shapes[0]) == pytest.approx(300, abs=3)
    win.view.undo()
    assert sh.length(win.view.shapes[0]) == pytest.approx(200, abs=3)
    win.view.redo()
    assert sh.length(win.view.shapes[0]) == pytest.approx(300, abs=3)
    win.view.undo()
    win.view.undo()
    assert win.view.shapes == []


def test_scale_survives_rotation(win):
    win.add_scale("Test", 7.2)              # 720 px wide, so 0.01 mm per px
    win.view.load_shapes([sh.Shape("distance", [[100, 100], [300, 100]])])
    before = win.shown.copy()
    for _ in range(4):
        win.rotate()
        win.push()
        assert sh.value(win.view.shapes[0], win.view.scale) == "2.000 mm"
    assert (win.shown == before).all()
    assert win.view.shapes[0].pts == [[100, 100], [300, 100]]


def test_turns_match_between_frames(win):
    """What the buttons do at once must equal what the next frame looks like."""
    for step in (win.rotate, lambda: win.flip("h"), win.rotate, lambda: win.flip("v"),
                 win.rotate, win.rotate, lambda: win.flip("h"), win.rotate):
        step()
        now = win.base.copy()
        win.push()
        assert (win.base == now).all()


def test_capture_reopens_with_editable_notes(win):
    win.add_scale("Test", 7.2)
    win.view.load_shapes([sh.Shape("box", [[10, 10], [110, 60]])])
    path = win.capture()
    win.view.clear_shapes()
    win.show_still(path)
    assert not win.live
    assert win.table.topLevelItem(0).text(1) == "1.000 × 0.500 mm"
    pixels = win.base.copy()

    win.sliders["brightness"].setValue(80)  # looks only, never written to the file
    win.view.load_shapes([sh.Shape("text", [[50, 50]], "changed")])
    win.go_live()
    assert win.live and win.view.shapes == [] and win.sliders["brightness"].value() == 0
    img = QImage(str(path))
    assert sh.load(img.text("Solderscope"))[0][0].text == "changed"
    assert (vision.to_array(img) == pixels).all()


def test_foreign_picture_is_never_overwritten(win, tmp_path):
    path = tmp_path / "mine.png"
    demo_board().save(str(path))
    before = path.read_bytes()
    win.show_still(path)
    win.view.load_shapes([sh.Shape("text", [[50, 50]], "note")])
    win.go_live()
    assert path.read_bytes() == before
    copies = list((tmp_path / "captures").glob("*.png"))
    assert len(copies) == 1 and "note" in QImage(str(copies[0])).text("Solderscope")


def test_unplugging(win):
    win.freeze_button.setChecked(True)
    win._state("missing", "")
    assert win.capture_button.isEnabled() and not win.card.isVisible()  # frozen stays
    win.freeze_button.setChecked(False)
    win._state("missing", "")
    assert win.card.isVisible() and not win.capture_button.isEnabled()
    assert win.capture() is None
    win._state("live", "")
    win.push()
    assert not win.card.isVisible() and win.capture_button.isEnabled()


def test_unwritable_folder_is_reported(win):
    win.folder = win.folder / "file" / "sub"
    win.folder.parent.parent.mkdir(parents=True, exist_ok=True)
    win.folder.parent.write_text("in the way")
    assert win.capture() is None
    assert "Not saved" in win.toast.text()
    win.record_button.setChecked(True)
    assert win.recorder is None and not win.record_button.isChecked()


def test_compare_modes(win):
    win._set_reference(vision.to_array(demo_board(False)))
    plain = win.view.grab().toImage()
    for mode in ("Wipe", "Blend", "Difference", "Blink"):
        win.modes[mode].click()
        if mode == "Blink":
            win._blink()
        assert win.view.grab().toImage() != plain, mode
    win._nudge(3, -2)
    win._align()
    assert win.shift == (0, 0)
    assert win.export().exists()


def test_reference_of_another_size(win):
    win._set_reference(np.full((100, 100, 3), 50, np.uint8))
    win._set_mode("Difference")
    win.push()


def test_reconnect_loop(app, monkeypatch):
    """No access at first, then a working microscope, then unplugged."""
    from solderscope import usbcam
    from solderscope.source import encode_jpeg
    jpeg = encode_jpeg(demo_board())
    script = iter(["denied", "live", "gone"])

    class Scope:
        variant = "jpeg"

        def __init__(self, dev, hd=False):
            if next(script) == "denied":
                raise usbcam.NoAccess("x")
            self.n = 0
            self.assembler = type("A", (), {"button": False, "feed": lambda _, d: d})()

        def read_packet(self):
            self.n += 1
            if self.n > 3:
                raise usbcam.usb.core.USBError("gone")
            return jpeg

        def close(self):
            pass

    calls = iter([1, 1])
    monkeypatch.setattr(usbcam, "find_device", lambda ids=None: next(calls, None))
    monkeypatch.setattr(usbcam, "Microscope", Scope)
    source, seen, frames = UsbSource(), [], []
    source.state.connect(lambda name, _: seen.append(name))
    source.frame.connect(lambda *_: (frames.append(1), source.frame_done()))
    source.start()
    end = time.monotonic() + 8
    while "missing" not in seen and time.monotonic() < end:
        app.processEvents()
        time.sleep(.01)
    source.stop()
    assert seen == ["starting", "no_access", "starting", "live", "lost", "missing"]
    assert frames
