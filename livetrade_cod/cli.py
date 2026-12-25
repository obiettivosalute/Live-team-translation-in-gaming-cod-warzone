"""Riga di comando: devices, run, doctor, analyze."""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import time

from . import __version__
from . import i18n
from .config import SAMPLE_RATE, Config, load_config
from .i18n import t as tr
from .runtime import add_nvidia_dll_dirs, favor_process


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="livetrade-cod", description="Sottotitoli tradotti in tempo reale per la chat vocale di gioco.")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("devices", help="Elenca i dispositivi audio catturabili")
    sub.add_parser("doctor", help="Controlla GPU, librerie e modelli")
    sub.add_parser("gui", help="Apre l'interfaccia grafica")
    an = sub.add_parser("analyze", help="Analizza il registro delle sessioni: frasi ripetute, errori, tempi")
    an.add_argument("--config", help="File TOML di configurazione")
    an.add_argument("--dir", help="Cartella del registro (predefinita: registro)")
    an.add_argument("--min-count", type=int, default=2, help="Ripetizioni minime per contare come frase ricorrente")
    an.add_argument("--export", help="Scrive un file aggregato e senza orari, da condividere per migliorare il frasario")
    co = sub.add_parser("contributions", help="Per chi gestisce la raccolta: scarica i contributi ricevuti")
    co.add_argument("--url", required=True, help="Indirizzo del servizio di raccolta")
    co.add_argument("--out", default="contributi", help="Cartella dove salvarli")
    co.add_argument("--delete", action="store_true", help="Cancellali dal servizio dopo averli scaricati")
    r = sub.add_parser("run", help="Avvia cattura, traduzione e sottotitoli")
    r.add_argument("--config", help="File TOML di configurazione")
    r.add_argument("--device", help="Indice o parte del nome del dispositivo audio")
    r.add_argument("--file", nargs="+", help="File audio da usare al posto di un dispositivo (prova)")
    r.add_argument("--fast", action="store_true", help="Con --file: non aspetta il tempo reale")
    r.add_argument("--languages", help="Lingue attese nel party, separate da virgola (es. en,es)")
    r.add_argument("--target", help="Lingua dei sottotitoli (es. it)")
    r.add_argument("--model", help="Modello Whisper (es. large-v3-turbo, small)")
    r.add_argument("--asr", choices=["whisper", "parakeet"],
                   help="Riconoscitore: whisper (GPU, predefinito) oppure parakeet (leggero, su CPU, GPU libera)")
    r.add_argument("--compute", help="cuda oppure cpu")
    r.add_argument("--silence-ms", type=int, help="Silenzio che chiude la frase")
    r.add_argument("--partials-ms", type=int, help="Intervallo delle ipotesi parziali (0 = spente)")
    r.add_argument("--glossary", help="File del glossario")
    r.add_argument("--phrasebook", help="File del frasario (frasi di gioco con resa fissa)")
    r.add_argument("--translate-compute", help="Dove gira il traduttore: cpu (predefinito) oppure cuda")
    r.add_argument("--speculative-ms", type=int, help="Silenzio dopo cui parte il riconoscimento anticipato (0 = spento)")
    r.add_argument("--mode", choices=["frase", "flusso"],
                   help="frase = traduce a frase finita (predefinito) | flusso = traduce a pezzi mentre uno parla")
    r.add_argument("--no-early-phrasebook", action="store_true",
                   help="Le frasi del frasario aspettano la fine della frase come le altre")
    r.add_argument("--no-prewarm", action="store_true", help="Non preparare all'avvio le voci del frasario")
    r.add_argument("--no-registry", action="store_true", help="Non salvare le frasi nel registro")
    r.add_argument("--show-source", action="store_true", help="Nei sottotitoli mostra anche la frase originale")
    r.add_argument("--stop-on-stdin", action="store_true",
                   help="Si ferma quando riceve una riga (o la chiusura) sullo standard input: usato dall'interfaccia")
    r.add_argument("--no-overlay", action="store_true", help="Solo console")
    r.add_argument("--show-latency", action="store_true", help="Mostra i millisecondi nell'overlay")
    r.add_argument("--jsonl", help="Salva le frasi in un file JSONL")
    r.add_argument("--speak", action="store_true", help="Di' la traduzione ad alta voce (voce sintetica)")
    r.add_argument("--speak-device", help="Uscita su cui suona la voce (indice o parte del nome)")
    r.add_argument("--speak-wav", help="Prova: scrive la voce in un file WAV invece di riprodurla")
    r.add_argument("--speak-compute", help="Dove gira la sintesi: cpu, cuda, auto")
    r.add_argument("--speak-speed", type=float, help="Velocita' della voce (1.0 = normale)")
    r.add_argument("--speakers", action="store_true",
                   help="Riconosce chi parla dall'impronta della voce: una lettera e una voce sintetica per ogni compagno")
    r.add_argument("--passthrough", action="store_true",
                   help="Fa sentire anche la voce originale in diretta sull'uscita della voce")
    r.add_argument("--mic", help="Senso inverso: tuo microfono (indice o parte del nome)")
    r.add_argument("--mic-file", nargs="+", help="Prova del senso inverso con file audio al posto del microfono")
    r.add_argument("--mic-language", help="Senso inverso: la lingua che parli tu (predefinita: it)")
    r.add_argument("--mic-target", help="Senso inverso: lingua in cui ti sentono i compagni (es. en)")
    r.add_argument("--mic-output", help="Senso inverso: uscita che fa da microfono virtuale (es. CABLE Input)")
    r.add_argument("--mic-direct", action="store_true",
                   help="Con --mic-target auto: se l'ultimo compagno parla la tua lingua passa la tua voce vera, non tradotta")
    r.add_argument("--no-mic-fallback", action="store_true",
                   help="Senso inverso: una tua frase non tradotta resta muta invece di passare con la tua voce vera")
    r.add_argument("--no-own-subtitles", action="store_true",
                   help="Senso inverso: non mostrare nei sottotitoli come ti sentono i compagni")
    r.add_argument("--mic-wav", help="Prova: scrive la tua voce tradotta in un file WAV")
    r.add_argument("--mic-only", action="store_true", help="Solo senso inverso: non ascolta la chat")
    return p


def _apply_args(cfg: Config, a: argparse.Namespace) -> Config:
    if a.device is not None:
        cfg.audio.device = a.device
    if a.languages:
        cfg.asr.languages = [x.strip().lower() for x in a.languages.split(",") if x.strip()]
    if a.target:
        cfg.translate.target = a.target.lower()
    if a.model:
        cfg.asr.model = a.model
    if a.asr:
        cfg.asr.backend = a.asr
    if a.compute:
        cfg.asr.device = a.compute
        if a.compute == "cpu":
            cfg.translate.device = "cpu"
    if a.translate_compute:
        cfg.translate.device = a.translate_compute
    if a.phrasebook:
        cfg.translate.phrasebook = a.phrasebook
    if a.speculative_ms is not None:
        cfg.vad.speculative_ms = a.speculative_ms
    if a.no_registry:
        cfg.registry_dir = ""
    if a.mode:
        cfg.stream.enabled = a.mode == "flusso"
    if a.no_early_phrasebook:
        cfg.vad.early_phrasebook = False
    if a.no_prewarm:
        cfg.speech.prewarm_phrasebook = False
    if a.silence_ms is not None:
        cfg.vad.end_silence_ms = a.silence_ms
    if a.partials_ms is not None:
        cfg.vad.partial_interval_ms = a.partials_ms
    if a.glossary:
        cfg.repair.glossary = a.glossary
    if a.no_overlay:
        cfg.overlay.enabled = False
    if a.show_latency:
        cfg.overlay.show_latency = True
    if a.show_source:
        cfg.overlay.show_source = True
    if a.speakers:
        cfg.speakers.enabled = True
    sp = cfg.speech
    if a.speak or a.speak_wav:
        sp.enabled = True
    if a.passthrough:
        sp.passthrough = True
    if a.speak_device is not None:
        sp.device = a.speak_device
    if a.speak_compute:
        sp.compute = a.speak_compute
    if a.speak_speed:
        sp.speed = a.speak_speed
    if a.mic is not None:
        sp.mic = a.mic
    if a.mic_language:
        sp.mic_language = a.mic_language.lower()
    if a.mic_target:
        sp.mic_target = a.mic_target.lower()
    if a.mic_output is not None:
        sp.mic_output = a.mic_output
    if a.mic_direct:
        sp.mic_direct = True
    if a.no_mic_fallback:
        sp.mic_fallback = False
    if a.no_own_subtitles:
        cfg.overlay.own = False
    return cfg


def cmd_devices() -> int:
    from .audio import list_devices

    print("Indice  Tipo       Nome")
    for d in list_devices():
        kind = "loopback" if d["loopback"] else "ingresso"
        mark = "  <- uscita predefinita" if d["default_output"] else ""
        print(f"{d['index']:>5}   {kind:<9}  {d['name']}{mark}")
    print("\n'loopback' = cio' che esce da quel dispositivo; 'ingresso' = microfoni e 'CABLE Output'.")
    from .speech import list_outputs

    print("\nUscite per la voce sintetica (--speak-device, --mic-output):")
    print("Indice  Nome")
    for d in list_outputs():
        print(f"{d['index']:>5}   {d['name']}{'  <- uscita predefinita' if d['default'] else ''}")
    return 0


def cmd_doctor() -> int:
    import ctranslate2

    print(f"livetrade-cod {__version__} | Python {sys.version.split()[0]} | {sys.platform}")
    print(f"DLL NVIDIA trovate: {add_nvidia_dll_dirs() or 'nessuna (normale fuori da Windows o senza pacchetti nvidia-*)'}")
    try:
        n = ctranslate2.get_cuda_device_count()
    except Exception as exc:
        n = 0
        print(f"CUDA: errore {exc}")
    print(f"GPU CUDA viste da CTranslate2: {n}")
    if n:
        print(f"Tipi di calcolo su GPU: {sorted(ctranslate2.get_supported_compute_types('cuda'))}")
    print(f"Tipi di calcolo su CPU: {sorted(ctranslate2.get_supported_compute_types('cpu'))}")
    try:
        from .vad import SileroFrameVad
        SileroFrameVad()
        print("VAD Silero: ok")
    except Exception as exc:
        print(f"VAD Silero: NON disponibile ({exc})")
    try:
        from .audio import list_devices
        print(f"Dispositivi audio: {len(list_devices())}")
    except Exception as exc:
        print(f"Dispositivi audio: errore ({exc})")
    if n:
        print("Prova di caricamento su GPU (modello tiny)...")
        try:
            import numpy as np
            from faster_whisper import WhisperModel
            m = WhisperModel("tiny", device="cuda", compute_type="int8_float16")
            list(m.transcribe(np.zeros(16000, dtype="float32"), language="en")[0])
            print("GPU: ok")
        except Exception as exc:
            print(f"GPU: ERRORE ({exc}). Vedi README, sezione GPU.")
    return 0


def cmd_analyze(a: argparse.Namespace) -> int:
    from pathlib import Path

    from .phrasebook import Phrasebook
    from .registry import analyze, export

    cfg = load_config(a.config)
    directory = a.dir or cfg.registry_dir or "registro"
    if a.export:
        n = export(directory, a.export, cfg.translate.target)
        print(f"{n} frasi distinte scritte in {os.path.abspath(a.export)} (solo testo, senza orari).")
        return 0
    report, candidates = analyze(directory, Phrasebook.load(cfg.translate.phrasebook), cfg.translate.target, a.min_count)
    sys.stdout.buffer.write(report.encode(sys.stdout.encoding or "utf-8", "replace"))
    if Path(directory).is_dir():
        Path(directory, "analisi.md").write_text(report, encoding="utf-8")
        print(f"Rapporto salvato in {os.path.abspath(os.path.join(directory, 'analisi.md'))}")
        if candidates:
            Path(directory, "candidati.toml").write_text(candidates, encoding="utf-8")
            print(f"Candidati per il frasario in {os.path.abspath(os.path.join(directory, 'candidati.toml'))}")
    return 0


def cmd_run(a: argparse.Namespace) -> int:
    cfg = _apply_args(load_config(a.config), a)
    i18n.set_language(cfg.translate.target)   # i messaggi escono nella lingua dell'utente
    for stream in (sys.stdout, sys.stderr):   # un terminale che non sa scrivere una lettera non deve fermare tutto
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    add_nvidia_dll_dirs()
    favor_process(cfg.priority)   # con il gioco in primo piano non siamo "in sottofondo": i tempi contano
    from .audio import DeviceSource, FileSource
    from .pipeline import Engine, Pipeline
    from .sinks import ConsoleSink, JsonlSink
    from .timing import TimingLog

    name = cfg.asr.parakeet_model if cfg.asr.backend == "parakeet" else cfg.asr.model
    print(tr("Carico i modelli ({name}; lingue {langs} -> {target})...", name=name, langs=", ".join(cfg.asr.languages),
             target=cfg.translate.target), flush=True)
    t0 = time.perf_counter()
    engine = Engine(cfg)
    engine.warmup()
    print(tr("Modelli pronti in {s} s: riconoscimento su {dev} ({ct}), traduttore su {mt}, frasario {n} frasi.",
             s=f"{time.perf_counter() - t0:.1f}", dev=engine.recognizer.device, ct=engine.recognizer.compute_type,
             mt=engine.translator.device, n=len(engine.phrasebook)), flush=True)
    for src in cfg.asr.languages:
        if not engine.translator.can_translate(src, cfg.translate.target):
            print(tr("ATTENZIONE: nessun modello per {src}->{target}: quella lingua resta non tradotta.",
                     src=src, target=cfg.translate.target))

    source = None
    if not a.mic_only:
        source = FileSource(a.file, realtime=not a.fast, block_ms=cfg.audio.block_ms) if a.file \
            else DeviceSource(cfg.audio.device, cfg.audio.block_ms)
        print(tr("Sorgente audio: {name}", name=source.name), flush=True)
    timing = TimingLog(cfg.timings_csv or None)
    sinks = [ConsoleSink(show_partials=not cfg.overlay.enabled and cfg.vad.partial_interval_ms > 0)]
    if a.jsonl or cfg.session_log:
        sinks.append(JsonlSink(a.jsonl or cfg.session_log))
    registry = None
    if cfg.registry_dir:
        from .registry import RegistrySink

        registry = RegistrySink(cfg.registry_dir, {
            "target": cfg.translate.target, "languages": cfg.asr.languages, "model": cfg.asr.parakeet_model if cfg.asr.backend == "parakeet" else cfg.asr.model,
            "backend": cfg.translate.backend, "end_silence_ms": cfg.vad.end_silence_ms,
            "speculative_ms": cfg.vad.speculative_ms, "mode": "flusso" if cfg.stream.enabled else "frase"})
        sinks.append(registry)
        print(tr("Registro della sessione: {path}", path=registry.path), flush=True)
        if a.stop_on_stdin:   # riga di servizio per l'interfaccia, uguale in ogni lingua
            print(f"@@registry {registry.path}", flush=True)

    sp = cfg.speech
    mic_on = bool(sp.mic or a.mic_file)
    listen_on = not a.mic_only
    if a.mic_only and not mic_on:
        raise SystemExit("--mic-only richiede --mic oppure --mic-file.")
    speech_sinks = []
    book = None
    if cfg.speakers.enabled and listen_on:
        try:
            from .speakers import SpeakerBook, SpeakerEmbedder

            book = SpeakerBook(cfg.speakers, SpeakerEmbedder(cfg.speakers))
            print(tr("Riconoscimento di chi parla attivo: ogni compagno ha una lettera (A, B, C…) e una voce sua."), flush=True)
        except Exception as exc:   # modello non scaricabile: si va avanti senza, come prima
            print(tr("ATTENZIONE: riconoscimento di chi parla non disponibile ({error}): una voce sola per tutti.",
                     error=repr(exc)), flush=True)
    synth = None
    voice_langs: list[str] = []   # lingue in cui la voce sintetica parlera': per preparare le frasi del frasario
    if sp.enabled or mic_on:
        from .speech import DeviceOutput, GatedSource, SpeechSink, WavOutput, engine_for_languages
        from .tts import Synthesizer

        t0 = time.perf_counter()
        synth = Synthesizer(sp)
        synth.warmup([cfg.translate.target, sp.mic_target] if mic_on else [cfg.translate.target])
        print(tr("Voce sintetica pronta in {s} s su {dev}.", s=f"{time.perf_counter() - t0:.1f}", dev=synth.device), flush=True)
    if sp.enabled and listen_on:
        if not synth.can_speak(cfg.translate.target):
            raise SystemExit(tr("Kokoro non ha una voce per '{lang}'. Voci: {voices}", lang=cfg.translate.target,
                                voices=", ".join(sorted(sp.voices))))
        out = WavOutput(a.speak_wav) if a.speak_wav else DeviceOutput(sp.device)
        voice = SpeechSink(synth, out, sp, cfg.translate.target, sp.csv or None, label="ascolto",
                           on_outcome=registry.voice if registry else None,
                           # nel modo a flusso i primi pezzi escono prima di sapere chi parla: una voce sola
                           speaker_voices=cfg.speakers.voices if book is not None and not cfg.stream.enabled else None)
        speech_sinks.append(voice)
        sinks.append(voice)
        voice_langs.append(cfg.translate.target)
        print(tr("Voce tradotta su: {name}", name=out.name), flush=True)
        dev = getattr(source, "device", None)
        if not a.speak_wav and dev is not None and getattr(dev, "isloopback", False) and dev.name == out.name:
            # stessa uscita catturata e usata per la voce: senza questo il programma risente se stesso
            source = GatedSource(source, voice)
            print(tr("ATTENZIONE: la voce suona sulla stessa uscita che viene catturata. La cattura viene azzerata "
                     "mentre la voce parla: ciò che i compagni dicono in quel momento va perso. Meglio la chat vocale "
                     "su un dispositivo separato."), flush=True)

    passthrough = direct_voice = own_voice = None
    if sp.passthrough and listen_on and not a.file:
        from .speech import DeviceOutput, PassthroughSource

        dev = getattr(source, "device", None)
        pt_out = DeviceOutput(sp.device, buffer_ms=150)   # buffer largo: assorbe l'arrivo irregolare dei blocchi
        if dev is not None and getattr(dev, "isloopback", False) and dev.name == pt_out.name:
            print(tr("ATTENZIONE: --passthrough ignorato: l'uscita catturata è la stessa su cui suonerebbe "
                     "(la voce originale la senti già)."), flush=True)
        else:
            voice_sink = speech_sinks[0] if speech_sinks else None
            passthrough = source = PassthroughSource(source, pt_out, SAMPLE_RATE, sp.passthrough_volume,
                                                     sp.passthrough_duck, voice_sink, foreign=sp.passthrough_foreign)
            print(tr("Voce originale in diretta su: {name}", name=pt_out.name), flush=True)
    by_language = (passthrough is not None and bool(speech_sinks) and cfg.vad.lang_probe_ms > 0
                   and len(cfg.asr.languages) > 1 and cfg.translate.target in cfg.asr.languages)
    if by_language:
        print(tr("Voce originale: piena per '{lang}', abbassata a {gain} quando la frase è in un'altra lingua "
                 "(riconosciuta dopo circa {ms} ms di parlato).", lang=cfg.translate.target,
                 gain=f"{sp.passthrough_foreign:g}", ms=cfg.vad.lang_probe_ms), flush=True)

    app = window = None
    if cfg.overlay.enabled and listen_on:
        from PySide6 import QtCore, QtWidgets
        from .overlay import OverlayWindow

        app = QtWidgets.QApplication(sys.argv[:1])
        window = OverlayWindow(cfg.overlay)
        window.show()
        sinks.append(window)

    pipelines = []
    if listen_on:
        target = cfg.translate.target
        pipelines.append(Pipeline(
            engine, source, sinks, timing,
            on_language=(lambda uid, lang: passthrough.set_language(uid, lang != target)) if by_language else None,
            on_end=passthrough.utterance_ended if by_language else None, speakers=book))
    if mic_on:
        try:   # prima i dispositivi: se manca il microfono virtuale lo si scopre subito
            mic_source = FileSource(a.mic_file, realtime=not a.fast, block_ms=cfg.audio.block_ms) if a.mic_file \
                else DeviceSource(sp.mic, cfg.audio.block_ms)
            mic_out = WavOutput(a.mic_wav) if a.mic_wav else DeviceOutput(sp.mic_output)
        except SystemExit as exc:
            if not listen_on:
                raise
            # Visto in prova: «CABLE Input» scelto senza VB-CABLE installato chiudeva tutto il programma.
            print(tr("ATTENZIONE: senso inverso spento: {error} Per far sentire la tua voce tradotta ai compagni "
                     "serve un microfono virtuale (VB-CABLE).", error=exc), flush=True)
            mic_on = False
    if mic_on:
        # Senso inverso: stessa GPU e stessi modelli, lingua d'ingresso fissa, uscita su microfono virtuale
        def usable(lang: str) -> bool:
            return lang != sp.mic_language and synth.can_speak(lang) and engine.translator.can_translate(sp.mic_language, lang)

        from .commands import AUTO, UNKNOWN, VoiceCommands
        from .speech import LanguageFollower

        mic_lang = sp.mic_target
        if sp.mic_target == "auto":
            # La lingua in cui ti sentono segue l'ultimo compagno che ha parlato. Finche' nessuno parla, o se
            # per la sua lingua non c'e' una voce o un traduttore, si usa l'inglese.
            candidates = [l for l in cfg.asr.languages if usable(l)]
            fallback = "en" if usable("en") else (candidates[0] if candidates else "")
            if not fallback:
                raise SystemExit(tr("Nessun modello di traduzione {src}->{target}.", src=sp.mic_language, target="auto"))
            candidates = list(dict.fromkeys(candidates + [fallback]))
            from .speech import DirectVoiceSource

            # Voce vera in diretta: solo con dispositivi veri in uscita, e se c'e' una chat da ascoltare
            direct = sp.mic_direct and listen_on and not a.mic_wav

            def told(lang: str) -> None:
                print(tr("Ti sentono con la tua voce vera") if lang == sp.mic_language
                      else tr("Ti sentono in: {lang}", lang=lang.upper()), flush=True)

            # Finche' nessuno ha parlato: con la voce vera si parte da quella, altrimenti dall'inglese
            follower = LanguageFollower(candidates, sp.mic_language if direct else fallback,
                                        own=sp.mic_language if direct else "", min_words=sp.mic_direct_min_words,
                                        min_confidence=sp.min_confidence, on_change=told)
            sinks.append(follower)   # stessa lista data alla pipeline di ascolto
            for lang in list(candidates):
                try:
                    engine.translator.preload([sp.mic_language], lang)
                    synth.warmup([lang])
                except Exception as exc:   # modello non scaricabile: quella lingua resta fuori, le altre vanno
                    if lang == fallback:
                        raise
                    candidates.remove(lang)
                    follower.candidates.remove(lang)
                    print(tr("{lang}: traduzione o voce non disponibile", lang=i18n.lang_name(lang)) + f" ({exc!r})",
                          flush=True)
            mic_lang = fallback
            if direct:
                live_out = DeviceOutput(sp.mic_output, buffer_ms=150)
                mic_source = direct_voice = DirectVoiceSource(mic_source, live_out, SAMPLE_RATE,
                                                              lambda: follower.direct, sp.mic_direct_volume)
                print(tr("Voce vera in diretta su {out} quando l'ultimo compagno sentito parla la tua lingua ({lang}); "
                         "tradotta con gli altri.", out=live_out.name, lang=sp.mic_language.upper()), flush=True)
        else:
            if not engine.translator.can_translate(sp.mic_language, sp.mic_target):
                raise SystemExit(tr("Nessun modello di traduzione {src}->{target}.", src=sp.mic_language, target=sp.mic_target))
            if not synth.can_speak(sp.mic_target):
                raise SystemExit(tr("Kokoro non ha una voce per '{lang}'. Voci: {voices}", lang=sp.mic_target,
                                    voices=", ".join(sorted(sp.voices))))
            engine.translator.preload([sp.mic_language], sp.mic_target)
            follower = LanguageFollower([], sp.mic_target)   # lingua fissa: la cambia solo un comando a voce
        voice_langs += candidates if sp.mic_target == "auto" else [sp.mic_target]
        mic_registry = registry.for_direction("microfono") if registry else None
        mic_voice = SpeechSink(synth, mic_out, sp, mic_lang, sp.mic_csv or None, label="microfono",
                               on_outcome=mic_registry.voice if mic_registry else None)
        speech_sinks.append(mic_voice)
        mic_timing = TimingLog(None)
        from .speech import OwnVoice

        # Ogni tua frase arriva ai compagni in un modo o nell'altro: tradotta, oppure con la tua voce vera
        own_voice = OwnVoice(mic_voice, sp.mic_language, SAMPLE_RATE,
                             live=direct_voice.passed if direct_voice is not None else None, replay=sp.mic_fallback)
        mic_sinks = [ConsoleSink(), mic_voice] + ([mic_registry] if mic_registry else [])
        if window is not None and cfg.overlay.own:
            mic_sinks.append(window)
        mic_engine = engine_for_languages(engine, [sp.mic_language], drop_below=sp.mic_min_confidence,
                                          hint="Claude")   # la parola chiave dei comandi a voce

        def command(lang: str) -> str:
            """Esegue «Claude, traduci in ...» e restituisce la riga da mostrare."""
            if lang == UNKNOWN:
                return tr("comando non capito: ripeti con la lingua")
            if lang == AUTO:
                follower.pin("")
                return tr("automatico")
            name = i18n.lang_name(lang)
            if lang != sp.mic_language and not usable(lang):
                return tr("{lang}: traduzione o voce non disponibile", lang=name)
            follower.pin(lang)
            if lang != sp.mic_language:
                synth.prepare_async(lang)
            if lang != sp.mic_language and not (mic_engine._can_translate_now(sp.mic_language, lang) and synth.ready(lang)):
                return tr("sempre in {lang} (carico il modello…)", lang=name)
            return tr("sempre in {lang}", lang=name)

        mic_pipeline = Pipeline(mic_engine, mic_source, mic_sinks, mic_timing, target=lambda: follower.lang,
                                own_voice=own_voice, commands=VoiceCommands(sp.mic_language, command))
        pipelines.append(mic_pipeline)
        print(tr("Senso inverso: {mic} ({src}) -> {target} -> {out}", mic=mic_source.name, src=sp.mic_language,
                 target=sp.mic_target, out=mic_out.name), flush=True)
        if sp.mic_fallback:
            print(tr("Una tua frase che non viene detta tradotta (non capita, incerta o senza traduzione) passa con "
                     "la tua voce vera: niente va perso."), flush=True)
        print(tr("Comandi a voce: «Claude, traduci in inglese» blocca la lingua in cui ti sentono, «Claude, traduci in "
                 "auto» torna alla scelta di partenza."), flush=True)
        if sp.mic_target == "auto":
            told(follower.lang)
    if cfg.stream.enabled:
        print(tr("Modo a flusso: la traduzione esce a pezzi mentre uno parla (una trascrizione ogni {ms} ms).",
                 ms=cfg.stream.interval_ms), flush=True)
        print(tr(i18n.STREAM_WARNING), flush=True)
    voice_langs = list(dict.fromkeys(voice_langs))
    if synth is not None and sp.prewarm_phrasebook and voice_langs and len(engine.phrasebook):
        # In sottofondo: le rese del frasario vengono sintetizzate (o lette dal disco) prima che servano.
        synth.prewarm_async(
            [(engine.phrasebook.renders(lang), lang) for lang in voice_langs],
            on_done=lambda: print(tr("Voce: {n} voci del frasario pronte in memoria ({new} sintetizzate ora, le altre "
                                     "lette dal disco).", n=synth.prewarmed, new=synth.prewarm_new), flush=True))
    for p in pipelines:
        p.start()
    stop_asked = threading.Event()
    if a.stop_on_stdin:
        def _wait_stdin() -> None:
            try:
                sys.stdin.readline()
            finally:
                stop_asked.set()

        threading.Thread(target=_wait_stdin, daemon=True).start()
    print(tr("In ascolto. Ctrl+C per uscire."), flush=True)
    if a.stop_on_stdin:
        print("@@listening", flush=True)
    try:
        if app is not None:
            signal.signal(signal.SIGINT, lambda *_: app.quit())
            tick = QtCore.QTimer()
            tick.timeout.connect(
                lambda: app.quit() if stop_asked.is_set() or all(p.done.is_set() for p in pipelines) else None)
            tick.start(200)  # lascia anche a Python il tempo di ricevere Ctrl+C
            app.exec()
        else:
            while not stop_asked.is_set() and not all(p.done.is_set() for p in pipelines):
                time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    for p in pipelines:
        p.stop()
    if synth is not None:
        synth.stop_prewarm()
    if a.file or a.mic_file:
        for p in pipelines:
            p.done.wait(60)
    for voice in speech_sinks:
        voice.close(30 if (a.file or a.mic_file) else 2)
    if listen_on:
        print("\n" + timing.summary())
    for voice in speech_sinks:
        print("\n" + voice.summary())
    if own_voice is not None and own_voice.counts:
        c = own_voice.counts
        print(tr("Le tue frasi: {said} dette tradotte, {live} con la tua voce vera in diretta, {again} con la tua "
                 "voce vera perché non tradotte, {lost} non dette.", said=c["tradotta"], live=c["diretta"],
                 again=c["ripetuta"], lost=c["persa"]))
    pb = engine.phrasebook
    if pb.hits or pb.misses:
        print("\n" + tr("Frasario: {hits} ricerche su {total} risolte senza traduttore (contano anche i tentativi anticipati).",
                        hits=pb.hits, total=pb.hits + pb.misses))
    used, wasted = sum(p.spec_used for p in pipelines), sum(p.spec_wasted for p in pipelines)
    if used or wasted:
        print(tr("Riconoscimento anticipato: {used} frasi pronte in anticipo, {wasted} tentativi buttati "
                 "(qualcuno ha ripreso a parlare).", used=used, wasted=wasted))
    early = sum(p.early_used for p in pipelines)
    if early:
        print(tr("Frasario: {n} frasi uscite in anticipo, senza aspettare la fine del silenzio.", n=early))
    chunks = sum(p.stream.chunks for p in pipelines if p.stream is not None)
    if chunks:
        print(tr("Modo a flusso: {n} pezzi tradotti mentre la frase era ancora in corso.", n=chunks))
    skipped = sum(p.engine.spare_skipped for p in pipelines)   # il microfono ha una copia del motore, col suo conto
    if skipped:
        print(tr("Precedenza alle frasi finite: {n} lavori rimandabili lasciati perdere perché i modelli erano "
                 "occupati.", n=skipped))
    if synth is not None and synth.cache_hits:
        print(tr("Voce: {n} pezzi presi dalla memoria invece di essere sintetizzati.", n=synth.cache_hits))
    if book is not None and len(book):
        print(tr("Compagni distinti dalla voce: {n} ({unsure} frasi attribuite senza certezza).", n=len(book), unsure=book.unsure))
    if passthrough is not None:
        print(tr("Voce originale in diretta: {n} blocchi scartati", n=passthrough.dropped)
              + (" — " + tr("ERRORE: {error}", error=repr(passthrough.error)) if passthrough.error else ""))
    if direct_voice is not None and (direct_voice.dropped or direct_voice.error):
        print(tr("Voce originale in diretta: {n} blocchi scartati", n=direct_voice.dropped)
              + (" — " + tr("ERRORE: {error}", error=repr(direct_voice.error)) if direct_voice.error else ""))
    if a.file and a.fast:
        print(tr("Nota: con --fast contano solo asr_ms, repair_ms e mt_ms; attese e totale non sono realistici."))
    if cfg.timings_csv:
        print(tr("Tempi per frase salvati in {path}", path=os.path.abspath(cfg.timings_csv)))
    timing.close()
    errors = [p.error for p in pipelines if p.error] + [v.error for v in speech_sinks if v.error]
    for err in errors:
        print(tr("ERRORE: {error}", error=repr(err)))
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    if a.cmd == "devices":
        return cmd_devices()
    if a.cmd == "doctor":
        return cmd_doctor()
    if a.cmd == "gui":
        from .gui import main as gui_main

        return gui_main()
    if a.cmd == "analyze":
        return cmd_analyze(a)
    if a.cmd == "contributions":
        from .share import fetch_contributions

        token = os.environ.get("LIVETRADE_ADMIN_TOKEN", "")
        if not token:
            raise SystemExit("Manca la parola segreta: imposta la variabile d'ambiente LIVETRADE_ADMIN_TOKEN.")
        n = fetch_contributions(a.url, token, a.out, a.delete)
        print(f"{n} contributi nuovi in {os.path.abspath(a.out)}. Per analizzarli: python -m livetrade_cod analyze --dir {a.out}")
        return 0
    return cmd_run(a)
