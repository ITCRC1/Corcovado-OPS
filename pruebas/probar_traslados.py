"""Fija las reglas de los traslados: quien entra y quien sale, con su guia y su bote.

POR QUE ESTA SUITE. Es el momento mas delicado del dia: si nadie va al muelle de Sierpe
o a la pista de Drake, el huesped se queda tirado con las maletas en un lugar sin senal.
Hasta ahora los tours tenian guia y bote asignados y los traslados no.

Lo que hay que fijar, y por que cada cosa falla EN SILENCIO si se rompe:

  · Que los que se mueven a la MISMA hora, por el mismo punto y en la misma direccion
    vayan en la misma corrida. Si se partieran, se mandarian dos botes para seis
    personas; si se juntaran los de horas distintas, alguien esperaria en la pista.
  · Que las corridas se DERIVEN de las reservas y no se guarden. Guardadas, cambiar la
    hora de un vuelo deja la corrida vieja con gente que ya no viaja en ella.
  · Que cambiar la hora de un vuelo deje la corrida nueva SIN ASIGNAR, en vez de
    arrastrar una asignacion que nadie confirmo. Arrastrarla es lo que deja a alguien
    esperando.
  · Que una reserva cancelada desaparezca de su corrida sola.
  · Que el mismo bote y el mismo guia puedan hacer varios viajes el mismo dia —es lo
    normal por Drake— pero no dos AL MISMO TIEMPO.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
from comun import base_limpia, cargar, conexion, reserva   # noqa: E402

import traslados as tr                           # noqa: E402

HOY = datetime.date.today()


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def iso(d):
    return d.isoformat()


def limpiar():
    """Base nueva sin dejar la conexion abierta: en Windows una conexion viva impide
    borrar el archivo en la prueba siguiente."""
    base_limpia().close()


MANANA = HOY + datetime.timedelta(days=1)


# ---------------------------------------------------------------------------
# La corrida se arma por hora
# ---------------------------------------------------------------------------

def los_que_van_a_la_misma_hora_van_juntos(c):
    """Tres habitaciones en el vuelo de las 09:00 son UNA corrida, no tres."""
    limpiar()
    cargar([
        reserva("A1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        reserva("A2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        reserva("A3", "03", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00", adl=1),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.igual(len(lista), 1, "las tres habitaciones son una sola corrida")
    if lista:
        c.igual(lista[0]["pax"], 5, "con el pax sumado (2+2+1)")
        c.igual(len(lista[0]["huespedes"]), 3, "y las tres habitaciones adentro")
        c.igual(lista[0]["hora"], "09:00", "a la hora del vuelo")
        c.igual(lista[0]["punto"], "Drake", "por Drake")


def horas_distintas_son_corridas_distintas(c):
    """El mismo bote hace varios viajes el mismo dia: es lo normal por Drake, donde cada
    vuelo llega a una hora. Juntarlos mandaria un solo bote a una sola hora y la mitad
    de la gente se quedaria en la pista."""
    limpiar()
    cargar([
        reserva("B1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        reserva("B2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="14:30"),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.igual(len(lista), 2, "dos vuelos, dos corridas")
    c.igual([x["hora"] for x in lista], ["09:00", "14:30"], "ordenadas por hora")


def sierpe_y_drake_no_se_mezclan(c):
    """Son dos lugares distintos a cientos de curvas de distancia."""
    limpiar()
    cargar([
        reserva("C1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe"),
        reserva("C2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.igual(sorted(x["punto"] for x in lista), ["Drake", "Sierpe"],
            "una corrida por punto")


def la_entrada_y_la_salida_son_corridas_distintas(c):
    """Aunque coincidan en punto y hora: son viajes en direcciones opuestas."""
    limpiar()
    cargar([
        reserva("D1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe"),
        reserva("D2", "02", ddmmyy(MANANA - datetime.timedelta(days=2)), ddmmyy(MANANA),
                punto_salida="Sierpe"),
    ])
    conn = conexion()
    lista = tr.corridas(conn, iso(MANANA), iso(MANANA))
    conn.close()
    tipos = sorted(x["tipo"] for x in lista)
    c.igual(tipos, ["entrada", "salida"], "una de entrada y una de salida")


def sierpe_usa_el_horario_fijo_del_bote(c):
    """El PDF no repite la hora de Sierpe porque el bote sale siempre a la misma. Sin
    esta regla, todos los de Sierpe caerian en la corrida 'sin hora'."""
    limpiar()
    cargar([reserva("E1", "01", ddmmyy(MANANA),
                    ddmmyy(MANANA + datetime.timedelta(days=2)),
                    punto_entrada="Sierpe")])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.cierto(lista and lista[0]["hora"] != tr.SIN_HORA,
             "la entrada por Sierpe sale con hora, no vacia")
    if lista:
        c.igual(lista[0]["hora_origen"], "horario fijo de Sierpe", "y se dice de donde")


def por_sierpe_la_hora_fija_manda_sobre_la_de_la_reserva(c):
    """La regla que dio el lodge: «cuando sea un ingreso que se indique la misma hora, y
    cuando sea una salida dos horas antes de lo que diga la reserva; esto en el caso
    EXCLUSIVO de Drake. Para Sierpe se mantiene la hora fija».

    Antes cualquier hora escrita en la reserva ganaba, y por Sierpe salian horas de la
    tarde: medido, la habitacion 09 del 2 de noviembre a las 14:20, y las 21 y 13 del
    dia 3 a las 15:13 y 15:11. Por Sierpe el bote sale a la misma hora para todos, asi
    que esas horas eran otra cosa —el check-in del PMS— y ademas PARTIAN EN TRES
    CORRIDAS a gente que viaja en el mismo bote."""
    import catalogo_itinerario as cat
    limpiar()
    cargar([
        # Las tres por Sierpe el mismo dia, dos de ellas con hora escrita y distinta.
        reserva("S1", "09", ddmmyy(MANANA),
                ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe", arr_time="14:20"),
        reserva("S2", "21", ddmmyy(MANANA),
                ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe", hora_vuelo_entrada="15:13"),
        reserva("S3", "13", ddmmyy(MANANA),
                ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe"),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    c.igual(len(lista), 1, "las tres van en UNA corrida: es el mismo bote")
    if lista:
        c.igual(lista[0]["hora"], cat.SIERPE_BOTE_LLEGADA,
                "a la hora fija de Sierpe, no a la que diga la reserva")
        c.igual(lista[0]["hora_origen"], "horario fijo de Sierpe", "y se dice de donde")
        c.igual(len(lista[0]["huespedes"]), 3, "con las tres habitaciones dentro")
    conn.close()


def por_drake_el_ingreso_lleva_la_hora_del_vuelo_sin_tocar(c):
    """La otra mitad de la regla, y la que evita pasarse: por Drake el bote espera al
    avion, asi que en el INGRESO la hora es la del vuelo tal cual. Las dos horas antes
    son solo para la SALIDA."""
    limpiar()
    cargar([reserva("D1", "07", ddmmyy(MANANA),
                    ddmmyy(MANANA + datetime.timedelta(days=2)),
                    punto_entrada="Drake", hora_vuelo_entrada="9:15 a.m.",
                    punto_salida="Drake", hora_vuelo_salida="9:25 a.m.")])
    conn = conexion()
    entra = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    c.igual([x["hora"] for x in entra], ["9:15 a.m."],
            "el ingreso por Drake va a la hora del vuelo, sin restar nada")

    sale_dia = MANANA + datetime.timedelta(days=2)
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["7:25 a.m."],
            "y la salida por Drake, dos horas antes del vuelo")
    if sale:
        c.igual(sale[0]["hora_origen"], "calculado del vuelo", "y se dice de donde")
    conn.close()


def una_recogida_en_otro_lodge_mantiene_su_hora(c):
    """LO PIDIO EL LODGE con la hab 18 del 18-11-26.

    La reserva no dice «Sierpe» ni «Drake» sino «Aguila de Osa 10 am» —o playa Agujitas,
    o cualquier otro hotel de la costa— y recepcion lo confirma como Drake. Eso NO es un
    huesped que va a tomar un avion: es una recogida acordada con otro operador a una
    hora concreta.

    Las dos reglas normales son correctas para quien vuela y las dos mandan el bote a
    una hora que nadie acordo: por Drake restaria dos horas y saldria a las 8 para una
    cita a las 10; por Sierpe le pondria el horario fijo.
    """
    import asyncio
    import main
    limpiar()
    sale_dia = MANANA + datetime.timedelta(days=2)
    cargar([reserva("REC1", "18", ddmmyy(MANANA), ddmmyy(sale_dia),
                    punto_salida_sin_confirmar="Aguila de Osa 10 am",
                    hora_vuelo_salida="10:00 a.m.")])

    # Recepcion aprieta «Es Drake» en el panel de pendientes.
    main.confirmar_transporte("REC1", "salida", "Drake",
                              user={"usuario": "pruebas"})

    conn = conexion()
    fila = dict(conn.execute(
        "SELECT * FROM reserva WHERE conf_no = 'REC1'").fetchone())
    c.igual(fila["punto_salida"], "Drake", "el punto queda confirmado")
    c.igual(fila["hora_salida_fija"], 1, "y la hora queda marcada como la del bote")

    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["10:00 a.m."],
            "el bote sale a las 10, la hora acordada, sin restar las dos horas")
    if sale:
        c.igual(sale[0]["hora_origen"], "la hora que dice la reserva",
                "y se dice de donde sale")
    conn.close()


def playa_agujitas_tambien_es_una_recogida(c):
    """«Playa Agujitas», «Punta Marenco» y «Copa del Árbol» YA se resuelven solas a Drake
    —ahí pasa su bote— asi que nunca llegan al panel de pendientes y nadie aprieta ningun
    boton. Tambien son recogidas: la hora escrita es la de la cita, no la de un vuelo.

    Lo nombro el lodge junto con el otro caso: «o que diga playa agujitas, o cualquier
    otro nombre de hotel y se designe drake, mantener el mismo horario indicado».
    """
    import pdf_parser as pp
    # La nota, leida como la lee el sistema.
    d = pp.leer_texto_de_reserva("Salida: Recogerlos en playa Agujitas 10:00 am\n")
    c.igual(d["punto_salida"], "Drake", "el punto sigue siendo Drake")
    c.igual(d["hora_salida_fija"], 1, "y la hora queda marcada como la de la recogida")
    c.igual(d["hora_vuelo_salida"], "10:00 a.m.", "con la hora que dice la nota")

    # Un vuelo de verdad por Drake NO se marca.
    v = pp.leer_texto_de_reserva("Salida: Via Drake RZ1118 a las 11:00 a.m.\n")
    c.igual(v["punto_salida"], "Drake", "el vuelo tambien da Drake")
    c.igual(v["hora_salida_fija"], 0, "pero ese no es una recogida")

    # Y de punta a punta: la corrida sale a las 10, no a las 8.
    limpiar()
    sale_dia = MANANA + datetime.timedelta(days=2)
    cargar([reserva("AGU1", "12", ddmmyy(MANANA), ddmmyy(sale_dia),
                    punto_salida="Drake", hora_salida_fija=1,
                    hora_vuelo_salida="10:00 a.m.")])
    conn = conexion()
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["10:00 a.m."],
            "el bote va a recogerlos a la hora acordada")
    conn.close()


def el_resumen_y_la_hoja_usan_la_misma_hora_que_transporte(c):
    """LO VOLVIO A REPORTAR EL LODGE: «sigue apareciendo en la previsualizacion del
    resumen las 2 horas antes».

    Y tenia razon: la correccion vivia en traslados.hora_de_traslado —que es la que usan
    Transporte y las corridas— pero el Resumen arma su propia consulta y no traia la
    marca de la recogida, asi que la regla no la veia y volvia a restar las dos horas.
    Dos pantallas de la misma operacion diciendo horas distintas es peor que una sola
    mal: nadie sabe cual ejecutar.
    """
    import main
    limpiar()
    sale_dia = MANANA + datetime.timedelta(days=2)
    cargar([reserva("RES1", "18", ddmmyy(MANANA), ddmmyy(sale_dia),
                    punto_salida_sin_confirmar="Aguila de Osa 10 am",
                    hora_vuelo_salida="10:00 a.m.")])
    main.confirmar_transporte("RES1", "salida", "Drake", user={"usuario": "pruebas"})

    d = main._datos_del_resumen(iso(sale_dia))
    detalles = [x for p in d["puntos"] for x in p["detalle"]
                if x["conf_no"] == "RES1"]
    c.igual(len(detalles), 1, "la salida sale en el resumen")
    if detalles:
        c.igual(detalles[0]["hora_traslado"], "10:00 a.m.",
                "con la hora acordada, no con dos horas menos")

    # Y la hoja que se imprime dice lo mismo que la pantalla.
    import hoja_dia
    conn = conexion()
    hoja = hoja_dia.definicion(conn, iso(sale_dia), d)
    conn.close()
    fila = next((f for f in hoja["filas"] if f["hab"] == "18"), None)
    c.cierto(fila is not None, "la habitacion esta en la hoja")
    if fila:
        c.igual(fila["horario"], "10:00 a.m.", "y la hoja imprime la misma hora")


def se_puede_decir_que_la_hora_escrita_es_la_del_bote(c):
    """EL CASO DE LA HAB 17: la nota dice «LLEVAR A DRAKE BAY BOUTIQUE HOTEL, SALEN
    11 AM» y la hoja ponia el bote a las 9:00.

    El texto nombra «Drake», asi que el punto se reconoce solo y nunca pasa por el panel
    de pendientes: no hay ningun boton que apretar y la marca de recogida no se pone. Y
    adivinarlo no se puede —esta medido en el endpoint: por palabras hay 2 falsos de 5,
    y por «sin numero de vuelo» se romperian 32 salidas que son vuelos de verdad—.

    Asi que lo dice quien lo sabe, desde la columna de Hora, y queda escrito.
    """
    import main
    limpiar()
    sale_dia = MANANA + datetime.timedelta(days=2)
    cargar([reserva("HOT1", "17", ddmmyy(MANANA), ddmmyy(sale_dia),
                    punto_salida="Drake", hora_vuelo_salida="11:00 a.m.")])

    conn = conexion()
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["9:00 a.m."],
            "de entrada se calcula del vuelo, como cualquier salida por Drake")
    conn.close()

    main.fijar_hora_del_bote("HOT1", "salida", True, user={"usuario": "pruebas"})

    conn = conexion()
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["11:00 a.m."],
            "marcada, el bote sale a las 11, que es lo acordado")
    conn.close()

    # Y la hoja del dia —donde el lodge lo vio— dice lo mismo.
    import hoja_dia
    d = main._datos_del_resumen(iso(sale_dia))
    conn = conexion()
    hoja = hoja_dia.definicion(conn, iso(sale_dia), d)
    conn.close()
    fila = next((f for f in hoja["filas"] if f["hab"] == "17"), None)
    c.cierto(fila and fila["horario"] == "11:00 a.m.",
             "y la hoja impresa tambien")

    # Reversible: si era un vuelo despues de todo, se vuelve a calcular.
    main.fijar_hora_del_bote("HOT1", "salida", False, user={"usuario": "pruebas"})
    conn = conexion()
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["9:00 a.m."], "y se puede deshacer")
    conn.close()


def el_vuelo_de_verdad_sigue_restando_dos_horas(c):
    """La contraparte, que es la que evita pasarse: si el punto ya venia reconocido en la
    reserva —«Via Drake RZ1118 11:00»— no hay ninguna recogida que respetar y la regla de
    las dos horas se aplica igual que siempre. Confundirlas dejaria a alguien en el lodge
    mientras su avion despega."""
    import main
    limpiar()
    sale_dia = MANANA + datetime.timedelta(days=2)
    cargar([reserva("VUE1", "07", ddmmyy(MANANA), ddmmyy(sale_dia),
                    punto_salida="Drake", vuelo_salida="RZ1118",
                    hora_vuelo_salida="11:00 a.m.")])
    # Aunque recepcion confirme el punto a mano, no habia nada pendiente que confirmar:
    # la reserva ya decia Drake.
    main.confirmar_transporte("VUE1", "salida", "Drake", user={"usuario": "pruebas"})

    conn = conexion()
    c.igual(dict(conn.execute(
        "SELECT hora_salida_fija h FROM reserva WHERE conf_no='VUE1'").fetchone())["h"],
        0, "no se marca como recogida")
    sale = [x for x in tr.corridas(conn, iso(sale_dia), iso(sale_dia))
            if x["tipo"] == "salida"]
    c.igual([x["hora"] for x in sale], ["9:00 a.m."],
            "y el bote sigue saliendo dos horas antes del vuelo")
    conn.close()


def una_recogida_no_se_junta_con_las_demas_salidas(c):
    """La regla de los 45 minutos existe porque la pista de Drake esta a la misma
    distancia para todos. Una cita en otro lodge no es eso: moverla es llegar tarde a
    una hora que alguien acordo por telefono."""
    c.igual(tr.horas_acordadas([
        ("2026-11-20", "salida", "Drake", "9:00 a.m.", False),
        ("2026-11-20", "salida", "Drake", "9:30 a.m.", True),
    ]), {}, "la recogida de las 9:30 no se adelanta a las 9:00")
    # Y tampoco arrastra a los demas: sale del racimo entera.
    c.igual(tr.horas_acordadas([
        ("2026-11-20", "salida", "Drake", "9:00 a.m.", True),
        ("2026-11-20", "salida", "Drake", "9:30 a.m.", False),
    ]), {}, "ni sirve de ancla para mover a otro")
    # Sin la marca, las dos se juntan como siempre.
    c.igual(tr.horas_acordadas([
        ("2026-11-20", "salida", "Drake", "9:00 a.m."),
        ("2026-11-20", "salida", "Drake", "9:30 a.m."),
    ]), {("2026-11-20", "salida", "Drake", "9:30 a.m."): "9:00 a.m."},
        "dos vuelos de verdad se siguen juntando")


def el_que_no_tiene_hora_no_se_esconde(c):
    """Drake sin hora de vuelo no se puede ubicar en ninguna corrida. Tiene que salir
    igual, marcado: es justo el que hay que resolver. Una lista que solo muestre a los
    que ya tienen hora esconde el trabajo que queda."""
    limpiar()
    cargar([reserva("F1", "01", ddmmyy(MANANA),
                    ddmmyy(MANANA + datetime.timedelta(days=2)),
                    punto_entrada="Drake")])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.igual(len(lista), 1, "aparece igual")
    if lista:
        c.igual(lista[0]["hora"], tr.SIN_HORA, "en la corrida sin hora")
        c.igual(lista[0]["hora_origen"], "falta la hora del vuelo", "diciendo que falta")


def una_reserva_cancelada_sale_de_su_corrida(c):
    """Sin esto se mandaria un bote por alguien que no viene."""
    limpiar()
    cargar([
        reserva("G1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe"),
        reserva("G2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Sierpe", estado="CANCELADA"),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    conn.close()
    c.igual(len(lista), 1, "queda una corrida")
    if lista:
        c.igual(lista[0]["pax"], 2, "con el pax de la que sigue viva, no de las dos")


# ---------------------------------------------------------------------------
# La asignacion
# ---------------------------------------------------------------------------

def se_asigna_guia_y_bote_a_una_corrida(c):
    limpiar()
    cargar([reserva("H1", "01", ddmmyy(MANANA),
                    ddmmyy(MANANA + datetime.timedelta(days=2)),
                    punto_entrada="Sierpe")])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    hora = lista[0]["hora"]
    c.igual(lista[0]["falta"], ["guía", "bote", "capitán"], "arranca sin nada asignado")

    guia = conn.execute("SELECT nombre FROM guia LIMIT 1").fetchone()["nombre"]
    bote = conn.execute(
        "SELECT nombre FROM bote WHERE gestionado_por_hotel = 1 LIMIT 1").fetchone()["nombre"]
    _, problema = tr.asignar(conn, iso(MANANA), "entrada", "Sierpe", hora,
                             guia=guia, bote=bote)
    c.igual(problema, None, "se guarda sin problema")

    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    c.igual(lista[0]["guia_nombre"], guia, "queda el guia")
    c.igual(lista[0]["bote_nombre"], bote, "y el bote")
    # Desde que los botes viven en Transporte la corrida tambien lleva capitan, asi
    # que guia + bote ya no la dejan completa: sigue faltando quien la maneje.
    c.igual(lista[0]["falta"], ["capitán"], "pero sigue faltando el capitan")
    conn.close()


def dejar_sin_asignar_es_distinto_de_no_mandar_el_dato(c):
    """Igual que en los tours: un parametro ausente no toca lo que habia, uno vacio
    borra la asignacion. Sin esa diferencia no hay forma de QUITAR un guia desde la
    pantalla, y el aviso de 'sin guia' busca NULL: un texto vacio se le escaparia."""
    limpiar()
    conn = conexion()
    guia = conn.execute("SELECT nombre FROM guia LIMIT 1").fetchone()["nombre"]
    bote = conn.execute(
        "SELECT nombre FROM bote WHERE gestionado_por_hotel = 1 LIMIT 1").fetchone()["nombre"]

    tr.asignar(conn, iso(MANANA), "entrada", "Sierpe", "08:00", guia=guia, bote=bote)
    # Solo el bote: el guia no se manda y tiene que quedarse.
    tr.asignar(conn, iso(MANANA), "entrada", "Sierpe", "08:00", bote="")
    fila = conn.execute(
        "SELECT guia_nombre, bote_nombre FROM traslado WHERE hora = '08:00'").fetchone()
    c.igual(fila["guia_nombre"], guia, "el guia que no se mando sigue puesto")
    c.igual(fila["bote_nombre"], None, "y el bote vacio quedo en NULL, no en ''")
    conn.close()


def no_se_asigna_a_un_punto_inventado(c):
    limpiar()
    conn = conexion()
    _, p1 = tr.asignar(conn, iso(MANANA), "entrada", "Puerto Jimenez", "08:00")
    c.cierto(p1, "un punto que no es Sierpe ni Drake se rechaza")
    _, p2 = tr.asignar(conn, iso(MANANA), "de paseo", "Sierpe", "08:00")
    c.cierto(p2, "una direccion que no es entrada ni salida se rechaza")
    _, p3 = tr.asignar(conn, "", "entrada", "Sierpe", "08:00")
    c.cierto(p3, "y sin fecha tampoco")
    c.igual(tr.normalizar_punto(" sIeRpE "), "Sierpe",
            "pero el punto se entiende como venga escrito")
    conn.close()


def cambiar_la_hora_del_vuelo_deja_la_corrida_sin_asignar(c):
    """LA regla que evita el peor error de todos.

    Si a un huesped le mueven el vuelo, su corrida cambia. Arrastrar la asignacion a la
    hora nueva —sin que nadie la confirme— es lo que deja a alguien esperando en la
    pista creyendo que lo van a buscar. La corrida nueva tiene que aparecer VACIA, para
    que se vea que hay que volver a decidir.
    """
    limpiar()
    cargar([reserva("I1", "01", ddmmyy(MANANA),
                    ddmmyy(MANANA + datetime.timedelta(days=2)),
                    punto_entrada="Drake", hora_vuelo_entrada="09:00")])
    conn = conexion()
    guia = conn.execute("SELECT nombre FROM guia LIMIT 1").fetchone()["nombre"]
    tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", guia=guia)

    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    c.igual(lista[0]["guia_nombre"], guia, "asignada a las 09:00")

    # Al huesped le mueven el vuelo
    conn.execute("UPDATE reserva SET hora_vuelo_entrada = '14:30' WHERE conf_no = 'I1'")
    conn.commit()

    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada"]
    c.igual(len(lista), 1, "sigue habiendo una sola corrida")
    if lista:
        c.igual(lista[0]["hora"], "14:30", "a la hora nueva")
        c.igual(lista[0]["guia_nombre"], None,
                "y SIN guia: hay que volver a decidir quien va")
        c.igual(lista[0]["falta"], ["guía", "bote", "capitán"], "marcada como que falta cubrirla")
    conn.close()


# ---------------------------------------------------------------------------
# Capacidad y choques
# ---------------------------------------------------------------------------

def se_avisa_si_no_cabe_la_gente_en_el_bote(c):
    limpiar()
    conn = conexion()
    bote = conn.execute(
        """SELECT nombre, capacidad_max FROM bote
           WHERE gestionado_por_hotel = 1 AND capacidad_max IS NOT NULL
           ORDER BY capacidad_max LIMIT 1""").fetchone()
    cap = bote["capacidad_max"]
    corrida = {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Sierpe",
               "hora": "08:00", "pax": cap + 3, "bote_nombre": bote["nombre"]}
    aviso = tr._aviso_capacidad(corrida, {bote["nombre"]: cap})
    c.cierto(aviso, "avisa que no cabe")
    c.cierto(aviso and str(cap + 3 - cap) in aviso,
             "y dice cuantos lugares faltan, no solo que no cabe")

    corrida["pax"] = cap
    c.igual(tr._aviso_capacidad(corrida, {bote["nombre"]: cap}), None,
            "justo a capacidad no se avisa")
    conn.close()


def un_bote_privado_no_tiene_tope(c):
    """El bote privado lo pone la agencia y el lodge no decide cuanta gente le cabe.
    Avisar ahi seria un aviso que nadie puede resolver, y los avisos que no se pueden
    resolver son los que ensenan a ignorar todos los demas."""
    limpiar()
    conn = conexion()
    caps = tr.capacidades_de_botes(conn)
    externos = [r["nombre"] for r in conn.execute(
        "SELECT nombre FROM bote WHERE gestionado_por_hotel = 0")]
    conn.close()
    for nombre in externos:
        c.cierto(nombre not in caps, f"{nombre} no entra en el control de capacidad")


def el_mismo_bote_puede_hacer_varios_viajes_al_dia(c):
    """Es lo normal por Drake. Marcarlo como conflicto llenaria la pantalla de avisos
    falsos, y con avisos falsos se dejan de leer los verdaderos."""
    limpiar()
    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "09:00",
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "14:30",
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
    ]
    c.igual(tr.conflictos(lista), [], "dos viajes a horas distintas no chocan")


def el_mismo_bote_no_puede_estar_en_dos_lados_a_la_vez(c):
    limpiar()
    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "09:00",
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
        {"fecha": iso(MANANA), "tipo": "salida", "punto": "Sierpe", "hora": "09:00",
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
    ]
    avisos = tr.conflictos(lista)
    c.igual(len(avisos), 2, "choca el guia y choca el bote")
    c.cierto(any("Luis" in a for a in avisos), "y se dice quien")
    c.cierto(any("Sierpe" in a and "Drake" in a for a in avisos),
             "y entre que dos traslados")


def los_externos_se_pueden_repetir(c):
    """'EXTERNO' no es una persona: es 'lo pone alguien de afuera'."""
    limpiar()
    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "09:00",
         "guia_nombre": "EXTERNO", "bote_nombre": "PRIVADO"},
        {"fecha": iso(MANANA), "tipo": "salida", "punto": "Sierpe", "hora": "09:00",
         "guia_nombre": "EXTERNO", "bote_nombre": "PRIVADO"},
    ]
    c.igual(tr.conflictos(lista), [], "externo y privado no cuentan como choque")


def la_misma_hora_escrita_distinto_es_la_misma_hora(c):
    """Las horas llegan en DOS formatos: '09:00' del PDF, y '11:30 a.m.' de los horarios
    fijos del lodge. Comparando los textos tal cual, un guia en Sierpe a las '9:00 a.m.'
    y en Drake a las '09:00' no salia como choque — y es el mismo momento. Nadie puede
    estar en los dos lugares, y el que se quede sin guia es un huesped en un muelle."""
    limpiar()
    c.igual(tr.minutos_de("09:00"), 540, "09:00 son 540 minutos")
    c.igual(tr.minutos_de("9:00 a.m."), 540, "y 9:00 a.m. tambien")
    c.igual(tr.minutos_de("11:30 a.m."), 690, "11:30 a.m.")
    c.igual(tr.minutos_de("1:00 p.m."), 780, "1:00 p.m. es la una de la tarde")
    c.igual(tr.minutos_de("12:00 a.m."), 0, "las doce de la noche son las cero")
    c.igual(tr.minutos_de("12:30 p.m."), 750, "y 12:30 p.m. es el mediodia")
    c.igual(tr.minutos_de(""), None, "sin hora no hay minutos")
    c.igual(tr.minutos_de("a la tarde"), None, "ni con un texto que no es hora")
    c.igual(tr.minutos_de("25:00"), None, "ni con una hora imposible")

    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "09:00",
         "guia_nombre": "Luis", "bote_nombre": None},
        {"fecha": iso(MANANA), "tipo": "salida", "punto": "Sierpe", "hora": "9:00 a.m.",
         "guia_nombre": "Luis", "bote_nombre": None},
    ]
    avisos = tr.conflictos(lista)
    c.igual(len(avisos), 1, "se detecta el choque aunque la hora este escrita distinto")


def las_corridas_salen_ordenadas_por_hora_real(c):
    """Ordenadas como texto, '9:00 a.m.' cae despues de '14:30' y la lista del dia
    quedaria en un orden que no es el del reloj."""
    limpiar()
    cargar([
        reserva("J1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="14:30"),
        reserva("J2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
    ])
    conn = conexion()
    lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
             if x["tipo"] == "entrada" and x["punto"] == "Drake"]
    conn.close()
    c.igual([x["hora"] for x in lista], ["09:00", "14:30"], "primero la de las 9")


def sin_hora_no_se_inventan_choques(c):
    """Dos corridas sin hora no se pueden declarar simultaneas: no se sabe."""
    limpiar()
    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": tr.SIN_HORA,
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
        {"fecha": iso(MANANA), "tipo": "salida", "punto": "Sierpe", "hora": tr.SIN_HORA,
         "guia_nombre": "Luis", "bote_nombre": "Osa I"},
    ]
    c.igual(tr.conflictos(lista), [], "sin hora no se afirma que choquen")


def el_resumen_cuenta_lo_que_falta_cubrir(c):
    limpiar()
    lista = [
        {"fecha": iso(MANANA), "tipo": "entrada", "punto": "Drake", "hora": "09:00",
         "guia_nombre": "Luis", "bote_nombre": None, "pax": 4},
        {"fecha": iso(MANANA), "tipo": "salida", "punto": "Sierpe", "hora": tr.SIN_HORA,
         "guia_nombre": None, "bote_nombre": None, "pax": 2},
    ]
    r = tr.resumen(lista)
    c.igual(r["corridas"], 2, "dos corridas")
    c.igual(r["pax"], 6, "seis pax")
    c.igual(r["sin_guia"], 1, "una sin guia")
    c.igual(r["sin_bote"], 2, "dos sin bote")
    c.igual(r["sin_hora"], 1, "y una sin hora")


def se_asigna_capitan_y_ayudante_a_una_corrida(c):
    """Lo pidio el lodge: los botes se coordinan desde Transporte, con capitan y
    ayudante. Los dos salen del MISMO catalogo: en el lodge la misma persona es capitan
    un dia y ayudante otro, segun con quien le toque el bote."""
    conn = base_limpia()
    r = dict(reserva(710001, "01", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=3)), adl=2),
             punto_entrada="Sierpe")
    cargar([r], vistas=[r])

    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(len(lista), 1, "hay una corrida")
    k = lista[0]

    ok, problema = tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"],
                              capitan="WILL", ayudante="JUNIOR")
    c.igual(problema, None, "se asignan los dos")

    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(lista[0]["capitan_nombre"], "WILL", "queda el capitan")
    c.igual(lista[0]["ayudante_nombre"], "JUNIOR", "y el ayudante")

    # Dejar uno en «Sin asignar» lo borra, sin tocar el otro.
    tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"], ayudante="")
    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(lista[0]["ayudante_nombre"], None, "se puede quitar el ayudante")
    c.igual(lista[0]["capitan_nombre"], "WILL", "y el capitan sigue puesto")
    conn.close()


def nadie_va_de_capitan_y_de_ayudante_a_la_vez(c):
    """Una corrida con la misma persona en los dos puestos tiene UNA persona, no dos, y
    en el muelle faltaria alguien.

    EL CASO QUE IMPORTA es el segundo: los dos selectores se cambian por separado, asi
    que poner de ayudante a quien ya era capitan llega al servidor con el capitan
    AUSENTE. Mirando solo lo que llega se dejaria pasar; hay que mirar lo que va a
    quedar guardado."""
    conn = base_limpia()
    r = dict(reserva(710002, "02", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=3)), adl=2),
             punto_entrada="Sierpe")
    cargar([r], vistas=[r])
    k = tr.corridas(conn, iso(HOY), iso(HOY))[0]

    ok, problema = tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"],
                              capitan="WILL", ayudante="WILL")
    c.cierto(problema is not None, "no se deja poner a la misma persona dos veces")
    c.cierto("WILL" in (problema or ""), "y el aviso dice quien es")

    # Y por separado, que es como pasa de verdad en la pantalla.
    tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"], capitan="NERYS")
    ok, problema = tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"],
                              ayudante="NERYS")
    c.cierto(problema is not None,
             "tampoco cambiando solo el ayudante sobre un capitan ya puesto")

    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(lista[0]["capitan_nombre"], "NERYS", "el capitan no se toco")
    c.igual(lista[0]["ayudante_nombre"], None, "y el ayudante quedo sin poner")
    conn.close()


def sin_capitan_se_cuenta_pero_sin_ayudante_no(c):
    """No todas las corridas llevan ayudante —un bote chico con dos pasajeros va solo con
    su capitan— asi que contarlo como faltante pintaria de amarillo media pantalla todos
    los dias y el aviso dejaria de significar algo."""
    conn = base_limpia()
    r = dict(reserva(710003, "03", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=3)), adl=2),
             punto_entrada="Sierpe")
    cargar([r], vistas=[r])

    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(tr.resumen(lista)["sin_capitan"], 1, "sin capitan se cuenta")
    c.cierto("capitán" in lista[0]["falta"], "y sale en lo que falta")
    c.igual("ayudante" in lista[0]["falta"], False, "el ayudante NO se cuenta")

    k = lista[0]
    tr.asignar(conn, k["fecha"], k["tipo"], k["punto"], k["hora"], capitan="DYLAN")
    lista = tr.corridas(conn, iso(HOY), iso(HOY))
    c.igual(tr.resumen(lista)["sin_capitan"], 0, "y deja de contarse al ponerlo")
    conn.close()


def los_capitanes_del_lodge_estan_en_el_catalogo(c):
    """Los cinco que dio el lodge. Si el catalogo llegara vacio, los selectores de
    Transporte saldrian sin nadie y no se podria asignar a ninguno."""
    conn = base_limpia()
    nombres = sorted(x["nombre"] for x in conn.execute(
        "SELECT nombre FROM capitan WHERE activo = 1"))
    c.igual(nombres, ["DYLAN", "EZEQUIEL", "JUNIOR", "NERYS", "WILL"],
            "estan los cinco capitanes")
    conn.close()


# ---------------------------------------------------------------------------
# Los tours que van en bote
# ---------------------------------------------------------------------------
#
# El lodge los mando a Transporte: «se asignan en la parte de transportes, lo que son
# tours acuaticos que necesitan bote». Son un viaje de bote igual que una corrida de
# muelle, y verlos en dos pantallas distintas era justo lo que hacia que un bote
# apareciera comprometido dos veces el mismo dia.

def _con_tour(conf_no, tour, dia=2, adl=2, **extra):
    """Una reserva que llega el 01-01-26 y lleva UN tour el dia 'dia' de la estadia."""
    return reserva(conf_no, "07", "01-01-26", "06-01-26", adl=adl,
                   operacion=[{"dia": dia, "tour": tour}], **extra)


def solo_los_tours_que_llevan_bote_salen_en_transporte(c):
    """Una caminata no ocupa bote. Si saliera en la lista habria que ponerle uno —o
    dejarla en rojo para siempre— y el aviso de «sin bote» dejaria de significar nada."""
    limpiar()
    cargar([_con_tour("800001", "MANGLAR"),          # requiere_bote = 1
            _con_tour("800002", "CLARO")])           # requiere_bote = 0
    conn = conexion()
    fechas = [f["fecha"] for f in conn.execute(
        "SELECT DISTINCT fecha FROM tour_asignado ORDER BY fecha")]
    lista = tr.salidas_de_tour(conn, min(fechas), max(fechas))
    codigos = sorted(t["tour_codigo"] for t in lista)
    c.igual(codigos, ["MANGLAR"], "solo el tour que lleva bote")
    c.igual(lista[0]["pax"], 2, "con su pax")
    c.igual(lista[0]["falta"], ["guía", "bote", "capitán"],
            "y arranca sin nadie puesto")
    conn.close()


def el_tour_se_agrupa_por_fecha_tour_y_grupo(c):
    """Dos habitaciones en el mismo tour son UNA salida, no dos: suben al mismo bote.

    Si se contaran por separado, la pantalla pediria dos botes para cuatro personas y el
    aviso de capacidad miraria media salida cada vez."""
    limpiar()
    cargar([_con_tour("800010", "MANGLAR"), _con_tour("800011", "MANGLAR")])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(len(lista), 1, "las dos habitaciones son una sola salida")
    c.igual(lista[0]["pax"], 4, "con el pax sumado")
    c.igual(len(lista[0]["habitaciones"]), 2, "y las dos habitaciones adentro")

    # Partir el tour en dos grupos SI son dos salidas: es justo para lo que sirve el
    # grupo, y cada uno lleva su propio bote.
    conn.execute("UPDATE tour_asignado SET grupo_operativo = 'B' WHERE conf_no = ?",
                 ("800011",))
    conn.commit()
    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(len(lista), 2, "partido en dos grupos son dos salidas")
    c.igual(sorted(t["grupo"] for t in lista), ["A", "B"], "una por grupo")
    conn.close()


def el_bote_se_le_pone_al_grupo_entero(c):
    """Todo el grupo sube al mismo bote. Dejar una reserva del grupo con otro bote seria
    gente del mismo tour esperando en dos muelles."""
    limpiar()
    cargar([_con_tour("800020", "MANGLAR"), _con_tour("800021", "MANGLAR")])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    bote = conn.execute(
        "SELECT nombre FROM bote WHERE gestionado_por_hotel = 1 LIMIT 1").fetchone()["nombre"]

    cuantas, problema = tr.asignar_tour(conn, fecha, "MANGLAR", "A",
                                        bote=bote, capitan="WILL", ayudante="DYLAN")
    c.igual(problema, None, "se guarda sin problema")
    c.igual(cuantas, 2, "y toca las dos reservas del grupo")

    puestos = [dict(f) for f in conn.execute(
        "SELECT bote_nombre, capitan_nombre, ayudante_nombre FROM tour_asignado")]
    c.igual([p["bote_nombre"] for p in puestos], [bote, bote], "las dos con el bote")
    c.igual([p["capitan_nombre"] for p in puestos], ["WILL", "WILL"], "y el capitan")

    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(lista[0]["falta"], ["guía"], "ya solo falta el guia, que se pone en la Agenda")
    conn.close()


def el_guia_del_tour_no_se_toca_desde_transporte(c):
    """El guia se elige en la Agenda. Si esta ruta lo pisara, asignar un bote borraria
    el guia que recepcion acababa de poner, y nadie se enteraria hasta el dia del tour."""
    limpiar()
    cargar([_con_tour("800030", "MANGLAR")])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    guia = conn.execute("SELECT nombre FROM guia LIMIT 1").fetchone()["nombre"]
    conn.execute("UPDATE tour_asignado SET guia_nombre = ?", (guia,))
    conn.commit()

    tr.asignar_tour(conn, fecha, "MANGLAR", "A", bote="TIBURON")
    c.igual(conn.execute("SELECT guia_nombre FROM tour_asignado").fetchone()[0], guia,
            "el guia sigue donde estaba")
    c.igual(tr.salidas_de_tour(conn, fecha, fecha)[0]["guia_nombre"], guia,
            "y Transporte lo enseña")
    conn.close()


def nadie_va_de_capitan_y_de_ayudante_en_la_misma_salida_de_tour(c):
    """La misma regla que en una corrida de muelle, y por la misma razon: los dos
    selectores se cambian por separado, asi que poner de ayudante a quien ya era capitan
    llega aqui con el capitan AUSENTE."""
    limpiar()
    cargar([_con_tour("800040", "MANGLAR")])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]

    _, problema = tr.asignar_tour(conn, fecha, "MANGLAR", "A",
                                  capitan="NERYS", ayudante="NERYS")
    c.cierto(problema is not None, "no se deja poner a la misma persona dos veces")

    tr.asignar_tour(conn, fecha, "MANGLAR", "A", capitan="NERYS")
    _, problema = tr.asignar_tour(conn, fecha, "MANGLAR", "A", ayudante="NERYS")
    c.cierto(problema is not None,
             "tampoco cambiando solo el ayudante sobre un capitan ya puesto")
    c.igual(conn.execute("SELECT ayudante_nombre FROM tour_asignado").fetchone()[0], None,
            "y el ayudante quedo sin poner")
    conn.close()


def un_tour_de_una_reserva_cancelada_no_pide_bote(c):
    """Lo mismo que ya valia para las corridas de muelle: una cancelada no viaja, y
    pedirle bote es mandar a alguien al muelle a esperar a quien no viene."""
    limpiar()
    cargar([_con_tour("800050", "MANGLAR")])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    c.igual(len(tr.salidas_de_tour(conn, fecha, fecha)), 1, "viva, pide bote")

    conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = ?",
                 ("800050",))
    conn.commit()
    c.igual(len(tr.salidas_de_tour(conn, fecha, fecha)), 0, "cancelada, no")
    conn.close()


# ---------------------------------------------------------------------------
# La modalidad privada
# ---------------------------------------------------------------------------
#
# Lo pidio el lodge: «los tours que vienen declarados como privados... requieren guia
# separado o bote separado si corresponde, y que no se sume de manera automatica con los
# tours normales sino en una casilla resumen aparte».
#
# Es la razon de ser del producto: el huesped paga por NO compartir. Si el sistema los
# junta, se manda un bote donde hacen falta dos y alguien se queda en el muelle.

def _priv(conf_no, tour, dia=2, adl=2, privado=True):
    """Una reserva con UN tour en la modalidad que se pida."""
    return reserva(conf_no, "07", "01-01-26", "06-01-26", adl=adl,
                   operacion=[{"dia": dia, "tour": tour, "privado": privado}])


def la_modalidad_privada_llega_a_la_base(c):
    """Opera la manda pegada al codigo («PRV-PNC») y hasta ahora se perdia por el camino:
    opera_mapeo la leia, el importador no la copiaba y el cargador no la guardaba. El tour
    privado entraba a la agenda igual que uno compartido y nadie se enteraba."""
    limpiar()
    cargar([_priv("810001", "MANGLAR", privado=True),
            _priv("810002", "MANGLAR", privado=False)])
    conn = conexion()
    puestos = {f["conf_no"]: f["es_privado"] for f in conn.execute(
        "SELECT conf_no, es_privado FROM tour_asignado")}
    c.igual(puestos.get("810001"), 1, "el privado queda marcado")
    c.igual(puestos.get("810002"), 0, "y el compartido no")
    conn.close()


def el_privado_y_el_compartido_son_dos_salidas(c):
    """LO MAS IMPORTANTE. Mismo tour, mismo dia, misma hora: si se juntaran, Transporte
    enseñaria una sola corrida, se le asignaria un bote y el otro grupo no tendria
    ninguno."""
    limpiar()
    cargar([_priv("810010", "MANGLAR", privado=True),
            _priv("810011", "MANGLAR", privado=False)])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(len(lista), 2, "son dos salidas, no una")
    c.igual(sorted(t["privado"] for t in lista), [False, True], "una de cada modalidad")
    c.igual([t["pax"] for t in lista], [2, 2], "y el pax NO se suma entre ellas")
    conn.close()


def dos_habitaciones_ligadas_en_un_privado_no_son_un_choque(c):
    """LO REPORTO EL LODGE: «el guia PABLO esta asignado a dos salidas que coinciden el
    2026-11-19: PNC privado (07:00) y PNC privado (07:00)… las habitaciones estan ligadas
    y si se permite el privado de esta forma».

    Una familia en dos cuartos contrata UN privado: un guia, un bote, una salida. El
    detector tomaba cada habitacion como una salida aparte —la modalidad privada era por
    reserva— asi que inventaba un choque cada vez. Un aviso que sale siempre se deja de
    mirar, y entonces tampoco se mira el que si importaba.
    """
    import validations
    limpiar()
    # Las dos ligadas por el mismo codigo de bloque, que es como viajan juntas.
    a = reserva("820001", "07", "01-01-26", "06-01-26", adl=2, block_code="FAMILIA1",
                operacion=[{"dia": 2, "tour": "PNC", "privado": True}])
    b = reserva("820002", "08", "01-01-26", "06-01-26", adl=2, block_code="FAMILIA1",
                operacion=[{"dia": 2, "tour": "PNC", "privado": True}])
    cargar([a, b])
    conn = conexion()
    conn.execute("INSERT OR IGNORE INTO guia (nombre) VALUES ('PABLO')")
    conn.execute("UPDATE tour_asignado SET guia_nombre = 'PABLO'")
    conn.commit()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    conn.close()

    choques = validations.detectar_conflictos_asignacion(fecha)
    c.igual(choques, [], "las dos habitaciones ligadas son UNA salida privada")


def el_guia_de_una_habitacion_se_le_pone_a_las_que_viajan_con_ella(c):
    """LO PIDIO EL LODGE: «cuando sea un grupo o reservas ligadas, si se le asigna a una
    reserva de ese grupo un guia, que de forma automatica se le asigne a las demas el
    mismo guia».

    Es lo que pasa en la realidad —una familia en dos cuartos sale con un guia— y habia
    que ponerlo cuarto por cuarto, con el riesgo de que uno se quedara sin nadie y no se
    notara hasta el muelle.
    """
    import main
    limpiar()
    a = reserva("830001", "07", "01-01-26", "06-01-26", adl=2, block_code="FAMILIA1",
                operacion=[{"dia": 2, "tour": "PNC"}])
    b = reserva("830002", "08", "01-01-26", "06-01-26", adl=2, block_code="FAMILIA1",
                operacion=[{"dia": 2, "tour": "PNC"}])
    sola = reserva("830003", "09", "01-01-26", "06-01-26", adl=2,
                   operacion=[{"dia": 2, "tour": "PNC"}])
    cargar([a, b, sola])
    conn = conexion()
    conn.execute("INSERT OR IGNORE INTO guia (nombre) VALUES ('PABLO')")
    conn.commit()
    suyo = conn.execute(
        "SELECT id FROM tour_asignado WHERE conf_no='830001'").fetchone()["id"]
    conn.close()

    d = main.asignar_guia_bote(suyo, guia="PABLO", user={"usuario": "pruebas"})

    conn = conexion()
    puestos = {f["conf_no"]: f["guia_nombre"] for f in conn.execute(
        "SELECT conf_no, guia_nombre FROM tour_asignado")}
    c.igual(puestos.get("830002"), "PABLO", "la otra habitacion del grupo lo recibe")
    c.igual(puestos.get("830003"), None, "la que viaja sola NO: no va con ellos")
    c.igual([x["room_no"] for x in d.get("grupo", [])], ["08"],
            "y la pantalla puede decir a quien mas se le puso")
    conn.close()


def si_el_grupo_no_cabe_con_un_guia_no_se_le_extiende(c):
    """LA EXCEPCION, que tambien la puso el lodge: «excepto que sobrepase el limite del
    tour y se deba asignar otros guias y dividir en grupos». Si el grupo entero no cabe,
    extenderle el guia a todos seria dar por cubierto lo que no lo esta."""
    import main
    limpiar()
    # NW lleva 4 por guia: tres habitaciones de 2 son 6.
    lote = [reserva(f"83001{i}", f"{10 + i:02d}", "01-01-26", "06-01-26", adl=2,
                    block_code="GRANDE", operacion=[{"dia": 2, "tour": "NW"}])
            for i in range(3)]
    cargar(lote)
    conn = conexion()
    conn.execute("INSERT OR IGNORE INTO guia (nombre) VALUES ('PABLO')")
    conn.commit()
    suyo = conn.execute(
        "SELECT id FROM tour_asignado WHERE conf_no='830010'").fetchone()["id"]
    conn.close()

    d = main.asignar_guia_bote(suyo, guia="PABLO", user={"usuario": "pruebas"})

    conn = conexion()
    con_guia = [f["conf_no"] for f in conn.execute(
        "SELECT conf_no, guia_nombre FROM tour_asignado WHERE guia_nombre = 'PABLO'")]
    c.igual(con_guia, ["830010"], "el guia se queda solo en la habitacion que se toco")
    c.cierto(any("dividir" in a for a in d.get("alertas", [])),
             "y se avisa que hay que dividir la salida en grupos")
    conn.close()


def dos_privados_de_huespedes_distintos_si_chocan(c):
    """La contraparte: dos familias SIN relacion con el mismo guia a la misma hora son
    dos salidas de verdad, y ahi el aviso tiene que seguir saliendo."""
    import validations
    limpiar()
    a = reserva("820010", "07", "01-01-26", "06-01-26", adl=2, block_code="FAMILIA1",
                operacion=[{"dia": 2, "tour": "PNC", "privado": True}])
    b = reserva("820011", "08", "01-01-26", "06-01-26", adl=2, block_code="OTRA",
                operacion=[{"dia": 2, "tour": "PNC", "privado": True}])
    cargar([a, b])
    conn = conexion()
    conn.execute("INSERT OR IGNORE INTO guia (nombre) VALUES ('PABLO')")
    conn.execute("UPDATE tour_asignado SET guia_nombre = 'PABLO'")
    conn.commit()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    conn.close()

    choques = validations.detectar_conflictos_asignacion(fecha)
    c.igual(len(choques), 1, "dos privados de huespedes distintos si chocan")
    if choques:
        c.cierto("PABLO" in choques[0]["mensaje"], "y el aviso nombra al guia")


def el_bote_del_privado_no_se_le_pone_al_compartido(c):
    """Si la modalidad no entrara en la llave del guardado, poner el bote de uno se lo
    pondria al otro — justo lo que el huesped pago por evitar."""
    limpiar()
    cargar([_priv("810020", "MANGLAR", privado=True),
            _priv("810021", "MANGLAR", privado=False)])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]

    cuantas, problema = tr.asignar_tour(conn, fecha, "MANGLAR", "A",
                                        bote="TIBURON", privado=True)
    c.igual(problema, None, "se guarda sin problema")
    c.igual(cuantas, 1, "y toca SOLO la reserva privada")

    puestos = {f["conf_no"]: f["bote_nombre"] for f in conn.execute(
        "SELECT conf_no, bote_nombre FROM tour_asignado")}
    c.igual(puestos.get("810020"), "TIBURON", "el privado lleva el bote")
    c.igual(puestos.get("810021"), None, "y el compartido sigue sin bote")
    conn.close()


def la_capacidad_no_suma_el_privado_con_el_compartido(c):
    """El aviso de «no cabe» tiene que contar la salida de verdad. Sumando las dos
    modalidades inventaria un sobrecupo que no existe —o, peor, taparia uno que si—."""
    import validations
    limpiar()
    # MANGLAR admite 7 por guia. Cuatro privados y cuatro compartidos son 8 sumados,
    # pero cuatro y cuatro por separado: ninguna salida pasa del tope.
    cargar([_priv("810030", "MANGLAR", privado=True, adl=4),
            _priv("810031", "MANGLAR", privado=False, adl=4)])
    conn = conexion()
    uno = conn.execute(
        "SELECT id FROM tour_asignado WHERE conf_no = '810030'").fetchone()["id"]
    conn.close()
    avisos = validations.validar_tour_asignado(uno)
    c.igual([a for a in avisos if "guía" in a or "guia" in a], [],
            "no se avisa de un sobrecupo que no existe")

    # Y que el aviso SIGUE saliendo cuando el sobrecupo es de verdad. Una prueba que solo
    # comprueba el silencio no distingue «bien contado» de «dejo de contar».
    #
    # Tiene que ser UNA sola reserva privada que no cabe en un guia, no dos sumadas: dos
    # privadas del mismo dia son dos salidas con dos guias, y sumarlas seria el error que
    # la mitad de arriba acaba de descartar.
    limpiar()
    cargar([_priv("810032", "MANGLAR", privado=True, adl=8)])
    conn = conexion()
    uno = conn.execute(
        "SELECT id FROM tour_asignado WHERE conf_no = '810032'").fetchone()["id"]
    conn.close()
    avisos = validations.validar_tour_asignado(uno)
    c.cierto(any("máximo por guía" in a for a in avisos),
             "ocho en una sola salida privada si pasan del tope de un guia")
    c.cierto(any("privado" in a for a in avisos),
             "y el aviso dice que es la salida privada")


def dos_privados_del_mismo_dia_no_van_en_el_mismo_bote(c):
    """Privado quiere decir SIN NADIE MAS. Dos reservas distintas que compran el mismo
    tour privado el mismo dia son dos salidas, no una.

    No es un caso inventado: el 19 de noviembre de 2026, en los datos reales del lodge,
    el PNC privado son la habitacion 12 y la 11 —dos familias que no se conocen—. Con la
    modalidad sola en la llave se juntaban en una salida de 6 pax y se les asignaba UN
    bote, que es exactamente lo que pagaron por evitar."""
    limpiar()
    cargar([_priv("810050", "MANGLAR", privado=True),
            _priv("810051", "MANGLAR", privado=True)])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(len(lista), 2, "son dos salidas privadas, no una")
    c.igual([t["pax"] for t in lista], [2, 2], "y el pax no se suma entre ellas")
    c.igual(sorted(t["conf_no"] for t in lista), ["810050", "810051"],
            "cada una dice de que reserva es")

    # Y el bote de una no se le pone a la otra.
    cuantas, problema = tr.asignar_tour(conn, fecha, "MANGLAR", "A", bote="TIBURON",
                                        privado=True, conf_no="810050")
    c.igual(problema, None, "se guarda sin problema")
    c.igual(cuantas, 1, "y toca una sola reserva")
    puestos = {f["conf_no"]: f["bote_nombre"] for f in conn.execute(
        "SELECT conf_no, bote_nombre FROM tour_asignado")}
    c.igual(puestos.get("810050"), "TIBURON", "la que se eligio lleva el bote")
    c.igual(puestos.get("810051"), None, "la otra privada sigue sin bote")
    conn.close()


def dos_compartidos_del_mismo_dia_SI_van_juntos(c):
    """La otra mitad, que es la que evita pasarse de listo: lo compartido se sigue
    juntando. Si la reserva entrara en la llave tambien para los compartidos, cada
    habitacion pediria su propio bote y el lodge mandaria cinco botes medio vacios."""
    limpiar()
    cargar([_priv("810060", "MANGLAR", privado=False),
            _priv("810061", "MANGLAR", privado=False)])
    conn = conexion()
    fecha = conn.execute("SELECT fecha FROM tour_asignado LIMIT 1").fetchone()["fecha"]
    lista = tr.salidas_de_tour(conn, fecha, fecha)
    c.igual(len(lista), 1, "las dos habitaciones comparten una sola salida")
    c.igual(lista[0]["pax"], 4, "con el pax sumado")
    c.igual(lista[0]["conf_no"], None, "y sin reserva propia: es de todas")
    conn.close()


def la_pesca_es_privada_aunque_llegue_por_la_nota(c):
    """El comunicado del lodge: la pesca deportiva «se comercializa unicamente en
    modalidad privada».

    opera_paquetes ya lo sabia, pero solo servia al leer un PAQUETE. Un tour que entra
    por la NOTA del itinerario —«dia 3: PESCA»— no trae modalidad, y asi entraron las dos
    salidas de pesca que tiene el lodge cargadas: como compartidas. En la hoja del dia se
    veia una salida abierta donde hay un charter de una sola familia."""
    limpiar()
    cargar([reserva("810070", "07", "01-01-26", "06-01-26",
                    operacion=[{"dia": 2, "tour": "PESCA"}])])
    conn = conexion()
    fila = conn.execute("SELECT tour_codigo, es_privado FROM tour_asignado").fetchone()
    c.igual(fila["tour_codigo"], "PESCA", "entra como pesca")
    c.igual(fila["es_privado"], 1, "y privada, aunque la nota no lo dijera")
    conn.close()

    # Y la contraparte: un tour que SI se vende compartido no se marca solo. Marcar de
    # mas parte en dos salidas lo que es una, y pide un guia por habitacion.
    limpiar()
    cargar([reserva("810071", "07", "01-01-26", "06-01-26",
                    operacion=[{"dia": 2, "tour": "SIRENA"}])])
    conn = conexion()
    c.igual(conn.execute("SELECT es_privado FROM tour_asignado").fetchone()[0], 0,
            "pero una SIRENA por la nota no se marca sola: tambien se vende compartida")
    conn.close()


# Los que el lodge nombro uno por uno: «cuando sean tours terrestres (CABALGATA, CLARO,
# CLW, GTT, HDA, NGW, NW, PAJAREO, PARED, PNC, PNC PRIVADO, PRV-SIR, TREENET) no solicite
# bote o capitan ya que no necesita, y en el modulo de transporte no aparezcan estos
# tours ya que no necesitan transporte».
#
# PARED no es un codigo del catalogo: es como se le dice de palabra a CLW, la pared de
# escalada. Entra como alias, no como tour nuevo.
# PRV-SIR tampoco: es el codigo de Opera del Sirena privado, que se guarda como SIRENA
# con la marca de privado. Queda fuera de esta lista a proposito — ver el comentario de
# TOURS_QUE_VAN_POR_TIERRA.
# GTT TAMPOCO, desde que el lodge confirmo que es el MISMO tour que CLARO: ya no es un
# codigo del catalogo, entra como alias y la salida se guarda como CLARO. Que CLARO no
# pida bote es lo que cubre el caso; que GTT siga sin pedirlo se comprueba abajo, leyendo
# lo que de verdad importa — que escribirlo acabe en un tour terrestre.
TERRESTRES = ["CABALGATA", "CLARO", "CLW", "HDA", "NGW", "NW", "PAJAREO",
              "PNC", "PNC PRIVADO", "TREENET"]


def los_tours_terrestres_no_piden_bote(c):
    """Lo que el lodge nombro uno por uno. El que mas pesa es PNC: es el tour mas comun
    —137 salidas cargadas— y pedia bote, capitan y ayudante todos los dias."""
    conn = base_limpia()
    piden = {r["codigo"]: r["requiere_bote"] for r in conn.execute(
        "SELECT codigo, requiere_bote FROM tour_catalogo")}
    for codigo in TERRESTRES:
        c.igual(piden.get(codigo), 0, f"{codigo} no pide bote")
    # Y la contraparte, que es la que evita pasarse: los que SI van en bote siguen
    # pidiendolo. Una lista que apaga todo no se distingue de una bien hecha.
    for codigo in ("SNORKEL", "BUCEO", "MANGLAR", "BALLENAS", "PESCA"):
        c.igual(piden.get(codigo), 1, f"{codigo} sigue pidiendo bote")
    conn.close()


def la_base_ya_instalada_tambien_se_corrige(c):
    """EL CAMINO DE PRODUCCION, que es el unico que importa aqui.

    Cambiar la tupla del catalogo solo sirve para una base NUEVA: el sembrado es un
    INSERT OR IGNORE, asi que en la base del lodge —que ya tiene PNC con bote— no cambia
    nada. La correccion la hace _corregir_tours_por_tierra al arrancar.

    Y corre UNA SOLA VEZ: el catalogo se edita desde la pantalla, asi que si corriera en
    cada arranque, el dia que alguien marcara un tour como de bote a proposito el sistema
    se lo desharia solo al reiniciar."""
    import init_db
    conn = base_limpia()
    # Se simula la base instalada: PNC con bote y sin la marca de correccion.
    conn.execute("UPDATE tour_catalogo SET requiere_bote = 1 "
                 "WHERE codigo IN ('PNC','PNC PRIVADO')")
    conn.execute("DELETE FROM sistema_meta WHERE clave = ?", (init_db._MARCA_TIERRA,))
    conn.commit()

    init_db._corregir_tours_por_tierra(conn)
    piden = {r["codigo"]: r["requiere_bote"] for r in conn.execute(
        "SELECT codigo, requiere_bote FROM tour_catalogo")}
    c.igual(piden.get("PNC"), 0, "la base instalada queda corregida")
    c.igual(piden.get("PNC PRIVADO"), 0, "la version privada tambien")

    # Y si el lodge lo vuelve a poner a mano, no se le deshace al reiniciar.
    conn.execute("UPDATE tour_catalogo SET requiere_bote = 1 WHERE codigo = 'PNC'")
    conn.commit()
    init_db._corregir_tours_por_tierra(conn)
    c.igual(conn.execute(
        "SELECT requiere_bote FROM tour_catalogo WHERE codigo = 'PNC'").fetchone()[0], 1,
        "lo que el lodge cambie a mano se respeta")
    conn.close()


def un_tour_terrestre_no_sale_en_transporte(c):
    """Transporte es la pantalla de lo que se mueve en bote. Una caminata ahi es una
    fila que nunca se va a poder cerrar: no hay bote que asignarle."""
    limpiar()
    cargar([_con_tour("810080", "PNC"),          # terrestre
            _con_tour("810081", "SNORKEL")])     # va en bote
    conn = conexion()
    fechas = [f["fecha"] for f in conn.execute(
        "SELECT DISTINCT fecha FROM tour_asignado ORDER BY fecha")]
    lista = tr.salidas_de_tour(conn, min(fechas), max(fechas))
    c.igual(sorted(t["tour_codigo"] for t in lista), ["SNORKEL"],
            "solo sale el que va en bote")
    conn.close()


def el_kayak_de_san_josecito_va_en_bote(c):
    """Lo corrigio el lodge: «el tour de kayak es un tour de bote y lo estas tomando como
    terrestre».

    Entro al catalogo con la nomenclatura 2027 (KSJ, «Kayak a San Josecito») y ahi se
    dejo sin bote a proposito: ese comunicado da el nombre y la modalidad, no la
    operacion, y se prefirio no inventar. Pero a San Josecito se va por mar, y sin la
    marca el tour NO SALIA en Transporte: no habia donde asignarle bote, capitan ni
    ayudante. Un tour que no aparece en la pantalla no deja hueco donde mirar — es la
    forma de faltar que nadie reporta.
    """
    conn = base_limpia()
    c.igual(conn.execute(
        "SELECT requiere_bote FROM tour_catalogo WHERE codigo = 'SAN JOSECITO'"
    ).fetchone()[0], 1, "el catalogo nuevo ya lo trae con bote")
    conn.close()

    # Y de punta a punta: que aparezca en Transporte, que es para lo que sirve la marca.
    limpiar()
    cargar([_con_tour("810082", "SAN JOSECITO"),
            _con_tour("810083", "PNC")])             # terrestre, para no pasarse
    conn = conexion()
    fechas = [f["fecha"] for f in conn.execute(
        "SELECT DISTINCT fecha FROM tour_asignado ORDER BY fecha")]
    lista = tr.salidas_de_tour(conn, min(fechas), max(fechas))
    c.igual(sorted(t["tour_codigo"] for t in lista), ["SAN JOSECITO"],
            "sale en Transporte, y la caminata sigue sin salir")
    conn.close()


def la_base_ya_instalada_tambien_recibe_el_bote_del_kayak(c):
    """EL CAMINO DE PRODUCCION. Cambiar la tupla del catalogo solo sirve para una base
    NUEVA: el sembrado es un INSERT OR IGNORE, asi que en la base del lodge —que ya tiene
    San Josecito sin bote— no cambiaria nada."""
    import init_db
    conn = base_limpia()
    # Se simula la base instalada: sin bote y sin la marca de correccion.
    conn.execute("UPDATE tour_catalogo SET requiere_bote = 0 "
                 "WHERE codigo = 'SAN JOSECITO'")
    conn.execute("DELETE FROM sistema_meta WHERE clave = ?", (init_db._MARCA_BOTE,))
    conn.commit()

    init_db._corregir_tours_en_bote(conn)
    c.igual(conn.execute(
        "SELECT requiere_bote FROM tour_catalogo WHERE codigo = 'SAN JOSECITO'"
    ).fetchone()[0], 1, "la base instalada queda corregida")

    # Y si el lodge lo quita a mano, no se le vuelve a poner al reiniciar.
    conn.execute("UPDATE tour_catalogo SET requiere_bote = 0 "
                 "WHERE codigo = 'SAN JOSECITO'")
    conn.commit()
    init_db._corregir_tours_en_bote(conn)
    c.igual(conn.execute(
        "SELECT requiere_bote FROM tour_catalogo WHERE codigo = 'SAN JOSECITO'"
    ).fetchone()[0], 0, "lo que el lodge cambie a mano se respeta")
    conn.close()


def la_pared_de_escalada_se_reconoce_por_su_nombre(c):
    """«PARED» es como se le dice en el lodge a CLW. Sin el alias, una reserva que lo
    escriba asi no encuentra codigo y la actividad no llega a la agenda: se avisa como
    «tour sin catalogo» y alguien tiene que ir a corregir la nota."""
    limpiar()
    cargar([reserva("810090", "07", "01-01-26", "06-01-26",
                    operacion=[{"dia": 2, "tour": "PARED"}])])
    conn = conexion()
    fila = conn.execute("SELECT tour_codigo FROM tour_asignado").fetchone()
    c.cierto(fila is not None, "la actividad llega a la agenda")
    if fila:
        c.igual(fila["tour_codigo"], "CLW", "y entra como la pared de escalada")
    c.igual(len(comun.alertas(conn, "TOUR_SIN_CATALOGO")), 0,
            "sin avisar de un codigo que no existe")
    conn.close()


def el_codigo_privado_del_catalogo_tambien_cuenta(c):
    """La otra via: un PDF escribe «PNC PRIVADO», que el catalogo ya marca como privado.
    Si solo se mirara la marca de Opera, esa fila se contaria con las compartidas."""
    limpiar()
    cargar([reserva("810040", "07", "01-01-26", "06-01-26",
                    operacion=[{"dia": 2, "tour": "PNC PRIVADO"}])])
    conn = conexion()
    fila = conn.execute(
        "SELECT tour_codigo, es_privado FROM tour_asignado").fetchone()
    c.igual(fila["tour_codigo"], "PNC PRIVADO", "entra con su codigo")
    c.igual(fila["es_privado"], 1, "y marcado como privado sin que Opera lo dijera")
    conn.close()


# ---------------------------------------------------------------------------
# El BT: el viaje de bote EXTRA que pide una reserva
# ---------------------------------------------------------------------------
#
# Lo pidio el lodge: «existe una nomenclatura denominada BT (boat transfer), cuando en
# alguna reserva aparezca esta debe ser cargada en la parte de transporte para ser
# asignada el capitan o ayudante correspondiente».
#
# Transporte armaba sus corridas con el punto de ENTRADA y el de SALIDA, asi que un BT
# no aparecia en ninguna parte: nadie le asignaba bote ni capitan y el dia del viaje
# habia que acordarse.

# Los dos textos REALES del lodge. Se copian enteros a proposito: lo que decide si esto
# funciona es la forma de escribirlo, y un ejemplo limpio no prueba nada.
BT_HAB_09 = ("Clientes solicitan BT el 08 para tour con Pacheco. Llegan a las 6:25 AM "
             "y regresan a las 2:00 PM · C-EBT 07/11")
BT_HAB_08 = ("Para el 25 solicitan BT roundtrip  a un bote de unos amigos que van para "
             "Sirena. Llegan por ellos cerca de la orilla a las 6:20 AM")


def el_dia_del_BT_sale_del_itinerario_no_del_texto(c):
    """EL DIA LO DA EL ITINERARIO, y esto es lo que hace fiable todo lo demas.

    La reserva escribe «08: BT» en su linea de operacion, igual que un tour. Deducirlo
    de una frase suelta no es fiable —un numero en una nota puede ser un precio, un
    vuelo o una hora— y, medido sobre las reservas reales, ademas repetia el mismo viaje
    una vez por cada campo donde la nota aparecia: la habitacion 09 salia con CINCO
    corridas donde hay dos, y con el pax duplicado."""
    import boat_transfer as bt

    viajes, avisos = bt.leer(["08"], BT_HAB_09, "2026-11-06", "2026-11-11")
    c.igual(avisos, [], "la hab 09 se entiende entera")
    c.igual([(v["fecha"], v["hora"]) for v in viajes],
            [("2026-11-08", "06:25"), ("2026-11-08", "14:00")],
            "ida y vuelta el dia 8: son DOS movimientos de bote")

    viajes, _ = bt.leer(["25"], BT_HAB_08, "2026-11-25", "2026-11-28")
    c.igual([(v["fecha"], v["hora"]) for v in viajes], [("2026-11-25", "06:20")],
            "y uno solo para la hab 08, que trae una sola hora")

    # El MISMO dia nombrado dos veces no son dos viajes: la nota llega por varios campos.
    viajes, _ = bt.leer(["08", "08"], BT_HAB_09, "2026-11-06", "2026-11-11")
    c.igual(len(viajes), 2, "el dia repetido no duplica las corridas")


def el_parser_recoge_el_BT_del_itinerario(c):
    """La linea «08: BT» se perdia EN SILENCIO: «BT» tiene dos letras y el aviso de
    actividad no reconocida pide mas de dos. Asi que el viaje no llegaba a Transporte y
    nadie le asignaba bote ni capitan — sin ningun error de por medio."""
    import pdf_parser
    leido = pdf_parser.leer_texto_de_reserva(
        "Operacion:\n06: In\n07: C-EBT\n08: BT\n11: Out\n")
    dias = [x["dia"] for x in (leido.get("traslados_extra") or [])]
    c.igual(dias, ["08"], "el BT del itinerario se recoge, con su dia")
    # «C-EBT» NO es un BT: es el aviso de cama o almohada extra, y esta en la linea de
    # al lado en la misma reserva.
    c.igual(len(leido.get("traslados_extra") or []), 1,
            "y «C-EBT» no se confunde con uno")


# La nota REAL de la habitacion 10 del 23 de noviembre, leida de Opera. Esta entera a
# proposito: lo que la hizo fallar es justo el contexto —el rooming al lado, un «a
# solicitud» que habla de otra cosa— y recortarla dejaria la prueba sin el caso.
NOTA_HAB_10 = (
    "Paquete 4N/5D-Breakfast Only\nCIS\n"
    "Entrada: Via Drake se hospedan en The Banana Veranda House pick up 9:00am\n"
    "Salida: Via Drake drop off en cabinas genesis\n"
    "-------------------------------\nRooming:\n\n"
    "Brian Theodore Kamprath - A35596608\n"
    "------------------------------\nOperacion:\n"
    "23: In\n24:  transbordo \n25:\n26: CIS 208917\n27: Out\n\n"
    "a solicitud del cliente SNK 26/11\n"
    "------------------------------\nNotas:\n"
    "Organizar transbordo el 24/11 con Rancho Corcovado.\n")


def el_BT_tambien_se_llama_transbordo(c):
    """LO REPORTO EL LODGE: «en la reserva del que ingresa mañana habitacion 10 hay un BT
    que no esta detectando para la fecha del 24 noviembre».

    Y tenia razon: su itinerario dice «24: transbordo», con todas las letras, y el lector
    solo buscaba «BT». El viaje no llegaba a Transporte, nadie le asignaba bote ni
    capitan, y no habia ningun error que mirar — el transbordo sencillamente no existia
    para el sistema. Es la misma forma de fallar que este modulo existe para no repetir.
    """
    import boat_transfer as bt
    import pdf_parser

    leido = pdf_parser.leer_texto_de_reserva(NOTA_HAB_10)
    dias = [x["dia"] for x in (leido.get("traslados_extra") or [])]
    c.igual(dias, ["24"], "el transbordo del itinerario se recoge, con su dia")

    viajes, avisos = bt.leer(dias, NOTA_HAB_10, "2026-11-23", "2026-11-27")
    c.igual(len(viajes), 1, "sale UNA corrida")
    c.igual(viajes[0]["fecha"], "2026-11-24", "el 24 de noviembre, como dice la reserva")
    c.igual(avisos, [], "y sin avisos: el dia lo da el itinerario, no hay que adivinarlo")

    # EL TRANSBORDO NO ES UN TOUR. Si entrara como tour, saldria en la agenda de guias
    # pidiendo guia y entrada del parque.
    tours = [t.get("tour") for t in (leido.get("operacion") or []) if t.get("tour")]
    c.igual(tours, ["SNORKEL"], "el transbordo no se cuela como tour")

    # Y la otra forma de escribirlo.
    corto = pdf_parser.leer_texto_de_reserva("Operacion:\n06: In\n09: TRB\n11: Out\n")
    c.igual([x["dia"] for x in (corto.get("traslados_extra") or [])], ["09"],
            "«TRB» tambien es un traslado en bote")

    # Lo que NO debe confundirse: «C-EBT» es el aviso de cama o almohada extra.
    ebt = pdf_parser.leer_texto_de_reserva("Operacion:\n07: C-EBT\n11: Out\n")
    c.igual(ebt.get("traslados_extra"), None, "«C-EBT» no es un transbordo")


def la_nota_del_BT_dice_con_quien_se_engancha(c):
    """Lo que se enseña en la corrida tiene que servirle a quien coordina el bote.

    La hab 10 nombra el transbordo DOS veces —«24: transbordo» en el itinerario y
    «Organizar transbordo el 24/11 con Rancho Corcovado» en las notas— y las dos ventanas
    caen junto a una frase que pide. Ganaba la primera por estar antes, y arrastraba el
    rooming que tiene al lado: la corrida mostraba un numero de pasaporte en vez de con
    quien se engancha. Es el mismo fallo que ya costo un arreglo con la habitacion 09.
    """
    import boat_transfer as bt
    viajes, _ = bt.leer(["24"], NOTA_HAB_10, "2026-11-23", "2026-11-27")
    nota = viajes[0]["nota"]
    c.cierto("Rancho Corcovado" in nota, "la nota dice con quien se coordina")
    c.cierto("Kamprath" not in nota and "A35596608" not in nota,
             "y NO arrastra el rooming ni los numeros de pasaporte")


def un_BT_no_se_pinta_como_una_salida(c):
    """LO REPORTO EL LODGE: «la habitacion 10 ingresa hoy y sale el 27-11-2026, pero por
    alguna razon esta en salidas de mañana».

    Era su TRANSBORDO del 24 —un viaje de bote extra, el que empezo a detectarse ayer—
    pintado de rojo como si el huesped se fuera. Hay DOS pantallas que enseñan la misma
    lista de corridas: «Ingresos y salidas por locacion» en Transporte y «Guia de los
    ingresos y salidas» en la Agenda de tours. La primera conocia el tipo «extra» y lo
    enseñaba bien; la segunda repartia con «si no es entrada, es salida», asi que el
    mismo viaje se veia de dos formas distintas segun por donde se mirara.

    Es el mismo fallo que ya costo dos arreglos esta semana: el muelle que repartia «si
    no es Sierpe, es Drake», y la hora del Claro que una pantalla sabia y la otra no. Una
    regla escrita dos veces acaba diciendo dos cosas.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("function etiquetaDeCorrida(" in pantalla,
             "la etiqueta de una corrida se decide en UNA funcion")
    i = pantalla.find("function etiquetaDeCorrida(")
    fn = pantalla[i:pantalla.find("\nfunction ", i + 1)]
    c.cierto('c.tipo === "extra"' in fn, "que conoce el BT")
    c.cierto(">BT<" in fn, "y lo llama por su nombre")
    c.cierto('est-${lado}' in fn, "y mantiene el color de entra/sale para los demas")

    # NINGUNA DE LAS DOS TABLAS REPARTE POR SU CUENTA. Esta es la comprobacion que
    # impide que aparezca una tercera copia: lo de «si no es entrada, es salida» solo
    # puede estar dentro de etiquetaDeCorrida.
    fuera = []
    for m in re.finditer(r'c\.tipo === "entrada"', pantalla):
        if not (i <= m.start() < i + len(fn)):
            fuera.append(pantalla[:m.start()].count("\n") + 1)
    c.igual(fuera, [],
            "ninguna tabla decide por su cuenta si una corrida es entrada o salida")

    # Y LAS DOS TABLAS LA USAN: la de Transporte y la de la Agenda de tours, que es la
    # que lo pintaba como salida.
    for nombre, donde in (("seccionTraslados", "Transporte"),
                          ("seccionGuiasDeCorridas", "la Agenda de tours")):
        j = pantalla.find(f"function {nombre}")
        c.cierto(j > 0, f"existe la tabla de {donde}")
        cuerpo = pantalla[j:pantalla.find("\nfunction ", j + 1)]
        c.cierto("etiquetaDeCorrida(" in cuerpo,
                 f"la tabla de {donde} usa la funcion compartida")


def un_BT_sin_dia_no_se_inventa(c):
    """El error caro de esta pantalla. Un bote preparado el dia que no era cuesta lo
    mismo que no prepararlo, y encima nadie lo revisa porque la pantalla ya decia que
    estaba cubierto. Se avisa y que recepcion lo escriba en el itinerario."""
    import boat_transfer as bt

    viajes, avisos = bt.leer([], "Clientes solicitan BT para ir al pueblo",
                             "2026-11-06", "2026-11-11")
    c.igual(viajes, [], "sin dia en el itinerario no se crea ninguna corrida")
    c.igual(len(avisos), 1, "pero se avisa, que es lo que hace que alguien lo escriba")

    # Y NO se avisa cuando el BT viene incluido en la tarifa: ahi no hay nada extra que
    # preparar, y los avisos falsos enseñan a ignorar los de verdad.
    viajes, avisos = bt.leer([], "PAQUETE 3N/4D+FULL BOARD BT INCLUDED PNC + CIS",
                             "2026-11-06", "2026-11-11")
    c.igual(viajes, [], "el BT del paquete no es un viaje extra")
    c.igual(avisos, [], "y no se avisa de el")

    # Un dia del itinerario que no cae en la estadia tampoco se usa.
    viajes, avisos = bt.leer(["28"], "Solicitan BT", "2026-11-06", "2026-11-11")
    c.igual(viajes, [], "un dia fuera de la estadia no se usa")
    c.igual(len(avisos), 1, "tambien se avisa")

    # Sin hora SI se crea: la corrida sale «sin hora» y la pantalla lo señala, que es
    # distinto de inventarsela.
    viajes, _ = bt.leer(["09"], "Solicitan BT para ir a Drake",
                        "2026-11-06", "2026-11-11")
    c.igual([(v["fecha"], v["hora"]) for v in viajes], [("2026-11-09", None)],
            "sin hora la corrida existe igual, marcada")


def el_BT_sale_en_transporte_y_se_le_asigna_capitan(c):
    """De punta a punta por el camino REAL de carga, que es lo que pidio el lodge:
    que aparezca en Transporte para poder asignarle capitan."""
    limpiar()
    dia = HOY + datetime.timedelta(days=2)
    r = dict(reserva(720100, "09", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=5)), adl=2),
             punto_entrada="Sierpe",
             # El dia sale del ITINERARIO, como lo escribe la reserva de verdad.
             traslados_extra=[{"dia": f"{dia.day:02d}"}],
             notas=("Clientes solicitan BT para tour con Pacheco. "
                    "Llegan a las 6:25 AM y regresan a las 2:00 PM"))
    cargar([r], vistas=[r])

    conn = conexion()
    guardados = [dict(x) for x in conn.execute(
        "SELECT fecha, hora, nota FROM traslado_extra ORDER BY hora")]
    c.igual(len(guardados), 2, "se guardan los dos viajes del BT")
    if guardados:
        c.igual(guardados[0]["fecha"], dia.isoformat(), "el dia que dice la nota")
        c.cierto("Pacheco" in (guardados[0]["nota"] or ""),
                 "con el texto de la reserva, que es lo que necesita quien lo coordina")

    lista = [x for x in tr.corridas(conn, iso(dia), iso(dia)) if x["tipo"] == "extra"]
    c.igual(len(lista), 2, "y salen DOS corridas en Transporte")
    if lista:
        c.igual(lista[0]["punto"], "09", "identificadas por su habitacion")
        c.cierto("capitán" in lista[0]["falta"], "pidiendo capitan, como cualquier corrida")

        # Y se les puede asignar, que es para lo que estan.
        k = lista[0]
        ok, problema = tr.asignar(conn, k["fecha"], "extra", k["punto"], k["hora"],
                                  bote="TIBURON", capitan="WILL")
        c.igual(problema, None, "se puede asignar bote y capitan")
        de_nuevo = [x for x in tr.corridas(conn, iso(dia), iso(dia))
                    if x["tipo"] == "extra" and x["hora"] == k["hora"]]
        c.igual(de_nuevo[0]["capitan_nombre"], "WILL", "y queda guardado")
        # La OTRA corrida del mismo dia no se toca: son dos viajes distintos.
        otra = [x for x in tr.corridas(conn, iso(dia), iso(dia))
                if x["tipo"] == "extra" and x["hora"] != k["hora"]]
        c.igual(otra[0]["capitan_nombre"], None, "sin tocar el otro viaje del dia")
    conn.close()


# ---------------------------------------------------------------------------
# El BT en el documento que recibe el huesped
# ---------------------------------------------------------------------------

def _itinerario_guardado(conn, conf_no):
    """Las filas del itinerario tal como quedaron guardadas."""
    import json
    fila = conn.execute("SELECT filas_json FROM itinerario WHERE conf_no = ?",
                        (str(conf_no),)).fetchone()
    if not fila:
        return None
    try:
        return json.loads(fila["filas_json"])
    except (TypeError, ValueError):
        return None


def el_BT_sale_en_el_itinerario_del_huesped(c):
    """LO PIDIO EL LODGE: «esta reserva tiene un transbordo el 24/11, ¿es posible que
    este tipo de acontecimientos los agregue al itinerario en el mismo formato como
    agrega los tours?».

    Hasta ahora el BT existia solo del lado de la operacion: salia en Transporte para que
    alguien le asignara bote y capitan, y el documento que recibe el huesped no lo
    mencionaba. Medido en la base del lodge: la reserva de la habitacion 25 tiene un BT
    el 08 de noviembre a las 6:25 a.m. y su itinerario guardado NO TIENE NINGUNA FILA ese
    dia. El huesped leia un dia en blanco y el bote salia a las seis y veinticinco."""
    limpiar()
    dia = HOY + datetime.timedelta(days=2)
    r = dict(reserva(720200, "09", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=5)), adl=2),
             punto_entrada="Sierpe", punto_salida="Sierpe",
             traslados_extra=[{"dia": f"{dia.day:02d}"}],
             notas="Clientes solicitan BT para ir al pueblo a las 9:00 AM")
    cargar([r], vistas=[r])

    conn = conexion()
    filas = _itinerario_guardado(conn, 720200)
    conn.close()
    c.cierto(filas is not None, "la reserva tiene su itinerario guardado")
    botes = [f for f in (filas or []) if f.get("actividad") == "Boat Transfer"]
    c.igual(len(botes), 1, "y el itinerario trae el traslado en bote")
    if botes:
        import itinerario as itin
        c.igual(botes[0]["dia"], itin._fecha_larga(dia.isoformat()),
                "el dia que dice la reserva")
        c.cierto("9:00 a.m." in botes[0]["horario"],
                 "con la hora escrita como la lee el huesped, no como «09:00»")
        c.cierto("Boat departure at" in botes[0]["horario"],
                 "y con la misma frase que ya usa el bote de llegada y el de salida")


def la_nota_interna_del_BT_no_llega_al_huesped(c):
    """La nota del BT es PARA QUIEN COORDINA EL BOTE, no para el huesped.

    En la base del lodge dice «Clientes solicitan BT el 08 para tour con Pacheco. Llegan
    a las 6:25 AM y regresan a las 2:00 PM C-EBT 07/11 Pago pendiente»: el nombre del
    otro operador, el aviso de cama extra y un pago pendiente. Copiarla al documento del
    huesped seria mandarle por escrito lo que el hotel habla por dentro.

    La fila dice lo que el huesped necesita saber —que hay un bote y a que hora— y manda
    el resto a recepcion, que es quien sabe el destino."""
    limpiar()
    dia = HOY + datetime.timedelta(days=2)
    r = dict(reserva(720210, "25", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=5)), adl=2),
             punto_entrada="Sierpe", punto_salida="Sierpe",
             traslados_extra=[{"dia": f"{dia.day:02d}"}],
             notas=("Clientes solicitan BT el 08 para tour con Pacheco. Llegan a las "
                    "6:25 AM y regresan a las 2:00 PM C-EBT 07/11 Pago pendiente"))
    cargar([r], vistas=[r])

    conn = conexion()
    filas = _itinerario_guardado(conn, 720210)
    guardada = conn.execute(
        "SELECT nota FROM traslado_extra WHERE conf_no = ?", ("720210",)).fetchone()
    conn.close()
    c.cierto(guardada and "Pacheco" in (guardada["nota"] or ""),
             "la nota interna SI se guarda, para quien coordina el bote")
    texto = " ".join(str(v) for f in (filas or []) for v in f.values())
    for filtrado in ("Pacheco", "Pago pendiente", "C-EBT", "solicitan"):
        c.cierto(filtrado not in texto,
                 f"«{filtrado}» no aparece en el documento del huesped")


def la_ida_y_vuelta_del_BT_es_una_sola_fila(c):
    """Para TRANSPORTE son dos corridas: cada movimiento de bote necesita su capitan.
    Para el HUESPED es un solo acontecimiento: se va a las 6:25 y vuelve a las 2:00.

    Dos filas iguales el mismo dia, con la unica diferencia de la hora, se leen como dos
    botes distintos — y uno de los dos es el regreso."""
    import itinerario as itin

    filas = itin.construir_filas({
        "arr_date_iso": "2026-11-06", "dep_date_iso": "2026-11-11",
        "punto_entrada": "Sierpe", "punto_salida": "Sierpe", "tours": [], "spa": [],
        "traslados_extra": [{"fecha": "2026-11-08", "hora": "06:25"},
                            {"fecha": "2026-11-08", "hora": "14:00"}],
    })
    botes = [inf for _fe, inf in filas if inf["nombre"] == "Boat Transfer"]
    c.igual(len(botes), 1, "la ida y la vuelta son UNA fila del itinerario")
    if botes:
        c.igual(botes[0]["horario"],
                "Boat departure at 6:25 a.m.\nReturn at 2:00 p.m.",
                "con la salida y el regreso, en ese orden")

    # El mismo BT guardado dos veces —una por el PDF y otra por Opera, que son origenes
    # distintos y cada uno escribe su fila— no se le enseña dos veces al huesped.
    filas = itin.construir_filas({
        "arr_date_iso": "2026-11-06", "dep_date_iso": "2026-11-11",
        "punto_entrada": "Sierpe", "punto_salida": "Sierpe", "tours": [], "spa": [],
        "traslados_extra": [{"fecha": "2026-11-08", "hora": "06:25"},
                            {"fecha": "2026-11-08", "hora": "06:25"}],
    })
    botes = [inf for _fe, inf in filas if inf["nombre"] == "Boat Transfer"]
    c.igual(len(botes), 1, "la hora repetida no duplica la fila")
    if botes:
        c.igual(botes[0]["horario"], "Boat departure at 6:25 a.m.",
                "y queda una sola hora")


def el_BT_cae_en_su_hora_entre_los_tours_del_dia(c):
    """En el MISMO formato que los tours quiere decir tambien en el mismo orden: el
    itinerario se lee como la agenda del dia, de la hora mas temprana a la mas tarde.

    Un bote de las 9 impreso debajo de la caminata de las 3 de la tarde se lee como si
    fuera despues, que es justo lo que se arreglo para los tours."""
    import itinerario as itin

    filas = itin.construir_filas({
        "arr_date_iso": "2026-11-06", "dep_date_iso": "2026-11-11",
        "punto_entrada": "Sierpe", "punto_salida": "Sierpe", "spa": [],
        "tours": [{"fecha": "2026-11-08", "tour_codigo": "TEMPRANO",
                   "horario_inicio": "06:00", "guia_nombre": None, "es_privado": 0},
                  {"fecha": "2026-11-08", "tour_codigo": "TARDE",
                   "horario_inicio": "15:00", "guia_nombre": None, "es_privado": 0}],
        "traslados_extra": [{"fecha": "2026-11-08", "hora": "09:00"}],
    })
    nombres = [inf["nombre"] for _fe, inf in filas]
    c.igual(nombres, ["Arrival Day", "Temprano", "Boat Transfer", "Tarde",
                      "Departure Day"],
            "el bote de las 9 va entre el tour de las 6 y el de las 3")


def el_BT_del_itinerario_se_lee_en_el_idioma_del_huesped(c):
    """El itinerario se guarda en ingles y se traduce al enseñarlo. Una fila nueva sin
    traducir sale en ingles en medio de un documento en español — y no hay ningun error
    que lo diga: simplemente se ve mal en el PDF que ya se le mando al huesped."""
    import traducciones as tr

    c.igual(tr.traducir_actividad("Boat Transfer", "es"), "Traslado en bote",
            "el nombre de la actividad se traduce")
    for idioma in ("es", "pt", "fr", "ru"):
        c.cierto(tr.traducir_actividad("Boat Transfer", idioma) != "Boat Transfer",
                 f"y tambien al {idioma}")

    horario = tr.traducir_texto("Boat departure at 6:25 a.m.\nReturn at 2:00 p.m.", "es")
    c.igual(horario, "Salida del bote a las 6:25 a.m.\nRegreso a las 2:00 p.m.",
            "la salida y el regreso se traducen")
    detalles = tr.traducir_texto(
        "Extra boat transfer.\nPlease confirm the details at reception.", "es")
    c.cierto("ingl" not in detalles.lower() and "Extra boat" not in detalles,
             "y los detalles no se quedan en ingles")
    c.igual(detalles,
            "Traslado en bote adicional.\nPor favor confirme los detalles en recepción.",
            "con el texto completo")


def un_BT_sin_hora_pide_que_la_escriban(c):
    """La hora del BT puede faltar: boat_transfer la saca del texto libre y no siempre
    esta. No se inventa —es la regla de toda esta pantalla— pero tampoco se calla: la
    fila queda marcada para revisar, como un tour sin horario, para que recepcion la
    escriba antes de mandarle el documento al huesped."""
    import itinerario as itin

    filas, avisos = itin.construir_itinerario({
        "nombre_bienvenida": "Test",
        "arr_date_iso": "2026-11-06", "dep_date_iso": "2026-11-11",
        "punto_entrada": "Sierpe", "punto_salida": "Sierpe", "tours": [], "spa": [],
        "traslados_extra": [{"fecha": "2026-11-08", "hora": None}],
    })
    botes = [f for f in filas if f["actividad"] == "Boat Transfer"]
    c.igual(len(botes), 1, "la fila sale igual: el bote existe aunque falte la hora")
    if botes:
        c.cierto(botes[0]["revisar"], "marcada para revisar")
        c.cierto("___" in botes[0]["horario"], "con el hueco donde va la hora")
    c.cierto(any("Boat Transfer" in a for a in avisos),
             "y se avisa que falta completar el horario")


def los_itinerarios_ya_guardados_reciben_el_bote(c):
    """El itinerario se guarda UNA VEZ y despues se lee de la base: el PDF, la pagina del
    QR y la pantalla salen todos de ahi. Sin la migracion, el huesped que ya tiene su
    itinerario seguiria sin saber que hay un bote hasta que alguien le diera a «Rehacer
    automatico» — y nadie se lo da, porque la falta no se ve en la pantalla de recepcion:
    se ve en el documento que recibe el huesped."""
    import json

    import init_db

    limpiar()
    dia = HOY + datetime.timedelta(days=2)
    r = dict(reserva(720220, "09", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=5)), adl=2),
             punto_entrada="Sierpe", punto_salida="Sierpe",
             traslados_extra=[{"dia": f"{dia.day:02d}"}],
             notas="Clientes solicitan BT a las 9:00 AM")
    cargar([r], vistas=[r])

    # Se deja el itinerario COMO ESTABA ANTES del cambio: sin la fila del bote.
    conn = conexion()
    filas = _itinerario_guardado(conn, 720220) or []
    sin_bote = [f for f in filas if f.get("actividad") != "Boat Transfer"]
    c.igual(len(filas) - len(sin_bote), 1, "el itinerario recien armado trae el bote")
    conn.execute("UPDATE itinerario SET filas_json = ?, editado = 1 WHERE conf_no = ?",
                 (json.dumps(sin_bote, ensure_ascii=False), "720220"))
    conn.commit()

    agregados = init_db._agregar_los_bt_a_los_itinerarios(conn)
    c.igual(agregados, 1, "la migracion lo agrega al itinerario ya guardado")
    recuperadas = _itinerario_guardado(conn, 720220) or []
    botes = [f for f in recuperadas if f.get("actividad") == "Boat Transfer"]
    c.igual(len(botes), 1, "y queda una sola fila del bote")
    c.igual(len(recuperadas), len(filas), "sin perder ninguna de las demas")

    # Y NO LO DUPLICA si se vuelve a correr: la migracion se ejecuta en cada arranque.
    c.igual(init_db._agregar_los_bt_a_los_itinerarios(conn), 0,
            "correrla dos veces no duplica la fila")
    conn.close()


def el_BT_de_una_cancelada_no_pide_bote(c):
    """Lo mismo que ya valia para las demas corridas: una cancelada no viaja."""
    limpiar()
    dia = HOY + datetime.timedelta(days=2)
    r = dict(reserva(720110, "09", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=5)), adl=2),
             punto_entrada="Sierpe",
             traslados_extra=[{"dia": f"{dia.day:02d}"}],
             notas="Solicitan BT a las 7:00 AM")
    cargar([r], vistas=[r])
    conn = conexion()
    c.igual(len([x for x in tr.corridas(conn, iso(dia), iso(dia))
                 if x["tipo"] == "extra"]), 1, "viva, el BT pide bote")

    conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = '720110'")
    conn.commit()
    c.igual(len([x for x in tr.corridas(conn, iso(dia), iso(dia))
                 if x["tipo"] == "extra"]), 0, "cancelada, no")
    conn.close()


def un_vuelo_sin_hora_legible_se_avisa(c):
    """EL FALLO MUDO QUE ESTE AVISO EXISTE PARA QUE NO SE REPITA.

    Una nota real decia «Salida: Via Drake Sansa RZ1069 @2: 45 PM» —con un espacio
    DENTRO de la hora— y el sistema se quedaba con el punto y el numero de vuelo pero sin
    la hora. Sin error y sin rastro: la reserva se veia completa, el traslado no se podia
    calcular, y en la hoja del dia quedaba una casilla vacia que nadie sabia a que
    atribuir. Se midio: once reservas vivas estaban asi.

    El lector ahora aguanta esa forma y unas cuantas mas. Esto es para la SIGUIENTE forma
    rara, que seguro llegara.
    """
    limpiar()
    # Hay vuelo y no hay hora: el lector no pudo con la forma en que estaba escrita.
    r = dict(reserva(720200, "12", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=3)), adl=2),
             punto_salida="Drake", vuelo_salida="RZ1069", hora_vuelo_salida=None)
    cargar([r], vistas=[r])
    conn = conexion()
    try:
        avisos = comun.alertas(conn, "HORA_DE_VUELO_SIN_LEER")
        c.igual(len(avisos), 1, "se avisa una vez")
        if avisos:
            c.cierto("RZ1069" in avisos[0], "y el aviso dice de que vuelo habla")
            c.cierto("720200" in avisos[0], "y de que reserva")
    finally:
        conn.close()

    # Y se RETIRA solo cuando la hora aparece: un aviso que no se apaga nunca se deja de
    # mirar, y entonces tampoco se mira el que si importaba.
    r2 = dict(r, hora_vuelo_salida="2:45 p.m.")
    cargar([r2], vistas=[r2])
    conn = conexion()
    try:
        c.igual(len(comun.alertas(conn, "HORA_DE_VUELO_SIN_LEER")), 0,
                "con la hora puesta, el aviso se retira")
    finally:
        conn.close()


def por_sierpe_no_se_avisa_de_la_hora(c):
    """Por Sierpe el bote sale a la misma hora todos los dias y la nota no la repite.
    Avisar ahi seria un aviso que salta siempre, y uno asi se deja de mirar."""
    limpiar()
    r = dict(reserva(720201, "14", ddmmyy(HOY),
                     ddmmyy(HOY + datetime.timedelta(days=3)), adl=2),
             punto_salida="Sierpe", vuelo_salida=None, hora_vuelo_salida=None)
    cargar([r], vistas=[r])
    conn = conexion()
    try:
        c.igual(len(comun.alertas(conn, "HORA_DE_VUELO_SIN_LEER")), 0, "por Sierpe, nada")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El trecho de tierra de Drake
# ---------------------------------------------------------------------------
#
# LO PIDIO EL LODGE: «crear un apartado en la parte final que maneje las salidas y
# entradas de Drake... con la funcion de designar el transporte terrestre (con la opcion
# Jonathan o externo)... este solo seria para la parte de Drake, no aplica para Sierpe»,
# «y que en la previsualizacion se agregue en una columna este apartado terrestre».
#
# Por Drake el bote toca la playa de Agujitas y queda un trecho hasta la pista que alguien
# tiene que manejar. Se acordaba por radio y no quedaba escrito: quien leia la hoja del
# dia no sabia quien iba a recoger.

def el_terrestre_se_asigna_a_una_corrida_de_drake(c):
    """Se guarda, vuelve en la corrida y sale con su nombre."""
    limpiar()
    cargar([
        reserva("T1", "01", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
    ])
    conn = conexion()
    try:
        ok, problema = tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00",
                                  terrestre="JONATHAN")
        c.igual(problema, None, "se puede asignar transporte terrestre por Drake")
        c.cierto(ok, "y queda guardado")
        lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
                 if x["tipo"] == "entrada"]
        c.igual(len(lista), 1, "la corrida sigue siendo una")
        c.igual(lista[0]["terrestre_nombre"], "JONATHAN", "con su transporte terrestre")
        c.igual(lista[0]["lleva_terrestre"], True, "y marcada como que le toca")
        # SE DEJA QUITAR, igual que el bote: vacio no es lo mismo que «no me mandaron el
        # dato». Ver asignar().
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", terrestre="")
        lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
                 if x["tipo"] == "entrada"]
        c.igual(lista[0]["terrestre_nombre"], None, "y se puede quitar")
    finally:
        conn.close()


def por_sierpe_no_hay_transporte_terrestre(c):
    """Lo dijo el lodge: «no aplica para Sierpe».

    Y se RECHAZA en vez de guardarlo callando: una corrida de Sierpe con un chofer
    apuntado saldria con el en la hoja del dia, y alguien iria a esperar a un muelle
    donde ese viaje no se hace. Guardarlo en silencio seria la forma cara de fallar.
    """
    limpiar()
    cargar([
        reserva("T2", "02", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Sierpe"),
    ])
    conn = conexion()
    try:
        ok, problema = tr.asignar(conn, iso(MANANA), "entrada", "Sierpe", "",
                                  terrestre="JONATHAN")
        c.igual(ok, None, "por Sierpe no se guarda")
        c.cierto(problema and "Sierpe" in problema, "y se dice por que")
        lista = [x for x in tr.corridas(conn, iso(MANANA), iso(MANANA))
                 if x["tipo"] == "entrada"]
        c.igual(lista[0]["lleva_terrestre"], False,
                "la corrida de Sierpe no lleva casilla de terrestre")
        c.igual(lista[0]["terrestre_nombre"], None, "ni nombre")
        # EL BOTE SI SE SIGUE PUDIENDO PONER. El rechazo es del terrestre, no de la
        # corrida entera: si tumbara la asignacion completa, un clic en la casilla
        # equivocada dejaria sin bote una corrida que lo tenia.
        ok, problema = tr.asignar(conn, iso(MANANA), "entrada", "Sierpe", "",
                                  bote="CHULIN")
        c.igual(problema, None, "el bote de Sierpe se sigue asignando normal")
    finally:
        conn.close()


def el_resumen_cuenta_el_terrestre_solo_donde_aplica(c):
    """Contando todas las corridas, las de Sierpe saldrian siempre como faltantes y el
    aviso diria todos los dias que falta algo que nadie puede poner."""
    limpiar()
    cargar([
        reserva("T3", "03", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        reserva("T4", "04", ddmmyy(MANANA), ddmmyy(MANANA + datetime.timedelta(days=3)),
                punto_entrada="Sierpe"),
    ])
    conn = conexion()
    try:
        lista = tr.corridas(conn, iso(MANANA), iso(MANANA))
        r = tr.resumen([x for x in lista if x["tipo"] == "entrada"])
        c.igual(r["corridas"], 2, "hay dos corridas de entrada")
        c.igual(r["corridas_drake"], 1, "pero solo una lleva terrestre")
        c.igual(r["sin_terrestre"], 1, "y es la que falta por asignar")
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", terrestre="EXTERNO")
        lista = tr.corridas(conn, iso(MANANA), iso(MANANA))
        r = tr.resumen([x for x in lista if x["tipo"] == "entrada"])
        c.igual(r["sin_terrestre"], 0,
                "EXTERNO cuenta como asignado: es una respuesta, no un hueco")
    finally:
        conn.close()


def el_terrestre_sale_en_la_hoja_del_dia(c):
    """Lo pidio el lodge en la hoja ademas de en la pantalla.

    Y es la misma razon por la que ahi esta el capitan: esto se acordaba por radio y quien
    lee el papel en el muelle no lo sabia. La columna TERRESTRE tiene que traer el nombre
    en el renglon de la habitacion que viaja.
    """
    import main
    import hoja_dia
    limpiar()
    cargar([
        reserva("T5", "05", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        reserva("T6", "06", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                punto_entrada="Sierpe"),
    ])
    conn = conexion()
    try:
        tr.asignar(conn, iso(HOY), "entrada", "Drake", "09:00", terrestre="JONATHAN")
    finally:
        conn.close()

    resumen = main._datos_del_resumen(iso(HOY))
    conn = conexion()
    try:
        d = hoja_dia.definicion(conn, iso(HOY), resumen)
    finally:
        conn.close()
    por_hab = {str(f["hab"]): f for f in d["filas"]}
    c.igual(por_hab["05"]["terrestre"], "JONATHAN",
            "la habitacion que entra por Drake lleva su transporte terrestre")
    c.igual(por_hab["06"]["terrestre"], "",
            "y la de Sierpe queda vacia, que ahi es un dato: no lo pone el lodge")


def el_terrestre_de_la_entrada_no_cae_en_el_renglon_del_que_sale(c):
    """LO REPORTO EL LODGE con un grupo del 25 de diciembre: cuatro habitaciones las
    dejaba un huesped y las tomaba el grupo el MISMO dia. Al grupo se le asigno terrestre
    EXTERNO para su entrada, y en la previsualizacion salia en el renglon SALE del que se
    iba. La hoja buscaba el renglon de cada corrida por NUMERO de habitacion, y el
    numero apuntaba al ultimo renglon con ese cuarto: el de la salida.

    En la habitacion donde nadie salia (la de guias) se veia bien, y por eso parecia un
    fallo de unas habitaciones y no de la regla. La prueba lleva las dos.
    """
    import main
    import hoja_dia
    limpiar()
    cargar([
        # La 10 se deja y se toma hoy; cada uno por su corrida de Drake.
        reserva("SALE10", "10", ddmmyy(HOY - datetime.timedelta(days=4)), ddmmyy(HOY),
                estado="EN CASA", punto_salida="Drake", hora_vuelo_salida="13:00"),
        reserva("ENTRA10", "10", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        # La 25 se deja SIN punto de salida (como en Opera) y se toma con el grupo.
        reserva("SALE25", "25", ddmmyy(HOY - datetime.timedelta(days=4)), ddmmyy(HOY),
                estado="EN CASA"),
        reserva("ENTRA25", "25", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
        # Y la de guias, donde nadie sale.
        reserva("ENTRAG", "32G", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
    ])
    conn = conexion()
    try:
        tr.asignar(conn, iso(HOY), "entrada", "Drake", "09:00", terrestre="EXTERNO",
                   bote="CHULIN")
        salida = [x for x in tr.corridas(conn, iso(HOY), iso(HOY))
                  if x["tipo"] == "salida"][0]
        tr.asignar(conn, iso(HOY), "salida", "Drake", salida["hora"],
                   terrestre="JONATHAN")
    finally:
        conn.close()

    conn = conexion()
    try:
        d = hoja_dia.definicion(conn, iso(HOY), main._datos_del_resumen(iso(HOY)))
    finally:
        conn.close()
    por_conf = {f["conf_no"]: f for f in d["filas"]}
    c.igual(por_conf["ENTRA10"]["terrestre"], "EXTERNO",
            "la 10 que ENTRA lleva el terrestre externo de su entrada")
    c.igual(por_conf["SALE10"]["terrestre"], "JONATHAN",
            "y la 10 que SALE lleva el de su salida, no el de la entrada")
    c.igual(por_conf["ENTRA25"]["terrestre"], "EXTERNO", "la 25 que entra, el suyo")
    c.igual(por_conf["SALE25"]["terrestre"], "",
            "y la 25 que sale, sin corrida propia, queda vacia: el externo no se le pega")
    c.cierto("CHULIN" in por_conf["ENTRA25"]["bote_t"],
             "el bote de la entrada tambien va en el renglon de la entrada")
    c.igual(por_conf["SALE25"]["bote_t"], "", "y no en el del que sale")
    c.igual(por_conf["ENTRAG"]["terrestre"], "EXTERNO",
            "la de guias, donde nadie sale, sigue bien")

    # LA COLUMNA EXISTE EN EL PAPEL, no solo en el diccionario.
    claves = [x[0] for x in hoja_dia.COLUMNAS]
    c.cierto("terrestre" in claves, "la hoja del dia tiene la columna TERRESTRE")
    c.cierto("terrestre" in [x[0] for x in hoja_dia.COLUMNAS_RANGO],
             "y la del rango tambien")
    # Y SIGUE CABIENDO EN LA HOJA. A4 apaisado son 283 mm utiles: agregar una columna
    # sin quitar ancho de otra parte parte la tabla por los dos lados, y la primera
    # columna pasaria a leerse «CASA» en vez de «EN CASA». Ya paso una vez.
    for nombre, cols in (("del dia", hoja_dia.COLUMNAS),
                         ("del rango", hoja_dia.COLUMNAS_RANGO)):
        c.cierto(sum(x[2] for x in cols) <= hoja_dia.ANCHO_UTIL_MM,
                 f"la tabla {nombre} cabe en la hoja ({sum(x[2] for x in cols)} mm)")
    # Y LAS CABECERAS DE GRUPO SIGUEN CUADRANDO. Son celdas combinadas por numero de
    # columnas: si no suman igual, el PDF sale con los titulos corridos de sitio.
    c.igual(sum(g[1] for g in hoja_dia.GRUPOS), len(hoja_dia.COLUMNAS),
            "los grupos de la cabecera cubren todas las columnas del dia")
    c.igual(sum(g[1] for g in hoja_dia.GRUPOS_RANGO), len(hoja_dia.COLUMNAS_RANGO),
            "y los del rango tambien")


def la_hoja_del_dia_se_dibuja_con_la_columna_nueva(c):
    """El PDF se GENERA de verdad. Las listas de arriba cuadran en numeros y aun asi el
    dibujo puede reventar: la fila de datos se arma a mano, columna por columna, y una
    casilla de menos ahi no la detecta ninguna cuenta de milimetros."""
    import main
    import hoja_dia
    limpiar()
    cargar([
        reserva("T7", "07", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                punto_entrada="Drake", hora_vuelo_entrada="09:00"),
    ])
    conn = conexion()
    try:
        tr.asignar(conn, iso(HOY), "entrada", "Drake", "09:00", terrestre="JONATHAN")
    finally:
        conn.close()
    resumen = main._datos_del_resumen(iso(HOY))
    conn = conexion()
    try:
        d = hoja_dia.definicion(conn, iso(HOY), resumen)
    finally:
        conn.close()

    def pesa(x):
        """Los cuatro dibujos devuelven un buffer, no bytes."""
        return len(x.getvalue() if hasattr(x, "getvalue") else x)

    c.cierto(pesa(hoja_dia.pdf(d)) > 1000, "el PDF del dia se genera")
    c.cierto(pesa(hoja_dia.excel(d)) > 1000, "y el Excel tambien")
    rango = hoja_dia.definicion_rango([d])
    c.cierto(pesa(hoja_dia.pdf_rango(rango)) > 1000, "el PDF del rango se genera")
    c.cierto(pesa(hoja_dia.excel_rango(rango)) > 1000, "y su Excel")


def el_catalogo_trae_a_jonathan_y_a_externo(c):
    """Las dos opciones que pidio el lodge. EXTERNO no es una persona: es la respuesta
    «ese viaje no lo ponemos nosotros», y tiene que poder decirse porque dejarlo sin
    asignar significa otra cosa —que nadie lo ha resuelto todavia—."""
    limpiar()
    conn = conexion()
    try:
        cat = tr.catalogo_terrestre(conn)
        nombres = [x["nombre"] for x in cat]
        c.cierto("JONATHAN" in nombres, "esta Jonathan")
        c.cierto("EXTERNO" in nombres, "y esta EXTERNO")
        c.igual(nombres[0], "JONATHAN",
                "el del lodge va primero: es lo que se elige a diario")
    finally:
        conn.close()


def la_base_ya_instalada_recibe_la_columna_del_terrestre(c):
    """La tabla 'traslado' ya existe en el lodge, asi que el CREATE TABLE IF NOT EXISTS
    no corre y la columna no apareceria sola. Sin la migracion, asignar un transporte
    terrestre reventaria en produccion y en ningun otro sitio."""
    import init_db
    limpiar()
    conn = conexion()
    try:
        conn.execute("DROP TABLE IF EXISTS traslado_viejo")
        columnas = {r[1] for r in conn.execute("PRAGMA table_info(traslado)")}
        c.cierto("terrestre_nombre" in columnas,
                 "la columna esta despues de arrancar")
        c.cierto(("traslado", "terrestre_nombre", "TEXT") in init_db.COLUMNAS_NUEVAS,
                 "y la migracion la nombra, para las bases que ya existen")
    finally:
        conn.close()


def la_pantalla_dibuja_el_apartado_terrestre(c):
    """Que el servidor lo mande no sirve de nada si no hay donde elegirlo."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function seccionTerrestre(" in pantalla, "la seccion existe")
    c.cierto("${seccionTerrestre(tras)}" in pantalla,
             "y esta puesta en la pantalla de Transporte")
    cuerpo = pantalla[pantalla.find("function seccionTerrestre("):]
    cuerpo = cuerpo[:cuerpo.find("\nasync function ", 10)]
    # SE DIBUJA DE LAS MISMAS CORRIDAS, no de otra llamada: dos origenes para el mismo
    # viaje es dos versiones que se pueden contradecir.
    c.cierto("d.corridas" in cuerpo, "sale de las mismas corridas de arriba")
    c.cierto("c.lleva_terrestre" in cuerpo,
             "y filtra con la marca del servidor, sin volver a decidir que es Drake")
    c.cierto("'terrestre'" in cuerpo, "guarda en el campo terrestre")

    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    c.cierto('"terrestres": terrestres' in servidor,
             "el catalogo viaja en la misma respuesta")
    c.cierto('terrestre=payload.get("terrestre")' in servidor,
             "y el endpoint de asignar lo recibe")


def la_hora_que_solo_trae_otra_habitacion_del_grupo_se_comparte(c):
    """DOS HABITACIONES LIGADAS. Hab 9 y hab 27 salen juntas por Drake hacia otro
    hotel. En Opera la nota de la 9 dice «@9:00 AM» y la de la 27 no trae hora: la 27
    salia sin hora en Transporte, en el bote y en su itinerario.

    Se lleva hasta el final —Transporte, la corrida del bote y el papel del huesped— y
    tambien se prueba como se esquiva: sin grupo confirmado no se presta nada, y con dos
    horas distintas en el grupo no se elige ninguna."""
    # La base ANTES de importar main: al importarse busca la tabla de usuarios.
    base_limpia().close()
    import main
    import itinerario
    import sugerencias
    usuario = {"usuario": "prueba", "rol": "admin"}
    nueve = reserva("700009", "09", "18-12-26", "20-12-26", punto_entrada="Sierpe",
                    punto_salida="Drake", hora_vuelo_salida="9:00 a.m.")
    veintisiete = reserva("700027", "27", "18-12-26", "20-12-26", punto_entrada="Sierpe",
                          punto_salida="Drake")
    cargar([nueve, veintisiete])

    def salida_de(conf):
        filas = main.transporte(fecha="2026-12-20", user=usuario)["salidas"]
        return next(f for f in filas if str(f["conf_no"]) == conf)

    # SIN LIGAR, no se presta nada: podrian ser dos familias que no se conocen.
    c.igual(salida_de("700027")["hora_efectiva"], None,
            "sin grupo, la 27 sigue sin hora (no se adivina)")

    conn = conexion()
    sugerencias.ligar(conn, ["700009", "700027"])
    conn.commit()
    conn.close()

    s9, s27 = salida_de("700009"), salida_de("700027")
    c.cierto(s27["hora_efectiva"], "ligadas, la 27 ya tiene hora de salida")
    c.igual(s27["hora_efectiva"], s9["hora_efectiva"], "la MISMA que la 9")
    c.cierto("hab. 09" in (s27["hora_origen"] or ""),
             "y dice de donde salio la hora")
    c.cierto("hab." not in (s9["hora_origen"] or ""),
             "la 9 no cambia: su hora es suya")

    conn = conexion()
    corr = [x for x in tr.corridas(conn, "2026-12-20", "2026-12-20")
            if x["tipo"] == "salida"]
    c.igual(len(corr), 1, "van en UNA corrida, no en dos")
    c.igual(sorted(h["room_no"] for h in corr[0]["huespedes"]), ["09", "27"],
            "las dos habitaciones en el mismo bote")
    c.cierto(corr[0]["hora"] != tr.SIN_HORA, "y esa corrida tiene hora")

    datos = itinerario.datos_de_reserva(conn, "700027")
    c.igual(datos["hora_vuelo_salida"], "9:00 a.m.",
            "el itinerario de la 27 tambien trae la hora")
    c.igual(conn.execute("SELECT hora_vuelo_salida FROM reserva WHERE conf_no='700027'")
            .fetchone()[0], None,
            "y NO se escribe en la base: si la 9 cambia en Opera, la 27 la sigue")

    # SI EL GRUPO DICE DOS HORAS, no se elige ninguna.
    conn.execute("UPDATE reserva SET hora_vuelo_salida = '11:30 a.m.' WHERE conf_no='700009'")
    otro = reserva("700028", "28", "18-12-26", "20-12-26", punto_salida="Drake",
                   hora_vuelo_salida="2:00 p.m.")
    conn.commit()
    conn.close()
    cargar([otro], vistas=[nueve, veintisiete, otro])
    conn = conexion()
    conn.execute("UPDATE reserva SET hora_vuelo_salida = '11:30 a.m.' WHERE conf_no='700009'")
    sugerencias.ligar(conn, ["700009", "700027", "700028"])
    conn.commit()
    conn.close()
    c.igual(salida_de("700027")["hora_efectiva"], None,
            "con dos horas distintas en el grupo, la 27 se queda sin hora")

    # Y LA SUGERENCIA SIN CONFIRMAR NO PRESTA.
    conn = conexion()
    conn.execute("UPDATE reserva SET hora_vuelo_salida = '9:00 a.m.' WHERE conf_no='700028'")
    conn.execute("UPDATE reserva SET hora_vuelo_salida = '9:00 a.m.' WHERE conf_no='700009'")
    conn.execute("UPDATE grupo SET confirmado_por_recepcion = 0")
    conn.commit()
    conn.close()
    c.igual(salida_de("700027")["hora_efectiva"], None,
            "un grupo sin confirmar no le presta la hora a nadie")


def el_vuelo_charter_se_trata_como_un_vuelo(c):
    """LO PIDIO EL LODGE: «en Opera aparecen descripciones como vuelos charter (vuelos
    privados); a estos aplican las mismas directrices de los vuelos normales, en tiempos,
    locaciones y demas funciones de la app».

    La nota real de la reserva decia «Entrada: Charter Seneca, llegando 1:50pm». Como no
    nombra Sierpe ni Drake, la reserva quedaba «sin confirmar»: sin punto no hay regla de
    hora, ni corrida de bote, ni bloque de llegada en el itinerario. Se lleva hasta el
    final: lo que lee el lector, la corrida del bote, la hora de Transporte y el papel
    del huesped. Y se prueba tambien como NO debe leerse: un charter que baja en Palmar
    no se manda a Drake."""
    base_limpia().close()
    import main
    import itinerario
    import opera_mapeo
    import pdf_parser
    usuario = {"usuario": "prueba", "rol": "admin"}

    leido = pdf_parser.leer_texto_de_reserva(
        "Entrada: Charter Seneca, llegando 1:50pm\nSalida: Charter 11am")
    c.igual(leido.get("punto_entrada"), "Drake", "el charter de llegada es por Drake")
    c.igual(leido.get("punto_entrada_sin_confirmar"), None,
            "y ya no queda pendiente de confirmar")
    c.igual(leido.get("vuelo_entrada"), "CHARTER", "con su vuelo: CHARTER")
    c.igual(leido.get("hora_vuelo_entrada"), "1:50 p.m.", "y su hora")
    c.igual(leido.get("hora_entrada_fija"), 0,
            "es un VUELO, no una recogida: se aplica la regla de los vuelos")
    c.igual((leido.get("punto_salida"), leido.get("vuelo_salida"),
             leido.get("hora_vuelo_salida")), ("Drake", "CHARTER", "11:00 a.m."),
            "la salida igual")

    # DESDE EL BLOQUE DE TRANSPORTE DE OPERA, que es el otro camino por donde llega.
    cruda = {"reservationIdList": [{"type": "Confirmation", "id": "720001"}],
             "roomStay": {"arrivalDate": "2026-12-26", "departureDate": "2026-12-30"},
             "reservationTransportation": {
                 "arrivalTransportation": {"description": "Charter Seneca, llegando 1:50pm"},
                 "departureTransportation": {"description": "Vuelo privado 11:00 am"}}}
    m = opera_mapeo.mapear(cruda)
    c.igual((m["punto_entrada"], m["vuelo_entrada"], m["punto_entrada_sin_confirmar"]),
            ("Drake", "CHARTER", None), "Opera: la llegada en charter es por Drake")
    c.igual((m["punto_salida"], m["vuelo_salida"]), ("Drake", "CHARTER"),
            "y «vuelo privado» tambien es un charter")

    # HASTA EL FINAL: el bote y el itinerario.
    r = reserva("720001", "22", "26-12-26", "30-12-26",
                **{k: leido.get(k) for k in (
                    "punto_entrada", "punto_salida", "vuelo_entrada", "vuelo_salida",
                    "hora_vuelo_entrada", "hora_vuelo_salida")})
    cargar([r])
    t = main.transporte(fecha="2026-12-26", user=usuario)
    e = next(f for f in t["entradas"] if str(f["conf_no"]) == "720001")
    c.igual(e["hora_efectiva"], "1:50 p.m.",
            "Transporte: en la llegada el bote espera al avion, como con un vuelo de linea")
    t = main.transporte(fecha="2026-12-30", user=usuario)
    s = next(f for f in t["salidas"] if str(f["conf_no"]) == "720001")
    c.igual(s["hora_efectiva"], "9:00 a.m.",
            "en la salida el bote sale dos horas antes del vuelo")
    conn = conexion()
    try:
        corr = tr.corridas(conn, "2026-12-26", "2026-12-26")
        c.cierto(any(x["punto"] == "Drake" and x["tipo"] == "entrada" for x in corr),
                 "y tiene su corrida de bote por Drake")
        filas, avisos = itinerario.construir_itinerario(
            itinerario.datos_de_reserva(conn, "720001"))
    finally:
        conn.close()
    texto = " ".join(str(v) for f in filas for v in f.values())
    c.cierto("Drake Bay Airport" in texto, "el itinerario lo lleva a la pista de Drake")
    c.cierto("Flight: CHARTER" in texto, "y le escribe el vuelo: CHARTER")
    c.cierto(not any("Sierpe o Drake" in a or "número de vuelo" in a for a in avisos),
             "sin avisos de punto ni de vuelo pendientes")

    # LO QUE NO: un charter que baja en otra pista no se adivina.
    otro = pdf_parser.leer_texto_de_reserva("Entrada: Charter a Palmar Sur 9am")
    c.igual(otro.get("punto_entrada"), None, "un charter a Palmar no se manda a Drake")
    c.cierto(otro.get("punto_entrada_sin_confirmar"),
             "queda pendiente de confirmar, como cualquier texto sin punto")
    c.igual(pdf_parser.leer_texto_de_reserva("Entrada: Charter, bote desde Sierpe")
            .get("punto_entrada"), "Sierpe", "si la nota nombra el punto, manda el punto")
    c.igual(pdf_parser.leer_texto_de_reserva("Entrada: Via Drake RZ1070 12:50")
            .get("vuelo_entrada"), "RZ1070", "el vuelo de linea sigue igual")


def el_vuelo_con_texto_entre_la_aerolinea_y_el_numero_se_lee(c):
    """LO REPORTO EL LODGE con la nota de un grupo de cinco cuartos (29-12 al 01-01):

        ENTRADA: Via Drake Charter 11:15
        SALIDA: Via Drake Sansa flight #5771@11:30

    El punto y las dos horas salian bien y el vuelo de salida quedaba VACIO, sin ningun
    error: el patron pedia el numero pegado a «Sansa», y aqui entre los dos va «flight #».
    Se lleva hasta el final —el lector, el bloque de transporte de Opera, el itinerario
    del huesped— y por el camino de las reservas QUE YA ESTAN en la base: el arreglo
    tiene que llegarles solo en la siguiente sincronizacion, sin tocar nada a mano.
    Y se prueba como NO debe leerse: un vuelo de otra aerolinea no se vuelve de Sansa, y
    una hora no se vuelve un numero de vuelo."""
    base_limpia().close()
    import contextlib
    import io
    import importer
    import itinerario
    import loader
    import opera_mapeo
    import opera_sync
    import pdf_parser

    # LA NOTA, TAL CUAL.
    nota = ("ENTRADA: Via Drake Charter 11:15\nSALIDA: Via Drake Sansa flight #5771@11:30\n"
            "---------------------------------\n")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    c.igual((leido.get("punto_entrada"), leido.get("vuelo_entrada"), leido.get("hora_vuelo_entrada")),
            ("Drake", "CHARTER", "11:15 a.m."), "la llegada: Drake, charter, 11:15")
    c.igual((leido.get("punto_salida"), leido.get("vuelo_salida"), leido.get("hora_vuelo_salida")),
            ("Drake", "RZ5771", "11:30 a.m."), "la salida: Drake, RZ5771, 11:30")

    # LAS OTRAS FORMAS de escribir lo mismo, y las de siempre, que no se pueden romper.
    for texto, vuelo in (("Sansa flight #5771", "RZ5771"), ("Sansa #5771", "RZ5771"),
                         ("Sansa Flight No. 5771", "RZ5771"), ("RZ-5771", "RZ5771"),
                         ("RZ #1070", "RZ1070"), ("Sansa vuelo nº 1052", "RZ1052"),
                         ("flight #5771", "RZ5771"), ("Vuelo 1068", "RZ1068"),
                         ("Via Drake Sansa RZ1069 @2: 45 PM", "RZ1069"),
                         ("SANSA Flight RZ1118 a las 11: 00 a.m", "RZ1118"),
                         ("Via Drake Sansa @RZ1071 1PM", "RZ1071"), ("Drake rz 1071 1 pm", "RZ1071"),
                         ("SANSA RZ 5771", "RZ5771"), ("Charter flight 1234", "CHARTER")):
        c.igual(pdf_parser.vuelo_de(texto), vuelo, f"«{texto}» -> {vuelo}")
    # LO QUE NO: inventar un vuelo es peor que dejarlo vacio para que alguien lo mire.
    for texto in ("Skyway flight 1234", "vuelo 1130 am", "flight 1130 hrs", "Via Drake 1130",
                  "Via Drake #5771", "Via Drake @11:30"):
        c.igual(pdf_parser.vuelo_de(texto), None, f"«{texto}» no es un vuelo de Sansa")

    # DESDE EL BLOQUE DE TRANSPORTE DE OPERA, el otro camino por donde llega.
    cruda = {"reservationIdList": [{"type": "Confirmation", "id": "720301"}],
             "roomStay": {"arrivalDate": "2026-12-29", "departureDate": "2027-01-01"},
             "reservationTransportation": {
                 "arrivalTransportation": {"description": "Via Drake Charter 11:15"},
                 "departureTransportation": {"description": "Via Drake Sansa flight #5771@11:30"}}}
    m = opera_mapeo.mapear(cruda)
    c.igual((m["punto_salida"], m["vuelo_salida"]), ("Drake", "RZ5771"),
            "Opera: la salida trae su vuelo")
    c.cierto(str(m["hora_vuelo_salida"] or "").startswith("11:30"), "y su hora")
    c.igual(m["vuelo_entrada"], "CHARTER", "y la llegada su charter")

    # LAS RESERVAS QUE YA ESTAN: se guardaron con el lector viejo, o sea sin vuelo. El
    # ciclo de Opera relee todo y firma lo que SALE de las reglas (opera_sync.huella_de):
    # con el lector corregido la firma cambia y la reserva se reescribe sola.
    def ciclo(r):
        """Un ciclo de la sincronizacion: armar el lote, quitar lo que no cambio, cargar."""
        with contextlib.redirect_stdout(io.StringIO()):
            lote = importer.build_review_batch_desde_reservas([dict(r)])
            saltadas = opera_sync._quitar_lo_que_no_cambio(lote)
            loader.load_batch(lote, fuente_pdf="Opera Cloud prueba",
                              marcar_ausentes_como_canceladas=False,
                              manda_en=comun.MANDA_OPERA, vistas_por_la_fuente=[dict(r)])
        return saltadas
    def guardado():
        conn = conexion()
        try:
            f = conn.execute("SELECT vuelo_entrada, vuelo_salida, substr(hora_vuelo_salida, 1, 5) "
                             "FROM reserva WHERE conf_no = '720301'").fetchone()
            return tuple(f) if f else None
        finally:
            conn.close()
    nueva = reserva("720301", "08", "29-12-26", "01-01-27",
                    **{k: m[k] for k in ("punto_entrada", "punto_salida", "vuelo_entrada",
                                         "vuelo_salida", "hora_vuelo_entrada", "hora_vuelo_salida",
                                         "punto_entrada_sin_confirmar", "punto_salida_sin_confirmar")})
    vieja = dict(nueva, vuelo_entrada=None, vuelo_salida=None)
    ciclo(vieja)
    c.igual(guardado(), (None, None, "11:30"), "asi quedo con el lector viejo: sin vuelos")
    c.igual(ciclo(vieja), 1, "(y un ciclo sin cambios no la reescribe: la firma es la misma)")
    c.igual(ciclo(nueva), 0, "con el lector corregido la firma cambia y la reserva NO se salta")
    c.igual(guardado(), ("CHARTER", "RZ5771", "11:30"),
            "la reserva existente queda corregida en la siguiente sincronizacion")

    # HASTA EL PAPEL DEL HUESPED: la salida lleva su vuelo y no queda aviso pendiente.
    conn = conexion()
    try:
        filas, avisos = itinerario.construir_itinerario(itinerario.datos_de_reserva(conn, "720301"))
    finally:
        conn.close()
    texto = " ".join(str(v) for f in filas for v in f.values())
    c.cierto("Flight: RZ5771" in texto, "el itinerario escribe el vuelo de salida: RZ5771")
    c.cierto("Flight: CHARTER" in texto, "y el charter de llegada")
    c.cierto(not any("número de vuelo" in a for a in avisos), "sin aviso de vuelo pendiente")


def el_bote_externo_se_puede_elegir_en_transporte(c):
    """LO REPORTO EL LODGE: «en asignar botes no aparece EXTERNO a pesar de que esta en el
    catalogo como una opcion».

    Los dos selectores de bote de Transporte —corridas y tours en bote— ofrecian solo los
    botes gestionados por el hotel. EXTERNO esta marcado como NO gestionado, y tiene que
    estarlo: esa marca es la que lo hace pedir voucher. En produccion EXTERNO estaba
    marcado como del hotel, la migracion de los vouchers lo corrigio, y desde entonces el
    filtro lo escondia.

    Se arranca de la base COMO ESTABA —EXTERNO del hotel—, se migra, y se llega hasta el
    final: el servidor lo manda, la pantalla lo ofrece, se asigna y pide su voucher."""
    import init_db
    limpiar()
    conn = conexion()
    conn.execute("UPDATE bote SET gestionado_por_hotel = 1 WHERE nombre = 'EXTERNO'")
    conn.commit()
    conn.close()
    init_db.init_db(reset=False)

    import main
    import vouchers
    usuario = {"usuario": "prueba", "rol": "admin"}
    cargar([reserva("720101", "05", "26-12-26", "30-12-26", punto_entrada="Sierpe",
                    punto_salida="Sierpe")])
    d = main.traslados_listar(fecha="2026-12-26", user=usuario)
    externo = next((b for b in d["botes"] if b["nombre"] == "EXTERNO"), None)
    c.cierto(externo, "el servidor manda EXTERNO en la lista de botes")
    c.igual((externo or {}).get("gestionado_por_hotel"), 0,
            "marcado como de fuera, que es lo que pide el voucher")

    # LA PANTALLA lo ofrece: los dos selectores usan la misma funcion, y esa funcion no
    # filtra por «del hotel».
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    fn = pantalla[pantalla.find("function opcionesDeBote("):]
    fn = fn[:fn.find("\n}")]
    c.cierto(fn, "existe la funcion de las opciones de bote")
    c.cierto(".filter(" not in fn, "y no deja fuera a ningun bote del catalogo")
    c.cierto("gestionado_por_hotel" in fn, "solo los ordena: los del hotel primero")
    c.igual(pantalla.count("const opcB = (actual) => opcionesDeBote(d.botes, actual);"), 2,
            "corridas y tours en bote usan las dos esa funcion")
    c.cierto("b.gestionado_por_hotel || b.nombre === actual" not in pantalla,
             "no queda el filtro viejo en ningun selector")

    # Y SE ASIGNA, y llega a vouchers.
    conn = conexion()
    try:
        corr = next(x for x in tr.corridas(conn, "2026-12-26", "2026-12-26")
                    if x["tipo"] == "entrada")
    finally:
        conn.close()
    import asyncio
    asyncio.run(main.traslados_asignar(
        {"fecha": "2026-12-26", "tipo": "entrada", "punto": corr["punto"],
         "hora": corr["hora"], "bote": "EXTERNO"}, user=usuario))
    conn = conexion()
    try:
        puesta = next(x for x in tr.corridas(conn, "2026-12-26", "2026-12-26")
                      if x["tipo"] == "entrada")
        pend = vouchers.pendientes(conn, "2026-12-26", "2026-12-26")
    finally:
        conn.close()
    c.igual(puesta.get("bote_nombre"), "EXTERNO", "la corrida queda con el bote EXTERNO")
    c.cierto(any(p["recurso"] == "bote" for p in pend),
             "y pide su voucher de bote externo")


PRUEBAS = [
    el_vuelo_charter_se_trata_como_un_vuelo,
    el_vuelo_con_texto_entre_la_aerolinea_y_el_numero_se_lee,
    el_bote_externo_se_puede_elegir_en_transporte,
    la_hora_que_solo_trae_otra_habitacion_del_grupo_se_comparte,
    un_vuelo_sin_hora_legible_se_avisa,
    por_sierpe_no_se_avisa_de_la_hora,
    el_terrestre_se_asigna_a_una_corrida_de_drake,
    por_sierpe_no_hay_transporte_terrestre,
    el_resumen_cuenta_el_terrestre_solo_donde_aplica,
    el_terrestre_sale_en_la_hoja_del_dia,
    el_terrestre_de_la_entrada_no_cae_en_el_renglon_del_que_sale,
    la_hoja_del_dia_se_dibuja_con_la_columna_nueva,
    el_catalogo_trae_a_jonathan_y_a_externo,
    la_base_ya_instalada_recibe_la_columna_del_terrestre,
    la_pantalla_dibuja_el_apartado_terrestre,
    los_que_van_a_la_misma_hora_van_juntos,
    horas_distintas_son_corridas_distintas,
    sierpe_y_drake_no_se_mezclan,
    la_entrada_y_la_salida_son_corridas_distintas,
    sierpe_usa_el_horario_fijo_del_bote,
    por_sierpe_la_hora_fija_manda_sobre_la_de_la_reserva,
    por_drake_el_ingreso_lleva_la_hora_del_vuelo_sin_tocar,
    una_recogida_en_otro_lodge_mantiene_su_hora,
    playa_agujitas_tambien_es_una_recogida,
    el_resumen_y_la_hoja_usan_la_misma_hora_que_transporte,
    se_puede_decir_que_la_hora_escrita_es_la_del_bote,
    el_vuelo_de_verdad_sigue_restando_dos_horas,
    una_recogida_no_se_junta_con_las_demas_salidas,
    el_que_no_tiene_hora_no_se_esconde,
    una_reserva_cancelada_sale_de_su_corrida,
    se_asigna_guia_y_bote_a_una_corrida,
    se_asigna_capitan_y_ayudante_a_una_corrida,
    nadie_va_de_capitan_y_de_ayudante_a_la_vez,
    sin_capitan_se_cuenta_pero_sin_ayudante_no,
    los_capitanes_del_lodge_estan_en_el_catalogo,
    solo_los_tours_que_llevan_bote_salen_en_transporte,
    el_tour_se_agrupa_por_fecha_tour_y_grupo,
    el_bote_se_le_pone_al_grupo_entero,
    el_guia_del_tour_no_se_toca_desde_transporte,
    nadie_va_de_capitan_y_de_ayudante_en_la_misma_salida_de_tour,
    un_tour_de_una_reserva_cancelada_no_pide_bote,
    la_modalidad_privada_llega_a_la_base,
    el_privado_y_el_compartido_son_dos_salidas,
    dos_habitaciones_ligadas_en_un_privado_no_son_un_choque,
    el_guia_de_una_habitacion_se_le_pone_a_las_que_viajan_con_ella,
    si_el_grupo_no_cabe_con_un_guia_no_se_le_extiende,
    dos_privados_de_huespedes_distintos_si_chocan,
    el_bote_del_privado_no_se_le_pone_al_compartido,
    la_capacidad_no_suma_el_privado_con_el_compartido,
    dos_privados_del_mismo_dia_no_van_en_el_mismo_bote,
    dos_compartidos_del_mismo_dia_SI_van_juntos,
    la_pesca_es_privada_aunque_llegue_por_la_nota,
    los_tours_terrestres_no_piden_bote,
    la_base_ya_instalada_tambien_se_corrige,
    un_tour_terrestre_no_sale_en_transporte,
    el_kayak_de_san_josecito_va_en_bote,
    la_base_ya_instalada_tambien_recibe_el_bote_del_kayak,
    la_pared_de_escalada_se_reconoce_por_su_nombre,
    el_dia_del_BT_sale_del_itinerario_no_del_texto,
    el_parser_recoge_el_BT_del_itinerario,
    el_BT_tambien_se_llama_transbordo,
    la_nota_del_BT_dice_con_quien_se_engancha,
    un_BT_no_se_pinta_como_una_salida,
    un_BT_sin_dia_no_se_inventa,
    el_BT_sale_en_transporte_y_se_le_asigna_capitan,
    el_BT_sale_en_el_itinerario_del_huesped,
    la_nota_interna_del_BT_no_llega_al_huesped,
    la_ida_y_vuelta_del_BT_es_una_sola_fila,
    el_BT_cae_en_su_hora_entre_los_tours_del_dia,
    el_BT_del_itinerario_se_lee_en_el_idioma_del_huesped,
    un_BT_sin_hora_pide_que_la_escriban,
    los_itinerarios_ya_guardados_reciben_el_bote,
    el_BT_de_una_cancelada_no_pide_bote,
    el_codigo_privado_del_catalogo_tambien_cuenta,
    dejar_sin_asignar_es_distinto_de_no_mandar_el_dato,
    no_se_asigna_a_un_punto_inventado,
    cambiar_la_hora_del_vuelo_deja_la_corrida_sin_asignar,
    se_avisa_si_no_cabe_la_gente_en_el_bote,
    un_bote_privado_no_tiene_tope,
    el_mismo_bote_puede_hacer_varios_viajes_al_dia,
    el_mismo_bote_no_puede_estar_en_dos_lados_a_la_vez,
    los_externos_se_pueden_repetir,
    la_misma_hora_escrita_distinto_es_la_misma_hora,
    las_corridas_salen_ordenadas_por_hora_real,
    sin_hora_no_se_inventan_choques,
    el_resumen_cuenta_lo_que_falta_cubrir,
]


if __name__ == "__main__":
    sys.exit(comun.correr("traslados", PRUEBAS))
