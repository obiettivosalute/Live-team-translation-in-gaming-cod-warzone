"""Riconoscitore Whisper: un solo passaggio di encoder per frase, tetto ai token, ritorno all'API pubblica.

Il modello e' finto: conta le chiamate e ricorda cosa ha ricevuto. Niente GPU, niente rete, niente modelli veri.
"""
import copy
from types import SimpleNamespace

import numpy as np

from livetrade_cod.asr import Recognizer
from livetrade_cod.config import SAMPLE_RATE, AsrConfig


def _segment(text=" Push the left side.", words=((" Push", 0.9), (" the", 0.8), (" left", 0.7), (" side.", 0.6)),
             no_speech_prob=0.01, avg_logprob=-0.2, compression_ratio=1.0, tokens=5):
    return SimpleNamespace(text=text, no_speech_prob=no_speech_prob, avg_logprob=avg_logprob,
                           compression_ratio=compression_ratio, tokens=list(range(tokens)),
                           words=[SimpleNamespace(word=w, probability=p) for w, p in words])


class FakeFeatures:
    """Spettrogramma finto: un fotogramma ogni 10 ms piu' uno, come quello vero."""
    nb_max_frames = 3000
    time_per_frame = 0.01

    def __init__(self):
        self.calls = 0

    def __call__(self, audio):
        self.calls += 1
        return np.ones((4, len(audio) // 160 + 1), dtype="float32")


class FakeModel:
    """Quello che `Recognizer` usa di `faster_whisper.WhisperModel`."""
    max_length = 448

    def __init__(self, ranked, segment=None, internals=True):
        self.ranked = ranked                # [(lingua, probabilita')] dalla piu' probabile
        self.segment = _segment() if segment is None else segment
        self.feature_extractor = FakeFeatures()
        self.hf_tokenizer = SimpleNamespace(token_to_id=lambda token: 7)
        self.model = SimpleNamespace(is_multilingual=True, detect_language=self._ct2_detect)
        self.encoded, self.heard, self.decoded, self.caps, self.public, self.public_detect = [], 0, [], [], [], 0
        if not internals:                   # una versione futura senza la funzione interna
            self.generate_segments = None

    def encode(self, features):
        self.encoded.append(features.copy())
        return ("uscita encoder", len(self.encoded))

    def _ct2_detect(self, encoded):
        self.heard += 1
        return [[(f"<|{lang}|>", prob) for lang, prob in self.ranked]]

    def get_prompt(self, tokenizer, previous_tokens, without_timestamps=False, prefix=None, hotwords=None):
        return [0] * (228 if hotwords else 4)       # come con gli 80 termini del glossario: restano 220 token

    def generate_segments(self, features, tokenizer, options, log_progress, encoder_output=None):
        self.decoded.append((tokenizer.language_code, options, encoder_output))
        self.caps.append(options.max_new_tokens)
        if self.segment:
            yield self.segment
            raise AssertionError("si chiede un solo segmento: il secondo costerebbe un altro passaggio di encoder")

    def transcribe(self, audio, language=None, **kwargs):
        self.public.append((len(audio), language, kwargs))
        info = SimpleNamespace(language=language or self.ranked[0][0], language_probability=self.ranked[0][1],
                               all_language_probs=list(self.ranked),
                               transcription_options=SimpleNamespace(language=language, **kwargs))
        return iter([self.segment] if self.segment else []), info

    def detect_language(self, audio):
        self.public_detect += 1
        return self.ranked[0][0], self.ranked[0][1], list(self.ranked)

    @property
    def real_runs(self):
        """Chiamate all'API pubblica su audio vero (quelle a vuoto, per le opzioni, durano un decimo di secondo)."""
        return [p for p in self.public if p[0] > SAMPLE_RATE // 10]


def _recognizer(model, languages=("en", "es", "it"), prefer="it", **settings):
    r = Recognizer.__new__(Recognizer)       # come in test_frasario: senza caricare modelli
    r.cfg, r.model, r.hotwords = AsrConfig(), model, "UAV, loadout"
    for key, value in settings.items():
        setattr(r.cfg, key, value)
    r.languages, r.prefer = list(languages), prefer
    return r


AUDIO = np.zeros(int(1.5 * SAMPLE_RATE), dtype="float32")


def test_one_encoder_pass_gives_language_and_text():
    m = _recognizer(FakeModel([("en", 0.9), ("es", 0.05), ("it", 0.01)]))
    res = m.transcribe(AUDIO)
    model = m.model
    assert (res.language, res.detected, res.detected_prob, res.retried) == ("en", "en", 0.9, False)
    assert res.text == "Push the left side." and [(w.text, w.prob) for w in res.words][0] == ("Push", 0.9)
    assert model.feature_extractor.calls == 1 and len(model.encoded) == 1 and model.heard == 1 and not model.real_runs
    language, options, encoder_output = model.decoded[0]
    assert language == "en" and encoder_output == ("uscita encoder", 1)      # la stessa uscita che ha dato la lingua
    assert options.word_timestamps is True and options.hotwords == "UAV, loadout" and options.without_timestamps is True


def test_corrected_language_costs_no_second_pass():
    m = _recognizer(FakeModel([("es", 0.55), ("it", 0.40), ("en", 0.01)]))    # testa a testa: vince la lingua d'arrivo
    res = m.transcribe(AUDIO)
    assert (res.language, res.detected, res.detected_prob, res.retried) == ("it", "es", 0.55, True)
    assert len(m.model.encoded) == 1 and m.model.feature_extractor.calls == 1 and len(m.model.decoded) == 1
    assert m.model.decoded[0][0] == "it"

    m = _recognizer(FakeModel([("de", 0.95), ("en", 0.03)]), languages=("en", "it"))   # fuori elenco ma netta: resta
    res = m.transcribe(AUDIO)
    assert (res.language, res.detected, res.retried) == ("de", "de", False)

    m = _recognizer(FakeModel([("pt", 0.6), ("es", 0.3)]), languages=())      # nessun elenco: quella sentita
    assert m.transcribe(AUDIO).language == "pt"


def test_fixed_language_copy_skips_detection_and_shares_the_options():
    listen = _recognizer(FakeModel([("en", 0.9), ("it", 0.05)]))
    listen.transcribe(AUDIO)
    mic = copy.copy(listen)                  # senso inverso: stesso modello, lingua fissa
    mic.languages = ["it"]
    heard = listen.model.heard
    res = mic.transcribe(AUDIO)
    assert (res.language, res.detected, res.detected_prob, res.retried) == ("it", "it", 1.0, False)
    assert listen.model.heard == heard and len(listen.model.encoded) == 2 and listen.model.decoded[-1][0] == "it"
    assert mic.detect(AUDIO) == "it" and len(listen.model.encoded) == 2          # una sola lingua: niente da calcolare
    mic.transcribe(AUDIO)
    listen.transcribe(AUDIO)
    assert [p[1] for p in listen.model.public] == ["en", "it"]                # opzioni chieste una volta per lingua


def test_partial_has_no_word_confidence():
    m = _recognizer(FakeModel([("en", 0.9)]))
    res = m.transcribe(AUDIO, final=False)
    assert m.model.decoded[0][1].word_timestamps is False
    assert [(w.text, w.prob) for w in res.words] == [("Push", 1.0), ("the", 1.0), ("left", 1.0), ("side.", 1.0)]
    m.cfg.word_confidence = False
    m.transcribe(AUDIO)
    assert m.model.decoded[1][1].word_timestamps is False


def test_unreliable_segments_are_dropped():
    def out(**segment):
        return _recognizer(FakeModel([("en", 0.9)], _segment(**segment))).transcribe(AUDIO)

    assert out(no_speech_prob=0.9, avg_logprob=-1.5) is None                  # silenzio
    assert out(no_speech_prob=0.9, avg_logprob=-0.3) is not None              # il modello ci crede: resta
    assert out(compression_ratio=3.0) is None                                 # ripetizione a vuoto
    assert out(text=" Thanks for watching!", words=()) is None                # frase inventata sul rumore
    assert out(text=" Привет всем", words=()) is None                         # alfabeto sbagliato per l'inglese
    assert out(text="  ", words=()) is None
    empty = _recognizer(FakeModel([("en", 0.9)]))
    empty.model.segment = False
    assert empty.transcribe(AUDIO) is None                                    # nessun segmento


def test_runaway_decoding_is_cut_short_and_dropped():
    def run(seconds, tokens, **settings):
        m = _recognizer(FakeModel([("en", 0.9)], _segment(tokens=tokens)), **settings)
        return m.transcribe(np.zeros(int(seconds * SAMPLE_RATE), dtype="float32")), m.model.caps[0]

    res, cap = run(1.5, tokens=5)
    assert cap == 24 + 16 * 1.5 and res.text == "Push the left side."      # tetto in proporzione alla durata
    res, cap = run(1.5, tokens=48)
    assert res is None                                                      # tetto raggiunto: e' una fuga
    res, cap = run(13.0, tokens=220)
    assert cap is None and res is not None                                  # oltre i token che restano: nessun tetto
    res, cap = run(1.5, tokens=200, max_tokens_per_s=0.0)
    assert cap is None and res is not None                                  # spento dalla configurazione
    res, cap = run(1.0, tokens=5, max_tokens_base=10, max_tokens_per_s=8.0)
    assert cap == 18


def test_encoder_gets_the_thirty_second_window():
    def frames(seconds):
        m = _recognizer(FakeModel([("en", 0.9)]))
        m.transcribe(np.zeros(int(seconds * SAMPLE_RATE), dtype="float32"))
        return m.model.encoded[0]

    short = frames(1.5)
    assert short.shape == (4, 3000) and short[:, :150].all() and not short[:, 150:].any()   # zeri dopo la frase
    long = frames(40.0)
    assert long.shape == (4, 3000) and long.all()                                 # audio troppo lungo: i primi 30 s


def test_language_probe_uses_one_encoder_pass():
    m = _recognizer(FakeModel([("es", 0.55), ("it", 0.40)]))
    assert m.detect(np.zeros(int(0.9 * SAMPLE_RATE), dtype="float32")) == "it"    # stessa scelta di transcribe
    assert m.model.encoded[0].shape == (4, 3000) and m.model.heard == 1 and not m.model.decoded and not m.model.public


def test_falls_back_to_public_api_when_internals_are_missing():
    m = _recognizer(FakeModel([("es", 0.55), ("it", 0.40), ("en", 0.01)], internals=False))
    res = m.transcribe(AUDIO)
    assert (res.language, res.detected, res.detected_prob, res.retried, res.text) == ("it", "es", 0.55, True, "Push the left side.")
    assert [p[1] for p in m.model.real_runs] == [None, "it"] and m._fast is False     # come prima: due giri
    encodes = len(m.model.encoded)
    m.transcribe(AUDIO)
    assert len(m.model.encoded) == encodes and len(m.model.real_runs) == 4         # non ci riprova a ogni frase
    assert m.detect(AUDIO) == "it" and m.model.public_detect == 1

    off = _recognizer(FakeModel([("en", 0.9)]))
    off._fast = False                                                             # spento dalla configurazione
    assert off.transcribe(AUDIO).text == "Push the left side." and not off.model.encoded and len(off.model.real_runs) == 1


def test_probe_falls_back_too():
    m = _recognizer(FakeModel([("en", 0.9), ("it", 0.05)]))
    m.model.model.detect_language = None       # manca la funzione di CTranslate2
    assert m.detect(AUDIO) == "en" and m.model.public_detect == 1 and m._fast is False
    assert m.transcribe(AUDIO).language == "en" and len(m.model.real_runs) == 1
