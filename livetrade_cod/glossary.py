"""Glossario di gioco: suggerimenti al riconoscitore, correzione delle parole storpiate, termini protetti.

Tre meccanismi, in ordine:
1. alias: storpiature note sostituite sempre ("you a v" -> "UAV");
2. somiglianza: una parola a bassa confidenza molto simile a un termine del glossario viene sostituita;
   se non somiglia a niente e la confidenza e' molto bassa resta com'e', marcata come incerta;
3. protezione: i termini da non tradurre diventano segnaposto prima della traduzione e tornano dopo,
   eventualmente con una traduzione fissa per la lingua di arrivo.

La somiglianza e' sulla grafia (rapidfuzz), non sulla fonetica.
"""
from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

from .config import RepairConfig
from .events import Word

_PLACEHOLDER = "XZQ{}"
_PLACEHOLDER_RE = re.compile(r"XZQ\s?(\d+)", re.IGNORECASE)
_EDGE_PUNCT = re.compile(r"^(\W*)(.*?)(\W*)$", re.UNICODE)


def _phrase_re(phrase: str) -> re.Pattern:
    body = r"\s+".join(re.escape(p) for p in phrase.split())
    return re.compile(rf"(?<!\w){body}(?!\w)", re.IGNORECASE)


@dataclass
class Glossary:
    keep: list[str] = field(default_factory=list)    # mai tradotti
    hints: list[str] = field(default_factory=list)   # attesi dal riconoscitore, ma tradotti normalmente
    aliases: dict[str, str] = field(default_factory=dict)
    fillers: list[str] = field(default_factory=list)  # intercalari tolti prima di tradurre
    filler_langs: dict[str, list[str]] = field(default_factory=dict)  # intercalare -> lingue in cui lo e' (assente = tutte)
    translations: dict[str, dict[str, str]] = field(default_factory=dict)  # lingua -> termine -> resa

    @classmethod
    def load(cls, path: str | None) -> "Glossary":
        if not path or not Path(path).is_file():
            return cls()
        data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            keep=list(data.get("keep", [])),
            hints=list(data.get("hints", [])),
            fillers=list(data.get("fillers", [])),
            filler_langs={k.lower(): list(v) for k, v in data.get("filler_langs", {}).items()},
            aliases={k.lower(): v for k, v in data.get("aliases", {}).items()},
            translations={lang: {k.lower(): v for k, v in terms.items()}
                          for lang, terms in data.get("translations", {}).items()},
        )

    def hotwords(self, limit: int = 80) -> str:
        """Termini passati a Whisper come suggerimento. Troppi termini rallentano e confondono.

        Ogni termine ha l'iniziale maiuscola e l'elenco finisce con un punto, perche' il modello scrive nello stile
        del testo che lo precede. Dopo un elenco tutto in minuscolo cominciava in minuscolo anche la frase (848
        volte su 1183 nelle prove; il 43% delle frasi nei registri delle partite) e restava in dubbio tra "Wait" e
        "wait": confidenza della prima parola 0,45 in media contro 0,92 delle altre, abbastanza da portare una frase
        giusta su cinque sotto la soglia per essere detta a voce. Misurato su 1166 frasi con il testo di riferimento,
        minuscole -> maiuscole: prima parola da 0,45 a 0,68; frasi giuste senza voce tradotta da 168 a 54; frasi
        giuste corte scartate da 58 a 16; frasi esatte da 757 a 785; termini riconosciuti 229 -> 227 su 280; frasi
        vere perse perche' il modello si metteva a ripetere i suggerimenti da 13 a 0.
        Meno termini (40) vanno un filo meglio sulle frasi ma male sul rumore: su 45 rumori senza voce esce del testo
        40 volte, 24 con confidenza sufficiente a passare, contro 13 e 1 con ottanta (che sul rumore fanno ripetere
        l'elenco al modello: una fuga che il tetto ai token riconosce e scarta)."""
        terms = (self.keep + self.hints)[:limit]
        return ", ".join(t[:1].upper() + t[1:] for t in terms) + "." if terms else ""


class Repairer:
    def __init__(self, glossary: Glossary, cfg: RepairConfig) -> None:
        self.g = glossary
        self.cfg = cfg
        self._alias_res = [(_phrase_re(k), v) for k, v in sorted(glossary.aliases.items(), key=lambda kv: -len(kv[0]))]
        self._single = {t.lower(): t for t in glossary.keep + glossary.hints if " " not in t}
        self._single_keys = list(self._single)
        self._keep_lower = {t.lower() for t in glossary.keep}
        self._filler_res = [(re.compile(rf"(?<!\w),?\s*{re.escape(f)}(?!\w)\s*,?", re.IGNORECASE),
                             glossary.filler_langs.get(f.lower()))
                            for f in sorted(glossary.fillers, key=len, reverse=True)]

    # ---- passo 1 e 2: correzione dell'originale -------------------------------------------
    def repair(self, words: list[Word]) -> tuple[str, list[Word]]:
        out: list[Word] = []
        for w in words:
            lead, core, trail = _EDGE_PUNCT.match(w.text).groups()
            low = core.lower()
            if not core:
                out.append(w)
            elif low in self._single:
                out.append(Word(lead + self._single[low] + trail, w.prob, "term"))
            elif w.prob < self.cfg.low_confidence and len(core) >= 3 and self._single:
                hit = process.extractOne(low, self._single_keys, scorer=fuzz.ratio,
                                         score_cutoff=self.cfg.fuzzy_threshold)
                if hit:
                    out.append(Word(lead + self._single[hit[0]] + trail, w.prob, "corrected"))
                elif w.prob < self.cfg.mark_below:
                    out.append(Word(w.text, w.prob, "uncertain"))
                else:
                    out.append(w)
            else:
                out.append(w)
        text = " ".join(w.text for w in out)
        fixed = text
        for rx, repl in self._alias_res:
            fixed = rx.sub(repl, fixed)
        if fixed != text:
            # dopo una sostituzione di piu' parole si perde l'allineamento con le confidenze
            out = [Word(t, 1.0, "term" if t.strip(".,!?;:").lower() in self._keep_lower else "ok")
                   for t in fixed.split()]
        return fixed, out

    # ---- passo 3: protezione dei termini durante la traduzione -----------------------------
    def strip_fillers(self, text: str, lang: str = "") -> str:
        """`lang`: lingua della frase. Un intercalare legato a certe lingue si toglie solo in quelle: lo spagnolo
        "mano" in una frase italiana e' una mano ("dammi una mano")."""
        stripped = text
        for rx, langs in self._filler_res:  # "marico", "loco": il traduttore li rende alla lettera e sbaglia
            if langs and lang and lang not in langs:
                continue
            stripped = rx.sub(" ", stripped)
        stripped = re.sub(r"\s+", " ", stripped).strip(" ,")
        return stripped or text

    def protect(self, text: str, target: str, lang: str = "") -> tuple[str, list[str]]:
        text = self.strip_fillers(text, lang)
        fixed_tr = self.g.translations.get(target, {})
        terms = sorted(set(self.g.keep) | set(fixed_tr), key=len, reverse=True)
        restored: list[str] = []
        for term in terms:
            rx = _phrase_re(term)

            def sub(m: re.Match, term=term) -> str:
                restored.append(fixed_tr.get(term.lower(), m.group(0) if term.lower() not in self._keep_lower else term))
                return _PLACEHOLDER.format(len(restored))

            text = rx.sub(sub, text)
        return text, restored

    @staticmethod
    def restore(text: str, restored: list[str]) -> str | None:
        """Rimette i termini al posto dei segnaposto. None se il traduttore ne ha perso qualcuno."""
        seen: set[int] = set()

        def sub(m: re.Match) -> str:
            i = int(m.group(1))
            if 1 <= i <= len(restored):
                seen.add(i)
                return restored[i - 1]
            return m.group(0)

        out = _PLACEHOLDER_RE.sub(sub, text)
        return out if len(seen) == len(restored) else None
