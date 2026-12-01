"""Aspetto dell'interfaccia: scuro, da sala operativa. Colori e disegni sono originali del progetto:
nessun logo, carattere o grafica di giochi esistenti."""
from __future__ import annotations

from PySide6 import QtCore, QtGui

BG, PANEL, FIELD, LINE = "#0d1113", "#151b1e", "#1c2428", "#2b363b"
TEXT, MUTED, ACCENT, ACCENT_DARK, WARN, DANGER = "#e6ecee", "#8b9aa0", "#a3e635", "#0f1a04", "#f2a900", "#ef4444"
HEAD_FONT = "'Bahnschrift SemiCondensed', 'Bahnschrift', 'Segoe UI Semibold', 'Segoe UI'"

QSS = f"""
* {{ font-family: 'Segoe UI'; font-size: 13px; color: {TEXT}; }}
QMainWindow, QDialog, QWidget#page {{ background: {BG}; }}
QLabel#brand {{ font-family: {HEAD_FONT}; font-size: 26px; font-weight: 700; letter-spacing: 4px; color: {TEXT}; }}
QLabel#tagline {{ font-family: {HEAD_FONT}; font-size: 12px; letter-spacing: 2px; color: {MUTED}; }}
QLabel#note {{ color: {MUTED}; font-size: 12px; }}
QLabel#status {{ font-family: {HEAD_FONT}; font-size: 14px; letter-spacing: 2px; color: {MUTED}; }}
QLabel#status[state="live"] {{ color: {ACCENT}; }}
QLabel#status[state="busy"] {{ color: {WARN}; }}
QFrame#header {{ background: {PANEL}; border: none; border-bottom: 2px solid {ACCENT}; }}
QGroupBox {{ background: {PANEL}; border: 1px solid {LINE}; border-left: 3px solid {ACCENT}; border-radius: 2px;
            margin-top: 22px; padding: 10px 10px 8px 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 0px; top: 2px; padding: 0 4px; font-family: {HEAD_FONT};
                   font-size: 13px; font-weight: 600; letter-spacing: 2px; color: {MUTED}; }}
QGroupBox::indicator, QCheckBox::indicator, QRadioButton::indicator {{ width: 15px; height: 15px;
            border: 1px solid #4a5a61; background: {FIELD}; }}
QRadioButton::indicator {{ border-radius: 8px; }}
QGroupBox::indicator:checked, QCheckBox::indicator:checked, QRadioButton::indicator:checked {{
            background: {ACCENT}; border: 1px solid {ACCENT}; }}
QCheckBox::indicator:checked, QGroupBox::indicator:checked {{ image: url(:tick); }}
QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled {{ color: #56646a; }}
QComboBox, QSpinBox, QPlainTextEdit, QTextBrowser, QListWidget, QTableWidget {{ background: {FIELD};
            border: 1px solid {LINE}; border-radius: 2px; padding: 4px 6px; selection-background-color: {ACCENT};
            selection-color: {ACCENT_DARK}; }}
QComboBox:hover, QSpinBox:hover {{ border-color: {ACCENT}; }}
QComboBox:disabled, QSpinBox:disabled {{ color: #56646a; background: #151b1e; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {FIELD}; border: 1px solid {ACCENT}; outline: none; }}
QPushButton {{ background: {FIELD}; border: 1px solid {LINE}; border-radius: 2px; padding: 7px 14px;
              font-family: {HEAD_FONT}; font-size: 13px; letter-spacing: 1px; }}
QPushButton:hover {{ border-color: {ACCENT}; color: {ACCENT}; }}
QPushButton:disabled {{ color: #56646a; }}
QPushButton#go {{ background: {ACCENT}; color: {ACCENT_DARK}; border: none; font-size: 18px; font-weight: 700;
                 letter-spacing: 5px; padding: 10px; }}
QPushButton#go:hover {{ background: #bef264; color: {ACCENT_DARK}; }}
QPushButton#go[running="true"] {{ background: {DANGER}; color: white; }}
QPushButton#go:disabled {{ background: #3a444a; color: {MUTED}; }}
QTabWidget::pane {{ border: none; border-top: 1px solid {LINE}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 9px 22px; font-family: {HEAD_FONT}; font-size: 14px;
               letter-spacing: 2px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {ACCENT}; }}
QPlainTextEdit#log {{ background: #090c0d; color: #9fb0b6; font-family: 'Cascadia Mono', 'Consolas'; font-size: 12px; }}
QHeaderView::section {{ background: {PANEL}; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
                       padding: 6px; font-family: {HEAD_FONT}; letter-spacing: 1px; }}
QTableWidget {{ gridline-color: {LINE}; alternate-background-color: #192124; }}
QListWidget::item {{ padding: 6px; }}
QListWidget::item:selected {{ background: {ACCENT}; color: {ACCENT_DARK}; }}
QScrollBar:vertical {{ background: {BG}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {LINE}; min-height: 24px; }}
QScrollBar:horizontal {{ background: {BG}; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {LINE}; min-width: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {ACCENT}; }}
QMessageBox {{ background: {PANEL}; }}
"""


def _tick() -> QtGui.QPixmap:
    pm = QtGui.QPixmap(15, 15)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(ACCENT_DARK), 2.2))
    p.drawPolyline([QtCore.QPointF(3.2, 7.8), QtCore.QPointF(6.3, 10.8), QtCore.QPointF(11.8, 4.4)])
    p.end()
    return pm


def app_icon(size: int = 128) -> QtGui.QIcon:
    """Icona disegnata a codice: un fumetto squadrato con un'onda sonora."""
    pm = QtGui.QPixmap(size, size)
    pm.fill(QtCore.Qt.GlobalColor.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    u = size / 16
    p.setPen(QtCore.Qt.PenStyle.NoPen)
    p.setBrush(QtGui.QColor(BG))
    p.drawRect(QtCore.QRectF(0, 0, size, size))
    p.setBrush(QtGui.QColor(ACCENT))
    p.drawPolygon([QtCore.QPointF(2 * u, 3 * u), QtCore.QPointF(14 * u, 3 * u), QtCore.QPointF(14 * u, 11 * u),
                   QtCore.QPointF(8 * u, 11 * u), QtCore.QPointF(5 * u, 14 * u), QtCore.QPointF(5 * u, 11 * u),
                   QtCore.QPointF(2 * u, 11 * u)])
    p.setBrush(QtGui.QColor(ACCENT_DARK))
    for i, h in enumerate((2, 4.5, 3, 5.5, 2.5)):
        p.drawRect(QtCore.QRectF((4 + i * 1.8) * u, (7 - h / 2) * u, 1.0 * u, h * u))
    p.end()
    return QtGui.QIcon(pm)


def apply(app) -> None:
    import os
    import tempfile

    tick = os.path.join(tempfile.gettempdir(), "livetrad_tick.png")   # il foglio di stile vuole un file
    _tick().save(tick)
    app.setStyle("Fusion")
    app.setStyleSheet(QSS.replace("url(:tick)", f"url({tick.replace(os.sep, '/')})"))
    app.setWindowIcon(app_icon())
