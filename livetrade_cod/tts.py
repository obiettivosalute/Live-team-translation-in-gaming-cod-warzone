"""Sintesi vocale con Kokoro (modello ONNX, libreria `kokoro-onnx`).

Kokoro non e' autoregressivo: produce un pezzo di testo tutto insieme. Per far partire prima la voce
il testo viene spezzato alle virgole e ai punti (`split_text`): il primo pezzo suona mentre si
sintetizzano gli altri.

Lingue con una voce in Kokoro v1.0: it, en, es, fr, pt (piu' hi, ja, zh). Le altre (tedesco, polacco, russo,
olandese, turco, arabo) le dice Piper (`piper_voice`), un modello per lingua caricato solo quando serve.

Dove va il tempo (misurato su CPU): il 99,5% e' la rete, il resto (fonemi di eSpeak 0,1-0,4 ms, lettura della
voce 0,4 ms, rifinitura 0,3-1 ms) non conta. La rete costa in proporzione alla durata dell'audio: circa 70 ms
fissi piu' 150 ms per ogni secondo di voce.
"""
from __future__ import annotations

import collections
import os
import re
import threading
import time
from pathlib import Path

import numpy as np

from .config import SpeechConfig
from .i18n import t as tr
from .piper_voice import PiperVoice, is_piper

# lingua (codice a due lettere) -> codice eSpeak usato per trasformare il testo in fonemi
ESPEAK_LANG = {"it": "it", "en": "en-us", "es": "es", "fr": "fr-fr", "pt": "pt-br"}

# Tetto ai thread della rete quando `cpu_threads` e' 0. onnxruntime ne prende uno per core fisico, core E compresi:
# 16 su un i9-12900KF. Li' gli ultimi quattro non fanno partire prima la voce, consumano e basta. Misurato su
# pezzi di 1,3 / 2,2 / 7,6 s di voce, con un gioco finto che occupa 10 core: 16 thread 303 / 456 / 1334 ms e
# 1,9 / 2,9 / 9,5 s di CPU; 12 thread 300 / 458 / 1356 ms e 1,7 / 2,6 / 8,4 s (a macchina libera fino al 26% di
# CPU in meno). Scendere ancora costa ritardo proprio mentre si gioca: 8 thread +10-15%, 6 thread +30%, 4 +50%
# (a macchina libera invece 8 thread vanno come 16, con il 35% di CPU in meno).
#
# Dalla 0.11.2 il tetto e' 8, non 12: quelle prove guardavano solo quanto presto parte la voce. Guardando anche il
# gioco (finto: 12 processi che a 120 fotogrammi al secondo fanno 4 ms di lavoro, voce che sintetizza quasi di
# continuo), con 12 thread il 22% dei fotogrammi dura oltre una volta e mezza, con 8 il 15%, con 4 il 6%: i thread
# della voce finiscono sulla seconda meta' dei core veloci, quelli che usa il gioco. La sintesi passa da 423 a
# 483 ms (548 con 4 thread). Solo sui core efficienti il gioco non se ne accorge (1,3%) ma la voce raddoppia (830 ms).
MAX_THREADS = 8

_SPLIT_RE = re.compile(r"(?<=[,;:.!?…،؛؟])\s+")
_NOISE_RE = re.compile(r"\(\?\)|\(\*\)|XZQ\d+|[\[\]{}<>|_*#]")


def clean_text(text: str) -> str:
    """Toglie i segni che servono ai sottotitoli ma che letti ad alta voce sono rumore."""
    text = _NOISE_RE.sub(" ", text)
    text = re.sub(r"\.{2,}|…", ".", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


def split_text(text: str, first_min_chars: int = 18, min_chars: int = 40) -> list[str]:
    """Spezza alle pause naturali. Il primo pezzo e' corto (voce che parte prima), gli altri piu'
    lunghi (meno giunture udibili). Senza punteggiatura il testo resta intero."""
    parts = [p for p in _SPLIT_RE.split(text.strip()) if p]
    out: list[str] = []
    buf = ""
    for part in parts:
        buf = f"{buf} {part}".strip()
        if len(buf) >= (min_chars if out else first_min_chars):
            out.append(buf)
            buf = ""
    if buf:
        if out and len(buf) < first_min_chars:
            out[-1] = f"{out[-1]} {buf}"
        else:
            out.append(buf)
    return out


def resample(audio: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Cambia frequenza di campionamento passando dallo spettro: per una frase di pochi secondi costa meno di
    un millisecondo e non aggiunge il velo metallico dell'interpolazione lineare."""
    if src == dst or len(audio) < 2:
        return np.asarray(audio, dtype="float32")
    n = int(round(len(audio) * dst / src))
    return (np.fft.irfft(np.fft.rfft(audio), n) * (n / len(audio))).astype("float32")


def trim_silence(audio: np.ndarray, rate: int, db: float = -40.0, lead_ms: float = 10.0,
                 tail_ms: float = 100.0) -> np.ndarray:
    """Toglie il silenzio prima del primo suono e dopo l'ultimo: la voce si sente prima e occupa meno tempo.

    `kokoro-onnx` taglia gia' (a -60 dB, su finestre di 85 ms) ma lascia in media 40 ms prima del primo suono
    udibile (fino a 120; 330 sul francese "Hé") e 87 ms dopo l'ultimo (183 con la voce inglese). Qui il suono
    comincia dove l'ampiezza supera `db` rispetto al picco del pezzo; se ne tengono `lead_ms` prima e `tail_ms`
    dopo, sfumati per non far sentire uno schiocco. `db` = 0 lascia l'audio com'e'.

    Misurato su 90 frasi ritrascritte dal riconoscitore: a -40 dB con 10 ms le parole capite sono le stesse
    (99,2% contro 98,2% senza taglio); l'inizio delle frasi si perde solo scendendo a -20 dB senza margine.
    Tagliare un audio gia' tagliato non lo cambia: per questo vale anche per le voci gia' salvate su disco."""
    if db >= 0 or not len(audio):
        return audio
    level = np.abs(audio)
    loud = np.flatnonzero(level > float(level.max()) * 10 ** (db / 20))
    if not len(loud):
        return audio
    lead, tail = int(lead_ms * rate / 1000), int(tail_ms * rate / 1000)
    start, end = max(0, int(loud[0]) - lead), min(len(audio), int(loud[-1]) + 1 + tail)
    if start == 0 and end == len(audio):
        return audio
    out = audio[start:end].copy()
    fade = min(lead, tail)   # la sfumatura sta tutta nel margine tenuto: il suono non viene toccato
    if fade and start:
        out[:fade] *= np.linspace(0.0, 1.0, fade, dtype="float32")
    if fade and end < len(audio):
        out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype="float32")
    return out


def session_options(cfg: SpeechConfig):
    """Opzioni di onnxruntime per la rete della voce: nessuna attesa attiva e non piu' thread di quelli che servono."""
    import onnxruntime as rt

    opts = rt.SessionOptions()
    # Senza attesa attiva i thread a riposo non occupano i core (con quella predefinita di onnxruntime il processo
    # brucia 0,6-0,9 s di CPU nei 200 ms dopo ogni frase). Provata anche accesa solo durante la sintesi
    # (`session.force_spinning_stop`, `session.intra_op.spin_duration_us`): la voce non parte prima
    # (307 contro 309 ms) e costa il 25-70% di CPU in piu'.
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    if cfg.cpu_threads > 0:
        opts.intra_op_num_threads = cfg.cpu_threads
    elif (os.cpu_count() or 0) > 2 * MAX_THREADS:   # solo dove onnxruntime ne prenderebbe di piu'
        opts.intra_op_num_threads = MAX_THREADS
    return opts


class Synthesizer:
    """Carica Kokoro una volta. `synthesize` restituisce audio float32 mono a `sample_rate` Hz."""

    sample_rate = 24000
    # valori di classe: bastano a un sintetizzatore costruito a mano (prove); __init__ ne crea di propri
    _pinned: dict = {}
    _create = threading.Lock()
    _stop = threading.Event()
    _live_until = 0.0
    _piper: dict = {}
    _piper_loading: set = set()
    _piper_lock = threading.Lock()
    prewarmed = 0
    prewarm_new = 0

    def __init__(self, cfg: SpeechConfig) -> None:
        import onnxruntime as rt
        from huggingface_hub import hf_hub_download
        from kokoro_onnx import Kokoro

        self.cfg = cfg
        model = cfg.model_path or hf_hub_download(cfg.model_repo, cfg.model_file)
        voices = cfg.voices_path or hf_hub_download(cfg.model_repo, cfg.voices_file)
        available = rt.get_available_providers()
        want_gpu = cfg.compute in ("cuda", "auto") and "CUDAExecutionProvider" in available
        if cfg.compute == "cuda" and not want_gpu:
            print(tr("ATTENZIONE: voce su GPU richiesta ma onnxruntime-gpu non è installato: uso la CPU."))
        providers = (["CUDAExecutionProvider"] if want_gpu else []) + ["CPUExecutionProvider"]
        session = rt.InferenceSession(model, sess_options=session_options(cfg), providers=providers)
        self.device = "cuda" if "CUDAExecutionProvider" in session.get_providers() else "cpu"
        self.kokoro = Kokoro.from_session(session, voices)
        self._known = set(self.kokoro.get_voices())
        self._cache: collections.OrderedDict = collections.OrderedDict()
        self._pinned: dict = {}            # voci del frasario preparate in anticipo: non escono mai dalla memoria
        self._piper: dict[str, PiperVoice] = {}   # voci Piper caricate, per nome
        self._piper_loading: set[str] = set()
        self._piper_lock = threading.Lock()
        self._create = threading.Lock()    # una voce dal vivo alla volta (ascolto e microfono)
        self._stop = threading.Event()
        self._live_until = 0.0             # fino a quando la preparazione del frasario lascia il passo alla voce dal vivo
        self.cache_hits = 0
        self.prewarmed = 0                 # pezzi del frasario pronti
        self.prewarm_new = 0               # ...di cui sintetizzati in questa sessione (gli altri letti dal disco)

    def voice_for(self, lang: str) -> str | None:
        voice = self.cfg.voices.get(lang)
        return voice if is_piper(voice) or voice in self._known and lang in ESPEAK_LANG else None

    def can_speak(self, lang: str) -> bool:
        return self.voice_for(lang) is not None

    def ready(self, lang: str) -> bool:
        """Vero se per parlare in questa lingua non c'e' da caricare (o scaricare) una voce adesso."""
        voice = self.voice_for(lang)
        return voice is not None and (not is_piper(voice) or voice in self._piper)

    def _load_piper(self, voice: str) -> PiperVoice:
        with self._piper_lock:
            if voice not in self._piper:
                self._piper[voice] = PiperVoice(voice, session_options(self.cfg))
            return self._piper[voice]

    def prepare_async(self, lang: str) -> None:
        """Carica in sottofondo la voce di una lingua scelta a partita in corso."""
        voice = self.voice_for(lang)
        if voice is None or self.ready(lang) or voice in self._piper_loading:
            return
        self._piper_loading.add(voice)

        def load() -> None:
            try:
                self._load_piper(voice)
            except Exception as exc:   # rete assente: si riprova alla prossima frase o al prossimo comando
                print(tr("ERRORE: {error}", error=repr(exc)), flush=True)
            finally:
                self._piper_loading.discard(voice)

        threading.Thread(target=load, daemon=True).start()

    def synthesize(self, text: str, lang: str, speed: float | None = None, voice: str | None = None) -> np.ndarray:
        """`voice`: un'altra voce al posto di quella della lingua (una per compagno); se non esiste si usa la solita."""
        default = self.voice_for(lang)
        if default is None:
            raise ValueError(f"Nessuna voce per la lingua '{lang}'")
        voice = voice if is_piper(voice) or voice in self._known and not is_piper(default) else default
        speed = speed or self.cfg.speed
        key = (text, lang, round(speed, 2)) if voice == default else (text, lang, round(speed, 2), voice)
        if key in self._pinned:
            self.cache_hits += 1
            return self._pinned[key]
        if key in self._cache:   # in partita le frasi si ripetono: la seconda volta la voce parte subito
            self._cache.move_to_end(key)
            self.cache_hits += 1
            return self._cache[key]
        audio = self._make(text, voice, speed, lang)
        if self.cfg.cache_phrases > 0 and len(text) <= 80:
            self._cache[key] = audio
            while len(self._cache) > self.cfg.cache_phrases:
                self._cache.popitem(last=False)
        return audio

    def _make(self, text: str, voice: str, speed: float, lang: str) -> np.ndarray:
        """Sintesi dal vivo. Passa davanti alla preparazione del frasario (`prewarm`), che finche' `_live_until` non
        e' passato non comincia altri pezzi; quello che il frasario ha gia' in corso non viene aspettato, gli si
        lavora accanto (la sessione di onnxruntime lo permette, e i fonemi hanno il loro lucchetto in kokoro-onnx).
        Misurato su 30 frasi dette durante la preparazione: 435 ms di mediana e mai oltre 553, contro i 490 e fino
        a 749 di quando la frase aspettava il suo turno dietro lo stesso lucchetto."""
        self._live_until = float("inf")
        with self._create:
            # di nuovo: la voce dal vivo che ha appena lasciato il lucchetto (ascolto e microfono insieme) ha fatto
            # partire la pausa, e il frasario riprenderebbe mentre questa e' ancora in sintesi
            self._live_until = float("inf")
            try:
                return self._render(text, voice, speed, lang)
            finally:
                self._live_until = time.monotonic() + self.cfg.prewarm_pause_s

    def _render(self, text: str, voice: str, speed: float, lang: str) -> np.ndarray:
        if is_piper(voice):
            piper = self._load_piper(voice)
            return self._trim(resample(piper.synthesize(text, speed), piper.rate, self.sample_rate)) * self.cfg.volume
        audio, rate = self.kokoro.create(text, voice=voice, speed=speed, lang=ESPEAK_LANG[lang])
        assert rate == self.sample_rate
        return self._trim(np.asarray(audio, dtype="float32")) * self.cfg.volume

    def _trim(self, audio: np.ndarray) -> np.ndarray:
        return trim_silence(audio, self.sample_rate, self.cfg.trim_db, self.cfg.trim_lead_ms, self.cfg.trim_tail_ms)

    # --- voci del frasario preparate in anticipo -------------------------------------------------

    def _store_path(self, lang: str, voice: str, speed: float) -> Path | None:
        if not self.cfg.cache_dir:
            return None
        model = Path(self.cfg.model_path or self.cfg.model_file).stem
        return Path(self.cfg.cache_dir) / f"{model}_{lang}_{voice}_{speed:g}_{self.cfg.volume:g}.npz"

    @staticmethod
    def _load_store(path: Path | None) -> dict[str, np.ndarray]:
        if path is None or not path.is_file():
            return {}
        try:
            with np.load(path, allow_pickle=False) as data:
                return {str(t): data[f"a{i}"].astype("float32") / 32767 for i, t in enumerate(data["texts"])}
        except Exception:   # file troncato o di un'altra versione: si rifa'
            return {}

    @staticmethod
    def _save_store(path: Path, store: dict[str, np.ndarray]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.stem + ".tmp.npz")
        arrays = {f"a{i}": (np.clip(a, -1, 1) * 32767).astype("int16") for i, a in enumerate(store.values())}
        np.savez_compressed(tmp, texts=np.array(list(store), dtype=str), **arrays)
        tmp.replace(path)

    def prewarm(self, texts: list[str], lang: str, speed: float | None = None) -> int:
        """Prepara la voce di frasi che si sa gia' di dover dire (le rese del frasario). Le voci gia' fatte in
        una sessione precedente si leggono dal disco; le altre si sintetizzano adesso e si salvano.
        Restituisce quanti pezzi sono pronti per questa lingua."""
        voice = self.voice_for(lang)
        if voice is None:
            return 0
        speed = round(speed or self.cfg.speed, 2)
        pieces: list[str] = []
        for text in texts:
            text = clean_text(text)
            if text:
                pieces += split_text(text, self.cfg.first_chunk_chars, self.cfg.chunk_chars)
        pieces = list(dict.fromkeys(pieces))
        path = self._store_path(lang, voice, speed)
        # i file salvati dalle versioni precedenti hanno ancora il silenzio in testa e in coda: si toglie leggendoli
        old = {text: self._trim(audio) for text, audio in self._load_store(path).items()}
        store: dict[str, np.ndarray] = {}
        unsaved = ready = 0
        for piece in pieces:
            audio = old.get(piece)
            # prima la voce dal vivo: si aspetta che finisca e che passi la pausa (il resto della frase arriva subito)
            while audio is None and time.monotonic() < self._live_until and not self._stop.wait(0.02):
                pass
            if self._stop.is_set():
                break
            if audio is None:
                try:
                    audio = self._render(piece, voice, speed, lang)
                except Exception:   # una frase che la sintesi non digerisce: si salta
                    continue
                unsaved += 1
                self.prewarm_new += 1
            store[piece] = audio
            self._pinned[(piece, lang, speed)] = audio
            ready += 1
            self.prewarmed += 1
            if path is not None and unsaved >= 25:   # a rate: una chiusura a meta' non butta il lavoro fatto
                self._save_store(path, {**old, **store})
                unsaved = 0
        if path is not None and unsaved:
            self._save_store(path, {**old, **store})
        return ready

    def prewarm_async(self, jobs: list[tuple[list[str], str]], on_done=None) -> threading.Thread:
        """Come `prewarm`, in sottofondo, una lingua dopo l'altra. `jobs` = [(frasi, lingua)]."""
        def work() -> None:
            try:
                # prima la velocita' normale per tutte le lingue, poi quella usata quando c'e' gia' una voce in coda
                for speed in dict.fromkeys([self.cfg.speed, max(self.cfg.speed, self.cfg.backlog_speed)]):
                    for texts, lang in jobs:
                        self.prewarm(texts, lang, speed)
                if on_done and not self._stop.is_set():
                    on_done()
            except Exception as exc:   # la preparazione e' un di piu': non deve fermare niente
                print(tr("ERRORE: {error}", error=repr(exc)), flush=True)

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        return thread

    def stop_prewarm(self) -> None:
        self._stop.set()

    def warmup(self, langs: list[str]) -> None:
        for lang in langs:
            if self.can_speak(lang):
                self.synthesize("ok", lang)
