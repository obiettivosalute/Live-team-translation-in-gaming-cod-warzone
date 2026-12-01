"""Raccolta dei tempi per stadio: una riga per frase su CSV e un riepilogo a fine sessione."""
from __future__ import annotations

import csv
import statistics
import threading

from .i18n import t as tr

STAGES = ["audio_s", "vad_wait_ms", "queue_ms", "asr_ms", "repair_ms", "mt_ms", "total_ms"]


class TimingLog:
    def __init__(self, csv_path: str | None) -> None:
        self.rows: list[dict] = []
        self._lock = threading.Lock()
        self._file = open(csv_path, "w", newline="", encoding="utf-8") if csv_path else None
        self._writer = None
        if self._file:
            self._writer = csv.DictWriter(self._file, fieldnames=["uid", "lang", *STAGES, "text"], extrasaction="ignore")
            self._writer.writeheader()

    def add(self, uid: int, lang: str, text: str, timings: dict[str, float]) -> None:
        row = {"uid": uid, "lang": lang, "text": text, **{k: round(v, 1) for k, v in timings.items()}}
        with self._lock:
            self.rows.append(row)
            if self._writer:
                self._writer.writerow(row)
                self._file.flush()

    def summary(self) -> str:
        if not self.rows:
            return tr("Nessuna frase riconosciuta.")
        lines = [tr("Frasi: {n}", n=len(self.rows)), f"{tr('stadio'):<14}{tr('mediana'):>10}{'p90':>10}{'max':>10}"]
        for stage in STAGES:
            vals = sorted(r[stage] for r in self.rows if stage in r)
            if not vals:
                continue
            p90 = vals[min(len(vals) - 1, int(round(0.9 * (len(vals) - 1))))]
            lines.append(f"{stage:<14}{statistics.median(vals):>10.1f}{p90:>10.1f}{vals[-1]:>10.1f}")
        lines.append(tr("total_ms = dalla fine del parlato al sottotitolo pronto (include vad_wait_ms)."))
        return "\n".join(lines)

    def close(self) -> None:
        if self._file:
            self._file.close()
