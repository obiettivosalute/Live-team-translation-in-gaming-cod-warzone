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
from .i18n import lang_name, t as tr

_COLORS = {"ok": "#ffffff", "term": "#ffffff", "corrected": "#9fe8ff", "uncertain": "#ffb347"}
_OWN_VOICE, _OWN_SAID, _OWN_LOST = "#9be7a0", "#9fe8ff", "#ffb347"   # tua voce vera | traduzione detta | non detta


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
        self._own: tuple[float, str] | None = None            # scadenza, html: l'ultima tua frase, su una riga a parte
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

    def _own_html(self, sub: Subtitle) -> str:
        """Senso inverso: come ti stanno sentendo i compagni. Il nome della tua lingua se passa la tua voce
        vera, la traduzione se viene detta quella. Vuoto se non c'e' niente da mostrare."""
        small = max(12, self.cfg.font_px * 6 // 10)
        you = tr("TU")
        if sub.voice in ("diretta", "ripetuta"):
            tag, color, body = f"[{you}]", _OWN_VOICE, html.escape(lang_name(sub.src_lang))
        elif sub.voice == "comando":
            tag, color, body = f"[{you}]", _OWN_SAID, html.escape(sub.text)
        elif sub.voice == "persa":
            tag, color, body = f"[{you}]", _OWN_LOST, html.escape(tr("non detta"))
        elif sub.translated:
            tag, color = f"[{you} → {(sub.tgt_lang or '?').upper()}]", _OWN_SAID
            body = html.escape(sub.text) if sub.final or sub.part else f"<i>{html.escape(sub.text)}</i>"
        else:
            return ""
        return f'<span style="font-size:{small}px; color:{color}">{tag}</span> <span style="color:{color}">{body}</span>'

    def _on_subtitle(self, sub: Subtitle) -> None:
        if sub.own:
            line = self._own_html(sub) if self.cfg.own else ""
            if line:   # una riga sola, a parte: non toglie posto ai sottotitoli dei compagni
                self._own = (time.monotonic() + self.cfg.own_hold_s, line)
                self._render()
            return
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
        own = self._own if self._own and self._own[0] > now else None
        if len(kept) != len(self._lines) or own is not self._own:
            self._lines, self._own = kept, own
            self._render()

    def _render(self) -> None:
        rows = [l[2] for l in self._lines] + ([self._own[1]] if self._own else [])
        if not rows:
            self.label.hide()
            return
        text = '<div style="line-height:115%">' + "<br>".join(rows) + "</div>"
        # Il riquadro si stringe attorno al testo: largo quanto la riga piu' lunga, fino al massimo.
        self._doc.setHtml(text)
        self._doc.setTextWidth(self._width - 2 * self._PAD_H)
        width = min(self._width, int(self._doc.idealWidth()) + 2 * self._PAD_H + 4)
        self.label.setText(text)
        self.label.setFixedWidth(width)
        # con il ritorno a capo adjustSize() sbaglia l'altezza e taglia il testo: la si calcola per la larghezza
        self.label.setFixedHeight(self.label.heightForWidth(width))
        self.label.show()
