"""Where images come from: the USB microscope, or a drawn demo board."""

import threading
import time

import numpy as np
import usb.core
from PySide6.QtCore import QBuffer, QObject, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import usbcam, vision


class Source(QObject):
    frame = Signal(object, object)      # jpeg bytes or None, QImage
    state = Signal(str, str)            # name, detail
    button = Signal()

    def __init__(self):
        super().__init__()
        self._stop = threading.Event()
        self._thread = None
        self._pending = threading.Semaphore(2)

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(5)

    def frame_done(self):
        """The window has shown a frame. Slow windows drop frames, not memory."""
        self._pending.release()

    def _deliver(self, jpeg, img):
        if not img.isNull() and self._pending.acquire(blocking=False):
            self.frame.emit(jpeg, img)


class UsbSource(Source):
    """Finds the microscope, streams, and reconnects after it was unplugged."""

    def __init__(self, ids=None, hd=False):
        super().__init__()
        self.ids, self.hd = ids, hd
        self._restart = threading.Event()

    def set_hd(self, hd):
        self.hd = hd
        self._restart.set()

    def retry(self):
        self._restart.set()

    def _run(self):
        last = None

        def report(*state):
            nonlocal last
            if state != last:
                last = state
                self.state.emit(*state)

        while not self._stop.is_set():
            self._restart.clear()
            scope = None
            try:
                dev = usbcam.find_device(self.ids)
                if dev is None:
                    report("missing", "")
                else:
                    if last is None or last[0] != "stalled":
                        report("starting", "")
                    scope = usbcam.Microscope(dev, hd=self.hd)
                    self._stream(scope, report)
            except usbcam.NoAccess:
                report("no_access", "")
            except usbcam.Busy:
                report("busy", "")
            except usbcam.CameraError as e:
                report("error", str(e))
            except usb.core.USBError as e:
                report("lost", str(e))
            finally:
                if scope is not None:
                    scope.close()
            self._stop.wait(1.0)

    def _stream(self, scope, report):
        asm = scope.assembler
        was_down = False
        last_frame = time.monotonic()
        while not self._stop.is_set() and not self._restart.is_set():
            pkt = scope.read_packet()
            data = asm.feed(pkt) if pkt else None
            if asm.button and not was_down:
                self.button.emit()
            was_down = asm.button
            if data:
                if scope.variant == "jpeg":
                    img = QImage.fromData(data, "JPG")
                else:
                    img = vision.to_image(vision.yuyv_to_rgb(data, *scope.size))
                    data = None
                if not img.isNull():
                    last_frame = time.monotonic()
                    report("live", "")
                    self._deliver(data, img)
            elif time.monotonic() - last_frame > 5:
                report("stalled", f"{asm.bad_packets} unreadable packets, "
                                  f"{asm.bad_frames} unreadable images")
                return


# --------------------------------------------------------------------- demo

DEMO_MM_PER_PX = 0.0125             # 640 px is 8 mm


def demo_board(defect=True):
    """A drawn piece of circuit board, to scale at DEMO_MM_PER_PX."""
    k = 1 / DEMO_MM_PER_PX
    img = QImage(720, 560, QImage.Format_RGB888)
    img.fill(QColor("#1d5a3c"))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)

    def mm(x, y, w, h):
        return QRectF(x * k, y * k, w * k, h * k)

    p.setPen(QPen(QColor("#2f7a50"), 0.25 * k, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    for pts in ([(0, .8), (2.4, .8), (3.1, 1.5), (3.1, 2.3)], [(4.4, 0), (4.4, 2.3)],
                [(5.6, 2.3), (5.6, 1.3), (9, 1.3)], [(0, 3.7), (1.2, 3.7)],
                [(3.1, 5), (3.1, 7)], [(6.9, 4.6), (9, 4.6)], [(4.4, 5), (5.2, 5.8), (5.2, 7)]):
        p.drawPolyline([QPointF(x * k, y * k) for x, y in pts])
    for x, y in ((6.9, .7), (1.2, 5.9), (7.9, 6.1)):       # vias
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#c9a54c"))
        p.drawEllipse(QPointF(x * k, y * k), .3 * k, .3 * k)
        p.setBrush(QColor("#0c1a13"))
        p.drawEllipse(QPointF(x * k, y * k), .15 * k, .15 * k)

    def solder(r):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#a9afb3"))
        p.drawRoundedRect(r, 5, 5)
        p.setBrush(QColor("#e9edef"))
        p.drawRoundedRect(r.adjusted(r.width() * .18, r.height() * .14,
                                     -r.width() * .42, -r.height() * .55), 4, 4)

    # SOIC-ish chip, 0.65 mm pitch
    for i in range(6):
        x = 2.85 + i * .65
        solder(mm(x - .15, 2.0, .3, .75))
        solder(mm(x - .15, 4.35, .3, .75))
    if defect:                                             # bridge, pins 3 and 4
        solder(mm(2.85 + 2 * .65 - .05, 4.68, .75, .3))
    p.setBrush(QColor("#23262a"))
    p.drawRoundedRect(mm(2.4, 2.6, 4.15, 1.9), 4, 4)
    p.setBrush(QColor("#30353a"))
    p.drawEllipse(QPointF(2.75 * k, 4.15 * k), .14 * k, .14 * k)
    font = QFont("B612", 1)
    font.setPixelSize(26)
    p.setFont(font)
    p.setPen(QColor("#9aa1a7"))
    p.drawText(mm(2.4, 2.6, 4.15, 1.9), Qt.AlignCenter, "SCOPE 01")

    def chip(x, y, body, text):                            # 0603: 1.6 x 0.8 mm
        solder(mm(x - .25, y - .05, .65, .9))
        solder(mm(x + 1.2, y - .05, .65, .9))
        p.setBrush(QColor(body))
        p.drawRect(mm(x + .3, y, 1.0, .8))
        p.setBrush(QColor("#ccd1d4"))
        p.drawRect(mm(x, y, .3, .8))
        p.drawRect(mm(x + 1.3, y, .3, .8))
        if text:
            font.setPixelSize(24)
            p.setFont(font)
            p.setPen(QColor("#e8e8e8"))
            p.drawText(mm(x + .3, y, 1.0, .8), Qt.AlignCenter, text)
            p.setPen(Qt.NoPen)

    chip(.5, 1.5, "#26282c", "103")
    chip(.5, 4.4, "#a98a63", "")
    chip(5.7, 5.5, "#26282c", "472")
    font.setPixelSize(24)
    p.setFont(font)
    p.setPen(QColor("#eef0ea"))
    for x, y, t in ((1.0, 1.35, "R7"), (1.0, 4.2, "C3"), (6.2, 5.35, "R9"), (7.0, 3.1, "U2")):
        p.drawText(QPointF(x * k, y * k), t)
    p.end()
    return img


def encode_jpeg(img, quality=92):
    buf = QBuffer()
    buf.open(QBuffer.WriteOnly)
    img.save(buf, "JPG", quality)
    return bytes(buf.data())


class DemoSource(Source):
    """Streams the drawn board with a little noise. `focus`: 0 is sharp."""

    def __init__(self):
        super().__init__()
        self.focus = 0
        self.fps = 12

    def _run(self):
        board = vision.to_array(demo_board())
        rng = np.random.default_rng(4)
        noise = rng.normal(0, 3, (600, 760, 1)).astype(np.int16)
        self.state.emit("demo", "")
        while not self._stop.is_set():
            view = board[40:520, 40:680]
            blur = abs(self.focus) / 6
            if blur > .3:
                small = vision.to_image(view)
                w, h = 640, 480
                small = small.scaled(int(w / (1 + blur)), int(h / (1 + blur)),
                                     Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                view = vision.to_array(small.scaled(w, h, Qt.IgnoreAspectRatio,
                                                    Qt.SmoothTransformation))
            ny, nx = rng.integers(0, 110, 2)
            arr = np.clip(view.astype(np.int16) + noise[ny:ny + 480, nx:nx + 640], 0, 255)
            jpeg = encode_jpeg(vision.to_image(arr.astype(np.uint8)))
            self._deliver(jpeg, QImage.fromData(jpeg, "JPG"))
            self._stop.wait(1 / self.fps)
