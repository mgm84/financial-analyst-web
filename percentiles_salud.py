"""
Percentiles de valoración — candidatos de salud, carril 1 (capa 4)
===================================================================
Reutiliza screen_percentiles_v3.py SIN modificarlo: importa sus funciones,
amplía su diccionario CONVERSION con los ADR de salud y sustituye la lista
de tickers de la cartera IA por los supervivientes del carril 1.

Ejecutar en Colab, en la carpeta del repo, con:
    %run percentiles_salud.py
(%run y no !python: screen_percentiles_v3 lee la clave con userdata, que
solo funciona dentro del cuaderno.)

Salida: tabla en pantalla + data/percentiles_salud.csv
"""

import pandas as pd

import screen_percentiles_v3 as sp

# --- Supervivientes del carril 1 (capa 1, 2026-12-02), sin UNH ---
# Métrica clave = la primera de cada lista.
FARMA = ["P/FCF", "PER", "EV/EBITDA"]
EQUIPOS = ["P/FCF", "EV/EBITDA", "PER"]
DISTRIB = ["PER", "EV/EBITDA", "P/FCF"]  # su FCF oscila con el circulante

CANDIDATOS = {
    # Farma
    "LLY":   {"subsector": "Farma", "metricas": ["PER", "EV/EBITDA", "P/FCF"]},
    #        ^ PER como clave: el capex de nuevas fábricas deprime su FCF
    "JNJ":   {"subsector": "Farma", "metricas": FARMA},
    "REGN":  {"subsector": "Farma", "metricas": FARMA},
    "ZTS":   {"subsector": "Farma (salud animal)", "metricas": FARMA},
    "NVO":   {"subsector": "Farma", "metricas": FARMA},
    "RHHBY": {"subsector": "Farma", "metricas": FARMA},
    "CHGCY": {"subsector": "Farma (filial de Roche)", "metricas": FARMA},
    # Tecnología médica
    "EW":    {"subsector": "Tecnología médica", "metricas": EQUIPOS},
    "RMD":   {"subsector": "Tecnología médica", "metricas": EQUIPOS},
    # Herramientas de laboratorio y diagnóstico
    "IDXX":  {"subsector": "Diagnóstico", "metricas": EQUIPOS},
    "MTD":   {"subsector": "Herramientas laboratorio", "metricas": EQUIPOS},
    "WAT":   {"subsector": "Herramientas laboratorio", "metricas": EQUIPOS},
    "WST":   {"subsector": "Herramientas laboratorio", "metricas": EQUIPOS},
    # Distribución
    "COR":   {"subsector": "Distribución", "metricas": DISTRIB},
    "MCK":   {"subsector": "Distribución", "metricas": DISTRIB},
}

# --- Conversión de divisa y ratio de ADR ---
# adr = acciones ordinarias por cada ADR.
#   RHHBY: 8 ADR = 1 participation certificate (web de Roche) → 0,125
#   CHGCY: 2 ADR = 1 acción (deducido del nº de ADR equivalentes; VERIFICAR)
#   NVO:   1 ADR = 1 acción B (VERIFICAR)
sp.CONVERSION.update({
    "NVO":   {"fx": "USDDKK", "invertir": False, "adr": 1},
    "RHHBY": {"fx": "USDCHF", "invertir": False, "adr": 0.125},
    "CHGCY": {"fx": "USDJPY", "invertir": False, "adr": 0.5},
})


def main():
    todo, monedas = [], {}
    for ticker, cfg in CANDIDATOS.items():
        try:
            filas, p, mon = sp.analizar(ticker, {"peso": 0, "metricas": cfg["metricas"]})
            for f in filas:
                f["Subsector"] = cfg["subsector"]
            todo.extend(filas)
            monedas[ticker] = mon
            marca = "  <- convertido" if ticker in sp.CONVERSION else ""
            print(f"  {ticker}: ok  precio ${p:,.2f}  reporta en {mon}{marca}")
        except Exception as e:
            print(f"  {ticker}: FALLO -> {type(e).__name__}: {e}")

    sin_conv = [t for t, m in monedas.items()
                if m not in ("USD", "?") and t not in sp.CONVERSION]
    if sin_conv:
        print(f"\n  AVISO: {sin_conv} no reportan en USD y NO están en CONVERSION.")
        print("  Sus múltiplos son incorrectos. Añádelos antes de usar el resultado.")

    df = pd.DataFrame(todo).drop(columns=["Peso %"], errors="ignore")
    if df.empty:
        print("Sin resultados.")
        return
    df.to_csv("data/percentiles_salud.csv", index=False)

    pd.set_option("display.width", 200)
    pd.set_option("display.max_columns", None)
    print("\n" + "-" * 95)
    print("RESUMEN — métrica clave, de más barato a más caro frente a su historia")
    print("-" * 95)
    clave = df[df["Clave"] == "<<<"].sort_values("Percentil")
    print(clave[["Ticker", "Subsector", "Metrica", "Hoy", "Mediana",
                 "Percentil", "Banda"]].to_string(index=False))
    print("\nDetalle de todas las métricas en data/percentiles_salud.csv")


main()
