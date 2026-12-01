"""Sintesi vocale con Kokoro (modello ONNX, libreria `kokoro-onnx`).

Kokoro non e' autoregressivo: produce un pezzo di testo tutto insieme. Per far partire prima la voce
il testo viene spezzato alle virgole e ai punti (`split_text`): il primo pezzo suona mentre si
sintetizzano gli altri.

Lingue con una voce in Kokoro v1.0: it, en, es, fr, pt (piu' hi, ja, zh). Non c'e' il tedesco.
"""
from __future__ import annotations

import collections
import re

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
        self.cache_hits = 0

    def voice_for(self, lang: str) -> str | None:
        voice = self.cfg.voices.get(lang)
        return voice if voice in self._known and lang in ESPEAK_LANG else None

    def can_speak(self, lang: str) -> bool:
        return self.voice_for(lang) is not None

    def synthesize(self, text: str, lang: str, speed: float | None = None) -> np.ndarray:
        voice = self.voice_for(lang)
        if voice is None:
            raise ValueError(f"Nessuna voce per la lingua '{lang}'")
        speed = speed or self.cfg.speed
        key = (text, lang, round(speed, 2))
        if key in self._cache:   # in partita le frasi si ripetono: la seconda volta la voce parte subito
            self._cache.move_to_end(key)
            self.cache_hits += 1
            return self._cache[key]
        audio, rate = self.kokoro.create(text, voice=voice, speed=speed, lang=ESPEAK_LANG[lang])
        assert rate == self.sample_rate
        audio = np.asarray(audio, dtype="float32") * self.cfg.volume
        if self.cfg.cache_phrases > 0 and len(text) <= 80:
            self._cache[key] = audio
            while len(self._cache) > self.cfg.cache_phrases:
                self._cache.popitem(last=False)
        return audio

    def warmup(self, langs: list[str]) -> None:
        for lang in langs:
            if self.can_speak(lang):
                self.synthesize("ok", lang)
