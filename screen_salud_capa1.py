"""
Screen Salud — Capa 1 (prefiltro automático)
=============================================
Subcartera de salud, 9.000 EUR (decidida 2026-12-01). Ver
claude/subcartera-calidad-barata.md en el proyecto.

Corre en el mismo entorno que calidad_universo.py (Colab o GitHub
Actions), DESPUÉS de que calidad_universo.json esté al día.

QUÉ HACE
  Carril 1 — calidad (núcleo):
    A) Salud del S&P 500: NO recalcula nada. Lee calidad_universo.json y
       se queda con sector == "Health Care" y supera_filtro_calidad.
    B) ADR de salud europea/japonesa: les pasa EXACTAMENTE el mismo filtro
       (actualizar_ticker + recalcular_todos_los_cortes de
       calidad_universo.py), con caché propia en data/salud_adr_calidad.json.
       Ratios de calidad (ROIC, márgenes, deuda/EBITDA) no dependen de la
       divisa de reporte, así que DKK/CHF/JPY no rompen nada aquí. La
       valoración sí: eso lo corrige después screen_percentiles_v3.py.

    C) Grandes cotizadas en EE. UU. FUERA del S&P 500 (añadido 2026-12-08):
       salud, NYSE/NASDAQ, capitalización > 30.000 M$, que no estén ni en
       el S&P 500 ni en la lista de ADR. Mismo filtro de calidad, caché en
       data/salud_1c_calidad.json. Cierra el hueco por el que no entraban
       Moderna (salió del S&P 500 en 2024) o argenx.

  Carril 2 — emergente:
    Universo: company-screener de FMP, sector Healthcare, NYSE/NASDAQ,
    capitalización 2.000–30.000 M$, excluyendo S&P 500 y aseguradoras.
    Cortes (los que FMP sí permite calcular):
      - ventas TTM > 0                          (producto ya vendiéndose)
      - margen bruto TTM >= 65% fármacos/biotech, >= 60% resto
      - años de caja >= 3  (si FCF TTM >= 0 pasa directamente)
      - dilución: acciones diluidas +<= 5% interanual
    Informativo (no corta, se mira en capa 2):
      - crecimiento ventas TTM interanual
      - nº de trimestres con crecimiento secuencial de ventas (últimos 4)
    Lo que FMP NO da (fase, ventas por producto, socios, reembolso,
    ventas máximas esperadas) se hace a mano en capas 2 y 3.

SALIDA
  data/salud_capa1.json — ambos carriles, con métricas y motivo de descarte
  data/salud_capa1_carril2.csv — tabla para revisar a mano en capa 2

COSTE DE API (aprox.)
  Carril 1B: ~14 ADR x llamadas del filtro de calidad (una vez; luego solo
  1 llamada por ADR salvo trimestre nuevo).
  Carril 2: 1 (screener) + 4 por candidato. Con ~150 candidatos, ~600
  llamadas → ~2-3 min con el límite de 300/min del plan Starter.
"""

import json
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

# Mismo principio que calidad_universo.py: todos los imports arriba, para
# que un ImportError salte en el primer segundo y no a mitad de ejecución.
from filtro_calidad_v1 import get, BASE, UMBRAL_PCT_SOSTENIDO  # noqa: E402
from calidad_universo import actualizar_ticker, recalcular_todos_los_cortes  # noqa: E402

RUTA_UNIVERSO_SP500 = "data/calidad_universo.json"
RUTA_SP500 = "data/sp500_universo.csv"
RUTA_CACHE_ADR = "data/salud_adr_calidad.json"
RUTA_CACHE_1C = "data/salud_1c_calidad.json"
RUTA_SALIDA = "data/salud_capa1.json"
RUTA_SALIDA_CSV = "data/salud_capa1_carril2.csv"

SECTOR_SP500 = "Health Care"  # etiqueta GICS de Wikipedia, la del CSV

# ADR / acciones extranjeras de salud cotizando en EE. UU.
# (ticker, subindustria GICS aproximada). Los OTC pueden venir con datos
# incompletos en FMP: si salen como "error" o "no_calculable", se revisan
# a mano o se descartan — no se fuerza nada.
ADR_SALUD = [
    ("NVO", "Pharmaceuticals"),           # Novo Nordisk — NYSE
    ("AZN", "Pharmaceuticals"),           # AstraZeneca — NASDAQ
    ("NVS", "Pharmaceuticals"),           # Novartis — NYSE
    ("SNY", "Pharmaceuticals"),           # Sanofi — NASDAQ
    ("GSK", "Pharmaceuticals"),           # GSK — NYSE
    ("TAK", "Pharmaceuticals"),           # Takeda — NYSE
    ("ALC", "Health Care Supplies"),      # Alcon — NYSE
    ("SNN", "Health Care Equipment"),     # Smith & Nephew — NYSE
    ("PHG", "Health Care Equipment"),     # Philips — NYSE
    ("RHHBY", "Pharmaceuticals"),         # Roche — OTC
    ("LZAGY", "Life Sciences Tools & Services"),  # Lonza — OTC
    ("SMMNY", "Health Care Equipment"),   # Siemens Healthineers — OTC
    ("ESLOY", "Health Care Supplies"),    # EssilorLuxottica — OTC
    ("CHGCY", "Pharmaceuticals"),         # Chugai — OTC
]

# --- Carril 2 ---
CAP_MIN = 2_000_000_000
CAP_MAX = 30_000_000_000
MARGEN_BRUTO_FARMA = 0.65
MARGEN_BRUTO_RESTO = 0.60
ANOS_CAJA_MIN = 3.0
DILUCION_MAX = 0.05
# Industrias FMP que cuentan como "fármaco" para el umbral de margen.
# Coincidencia por subcadena (FMP ha cambiado nombres alguna vez):
INDUSTRIAS_FARMA = ("Biotechnology", "Drug Manufacturers", "Pharmaceuticals")
# Excluidas por motor de demanda (riesgo político, decisión 2026-12-01):
INDUSTRIAS_EXCLUIDAS = ("Healthcare Plans",)
# Misma exclusión en el carril 1 (S&P 500), por subindustria GICS.
# Corregido 2026-12-02: antes solo se aplicaba en el carril 2 y UNH se coló.
SUBINDUSTRIAS_EXCLUIDAS_SP500 = ("Managed Health Care",)
# Software sanitario: se mantiene, pero etiquetado como subsector propio
# (decisión 2026-12-02) porque correlaciona con el factor tecnológico.
INDUSTRIAS_SOFTWARE = ("Healthcare Information Services",)
# Tickers que se quieren seguir explícitamente: el resumen dice en qué
# carril cayeron y por qué pasaron o no (o si no entraron en ninguno).
SEGUIMIENTO = ["MRNA", "ARGX"]
PAUSA_LLAMADA = 0.22  # ~270 llamadas/min, por debajo del límite de 300


# ---------------------------------------------------------------- carril 1

def carril1_sp500():
    with open(RUTA_UNIVERSO_SP500) as f:
        universo = json.load(f)["universo"]
    salud = [u for u in universo if u.get("sector") == SECTOR_SP500
             and u.get("subindustria") not in SUBINDUSTRIAS_EXCLUIDAS_SP500]
    supervivientes = [u for u in salud if u.get("supera_filtro_calidad")]
    print(f"Carril 1A — S&P 500 salud: {len(salud)} compañías, "
          f"{len(supervivientes)} pasan calidad")
    return salud, supervivientes


def _filtro_calidad_lista(tickers_sub, ruta_cache, etiqueta):
    """Pasa una lista de (ticker, subindustria) por el MISMO filtro de
    calidad que el S&P 500 (actualizar_ticker + recalcular_todos_los_cortes
    de calidad_universo.py), con caché propia para no repetir llamadas."""
    try:
        with open(ruta_cache) as f:
            previo = {u["ticker"]: u for u in json.load(f)["universo"]}
    except FileNotFoundError:
        previo = {}

    universo = {}
    for ticker, subindustria in tickers_sub:
        entrada, recalculado = actualizar_ticker(
            ticker, SECTOR_SP500, subindustria, previo.get(ticker)
        )
        universo[ticker] = entrada
        if recalculado:
            print(f"  {ticker}: recalculado (metodo={entrada.get('metodo')})")

    # "Health Care" no está en los grupos de corte por percentil
    # (Utilities/REITs), así que los cortes son umbrales fijos y es válido
    # aplicarlos sobre este subconjunto aislado.
    if universo:
        universo = recalcular_todos_los_cortes(universo)

    with open(ruta_cache, "w") as f:
        json.dump({"generado_en_utc": datetime.now(timezone.utc).isoformat(),
                   "universo": list(universo.values())},
                  f, indent=2, ensure_ascii=False)

    lista = list(universo.values())
    supervivientes = [u for u in lista if u.get("supera_filtro_calidad")]
    con_problemas = [u["ticker"] for u in lista
                     if u.get("metodo") in ("error", "no_calculable")]
    print(f"{etiqueta}: {len(lista)} analizados, {len(supervivientes)} pasan calidad")
    if con_problemas:
        print(f"  Sin datos suficientes en FMP (revisar a mano): {con_problemas}")
    return lista, supervivientes


def carril1_adr():
    return _filtro_calidad_lista(ADR_SALUD, RUTA_CACHE_ADR, "Carril 1B — ADR")


def _screener_salud(**rango_cap):
    datos = get(
        f"{BASE}/company-screener",
        sector="Healthcare",
        exchange="NYSE,NASDAQ",
        isEtf="false",
        isFund="false",
        isActivelyTrading="true",
        limit=1000,
        **rango_cap,
    )
    if not datos:
        raise RuntimeError(
            "company-screener no devolvió datos. Si el error es 402, el plan "
            "Starter no incluye el endpoint: alternativa, montar el universo "
            "con /stable/stock-list + /stable/profile filtrando por sector."
        )
    return datos


def carril1c(excluir):
    """Grandes (> CAP_MAX) de salud en NYSE/NASDAQ que no están en el
    S&P 500 ni en la lista de ADR. La subindustria que se pasa al filtro es
    la industria de FMP (no hay GICS para ellas)."""
    datos = _screener_salud(marketCapMoreThan=CAP_MAX)
    lista = []
    for d in datos:
        industria = d.get("industry") or ""
        if d.get("symbol") in excluir:
            continue
        if any(x in industria for x in INDUSTRIAS_EXCLUIDAS):
            continue
        lista.append((d["symbol"], industria))
    print(f"Carril 1C — grandes fuera del S&P 500: {len(datos)} del screener, "
          f"{len(lista)} tras exclusiones → {[t for t, _ in lista]}")
    return _filtro_calidad_lista(lista, RUTA_CACHE_1C,
                                 "Carril 1C — grandes fuera del S&P 500")


# ---------------------------------------------------------------- carril 2

def universo_carril2(excluir):
    datos = _screener_salud(marketCapMoreThan=CAP_MIN, marketCapLowerThan=CAP_MAX)
    candidatos = []
    for d in datos:
        industria = d.get("industry") or ""
        if d.get("symbol") in excluir:
            continue
        if any(x in industria for x in INDUSTRIAS_EXCLUIDAS):
            continue
        candidatos.append({
            "ticker": d["symbol"],
            "nombre": d.get("companyName"),
            "industria": industria,
            "subsector": ("Software sanitario"
                          if any(x in industria for x in INDUSTRIAS_SOFTWARE)
                          else industria),
            "pais": d.get("country"),
            "market_cap": d.get("marketCap"),
        })
    print(f"Carril 2 — universo: {len(datos)} del screener, "
          f"{len(candidatos)} tras excluir S&P 500/ADR del carril 1 y aseguradoras")
    print("  Industrias:", pd.Series([c["industria"] for c in candidatos])
          .value_counts().to_dict())
    return candidatos


def _serie(datos, campo):
    return [d.get(campo) for d in datos]


def _suma(valores):
    vals = [v for v in valores if v is not None]
    return float(sum(vals)) if len(vals) == len(valores) else None


def metricas_carril2(c):
    """Calcula las métricas de capa 1 para un candidato. Usa trimestres
    (8 de ventas, 4 de caja) para tener TTM y TTM del año anterior."""
    t = c["ticker"]
    inc = get(f"{BASE}/income-statement", symbol=t, period="quarter", limit=8) or []
    time.sleep(PAUSA_LLAMADA)
    cf = get(f"{BASE}/cash-flow-statement", symbol=t, period="quarter", limit=4) or []
    time.sleep(PAUSA_LLAMADA)
    bs = get(f"{BASE}/balance-sheet-statement", symbol=t, period="quarter", limit=1) or []
    time.sleep(PAUSA_LLAMADA)

    m = dict(c)
    if len(inc) < 4 or len(cf) < 4 or not bs:
        m["descarte"] = "datos_insuficientes"
        return m

    # FMP devuelve del más reciente al más antiguo
    ventas = _serie(inc, "revenue")
    bruto = _serie(inc, "grossProfit")
    acciones = _serie(inc, "weightedAverageShsOutDil")

    ventas_ttm = _suma(ventas[:4])
    bruto_ttm = _suma(bruto[:4])
    fcf_ttm = _suma(_serie(cf, "freeCashFlow"))
    caja = (bs[0].get("cashAndCashEquivalents") or 0) + (bs[0].get("shortTermInvestments") or 0)

    m["moneda_reporte"] = inc[0].get("reportedCurrency")
    m["ventas_ttm"] = ventas_ttm
    m["margen_bruto_ttm"] = (bruto_ttm / ventas_ttm) if ventas_ttm else None
    m["fcf_ttm"] = fcf_ttm
    m["caja"] = caja
    if fcf_ttm is None:
        m["anos_caja"] = None
    elif fcf_ttm >= 0:
        m["anos_caja"] = float("inf")
    else:
        m["anos_caja"] = caja / (-fcf_ttm)

    if len(inc) >= 8:
        ventas_ttm_prev = _suma(ventas[4:8])
        m["crec_ventas_ttm"] = (ventas_ttm / ventas_ttm_prev - 1) if ventas_ttm_prev else None
        if acciones[0] and acciones[4]:
            m["dilucion_interanual"] = acciones[0] / acciones[4] - 1
        else:
            m["dilucion_interanual"] = None
    else:
        m["crec_ventas_ttm"] = None
        m["dilucion_interanual"] = None

    # trimestres con crecimiento secuencial entre los 4 últimos
    secuencial = [
        (ventas[i] is not None and ventas[i + 1] not in (None, 0) and ventas[i] > ventas[i + 1])
        for i in range(min(4, len(ventas) - 1))
    ]
    m["trimestres_crec_secuencial"] = int(sum(secuencial))

    # --- cortes ---
    es_farma = any(x in (c.get("industria") or "") for x in INDUSTRIAS_FARMA)
    umbral_margen = MARGEN_BRUTO_FARMA if es_farma else MARGEN_BRUTO_RESTO
    motivos = []
    if not ventas_ttm or ventas_ttm <= 0:
        motivos.append("sin_ventas")
    if m["margen_bruto_ttm"] is None or m["margen_bruto_ttm"] < umbral_margen:
        motivos.append(f"margen_bruto<{umbral_margen:.0%}")
    if m["anos_caja"] is None or m["anos_caja"] < ANOS_CAJA_MIN:
        motivos.append("caja<3a")
    if m["dilucion_interanual"] is None or m["dilucion_interanual"] > DILUCION_MAX:
        motivos.append("dilucion>5%")
    m["descarte"] = ",".join(motivos) if motivos else None
    return m


def carril2(excluir):
    candidatos = universo_carril2(excluir)
    resultados = []
    for i, c in enumerate(candidatos, 1):
        try:
            resultados.append(metricas_carril2(c))
        except Exception as e:
            r = dict(c)
            r["descarte"] = f"error:{type(e).__name__}"
            resultados.append(r)
        if i % 25 == 0:
            print(f"  {i}/{len(candidatos)}")
    pasan = [r for r in resultados if not r.get("descarte")]
    print(f"Carril 2 — pasan capa 1: {len(pasan)} de {len(resultados)}")
    return resultados, pasan


# ---------------------------------------------------------------- main

def _seguimiento(salud_sp, adr, grandes, resultados_c2):
    """Dice en qué carril cayó cada ticker de SEGUIMIENTO y con qué
    resultado, para no depender de buscarlo a mano en el JSON."""
    carril1 = [("1A S&P 500", salud_sp), ("1B ADR", adr), ("1C grandes", grandes)]
    print("\nSeguimiento:")
    for t in SEGUIMIENTO:
        donde = None
        for nombre, lista in carril1:
            u = next((x for x in lista if x.get("ticker") == t), None)
            if u:
                estado = ("PASA calidad" if u.get("supera_filtro_calidad")
                          else f"no pasa calidad (metodo={u.get('metodo')})")
                donde = f"carril {nombre}: {estado}"
                break
        if donde is None:
            r = next((x for x in resultados_c2 if x.get("ticker") == t), None)
            if r:
                donde = ("carril 2: PASA capa 1" if not r.get("descarte")
                         else f"carril 2: descartado ({r['descarte']})")
        print(f"  {t}: {donde or 'no está en ningún universo (revisar sector/bolsa en FMP)'}")


def main():
    assert UMBRAL_PCT_SOSTENIDO == 0.70, (
        "filtro_calidad_v1 desactualizado en memoria. En Colab, reinicia el "
        "entorno de ejecución y vuelve a correr."
    )

    salud_sp, c1a = carril1_sp500()
    adr, c1b = carril1_adr()

    sp500 = set(pd.read_csv(RUTA_SP500)["ticker"])
    excluir = sp500 | {t for t, _ in ADR_SALUD}
    grandes, c1c = carril1c(excluir)
    excluir |= {u["ticker"] for u in grandes}
    resultados_c2, c2 = carril2(excluir)

    salida = {
        "generado_en_utc": datetime.now(timezone.utc).isoformat(),
        "parametros_carril2": {
            "cap_min": CAP_MIN, "cap_max": CAP_MAX,
            "margen_bruto_farma": MARGEN_BRUTO_FARMA,
            "margen_bruto_resto": MARGEN_BRUTO_RESTO,
            "anos_caja_min": ANOS_CAJA_MIN, "dilucion_max": DILUCION_MAX,
        },
        "carril1_sp500_supervivientes": [u["ticker"] for u in c1a],
        "carril1_adr_supervivientes": [u["ticker"] for u in c1b],
        "carril1_adr_detalle": adr,
        "carril1c_supervivientes": [u["ticker"] for u in c1c],
        "carril1c_detalle": grandes,
        "carril2_pasan": [r["ticker"] for r in c2],
        "carril2_detalle": resultados_c2,
    }
    with open(RUTA_SALIDA, "w") as f:
        json.dump(salida, f, indent=2, ensure_ascii=False, default=str)

    df = pd.DataFrame(resultados_c2)
    if not df.empty:
        df = df.replace([np.inf], 99.0)  # 99 = FCF positivo, caja ilimitada
        df["pasa_capa1"] = df["descarte"].isna()
        df.sort_values(["pasa_capa1", "crec_ventas_ttm"], ascending=[False, False],
                       na_position="last").to_csv(RUTA_SALIDA_CSV, index=False)

    print("\n=== RESUMEN ===")
    print(f"Carril 1 (calidad): {len(c1a)} S&P 500 + {len(c1b)} ADR + "
          f"{len(c1c)} grandes fuera del S&P 500 "
          f"→ {[u['ticker'] for u in c1a + c1b + c1c]}")
    print(f"Carril 2 (emergente): {len(c2)} pasan a capa 2 → {[r['ticker'] for r in c2]}")
    software = [r["ticker"] for r in c2 if r.get("subsector") == "Software sanitario"]
    if software:
        print(f"  de ellas, software sanitario (subsector aparte): {software}")
    _seguimiento(salud_sp, adr, grandes, resultados_c2)


if __name__ == "__main__":
    main()
