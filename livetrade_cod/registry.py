"""Registro delle sessioni e sua analisi.

Ogni sessione scrive un file `registro/AAAA-MM-GG_HHMMSS.jsonl` che non viene mai sovrascritto:
una riga per frase, con originale, traduzione, confidenze e tempi. Solo testo, niente audio.

`python -m livetrade_cod analyze` legge tutti i file e produce:
- `registro/analisi.md`: tempi, frasi ripetute, traduzioni instabili o sospette, parole capite male;
- `registro/candidati.toml`: le frasi ripetute non ancora nel frasario, gia' nel formato del frasario,
  con la resa del traduttore automatico DA CORREGGERE A MANO prima di copiarle in `frasari/`.

Non e' addestramento di un modello: il programma "impara" perche' frasario e glossario crescono
con cio' che in partita si dice davvero.
"""
from __future__ import annotations

import collections
import json
import statistics
import threading
import time
from pathlib import Path

from rapidfuzz import fuzz

from . import __version__
from .events import Subtitle
from .phrasebook import Phrasebook, normalize

STAGES = ["vad_wait_ms", "queue_ms", "asr_ms", "mt_ms", "total_ms"]


class RegistrySink:
    """Sink della pipeline: aggiunge le frasi finali al file della sessione."""

    def __init__(self, directory: str, meta: dict, direction: str = "ascolto", _shared=None) -> None:
        self.direction = direction
        self._root = _shared or self
        if _shared is not None:
            self.path = _shared.path
            return
        Path(directory).mkdir(parents=True, exist_ok=True)
        self.path = Path(directory) / (time.strftime("%Y-%m-%d_%H%M%S") + ".jsonl")
        # Il file nasce alla prima frase: una sessione in cui nessuno ha parlato non lascia un file vuoto.
        self._f = None
        self._lock = threading.Lock()   # scrivono la pipeline e i thread della voce
        self._meta = {"meta": {"version": __version__, "started": time.strftime("%Y-%m-%dT%H:%M:%S"), **meta}}

    def for_direction(self, direction: str) -> "RegistrySink":
        """Stesso file, altra direzione (il tuo microfono)."""
        return RegistrySink("", {}, direction, _shared=self)

    def _write(self, obj: dict) -> None:
        root = self._root
        with root._lock:
            if root._f is None:
                root._f = open(root.path, "a", encoding="utf-8")
                root._f.write(json.dumps(root._meta, ensure_ascii=False) + "\n")
            root._f.write(json.dumps(obj, ensure_ascii=False) + "\n")
            root._f.flush()

    def voice(self, uid: int, outcome: str, ms: float | None = None) -> None:
        """Cosa ne ha fatto la voce di una frase: detta, in_ritardo, incerta, senza_voce, errore, e nel senso
        inverso voce_vera (passata con la tua voce invece che tradotta)."""
        self._write({"voce": {"dir": self.direction, "uid": uid, "esito": outcome,
                              **({"ms": round(ms)} if ms is not None else {})}})

    def emit(self, sub: Subtitle) -> None:
        if not sub.final or not sub.src_text:   # senza testo: tua frase passata senza essere riconosciuta
            return
        if sub.voice == "comando":   # non e' una frase detta ai compagni: fuori da analisi e condivisione
            self._write({"t": time.strftime("%H:%M:%S"), "comando": sub.src_text, "esito": sub.text})
            return
        self._write({
            "t": time.strftime("%H:%M:%S"), "dir": self.direction, "uid": sub.uid, "lang": sub.src_lang,
            **({"detected": [sub.detected, round(sub.detected_prob, 2)]} if sub.detected else {}),
            **({"speaker": sub.who} if sub.who else {}),
            "source": sub.src_text, "text": sub.text, "translated": sub.translated, "via": sub.via,
            **({"voice": sub.voice, **({"why": sub.why} if sub.why else {})} if sub.voice else {}),
            "timings": {k: round(v, 1) for k, v in sub.timings.items()},
            "words": [[w.text, round(w.prob, 3), w.status] for w in sub.words],
        })


# ---- analisi -----------------------------------------------------------------------------------

def load_records(directory: str) -> tuple[list[dict], int]:
    """Tutte le frasi di tutte le sessioni (anche i vecchi `sessione.jsonl`). Restituisce frasi e numero di file."""
    rows: list[dict] = []
    files = sorted(Path(directory).glob("*.jsonl")) if Path(directory).is_dir() else []
    contributions = sorted(Path(directory).glob("*.json")) if Path(directory).is_dir() else []
    for path in contributions:   # contributi scaricati dal servizio di raccolta: testo aggregato
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(data, dict) or data.get("formato") != "contributo-1":
            continue
        for p in data.get("phrases", []):
            row = {"dir": p.get("dir") or "ascolto", "lang": p.get("lang", ""), "source": p.get("source", ""),
                   "text": p.get("text", ""), "via": p.get("via", ""), "translated": p.get("via") in ("mt", "frasario"),
                   "target": data.get("target", ""), "timings": {},
                   "words": [["", p["conf"], "ok"]] if isinstance(p.get("conf"), (int, float)) else []}
            rows += [row] * max(1, int(p.get("count", 1)))
    for path in files:
        target = ""
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue   # riga troncata da una chiusura brusca
            if "meta" in obj:
                target = obj["meta"].get("target", "")
            elif "source" in obj:
                obj.setdefault("dir", "ascolto")
                obj.setdefault("via", "mt" if obj.get("translated") else "")
                obj["target"] = obj.get("target") or target
                rows.append(obj)
    return rows, len(files) + len(contributions)


def load_voice(directory: str) -> list[dict]:
    """Gli esiti della voce sintetica scritti nelle sessioni: [{"dir", "uid", "esito", "ms"?}]."""
    out: list[dict] = []
    for path in sorted(Path(directory).glob("*.jsonl")) if Path(directory).is_dir() else []:
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("voce"), dict):
                out.append(obj["voce"])
    return out


def _conf(row: dict) -> float:
    words = row.get("words") or []
    return sum(w[1] for w in words) / len(words) if words else 1.0


def _pct(vals: list[float], p: float) -> float:
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(round(p * (len(vals) - 1))))]


def _toml_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def analyze(directory: str, phrasebook: Phrasebook, default_target: str = "it", min_count: int = 2,
            top: int = 40) -> tuple[str, str]:
    """Restituisce (rapporto in Markdown, candidati per il frasario in TOML)."""
    rows, n_files = load_records(directory)
    if not rows:
        return f"Nessuna frase in `{directory}`. Gioca una sessione e riprova.\n", ""
    out = [f"# Analisi del registro ({time.strftime('%Y-%m-%d %H:%M')})", "",
           f"Sessioni: {n_files}. Frasi: {len(rows)}.", ""]

    by_lang = collections.Counter(r["lang"] for r in rows)
    by_via = collections.Counter(r["via"] or "non tradotta" for r in rows)
    out += ["## Conteggi", "",
            "- Per lingua riconosciuta: " + ", ".join(f"{l} {n}" for l, n in by_lang.most_common()),
            "- Per percorso: " + ", ".join(f"{v} {n}" for v, n in by_via.most_common()),
            "  (`frasario` = resa fissa senza traduttore; `mt` = traduttore automatico; `uguale` = era già"
            " nella lingua d'arrivo)", ""]

    out += ["## Tempi (ms)", "", "| stadio | mediana | p90 | max |", "|---|---|---|---|"]
    for stage in STAGES:
        vals = [r["timings"][stage] for r in rows if stage in r.get("timings", {})]
        if vals:
            out.append(f"| {stage} | {statistics.median(vals):.0f} | {_pct(vals, 0.9):.0f} | {max(vals):.0f} |")
    out.append("")

    # frasi ripetute: stessa frase normalizzata, stessa lingua e direzione
    groups: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in rows:
        key = normalize(r["source"])
        if key:
            groups[(r["dir"], r["lang"], r["target"] or default_target, key)].append(r)
    repeated = sorted(((k, g) for k, g in groups.items() if len(g) >= min_count), key=lambda kg: -len(kg[1]))

    out += [f"## Frasi ripetute (almeno {min_count} volte)", ""]
    candidates: list[str] = []
    if not repeated:
        out.append("Nessuna, per ora: servono più sessioni.")
    else:
        out += ["| volte | lingua | frase | rese viste | nel frasario |", "|---|---|---|---|---|"]
    for (direction, lang, target, key), group in repeated[:top]:
        renders = collections.Counter(g["text"] for g in group if g["translated"])
        known = phrasebook.contains(key, lang)
        shown = " / ".join(f"{t} ({n})" for t, n in renders.most_common(3)) or "(non tradotta)"
        out.append(f"| {len(group)} | {lang}→{target} | {group[0]['source']} | {shown} | {'sì' if known else 'no'} |")
        if not known and lang != target and renders:
            candidates += ["[[frase]]", f"{lang} = [{_toml_str(key)}]",
                           f"{target} = [{_toml_str(renders.most_common(1)[0][0])}]   # DA VERIFICARE: resa automatica,"
                           f" vista {len(group)} volte", ""]
    out.append("")

    unstable = [(k, g) for k, g in repeated if len({x["text"] for x in g if x["translated"]}) > 1]
    out += ["## Stessa frase, traduzioni diverse", ""]
    out += [f"- [{k[1]}] {g[0]['source']} → " + " | ".join(sorted({x['text'] for x in g if x['translated']}))
            for k, g in unstable[:top]] or ["Nessuna."]
    out.append("")

    same = [r for r in rows if r["via"] == "uguale" or (
        r["translated"] and r["via"] == "mt"
        and fuzz.ratio(normalize(r["source"]), normalize(r["text"])) >= 85 and len(r["source"].split()) >= 3)]
    out += ["## Lingua probabilmente sbagliata", "",
            f"{len(same)} frasi su {len(rows)}: la «traduzione» è quasi identica all'originale, cioè chi parlava"
            " usava già la lingua d'arrivo ma è stato preso per straniero.", ""]
    out += [f"- [{r['lang']}] {r['source']}" for r in same[:15]]
    out.append("")

    heard = collections.Counter((r["detected"][0], r["lang"]) for r in rows
                                if r.get("detected") and r["detected"][0] != r["lang"])
    out += ["## Lingua sentita diversa da quella usata", "",
            "Il riconoscitore ha sentito una lingua, il programma ne ha usata un'altra (fuori elenco, oppure testa a"
            " testa con la tua). Se una lingua torna spesso, aggiungila tra quelle dei compagni.", ""]
    out += [f"- sentita {a}, usata {b}: {n} frasi" for (a, b), n in heard.most_common(10)] or ["Nessuna."]
    out.append("")

    voice = load_voice(directory)
    if voice:
        by_outcome = collections.Counter(v.get("esito", "") for v in voice)
        delays = [v["ms"] for v in voice if v.get("esito") == "detta" and "ms" in v]
        out += ["## Voce sintetica", "",
                "- Esiti: " + ", ".join(f"{k} {n}" for k, n in by_outcome.most_common()),
                "  (`incerta` = riconosciuta con poca sicurezza, solo sottotitolo; `in_ritardo` = sarebbe partita"
                " troppo tardi; `senza_voce` = nessuna voce per quella lingua; `voce_vera` = tua frase non"
                " tradotta, passata con la tua voce)"]
        if delays:
            out.append(f"- Dalla fine del parlato all'inizio della voce: mediana {statistics.median(delays):.0f} ms,"
                       f" p90 {_pct(delays, 0.9):.0f} ms")
        out.append("")

    low = sorted((r for r in rows if _conf(r) < 0.4), key=_conf)
    out += ["## Frasi capite male (confidenza media sotto 0,4)", "",
            f"{len(low)} frasi su {len(rows)}. Se sono tante: audio sporco, volume basso o lingua fuori elenco.", ""]
    out += [f"- {_conf(r):.2f} [{r['lang']}] {r['source']} → {r['text']}" for r in low[:15]]
    out.append("")

    weak: dict[str, list[float]] = collections.defaultdict(list)
    for r in rows:
        for text, prob, _status in r.get("words") or []:
            w = normalize(text)
            if len(w) >= 4:
                weak[w].append(prob)
    weak_top = sorted(((w, p) for w, p in weak.items() if len(p) >= 3 and statistics.mean(p) < 0.5),
                      key=lambda wp: -len(wp[1]))[:top]
    out += ["## Parole ricorrenti a bassa confidenza", "",
            "Candidate per `hints` o `[aliases]` del glossario (se sono termini di gioco storpiati).", ""]
    out += [f"- {w}: {len(p)} volte, confidenza media {statistics.mean(p):.2f}" for w, p in weak_top] or ["Nessuna."]
    out.append("")

    head = ("# Candidati per il frasario, generati da `livetrade-cod analyze`.\n"
            "# La resa nella lingua d'arrivo viene dal traduttore automatico: correggila a mano,\n"
            "# poi copia i blocchi buoni in frasari/warzone.toml.\n\n")
    return "\n".join(out) + "\n", (head + "\n".join(candidates) + "\n") if candidates else ""


def export(directory: str, path: str, default_target: str = "it") -> int:
    """Scrive un file da condividere: solo testo aggregato, senza orari, tempi ne' numeri di frase."""
    rows, _ = load_records(directory)
    groups: dict[tuple, list[dict]] = collections.defaultdict(list)
    for r in rows:
        groups[(r["dir"], r["lang"], r["target"] or default_target, r["source"], r["text"], r["via"])].append(r)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"meta": {"version": __version__, "formato": "contributo-1"}}) + "\n")
        for (direction, lang, target, source, text, via), g in sorted(groups.items(), key=lambda kg: -len(kg[1])):
            f.write(json.dumps({"dir": direction, "lang": lang, "target": target, "source": source, "text": text,
                                "via": via, "count": len(g),
                                "conf": round(statistics.mean(_conf(x) for x in g), 2)}, ensure_ascii=False) + "\n")
    return len(groups)
