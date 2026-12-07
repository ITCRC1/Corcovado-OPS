"""Fija las reglas de la lavandería: el plazo del mismo día, las cantidades y el enlace.

POR QUÉ ESTA SUITE. Housekeeping reemplaza un formulario de Google, y lo que justifica
el cambio no es la pantalla: son tres reglas que el formulario no podía tener.

  · Que al huésped se le DIGA si su ropa vuelve el mismo día. Era el reclamo del día
    siguiente: el formulario le preguntaba la hora de recolección y no le contestaba nada.
  · Que el enlace sepa quién es, y deje de servir cuando la reserva termina. El formulario
    le pedía nombre y habitación, y quien escribía 23 en vez de 32 no recibía su ropa.
  · Que lo que se recogió quede escrito aunque el catálogo cambie después.

Las tres son silenciosas si se rompen: nada da error, simplemente alguien se queda sin su
ropa o recibe la de otro. De ahí que estén fijadas aquí y no dependan de que alguien se
acuerde de probarlas.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
from comun import base_limpia, cargar, conexion, reserva   # noqa: E402

import housekeeping as hk                        # noqa: E402

HOY = datetime.date.today()


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def limpiar():
    """Base nueva, sin dejar la conexión abierta.

    `base_limpia()` devuelve una conexión lista para usar, y en Windows dejarla abierta
    impide borrar el archivo en la prueba siguiente: salen diecisiete PermissionError que
    no tienen nada que ver con lo que se estaba probando.
    """
    base_limpia().close()


LLEGADA = ddmmyy(HOY)
SALIDA = ddmmyy(HOY + datetime.timedelta(days=4))


# ---------------------------------------------------------------------------
# El plazo del mismo día — lo que el formulario no podía contestar
# ---------------------------------------------------------------------------

def la_hora_tope_decide_si_la_ropa_vuelve_hoy(c):
    limpiar()
    cfg = dict(hk.CONFIG_POR_DEFECTO, hora_tope_mismo_dia="09:00")
    c.igual(hk.vuelve_mismo_dia("07:30", cfg), True,
            "recogida temprano tiene que volver el mismo dia")
    c.igual(hk.vuelve_mismo_dia("09:00", cfg), True,
            "justo a la hora tope todavia alcanza")
    c.igual(hk.vuelve_mismo_dia("09:30", cfg), False,
            "media hora tarde ya no alcanza")


def sin_hora_tope_el_hotel_no_promete_nada(c):
    """None y False son cosas distintas: 'vuelve mañana' es una promesa, 'no prometemos'
    es otra. La página no debe decir la primera cuando el hotel quiso decir la segunda."""
    limpiar()
    cfg = dict(hk.CONFIG_POR_DEFECTO, hora_tope_mismo_dia="")
    c.igual(hk.vuelve_mismo_dia("07:00", cfg), None,
            "sin hora tope no se promete plazo, ni a favor ni en contra")


def la_hora_tope_tiene_que_caer_dentro_del_horario(c):
    """Una tope fuera del horario o no la alcanza nadie o la alcanzan todos: en los dos
    casos el aviso deja de significar algo, y nadie se entera de que quedó inservible."""
    limpiar()
    fallo = None
    try:
        hk.guardar_config({"abre": "07:00", "cierra": "18:00",
                           "hora_tope_mismo_dia": "05:00"})
    except ValueError as e:
        fallo = str(e)
    c.cierto(fallo, "una hora tope antes de abrir tiene que rechazarse")


def las_horas_que_se_le_ofrecen_caen_dentro_del_horario(c):
    limpiar()
    cfg = dict(hk.CONFIG_POR_DEFECTO, abre="07:00", cierra="09:00", paso_minutos=30)
    horas = hk.horas_de_recoleccion(cfg)
    c.igual(horas, ["07:00", "07:30", "08:00", "08:30", "09:00"],
            "las horas ofrecidas son las del horario de recoleccion")


# ---------------------------------------------------------------------------
# Las cantidades — lo que la cuadrícula de 1 a 6 no dejaba decir
# ---------------------------------------------------------------------------

PRENDAS = {"TSHIRT": "T-shirt", "SOCKS": "Pair of socks", "DRESS": "Dress"}


def se_puede_pedir_mas_de_seis_de_una_prenda(c):
    """El 1-6 del formulario era un tope de Google Forms, no del hotel. Una familia de
    cuatro lo pasa con la ropa interior de dos dias."""
    limpiar()
    items, problema = hk.limpiar_items(
        [{"codigo": "SOCKS", "cantidad": 14}], PRENDAS)
    c.igual(problema, None, "catorce pares de medias tienen que poder pedirse")
    c.igual(items[0]["cantidad"], 14, "y guardarse tal cual")


def una_cantidad_absurda_se_frena(c):
    """No es una regla del hotel: ataja el dedazo de quien teclea 111 en vez de 11 y deja
    a housekeeping esperando un bulto que no existe."""
    limpiar()
    cfg = dict(hk.CONFIG_POR_DEFECTO, max_por_prenda=99)
    _, problema = hk.limpiar_items([{"codigo": "TSHIRT", "cantidad": 500}], PRENDAS, cfg)
    c.cierto(problema, "una cantidad sobre el tope tiene que rechazarse")
    c.cierto(problema and "99" in problema, "y el aviso tiene que decir cual es el tope")


def las_prendas_en_cero_no_entran(c):
    """El huésped toca + y luego − hasta dejarla en cero: eso es no mandarla, no mandar
    cero. Una fila en cero deja a housekeeping contando bultos que no existen."""
    limpiar()
    items, problema = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 0}, {"codigo": "SOCKS", "cantidad": 2}],
        PRENDAS)
    c.igual(problema, None, "que una prenda quede en cero no invalida el pedido")
    c.igual([i["codigo"] for i in items], ["SOCKS"], "solo entra lo que tiene cantidad")


def un_pedido_sin_ninguna_prenda_no_entra(c):
    limpiar()
    _, problema = hk.limpiar_items([], PRENDAS)
    c.cierto(problema, "un pedido vacio tiene que rechazarse")
    _, problema = hk.limpiar_items([{"codigo": "TSHIRT", "cantidad": 0}], PRENDAS)
    c.cierto(problema, "y uno con todo en cero tambien")


def una_prenda_que_no_existe_se_ignora(c):
    """Llega de una página pública: lo que no esté en el catálogo no se guarda."""
    limpiar()
    items, problema = hk.limpiar_items(
        [{"codigo": "INVENTADA", "cantidad": 3}, {"codigo": "DRESS", "cantidad": 1}],
        PRENDAS)
    c.igual(problema, None, "una prenda inventada no tumba el pedido")
    c.igual([i["codigo"] for i in items], ["DRESS"], "pero no entra")


def el_nombre_de_la_prenda_se_copia_al_pedido(c):
    """Si housekeeping renombra 'T-shirt' mañana, el pedido de hoy tiene que seguir
    diciendo qué se recogió: es el registro de lo que se entregó, no el catálogo de hoy."""
    limpiar()
    items, _ = hk.limpiar_items([{"codigo": "TSHIRT", "cantidad": 2}], PRENDAS)
    c.igual(items[0]["nombre"], "T-shirt", "el nombre viaja con el pedido, no la llave")


# ---------------------------------------------------------------------------
# Los precios — lo que el formulario de Google no calculaba
# ---------------------------------------------------------------------------

CON_PRECIO = {
    "TSHIRT": {"nombre": "T-shirt", "precio_centavos": 250},
    "SOCKS": {"nombre": "Pair of socks", "precio_centavos": 150},
    "DRESS": {"nombre": "Dress", "precio_centavos": None},
}


def el_precio_se_escribe_como_se_escribe(c):
    """Quien carga la lista teclea 2.50, 2,50 o $2.50. Rechazarle la coma seria hacerle
    perder el tiempo con algo que se entiende perfectamente."""
    limpiar()
    c.igual(hk.centavos_de("2.50"), 250, "con punto")
    c.igual(hk.centavos_de("2,50"), 250, "con coma")
    c.igual(hk.centavos_de("$2.50"), 250, "con el simbolo pegado")
    c.igual(hk.centavos_de(" 3 "), 300, "un entero con espacios")
    c.igual(hk.centavos_de(""), None, "vacio es 'sin precio', no cero")
    c.igual(hk.centavos_de(None), None, "y nada tambien")
    c.igual(hk.centavos_de("gratis"), False, "una palabra no es un precio")
    c.igual(hk.centavos_de("-5"), False, "ni un precio negativo")


def los_centavos_no_se_pierden_al_redondear(c):
    """int(2.99*100) da 298 porque 2.99 no es exacto en binario. Ese centavo perdido
    aparece en la cuenta de un huesped."""
    limpiar()
    c.igual(hk.centavos_de("2.99"), 299, "2.99 tienen que ser 299 centavos, no 298")
    c.igual(hk.centavos_de("8.29"), 829, "y 8.29 tienen que ser 829")


def el_total_es_precio_por_cantidad(c):
    limpiar()
    items, _ = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 3}, {"codigo": "SOCKS", "cantidad": 2}],
        CON_PRECIO)
    total, completo = hk.total_de(items)
    c.igual(total, 3 * 250 + 2 * 150, "tres camisetas y dos pares de medias")
    c.igual(completo, True, "y el total esta completo")
    c.igual(hk.formato_precio(total), "$10.50", "se muestra con dos decimales")


def sumar_muchas_veces_no_arrastra_decimales(c):
    """Doce veces 2.10 en coma flotante da 25.199999999999996. En centavos, 2520."""
    limpiar()
    prendas = {"X": {"nombre": "X", "precio_centavos": 210}}
    items, _ = hk.limpiar_items([{"codigo": "X", "cantidad": 12}], prendas)
    total, _ = hk.total_de(items)
    c.igual(total, 2520, "doce por 2.10 son 25.20 exactos")
    c.igual(hk.formato_precio(total), "$25.20", "y se imprimen asi")


def una_prenda_sin_precio_deja_el_total_incompleto(c):
    """Un total al que le falta una linea no es un total: decirlo igual le daria al
    huesped un numero que no va a coincidir con su cuenta."""
    limpiar()
    items, _ = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 2}, {"codigo": "DRESS", "cantidad": 1}],
        CON_PRECIO)
    total, completo = hk.total_de(items)
    c.igual(completo, False, "con una prenda sin precio, el total esta incompleto")
    c.igual(total, 500, "y lo que se pudo sumar sigue siendo correcto")


def el_precio_viaja_copiado_en_el_pedido(c):
    """Si housekeeping sube la lista el mes que viene, el pedido de la semana pasada
    tiene que seguir diciendo lo que se cotizo. Un huesped que ve un total en su telefono
    y otro en su cuenta no vuelve a confiar en ninguno de los dos."""
    limpiar()
    items, _ = hk.limpiar_items([{"codigo": "TSHIRT", "cantidad": 1}], CON_PRECIO)
    c.igual(items[0]["precio_centavos"], 250, "el precio va con la linea del pedido")


def el_precio_lo_pone_el_catalogo_y_no_el_formulario(c):
    """La pagina del huesped es publica: si el precio viajara en la peticion, cualquiera
    podria mandarse veinte camisas a cero."""
    limpiar()
    items, _ = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 20, "precio_centavos": 0}], CON_PRECIO)
    c.igual(items[0]["precio_centavos"], 250,
            "el precio que venga en la peticion se ignora")


# ---------------------------------------------------------------------------
# El impuesto — un renglon aparte, y al centavo
# ---------------------------------------------------------------------------

CFG_13 = dict(hk.CONFIG_POR_DEFECTO, iva_porcentaje=13)


def el_iva_va_como_su_propio_renglon(c):
    """El huesped tiene que poder ver de donde sale el total: subtotal, impuesto y suma.
    Un total solo, mas alto que las prendas que eligio, parece un error de la pagina."""
    limpiar()
    items, _ = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 3}, {"codigo": "SOCKS", "cantidad": 2}],
        CON_PRECIO)
    cuenta = hk.cuenta_de(items, CFG_13)
    c.igual(cuenta["subtotal_centavos"], 1050, "tres camisetas y dos pares de medias")
    c.igual(cuenta["iva_centavos"], 137, "el 13% de 10.50 son 1.365, o sea 1.37")
    c.igual(cuenta["total_centavos"], 1187, "y el total es la suma de los dos")
    c.igual(cuenta["iva_porcentaje"], 13, "con el porcentaje escrito, para poder mostrarlo")
    c.igual(hk.formato_precio(cuenta["total_centavos"]), "$11.87", "asi se imprime")


def el_medio_centavo_de_impuesto_sube(c):
    """El round() de Python redondea al PAR: round(136.5) da 136, no 137. Un centavo de
    menos por pedido no se nota hasta que la contabilidad no cuadra a fin de mes, y
    entonces no hay como saber de donde salio."""
    limpiar()
    c.igual(hk.iva_de(1050, 13), 137, "1.365 pasan el medio y suben a 1.37")
    c.igual(hk.iva_de(1010, 13), 131, "1.313 no lo pasan y se quedan en 1.31")
    c.igual(hk.iva_de(1000, 13), 130, "y el 13% de 10.00 es exacto")
    c.igual(hk.iva_de(0, 13), 0, "sin subtotal no hay impuesto")


def el_impuesto_se_saca_una_vez_sobre_el_subtotal(c):
    """Redondeando prenda por prenda y sumando despues, doce prendas se desvian cuatro
    centavos del total que va a salir en la factura."""
    limpiar()
    prendas = {"X": {"nombre": "X", "precio_centavos": 210}}
    items, _ = hk.limpiar_items([{"codigo": "X", "cantidad": 12}], prendas)
    cuenta = hk.cuenta_de(items, CFG_13)
    c.igual(cuenta["subtotal_centavos"], 2520, "doce por 2.10 son 25.20")
    c.igual(cuenta["iva_centavos"], 328, "el 13% de 25.20 son 3.276, o sea 3.28")
    c.igual(cuenta["iva_centavos"] == 12 * hk.iva_de(210, 13), False,
            "linea por linea daria 3.24, y eso es lo que NO se hace")


def sin_iva_configurado_el_total_es_el_subtotal(c):
    """Poner el impuesto en cero tiene que dejar la cuenta como estaba antes de que
    existiera, sin un renglon de 0.00 que no dice nada."""
    limpiar()
    items, _ = hk.limpiar_items([{"codigo": "TSHIRT", "cantidad": 2}], CON_PRECIO)
    cuenta = hk.cuenta_de(items, dict(hk.CONFIG_POR_DEFECTO, iva_porcentaje=0))
    c.igual(cuenta["iva_centavos"], 0, "sin porcentaje no se suma nada")
    c.igual(cuenta["total_centavos"], cuenta["subtotal_centavos"],
            "y el total es el subtotal")


def una_prenda_sin_precio_no_da_un_total_con_impuesto(c):
    """Si falta una linea, el subtotal esta incompleto y el impuesto sobre un subtotal
    incompleto tambien lo esta. El pedido se guarda SIN cuenta y recepcion la cierra."""
    limpiar()
    items, _ = hk.limpiar_items(
        [{"codigo": "TSHIRT", "cantidad": 2}, {"codigo": "DRESS", "cantidad": 1}],
        CON_PRECIO)
    cuenta = hk.cuenta_de(items, CFG_13)
    c.igual(cuenta["completo"], False, "la cuenta queda marcada como incompleta")
    c.igual(cuenta["subtotal_centavos"], 500, "con lo que si se pudo sumar")


def el_porcentaje_se_escribe_como_se_escribe(c):
    """Se teclea 13, 13% o 13,5, y las tres se entienden. Y lo que no es un porcentaje se
    rechaza en la cara de quien lo escribio, no en silencio: guardar un 0 porque alguien
    escribio 'trece' dejaria de cobrar el impuesto sin que nadie se enterara."""
    limpiar()
    base = {"abre": "07:00", "cierra": "18:00"}

    def guardado(valor):
        return hk.guardar_config(dict(base, iva_porcentaje=valor))["iva_porcentaje"]

    c.igual(guardado("13"), 13, "el numero solo")
    c.igual(guardado("13%"), 13, "con el signo pegado")
    c.igual(guardado(13.0), 13, "un 13.0 se guarda como 13, para que diga «IVA 13%»")
    c.igual(guardado("13,5"), 13.5, "con coma decimal, que es como se escribe aca")
    c.igual(guardado(""), 0, "vacio es 'sin impuesto'")
    c.igual(guardado("13.456"), 13.46,
            "mas de dos decimales se recortan: la pagina calcula con este mismo numero")

    for malo in ("trece", "-1", "101", "nan"):
        try:
            guardado(malo)
            c.cierto(False, f"'{malo}' no deberia poder guardarse como IVA")
        except ValueError:
            c.cierto(True, f"'{malo}' se rechaza con un aviso")


# ---------------------------------------------------------------------------
# Los estados — dos pasos más que el spa, a pedido del hotel
# ---------------------------------------------------------------------------

def el_pedido_avanza_por_su_camino(c):
    limpiar()
    c.igual(hk.siguiente_estado("SOLICITADO"), "CONFIRMADO", "de solicitado se confirma")
    c.igual(hk.siguiente_estado("CONFIRMADO"), "RECOGIDO", "y luego se recoge")
    c.igual(hk.siguiente_estado("RECOGIDO"), "ENTREGADO", "y luego se entrega")
    c.igual(hk.siguiente_estado("ENTREGADO"), None, "y ahi termina")


def se_puede_deshacer_un_paso_pero_no_volver_al_principio(c):
    """Housekeeping marca 'recogido' por error y lo deshace. Lo que no puede pasar por un
    toque de mas es saltar del final al principio y borrar las horas ya anotadas."""
    limpiar()
    ok, _ = hk.puede_pasar_a("RECOGIDO", "CONFIRMADO")
    c.cierto(ok, "volver un paso atras tiene que poder hacerse")
    ok, motivo = hk.puede_pasar_a("ENTREGADO", "SOLICITADO")
    c.igual(ok, False, "del final al principio no")
    c.cierto(motivo, "y con un motivo que se pueda leer")


def un_pedido_cancelado_no_revive(c):
    limpiar()
    ok, _ = hk.puede_pasar_a("CANCELADO", "CONFIRMADO")
    c.igual(ok, False, "un pedido cancelado no vuelve a la vida solo")
    ok, _ = hk.puede_pasar_a("RECOGIDO", "CANCELADO")
    c.cierto(ok, "pero cancelar tiene que poder hacerse en cualquier momento")


# ---------------------------------------------------------------------------
# El enlace del huésped
# ---------------------------------------------------------------------------

def el_enlace_es_el_mismo_cada_vez_que_se_pide(c):
    """Si cambiara, el que recepción ya mandó por WhatsApp dejaría de servir."""
    limpiar()
    cargar([reserva("900001", "12", LLEGADA, SALIDA)])
    conn = conexion()
    try:
        uno = hk.token_de_reserva(conn, "900001")
        otro = hk.token_de_reserva(conn, "900001")
        c.igual(uno, otro, "el enlace de una reserva no puede cambiar entre visitas")
        c.cierto(uno and len(uno) >= 8, "y tiene que ser dificil de adivinar")
    finally:
        conn.close()


def el_enlace_de_una_reserva_no_abre_la_de_otra(c):
    limpiar()
    cargar([reserva("900001", "12", LLEGADA, SALIDA),
            reserva("900002", "13", LLEGADA, SALIDA)])
    conn = conexion()
    try:
        token1 = hk.token_de_reserva(conn, "900001")
        c.igual(hk.reserva_de_token(conn, "900002", token1), None,
                "el codigo de una habitacion no puede abrir la de al lado")
        buena = hk.reserva_de_token(conn, "900001", token1)
        c.cierto(buena and buena["room_no"] == "12", "y el propio si abre la suya")
    finally:
        conn.close()


def un_codigo_inventado_no_abre_nada(c):
    limpiar()
    cargar([reserva("900001", "12", LLEGADA, SALIDA)])
    conn = conexion()
    try:
        hk.token_de_reserva(conn, "900001")
        c.igual(hk.reserva_de_token(conn, "900001", "inventado"), None,
                "un codigo que no coincide no abre la pagina")
        c.igual(hk.reserva_de_token(conn, "900001", ""), None,
                "y uno vacio tampoco")
    finally:
        conn.close()


def el_enlace_deja_de_servir_si_la_reserva_se_cancela(c):
    """Era la otra mitad del problema del formulario de Google: servía para siempre."""
    limpiar()
    cargar([reserva("900001", "12", LLEGADA, SALIDA)])
    conn = conexion()
    try:
        token = hk.token_de_reserva(conn, "900001")
        c.cierto(hk.reserva_de_token(conn, "900001", token), "mientras vive, abre")
        conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = ?",
                     ("900001",))
        conn.commit()
        c.igual(hk.reserva_de_token(conn, "900001", token), None,
                "cancelada la reserva, el enlace deja de abrir")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El catálogo de prendas
# ---------------------------------------------------------------------------

def el_catalogo_arranca_con_las_prendas_del_formulario(c):
    """Las ocho del formulario de Google, para no tener que escribirlas a mano."""
    limpiar()
    conn = conexion()
    try:
        filas = conn.execute(
            "SELECT codigo, nombre_en FROM hk_prenda WHERE activo = 1 ORDER BY orden"
        ).fetchall()
        nombres = [f["nombre_en"] for f in filas]
        c.igual(len(filas), 8, "tienen que sembrarse las ocho prendas del formulario")
        c.cierto("Long sleeve shirts" in nombres,
                 "y sin heredar la errata 'slevee' del original")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El enlace UNICO — uno para todo el hotel
# ---------------------------------------------------------------------------

def el_enlace_general_es_uno_solo_y_estable(c):
    """Se manda una vez y tiene que seguir sirviendo. Si cambiara solo, el que ya se
    pego en el grupo de WhatsApp dejaria de abrir sin que nadie lo pidiera."""
    limpiar()
    t1 = hk.token_general()
    t2 = hk.token_general()
    c.igual(t1, t2, "pedirlo dos veces da el mismo")
    c.cierto(len(t1) >= 10, "y es lo bastante largo para no adivinarse")
    c.igual(hk.token_general_valido(t1), True, "el bueno abre")
    c.igual(hk.token_general_valido("inventado"), False, "uno inventado no")
    c.igual(hk.token_general_valido(""), False, "y vacio tampoco")


def guardar_el_horario_no_borra_el_enlace_general(c):
    """La configuracion se reescribe entera al guardar el horario. Sin cuidado, eso
    borraba el enlace y todos los que ya se mandaron dejaban de abrir."""
    limpiar()
    antes = hk.token_general()
    hk.guardar_config({"abre": "06:00", "cierra": "20:00", "paso_minutos": 15})
    c.igual(hk.token_general(), antes, "el enlace sobrevive a guardar el horario")
    c.igual(hk.cargar_config()["abre"], "06:00", "y el horario si se guardo")


def cambiar_el_enlace_general_invalida_el_anterior(c):
    """Es el punto de poder cambiarlo: sirve cuando el enlace se filtro fuera del
    hotel, y para eso el viejo TIENE que dejar de abrir."""
    limpiar()
    viejo = hk.token_general()
    nuevo = hk.rehacer_token_general()
    c.cierto(nuevo != viejo, "sale uno distinto")
    c.igual(hk.token_general_valido(viejo), False, "y el anterior deja de abrir")
    c.igual(hk.token_general_valido(nuevo), True, "el nuevo abre")


def el_enlace_trae_su_QR_y_los_dos_apuntan_al_mismo_sitio(c):
    """LO PIDIO EL LODGE: «generar un codigo QR para el link de lavanderia, y evitar
    enviar el link y que accedan por QR, mas facil».

    EL QR Y EL TEXTO SALEN DE LA MISMA RESPUESTA, a proposito. Con dos llamadas, cambiar
    el enlace podria dejar el QR dibujando el anterior — y un QR que abre un enlace muerto
    es PEOR que no tenerlo, porque parece que funciona: el huesped escanea, no le abre
    nada, y lo que piensa es que el hotel no sirve, no que el codigo esta viejo.

    Se comprueba QUE LLEVA DENTRO y no que el campo exista: un QR vacio, o con otra
    direccion, pasaria cualquier prueba que solo mire la clave.
    """
    limpiar()
    import base64

    import main
    import qr_huesped as qrh

    usuario = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
               "permisos_json": None}
    d = main.enlaces_hk(user=usuario)
    c.cierto(d.get("ruta_general"), "sigue dando el enlace en texto")
    c.cierto((d.get("qr") or "").startswith("data:image/png;base64,"),
             "y ahora tambien el QR, listo para pintarlo y descargarlo")

    crudo = base64.b64decode(d["qr"].split(",", 1)[1])
    c.cierto(len(crudo) > 200, "no es una imagen vacia")
    c.igual(crudo[:8], b"\x89PNG\r\n\x1a\n", "es un PNG de verdad")

    # Se vuelve a generar desde la URL que la respuesta dice, y tiene que salir el MISMO
    # PNG: si el QR apuntara a otra cosa —a la raiz del sitio, a un enlace viejo— los
    # bytes no coincidirian.
    esperado = qrh.generar_qr_png((d["base_url"] or "") + d["ruta_general"], 8).getvalue()
    c.igual(crudo, esperado, "el QR lleva dentro exactamente el enlace que se enseña")

    # Y AL CAMBIAR EL ENLACE, CAMBIA EL QR. Es la mitad que importa: el boton de «cambiar
    # el enlace» existe para cuando se filtro fuera del hotel, y un QR impreso que
    # siguiera abriendo el viejo dejaria la puerta abierta igual.
    hk.rehacer_token_general()
    d2 = main.enlaces_hk(user=usuario)
    c.cierto(d2["ruta_general"] != d["ruta_general"], "el enlace cambio")
    c.cierto(d2["qr"] != d["qr"], "y el QR con el")


def la_pantalla_ensena_el_QR_y_lo_deja_imprimir(c):
    """De poco sirve el QR en la respuesta si la pantalla no lo pinta. Y lo que el lodge
    va a hacer con el es IMPRIMIRLO para dejarlo en el cuarto: un PNG a tamaño de
    pantalla pegado en un papel se escanea mal, asi que la hoja fija el tamaño en
    milimetros."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    i = pantalla.find("async function mostrarEnlacesHk(")
    c.cierto(i > 0, "existe la ventana del enlace de lavanderia")
    fn = pantalla[i:pantalla.find("\n// ----------", i + 1)]
    # Se comprueba el CONDICIONAL y no solo que el texto «${d.qr}» aparezca: apagando el
    # bloque entero —poniendo false en la condicion— la cadena seguiria estando en el
    # archivo y la prueba pasaria con el QR sin dibujarse. Lo destapo deshaciendo el
    # cambio a mano: nadie caia.
    c.cierto("${d.qr ?" in fn, "el bloque del QR se dibuja cuando el servidor lo manda")
    c.cierto('src="${d.qr}"' in fn, "y pinta la imagen que manda el servidor")
    c.cierto('download="QR_lavanderia.png"' in fn, "y lo deja descargar")
    c.cierto("imprimirQrHk()" in fn, "y lo deja imprimir")

    j = pantalla.find("function imprimirQrHk(")
    c.cierto(j > 0, "existe la hoja para imprimir")
    hoja = pantalla[j:pantalla.find("\nasync function ", j + 1)]
    c.cierto("mm" in hoja and "width: 70mm" in hoja,
             "con el tamaño del codigo fijado en milimetros, no en pixeles")
    c.cierto("v.print()" in hoja, "y manda a imprimir")


def la_habitacion_escrita_se_empareja_con_la_reserva(c):
    """El huesped escribe '07' o '7' y en el PMS puede estar de las dos formas."""
    limpiar()
    cargar([reserva("880001", "07", LLEGADA, SALIDA)])
    conn = conexion()
    for escrito in ("07", "7", " 7 "):
        r, motivo = hk.buscar_reserva(conn, "Huesped 880001", escrito)
        c.igual(r["conf_no"] if r else None, "880001",
                f"escribiendo «{escrito}» se encuentra la reserva")
    conn.close()


def la_habitacion_no_devuelve_a_quien_ya_se_fue(c):
    """EL FALLO QUE HUBO. La misma habitacion la ocupa gente distinta cada pocos dias.

    Buscando solo por numero salia cualquier reserva que ese cuarto hubiera tenido
    alguna vez, y la ropa quedaba a nombre de alguien que se fue hace un mes. Ya le
    habia pasado a la hoja del dia —65 de 66 restricciones de cocina eran de reservas
    de enero, marzo y mayo— y esta busqueda lo repitio.
    """
    limpiar()
    viejo = HOY - datetime.timedelta(days=40)
    futuro = HOY + datetime.timedelta(days=30)
    cargar([
        # Mismo cuarto, tres reservas: una que ya termino, una que esta AHORA y una que
        # llega el mes que viene.
        reserva("990001", "12", ddmmyy(viejo), ddmmyy(viejo + datetime.timedelta(days=4))),
        reserva("990002", "12", LLEGADA, SALIDA),
        reserva("990003", "12", ddmmyy(futuro), ddmmyy(futuro + datetime.timedelta(days=3))),
    ])
    conn = conexion()
    r, motivo = hk.buscar_reserva(conn, "", "12")
    c.igual(r["conf_no"] if r else None, "990002",
            "devuelve la reserva que esta en casa HOY")

    # Y para una recoleccion de manana, la misma: la estadia la cubre.
    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    r2, _ = hk.buscar_reserva(conn, "", "12", manana)
    c.igual(r2["conf_no"] if r2 else None, "990002",
            "y para manana tambien, porque la estadia llega")

    # En una fecha en la que no hay nadie en ese cuarto, no se inventa un dueno.
    entre = (HOY + datetime.timedelta(days=20)).isoformat()
    r3, m3 = hk.buscar_reserva(conn, "", "12", entre)
    c.igual(r3, None, "en un dia sin nadie en ese cuarto no devuelve a nadie")
    c.cierto(m3 and "12" in m3, "y dice que no hay nadie en esa habitacion ese dia")
    conn.close()


def una_habitacion_que_no_existe_no_pierde_el_pedido(c):
    """Quien escribia 23 en vez de 32 en el formulario de Google no recibia su ropa y
    nadie se enteraba. Aqui no se encuentra la reserva, pero se DICE por que, y el
    pedido se guarda igual con lo que la persona escribio."""
    limpiar()
    cargar([reserva("880002", "07", LLEGADA, SALIDA)])
    conn = conexion()
    r, motivo = hk.buscar_reserva(conn, "Quien sea", "99")
    c.igual(r, None, "no se inventa una reserva")
    c.cierto(motivo and "99" in motivo, "y se dice cual habitacion no aparecio")
    r2, m2 = hk.buscar_reserva(conn, "Quien sea", "")
    c.igual(r2, None, "sin habitacion tampoco")
    c.cierto(m2, "y tambien se dice por que")
    conn.close()


# ---------------------------------------------------------------------------
# Que el enlace no se pueda PERDER
# ---------------------------------------------------------------------------
# Lo reporto el lodge con una foto del telefono de un huesped: el enlace de lavanderia
# contestaba {"detail":"Enlace no vÃ¡lido"}. El codigo del enlace vive en un archivo JSON,
# y `open(ruta,"w")` VACIA el archivo antes de escribir la primera letra: si el proceso
# se muere en ese hueco —un despliegue corta el contenedor cuando quiere— queda un
# archivo de cero bytes. Nadie se entera: el que lo lee se queda con los valores por
# defecto y sigue.
#
# Lo que volvio la perdida definitiva fue la linea de al lado: la primera persona que
# abrio la pantalla acuño un codigo NUEVO encima. Los QR pegados en los cuartos y lo
# mandado por WhatsApp dejaron de abrir para siempre.

def _olvidar_el_enlace():
    """Borra el archivo de configuracion Y su copia, para partir de cero de verdad."""
    import config_archivo
    for ruta in (hk.CONFIG_PATH, hk.CONFIG_PATH + ".bak"):
        if os.path.exists(ruta):
            os.remove(ruta)
    return config_archivo


def _romper_el_archivo(contenido=""):
    with open(hk.CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(contenido)


def un_archivo_a_medias_no_se_lleva_el_enlace(c):
    """Lo que paso en el lodge. El archivo queda vacio o cortado, y el enlace tiene que
    seguir abriendo: se lee la copia del guardado anterior."""
    limpiar()
    _olvidar_el_enlace()
    token = hk.token_general()
    # Guardar el horario: el segundo guardado es el que deja copia del primero, y asi es
    # como esta el archivo en el lodge —el enlace se acuña una vez y encima se guarda el
    # horario—. En el primer guardado no hay copia todavia, y ahi lo que protege es que
    # ya no se escribe encima del archivo: se escribe aparte y se mueve.
    hk.guardar_config({"abre": "07:00", "cierra": "18:00"})

    _romper_el_archivo("")                      # cero bytes, como tras un corte
    c.igual(hk.token_general_valido(token), True,
            "con el archivo vacio el enlace sigue abriendo")

    _romper_el_archivo('{"token_general": "stH')  # JSON cortado por la mitad
    c.igual(hk.token_general_valido(token), True,
            "y con el JSON cortado por la mitad, tambien")
    c.igual(hk.token_general(), token, "es el MISMO, no uno nuevo")


def con_el_archivo_roto_no_se_acuna_un_enlace_nuevo_encima(c):
    """LA LINEA QUE CONVIRTIO UN ENLACE ROTO EN UN ENLACE PERDIDO.

    Sin copia que leer, lo correcto NO es generar otro: un enlace que hoy no abre se
    puede devolver pegando el que ya circula; uno que se piso, no vuelve. Asi que con el
    archivo ilegible se devuelve None y no se escribe nada.
    """
    limpiar()
    _olvidar_el_enlace()
    _romper_el_archivo("{roto")                 # hay archivo, y no se entiende

    c.igual(hk.token_general(), None,
            "con el archivo ilegible no se inventa un codigo")
    with open(hk.CONFIG_PATH, encoding="utf-8") as f:
        c.igual(f.read(), "{roto", "y NO se escribe encima: lo roto se deja como esta")
    c.igual(os.path.exists(hk.CONFIG_PATH + ".bak"), False,
            "tampoco se guarda una copia de lo roto, que taparia la buena")


def guardar_a_medias_deja_el_archivo_anterior_entero(c):
    """La otra mitad: que el hueco no exista. Se escribe aparte y se mueve encima, asi
    que en el disco hay o el viejo entero o el nuevo entero, nunca medio.

    SE MIRA EL ARCHIVO EN CRUDO, no lo que devuelve cargar_config(). Mirando el valor
    se mide la copia de respaldo y no la escritura: dejando el `open(ruta,"w")` de antes
    —el bug original, tal cual— el archivo quedaba cortado por la mitad y la prueba
    pasaba igual, porque el valor se leia de la copia. Lo destapo deshaciendo el cambio
    a mano. Dos defensas distintas necesitan dos pruebas distintas.
    """
    import json
    limpiar()
    config_archivo = _olvidar_el_enlace()
    token = hk.token_general()
    hk.guardar_config({"abre": "07:00", "cierra": "18:00"})

    original = config_archivo.json.dump

    def dump_que_muere(datos, f, **kw):
        f.write('{"token_general": "a')          # alcanza a escribir un pedazo
        raise KeyboardInterrupt("aqui se apago el contenedor")

    config_archivo.json.dump = dump_que_muere
    try:
        hk.guardar_config({"abre": "06:00", "cierra": "20:00"})
    except KeyboardInterrupt:
        pass
    finally:
        config_archivo.json.dump = original

    # El archivo mismo, sin pasar por la copia: tiene que seguir siendo un JSON entero.
    with open(hk.CONFIG_PATH, encoding="utf-8") as f:
        crudo = f.read()
    try:
        en_disco = json.loads(crudo)
    except ValueError:
        en_disco = None
    c.cierto(en_disco is not None,
             "el archivo no queda cortado: se escribe aparte y se mueve encima")
    c.igual((en_disco or {}).get("token_general"), token,
            "con el enlace de antes adentro")
    c.igual((en_disco or {}).get("abre"), "07:00",
            "y el horario anterior, entero: o el viejo o el nuevo, nunca medio")

    c.igual(hk.token_general(crear=False), token,
            "el corte no se lleva el enlace")
    c.igual(hk.cargar_config()["abre"], "07:00",
            "ni deja el horario a medias")


def se_puede_devolver_un_enlace_que_ya_se_habia_mandado(c):
    """Generar otro NO alcanza cuando ya hay QR impresos y pegados en los cuartos y
    mensajes mandados a huespedes que estan en casa. Lo que hace falta es poder poner de
    vuelta el que la gente ya tiene — y se pega la direccion entera, que es lo que
    recepcion tiene a mano."""
    limpiar()
    _olvidar_el_enlace()
    viejo = hk.token_general()
    hk.rehacer_token_general()
    c.igual(hk.token_general_valido(viejo), False, "el de antes dejo de abrir")

    hk.poner_token_general(
        f"https://cwl-ops.up.railway.app/housekeeping/general/{viejo}")
    c.igual(hk.token_general_valido(viejo), True,
            "pegando la direccion entera, vuelve a abrir")

    # Tambien el codigo suelto, y con la barra final o con parametros pegados detras,
    # que es como queda al copiarlo de un navegador.
    hk.rehacer_token_general()
    hk.poner_token_general(f"  /housekeeping/general/{viejo}/?idioma=en  ")
    c.igual(hk.token_general_valido(viejo), True,
            "con barra final y parametros detras, igual")

    for basura in ("", "no es un enlace", "https://ejemplo.com/", "corto"):
        fallo = None
        try:
            hk.poner_token_general(basura)
        except ValueError as e:
            fallo = str(e)
        c.cierto(fallo, f"«{basura}» no se acepta como enlace")
    c.igual(hk.token_general_valido(viejo), True,
            "y la basura no toco el que estaba puesto")


def sin_codigo_la_pantalla_no_ensena_un_enlace_roto(c):
    """Sin codigo que leer, la respuesta no puede traer «.../general/None»: alguien lo
    mandaria por WhatsApp. Se dice que no hay, para que la pantalla ofrezca devolver el
    que ya circula en vez de generar otro — que mataria los QR impresos."""
    limpiar()
    _olvidar_el_enlace()
    _romper_el_archivo("{roto")
    import main
    usuario = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
               "permisos_json": None}
    d = main.enlaces_hk(user=usuario)
    c.igual(d["sin_codigo"], True, "la respuesta dice que no hay codigo")
    c.igual(d["ruta_general"], "", "y no arma ningun enlace")
    c.igual(d["qr"], "", "ni un QR que abriria a ninguna parte")
    c.cierto("None" not in str(d), "la palabra «None» no viaja a la pantalla")


def el_enlace_que_no_abre_le_contesta_al_huesped_una_pagina(c):
    """LO QUE VEIA EL HUESPED: {"detail":"Enlace no vÃ¡lido"} en la pantalla del telefono.

    Dos cosas mal en una linea. Es la respuesta de una API y no una pagina —ni el huesped
    ni recepcion saben que hacer con ella— y los acentos salen rotos, porque FastAPI manda
    `application/json` sin decir en que codificacion y el telefono lee los bytes UTF-8
    como latin-1.

    Las direcciones de `/api/` siguen dando JSON: esas las lee la pantalla, no una persona.
    """
    import asyncio
    import main
    from starlette.exceptions import HTTPException as HTTPBase

    # Se pide EL QUE LA APP TIENE REGISTRADO, no la funcion por su nombre: si la linea
    # que la engancha se cae, aqui sigue habiendo un manejador —el que trae FastAPI— y
    # lo que falla es lo de abajo, que es lo que el huesped ve.
    manejador = main.app.exception_handlers.get(HTTPBase)
    c.cierto(manejador, "la app tiene un manejador para estos errores")

    class _Pedido:
        def __init__(self, ruta):
            self.url = type("u", (), {"path": ruta})()

    publica = asyncio.run(manejador(_Pedido("/housekeeping/general/loquesea"),
                                    HTTPBase(status_code=404, detail="Enlace no válido")))
    cuerpo = bytes(publica.body).decode("utf-8")
    c.igual(publica.status_code, 404, "sigue siendo un 404")
    c.cierto("text/html" in publica.headers.get("content-type", ""),
             "pero le llega una pagina, no un JSON")
    c.cierto("charset=utf-8" in publica.headers.get("content-type", ""),
             "con la codificacion dicha, que es lo que rompia los acentos")
    c.cierto('<meta charset="utf-8">' in cuerpo, "y escrita tambien en la pagina")
    c.cierto("recepción" in cuerpo, "le dice que hacer: pedirle el enlace a recepcion")
    c.cierto("front desk" in cuerpo, "y en ingles, que es como abre la pagina del huesped")
    c.cierto("detail" not in cuerpo, "sin el JSON crudo por ningun lado")

    api = asyncio.run(manejador(_Pedido("/api/housekeeping/enlaces"),
                                HTTPBase(status_code=404, detail="Enlace no válido")))
    c.cierto("application/json" in api.headers.get("content-type", ""),
             "lo de /api/ sigue siendo JSON: eso lo lee la pantalla")


def devolver_el_enlace_esta_a_mano_en_la_pantalla(c):
    """Que `poner_token_general` funcione no sirve de nada si no hay desde donde usarla:
    el lodge no entra por la API. El camino entero —boton, direccion y endpoint— tiene
    que existir y estar enganchado, y el aviso de «no hay enlace» tiene que ofrecer
    DEVOLVER antes que GENERAR: generar mata los QR impresos."""
    import re
    import main
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    i = pantalla.find("async function restaurarEnlaceGeneralHk(")
    c.cierto(i > 0, "la pantalla tiene la funcion que lo manda")
    fn = pantalla[i:pantalla.find("\nasync function ", i + 1)]

    j = pantalla.find("async function mostrarEnlacesHk(")
    ventana = pantalla[j:pantalla.find("\n// ----------", j + 1)]

    # SE SACAN LOS DOS EXTREMOS DEL CODIGO Y SE COMPARAN, en vez de escribirlos aqui a
    # mano: si alguien cambia uno solo —la direccion o el id del campo— escribirlos aqui
    # dejaria pasar el desajuste, que es justo lo que rompe el boton sin dar error.
    m = re.search(r"\$\{API\}(/api/[A-Za-z0-9/_-]+)", fn)
    c.cierto(m, "la funcion llama a una direccion del servidor")
    rutas = {getattr(r, "path", "") for r in main.app.routes}
    c.cierto(m and m.group(1) in rutas,
             f"y el servidor atiende esa misma direccion ({m.group(1) if m else '?'})")

    # Y NO PUEDE SER LA MISMA QUE «Cambiar el enlace»: son lo contrario. Enganchar
    # «Devolverlo» a rehacer generaria uno nuevo —matando los QR impresos— con un
    # mensaje diciendo que el de antes volvio a servir. Nada daria error.
    i2 = pantalla.find("async function rehacerEnlaceGeneralHk(")
    fn2 = pantalla[i2:pantalla.find("\n}\n", i2)]
    m2 = re.search(r"\$\{API\}(/api/[A-Za-z0-9/_-]+)", fn2)
    c.cierto(m and m2 and m.group(1) != m2.group(1),
             "y no es la direccion de «Cambiar el enlace», que hace lo contrario")

    campo = re.search(r'getElementById\("([^"]+)"\)', fn)
    c.cierto(campo, "la funcion lee un campo de la ventana")
    c.cierto(campo and f'id="{campo.group(1)}"' in ventana,
             "y ese campo existe en la ventana con ese mismo id")

    c.cierto("mostrarEnlacesHk()" in fn, "y vuelve a dibujar la ventana con el resultado")
    c.cierto("restaurarEnlaceGeneralHk()" in ventana, "hay un boton que la llama")
    # EL AVISO EN LUGAR DEL ENLACE. Sin el condicional, la ventana pintaria
    # «…/housekeeping/general/» sin codigo y alguien lo mandaria.
    c.cierto("${d.sin_codigo ?" in ventana,
             "y cuando no hay codigo se avisa en vez de ensenar un enlace a medias")


PRUEBAS = [
    la_hora_tope_decide_si_la_ropa_vuelve_hoy,
    sin_hora_tope_el_hotel_no_promete_nada,
    la_hora_tope_tiene_que_caer_dentro_del_horario,
    las_horas_que_se_le_ofrecen_caen_dentro_del_horario,
    se_puede_pedir_mas_de_seis_de_una_prenda,
    una_cantidad_absurda_se_frena,
    las_prendas_en_cero_no_entran,
    un_pedido_sin_ninguna_prenda_no_entra,
    una_prenda_que_no_existe_se_ignora,
    el_nombre_de_la_prenda_se_copia_al_pedido,
    el_precio_se_escribe_como_se_escribe,
    los_centavos_no_se_pierden_al_redondear,
    el_total_es_precio_por_cantidad,
    sumar_muchas_veces_no_arrastra_decimales,
    una_prenda_sin_precio_deja_el_total_incompleto,
    el_precio_viaja_copiado_en_el_pedido,
    el_precio_lo_pone_el_catalogo_y_no_el_formulario,
    el_iva_va_como_su_propio_renglon,
    el_medio_centavo_de_impuesto_sube,
    el_impuesto_se_saca_una_vez_sobre_el_subtotal,
    sin_iva_configurado_el_total_es_el_subtotal,
    una_prenda_sin_precio_no_da_un_total_con_impuesto,
    el_porcentaje_se_escribe_como_se_escribe,
    el_pedido_avanza_por_su_camino,
    se_puede_deshacer_un_paso_pero_no_volver_al_principio,
    un_pedido_cancelado_no_revive,
    el_enlace_es_el_mismo_cada_vez_que_se_pide,
    el_enlace_de_una_reserva_no_abre_la_de_otra,
    un_codigo_inventado_no_abre_nada,
    el_enlace_deja_de_servir_si_la_reserva_se_cancela,
    el_catalogo_arranca_con_las_prendas_del_formulario,
    el_enlace_general_es_uno_solo_y_estable,
    guardar_el_horario_no_borra_el_enlace_general,
    cambiar_el_enlace_general_invalida_el_anterior,
    el_enlace_trae_su_QR_y_los_dos_apuntan_al_mismo_sitio,
    la_pantalla_ensena_el_QR_y_lo_deja_imprimir,
    la_habitacion_escrita_se_empareja_con_la_reserva,
    la_habitacion_no_devuelve_a_quien_ya_se_fue,
    una_habitacion_que_no_existe_no_pierde_el_pedido,

    un_archivo_a_medias_no_se_lleva_el_enlace,
    con_el_archivo_roto_no_se_acuna_un_enlace_nuevo_encima,
    guardar_a_medias_deja_el_archivo_anterior_entero,
    se_puede_devolver_un_enlace_que_ya_se_habia_mandado,
    sin_codigo_la_pantalla_no_ensena_un_enlace_roto,
    el_enlace_que_no_abre_le_contesta_al_huesped_una_pagina,
    devolver_el_enlace_esta_a_mano_en_la_pantalla,
]


if __name__ == "__main__":
    sys.exit(comun.correr("housekeeping", PRUEBAS))
