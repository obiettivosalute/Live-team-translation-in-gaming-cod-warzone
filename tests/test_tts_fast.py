"""Voce piu' pronta: taglio del silenzio, precedenza della voce dal vivo sul frasario, opzioni della sessione.
Nessun modello vero: al posto di Kokoro c'e' un finto che restituisce audio costruito a mano."""
import collections
import threading
import time

import numpy as np
import pytest

from livetrade_cod.config import SpeechConfig
from livetrade_cod.tts import MAX_THREADS, Synthesizer, session_options, split_text, trim_silence

RATE = 24000
MS = RATE // 1000   # campioni per millisecondo


def _voice(ms=300, amp=0.5):
    """Un suono pieno, forte dal primo all'ultimo campione: quello che il taglio non deve toccare."""
    return (amp * np.cos(2 * np.pi * 440 * np.arange(ms * MS) / RATE)).astype("float32")


def _padded(lead_ms, tail_ms, noise=0.0):
    """Il suono con del (quasi) silenzio prima e dopo, come esce da Kokoro."""
    rnd = np.random.default_rng(1)
    pad = lambda ms: (noise * rnd.uniform(-1, 1, ms * MS)).astype("float32")
    return np.concatenate([pad(lead_ms), _voice(), pad(tail_ms)])


def _synth(kokoro, **cfg):
    s = Synthesizer.__new__(Synthesizer)
    s.cfg, s.kokoro, s._known = SpeechConfig(**{"cache_dir": "", "prewarm_pause_s": 0.5, **cfg}), kokoro, {"im_nicola"}
    s._cache, s._pinned, s.cache_hits = collections.OrderedDict(), {}, 0
    s._create, s._stop = threading.Lock(), threading.Event()
    return s


class Padded:
    """Kokoro finto: ogni pezzo e' il suono con 80 ms di silenzio prima e 300 dopo."""
    def __init__(self):
        self.n = 0

    def create(self, text, voice, speed, lang):
        self.n += 1
        return _padded(80, 300), RATE


# ---- taglio del silenzio ----------------------------------------------------------------------------

def test_trim_removes_silence_and_keeps_a_margin():
    voice = _voice()
    out = trim_silence(_padded(80, 300), RATE, db=-40, lead_ms=10, tail_ms=100)
    assert len(out) == len(voice) + 110 * MS                              # 70 ms in meno prima, 200 dopo
    assert np.array_equal(out[10 * MS:10 * MS + len(voice)], voice)       # il suono non viene toccato


def test_trim_ignores_faint_noise_and_fades_the_cut():
    quiet = 0.5 * 10 ** (-50 / 20)                                        # fruscio a -50 dB dal picco
    out = trim_silence(_padded(80, 300, noise=quiet), RATE, db=-40, lead_ms=10, tail_ms=100)
    assert len(out) == len(_voice()) + 110 * MS
    assert out[0] == 0 and out[-1] == 0                                   # parte e finisce da zero: nessuno schiocco
    assert np.abs(out[:10 * MS]).max() <= quiet and np.abs(out[-100 * MS:]).max() <= quiet


def test_trim_keeps_a_weak_attack():
    soft = (0.5 * 10 ** (-30 / 20) * np.ones(40 * MS)).astype("float32")  # una "f" o una "h": debole ma parte della parola
    audio = np.concatenate([np.zeros(80 * MS, dtype="float32"), soft, _voice(), np.zeros(300 * MS, dtype="float32")])
    out = trim_silence(audio, RATE, db=-40, lead_ms=10, tail_ms=100)
    assert len(out) == len(soft) + len(_voice()) + 110 * MS
    assert np.array_equal(out[10 * MS:50 * MS], soft)


def test_trim_twice_changes_nothing():
    once = trim_silence(_padded(80, 300, noise=0.001), RATE)
    assert trim_silence(once, RATE) is once
    stored = (np.clip(once, -1, 1) * 32767).astype("int16").astype("float32") / 32767   # come torna dal disco
    assert len(trim_silence(stored, RATE)) == len(stored)


def test_trim_leaves_alone_what_has_no_silence_to_cut():
    for audio in (np.full(100, 0.5, dtype="float32"), np.zeros(1000, dtype="float32"), np.zeros(0, dtype="float32")):
        assert trim_silence(audio, RATE) is audio
    padded = _padded(80, 300)
    assert trim_silence(padded, RATE, db=0) is padded                     # 0 dB = taglio spento
    short = _padded(5, 300)                                               # meno silenzio del margine: l'inizio resta
    out = trim_silence(short, RATE, db=-40, lead_ms=10, tail_ms=100)
    assert np.array_equal(out, short[:5 * MS + len(_voice()) + 100 * MS])


def test_synthesized_audio_is_trimmed_and_scaled():
    k = Padded()
    s = _synth(k, volume=0.5)
    audio = s.synthesize("Nemico a sinistra", "it")
    assert len(audio) == len(_voice()) + 110 * MS and audio.dtype == np.float32
    assert abs(float(audio[10 * MS]) - 0.25) < 1e-6                       # primo campione del suono, a meta' volume
    s.cfg.trim_db = 0                                                     # spento dalla configurazione
    assert len(s.synthesize("Altra frase", "it")) == len(_padded(80, 300))


def test_voices_saved_by_older_versions_are_trimmed_when_read(tmp_path):
    k = Padded()
    s = _synth(k, cache_dir=str(tmp_path))
    path = s._store_path("it", "im_nicola", 1.15)
    Synthesizer._save_store(path, {"Rianimami": _padded(80, 300)})        # come lo salvava la versione precedente
    assert s.prewarm(["Rianimami"], "it") == 1 and k.n == 0               # il file resta valido: niente da rifare
    audio = s.synthesize("Rianimami", "it")
    assert len(audio) == len(_voice()) + 110 * MS and abs(float(audio[10 * MS]) - 0.5) < 1e-3
    assert s.prewarm(["Rianimami", "Spingi"], "it") == 2 and k.n == 1     # la frase nuova si sintetizza e si salva
    saved = Synthesizer._load_store(path)
    assert {t: len(a) for t, a in saved.items()} == {"Rianimami": len(audio), "Spingi": len(audio)}   # gia' tagliate


# ---- la voce dal vivo passa davanti alla preparazione del frasario -------------------------------------

class Slow:
    """Kokoro finto: il pezzo "Uno" resta in sintesi finche' la prova non lo libera."""
    def __init__(self):
        self.events, self.busy, self.release = [], threading.Event(), threading.Event()

    def create(self, text, voice, speed, lang):
        self.events.append(("inizio", text, time.monotonic()))
        if text == "Uno":
            self.busy.set()
            self.release.wait(5)
        self.events.append(("fine", text, time.monotonic()))
        return np.full(100, 0.5, dtype="float32"), RATE


def test_live_voice_does_not_wait_for_the_phrasebook_and_goes_first():
    k = Slow()
    s = _synth(k, backlog_speed=1.15)                                     # una sola velocita' da preparare
    thread = s.prewarm_async([(["Uno", "Due"], "it")])
    assert k.busy.wait(5)                                                 # il frasario sta sintetizzando "Uno"
    s.synthesize("Dal vivo", "it")                                        # ...e la frase dal vivo non lo aspetta
    t_live = time.monotonic()
    assert [(what, text) for what, text, _ in k.events] == [("inizio", "Uno"), ("inizio", "Dal vivo"), ("fine", "Dal vivo")]
    k.release.set()
    thread.join(5)
    assert not thread.is_alive() and s.prewarmed == 2
    started = {text: t for what, text, t in k.events if what == "inizio"}
    assert started["Due"] - t_live >= 0.4                                 # il frasario riprende dopo la pausa (0,5 s)


def test_phrasebook_does_not_start_a_piece_while_live_voice_is_running():
    k = Slow()
    s = _synth(k, backlog_speed=1.15)
    live = threading.Thread(target=s.synthesize, args=("Uno", "it"), daemon=True)   # qui "Uno" e' la frase dal vivo
    live.start()
    assert k.busy.wait(5)
    thread = s.prewarm_async([(["Due"], "it")])
    time.sleep(0.15)
    assert [text for _, text, _ in k.events] == ["Uno"]                   # "Due" aspetta
    k.release.set()
    live.join(5)
    thread.join(5)
    assert not thread.is_alive() and s.prewarmed == 1


def test_stop_prewarm_ends_the_wait_without_synthesizing():
    k = Padded()
    s = _synth(k)
    s._live_until = float("inf")                                          # una voce dal vivo e' in corso
    thread = s.prewarm_async([(["Uno", "Due"], "it")])
    time.sleep(0.05)
    s.stop_prewarm()
    thread.join(5)
    assert not thread.is_alive() and k.n == 0 and s.prewarmed == 0


def test_two_live_voices_take_turns():
    k = Slow()
    s = _synth(k)
    first = threading.Thread(target=s.synthesize, args=("Uno", "it"), daemon=True)   # ascolto
    first.start()
    assert k.busy.wait(5)
    second = threading.Thread(target=s.synthesize, args=("Microfono", "it"), daemon=True)
    second.start()
    time.sleep(0.1)
    assert [text for _, text, _ in k.events] == ["Uno"]                   # la seconda aspetta la prima
    k.release.set()
    first.join(5)
    second.join(5)
    assert [(what, text) for what, text, _ in k.events][1:] == [("fine", "Uno"), ("inizio", "Microfono"), ("fine", "Microfono")]


class Gated:
    """Kokoro finto: ogni pezzo resta in sintesi finche' la prova non lo libera."""
    def __init__(self, *texts):
        self.events = []
        self.started = {t: threading.Event() for t in texts}
        self.release = {t: threading.Event() for t in texts}

    def create(self, text, voice, speed, lang):
        self.events.append(("inizio", text))
        self.started[text].set()
        self.release[text].wait(5)
        self.events.append(("fine", text))
        return np.full(100, 0.5, dtype="float32"), RATE


def test_phrasebook_waits_for_the_second_of_two_live_voices():
    k = Gated("Ascolto", "Microfono", "Frasario")
    s = _synth(k, backlog_speed=1.15, prewarm_pause_s=0.05)
    first = threading.Thread(target=s.synthesize, args=("Ascolto", "it"), daemon=True)
    first.start()
    assert k.started["Ascolto"].wait(5)
    second = threading.Thread(target=s.synthesize, args=("Microfono", "it"), daemon=True)
    second.start()                                                        # aspetta il lucchetto della prima
    time.sleep(0.05)
    k.release["Ascolto"].set()                                            # la prima finisce: parte la sua pausa...
    assert k.started["Microfono"].wait(5)
    thread = s.prewarm_async([(["Frasario"], "it")])
    time.sleep(0.25)                                                      # ...che e' passata da un pezzo
    assert not k.started["Frasario"].is_set()                             # ma la seconda e' ancora in sintesi
    k.release["Microfono"].set()
    assert k.started["Frasario"].wait(5)                                  # finita anche lei, il frasario riprende
    k.release["Frasario"].set()
    for t in (first, second, thread):
        t.join(5)
    assert k.events.index(("fine", "Microfono")) < k.events.index(("inizio", "Frasario")) and s.prewarmed == 1


# ---- sessione e pezzi --------------------------------------------------------------------------------

def test_session_never_spins_and_caps_threads_only_on_big_processors(monkeypatch):
    pytest.importorskip("onnxruntime")
    monkeypatch.setattr("os.cpu_count", lambda: 24)                       # i9-12900KF: onnxruntime ne prenderebbe 16
    opts = session_options(SpeechConfig())
    assert opts.intra_op_num_threads == MAX_THREADS == 12
    assert opts.get_session_config_entry("session.intra_op.allow_spinning") == "0"
    assert session_options(SpeechConfig(cpu_threads=3)).intra_op_num_threads == 3   # chi sceglie a mano, decide
    monkeypatch.setattr("os.cpu_count", lambda: 16)                       # processore piu' piccolo: decide onnxruntime
    assert session_options(SpeechConfig()).intra_op_num_threads == 0
    monkeypatch.setattr("os.cpu_count", lambda: None)
    assert session_options(SpeechConfig()).intra_op_num_threads == 0


def test_split_text_keeps_unpunctuated_sentences_whole():
    assert split_text("nemico UAV sopra stanno spingendo dallo stadio", 18, 40) == ["nemico UAV sopra stanno spingendo dallo stadio"]
    assert split_text("Rimani vivo, compagno di squadra, per favore rimani vivo, amico.", 18, 40)[0] == "Rimani vivo, compagno di squadra,"
