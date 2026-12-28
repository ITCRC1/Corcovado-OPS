"""El «Resumen briefing»: la ficha de la operación del día para el grupo del staff.

POR QUE ESTA SUITE. Lo pidio el lodge (2026-12-28) pegando el resumen que escriben a mano
cada noche —desayunos, tours, ingresos por Drake con vuelo y hora, Sierpe, la actividad
de la tarde y los almuerzos por restaurante— y pidiendo que el Resumen de operacion lo
enseñe como ficha, igual que la de alergias. Con tres cosas aparte:

  · El desayuno se elige: CARTA o BUFFET.
  · La nota de la tarde va EN BLANCO: «no siempre es sunset activity».
  · Se mueve por fechas.

Lo que se fija aqui es lo que se rompe callado: que un numero de la ficha diga otra cosa
que la pantalla, que la nota se escriba sola con lo que el sistema cree, y que guardar
una cosa borre la otra.
"""
import datetime
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _clave in [k for k in os.environ if k.startswith("BUZON_")]:
    os.environ.pop(_clave)

import comun                                      # noqa: E402

RAIZ = comun.RAIZ
HOY = datetime.date.today()
DIA = HOY + datetime.timedelta(days=5)
USUARIO = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
           "permisos_json": None}


def _pms(f):
    return f.strftime("%d-%m-%y")


def _reserva(conn, conf, room, llega, sale, adl=2, punto=None, vuelo=None, hora=None):
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status, punto_entrada,
                                vuelo_entrada, hora_vuelo_entrada)
           VALUES (?,?,?,?,?,?,0,1,'POR INGRESAR',?,?,?)""",
        (conf, room, f"Inventado/{conf}", _pms(llega), _pms(sale), adl, punto, vuelo, hora))


def _tour(conn, conf, codigo, pax):
    conn.execute(
        """INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, grupo_operativo,
                                      origen) VALUES (?,?,?,?,'A','PDF')""",
        (conf, DIA.isoformat(), codigo, pax))


def _dia_armado():
    """Un dia con todo lo que lleva el resumen del lodge.

    En casa (desayunan): 01 (2 pax) y 02 (3 pax). Entran ese dia —no desayunan—:
    por Drake 10 y 11 en el RZ1070 de las 12:50, 12 en el RZ1118 de las 10:50 y 13 sin
    vuelo; por Sierpe 14."""
    conn = comun.base_limpia()
    antes, despues = DIA - datetime.timedelta(days=2), DIA + datetime.timedelta(days=2)
    _reserva(conn, "910001", "01", antes, despues, adl=2)
    _reserva(conn, "910002", "02", antes, despues, adl=3)
    _reserva(conn, "910010", "10", DIA, despues, 2, "Drake", "RZ1070", "12:50 p.m.")
    _reserva(conn, "910011", "11", DIA, despues, 2, "Drake", "RZ1070", "12:50 p.m.")
    _reserva(conn, "910012", "12", DIA, despues, 2, "Drake", "RZ1118", "10:50 a.m.")
    _reserva(conn, "910013", "13", DIA, despues, 1, "Drake")
    _reserva(conn, "910014", "14", DIA, despues, 2, "Sierpe")
    _tour(conn, "910001", "PAJAREO", 2)
    _tour(conn, "910002", "PAJAREO", 2)
    _tour(conn, "910002", "TREENET", 1)
    _tour(conn, "910001", "PNC", 2)
    conn.commit()
    return conn


def _texto_pdf(buf):
    """El texto de verdad del PDF: reportlab comprime los streams, asi que buscar en los
    bytes crudos pasaria igual con una hoja en blanco."""
    import pypdfium2 as p
    datos = buf.getvalue() if hasattr(buf, "getvalue") else bytes(buf)
    doc = p.PdfDocument(datos)
    return "\n".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


def la_hora_se_escribe_como_la_escribe_el_lodge(c):
    import briefing as b
    for entra, sale in (("06:00", "6:00 AM"), ("16:00", "4:00 PM"), ("12:50 p.m.", "12:50 PM"),
                        ("10:50 a.m.", "10:50 AM"), ("00:30", "12:30 AM"), ("12:00", "12:00 PM"),
                        ("", ""), (None, ""), ("por la tarde", "por la tarde")):
        c.igual(b.hora_12(entra), sale, f"«{entra}» -> «{sale}»")


def la_ficha_lleva_lo_mismo_que_el_resumen_del_lodge(c):
    conn = _dia_armado()
    conn.close()
    import main
    d = main.briefing_leer(DIA.isoformat(), user=USUARIO)

    c.igual(d["desayuno"]["pax"], 5, "desayunan los que estan en casa: 2 + 3")
    c.igual(d["desayuno"]["pax"], main._datos_del_resumen(DIA.isoformat())["pax_desayunos"],
            "y es el MISMO numero que el Resumen de operacion")
    c.igual((d["desayuno"]["modo"], d["desayuno"]["elegido"]), ("BUFFET", False),
            "sin elegir sale Buffet, y se dice que nadie lo eligio")

    tours = {(t["nombre"], t["hora"]): t["pax"] for t in d["tours"]}
    c.igual(tours.get(("PAJAREO", "6:00 AM")), 4,
            "dos habitaciones al mismo pajareo son UN renglon: 4 PAX PAJAREO")
    c.igual(tours.get(("TREENET", "4:00 PM")), 1, "el Treenet con su hora de la tarde")
    c.igual(tours.get(("PNC", "7:30 AM")), 2, "el PNC")
    c.igual([t["nombre"] for t in d["tours"]], ["PAJAREO", "PNC", "TREENET"],
            "en orden de hora")

    ing = {p["punto"]: p for p in d["ingresos"]}
    c.igual([p["punto"] for p in d["ingresos"]], ["DRAKE", "SIERPE"], "Drake primero")
    c.igual(ing["DRAKE"]["pax"], 7, "por Drake entran 7")
    c.igual([(f["vuelo"], f["pax"], f["hora"]) for f in ing["DRAKE"]["filas"]],
            [("RZ1118", 2, "10:50 AM"), ("RZ1070", 4, "12:50 PM"), ("SIN VUELO", 1, "")],
            "vuelo por vuelo y en orden de hora; el que no trae vuelo no se pierde")
    c.igual(sum(f["pax"] for f in ing["DRAKE"]["filas"]), ing["DRAKE"]["pax"],
            "los renglones suman el total")
    c.igual((ing["SIERPE"]["pax"], ing["SIERPE"]["filas"]), (2, []),
            "por Sierpe va el total solo: no hay vuelo")
    c.igual(d["nota"], "", "la nota nace en blanco")

    import restaurantes as rest
    conn = comun.conexion()
    a = rest.distribuir(conn, DIA)["almuerzo"]
    conn.close()
    esperado = [x for x in (("TORTUGA", a["pax_tortuga"]), ("BAR EL BOSQUE", a["pax_bosque"]),
                            ("TK", a["pax_tk"])) if x[1]]
    c.igual([(x["lugar"], x["pax"]) for x in d["almuerzos"]], esperado,
            "los almuerzos salen del MISMO reparto que Restaurantes")
    c.cierto(sum(x["pax"] for x in d["almuerzos"]) > 0, "y hay almuerzos ese dia")


def la_nota_va_en_blanco_aunque_haya_sunset(c):
    """«No siempre es sunset activity». El sistema la ofrece como pista, pero no la
    escribe: una nota que se escribe sola con lo que el sistema cree es justo lo que el
    lodge no quiere."""
    conn = _dia_armado()
    conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable, fecha)
           VALUES ('910002', 'Sunset Activity', 'Sunset Activity', 'Restaurante', ?)""",
        (DIA.isoformat(),))
    conn.commit()
    conn.close()
    import main
    d = main.briefing_leer(DIA.isoformat(), user=USUARIO)
    c.cierto("SUNSET" in d["pista_nota"] and "02" in d["pista_nota"],
             "la pista dice lo que sabe el sistema: " + d["pista_nota"])
    c.igual(d["nota"], "", "pero la nota sigue en blanco")
    texto = _texto_pdf(main.export_briefing(DIA.isoformat(), formato="pdf", user=USUARIO).body)
    c.cierto("SUNSET" not in texto.upper(), "y la ficha no la imprime sola")
    c.cierto("NOTA / ACTIVIDAD" in texto, "el apartado esta, en blanco para escribirla")


def el_desayuno_y_la_nota_se_guardan_sin_pisarse(c):
    _dia_armado().close()
    import main
    f = DIA.isoformat()
    d = main.briefing_guardar({"fecha": f, "desayuno": "carta"}, user=USUARIO)
    c.igual((d["desayuno"]["modo"], d["desayuno"]["elegido"]), ("CARTA", True),
            "se elige Carta (en minusculas tambien vale)")
    d = main.briefing_guardar({"fecha": f, "nota": "SUNSET ACTIVITY · V.7 · 4 PAX\nEn el muelle"},
                              user=USUARIO)
    c.igual(d["desayuno"]["modo"], "CARTA", "guardar la nota no borra el desayuno")
    c.igual(d["nota"], "SUNSET ACTIVITY · V.7 · 4 PAX\nEn el muelle", "la nota queda")
    d = main.briefing_guardar({"fecha": f, "desayuno": "BUFFET"}, user=USUARIO)
    c.igual(d["nota"], "SUNSET ACTIVITY · V.7 · 4 PAX\nEn el muelle",
            "y cambiar el desayuno no borra la nota")
    c.igual(d["actualizado_por"], "pruebas", "queda quien lo cambio")

    # Es de ESE dia: el siguiente sigue en blanco.
    otro = (DIA + datetime.timedelta(days=1)).isoformat()
    d2 = main.briefing_leer(otro, user=USUARIO)
    c.igual((d2["nota"], d2["desayuno"]["elegido"]), ("", False),
            "el dia siguiente no hereda la nota ni el desayuno")

    for malo, que in (({"fecha": f, "desayuno": "MIXTO"}, "un desayuno que no es carta ni buffet"),
                      ({"fecha": f, "nota": "x" * 601}, "una nota demasiado larga"),
                      ({"fecha": "mañana", "nota": "x"}, "una fecha que no se entiende")):
        try:
            main.briefing_guardar(malo, user=USUARIO)
            c.cierto(False, f"{que} tenia que rechazarse")
        except Exception as e:
            c.igual(getattr(e, "status_code", None), 400, f"{que} da 400")
    c.igual(main.briefing_leer(f, user=USUARIO)["nota"], "SUNSET ACTIVITY · V.7 · 4 PAX\nEn el muelle",
            "y lo rechazado no toco lo guardado")


def quien_solo_mira_no_puede_cambiarla(c):
    _dia_armado().close()
    import json
    import main
    mira = {"id": 7, "usuario": "cocina", "username": "cocina", "rol": "staff",
            "permisos_json": json.dumps({"resumen": "ver"})}
    dep = main.exige("resumen", escribir=True)
    try:
        dep(mira)
        c.cierto(False, "quien solo ve el resumen no tenia que poder guardar")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 403, "guardar pide permiso de escribir")
    c.cierto(main.exige("resumen")(mira), "pero si puede mirar la ficha")


def la_ficha_dice_lo_que_dicen_los_datos(c):
    """Se lee el PDF de verdad, no los datos: lo que importa es lo que el staff ve."""
    _dia_armado().close()
    import main
    f = DIA.isoformat()
    main.briefing_guardar({"fecha": f, "desayuno": "CARTA", "nota": "CLASE DE COCTELES\nBar 5 pm"},
                          user=USUARIO)
    r = main.export_briefing(f, formato="pdf", user=USUARIO)
    c.igual(r.media_type, "application/pdf", "sale en PDF")
    texto = _texto_pdf(r.body)
    for pieza in ("Resumen briefing", "DESAYUNOS · CARTA", "5 PAX", "PAJAREO", "6:00 AM",
                  "TREENET", "4:00 PM", "DRAKE · 7 PAX", "RZ1070", "12:50 PM", "RZ1118",
                  "SIERPE · 2 PAX", "CLASE DE COCTELES", "Bar 5 pm", "ALMUERZOS",
                  f"{DIA.day:02d}-{DIA.month:02d}-{DIA.year}"):
        c.cierto(pieza in texto, f"la ficha dice «{pieza}»")

    img = main.export_briefing(f, user=USUARIO)
    c.igual(img.media_type, "image/png", "y como imagen, para el telefono")
    c.cierto(img.body[:8] == b"\x89PNG\r\n\x1a\n", "que de verdad es un PNG")


def un_dia_vacio_no_revienta(c):
    comun.base_limpia().close()
    import main
    d = main.briefing_leer(DIA.isoformat(), user=USUARIO)
    c.igual((d["desayuno"]["pax"], d["tours"], d["ingresos"], d["almuerzos"]),
            (0, [], [], []), "un dia sin nadie: todo en cero")
    texto = _texto_pdf(main.export_briefing(DIA.isoformat(), formato="pdf", user=USUARIO).body)
    c.cierto("Sin tours este día." in texto and "Nadie ingresa este día." in texto,
             "y la ficha lo dice en vez de salir con huecos")


def la_tabla_nace_en_una_base_que_ya_existia(c):
    conn = _dia_armado()
    conn.execute("DROP TABLE IF EXISTS briefing_dia")
    conn.commit()
    reservas = conn.execute("SELECT COUNT(*) FROM reserva").fetchone()[0]
    conn.close()
    import init_db
    import contextlib
    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)
    conn = comun.conexion()
    c.cierto(conn.execute("SELECT 1 FROM sqlite_master WHERE name='briefing_dia'").fetchone(),
             "la tabla aparece al migrar")
    c.igual(conn.execute("SELECT COUNT(*) FROM reserva").fetchone()[0], reservas,
            "sin borrar nada")
    conn.close()
    import main
    d = main.briefing_guardar({"fecha": DIA.isoformat(), "nota": "x"}, user=USUARIO)
    c.igual(d["nota"], "x", "y se puede guardar enseguida")


def la_pantalla_abre_la_ficha_desde_el_resumen(c):
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    def fn(nombre):
        t = pantalla[pantalla.find(nombre):]
        return t[:t.find("\n}")]

    c.cierto("vistaPreviaBriefing('${fecha}')" in fn("function vistaResumenDia("),
             "el Resumen del dia tiene el boton")
    c.cierto("Resumen briefing" in fn("function vistaResumenDia("), "y se llama Resumen briefing")
    c.cierto("vistaPreviaBriefing('${d.desde}')" in fn("function vistaResumenPeriodo("),
             "el del periodo tambien, en el primer dia")
    v = fn("async function vistaPreviaBriefing(")
    c.cierto("mostrarImagen(" in v, "se mira en el mismo visor que la ficha de alergias")
    c.cierto('id="brief-fecha"' in v and "briefingIrA(" in v, "y se mueve de fecha por dentro")
    p = fn("function panelBriefing(")
    c.cierto("desayuno:'${m}'" in p and 'modo("BUFFET")' in p and 'modo("CARTA")' in p,
             "el desayuno se elige entre Buffet y Carta")
    c.cierto('id="brief-nota"' in p, "la nota se escribe en un cuadro")
    c.cierto("usar este texto" in p, "la pista del sistema se ofrece, no se impone")
    g = fn("async function briefingGuardar(")
    c.cierto("traerBriefing(b.fecha)" in g, "despues de guardar, la ficha se vuelve a pedir")
    c.cierto("briefingNotaSinGuardar()" in g,
             "cambiar el desayuno no se lleva la nota a medio escribir")
    c.cierto("confirm(" in fn("async function briefingIrA("),
             "cambiar de dia con la nota sin guardar pregunta antes")


PRUEBAS = [
    la_hora_se_escribe_como_la_escribe_el_lodge,
    la_ficha_lleva_lo_mismo_que_el_resumen_del_lodge,
    la_nota_va_en_blanco_aunque_haya_sunset,
    el_desayuno_y_la_nota_se_guardan_sin_pisarse,
    quien_solo_mira_no_puede_cambiarla,
    la_ficha_dice_lo_que_dicen_los_datos,
    un_dia_vacio_no_revienta,
    la_tabla_nace_en_una_base_que_ya_existia,
    la_pantalla_abre_la_ficha_desde_el_resumen,
]


if __name__ == "__main__":
    sys.exit(comun.correr("Resumen briefing", PRUEBAS))
