"""Sintesi vocale con Kokoro (modello ONNX, libreria `kokoro-onnx`).

Kokoro non e' autoregressivo: produce un pezzo di testo tutto insieme. Per far partire prima la voce
il testo viene spezzato alle virgole e ai punti (`split_text`): il primo pezzo suona mentre si
sintetizzano gli altri.

Lingue con una voce in Kokoro v1.0: it, en, es, fr, pt (piu' hi, ja, zh). Non c'e' il tedesco.
"""
from __future__ import annotations

import collections
import re
import threading
from pathlib import Path

import numpy as np

from .config import SpeechConfig
from .i18n import t as tr

# lingua (codice a due lettere) -> codice eSpeak usato per trasformare il testo in fonemi
ESPEAK_LANG = {"it": "it", "en": "en-us", "es": "es", "fr": "fr-fr", "pt": "pt-br"}

_SPLIT_RE = re.compile(r"(?<=[,;:.!?…])\s+")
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


class Synthesizer:
    """Carica Kokoro una volta. `synthesize` restituisce audio float32 mono a `sample_rate` Hz."""

    sample_rate = 24000
    # valori di classe: bastano a un sintetizzatore costruito a mano (prove); __init__ ne crea di propri
    _pinned: dict = {}
    _create = threading.Lock()
    _stop = threading.Event()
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
        opts = rt.SessionOptions()
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")  # a riposo non occupa i core
        if cfg.cpu_threads > 0:
            opts.intra_op_num_threads = cfg.cpu_threads
        session = rt.InferenceSession(model, sess_options=opts, providers=providers)
        self.device = "cuda" if "CUDAExecutionProvider" in session.get_providers() else "cpu"
        self.kokoro = Kokoro.from_session(session, voices)
        self._known = set(self.kokoro.get_voices())
        self._cache: collections.OrderedDict = collections.OrderedDict()
        self._pinned: dict = {}            # voci del frasario preparate in anticipo: non escono mai dalla memoria
        self._create = threading.Lock()    # una sintesi alla volta (la voce dal vivo e la preparazione in sottofondo)
        self._stop = threading.Event()
        self.cache_hits = 0
        self.prewarmed = 0                 # pezzi del frasario pronti
        self.prewarm_new = 0               # ...di cui sintetizzati in questa sessione (gli altri letti dal disco)

    def voice_for(self, lang: str) -> str | None:
        voice = self.cfg.voices.get(lang)
        return voice if voice in self._known and lang in ESPEAK_LANG else None

    def can_speak(self, lang: str) -> bool:
        return self.voice_for(lang) is not None

    def synthesize(self, text: str, lang: str, speed: float | None = None, voice: str | None = None) -> np.ndarray:
        """`voice`: un'altra voce al posto di quella della lingua (una per compagno); se non esiste si usa la solita."""
        default = self.voice_for(lang)
        if default is None:
            raise ValueError(f"Nessuna voce per la lingua '{lang}'")
        voice = voice if voice in self._known else default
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
        with self._create:
            audio, rate = self.kokoro.create(text, voice=voice, speed=speed, lang=ESPEAK_LANG[lang])
        assert rate == self.sample_rate
        return np.asarray(audio, dtype="float32") * self.cfg.volume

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
        old = self._load_store(path)
        store: dict[str, np.ndarray] = {}
        unsaved = ready = 0
        for piece in pieces:
            if self._stop.is_set():
                break
            audio = old.get(piece)
            if audio is None:
                try:
                    audio = self._make(piece, voice, speed, lang)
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
