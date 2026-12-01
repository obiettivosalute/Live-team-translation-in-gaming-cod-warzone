# Contribuire a livetrade-cod

*English is fine for issues and pull requests.*

## Cosa serve di più

1. **Frasi di gioco.** `frasari/warzone.toml` è scritto a mano. Servono madrelingua che correggano le
   varianti della propria lingua e aggiungano quelle che si dicono davvero in partita, gergo compreso.
2. **Altre lingue.** Aggiungi una riga `pt = [...]`, `pl = [...]` ai concetti che conosci.
3. **Altri giochi.** Un frasario e un glossario per gioco: `frasari/<gioco>.toml`, `glossaries/<gioco>.toml`.
4. **Misure.** Tempi su altre schede video, con il gioco in esecuzione.
5. **Prove su altri PC.** Overlay, cattura e riproduzione sono stati provati su un solo computer.

## Tradurre o correggere l'interfaccia

Le scritte dell'interfaccia stanno in `livetrade_cod/lang/<codice>.json` (inglese e italiano in
`livetrade_cod/i18n.py`). Le lingue diverse da italiano e inglese sono state tradotte in automatico e
non riviste da madrelingua: le correzioni sono benvenute. Vanno mantenuti i segnaposto tra graffe
(`{line}`, `{n}`...); `python -m pytest` controlla che non manchi niente.

## Come proporre frasi

Formato: un blocco per concetto, la prima variante di ogni lingua è la resa usata come traduzione.

```toml
[[frase]]
it = ["rianimami", "tirami su"]
en = ["res me", "revive me", "pick me up"]
es = ["revíveme", "levántame"]
```

Una stessa frase non può stare in due concetti: se è ambigua ("one left" = uno a sinistra / ne resta
uno) va lasciata fuori, ci pensa il traduttore. `python -m pytest` lo controlla.

## Condividere ciò che il programma ha raccolto

Il registro resta sul tuo PC. Il programma invia qualcosa solo se chi lo distribuisce ha impostato un
indirizzo di raccolta (`share_url`) **e** tu hai messo la spunta nell'interfaccia: in quel caso parte, a
fine sessione, lo stesso testo aggregato descritto qui sotto.

Se vuoi aiutare a migliorare il frasario:

```
python -m livetrade_cod analyze --export contributo.jsonl
```

Il file contiene solo testo aggregato: frase originale, traduzione, lingua, quante volte è comparsa,
confidenza media. Niente audio, orari, nomi dei dispositivi o tempi.

**Prima di allegarlo a una issue, aprilo e leggilo.** Sono trascrizioni di ciò che hanno detto in
chat vocale persone che non sanno di essere state trascritte: cancella le righe con nomi, nickname o
qualsiasi cosa non riguardi il gioco. Una issue pubblica resta leggibile da chiunque.

## Codice

- `pip install -r requirements.txt -r requirements-dev.txt`, poi `python -m pytest` prima di ogni
  pull request.
- Il programma non deve toccare il processo del gioco: solo API audio di Windows.
- Ciò che non è stato provato va scritto come non provato, nel README e nei commenti.
