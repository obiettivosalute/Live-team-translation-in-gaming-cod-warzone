"""Invio facoltativo delle frasi di una sessione a chi mantiene il progetto.

Spento finche' l'utente non mette la spunta E non esiste un indirizzo di raccolta (`share_url`).
Parte solo testo aggregato: frase originale, traduzione, lingue, quante volte, confidenza media.
Niente audio, orari, nomi dei dispositivi, nomi utente o identificativi del PC.
"""
from __future__ import annotations

import collections
import json
import statistics
import urllib.request
from pathlib import Path

from . import __version__


def build_payload(session_file: str) -> dict:
    """Cio' che verrebbe inviato per una sessione. E' anche cio' che l'interfaccia mostra in anteprima."""
    target, languages = "", []
    groups: dict[tuple, list[float]] = collections.defaultdict(list)
    for line in Path(session_file).read_text(encoding="utf-8").splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if "meta" in obj:
            target, languages = obj["meta"].get("target", ""), obj["meta"].get("languages", [])
        elif "source" in obj:
            words = obj.get("words") or []
            conf = sum(w[1] for w in words) / len(words) if words else 1.0
            key = (obj.get("dir", "ascolto"), obj["lang"], obj["source"], obj["text"], obj.get("via", ""))
            groups[key].append(conf)
    phrases = [{"dir": d, "lang": lang, "source": src, "text": text, "via": via, "count": len(c),
                "conf": round(statistics.mean(c), 2)} for (d, lang, src, text, via), c in groups.items()]
    return {"formato": "contributo-1", "version": __version__, "target": target, "languages": languages,
            "phrases": phrases}


def send(session_file: str, url: str, timeout: float = 15.0) -> int:
    """Invia la sessione. Restituisce il numero di frasi inviate; solleva un'eccezione se non riesce."""
    if not url.lower().startswith("https://"):
        raise ValueError("L'indirizzo di raccolta deve essere https://")
    payload = build_payload(session_file)
    if not payload["phrases"]:
        return 0
    req = urllib.request.Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                                 headers={"Content-Type": "application/json", "User-Agent": f"livetrad/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        if resp.status >= 300:
            raise OSError(f"risposta {resp.status}")
    return len(payload["phrases"])
