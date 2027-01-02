"""Una estadía puede estar repartida en varias reservas. Aquí vive esa definición.

EL CASO. El huésped está en la 6 dos noches y pasa a la 8 otras dos. En Opera eso es un
check-out y un check-in: DOS reservas, con dos números distintos. Para la operación del
lodge es UNA estadía con un cambio de habitación en medio.

Y EL MISMO CASO SIN MUDANZA: la noche adicional. El huésped reserva el paquete del 9 al
12 y aparte una noche suelta del 8 al 9, en la misma habitación. También son dos
reservas, también es una sola estadía, y el huésped no se mueve de su cuarto. Lo reportó
el lodge mirando la previsualización del 9 de diciembre: «la habitación 26 está entrando
y saliendo, pero lo real es que ingresó hoy». Mudarse de cuarto y quedarse en él son la
misma cosa para todo lo que esto alimenta —el bote, el comedor, el itinerario, el
pasaporte—: ese día el huésped no coge ningún bote y no llega de ninguna parte.

Pasa de dos maneras y las dos tienen que funcionar:

  · PACTADO DE ANTES. La reserva ya viene partida en dos desde que se hizo. Hay días
    para detectarlo y preguntarlo.
  · POR UN DAÑO, EL MISMO DÍA. Se rompe algo en la 6 y hay que mover al huésped ya. No
    hay tiempo de detectar nada: lo dice una persona, y el sistema tiene que poder
    arreglar un itinerario que QUIZÁ YA SE MANDÓ. Por eso `ligar()` existe y no es un
    complemento del detector: es la otra mitad.

QUÉ COSTABA NO SABERLO. Medido sobre el código, el día del cambio:

  · Transporte apartaba un cupo de bote para una salida que no ocurre y otro para una
    entrada que tampoco. Eso es plata y es un asiento que alguien más necesitaba.
  · El comedor le daba una SEGUNDA cena de bienvenida, y la rotación Terra Kitchen /
    Bar el Bosque arrancaba de cero: el huésped podía cenar en Terra la noche 1 y la 3
    de una misma estadía.
  · El huésped recibía DOS itinerarios. El primero cerraba con «departure, boat to
    Sierpe» el día del cambio. Es lo que lee el huésped, y es falso.
  · Se le volvía a pedir el pasaporte que ya había dado.

POR QUÉ UNA TABLA Y NO FUSIONAR LAS RESERVAS. Opera sigue mandando las dos, y la carga
hace `INSERT OR REPLACE INTO reserva`: cualquier fusión se deshace sola en la siguiente
sincronización, sin dar error y sin que nadie se entere. El camino que SÍ sobrevive ya
está probado en esta casa —es el de `grupo_id`, que el cargador vuelve a escribir a
propósito en cada ciclo y solo si recepción lo confirmó—. Esto se guarda igual: aparte,
y pegado a la decisión de una persona.

POR QUÉ SE PREGUNTA Y NO SE APLICA SOLO. El falso positivo aquí no es cosmético: dos
familias distintas con el mismo apellido, una que sale de la 6 el día que la otra entra
a la 8, quedarían unidas — y un huésped recibiría el itinerario del otro. Es la misma
razón que ya está escrita en sugerencias.py, pero más cara.

LO QUE ESTO **NO** CAMBIA: HOUSEKEEPING. La 6 hay que limpiarla y la 8 hay que
prepararla. Eso sí son dos cosas de verdad, y el error sería que «es una sola estadía»
quisiera decir «es uno solo de todo». (En la noche adicional no hay dos cuartos ni dos
limpiezas: hay uno, con el huésped dentro. Housekeeping no mira esta tabla ni falta que
le hace — mira quién está en casa, y el huésped lo sigue estando.)
"""
import datetime
import re
import unicodedata

import grupos
import reloj

PENDIENTE = "PENDIENTE"
CONFIRMADO = "CONFIRMADO"
DESCARTADO = "DESCARTADO"


class CambioInvalido(Exception):
    """Lo que se pidió ligar no puede ser una sola estadía."""


# ---------------------------------------------------------------------------
# Las dos preguntas, en SQL
# ---------------------------------------------------------------------------
#
# Casi todo lo que estaba mal el día del cambio estaba mal por lo mismo: una consulta
# que pregunta «¿quién llega hoy?» o «¿quién sale hoy?» mirando arr_date y dep_date. Con
# estas dos condiciones esas consultas siguen diciendo lo mismo y además dejan de contar
# la mudanza como un viaje.
#
# Se escriben UNA vez y se pegan a cada consulta, igual que `VIVA` en main.py. Repartir
# la regla por nueve consultas es cómo se desalinean: la que falta no da error, cuenta
# de más, y contar de más es la forma de fallar que nadie revisa.

def llegada_real(alias="reserva"):
    """SQL: cierto si esta reserva es una llegada de verdad y no la segunda mitad.

    `alias` es como se llama la tabla reserva en esa consulta: unas la escriben
    `FROM reserva` y otras `FROM reserva r`.
    """
    return _sin_contraparte(alias, "conf_no_siguiente", "conf_no_anterior")


def salida_real(alias="reserva"):
    """SQL: cierto si esta reserva es una salida de verdad y no una mudanza."""
    return _sin_contraparte(alias, "conf_no_anterior", "conf_no_siguiente")


def _sin_contraparte(alias, lado_propio, lado_otro):
    """El empalme solo cuenta si la OTRA reserva sigue viva.

    Hace falta de verdad: si Opera cancela la segunda mitad, el empalme se quedaría
    tapando la salida de la primera y el huésped no aparecería yéndose nunca — ni en el
    bote, ni en la hoja del día. Un cuarto que se desocupa y que el sistema cree ocupado
    no da ningún error: simplemente no se vuelve a vender esa noche.
    """
    return (f"NOT EXISTS (SELECT 1 FROM estadia_tramo _t "
            f"JOIN reserva _r ON _r.conf_no = _t.{lado_otro} "
            f"WHERE _t.estado = '{CONFIRMADO}' "
            f"AND _t.{lado_propio} = {alias}.conf_no "
            f"AND _r.res_status != 'CANCELADA')")


def sin_viaje(conn, conf_no):
    """Los lados de esta reserva que NO llevan bote. Subconjunto de {entrada, salida}.

    POR QUÉ EXISTE, y por qué no alcanza con las dos de arriba. Esas dos son SQL para
    pegar a una consulta que ya mira la tabla `reserva`; esto se pregunta por UNA
    reserva, desde el cargador, mientras la está escribiendo.

    Y lo que arregla es un aviso que no se puede cerrar: el lodge veía «Confirmar punto
    de salida de X (hab. 6)» el día de una mudanza, y no hay punto que poner —no sale
    del lodge—. El cargador ya se salta ese aviso cuando la NOTA dice que es una
    mudanza; esto cubre el otro camino, que es cuando recepción lo confirmó. Ahí ya no
    es una sospecha: está decidido, y seguir pidiéndolo enseña a no mirar los avisos.
    """
    conf_no = str(conf_no)
    lados = set()
    try:
        fila = conn.execute(
            """SELECT
                 EXISTS (SELECT 1 FROM estadia_tramo t JOIN reserva o
                           ON o.conf_no = t.conf_no_siguiente
                         WHERE t.estado = ? AND t.conf_no_anterior = ?
                           AND o.res_status != 'CANCELADA') AS continua,
                 EXISTS (SELECT 1 FROM estadia_tramo t JOIN reserva o
                           ON o.conf_no = t.conf_no_anterior
                         WHERE t.estado = ? AND t.conf_no_siguiente = ?
                           AND o.res_status != 'CANCELADA') AS viene_de""",
            (CONFIRMADO, conf_no, CONFIRMADO, conf_no)).fetchone()
    except Exception:
        # Una base sin la tabla todavía no puede dejar al lodge sin avisos.
        return lados
    # La que CONTINÚA en otro cuarto no se va: su salida no lleva bote. La que VIENE de
    # otro no llega: su entrada tampoco. La contraparte tiene que seguir viva, por lo
    # mismo que explica `_sin_contraparte`.
    if fila["continua"]:
        lados.add("salida")
    if fila["viene_de"]:
        lados.add("entrada")
    return lados


# ---------------------------------------------------------------------------
# Las cadenas
# ---------------------------------------------------------------------------

def _enlaces(conn):
    """({anterior: siguiente}, {siguiente: anterior}, {(a,b): fecha}), solo confirmados.

    Las dos reservas tienen que seguir VIVAS. Es la misma razón que explica
    `_sin_contraparte`: si Opera cancela una mitad, el empalme dejaría a la otra sin
    salida o sin llegada, y un cuarto que se desocupa y el sistema cree ocupado no da
    ningún error — simplemente no se vuelve a vender esa noche.
    """
    adelante, atras, fechas = {}, {}, {}
    try:
        filas = conn.execute(
            """SELECT t.conf_no_anterior, t.conf_no_siguiente, t.fecha
               FROM estadia_tramo t
               JOIN reserva a ON a.conf_no = t.conf_no_anterior
               JOIN reserva b ON b.conf_no = t.conf_no_siguiente
               WHERE t.estado = ?
                 AND a.res_status != 'CANCELADA'
                 AND b.res_status != 'CANCELADA'
               ORDER BY t.id""", (CONFIRMADO,)).fetchall()
    except Exception:
        # Una base sin la tabla todavía no puede dejar al lodge sin pantallas.
        return {}, {}, {}
    for f in filas:
        a, b = str(f["conf_no_anterior"]), str(f["conf_no_siguiente"])
        # Un solo siguiente y un solo anterior: `ligar` ya lo impide, pero una base
        # tocada a mano no, y una cadena con bifurcación no tiene orden.
        if a in adelante or b in atras:
            continue
        adelante[a], atras[b] = b, a
        fechas[(a, b)] = f["fecha"]
    return adelante, atras, fechas


def cadenas(conn):
    """Las estadías partidas, cada una como lista de conf_no EN ORDEN.

    Las reservas sueltas no salen: una estadía de una reserva no es una cadena, igual
    que un grupo de una habitación no es un grupo.
    """
    adelante, atras, _ = _enlaces(conn)
    salida = []
    for inicio in sorted(set(adelante) - set(atras)):
        cadena, visto, actual = [inicio], {inicio}, inicio
        while actual in adelante:
            actual = adelante[actual]
            if actual in visto:
                break          # un ciclo no es una estadía; se corta y no se cuelga
            visto.add(actual)
            cadena.append(actual)
        if len(cadena) > 1:
            salida.append(cadena)
    return salida


def mapa(conn):
    """{conf_no: ficha} con todo lo que una pantalla necesita saber de una vez.

    De una vez porque el comedor reparte treinta días seguidos y la hoja del día
    resuelve sesenta avisos: una consulta por reserva es una consulta por reserva.

    Cada ficha trae:
      · `cadena`  — los conf_no de la estadía entera, en orden.
      · `ancla`   — el primero. Es donde vive el itinerario de toda la estadía.
      · `anterior` / `siguiente` — con quién empalma, o None.
      · `llegada_real` / `salida_real` — las dos preguntas.
      · `fecha_cambio_entrante` / `fecha_cambio_saliente` — cuándo se muda.
    """
    adelante, atras, fechas = _enlaces(conn)
    fichas = {}
    for cadena in cadenas(conn):
        for i, conf in enumerate(cadena):
            anterior = cadena[i - 1] if i else None
            siguiente = cadena[i + 1] if i + 1 < len(cadena) else None
            fichas[conf] = {
                "cadena": list(cadena),
                "ancla": cadena[0],
                "anterior": anterior,
                "siguiente": siguiente,
                "llegada_real": anterior is None,
                "salida_real": siguiente is None,
                "fecha_cambio_entrante": fechas.get((anterior, conf)) if anterior else None,
                "fecha_cambio_saliente": fechas.get((conf, siguiente)) if siguiente else None,
            }
    return fichas


def cadena_de(conn, conf_no):
    """La estadía entera de esta reserva, en orden. Sola si no está partida."""
    ficha = mapa(conn).get(str(conf_no))
    return list(ficha["cadena"]) if ficha else [str(conf_no)]


def ancla(conn, conf_no):
    """Dónde vive el itinerario de esta estadía: la PRIMERA reserva de la cadena.

    El itinerario se guarda por número de reserva. Si cada mitad guardara el suyo serían
    dos documentos otra vez, y editar uno no se vería en el otro — que es exactamente lo
    que se está arreglando. Así que todo lo que toca itinerarios pasa primero por aquí.
    """
    return cadena_de(conn, conf_no)[0]


def ventana_efectiva(conn, conf_no):
    """(desde, hasta) de ESTA reserva dentro de su estadía, en DD-MM-YY.

    `hasta` se recorta a la llegada de la siguiente. Hace falta para el caso en que el
    cambio se pacta con una noche de traslape —el huésped tiene las dos habitaciones
    para mover el equipaje con calma—: sin recortar, esa noche el comedor contaría dos
    veces a la misma gente y la ocupación diría que hay un cuarto más lleno.
    """
    ficha = mapa(conn).get(str(conf_no))
    fila = conn.execute("SELECT arr_date, dep_date FROM reserva WHERE conf_no = ?",
                        (str(conf_no),)).fetchone()
    if not fila:
        return None, None
    desde, hasta = fila["arr_date"], fila["dep_date"]
    if ficha and ficha["siguiente"]:
        otra = conn.execute("SELECT arr_date FROM reserva WHERE conf_no = ?",
                            (ficha["siguiente"],)).fetchone()
        if otra and otra["arr_date"]:
            hasta = _menor(hasta, otra["arr_date"])
    return desde, hasta


def _menor(a, b):
    """La menor de dos fechas DD-MM-YY. Si una no se puede leer, manda la otra."""
    fa, fb = _fecha(a), _fecha(b)
    if not fa:
        return b
    if not fb:
        return a
    return a if fa <= fb else b


# ---------------------------------------------------------------------------
# Detección
# ---------------------------------------------------------------------------

# CÓMO RECONOCER EL TEXTO DEL CAMBIO: no se escribe aquí, se pregunta donde ya estaba.
#
# `pdf_parser.es_un_cambio_de_habitacion` ya existía y ya sabe leerlo — se escribió
# cuando el lodge reportó que esas notas ensuciaban la lista de puntos de embarque
# pendientes. Volver a escribir la regla aquí es cómo se desalinean: el día que alguien
# ajuste una de las dos, el sistema reconocería el cambio en una pantalla y no en la
# otra, sin dar ningún error.
#
# DÓNDE LO ESCRIBE EL LODGE, medido y citado en pdf_parser: en el MISMO campo del punto
# de embarque, porque es donde se escribe lo que pasa ese día.
#
#     Entrada: In house se pasan de treehouse a agujas  rsvs 597482971 y 597484019
#     Salida:  Se pasan el 24/11 a Agujas room rsv 597370448
#
# Y —esto es lo que lo vuelve fiable— CITA EL NÚMERO DE LA OTRA RESERVA. No hay que
# adivinar por nombre: el par viene escrito.
_NUMERO_RSV = re.compile(r"\d{6,}")


def _fecha(ddmmyy):
    try:
        d, m, y = str(ddmmyy).split("-")
        return datetime.date(2000 + int(y), int(m), int(d))
    except (ValueError, AttributeError, TypeError):
        return None


def _nombre_normalizado(texto):
    """'Lopez Martinez, Ana María' -> 'LOPEZ MARTINEZ ANA MARIA'.

    Sin tildes, sin comas y sin espacios de más, porque el mismo nombre llega escrito de
    las dos formas según de dónde salga la reserva.
    """
    sin_tildes = "".join(c for c in unicodedata.normalize("NFKD", texto or "")
                         if not unicodedata.combining(c))
    return " ".join(sin_tildes.replace(",", " ").upper().split())


def _mismo_cuarto(a, b):
    """Si estos dos números de habitación son el mismo. '06', '6' y ' 6 ' lo son.

    Decide cómo se REDACTA la pregunta, no si se hace: «¿se pasa de la 6 a la 8?» y
    «¿sigue en la 26 sin salir?» son el mismo empalme contado de dos maneras, y la que
    no corresponde se lee como una pantalla rota. Dos habitaciones vacías no son «la
    misma»: eso sería hacer la pregunta del cuarto sin saber ningún cuarto.
    """
    ha, hb = _limpio_hab(a).lstrip("0"), _limpio_hab(b).lstrip("0")
    return bool(ha) and ha == hb


def _reservas(conn):
    return [dict(r) for r in conn.execute(
        """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date, adl, chl,
                  notas_libres, notas_operacion,
                  punto_entrada_sin_confirmar, punto_salida_sin_confirmar
           FROM reserva WHERE res_status != 'CANCELADA'""").fetchall()]


def _misma_persona(a, b):
    """(sí/no, confianza, por qué). Lo que decide si vale la pena preguntar.

    EL NOMBRE COMPLETO ES EL PISO, no el apellido. Dos familias Rodríguez, una que sale
    de la 6 el día que la otra entra a la 8, es una coincidencia que de verdad pasa; por
    apellido solo, la pantalla se llenaría de preguntas y dejaría de mirarse.
    """
    na, nb = _nombre_normalizado(a["nombre_principal"]), _nombre_normalizado(b["nombre_principal"])
    if not na or not nb:
        return False, None, ""
    pax_a = (a["adl"] or 0) + (a["chl"] or 0)
    pax_b = (b["adl"] or 0) + (b["chl"] or 0)
    if na == nb:
        if pax_a == pax_b:
            return True, "ALTA", f"{a['nombre_principal']} · mismo nombre y {pax_a} pax en las dos"
        return True, "MEDIA", (f"{a['nombre_principal']} · mismo nombre, pero "
                               f"{pax_a} pax en una y {pax_b} en la otra")
    # Apellido igual y primer nombre igual: cubre «LOPEZ MARTINEZ, ANA» contra
    # «LOPEZ, ANA», que es la misma persona escrita de dos maneras.
    ap_a, ap_b = grupos.apellido_de(a["nombre_principal"]), grupos.apellido_de(b["nombre_principal"])
    pila_a = _nombre_normalizado((a["nombre_principal"] or "").split(",")[-1]).split()
    pila_b = _nombre_normalizado((b["nombre_principal"] or "").split(",")[-1]).split()
    comparten_apellido = bool(ap_a) and (ap_a in ap_b or ap_b in ap_a)
    if comparten_apellido and pila_a and pila_b and pila_a[0] == pila_b[0]:
        return True, "MEDIA", f"{a['nombre_principal']} / {b['nombre_principal']} · nombre parecido"
    return False, None, ""


def _por_la_nota(filas, por_conf):
    """Los pares que el propio reporte deja escritos, citando la otra reserva.

    Es la señal más fuerte que hay y no se parece a las demás: no se deduce de nada, lo
    escribió una persona y además puso el número. Es el mismo nivel de confianza que
    `sugerencias` le da a «viene con rsv 594008465».
    """
    import pdf_parser as _pp

    salida = []
    for r in filas:
        # El lado por el que está escrito dice la DIRECCIÓN: lo que se anota en la
        # salida apunta hacia dónde se va; lo que se anota en la entrada, de dónde viene.
        for campo, soy_el_anterior in (("punto_salida_sin_confirmar", True),
                                       ("punto_entrada_sin_confirmar", False)):
            texto = r.get(campo)
            if not _pp.es_un_cambio_de_habitacion(texto):
                continue
            citadas = [n for n in _NUMERO_RSV.findall(str(texto))
                       if n != str(r["conf_no"]) and n in por_conf]
            if not citadas:
                continue
            # Citar VARIAS es ambiguo: suele ser un grupo de cuartos mudándose junto, y
            # de ahí no sale solo quién empalma con quién. Se propone igual —es mejor
            # preguntar que perderlo— pero marcado, para que se lea con cuidado.
            confianza = "ALTA" if len(citadas) == 1 else "MEDIA"
            limpio = " ".join(str(texto).split())[:160]
            for otra in citadas:
                a, b = (r, por_conf[otra]) if soy_el_anterior else (por_conf[otra], r)
                salida.append((a, b, "nota", limpio, confianza))
    return salida


def _por_nombre_y_fechas(filas):
    """Los pares que nadie escribió: una reserva termina el día que empieza la otra.

    EL MISMO CUARTO TAMBIÉN CUENTA, y antes aquí se descartaba. La regla decía «misma
    habitación no es una mudanza: no se mueve a ningún lado», y eso es verdad — pero
    tampoco se va, que es lo único que estas dos preguntas deciden. Lo reportó el lodge
    con la previsualización del 9 de diciembre delante: la hab. 26 salía entrando y
    saliendo el mismo día, y la huésped había ingresado el 8. Dos reservas de Joanne
    Haas —la noche adicional del 8 al 9 y el paquete del 9 al 12—, las dos en la 26.

    Y NO ES UN CASO MÁS DÉBIL QUE LA MUDANZA, ES UNO MÁS FUERTE. Para que fuera una
    coincidencia tendrían que ser dos huéspedes distintos, con el mismo nombre completo
    y el mismo pax, saliendo y entrando del MISMO cuarto el mismo día. El piso que
    separa a dos huéspedes distintos no se tocó: sigue siendo `_misma_persona`.
    """
    por_llegada = {}
    for r in filas:
        por_llegada.setdefault(r["arr_date"], []).append(r)

    salida = []
    for a in filas:
        if not a["dep_date"]:
            continue
        for b in por_llegada.get(a["dep_date"], []):
            # Una reserva no empalma consigo misma.
            if str(b["conf_no"]) == str(a["conf_no"]):
                continue
            es, confianza, detalle = _misma_persona(a, b)
            if es:
                salida.append((a, b, "nombre_y_fechas", detalle, confianza))
    return salida


def _por_la_nota_de_continuacion(filas, por_conf):
    """Los pares que la reserva dice con todas las letras: «noche adicional para la rsv X».

    ES OTRA LECTURA Y NO LA MISMA QUE `_por_la_nota`. Esa lee el campo del PUNTO DE
    EMBARQUE, que es donde se anota lo que pasa ESE DÍA, y busca la frase de una mudanza.
    Esto lee las NOTAS de la reserva, que es donde se escribe lo que la reserva ES.

    PARA QUÉ, SI EL NOMBRE YA LA CAZA. Porque el nombre es una deducción y esto no lo
    es: lo escribió una persona y puso el número de la otra reserva. Cuando la noche
    adicional se abre a nombre de quien paga y el paquete a nombre de quien duerme, la
    deducción no llega y esto sí.

    Y PIDE DOS COSAS JUNTAS, la frase Y la fecha. En las notas de Opera hay decenas de
    «VIENE CON RSV ...» —habitaciones que viajan juntas, que es un grupo y no una
    estadía— y hasta un «Clientes tienen un crédito de $759.36 en la rsv 600905078» que
    cae justo entre dos reservas cuyas fechas se tocan. Con la frase sola se uniría esa;
    con la fecha sola, todas.
    """
    import pdf_parser as _pp

    salida = []
    for r in filas:
        texto = " ".join(str(x) for x in (r.get("notas_libres"), r.get("notas_operacion"))
                         if x)
        if not _pp.es_una_continuacion_de_estadia(texto):
            continue
        pegadas = [n for n in _NUMERO_RSV.findall(texto)
                   if n != str(r["conf_no"]) and n in por_conf
                   and (por_conf[n]["arr_date"] == r["dep_date"]
                        or por_conf[n]["dep_date"] == r["arr_date"])]
        if not pegadas:
            continue
        # Citar VARIAS deja de ser una respuesta: se propone igual, pero marcado. Es la
        # misma regla que ya usa la nota de la mudanza.
        confianza = "ALTA" if len(pegadas) == 1 else "MEDIA"
        limpio = " ".join(texto.split())[:160]
        for otra in pegadas:
            salida.append((r, por_conf[otra], "noche_adicional", limpio, confianza))
    return salida


def _propuestas(filas):
    """Los pares sospechosos: (anterior, siguiente, fecha, motivo, detalle, confianza).

    La fecha del cambio es la LLEGADA de la que continúa: es el día en que el huésped
    duerme en el cuarto nuevo, y es la que hay que escribirle en el itinerario.
    """
    por_conf = {str(r["conf_no"]): r for r in filas}
    vistos, salida = set(), []
    # Las notas van primero a propósito, y en ese orden: si el mismo par sale por varios
    # caminos, se queda con el que lo dice escrito antes que con el que lo deduce.
    for a, b, motivo, detalle, confianza in (_por_la_nota(filas, por_conf)
                                             + _por_la_nota_de_continuacion(filas, por_conf)
                                             + _por_nombre_y_fechas(filas)):
        # LA DIRECCIÓN LA DECIDEN LAS FECHAS, no cómo esté redactada la nota. Al revés,
        # el itinerario abriría con la salida y cerraría con la llegada.
        fa, fb = _fecha(a["arr_date"]), _fecha(b["arr_date"])
        if fa and fb and fb < fa:
            a, b = b, a
        par = (str(a["conf_no"]), str(b["conf_no"]))
        if par in vistos or par[0] == par[1]:
            continue
        vistos.add(par)
        salida.append((par[0], par[1], b["arr_date"], motivo, detalle, confianza))
    return salida


def detectar(conn):
    """Anota las sospechas nuevas. Devuelve cuántas se agregaron.

    No vuelve a preguntar lo ya contestado —ni lo confirmado ni lo descartado—: la clave
    es el par de reservas, así que subir el reporte otra vez no repite la pregunta.
    """
    filas = _reservas(conn)
    if len(filas) < 2:
        return 0
    conocidas = {(str(r["conf_no_anterior"]), str(r["conf_no_siguiente"]))
                 for r in conn.execute(
                     "SELECT conf_no_anterior, conf_no_siguiente FROM estadia_tramo")}
    # Lo que ya empalma por otro lado no se vuelve a proponer: una reserva con
    # continuación confirmada no puede tener dos.
    adelante, atras, _ = _enlaces(conn)

    nuevas = 0
    for anterior, siguiente, fecha, motivo, detalle, confianza in _propuestas(filas):
        if (anterior, siguiente) in conocidas:
            continue
        if anterior in adelante or siguiente in atras:
            continue
        conn.execute(
            """INSERT INTO estadia_tramo
               (conf_no_anterior, conf_no_siguiente, fecha, estado, motivo, detalle, confianza)
               VALUES (?,?,?,?,?,?,?)""",
            (anterior, siguiente, fecha, PENDIENTE, motivo, detalle, confianza))
        conocidas.add((anterior, siguiente))
        nuevas += 1
    confirmar_lo_que_la_reserva_dice(conn)
    return nuevas


# Quién figura como el que confirmó, cuando lo confirma el propio sistema.
POR_LA_NOTA = "sistema · la reserva cita la otra"


def confirmar_lo_que_la_reserva_dice(conn):
    """Confirma SOLO el empalme que no deja ninguna duda. Devuelve cuántos confirmó.

    LO REPORTÓ EL LODGE con las habitaciones 24 y 27 (30-12 → 05-01): cada una tenía la
    noche adicional del 30 en una reserva y el paquete del 31 en otra, y la nota de la
    primera decía con todas las letras «Noche adicional para reserva principal 600905078».
    El sistema lo detectaba —con confianza alta— y se quedaba esperando que alguien lo
    confirmara en Reservas. Nadie lo hizo a tiempo, y el 31 la previsualización mostró las
    dos habitaciones entrando Y saliendo: un bote de más, una cena de bienvenida de más y
    un itinerario partido.

    La regla de este módulo es PREGUNTAR, y sigue siéndolo: el falso positivo que la
    justifica —dos familias con el mismo apellido, una que sale el día que la otra entra—
    es una deducción por nombre. Aquí no se deduce nada. Se confirma solo si se cumplen
    las cuatro a la vez:

      · lo dice la NOTA de la reserva, citando el número de la otra (motivo
        'noche_adicional'), y cita una sola (confianza ALTA);
      · es la MISMA habitación: no hay mudanza que decidir;
      · una termina el día exacto en que empieza la otra;
      · sigue PENDIENTE. Lo que recepción descartó o deshizo queda DESCARTADO y no se
        vuelve a tocar: la decisión de una persona manda sobre la del sistema.

    Si recepción se equivoca al revés, `deshacer()` lo separa igual que cualquier otro.
    """
    filas = {str(r["conf_no"]): dict(r) for r in conn.execute(
        "SELECT conf_no, room_no, arr_date, dep_date FROM reserva WHERE res_status != 'CANCELADA'")}
    hechas = 0
    for t in conn.execute(
            """SELECT id, conf_no_anterior, conf_no_siguiente, motivo FROM estadia_tramo
               WHERE estado = ? AND motivo = 'noche_adicional' AND confianza = 'ALTA'
               ORDER BY id""", (PENDIENTE,)).fetchall():
        a = filas.get(str(t["conf_no_anterior"]))
        b = filas.get(str(t["conf_no_siguiente"]))
        if not a or not b or not _mismo_cuarto(a["room_no"], b["room_no"]):
            continue
        if a["dep_date"] != b["arr_date"]:
            continue
        try:
            ligar(conn, a["conf_no"], b["conf_no"], usuario=POR_LA_NOTA, motivo=t["motivo"])
        except CambioInvalido:
            # Alguna de las dos ya empalma con otra reserva: eso lo resuelve una persona.
            continue
        hechas += 1
    return hechas


# ---------------------------------------------------------------------------
# Lo que ve la pantalla
# ---------------------------------------------------------------------------

TEXTO_MOTIVO = {
    "nota": "La reserva dice que hay un cambio de habitación",
    "noche_adicional": "La reserva dice que es la continuación de la otra",
    "nombre_y_fechas": "Una termina el día que empieza la otra, con el mismo nombre",
    "manual": "Lo marcó recepción",
}


def pendientes(conn):
    """Las sospechas sin contestar Y QUE TODAVÍA SE PUEDEN CONTESTAR.

    LO SEGUNDO NO ES UN DETALLE: era un aviso imposible de cerrar. Una nota que cita dos
    reservas —«in house se pasan de treehouse a agujas rsvs 597482971 y 597484019»—
    produce dos sospechas con el mismo destino, y como mucho una puede ser cierta. Al
    confirmar una, la otra se volvía imposible pero seguía en la lista: recepción la
    tocaba, el servidor contestaba «la reserva ya continúa en la otra», y la fila no se
    iba nunca. Lo reportó el lodge.

    Se filtra aquí y no con un DESCARTADO en la base, a propósito: así es exactamente la
    misma condición que usa `_revisar` para rechazar —la regla escrita una vez— y además
    se deshace sola. Si recepción se equivocó y deshace la confirmación, las otras
    preguntas vuelven a aparecer sin que nadie tenga que acordarse de reabrirlas.
    """
    reservas = {str(r["conf_no"]): dict(r) for r in conn.execute(
        """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date, adl, chl
           FROM reserva WHERE res_status != 'CANCELADA'""").fetchall()}
    adelante, atras, _ = _enlaces(conn)

    salida = []
    for t in conn.execute(
            "SELECT * FROM estadia_tramo WHERE estado = ? ORDER BY confianza, id",
            (PENDIENTE,)):
        a = reservas.get(str(t["conf_no_anterior"]))
        b = reservas.get(str(t["conf_no_siguiente"]))
        # Si alguna se canceló o desapareció, la sospecha ya no tiene sentido.
        if not a or not b:
            continue
        # Y si alguna de las dos ya quedó ligada por otro lado, esta pregunta ya no
        # tiene respuesta posible: una reserva no continúa en dos cuartos ni viene de dos.
        if adelante.get(str(t["conf_no_anterior"])) or atras.get(str(t["conf_no_siguiente"])):
            continue
        salida.append({
            "id": t["id"],
            "fecha": t["fecha"],
            "motivo": t["motivo"],
            "motivo_texto": TEXTO_MOTIVO.get(t["motivo"], t["motivo"]),
            "detalle": t["detalle"],
            "confianza": t["confianza"],
            # Lo decide el servidor y no la pantalla: la pregunta se redacta de dos
            # maneras —«se pasa a la 8» o «sigue en la 26»— y repetir aquí la
            # comparación de cuartos es cómo las dos se desalinean.
            "mismo_cuarto": _mismo_cuarto(a["room_no"], b["room_no"]),
            "desde": _resumen_de(a),
            "hacia": _resumen_de(b),
        })
    return salida


def confirmados(conn):
    """Los cambios ya confirmados, para poder verlos y deshacerlos."""
    reservas = {str(r["conf_no"]): dict(r) for r in conn.execute(
        """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date, adl, chl
           FROM reserva""").fetchall()}
    salida = []
    for t in conn.execute(
            "SELECT * FROM estadia_tramo WHERE estado = ? ORDER BY fecha, id",
            (CONFIRMADO,)):
        a = reservas.get(str(t["conf_no_anterior"]))
        b = reservas.get(str(t["conf_no_siguiente"]))
        if not a or not b:
            continue
        salida.append({
            "id": t["id"], "fecha": t["fecha"], "motivo": t["motivo"],
            "motivo_texto": TEXTO_MOTIVO.get(t["motivo"], t["motivo"]),
            "mismo_cuarto": _mismo_cuarto(a["room_no"], b["room_no"]),
            "desde": _resumen_de(a), "hacia": _resumen_de(b),
            "resuelto_por": t["resuelto_por"], "resuelto_en": t["resuelto_en"],
        })
    return salida


def _resumen_de(r):
    return {"conf_no": str(r["conf_no"]), "room_no": r["room_no"],
            "nombre": r["nombre_principal"], "arr_date": r["arr_date"],
            "dep_date": r["dep_date"], "pax": (r["adl"] or 0) + (r["chl"] or 0)}


# ---------------------------------------------------------------------------
# Decisiones
# ---------------------------------------------------------------------------

def _revisar(conn, anterior, siguiente):
    """Que estas dos reservas PUEDAN ser una sola estadía. Explota si no."""
    anterior, siguiente = str(anterior), str(siguiente)
    if anterior == siguiente:
        raise CambioInvalido("Una reserva no puede continuar en sí misma.")
    filas = {str(r["conf_no"]): dict(r) for r in conn.execute(
        """SELECT conf_no, room_no, arr_date, dep_date, res_status FROM reserva
           WHERE conf_no IN (?,?)""", (anterior, siguiente))}
    if anterior not in filas or siguiente not in filas:
        raise CambioInvalido("Alguna de las dos reservas no existe.")
    if any(f["res_status"] == "CANCELADA" for f in filas.values()):
        raise CambioInvalido("Una reserva cancelada no es parte de ninguna estadía.")

    # EL ORDEN IMPORTA Y NO SE ADIVINA. Al revés, el itinerario abriría con la salida.
    fa = _fecha(filas[anterior]["arr_date"])
    fb = _fecha(filas[siguiente]["arr_date"])
    if fa and fb and fb < fa:
        raise CambioInvalido(
            "La habitación que continúa tiene que entrar después, no antes. "
            "Revisá cuál de las dos va primero.")

    adelante, atras, _ = _enlaces(conn)
    if adelante.get(anterior) and adelante[anterior] != siguiente:
        raise CambioInvalido(
            f"La reserva {anterior} ya continúa en la {adelante[anterior]}.")
    if atras.get(siguiente) and atras[siguiente] != anterior:
        raise CambioInvalido(
            f"La reserva {siguiente} ya viene de la {atras[siguiente]}.")

    # NINGÚN CICLO. 6 -> 8 -> 6 no es una estadía y dejaría colgado a quien la recorra.
    visto, actual = {siguiente}, siguiente
    while actual in adelante:
        actual = adelante[actual]
        if actual == anterior:
            raise CambioInvalido("Eso dejaría la estadía dando vueltas sobre sí misma.")
        if actual in visto:
            break
        visto.add(actual)
    return filas


def ligar(conn, anterior, siguiente, usuario=None, motivo="manual", detalle=None):
    """Deja escrito que estas dos reservas son UNA estadía. Devuelve el id del tramo.

    Es lo que usa el botón de recepción cuando el cambio pasa hoy por un daño y no hubo
    tiempo de detectar nada. Y también lo que usa `confirmar`, para que la decisión
    escriba exactamente lo mismo por los dos caminos.
    """
    anterior, siguiente = str(anterior), str(siguiente)
    filas = _revisar(conn, anterior, siguiente)
    fecha = filas[siguiente]["arr_date"]

    ya = conn.execute(
        "SELECT id FROM estadia_tramo WHERE conf_no_anterior = ? AND conf_no_siguiente = ?",
        (anterior, siguiente)).fetchone()
    if ya:
        conn.execute(
            """UPDATE estadia_tramo SET estado = ?, fecha = ?, motivo = ?,
               detalle = COALESCE(?, detalle),
               resuelto_en = datetime('now'), resuelto_por = ? WHERE id = ?""",
            (CONFIRMADO, fecha, motivo, detalle, usuario, ya["id"]))
        return ya["id"]

    cur = conn.execute(
        """INSERT INTO estadia_tramo
           (conf_no_anterior, conf_no_siguiente, fecha, estado, motivo, detalle,
            confianza, resuelto_en, resuelto_por)
           VALUES (?,?,?,?,?,?,?,datetime('now'),?)""",
        (anterior, siguiente, fecha, CONFIRMADO, motivo, detalle, "ALTA", usuario))
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Mover a un cuarto libre: el cambio de hoy, por un daño
# ---------------------------------------------------------------------------
#
# AQUÍ NO HAY SEGUNDA RESERVA. Se rompe el aire de la 6 a las nueve de la noche y hay que
# pasar al huésped a la 8 ya. En Opera eso termina siendo un check-out y un check-in, pero
# los hace recepción DESPUÉS: para la operación del lodge el huésped duerme en la 8 esta
# noche, y el bote, el comedor y la hoja del día tienen que decirlo ahora.
#
# POR QUÉ SE CREA UNA RESERVA EN VEZ DE GUARDAR «EL CUARTO CAMBIA DESDE TAL DÍA». Porque
# `room_no` se lee en todas las pantallas de esta casa —housekeeping, el comedor, la hoja
# del día, las amenidades, el informe—, y ninguna pregunta «¿en qué cuarto está este
# huésped ESE día?». Guardar la mudanza aparte obligaría a cambiar esa pregunta en todos
# esos sitios, y el que se olvide no da error: enseña el cuarto viejo. Creando la reserva
# del cuarto nuevo, la mudanza tiene exactamente la misma forma que la pactada —dos
# reservas y un tramo— y todo lo demás ya funciona sin tocarlo.
#
# Y CUANDO OPERA SE PONE AL DÍA, `reconciliar()` cambia el tramo a la reserva de verdad y
# borra la nuestra. Sin eso el cuarto 8 quedaría con dos reservas esa noche.

PREFIJO_LODGE = "MOV"


def _conf_de_mudanza(conf_no, room_no):
    """El número de la reserva que crea el lodge. A propósito no parece de Opera.

    Lleva las dos cosas que la hacen única —de qué reserva sale y a qué cuarto va— para
    que mover dos veces al mismo huésped no choque contra la de la primera mudanza.
    """
    return f"{PREFIJO_LODGE}-{conf_no}-{_limpio_hab(room_no)}"


def _limpio_hab(room_no):
    return "".join(str(room_no or "").split()).upper()


def habitaciones_del_lodge():
    """Todos los cuartos que el lodge tiene, de la configuración. Lista de textos."""
    try:
        import publicador as _pub
        return [str(h).strip() for h in (_pub.cargar_config().get("habitaciones") or [])
                if str(h).strip()]
    except Exception:
        return []


def estado_de_las_habitaciones(conn, conf_no):
    """En qué estado está cada cuarto para las noches que le quedan a ESTA reserva.

    Devuelve una fila por cuarto: {room_no, estado, conf_no, nombre, desde, hasta}.
    `estado` es uno de:

      · 'libre'   — nadie lo ocupa en esas noches. Se puede mover ahí.
      · 'entra'   — hay una reserva que ARRANCA dentro de la ventana. Casi siempre es la
                    otra mitad de una mudanza pactada que nadie confirmó, así que se
                    puede elegir: en vez de inventar una reserva, se liga con la que ya
                    existe. Si se inventara, el cuarto quedaría con dos esa noche.
      · 'ocupada' — hay otro huésped adentro antes de que esto empiece. No se puede.
      · 'propia'  — es el cuarto donde está ahora. No se muda a sí mismo.

    SE MIRA LA VENTANA ENTERA Y NO SOLO ESTA NOCHE. Un cuarto libre hoy y vendido mañana
    no sirve: habría que mover al huésped otra vez, de madrugada y con la 6 ya rota.
    """
    fila = conn.execute(
        "SELECT conf_no, room_no, arr_date, dep_date, res_status FROM reserva "
        "WHERE conf_no = ?", (str(conf_no),)).fetchone()
    if not fila or fila["res_status"] == "CANCELADA":
        return []

    # La ventana a cubrir: desde hoy —o desde que llega, si todavía no llegó— hasta que
    # se va. Mover un cuarto por un daño es de hoy en adelante; lo de ayer ya pasó.
    hoy = reloj.hoy()
    llega = _fecha(fila["arr_date"])
    sale = _fecha(fila["dep_date"])
    desde = max(llega, hoy) if llega else hoy
    if not sale:
        return []
    # LA RESERVA QUE TERMINA HOY TAMBIÉN SE PUEDE MOVER, y es el caso pactado: no le
    # quedan noches propias porque la estadía sigue en OTRA reserva. Con una ventana de
    # cero noches no se ofrecía ningún cuarto y el botón no servía para eso, que es la
    # mitad de las veces que se usa. Se mira la noche siguiente, que es la que decide.
    hasta = sale if sale > desde else desde + datetime.timedelta(days=1)

    ocupantes = {}
    for r in conn.execute(
            """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date
               FROM reserva WHERE res_status != 'CANCELADA'"""):
        if str(r["conf_no"]) == str(conf_no):
            continue
        a, b = _fecha(r["arr_date"]), _fecha(r["dep_date"])
        if not a or not b or b <= desde or a >= hasta:
            continue            # no toca la ventana
        hab = _limpio_hab(r["room_no"])
        if not hab:
            continue
        # Quien ya está adentro cuando la ventana empieza manda sobre quien entra después:
        # el cuarto está ocupado y no hay nada que elegir.
        #
        # «Entra» es `a >= desde` y no `a > desde`: la otra mitad de una mudanza pactada
        # llega EXACTAMENTE el día en que la primera termina, y con `>` se leía como un
        # cuarto ya ocupado por otro — justo el caso que hay que poder elegir.
        previo = ocupantes.get(hab)
        entrando = a >= desde
        if previo and not previo["entrando"]:
            continue
        if previo and entrando and previo["desde"] <= a:
            continue
        ocupantes[hab] = {"fila": dict(r), "entrando": entrando, "desde": a}

    propia = _limpio_hab(fila["room_no"])
    salida = []
    for hab in habitaciones_del_lodge():
        clave = _limpio_hab(hab)
        if clave == propia:
            salida.append({"room_no": hab, "estado": "propia", "conf_no": str(conf_no),
                           "nombre": None, "desde": None, "hasta": None})
            continue
        o = ocupantes.get(clave)
        if not o:
            salida.append({"room_no": hab, "estado": "libre", "conf_no": None,
                           "nombre": None, "desde": None, "hasta": None})
            continue
        salida.append({
            "room_no": hab,
            "estado": "entra" if o["entrando"] else "ocupada",
            "conf_no": str(o["fila"]["conf_no"]),
            "nombre": o["fila"]["nombre_principal"],
            "desde": o["fila"]["arr_date"], "hasta": o["fila"]["dep_date"]})
    return salida


def mover(conn, conf_no, room_no, usuario=None, fecha=None):
    """Mueve esta reserva a un cuarto LIBRE desde `fecha`. Devuelve (tramo_id, conf_nuevo).

    Si el cuarto ya tiene una reserva que arranca dentro de la ventana —la mudanza
    pactada que nadie confirmó— se liga con ESA en vez de inventar otra: si no, el cuarto
    quedaría con dos reservas la misma noche.
    """
    conf_no = str(conf_no)
    fila = conn.execute(
        """SELECT conf_no, room_no, nombre_principal, company_travel_agent, arr_date,
                  dep_date, adl, chl, rooms, room_type, res_status, regimen, plan_tarifa,
                  grupo_id, block_code, vip, punto_salida, punto_salida_sin_confirmar,
                  vuelo_salida, hora_vuelo_salida
           FROM reserva WHERE conf_no = ?""", (conf_no,)).fetchone()
    if not fila:
        raise CambioInvalido("Esa reserva no existe.")
    if fila["res_status"] == "CANCELADA":
        raise CambioInvalido("Una reserva cancelada no se mueve a ningún lado.")

    estados = {_limpio_hab(h["room_no"]): h for h in estado_de_las_habitaciones(conn, conf_no)}
    destino = estados.get(_limpio_hab(room_no))
    if not destino:
        raise CambioInvalido(
            f"La habitación {room_no} no está en la lista del lodge, o a esta reserva "
            f"no le quedan noches por mover.")
    if destino["estado"] == "propia":
        raise CambioInvalido("El huésped ya está en esa habitación.")
    if destino["estado"] == "ocupada":
        raise CambioInvalido(
            f"La habitación {room_no} está ocupada por {destino['nombre']} "
            f"({destino['desde']} – {destino['hasta']}). Elegí una libre.")

    # EL CASO PACTADO: el cuarto ya tiene su reserva. Se liga con ella.
    if destino["estado"] == "entra":
        tramo = ligar(conn, conf_no, destino["conf_no"], usuario=usuario,
                      motivo="manual",
                      detalle=f"Movido a mano a la hab. {room_no}")
        return tramo, str(destino["conf_no"])

    # EL CASO DE HOY: el cuarto está libre y el lodge crea la reserva que falta.
    hoy = reloj.hoy()
    llega = _fecha(fila["arr_date"])
    desde = _fecha(fecha) if fecha else (max(llega, hoy) if llega else hoy)
    sale = _fecha(fila["dep_date"])
    if not desde or not sale or desde >= sale:
        raise CambioInvalido(
            "No quedan noches que mover: la reserva termina hoy o antes.")

    nuevo = _conf_de_mudanza(conf_no, room_no)
    conn.execute(
        """INSERT OR REPLACE INTO reserva
           (conf_no, room_no, nombre_principal, company_travel_agent, arr_date, dep_date,
            adl, chl, rooms, room_type, res_status, regimen, plan_tarifa, grupo_id,
            block_code, vip, punto_salida, punto_salida_sin_confirmar, vuelo_salida,
            hora_vuelo_salida, creada_por_el_lodge)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)""",
        (nuevo, str(room_no), fila["nombre_principal"], fila["company_travel_agent"],
         _ddmmyy(desde), fila["dep_date"], fila["adl"], fila["chl"], fila["rooms"],
         fila["room_type"], fila["res_status"], fila["regimen"], fila["plan_tarifa"],
         fila["grupo_id"], fila["block_code"], fila["vip"],
         # La SALIDA se la lleva el cuarto nuevo: es desde donde el huésped se va de
         # verdad. La ENTRADA no se copia —ya llegó, y por el cuarto viejo—.
         fila["punto_salida"], fila["punto_salida_sin_confirmar"],
         fila["vuelo_salida"], fila["hora_vuelo_salida"]))

    tramo = ligar(conn, conf_no, nuevo, usuario=usuario, motivo="mudanza",
                  detalle=f"Movido por el lodge de la hab. {fila['room_no']} "
                          f"a la {room_no}")
    return tramo, nuevo


def _ddmmyy(f):
    return f"{f.day:02d}-{f.month:02d}-{str(f.year)[2:]}"


def reconciliar(conn):
    """Cuando Opera manda la reserva de verdad, la nuestra se retira. Devuelve cuántas.

    Recepción mueve al huésped a la 8 y el sistema crea «MOV-770001-08» para que la
    operación de esta noche salga bien. Más tarde recepción hace el check-out y el
    check-in en Opera, y en la siguiente sincronización llega la reserva de verdad del
    cuarto 8 — con su propio número.

    Sin esto el cuarto quedaría con DOS reservas esa noche: la nuestra y la de Opera. El
    comedor pediría dos mesas, la ocupación contaría un cuarto de más y housekeeping
    prepararía dos veces lo mismo.

    Se reconoce por cuarto y fecha de llegada, que es lo que recepción acaba de teclear
    en Opera. El nombre no: Opera lo escribe a su manera y una diferencia de una coma
    dejaría las dos vivas, que es el fallo que esto existe para evitar.
    """
    try:
        nuestras = conn.execute(
            """SELECT conf_no, room_no, arr_date FROM reserva
               WHERE creada_por_el_lodge = 1 AND res_status != 'CANCELADA'""").fetchall()
    except Exception:
        return 0
    if not nuestras:
        return 0

    reales = {}
    for r in conn.execute(
            """SELECT conf_no, room_no, arr_date FROM reserva
               WHERE IFNULL(creada_por_el_lodge,0) = 0 AND res_status != 'CANCELADA'"""):
        reales.setdefault((_limpio_hab(r["room_no"]), r["arr_date"]), str(r["conf_no"]))

    hechas = 0
    for n in nuestras:
        real = reales.get((_limpio_hab(n["room_no"]), n["arr_date"]))
        if not real:
            continue
        nuestra = str(n["conf_no"])
        # El tramo pasa a apuntar a la de verdad, y con él todo lo que cuelga de la
        # cadena: el itinerario, la cuenta de noches del comedor y la hoja del día.
        conn.execute(
            "UPDATE OR REPLACE estadia_tramo SET conf_no_siguiente = ? "
            "WHERE conf_no_siguiente = ?", (real, nuestra))
        conn.execute(
            "UPDATE OR REPLACE estadia_tramo SET conf_no_anterior = ? "
            "WHERE conf_no_anterior = ?", (real, nuestra))
        conn.execute("DELETE FROM reserva WHERE conf_no = ?", (nuestra,))
        hechas += 1
    return hechas


def confirmar(conn, tramo_id, usuario=None):
    """Recepción dice que sí: las dos reservas pasan a ser una estadía."""
    t = conn.execute("SELECT * FROM estadia_tramo WHERE id = ?", (tramo_id,)).fetchone()
    if not t or t["estado"] != PENDIENTE:
        return None
    ligar(conn, t["conf_no_anterior"], t["conf_no_siguiente"], usuario=usuario,
          motivo=t["motivo"])
    return dict(conn.execute("SELECT * FROM estadia_tramo WHERE id = ?",
                             (tramo_id,)).fetchone())


TIPO_AVISO = "POSIBLE_CAMBIO_HABITACION"


def avisar(conn):
    """Pone un aviso por cada sospecha sin contestar, y retira los ya contestados.

    POR QUÉ UN AVISO Y NO SOLO UN RECUADRO EN RESERVAS. La pregunta de «¿vienen juntas?»
    vive dentro de la pantalla de Reservas, y para un grupo alcanza: si nadie la
    contesta hoy, se contesta mañana. Para un cambio de habitación no — si nadie abre
    Reservas antes del día del cambio, el itinerario YA SE MANDÓ y el cupo del bote ya
    se apartó. Los avisos salen en el dashboard y tienen fecha, así que esto aparece
    todos los días desde que el huésped llega hasta el día de la mudanza.

    El aviso apunta a la reserva que termina (`referencia_texto`): de ahí saca su
    ventana de fechas el dashboard. Ver alertas.py.

    ES EL ÚNICO SITIO POR EL QUE PASAN LOS CINCO CAMINOS —confirmar, ligar, deshacer,
    mover y cada carga de Opera—, así que lo que tenga que correr DESPUÉS de tocar una
    estadía se llama desde aquí y no se copia en cada endpoint. Una regla escrita cinco
    veces acaba diciendo cinco cosas: ya pasó con el guardia de las canceladas, que
    estaba en un camino de escritura y no en el otro.
    """
    abiertas = {}
    for s in pendientes(conn):
        abiertas[str(s["desde"]["conf_no"])] = s

    ya = {str(a["referencia_texto"]): a["id"] for a in conn.execute(
        "SELECT id, referencia_texto FROM alerta WHERE tipo = ? AND resuelto = 0",
        (TIPO_AVISO,))}

    # Lo contestado deja de avisar. Un aviso que no se puede cerrar se deja de mirar, y
    # entonces tampoco se mira el que sí importaba.
    for conf, alerta_id in ya.items():
        if conf not in abiertas:
            conn.execute("UPDATE alerta SET resuelto = 1 WHERE id = ?", (alerta_id,))

    puestos = 0
    for conf, s in abiertas.items():
        if conf in ya:
            continue
        # LA PREGUNTA SE REDACTA SEGÚN EL CASO. «¿La 26 se pasa a la 26?» no se
        # entiende, y lo que no se entiende no se contesta: el aviso se queda ahí y
        # enseña a no mirar los avisos, que es contra lo que está escrito medio módulo.
        pregunta = (
            f"¿La hab. {s['desde']['room_no']} sigue siendo la misma estadía el "
            f"{s['fecha']}, sin salir?"
            if s["mismo_cuarto"] else
            f"¿La hab. {s['desde']['room_no']} se pasa a la "
            f"{s['hacia']['room_no']} el {s['fecha']}?")
        conn.execute(
            """INSERT INTO alerta (tipo, referencia_texto, mensaje) VALUES (?,?,?)""",
            (TIPO_AVISO, conf,
             f"{pregunta} {s['desde']['nombre']} · confirmalo en Reservas para que el "
             f"sistema no lo cuente como una salida y una entrada."))
        puestos += 1

    _cerrar_avisos_de_viaje(conn)
    # Lo que Opera escribe por reserva y pertenece a la ESTADÍA. Ver unificar_tours.
    unificar_tours(conn)
    unificar_traslados_extra(conn)
    # Y EL ITINERARIO, que también es de la estadía y no de la reserva. Va después de los
    # tours porque el documento se pone al día con ellos. Ver itinerario_estadia.unificar:
    # la unión automática de la noche adicional dejaba dos documentos (hab. 27).
    import itinerario_estadia
    itinerario_estadia.unificar(conn)
    return puestos


def _cerrar_avisos_de_viaje(conn):
    """Al confirmar la mudanza, la habitación deja de pedir un punto de embarque.

    EL AVISO QUE NO SE PODÍA CERRAR. El día del cambio salía «Confirmar punto de salida
    de X (hab. 6)» — y no hay punto que poner, porque no sale del lodge. Recepción no
    podía quitarlo de ninguna manera, y un aviso que no se puede cerrar enseña a no
    mirar los avisos: el que sí importaba queda enterrado entre los que no.

    Se llama desde `avisar`, que corre en los cuatro caminos —confirmar, ligar, deshacer
    y cada carga de Opera—, para que la regla esté escrita una sola vez.

    AL DESHACER NO SE VUELVE A PONER DESDE AQUÍ: quien pone este aviso es el cargador, y
    lo vuelve a poner en la siguiente sincronización. Dejarlo reaparecer también desde
    acá exigiría repetir aquí la redacción exacta del mensaje, que es justo lo que se
    desalinea. Ver `loader._avisos_de_transporte`.
    """
    try:
        tramos = conn.execute(
            """SELECT t.conf_no_anterior, t.conf_no_siguiente FROM estadia_tramo t
               JOIN reserva a ON a.conf_no = t.conf_no_anterior
               JOIN reserva b ON b.conf_no = t.conf_no_siguiente
               WHERE t.estado = ?
                 AND a.res_status != 'CANCELADA'
                 AND b.res_status != 'CANCELADA'""", (CONFIRMADO,)).fetchall()
    except Exception:
        return 0

    cerrados = 0
    for t in tramos:
        # La que continúa no sale; la que viene de otra no llega.
        for conf, lado in ((str(t["conf_no_anterior"]), "salida"),
                           (str(t["conf_no_siguiente"]), "entrada")):
            cur = conn.execute(
                "UPDATE alerta SET resuelto = 1 "
                "WHERE tipo = 'TRANSPORTE_SIN_CONFIRMAR' AND resuelto = 0 "
                "AND referencia_texto = ? AND mensaje LIKE ?",
                (conf, f"%punto de {lado} de%"))
            cerrados += cur.rowcount or 0
    return cerrados


# Lo que una persona puso a mano en una fila de tour y el reporte de Opera no sabe. Al
# unir dos filas repetidas, sobrevive la que más lleve: borrar la que tiene el guía
# asignado obliga a asignarlo otra vez, y nadie se entera de que hay que hacerlo.
_TRABAJO_A_MANO = ("guia_nombre", "bote_nombre", "capitan_nombre", "ayudante_nombre",
                   "conf_entrada_sinac",
                   # El día del reporte de un tour que recepción movió de día: es la
                   # marca que impide que la siguiente carga lo devuelva al de la nota.
                   "fecha_reporte")


def _peso_de_recepcion(t):
    return (sum(1 for col in _TRABAJO_A_MANO if t.get(col))
            + (1 if t.get("pax_editado_a_mano") else 0)
            + (1 if (t.get("grupo_operativo") or "A") != "A" else 0))


def unificar_tours(conn):
    """UN TOUR POR ESTADÍA Y POR DÍA, no uno por reserva.

    LO REPORTÓ EL LODGE: después de un cambio de habitación el mismo huésped salía dos
    veces en la agenda —«Tillman/John · 22» y «Tillman/John · 03», el mismo PNC, el
    mismo día, 2 pax cada uno—. No es la pantalla pintando de más: son DOS FILAS en
    `tour_asignado`, una por reserva, y todo lo que suma las cuenta. Cuatro asientos en
    el bote, cuatro tiquetes del SINAC y dos guías para dos personas que son las mismas.

    DE DÓNDE SALEN. Al abrir la reserva nueva en Opera se copia el paquete, así que el
    reporte trae el tour en las dos mitades y `loader._guardar_tours`, que escribe por
    reserva, crea una fila por cada una. Del lado de Opera no hay nada que corregir: las
    dos reservas existen de verdad. La unión tiene que pasar de este lado.

    SE ARREGLA EN LOS DATOS Y NO EN LA AGENDA, a propósito. El mismo tour lo leen la
    agenda, transporte, los tiquetes del SINAC, el itinerario del huésped y el PDF que
    se le manda. Si cada pantalla tuviera que acordarse de agrupar por estadía, la que
    se olvidara contaría doble en silencio —y son seis sitios, y el que viene mañana—.
    Unido aquí, todas leen una sola fila sin saber que esta regla existe.

    QUÉ CUENTA COMO EL MISMO TOUR: misma fecha, mismo código, misma modalidad y mismo
    grupo operativo. La modalidad va en la llave porque un PNC privado y uno compartido
    el mismo día son DOS salidas, con su propio guía y su propio bote; el grupo va
    porque un tour partido en A y B también son dos, y unirlos dejaría a la mitad de la
    gente sin cupo.

    NO TOCA DOS FILAS DE LA MISMA RESERVA. Eso no lo trajo la mudanza y se arregla donde
    se cree; borrarlo desde aquí escondería el problema de verdad.

    Sobrevive la fila con más trabajo de recepción encima y, en empate, la de la reserva
    ancla. Lo que la que se va tenía y la que queda no, se copia antes de borrarla: una
    asignación hecha sobre la mitad equivocada no se pierde por unir las dos.
    """
    partidas = cadenas(conn)
    if not partidas:
        return 0

    borrados = 0
    for cadena in partidas:
        marcas = ",".join("?" * len(cadena))
        try:
            filas = [dict(t) for t in conn.execute(
                f"""SELECT ta.* FROM tour_asignado ta
                    JOIN reserva r ON r.conf_no = ta.conf_no
                                  AND r.res_status != 'CANCELADA'
                    WHERE ta.conf_no IN ({marcas})""", cadena).fetchall()]
        except Exception:
            return borrados          # una base sin la tabla no rompe la carga

        grupos = {}
        for t in filas:
            grupos.setdefault((t["fecha"], t["tour_codigo"],
                               int(t["es_privado"] or 0),
                               t["grupo_operativo"] or "A"), []).append(t)

        for iguales in grupos.values():
            if len(iguales) < 2 or len({str(t["conf_no"]) for t in iguales}) < 2:
                continue
            queda = max(iguales, key=lambda t: (
                _peso_de_recepcion(t),
                (t.get("origen") or "") == "MANUAL",
                str(t["conf_no"]) == cadena[0],
                -t["id"]))

            for sobra in iguales:
                if sobra["id"] == queda["id"]:
                    continue
                campos, valores = [], []
                for col in _TRABAJO_A_MANO:
                    if not queda.get(col) and sobra.get(col):
                        campos.append(f"{col} = ?")
                        valores.append(sobra[col])
                        queda[col] = sobra[col]
                # El pax corregido viaja con su marca: sin ella, la siguiente carga lo
                # devuelve a «la habitación entera» y la corrección se pierde callada.
                if not queda.get("pax_editado_a_mano") and sobra.get("pax_editado_a_mano"):
                    campos += ["pax = ?", "pax_editado_a_mano = 1"]
                    valores.append(sobra["pax"])
                    queda["pax"] = sobra["pax"]
                    queda["pax_editado_a_mano"] = 1
                if campos:
                    conn.execute(
                        f"UPDATE tour_asignado SET {', '.join(campos)} WHERE id = ?",
                        (*valores, queda["id"]))
                # Un tour partido en grupos apunta al original. Si el original es el que
                # se va, el grupo B queda colgando de una fila que ya no existe.
                conn.execute("UPDATE tour_asignado SET dividido_de_id = ? "
                             "WHERE dividido_de_id = ?", (queda["id"], sobra["id"]))
                conn.execute("DELETE FROM tour_asignado WHERE id = ?", (sobra["id"],))
                borrados += 1
    return borrados


def _tiene_tripulacion(conn, t):
    """Si alguien ya eligió quién lleva la corrida de este bote extra.

    Vive en `traslado`, y la llave de ahí lleva el NÚMERO DE CUARTO. Por eso hay que
    mirarlo antes de borrar: la fila que se va puede ser justo la que tiene el capitán.
    """
    try:
        return 1 if conn.execute(
            """SELECT 1 FROM traslado
               WHERE fecha = ? AND tipo = 'extra' AND punto = ?
                 AND IFNULL(hora, '') = ?
                 AND (capitan_nombre IS NOT NULL OR ayudante_nombre IS NOT NULL
                      OR bote_nombre IS NOT NULL OR guia_nombre IS NOT NULL)""",
            (t["fecha"], str(t["room_no"] or t["conf_no"]),
             t["hora"] or "")).fetchone() else 0
    except Exception:
        return 0


def unificar_traslados_extra(conn):
    """UN BOTE EXTRA POR ESTADÍA Y POR HORA, no uno por reserva.

    La misma forma que los tours y por la misma causa: el BT viaja en el paquete que se
    copia al abrir la reserva nueva en Opera, y `loader._guardar_traslados_extra`
    escribe por reserva desde los dos caminos de carga. Dos filas para un solo viaje.

    AQUÍ DUELE DISTINTO. Transporte arma una CORRIDA por cuarto, así que el duplicado no
    se ve como una línea repetida: salen DOS CORRIDAS —la 03 y la 22— a la misma hora
    del mismo día, cada una con su gente. Dos botes apartados y dos capitanes buscados
    para un viaje que es uno. El itinerario del huésped ya se defendía solo —junta los
    BT del día por hora— y por eso esto no se veía por el lado del papel.

    SOBREVIVE LA QUE YA TENGA TRIPULACIÓN. Quién lleva la corrida se guarda en
    `traslado` con el número de cuarto en la llave: borrar la fila de la 22 perdería el
    capitán que alguien ya eligió para «la 22 a las 14:00», sin ningún aviso, y el día
    del viaje no habría bote. Si ninguna la tiene, queda la del ancla.
    """
    partidas = cadenas(conn)
    if not partidas:
        return 0

    borrados = 0
    for cadena in partidas:
        marcas = ",".join("?" * len(cadena))
        try:
            filas = [dict(t) for t in conn.execute(
                f"""SELECT e.*, r.room_no FROM traslado_extra e
                    JOIN reserva r ON r.conf_no = e.conf_no
                                  AND r.res_status != 'CANCELADA'
                    WHERE e.conf_no IN ({marcas})""", cadena).fetchall()]
        except Exception:
            return borrados          # una base sin la tabla no rompe la carga

        grupos = {}
        for t in filas:
            grupos.setdefault((t["fecha"], t["hora"] or ""), []).append(t)

        for iguales in grupos.values():
            if len(iguales) < 2 or len({str(t["conf_no"]) for t in iguales}) < 2:
                continue
            queda = max(iguales, key=lambda t: (_tiene_tripulacion(conn, t),
                                                str(t["conf_no"]) == cadena[0],
                                                -t["id"]))
            for sobra in iguales:
                if sobra["id"] == queda["id"]:
                    continue
                # La nota es el trozo de la reserva que explica el viaje, y es lo que lee
                # quien lo coordina. Si la que queda vino sin ella, se hereda.
                if not queda.get("nota") and sobra.get("nota"):
                    conn.execute("UPDATE traslado_extra SET nota = ? WHERE id = ?",
                                 (sobra["nota"], queda["id"]))
                    queda["nota"] = sobra["nota"]
                conn.execute("DELETE FROM traslado_extra WHERE id = ?", (sobra["id"],))
                borrados += 1
    return borrados


def descartar(conn, tramo_id, usuario=None):
    """Recepción dice que no. No se vuelve a preguntar por este par."""
    conn.execute(
        """UPDATE estadia_tramo SET estado = ?, resuelto_en = datetime('now'),
           resuelto_por = ? WHERE id = ? AND estado = ?""",
        (DESCARTADO, usuario, tramo_id, PENDIENTE))
    return True


def deshacer(conn, tramo_id, usuario=None):
    """Vuelve a separarlas. Esta decisión se puede equivocar y pesa más que la de grupos.

    Queda DESCARTADO y no borrado: así el detector no la vuelve a proponer mañana, que
    sería preguntar otra vez lo que alguien ya contestó.
    """
    t = conn.execute("SELECT * FROM estadia_tramo WHERE id = ?", (tramo_id,)).fetchone()
    if not t or t["estado"] != CONFIRMADO:
        return None
    conn.execute(
        """UPDATE estadia_tramo SET estado = ?, resuelto_en = datetime('now'),
           resuelto_por = ? WHERE id = ?""", (DESCARTADO, usuario, tramo_id))
    return dict(t)
