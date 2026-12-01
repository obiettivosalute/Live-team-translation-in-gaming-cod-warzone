# Servizio di raccolta

Riceve il testo delle frasi da chi, nell'interfaccia di livetrade-cod, ha messo la spunta «invia
automaticamente a fine sessione». È un Cloudflare Worker con uno spazio KV: sta nel piano gratuito
(100.000 richieste e 1.000 scritture al giorno, cioè circa 500 sessioni al giorno).

Chi lo pubblica diventa responsabile dei dati raccolti: sono trascrizioni di chat vocale.

## Cosa salva e cosa no

- Salva: frase riconosciuta, traduzione, lingua, direzione, percorso (frasario o traduttore), quante
  volte, confidenza media, versione del programma, giorno di arrivo.
- Non salva: audio, indirizzo IP, ora, nomi di dispositivi o utenti. Per limitare gli invii (20
  all'ora per indirizzo) tiene per un'ora un'impronta non reversibile dell'indirizzo, separata dai dati.
- Scarta ogni campo non previsto e ogni invio più grande di 300 KB.

## Pubblicazione

Serve un account Cloudflare (gratuito) e Node.js. Dalla cartella `server/`:

```
npx wrangler login
npx wrangler kv namespace create RACCOLTA
```

Il secondo comando stampa un `id`: copialo in `wrangler.toml` al posto di `METTI-QUI-L-ID-DELLO-SPAZIO-KV`.
Poi scegli una parola segreta lunga (serve solo a te, per leggere i dati) e pubblica:

```
npx wrangler secret put ADMIN_TOKEN
npx wrangler deploy
```

`deploy` stampa l'indirizzo, del tipo `https://livetrad-raccolta.<tuo-nome>.workers.dev`.
Quell'indirizzo va in `share_url` (in `livetrade_cod/config.py` per tutti, o in `config.toml` per prova).

Prova locale, senza account: `node test.mjs`.

## Leggere ciò che arriva

```
set LIVETRADE_ADMIN_TOKEN=la-parola-segreta
python -m livetrade_cod contributions --url https://livetrad-raccolta.<tuo-nome>.workers.dev
python -m livetrade_cod analyze --dir contributi
```

Il primo comando scarica i contributi nuovi in `contributi/` (cartella esclusa da git); con `--delete`
li cancella dal servizio dopo averli scaricati. Il secondo produce `analisi.md` e `candidati.toml`
come per il registro personale.
