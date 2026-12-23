"""
Genera la sección "Composición de la cartera" (barra apilada + pie + tabla fusionada)
para el correo diario/semanal, a partir del valor en EUR de cada instrumento, agrupado
por subcartera.

Pensado para engancharse en el Action justo despues de tener patrimonio.json (los
valores en EUR de cada posicion) y antes de insertar la seccion en daily.html/weekly.html,
en el mismo punto donde hoy se insertan los placeholders de noticia/Puerta 3.

Requiere: matplotlib, coloraide (pip install matplotlib coloraide).

Reglas de diseño que sigue (ver skill de dataviz usado para definirlas):
  - El color de cada subcartera es FIJO por identidad, nunca por rango/peso del dia
    (SUBCARTERA_COLOR mas abajo). Si anades una 5a subcartera en el futuro, dale el
    siguiente color de PALETA_SIGUIENTE en orden -- nunca reutilices ni reordenes
    los que ya existen, aunque cambie quien pesa mas.
  - Dentro de cada subcartera, los instrumentos se colorean con tonalidades (misma
    tonalidad/chroma, solo cambia la luminosidad) del color de su subcartera: mas
    oscuro = mayor peso.
  - La barra y la leyenda se ordenan de mayor a menor peso cada dia (esto SI cambia
    a diario); el pie sigue el mismo orden de bloques que la barra, para que ambos
    graficos cuenten la misma historia visual.
  - La tabla final mezcla todas las subcarteras y ordena por peso individual sobre
    el patrimonio total, con acumulado en euros y en % -- es la "foto global".

Uso tipico:

    from composicion_cartera import build_composicion_section

    patrimonio = {
        "IA": {"TSM": 7150, "EQIX": 5489, ...},
        "Equity_DEGIRO": {"EQQQ": 66572, ...},
        "Equity_GBM": {"VOO": 5518, ...},
        "Pensiones": {"N2247": 17918},
    }
    nombres_bonitos = {  # nombre a mostrar por ticker, opcional
        "TSM": "TSMC (TSM)", "N2247": "Plan Pensiones Naranja S&amp;P 500 (N2247)", ...
    }
    html = build_composicion_section(patrimonio, nombres_bonitos)
    # luego: daily_html = daily_html.replace(MARCADOR_INSERCION, html + MARCADOR_INSERCION)
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass, field

from coloraide import Color

try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
except ImportError as e:  # pragma: no cover
    raise ImportError("Falta matplotlib: pip install matplotlib") from e


FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"

# Orden y color FIJOS por subcartera. Para anadir una nueva subcartera, agregala
# al final con el siguiente color de PALETA_SIGUIENTE -- nunca reordenes ni
# recolorees las existentes.
SUBCARTERA_COLOR: dict[str, str] = {
    "IA": "#257de0",
    "Equity_DEGIRO": "#f47230",
    "Equity_GBM": "#00b894",
    "Pensiones": "#f2a600",
}
SUBCARTERA_LABEL: dict[str, str] = {
    "IA": "Capas IA",
    "Equity_DEGIRO": "Equity DEGIRO",
    "Equity_GBM": "Equity GBM",
    "Pensiones": "Plan Pensiones",
}
# Siguientes colores disponibles, en el orden que ya valido el skill de dataviz
# (paleta categorica de 8 tonos, en orden fijo). Usar en este orden si se anade
# una 5a/6a/... subcartera.
PALETA_SIGUIENTE = ["#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]


def _fmt_eur(n: float) -> str:
    """Sin decimales -- para importes por instrumento (igual que la tabla existente)."""
    return f"{round(n):,}".replace(",", ".")


def _fmt_eur2(n: float) -> str:
    """Con 2 decimales -- para las cajas KPI de cabecera (igual que ya hacia el
    correo con Patrimonio total / Capas IA / Equity)."""
    s = f"{n:,.2f}"
    entero, dec = s.split(".")
    return entero.replace(",", ".") + "," + dec


def _fmt_pct(n: float) -> str:
    return f"{n:.2f}".replace(".", ",")


def _shade_ramp(base_hex: str, n: int, l_min: float = 0.38, l_max: float = 0.80) -> list[str]:
    """n tonalidades del mismo matiz/chroma que base_hex, variando solo L (OKLCH).
    Indice 0 = mas claro, indice n-1 = mas oscuro."""
    base = Color(base_hex).convert("oklch")
    h, c = base["hue"], base["chroma"]
    if n == 1:
        return [base.convert("srgb").to_string(hex=True)]
    out = []
    for i in range(n):
        l = l_max - (l_max - l_min) * (i / (n - 1))
        out.append(Color("oklch", [l, c, h]).convert("srgb").to_string(hex=True))
    return out


@dataclass
class _Instrumento:
    ticker: str
    nombre: str
    subcartera: str
    eur: float
    color: str = ""
    pct_total: float = 0.0


@dataclass
class _ComposicionData:
    total: float
    subcarteras: list[tuple[str, float, float]]  # (clave, eur, pct) orden peso desc
    instrumentos: list[_Instrumento]  # orden peso desc global


def _compute(patrimonio: dict[str, dict[str, float]], nombres: dict[str, str] | None = None) -> _ComposicionData:
    nombres = nombres or {}
    total = sum(v for sub in patrimonio.values() for v in sub.values())
    if total <= 0:
        raise ValueError("Patrimonio total es 0 o negativo, no se puede componer el gráfico.")

    sub_totales = {sub: sum(vals.values()) for sub, vals in patrimonio.items()}
    subcarteras_desc = sorted(sub_totales.items(), key=lambda kv: -kv[1])
    subcarteras_desc = [(k, v, 100 * v / total) for k, v in subcarteras_desc]

    instrumentos: list[_Instrumento] = []
    for sub, valores in patrimonio.items():
        if sub not in SUBCARTERA_COLOR:
            raise KeyError(
                f"Subcartera '{sub}' no tiene color asignado en SUBCARTERA_COLOR. "
                f"Anadela con el siguiente color de PALETA_SIGUIENTE antes de continuar."
            )
        base_color = SUBCARTERA_COLOR[sub]
        items_desc = sorted(valores.items(), key=lambda kv: -kv[1])
        shades = _shade_ramp(base_color, len(items_desc))[::-1]  # indice 0 = mas oscuro = mayor peso
        for (ticker, eur), color in zip(items_desc, shades):
            instrumentos.append(
                _Instrumento(
                    ticker=ticker,
                    nombre=nombres.get(ticker, ticker),
                    subcartera=sub,
                    eur=eur,
                    color=color,
                    pct_total=100 * eur / total,
                )
            )

    instrumentos_global_desc = sorted(instrumentos, key=lambda i: -i.eur)
    return _ComposicionData(total=total, subcarteras=subcarteras_desc, instrumentos=instrumentos_global_desc)


# FIX 2026-12-11: los cuadraditos de color (leyenda de la barra y tabla por
# instrumento) eran <span> vacíos con background/width/height. Gmail descarta
# el background fuera de celdas <td> (misma lección que la v5->v6 de los <h2>)
# y Outlook de escritorio ignora width/height en <span>: resultado, cuadrados
# vacíos o invisibles. Ahora son el carácter ■ (U+25A0) coloreado con `color:`,
# la propiedad de estilo más fiable en clientes de correo.
def _bar_html(data: _ComposicionData) -> str:
    cells = []
    n = len(data.subcarteras)
    for i, (sub, eur, pct) in enumerate(data.subcarteras):
        color = SUBCARTERA_COLOR[sub]
        cells.append(
            f'      <td style="background:{color};background-color:{color};height:30px;'
            f'font-size:1px;line-height:1px;" width="{pct:.2f}%">&nbsp;</td>'
        )
        if i < n - 1:
            cells.append('      <td width="2" style="background:#ffffff;font-size:1px;">&nbsp;</td>')
    bar = "\n".join(cells)

    legend_cells = []
    width_pct = round(100 / n, 2)
    for sub, eur, pct in data.subcarteras:
        color = SUBCARTERA_COLOR[sub]
        label = SUBCARTERA_LABEL.get(sub, sub)
        legend_cells.append(
            f'''      <td style="width:{width_pct}%;text-align:center;font-family:{FONT};vertical-align:top;">
        <div><span style="color:{color};font-size:14px;line-height:12px;margin-right:4px;">&#9632;</span><span style="font-size:12px;color:#141413;font-weight:600;">{label}</span></div>
        <div style="font-size:13px;color:#141413;margin-top:3px;">{_fmt_eur(eur)}&nbsp;€</div>
        <div style="font-size:12px;color:#666666;">{_fmt_pct(pct)}%</div>
      </td>'''
        )
    legend = "\n".join(legend_cells)

    return f'''  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:4px;">
    <tr style="height:30px;">
{bar}
    </tr>
  </table>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin-top:10px;">
    <tr>
{legend}
    </tr>
  </table>
'''


def _pie_image_b64(data: _ComposicionData) -> str:
    # orden: bloques de subcartera en el mismo orden que la barra (peso desc),
    # y dentro de cada bloque, instrumentos de mayor a menor peso (ya vienen asi
    # porque _compute ordena cada grupo antes de generar los shades).
    orden_subcartera = [sub for sub, _, _ in data.subcarteras]
    por_subcartera: dict[str, list[_Instrumento]] = {s: [] for s in orden_subcartera}
    for inst in sorted(data.instrumentos, key=lambda i: -i.eur):
        por_subcartera[inst.subcartera].append(inst)
    # dentro de cada subcartera ya estan en orden de insercion == orden de _compute (desc),
    # pero por si acaso, forzamos orden descendente de nuevo:
    for s in por_subcartera:
        por_subcartera[s].sort(key=lambda i: -i.eur)

    sizes, colors = [], []
    for s in orden_subcartera:
        for inst in por_subcartera[s]:
            sizes.append(inst.pct_total)
            colors.append(inst.color)

    fig, ax = plt.subplots(figsize=(3.6, 3.6), dpi=300)
    ax.pie(sizes, colors=colors, startangle=90, counterclock=False,
           wedgeprops=dict(linewidth=1.5, edgecolor="white"))
    ax.set_aspect("equal")
    fig.patch.set_alpha(0)
    plt.tight_layout(pad=0.1)

    buf = io.BytesIO()
    plt.savefig(buf, format="png", transparent=True, bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _tabla_html(data: _ComposicionData) -> str:
    header = f'''    <tr><td colspan="5" style="padding:8px 6px 4px;font-size:11px;text-transform:uppercase;letter-spacing:.03em;color:#8a8677;font-family:{FONT};">Todas las posiciones, de mayor a menor peso sobre el patrimonio total</td></tr>
    <tr>
      <td style="padding:2px 6px;font-family:{FONT};font-size:10.5px;color:#a3a097;">Posición</td>
      <td style="padding:2px 6px;text-align:right;font-family:{FONT};font-size:10.5px;color:#a3a097;">Importe</td>
      <td style="padding:2px 6px;text-align:right;font-family:{FONT};font-size:10.5px;color:#a3a097;">% total</td>
      <td style="padding:2px 6px;text-align:right;font-family:{FONT};font-size:10.5px;color:#a3a097;border-left:1px solid #f0efe9;">Acum. €</td>
      <td style="padding:2px 6px;text-align:right;font-family:{FONT};font-size:10.5px;color:#a3a097;">Acum. %</td>
    </tr>
'''
    trs = []
    cum_eur, cum_pct = 0.0, 0.0
    for inst in data.instrumentos:
        cum_eur += inst.eur
        cum_pct += inst.pct_total
        trs.append(
            f'    <tr>'
            f'<td style="padding:3px 6px;font-family:{FONT};font-size:12.5px;">'
            f'<span style="color:{inst.color};font-size:13px;line-height:12px;margin-right:5px;">&#9632;</span>'
            f'{inst.nombre} <span style="color:#a3a097;font-size:10.5px;">· {SUBCARTERA_LABEL.get(inst.subcartera, inst.subcartera)}</span></td>'
            f'<td style="padding:3px 6px;text-align:right;font-family:{FONT};font-size:12.5px;color:#141413;font-variant-numeric:tabular-nums;">{_fmt_eur(inst.eur)}&nbsp;€</td>'
            f'<td style="padding:3px 6px;text-align:right;font-family:{FONT};font-size:12.5px;color:#666;font-variant-numeric:tabular-nums;">{_fmt_pct(inst.pct_total)}%</td>'
            f'<td style="padding:3px 6px;text-align:right;font-family:{FONT};font-size:11.5px;color:#a3a097;border-left:1px solid #f0efe9;font-variant-numeric:tabular-nums;">{_fmt_eur(cum_eur)}&nbsp;€</td>'
            f'<td style="padding:3px 6px;text-align:right;font-family:{FONT};font-size:11.5px;color:#a3a097;font-variant-numeric:tabular-nums;">{_fmt_pct(cum_pct)}%</td>'
            f'</tr>\n'
        )
    return f'  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin-top:10px;">\n{header}{"".join(trs)}  </table>\n'


def build_kpi_header(bloque_total: dict, bloque_ia: dict, bloque_equity: dict, pension: dict, label_periodo: str = "1D") -> str:
    """Genera las 4 cajas de cabecera del correo (Patrimonio total / Capas IA /
    Equity / Plan Pensiones), sustituyendo las 3 cajas actuales.

    bloque_total, bloque_ia, bloque_equity: dicts con la MISMA forma que ya usa
    patrimonio.json en periodos.{diario,semanal}.{Total,bloques.IA,Equity} --
    es decir: {"valor_eur": float, "rendimiento_pct": float, "incompleto": bool,
    "posiciones_excluidas": list, "tiene_proxy": bool, "posiciones_proxy": list[str],
    "tiene_ancla_rechazada": bool, "posiciones_ancla_rechazada": list[str]} -- estos
    dos ultimos, añadidos 2026-12-23: un ticker cuyo precio de hoy viene del
    ultimo commiteado sin re-validar porque refresh_market_data.py rechazo su
    ancla de proxy (ver ancla_sospechosa() ahi) -- SI cuenta en valor_eur
    (a diferencia de posiciones_excluidas), pero su % no es fiable hoy.
    Pasa literalmente esos sub-dicts del patrimonio.json del día, sin transformarlos.

    pension: {"valor_eur": float, "fecha_vl": "dd/mm/aaaa", "fuente": "quefondos.com"}
    (construir desde patrimonio["periodos"][periodo]["bloques"]["Pensiones"]["valor_eur"]
    + market_data["market"]["N2247"]["fecha"] -- ver build_emails_prod.py).

    label_periodo: "1D" para el correo diario, "5D" para el semanal -- MISMO
    parametro que ya recibe kpi_cards() en build_emails_prod.py, por la misma
    razon: esta funcion se llama desde los dos correos y el texto junto al %
    tiene que coincidir con el periodo real que se esta mostrando (bug
    corregido 2026-12-10: la version anterior escribia "% 1D" siempre, aunque
    se la llamase para el correo semanal).

    IMPORTANTE -- antes de desplegar esto, revisa que el "rendimiento_pct" de
    bloque_total ya compare el patrimonio total de HOY (con pension incluida)
    contra el patrimonio total de AYER (que debe incluir ese mismo valor de
    pension, aunque no se haya actualizado) -- si tu script compara solo
    IA+Equity de hoy contra el total de ayer sin pension, el primer día que
    actives esto el % saldría mal.

    La caja de Pensión deliberadamente NO lleva un "% {label_periodo}" coloreado:
    el VL llega con retraso de días, así que no hay un "ayer" comparable -- en
    su lugar se muestra la fecha del VL usado. Si en el futuro quieres un %
    real, hay que persistir el último VL conocido entre ejecuciones del Action
    y comparar contra ese (nunca contra "ayer" sin más)."""

    def _proxy_line(bloque: dict) -> str:
        if bloque.get("tiene_proxy"):
            tickers = ", ".join(bloque.get("posiciones_proxy", []))
            return f'<div style="font-size:11px;color:#a3720b;margin-top:4px;">⚠ incluye precio proxy: {tickers}</div>'
        return ""

    def _incompleto_line(bloque: dict) -> str:
        # FIX 2026-12-23 (segunda parte, tras el parche de _change_line):
        # esta caja existe desde el 10/12 (build_kpi_header sustituyo a la
        # vieja kpi_cards() de build_emails_prod.py), pero el aviso "datos
        # incompletos" que SI tenia kpi_cards() (ver esa funcion, hoy sin
        # usar, en build_emails_prod.py linea ~151) nunca se traslado aqui.
        # Resultado real visto en produccion el 23/12: con EQQQ y N2247
        # fuera de market_data.json ese dia (EQQQ por el chequeo de ancla
        # sospechosa, N2247 por el fallo de scraping de quefondos.com),
        # "Patrimonio total" mostro 105.812,84 € -- ~91.000 € por debajo del
        # valor real -- sin NINGUNA marca junto a la cifra grande; el unico
        # indicio era un "(—)" en vez de un porcentaje. compute_patrimonio.py
        # ya calcula "incompleto"/"posiciones_excluidas" correctamente; aqui
        # solo faltaba mostrarlo. Deliberadamente NO se intenta arrastrar el
        # precio de ayer para rellenar el hueco (ver nota del 10/12 en
        # refresh_market_data.py: "nunca se inventa un valor ni se repite el
        # de ayer") -- el objetivo es que la cifra incompleta se vea como
        # incompleta, no que se disfrace de completa.
        if bloque.get("incompleto"):
            tickers = ", ".join(bloque.get("posiciones_excluidas", []))
            return (f'<div style="font-size:11px;color:#b3261e;margin-top:4px;">'
                    f'⚠ no incluye: {tickers} (sin precio hoy)</div>')
        return ""

    def _ancla_rechazada_line(bloque: dict) -> str:
        # FIX 2026-12-23 (parte 3 -- "conectemos la pieza: usamos el precio
        # validado cuando el ancla se rechaza"): distinto de _incompleto_line
        # de arriba -- este ticker SI cuenta en el valor_eur del bloque (no
        # esta en posiciones_excluidas), pero con el ultimo precio commiteado
        # sin re-validar hoy (ver ancla_sospechosa() y el fallback en
        # refresh_market_data.py), asi que conviene decirlo por separado y no
        # dejar que se confunda con un simple "proxy" normal.
        if bloque.get("tiene_ancla_rechazada"):
            tickers = ", ".join(bloque.get("posiciones_ancla_rechazada", []))
            return (f'<div style="font-size:11px;color:#b3261e;margin-top:4px;">'
                    f'⚠ {tickers}: precio sin validar hoy, usando el último confirmado</div>')
        return ""

    def _change_line(bloque: dict) -> str:
        # FIX 2026-12-23: compute_patrimonio.py devuelve rendimiento_pct=None
        # cuando el bloque viene "incompleto" (una posicion sin precio ese
        # dia -- p.ej. el plan de pensiones cuando falla el scraping de
        # quefondos.com, ver fetch_pension_plan.py). Antes de este fix,
        # _change_line asumia ciegamente que pct siempre era un numero y
        # reventaba con "'>=' not supported between instances of 'NoneType'
        # and 'int'", tumbando la generacion de AMBOS correos (diario y
        # semanal) aunque los datos de mercado del dia fueran perfectamente
        # validos. El bloque "incompleto" ya se señala en otro sitio del
        # correo (ver nota al pie / posiciones excluidas); aqui basta con no
        # reventar y dejar constancia visible de que ese % no es fiable hoy.
        pct = bloque["rendimiento_pct"]
        if pct is None:
            return (f'<div style="font-size:12px;font-weight:600;color:#a3720b;margin-top:2px;">'
                    f'% {label_periodo} no disponible (datos incompletos)</div>')
        color = "#1a7a3c" if pct >= 0 else "#b3261e"
        signo = "+" if pct >= 0 else "−"
        return f'<div style="font-size:14px;font-weight:600;color:{color};margin-top:2px;">{signo}{_fmt_pct(abs(pct))}% {label_periodo}</div>'

    box_total = f'''      <td style="padding:14px 18px;background:#faf9f5;border:1px solid #e8e5db;border-radius:8px;font-family:{FONT};" width="25%">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#8a8677;margin-bottom:6px;">Patrimonio total</div>
          <div style="font-size:22px;font-weight:700;color:#141413;">{_fmt_eur2(bloque_total["valor_eur"])}&nbsp;€</div>
          {_change_line(bloque_total)}
          {_incompleto_line(bloque_total)}
          {_ancla_rechazada_line(bloque_total)}
          {_proxy_line(bloque_total)}
        </td>'''
    box_ia = f'''      <td style="padding:14px 18px;background:#faf9f5;border:1px solid #e8e5db;border-radius:8px;font-family:{FONT};" width="25%">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#8a8677;margin-bottom:6px;">Capas IA</div>
          <div style="font-size:22px;font-weight:700;color:#141413;">{_fmt_eur2(bloque_ia["valor_eur"])}&nbsp;€</div>
          {_change_line(bloque_ia)}
          {_incompleto_line(bloque_ia)}
          {_ancla_rechazada_line(bloque_ia)}
          {_proxy_line(bloque_ia)}
        </td>'''
    box_equity = f'''      <td style="padding:14px 18px;background:#faf9f5;border:1px solid #e8e5db;border-radius:8px;font-family:{FONT};" width="25%">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#8a8677;margin-bottom:6px;">Equity (DEGIRO+GBM)</div>
          <div style="font-size:22px;font-weight:700;color:#141413;">{_fmt_eur2(bloque_equity["valor_eur"])}&nbsp;€</div>
          {_change_line(bloque_equity)}
          {_incompleto_line(bloque_equity)}
          {_ancla_rechazada_line(bloque_equity)}
          {_proxy_line(bloque_equity)}
        </td>'''
    box_pension = f'''      <td style="padding:14px 18px;background:#fdf8ec;border:1px solid #f0e3c2;border-radius:8px;font-family:{FONT};" width="25%">
          <div style="font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#8a8677;margin-bottom:6px;">Plan Pensiones</div>
          <div style="font-size:22px;font-weight:700;color:#141413;">{_fmt_eur2(pension["valor_eur"])}&nbsp;€</div>
          <div style="font-size:11.5px;color:#a3720b;margin-top:2px;">VL a {pension["fecha_vl"]} · {pension["fuente"]}</div>
          {_incompleto_line(pension)}
        </td>'''

    return (
        f'  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:16px 0;"><tr>\n'
        f'{box_total}\n      <td width="10"></td>\n{box_ia}\n      <td width="10"></td>\n'
        f'{box_equity}\n      <td width="10"></td>\n{box_pension}\n    </tr></table>\n'
    )


def build_composicion_section(patrimonio: dict[str, dict[str, float]], nombres: dict[str, str] | None = None) -> str:
    """Devuelve el HTML completo de la sección "Composición de la cartera"
    (cabecera + barra + leyenda + pie + tabla), listo para insertar en la
    plantilla justo después del bloque de noticia."""
    data = _compute(patrimonio, nombres)
    pie_b64 = _pie_image_b64(data)

    header = f'''  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="margin:22px 0 8px;"><tr>
      <td style="background:#eef0f3;background-color:#eef0f3;padding:8px 12px;border-radius:6px;font-family:{FONT};font-size:14px;text-transform:uppercase;letter-spacing:.04em;color:#475569;">Composición de la cartera</td>
    </tr></table>
'''
    bar = _bar_html(data)
    pie_block = f'''
  <div style="text-align:center;margin-top:20px;">
    <img src="data:image/png;base64,{pie_b64}" width="220" height="220" alt="Reparto de la cartera por instrumento" style="display:inline-block;width:220px;height:220px;">
  </div>
  <div style="font-size:11px;color:#8a8677;text-align:center;margin-top:4px;font-family:{FONT};">% de cada instrumento sobre el patrimonio total</div>

'''
    tabla = _tabla_html(data)
    return header + bar + pie_block + tabla + "\n"


if __name__ == "__main__":
    # Ejemplo con los datos reales de hoy (10/12/2026), para verificar visualmente:
    # python3 composicion_cartera.py > preview.html && abrir preview.html en un navegador
    patrimonio_ejemplo = {
        "IA": {"TSM": 7150, "EQIX": 5489, "ASML": 4897, "AVGO": 4884, "PWR": 2287, "ANET": 1070, "ETN": 909},
        "Equity_DEGIRO": {"EQQQ": 66572, "VUSA": 18747, "GOOGL": 15196, "AMD": 8873, "MU": 6737, "MSFT": 6586, "NVDA": 5261},
        "Equity_GBM": {"VOO": 5518, "QQQM": 2710, "QQQ": 1795, "IVW": 115},
        "Pensiones": {"N2247": 17918},
    }
    nombres_ejemplo = {
        "TSM": "TSMC (TSM)", "EQIX": "Equinix (EQIX)", "ASML": "ASML Holding (ASML)",
        "AVGO": "Broadcom (AVGO)", "PWR": "Quanta Services (PWR)", "ANET": "Arista Networks (ANET)",
        "ETN": "Eaton (ETN)", "EQQQ": "EQQQ (Nasdaq-100 UCITS)", "VUSA": "VUSA (S&amp;P 500 UCITS)",
        "GOOGL": "Alphabet (GOOGL)", "AMD": "AMD", "MU": "Micron Technology (MU)",
        "MSFT": "Microsoft (MSFT)", "NVDA": "Nvidia (NVDA)", "VOO": "Vanguard S&amp;P 500 (VOO)",
        "QQQM": "Invesco NASDAQ 100 (QQQM)", "QQQ": "Invesco QQQ (QQQ)",
        "IVW": "iShares S&amp;P 500 Growth (IVW)", "N2247": "Plan Pensiones Naranja S&amp;P 500 (N2247)",
    }
    # Estos 3 bloques son EXACTAMENTE la forma de patrimonio.json -> periodos.diario.{Total,bloques.IA,Equity}
    bloque_total = {"valor_eur": 182713.20, "rendimiento_pct": 0.20, "tiene_proxy": True, "posiciones_proxy": ["EQQQ", "VUSA"]}
    bloque_ia = {"valor_eur": 26686.39, "rendimiento_pct": -0.46, "tiene_proxy": False, "posiciones_proxy": []}
    bloque_equity = {"valor_eur": 138109.30, "rendimiento_pct": 0.35, "tiene_proxy": True, "posiciones_proxy": ["EQQQ", "VUSA"]}
    pension = {"valor_eur": 17917.52, "fecha_vl": "07/12/2026", "fuente": "quefondos.com"}

    kpi_html = build_kpi_header(bloque_total, bloque_ia, bloque_equity, pension, label_periodo="1D")
    comp_html = build_composicion_section(patrimonio_ejemplo, nombres_ejemplo)
    print(f"<!DOCTYPE html><html><body style='max-width:640px;margin:0 auto;padding:20px;'>{kpi_html}{comp_html}</body></html>")
