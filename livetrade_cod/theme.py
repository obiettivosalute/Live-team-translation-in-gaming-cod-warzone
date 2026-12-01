"""Aspetto dell'interfaccia: una radio da campo degli anni Quaranta. Lamiera verde oliva, targhette a
stampino, interruttori a levetta, strumento a lancetta, spia.

Tutto e' disegnato a codice ed e' originale del progetto: nessun logo, personaggio, carattere o
grafica di giochi esistenti.
"""
from __future__ import annotations

import math
import os
import random
import tempfile

from PySide6 import QtCore, QtGui, QtWidgets

OLIVE, OLIVE_DARK, PLATE, FIELD = "#4d5535", "#363c25", "#2a2f1d", "#1d2115"
EDGE, CREAM, MUTED, BRASS = "#6f7754", "#ece3c6", "#b9b292", "#d9a53c"
LAMP, RED, WARN, INK = "#8be24f", "#cc432c", "#e8a23a", "#1a1c12"
TEXT, ACCENT, ACCENT_DARK, DANGER = CREAM, BRASS, INK, RED


def head_font() -> str:
    """Carattere a stampino se il PC ce l'ha, altrimenti un condensato di sistema."""
    families = set(QtGui.QFontDatabase.families())
    return "'Stencil'" if "Stencil" in families else "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI Semibold'"


def qss() -> str:
    head = head_font()
    label = "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI Semibold', 'Segoe UI'"
    return f"""
* {{ font-family: 'Segoe UI'; font-size: 13px; color: {CREAM}; }}
QMainWindow, QDialog {{ background: {OLIVE_DARK}; }}
QWidget#page {{ background: transparent; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-family: {head}; font-size: 28px; letter-spacing: 3px; color: {CREAM}; }}
QLabel#tagline {{ font-family: {label}; font-size: 12px; letter-spacing: 3px; color: {BRASS}; }}
QLabel#note {{ color: {MUTED}; font-size: 12px; }}
QLabel#status {{ font-family: {label}; font-size: 14px; letter-spacing: 2px; color: {MUTED}; }}
QLabel#status[state="live"] {{ color: {LAMP}; }}
QLabel#status[state="busy"] {{ color: {WARN}; }}
QFrame#banner {{ background: {CREAM}; border: 2px solid {INK}; border-radius: 4px; }}
QFrame#banner QLabel {{ color: {INK}; font-weight: 600; }}
QFrame#header {{ background: {PLATE}; border: 1px solid {INK}; border-bottom: 3px solid {BRASS}; }}
QGroupBox {{ background: rgba(26, 29, 18, 150); border: 1px solid {INK}; border-top: 1px solid {EDGE};
            border-radius: 4px; margin-top: 24px; padding: 10px 10px 8px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 2px; top: 3px; padding: 1px 8px; font-family: {head};
                   font-size: 13px; letter-spacing: 2px; color: {INK}; background: {CREAM}; border-radius: 2px; }}
QCheckBox::indicator, QGroupBox::indicator {{ width: 34px; height: 18px; image: url(:off); }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked {{ image: url(:on); }}
QCheckBox::indicator:disabled {{ image: url(:dis); }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 9px; border: 2px solid {INK}; background: {FIELD}; }}
QRadioButton::indicator:checked {{ background: {BRASS}; border: 2px solid {CREAM}; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: #7c7f66; }}
QComboBox, QSpinBox, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{ background: {FIELD};
            border: 1px solid {INK}; border-bottom: 1px solid {EDGE}; border-radius: 3px; padding: 4px 6px;
            selection-background-color: {BRASS}; selection-color: {INK}; }}
QComboBox:hover, QSpinBox:hover {{ border-color: {BRASS}; }}
QComboBox:disabled, QSpinBox:disabled {{ color: #7c7f66; background: #2a2e1f; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {BRASS}; outline: none; }}
QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #5b6340, stop:1 #3a4027);
              border: 1px solid {INK}; border-top: 1px solid {EDGE}; border-radius: 4px; padding: 7px 14px;
              font-family: {label}; font-size: 13px; letter-spacing: 1px; }}
QPushButton:hover {{ border-color: {BRASS}; color: {BRASS}; }}
QPushButton:pressed {{ background: #2f3420; }}
QPushButton:disabled {{ color: #7c7f66; }}
QPushButton#go {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #ecbb55, stop:1 #b9831f);
                 color: {INK}; border: 2px solid {INK}; border-radius: 6px; font-family: {head}; font-size: 20px;
                 letter-spacing: 6px; padding: 10px; }}
QPushButton#go:hover {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #f6cf78, stop:1 #c8922a); color: {INK}; }}
QPushButton#go[running="true"] {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #de5a43, stop:1 #9c2a18);
                 color: {CREAM}; }}
QPushButton#go:disabled {{ background: #55593f; color: {MUTED}; }}
QTabWidget::pane {{ border: none; border-top: 2px solid {INK}; background: transparent; }}
QTabBar::tab {{ background: {PLATE}; color: {MUTED}; padding: 8px 22px; margin-right: 3px; font-family: {head};
               font-size: 14px; letter-spacing: 2px; border: 1px solid {INK}; border-bottom: none;
               border-top-left-radius: 5px; border-top-right-radius: 5px; }}
QTabBar::tab:selected {{ background: {CREAM}; color: {INK}; }}
QTabBar::tab:hover:!selected {{ color: {BRASS}; }}
QPlainTextEdit#log {{ background: #10130b; color: #a9d67c; font-family: 'Cascadia Mono', 'Consolas'; font-size: 12px;
                     border: 2px solid {INK}; }}
QHeaderView::section {{ background: {PLATE}; color: {BRASS}; border: none; border-bottom: 1px solid {INK};
                       padding: 6px; font-family: {label}; letter-spacing: 1px; }}
QTableWidget {{ gridline-color: #3a3f2a; alternate-background-color: #252a1a; }}
QListWidget::item {{ padding: 6px; }}
QListWidget::item:selected {{ background: {BRASS}; color: {INK}; }}
QScrollBar:vertical {{ background: {PLATE}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {EDGE}; min-height: 24px; border-radius: 3px; }}
QScrollBar:horizontal {{ background: {PLATE}; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {EDGE}; min-width: 24px; border-radius: 3px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QToolTip {{ background: {CREAM}; color: {INK}; border: 1px solid {INK}; }}
QMessageBox {{ background: {OLIVE_DARK}; }}
"""


def _painter(pm: QtGui.QPixmap) -> QtGui.QPainter:
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    return p


def _switch(on: bool, enabled: bool = True) -> QtGui.QPixmap:
    """Interruttore a levetta, visto dall'alto."""
    pm = QtGui.QPixmap(34, 18)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = _painter(pm)
    p.setPen(QtGui.QPen(QtGui.QColor(INK), 1.2))
    p.setBrush(QtGui.QColor("#4f7a2c" if on and enabled else FIELD))
    p.drawRoundedRect(QtCore.QRectF(1, 3, 32, 12), 6, 6)
    knob = QtGui.QRadialGradient(QtCore.QPointF(24 if on else 10, 7), 9)
    knob.setColorAt(0, QtGui.QColor("#fff7dc" if enabled else "#8d8f78"))
    knob.setColorAt(1, QtGui.QColor((BRASS if on else "#a9a388") if enabled else "#66684f"))
    p.setBrush(knob)
    p.drawEllipse(QtCore.QPointF(25 if on else 9, 9), 7.5, 7.5)
    p.end()
    return pm


def emblem(size: int = 96) -> QtGui.QPixmap:
    """Stemma del programma: un marconista con elmetto e cuffie. Figura generica, disegnata a codice."""
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = _painter(pm)
    p.scale(size / 100, size / 100)
    badge = QtGui.QPainterPath()
    badge.addEllipse(QtCore.QRectF(5, 5, 90, 90))
    p.fillPath(badge, QtGui.QColor(PLATE))
    p.setClipPath(badge)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(OLIVE))                                   # spalle
    p.drawEllipse(QtCore.QRectF(14, 70, 72, 50))
    p.setBrush(QtGui.QColor("#cdbf99"))                               # volto
    p.drawRoundedRect(QtCore.QRectF(34, 40, 32, 34), 13, 13)
    p.setBrush(QtGui.QColor(CREAM))                                   # elmetto
    p.drawChord(QtCore.QRectF(25, 18, 50, 46), 0, 180 * 16)
    p.drawRoundedRect(QtCore.QRectF(21, 39, 58, 6), 3, 3)
    p.setBrush(QtGui.QColor(INK))                                     # ombra sotto la tesa
    p.drawRect(QtCore.QRectF(34, 45, 32, 4))
    p.setBrush(QtGui.QColor(BRASS))                                   # cuffie e microfono
    p.drawRoundedRect(QtCore.QRectF(27, 47, 10, 19), 4, 4)
    p.drawRoundedRect(QtCore.QRectF(63, 47, 10, 19), 4, 4)
    p.setPen(QtGui.QPen(QtGui.QColor(BRASS), 2.6, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap))
    p.drawLine(QtCore.QPointF(32, 65), QtCore.QPointF(44, 72))
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.drawEllipse(QtCore.QPointF(47, 72), 3.6, 3.6)
    p.setClipping(False)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.setPen(QtGui.QPen(QtGui.QColor(BRASS), 4))
    p.drawEllipse(QtCore.QRectF(5, 5, 90, 90))
    p.end()
    return pm


def app_icon(size: int = 128) -> QtGui.QIcon:
    return QtGui.QIcon(emblem(size))


class Chassis(QtWidgets.QWidget):
    """Il telaio della radio: lamiera verniciata con una vite per angolo."""

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        grad = QtGui.QLinearGradient(0, 0, 0, h)
        grad.setColorAt(0, QtGui.QColor(OLIVE))
        grad.setColorAt(1, QtGui.QColor(OLIVE_DARK))
        p.fillRect(self.rect(), grad)
        p.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 7), 1))      # vernice stesa a pennello
        for y in range(0, h, 4):
            p.drawLine(0, y, w, y)
        p.setPen(QtGui.QPen(QtGui.QColor(INK), 2))
        p.drawRect(1, 1, w - 2, h - 2)
        for cx, cy in ((11, h - 11), (w - 11, h - 11)):
            g = QtGui.QRadialGradient(cx - 1.5, cy - 1.5, 7)
            g.setColorAt(0, QtGui.QColor("#c9c4a8"))
            g.setColorAt(1, QtGui.QColor("#5c5d49"))
            p.setPen(QtGui.QPen(QtGui.QColor(INK), 1))
            p.setBrush(g)
            p.drawEllipse(QtCore.QPointF(cx, cy), 5, 5)
            p.setPen(QtGui.QPen(QtGui.QColor(INK), 1.4))
            p.drawLine(QtCore.QPointF(cx - 3, cy + 2), QtCore.QPointF(cx + 3, cy - 2))


class Lamp(QtWidgets.QWidget):
    """Spia: spenta, ambra (in preparazione), verde (in ascolto)."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(26, 26)
        self._color = None

    def set_state(self, state: str) -> None:
        self._color = {"live": LAMP, "busy": WARN}.get(state)
        self.update()

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        c = QtCore.QPointF(13, 13)
        if self._color:
            glow = QtGui.QRadialGradient(c, 13)
            halo = QtGui.QColor(self._color)
            halo.setAlpha(120)
            glow.setColorAt(0.3, halo)
            glow.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
            p.setPen(QtCore.Qt.PenStyle.NoPen)
            p.setBrush(glow)
            p.drawEllipse(c, 13, 13)
        p.setPen(QtGui.QPen(QtGui.QColor(INK), 2))
        p.setBrush(QtGui.QColor("#8a8d76"))
        p.drawEllipse(c, 9, 9)                                        # ghiera
        lens = QtGui.QRadialGradient(QtCore.QPointF(11, 10.5), 7)
        lens.setColorAt(0, QtGui.QColor("#ffffff" if self._color else "#6c6e5c"))
        lens.setColorAt(0.35, QtGui.QColor(self._color or "#3d3f33"))
        lens.setColorAt(1, QtGui.QColor(self._color or "#26281f").darker(170 if self._color else 100))
        p.setPen(QtGui.QPen(QtGui.QColor(INK), 1))
        p.setBrush(lens)
        p.drawEllipse(c, 6, 6)


class VuMeter(QtWidgets.QWidget):
    """Strumento a lancetta. Si muove quando arriva una frase: e' un indicatore di attivita', non una misura."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(150, 62)
        self._level = 0.0
        self._target = 0.0
        self._active = False
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self._timer.start(40)
        else:
            self._target = 0.0

    def kick(self, amount: float = 1.0) -> None:
        self._target = max(self._target, min(1.0, amount))

    def _tick(self) -> None:
        floor = 0.08 + random.random() * 0.05 if self._active else 0.0
        self._target = max(floor, self._target * 0.93)
        self._level += (self._target - self._level) * 0.35
        if not self._active and self._level < 0.005:
            self._level = 0.0
            self._timer.stop()
        self.update()

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QtGui.QPen(QtGui.QColor(INK), 2))
        face = QtGui.QLinearGradient(0, 0, 0, h)
        face.setColorAt(0, QtGui.QColor("#f3ebcf"))
        face.setColorAt(1, QtGui.QColor("#d8cda6"))
        p.setBrush(face)
        p.drawRoundedRect(QtCore.QRectF(1, 1, w - 2, h - 2), 5, 5)
        p.setClipRect(QtCore.QRectF(3, 3, w - 6, h - 6))
        pivot = QtCore.QPointF(w / 2, h + 26)
        radius = h + 6

        def at(frac: float, r: float) -> QtCore.QPointF:
            a = math.radians(-38 + 76 * frac)
            return QtCore.QPointF(pivot.x() + r * math.sin(a), pivot.y() - r * math.cos(a))

        for i in range(11):
            frac = i / 10
            p.setPen(QtGui.QPen(QtGui.QColor(RED if i >= 8 else INK), 2 if i % 5 == 0 else 1.2))
            p.drawLine(at(frac, radius), at(frac, radius - (9 if i % 5 == 0 else 5)))
        font = QtGui.QFont("Bahnschrift", 7)
        font.setBold(True)
        p.setFont(font)
        p.setPen(QtGui.QColor(INK))
        p.drawText(QtCore.QRectF(0, h - 19, w, 12), QtCore.Qt.AlignmentFlag.AlignHCenter, "SEGNALE")
        p.setPen(QtGui.QPen(QtGui.QColor("#7a1d10"), 1.8, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap))
        p.drawLine(at(self._level, 30), at(self._level, radius - 2))


def apply(app) -> None:
    files = {}
    for name, pm in (("off", _switch(False)), ("on", _switch(True)), ("dis", _switch(False, enabled=False))):
        path = os.path.join(tempfile.gettempdir(), f"livetrade_cod_{name}.png")   # il foglio di stile vuole dei file
        pm.save(path)
        files[name] = path.replace(os.sep, "/")
    sheet = qss()
    for name, path in files.items():
        sheet = sheet.replace(f"url(:{name})", f"url({path})")
    app.setStyle("Fusion")
    app.setStyleSheet(sheet)
    app.setWindowIcon(app_icon())
