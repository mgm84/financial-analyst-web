#!/usr/bin/env python3
"""
Generador de los correos de monitor de cartera (diario / semanal).

Uso:
    python3 build_emails_prod.py \
        --data-dir  <carpeta con market_data.json, patrimonio.json, positions.json, percentiles.json, tramos_status.json> \
        --content   <content.json con noticias y estado de Puerta 3, generado por WebSearch en la tarea programada> \
        --out-dir   <carpeta de salida> \
        [--weekly]  # además del correo diario, genera también el semanal (solo lunes)

Escribe en --out-dir: daily.html, meta.json (y weekly.html si --weekly).
meta.json trae {"daily_subject": "...", "weekly_subject": "..." (si aplica)}
para que la tarea programada sepa qué asunto poner en el envío.

Diseño (fondo de titulo de seccion en <td>, no en <h2>/<div>) verificado
contra Gmail real el 2026-09-15 -- ver notas en h2().

FIX 2026-09-17: el titulo "Cierre {fecha}" usaba generado_en_utc (el
instante en que corrio el job en GitHub Actions), no la fecha real del
cierre bursatil que reportan los precios -- ver FIX 2026-09-17 en
refresh_market_data.py y compute_patrimonio.py. Ahora usa
patrimonio["fecha_cierre"] si esta presente (con fallback a
generado_en_utc para snapshots viejos de antes del fix).

FIX 2026-09-22: cuando Yahoo falla para EQQQ/VUSA, refresh_market_data.py
cae a un precio proxy (ETF equivalente en mercado US via FMP, convertido
a EUR -- ver ese script) y marca la entrada con "proxy": true en
market_data.json; compute_patrimonio.py propaga eso a cada bloque como
"tiene_proxy"/"posiciones_proxy". Aqui se muestra esa advertencia en
tres sitios, tal como pidio Mariano: (1) junto al nombre de la posicion
afectada, en ambas tablas de performance; (2) junto al subtotal de la
subcartera que la contiene; (3) en las tarjetas de cabecera (Total/IA/
Equity) cuando el bloque incluye alguna posicion en proxy. El proxy no
trae un maximo de 52 semanas garantizado (puede venir None si algo
fallo tambien calculandolo) -- el "vs máx. 52 sem." se blinda contra
eso y muestra "—" en vez de reventar con una division por None.

AÑADIDO 2026-12-10 (plan de pensiones DGSFP N2247, ver
claude/plan-pensiones-naranja-ing.md del proyecto para el contexto
completo): la cabecera pasa de 3 a 4 cajas (build_kpi_header, en
composicion_cartera.py, sustituye a kpi_cards) y se añade la sección
"Composición de la cartera" (build_composicion_section) justo después
de la noticia -- barra apilada + pie + tabla de todas las posiciones
mezcladas, incluida la pensión, ordenadas por peso global.

DECISIÓN TOMADA (confirmada por Mariano 2026-12-10): la pensión NO se
añade a compute_portfolio_weights()/grupos_def, es decir, NO aparece en
las tablas "Performance vs. máx. 52 sem." ni "Rendimientos históricos
por posición". Esas tablas muestran el chg real de cada posición, y el
chg de la pensión está forzado a 0.0 (ver refresh_market_data.py) --
mostrarlo ahí sería falsa precisión (parece una medición, no lo es). La
pensión solo aparece en las 4 cajas de cabecera y en la nueva sección de
composición, que no muestra variación diaria por instrumento.
"""
import argparse
import json
import os
from datetime import datetime, timedelta, timezone

from composicion_cartera import build_kpi_header, build_composicion_section
from compute_patrimonio import valor_hoy_eur

NOMBRES = {
    "EQIX": "Equinix", "ASML": "ASML Holding", "AVGO": "Broadcom", "TSM": "TSMC",
    "PWR": "Quanta Services", "ETN": "Eaton", "ANET": "Arista Networks",
    "GOOGL": "Alphabet", "MSFT": "Microsoft", "AMD": "AMD", "MU": "Micron Technology", "NVDA": "Nvidia",
    "EQQQ": "EQQQ (Nasdaq-100 UCITS)", "VUSA": "VUSA (S&P 500 UCITS)",
    "VOO": "Vanguard S&P 500", "QQQ": "Invesco QQQ", "QQQM": "Invesco NASDAQ 100",
    "IVW": "iShares S&P 500 Growth",
    "N2247": "Plan Pensiones Naranja S&P 500 (N2247)",
}

DASHBOARD_URL = "https://claude.ai/artifact/R98hFKKJPtjtCDAiZDq5aB"

FONT = "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"

ACCENT = {
    "noticias": "#2f5fa8", "performance": "#1c7a72", "puertas": "#6a4c93",
    "puerta1": "#b3261e", "puerta2": "#a3720b", "puerta3": "#c2570e",
    "proxy": "#a3720b",
}
ACCENT_LIGHT = {
    "noticias": "#eaf1fb", "performance": "#e5f4f2", "puertas": "#f0eaf7",
    "puerta1": "#fdf2f1", "puerta2": "#faf3e1", "puerta3": "#fdece0",
}


# ---------------- helpers de formato ----------------

def eur(n, decimals=2):
    if n is None:
        return "—"
    s = f"{abs(n):,.{decimals}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    sign = "−" if n < 0 else ""
    return f"{sign}{s} €"


def pct(n, show_plus=True):
    if n is None:
        return "—"
    s = f"{abs(n):.2f}".replace(".", ",")
    sign = "−" if n < 0 else ("+" if show_plus else "")
    return f"{sign}{s}%"


def color(n):
    if n is None:
        return "#666666"
    return "#1a7a3c" if n >= 0 else "#b3261e"


def banda_color(banda):
    if "CARA" in banda:
        return "#b3261e"
    if "COMODA" in banda or "CÓMODA" in banda:
        return "#1a7a3c"
    return "#5a5748"


def proxy_badge():
    return f' <span style="color:{ACCENT["proxy"]};font-weight:600;">⚠ proxy</span>'


def h2(title, key):
    # Nota (2026-09-15): un <h2>/<div> con background inline no se pinta en
    # Gmail real (aunque si en el render de Playwright usado para el mockup)
    # -- Gmail y varios clientes de correo ignoran background-color en
    # elementos de bloque sueltos mientras que si lo respetan en <td>. Por
    # eso el titulo va envuelto en una tabla de una celda -- verificado
    # contra un envio real ([TEST v6], confirmado por Mariano 2026-09-15.
    accent = ACCENT[key]
    light = ACCENT_LIGHT[key]
    return f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:22px 0 8px;"><tr>
      <td style="background:{light};background-color:{light};padding:8px 12px;border-radius:6px;{FONT}font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:{accent};">{title}</td>
    </tr></table>'''


# ---------------- bloques de tabla ----------------

def kpi_cards(bloque_total, bloque_ia, bloque_eq, label_periodo):
    # NOTA 2026-12-10: ya no se llama desde build_daily()/build_weekly()
    # (sustituida por build_kpi_header() de composicion_cartera.py, que
    # añade la 4ª caja de Plan Pensiones) -- se deja la función aquí por
    # si hace falta comparar o volver atrás, pero no forma parte del flujo.
    def card(label, b):
        return f'''<td style="padding:14px 18px;background:#faf9f5;border:1px solid #e8e5db;border-radius:8px;{FONT}" width="33%">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#8a8677;margin-bottom:6px;">{label}</div>
          <div style="font-size:22px;font-weight:700;color:#141413;">{eur(b["valor_eur"])}</div>
          <div style="font-size:14px;font-weight:600;color:{color(b["rendimiento_pct"])};margin-top:2px;">{pct(b["rendimiento_pct"])} {label_periodo}</div>
          {f'<div style="font-size:11px;color:#b3261e;margin-top:4px;">⚠ datos incompletos: {", ".join(b["posiciones_excluidas"])}</div>' if b.get("incompleto") else ""}
          {f'<div style="font-size:11px;color:{ACCENT["proxy"]};margin-top:4px;">⚠ incluye precio proxy: {", ".join(b["posiciones_proxy"])}</div>' if b.get("tiene_proxy") else ""}
        </td>'''

    return f'''<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:16px 0;"><tr>
      {card("Patrimonio total", bloque_total)}
      <td width="12"></td>
      {card("Capas IA", bloque_ia)}
      <td width="12"></td>
      {card("Equity (DEGIRO+GBM)", bloque_eq)}
    </tr></table>'''


def _pension_kpi_dict(patri_periodo, market):
    """Monta el dict que necesita build_kpi_header() para la 4ª caja
    (Plan Pensiones) -- el valor viene de patrimonio.json (ya calculado
    por compute_patrimonio.py), la fecha del VL viene de market_data.json
    (donde la escribió refresh_market_data.py vía fetch_pension_plan) --
    no están juntos en ningún sitio ya existente, de ahí este helper."""
    b = patri_periodo["bloques"].get("Pensiones")
    m = market.get("N2247", {})
    return {
        "valor_eur": b["valor_eur"] if b else 0.0,
        "fecha_vl": m.get("fecha", "—"),
        "fuente": "quefondos.com",
    }


def _patrimonio_por_instrumento(positions, market, eur_usd):
    """Valor EUR de CADA instrumento, agrupado por subcartera (las 4,
    incluida Pensiones), para build_composicion_section(). Reutiliza
    valor_hoy_eur() de compute_patrimonio.py en vez de reimplementar la
    conversión de divisa. Distinto de compute_portfolio_weights() de más
    abajo, que de momento deja fuera Pensiones a propósito (ver nota en
    la cabecera del fichero)."""
    out = {}
    for grupo, posiciones in positions.items():
        if grupo.startswith("_"):
            continue
        out[grupo] = {
            t: valor_hoy_eur(qty, market[t], eur_usd)
            for t, qty in posiciones.items()
            if qty is not None and t in market
        }
    return out


def compute_portfolio_weights(market, positions, eur_usd):
    """Valor en EUR de cada posición (titulos x precio, convertido si hace
    falta) + peso dentro de su subcartera y dentro de la cartera total.
    Devuelve {grupo_label: {"total": float, "rows": [{ticker, info, value_eur,
    peso_sub, peso_total}, ...]}} con las filas de cada grupo ordenadas de
    mayor a menor peso dentro de esa subcartera; las posiciones sin datos de
    mercado van al final con value_eur=None y no cuentan para los totales.

    NOTA 2026-12-10: a propósito NO incluye "Pensiones" aquí (ver
    decisión en la cabecera del fichero) -- esta función alimenta las
    tablas de performance por posición, que muestran el chg real de cada
    una; el chg de la pensión está forzado a 0.0 (no es una medición) y
    mostrarlo en estas tablas sería falsa precisión. La pensión sí entra
    en build_kpi_header() y en build_composicion_section() (ver
    _patrimonio_por_instrumento más arriba), que no muestran chg diario
    por instrumento."""
    grupos_def = [("Capas sectoriales IA", "IA"),
                  ("Equity — DEGIRO", "Equity_DEGIRO"),
                  ("Equity — GBM México", "Equity_GBM")]
    grupos = {}
    for label, key in grupos_def:
        rows = []
        for t, shares in positions[key].items():
            info = market.get(t)
            if not info or shares is None:
                rows.append({"ticker": t, "info": info, "value_eur": None})
                continue
            value_native = info["price"] * shares
            value_eur = value_native if info["currency"] == "EUR" else value_native / eur_usd
            rows.append({"ticker": t, "info": info, "value_eur": value_eur})
        total = sum(r["value_eur"] for r in rows if r["value_eur"] is not None)
        rows.sort(key=lambda r: (r["value_eur"] is None, -(r["value_eur"] or 0)))
        grupos[label] = {"total": total, "rows": rows}
    grand_total = sum(g["total"] for g in grupos.values())
    for g in grupos.values():
        for r in g["rows"]:
            if r["value_eur"] is not None:
                r["peso_sub"] = r["value_eur"] / g["total"] * 100 if g["total"] else None
                r["peso_total"] = r["value_eur"] / grand_total * 100 if grand_total else None
            else:
                r["peso_sub"] = r["peso_total"] = None
    return grupos, grand_total


def peso_line(r):
    if r["value_eur"] is None:
        return ""
    return f'{eur(r["value_eur"], 0)} · {pct(r["peso_sub"], False)} subcartera · {pct(r["peso_total"], False)} total'


def proxy_tickers_de(grupo):
    return [r["ticker"] for r in grupo["rows"] if r["info"] and r["info"].get("proxy")]


def subtotal_row(ncols, total_eur, grand_total, proxy_tickers=None):
    peso_total = pct(total_eur / grand_total * 100, False) if grand_total else "—"
    fila = f'''<tr>
      <td style="padding:6px 8px;border-top:1px solid #ddd;{FONT}font-size:13px;font-weight:700;">Subtotal</td>
      <td colspan="{ncols-2}" style="padding:6px 8px;border-top:1px solid #ddd;{FONT}font-size:13px;font-weight:700;text-align:right;">{eur(total_eur)}</td>
      <td style="padding:6px 8px;border-top:1px solid #ddd;{FONT}font-size:13px;font-weight:700;text-align:right;">{peso_total} cartera</td>
    </tr>'''
    if proxy_tickers:
        fila += f'''<tr><td colspan="{ncols}" style="padding:2px 8px 8px;{FONT}font-size:11px;color:{ACCENT["proxy"]};">⚠ incluye precio proxy para {", ".join(proxy_tickers)} — subtotal y rendimiento de este grupo son una aproximación, ver nota al pie</td></tr>'''
    return fila


def perf_vs_52w_table(market, positions, eur_usd):
    grupos, grand_total = compute_portfolio_weights(market, positions,
