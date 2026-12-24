"""
Scraper del valor liquidativo (VL) de un plan de pensiones español en quefondos.com,
identificado por su código de registro DGSFP (ej. "N2247" -- NO es un ISIN, los planes
de pensiones individuales no llevan ISIN, ver conversación/decisions-and-principles).

Diseñado para fallar en modo seguro, igual que el mecanismo de proxy de EQQQ/VUSA ya
existente en el pipeline: si el patrón de texto no aparece, o aparece más de una vez,
NO se inventa un valor -- se devuelve ok=False con un mensaje, y quien llame decide
qué hacer (normalmente: omitir esa subcartera del día y dejarlo constando en el resumen,
nunca lanzar una excepción que tumbe todo el Action).

Uso:
    from fetch_pension_plan import fetch_vl

    resultado = fetch_vl("N2247")
    if resultado.ok:
        valor_posicion = resultado.vl * participaciones
    else:
        # loggear resultado.error y seguir sin esta subcartera hoy
        ...
"""
from __future__ import annotations

import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date


QUEFONDOS_URL = "https://www.quefondos.com/es/planes/ficha.html?isin={codigo}"

# Patrón observado en la ficha de quefondos.com a 2026-12: un número con coma decimal
# seguido de € o EUR. Validado contra la página real (N2247, 2026-12-10): la página
# contiene 3 números con esa forma -- el VL real ("157,383908", 6 decimales) y otros
# dos valores ajenos al VL ("0,01", 2 decimales cada uno -- probablemente comisión o
# rentabilidad, no el VL). El VL de un plan de pensiones español se publica siempre
# con precisión de 4-6 decimales (nunca solo 2), así que se exige esa precisión para
# descartar los otros campos de la página sin tener que depender de su etiqueta HTML.
# ESTE PATRON SIGUE SIENDO FRAGIL por diseño -- no hay API/JSON en quefondos.com. Si
# deja de encontrar una coincidencia única, es la señal de que la página cambió de
# formato: revisar a mano antes de tocar la regex a ciegas.
_VL_PATTERN = re.compile(r"(\d{1,3}(?:\.\d{3})*,\d{4,6})\s*(?:€|EUR)")
_FECHA_PATTERN = re.compile(r"(\d{2}/\d{2}/\d{4})")


@dataclass
class VLResultado:
    ok: bool
    vl: float | None = None
    fecha: str | None = None  # dd/mm/aaaa tal cual aparece en la página
    error: str | None = None
    fuente_url: str | None = None


def _parse_numero_es(txt: str) -> float:
    """"157.383,908" o "157,383908" (es.) -> float. Los VL de planes de pensiones
    casi nunca llegan a miles, pero se soporta el separador de miles por si acaso."""
    txt = txt.strip()
    if "." in txt and "," in txt:
        txt = txt.replace(".", "")
    txt = txt.replace(",", ".")
    return float(txt)


def fetch_vl(codigo_dgsfp: str, timeout: int = 15) -> VLResultado:
    """Descarga la ficha de quefondos.com para `codigo_dgsfp` (ej. "N2247") y extrae
    el valor liquidativo. Nunca lanza excepción por un fallo de parseo -- solo por
    un fallo de red grave, que el Action ya trata como "no hay datos hoy" igual que
    con el resto de ficheros.

    FIX 2026-12-23 (detectado por Mariano): el VL de N2247 se quedo 4 dias
    seguidos clavado en el mismo valor y fecha (151,343439 EUR, 15/12)
    mientras que la pagina real de quefondos.com ya mostraba un VL mas
    reciente (157,872531 EUR, 17/12) -- confirmado con una consulta en
    vivo desde fuera del runner del Action. La causa mas probable es algun
    cache intermedio (CDN/WAF delante de quefondos.com) devolviendo una
    copia vieja de la pagina a la IP del runner (las IPs de datacenter de
    GitHub Actions suelen estar catalogadas como trafico "no humano", un
    objetivo tipico para este tipo de cache) -- no se ha podido confirmar
    el mecanismo exacto con certeza porque este sandbox tampoco tiene
    salida de red hacia quefondos.com, asi que esto es la hipotesis mas
    solida disponible, no un diagnostico probado. El fix: cabeceras
    explicitas de no-cache + un parametro de cache-busting en la URL, para
    reducir la probabilidad de que una cache intermedia sirva una copia
    vieja. Esto no puede GARANTIZAR datos frescos (la propia quefondos.com
    podria no haber publicado un VL nuevo ese dia), pero elimina la causa
    mas probable detectada. Ver tambien el aviso "aviso_sin_cambios" que
    refresh_market_data.py añade cuando el VL+fecha no cambian respecto al
    dia anterior, para que una repeticion real (no cache) se note enseguida
    en vez de pasar inadvertida varios dias como paso esta vez.

    FIX 2026-12-24 (detectado por Mariano: el fix de arriba tumbo la
    peticion entera los dos dias que corrio -- Action del 23/12, HTTPError
    400 sin capturar, y del 24/12, ya capturado como ok=False). Confirmado
    con pruebas manuales directas contra quefondos.com (reqbin.com, fuera
    del runner): "?isin=N2247" solo -> 200 OK con la ficha real; el mismo
    GET con "&_=<timestamp>" anadido -> 400, pagina de error propia de
    VDOS/quefondos ("sintaxis incorrecta"), NO una pagina de bloqueo de WAF
    generica. Las cabeceras Cache-Control/Pragma NO son la causa (probado
    sin ellas, con el parametro puesto, tambien da 400). Diagnostico: esta
    ruta de quefondos.com no tolera un segundo parametro de query junto a
    "isin" -- el propio "_=" rompe su router, no nos esta bloqueando por
    parecer trafico de datacenter/bot. Fix: se quita el parametro de
    cache-busting de la URL. Se dejan las cabeceras no-cache (son
    estandar, no se ha visto que den problema, y por si ayudan algo contra
    el cache intermedio que motivo el fix original). OJO: esto no
    garantiza que el problema original (VL clavado varios dias, ver fix de
    arriba) no reaparezca -- solo garantiza que la peticion vuelve a
    funcionar. Si la staleness reaparece, revisar de nuevo con las mismas
    pruebas manuales antes de tocar nada a ciegas."""
    url = QUEFONDOS_URL.format(codigo=codigo_dgsfp)

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
        },
    )
    # FIX 2026-12-23 (incidente: Action "Tramos y percentiles diario" del
    # 2026-12-23 cayo entero por un HTTPError 400 aqui, sin capturar --
    # ver tambien el comentario de la cabecera de esta funcion, que ya
    # PROMETIA que un fallo de red no tumba el Action: la promesa no se
    # cumplia en el codigo, solo en el comentario. Un error de red real
    # (400, timeout, DNS, lo que sea) ahora se convierte en VLResultado
    # ok=False en vez de propagar la excepcion -- el llamador (ver
    # refresh_market_data.py, bloque "Planes de pensiones") ya sabe tratar
    # ok=False como "omitir esta subcartera hoy", igual que con cualquier
    # otro fallo de parseo.
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError) as e:
        return VLResultado(
            ok=False,
            error=f"Fallo de red al pedir la ficha de quefondos.com ({type(e).__name__}): {e}",
            fuente_url=url,
        )

    vl_matches = _VL_PATTERN.findall(html)
    fecha_matches = _FECHA_PATTERN.findall(html)

    if len(vl_matches) != 1:
        return VLResultado(
            ok=False,
            error=(
                f"Se esperaba exactamente 1 coincidencia de VL en la página, "
                f"se encontraron {len(vl_matches)}: {vl_matches[:5]!r}. "
                f"La página probablemente cambió de formato -- revisar a mano."
            ),
            fuente_url=url,
        )

    try:
        vl = _parse_numero_es(vl_matches[0])
    except ValueError as e:
        return VLResultado(ok=False, error=f"No se pudo convertir '{vl_matches[0]}' a número: {e}", fuente_url=url)

    fecha = fecha_matches[0] if fecha_matches else None

    return VLResultado(ok=True, vl=vl, fecha=fecha, fuente_url=url)


def valor_posicion(codigo_dgsfp: str, participaciones: float) -> dict:
    """Función de conveniencia para el paso diario del Action: devuelve un dict
    listo para fusionar en el patrimonio.json / market_data.json del día, o un
    dict con ok=False para que el llamador decida omitir esta subcartera hoy
    (nunca asumir 0 ni repetir el valor de ayer silenciosamente)."""
    r = fetch_vl(codigo_dgsfp)
    if not r.ok:
        return {"ok": False, "error": r.error, "codigo": codigo_dgsfp}
    return {
        "ok": True,
        "codigo": codigo_dgsfp,
        "vl": r.vl,
        "fecha_vl": r.fecha,
        "participaciones": participaciones,
        "valor_eur": round(r.vl * participaciones, 2),
        "fuente": "quefondos.com",
        "fuente_url": r.fuente_url,
        "nota": "VL con posible retraso de varios dias respecto al resto de la cartera -- aceptado.",
    }


if __name__ == "__main__":
    import json
    import sys

    codigo = sys.argv[1] if len(sys.argv) > 1 else "N2247"
    participaciones = float(sys.argv[2]) if len(sys.argv) > 2 else 113.845929
    print(json.dumps(valor_posicion(codigo, participaciones), ensure_ascii=False, indent=2))