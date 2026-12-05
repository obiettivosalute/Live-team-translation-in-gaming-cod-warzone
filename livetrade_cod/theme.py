"""Aspetto dell'interfaccia: sala operativa moderna. Fondo scuro, sfumature arancio e ciano, due illustrazioni
(un operatore con le cuffie in testata, l'equipaggiamento sul fondo) ed elementi che si muovono: scintille
nella testata, barre dell'equalizzatore, spia che pulsa.

Le due illustrazioni in `assets/` sono originali del progetto (generate apposta, figure generiche): nessun logo,
personaggio, carattere o grafica di giochi esistenti. Tutto il resto e' disegnato a codice.
"""
from __future__ import annotations

import math
import os
import random
import tempfile
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

ASSETS = Path(__file__).parent / "assets"

# Tre piani ben distinti: fondo blu ardesia, riquadri piu' chiari, campi piu' scuri del riquadro che li contiene.
BG, BG_DEEP, PANEL, FIELD = "#1a2433", "#131b28", "#2a3850", "#131a26"
EDGE, TEXT, MUTED = "#4b5d78", "#f1f5fb", "#aebbd0"
ORANGE, AMBER, CYAN = "#ff7a1a", "#ffc24d", "#2fd3ff"
LAMP, RED, WARN, INK = "#35e39b", "#ff4d5a", "#ffb02e", "#0a0c10"
ACCENT, ACCENT_DARK, DANGER = ORANGE, INK, RED


def head_font() -> str:
    return "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI Semibold', 'Segoe UI'"


def qss() -> str:
    head = head_font()
    warm = f"qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {ORANGE}, stop:1 {AMBER})"
    return f"""
* {{ font-family: 'Segoe UI'; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog {{ background: {BG}; }}
QWidget#page {{ background: transparent; }}
QLabel {{ background: transparent; }}
QLabel#brand {{ font-family: {head}; font-size: 30px; font-weight: 700; letter-spacing: 4px; color: {TEXT}; }}
QLabel#version {{ font-family: {head}; font-size: 13px; letter-spacing: 1px; color: {AMBER}; padding-bottom: 6px; }}
QLabel#tagline {{ font-family: {head}; font-size: 12px; letter-spacing: 3px; color: {AMBER}; }}
QLabel#note {{ color: {MUTED}; font-size: 12px; }}
QLabel#status {{ font-family: {head}; font-size: 14px; letter-spacing: 2px; color: {MUTED}; }}
QLabel#status[state="live"] {{ color: {LAMP}; }}
QLabel#status[state="busy"] {{ color: {WARN}; }}
QFrame#banner {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 rgba(255,122,26,60), stop:1 rgba(47,211,255,40));
                border: 1px solid {ORANGE}; border-radius: 10px; }}
QFrame#banner QLabel {{ color: {TEXT}; font-weight: 600; }}
QFrame#footer {{ background: {PANEL}; border: 1px solid {EDGE}; border-radius: 12px; }}
QFrame#footer QLabel {{ color: {TEXT}; }}
QGroupBox {{ background: rgba(42, 56, 80, 238); border: 1px solid {EDGE}; border-top: 2px solid {ORANGE};
            border-radius: 12px; margin-top: 21px; padding: 8px 10px 6px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; top: 2px; padding: 0 4px; font-family: {head};
                   font-size: 13px; font-weight: 600; letter-spacing: 2px; color: {AMBER}; }}
QCheckBox::indicator, QGroupBox::indicator {{ width: 36px; height: 20px; image: url(:off); }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked {{ image: url(:on); }}
QCheckBox::indicator:disabled {{ image: url(:dis); }}
QRadioButton::indicator {{ width: 14px; height: 14px; border-radius: 9px; border: 2px solid {EDGE}; background: {FIELD}; }}
QRadioButton::indicator:checked {{ background: {ORANGE}; border: 2px solid {AMBER}; }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: #7f8da3; }}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{
            background: {FIELD}; border: 1px solid {EDGE}; border-radius: 8px; padding: 3px 8px;
            selection-background-color: {ORANGE}; selection-color: {INK}; }}
QComboBox, QSpinBox, QDoubleSpinBox {{ min-height: 22px; }}
QComboBox:hover, QSpinBox:hover, QComboBox:focus, QSpinBox:focus {{ border-color: {ORANGE}; }}
QComboBox:disabled, QSpinBox:disabled {{ color: #7f8da3; background: #222d40; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {PANEL}; border: 1px solid {ORANGE}; outline: none; }}
QTextBrowser {{ background: {FIELD}; }}
QPushButton {{ background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #42536e, stop:1 #33415a);
              border: 1px solid {EDGE}; border-radius: 9px; padding: 7px 14px; font-family: {head}; font-size: 13px;
              letter-spacing: 1px; }}
QPushButton:hover {{ border-color: {ORANGE}; color: {AMBER}; }}
QPushButton:pressed {{ background: #26324a; }}
QPushButton:disabled {{ color: #7f8da3; }}
QPushButton#go {{ background: {warm}; color: {INK}; border: none; border-radius: 12px; font-family: {head};
                 font-size: 20px; font-weight: 700; letter-spacing: 6px; padding: 10px; }}
QPushButton#go:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff9340, stop:1 #ffd67e); color: {INK}; }}
QPushButton#go[running="true"] {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff3d57, stop:1 #ff7a1a);
                 color: {TEXT}; }}
QPushButton#go:disabled {{ background: #3a475c; color: {MUTED}; }}
QPushButton#apply {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #12b5e6, stop:1 {LAMP}); color: {INK};
                    border: none; font-weight: 700; letter-spacing: 2px; }}
QPushButton#apply:hover {{ color: {INK}; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #5fdcff, stop:1 #7ff0c0); }}
QPushButton#donate {{ background: {warm}; color: {INK}; border: none; font-weight: 700; padding: 6px 14px; }}
QPushButton#donate:hover {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #ff9340, stop:1 #ffd67e); color: {INK}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {EDGE}; background: transparent; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 9px 20px; margin-right: 4px; font-family: {head};
               font-size: 14px; font-weight: 600; letter-spacing: 2px; border: none; border-bottom: 3px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 3px solid {ORANGE}; }}
QTabBar::tab:hover:!selected {{ color: {AMBER}; }}
QPlainTextEdit#log {{ background: #0e141d; color: #9ff0c8; font-family: 'Cascadia Mono', 'Consolas';
                     font-size: 12px; border: 1px solid {EDGE}; border-radius: 10px; }}
QHeaderView::section {{ background: {PANEL}; color: {AMBER}; border: none; border-bottom: 1px solid {EDGE};
                       padding: 6px; font-family: {head}; letter-spacing: 1px; }}
QTableWidget {{ gridline-color: #2b384c; alternate-background-color: #1a2332; }}
QListWidget::item {{ padding: 6px; border-radius: 6px; }}
QListWidget::item:selected {{ background: {ORANGE}; color: {INK}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; }}
QScrollBar::handle:vertical {{ background: #5a6c88; min-height: 24px; border-radius: 4px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #5a6c88; min-width: 24px; border-radius: 4px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {ORANGE}; }}
QMenu {{ background: {PANEL}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ORANGE}; color: {INK}; }}
QMessageBox, QInputDialog {{ background: {BG}; }}
"""


def _painter(pm: QtGui.QPaintDevice) -> QtGui.QPainter:
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
    return p


def _switch(on: bool, enabled: bool = True) -> QtGui.QPixmap:
    """Interruttore a scorrimento."""
    pm = QtGui.QPixmap(36, 20)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = _painter(pm)
    track = QtGui.QLinearGradient(0, 0, 36, 0)
    if on and enabled:
        track.setColorAt(0, QtGui.QColor(ORANGE))
        track.setColorAt(1, QtGui.QColor(AMBER))
    else:
        track.setColorAt(0, QtGui.QColor("#131a26"))
        track.setColorAt(1, QtGui.QColor("#131a26"))
    p.setPen(QtGui.QPen(QtGui.QColor(EDGE if not on or not enabled else ORANGE), 1))
    p.setBrush(track)
    p.drawRoundedRect(QtCore.QRectF(1, 2, 34, 16), 8, 8)
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(("#ffffff" if on else "#b4c0d2") if enabled else "#5b6980"))
    p.drawEllipse(QtCore.QPointF(26 if on else 10, 10), 6, 6)
    p.end()
    return pm


def emblem(size: int = 96) -> QtGui.QPixmap:
    """Stemma del programma: cuffie con microfono attorno a un'onda sonora. Disegnato a codice."""
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = _painter(pm)
    p.scale(size / 100, size / 100)
    body = QtGui.QLinearGradient(0, 0, 100, 100)
    body.setColorAt(0, QtGui.QColor("#1d2735"))
    body.setColorAt(1, QtGui.QColor(BG_DEEP))
    ring = QtGui.QLinearGradient(0, 0, 100, 100)
    ring.setColorAt(0, QtGui.QColor(ORANGE))
    ring.setColorAt(1, QtGui.QColor(CYAN))
    p.setPen(QtGui.QPen(QtGui.QBrush(ring), 4))
    p.setBrush(body)
    p.drawRoundedRect(QtCore.QRectF(4, 4, 92, 92), 24, 24)
    round_cap = QtCore.Qt.PenCapStyle.RoundCap
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.setPen(QtGui.QPen(QtGui.QColor(TEXT), 6, QtCore.Qt.PenStyle.SolidLine, round_cap))
    p.drawArc(QtCore.QRectF(24, 20, 52, 56), 0, 180 * 16)             # archetto
    warm = QtGui.QLinearGradient(0, 44, 0, 72)
    warm.setColorAt(0, QtGui.QColor(AMBER))
    warm.setColorAt(1, QtGui.QColor(ORANGE))
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(warm)
    p.drawRoundedRect(QtCore.QRectF(17, 44, 14, 26), 6, 6)            # padiglioni
    p.drawRoundedRect(QtCore.QRectF(69, 44, 14, 26), 6, 6)
    p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
    p.setPen(QtGui.QPen(QtGui.QColor(AMBER), 3.4, QtCore.Qt.PenStyle.SolidLine, round_cap))
    p.drawArc(QtCore.QRectF(24, 52, 40, 30), 180 * 16, 80 * 16)       # braccetto del microfono
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(AMBER))
    p.drawEllipse(QtCore.QPointF(46, 81.5), 4, 4)
    p.setPen(QtGui.QPen(QtGui.QColor(CYAN), 4.4, QtCore.Qt.PenStyle.SolidLine, round_cap))
    for x, half in ((40, 5), (50, 11), (60, 7)):                      # onda sonora
        p.drawLine(QtCore.QPointF(x, 55 - half), QtCore.QPointF(x, 55 + half))
    p.end()
    return pm


def app_icon(size: int = 128) -> QtGui.QIcon:
    return QtGui.QIcon(emblem(size))


def _art(name: str) -> QtGui.QPixmap:
    path = ASSETS / name
    return QtGui.QPixmap(str(path)) if path.is_file() else QtGui.QPixmap()


def _faded(art: QtGui.QPixmap, width: int, height: int, left: float, top: float) -> QtGui.QPixmap:
    """L'illustrazione portata a `width` x `height`, che sfuma nel trasparente verso sinistra e verso l'alto
    (`left` e `top`: frazione della larghezza e dell'altezza entro cui la sfumatura finisce)."""
    pm = QtGui.QPixmap(max(1, width), max(1, height))
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    if art.isNull():
        return pm
    p = _painter(pm)
    p.drawPixmap(pm.rect(), art)
    p.setCompositionMode(QtGui.QPainter.CompositionMode.CompositionMode_DestinationIn)
    for grad, stop in ((QtGui.QLinearGradient(0, 0, width, 0), left), (QtGui.QLinearGradient(0, 0, 0, height), top)):
        if stop <= 0:
            continue
        grad.setColorAt(0, QtGui.QColor(0, 0, 0, 0))
        grad.setColorAt(stop, QtGui.QColor(0, 0, 0, 255))
        grad.setColorAt(1, QtGui.QColor(0, 0, 0, 255))
        p.fillRect(pm.rect(), grad)
    p.end()
    return pm


class Chassis(QtWidgets.QWidget):
    """Lo sfondo della finestra: sfumatura scura, due aloni di colore e, in basso, l'equipaggiamento."""

    def __init__(self) -> None:
        super().__init__()
        self._art = _art("gear.jpg")
        self._cache: QtGui.QPixmap | None = None

    def resizeEvent(self, event) -> None:
        self._cache = None
        super().resizeEvent(event)

    def paintEvent(self, _event) -> None:
        w, h = self.width(), self.height()
        if self._cache is None or self._cache.size() != self.size():
            self._cache = QtGui.QPixmap(self.size())
            p = _painter(self._cache)
            grad = QtGui.QLinearGradient(0, 0, 0, h)
            grad.setColorAt(0, QtGui.QColor(BG))
            grad.setColorAt(1, QtGui.QColor(BG_DEEP))
            p.fillRect(self.rect(), grad)
            if not self._art.isNull():
                ah = round(w * self._art.height() / self._art.width())
                p.setOpacity(0.30)
                p.drawPixmap(0, h - ah, _faded(self._art, w, ah, 0.42, 0.45))
                p.setOpacity(1.0)
            for cx, cy, color in ((0, h * 0.25, ORANGE), (w, h * 0.7, CYAN)):
                glow = QtGui.QRadialGradient(cx, cy, w * 0.55)
                c = QtGui.QColor(color)
                c.setAlpha(34)
                glow.setColorAt(0, c)
                glow.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
                p.fillRect(self.rect(), glow)
            p.end()
        QtGui.QPainter(self).drawPixmap(0, 0, self._cache)


class Hero(QtWidgets.QFrame):
    """Testata: l'operatore con le cuffie a destra, scintille che salgono, una luce che scorre mentre traduce."""

    ART_SPACE = 250     # larghezza da lasciare libera a destra per la figura

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("header")
        self.setFixedHeight(116)
        self._art = _art("op.jpg")
        self._cache: QtGui.QPixmap | None = None
        self._active = False
        self._phase = 0.0
        rnd = random.Random(7)
        self._sparks = [[rnd.random(), rnd.random(), 0.25 + rnd.random() * 0.75, rnd.random() * 6.28] for _ in range(22)]
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:
        self._timer.start(50)
        super().showEvent(event)

    def hideEvent(self, event) -> None:
        self._timer.stop()      # finestra nell'area di notifica: niente disegno, niente lavoro
        super().hideEvent(event)

    def set_active(self, active: bool) -> None:
        self._active = active

    def _tick(self) -> None:
        self._phase += 0.05
        for s in self._sparks:
            s[1] -= 0.004 + 0.008 * s[2]
            s[0] += math.sin(self._phase + s[3]) * 0.0012
            if s[1] < -0.05:
                s[0], s[1] = random.random(), 1.05
        self.update()

    def resizeEvent(self, event) -> None:
        self._cache = None
        super().resizeEvent(event)

    def _background(self) -> QtGui.QPixmap:
        w, h = self.width(), self.height()
        pm = QtGui.QPixmap(self.size())
        pm.fill(QtCore.Qt.GlobalColor.transparent)
        p = _painter(pm)
        clip = QtGui.QPainterPath()
        clip.addRoundedRect(QtCore.QRectF(0, 0, w, h), 14, 14)
        p.setClipPath(clip)
        base = QtGui.QLinearGradient(0, 0, w, 0)
        base.setColorAt(0, QtGui.QColor("#2c3b55"))
        base.setColorAt(1, QtGui.QColor("#0b1018"))
        p.fillRect(self.rect(), base)
        if not self._art.isNull():
            ah = round(h * 1.85)                                      # figura dal casco al microfono
            aw = round(ah * self._art.width() / self._art.height())
            p.drawPixmap(w - aw, -round(ah * 0.02), _faded(self._art, aw, ah, 0.5, 0))
        line = QtGui.QLinearGradient(0, 0, w, 0)
        line.setColorAt(0, QtGui.QColor(ORANGE))
        line.setColorAt(0.6, QtGui.QColor(AMBER))
        line.setColorAt(1, QtGui.QColor(CYAN))
        p.fillRect(QtCore.QRectF(0, h - 3, w, 3), line)
        p.setClipping(False)
        p.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        p.setPen(QtGui.QPen(QtGui.QColor(EDGE), 1))
        p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1, h - 1), 14, 14)
        p.end()
        return pm

    def paintEvent(self, _event) -> None:
        if self._cache is None or self._cache.size() != self.size():
            self._cache = self._background()
        w, h = self.width(), self.height()
        p = _painter(self)
        p.drawPixmap(0, 0, self._cache)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        for x, y, size, seed in self._sparks:
            c = QtGui.QColor(AMBER if seed > 3 else ORANGE)
            c.setAlpha(int(150 * size * max(0.0, min(1.0, y * 1.6))))
            p.setBrush(c)
            p.drawEllipse(QtCore.QPointF(w * (0.35 + 0.65 * x), h * y), 0.8 + size, 0.8 + size)
        if self._active:                                              # luce che scorre lungo la riga in basso
            x = (self._phase * 0.22 % 1.3 - 0.15) * w
            sweep = QtGui.QLinearGradient(x - 90, 0, x + 90, 0)
            sweep.setColorAt(0, QtGui.QColor(255, 255, 255, 0))
            sweep.setColorAt(0.5, QtGui.QColor(255, 255, 255, 230))
            sweep.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
            p.fillRect(QtCore.QRectF(x - 90, h - 3, 180, 3), sweep)


class Lamp(QtWidgets.QWidget):
    """Spia: spenta, ambra (in preparazione), verde (in ascolto). Accesa, pulsa."""

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(26, 26)
        self._color = None
        self._phase = 0.0
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_state(self, state: str) -> None:
        self._color = {"live": LAMP, "busy": WARN}.get(state)
        if self._color:
            self._timer.start(60)
        else:
            self._timer.stop()
        self.update()

    def _tick(self) -> None:
        self._phase += 0.16
        if self.isVisible():
            self.update()

    def paintEvent(self, _event) -> None:
        p = _painter(self)
        c = QtCore.QPointF(13, 13)
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        if self._color:
            pulse = 0.5 + 0.5 * math.sin(self._phase)
            glow = QtGui.QRadialGradient(c, 13)
            halo = QtGui.QColor(self._color)
            halo.setAlpha(int(70 + 110 * pulse))
            glow.setColorAt(0.25, halo)
            glow.setColorAt(1, QtGui.QColor(0, 0, 0, 0))
            p.setBrush(glow)
            p.drawEllipse(c, 13, 13)
        p.setBrush(QtGui.QColor(self._color or "#62728c"))
        p.drawEllipse(c, 5.5, 5.5)
        p.setBrush(QtGui.QColor(255, 255, 255, 150 if self._color else 40))
        p.drawEllipse(QtCore.QPointF(11.5, 11.5), 1.8, 1.8)


class VuMeter(QtWidgets.QWidget):
    """Equalizzatore a barre. Si muove quando arriva una frase: e' un indicatore di attivita', non una misura."""

    BARS = 16

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(150, 56)
        self._level = 0.0
        self._target = 0.0
        self._active = False
        self._bars = [0.0] * self.BARS
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_active(self, active: bool) -> None:
        self._active = active
        if active:
            self._timer.start(45)
        else:
            self._target = 0.0

    def kick(self, amount: float = 1.0) -> None:
        self._target = max(self._target, min(1.0, amount))

    def _tick(self) -> None:
        floor = 0.07 if self._active else 0.0
        self._target = max(floor, self._target * 0.93)
        self._level += (self._target - self._level) * 0.35
        for i in range(self.BARS):
            shape = 0.55 + 0.45 * math.sin(i * 0.9 + self._level * 3)
            want = self._level * shape * (0.55 + random.random() * 0.6)
            self._bars[i] += (want - self._bars[i]) * 0.45
        if not self._active and self._level < 0.005:
            self._level = 0.0
            self._bars = [0.0] * self.BARS
            self._timer.stop()
        if self.isVisible():
            self.update()

    def paintEvent(self, _event) -> None:
        p = _painter(self)
        w, h = self.width(), self.height()
        p.setPen(QtGui.QPen(QtGui.QColor(EDGE), 1))
        p.setBrush(QtGui.QColor(8, 11, 16, 190))
        p.drawRoundedRect(QtCore.QRectF(0.5, 0.5, w - 1, h - 1), 10, 10)
        grad = QtGui.QLinearGradient(0, h - 8, 0, 8)
        grad.setColorAt(0, QtGui.QColor(CYAN))
        grad.setColorAt(0.6, QtGui.QColor(AMBER))
        grad.setColorAt(1, QtGui.QColor(ORANGE))
        p.setPen(QtCore.Qt.PenStyle.NoPen)
        step = (w - 20) / self.BARS
        for i, level in enumerate(self._bars):
            x = 10 + i * step
            p.setBrush(QtGui.QColor(255, 255, 255, 18))
            p.drawRoundedRect(QtCore.QRectF(x, 8, step - 3, h - 16), 2, 2)
            bar = max(2.0, (h - 16) * min(1.0, level))
            p.setBrush(grad)
            p.drawRoundedRect(QtCore.QRectF(x, h - 8 - bar, step - 3, bar), 2, 2)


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
