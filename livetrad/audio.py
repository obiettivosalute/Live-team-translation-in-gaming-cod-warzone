"""Sorgenti audio. Ogni sorgente produce blocchi float32 mono a 16 kHz con il loro istante di arrivo.

La cattura usa solo le API audio di Windows (WASAPI, tramite la libreria `soundcard`):
nessun accesso al processo del gioco.
"""
from __future__ import annotations

import sys
import time
from typing import Iterator, Protocol

import numpy as np

from .config import SAMPLE_RATE


class AudioSource(Protocol):
    def chunks(self) -> Iterator[tuple[np.ndarray, float]]: ...
    def stop(self) -> None: ...


def list_devices() -> list[dict]:
    import soundcard as sc

    default_speaker = sc.default_speaker()
    out = []
    for i, mic in enumerate(sc.all_microphones(include_loopback=True)):
        out.append({
            "index": i,
            "name": mic.name,
            "loopback": bool(getattr(mic, "isloopback", False)),
            "default_output": bool(getattr(mic, "isloopback", False)) and mic.name == default_speaker.name,
        })
    return out


def _pick_device(spec: str):
    import soundcard as sc

    mics = sc.all_microphones(include_loopback=True)
    if not spec:
        speaker = sc.default_speaker()
        return sc.get_microphone(speaker.id, include_loopback=True)
    if spec.lower() in ("default-mic", "predefinito"):
        return sc.default_microphone()
    if spec.isdigit():
        return mics[int(spec)]
    matches = [m for m in mics if spec.lower() in m.name.lower()]
    if not matches:
        raise SystemExit(f"Nessun dispositivo audio contiene '{spec}'. Usa: python -m livetrad devices")
    # a parita' di nome si preferisce il dispositivo di registrazione vero (es. "CABLE Output")
    matches.sort(key=lambda m: bool(getattr(m, "isloopback", False)))
    return matches[0]


class DeviceSource:
    """Cattura da un dispositivo di registrazione o dal loopback di un dispositivo di uscita."""

    def __init__(self, spec: str = "", block_ms: int = 32) -> None:
        self.device = _pick_device(spec)
        self.block = max(160, SAMPLE_RATE * block_ms // 1000)
        self._stop = False

    @property
    def name(self) -> str:
        kind = "loopback" if getattr(self.device, "isloopback", False) else "ingresso"
        return f"{self.device.name} ({kind})"

    def chunks(self) -> Iterator[tuple[np.ndarray, float]]:
        if sys.platform == "win32":  # COM va inizializzato anche nel thread di cattura
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        # Windows converte da solo alla frequenza richiesta (flag AUTOCONVERTPCM di WASAPI).
        with self.device.recorder(samplerate=SAMPLE_RATE, blocksize=self.block) as rec:
            while not self._stop:
                data = rec.record(numframes=self.block)
                t = time.perf_counter()
                mono = data.mean(axis=1) if data.ndim > 1 else data
                yield mono.astype("float32", copy=False), t

    def stop(self) -> None:
        self._stop = True


def load_audio_file(path: str) -> np.ndarray:
    """Legge WAV/FLAC/OGG e porta a mono 16 kHz. Il ricampionamento e' semplice: basta per le prove."""
    import soundfile as sf

    data, rate = sf.read(path, dtype="float32", always_2d=True)
    mono = data.mean(axis=1)
    if rate != SAMPLE_RATE:
        if rate > SAMPLE_RATE:  # media mobile come filtro anti-alias elementare
            k = int(round(rate / SAMPLE_RATE))
            mono = np.convolve(mono, np.ones(k, dtype="float32") / k, mode="same")
        n_out = int(len(mono) * SAMPLE_RATE / rate)
        mono = np.interp(np.linspace(0, len(mono) - 1, n_out), np.arange(len(mono)), mono).astype("float32")
    return mono


class FileSource:
    """Riproduce un file audio come se arrivasse dal vivo (realtime=True) o alla massima velocita'."""

    def __init__(self, paths: list[str], realtime: bool = True, block_ms: int = 32, gap_s: float = 0.8) -> None:
        gap = np.zeros(int(gap_s * SAMPLE_RATE), dtype="float32")
        parts: list[np.ndarray] = [gap]
        for p in paths:
            parts += [load_audio_file(p), gap]
        self.audio = np.concatenate(parts)
        self.realtime = realtime
        self.block = max(160, SAMPLE_RATE * block_ms // 1000)
        self._stop = False
        self.name = f"{len(paths)} file ({len(self.audio) / SAMPLE_RATE:.1f} s)"

    def chunks(self) -> Iterator[tuple[np.ndarray, float]]:
        t0 = time.perf_counter()
        for start in range(0, len(self.audio), self.block):
            if self._stop:
                return
            end = start + self.block
            if self.realtime:
                due = t0 + end / SAMPLE_RATE
                delay = due - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
            yield self.audio[start:end], time.perf_counter()

    def stop(self) -> None:
        self._stop = True
