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
    committed: bool = False     # frase gia' emessa in anticipo (frasario): questo segnale la chiude soltanto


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
    part: int = 0               # modo a flusso: numero del pezzo di questa frase (0 = frase intera, come sempre)
    chunk: str = ""             # modo a flusso: solo il pezzo nuovo, quello che la voce deve ancora dire
    speaker: int = -1           # chi ha parlato: 0 = compagno A, 1 = B... -1 = non riconosciuto (o funzione spenta)
    own: bool = False           # senso inverso: e' una frase tua, dal tuo microfono
    voice: str = ""             # senso inverso, come la frase arriva ai compagni: tradotta (voce sintetica) |
                                # diretta (la tua voce vera, che stava gia' passando) | ripetuta (la tua voce vera,
                                # rimandata perche' la traduzione manca o e' incerta) | persa (non detta) |
                                # comando (non va ai compagni: `text` dice cosa ne e' stato)
    why: str = ""               # ...e perche' non e' stata tradotta: non_capita | incerta | non_tradotta | senza_voce

    @property
    def who(self) -> str:
        """Lettera del compagno, vuota se non si sa."""
        return chr(ord("A") + self.speaker % 26) + (str(self.speaker // 26 + 1) if self.speaker >= 26 else "") \
            if self.speaker >= 0 else ""
