"""Shared desktop theme and compact controls."""

import re
from string import Template

from qtpy import QtCore as C
from qtpy import QtGui as G
from qtpy import QtWidgets as W

# Liquid Glass Design Spec semantic accents and compact control geometry.
# Qt uses opaque composited surfaces so live measurement text stays legible.
PALETTES = {
    "dark": {
        "base": "#101116", "bar": "#1d1f28", "panel": "#1b1d26", "inset": "#14161e",
        "canvas": "#242a3b", "line": "#343642", "grid": "#30333d", "hover": "#343744",
        "ink": "#f5f5f7", "muted": "#b1b4bf", "faint": "#858996", "blue": "#5c94fa",
        "bright": "#85b0ff", "blue_hover": "#bed5ff", "selected": "#2d3a54",
        "green": "#4cdb90", "green_bg": "#203b31",
        "red": "#ff7a75", "red_bg": "#40282c", "white": "#ffffff",
        "primary": "#f5f5f7", "primary_ink": "#0f0f0f", "primary_hover": "#ffffff",
        "shell": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #25283c,stop:0.35 #181923,stop:0.7 #101116,stop:1 #1b1d2b)",
        "glass": "qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #343743,stop:0.08 #282b37,stop:1 #1b1d26)",
        "accent_ink": "#85b0ff",
    },
    "light": {
        "base": "#edf2f8", "bar": "#f9fafc", "panel": "#ffffff", "inset": "#f3f5f9",
        "canvas": "#e5eaf2", "line": "#d6dbe5", "grid": "#d8dce5", "hover": "#e4e9f2",
        "ink": "#20222a", "muted": "#4e5362", "faint": "#697285", "blue": "#356bcc",
        "bright": "#2056b6", "blue_hover": "#5c94fa", "selected": "#dfe8fa",
        "green": "#167249", "green_bg": "#def3e8",
        "red": "#b62931", "red_bg": "#fbe6e5", "white": "#ffffff",
        "primary": "#20222a", "primary_ink": "#ffffff", "primary_hover": "#353a47",
        "shell": "qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #e3eaf9,stop:0.45 #f4f5f8,stop:1 #e9eaf1)",
        "glass": "qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #ffffff,stop:1 #edf0f7)",
        "accent_ink": "#2056b6",
    },
}


def theme(p, scale=1):
    stylesheet = Template("""
    QWidget { color: $ink; font-family: "Segoe UI", "Microsoft YaHei UI", "Noto Sans CJK SC", sans-serif; font-size: 13px; }
    QMainWindow { background: $base; }
    QWidget#content { background: $shell; }
    QStackedWidget, QWidget#scrollBody, QWidget#pageViewport { background: transparent; }
    QWidget#thermalReadings { background: transparent; }
    QWidget#thermalMonitor QGroupBox { background: $panel; border: 1px solid $line;
        border-radius: 14px; margin-top: 10px; padding-top: 4px; }
    QWidget#thermalMonitor QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left;
        left: 8px; padding: 0 4px; color: $muted; }
    QWidget#thermalMonitor QGroupBox QGroupBox { background: $inset; border-color: transparent; }
    QWidget#thermalMonitor QPushButton:checked:enabled { background: $selected; border-color: $blue; }
    QWidget#thermalMonitor QLabel[role="thermalValue"] {
        background: $inset; border-radius: 8px; padding: 4px 6px;
        color: $ink; font-weight: 600; font-size: 14px;
        font-family: "Bahnschrift", "Microsoft YaHei UI"; }
    QWidget#thermalMonitor QLabel[role="thermalMotor"] { font-weight: 600; font-size: 13px; }
    QTabWidget#thermalTabs::pane { background: transparent; border: 0; }
    QTabWidget#thermalTabs QTabBar::tab { background: transparent; color: $muted;
        border: 1px solid transparent; border-radius: 8px; padding: 4px 9px; margin: 2px; }
    QTabWidget#thermalTabs QTabBar::tab:selected { color: $bright; background: $selected; border-color: $line; }
    QListWidget#thermalLegend { background: transparent; border: 0; font-size: 11px; }
    QListWidget#thermalLegend::item { padding: 2px 2px; }
    QFrame#top, QFrame#side { background: $glass; border: 1px solid $line; border-radius: 22px; }
    QFrame#foot { background: transparent; }
    QFrame#captureStrip { background: $inset; border: 1px solid $line; border-radius: 14px; }
    QLabel#versionChip { background: $inset; color: $bright; padding: 3px 8px; border-radius: 10px; font-size: 11px; font-weight: bold; }
    QLabel#linkChip { color: $muted; padding: 2px 8px; border-radius: 10px; background: $inset; }
    QFrame[role="panel"] { background: $panel; border: 1px solid $line; border-radius: 14px; }
    QFrame[role="inset"] { background: $inset; border: 1px solid transparent; border-radius: 10px; }
    QFrame[role="line"] { background: $line; min-height: 1px; max-height: 1px; }
    QFrame[role="record"] { border-bottom: 1px solid $line; }
    QLabel#seresLogo { background: #f4f6f8; border: 1px solid #dfe4ea; border-radius: 10px; }
    QLabel[role="brand"] { font-weight: bold; font-size: 16px; }
    QLabel[role="title"] { font-weight: 600; font-size: 24px; }
    QLabel[role="section"] { font-weight: bold; font-size: 15px; }
    QLabel[role="small"] { color: $muted; font-size: 12px; }
    QLabel[role="muted"] { color: $muted; font-size: 12px; }
    QLabel[role="value"] { font-weight: bold; font-size: 16px; }
    QLabel[role="readout"] { font-family: "Bahnschrift", "IBM Plex Mono", monospace; font-weight: bold; font-size: 28px; }
    QWidget#deviceFeedback QLabel[role="readout"] { font-size: 34px; }
    QWidget#deviceFeedback QLabel[role="small"], QWidget#deviceFeedback QLabel[role="muted"] { font-size: 13px; }
    QLabel[role="accent"] { color: $bright; font-weight: bold; }
    QLabel[role="good"], QLabel[role="bad"] { border-radius: 10px; padding: 4px 8px; font-size: 12px; }
    QLabel[role="good"] { background: $green_bg; color: $green; }
    QLabel[role="bad"] { background: $red_bg; color: $red; }
    QPushButton, QToolButton { background: $inset; color: $ink; border: 1px solid $line;
        border-radius: 10px; padding: 6px 10px; min-height: 20px; }
    QPushButton:hover, QToolButton:hover { background: $hover; border-color: $faint; }
    QPushButton:focus, QToolButton:focus, QComboBox:focus, QLineEdit:focus,
    QSpinBox:focus, QDoubleSpinBox:focus, QListWidget:focus, QTableWidget:focus {
        border: 1px solid $bright; }
    QPushButton:disabled, QToolButton:disabled, QComboBox:disabled, QSpinBox:disabled,
    QDoubleSpinBox:disabled, QLineEdit:disabled { background: $inset; border-color: $line; color: $faint; }
    QPushButton[role="primary"]:enabled { background: $primary; border-color: $primary; color: $primary_ink; font-weight: bold; }
    QPushButton[role="primary"]:hover:enabled { background: $primary_hover; }
    QPushButton[role="stop"]:enabled { background: $red_bg; color: $red; }
    QPushButton[role="emergency"] { background: #b91c27; color: #ffffff;
        border-color: #e54853; font-weight: bold; padding-left: 14px; padding-right: 14px; }
    QPushButton[role="emergency"]:hover { background: #d22c38; border-color: #ffadb0; }
    QTabWidget::pane { border: 1px solid $line; background: $inset; }
    QTabBar::tab { background: $inset; color: $muted; border: 1px solid $line;
        padding: 6px 10px; margin-right: 2px; }
    QTabBar::tab:selected { background: $selected; color: $ink; border-color: $blue; }
    QTabBar::tab:hover:!selected { background: $hover; color: $ink; }
    QTabWidget#workConditions::pane { border: 0; background: transparent; }
    QTabWidget#workConditions QTabBar::tab { border-radius: 10px; padding: 4px 10px;
        background: $inset; color: $muted; margin-right: 3px; }
    QTabWidget#workConditions QTabBar::tab:selected { background: $selected; color: $ink; border-color: $blue; }
    QTabWidget#workConditions QTabBar::tab:hover:!selected { background: $hover; color: $ink; }
    QPushButton[role="nav"] { text-align: left; background: transparent; border: 1px solid transparent;
                           padding: 7px 9px; color: $muted; }
    QPushButton[role="nav"]:hover { background: $hover; }
    QPushButton[role="nav"]:checked {
        background: $selected; border: 1px solid $line; padding-left: 9px; color: $bright; font-weight: bold; }
    QPushButton[role="capture"] { color: $ink; background: $glass; padding: 5px 8px; border-radius: 10px; }
    QPushButton[role="capture"]:hover { border-color: $bright; }
    QPushButton[role="capture"]:disabled { color: $faint; }
    QPushButton[engaged="true"]:enabled { color: $bright; background: $selected; border-color: $bright; }
    QLabel[role="metric"] { font-size: 24px; font-weight: bold; font-family: "Bahnschrift", "Segoe UI"; }
    QTableWidget { border-radius: 10px; }
    QTableWidget::item:hover { background: $hover; }
    QHeaderView { background: $panel; }
    QTableCornerButton::section { background: $panel; border: none; }
    QPushButton[role="seg"]:checked, QPushButton[role="mode"]:checked {
        background: $selected; border-color: $blue; color: $ink; }
    QPushButton[role="mode"] { text-align: left; font-weight: normal; padding: 3px 9px; border-radius: 10px; }
    QPushButton[role="seg"] { min-height: 16px; font-size: 12px; padding: 4px 7px; }
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {
        border: 1px solid $line; border-radius: 10px; background: $inset; padding: 4px 7px; }
    QAbstractItemView { alternate-background-color: $panel; selection-background-color: $selected;
        selection-color: $ink; background: $inset; border: 1px solid $line; outline: none; }
    QComboBox QAbstractItemView { border: 1px solid $faint; }
    QTableWidget { gridline-color: $line; }
    QTableWidget::item { padding: 3px 6px; }
    QHeaderView::section { background: $inset; color: $muted; border: none;
        border-bottom: 1px solid $line; padding: 5px 7px; font-weight: bold; font-size: 12px; }
    QProgressBar { border: 1px solid $line; background: $inset; border-radius: 3px; }
    QProgressBar::chunk { background: $blue; border-radius: 2px; }
    QScrollArea { border: 0; background: transparent; }
    QScrollBar:vertical { width: 9px; background: transparent; }
    QScrollBar::handle:vertical { background: $faint; min-height: 22px; border: 2px solid $base; border-radius: 10px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QDialog, QMessageBox { background: $panel; }
    """).substitute(p)
    return re.sub(r"(\d+)px", lambda match: f"{round(int(match[1]) * scale)}px", stylesheet)


class LayoutScale:
    """Retain the authored sizes so resizes never compound rounding."""

    def __init__(self, root):
        self.layouts = []
        self.widgets = []
        self._capture_widget(root)

    def _capture_widget(self, widget):
        self.widgets.append((widget, widget.minimumSize(), widget.maximumSize()))
        if isinstance(widget, (W.QSplitter, W.QStackedWidget)):
            for index in range(widget.count()):
                self._capture_widget(widget.widget(index))
        elif isinstance(widget, W.QScrollArea):
            self._capture_widget(widget.widget())
        elif widget.layout() is not None:
            self._capture_layout(widget.layout())

    def _capture_layout(self, layout):
        m = layout.contentsMargins()
        if isinstance(layout, W.QGridLayout):
            spacing = (layout.horizontalSpacing(), layout.verticalSpacing())
        else:
            spacing = (layout.spacing(),)
        self.layouts.append((layout, (m.left(), m.top(), m.right(), m.bottom()), spacing))
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.widget() is not None:
                self._capture_widget(item.widget())
            elif item.layout() is not None:
                self._capture_layout(item.layout())

    def apply(self, factor):
        def size(value):
            return round(value * factor) if 0 <= value < 16777215 else value

        for widget, minimum, maximum in self.widgets:
            widget.setMinimumSize(size(minimum.width()), size(minimum.height()))
            widget.setMaximumSize(size(maximum.width()), size(maximum.height()))
        for layout, margins, spacing in self.layouts:
            layout.setContentsMargins(*(size(value) for value in margins))
            if len(spacing) == 2:
                layout.setHorizontalSpacing(size(spacing[0]))
                layout.setVerticalSpacing(size(spacing[1]))
            else:
                layout.setSpacing(size(spacing[0]))


class SplitHandle(W.QSplitterHandle):
    def paintEvent(self, _event):
        colors = self.splitter().handle_colors
        painter = G.QPainter(self)
        painter.fillRect(self.rect(), G.QColor(colors["base"]))
        left_right = self.orientation() == C.Qt.Horizontal
        extent = self.height() if left_right else self.width()
        center = (self.width() if left_right else self.height()) // 2
        scale = self.splitter().ui_scale

        def grip(start, end, color, width):
            painter.setPen(G.QPen(G.QColor(color), width, C.Qt.SolidLine, C.Qt.RoundCap))
            if left_right:
                painter.drawLine(center, start, center, end)
            else:
                painter.drawLine(start, center, end, center)

        inset = round(9 * scale)
        half = round(19 * scale)
        grip(inset, extent - inset, colors["line"], 1)
        grip(extent // 2 - half, extent // 2 + half,
             colors["bright"] if self.underMouse() else colors["faint"], round(3 * scale))
        painter.end()

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() == C.Qt.LeftButton:
            self.splitter().reset_sizes()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class PanelSplit(W.QSplitter):
    """Apply responsive defaults until the operator drags the divider."""

    def __init__(self, orientation, preferred_first, description):
        super().__init__(orientation)
        self._preferred_first = preferred_first
        self._custom_fraction = None
        self._description = description
        self.handle_colors = PALETTES["dark"]
        self.ui_scale = 1
        self.setAccessibleName(description)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(10)
        self.splitterMoved.connect(self._save_fraction)

    def createHandle(self):
        handle = SplitHandle(self.orientation(), self)
        handle.setAccessibleName(self._description)
        handle.setToolTip(f"{self._description}，双击恢复默认")
        return handle

    def _save_fraction(self):
        first, second = self.sizes()
        if first + second:
            self._custom_fraction = first / (first + second)

    def reset_sizes(self):
        self._custom_fraction = None
        self._apply_sizes()

    def set_handle_colors(self, colors):
        self.handle_colors = colors
        self.handle(1).update()

    def set_ui_scale(self, factor):
        self.ui_scale = factor
        self.setHandleWidth(round(10 * factor))
        self._apply_sizes()

    def _apply_sizes(self):
        extent = self.width() if self.orientation() == C.Qt.Horizontal else self.height()
        available = extent - self.handleWidth()
        if self.count() != 2 or available <= 0:
            return
        if self._custom_fraction is None:
            first = self._preferred_first(available)
        else:
            first = round(available * self._custom_fraction)
        self.setSizes([first, max(0, available - first)])

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_sizes()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_sizes()


def tag(widget, role):
    widget.setProperty("role", role)
    return widget


def text(value="", role=None):
    result = W.QLabel(value)
    result.setTextFormat(C.Qt.PlainText)
    return tag(result, role) if role else result


def recolor(widget, role):
    if widget.property("role") != role:
        tag(widget, role)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def action(title, callback=None, role=None):
    widget = W.QPushButton(title)
    widget.setCursor(C.Qt.PointingHandCursor)
    if callback:
        widget.clicked.connect(callback)
    return tag(widget, role) if role else widget


def card(role="panel", spacing=8, margins=(12, 11, 12, 11)):
    box = tag(W.QFrame(), role)
    layout = W.QVBoxLayout(box)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return box, layout


def controls(*items):
    row = W.QHBoxLayout()
    row.setSpacing(7)
    for item in items:
        if item is None:
            row.addStretch()
        else:
            row.addWidget(item)
    return row


def line():
    return tag(W.QFrame(), "line")


def icon(name, color, size=19):
    pix = G.QPixmap(size, size)
    pix.fill(C.Qt.transparent)
    paint = G.QPainter(pix)
    paint.setRenderHint(G.QPainter.Antialiasing)
    paint.scale(size / 24, size / 24)
    paint.setPen(G.QPen(G.QColor(color), 1.6, C.Qt.SolidLine, C.Qt.RoundCap, C.Qt.RoundJoin))
    if name == "brand":
        paint.drawPolygon(G.QPolygonF([C.QPointF(x, y) for x, y in (
            (12, 2), (21, 7), (21, 17), (12, 22), (3, 17), (3, 7),
        )]))
        paint.drawLine(6, 13, 10, 13)
        paint.drawLine(10, 13, 12, 8)
        paint.drawLine(12, 8, 14, 16)
        paint.drawLine(14, 16, 18, 11)
    elif name == "overview":
        for x in (4, 13):
            for y in (4, 13):
                paint.drawRoundedRect(x, y, 7, 7, 1, 1)
    elif name == "robot":
        paint.drawRoundedRect(5, 6, 14, 9, 2, 2)
        for x in (6, 17):
            paint.drawLine(x, 15, x, 20)
        paint.drawLine(19, 9, 21, 9)
        paint.drawLine(9, 10, 15, 10)
    elif name == "thermal":
        paint.drawRoundedRect(9, 2, 6, 15, 3, 3)
        paint.setBrush(G.QColor(color))
        paint.drawEllipse(8, 13, 8, 8)
        paint.drawLine(12, 8, 12, 14)
        paint.drawLine(18, 6, 21, 6)
        paint.drawLine(18, 10, 20, 10)
    elif name in ("expand", "collapse"):
        points = ((9, 6), (15, 12), (9, 18)) if name == "expand" else ((6, 9), (12, 15), (18, 9))
        paint.drawPolyline(G.QPolygonF([C.QPointF(*point) for point in points]))
    elif name == "telemetry":
        paint.drawLine(3, 17, 3, 5)
        paint.drawLine(3, 17, 21, 17)
        paint.drawPolyline(G.QPolygonF([C.QPointF(x, y) for x, y in ((5, 13), (9, 10), (12, 13), (17, 6), (21, 8))]))
    elif name == "devices":
        paint.drawRoundedRect(6, 4, 12, 12, 2, 2)
        paint.drawLine(12, 16, 12, 21)
        paint.drawLine(9, 8, 9, 11)
        paint.drawLine(15, 8, 15, 11)
    elif name in ("tests", "logs"):
        paint.drawRoundedRect(5, 4, 14, 16, 2, 2)
        for y in (8, 12, 16):
            paint.drawLine(9, y, 15, y)
    elif name == "sun":
        paint.drawEllipse(8, 8, 8, 8)
        for x1, y1, x2, y2 in ((12, 2, 12, 5), (12, 19, 12, 22),
                               (2, 12, 5, 12), (19, 12, 22, 12),
                               (5, 5, 7, 7), (17, 17, 19, 19),
                               (17, 7, 19, 5), (5, 19, 7, 17)):
            paint.drawLine(x1, y1, x2, y2)
    elif name == "moon":
        path = G.QPainterPath(C.QPointF(15, 3))
        path.cubicTo(7, 1, 2, 7, 4, 15)
        path.cubicTo(6, 22, 17, 23, 21, 15)
        path.cubicTo(13, 16, 9, 10, 15, 3)
        paint.drawPath(path)
    paint.end()
    return G.QIcon(pix)
