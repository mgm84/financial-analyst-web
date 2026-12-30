"""
Refresco diario de precios y rendimientos por periodo — para el dashboard
===========================================================================
Corre en GitHub Actions (tiene salida libre a internet, mi sandbox no),
escribe JSON, Claude lo lee y lo sincroniza al dashboard y al correo.

Calcula, para cada ticker, precio actual y variación % en varios periodos
frente al cierre más reciente disponible en o antes de cada fecha de
referencia (mismo criterio que usa screen_percentiles_v3.py con valor_en),
salvo 1D (ver nota abajo). También escribe el tipo de cambio EUR/USD del día.

NOTA 1D (fix 2026-09-15): antes se calculaba con "hoy - 1 dia calendario"
como fecha de referencia. El job corre a las 06:00 UTC, antes de la
apertura de NYSE -- a esa hora "el precio de hoy" (quote) y "el cierre de
ayer" (historico) resuelven ambos al mismo cierre de la ultima sesion, asi
que la resta siempre daba 0%. Fix: 1D ya no usa fechas de calendario, usa
directamente los dos ultimos cierres de la serie historica (el ultimo
cierre disponible vs el cierre de la sesion anterior a esa) -- funciona
igual corra el job cuando corra, y es justo lo que pidio Mariano: "el 1D
seria el cierre del dia anterior".

NOTA EU_TICKERS (añadido 2026-09-15): EQQQ y VUSA cotizan en bolsas
europeas (Xetra/LSE/Euronext) que el plan de FMP contratado no cubre.
FMP no tiene API pública documentada para esas plazas en este plan; en vez
de dar de alta un proveedor nuevo (EODHD) solo para dos ETFs que "no se
tocan de momento", uso yfinance (gratis, sin API key, ya estaba previsto
como complemento en el plan original del proyecto). Corren en una segunda
pasada, con sus propias funciones de descarga, pero reutilizan el mismo
periodo_pct/chg_ultimo_cierre/high_52w que los tickers de FMP.

VUSA confirmado por Mariano (2026-09-15): Euronext Amsterdam, EUR, sufijo
.AS -- verificado que existe en Yahoo Finance. No hace falta conversion de
divisa para este, a diferencia de TSM/ASML en screen_percentiles_v3.py.

EQQQ: OJO, sigue sin confirmar del todo. Mariano dijo "Amsterdam" para
los dos, pero al verificar por mi cuenta la cotizacion principal de EQQQ
en Euronext es Paris (XPAR), no Amsterdam -- Yahoo Finance no me devuelve
resultado para EQQQ.AS en la busqueda, si para EQQQ.PA (Paris), EQQQ.DE
(Xetra) y EQQQ.L (Londres). Dejo EQQQ.AS puesto como placeholder: si no
existe de verdad, el script lo registra en tickers_fallidos y sigue sin
romperse, pero muy probablemente falle cada dia hasta que se corrija.
Pendiente de que Mariano confirme mirando el ticker exacto en su DEGIRO.

NO cubre noticias (eso sigue siendo manual). Tampoco calcula nada de
cantidades/valor de cartera -- eso vive en un fichero de posiciones aparte
(pendiente) que se combina con estos precios en el paso de sync.

FIX 2026-09-17 (detectado por Mariano en el correo diario -- "los datos
son del cierre de un dia antes de lo que pone"): el JSON solo llevaba
"generado_en_utc" (el instante en que corrio el script), y
build_emails_prod.py usaba esa fecha tal cual para el titulo "Cierre
{fecha}". El job corre a las 06:00 UTC, horas antes de que abra
(13:30 UTC) y cierre (20:00 UTC) el NYSE -- asi que el precio que se trae
SIEMPRE es el del ultimo cierre ya consumado, que es el dia BURSATIL
ANTERIOR al dia en que corre el script. Al usar la fecha de ejecucion
como si fuera la fecha del cierre, el correo quedaba etiquetado un dia
por delante de los precios reales.

Fix: se anade "fecha_cierre" a nivel raiz del JSON (fecha real, en
formato YYYY-MM-DD, del ultimo cierre disponible en la serie historica
del primer ticker US que responda bien -- todos los tickers US cotizan
en el mismo calendario NYSE/Nasdaq) y tambien "fecha" por ticker
(informativo, por si algun dia hay que depurar un desfase puntual entre
plazas). compute_patrimonio.py y build_emails_prod.py se actualizan para
leer "fecha_cierre" en vez de derivar la fecha de "generado_en_utc".

FIX 2026-09-22 (Mariano: "algunos dias tenemos problemas para obtener los
precios de EQQQ y VUSA, error de Yahoo"): yfinance/Yahoo falla de forma
intermitente (rate limiting o caida puntual del endpoint), y hasta ahora
eso dejaba a EQQQ/VUSA sin precio ese dia -- aparecian en
tickers_fallidos, sin valor en el dashboard ni en el correo. Fix: cuando
Yahoo no tiene un cierre de HOY fiable para uno de los EU_TICKERS, se usa
como referencia el ETF equivalente de mercado US que YA se pide via FMP
(EQQQ -> QQQ, ambos Nasdaq-100; VUSA -> VOO, ambos S&P 500 -- mismo indice
subyacente).

FIX 2026-09-23, y CORRECCION real 2026-09-26 v1 y v2 (ver el historial
completo en `claude/automatizacion-tramos-percentiles.md` del proyecto --
aqui solo el resumen de la version final, que es la que importa):

  - 23/09: encontrado que yfinance devuelve, para estos dos ETPs europeos
    de poco volumen, una ultima fila (la del dia mas reciente) con
    Close = NaN sin lanzar excepcion -- el "1D" salia vacio y el proxy
    nunca se disparaba porque no habia ningun error que lo activase. El
    primer intento de arreglo (descartar esa fila sin mas) estaba mal:
    dejaba "el ultimo cierre" apuntando a un dia entero mas viejo, sin
    avisar, y el 1D podia salir con el SIGNO CONTRARIO al movimiento
    real (visto en produccion el 26/09: EQQQ/VUSA en rojo el mismo dia
    que QQQ/VOO, mismos indices, cerraban en verde).

  - 26/09 v1: se cambio a lanzar una excepcion (activar el proxy) en vez
    de descartar la fila en silencio -- correcto en cuanto a CUANDO usar
    el proxy, pero el proxy en si tenia un bug de fondo que hasta
    entonces nunca se habia visto disparar de verdad: calculaba
    "price_eur = precio_del_proxy_en_usd / tipo_de_cambio", es decir,
    sustituia el precio ABSOLUTO del proxy (QQQ/VOO) por el de EQQQ/VUSA.
    Esto asume que el proxy y el ticker europeo tienen el mismo valor
    liquidativo (NAV) por participacion, ajustado solo por la divisa --
    cierto por pura coincidencia para EQQQ/QQQ (ambos rondan niveles de
    precio parecidos), pero FALSO para VUSA/VOO: VOO cotiza en torno a
    $700/participacion y VUSA en torno a 125-130 EUR/participacion --
    son estructuras de fondo distintas con el mismo indice subyacente,
    no la misma accion en dos monedas. Al dispararse el proxy en real por
    primera vez (26/09), esto infló el precio de VUSA a ~624 EUR (el
    nivel de VOO convertido a EUR) en vez de ~128 EUR reales, y disparo
    el patrimonio total de forma artificial (~+73.000 EUR de mas).

  - 26/09 v2 (ESTA VERSION, la correcta): el proxy ya NO sustituye el
    precio absoluto del proxy. En su lugar, usa el RETORNO relativo del
    proxy (convertido a EUR dia a dia, ya construido en
    `serie_proxy_en_eur`) entre el ULTIMO CIERRE REAL CONOCIDO de este
    mismo ticker (no del proxy) y hoy, y aplica ese retorno sobre el
    precio real del propio ticker: `price_eur = precio_base_real *
    (1 + retorno_proxy_en_eur)`. Asi el precio, el 1D, el 5D/1M/etc. y el
    high52 quedan siempre en la escala de precio REAL de EQQQ/VUSA, sea
    cual sea la escala del proxy -- el proxy solo aporta el movimiento
    relativo del dia, nunca un nivel absoluto. El "ultimo cierre real
    conocido" sale de la propia serie de yfinance si esta parcialmente
    disponible (fallo solo en la fila mas reciente), o si yfinance no
    responde nada en absoluto, del `data/market_data.json` que ya existe
    en el repo (el commit de ayer, antes de que este script lo
    sobreescriba) -- la cadena de proxies encadenados dia a dia no
    acumula el error de escala porque siempre se parte de un retorno, no
    de un precio absoluto ajeno.

Cada ticker que use proxy lleva "proxy": true, "proxy_de": <ticker US>,
"proxy_precio_base"/"proxy_fecha_base" (el ancla real usada) y
"proxy_retorno_aplicado_pct" en su entrada de "market". No se anade a
"tickers_fallidos" (si tiene precio, aunque sea proxy, no ha fallado) --
se anade a la nueva lista raiz "proxies_usados" en su lugar, para que sea
facil detectarlo sin recorrer todos los tickers.

AÑADIDO 2026-12-10 (plan de pensiones DGSFP N2247, ver
claude/plan-pensiones-naranja-ing.md del proyecto para el contexto
completo): N2247 no es un ticker de mercado (ni FMP ni yfinance lo
cubren -- es un plan de pensiones español, identificado por su codigo
de registro DGSFP, no por ISIN). Se resuelve en un tercer bloque
separado, via scraping de quefondos.com (ver fetch_pension_plan.py),
y se escribe en "market" con la MISMA forma que el resto de tickers
para que compute_patrimonio.py lo trate sin cambios especiales.

OJO -- "chg" se fuerza a {"1D": 0.0, "5D": 0.0}, nunca {} ni ausente:
compute_patrimonio.py::calcular_bloque() marca "incompleto": true en
cuanto chg.get(periodo) es None, y con incompleto=true nunca calcula
rendimiento_pct (queda None para siempre, no solo el primer dia). 0.0
es una asuncion (no una medicion: no sabemos si el VL subio o bajo desde
ayer), pero es la unica que no rompe el calculo ponderado de Total. La
caja de Pensión en el correo (build_kpi_header en composicion_cartera.py)
no muestra este "1D" de todas formas -- muestra la fecha del VL en su
lugar, precisamente porque no es un dato fiable.

Si fetch_vl falla (ok=False), simplemente NO se añade la entrada a
"market" -- igual que un ticker FMP/yfinance que falla, se añade a
"tickers_fallidos" y calcular_bloque() la trata como "excluida" /
"incompleto", nunca se inventa un valor ni se repite el de ayer.

FIX 2026-12-21 (detectado por Mariano en el correo diario -- EQQQ mostraba
669,54 EUR cuando el cierre real del dia era 633,20 EUR): el precio de
los EU_TICKERS, cuando "fresco" daba True, salia de quote_yf(), que usaba
yf.Ticker(simbolo).fast_info["last_price"] -- una llamada a Yahoo
COMPLETAMENTE SEPARADA de la serie historica (historical_close_series_yf)
que se usa para decidir si el dato es "fresco". fast_info es conocido por
devolver un precio cacheado/obsoleto para ETPs de poco volumen como estos
(ver nota EU_TICKERS mas arriba), sin ninguna garantia de estar
sincronizado con la fecha de la serie historica: la fecha pasaba la
validacion de "fresco", pero el precio adjunto a esa fecha podia venir de
otro momento completamente distinto (en el caso detectado, un nivel
cercano al maximo de octubre). La ironia es que la rama proxy (pensada
para cuando algo YA fallo) nunca tuvo este problema, porque usa
df.iloc[-1]["close"] -- el propio cierre de la serie historica ya
validada -- en vez de pedirle un dato nuevo a Yahoo. Fix: se elimina
quote_yf() y la rama "fresco" usa ahora ese mismo patron: el precio
siempre sale de la fila de df que ya se valido como fresca, nunca de una
segunda llamada a Yahoo. La moneda ya no se lee de fast_info tampoco --
se fija a "EUR" (EQQQ.DE cotiza en Xetra, VUSA.AS en Euronext Amsterdam,
ambas plazas en EUR), dato que no cambia y que fast_info no aportaba
ninguna fiabilidad extra para obtener.
"""

import os
import json
import time
from pathlib import Path

import requests
import pandas as pd
import yfinance as yf

from fetch_pension_plan import fetch_vl

API_KEY = os.environ["FMP_API_KEY"]

BASE = "https://financialmodelingprep.com/stable"
EP_QUOTE = f"{BASE}/quote"
EP_HIST = f"{BASE}/historical-price-eod/full"

PAUSA = 0.4
DIAS_HISTORIA = 400  # ~52 semanas + margen, cubre también 1Y

TICKERS = [
    "EQIX", "ASML", "AVGO", "TSM", "PWR", "ETN", "ANET",   # Capas sectoriales IA
    "GOOGL", "AMD", "MSFT", "MU", "NVDA", "META", "ANT",       # Equity (acciones, DEGIRO) -- PLTR vendida 2026-09-15, ya no se pide
    "VOO", "QQQ", "QQQM", "IVW",                              # GBM México
]

# Sufijo .AS = Euronext Amsterdam (EUR) -- confirmado por Mariano.
EU_TICKERS = {
    "EQQQ": "EQQQ.DE",   # Invesco EQQQ Nasdaq-100 UCITS ETF (DEGIRO)
    "VUSA": "VUSA.AS",   # Vanguard S&P 500 UCITS ETF (DEGIRO)
}

# Proxy de mercado US para cuando Yahoo no tiene un cierre de HOY fiable
# para el equivalente europeo -- mismo indice subyacente, ya se pide de
# todas formas para GBM Mexico. Ver nota "CORRECCION 2026-09-26 v2" en la
# cabecera: se usa solo como fuente del RETORNO relativo del dia, nunca
# como sustituto del precio absoluto (QQQ y VOO NO tienen el mismo NAV
# por participacion que EQQQ/VUSA).
PROXY_TICKERS = {
    "EQQQ": "QQQ",   # Invesco EQQQ (Nasdaq-100 UCITS) -> Invesco QQQ (Nasdaq-100, US)
    "VUSA": "VOO",   # Vanguard S&P 500 UCITS -> Vanguard S&P 500 (US)
}

# FIX 2026-12-23 (ver incidente EQQQ 2026-12-22, detectado por Mariano: el
# correo mostro 668,21 EUR calculados cuando el cierre real, segun DEGIRO
# Y TradingView -- dos fuentes independientes -- era 633 EUR). El ancla del
# proxy (precio_base) solo tenia 1 dia habil de antiguedad (viernes 18/12 ->
# lunes 21/12, justo el caso normal de esta rama), asi que un control de
# "antiguedad en dias" NO habria detectado nada raro -- el problema no era
# que el ancla fuese vieja, era que el VALOR en si (669,54 EUR del 18/12,
# via yfinance) estaba mal de origen. Se descarto un dividendo/distribucion
# como causa (el yield anual total de EQQQ es ~0,3%, no puede mover un 5%).
# Ver ancla_sospechosa() mas abajo para el control que se añade.
UMBRAL_DIVERGENCIA_ANCLA_PCT = 3.0  # puntos porcentuales

# Planes de pensiones españoles (codigo DGSFP, NO ticker de mercado) --
# ver nota "AÑADIDO 2026-12-10" en la cabecera y fetch_pension_plan.py.
PENSIONES_DGSFP = ["N2247"]

OUT_PATH = Path("data/market_data.json")


def get_json(url, **params):
    params["apikey"] = API_KEY
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    time.sleep(PAUSA)
    return r.json()


def historical_close_series(symbol, desde, hasta):
    data = get_json(EP_HIST, symbol=symbol, **{"from": desde, "to": hasta})
    filas = data.get("historical", data) if isinstance(data, dict) else data
    df = pd.DataFrame(filas)[["date", "close"]]
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


def historical_close_series_yf(symbol, desde):
    """Equivalente a historical_close_series pero via yfinance, para
    tickers europeos que FMP no cubre en el plan contratado.

    Descarta cualquier fila sin cierre valido (yfinance devuelve, para
    estos dos ETPs de poco volumen, una fila del dia mas reciente con
    Close = NaN cuando ese cierre todavia no esta consolidado en el
    momento en que corre el job -- sin lanzar ninguna excepcion). NO se
    decide aqui si el resultado es "fresco" o no: eso lo compara el
    llamador contra fecha_cierre_us, porque solo el llamador sabe que
    fecha se espera. Ver "CORRECCION 2026-09-26" en la cabecera del
    fichero para el porque de este diseño (huyendo tanto de fingir un
    cierre de hoy que no lo es, como de descartar en silencio una serie
    que en realidad es utilizable como ancla del proxy)."""
    hist = yf.Ticker(symbol).history(start=desde, auto_adjust=False)
    if hist.empty:
        raise ValueError(f"yfinance sin datos para {symbol}")
    df = hist.reset_index()[["Date", "Close"]].rename(columns={"Date": "date", "Close": "close"})
    df["date"] = pd.to_datetime(df["date"]).dt.tz_localize(None)
    df = df.sort_values("date").reset_index(drop=True)
    df = df.dropna(subset=["close"]).reset_index(drop=True)
    if df.empty:
        raise ValueError(f"yfinance solo devuelve cierres NaN para {symbol}")
    return df


def ultimo_conocido_en_disco(ticker):
    """Best-effort: lee el market_data.json que YA existe en el repo (el
    commit de ayer, antes de que este mismo script lo sobreescriba al
    final) y devuelve (precio, fecha) del ultimo dato que tuviera ese
    ticker -- sea un cierre real o el resultado de un proxy de un dia
    anterior. Esto solo hace falta como ancla del proxy cuando yfinance
    no devuelve NADA hoy (ni siquiera una serie parcial) -- ver
    "CORRECCION 2026-09-26 v2" en la cabecera. La cadena de proxies
    encadenados dia a dia no acumula error de escala porque cada uno
    parte de un RETORNO relativo, nunca del precio absoluto del proxy.
    Devuelve (None, None) si no hay nada usable."""
    if not OUT_PATH.exists():
        return None, None
    try:
        anterior = json.loads(OUT_PATH.read_text())
        info = anterior.get("market", {}).get(ticker)
        if not info or info.get("price") is None or not info.get("fecha"):
            return None, None
        return float(info["price"]), pd.Timestamp(info["fecha"])
    except Exception:
        return None, None


def ultimo_valor_pension_en_disco(codigo):
    """FIX 2026-12-23 (ver incidente pension N2247 detectado por Mariano:
    el VL se quedo clavado 4 dias seguidos en el mismo valor Y la misma
    fecha, 151,343439 EUR / 15-12, mientras quefondos.com ya mostraba un
    VL mas reciente). Devuelve (price, fecha) del ultimo valor COMMITEADO
    para `codigo`, en crudo, SOLO para comparar por igualdad exacta contra
    el valor recien scrapeado -- deliberadamente no reutiliza el
    pd.Timestamp(...) de ultimo_conocido_en_disco() porque la fecha de un
    plan de pensiones viene como texto dd/mm/aaaa (formato de
    quefondos.com), no aaaa-mm-dd, y parsearla de forma generica es mas
    riesgoso que innecesario aqui: solo se necesita comparar cadenas.
    Devuelve (None, None) si no hay nada usable."""
    if not OUT_PATH.exists():
        return None, None
    try:
        anterior = json.loads(OUT_PATH.read_text())
        info = anterior.get("market", {}).get(codigo)
        if not info or info.get("price") is None or not info.get("fecha"):
            return None, None
        return info["price"], info["fecha"]
    except Exception:
        return None, None


def valor_en_o_antes(df, fecha):
    prev = df[df["date"] <= fecha]
    if len(prev) == 0:
        return None
    return float(prev.iloc[-1]["close"])


def periodo_pct(df, hoy_precio, hoy_fecha, dias_atras=None, fecha_ref=None):
    ref_fecha = fecha_ref if fecha_ref is not None else (hoy_fecha - pd.Timedelta(days=dias_atras))
    ref_precio = valor_en_o_antes(df, ref_fecha)
    if ref_precio is None or ref_precio == 0:
        return None
    return round((hoy_precio / ref_precio - 1) * 100, 2)


def chg_ultimo_cierre(df):
    """1D real: ultimo cierre vs el cierre de la sesion inmediatamente
    anterior, sin pasar por fechas de calendario. Ver nota en la cabecera
    del fichero -- esto es lo que corrige el bug del 1D siempre en 0%."""
    if len(df) < 2:
        return None
    ultimo = float(df.iloc[-1]["close"])
    anterior = float(df.iloc[-2]["close"])
    if anterior == 0 or pd.isna(ultimo) or pd.isna(anterior):
        return None
    return round((ultimo / anterior - 1) * 100, 2)


def high_52w(df):
    ventana = df[df["date"] >= (df["date"].max() - pd.Timedelta(days=365))]
    if len(ventana) == 0:
        return None
    return round(float(ventana["close"].max()), 2)


def chg_periodos(df, price, hasta, year_start):
    return {
        "1D": chg_ultimo_cierre(df),
        "5D": periodo_pct(df, price, hasta, dias_atras=7),
        "1M": periodo_pct(df, price, hasta, dias_atras=30),
        "3M": periodo_pct(df, price, hasta, dias_atras=91),
        "6M": periodo_pct(df, price, hasta, dias_atras=182),
        "YTD": periodo_pct(df, price, hasta, fecha_ref=year_start),
        "1Y": periodo_pct(df, price, hasta, dias_atras=365),
    }


def serie_proxy_en_eur(df_proxy_usd, fx_df):
    """Convierte una serie historica de cierres USD (del ticker proxy) a
    EUR, dia a dia -- cada cierre se divide por el cierre EUR/USD de ESE
    MISMO dia (o el disponible mas reciente en o antes, via merge_asof),
    no por un tipo de cambio unico congelado. Necesario para que el
    RETORNO del proxy en EUR (usado para escalar el precio real de
    EQQQ/VUSA, ver CORRECCION 2026-09-26 v2) refleje el retorno real
    (indice en USD + movimiento de la divisa), no solo el retorno en USD
    del proxy."""
    df_eur = pd.merge_asof(
        df_proxy_usd.sort_values("date"),
        fx_df.sort_values("date"),
        on="date", suffixes=("", "_fx"), direction="backward",
    )
    df_eur["close"] = df_eur["close"] / df_eur["close_fx"]
    return df_eur[["date", "close"]].dropna().reset_index(drop=True)


def ancla_sospechosa(df_propio, fecha_base, df_proxy_eur, umbral_pct=UMBRAL_DIVERGENCIA_ANCLA_PCT):
    """Sanity check para el ANCLA del proxy (ver incidente EQQQ 2026-12-22:
    el ancla del 18/12 -- 669,54 EUR via yfinance -- estaba mal de origen,
    pese a tener solo 1 dia habil de antiguedad, lo cual un control de
    "antiguedad en dias" no detecta).

    Compara el movimiento del PROPIO ticker en la fecha ancla (respecto a
    su sesion anterior, ambas ya presentes en el historico que el script
    descarga de todas formas -- no hace falta ninguna llamada nueva)
    contra el movimiento del proxy en EUR en esa misma ventana de fechas.
    Si divergen mas de `umbral_pct` puntos, el ancla se considera no
    fiable y se trata como fallo (ver uso mas abajo).

    Devuelve (sospechoso: bool, detalle: str | None); (False, None) si no
    hay suficiente historia propia para comparar (en ese caso no se
    bloquea el proxy por este motivo -- el resto de guardas ya cubren la
    falta de datos)."""
    anteriores = df_propio[df_propio["date"] < fecha_base]
    if len(anteriores) == 0:
        return False, None
    cierre_anterior_propio = float(anteriores.iloc[-1]["close"])
    cierre_ancla_propio = valor_en_o_antes(df_propio, fecha_base)
    if cierre_anterior_propio == 0 or cierre_ancla_propio is None:
        return False, None
    movimiento_propio_pct = (cierre_ancla_propio / cierre_anterior_propio - 1) * 100

    proxy_en_ancla = valor_en_o_antes(df_proxy_eur, fecha_base)
    proxy_antes_de_ancla = valor_en_o_antes(df_proxy_eur, anteriores.iloc[-1]["date"])
    if proxy_en_ancla is None or proxy_antes_de_ancla is None or proxy_antes_de_ancla == 0:
        return False, None
    movimiento_proxy_pct = (proxy_en_ancla / proxy_antes_de_ancla - 1) * 100

    divergencia = abs(movimiento_propio_pct - movimiento_proxy_pct)
    if divergencia > umbral_pct:
        fecha_txt = fecha_base.strftime("%Y-%m-%d") if hasattr(fecha_base, "strftime") else str(fecha_base)
        return True, (
            f"ancla del {fecha_txt}: movimiento propio {movimiento_propio_pct:+.2f}% "
            f"vs proxy {movimiento_proxy_pct:+.2f}% "
            f"(divergencia {divergencia:.2f} puntos, umbral {umbral_pct})"
        )
    return False, None


if __name__ == "__main__":
    hasta = pd.Timestamp.today().normalize()
    desde = (hasta - pd.Timedelta(days=DIAS_HISTORIA)).strftime("%Y-%m-%d")
    hasta_str = hasta.strftime("%Y-%m-%d")

    year_start = pd.Timestamp(year=hasta.year, month=1, day=1)

    resultado = {}
    fallos = []
    proxies_usados = []
    anclas_rechazadas = []
    fecha_cierre_us = None  # fecha real (YYYY-MM-DD) del ultimo cierre US -- ver FIX 2026-09-17 en la cabecera
    series_us = {}  # guarda el DataFrame historico de cada ticker US ya pedido -- se reutiliza si hace falta como proxy

    # --- Tickers US/globales via FMP ---
    for t in TICKERS:
        try:
            df = historical_close_series(t, desde, hasta_str)
            quote = get_json(EP_QUOTE, symbol=t)
            price = float(quote[0]["price"])

            chg = chg_periodos(df, price, hasta, year_start)
            ultima_fecha = df.iloc[-1]["date"].strftime("%Y-%m-%d") if len(df) else None
            if fecha_cierre_us is None:
                fecha_cierre_us = ultima_fecha

            resultado[t] = {
                "price": price,
                "currency": "USD",
                "chg": chg,
                "high52": high_52w(df),
                "fecha": ultima_fecha,
            }
            series_us[t] = df
            print(f"  {t}: ok  ${price:,.2f}  1D={chg['1D']}%  (cierre {ultima_fecha})")
        except Exception as e:
            fallos.append(t)
            print(f"  {t}: FALLO -> {type(e).__name__}: {e}")

    # --- EUR/USD (se pide ANTES de los tickers europeos: el proxy, si
    # hace falta, necesita la serie historica para construir el retorno
    # del proxy convertido a EUR dia a dia) ---
    fx_df = None
    eur_usd = None
    try:
        fx_df = historical_close_series("EURUSD", desde, hasta_str)
        fx_quote = get_json(EP_QUOTE, symbol="EURUSD")
        eur_usd = float(fx_quote[0]["price"])
    except Exception as e:
        print(f"  EURUSD: FALLO -> {type(e).__name__}: {e}")

    # --- Tickers europeos via yfinance (FMP no los cubre en este plan) ---
    # Si el cierre de HOY no esta disponible/fresco en yfinance, se
    # escala el ULTIMO PRECIO REAL CONOCIDO de este mismo ticker con el
    # retorno relativo del proxy de mercado US (ver PROXY_TICKERS y
    # "CORRECCION 2026-09-26 v2" en la cabecera -- NUNCA se sustituye por
    # el precio absoluto del proxy, porque no comparten NAV por
    # participacion).
    for nombre, simbolo_yf in EU_TICKERS.items():
        df = None
        try:
            df = historical_close_series_yf(simbolo_yf, desde)
        except Exception as e:
            print(f"  {nombre} ({simbolo_yf}): FALLO Yahoo -> {type(e).__name__}: {e}")

        ultima_fecha_yf = df.iloc[-1]["date"] if df is not None and len(df) else None
        fresco = (
            df is not None and ultima_fecha_yf is not None
            and fecha_cierre_us is not None
            and ultima_fecha_yf.strftime("%Y-%m-%d") == fecha_cierre_us
        )

        if fresco:
            # FIX 2026-12-21 (detectado por Mariano -- EQQQ mostraba 669,54 EUR
            # cuando el cierre real era 633,20 EUR): antes, el precio salia de
            # quote_yf()/fast_info, una llamada a Yahoo DISTINTA de la serie
            # historica que se usa para validar "fresco". fast_info es poco
            # fiable para ETPs de poco volumen (puede devolver un precio
            # cacheado/obsoleto) y no hay garantia de que este sincronizado con
            # la fecha de la serie historica -- la fecha pasaba la validacion
            # pero el precio podia venir de otro momento. Fix: el precio sale
            # SIEMPRE de la misma fila de df que ya se valido como fresca
            # (mismo patron que ya usaba la rama proxy mas abajo, que nunca
            # tuvo este problema). Ya no hace falta llamar a Yahoo una segunda
            # vez ni a la funcion quote_yf() (eliminada).
            price_hoy_yf = float(df.iloc[-1]["close"])
            currency_yf = "EUR"  # EQQQ.DE (Xetra) y VUSA.AS (Euronext Amsterdam) cotizan en EUR
            chg = chg_periodos(df, price_hoy_yf, hasta, year_start)
            resultado[nombre] = {
                "price": price_hoy_yf,
                "currency": currency_yf,
                "chg": chg,
                "high52": high_52w(df),
                "fecha": fecha_cierre_us,
            }
            print(f"  {nombre} ({simbolo_yf}): ok  {price_hoy_yf:,.2f} {currency_yf}  "
                  f"1D={chg['1D']}%  (cierre {fecha_cierre_us})")
            continue

        # No fresco: o yfinance fallo del todo, o su cierre mas reciente
        # no es el de fecha_cierre_us (dato de hoy aun no consolidado).
        print(f"  {nombre} ({simbolo_yf}): dato de hoy no disponible/fresco en yfinance -- probando proxy FMP")

        # FIX 2026-12-24 (detectado por Mariano -- EQQQ y VUSA cayeron a
        # proxy el mismo dia anclando en el 22/12 pese a que el 23/12 ya
        # se habia conseguido y commiteado un cierre fresco y bueno,
        # 633,40 EUR; en EQQQ esto disparo ancla_sospechosa, en VUSA paso
        # desapercibido por poco -- divergencia de solo 0,26 puntos,
        # dentro del umbral). Causa: este bloque SIEMPRE tomaba como ancla
        # la ultima fila de `df` (la llamada EN VIVO a yfinance de HOY),
        # sin comparar nunca contra lo que ya habia commiteado en disco de
        # una ejecucion anterior -- solo caia al disco si yfinance no
        # devolvia NADA. Pero yfinance puede devolver ALGO hoy y que ese
        # "algo" sea mas viejo que un cierre que la propia serie SI dio
        # ayer (visto en produccion: el cierre del 23/12 estaba disponible
        # ayer y dejo de estarlo hoy, sin excepcion ni fila NaN de por
        # medio). Fix: comparar la fecha del ultimo commit en disco contra
        # la fecha que acaba de devolver yfinance, y quedarse siempre con
        # la mas reciente de las dos como ancla -- nunca con "la que
        # llego primero en el codigo".
        precio_base, fecha_base = None, None
        if df is not None and len(df):
            precio_base = float(df.iloc[-1]["close"])
            fecha_base = df.iloc[-1]["date"]

        precio_disco, fecha_disco = ultimo_conocido_en_disco(nombre)
        if fecha_disco is not None and (fecha_base is None or fecha_disco > fecha_base):
            precio_base, fecha_base = precio_disco, fecha_disco

        proxy_t = PROXY_TICKERS.get(nombre)
        df_proxy = series_us.get(proxy_t)
        proxy_info = resultado.get(proxy_t)
        if precio_base is None or fecha_base is None or not proxy_t or df_proxy is None or proxy_info is None or fx_df is None:
            fallos.append(nombre)
            print(f"  {nombre}: proxy no disponible (falta precio base real o datos del proxy US) -- se omite")
            continue

        df_proxy_eur = serie_proxy_en_eur(df_proxy, fx_df)
        proxy_en_base = valor_en_o_antes(df_proxy_eur, fecha_base)
        proxy_hoy = valor_en_o_antes(df_proxy_eur, hasta)
        if proxy_en_base is None or proxy_en_base == 0 or proxy_hoy is None:
            fallos.append(nombre)
            print(f"  {nombre}: proxy no disponible (serie del proxy no cubre las fechas necesarias) -- se omite")
            continue

        # FIX 2026-12-23: control de divergencia del ancla (ver incidente
        # EQQQ 2026-12-22 y ancla_sospechosa() mas arriba). Solo aplica
        # cuando tenemos historico propio real (df) con el que comparar --
        # si precio_base vino del fallback a disco (ultimo_conocido_en_disco)
        # no hay serie propia fiable para este chequeo, y el resto de
        # guardas ya cubren ese caso.
        if df is not None and len(df):
            sospechoso, detalle = ancla_sospechosa(df, fecha_base, df_proxy_eur)
            if sospechoso:
                # FIX 2026-12-23 (parte 2, a peticion de Mariano -- "conectemos
                # la pieza: usamos el precio validado cuando el ancla se
                # rechaza"): en vez de omitir el ticker entero (que lo deja a
                # 0 EUR en el Total, ver incidente del propio 23/12), se usa
                # el ultimo precio que este mismo pipeline llego a COMMITEAR
                # -- ultimo_conocido_en_disco(), ya existia pero no estaba
                # conectado aqui. OJO con un riesgo real: el precio
                # commiteado ayer puede ser el MISMO dato malo que hizo
                # saltar esta alarma la primera vez (ver incidente EQQQ
                # 2026-12-22 -- 668,21 EUR commiteado cuando el cierre real
                # era 633 EUR, el commit paso ANTES de que existiese este
                # chequeo). Para no perpetuar ese numero indefinidamente
                # etiquetado como "solo un poco viejo": si el precio YA
                # commiteado tambien lleva "ancla_rechazada": true (es decir,
                # ya era el fallback de una rechazada previa, no un precio
                # fresco ni un proxy validado), NO se encadena una segunda
                # vez -- se cae al comportamiento antiguo (omitir del todo,
                # 0 EUR + aviso "no incluye"). Maximo UN dia de margen con el
                # ultimo precio conocido; si el problema sigue al dia
                # siguiente, mejor un hueco visible que un numero viejo
                # repetido sin que nadie se entere.
                anterior_bruto = None
                if OUT_PATH.exists():
                    try:
                        anterior_bruto = json.loads(OUT_PATH.read_text()).get("market", {}).get(nombre)
                    except Exception:
                        anterior_bruto = None
                ya_sin_validar = bool(anterior_bruto and anterior_bruto.get("ancla_rechazada"))

                precio_commiteado, fecha_commiteada = ultimo_conocido_en_disco(nombre)
                if precio_commiteado is not None and fecha_commiteada is not None and not ya_sin_validar:
                    fecha_commiteada_str = fecha_commiteada.strftime("%Y-%m-%d") if hasattr(fecha_commiteada, "strftime") else str(fecha_commiteada)
                    resultado[nombre] = {
                        "price": precio_commiteado,
                        "currency": "EUR",
                        # chg a None (no 0.0 -- compara con N2247, que SI usa
                        # 0.0 a proposito porque nunca tiene chg medible, ver
                        # nota "AÑADIDO 2026-12-10"): aqui SI es medible la
                        # mayoria de dias, hoy no se puede confiar en el, asi
                        # que calcular_bloque() debe marcar "incompleto" para
                        # el % (no fingir un 0% de movimiento).
                        "chg": {k: None for k in ("1D", "5D", "1M", "3M", "6M", "YTD", "1Y")},
                        "high52": (anterior_bruto or {}).get("high52"),
                        "fecha": fecha_commiteada_str,
                        "ancla_rechazada": True,
                        "ancla_rechazada_detalle": detalle,
                    }
                    anclas_rechazadas.append(nombre)
                    print(f"  {nombre}: ANCLA SOSPECHOSA -- {detalle} -- usando ultimo precio "
                          f"commiteado ({precio_commiteado:,.2f} EUR, {fecha_commiteada_str}), marcado sin validar")
                    continue

                fallos.append(nombre)
                motivo = "ya se uso el fallback sin validar ayer, no se encadena otra vez" if ya_sin_validar else "no hay precio commiteado previo utilizable"
                print(f"  {nombre}: ANCLA SOSPECHOSA, se omite -- {detalle} ({motivo})")
                continue

        retorno = proxy_hoy / proxy_en_base - 1
        price_eur = precio_base * (1 + retorno)

        # Serie propia del ticker (cierres reales conocidos) + el punto
        # de hoy estimado por el retorno del proxy -- asi chg%/high52
        # salen en la escala REAL de este ticker, nunca en la del proxy.
        fila_hoy = pd.DataFrame({"date": [hasta], "close": [price_eur]})
        base_df = df if (df is not None and len(df)) else pd.DataFrame({"date": [fecha_base], "close": [precio_base]})
        df_extendido = pd.concat([base_df[base_df["date"] < hasta], fila_hoy], ignore_index=True)

        chg = chg_periodos(df_extendido, price_eur, hasta, year_start)

        resultado[nombre] = {
            "price": price_eur,
            "currency": "EUR",
            "chg": chg,
            "high52": high_52w(df_extendido),
            "fecha": hasta_str,
            "proxy": True,
            "proxy_de": proxy_t,
            "proxy_precio_base": precio_base,
            "proxy_fecha_base": fecha_base.strftime("%Y-%m-%d") if hasattr(fecha_base, "strftime") else str(fecha_base),
            "proxy_retorno_aplicado_pct": round(retorno * 100, 2),
        }
        proxies_usados.append(nombre)
        print(f"  {nombre}: usando proxy {proxy_t} (retorno {retorno * 100:.2f}% desde "
              f"{fecha_base} sobre precio base {precio_base:,.2f}) -> {price_eur:,.2f} EUR  1D={chg['1D']}%")

    # --- Planes de pensiones (DGSFP, via quefondos.com) -- ver nota
    # "AÑADIDO 2026-12-10" en la cabecera del fichero. No son tickers de
    # mercado: no tienen historico, high52 ni variacion real por periodo
    # -- chg se fuerza a 0.0 en 1D/5D para no romper el calculo ponderado
    # de compute_patrimonio.py (ver esa nota, es importante, no poner {}).
    for codigo in PENSIONES_DGSFP:
        # FIX 2026-12-23: defensa extra, redundante con el try/except ya
        # anadido dentro de fetch_vl() -- si por lo que sea esa funcion
        # vuelve a lanzar una excepcion no prevista (aqui o en una version
        # futura), que NO tumbe el resto del Action (precios, email,
        # commit). Un fallo en esta subcartera siempre debe degradar a
        # "omitir Pensiones hoy", nunca a "todo el pipeline diario falla".
        try:
            r = fetch_vl(codigo)
        except Exception as e:
            fallos.append(codigo)
            print(f"  {codigo}: FALLO INESPERADO (excepcion no capturada en fetch_vl) -> {type(e).__name__}: {e}")
            continue
        if r.ok:
            # FIX 2026-12-23: detecta un VL repetido identico (mismo precio
            # Y misma fecha que el dia anterior) y lo marca explicitamente
            # en vez de dejarlo pasar en silencio -- ver incidente N2247
            # (4 dias clavado) y ultimo_valor_pension_en_disco() mas arriba.
            # No es un fallo (puede ser una repeticion real/legitima de la
            # fuente), pero conviene que se note desde el primer dia.
            precio_anterior, fecha_anterior = ultimo_valor_pension_en_disco(codigo)
            sin_cambios = (precio_anterior is not None and fecha_anterior is not None
                           and precio_anterior == r.vl and fecha_anterior == r.fecha)
            resultado[codigo] = {
                "price": r.vl,
                "currency": "EUR",
                "chg": {"1D": 0.0, "5D": 0.0},
                "fecha": r.fecha,  # formato dd/mm/aaaa (quefondos.com), no aaaa-mm-dd como el resto -- solo se usa para mostrar, no se compara/parsea en ningun otro sitio del pipeline
                "aviso_sin_cambios": sin_cambios,
            }
            if sin_cambios:
                print(f"  {codigo}: ok, PERO sin cambios respecto a ayer  {r.vl:,.6f} EUR  (VL a {r.fecha}, quefondos.com) -- revisar si es repeticion real o cache")
            else:
                print(f"  {codigo}: ok  {r.vl:,.6f} EUR  (VL a {r.fecha}, quefondos.com)")
        else:
            fallos.append(codigo)
            print(f"  {codigo}: FALLO -> {r.error}")

    if fecha_cierre_us is None:
        # Ningun ticker US respondio bien (dia muy malo) -- como ultimo recurso,
        # usa la fecha de cualquier ticker que si haya salido (p.ej. uno EU),
        # para no dejar fecha_cierre en null si hay datos utilizables.
        fecha_cierre_us = next((v["fecha"] for v in resultado.values() if v.get("fecha")), None)

    salida = {
        "generado_en_utc": pd.Timestamp.utcnow().isoformat(),
        "fecha_cierre": fecha_cierre_us,
        "eur_usd": eur_usd,
        "tickers_fallidos": fallos,
        "proxies_usados": proxies_usados,
        "anclas_rechazadas": anclas_rechazadas,
        "market": resultado,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(salida, indent=2, ensure_ascii=False))
    print(f"\nEscrito {OUT_PATH}")
    if proxies_usados:
        print(f"AVISO: se uso precio proxy para {proxies_usados} -- revisar en el correo de hoy")
    if anclas_rechazadas:
        print(f"AVISO: {anclas_rechazadas} usando el ultimo precio commiteado sin validar (ancla rechazada) -- revisar en el correo de hoy")
