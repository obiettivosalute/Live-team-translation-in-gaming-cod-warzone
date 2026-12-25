"""Voci Piper (ONNX): le lingue che Kokoro non parla (tedesco, polacco, russo, olandese, turco, arabo).

Ogni voce e' un modello a se' (circa 60 MB), scaricato da Hugging Face la prima volta che serve. La libreria
`piper-tts` (GPL-3.0) non viene usata: del modello bastano onnxruntime e i fonemi di eSpeak, gia' presenti per Kokoro.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
from pathlib import Path

import numpy as np

REPO = "rhasspy/piper-voices"
PEAK = 0.6    # picco dato a ogni pezzo: quello mediano di Kokoro. Le voci Piper escono a livelli diversi (0,2-1)
_NAME_RE = re.compile(r"^([a-z]{2,3})_([A-Z]{2})-([A-Za-z0-9_]+)-(x_low|low|medium|high)$")

# Vocali brevi dell'arabo: chi scrive le omette, eSpeak senza non sa pronunciarle.
_TASHKEEL_DIR = Path(__file__).parent / "assets" / "tashkeel"
_AR_INPUT = {c: i for i, c in enumerate(" #!\"()-./:[]«»،؛؟ءآأؤإئابةتثجحخدذرزسشصضطظعغفقكلمنهوىي", 1)}
_AR_MARKS = ["", "", "\u064b", "\u064c", "\u064d", "\u064e", "\u064f", "\u0650", "\u064b\u0651", "\u064c\u0651",
             "\u064d\u0651", "\u064e\u0651", "\u064f\u0651", "\u0650\u0651", "\u0652"]
_AR_DIACRITICS = re.compile("[\u064b-\u0652]")


def is_piper(voice: str | None) -> bool:
    """`de_DE-thorsten-medium` e' una voce Piper; `im_nicola` una di Kokoro."""
    return bool(voice and _NAME_RE.match(voice))


def voice_file(voice: str) -> str:
    lang, country, name, quality = _NAME_RE.match(voice).groups()
    return f"{lang}/{lang}_{country}/{name}/{quality}/{voice}.onnx"


def _download(file: str) -> str:
    from huggingface_hub import hf_hub_download

    try:   # prima la copia gia' scaricata, senza chiedere alla rete
        return hf_hub_download(REPO, file, local_files_only=True)
    except Exception:
        return hf_hub_download(REPO, file)


class Tashkeel:
    """Aggiunge le vocali brevi a un testo arabo (modello di libtashkeel, licenza MIT, 5 MB)."""

    def __init__(self) -> None:
        import onnxruntime as rt

        opts = rt.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        self.session = rt.InferenceSession(str(_TASHKEEL_DIR / "model.onnx"), sess_options=opts,
                                           providers=["CPUExecutionProvider"])

    def __call__(self, text: str) -> str:
        text = _AR_DIACRITICS.sub("", text)
        ids = [(i, _AR_INPUT["#"] if c.isdigit() else _AR_INPUT.get(c)) for i, c in enumerate(text)]
        ids = [(i, n) for i, n in ids if n is not None]
        if not ids:
            return text
        chars = np.array([[n for _, n in ids]], dtype="int64")
        marks = self.session.run(None, {"char_inputs": chars, "diac_inputs": np.ones_like(chars),   # 1 = nessun segno
                                        "input_lengths": np.array([len(ids)], dtype="int64")})[0].reshape(-1)
        after = {i: _AR_MARKS[int(m)] for (i, _), m in zip(ids, marks) if int(m) < len(_AR_MARKS)}
        return "".join(c + after.get(i, "") for i, c in enumerate(text))


def phoneme_ids(phonemes: str, table: dict[str, list[int]]) -> list[int]:
    """Inizio, ogni fonema seguito dal segno vuoto, fine: come il modello e' stato addestrato."""
    out = [*table["^"], *table["_"]]
    for p in unicodedata.normalize("NFD", phonemes):
        if p in table:
            out += [*table[p], *table["_"]]
    return out + table["$"]


class PiperVoice:
    """Una voce caricata. `synthesize` restituisce audio float32 mono a `rate` Hz."""

    def __init__(self, voice: str, sess_options=None) -> None:
        import onnxruntime as rt

        file = voice_file(voice)
        self.config = json.loads(Path(_download(file + ".json")).read_text(encoding="utf-8"))
        self.rate = int(self.config["audio"]["sample_rate"])
        self.session = rt.InferenceSession(_download(file), sess_options=sess_options, providers=["CPUExecutionProvider"])
        self.espeak = self.config["espeak"]["voice"]
        self.vowels = Tashkeel() if self.espeak == "ar" else None

    def _phonemes(self, text: str) -> str:
        import phonemizer
        from kokoro_onnx import tokenizer

        if self.vowels is not None:
            text = self.vowels(text)
        with getattr(tokenizer, "_espeak_lock", _LOCK):   # eSpeak ha uno stato solo: stesso lucchetto di Kokoro
            return phonemizer.phonemize(text, self.espeak, preserve_punctuation=True, with_stress=True,
                                        language_switch="remove-flags").strip()

    def synthesize(self, text: str, speed: float) -> np.ndarray:
        ids = phoneme_ids(self._phonemes(text), self.config["phoneme_id_map"])
        inf = self.config["inference"]
        feed = {"input": np.array([ids], dtype="int64"), "input_lengths": np.array([len(ids)], dtype="int64"),
                "scales": np.array([inf["noise_scale"], inf["length_scale"] / speed, inf["noise_w"]], dtype="float32")}
        if self.config.get("num_speakers", 1) > 1:
            feed["sid"] = np.array([0], dtype="int64")
        audio = self.session.run(None, feed)[0].reshape(-1).astype("float32")
        top = float(np.abs(audio).max(initial=0.0))
        return audio * (PEAK / top) if top > 0.01 else audio


_LOCK = threading.Lock()
