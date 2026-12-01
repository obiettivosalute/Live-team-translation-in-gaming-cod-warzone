"""Interfaccia grafica: scelta delle opzioni, avvio e arresto, registro, privacy.

La traduzione gira in un processo a parte (lo stesso comando `python -m livetrade_cod run` che si usa da
terminale): se si blocca, l'interfaccia resta viva, e cio' che funziona da terminale funziona qui.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from . import __version__, theme
from .config import load_config

SETTINGS_FILE = "impostazioni.json"
LANGS = [("it", "Italiano"), ("en", "Inglese"), ("es", "Spagnolo"), ("fr", "Francese"), ("de", "Tedesco"),
         ("pt", "Portoghese"), ("pl", "Polacco"), ("ru", "Russo"), ("nl", "Olandese"), ("tr", "Turco")]
VOICE_LANGS = ["it", "en", "es", "fr", "pt"]   # lingue per cui Kokoro ha una voce
DEFAULTS = {
    "first_run_done": False, "mode": "dedicata", "capture": "", "voice_out": "", "languages": ["en", "es", "it"],
    "target": "it", "asr": "whisper", "overlay": True, "show_source": False, "latency": False, "speak": True,
    "passthrough": True, "mic_on": False, "mic": "", "mic_target": "en", "mic_output": "CABLE Input",
    "silence_ms": 300, "share": False,
}

SHARE_TEXT = (
    "Il registro delle frasi resta sempre sul tuo PC. Con questa spunta, alla fine di ogni sessione viene "
    "inviato a chi mantiene il progetto il solo testo: frase riconosciuta, traduzione, lingua, quante volte è "
    "comparsa e quanto il riconoscitore ne era sicuro. Serve a far crescere il frasario e a correggere le "
    "traduzioni sbagliate.\n\nNon vengono inviati audio, orari, nomi dei dispositivi o dati del PC. Attenzione: "
    "sono trascrizioni di ciò che dicono anche i tuoi compagni, che non sanno di essere trascritti. Puoi vedere "
    "prima cosa partirebbe e togliere la spunta quando vuoi.")


def load_settings(path: str = SETTINGS_FILE) -> dict:
    data = dict(DEFAULTS)
    try:
        data.update(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return data


def save_settings(data: dict, path: str = SETTINGS_FILE) -> None:
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def build_args(s: dict, config_file: str | None = None) -> list[str]:
    """Argomenti di `python -m livetrade_cod run` che corrispondono alle scelte fatte nell'interfaccia."""
    langs = list(dict.fromkeys(s["languages"] or [s["target"]]))
    args = ["-m", "livetrade_cod", "run", "--stop-on-stdin", "--languages", ",".join(langs), "--target", s["target"],
            "--asr", s["asr"], "--silence-ms", str(int(s["silence_ms"]))]
    if config_file:
        args += ["--config", config_file]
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
        args += ["--mic", s["mic"] or "predefinito", "--mic-language", s["target"], "--mic-target", s["mic_target"],
                 "--mic-output", s["mic_output"]]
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
        box.addItem(f"{current} (non collegato)", current)
    box.setCurrentIndex(max(0, box.findData(current)))
    return box


def _note(text: str) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setWordWrap(True)
    label.setObjectName("note")
    return label


class LineChooser(QtWidgets.QWidget):
    """Scelta della linea audio da cui ascoltare la chat: dedicata oppure generale. Usata due volte."""

    changed = QtCore.Signal()

    def __init__(self, settings: dict, devices: dict) -> None:
        super().__init__()
        self.devices = devices
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.dedicated = QtWidgets.QRadioButton("Linea dedicata alla chat vocale (consigliata)")
        self.general = QtWidgets.QRadioButton("Linea generale: tutto ciò che esce dalle cuffie")
        lines = [(name, f"{name}  —  {why}") for name, why in devices["lines"]]
        self.line = _combo(lines or [("", "nessuna uscita libera trovata")], settings["capture"])
        self.help = _note("")
        lay.addWidget(self.dedicated)
        lay.addWidget(self.line)
        lay.addWidget(self.general)
        lay.addWidget(self.help)
        (self.dedicated if settings["mode"] == "dedicata" and lines else self.general).setChecked(True)
        self.dedicated.setEnabled(bool(lines))
        self.dedicated.toggled.connect(self._update)
        self.line.currentIndexChanged.connect(self._update)
        self._update()

    def _update(self) -> None:
        self.line.setEnabled(self.dedicated.isChecked())
        if self.dedicated.isChecked():
            self.help.setText(
                f"In Warzone: Impostazioni › Audio › Chat vocale › Dispositivo di uscita della chat vocale = "
                f"«{self.line.currentData()}». L'audio del gioco resta sulle cuffie. Il programma ascolta solo "
                "quella linea: riceve le voci senza spari e passi, e ti fa sentire in cuffia sia l'originale "
                "sia la traduzione.")
        elif not self.devices["lines"]:
            self.help.setText(
                "Non c'è un'uscita audio libera su questo PC. Per avere la linea dedicata installa VB-CABLE "
                "(vb-audio.com/Cable, gratuito) e riapri il programma. Intanto si usa la linea generale: il "
                "riconoscimento sente anche spari e musica, e mentre parla la voce tradotta l'ascolto si ferma.")
        else:
            self.help.setText(
                "In Warzone non cambi niente. Il programma ascolta tutto ciò che esce dalle cuffie: sente anche "
                "spari e musica, quindi capisce peggio, e mentre parla la voce tradotta l'ascolto si ferma "
                "(altrimenti tradurrebbe se stesso).")
        self.changed.emit()

    def apply(self, settings: dict) -> None:
        settings["mode"] = "dedicata" if self.dedicated.isChecked() else "generale"
        if self.dedicated.isChecked():
            settings["capture"] = self.line.currentData() or ""


class Wizard(QtWidgets.QDialog):
    """Primo avvio: tre scelte, nell'ordine in cui servono."""

    def __init__(self, settings: dict, devices: dict, share_url: str, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("livetrade-cod — prima configurazione")
        self.setMinimumWidth(620)
        self.stack = QtWidgets.QStackedWidget()

        p1 = QtWidgets.QWidget()
        l1 = QtWidgets.QVBoxLayout(p1)
        l1.addWidget(QtWidgets.QLabel("<h3>1. Che lingue si parlano</h3>"))
        self.target = _combo(LANGS, settings["target"])
        form = QtWidgets.QFormLayout()
        form.addRow("La tua lingua:", self.target)
        l1.addLayout(form)
        l1.addWidget(QtWidgets.QLabel("Lingue dei compagni (metti anche la tua se qualcuno la parla):"))
        grid = QtWidgets.QGridLayout()
        self.lang_boxes = {}
        for i, (code, name) in enumerate(LANGS):
            box = QtWidgets.QCheckBox(name)
            box.setChecked(code in settings["languages"])
            self.lang_boxes[code] = box
            grid.addWidget(box, i // 5, i % 5)
        l1.addLayout(grid)
        l1.addWidget(_note("Tutto viene tradotto verso la tua lingua; chi la parla già non viene tradotto e lo senti "
                           "com'è. Meno lingue dei compagni = riconoscimento più sicuro. La traduzione a voce esiste "
                           "per italiano, inglese, spagnolo, francese e portoghese; per le altre restano i sottotitoli."))
        l1.addStretch(1)

        p2 = QtWidgets.QWidget()
        l2 = QtWidgets.QVBoxLayout(p2)
        l2.addWidget(QtWidgets.QLabel("<h3>2. Da dove ascoltare la chat vocale</h3>"))
        self.chooser = LineChooser(settings, devices)
        l2.addWidget(self.chooser)
        l2.addWidget(_note("Warzone va messo in «finestra senza bordi»: in schermo intero esclusivo i sottotitoli "
                           "non si vedono."))
        l2.addStretch(1)

        p3 = QtWidgets.QWidget()
        l3 = QtWidgets.QVBoxLayout(p3)
        l3.addWidget(QtWidgets.QLabel("<h3>3. Aiutare a migliorare le traduzioni</h3>"))
        l3.addWidget(_note(SHARE_TEXT))
        self.share = QtWidgets.QCheckBox("Invia automaticamente il testo delle frasi alla fine di ogni sessione")
        self.share.setChecked(bool(settings["share"]) and bool(share_url))
        self.share.setEnabled(bool(share_url))
        l3.addWidget(self.share)
        if not share_url:
            l3.addWidget(_note("In questa versione non c'è ancora un indirizzo di raccolta: non viene inviato niente."))
        l3.addStretch(1)

        for page in (p1, p2, p3):
            self.stack.addWidget(page)
        self.back = QtWidgets.QPushButton("Indietro")
        self.next = QtWidgets.QPushButton("Avanti")
        self.back.clicked.connect(lambda: self._go(-1))
        self.next.clicked.connect(lambda: self._go(1))
        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        buttons.addWidget(self.back)
        buttons.addWidget(self.next)
        lay = QtWidgets.QVBoxLayout(self)
        lay.addWidget(self.stack)
        lay.addLayout(buttons)
        self._go(0)

    def _go(self, step: int) -> None:
        i = self.stack.currentIndex() + step
        if i >= self.stack.count():
            s = self.settings
            s["target"] = self.target.currentData()
            s["languages"] = [c for c, b in self.lang_boxes.items() if b.isChecked()] or [s["target"]]
            self.chooser.apply(s)
            s["share"] = self.share.isChecked()
            s["first_run_done"] = True
            self.accept()
            return
        self.stack.setCurrentIndex(i)
        self.back.setEnabled(i > 0)
        self.next.setText("Fine" if i == self.stack.count() - 1 else "Avanti")


class MainWindow(QtWidgets.QMainWindow):
    share_done = QtCore.Signal(str)
    update_found = QtCore.Signal(str, str)
    update_done = QtCore.Signal(bool, str)

    def __init__(self, settings: dict | None = None, devices: dict | None = None) -> None:
        super().__init__()
        self.cfg = load_config("config.toml" if Path("config.toml").is_file() else None)
        self.settings = settings if settings is not None else load_settings()
        self.devices = devices if devices is not None else audio_devices()
        self.proc: QtCore.QProcess | None = None
        self.setWindowTitle(f"livetrade-cod {__version__} — traduzione live della chat di gioco")
        self.resize(940, 760)
        self.setWindowIcon(theme.app_icon())
        header = QtWidgets.QFrame()
        header.setObjectName("header")
        row = QtWidgets.QHBoxLayout(header)
        row.setContentsMargins(18, 10, 18, 10)
        icon = QtWidgets.QLabel()
        icon.setPixmap(theme.emblem(128).scaled(56, 56, QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                                                QtCore.Qt.TransformationMode.SmoothTransformation))
        brand = QtWidgets.QLabel("LIVETRADE-COD")
        brand.setObjectName("brand")
        tagline = QtWidgets.QLabel("RADIO DA CAMPO · TRADUTTORE DI SQUADRA")
        tagline.setObjectName("tagline")
        self.status = QtWidgets.QLabel()
        self.status.setObjectName("status")
        self.vu = theme.VuMeter()
        self.lamp = theme.Lamp()
        names = QtWidgets.QVBoxLayout()
        names.setSpacing(0)
        names.addWidget(brand)
        names.addWidget(tagline)
        row.addWidget(icon)
        row.addSpacing(10)
        row.addLayout(names)
        row.addStretch(1)
        row.addWidget(self.status)
        row.addWidget(self.lamp)
        row.addSpacing(10)
        row.addWidget(self.vu)
        tabs = QtWidgets.QTabWidget()
        self.tabs = tabs
        tabs.addTab(self._tab_run(), "TRADUZIONE")
        tabs.addTab(self._tab_registry(), "REGISTRO")
        tabs.addTab(self._tab_privacy(), "CONDIVISIONE")
        tabs.currentChanged.connect(lambda i: self._load_sessions() if i == 1 else None)
        central = theme.Chassis()
        col = QtWidgets.QVBoxLayout(central)
        col.setContentsMargins(10, 10, 10, 22)
        col.setSpacing(8)
        self.banner = QtWidgets.QFrame()
        self.banner.setObjectName("banner")
        brow = QtWidgets.QHBoxLayout(self.banner)
        brow.setContentsMargins(12, 6, 6, 6)
        self.banner_text = QtWidgets.QLabel()
        self.banner_text.setWordWrap(True)
        self.banner_button = QtWidgets.QPushButton("AGGIORNA")
        self.banner_button.clicked.connect(self._update_program)
        brow.addWidget(self.banner_text, 1)
        brow.addWidget(self.banner_button)
        self.banner.hide()
        col.addWidget(header)
        col.addWidget(self.banner)
        col.addWidget(tabs, 1)
        self.setCentralWidget(central)
        self._set_status("FERMO", "idle")
        self.share_done.connect(self._log)
        self.update_found.connect(self._show_update)
        self.update_done.connect(self._update_finished)

    # ---- scheda Traduzione ----------------------------------------------------------------------

    def _tab_run(self) -> QtWidgets.QWidget:
        s, d = self.settings, self.devices
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(16, 6, 16, 14)

        box = QtWidgets.QGroupBox("LINGUE")
        row = QtWidgets.QHBoxLayout(box)
        self.target = _combo(LANGS, s["target"])
        row.addWidget(QtWidgets.QLabel("La tua:"))
        row.addWidget(self.target)
        row.addSpacing(12)
        row.addWidget(QtWidgets.QLabel("Compagni:"))
        self.lang_boxes = {}
        for code, name in LANGS[:7]:
            b = QtWidgets.QCheckBox(code.upper())
            b.setToolTip(name)
            b.setChecked(code in s["languages"])
            self.lang_boxes[code] = b
            row.addWidget(b)
        row.addStretch(1)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox("ASCOLTO DELLA CHAT VOCALE")
        v = QtWidgets.QVBoxLayout(box)
        self.chooser = LineChooser(s, d)
        v.addWidget(self.chooser)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox("COSA VUOI")
        grid = QtWidgets.QGridLayout(box)
        self.overlay = QtWidgets.QCheckBox("Sottotitoli sopra il gioco")
        self.show_source = QtWidgets.QCheckBox("con la frase originale")
        self.latency = QtWidgets.QCheckBox("con i millisecondi")
        self.speak = QtWidgets.QCheckBox("Traduzione detta in cuffia")
        self.passthrough = QtWidgets.QCheckBox("Voce originale in diretta (chi parla la tua lingua lo senti com'è)")
        outs = [("", f"Uscita predefinita ({d['default'] or 'cuffie'})")] + [(n, n) for n in d["outputs"]]
        self.voice_out = _combo(outs, s["voice_out"])
        self.asr = _combo([("whisper", "Whisper — più preciso, usa la scheda video"),
                           ("parakeet", "Parakeet — leggero, usa la CPU, scheda video libera per il gioco")], s["asr"])
        self.silence = QtWidgets.QSpinBox()
        self.silence.setRange(150, 1000)
        self.silence.setSingleStep(50)
        self.silence.setSuffix(" ms")
        self.silence.setValue(int(s["silence_ms"]))
        self.silence.setToolTip("Silenzio che chiude la frase. Più basso = traduzione prima, ma frasi spezzate alle pause.")
        for w, key in ((self.overlay, "overlay"), (self.show_source, "show_source"), (self.latency, "latency"),
                       (self.speak, "speak"), (self.passthrough, "passthrough")):
            w.setChecked(bool(s[key]))

        def target_changed() -> None:   # la voce sintetica esiste solo per alcune lingue
            ok = self.target.currentData() in VOICE_LANGS
            self.speak.setEnabled(ok)
            self.speak.setText("Traduzione detta in cuffia" if ok else
                               "Traduzione detta in cuffia (nessuna voce per questa lingua: solo sottotitoli)")

        self.target.currentIndexChanged.connect(target_changed)
        target_changed()
        grid.addWidget(self.overlay, 0, 0)
        grid.addWidget(self.show_source, 0, 1)
        grid.addWidget(self.latency, 0, 2)
        grid.addWidget(self.speak, 1, 0)
        grid.addWidget(QtWidgets.QLabel("su:"), 1, 1, QtCore.Qt.AlignmentFlag.AlignRight)
        grid.addWidget(self.voice_out, 1, 2)
        grid.addWidget(self.passthrough, 2, 0, 1, 3)
        grid.addWidget(QtWidgets.QLabel("Riconoscitore:"), 3, 0)
        grid.addWidget(self.asr, 3, 1, 1, 2)
        grid.addWidget(QtWidgets.QLabel("Fine frase dopo:"), 4, 0)
        grid.addWidget(self.silence, 4, 1)
        grid.setColumnStretch(2, 1)
        lay.addWidget(box)

        box = QtWidgets.QGroupBox("LA TUA VOCE TRADOTTA VERSO I COMPAGNI (RICHIEDE VB-CABLE)")
        box.setCheckable(True)
        box.setChecked(bool(s["mic_on"]))
        self.mic_box = box
        row = QtWidgets.QHBoxLayout(box)
        self.mic = _combo([("", "Microfono predefinito")] + [(n, n) for n in d["mics"]], s["mic"])
        self.mic_target = _combo([(c, n) for c, n in LANGS if c in VOICE_LANGS], s["mic_target"])
        self.mic_output = _combo([(n, n) for n in d["outputs"]] or [("CABLE Input", "CABLE Input")], s["mic_output"])
        for label, w in (("Microfono:", self.mic), ("ti sentono in:", self.mic_target), ("microfono virtuale:", self.mic_output)):
            row.addWidget(QtWidgets.QLabel(label))
            row.addWidget(w)
        lay.addWidget(box)

        row = QtWidgets.QHBoxLayout()
        self.start = QtWidgets.QPushButton("AVVIA")
        self.start.setObjectName("go")
        self.start.setMinimumHeight(46)
        self.start.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.start.clicked.connect(self.toggle)
        wizard = QtWidgets.QPushButton("CONFIGURAZIONE GUIDATA")
        wizard.clicked.connect(self.run_wizard)
        row.addWidget(self.start, 1)
        row.addWidget(wizard)
        lay.addLayout(row)

        self.log = QtWidgets.QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(2000)
        self.log.setObjectName("log")
        self.log.setPlaceholderText("Qui compaiono le frasi riconosciute, le traduzioni e i tempi.")
        lay.addWidget(self.log, 1)
        if d.get("error"):
            self._log(f"Scheda audio non leggibile: {d['error']}")
        return page

    def collect(self) -> dict:
        s = self.settings
        s["target"] = self.target.currentData()
        s["languages"] = [c for c, b in self.lang_boxes.items() if b.isChecked()] or [s["target"]]
        self.chooser.apply(s)
        for w, key in ((self.overlay, "overlay"), (self.show_source, "show_source"), (self.latency, "latency"),
                       (self.speak, "speak"), (self.passthrough, "passthrough")):
            s[key] = w.isChecked()
        s["voice_out"], s["asr"], s["silence_ms"] = self.voice_out.currentData(), self.asr.currentData(), self.silence.value()
        s["mic_on"], s["mic"] = self.mic_box.isChecked(), self.mic.currentData()
        s["mic_target"], s["mic_output"] = self.mic_target.currentData(), self.mic_output.currentData()
        s["share"] = self.share.isChecked()
        return s

    def _set_status(self, text: str, state: str) -> None:
        self.status.setText(text)
        self.lamp.set_state(state)
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)

    def _set_running(self, running: bool) -> None:
        self.start.setText("FERMA" if running else "AVVIA")
        self.vu.set_active(running)
        self.start.setProperty("running", "true" if running else "false")
        self.start.style().unpolish(self.start)
        self.start.style().polish(self.start)

    def _log(self, text: str) -> None:
        self.log.appendPlainText(text.rstrip())

    def toggle(self) -> None:
        if self.proc is not None:
            self._set_status("CHIUSURA IN CORSO", "busy")
            self.start.setEnabled(False)
            self.proc.write(b"stop\n")
            QtCore.QTimer.singleShot(8000, lambda: self.proc and self.proc.kill())
            return
        s = self.collect()
        save_settings(s)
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
        self.proc.start(str(python if python.is_file() else sys.executable),
                        build_args(s, "config.toml" if Path("config.toml").is_file() else None))
        self._set_running(True)
        self._set_status("CARICO I MODELLI", "busy")
        self._log("Carico i modelli… (al primo avvio li scarica: può volerci qualche minuto)")

    def _read(self) -> None:
        for line in bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace").splitlines():
            if "Fetching" in line or "HF_TOKEN" in line or "symlinks" in line or "warnings.warn" in line:
                continue
            if line.startswith("Registro della sessione: "):
                self._session_file = line.split(": ", 1)[1].strip()
            self.vu.kick(1.0 if line.startswith("[") else 0.35)   # la lancetta salta a ogni frase
            if line.startswith("In ascolto"):
                self._set_status("IN ASCOLTO", "live")
            self._log(line)

    def _finished(self) -> None:
        self.proc = None
        self._set_running(False)
        self.start.setEnabled(True)
        self._set_status("FERMO", "idle")
        url = self.cfg.share_url
        if self.settings.get("share") and url and self._session_file and Path(self._session_file).is_file():
            path = self._session_file

            def work() -> None:
                from .share import send
                try:
                    self.share_done.emit(f"Condivisione: {send(path, url)} frasi inviate.")
                except Exception as exc:
                    self.share_done.emit(f"Condivisione non riuscita ({exc}). Le frasi restano nel registro.")

            threading.Thread(target=work, daemon=True).start()

    # ---- aggiornamenti ---------------------------------------------------------------------------

    def check_updates(self) -> None:
        """In un thread: avvisa se c'e' una versione nuova e scarica da solo frasario e glossario."""
        def work() -> None:
            from . import update

            info = update.check()
            if info is None:
                return
            try:
                changed = update.update_data(info)
                if changed:
                    self.share_done.emit("Traduzioni aggiornate: " + ", ".join(changed) + ". Valgono dal prossimo avvio.")
            except Exception as exc:
                self.share_done.emit(f"Aggiornamento del frasario non riuscito ({exc}).")
            if update.is_newer(str(info["version"])):
                self.update_found.emit(str(info["version"]), str(info.get("notes", "")))

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, version: str, notes: str) -> None:
        self.banner_text.setText(f"È disponibile la versione {version} (hai la {__version__}). {notes}")
        self.banner.show()

    def _update_program(self) -> None:
        if self.proc is not None:
            QtWidgets.QMessageBox.information(self, "livetrade-cod", "Ferma la traduzione prima di aggiornare.")
            return
        self.banner_button.setEnabled(False)
        self.banner_text.setText("Aggiornamento in corso… non chiudere il programma.")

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
            self.banner_text.setText(f"Aggiornamento non riuscito: {message}")
            return
        QtWidgets.QMessageBox.information(self, "livetrade-cod", f"Aggiornamento completato ({message}). Il programma si riavvia.")
        save_settings(self.collect())
        QtCore.QProcess.startDetached(sys.executable, ["-m", "livetrade_cod", "gui"], os.getcwd())
        QtWidgets.QApplication.quit()

    def run_wizard(self) -> None:
        s = self.collect()
        if Wizard(s, self.devices, self.cfg.share_url, self).exec():
            save_settings(s)
            QtWidgets.QMessageBox.information(self, "livetrade-cod", "Configurazione salvata. Riapri il programma per vederla applicata.")

    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        save_settings(self.collect())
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
        left.addWidget(QtWidgets.QLabel("Sessioni"))
        left.addWidget(self.sessions, 1)
        for text, fn in (("Analizza tutto", self._analyze), ("Apri la cartella", self._open_dir),
                         ("Elimina la sessione", self._delete_session)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            left.addWidget(b)
        lay.addLayout(left)
        self.table = QtWidgets.QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Ora", "Lingua", "Detto", "Tradotto", "Come", "Sicurezza"])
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
        names = {"frasario": "frasario", "mt": "traduttore", "uguale": "già nella tua lingua", "": "non tradotta"}
        for line in Path(item.data(QtCore.Qt.ItemDataRole.UserRole)).read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if "source" not in r:
                continue
            words = r.get("words") or []
            conf = sum(w[1] for w in words) / len(words) if words else 1.0
            lang = r["lang"].upper() + (" (tu)" if r.get("dir") == "microfono" else "")
            via = names.get(r.get("via", "mt" if r.get("translated") else ""), r.get("via", ""))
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
        dlg.setWindowTitle("Analisi del registro")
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
        ask = QtWidgets.QMessageBox.question(self, "livetrade-cod", f"Eliminare definitivamente la sessione {path.stem}?")
        if ask == QtWidgets.QMessageBox.StandardButton.Yes:
            path.unlink(missing_ok=True)
            self._load_sessions()

    # ---- scheda Condivisione --------------------------------------------------------------------

    def _tab_privacy(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        page.setObjectName("page")
        lay = QtWidgets.QVBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 14)
        text = QtWidgets.QLabel(SHARE_TEXT)
        text.setWordWrap(True)
        lay.addWidget(text)
        url = self.cfg.share_url
        self.share = QtWidgets.QCheckBox("Invia automaticamente il testo delle frasi alla fine di ogni sessione")
        self.share.setChecked(bool(self.settings["share"]) and bool(url))
        self.share.setEnabled(bool(url))
        lay.addWidget(self.share)
        lay.addWidget(_note(f"Indirizzo di raccolta: {url}" if url else
                            "In questa versione non c'è ancora un indirizzo di raccolta: non viene inviato niente."))
        preview = QtWidgets.QPushButton("Mostra cosa verrebbe inviato per l'ultima sessione")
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
            self.preview.setPlainText("Nessuna sessione nel registro.")
            return
        self.preview.setPlainText(json.dumps(build_payload(str(files[-1])), ensure_ascii=False, indent=2))


def main() -> int:
    app = QtWidgets.QApplication(sys.argv[:1])
    theme.apply(app)
    settings = load_settings()
    devices = audio_devices()
    if not settings["first_run_done"]:
        cfg = load_config("config.toml" if Path("config.toml").is_file() else None)
        if Wizard(settings, devices, cfg.share_url).exec():
            save_settings(settings)
    window = MainWindow(settings, devices)
    window.show()
    window.check_updates()
    return app.exec()
