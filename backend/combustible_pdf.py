"""El PDF de una boleta de combustible: el mismo papel que se llenaba a mano.

SE PARECE AL PAPEL A PROPÓSITO. Quien la recibe en la bomba lleva años viendo esa hoja:
el recuadro, los renglones en el mismo orden, la fecha arriba en rojo y la firma abajo.
Una boleta que se vea distinta obliga a leerla entera para encontrar lo mismo.

SE GENERA, NO SE GUARDA. El PDF se arma desde las filas cada vez que alguien lo baja,
igual que el de una orden de compra. Guardar el archivo sería guardar dos veces lo mismo,
y el día que se corrigiera una fila el PDF guardado seguiría diciendo lo de antes.
"""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as canvas_mod

NEGRO = colors.Color(0.1, 0.1, 0.1)
ROJO = colors.Color(0.78, 0.17, 0.11)      # el de «FECHA» en el papel
GRIS = colors.Color(0.45, 0.45, 0.42)

ANCHO, ALTO = letter
MARGEN = 22 * mm


def generar(boleta, config=None):
    """Devuelve el PDF de una boleta, ya armada por combustible.boleta()."""
    cfg = config or {}
    buf = io.BytesIO()
    c = canvas_mod.Canvas(buf, pagesize=letter)

    y = ALTO - MARGEN

    # --- Encabezado: quién la manda ---
    c.setFillColor(NEGRO)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(MARGEN, y, cfg.get("razon_social") or "Corcovado Wilderness Lodge")
    y -= 20

    c.setFont("Helvetica-Bold", 13)
    c.drawString(MARGEN, y, "SOLICITUD DE PRODUCTO")
    y -= 15
    # EL SEGUNDO RENGLÓN DICE DE QUÉ ÁREA ES. Cada área numera las suyas desde uno, así
    # que en la bomba la n.º 3 de Mantenimiento y la n.º 3 de Transporte se distinguen
    # por aquí. La de Transporte sigue diciendo lo que decía su papel.
    import combustible
    area = combustible.AREAS.get(boleta.get("area") or combustible.AREA_DE_SIEMPRE,
                                 combustible.AREAS[combustible.AREA_DE_SIEMPRE])
    c.drawString(MARGEN, y, area["titulo"])

    # El número va a la derecha, a la altura del título: es por lo que se busca una
    # boleta después, y en el papel se escribía a mano cuando se escribía.
    c.setFont("Helvetica-Bold", 11)
    c.setFillColor(GRIS)
    c.drawRightString(ANCHO - MARGEN, y + 15, f"Boleta N° {boleta['numero']}")
    y -= 26

    # --- El recuadro, como en el papel ---
    izq, der = MARGEN, ANCHO - MARGEN
    # Alto: la fecha, un renglón por producto, y la firma.
    filas = len(boleta.get("lineas") or [])
    alto_fila = 22
    alto_caja = alto_fila * (filas + 2) + 6
    arriba = y
    abajo = y - alto_caja

    c.setStrokeColor(NEGRO)
    c.setLineWidth(1.1)
    c.rect(izq, abajo, der - izq, alto_caja)

    # Donde empieza la columna de los valores. Fija, para que los números queden
    # alineados entre sí como en el papel.
    col = izq + (der - izq) * 0.62
    c.setLineWidth(0.6)

    fila_y = arriba - alto_fila

    # FECHA, en rojo como en el papel.
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(ROJO)
    c.drawString(izq + 8, fila_y + 6, "FECHA")
    c.setFillColor(NEGRO)
    c.setFont("Helvetica", 11)
    c.drawString(col + 8, fila_y + 6, _fecha(boleta.get("fecha")))
    c.line(col, fila_y, der, fila_y)
    c.line(izq, fila_y, der, fila_y)
    fila_y -= alto_fila

    # Un renglón por producto pedido.
    for l in boleta.get("lineas") or []:
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(NEGRO)
        c.drawString(izq + 8, fila_y + 6, (l["producto"] or "").upper())
        c.setFont("Helvetica-Bold", 12)
        c.drawString(col + 8, fila_y + 6, _cantidad(l["cantidad"]))
        c.setLineWidth(0.6)
        c.line(izq, fila_y, der, fila_y)
        fila_y -= alto_fila

    # SOLICITADO POR: el nombre escrito, sobre la línea donde en el papel va la firma.
    c.setFont("Helvetica-Bold", 10)
    c.drawString(izq + 8, fila_y + 6, "SOLICITADO POR")
    c.setFont("Helvetica", 11)
    c.drawString(col + 8, fila_y + 6, boleta.get("solicitado_por") or "")

    # La línea de la firma, aunque el nombre vaya escrito: la boleta se imprime y se
    # firma en la bomba, y sin la línea no hay dónde.
    c.setLineWidth(0.6)
    c.line(col + 4, fila_y + 2, der - 8, fila_y + 2)

    y = abajo - 18

    if boleta.get("observaciones"):
        c.setFont("Helvetica", 9)
        c.setFillColor(GRIS)
        c.drawString(MARGEN, y, boleta["observaciones"][:120])
        y -= 14

    # Al pie, quién la generó en el sistema: es distinto de la firma, y es lo que
    # contesta «¿quién hizo esta boleta?» cuando el nombre escrito no alcanza.
    c.setFont("Helvetica", 7.5)
    c.setFillColor(GRIS)
    pie = f"Generada en el sistema por {boleta.get('creado_por') or '—'}"
    if boleta.get("creado_en"):
        pie += f" · {str(boleta['creado_en'])[:16].replace('T', ' ')}"
    c.drawString(MARGEN, MARGEN - 6, pie)

    c.showPage()
    c.save()
    buf.seek(0)
    return buf


def _fecha(iso):
    """'2026-12-03' -> '3-12-26', como se escribe en el papel."""
    try:
        a, m, d = str(iso)[:10].split("-")
        return f"{int(d)}-{int(m)}-{a[2:]}"
    except (ValueError, AttributeError):
        return str(iso or "")


def _cantidad(valor):
    """Sin decimales cuando no los tiene: en el papel se escribe «8», no «8.0»."""
    try:
        n = float(valor)
    except (TypeError, ValueError):
        return str(valor or "")
    return str(int(n)) if n == int(n) else f"{n:g}"
