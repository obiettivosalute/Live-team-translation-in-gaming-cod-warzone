"""Frasario di gioco: frasi ricorrenti con una resa fissa per ogni lingua.

In partita si dicono sempre le stesse cose ("rianimami", "uno a sinistra", "compra il loadout").
Una frase che sta nel frasario non passa dal traduttore automatico: la resa e' quella scritta a mano,
quindi e' giusta anche con il gergo, e costa meno di un millisecondo.

Il file e' un elenco di concetti. Ogni concetto ha, per lingua, le varianti con cui lo si dice;
la prima variante di una lingua e' la resa usata quando quella e' la lingua d'arrivo:

    [[frase]]
    it = ["rianimami", "tirami su"]
    en = ["res me", "revive me", "pick me up"]
    es = ["revíveme", "levántame"]

Lo stesso file serve quindi in tutti i sensi (en -> it, it -> en, es -> fr...).
"""
from __future__ import annotations

import re
import tomllib
import unicodedata
from pathlib import Path

from rapidfuzz import fuzz, process

_CLAUSE_RE = re.compile(r"[,.;:!?¡¿…]+")

# La somiglianza serve a perdonare una storpiatura ("lobby de merda" per "lobby de mierda"), non a cambiare il
# senso. Se tra la frase sentita e quella del frasario cambia una di queste parole non e' la stessa frase:
# negazioni, chi fa l'azione, numeri, direzioni. Nei registri: "I can hear you" -> "Non ti sento" (somiglianza
# 93), "tengo munición" -> "non ho munizioni", "ti hanno ucciso" -> "I'm dead".
_PIVOT = frozenset("""
    no non not t nt n ne pas nicht kein keine keinen nie ni sin senza mai never nunca jamais without
    io tu te mi ti ci vi si lo li gli ho hai ha hanno sto stai sta stanno sono sei siamo
    i you he she we they me him her us them my your
    yo el se nos estoy estas esta estan tengo tienes tiene voy vas va soy
    je il on j m ich du er wir mich dich ihn
    un uno una due tre quattro one two three four dos tres cuatro deux trois quatre ein zwei drei vier
    su giu sopra sotto sinistra destra dentro fuori up down left right above below inside outside
    arriba abajo izquierda derecha adentro afuera gauche droite haut bas links rechts oben unten
    nord sud est ovest north south east west norte sur este oeste
""".split())


def same_sense(heard: str, known: str) -> bool:
    """Vero se due frasi simili (gia' normalizzate) dicono la stessa cosa, per quanto si puo' vedere dalle parole."""
    a, b = heard.split(), known.split()
    only_a, only_b = [w for w in a if w not in b], [w for w in b if w not in a]
    pivot = lambda w: w in _PIVOT or w.isdigit()
    if len(only_a) != len(only_b):
        return not any(pivot(w) for w in only_a + only_b)   # una parola in piu' o in meno: non una di quelle
    for x, y in zip(only_a, only_b):
        if pivot(x) or pivot(y):
            # la stessa parola scritta male ("mee" per "me", "sottofine" per "sotto") si perdona; un'altra no
            short, long = sorted((x, y), key=len)
            if pivot(x) and pivot(y) or not pivot(short) or not long.startswith(short):
                return False
        # "porti"/"porto", "lontani"/"lontano": in italiano e spagnolo l'ultima vocale dice chi e quanti
        elif len(x) == len(y) > 3 and x[:-1] == y[:-1] and x[-1] in "aeio" and y[-1] in "aeio":
            return False
    return True


def normalize(text: str) -> str:
    """Minuscole, senza accenti ne' punteggiatura: Whisper non e' costante su nessuna delle tre."""
    text = unicodedata.normalize("NFKD", text.lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]|_", " ", text).split())


class Phrasebook:
    def __init__(self, entries: list[dict[str, list[str]]] | None = None, fuzzy: int = 90) -> None:
        self.entries = entries or []
        self.fuzzy = fuzzy
        self.hits = 0
        self.misses = 0
        self._index: dict[str, dict[str, int]] = {}
        for i, entry in enumerate(self.entries):
            for lang, variants in entry.items():
                for v in variants:
                    self._index.setdefault(lang, {}).setdefault(normalize(v), i)
        self._keys = {lang: list(idx) for lang, idx in self._index.items()}

    @classmethod
    def load(cls, path: str | None, fuzzy: int = 90) -> "Phrasebook":
        if not path or not Path(path).is_file():
            return cls(fuzzy=fuzzy)
        entries = []
        # `personale.toml` accanto al frasario: frasi tue, mai toccate dagli aggiornamenti. Vengono prima,
        # quindi a parita' di frase vince la tua resa.
        for file in (Path(path).with_name("personale.toml"), Path(path)):
            if not file.is_file():
                continue
            data = tomllib.loads(file.read_text(encoding="utf-8"))
            for raw in data.get("frase", []):
                entry = {lang.lower(): ([v] if isinstance(v, str) else list(v)) for lang, v in raw.items()}
                entries.append({lang: v for lang, v in entry.items() if v})
        return cls(entries, fuzzy)

    def __len__(self) -> int:
        return len(self.entries)

    def renders(self, tgt: str) -> list[str]:
        """Tutte le rese in `tgt`, scritte come le restituisce `lookup`: servono a preparare la voce in anticipo."""
        out = [e[tgt][0] for e in self.entries if e.get(tgt)]
        return list(dict.fromkeys(v[0].upper() + v[1:] for v in out if v))

    def contains(self, text: str, src: str) -> bool:
        return normalize(text) in self._index.get(src, {})

    def _one(self, norm: str, src: str, tgt: str) -> str | None:
        index = self._index.get(src)
        if not index or not norm:
            return None
        i = index.get(norm)
        if i is None and len(norm) >= 6 and self.fuzzy < 100:
            # frasi corte ("push", "left") solo identiche: una lettera di differenza cambia il senso
            for key, _, _ in process.extract(norm, self._keys[src], scorer=fuzz.ratio, score_cutoff=self.fuzzy,
                                             limit=4):
                if same_sense(norm, key):
                    i = index[key]
                    break
        if i is None:
            return None
        variants = self.entries[i].get(tgt)
        return variants[0] if variants else None

    def lookup(self, text: str, src: str, tgt: str) -> str | None:
        """Resa della frase in `tgt`, o None se non e' (tutta) nel frasario."""
        out = self._one(normalize(text), src, tgt)
        if out is None:
            # piu' frasi note dette di fila: "res me, I'm down" -> ogni pezzo deve essere nel frasario
            clauses = [c for c in (normalize(c) for c in _CLAUSE_RE.split(text)) if c]
            clauses = [c for i, c in enumerate(clauses) if i == 0 or c != clauses[i - 1]]  # "push, push, push"
            if clauses and (len(clauses) > 1 or clauses[0] != normalize(text)):
                parts = [self._one(c, src, tgt) for c in clauses]
                if all(parts):
                    out = ", ".join(parts)
        if out is None:
            self.misses += 1
            return None
        self.hits += 1
        return out[0].upper() + out[1:]
