"""El «Resumen briefing»: la ficha de la operación de un día para el grupo del staff.

POR QUÉ EXISTE. El lodge la escribe a mano cada noche y la manda por WhatsApp:

    RESUMEN DE LA OPERACION DE MAÑANA
    DESAYUNOS BUFFET 49 PAX
    TOUR  4 PAX PAJAREO · 6 PAX AL P.N · ... · 2 PAX TREE NET 4:00 PM
    INGRESOS  8 PAX DRAKE (vuelo, pax y hora) · SIERPE INGRESO 2 PAX
    SUNSET ACTIVITY ...
    ALMUERZOS 14 PAX TORTUGA · 10 PAX BAR EL BOSQUE · 17 PAX TK

La pidió (2026-12-28) como previsualización en Resumen de operación, «similar a la
tabla de alergias del restaurante, que sea como una ficha». Así que es la misma clase de
documento que hoja_alergias: un PDF angosto que se mira como imagen en el teléfono y se
reenvía tal cual.

DE DÓNDE SALE CADA NÚMERO. De las mismas funciones que la pantalla de Resumen y la de
Restaurantes —`_datos_del_resumen` en main y `restaurantes.distribuir`—, no de consultas
propias: si la ficha contara por su lado, el papel que circula diría un número y la
pantalla otro.

LO QUE NO SE CALCULA, SE ESCRIBE. Dos cosas las decide una persona y se guardan por día
en `briefing_dia`:
  · Si el desayuno es BUFFET o CARTA. Depende de la ocupación y de lo que decida cocina;
    el sistema no lo puede saber.
  · La nota de la tarde. En el ejemplo dice «SUNSET ACTIVITY», pero el lodge avisó que
    cambia: «no siempre es sunset activity». Va EN BLANCO para escribirla. Lo que el
    sistema sabe de la Sunset Activity se ofrece como pista en la pantalla, nunca se
    imprime solo.
"""
import datetime
import io
import re

import reloj

MODOS_DESAYUNO = ("BUFFET", "CARTA")
MODO_POR_DEFECTO = "BUFFET"
LIMITE_NOTA = 600

AZUL_CABECERA = "16305A"
TEXTO = "1A1A1A"
GRIS = "8A8A8A"
LINEA = "D8D8D8"
# Un color por bloque, para encontrar el suyo de un vistazo en el teléfono.
COLOR_BLOQUE = {
    "desayuno": "C8921A",
    "tours": "2E7D4F",
    "ingresos": "3B6FB6",
    "nota": "7A6A9A",
    "almuerzos": "1F8A7A",
}


# ---------------------------------------------------------------------------
# Lo que escribe una persona: el modo del desayuno y la nota
# ---------------------------------------------------------------------------

def leer(conn, fecha):
    fila = conn.execute("SELECT * FROM briefing_dia WHERE fecha = ?", (fecha,)).fetchone()
    if not fila:
        return {"desayuno": MODO_POR_DEFECTO, "desayuno_elegido": False, "nota": "",
                "actualizado_por": None, "actualizado_en": None}
    return {"desayuno": fila["desayuno"] or MODO_POR_DEFECTO,
            "desayuno_elegido": bool(fila["desayuno"]),
            "nota": fila["nota"] or "",
            "actualizado_por": fila["actualizado_por"],
            "actualizado_en": fila["actualizado_en"]}


class BriefingInvalido(ValueError):
    pass


def guardar(conn, fecha, desayuno=None, nota=None, usuario=None):
    """Guarda lo que se cambió y deja lo demás como estaba.

    `None` quiere decir «no lo toques»: cambiar el desayuno no puede borrar la nota que
    otra persona escribió, ni al revés."""
    try:
        datetime.date.fromisoformat(str(fecha))
    except ValueError:
        raise BriefingInvalido("La fecha no se entiende.")
    if desayuno is not None:
        desayuno = str(desayuno).strip().upper()
        if desayuno not in MODOS_DESAYUNO:
            raise BriefingInvalido("El desayuno es BUFFET o CARTA.")
    if nota is not None:
        nota = str(nota).replace("\r\n", "\n").strip()
        if len(nota) > LIMITE_NOTA:
            raise BriefingInvalido(f"La nota pasa de {LIMITE_NOTA} caracteres.")
    actual = conn.execute("SELECT desayuno, nota FROM briefing_dia WHERE fecha = ?",
                          (fecha,)).fetchone()
    nuevo_desayuno = desayuno if desayuno is not None else (actual["desayuno"] if actual else None)
    nueva_nota = nota if nota is not None else (actual["nota"] if actual else "")
    conn.execute(
        """INSERT INTO briefing_dia (fecha, desayuno, nota, actualizado_por, actualizado_en)
           VALUES (?,?,?,?,?)
           ON CONFLICT(fecha) DO UPDATE SET desayuno = excluded.desayuno,
               nota = excluded.nota, actualizado_por = excluded.actualizado_por,
               actualizado_en = excluded.actualizado_en""",
        (fecha, nuevo_desayuno, nueva_nota, usuario,
         reloj.ahora().isoformat(timespec="seconds")))
    conn.commit()
    return leer(conn, fecha)


# ---------------------------------------------------------------------------
# Los datos de la ficha
# ---------------------------------------------------------------------------

_HORA = re.compile(r"(\d{1,2})[:.](\d{2})\s*([ap])?\.?\s*m?\.?", re.I)


def hora_12(texto):
    """'06:00' -> '6:00 AM', '14:30' -> '2:30 PM', '12:50 p.m.' -> '12:50 PM'.

    Es la forma en que el lodge escribe las horas en su resumen. Lo que no se entiende
    se deja tal cual: mejor una hora rara que una hora inventada."""
    t = str(texto or "").strip()
    if not t:
        return ""
    m = _HORA.search(t)
    if not m:
        return t
    h, mi, ap = int(m.group(1)), m.group(2), (m.group(3) or "").lower()
    if ap:
        sufijo = "AM" if ap == "a" else "PM"
        h = h % 12 or 12
    else:
        if h > 23:
            return t
        sufijo = "AM" if h < 12 else "PM"
        h = h % 12 or 12
    return f"{h}:{mi} {sufijo}"


def _minutos(texto):
    """Para ordenar por hora: los minutos desde medianoche, o al final si no hay hora."""
    h = hora_12(texto)
    m = re.match(r"(\d{1,2}):(\d{2}) (AM|PM)$", h)
    if not m:
        return 24 * 60
    hh = int(m.group(1)) % 12 + (12 if m.group(3) == "PM" else 0)
    return hh * 60 + int(m.group(2))


def _tours(conn, resumen):
    """Pax por tour y por hora: «4 PAX PAJAREO 6:00 AM».

    Una salida de la tarde y otra de la mañana del mismo tour son dos renglones —son dos
    grupos distintos en dos momentos del día—; dos guías del mismo tour a la misma hora
    son UNO, porque al staff lo que le importa es cuánta gente va."""
    nombres = {r["codigo"]: r["nombre"] for r in conn.execute(
        "SELECT codigo, nombre FROM tour_catalogo")}
    juntos = {}
    for t in resumen.get("tours") or []:
        codigo = t.get("tour_codigo") or ""
        hora = hora_12(t.get("horario_inicio"))
        k = juntos.setdefault((codigo, hora), {
            "nombre": (nombres.get(codigo) or codigo).upper(),
            "hora": hora, "pax": 0})
        k["pax"] += t.get("pax_total") or 0
    return sorted(juntos.values(), key=lambda x: (_minutos(x["hora"]), x["nombre"]))


def _ingresos(resumen):
    """Quién entra y por dónde: el total de cada punto y, por Drake, vuelo por vuelo.

    Solo ENTRADAS: es lo que lleva el resumen del lodge. Las salidas ya salen en la hoja
    de operación y aquí harían el doble de largo una ficha que se lee en el teléfono.

    Por Sierpe no hay vuelo —el bote sale siempre a la misma hora—, así que va el total
    solo. En un punto donde algunos traen vuelo y otros no, los que no lo traen van en
    su propio renglón «sin vuelo»: sin él, los renglones no sumarían el total."""
    salida = []
    for p in resumen.get("puntos") or []:
        entradas = [x for x in (p.get("detalle") or []) if x.get("tipo") == "Entrada"]
        if not entradas:
            continue
        con_vuelo = any(x.get("vuelo") for x in entradas)
        filas = []
        if con_vuelo:
            juntos = {}
            for x in entradas:
                vuelo = (x.get("vuelo") or "").strip().upper() or "SIN VUELO"
                hora = hora_12(x.get("hora")) if x.get("vuelo") else ""
                k = juntos.setdefault((vuelo, hora), {"vuelo": vuelo, "hora": hora, "pax": 0})
                k["pax"] += x.get("pax") or 0
            filas = sorted(juntos.values(),
                           key=lambda f: (f["vuelo"] == "SIN VUELO", _minutos(f["hora"]),
                                          f["vuelo"]))
        punto = str(p.get("punto") or "").strip()
        salida.append({
            "punto": "SIN PUNTO DEFINIDO" if punto in ("", "Sin definir") else punto.upper(),
            "pax": sum(x.get("pax") or 0 for x in entradas),
            "filas": filas,
        })
    # Drake primero —es el que trae vuelos y el que más se coordina—, después el resto, y
    # lo que no tiene punto al final, que es lo que hay que corregir.
    orden = {"DRAKE": 0, "SIERPE": 1, "SIN PUNTO DEFINIDO": 9}
    return sorted(salida, key=lambda x: (orden.get(x["punto"], 5), x["punto"]))


def _almuerzos(conn, fecha):
    """Pax de almuerzo por restaurante, con Tortuga. Del MISMO reparto que Restaurantes."""
    import restaurantes as rest
    try:
        a = rest.distribuir(conn, datetime.date.fromisoformat(fecha))["almuerzo"]
    except Exception:
        return []
    filas = [("TORTUGA", a.get("pax_tortuga") or 0),
             ("BAR EL BOSQUE", a.get("pax_bosque") or 0),
             ("TK", a.get("pax_tk") or 0)]
    return [{"lugar": l, "pax": p} for l, p in filas if p]


def _pista_sunset(conn, fecha):
    """Lo que el sistema sabe de la Sunset Activity, para ofrecerlo en la pantalla.

    NO se imprime: la nota la escribe una persona porque no siempre es eso."""
    import restaurantes as rest
    try:
        filas = rest.info_sunset(conn, fecha)
    except Exception:
        return ""
    if not filas:
        return ""
    habs = ", ".join(str(f.get("room_no") or "—") for f in filas)
    pax = sum(f.get("pax") or 0 for f in filas)
    return f"SUNSET ACTIVITY · Hab. {habs} · {pax} PAX"


def definicion(conn, fecha, resumen):
    """Todo lo que lleva la ficha de ese día.

    `resumen` es el de `_datos_del_resumen(fecha)`: se recibe en vez de calcularlo aquí
    para que la ficha y la pantalla de Resumen salgan, por construcción, del mismo
    cálculo."""
    escrito = leer(conn, fecha)
    return {
        "fecha": fecha,
        "desayuno": {"modo": escrito["desayuno"], "elegido": escrito["desayuno_elegido"],
                     "pax": resumen.get("pax_desayunos") or 0},
        "tours": _tours(conn, resumen),
        "ingresos": _ingresos(resumen),
        "nota": escrito["nota"],
        "pista_nota": _pista_sunset(conn, fecha),
        "almuerzos": _almuerzos(conn, fecha),
        "actualizado_por": escrito["actualizado_por"],
        "actualizado_en": escrito["actualizado_en"],
        "modos_desayuno": list(MODOS_DESAYUNO),
        "limite_nota": LIMITE_NOTA,
    }


def _dmy(iso):
    try:
        d = datetime.date.fromisoformat(str(iso))
    except ValueError:
        return str(iso)
    return f"{d.day:02d}-{d.month:02d}-{d.year}"


# ---------------------------------------------------------------------------
# La ficha: vertical y angosta, como la de alergias
# ---------------------------------------------------------------------------
ANCHO_MM = 120
MARGEN_MM = 6
RESOLUCION = 200


def pdf(d):
    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (Paragraph, SimpleDocTemplate, Spacer, Table,
                                    TableStyle)
    from xml.sax.saxutils import escape

    ancho = ANCHO_MM * mm
    util = ancho - 2 * MARGEN_MM * mm
    tinta = colors.HexColor("#" + TEXTO)
    gris = colors.HexColor("#" + LINEA)

    cab = ParagraphStyle("c", fontName="Helvetica-Bold", fontSize=8.6, leading=10.5,
                         textColor=colors.white)
    titulo = ParagraphStyle("t", fontName="Helvetica-Bold", fontSize=13, leading=15.5,
                            textColor=tinta)
    barra = ParagraphStyle("b", fontName="Helvetica-Bold", fontSize=9.5, leading=12,
                           textColor=colors.white)
    pax = ParagraphStyle("p", fontName="Helvetica-Bold", fontSize=9.5, leading=12,
                         textColor=tinta)
    texto = ParagraphStyle("x", fontName="Helvetica", fontSize=9.5, leading=12,
                           textColor=tinta)
    hora = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=8.6, leading=11,
                          textColor=colors.HexColor("#" + GRIS), alignment=2)
    sub = ParagraphStyle("s", fontName="Helvetica-Bold", fontSize=9, leading=11.5,
                         textColor=tinta)
    nota = ParagraphStyle("n", fontName="Helvetica", fontSize=9.5, leading=13,
                          textColor=tinta)
    vacio = ParagraphStyle("v", fontName="Helvetica-Oblique", fontSize=8.6, leading=11,
                           textColor=colors.HexColor("#" + GRIS))

    e = []
    cabecera = Table(
        [[Paragraph(f"Día: {escape(_dmy(d['fecha']))}", cab),
          Paragraph(f"Desayunos {d['desayuno']['pax']} pax · "
                    f"Almuerzos {sum(a['pax'] for a in d['almuerzos'])} pax", cab)]],
        colWidths=[util * 0.36, util * 0.64])
    cabecera.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + AZUL_CABECERA)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
        ("LEFTPADDING", (0, 0), (-1, -1), 8), ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    e += [cabecera, Spacer(1, 10), Paragraph("Resumen briefing", titulo), Spacer(1, 6)]

    def bloque(nombre, color):
        t = Table([[Paragraph(escape(nombre), barra)]], colWidths=[util])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#" + color)),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ]))
        return t

    def renglones(filas):
        """[pax, qué, hora] por renglón, con la línea fina entre uno y otro."""
        t = Table([[Paragraph(f"{p} PAX", pax), Paragraph(escape(q), texto),
                    Paragraph(escape(h or ""), hora)] for p, q, h in filas] or [["", "", ""]],
                  colWidths=[util * 0.22, util * 0.52, util * 0.26])
        t.setStyle(TableStyle([
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("LINEBELOW", (0, 0), (-1, -2), 0.5, gris),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (0, -1), 9), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ]))
        return t

    def sin_nada(t):
        return Paragraph(escape(t), vacio)

    # ---- Desayunos ----
    e += [bloque(f"DESAYUNOS · {d['desayuno']['modo']}", COLOR_BLOQUE["desayuno"]),
          renglones([(d["desayuno"]["pax"],
                      "DESAYUNO A LA CARTA" if d["desayuno"]["modo"] == "CARTA"
                      else "DESAYUNO BUFFET", "")]), Spacer(1, 9)]

    # ---- Tours ----
    e.append(bloque("TOURS", COLOR_BLOQUE["tours"]))
    e += [renglones([(t["pax"], t["nombre"], t["hora"]) for t in d["tours"]])
          if d["tours"] else sin_nada("Sin tours este día."), Spacer(1, 9)]

    # ---- Ingresos ----
    e.append(bloque("INGRESOS", COLOR_BLOQUE["ingresos"]))
    if not d["ingresos"]:
        e.append(sin_nada("Nadie ingresa este día."))
    for i, p in enumerate(d["ingresos"]):
        cab_p = Table([[Paragraph(f"{escape(p['punto'])} · {p['pax']} PAX", sub)]],
                      colWidths=[util])
        cab_p.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#EEF3FA")),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ]))
        e.append(cab_p)
        if p["filas"]:
            e.append(renglones([(f["pax"], f["vuelo"], f["hora"]) for f in p["filas"]]))
    e.append(Spacer(1, 9))

    # ---- La nota de la tarde: la escribe una persona ----
    e.append(bloque("NOTA / ACTIVIDAD", COLOR_BLOQUE["nota"]))
    if d["nota"].strip():
        lineas = [escape(x) for x in d["nota"].split("\n")]
        lineas[0] = f"<b>{lineas[0]}</b>"
        caja = Table([[Paragraph("<br/>".join(lineas), nota)]], colWidths=[util])
        caja.setStyle(TableStyle([
            ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ]))
    else:
        # EN BLANCO A PROPÓSITO, y con renglones: si se imprime sin escribirla, queda el
        # espacio para escribirla a mano.
        caja = Table([[""], [""], [""]], colWidths=[util], rowHeights=[16, 16, 16])
        caja.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, gris)]))
    e += [caja, Spacer(1, 9)]

    # ---- Almuerzos ----
    e.append(bloque("ALMUERZOS", COLOR_BLOQUE["almuerzos"]))
    e.append(renglones([(a["pax"], a["lugar"], "") for a in d["almuerzos"]])
             if d["almuerzos"] else sin_nada("Sin almuerzos repartidos este día."))

    alto = sum(p.wrap(util, 0x7FFFFFFF)[1] for p in e) + 12 + 2 * MARGEN_MM * mm
    buf = io.BytesIO()
    SimpleDocTemplate(
        buf, pagesize=(ancho, alto),
        topMargin=MARGEN_MM * mm, bottomMargin=MARGEN_MM * mm,
        leftMargin=MARGEN_MM * mm, rightMargin=MARGEN_MM * mm,
        title=f"Resumen briefing {_dmy(d['fecha'])}").build(e)
    buf.seek(0)
    return buf


def imagen(d, resolucion=RESOLUCION):
    """La MISMA ficha en PNG: el PDF rasterizado, como la de alergias. Ver
    hoja_alergias.imagen para el porqué."""
    import exports
    return exports.pagina_en_imagen(pdf(d), resolucion=resolucion)[0]
