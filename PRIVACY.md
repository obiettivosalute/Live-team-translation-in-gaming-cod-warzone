# Privacy policy · Informativa sulla privacy

**🇬🇧 English** · [🇮🇹 Italiano](#-italiano)

`livetrade-cod` runs on your PC. Audio capture, speech recognition, translation and speech synthesis all
happen locally. **No audio ever leaves your computer, and nothing is sent to the project unless you tick an
explicit opt-in box.**

## Network connections the program makes

| When | To | What is transferred | How to avoid it |
|---|---|---|---|
| Installation and "Update" button | GitHub (this repository), PyPI, python.org via winget if Python is missing | A download request. No personal data. | Install by hand from the ZIP |
| Every time the interface opens, then every six hours while it stays open (not while translating) | GitHub (`raw.githubusercontent.com`, this repository) | A request for `version.json` and, if they changed, the phrasebook and glossary files. The request carries the program version in the User-Agent. No personal data. | Block the program in your firewall; it keeps working |
| First start, and when you enable a new option | Hugging Face | Download of the speech, translation, voice and voice-print models | Provide local model files in `config.toml` |
| Only if you press the button | vb-audio.com | Download of the VB-CABLE driver installer | Do not press the button |
| Donation buttons | paypal.com, in your browser | Whatever you enter on PayPal's page | Do not press the buttons |
| **Only if you tick "Send automatically…"** (off by default, asked in the setup wizard, changeable in the Sharing tab) | The project's collection service (`livetrad-raccolta.livetrad.workers.dev`, source in [`server/`](server/)) | Text only: recognized phrase, translation, language, direction, route used, how many times it occurred, average recognition confidence, program version | Leave the box unticked, or set `share_url = ""` in `config.toml` |

## The optional sharing of phrases

- It exists to find recurring game phrases and wrong translations, so the public phrasebook and glossary
  can be improved.
- Never sent: audio, timestamps, device names, user names, PC data. The service does not store the IP
  address or the time of arrival, only the day.
- The Sharing tab shows the exact content before anything is sent.
- The text includes what your teammates said, and they do not know they are being transcribed: think about
  it before enabling the option.
- Contributions are anonymous, so those of a single person cannot be traced. To have a specific phrase
  removed, open an issue quoting it.

## Data kept on your PC

Session logs (`registro/`), settings (`impostazioni.json`), timing files and the voice cache stay in the
program folder. Uninstalling asks whether to keep or delete them. Voice prints used to tell teammates apart
exist only in memory and disappear when the program closes.

## Third parties

GitHub, Hugging Face, PyPI, PayPal and VB-Audio apply their own privacy policies to the connections listed
above.

## Contact

Open an issue on the [project repository](https://github.com/obiettivosalute/Live-team-translation-in-gaming-cod-warzone/issues).

---

## 🇮🇹 Italiano

`livetrade-cod` lavora sul tuo PC. Cattura dell'audio, riconoscimento, traduzione e sintesi vocale avvengono
in locale. **L'audio non lascia mai il computer, e al progetto non viene inviato niente se non metti tu una
spunta esplicita.**

Connessioni che il programma fa:

- **Installazione e pulsante «Aggiorna»**: scarica i file da GitHub (questo repository), le librerie da PyPI
  e, se manca, Python tramite winget. Nessun dato personale.
- **A ogni apertura dell'interfaccia, e poi ogni sei ore finché resta aperta** (non a traduzione in corso):
  chiede a GitHub `version.json` e, se sono cambiati, frasario e glossario. Nella richiesta c'è solo la
  versione del programma.
- **Primo avvio e nuove opzioni**: scarica i modelli da Hugging Face.
- **Solo se premi il pulsante**: scarica l'installatore di VB-CABLE da vb-audio.com; apre PayPal nel browser.
- **Solo con la spunta «Invia automaticamente…»** (spenta finché non la metti tu, chiesta nella configurazione
  guidata, modificabile nella scheda Condivisione): invia al servizio di raccolta del progetto il solo testo
  delle frasi (frase riconosciuta, traduzione, lingua, direzione, percorso, quante volte, confidenza media,
  versione). Mai audio, orari, nomi di dispositivi o utenti, dati del PC; il servizio non salva l'indirizzo IP
  né l'ora, solo il giorno. La scheda Condivisione mostra prima il contenuto esatto.

Registro delle sessioni, impostazioni e tempi restano nella cartella del programma; la disinstallazione
chiede se conservarli. Le impronte vocali usate per distinguere i compagni esistono solo in memoria.

Per domande o per far rimuovere una frase: apri una issue sul repository del progetto.
