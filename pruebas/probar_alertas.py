"""Fija a qué día pertenece cada aviso del dashboard.

POR QUE ESTA SUITE. El dashboard es una pantalla de UN día, y los avisos eran lo único
que no lo respetaba: salían todos los abiertos, de cualquier fecha, incluidas las ya
pasadas. El lodge lo pidió —«eliminar las alertas con fechas vencidas y solo mostrar
las alertas que el usuario filtre por fechas o aparezca por defecto»— y medido sobre la
base real la pantalla del 4 de noviembre pasó de 20 avisos a 4: los 16 que sobraban
eran de otros días y salían IGUAL todos los días.

LO QUE SE PUEDE ROMPER SIN QUE NADIE SE ENTERE. Acotar por fecha es esconder cosas, y
esconder de más no da error: da una pantalla tranquila con un aviso dentro que nadie
leyó. Por eso lo que esta suite vigila de verdad son los bordes:

  · que un aviso SIN fecha no se filtre nunca —si se filtrara, desaparecería para
    siempre, porque no hay ningún día al que ir a buscarlo—;
  · que el aviso de una reserva dure hasta el día de SALIDA incluido, que es el día en
    que la alergia del que se va sigue importando porque desayuna aquí;
  · que el aviso de cancelación no se esconda a sí mismo. Es el caso bonito: habla de
    una reserva cancelada, y la regla «lo de una cancelada no se enseña» lo borraría
    justo a él, que es el que avisa de la cancelación.

LA SEGUNDA MITAD: DE QUIÉN ES CADA AVISO. La tarjeta seguía contando, además de los del
día, los que no son de ningún día — y esos no se van nunca. El lodge lo volvió a pedir
—«solo mostrar las alertas de la fecha en curso o las seleccionadas, no todas las
acumuladas»— y dijo adónde tenían que ir: «como una alerta dentro de la reserva que
corresponda, no muy invasivo, pero sí el signo de alerta a la par del número de reserva
cuando corresponda, para invitar a abrir la información».

Es la misma forma de romperse, un escalón más abajo: sacar algo del contador es
esconderlo, y esconder de más no da error. Así que de cada aviso que sale de la cuenta
se comprueba DÓNDE aparece ahora, y se comprueba por el camino de la pantalla
—main.dashboard, main.reservas, main.detalle_reserva—, no mirando la misma variable que
decidió esconderlo.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                      # noqa: E402

import alertas as A                               # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOY = datetime.date.today()


def _dia(n):
    return (HOY + datetime.timedelta(days=n)).isoformat()


def _pms(iso):
    """ISO -> el 'DD-MM-YY' que guarda el PMS."""
    y, m, d = iso.split("-")
    return f"{d}-{m}-{y[2:]}"


def _reserva(conn, conf_no, llega, sale, estado="POR INGRESAR", room="12"):
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status)
           VALUES (?,?,?,?,?,2,0,1,?)""",
        (conf_no, room, f"Huesped {conf_no}", _pms(llega), _pms(sale), estado))
    conn.commit()
    return conf_no


def _aviso(conn, tipo, mensaje, referencia_id=None, referencia_texto=None):
    cur = conn.execute(
        "INSERT INTO alerta (tipo, referencia_id, referencia_texto, mensaje) VALUES (?,?,?,?)",
        (tipo, referencia_id, referencia_texto, mensaje))
    conn.commit()
    return cur.lastrowid


def _abiertos(conn):
    return conn.execute("""SELECT id, tipo, mensaje, referencia_id, referencia_texto
                           FROM alerta WHERE resuelto = 0""").fetchall()


def _ids(filas):
    return {f["id"] for f in filas}


# ---------------------------------------------------------------------------
# De dónde sale la fecha
# ---------------------------------------------------------------------------

def un_aviso_de_tour_es_del_dia_de_su_tour(c):
    """La fuente más firme: una fecha guardada en tour_asignado, no deducida de un texto."""
    conn = comun.base_limpia()
    _reserva(conn, "900001", _dia(1), _dia(5))
    cur = conn.execute(
        """INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, grupo_operativo)
           VALUES ('900001', ?, 'SNORKEL', 10, 'A')""", (_dia(3),))
    conn.commit()
    tour = cur.lastrowid
    aviso = _aviso(conn, "CAPACIDAD_GUIA",
                   f"SNORKEL el {_dia(3)} tiene 10 pax, pero el maximo por guia es 8.",
                   referencia_id=tour)

    for n, sale in ((2, False), (3, True), (4, False)):
        dia, _sin, _otros = A.repartir(conn, _abiertos(conn), _dia(n), hoy=HOY.isoformat())
        c.igual(aviso in _ids(dia), sale,
                f"el aviso del tour {'sale' if sale else 'no sale'} el dia {n:+d}")
    conn.close()


def un_aviso_de_reserva_dura_toda_la_estadia(c):
    """Y el dia de SALIDA incluido.

    Es a proposito distinto de la regla de «en casa», que excluye al que se va porque
    cuenta cabezas: a quien hay que dar de comer y donde dormir. Un aviso no es una
    cabeza. La alerta de Opera del trasplantado de corazon —higiene y seguridad
    alimentaria— desaparecia la manana en que desayunaba aqui por ultima vez. Medido
    sobre la base real, el acotado viejo perdia asi cuatro avisos el 8 de noviembre.
    """
    conn = comun.base_limpia()
    _reserva(conn, "900002", _dia(2), _dia(5))
    aviso = _aviso(conn, "ALERTA_OPERA",
                   "Hab. 12 (llega manana): dieta sin gluten.",
                   referencia_texto="900002")

    visible = []
    for n in range(0, 8):
        dia, _sin, _otros = A.repartir(conn, _abiertos(conn), _dia(n), hoy=HOY.isoformat())
        if aviso in _ids(dia):
            visible.append(n)
    c.igual(visible, [2, 3, 4, 5], "sale desde la llegada hasta la salida, incluida")
    conn.close()


def la_fecha_sale_del_texto_cuando_no_hay_a_quien_apuntar(c):
    """El ultimo recurso. Varios avisos no apuntan a nada: la unica fecha que tienen es
    la que alguien escribio en la frase, y se escribe de las dos formas de la casa."""
    conn = comun.base_limpia()
    iso = _aviso(conn, "CUARTO_DOBLE",
                 f"La habitacion 12 tiene DOS reservas la noche del {_dia(4)}.")
    pms = _aviso(conn, "TRANSPORTE_SIN_CONFIRMAR",
                 f"Confirmar punto de entrada de Perez (hab. 12, {_pms(_dia(6))}): "
                 f"el PDF dice \"muelle\" - no indica Sierpe ni Drake.")

    por_id = {a["id"]: a for a in A.con_fecha(conn, _abiertos(conn))}
    c.igual(por_id[iso]["desde"], _dia(4), "lee la fecha escrita en ISO")
    c.igual(por_id[pms]["desde"], _dia(6), "y la escrita como la guarda el PMS")

    dia, _sin, _otros = A.repartir(conn, _abiertos(conn), _dia(4), hoy=HOY.isoformat())
    c.igual(_ids(dia), {iso}, "cada uno sale en el dia que dice su texto")
    conn.close()


def un_aviso_de_amenidad_hereda_la_estadia_de_su_reserva(c):
    """La alergia no alimentaria apunta a la fila de amenidad, no a la reserva: hay que
    dar el salto de una a otra o el aviso se queda sin fecha."""
    conn = comun.base_limpia()
    _reserva(conn, "900003", _dia(10), _dia(13))
    cur = conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable, origen)
           VALUES ('900003', 'Down Feather Allergy', 'Cambiar almohadas', 'HOUSEKEEPING', 'OPERA')""")
    conn.commit()
    aviso = _aviso(conn, "ALERGIA_NO_ALIMENTARIA",
                   "Alergia NO alimentaria en la hab. 12: revisar almohadas.",
                   referencia_id=cur.lastrowid)

    por_id = {a["id"]: a for a in A.con_fecha(conn, _abiertos(conn))}
    c.igual((por_id[aviso]["desde"], por_id[aviso]["hasta"]), (_dia(10), _dia(13)),
            "la amenidad lleva a su reserva y la reserva pone las fechas")
    conn.close()


# ---------------------------------------------------------------------------
# Lo que se esconde y lo que NO
# ---------------------------------------------------------------------------

def un_aviso_vencido_no_sale_en_la_pantalla_de_hoy(c):
    """La mitad que se pidio: lo de ayer no se cuela en la pantalla de hoy."""
    conn = comun.base_limpia()
    _reserva(conn, "900004", _dia(-9), _dia(-4))
    vencido = _aviso(conn, "ALERTA_OPERA", "Hab. 12: dieta sin gluten.",
                     referencia_texto="900004")
    _reserva(conn, "900005", _dia(0), _dia(3))
    de_hoy = _aviso(conn, "ALERTA_OPERA", "Hab. 14: alergia al mani.",
                    referencia_texto="900005")

    dia, sin_f, otros = A.repartir(conn, _abiertos(conn), HOY.isoformat(), hoy=HOY.isoformat())
    c.igual(_ids(dia), {de_hoy}, "solo queda el aviso del dia")
    c.igual(sin_f, [], "y ninguno sin fecha")
    c.igual(otros, 0, "el vencido tampoco se cuenta entre los de otras fechas")
    c.cierto(vencido not in _ids(dia), "el vencido no esta")
    conn.close()


def un_dia_pasado_se_puede_ir_a_ver_a_proposito(c):
    """«Vencido» quiere decir que se cuela sin que nadie lo pida, no que no se pueda ir
    a buscar. Si alguien navega al dia de ayer, ve los avisos de ayer, igual que ve sus
    entradas y sus tours."""
    conn = comun.base_limpia()
    _reserva(conn, "900006", _dia(-9), _dia(-4))
    viejo = _aviso(conn, "ALERTA_OPERA", "Hab. 12: dieta sin gluten.",
                   referencia_texto="900006")

    dia, _sin, _otros = A.repartir(conn, _abiertos(conn), _dia(-6), hoy=HOY.isoformat())
    c.igual(_ids(dia), {viejo}, "en su propio dia si se ve")
    conn.close()


def un_aviso_sin_fecha_sale_siempre(c):
    """Y es lo que impide que esto se convierta en una perdida.

    Un paquete que Opera trae y el sistema no sabe que es no pertenece a ningun dia.
    Filtrarlo por dia lo haria desaparecer de todas las pantallas a la vez, sin error y
    sin sitio donde ir a buscarlo: trabajo pendiente borrado en silencio.
    """
    conn = comun.base_limpia()
    suelto = _aviso(conn, "PAQUETE_SIN_MAPEAR",
                    "Opera trae el paquete SPAP y el sistema no sabe que es.")

    for n in (-30, 0, 1, 60):
        dia, sin_f, _otros = A.repartir(conn, _abiertos(conn), _dia(n), hoy=HOY.isoformat())
        c.igual(_ids(sin_f), {suelto}, f"sale tambien el dia {n:+d}")
        c.igual(dia, [], "y no se cuela entre los del dia, que es otra cosa")
    conn.close()


def un_aviso_de_una_reserva_cancelada_no_sale(c):
    """La cancelada no esta en ningun modulo, y un aviso sobre quien no viene es
    exactamente la confusion que se pidio quitar."""
    conn = comun.base_limpia()
    _reserva(conn, "900007", _dia(1), _dia(4), estado="CANCELADA")
    _aviso(conn, "ALERTA_OPERA", "Hab. 12: dieta sin gluten.", referencia_texto="900007")

    for n in (0, 1, 2, 3, 4):
        dia, sin_f, otros = A.repartir(conn, _abiertos(conn), _dia(n), hoy=HOY.isoformat())
        c.igual((len(dia), len(sin_f), otros), (0, 0, 0),
                f"no sale el dia {n:+d}, ni como del dia ni como sin fecha")
    conn.close()


def el_aviso_de_cancelacion_no_se_esconde_a_si_mismo(c):
    """EL CASO QUE SE MUERDE LA COLA. El aviso de que una reserva se cancelo habla, por
    definicion, de una reserva cancelada. Si la regla de arriba lo alcanzara, borraria
    justo al mensajero: nadie se enteraria de la cancelacion.

    No lo alcanza porque ese texto escribe «conf 900008», no «reserva 900008», y el
    reconocedor pide la palabra. Se comprueba con el texto REAL, el que produce
    loader._aviso_de_cancelacion, para que cambiarlo rompa esta prueba y no la
    operacion.
    """
    conn = comun.base_limpia()
    import loader
    _reserva(conn, "900008", _dia(3), _dia(6), estado="CANCELADA")
    # El aviso solo existe cuando quedo algo que revisar —si no queda nada, la reserva
    # se va sin dejar carteles—, asi que se le pasa ese algo.
    # Sin fechas dentro: la unica fecha del mensaje tiene que ser la de la reserva, que
    # es por donde este aviso se fecha cuando nadie le puso referencia.
    mensaje = loader._aviso_de_cancelacion(
        "Perez/Juan", "12", _pms(_dia(3)), "900008",
        ["la amenidad «Botella de vino», que alguien ajusto a mano"])
    aviso = _aviso(conn, "RESERVA_CANCELADA", mensaje)

    por_id = {a["id"]: a for a in A.con_fecha(conn, _abiertos(conn))}
    c.cierto(not por_id[aviso]["cancelada"], "no se toma por el aviso de una cancelada")
    c.igual(por_id[aviso]["desde"], _dia(3), "se fecha el dia en que habria llegado")

    dia, _sin, _otros = A.repartir(conn, _abiertos(conn), _dia(3), hoy=HOY.isoformat())
    c.igual(_ids(dia), {aviso}, "y se ve")
    conn.close()


def se_cuentan_los_de_otras_fechas_para_no_perderlos_de_vista(c):
    """Un numero, no la lista. La lista larga es lo que se vino a quitar; el numero es
    lo que evita que alguien de por hecho que no hay nada pendiente."""
    conn = comun.base_limpia()
    _reserva(conn, "900009", _dia(0), _dia(1))
    hoy_ = _aviso(conn, "ALERTA_OPERA", "Hab. 12: hoy.", referencia_texto="900009")
    _reserva(conn, "900010", _dia(8), _dia(9))
    _aviso(conn, "ALERTA_OPERA", "Hab. 14: la semana que viene.", referencia_texto="900010")
    _reserva(conn, "900011", _dia(-8), _dia(-7))
    _aviso(conn, "ALERTA_OPERA", "Hab. 16: el mes pasado.", referencia_texto="900011")

    dia, _sin, otros = A.repartir(conn, _abiertos(conn), HOY.isoformat(), hoy=HOY.isoformat())
    c.igual(_ids(dia), {hoy_}, "se ve el de hoy")
    c.igual(otros, 1, "se cuenta el que viene, no el que paso")
    conn.close()


# ---------------------------------------------------------------------------
# La pantalla
# ---------------------------------------------------------------------------

def _cuerpo(nombre):
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    i = html.find(f"function {nombre}(")
    if i < 0:
        return ""
    siguientes = [x for x in (html.find("\nfunction ", i + 20),
                              html.find("\nasync function ", i + 20)) if x > i]
    trozo = html[i:min(siguientes)] if siguientes else html[i:i + 9000]
    return "\n".join(r for r in trozo.split("\n") if not r.lstrip().startswith("//"))


def el_dashboard_separa_los_que_no_tienen_fecha(c):
    """Mezclados con los del dia pareceria que son de hoy, y nadie los resolveria."""
    cuerpo = _cuerpo("mostrarListaDash")
    c.cierto("alertas_sueltas" in cuerpo, "la pantalla lee los que no son de nadie")
    c.cierto("Sin fecha" in cuerpo, "y los rotula aparte")
    c.cierto("alertas_otros_dias" in cuerpo, "y dice cuantos quedan en otras fechas")
    c.cierto("escaparHTML(a.mensaje)" in cuerpo,
             "el texto del aviso viene de Opera, asi que se escapa")


# ---------------------------------------------------------------------------
# De quien es cada aviso
#
# «Alertas del dia» contaba tambien lo que no es de ningun dia, y eso no se va nunca:
# el numero subia y no bajaba mas. El lodge lo pidio —«solo mostrar las alertas de la
# fecha en curso o las seleccionadas, no todas las acumuladas»— y dijo adonde debian ir
# las que salieran de ahi: «como una alerta dentro de la reserva que corresponda, no
# muy invasivo, pero si el signo de alerta a la par del numero de reserva».
#
# LO QUE HAY QUE VIGILAR AQUI es lo mismo de siempre, un escalon mas abajo: sacar algo
# de la cuenta es esconderlo, y esconder de mas no da error. Por eso cada aviso que sale
# del contador se comprueba que APARECE en otro sitio, y el sitio se comprueba de
# verdad, no mirando la misma variable que decidio esconderlo.
# ---------------------------------------------------------------------------

USUARIO = {"usuario": "pruebas", "rol": "ADMIN"}


def _reserva_sin_fecha_legible(conn, conf_no, room="22"):
    """Una reserva cuyo arr_date no se deja leer.

    Es el caso de verdad en que un aviso de una reserva QUE EXISTE se queda sin dia: las
    fechas vienen del PMS como texto («22-11-26») y una que llegue de otra forma no se
    convierte. Ya paso con la hora de un vuelo —«@2: 45 PM», con un espacio dentro— y
    es justo la reserva que mas falta hace marcar: no funciona nada mas de ella.
    """
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status)
           VALUES (?,?,?,'','',2,0,1,'POR INGRESAR')""",
        (conf_no, room, f"Huesped {conf_no}"))
    conn.commit()
    return conf_no


def la_tarjeta_del_dia_no_cuenta_lo_que_no_es_de_ningun_dia(c):
    """EL PEDIDO, por el camino de la pantalla: la tarjeta dice «Alertas del dia» y el
    numero tiene que ser el de ese dia. Lo que no es de ningun dia no se va nunca, asi
    que sumado ahi hace que el numero deje de querer decir nada."""
    conn = comun.base_limpia()
    _reserva(conn, "900200", _dia(0), _dia(3))
    _aviso(conn, "ALERTA_OPERA", "Hab. 12: alergia al mani.", referencia_texto="900200")
    _aviso(conn, "PAQUETE_SIN_MAPEAR", "Opera trae el paquete SPAP y no se sabe que es.")
    _aviso(conn, "PAQUETE_SIN_MAPEAR", "Opera trae el paquete XYZ y no se sabe que es.")
    conn.close()
    import main

    d = main.dashboard(HOY.isoformat(), user=USUARIO)
    c.igual(len(d["alertas"]), 1, "la tarjeta cuenta solo el aviso del dia")
    c.cierto("mani" in d["alertas"][0]["mensaje"], "y es el del dia")


def un_aviso_sin_dueno_sigue_a_la_vista_aunque_no_se_cuente(c):
    """LA OTRA MITAD, y va aparte a proposito: que el contador baje es facil, lo dificil
    es que lo que salio del contador siga en alguna pantalla. Un paquete sin mapear no
    es de ningun dia NI de ninguna reserva — si tambien se cayera de la lista, seria
    trabajo pendiente borrado en silencio y sin ningun sitio donde ir a buscarlo."""
    conn = comun.base_limpia()
    _aviso(conn, "PAQUETE_SIN_MAPEAR", "Opera trae el paquete SPAP y no se sabe que es.")
    conn.close()
    import main

    for n in (-10, 0, 7):
        d = main.dashboard(_dia(n), user=USUARIO)
        textos = [a["mensaje"] for a in d["alertas_sueltas"]]
        c.igual(len(textos), 1, f"el dia {n:+d} sigue saliendo")
        c.cierto("SPAP" in textos[0], "con su texto entero, no solo contado")
        c.igual(d["alertas"], [], "pero no entre los del dia, que es otra cosa")


def un_aviso_sin_fecha_de_una_reserva_se_va_a_su_ficha(c):
    """El que sale del contador Y tiene adonde ir. No se queda en la lista general
    —ahi es donde nadie sabia de quien era— sino en la reserva, que es donde lo va a
    leer quien atienda a esa persona."""
    conn = comun.base_limpia()
    _reserva_sin_fecha_legible(conn, "900201")
    _aviso(conn, "TRANSPORTE_SIN_CONFIRMAR",
           "Hab. 22: el punto de embarque no esta confirmado.",
           referencia_texto="900201")
    conn.close()
    import main

    d = main.dashboard(HOY.isoformat(), user=USUARIO)
    c.igual(d["alertas"], [], "no cuenta como del dia")
    c.igual(d["alertas_sueltas"], [], "ni se queda en la lista de los que no son de nadie")
    c.igual(d["alertas_en_reservas"], 1, "se dice que uno se fue a su reserva")

    ficha = main.detalle_reserva("900201", user=USUARIO)
    textos = [a["mensaje"] for a in ficha["avisos"]]
    c.igual(len(textos), 1, "y esta en la ficha de esa reserva")
    c.cierto("punto de embarque" in textos[0], "con su texto")


def la_lista_de_reservas_dice_cuantos_avisos_tiene_cada_una(c):
    """El numero que enciende el ⚠ junto al numero de reserva. Es un numero y no el
    texto a proposito: el texto se lee al abrir la ficha, que es lo que el signo invita
    a hacer."""
    conn = comun.base_limpia()
    _reserva(conn, "900202", _dia(0), _dia(3), room="22")
    _reserva(conn, "900203", _dia(0), _dia(3), room="23")
    _aviso(conn, "ALERTA_OPERA", "Hab. 22: alergia al mani.", referencia_texto="900202")
    _aviso(conn, "REGIMEN_EN_CONFLICTO", "Hab. 22: el regimen no cuadra.",
           referencia_texto="900202")
    conn.close()
    import main

    por_conf = {str(r["conf_no"]): r for r in main.reservas(user=USUARIO)}
    c.igual(por_conf["900202"]["avisos"], 2, "la que tiene dos avisos dice dos")
    c.igual(por_conf["900203"]["avisos"], 0, "la que no tiene ninguno dice cero")


def un_aviso_que_nombra_la_reserva_en_el_texto_tambien_es_de_ella(c):
    """POR QUE NO SE RESUELVE CON UN «WHERE referencia_texto = ?».

    A quien pertenece un aviso tiene cuatro pasos, y varios de los avisos que escribe el
    cargador no guardan referencia: llevan el numero DENTRO del mensaje. Escrita otra
    vez en SQL, la regla corta se quedaria con la mitad —y los que se perderian son
    justo los que nadie echaria de menos, porque nunca se vieron en ninguna ficha.
    """
    conn = comun.base_limpia()
    _reserva(conn, "900204", _dia(0), _dia(3), room="22")
    _aviso(conn, "TOUR_SIN_CATALOGO",
           "La reserva 900204 pide «KAYAK» el 2026-12-09 y ese codigo no esta en el "
           "catalogo de tours.")
    conn.close()
    import main

    por_conf = {str(r["conf_no"]): r for r in main.reservas(user=USUARIO)}
    c.igual(por_conf["900204"]["avisos"], 1, "cuenta el que lleva el numero en el texto")

    ficha = main.detalle_reserva("900204", user=USUARIO)
    c.igual(len(ficha["avisos"]), 1, "y sale en su ficha")


def un_aviso_de_una_reserva_que_no_esta_guardada_no_tiene_dueno(c):
    """Y POR ESO NO SE ESCONDE. Darle por dueña una reserva que no existe seria peor que
    dejarlo en la lista: no habria ninguna ficha que abrir para leerlo. Se queda en el
    dashboard, que es el unico sitio que le queda."""
    conn = comun.base_limpia()
    _aviso(conn, "CUARTO_DOBLE",
           "La reserva 900999 aparece dos veces en Opera con cuartos distintos.")

    duenos = A.de_quien_son(conn, _abiertos(conn))
    c.igual(duenos, {}, "no se le inventa dueña")
    conn.close()
    import main

    d = main.dashboard(HOY.isoformat(), user=USUARIO)
    c.igual(len(d["alertas_sueltas"]), 1, "y sigue saliendo en el dashboard")


def la_alerta_de_opera_no_sale_dos_veces_en_la_ficha(c):
    """Las de Opera ya tenian su propio apartado en la ficha, con su explicacion —si
    hablan de comida salen tambien en Restaurantes—. Repetirlas abajo haria dudar de si
    son dos cosas distintas."""
    conn = comun.base_limpia()
    _reserva(conn, "900205", _dia(0), _dia(3), room="22")
    _aviso(conn, "ALERTA_OPERA", "Hab. 22: alergia al mani.", referencia_texto="900205")
    _aviso(conn, "REGIMEN_EN_CONFLICTO", "Hab. 22: el regimen no cuadra.",
           referencia_texto="900205")
    conn.close()
    import main

    ficha = main.detalle_reserva("900205", user=USUARIO)
    c.igual(ficha["alertas_opera"], ["Hab. 22: alergia al mani."],
            "la de Opera va en su apartado de siempre")
    c.igual([a["mensaje"] for a in ficha["avisos"]], ["Hab. 22: el regimen no cuadra."],
            "y abajo solo la que no estaba arriba")


def la_pantalla_pone_el_signo_junto_al_numero(c):
    """«El signo de alerta a la par del numero de reserva», dicho tal cual por el lodge.
    Si el signo no se dibuja, los avisos que salieron del contador no los ve nadie."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    c.cierto("marcaAvisos(r.conf_no, r.avisos)" in html,
             "la fila de Reservas pregunta por los avisos de esa reserva")

    cuerpo = _cuerpo("marcaAvisos")
    c.cierto("⚠" in cuerpo, "y dibuja el signo")
    c.cierto("verDetalleReserva" in cuerpo, "que abre la ficha, que es adonde invita")
    c.cierto("if (!n) return" in cuerpo, "y no sale cuando no hay nada que avisar")


def la_ficha_de_la_reserva_ensena_sus_avisos(c):
    """El signo invita a abrir; si al abrir no esta el texto, el signo es una broma."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    c.cierto("(r.avisos || []).length" in html, "la ficha mira si la reserva trae avisos")
    c.cierto("escaparHTML(a.mensaje)" in html,
             "y escapa el texto, que lo escribio una persona")


def main():
    return comun.correr("Alertas del dashboard", [
        un_aviso_de_tour_es_del_dia_de_su_tour,
        un_aviso_de_reserva_dura_toda_la_estadia,
        la_fecha_sale_del_texto_cuando_no_hay_a_quien_apuntar,
        un_aviso_de_amenidad_hereda_la_estadia_de_su_reserva,
        un_aviso_vencido_no_sale_en_la_pantalla_de_hoy,
        un_dia_pasado_se_puede_ir_a_ver_a_proposito,
        un_aviso_sin_fecha_sale_siempre,
        un_aviso_de_una_reserva_cancelada_no_sale,
        el_aviso_de_cancelacion_no_se_esconde_a_si_mismo,
        se_cuentan_los_de_otras_fechas_para_no_perderlos_de_vista,
        el_dashboard_separa_los_que_no_tienen_fecha,

        la_tarjeta_del_dia_no_cuenta_lo_que_no_es_de_ningun_dia,
        un_aviso_sin_dueno_sigue_a_la_vista_aunque_no_se_cuente,
        un_aviso_sin_fecha_de_una_reserva_se_va_a_su_ficha,
        la_lista_de_reservas_dice_cuantos_avisos_tiene_cada_una,
        un_aviso_que_nombra_la_reserva_en_el_texto_tambien_es_de_ella,
        un_aviso_de_una_reserva_que_no_esta_guardada_no_tiene_dueno,
        la_alerta_de_opera_no_sale_dos_veces_en_la_ficha,
        la_pantalla_pone_el_signo_junto_al_numero,
        la_ficha_de_la_reserva_ensena_sus_avisos,
    ])


if __name__ == "__main__":
    sys.exit(main())
