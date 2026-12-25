"""The main window."""

import json
import re
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QEvent,
    QFile,
    QPointF,
    QRectF,
    QSettings,
    QSize,
    QStandardPaths,
    Qt,
    QThread,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QImage,
    QImageReader,
    QKeySequence,
    QPainter,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QTabWidget,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import __version__, access, theme, vision
from . import shapes as sh
from .recorder import AviRecorder
from .source import DEMO_MM_PER_PX, demo_board, encode_jpeg
from .viewer import Viewer

META = "Solderscope"        # PNG text key that holds measurements and scale
TOOLS = [("select", "Select and move", "V"), ("distance", "Distance", "D"),
         ("diameter", "Diameter", "O"), ("box", "Box, width × height", "B"),
         ("angle", "Angle", "A"), ("arrow", "Arrow with a note", "W"), ("text", "Note", "T"),
         ("calibrate", "Calibrate the scale", "K")]
HINTS = {
    "select": "Drag to move things. Scroll to zoom.",
    "distance": "Drag between two points, or click twice. Hold Shift for straight lines.",
    "diameter": "Drag from one edge of the hole to the other.",
    "box": "Drag from corner to corner.",
    "angle": "Click the first leg, the corner, then the second leg.",
    "arrow": "Start where the note goes and drag to what it points at.",
    "text": "Click where the note goes.",
    "calibrate": "Draw a line over something you know the size of.",
}
KNOWN_SIZES = [("0402, length", 1.0), ("0603, length", 1.6), ("0805, length", 2.0),
               ("1206, length", 3.2), ("SOIC, pin pitch", 1.27), ("Pin header, pitch", 2.54)]


def heading(text):
    lab = QLabel(text)
    lab.setObjectName("heading")
    return lab


def hint(text=""):
    lab = QLabel(text)
    lab.setObjectName("hint")
    lab.setWordWrap(True)
    return lab


def button(text, slot, tip="", checkable=False, name=""):
    b = QPushButton(text)
    b.setCheckable(checkable)
    if name:
        b.setObjectName(name)
    if tip:
        b.setToolTip(tip)
    (b.toggled if checkable else b.clicked).connect(slot)
    return b


def row(*widgets):
    lay = QHBoxLayout()
    lay.setSpacing(6)
    for w in widgets:
        lay.addStretch() if w is None else lay.addWidget(w)
    return lay


class FocusGauge(QWidget):
    """Sharpness now, against the best seen since the last reset."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(46)
        self.setAccessibleName("Focus gauge")
        self.reset()

    def reset(self):
        self.recent, self.best, self.now = [], 0.0, 0.0
        self.passed = False
        self.update()

    def add(self, v):
        self.recent = (self.recent + [v])[-5:]
        self.now = sorted(self.recent)[len(self.recent) // 2]
        self.best = max(self.best, self.now)
        self.update()

    @property
    def share(self):
        return self.now / self.best if self.best > 0 else 0.0

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, base = self.width() - 12, 30
        p.fillRect(QRectF(5, 12, w + 2, 18), QColor(theme.DEEP))
        # Sharpness falls off quickly; the square root spreads the useful end out.
        x = 6 + w * min(1, self.share) ** .5
        color = QColor(theme.GOLD if self.share >= .92 else theme.DIM)
        p.fillRect(QRectF(6, 13, x - 6, 16), color)
        p.setPen(QPen(QColor(theme.SILK), 1))
        for i in range(21):
            tx = 6 + w * i / 20
            p.drawLine(QPointF(tx, base + 2), QPointF(tx, base + (10 if i % 5 == 0 else 6)))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.SILK))
        p.drawPolygon(QPolygonF([QPointF(6 + w, 11), QPointF(w, 2), QPointF(12 + w, 2)]))


class Thumbs(QThread):
    """Loads thumbnails without stalling the live image."""
    ready = Signal(str, QImage)

    def __init__(self, paths):
        super().__init__()
        self.paths = paths

    def run(self):
        for path in self.paths:
            if self.isInterruptionRequested():
                return
            r = QImageReader(str(path))
            if r.size().isValid():
                r.setScaledSize(r.size().scaled(208, 128, Qt.KeepAspectRatio))
            self.ready.emit(str(path), r.read())


class CalibrateDialog(QDialog):
    def __init__(self, parent, unit):
        super().__init__(parent)
        self.setWindowTitle("Calibrate the scale")
        self.length = QDoubleSpinBox()
        self.length.setRange(0.0001, 100000)
        self.length.setDecimals(4)
        self.length.setValue(1 * sh.UNITS[unit][0])
        self.unit = QComboBox()
        self.unit.addItems(list(sh.UNITS))
        self.unit.setCurrentText(unit)
        self.name = QLineEdit("Scale " + datetime.now().strftime("%d %b %H.%M"))
        known = QGridLayout()
        known.setSpacing(6)
        for i, (label, mm) in enumerate(KNOWN_SIZES):
            b = QPushButton(f"{label}  {mm:g} mm")
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=0, mm=mm: self.use(mm))
            known.addWidget(b, i // 2, i % 2)
        form = QFormLayout()
        form.addRow("The line is", row(self.length, self.unit))
        form.addRow("Save as", self.name)
        box = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        box.button(QDialogButtonBox.Save).setText("Save scale")
        box.button(QDialogButtonBox.Save).setObjectName("primary")
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        lay.addLayout(form)
        lay.addWidget(hint("Or pick what you drew the line over. Parts vary a few percent, "
                           "so a steel ruler gives the best result."))
        lay.addLayout(known)
        lay.addWidget(hint("The scale only holds while the distance and the focus ring stay "
                           "where they are. Calibrate again after changing either."))
        lay.addWidget(box)
        self.length.selectAll()

    def use(self, mm):
        self.unit.setCurrentText("mm")
        self.length.setValue(mm)

    @property
    def mm(self):
        return self.length.value() / sh.UNITS[self.unit.currentText()][0]


class Window(QMainWindow):
    def __init__(self, source, folder=None):
        super().__init__()
        self.setWindowTitle("Solderscope")
        self.settings = QSettings()
        self.source = source
        self.demo = type(source).__name__ == "DemoSource"
        if folder:
            self.folder = Path(folder)
        else:
            pics = QStandardPaths.writableLocation(QStandardPaths.PicturesLocation)
            self.folder = Path(self.settings.value("folder") or Path(pics) / "Solderscope")
        self.live = True
        self.path = None                # the still being shown
        self.owned = False              # may changes be saved into that file?
        self.dirty = False
        self.frozen = False
        self.raw = None                 # newest camera image, untouched
        self.base = None                # after rotate and flip, as an array
        self.shown = None               # after image adjustments, as an array
        self.jpeg = None
        self.rotation = 0
        self.flip_h = self.flip_v = False
        self.reference = None
        self.shift = (0, 0)
        self.recorder = None
        self.record_note = ""
        self.saved_live = None
        self.fps_times = []
        self.state = ("starting", "")
        self.thumbs = None
        self.fov = None                 # millimetres along the long side of the image

        self.view = Viewer()
        self._build()
        self._actions()
        self.view.changed.connect(self._shapes_changed)
        self.view.tool_changed.connect(self._tool_changed)
        self.view.calibrated.connect(self._calibrated)
        self.view.zoom_changed.connect(lambda z: self.zoom_label.setText(f"{z * 100:.0f} %"))
        source.frame.connect(self._frame)
        source.state.connect(self._state)
        source.button.connect(self.capture)
        self.blink_timer = QTimer(self, interval=450, timeout=self._blink)
        self.toast_timer = QTimer(self, singleShot=True, timeout=self.toast.hide)
        self._reset_focus()
        self._load_scales()
        self.load_strip()
        self.resize(1280, 820)
        if self.settings.value("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        self._tool_changed("select")
        self._shapes_changed()
        self._update_card()
        self.view.setFocus()
        self._set_reference(None)
        if self.demo:
            self._set_reference(vision.to_array(demo_board(False).copy(40, 40, 640, 480)))
            self._set_fov(DEMO_MM_PER_PX * 640)

    # ---------------------------------------------------------------- layout

    def _build(self):
        root = QWidget()
        grid = QGridLayout(root)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(0)
        self.setCentralWidget(root)

        # top bar
        self.top = QWidget(objectName="top")
        name = QLabel("Solderscope")
        name.setObjectName("name")
        self.status = QLabel()
        self.status.setObjectName("dim")
        self.zoom_label = QLabel("100 %")
        self.zoom_label.setMinimumWidth(52)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.live_button = button("Back to live", self.go_live, "Esc", name="primary")
        self.freeze_button = button("Freeze", self._freeze, "Hold the picture still (Space)", True)
        self.record_button = button("Record", self._record, "Record video (R)", True, "record")
        self.capture_button = button("Capture", self.capture,
                                     "Save this picture (S, or the button on the microscope)",
                                     name="primary")
        lay = QHBoxLayout(self.top)
        lay.setContentsMargins(14, 8, 12, 8)
        lay.setSpacing(6)
        for w in (name, self.status):
            lay.addWidget(w)
            lay.addSpacing(8)
        lay.addStretch()
        for w in (button("−", lambda: self.view.set_zoom(self.view.zoom / 1.25), "Zoom out (-)"),
                  self.zoom_label,
                  button("+", lambda: self.view.set_zoom(self.view.zoom * 1.25), "Zoom in (+)"),
                  button("Fit", self.view.fit_view, "Show the whole picture (0)")):
            lay.addWidget(w)
        lay.addSpacing(14)
        for w in (self.live_button, self.freeze_button, self.record_button, self.capture_button):
            lay.addWidget(w)
        grid.addWidget(self.top, 0, 0, 1, 3)

        # tool rail
        self.rail = QWidget(objectName="rail")
        self.tool_buttons = {}
        group = QButtonGroup(self)
        lay = QVBoxLayout(self.rail)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(5)
        for tool, label, key in TOOLS:
            if tool in ("arrow", "calibrate"):
                lay.addSpacing(12)
            b = QToolButton(objectName="tool", checkable=True)
            b.setIcon(theme.tool_icon(tool))
            b.setIconSize(QSize(22, 22))
            b.setFixedSize(42, 38)
            b.setToolTip(f"{label} ({key})")
            b.setAccessibleName(label)
            b.clicked.connect(lambda _=0, t=tool: self.view.set_tool(t))
            group.addButton(b)
            self.tool_buttons[tool] = b
            lay.addWidget(b)
        lay.addStretch()
        grid.addWidget(self.rail, 1, 0)

        # stage, with a card for problems and a line for messages
        stage = QWidget()
        lay = QVBoxLayout(stage)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.view)
        grid.addWidget(stage, 1, 1)
        self.card = QWidget(self.view, objectName="card")
        self.card.setFixedWidth(430)
        lay = QVBoxLayout(self.card)
        lay.setContentsMargins(24, 22, 24, 22)
        lay.setSpacing(12)
        self.card_title = heading("")
        self.card_text = QLabel(wordWrap=True)
        self.card_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.card_main = button("", self._card_action, name="primary")
        self.card_demo = button("Try the demo board", self._relaunch_demo)
        for w in (self.card_title, self.card_text):
            lay.addWidget(w)
        lay.addLayout(row(self.card_main, self.card_demo, None))
        self.toast = QLabel(self.view, objectName="toast", wordWrap=False)
        self.toast.hide()
        self.view.installEventFilter(self)

        # side panel
        self.panel = QWidget(objectName="panel")
        self.panel.setFixedWidth(318)
        lay = QVBoxLayout(self.panel)
        lay.setContentsMargins(14, 12, 14, 0)
        lay.setSpacing(6)
        self.focus_text = QLabel()
        self.gauge = FocusGauge()
        lay.addLayout(row(heading("Focus"), None,
                          button("Reset", self._reset_focus,
                                 "Forget the best sharpness, after moving to a new spot (F)")))
        lay.addWidget(self.gauge)
        lay.addWidget(self.focus_text)
        if self.demo:
            ring = self._slider(-60, 60, 0, lambda v: setattr(self.source, "focus", v))
            ring.setAccessibleName("Focus ring")
            self.ring = ring
            lay.addWidget(hint("Demo: this slider stands in for the focus ring"))
            lay.addWidget(ring)
        lay.addSpacing(6)
        tabs = QTabWidget()
        for title, page in (("Measure", self._measure_page()), ("Compare", self._compare_page()),
                            ("Picture", self._picture_page())):
            area = QScrollArea(widgetResizable=True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            page.setObjectName("page")
            area.setWidget(page)
            area.viewport().setAutoFillBackground(False)
            tabs.addTab(area, title)
        self.tabs = tabs
        lay.addWidget(tabs, 1)
        grid.addWidget(self.panel, 1, 2)

        # captures
        self.strip = QListWidget(objectName="strip")
        self.strip.setFlow(QListWidget.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setIconSize(QSize(104, 64))
        self.strip.setFixedHeight(92)
        self.strip.setSpacing(3)
        self.strip.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.strip.setContextMenuPolicy(Qt.CustomContextMenu)
        self.strip.customContextMenuRequested.connect(self._strip_menu)
        self.strip.itemClicked.connect(self._strip_open)
        self.strip.itemActivated.connect(self._strip_open)
        self.strip.setAccessibleName("Captures")
        self.strip_empty = QLabel("Your captures show up here. Press S to take the first one.",
                                  self.strip, objectName="dim")
        self.strip_empty.move(18, 34)
        grid.addWidget(self.strip, 2, 0, 1, 3)
        grid.setColumnStretch(1, 1)
        grid.setRowStretch(1, 1)

    def _slider(self, low, high, value, slot):
        s = QSlider(Qt.Horizontal, minimum=low, maximum=high, value=value)
        s.valueChanged.connect(slot)
        return s

    def _page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 12, 4, 12)
        lay.setSpacing(9)
        return page, lay

    def _measure_page(self):
        page, lay = self._page()
        self.tool_hint = hint()
        self.scale_box = QComboBox()
        self.scale_box.setAccessibleName("Scale")
        self.scale_box.activated.connect(self._scale_picked)
        self.unit_box = QComboBox()
        self.unit_box.addItems(list(sh.UNITS))
        self.unit_box.setAccessibleName("Unit")
        unit = self.settings.value("unit", "mm")
        self.unit_box.setCurrentText(unit if unit in sh.UNITS else "mm")
        self.view.scale.unit = self.unit_box.currentText()
        self.unit_box.currentTextChanged.connect(self._unit_changed)
        self.forget_button = button("Delete", self._forget_scale, "Delete the chosen scale")
        self.table = QTreeWidget(columnCount=2, rootIsDecorated=False)
        self.table.setHeaderLabels(["Item", "Size"])
        self.table.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(150)
        self.table.itemSelectionChanged.connect(self._table_picked)
        lay.addWidget(self.tool_hint)
        lay.addWidget(self.table, 1)
        self.clear_button = button("Clear all", self.view.clear_shapes)
        self.copy_button = button("Copy sizes", self._copy_table,
                                  "Copy the list, ready to paste in a spreadsheet")
        lay.addLayout(row(self.copy_button, self.clear_button, None))
        lay.addSpacing(6)
        lay.addWidget(heading("Scale"))
        lay.addLayout(row(self.scale_box, self.unit_box))
        self.scale_box.setSizePolicy(self.scale_box.sizePolicy().Policy.Ignored,
                                     self.scale_box.sizePolicy().Policy.Fixed)
        self.unit_box.setFixedWidth(68)
        lay.addLayout(row(button("Calibrate", lambda: self.view.set_tool("calibrate"),
                                 "Draw a line over something you know the size of (K)"),
                          self.forget_button, None))
        self.scale_hint = hint()
        lay.addWidget(self.scale_hint)
        return page

    def _compare_page(self):
        page, lay = self._page()
        self.ref_label = QLabel(alignment=Qt.AlignCenter)
        self.ref_label.setFixedHeight(154)
        self.ref_label.setWordWrap(True)
        self.ref_label.setStyleSheet(f"background: {theme.DEEP}; color: {theme.DIM}; "
                                     f"border: 1px solid {theme.TRACE}; border-radius: 3px;")
        lay.addWidget(hint("Hold a board up against a known good one."))
        lay.addWidget(self.ref_label)
        self.ref_clear = button("Remove", lambda: self._set_reference(None))
        lay.addLayout(row(button("Use this picture", self._reference_from_view,
                                 "Make the picture on screen the reference"),
                          button("Open…", self._reference_from_file), self.ref_clear, None))
        lay.addSpacing(6)
        self.mode_group = QButtonGroup(self)
        self.modes = {}
        grid = QGridLayout()
        grid.setSpacing(6)
        for i, (mode, tip) in enumerate((
                ("Off", "Only the live picture"), ("Wipe", "Drag the line across the picture"),
                ("Blend", "Both pictures on top of each other"),
                ("Difference", "What changed is red"), ("Blink", "Flip between the two"))):
            b = QPushButton(mode, checkable=True, toolTip=tip)
            b.clicked.connect(lambda _=0, m=mode: self._set_mode(m))
            self.mode_group.addButton(b)
            self.modes[mode] = b
            grid.addWidget(b, i // 3, i % 3)
        self.modes["Off"].setChecked(True)
        self.mode = "Off"
        lay.addLayout(grid)
        self.amount_label = QLabel("Amount")
        self.amount = self._slider(5, 100, 50, lambda _: self._render())
        lay.addWidget(self.amount_label)
        lay.addWidget(self.amount)
        lay.addSpacing(6)
        self.align_button = button("Line up", self._align,
                                   "Move the reference so it lies on the live picture")
        self.shift_label = hint()
        nudges = [button(t, lambda _=0, d=d: self._nudge(*d), "Move the reference one pixel")
                  for t, d in (("←", (-1, 0)), ("→", (1, 0)), ("↑", (0, -1)), ("↓", (0, 1)))]
        for b in nudges:
            b.setFixedWidth(34)
            b.setAutoRepeat(True)
            b.setStyleSheet("padding: 6px 0;")
        self.nudges = nudges
        lay.addLayout(row(self.align_button, None, *nudges))
        lay.addWidget(self.shift_label)
        lay.addStretch()
        return page

    def _picture_page(self):
        page, lay = self._page()
        self.sliders = {}
        for key, label in (("brightness", "Brightness"), ("contrast", "Contrast"),
                           ("saturation", "Colour")):
            s = self._slider(-100, 100, 0, lambda _: self._render())
            s.setAccessibleName(label)
            self.sliders[key] = s
            lay.addWidget(QLabel(label))
            lay.addWidget(s)
        lay.addLayout(row(button("Reset picture", self._reset_picture), None))
        self.peak_box = QCheckBox("Mark what is in focus")
        self.peak_box.setToolTip("Paints sharp edges pink. Never saved in captures. (P)")
        self.peak_box.toggled.connect(lambda _: self._render())
        self.bar_box = QCheckBox("Show scale bar", checked=True)
        self.bar_box.toggled.connect(self._bar_toggled)
        lay.addSpacing(4)
        lay.addWidget(self.peak_box)
        lay.addWidget(self.bar_box)
        lay.addSpacing(6)
        lay.addWidget(heading("Turn"))
        self.turns = [button("Rotate", self.rotate, "A quarter turn clockwise (])"),
                      button("Mirror", lambda: self.flip("h"), "Left to right"),
                      button("Upside down", lambda: self.flip("v"), "Top to bottom")]
        lay.addLayout(row(*self.turns, None))
        lay.addSpacing(6)
        lay.addWidget(heading("Files"))
        self.folder_label = hint()
        lay.addWidget(self.folder_label)
        lay.addLayout(row(button("Show folder", self._open_folder),
                          button("Change…", self._change_folder), None))
        if not self.demo:
            self.hd_box = QCheckBox("Ask the microscope for 1280 × 720")
            self.hd_box.setToolTip("Works on some models. The others stay at 640 × 480.")
            self.hd_box.setChecked(self.source.hd)
            self.hd_box.toggled.connect(self._hd_toggled)
            lay.addSpacing(6)
            lay.addWidget(self.hd_box)
        lay.addStretch()
        lay.addWidget(hint(f"Version {__version__}"))
        return page

    def _actions(self):
        def add(slot, *keys):
            a = QAction(self)
            a.setShortcuts([QKeySequence(k) for k in keys])
            a.triggered.connect(lambda _=False: slot())
            self.addAction(a)

        for tool, _, key in TOOLS:
            add(lambda t=tool: self.view.set_tool(t), key)
        add(self.capture, "S")
        add(self.record_button.toggle, "R")
        add(self.freeze_button.toggle, "Space")
        add(self._reset_focus, "F")
        add(self.peak_box.toggle, "P")
        add(self.rotate, "]")
        add(self.view.fit_view, "0")
        add(lambda: self.view.set_zoom(1.0), "1")
        add(lambda: self.view.set_zoom(self.view.zoom * 1.25), "+", "=")
        add(lambda: self.view.set_zoom(self.view.zoom / 1.25), "-")
        add(self.view.undo, "Ctrl+Z")
        add(self.view.redo, "Ctrl+Shift+Z", "Ctrl+Y")
        add(self.view.delete_selected, "Delete", "Backspace")
        add(self.copy_image, "Ctrl+C")
        add(self.export, "Ctrl+E")
        add(self.open_file, "Ctrl+O")
        add(self.fullscreen, "F11")
        add(self.show_keys, "F1", "?")
        add(self.escape, "Escape")
        add(self.close, "Ctrl+Q")

    def eventFilter(self, obj, e):
        if obj is self.view and e.type() == QEvent.Resize:
            self._place()
        return False

    def _place(self):
        self.card.setFixedHeight(self.card.layout().totalHeightForWidth(self.card.width()))
        self.card.move((self.view.width() - self.card.width()) // 2,
                       (self.view.height() - self.card.height()) // 2)
        self.toast.adjustSize()
        self.toast.move((self.view.width() - self.toast.width()) // 2,
                        self.view.height() - self.toast.height() - 18)

    def say(self, text, seconds=4):
        self.toast.setText(text)
        self.toast.show()
        self.toast.raise_()
        self._place()
        self.toast_timer.start(int(seconds * 1000))

    # ------------------------------------------------------------ connection

    def _state(self, name, detail):
        self.state = (name, detail)
        if name in ("missing", "lost", "stalled", "error", "no_access", "busy"):
            if self.recorder:
                self.record_button.setChecked(False)
            self.fps_times = []
            self.raw = None
            if self.live and not self.frozen:       # a frozen picture stays usable
                self.base = self.shown = self.view.image = None
                self._reset_focus()
        self._update_card()

    def _update_card(self):
        name, detail = self.state
        cards = {
            "missing": ("Plug in the microscope",
                        "It shows up here by itself. If it does not, try another cable or port. "
                        "Some USB-C microscopes get no power from a C-to-C cable and need a "
                        "USB-A port with an adapter.", ""),
            "starting": ("Starting the microscope", "This takes a few seconds.", ""),
            "no_access": ("Allow access to the microscope",
                          "Linux keeps new USB devices private until you allow them. This adds "
                          "one small rule, and you only do it once. You will be asked for your "
                          "password.", "Allow access"),
            "busy": ("Another program has the microscope",
                     "Close the other program. The picture then appears here by itself.", ""),
            "stalled": ("The microscope sends no picture",
                        "Unplug it, wait two seconds, and plug it in again.\n\n"
                        f"Details: {detail}", "Try again"),
            "lost": ("Lost the microscope", "Check the cable. It reconnects by itself.", ""),
            "error": ("The microscope did not start", detail, "Try again"),
        }
        card = cards.get(name) if self.live and self.base is None else None
        if card:
            self.card_title.setText(card[0])
            text, action = card[1], card[2]
            if name == "no_access" and not access.can_ask():
                text = ("Linux keeps new USB devices private until you allow them. Copy the "
                        "command, run it in a terminal, and come back here.")
                action = "Copy command"
            self.card_text.setText(text)
            self.card_main.setText(action)
            self.card_main.setVisible(bool(action))
            self.card_demo.setVisible(name in ("missing", "error"))
            self.view.update()
        self.card.setVisible(bool(card))
        self._place()
        self._update_status()

    def _card_action(self):
        if self.state[0] != "no_access":
            self.source.retry()
        elif access.can_ask():
            self.card_main.setEnabled(False)
            self.card_main.setText("Waiting for your password")
            QTimer.singleShot(50, self._grant)
        else:
            QGuiApplication.clipboard().setText("sudo sh -c '" + access.script().replace(
                "'", "'\\''") + "'")
            self.say("Command copied")

    def _grant(self):
        class Job(QThread):
            result = None

            def run(self):
                self.result = access.grant()

        def done():
            self.card_main.setEnabled(True)
            self.card_main.setText("Allow access")
            if job.result:
                self.say(job.result, 8)
            else:
                self.say("Access allowed")
                self.source.retry()

        job = self._job = Job(self)
        job.finished.connect(done)
        job.start()

    def _relaunch_demo(self):
        """Swap the USB source for the demo in a fresh window."""
        from .app import open_window
        self.source.stop()
        QGuiApplication.instance().main_window = open_window(demo=True)
        self.close()

    def _update_status(self):
        if not self.live:
            self.status.setText(self.path.name if self.path else "")
        elif self.state[0] in ("live", "demo"):
            t = self.fps_times
            fps = (len(t) - 1) / (t[-1] - t[0]) if len(t) > 5 and t[-1] > t[0] else 0
            size = f"{self.raw.width()} × {self.raw.height()}" if self.raw else ""
            text = "Demo board" if self.demo else "Live"
            if self.frozen:
                text += ", frozen"
            self.status.setText(f"{text}  {size}" + (f"  {fps:.0f} fps" if fps else ""))
        else:
            self.status.setText("Not connected")
        if self.recorder:
            s = int(self.recorder.seconds)
            self.record_button.setText(f"Stop  {s // 60}:{s % 60:02d}")
        else:
            self.record_button.setText("Record")
        self.live_button.setVisible(not self.live)
        for b in (self.freeze_button, self.record_button, self.capture_button):
            b.setVisible(self.live)
            b.setEnabled(self.base is not None)

    # ---------------------------------------------------------------- frames

    def _frame(self, jpeg, img):
        self.source.frame_done()
        self.fps_times = (self.fps_times + [time.monotonic()])[-30:]
        if self.raw is not None and img.size() != self.raw.size():
            self.record_button.setChecked(False)
            self.gauge.reset()
        self.raw, self.jpeg = img, jpeg
        if self.live and not self.frozen:
            self.base = self._turn(vision.to_array(img))
            self._measure_focus()
            self._render()
        if self.recorder:
            self._record_frame()
        self._update_status()

    def _turn(self, arr):
        arr = vision.np.rot90(arr, -self.rotation)
        if self.flip_h:
            arr = arr[:, ::-1]
        if self.flip_v:
            arr = arr[::-1]
        return vision.np.ascontiguousarray(arr)

    def _measure_focus(self):
        g = self.gauge
        g.add(vision.sharpness(self.base))
        if g.share >= .92:
            g.passed = False
            text = "Sharp"
        elif g.share > .75:
            text = "Almost sharp"
        else:
            g.passed = True
            text = "Turn the ring back"
        self.focus_text.setText(f"{text}, {g.share * 100:.0f} % of the best")

    def _reset_focus(self):
        self.gauge.reset()
        self.focus_text.setText("Turn the ring slowly to find the peak")

    def _render(self):
        if self.base is None:
            return
        arr = vision.adjust(self.base, *(self.sliders[k].value() for k in
                                         ("brightness", "contrast", "saturation")))
        self.shown = arr
        v = self.view
        ref = self._fitting_reference()
        v.overlay = None
        if ref is not None and self.mode == "Difference":
            arr = vision.difference(arr, ref, *self.shift, 0.4 + self.amount.value() / 25)
        elif ref is not None and self.mode in ("Wipe", "Blend", "Blink"):
            v.overlay = vision.to_image(vision.shifted(ref, *self.shift)[0])
            if self.mode == "Blend":
                v.blend = self.amount.value() / 100
        if self.peak_box.isChecked():
            arr = vision.peaking(arr)
        v.set_image(vision.to_image(arr))

    def _freeze(self, on):
        if on and not self.live:
            self.freeze_button.setChecked(False)
            return
        self.frozen = on
        if not on and self.live and self.raw is not None:
            self.base = self._turn(vision.to_array(self.raw))
            self._render()
        self._update_status()

    def rotate(self):
        if self.base is None:
            return
        if self.recorder:
            return self.say("Stop the recording before turning the picture")
        h = self.base.shape[0]
        # Mirrors are applied after the turn, so a mirrored picture turns the other way.
        step = -1 if self.flip_h != self.flip_v else 1
        if self.live:
            self.rotation = (self.rotation + step) % 4
        self.base = vision.np.ascontiguousarray(vision.np.rot90(self.base, -1))
        if self.live and self.reference is not None:
            self._set_reference(vision.np.ascontiguousarray(vision.np.rot90(self.reference, -1)),
                                (-self.shift[1], self.shift[0]))
        self.view.map_shapes(lambda x, y: (h - y, x))
        self._render()

    def flip(self, way):
        if self.base is None:
            return
        if self.recorder:
            return self.say("Stop the recording before turning the picture")
        h, w = self.base.shape[:2]
        cut = vision.np.s_[:, ::-1] if way == "h" else vision.np.s_[::-1]
        if self.live:
            if way == "h":
                self.flip_h = not self.flip_h
            else:
                self.flip_v = not self.flip_v
        self.base = vision.np.ascontiguousarray(self.base[cut])
        dx, dy = self.shift
        if self.live and self.reference is not None:
            self._set_reference(vision.np.ascontiguousarray(self.reference[cut]),
                                (-dx, dy) if way == "h" else (dx, -dy))
        self.view.map_shapes((lambda x, y: (w - x, y)) if way == "h" else
                             (lambda x, y: (x, h - y)))
        self._render()

    def _reset_picture(self):
        for s in self.sliders.values():
            s.setValue(0)

    def _bar_toggled(self, on):
        self.view.show_scale_bar = on
        self.view.update()

    def _hd_toggled(self, on):
        self.settings.setValue("hd", on)
        self.source.set_hd(on)

    # ----------------------------------------------------------- saving files

    def _new_path(self, ext, tag=""):
        self.folder.mkdir(parents=True, exist_ok=True)
        stem = datetime.now().strftime("scope_%Y%m%d_%H%M%S") + tag
        path, n = self.folder / f"{stem}{ext}", 2
        while path.exists():
            path, n = self.folder / f"{stem}_{n}{ext}", n + 1
        return path

    def _write_png(self, path):
        # The Picture sliders only change how a still looks on screen, so opening
        # a capture can never damage it.
        img = vision.to_image(self.shown if self.live else self.base)
        img.setText(META, sh.dump(self.view.shapes, self.fov))
        if self.view.scale.mm_per_px:
            per_m = round(1000 / self.view.scale.mm_per_px)
            if per_m < 2 ** 31:
                img.setDotsPerMeterX(per_m)
                img.setDotsPerMeterY(per_m)
        # write beside, then swap, so a full disk never eats an existing capture
        tmp = path.with_name(path.name + ".part")
        if not img.save(str(tmp), "PNG"):
            tmp.unlink(missing_ok=True)
            raise OSError("could not write the image")
        tmp.replace(path)

    def capture(self):
        if not self.live:
            self.say("Go back to live to capture")
            return None
        if self.shown is None:
            return None
        try:
            path = self._new_path(".png")
            self._write_png(path)
        except OSError as e:
            self.say(f"Not saved: {e}", 8)
            return None
        self._add_to_strip(path, vision.to_image(self.shown))
        self.say(f"Captured {path.name}")
        return path

    def _record(self, on):
        if on:
            if self.raw is None or not self.live or self.state[0] not in ("live", "demo"):
                self.record_button.setChecked(False)
                return
            w, h = self.raw.width(), self.raw.height()
            if self.rotation % 2:
                w, h = h, w
            try:
                self.recorder = AviRecorder(self._new_path(".avi"), w, h)
            except OSError as e:
                self.say(f"Not recording: {e}", 8)
                self.record_button.setChecked(False)
        elif self.recorder:
            rec, self.recorder = self.recorder, None
            try:
                rec.close()
                self._add_to_strip(Path(rec.path), vision.to_image(self.base))
                self.say(self.record_note or f"Recorded {Path(rec.path).name}")
            except OSError as e:
                self.say(f"The recording could not be finished: {e}", 8)
            self.record_note = ""
        self._update_status()

    def _record_frame(self):
        """The camera's own JPEG when the picture is untouched, else a new one."""
        plain = not (self.rotation or self.flip_h or self.flip_v
                     or any(s.value() for s in self.sliders.values()))
        try:
            if plain and self.jpeg:
                self.recorder.add(self.jpeg)
            else:
                arr = self._turn(vision.to_array(self.raw))
                arr = vision.adjust(arr, *(self.sliders[k].value() for k in
                                           ("brightness", "contrast", "saturation")))
                self.recorder.add(encode_jpeg(vision.to_image(arr)))
        except OSError as e:
            self.record_note = f"Recording stopped: {e}"
            self.record_button.setChecked(False)
            return
        if self.recorder.full:
            self.record_note = "Recording stopped at the 2 GB file limit"
            self.record_button.setChecked(False)

    def export(self):
        """Save a copy with the measurements drawn on it."""
        if self.view.image is None:
            return None
        try:
            path = self._new_path(".png", "_marked")
            img = self.view.render_annotated()
            if not img.save(str(path), "PNG"):
                raise OSError("could not write the image")
        except OSError as e:
            self.say(f"Not saved: {e}", 8)
            return None
        self._add_to_strip(path, img)
        self.say(f"Exported {path.name}")
        return path

    def copy_image(self):
        if self.view.image is not None:
            QGuiApplication.clipboard().setImage(self.view.render_annotated())
            self.say("Picture copied, with everything drawn on it")

    # --------------------------------------------------------- stills & strip

    def open_file(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        name, _ = QFileDialog.getOpenFileName(self, "Open picture", str(self.folder),
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.webp)")
        if name:
            self.show_still(Path(name))

    def show_still(self, path):
        reader = QImageReader(str(path))
        reader.setAutoTransform(True)
        meta = reader.text(META)
        img = reader.read()
        if img.isNull():
            return self.say(f"Cannot open {path.name}: {reader.errorString()}", 6)
        if self.recorder:
            self.record_button.setChecked(False)
        self._leave_still()
        if self.live:
            self.saved_live = (self.view.shapes, self.fov, self.base,
                               {k: s.value() for k, s in self.sliders.items()})
        self.live, self.path = False, path
        self.owned = bool(meta)
        self._reset_picture()
        shapes, fov = [], None
        if meta:
            try:
                shapes, fov = sh.load(meta)
            except ValueError:
                self.owned = False      # never overwrite data this version cannot read
        self.base = vision.to_array(img)
        self._render()
        self._set_fov(fov)
        self.view.load_shapes(shapes)
        self.view.fit_view()
        self.dirty = False
        self._update_card()

    def _leave_still(self):
        """Keep notes made on one of Solderscope's own captures."""
        if self.live or not self.dirty:
            return
        self.dirty = False
        path = self.path if self.owned else None
        try:
            if path is None:
                path = self._new_path(".png")
            self._write_png(path)
        except OSError as e:
            self.say(f"Your changes were not saved: {e}", 8)
            return
        if not self.owned:
            self._add_to_strip(path, vision.to_image(self.base))
            self.say(f"Saved a copy with your notes as {path.name}")

    def go_live(self):
        if self.live:
            return
        self._leave_still()
        self.live, self.path = True, None
        shapes, fov, self.base, sliders = self.saved_live
        for k, v in sliders.items():
            self.sliders[k].setValue(v)
        self.strip.clearSelection()
        self.strip.setCurrentItem(None)
        if self.state[0] not in ("live", "demo") and not self.frozen:
            self.base = self.shown = None
        self._set_fov(fov)
        self.view.load_shapes(shapes)
        self.view.image = None
        self._render()
        self.view.fit_view()
        self._update_card()

    def load_strip(self):
        self.folder_label.setText(str(self.folder))
        self._stop_thumbs()
        self.strip.clear()
        try:
            files = [p for p in self.folder.iterdir()
                     if re.fullmatch(r"scope_\d{8}_\d{6}\w*\.(png|avi)", p.name)]
        except OSError:
            files = []
        files = sorted(files, key=lambda p: p.name)[-80:]
        for p in files:
            self._add_to_strip(p, None)
        self.strip_empty.setVisible(not files)
        self.thumbs = Thumbs([p for p in reversed(files) if p.suffix == ".png"])
        self.thumbs.ready.connect(self._thumb_ready)
        self.thumbs.start()

    def _stop_thumbs(self):
        if self.thumbs:
            self.thumbs.requestInterruption()
            self.thumbs.wait()

    def _item(self, path):
        for i in range(self.strip.count()):
            if self.strip.item(i).data(Qt.UserRole) == str(path):
                return self.strip.item(i)
        return None

    def _thumb_ready(self, path, img):
        item = self._item(path)
        if item and not img.isNull():
            item.setIcon(self._thumb(img, False))

    def _thumb(self, img, video):
        pix = QPixmap(208, 128)
        pix.fill(QColor(theme.STAGE))
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        if img is not None and not img.isNull():
            s = img.scaled(208, 128, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            p.drawImage((208 - s.width()) // 2, (128 - s.height()) // 2, s)
        if video:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.DEEP))
            p.drawRect(80, 40, 48, 48)
            p.setBrush(QColor(theme.GOLD))
            p.drawPolygon(QPolygonF([QPointF(95, 50), QPointF(95, 78), QPointF(118, 64)]))
        p.end()
        icon = QIcon()
        icon.addPixmap(pix, QIcon.Normal)
        icon.addPixmap(pix, QIcon.Selected)
        return icon

    def _add_to_strip(self, path, img):
        item = QListWidgetItem(self._thumb(img, path.suffix == ".avi"), "")
        item.setData(Qt.UserRole, str(path))
        item.setData(Qt.AccessibleTextRole, path.name)
        item.setToolTip(path.name)
        self.strip.insertItem(0, item)
        self.strip_empty.hide()
        if img is not None:
            self.strip.scrollToItem(item)

    def _strip_open(self, item):
        path = Path(item.data(Qt.UserRole))
        if path.suffix == ".avi":
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                self.say("No video player found. VLC and mpv both play these files.")
        elif path != self.path:
            self.show_still(path)

    def _strip_menu(self, pos):
        item = self.strip.itemAt(pos)
        if not item:
            return
        path = Path(item.data(Qt.UserRole))
        menu = QMenu(self)
        menu.addAction("Open", lambda: self._strip_open(item))
        if path.suffix == ".png":
            menu.addAction("Use as reference", lambda: self._load_reference(path))
        menu.addAction("Show folder", self._open_folder)
        menu.addSeparator()
        menu.addAction("Move to trash", lambda: self._trash(item))
        menu.exec(self.strip.mapToGlobal(pos))

    def _trash(self, item):
        path = Path(item.data(Qt.UserRole))
        if path == self.path:
            self.dirty = False
            self.go_live()
        if path.exists() and not QFile.moveToTrash(str(path)):
            return self.say(f"{path.name} could not be moved to the trash")
        self.strip.takeItem(self.strip.row(item))
        self.strip_empty.setVisible(self.strip.count() == 0)

    def _open_folder(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))

    def _change_folder(self):
        name = QFileDialog.getExistingDirectory(self, "Where should captures go?",
                                                str(self.folder))
        if name:
            self.folder = Path(name)
            self.settings.setValue("folder", name)
            self.load_strip()

    # -------------------------------------------------------------- measuring

    def _tool_changed(self, tool):
        self.tool_buttons[tool].setChecked(True)
        self.tool_hint.setText(HINTS[tool])
        if tool != "select":
            self.tabs.setCurrentIndex(0)

    def _shapes_changed(self):
        if not self.live:
            self.dirty = True
        self.table.blockSignals(True)
        self.table.clear()
        count = {}
        for s in self.view.shapes:
            count[s.kind] = count.get(s.kind, 0) + 1
            item = QTreeWidgetItem([f"{sh.NAMES[s.kind]} {count[s.kind]}",
                                    sh.value(s, self.view.scale)])
            self.table.addTopLevelItem(item)
            if s is self.view.selected:
                item.setSelected(True)
        self.table.blockSignals(False)
        some = bool(self.view.shapes)
        self.copy_button.setEnabled(some)
        self.clear_button.setEnabled(some)

    def _table_picked(self):
        items = self.table.selectedItems()
        if items:
            self.view.select(self.view.shapes[self.table.indexOfTopLevelItem(items[0])])

    def _copy_table(self):
        lines = ["Item\tSize"]
        for i in range(self.table.topLevelItemCount()):
            it = self.table.topLevelItem(i)
            lines.append(f"{it.text(0)}\t{it.text(1)}")
        QGuiApplication.clipboard().setText("\n".join(lines))
        self.say("Sizes copied")

    def _unit_changed(self, unit):
        self.view.scale.unit = unit
        self.settings.setValue("unit", unit)
        dirty = self.dirty
        self._shapes_changed()
        self.dirty = dirty
        self.view.update()

    def _long_side(self):
        return max(self.base.shape[:2]) if self.base is not None else 640

    def _set_fov(self, fov):
        """The scale, as millimetres along the picture's long side.

        Kept this way, it stays right when the resolution or rotation changes.
        """
        self.fov = fov
        self.view.scale.mm_per_px = fov / self._long_side() if fov else None
        if hasattr(self, "scales"):
            self._show_scales()
        dirty = self.dirty
        self._shapes_changed()
        self.dirty = dirty
        self.view.update()

    def _load_scales(self):
        self.scales = []
        try:
            for name, fov in json.loads(self.settings.value("scales") or "[]"):
                if float(fov) > 0:
                    self.scales.append((str(name), float(fov)))
        except (ValueError, TypeError):
            pass
        self._show_scales()

    def _save_scales(self):
        self.settings.setValue("scales", json.dumps(self.scales))

    def _show_scales(self):
        box = self.scale_box
        box.clear()
        box.addItem("Not calibrated", None)
        for name, fov in self.scales:
            box.addItem(name, fov)
        i = next((i for i, (_, f) in enumerate(self.scales) if f == self.fov), None)
        if self.fov and i is None:
            box.addItem("From this picture" if not self.live else "Demo board", self.fov)
            box.setCurrentIndex(box.count() - 1)
        else:
            box.setCurrentIndex(0 if i is None else i + 1)
        self.forget_button.setEnabled(i is not None)
        if self.fov:
            factor, digits = sh.UNITS[self.view.scale.unit]
            self.scale_hint.setText(
                f"The picture is {self.fov * factor:.{min(digits, 2)}f} "
                f"{self.view.scale.unit} wide on its long side. "
                "Calibrate again if you move the microscope or turn the focus ring.")
        else:
            self.scale_hint.setText("Sizes are in pixels. Calibrate to get real units.")

    def _scale_picked(self, index):
        self._set_fov(self.scale_box.itemData(index))
        if not self.live:
            self.dirty = True

    def _forget_scale(self):
        i = self.scale_box.currentIndex() - 1
        if 0 <= i < len(self.scales):
            del self.scales[i]
            self._save_scales()
            self._set_fov(None)

    def _calibrated(self, px):
        dlg = CalibrateDialog(self, self.view.scale.unit)
        if dlg.exec() != QDialog.Accepted:
            return
        self.add_scale(dlg.name.text().strip() or "Scale", dlg.mm / px * self._long_side())

    def add_scale(self, name, fov):
        self.scales = [s for s in self.scales if s[0] != name] + [(name, fov)]
        self._save_scales()
        self._set_fov(fov)
        if not self.live:
            self.dirty = True
        self.say(f"Scale saved as {name}")

    # -------------------------------------------------------------- comparing

    def _set_reference(self, arr, shift=(0, 0)):
        self.reference, self.shift, self.ref_scaled = arr, shift, None
        have = arr is not None
        if have:
            pix = QPixmap.fromImage(vision.to_image(arr))
            self.ref_label.setPixmap(pix.scaled(264, 150, Qt.KeepAspectRatio,
                                                Qt.SmoothTransformation))
        else:
            self.ref_label.setPixmap(QPixmap())
            self.ref_label.setText("No reference yet")
        self.ref_clear.setEnabled(have)
        self._set_mode(self.mode if have else "Off")

    def _reference_from_view(self):
        if self.shown is not None:
            self._set_reference(self.shown.copy())
            self.say("This picture is now the reference")

    def _reference_from_file(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        name, _ = QFileDialog.getOpenFileName(self, "Open reference", str(self.folder),
                                              "Pictures (*.png *.jpg *.jpeg *.bmp *.webp)")
        if name:
            self._load_reference(Path(name))

    def _load_reference(self, path):
        img = QImage(str(path))
        if img.isNull():
            return self.say(f"Cannot open {path.name}", 6)
        self._set_reference(vision.to_array(img))
        self.tabs.setCurrentIndex(1)
        if self.mode == "Off":
            self._set_mode("Wipe")

    def _fitting_reference(self):
        """The reference at the size of the picture on screen."""
        ref = self.reference
        if ref is None or self.base is None:
            return None
        h, w = self.base.shape[:2]
        if ref.shape[:2] != (h, w):
            if self.ref_scaled is None or self.ref_scaled.shape[:2] != (h, w):
                img = vision.to_image(ref).scaled(w, h, Qt.IgnoreAspectRatio,
                                                  Qt.SmoothTransformation)
                self.ref_scaled = vision.to_array(img)
            return self.ref_scaled
        return ref

    def _set_mode(self, mode):
        self.mode = mode
        self.modes[mode].setChecked(True)
        have = self.reference is not None
        for name, b in self.modes.items():
            b.setEnabled(have or name == "Off")
        for b in (self.align_button, *self.nudges):
            b.setEnabled(have)
        slider = mode in ("Blend", "Difference")
        self.amount.setEnabled(slider)
        self.amount_label.setText("Sensitivity" if mode == "Difference" else "Reference strength")
        self.amount_label.setVisible(slider)
        self.amount.setVisible(slider)
        if mode == "Wipe":
            self.view.wipe = self.view.wipe if self.view.wipe is not None else .5
        else:
            self.view.wipe = None
        self.view.blend = 0.0
        self.blink_timer.start() if mode == "Blink" else self.blink_timer.stop()
        dx, dy = self.shift
        self.shift_label.setText("" if not have else
                                 f"Reference moved {dx} px across and {dy} px down")
        self._render()

    def _blink(self):
        self.view.blend = 0.0 if self.view.blend else 1.0
        self.view.update()

    def _align(self):
        ref = self._fitting_reference()
        if ref is None:
            return
        dx, dy, confidence = vision.align(self.shown, ref)
        if confidence < vision.ALIGN_TRUST:
            return self.say("No match found. Turn the board the same way as the reference, "
                            "and keep the same distance.", 7)
        self.shift = (dx, dy)
        self._set_mode(self.mode if self.mode != "Off" else "Wipe")
        self.say("Lined up")

    def _nudge(self, dx, dy):
        self.shift = (self.shift[0] + dx, self.shift[1] + dy)
        self._set_mode(self.mode if self.mode != "Off" else "Wipe")

    # ------------------------------------------------------------------ misc

    def fullscreen(self):
        on = not self.isFullScreen()
        for w in (self.top, self.rail, self.panel, self.strip):
            w.setVisible(not on)
        self.showFullScreen() if on else self.showNormal()
        if on:
            self.say("Press F11 or Esc to leave full screen")

    def escape(self):
        if self.view.draft is not None or self.view.tool != "select":
            self.view.set_tool("select")
        elif self.isFullScreen():
            self.fullscreen()
        elif self.view.selected:
            self.view.select(None)
        elif not self.live:
            self.go_live()

    def show_keys(self):
        rows = [(k, label) for _, label, k in TOOLS] + [
            ("S", "Capture"), ("R", "Record, stop"), ("Space", "Freeze"),
            ("Scroll, + -", "Zoom"), ("0 / 1", "Fit / actual size"), ("F", "Reset the focus peak"),
            ("P", "Mark what is in focus"), ("]", "Rotate"), ("Ctrl+Z / Ctrl+Y", "Undo / redo"),
            ("Delete", "Delete the selected item"), ("Ctrl+C", "Copy the picture with notes"),
            ("Ctrl+E", "Export the picture with notes"), ("Ctrl+O", "Open a picture"),
            ("F11", "Full screen"), ("Esc", "Back out")]
        box = QMessageBox(self)
        box.setWindowTitle("Keyboard shortcuts")
        box.setTextFormat(Qt.RichText)
        box.setText("<table cellpadding=4>" + "".join(
            f"<tr><td><b>{k}</b></td><td>{v}</td></tr>" for k, v in rows) + "</table>")
        box.exec()

    def closeEvent(self, e):
        if self.recorder:
            self.record_button.setChecked(False)
        self._leave_still()
        self.source.stop()
        self._stop_thumbs()
        if not self.isFullScreen():
            self.settings.setValue("geometry", self.saveGeometry())
        e.accept()
