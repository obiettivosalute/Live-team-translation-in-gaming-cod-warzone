"""Chi sta parlando: impronta della voce di ogni frase e raggruppamento per compagno.

Serve a dare a ogni compagno una lettera (A, B, C...) e una voce sintetica sua, sempre la stessa per
tutta la sessione: cosi' dalla traduzione parlata si capisce chi ha parlato.

- `fbank`: le caratteristiche audio che il modello si aspetta (banco di filtri mel, come Kaldi);
- `SpeakerEmbedder`: modello WeSpeaker ResNet34 (ONNX, 26 MB, su CPU) che da' un vettore per frase;
- `SpeakerBook`: confronta il vettore con i compagni gia' sentiti e decide: uno di loro, oppure uno nuovo.

Limiti: su frasi molto corte l'impronta e' poco affidabile (si resta sull'ultimo compagno riconosciuto);
le lettere valgono per la sessione, non da una partita all'altra. Niente viene salvato: le impronte
restano in memoria e spariscono alla chiusura.
"""
from __future__ import annotations

import numpy as np

from .config import SAMPLE_RATE, SpeakerConfig

_FRAME, _SHIFT, _FFT, _MELS = 400, 160, 512, 80      # 25 ms, 10 ms, a 16 kHz


def _mel(hz):
    return 1127.0 * np.log(1.0 + np.asarray(hz, dtype="float64") / 700.0)


def _mel_bank() -> np.ndarray:
    """Filtri triangolari sulla scala mel, da 20 Hz a 8 kHz."""
    edges = np.linspace(_mel(20.0), _mel(SAMPLE_RATE / 2), _MELS + 2)
    freqs = _mel(np.arange(_FFT // 2 + 1) * SAMPLE_RATE / _FFT)
    bank = np.zeros((_MELS, _FFT // 2 + 1))
    for i in range(_MELS):
        left, center, right = edges[i], edges[i + 1], edges[i + 2]
        up = (freqs - left) / (center - left)
        down = (right - freqs) / (right - center)
        bank[i] = np.maximum(0.0, np.minimum(up, down))
    return bank.astype("float32")


_BANK = _mel_bank()
_WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(_FRAME) / (_FRAME - 1))) ** 0.85     # finestra "povey"


def fbank(audio: np.ndarray) -> np.ndarray:
    """Audio mono 16 kHz in [-1, 1] -> [fotogrammi, 80], gia' senza la media (CMN)."""
    x = np.asarray(audio, dtype="float32") * 32768.0
    if len(x) < _FRAME:
        return np.zeros((0, _MELS), dtype="float32")
    n = 1 + (len(x) - _FRAME) // _SHIFT
    idx = np.arange(_FRAME)[None, :] + _SHIFT * np.arange(n)[:, None]
    frames = x[idx].astype("float64")
    frames -= frames.mean(axis=1, keepdims=True)
    frames = np.concatenate([frames[:, :1], frames[:, 1:] - 0.97 * frames[:, :-1]], axis=1)   # pre-enfasi
    frames[:, 0] -= 0.97 * frames[:, 0]
    power = np.abs(np.fft.rfft(frames * _WINDOW, _FFT, axis=1)) ** 2
    feats = np.log(np.maximum(power @ _BANK.T, np.finfo("float32").eps))
    return (feats - feats.mean(axis=0, keepdims=True)).astype("float32")


class SpeakerEmbedder:
    def __init__(self, cfg: SpeakerConfig) -> None:
        import onnxruntime as rt
        from huggingface_hub import hf_hub_download

        path = cfg.model_path or hf_hub_download(cfg.model_repo, cfg.model_file)
        opts = rt.SessionOptions()
        # Quattro thread: l'impronta si calcola a frase gia' tradotta, quando gli altri modelli sono fermi, e il
        # sottotitolo la aspetta. Rispetto a due dura il 25-45% in meno (frase di 3 s: da 54 a 32-38 ms; con
        # tutti i core occupati da altro da 119 a 64) con un 10% di CPU in piu' al massimo.
        opts.intra_op_num_threads = cfg.cpu_threads if cfg.cpu_threads > 0 else 4
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")   # a riposo non occupa i core
        opts.log_severity_level = 4
        self.session = rt.InferenceSession(path, sess_options=opts, providers=["CPUExecutionProvider"])
        self._input = self.session.get_inputs()[0].name

    def embed(self, audio: np.ndarray) -> np.ndarray | None:
        """Vettore di lunghezza 1, oppure None se l'audio e' troppo corto per dire qualcosa."""
        feats = fbank(audio)
        if len(feats) < 30:
            return None
        out = self.session.run(None, {self._input: feats[None, :, :]})[0].reshape(-1).astype("float64")
        norm = float(np.linalg.norm(out))
        return (out / norm) if norm > 0 else None


class SpeakerBook:
    """Raggruppa le frasi per voce, man mano che arrivano. `identify` restituisce l'indice del compagno
    (0 = A, 1 = B...), oppure -1 se non c'e' ancora nessuno a cui attribuire la frase."""

    def __init__(self, cfg: SpeakerConfig, embedder=None) -> None:
        self.cfg = cfg
        self.embedder = embedder
        self.sums: list[np.ndarray] = []     # somma dei vettori di ogni compagno (la direzione e' la sua impronta)
        self.counts: list[int] = []
        self.pending: list[tuple[int, np.ndarray]] = []  # frasi "ne' lui ne' un altro": se due si somigliano, e' un compagno nuovo
        self.last = -1
        self.unsure = 0                      # frasi attribuite all'ultimo compagno per mancanza di meglio

    def __len__(self) -> int:
        return len(self.sums)

    def _fallback(self) -> int:
        self.unsure += 1
        return self.last

    def identify(self, audio: np.ndarray, uid: int = 0) -> int:
        """`uid`: numero della frase. La stessa frase puo' arrivare due volte (tentativo anticipato e finale):
        non deve fare da conferma a se stessa."""
        seconds = len(audio) / SAMPLE_RATE
        if seconds < self.cfg.min_s or self.embedder is None:
            return self._fallback()
        vec = self.embedder.embed(audio)
        if vec is None:
            return self._fallback()
        return self.assign(vec, seconds, uid)

    def assign(self, vec: np.ndarray, seconds: float, uid: int = 0) -> int:
        scores = [float(vec @ (s / np.linalg.norm(s))) for s in self.sums]
        best = int(np.argmax(scores)) if scores else -1
        if best >= 0 and scores[best] >= self.cfg.same:
            self.sums[best] = self.sums[best] + vec          # l'impronta si affina a ogni frase sicura
            self.counts[best] += 1
            self.last = best
            return best
        clearly_new = best < 0 or scores[best] < self.cfg.new
        if clearly_new and seconds >= self.cfg.new_min_s and len(self.sums) < self.cfg.max_speakers:
            self.sums.append(vec.copy())
            self.counts.append(1)
            self.last = len(self.sums) - 1
            return self.last
        if best >= 0 and seconds >= self.cfg.new_min_s and len(self.sums) < self.cfg.max_speakers:
            # Zona grigia: somiglia a qualcuno, ma non abbastanza. Due voci vicine (stesso sesso, stesso timbro)
            # finiscono qui: se un'altra frase "grigia" somiglia a questa piu' che a chiunque, e' un terzo compagno.
            if uid:
                self.pending = [p for p in self.pending if p[0] != uid]
            for i, (_, old) in enumerate(self.pending):
                if float(vec @ old) >= self.cfg.same:
                    self.pending.pop(i)
                    self.sums.append(old + vec)
                    self.counts.append(2)
                    self.last = len(self.sums) - 1
                    return self.last
            self.pending = (self.pending + [(uid, vec.copy())])[-4:]
        if best >= 0:
            self.last = best                 # intanto il piu' somigliante, senza toccare la sua impronta
            self.unsure += 1
            return best
        return self._fallback()
