import time

import numpy as np

from livetrade_cod.config import SpeechConfig, load_config
from livetrade_cod.events import Subtitle
from livetrade_cod.speech import GatedSource, SpeechSink
from livetrade_cod.tts import clean_text, split_text


class FakeSynth:
    sample_rate = 24000
    device = "finto"

    def __init__(self, langs=("it", "en")):
        self.langs = langs
        self.calls = []

    def can_speak(self, lang):
        return lang in self.langs

    def synthesize(self, text, lang, speed=None):
        self.calls.append((text, lang))
        return np.full(2400, 0.1, dtype="float32")


class FakeOutput:
    name = "finta"

    def __init__(self):
        self.samples = 0
        self.rate = 0

    def open(self, rate):
        self.rate = rate

    def play(self, audio):
        self.samples += len(audio)

    def close(self):
        pass


def _sub(uid, text, total_ms=500.0, translated=True, final=True):
    return Subtitle(uid, final, "en", "source", text, translated, [], {"total_ms": total_ms})


def test_clean_text_removes_markers():
    assert clean_text("per(?) il XZQ1 [ok]...") == "per il ok ."
    assert clean_text("(?) ...") == ""


def test_split_text_short_first_piece():
    parts = split_text("Buttalo, buttagli quel Wilson, che potrebbe essere quello che mi ha dato quel numero.")
    assert len(parts) >= 2 and len(parts[0]) < 40
    assert " ".join(parts) == "Buttalo, buttagli quel Wilson, che potrebbe essere quello che mi ha dato quel numero."
    assert split_text("Grazie.") == ["Grazie."]
    assert split_text("nemico UAV sopra stanno spingendo dallo stadio") == ["nemico UAV sopra stanno spingendo dallo stadio"]


def test_sink_speaks_translated_finals_only():
    synth, out = FakeSynth(), FakeOutput()
    sink = SpeechSink(synth, out, SpeechConfig(), "it")
    sink.emit(_sub(1, "Nemico sul tetto."))
    sink.emit(_sub(2, "parziale", final=False))
    sink.emit(_sub(3, "gia' in italiano", translated=False))
    sink.close(5)
    assert [c[0] for c in synth.calls] == ["Nemico sul tetto."]
    assert out.rate == 24000 and out.samples == 2400
    row = sink.rows[0]
    assert row["voice_total_ms"] >= 500 and row["tts_first_ms"] >= 0 and not row["skipped"]
    assert sink.error is None and "1 frasi dette" in sink.summary()


def test_sink_skips_stale_and_unsupported_language():
    synth, out = FakeSynth(), FakeOutput()
    sink = SpeechSink(synth, out, SpeechConfig(max_age_s=2.0), "it")
    sink.emit(_sub(1, "troppo tardi", total_ms=3000.0))
    sink.emit(_sub(2, "in tempo", total_ms=300.0))
    sink.close(5)
    assert [c[0] for c in synth.calls] == ["in tempo"] and sink.skipped_old == 1
    assert [r["skipped"] for r in sink.rows] == ["vecchia", ""]

    synth = FakeSynth()
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(), "de")   # Kokoro non ha il tedesco
    sink.emit(_sub(1, "Feind auf dem Dach"))
    sink.close(5)
    assert synth.calls == [] and sink.skipped_lang == 1


def test_gated_source_mutes_while_speaking():
    class Src:
        name = "x"
        def chunks(self):
            for _ in range(2):
                yield np.ones(4, dtype="float32"), 0.0
        def stop(self):
            pass

    sink = SpeechSink(FakeSynth(), FakeOutput(), SpeechConfig(), "it")
    gated = GatedSource(Src(), sink)
    assert all(c.max() == 1.0 for c, _ in gated.chunks())
    sink.t_quiet = time.perf_counter() + 10
    assert all(c.max() == 0.0 for c, _ in gated.chunks())
    sink.close(5)


def test_speech_config_merges_voices(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[speech]\nenabled = true\nspeed = 1.3\n[speech.voices]\nit = "if_sara"\n', encoding="utf-8")
    cfg = load_config(str(p))
    assert cfg.speech.enabled and cfg.speech.speed == 1.3
    assert cfg.speech.voices["it"] == "if_sara" and cfg.speech.voices["en"] == "am_michael"


def test_sink_skips_when_previous_voice_still_playing_too_long():
    synth, out = FakeSynth(), FakeOutput()
    sink = SpeechSink(synth, out, SpeechConfig(max_age_s=2.0), "it")
    sink.t_quiet = time.perf_counter() + 10      # una voce precedente suona ancora per 10 s
    sink.emit(_sub(1, "arriverebbe tardi", total_ms=300.0))
    sink.close(5)
    assert synth.calls == [] and sink.skipped_old == 1 and out.samples == 0


def test_sink_speeds_up_with_backlog():
    class SpeedSynth(FakeSynth):
        def synthesize(self, text, lang, speed=None):
            self.calls.append((text, speed))
            return np.full(2400, 0.1, dtype="float32")

    synth = SpeedSynth()
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(speed=1.1, backlog_speed=1.4, max_age_s=0), "it")
    sink.emit(_sub(1, "prima"))
    sink.close(5)
    assert synth.calls[0][1] == 1.1
    synth = SpeedSynth()
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(speed=1.1, backlog_speed=1.4, max_age_s=0), "it")
    sink.t_quiet = time.perf_counter() + 1.0
    sink.emit(_sub(2, "seconda"))
    sink.close(5)
    assert synth.calls[0][1] == 1.4


def test_sink_keeps_unsure_sentences_silent():
    from livetrade_cod.events import Word

    synth = FakeSynth()
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(min_confidence=0.6), "it")
    unsure = _sub(1, "uovonachco")
    unsure.words = [Word("huevonachco", 0.2)]
    sure = _sub(2, "Da lontano.")
    sure.words = [Word("De", 0.9), Word("lejos", 0.8)]
    sink.emit(unsure)
    sink.emit(sure)
    sink.close(5)
    assert [c[0] for c in synth.calls] == ["Da lontano."] and sink.skipped_unsure == 1


def test_sink_is_stricter_on_short_sentences_and_reports_outcomes():
    from livetrade_cod.events import Word

    class Broken(FakeSynth):
        def synthesize(self, text, lang, speed=None):
            if "rotta" in text:
                raise ValueError("fonemi")
            return super().synthesize(text, lang, speed)

    synth, seen = Broken(), []
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(), "it", on_outcome=lambda uid, o, ms: seen.append((uid, o)))
    short = _sub(1, "un altro, un altro")                       # due parole a 0.55: sopra 0.5 ma sotto la soglia breve
    short.words = [Word("another,", 0.55), Word("another", 0.55)]
    book = _sub(2, "Attacchiamo")                               # stessa confidenza, ma viene dal frasario
    book.words, book.via = [Word("push", 0.55)], "frasario"
    long = _sub(3, "Il nemico sta salendo dalle scale adesso")
    long.words = [Word(w, 0.55) for w in "the enemy is coming up the stairs".split()]
    for s in (short, book, _sub(4, "frase rotta"), long):
        sink.emit(s)
    sink.close(5)
    assert [c[0] for c in synth.calls] == ["Attacchiamo", "Il nemico sta salendo dalle scale adesso"]
    assert sorted(seen) == [(1, "incerta"), (2, "detta"), (3, "detta"), (4, "errore")]   # la frase rotta non ferma la voce
    assert sink.error is None and sink.failed == 1


def test_play_exact_writes_only_the_samples_it_was_given():
    from livetrade_cod.speech import play_exact

    class FakePlayer:
        """Come il player di soundcard: `play` riempirebbe tutto lo spazio libero, anche oltre i dati."""
        channelmap = [0, 1]
        def __init__(self): self.written, self.free = [], [0, 300, 1000, 1000]
        def _render_available_frames(self): return self.free.pop(0)
        def _render_buffer(self, n):
            self.written.append(n)
            import soundcard.mediafoundation as mf
            return [mf._ffi.new("BYTE[]", n * 2 * 4)]
        def _render_release(self, n): pass

    import pytest
    pytest.importorskip("soundcard.mediafoundation")
    p = FakePlayer()
    play_exact(p, np.ones(512, dtype="float32"))
    assert p.written == [300, 212]            # mai piu' dei campioni rimasti, anche con 1000 posti liberi


def test_passthrough_plays_live_and_ducks_under_voice():
    from livetrade_cod.speech import PassthroughSource

    class Src:
        name = "x"
        def chunks(self):
            for _ in range(3):
                yield np.ones(160, dtype="float32"), 0.0
                time.sleep(0.02)
        def stop(self):
            pass

    class Out(FakeOutput):
        def __init__(self):
            super().__init__()
            self.peaks = []
        def play(self, audio):
            super().play(audio)
            self.peaks.append(float(np.abs(audio).max()))

    out = Out()
    src = PassthroughSource(Src(), out, 16000, cushion_ms=0)
    assert sum(len(c) for c, _ in src.chunks()) == 480      # la pipeline riceve tutto invariato
    src._thread.join(2)
    assert out.rate == 16000 and out.samples == 480 and out.peaks == [1.0, 1.0, 1.0]

    sink = SpeechSink(FakeSynth(), FakeOutput(), SpeechConfig(), "it")
    sink.t_quiet = time.perf_counter() + 10                  # la voce tradotta sta parlando
    out = Out()
    src = PassthroughSource(Src(), out, 16000, duck=0.25, sink=sink, cushion_ms=0)
    list(src.chunks())
    src._thread.join(2)
    assert out.peaks == [0.25, 0.25, 0.25]
    sink.close(5)
