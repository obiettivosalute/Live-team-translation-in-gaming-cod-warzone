"""Uscita vocale: legge ad alta voce le frasi tradotte.

Due usi, stessa classe `SpeechSink`:
- ascolto: la chat dei compagni, tradotta, suona nelle tue cuffie;
- senso inverso: la tua voce, tradotta, suona su un microfono virtuale ("CABLE Input" di VB-CABLE)
  che il gioco usa come microfono.

Solo API audio di Windows (WASAPI tramite `soundcard`): nessun accesso al processo del gioco.

Regola sulla latenza: una traduzione parlata che arriva tardi copre la frase successiva, quindi le
frasi piu' vecchie di `max_age_s` al momento di essere sintetizzate vengono saltate (restano nei
sottotitoli e nel CSV, segnate come saltate).
"""
from __future__ import annotations

import copy
import csv
import queue
import statistics
import sys
import threading
import time
from typing import Iterator, Protocol

import numpy as np

from .config import SpeechConfig
from .events import Subtitle
from .i18n import t as tr
from .tts import Synthesizer, clean_text, split_text

VOICE_STAGES = ["wait_ms", "tts_first_ms", "play_wait_ms", "voice_total_ms", "tts_all_ms", "speech_s"]


class AudioOutput(Protocol):
    name: str
    def open(self, rate: int) -> None: ...
    def play(self, audio: np.ndarray) -> None: ...
    def close(self) -> None: ...


def list_outputs() -> list[dict]:
    import soundcard as sc

    default = sc.default_speaker()
    return [{"index": i, "name": s.name, "default": s.id == default.id} for i, s in enumerate(sc.all_speakers())]


def pick_output(spec: str):
    import soundcard as sc

    if not spec:
        return sc.default_speaker()
    speakers = sc.all_speakers()
    if spec.isdigit():
        return speakers[int(spec)]
    matches = [s for s in speakers if spec.lower() in s.name.lower()]
    if not matches:
        raise SystemExit(tr("Nessuna uscita audio contiene '{spec}'.", spec=spec))
    return matches[0]


def play_exact(player, audio: np.ndarray) -> None:
    """Consegna l'audio al dispositivo senza aggiungere niente.

    `soundcard` (su Windows) quando nel buffer c'e' piu' spazio dei campioni rimasti lo riempie tutto lo
    stesso, e la parte in piu' e' memoria non scritta: ogni blocco corto si allunga di un pezzo di rumore o
    silenzio. Misurato sulla voce originale in diretta: blocchi da 32 ms che ne occupavano 40, quindi audio a
    scatti e un blocco su quattro scartato. Qui si scrive solo cio' che c'e'."""
    try:
        from soundcard import mediafoundation as mf

        ffi, channels, available = mf._ffi, len(set(player.channelmap)), player._render_available_frames
        buffer, release = player._render_buffer, player._render_release
    except Exception:   # altra piattaforma o versione della libreria: si usa la sua strada
        player.play(audio)
        return
    data = np.asarray(audio, dtype="float32")
    if data.ndim == 1:
        data = np.repeat(data[:, None], channels, axis=1)   # il mono va su tutti i canali
    data = np.ascontiguousarray(data)
    while len(data):
        n = min(available(), len(data))
        if n <= 0:
            time.sleep(0.001)
            continue
        raw = data[:n].tobytes()
        ffi.memmove(buffer(n)[0], raw, len(raw))
        release(n)
        data = data[n:]


class DeviceOutput:
    """Riproduce su un dispositivo di uscita di Windows. Lo stream resta aperto: aprirlo a ogni frase
    aggiunge ritardo e scatti."""

    def __init__(self, spec: str = "", buffer_ms: int = 20) -> None:
        self.device = pick_output(spec)
        self.name = self.device.name
        self.buffer_ms = buffer_ms
        self._ctx = None
        self._player = None

    def open(self, rate: int) -> None:
        if sys.platform == "win32":  # COM va inizializzato nel thread che riproduce
            import ctypes
            ctypes.windll.ole32.CoInitializeEx(None, 0)
        self._ctx = self.device.player(samplerate=rate, blocksize=max(256, rate * self.buffer_ms // 1000))
        self._player = self._ctx.__enter__()

    def play(self, audio: np.ndarray) -> None:
        play_exact(self._player, audio)  # torna quando l'audio e' nel buffer

    def close(self) -> None:
        if self._ctx is not None:
            self._ctx.__exit__(None, None, None)
            self._ctx = None


class WavOutput:
    """Scrive su file WAV invece di riprodurre: serve alle prove senza scheda audio."""

    def __init__(self, path: str, gap_s: float = 0.4) -> None:
        self.path = path
        self.name = f"file {path}"
        self.gap_s = gap_s
        self._f = None
        self._rate = 0

    def open(self, rate: int) -> None:
        import soundfile as sf

        self._rate = rate
        self._f = sf.SoundFile(self.path, "w", samplerate=rate, channels=1, subtype="PCM_16")

    def play(self, audio: np.ndarray) -> None:
        self._f.write(audio)

    def end_of_utterance(self) -> None:
        self._f.write(np.zeros(int(self.gap_s * self._rate), dtype="float32"))

    def close(self) -> None:
        if self._f is not None:
            self._f.close()
            self._f = None


class SpeechSink:
    """Sink della pipeline: sintetizza e riproduce le frasi finali.

    Due thread: uno sintetizza, uno riproduce. Cosi' il secondo pezzo di una frase viene sintetizzato
    mentre il primo sta suonando.
    """

    def __init__(self, synth: Synthesizer, output: AudioOutput, cfg: SpeechConfig, lang: str,
                 csv_path: str | None = None, label: str = "voce", on_outcome=None,
                 speaker_voices: dict[str, list[str]] | None = None) -> None:
        self.synth = synth
        self.output = output
        self.cfg = cfg
        self.lang = lang
        self.label = label
        self.rows: list[dict] = []
        self.skipped_old = 0
        self.skipped_lang = 0
        self.skipped_unsure = 0
        self.failed = 0
        self.on_outcome = on_outcome        # (uid, esito, millisecondi): per il registro della sessione
        self.speaker_voices = speaker_voices or {}   # lingua -> voci, una per compagno riconosciuto
        self.error: BaseException | None = None
        self.speaking = threading.Event()   # vero mentre esce audio (serve a GatedSource)
        self.t_quiet = 0.0                  # istante in cui l'ultimo audio ha finito di suonare
        self._todo: queue.Queue = queue.Queue()
        self._audio: queue.Queue = queue.Queue(maxsize=8)
        self._lock = threading.Lock()
        self._file = open(csv_path, "w", newline="", encoding="utf-8") if csv_path else None
        self._writer = None
        if self._file:
            self._writer = csv.DictWriter(self._file, fieldnames=["uid", "lang", *VOICE_STAGES, "skipped", "text"])
            self._writer.writeheader()
        self._threads = [threading.Thread(target=self._synth_loop, daemon=True),
                         threading.Thread(target=self._play_loop, daemon=True)]
        for t in self._threads:
            t.start()

    # --- lato pipeline -------------------------------------------------------------------------

    def emit(self, sub: Subtitle) -> None:
        if sub.part:
            text = clean_text(sub.chunk)   # modo a flusso: si dice solo il pezzo nuovo, il resto e' gia' stato detto
        elif not sub.final:
            return
        elif not sub.translated and not self.cfg.speak_untranslated:
            return  # frase gia' nella lingua d'arrivo: la voce originale e' gia' comprensibile
        else:
            text = clean_text(sub.text)
        if not text:
            return
        if sub.words:
            # un errore detto a voce pesa piu' di uno scritto: le frasi incerte restano solo sottotitolo.
            # Per quelle brevi la soglia e' piu' alta (in partita: rumori presi per "another, another");
            # una frase trovata nel frasario e' gia' una conferma e passa con la soglia normale.
            need = self.cfg.min_confidence
            if sub.via != "frasario" and len(sub.words) <= self.cfg.short_max_words:
                need = max(need, self.cfg.short_min_confidence)
            if need > 0 and sum(w.prob for w in sub.words) / len(sub.words) < need:
                self.skipped_unsure += 1
                self._outcome(sub.uid, "incerta")
                return
        now = time.perf_counter()
        # istante di fine del parlato, ricostruito dai tempi misurati dalla pipeline
        t_speech_end = now - sub.timings.get("total_ms", 0.0) / 1000
        lang = sub.tgt_lang or self.lang
        self._todo.put((sub.uid, sub.src_lang, text, t_speech_end, now, lang, self.voice_of(sub.speaker, lang)))

    def voice_of(self, speaker: int, lang: str) -> str | None:
        """Voce del compagno: A ha sempre la prima, B la seconda... Chi non e' stato riconosciuto ha la solita."""
        pool = self.speaker_voices.get(lang) or []
        return pool[speaker % len(pool)] if speaker >= 0 and pool else None

    def close(self, wait_s: float = 30.0) -> None:
        self._todo.put(None)
        for t in self._threads:
            t.join(wait_s)
        if self._file:
            self._file.close()

    def _outcome(self, uid: int, outcome: str, ms: float | None = None) -> None:
        if self.on_outcome:
            try:
                self.on_outcome(uid, outcome, ms)
            except Exception:   # il registro non deve mai fermare la voce
                pass

    # --- thread --------------------------------------------------------------------------------

    def _synth_loop(self) -> None:
        try:
            while True:
                item = self._todo.get()
                if item is None:
                    break
                uid, src_lang, text, t_speech_end, t_emit, lang, voice = item
                t0 = time.perf_counter()
                row = {"uid": uid, "lang": src_lang, "text": text, "skipped": "",
                       "wait_ms": (t0 - t_emit) * 1000}
                if not self.synth.can_speak(lang):
                    self.skipped_lang += 1
                    self._outcome(uid, "senza_voce")
                    continue
                backlog = max(0.0, self.t_quiet - t0)   # quanto manca alla fine della voce che sta suonando
                if self.cfg.max_age_s > 0 and t0 + backlog - t_speech_end > self.cfg.max_age_s:
                    self.skipped_old += 1
                    row["skipped"] = "vecchia"
                    self._record(row)
                    continue
                # con una voce gia' in corso si parla piu' in fretta per smaltire la coda
                speed = max(self.cfg.speed, self.cfg.backlog_speed) if backlog > 0.3 else self.cfg.speed
                pieces = split_text(text, self.cfg.first_chunk_chars, self.cfg.chunk_chars)
                total = 0
                for i, piece in enumerate(pieces):
                    try:
                        audio = self.synth.synthesize(piece, lang, speed, voice) if voice \
                            else self.synth.synthesize(piece, lang, speed)
                    except Exception as exc:
                        # Una frase che la sintesi non digerisce non deve spegnere la voce per il resto della
                        # partita: si salta quella, e se un pezzo era gia' partito si chiude li'.
                        self.failed += 1
                        if self.failed == 1:
                            print(tr("ERRORE: {error}", error=repr(exc)), flush=True)
                        if i == 0:
                            row["skipped"] = "errore"
                            self._record(row)
                        else:
                            self._audio.put((np.zeros(1, dtype="float32"), None, row, True))
                        break
                    total += len(audio)
                    if i == 0:
                        row["tts_first_ms"] = (time.perf_counter() - t0) * 1000
                    if i == 0:
                        row["_ready"] = time.perf_counter()
                    self._audio.put((audio, t_speech_end if i == 0 else None, row, i == len(pieces) - 1))
                row["tts_all_ms"] = (time.perf_counter() - t0) * 1000
                row["speech_s"] = total / self.synth.sample_rate
        except BaseException as exc:
            self.error = exc
        finally:
            self._audio.put(None)

    def _play_loop(self) -> None:
        try:
            self.output.open(self.synth.sample_rate)
            block = self.synth.sample_rate // 10
            while True:
                item = self._audio.get()
                if item is None:
                    break
                audio, t_speech_end, row, last = item
                if t_speech_end is not None:
                    # la voce precedente sta ancora suonando: si aspetta che finisca, non ci si sovrappone
                    delay = max(0.0, self.t_quiet - time.perf_counter())
                    late = time.perf_counter() + delay - t_speech_end
                    if self.cfg.max_age_s > 0 and late > self.cfg.max_age_s:
                        row["skipped"] = "vecchia"   # partirebbe troppo tardi: meglio tacere
                        self.skipped_old += 1
                if row["skipped"]:
                    if last:
                        self._record(row)
                    continue
                self.speaking.set()
                if t_speech_end is not None:
                    if delay > 0:
                        time.sleep(delay)
                    now = time.perf_counter()
                    row["play_wait_ms"] = (now - row.pop("_ready")) * 1000
                    row["voice_total_ms"] = (now - t_speech_end) * 1000
                t_start = time.perf_counter()
                for start in range(0, len(audio), block):
                    self.output.play(audio[start:start + block])
                # play() torna quando l'audio e' nel buffer, non quando ha finito di suonare
                self.t_quiet = max(self.t_quiet, t_start) + len(audio) / self.synth.sample_rate
                if last:
                    if hasattr(self.output, "end_of_utterance"):
                        self.output.end_of_utterance()
                    self._record(row)
                if self._audio.empty():
                    self.speaking.clear()
        except BaseException as exc:
            self.error = exc
        finally:
            self.speaking.clear()
            self.output.close()

    def _record(self, row: dict) -> None:
        with self._lock:
            self.rows.append(row)
            row.pop("_ready", None)
            self._outcome(row["uid"], {"": "detta", "vecchia": "in_ritardo"}.get(row["skipped"], row["skipped"]),
                          row.get("voice_total_ms"))
            if self._writer:
                self._writer.writerow({k: (round(v, 1) if isinstance(v, float) else v) for k, v in row.items()})
                self._file.flush()

    # --- riepilogo -----------------------------------------------------------------------------

    def is_audible(self, margin_s: float = 0.25) -> bool:
        return self.speaking.is_set() or time.perf_counter() < self.t_quiet + margin_s

    def summary(self) -> str:
        spoken = [r for r in self.rows if not r["skipped"]]
        head = tr("Voce ({label}, {dev}) -> {out}: {n} frasi dette", label=tr(self.label), dev=self.synth.device,
                  out=self.output.name, n=len(spoken))
        if self.skipped_old:
            head += tr(", {n} saltate perché in ritardo di oltre {s} s", n=self.skipped_old, s=f"{self.cfg.max_age_s:g}")
        if self.skipped_unsure:
            head += tr(", {n} non dette perché riconosciute con confidenza sotto {c}", n=self.skipped_unsure,
                       c=f"{self.cfg.min_confidence:g}")
        if self.failed:
            head += ", " + tr("ERRORE: {error}", error=self.failed)
        if self.skipped_lang:
            head += tr(", {n} senza voce per la lingua '{lang}'", n=self.skipped_lang, lang=self.lang)
        if not spoken:
            return head
        lines = [head, f"{tr('stadio'):<16}{tr('mediana'):>10}{'p90':>10}{'max':>10}"]
        for stage in VOICE_STAGES:
            vals = sorted(r[stage] for r in spoken if stage in r)
            if not vals:
                continue
            p90 = vals[min(len(vals) - 1, int(round(0.9 * (len(vals) - 1))))]
            lines.append(f"{stage:<16}{statistics.median(vals):>10.1f}{p90:>10.1f}{vals[-1]:>10.1f}")
        lines.append(tr("voice_total_ms = dalla fine del parlato al primo audio consegnato al dispositivo."))
        lines.append(tr("tts_first_ms = sintesi del primo pezzo; wait_ms = attesa della sintesi dietro la frase precedente;"))
        lines.append(tr("play_wait_ms = attesa che la voce precedente finisca di suonare."))
        return "\n".join(lines)


class GatedSource:
    """Avvolge una sorgente e la azzera mentre la voce sintetica sta suonando.

    Serve solo quando si cattura in loopback la stessa uscita su cui suona la voce: senza, il
    programma risentirebbe e ritradurrebbe se stesso. Costo: cio' che i compagni dicono mentre
    suona la traduzione va perso. Con la chat vocale su un dispositivo separato non serve.
    """

    def __init__(self, source, sink: SpeechSink) -> None:
        self.source = source
        self.sink = sink
        self.name = tr("{name}, muta mentre parla la voce sintetica", name=source.name)

    def chunks(self) -> Iterator[tuple[np.ndarray, float]]:
        for chunk, t in self.source.chunks():
            yield (np.zeros_like(chunk) if self.sink.is_audible() else chunk), t

    def stop(self) -> None:
        self.source.stop()


class PassthroughSource:
    """Avvolge una sorgente e fa sentire in diretta, su un'uscita, cio' che viene catturato.

    Serve quando la chat vocale e' instradata su un dispositivo che non ascolti (es. S/PDIF): senza,
    i compagni che parlano gia' la tua lingua non li sentiresti affatto. Mentre parla la voce
    tradotta l'originale viene abbassato (`duck`), non tolto.

    Se l'uscita non smaltisce l'audio abbastanza in fretta i blocchi piu' vecchi vengono scartati:
    meglio un piccolo buco che un ritardo che cresce.
    """

    def __init__(self, source, output: AudioOutput, rate: int, volume: float = 1.0, duck: float = 0.35,
                 sink: SpeechSink | None = None, max_queue: int = 6, foreign: float = 0.15,
                 cushion_ms: int = 60) -> None:
        self.source = source
        self.output = output
        self.rate = rate
        self.volume = volume
        self.duck = duck
        self.sink = sink
        self.foreign = foreign
        self.cushion_ms = cushion_ms
        self._foreign_uid = 0   # frase in corso riconosciuta come straniera
        self._ended_uid = 0
        self.dropped = 0
        self.error: BaseException | None = None
        self.name = tr("{name}, originale in diretta su {out}", name=source.name, out=output.name)
        self._q: queue.Queue = queue.Queue(maxsize=max_queue)
        self._thread = threading.Thread(target=self._play_loop, daemon=True)
        self._thread.start()

    def _play_loop(self) -> None:
        try:
            self.output.open(self.rate)
            # Un po' di silenzio in testa: i blocchi catturati non arrivano a intervalli regolari, e senza
            # margine ogni ritardo sarebbe un buco nell'audio.
            if self.cushion_ms > 0:
                self.output.play(np.zeros(self.rate * self.cushion_ms // 1000, dtype="float32"))
            while True:
                chunk = self._q.get()
                if chunk is None:
                    break
                gain = self.volume * self.gain()
                self.output.play(chunk * gain)
        except BaseException as exc:
            self.error = exc
        finally:
            self.output.close()

    def gain(self) -> float:
        g = 1.0
        if self.sink is not None and self.sink.is_audible(0.0):
            g = self.duck
        if self._foreign_uid > self._ended_uid:
            g = min(g, self.foreign)
        return g

    def set_language(self, uid: int, foreign: bool) -> None:
        """Chiamata a frase in corso: se e' straniera l'originale si abbassa finche' la frase non finisce."""
        if foreign and uid > self._ended_uid:
            self._foreign_uid = uid

    def utterance_ended(self, uid: int) -> None:
        self._ended_uid = max(self._ended_uid, uid)

    def chunks(self) -> Iterator[tuple[np.ndarray, float]]:
        try:
            for chunk, t in self.source.chunks():
                if self.error is None:
                    try:
                        self._q.put_nowait(chunk)
                    except queue.Full:
                        try:
                            self._q.get_nowait()
                            self.dropped += 1
                        except queue.Empty:
                            pass
                        self._q.put_nowait(chunk)
                yield chunk, t
        finally:
            try:
                self._q.put_nowait(None)
            except queue.Full:
                pass

    def stop(self) -> None:
        self.source.stop()


class DirectVoiceSource(PassthroughSource):
    """Senso inverso: fa passare il microfono vero sul microfono virtuale finche' `direct()` e' vero.

    Serve quando i compagni parlano gia' la tua lingua: tradurti non ha senso, ti devono sentire com'e'.
    Quando `direct()` e' falso sul cavo va silenzio (ci parla la voce tradotta, da un altro flusso sullo stesso
    dispositivo). Il passaggio e' sfumato su circa un decimo di secondo: un taglio netto si sente come uno schiocco.
    """

    def __init__(self, source, output: AudioOutput, rate: int, direct, volume: float = 1.0, step: float = 0.34) -> None:
        self.direct = direct
        self.step = step
        self._gain = 1.0 if direct() else 0.0
        super().__init__(source, output, rate, volume)
        self.name = tr("{name}, originale in diretta su {out}", name=source.name, out=output.name)

    def gain(self) -> float:
        goal = 1.0 if self.direct() else 0.0
        self._gain = min(goal, self._gain + self.step) if goal > self._gain else max(goal, self._gain - self.step)
        return self._gain


class LanguageFollower:
    """Sink della pipeline di ascolto: tiene la lingua dell'ultimo compagno sentito, tra quelle ammesse.

    `own` (la tua lingua) entra tra quelle ammesse solo con la voce vera in diretta. In quel caso un cambio
    sbagliato costa caro (gli stranieri sentirebbero italiano, o gli italiani una voce sintetica), quindi la
    lingua cambia solo su frasi abbastanza lunghe e capite bene.
    """

    def __init__(self, candidates: list[str], start: str, own: str = "", min_words: int = 0,
                 min_confidence: float = 0.0, on_change=None) -> None:
        self.candidates = list(dict.fromkeys(candidates + ([own] if own else [])))
        self.lang = start
        self.own = own
        self.min_words = min_words
        self.min_confidence = min_confidence
        self.on_change = on_change

    @property
    def direct(self) -> bool:
        return bool(self.own) and self.lang == self.own

    def emit(self, sub: Subtitle) -> None:
        if not sub.final or sub.src_lang not in self.candidates or sub.src_lang == self.lang:
            return
        if self.own:
            if len(sub.words) < self.min_words:
                return
            if sub.words and sum(w.prob for w in sub.words) / len(sub.words) < self.min_confidence:
                return
        self.lang = sub.src_lang
        if self.on_change:
            self.on_change(self.lang)


def engine_for_languages(engine, languages: list[str]):
    """Copia leggera di un Engine con altre lingue attese in ingresso (es. solo 'it' per il tuo
    microfono). Modelli, traduttore e blocco GPU restano gli stessi oggetti: niente VRAM in piu'."""
    clone = copy.copy(engine)
    clone.recognizer = copy.copy(engine.recognizer)
    clone.recognizer.languages = [l.lower() for l in languages]
    return clone
