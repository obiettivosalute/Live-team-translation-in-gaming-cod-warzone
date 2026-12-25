"""Pipeline: sorgente audio -> VAD -> riconoscimento -> correzione -> traduzione -> uscite.

`Engine` contiene i modelli ed e' condivisibile tra piu' pipeline (in futuro: una per la chat in
arrivo e una per il proprio microfono). Le uscite (`sinks`) sono oggetti con un metodo
`emit(Subtitle)`: console e overlay oggi, sintesi vocale su microfono virtuale nel passo successivo.
"""
from __future__ import annotations

import dataclasses
import queue
import threading
import time
import re
from typing import Callable, Protocol

from rapidfuzz import fuzz

from .asr import Recognizer
from .audio import AudioSource
from .config import SAMPLE_RATE, Config
from .events import Subtitle, Utterance
from .glossary import Glossary, Repairer
from .i18n import t as tr
from .phrasebook import Phrasebook, normalize
from .timing import TimingLog
from .translate import Translator
from .vad import Segmenter


# Versi senza contenuto. Visto in partita: "Uh" preso per tedesco, "tradotto" in "Uh" e detto in cuffia.
_INTERJECTION = re.compile(r"(u+h*m*|[aeo]+h+m*|h*m+|e+r+m*)", re.IGNORECASE)


def only_interjections(text: str) -> bool:
    words = re.findall(r"\w+", text)
    return bool(words) and all(_INTERJECTION.fullmatch(w) for w in words)


class Sink(Protocol):
    def emit(self, sub: Subtitle) -> None: ...


class Turn:
    """Un lavoro alla volta sui modelli, con precedenza alle frasi finite.

    Due pipeline (la chat dei compagni e il tuo microfono) si dividono gli stessi modelli. Con un blocco
    semplice una frase finita aspettava dietro ai lavori che possono aspettare (i pezzi del modo a flusso, la
    lingua a frase in corso): nei registri, attese di 1-2 secondi prima ancora di cominciare. Qui la frase
    finita passa davanti, e un lavoro rimandabile che non trova posto in tempo rinuncia."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._busy = False
        self._waiting = 0   # frasi finite in attesa

    def __enter__(self) -> "Turn":
        with self._cond:
            self._waiting += 1
            while self._busy:
                self._cond.wait()
            self._waiting -= 1
            self._busy = True
        return self

    def __exit__(self, *exc) -> None:
        self.release()

    def acquire_spare(self, timeout_s: float) -> bool:
        """Per un lavoro rimandabile: entra solo se nessuna frase finita e' al lavoro o in attesa."""
        deadline = time.perf_counter() + timeout_s
        with self._cond:
            while self._busy or self._waiting:
                left = deadline - time.perf_counter()
                if left <= 0:
                    return False
                self._cond.wait(left)
            self._busy = True
        return True

    def release(self) -> None:
        with self._cond:
            self._busy = False
            self._cond.notify_all()


class Engine:
    """Modelli caricati una volta: riconoscimento, traduzione, glossario."""

    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.glossary = Glossary.load(cfg.repair.glossary)
        self.repairer = Repairer(self.glossary, cfg.repair)
        if cfg.asr.backend == "parakeet":
            from .asr_parakeet import ParakeetRecognizer

            self.recognizer = ParakeetRecognizer(cfg.asr, prefer=cfg.translate.target)
        elif cfg.asr.backend == "whisper":
            self.recognizer = Recognizer(cfg.asr, hotwords=self.glossary.hotwords(), prefer=cfg.translate.target)
        else:
            raise ValueError(f"asr.backend sconosciuto: {cfg.asr.backend} (whisper oppure parakeet)")
        self.translator = Translator(cfg.translate)
        self.phrasebook = Phrasebook.load(cfg.translate.phrasebook, cfg.translate.phrase_fuzzy)
        self._lock = Turn()  # un solo lavoro alla volta sui modelli, prima le frasi finite
        self.spare_skipped = 0   # lavori rimandabili lasciati perdere perche' i modelli erano occupati
        self._partials: dict[int, float] = {}   # modo a flusso: per pipeline, istante dell'ultima trascrizione parziale
        self._loading: set[tuple[str, str]] = set()   # modelli di traduzione in caricamento in sottofondo
        self._outside: set[str] = set()               # lingue fuori elenco gia' segnalate

    def _can_translate_now(self, src: str, target: str) -> bool:
        """Come `can_translate`, ma senza mai fermare la partita: un modello non ancora in memoria (lingua
        fuori elenco) viene caricato in sottofondo, e fino ad allora la frase resta non tradotta."""
        if not self.translator.can_translate(src, target):
            return False
        if self.translator.ready(src, target):
            return True
        if (src, target) not in self._loading:
            self._loading.add((src, target))

            def load() -> None:
                try:
                    self.translator.preload([src], target)
                except Exception as exc:   # modello non scaricabile: la lingua resta non tradotta
                    print(tr("ERRORE: {error}", error=repr(exc)), flush=True)

            threading.Thread(target=load, daemon=True).start()
        return False

    def _note_outside(self, language: str) -> None:
        if language not in self._outside:
            self._outside.add(language)
            print(tr("Sentita una lingua fuori elenco: {lang}. Aggiungila tra le lingue dei compagni per "
                     "riconoscerla meglio.", lang=language.upper()), flush=True)

    def warmup(self) -> None:
        import numpy as np

        target = self.cfg.translate.target
        self.translator.preload([l for l in self.cfg.asr.languages if l != target], target)
        self.recognizer.transcribe(np.zeros(SAMPLE_RATE, dtype="float32"))
        for src in self.cfg.asr.languages:
            if src != target and self.translator.can_translate(src, target):
                self.translator.translate("ok", src, target)

    def _spare(self) -> bool:
        """Posto per un lavoro rimandabile, se si libera entro `spare_wait_ms`."""
        if self._lock.acquire_spare(self.cfg.asr.spare_wait_ms / 1000):
            return True
        self.spare_skipped += 1
        return False

    def partial_due(self, owner: int, now: float | None = None) -> bool:
        """Modo a flusso: tocca a questa pipeline ritrascrivere la sua frase in corso?

        Ogni trascrizione costa alla GPU un passaggio intero (68-88 ms, quanto una frase finita), e con due voci
        insieme, un compagno e tu, sono piu' di tre al secondo: misurato sullo stesso audio, GPU al 16,7% di media
        nel modo a flusso contro il 5,6% del modo a frase, e in partita brevi scatti del gioco proprio quando le
        comunicazioni si accavallano. Finche' un'altra pipeline sta trascrivendo anche lei, ognuna aspetta
        `busy_factor` intervalli invece di uno: i pezzi escono un po' dopo, la frase finita come sempre."""
        stream = self.cfg.stream
        now = time.perf_counter() if now is None else now
        window = stream.busy_factor * stream.interval_ms / 1000
        if stream.busy_factor > 1 and any(o != owner and now - t < window for o, t in self._partials.items()) \
                and now - self._partials.get(owner, float("-inf")) < window - stream.interval_ms / 2000:
            return False
        self._partials[owner] = now
        return True

    def detect_language(self, audio) -> str:
        """Lingua a frase in corso; vuota se i modelli sono occupati con una frase finita (arriverebbe tardi)."""
        if not self._spare():
            return ""
        try:
            return self.recognizer.detect(audio)
        finally:
            self._lock.release()

    def transcribe_partial(self, audio):
        """Modo a flusso: trascrizione della frase in corso, senza confidenze per parola. None anche quando i
        modelli sono occupati con una frase finita: il prossimo parziale conterra' comunque questo audio."""
        if not self._spare():
            return None
        try:
            return self.recognizer.transcribe(audio, final=False)
        finally:
            self._lock.release()

    def hear(self, audio, wait_s: float = 1.0) -> str:
        """Testo di una frase che nessuno deve tradurre: serve solo a cercarci un comando a voce. Cede il passo alle
        frasi finite; vuoto se i modelli restano occupati o se non c'e' niente da capire."""
        if not self._lock.acquire_spare(wait_s):
            self.spare_skipped += 1
            return ""
        try:
            result = self.recognizer.transcribe(audio, final=False)
        finally:
            self._lock.release()
        return result.text if result is not None else ""

    def translate_text(self, src_text: str, language: str, target: str) -> tuple[str, bool, str]:
        """Modo a flusso: resa di un pezzo di frase. Restituisce (testo, tradotto, percorso)."""
        if language == target:
            return src_text, False, ""
        with self._lock:
            known = self.phrasebook.lookup(self.repairer.strip_fillers(src_text, language), language, target)
            if known:
                return known, True, "frasario"
            if not self._can_translate_now(language, target):
                return src_text, False, ""
            protected, restored = self.repairer.protect(src_text, target, language)
            out = self.repairer.restore(self.translator.translate(protected, language, target), restored)
            if out is None:
                out = self.translator.translate(src_text, language, target)
        a, b = normalize(src_text), normalize(out)
        if len(a) >= 8 and fuzz.ratio(a, b) >= self.cfg.translate.same_text:
            return src_text, False, "uguale"   # era gia' nella lingua d'arrivo: non va detta
        return out, True, "mt"

    def process(self, utt: Utterance, target: str) -> Subtitle | None:
        t0 = time.perf_counter()
        with self._lock:
            result = self.recognizer.transcribe(utt.audio, final=utt.final)
            t1 = time.perf_counter()
            if result is None:
                return None
            rc = self.cfg.repair
            if utt.final and self.cfg.asr.word_confidence and len(result.words) <= rc.drop_max_words:
                # frammenti e rumori: poche parole e il modello stesso non ci crede
                if sum(w.prob for w in result.words) / len(result.words) < rc.drop_below:
                    return None
            if utt.final and self.cfg.asr.word_confidence and rc.min_confidence > 0:
                if sum(w.prob for w in result.words) / len(result.words) < rc.min_confidence:
                    return None
            if utt.final and rc.drop_interjections and only_interjections(result.text):
                return None
            src_text, words = self.repairer.repair(result.words)
            t2 = time.perf_counter()
            text, translated, via = src_text, False, ""
            language = result.language
            expected = getattr(self.recognizer, "languages", None) or []
            if utt.final and expected and language not in expected:
                self._note_outside(language)
            known = None
            bare = self.repairer.strip_fillers(src_text, language)
            # Solo intercalari ("Bro.", "Zio."): tolti quelli non resta niente da tradurre ne' da dire. Nei
            # registri "figa" detto al microfono arrivava ai compagni come "pussy".
            empty = not re.search(r"\w", bare)
            if language != target and not empty:   # frase di gioco nota: resa fissa, niente traduttore
                known = self.phrasebook.lookup(bare, language, target)
            if known:
                text, translated, via = known, True, "frasario"
            elif language != target and not empty and self._can_translate_now(language, target):
                protected, restored = self.repairer.protect(src_text, target, language)
                out = self.repairer.restore(self.translator.translate(protected, language, target), restored)
                if out is None:  # il traduttore ha perso un segnaposto: si traduce senza protezione
                    out = self.translator.translate(src_text, language, target)
                text, translated, via = out, True, "mt"
                a, b = normalize(src_text), normalize(out)
                # Sotto gli 8 caratteri vale solo l'uguaglianza esatta: nei registri "Yeah." tornava "Yeah." e
                # veniva detto ai compagni dalla voce sintetica.
                if utt.final and (a == b or len(a) >= 8 and fuzz.ratio(a, b) >= self.cfg.translate.same_text):
                    # il traduttore ha restituito quasi lo stesso testo: chi parlava usava gia' la lingua
                    # d'arrivo e la lingua e' stata riconosciuta male. Non e' una traduzione: non va detta.
                    text, translated, via = src_text, False, "uguale"
                    heard = result.detected
                    if heard and heard != target and heard not in expected and result.detected_prob >= 0.4:
                        # ...oppure parlava una lingua fuori elenco (visto in partita: tedesco forzato a
                        # "inglese", testo tedesco restituito tale e quale). Non e' la lingua d'arrivo.
                        language, via = heard, ""
                        self._note_outside(heard)
                        if self._can_translate_now(heard, target):
                            text, translated, via = self.translator.translate(src_text, heard, target), True, "mt"
                    else:
                        language = target
            t3 = time.perf_counter()
        timings = {
            "audio_s": len(utt.audio) / SAMPLE_RATE,
            "vad_wait_ms": (utt.t_closed - utt.t_speech_end) * 1000,
            "queue_ms": (t0 - utt.t_closed) * 1000,
            "asr_ms": (t1 - t0) * 1000,
            "repair_ms": (t2 - t1) * 1000,
            "mt_ms": (t3 - t2) * 1000,
            "total_ms": (t3 - utt.t_speech_end) * 1000,
        }
        return Subtitle(utt.uid, utt.final, language, src_text, text, translated, words, timings, via, target,
                        result.detected, result.detected_prob)


class Pipeline:
    # valori di classe: una pipeline costruita a mano (prove) lavora nel modo a frase intera
    stream = None
    speakers = None
    segmenter = None
    early_phrasebook = False
    early_used = 0
    own_voice = None
    commands = None
    COMMAND_S = (0.8, 6.0)   # durata di una frase che puo' essere un comando
    _early: tuple[int, int] | None = None   # (uid, campioni) della frase gia' emessa in anticipo

    def __init__(self, engine: Engine, source: AudioSource, sinks: list[Sink], timing: TimingLog | None = None,
                 target: str | Callable[[], str] | None = None, on_language: Callable[[int, str], None] | None = None,
                 on_end: Callable[[int], None] | None = None, speakers=None, own_voice=None,
                 commands=None) -> None:
        self.engine = engine
        self.source = source
        self.sinks = sinks
        self.timing = timing
        # fissa, oppure una funzione: per il senso inverso "auto" la lingua d'arrivo segue chi ha parlato per ultimo
        self.target = target or engine.cfg.translate.target
        self.on_language = on_language   # (uid, lingua) a frase in corso
        self.on_end = on_end             # (uid) quando la frase si chiude
        self.speakers = speakers         # speakers.SpeakerBook: chi ha parlato, dall'impronta della voce
        self.own_voice = own_voice       # speech.OwnVoice: solo nel senso inverso, come ogni tua frase arriva ai compagni
        self.commands = commands         # commands.VoiceCommands: solo nel senso inverso
        vad_cfg = engine.cfg.vad
        if engine.cfg.stream.enabled:
            from .stream import Streamer

            self.stream = Streamer(engine.cfg.stream)
            if vad_cfg.partial_interval_ms <= 0:   # il modo a flusso vive dei parziali
                vad_cfg = dataclasses.replace(vad_cfg, partial_interval_ms=engine.cfg.stream.interval_ms)
        self.early_phrasebook = vad_cfg.early_phrasebook
        # Nel modo a flusso la lingua a frase in corso la dice la prima trascrizione parziale (a 600 ms di parlato):
        # il riconoscimento a parte, a 700 ms, era un altro passaggio sulla GPU per ogni frase dei compagni.
        self.segmenter = Segmenter(vad_cfg, probe=on_language is not None and self.stream is None)
        self._spec: tuple[int, int, Subtitle | None] | None = None   # uid, campioni, risultato anticipato
        self.spec_used = 0
        self.spec_wasted = 0
        self._queue: queue.Queue[Utterance | None] = queue.Queue()
        self._audio: queue.Queue = queue.Queue()
        self._threads: list[threading.Thread] = []
        self.done = threading.Event()
        self.error: BaseException | None = None

    def start(self) -> None:
        for fn in (self._read, self._capture, self._work):
            t = threading.Thread(target=fn, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self.source.stop()

    def _read(self) -> None:
        """Legge l'audio e basta: se questo thread rallenta, Windows scarta campioni."""
        try:
            for item in self.source.chunks():
                self._audio.put(item)
        except BaseException as exc:
            self.error = exc
        finally:
            self._audio.put(None)

    def _capture(self) -> None:
        try:
            while True:
                item = self._audio.get()
                if item is None:
                    break
                chunk, t = item
                for utt in self.segmenter.feed(chunk, t):
                    if utt.final and self.on_end:
                        self.on_end(utt.uid)
                    self._queue.put(utt)
            for utt in self.segmenter.flush(time.perf_counter()):
                if self.on_end:
                    self.on_end(utt.uid)
                self._queue.put(utt)
        except BaseException as exc:  # errore del dispositivo audio: va mostrato, non ingoiato
            self.error = exc
        finally:
            self._queue.put(None)

    def _process(self, utt: Utterance, target: str) -> Subtitle | None:
        sub = self.engine.process(utt, target)
        if sub is not None and utt.final and self.speakers is not None:
            t0 = time.perf_counter()
            try:
                sub.speaker = self.speakers.identify(utt.audio, utt.uid)
            except Exception:    # e' un di piu': un errore qui non deve togliere il sottotitolo
                sub.speaker = -1
            sub.timings["speaker_ms"] = ms = (time.perf_counter() - t0) * 1000
            sub.timings["total_ms"] = sub.timings.get("total_ms", 0.0) + ms
        if sub is not None and utt.final and self.stream is not None:
            self.stream.finish(sub, self.engine, target)   # pezzi gia' usciti: alla voce resta la coda
        return sub

    def _emit(self, sub: Subtitle) -> None:
        if self.own_voice is not None:
            sub.own = True
        if sub.final and self.timing and sub.src_text and sub.voice != "comando":   # senza testo: tua frase passata senza riconoscerla
            self.timing.add(sub.uid, sub.src_lang, sub.text, sub.timings)
        for sink in self.sinks:
            sink.emit(sub)

    def _deliver(self, utt: Utterance, sub: Subtitle | None) -> None:
        """Frase finita. Nel senso inverso esce sempre qualcosa: la traduzione, oppure la tua voce vera."""
        if self.own_voice is not None:
            if sub is not None and self._command(utt, sub.src_text):
                return
            sub = self.own_voice.route(utt, sub)
        if sub is not None:
            self._emit(sub)

    def _command(self, utt: Utterance, text: str) -> bool:
        """Se `text` e' un comando a voce lo esegue, e la frase non va ai compagni."""
        answer = self.commands.hear(text) if self.commands is not None and text else None
        if answer is None:
            return False
        self._emit(self.own_voice.command(utt, text, answer))
        return True

    def _command_in(self, utt: Utterance) -> bool:
        """Come `_command`, per una frase che non viene riconosciuta perche' i compagni parlano la tua lingua."""
        if self.commands is None:
            return False
        low, high = self.COMMAND_S
        if not low <= len(utt.audio) / SAMPLE_RATE <= high and not self.commands.waiting():
            return False
        return self._command(utt, self.engine.hear(utt.audio))

    def _work(self) -> None:
        try:
            while True:
                utt = self._queue.get()
                if utt is None:
                    break
                early = self._early
                if early is not None and utt.uid == early[0]:
                    # frase del frasario gia' emessa dal tentativo anticipato
                    if utt.committed or not utt.final:
                        if utt.committed:
                            self._early = None
                        continue
                    self._early = None
                    if len(utt.audio) == early[1]:
                        continue   # chiusa senza che nessuno riprendesse: non c'e' altro da dire
                elif utt.committed:
                    continue
                if not utt.final and not self._queue.empty():
                    continue  # un parziale superato da audio piu' recente non vale il tempo di GPU
                if utt.probe:
                    language = self.engine.detect_language(utt.audio) if self.on_language else ""
                    if language:
                        self.on_language(utt.uid, language)
                    continue
                target = self.target() if callable(self.target) else self.target
                own = self.own_voice
                if own is not None and target == own.lang:
                    # I compagni parlano la tua lingua: niente da tradurre. Si ascoltano solo le frasi che possono
                    # essere un comando a voce, e solo quando i modelli sono liberi dalla chat in arrivo.
                    self._spec = None
                    if utt.final and not self._command_in(utt):
                        self._emit(own.untranslated(utt))
                    continue
                if utt.spec:
                    # Tentativo anticipato: si lavora durante il silenzio che il VAD sta ancora aspettando.
                    if self._spec is not None:
                        self.spec_wasted += 1
                    sub = self._process(dataclasses.replace(utt, final=True, spec=False), target)
                    if sub is not None and sub.via == "frasario" and self.early_phrasebook and not sub.part:
                        # Una frase del frasario e' completa per definizione: esce adesso, senza aspettare
                        # il resto del silenzio. Se qualcuno riprende a parlare e' una frase nuova.
                        self._spec, self._early = None, (utt.uid, len(utt.audio))
                        self.spec_used += 1
                        self.early_used += 1
                        if self.segmenter is not None:
                            self.segmenter.commit(utt.uid, len(utt.audio))
                        self._deliver(utt, sub)
                    else:
                        self._spec = (utt.uid, len(utt.audio), sub)
                    continue
                if not utt.final and self.stream is not None:
                    if not self.engine.partial_due(id(self)):
                        continue   # sta parlando anche l'altro senso: questa trascrizione si salta, la prossima vale doppio
                    sub = self.stream.partial(utt, self.engine, target, self.on_language)   # un pezzo stabile, se c'e'
                    if sub is not None:
                        self._emit(sub)
                    continue
                spec, self._spec = self._spec, None
                if utt.final and spec is not None and spec[:2] == (utt.uid, len(utt.audio)) \
                        and (spec[2] is None or spec[2].tgt_lang in ("", target)):
                    sub = spec[2]   # nessuno ha ripreso a parlare: il risultato e' gia' pronto
                    self.spec_used += 1
                    if sub is not None:
                        now = time.perf_counter()
                        sub.timings["vad_wait_ms"] = (utt.t_closed - utt.t_speech_end) * 1000
                        sub.timings["queue_ms"] = (now - utt.t_closed) * 1000
                        sub.timings["total_ms"] = (now - utt.t_speech_end) * 1000
                else:
                    if spec is not None:
                        self.spec_wasted += 1
                    sub = self._process(utt, target)
                self._deliver(utt, sub)
        except BaseException as exc:
            self.error = exc
        finally:
            self.done.set()
