"""Comandi a voce: «Claude, traduci in inglese» / «Claude, traduci in auto» (0.12.0)."""
import queue
import threading

import numpy as np
import pytest

from livetrade_cod.commands import AUTO, UNKNOWN, VoiceCommands
from livetrade_cod.events import Subtitle, Utterance, Word
from livetrade_cod.pipeline import Pipeline
from livetrade_cod.speech import LanguageFollower, OwnVoice


@pytest.mark.parametrize("text, lang", [
    ("Claude, traduci in inglese.", "en"), ("Cloud traduci in spagnolo", "es"), ("Ok Clod, traducimi in francese!", "fr"),
    ("Claude, traduci in auto.", AUTO), ("Claude traduci in automatico", AUTO), ("Claude, traduci in italiano", "it"),
    ("Claude, traduci in tedesco e andiamo", "de"), ("Claude, traduci in", UNKNOWN),
    ("L'ho fatta con Claude. Allora, spesso gioco da solo", ""), ("un'app che mi traduce in italiano", ""),
    ("andiamo in auto fino al ponte", ""), ("Clouad traduce in inglese", "en"), ("Kload, traduci in auto", AUTO),
    ("L'ho fatta con Claude, traduce quelli del team in tempo reale", ""), ("Claude, vai a sinistra", ""), ("", "")])
def test_command_needs_keyword_verb_and_language(text, lang):
    assert VoiceCommands("it", lambda l: l).parse(text) == lang


@pytest.mark.parametrize("own, text", [
    ("en", "Claude, translate to Spanish"), ("fr", "Claude, traduis en espagnol"), ("de", "Claude, übersetze auf Spanisch"),
    ("pt", "Claude, traduz para espanhol"), ("pl", "Claude, przetłumacz na hiszpański"), ("nl", "Claude, vertaal naar Spaans"),
    ("ru", "Клод, переведи на испанский"), ("tr", "Claude, İspanyolca çevir")])
def test_command_in_every_interface_language(own, text):
    assert VoiceCommands(own, lambda l: l).parse(text) == "es"


def test_language_can_follow_after_a_pause():
    vc = VoiceCommands("it", lambda l: l)
    assert vc.hear("inglese") is None
    assert vc.hear("Claude, traduci in") == UNKNOWN and vc.waiting()
    assert vc.hear("Inglese.") == "en" and not vc.waiting()
    assert vc.hear("Inglese.") is None
    vc.hear("Claude, traduci in")
    assert vc.hear("sono dietro la casa inglese") is None         # una frase normale resta una frase


def _sub(lang, text, detected="", prob=0.0, via=""):
    return Subtitle(1, True, lang, text, text, False, [Word(w, 0.9) for w in text.split()], via=via,
                    detected=detected, detected_prob=prob)


def test_automatic_language_ignores_false_returns_to_yours():
    f = LanguageFollower(["en", "es"], "en", own="it", min_words=3, min_confidence=0.5)
    f.emit(_sub("it", "Rosado, Rosado, Rosado", "es", 1.0, "uguale"))
    f.emit(_sub("it", "Ben bro, ben", "it", 0.49))
    f.emit(_sub("it", "Come up, get me up.", "en", 0.55))
    assert f.lang == "en"
    f.emit(_sub("it", "sono a terra dietro la macchina", "it", 0.98))
    assert f.lang == "it" and f.direct


def test_pinned_language_wins_and_auto_resumes_from_the_last_teammate():
    told = []
    f = LanguageFollower(["en", "es"], "it", own="it", min_words=3, min_confidence=0.5, on_change=told.append)
    f.pin("en")
    f.emit(_sub("es", "vamos todos a la casa", "es", 0.99))
    assert f.lang == "en" and not f.direct and told == []
    f.pin("")
    assert f.lang == "es"


def test_pipeline_runs_the_command_and_does_not_send_it_to_teammates():
    a = np.zeros(32000, dtype="float32")
    texts = {1: "Claude, traduci in spagnolo", 2: "sono sul tetto", 3: "Claude, traduci in auto", 4: "sono sul tetto"}
    follower, got, originals = LanguageFollower(["en"], "it", own="it"), [], []

    class Eng:
        uid = 1
        def hear(self, audio):                                     # i compagni parlano la tua lingua
            return texts[len(audio) - 32000]
        def process(self, utt, target):
            t = texts[utt.uid]
            return Subtitle(utt.uid, True, "it", t, "X", True, [Word(w) for w in t.split()], {}, "mt", target)

    class Voice:
        def unspoken(self, sub): return ""
        def keep_original(self, *a): pass
        def say_original(self, uid, *a): originals.append(uid)

    p = Pipeline.__new__(Pipeline)
    p.engine, p.sinks, p.timing = Eng(), [type("S", (), {"emit": lambda self, s: got.append(s)})()], None
    p.target, p.on_language, p._spec, p.spec_used, p.spec_wasted, p.error = (lambda: follower.lang), None, None, 0, 0, None
    p.own_voice = OwnVoice(Voice(), "it", 16000, live=lambda since: True)
    p.commands = VoiceCommands("it", lambda l: follower.pin("" if l == AUTO else l) or l)
    p._queue, p.done = queue.Queue(), threading.Event()
    for uid in texts:
        p._queue.put(Utterance(np.zeros(32000 + uid, dtype="float32"), 1.0, 1.2, uid=uid))
    p._queue.put(None)
    p._work()
    assert p.error is None and originals == []
    assert [(s.voice, s.tgt_lang) for s in got] == [("comando", "it"), ("tradotta", "es"), ("comando", "it"), ("diretta", "it")]
