import numpy as np

from livetrade_cod.config import Config, RepairConfig, TranslateConfig, VadConfig, load_config
from livetrade_cod.events import Word
from livetrade_cod.glossary import Glossary, Repairer
from livetrade_cod.translate import Translator
from livetrade_cod.vad import FRAME, Segmenter


class ScriptedVad:
    """VAD finto: 'voce' quando il blocco non e' tutto a zero."""
    def __init__(self):
        self.resets = 0

    def reset(self):
        self.resets += 1

    def __call__(self, frame):
        return 0.9 if np.abs(frame).max() > 0 else 0.0


def _feed(seg, pattern):
    """pattern: stringa di 's' (voce) e '.' (silenzio), un carattere per blocco da 32 ms."""
    out = []
    for i, ch in enumerate(pattern):
        frame = np.full(FRAME, 0.1 if ch == "s" else 0.0, dtype="float32")
        out += list(seg.feed(frame, t_arrival=i * 0.032))
    return out


def test_segmenter_closes_after_silence_and_reports_speech_end():
    seg = Segmenter(VadConfig(end_silence_ms=256, min_speech_ms=96, speculative_ms=0), frame_vad=ScriptedVad())
    utts = _feed(seg, "...." + "s" * 20 + "." * 12)
    assert len(utts) == 1 and utts[0].final
    u = utts[0]
    assert abs(u.t_speech_end - 23 * 0.032) < 1e-6          # ultimo blocco con voce
    assert abs((u.t_closed - u.t_speech_end) - 8 * 0.032) < 1e-6   # 8 blocchi = 256 ms di attesa
    assert len(u.audio) >= 20 * FRAME


def test_segmenter_drops_short_noise_and_resets_vad():
    vad = ScriptedVad()
    seg = Segmenter(VadConfig(min_speech_ms=200), frame_vad=vad)
    assert _feed(seg, "..s" + "." * 12) == []
    assert vad.resets >= 1


def test_segmenter_two_utterances_and_max_length():
    seg = Segmenter(VadConfig(max_utterance_s=1.0, speculative_ms=0), frame_vad=ScriptedVad())
    utts = _feed(seg, "s" * 10 + "." * 10 + "s" * 50 + "." * 10)
    assert len(utts) >= 3                       # la seconda frase supera 1 s e viene spezzata
    assert [u.uid for u in utts] == sorted(u.uid for u in utts)


def test_segmenter_partials():
    seg = Segmenter(VadConfig(partial_interval_ms=320, speculative_ms=0), frame_vad=ScriptedVad())
    utts = _feed(seg, "s" * 35 + "." * 10)
    assert [u.final for u in utts].count(False) >= 2 and utts[-1].final
    assert len({u.uid for u in utts}) == 1


def _repairer():
    g = Glossary(keep=["UAV", "loadout", "gulag"], hints=["sniper", "plates"],
                 aliases={"you a v": "UAV", "load out": "loadout"},
                 translations={"it": {"plates": "piastre"}})
    return Repairer(g, RepairConfig())


def test_alias_and_canonical_case():
    text, words = _repairer().repair([Word(w) for w in "enemy you a v near the Load out".split()])
    assert text == "enemy UAV near the loadout"
    text, _ = _repairer().repair([Word("uav,"), Word("Gulag!")])
    assert text == "UAV, gulag!"


def test_fuzzy_only_on_low_confidence():
    r = _repairer()
    text, words = r.repair([Word("the", 0.9), Word("lodout", 0.3), Word("snyper", 0.95), Word("blorp", 0.1)])
    assert text == "the loadout snyper blorp"
    assert [w.status for w in words] == ["ok", "corrected", "ok", "uncertain"]


def test_protect_and_restore():
    r = _repairer()
    protected, restored = r.protect("I need plates and a UAV at the gulag", "it")
    assert protected == "I need XZQ1 and a XZQ2 at the XZQ3" or sorted(restored) == ["UAV", "gulag", "piastre"]
    assert "UAV" not in protected and "plates" not in protected
    out = r.restore(protected.replace("I need", "Mi servono"), restored)
    assert "piastre" in out and "UAV" in out and "gulag" in out
    assert r.restore("testo senza segnaposto", restored) is None


def test_translation_routing():
    t = Translator.__new__(Translator)
    t.cfg = TranslateConfig()
    assert t.route("it", "it") == []
    assert t.route("es", "it") == ["es-it"]
    assert t.route("fr", "it") == ["fr-en", "en-it"]
    assert t.route("xx", "it") == [] and not t.can_translate("xx", "it")


def test_config_file(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[vad]\nend_silence_ms = 180\n[asr]\nlanguages = ["en"]\n[translate.models]\n"pt-en" = "x/y"\n', encoding="utf-8")
    cfg = load_config(str(p))
    assert cfg.vad.end_silence_ms == 180 and cfg.asr.languages == ["en"]
    assert cfg.translate.models["pt-en"] == "x/y" and "en-it" in cfg.translate.models
    assert load_config(None).translate.target == Config().translate.target


def test_example_config_is_the_defaults_and_names_the_new_keys():
    """Il file d'esempio dichiara di contenere i valori predefiniti: una chiave rinominata o un valore cambiato
    solo nel codice lo farebbero mentire (o non caricare affatto)."""
    from pathlib import Path

    example = Path(__file__).parent.parent / "config.example.toml"
    assert load_config(str(example)) == Config()
    text = example.read_text(encoding="utf-8")
    for key in ("single_pass", "max_tokens_base", "max_tokens_per_s",                 # riconoscitore
                "trim_db", "trim_lead_ms", "trim_tail_ms", "prewarm_pause_s"):        # voce
        assert any(line.startswith(f"{key} = ") for line in text.splitlines()), key


def test_glossary_file_loads():
    g = Glossary.load("glossaries/warzone.toml")
    assert "UAV" in g.keep and g.aliases["load out"] == "loadout" and "it" in g.translations
    assert len(g.hotwords().split(", ")) <= 80


def test_hotwords_look_like_a_sentence():
    """Iniziali maiuscole e punto finale: dopo un elenco in minuscolo Whisper scrive in minuscolo anche l'inizio
    della frase, e la prima parola esce con una confidenza troppo bassa per essere detta a voce."""
    g = Glossary(keep=["UAV", "gulag"], hints=["buy station", "Verdansk", "res me"])
    assert g.hotwords() == "UAV, Gulag, Buy station, Verdansk, Res me."
    assert g.hotwords(limit=2) == "UAV, Gulag."
    assert Glossary().hotwords() == ""                     # nessun termine: nessun suggerimento (e nessun punto)
    assert g.keep == ["UAV", "gulag"]                      # il glossario resta com'e': cambia solo cio' che vede Whisper


def test_engine_asks_windows_not_to_throttle_it_in_the_background():
    import sys
    from livetrade_cod.config import Config
    from livetrade_cod.runtime import favor_process

    assert Config().priority == "normal"               # la priorita' piu' alta toglie tempo al gioco: solo a richiesta
    got = favor_process("normal")
    assert got == (["qos"] if sys.platform == "win32" else [])
    assert favor_process("inesistente") == got         # un valore sbagliato non ferma niente


def test_discontinuity_warning_is_silenced(monkeypatch):
    """Certi driver segnalano una discontinuita' a ogni pacchetto: il registro non deve riempirsi."""
    import warnings

    from livetrade_cod import audio

    monkeypatch.setattr(audio, "_pick_device", lambda spec: object())
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")   # come fa `soundcard` quando viene importata
        audio.DeviceSource()
        warnings.warn("data discontinuity in recording", RuntimeWarning)
        warnings.warn("un altro avviso", RuntimeWarning)
    assert [str(w.message) for w in seen] == ["un altro avviso"]
