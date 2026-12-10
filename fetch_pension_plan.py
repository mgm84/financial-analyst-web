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
    con el resto de ficheros."""
    url = QUEFONDOS_URL.format(codigo=codigo_dgsfp)

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        html = resp.read().decode("utf-8", errors="replace")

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