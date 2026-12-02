"""Riconoscimento del parlato con faster-whisper, con lingua limitata a quelle attese nel party."""
from __future__ import annotations

import re

import numpy as np

from .config import SAMPLE_RATE, AsrConfig
from .events import Word
from .runtime import resolve_device

# Frasi che Whisper inventa su silenzio o rumore: se il risultato e' solo questo, si scarta.
HALLUCINATIONS = [
    r"sottotitoli (creati|e revisione).*", r"amara\.org", r"thanks? (you )?for watching.*",
    r"gracias por ver.*", r"subt[ií]tulos (realizados|por).*", r"grazie (a tutti )?per (la visione|aver guardato).*",
    r"sous-titres.*", r"untertitel.*", r"please subscribe.*", r"iscrivetevi al canale.*",
]
_HALLU_RE = re.compile(r"^\W*(" + "|".join(HALLUCINATIONS) + r")\W*$", re.IGNORECASE)


_LATIN_LANGS = {"en", "es", "it", "fr", "de", "pt", "nl", "pl", "tr", "sv", "ro"}


def wrong_script(text: str, language: str) -> bool:
    """Vero se una lingua ad alfabeto latino esce in un altro alfabeto: chi parla usa una lingua fuori elenco."""
    if language not in _LATIN_LANGS:
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    foreign = sum(1 for c in letters if ord(c) > 0x024F)
    return foreign / len(letters) > 0.3


def join_words(raw: list[tuple[str, float]]) -> list[Word]:
    """Parole di Whisper con la loro confidenza. Un pezzo che non inizia con uno spazio continua la parola
    precedente: senza questo "c'è" e "l'ho" escono come "c 'è" e "l 'ho", e il traduttore li legge male."""
    out: list[Word] = []
    for text, prob in raw:
        piece = text.strip()
        if not piece:
            continue
        if out and not text[:1].isspace():
            out[-1] = Word(out[-1].text + piece, min(out[-1].prob, prob))
        else:
            out.append(Word(piece, prob))
    return out


class AsrResult:
    def __init__(self, language: str, text: str, words: list[Word], retried: bool,
                 detected: str = "", detected_prob: float = 0.0) -> None:
        self.language = language
        self.text = text
        self.words = words
        self.retried = retried
        self.detected = detected            # lingua sentita dal modello, prima della scelta tra quelle attese
        self.detected_prob = detected_prob


class Recognizer:
    def __init__(self, cfg: AsrConfig, hotwords: str = "", prefer: str = "") -> None:
        from faster_whisper import WhisperModel

        self.cfg = cfg
        self.hotwords = hotwords or None
        self.device, self.compute_type = resolve_device(cfg.device, cfg.compute_type)
        self.model = WhisperModel(cfg.model, device=self.device, compute_type=self.compute_type,
                                  cpu_threads=cfg.cpu_threads)
        self.languages = [l.lower() for l in cfg.languages]
        self.prefer = prefer.lower()   # lingua d'arrivo: nel dubbio vince lei (la frase resta non tradotta)

    def choose_language(self, detected: str, probs: dict[str, float], seconds: float = 0.0) -> str:
        """Lingua da usare, data quella rilevata da Whisper e le probabilita'. Di norma una di quelle attese;
        una lingua fuori elenco passa solo se e' netta (`outside_prob`) e l'audio non e' troppo corto."""
        if not self.languages:
            return detected
        if detected not in self.languages and self.cfg.outside_prob > 0 and seconds >= self.cfg.outside_min_s \
                and probs.get(detected, 0.0) >= self.cfg.outside_prob:
            return detected   # es. un compagno tedesco con il tedesco non in elenco: forzarlo a "inglese" da' testo inutile
        choice = detected if detected in self.languages else max(self.languages, key=lambda l: probs.get(l, 0.0))
        p = probs.get(self.prefer, 0.0)
        if self.prefer in self.languages and choice != self.prefer and p > 0 \
                and p * self.cfg.target_bias >= probs.get(choice, 0.0):
            choice = self.prefer
        return choice

    def detect(self, audio: np.ndarray) -> str:
        """Solo la lingua (un passaggio di encoder), per decidere a frase in corso."""
        if len(self.languages) == 1:
            return self.languages[0]
        language, _, all_probs = self.model.detect_language(audio)
        return self.choose_language(language, dict(all_probs or []), len(audio) / SAMPLE_RATE)

    def _run(self, audio: np.ndarray, language: str | None, word_conf: bool):
        return self.model.transcribe(
            audio,
            language=language,
            beam_size=self.cfg.beam_size,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            word_timestamps=word_conf,
            hotwords=self.hotwords,
            vad_filter=False,
        )

    def transcribe(self, audio: np.ndarray, final: bool = True) -> AsrResult | None:
        word_conf = self.cfg.word_confidence and final
        fixed = self.languages[0] if len(self.languages) == 1 else None
        segments, info = self._run(audio, fixed, word_conf)
        language, retried = info.language, False
        detected, detected_prob = info.language, float(getattr(info, "language_probability", 0.0) or 0.0)
        if fixed is None and self.languages:
            # Lingua fuori elenco, o testa a testa con la lingua d'arrivo: si ripete con quella scelta.
            choice = self.choose_language(language, dict(info.all_language_probs or []), len(audio) / SAMPLE_RATE)
            if choice != language:
                language = choice
                segments, info = self._run(audio, language, word_conf)
                retried = True
        words: list[Word] = []
        texts: list[str] = []
        for seg in segments:  # la decodifica avviene qui (generatore)
            if not (seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0) and seg.compression_ratio <= 2.4:
                texts.append(seg.text.strip())
                if word_conf and seg.words:
                    words += join_words([(w.word, float(w.probability)) for w in seg.words])
            # Una frase del VAD sta in una sola finestra di Whisper. Con le confidenze per parola
            # il modello tende a proseguire sul silenzio di coda e inventare testo: ci si ferma qui.
            break
        text = " ".join(t for t in texts if t).strip()
        if not text or _HALLU_RE.match(text) or wrong_script(text, language):
            return None
        if not words:
            words = [Word(w) for w in text.split()]
        return AsrResult(language, text, words, retried, detected, detected_prob)
