"""Riconoscimento "leggero": NVIDIA Parakeet TDT 0.6B v3 (ONNX) su CPU, tramite la libreria `onnx-asr`.

Seconda opzione rispetto a Whisper (`asr.backend = "parakeet"`). Non usa la scheda video: la GPU e la
sua memoria restano tutte al gioco. In cambio:
- copre 25 lingue europee (tra cui it, en, es, fr, de, pt), non le 99 di Whisper;
- non dice in che lingua e' la frase: la lingua viene dedotta dal testo trascritto (`lingua`),
  quindi su frasi di una o due parole e' meno sicura;
- non accetta suggerimenti di termini (`hotwords`): il glossario lavora solo dopo, su alias e somiglianza.
"""
from __future__ import annotations

import math

import numpy as np

from .asr import _HALLU_RE, AsrResult, wrong_script
from .config import SAMPLE_RATE, AsrConfig
from .events import Word


def words_from_tokens(tokens: list[str], logprobs: list[float] | None) -> list[Word]:
    """Riunisce i pezzi di parola (un token che inizia con spazio apre una parola) con la loro confidenza."""
    words: list[tuple[str, list[float]]] = []
    for i, tok in enumerate(tokens):
        lp = float(logprobs[i]) if logprobs is not None and i < len(logprobs) else 0.0
        if tok.startswith((" ", "▁")) or not words:
            words.append((tok.strip(" ▁"), [lp]))
        else:
            words[-1] = (words[-1][0] + tok, words[-1][1] + [lp])
    return [Word(text, math.exp(sum(lps) / len(lps))) for text, lps in words if text]


class TextLanguage:
    """Lingua di un testo, scelta solo tra quelle attese."""

    def __init__(self, languages: list[str]) -> None:
        from lingua import IsoCode639_1, Language, LanguageDetectorBuilder

        self._codes = {}
        for code in languages:
            try:
                self._codes[Language.from_iso_code_639_1(getattr(IsoCode639_1, code.upper()))] = code
            except (AttributeError, ValueError):
                pass
        self._detector = LanguageDetectorBuilder.from_languages(*self._codes).build() if len(self._codes) > 1 else None

    def probs(self, text: str) -> dict[str, float]:
        if self._detector is None:
            return {code: 1.0 for code in self._codes.values()}
        return {self._codes[c.language]: c.value for c in self._detector.compute_language_confidence_values(text)}


def session_options(cfg: AsrConfig):
    """Opzioni di onnxruntime per Parakeet: quanti thread, e se restano svegli tra un'operazione e l'altra."""
    import onnxruntime as rt

    opts = rt.SessionOptions()
    # Pochi thread e senza attesa attiva: altrimenti onnxruntime tiene occupati tutti i core anche
    # a riposo e rallenta traduttore e gioco (misurato: traduzione da 35 a 450 ms; l'attesa predefinita
    # dura 400 ms dopo ogni frase, 2 s di CPU buttati). Quattro thread: con due la frase dura il 30-50% in
    # piu', con sei il 10-20% in meno ma con il 10-17% di CPU in piu'.
    opts.intra_op_num_threads = cfg.cpu_threads if cfg.cpu_threads > 0 else 4
    spin_us = int(getattr(cfg, "spin_us", 0))
    opts.add_session_config_entry("session.intra_op.allow_spinning", "1" if spin_us > 0 else "0")
    if spin_us > 0:
        # Attesa attiva a tempo: i thread si fermano `spin_us` dopo l'ultima operazione, non 400 ms dopo.
        # Con 1000 la frase dura il 20% in meno a macchina libera (10% con il gioco che gira), al prezzo di
        # un 10-25% di CPU in piu'; ma con tutti i core occupati dura il 20-27% in PIU'. Per questo e' spenta.
        opts.add_session_config_entry("session.intra_op.spin_duration_us", str(spin_us))
    return opts


class ParakeetRecognizer:
    """Stessa interfaccia di `asr.Recognizer`."""

    def __init__(self, cfg: AsrConfig, hotwords: str = "", prefer: str = "") -> None:
        import onnx_asr

        self.cfg = cfg
        self.device, self.compute_type = "cpu", cfg.parakeet_quantization or "float32"
        self.model = onnx_asr.load_model(cfg.parakeet_model, quantization=cfg.parakeet_quantization or None,
                                         sess_options=session_options(cfg),
                                         providers=["CPUExecutionProvider"]).with_timestamps()
        self.prefer = prefer.lower()
        self._languages: list[str] = []
        self._recent: dict[str, float] = {}   # lingue delle ultime frasi dal testo chiaro, con peso che decade
        self._lid: TextLanguage | None = None
        self.languages = [l.lower() for l in cfg.languages]

    @property
    def languages(self) -> list[str]:
        return self._languages

    @languages.setter
    def languages(self, value: list[str]) -> None:   # cambia per il senso inverso (solo la tua lingua)
        self._languages = list(value)
        self._lid = TextLanguage(self._languages) if len(self._languages) > 1 else None

    def choose_language(self, probs: dict[str, float], learn: bool = False) -> str:
        """Lingua dal testo. Il testo di una frase breve dice poco ("Come on." e' italiano quanto inglese): li'
        conta chi ha parlato finora. Visto in partita: compagni inglesi lasciati non tradotti perche' la frase,
        quasi alla pari, veniva assegnata alla lingua d'arrivo."""
        if not probs:
            return self.prefer if self.prefer in self.languages else (self.languages[0] if self.languages else "en")
        top = max(probs.values())
        seen = sum(self._recent.values())
        if top >= self.cfg.recent_sure:
            if learn:
                for lang in self._recent:
                    self._recent[lang] *= 0.8
                best = max(probs, key=probs.get)
                self._recent[best] = self._recent.get(best, 0.0) + 1.0
        elif self.cfg.recent_weight > 0 and seen >= 1.0:
            probs = {l: p * (1.0 + self.cfg.recent_weight * self._recent.get(l, 0.0) / seen) for l, p in probs.items()}
        choice = max(probs, key=probs.get)
        p = probs.get(self.prefer, 0.0)
        if choice != self.prefer and p > 0 and p * self.cfg.target_bias >= probs[choice]:
            choice = self.prefer
        return choice

    def _language_of(self, text: str, learn: bool = False) -> str:
        if len(self.languages) == 1:
            return self.languages[0]
        return self.choose_language(self._lid.probs(text) if self._lid and text else {}, learn)

    def detect(self, audio: np.ndarray) -> str:
        """Lingua a frase in corso: si trascrive l'inizio e si guarda il testo. Non costa poco: su 0,9 s di
        audio 90 ms, e 220 ms di CPU (l'encoder ha un costo fisso). Con una lingua sola non c'e' niente da
        scegliere e la trascrizione non si fa."""
        if len(self.languages) == 1:
            return self.languages[0]
        return self._language_of(self.model.recognize(audio, sample_rate=SAMPLE_RATE).text.strip())

    def transcribe(self, audio: np.ndarray, final: bool = True) -> AsrResult | None:
        result = self.model.recognize(audio, sample_rate=SAMPLE_RATE)
        text = (result.text or "").strip()
        if not text or _HALLU_RE.match(text):
            return None
        language = self._language_of(text, learn=final)
        if wrong_script(text, language):
            return None
        words = words_from_tokens(result.tokens or [], result.logprobs) if self.cfg.word_confidence and final else []
        return AsrResult(language, text, words or [Word(w) for w in text.split()], False)
