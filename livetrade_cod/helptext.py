"""Testi di supporto: cosa impostare nel gioco, manuale d'uso, domande frequenti.

Un file per lingua in `help/<codice>.json`, tutti con le stesse voci di `help/it.json` (i test lo controllano).
Cio' che in una lingua manca esce in inglese. Sono separati dalle scritte dell'interfaccia (`i18n`) perche'
sono testi lunghi, da leggere e correggere come un documento.
"""
from __future__ import annotations

import html
import json
from pathlib import Path

HELP_DIR = Path(__file__).parent / "help"
CABLE_OUT = "CABLE Output (VB-Audio Virtual Cable)"
ISSUES_URL = "https://github.com/obiettivosalute/Live-team-translation-in-gaming-cod-warzone/issues"


DONATE_EMAIL = "info@ortopediasanitariashop.it"
DONATE_AMOUNTS = (1, 5, 10)


def donate_url(amount: float, currency: str = "EUR") -> str:
    """Pagina di pagamento di PayPal con destinatario e importo gia' compilati.

    Non la pagina `/donate/`: PayPal la apre solo ai conti abilitati alle donazioni e agli altri risponde
    "l'organizzazione non puo' accettare donazioni". Il pagamento semplice funziona con ogni conto Business.
    """
    from urllib.parse import urlencode

    return "https://www.paypal.com/cgi-bin/webscr?" + urlencode({
        "cmd": "_xclick", "business": DONATE_EMAIL, "amount": f"{max(1.0, float(amount)):.2f}",
        "currency_code": currency, "item_name": "livetrade-cod", "no_shipping": "1"})


def available() -> list[str]:
    return sorted(p.stem for p in HELP_DIR.glob("*.json"))


def load(lang: str) -> dict:
    data = json.loads((HELP_DIR / "en.json").read_text(encoding="utf-8"))
    file = HELP_DIR / f"{lang}.json"
    if lang != "en" and file.is_file():
        data.update(json.loads(file.read_text(encoding="utf-8")))
    return data


def game_steps(h: dict, settings: dict) -> list[str]:
    """Le cose da impostare nel gioco per le scelte fatte: linea di cattura e microfono."""
    dedicated = settings.get("mode") == "dedicata" and settings.get("capture")
    mic = bool(settings.get("mic_on"))
    values = {"line": html.escape(str(settings.get("capture") or "")), "cable_out": CABLE_OUT}
    keys = ["game_window", "game_line_dedicated" if dedicated else "game_line_general",
            "game_mic_on" if mic else "game_mic_off"] + (["game_open_mic", "game_windows"] if mic else [])
    return [h[k].format(**values) for k in keys]


def game_html(h: dict, settings: dict, title: bool = True) -> str:
    head = f"<h3>{html.escape(h['game_title'])}</h3>" if title else ""
    steps = "".join(f"<li style='margin-bottom:6px'>{s}</li>" for s in game_steps(h, settings))
    return f"{head}<p>{html.escape(h['game_intro'])}</p><ol>{steps}</ol>"


def support_html(h: dict, settings: dict) -> str:
    """Tutta la pagina di supporto: gioco, manuale, domande frequenti."""
    esc = lambda s: html.escape(s.format(cable_out=CABLE_OUT))
    out = [game_html(h, settings), f"<h3>{html.escape(h['manual_title'])}</h3>"]
    out += [f"<p><b>{esc(title)}</b><br>{esc(body)}</p>" for title, body in h["manual"]]
    out.append(f"<h3>{html.escape(h['faq_title'])}</h3>")
    out += [f"<p><b>{esc(q)}</b><br>{esc(a)}</p>" for q, a in h["faq"]]
    return "".join(out)
