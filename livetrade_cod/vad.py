"""Rilevamento della voce in streaming (Silero VAD via onnxruntime) e taglio in frasi.

Il modello ONNX e' quello incluso nel pacchetto faster-whisper: nessun download a parte.
Se manca, si ripiega su un rilevatore a energia, molto meno robusto al rumore di gioco.
"""
from __future__ import annotations

import collections
import os
from typing import Iterator

import numpy as np

from .config import SAMPLE_RATE, VadConfig
from .events import Utterance
from .i18n import t as tr

FRAME = 512          # 32 ms a 16 kHz, dimensione richiesta da Silero
CONTEXT = 64
FRAME_MS = FRAME * 1000 / SAMPLE_RATE


class SileroFrameVad:
    def __init__(self) -> None:
        import faster_whisper
        import onnxruntime

        path = os.path.join(os.path.dirname(faster_whisper.__file__), "assets", "silero_vad_v6.onnx")
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(path, providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype="float32")
        self.c = np.zeros((1, 1, 128), dtype="float32")
        self.context = np.zeros(CONTEXT, dtype="float32")

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self.context, frame]).reshape(1, -1).astype("float32")
        out, self.h, self.c = self.session.run(None, {"input": x, "h": self.h, "c": self.c})
        self.context = frame[-CONTEXT:].copy()
        return float(out.reshape(-1)[0])


class EnergyFrameVad:
    """Ripiego senza modello: soglia sull'energia. Scatta anche su spari e musica."""

    def __init__(self, floor: float = 0.01) -> None:
        self.floor = floor

    def reset(self) -> None:
        pass

    def __call__(self, frame: np.ndarray) -> float:
        rms = float(np.sqrt(np.mean(frame * frame) + 1e-12))
        return min(1.0, rms / (self.floor * 4))


def make_frame_vad():
    try:
        return SileroFrameVad()
    except Exception as exc:  # modello non trovato o onnxruntime assente
        print(tr("[vad] Silero non disponibile ({error}); uso il rilevatore a energia.", error=exc))
        return EnergyFrameVad()


class Segmenter:
    """Riceve audio a blocchi con il loro istante di arrivo e restituisce frasi complete."""

    def __init__(self, cfg: VadConfig, frame_vad=None, probe: bool = False) -> None:
        self.cfg = cfg
        self.vad = frame_vad or make_frame_vad()
        self.end_frames = max(1, round(cfg.end_silence_ms / FRAME_MS))
        self.min_frames = max(1, round(cfg.min_speech_ms / FRAME_MS))
        self.max_frames = int(cfg.max_utterance_s * 1000 / FRAME_MS)
        self.partial_frames = round(cfg.partial_interval_ms / FRAME_MS) if cfg.partial_interval_ms > 0 else 0
        spec = round(cfg.speculative_ms / FRAME_MS) if cfg.speculative_ms > 0 else 0
        self.spec_frames = spec if 3 <= spec < self.end_frames else 0   # 3 blocchi = la coda tenuta da _close
        self.probe_frames = max(1, round(cfg.lang_probe_ms / FRAME_MS)) if probe and cfg.lang_probe_ms > 0 else 0
        self._probed = False
        self.pre_roll = collections.deque(maxlen=max(1, round(cfg.pre_roll_ms / FRAME_MS)))
        self.off_threshold = max(0.05, cfg.threshold - 0.15)
        self._pending = np.zeros(0, dtype="float32")
        self._frames: list[np.ndarray] = []
        self._in_speech = False
        self._speech_frames = 0
        self._silence_run = 0
        self._last_speech_idx = 0
        self._t_speech_end = 0.0
        self._since_partial = 0
        self._uid = 0
        self._spec_speech = 0
        self._cut: tuple[int, int] | None = None   # (uid, blocchi) da togliere: frase emessa in anticipo

    def commit(self, uid: int, samples: int) -> None:
        """Chiamata dal thread di lavoro: i primi `samples` della frase `uid` sono gia' stati emessi (frase del
        frasario riconosciuta dal tentativo anticipato). Se qualcuno riprende a parlare e' una frase nuova."""
        self._cut = (uid, samples // FRAME)

    def _apply_cut(self, keep: int, t: float) -> Iterator[Utterance]:
        yield Utterance(np.zeros(0, dtype="float32"), self._t_speech_end, t, final=True, uid=self._uid, committed=True)
        if self._last_speech_idx <= keep:      # dopo la frase emessa c'e' solo silenzio: finisce qui
            self._in_speech = False
            self._frames = []
            self.pre_roll.clear()
            self.vad.reset()
            return
        self._uid += 1                         # qualcuno ha ripreso: il resto e' un'altra frase
        self._frames = self._frames[keep:]
        self._last_speech_idx -= keep
        self._speech_frames = max(1, self._speech_frames - self._spec_speech)
        self._since_partial = 0
        self._probed = False

    def feed(self, chunk: np.ndarray, t_arrival: float) -> Iterator[Utterance]:
        self._pending = np.concatenate([self._pending, chunk.astype("float32", copy=False)])
        while len(self._pending) >= FRAME:
            frame, self._pending = self._pending[:FRAME], self._pending[FRAME:]
            yield from self._frame(frame, t_arrival)

    def flush(self, t_now: float) -> Iterator[Utterance]:
        if self._in_speech:
            yield from self._close(t_now)

    def _frame(self, frame: np.ndarray, t: float) -> Iterator[Utterance]:
        cut = self._cut
        if cut is not None:
            self._cut = None
            if self._in_speech and cut[0] == self._uid:
                yield from self._apply_cut(cut[1], t)
        prob = self.vad(frame)
        if not self._in_speech:
            if prob >= self.cfg.threshold:
                self._in_speech = True
                self._uid += 1
                self._frames = list(self.pre_roll) + [frame]
                self._speech_frames = 1
                self._silence_run = 0
                self._last_speech_idx = len(self._frames)
                self._t_speech_end = t
                self._since_partial = 0
                self._probed = False
            else:
                self.pre_roll.append(frame)
            return
        self._frames.append(frame)
        if prob >= self.off_threshold:
            self._speech_frames += 1
            self._silence_run = 0
            self._last_speech_idx = len(self._frames)
            self._t_speech_end = t
        else:
            self._silence_run += 1
        self._since_partial += 1
        if self._silence_run >= self.end_frames or len(self._frames) >= self.max_frames:
            yield from self._close(t)
        elif self.spec_frames and self._silence_run == self.spec_frames and self._speech_frames >= self.min_frames:
            # stesso audio che _close consegnerebbe adesso: se la frase finisce qui il lavoro e' gia' fatto
            keep = min(len(self._frames), self._last_speech_idx + 3)
            self._spec_speech = self._speech_frames
            yield Utterance(np.concatenate(self._frames[:keep]), self._t_speech_end, t, final=False,
                            uid=self._uid, spec=True)
        elif self.probe_frames and not self._probed and self._speech_frames >= self.probe_frames:
            self._probed = True
            yield Utterance(np.concatenate(self._frames), self._t_speech_end, t, final=False,
                            uid=self._uid, probe=True)
        elif self.partial_frames and self._since_partial >= self.partial_frames and self._silence_run == 0:
            self._since_partial = 0
            if self._speech_frames >= self.min_frames:
                yield Utterance(np.concatenate(self._frames), self._t_speech_end, t, final=False, uid=self._uid)

    def _close(self, t: float) -> Iterator[Utterance]:
        keep = min(len(self._frames), self._last_speech_idx + 3)  # ~100 ms di coda
        frames, speech = self._frames[:keep], self._speech_frames
        t_end = self._t_speech_end
        self._in_speech = False
        self._frames = []
        self.pre_roll.clear()
        # Lo stato interno di Silero si adatta al volume di chi ha appena parlato: senza azzerarlo,
        # una voce molto piu' bassa subito dopo una forte non viene rilevata (visto nelle prove).
        self.vad.reset()
        if speech >= self.min_frames:
            yield Utterance(np.concatenate(frames), t_end, t, final=True, uid=self._uid)
