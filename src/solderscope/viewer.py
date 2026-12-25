"""The image area: zoom, pan, measuring, notes, and the wipe comparison."""

import math

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QInputDialog, QLineEdit, QWidget

from . import shapes as sh
from .theme import GOLD, STAGE


class Viewer(QWidget):
    changed = Signal()              # shapes or selection changed
    tool_changed = Signal(str)
    calibrated = Signal(float)      # length in image pixels
    zoom_changed = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(320, 240)
        self.setAccessibleName("Microscope image")
        self.image = None
        self.overlay = None             # QImage drawn left of the wipe line, or blended
        self.wipe = None                # 0..1, or None
        self.blend = 0.0
        self.fit = True
        self.zoom = 1.0
        self.center = QPointF(320, 240)     # image point in the middle of the widget
        self.shapes = []
        self.selected = None
        self.tool = "select"
        self.draft = None
        self.scale = sh.Scale()
        self.show_scale_bar = True
        self._undo, self._redo = [], []
        self._drag = None
        self._mouse = None
        self._press = None

    # -- geometry

    def set_image(self, img):
        resized = self.image is None or img.size() != self.image.size()
        self.image = img
        if resized:
            self.fit_view()
        self.update()

    def _fit_zoom(self):
        if self.image is None:
            return 1.0
        return max(0.01, min((self.width() - 24) / self.image.width(),
                             (self.height() - 24) / self.image.height()))

    def fit_view(self):
        self.fit = True
        self._refit()

    def _refit(self):
        if self.image is not None and self.fit:
            self.zoom = self._fit_zoom()
            self.center = QPointF(self.image.width() / 2, self.image.height() / 2)
            self.zoom_changed.emit(self.zoom)
            self.update()

    def set_zoom(self, zoom, anchor=None):
        if self.image is None:
            return
        zoom = max(min(0.25, self._fit_zoom()), min(24.0, zoom))
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        keep = self.to_image(anchor)
        self.fit = False
        self.zoom = zoom
        mid = QPointF(self.width() / 2, self.height() / 2)
        self.center = keep - (anchor - mid) / zoom
        self._clamp()
        self.zoom_changed.emit(zoom)
        self.update()

    def _clamp(self):
        w, h = self.image.width(), self.image.height()
        self.center = QPointF(max(0, min(w, self.center.x())), max(0, min(h, self.center.y())))

    def resizeEvent(self, _):
        self._refit()

    def to_view(self, p):
        return (p - self.center) * self.zoom + QPointF(self.width() / 2, self.height() / 2)

    def to_image(self, p):
        return (p - QPointF(self.width() / 2, self.height() / 2)) / self.zoom + self.center

    # -- shapes and undo

    def _snapshot(self):
        self._undo.append([s.copy() for s in self.shapes])
        del self._undo[:-100]
        self._redo.clear()

    def _swap(self, a, b):
        if a:
            b.append([s.copy() for s in self.shapes])
            self.shapes, self.selected, self.draft = a.pop(), None, None
            self._emit()

    def undo(self):
        self._swap(self._undo, self._redo)

    def redo(self):
        self._swap(self._redo, self._undo)

    def _emit(self):
        self.changed.emit()
        self.update()

    def load_shapes(self, shapes):
        self.shapes, self.selected, self.draft = shapes, None, None
        self._undo.clear()
        self._redo.clear()
        self._emit()

    def map_shapes(self, fn):
        """Move every point with the image, for rotate and flip."""
        for group in [self.shapes, *self._undo, *self._redo]:
            for s in group:
                s.pts = [list(fn(*pt)) for pt in s.pts]
        self.draft = None
        self._emit()

    def delete_selected(self):
        if self.selected is not None:
            self._snapshot()
            self.shapes = [s for s in self.shapes if s is not self.selected]
            self.selected = None
            self._emit()

    def clear_shapes(self):
        if self.shapes:
            self._snapshot()
            self.shapes, self.selected = [], None
            self._emit()

    def select(self, shape):
        self.selected = shape
        self._emit()

    def set_tool(self, tool):
        self.draft = None
        if tool != self.tool:
            self.tool = tool
            self.tool_changed.emit(tool)
        if tool != "select":
            self.selected = None
            self.changed.emit()
        self.setCursor(Qt.ArrowCursor if tool == "select" else Qt.CrossCursor)
        self.update()

    def _ask_text(self, title, text=""):
        text, ok = QInputDialog.getText(self, title, "Text", QLineEdit.Normal, text)
        return text.strip() if ok else None

    def _finish_draft(self):
        s, self.draft = self.draft, None
        self._press = None
        if s.kind == "calibrate":
            size = sh.length(s)
            self.set_tool("select")
            if size >= 5:
                self.calibrated.emit(size)
            return
        if s.kind in ("distance", "diameter", "arrow", "box") and sh.length(s) < 1:
            self.update()
            return
        if s.kind in ("arrow", "text"):
            self.update()
            text = self._ask_text("Add note")
            if text is None or (s.kind == "text" and not text):
                self.update()
                return
            s.text = text
        self._snapshot()
        self.shapes.append(s)
        self.selected = s
        self._emit()

    # -- mouse

    def _pos(self, event, origin=None):
        """Image point under the mouse. Shift snaps to 45 degree steps."""
        p = self.to_image(event.position())
        x = max(0.0, min(float(self.image.width()), p.x()))
        y = max(0.0, min(float(self.image.height()), p.y()))
        if origin and event.modifiers() & Qt.ShiftModifier:
            dx, dy = x - origin[0], y - origin[1]
            a = round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4
            r = dx * math.cos(a) + dy * math.sin(a)
            x, y = origin[0] + r * math.cos(a), origin[1] + r * math.sin(a)
        return [x, y]

    def _wipe_x(self):
        r = self._image_rect()
        return r.left() + r.width() * self.wipe

    def _image_rect(self):
        return QRectF(self.to_view(QPointF(0, 0)),
                      self.to_view(QPointF(self.image.width(), self.image.height())))

    def mousePressEvent(self, e):
        if self.image is None:
            return
        pos = e.position()
        pan = (e.button() == Qt.MiddleButton or e.button() == Qt.LeftButton
               and e.modifiers() & Qt.ControlModifier)
        if pan:
            self._drag = ("pan", pos, QPointF(self.center))
            self.setCursor(Qt.ClosedHandCursor)
            return
        if e.button() != Qt.LeftButton:
            return
        if self.draft is not None:                      # next click of a click-click shape
            self._press = pos
            return
        if self.tool == "select":
            if self.wipe is not None and abs(pos.x() - self._wipe_x()) < 9:
                self._drag = ("wipe",)
                return
            found = sh.hit(self.shapes, pos, self.scale, self.to_view)
            if found:
                s, handle = found
                self.selected = s
                self._drag = ("shape", s, handle, self.to_image(pos), s.copy(), False)
                self._emit()
            else:
                if self.selected:
                    self.select(None)
                self._drag = ("pan", pos, QPointF(self.center))
                self.setCursor(Qt.ClosedHandCursor)
            return
        p = self._pos(e)
        self._press = pos
        self.draft = sh.Shape(self.tool, [p] if sh.POINTS[self.tool] == 1 else [p, list(p)])
        if self.tool == "text":
            self._finish_draft()
        self.update()

    def mouseMoveEvent(self, e):
        self._mouse = e.position()
        if self.image is None:
            return
        if self._drag:
            kind = self._drag[0]
            if kind == "pan":
                self.fit = False
                self.center = self._drag[2] - (self._mouse - self._drag[1]) / self.zoom
                self._clamp()
            elif kind == "wipe":
                r = self._image_rect()
                self.wipe = max(0.0, min(1.0, (self._mouse.x() - r.left()) / r.width()))
            else:
                _, s, handle, start, before, moved = self._drag
                if not moved:
                    if (self.to_view(start) - self._mouse).manhattanLength() < 3:
                        return
                    now = [q.copy() for q in self.shapes]
                    now[next(i for i, q in enumerate(self.shapes) if q is s)] = before.copy()
                    self._undo.append(now)
                    self._redo.clear()
                    self._drag = (kind, s, handle, start, before, True)
                if handle is None:
                    d = self.to_image(self._mouse) - start
                    s.pts = [[x + d.x(), y + d.y()] for x, y in before.pts]
                else:
                    origin = None
                    if len(s.pts) > 1:
                        origin = s.pts[1 if handle != 1 else 0]
                    s.pts[handle] = self._pos(e, origin)
                self.changed.emit()
        elif self.draft is not None:
            self.draft.pts[-1] = self._pos(e, self.draft.pts[-2])
        elif self.tool == "select":
            over_wipe = self.wipe is not None and abs(self._mouse.x() - self._wipe_x()) < 9
            if over_wipe:
                self.setCursor(Qt.SplitHCursor)
            elif sh.hit(self.shapes, self._mouse, self.scale, self.to_view):
                self.setCursor(Qt.SizeAllCursor)
            else:
                self.setCursor(Qt.OpenHandCursor if not self.fit else Qt.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = None
            self.setCursor(Qt.ArrowCursor if self.tool == "select" else Qt.CrossCursor)
            self.update()
            return
        if self.draft is None or self._press is None or e.button() != Qt.LeftButton:
            return
        moved = (e.position() - self._press).manhattanLength() > 5
        first = len(self.draft.pts) == 2 and sh.length(self.draft) * self.zoom < 5
        self._press = None
        if first and not moved:
            return                      # a click: the second point comes with the next one
        self.draft.pts[-1] = self._pos(e, self.draft.pts[-2])
        if len(self.draft.pts) < sh.POINTS[self.draft.kind]:
            self.draft.pts.append(list(self.draft.pts[-1]))
            self.update()
        else:
            self._finish_draft()

    def mouseDoubleClickEvent(self, e):
        if self.image is None or self.tool != "select":
            return self.mousePressEvent(e)
        found = sh.hit(self.shapes, e.position(), self.scale, self.to_view)
        if found and found[0].kind in ("text", "arrow"):
            s = found[0]
            self._drag = None
            text = self._ask_text("Edit note", s.text)
            if text is not None and (text or s.kind == "arrow"):
                self._snapshot()
                s.text = text
                self._emit()
        elif not found:
            self._drag = None
            self.set_zoom(3 * self._fit_zoom(), e.position()) if self.fit else self.fit_view()

    def wheelEvent(self, e):
        if e.angleDelta().y():
            self.set_zoom(self.zoom * 1.0015 ** e.angleDelta().y(), e.position())

    def leaveEvent(self, _):
        self._mouse = None
        self.update()

    # -- painting

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(STAGE))
        if self.image is None:
            return
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom < 5)
        r = self._image_rect()
        p.drawImage(r, self.image)
        self._paint_overlay(p, r)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        sh.paint(p, self.shapes, self.scale, self.to_view, self.selected)
        if self.draft is not None:
            sh.paint_one(p, self.draft, self.scale, self.to_view, True, handles=False)
        if self.show_scale_bar:
            sh.paint_scale_bar(p, self.scale, self.zoom, max(r.left(), 0) + 18,
                               min(r.bottom(), self.height()) - 16)
        placing = self.tool != "select" and self.tool != "text"
        if self._drag and self._drag[0] == "shape" and self._drag[2] is not None:
            placing = True
        if placing and self._mouse is not None and r.contains(self._mouse):
            self._paint_loupe(p)

    def _paint_overlay(self, p, r):
        if self.overlay is None:
            return
        if self.wipe is not None:
            x = self._wipe_x()
            p.save()
            p.setClipRect(QRectF(r.left(), r.top(), x - r.left(), r.height()))
            p.drawImage(r, self.overlay)
            p.restore()
            p.setPen(QPen(QColor(GOLD), 2))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            y = max(20, r.top() + 20)
            for text, dx in (("Reference", -46), ("Now", 28)):
                sh.paint_label(p, text, QPointF(x + dx, y))
        elif self.blend > 0:
            p.setOpacity(self.blend)
            p.drawImage(r, self.overlay)
            p.setOpacity(1)

    def _paint_loupe(self, p):
        """Magnified pixels around the pointer, for placing points exactly."""
        radius, mag = 62, max(6.0, self.zoom * 3)
        m = self._mouse
        c = QPointF(m.x() + 92 if m.x() < self.width() - 165 else m.x() - 92,
                    m.y() - 92 if m.y() > 165 else m.y() + 92)
        spot = self.to_image(m)
        clip = QPainterPath()
        clip.addEllipse(c, radius, radius)
        p.save()
        p.setClipPath(clip)
        p.fillPath(clip, QColor(STAGE))
        n = math.ceil(radius / mag) + 1
        src = QRect(math.floor(spot.x()) - n, math.floor(spot.y()) - n, 2 * n + 1, 2 * n + 1)
        src = src.intersected(self.image.rect())
        dst = QRectF((src.x() - spot.x()) * mag + c.x(), (src.y() - spot.y()) * mag + c.y(),
                     src.width() * mag, src.height() * mag)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.drawImage(dst, self.image, QRectF(src))
        p.setPen(QPen(QColor(GOLD), 1.4))
        for a, b in ((-radius, -5), (5, radius)):
            p.drawLine(QPointF(c.x() + a, c.y()), QPointF(c.x() + b, c.y()))
            p.drawLine(QPointF(c.x(), c.y() + a), QPointF(c.x(), c.y() + b))
        p.restore()
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(GOLD), 2.5))
        p.drawEllipse(c, radius, radius)

    def render_annotated(self):
        """The whole image with everything drawn on it, at 1600 px or more."""
        k = max(1.0, 1600 / max(self.image.width(), self.image.height()))
        out = QImage(round(self.image.width() * k), round(self.image.height() * k),
                     QImage.Format_RGB888)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        full = QRectF(0, 0, out.width(), out.height())
        p.drawImage(full, self.image)
        if self.overlay is not None and self.wipe is not None:
            x = out.width() * self.wipe
            p.save()
            p.setClipRect(QRectF(0, 0, x, out.height()))
            p.drawImage(full, self.overlay)
            p.restore()
            p.fillRect(QRectF(x - 2, 0, 4, out.height()), QColor(GOLD))
        elif self.overlay is not None and self.blend > 0:
            p.setOpacity(self.blend)
            p.drawImage(full, self.overlay)
            p.setOpacity(1)
        sh.paint(p, self.shapes, self.scale, lambda q: q * k, None, 1.7)
        if self.show_scale_bar:
            sh.paint_scale_bar(p, self.scale, k, 30, out.height() - 26, 1.7)
        p.end()
        return out
