"""Scelta del dispositivo di calcolo e caricamento delle librerie NVIDIA su Windows."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def add_nvidia_dll_dirs() -> list[str]:
    """Su Windows rende visibili le DLL di cuBLAS/cuDNN installate con pip (pacchetti nvidia-*-cu12)."""
    added: list[str] = []
    if sys.platform != "win32":
        return added
    for base in map(Path, sys.path):
        nvidia = base / "nvidia"
        if not nvidia.is_dir():
            continue
        for bin_dir in nvidia.glob("*/bin"):
            try:
                os.add_dll_directory(str(bin_dir))
                os.environ["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
                added.append(str(bin_dir))
            except OSError:
                pass
    return added


_PRIORITY = {"above_normal": 0x00008000, "high": 0x00000080}   # classi di priorita' di Windows


def favor_process(priority: str = "normal") -> list[str]:
    """Windows: chiede di non trattare il programma come un'attivita' in sottofondo.

    Con il gioco in primo piano questa finestra e' ridotta a icona o coperta, e Windows puo' mandare i suoi
    thread sui core "efficienti" dei processori ibridi o rallentarli per risparmiare energia. Misurato su un
    i9-12900KF: sui core efficienti il riconoscimento su CPU dura 2,2-2,8 volte di piu' (frase di 1 s: 182 ms
    contro 81). Spegnere il rallentamento (`ProcessPowerThrottling`) e' il modo previsto da Windows per dire
    "qui i tempi contano" e non toglie niente al gioco. `priority` alza anche la classe di priorita'
    (above_normal, high): quella si' toglie tempo al gioco quando i core sono tutti occupati, quindi e' a scelta.
    Restituisce cio' che e' stato ottenuto; fuori da Windows, o su un Windows che non lo prevede, niente."""
    done: list[str] = []
    if sys.platform != "win32":
        return done
    import ctypes
    from ctypes import wintypes

    class _Throttling(ctypes.Structure):   # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [("version", ctypes.c_ulong), ("control", ctypes.c_ulong), ("state", ctypes.c_ulong)]

    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        me = kernel32.GetCurrentProcess()
        kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel32.SetProcessInformation.restype = wintypes.BOOL
        state = _Throttling(1, 0x1, 0)   # velocita' di esecuzione sotto il nostro controllo, e mai ridotta
        if kernel32.SetProcessInformation(me, 4, ctypes.byref(state), ctypes.sizeof(state)):   # 4 = ProcessPowerThrottling
            done.append("qos")
        if priority in _PRIORITY:
            kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            kernel32.SetPriorityClass.restype = wintypes.BOOL
            if kernel32.SetPriorityClass(me, _PRIORITY[priority]):
                done.append(priority)
    except (AttributeError, OSError):   # Windows troppo vecchio: si va avanti come prima
        pass
    return done


def resolve_device(device: str, compute_type: str) -> tuple[str, str]:
    import ctranslate2

    if device == "auto":
        try:
            device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
        except Exception:
            device = "cpu"
    if compute_type == "auto":
        compute_type = "int8_float16" if device == "cuda" else "int8"
    return device, compute_type
