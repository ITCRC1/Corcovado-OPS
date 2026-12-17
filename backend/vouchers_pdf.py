"""El PDF de un voucher de servicio externo: lo que se le manda al proveedor.

QUIÉN LO LEE, Y POR ESO ESTÁ ASÍ. Dos personas distintas:

  · el PROVEEDOR, que recibe el PDF por correo o por WhatsApp y tiene que reconocer de
    qué viaje le están hablando. Por eso el servicio —qué, cuándo, cuántos— va arriba y
    en grande, antes que cualquier otra cosa;
  · CONTABILIDAD, que semanas después pone este papel al lado de una factura. Por eso el
    consecutivo es lo más visible de la hoja y el monto va recuadrado: son los dos datos
    que se comparan, y buscarlos dentro de un párrafo es lo que hace que no se compare.

SE GENERA, NO SE GUARDA. Se arma desde la fila cada vez que alguien lo baja, igual que
una orden de compra o una boleta de combustible. Guardar el archivo sería guardar dos
veces lo mismo, y el día que se corrigiera el precio el PDF guardado seguiría diciendo el
de antes — que es exactamente el papel que no se quiere tener dando vueltas.
"""
import io

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas as canvas_mod

NEGRO = colors.Color(0.1, 0.1, 0.1)
VERDE = colors.Color(0.17, 0.29, 0.24)        # el del lodge
GRIS = colors.Color(0.45, 0.45, 0.42)
SUAVE = colors.Color(0.94, 0.93, 0.89)

ANCHO, ALTO = letter
MARGEN = 20 * mm

def _plata(centavos):
    """El monto SIN símbolo de moneda, porque el rótulo de arriba ya dice cuál es.

    Y porque el del colón no se puede imprimir aquí: «₡» (U+20A1) no existe en la
    codificación de Helvetica y reportlab lo dibuja como un cuadrado negro. Un monto que
    empieza con un cuadrado en el papel que va a contabilidad se lee como un PDF roto, y
    lo peor es que se ve igual de roto cuando la cifra está bien. Se descubrió mirando el
    PDF generado, no en una prueba: ninguna comprobación de texto nota un glifo que falta.
    """
    if centavos is None:
        return "—"
    return f"{centavos / 100:,.2f}"


def _fecha(iso):
    """'2026-12-17' -> '17/12/2026', como se lee aquí."""
    try:
        a, m, d = str(iso)[:10].split("-")
        return f"{d}/{m}/{a}"
    except (ValueError, AttributeError):
        return str(iso or "—")


def _parrafo(c, texto, x, y, ancho, alto_linea=12, fuente="Helvetica", tam=9.5):
    """Escribe un texto partiéndolo por palabras. Devuelve la y en la que quedó.

    Hace falta porque la descripción y las notas las escribe una persona y pueden ser
    largas: un drawString suelto se sale de la hoja por la derecha sin avisar, y lo que
    se pierde es justo el final de la frase.
    """
    c.setFont(fuente, tam)
    linea = ""
    for palabra in str(texto or "").split():
        prueba = f"{linea} {palabra}".strip()
        if c.stringWidth(prueba, fuente, tam) > ancho and linea:
            c.drawString(x, y, linea)
            y -= alto_linea
            linea = palabra
        else:
            linea = prueba
    if linea:
        c.drawString(x, y, linea)
        y -= alto_linea
    return y


def generar(v, config=None):
    """Devuelve el PDF de un voucher, ya armado por vouchers.voucher()."""
    cfg = config or {}
    buf = io.BytesIO()
    c = canvas_mod.Canvas(buf, pagesize=letter)
    izq, der = MARGEN, ANCHO - MARGEN
    ancho = der - izq

    # --- Quién lo manda, y el número ---
    y = ALTO - MARGEN
    c.setFillColor(NEGRO)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(izq, y, cfg.get("razon_social") or "Corcovado Wilderness Lodge")
    y -= 17
    c.setFont("Helvetica-Bold", 12)
    c.setFillColor(VERDE)
    c.drawString(izq, y, "VOUCHER DE SERVICIO EXTERNO")

    # EL CONSECUTIVO, arriba a la derecha y en grande: es por lo que contabilidad busca
    # este papel cuando le llega la factura.
    c.setFont("Helvetica-Bold", 20)
    c.drawRightString(der, y + 10, f"N° {v['numero']}")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(GRIS)
    c.drawRightString(der, y - 4, f"Solicitado el {_fecha(v.get('fecha'))}")
    y -= 24

    c.setStrokeColor(VERDE)
    c.setLineWidth(1.4)
    c.line(izq, y, der, y)
    y -= 22

    # --- EL SERVICIO: lo primero, porque es lo que el proveedor reconoce ---
    c.setFillColor(SUAVE)
    c.rect(izq, y - 48, ancho, 56, stroke=0, fill=1)
    c.setFillColor(GRIS)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(izq + 8, y, "SERVICIO")
    c.setFillColor(NEGRO)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(izq + 8, y - 15, (v.get("recurso_nombre") or v.get("recurso") or "").upper())
    c.setFont("Helvetica", 10)
    c.drawString(izq + 8, y - 30, v.get("detalle") or "—")
    c.setFont("Helvetica-Bold", 9)
    c.drawString(izq + 8, y - 43, f"Fecha del servicio: {_fecha(v.get('fecha_uso'))}"
                 + (f"   ·   {v['pax']} pax" if v.get("pax") else ""))
    y -= 70

    # --- El proveedor y el monto, uno al lado del otro ---
    mitad = izq + ancho * 0.58
    c.setFillColor(GRIS)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(izq, y, "PROVEEDOR")
    c.setFillColor(NEGRO)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(izq, y - 16, v.get("proveedor") or "—")

    # EL MONTO RECUADRADO. El otro dato que se compara contra la factura; dentro de un
    # párrafo no se encuentra de un vistazo y entonces no se compara.
    c.setStrokeColor(VERDE)
    c.setLineWidth(1)
    c.rect(mitad, y - 22, der - mitad, 30)
    c.setFillColor(GRIS)
    c.setFont("Helvetica-Bold", 7.5)
    c.drawString(mitad + 8, y - 2, f"MONTO ACORDADO ({v.get('moneda') or 'CRC'})")
    c.setFillColor(NEGRO)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(mitad + 8, y - 18, _plata(v.get("precio_centavos")))
    if v.get("precio_centavos") is None:
        # SE DICE QUE FALTA, no se deja en blanco. Un recuadro vacío se lee como un
        # error de impresión; «pendiente de acordar» se lee como lo que es.
        c.setFillColor(GRIS)
        c.setFont("Helvetica-Oblique", 8)
        c.drawRightString(der - 8, y - 18, "pendiente de acordar")
    y -= 40

    # --- Lo que se escribió a mano ---
    for rotulo, valor in (("MOTIVO DE LA SOLICITUD", v.get("motivo")),
                          ("DESCRIPCIÓN DE LA ACTIVIDAD", v.get("descripcion")),
                          ("NOTAS ESPECIALES", v.get("notas"))):
        if not valor:
            continue
        c.setFillColor(GRIS)
        c.setFont("Helvetica-Bold", 7.5)
        c.drawString(izq, y, rotulo)
        y -= 12
        c.setFillColor(NEGRO)
        y = _parrafo(c, valor, izq, y, ancho)
        y -= 8
        if y < MARGEN + 90:                 # no se escribe encima de la firma
            break

    # --- La firma del proveedor ---
    y = max(y, MARGEN + 56)
    c.setStrokeColor(NEGRO)
    c.setLineWidth(0.6)
    c.line(izq, MARGEN + 42, izq + ancho * 0.42, MARGEN + 42)
    c.line(der - ancho * 0.42, MARGEN + 42, der, MARGEN + 42)
    c.setFillColor(GRIS)
    c.setFont("Helvetica", 8)
    c.drawString(izq, MARGEN + 32, "Recibido conforme (proveedor)")
    c.drawRightString(der, MARGEN + 32, "Autorizado por el lodge")

    # Al pie, quién lo hizo en el sistema: es distinto de la firma, y es lo que contesta
    # «¿quién pidió esto?» cuando llega la factura y nadie se acuerda.
    c.setFont("Helvetica", 7.5)
    pie = f"Generado por {v.get('creado_por') or '—'}"
    if v.get("creado_en"):
        pie += f" · {str(v['creado_en'])[:16].replace('T', ' ')}"
    if v.get("editado_por"):
        pie += f" · corregido por {v['editado_por']}"
        if v.get("editado_en"):
            pie += f" el {str(v['editado_en'])[:16].replace('T', ' ')}"
    c.drawString(izq, MARGEN - 6, pie)

    c.showPage()
    c.save()
    buf.seek(0)
    return buf
