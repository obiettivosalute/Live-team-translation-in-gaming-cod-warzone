"""Tipi di dato che passano tra gli stadi della pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class Utterance:
    """Un pezzo di parlato ritagliato dal VAD."""
    audio: np.ndarray           # float32 mono 16 kHz
    t_speech_end: float         # istante (perf_counter) in cui e' arrivato l'ultimo blocco con voce
    t_closed: float             # istante in cui il VAD ha chiuso la frase (o emesso il parziale)
    final: bool = True
    uid: int = 0
    spec: bool = False          # tentativo anticipato: stessa frase del finale se nessuno riprende a parlare
    probe: bool = False         # inizio di frase, solo per riconoscere la lingua


@dataclass
class Word:
    text: str
    prob: float = 1.0
    status: str = "ok"          # ok | corrected | uncertain | term


@dataclass
class Subtitle:
    uid: int
    final: bool
    src_lang: str
    src_text: str
    text: str                   # testo da mostrare (tradotto, o originale se gia' nella lingua voluta)
    translated: bool
    words: list[Word] = field(default_factory=list)   # parole dell'originale con stato
    timings: dict[str, float] = field(default_factory=dict)  # millisecondi per stadio
    via: str = ""               # frasario | mt | uguale (era gia' nella lingua d'arrivo) | "" (non tradotta)
    tgt_lang: str = ""          # lingua in cui e' `text`
    detected: str = ""          # lingua sentita dal riconoscitore prima di ogni scelta (puo' essere fuori elenco)
    detected_prob: float = 0.0
