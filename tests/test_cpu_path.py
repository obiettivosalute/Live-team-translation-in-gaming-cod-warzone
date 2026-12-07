"""Il percorso su CPU (riconoscimento leggero, traduzione, impronta della voce): le scelte fatte misurando.
Nessun modello vero e niente rete: modelli e sessioni sono finti."""
import importlib
import os
from types import SimpleNamespace

import numpy as np

from livetrade_cod import translate
from livetrade_cod.config import AsrConfig, SpeakerConfig, TranslateConfig
from livetrade_cod.translate import Translator, _PairModel, split_model


class FakeCt2:
    """Al posto di ctranslate2.Translator: ricorda la chiamata e ripete i token ricevuti."""
    def __init__(self):
        self.calls = []

    def translate_batch(self, batch, **options):
        self.calls.append((batch, options))
        return [SimpleNamespace(hypotheses=[[t for t in tokens if not t.startswith(">>")] + ["<pad>"]]) for tokens in batch]


class FakeSpm:
    def encode(self, text, out_type=str):
        return ["▁" + w for w in text.split()]

    def decode(self, tokens):
        return " ".join(t.lstrip("▁") for t in tokens)


def _pair_model():
    m = _PairModel.__new__(_PairModel)
    m.translator, m.sp_src, m.sp_tgt = FakeCt2(), FakeSpm(), FakeSpm()
    return m


def test_model_name_can_carry_the_target_language_token():
    assert split_model("gaudi/opus-mt-es-it-ctranslate2") == ("gaudi/opus-mt-es-it-ctranslate2", "")
    assert split_model("autore/opus-mt-tc-big-en-pt >>pob<<") == ("autore/opus-mt-tc-big-en-pt", ">>pob<<")
    assert split_model(r"C:\modelli miei\itc-itc   >>ita<<") == (r"C:\modelli miei\itc-itc", ">>ita<<")
    assert split_model(r"C:\modelli miei\es-it") == (r"C:\modelli miei\es-it", "")     # spazi nel percorso: non e' un segno


def test_language_token_goes_first_and_decoding_length_follows_the_input():
    m = _pair_model()
    assert m.translate("nemico sul tetto", 2, ">>por<<") == "nemico sul tetto"     # senza </s>, <pad> e segno
    batch, options = m.translator.calls[-1]
    assert batch == [[">>por<<", "▁nemico", "▁sul", "▁tetto", "</s>"]]
    assert options == {"beam_size": 2, "max_decoding_length": 20, "repetition_penalty": 1.1}    # 2 x 5 token + 10
    m.translate("ok", 1)
    batch, options = m.translator.calls[-1]
    assert batch == [["▁ok", "</s>"]] and options["max_decoding_length"] == 14 and options["beam_size"] == 1
    m.translate(" ".join(["parola"] * 100), 2)
    assert m.translator.calls[-1][1]["max_decoding_length"] == 160      # il tetto di prima resta


def test_sentences_are_translated_one_by_one_only_on_request():
    m = _pair_model()
    text = "Dove siete? Non vi vedo sulla mappa."
    assert m.translate(text, 2, ">>fra<<") == text
    assert len(m.translator.calls[-1][0]) == 1                          # di suo: la frase intera, come prima
    assert m.translate(text, 2, ">>fra<<", split=True) == text
    batch, options = m.translator.calls[-1]
    assert batch == [[">>fra<<", "▁Dove", "▁siete?", "</s>"], [">>fra<<", "▁Non", "▁vi", "▁vedo", "▁sulla", "▁mappa.", "</s>"]]
    assert options["max_decoding_length"] == 24                         # sul periodo piu' lungo: 2 x 7 + 10
    m.translate("Nemico a 3.5 metri, sul tetto", 2, split=True)         # niente da spezzare
    assert len(m.translator.calls[-1][0]) == 1


def test_translator_loads_a_shared_model_once_with_few_threads(monkeypatch):
    built = []

    class FakePair:
        def __init__(self, name, device, compute_type, intra_threads=0):
            self.name = name
            built.append((name, device, compute_type, intra_threads))

        def translate(self, text, beam_size, prefix="", split=False):
            return f"{self.name}{prefix}{'|a pezzi' if split else ''}({text})"

    monkeypatch.setattr(translate, "_PairModel", FakePair)
    cfg = TranslateConfig(models={"pt-it": "itc >>ita<<", "it-pt": "itc >>por<<", "it-en": "it-en",
                                  "en-pt": "en-pt >>pob<<", "es-it": "es-it"})
    threads, cfg.split_sentences = getattr(cfg, "intra_threads", 2), False
    t = Translator(cfg)
    assert not t.ready("pt", "it")
    assert t.translate("ciao", "pt", "it") == "itc>>ita<<(ciao)"
    assert t.translate("ciao", "it", "pt") == "itc>>por<<(ciao)"
    assert built == [("itc", "cpu", "int8", threads)]          # due coppie, un modello solo in memoria
    assert t.ready("pt", "it") and t.ready("it", "pt") and not t.ready("es", "it")
    assert t.translate("ciao", "it", "fr") == "ciao"            # nessun percorso: resta com'e'
    del cfg.models["it-pt"]                                     # senza la coppia diretta si passa dall'inglese
    assert t.translate("ciao", "it", "pt") == "en-pt>>pob<<(it-en(ciao))"
    t.preload(["es"], "it")
    assert [b[0] for b in built] == ["itc", "it-en", "en-pt", "es-it"] and t.ready("es", "it")

    built.clear()
    cfg.intra_threads, cfg.split_sentences = 4, True            # chi ha core liberi puo' chiederne di piu'
    assert Translator(cfg).translate("hola", "es", "it") == "es-it|a pezzi(hola)"
    assert built == [("es-it", "cpu", "int8", 4)]


def test_cached_model_is_used_without_asking_the_network(monkeypatch, tmp_path):
    import huggingface_hub

    calls = []
    cached = tmp_path / "cache"
    cached.mkdir()

    def fake_download(repo, local_files_only=False):
        calls.append((repo, local_files_only))
        if local_files_only and repo == "mai/scaricato":
            raise FileNotFoundError(repo)
        return str(cached if local_files_only else tmp_path / "rete")

    monkeypatch.setattr(huggingface_hub, "snapshot_download", fake_download)
    files = ("model.bin", "source.spm")
    assert translate.model_dir(str(tmp_path), files) == str(tmp_path) and not calls      # cartella tua: nessuna domanda
    (cached / "model.bin").write_bytes(b"")
    assert translate.model_dir("autore/modello", files) == str(tmp_path / "rete")       # copia a meta': si riscarica
    assert calls == [("autore/modello", True), ("autore/modello", False)]
    (cached / "source.spm").write_bytes(b"")
    calls.clear()
    assert translate.model_dir("autore/modello", files) == str(cached) and calls == [("autore/modello", True)]
    calls.clear()
    assert translate.model_dir("mai/scaricato", files) == str(tmp_path / "rete")
    assert calls == [("mai/scaricato", True), ("mai/scaricato", False)]


def test_openmp_wait_is_shortened_unless_the_user_set_it(monkeypatch):
    monkeypatch.delenv("KMP_BLOCKTIME", raising=False)
    importlib.reload(translate)
    assert os.environ["KMP_BLOCKTIME"] == "1"
    monkeypatch.setenv("KMP_BLOCKTIME", "200")
    importlib.reload(translate)
    assert os.environ["KMP_BLOCKTIME"] == "200"


class FakeParakeet:
    def __init__(self, text):
        self.text, self.calls = text, 0

    def recognize(self, audio, sample_rate):
        self.calls += 1
        return SimpleNamespace(text=self.text, tokens=None, logprobs=None)


def test_parakeet_probe_with_one_language_does_not_transcribe():
    from livetrade_cod.asr_parakeet import ParakeetRecognizer

    r = ParakeetRecognizer.__new__(ParakeetRecognizer)
    r.cfg, r.prefer, r._recent = AsrConfig(), "it", {}
    r.model = FakeParakeet("the enemy is on the roof, right above us")
    audio = np.zeros(16000, dtype="float32")
    r.languages = ["it"]
    assert r.detect(audio) == "it" and r.model.calls == 0       # il senso inverso: solo la tua lingua
    r.languages = ["it", "en"]
    assert r.detect(audio) == "en" and r.model.calls == 1


def test_parakeet_threads_and_spinning():
    from livetrade_cod.asr_parakeet import session_options

    cfg = AsrConfig()
    cfg.spin_us = 0
    opts = session_options(cfg)
    assert opts.intra_op_num_threads == 4
    assert opts.get_session_config_entry("session.intra_op.allow_spinning") == "0"
    cfg.cpu_threads, cfg.spin_us = 6, 1000                      # attesa attiva a tempo, per chi la vuole
    opts = session_options(cfg)
    assert opts.intra_op_num_threads == 6
    assert opts.get_session_config_entry("session.intra_op.allow_spinning") == "1"
    assert opts.get_session_config_entry("session.intra_op.spin_duration_us") == "1000"


def test_speaker_model_threads(monkeypatch):
    import onnxruntime as rt

    from livetrade_cod.speakers import SpeakerEmbedder

    seen = []

    class FakeSession:
        def __init__(self, path, sess_options=None, providers=None):
            seen.append(sess_options)

        def get_inputs(self):
            return [SimpleNamespace(name="feats")]

    monkeypatch.setattr(rt, "InferenceSession", FakeSession)
    SpeakerEmbedder(SpeakerConfig(model_path="finto.onnx"))
    SpeakerEmbedder(SpeakerConfig(model_path="finto.onnx", cpu_threads=1))
    assert [o.intra_op_num_threads for o in seen] == [4, 1]
    assert seen[0].get_session_config_entry("session.intra_op.allow_spinning") == "0"
