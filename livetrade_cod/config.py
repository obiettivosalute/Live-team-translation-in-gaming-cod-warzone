"""Configurazione: valori predefiniti, file TOML, override da riga di comando."""
from __future__ import annotations

import dataclasses
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

SAMPLE_RATE = 16000

# Modelli Opus-MT (Helsinki-NLP) gia' convertiti in formato CTranslate2 da terzi su Hugging Face.
# Coppie assenti: si passa dall'inglese (pivot). Al posto del nome si puo' mettere una cartella locale.
_VIA_EN = ["it", "es", "fr", "de", "ru", "pl", "nl", "tr", "uk", "ar", "sv", "ro"]
DEFAULT_MT_MODELS = {f"{l}-en": f"Sams200/opus-mt-{l}-en" for l in _VIA_EN if l != "ro"}
DEFAULT_MT_MODELS.update({f"en-{l}": f"Sams200/opus-mt-en-{l}" for l in _VIA_EN if l not in ("pl", "tr")})
DEFAULT_MT_MODELS.update({
    "es-it": "gaudi/opus-mt-es-it-ctranslate2",
    "de-it": "gaudi/opus-mt-de-it-ctranslate2",
    # Dall'italiano senza passare dall'inglese: meta' del tempo (37 ms contro 79) e rese uguali o migliori su 18
    # frasi di squadra per lingua ("placas" invece di "platos"; il passaggio dall'inglese perdeva mezza frase).
    "it-es": "manancode/opus-mt-it-es-ctranslate2-android",
    "it-fr": "manancode/opus-mt-it-fr-ctranslate2-android",
    "it-de": "manancode/opus-mt-it-de-ctranslate2-android",
    # Portoghese: non c'e' un Opus-MT per la sola coppia. Da tutte le lingue romanze verso l'inglese, e
    # dall'inglese con il segno della lingua voluta in coda al nome (pob = portoghese del Brasile, come la voce).
    "pt-en": "gaudi/opus-mt-roa-en-ctranslate2",
    # Polacco: dal modello per le lingue slave occidentali, con il segno della lingua voluta.
    "en-pl": "gaudi/opus-mt-en-zlw-ctranslate2 >>pol<<",
    "en-tr": "ooeoeo/opus-mt-tc-big-en-tr-ct2-float16",
    "en-pt": "gabrielsmash/opus-mt-tc-big-en-pt-ct2-int8 >>pob<<",
})


@dataclass
class AudioConfig:
    device: str = ""            # indice o parte del nome; vuoto = loopback dell'uscita predefinita
    block_ms: int = 32          # dimensione del blocco di cattura


@dataclass
class VadConfig:
    threshold: float = 0.5      # probabilita' di voce per aprire una frase
    end_silence_ms: int = 250   # silenzio che chiude la frase: parametro principale della latenza. L'interfaccia
                                # parte da 400: a 300, nei registri, una frase su sei riprendeva entro un secondo
    min_speech_ms: int = 120    # sotto questa durata e' rumore, non una frase
    pre_roll_ms: int = 200      # audio tenuto prima dell'inizio rilevato
    max_utterance_s: float = 10.0
    partial_interval_ms: int = 0  # >0: ipotesi parziali durante la frase (costa GPU)
    speculative_ms: int = 180   # >0: il riconoscimento parte gia' dopo questo silenzio, senza aspettare
                                # end_silence_ms; se nessuno riprende a parlare il risultato e' gia' pronto
    lang_probe_ms: int = 700    # parlato dopo cui si riconosce la lingua a frase in corso (serve a --passthrough)
    early_phrasebook: bool = True  # una frase del frasario trovata dal tentativo anticipato esce subito, senza
                                   # aspettare end_silence_ms: e' una frase completa per definizione


@dataclass
class StreamConfig:
    """Modo a flusso (alternativo a quello a frase intera): la traduzione esce a pezzi mentre uno parla.

    Ogni `interval_ms` l'audio della frase in corso viene ritrascritto; le parole su cui due trascrizioni di
    fila concordano sono stabili, e appena chiudono una clausola (virgola, punto) vengono tradotte e dette.
    Costa piu' GPU (una trascrizione ogni intervallo) e traduce pezzi piu' corti, quindi con meno contesto."""
    enabled: bool = False
    interval_ms: int = 600      # ogni quanto si ritrascrive la frase in corso
    min_words: int = 3          # un pezzo piu' corto aspetta il successivo
    max_words: int = 12         # parole stabili senza punteggiatura dopo cui si traduce comunque
    busy_factor: float = 2.0    # con due voci insieme (un compagno e tu) ognuna viene ritrascritta ogni interval_ms per
                                # questo fattore: le trascrizioni non si accavallano sulla GPU, che resta al gioco.
                                # 1 = sempre ogni interval_ms, come fino alla 0.11.1


@dataclass
class AsrConfig:
    backend: str = "whisper"    # whisper = opzione 1, su GPU | parakeet = opzione 2, leggero, su CPU (GPU libera)
    parakeet_model: str = "nemo-parakeet-tdt-0.6b-v3"
    parakeet_quantization: str = "int8"   # int8 = piu' veloce su CPU; vuoto = precisione piena
    model: str = "large-v3-turbo"
    device: str = "auto"        # auto | cuda | cpu
    compute_type: str = "auto"  # auto: int8_float16 su GPU, int8 su CPU
    beam_size: int = 1
    languages: list[str] = field(default_factory=lambda: ["en", "es"])  # lingue attese nel party
    word_confidence: bool = True  # confidenza per parola (serve alla correzione, costa tempo)
    cpu_threads: int = 0
    outside_prob: float = 0.8   # lingua fuori elenco riconosciuta con almeno questa probabilita': non viene forzata
                                # su una delle attese, viene tradotta da quella (se c'e' il modello). 0 = spento
    outside_min_s: float = 0.6  # ... e solo su almeno questi secondi di audio: sotto, il rilevamento e' un tiro a caso
    target_bias: float = 2.0    # la lingua d'arrivo vince se la sua probabilita' x questo fattore supera l'altra:
                                # sbagliare verso "non tradurre" costa meno che tradurre l'italiano dall'"spagnolo"
    recent_weight: float = 2.0  # solo parakeet: su una frase dal testo ambiguo ("Come on.", "Oh no.") pesa la lingua
                                # sentita nelle frasi chiare appena passate. 0 = spento
    recent_sure: float = 0.6    # probabilita' dal testo sopra cui una frase e' "chiara" e non serve altro
    spin_us: int = 0            # solo parakeet: attesa attiva dei thread, in microsecondi. Con 1000 la frase dura il
                                # 20% in meno a macchina libera ma il 20-27% in piu' con tutti i core occupati. 0 = spenta
    spare_wait_ms: int = 150    # i lavori rimandabili (pezzi del modo a flusso, lingua a frase in corso) aspettano i
                                # modelli al massimo cosi', e mai davanti a una frase finita; poi rinunciano
    single_pass: bool = True    # solo whisper: l'encoder gira una volta per frase e dalla stessa uscita escono lingua
                                # e testo. false = API pubblica di faster-whisper (due passaggi con piu' lingue attese);
                                # ci si torna da soli se la libreria installata non ha le funzioni interne che servono
    max_tokens_base: int = 24   # solo whisper, con single_pass: tetto ai token generati = base + per_s x secondi di
    max_tokens_per_s: float = 16.0  # audio. Chi lo tocca e' una ripetizione a vuoto del modello: la frase viene scartata
                                    # (lo era gia', ma dopo 400-700 ms di GPU occupata). 0 = nessun tetto


@dataclass
class TranslateConfig:
    target: str = "it"
    device: str = "cpu"         # cpu | cuda | auto. Opus-MT e' piccolo: su CPU e' veloce e non contende la GPU al gioco
    compute_type: str = "auto"
    beam_size: int = 2
    intra_threads: int = 2      # thread del traduttore su CPU. Due: a macchina libera 7 ms in piu' di quattro, ma con
                                # i core occupati dal gioco quattro thread crollano (mediana 667 ms contro 180).
                                # 0 = decide CTranslate2 (quattro)
    split_sentences: bool = True  # piu' periodi nella stessa frase si traducono uno per volta: in blocco il
                                  # modello ne perdeva uno (31 volte su 36 nelle prove). Un periodo solo: identico
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MT_MODELS))
    backend: str = "opus"       # opus = un modello piccolo per coppia; madlad = un modello grande per tutte le lingue
    madlad_model: str = "SoybeanMilk/madlad400-3b-mt-ct2-int8_float16"
    phrasebook: str = "frasari/warzone.toml"  # frasi di gioco con resa fissa: saltano il traduttore
    phrase_fuzzy: int = 90      # somiglianza minima (0-100) per considerare una frase uguale a una del frasario
    same_text: int = 85         # "traduzione" cosi' simile all'originale = la frase era gia' nella lingua d'arrivo


@dataclass
class RepairConfig:
    glossary: str = "glossaries/warzone.toml"
    low_confidence: float = 0.5   # sotto: si prova la correzione col glossario
    mark_below: float = 0.3       # sotto, e senza correzione: parola marcata come incerta
    fuzzy_threshold: int = 82     # somiglianza minima (0-100) per sostituire
    drop_below: float = 0.45      # frasi brevi con confidenza media sotto questa soglia: scartate
    drop_max_words: int = 3       # "brevi" = fino a questo numero di parole
    drop_interjections: bool = True  # frasi fatte solo di versi ("uh", "oh oh", "mmm"): niente da tradurre ne' da dire
    min_confidence: float = 0.0   # >0: scarta qualunque frase con confidenza media piu' bassa (meno frasi, piu' affidabili)


@dataclass
class OverlayConfig:
    enabled: bool = True
    max_lines: int = 2          # frasi visibili insieme
    hold_s: float = 5.0
    font_px: int = 22
    width_pct: int = 45         # larghezza MASSIMA: il riquadro si stringe attorno al testo
    bottom_pct: int = 14        # distanza dal bordo inferiore, in percentuale dello schermo
    screen: int = 0
    show_source: bool = False   # true: sopra la traduzione compare anche la frase originale, in piccolo
    opacity: int = 140          # sfondo del riquadro, 0 (invisibile) - 255 (nero pieno)
    show_latency: bool = False
    own: bool = True            # senso inverso: una riga a parte dice come ti sentono i compagni (il nome della tua
                                # lingua se passa la tua voce vera, la traduzione se viene detta quella)
    own_hold_s: float = 3.0     # ...e resta visibile per questi secondi


DEFAULT_VOICES = {
    "it": "im_nicola", "en": "am_michael", "es": "em_alex", "fr": "ff_siwis", "pt": "pm_alex",
    # Kokoro non ha queste lingue: voci Piper, scaricate la prima volta che servono (circa 60 MB l'una)
    "de": "de_DE-thorsten-medium", "pl": "pl_PL-darkman-medium", "ru": "ru_RU-natasha-medium",
    "nl": "nl_NL-ronnie-medium", "tr": "tr_TR-dfki-medium", "ar": "ar_JO-clartts-medium",
}


@dataclass
class SpeechConfig:
    """Traduzione parlata (Kokoro; Piper per le lingue che Kokoro non ha)."""
    enabled: bool = False       # voce in cuffia per la chat dei compagni
    device: str = ""            # uscita su cui suona: indice o parte del nome; vuoto = uscita predefinita
    compute: str = "cpu"        # cpu | cuda | auto (cuda richiede onnxruntime-gpu)
    cpu_threads: int = 0        # 0 = decide onnxruntime, ma non piu' di 8 dove ne prenderebbe di piu' (tts.MAX_THREADS)
    speed: float = 1.15         # piu' veloce = la voce occupa meno tempo
    volume: float = 1.0
    max_age_s: float = 3.0      # se la voce partirebbe con piu' di questo ritardo, la frase non viene detta (0 = sempre)
    min_confidence: float = 0.5  # frasi con confidenza media del riconoscimento piu' bassa: solo sottotitolo (0 = spento)
    short_min_confidence: float = 0.6  # soglia piu' severa per le frasi brevi: due parole capite male, dette a voce,
    short_max_words: int = 4           # disturbano piu' di quanto aiutino. Le frasi del frasario non sono toccate.
                                       # Era 0.7: nei registri toglieva la voce a frasi brevi giuste ("Where we
                                       # going?", "Down there.") e la traduzione parlata sembrava interrompersi
    passthrough: bool = False   # fa sentire in cuffia anche la voce originale catturata, in diretta
    passthrough_volume: float = 1.0
    passthrough_duck: float = 0.35  # volume della voce originale mentre parla la voce tradotta
    passthrough_foreign: float = 0.15  # volume della voce originale quando la frase in corso e' in lingua straniera
    cache_phrases: int = 300    # frasi sintetizzate tenute in memoria: una frase ripetuta parte senza sintesi
    backlog_speed: float = 1.4  # velocita' usata quando c'e' gia' una voce che sta suonando (coda)
    first_chunk_chars: int = 18  # il primo pezzo sintetizzato e' corto: la voce parte prima
    chunk_chars: int = 40
    prewarm_phrasebook: bool = True  # all'avvio, in sottofondo, sintetizza le rese del frasario: la prima volta
                                     # che una frase di gioco viene detta la voce parte senza sintesi
    cache_dir: str = "voce_cache"    # dove restano su disco le voci del frasario gia' sintetizzate; vuoto = solo memoria
    prewarm_pause_s: float = 1.0     # dopo una voce dal vivo la preparazione del frasario aspetta cosi' prima di
                                     # riprendere: il resto della frase arriva subito e deve trovare la strada libera
    trim_db: float = -40.0      # silenzio tolto in testa e in coda alla voce sintetica: il suono comincia dove supera
                                # questo livello rispetto al picco del pezzo. 0 = non tagliare
    trim_lead_ms: float = 10.0  # ...e se ne tengono questi millisecondi prima del primo suono
    trim_tail_ms: float = 100.0  # ...e questi dopo l'ultimo
    speak_untranslated: bool = False  # di' anche le frasi gia' nella lingua d'arrivo
    voices: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_VOICES))
    model_repo: str = "fastrtc/kokoro-onnx"   # copia su Hugging Face dei file pubblicati da kokoro-onnx
    model_file: str = "kokoro-v1.0.onnx"
    voices_file: str = "voices-v1.0.bin"
    model_path: str = ""        # file locali al posto del download
    voices_path: str = ""
    csv: str = "timings_voce.csv"
    # Senso inverso: il tuo microfono, tradotto, su un microfono virtuale
    mic: str = ""               # tuo microfono vero: indice o parte del nome; vuoto = senso inverso spento
    mic_language: str = "it"
    mic_target: str = "en"      # lingua in cui ti sentono i compagni; "auto" = quella dell'ultimo compagno che ha parlato
    mic_output: str = "CABLE Input"  # uscita che fa da microfono virtuale (VB-CABLE)
    mic_csv: str = "timings_voce_mic.csv"
    mic_direct: bool = False    # con mic_target = "auto": se l'ultimo compagno sentito parla la tua lingua, sul
                                # microfono virtuale passa la tua voce vera in diretta invece di quella tradotta
    mic_direct_volume: float = 1.0
    mic_direct_min_words: int = 3   # ...e la lingua cambia solo su frasi di almeno queste parole, capite con
                                    # confidenza media di almeno min_confidence: "No." e "Ok" non dicono che lingua e'
    mic_min_confidence: float = 0.3  # senso inverso: confidenza minima per dire tradotta una tua frase, lunga o corta.
                                # Piu' bassa che per i compagni: la' resta il sottotitolo, qui l'alternativa e' una
                                # frase in una lingua che non capiscono. Nei registri tra 0,3 e 0,6 il testo e' quasi
                                # sempre giusto ("Si parte.", "E perche'?"), sotto 0,3 e' rumore
    mic_fallback: bool = True   # una tua frase che non viene detta tradotta (non capita, incerta, senza traduzione)
                                # passa sul microfono virtuale con la tua voce vera, invece di andare persa


# Voci per compagno, scelte con una prova: ogni voce di Kokoro ha letto tre frasi in ogni lingua, il
# riconoscitore le ha ritrascritte (tenute quelle capite almeno al 93%) e tra queste si sono prese le piu'
# diverse tra loro secondo il modello delle impronte. Prima le voci nate per quella lingua.
DEFAULT_SPEAKER_VOICES = {
    "it": ["im_nicola", "if_sara", "am_puck", "bf_emma"],
    "en": ["am_michael", "af_bella", "am_eric", "bm_lewis"],
    "es": ["em_alex", "ef_dora", "af_bella", "am_puck"],
    "fr": ["ff_siwis", "bm_george", "af_river", "af_alloy"],
    "pt": ["pm_alex", "pf_dora", "bf_lily", "af_bella"],
}


@dataclass
class SpeakerConfig:
    """Riconoscimento di chi parla: ogni compagno ha una lettera e una voce sintetica sua."""
    enabled: bool = False
    model_repo: str = "Wespeaker/wespeaker-voxceleb-resnet34-LM"   # 26 MB, licenza CC-BY-4.0
    model_file: str = "voxceleb_resnet34_LM.onnx"
    model_path: str = ""        # file locale al posto del download
    cpu_threads: int = 0        # 0 = quattro
    same: float = 0.5           # somiglianza (coseno) da cui la frase e' di un compagno gia' sentito
    new: float = 0.3            # ...sotto cui e' di sicuro qualcun altro: nasce un compagno nuovo
    min_s: float = 0.8          # frasi piu' corte: impronta inaffidabile, vale l'ultimo compagno riconosciuto
    new_min_s: float = 1.2      # un compagno nuovo nasce solo da una frase di almeno questi secondi
    max_speakers: int = 6
    # Voci per lingua d'arrivo, in ordine: la prima al compagno A, la seconda al B... Kokoro ha solo due voci
    # italiane; le altre sono voci nate per un'altra lingua che leggono l'italiano con un leggero accento.
    voices: dict[str, list[str]] = field(default_factory=lambda: {k: list(v) for k, v in DEFAULT_SPEAKER_VOICES.items()})


@dataclass
class Config:
    audio: AudioConfig = field(default_factory=AudioConfig)
    vad: VadConfig = field(default_factory=VadConfig)
    stream: StreamConfig = field(default_factory=StreamConfig)
    asr: AsrConfig = field(default_factory=AsrConfig)
    translate: TranslateConfig = field(default_factory=TranslateConfig)
    repair: RepairConfig = field(default_factory=RepairConfig)
    overlay: OverlayConfig = field(default_factory=OverlayConfig)
    speech: SpeechConfig = field(default_factory=SpeechConfig)
    speakers: SpeakerConfig = field(default_factory=SpeakerConfig)
    timings_csv: str = "timings.csv"
    session_log: str = ""       # un file JSONL che viene riscritto a ogni avvio (vecchio comportamento); vuoto = niente
    # Servizio di raccolta del progetto (codice in server/). Riceve qualcosa SOLO da chi mette la spunta
    # nell'interfaccia. Vuoto = l'invio non e' nemmeno selezionabile.
    share_url: str = "https://livetrad-raccolta.livetrad.workers.dev"
    registry_dir: str = "registro"  # un file per sessione, mai sovrascritto: serve a `livetrade-cod analyze`; vuoto = niente
    # Priorita' del motore in Windows: normal | above_normal | high. In ogni caso il motore chiede di non essere
    # rallentato come attivita' in sottofondo (vedi runtime.favor_process); alzare la priorita' aiuta quando il
    # gioco occupa tutti i core, ma gli toglie tempo.
    priority: str = "normal"


def load_config(path: str | None) -> Config:
    cfg = Config()
    if not path:
        return cfg
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    for section, values in data.items():
        if not hasattr(cfg, section):
            raise ValueError(f"Sezione sconosciuta nel file di configurazione: [{section}]")
        target = getattr(cfg, section)
        if not dataclasses.is_dataclass(target):
            setattr(cfg, section, values)
            continue
        for key, value in values.items():
            if not hasattr(target, key):
                raise ValueError(f"Chiave sconosciuta: [{section}] {key}")
            if isinstance(getattr(target, key), dict):  # tabelle (modelli, voci): si aggiunge ai predefiniti
                getattr(target, key).update(value)
            else:
                setattr(target, key, value)
    return cfg
