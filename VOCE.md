# Traduzione parlata

Aggiunge alla catena dei sottotitoli uno stadio di sintesi vocale (Kokoro, modello ONNX, in locale).
Due sensi, attivabili separatamente:

- **Ascolto** (`--speak`): la chat dei compagni, tradotta in italiano, viene detta nelle tue cuffie.
- **Senso inverso** (`--mic`): parli in italiano, i compagni sentono una voce sintetica nella loro
  lingua su un microfono virtuale. Richiede VB-CABLE.

Non tocca il processo del gioco: solo dispositivi audio di Windows (WASAPI).

## Stato: cosa è stato provato e cosa no

| Parte | Stato |
|---|---|
| Sintesi Kokoro in it, en, es, fr | **Provata** in Linux su CPU. L'audio prodotto, ritrascritto con Whisper, torna al testo di partenza |
| Catena completa su file, nei due sensi, con uscita su file WAV | **Provata** in Linux su CPU |
| Salto delle frasi in ritardo, blocco anti-eco, volume per lingua, memoria delle frasi | **Provati** con test unitari |
| Ascolto in partita con chat su S/PDIF e voce in cuffia | **Provato** in una sessione su un PC (RTX 5070 Ti) |
| Riproduzione su `CABLE Input` (microfono virtuale) | **Non provata** |
| Volume dell'originale per lingua (`--passthrough`) in partita | **Provato** in una sessione: l'audio era a scatti. Causa trovata (la riproduzione aggiungeva campioni a ogni blocco) e corretta; su file di prova i blocchi scartati passano da 190 a 0. Da riprovare in partita |
| Voci Piper in de, pl, ru, nl, tr, ar | **Provate** su Windows, CPU, con frasi ritrascritte da Whisper. Non ancora in partita |
| Sintesi su GPU (`onnxruntime-gpu`) | **Non provata** |
| Latenza della voce sul PC da gioco, con e senza Warzone | **Da misurare**: il programma la registra in `timings_voce.csv` |
| Senso inverso dentro Warzone | **Non provato** |

Tempi misurati in cloud su 4 CPU virtuali, senza GPU (non rappresentano un PC da gioco): la sintesi
impiega circa 0,25-0,40 volte la durata dell'audio prodotto. "Grazie." 270-350 ms, una frase di
2 secondi circa 500 ms, una frase di 5 secondi circa 1,3 s. Su una CPU da gioco o su GPU il tempo
atteso è più basso, ma è una stima fino alla misura.

## Cosa aggiunge alla latenza

`voce = sottotitolo + attesa in coda + sintesi del primo pezzo`

La frase tradotta viene spezzata alle virgole: il primo pezzo (corto) viene sintetizzato e parte
subito, il resto si sintetizza mentre il primo suona. Quindi il ritardo aggiunto è la sintesi del
primo pezzo, non di tutta la frase. Senza virgole la frase resta intera.

Le frasi del frasario hanno una resa fissa, quindi la loro voce si può preparare prima: all'avvio, in
sottofondo, il programma le sintetizza tutte (`prewarm_phrasebook`), alla velocità normale e a quella
di coda. La prima volta ci mette qualche decina di secondi; il risultato resta in `voce_cache/` e agli
avvii successivi viene letto dal disco. Per queste frasi la sintesi del primo pezzo costa 0 ms. Vale per
una frase del frasario detta da sola; più frasi dette di fila vengono ancora sintetizzate al momento.

La voce dal vivo passa davanti a questa preparazione: finché una frase è in sintesi, e per un secondo dopo
(`prewarm_pause_s`), il frasario non comincia altri pezzi, e quello che ha già in corso non viene aspettato.

Dalla 0.11.0 alla voce sintetica viene tolto il silenzio che il modello lascia prima del primo suono e dopo
l'ultimo (`trim_db`, `trim_lead_ms`, `trim_tail_ms`): in media 56 ms in meno per pezzo, di cui 33 in testa. Il
suono non viene toccato. Vale anche per le voci già salvate in `voce_cache/`. Misurato sulla sintesi dal vivo:
il primo suono arriva 40-50 ms prima (da 307 a 259 ms per una frase corta, da 398 a 348 per il primo pezzo di
una frase lunga), a parità di tempo di sintesi e con meno lavoro per la CPU.

Nel modo a flusso (vedi README) la voce dice ogni pezzo appena è stabile e, a frase chiusa, solo la coda.

Limite di principio, non di velocità: la voce tradotta **dura** quanto una frase. Se i compagni
parlano di continuo, le traduzioni si accodano. Per questo una frase che al momento di essere
partirebbe con oltre `max_age_s` (3 s) di ritardo viene saltata: resta nei sottotitoli. Quando una
voce sta già suonando, la successiva viene sintetizzata più veloce (`backlog_speed`, 1.4).
Il riepilogo finale dice quante ne ha saltate.

## Prove in tre tappe (Windows)

Prima di tutto: `install.bat`. I comandi qui sotto si lanciano dalla cartella del programma; `--device 1`
è l'indice dell'uscita su cui Warzone manda la chat vocale (`python -m livetrade_cod devices`).
Al primo avvio scarica il modello Kokoro (circa 310 MB) e le voci (circa 27 MB) da Hugging Face.

### Tappa A: file di prova, nessun gioco
`run.bat --file samples\en_gaming.wav samples\es_gaming.wav --languages en,es --target it --no-overlay --speak`.
Devi sentire in cuffia due frasi in italiano. Verifica installazione e
riproduzione. In fondo compare la tabella `Voce (ascolto, cpu)` con `tts_first_ms`.

### Tappa B: in partita, ascolto
`run.bat --device 1 --languages en,es,fr,de,it --target it --show-latency --speak`. Come la prova dei sottotitoli: Warzone manda la chat vocale su S/PDIF
(dispositivo 1), il programma la cattura e la voce tradotta suona sull'uscita predefinita (cuffie).
Così la voce originale dei compagni non si sente e la voce sintetica non rientra nella cattura.
Conseguenza: un compagno che parla italiano non lo senti (la frase non viene tradotta né detta,
compare solo nei sottotitoli). `speak_untranslated = true` la fa ridire dalla voce sintetica.

### Tappa B2: italiano diretto, lingue straniere tradotte
Lo stesso comando con `--passthrough` in più (e `--asr parakeet` per il riconoscitore leggero). La voce catturata viene anche
riprodotta in cuffia in diretta, senza ritardo. Dopo circa 0,7 s di parlato il programma riconosce
la lingua della frase in corso:

- **italiano**: resta a volume pieno e non viene tradotto. Lo senti com'è.
- **altra lingua**: l'originale scende al 15% (`passthrough_foreign`) fino a fine frase, poi parte
  la voce tradotta.

Limite di principio: la lingua si conosce solo dopo aver sentito parlare, quindi il primo secondo
scarso di ogni frase straniera lo senti a volume pieno. L'alternativa (ritardare tutto l'audio di
un secondo per decidere prima) ritarderebbe anche l'italiano, ed è stata scartata.
Servono almeno due lingue in `--languages`, italiano compreso (es. `en,es,it`).

Se la cattura e la voce usano la stessa uscita, il programma azzera la cattura mentre la voce parla
(altrimenti ritradurrebbe se stesso) e avvisa: ciò che i compagni dicono in quel momento va perso.

### Tappa C: senso inverso, senza driver
`run.bat --mic-only --mic predefinito --mic-target en --mic-output "" --no-overlay`. Parli in italiano nel microfono predefinito e senti **tu** in cuffia la
traduzione inglese. Serve a giudicare ritardo e qualità prima di installare qualcosa.

### Tappa D: senso inverso in partita (richiede VB-CABLE)
1. Installa [VB-CABLE](https://vb-audio.com/Cable/) (driver audio di terzi, gratuito).
2. In Warzone: Impostazioni > Audio > Chat vocale > dispositivo microfono = `CABLE Output`.
3. `run.bat --device 1 --languages en,es,fr,de --target it --speak --mic predefinito --mic-target en`

Se l'uscita scelta come microfono virtuale non esiste (VB-CABLE non installato) il senso inverso resta
spento con un avviso e l'ascolto continua: prima il programma si chiudeva. Dall'interfaccia, nel riquadro
«La tua voce tradotta», un pulsante scarica e apre l'installatore di VB-CABLE.

Se nel gioco l'indicatore del microfono non si muove: il dispositivo microfono della chat vocale deve essere
proprio `CABLE Output (VB-Audio Virtual Cable)` (non «predefinito»: quello è il tuo microfono vero) e la
modalità «Microfono aperto». Il percorso voce sintetica → `CABLE Input` → `CABLE Output` è stato misurato:
il segnale arriva integro, allo stesso livello. Una frase capita con poca sicurezza non viene detta
tradotta: dalla 0.11.0 passa con la tua voce vera (vedi sotto), quindi l'indicatore si muove comunque.

Con gli amici su Discord e gli altri nella chat del gioco: in Discord lascia il tuo microfono vero, nel
gioco metti `CABLE Output`. Gli amici sentono te, la chat del gioco sente la voce tradotta.

### Voce vera con chi parla la tua lingua (`--mic-direct`)

Nell'interfaccia: «ti sentono in» = «Auto + la tua voce vera con chi parla la tua lingua» (è la scelta
predefinita; chi aveva già scelto «Auto» la conserva). Il programma guarda
la lingua dell'ultimo compagno sentito nella chat del gioco:

- parla la tua lingua → sul microfono virtuale passa il tuo microfono vero, in diretta (circa 0,2 s di ritardo,
  audio a 16 kHz), e la traduzione tace;
- parla un'altra lingua → la tua voce vera viene chiusa (sfumata in un decimo di secondo) e sul cavo esce la
  voce sintetica in quella lingua, come con «Auto».

Dalla 0.12.0 si torna alla tua lingua solo se il riconoscitore l'ha sentita con almeno il 60% di probabilità: nei
registri quasi tutti i ritorni erano frasi straniere prese per tue («Rosado, Rosado, Rosado»).

Finché nessuno ha parlato passa la tua voce vera. La lingua cambia solo su frasi di almeno
`mic_direct_min_words` (3) parole capite con confidenza di almeno `min_confidence`: «No.» e «Ok» non dicono
che lingua è. Limiti: sul cavo passa una cosa sola per volta, quindi in una squadra mista vale l'ultimo che ha
parlato; il cambio avviene a frase finita, e una tua frase a cavallo del cambio può uscire per metà con la tua
voce e poi anche tradotta. Provato con file audio e misurando ciò che arriva su `CABLE Output`; non ancora in
partita.

Senza `--mic-direct` i compagni sentono la voce sintetica, e la tua solo quando la traduzione manca (vedi
sotto). Tutto ciò che il microfono sente viene tradotto e inviato: non c'è ancora un tasto "premi per parlare".

Mentre i compagni parlano la tua lingua le tue frasi non vengono tradotte: passano e basta (dalla 0.12.0 si
ascoltano solo per cercarci un comando a voce). I modelli restano liberi per la chat in arrivo (nei registri erano tre tue frasi su quattro). Di
conseguenza quelle frasi non compaiono più nel registro della sessione.

### Comandi a voce: bloccare la lingua

Dillo nel tuo microfono, tutto di fila:

- «Claude, traduci in inglese» (tedesco, arabo, una qualsiasi lingua in elenco): da lì in poi tutto ciò che dici esce in quella
  lingua, chiunque parli. «Claude, traduci in italiano» fa passare sempre la tua voce vera.
- «Claude, traduci in auto»: torna alla scelta fatta nell'interfaccia (di norma l'ultimo compagno sentito).

La conferma compare nella riga `[TU]` dei sottotitoli e nel riquadro del programma. Il blocco finisce anche fermando
il programma. Se la pausa spezza il comando dopo «traduci in», la lingua si può dire entro 5 secondi. Funziona in
ognuna delle 10 lingue dell'interfaccia, con il verbo di quella lingua («Claude, translate to Spanish»).

Valgono tutte le lingue in elenco. Se la voce o il traduttore di quella lingua non sono ancora in memoria la riga dice
«carico il modello…» e intanto passa la tua voce vera. Il comando non viene inviato ai compagni, tranne quando sta già passando la tua voce vera in diretta: allora
lo sentono anche loro. In quel caso le tue frasi da 0,8 a 6 secondi vengono ascoltate da Whisper solo per cercarci un
comando, quando i modelli sono liberi.

### Niente va perso: la tua voce vera di riserva

Prima della 0.11.0 una tua frase restava muta in tre casi: riconoscimento incerto (nei registri una frase su
quattro, quasi sempre corta: «vengo a te», «sparito»), frase scartata perché non capita, resa uguale
all'originale. Nel gioco l'indicatore del microfono non si accendeva e toccava ripetere. Ora in quei casi sul
microfono virtuale passa la tua voce vera, registrata: i compagni sentono la frase com'è stata detta, nella tua
lingua, invece del silenzio. Lo stesso succede se la sintesi di una frase fallisce o se per la lingua
d'arrivo non c'è una voce.

- La frase parte quando il programma sa che non la dirà tradotta: a frase finita più il tempo del
  riconoscimento, quindi con lo stesso ritardo della voce sintetica. È ritagliata dal silenzio ai bordi e
  portata da 16 a 24 kHz.
- Segue le stesse regole della voce sintetica: stesso ordine, e oltre `max_age_s` di ritardo non parte.
- Dalla 0.12.0 scatta molto meno. Nei registri della 0.11, con un compagno straniero attivo, su 706 tue frasi 165
  erano uscite tradotte, 54 con la voce vera perché incerte, 78 perché la resa era uguale all'originale, 387 perché
  senza testo (quasi sempre versi e suoni di mezzo secondo), 22 erano in ritardo. Ora una tua frase viene detta
  tradotta da 0,3 di confidenza (`mic_min_confidence`; prima 0,5, e 0,6 fino a quattro parole), e quella con la resa
  uguale la dice la voce sintetica. Il prezzo: qualche frase capita male verrà detta tradotta.
- Nel registro l'esito è `voce_vera`; nella tabella della sessione, colonna «Come»: «la tua voce vera».
- Per tornare al comportamento di prima: `--no-mic-fallback`, oppure `mic_fallback = false` in `[speech]`.

Provato con frasi registrate e uscite finte; non ancora in partita.

Dalla 0.11.0 dovrebbe anche servire meno spesso. Una parte delle frasi «incerte» lo era solo per come i
termini del glossario venivano suggeriti a Whisper: tutti in minuscolo, e il modello cominciava in minuscolo
anche la frase, restando in dubbio sulla prima parola («wait» o «Wait»). Ora i termini hanno l'iniziale
maiuscola. Sulle frasi di prova quelle capite bene che restavano senza voce tradotta scendono da 168 su 757 a
54 su 785, e la prima parola passa da 0,45 a 0,68 di confidenza media. Vale per i due sensi. Le prove sono
fatte con voci sintetiche: nei registri delle partite il difetto si vede (prima parola a 0,26 quando la frase
esce in minuscolo, 0,58 altrimenti), ma quanto migliori in partita è da verificare.

### Sottotitoli di ciò che dici

Con l'overlay acceso una riga a parte, sotto i sottotitoli dei compagni, dice come ti stanno sentendo:

- `[TU] Italiano` (il nome della tua lingua, in verde): passa la tua voce vera, in diretta o di riserva;
- `[TU → EN] I'm coming to you` (in azzurro): viene detta questa traduzione, in quella lingua.

La riga resta 3 secondi (`own_hold_s` in `[overlay]`) e non toglie posto alle righe dei compagni. Si spegne
con la casella «Mostra nei sottotitoli come ti sentono» accanto al microfono, con `--no-own-subtitles` o con
`own = false` in `[overlay]`. Nella console le tue frasi hanno il prefisso `TU ·`, e sotto compare la
traduzione detta oppure «la tua voce vera» con il motivo.

## Una lettera e una voce per ogni compagno (`--speakers`)

Nell'interfaccia: «Riconosci chi parla: una lettera e una voce diversa per ogni compagno». Per ogni frase il
programma calcola l'impronta della voce (modello WeSpeaker ResNet34, 26 MB, su CPU, circa 30 ms a frase) e la
confronta con i compagni già sentiti: il primo è A, il secondo B, e così via. Nei sottotitoli compare
`[A · EN]`; a voce, A parla con la voce di sempre, B con la seconda, C con la terza (`[speakers] voices`).
Kokoro ha solo due voci italiane: la terza e la quarta sono voci nate per l'inglese che leggono l'italiano con
un leggero accento, scelte tra le più comprensibili e più diverse tra loro. Le impronte restano in memoria e
spariscono alla chiusura: niente viene salvato né inviato.

Limiti: sotto 0,8 s l'impronta non è affidabile e la frase va all'ultimo compagno riconosciuto; due voci molto
simili vengono separate solo dalla seconda frase lunga in poi; le lettere valgono per la sessione; nel modo a
flusso resta la lettera ma la voce è una sola. Provato su una chat costruita con tre voci sintetiche (8 frasi
su 10 attribuite bene, le due sbagliate erano della voce volutamente simile a un'altra); non ancora in partita,
dove rumore e compressione della chat possono richiedere di ritoccare `same` (0.5) e `new` (0.3).

## Limiti noti

- **Voci Piper**: Kokoro v1.0 ha voci per it, en, es, fr, pt. Tedesco, polacco, russo, olandese, turco e arabo le dice
  Piper, un modello di circa 60 MB per lingua, scaricato la prima volta. Prova: sei frasi di squadra per lingua,
  tradotte dall'italiano, dette e ritrascritte da Whisper; somiglianza col testo tra 88 e 100 su 100, sintesi 36-83 ms su
  CPU. Una voce sola per lingua: con «Riconosci chi parla» in queste lingue i compagni hanno la stessa voce.
  Per cambiarla: `[speech.voices]`, per esempio `de = "de_DE-kerstin-medium"`.
- **Arabo**: letto in arabo standard, non in dialetto; le vocali brevi le aggiunge un modello prima della sintesi.
- **Verso polacco, russo, olandese, turco e arabo** si passa sempre dall'inglese e il frasario non ha rese: il
  gergo esce peggio («piastre» diventa «piatti» in polacco, russo, olandese e turco).
- **Lingua in cui ti sentono**: fissa (`mic_target = "en"`) oppure automatica (`"auto"`, nell'interfaccia
  «Auto»). In automatico segue l'ultimo compagno che ha parlato: se l'ultimo ha parlato spagnolo, la tua
  voce esce in spagnolo. Finché nessuno parla, o se la voce o il traduttore di quella lingua non si
  possono scaricare, esce in inglese. Con compagni di lingue diverse che si alternano, la lingua
  cambia a ogni cambio di interlocutore: chi non ha parlato per ultimo può non capirti.
- **La traduzione sbagliata viene detta con sicurezza.** Italiano → spagnolo e italiano → francese
  passano dall'inglese con Opus-MT: nella prova "rianimatemi dietro la macchina" è diventato
  "me resucitan detrás del coche" (soggetto sbagliato). Il traduttore è in valutazione a parte.
- **Sigle** lette lettera per lettera all'italiana ("UAV" → "u a vu").
- **Glossario sul tuo microfono**: la correzione delle parole a bassa confidenza usa il glossario
  inglese anche sull'italiano. Effetto sul parlato italiano reale non verificato.
- **Voce unica**: tutti i compagni hanno la stessa voce sintetica; non si distingue chi parla.
- **Licenza**: Kokoro-82M e `kokoro-onnx` sono Apache-2.0 e MIT. La conversione del testo in fonemi
  usa eSpeak NG, che è GPL-3.0, caricata come libreria esterna installata da pip e non
  distribuita con questo progetto.

## Regolazioni (`[speech]` in `config.toml`)

- `speed` (1.15): più alta, la voce occupa meno tempo.
- `max_age_s` (3): se la voce partirebbe con più di questo ritardo, la frase non viene detta.
- `backlog_speed` (1.4): velocità usata quando una voce sta già suonando.
- `passthrough_foreign` (0.15): volume dell'originale durante una frase straniera. 0 = muto.
- `min_confidence` (0.5) e `short_min_confidence` (0.6): confidenza minima del riconoscimento per dire una
  frase a voce; la seconda vale per le frasi fino a `short_max_words` (4) parole, escluse quelle del frasario.
- `cache_phrases` (300): frasi già sintetizzate tenute in memoria. Una frase ripetuta (tutte quelle
  del frasario hanno una resa fissa) parte senza sintesi.
- `trim_db` (-40), `trim_lead_ms` (10), `trim_tail_ms` (100): silenzio tolto ai bordi della voce sintetica. Il
  suono comincia dove supera `trim_db` rispetto al picco del pezzo; se ne tengono 10 ms prima e 100 dopo.
  `trim_db = 0` lascia l'audio com'è.
- `prewarm_pause_s` (1): dopo una voce dal vivo la preparazione del frasario aspetta così prima di riprendere.
- `cpu_threads` (0): thread della sintesi su CPU. Con 0 decide onnxruntime, ma sui processori da 24 thread
  in su se ne usano al massimo 12: gli altri non facevano partire prima la voce e consumavano soltanto.
- `compute`: `cpu` (predefinito, non toglie GPU al gioco) oppure `cuda`. Per `cuda`:
  `pip uninstall onnxruntime` e `pip install onnxruntime-gpu`. Non provato.
- `[speech.voices]`: `it = "if_sara"` per la voce femminile italiana.
