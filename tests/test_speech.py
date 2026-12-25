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

    ready = can_speak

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


# ---- 0.11.0: nel senso inverso niente va perso, e si vede come ti sentono --------------------------

def _utt(uid, seconds=1.0, rate=16000):
    """Frase del tuo microfono: 250 ms di silenzio (il margine tenuto dal VAD), poi voce."""
    from livetrade_cod.events import Utterance

    audio = np.zeros(int(seconds * rate), dtype="float32")
    audio[rate // 4:] = 0.2
    now = time.perf_counter()
    return Utterance(audio, now, now + 0.4, uid=uid)


def test_resample_keeps_pitch_and_trim_quiet_cuts_the_leading_silence():
    from livetrade_cod.speech import resample, trim_quiet

    t = np.arange(16000) / 16000
    tone = (0.5 * np.sin(2 * np.pi * 440 * t)).astype("float32")
    out = resample(tone, 16000, 24000)
    assert len(out) == 24000 and out.dtype == np.float32
    expect = 0.5 * np.sin(2 * np.pi * 440 * np.arange(24000) / 24000)
    assert float(np.abs(out - expect)[200:-200].max()) < 0.02        # stessa nota, stessa ampiezza
    assert resample(tone, 16000, 16000) is not None and len(resample(tone[:1], 16000, 24000)) == 1

    phrase = np.concatenate([np.zeros(3200), tone[:4800], np.zeros(1600)]).astype("float32")   # 200 + 300 + 100 ms
    cut = trim_quiet(phrase, 16000)
    assert 4800 <= len(cut) <= 4800 + 2 * 800 + 320                  # resta la voce con 50 ms di margine per lato
    assert abs(float(cut[0])) < 1e-6 and float(np.abs(cut).max()) > 0.4
    silence = np.zeros(8000, dtype="float32")
    assert len(trim_quiet(silence, 16000)) == 8000                   # niente voce: non si tocca


def test_own_voice_never_loses_a_phrase():
    from livetrade_cod.events import Word
    from livetrade_cod.speech import OwnVoice

    synth, out, seen = FakeSynth(langs=("en",)), FakeOutput(), []
    cfg = SpeechConfig()
    cfg.max_age_s = 0                                    # cinque frasi una sull'altra: qui il ritardo non conta
    sink = SpeechSink(synth, out, cfg, "en", on_outcome=lambda uid, o, ms: seen.append((uid, o)))
    own = OwnVoice(sink, "it", 16000)

    def heard(uid, text, render, prob, **kw):
        return Subtitle(uid, True, "it", text, render, kw.pop("translated", True),
                        [Word(w, prob) for w in text.split()], {"total_ms": 300.0}, tgt_lang=kw.pop("tgt", "en"), **kw)

    def route(uid, sub):                                 # come fa la pipeline: decide, poi consegna alle uscite
        sub = own.route(_utt(uid), sub)
        sink.emit(sub)                                   # la voce sintetica dice solo la frase tradotta
        return sub

    said = route(1, heard(1, "sono sul tetto dove siamo scesi", "On the roof where we went down.", 0.9))
    lost = route(2, None)                                                       # scartata dal riconoscimento
    unsure = route(3, heard(3, "vengo a te", "I'll come to you.", 0.27))
    same = route(4, heard(4, "here you go", "here you go", 0.9, translated=False, via="uguale"))
    mute = route(5, heard(5, "sono sul tetto dove siamo scesi", "Auf dem Dach.", 0.9, tgt="de"))
    assert [(s.voice, s.why) for s in (said, lost, unsure, same, mute)] == [
        ("tradotta", ""), ("ripetuta", "non_capita"), ("ripetuta", "incerta"), ("tradotta", ""),
        ("ripetuta", "senza_voce")]
    assert all(s.own for s in (said, lost, unsure, same, mute)) and lost.src_text == "" and lost.src_lang == "it"
    sink.close(5)
    assert [c[0] for c in synth.calls] == ["On the roof where we went down.", "here you go"]
    assert seen == [(1, "detta"), (2, "voce_vera"), (3, "voce_vera"), (4, "detta"), (5, "voce_vera")]
    assert sink.originals == 3 and sink.skipped_unsure == 0 and "3 con la tua voce vera" in sink.summary()
    one = (16000 * 3 // 4 + 800) * 3 // 2                # 750 ms di voce + 50 ms di margine, portati a 24 kHz
    assert out.samples == 2 * 2400 + 3 * one
    assert own.counts == {"tradotta": 2, "ripetuta": 3}


def test_own_voice_can_be_switched_off_and_covers_a_failed_synthesis():
    from livetrade_cod.events import Word
    from livetrade_cod.speech import OwnVoice

    class Broken(FakeSynth):
        def synthesize(self, text, lang, speed=None):
            raise ValueError("fonemi")

    sub = lambda uid, prob: Subtitle(uid, True, "it", "vengo a te", "I'll come to you.", True,
                                     [Word(w, prob) for w in "vengo a te".split()], {"total_ms": 300.0}, tgt_lang="en")
    synth, out, seen = FakeSynth(langs=("en",)), FakeOutput(), []
    sink = SpeechSink(synth, out, SpeechConfig(), "en", on_outcome=lambda uid, o, ms: seen.append((uid, o)))
    off = OwnVoice(sink, "it", 16000, replay=False)
    lost = off.route(_utt(1), sub(1, 0.27))
    sink.emit(lost)
    assert off.route(_utt(2), None).voice == "persa"
    sink.close(5)
    assert lost.voice == "persa" and lost.why == "incerta" and out.samples == 0
    assert seen == [(1, "incerta")] and sink.skipped_unsure == 1         # come prima: resta muta, e si sa perche'

    out, seen = FakeOutput(), []
    sink = SpeechSink(Broken(langs=("en",)), out, SpeechConfig(), "en", on_outcome=lambda uid, o, ms: seen.append((uid, o)))
    own = OwnVoice(sink, "it", 16000)
    ok = own.route(_utt(7), sub(7, 0.9))
    sink.emit(ok)
    sink.close(5)
    assert ok.voice == "tradotta" and seen == [(7, "voce_vera")] and out.samples > 0 and sink.failed == 1


def test_own_voice_is_live_only_if_the_real_voice_was_open_for_the_whole_phrase():
    from livetrade_cod.speech import DirectVoiceSource, OwnVoice

    class Src:
        name = "mic"
        def chunks(self): return iter(())
        def stop(self): pass

    state = {"direct": False}
    live = DirectVoiceSource(Src(), FakeOutput(), 16000, lambda: state["direct"], step=0.5)
    before = time.perf_counter()
    assert live.gain() == 0.0 and not live.passed(before - 1.0)       # chiusa: la frase non e' passata
    state["direct"] = True
    assert live.gain() == 0.5 and live.gain() == 1.0                  # si apre sfumando
    time.sleep(0.08)
    opened = time.perf_counter()
    assert live.gain() == 1.0 and live.passed(opened) and not live.passed(before - 1.0)
    live.error = OSError("uscita persa")
    assert not live.passed(opened)                                    # dispositivo in errore: non e' passato niente
    list(live.chunks())

    synth, out = FakeSynth(langs=("en",)), FakeOutput()
    sink = SpeechSink(synth, out, SpeechConfig(), "en")
    flag = {"passed": True}
    own = OwnVoice(sink, "it", 16000, live=lambda since: flag["passed"])
    a = own.untranslated(_utt(1))
    flag["passed"] = False                                            # i compagni hanno cambiato lingua a meta' frase
    b = own.untranslated(_utt(2))
    sink.close(5)
    assert (a.voice, b.voice) == ("diretta", "ripetuta") and a.src_text == "" and a.final and a.own
    assert out.samples > 0 and sink.originals == 1 and synth.calls == []


def test_pipeline_skips_recognition_when_teammates_speak_your_language():
    import queue
    import threading
    from livetrade_cod.events import Utterance
    from livetrade_cod.pipeline import Pipeline
    from livetrade_cod.speech import OwnVoice

    class Eng:
        calls = 0
        def process(self, utt, target):
            Eng.calls += 1
            return None                                  # il riconoscimento non ci ha capito niente

    class Voice:                                         # al posto di SpeechSink
        originals = []
        def unspoken(self, sub): return ""
        def keep_original(self, *a): pass
        def say_original(self, uid, audio, rate, t_end, lang=""): Voice.originals.append(uid)

    got, heard = [], {"lang": "it"}
    p = Pipeline.__new__(Pipeline)
    p.engine, p.sinks, p.timing = Eng(), [type("S", (), {"emit": lambda self, s: got.append(s)})()], None
    p.target, p.on_language, p._spec, p.spec_used, p.spec_wasted, p.error = (lambda: heard["lang"]), None, None, 0, 0, None
    p.own_voice = OwnVoice(Voice(), "it", 16000, live=lambda since: True)
    p._queue, p.done = queue.Queue(), threading.Event()
    worker = threading.Thread(target=p._work)
    worker.start()
    a = np.zeros(1600, dtype="float32")
    p._queue.put(Utterance(a, 1.0, 1.2, final=False, uid=1, spec=True)); time.sleep(0.05)
    p._queue.put(Utterance(a, 1.0, 1.4, uid=1)); time.sleep(0.05)
    assert Eng.calls == 0 and [(s.uid, s.voice, s.own) for s in got] == [(1, "diretta", True)]   # modelli lasciati liberi
    heard["lang"] = "en"                                 # ora l'ultimo compagno sentito e' straniero
    p._queue.put(Utterance(a, 2.0, 2.4, uid=2)); p._queue.put(None)
    worker.join(5)
    assert Eng.calls == 1 and [(s.uid, s.voice, s.why) for s in got][1:] == [(2, "ripetuta", "non_capita")]
    assert Voice.originals == [2]


def test_finished_phrases_go_before_deferrable_jobs():
    import threading
    from livetrade_cod.config import Config
    from livetrade_cod.pipeline import Engine, Turn

    turn, order = Turn(), []
    turn.__enter__()                                     # i modelli sono occupati
    assert not turn.acquire_spare(0.02)                  # un lavoro rimandabile non aspetta oltre il suo tempo

    def spare():
        if turn.acquire_spare(2.0):
            order.append("rimandabile")
            turn.release()

    def final():
        with turn:
            order.append("finita")

    threads = [threading.Thread(target=spare), threading.Thread(target=final)]
    threads[0].start(); time.sleep(0.05)                 # il rimandabile e' in coda da prima...
    threads[1].start(); time.sleep(0.05)
    turn.release()
    for t in threads:
        t.join(5)
    assert order == ["finita", "rimandabile"]            # ...ma passa prima la frase finita

    class Rec:
        def detect(self, audio): return "en"
        def transcribe(self, audio, final=True): return "testo"

    eng = Engine.__new__(Engine)
    eng.cfg, eng.recognizer, eng._lock, eng.spare_skipped = Config(), Rec(), Turn(), 0
    eng.cfg.asr.spare_wait_ms = 20
    assert eng.detect_language(None) == "en" and eng.transcribe_partial(None) == "testo"
    with eng._lock:
        assert eng.detect_language(None) == "" and eng.transcribe_partial(None) is None
    assert eng.spare_skipped == 2 and eng.detect_language(None) == "en"


def test_console_and_registry_tell_how_your_phrase_went_out(tmp_path, capsys):
    import json
    from livetrade_cod.events import Word
    from livetrade_cod.registry import RegistrySink
    from livetrade_cod.sinks import ConsoleSink

    timings = {"audio_s": 1.0, "vad_wait_ms": 380.0, "queue_ms": 1.0, "asr_ms": 200.0, "repair_ms": 0.1, "mt_ms": 20.0,
               "total_ms": 420.0}
    live = Subtitle(1, True, "it", "", "", False, [], dict(timings), tgt_lang="it", own=True, voice="diretta")
    again = Subtitle(2, True, "it", "vengo a te", "I'll come to you.", True, [Word("vengo", 0.4)], dict(timings),
                     tgt_lang="en", own=True, voice="ripetuta", why="incerta")
    said = Subtitle(3, True, "it", "sono a terra", "I'm down", True, [Word("sono", 0.9)], dict(timings), "frasario",
                    "en", own=True, voice="tradotta")
    console, reg = ConsoleSink(), RegistrySink(str(tmp_path), {"target": "it"}).for_direction("microfono")
    for sub in (live, again, said):
        console.emit(sub)
        reg.emit(sub)
    text = capsys.readouterr().out
    assert "[TU · IT] => la tua voce vera, in diretta" in text
    assert "[TU · IT] vengo\n   => la tua voce vera (traduzione incerta)" in text and "I'll come to you." not in text
    assert "[TU · IT] sono\n   => I'm down" in text
    reg._root._f.close()
    rows = [json.loads(l) for l in reg.path.read_text(encoding="utf-8").splitlines()][1:]
    assert [(r["uid"], r["voice"], r.get("why")) for r in rows] == [(2, "ripetuta", "incerta"), (3, "tradotta", None)]


def test_overlay_shows_how_teammates_hear_you_on_its_own_line(monkeypatch):
    import pytest
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets
    from livetrade_cod.config import OverlayConfig
    from livetrade_cod.overlay import OverlayWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    w = OverlayWindow(OverlayConfig(max_lines=1))
    w._on_subtitle(Subtitle(5, True, "en", "on the roof", "Sul tetto", True, [], {"total_ms": 300.0}))
    w._on_subtitle(Subtitle(5, True, "it", "", "", False, own=True, voice="diretta"))      # stesso numero: altra pipeline
    assert "Sul tetto" in w.label.text() and "[TU]" in w.label.text() and "Italiano" in w.label.text()
    w._on_subtitle(Subtitle(6, True, "it", "vengo a te", "I'll come to you.", True, tgt_lang="en", own=True, voice="tradotta"))
    assert "[TU → EN]" in w.label.text() and "I&#x27;ll come to you." in w.label.text() and "Sul tetto" in w.label.text()
    w._on_subtitle(Subtitle(7, True, "it", "vengo a te", "I'll come to you.", True, tgt_lang="en", own=True, voice="ripetuta"))
    assert "Italiano" in w.label.text() and "come to you" not in w.label.text()     # passa l'italiano: niente traduzione
    w._own = (0.0, w._own[1])                                                        # scaduta: sparisce solo la tua riga
    w._expire()
    assert "[TU]" not in w.label.text() and "Sul tetto" in w.label.text()

    quiet = OverlayWindow(OverlayConfig(own=False))
    quiet._on_subtitle(Subtitle(8, True, "it", "", "", False, own=True, voice="diretta"))
    assert quiet._own is None and not quiet._lines
    for win in (w, quiet):
        win._timer.stop()
        win._top_timer.stop()
