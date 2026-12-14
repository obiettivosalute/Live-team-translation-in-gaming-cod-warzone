"""Interfaccia grafica: scelta delle opzioni, avvio e arresto, registro, privacy.

La traduzione gira in un processo a parte (lo stesso comando `python -m livetrade_cod run` che si usa da
terminale): se si blocca, l'interfaccia resta viva, e cio' che funziona da terminale funziona qui.

Le scritte seguono «la tua lingua» (vedi i18n.py): cambiandola l'interfaccia viene ricostruita.
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from . import __version__, i18n, theme
from .config import load_config
from . import helptext
from .i18n import lang_name, t

SETTINGS_FILE = "impostazioni.json"
INSTANCE_NAME = "livetrade-cod-interfaccia"   # una sola interfaccia aperta per utente
LANG_CODES = ["en", "it", "es", "fr", "de", "pt", "pl", "ru", "nl", "tr"]
VOICE_LANGS = ["it", "en", "es", "fr", "pt"]   # lingue per cui Kokoro ha una voce
UPDATE_EVERY_H = 6       # a programma lasciato aperto: ogni quante ore si ricontrolla se c'e' una versione nuova
UPDATE_TICK_MIN = 30     # ogni quanto si guarda se quelle ore sono passate (sull'ora vera: regge la sospensione del PC)
DEFAULTS = {
    "first_run_done": False, "mode": "dedicata", "capture": "", "voice_out": "", "languages": ["es", "it", "fr", "de"],
    "target": "en", "asr": "whisper", "overlay": True, "show_source": False, "latency": False, "speak": True,
    "passthrough": True, "mic_on": False, "mic": "", "mic_target": "diretta", "mic_output": "CABLE Input",
    "silence_ms": 400, "share": False, "stream": False, "speakers": False, "close_to_tray": True,
    "close_asked": False,   # falso: alla chiusura della finestra si chiede se restare attivi in background
    "own_subs": True,       # nei sottotitoli, una riga a parte dice come ti sentono i compagni
}

SHARE_TEXT = (
    "Il registro delle frasi resta sempre sul tuo PC. Con questa spunta, alla fine di ogni sessione viene inviato "
    "a chi mantiene il progetto il solo testo: frase riconosciuta, traduzione, lingua, quante volte è comparsa e "
    "quanto il riconoscitore ne era sicuro. Serve a far crescere il frasario e a correggere le traduzioni "
    "sbagliate.\n\nNon vengono inviati audio, orari, nomi dei dispositivi o dati del PC. Attenzione: sono "
    "trascrizioni di ciò che dicono anche i tuoi compagni, che non sanno di essere trascritti. Puoi vedere prima "
    "cosa partirebbe e togliere la spunta quando vuoi.")
LANG_NOTE = (
    "Tutto viene tradotto verso la tua lingua; chi la parla già non viene tradotto e lo senti com'è. Meno lingue "
    "dei compagni = riconoscimento più sicuro. La traduzione a voce esiste per italiano, inglese, spagnolo, "
    "francese e portoghese; per le altre restano i sottotitoli.")


def load_settings(path: str = SETTINGS_FILE) -> dict:
    data = dict(DEFAULTS)
    try:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return data


def save_settings(data: dict, path: str = SETTINGS_FILE) -> None:
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def teammate_languages(s: dict) -> list[str]:
    """Lingue dei compagni scelte, senza la propria (che nell'elenco non compare nemmeno)."""
    return [c for c in dict.fromkeys(s["languages"]) if c != s["target"]]


def build_args(s: dict, config_file: str | None = None) -> list[str]:
    """Argomenti di `python -m livetrade_cod run` che corrispondono alle scelte fatte nell'interfaccia."""
    # La propria lingua e' sempre tra quelle attese: chi la parla viene riconosciuto e lasciato passare.
    langs = teammate_languages(s) + [s["target"]]
    args = ["-m", "livetrade_cod", "run", "--stop-on-stdin", "--languages", ",".join(langs), "--target", s["target"],
            "--asr", s["asr"], "--silence-ms", str(int(s["silence_ms"]))]
    if config_file:
        args += ["--config", config_file]
    if s.get("stream"):
        args += ["--mode", "flusso"]
    if s.get("speakers"):
        args.append("--speakers")
    if s["mode"] == "dedicata" and s["capture"]:
        args += ["--device", s["capture"]]
    if not s["overlay"]:
        args.append("--no-overlay")
    if s["show_source"]:
        args.append("--show-source")
    if s["latency"]:
        args.append("--show-latency")
    if s["speak"] and s["target"] in VOICE_LANGS:   # senza una voce per la tua lingua restano i sottotitoli
        args.append("--speak")
        if s["voice_out"]:
            args += ["--speak-device", s["voice_out"]]
        if s["passthrough"] and s["mode"] == "dedicata":
            args.append("--passthrough")   # sulla linea generale l'originale lo senti gia'
    if s["mic_on"] and s["mic_target"] != s["target"]:
        direct = s["mic_target"] == "diretta"    # auto, e in piu' la voce vera con chi parla la tua lingua
        args += ["--mic", s["mic"] or "predefinito", "--mic-language", s["target"],
                 "--mic-target", "auto" if direct else s["mic_target"], "--mic-output", s["mic_output"]]
        if direct:
            args.append("--mic-direct")
        if not s.get("own_subs", True):
            args.append("--no-own-subtitles")
    return args


def audio_devices() -> dict:
    """Uscite, microfoni e linee candidate per la chat vocale. Vuoto se la scheda audio non risponde."""
    try:
        import soundcard as sc

        from .audio import rank_voice_lines

        default = sc.default_speaker().name
        outputs = [s.name for s in sc.all_speakers()]
        mics = [m.name for m in sc.all_microphones(include_loopback=False)]
        return {"default": default, "outputs": outputs, "mics": mics, "lines": rank_voice_lines(outputs, default)}
    except Exception as exc:   # nessuna scheda audio, driver in errore
        return {"default": "", "outputs": [], "mics": [], "lines": [], "error": str(exc)}


def _combo(items: list[tuple[str, str]], current: str) -> QtWidgets.QComboBox:
    box = QtWidgets.QComboBox()
    for value, label in items:
        box.addItem(label, value)
    if current and box.findData(current) < 0:
        box.addItem(f"{current} {t('(non collegato)')}", current)
    box.setCurrentIndex(max(0, box.findData(current)))
    return box


def _note(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("note")
    return label


def _clear(layout: QtWidgets.QLayout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            _clear(item.layout())


class CableInstaller(QtWidgets.QWidget):
    """Pulsante che installa VB-CABLE (linea dedicata e microfono virtuale) per chi non ce l'ha."""

    finished = QtCore.Signal(bool, str)

    def __init__(self, reason: str) -> None:
        super().__init__()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.button = QtWidgets.QPushButton(t("Installa la linea dedicata (VB-CABLE)"))
        self.note = _note(reason)
        lay.addWidget(self.note)
        lay.addWidget(self.button, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.button.clicked.connect(self._ask)
        self.finished.connect(self._done)

    def _ask(self) -> None:
        ask = QtWidgets.QMessageBox.question(self, "livetrade-cod", t(
            "VB-CABLE è un driver audio gratuito di VB-Audio. Viene scaricato dal sito ufficiale (vb-audio.com) e "
            "installato dal suo installatore: Windows chiederà la conferma da amministratore. Vuoi procedere?"))
        if ask != QtWidgets.QMessageBox.StandardButton.Yes:
            return
        self.button.setEnabled(False)
        self.note.setText(t("Scarico VB-CABLE dal sito ufficiale…"))

        def work() -> None:
            from . import cable
            try:
                self.finished.emit(True, str(cable.download()))
            except Exception as exc:
                self.finished.emit(False, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _done(self, ok: bool, text: str) -> None:
        from . import cable

        if ok:
            try:
                cable.launch(Path(text))
            except Exception as exc:
                ok, text = False, str(exc)
        if ok:
            self.note.setText(t("Si è aperto l'installatore di VB-CABLE: premi «Install Driver», poi riavvia il PC e "
                                "riapri livetrade-cod. La linea «CABLE Input» comparirà tra quelle disponibili."))
        else:
            self.button.setEnabled(True)
            self.note.setText(t("Installazione di VB-CABLE non riuscita ({error}). Si apre la pagina da cui "
                                "scaricarlo a mano.", error=text))
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(cable.PAGE))


class LanguagePicker(QtWidgets.QWidget):
    """Lingue dei compagni: tutte tranne la propria."""

    def __init__(self, settings: dict, columns: int, short: bool = False) -> None:
        super().__init__()
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        self.boxes: dict[str, QtWidgets.QCheckBox] = {}
        for i, code in enumerate(c for c in LANG_CODES if c != settings["target"]):
            box = QtWidgets.QCheckBox(code.upper() if short else lang_name(code))
            box.setToolTip(lang_name(code))
            box.setChecked(code in settings["languages"])
            self.boxes[code] = box
            grid.addWidget(box, i // columns, i % columns)

    def selected(self) -> list[str]:
        return [c for c, b in self.boxes.items() if b.isChecked()]


class LineChooser(QtWidgets.QWidget):
    """Scelta della linea audio da cui ascoltare la chat: dedicata oppure generale. Usata due volte."""

    def __init__(self, settings: dict, devices: dict) -> None:
        super().__init__()
        self.devices = devices
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.dedicated = QtWidgets.QRadioButton(t("Linea dedicata alla chat vocale (consigliata)"))
        self.general = QtWidgets.QRadioButton(t("Linea generale: tutto ciò che esce dalle cuffie"))
        lines = [(name, f"{name}  —  {t(why)}") for name, why in devices["lines"]]
        self.line = _combo(lines or [("", t("nessuna uscita libera trovata"))], settings["capture"])
        self.help = _note("")
        lay.addWidget(self.dedicated)
        lay.addWidget(self.line)
        lay.addWidget(self.general)
        lay.addWidget(self.help)
        if not lines and sys.platform == "win32":   # nessuna linea libera: la si crea, se l'utente vuole
            lay.addWidget(CableInstaller(t("Crea un'uscita audio in più da dedicare alla chat vocale.")))
        (self.dedicated if settings["mode"] == "dedicata" and lines else self.general).setChecked(True)
        self.dedicated.setEnabled(bool(lines))
        self.dedicated.toggled.connect(self._update)
        self.line.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self) -> None:
        self.line.setEnabled(self.dedicated.isChecked())
        if self.dedicated.isChecked():
            self.help.setText(t(
                "In Warzone: Impostazioni › Audio › Chat vocale › Dispositivo di uscita della chat vocale = «{line}». "
                "L'audio del gioco resta sulle cuffie. Il programma ascolta solo quella linea: riceve le voci senza "
                "spari e passi, e ti fa sentire in cuffia sia l'originale sia la traduzione.", line=self.line.currentData()))
        elif not self.devices["lines"]:
            self.help.setText(t(
                "Non c'è un'uscita audio libera su questo PC. Per avere la linea dedicata installa VB-CABLE "
                "(vb-audio.com/Cable, gratuito) e riapri il programma. Intanto si usa la linea generale: il "
                "riconoscimento sente anche spari e musica, e mentre parla la voce tradotta l'ascolto si ferma."))
        else:
            self.help.setText(t(
                "In Warzone non cambi niente. Il programma ascolta tutto ciò che esce dalle cuffie: sente anche "
                "spari e musica, quindi capisce peggio, e mentre parla la voce tradotta l'ascolto si ferma "
                "(altrimenti tradurrebbe se stesso)."))

    def apply(self, settings: dict) -> None:
        settings["mode"] = "dedicata" if self.dedicated.isChecked() else "generale"
        if self.dedicated.isChecked():
            settings["capture"] = self.line.currentData() or ""


class Wizard(QtWidgets.QDialog):
    """Primo avvio: tre scelte, nell'ordine in cui servono. La prima e' la lingua, e decide quella delle scritte."""

    def __init__(self, settings: dict, devices: dict, share_url: str, parent=None) -> None:
        super().__init__(parent)
        self.settings, self.devices, self.share_url = settings, devices, share_url
        self.setMinimumWidth(640)
        self.body = QtWidgets.QVBoxLayout(self)
        self._build(0)

    def _build(self, page: int) -> None:
        s = self.settings
        i18n.set_language(s["target"])
        _clear(self.body)
        self.setWindowTitle(f"livetrade-cod — {t('prima configurazione')}")
        self.stack = QtWidgets.QStackedWidget()

        p1 = QtWidgets.QWidget()
        l1 = QtWidgets.QVBoxLayout(p1)
        l1.addWidget(QtWidgets.QLabel(f"<h3>{t('1. Che lingue si parlano')}</h3>"))
        self.target = _combo([(c, lang_name(c)) for c in LANG_CODES], s["target"])
        form = QtWidgets.QFormLayout()
        form.addRow(t("La tua lingua:"), self.target)
        l1.addLayout(form)
        l1.addWidget(QtWidgets.QLabel(t("Lingue dei compagni:")))
        self.langs = LanguagePicker(s, columns=3)
        l1.addWidget(self.langs)
        l1.addWidget(_note(t(LANG_NOTE)))
        l1.addStretch(1)
        self.target.currentIndexChanged.connect(self._target_changed)

        p2 = QtWidgets.QWidget()
        l2 = QtWidgets.QVBoxLayout(p2)
        l2.addWidget(QtWidgets.QLabel(f"<h3>{t('2. Da dove ascoltare la chat vocale')}</h3>"))
        self.chooser = LineChooser(s, self.devices)
        l2.addWidget(self.chooser)
        l2.addWidget(_note(t("Warzone va messo in «finestra senza bordi»: in schermo intero esclusivo i sottotitoli "
                             "non si vedono.")))
        l2.addStretch(1)

        p3 = QtWidgets.QWidget()
        l3 = QtWidgets.QVBoxLayout(p3)
        l3.addWidget(QtWidgets.QLabel(f"<h3>{t('3. Aiutare a migliorare le traduzioni')}</h3>"))
        l3.addWidget(_note(t(SHARE_TEXT)))
        self.share = QtWidgets.QCheckBox(t("Invia automaticamente il testo delle frasi alla fine di ogni sessione"))
        self.share.setChecked(bool(s["share"]) and bool(self.share_url))
        self.share.setEnabled(bool(self.share_url))
        l3.addWidget(self.share)
        if not self.share_url:
            l3.addWidget(_note(t("In questa versione non c'è ancora un indirizzo di raccolta: non viene inviato niente.")))
        l3.addStretch(1)

        p4 = QtWidgets.QWidget()
        l4 = QtWidgets.QVBoxLayout(p4)
        self.help = helptext.load(s["target"])
        l4.addWidget(QtWidgets.QLabel(f"<h3>4. {self.help['wizard_title']}</h3>"))
        self.game = QtWidgets.QTextBrowser()   # scorre: l'elenco e' piu' lungo delle altre pagine
        self.game.setMinimumHeight(300)
        l4.addWidget(self.game, 1)

        for p in (p1, p2, p3, p4):
            self.stack.addWidget(p)
        self.back = QtWidgets.QPushButton(t("Indietro"))
        self.next = QtWidgets.QPushButton()
        self.back.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.back)
        buttons.addWidget(self.next)
        self.body.addWidget(self.stack)
        self.body.addLayout(buttons)
        self.stack.setCurrentIndex(page)
        self._go(0)

    def _target_changed(self) -> None:
        """Cambiata la propria lingua: cambiano le scritte e l'elenco delle lingue dei compagni."""
        s = self.settings
        s["languages"] = self.langs.selected() + ([s["target"]] if s["target"] in s["languages"] else [])
        s["target"] = self.target.currentData()
        QtCore.QTimer.singleShot(0, lambda: self._build(0))   # non si distrugge un menu mentre sta ancora lavorando

    def _go(self, step: int) -> None:
        i = self.stack.currentIndex() + step
        if i >= self.stack.count():
            s = self.settings
            s["target"] = self.target.currentData()
            s["languages"] = self.langs.selected()
            self.chooser.apply(s)
            s["share"] = self.share.isChecked()
            s["first_run_done"] = True
            self.accept()
            return
        if i == self.stack.count() - 1:    # ultima pagina: cosa impostare nel gioco, per le scelte appena fatte
            chosen = dict(self.settings)
            self.chooser.apply(chosen)
            self.game.setHtml(helptext.game_html(self.help, chosen, title=False))
        self.stack.setCurrentIndex(i)
        self.back.setEnabled(i > 0)
        self.next.setText(t("Fine") if i == self.stack.count() - 1 else t("Avanti"))


class MainWindow(QtWidgets.QMainWindow):
    share_done = QtCore.Signal(str)
    update_found = QtCore.Signal(str, str)
    update_done = QtCore.Signal(bool, str)
    support_msg = QtCore.Signal(str)

    def __init__(self, settings: dict | None = None, devices: dict | None = None) -> None:
        super().__init__()
        self.cfg = load_config("config.toml" if Path("config.toml").is_file() else None)
        self.settings = settings if settings is not None else load_settings()
        self.devices = devices if devices is not None else audio_devices()
        self.proc: QtCore.QProcess | None = None
        self._session_file = ""
        self._update: tuple[str, str] | None = None
        self._running_args: list[str] | None = None   # con che scelte e' partito il motore
        self._restart = False                         # fermato per ripartire con le scelte nuove
        self._quitting = False
        self._tray_told = False
        self.setWindowIcon(theme.app_icon())
        self.resize(1000, 900)
        self.tray: QtWidgets.QSystemTrayIcon | None = None
        if QtWidgets.QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QtWidgets.QSystemTrayIcon(theme.app_icon(64), self)
            self.tray.activated.connect(self._tray_clicked)
            self.tray.show()
        self._watch = QtCore.QTimer(self)             # a traduzione in corso: le scelte sono cambiate?
        self._watch.timeout.connect(self._check_changes)
        self._watch.start(600)
        self._checked_at = 0.0                        # quando e' riuscito l'ultimo controllo degli aggiornamenti
        self._recheck = QtCore.QTimer(self)           # finestra lasciata aperta per giorni: l'avviso arriva lo stesso
        self._recheck.timeout.connect(self._check_if_due)
        self._recheck.start(UPDATE_TICK_MIN * 60_000)
        self.share_done.connect(self._log)
        self.update_found.connect(self._show_update)
        self.update_done.connect(self._update_finished)
        self.support_msg.connect(lambda text: self.support_status.setText(text))   # il riquadro viene ricostruito
        self._build()

    def _build(self, tab: int = 0) -> None:
        """Costruisce tutta l'interfaccia nella lingua corrente. Richiamata quando cambia «la tua lingua»."""
        i18n.set_language(self.settings["target"])
        self.help = helptext.load(self.settings["target"])
        self.setWindowTitle(f"livetrade-cod {__version__} — {t('traduzione live della chat di gioco')}")
        header = self.hero = theme.Hero()
        row = QtWidgets.QHBoxLayout(header)
        row.setContentsMargins(20, 10, 14, 12)
        icon = QtWidgets.QLabel()
        icon.setPixmap(theme.emblem(128).scaled(56, 56, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                                QtCore.Qt.TransformationMode.SmoothTransformation))
        brand = QtWidgets.QLabel("LIVETRADE-COD")
        brand.setObjectName("brand")
        tagline = QtWidgets.QLabel(t("RADIO DA CAMPO · TRADUTTORE DI SQUADRA"))
        tagline.setObjectName("tagline")
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("status")
        self.vu = theme.VuMeter()
        self.lamp = theme.Lamp()
        names = QtWidgets.QVBoxLayout()
        names.setSpacing(0)
        version = QtWidgets.QLabel(f"v{__version__}")     # sempre in vista: e' il numero da confrontare con gli avvisi
        version.setObjectName("version")
        version.setToolTip(self.help["version"].format(v=__version__))
        title = QtWidgets.QHBoxLayout()
        title.setSpacing(10)
        title.addWidget(brand)
        title.addWidget(version, 0, QtCore.Qt.AlignmentFlag.AlignBottom)
        title.addStretch(1)
        names.addLayout(title)
        names.addWidget(tagline)
        row.addWidget(icon)
        row.addSpacing(10)
        row.addLayout(names)
        row.addStretch(1)
        row.addWidget(self.status)
        row.addWidget(self.lamp)
        row.addSpacing(10)
        row.addWidget(self.vu)
        row.addSpacing(theme.Hero.ART_SPACE)       # li' c'e' la figura

        self.banner = QtWidgets.QFrame()
        self.banner.setObjectName("banner")
        brow = QtWidgets.QHBoxLayout(self.banner)
        brow.setContentsMargins(12, 6, 6, 6)
        self.banner_text = QtWidgets.QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_button = QtWidgets.QPushButton(t("AGGIORNA"))
        self.banner_button.clicked.connect(self._update_program)
        brow.addWidget(self.banner_text, 1)
        brow.addWidget(self.banner_button)
        self.banner.hide()

        self.tabs = QtWidgets.QTabWidget()
        self.tabs.addTab(self._tab_run(), t("TRADUZIONE"))
        self.tabs.addTab(self._tab_registry(), t("REGISTRO"))
        self.tabs.addTab(self._tab_privacy(), t("CONDIVISIONE"))
        self.tabs.addTab(self._tab_support(), self.help["tab"])
        self.tabs.currentChanged.connect(lambda i: self._load_sessions() if i == 1 else None)
        self.tabs.currentChanged.connect(lambda i: self._refresh_support() if i == 3 else None)
        central = theme.Chassis()
        col = QtWidgets.QVBoxLayout(central)
        col.setContentsMargins(12, 12, 12, 12)
        col.setSpacing(8)
        col.addWidget(header)
        col.addWidget(self.banner)
        col.addWidget(self.tabs, 1)
        col.addWidget(self._footer())
        self.setCentralWidget(central)
        self.tabs.setCurrentIndex(tab)
        self._tray_menu()
        if self.proc is None:
            self._set_status("FERMO", "idle")
        if self._update:
            self._show_update(*self._update)

    # ---- scheda Traduzione ----------------------------------------------------------------------

    def _tab_run(self) -> QtWidgets.QWidget:
        s, d = self.settings, self.devices
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(16, 6, 16, 14)

        box = QtWidgets.QGroupBox(t("LINGUE"))
        row = QtWidgets.QHBoxLayout(box)
        self.target = _combo([(c, lang_name(c)) for c in LANG_CODES], s["target"])
        self.langs = LanguagePicker(s, columns=9, short=True)
        row.addWidget(QtWidgets.QLabel(t("La tua:")))
        row.addWidget(self.target)
        row.addSpacing(12)
        row.addWidget(QtWidgets.QLabel(t("Compagni:")))
        row.addWidget(self.langs)
        row.addStretch(1)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox(t("ASCOLTO DELLA CHAT VOCALE"))
        v = QtWidgets.QVBoxLayout(box)
        self.chooser = LineChooser(s, d)
        v.addWidget(self.chooser)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox(t("COSA VUOI"))
        grid = QtWidgets.QGridLayout(box)
        self.overlay = QtWidgets.QCheckBox(t("Sottotitoli sopra il gioco"))
        self.show_source = QtWidgets.QCheckBox(t("con la frase originale"))
        self.latency = QtWidgets.QCheckBox(t("con i millisecondi"))
        ok = s["target"] in VOICE_LANGS    # la voce sintetica esiste solo per alcune lingue
        self.speak = QtWidgets.QCheckBox(t("Traduzione detta in cuffia") if ok else
                                         t("Traduzione detta in cuffia (nessuna voce per questa lingua: solo sottotitoli)"))
        self.speak.setEnabled(ok)
        self.passthrough = QtWidgets.QCheckBox(t("Voce originale in diretta (chi parla la tua lingua lo senti com'è)"))
        self.speakers = QtWidgets.QCheckBox(t("Riconosci chi parla: una lettera e una voce diversa per ogni compagno"))
        self.speakers.setToolTip(t("Dall'impronta della voce: il compagno A ha sempre la stessa voce, il B un'altra. "
                                   "Sulle frasi molto corte vale l'ultimo compagno riconosciuto. Le lettere valgono "
                                   "per la sessione."))
        self.speakers.setChecked(bool(s.get("speakers")))
        outs = [("", t("Uscita predefinita ({name})", name=d["default"] or t("cuffie")))] + [(n, n) for n in d["outputs"]]
        self.voice_out = _combo(outs, s["voice_out"])
        self.asr = _combo([("whisper", t("Whisper — più preciso, usa la scheda video")),
                           ("parakeet", t("Parakeet — leggero, usa la CPU, scheda video libera per il gioco"))], s["asr"])
        self.silence = QtWidgets.QSpinBox()
        self.silence.setRange(150, 1000)
        self.silence.setSingleStep(50)
        self.silence.setSuffix(" ms")
        self.silence.setValue(int(s["silence_ms"]))
        self.silence.setToolTip(t("Silenzio che chiude la frase. Più basso = traduzione prima, ma frasi spezzate alle pause."))
        self.stream = _combo([("", t("A frase intera — traduce quando chi parla si ferma")),
                              ("1", t("A flusso — traduce a pezzi mentre parla (usa di più la scheda video)"))],
                             "1" if s.get("stream") else "")
        self.stream.setToolTip(t("A flusso: la traduzione di una frase lunga comincia prima che sia finita. I pezzi "
                                 "sono più corti, quindi tradotti con meno contesto."))
        self.stream.activated.connect(self._warn_stream)   # solo quando lo sceglie l'utente, non al caricamento
        for w, key in ((self.overlay, "overlay"), (self.show_source, "show_source"), (self.latency, "latency"),
                       (self.speak, "speak"), (self.passthrough, "passthrough")):
            w.setChecked(bool(s[key]))
        grid.addWidget(self.overlay, 0, 0)
        grid.addWidget(self.show_source, 0, 1)
        grid.addWidget(self.latency, 0, 2)
        grid.addWidget(self.speak, 1, 0)
        grid.addWidget(QtWidgets.QLabel(t("su:")), 1, 1, QtCore.Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.voice_out, 1, 2)
        grid.addWidget(self.passthrough, 2, 0, 1, 3)
        grid.addWidget(self.speakers, 3, 0, 1, 3)
        grid.addWidget(QtWidgets.QLabel(t("Riconoscitore:")), 4, 0)
        grid.addWidget(self.asr, 4, 1, 1, 2)
        grid.addWidget(QtWidgets.QLabel(t("Fine frase dopo:")), 5, 0)
        pace = QtWidgets.QHBoxLayout()               # fine frase e modo sulla stessa riga: la finestra resta bassa
        pace.addWidget(self.silence)
        pace.addSpacing(14)
        pace.addWidget(QtWidgets.QLabel(t("Modo:")))
        pace.addWidget(self.stream, 1)
        grid.addLayout(pace, 5, 1, 1, 2)
        grid.setColumnStretch(2, 1)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox(t("LA TUA VOCE TRADOTTA VERSO I COMPAGNI (RICHIEDE VB-CABLE)"))
        box.setCheckable(True)
        box.setChecked(bool(s["mic_on"]))
        self.mic_box = box
        col = QtWidgets.QVBoxLayout(box)
        row = QtWidgets.QHBoxLayout()
        col.addLayout(row)
        from .cable import has_cable

        if not has_cable(d["outputs"]) and sys.platform == "win32":
            # Senza microfono virtuale il senso inverso non puo' partire (prima il programma si chiudeva).
            col.addWidget(CableInstaller(t("VB-CABLE non è installato: senza microfono virtuale i compagni non "
                                           "possono sentire la tua voce tradotta.")))
        self.mic = _combo([("", t("Microfono predefinito"))] + [(n, n) for n in d["mics"]], s["mic"])
        voices = [("auto", t("Auto (lingua dell'ultimo compagno)")),
                  ("diretta", t("Auto + la tua voce vera con chi parla la tua lingua"))] + \
                 [(c, lang_name(c)) for c in LANG_CODES if c in VOICE_LANGS and c != s["target"]]
        self.mic_target = _combo(voices, s["mic_target"] if s["mic_target"] != s["target"] else "auto")
        self.mic_output = _combo([(n, n) for n in d["outputs"]] or [("CABLE Input", "CABLE Input")], s["mic_output"])
        for label, w in ((t("Microfono:"), self.mic), (t("ti sentono in:"), self.mic_target),
                         (t("microfono virtuale:"), self.mic_output)):
            row.addWidget(QtWidgets.QLabel(label))
            row.addWidget(w)
        self.own_subs = QtWidgets.QCheckBox(t("Sottotitoli di ciò che dici: la tua lingua oppure la traduzione detta"))
        self.own_subs.setToolTip(t("Mostra nei sottotitoli come ti sentono: la tua lingua se passa la tua voce vera, "
                                   "la traduzione se viene detta quella"))
        self.own_subs.setChecked(bool(s.get("own_subs", True)))
        col.addWidget(self.own_subs)
        col.addWidget(_note(self.help["mic_note"].format(cable_out=helptext.CABLE_OUT)))   # cosa mettere nel gioco
        lay.addWidget(box)

        row = QtWidgets.QHBoxLayout()
        self.start = QtWidgets.QPushButton(t("AVVIA"))
        self.start.setObjectName("go")
        self.start.setMinimumHeight(46)
        self.start.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.start.clicked.connect(self.toggle)
        self.apply_btn = QtWidgets.QPushButton(self.help["apply"])
        self.apply_btn.setObjectName("apply")
        self.apply_btn.setMinimumHeight(46)
        self.apply_btn.setToolTip(self.help["apply_hint"])
        self.apply_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.apply_btn.clicked.connect(self.apply_changes)
        self.apply_btn.hide()
        wizard = QtWidgets.QPushButton(t("CONFIGURAZIONE GUIDATA"))
        wizard.clicked.connect(self.run_wizard)
        row.addWidget(self.start, 1)
        row.addWidget(self.apply_btn)
        row.addWidget(wizard)
        lay.addLayout(row)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setObjectName("log")
        self.log.setPlaceholderText(t("Qui compaiono le frasi riconosciute, le traduzioni e i tempi."))
        lay.addWidget(self.log, 1)
        if d.get("error"):
            self._log(t("Scheda audio non leggibile: {error}", error=d["error"]))
        self.target.currentIndexChanged.connect(self._target_changed)
        return page

    def _target_changed(self) -> None:
        """Cambiata la propria lingua: cambiano le scritte e l'elenco delle lingue dei compagni."""
        self.collect(new_target=self.target.currentData())
        save_settings(self.settings)
        QtCore.QTimer.singleShot(0, lambda: self._build(self.tabs.currentIndex()))

    def _warn_stream(self, *_) -> None:
        """Chi sceglie il modo a flusso viene avvisato di cosa costa al gioco, e di come tornare indietro."""
        if self.stream.currentData():
            QtWidgets.QMessageBox.warning(self, "livetrade-cod", t(i18n.STREAM_WARNING))

    def collect(self, new_target: str | None = None) -> dict:
        s = self.settings
        s["languages"] = self.langs.selected() + ([s["target"]] if s["target"] in s["languages"] else [])
        if new_target:
            s["target"] = new_target
        self.chooser.apply(s)
        for w, key in ((self.overlay, "overlay"), (self.show_source, "show_source"), (self.latency, "latency"),
                       (self.passthrough, "passthrough")):
            s[key] = w.isChecked()
        if self.speak.isEnabled():
            s["speak"] = self.speak.isChecked()
        s["voice_out"], s["asr"], s["silence_ms"] = self.voice_out.currentData(), self.asr.currentData(), self.silence.value()
        s["mic_on"], s["mic"] = self.mic_box.isChecked(), self.mic.currentData()
        s["mic_target"], s["mic_output"] = self.mic_target.currentData(), self.mic_output.currentData()
        s["own_subs"] = self.own_subs.isChecked()
        s["share"] = self.share.isChecked()
        s["stream"] = bool(self.stream.currentData())
        s["speakers"] = self.speakers.isChecked()
        s["close_to_tray"] = self.tray_keep.isChecked()
        s["close_asked"] = not self.ask_close.isChecked()
        return s

    # ---- modifiche a traduzione in corso ---------------------------------------------------------

    def _args(self, s: dict) -> list[str]:
        return build_args(s, "config.toml" if Path("config.toml").is_file() else None)

    def _check_changes(self) -> None:
        """Il motore legge le scelte all'avvio: se cambiano mentre gira, compare «applica modifiche»."""
        if self.proc is None or self._restart or self._running_args is None or not self.isVisible():
            return
        changed = self._args(self.collect()) != self._running_args
        if changed != self.apply_btn.isVisible():
            self.apply_btn.setVisible(changed)
            if changed:
                self._log(self.help["apply_hint"])

    def apply_changes(self) -> None:
        """Ferma il motore e lo fa ripartire da solo con le scelte nuove."""
        if self.proc is None:
            return
        self._restart = True
        self.apply_btn.hide()
        self.toggle()

    # ---- area di notifica ------------------------------------------------------------------------

    def _tray_menu(self) -> None:
        if self.tray is None:
            return
        menu = QtWidgets.QMenu(self)
        menu.addAction(self.help["tray_open"], self.show_window)
        self._tray_toggle = menu.addAction(t("FERMA") if self.proc is not None else t("AVVIA"), self.toggle)
        menu.addSeparator()
        menu.addAction(self.help["tray_quit"], self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip(f"livetrade-cod {__version__}")

    def _tray_clicked(self, reason) -> None:
        if reason in (QtWidgets.QSystemTrayIcon.ActivationReason.Trigger,
                      QtWidgets.QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_window()

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self) -> None:
        self._quitting = True
        self.show()         # una finestra nascosta non riceve la richiesta di chiusura
        self.close()

    # ---- donazioni -------------------------------------------------------------------------------

    def _footer(self) -> QtWidgets.QWidget:
        h = self.help
        bar = QtWidgets.QFrame()
        bar.setObjectName("footer")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(14, 7, 8, 7)
        text = QtWidgets.QLabel("♥  " + h["donate_text"])
        text.setWordWrap(True)
        row.addWidget(text, 1)
        for amount in helptext.DONATE_AMOUNTS:
            b = QtWidgets.QPushButton(f"{amount} €")
            b.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, a=amount: self.donate(a))
            row.addWidget(b)
        give = QtWidgets.QPushButton(h["donate_btn"])
        give.setObjectName("donate")
        give.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        give.clicked.connect(lambda: self.donate(None))
        row.addWidget(give)
        return bar

    def donate(self, amount: float | None) -> None:
        """Apre la pagina di PayPal con l'importo scelto; senza importo lo chiede."""
        if amount is None:
            amount, ok = QtWidgets.QInputDialog.getDouble(self, self.help["donate_title"], self.help["donate_ask"],
                                                          5.0, 1.0, 10000.0, 2)
            if not ok:
                return
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(helptext.donate_url(amount)))

    def _set_status(self, text: str, state: str) -> None:
        self.status.setText(t(text))
        self.lamp.set_state(state)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _set_running(self, running: bool) -> None:
        self.start.setText(t("FERMA") if running else t("AVVIA"))
        self.vu.set_active(running)
        self.hero.set_active(running)
        if self.tray is not None:
            self._tray_toggle.setText(t("FERMA") if running else t("AVVIA"))
        if not running:
            self.apply_btn.hide()
        self.target.setEnabled(not running)   # cambiare lingua ricostruisce l'interfaccia: non a traduzione in corso
        self.start.setProperty("running", "true" if running else "false")
        self.start.style().unpolish(self.start)
        self.start.style().polish(self.start)

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text.rstrip())

    def toggle(self) -> None:
        if self.proc is not None:
            self._set_status("CHIUSURA IN CORSO", "busy")
            self.start.setEnabled(False)
            proc = self.proc
            proc.write(b"stop\n")
            QtCore.QTimer.singleShot(8000, lambda: proc is self.proc and proc.kill())   # solo se e' ancora quello
            return
        s = self.collect()
        save_settings(s)
        self._running_args = self._args(s)
        python = Path(sys.executable).with_name("python.exe")
        self.proc = QtCore.QProcess(self)
        env = QtCore.QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        env.insert("PYTHONUNBUFFERED", "1")
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QtCore.QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self._session_file = ""
        self.log.clear()
        self.proc.start(str(python if python.is_file() else sys.executable), self._running_args)
        self._set_running(True)
        self._set_status("CARICO I MODELLI", "busy")
        self._log(t("Carico i modelli… (al primo avvio li scarica: può volerci qualche minuto)"))

    def _read(self) -> None:
        for line in bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
            if "Fetching" in line or "HF_TOKEN" in line or "symlinks" in line or "warnings.warn" in line:
                continue
            if line.startswith("@@"):   # righe di servizio del motore, uguali in ogni lingua: non si mostrano
                if line.startswith("@@registry "):
                    self._session_file = line.split(" ", 1)[1].strip()
                elif line.startswith("@@listening"):
                    self._set_status("IN ASCOLTO", "live")
                continue
            self.vu.kick(1.0 if line.startswith("[") else 0.35)   # la lancetta salta a ogni frase
            self._log(line)

    def _finished(self) -> None:
        self.proc = None
        self._set_running(False)
        self.start.setEnabled(True)
        self._set_status("FERMO", "idle")
        if self._restart:                 # «applica modifiche»: riparte subito con le scelte nuove
            self._restart = False
            QtCore.QTimer.singleShot(150, lambda: self.proc is None and self.toggle())
        url = self.cfg.share_url
        if self.settings.get("share") and url and self._session_file and Path(self._session_file).is_file():
            path = self._session_file

            def work() -> None:
                from .share import send
                try:
                    self.share_done.emit(t("Condivisione: {n} frasi inviate.", n=send(path, url)))
                except Exception as exc:
                    self.share_done.emit(t("Condivisione non riuscita ({error}). Le frasi restano nel registro.", error=exc))

            threading.Thread(target=work, daemon=True).start()

    # ---- aggiornamenti ---------------------------------------------------------------------------

    def check_updates(self, startup: bool = True) -> None:
        """In un thread: avvisa se c'e' una versione nuova e scarica da solo frasario e glossario.
        `startup` falso = controllo ripetuto a programma aperto: stesse cose, senza la parte di chi gestisce la raccolta."""
        def work() -> None:
            from . import update

            info = update.check()
            if info is None:
                return                      # senza rete l'ora dell'ultimo controllo non cambia: si riprova al giro dopo
            self._checked_at = time.time()
            try:
                changed = update.update_data(info)
                if changed:
                    self.share_done.emit(t("Traduzioni aggiornate: {files}. Valgono dal prossimo avvio.", files=", ".join(changed)))
            except Exception as exc:
                self.share_done.emit(t("Aggiornamento del frasario non riuscito ({error}).", error=exc))
            if update.is_newer(str(info["version"])):
                self.update_found.emit(str(info["version"]), str(info.get("notes", "")))
            # Solo per chi gestisce la raccolta (ha la parola segreta del servizio): scarica i contributi nuovi
            # e lo dice, cosi' si vede subito se qualcuno ha contribuito.
            token, url = os.environ.get("LIVETRADE_ADMIN_TOKEN", ""), self.cfg.share_url
            if startup and token and url:
                from .share import fetch_contributions
                try:
                    n = fetch_contributions(url, token, "contributi")
                    self.share_done.emit(t("Contributi ricevuti: {n} nuovi, salvati in {dir}.", n=n,
                                           dir=os.path.abspath("contributi")) if n else t("Contributi: nessuno nuovo."))
                except Exception as exc:
                    self.share_done.emit(t("Contributi non scaricati ({error}).", error=exc))

        threading.Thread(target=work, daemon=True).start()

    def _check_if_due(self, now: float | None = None) -> None:
        """Chi lascia il programma aperto, anche nell'area di notifica, deve ricevere l'avviso lo stesso: ogni
        UPDATE_EVERY_H ore si ricontrolla. Mai a traduzione in corso (niente rete ne' avvisi durante la partita: si fa
        appena finisce) e mai mentre un aggiornamento sta scaricando (il pulsante e' spento: la striscia dice quello)."""
        now = time.time() if now is None else now
        if self.proc is None and self.banner_button.isEnabled() and now - self._checked_at >= UPDATE_EVERY_H * 3600:
            self.check_updates(startup=False)

    # ---- scheda Supporto -------------------------------------------------------------------------

    def _tab_support(self) -> QtWidgets.QWidget:
        """Cosa impostare nel gioco, manuale d'uso, domande frequenti, aggiornamenti."""
        h = self.help
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        self.support = QtWidgets.QTextBrowser()
        self.support.setOpenExternalLinks(True)
        lay.addWidget(self.support, 1)
        row = QtWidgets.QHBoxLayout()
        check = QtWidgets.QPushButton(h["btn_update"])
        folder = QtWidgets.QPushButton(h["btn_folder"])
        issue = QtWidgets.QPushButton(h["btn_issue"])
        check.clicked.connect(self._check_now)
        folder.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(os.getcwd())))
        issue.clicked.connect(lambda: QtGui.QDesktopServices.openUrl(QtCore.QUrl(helptext.ISSUES_URL)))
        for w in (check, folder, issue):
            row.addWidget(w)
        row.addStretch(1)
        row.addWidget(_note(h["version"].format(v=__version__)))
        lay.addLayout(row)
        self.support_status = _note("")
        lay.addWidget(self.support_status)
        self.tray_keep = QtWidgets.QCheckBox(h["tray_keep"])
        self.tray_keep.setChecked(bool(self.settings.get("close_to_tray", True)))
        self.tray_keep.setVisible(self.tray is not None)
        lay.addWidget(self.tray_keep)
        self.ask_close = QtWidgets.QCheckBox(h["close_ask_again"])
        self.ask_close.setChecked(not self.settings.get("close_asked", False))
        self.ask_close.setVisible(self.tray is not None)
        lay.addWidget(self.ask_close)
        self._refresh_support(collect=False)
        return page

    def _refresh_support(self, collect: bool = True) -> None:
        """Le istruzioni per il gioco dipendono dalla linea e dal microfono scelti nella prima scheda."""
        s = self.collect() if collect else self.settings
        self.support.setHtml(helptext.support_html(self.help, s))

    def _check_now(self) -> None:
        h = self.help
        self.support_status.setText(h["checking"])

        def work() -> None:
            from . import update

            info = update.check()
            if info is None:
                self.support_msg.emit(h["offline"])
            elif update.is_newer(str(info["version"])):
                self.update_found.emit(str(info["version"]), str(info.get("notes", "")))
                self.support_msg.emit(h["update_available"].format(v=info["version"]))
            else:
                self.support_msg.emit(h["up_to_date"].format(v=__version__))

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, version: str, notes: str) -> None:
        first = self._update is None
        self._update = (version, notes)
        if first and self.tray is not None and not self.isVisible():   # finestra nell'area di notifica: lo si dice li'
            self.tray.showMessage("livetrade-cod", self.help["update_available"].format(v=version),
                                  theme.app_icon(64), 9000)
        self.banner_text.setText(t("È disponibile la versione {new} (hai la {old}). {notes}",
                                   new=version, old=__version__, notes=notes))
        self.banner.show()

    def _update_program(self) -> None:
        if self.proc is not None:
            QtWidgets.QMessageBox.information(self, "livetrade-cod", t("Ferma la traduzione prima di aggiornare."))
            return
        self.banner_button.setEnabled(False)
        self.banner_text.setText(t("Aggiornamento in corso… non chiudere il programma."))

        def work() -> None:
            from . import update
            try:
                self.update_done.emit(True, update.update_program())
            except Exception as exc:
                self.update_done.emit(False, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _update_finished(self, ok: bool, message: str) -> None:
        if not ok:
            self.banner_button.setEnabled(True)
            self.banner_text.setText(t("Aggiornamento non riuscito: {error}", error=message))
            return
        QtWidgets.QMessageBox.information(self, "livetrade-cod",
                                          t("Aggiornamento completato ({what}). Il programma si riavvia.", what=message))
        save_settings(self.collect())
        release_instance()      # la copia nuova non deve trovare questa ancora in ascolto e chiudersi
        QtCore.QProcess.startDetached(sys.executable, ["-m", "livetrade_cod", "gui"], os.getcwd())
        if self.tray is not None:
            self.tray.hide()
        QtWidgets.QApplication.quit()

    def run_wizard(self) -> None:
        if self.proc is not None:
            return
        s = self.collect()
        if Wizard(s, self.devices, self.cfg.share_url, self).exec():
            save_settings(s)
        self._build()     # la procedura puo' aver cambiato lingua e scelte: si ridisegna tutto
        self._log(t("Configurazione salvata."))

    def ask_on_close(self) -> tuple[bool, bool]:
        """Chiede se restare attivi in background. Restituisce (resta attivo, non chiederlo piu')."""
        h = self.help
        box = QtWidgets.QMessageBox(self)
        box.setWindowTitle("livetrade-cod")
        box.setIcon(QtWidgets.QMessageBox.Icon.Question)
        box.setText(h["close_ask"])
        stay = box.addButton(h["close_stay"], QtWidgets.QMessageBox.ButtonRole.YesRole)
        box.addButton(h["close_quit"], QtWidgets.QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(stay)
        box.setEscapeButton(stay)             # chiudere la domanda senza rispondere non deve chiudere il programma
        remember = QtWidgets.QCheckBox(h["close_remember"])
        remember.setChecked(True)             # chiesto una volta sola, a meno che uno non tolga la spunta
        box.setCheckBox(remember)
        box.exec()
        return box.clickedButton() is stay, remember.isChecked()

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        if self.tray is not None and not self._quitting and self.ask_close.isChecked():
            keep, remember = self.ask_on_close()
            self.tray_keep.setChecked(keep)           # la risposta diventa la scelta, modificabile dalla scheda Supporto
            self.ask_close.setChecked(not remember)
        save_settings(self.collect())
        if self.tray is not None and not self._quitting and self.settings.get("close_to_tray", True):
            event.ignore()                # resta attivo vicino all'orologio: si chiude dal menu dell'icona
            self.hide()
            if not self._tray_told:
                self._tray_told = True
                self.tray.showMessage("livetrade-cod", self.help["tray_hint"], theme.app_icon(64), 7000)
            return
        if self.tray is not None:
            self.tray.hide()
        QtCore.QTimer.singleShot(0, QtWidgets.QApplication.quit)
        if self.proc is not None:
            self.proc.write(b"stop\n")
            self.proc.waitForFinished(6000)
            if self.proc is not None:
                self.proc.kill()
        event.accept()

    # ---- scheda Registro ------------------------------------------------------------------------

    def _tab_registry(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QHBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        left = QtWidgets.QVBoxLayout()
        self.sessions = QtWidgets.QListWidget()
        self.sessions.setMaximumWidth(230)
        self.sessions.currentItemChanged.connect(self._show_session)
        left.addWidget(QtWidgets.QLabel(t("Sessioni")))
        left.addWidget(self.sessions, 1)
        for text, fn in (("Analizza tutto", self._analyze), ("Apri la cartella", self._open_dir),
                         ("Elimina la sessione", self._delete_session)):
            b = QtWidgets.QPushButton(t(text))
            b.clicked.connect(fn)
            left.addWidget(b)
        lay.addLayout(left)
        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([t(h) for h in ("Ora", "Lingua", "Detto", "Tradotto", "Come", "Sicurezza")])
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setWordWrap(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        for col in (0, 1, 4, 5):
            header.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        for col in (2, 3):
            header.setSectionResizeMode(col, QtWidgets.QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)
        return page

    def _registry_dir(self) -> Path:
        return Path(self.cfg.registry_dir or "registro")

    def _load_sessions(self) -> None:
        self.sessions.clear()
        d = self._registry_dir()
        for path in sorted(d.glob("*.jsonl"), reverse=True) if d.is_dir() else []:
            item = QtWidgets.QListWidgetItem(path.stem.replace("_", "  "))
            item.setData(QtCore.Qt.ItemDataRole.UserRole, str(path))
            self.sessions.addItem(item)
        if self.sessions.count():
            self.sessions.setCurrentRow(0)
        else:
            self.table.setRowCount(0)

    def _show_session(self, item, _old=None) -> None:
        self.table.setRowCount(0)
        if item is None:
            return
        names = {"frasario": t("frasario"), "mt": t("traduttore"), "uguale": t("già nella tua lingua"), "": t("non tradotta")}
        for line in Path(item.data(QtCore.Qt.ItemDataRole.UserRole)).read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if "source" not in r:
                continue
            words = r.get("words") or []
            conf = sum(w[1] for w in words) / len(words) if words else 1.0
            lang = (f"{r['speaker']} · " if r.get("speaker") else "") + r["lang"].upper() \
                + (f" {t('(tu)')}" if r.get("dir") == "microfono" else "")
            via = names.get(r.get("via", "mt" if r.get("translated") else ""), r.get("via", ""))
            if r.get("voice") == "ripetuta":      # tua frase non tradotta: e' passata con la tua voce
                via = t("la tua voce vera")
            row = self.table.rowCount()
            self.table.insertRow(row)
            cells = [r.get("t", ""), lang, r["source"], r["text"] if r.get("translated") else "", via, f"{conf:.0%}"]
            for col, text in enumerate(cells):
                cell = QtWidgets.QTableWidgetItem(text)
                if conf < 0.4:
                    cell.setForeground(QtGui.QColor(theme.WARN))   # capita male: da leggere con sospetto
                self.table.setItem(row, col, cell)
        self.table.resizeRowsToContents()

    def _analyze(self) -> None:
        from .phrasebook import Phrasebook
        from .registry import analyze

        d = self._registry_dir()
        report, candidates = analyze(str(d), Phrasebook.load(self.cfg.translate.phrasebook), self.settings["target"])
        if d.is_dir():
            (d / "analisi.md").write_text(report, encoding="utf-8")
            if candidates:
                (d / "candidati.toml").write_text(candidates, encoding="utf-8")
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle(t("Analisi del registro"))
        dlg.resize(820, 600)
        view = QtWidgets.QTextBrowser()
        view.setMarkdown(report)
        QtWidgets.QVBoxLayout(dlg).addWidget(view)
        dlg.exec()

    def _open_dir(self) -> None:
        d = self._registry_dir()
        d.mkdir(parents=True, exist_ok=True)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(d.resolve())))

    def _delete_session(self) -> None:
        item = self.sessions.currentItem()
        if item is None:
            return
        path = Path(item.data(QtCore.Qt.ItemDataRole.UserRole))
        ask = QtWidgets.QMessageBox.question(self, "livetrade-cod",
                                             t("Eliminare definitivamente la sessione {name}?", name=path.stem))
        if ask == QtWidgets.QMessageBox.StandardButton.Yes:
            path.unlink(missing_ok=True)
            self._load_sessions()

    # ---- scheda Condivisione --------------------------------------------------------------------

    def _tab_privacy(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        text = QtWidgets.QLabel(t(SHARE_TEXT))
        text.setWordWrap(True)
        lay.addWidget(text)
        url = self.cfg.share_url
        self.share = QtWidgets.QCheckBox(t("Invia automaticamente il testo delle frasi alla fine di ogni sessione"))
        self.share.setChecked(bool(self.settings["share"]) and bool(url))
        self.share.setEnabled(bool(url))
        lay.addWidget(self.share)
        lay.addWidget(_note(t("Indirizzo di raccolta: {url}", url=url) if url else
                            t("In questa versione non c'è ancora un indirizzo di raccolta: non viene inviato niente.")))
        preview = QtWidgets.QPushButton(t("Mostra cosa verrebbe inviato per l'ultima sessione"))
        preview.clicked.connect(self._preview)
        lay.addWidget(preview, 0, QtCore.Qt.AlignmentFlag.AlignLeft)
        self.preview = QtWidgets.QPlainTextEdit()
        self.preview.setReadOnly(True)
        lay.addWidget(self.preview, 1)
        return page

    def _preview(self) -> None:
        from .share import build_payload

        d = self._registry_dir()
        files = sorted(d.glob("*.jsonl")) if d.is_dir() else []
        if not files:
            self.preview.setPlainText(t("Nessuna sessione nel registro."))
            return
        self.preview.setPlainText(json.dumps(build_payload(str(files[-1])), ensure_ascii=False, indent=2))


_instance: "QtNetwork.QLocalServer | None" = None


def already_running(name: str = INSTANCE_NAME, wait_ms: int = 400) -> bool:
    """Vero se un'altra interfaccia e' gia' aperta: in quel caso le si chiede di mostrarsi.

    Visto in uso: aprendo il programma due volte nascevano due icone vicino all'orologio e due motori
    che si contendevano gli stessi dispositivi audio."""
    from PySide6 import QtNetwork

    sock = QtNetwork.QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(wait_ms):
        return False
    sock.write(b"mostra\n")
    sock.waitForBytesWritten(wait_ms)
    sock.disconnectFromServer()
    return True


def claim_instance(on_second, name: str = INSTANCE_NAME) -> bool:
    """Questa diventa l'interfaccia in ascolto: `on_second` viene chiamata quando qualcuno prova ad aprirne un'altra."""
    global _instance
    from PySide6 import QtNetwork

    QtNetwork.QLocalServer.removeServer(name)     # resto di una chiusura brusca
    server = QtNetwork.QLocalServer()
    server.setSocketOptions(QtNetwork.QLocalServer.SocketOption.UserAccessOption)
    if not server.listen(name):
        return False

    def incoming() -> None:
        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        on_second()

    server.newConnection.connect(incoming)
    _instance = server
    return True


def release_instance() -> None:
    global _instance
    if _instance is not None:
        _instance.close()
        _instance = None


def main() -> int:
    from . import winshell

    winshell.set_app_id()                     # sulla barra delle applicazioni: icona del programma, non di Python
    app = QtWidgets.QApplication(sys.argv[:1])
    if already_running():
        return 0                              # la finestra gia' aperta torna in primo piano: niente seconda copia
    app.setQuitOnLastWindowClosed(False)      # la finestra puo' sparire nell'area di notifica
    theme.apply(app)
    settings = load_settings()
    devices = audio_devices()
    if not settings["first_run_done"]:
        cfg = load_config("config.toml" if Path("config.toml").is_file() else None)
        if Wizard(settings, devices, cfg.share_url).exec():
            save_settings(settings)
    window = MainWindow(settings, devices)
    claim_instance(window.show_window)
    window.show()
    winshell.set_relaunch(int(window.winId()), winshell.relaunch_values())   # fissata alla barra: riapre il programma
    window.check_updates()
    return app.exec()
