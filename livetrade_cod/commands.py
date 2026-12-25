"""Comandi a voce, detti nel tuo microfono: «Claude, traduci in inglese», «Claude, traduci in auto».

Il primo blocca la lingua in cui ti sentono i compagni finche' non dai un altro comando; «auto» torna alla scelta
fatta nell'interfaccia. Servono la parola chiave, il verbo e la lingua, vicini: parlare di Claude o di traduzioni
non fa scattare niente. La parola chiave si perdona se e' scritta male ("Cloud", "Clod"): cosi' la sente Whisper.
"""
from __future__ import annotations

import time

from rapidfuzz import fuzz

from .i18n import language_names
from .phrasebook import normalize

AUTO = "auto"
UNKNOWN = "?"          # parola chiave e verbo ci sono, la lingua no (o non ancora)
_WAKE = ("claude", "claudio", "cloud", "clod", "klaud", "kload", "клод", "клауд", "كلود")
_AUTO = {"auto", "automatico", "automatica", "automatic", "automatique", "automatisch", "automatycznie", "авто",
         "автоматически", "otomatik", "تلقائي"}
# lingua che parli -> verbo del comando (gia' normalizzato: minuscolo, senza accenti)
_VERBS = {"it": ("traduci", "traducimi"), "en": ("translate",), "es": ("traduce", "traducir"),
          "fr": ("traduis", "traduit", "traduire"), "de": ("ubersetze", "ubersetz"), "pt": ("traduz", "traduza"),
          "pl": ("przetłumacz", "tłumacz"), "ru": ("переведи", "переводи"), "nl": ("vertaal",), "tr": ("cevir",), "ar": ("ترجم", "ترجمي")}


def _best(word: str, names: dict[str, str]) -> str:
    """Lingua chiamata `word`, anche storpiata di una lettera; vuoto se non e' il nome di una lingua."""
    if word in names:
        return names[word]
    score, code = max(((fuzz.ratio(word, n), c) for n, c in names.items()), default=(0, ""))
    return code if score >= 83 and len(word) >= 5 else ""


class VoiceCommands:
    """Riconosce i comandi nel testo delle tue frasi. `act(lingua)` li esegue e restituisce cosa mostrare."""

    def __init__(self, own: str, act, wait_s: float = 5.0) -> None:
        self.act = act
        self.wait_s = wait_s                  # quanto si aspetta la lingua se la pausa ha spezzato il comando
        self.verbs = _VERBS.get(own, ()) + _VERBS["en"]
        self.names = {normalize(n): c for table in (language_names("en"), language_names(own)) for c, n in table.items()}
        self._until = 0.0

    def waiting(self) -> bool:
        return time.monotonic() < self._until

    def _language(self, words: list[str]) -> str:
        for w in words:
            if w in _AUTO:
                return AUTO
            code = _best(w, self.names)
            if code:
                return code
        return ""

    def parse(self, text: str) -> str:
        """Codice della lingua, AUTO, UNKNOWN; vuoto se la frase non e' un comando."""
        words = normalize(text).split()
        for i, word in enumerate(words):
            if len(word) < 4 or max(fuzz.ratio(word, w) for w in _WAKE) < 80:
                continue
            near = words[i + 1:i + 7]
            verb = next((k for k, w in enumerate(near[:4]) if any(fuzz.ratio(w, v) >= 85 for v in self.verbs)), -1)
            if verb >= 0:
                found = self._language(near[:verb] + near[verb + 1:])
                if found:
                    return found
                # Dopo il verbo c'e' altro discorso: "l'ho fatta con Claude, traduce quelli del team in tempo reale"
                return UNKNOWN if len(words) - (i + 1) - verb <= 3 else ""
        return ""

    def hear(self, text: str) -> str | None:
        """None: non e' un comando, la frase va trattata come le altre. Altrimenti il messaggio da mostrare."""
        found = self.parse(text)
        if not found and self.waiting():      # «Claude, traduci in…» [pausa] «…inglese»
            words = normalize(text).split()
            found = self._language(words) if len(words) <= 3 else ""
        if not found:
            return None
        self._until = time.monotonic() + self.wait_s if found == UNKNOWN else 0.0
        return self.act(found)
