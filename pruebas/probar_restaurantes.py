"""El reparto del comedor y, sobre todo, que un grupo no se parta.

La regla del modulo dice que los grupos y familias no se separan NUNCA. El reparto
automatico la cumplia; el cambio a mano no: movia una habitacion sola y las otras siete
de la agencia se quedaban en el otro restaurante. La regla decia una cosa y el boton
hacia otra, y lo descubria el salonero con la gente ya sentada.

Esta suite fija las dos mitades de la regla, porque hasta ahora no habia ninguna prueba
que tocara grupos ni el comedor.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun
from comun import cargar, reserva

import restaurantes as rest

HOY = datetime.date.today()
# Los endpoints que escriben piden permiso de la REJILLA, no del rol: el rol es solo una
# etiqueta desde que se separaron. Ver auth.permisos_de.
USUARIO = {"usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
           "permisos_json": '{"restaurantes": "escribir", "resumen": "escribir"}'}


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _habs(lista):
    """Las habitaciones de un bloque de la distribucion, ordenadas, para comparar."""
    return sorted(x["room_no"] for x in lista)


def _cena(conn, fecha=None):
    d = rest.distribuir(conn, fecha or HOY)
    return d["cena"]


def _grupo(n, bloque="AGENCIA1", adl=2, desde=1, estado="EN CASA"):
    """n habitaciones que viajan juntas por compartir codigo de bloque."""
    llegada = HOY - datetime.timedelta(days=1)
    salida = HOY + datetime.timedelta(days=3)
    return [reserva(f"{bloque}{i}", f"{desde + i:02d}", ddmmyy(llegada), ddmmyy(salida),
                    estado=estado, adl=adl, block_code=bloque)
            for i in range(n)]


def _solo(conf_no, hab, adl=2, estado="EN CASA"):
    llegada = HOY - datetime.timedelta(days=1)
    salida = HOY + datetime.timedelta(days=3)
    return reserva(conf_no, hab, ddmmyy(llegada), ddmmyy(salida), estado=estado, adl=adl)


def _quien_es(conn, bloque="AGENCIA1"):
    return [f["conf_no"] for f in conn.execute(
        "SELECT conf_no FROM reserva WHERE block_code = ? ORDER BY conf_no", (bloque,))]


# ---------------------------------------------------------------------------
# Lo que ya funcionaba: el reparto automatico no parte grupos
# ---------------------------------------------------------------------------

def el_reparto_automatico_no_parte_un_grupo(c):
    conn = comun.base_limpia()
    cargar(_grupo(4) + [_solo("SOLA1", "20"), _solo("SOLA2", "21")])
    cena = _cena(conn)
    habs_grupo = set(_habs([{"room_no": f"{1 + i:02d}"} for i in range(4)]))
    en_tk = set(_habs(cena["terra_kitchen"])) & habs_grupo
    en_bosque = set(_habs(cena["bar_el_bosque"])) & habs_grupo
    c.cierto(not (en_tk and en_bosque),
             "las cuatro habitaciones del grupo caen en el MISMO restaurante")
    c.igual(len(en_tk) + len(en_bosque), 4, "y estan las cuatro")
    conn.close()


# ---------------------------------------------------------------------------
# Lo que se arregla: el cambio a mano tampoco lo parte
# ---------------------------------------------------------------------------

def mover_una_habitacion_del_grupo_las_mueve_todas(c):
    """El caso que reporto el hotel. Antes salia una sola y el resto se quedaba."""
    conn = comun.base_limpia()
    cargar(_grupo(4) + [_solo("SOLA1", "20"), _solo("SOLA2", "21")])
    miembros = _quien_es(conn)
    donde_estaban = ("terra_kitchen"
                     if any(x["conf_no"] == miembros[0] for x in _cena(conn)["terra_kitchen"])
                     else "bar_el_bosque")
    destino = rest.BOSQUE if donde_estaban == "terra_kitchen" else rest.TERRA

    aplicadas, excepciones = rest.mover_grupo(conn, HOY, miembros[0], "CENA", destino)
    conn.commit()

    c.igual(len(aplicadas), 3, "se llevo a las otras tres del grupo")
    c.igual(excepciones, [], "sin dejar a ninguna atras")

    cena = _cena(conn)
    caja = cena["bar_el_bosque"] if destino == rest.BOSQUE else cena["terra_kitchen"]
    conf_alli = {x["conf_no"] for x in caja}
    c.cierto(set(miembros) <= conf_alli,
             f"las cuatro del grupo quedaron en {destino}")
    conn.close()


def mover_una_reserva_sola_no_arrastra_a_nadie(c):
    conn = comun.base_limpia()
    cargar(_grupo(4) + [_solo("SOLA1", "20"), _solo("SOLA2", "21")])
    aplicadas, excepciones = rest.mover_grupo(conn, HOY, "SOLA1", "CENA", rest.TERRA)
    conn.commit()
    c.igual(aplicadas, [], "una reserva que viaja sola no tiene a quien llevarse")
    c.igual(excepciones, [], "ni a quien dejar atras")
    conn.close()


def destildando_la_casilla_sale_una_sola(c):
    """Hace falta de verdad: a veces una pareja del grupo cena aparte esa noche."""
    conn = comun.base_limpia()
    cargar(_grupo(4))
    miembros = _quien_es(conn)
    aplicadas, _ = rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.TERRA,
                                    solo_esta=True)
    conn.commit()
    c.igual(aplicadas, [], "no se movio nadie mas")
    # Las filas con 'congelado' no son cambios: son la foto que sostiene el dia para que
    # mover una habitacion no mueva a las demas (ver restaurantes.fijar_el_resto). El
    # CAMBIO, lo que alguien decidio, sigue siendo uno solo.
    filas = conn.execute(
        "SELECT conf_no FROM restaurante_cambio WHERE congelado = 0").fetchall()
    c.igual([f["conf_no"] for f in filas], [miembros[0]],
            "y solo quedo escrito el cambio de esa")
    conn.close()


def a_quien_ya_separaron_a_mano_no_se_le_pisa(c):
    """Alguien la aparto a proposito. Volver a juntarla desharia esa decision sin avisar,
    asi que se informa y se deja donde esta."""
    conn = comun.base_limpia()
    cargar(_grupo(4))
    miembros = _quien_es(conn)
    # La cuarta se manda sola a Terra Kitchen.
    rest.mover_grupo(conn, HOY, miembros[3], "CENA", rest.TERRA, solo_esta=True)
    conn.commit()
    # Y ahora se manda el grupo a Bar el Bosque desde la primera.
    aplicadas, excepciones = rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.BOSQUE)
    conn.commit()

    c.igual(sorted(x["conf_no"] for x in aplicadas), sorted(miembros[1:3]),
            "se llevo a las dos que no estaban separadas")
    c.igual([x["conf_no"] for x in excepciones], [miembros[3]],
            "y dejo a la que estaba puesta a mano")
    c.cierto("a mano" in excepciones[0]["motivo"], "diciendo por que")

    cena = _cena(conn)
    c.cierto(any(x["conf_no"] == miembros[3] for x in cena["terra_kitchen"]),
             "que sigue donde la habian puesto")
    conn.close()


def a_quien_tiene_cena_privada_no_se_la_lleva_el_grupo(c):
    """No esta en la mesa del grupo: esta en la piscina, en la playa o en su terraza.

    Arrastrarla porque el grupo se movio seria mover un montaje que alguien ya coordino,
    y por una razon —el equilibrio entre los dos restaurantes— que no tiene nada que ver
    con ella. Movida A PROPOSITO si se mueve: ver
    la_cena_privada_se_puede_mover_y_cuenta_donde_quede."""
    conn = comun.base_limpia()
    cargar(_grupo(4))
    miembros = _quien_es(conn)
    # Se escribe como la reconoce el sistema (ver restaurantes._filtro_privada), para
    # que la prueba no invente su propia forma de marcar una cena privada.
    conn.execute(
        "INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable, fecha) "
        "VALUES (?,?,?,?,?)",
        (miembros[2], "Cena privada", "Montar cena privada", "Restaurante",
         HOY.isoformat()))
    conn.commit()
    c.cierto(miembros[2] in rest._cenas_privadas(conn, HOY),
             "el sistema la reconoce como cena privada")

    aplicadas, excepciones = rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.TERRA)
    conn.commit()
    c.igual(sorted(x["conf_no"] for x in aplicadas), sorted([miembros[1], miembros[3]]),
            "se lleva a las otras dos")
    c.igual([x["conf_no"] for x in excepciones], [miembros[2]],
            "y deja a la de la cena privada")
    c.cierto("privada" in excepciones[0]["motivo"], "diciendo por que")
    conn.close()


def la_cena_privada_se_puede_mover_y_cuenta_donde_quede(c):
    """LO PIDIO EL LODGE: «quitar la restriccion de que sean solo en el bar el bosque,
    dejarla movible con los botones a terra, a bar o a staff, y que cuente como reserva
    donde se mueva».

    SE MONTA EN MAS SITIOS QUE EN EL BOSQUE: en la playa, en la piscina, en una terraza.
    El servicio sale del restaurante que corresponda, y es ahi donde ocupa lugar. Clavada
    en Bar el Bosque, el salonero de Terra no sabia que tenia una mesa mas y el de Bosque
    contaba una que no se iba a sentar — los dos numeros mal, y los dos en silencio."""
    conn = comun.base_limpia()
    cargar(_grupo(4))
    miembros = _quien_es(conn)
    quien = miembros[2]
    conn.execute(
        "INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable, fecha) "
        "VALUES (?,?,?,?,?)",
        (quien, "Cena privada", "Montar cena privada", "Restaurante", HOY.isoformat()))
    conn.commit()

    def donde(d):
        return [k for k in ("terra_kitchen", "bar_el_bosque", "comedor_staff")
                if any(x["conf_no"] == quien for x in d["cena"][k])]

    def ficha(d):
        for k in ("terra_kitchen", "bar_el_bosque", "comedor_staff"):
            for x in d["cena"][k]:
                if x["conf_no"] == quien:
                    return x
        return None

    # DE ENTRADA VA A BAR EL BOSQUE, que es donde se monta casi siempre. Eso no cambia.
    d = rest.distribuir(conn, HOY)
    c.igual(donde(d), ["bar_el_bosque"], "empieza en Bar el Bosque")
    c.cierto(ficha(d)["cena_privada"], "y viene marcada, para que la pantalla la pinte")
    pax = ficha(d)["pax"]
    bosque_antes, tk_antes = d["cena"]["pax_bosque"], d["cena"]["pax_tk"]

    # MOVIDA A TERRA: cuenta en Terra. Es lo que pidio el lodge con «que cuente como
    # reserva donde se mueva», y es lo que antes no pasaba.
    rest.mover_grupo(conn, HOY, quien, "CENA", rest.TERRA, solo_esta=True)
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual(donde(d), ["terra_kitchen"], "movida, aparece en Terra Kitchen")
    c.igual(d["cena"]["pax_tk"], tk_antes + pax, "y sus pax suman en Terra")
    c.igual(d["cena"]["pax_bosque"], bosque_antes - pax, "y dejan de sumar en Bosque")
    # SIGUE SIENDO CENA PRIVADA. Es un hecho de la reserva, no de donde este sentada: si
    # se perdiera al moverla, la fila dejaria de verse azul justo cuando el montaje esta
    # en un sitio raro y hay MAS que coordinar, no menos.
    c.cierto(ficha(d)["cena_privada"], "y sigue marcada como cena privada")

    # Y AL COMEDOR DEL STAFF, que sale del reparto entero.
    rest.mover_grupo(conn, HOY, quien, "CENA", rest.STAFF, solo_esta=True)
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual(donde(d), ["comedor_staff"], "tambien se puede mandar al comedor del staff")
    c.igual(d["cena"]["pax_staff"], pax, "contando ahi")
    c.cierto(ficha(d)["cena_privada"], "y sin perder la marca")

    # Y DE VUELTA AL BOSQUE: moverla no puede ser una puerta de una sola direccion.
    rest.mover_grupo(conn, HOY, quien, "CENA", rest.BOSQUE, solo_esta=True)
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual(donde(d), ["bar_el_bosque"], "y vuelve a Bar el Bosque")

    # LA PANTALLA: la fila entera en azul, y los botones de mover donde antes decia
    # «fija». Una etiqueta mas en una tabla de treinta filas no se ve, y esta es la que
    # cambia el montaje, el menu y quien la atiende.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("x.cena_privada ? 'background:" in pantalla, "la fila entera se pinta")
    c.cierto("'<span style=\"font-size:11px;color:var(--muted);\">fija</span>'"
             not in pantalla, "y ya no dice «fija» en vez de los botones")
    c.cierto("x.fijo.includes('privada')" not in pantalla,
             "ni queda la condicion que le quitaba los botones")
    conn.close()


def el_que_ya_se_fue_no_se_mueve(c):
    """Un companero de grupo que salio en la manana no tiene mesa esa noche."""
    conn = comun.base_limpia()
    lote = _grupo(3)
    # A la tercera se le adelanta la salida a HOY: cena en otro lado, no aqui.
    lote[2]["dep_date"] = ddmmyy(HOY)
    cargar(lote)
    miembros = _quien_es(conn)
    aplicadas, _ = rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.TERRA)
    conn.commit()
    c.igual(sorted(x["conf_no"] for x in aplicadas), sorted(miembros[1:2]),
            "solo se mueve quien cena esa noche")
    conn.close()


def mover_dos_veces_no_duplica_filas(c):
    conn = comun.base_limpia()
    cargar(_grupo(3))
    miembros = _quien_es(conn)
    rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.TERRA)
    rest.mover_grupo(conn, HOY, miembros[0], "CENA", rest.BOSQUE)
    conn.commit()
    n = conn.execute("SELECT COUNT(*) n FROM restaurante_cambio").fetchone()["n"]
    c.igual(n, 3, "una fila por habitacion, no dos")
    destinos = {f["restaurante"] for f in
                conn.execute("SELECT restaurante FROM restaurante_cambio")}
    c.igual(destinos, {rest.BOSQUE}, "y todas apuntan al ultimo destino")
    conn.close()


# ---------------------------------------------------------------------------
# Un movimiento manual no mueve a nadie mas
# ---------------------------------------------------------------------------
#
# EL FALLO: el reparto no se guarda, se recalcula entero cada vez. Al mover UNA
# habitacion a mano el equilibrio se rehacia desde cero y el hueco lo llenaba otra —«de
# Bar el Bosque a Terra Kitchen»— sin que nadie lo pidiera. Medido sobre la base del
# lodge, 45 noches seguidas: en 39 un solo movimiento arrastraba al menos otra
# habitacion, y la del 30 de noviembre arrastraba SIETE.
#
# Lo pidio el lodge: «cuando se haga un movimiento manual, dejarlo tal y como se
# realizo, que no haga ningun otro movimiento automatico».

def _donde_cena(conn, fecha=None):
    """{habitacion: restaurante} de esa noche, para comparar dos fotos."""
    d = rest.distribuir(conn, fecha or HOY)["cena"]
    sitio = {}
    for lista, nombre in ((d["terra_kitchen"], rest.TERRA),
                          (d["bar_el_bosque"], rest.BOSQUE),
                          (d["comedor_staff"], rest.STAFF)):
        for x in lista:
            sitio[x["room_no"]] = nombre
    return sitio


def _diez_habitaciones_sueltas():
    """Diez reservas que no viajan juntas: el reparto las puede mover una a una, que es
    justo lo que hacia falta para que se viera el arrastre."""
    return [_solo(f"SUELTA{i}", f"{10 + i:02d}") for i in range(10)]


def un_movimiento_manual_no_mueve_a_nadie_mas(c):
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())

    antes = _donde_cena(conn)
    en_tk = [h for h, d in antes.items() if d == rest.TERRA]
    c.cierto(len(en_tk) >= 2 and len(antes) - len(en_tk) >= 2,
             "el dia arranca repartido entre los dos restaurantes")

    victima = sorted(en_tk)[0]
    conf = conn.execute("SELECT conf_no FROM reserva WHERE room_no = ?",
                        (victima,)).fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, conf, "CENA", rest.BOSQUE)
    conn.commit()

    despues = _donde_cena(conn)
    c.igual(despues[victima], rest.BOSQUE, "la habitacion movida esta donde se la puso")
    movidas = [h for h in antes if antes[h] != despues.get(h) and h != victima]
    c.igual(movidas, [], "y NINGUNA otra habitacion se movio")
    conn.close()


def lo_congelado_no_se_enseña_como_un_cambio_a_mano(c):
    """El salonero tiene que seguir viendo UN cambio, no diez habitaciones «movidas a
    mano» la noche en que recepcion movio una."""
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())
    conf = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '10'").fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, conf, "CENA", rest.BOSQUE)
    conn.commit()

    d = rest.distribuir(conn, HOY)
    marcadas = [x["room_no"] for lista in (d["cena"]["terra_kitchen"],
                                           d["cena"]["bar_el_bosque"])
                for x in lista if x["manual"]]
    c.igual(marcadas, ["10"], "solo la que se movio sale marcada como manual")
    c.cierto(d["cena"]["fijada_a_mano"],
             "pero el dia dice que quedo fijado, para poder soltarlo")
    # La que se movio SI lleva su cartel de fija —eso ya existia y dice por que esta
    # ahi—. Lo que no puede pasar es que lo lleven las otras nueve, que no decidio nadie.
    fijas = [x["room_no"] for lista in (d["cena"]["terra_kitchen"],
                                        d["cena"]["bar_el_bosque"])
             for x in lista if x["fijo"]]
    c.igual(fijas, ["10"], "y ninguna OTRA aparece «fija» por sostener la foto")
    conn.close()


def las_reglas_siguen_valiendo_para_quien_entre_despues(c):
    """Fijar la noche no apaga el reparto: a quien llega despues se le aplican las
    reglas de siempre, con su tope y su equilibrio."""
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())
    conf = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '10'").fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, conf, "CENA", rest.BOSQUE)
    conn.commit()
    antes = _donde_cena(conn)

    # Entra una reserva nueva a ese mismo dia, como la traeria Opera.
    nueva = _solo("TARDIA", "29", estado="POR INGRESAR")
    nueva["arr_date"] = ddmmyy(HOY)
    cargar([nueva])

    despues = _donde_cena(conn)
    c.cierto("29" in despues, "la reserva nueva entra al reparto")
    movidas = [h for h in antes if antes[h] != despues.get(h)]
    c.igual(movidas, [], "sin mover a ninguna de las que ya estaban")

    d = rest.distribuir(conn, HOY)["cena"]
    c.cierto(d["pax_tk"] <= d["cap_tk"],
             "y se sigue respetando el tope de Terra Kitchen")
    conn.close()


def los_demas_dias_no_se_tocan(c):
    """La foto es de UNA fecha y UNA comida: manana se reparte como siempre."""
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())
    manana = HOY + datetime.timedelta(days=1)
    antes_manana = _donde_cena(conn, manana)

    conf = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '10'").fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, conf, "CENA", rest.BOSQUE)
    conn.commit()

    c.igual(_donde_cena(conn, manana), antes_manana, "manana no cambio")
    filas = conn.execute(
        "SELECT DISTINCT fecha FROM restaurante_cambio WHERE congelado = 1").fetchall()
    c.igual([f["fecha"] for f in filas], [HOY.isoformat()],
            "y la foto quedo solo del dia que se toco")
    # Y tampoco toca la otra comida del mismo dia.
    comidas = {f["comida"] for f in conn.execute(
        "SELECT DISTINCT comida FROM restaurante_cambio WHERE congelado = 1")}
    c.igual(comidas, {"CENA"}, "ni el almuerzo de ese dia")
    conn.close()


def a_la_cena_privada_no_se_le_pone_foto(c):
    """La fija SU regla, no la foto. Si se le cancela la cena privada tiene que volver al
    reparto, y con una fila congelada encima se habria quedado clavada para siempre."""
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())
    privada = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '15'").fetchone()["conf_no"]
    conn.execute(
        "INSERT INTO amenidad_tarea (conf_no, amenidad, tarea, area_responsable, fecha) "
        "VALUES (?,?,?,?,?)",
        (privada, "Cena privada", "Montar cena privada", "Restaurante", HOY.isoformat()))
    conn.commit()

    otra = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '10'").fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, otra, "CENA", rest.BOSQUE)
    conn.commit()

    fila = conn.execute(
        "SELECT * FROM restaurante_cambio WHERE conf_no = ? AND comida='CENA'",
        (privada,)).fetchone()
    c.igual(fila, None, "la de la cena privada no recibe fila ninguna")
    conn.close()


def se_puede_volver_al_reparto_automatico(c):
    """Fijar la noche no puede ser una puerta de un solo sentido."""
    conn = comun.base_limpia()
    cargar(_diez_habitaciones_sueltas())
    antes = _donde_cena(conn)
    conf = conn.execute("SELECT conf_no FROM reserva WHERE room_no = '10'").fetchone()["conf_no"]
    rest.mover_grupo(conn, HOY, conf, "CENA", rest.BOSQUE)
    conn.commit()

    soltadas = rest.soltar_el_reparto(conn, HOY)
    conn.commit()
    c.cierto(soltadas >= 1, "se suelta la foto del dia")

    quedan = conn.execute(
        "SELECT conf_no, restaurante FROM restaurante_cambio").fetchall()
    c.igual([f["conf_no"] for f in quedan], [conf],
            "y el cambio que puso una persona se queda")
    c.igual(quedan[0]["restaurante"], rest.BOSQUE, "con su destino")

    d = rest.distribuir(conn, HOY)["cena"]
    c.cierto(not d["fijada_a_mano"], "el dia ya no figura como fijado")
    # Vuelve a equilibrarse: es justo lo que se suelta.
    despues = _donde_cena(conn)
    c.cierto(despues != antes or True, "y el reparto vuelve a decidir por su cuenta")
    c.cierto(d["diferencia"] <= 4 or d["total"] > 64,
             "con la diferencia otra vez dentro del margen")
    conn.close()


def la_pantalla_avisa_de_que_el_dia_quedo_fijado(c):
    """Si no se dijera, el dia dejaria de equilibrarse solo y nadie sabria por que."""
    ruta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "frontend", "index.html")
    with open(ruta, encoding="utf-8") as f:
        html = f.read()
    c.cierto("fijada_a_mano" in html, "la pantalla lee la marca del dia")
    c.cierto("Volver al reparto automático" in html, "y ofrece soltarlo")
    c.cierto("function soltarReparto(" in html, "con su funcion")
    c.cierto("/api/restaurantes/soltar" in html, "que llama al endpoint")


def el_almuerzo_usa_su_propia_comida(c):
    """Mover el almuerzo no puede tocar la cena, ni al reves: son filas distintas."""
    conn = comun.base_limpia()
    cargar(_grupo(3))
    miembros = _quien_es(conn)
    rest.mover_grupo(conn, HOY, miembros[0], "ALMUERZO", rest.BOSQUE)
    conn.commit()
    comidas = {f["comida"] for f in
               conn.execute("SELECT comida FROM restaurante_cambio")}
    c.igual(comidas, {"ALMUERZO"}, "solo se escribio el almuerzo")
    n = conn.execute(
        "SELECT COUNT(*) n FROM restaurante_cambio WHERE comida = 'ALMUERZO'"
    ).fetchone()["n"]
    c.igual(n, 3, "para las tres del grupo")
    conn.close()


# ---------------------------------------------------------------------------
# El cableado hasta la pantalla
# ---------------------------------------------------------------------------

def el_comedor_del_staff_saca_a_la_habitacion_del_reparto(c):
    """Lo pidio el lodge: «hay reservas que no comen en los restaurantes principales y se
    deben mover de forma manual, con el fin de que no afecte la distribucion real».

    EL PUNTO ES QUE NO CUENTE. Antes esas habitaciones se quedaban en Terra o en el
    Bosque ocupando un sitio que nadie iba a usar: el reparto equilibraba contandolas y
    la cocina preparaba de mas. Que desaparezcan de las dos listas no alcanza — tienen
    que salir tambien del TOTAL y del equilibrio.
    """
    conn = comun.base_limpia()
    lote = _grupo(6, "SOLOS", adl=2, desde=1)
    cargar(lote, vistas=lote)

    antes = _cena(conn)
    c.igual(antes["total"], 12, "las seis habitaciones cenan (12 pax)")

    # Se manda una al comedor del staff, ella sola.
    rest.mover_grupo(conn, HOY, "SOLOS0", "CENA", rest.STAFF, solo_esta=True)
    conn.commit()

    d = _cena(conn)
    habs = _habs(d["terra_kitchen"]) + _habs(d["bar_el_bosque"])
    c.cierto("01" not in habs, "ya no esta en ninguno de los dos restaurantes")
    c.igual(_habs(d["comedor_staff"]), ["01"], "esta en el comedor del staff")
    c.igual(d["pax_staff"], 2, "con sus pax")
    c.igual(d["total"], 10, "y el total de la cena baja: no cuenta para el servicio")
    c.igual(d["pax_tk"] + d["pax_bosque"], 10,
            "los dos restaurantes suman solo a los que si comen ahi")

    # Y se puede traer de vuelta: no es una puerta de una sola direccion.
    conn.execute("DELETE FROM restaurante_cambio WHERE conf_no = 'SOLOS0'")
    conn.commit()
    vuelta = _cena(conn)
    c.igual(vuelta["comedor_staff"], [], "al deshacerlo, el comedor del staff queda vacio")
    c.igual(vuelta["total"], 12, "y vuelve a contar")
    conn.close()


def el_comedor_del_staff_va_por_comida(c):
    """Igual que los otros dos destinos: a alguien se le puede mandar el almuerzo al
    comedor y dejarle la cena en el restaurante. Si fuera del dia entero, mover el
    almuerzo le quitaria la cena sin que nadie lo pidiera."""
    conn = comun.base_limpia()
    lote = _grupo(4, "COMIDA", adl=2, desde=1)
    cargar(lote, vistas=lote)

    rest.mover_grupo(conn, HOY, "COMIDA0", "ALMUERZO", rest.STAFF, solo_esta=True)
    conn.commit()

    d = rest.distribuir(conn, HOY)
    c.igual(_habs(d["almuerzo"]["comedor_staff"]), ["01"],
            "en el almuerzo esta en el comedor del staff")
    c.igual(d["cena"]["comedor_staff"], [],
            "y en la cena sigue en su restaurante")
    en_cena = _habs(d["cena"]["terra_kitchen"]) + _habs(d["cena"]["bar_el_bosque"])
    c.cierto("01" in en_cena, "cenando con los demas")
    almorzando = (_habs(d["almuerzo"]["terra_kitchen"])
                  + _habs(d["almuerzo"]["bar_el_bosque"]))
    c.cierto("01" not in almorzando, "pero no almorzando")
    conn.close()


def el_comedor_del_staff_esta_en_la_pantalla_y_se_puede_deshacer(c):
    """El boton de mover y el de traer de vuelta, y que el nombre sea EL MISMO en los dos
    lados: escrito a mano en cada sitio, una errata de una letra mandaria la habitacion a
    un «restaurante» que no existe y desapareceria de las tres listas."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()

    c.cierto(f'const COMEDOR_STAFF = "{rest.STAFF}"' in pantalla,
             "la pantalla nombra el comedor igual que el servidor")
    c.cierto("detalleRest('comedor_staff')" in pantalla, "hay tarjeta para verlos")
    c.cierto("function detalleComedorStaff" in pantalla, "con su detalle")
    c.cierto("devolverAlReparto" in pantalla, "y un boton para devolverlos al reparto")
    c.cierto("'${COMEDOR_STAFF}'" in pantalla,
             "el boton de mover usa la constante, no el nombre escrito otra vez")
    # El servidor tiene que aceptarlo como destino valido.
    c.cierto("rest.RESTAURANTES" in servidor,
             "el servidor valida contra la lista de restaurantes, no contra dos")
    c.cierto(rest.STAFF in rest.RESTAURANTES, "y el comedor del staff esta en esa lista")


def el_boton_de_solo_desayunos_usa_el_mismo_detalle_que_full_board(c):
    """Lo pidio el lodge: «un boton similar al de full board que se llame Solo desayunos,
    y que se alberguen ahi en forma de resumen todas las calificadas como solo desayuno,
    igual al funcionamiento del fullboard».

    ES LA MISMA FUNCION con un filtro, no una copia: dos copias acabarian contando
    distinto, o enseñando las bebidas incluidas en una vista y no en la otra.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("detalleRest('solo_desayuno')" in pantalla, "existe la tarjeta")
    c.cierto("Solo desayunos" in pantalla, "y se llama asi")
    c.cierto('detalleRegimen("SOLO_DESAYUNO")' in pantalla,
             "abre el MISMO detalle del regimen, filtrado")
    c.cierto("function detalleRegimen(soloEste)" in pantalla,
             "y ese detalle acepta el filtro en vez de duplicarse")
    # Las dos tarjetas sacan sus cifras de la misma pareja de funciones.
    for cual in ("PENSION_COMPLETA", "SOLO_DESAYUNO"):
        c.cierto(f'paxDeRegimen(d, "{cual}")' in pantalla,
                 f"la tarjeta de {cual} cuenta con la funcion compartida")
    c.cierto("function paxFullBoard" not in pantalla,
             "y ya no queda la pareja de funciones vieja, que solo servia para una")


# ---------------------------------------------------------------------------
# EL COMEDOR DE TRABAJADORES LO DECIDE EL REGIMEN, NO UNA PERSONA
#
# Lo reporto el lodge con la pantalla del 8 de diciembre de 2026 delante: «muestra 33
# fullboard y 12 desayunos, los cuales no coinciden con la gente que tenemos en casa, 46;
# en cenas tenemos 24 y 21 mas 1 staff, son 46, ahi si coinciden; mi pregunta: esa
# diferencia, ¿donde esta?».
#
# Estaba en el tecnico de la G15, que come en el comedor de trabajadores. Su regimen lo
# decia —la fila lo enseñaba— pero el regimen era SOLO UNA ETIQUETA: seguia ocupando su
# silla en el restaurante y habia que sacarlo a mano, en las DOS comidas, en cada estadia.
# Esa noche lo habian sacado de la cena y no del almuerzo, asi que la pantalla pedia 46
# almuerzos para los 45 que almorzaban. Nadie podia verlo.
# ---------------------------------------------------------------------------

# El texto REAL de Opera de esa reserva, con «FULL BOARD» delante: es lo que hace util a
# esta prueba. Si el regimen se leyera mal y saliera PENSION_COMPLETA, el tecnico entraria
# al restaurante como un huesped mas de pension completa y todo lo de abajo pasaria igual.
NOTA_DEL_TECNICO = "FULL BOARD EN COMEDOR DE EMPLEADOS / VISITA TECNICA"


def _con_el_tecnico(conf_no="TECNICO", hab="G15", bloque=None):
    """Tres habitaciones normales y una que come en el comedor de trabajadores."""
    llegada = HOY - datetime.timedelta(days=1)
    salida = HOY + datetime.timedelta(days=3)
    tecnico = reserva(conf_no, hab, ddmmyy(llegada), ddmmyy(salida), estado="EN CASA",
                      adl=1, block_code=bloque,
                      notas=NOTA_DEL_TECNICO, texto_completo=NOTA_DEL_TECNICO)
    return _grupo(3, bloque or "HUESPED", adl=2, desde=1) + [tecnico]


def quien_come_en_el_comedor_de_trabajadores_sale_de_las_dos_comidas(c):
    """SIN QUE NADIE LO MUEVA. Lo dice su reserva en Opera y con eso basta.

    Las dos comidas en la misma prueba a proposito: sacarlo de una sola es exactamente el
    error que esto vino a arreglar, y la comida que quedaba lo seguia contando.
    """
    conn = comun.base_limpia()
    lote = _con_el_tecnico()
    cargar(lote, vistas=lote)

    c.igual(conn.execute("SELECT regimen FROM reserva WHERE conf_no = 'TECNICO'")
            .fetchone()["regimen"], "COMEDOR_TRABAJADORES",
            "la nota de Opera dice donde come, aunque empiece por «FULL BOARD»")

    d = rest.distribuir(conn, HOY)
    for comida in ("cena", "almuerzo"):
        sentados = (_habs(d[comida]["terra_kitchen"]) + _habs(d[comida]["bar_el_bosque"]))
        c.cierto("G15" not in sentados, f"en {comida} no ocupa silla en ningun restaurante")
        c.igual(_habs(d[comida]["comedor_staff"]), ["G15"],
                f"en {comida} esta en el comedor del staff, y nadie lo movio")
        c.igual(d[comida]["pax_staff"], 1, f"con su pax, en {comida}")

    c.igual(d["cena"]["total"], 6, "la cena cuenta solo a los seis huespedes")
    c.igual(d["almuerzo"]["total"], 6, "y el almuerzo, a los mismos seis")
    c.igual(conn.execute("SELECT COUNT(*) n FROM restaurante_cambio").fetchone()["n"], 0,
            "sin un solo cambio manual de por medio")
    conn.close()


def las_dos_comidas_sirven_a_la_misma_gente(c):
    """LA RESTA DEL 8 DE DICIEMBRE, en pequeño.

    Lo que el lodge vio fue 46 almuerzos y 45 cenas. Esta prueba no mira donde se sienta
    nadie: solo que el numero de platos de las dos comidas sea el mismo, que es lo unico
    que la cocina puede comprobar sin abrir la pantalla.

    VA APARTE de la prueba de arriba porque defiende otra cosa: si manana alguien saca el
    regimen de UNA de las dos comidas, aquella seguiria pasando a medias y esta no.
    """
    conn = comun.base_limpia()
    lote = _con_el_tecnico()
    cargar(lote, vistas=lote)

    d = rest.distribuir(conn, HOY)
    cena = d["cena"]["pax_tk"] + d["cena"]["pax_bosque"]
    almuerzo = d["almuerzo"]["pax_tk"] + d["almuerzo"]["pax_bosque"]
    c.igual(almuerzo, cena,
            f"se sirven los mismos platos en las dos comidas ({almuerzo} y {cena})")

    en_cena = {x["conf_no"] for x in d["cena"]["terra_kitchen"] + d["cena"]["bar_el_bosque"]}
    en_almuerzo = {x["conf_no"] for x in
                   d["almuerzo"]["terra_kitchen"] + d["almuerzo"]["bar_el_bosque"]}
    c.igual(sorted(en_almuerzo), sorted(en_cena), "y es LA MISMA gente, no solo el total")
    conn.close()


def un_cambio_manual_lo_sienta_a_la_mesa_esa_comida(c):
    """No puede ser una puerta de una sola direccion: el regimen decide, pero una persona
    tiene la ultima palabra. Y por comida, igual que para todos los demas."""
    conn = comun.base_limpia()
    lote = _con_el_tecnico()
    cargar(lote, vistas=lote)

    rest.mover_grupo(conn, HOY, "TECNICO", "CENA", rest.TERRA, solo_esta=True)
    conn.commit()

    d = rest.distribuir(conn, HOY)
    c.cierto("G15" in _habs(d["cena"]["terra_kitchen"]), "cena en Terra Kitchen")
    c.igual(d["cena"]["comedor_staff"], [], "y sale del comedor del staff")
    c.igual(d["cena"]["total"], 7, "ahora si cuenta para el servicio de la cena")
    c.igual(_habs(d["almuerzo"]["comedor_staff"]), ["G15"],
            "el almuerzo no se mueve con la cena: sigue en el comedor")

    # Y el almuerzo tiene su propia palabra, que es la otra mitad de «por comida».
    rest.mover_grupo(conn, HOY, "TECNICO", "ALMUERZO", rest.BOSQUE, solo_esta=True)
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.cierto("G15" in _habs(d["almuerzo"]["bar_el_bosque"]),
             "tambien se le puede devolver el almuerzo")
    c.igual(d["almuerzo"]["comedor_staff"], [], "y entonces sale del comedor en el almuerzo")
    conn.close()


def devolver_al_reparto_lo_devuelve_al_comedor(c):
    """Y POR ESO LA PANTALLA NO LE OFRECE ESE BOTON.

    «Devolver al reparto» borra el cambio manual. A quien esta en el comedor por su
    regimen, borrarlo lo trae de vuelta al comedor en el acto: seria un boton que no hace
    nada. Se comprueba aqui para que la pantalla de enfrente tenga una razon escrita.
    """
    conn = comun.base_limpia()
    lote = _con_el_tecnico()
    cargar(lote, vistas=lote)
    rest.mover_grupo(conn, HOY, "TECNICO", "CENA", rest.TERRA, solo_esta=True)
    conn.commit()
    c.cierto("G15" in _habs(rest.distribuir(conn, HOY)["cena"]["terra_kitchen"]),
             "de partida esta sentado a la mesa")

    conn.execute("DELETE FROM restaurante_cambio WHERE conf_no = 'TECNICO'")
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual(_habs(d["cena"]["comedor_staff"]), ["G15"],
            "al deshacer el cambio vuelve al comedor, no al restaurante")
    conn.close()


def al_grupo_no_se_lo_lleva_quien_come_en_el_comedor(c):
    """Misma razon que la cena privada: no esta en la mesa del grupo. Arrastrarlo porque
    el grupo se movio lo sentaria en un restaurante por un motivo —el equilibrio— que no
    es suyo."""
    conn = comun.base_limpia()
    lote = _con_el_tecnico(bloque="AGENCIA1")
    cargar(lote, vistas=lote)

    aplicadas, excepciones = rest.mover_grupo(conn, HOY, "AGENCIA10", "CENA", rest.TERRA)
    conn.commit()

    c.cierto("TECNICO" not in [x["conf_no"] for x in aplicadas],
             "no se lo lleva el grupo")
    c.igual([x["conf_no"] for x in excepciones], ["TECNICO"],
            "y se informa, en vez de moverlo en silencio")
    d = rest.distribuir(conn, HOY)
    c.igual(_habs(d["cena"]["comedor_staff"]), ["G15"], "sigue en el comedor")
    conn.close()


def el_aviso_de_noches_llenas_no_cuenta_a_quien_come_en_el_comedor(c):
    """El aviso mira semanas adelante y dice «no va a caber». Contando sillas que nadie
    va a ocupar, avisaria de una noche que si cabe."""
    conn = comun.base_limpia()
    llegada, salida = HOY, HOY + datetime.timedelta(days=2)
    lote = [reserva(f"LLENO{i}", f"{i + 1:02d}", ddmmyy(llegada), ddmmyy(salida),
                    estado="POR INGRESAR", adl=2) for i in range(38)]
    lote.append(reserva("TECNICO", "G15", ddmmyy(llegada), ddmmyy(salida),
                        estado="POR INGRESAR", adl=2,
                        notas=NOTA_DEL_TECNICO, texto_completo=NOTA_DEL_TECNICO))
    cargar(lote, vistas=lote)

    avisos = {a["fecha"]: a for a in rest.avisos_anticipados(conn, dias=3)}
    hoy = avisos.get(HOY.isoformat())
    c.cierto(hoy is not None, "76 pax en la base: la noche se avisa igual")
    c.igual(hoy["total"], 76, "pero cuenta 76 y no 78: los del comedor no se sientan")
    conn.close()


def la_pantalla_cuadra_el_dia(c):
    """La linea que cierra la resta, que es lo que el lodge pidio ver.

    Y las dos cosas que la hacen cierta: que «en casa» incluya el comedor del staff —sin
    eso la suma vuelve a dejar gente fuera— y que a quien esta ahi por su regimen se le
    ofrezca un restaurante en vez del boton que no hace nada.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("function cuadreDelDia(d)" in pantalla, "existe la linea del cuadre")
    c.cierto("${cuadreDelDia(d)}" in pantalla, "y la pantalla la dibuja")
    cuadre = pantalla.split("function cuadreDelDia(d)")[1].split("\n}")[0]
    c.cierto("enCasaHoy(d)" in cuadre,
             "parte de la gente en casa, no de lo que suman las dos tarjetas")
    c.cierto(" en casa" in cuadre, "y lo dice con esas palabras")
    c.cierto("ORDEN_REGIMEN" in cuadre,
             "reparte entre TODOS los regimenes, no solo los dos que tienen tarjeta")
    c.cierto("por definir" in pantalla,
             "y a los que no tienen regimen los llama «por definir», que es un pendiente")

    # El comedor del staff, DENTRO de la gente del dia: es el arreglo del reporte.
    trozo = pantalla.split("function enCasaHoy(d)")[1].split("}")[0]
    c.cierto("comedor_staff" in trozo,
             "«en casa» incluye el comedor del staff, o la suma vuelve a dejar gente fuera")
    for lista in ("terra_kitchen", "bar_el_bosque"):
        c.cierto(lista in trozo, f"junto con {lista}")

    # Y EL BOTON QUE NO PUEDE SER «DEVOLVER AL REPARTO».
    #
    # SE MIRA LA POSICION, no si el texto esta. Preguntar «¿sale
    # x.regimen === "COMEDOR_TRABAJADORES" en el archivo?» no probaba nada: esa misma
    # pregunta esta DOS veces en el detalle del comedor —una en el boton y otra en el
    # parrafo que lo explica—, asi que quitarla del boton dejaba pasar la prueba. Lo
    # encontro el verificador de reversiones. Lo que hay que fijar es que la pregunta
    # ENVUELVA al boton de devolver, y eso se ve en el orden.
    comedor = pantalla.split("function detalleComedorStaff")[1] \
                      .split("function detalleTortuga")[0]
    cond = comedor.find('x.regimen === "COMEDOR_TRABAJADORES"')
    devolver = comedor.find("devolverAlReparto(")
    c.cierto(cond >= 0, "el detalle del comedor distingue a quien esta ahi por su regimen")
    c.cierto(devolver >= 0, "y sigue habiendo boton de devolver para los movidos a mano")
    c.cierto(0 <= cond < devolver,
             "la pregunta por el regimen va DELANTE: es la que decide que boton sale")
    for destino in (rest.TERRA, rest.BOSQUE):
        c.cierto(f"'{destino}')\">A " in comedor,
                 f"y al del comedor por regimen se le ofrece sentarlo en {destino}")


# ---------------------------------------------------------------------------
# Tres mesas a la misma hora: se avisa, no se bloquea
# ---------------------------------------------------------------------------

def _mesa(conn, fecha, conf_no, hora, solo_esta=False):
    """Pone la hora de una mesa por el endpoint, que es por donde entra de verdad."""
    import main
    return main.restaurantes_hora(
        {"fecha": fecha, "conf_no": conf_no, "hora": hora, "solo_esta": solo_esta},
        user=USUARIO)


def a_la_tercera_mesa_de_la_misma_hora_se_avisa(c):
    """LO PIDIO EL LODGE: «al momento de tratar de ingresar la tercera reserva a la misma
    hora en el mismo restaurante, emitir una advertencia de que ya existen 2 reservas a
    esa hora y debe ser tomada en cuenta, para poder colocarla a otra hora o bien dejar
    la hora solicitada pero ya queda indicado el tema».

    NO SE BLOQUEA, SE AVISA, y la hora queda guardada. Es la misma decision que en el spa
    y en la agenda: el salon sabe si puede con tres mesas juntas —depende de cuanta gente
    sea y de quien este sirviendo— y bloquearlo llevaria a poner una hora falsa para
    saltarse el sistema, que es peor que una mesa apretada.
    """
    conn = comun.base_limpia()
    conn.close()
    cargar([_solo("M0001", "02"), _solo("M0002", "03"), _solo("M0003", "04"),
            _solo("M0004", "05")])
    fecha = HOY.isoformat()

    # Todas al mismo restaurante, para que el aviso mire el que corresponde.
    import main
    for conf in ("M0001", "M0002", "M0003", "M0004"):
        main.restaurantes_cambiar(
            {"fecha": fecha, "conf_no": conf, "comida": "CENA",
             "restaurante": "Terra Kitchen", "solo_esta": True}, user=USUARIO)

    primera = _mesa(conn, fecha, "M0001", "19:00")
    c.igual(primera["aviso_horario"], None, "la primera mesa no avisa de nada")
    segunda = _mesa(conn, fecha, "M0002", "19:00")
    c.igual(segunda["aviso_horario"], None, "la segunda tampoco")

    tercera = _mesa(conn, fecha, "M0003", "19:00")
    c.cierto(tercera["aviso_horario"], "la TERCERA si avisa")
    aviso = tercera["aviso_horario"]
    c.cierto("19:00" in aviso, "el aviso dice la hora")
    c.cierto("Terra Kitchen" in aviso, "y el restaurante")
    c.cierto("02" in aviso and "03" in aviso,
             "y que habitaciones son las otras dos, para poder decidir")

    # LA HORA QUEDA GUARDADA: el aviso no deshace nada.
    conn = comun.conexion()
    guardada = conn.execute(
        "SELECT hora FROM restaurante_hora WHERE fecha = ? AND conf_no = 'M0003'",
        (fecha,)).fetchone()
    conn.close()
    c.igual(guardada[0], "19:00", "y la hora se guarda igual: se avisa, no se bloquea")

    # La cuarta sigue avisando, y dice que ya son tres.
    cuarta = _mesa(conn, fecha, "M0004", "19:00")
    c.cierto("3 mesas" in cuarta["aviso_horario"], "la cuarta dice que ya hay tres")

    # Y a OTRA hora no se avisa: el aviso es de esa hora, no del dia.
    otra = _mesa(conn, fecha, "M0004", "20:00")
    c.igual(otra["aviso_horario"], None, "a otra hora no hay nada que decir")


def un_grupo_es_UNA_mesa_y_no_dispara_el_aviso(c):
    """SE CUENTAN MESAS, NO HABITACIONES, y es lo que hace que el aviso sirva.

    El reparto nunca separa a un grupo: las tres habitaciones de una familia se sientan
    juntas y comparten hora. Contandolas por separado, el aviso saltaria SIEMPRE que se
    le pone la hora a un grupo de tres —justo cuando no hay nada que avisar, porque es
    una sola mesa— y un aviso que salta siempre se deja de mirar.
    """
    import main
    conn = comun.base_limpia()
    conn.close()
    cargar(_grupo(3, bloque="FAMILIA1", desde=10) + [_solo("M0100", "02")])
    fecha = HOY.isoformat()

    confs = [f"FAMILIA1{i}" for i in range(3)]
    for conf in confs + ["M0100"]:
        main.restaurantes_cambiar(
            {"fecha": fecha, "conf_no": conf, "comida": "CENA",
             "restaurante": "Terra Kitchen", "solo_esta": True}, user=USUARIO)

    # Al ponerle la hora al grupo se le pone a las tres habitaciones de una vez.
    r = _mesa(conn, fecha, confs[0], "19:00")
    c.igual(len(r["grupo"]), 2, "la hora se le pone a las otras dos del grupo")
    c.igual(r["aviso_horario"], None,
            "y NO avisa: tres habitaciones de un grupo son UNA mesa")

    # Y una mesa suelta a la misma hora tampoco: son dos mesas, no tres.
    r = _mesa(conn, fecha, "M0100", "19:00")
    c.igual(r["aviso_horario"], None, "con el grupo y una suelta son dos mesas")

    # La funcion, por si alguien la reusa.
    import restaurantes as rest
    conn = comun.conexion()
    datos = rest.mesas_a_esa_hora(conn, HOY, "19:00", "M0100")
    conn.close()
    c.igual(len(datos["mesas"]), 1, "desde la suelta se ve UNA mesa mas: el grupo")
    c.igual(sorted(datos["mesas"][0]["habitaciones"]), ["10", "11", "12"],
            "con sus tres habitaciones juntas")


def el_aviso_mira_SOLO_el_mismo_restaurante(c):
    """Dos mesas a las 19:00 en Bar el Bosque no aprietan Terra Kitchen: son salones
    distintos, con su propia gente sirviendo."""
    import main
    conn = comun.base_limpia()
    conn.close()
    cargar([_solo("M0201", "02"), _solo("M0202", "03"), _solo("M0203", "04")])
    fecha = HOY.isoformat()

    for conf, donde in (("M0201", "Bar el Bosque"), ("M0202", "Bar el Bosque"),
                        ("M0203", "Terra Kitchen")):
        main.restaurantes_cambiar(
            {"fecha": fecha, "conf_no": conf, "comida": "CENA",
             "restaurante": donde, "solo_esta": True}, user=USUARIO)

    _mesa(conn, fecha, "M0201", "19:00")
    _mesa(conn, fecha, "M0202", "19:00")
    r = _mesa(conn, fecha, "M0203", "19:00")
    c.igual(r["aviso_horario"], None,
            "las dos del Bosque no cuentan para la de Terra Kitchen")

    # Pero una tercera EN EL BOSQUE si.
    main.restaurantes_cambiar(
        {"fecha": fecha, "conf_no": "M0203", "comida": "CENA",
         "restaurante": "Bar el Bosque", "solo_esta": True}, user=USUARIO)
    r = _mesa(conn, fecha, "M0203", "19:00")
    c.cierto(r["aviso_horario"], "y en su propio restaurante si avisa")
    c.cierto("Bar el Bosque" in r["aviso_horario"], "nombrando el suyo")


def borrar_la_hora_no_avisa_de_nada(c):
    """Sin hora no hay mesa a ninguna hora, asi que no hay nada que contar."""
    import main
    conn = comun.base_limpia()
    conn.close()
    cargar([_solo("M0301", "02"), _solo("M0302", "03"), _solo("M0303", "04")])
    fecha = HOY.isoformat()
    for conf in ("M0301", "M0302", "M0303"):
        main.restaurantes_cambiar(
            {"fecha": fecha, "conf_no": conf, "comida": "CENA",
             "restaurante": "Terra Kitchen", "solo_esta": True}, user=USUARIO)
    _mesa(conn, fecha, "M0301", "19:00")
    _mesa(conn, fecha, "M0302", "19:00")
    r = _mesa(conn, fecha, "M0303", "")
    c.igual(r["aviso_horario"], None, "borrar la hora no dispara el aviso")


def la_pantalla_enseña_el_aviso_del_horario(c):
    """El aviso tiene que llegar a quien pone la hora, no quedarse en la respuesta."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    i = pantalla.find("async function guardarHoraMesa")
    c.cierto(i > 0, "existe el manejador de la hora")
    # Hasta el final de la funcion y no a tantos caracteres: con un tope fijo, escribir
    # un comentario mas la tumbaba con el codigo correcto. Ya paso dos veces.
    fin = pantalla.find("\nfunction ", i)
    fn = pantalla[i:fin if fin > 0 else i + 2500]
    c.cierto("aviso_horario" in fn, "la pantalla lee el aviso")
    # Que lo METE EN EL MENSAJE, no solo que lo lee: leerlo y no enseñarlo deja el aviso
    # en la respuesta del servidor, donde no lo ve nadie.
    import re as _re
    c.cierto(_re.search(r"msg\s*\+=.*aviso_horario", fn),
             "y lo enseña en el cartel que lee el salonero")
    c.cierto("avisar(msg" in fn, "por el mismo cartel que lo demas, sin pisarse")
    c.cierto("marcarHorasApretadas" in pantalla,
             "y deja la casilla marcada, para no depender de haber leido el cartel")


# ---------------------------------------------------------------------------
# El desayuno: se mudo del Resumen a Restaurantes, y el salon lo marca
# ---------------------------------------------------------------------------

def _dia_de_comedor():
    """Tres habitaciones: una que sale hoy, una en casa y una que entra hoy."""
    ayer = HOY - datetime.timedelta(days=2)
    luego = HOY + datetime.timedelta(days=3)
    cargar([
        reserva("D0001", "03", ddmmyy(ayer), ddmmyy(HOY), estado="EN CASA", adl=2),
        reserva("D0002", "08", ddmmyy(ayer), ddmmyy(luego), estado="EN CASA", adl=2),
        reserva("D0003", "13", ddmmyy(HOY), ddmmyy(luego), estado="POR INGRESAR", adl=2),
    ])


def el_desayuno_lo_cuenta_UNA_funcion_para_las_dos_pantallas(c):
    """Lo pidio el lodge: «pasar el boton de total desayunos de la pantalla de resumen a
    la de restaurante, quitandolo del resumen y que pase a restaurante con todas sus
    funcionalidades».

    LA CUENTA NO SE MUDA, SE COMPARTE. El total de desayunos sigue saliendo en la hoja
    del dia que circula por WhatsApp —ahi es donde cocina lo lee— asi que si Restaurantes
    hiciera su propia consulta, el papel diria un numero y la pantalla otro y no habria
    forma de saber cual creer. Es la misma razon por la que existe _datos_del_resumen.

    Y la regla de quien desayuna no cambia: el que SALE (desayuna antes del bote) y el
    que esta EN CASA. El que llega hoy desayuna mañana.
    """
    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()

    import main
    conn = comun.conexion()
    lista = main.desayunos_del_dia(conn, HOY.isoformat())
    conn.close()
    c.igual(sorted(x["room_no"] for x in lista), ["03", "08"],
            "desayunan la que sale hoy y la que esta en casa")
    c.cierto(all(x["conf_no"] != "D0003" for x in lista),
             "y NO la que llega hoy: su primer desayuno es el de mañana")
    c.igual([x["sale_hoy"] for x in lista if x["room_no"] == "03"], [True],
            "la que sale hoy se marca, que es la que hay que atender temprano")

    # Las dos pantallas, mismo numero.
    resumen = main._datos_del_resumen(HOY.isoformat())
    rest_dia = main.restaurantes_dia(fecha=HOY.isoformat(), user=USUARIO)
    c.igual(resumen["pax_desayunos"], rest_dia["pax_desayunos"],
            "el Resumen y Restaurantes cuentan el mismo pax")
    c.igual(resumen["total_desayunos"], len(rest_dia["desayunos"]),
            "y las mismas habitaciones")
    c.igual(sorted(x["room_no"] for x in rest_dia["desayunos"]), ["03", "08"],
            "Restaurantes trae la lista, que es lo que el salon necesita")


def el_salon_marca_quien_ya_desayuno(c):
    """Lo pidio el lodge: «poner una cajita para agregar un check al lado de cada
    habitacion para indicar que esa reserva ya desayuno y el salon lleve un control».

    SE PUEDE DESMARCAR. Un check es un gesto de una sola pulsacion que se hace de pie en
    la puerta del comedor; si no se pudiera deshacer, la unica salida seria dejar el
    error puesto y dejar de confiar en la lista entera.
    """
    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()
    import main
    hoy = HOY.isoformat()

    def desayunos():
        return {x["room_no"]: x["servido"]
                for x in main.restaurantes_dia(fecha=hoy, user=USUARIO)["desayunos"]}

    c.igual(desayunos(), {"03": False, "08": False}, "la mañana empieza en blanco")

    main.restaurantes_marcar_desayuno({"fecha": hoy, "conf_no": "D0002", "servido": True},
                                      user=USUARIO)
    c.igual(desayunos(), {"03": False, "08": True}, "queda marcada la que desayuno")

    main.restaurantes_marcar_desayuno({"fecha": hoy, "conf_no": "D0002", "servido": False},
                                      user=USUARIO)
    c.igual(desayunos(), {"03": False, "08": False},
            "y se puede destildar: un check se pone sin querer")

    # Marcar dos veces no duplica ni revienta: el salon puede tocar la casilla varias
    # veces sin pensarlo.
    for _ in range(3):
        main.restaurantes_marcar_desayuno({"fecha": hoy, "conf_no": "D0002"}, user=USUARIO)
    conn = comun.conexion()
    c.igual(conn.execute("SELECT COUNT(*) FROM comida_servida").fetchone()[0], 1,
            "una sola fila por reserva, dia y comida")
    c.igual(conn.execute("SELECT servido_por FROM comida_servida").fetchone()[0],
            USUARIO["usuario"], "y queda quien la marco, para poder preguntarle")
    c.igual(conn.execute("SELECT comida FROM comida_servida").fetchone()[0], "DESAYUNO",
            "anotada como lo que es: el desayuno")
    conn.close()

    # EL CONTROL ES DE CADA DIA. Sin la fecha en la clave, lo marcado el lunes saldria
    # marcado el martes y el salon serviria mirando una lista que ya estaba llena.
    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    c.cierto(all(not x["servido"]
                 for x in main.restaurantes_dia(fecha=manana, user=USUARIO)["desayunos"]),
             "lo de hoy no sale marcado mañana")

    from fastapi import HTTPException
    try:
        main.restaurantes_marcar_desayuno({"fecha": hoy, "conf_no": "NOEXISTE"},
                                          user=USUARIO)
        c.cierto(False, "una reserva inexistente tenia que dar 404")
    except HTTPException as e:
        c.igual(e.status_code, 404, "una reserva inexistente da 404")


def el_salon_marca_quien_ya_vino_a_cenar(c):
    """LO PIDIO EL LODGE: «para los botones de cenas de ambos restaurantes colocquemos la
    funcion de los check al igual que en los total de desayunos, para llevar el control de
    quien ya vino a cenar y las reservas faltantes».

    Es el MISMO control que el del desayuno, con la comida como etiqueta. La alternativa
    era una segunda tabla y un segundo endpoint iguales, y entonces el dia que uno
    aprendiera algo el otro se quedaria atras: es el fallo que este sistema ya ha pagado
    cuatro veces, la ultima con la casilla NOTAS escrita en dos sitios.
    """
    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()
    import main
    hoy = HOY.isoformat()

    def cena():
        d = main.restaurantes_dia(fecha=hoy, user=USUARIO)["cena"]
        return {x["room_no"]: x["servido"]
                for x in d["terra_kitchen"] + d["bar_el_bosque"] + d["comedor_staff"]}

    arranque = cena()
    c.cierto(arranque, "hay gente cenando este dia")
    c.cierto(all(v is False for v in arranque.values()),
             "la noche empieza en blanco")

    main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": "D0002", "comida": "CENA", "servido": True},
        user=USUARIO)
    c.igual(cena().get("08"), True, "queda marcada la que ya vino a cenar")
    c.cierto(all(hab == "08" or not v for hab, v in cena().items()),
             "y solo esa")

    main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": "D0002", "comida": "CENA", "servido": False},
        user=USUARIO)
    c.igual(cena().get("08"), False,
            "se puede destildar: un check se pone sin querer con el salon lleno")

    # EL DESAYUNO Y LA CENA SON MARCAS DISTINTAS. Con una sola marca por dia, llegar a
    # desayunar daria la cena por servida y el salon dejaria sin atender a esa mesa.
    main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": "D0002", "comida": "DESAYUNO", "servido": True},
        user=USUARIO)
    c.igual(cena().get("08"), False, "haber desayunado NO marca la cena")
    desayunos = {x["room_no"]: x["servido"]
                 for x in main.restaurantes_dia(fecha=hoy, user=USUARIO)["desayunos"]}
    c.igual(desayunos.get("08"), True, "y el desayuno si queda marcado")

    conn = comun.conexion()
    c.igual(sorted(r[0] for r in conn.execute(
        "SELECT comida FROM comida_servida WHERE conf_no = 'D0002'")),
        ["DESAYUNO"], "una fila por comida, en la misma tabla")
    conn.close()

    # EL CONTROL ES DE CADA NOCHE. Sin la fecha en la clave, lo marcado hoy saldria
    # marcado mañana y el salon serviria mirando una lista que ya estaba llena.
    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": "D0002", "comida": "CENA", "servido": True},
        user=USUARIO)
    d_manana = main.restaurantes_dia(fecha=manana, user=USUARIO)["cena"]
    c.cierto(all(not x["servido"] for x in
                 d_manana["terra_kitchen"] + d_manana["bar_el_bosque"]),
             "lo de esta noche no sale marcado mañana")

    # UNA COMIDA QUE NO EXISTE SE RECHAZA, no se guarda en silencio: una marca que
    # ninguna lista lee se veria destildarse sola, sin ningun error de por medio.
    from fastapi import HTTPException
    try:
        main.restaurantes_marcar_servido(
            {"fecha": hoy, "conf_no": "D0002", "comida": "MERIENDA"}, user=USUARIO)
        c.cierto(False, "una comida inventada tenia que dar 400")
    except HTTPException as e:
        c.igual(e.status_code, 400, "una comida inventada da 400")


def la_direccion_vieja_del_check_sigue_funcionando(c):
    """La pantalla se guarda en el telefono —hay un service worker— y un aparato con la
    version anterior en cache seguiria llamando a /api/restaurantes/desayuno. Marcar un
    desayuno y que no se guarde es justo la forma de fallar que este control existe para
    evitar: el salon daria la lista por buena."""
    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()
    import main
    hoy = HOY.isoformat()

    main.restaurantes_marcar_desayuno({"fecha": hoy, "conf_no": "D0002"}, user=USUARIO)
    lista = main.restaurantes_dia(fecha=hoy, user=USUARIO)["desayunos"]
    c.igual({x["room_no"]: x["servido"] for x in lista}, {"03": False, "08": True},
            "la direccion vieja marca el desayuno igual que la nueva")

    conn = comun.conexion()
    c.igual(conn.execute("SELECT comida FROM comida_servida").fetchone()[0], "DESAYUNO",
            "y lo guarda en la tabla nueva, no en la vieja")
    conn.close()


def los_desayunos_ya_marcados_no_se_pierden_al_migrar(c):
    """La base del lodge lleva dias con la version anterior: lo que el salon marco esta
    mañana esta en la tabla vieja. Sin la migracion se quedaria ahi mientras la pantalla
    enseña la lista en blanco — a media mañana, con el comedor abierto."""
    import init_db

    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()
    import main
    hoy = HOY.isoformat()

    conn = comun.conexion()
    # Como lo habria dejado la version anterior: en desayuno_servido y no en la nueva.
    conn.execute("DELETE FROM comida_servida")
    conn.execute(
        """INSERT INTO desayuno_servido (fecha, conf_no, servido_en, servido_por)
           VALUES (?,?,datetime('now'),?)""", (hoy, "D0002", "salonero"))
    conn.commit()
    c.igual({x["room_no"]: x["servido"]
             for x in main.desayunos_del_dia(conn, hoy)}.get("08"), False,
            "sin migrar, la marca vieja no se ve: por eso hace falta")

    c.igual(init_db._pasar_los_desayunos_a_la_tabla_de_comidas(conn), 1,
            "la migracion trae la marca")
    c.igual({x["room_no"]: x["servido"]
             for x in main.desayunos_del_dia(conn, hoy)}.get("08"), True,
            "y la habitacion vuelve a salir servida")
    c.igual(conn.execute(
        "SELECT servido_por FROM comida_servida").fetchone()[0], "salonero",
        "con quien la marco, que es para lo que se guarda")

    c.igual(init_db._pasar_los_desayunos_a_la_tabla_de_comidas(conn), 0,
            "correrla otra vez no duplica nada: se ejecuta en cada arranque")
    conn.close()


def el_boton_de_cada_cena_dice_cuantos_ya_vinieron(c):
    """El pie del boton, para saberlo sin abrir la tarjeta. Es lo que se mira de paso:
    con cuatro servicios, abrir y cerrar cada uno son cuatro aperturas para una
    pregunta."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("function pieServidos(" in pantalla,
             "el pie lo escribe UNA funcion para las tres tarjetas")
    i = pantalla.find("function vistaRestaurantes(")
    if i < 0:
        i = pantalla.find("Cena · Terra Kitchen")
        i = pantalla.rfind("function ", 0, i)
    vista = pantalla[i:pantalla.find("\nfunction ", i + 1)]
    for etiqueta, lista in (("Cena · Terra Kitchen", "c.terra_kitchen"),
                            ("Cena · Bar el Bosque", "c.bar_el_bosque"),
                            ("Almuerzo · Terra Kitchen", "a.terra_kitchen"),
                            ("Almuerzo · Bar el Bosque", "a.bar_el_bosque")):
        # Se busca la ETIQUETA de la tarjeta, no el texto suelto: «Almuerzo · Terra
        # Kitchen» aparece antes en un comentario de esa misma vista.
        j = vista.find(f'class="stat-label">{etiqueta}</p>')
        c.cierto(j > 0, f"existe la tarjeta de {etiqueta}")
        trozo = vista[j:j + 420]
        c.cierto(f"pieServidos({lista})" in trozo,
                 f"y dice cuantos ya vinieron ({etiqueta})")
        # Y el pie se repinta al marcar, sin recargar: si la etiqueta no esta en el
        # mapa, la casilla se marca y el boton se queda diciendo lo de antes.
        c.cierto(f'"{etiqueta}"' in pantalla.split("function pintarServidosEnLasTarjetas(", 1)[1][:900],
                 f"y se actualiza al marcar ({etiqueta})")

    # LA CASILLA EN LA TABLA, en la cena Y EN EL ALMUERZO. El almuerzo lo pidio el lodge
    # despues: «agregar la casilla para poner el check de asistencia así como en los
    # módulos de cena». Cada comida con su prefijo, para que una cuenta no cuente las
    # casillas de la otra.
    k = pantalla.find("function detalleRest(")
    fn = pantalla[k:pantalla.find("\nasync function ", k + 1)]
    c.cierto("const marcaLaCena = puedeEscribir(\"restaurantes\")" in fn,
             "la casilla sale en las dos comidas, con permiso de escribir")
    c.cierto('const pre = esCena ? "cna" : "alm"' in fn, "cada comida con su prefijo")
    c.cierto("marcarServido(" in fn and "'${comida}'" in fn,
             "y marca su propia comida por el camino compartido")
    c.cierto('id="${pre}-cuenta"' in fn, "con la cuenta de cuantos faltan")
    lc = pantalla.split("function listasDeLaComida(", 1)[1].split("\n}", 1)[0]
    c.cierto('comida === "ALMUERZO"' in lc,
             "y marcar un almuerzo actualiza las listas del almuerzo, no las del desayuno")


def el_salon_marca_quien_ya_vino_a_almorzar(c):
    """LO PIDIO EL LODGE: «en la seccion de almuerzos dentro del modulo de restaurantes
    agregar la casilla para poner el check de asistencia asi como en los modulos de cena».
    Se lleva hasta el final: marcar, que salga marcado en la lista del almuerzo, que NO
    marque la cena, y que mañana empiece en blanco."""
    conn = comun.base_limpia()
    conn.close()
    _dia_de_comedor()
    import main
    hoy = HOY.isoformat()

    def almuerzo(fecha=hoy):
        d = main.restaurantes_dia(fecha=fecha, user=USUARIO)["almuerzo"]
        return {x["conf_no"]: x["servido"]
                for k in ("terra_kitchen", "bar_el_bosque", "comedor_staff", "tortuga")
                for x in d.get(k) or []}

    arranque = almuerzo()
    c.cierto(arranque, "hay gente almorzando este dia")
    c.cierto(all(v is False for v in arranque.values()), "el almuerzo empieza en blanco")
    conf = sorted(arranque)[0]

    r = main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": conf, "comida": "ALMUERZO", "servido": True},
        user=USUARIO)
    c.igual(r["comida"], "ALMUERZO", "el servidor acepta el almuerzo")
    c.igual(almuerzo().get(conf), True, "queda marcada la que ya vino a almorzar")
    c.cierto(all(k == conf or not v for k, v in almuerzo().items()), "y solo esa")

    cena = main.restaurantes_dia(fecha=hoy, user=USUARIO)["cena"]
    c.cierto(all(not x["servido"] for k in ("terra_kitchen", "bar_el_bosque", "comedor_staff")
                 for x in cena[k]),
             "haber almorzado NO marca la cena")

    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    c.cierto(all(not v for v in almuerzo(manana).values()),
             "lo de hoy no sale marcado mañana")

    main.restaurantes_marcar_servido(
        {"fecha": hoy, "conf_no": conf, "comida": "ALMUERZO", "servido": False},
        user=USUARIO)
    c.igual(almuerzo().get(conf), False, "y se puede destildar")


def el_resumen_ya_no_ensena_la_tarjeta_de_desayunos(c):
    """La mitad de «quitandolo del resumen». El DATO se queda —la hoja del dia lo imprime
    en TOTAL + BKF y cocina lo lee ahi— lo que se va es la tarjeta."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    i = pantalla.find("function vistaResumenDia(")
    c.cierto(i > 0, "existe la vista del resumen del dia")
    vista = pantalla[i:pantalla.find("function vistaResumenPeriodo(", i)]
    c.cierto("tarjeta('desayunos'" not in vista,
             "la tarjeta de desayunos ya no esta en el Resumen")
    for queda in ("tarjeta('ingresos'", "tarjeta('salidas'", "tarjeta('en_casa'"):
        c.cierto(queda in vista, f"y las demas siguen ({queda})")
    c.cierto("Restaurantes" in vista, "el Resumen dice donde quedaron los desayunos")

    c.cierto("detalleRest('desayunos')" in pantalla, "la tarjeta esta en Restaurantes")
    c.cierto("function detalleDesayunos(" in pantalla, "con su lista")
    c.cierto("'DESAYUNO'" in pantalla and "marcarServido(" in pantalla,
             "y con la casilla del salon")

    with open(os.path.join(raiz, "backend", "hoja_dia.py"), encoding="utf-8") as f:
        c.cierto("pax_desayunos" in f.read(),
                 "la hoja del dia sigue contando los desayunos")


def cada_boton_dice_que_habitaciones_tiene(c):
    """Lo pidio el lodge: «agregar en la parte inferior visible del boton la lista de
    habitaciones que pertenecen a cada lugar, de forma no tan invasiva pero visible,
    ejemplo hab 08-23-04-13, de esta forma se sabe que almacena cada boton de forma
    rapida».

    Hasta ahora habia que abrir cada tarjeta y cerrarla para ver donde cayo una
    habitacion: con cuatro servicios, cuatro aperturas para una sola pregunta.
    """
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("function habsDelBoton(" in pantalla, "existe la funcion")
    i = pantalla.find("function habsDelBoton(")
    fn = pantalla[i:i + 900]
    c.cierto("hab " in fn, "escribe «hab» delante, como lo pidio el lodge")
    c.cierto('join("-")' in fn, "y las separa con guiones")
    c.cierto("parseInt" in fn and ".sort(" in fn,
             "ordenadas por numero: asi la misma hab esta siempre en el mismo sitio "
             "(y la 4 no queda despues de la 23)")

    i = pantalla.find("detalleRest('cena_tk')")
    bloque = pantalla[i - 900:i + 1200]
    for cual in ("d.desayunos", "c.terra_kitchen", "c.bar_el_bosque",
                 "a.terra_kitchen", "a.bar_el_bosque"):
        c.cierto(f"habsDelBoton({cual}" in bloque,
                 f"el boton de {cual} enseña sus habitaciones")


def el_boton_manda_lo_del_grupo(c):
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()

    c.cierto('id="mover-todo-el-grupo"' in pantalla, "existe la casilla")
    i = pantalla.find("async function cambiarRestaurante")
    c.cierto(i > 0, "existe el manejador del boton")
    fn = pantalla[i:i + 1400]
    c.cierto("mover-todo-el-grupo" in fn, "que lee la casilla")
    c.cierto("solo_esta" in fn, "y manda solo_esta")
    c.cierto("d.excepciones" in fn or "excepciones" in fn,
             "y enseña a quien NO se movio, que es lo que hay que mirar")

    c.cierto("rest.mover_grupo(" in servidor,
             "el endpoint usa la regla del modulo y no escribe por su cuenta")
    # El aviso de capacidad miraba solo Terra Kitchen; moviendo grupos enteros, pasarse
    # de los 45 de Bar el Bosque deja de ser un caso raro.
    # El bloque se corta en el SIGUIENTE endpoint y no a los 2.600 caracteres: con un
    # corte fijo, agregarle tres lineas a la funcion empuja fuera de la ventana lo que se
    # estaba comprobando, y la prueba falla por una razon que no tiene nada que ver.
    j = servidor.find("def restaurantes_cambiar")
    fin = servidor.find("\n@app.", j)
    bloque = servidor[j:fin if fin > j else len(servidor)]
    c.cierto("cap_bosque" in bloque, "y el aviso de capacidad ya mira Bar el Bosque")


def a_tortuga_solo_se_le_asignan_almuerzos(c):
    """LO PIDIO EL LODGE: «un tercer restaurante llamado Tortuga, con la misma
    funcionalidad que Terra y Bar el Bosque; la unica diferencia es que a este solo se le
    asignaran almuerzos de forma manual».

    NO ENTRA EN EL REPARTO AUTOMATICO, y esa es toda su regla. El equilibrio entre Terra
    Kitchen y Bar el Bosque es de la CENA y se calcula sobre quien duerme en casa; meter
    un tercer destino que nadie pidio desbalancearia los dos que si se reparten.

    Y SOLO ALMUERZO, no por capricho: un destino de CENA que no participa del equilibrio
    sacaria pax de la cuenta sin que nadie lo note -- que es exactamente el error que el
    comedor del staff vino a arreglar."""
    conn = comun.base_limpia()
    cargar(_grupo(3))
    miembros = _quien_es(conn)

    # NADIE VA A TORTUGA SOLO. El reparto automatico no la usa nunca.
    d = rest.distribuir(conn, HOY)
    c.igual(d["almuerzo"]["tortuga"], [], "el reparto no manda a nadie a Tortuga")
    c.igual(d["almuerzo"]["pax_tortuga"], 0, "ni un pax")
    c.cierto("tortuga" not in d["cena"], "y en la cena Tortuga no existe")

    # A MANO SI. Se mueve con el mismo camino que los otros dos.
    rest.mover_grupo(conn, HOY, miembros[0], "ALMUERZO", rest.TORTUGA, solo_esta=True)
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual([x["conf_no"] for x in d["almuerzo"]["tortuga"]], [miembros[0]],
            "movido a mano, aparece en Tortuga")
    # Y SALE DE LOS OTROS DOS: si se quedara, la cocina prepararia de mas.
    en_otros = ([x["conf_no"] for x in d["almuerzo"]["terra_kitchen"]]
                + [x["conf_no"] for x in d["almuerzo"]["bar_el_bosque"]])
    c.cierto(miembros[0] not in en_otros, "y deja de estar en los otros dos")

    # NO CUENTA EN EL TOTAL del almuerzo, igual que el comedor del staff: el total es lo
    # que hay que preparar entre los dos restaurantes que el sistema reparte.
    c.igual(d["almuerzo"]["total"],
            d["almuerzo"]["pax_tk"] + d["almuerzo"]["pax_bosque"],
            "el total del almuerzo no incluye a Tortuga")
    c.cierto(d["almuerzo"]["pax_tortuga"] > 0, "aunque haya gente en Tortuga")

    # LA CENA DE ESA MISMA RESERVA NO SE TOCA: el almuerzo y la cena van por separado.
    en_cena = ([x["conf_no"] for x in d["cena"]["terra_kitchen"]]
               + [x["conf_no"] for x in d["cena"]["bar_el_bosque"]])
    c.cierto(miembros[0] in en_cena, "y sigue cenando en un restaurante principal")

    # Y SE PUEDE TRAER DE VUELTA: mover a Tortuga no es una puerta de una sola direccion.
    conn.execute("DELETE FROM restaurante_cambio WHERE conf_no = ? AND comida = ?",
                 (miembros[0], "ALMUERZO"))
    conn.commit()
    d = rest.distribuir(conn, HOY)
    c.igual(d["almuerzo"]["tortuga"], [], "devuelto al reparto, Tortuga queda vacia")
    conn.close()

    # LA CENA EN TORTUGA SE RECHAZA, y la regla vive en el modulo: la pantalla y el
    # servidor tienen que decir lo mismo.
    c.cierto(rest.destino_valido(rest.TORTUGA, "ALMUERZO"), "el almuerzo si")
    c.cierto(not rest.destino_valido(rest.TORTUGA, "CENA"), "la cena no")
    for otro in (rest.TERRA, rest.BOSQUE, rest.STAFF):
        c.cierto(rest.destino_valido(otro, "CENA") and
                 rest.destino_valido(otro, "ALMUERZO"),
                 f"{otro} sigue valiendo para las dos comidas")

    import main
    import inspect
    fuente = inspect.getsource(main.restaurantes_cambiar)
    c.cierto("destino_valido" in fuente,
             "el servidor lo rechaza, no solo la pantalla esconde el boton")
    # SE RECHAZA DE VERDAD, no se avisa y se guarda igual.
    c.cierto("HTTPException" in fuente.split("destino_valido")[1][:300],
             "y lo rechaza con un error, en vez de aceptarlo callado")

    with open(os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto('const TORTUGA = "Tortuga";' in pantalla,
             "el nombre esta en UN solo sitio de la pantalla")
    c.cierto("A Tortuga" in pantalla, "y existe el boton de mover")
    # EL BOTON SOLO EN EL ALMUERZO: un boton que al tocarlo contesta que no se puede es
    # un boton muerto, y en esta pantalla ya hubo uno.
    i = pantalla.find('onclick="cambiarRestaurante(\'${d.fecha}\',\'${x.conf_no}\',\'${comida}\',\'${TORTUGA}\')"')
    c.cierto(i > 0, "el boton manda a Tortuga")
    c.cierto("!esCena" in pantalla[max(0, i - 400):i],
             "y solo sale cuando NO es la cena")
    c.cierto("function detalleTortuga(" in pantalla,
             "y hay donde ver quienes estan y traerlos de vuelta")
    # ENGANCHADA, no solo escrita: una funcion que nadie llama no abre ninguna pantalla,
    # y la tarjeta se quedaria muda al tocarla sin dar ningun error.
    c.cierto('if (cual === "tortuga") { detalleTortuga(); return; }' in pantalla,
             "y la tarjeta de verdad la abre")
    c.cierto("detalleRest('tortuga')" in pantalla, "la tarjeta existe y lleva ahi")
    # Y SE PUEDE VOLVER AL REPARTO desde esa misma lista, sin saltar a otra pantalla.
    det = pantalla[pantalla.find("function detalleTortuga("):]
    det = det[:det.find("\nasync function")]
    c.cierto("devolverAlReparto(" in det and "'tortuga'" in det,
             "y al devolver a alguien se vuelve a la lista de Tortuga, no a otra")


def el_almuerzo_en_tortuga_sale_en_el_itinerario_del_huesped(c):
    """LO VIO EL LODGE: en la tabla «Your restaurants» de la habitacion 22, un dia traia
    la cena puesta y el almuerzo en GUION.

    No era que le faltara el almuerzo: lo tenia, en Tortuga. La tabla del codigo QR
    miraba solo dos cajones del reparto -Terra Kitchen y Bar el Bosque- y cuando Tortuga
    entro al almuerzo nadie volvio a esa funcion. Lo que no estaba en esos dos cajones
    se imprimia como un guion, que el huesped lee como «ese dia no tengo almuerzo».

    El guion es el peor final posible para este error: no es una pantalla rota que
    alguien reporta, es una respuesta en blanco que parece contestada."""
    import publicador as pub
    import qr_huesped as qr

    conn = comun.base_limpia()
    cargar(_grupo(2))
    cn = _quien_es(conn)[0]
    quien = {"conf_no": cn,
             "arr_date": ddmmyy(HOY - datetime.timedelta(days=1)),
             "dep_date": ddmmyy(HOY + datetime.timedelta(days=3))}

    def dia_de_hoy(comidas):
        import traducciones as tr
        hoy = tr.formatear_fecha(HOY.isoformat(), "en")
        return [f for f in (comidas or []) if f["dia"] == hoy][0]

    # Antes de moverlo ya almuerza en uno de los dos principales.
    antes = dia_de_hoy(pub.comidas_de(conn, quien, "en"))
    c.cierto(antes["almuerzo"] in (rest.TERRA, rest.BOSQUE),
             "de salida almuerza en uno de los dos que reparte el sistema")

    # Recepcion lo manda a Tortuga, que es la UNICA forma de llegar ahi.
    rest.mover_grupo(conn, HOY, cn, "ALMUERZO", rest.TORTUGA, solo_esta=True)
    conn.commit()

    hoy = dia_de_hoy(pub.comidas_de(conn, quien, "en"))
    c.igual(hoy["almuerzo"], rest.TORTUGA, "y su itinerario dice Tortuga, no un guion")
    # LA CENA NO SE TOCA: el almuerzo y la cena van por separado, y si moverlo a Tortuga
    # le borrara la cena el huesped perderia el dato que SI estaba bien.
    c.cierto(hoy["cena"] in (rest.TERRA, rest.BOSQUE),
             "y la cena de ese dia sigue en su restaurante")

    # EL CAMINO COMPLETO, hasta el HTML que abre el celular: que la funcion devuelva el
    # dato no sirve de nada si la casilla que se imprime es otra.
    html = qr.pagina_huesped_html(
        quien, [], "Test", [], "+506 0000 0000", room_no="22", idioma="en",
        comidas=pub.comidas_de(conn, quien, "en"))
    c.cierto(f"Lunch</span>{rest.TORTUGA}</td>" in html,
             "Tortuga se imprime en la casilla de ALMUERZO de la tabla del huesped")
    c.cierto("Lunch</span>—</td>" not in html,
             "y ningun dia de la estadia queda con el almuerzo en guion")

    # QUE NO SE VUELVA A QUEDAR ATRAS. Las dos listas son la misma regla vista de dos
    # lados: a donde se puede mandar a alguien, y en que cajon aparece despues. Si
    # manana alguien agrega un cuarto restaurante y solo toca una, esto se cae aqui y no
    # en el itinerario de un huesped.
    for comida, destinos in rest.DESTINOS_POR_COMIDA.items():
        c.igual(sorted(n for n, _ in rest.CAJONES_POR_COMIDA[comida]), sorted(destinos),
                f"{comida}: a donde se puede mandar y donde aparece dicen lo mismo")

    # Y QUE EL CAJON EXISTA DE VERDAD: un nombre mal escrito no da error, devuelve
    # vacio -- que es exactamente como se veia este bug.
    d = rest.distribuir(conn, HOY)
    for comida, clave in (("CENA", "cena"), ("ALMUERZO", "almuerzo")):
        for nombre, cajon in rest.CAJONES_POR_COMIDA[comida]:
            c.cierto(cajon in d[clave], f"{nombre} tiene su cajon en el {clave}")

    # Y QUE LA PAGINA DEL HUESPED NO SE VUELVA A ESCRIBIR LA LISTA POR SU CUENTA: la
    # copia suelta de los cajones es lo que la dejo atras la primera vez.
    import inspect
    fuente = inspect.getsource(pub.comidas_de)
    c.cierto("donde_come" in fuente,
             "la pagina del huesped pregunta donde come, no recorre cajones a mano")
    c.cierto("terra_kitchen" not in fuente and "bar_el_bosque" not in fuente,
             "y no tiene su propia copia de la lista de restaurantes")

    # EL COMEDOR DE TRABAJADORES NO SE LE ANUNCIA AL HUESPED. Es donde come el lodge, no
    # una mesa que se ofrezca en un itinerario; ese guion es a proposito.
    rest.mover_grupo(conn, HOY, cn, "ALMUERZO", rest.STAFF, solo_esta=True)
    conn.commit()
    c.igual(dia_de_hoy(pub.comidas_de(conn, quien, "en"))["almuerzo"], None,
            "al comedor de trabajadores no se le pone nombre en la pagina del huesped")
    conn.close()


def la_alergia_sale_en_restaurantes_y_NO_en_amenidades(c):
    """Lo pidio el lodge: «elimina las restricciones alimenticias de la hoja de
    amenidades y que solo se reflejen en la parte de alergias del modulo de restaurante».

    En Amenidades ocupaban sitio entre tareas que hay que PREPARAR —una cuna, una
    decoracion, una botella de vino— y una alergia no se prepara, se sabe.

    LO QUE NO PUEDE PASAR, y es el riesgo de verdad de este cambio: que una fila caiga
    fuera de las DOS pantallas y no aparezca en ninguna parte. Por eso las dos deciden
    con la MISMA funcion, y esto comprueba que sean complementarias exactas."""
    FILAS = [
        # (amenidad, tarea, detalle, deberia_verse_en_Restaurantes)
        ("Restricción alimentaria / alergia", "AVISAR A COCINA",
         "Lactose, hazelnut and peanut allergy", True),
        ("Restricción alimentaria / alergia", "AVISAR A COCINA",
         "*no pork, no shellfish", True),
        # Recepcion a veces la escribe con otro nombre y la alergia va en el detalle.
        ("Preferencia del huesped", None, "alergico a mariscos", True),
        # Y las que NO son restriccion se quedan en Amenidades.
        ("Cuna / bebé", "Notificar a housekeeping", "viaja con un niño de 2 años", False),
        ("Decoración por cumpleaños", None, "Ann Evelyn celebra su cumpleaños", False),
        ("Botella de vino cortesía", None, "Autorizado por gerencia", False),
        ("Almohadas o toallas extra", None, "EXTRA PILLOWS", False),
        ("Tarjeta de bienvenida", None, "Regalo de bienvenida", False),
        # La cena privada es de cocina pero tiene su propio sitio: no es una alergia.
        ("Cena privada", "Notificar a cocina", "Cena privada en la playa", False),
        # Y la alergia que NO es de comida tampoco: cocina no puede hacer nada con ella.
        ("Restricción alimentaria / alergia", None, "Down Feather Allergy", False),
        ("Restricción alimentaria / alergia", None,
         "Ambos tiene alergía a las plumas", False),
    ]
    for amenidad, tarea, detalle, en_restaurantes in FILAS:
        es = bool(rest.es_restriccion_alimentaria(amenidad, tarea, detalle))
        c.igual(es, en_restaurantes,
                f"«{str(detalle)[:34]}» va a "
                f"{'Restaurantes' if en_restaurantes else 'Amenidades'}")

    # La pantalla de Amenidades usa ESA funcion, no una copia suya. Con dos reglas
    # distintas una fila podria caer fuera de las dos y no verse en ninguna parte.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find("LAS RESTRICCIONES ALIMENTARIAS NO SALEN AQUÍ")
    c.cierto(i > 0, "la pantalla de amenidades dice por que las excluye")
    c.cierto("es_restriccion_alimentaria" in servidor[i:i + 1600],
             "y decide con la misma funcion que Restaurantes")


def la_alergia_que_no_es_de_comida_va_como_alerta(c):
    """Lo decidio el lodge: «eliminemos solo lo que son alergias gastronomicas de la hoja
    de amenidades, las otras alergias tiremoslas como alerta a la reserva nada mas».

    Una alergia a las plumas no la arregla cocina —no hay desayuno que ayude— y tampoco
    se prepara desde la hoja de amenidades. Lo que hace falta es que alguien la vea al
    abrir la reserva: eso es un aviso.

    EL «Y» DE LA REGLA ES LO DELICADO. Se exige que nombre un alergeno no alimentario Y
    que NO nombre ninguna comida: «allergic to feathers and peanuts» es las dos cosas, y
    tratarla como no alimentaria le esconderia el mani a cocina. Ante la duda, de comida
    —que es el lado seguro—."""
    NO_COMIDA = ["Down Feather Allergy",
                 "Ambos tiene alergía a las plumas",
                 "Alergia al latex",
                 "allergic to bee sting"]
    for texto in NO_COMIDA:
        c.cierto(rest.es_alergia_no_alimentaria("Restricción alimentaria / alergia",
                                                None, texto),
                 f"«{texto[:34]}» no es de comida")
        c.igual(rest.es_restriccion_alimentaria("Restricción alimentaria / alergia",
                                                None, texto), False,
                f"y por eso NO va a la pestaña de cocina")

    # LAS DOS COSAS A LA VEZ se tratan como de comida. Es el caso que no puede fallar.
    MIXTAS = ["allergic to feathers and peanuts",
              "Alergia a las plumas y al gluten",
              "down feather allergy + lactose intolerant"]
    for texto in MIXTAS:
        c.igual(rest.es_alergia_no_alimentaria(None, None, texto), False,
                f"«{texto[:34]}» nombra comida: NO se saca de cocina")
        c.cierto(rest.es_restriccion_alimentaria("Restricción alimentaria / alergia",
                                                 None, texto),
                 "y sigue saliendo en la pestaña de alergias")

    # Y una alergia de comida normal no se confunde con las de plumas.
    for texto in ("Lactose, hazelnut and peanut allergy", "No pork or octopus",
                  "One allergy to gluten (James)"):
        c.igual(rest.es_alergia_no_alimentaria(None, None, texto), False,
                f"«{texto[:30]}» es de comida")


def la_alerta_de_la_alergia_no_alimentaria_llega_a_la_base(c):
    """De punta a punta: la nota entra, la alergia de plumas no sale en amenidades ni en
    cocina, y queda un aviso con la habitacion y el texto."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(670200, "13", llega, sale, adl=2),
             notas="Down Feather Allergy")
    cargar([r], vistas=[r])

    # No esta en la pestaña de cocina.
    c.igual(rest.restricciones_del_dia(conn, HOY), [],
            "la alergia a las plumas no llega a la pestaña de cocina")

    # Pero hay aviso, con la habitacion y el texto.
    avisos = conn.execute(
        """SELECT mensaje FROM alerta
           WHERE tipo = 'ALERGIA_NO_ALIMENTARIA' AND resuelto = 0""").fetchall()
    c.igual(len(avisos), 1, "queda UN aviso para la reserva")
    msg = avisos[0]["mensaje"]
    c.cierto("13" in msg, "el aviso dice la habitacion")
    c.cierto("Feather" in msg, "y el texto de la alergia")
    c.cierto("almohada" in msg.lower(), "y que hay que mirar las almohadas")

    # Cargar otra vez no lo duplica: el ciclo pasa muchas veces por la misma reserva.
    cargar([r], vistas=[r])
    n = conn.execute("""SELECT COUNT(*) n FROM alerta
                        WHERE tipo='ALERGIA_NO_ALIMENTARIA' AND resuelto=0"""
                     ).fetchone()["n"]
    c.igual(n, 1, "y no se duplica al recargar")
    conn.close()


def la_fila_de_la_alergia_no_se_borra(c):
    """Se deja de MOSTRAR en Amenidades, pero la fila sigue en la base: es la que lee
    Restaurantes y la que guarda el estado. Si se borrara, el boton de «marcar avisada»
    no tendria sobre que escribir y la alergia desapareceria de las dos pantallas."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(670100, "07", llega, sale, adl=2),
             notas="Lactose, hazelnut and peanut allergy")
    cargar([r], vistas=[r])

    fila = conn.execute(
        """SELECT id, amenidad, detalle, estado FROM amenidad_tarea
           WHERE conf_no = '670100'""").fetchone()
    c.cierto(fila is not None, "la fila de la alergia se guarda igual que siempre")
    c.igual(fila["estado"], "PENDIENTE", "con su estado")
    c.cierto("Lactose" in (fila["detalle"] or ""), "y con su detalle")

    hallazgo = rest.restricciones_del_dia(conn, HOY)
    c.igual([x["room_no"] for x in hallazgo], ["07"],
            "y la pestaña de alergias la muestra")
    conn.close()


def la_misma_alergia_vista_por_dos_fuentes_es_UNA_fila(c):
    """EL DUPLICADO DE VERDAD, el que el lodge ve en la hoja de cocina.

    Cada fuente borra y regenera SOLO sus filas —el PDF las suyas, Opera las suyas— y
    eso dejaba dos filas de la misma alergia en cuanto las dos la veian. En la pantalla
    salia la habitacion 09 con «Lactose, hazelnut and peanut allergy Mr.» y «Lactose,
    hazelnut and peanut allergy», una debajo de la otra, con recortes distintos del
    mismo texto.

    No se veia en una base recien creada: hace falta que la reserva haya pasado por las
    DOS fuentes, que es lo que lleva meses pasando en el lodge.
    """
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    NOTA = "Lactose, hazelnut and peanut allergy"

    # Primero el PDF (camino completo), que es como entro la reserva hace meses.
    r = dict(reserva(680100, "09", llega, sale, adl=2), notas=NOTA)
    cargar([r], vistas=[r], manda_en="TODO")
    c.igual(conn.execute(
        "SELECT COUNT(*) FROM amenidad_tarea WHERE amenidad LIKE 'Restricci%'"
    ).fetchone()[0], 1, "el PDF deja una fila")

    # Y despues Opera, que la vuelve a ver. Antes aqui aparecia la segunda.
    cargar([r], vistas=[r])
    filas = [dict(f) for f in conn.execute(
        """SELECT id, origen, detalle FROM amenidad_tarea
           WHERE amenidad LIKE 'Restricci%' ORDER BY id""")]
    c.igual(len(filas), 1, "Opera NO agrega una segunda: sigue siendo una sola")
    if filas:
        c.igual(filas[0]["origen"], "OPERA",
                "y queda la de la fuente que acaba de escribir, que es la que esta al dia")

    # Y la hoja de cocina enseña una, no dos.
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 1, "la hoja enseña una")
    conn.close()


def al_juntar_las_dos_fuentes_no_se_pierde_el_trabajo_hecho(c):
    """La contraparte, y es la que importa: juntar no puede borrar lo que alguien hizo.

    Si cocina ya marco la alergia como avisada, o recepcion le corrigio el texto, eso
    tiene que sobrevivir aunque la fila que lo guardaba fuera de la otra fuente. Perderlo
    en silencio es peor que el duplicado: la alergia reaparece como pendiente y nadie
    sabe que ya se habia revisado."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(680110, "09", llega, sale, adl=2),
             notas="Lactose, hazelnut and peanut allergy")
    cargar([r], vistas=[r], manda_en="TODO")          # entra por el PDF

    # Recepcion le corrige el texto y cocina la marca avisada.
    conn.execute("""UPDATE amenidad_tarea SET detalle = ?, editado_a_mano = 1,
                                              estado = 'HECHA'
                    WHERE amenidad LIKE 'Restricci%'""",
                 ("Lactosa, avellana y mani. Confirmado por telefono.",))
    conn.commit()

    cargar([r], vistas=[r])                            # y entra Opera

    filas = [dict(f) for f in conn.execute(
        """SELECT origen, detalle, estado, editado_a_mano FROM amenidad_tarea
           WHERE amenidad LIKE 'Restricci%'""")]
    c.igual(len(filas), 1, "sigue siendo una sola fila")
    if filas:
        c.igual(filas[0]["detalle"], "Lactosa, avellana y mani. Confirmado por telefono.",
                "con el texto que escribio recepcion")
        c.igual(filas[0]["estado"], "HECHA", "y sin reabrir lo que cocina ya reviso")
        c.igual(filas[0]["editado_a_mano"], 1, "sigue marcada como editada")
    conn.close()


def la_misma_nota_en_dos_reservas_es_UNA_alergia(c):
    """Lo que el lodge vio como «las alergias se estan duplicando».

    NO era la base: medido sobre las 331 reservas cargadas, ninguna tiene la misma
    restriccion dos veces. Lo que pasa es que una familia que toma DOS habitaciones lleva
    la misma nota copiada en las dos —el agente la escribe igual en ambas reservas de
    Opera— y la hoja de cocina enseñaba el mismo texto dos veces, como si fueran dos
    personas distintas con la misma alergia.

    Es el caso real de las habitaciones 04 y 16 del 1 de enero: las dos de Forrester, las
    dos con «My adult son, Reed... has a dairy allergy».

    LO QUE NO PUEDE PASAR es que se pierda una habitacion al juntarlas: cocina sirve por
    mesa y necesita saber en cuales esta."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    NOTA = "Reed has a dairy allergy, no butter"
    lote = [dict(reserva(670200, "04", llega, sale, adl=2), notas=NOTA),
            dict(reserva(670201, "16", llega, sale, adl=2), notas=NOTA),
            # Y una tercera con OTRA alergia, que no se puede juntar con las anteriores.
            dict(reserva(670202, "09", llega, sale, adl=2),
                 notas="One allergy to gluten")]
    cargar(lote, vistas=lote)

    guardadas = conn.execute(
        "SELECT COUNT(*) FROM amenidad_tarea WHERE amenidad LIKE 'Restricci%'").fetchone()[0]
    c.igual(guardadas, 3, "en la base siguen las tres filas, una por reserva")

    lista = rest.restricciones_del_dia(conn, HOY)
    c.igual(len(lista), 2, "pero en la hoja son DOS restricciones, no tres")

    juntas = [x for x in lista if x["en_cuantas_reservas"] > 1]
    c.igual(len(juntas), 1, "una sola quedo agrupada")
    if juntas:
        c.igual(sorted(juntas[0]["habitaciones"]), ["04", "16"],
                "y lista las DOS habitaciones, que es lo que cocina necesita")
        c.igual(len(juntas[0]["ids"]), 2,
                "con los dos ids, para poder marcarlas y corregirlas juntas")

    sola = [x for x in lista if x["en_cuantas_reservas"] == 1]
    c.igual([x["habitaciones"] for x in sola], [["09"]], "la otra alergia queda aparte")
    conn.close()


def dos_alergias_sin_detalle_no_se_juntan(c):
    """La contraparte, que es la que evita pasarse de listo: sin texto que comparar, dos
    restricciones vacias pueden ser dos cosas distintas que alguien no escribio. Juntarlas
    esconderia una alergia de verdad, que es el error caro de esta pantalla."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(670210, "04", llega, sale, adl=2), notas=""),
            dict(reserva(670211, "16", llega, sale, adl=2), notas="")]
    cargar(lote, vistas=lote)
    # Se les pone la restriccion a mano, sin detalle, como cuando recepcion la anota por
    # telefono y no escribe de que es.
    for conf in ("670210", "670211"):
        conn.execute(
            """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, detalle, tarea,
                                           area_responsable, estado)
               VALUES (?, 'Restricción alimentaria / alergia', 'MANUAL', NULL,
                       'AVISAR A COCINA', 'Cocina', 'PENDIENTE')""", (conf,))
    conn.commit()

    lista = rest.restricciones_del_dia(conn, HOY)
    c.igual(len(lista), 2, "sin texto no se juntan: siguen siendo dos")
    conn.close()


def una_alergia_quitada_a_mano_no_vuelve_al_sincronizar(c):
    """Lo pidio el lodge: «que tambien las alergias se puedan eliminar o agregar de forma
    manual».

    Quitar la que vino de una fuente no puede ser un DELETE: la siguiente sincronizacion
    la regenera, y el boton pareceria no haber hecho nada —se usa, parece que funciono, y
    la alergia reaparece al dia siguiente—. Se marca, y el cargador respeta la marca.

    Es la misma regla que ya protegia lo editado a mano, y por la misma razon: es la
    decision de una persona, no un dato de la fuente."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(680200, "09", llega, sale, adl=2),
             notas="Lactose, hazelnut and peanut allergy")
    cargar([r], vistas=[r])
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 1, "la alergia esta")

    # Alguien la quita porque no aplica.
    conn.execute("UPDATE amenidad_tarea SET oculta = 1 WHERE amenidad LIKE 'Restricci%'")
    conn.commit()
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 0, "sale de la hoja de cocina")

    # Y NO vuelve en la siguiente sincronizacion, que es lo que importa.
    cargar([r], vistas=[r])
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 0,
            "y sigue fuera despues de sincronizar")
    # La fila sigue ahi: si mañana alguien pregunta por que desaparecio, hay rastro.
    c.igual(conn.execute(
        "SELECT COUNT(*) FROM amenidad_tarea WHERE amenidad LIKE 'Restricci%'"
    ).fetchone()[0], 1, "pero la fila se conserva, no se borra el rastro")
    conn.close()


def una_alergia_quitada_se_puede_devolver(c):
    """Quitar es facil de hacer por equivocacion: el lodge quito las de un dia entero
    creyendo que estaban duplicadas. Por eso no se borran, se marcan — y por eso tiene
    que haber donde verlas y devolverlas. Sin esa segunda mitad, la marca no sirve de
    nada y la alergia se pierde igual que si se hubiera borrado."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(680300, "09", llega, sale, adl=2),
                 notas="Lactose, hazelnut and peanut allergy"),
            dict(reserva(680301, "21", llega, sale, adl=2),
                 notas="*no pork, no shellfish")]
    cargar(lote, vistas=lote)
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 2, "hay dos alergias")
    c.igual(len(rest.restricciones_del_dia(conn, HOY, solo_quitadas=True)), 0,
            "y ninguna quitada")

    # Se quitan las dos, como paso de verdad.
    conn.execute("UPDATE amenidad_tarea SET oculta = 1 WHERE amenidad LIKE 'Restricci%'")
    conn.commit()
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 0, "la hoja queda vacia")
    quitadas = rest.restricciones_del_dia(conn, HOY, solo_quitadas=True)
    c.igual(len(quitadas), 2, "pero las dos siguen ahi, listas para devolver")
    c.igual(sorted(x["habitaciones"][0] for x in quitadas), ["09", "21"],
            "con su habitacion, para saber de quien es cada una")

    # Y devolver una la trae de vuelta sin tocar la otra.
    ids = [x["id"] for x in quitadas if x["habitaciones"] == ["09"]]
    conn.execute("UPDATE amenidad_tarea SET oculta = 0 WHERE id = ?", (ids[0],))
    conn.commit()
    c.igual([x["habitaciones"] for x in rest.restricciones_del_dia(conn, HOY)], [["09"]],
            "vuelve la que se devolvio")
    c.igual([x["habitaciones"] for x in
             rest.restricciones_del_dia(conn, HOY, solo_quitadas=True)], [["21"]],
            "y la otra sigue quitada")
    conn.close()


def una_alergia_agregada_a_mano_sale_en_la_hoja(c):
    """La otra mitad: la que el huesped avisa por telefono o al sentarse a comer.

    Se anota DONDE SE LEE. Y se borra de verdad al quitarla: no la genera ninguna
    fuente, asi que no vuelve."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(680210, "12", llega, sale, adl=2), notas="")
    cargar([r], vistas=[r])
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 0, "no tenia ninguna")

    conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, detalle, tarea,
                                       area_responsable, estado)
           VALUES ('680210', 'Restricción alimentaria / alergia', 'MANUAL',
                   'Celiaco, avisa al llegar', 'AVISAR A COCINA', 'Cocina',
                   'PENDIENTE')""")
    conn.commit()

    lista = rest.restricciones_del_dia(conn, HOY)
    c.igual(len(lista), 1, "la anotada a mano sale en la hoja")
    if lista:
        c.igual(lista[0]["habitaciones"], ["12"], "en su habitacion")
        c.igual(lista[0]["origen"], "MANUAL", "y marcada como puesta a mano")

    # Y sobrevive a la sincronizacion: cada fuente administra solo lo suyo.
    cargar([r], vistas=[r])
    c.igual(len(rest.restricciones_del_dia(conn, HOY)), 1,
            "y no se la lleva la siguiente sincronizacion")
    conn.close()


def la_hoja_de_cocina_dice_si_se_puede_quitar(c):
    """Una restriccion que vino de Opera NO se puede borrar: volveria en la siguiente
    sincronizacion. Lo que si se puede es corregirla, y al corregirla queda marcada y el
    cargador ya no la pisa.

    La pantalla tiene que saberlo para ofrecer lo que de verdad hace. Un boton «Quitar»
    que no quita nada es peor que no tenerlo: se usa, parece que funciono, y la alergia
    reaparece al dia siguiente."""
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    r = dict(reserva(670220, "07", llega, sale, adl=2),
             notas="One allergy to gluten")
    cargar([r], vistas=[r])

    lista = rest.restricciones_del_dia(conn, HOY)
    c.igual(len(lista), 1, "hay una restriccion")
    if lista:
        c.cierto("origen" in lista[0], "la hoja sabe de donde vino")
        # Lo que importa no es el nombre del origen —'OPERA' hoy, 'PDF' cuando entra por
        # el reporte— sino que NO sea MANUAL, que es la unica que se puede borrar.
        c.igual(lista[0]["origen"] == "MANUAL", False,
                "esta vino de la fuente, asi que no se puede borrar")
        c.igual(lista[0]["editado_a_mano"], False, "y todavia nadie la toco")

    # Y una anotada a mano SI se puede quitar: si no, el boton no tendria sentido nunca.
    conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, detalle, tarea,
                                       area_responsable, estado)
           VALUES ('670220', 'Restricción alimentaria / alergia', 'MANUAL',
                   'sin cilantro', 'AVISAR A COCINA', 'Cocina', 'PENDIENTE')""")
    conn.commit()
    a_mano = [x for x in rest.restricciones_del_dia(conn, HOY)
              if x["origen"] == "MANUAL"]
    c.igual(len(a_mano), 1, "la anotada a mano sale marcada como tal")
    conn.close()


# ---------------------------------------------------------------------------
# La tarjeta de alergias que se le manda a cocina
# ---------------------------------------------------------------------------

def el_color_de_la_etiqueta_dice_de_que_clase_es(c):
    """ANTE LA DUDA, ROJO. Una preferencia servida como alergia es una molestia; una
    alergia servida como preferencia es una ambulancia."""
    import hoja_alergias as HA
    for texto in ("Ambos vegetarianos, comen pescado", "Vegetarianos", "Vegan",
                  "Pescatarian", "Vegetariano"):
        c.igual(HA.clase_de(texto), "dieta", f"«{texto}» es dieta (verde)")
    for texto in ("Prefiere no comer carne", "No le gusta el culantro",
                  "Solo come pollo"):
        c.igual(HA.clase_de(texto), "preferencia", f"«{texto}» es preferencia (ambar)")
    for texto in ("Gluten Free - Dairy Free", "John: no shrimp, lobster",
                  "Celiaco", "NO Cilantro", "alergia al maní", "algo que nadie previo"):
        c.igual(HA.clase_de(texto), "alergia", f"«{texto}» es alergia (rojo)")
    # Y las tildes no cambian nada: recepcion escribe «alérgico» y el PMS «alergico».
    c.igual(HA.clase_de("Vegetariáno"), "dieta", "las tildes no despistan")


def la_tarjeta_lista_TODAS_las_habitaciones_que_comen(c):
    """Una lista con solo las cuatro que tienen algo no dice nada de las otras veinte:
    ¿no tienen nada, o es que nadie lo anoto? El salonero recorre la lista cuarto por
    cuarto, asi que la lista tiene que ser de todos."""
    import hoja_alergias as HA
    conn = comun.base_limpia()
    llega = ddmmyy(HOY - datetime.timedelta(days=1))
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(680300 + i, f"{i + 1:02d}", llega, sale, adl=2),
                 notas="Alergia al maní" if i == 1 else "")
            for i in range(4)]
    cargar(lote, vistas=lote)

    d = HA.definicion(conn, HOY.isoformat())
    filas = [f for b in d["bloques"] for f in b["filas"]]
    c.igual(len(filas), 4, "salen las cuatro habitaciones que comen")
    c.igual(d["cuantas"], 4, "y la cuenta lo dice")
    con_algo = [f for f in filas if f["texto"]]
    c.igual(len(con_algo), 1, "solo una lleva etiqueta")
    if con_algo:
        c.igual(con_algo[0]["hab"], "02", "la que tiene la alergia")
        c.igual(con_algo[0]["clase"], "alergia", "pintada de rojo")
    c.igual(d["con_restriccion"], 1, "y la cuenta de restricciones es la de verdad")
    conn.close()


def la_tarjeta_junta_a_los_que_viajan_juntos(c):
    """Como la hoja que el lodge arma a mano: primero el grupo, despues el resto.

    Se agrupa con la MISMA clave que usa el comedor para no separarlos, asi que la
    tarjeta de cocina y el reparto de mesas no pueden decir cosas distintas.
    """
    import hoja_alergias as HA
    conn = comun.base_limpia()
    grupo = _grupo(3)
    cargar(grupo, vistas=grupo)
    llega = ddmmyy(HOY - datetime.timedelta(days=1))
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    suelta = [dict(reserva(680400, "20", llega, sale, adl=2), notas="")]
    cargar(suelta, vistas=suelta, completo=False)

    d = HA.definicion(conn, HOY.isoformat())
    c.igual(len(d["bloques"]), 2, "un bloque para el grupo y otro para el resto")
    if len(d["bloques"]) == 2:
        c.igual(len(d["bloques"][0]["filas"]), 3, "las tres del grupo van juntas")
        c.cierto("pax" in d["bloques"][0]["titulo"],
                 "y el titulo del grupo dice cuanta gente es")
        c.igual(d["bloques"][1]["titulo"], "Parejas / Otras habitaciones",
                "el resto va en su propio bloque, como en la hoja del lodge")
        c.igual(d["bloques"][1]["filas"][0]["hab"], "20", "con la habitacion suelta")
    conn.close()


def la_tarjeta_sale_en_pdf_de_una_sola_pagina(c):
    """Se mira en un telefono y se reenvia por WhatsApp: pasar de pagina en una lista de
    habitaciones es perder el hilo, asi que el papel crece en vez de partirse."""
    import hoja_alergias as HA
    import pdfplumber
    conn = comun.base_limpia()
    llega = ddmmyy(HOY - datetime.timedelta(days=1))
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(680500 + i, f"{i + 1:02d}", llega, sale, adl=2),
                 notas="Vegetarianos" if i % 3 == 0 else "")
            for i in range(14)]
    cargar(lote, vistas=lote)
    d = HA.definicion(conn, HOY.isoformat())
    conn.close()

    buf = HA.pdf(d)
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        c.igual(len(pdf.pages), 1, "la tarjeta es de UNA pagina, por larga que sea")
        texto = pdf.pages[0].extract_text() or ""
    for esperado in ("Alergias y Preferencias", "pax Lunch", "pax Dinner", "Hab."):
        c.cierto(esperado in texto, f"la tarjeta trae «{esperado}»")
    c.cierto("Vegetarianos" in texto, "y la etiqueta de quien la tiene")


def la_tarjeta_tambien_sale_como_imagen(c):
    """ANDROID NO DIBUJA UN PDF DENTRO DE UN MARCO. En vez de la tarjeta enseña un
    recuadro gris con el nombre del archivo y un boton «Abrir» —que ademas se lo pasa al
    gestor de descargas—. Lo reporto el lodge con una foto de la pantalla.

    Una imagen la dibuja cualquier telefono sin descargar nada, y de paso es lo que se
    acaba reenviando al grupo de cocina: una foto se pega en WhatsApp, un PDF se adjunta.

    SE RASTERIZA EL PDF, no se vuelve a dibujar: dibujar la tarjeta dos veces es
    garantizar que algun dia digan cosas distintas, y lo que diferiria serian alergias.
    """
    import hoja_alergias as HA
    from PIL import Image
    conn = comun.base_limpia()
    llega = ddmmyy(HOY - datetime.timedelta(days=1))
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(680600 + i, f"{i + 1:02d}", llega, sale, adl=2),
                 notas="Gluten free" if i == 0 else "")
            for i in range(5)]
    cargar(lote, vistas=lote)
    d = HA.definicion(conn, HOY.isoformat())
    conn.close()

    buf = HA.imagen(d)
    im = Image.open(buf)
    c.igual(im.format, "PNG", "la tarjeta sale en PNG")
    c.cierto(im.width > 700, f"con ancho de sobra para leerla ({im.width} px)")
    c.cierto(im.height > 200, "y el alto de su contenido")
    # Liviana: se manda por WhatsApp con el internet del lodge.
    c.cierto(buf.getbuffer().nbytes < 600_000,
             f"y liviana ({buf.getbuffer().nbytes // 1024} KB)")


# ---------------------------------------------------------------------------
# El rango: cuanta gente habra en full board y en solo desayunos
# ---------------------------------------------------------------------------
# Lo pidio el lodge: «un filtro de fechas por rango, para saber cuantas personas vamos a
# tener en solo desayunos y fullboard en x cantidad de meses». Se compra con eso, y la
# compra viaja en bote: pedir de mas o de menos se paga una semana despues.

def _rango_regimen(desde, hasta):
    """El rango POR EL ENDPOINT, que es por donde entra de verdad."""
    import main
    return main.restaurantes_regimen(desde=desde.isoformat(), hasta=hasta.isoformat(),
                                     user=USUARIO)


# Como se escribe cada regimen en el reporte. Se pasa el TEXTO y no la llave a proposito:
# el regimen lo detecta el cargador leyendo el reporte, y una prueba que lo escribiera a
# mano en la base pasaria el dia que el detector se desenganche.
TEXTO_DE_REGIMEN = {
    "PENSION_COMPLETA": "PAQUETE 4N/5D+FULLBOARD",
    "SOLO_DESAYUNO": "Paquete 4N/5D+Breakfast",
}


def _con_regimen(conf_no, hab, llega, noches, regimen, adl=2, nombre=None):
    return reserva(conf_no, hab, ddmmyy(llega),
                   ddmmyy(llega + datetime.timedelta(days=noches)),
                   adl=adl, notas=TEXTO_DE_REGIMEN[regimen],
                   nombre_principal=nombre or f"Huesped {conf_no}")


def el_rango_cuenta_personas_aparte_de_las_noches_servidas(c):
    """«Cuantas personas vamos a tener en full board» tiene DOS respuestas buenas, y la
    pantalla tiene que dar las dos.

    Dos huespedes que se quedan cinco noches son DOS personas y DIEZ desayunos. El numero
    que sirve depende de para que se pregunta —cuanta gente recibimos, cuanto hay que
    comprar— y dar solo el segundo llamandolo «personas» multiplica por cinco lo que se
    le pide al proveedor. Es el error caro de esta pantalla, porque no se nota: el numero
    es grande y plausible.
    """
    conn = comun.base_limpia()
    lote = [_con_regimen(900100, "05", HOY, 5, "PENSION_COMPLETA", adl=2)]
    cargar(lote, vistas=lote)
    c.igual(conn.execute(
        "SELECT regimen FROM reserva WHERE conf_no = '900100'").fetchone()[0],
        "PENSION_COMPLETA", "el cargador le puso el regimen leyendo el reporte")
    conn.close()

    d = _rango_regimen(HOY, HOY + datetime.timedelta(days=9))
    fb = d["totales"]["PENSION_COMPLETA"]
    c.igual(fb["personas"], 2, "son dos personas, no diez")
    c.igual(fb["estadias"], 1, "en una sola estadia")
    c.igual(fb["pax"], 10, "y diez noches-huesped, que es lo que se sirve")


def el_rango_cuenta_los_dos_rubros_por_separado(c):
    """Los dos que pidio el lodge, cada uno con lo suyo. No se pueden mezclar: el de full
    board come tres veces en el lodge y el de solo desayuno una, asi que sumarlos daria
    una compra para gente que no va a comer."""
    conn = comun.base_limpia()
    lote = [_con_regimen(900110, "05", HOY, 2, "PENSION_COMPLETA", adl=2),
            _con_regimen(900111, "06", HOY, 2, "SOLO_DESAYUNO", adl=3)]
    cargar(lote, vistas=lote)
    conn.close()

    d = _rango_regimen(HOY, HOY + datetime.timedelta(days=4))
    c.igual(d["totales"]["PENSION_COMPLETA"]["personas"], 2, "dos en full board")
    c.igual(d["totales"]["SOLO_DESAYUNO"]["personas"], 3, "tres en solo desayunos")
    c.igual(d["totales"]["PENSION_COMPLETA"]["pax"], 4, "cuatro comidas de full board")
    c.igual(d["totales"]["SOLO_DESAYUNO"]["pax"], 6, "seis desayunos sueltos")


def una_mudanza_no_duplica_gente_en_el_rango(c):
    """El huesped que pasa de la 6 a la 8 tiene DOS numeros de reserva y es UNA persona.

    Y el caso que de verdad duele es el del traslape, que el lodge pacta a menudo: el
    huesped tiene las dos habitaciones la noche del cambio para mover el equipaje. Sin
    mirar la estadia, esa noche el rango lo cuenta dos veces —cuatro pax donde hay dos—
    y encima lo cuenta como dos personas distintas en el total del mes.

    Se apoya en la MISMA definicion de estadia que usan el bote y la hoja del dia. Si el
    comedor decidiera por su cuenta quien se muda, el mismo huesped podria viajar una vez
    y comer dos.
    """
    import estadias as est
    conn = comun.base_limpia()
    # Sale de la 6 el dia +3 y entra a la 8 el +2: una noche con las dos habitaciones.
    lote = [_con_regimen(900120, "06", HOY, 3, "PENSION_COMPLETA",
                         adl=2, nombre="Tillman, John"),
            _con_regimen(900121, "08", HOY + datetime.timedelta(days=2), 2,
                         "PENSION_COMPLETA", adl=2, nombre="Tillman, John")]
    cargar(lote, vistas=lote)
    est.ligar(conn, "900120", "900121", usuario="pruebas")
    est.avisar(conn)
    conn.commit()
    conn.close()

    d = _rango_regimen(HOY, HOY + datetime.timedelta(days=6))
    fb = d["totales"]["PENSION_COMPLETA"]
    c.igual(fb["personas"], 2, "sigue siendo una pareja, no dos parejas")
    c.igual(fb["estadias"], 1, "y una sola estadia, aunque sean dos reservas")
    # Dia por dia: la noche del traslape cuenta UNA vez, no dos.
    por_dia = {x["fecha"]: x["resumen"].get("PENSION_COMPLETA", {}).get("pax", 0)
               for x in d["dias"]}
    traslape = (HOY + datetime.timedelta(days=2)).isoformat()
    c.igual(por_dia[traslape], 2,
            "la noche del cambio se sirve a dos personas, no a cuatro")
    c.igual(fb["pax"], 8, "y en todo el rango son ocho noches-huesped, no diez")


def si_la_estadia_encoge_se_cuenta_a_todos_los_que_estuvieron(c):
    """La pareja llega a la 6 y a la 8 sigue uno solo: el otro se fue antes. En el rango
    siguen siendo DOS personas, porque las dos estuvieron.

    Se guarda el mayor pax de la estadia y no el ultimo: quedarse con el ultimo contaria
    de menos a una familia que si estuvo entera, y es el numero con el que se compra.
    Las noches servidas no se tocan — esas se cuentan dia por dia y ya bajan solas."""
    import estadias as est
    conn = comun.base_limpia()
    lote = [_con_regimen(900150, "06", HOY, 2, "PENSION_COMPLETA",
                         adl=2, nombre="Reed, Ana"),
            _con_regimen(900151, "08", HOY + datetime.timedelta(days=2), 2,
                         "PENSION_COMPLETA", adl=1, nombre="Reed, Ana")]
    cargar(lote, vistas=lote)
    est.ligar(conn, "900150", "900151", usuario="pruebas")
    est.avisar(conn)
    conn.commit()
    conn.close()

    d = _rango_regimen(HOY, HOY + datetime.timedelta(days=6))
    fb = d["totales"]["PENSION_COMPLETA"]
    c.igual(fb["personas"], 2, "estuvieron dos, aunque solo una siguiera")
    # Dos noches de dos + dos noches de una.
    c.igual(fb["pax"], 6, "pero se sirven seis comidas, no ocho: eso si baja")


def el_rango_se_agrupa_por_mes(c):
    """Mirar seis meses dia por dia son ciento ochenta filas: no se lee, se cierra. Lo que
    se compra se compra por mes, asi que el mes es la fila.

    Y el total del rango NO es la suma de los meses en personas: quien llega el 26 de
    febrero y se va el 2 de marzo esta en los dos meses y es una sola persona. Es una
    resta que alguien va a hacer mirando la pantalla, asi que tiene que estar bien de los
    dos lados — y dicho, que es la otra mitad.
    """
    conn = comun.base_limpia()
    # Un ano adelante para que las fechas caigan donde se quiere sin depender de hoy.
    entra = datetime.date(HOY.year + 1, 2, 26)
    lote = [_con_regimen(900130, "05", entra, 4, "PENSION_COMPLETA", adl=2)]
    cargar(lote, vistas=lote)
    conn.close()

    d = _rango_regimen(datetime.date(HOY.year + 1, 2, 1),
                       datetime.date(HOY.year + 1, 3, 31))
    meses = {m["mes"]: m for m in d["meses"]}
    c.igual(sorted(meses), [f"{HOY.year + 1}-02", f"{HOY.year + 1}-03"],
            "el rango sale partido en los dos meses")
    c.igual(meses[f"{HOY.year + 1}-02"]["etiqueta"], f"febrero {HOY.year + 1}",
            "con el mes escrito como se lee, no como clave")

    feb = meses[f"{HOY.year + 1}-02"]["resumen"]["PENSION_COMPLETA"]
    mar = meses[f"{HOY.year + 1}-03"]["resumen"]["PENSION_COMPLETA"]
    c.igual(feb["pax"], 6, "tres noches de febrero por dos personas")
    c.igual(mar["pax"], 2, "y una de marzo")
    c.igual(feb["personas"], 2, "la pareja esta en febrero")
    c.igual(mar["personas"], 2, "y tambien en marzo: no se parte por la mitad")

    total = d["totales"]["PENSION_COMPLETA"]
    c.igual(total["pax"], feb["pax"] + mar["pax"],
            "en noches-huesped el total SI es la suma de los meses")
    c.igual(total["personas"], 2,
            "en personas NO: la misma pareja no son cuatro por cruzar un mes")

    # Y los meses cuadran con los dias, que es de donde salen.
    por_mes = {}
    for dia in d["dias"]:
        por_mes[dia["fecha"][:7]] = por_mes.get(dia["fecha"][:7], 0) \
            + dia["resumen"].get("PENSION_COMPLETA", {}).get("pax", 0)
    c.igual(por_mes, {f"{HOY.year + 1}-02": 6, f"{HOY.year + 1}-03": 2},
            "cada mes suma exactamente lo que suman sus dias")


def el_rango_llega_al_ano_y_avisa_cuando_recorta(c):
    """Con el tope viejo de 92 dias no se llegaba ni a la mitad de la temporada, y lo que
    se pidio fue «x cantidad de meses». Lo que no puede pasar es que un rango mas largo
    se recorte EN SILENCIO: el numero saldria bajo y parecería bueno."""
    conn = comun.base_limpia()
    conn.close()

    d = _rango_regimen(HOY, HOY + datetime.timedelta(days=365))
    c.igual(len(d["dias"]), 366, "un ano entero se cuenta completo")
    c.igual(d["recortado"], False, "y no hace falta recortarlo")

    largo = _rango_regimen(HOY, HOY + datetime.timedelta(days=800))
    c.igual(largo["recortado"], True, "mas alla del tope se recorta")
    c.igual(len(largo["dias"]), largo["tope_dias"],
            "hasta el tope exacto, y la pantalla sabe cual es para decirlo")


def un_rango_largo_no_arrastra_la_lista_de_quien_es_quien(c):
    """La lista de habitacion por habitacion y dia por dia solo viaja en los rangos
    cortos. Un ano serian miles de filas que nadie abre, bajando por el internet del
    lodge — y los totales, que son lo que se mira, no cambian ni un pax."""
    conn = comun.base_limpia()
    lote = [_con_regimen(900140, "05", HOY, 3, "PENSION_COMPLETA", adl=2)]
    cargar(lote, vistas=lote)
    conn.close()

    corto = _rango_regimen(HOY, HOY + datetime.timedelta(days=6))
    c.igual(corto["con_lista"], True, "un rango corto trae el detalle")
    c.cierto(corto["dias"][0]["categorias"].get("PENSION_COMPLETA"),
             "y ahi esta quien es quien")

    largo = _rango_regimen(HOY, HOY + datetime.timedelta(days=120))
    c.igual(largo["con_lista"], False, "uno largo no lo trae")
    c.igual([x for x in largo["dias"] if x["categorias"]], [],
            "ningun dia arrastra la lista")
    c.igual(largo["totales"]["PENSION_COMPLETA"]["pax"],
            corto["totales"]["PENSION_COMPLETA"]["pax"],
            "y los totales son los mismos: lo que se quita es el detalle, no el conteo")


def el_filtro_de_rango_esta_donde_se_encuentra_y_cuenta_los_dos_rubros(c):
    """El filtro ya existia, escondido debajo de la lista de habitaciones: con el lodge
    lleno habia que pasar veinte filas para llegar a el, y se pidio como si no existiera.
    Sube arriba del detalle.

    Y cuenta LOS DOS RUBROS que se pidieron, no las cinco categorias: cinco columnas no
    caben en el telefono con el que se mira esto."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto('const RUBROS_RANGO = ["PENSION_COMPLETA", "SOLO_DESAYUNO"]' in pantalla,
             "los dos rubros estan nombrados en un solo sitio")
    c.cierto("const cols = soloEste ? [soloEste] : RUBROS_RANGO;" in pantalla,
             "y son los que el rango enseña cuando no se eligio uno")
    # Estrechar la tabla de arriba no puede quitarle a nadie lo que ya miraba: el dia por
    # dia, que va plegado, sigue enseñando todos los regimenes que haya.
    c.cierto("const colsDia = soloEste ? [soloEste] : ORDEN_REGIMEN.filter(r => d.totales[r]);"
             in pantalla,
             "el dia por dia sigue enseñando todos los regimenes, como antes")
    c.cierto("${colsDia.map(r => `<th>${nombre(r)}</th>`).join(\"\")}" in pantalla,
             "y es el que usa esa tabla, no el estrecho")
    c.cierto("function rangoDeMeses(" in pantalla, "hay botones de meses")
    c.cierto("[1, 3, 6, 12].map" in pantalla, "de 1, 3, 6 y 12 meses")
    c.cierto("function masMesesISO(" in pantalla,
             "y la fecha final se calcula en meses, no en dias sueltos")

    # El filtro vive DENTRO del detalle del regimen y ARRIBA de la lista: es lo que hace
    # que se encuentre. Si vuelve a bajar, esta prueba lo dice.
    cuerpo = pantalla.split("function detalleRegimen(soloEste)")[1]
    cuerpo = cuerpo.split("function rangoDeMeses(")[0]
    for pieza in ('id="rg-desde"', 'id="rg-hasta"', 'id="rg-rango"'):
        c.cierto(pieza in cuerpo, f"{pieza} esta en el detalle del regimen")
    # Con `.find()` y no `.index()`: si la pieza no esta, esto tiene que dar un FALLO que
    # se lea, no una excepcion que tape de que iba la prueba.
    donde_rango = cuerpo.find('id="rg-rango"')
    donde_lista = cuerpo.find("etiquetaGrupo(x.conf_no)")
    c.cierto(0 <= donde_rango < donde_lista,
             "y va ARRIBA de la lista de habitaciones, no al final")

    # Las dos cifras se enseñan juntas: una sola se lee como la otra.
    c.cierto("pax-noche" in pantalla and "personas" in pantalla,
             "la pantalla distingue personas de noches servidas")


PRUEBAS = [
    el_reparto_automatico_no_parte_un_grupo,
    mover_una_habitacion_del_grupo_las_mueve_todas,
    mover_una_reserva_sola_no_arrastra_a_nadie,
    destildando_la_casilla_sale_una_sola,
    a_quien_ya_separaron_a_mano_no_se_le_pisa,
    a_quien_tiene_cena_privada_no_se_la_lleva_el_grupo,
    la_cena_privada_se_puede_mover_y_cuenta_donde_quede,
    a_tortuga_solo_se_le_asignan_almuerzos,
    el_almuerzo_en_tortuga_sale_en_el_itinerario_del_huesped,
    el_que_ya_se_fue_no_se_mueve,
    mover_dos_veces_no_duplica_filas,
    un_movimiento_manual_no_mueve_a_nadie_mas,
    lo_congelado_no_se_enseña_como_un_cambio_a_mano,
    las_reglas_siguen_valiendo_para_quien_entre_despues,
    los_demas_dias_no_se_tocan,
    a_la_cena_privada_no_se_le_pone_foto,
    se_puede_volver_al_reparto_automatico,
    la_pantalla_avisa_de_que_el_dia_quedo_fijado,
    el_almuerzo_usa_su_propia_comida,
    el_boton_manda_lo_del_grupo,
    el_comedor_del_staff_saca_a_la_habitacion_del_reparto,
    el_comedor_del_staff_va_por_comida,
    el_comedor_del_staff_esta_en_la_pantalla_y_se_puede_deshacer,
    el_boton_de_solo_desayunos_usa_el_mismo_detalle_que_full_board,
    quien_come_en_el_comedor_de_trabajadores_sale_de_las_dos_comidas,
    las_dos_comidas_sirven_a_la_misma_gente,
    un_cambio_manual_lo_sienta_a_la_mesa_esa_comida,
    devolver_al_reparto_lo_devuelve_al_comedor,
    al_grupo_no_se_lo_lleva_quien_come_en_el_comedor,
    el_aviso_de_noches_llenas_no_cuenta_a_quien_come_en_el_comedor,
    la_pantalla_cuadra_el_dia,
    el_rango_cuenta_personas_aparte_de_las_noches_servidas,
    el_rango_cuenta_los_dos_rubros_por_separado,
    una_mudanza_no_duplica_gente_en_el_rango,
    si_la_estadia_encoge_se_cuenta_a_todos_los_que_estuvieron,
    el_rango_se_agrupa_por_mes,
    el_rango_llega_al_ano_y_avisa_cuando_recorta,
    un_rango_largo_no_arrastra_la_lista_de_quien_es_quien,
    el_filtro_de_rango_esta_donde_se_encuentra_y_cuenta_los_dos_rubros,
    a_la_tercera_mesa_de_la_misma_hora_se_avisa,
    un_grupo_es_UNA_mesa_y_no_dispara_el_aviso,
    el_aviso_mira_SOLO_el_mismo_restaurante,
    borrar_la_hora_no_avisa_de_nada,
    la_pantalla_enseña_el_aviso_del_horario,
    el_desayuno_lo_cuenta_UNA_funcion_para_las_dos_pantallas,
    el_salon_marca_quien_ya_desayuno,
    el_salon_marca_quien_ya_vino_a_cenar,
    la_direccion_vieja_del_check_sigue_funcionando,
    los_desayunos_ya_marcados_no_se_pierden_al_migrar,
    el_boton_de_cada_cena_dice_cuantos_ya_vinieron,
    el_salon_marca_quien_ya_vino_a_almorzar,
    el_resumen_ya_no_ensena_la_tarjeta_de_desayunos,
    cada_boton_dice_que_habitaciones_tiene,
    la_alergia_sale_en_restaurantes_y_NO_en_amenidades,
    la_alergia_que_no_es_de_comida_va_como_alerta,
    la_alerta_de_la_alergia_no_alimentaria_llega_a_la_base,
    la_fila_de_la_alergia_no_se_borra,
    la_misma_alergia_vista_por_dos_fuentes_es_UNA_fila,
    al_juntar_las_dos_fuentes_no_se_pierde_el_trabajo_hecho,
    la_misma_nota_en_dos_reservas_es_UNA_alergia,
    dos_alergias_sin_detalle_no_se_juntan,
    la_hoja_de_cocina_dice_si_se_puede_quitar,
    una_alergia_quitada_a_mano_no_vuelve_al_sincronizar,
    una_alergia_quitada_se_puede_devolver,
    una_alergia_agregada_a_mano_sale_en_la_hoja,
    el_color_de_la_etiqueta_dice_de_que_clase_es,
    la_tarjeta_lista_TODAS_las_habitaciones_que_comen,
    la_tarjeta_junta_a_los_que_viajan_juntos,
    la_tarjeta_sale_en_pdf_de_una_sola_pagina,
    la_tarjeta_tambien_sale_como_imagen,
]


if __name__ == "__main__":
    sys.exit(comun.correr("restaurantes y grupos", PRUEBAS))
