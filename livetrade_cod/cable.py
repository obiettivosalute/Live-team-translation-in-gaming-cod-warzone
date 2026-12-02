"""Linea audio dedicata: installazione di VB-CABLE su richiesta dell'utente.

Chi non ha un'uscita audio libera non puo' separare la chat vocale dall'audio del gioco, e senza un
microfono virtuale i compagni non possono sentire la voce tradotta. VB-CABLE (driver gratuito di
VB-Audio) risolve entrambe le cose: aggiunge l'uscita «CABLE Input» e l'ingresso «CABLE Output».

Un driver non si installa di nascosto: il programma lo scarica dal sito ufficiale solo quando l'utente
preme il pulsante, poi apre l'installatore di VB-Audio, e Windows chiede la conferma da amministratore.
Il driver non e' distribuito con questo progetto.
"""
from __future__ import annotations

import io
import re
import sys
import tempfile
import zipfile
from pathlib import Path

from .update import fetch

PAGE = "https://vb-audio.com/Cable/"
_PACK_RE = re.compile(r"https://download\.vb-audio\.com/Download_CABLE/VBCABLE_Driver_Pack(\d+)\.zip")
SETUP = "VBCABLE_Setup_x64.exe"


def has_cable(outputs: list[str]) -> bool:
    """Vero se tra le uscite audio c'e' gia' il cavo virtuale."""
    return any("cable input" in name.lower() for name in outputs)


def find_url(get=fetch) -> str:
    """Indirizzo del pacchetto piu' recente, letto dalla pagina ufficiale (il numero cambia a ogni versione)."""
    packs = _PACK_RE.findall(get(PAGE).decode("utf-8", "replace"))
    if not packs:
        raise RuntimeError("pacchetto VB-CABLE non trovato sulla pagina ufficiale")
    return f"https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack{max(packs, key=int)}.zip"


def download(dest: str | None = None, get=fetch) -> Path:
    """Scarica ed estrae il pacchetto. Restituisce il percorso dell'installatore."""
    base = Path(dest or tempfile.mkdtemp(prefix="vbcable-")).resolve()
    base.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(get(find_url(get), 120.0))) as z:
        for item in z.infolist():
            target = (base / item.filename).resolve()
            if item.is_dir() or base not in target.parents:   # percorsi che escono dalla cartella: mai
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(item))
    setup = base / SETUP
    if not setup.is_file():
        raise RuntimeError(f"{SETUP} non trovato nel pacchetto")
    return setup


def launch(setup: Path) -> None:
    """Apre l'installatore con i diritti di amministratore (Windows mostra la sua richiesta di conferma)."""
    if sys.platform != "win32":
        raise RuntimeError("VB-CABLE si installa solo su Windows")
    import ctypes

    done = ctypes.windll.shell32.ShellExecuteW(None, "runas", str(setup), None, str(setup.parent), 1)
    if done <= 32:   # 5 = conferma rifiutata
        raise RuntimeError("installatore non avviato (conferma di Windows rifiutata?)")
