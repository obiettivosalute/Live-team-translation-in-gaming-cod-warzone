"""Traduzione con modelli Opus-MT (formato CTranslate2), con passaggio dall'inglese se manca la coppia."""
from __future__ import annotations

import os
import re

from .config import TranslateConfig
from .runtime import resolve_device

# CTranslate2 su CPU usa Intel OpenMP, che dopo ogni lavoro tiene i thread in attesa attiva per 200 ms:
# misurati 570 ms di CPU buttati su tre core dopo OGNI traduzione, proprio mentre partono la voce e la frase
# seguente. Con 1 ms la traduzione dura uguale (tra un passo e l'altro i thread restano svegli) e a frase
# finita dormono subito: da 720 a 140 ms di CPU per frase. A 0 invece si riaddormentano a ogni passo e la
# traduzione rallenta (da 34 a 100 ms). OpenMP legge il valore una volta sola, al primo lavoro (messo dopo
# la prima traduzione non conta piu'): per questo sta qui, all'import, prima di ogni modello. Vale per tutto
# CTranslate2, quindi anche per Whisper su CPU (stessa durata, a riposo 0 ms di CPU invece di 575). Chi
# l'ha gia' impostato a mano non viene toccato.
os.environ.setdefault("KMP_BLOCKTIME", "1")

_LANG_TOKEN = re.compile(r"\s+(>>[^<>\s]+<<)$")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")


def model_dir(repo_or_path: str, files: tuple[str, ...]) -> str:
    """Cartella del modello: quella indicata, oppure la copia nella cache di Hugging Face (scaricata se manca)."""
    if os.path.isdir(repo_or_path):
        return repo_or_path
    from huggingface_hub import snapshot_download

    # Prima la copia gia' scaricata, senza chiedere alla rete: 130-190 ms in meno per ogni modello (ne servono
    # uno o due per lingua, caricati anche a partita in corso) e una rete lenta non ferma la traduzione.
    # Se alla copia manca un file (scaricamento interrotto) si torna a chiedere, come prima.
    try:
        path = snapshot_download(repo_or_path, local_files_only=True)
        if all(os.path.isfile(os.path.join(path, f)) for f in files):
            return path
    except Exception:
        pass
    return snapshot_download(repo_or_path)


def split_model(spec: str) -> tuple[str, str]:
    """`"repo >>ita<<"` -> `("repo", ">>ita<<")`. I modelli Opus-MT con piu' lingue d'arrivo (itc-itc, en-ROMANCE,
    tc-big-en-pt) vogliono in testa alla frase il segno della lingua voluta: nella tabella sta in coda al nome."""
    m = _LANG_TOKEN.search(spec)
    return (spec[:m.start()], m.group(1)) if m else (spec, "")


class _PairModel:
    def __init__(self, repo_or_path: str, device: str, compute_type: str, intra_threads: int = 0) -> None:
        import ctranslate2
        import sentencepiece as spm

        path = model_dir(repo_or_path, ("model.bin", "source.spm", "target.spm"))
        self.translator = ctranslate2.Translator(path, device=device, compute_type=compute_type,
                                                 intra_threads=intra_threads)
        self.sp_src = spm.SentencePieceProcessor(model_file=os.path.join(path, "source.spm"))
        self.sp_tgt = spm.SentencePieceProcessor(model_file=os.path.join(path, "target.spm"))

    def translate(self, text: str, beam_size: int, prefix: str = "", split: bool = False) -> str:
        # `split`: un periodo per volta, nello stesso lotto. Questi modelli sono nati su periodi singoli: di
        # "Dove siete? Non vi vedo sulla mappa." ne rendono uno solo (31 volte su 36 nelle prove, mai a pezzi),
        # e a pezzi il tempo e' lo stesso.
        parts = [p for p in _SENTENCE_END.split(text) if p] if split else []
        head = [prefix] if prefix else []
        batch = [head + self.sp_src.encode(p, out_type=str) + ["</s>"] for p in parts or [text]]
        # Tetto in proporzione alla frase: su un ingresso degenere (un verso, "brrrrr") il modello non si ferma
        # e arrivava ai 160 token fissi, 445 ms invece di 85. Nelle prove nessuna resa supera 2,5 volte l'ingresso.
        results = self.translator.translate_batch(
            batch, beam_size=beam_size, max_decoding_length=min(160, 2 * max(map(len, batch)) + 10),
            repetition_penalty=1.1)
        return " ".join(self.sp_tgt.decode([t for t in r.hypotheses[0] if t not in ("</s>", "<pad>")]) for r in results)


class _MadladModel:
    """MADLAD-400 3B (Apache-2.0): un solo modello per tutte le lingue, la lingua d'arrivo e' un prefisso."""

    def __init__(self, repo_or_path: str, device: str, compute_type: str) -> None:
        import ctranslate2
        from tokenizers import Tokenizer

        path = model_dir(repo_or_path, ("model.bin", "tokenizer.json"))
        self.translator = ctranslate2.Translator(path, device=device, compute_type=compute_type)
        # Serve il tokenizer completo: con il solo SentencePiece manca il segno iniziale e l'uscita degrada.
        self.tok = Tokenizer.from_file(os.path.join(path, "tokenizer.json"))

    def translate(self, text: str, tgt: str, beam_size: int) -> str:
        tokens = self.tok.encode(f"<2{tgt}> {text}").tokens
        result = self.translator.translate_batch(
            [tokens], beam_size=beam_size, max_decoding_length=160, repetition_penalty=1.1)
        return self.tok.decode([self.tok.token_to_id(t) for t in result[0].hypotheses[0]])


class Translator:
    def __init__(self, cfg: TranslateConfig) -> None:
        self.cfg = cfg
        self.device, self.compute_type = resolve_device(cfg.device, cfg.compute_type)
        self._models: dict[str, tuple[_PairModel, str]] = {}   # per coppia: modello e segno della lingua d'arrivo
        self._loaded: dict[str, _PairModel] = {}   # per nome: un modello con piu' lingue serve piu' coppie, caricato una volta
        self._madlad: _MadladModel | None = None
        if cfg.backend not in ("opus", "madlad"):
            raise ValueError(f"translate.backend sconosciuto: {cfg.backend}")

    def _get_madlad(self) -> _MadladModel:
        if self._madlad is None:
            self._madlad = _MadladModel(self.cfg.madlad_model, self.device, self.compute_type)
        return self._madlad

    def route(self, src: str, tgt: str) -> list[str]:
        """Elenco delle coppie da applicare in ordine; lista vuota = nessuna traduzione possibile."""
        if src == tgt:
            return []
        if f"{src}-{tgt}" in self.cfg.models:
            return [f"{src}-{tgt}"]
        if f"{src}-en" in self.cfg.models and f"en-{tgt}" in self.cfg.models:
            return [f"{src}-en", f"en-{tgt}"]
        return []

    def can_translate(self, src: str, tgt: str) -> bool:
        return src == tgt or self.cfg.backend == "madlad" or bool(self.route(src, tgt))

    def ready(self, src: str, tgt: str) -> bool:
        """Vero se tradurre src -> tgt non richiede di caricare (o scaricare) un modello adesso."""
        if src == tgt:
            return True
        if self.cfg.backend == "madlad":
            return self._madlad is not None
        route = self.route(src, tgt)
        return bool(route) and all(pair in self._models for pair in route)

    def preload(self, sources: list[str], tgt: str) -> None:
        if self.cfg.backend == "madlad":
            self._get_madlad()
            return
        for src in sources:
            for pair in self.route(src, tgt):
                self._get(pair)

    def _get(self, pair: str) -> tuple[_PairModel, str]:
        if pair not in self._models:
            name, prefix = split_model(self.cfg.models[pair])
            if name not in self._loaded:
                # Due thread, non i quattro che CTranslate2 prende da solo: a macchina libera la frase costa 44 ms
                # invece di 32, ma con un terzo di CPU in meno; e quando i core sono tutti occupati (il gioco che
                # carica, la voce che sintetizza) quattro thread che si aspettano a vicenda crollano: mediana
                # 667 ms e punte di 3 s, contro 180 ms con due e 112 con uno.
                self._loaded[name] = _PairModel(name, self.device, self.compute_type,
                                                getattr(self.cfg, "intra_threads", 2))
            self._models[pair] = (self._loaded[name], prefix)
        return self._models[pair]

    def translate(self, text: str, src: str, tgt: str) -> str:
        if self.cfg.backend == "madlad":
            return text if src == tgt else self._get_madlad().translate(text, tgt, self.cfg.beam_size)
        split = bool(getattr(self.cfg, "split_sentences", False))
        for pair in self.route(src, tgt):
            model, prefix = self._get(pair)
            text = model.translate(text, self.cfg.beam_size, prefix, split)
        return text
