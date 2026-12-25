"""Lingua dell'interfaccia: segue «la tua lingua».

Le scritte nel codice sono in italiano; qui c'e' la resa inglese, e in `lang/<codice>.json` quella delle
altre lingue ({"names": {codice: nome della lingua}, "strings": {scritta italiana: resa}}). Cio' che in una
lingua manca esce in inglese. Per aggiungere una lingua basta un nuovo file JSON: i test controllano che
abbia tutte le scritte e gli stessi segnaposto.
"""
from __future__ import annotations

import json
from pathlib import Path

_lang = "en"

# Detto a chi sceglie il modo a flusso, nell'interfaccia e all'avvio del motore. Misurato sullo stesso audio (un
# compagno e il microfono insieme, Whisper): scheda video al 12,4% di media contro il 5,6% del modo a frase intera.
STREAM_WARNING = ("Attenzione: il modo a flusso impegna molto di più la scheda video (nelle prove più del doppio; con "
                  "Parakeet, il processore). Se in partita noti piccoli scatti del gioco, torna al modo a frase intera.")

LANG_NAMES = {
    "it": {"it": "Italiano", "en": "Inglese", "es": "Spagnolo", "fr": "Francese", "de": "Tedesco", "pt": "Portoghese",
           "pl": "Polacco", "ru": "Russo", "nl": "Olandese", "tr": "Turco"},
    "en": {"it": "Italian", "en": "English", "es": "Spanish", "fr": "French", "de": "German", "pt": "Portuguese",
           "pl": "Polish", "ru": "Russian", "nl": "Dutch", "tr": "Turkish"},
}

EN = {
    # intestazione e stato
    "RADIO DA CAMPO · TRADUTTORE DI SQUADRA": "FIELD RADIO · SQUAD TRANSLATOR",
    "FERMO": "STANDBY", "IN ASCOLTO": "LISTENING", "CARICO I MODELLI": "LOADING MODELS",
    "CHIUSURA IN CORSO": "SHUTTING DOWN",
    "TRADUZIONE": "TRANSLATION", "REGISTRO": "LOG BOOK", "CONDIVISIONE": "SHARING",
    "traduzione live della chat di gioco": "live translation of game voice chat",
    # lingue
    "LINGUE": "LANGUAGES", "La tua:": "Yours:", "Compagni:": "Teammates:",
    "La tua lingua:": "Your language:", "Lingue dei compagni:": "Teammates' languages:",
    "1. Che lingue si parlano": "1. Which languages are spoken",
    "Tutto viene tradotto verso la tua lingua; chi la parla già non viene tradotto e lo senti com'è. Meno lingue "
    "dei compagni = riconoscimento più sicuro. La traduzione a voce esiste per italiano, inglese, spagnolo, "
    "francese e portoghese; per le altre restano i sottotitoli.":
        "Everything is translated into your language; teammates who already speak it are not translated and you "
        "hear them as they are. Fewer teammate languages = more reliable recognition. Spoken translation exists "
        "for Italian, English, Spanish, French and Portuguese; other languages get subtitles only.",
    # linea audio
    "ASCOLTO DELLA CHAT VOCALE": "VOICE CHAT INPUT",
    "2. Da dove ascoltare la chat vocale": "2. Where to listen to the voice chat",
    "Linea dedicata alla chat vocale (consigliata)": "Dedicated voice chat line (recommended)",
    "Linea generale: tutto ciò che esce dalle cuffie": "General line: everything that plays in your headset",
    "nessuna uscita libera trovata": "no free output found",
    "In Warzone: Impostazioni › Audio › Chat vocale › Dispositivo di uscita della chat vocale = «{line}». L'audio "
    "del gioco resta sulle cuffie. Il programma ascolta solo quella linea: riceve le voci senza spari e passi, e "
    "ti fa sentire in cuffia sia l'originale sia la traduzione.":
        "In Warzone: Settings › Audio › Voice Chat › Voice Chat Output Device = “{line}”. Game audio stays on your "
        "headset. The program listens to that line only: it gets the voices without gunfire and footsteps, and "
        "plays both the original and the translation in your headset.",
    "Non c'è un'uscita audio libera su questo PC. Per avere la linea dedicata installa VB-CABLE "
    "(vb-audio.com/Cable, gratuito) e riapri il programma. Intanto si usa la linea generale: il riconoscimento "
    "sente anche spari e musica, e mentre parla la voce tradotta l'ascolto si ferma.":
        "There is no free audio output on this PC. For a dedicated line install VB-CABLE (vb-audio.com/Cable, "
        "free) and reopen the program. Meanwhile the general line is used: recognition also hears gunfire and "
        "music, and listening pauses while the translated voice is speaking.",
    "In Warzone non cambi niente. Il programma ascolta tutto ciò che esce dalle cuffie: sente anche spari e "
    "musica, quindi capisce peggio, e mentre parla la voce tradotta l'ascolto si ferma (altrimenti tradurrebbe "
    "se stesso).":
        "Nothing to change in Warzone. The program listens to everything that plays in your headset: it also "
        "hears gunfire and music, so it understands less, and listening pauses while the translated voice is "
        "speaking (otherwise it would translate itself).",
    "Warzone va messo in «finestra senza bordi»: in schermo intero esclusivo i sottotitoli non si vedono.":
        "Set Warzone to “borderless window”: subtitles are not visible in exclusive fullscreen.",
    "cavo virtuale: fatto apposta": "virtual cable: made for this",
    "uscita digitale: va bene se non c'è niente collegato": "digital output: fine if nothing is plugged in",
    "uscita di uno schermo: va bene solo se lo schermo non ha casse accese":
        "monitor output: only if the monitor's speakers are off",
    "altra uscita: va bene solo se non ci ascolti niente": "other output: only if you don't listen on it",
    "(non collegato)": "(not connected)",
    # opzioni
    "COSA VUOI": "WHAT YOU WANT",
    "Sottotitoli sopra il gioco": "Subtitles over the game",
    "con la frase originale": "with the original phrase", "con i millisecondi": "with milliseconds",
    "Traduzione detta in cuffia": "Translation spoken in your headset",
    "Traduzione detta in cuffia (nessuna voce per questa lingua: solo sottotitoli)":
        "Translation spoken in your headset (no voice for this language: subtitles only)",
    "Voce originale in diretta (chi parla la tua lingua lo senti com'è)":
        "Original voice live (you hear teammates who speak your language as they are)",
    "su:": "on:", "Uscita predefinita ({name})": "Default output ({name})", "cuffie": "headset",
    "Riconoscitore:": "Recognizer:",
    "Whisper — più preciso, usa la scheda video": "Whisper — more accurate, uses the graphics card",
    "Parakeet — leggero, usa la CPU, scheda video libera per il gioco":
        "Parakeet — lightweight, uses the CPU, graphics card left to the game",
    "Fine frase dopo:": "End of phrase after:",
    "Modo:":
        "Mode:",
    "A frase intera — traduce quando chi parla si ferma":
        "Whole phrase — translates when the speaker stops",
    "A flusso — traduce a pezzi mentre parla (usa di più la scheda video)":
        "Streaming — translates in chunks while they talk (uses the graphics card more)",
    "Attenzione: il modo a flusso impegna molto di più la scheda video (nelle prove più del doppio; con Parakeet, il processore). Se in partita noti piccoli scatti del gioco, torna al modo a frase intera.":
        "Warning: streaming mode loads the graphics card much more (more than twice as much in our tests; with Parakeet, the processor). If you notice small stutters in the game, go back to whole-phrase mode.",
    "A flusso: la traduzione di una frase lunga comincia prima che sia finita. I pezzi sono più corti, quindi tradotti con meno contesto.":
        "Streaming: the translation of a long phrase starts before it is over. Chunks are shorter, so they are translated with less context.",
    "Modo a flusso: la traduzione esce a pezzi mentre uno parla (una trascrizione ogni {ms} ms).":
        "Streaming mode: the translation comes out in chunks while someone is talking (one transcription every {ms} ms).",
    "Voce: {n} voci del frasario pronte in memoria ({new} sintetizzate ora, le altre lette dal disco).":
        "Voice: {n} phrasebook phrases ready in memory ({new} synthesized now, the rest read from disk).",
    "Frasario: {n} frasi uscite in anticipo, senza aspettare la fine del silenzio.":
        "Phrasebook: {n} phrases delivered early, without waiting for the end of the silence.",
    "Modo a flusso: {n} pezzi tradotti mentre la frase era ancora in corso.":
        "Streaming mode: {n} chunks translated while the phrase was still being spoken.",
    "Silenzio che chiude la frase. Più basso = traduzione prima, ma frasi spezzate alle pause.":
        "Silence that ends a phrase. Lower = earlier translation, but phrases get split at pauses.",
    "LA TUA VOCE TRADOTTA VERSO I COMPAGNI (RICHIEDE VB-CABLE)": "YOUR VOICE TRANSLATED FOR TEAMMATES (NEEDS VB-CABLE)",
    "Microfono:": "Microphone:", "Microfono predefinito": "Default microphone",
    "ti sentono in:": "they hear you in:", "microfono virtuale:": "virtual microphone:",
    "AVVIA": "START", "FERMA": "STOP", "CONFIGURAZIONE GUIDATA": "SETUP WIZARD",
    "Qui compaiono le frasi riconosciute, le traduzioni e i tempi.":
        "Recognized phrases, translations and timings appear here.",
    "Scheda audio non leggibile: {error}": "Cannot read the sound card: {error}",
    "Carico i modelli… (al primo avvio li scarica: può volerci qualche minuto)":
        "Loading models… (the first run downloads them: this can take a few minutes)",
    "Configurazione salvata.": "Setup saved.",
    # procedura guidata
    "prima configurazione": "first setup", "Indietro": "Back", "Avanti": "Next", "Fine": "Finish",
    "3. Aiutare a migliorare le traduzioni": "3. Help improve the translations",
    # condivisione
    "Il registro delle frasi resta sempre sul tuo PC. Con questa spunta, alla fine di ogni sessione viene inviato "
    "a chi mantiene il progetto il solo testo: frase riconosciuta, traduzione, lingua, quante volte è comparsa e "
    "quanto il riconoscitore ne era sicuro. Serve a far crescere il frasario e a correggere le traduzioni "
    "sbagliate.\n\nNon vengono inviati audio, orari, nomi dei dispositivi o dati del PC. Attenzione: sono "
    "trascrizioni di ciò che dicono anche i tuoi compagni, che non sanno di essere trascritti. Puoi vedere prima "
    "cosa partirebbe e togliere la spunta quando vuoi.":
        "The phrase log always stays on your PC. With this switch on, at the end of each session only text is "
        "sent to the project maintainers: recognized phrase, translation, language, how many times it occurred "
        "and how confident the recognizer was. It is used to grow the phrasebook and fix wrong translations.\n\n"
        "No audio, timestamps, device names or PC data are sent. Note: these are transcripts of what your "
        "teammates say too, and they don't know they are being transcribed. You can preview what would be sent "
        "and switch this off at any time.",
    "Invia automaticamente il testo delle frasi alla fine di ogni sessione":
        "Automatically send the phrase text at the end of each session",
    "In questa versione non c'è ancora un indirizzo di raccolta: non viene inviato niente.":
        "This version has no collection address yet: nothing is sent.",
    "Indirizzo di raccolta: {url}": "Collection address: {url}",
    "Mostra cosa verrebbe inviato per l'ultima sessione": "Show what would be sent for the last session",
    "Nessuna sessione nel registro.": "No sessions in the log book.",
    "Condivisione: {n} frasi inviate.": "Sharing: {n} phrases sent.",
    "Condivisione non riuscita ({error}). Le frasi restano nel registro.":
        "Sharing failed ({error}). The phrases stay in the log book.",
    # registro
    "Sessioni": "Sessions", "Analizza tutto": "Analyze all", "Apri la cartella": "Open folder",
    "Elimina la sessione": "Delete session",
    "Ora": "Time", "Lingua": "Language", "Detto": "Said", "Tradotto": "Translated", "Come": "How",
    "Sicurezza": "Confidence", "(tu)": "(you)",
    "frasario": "phrasebook", "traduttore": "translator", "già nella tua lingua": "already in your language",
    "non tradotta": "not translated",
    "Analisi del registro": "Log book analysis",
    "Eliminare definitivamente la sessione {name}?": "Permanently delete session {name}?",
    # aggiornamenti
    "AGGIORNA": "UPDATE",
    "È disponibile la versione {new} (hai la {old}). {notes}": "Version {new} is available (you have {old}). {notes}",
    "Ferma la traduzione prima di aggiornare.": "Stop the translation before updating.",
    "Aggiornamento in corso… non chiudere il programma.": "Updating… do not close the program.",
    "Aggiornamento non riuscito: {error}": "Update failed: {error}",
    "Aggiornamento completato ({what}). Il programma si riavvia.": "Update complete ({what}). The program will restart.",
    "{n} file aggiornati": "{n} files updated",
    "aggiornato con git pull": "updated with git pull",
    "git pull non riuscito: {error}": "git pull failed: {error}",
    "; ATTENZIONE: installazione delle dipendenze non riuscita, rilancia install.bat":
        "; WARNING: installing the dependencies failed, run install.bat again",
    "Traduzioni aggiornate: {files}. Valgono dal prossimo avvio.": "Translations updated: {files}. They apply from the next start.",
    "Aggiornamento del frasario non riuscito ({error}).": "Phrasebook update failed ({error}).",
}


# messaggi del motore (il riquadro in basso dell'interfaccia e il terminale)
EN.update({
    'Carico i modelli ({name}; lingue {langs} -> {target})...':
        'Loading models ({name}; languages {langs} -> {target})...',
    'Modelli pronti in {s} s: riconoscimento su {dev} ({ct}), traduttore su {mt}, frasario {n} frasi.':
        'Models ready in {s} s: recognition on {dev} ({ct}), translator on {mt}, phrasebook {n} phrases.',
    'ATTENZIONE: nessun modello per {src}->{target}: quella lingua resta non tradotta.':
        'WARNING: no model for {src}->{target}: that language stays untranslated.',
    'Sorgente audio: {name}':
        'Audio source: {name}',
    'Registro della sessione: {path}':
        'Session log: {path}',
    'Voce sintetica pronta in {s} s su {dev}.':
        'Synthetic voice ready in {s} s on {dev}.',
    "Kokoro non ha una voce per '{lang}'. Voci: {voices}":
        "Kokoro has no voice for '{lang}'. Voices: {voices}",
    'Voce tradotta su: {name}':
        'Translated voice on: {name}',
    'ATTENZIONE: la voce suona sulla stessa uscita che viene catturata. La cattura viene azzerata mentre la voce parla: ciò che i compagni dicono in quel momento va perso. Meglio la chat vocale su un dispositivo separato.':
        'WARNING: the voice plays on the same output that is being captured. Capture is muted while the voice speaks: whatever teammates say in that moment is lost. Better to put the voice chat on a separate device.',
    "ATTENZIONE: --passthrough ignorato: l'uscita catturata è la stessa su cui suonerebbe (la voce originale la senti già).":
        'WARNING: --passthrough ignored: the captured output is the same one it would play on (you already hear the original voice).',
    'Voce originale in diretta su: {name}':
        'Original voice live on: {name}',
    "Voce originale: piena per '{lang}', abbassata a {gain} quando la frase è in un'altra lingua (riconosciuta dopo circa {ms} ms di parlato).":
        "Original voice: full volume for '{lang}', lowered to {gain} when the phrase is in another language (detected after about {ms} ms of speech).",
    'Nessun modello di traduzione {src}->{target}.':
        'No translation model for {src}->{target}.',
    'Senso inverso: {mic} ({src}) -> {target} -> {out}':
        'Reverse direction: {mic} ({src}) -> {target} -> {out}',
    'In ascolto. Ctrl+C per uscire.':
        'Listening. Ctrl+C to quit.',
    'Frasario: {hits} ricerche su {total} risolte senza traduttore (contano anche i tentativi anticipati).':
        'Phrasebook: {hits} of {total} lookups resolved without the translator (early attempts count too).',
    'Riconoscimento anticipato: {used} frasi pronte in anticipo, {wasted} tentativi buttati (qualcuno ha ripreso a parlare).':
        'Early recognition: {used} phrases ready ahead of time, {wasted} attempts discarded (someone resumed talking).',
    'Voce: {n} pezzi presi dalla memoria invece di essere sintetizzati.':
        'Voice: {n} chunks taken from memory instead of being synthesized.',
    'Voce originale in diretta: {n} blocchi scartati':
        'Original voice live: {n} blocks dropped',
    'Nota: con --fast contano solo asr_ms, repair_ms e mt_ms; attese e totale non sono realistici.':
        'Note: with --fast only asr_ms, repair_ms and mt_ms are meaningful; waits and total are not realistic.',
    'Tempi per frase salvati in {path}':
        'Per-phrase timings saved in {path}',
    'ERRORE: {error}':
        'ERROR: {error}',
    '      audio {a}s | attesa VAD {v} | coda {q} | ASR {asr} | glossario {g} | MT {mt} | totale {tot} ms':
        '      audio {a}s | VAD wait {v} | queue {q} | ASR {asr} | glossary {g} | MT {mt} | total {tot} ms',
    'Nessuna frase riconosciuta.':
        'No phrases recognized.',
    'Frasi: {n}':
        'Phrases: {n}',
    'stadio':
        'stage',
    'mediana':
        'median',
    'total_ms = dalla fine del parlato al sottotitolo pronto (include vad_wait_ms).':
        'total_ms = from end of speech to subtitle ready (includes vad_wait_ms).',
    'Voce ({label}, {dev}) -> {out}: {n} frasi dette':
        'Voice ({label}, {dev}) -> {out}: {n} phrases spoken',
    ', {n} saltate perché in ritardo di oltre {s} s':
        ', {n} skipped because more than {s} s late',
    ', {n} non dette perché riconosciute con confidenza sotto {c}':
        ', {n} not spoken because recognized with confidence below {c}',
    ", {n} senza voce per la lingua '{lang}'":
        ", {n} with no voice for language '{lang}'",
    'voice_total_ms = dalla fine del parlato al primo audio consegnato al dispositivo.':
        'voice_total_ms = from end of speech to first audio delivered to the device.',
    'tts_first_ms = sintesi del primo pezzo; wait_ms = attesa della sintesi dietro la frase precedente;':
        'tts_first_ms = synthesis of the first chunk; wait_ms = synthesis waiting behind the previous phrase;',
    'play_wait_ms = attesa che la voce precedente finisca di suonare.':
        'play_wait_ms = waiting for the previous voice to finish playing.',
    'ascolto':
        'listening',
    'microfono':
        'microphone',
    "Nessuna uscita audio contiene '{spec}'.":
        "No audio output contains '{spec}'.",
    "Nessun dispositivo audio contiene '{spec}'.":
        "No audio device contains '{spec}'.",
    '[vad] Silero non disponibile ({error}); uso il rilevatore a energia.':
        '[vad] Silero not available ({error}); using the energy detector.',
    'ATTENZIONE: voce su GPU richiesta ma onnxruntime-gpu non è installato: uso la CPU.':
        'WARNING: voice on GPU requested but onnxruntime-gpu is not installed: using the CPU.',
    'ingresso':
        'input',
    '{name}, muta mentre parla la voce sintetica':
        '{name}, muted while the synthetic voice speaks',
    '{name}, originale in diretta su {out}':
        '{name}, original live on {out}',
})

EN.update({
    "Auto (lingua dell'ultimo compagno)": "Auto (last teammate's language)",
    'Ti sentono in: {lang}': 'They hear you in: {lang}',
    "Riconosci chi parla: una lettera e una voce diversa per ogni compagno":
        "Recognize who is speaking: a letter and a different voice for each teammate",
    "Dall'impronta della voce: il compagno A ha sempre la stessa voce, il B un'altra. Sulle frasi molto corte vale l'ultimo compagno riconosciuto. Le lettere valgono per la sessione.":
        "From the voice print: teammate A always has the same voice, B another one. On very short phrases the last recognized teammate is used. Letters last for the session.",
    "Riconoscimento di chi parla attivo: ogni compagno ha una lettera (A, B, C…) e una voce sua.":
        "Speaker recognition on: each teammate gets a letter (A, B, C…) and a voice of their own.",
    "ATTENZIONE: riconoscimento di chi parla non disponibile ({error}): una voce sola per tutti.":
        "WARNING: speaker recognition unavailable ({error}): one voice for everyone.",
    "Compagni distinti dalla voce: {n} ({unsure} frasi attribuite senza certezza).":
        "Teammates told apart by voice: {n} ({unsure} phrases assigned without certainty).",
    "Auto + la tua voce vera con chi parla la tua lingua": "Auto + your real voice with those who speak your language",
    "Ti sentono con la tua voce vera": "They hear your real voice",
    "Voce vera in diretta su {out} quando l'ultimo compagno sentito parla la tua lingua ({lang}); tradotta con gli altri.":
        "Real voice live on {out} when the last teammate heard speaks your language ({lang}); translated for the others.",
})

EN.update({
    "Sentita una lingua fuori elenco: {lang}. Aggiungila tra le lingue dei compagni per riconoscerla meglio.":
        "Heard a language that is not in your list: {lang}. Add it to the teammates' languages so it is recognized better.",
    "ATTENZIONE: senso inverso spento: {error} Per far sentire la tua voce tradotta ai compagni serve un microfono virtuale (VB-CABLE).":
        "WARNING: reverse direction is off: {error} To let teammates hear your translated voice you need a virtual microphone (VB-CABLE).",
    "Installa la linea dedicata (VB-CABLE)":
        "Install the dedicated line (VB-CABLE)",
    "VB-CABLE è un driver audio gratuito di VB-Audio. Viene scaricato dal sito ufficiale (vb-audio.com) e installato dal suo installatore: Windows chiederà la conferma da amministratore. Vuoi procedere?":
        "VB-CABLE is a free audio driver by VB-Audio. It is downloaded from the official site (vb-audio.com) and installed by its own installer: Windows will ask for administrator confirmation. Do you want to proceed?",
    "Scarico VB-CABLE dal sito ufficiale…":
        "Downloading VB-CABLE from the official site…",
    "Si è aperto l'installatore di VB-CABLE: premi «Install Driver», poi riavvia il PC e riapri livetrade-cod. La linea «CABLE Input» comparirà tra quelle disponibili.":
        "The VB-CABLE installer has opened: press «Install Driver», then restart the PC and reopen livetrade-cod. The «CABLE Input» line will appear among the available ones.",
    "Installazione di VB-CABLE non riuscita ({error}). Si apre la pagina da cui scaricarlo a mano.":
        "VB-CABLE installation failed ({error}). Opening the page where you can download it by hand.",
    "Crea un'uscita audio in più da dedicare alla chat vocale.":
        "Creates one more audio output to dedicate to voice chat.",
    "VB-CABLE non è installato: senza microfono virtuale i compagni non possono sentire la tua voce tradotta.":
        "VB-CABLE is not installed: without a virtual microphone teammates cannot hear your translated voice.",
    "Contributi ricevuti: {n} nuovi, salvati in {dir}.":
        "Contributions received: {n} new, saved in {dir}.",
    "Contributi: nessuno nuovo.":
        "Contributions: nothing new.",
    "Contributi non scaricati ({error}).":
        "Contributions not downloaded ({error}).",
})

# 0.11.0: la tua voce non va mai persa, sottotitoli di cio' che dici
EN.update({
    ", di cui {n} con la tua voce vera (non tradotte)":
        ", {n} of them with your real voice (not translated)",
    "Le tue frasi: {said} dette tradotte, {live} con la tua voce vera in diretta, {again} con la tua voce vera perché non tradotte, {lost} non dette.":
        "Your phrases: {said} spoken translated, {live} with your real voice live, {again} with your real voice because not translated, {lost} not spoken.",
    "Precedenza alle frasi finite: {n} lavori rimandabili lasciati perdere perché i modelli erano occupati.":
        "Finished phrases first: {n} deferrable jobs dropped because the models were busy.",
    "Una tua frase che non viene detta tradotta (non capita, incerta o senza traduzione) passa con la tua voce vera: niente va perso.":
        "A phrase of yours that is not spoken translated (not understood, uncertain or without a translation) goes through with your real voice: nothing is lost.",
    "la tua voce vera":
        "your real voice",
    "la tua voce vera, in diretta":
        "your real voice, live",
    "la tua voce vera ({why})":
        "your real voice ({why})",
    "non detta ({why})":
        "not spoken ({why})",
    "non detta":
        "not spoken",
    "TU":
        "YOU",
    "frase non capita":
        "phrase not understood",
    "traduzione incerta":
        "uncertain translation",
    "nessuna traduzione":
        "no translation",
    "nessuna voce per quella lingua":
        "no voice for that language",
    "Mostra nei sottotitoli come ti sentono: la tua lingua se passa la tua voce vera, la traduzione se viene detta quella":
        "Show in the subtitles how teammates hear you: your language when your real voice goes through, the translation when that is spoken",
    "Sottotitoli di ciò che dici: la tua lingua oppure la traduzione detta":
        "Subtitles for what you say: your language or the spoken translation",
    "[asr] percorso veloce non disponibile ({error}): uso l'API pubblica.":
        "[asr] fast path not available ({error}): using the public API.",
})

# 0.12.0: comandi a voce
EN.update({
    "sempre in {lang}": "always in {lang}",
    "automatico": "automatic",
    "{lang}: traduzione o voce non disponibile": "{lang}: no translation or voice available",
    "sempre in {lang} (carico il modello…)": "always in {lang} (loading the model…)",
    "comando non capito: ripeti con la lingua": "command not understood: repeat it with the language",
    "Comandi a voce: «Claude, traduci in inglese» blocca la lingua in cui ti sentono, «Claude, traduci in auto» "
    "torna alla scelta di partenza.":
        "Voice commands: “Claude, translate to Spanish” locks the language they hear you in, “Claude, translate to "
        "auto” goes back to the starting choice.",
})

missing: set[str] = set()      # scritte chieste e non trovate: serve ai test
_table: dict[str, str] = EN
_names: dict[str, str] = LANG_NAMES["en"]


def available() -> list[str]:
    """Lingue in cui l'interfaccia e' tradotta."""
    return ["it", "en"] + sorted(f.stem for f in (Path(__file__).parent / "lang").glob("*.json"))


def set_language(target: str) -> None:
    """Interfaccia nella lingua dell'utente; se manca la traduzione, in inglese."""
    global _lang, _table, _names
    file = Path(__file__).parent / "lang" / f"{target}.json"
    if target == "it":
        _lang, _table, _names = "it", {}, LANG_NAMES["it"]
    elif target != "en" and file.is_file():
        data = json.loads(file.read_text(encoding="utf-8"))
        _lang, _table, _names = target, {**EN, **data.get("strings", {})}, {**LANG_NAMES["en"], **data.get("names", {})}
    else:
        _lang, _table, _names = "en", EN, LANG_NAMES["en"]


def language() -> str:
    return _lang


def t(text: str, **values) -> str:
    out = text
    if _lang != "it":
        out = _table.get(text)
        if out is None:
            missing.add(text)
            out = text
    return out.format(**values) if values else out


def language_names(code: str) -> dict[str, str]:
    """I nomi delle lingue detti nella lingua `code`, qualunque sia quella dell'interfaccia."""
    file = Path(__file__).parent / "lang" / f"{code}.json"
    if code in LANG_NAMES or not file.is_file():
        return LANG_NAMES.get(code, LANG_NAMES["en"])
    return json.loads(file.read_text(encoding="utf-8")).get("names", {})


def lang_name(code: str) -> str:
    return _names.get(code, code.upper())
