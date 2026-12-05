"""Overlay dei sottotitoli: finestra senza bordi, sempre in primo piano, trasparente ai clic.

Funziona sopra un gioco in modalita' "finestra senza bordi" (borderless). In schermo intero
esclusivo Windows non disegna altre finestre sopra il gioco.
"""
from __future__ import annotations

import html
import sys
import time

from PySide6 import QtCore, QtGui, QtWidgets

from .config import OverlayConfig
from .events import Subtitle

_COLORS = {"ok": "#ffffff", "term": "#ffffff", "corrected": "#9fe8ff", "uncertain": "#ffb347"}


def _source_html(sub: Subtitle) -> str:
    parts = []
    for w in sub.words:
        text = html.escape(w.text) + ("?" if w.status == "uncertain" else "")
        parts.append(f'<span style="color:{_COLORS.get(w.status, "#fff")}">{text}</span>')
    return " ".join(parts)


class OverlayWindow(QtWidgets.QWidget):
    subtitle = QtCore.Signal(object)
    _PAD_H, _PAD_V = 12, 5

    def __init__(self, cfg: OverlayConfig) -> None:
        super().__init__()
        self.cfg = cfg
        self._lines: list[tuple[int, float, str, bool]] = []  # uid, scadenza, html, finale
        flags = (QtCore.Qt.WindowType.FramelessWindowHint | QtCore.Qt.WindowType.WindowStaysOnTopHint
                 | QtCore.Qt.WindowType.Tool | QtCore.Qt.WindowType.WindowTransparentForInput
                 | QtCore.Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setWindowFlags(flags)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.label = QtWidgets.QLabel(self)
        self.label.setTextFormat(QtCore.Qt.TextFormat.RichText)
        self.label.setWordWrap(True)
        self.label.setAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignBottom)
        font = QtGui.QFont("Segoe UI")
        font.setPixelSize(cfg.font_px)
        font.setWeight(QtGui.QFont.Weight.DemiBold)
        self.label.setFont(font)
        self._doc = QtGui.QTextDocument()   # serve solo a misurare quanto e' largo il testo
        self._doc.setDefaultFont(font)
        self._doc.setDocumentMargin(0)
        self.label.setStyleSheet(
            f"QLabel {{ color: white; background: rgba(0,0,0,{max(0, min(255, cfg.opacity))});"
            f" border-radius: 8px; padding: {self._PAD_V}px {self._PAD_H}px; }}")
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addStretch(1)
        layout.addWidget(self.label, 0, QtCore.Qt.AlignmentFlag.AlignHCenter | QtCore.Qt.AlignmentFlag.AlignBottom)
        self.subtitle.connect(self._on_subtitle)  # consegna sul thread dell'interfaccia
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._expire)
        self._timer.start(250)
        self._top_timer = QtCore.QTimer(self)
        self._top_timer.timeout.connect(self._stay_on_top)
        self._top_timer.start(1000)
        self._place()
        self._render()

    def _stay_on_top(self) -> None:
        """Un gioco in finestra senza bordi puo' passare sopra: si riafferma il primo piano ogni secondo."""
        if sys.platform != "win32":
            return
        import ctypes

        HWND_TOPMOST, SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = -1, 0x0001, 0x0002, 0x0010
        ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(int(self.winId())), ctypes.c_void_p(HWND_TOPMOST),
                                          0, 0, 0, 0, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)

    def _place(self) -> None:
        screens = QtGui.QGuiApplication.screens()
        geo = screens[min(self.cfg.screen, len(screens) - 1)].geometry()
        w = geo.width() * self.cfg.width_pct // 100
        h = geo.height() * 35 // 100
        x = geo.x() + (geo.width() - w) // 2
        y = geo.y() + geo.height() - h - geo.height() * self.cfg.bottom_pct // 100
        self.setGeometry(x, y, w, h)
        self._width = w

    def emit(self, sub: Subtitle) -> None:
        """Chiamabile da qualsiasi thread."""
        self.subtitle.emit(sub)

    def _on_subtitle(self, sub: Subtitle) -> None:
        small = max(12, self.cfg.font_px * 6 // 10)
        main = html.escape(sub.text) if sub.translated else _source_html(sub)
        stable = sub.final or sub.part   # un pezzo del modo a flusso non cambia piu'
        body = f'<span style="color:{"#ffffff" if stable else "#b8b8b8"}">{main}</span>'
        if not stable:
            body = f"<i>{body}</i>"
        tag = f"[{sub.who} · {sub.src_lang.upper()}]" if sub.who else f"[{sub.src_lang.upper()}]"
        if self.cfg.show_latency and sub.final:
            tag += f' {sub.timings.get("total_ms", 0):.0f} ms'
        head = f'<span style="font-size:{small}px; color:#cfcfcf">{tag}'
        if sub.translated and self.cfg.show_source:   # originale in piccolo su una riga sua
            line = f'{head} {_source_html(sub)}</span><br>{body}'
        else:                                         # una riga sola per frase
            line = f"{head}</span> {body}"
        self._lines = [l for l in self._lines if l[0] != sub.uid]  # il finale sostituisce il parziale
        self._lines.append((sub.uid, time.monotonic() + self.cfg.hold_s, line, sub.final))
        self._lines = self._lines[-self.cfg.max_lines:]
        self._render()

    def _expire(self) -> None:
        now = time.monotonic()
        kept = [l for l in self._lines if l[1] > now]
        if len(kept) != len(self._lines):
            self._lines = kept
            self._render()

    def _render(self) -> None:
        if not self._lines:
            self.label.hide()
            return
        text = '<div style="line-height:115%">' + "<br>".join(l[2] for l in self._lines) + "</div>"
        # Il riquadro si stringe attorno al testo: largo quanto la riga piu' lunga, fino al massimo.
        self._doc.setHtml(text)
        self._doc.setTextWidth(self._width - 2 * self._PAD_H)
        width = min(self._width, int(self._doc.idealWidth()) + 2 * self._PAD_H + 4)
        self.label.setText(text)
        self.label.setFixedWidth(width)
        # con il ritorno a capo adjustSize() sbaglia l'altezza e taglia il testo: la si calcola per la larghezza
        self.label.setFixedHeight(self.label.heightForWidth(width))
        self.label.show()
