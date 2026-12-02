"""Traduzione con modelli Opus-MT (formato CTranslate2), con passaggio dall'inglese se manca la coppia."""
from __future__ import annotations

import os

from .config import TranslateConfig
from .runtime import resolve_device


class _PairModel:
    def __init__(self, repo_or_path: str, device: str, compute_type: str) -> None:
        import ctranslate2
        import sentencepiece as spm

        path = repo_or_path
        if not os.path.isdir(path):
            from huggingface_hub import snapshot_download

            path = snapshot_download(repo_or_path)
        self.translator = ctranslate2.Translator(path, device=device, compute_type=compute_type)
        self.sp_src = spm.SentencePieceProcessor(model_file=os.path.join(path, "source.spm"))
        self.sp_tgt = spm.SentencePieceProcessor(model_file=os.path.join(path, "target.spm"))

    def translate(self, text: str, beam_size: int) -> str:
        tokens = self.sp_src.encode(text, out_type=str) + ["</s>"]
        result = self.translator.translate_batch(
            [tokens], beam_size=beam_size, max_decoding_length=160, repetition_penalty=1.1)
        out = [t for t in result[0].hypotheses[0] if t not in ("</s>", "<pad>")]
        return self.sp_tgt.decode(out)


class _MadladModel:
    """MADLAD-400 3B (Apache-2.0): un solo modello per tutte le lingue, la lingua d'arrivo e' un prefisso."""

    def __init__(self, repo_or_path: str, device: str, compute_type: str) -> None:
        import ctranslate2
        from tokenizers import Tokenizer

        path = repo_or_path
        if not os.path.isdir(path):
            from huggingface_hub import snapshot_download

            path = snapshot_download(repo_or_path)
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
        self._models: dict[str, _PairModel] = {}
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

    def _get(self, pair: str) -> _PairModel:
        if pair not in self._models:
            self._models[pair] = _PairModel(self.cfg.models[pair], self.device, self.compute_type)
        return self._models[pair]

    def translate(self, text: str, src: str, tgt: str) -> str:
        if self.cfg.backend == "madlad":
            return text if src == tgt else self._get_madlad().translate(text, tgt, self.cfg.beam_size)
        for pair in self.route(src, tgt):
            text = self._get(pair).translate(text, self.cfg.beam_size)
        return text
