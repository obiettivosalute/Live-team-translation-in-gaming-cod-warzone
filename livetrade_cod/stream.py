"""Modo a flusso: la traduzione esce a pezzi mentre uno sta ancora parlando.

Alternativa al modo a frase intera, scelta con `stream.enabled` (o `--mode flusso`). Il metodo e' quello di
whisper_streaming (LocalAgreement-2): la frase in corso viene ritrascritta a intervalli, e le parole su cui
due trascrizioni di fila concordano sono considerate stabili. Qui un pezzo stabile viene tradotto solo quando
chiude una clausola (virgola, punto...): un traduttore a cui si da' mezza clausola sbaglia.

L'ultima parola di ogni trascrizione sta sul bordo dell'audio e non conta mai come stabile: Whisper chiude
con un punto anche una frase tagliata a meta'.
"""
from __future__ import annotations

import time

from rapidfuzz import fuzz

from .config import SAMPLE_RATE, StreamConfig
from .events import Subtitle, Utterance, Word
from .phrasebook import normalize

_CLAUSE_END = ",.;:!?…"


def align(words: list[str], committed: str, n: int) -> int:
    """Quante parole di `words` corrispondono al testo gia' emesso `committed` (normalizzato). Di norma `n`;
    se il riconoscitore ha nel frattempo unito o spezzato una parola, il numero si sposta di poco."""
    best, best_score = min(n, len(words)), -1.0
    for k in range(max(0, n - 3), min(len(words), n + 3) + 1):
        score = fuzz.ratio(normalize(" ".join(words[:k])), committed)
        if score > best_score or (score == best_score and abs(k - n) < abs(best - n)):
            best, best_score = k, score
    return best


class Streamer:
    """Stato di una pipeline nel modo a flusso: cosa e' gia' stato emesso della frase in corso."""

    def __init__(self, cfg: StreamConfig) -> None:
        self.cfg = cfg
        self.chunks = 0          # pezzi emessi in tutta la sessione
        self._told = 0           # frase di cui la lingua e' gia' stata detta a chi la aspetta
        self._reset(0)

    def _reset(self, uid: int) -> None:
        self.uid = uid
        self.prev: list[str] | None = None
        self.prev_lang = ""
        self.n = 0                    # parole della trascrizione gia' emesse
        self.src: list[str] = []      # pezzi emessi, originale
        self.out: list[str] = []      # pezzi emessi, resa
        self.translated = False

    def feed(self, uid: int, words: list[str], language: str) -> list[str] | None:
        """Riceve una trascrizione della frase in corso; restituisce le parole di un pezzo nuovo e stabile."""
        if uid != self.uid:
            self._reset(uid)
        prev, prev_lang = self.prev, self.prev_lang
        self.prev, self.prev_lang = words, language
        if prev is None or prev_lang != language:
            return None
        if self.n:
            self.n = align(words, normalize(" ".join(self.src)), self.n)
        limit = min(len(prev), len(words)) - 1     # l'ultima parola e' sul bordo dell'audio
        k = 0
        while k < limit and normalize(prev[k]) == normalize(words[k]):
            k += 1
        if k <= self.n:
            return None
        end = 0
        for i in range(k - 1, self.n - 1, -1):     # l'ultima clausola chiusa, con la punteggiatura concorde
            if words[i][-1:] in _CLAUSE_END and prev[i].casefold() == words[i].casefold():
                end = i + 1
                break
        if end - self.n < self.cfg.min_words:
            end = k if k - self.n >= self.cfg.max_words else 0
        if not end:
            return None
        chunk, self.n = words[self.n:end], end
        self.src.append(" ".join(chunk))
        return chunk

    def partial(self, utt: Utterance, engine, target: str, on_language=None) -> Subtitle | None:
        """Lavora un parziale: se ne esce un pezzo stabile lo traduce e lo restituisce come sottotitolo.
        `on_language`: (uid, lingua), chiamata una volta per frase con la lingua della prima trascrizione riuscita."""
        t0 = time.perf_counter()
        result = engine.transcribe_partial(utt.audio)
        t1 = time.perf_counter()
        if result is None:
            return None
        if on_language is not None and utt.uid != self._told:
            self._told = utt.uid
            on_language(utt.uid, result.language)
        chunk = self.feed(utt.uid, result.text.split(), result.language)
        if not chunk:
            return None
        text, translated, via = engine.translate_text(" ".join(chunk), result.language, target)
        t2 = time.perf_counter()
        self.out.append(text)
        self.translated = self.translated or translated
        self.chunks += 1
        timings = {
            "audio_s": len(utt.audio) / SAMPLE_RATE, "vad_wait_ms": 0.0, "queue_ms": (t0 - utt.t_closed) * 1000,
            "asr_ms": (t1 - t0) * 1000, "repair_ms": 0.0, "mt_ms": (t2 - t1) * 1000,
            "total_ms": (t2 - utt.t_closed) * 1000,   # ritardo rispetto all'audio su cui il pezzo e' stato visto
        }
        source = " ".join(self.src)
        return Subtitle(utt.uid, False, result.language, source, " ".join(self.out) + " …", self.translated,
                        [Word(w) for w in source.split()], timings, via, target,
                        part=len(self.src), chunk=text if translated else "")

    def finish(self, sub: Subtitle, engine, target: str) -> None:
        """Frase chiusa: se dei pezzi sono gia' usciti, alla voce resta da dire solo la coda."""
        if sub.uid != self.uid or not self.src:
            return
        words = sub.src_text.split()
        k = align(words, normalize(" ".join(self.src)), sum(len(s.split()) for s in self.src))
        tail = " ".join(words[k:])
        sub.part, sub.chunk = len(self.src) + 1, ""
        if tail and sub.translated:
            t0 = time.perf_counter()
            text, translated, _ = engine.translate_text(tail, sub.src_lang, target)
            ms = (time.perf_counter() - t0) * 1000
            sub.timings["mt_ms"] = sub.timings.get("mt_ms", 0.0) + ms
            sub.timings["total_ms"] = sub.timings.get("total_ms", 0.0) + ms
            if translated:
                sub.chunk = text
