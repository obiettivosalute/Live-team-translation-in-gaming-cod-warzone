"""Aggiornamenti: il programma controlla se sul repository pubblico c'e' una versione piu' recente.

Due cose distinte:
- **dati** (frasario e glossario): file di testo, scaricati da soli quando cambiano. E' cosi' che le
  correzioni alle traduzioni raccolte da tutti arrivano a ognuno senza reinstallare niente;
- **programma**: mai aggiornato da solo. L'interfaccia avvisa, l'utente preme «Aggiorna».

Si scarica soltanto dal repository del progetto, in HTTPS. I dati dell'utente (registro, impostazioni,
config.toml, frasario personale) non vengono toccati.
"""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tomllib
import urllib.request
import zipfile
from pathlib import Path

from . import __version__
from .i18n import t as tr

REPO = "obiettivosalute/Live-team-translation-in-gaming-cod-warzone"
RAW = f"https://raw.githubusercontent.com/{REPO}/main/"
ZIP = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
DATA_FILES = ["frasari/warzone.toml", "glossaries/warzone.toml"]
DATA_MARK = ".versione-dati"
# Mai sovrascritti da un aggiornamento: sono dell'utente.
KEEP = ("config.toml", "impostazioni.json", "frasari/personale.toml", DATA_MARK)
# File che il progetto distribuiva e non distribuisce piu': un aggiornamento li toglie.
OBSOLETE = ("livetrade-cod.bat", "prova-traduttore-madlad.bat", "prova-voce-1-file.bat", "prova-voce-2-partita-es-it.bat",
            "prova-voce-2-partita-spagnolo.bat", "prova-voce-2-partita.bat", "prova-voce-2b-partita-con-originale.bat",
            "prova-voce-2c-partita-leggero.bat", "prova-voce-3-microfono.bat", "prova-voce-separata.bat")
KEEP_DIRS = ("registro/", "contributi/", ".venv/", ".git/")


def fetch(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"livetrade-cod/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def parse_version(text: str) -> tuple[int, ...]:
    return tuple(int(p) for p in text.strip().split(".") if p.isdigit())


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


def check(get=fetch) -> dict | None:
    """Cosa c'e' sul repository: {"version", "data_version", "notes"}. None se non raggiungibile."""
    try:
        info = json.loads(get(RAW + "version.json"))
        return info if isinstance(info, dict) and "version" in info else None
    except Exception:
        return None


def update_data(info: dict, root: str = ".", get=fetch) -> list[str]:
    """Scarica frasario e glossario se sul repository sono piu' recenti. Restituisce i file aggiornati."""
    base = Path(root)
    mark = base / DATA_MARK
    remote = str(info.get("data_version", ""))
    if not remote or (mark.is_file() and mark.read_text(encoding="utf-8").strip() == remote):
        return []
    changed = []
    for name in DATA_FILES:
        data = get(RAW + name)
        tomllib.loads(data.decode("utf-8"))        # un file rotto non deve sostituire quello buono
        target = base / name
        if not target.is_file() or target.read_bytes().replace(b"\r\n", b"\n") != data.replace(b"\r\n", b"\n"):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            changed.append(name)
    mark.write_text(remote, encoding="utf-8")
    return changed


def _kept(name: str) -> bool:
    return name in KEEP or name.startswith(KEEP_DIRS)


def extract(archive: bytes, root: str = ".") -> int:
    """Copia i file dell'archivio del repository sopra la cartella del programma. Restituisce quanti."""
    base = Path(root).resolve()
    count = 0
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for item in z.infolist():
            name = item.filename.split("/", 1)[1] if "/" in item.filename else ""   # via la cartella di testa
            if not name or item.is_dir() or _kept(name):
                continue
            target = (base / name).resolve()
            if base not in target.parents:          # percorsi che escono dalla cartella: mai
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(item))
            count += 1
    return count


def remove_obsolete(root: str = ".") -> int:
    """Toglie i file che il progetto non distribuisce piu'. Solo nomi dell'elenco, solo nella cartella del programma."""
    count = 0
    for name in OBSOLETE:
        path = Path(root) / name
        if path.is_file():
            path.unlink()
            count += 1
    return count


UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\livetrade-cod"


def register_version(root: str = ".") -> bool:
    """Dopo un aggiornamento: se il programma e' stato installato con il programma di installazione, porta la
    versione mostrata tra le app di Windows a quella nuova. Niente da fare (False) negli altri casi."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        version = str(json.loads((Path(root) / "version.json").read_text(encoding="utf-8"))["version"])
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
            where = str(winreg.QueryValueEx(key, "InstallLocation")[0])
            if Path(where).resolve() != Path(root).resolve():
                return False       # la voce riguarda un'altra copia del programma
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
        return True
    except (OSError, ValueError, KeyError):
        return False


LAUNCHER = "Avvia livetrade-cod.exe"


def rebuild_launcher(root: str = ".", run=subprocess.run) -> bool:
    """Ricompila il programma di avvio, se c'e': la sua icona e' dentro l'eseguibile, e senza questo passo
    dopo un aggiornamento resterebbe quella vecchia. Stesso comando di install.bat."""
    base = Path(root)
    csc = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    source, icon = base / "launcher" / "Avvia.cs", base / "launcher" / "livetrade-cod.ico"
    if sys.platform != "win32" or not (base / LAUNCHER).is_file() or not (csc.is_file() and source.is_file() and icon.is_file()):
        return False
    try:
        done = run([str(csc), "/nologo", "/target:winexe", "/optimize", f"/win32icon:{icon}",
                    "/r:System.Windows.Forms.dll", f"/out:{base / LAUNCHER}", str(source)], capture_output=True, text=True)
        return done.returncode == 0
    except OSError:
        return False


def update_program(root: str = ".", get=fetch, run=subprocess.run) -> str:
    """Porta il programma all'ultima versione. Restituisce una riga che dice cosa e' stato fatto, nella lingua
    dell'interfaccia: finisce dentro il messaggio «Aggiornamento completato»."""
    base = Path(root)
    if (base / ".git").is_dir():     # cartella di sviluppo: si lascia fare a git, senza sovrascrivere il lavoro in corso
        done = run(["git", "-C", str(base), "pull", "--ff-only"], capture_output=True, text=True)
        if done.returncode != 0:
            raise RuntimeError(tr("git pull non riuscito: {error}", error=(done.stderr or done.stdout).strip()[-300:]))
        what = tr("aggiornato con git pull")
    else:
        what = tr("{n} file aggiornati", n=extract(get(ZIP, 120.0), root))
        remove_obsolete(root)
    reqs = [str(base / r) for r in ("requirements.txt", "requirements-parakeet.txt") if (base / r).is_file()]
    if reqs:
        args = [sys.executable.replace("pythonw.exe", "python.exe"), "-m", "pip", "install", "-q"]
        for r in reqs:
            args += ["-r", r]
        done = run(args, capture_output=True, text=True)
        if done.returncode != 0:
            what += tr("; ATTENZIONE: installazione delle dipendenze non riuscita, rilancia install.bat")
    register_version(root)
    rebuild_launcher(root, run)
    return what
