"""Look of the app: matte blue solder mask, white silkscreen, gold pads."""

from pathlib import Path

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

MASK = "#17395c"        # solder mask, the window
DEEP = "#102a45"        # wells and fields
TRACE = "#2a5580"       # copper under the mask, lines
SILK = "#eef2ec"        # silkscreen, text
DIM = "#a9bdd0"         # secondary text
GOLD = "#e3b84e"        # exposed pads: what is active
RED = "#f0604a"         # recording and faults
STAGE = "#1f2122"       # neutral grey around the image, so colours read true

QSS = f"""
* {{ font-family: "B612"; font-size: 13px; color: {SILK}; }}
QMainWindow, QDialog, QMessageBox, #panel, #rail, #top {{ background: {MASK}; }}
#top {{ border-bottom: 2px solid {TRACE}; }}
#rail {{ border-right: 2px solid {TRACE}; }}
#panel {{ border-left: 2px solid {TRACE}; }}
#name {{ font-size: 17px; font-weight: bold; }}
#dim, #hint {{ color: {DIM}; }}
#heading {{ font-size: 15px; font-weight: bold; }}
QToolTip {{ background: {DEEP}; color: {SILK}; border: 1px solid {TRACE}; padding: 4px; }}

QPushButton, QToolButton {{ background: {DEEP}; border: 1px solid {TRACE}; border-radius: 3px;
  padding: 6px 11px; }}
QPushButton:hover, QToolButton:hover {{ border-color: {DIM}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {GOLD}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {TRACE}; }}
QPushButton:checked, QPushButton#primary {{ background: {GOLD}; border-color: {GOLD};
  color: {DEEP}; font-weight: bold; }}
QPushButton#primary:hover {{ background: #f0ca6b; }}
QPushButton#primary:focus {{ border: 2px solid {SILK}; padding: 5px 10px; }}
QPushButton#record:checked {{ background: {RED}; border-color: {RED}; color: #ffffff; }}
QPushButton:disabled, QPushButton#primary:disabled {{
  color: #6d89a4; background: {MASK}; border-color: {TRACE}; }}
QToolButton#tool {{ padding: 0; border: none; background: transparent; border-radius: 2px; }}
QToolButton#tool:hover {{ background: {TRACE}; }}
QToolButton#tool:checked {{ background: {GOLD}; }}
QToolButton#tool:focus {{ border: 1px solid {DIM}; }}

QTabWidget::pane {{ border: none; border-top: 2px solid {TRACE}; }}
QTabBar {{ qproperty-drawBase: 0; }}
QTabBar::tab {{ background: transparent; color: {DIM}; padding: 8px 13px 7px; border: none;
  border-bottom: 3px solid transparent; }}
QTabBar::tab:hover {{ color: {SILK}; }}
QTabBar::tab:selected {{ color: {SILK}; border-bottom-color: {GOLD}; font-weight: bold; }}

QListWidget, QTreeWidget {{ background: {DEEP}; border: 1px solid {TRACE}; border-radius: 3px;
  outline: none; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QTreeWidget::item:selected {{ background: {TRACE}; color: {SILK}; }}
QHeaderView::section {{ background: {DEEP}; color: {DIM}; border: none; padding: 4px; }}
#strip {{ background: {DEEP}; border: none; border-top: 2px solid {TRACE}; border-radius: 0; }}
#strip::item {{ border: 2px solid transparent; padding: 2px; }}
#strip::item:hover {{ border-color: {TRACE}; }}
#strip::item:selected {{ border-color: {GOLD}; background: transparent; }}

QComboBox, QLineEdit, QDoubleSpinBox, QPlainTextEdit {{ background: {DEEP};
  border: 1px solid {TRACE}; border-radius: 3px; padding: 5px 7px;
  selection-background-color: {GOLD}; selection-color: {DEEP}; }}
QComboBox:focus, QLineEdit:focus, QDoubleSpinBox:focus {{ border-color: {GOLD}; }}
QComboBox QAbstractItemView {{ background: {DEEP}; selection-background-color: {TRACE}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {DIM}; border-radius: 2px;
  background: {DEEP}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD};
  image: url("{(Path(__file__).parent / "check.svg").as_posix()}"); }}
QCheckBox::indicator:focus {{ border-color: {SILK}; }}
QSlider {{ min-height: 20px; }}
QSlider::groove:horizontal {{ height: 4px; background: {TRACE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {DIM}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; height: 18px; margin: -7px 0; background: {GOLD};
  border-radius: 2px; }}
QSlider::handle:horizontal:focus {{ background: {SILK}; }}
QSlider::handle:horizontal:disabled {{ background: {DIM}; }}
QMenu {{ background: {DEEP}; border: 1px solid {TRACE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {TRACE}; }}
QMenu::item:disabled {{ color: #6d89a4; }}
QMenu::separator {{ height: 1px; background: {TRACE}; margin: 4px; }}
QScrollBar:vertical {{ width: 10px; background: transparent; }}
QScrollBar:horizontal {{ height: 10px; background: transparent; }}
QScrollBar::handle {{ background: {TRACE}; border-radius: 4px; min-height: 24px; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
#card {{ background: {MASK}; border: 2px solid {TRACE}; border-radius: 4px; }}
#toast {{ background: {DEEP}; border: 1px solid {DIM}; border-radius: 3px; padding: 8px 14px; }}
QScrollArea, #page {{ background: transparent; border: none; }}
"""

ICONS = {
    "select": '<path d="M6 3l12 9-5.4 1 3 6-2.7 1.3-3-6L6 18z"/>',
    "distance": '<path d="M4 20L20 4M2 16l6 6M16 2l6 6"/>',
    "diameter": '<circle cx="12" cy="12" r="8.5"/><path d="M6 18L18 6"/>',
    "box": '<rect x="4" y="6" width="16" height="12"/>',
    "angle": '<path d="M20 19H4L16 4M11.5 19a8 8 0 0 0-2.7-6"/>',
    "arrow": '<path d="M4 20L19 5M10 5h9v9"/>',
    "text": '<path d="M5 7V4h14v3M12 4v16M9 20h6"/>',
    "calibrate": '<path d="M2 8h20v8H2zM6 8v4M10 8v3M14 8v4M18 8v3"/>',
}


def icon_svg():
    """App icon: a lens over a gold pad on blue solder mask."""
    return (Path(__file__).parent / "icon.svg").read_bytes()


def _render(svg, size):
    img = QImage(size * 2, size * 2, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    QSvgRenderer(QByteArray(svg)).render(p, QRectF(0, 0, size * 2, size * 2))
    p.end()
    pix = QPixmap.fromImage(img)
    pix.setDevicePixelRatio(2)
    return pix


def tool_icon(name, size=22):
    icon = QIcon()
    for color, state in ((SILK, QIcon.Off), (DEEP, QIcon.On)):
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color}" stroke-width="2" stroke-linecap="square">{ICONS[name]}</svg>')
        icon.addPixmap(_render(svg.encode(), size), QIcon.Normal, state)
    return icon


def app_icon():
    icon = QIcon()
    for size in (32, 64, 128):
        icon.addPixmap(_render(icon_svg(), size))
    return icon


def apply(app):
    for f in (Path(__file__).parent / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(f))
    app.setStyle("Fusion")
    pal = app.palette()
    for role, color in ((pal.ColorRole.Window, MASK), (pal.ColorRole.Base, DEEP),
                        (pal.ColorRole.Text, SILK), (pal.ColorRole.WindowText, SILK),
                        (pal.ColorRole.Button, DEEP), (pal.ColorRole.ButtonText, SILK),
                        (pal.ColorRole.Highlight, GOLD), (pal.ColorRole.HighlightedText, DEEP),
                        (pal.ColorRole.PlaceholderText, DIM)):
        pal.setColor(role, QColor(color))
    app.setPalette(pal)
    app.setFont(QFont("B612", 10))
    app.setStyleSheet(QSS)
    app.setWindowIcon(app_icon())
