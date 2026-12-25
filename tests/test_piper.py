"""Voci Piper: le lingue che Kokoro non parla (0.13.0). Nessun modello scaricato: le voci sono finte."""
import threading
import time

import numpy as np
import pytest

from livetrade_cod import tts
from livetrade_cod.commands import VoiceCommands
from livetrade_cod.config import DEFAULT_VOICES, SpeechConfig, TranslateConfig
from livetrade_cod.gui import LANG_CODES, VOICE_LANGS
from livetrade_cod.piper_voice import Tashkeel, is_piper, phoneme_ids, voice_file
from livetrade_cod.translate import Translator


class FakePiper:
    rate = 22050
    made = []

    def __init__(self, voice, opts=None):
        FakePiper.made.append(voice)

    def synthesize(self, text, speed):
        return np.full(2205, 0.5, dtype="float32")


def _synth(monkeypatch, piper=FakePiper):
    FakePiper.made = []
    monkeypatch.setattr(tts, "PiperVoice", piper)
    monkeypatch.setattr(tts, "session_options", lambda cfg: None)
    s = tts.Synthesizer.__new__(tts.Synthesizer)
    s.cfg, s._known, s._cache, s._pinned, s.cache_hits = SpeechConfig(cache_dir=""), {"im_nicola", "if_sara"}, \
        __import__("collections").OrderedDict(), {}, 0
    s._piper, s._piper_loading, s._piper_lock = {}, set(), threading.Lock()
    return s


def test_every_language_in_the_interface_has_a_voice_and_a_translator():
    t = Translator(TranslateConfig())
    assert set(VOICE_LANGS) == set(LANG_CODES)
    for a in LANG_CODES:
        for b in LANG_CODES:
            assert t.can_translate(a, b), (a, b)


def test_piper_names():
    assert is_piper(DEFAULT_VOICES["de"]) and not is_piper("im_nicola") and not is_piper(None)
    assert voice_file("de_DE-thorsten-medium") == "de/de_DE/thorsten/medium/de_DE-thorsten-medium.onnx"


def test_phonemes_are_padded_and_unknown_ones_skipped():
    assert phoneme_ids("ab?", {"^": [1], "_": [0], "$": [2], "a": [5], "b": [6]}) == [1, 0, 5, 0, 6, 0, 2]


def test_piper_voice_loads_once_and_comes_out_at_kokoro_rate(monkeypatch):
    s = _synth(monkeypatch)
    assert s.can_speak("de") and not s.ready("de") and s.ready("it")
    audio = s.synthesize("Hallo", "de", voice="if_sara")          # una voce di Kokoro non sa il tedesco: resta la sua
    assert abs(len(audio) - 2400) <= 1 and s.ready("de")
    s.synthesize("Hallo du", "de")
    assert FakePiper.made == [DEFAULT_VOICES["de"]]


def test_loading_in_background_and_retry_after_a_failure(monkeypatch):
    state = {"fail": True}

    class Flaky(FakePiper):
        def __init__(self, voice, opts=None):
            if state["fail"]:
                raise OSError("rete assente")

    s = _synth(monkeypatch, Flaky)

    def settle():
        s.prepare_async("pl")
        end = time.monotonic() + 5
        while s._piper_loading and time.monotonic() < end:
            time.sleep(0.01)

    settle()
    assert not s.ready("pl")
    state["fail"] = False
    settle()
    assert s.ready("pl")


def test_your_real_voice_goes_through_while_the_voice_downloads():
    from livetrade_cod.events import Subtitle
    from livetrade_cod.speech import SpeechSink

    asked = []

    class Loading:
        sample_rate = 24000
        def can_speak(self, lang): return True
        def ready(self, lang): return False
        def prepare_async(self, lang): asked.append(lang)

    sink = SpeechSink.__new__(SpeechSink)
    sink.synth, sink.cfg, sink.lang = Loading(), SpeechConfig(), "en"
    sub = Subtitle(1, True, "it", "ciao", "Hallo", True, [], {}, "mt", "de")
    assert sink.unspoken(sub) == "senza_voce" and asked == ["de"]


def test_arabic_gets_its_short_vowels():
    pytest.importorskip("onnxruntime")
    out = Tashkeel()("العدو في المنزل 2!")
    assert out != "العدو في المنزل 2!" and any("\u064b" <= c <= "\u0652" for c in out)
    assert "".join(c for c in out if not "\u064b" <= c <= "\u0652") == "العدو في المنزل 2!"


@pytest.mark.parametrize("name, code", [("tedesco", "de"), ("arabo", "ar"), ("polacco", "pl"), ("russo", "ru"),
                                        ("olandese", "nl"), ("turco", "tr"), ("portoghese", "pt")])
def test_command_for_the_new_languages(name, code):
    assert VoiceCommands("it", lambda l: l).parse(f"Claude, traduci in {name}") == code


def test_command_spoken_in_arabic():
    assert VoiceCommands("ar", lambda l: l).parse("كلود، ترجم German") == "de"
