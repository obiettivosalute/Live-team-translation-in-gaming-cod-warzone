"""Riconoscimento del parlato con faster-whisper, con lingua limitata a quelle attese nel party."""
from __future__ import annotations

import copy
import re

import numpy as np

from .config import SAMPLE_RATE, AsrConfig
from .events import Word
from .i18n import t as tr
from .runtime import resolve_device

# Frasi che Whisper inventa su silenzio o rumore: se il risultato e' solo questo, si scarta.
HALLUCINATIONS = [
    r"sottotitoli (creati|e revisione).*", r"amara\.org", r"thanks? (you )?for watching.*",
    r"gracias por ver.*", r"subt[ií]tulos (realizados|por).*", r"grazie (a tutti )?per (la visione|aver guardato).*",
    r"sous-titres.*", r"untertitel.*", r"please subscribe.*", r"iscrivetevi al canale.*",
]
_HALLU_RE = re.compile(r"^\W*(" + "|".join(HALLUCINATIONS) + r")\W*$", re.IGNORECASE)


_LATIN_LANGS = {"en", "es", "it", "fr", "de", "pt", "nl", "pl", "tr", "sv", "ro"}


def wrong_script(text: str, language: str) -> bool:
    """Vero se una lingua ad alfabeto latino esce in un altro alfabeto: chi parla usa una lingua fuori elenco."""
    if language not in _LATIN_LANGS:
        return False
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return False
    foreign = sum(1 for c in letters if ord(c) > 0x024F)
    return foreign / len(letters) > 0.3


def join_words(raw: list[tuple[str, float]]) -> list[Word]:
    """Parole di Whisper con la loro confidenza. Un pezzo che non inizia con uno spazio continua la parola
    precedente: senza questo "c'è" e "l'ho" escono come "c 'è" e "l 'ho", e il traduttore li legge male."""
    out: list[Word] = []
    for text, prob in raw:
        piece = text.strip()
        if not piece:
            continue
        if out and not text[:1].isspace():
            out[-1] = Word(out[-1].text + piece, min(out[-1].prob, prob))
        else:
            out.append(Word(piece, prob))
    return out


class AsrResult:
    def __init__(self, language: str, text: str, words: list[Word], retried: bool,
                 detected: str = "", detected_prob: float = 0.0) -> None:
        self.language = language
        self.text = text
        self.words = words
        self.retried = retried
        self.detected = detected            # lingua sentita dal modello, prima della scelta tra quelle attese
        self.detected_prob = detected_prob


class Recognizer:
    """Whisper su una frase del VAD. Il tempo e' quasi tutto dell'encoder (RTX 5070 Ti, int8_float16: 68 ms per
    la finestra piena di 30 s, contro 12 ms di decodifica per una frase di un secondo), quindi l'encoder gira
    UNA volta per frase e dalla stessa uscita escono lingua e testo. Con l'API pubblica la lingua automatica
    costava un secondo passaggio, e la lingua corretta da `choose_language` un terzo spettrogramma.
    Servono funzioni interne di faster-whisper 1.2: se una manca o cambia si torna da soli all'API pubblica."""

    _fast = True    # valore di classe: vale anche per un oggetto costruito senza __init__ (prove)

    def __init__(self, cfg: AsrConfig, hotwords: str = "", prefer: str = "") -> None:
        from faster_whisper import WhisperModel

        self.cfg = cfg
        self.hotwords = hotwords or None
        self.device, self.compute_type = resolve_device(cfg.device, cfg.compute_type)
        self.model = WhisperModel(cfg.model, device=self.device, compute_type=self.compute_type,
                                  cpu_threads=cfg.cpu_threads)
        self.languages = [l.lower() for l in cfg.languages]
        self.prefer = prefer.lower()   # lingua d'arrivo: nel dubbio vince lei (la frase resta non tradotta)
        self._fast = bool(cfg.single_pass)

    def choose_language(self, detected: str, probs: dict[str, float], seconds: float = 0.0) -> str:
        """Lingua da usare, data quella rilevata da Whisper e le probabilita'. Di norma una di quelle attese;
        una lingua fuori elenco passa solo se e' netta (`outside_prob`) e l'audio non e' troppo corto."""
        if not self.languages:
            return detected
        if detected not in self.languages and self.cfg.outside_prob > 0 and seconds >= self.cfg.outside_min_s \
                and probs.get(detected, 0.0) >= self.cfg.outside_prob:
            return detected   # es. un compagno tedesco con il tedesco non in elenco: forzarlo a "inglese" da' testo inutile
        choice = detected if detected in self.languages else max(self.languages, key=lambda l: probs.get(l, 0.0))
        p = probs.get(self.prefer, 0.0)
        if self.prefer in self.languages and choice != self.prefer and p > 0 \
                and p * self.cfg.target_bias >= probs.get(choice, 0.0):
            choice = self.prefer
        return choice

    # ---- un solo passaggio di encoder --------------------------------------------------------
    def _encode(self, audio: np.ndarray):
        fe = self.model.feature_extractor
        features = fe(audio)
        # La stessa finestra che `generate_segments` darebbe all'encoder: tutti i fotogrammi meno l'ultimo, portati
        # con zeri ai 30 s dell'addestramento. Il testo e' quindi quello dell'API pubblica. La lingua non sempre:
        # `detect_language` pubblica la decide su una finestra che comprende anche l'ultimo fotogramma, e nei testa
        # a testa quel fotogramma sposta la scelta. Misurato su 2245 frasi con sei lingue attese: 23 lingue diverse,
        # su frasi con le prime due lingue a 0,08 di distacco (mediana); lingua giusta 1031 volte su 1169 contro 1033.
        # Una finestra piu' corta dei 30 s e' stata provata e scartata: l'encoder costa meno (88 ms per frase a 30 s,
        # 74 a 25, 63 a 22, 46 a 20, 42 a 18) ma il modello non e' stato addestrato cosi'. Gia' a 25 s meta' dei
        # testi cambia e la lingua e' sbagliata 141 volte invece di 125 su 1150; da 22 s in giu' crescono le fughe
        # (13, poi 20, 33, 45 su 1166 frasi) e da 20 s l'errore sulle parole (16,3% a 30 s, 17,5% a 20, 19,8% a 18).
        window = features[:, :min(features.shape[-1] - 1, fe.nb_max_frames)]
        window = np.pad(window, ((0, 0), (0, fe.nb_max_frames - window.shape[-1])))
        return features, self.model.encode(window)

    def _heard(self, encoded) -> tuple[str, float, dict[str, float]]:
        ranked = self.model.model.detect_language(encoded)[0]   # [("<|en|>", 0.93), ...] dalla piu' probabile
        return ranked[0][0][2:-2], float(ranked[0][1]), {token[2:-2]: prob for token, prob in ranked}

    def _decoder(self, language: str, word_conf: bool):
        """Tokenizer, opzioni di decodifica e token generabili (i 448 del modello meno il prompt) per una lingua.
        Le opzioni le costruisce la libreria con gli stessi argomenti di `_run` (una chiamata a vuoto: il
        generatore non parte), cosi' i due percorsi non divergono."""
        cache = self.__dict__.setdefault("_decoders", {})
        key = (language, word_conf, self.hotwords, self.cfg.beam_size)
        if key not in cache:
            from faster_whisper.tokenizer import Tokenizer

            m = self.model
            options = self._run(np.zeros(SAMPLE_RATE // 10, dtype="float32"), language, word_conf)[1].transcription_options
            tokenizer = Tokenizer(m.hf_tokenizer, m.model.is_multilingual, task="transcribe", language=language)
            prompt = m.get_prompt(tokenizer, [], without_timestamps=options.without_timestamps, hotwords=options.hotwords)
            cache[key] = tokenizer, options, m.max_length - len(prompt)
        return cache[key]

    def _token_cap(self, seconds: float, room: int) -> int | None:
        """Tetto ai token generati. A volte il modello non si ferma e ripete i suggerimenti fino ai 448 token
        (misurato: meta' dei rumori senza voce, una frase vera su cento): il testo viene poi scartato perche'
        ripetitivo, ma la GPU e' rimasta occupata 400-700 ms. Una frase vera non passa i 12 token al secondo:
        qui il tetto e' 24 + 16 al secondo, e chi lo tocca e' una fuga riconosciuta subito."""
        per_s = self.cfg.max_tokens_per_s
        cap = int(self.cfg.max_tokens_base + per_s * seconds)
        return cap if 0 < per_s and cap < room else None

    def _single_pass(self, audio: np.ndarray, word_conf: bool):
        features, encoded = self._encode(audio)
        if len(self.languages) == 1:
            language, detected, prob = self.languages[0], self.languages[0], 1.0
        else:
            detected, prob, probs = self._heard(encoded)
            language = self.choose_language(detected, probs, len(audio) / SAMPLE_RATE)
        tokenizer, options, room = self._decoder(language, word_conf)
        cap = self._token_cap(len(audio) / SAMPLE_RATE, room)
        options = copy.copy(options)   # le opzioni in memoria servono anche all'altro senso, su un altro filo
        options.max_new_tokens = cap
        seg = next(iter(self.model.generate_segments(features, tokenizer, options, False, encoded)), None)
        if cap and seg is not None and len(seg.tokens) >= cap:
            seg = None   # fuga: la frase non esce, come prima, ma senza aspettare 448 token
        return seg, language, detected, prob

    def _give_up(self, exc: Exception) -> None:
        self._fast = False
        print(tr("[asr] percorso veloce non disponibile ({error}): uso l'API pubblica.", error=repr(exc)), flush=True)

    # ---- riserva: API pubblica di faster-whisper (due passaggi con la lingua automatica) ------
    def _run(self, audio: np.ndarray, language: str | None, word_conf: bool):
        return self.model.transcribe(
            audio,
            language=language,
            beam_size=self.cfg.beam_size,
            temperature=0.0,
            condition_on_previous_text=False,
            without_timestamps=True,
            word_timestamps=word_conf,
            hotwords=self.hotwords,
            vad_filter=False,
        )

    def _two_pass(self, audio: np.ndarray, word_conf: bool):
        fixed = self.languages[0] if len(self.languages) == 1 else None
        segments, info = self._run(audio, fixed, word_conf)
        language = detected = info.language
        prob = float(getattr(info, "language_probability", 0.0) or 0.0)
        if fixed is None and self.languages:
            # Lingua fuori elenco, o testa a testa con la lingua d'arrivo: si ripete con quella scelta.
            language = self.choose_language(detected, dict(info.all_language_probs or []), len(audio) / SAMPLE_RATE)
            if language != detected:
                segments, info = self._run(audio, language, word_conf)
        return next(iter(segments), None), language, detected, prob   # la decodifica avviene qui (generatore)

    def detect(self, audio: np.ndarray) -> str:
        """Solo la lingua (un passaggio di encoder), per decidere a frase in corso."""
        if len(self.languages) == 1:
            return self.languages[0]
        if self._fast:
            try:
                language, _, probs = self._heard(self._encode(audio)[1])
                return self.choose_language(language, probs, len(audio) / SAMPLE_RATE)
            except Exception as exc:
                self._give_up(exc)
        language, _, all_probs = self.model.detect_language(audio)
        return self.choose_language(language, dict(all_probs or []), len(audio) / SAMPLE_RATE)

    def transcribe(self, audio: np.ndarray, final: bool = True) -> AsrResult | None:
        word_conf = self.cfg.word_confidence and final
        if self._fast:
            try:
                seg, language, detected, detected_prob = self._single_pass(audio, word_conf)
            except Exception as exc:
                self._give_up(exc)
        if not self._fast:
            seg, language, detected, detected_prob = self._two_pass(audio, word_conf)
        # Una frase del VAD sta in una sola finestra di Whisper: vale il primo segmento. Con le confidenze per
        # parola il modello tende a proseguire sul silenzio di coda e inventare testo: non gli si chiede altro.
        text, words = "", []
        silent = seg is None or (seg.no_speech_prob > 0.6 and seg.avg_logprob < -1.0)
        if not silent and seg.compression_ratio <= 2.4:
            text = seg.text.strip()
            if word_conf and seg.words:
                words = join_words([(w.word, float(w.probability)) for w in seg.words])
        if not text or _HALLU_RE.match(text) or wrong_script(text, language):
            return None
        if not words:
            words = [Word(w) for w in text.split()]
        return AsrResult(language, text, words, language != detected, detected, detected_prob)
