"""Uscite testuali: console e file JSONL."""
from __future__ import annotations

import json
import sys

from .events import Subtitle
from .i18n import t as tr


def format_words(sub: Subtitle) -> str:
    parts = []
    for w in sub.words:
        if w.status == "uncertain":
            parts.append(f"{w.text}(?)")
        elif w.status == "corrected":
            parts.append(f"{w.text}(*)")
        else:
            parts.append(w.text)
    return " ".join(parts)


class ConsoleSink:
    def __init__(self, show_partials: bool = False) -> None:
        self.show_partials = show_partials

    def emit(self, sub: Subtitle) -> None:
        if not sub.final and not self.show_partials and not sub.part:
            return
        tag = (f"{sub.who} " if sub.who else "") + sub.src_lang.upper() + ("" if sub.final else " …")
        t = sub.timings
        line = f"[{tag}] {format_words(sub)}"
        if sub.translated:
            line += f"\n   => {(sub.chunk or sub.text) if sub.part and not sub.final else sub.text}"
        line += "\n" + tr("      audio {a}s | attesa VAD {v} | coda {q} | ASR {asr} | glossario {g} | MT {mt} | totale {tot} ms",
                          a=f"{t['audio_s']:.1f}", v=f"{t['vad_wait_ms']:.0f}", q=f"{t['queue_ms']:.0f}",
                          asr=f"{t['asr_ms']:.0f}", g=f"{t['repair_ms']:.1f}", mt=f"{t['mt_ms']:.0f}",
                          tot=f"{t['total_ms']:.0f}")
        print(line, flush=True)
        sys.stdout.flush()


class JsonlSink:
    def __init__(self, path: str) -> None:
        self._f = open(path, "w", encoding="utf-8")

    def emit(self, sub: Subtitle) -> None:
        if not sub.final:
            return
        self._f.write(json.dumps({
            "uid": sub.uid, "lang": sub.src_lang, "source": sub.src_text, "text": sub.text,
            "translated": sub.translated, "timings": sub.timings,
            "words": [[w.text, round(w.prob, 3), w.status] for w in sub.words],
        }, ensure_ascii=False) + "\n")
        self._f.flush()
