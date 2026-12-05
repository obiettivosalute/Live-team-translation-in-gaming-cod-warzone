"""Barra delle applicazioni di Windows: il programma si presenta con il suo nome e la sua icona.

L'interfaccia gira dentro `pythonw.exe`, e senza indicazioni Windows la tratta come «Python»: icona di
Python sulla barra, e fissandola resterebbe un collegamento a Python e basta. Due rimedi, solo API di Windows:
- un'identita' propria per il processo (AppUserModelID): la barra usa l'icona della finestra;
- sulla finestra, il comando e l'icona da usare se la si fissa alla barra («Aggiungi alla barra»).

Fuori da Windows, o se qualcosa non riesce, non succede niente: e' solo estetica.
"""
from __future__ import annotations

import ctypes
import sys
import uuid
from pathlib import Path

APP_ID = "obiettivosalute.livetrade-cod"
LAUNCHER = "Avvia livetrade-cod.exe"
ICON = Path("launcher") / "livetrade-cod.ico"

_FMTID = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"      # System.AppUserModel.*
_PID_RELAUNCH_COMMAND, _PID_RELAUNCH_ICON, _PID_RELAUNCH_NAME, _PID_ID = 2, 3, 4, 5
_IID_PROPERTY_STORE = "{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}"
_VT_LPWSTR = 31


class _Guid(ctypes.Structure):
    _fields_ = [("data", ctypes.c_ubyte * 16)]

    @classmethod
    def of(cls, text: str) -> "_Guid":
        return cls((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _Key(ctypes.Structure):
    _fields_ = [("fmtid", _Guid), ("pid", ctypes.c_ulong)]


class _Variant(ctypes.Structure):      # PROPVARIANT, per il solo caso della stringa
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("text", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


def set_app_id(app_id: str = APP_ID) -> bool:
    """Da chiamare prima di aprire finestre."""
    if sys.platform != "win32":
        return False
    try:
        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id)) == 0
    except Exception:
        return False


def relaunch_values(root: str = ".") -> dict[int, str] | None:
    """Cosa scrivere sulla finestra: identita', comando e icona per quando viene fissata alla barra.
    None se manca il programma di avvio: senza, non c'e' un comando che riapra il programma da solo."""
    base = Path(root).resolve()
    launcher, icon = base / LAUNCHER, base / ICON
    if not launcher.is_file():
        return None
    values = {_PID_ID: APP_ID, _PID_RELAUNCH_COMMAND: f'"{launcher}"', _PID_RELAUNCH_NAME: "livetrade-cod"}
    if icon.is_file():
        values[_PID_RELAUNCH_ICON] = f"{icon},0"
    return values


def _store(hwnd: int):
    store = ctypes.c_void_p()
    get = ctypes.windll.shell32.SHGetPropertyStoreForWindow
    get.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Guid), ctypes.POINTER(ctypes.c_void_p)]
    get.restype = ctypes.c_long
    if get(hwnd, ctypes.byref(_Guid.of(_IID_PROPERTY_STORE)), ctypes.byref(store)) != 0 or not store:
        return None, None
    table = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    return store, table       # table: QueryInterface, AddRef, Release, GetCount, GetAt, GetValue, SetValue, Commit


def set_relaunch(hwnd: int, values: dict[int, str] | None) -> bool:
    """Scrive i valori sulla finestra. L'identita' va scritta per ultima: e' lei che li rende validi."""
    if sys.platform != "win32" or not values:
        return False
    try:
        store, table = _store(hwnd)
        if store is None:
            return False
        proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_Key), ctypes.POINTER(_Variant))
        set_value = proto(table[6])
        ok = True
        for pid in sorted(values, key=lambda p: p == _PID_ID):
            key, var = _Key(_Guid.of(_FMTID), pid), _Variant(_VT_LPWSTR, 0, 0, 0, values[pid], None)
            ok = set_value(store, ctypes.byref(key), ctypes.byref(var)) == 0 and ok
        ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)(table[7])(store)       # Commit
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(store)      # Release
        return ok
    except Exception:
        return False


def read_relaunch(hwnd: int) -> dict[int, str]:
    """Rilegge i valori dalla finestra (serve alle prove)."""
    out: dict[int, str] = {}
    if sys.platform != "win32":
        return out
    store, table = _store(hwnd)
    if store is None:
        return out
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_Key), ctypes.POINTER(_Variant))
    get_value = proto(table[5])
    clear = ctypes.windll.ole32.PropVariantClear
    clear.argtypes = [ctypes.POINTER(_Variant)]
    for pid in (_PID_RELAUNCH_COMMAND, _PID_RELAUNCH_ICON, _PID_RELAUNCH_NAME, _PID_ID):
        var = _Variant()
        if get_value(store, ctypes.byref(_Key(_Guid.of(_FMTID), pid)), ctypes.byref(var)) == 0 and var.vt == _VT_LPWSTR:
            out[pid] = var.text or ""
        clear(ctypes.byref(var))
    ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(table[2])(store)
    return out
