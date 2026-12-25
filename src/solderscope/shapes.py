"""Measurements and notes drawn on the image, in image pixels."""

import json
import math
from dataclasses import dataclass, field

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainterPath, QPen, QPolygonF

POINTS = {"distance": 2, "angle": 3, "diameter": 2, "box": 2, "arrow": 2, "text": 1,
          "calibrate": 2}
MEASURES = ("distance", "angle", "diameter", "box")
NAMES = {"distance": "Distance", "angle": "Angle", "diameter": "Diameter", "box": "Box",
         "arrow": "Arrow", "text": "Note"}
UNITS = {"mm": (1.0, 3), "µm": (1000.0, 0), "mil": (1 / 0.0254, 1)}


@dataclass
class Shape:
    kind: str
    pts: list = field(default_factory=list)     # [x, y] pairs
    text: str = ""

    def copy(self):
        return Shape(self.kind, [list(p) for p in self.pts], self.text)


def dump(shapes, fov_mm):
    return json.dumps({"version": 1, "fov_mm": fov_mm,
                       "shapes": [vars(s) for s in shapes]})


def load(text):
    """Returns (shapes, fov_mm). Raises ValueError on anything malformed."""
    try:
        data = json.loads(text)
        shapes = []
        for d in data["shapes"]:
            pts = [[float(x), float(y)] for x, y in d["pts"]]
            if (d["kind"] not in NAMES or len(pts) != POINTS[d["kind"]]
                    or not all(math.isfinite(v) for p in pts for v in p)):
                raise ValueError("bad shape")
            shapes.append(Shape(d["kind"], pts, str(d.get("text", ""))))
        fov = data.get("fov_mm")
        fov = float(fov) if fov else None
        if fov is not None and not (math.isfinite(fov) and fov > 0):
            fov = None
        return shapes, fov
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        raise ValueError(str(e)) from e


class Scale:
    """Converts pixels to a unit. mm_per_px is None before calibration."""

    def __init__(self, mm_per_px=None, unit="mm"):
        self.mm_per_px, self.unit = mm_per_px, unit

    def number(self, px, squared=False):
        if self.mm_per_px is None:
            return f"{px:.0f}" if squared else f"{px:.1f}"
        factor, digits = UNITS[self.unit]
        f = self.mm_per_px * factor
        if squared:
            digits = {"mm": 3, "µm": 0, "mil": 0}[self.unit]
        return f"{px * (f * f if squared else f):.{digits}f}"

    @property
    def suffix(self):
        return "px" if self.mm_per_px is None else self.unit

    def length(self, px):
        return f"{self.number(px)} {self.suffix}"


def length(shape):
    (x0, y0), (x1, y1) = shape.pts[:2]
    return math.hypot(x1 - x0, y1 - y0)


def angle(shape):
    a, v, b = shape.pts
    t = math.degrees(math.atan2(a[1] - v[1], a[0] - v[0]) - math.atan2(b[1] - v[1], b[0] - v[0]))
    t = abs(t) % 360
    return 360 - t if t > 180 else t


def value(shape, scale):
    if shape.kind == "distance":
        return scale.length(length(shape))
    if shape.kind == "diameter":
        return "Ø " + scale.length(length(shape))
    if shape.kind == "angle":
        return f"{angle(shape):.1f}°"
    if shape.kind == "box":
        (x0, y0), (x1, y1) = shape.pts
        return f"{scale.number(abs(x1 - x0))} × {scale.length(abs(y1 - y0))}"
    return shape.text


# ------------------------------------------------------------------ drawing

GOLD, INK, WHITE = QColor("#ffd257"), QColor("#10202f"), QColor("#ffffff")


def paint(p, shapes, scale, to_view, selected=None, ui=1.0):
    """Draw shapes. to_view maps image points to painter points; ui scales
    line widths and text so an export looks like the screen."""
    for s in shapes:
        paint_one(p, s, scale, to_view, s is selected, ui)


def _stroke(p, path, color, ui, width=1.8):
    p.setBrush(Qt.NoBrush)
    dark = QColor(INK)
    dark.setAlpha(170)
    p.setPen(QPen(dark, (width + 2.4) * ui, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(color, width * ui, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.drawPath(path)


def paint_one(p, s, scale, to_view, selected=False, ui=1.0, handles=True):
    v = [to_view(QPointF(*pt)) for pt in s.pts]
    color = WHITE if selected else GOLD
    path = QPainterPath()
    label, at = value(s, scale), v[0]
    fill = None

    if s.kind in ("distance", "calibrate") and len(v) == 2:
        path.moveTo(v[0])
        path.lineTo(v[1])
        line = QLineF(v[0], v[1])
        if line.length() > 0:
            n = line.normalVector().unitVector()
            d = QPointF(n.dx(), n.dy()) * 6 * ui
            for q in v:
                path.moveTo(q - d)
                path.lineTo(q + d)
            at = line.center() + d * 3.1 * (1 if d.y() < 0 or (d.y() == 0 and d.x() > 0) else -1)
        else:
            at = v[0]
    elif s.kind == "diameter" and len(v) == 2:
        line = QLineF(v[0], v[1])
        path.addEllipse(line.center(), line.length() / 2, line.length() / 2)
        path.moveTo(v[0])
        path.lineTo(v[1])
        at = line.center() - QPointF(0, line.length() / 2 + 16 * ui)
    elif s.kind == "box" and len(v) == 2:
        r = QRectF(v[0], v[1]).normalized()
        path.addRect(r)
        at = QPointF(r.center().x(), r.top() - 16 * ui)
    elif s.kind == "angle":
        path.moveTo(v[0])
        for q in v[1:]:
            path.lineTo(q)
        if len(v) == 3:
            a, b = QLineF(v[1], v[0]), QLineF(v[1], v[2])
            r = min(26 * ui, a.length() / 2, b.length() / 2)
            sweep = b.angle() - a.angle()
            sweep = (sweep + 180) % 360 - 180
            box = QRectF(v[1].x() - r, v[1].y() - r, 2 * r, 2 * r)
            path.arcMoveTo(box, a.angle())
            path.arcTo(box, a.angle(), sweep)
            mid = math.radians(a.angle() + sweep / 2)
            at = v[1] + QPointF(math.cos(mid), -math.sin(mid)) * (r + 26 * ui)
        else:
            label = ""
    elif s.kind == "arrow" and len(v) == 2:
        # drawn from the text (first point) to the target (second point)
        line = QLineF(v[1], v[0])
        path.moveTo(v[0])
        path.lineTo(v[1])
        if line.length() > 1:
            head = [v[1]]
            for turn in (24, -24):
                e = QLineF(line)
                e.setAngle(line.angle() + turn)
                e.setLength(13 * ui)
                head.append(e.p2())
            fill = QPolygonF(head)
        u = line.unitVector() if line.length() else line
        at = v[0] + QPointF(u.dx(), u.dy()) * 12 * ui

    if not path.isEmpty():
        _stroke(p, path, color, ui)
    if fill is not None:
        p.setPen(QPen(INK, ui))
        p.setBrush(color)
        p.drawPolygon(fill)
    if s.kind == "calibrate":
        label = ""
    if label:
        paint_label(p, label, at, ui, selected)
    if selected and handles:
        p.setPen(QPen(INK, 1.4 * ui))
        p.setBrush(WHITE)
        for q in v:
            p.drawRect(QRectF(q.x() - 4 * ui, q.y() - 4 * ui, 8 * ui, 8 * ui))


def label_rect(text, at, ui):
    font = QFont("B612")
    font.setPixelSize(max(1, round(13 * ui)))
    fm = QFontMetricsF(font)
    lines = text.split("\n")
    w = max(fm.horizontalAdvance(t) for t in lines) + 12 * ui
    h = fm.height() * len(lines) + 5 * ui
    return font, QRectF(at.x() - w / 2, at.y() - h / 2, w, h)


def paint_label(p, text, at, ui=1.0, selected=False):
    font, r = label_rect(text, at, ui)
    back = QColor(INK)
    back.setAlpha(225)
    p.setPen(QPen(WHITE, 1.2 * ui) if selected else Qt.NoPen)
    p.setBrush(back)
    p.drawRoundedRect(r, 3 * ui, 3 * ui)
    p.setFont(font)
    p.setPen(WHITE)
    p.drawText(r, Qt.AlignCenter, text)


def paint_scale_bar(p, scale, px_to_view, left, bottom, ui=1.0, target=130):
    """A bar of a round length, about `target` screen pixels long."""
    if scale.mm_per_px is None or px_to_view <= 0:
        return
    factor = UNITS[scale.unit][0]
    per_unit = px_to_view / (scale.mm_per_px * factor)      # view px per unit
    want = target * ui / per_unit
    base = 10 ** math.floor(math.log10(want))
    n = max((m for m in (1, 2, 5, 10) if m * base <= want * 1.0001), default=1) * base
    w = n * per_unit
    path = QPainterPath()
    path.moveTo(left, bottom - 7 * ui)
    path.lineTo(left, bottom)
    path.lineTo(left + w, bottom)
    path.lineTo(left + w, bottom - 7 * ui)
    _stroke(p, path, WHITE, ui, 2.2)
    paint_label(p, f"{n:g} {scale.unit}", QPointF(left + w / 2, bottom - 18 * ui), ui)


def hit(shapes, pos, scale, to_view, reach=8):
    """Topmost (shape, handle index or None) at a view position, or None."""
    def near(a, b):
        return math.hypot(a.x() - b.x(), a.y() - b.y()) <= reach

    def on_line(a, b):
        ab, ap = b - a, pos - a
        n = ab.x() ** 2 + ab.y() ** 2
        t = 0 if n == 0 else max(0, min(1, (ap.x() * ab.x() + ap.y() * ab.y()) / n))
        return near(a + ab * t, pos)

    for s in reversed(shapes):
        v = [to_view(QPointF(*pt)) for pt in s.pts]
        for i, q in enumerate(v):
            if s.kind != "text" and near(q, pos):
                return s, i
        if s.kind == "text":
            if label_rect(s.text, v[0], 1.0)[1].contains(pos):
                return s, None
        elif s.kind == "box":
            r = QRectF(v[0], v[1]).normalized()
            if (r.adjusted(-reach, -reach, reach, reach).contains(pos)
                    and not r.adjusted(reach, reach, -reach, -reach).contains(pos)):
                return s, None
        elif any(on_line(a, b) for a, b in zip(v, v[1:], strict=False)):
            return s, None
        elif s.kind == "diameter":
            c, r = (v[0] + v[1]) / 2, QLineF(v[0], v[1]).length() / 2
            if abs(QLineF(c, pos).length() - r) <= reach:
                return s, None
    return None
