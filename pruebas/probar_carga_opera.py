"""Fija las reglas con las que entran a la base las actualizaciones de Opera.

POR QUÉ EXISTE ESTA SUITE. El 2026-09-07 el hotel reportó que las reservas no
aparecían en el restaurante —solo la habitación 7— y que en Reservas salían como
canceladas. La causa: la regla que marca CANCELADA lo que la fuente dejó de reportar
comparaba contra EL LOTE (lo que cambió en ese ciclo) en vez de contra EL UNIVERSO
(todo lo que la fuente vio). Opera carga solo lo que cambió, a propósito, así que
bastaba que una reserva del día cambiara para que las demás llegadas de esa fecha
quedaran canceladas. La que sobrevivía era justamente la que había cambiado.

Ese fallo no da ningún error: deja la agenda a medias y se ve plausible. Nadie lo nota
hasta que un huésped se presenta en la puerta y no está en la lista. De ahí que estas
comprobaciones estén escritas y no dependan de que alguien se acuerde de mirar.

Cada prueba nombra la regla que fija. Si una falla, el mensaje dice qué se rompió sin
tener que leer el código.
"""
import datetime
import inspect
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
from comun import alertas, base_limpia, cargar, conexion, estados, reserva  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOY = datetime.date.today()


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _pantalla():
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        return f.read()


LLEGADA = ddmmyy(HOY + datetime.timedelta(days=10))
SALIDA = ddmmyy(HOY + datetime.timedelta(days=13))


# ---------------------------------------------------------------------------

def un_lote_parcial_no_cancela_lo_que_la_fuente_sigue_viendo(c):
    """LA REGLA CENTRAL, y la que se rompió.

    Seis reservas llegan el mismo día. En el ciclo siguiente cambian cuatro. El lote
    trae esas cuatro; el universo sigue siendo las seis. Ninguna se cancela.

    El escenario está elegido para que la válvula NO pueda salvarlo: con 4 reportadas
    y 2 ausentes, 2 no es mayor que 4, así que la válvula se queda callada. Si alguien
    volviera a pasar el lote como universo, esta prueba falla — que es de lo que se
    trata.
    """
    conn = base_limpia()
    todas = [reserva(600000 + i, f"{i:02d}", LLEGADA, SALIDA) for i in range(1, 7)]
    cargar(todas, vistas=todas)
    c.igual(len(estados(conn)), 6, "las seis reservas entraron")

    cambiadas = [dict(r, opera_modificado_en="2026-09-08T08:00:00Z") for r in todas[:4]]
    cargar(cambiadas, vistas=todas)

    vivas = [k for k, v in estados(conn).items() if v != "CANCELADA"]
    c.igual(sorted(vivas), sorted(str(600000 + i) for i in range(1, 7)),
            "un lote parcial NO debe cancelar a las reservas que la fuente sigue viendo")
    c.igual(alertas(conn, "RESERVA_CANCELADA"), [],
            "no se debe inventar ningun aviso de cancelacion")
    conn.close()


def una_descarga_incompleta_no_cancela_nada(c):
    """Si no se pudo garantizar que la descarga vino completa, no se cancela.

    'No vino en el lote' solo significa 'cancelada' cuando se sabe que la lista estaba
    completa. Con una lista parcial significa 'falta'.
    """
    conn = base_limpia()
    todas = [reserva(610000 + i, f"{i:02d}", LLEGADA, SALIDA) for i in range(1, 5)]
    cargar(todas, vistas=todas)

    # Opera respondió a medias: solo se vio una, y 'completo' vino en False.
    cargar([todas[0]], vistas=[todas[0]], completo=False)

    c.igual(sorted(v for v in estados(conn).values()), ["POR INGRESAR"] * 4,
            "con la descarga incompleta no se debe cancelar ninguna")
    conn.close()


def la_valvula_frena_una_cancelacion_masiva(c):
    """La segunda línea: si desaparecieron más de las que la fuente reportó, no se toca nada.

    Es una red por si vuelve a colarse un error en el cálculo del universo. No debe
    saltar nunca con datos buenos, y cuando salta tiene que dejar aviso.
    """
    conn = base_limpia()
    todas = [reserva(620000 + i, f"{i:02d}", LLEGADA, SALIDA) for i in range(1, 6)]
    cargar(todas, vistas=todas)

    # Universo mal calculado: dice haber visto solo una de las cinco.
    cargar([todas[0]], vistas=[todas[0]])

    c.igual(sorted(set(estados(conn).values())), ["POR INGRESAR"],
            "la valvula debe dejar las reservas como estaban")
    c.igual(len(alertas(conn, "CANCELACION_SOSPECHOSA")), 1,
            "la valvula tiene que dejar un aviso, no callarse")
    conn.close()


def una_cancelacion_de_verdad_si_se_refleja(c):
    """Lo que NO se puede perder por protegerse: cuando Opera cancela, el sistema cancela.

    Una prueba que solo comprobara "no cancela nunca" se pasaría poniendo la regla en
    falso, y entonces una reserva cancelada de verdad seguiría ocupando mesa y bote.
    """
    conn = base_limpia()
    a, b = reserva(630001, "01", LLEGADA, SALIDA), reserva(630002, "02", LLEGADA, SALIDA)
    cargar([a, b], vistas=[a, b])

    # Opera reporta la 630002 como cancelada.
    b_cancelada = dict(b, res_status="CANCELADA",
                       opera_modificado_en="2026-09-08T09:00:00Z")
    cargar([b_cancelada], vistas=[a, b_cancelada])

    e = estados(conn)
    c.igual(e.get("630001"), "POR INGRESAR", "la que sigue viva no se toca")
    c.igual(e.get("630002"), "CANCELADA", "la que Opera cancelo tiene que quedar cancelada")
    conn.close()


def la_que_la_fuente_deja_de_reportar_se_cancela(c):
    """El caso del PDF: trae la hoja completa, así que su lote ES su universo.

    Sin 'vistas_por_la_fuente' la regla usa el lote. Eso es correcto para una fuente
    que entrega todo, y hay que dejarlo funcionando.
    """
    conn = base_limpia()
    todas = [reserva(640000 + i, f"{i:02d}", LLEGADA, SALIDA) for i in range(1, 6)]
    cargar(todas, vistas=todas)

    # El reporte actualizado ya no trae la 640005 ni la 640004; sí las otras tres.
    # Ausentes = 2, reportadas = 3, así que la valvula no se interpone.
    cargar(todas[:3], vistas=None, manda_en="TODO", fuente="Arrivals__Detailed.PDF")

    e = estados(conn)
    c.igual([e.get(f"64000{i}") for i in (1, 2, 3)],
            ["POR INGRESAR"] * 3, "las que el reporte sigue trayendo quedan vivas")
    c.igual([e.get("640004"), e.get("640005")], ["CANCELADA", "CANCELADA"],
            "las que el reporte completo dejo de traer se cancelan")
    # SIN CARTEL CUANDO NO QUEDA NADA. Estas dos reservas no tenian tours, ni entradas
    # compradas, ni amenidades ajustadas a mano: no hay nada que revisar, asi que el
    # aviso solo seria ruido que nadie puede cerrar. Lo pidio el lodge con la reserva
    # 598425862; las dos caras estan en el_huesped_que_se_fue_antes_no_deja_carteles y
    # en cuando_SI_queda_algo_el_aviso_lo_nombra.
    c.igual(len(alertas(conn, "RESERVA_CANCELADA")), 0,
            "y no dejan ningun cartel, porque no quedo nada que revisar")
    conn.close()


def una_reserva_que_revive_recupera_su_estado_y_retira_el_aviso(c):
    """Resurrección: la base la tenía por cancelada y la fuente la reporta viva.

    Pasa cuando la cancelación era falsa o cuando en Opera la reinstalaron. En los dos
    casos el aviso que quedó colgado ya no dice nada cierto.
    """
    conn = base_limpia()
    todas = [reserva(650000 + i, f"{i:02d}", LLEGADA, SALIDA) for i in range(1, 6)]
    cargar(todas, vistas=todas)
    # Se le deja algo que SI hay que revisar —una amenidad que alguien ajusto a mano—
    # para que la cancelacion genere aviso: desde que el aviso solo sale cuando queda
    # algo, sin esto no habria ninguno que retirar y la prueba no probaria nada.
    conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable,
                                       estado, editado_a_mano)
           VALUES ('650004','Botella de vino','Preparar','Restaurante','PENDIENTE',1)""")
    conn.commit()
    cargar(todas[:3], vistas=None, manda_en="TODO")     # cancela la 4 y la 5
    c.igual(estados(conn).get("650004"), "CANCELADA", "quedo cancelada para la prueba")
    c.cierto(alertas(conn, "RESERVA_CANCELADA"), "y con su aviso puesto")

    # Opera la vuelve a reportar viva.
    revivida = dict(todas[3], opera_modificado_en="2026-09-08T11:00:00Z")
    cargar([revivida], vistas=todas)

    c.igual(estados(conn).get("650004"), "POR INGRESAR",
            "la reserva que Opera reporta viva tiene que volver a estar viva")
    c.cierto(not any("650004" in m for m in alertas(conn, "RESERVA_CANCELADA")),
             "su aviso de cancelacion tiene que quedar retirado")
    conn.close()


def se_recarga_la_cancelada_que_opera_reporta_viva_aunque_no_haya_cambiado(c):
    """La salida del callejón sin salida.

    El ciclo normal solo procesa lo que cambió. Una reserva mal cancelada en la base
    cuya marca de Opera coincide se daría por "sin cambios" y no se volvería a mirar
    nunca: la cancelación falsa se quedaría puesta para siempre. Por eso el estado
    entra en la comparación, no solo la marca.
    """
    conn = base_limpia()
    import opera_sync

    viva = reserva(660001, "01", LLEGADA, SALIDA, marca="2026-09-01T10:00:00Z")
    mal_cancelada = reserva(660002, "02", LLEGADA, SALIDA, marca="2026-09-01T10:00:00Z")
    cargar([viva, mal_cancelada], vistas=[viva, mal_cancelada])
    conn.execute("UPDATE reserva SET res_status='CANCELADA' WHERE conf_no='660002'")
    conn.commit()

    # Opera reporta las dos vivas, con la MISMA marca que ya está guardada.
    nuevas, cambiadas, iguales = opera_sync._separar_por_cambio([viva, mal_cancelada])

    c.igual([r["conf_no"] for r in cambiadas], ["660002"],
            "la mal cancelada tiene que recargarse aunque su marca no haya cambiado")
    c.igual([r["conf_no"] for r in iguales], ["660001"],
            "la que esta bien y no cambio no se recarga")
    c.igual(nuevas, [], "ninguna es nueva")
    conn.close()


def el_nucleo_de_opera_no_borra_el_trabajo_de_recepcion(c):
    """Una fuente parcial escribe lo suyo y no toca lo demás.

    Es el otro fallo silencioso del mismo cargador: al sincronizar se perdían los
    tours, el régimen, las notas y el punto de embarque de una reserva con trabajo
    hecho. Sin dar error — la reserva quedaba correcta y el resto en blanco.
    """
    conn = base_limpia()
    r = reserva(670001, "01", LLEGADA, SALIDA)
    cargar([r], vistas=[r])

    conn.execute(
        """UPDATE reserva SET regimen='PENSION_COMPLETA', nota_ingreso='Llega en bote 6pm',
                              punto_entrada='SIERPE'
           WHERE conf_no='670001'""")
    conn.commit()

    # Un ciclo en el que Opera solo manda el núcleo (la propiedad dejó de entregar
    # los bloques de notas y paquetes).
    cambiada = dict(r, room_no="09", opera_modificado_en="2026-09-08T12:00:00Z")
    cargar([cambiada], vistas=[cambiada], manda_en="NUCLEO")

    f = dict(conn.execute(
        "SELECT room_no, regimen, nota_ingreso, punto_entrada FROM reserva "
        "WHERE conf_no='670001'").fetchone())
    c.igual(f["room_no"], "09", "el nucleo si se actualiza")
    c.igual(f["regimen"], "PENSION_COMPLETA", "el regimen no se debe borrar")
    c.igual(f["nota_ingreso"], "Llega en bote 6pm", "las notas no se deben borrar")
    c.igual(f["punto_entrada"], "SIERPE", "el punto de embarque no se debe borrar")
    conn.close()


def la_reserva_sin_detalle_no_pierde_lo_que_ya_sabia(c):
    """PASO EN PRODUCCION, en una sincronizacion real.

    De 375 reservas fallo el detalle de UNA —un error pasajero de la API— y esa reserva
    perdio de golpe el punto de embarque, la hora del vuelo, el regimen de comidas y sus
    tres notas. Todo eso vive en las Reservation Notes, que llegan SOLO por la consulta
    individual; el listado no las trae. Sin detalle esos campos valen None, y el cargador
    los escribia encima de lo que habia.

    Y el ciclo decia «OK, 1 detalle con error» y seguia. La reserva quedaba ahi, con su
    nombre y sus fechas correctos, y el resto en blanco — la forma de fallar que este
    cargador existe para evitar.
    """
    conn = base_limpia()
    r = reserva(670050, "01", LLEGADA, SALIDA)
    cargar([r], vistas=[r])
    conn.execute(
        """UPDATE reserva SET regimen='PENSION_COMPLETA', nota_ingreso='Llega en bote 6pm',
                              punto_salida='Drake', hora_vuelo_salida='2:45 p.m.',
                              vuelo_salida='RZ1069'
           WHERE conf_no='670050'""")
    conn.commit()

    # El ciclo siguiente: la reserva cambio de cuarto y su detalle NO llego.
    sin_detalle = dict(r, room_no="09", opera_modificado_en="2026-09-08T12:00:00Z")
    sin_detalle["_sin_detalle"] = True
    cargar([sin_detalle], vistas=[sin_detalle])

    f = dict(conn.execute(
        """SELECT room_no, regimen, nota_ingreso, punto_salida, hora_vuelo_salida
             FROM reserva WHERE conf_no='670050'""").fetchone())
    c.igual(f["room_no"], "09", "el nucleo SI se pone al dia: eso si llego")
    c.igual(f["regimen"], "PENSION_COMPLETA", "el regimen no se borra")
    c.igual(f["nota_ingreso"], "Llega en bote 6pm", "las notas no se borran")
    c.igual(f["punto_salida"], "Drake", "el punto de embarque no se borra")
    c.igual(f["hora_vuelo_salida"], "2:45 p.m.", "ni la hora del vuelo")
    conn.close()


def con_detalle_la_reserva_si_se_actualiza_entera(c):
    """La contraparte, que es la que evita pasarse: cuando el detalle SI llega, lo que
    diga manda. Sin esto, «no borrar nunca» congelaria la reserva para siempre."""
    conn = base_limpia()
    r = reserva(670051, "01", LLEGADA, SALIDA)
    cargar([r], vistas=[r])
    conn.execute("UPDATE reserva SET punto_salida='Drake' WHERE conf_no='670051'")
    conn.commit()

    # Ahora Opera dice que ya no va por Drake, y su detalle SI llego.
    cambiada = dict(r, punto_salida=None, opera_modificado_en="2026-09-09T12:00:00Z")
    cargar([cambiada], vistas=[cambiada])
    c.igual(dict(conn.execute(
        "SELECT punto_salida FROM reserva WHERE conf_no='670051'").fetchone())["punto_salida"],
        None, "lo que Opera dice hoy manda cuando su detalle llego")
    conn.close()


def la_hoja_del_restaurante_solo_cuenta_las_reservas_vivas(c):
    """De punta a punta: es la pantalla donde el hotel vio el problema.

    El reparto excluye lo CANCELADA, así que una cancelación falsa se ve como una hoja
    a medias. Se comprueba aquí para que la conexión entre las dos cosas quede fijada.
    """
    conn = base_limpia()
    import restaurantes

    llega, sale = ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=3))
    todas = [reserva(680000 + i, f"{i:02d}", llega, sale, adl=2) for i in range(1, 5)]
    cargar(todas, vistas=todas)

    d = restaurantes.distribuir(conn, HOY)
    en_cena = sorted(x["room_no"] for x in
                     d["cena"]["terra_kitchen"] + d["cena"]["bar_el_bosque"])
    c.igual(en_cena, ["01", "02", "03", "04"], "las cuatro vivas van a la cena")
    c.igual(d["cena"]["total"], 8, "y suman sus 8 pax")

    conn.execute("UPDATE reserva SET res_status='CANCELADA' WHERE conf_no='680002'")
    conn.commit()

    d = restaurantes.distribuir(conn, HOY)
    en_cena = sorted(x["room_no"] for x in
                     d["cena"]["terra_kitchen"] + d["cena"]["bar_el_bosque"])
    c.igual(en_cena, ["01", "03", "04"], "una cancelada desaparece de la cena")
    c.igual(d["cena"]["total"], 6, "y su pax deja de contar")
    conn.close()


def una_cancelada_sale_de_la_operacion(c):
    """Lo pidio el lodge: «todas las reservas que esten canceladas, es mejor que no
    aparezcan en la operacion».

    Y tenia mas razon de la que parece. Medido sobre la ventana real: la alerta «PNC el
    27 de noviembre tiene 14 pax, hacen falta 2 guias» salia de SIETE reservas canceladas
    y NINGUNA viva. Recepcion iba a repartir dos guias para un tour al que no va nadie.

    Se comprueban los DOS caminos de cancelacion, porque son distintos: la que llega ya
    cancelada en el lote, y la que se cancela porque la fuente dejo de reportarla."""
    conn = base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=4))

    dia = (HOY + datetime.timedelta(days=1)).strftime("%d")
    con_tour = {"operacion": [{"dia": dia, "tour": "PNC"}],
                "notas": "Favor colocar cuna en la habitacion"}
    a = dict(reserva(690001, "01", llega, sale, adl=2), **con_tour)
    b = dict(reserva(690002, "02", llega, sale, adl=2), **con_tour)
    cargar([a, b], vistas=[a, b])

    def cuenta(tabla, conf):
        return conn.execute(f"SELECT COUNT(*) n FROM {tabla} WHERE conf_no = ?",
                            (conf,)).fetchone()["n"]

    c.cierto(cuenta("tour_asignado", "690001") > 0, "la viva tiene su tour")
    c.cierto(cuenta("tour_asignado", "690002") > 0, "y la otra tambien, por ahora")
    c.cierto(cuenta("amenidad_tarea", "690002") > 0, "y su amenidad")

    # --- Camino 1: Opera la reporta CANCELADA ---
    b_cancelada = dict(b, res_status="CANCELADA")
    cargar([b_cancelada], vistas=[a, b_cancelada])

    c.igual(cuenta("tour_asignado", "690002"), 0,
            "la cancelada deja de ocupar la agenda de tours")
    c.igual(cuenta("amenidad_tarea", "690002"), 0,
            "y deja de pedirle trabajo a un departamento")
    c.igual(cuenta("itinerario", "690002"), 0, "y su itinerario no se le muestra a nadie")
    c.cierto(cuenta("tour_asignado", "690001") > 0,
            "pero la que sigue viva conserva el SUYO")

    # --- Camino 2: la fuente deja de reportarla ---
    cargar([a], vistas=[a])
    c.igual(estados(conn).get("690002"), "CANCELADA", "sigue cancelada")
    c.igual(cuenta("tour_asignado", "690002"), 0, "y sigue fuera de la agenda")
    conn.close()


def el_huesped_que_se_fue_antes_no_deja_carteles(c):
    """EL CASO DE LA RESERVA 598425862: salio antes y desaparecio de Opera.

    El sistema lo detecto bien —la cancelo y le quito los tours— pero dejaba un aviso que
    decia «Revisar tours y entradas asociadas», o sea una instruccion imposible: los tours
    se acababan de quitar solos. Y como no hay forma de cerrar un aviso a mano, se quedaba
    en pantalla para siempre. Lo reporto el lodge: «mejor que no aparezca ya la reserva
    para no causar confusion».
    """
    conn = base_limpia()
    llega, sale = ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=4))
    dia = (HOY + datetime.timedelta(days=1)).strftime("%d")
    con_tour = {"operacion": [{"dia": dia, "tour": "PNC"}]}
    a = dict(reserva(598425862, "05", llega, sale, adl=1), **con_tour)
    b = dict(reserva(690099, "08", llega, sale, adl=2), **con_tour)
    cargar([a, b], vistas=[a, b])

    # Una cita de spa confirmada, como la tendria cualquier huesped de varios dias.
    conn.execute(
        """INSERT INTO spa_cita (conf_no, room_no, nombre_huesped, servicio_codigo,
                                 fecha, hora, estado)
           VALUES ('598425862','05','Trodel/Lisa','JUNGLE',?,'10:00','CONFIRMADA')""",
        ((HOY + datetime.timedelta(days=2)).isoformat(),))
    conn.commit()

    # Opera deja de reportarla.
    cargar([b], vistas=[b])

    c.igual(estados(conn).get("598425862"), "CANCELADA", "el sistema la detecta")
    c.igual(conn.execute(
        "SELECT COUNT(*) n FROM tour_asignado WHERE conf_no='598425862'").fetchone()["n"],
        0, "y le quita los tours, que es lo que ya hacia bien")
    c.igual(alertas(conn, "RESERVA_CANCELADA"), [],
            "y NO deja ningun cartel: no quedaba nada que revisar")

    # La cita del spa no se queda apartada para alguien que ya no esta.
    cita = dict(conn.execute(
        "SELECT estado, cancelada_motivo FROM spa_cita WHERE conf_no='598425862'").fetchone())
    c.igual(cita["estado"], "CANCELADA", "la cita del spa se cancela con la reserva")
    c.cierto("sistema" in (cita["cancelada_motivo"] or ""),
             "diciendo por que, que es lo que el spa lee")

    # Y la agenda de tours no la enseña por ninguna via.
    import main
    agenda = main.agenda(desde=HOY.isoformat(),
                         hasta=(HOY + datetime.timedelta(days=6)).isoformat(),
                         user={"usuario": "pruebas"})
    c.cierto(all(g["conf_no"] != "598425862" for g in agenda),
             "no sale en la pantalla de tours")
    conn.close()


def cuando_SI_queda_algo_el_aviso_lo_nombra(c):
    """La otra mitad: callarse del todo seria perder lo unico que no se puede deshacer
    solo —una entrada del parque ya pagada que contaba a ese huesped—."""
    conn = base_limpia()
    llega, sale = ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=4))
    dia = (HOY + datetime.timedelta(days=1)).strftime("%d")
    con_tour = {"operacion": [{"dia": dia, "tour": "PNC"}]}
    a = dict(reserva(690201, "05", llega, sale, adl=1), **con_tour)
    b = dict(reserva(690202, "08", llega, sale, adl=2), **con_tour)
    cargar([a, b], vistas=[a, b])

    # Recepcion ya compro la entrada del parque, y ese tour quedo apuntado a ella.
    conn.execute("UPDATE tour_asignado SET conf_entrada_sinac = '202125' "
                 "WHERE conf_no = '690201'")
    conn.commit()

    cargar([b], vistas=[b])

    avisos = alertas(conn, "RESERVA_CANCELADA")
    c.igual(len(avisos), 1, "ahi si hay aviso")
    c.cierto("202125" in avisos[0],
             "y nombra la entrada comprada, que es lo unico que hay que revisar")
    c.cierto("Revisar tours" not in avisos[0],
             "ya no manda revisar unos tours que el mismo acaba de quitar")
    conn.close()


def una_cancelada_no_se_lleva_el_trabajo_ya_hecho(c):
    """Si recepcion ya preparo el vino o ya dio la amenidad por hecha, ese registro NO
    desaparece porque la reserva se caiga: es la prueba de que se hizo."""
    conn = base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(690010, "05", llega, sale, adl=2),
             notas="Botella de vino de cortesia para la pareja")
    cargar([r], vistas=[r])

    hechas = conn.execute(
        "SELECT COUNT(*) n FROM amenidad_tarea WHERE conf_no='690010'").fetchone()["n"]
    c.cierto(hechas > 0, "la amenidad entro")
    conn.execute("UPDATE amenidad_tarea SET estado='HECHA' WHERE conf_no='690010'")
    conn.commit()

    r_cancelada = dict(r, res_status="CANCELADA")
    cargar([r_cancelada], vistas=[r_cancelada])

    quedan = conn.execute(
        "SELECT COUNT(*) n FROM amenidad_tarea WHERE conf_no='690010'").fetchone()["n"]
    c.igual(quedan, hechas, "lo que ya se hizo se queda como registro")
    conn.close()


def el_grupo_toma_el_itinerario_de_la_nota_de_su_PM(c):
    """Opera guarda la info de un grupo en la nota de su habitacion ficticia —la PM,
    'posting master'—, no en la de cada cuarto. El sistema filtra las PM a proposito
    (nadie duerme ahi), asi que esa informacion se perdia entera.

    Medido con el grupo INTREPID del 11 de noviembre: nueve habitaciones del bloque
    835457, las nueve con la nota VACIA, y la PM del cuarto 9000 con el itinerario
    completo. Recepcion veia nueve cuartos sin tours, sin regimen y sin punto."""
    import opera_mapeo as om

    NOTA_PM = ("PAQUETE 4D/3N+FULL BOARD\n"
               "PNC+CIS+NW\n"
               "-------------------------------\n"
               "INGRESO: Via Sierpe\n"
               "SALIDA: Via Sierpe\n"
               "------------------------------\n"
               "OPERACION:\n\n"
               "11: INGRESO\n12: CIS\n13: PNC\n14: SALIDA\n\n"
               "------------------------------\n"
               "NOTAS:\n\n11 PAX TOTALES PARA LOS TOURS")

    # Una habitacion del grupo, sin nota propia.
    hab = {"conf_no": "599046363", "room_no": "09", "block_code": "835457",
           "arr_date": "11-11-26", "dep_date": "14-11-26"}
    c.igual(hab.get("itinerario_leido"), None, "empieza sin itinerario")

    aplicada = om.aplicar_nota_del_bloque(hab, NOTA_PM)
    c.igual(aplicada, True, "se le aplica la nota de su grupo")
    c.igual(hab.get("nota_del_bloque"), True, "y queda marcado de donde vino")
    c.cierto(hab.get("itinerario_leido"), "ahora SI tiene itinerario")
    # 'CIS' es el codigo 2027 del snorkel de Isla del Caño, y el lector lo traduce al
    # tour que el lodge ya opera. Que llegue como SNORKEL y no como CIS es lo correcto:
    # si entrara como CIS saldria una salida nueva al lado de la de siempre.
    tours = sorted({o["tour"] for o in (hab.get("operacion") or [])})
    c.igual(tours, ["PNC", "SNORKEL"], "con los tours del grupo, ya traducidos")
    c.cierto("Via Sierpe" in NOTA_PM and hab.get("punto_entrada") == "Sierpe",
             "y su punto de embarque")

    # EL REGIMEN TAMBIEN. 'texto_completo' es de donde el importador lo saca, y se arma
    # en incorporar_detalle, que ya corrio: sin rehacerlo, la habitacion recibia los
    # tours del grupo pero no su «+FULL BOARD», y en la hoja del restaurante salia
    # «sin dato». Paso de verdad con la hab 13 del grupo INTREPID.
    import importer
    c.igual(importer.detectar_regimen(hab), "PENSION_COMPLETA",
            "y el regimen del paquete del grupo")

    # LA NOTA PROPIA MANDA: una habitacion que ya tiene su itinerario no se toca.
    propia = {"conf_no": "599046999", "block_code": "835457",
              "arr_date": "11-11-26", "itinerario_leido": True,
              "operacion": [{"dia": "12", "tour": "SNORKEL"}]}
    c.igual(om.aplicar_nota_del_bloque(propia, NOTA_PM), False,
            "la que ya tiene itinerario propio no se pisa")
    c.igual([o["tour"] for o in propia["operacion"]], ["SNORKEL"],
            "y conserva SUS tours, no los del grupo")

    # EL ROOMING DE LA PM NO SE LE PONE A NADIE. Casi todo lo del grupo si es de cada
    # habitacion —el itinerario, el punto, el regimen son los mismos para todos— pero la
    # lista de nombres es del GRUPO ENTERO: copiarla dejaria a cada cuarto diciendo que
    # duermen en el los cinco. Comprobado: con cinco nombres en la nota de la PM, las
    # habitaciones 12, 13 y 17 acababan las tres con los mismos cinco, y encima pisando
    # el rooming propio, que era el bueno. Quien duerme en que cuarto no esta en la nota.
    CON_ROOMING = (NOTA_PM.replace("OPERACION:", "ROOMING:\n\n"
                                   "Lawrence Portnoy 111111111\n"
                                   "Alex Portnoy 222222222\n"
                                   "Jennifer Gibbens 333333333\n\n"
                                   "OPERACION:"))
    import pdf_parser
    c.igual(len(pdf_parser.leer_texto_de_reserva(CON_ROOMING).get("rooming") or []), 3,
            "la nota de prueba SI trae tres nombres (si no, esto no probaria nada)")

    suya = {"conf_no": "599046364", "room_no": "12", "block_code": "835457",
            "arr_date": "11-11-26",
            "rooming": [{"nombre": "Portnoy/Alex", "pasaporte": None}]}
    om.aplicar_nota_del_bloque(suya, CON_ROOMING)
    c.igual([g["nombre"] for g in suya["rooming"]], ["Portnoy/Alex"],
            "la habitacion conserva SU rooming, no el de todo el grupo")
    c.cierto(suya.get("itinerario_leido"),
             "y aun asi recibe el itinerario del grupo, que si es suyo")

    sin_nada = {"conf_no": "599046365", "room_no": "17", "block_code": "835457",
                "arr_date": "11-11-26"}
    om.aplicar_nota_del_bloque(sin_nada, CON_ROOMING)
    c.igual(sin_nada.get("rooming"), None,
            "y a la que no trae ninguno no se le inventan los del grupo")


# ---------------------------------------------------------------------------
# Los dos relojes: la pasada corta y el recorrido profundo
#
# LO PIDIO EL LODGE: «que los cambios que se hagan en Opera se actualicen de forma
# inmediata en la app y que cada 30 minutos ya haga el recorrido profundo de todo».
# Antes habia un solo reloj y las dos cosas eran la misma: una reserva editada tardaba
# hasta 37 minutos en verse —hasta media hora de espera mas los 7,5 que tarda el
# recorrido—, y recepcion no tenia como saber si lo que miraba era de ahora o de hace
# media hora.
# ---------------------------------------------------------------------------

# Un momento cualquiera del reloj del servidor. El estado arranca en 0 —«nunca»— igual
# que en el bucle de verdad, asi que la primera vuelta siempre toca.
T0 = 1_000_000.0


def _reloj_de_prueba(**cambios):
    """({profundo, corto}, cfg, lo corrido, una vuelta). Sin dormir ni llamar a Opera."""
    import opera_sync as osync
    estado = {"profundo": 0.0, "corto": 0.0}
    cfg = {"intervalo_minutos": 30, "minutos_entre_cambios": 3}
    cfg.update(cambios)
    hechos = []

    def vuelta(segundo, termina_en=None):
        """La vuelta del bucle en el segundo `segundo`; el ciclo tarda hasta `termina_en`."""
        fin = T0 + (termina_en if termina_en is not None else segundo)
        return osync._una_vuelta(estado, cfg, T0 + segundo,
                                 lambda solo: hechos.append(solo), reloj=lambda: fin)

    return estado, cfg, hechos, vuelta


def el_reloj_corto_trae_los_cambios_entre_recorridos(c):
    _estado, _cfg, hechos, vuelta = _reloj_de_prueba()

    c.igual(vuelta(0), "PROFUNDO", "la primera vuelta es el recorrido profundo")
    c.igual(vuelta(3 * 60), "CORTO", "a los 3 minutos sale la pasada de cambios")
    c.igual(vuelta(5 * 60), None, "a los 5 no toca ninguna de las dos")
    c.igual(vuelta(30 * 60), "PROFUNDO",
            "y a la media hora vuelve el recorrido profundo")
    c.igual(hechos, [False, True, False],
            "el profundo relee todo y la corta solo pide los cambios")


def cuando_los_dos_tocan_manda_el_profundo(c):
    """Correr los dos seria pedirle a Opera dos veces lo mismo: el profundo hace todo lo
    que hace el corto y mas."""
    _estado, _cfg, hechos, vuelta = _reloj_de_prueba()

    vuelta(0)
    hechos.clear()
    # A la media hora tocan los dos: el profundo lleva 30 minutos y el corto tambien.
    c.igual(vuelta(30 * 60), "PROFUNDO", "manda el profundo")
    c.igual(hechos, [False], "y la pasada corta no se corre ademas")


def la_pasada_corta_espera_a_que_el_profundo_termine(c):
    """EL RECORRIDO PROFUNDO TARDA 7,5 MINUTOS, y el corto son 3.

    Si el corto contara desde que el profundo EMPEZO, al terminarlo saldria una pasada
    en el acto —a preguntar por lo que el profundo acaba de leer— y otra a los 3
    minutos. Cuenta desde que termino.
    """
    _estado, _cfg, hechos, vuelta = _reloj_de_prueba()

    vuelta(0, termina_en=450)          # arranca en el minuto 0 y termina en el 7:30
    hechos.clear()
    c.igual(vuelta(460), None, "recien terminado el profundo no sale ninguna corta")
    c.igual(vuelta(629), None, "ni a los 2:59 de haber TERMINADO")
    c.igual(vuelta(631), "CORTO", "a los 3 minutos de haber terminado, si")


def en_cero_la_pasada_corta_se_apaga(c):
    """Es la vuelta atras: quedarse solo con el recorrido profundo, como estaba."""
    _estado, _cfg, hechos, vuelta = _reloj_de_prueba(minutos_entre_cambios=0)

    vuelta(0)
    hechos.clear()
    for minuto in (3, 10, 28):
        c.igual(vuelta(minuto * 60), None,
                f"en 0 no sale ninguna pasada corta (minuto {minuto})")
    c.igual(hechos, [], "y no se llamo a Opera ni una vez")


def la_pasada_corta_no_le_roba_el_turno_al_repaso(c):
    """EL FALLO SILENCIOSO QUE ESTO EVITA.

    `_toca_repaso_completo` marca el momento en cuanto contesta que si. Si la pasada
    corta se lo preguntara, se daria por hecho un repaso que NADIE hizo: el reloj de las
    12 horas se reiniciaria sin haber releido ni una reserva, y asi para siempre.

    No da ningun error — simplemente el repaso de seguridad deja de existir.
    """
    import opera_sync as osync
    cfg = {"horas_repaso_completo": 12, "releer_todo_cada_ciclo": False}

    osync._ultimo_repaso["cuando"] = 0.0
    fuente = inspect.getsource(osync._sincronizar)
    corte = fuente.find("solo_cambios:")
    pregunta = fuente.find("_toca_repaso_completo(")
    c.cierto(corte > 0 and pregunta > corte,
             "la salida por 'solo_cambios' va DELANTE de la pregunta por el repaso")

    # Y que la pregunta siga marcando el momento, que es de donde sale el peligro.
    c.cierto(osync._toca_repaso_completo(cfg), "con el reloj en cero, toca repaso")
    c.cierto(not osync._toca_repaso_completo(cfg),
             "y en cuanto contesta que si, marca el momento y no se repite")


def la_pasada_corta_callada_no_ensucia_el_historial(c):
    """El historial se guarda recortado a los ultimos ciclos y esta para responder
    «¿sincronizo ayer?». Anotando tambien las pasadas cortas pasaria de cubrir veinte
    dias a cubrir uno, y esa pregunta se quedaria sin respuesta.
    """
    import opera_sync as osync
    sin_cambios = {"estado": "SIN_CAMBIOS"}
    c.cierto(osync._es_una_pasada_callada(sin_cambios, True),
             "una pasada corta que no encontro nada no se anota")
    c.cierto(not osync._es_una_pasada_callada(sin_cambios, False),
             "pero el recorrido profundo si, aunque no encuentre nada: es el que "
             "responde «sincronizo ayer»")
    for estado in ("OK", "SIN_CONEXION", "SIN_CONFIGURAR", "SIN_RESERVAS"):
        c.cierto(not osync._es_una_pasada_callada({"estado": estado}, True),
                 f"una pasada corta que {estado} si se anota")


def el_ritmo_se_puede_cambiar_desde_la_pantalla(c):
    """LA PUERTA LO ACEPTABA Y LA PANTALLA NO LO OFRECIA. Para cambiar el intervalo habia
    que entrar al archivo de configuracion del servidor, donde el lodge no entra: un
    ajuste que solo puede hacer quien tiene la llave del servidor no existe."""
    import main
    fuente = inspect.getsource(main.opera_config)
    c.cierto('"minutos_entre_cambios", 0, 1440' in fuente,
             "la puerta acota el reloj corto, y su minimo es 0 —que es apagarlo—")

    pantalla = _pantalla()
    # SE BUSCA QUIEN LA LLAMA, NO QUE EXISTA: 'operaGuardarRitmo()' a secas tambien sale
    # en 'async function operaGuardarRitmo()', asi que una pantalla sin boton pasaba la
    # prueba —la funcion quedaba escrita y nadie la llamaba nunca—.
    c.cierto('onclick="operaGuardarRitmo()"' in pantalla,
             "la pantalla tiene el boton, y el boton llama a la funcion")
    c.cierto('id="opera-corto"' in pantalla and 'id="opera-profundo"' in pantalla,
             "y las dos casillas, no solo una")

    i = pantalla.find("async function operaGuardarRitmo")
    bloque = pantalla[i:i + 1400] if i > 0 else ""
    c.cierto("minutos_entre_cambios:" in bloque and "intervalo_minutos:" in bloque,
             "manda los dos valores")
    # SE DICE LO QUE QUEDO, NO LO QUE SE PIDIO: el servidor acota, y escribir 1 para que
    # se guarde 5 sin decirlo es como alguien acaba creyendo que lo configuro y no.
    c.cierto("r.config" in bloque,
             "y el aviso sale de lo que el servidor guardo, no de lo que se tecleo")


# ---------------------------------------------------------------------------
# Releer todo cada ciclo sin reescribir todo
# ---------------------------------------------------------------------------

def _escribir(datos, vistas=None):
    """Una vuelta del ciclo: aplica las reglas, descarta lo que no cambio, y guarda.

    Es el mismo camino que usa opera_sync, con sus dos piezas en el mismo orden.
    Devuelve cuantas reservas se saltaron por no haber cambiado.
    """
    import contextlib
    import io
    from importer import build_review_batch_desde_reservas
    from loader import load_batch
    import opera_sync as osync

    copia = [dict(d) for d in datos]
    with contextlib.redirect_stdout(io.StringIO()):
        lote = build_review_batch_desde_reservas(copia)
        saltadas = osync._quitar_lo_que_no_cambio(lote)
        load_batch(lote, fuente_pdf="prueba", marcar_ausentes_como_canceladas=False,
                   manda_en=comun.MANDA_OPERA,
                   vistas_por_la_fuente=vistas if vistas is not None else copia)
    return saltadas


def _cuantos_cambios(conn):
    return conn.execute("SELECT COUNT(*) n FROM sync_log").fetchone()["n"]


def releer_lo_mismo_no_reescribe_nada(c):
    """LA PIEZA QUE HACE POSIBLE RELEERLO TODO CADA MEDIA HORA.

    Lo pidio el lodge: «que cada 30 minutos, cuando actualiza el sistema, lea todas las
    reservas, notas, alertas, PM si hay y actualizaciones». Leerlo todo esta bien;
    reescribirlo todo, no: cada UPDATE de 'reserva' deja una fila en sync_log, que es lo
    que miran todas las pantallas abiertas para saber si tienen que refrescarse.
    Reescribir las 451 reservas de la ventana cada media hora refrescaria solas todas
    las pantallas del lodge, cada media hora, sin que nada hubiera cambiado.
    """
    conn = base_limpia()
    conn.close()
    lote = [dict(reserva(75001, "11", LLEGADA, SALIDA, adl=2),
                 punto_entrada="Sierpe"),
            dict(reserva(75002, "12", LLEGADA, SALIDA, adl=2))]

    c.igual(_escribir(lote), 0, "la primera vuelta escribe las dos")
    conn = conexion()
    antes = _cuantos_cambios(conn)
    guardadas = conn.execute("SELECT COUNT(*) n FROM reserva WHERE huella_opera "
                             "IS NOT NULL").fetchone()["n"]
    conn.close()
    c.igual(guardadas, 2, "y les deja su firma")
    c.cierto(antes > 0, "y queda anotado el cambio")

    # Segunda vuelta con EXACTAMENTE lo mismo.
    c.igual(_escribir(lote), 2, "la segunda no escribe ninguna")
    conn = conexion()
    c.igual(_cuantos_cambios(conn), antes,
            "y las pantallas no se enteran de nada, porque nada cambio")
    conn.close()


def un_cambio_de_verdad_si_se_escribe(c):
    """La otra mitad: la firma no puede convertirse en un candado.

    Si cambia cualquier cosa de la reserva —la habitacion, una nota, una alerta nueva en
    Opera— la firma cambia y la reserva se vuelve a escribir.
    """
    conn = base_limpia()
    conn.close()
    base = dict(reserva(75010, "11", LLEGADA, SALIDA, adl=2))
    _escribir([base])

    for que, cambio in (("la habitacion", {"room_no": "14"}),
                        ("los pax", {"adl": 4}),
                        ("una nota", {"notas": "Alergia al mani"}),
                        ("una alerta de Opera", {"alertas_opera": [
                            {"codigo": "FRONT_DESK", "para_cocina": False,
                             "texto": "El transporte llega a la 1 pm"}]})):
        c.igual(_escribir([dict(base, **cambio)]), 0,
                f"si cambia {que}, se vuelve a escribir")
        # Y vuelve a quedar quieta con el valor nuevo.
        c.igual(_escribir([dict(base, **cambio)]), 1,
                f"y despues de {que} se queda quieta otra vez")


def la_firma_sale_de_lo_que_se_guarda_y_no_de_lo_que_manda_opera(c):
    """SE FIRMA LA SALIDA, NO LA ENTRADA, y esto es lo que lo mantiene honesto.

    Firmando el JSON que manda Opera, el dia que se corrige una REGLA —como la del
    regimen, la semana pasada— las reservas tendrian la misma firma y la correccion no
    llegaria nunca a la base: habria que acordarse de invalidar las firmas a mano.
    Firmando lo que se iba a escribir, un cambio de regla cambia la firma solo.
    """
    import opera_sync as osync

    item = {"reserva": {"conf_no": "75020", "room_no": "11", "regimen": "SOLO_DESAYUNO"},
            "needs_review": False}
    otro = {"reserva": {"conf_no": "75020", "room_no": "11",
                        "regimen": "PENSION_COMPLETA"},
            "needs_review": False}
    c.cierto(osync.huella_de(item), "una reserva se puede firmar")
    c.igual(osync.huella_de(item), osync.huella_de(dict(item)),
            "la misma reserva da la misma firma")
    c.cierto(osync.huella_de(item) != osync.huella_de(otro),
             "y un regimen distinto da otra firma")
    # El orden de las llaves no puede cambiarla: los diccionarios se arman en sitios
    # distintos y en Python el orden es el de insercion.
    revuelto = {"needs_review": False, "reserva": dict(
        reversed(list(item["reserva"].items())))}
    c.igual(osync.huella_de(revuelto), osync.huella_de(item),
            "y el orden de las llaves no cuenta")
    # Lo que no se pueda firmar se escribe: ante la duda, escribir de mas.
    c.igual(osync.huella_de({"reserva": {"x": object()}}) is None, False,
            "lo raro se firma igual, por su texto")


# ---------------------------------------------------------------------------
# El regimen: que comidas trae pagadas la reserva
# ---------------------------------------------------------------------------

def _detalle(plan, comidas, dias=4):
    """Un detalle de Opera con su plan de tarifa y sus paquetes de comida.

    Se arma con la forma REAL que devuelve Opera —medida sobre la propiedad el 16 de
    noviembre—: los paquetes cuelgan de 'reservationPackages' y cada noche es una
    entrada de 'scheduleList'.
    """
    codigos = {"desayuno": "BRFWEB", "almuerzo": "LUNWEB", "cena": "DINWEB"}
    nombres = {"desayuno": "Breakfast Included Web", "almuerzo": "Lunch Included Web",
               "cena": "Dinner Included Web"}
    paquetes = []
    for comida in comidas:
        paquetes.append({
            "packageCode": codigos[comida],
            "packageHeaderType": {"primaryDetails": {"description": nombres[comida]}},
            # Las mismas banderas que trae una comida INCLUIDA en la tarifa. Opera no
            # distingue una cosa de la otra: esta medido, y es justo lo que obliga a
            # mirar el plan de tarifa.
            "postingAttributes": {"addToRate": False},
            "scheduleList": [{"consumptionDate": f"2026-11-{16 + i:02d}",
                              "totalQuantity": 2, "unitPrice": 52.2}
                             for i in range(dias)],
        })
    return {"roomStay": {"roomRates": [{"ratePlanCode": plan}]},
            "reservationPackages": paquetes}


def _mapeada(plan):
    """Una reserva ya mapeada, con su plan de tarifa, como la deja mapear()."""
    import opera_mapeo as om
    cruda = {
        "reservationIdList": [{"type": "Confirmation", "id": "595402389"}],
        "roomStay": {"arrivalDate": "2026-11-16", "departureDate": "2026-11-21",
                     "roomId": "03", "roomRates": [{"ratePlanCode": plan}]},
    }
    return om.mapear(cruda)


def la_tarifa_de_desayuno_manda_sobre_un_almuerzo_pegado_despues(c):
    """Lo reporto el lodge con las habitaciones 02 y 03 del 16 de noviembre: «indican
    solo desayuno en Opera, pero en la aplicacion lo refleja como incluido todo».

    LOS PAQUETES DICEN LO QUE SE COBRA, NO LO QUE ESTA INCLUIDO. A una tarifa de
    desayuno se le pegan despues un almuerzo y una cena —a precio de lista, con su fecha
    en cada noche— y la reserva sigue siendo de solo desayuno. Medido sobre las 94
    reservas vivas de ese dia: el plan y los paquetes coinciden en 90 y se contradicen en
    4, las cuatro de esta forma.
    """
    import opera_mapeo as om

    r = _mapeada("BKFN")
    c.igual(r.get("plan_tarifa"), "BKFN", "el plan de tarifa se capta al mapear")

    om.incorporar_detalle(r, _detalle("BKFN", ["desayuno", "almuerzo", "cena"]))
    c.igual(r.get("regimen"), "SOLO_DESAYUNO",
            "con tarifa de desayuno NO se sirve almuerzo ni cena")
    c.cierto(r.get("regimen_en_conflicto"), "y queda anotado que hay contradiccion")
    if r.get("regimen_en_conflicto"):
        c.igual(r["regimen_en_conflicto"]["de_los_paquetes"], "PENSION_COMPLETA",
                "el aviso dice lo que decian los paquetes")


def con_una_tarifa_de_comidas_mandan_los_paquetes(c):
    """La regla nueva NO puede quitarle el almuerzo a quien lo tiene incluido: 90 de las
    94 reservas vivas salen por aqui."""
    import opera_mapeo as om

    r = _mapeada("A30OL")
    om.incorporar_detalle(r, _detalle("A30OL", ["desayuno", "almuerzo", "cena"]))
    c.igual(r.get("regimen"), "PENSION_COMPLETA", "la pension completa no se toca")
    c.igual(r.get("regimen_en_conflicto"), None, "y no hay nada que avisar")


def un_plan_que_no_esta_en_la_tabla_deja_decidir_a_los_paquetes(c):
    """Un codigo desconocido no decide NADA: manda lo que se hacia antes.

    Inventar que un codigo nuevo es de desayuno dejaria sin almuerzo a una casa entera,
    y en silencio. Si ademas contradice a sus paquetes, salta el aviso y asi se descubre.
    """
    import opera_mapeo as om

    r = _mapeada("TARIFA_NUEVA_2027")
    om.incorporar_detalle(r, _detalle("TARIFA_NUEVA_2027",
                                      ["desayuno", "almuerzo", "cena"]))
    c.igual(r.get("regimen"), "PENSION_COMPLETA",
            "un plan desconocido no cambia lo que decian los paquetes")
    c.igual(r.get("regimen_en_conflicto"), None, "y no inventa un conflicto")


def el_codigo_se_compara_entero_y_no_por_pedazos(c):
    """EL FALLO QUE ESTA PRUEBA EVITA DEJARIA MEDIA CASA SIN ALMUERZO.

    'WEBFBF' lleva «BF» dentro y es pension completa. Con una regla por subcadena o por
    prefijo, esa tarifa —y todas las WEBF*— pasarian a solo desayuno.
    """
    import opera_paquetes as op

    c.igual(op.regimen_del_plan("BKFN"), "SOLO_DESAYUNO", "BKFN es de desayuno")
    c.igual(op.regimen_del_plan("bkfn"), "SOLO_DESAYUNO", "sin importar mayusculas")
    for plan in ("WEBFBF", "WEBF", "WEBFBN", "A30OL", "SW304", "FBFLEXEXP", "BKFNX"):
        c.igual(op.regimen_del_plan(plan), None, f"«{plan}» no es de desayuno")
    c.igual(op.regimen_del_plan(None), None, "y sin plan no se deduce nada")


def la_nota_de_la_reserva_manda_sobre_la_tarifa(c):
    """La salida para cuando el huesped SI compro las comidas: se escribe en la nota.

    Es como el lodge ya trabaja —«Paquete 5N/6D+Only Breakfast», «+FULL BOARD»— y es lo
    que hace que la regla del plan de tarifa no sea una jaula. Pasa de verdad: la hab 09
    del 20 de noviembre tiene tarifa OTABF y la nota dice pension completa.
    """
    import importer
    import opera_mapeo as om
    import opera_sync as osync

    r = _mapeada("BKFN")
    om.incorporar_detalle(r, _detalle("BKFN", ["desayuno"]))
    r["texto_completo"] = "PAQUETE 4D/3N+FULL BOARD"
    c.igual(importer.detectar_regimen(r), "PENSION_COMPLETA",
            "el texto de la nota dice pension completa")

    importer.build_review_batch_desde_reservas([r])
    osync._sumar_amenidades_de_opera({"reservas": [{"reserva": r}]})
    c.igual(r.get("regimen"), "PENSION_COMPLETA",
            "y manda sobre el plan de tarifa")


def el_dinp30_del_coctel_no_es_una_cena_privada(c):
    """LO REPORTO EL LODGE con la hab. 5 del 22-12: en «Actividades especiales» salia su
    mocktail con tapa —bien— y ademas una cena privada que nadie contrato. La cena venia
    del paquete DINP30 («Cena Privada»), que comercial usa TAMBIEN para cobrar el coctel
    del atardecer: 55 reservas asi entre diciembre y febrero, contra 2 con la cena del
    chef de verdad.

    Por el camino real de la sincronizacion —importador, paquetes, base, Restaurantes— y
    con lo que NO debe cambiar: la cena del chef sigue, y sin nota manda el paquete.
    Tambien que una reserva que YA tenia la cena fantasma guardada se cura sola."""
    import importer
    import loader
    import opera_sync as osync
    import restaurantes as rest

    hoy = datetime.date.today()

    def ddmmyy(d):
        return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"

    def con_paquetes(conf, hab, texto):
        r = reserva(conf, hab, ddmmyy(hoy), ddmmyy(hoy + datetime.timedelta(days=4)),
                    texto_completo=texto)
        r["amenidades_de_opera"] = [
            {"amenidad": "Cena privada", "fecha": hoy.isoformat(), "codigo": "DINP30"},
            {"amenidad": "Tarjeta de bienvenida", "fecha": hoy.isoformat(),
             "codigo": "WELG30"}]
        return r

    def sincronizar(reservas, quitar_la_regla=False):
        import contextlib
        import io
        lote = importer.build_review_batch_desde_reservas([dict(r) for r in reservas])
        original = osync.es_el_sunset_cobrado_como_cena
        if quitar_la_regla:      # la version de antes, para sembrar la cena fantasma
            osync.es_el_sunset_cobrado_como_cena = lambda *a: False
        try:
            osync._sumar_amenidades_de_opera(lote)
        finally:
            osync.es_el_sunset_cobrado_como_cena = original
        with contextlib.redirect_stdout(io.StringIO()):
            loader.load_batch(lote, fuente_pdf="Opera Cloud prueba",
                              marcar_ausentes_como_canceladas=False,
                              manda_en=comun.MANDA_OPERA)

    coctel = ("Paquete 4N/5D+ Full board + jugo natural pp por tiempo de comida "
              "PNC+CIS+CBE (sujeto a disponibilidad) Cóctel o mocktail al atardecer de "
              "la primera noche pp + 1 tapa. Regalo de bienvenida")
    chef = ("Paquete 4N/5D+PENSION COMPLETA ISLA+PNC+“Del chef Experience”+ Cóctel o "
            "mocktail al atardecer de la primera noche pp + 1 tapa")

    base_limpia().close()
    # Primero como estaba antes: la hab. 05 con la cena fantasma ya guardada.
    sincronizar([con_paquetes("770005", "05", coctel)], quitar_la_regla=True)
    conn = conexion()
    c.igual([p["room_no"] for p in rest.distribuir(conn, hoy)["cenas_privadas_info"]],
            ["05"], "(asi estaba: la 05 con una cena privada que nadie contrato)")
    conn.close()

    # La sincronizacion con la regla: la 05, la del chef y una sin nota.
    sincronizar([con_paquetes("770005", "05", coctel),
                 con_paquetes("770025", "25", chef),
                 con_paquetes("770008", "08", "")])
    conn = conexion()
    d = rest.distribuir(conn, hoy)
    privadas = [p["room_no"] for p in d["cenas_privadas_info"]]
    sunset = [p["room_no"] for p in d["sunset_info"]]
    c.cierto("05" not in privadas, "la 05 ya NO tiene cena privada: era el coctel")
    c.cierto("05" in sunset, "y sigue con su Sunset Activity")
    c.cierto("25" in privadas, "la del «Del chef Experience» conserva su cena privada")
    c.cierto("25" in sunset, "y tambien su coctel: puede tener las dos")
    c.cierto("08" in privadas, "sin nota que lo desmienta, el paquete sigue mandando")
    c.cierto("08" not in sunset, "y sin coctel en la nota no hay Sunset")
    tarjetas = conn.execute(
        """SELECT COUNT(*) n FROM amenidad_tarea
           WHERE conf_no = '770005' AND amenidad = 'Tarjeta de bienvenida'""").fetchone()["n"]
    c.igual(tarjetas, 1, "las otras amenidades del paquete de la 05 no se tocan")
    conn.close()


def el_conflicto_de_regimen_avisa_una_sola_vez(c):
    """El ciclo pasa por la misma reserva muchas veces al dia. Un aviso por vuelta
    llenaria la pantalla de la misma linea repetida y nadie la leeria."""
    import opera_sync as osync

    conn = base_limpia()
    conn.close()
    r = {"conf_no": "595402389", "room_no": "03", "arr_date": LLEGADA,
         "regimen_en_conflicto": {"plan": "BKFN", "del_plan": "SOLO_DESAYUNO",
                                  "de_los_paquetes": "PENSION_COMPLETA",
                                  "comidas": ["almuerzo", "cena", "desayuno"]}}
    osync._avisar_regimen_en_conflicto([r])
    osync._avisar_regimen_en_conflicto([r])

    conn = conexion()
    avisos = [dict(f) for f in conn.execute(
        "SELECT mensaje FROM alerta WHERE tipo='REGIMEN_EN_CONFLICTO' AND resuelto=0")]
    conn.close()
    c.igual(len(avisos), 1, "dos vueltas del ciclo dejan UN aviso")
    if avisos:
        texto = avisos[0]["mensaje"]
        for pedazo in ("Hab. 03", "BKFN", "solo desayuno", "nota de la reserva"):
            c.cierto(pedazo in texto, f"el aviso dice «{pedazo}»")


def una_reserva_sin_conflicto_no_genera_aviso(c):
    import opera_sync as osync

    conn = base_limpia()
    conn.close()
    osync._avisar_regimen_en_conflicto([{"conf_no": "1", "room_no": "05"}])
    conn = conexion()
    n = conn.execute("SELECT COUNT(*) n FROM alerta "
                     "WHERE tipo='REGIMEN_EN_CONFLICTO'").fetchone()["n"]
    conn.close()
    c.igual(n, 0, "sin contradiccion no hay aviso")


# ---------------------------------------------------------------------------
# Cuando la nota habla del regimen y nadie lo entiende
#
# Arreglar las erratas de hoy no arregla la de mañana, y esta forma de fallar no da
# ningun error: la reserva se guarda entera y el regimen en blanco. Las habs 16, 20 y 26
# vivieron asi hasta que el lodge lo reporto, y dos de ellas estaban en casa. El aviso es
# lo que hace que la SIGUIENTE manera rara de escribirlo se descubra el primer dia.
# ---------------------------------------------------------------------------

# Una forma de escribir el regimen que el sistema NO entiende hoy. Se usa a proposito:
# si algun dia se agrega a importer.REGIMENES, estas pruebas fallan y hay que elegir
# otra — que es lo correcto, porque entonces este texto ya no serviria de ejemplo.
SIN_ENTENDER = "PAQUETE 3N/4D+ALL INCLUSIVE\nENTRADA: Sierpe\nSALIDA: Sierpe"


def un_regimen_que_la_nota_dice_y_nadie_entiende_se_avisa(c):
    """Y el aviso vive EN SU RESERVA, que es donde alguien lo va a leer."""
    conn = base_limpia()
    r = reserva(670300, "16", LLEGADA, SALIDA, texto_completo=SIN_ENTENDER)
    cargar([r], vistas=[r])

    f = conn.execute("SELECT regimen FROM reserva WHERE conf_no='670300'").fetchone()
    c.igual(f["regimen"], None, "el regimen queda sin saber, que es la verdad")

    avisos = alertas(conn, "REGIMEN_SIN_RECONOCER")
    c.igual(len(avisos), 1, "y se avisa de que la nota lo decia")
    if avisos:
        c.cierto("ALL INCLUSIVE" in avisos[0],
                 "citando lo que dice la nota, para no tener que abrir Opera")
        c.cierto("hab. 16" in avisos[0], "y de quien es")

    # Que viva en la reserva es la mitad que lo hace util: en Reservas sale el ⚠ junto
    # al numero y al abrir la ficha esta el texto. Ver alertas.de_quien_son.
    import alertas as _al
    duenos = _al.de_quien_son(conn, conn.execute(
        """SELECT id, tipo, mensaje, referencia_id, referencia_texto
           FROM alerta WHERE resuelto = 0""").fetchall())
    c.igual(sorted(set(duenos.values())), ["670300"],
            "el aviso pertenece a esa reserva, no a la lista general")
    conn.close()


def una_reserva_que_no_habla_de_comidas_no_avisa(c):
    """Las habitaciones de guias, las de cortesia y las de uso interno no declaran
    regimen y nunca lo haran. Avisar de ellas seria un aviso que salta siempre, y uno
    asi enseña a no mirar los avisos.

    Medido sobre las 261 reservas vivas de la ventana del 8 de diciembre: diez son de
    estas —'ROOMING:', 'HABITACION GUIA', 'Visita de auditoria'— y ninguna avisa.
    """
    conn = base_limpia()
    for n, (hab, texto) in enumerate((
            ("32G", "ROOMING:\nPaul Vinicio Najera - guia CRST"),
            ("33G", "Visita de auditoria"),
            ("01", "SOLICITADO POR FRONT DESK PARA BLAKE")), start=1):
        r = reserva(670310 + n, hab, LLEGADA, SALIDA, texto_completo=texto)
        cargar([r], vistas=[r], completo=False)
    c.igual(alertas(conn, "REGIMEN_SIN_RECONOCER"), [],
            "de lo que nunca dice el regimen no se avisa")
    conn.close()


def una_tabla_de_paddleboard_no_es_un_regimen(c):
    """EL RIESGO DEL GUARDIA, y lo que obliga a que 'board' no vaya suelto.

    'board' tiene que cazar «FULBOARD», que va pegado y sin limite de palabra. Suelto
    tambien caza las tablas de los tours, y entonces saldria un ⚠ en reservas que no
    tienen nada que mirar. Excluir «paddleboard» y «surfboard» a mano no alcanza: «SUP
    board» lleva espacio, y a partir de ahi la lista no se cierra nunca. Por eso 'board'
    solo cuenta pegado a una palabra de comidas.
    """
    import loader

    for texto in ("El huesped pidio paddleboard para el martes",
                  "Incluye surfboard y snorkel",
                  "SUP board a las 3 pm",
                  "Wakeboard y kayak el jueves"):
        c.igual(loader._SUENA_A_REGIMEN.search(texto), None,
                f"«{texto[:32]}» no suena a regimen")
    # Y lo que si tiene que sonar, suena — incluida la errata que el lector NO entiende,
    # que es justo para lo que existe el aviso.
    for texto in ("PAQUETE 3N/4D+FULBOARD", "PAQUETE 4N/5D+FULLLBOARD",
                  "Paquete 5N/6D + Half board", "5D/4N Only Breakfast",
                  "Paquete + Pension completa", "alimentacion en comedor de empleados"):
        c.cierto(loader._SUENA_A_REGIMEN.search(texto),
                 f"«{texto[:32]}» si habla del regimen")


def el_aviso_del_regimen_se_cierra_solo_al_arreglar_la_nota(c):
    """Un aviso que hay que cerrar a mano es un aviso que se queda abierto. Al corregir
    la nota en Opera, el siguiente ciclo lo retira sin que nadie haga nada."""
    conn = base_limpia()
    malo = reserva(670320, "20", LLEGADA, SALIDA, texto_completo=SIN_ENTENDER)
    cargar([malo], vistas=[malo])
    c.igual(len(alertas(conn, "REGIMEN_SIN_RECONOCER")), 1, "primero se avisa")

    bueno = dict(malo, texto_completo="PAQUETE 3N/4D+FULLBOARD\nENTRADA: Sierpe",
                 opera_modificado_en="2026-09-08T12:00:00Z")
    cargar([bueno], vistas=[bueno])
    c.igual(alertas(conn, "REGIMEN_SIN_RECONOCER"), [],
            "y al arreglar la nota el aviso se retira solo")
    f = conn.execute("SELECT regimen FROM reserva WHERE conf_no='670320'").fetchone()
    c.igual(f["regimen"], "PENSION_COMPLETA", "y ya se sabe que come")
    conn.close()


def el_aviso_del_regimen_no_se_multiplica(c):
    """LA VEZ QUE ESTO SALIO MAL con un aviso parecido: 48 reservas pasaron a tener 165
    avisos porque el aviso se deduplicaba comparando el TEXTO, y al cambiar una palabra
    del mensaje el viejo se quedaba abierto y el nuevo se sumaba.

    Se llama dos veces seguidas a proposito —el ciclo pasa por la misma reserva muchas
    veces al dia— y luego una tercera con el mensaje cambiado.
    """
    import loader

    conn = base_limpia()
    r = {"conf_no": "670330", "room_no": "26", "nombre_principal": "Prueba/Una",
         "regimen": None, "texto_completo": SIN_ENTENDER}
    cur = conn.cursor()
    loader._aviso_de_regimen_sin_leer(cur, r)
    loader._aviso_de_regimen_sin_leer(cur, r)
    conn.commit()
    c.igual(len(alertas(conn, "REGIMEN_SIN_RECONOCER")), 1,
            "dos vueltas del ciclo dejan UN aviso")

    r["room_no"] = "27"                      # cambia la redaccion del mensaje
    loader._aviso_de_regimen_sin_leer(cur, r)
    conn.commit()
    avisos = alertas(conn, "REGIMEN_SIN_RECONOCER")
    c.igual(len(avisos), 1, "y al cambiar la redaccion sigue habiendo UNO")
    if avisos:
        c.cierto("hab. 27" in avisos[0], "el que queda es el nuevo")
    conn.close()


def la_PM_de_un_grupo_cancelado_no_reparte_nada(c):
    """Un grupo que no viene no le pone tours a nadie."""
    import opera_mapeo as om

    def pm(estado):
        return {"roomStay": {"pseudoRoom": True,
                             "reservationBlock": {"blockIdList": [{"id": "999111"}]}},
                "reservationIdList": [{"id": "77", "type": "Reservation"}],
                "reservationStatus": estado}

    def detalle_falso(_ident):
        # La forma REAL que manda Opera: comments[].comment.text.value. Escribirla a
        # medias hacia que texto_de_las_notas devolviera vacio y la prueba fallara por
        # el fixture, no por el codigo.
        return {"comments": [{"comment": {
            "text": {"value": "OPERACION:\n11: INGRESO\n12: PNC\n"}}}]}

    viva = om.notas_de_los_bloques([pm("Reserved")], detalle_falso)
    c.igual(sorted(viva), ["999111"], "la PM viva si aporta su nota")

    muerta = om.notas_de_los_bloques([pm("Cancelled")], detalle_falso)
    c.igual(muerta, {}, "la PM cancelada no aporta nada")

    # Y una habitacion normal nunca se toma por master.
    normal = {"roomStay": {"pseudoRoom": False,
                           "reservationBlock": {"blockIdList": [{"id": "999111"}]}},
              "reservationIdList": [{"id": "78", "type": "Reservation"}],
              "reservationStatus": "Reserved"}
    c.igual(om.notas_de_los_bloques([normal], detalle_falso), {},
            "una habitacion de verdad no es el master del grupo")


def entre_varias_PM_gana_la_que_trae_el_itinerario(c):
    """Un bloque puede tener VARIAS habitaciones PM y la primera no es la buena.

    Medido: el bloque 679505 tiene cuatro —la del grupo y tres de guias—, y el 679373 y
    el 774779 tienen dos, donde la primera que aparece es la del guia («HABITACION GUIA ·
    Randall Campos PTE CEDULA») y la del itinerario es la otra. Quedandose con la
    primera, doce habitaciones del 28 de noviembre y seis del 18 de diciembre seguian sin
    tours: el grupo tenia su itinerario y el sistema estaba leyendo la cedula del guia."""
    import opera_mapeo as om

    def pm(ident, texto):
        return ({"roomStay": {"pseudoRoom": True,
                              "reservationBlock": {"blockIdList": [{"id": "700700"}]}},
                 "reservationIdList": [{"id": ident, "type": "Reservation"}],
                 "reservationStatus": "Reserved"}, texto)

    GUIA = "HABITACION GUIA\n\nRandall Campos PTE CEDULA"
    ITIN = ("PAQUETE 3N/4D+ FULL BOARD\nCIS - PNC\n"
            "OPERACION:\n28: INGRESO\n29: CIS\n30: PNC\n01: SALIDA\n")

    def correr(pares):
        textos = {ident: t for (cr, t) in pares
                  for ident in [cr["reservationIdList"][0]["id"]]}
        crudas = [cr for cr, _ in pares]
        return om.notas_de_los_bloques(
            crudas, lambda i: {"comments": [{"comment": {
                "text": {"value": textos[str(i)]}}}]})

    # La del guia PRIMERO, que es el orden que rompia.
    r = correr([pm("1", GUIA), pm("2", ITIN)])
    c.cierto("OPERACION" in r.get("700700", ""),
             "gana la que trae el itinerario, aunque llegue segunda")
    c.cierto("Randall" not in r.get("700700", ""),
             "y no la cedula del guia")

    # Y al reves da lo mismo: el orden de Opera deja de decidir.
    r2 = correr([pm("2", ITIN), pm("1", GUIA)])
    c.igual(r2.get("700700"), r.get("700700"),
            "el orden en que Opera devuelva las PM ya no cambia el resultado")

    # Entre DOS con itinerario, la mas completa.
    largo = ITIN + "NOTAS:\n11 PAX TOTALES PARA LOS TOURS\n"
    r3 = correr([pm("1", ITIN), pm("2", largo)])
    c.igual(r3.get("700700"), largo, "entre dos itinerarios gana el mas completo")


def cuando_recepcion_escribe_el_dia_del_tour_llega_a_las_habitaciones(c):
    """De la nota del grupo hasta la agenda, por el camino real de carga.

    DECISION DEL LODGE (1 de noviembre): cuando la nota de la PM menciona un tour SIN
    ponerlo en el itinerario dia por dia —«AGENCIA SOLICITA 19/12 PNC + CIS 20/12»— el
    sistema NO lo adivina. Poner el bote el dia equivocado es el error caro que este
    modulo existe para no cometer, y en esa linea el orden entre tour y fecha se invierte
    de uno a otro. Se espera a que recepcion lo escriba.

    Esta prueba fija la otra mitad del trato: que el dia que recepcion lo escriba, llegue
    solo. Sin esto, el lodge estaria esperando a que funcione algo que nadie comprobo."""
    import opera_mapeo as om

    conn = base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    d1 = (HOY + datetime.timedelta(days=1)).strftime("%d")
    d2 = (HOY + datetime.timedelta(days=2)).strftime("%d")

    # Como esta HOY la nota del grupo del 18 de diciembre: itinerario sin tours.
    SIN_DIAS = ("PAQ 3N/4D+PENSION COMPLETA\nPRV-PNC + CIS\n"
                "OPERACION:\n\nCHECK IN\n\nCHECK OUT\n\n"
                "AGENCIA SOLICITA PNC + CIS\n")
    # Y como quedaria cuando recepcion le ponga el dia a cada tour.
    CON_DIAS = (f"PAQ 3N/4D+PENSION COMPLETA\nPRV-PNC + CIS\n"
                f"OPERACION:\n{d1}: PNC\n{d2}: CIS\n")

    def habitacion():
        return dict(reserva(695001, "12", llega, sale, adl=2), block_code="700800")

    # --- Hoy: la nota no dice el dia, asi que no hay tours ---
    hab = habitacion()
    om.aplicar_nota_del_bloque(hab, SIN_DIAS)
    cargar([hab], vistas=[hab])
    n = conn.execute("SELECT COUNT(*) n FROM tour_asignado WHERE conf_no='695001'"
                     ).fetchone()["n"]
    c.igual(n, 0, "sin el dia escrito, el tour NO entra a la agenda")

    # --- Recepcion escribe el dia ---
    hab2 = habitacion()
    om.aplicar_nota_del_bloque(hab2, CON_DIAS)
    cargar([hab2], vistas=[hab2])
    puestos = conn.execute(
        "SELECT tour_codigo, fecha FROM tour_asignado WHERE conf_no='695001' "
        "ORDER BY fecha").fetchall()
    c.igual(sorted({x["tour_codigo"] for x in puestos}), ["PNC", "SNORKEL"],
            "con el dia escrito, los dos tours llegan a la agenda")
    c.igual(len(puestos), 2, "uno por dia, sin duplicar")
    # Y cada uno en SU dia, que es lo que decide a que hora sale el bote.
    dias = sorted(x["fecha"][-2:] for x in puestos)
    c.igual(dias, sorted([d1, d2]), "y cada tour en el dia que dice la nota")
    conn.close()


PRUEBAS = [
    el_dinp30_del_coctel_no_es_una_cena_privada,
    un_lote_parcial_no_cancela_lo_que_la_fuente_sigue_viendo,
    una_descarga_incompleta_no_cancela_nada,
    la_valvula_frena_una_cancelacion_masiva,
    una_cancelacion_de_verdad_si_se_refleja,
    la_que_la_fuente_deja_de_reportar_se_cancela,
    una_reserva_que_revive_recupera_su_estado_y_retira_el_aviso,
    se_recarga_la_cancelada_que_opera_reporta_viva_aunque_no_haya_cambiado,
    el_nucleo_de_opera_no_borra_el_trabajo_de_recepcion,
    la_reserva_sin_detalle_no_pierde_lo_que_ya_sabia,
    con_detalle_la_reserva_si_se_actualiza_entera,
    la_hoja_del_restaurante_solo_cuenta_las_reservas_vivas,
    una_cancelada_sale_de_la_operacion,
    el_huesped_que_se_fue_antes_no_deja_carteles,
    cuando_SI_queda_algo_el_aviso_lo_nombra,
    una_cancelada_no_se_lleva_el_trabajo_ya_hecho,
    el_grupo_toma_el_itinerario_de_la_nota_de_su_PM,
    # Los dos relojes
    el_reloj_corto_trae_los_cambios_entre_recorridos,
    cuando_los_dos_tocan_manda_el_profundo,
    la_pasada_corta_espera_a_que_el_profundo_termine,
    en_cero_la_pasada_corta_se_apaga,
    la_pasada_corta_no_le_roba_el_turno_al_repaso,
    la_pasada_corta_callada_no_ensucia_el_historial,
    el_ritmo_se_puede_cambiar_desde_la_pantalla,
    releer_lo_mismo_no_reescribe_nada,
    un_cambio_de_verdad_si_se_escribe,
    la_firma_sale_de_lo_que_se_guarda_y_no_de_lo_que_manda_opera,
    la_tarifa_de_desayuno_manda_sobre_un_almuerzo_pegado_despues,
    con_una_tarifa_de_comidas_mandan_los_paquetes,
    un_plan_que_no_esta_en_la_tabla_deja_decidir_a_los_paquetes,
    el_codigo_se_compara_entero_y_no_por_pedazos,
    la_nota_de_la_reserva_manda_sobre_la_tarifa,
    el_conflicto_de_regimen_avisa_una_sola_vez,
    una_reserva_sin_conflicto_no_genera_aviso,

    un_regimen_que_la_nota_dice_y_nadie_entiende_se_avisa,
    una_reserva_que_no_habla_de_comidas_no_avisa,
    una_tabla_de_paddleboard_no_es_un_regimen,
    el_aviso_del_regimen_se_cierra_solo_al_arreglar_la_nota,
    el_aviso_del_regimen_no_se_multiplica,

    la_PM_de_un_grupo_cancelado_no_reparte_nada,
    entre_varias_PM_gana_la_que_trae_el_itinerario,
    cuando_recepcion_escribe_el_dia_del_tour_llega_a_las_habitaciones,
]

if __name__ == "__main__":
    sys.exit(comun.correr("carga de Opera", PRUEBAS))
