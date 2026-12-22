"""El filtro de habitaciones de la vista previa de la hoja de operacion.

Lo pidio el lodge: «en la previsualizacion, crear un filtro donde pueda elegir las
habitaciones que deseo ver solamente (ejemplo de la 20 a la 30, o solo la 21 y 2), y que
aplique lo ya establecido para las demas funciones de previsualizacion».

Lo que estas pruebas fijan, que es lo que falla CALLADO:

  1. LOS TOTALES SON DE LAS HABITACIONES ELEGIDAS. Recortando solo los renglones, arriba
     diria «5 entran» sobre una tabla con dos: un papel que se contradice.
  2. EL PAPEL DICE QUE ESTA RECORTADO. Se fotografia y se manda: una foto con tres
     habitaciones se leeria como «hoy solo hay tres».
  3. UN FILTRO QUE NO SE ENTIENDE SE DICE, no se ignora. Ignorarlo enseñaria la hoja
     entera creyendo que esta recortada (es la forma de esquivar el filtro).
  4. LAS NOTAS DE LOS DEMAS NO SE PIERDEN. El panel de notas esconde renglones, pero
     guardar manda todos: uno que faltara se guardaria como nota borrada.
  5. LO DEMAS DE LA VISTA PREVIA SIGUE IGUAL: dia, rango, PDF, imagen y Excel llevan el
     mismo filtro, porque salen de la misma direccion.

Los nombres son inventados ("Huesped <reserva>"), como en el resto de las suites.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun                                     # noqa: E402
from comun import cargar, reserva                # noqa: E402

HOY = datetime.date.today()
AYER = HOY - datetime.timedelta(days=1)
MANANA = HOY + datetime.timedelta(days=1)
USUARIO = {"usuario": "pruebas", "username": "pruebas", "rol": "ADMIN"}
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _texto_pdf(cuerpo):
    import io
    import pdfplumber
    with pdfplumber.open(io.BytesIO(cuerpo)) as pdf:
        return len(pdf.pages), "\n".join((p.extract_text() or "") for p in pdf.pages)


def _celdas(cuerpo):
    import io
    from openpyxl import load_workbook
    ws = load_workbook(io.BytesIO(cuerpo)).active
    return [str(c.value) for fila in ws.iter_rows() for c in fila if c.value is not None]


def _sembrar():
    """Seis habitaciones, de todo un poco, y dos tours que mezclan habitaciones.

      02  ENTRA hoy por Sierpe (2 pax)       05  ENTRA hoy por Drake (3 pax)
      21  SALE hoy por Sierpe (2 pax)        25  EN CASA (4 pax)
      28  EN CASA (2 pax)                    12  SALE hoy por Drake (1 pax)

    PNC lo hacen la 25 (4) y la 28 (2); NW lo hace solo la 05 (3), y con el filtro
    «20-30, 2» tiene que desaparecer.
    """
    lote = [
        dict(reserva(94002, "02", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                     adl=2), punto_entrada="Sierpe"),
        dict(reserva(94005, "05", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                     adl=2, chl=1), punto_entrada="Drake"),
        dict(reserva(94021, "21", ddmmyy(AYER - datetime.timedelta(days=2)), ddmmyy(HOY),
                     adl=2, estado="EN CASA"), punto_salida="Sierpe"),
        dict(reserva(94012, "12", ddmmyy(AYER - datetime.timedelta(days=2)), ddmmyy(HOY),
                     adl=1, estado="EN CASA"), punto_salida="Drake"),
        reserva(94025, "25", ddmmyy(AYER), ddmmyy(HOY + datetime.timedelta(days=2)),
                adl=4, estado="EN CASA"),
        reserva(94028, "28", ddmmyy(AYER), ddmmyy(HOY + datetime.timedelta(days=2)),
                adl=2, estado="EN CASA"),
    ]
    cargar(lote, vistas=lote)
    conn = comun.conexion()
    try:
        for conf, tour, pax in (("94025", "PNC", 4), ("94028", "PNC", 2),
                                ("94005", "NW", 3)):
            conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, "
                         "grupo_operativo) VALUES (?,?,?,?,'A')",
                         (conf, HOY.isoformat(), tour, pax))
        conn.commit()
    finally:
        conn.close()


def _hoja(habs=None):
    import filtro_habitaciones as fh
    import hoja_dia
    import main
    conn = comun.conexion()
    try:
        d = hoja_dia.definicion(conn, HOY.isoformat(), fh.recortar_resumen(
            main._datos_del_resumen(HOY.isoformat()), fh.leer(habs)))
    finally:
        conn.close()
    return d


# ---------------------------------------------------------------------------
# El texto del filtro
# ---------------------------------------------------------------------------

def el_filtro_se_escribe_como_se_diria(c):
    import filtro_habitaciones as fh

    def cuales(texto, habs=("1", "2", "02", "19", "20", "25", "30", "31", "G16", "31G")):
        f = fh.leer(texto)
        return [h for h in habs if fh.incluye(f, h)]

    c.igual(cuales("20-30"), ["20", "25", "30"], "un rango con guion")
    c.igual(cuales("20 a 30"), ["20", "25", "30"], "y dicho con palabras")
    c.igual(cuales("del 20 al 30"), ["20", "25", "30"], "«del 20 al 30»")
    c.igual(cuales("30-20"), ["20", "25", "30"], "al reves tambien es el mismo rango")
    c.igual(cuales("21, 2"), ["2", "02"], "sueltas con coma: la 2 y la 02 son la misma")
    c.igual(cuales("21 y 2"), ["2", "02"], "y con «y»")
    c.igual(cuales("hab 21 y 2"), ["2", "02"], "con la palabra habitacion delante")
    c.igual(cuales("20-30, 1"), ["1", "20", "25", "30"], "rango y sueltas juntos")
    c.igual(cuales("G16"), ["G16", "31G"],
            "el cuarto de guias, escrito como en la hoja o como lo manda Opera")
    c.igual(fh.leer(""), None, "vacio es sin filtro")
    c.igual(fh.leer("   "), None, "y solo espacios tambien")
    c.cierto(fh.incluye(None, "17"), "sin filtro entran todas")
    c.cierto(not fh.incluye(fh.leer("1-30"), ""),
             "con filtro, una reserva sin habitacion no entra: nadie la pidio")
    c.igual(fh.describir(fh.leer("21, 2, 20-30")), "20 a 30 · 2 · 21",
            "lo que se imprime en la hoja, ordenado")


def un_filtro_que_no_se_entiende_se_dice(c):
    """LA FORMA DE ESQUIVARLO. Si un texto raro se ignorara, la hoja saldria entera y
    quien la mira creeria que esta recortada."""
    import filtro_habitaciones as fh
    for malo in ("20-", "la del fondo", "20-x", "21; abc"):
        try:
            fh.leer(malo)
            c.cierto(False, f"«{malo}» deberia rechazarse")
        except fh.FiltroInvalido:
            c.cierto(True, f"«{malo}» se rechaza")


# ---------------------------------------------------------------------------
# La hoja recortada
# ---------------------------------------------------------------------------

def la_hoja_lleva_solo_las_habitaciones_elegidas(c):
    comun.base_limpia().close()
    _sembrar()

    entera = _hoja()
    c.igual(sorted(f["hab"] for f in entera["filas"]),
            ["02", "05", "12", "21", "25", "28"], "sin filtro, la hoja entera")

    d = _hoja("20-30, 2")
    c.igual(sorted(f["hab"] for f in d["filas"]), ["02", "21", "25", "28"],
            "con «20-30, 2»: la 02 y de la 20 a la 30")

    d = _hoja("21 y 2")
    c.igual(sorted(f["hab"] for f in d["filas"]), ["02", "21"], "con «21 y 2»: solo esas")


def los_totales_son_de_las_habitaciones_elegidas(c):
    """Arriba no puede decir una cosa y la tabla otra."""
    comun.base_limpia().close()
    _sembrar()
    d = _hoja("20-30, 2")

    mov = {estado: (habs, pax) for estado, habs, pax in d["movimientos"]}
    c.igual(mov["ENTRA"], (1, 2), "entra solo la 02 (2 pax): la 05 quedo fuera")
    c.igual(mov["SALE"], (1, 2), "sale solo la 21 (2 pax): la 12 quedo fuera")
    # En casa = las que entran + las alojadas, sin las que salen.
    c.igual(mov["EN CASA"], (3, 8), "en casa: la 02, la 25 y la 28")
    c.igual(d["pax_en_casa"], 8, "el IN HOUSE de la franja, igual")

    for estado, habs, pax in d["movimientos"]:
        filas = [f for f in d["filas"] if f["estado"] == estado]
        if estado != "EN CASA":
            c.igual(len(filas), habs, f"{estado}: el total cuadra con los renglones")

    tp = d["totales_punto"]
    c.igual((tp["Sierpe"]["ENTRA"], tp["Sierpe"]["SALE"]), (2, 2),
            "por Sierpe entran 2 (la 02) y salen 2 (la 21)")
    c.igual((tp["Drake"]["ENTRA"], tp["Drake"]["SALE"]), (0, 0),
            "por Drake nada: la 05 y la 12 no estan en el filtro")

    tours = {t["tour_codigo"]: t["pax_total"] for t in d["tours"]}
    c.igual(tours, {"PNC": 6}, "el PNC con sus 6 pax (25 y 28); el NW de la 05 no")

    d = _hoja("25")
    tours = {t["tour_codigo"]: t["pax_total"] for t in d["tours"]}
    c.igual(tours, {"PNC": 4},
            "con solo la 25, el PNC cuenta SUS 4 pax, no los 6 de la salida entera")
    fila = [f for f in d["filas"] if f["hab"] == "25"][0]
    c.cierto("PNC" in fila["tour"], "y el renglon de la 25 sigue diciendo su tour")

    # Sin filtro, nada cambia: es la hoja de siempre.
    d = _hoja()
    tours = {t["tour_codigo"]: t["pax_total"] for t in d["tours"]}
    c.igual(tours, {"PNC": 6, "NW": 3}, "sin filtro, los tours de siempre")
    c.igual(d["pax_en_casa"], 11, "y el IN HOUSE de siempre: 02, 05, 25 y 28")


# ---------------------------------------------------------------------------
# Por el endpoint, que es por donde entra desde la vista previa
# ---------------------------------------------------------------------------

def el_pdf_de_un_dia_dice_que_esta_recortado(c):
    import main
    comun.base_limpia().close()
    _sembrar()

    r = main.export_resumen(fecha=HOY.isoformat(), formato="pdf", habs="21, 2",
                            user=USUARIO)
    paginas, texto = _texto_pdf(r.body)
    c.igual(paginas, 1, "sigue siendo UNA pagina")
    c.cierto("Solo habitaciones: 2 · 21" in texto, "el papel dice que esta recortado")
    c.cierto("94002" in texto and "94021" in texto, "y lleva a la 02 y a la 21")
    c.cierto(not any(x in texto for x in ("94005", "94012", "94025", "94028")),
             "y a ninguna otra")
    c.cierto("hab2_21" in r.headers.get("content-disposition", ""),
             "el archivo lo dice en el nombre")

    r = main.export_resumen(fecha=HOY.isoformat(), formato="pdf", user=USUARIO)
    _, texto = _texto_pdf(r.body)
    c.cierto("Solo habitaciones" not in texto, "sin filtro, la hoja no lleva el aviso")
    c.cierto(all(x in texto for x in ("94002", "94005", "94012", "94021", "94025",
                                      "94028")),
             "y lleva a todas")

    # La imagen de la vista previa es ese mismo PDF.
    r = main.export_resumen(fecha=HOY.isoformat(), formato="png", habs="21, 2",
                            user=USUARIO)
    c.cierto(r.body[:8] == b"\x89PNG\r\n\x1a\n", "la vista previa (PNG) sale con filtro")

    celdas = _celdas(main.export_resumen(fecha=HOY.isoformat(), formato="xlsx",
                                         habs="21, 2", user=USUARIO).body)
    c.cierto(any("Solo habitaciones: 2 · 21" in x for x in celdas),
             "el Excel tambien lo dice")
    c.cierto(not any("94005" in x for x in celdas), "y tampoco lleva a la 05")


def el_rango_tambien_se_filtra(c):
    import main
    comun.base_limpia().close()
    _sembrar()
    r = main.export_resumen(desde=AYER.isoformat(), hasta=MANANA.isoformat(),
                            formato="pdf", habs="20-30", user=USUARIO)
    _, texto = _texto_pdf(r.body)
    c.cierto("Solo habitaciones: 20 a 30" in texto, "el rango dice que esta recortado")
    c.cierto("solo hab. 20 a 30" in texto, "tambien en el pie de cada pagina")
    c.cierto("94021" in texto, "lleva la salida de la 21")
    c.cierto(not any(x in texto for x in ("94002", "94005", "94012")),
             "y no las de fuera del rango")

    celdas = _celdas(main.export_resumen(desde=AYER.isoformat(), hasta=MANANA.isoformat(),
                                         formato="xlsx", habs="20-30", user=USUARIO).body)
    c.cierto(any("Solo habitaciones: 20 a 30" in x for x in celdas),
             "el Excel del rango tambien lo dice")


def un_filtro_malo_no_devuelve_la_hoja_entera(c):
    from fastapi import HTTPException
    import main
    comun.base_limpia().close()
    _sembrar()
    for formato in ("png", "pdf"):
        try:
            main.export_resumen(fecha=HOY.isoformat(), formato=formato, habs="20-",
                                user=USUARIO)
            c.cierto(False, f"{formato}: un filtro malo deberia dar error")
        except HTTPException as e:
            c.igual(e.status_code, 400, f"{formato}: un filtro malo da 400, no la hoja entera")
            c.cierto("20-" in str(e.detail), "y dice que es lo que no se entendio")


# ---------------------------------------------------------------------------
# Las notas a mano
# ---------------------------------------------------------------------------

def las_notas_de_los_demas_no_se_pierden(c):
    """El panel esconde los renglones de fuera del filtro, pero los recibe TODOS: guardar
    manda los que tiene, y uno que no estuviera se guardaria como nota borrada."""
    import main
    import notas_hoja
    comun.base_limpia().close()
    _sembrar()
    conn = comun.conexion()
    notas_hoja.guardar_varias(conn, HOY.isoformat(),
                              filas={"94005": "NOTADELACINCO"}, usuario="pruebas")
    conn.close()

    datos = main.notas_hoja_leer(fecha=HOY.isoformat(), habs="21, 2", user=USUARIO)
    por_conf = {f["conf_no"]: f for f in datos["filas"]}
    c.igual(len(datos["filas"]), 6, "llegan los seis renglones, no solo los del filtro")
    c.igual(sorted(k for k, f in por_conf.items() if f["en_filtro"]),
            ["94002", "94021"], "y cada uno dice si entra en el filtro")
    c.igual(por_conf["94005"]["nota"], "NOTADELACINCO",
            "la nota de la 05 viaja aunque la 05 este escondida")

    # Guardar como lo hace la pantalla: todos los renglones de `n.filas`.
    respuesta = main.notas_hoja_guardar(
        {"fecha": HOY.isoformat(),
         "filas": {f["conf_no"]: (f["nota"] if f["conf_no"] != "94021" else "NUEVA21")
                   for f in datos["filas"]}}, user=USUARIO)
    por_conf = {f["conf_no"]: f["nota"] for f in respuesta["filas"]}
    c.igual(por_conf["94021"], "NUEVA21", "lo escrito con el filtro se guarda")
    c.igual(por_conf["94005"], "NOTADELACINCO", "y la nota de la 05 sigue ahi")

    datos = main.notas_hoja_leer(fecha=HOY.isoformat(), user=USUARIO)
    c.cierto(all(f["en_filtro"] for f in datos["filas"]),
             "sin filtro, todos los renglones se ven")


# ---------------------------------------------------------------------------
# La pantalla
# ---------------------------------------------------------------------------

def la_vista_previa_manda_el_filtro_en_todas_sus_direcciones(c):
    """Ver, pasar de pagina, imprimir, bajar el PDF y las notas salen de dos direcciones:
    las dos tienen que llevar el filtro, o una de ellas enseñaria la hoja entera."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    inicio = html.index("function direccionDeLaHoja(")
    c.cierto("filtroDeHabsDeLaHoja()" in html[inicio:inicio + 600],
             "la direccion de la hoja (imagen, PDF, impresion) lleva el filtro")
    c.cierto("/api/notas-hoja?fecha=${HOJA.fecha}${filtroDeHabsDeLaHoja()}" in html,
             "y la de las notas tambien")
    c.cierto('id="hoja-habs"' in html, "la casilla de habitaciones esta en la barra")
    c.cierto("f.en_filtro !== false" in html,
             "el panel de notas esconde, no quita, los renglones de fuera")


PRUEBAS = [
    el_filtro_se_escribe_como_se_diria,
    un_filtro_que_no_se_entiende_se_dice,
    la_hoja_lleva_solo_las_habitaciones_elegidas,
    los_totales_son_de_las_habitaciones_elegidas,
    el_pdf_de_un_dia_dice_que_esta_recortado,
    el_rango_tambien_se_filtra,
    un_filtro_malo_no_devuelve_la_hoja_entera,
    las_notas_de_los_demas_no_se_pierden,
    la_vista_previa_manda_el_filtro_en_todas_sus_direcciones,
]


if __name__ == "__main__":
    sys.exit(comun.correr("Filtro de habitaciones de la vista previa", PRUEBAS))
