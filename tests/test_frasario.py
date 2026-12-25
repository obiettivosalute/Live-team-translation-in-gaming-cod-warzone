import json
import time

import numpy as np

from livetrade_cod.config import AsrConfig, VadConfig
from livetrade_cod.events import Subtitle, Utterance, Word
from livetrade_cod.phrasebook import Phrasebook, normalize
from livetrade_cod.registry import RegistrySink, analyze, export, load_records
from livetrade_cod.vad import FRAME, Segmenter
from tests.test_core import ScriptedVad, _feed


def _book():
    return Phrasebook([
        {"it": ["rianimami"], "en": ["res me", "revive me"], "es": ["revíveme"]},
        {"it": ["sono a terra"], "en": ["I'm down"], "es": ["estoy tumbado"]},
        {"it": ["attacchiamo"], "en": ["push", "let's push"]},
        {"en": ["solo inglese"]},
    ])


def test_normalize():
    assert normalize("¡Revíveme, por favor!") == "reviveme por favor"
    assert normalize("I'm  DOWN.") == "i m down"


def test_phrasebook_exact_fuzzy_and_direction():
    pb = _book()
    assert pb.lookup("Res me!", "en", "it") == "Rianimami"
    assert pb.lookup("revive mee", "en", "it") == "Rianimami"          # quasi uguale
    assert pb.lookup("Rianimami", "it", "en") == "Res me"              # senso inverso, prima variante
    assert pb.lookup("revíveme", "es", "en") == "Res me"
    assert pb.lookup("posh", "en", "it") is None                       # frasi corte solo identiche
    assert pb.lookup("where is the loadout", "en", "it") is None
    assert pb.lookup("solo inglese", "en", "it") is None               # manca la lingua d'arrivo
    assert pb.hits == 4 and pb.misses == 3


def test_phrasebook_joins_known_clauses():
    pb = _book()
    assert pb.lookup("I'm down, res me!", "en", "it") == "Sono a terra, rianimami"
    assert pb.lookup("push, push, push", "en", "it") == "Attacchiamo"
    assert pb.lookup("I'm down, he is on the roof", "en", "it") is None   # un pezzo sconosciuto: tutto al traduttore


def test_shipped_phrasebook_is_consistent():
    pb = Phrasebook.load("frasari/warzone.toml")
    assert len(pb) >= 100
    for entry in pb.entries:
        assert {"it", "en", "es"} <= set(entry), entry
    assert pb.lookup("revíveme", "es", "it") == "Rianimami"
    assert pb.lookup("on the roof", "en", "it") == "Sul tetto"
    assert pb.lookup("sono a terra", "it", "en") == "I'm down"
    # una stessa frase non deve portare a due concetti diversi
    for lang in ("it", "en", "es", "fr", "de"):
        seen = {}
        for i, entry in enumerate(pb.entries):
            for v in entry.get(lang, []):
                assert seen.setdefault(normalize(v), i) == i, (lang, v)


def test_segmenter_speculative_matches_final():
    seg = Segmenter(VadConfig(end_silence_ms=384, speculative_ms=160, min_speech_ms=96), frame_vad=ScriptedVad())
    utts = _feed(seg, "s" * 20 + "." * 14)
    assert [(u.spec, u.final) for u in utts] == [(True, False), (False, True)]
    assert len(utts[0].audio) == len(utts[1].audio) and utts[0].uid == utts[1].uid
    assert utts[0].t_closed < utts[1].t_closed

    seg = Segmenter(VadConfig(end_silence_ms=384, speculative_ms=160, min_speech_ms=96), frame_vad=ScriptedVad())
    utts = _feed(seg, "s" * 20 + "." * 6 + "s" * 10 + "." * 14)     # riprende a parlare: il primo tentativo non vale
    assert [u.spec for u in utts] == [True, True, False]
    assert len(utts[0].audio) < len(utts[1].audio) == len(utts[2].audio)

    seg = Segmenter(VadConfig(speculative_ms=0), frame_vad=ScriptedVad())
    assert [u.final for u in _feed(seg, "s" * 20 + "." * 14)] == [True]


def test_segmenter_language_probe_once_per_utterance():
    seg = Segmenter(VadConfig(speculative_ms=0, lang_probe_ms=320), frame_vad=ScriptedVad(), probe=True)
    utts = _feed(seg, "s" * 30 + "." * 12 + "s" * 30 + "." * 12)
    assert [u.probe for u in utts] == [True, False, True, False]
    assert utts[0].uid == utts[1].uid != utts[2].uid
    seg = Segmenter(VadConfig(speculative_ms=0), frame_vad=ScriptedVad())       # senza passthrough: niente sonda
    assert not any(u.probe for u in _feed(seg, "s" * 30 + "." * 12))


def test_recognizer_prefers_target_language_when_close():
    from livetrade_cod.asr import Recognizer

    r = Recognizer.__new__(Recognizer)
    r.cfg, r.languages, r.prefer = AsrConfig(target_bias=2.0), ["es", "it"], "it"
    assert r.choose_language("es", {"es": 0.55, "it": 0.40}) == "it"     # testa a testa: vince l'italiano
    assert r.choose_language("es", {"es": 0.90, "it": 0.05}) == "es"     # spagnolo netto
    assert r.choose_language("pt", {"pt": 0.6, "es": 0.3, "it": 0.05}) == "es"   # fuori elenco: la piu' probabile
    # fuori elenco ma netta, su audio abbastanza lungo: resta quella (un compagno tedesco senza il tedesco in elenco)
    assert r.choose_language("de", {"de": 0.95, "es": 0.04, "it": 0.005}, seconds=2.0) == "de"
    assert r.choose_language("de", {"de": 0.95, "es": 0.04, "it": 0.005}, seconds=0.3) == "es"   # troppo corto per fidarsi
    assert r.choose_language("de", {"de": 0.70, "es": 0.20, "it": 0.05}, seconds=2.0) == "es"   # non abbastanza netta
    r.languages = ["en", "es"]
    assert r.choose_language("es", {"es": 0.5, "it": 0.5}) == "es"       # l'italiano non e' tra le attese


def test_whisper_words_keep_apostrophes_attached():
    from livetrade_cod.asr import join_words

    words = join_words([(" no,", 0.9), (" c", 0.8), ("'è", 0.6), (" la", 0.9), (" safe", 0.7), (" l", 0.9), ("'ho", 0.5), (" ", 0.1)])
    assert [w.text for w in words] == ["no,", "c'è", "la", "safe", "l'ho"]
    assert words[1].prob == 0.6 and words[4].prob == 0.5        # vale il pezzo meno sicuro


def test_engine_handles_language_outside_the_list():
    """Tedesco non in elenco: riconosciuto netto viene tradotto dal tedesco; forzato a "inglese" e restituito
    uguale dal traduttore non diventa «gia' nella tua lingua»."""
    import threading
    from livetrade_cod.asr import AsrResult
    from livetrade_cod.config import Config
    from livetrade_cod.glossary import Glossary, Repairer
    from livetrade_cod.pipeline import Engine

    class Rec:
        languages = ["en", "it"]
        def __init__(self, result): self.result = result
        def transcribe(self, audio, final=True): return self.result

    class Tr:
        def __init__(self, loaded): self.loaded, self.calls = set(loaded), []
        def can_translate(self, src, tgt): return src in ("en", "de")
        def ready(self, src, tgt): return src in self.loaded
        def preload(self, sources, tgt): self.loaded.update(sources)
        def translate(self, text, src, tgt):
            self.calls.append(src)
            return "Incredibile, guardo laggiù." if src == "de" else text   # l'inglese->italiano non tocca il tedesco

    def engine(result, loaded):
        e = Engine.__new__(Engine)
        e.cfg = Config()
        e.repairer = Repairer(Glossary(), e.cfg.repair)
        e.recognizer, e.translator, e.phrasebook = Rec(result), Tr(loaded), Phrasebook()
        e._lock, e._loading, e._outside = threading.Lock(), set(), set()
        return e

    german = [Word(w, 0.9) for w in "Unglaublich, ich gucke da runter.".split()]
    utt = Utterance(np.zeros(16000, dtype="float32"), 1.0, 1.3)

    e = engine(AsrResult("de", "x", german, False, "de", 0.95), loaded={"en", "de"})
    sub = e.process(utt, "it")
    assert (sub.src_lang, sub.via, sub.translated, sub.detected) == ("de", "mt", True, "de") and "guardo" in sub.text

    e = engine(AsrResult("en", "x", german, True, "de", 0.6), loaded={"en", "de"})   # sotto soglia: forzato a inglese
    sub = e.process(utt, "it")
    assert (sub.src_lang, sub.via, sub.translated) == ("de", "mt", True) and e.translator.calls == ["en", "de"]

    e = engine(AsrResult("de", "x", german, False, "de", 0.95), loaded={"en"})       # modello non ancora in memoria
    sub = e.process(utt, "it")
    assert (sub.src_lang, sub.translated, sub.via) == ("de", False, "")              # niente attese: resta l'originale
    for _ in range(50):
        if e.translator.ready("de", "it"): break
        time.sleep(0.02)
    assert e.process(utt, "it").translated                                           # caricato in sottofondo

    italian = [Word(w, 0.9) for w in "via, via, via, via, via.".split()]
    e = engine(AsrResult("en", "x", italian, True, "en", 0.5), loaded={"en"})        # italiano preso per inglese
    sub = e.process(utt, "it")
    assert (sub.src_lang, sub.via, sub.translated) == ("it", "uguale", False)

    e = engine(AsrResult("en", "x", [Word("Yeah.", 0.9)], False, "en", 0.9), loaded={"en"})   # corta e resa identica
    sub = e.process(utt, "it")
    assert (sub.via, sub.translated, sub.text) == ("uguale", False, "Yeah.")         # non e' una traduzione: non va detta

    from livetrade_cod.glossary import Glossary as G
    e = engine(AsrResult("en", "x", [Word("Bro.", 0.9)], False, "en", 0.9), loaded={"en"})
    e.repairer = Repairer(G(fillers=["bro"]), e.cfg.repair)                          # solo un intercalare
    sub = e.process(utt, "it")
    assert (sub.translated, sub.via, sub.text) == (False, "", "Bro.") and e.translator.calls == []
    e = engine(AsrResult("en", "x", [Word(w, 0.9) for w in "Bro, he went upstairs.".split()], False, "en", 0.9), {"en", "de"})
    e.repairer = Repairer(G(fillers=["bro"]), e.cfg.repair)
    e.translator.translate = lambda text, src, tgt: "È andato di sopra."
    assert e.process(utt, "it").text == "È andato di sopra."                         # con altro attorno si traduce


class FakeEngine:
    def __init__(self):
        self.calls = 0

    def process(self, utt, target):
        self.calls += 1
        return Subtitle(utt.uid, True, "en", "x", "y", True, [], {"asr_ms": 5.0, "mt_ms": 1.0})

    def detect_language(self, audio):
        return "es"


def test_pipeline_reuses_speculative_result_and_reports_language():
    from livetrade_cod.pipeline import Pipeline

    class Got:
        def __init__(self):
            self.subs = []
        def emit(self, sub):
            self.subs.append(sub)

    def run(utts):
        eng, got, langs = FakeEngine(), Got(), []
        p = Pipeline.__new__(Pipeline)
        p.engine, p.sinks, p.timing, p.target = eng, [got], None, "it"
        p.on_language = lambda uid, lang: langs.append((uid, lang))
        p._spec, p.spec_used, p.spec_wasted, p.error = None, 0, 0, None
        import queue, threading
        p._queue, p.done = queue.Queue(), threading.Event()
        worker = threading.Thread(target=p._work)
        worker.start()
        for u in utts:
            p._queue.put(u)
            time.sleep(0.05)          # il tentativo viene lavorato mentre il VAD aspetta ancora
        p._queue.put(None)
        worker.join(5)
        return eng, got, langs, p

    a = np.zeros(1000, dtype="float32")
    eng, got, langs, p = run([Utterance(a, 1.0, 1.2, final=False, uid=1, spec=True), Utterance(a, 1.0, 1.4, uid=1)])
    assert eng.calls == 1 and len(got.subs) == 1 and p.spec_used == 1
    assert abs(got.subs[0].timings["vad_wait_ms"] - 400) < 1e-6

    longer = np.zeros(2000, dtype="float32")
    eng, got, langs, p = run([Utterance(a, 1.0, 1.2, final=False, uid=1, spec=True), Utterance(longer, 2.0, 2.4, uid=1)])
    assert eng.calls == 2 and len(got.subs) == 1 and p.spec_wasted == 1

    eng, got, langs, p = run([Utterance(a, 1.0, 1.2, final=False, uid=7, probe=True), Utterance(a, 1.0, 1.4, uid=7)])
    assert langs == [(7, "es")] and eng.calls == 1


def test_passthrough_lowers_foreign_utterance_until_it_ends():
    from livetrade_cod.speech import PassthroughSource
    from tests.test_speech import FakeOutput

    class Src:
        name = "x"
        def chunks(self):
            return iter(())
        def stop(self):
            pass

    pt = PassthroughSource(Src(), FakeOutput(), 16000, foreign=0.2)
    assert pt.gain() == 1.0
    pt.set_language(3, foreign=False)
    assert pt.gain() == 1.0                     # italiano: passa pieno
    pt.set_language(4, foreign=True)
    assert pt.gain() == 0.2                     # straniero: abbassato
    pt.utterance_ended(4)
    assert pt.gain() == 1.0
    pt.set_language(4, foreign=True)            # risposta arrivata a frase gia' finita: ignorata
    assert pt.gain() == 1.0
    list(pt.chunks())


def test_tts_cache_returns_same_audio_without_resynthesis():
    from livetrade_cod.config import SpeechConfig
    from livetrade_cod.tts import Synthesizer
    import collections

    class K:
        n = 0
        def create(self, text, voice, speed, lang):
            K.n += 1
            return np.ones(10, dtype="float32"), 24000

    s = Synthesizer.__new__(Synthesizer)
    s.cfg, s.kokoro, s._known = SpeechConfig(cache_phrases=2), K(), {"im_nicola"}
    s._cache, s.cache_hits = collections.OrderedDict(), 0
    s.synthesize("Rianimami", "it"); s.synthesize("Rianimami", "it")
    assert K.n == 1 and s.cache_hits == 1
    s.synthesize("Rianimami", "it", speed=1.4)          # altra velocita': altro audio
    s.synthesize("a", "it"); s.synthesize("b", "it")
    assert K.n == 4 and len(s._cache) == 2


def test_registry_and_analysis(tmp_path):
    d = tmp_path / "registro"
    reg = RegistrySink(str(d), {"target": "it", "languages": ["en", "it"]})
    def sub(uid, src, text, via="mt", lang="en", prob=0.9, translated=True):
        return Subtitle(uid, True, lang, src, text, translated, [Word(w, prob) for w in src.split()],
                        {"total_ms": 500.0, "asr_ms": 200.0, "mt_ms": 30.0, "vad_wait_ms": 250.0, "queue_ms": 1.0}, via)
    reg.emit(sub(1, "He's on the bridge", "È sul ponte"))
    reg.emit(sub(2, "he's on the bridge!", "Lui è sul ponte"))
    reg.emit(sub(3, "Res me", "Rianimami", via="frasario"))
    reg.emit(sub(4, "Res me", "Rianimami", via="frasario"))
    reg.emit(sub(5, "blorp zzzt krak", "blorp", prob=0.1))
    reg.emit(Subtitle(6, False, "en", "parziale", "parziale", True))
    mic = reg.for_direction("microfono")
    mic.emit(sub(7, "Sono a terra", "I'm down", via="frasario", lang="it"))
    heard = sub(8, "Unglaublich ich gucke", "Incredibile, guardo", lang="de")
    heard.detected, heard.detected_prob = "de", 0.93
    reg.emit(heard)
    reg.voice(1, "detta", 812.4)
    reg.voice(5, "incerta")
    mic.voice(7, "detta", 640.0)
    reg._f.close()
    lines = [json.loads(l) for l in reg.path.read_text(encoding="utf-8").splitlines()]
    assert "meta" in lines[0] and lines[-1] == {"voce": {"dir": "microfono", "uid": 7, "esito": "detta", "ms": 640}}
    assert lines[-4]["detected"] == ["de", 0.93]
    empty = RegistrySink(str(tmp_path / "nessuna-frase"), {"target": "it"})
    assert not empty.path.exists()                       # sessione senza frasi: nessun file
    (d / "vecchio.jsonl").write_text(json.dumps({"uid": 1, "lang": "es", "source": "Dai spara adesso",
        "text": "Dai spara adesso", "translated": True, "timings": {}, "words": []}) + "\n{rotto\n", encoding="utf-8")

    rows, files = load_records(str(d))
    assert files == 2 and len(rows) == 8 and rows[0]["target"] == "it" and rows[-1]["via"] == "mt"
    assert {r["dir"] for r in rows} == {"ascolto", "microfono"}

    report, cand = analyze(str(d), _book())
    assert "Frasi: 8" in report and "frasario 3" in report
    assert "Esiti: detta 2, incerta 1" in report and "mediana 726 ms" in report
    assert "| 2 | en→it | He's on the bridge |" in report and "| 2 | en→it | Res me | Rianimami (2) | sì |" in report
    unstable = report.split("Stessa frase, traduzioni diverse")[1].split("##")[0]
    assert "È sul ponte" in unstable and "Lui è sul ponte" in unstable and "Rianimami" not in unstable
    assert "Dai spara adesso" in report.split("Lingua probabilmente sbagliata")[1]
    assert "blorp zzzt krak" in report.split("Frasi capite male")[1]
    assert 'en = ["he s on the bridge"]' in cand and "DA VERIFICARE" in cand and "res me" not in cand

    out = tmp_path / "contributo.jsonl"
    assert export(str(d), str(out)) == 7
    lines = [json.loads(l) for l in out.read_text(encoding="utf-8").splitlines()]
    assert all("timings" not in l and "t" not in l and "uid" not in l for l in lines)
    assert lines[1]["count"] == 2 and lines[1]["source"] == "Res me"
    assert analyze(str(tmp_path / "vuoto"), _book())[1] == ""


def test_parakeet_words_and_language_choice():
    import pytest
    from livetrade_cod.asr_parakeet import ParakeetRecognizer, TextLanguage, words_from_tokens

    words = words_from_tokens([" En", "emy", " U", "A", "V", " down", "."], [-0.2, 0.0, -1.0, -1.0, -1.0, 0.0, 0.0])
    assert [w.text for w in words] == ["Enemy", "UAV", "down."]
    assert words[0].prob > 0.85 and abs(words[1].prob - 0.3679) < 1e-3 and words[2].prob == 1.0
    assert [w.text for w in words_from_tokens([" ok"], None)] == ["ok"]

    r = ParakeetRecognizer.__new__(ParakeetRecognizer)
    r.cfg, r.prefer, r._languages, r._lid, r._recent = AsrConfig(target_bias=2.0), "it", ["es", "it"], None, {}
    assert r.choose_language({"es": 0.55, "it": 0.40}) == "it"
    assert r.choose_language({"es": 0.90, "it": 0.05}) == "es"
    assert r.choose_language({}) == "it"

    pytest.importorskip("lingua")
    lid = TextLanguage(["it", "es", "en", "xx"])
    assert max(lid.probs("me mataron, estoy en el gulag").items(), key=lambda kv: kv[1])[0] == "es"
    r.languages = ["es", "it", "en"]
    assert r._language_of("Sono a terra, rianimatemi dietro la macchina") == "it"
    assert r._language_of("they are pushing from the stadium") == "en"
    r.languages = ["it"]
    assert r._language_of("whatever") == "it" and r._lid is None


def test_rank_voice_lines_prefers_virtual_cable_and_skips_default():
    from livetrade_cod.audio import rank_voice_lines

    names = ["Cuffie (USB)", "MAG271 (NVIDIA High Definition Audio)", "Audio digitale (S/PDIF) (HD Audio)",
             "CABLE Input (VB-Audio Virtual Cable)", "Altoparlanti (Realtek)"]
    ranked = [n for n, _ in rank_voice_lines(names, "Cuffie (USB)")]
    assert ranked == ["CABLE Input (VB-Audio Virtual Cable)", "Audio digitale (S/PDIF) (HD Audio)",
                      "Altoparlanti (Realtek)", "MAG271 (NVIDIA High Definition Audio)"]
    assert rank_voice_lines(["Cuffie (USB)"], "Cuffie (USB)") == []


def test_gui_builds_command_line_from_choices(tmp_path):
    import pytest
    pytest.importorskip("PySide6")
    from livetrade_cod.gui import DEFAULTS, LANG_CODES, build_args, load_settings, save_settings

    it = dict(DEFAULTS, target="it")
    args = build_args(dict(it, capture="S/PDIF", languages=["en", "it", "en", "es"]))
    assert args[:4] == ["-m", "livetrade_cod", "run", "--stop-on-stdin"]
    assert args[args.index("--languages") + 1] == "en,es,it"       # la propria lingua c'e' sempre, una volta sola
    assert args[args.index("--device") + 1] == "S/PDIF"
    assert "--speak" in args and "--passthrough" in args and "--mic" not in args and "--no-overlay" not in args
    assert build_args(dict(it, languages=[]))[5] == "it"

    s = dict(it, mode="generale", capture="S/PDIF", overlay=False, speak=False, mic_on=True, mic_target="en", asr="parakeet")
    args = build_args(s, "config.toml")
    assert "--device" not in args and "--passthrough" not in args and "--speak" not in args and "--no-overlay" in args
    assert args[args.index("--mic") + 1] == "predefinito" and args[args.index("--asr") + 1] == "parakeet"
    assert args[args.index("--mic-language") + 1] == "it" and args[args.index("--config") + 1] == "config.toml"

    en = build_args(dict(DEFAULTS, mic_on=True))                    # predefinito: inglese, voce verso i compagni "auto"
    assert en[en.index("--target") + 1] == "en" and en[en.index("--languages") + 1] == "es,it,fr,de,en"
    assert en[en.index("--mic-language") + 1] == "en" and en[en.index("--mic-target") + 1] == "auto" and "--speak" in en
    assert all("--speak" in build_args(dict(DEFAULTS, target=c)) for c in LANG_CODES)   # ogni lingua ha una voce
    assert "--mic" not in build_args(dict(it, mic_on=True, mic_target="it"))   # stessa lingua: niente da tradurre

    p = tmp_path / "s.json"
    save_settings(dict(DEFAULTS, share=True, target="es"), str(p))
    assert load_settings(str(p))["target"] == "es" and load_settings(str(tmp_path / "manca.json")) == DEFAULTS


def _ui_strings():
    """Tutte le scritte che l'interfaccia passa a t(): quelle letterali nel codice piu' quelle passate per variabile."""
    import ast
    from pathlib import Path
    from livetrade_cod import gui, i18n

    found = {gui.SHARE_TEXT, gui.LANG_NOTE, i18n.STREAM_WARNING, "FERMO", "IN ASCOLTO", "CARICO I MODELLI", "CHIUSURA IN CORSO",
             "Analizza tutto", "Apri la cartella", "Elimina la sessione", "Ora", "Lingua", "Detto", "Tradotto", "Come",
             "Sicurezza", "cavo virtuale: fatto apposta", "uscita digitale: va bene se non c'è niente collegato",
             "uscita di uno schermo: va bene solo se lo schermo non ha casse accese",
             "altra uscita: va bene solo se non ci ascolti niente"}
    for node in ast.walk(ast.parse(Path(gui.__file__).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "t" and node.args \
                and isinstance(node.args[0], ast.Constant):
            found.add(node.args[0].value)
    return found


def test_interface_is_fully_translated_in_every_language():
    import re
    import pytest
    pytest.importorskip("PySide6")
    from livetrade_cod import i18n
    from livetrade_cod.audio import rank_voice_lines
    from livetrade_cod.gui import LANG_CODES

    strings = _ui_strings()
    assert len(strings) > 80
    assert {why for _, why in rank_voice_lines(["CABLE Input", "S/PDIF", "HDMI", "Casse", "Cuffie"], "Cuffie")} <= strings
    holes = lambda text: sorted(re.findall(r"\{(\w+)\}", text))
    try:
        for code in i18n.available():
            i18n.set_language(code)
            assert i18n.language() == code
            i18n.missing.clear()
            for text in strings:
                out = i18n.t(text)
                assert holes(out) == holes(text), (code, text[:40])       # stessi segnaposto dell'originale
                assert out.strip(), (code, text[:40])
            assert not i18n.missing, (code, sorted(i18n.missing)[:3])
            assert all(i18n.lang_name(c) != c.upper() for c in LANG_CODES), code
        i18n.set_language("it")
        assert i18n.t("AVVIA") == "AVVIA" and i18n.lang_name("en") == "Inglese"
        i18n.set_language("en")
        assert i18n.t("AVVIA") == "START" and i18n.lang_name("it") == "Italian"
        assert i18n.t("Condivisione: {n} frasi inviate.", n=3) == "Sharing: 3 phrases sent."
        i18n.set_language("xx")                                             # lingua senza traduzione: inglese
        assert i18n.language() == "en"
    finally:
        i18n.set_language("it")


def test_share_payload_is_text_only_and_needs_https(tmp_path):
    import pytest
    from livetrade_cod.share import build_payload, send

    f = tmp_path / "s.jsonl"
    f.write_text("\n".join(json.dumps(x) for x in [
        {"meta": {"target": "it", "languages": ["en", "it"], "started": "2026-12-01T10:00:00"}},
        {"t": "10:00:01", "dir": "ascolto", "uid": 1, "lang": "en", "source": "Res me", "text": "Rianimami",
         "translated": True, "via": "frasario", "timings": {"total_ms": 400}, "words": [["Res", 0.8, "ok"], ["me", 0.6, "ok"]]},
        {"t": "10:00:09", "dir": "ascolto", "uid": 2, "lang": "en", "source": "Res me", "text": "Rianimami",
         "translated": True, "via": "frasario", "timings": {}, "words": []},
    ]), encoding="utf-8")
    payload = build_payload(str(f))
    assert payload["target"] == "it" and payload["phrases"] == [
        {"dir": "ascolto", "lang": "en", "source": "Res me", "text": "Rianimami", "via": "frasario", "count": 2, "conf": 0.85}]
    assert "10:00" not in json.dumps(payload) and "timings" not in json.dumps(payload)
    with pytest.raises(ValueError):
        send(str(f), "http://esempio.invalid/raccolta")


def test_analysis_reads_downloaded_contributions(tmp_path):
    d = tmp_path / "contributi"
    d.mkdir()
    (d / "2026-12-01-a.json").write_text(json.dumps({"formato": "contributo-1", "target": "it", "day": "2026-12-01",
        "phrases": [{"dir": "ascolto", "lang": "en", "source": "He is on the bridge", "text": "È sul ponte", "via": "mt",
                     "count": 3, "conf": 0.9},
                    {"dir": "ascolto", "lang": "en", "source": "zzk brr", "text": "zzk", "via": "mt", "count": 1, "conf": 0.2}]}),
        encoding="utf-8")
    (d / "altro.json").write_text('{"non": "un contributo"}', encoding="utf-8")
    rows, files = load_records(str(d))
    assert files == 2 and len(rows) == 4 and rows[0]["target"] == "it" and rows[0]["translated"]
    report, cand = analyze(str(d), _book())
    assert "| 3 | en→it | He is on the bridge | È sul ponte (3) | no |" in report
    assert "zzk brr" in report.split("Frasi capite male")[1] and 'en = ["he is on the bridge"]' in cand


def test_update_versions_data_and_archive(tmp_path):
    import io, zipfile
    from livetrade_cod import update

    assert update.is_newer("0.5.0", "0.4.0") and update.is_newer("0.10.0", "0.9.9") and update.is_newer("1.0.0", "0.99.0")
    assert not update.is_newer("0.4.0", "0.4.0") and not update.is_newer("0.3.9", "0.4.0")
    assert update.check(lambda url: b"non json") is None
    assert update.check(lambda url: b'{"version": "9.0.0", "data_version": "d2"}')["version"] == "9.0.0"

    good = b'[[frase]]\nit = ["ciao"]\nen = ["hello"]\n'
    calls = []
    def get(url, timeout=0):
        calls.append(url)
        return good
    (tmp_path / "frasari").mkdir()
    (tmp_path / "frasari" / "warzone.toml").write_bytes(b"vecchio = 1\n")
    assert update.update_data({"data_version": "d2"}, str(tmp_path), get) == update.DATA_FILES
    assert (tmp_path / "glossaries" / "warzone.toml").read_bytes() == good
    assert update.update_data({"data_version": "d2"}, str(tmp_path), get) == [] and len(calls) == 2   # gia' aggiornato
    import pytest
    with pytest.raises(Exception):                       # un file rotto non sostituisce quello buono
        update.update_data({"data_version": "d3"}, str(tmp_path), lambda url: b"[[frase\n")
    assert (tmp_path / "frasari" / "warzone.toml").read_bytes() == good

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in [("livetrade_cod/x.py", "nuovo"), ("config.toml", "del progetto"), ("registro/a.jsonl", "x"),
                           ("impostazioni.json", "{}"), ("frasari/personale.toml", "x"), ("../fuori.txt", "x"), ("README.md", "r")]:
            z.writestr("Repo-main/" + name, text)
    (tmp_path / "config.toml").write_text("mio", encoding="utf-8")
    assert update.extract(buf.getvalue(), str(tmp_path)) == 2
    assert (tmp_path / "livetrade_cod" / "x.py").read_text() == "nuovo" and (tmp_path / "config.toml").read_text() == "mio"
    assert not (tmp_path / "registro").exists() and not (tmp_path.parent / "fuori.txt").exists()

    (tmp_path / ".git").mkdir()
    class Done:
        returncode, stdout, stderr = 0, "", ""
    ran = []
    assert "git pull" in update.update_program(str(tmp_path), run=lambda args, **kw: ran.append(args) or Done())
    assert ran[0][:1] == ["git"] and "pull" in ran[0]


def test_update_result_is_told_in_the_interface_language(tmp_path):
    """La riga «cosa e' stato fatto» finisce dentro «Aggiornamento completato (...)»: stessa lingua del resto."""
    import io, zipfile
    import pytest
    from livetrade_cod import i18n, update

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Repo-main/livetrade_cod/x.py", "nuovo")
        z.writestr("Repo-main/README.md", "r")
    class Done:
        returncode, stdout, stderr = 0, "", ""
    class Failed:
        returncode, stdout, stderr = 1, "", "rete assente"
    quiet = lambda args, **kw: Done()
    try:
        for code, said in [("it", "2 file aggiornati"), ("en", "2 files updated"), ("de", "2 Dateien aktualisiert"),
                           ("ru", "обновлено файлов: 2")]:
            i18n.set_language(code)
            assert update.update_program(str(tmp_path), get=lambda url, timeout=0: buf.getvalue(), run=quiet) == said
        (tmp_path / "requirements.txt").write_text("x\n", encoding="utf-8")      # pip che fallisce: lo si dice, tradotto
        i18n.set_language("en")
        told = update.update_program(str(tmp_path), get=lambda url, timeout=0: buf.getvalue(), run=lambda args, **kw: Failed())
        assert told.startswith("2 files updated; WARNING") and "install.bat" in told
        (tmp_path / ".git").mkdir()
        with pytest.raises(RuntimeError, match="git pull failed: rete assente"):
            update.update_program(str(tmp_path), run=lambda args, **kw: Failed())
    finally:
        i18n.set_language("it")


def test_open_window_checks_again_for_updates_every_few_hours(monkeypatch, tmp_path):
    """Chi lascia il programma aperto per giorni riceve l'avviso lo stesso; mai a traduzione o aggiornamento in corso."""
    pytest = __import__("pytest")
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.chdir(tmp_path)
    from PySide6 import QtWidgets
    from livetrade_cod import gui, update

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    devices = {"default": "Cuffie", "outputs": ["Cuffie"], "mics": [], "lines": []}
    w = gui.MainWindow(dict(gui.DEFAULTS, first_run_done=True), devices)
    try:
        assert w._recheck.isActive() and w._recheck.interval() == gui.UPDATE_TICK_MIN * 60_000
        calls = []
        w.check_updates = lambda startup=True: calls.append(startup)
        hour, now = 3600, 1_000_000.0
        w._checked_at = now - (gui.UPDATE_EVERY_H - 1) * hour
        w._check_if_due(now)
        assert calls == []                                    # controllato da poco: niente
        w._checked_at = now - gui.UPDATE_EVERY_H * hour
        w.proc = object()
        w._check_if_due(now)
        assert calls == []                                    # ore passate, ma si sta traducendo: dopo
        w.proc = None
        w.banner_button.setEnabled(False)
        w._check_if_due(now)
        assert calls == []                                    # sta scaricando un aggiornamento: non si tocca la striscia
        w.banner_button.setEnabled(True)
        w._check_if_due(now)
        assert calls == [False]                               # controllo ripetuto, non quello d'apertura
        del w.check_updates                                   # torna la vera

        # Senza rete l'ora dell'ultimo controllo resta ferma (si riprova al giro dopo); con la rete avanza.
        class Now:                                            # il controllo gira subito, qui, invece che in un thread
            def __init__(self, target, daemon=None):
                self.target = target
            def start(self):
                self.target()
        monkeypatch.setattr(gui, "threading", type("T", (), {"Thread": Now}))
        monkeypatch.setattr(update, "update_data", lambda info, root=".", get=None: [])
        w.tray = None
        def run_check(answer):
            monkeypatch.setattr(update, "check", lambda get=None: answer)
            w._checked_at = 0.0
            w.check_updates(startup=False)
        run_check(None)
        assert w._checked_at == 0.0 and w._update is None
        run_check({"version": "0.0.1"})                       # versione piu' vecchia: controllo riuscito, nessun avviso
        assert w._checked_at > 0 and w._update is None and not w.banner.isVisibleTo(w)
        run_check({"version": "99.0.0", "notes": "prova"})
        assert w._update == ("99.0.0", "prova") and w.banner.isVisibleTo(w)
    finally:
        w._watch.stop()
        w._recheck.stop()


def test_update_removes_files_no_longer_shipped_and_cable_package(tmp_path):
    import io, zipfile
    from livetrade_cod import cable
    from livetrade_cod.update import remove_obsolete

    (tmp_path / "prova-voce-1-file.bat").write_text("x")
    (tmp_path / "livetrade-cod.bat").write_text("x")
    (tmp_path / "config.toml").write_text("x")
    assert remove_obsolete(str(tmp_path)) == 2 and [p.name for p in tmp_path.iterdir()] == ["config.toml"]

    assert cable.has_cable(["Cuffie", "CABLE Input (VB-Audio Virtual Cable)"]) and not cable.has_cable(["Cuffie", "S/PDIF"])
    page = b'<a href="https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip">x</a>'            b'<a href="https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip">y</a>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(cable.SETUP, b"exe")
        z.writestr("../fuori.txt", b"no")
    asked = []
    def get(url, timeout=8.0):
        asked.append(url)
        return page if url == cable.PAGE else buf.getvalue()
    setup = cable.download(str(tmp_path / "cavo"), get)
    assert asked[-1].endswith("Pack46.zip") and setup.read_bytes() == b"exe"      # il pacchetto piu' recente
    assert not (tmp_path / "fuori.txt").exists()                                  # niente fuori dalla cartella


def test_personal_phrasebook_wins(tmp_path):
    (tmp_path / "warzone.toml").write_text('[[frase]]\nit = ["rianimami"]\nen = ["res me"]\n', encoding="utf-8")
    (tmp_path / "personale.toml").write_text('[[frase]]\nit = ["tirami su, fra"]\nen = ["res me"]\n\n'
                                             '[[frase]]\nit = ["al ponte"]\nen = ["bridge"]\n', encoding="utf-8")
    pb = Phrasebook.load(str(tmp_path / "warzone.toml"))
    assert len(pb) == 3 and pb.lookup("res me", "en", "it") == "Tirami su, fra" and pb.lookup("bridge", "en", "it") == "Al ponte"


def _engine_strings():
    """Le scritte che il motore passa a tr(): lette dal codice."""
    import ast
    from pathlib import Path
    import livetrade_cod

    from livetrade_cod.sinks import OWN_WHY

    found = {"ascolto", "microfono", *OWN_WHY.values()}   # etichette passate per variabile
    for name in ("cli", "sinks", "timing", "speech", "audio", "vad", "tts", "pipeline", "overlay", "update"):
        tree = ast.parse((Path(livetrade_cod.__file__).parent / f"{name}.py").read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args \
                    and isinstance(node.args[0], ast.Constant):
                found.add(node.args[0].value)
    return found


def test_engine_messages_are_translated_in_every_language():
    import re
    from livetrade_cod import i18n
    from livetrade_cod.timing import TimingLog

    strings = _engine_strings()
    assert len(strings) >= 40
    holes = lambda text: sorted(re.findall(r"\{(\w+)\}", text))
    for code in i18n.available():
        i18n.set_language(code)
        i18n.missing.clear()
        for text in strings:
            assert holes(i18n.t(text)) == holes(text), (code, text[:40])
        assert not i18n.missing, (code, sorted(i18n.missing)[:3])
    log = TimingLog(None)
    log.add(1, "en", "x", {"total_ms": 400.0, "asr_ms": 100.0})
    i18n.set_language("it")
    assert log.summary().startswith("Frasi: 1") and "mediana" in log.summary()
    i18n.set_language("en")
    assert log.summary().startswith("Phrases: 1") and "median" in log.summary()
    i18n.set_language("ru")
    assert log.summary().startswith("Фраз: 1")


def test_speech_sink_speaks_in_the_subtitle_language_and_pipeline_follows_target():
    from livetrade_cod.config import SpeechConfig
    from livetrade_cod.pipeline import Pipeline
    from livetrade_cod.speech import SpeechSink
    from tests.test_speech import FakeOutput, FakeSynth

    synth = FakeSynth(langs=("en", "es"))
    sink = SpeechSink(synth, FakeOutput(), SpeechConfig(), "en")
    sink.emit(Subtitle(1, True, "it", "sono a terra", "I'm down", True, [], {"total_ms": 300.0}))
    sink.emit(Subtitle(2, True, "it", "sono a terra", "Estoy tumbado", True, [], {"total_ms": 300.0}, tgt_lang="es"))
    sink.close(5)
    assert synth.calls == [("I'm down", "en"), ("Estoy tumbado", "es")]

    class Eng:
        def __init__(self):
            self.targets = []
        def process(self, utt, target):
            self.targets.append(target)
            return None

    import queue, threading
    heard = {"lang": "en"}
    p = Pipeline.__new__(Pipeline)
    p.engine, p.sinks, p.timing, p.target = Eng(), [], None, (lambda: heard["lang"])
    p.on_language, p._spec, p.spec_used, p.spec_wasted, p.error = None, None, 0, 0, None
    p._queue, p.done = queue.Queue(), threading.Event()
    a = np.zeros(100, dtype="float32")
    worker = threading.Thread(target=p._work)
    worker.start()
    p._queue.put(Utterance(a, 1.0, 1.2, uid=1)); time.sleep(0.05)
    heard["lang"] = "es"
    p._queue.put(Utterance(a, 2.0, 2.2, uid=2)); p._queue.put(None)
    worker.join(5)
    assert p.engine.targets == ["en", "es"]


# ---- 0.8.0: frasario in anticipo, voci preparate, modo a flusso ------------------------------------

def test_segmenter_cuts_a_phrase_already_emitted():
    """Frase emessa in anticipo: se segue solo silenzio la frase finisce li' (nessun finale doppio); se
    qualcuno riprende a parlare, il resto e' una frase nuova che non contiene quella gia' emessa."""
    from livetrade_cod.config import VadConfig
    from livetrade_cod.vad import FRAME, Segmenter
    from tests.test_core import ScriptedVad

    def run(pattern, cut_at):
        seg, out = Segmenter(VadConfig(end_silence_ms=320, min_speech_ms=96, speculative_ms=160), frame_vad=ScriptedVad()), []
        for i, ch in enumerate(pattern):
            if i == cut_at:
                spec = [u for u in out if u.spec][-1]
                seg.commit(spec.uid, len(spec.audio))
            out += list(seg.feed(np.full(FRAME, 0.1 if ch == "s" else 0.0, dtype="float32"), i * 0.032))
        return out

    out = run("ssssss" + "." * 14, cut_at=12)
    assert [(u.spec, u.committed, u.final) for u in out] == [(True, False, False), (False, True, True)]

    out = run("ssssss" + "......" + "ssssssss" + "." * 14, cut_at=14)   # ripresa prima che arrivi il taglio
    spec, mark, spec2, final = out
    assert mark.committed and mark.uid == spec.uid and final.uid == spec.uid + 1 and not final.committed
    assert len(final.audio) == 14 * FRAME         # 3 di silenzio + 8 di ripresa + 3 di coda: senza la prima frase (9)

    out = run("ssssss" + "." * 14, cut_at=99)      # nessun taglio: tutto come prima
    assert [(u.spec, u.final, u.committed) for u in out] == [(True, False, False), (False, True, False)]


def test_pipeline_emits_phrasebook_hit_before_the_silence_ends():
    from livetrade_cod.pipeline import Pipeline
    import queue, threading

    class Eng:
        def __init__(self, via): self.via, self.calls = via, 0
        def process(self, utt, target):
            self.calls += 1
            return Subtitle(utt.uid, True, "en", "res me", "Rianimami", True, [], {"total_ms": 200.0}, self.via)

    class Seg:
        def __init__(self): self.cuts = []
        def commit(self, uid, samples): self.cuts.append((uid, samples))

    def run(via, utts, early=True):
        got = []
        p = Pipeline.__new__(Pipeline)
        p.engine, p.sinks, p.timing, p.target, p.on_language = Eng(via), [type("S", (), {"emit": lambda self, s: got.append(s)})()], None, "it", None
        p._spec, p.spec_used, p.spec_wasted, p.error = None, 0, 0, None
        p.early_phrasebook, p.segmenter = early, Seg()
        p._queue, p.done = queue.Queue(), threading.Event()
        worker = threading.Thread(target=p._work)
        worker.start()
        for u in utts:
            p._queue.put(u)
            time.sleep(0.05)
        p._queue.put(None)
        worker.join(5)
        return p, got

    a, longer = np.zeros(1000, dtype="float32"), np.zeros(3000, dtype="float32")
    spec = Utterance(a, 1.0, 1.2, final=False, uid=1, spec=True)
    p, got = run("frasario", [spec])
    assert len(got) == 1 and got[0].final and p.segmenter.cuts == [(1, 1000)] and p.early_used == 1   # prima del finale
    p, got = run("frasario", [spec, Utterance(a, 1.0, 1.4, uid=1)])                                    # finale uguale: niente doppione
    assert len(got) == 1 and p.engine.calls == 1
    p, got = run("frasario", [spec, Utterance(np.zeros(0, dtype="float32"), 1.0, 1.3, uid=1, committed=True),
                              Utterance(longer, 2.0, 2.4, uid=2)])                                     # taglio fatto, poi frase nuova
    assert len(got) == 2 and p.engine.calls == 2 and p._early is None
    p, got = run("mt", [spec, Utterance(a, 1.0, 1.4, uid=1)])                                          # non del frasario: aspetta
    assert len(got) == 1 and p.segmenter.cuts == [] and p.early_used == 0
    p, got = run("frasario", [spec, Utterance(a, 1.0, 1.4, uid=1)], early=False)                       # spento da configurazione
    assert len(got) == 1 and p.segmenter.cuts == []


def test_streamer_commits_only_stable_closed_clauses():
    from livetrade_cod.config import StreamConfig
    from livetrade_cod.stream import Streamer, align

    s = Streamer(StreamConfig(min_words=3, max_words=6))
    f = lambda text, lang="en": s.feed(1, text.split(), lang)
    assert f("They are pushing.") is None                                   # prima trascrizione: niente di stabile
    assert f("They are pushing from the left,") is None                     # concordano solo due parole e il punto no
    assert f("They are pushing from the left, I need") is None              # la virgola e' vista una volta sola
    assert f("They are pushing from the left, I need help") == "They are pushing from the left,".split()
    assert f("They are pushing from the left, I need help now.") is None    # coda senza clausola chiusa
    assert s.n == 6 and s.src == ["They are pushing from the left,"]
    assert s.feed(2, "one two".split(), "en") is None and s.n == 0 and s.src == []   # frase nuova: si riparte

    s = Streamer(StreamConfig(min_words=3, max_words=6))                     # senza punteggiatura: esce a max_words
    s.feed(1, "uno due tre quattro cinque sei sette otto".split(), "it")
    assert s.feed(1, "uno due tre quattro cinque sei sette otto nove".split(), "it") == "uno due tre quattro cinque sei sette".split()
    s = Streamer(StreamConfig())                                             # lingua diversa tra due trascrizioni: niente
    s.feed(1, "vamos por la izquierda, ya".split(), "es")
    assert s.feed(1, "vamos por la izquierda, ya voy".split(), "it") is None

    assert align("they're pushing from the left, I need".split(), "they are pushing from the left", 6) == 5


def test_streamer_translates_chunks_and_leaves_the_tail_to_the_final():
    from livetrade_cod.config import StreamConfig
    from livetrade_cod.asr import AsrResult
    from livetrade_cod.stream import Streamer
    from livetrade_cod.speech import SpeechSink
    from livetrade_cod.config import SpeechConfig
    from tests.test_speech import FakeOutput, FakeSynth

    class Eng:
        def __init__(self): self.texts, self.mt = [], []
        def transcribe_partial(self, audio): return AsrResult("en", self.texts.pop(0), [], False)
        def translate_text(self, text, language, target):
            self.mt.append(text)
            return f"tr {text}", True, "mt"

    eng, s, a = Eng(), Streamer(StreamConfig()), np.zeros(16000, dtype="float32")
    eng.texts = ["They are pushing from the left, I", "They are pushing from the left, I need"]
    part = lambda: s.partial(Utterance(a, time.perf_counter(), time.perf_counter(), final=False, uid=4), eng, "it")
    assert part() is None
    chunk = part()
    assert (chunk.final, chunk.part, chunk.chunk, chunk.translated) == (False, 1, "tr They are pushing from the left,", True)
    assert chunk.text.endswith("…") and s.chunks == 1

    final = Subtitle(4, True, "en", "They are pushing from the left, I need help now.", "Spingono da sinistra, mi serve aiuto ora.",
                     True, [], {"mt_ms": 10.0, "total_ms": 300.0}, "mt")
    s.finish(final, eng, "it")
    assert (final.part, final.chunk) == (2, "tr I need help now.") and final.text.startswith("Spingono")   # sottotitolo intero
    other = Subtitle(5, True, "en", "Another phrase.", "Un'altra frase.", True, [], {}, "mt")
    s.finish(other, eng, "it")
    assert other.part == 0 and other.chunk == ""          # frase senza pezzi: resta com'era

    synth, out = FakeSynth(), FakeOutput()
    sink = SpeechSink(synth, out, SpeechConfig(), "it")
    for sub in (chunk, final, other):
        sink.emit(sub)
    sink.close(5)
    said = " ".join(t for t, _ in synth.calls)
    assert "tr They are pushing from the left," in said and "tr I need help now." in said and "Un'altra frase." in said
    assert "Spingono" not in said                         # la frase intera non viene ridetta


def test_phrasebook_voices_are_prepared_once_and_kept_on_disk(tmp_path):
    from livetrade_cod.config import SpeechConfig
    from livetrade_cod.tts import Synthesizer
    import collections, threading

    class K:
        n = 0
        def create(self, text, voice, speed, lang):
            K.n += 1
            return np.full(100, 0.5, dtype="float32"), 24000

    def synth():
        s = Synthesizer.__new__(Synthesizer)
        s.cfg, s.kokoro, s._known = SpeechConfig(cache_dir=str(tmp_path), cache_phrases=2), K(), {"im_nicola"}
        s._cache, s._pinned, s.cache_hits, s._stop = collections.OrderedDict(), {}, 0, threading.Event()
        return s

    pb = Phrasebook([{"en": ["res me"], "it": ["rianimami", "tirami su"]}, {"en": ["push"], "it": ["spingi"]}, {"en": ["x"]}])
    assert pb.renders("it") == ["Rianimami", "Spingi"]
    s = synth()
    assert s.prewarm(pb.renders("it"), "it") == 2 and K.n == 2 and s.prewarm_new == 2
    s.synthesize("Rianimami", "it")
    assert K.n == 2 and s.cache_hits == 1                 # gia' pronta: nessuna sintesi
    for i in range(5):
        s.synthesize(f"altra {i}", "it")
    s.synthesize("Spingi", "it")
    assert K.n == 7                                       # le frasi del frasario non escono dalla memoria
    s2 = synth()                                          # sessione dopo: si legge dal disco
    assert s2.prewarm(pb.renders("it") + ["Nuova"], "it") == 3 and K.n == 8 and s2.prewarm_new == 1
    assert abs(float(s2.synthesize("Spingi", "it")[0]) - 0.5) < 1e-3
    assert s.prewarm(["x"], "de") == 0                    # lingua senza voce


# ---- 0.9.0: supporto (gioco, manuale, domande frequenti) --------------------------------------------

def test_help_texts_exist_in_every_interface_language_with_the_same_shape():
    import re
    from livetrade_cod import helptext
    from livetrade_cod.gui import LANG_CODES

    # arabo: si traduce e si parla, ma interfaccia e manuale per ora escono in inglese
    codes = [c for c in LANG_CODES if c != "ar"]
    assert set(helptext.available()) == set(codes)
    ref = json.loads((helptext.HELP_DIR / "it.json").read_text(encoding="utf-8"))
    holes = lambda text: sorted(re.findall(r"\{(\w+)\}", text))
    for code in codes:
        own = json.loads((helptext.HELP_DIR / f"{code}.json").read_text(encoding="utf-8"))
        assert set(own) == set(ref), code                       # niente che ripieghi sull'inglese senza volerlo
        for key, value in ref.items():
            if isinstance(value, str):
                assert own[key].strip() and holes(own[key]) == holes(value), (code, key)
            else:
                assert len(own[key]) == len(value), (code, key)
                for (a, b), (ra, rb) in zip(own[key], value):
                    assert a.strip() and b.strip() and holes(a + b) == holes(ra + rb), (code, key, a)
        h = helptext.load(code)
        page = helptext.support_html(h, {"mode": "dedicata", "capture": "S/PDIF <x>", "mic_on": True})
        assert "{" not in page and "S/PDIF &lt;x&gt;" in page and helptext.CABLE_OUT in page


def test_game_instructions_follow_the_chosen_line_and_microphone():
    from livetrade_cod import helptext

    h = helptext.load("it")
    steps = helptext.game_steps(h, {"mode": "dedicata", "capture": "CABLE Input", "mic_on": True})
    assert len(steps) == 5 and "«CABLE Input»" in steps[1] and helptext.CABLE_OUT in steps[2] and "Microfono aperto" in steps[3]
    steps = helptext.game_steps(h, {"mode": "generale", "capture": "CABLE Input", "mic_on": False})
    assert len(steps) == 3 and "Non cambiare niente" in steps[1] and "microfono normale" in steps[2]


def test_installed_version_shown_by_windows_is_only_touched_for_this_copy(tmp_path):
    from livetrade_cod import update

    (tmp_path / "version.json").write_text('{"version": "9.9.9"}', encoding="utf-8")
    assert update.register_version(str(tmp_path)) is False      # nessuna installazione registrata per questa cartella


# ---- 0.10.0: donazioni --------------------------------------------------------------------------------

def test_donation_link_carries_recipient_amount_and_currency():
    from urllib.parse import parse_qs, urlparse
    from livetrade_cod import helptext

    url = urlparse(helptext.donate_url(5))
    q = parse_qs(url.query)
    assert url.netloc == "www.paypal.com" and url.path == "/cgi-bin/webscr"
    assert q["cmd"] == ["_xclick"]            # pagamento semplice: la pagina /donate/ rifiuta i conti non abilitati
    assert q["business"] == [helptext.DONATE_EMAIL] and q["amount"] == ["5.00"] and q["currency_code"] == ["EUR"]
    assert parse_qs(urlparse(helptext.donate_url(0.2)).query)["amount"] == ["1.00"]      # mai sotto 1 euro
    assert parse_qs(urlparse(helptext.donate_url(12.5)).query)["amount"] == ["12.50"]


# ---- 0.10.4: dai registri delle partite ---------------------------------------------------------------

def test_parakeet_short_ambiguous_phrase_follows_the_language_heard_so_far():
    from livetrade_cod.asr_parakeet import ParakeetRecognizer

    r = ParakeetRecognizer.__new__(ParakeetRecognizer)
    r.cfg, r.prefer, r._languages, r._lid, r._recent = AsrConfig(target_bias=2.0), "it", ["en", "es", "it"], None, {}
    come_on = {"it": 0.30, "en": 0.28, "es": 0.22}          # valori veri di «Come on.»
    assert r.choose_language(dict(come_on), learn=True) == "it"            # nessuno ha ancora parlato: vince la tua lingua
    for _ in range(3):
        assert r.choose_language({"en": 0.80, "it": 0.05, "es": 0.05}, learn=True) == "en"
    assert r.choose_language(dict(come_on), learn=True) == "en"            # compagni inglesi: e' inglese
    assert r.choose_language({"it": 0.57, "es": 0.31, "en": 0.06}) == "it"   # «Dio bastardo» resta italiano
    assert r.choose_language({"it": 0.88, "en": 0.04}) == "it"             # testo chiaro: la storia non conta
    before = dict(r._recent)
    r.choose_language({"it": 0.9, "en": 0.05})                             # un sondaggio a frase in corso non insegna
    assert r._recent == before
    r.cfg = AsrConfig(target_bias=2.0, recent_weight=0.0)
    assert r.choose_language(dict(come_on)) == "it"                        # spento: come prima


def test_phrases_made_only_of_interjections_are_dropped():
    from livetrade_cod.pipeline import only_interjections

    for text in ("Uh", "Uh.", "oh oh oh oh", "mmmm", "Ehm, uhm", "Hmm."):
        assert only_interjections(text), text
    for text in ("Oh no.", "Oh, man.", "Uh, he is up", "No.", "Ha ragione", "He", "", "..."):
        assert not only_interjections(text), text


def test_defaults_tuned_on_the_session_logs():
    from livetrade_cod.gui import DEFAULTS

    from livetrade_cod.config import Config

    cfg = Config()
    assert cfg.speech.short_min_confidence == 0.6 and cfg.speech.min_confidence == 0.5
    assert DEFAULTS["silence_ms"] == 400 and cfg.vad.speculative_ms < DEFAULTS["silence_ms"]


def test_second_launch_shows_the_first_window_instead_of_opening_another(monkeypatch):
    import os
    import uuid

    pytest = __import__("pytest")
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtCore, QtWidgets
    from livetrade_cod import gui

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    name = f"livetrade-prova-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    assert gui.already_running(name, wait_ms=100) is False               # nessuna interfaccia aperta
    shown = []
    assert gui.claim_instance(lambda: shown.append(1), name)
    try:
        assert gui.already_running(name) is True                         # la seconda si ferma qui
        deadline = QtCore.QDeadlineTimer(2000)
        while not shown and not deadline.hasExpired():
            app.processEvents()
        assert shown == [1]                                              # e la prima viene riportata in vista
    finally:
        gui.release_instance()
    assert gui.already_running(name, wait_ms=100) is False               # chiusa: si puo' riaprire


# ---- 0.10.5: voce vera in diretta con chi parla la tua lingua -----------------------------------------

def _heard(lang, text, prob=0.9, final=True):
    return Subtitle(1, final, lang, text, text, False, [Word(w, prob) for w in text.split()])


def test_language_follower_switches_to_own_voice_only_on_clear_phrases():
    from livetrade_cod.speech import LanguageFollower

    told = []
    f = LanguageFollower(["en", "es"], "it", own="it", min_words=3, min_confidence=0.5, on_change=told.append)
    assert f.direct and f.lang == "it"                       # nessuno ha parlato: la tua voce vera
    f.emit(_heard("en", "Come on."))                         # due parole: non dicono che lingua e'
    f.emit(_heard("en", "they are pushing from the left", prob=0.3))    # capita male
    f.emit(_heard("en", "they are pushing from the left", final=False))
    f.emit(_heard("de", "sie kommen von links rüber"))       # lingua senza voce: non e' tra quelle ammesse
    assert f.direct and told == []
    f.emit(_heard("en", "they are pushing from the left"))
    assert not f.direct and f.lang == "en" and told == ["en"]
    f.emit(_heard("it", "No."))
    assert f.lang == "en"
    f.emit(_heard("it", "sono a terra dietro la macchina"))
    assert f.direct and told == ["en", "it"]

    plain = LanguageFollower(["en", "es"], "en")             # «auto» di prima: la tua lingua non conta, niente soglie
    plain.emit(_heard("it", "sono a terra dietro la macchina"))
    assert plain.lang == "en" and not plain.direct
    plain.emit(_heard("es", "vamos"))
    assert plain.lang == "es"


def test_direct_voice_passes_the_microphone_only_while_direct_and_fades():
    import threading
    from livetrade_cod.speech import DirectVoiceSource

    class Mic:
        name = "mic"
        def chunks(self):
            for _ in range(12):
                gate.wait(1)
                yield np.ones(512, dtype="float32"), time.perf_counter()
        def stop(self): pass

    class Out:
        name = "cavo"
        def __init__(self): self.played, self.closed = [], threading.Event()
        def open(self, rate): pass
        def play(self, audio):
            self.played.append(float(np.abs(audio).max())) if len(audio) == 512 else None
            gate.set()
        def close(self): self.closed.set()

    gate, state, out = threading.Event(), {"direct": True}, Out()
    src = DirectVoiceSource(Mic(), out, 16000, lambda: state["direct"], step=0.5)
    for i, (chunk, _) in enumerate(src.chunks()):
        assert chunk.max() == 1.0                            # al riconoscimento l'audio arriva sempre intero
        gate.clear()
        gate.wait(1)
        if i == 3:
            state["direct"] = False
        if i == 7:
            state["direct"] = True
    assert out.closed.wait(2)
    p = out.played
    assert p[0] == 1.0 and 0.0 in p and p[-1] == 1.0         # passa, tace, torna a passare
    assert any(0.0 < v < 1.0 for v in p)                     # con una sfumatura in mezzo, non un taglio netto


def test_gui_direct_voice_choice_becomes_auto_plus_flag():
    from livetrade_cod.gui import DEFAULTS, build_args

    args = build_args(dict(DEFAULTS, target="it", mic_on=True, mic_target="diretta"))
    assert args[args.index("--mic-target") + 1] == "auto" and "--mic-direct" in args
    assert "--mic-direct" not in build_args(dict(DEFAULTS, target="it", mic_on=True, mic_target="auto"))
    assert DEFAULTS["mic_target"] == "diretta"               # predefinita; chi aveva gia' scelto «auto» lo conserva
    assert "--mic-direct" in build_args(dict(DEFAULTS, mic_on=True))


def test_closing_the_window_asks_once_whether_to_stay_in_the_background(monkeypatch, tmp_path):
    pytest = __import__("pytest")
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.chdir(tmp_path)                                   # le impostazioni salvate restano qui
    from PySide6 import QtGui, QtWidgets
    from livetrade_cod import gui

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    devices = {"default": "Cuffie", "outputs": ["Cuffie"], "mics": [], "lines": []}
    w = gui.MainWindow(dict(gui.DEFAULTS, first_run_done=True), devices)
    assert gui.DEFAULTS["close_asked"] is False and w.ask_close.isChecked()
    w.tray = object()                                             # come se l'area di notifica ci fosse
    monkeypatch.setattr(w, "hide", lambda: None)
    asked = []
    monkeypatch.setattr(w, "ask_on_close", lambda: asked.append(1) or (False, True))    # «No, chiudi» + non chiederlo piu'
    quits = []
    monkeypatch.setattr(QtWidgets.QApplication, "quit", staticmethod(lambda: quits.append(1)))
    w.tray = type("Tray", (), {"hide": lambda self: None, "showMessage": lambda self, *a: None})()
    event = QtGui.QCloseEvent()
    w.closeEvent(event)
    assert asked == [1] and event.isAccepted()                    # chiesto, e il programma si chiude davvero
    saved = gui.load_settings()
    assert saved["close_to_tray"] is False and saved["close_asked"] is True
    w.closeEvent(QtGui.QCloseEvent())
    assert asked == [1]                                           # la seconda volta non chiede piu'

    w.ask_close.setChecked(True)                                  # dalla scheda Supporto: chiedimelo di nuovo
    monkeypatch.setattr(w, "ask_on_close", lambda: asked.append(2) or (True, False))    # «Sì, resta attivo», chiedi ancora
    event = QtGui.QCloseEvent()
    w.closeEvent(event)
    assert asked == [1, 2] and not event.isAccepted()             # resta nell'area di notifica
    saved = gui.load_settings()
    assert saved["close_to_tray"] is True and saved["close_asked"] is False
    w._watch.stop()


def test_taskbar_identity_points_to_the_launcher_and_its_icon(tmp_path):
    import sys
    from livetrade_cod import winshell

    assert winshell.relaunch_values(str(tmp_path)) is None        # senza programma di avvio: niente da fissare
    (tmp_path / winshell.LAUNCHER).write_bytes(b"x")
    (tmp_path / "launcher").mkdir()
    (tmp_path / winshell.ICON).write_bytes(b"x")
    values = winshell.relaunch_values(str(tmp_path))
    assert values[5] == winshell.APP_ID and values[4] == "livetrade-cod"
    assert values[2] == f'"{tmp_path.resolve() / winshell.LAUNCHER}"' and values[3].endswith("livetrade-cod.ico,0")
    assert winshell.set_relaunch(0, None) is False
    if sys.platform != "win32":
        assert winshell.set_app_id() is False


# ---- 0.10.6: una lettera e una voce per ogni compagno -------------------------------------------------

def _dir(*parts):
    v = np.zeros(8)
    for i, w in parts:
        v[i] = w
    return v / np.linalg.norm(v)


def test_speaker_book_groups_phrases_by_voice_print():
    from livetrade_cod.config import SpeakerConfig
    from livetrade_cod.speakers import SpeakerBook

    book = SpeakerBook(SpeakerConfig(same=0.5, new=0.3, min_s=0.8, new_min_s=1.2, max_speakers=3))
    a, b = _dir((0, 1)), _dir((1, 1))
    assert book.identify(np.zeros(8000, dtype="float32")) == -1          # mezzo secondo, nessuno ancora: non si sa
    assert book.assign(a, 0.9) == -1                                     # troppo corta per far nascere un compagno
    assert book.assign(a, 2.0) == 0 and book.assign(b, 2.0) == 1         # A e B
    assert book.assign(_dir((0, 1), (2, 0.4)), 2.0) == 0 and book.counts[0] == 2   # ancora A: l'impronta si affina
    assert book.identify(np.zeros(4000, dtype="float32")) == 0           # frase cortissima: l'ultimo riconosciuto

    near_a = _dir((0, 0.42), (3, 0.9))                                   # somiglia ad A (0,42), ma non abbastanza
    assert book.assign(near_a, 2.0, uid=7) == 0 and len(book) == 2       # zona grigia: intanto A
    assert book.assign(near_a, 2.5, uid=7) == 0 and len(book) == 2       # la stessa frase non conferma se stessa
    assert book.assign(_dir((0, 0.42), (3, 0.9), (4, 0.2)), 2.0, uid=8) == 2       # un'altra che le somiglia: e' C
    assert len(book) == 3 and book.counts[2] == 2
    assert book.assign(_dir((5, 1)), 3.0) in (0, 1, 2) and len(book) == 3          # mai piu' di max_speakers
    assert book.unsure >= 3


def test_fbank_shape_and_subtitle_letter():
    from livetrade_cod.speakers import fbank

    feats = fbank(np.random.default_rng(0).normal(0, 0.1, 16000).astype("float32"))
    assert feats.shape == (98, 80) and abs(float(feats.mean(axis=0).max())) < 1e-3     # 1 s, media tolta
    assert fbank(np.zeros(100, dtype="float32")).shape == (0, 80)
    sub = Subtitle(1, True, "en", "x", "y", True)
    assert sub.who == "" and Subtitle(1, True, "en", "x", "y", True, speaker=0).who == "A"
    assert Subtitle(1, True, "en", "x", "y", True, speaker=2).who == "C"


def test_each_recognized_teammate_gets_their_own_voice():
    from livetrade_cod.config import DEFAULT_SPEAKER_VOICES, DEFAULT_VOICES, SpeechConfig
    from livetrade_cod.gui import DEFAULTS, build_args
    from livetrade_cod.speech import SpeechSink
    from livetrade_cod.tts import Synthesizer

    for lang, pool in DEFAULT_SPEAKER_VOICES.items():
        assert pool[0] == DEFAULT_VOICES[lang] and len(set(pool)) == len(pool) >= 4    # A parla con la voce di sempre

    made = []
    s = Synthesizer.__new__(Synthesizer)
    s.cfg, s._known, s._cache, s.cache_hits = SpeechConfig(), {"im_nicola", "if_sara"}, __import__("collections").OrderedDict(), 0
    s._make = lambda text, voice, speed, lang: made.append(voice) or np.zeros(10, dtype="float32")
    s.synthesize("ciao", "it")
    s.synthesize("ciao", "it", voice="if_sara")
    s.synthesize("ciao", "it", voice="if_sara")              # la seconda volta dalla memoria, senza confondere le voci
    s.synthesize("ciao", "it", voice="non_esiste")           # voce sconosciuta: quella di sempre (gia' in memoria)
    assert made == ["im_nicola", "if_sara"] and s.cache_hits == 2

    sink = SpeechSink.__new__(SpeechSink)
    sink.speaker_voices = {"it": ["im_nicola", "if_sara", "am_puck"]}
    assert [sink.voice_of(i, "it") for i in (-1, 0, 1, 2, 3)] == [None, "im_nicola", "if_sara", "am_puck", "im_nicola"]
    assert sink.voice_of(1, "de") is None
    assert "--speakers" in build_args(dict(DEFAULTS, speakers=True)) and "--speakers" not in build_args(dict(DEFAULTS))


def test_fuzzy_match_never_flips_negation_subject_number_or_direction():
    """La somiglianza perdona una storpiatura, non una parola che cambia il senso (visto nei registri)."""
    from livetrade_cod.phrasebook import same_sense

    pb = Phrasebook([
        {"it": ["non ti sento"], "en": ["I can't hear you"], "es": ["no te escucho"]},
        {"it": ["non ho munizioni"], "en": ["I'm out of ammo"], "es": ["no tengo munición"]},
        {"it": ["sto ricaricando"], "en": ["reloading"]},
        {"it": ["sono morto", "mi hanno ucciso"], "en": ["I'm dead"]},
        {"it": ["ti porto i soldi"], "en": ["I'll drop you money"]},
        {"it": ["uno a sinistra"], "en": ["one on the left"]},
        {"it": ["lobby di merda"], "en": ["this lobby is shit"], "es": ["lobby de mierda"]},
        {"it": ["non capisco se sono sopra o sotto"], "en": ["I can't tell if they're above or below"]},
    ])
    assert pb.lookup("I can hear you", "en", "it") is None             # era "Non ti sento" (somiglianza 93)
    assert pb.lookup("tengo munición", "es", "it") is None             # era "Non ho munizioni"
    assert pb.lookup("yo tengo munición", "es", "it") is None
    assert pb.lookup("sta ricaricando", "it", "en") is None            # lui, non io
    assert pb.lookup("ti hanno ucciso", "it", "en") is None
    assert pb.lookup("ti porti i soldi", "it", "en") is None           # l'ultima vocale dice chi
    assert pb.lookup("uno a sinistre", "it", "en") is None             # una direzione non si indovina
    assert pb.lookup("one on the leftt", "en", "it") == "Uno a sinistra"         # la stessa parola con una lettera in piu'
    assert pb.lookup("one on the right", "en", "it") is None
    assert pb.lookup("lobby de merda", "es", "en") == "This lobby is shit"       # storpiatura: passa ancora
    assert pb.lookup("I cant hear you", "en", "it") is None            # "cant" non e' "can t": meglio il traduttore
    assert pb.lookup("non capisco se sono sopra o sottofine", "it", "en") == "I can't tell if they're above or below"
    assert pb.lookup("sto ricaricandoo", "it", "en") == "Reloading"
    assert same_sense("revive mee", "revive me") and not same_sense("he is here", "she is here")
    assert not same_sense("3 on the roof", "2 on the roof") and not same_sense("sono lontani", "sono lontano")


def test_fillers_are_stripped_only_in_their_own_language():
    from livetrade_cod.config import RepairConfig
    from livetrade_cod.glossary import Glossary, Repairer

    r = Repairer(Glossary(fillers=["mano", "bro"], filler_langs={"mano": ["es"]}), RepairConfig())
    assert r.strip_fillers("dale mano, vamos", "es") == "dale vamos"
    assert r.strip_fillers("dammi una mano", "it") == "dammi una mano"          # in italiano e' una mano
    assert r.strip_fillers("dammi una mano bro", "it") == "dammi una mano"      # "bro" lo e' ovunque
    assert r.strip_fillers("dammi una mano") == "dammi una"                     # lingua ignota: come prima
    assert r.protect("dammi una mano", "en", "it")[0] == "dammi una mano"

    shipped = Glossary.load("glossaries/warzone.toml")
    assert set(shipped.filler_langs) <= {f.lower() for f in shipped.fillers}    # solo intercalari che esistono
    real = Repairer(shipped, RepairConfig())
    assert real.strip_fillers("dammi una mano", "it") == "dammi una mano"
    assert real.strip_fillers("figa, sono a terra", "it") == "sono a terra"


# ---- 0.11.2: il modo a flusso lascia piu' GPU al gioco --------------------------------------------------

def test_two_voices_at_once_are_retranscribed_half_as_often():
    """Un compagno e tu insieme: le trascrizioni parziali non si accavallano, ognuno ne ha una ogni due intervalli.
    Una voce sola resta a una per intervallo."""
    from livetrade_cod.config import Config
    from livetrade_cod.pipeline import Engine

    def engine(factor=2.0):
        eng = Engine.__new__(Engine)
        eng.cfg, eng._partials = Config(), {}
        eng.cfg.stream.busy_factor = factor
        return eng

    eng = engine()
    assert [eng.partial_due(1, t) for t in (0.0, 0.6, 1.2, 1.8)] == [True] * 4          # una voce sola: sempre
    eng = engine()
    got = []
    for t in range(8):   # A a 0, 0.6, 1.2...; B sfasata di 0.3
        got.append((eng.partial_due(1, 10 + t * 0.6), eng.partial_due(2, 10.3 + t * 0.6)))
    assert got == [(True, True), (False, False)] * 4
    # l'altra voce ha smesso da piu' di due intervalli: si torna al passo normale
    assert eng.partial_due(1, 10 + 8 * 0.6 + 1.3) and eng.partial_due(1, 10 + 8 * 0.6 + 1.9)
    eng = engine(1.0)                                                                    # spento: come fino alla 0.11.1
    assert all(eng.partial_due(o, 10 + t * 0.3) for t, o in enumerate((1, 2, 1, 2, 1, 2)))
    clone = __import__("copy").copy(eng)                                                 # il microfono usa una copia del motore:
    assert clone._partials is eng._partials                                              # i turni sono gli stessi


def test_streaming_takes_the_language_from_the_first_partial_not_from_a_probe():
    from livetrade_cod.asr import AsrResult
    from livetrade_cod.config import Config, StreamConfig
    from livetrade_cod.pipeline import Pipeline
    from livetrade_cod.stream import Streamer

    class Eng:
        cfg = Config()
        def __init__(self): self.results = []
        def transcribe_partial(self, audio): return self.results.pop(0)
        def translate_text(self, text, language, target): return text, False, ""

    eng, s, a, langs = Eng(), Streamer(StreamConfig()), np.zeros(16000, dtype="float32"), []
    told = lambda uid, lang: langs.append((uid, lang))
    part = lambda uid: s.partial(Utterance(a, 0.0, 0.0, final=False, uid=uid), eng, "it", told)
    eng.results = [None, AsrResult("es", "hola que", [], False), AsrResult("en", "hola que tal", [], False),
                   AsrResult("en", "hello", [], False)]
    part(3)                               # modelli occupati: ancora niente lingua
    part(3)
    part(3)                               # la frase la dice una volta sola
    part(4)
    assert langs == [(3, "es"), (4, "en")]

    # la pipeline nel modo a flusso non chiede al VAD il riconoscimento a parte della lingua
    eng.cfg.stream.enabled = True
    p = Pipeline(eng, None, [], on_language=told)
    assert p.segmenter.probe_frames == 0
    eng.cfg.stream.enabled = False
    assert Pipeline(eng, None, [], on_language=told).segmenter.probe_frames > 0
    assert Pipeline(eng, None, []).segmenter.probe_frames == 0


def test_choosing_streaming_shows_a_warning_and_whole_phrase_stays_the_default(monkeypatch, tmp_path):
    """Il modo a flusso toglie scheda video al gioco: chi lo sceglie lo legge subito, nella sua lingua, e il modo
    predefinito resta quello a frase intera (nell'interfaccia e nella configurazione)."""
    pytest = __import__("pytest")
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.chdir(tmp_path)
    from PySide6 import QtWidgets
    from livetrade_cod import gui, i18n
    from livetrade_cod.config import Config

    assert gui.DEFAULTS["stream"] is False and Config().stream.enabled is False
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "warning", lambda parent, title, text: shown.append(text))
    devices = {"default": "Cuffie", "outputs": ["Cuffie"], "mics": [], "lines": []}
    w = gui.MainWindow(dict(gui.DEFAULTS, first_run_done=True, stream=True), devices)
    try:
        assert shown == []                                    # impostazione gia' salvata: nessun avviso all'apertura
        w.stream.setCurrentIndex(0)
        w.stream.activated.emit(0)                            # torna a frase intera: niente da dire
        assert shown == []
        w.stream.setCurrentIndex(1)
        w.stream.activated.emit(1)                            # sceglie il flusso
        assert shown == [i18n.t(i18n.STREAM_WARNING)]
    finally:
        w.close()
    before = i18n._lang
    try:
        for code in ("en", "es", "fr", "de", "pt", "pl", "ru", "nl", "tr"):
            i18n.set_language(code)
            assert i18n.t(i18n.STREAM_WARNING) != i18n.STREAM_WARNING, code
    finally:
        i18n.set_language(before)
