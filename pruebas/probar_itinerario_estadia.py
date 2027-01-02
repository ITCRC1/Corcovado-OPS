"""El itinerario del huesped SIGUE a los tours de su estadia, aunque este editado a mano.

LO REPORTO EL LODGE (2027-01-02, hab. 27): «aparece el Treenet arriba y no en el
itinerario ni en la previsualizacion». El tour estaba en la reserva —en la lista de tours
de la misma pantalla— y el documento del huesped no lo decia. Y el 1 de enero decia dos
veces la pesca: «Private Sportfishing Tour» y «Sportfishing Tour».

Eran varias cosas a la vez, y esta suite fija cada una hasta el efecto final —lo que lee
el huesped: la pantalla, el PDF y la pagina del QR—:

  1. La estadia eran dos reservas (la noche adicional del 30 y el paquete desde el 31).
     Al unirse solas, el itinerario que recepcion habia editado se quedaba huerfano en la
     segunda, y la pantalla abria el otro.
  2. El cargador de Opera escribia un itinerario POR RESERVA y no por estadia.
  3. Un itinerario editado no seguia a los tours: mover uno de dia solo avisaba si no
     encontraba la fila; uno que pasaba a privado se agregaba sin quitar el otro.
  4. Uno sin editar se servia tal como habia quedado guardado.
  5. La siguiente sincronizacion de Opera devolvia el tour movido al dia de la nota.
  6. El aviso «quedaron fuera de la estadia» marcaba TODAS las filas de una estadia que
     cruza el año.

Y como toda proteccion, se prueba como se esquiva: lo que recepcion borro no vuelve, lo
que escribio no se pisa, y una fila tocada de un tour quitado se queda con aviso.

Nombres y numeros inventados.
"""
import asyncio
import contextlib
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402
from comun import cargar, reserva  # noqa: E402

NOCHE, PAQ = "600900001", "600900002"
U = {"id": 1, "username": "recepcion", "rol": "admin", "permisos_json": "{}"}


def _notas():
    from probar_cambio_habitacion import NOTA_NOCHE_EXTRA, NOTA_PAQUETE
    return NOTA_NOCHE_EXTRA, NOTA_PAQUETE


def _par(nota_paquete=None):
    """La hab. 27 con los nombres cambiados: noche adicional + paquete, mismo cuarto."""
    import opera_mapeo as om
    extra, paquete = _notas()
    a = reserva(NOCHE, "27", "30-12-26", "31-12-26", estado="SALIO",
                nombre_principal="Prueba/Quien Paga")
    b = reserva(PAQ, "27", "31-12-26", "05-01-27", estado="EN CASA",
                nombre_principal="Prueba/Quien Duerme")
    om.incorporar_texto_de_nota(a, extra.format(principal=PAQ))
    om.incorporar_texto_de_nota(b, nota_paquete or paquete)
    return [a, b]


@contextlib.contextmanager
def _base(lote=None):
    conn = comun.base_limpia()
    try:
        if lote:
            cargar(lote)
        yield conn
    finally:
        conn.close()


def _abrir(conf=PAQ):
    import main
    return main.obtener_itinerario(conf, user=U)


def _guardar(conf, filas, nombre="Prueba"):
    import main
    asyncio.run(main.guardar_itinerario(conf, {"filas": filas, "nombre_bienvenida": nombre},
                                        user=U))


def _mover(conn, codigo, fecha):
    import main
    tid = conn.execute("SELECT id FROM tour_asignado WHERE tour_codigo = ?",
                       (codigo,)).fetchone()[0]
    return main.cambiar_fecha_tour(tid, fecha, user=U)


def _lineas(filas):
    return [(f["dia"], " ".join((f["actividad"] or "").split())) for f in filas]


def _de(filas, texto):
    return [(d, a) for d, a in _lineas(filas) if texto.lower() in a.lower()]


def _texto_pdf(conf):
    """El texto del PDF de verdad. Los bytes crudos no sirven: reportlab los comprime."""
    import main
    import pypdfium2 as pdfium
    resp = main.descargar_itinerario(conf, user=U)
    doc = pdfium.PdfDocument(resp.body)
    return " ".join(doc[i].get_textpage().get_text_range() for i in range(len(doc)))


def _pagina_qr():
    import main
    import reloj
    hoy_real = reloj.hoy
    import datetime
    reloj.hoy = lambda: datetime.date(2027, 1, 2)
    try:
        return main._pagina_huesped("27").body.decode("utf-8")
    finally:
        reloj.hoy = hoy_real


# ---------------------------------------------------------------------------
# 1. El tour movido llega al itinerario editado, y a todo lo que lee el huesped
# ---------------------------------------------------------------------------

def el_treenet_movido_llega_al_itinerario_editado(c):
    """EXACTAMENTE LO DE LA HAB. 27, con la base: recepcion edito y despues movio el tour.

    Lo escrito se conserva: el nombre del guia que recepcion agrego al Treenet viaja con
    la fila al dia nuevo, y la hora que le cambio al snorkel se queda.
    """
    with _base(_par()) as conn:
        it = _abrir()
        filas = it["filas"]
        for f in filas:
            if "Tree Net" in f["actividad"]:
                f["actividad"] = "Tree Net Experience — con Andrey"
            if "Snorkeling" in f["actividad"]:
                f["horario"] = "Be at the dock at 7:15 a.m."
        _guardar(PAQ, filas)

        r = _mover(conn, "TREENET", "2027-01-02")
        c.igual(r["itinerario"], "actualizado", "la pantalla dice que el itinerario se ajusto")

        it = _abrir(NOCHE)        # abierto por la OTRA reserva: es el mismo documento
        c.cierto(it["editado"], "sigue siendo el itinerario editado")
        c.igual(_de(it["filas"], "tree net"),
                [("January 02", "Tree Net Experience — con Andrey")],
                "el Treenet esta el 2, una sola vez, con lo que recepcion le escribio")
        snorkel = [f for f in it["filas"] if "Snorkeling" in f["actividad"]]
        c.igual([f["horario"] for f in snorkel], ["Be at the dock at 7:15 a.m."],
                "la hora que recepcion le cambio al snorkel no se pisa")
        c.igual(conn.execute("SELECT COUNT(*) FROM itinerario").fetchone()[0], 1,
                "un solo documento para la estadia")

        # HASTA LO QUE LEE EL HUESPED.
        pdf = _texto_pdf(PAQ)
        c.igual(pdf.count("Tree Net"), 1, "el PDF lleva el Treenet, una vez")
        c.cierto("con Andrey" in pdf, "y con el texto de recepcion")
        qr = _pagina_qr()
        c.cierto("con Andrey" in qr, "la pagina del QR de la 27 tambien lo lleva")


def la_siguiente_carga_no_devuelve_el_tour_movido(c):
    """La sincronizacion de Opera rehace los tours desde la nota, que sigue diciendo
    «01: SFH / TNE». Sin la marca del dia del reporte, el Treenet volvia al 1."""
    with _base(_par()) as conn:
        _abrir()
        _mover(conn, "TREENET", "2027-01-02")
        cargar(_par())
        fechas = [r[0] for r in conn.execute(
            "SELECT fecha FROM tour_asignado WHERE tour_codigo = 'TREENET'")]
        c.igual(fechas, ["2027-01-02"], "despues de otra carga sigue el 2, como lo movio recepcion")
        c.igual(_de(_abrir()["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "y el itinerario tambien")
        cargar(_par())
        c.igual([r[0] for r in conn.execute(
            "SELECT fecha FROM tour_asignado WHERE tour_codigo = 'TREENET'")], ["2027-01-02"],
            "y despues de la tercera")

    # COMO SE ESQUIVA: si el reporte CAMBIA de dia, alguien lo corrigio en Opera y manda.
    _extra, paquete = _notas()
    corregida = paquete.replace("01: SFH / TNE", "01: SFH\n03: TNE")
    with _base(_par()) as conn:
        _mover(conn, "TREENET", "2027-01-02")
        cargar(_par(corregida))
        c.igual([r[0] for r in conn.execute(
            "SELECT fecha FROM tour_asignado WHERE tour_codigo = 'TREENET'")], ["2027-01-03"],
            "si Opera lo pasa a otro dia, manda Opera")

    # Y si recepcion lo devuelve a su dia, no queda ninguna marca colgando.
    with _base(_par()) as conn:
        _mover(conn, "TREENET", "2027-01-02")
        _mover(conn, "TREENET", "2027-01-01")
        cargar(_par())
        c.igual([r[0] for r in conn.execute(
            "SELECT fecha FROM tour_asignado WHERE tour_codigo = 'TREENET'")], ["2027-01-01"],
            "devuelto a su dia, sigue en su dia")


# ---------------------------------------------------------------------------
# 2. Un documento por estadia, tambien cuando se une sola
# ---------------------------------------------------------------------------

def _cargar_sin_unir(lote):
    import estadias as est
    real = est.confirmar_lo_que_la_reserva_dice
    est.confirmar_lo_que_la_reserva_dice = lambda conn: 0
    try:
        cargar(lote)
    finally:
        est.confirmar_lo_que_la_reserva_dice = real


def el_itinerario_editado_de_la_segunda_reserva_se_junta_al_unirse_sola(c):
    """Como estaba la 27 el dia del arreglo anterior: el paquete tenia su itinerario
    editado, y la noche adicional el suyo. Al unirse solas en la siguiente carga, la
    pantalla abria el de la noche adicional y lo editado se quedaba huerfano."""
    with _base() as conn:
        _cargar_sin_unir(_par())
        it = _abrir(PAQ)
        filas = it["filas"]
        for f in filas:
            if "Night Walk" in f["actividad"]:
                f["detalles"] = "Bring a flashlight. Guide: Prueba."
        _guardar(PAQ, filas)
        _abrir(NOCHE)

        cargar(_par())          # ahora se une sola
        docs = [dict(r) for r in conn.execute("SELECT conf_no, editado, aviso_cambios, filas_json "
                                              "FROM itinerario")]
        c.igual([d["conf_no"] for d in docs], [NOCHE], "queda un solo documento, en la primera reserva")
        if docs:
            filas = json.loads(docs[0]["filas_json"])
            c.igual(docs[0]["editado"], 1, "y es el editado, no el generado")
            c.cierto(any("Guide: Prueba" in (f.get("detalles") or "") for f in filas),
                     "con lo que recepcion escribio")
            c.igual([d for d, a in _lineas(filas) if a == "Arrival Day"], ["December 30"],
                    "la llegada es la de la estadia: el 30")
            c.igual([d for d, a in _lineas(filas) if a == "Departure Day"], ["January 05"],
                    "y una sola salida, el 5: no queda la del 31")
            c.cierto("una sola" in (docs[0]["aviso_cambios"] or ""),
                     "y se le avisa a recepcion que se juntaron")

        _mover(conn, "TREENET", "2027-01-02")
        c.igual(_de(_abrir(PAQ)["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "y desde ahi el Treenet movido llega a ESE documento")


def dos_itinerarios_editados_se_juntan_sin_repetir(c):
    """Si los dos estaban editados, se juntan. Sin repetidas y avisando."""
    with _base() as conn:
        _cargar_sin_unir(_par())
        for conf in (NOCHE, PAQ):
            it = _abrir(conf)
            filas = it["filas"]
            filas.append({"dia": "December 31", "actividad": f"Nota de {conf}",
                          "horario": "", "duracion": "", "detalles": ""})
            _guardar(conf, filas)
        cargar(_par())
        docs = [dict(r) for r in conn.execute("SELECT conf_no, filas_json, aviso_cambios FROM itinerario")]
        c.igual([d["conf_no"] for d in docs], [NOCHE], "un solo documento")
        filas = json.loads(docs[0]["filas_json"]) if docs else []
        c.cierto(any(a == f"Nota de {NOCHE}" for _d, a in _lineas(filas))
                 and any(a == f"Nota de {PAQ}" for _d, a in _lineas(filas)),
                 "con lo escrito en los dos")
        c.igual(len(_de(filas, "tree net")), 1, "y el Treenet una sola vez")
        c.cierto("dos itinerarios editados" in (docs[0]["aviso_cambios"] or "") if docs else False,
                 "y avisando que se juntaron dos editados")


def un_documento_roto_no_tumba_la_carga(c):
    """La union corre dentro de la carga de Opera. Un itinerario con filas que el sistema
    no escribio —los hay en la base de verdad— no puede dejar al hotel sin sincronizar."""
    with _base() as conn:
        _cargar_sin_unir(_par())
        conn.execute("INSERT OR REPLACE INTO itinerario (conf_no, nombre_bienvenida, filas_json, "
                     "editado) VALUES (?, 'Prueba', '{esto no es json}', 1)", (PAQ,))
        conn.commit()
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                cargar(_par())
                c.cierto(True, "la carga termina")
            except Exception as e:
                c.cierto(False, f"la carga termina (lanzo {type(e).__name__})")
        import estadias as est
        c.igual(len(est.confirmados(conn)), 1, "y la estadia se une igual")
        c.igual(conn.execute("SELECT COUNT(*) FROM tour_asignado WHERE conf_no = ?",
                             (PAQ,)).fetchone()[0], 7, "con sus tours")


def sin_unir_cada_reserva_sigue_con_el_suyo(c):
    """COMO SE ESQUIVA: dos reservas que no son la misma estadia no se juntan."""
    with _base() as conn:
        _cargar_sin_unir(_par())
        _abrir(NOCHE)
        _abrir(PAQ)
        c.igual(sorted(r[0] for r in conn.execute("SELECT conf_no FROM itinerario")),
                [NOCHE, PAQ], "sin unir, cada una tiene su documento")


# ---------------------------------------------------------------------------
# 3. Lo editado antes de que existiera la base: la 27 tal como esta hoy
# ---------------------------------------------------------------------------

def _como_quedo_la_27(conn):
    """El documento de la hab. 27 de produccion: editado, sin base, la pesca dos veces y
    sin el Treenet, que esta en la reserva el dia 2."""
    conn.execute("UPDATE tour_asignado SET fecha = '2027-01-02' WHERE tour_codigo = 'TREENET'")
    filas = [
        {"dia": "December 30", "actividad": "Arrival Day", "horario": "", "duracion": "", "detalles": ""},
        {"dia": "January 01", "actividad": "Private Sportfishing Tour", "horario": "6:00 a.m.",
         "duracion": "", "detalles": ""},
        {"dia": "January 01", "actividad": "Sportfishing Tour", "horario": "6:00 a.m.",
         "duracion": "", "detalles": ""},
        {"dia": "January 02", "actividad": "Hike in Corcovado National Park San Pedrillo",
         "horario": "", "duracion": "", "detalles": ""},
        {"dia": "January 03", "actividad": "Snorkeling at Caño Island", "horario": "",
         "duracion": "", "detalles": ""},
        {"dia": "January 03", "actividad": "Cena de aniversario en la playa", "horario": "7:00 p.m.",
         "duracion": "", "detalles": "La escribio recepcion"},
        {"dia": "January 04", "actividad": "Hike in Corcovado National Park Sirena Station",
         "horario": "", "duracion": "", "detalles": ""},
        {"dia": "January 05", "actividad": "Departure Day", "horario": "", "duracion": "", "detalles": ""},
    ]
    conn.execute("DELETE FROM itinerario")
    conn.execute("INSERT INTO itinerario (conf_no, nombre_bienvenida, filas_json, editado) "
                 "VALUES (?, 'Prueba', ?, 1)", (NOCHE, json.dumps(filas)))
    conn.commit()


def el_itinerario_de_la_27_se_repara_al_abrirlo(c):
    with _base(_par()) as conn:
        _como_quedo_la_27(conn)
        it = _abrir(PAQ)
        c.igual(_de(it["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "aparece el Treenet, el 2, que es donde lo tiene la reserva")
        c.igual(_de(it["filas"], "sportfishing"), [("January 01", "Private Sportfishing Tour")],
                "y la pesca una sola vez, la privada, que es la que compro")
        c.cierto(any(a == "Cena de aniversario en la playa" for _d, a in _lineas(it["filas"])),
                 "lo que escribio recepcion sigue ahi")
        c.cierto("Tree Net" in (it["aviso_cambios"] or ""),
                 "y se le dice a recepcion lo que se agrego, para que lo revise")
        base = conn.execute("SELECT filas_base_json FROM itinerario WHERE conf_no = ?",
                            (NOCHE,)).fetchone()[0]
        c.cierto(base, "desde ahora tiene base, y los cambios siguientes se aplican solos")

        # Sin abrir la pantalla, lo que lee el huesped tambien sale bien.
        _como_quedo_la_27(conn)
        qr = _pagina_qr()
        c.cierto("Tree Net" in qr, "la pagina del QR lleva el Treenet sin que nadie abra la pantalla")
        guardado = conn.execute("SELECT filas_json FROM itinerario").fetchone()[0]
        c.cierto("Tree Net" not in guardado,
                 "y no escribe en la base: es una pagina publica")
        pdf = _texto_pdf(PAQ)
        c.igual(pdf.count("Tree Net"), 1, "el PDF tambien")
        c.igual(pdf.count("Sportfishing"), 1, "con la pesca una sola vez")


# ---------------------------------------------------------------------------
# 4. Lo que recepcion hizo no se pisa
# ---------------------------------------------------------------------------

def lo_que_recepcion_borro_no_vuelve(c):
    """Si quito la caminata nocturna porque el huesped no va, otro cambio de la reserva
    no se la vuelve a poner."""
    with _base(_par()) as conn:
        it = _abrir()
        _guardar(PAQ, [f for f in it["filas"] if "Night Walk" not in f["actividad"]])
        _mover(conn, "TREENET", "2027-01-02")
        cargar(_par())
        it = _abrir()
        c.igual(_de(it["filas"], "night walk"), [], "la caminata sigue fuera")
        c.igual(_de(it["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "y el cambio que si hubo se aplico")


def una_fila_tocada_de_un_tour_quitado_se_queda_con_aviso(c):
    import main
    with _base(_par()) as conn:
        it = _abrir()
        filas = it["filas"]
        for f in filas:
            if "Night Walk" in f["actividad"]:
                f["detalles"] = "Recepcion: llevar botas."
        _guardar(PAQ, filas)
        ids = dict(conn.execute("SELECT tour_codigo, id FROM tour_asignado").fetchall())
        # Por el boton de verdad, que es lo que hace recepcion.
        r_nw = main.quitar_tour(ids["NW"], user=U)
        c.igual(r_nw["itinerario"], "requiere revisión manual",
                "al quitar un tour cuya fila recepcion escribio, la pantalla pide revisar")
        r_sn = main.quitar_tour(ids["SNORKEL"], user=U)
        c.igual(r_sn["itinerario"], "actualizado",
                "al quitar uno que nadie toco, el itinerario se ajusta solo")
        it = _abrir()
        c.igual(_de(it["filas"], "snorkeling"), [],
                "la fila del tour quitado que nadie toco se va sola")
        c.igual(len(_de(it["filas"], "night walk")), 1,
                "la que recepcion habia escrito se queda")
        c.cierto("Night Walk" in (it["aviso_cambios"] or ""), "y se avisa que hay que revisarla")


def la_pesca_que_pasa_a_privada_no_se_duplica(c):
    """La otra mitad de la 27: el mismo tour en otra modalidad reemplaza la fila, no
    agrega otra. La hora que recepcion le puso se queda."""
    with _base(_par()) as conn:
        conn.execute("UPDATE tour_asignado SET es_privado = 0 WHERE tour_codigo = 'PESCA'")
        conn.commit()
        it = _abrir()
        filas = it["filas"]
        for f in filas:
            if f["actividad"].strip() == "Sportfishing Tour":
                f["horario"] = "Be at the dock at 5:30 a.m."
        _guardar(PAQ, filas)
        conn.execute("UPDATE tour_asignado SET es_privado = 1 WHERE tour_codigo = 'PESCA'")
        conn.commit()
        it = _abrir()
        pesca = [f for f in it["filas"] if "Sportfishing" in f["actividad"]]
        c.igual([" ".join(f["actividad"].split()) for f in pesca], ["Private Sportfishing Tour"],
                "una sola pesca, y dice privada")
        c.igual([f["horario"] for f in pesca], ["Be at the dock at 5:30 a.m."],
                "con la hora de recepcion")


def sin_editar_se_sirve_al_dia(c):
    """Un itinerario sin editar se servia como habia quedado guardado."""
    with _base(_par()) as conn:
        _abrir()
        conn.execute("UPDATE tour_asignado SET fecha = '2027-01-02' WHERE tour_codigo = 'TREENET'")
        conn.commit()
        c.igual(_de(_abrir()["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "sin editar, la pantalla enseña lo que dice la reserva hoy")


# ---------------------------------------------------------------------------
# 5. La mezcla, sola
# ---------------------------------------------------------------------------

def la_mezcla_de_tres_vias(c):
    import itinerario as itin

    def fila(dia, act, horario="", detalles=""):
        return {"dia": dia, "actividad": act, "horario": horario, "duracion": "", "detalles": detalles}

    base = [fila("January 01", "Pajareo", "6:00"), fila("January 02", "PNC")]
    guardadas = [fila("January 01", "Pajareo", "5:30 a.m."), fila("January 02", "PNC"),
                 fila("January 02", "Cena privada")]
    actuales = [fila("January 01", "Sportfishing Tour", "6:00"), fila("January 02", "PNC")]
    filas, informe = itin.aplicar_cambios(guardadas, base, actuales)
    c.igual(_lineas(filas)[:1], [("January 01", "Pajareo")],
            "un tour cambiado por otro: la fila tocada del viejo se queda")
    c.cierto(("January 01", "Sportfishing Tour") in _lineas(filas), "y el nuevo entra")
    c.igual(len(informe["conservadas"]), 1, "y se informa para avisar")
    c.cierto(not any(f["actividad"] == "Sportfishing Tour" and f["horario"] == "5:30 a.m."
                     for f in filas),
             "el nuevo NO hereda la hora que recepcion le puso al viejo")
    c.cierto(("January 02", "Cena privada") in _lineas(filas), "lo agregado a mano sigue")

    # Lo que cambia de texto sin cambiar de tour (la hora del catalogo) llega si nadie lo toco.
    base = [fila("January 02", "PNC", "7:00")]
    filas, _ = itin.aplicar_cambios([fila("January 02", "PNC", "7:00")], base,
                                    [fila("January 02", "PNC", "6:30")])
    c.igual([f["horario"] for f in filas], ["6:30"], "la hora nueva del catalogo llega")
    filas, _ = itin.aplicar_cambios([fila("January 02", "PNC", "8:00 con Andrey")], base,
                                    [fila("January 02", "PNC", "6:30")])
    c.igual([f["horario"] for f in filas], ["8:00 con Andrey"], "y no pisa la que escribio recepcion")


def fuera_de_la_estadia_cruzando_el_ano(c):
    import loader

    def f(dia):
        return {"dia": dia, "actividad": "X", "horario": ""}

    c.igual(loader._filas_fuera_de_estadia(
        [f("December 30"), f("January 02"), f("January 05")], "2026-12-30", "2027-01-05"), [],
        "del 30 al 5, nada de eso esta fuera")
    c.igual(len(loader._filas_fuera_de_estadia([f("January 07"), f("December 28")],
                                               "2026-12-30", "2027-01-05")), 2,
            "el 7 de enero y el 28 de diciembre si")
    c.igual(loader._filas_fuera_de_estadia([f("August 10")], "2026-08-05", "2026-08-10"), [],
            "el dia de salida no esta fuera de la estadia")
    c.igual(len(loader._filas_fuera_de_estadia([f("August 20")], "2026-08-05", "2026-08-10")), 1,
            "y una estadia normal sigue marcando lo de despues")


# ---------------------------------------------------------------------------
# 6. La migracion, sobre una base que ya tenia las tablas sin las columnas nuevas
# ---------------------------------------------------------------------------

def la_migracion_agrega_las_columnas_sin_perder_nada(c):
    import re
    import init_db
    with _base(_par()) as conn:
        _abrir()
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        for tabla, col in (("itinerario", "filas_base_json"), ("tour_asignado", "fecha_reporte")):
            sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = ?", (tabla,)).fetchone()[0]
            sin = re.sub(r",(\s*--[^\n]*)*\s*" + col + r" TEXT", "", sql)
            c.cierto(col not in sin, f"(la tabla vieja de {tabla} no tiene {col})")
            cols = [r[1] for r in conn.execute(f"PRAGMA table_info({tabla})") if r[1] != col]
            conn.execute(f"ALTER TABLE {tabla} RENAME TO {tabla}_v")
            conn.execute(sin)
            conn.execute(f"INSERT INTO {tabla} ({','.join(cols)}) SELECT {','.join(cols)} FROM {tabla}_v")
            conn.execute(f"DROP TABLE {tabla}_v")
        conn.commit()
        antes = conn.execute("SELECT COUNT(*) FROM tour_asignado").fetchone()[0]
        conn.close()
        with contextlib.redirect_stdout(io.StringIO()):
            init_db.init_db(reset=False)
        conn2 = comun.conexion()
        try:
            c.cierto("filas_base_json" in [r[1] for r in conn2.execute("PRAGMA table_info(itinerario)")],
                     "el itinerario gana la base")
            c.cierto("fecha_reporte" in [r[1] for r in conn2.execute("PRAGMA table_info(tour_asignado)")],
                     "el tour gana el dia del reporte")
            c.igual(conn2.execute("SELECT COUNT(*) FROM tour_asignado").fetchone()[0], antes,
                    "sin perder ningun tour")
            c.igual(conn2.execute("SELECT COUNT(*) FROM itinerario").fetchone()[0], 1,
                    "ni el itinerario")
        finally:
            conn2.close()
        conn = comun.conexion()
        _mover(conn, "TREENET", "2027-01-02")
        c.igual(_de(_abrir()["filas"], "tree net"), [("January 02", "Tree Net Experience")],
                "y despues de migrar todo funciona")
        conn.close()


PRUEBAS = [
    el_treenet_movido_llega_al_itinerario_editado,
    la_siguiente_carga_no_devuelve_el_tour_movido,
    el_itinerario_editado_de_la_segunda_reserva_se_junta_al_unirse_sola,
    dos_itinerarios_editados_se_juntan_sin_repetir,
    un_documento_roto_no_tumba_la_carga,
    sin_unir_cada_reserva_sigue_con_el_suyo,
    el_itinerario_de_la_27_se_repara_al_abrirlo,
    lo_que_recepcion_borro_no_vuelve,
    una_fila_tocada_de_un_tour_quitado_se_queda_con_aviso,
    la_pesca_que_pasa_a_privada_no_se_duplica,
    sin_editar_se_sirve_al_dia,
    la_mezcla_de_tres_vias,
    fuera_de_la_estadia_cruzando_el_ano,
    la_migracion_agrega_las_columnas_sin_perder_nada,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Itinerario de la estadia", PRUEBAS))
