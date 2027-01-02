"""Una estadia repartida en dos reservas: el huesped se muda de cuarto a mitad del viaje.

EL CASO. Dos noches en la 6 y dos en la 8. Opera lo manda como un check-out y un
check-in con dos numeros de reserva distintos. Para la operacion del lodge es UNA
estadia con un cambio de habitacion en medio.

Y EL MISMO CASO SIN MUDANZA: LA NOCHE ADICIONAL. El paquete del 9 al 12 y una noche
suelta del 8 al 9, en la misma habitacion. Tambien son dos reservas y una sola estadia.
Lo reporto el lodge: «en la previsualizacion de manana observo la habitacion 26 esta
entrando y saliendo, pero lo real es que ingreso hoy». Aqui habia una regla que
descartaba ese par a proposito —«mismo cuarto no es una mudanza»—: era cierto y daba
igual, porque estas preguntas no deciden si se MUEVE, deciden si SE VA.

QUE COSTABA NO SABERLO. Todo esto estaba medido sobre el codigo antes de tocarlo, y es
lo que esta suite existe para que no vuelva:

  · Transporte apartaba un cupo de bote para una salida que no ocurre y otro para una
    entrada que tampoco. Eso es plata y es un asiento que alguien mas necesitaba.
  · El comedor daba una SEGUNDA cena de bienvenida y reiniciaba la rotacion Terra
    Kitchen / Bar el Bosque: el huesped podia cenar en Terra la noche 1 y la 3 de una
    misma estadia.
  · El huesped recibia DOS itinerarios, y el primero cerraba con «departure, boat to
    Sierpe» el dia del cambio. Es lo que el huesped lee, y es falso.
  · Se le volvia a pedir el pasaporte que ya habia dado.

LAS DOS MITADES, y las dos tienen que funcionar:

  · PACTADO DE ANTES: la reserva ya viene partida. Hay dias para detectarlo y
    preguntarlo, y por eso se pregunta en vez de aplicarlo solo —dos familias con el
    mismo apellido, una que sale de la 6 el dia que la otra entra a la 8, quedarian
    unidas y un huesped recibiria el itinerario del otro.
  · POR UN DANO, EL MISMO DIA: se rompe algo en la 6 y hay que mover al huesped ya. No
    hay nada que detectar. Lo dice una persona y el sistema tiene que poder arreglar un
    itinerario que QUIZA YA SE MANDO. Por eso `ligar()` no es un complemento del
    detector: es la otra mitad, y aqui se prueba igual de a fondo.

LO QUE ESTO **NO** CAMBIA: HOUSEKEEPING. La 6 hay que limpiarla y la 8 hay que
prepararla; eso si son dos cosas de verdad. Hay una prueba que lo fija, porque el error
facil es que «es una sola estadia» termine queriendo decir «es uno solo de todo».
"""
import contextlib
import datetime
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402
from comun import cargar, reserva  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOY = datetime.date.today()

# Los numeros de reserva son de seis cifras a proposito: la deteccion por nota busca el
# numero de la OTRA reserva dentro del texto, y con numeros cortos no habria nada que
# encontrar —ni se parecerian a los que manda Opera de verdad.
A = "770001"   # la que termina: hab. 6
B = "770002"   # la que sigue:   hab. 8


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _fuente():
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        return f.read()


def _pantalla():
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        return f.read()


def _mudanza(dia_del_cambio=0, nombre="Smith, John", pax=2, **extra):
    """Las DOS reservas del caso: sale de la 6 el dia que entra a la 8.

    `dia_del_cambio` cuenta desde hoy, para poder correr el caso al pasado o al futuro
    sin reescribir las fechas a mano.
    """
    cambio = HOY + datetime.timedelta(days=dia_del_cambio)
    a = reserva(A, "06", ddmmyy(cambio - datetime.timedelta(days=2)), ddmmyy(cambio),
                estado="EN CASA", adl=pax, nombre_principal=nombre, **extra)
    b = reserva(B, "08", ddmmyy(cambio), ddmmyy(cambio + datetime.timedelta(days=2)),
                estado="POR INGRESAR", adl=pax, nombre_principal=nombre)
    return [a, b]


def _noche_adicional(dia_del_empalme=0, nombre="Haas/Joanne", pax=2, **extra):
    """EL OTRO CASO: la misma gente, el mismo cuarto, dos reservas.

    Es el de la hab. 26 que reporto el lodge: una noche suelta pegada por delante del
    paquete. El huesped no se muda a ningun lado — y tampoco se va.
    """
    empalme = HOY + datetime.timedelta(days=dia_del_empalme)
    a = reserva(A, "26", ddmmyy(empalme - datetime.timedelta(days=1)), ddmmyy(empalme),
                estado="EN CASA", adl=pax, nombre_principal=nombre, **extra)
    b = reserva(B, "26", ddmmyy(empalme), ddmmyy(empalme + datetime.timedelta(days=3)),
                estado="POR INGRESAR", adl=pax, nombre_principal=nombre)
    return [a, b]


def _confirmar(conn):
    """Las dos reservas pasan a ser una estadia. Devuelve el id del tramo.

    Llama a `avisar` igual que el endpoint, y no solo a `confirmar`: una prueba que hace
    la mitad del camino real comprueba la mitad de lo que cree. Ya paso aqui — sin esta
    linea, los avisos que se cierran al confirmar salian sin cerrar.
    """
    import estadias as est
    pend = est.pendientes(conn)
    if not pend:
        return None
    est.confirmar(conn, pend[0]["id"], "pruebas")
    est.avisar(conn)
    conn.commit()
    return pend[0]["id"]


@contextlib.contextmanager
def _base(lote=None, confirmado=False):
    """Base limpia, el lote cargado por el camino REAL, y la conexion siempre cerrada.

    Se cierra en un `finally` y no al salir de la funcion porque en Windows una conexion
    que quede abierta impide borrar el archivo de la base, y entonces la prueba SIGUIENTE
    muere con un PermissionError que no dice nada de lo que se estaba probando. Ya paso
    una vez y se perdio media hora buscando una regresion que no existia.

    El lote entra por `cargar()`, que es el camino de verdad —importer y loader—, no un
    INSERT a mano: lo que hay que fijar incluye que el detector este ENGANCHADO ahi.
    """
    conn = comun.base_limpia()
    try:
        if lote:
            cargar(lote)
        if confirmado:
            _confirmar(conn)
        yield conn
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Que el sistema SOSPECHE: las dos senales
# ---------------------------------------------------------------------------

def uno_sale_y_otro_entra_con_el_mismo_nombre(c):
    """La senal que no escribio nadie. Es la que cubre el caso normal: la reserva viene
    partida desde Opera y en ningun lado dice que es la misma persona."""
    import estadias as est
    with _base(_mudanza()) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "queda UNA pregunta por contestar")
        if pend:
            t = pend[0]
            c.igual(t["desde"]["conf_no"], A, "la que DEJA el cuarto es la que sale")
            c.igual(t["hacia"]["conf_no"], B, "la que SIGUE es la que entra")
            c.igual(t["desde"]["room_no"], "06", "y se dice de que cuarto")
            c.igual(t["hacia"]["room_no"], "08", "y a cual")
            c.igual(t["confianza"], "ALTA", "mismo nombre y mismo pax: muy probable")
            c.igual(t["fecha"], ddmmyy(HOY),
                    "la fecha del cambio es la LLEGADA de la que sigue: la noche que el "
                    "huesped duerme en el cuarto nuevo")
            c.igual(t["motivo"], "nombre_y_fechas",
                    "y se dice de donde salio la sospecha")


def la_noche_adicional_en_el_mismo_cuarto_si_se_pregunta(c):
    """LO REPORTO EL LODGE, con la previsualizacion del 9 de diciembre delante: «la
    habitacion 26 esta entrando y saliendo, pero lo real es que ingreso hoy».

    Eran dos reservas de Joanne Haas —la noche adicional del 8 al 9 y el paquete del 9 al
    12—, las dos en la 26. Aqui habia una regla que las descartaba a proposito: «mismo
    cuarto no es una mudanza, no se mueve a ningun lado». Era cierto y daba igual: estas
    dos preguntas no deciden si se MUEVE, deciden si SE VA. Y no se va.

    MEDIDO sobre las reservas reales de Opera de dos meses: cuatro casos, todos con el
    nombre completo y el pax identicos en las dos mitades. Dos de ellos caen el 30 y el
    31 de diciembre.
    """
    import estadias as est
    with _base(_noche_adicional()) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "se pregunta, que antes era lo que no pasaba")
        if pend:
            t = pend[0]
            c.igual(t["desde"]["conf_no"], A, "la noche suelta es la que va primero")
            c.igual(t["hacia"]["conf_no"], B, "y el paquete la continua")
            c.cierto(t["mismo_cuarto"], "y se sabe que NO cambia de cuarto")
            c.igual(t["confianza"], "ALTA",
                    "mismo nombre, mismo pax y el mismo cuarto: no es una coincidencia")


def dos_huespedes_distintos_en_el_mismo_cuarto_no_se_unen(c):
    """LO QUE DE VERDAD PROTEGIA LA REGLA VIEJA, y que sigue en pie.

    Un cuarto que se desocupa por la manana y se vuelve a ocupar por la tarde es el dia
    normal del lodge: pasa 55 veces en cuatro meses. Lo que separa esos dos huespedes no
    es el numero de cuarto, es el NOMBRE — y ese piso no se toco.
    """
    import estadias as est
    lote = [reserva(A, "06", ddmmyy(HOY - datetime.timedelta(days=2)), ddmmyy(HOY),
                    estado="EN CASA", nombre_principal="Smith, John"),
            reserva(B, "06", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                    estado="POR INGRESAR", nombre_principal="Alvarado, Marta")]
    with _base(lote) as conn:
        c.igual(len(est.pendientes(conn)), 0,
                "el mismo cuarto con otro huesped sigue siendo una salida y una entrada")


def la_mudanza_sigue_sabiendo_que_cambia_de_cuarto(c):
    """Las dos formas tienen que quedar distinguibles, porque se redactan distinto."""
    import estadias as est
    with _base(_mudanza()) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "la mudanza se sigue proponiendo igual")
        if pend:
            c.igual(pend[0]["mismo_cuarto"], False,
                    "y se sabe que esta SI cambia de cuarto")


def dos_familias_con_el_mismo_apellido_no_se_unen(c):
    """EL FALSO POSITIVO QUE IMPORTA, y el motivo de que el piso sea el nombre COMPLETO.

    Dos Rodriguez distintos, uno que sale de la 6 el dia que el otro entra a la 8, es una
    coincidencia que de verdad pasa. Unirlos no es cosmetico: un huesped recibiria el
    itinerario del otro.
    """
    import estadias as est
    lote = [reserva(A, "06", ddmmyy(HOY - datetime.timedelta(days=2)), ddmmyy(HOY),
                    estado="EN CASA", nombre_principal="Rodriguez, Ana"),
            reserva(B, "08", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                    estado="POR INGRESAR", nombre_principal="Rodriguez, Pedro")]
    with _base(lote) as conn:
        c.igual(len(est.pendientes(conn)), 0,
                "solo el apellido no alcanza para preguntar")


def el_mismo_nombre_escrito_de_dos_maneras_si_se_propone(c):
    """«LOPEZ MARTINEZ, ANA» y «LOPEZ, ANA» son la misma persona escrita de dos formas.

    Se propone, pero marcado: no es lo mismo que una coincidencia exacta.
    """
    import estadias as est
    lote = [reserva(A, "06", ddmmyy(HOY - datetime.timedelta(days=2)), ddmmyy(HOY),
                    estado="EN CASA", nombre_principal="Lopez Martinez, Ana"),
            reserva(B, "08", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                    estado="POR INGRESAR", nombre_principal="Lopez, Ana")]
    with _base(lote) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "se propone igual")
        if pend:
            c.igual(pend[0]["confianza"], "MEDIA", "pero marcado como «por revisar»")


def la_nota_que_cita_la_otra_reserva_pesa_mas(c):
    """La senal mas fuerte que hay: no se deduce de nada, la escribio una persona y
    ademas puso el numero de la otra reserva. Es como lo escribe el lodge de verdad."""
    import estadias as est
    with _base(_mudanza(
            punto_salida_sin_confirmar=f"se pasan a la rsv {B} in house")) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "la nota propone el cambio")
        if pend:
            c.igual(pend[0]["motivo"], "nota",
                    "y se sabe que salio de la nota, no del nombre")
            c.igual(pend[0]["confianza"], "ALTA", "cita UNA reserva: no hay ambiguedad")
            c.cierto(B in (pend[0]["detalle"] or ""),
                     "la nota se muestra tal cual, para juzgarla sin abrir la reserva")
            c.igual(pend[0]["desde"]["conf_no"], A, "y la direccion sale bien")


def la_nota_al_reves_igual_sale_en_orden(c):
    """LA DIRECCION LA DECIDEN LAS FECHAS, no como este redactada la nota.

    Si la nota de la que ENTRA dice «se pasan de la rsv ...», el par sigue teniendo que
    quedar anterior -> siguiente. Al reves, el itinerario del huesped abriria con la
    salida y cerraria con la llegada.
    """
    import estadias as est
    a, b = _mudanza()
    b["punto_entrada_sin_confirmar"] = f"se pasan de la rsv {A}, cambio de habitacion"
    with _base([a, b]) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "se propone una vez y no dos")
        if pend:
            c.igual(pend[0]["desde"]["conf_no"], A, "la que llega primero es la anterior")
            c.igual(pend[0]["hacia"]["conf_no"], B, "y la que llega despues, la siguiente")


def la_nota_escrita_del_lado_equivocado_igual_sale_en_orden(c):
    """EL CASO QUE DE VERDAD NECESITA EL ARREGLO POR FECHAS.

    Leida por el campo en que esta escrita, la nota anterior ya salia en orden. Esta no:
    la escribieron en la SALIDA de la reserva que llega —«se pasan a la rsv 770001»— asi
    que leida literal dice que la 8 continua en la 6, al reves.

    Y pasa: lo que se anota lo escribe una persona apurada, en el campo que tenga a mano.
    Si la direccion saliera de ahi, el itinerario del huesped abriria con la salida y
    cerraria con la llegada.
    """
    import estadias as est
    a, b = _mudanza()
    b["punto_salida_sin_confirmar"] = f"se pasan a la rsv {A} in house"
    with _base([a, b]) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 1, "se propone UNA vez, no una por cada lectura")
        if pend:
            c.igual(pend[0]["desde"]["conf_no"], A,
                    "manda la fecha: la anterior es la que llega primero")
            c.igual(pend[0]["hacia"]["conf_no"], B, "y la siguiente, la que llega despues")
            c.igual(pend[0]["fecha"], ddmmyy(HOY),
                    "y la fecha del cambio es la llegada de la que sigue")


def la_nota_de_la_noche_adicional_la_caza_sin_el_nombre(c):
    """LA SEGUNDA DEFENSA, y hace falta porque la primera es una DEDUCCION.

    El nombre empareja las dos mitades cuando coinciden. Cuando la noche suelta se abre
    a nombre de quien paga y el paquete a nombre de quien duerme, no coinciden y la
    deduccion no llega. Esto si: lo escribio una persona y puso el numero de la otra.

    Es como lo escribe el lodge de verdad —medido sobre las notas de Opera—:
    «Noche adicional para reserva principal 600905386».
    """
    import estadias as est
    a, b = _noche_adicional()
    a["nombre_principal"] = "Castro, Ana"          # quien paga
    b["nombre_principal"] = "Haas/Joanne"          # quien duerme
    a["notas"] = f"Noche adicional para reserva principal {B}"
    with _base([a, b]) as conn:
        # Desde el 2027-01-01 este caso YA NO SE PREGUNTA: la nota cita una sola reserva,
        # en el mismo cuarto, con las fechas pegadas. Se confirma solo. Ver
        # estadias.confirmar_lo_que_la_reserva_dice y la_noche_adicional_que_la_nota_dice_se_confirma_sola.
        c.igual(len(est.pendientes(conn)), 0, "no queda como pregunta: se confirma sola")
        conf = est.confirmados(conn)
        c.igual(len(conf), 1, "la nota lo dice aunque los nombres no se parezcan")
        if conf:
            c.igual(conf[0]["motivo"], "noche_adicional",
                    "y se sabe que salio de la nota, no de un parecido")
            c.igual(conf[0]["desde"]["conf_no"], A, "la noche suelta va primero")
            c.cierto(conf[0]["mismo_cuarto"], "y no cambia de cuarto")
            c.igual(conf[0]["resuelto_por"], est.POR_LA_NOTA,
                    "y queda dicho que lo confirmo el sistema, no una persona")


def una_nota_que_solo_cita_otra_reserva_no_une_nada(c):
    """EL FALSO POSITIVO QUE ESTA AHI DE VERDAD, y que casi se cuela.

    En las notas de Opera de estos dos meses hay un «Clientes tienen un credito de
    $759.36 en la rsv 600905078» — y esa rsv es de OTRO cuarto, con fechas que por pura
    casualidad se tocan con las de esta. Si bastara con citar un numero, el sistema
    uniria dos estadias que no tienen nada que ver.

    Por eso hacen falta las dos cosas: la frase Y la fecha. Esta tiene la fecha y no la
    frase.
    """
    import estadias as est
    a, b = _noche_adicional()
    a["nombre_principal"] = "Castro, Ana"
    b["nombre_principal"] = "Haas/Joanne"
    a["notas"] = f"Clientes tienen un credito de $759.36 en la rsv {B}"
    with _base([a, b]) as conn:
        c.igual(len(est.pendientes(conn)), 0,
                "citar una reserva no es decir que sea la misma estadia")


def una_nota_de_continuacion_que_apunta_lejos_no_une_nada(c):
    """La otra mitad de la misma regla: esta tiene la frase y no la fecha.

    «Noche adicional» puede quedar escrito en una reserva que se extiende por el OTRO
    lado, o que se reemplazo. Sin pedir que las fechas se toquen, la frase se llevaria
    cualquier numero que la nota nombre.
    """
    import estadias as est
    a, b = _noche_adicional()
    suelta = reserva("770009", "14",
                     ddmmyy(HOY + datetime.timedelta(days=20)),
                     ddmmyy(HOY + datetime.timedelta(days=23)),
                     nombre_principal="Otra, Persona")
    a["notas"] = "Noche adicional para reserva principal 770009"
    a["nombre_principal"] = "Castro, Ana"
    b["nombre_principal"] = "Haas/Joanne"
    with _base([a, b, suelta]) as conn:
        pares = {(p["desde"]["conf_no"], p["hacia"]["conf_no"])
                 for p in est.pendientes(conn)}
        c.cierto((A, "770009") not in pares and ("770009", A) not in pares,
                 "la frase sola no empalma con una reserva de dentro de tres semanas")


def una_pregunta_que_ya_no_se_puede_contestar_no_se_muestra(c):
    """LO QUE REPORTO EL LODGE: «le doy si y no se quita de ahi».

    Una nota que cita DOS reservas —«in house se pasan de treehouse a agujas rsvs
    597482971 y 597484019»— produce dos sospechas con el mismo destino, y como mucho una
    puede ser cierta. Al confirmar una, la otra se volvia imposible pero seguia en la
    lista: recepcion la tocaba, el servidor contestaba «la reserva ya continua en la
    otra», y la fila no se iba NUNCA.

    Es el defecto contra el que esta escrito medio este modulo: un aviso que no se puede
    cerrar enseña a no mirar los avisos.
    """
    import estadias as est
    # Dos reservas que terminan el mismo dia y una tercera que empieza ese dia. La nota
    # de la que entra cita a las dos, que es como lo escribe el lodge cuando se mudan
    # dos cuartos juntos.
    ayer = ddmmyy(HOY - datetime.timedelta(days=2))
    hoy = ddmmyy(HOY)
    lote = [reserva(A, "22", ayer, hoy, estado="EN CASA", nombre_principal="Murray/Kathleen"),
            reserva(B, "21", ayer, hoy, estado="EN CASA", nombre_principal="Murray/Kathleen"),
            reserva("770003", "19", hoy, ddmmyy(HOY + datetime.timedelta(days=3)),
                    estado="POR INGRESAR", nombre_principal="Murray/Kathleen",
                    punto_entrada_sin_confirmar=f"In house se pasan de treehouse a agujas rsvs {A} y {B}")]
    with _base(lote) as conn:
        pend = est.pendientes(conn)
        c.igual(len(pend), 2,
                "se proponen las dos: la nota no dice cual de los dos cuartos empalma")

        est.confirmar(conn, pend[0]["id"], "pruebas")
        conn.commit()
        quedan = est.pendientes(conn)
        c.igual(len(quedan), 0,
                "al confirmar una, la otra deja de mostrarse: ya no se puede contestar")

        # Y LO QUE SE DEJA DE MOSTRAR TIENE QUE PODER VOLVER. Si recepcion se equivoco de
        # cuarto, deshacer la confirmacion devuelve las dos preguntas.
        confirmados = est.confirmados(conn)
        c.igual(len(confirmados), 1, "queda una confirmada")
        if confirmados:
            est.deshacer(conn, confirmados[0]["id"], "pruebas")
            conn.commit()
        c.igual(len(est.pendientes(conn)), 1,
                "al deshacer vuelve la que habia quedado tapada")

        # La que se contesto ya no se repregunta —se contesto— pero la otra si.
        c.igual(len(est.confirmados(conn)), 0, "y no queda ninguna confirmada")


def lo_descartado_no_se_vuelve_a_preguntar(c):
    """Subir el reporte otra vez no repite la pregunta. Una lista que se vuelve a llenar
    sola con lo mismo se deja de mirar — y entonces tampoco se mira lo que si importaba."""
    import estadias as est
    with _base(_mudanza()) as conn:
        c.igual(est.detectar(conn), 0,
                "volver a detectar sobre lo mismo no duplica la pregunta")

        pend = est.pendientes(conn)
        if pend:
            est.descartar(conn, pend[0]["id"], "pruebas")
            conn.commit()
        c.igual(est.detectar(conn), 0, "lo descartado no se vuelve a proponer")
        c.igual(len(est.pendientes(conn)), 0, "y no queda nada por contestar")

        # Y la carga siguiente tampoco lo resucita: es el camino por el que de verdad
        # volveria a aparecer, porque Opera manda las mismas dos reservas cada ciclo.
        cargar(_mudanza())
        c.igual(len(est.pendientes(conn)), 0,
                "ni volviendo a cargar las mismas reservas desde Opera")


def lo_confirmado_tampoco_se_vuelve_a_preguntar(c):
    import estadias as est
    with _base(_mudanza(), confirmado=True) as conn:
        c.igual(est.detectar(conn), 0, "lo confirmado no se vuelve a proponer")
        c.igual(len(est.pendientes(conn)), 0, "no queda ninguna pregunta")
        c.igual(len(est.confirmados(conn)), 1, "y queda listado como confirmado")

        cargar(_mudanza())
        c.igual(len(est.pendientes(conn)), 0, "tampoco despues de otra carga de Opera")
        c.igual(est.cadena_de(conn, A), [A, B],
                "y la estadia sigue unida: la carga no deshace la decision")


def la_carga_de_opera_deja_la_pregunta_hecha(c):
    """QUE EL DETECTOR ESTE ENGANCHADO AL CARGADOR, no solo que exista.

    Es el fallo que ya se repitio en esta casa: la funcion escrita y probada, y nadie
    llamandola. Sin esto la pregunta solo aparece si alguien abre Reservas.
    """
    import estadias as est
    with _base(_mudanza()) as conn:
        c.igual(len(est.pendientes(conn)), 1,
                "despues de cargar de Opera la pregunta ya esta hecha, sin abrir "
                "ninguna pantalla")

    import loader
    fuente = inspect.getsource(loader)
    c.cierto("estadias.detectar(" in fuente, "el cargador llama al detector")
    c.cierto("estadias.avisar(" in fuente, "y deja puesto el aviso")


def el_aviso_sale_desde_antes_del_dia_del_cambio(c):
    """POR QUE UN AVISO Y NO SOLO UN RECUADRO EN RESERVAS.

    Para un grupo alcanza con el recuadro: si nadie contesta hoy, se contesta manana.
    Para un cambio de habitacion no — si nadie abre Reservas antes del dia del cambio, el
    itinerario YA SE MANDO y el cupo del bote ya se aparto.
    """
    import estadias as est
    with _base(_mudanza(dia_del_cambio=3)) as conn:
        abiertos = conn.execute(
            "SELECT COUNT(*) n FROM alerta WHERE tipo = ? AND resuelto = 0",
            (est.TIPO_AVISO,)).fetchone()["n"]
        c.igual(abiertos, 1, "hay un aviso abierto por la mudanza que viene")

        pend = est.pendientes(conn)
        if pend:
            est.descartar(conn, pend[0]["id"], "pruebas")
            est.avisar(conn)
            conn.commit()
        quedan = conn.execute(
            "SELECT COUNT(*) n FROM alerta WHERE tipo = ? AND resuelto = 0",
            (est.TIPO_AVISO,)).fetchone()["n"]
        c.igual(quedan, 0,
                "y al contestarla el aviso se cierra: un aviso que no se puede cerrar se "
                "deja de mirar, y entonces tampoco se mira el que si importaba")


# ---------------------------------------------------------------------------
# Lo que NO se puede ligar
# ---------------------------------------------------------------------------

def _rechaza(c, conn, anterior, siguiente, que):
    import estadias as est
    try:
        est.ligar(conn, anterior, siguiente, usuario="pruebas")
        c.cierto(False, que)
    except est.CambioInvalido:
        c.cierto(True, que)


def _rechaza_mover(c, conn, conf_no, room_no, que):
    """Lo mismo para `mover`: la pantalla es una capa, el servidor es el que decide."""
    import estadias as est
    try:
        est.mover(conn, conf_no, room_no, usuario="pruebas")
        c.cierto(False, que)
    except est.CambioInvalido:
        c.cierto(True, que)


def una_estadia_no_puede_continuar_en_si_misma(c):
    with _base(_mudanza()) as conn:
        _rechaza(c, conn, A, A, "una reserva no continua en si misma")


def la_que_sigue_no_puede_entrar_antes(c):
    """EL ORDEN ES INFORMACION, no presentacion. Al reves, el itinerario del huesped
    abriria con la salida."""
    with _base(_mudanza()) as conn:
        _rechaza(c, conn, B, A, "la que continua tiene que entrar despues, no antes")


def una_cancelada_no_es_parte_de_ninguna_estadia(c):
    with _base(_mudanza()) as conn:
        conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = ?",
                     (B,))
        conn.commit()
        _rechaza(c, conn, A, B, "una reserva cancelada no se liga")


def una_reserva_no_continua_en_dos_cuartos(c):
    import estadias as est
    lote = _mudanza() + [
        reserva("770003", "10", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                estado="POR INGRESAR", nombre_principal="Otro, Huesped")]
    with _base(lote) as conn:
        est.ligar(conn, A, B, usuario="pruebas")
        conn.commit()
        _rechaza(c, conn, A, "770003",
                 "una reserva ya continuada no se continua otra vez")
        _rechaza(c, conn, "770003", B,
                 "y la que ya viene de otra tampoco acepta otro origen")


def la_estadia_no_puede_dar_vueltas_sobre_si_misma(c):
    """6 -> 8 -> 6 no es una estadia, y dejaria colgado a cualquiera que la recorra: el
    itinerario, el comedor y la hoja del dia la recorren."""
    import estadias as est
    lote = [reserva(A, "06", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                    estado="EN CASA", nombre_principal="Smith, John"),
            reserva(B, "08", ddmmyy(HOY + datetime.timedelta(days=2)),
                    ddmmyy(HOY + datetime.timedelta(days=4)),
                    estado="POR INGRESAR", nombre_principal="Smith, John")]
    with _base(lote) as conn:
        est.ligar(conn, A, B, usuario="pruebas")
        conn.commit()
        _rechaza(c, conn, B, A, "no se cierra el circulo")


# ---------------------------------------------------------------------------
# El dia del cambio no hay viaje en bote
# ---------------------------------------------------------------------------

def _cuenta(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


def el_dia_del_cambio_no_entra_ni_sale_nadie(c):
    """LA REGLA, EN SQL. Casi todo lo que estaba mal el dia del cambio estaba mal por lo
    mismo: una consulta que pregunta «quien llega hoy» mirando arr_date a secas.

    Esto es lo que cuesta: un cupo de bote apartado para una salida que no ocurre y otro
    para una entrada que tampoco. Es plata, y es un asiento que alguien mas necesitaba.
    """
    import estadias as est
    hoy = ddmmyy(HOY)
    with _base(_mudanza()) as conn:
        antes_e = _cuenta(conn, "SELECT COUNT(*) FROM reserva WHERE arr_date = ?", hoy)
        antes_s = _cuenta(conn, "SELECT COUNT(*) FROM reserva WHERE dep_date = ?", hoy)
        c.igual((antes_e, antes_s), (1, 1),
                "sin la regla, Opera dice que entra uno y sale uno")

        _confirmar(conn)

        entran = _cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE arr_date = ? "
                               f"AND {est.llegada_real()}", hoy)
        salen = _cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}", hoy)
        c.igual(entran, 0, "con la regla no entra nadie: ya estaba adentro")
        c.igual(salen, 0, "y no sale nadie: no se va a ningun lado")

        # Y los VIAJES DE VERDAD siguen contando. Una regla que ademas tape la llegada
        # real deja al huesped sin bote, que es peor que el problema original.
        llega = ddmmyy(HOY - datetime.timedelta(days=2))
        sale = ddmmyy(HOY + datetime.timedelta(days=2))
        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE arr_date = ? "
                              f"AND {est.llegada_real()}", llega), 1,
                "la llegada de verdad sigue contando")
        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}", sale), 1,
                "y la salida de verdad tambien")


def la_habitacion_de_la_noche_adicional_deja_de_entrar_y_salir(c):
    """EXACTAMENTE LO QUE SE VEIA EN PANTALLA, por el camino de verdad.

    «En la previsualizacion de manana observo la habitacion 26 esta entrando y saliendo,
    pero lo real es que ingreso hoy». Es el mismo renglon de la hoja del dia que ya
    estaba arreglado para la mudanza: la regla nunca fallo, es que a este par nadie se lo
    proponia a recepcion. Por eso la prueba va de punta a punta —detectar, confirmar y
    volver a preguntarle a la consulta— y no solo al detector.
    """
    import estadias as est
    empalme = ddmmyy(HOY)
    with _base(_noche_adicional()) as conn:
        antes_e = _cuenta(conn, "SELECT COUNT(*) FROM reserva WHERE arr_date = ?", empalme)
        antes_s = _cuenta(conn, "SELECT COUNT(*) FROM reserva WHERE dep_date = ?", empalme)
        c.igual((antes_e, antes_s), (1, 1),
                "asi lo manda Opera: la 26 entrando y saliendo el mismo dia")

        _confirmar(conn)

        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE arr_date = ? "
                              f"AND {est.llegada_real()}", empalme), 0,
                "confirmado, ese dia la 26 no entra: ya estaba adentro")
        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}", empalme), 0,
                "y no sale: el huesped se queda en su cuarto")

        # Y EL VIAJE DE VERDAD SIGUE AHI. Una regla que ademas tape la salida del dia 3
        # deja al huesped sin bote, que es peor que el problema original.
        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}",
                        ddmmyy(HOY + datetime.timedelta(days=3))), 1,
                "la salida de verdad, tres dias despues, sigue contando")


def si_opera_cancela_la_otra_mitad_vuelve_a_haber_viaje(c):
    """EL AGUJERO QUE ESTO TAPA. Si Opera cancela la segunda mitad, el empalme se
    quedaria tapando la salida de la primera y el huesped no apareceria yendose nunca —
    ni en el bote ni en la hoja del dia.

    No da ningun error: simplemente ese cuarto no se vuelve a vender esa noche.
    """
    import estadias as est
    hoy = ddmmyy(HOY)
    with _base(_mudanza(), confirmado=True) as conn:
        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}", hoy), 0,
                "mientras las dos viven, la salida esta tapada a proposito")

        conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = ?",
                     (B,))
        conn.commit()

        c.igual(_cuenta(conn, f"SELECT COUNT(*) FROM reserva WHERE dep_date = ? "
                              f"AND {est.salida_real()}", hoy), 1,
                "cancelada la otra mitad, la salida vuelve a contar y el cuarto se libera")
        c.igual(est.cadena_de(conn, A), [A],
                "y la estadia vuelve a ser una sola reserva")


def la_regla_esta_escrita_una_sola_vez(c):
    """UNA REGLA ESCRITA DOS VECES TERMINA DICIENDO DOS COSAS.

    Son varias las consultas que preguntan quien entra y quien sale. Con la condicion
    copiada a mano en cada una, la que falte no da error: cuenta de mas. Y contar de mas
    es la forma de fallar que nadie revisa.
    """
    fuente = _fuente()

    c.igual(len(re.findall(r"FROM estadia_tramo", fuente)), 0,
            "main.py no consulta la tabla a mano: usa las dos funciones")

    usos = len(re.findall(r"_est\.(?:llegada_real|salida_real)\(", fuente))
    c.cierto(usos >= 8,
             f"las consultas de movimiento usan la regla compartida (son {usos})")

    # Las pantallas que de verdad mueven gente la tienen puesta. Se busca por el nombre
    # de la funcion y se recorta hasta la siguiente, no por numero de linea: el archivo
    # se reordena y una ventana de caracteres se desalinea sola.
    def cuerpo_de(marca, hasta=r"\n(?=def |@app\.)"):
        i = fuente.find(marca)
        if i < 0:
            return ""
        sig = re.search(hasta, fuente[i + len(marca):])
        return fuente[i:i + len(marca) + sig.start()] if sig else fuente[i:]

    for marca, cual in (("def dashboard", "llegada_real"),
                        ("def dashboard", "salida_real"),
                        ("def _datos_del_resumen", "llegada_real"),
                        ("def _datos_del_resumen", "salida_real")):
        c.cierto(f"_est.{cual}(" in cuerpo_de(marca), f"{marca} usa {cual}")

    transporte = cuerpo_de('@app.get("/api/transporte")', r"\n(?=@app\.)")
    c.cierto("_est.llegada_real(" in transporte and "_est.salida_real(" in transporte,
             "transporte no aparta bote para una mudanza")

    import validations
    c.cierto("salida_real(" in inspect.getsource(validations),
             "y no se avisa de «un tour el dia de salida» si ese dia no se va")


def el_que_se_muda_igual_desayuna(c):
    """LA EXCEPCION A PROPOSITO. Aqui no se pregunta quien viaja sino quien DESAYUNA, y
    el que se muda desayuna. Filtrarlo lo dejaria sin desayuno — un huesped que esta en
    el lodge y no aparece en la cocina.

    Lo que SI cambia es la etiqueta: no hay que correrle el desayuno para que alcance un
    bote al que no se sube.
    """
    import main
    with _base(_mudanza(), confirmado=True) as conn:
        filas = main.desayunos_del_dia(conn, HOY.isoformat())
        cuartos = {f["room_no"] for f in filas}
        c.cierto("06" in cuartos, "el que se muda desayuna, en el cuarto donde amanecio")
        c.igual(len([f for f in filas if f["conf_no"] in (A, B)]), 1,
                "y desayuna UNA vez, no dos")

        suyo = [f for f in filas if f["conf_no"] == A]
        if suyo:
            c.igual(suyo[0]["sale_hoy"], False,
                    "no se le corre el desayuno: no se va a ningun lado")


# ---------------------------------------------------------------------------
# El comedor
# ---------------------------------------------------------------------------

def no_hay_una_segunda_cena_de_bienvenida(c):
    """El dia del cambio el huesped aparecia DOS veces en el reparto: una saliendo de la
    6 y otra entrando a la 8 — y la entrada se lleva cena de bienvenida en Terra
    Kitchen. Ya tuvo la suya dos noches antes."""
    import restaurantes as rest
    with _base(_mudanza(), confirmado=True) as conn:
        entradas, en_casa, salidas = rest._reservas_del_dia(conn, HOY)
        c.igual([r["conf_no"] for r in entradas], [],
                "el dia del cambio no entra nadie al comedor")
        c.igual([r["conf_no"] for r in salidas], [], "y no sale nadie")
        c.igual(len([r for r in en_casa if r["conf_no"] in (A, B)]), 1,
                "esta EN CASA, y una sola vez: no se le ponen dos mesas a la misma gente")


def la_rotacion_del_comedor_no_se_reinicia(c):
    """LAS NOCHES SE CUENTAN SOBRE LA ESTADIA ENTERA, no sobre el numero de reserva.

    Es lo que hace que la rotacion Terra Kitchen / Bar el Bosque siga contando a traves
    del cambio. Si volviera a empezar, el huesped podria cenar en Terra la noche 1 y la 3
    de lo que para el es una sola estadia.
    """
    import restaurantes as rest
    manana = HOY + datetime.timedelta(days=1)
    with _base(_mudanza(), confirmado=True) as conn:
        _e, en_casa, _s = rest._reservas_del_dia(conn, manana)
        suyo = [r for r in en_casa if r["conf_no"] in (A, B)]
        c.igual(len(suyo), 1, "sigue siendo una sola fila")
        if suyo:
            c.igual(suyo[0]["noche_estadia"], 4,
                    "va por la cuarta noche de SU estadia, no por la segunda de la "
                    "reserva nueva")
            c.igual(suyo[0]["ancla"], A,
                    "y el historial del comedor se guarda contra la primera reserva")


def la_estadia_completa_decide_cuantas_noches_quedan(c):
    """«Noches restantes» decide a quien conviene mover de restaurante. Contadas sobre la
    reserva nueva, el huesped parece recien llegado el dia del cambio."""
    import restaurantes as rest
    with _base(_mudanza(), confirmado=True) as conn:
        _e, en_casa, _s = rest._reservas_del_dia(conn, HOY)
        suyo = [r for r in en_casa if r["conf_no"] in (A, B)]
        c.igual(len(suyo), 1, "una sola fila el dia del cambio")
        if suyo:
            c.igual(suyo[0]["noches_restantes"], 2,
                    "le quedan las dos noches de la 8, contadas sobre la estadia entera")
            c.igual(suyo[0]["noches"], 4,
                    "y la estadia entera son cuatro noches, no las dos de esta reserva")
            # La fila del dia del cambio es la de la 8 —desde que la mitad que sigue
            # empieza, manda ella— pero el comedor sabe que viene de antes.
            c.igual(suyo[0]["conf_no"], B, "la fila del dia del cambio es la del cuarto nuevo")
            c.cierto(suyo[0]["viene_de"], "y sabe que no es gente que acaba de llegar")
            c.igual(suyo[0]["ancla"], A, "su historial sigue colgado de la primera reserva")


def sin_confirmar_el_comedor_sigue_viendo_dos_reservas(c):
    """MIENTRAS NADIE CONTESTE, NO SE TOCA NADA. La sospecha sola no puede cambiar el
    reparto: si lo hiciera, un falso positivo moveria mesas sin que nadie lo decidiera."""
    import restaurantes as rest
    with _base(_mudanza()) as conn:   # detectada, pero sin contestar
        entradas, _en_casa, salidas = rest._reservas_del_dia(conn, HOY)
        c.igual([r["conf_no"] for r in entradas], [B],
                "sin confirmar, sigue siendo una entrada")
        c.igual([r["conf_no"] for r in salidas], [A], "y una salida")


# ---------------------------------------------------------------------------
# El itinerario del huesped
# ---------------------------------------------------------------------------

def el_huesped_recibe_un_solo_itinerario(c):
    """Lo que el huesped lee. El primer itinerario cerraba con «departure, boat to
    Sierpe» el dia del cambio: es falso, y es lo que mas se nota de todo esto."""
    import itinerario as itin
    with _base(_mudanza(), confirmado=True) as conn:
        datos = itin.datos_de_reserva(conn, A)
        c.igual(datos["arr_date_iso"], (HOY - datetime.timedelta(days=2)).isoformat(),
                "la llegada es la de la primera reserva")
        c.igual(datos["dep_date_iso"], (HOY + datetime.timedelta(days=2)).isoformat(),
                "y la salida, la de la ultima: el viaje dura lo que dura")

        # Pedido por la OTRA mitad sale lo mismo. Es la que recepcion abre el dia del
        # cambio, y dos documentos distintos para la misma estadia es el problema entero.
        desde_b = itin.datos_de_reserva(conn, B)
        c.igual(desde_b["arr_date_iso"], datos["arr_date_iso"],
                "pedido desde la reserva nueva sale el MISMO itinerario")
        c.igual(desde_b["dep_date_iso"], datos["dep_date_iso"], "con la misma salida")


def el_itinerario_dice_que_cambia_de_cuarto(c):
    """No alcanza con que no diga la salida falsa: el huesped tiene que SABER que se
    muda, y que dia. Va en su dia, entre lo demas, como pasa un tour."""
    import itinerario as itin
    with _base(_mudanza(), confirmado=True) as conn:
        datos = itin.datos_de_reserva(conn, A)
        cambios = datos.get("cambios_de_habitacion") or []
        c.igual(len(cambios), 1, "el itinerario sabe del cambio")
        if cambios:
            c.igual(cambios[0]["de"], "06", "de que cuarto")
            c.igual(cambios[0]["a"], "08", "y a cual")

        filas = list(itin.construir_filas(datos))
        textos = [(info["nombre"] or "") + " " + str(info.get("horario") or "")
                  for _fecha, info in filas]
        suyas = [t for t in textos if "room change" in t.lower()]
        c.igual(len(suyas), 1, "sale UNA fila que lo dice")
        if suyas:
            c.cierto("6" in suyas[0] and "8" in suyas[0],
                     "con los dos numeros de cuarto: «from room 6 to room 8»")

        # EL DIA SE CALCULA APARTE, desde el ISO. Antes esta prueba pedia
        # `_fecha_larga(ddmmyy(HOY))` —en DD-MM-YY— que es justo lo que la fila traia mal:
        # los dos lados daban el mismo texto sin convertir y coincidian. Comparaba el
        # error consigo mismo, y por eso la fila se imprimia al final sin que nadie lo
        # viera hasta que el lodge lo leyo en un itinerario de verdad.
        dia = itin._fecha_larga(HOY.isoformat())
        c.igual(dia, f"{itin.MESES_EN[HOY.month - 1]} {HOY.day:02d}",
                "y el dia se escribe como el documento lo imprime: «December 06»")

        # LA MUDANZA VA EN SU DIA, entre lo demas. Si el dia no se entiende, la fila cae
        # en el monton de «sin fecha reconocible» y se imprime despues del dia de salida.
        del_dia = [info for fecha, info in filas if fecha == dia]
        c.cierto(any("room change" in (i["nombre"] or "").lower() for i in del_dia),
                 "la fila del cambio esta en el dia del cambio, no al final")

        # Y SOBREVIVE AL ORDENADOR DEL DOCUMENTO GUARDADO, que es el que decide donde se
        # imprime. Ese mira el texto del dia, no el ISO.
        armado = itin.construir_itinerario(datos)[0]
        suya = [i for i, f in enumerate(armado)
                if "room change" in (f.get("actividad") or "").lower()]
        c.igual(len(suya), 1, "el documento guardado trae la fila una vez")
        if suya:
            c.cierto(not itin._sin_fecha(armado[suya[0]]),
                     "con un dia que el ordenador entiende")
            c.cierto(suya[0] < len(armado) - 1,
                     "y no queda de ultima, despues del dia de salida")

        # LA SALIDA FALSA NO PUEDE SEGUIR AHI. Es la fila que el huesped creia.
        c.cierto(not any("departure" in (i["nombre"] or "").lower() for i in del_dia),
                 "el dia del cambio ya no dice «departure»")


def el_itinerario_de_la_noche_adicional_no_dice_que_se_muda(c):
    """LO QUE SE HABRIA MANDADO AL HUESPED. Unir las dos mitades mete una fila «Room
    change» en el itinerario, y en la noche adicional las dos reservas son del MISMO
    cuarto: diria «From room 26 to room 26».

    El huesped lo lee, entiende que a mitad de viaje tiene que empacar, y llama a
    recepcion a preguntar a que hora. Es el mismo tipo de dano que la fila «departure»
    del dia del cambio, que es lo que todo esto vino a arreglar — una frase falsa en el
    unico papel que el huesped si lee.
    """
    import itinerario as itin
    with _base(_noche_adicional(), confirmado=True) as conn:
        datos = itin.datos_de_reserva(conn, A)
        c.igual(len(datos.get("cambios_de_habitacion") or []), 0,
                "no hay ninguna mudanza que contar: es el mismo cuarto")

        textos = [(info["nombre"] or "") for _f, info in itin.construir_filas(datos)]
        c.cierto(not any("room change" in t.lower() for t in textos),
                 "y el papel no trae la fila de la mudanza")

        # Y LO QUE SI TENIA QUE ARREGLAR SIGUE ARREGLADO: un solo documento, que no
        # cierra el dia del empalme. Sin esto, «no digas nada» pasaria la prueba.
        c.igual(datos["dep_date_iso"],
                (HOY + datetime.timedelta(days=3)).isoformat(),
                "el itinerario llega hasta la salida de verdad, no hasta el empalme")


def el_itinerario_vive_en_la_primera_reserva(c):
    """UN SOLO SITIO DONDE SE GUARDA. Con dos, recepcion edita el de la reserva nueva y
    el huesped descarga el de la vieja — sin ningun error de por medio."""
    import estadias as est
    with _base(_mudanza(), confirmado=True) as conn:
        c.igual(est.ancla(conn, B), A, "el ancla de la segunda mitad es la primera")
        c.igual(est.ancla(conn, A), A, "y la de la primera es ella misma")
        c.igual(est.cadena_de(conn, B), [A, B], "la cadena sale en orden desde cualquiera")

    # Desde 2027-01-02 buena parte de esos caminos pasa por itinerario_estadia (guardar y
    # poner_al_dia), que resuelve el ancla una vez para todos. Se cuentan los dos sitios.
    fuente = _fuente()
    with open(os.path.join(RAIZ, "backend", "itinerario_estadia.py"), encoding="utf-8") as f:
        fuente_ie = f.read()
    c.cierto(fuente.count("_est.ancla(conn,") + fuente_ie.count("est.ancla(conn,") >= 6,
             "los caminos del itinerario resuelven el ancla antes de leer o escribir")
    c.cierto("est.ancla(conn, conf_no)" in fuente_ie.split("def guardar(")[1].split("\ndef ")[0],
             "y la unica puerta de escritura lo resuelve antes de guardar")


def deshacerlo_devuelve_cada_reserva_a_lo_suyo(c):
    """Esta decision se puede equivocar, y pesa mas que la de grupos: puede partir un
    itinerario que ya se mando. Tiene que poder desarmarse."""
    import estadias as est
    import itinerario as itin
    with _base(_mudanza()) as conn:
        tramo = _confirmar(conn)
        est.deshacer(conn, tramo, "pruebas")
        conn.commit()

        c.igual(est.cadena_de(conn, A), [A], "la primera vuelve a ser suya")
        c.igual(est.cadena_de(conn, B), [B], "y la segunda tambien")
        datos = itin.datos_de_reserva(conn, A)
        c.igual(datos["dep_date_iso"], HOY.isoformat(),
                "y cada una recupera su propia salida")
        c.igual(len(est.confirmados(conn)), 0, "no queda ningun cambio confirmado")
        c.igual(len(est.pendientes(conn)), 0,
                "y tampoco vuelve a preguntarse: ya se contesto una vez")


# ---------------------------------------------------------------------------
# Mover a un cuarto libre: el cambio de hoy, por un dano
# ---------------------------------------------------------------------------

def _config_de_habitaciones(cuartos):
    """Deja configurada la lista de cuartos del lodge, que es de donde salen los libres."""
    import publicador as _pub
    cfg = _pub.cargar_config()
    cfg["habitaciones"] = list(cuartos)
    _pub.guardar_config(cfg)


def _en_casa(conf_no, hab, dias=3, nombre=None):
    """Una reserva alojada ahora: llego ayer y se va en unos dias."""
    return reserva(conf_no, hab, ddmmyy(HOY - datetime.timedelta(days=1)),
                   ddmmyy(HOY + datetime.timedelta(days=dias)),
                   estado="EN CASA", nombre_principal=nombre or f"Huesped {conf_no}")


def solo_se_ofrecen_los_cuartos_que_estan_libres(c):
    """LO QUE PIDIO EL LODGE. No se puede mover a alguien a un cuarto ocupado, y una
    pantalla que lo deja elegir es una pantalla que deja cometer el error.

    Las ocupadas SE VEN igual, con el nombre de quien esta adentro: si desaparecieran, la
    pregunta «¿y por que no puedo usar la 12?» no tendria respuesta en pantalla.
    """
    import estadias as est
    _config_de_habitaciones(["06", "08", "10", "12"])
    lote = [_en_casa(A, "06", nombre="Smith, John"),
            _en_casa("770009", "12", nombre="Otro, Huesped")]
    with _base(lote) as conn:
        porCuarto = {h["room_no"]: h for h in est.estado_de_las_habitaciones(conn, A)}
        c.igual(sorted(porCuarto), ["06", "08", "10", "12"],
                "se ofrecen TODOS los cuartos del lodge, no solo los libres")
        c.igual(porCuarto["08"]["estado"], "libre", "la 8 esta libre")
        c.igual(porCuarto["10"]["estado"], "libre", "la 10 tambien")
        c.igual(porCuarto["12"]["estado"], "ocupada", "la 12 la ocupa otro huesped")
        c.igual(porCuarto["12"]["nombre"], "Otro, Huesped",
                "y se dice quien, para que se entienda por que no se puede")
        c.igual(porCuarto["06"]["estado"], "propia", "y en la 6 ya esta el huesped")

        # Y NO ALCANZA CON NO OFRECERLA. La pantalla es una capa; la que tiene que decir
        # que no es esta. Un pedido armado a mano, o una pantalla vieja en el celular de
        # alguien, llega igual al servidor.
        _rechaza_mover(c, conn, A, "12", "no se puede mover a un cuarto ocupado")
        _rechaza_mover(c, conn, A, "06", "ni al cuarto donde el huesped ya esta")


def un_cuarto_vendido_para_manana_no_esta_libre(c):
    """SE MIRA LA VENTANA ENTERA, no solo esta noche. Un cuarto libre hoy y vendido
    manana obligaria a mover al huesped otra vez —de madrugada y con la 6 ya rota."""
    import estadias as est
    _config_de_habitaciones(["06", "08", "10"])
    lote = [_en_casa(A, "06", dias=3, nombre="Smith, John"),
            reserva("770009", "08", ddmmyy(HOY + datetime.timedelta(days=1)),
                    ddmmyy(HOY + datetime.timedelta(days=4)),
                    estado="POR INGRESAR", nombre_principal="Llega, Manana")]
    with _base(lote) as conn:
        porCuarto = {h["room_no"]: h for h in est.estado_de_las_habitaciones(conn, A)}
        c.igual(porCuarto["08"]["estado"], "entra",
                "la 8 esta vacia hoy pero entra alguien manana: no se ofrece como libre")
        c.igual(porCuarto["10"]["estado"], "libre", "la 10 si esta libre las tres noches")

        # Y no se deja mover ahi por la puerta de atras, ni llamando a la funcion.
        try:
            est.mover(conn, A, "12", usuario="pruebas")
            c.cierto(False, "no se puede mover a un cuarto que no existe")
        except est.CambioInvalido:
            c.cierto(True, "no se puede mover a un cuarto que no existe")


def mover_a_un_cuarto_libre_crea_la_reserva_que_falta(c):
    """EL CASO DEL DANO. El cuarto nuevo no tiene reserva porque Opera se actualiza
    despues, asi que el lodge crea la que falta y la estadia queda con la MISMA forma que
    una mudanza pactada — por eso el bote, el comedor y el itinerario ya funcionan."""
    import estadias as est
    import itinerario as itin
    _config_de_habitaciones(["06", "08", "10"])
    with _base([_en_casa(A, "06", dias=3, nombre="Smith, John")]) as conn:
        _tramo, nuevo = est.mover(conn, A, "08", usuario="pruebas")
        conn.commit()

        fila = conn.execute(
            "SELECT * FROM reserva WHERE conf_no = ?", (nuevo,)).fetchone()
        c.cierto(fila is not None, "se creo la reserva del cuarto nuevo")
        if fila:
            c.igual(fila["room_no"], "08", "en la habitacion 8")
            c.igual(fila["arr_date"], ddmmyy(HOY), "desde hoy")
            c.igual(fila["dep_date"], ddmmyy(HOY + datetime.timedelta(days=3)),
                    "y hasta el dia que el huesped se iba a ir igual")
            c.igual(fila["nombre_principal"], "Smith, John", "con el mismo huesped")
            c.igual(fila["creada_por_el_lodge"], 1,
                    "marcada como del lodge: Opera no la conoce")

        c.igual(est.cadena_de(conn, A), [A, nuevo], "y queda como UNA sola estadia")
        datos = itin.datos_de_reserva(conn, A)
        c.igual(datos["dep_date_iso"], (HOY + datetime.timedelta(days=3)).isoformat(),
                "el itinerario sigue terminando cuando el huesped se va de verdad")
        cambios = datos.get("cambios_de_habitacion") or []
        c.igual(len(cambios), 1, "y dice que cambia de cuarto")
        if cambios:
            c.igual((cambios[0]["de"], cambios[0]["a"]), ("06", "08"), "de la 6 a la 8")


def mover_a_un_cuarto_donde_ya_entra_alguien_liga_en_vez_de_inventar(c):
    """La mudanza pactada que nadie confirmo: el cuarto ya tiene su reserva. Inventar
    otra dejaria el cuarto con DOS la misma noche — dos mesas y dos camas preparadas."""
    import estadias as est
    _config_de_habitaciones(["06", "08"])
    lote = [reserva(A, "06", ddmmyy(HOY - datetime.timedelta(days=2)), ddmmyy(HOY),
                    estado="EN CASA", nombre_principal="Smith, John"),
            reserva(B, "08", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=2)),
                    estado="POR INGRESAR", nombre_principal="Smith, John")]
    with _base(lote) as conn:
        antes = conn.execute("SELECT COUNT(*) n FROM reserva").fetchone()["n"]
        _tramo, destino = est.mover(conn, A, "08", usuario="pruebas")
        conn.commit()
        c.igual(destino, B, "se ligo con la reserva que ya existia")
        c.igual(conn.execute("SELECT COUNT(*) n FROM reserva").fetchone()["n"], antes,
                "y no se invento ninguna reserva nueva")
        c.igual(est.cadena_de(conn, A), [A, B], "la estadia queda unida")


def la_reserva_que_crea_el_lodge_no_se_cancela_sola(c):
    """EL FALLO QUE ESTO EVITA, y que no daria ningun error. La regla de «cancelar lo que
    Opera dejo de mandar» mira todas las reservas de esas fechas; esta nunca va a venir en
    el lote porque Opera no la conoce. Sin la marca se cancelaria sola media hora despues
    de que recepcion movio al huesped, dejandolo sin cuarto en el sistema."""
    import estadias as est
    _config_de_habitaciones(["06", "08"])
    with _base([_en_casa(A, "06", dias=3, nombre="Smith, John")]) as conn:
        _tramo, nuevo = est.mover(conn, A, "08", usuario="pruebas")
        conn.commit()

        # Opera vuelve a mandar lo suyo, SIN la reserva que creo el lodge.
        cargar([_en_casa(A, "06", dias=3, nombre="Smith, John")])

        fila = conn.execute("SELECT res_status FROM reserva WHERE conf_no = ?",
                            (nuevo,)).fetchone()
        c.cierto(fila is not None, "la reserva del lodge sigue ahi")
        if fila:
            c.cierto(fila["res_status"] != "CANCELADA",
                     "y sigue viva: Opera no la manda porque no la conoce")
        c.igual(est.cadena_de(conn, A), [A, nuevo], "la estadia sigue unida")


def cuando_opera_se_pone_al_dia_la_del_lodge_se_retira(c):
    """Recepcion hace el check-out y el check-in en Opera, y llega la reserva de verdad
    del cuarto 8. Sin esto el cuarto queda con DOS esa noche: el comedor pide dos mesas,
    la ocupacion cuenta un cuarto de mas y housekeeping prepara dos veces lo mismo."""
    import estadias as est
    _config_de_habitaciones(["06", "08"])
    with _base([_en_casa(A, "06", dias=3, nombre="Smith, John")]) as conn:
        _tramo, nuestra = est.mover(conn, A, "08", usuario="pruebas")
        conn.commit()

        # Opera manda ahora SU reserva del cuarto 8, el mismo dia de llegada.
        cargar([_en_casa(A, "06", dias=3, nombre="Smith, John"),
                reserva(B, "08", ddmmyy(HOY),
                        ddmmyy(HOY + datetime.timedelta(days=3)),
                        estado="POR INGRESAR", nombre_principal="SMITH/JOHN")])

        c.igual(conn.execute("SELECT COUNT(*) n FROM reserva WHERE conf_no = ?",
                             (nuestra,)).fetchone()["n"], 0,
                "la reserva que creo el lodge se retira")
        c.igual(est.cadena_de(conn, A), [A, B],
                "y el tramo pasa a la de Opera: la estadia sigue siendo una")
        c.igual(conn.execute(
            "SELECT COUNT(*) n FROM reserva WHERE room_no = '08' "
            "AND res_status != 'CANCELADA'").fetchone()["n"], 1,
            "el cuarto 8 queda con UNA sola reserva esa noche")


def el_traslape_no_llena_dos_cuartos_en_la_ocupacion(c):
    """Con la mudanza por dano, las dos reservas se solapan TODA la estadia que queda. Sin
    recortar la ventana, la ocupacion diria que hay un cuarto mas lleno cada noche — y con
    31 sobre 30 vendibles el informe pasa del 100% sin que nadie haya vendido de mas."""
    import estadias as est
    import ocupacion as ocu
    _config_de_habitaciones(["06", "08"])
    with _base([_en_casa(A, "06", dias=3, nombre="Smith, John")]) as conn:
        est.mover(conn, A, "08", usuario="pruebas")
        conn.commit()

        dias, _total = ocu.por_dia(conn, HOY.isoformat(),
                                   (HOY + datetime.timedelta(days=2)).isoformat())
        porFecha = {d["fecha"]: d for d in dias}
        hoy = porFecha[HOY.isoformat()]
        c.igual(hoy["habitaciones"], 1, "esta noche hay UN cuarto ocupado, no dos")
        c.igual(hoy["pax"], 2, "y la gente se cuenta una vez")
        c.igual(hoy["entran"], 0, "el dia del cambio no entra nadie al lodge")
        c.igual(hoy["salen"], 0, "y no sale nadie")


def la_habitacion_deja_de_pedir_punto_de_embarque(c):
    """LO QUE PIDIO EL LODGE: que al confirmar, la habitacion desaparezca como alerta.

    Salia «Confirmar punto de salida de X (hab. 6)» el dia de la mudanza, y no hay punto
    que poner porque no sale del lodge. Recepcion no podia cerrarlo de ninguna manera, y
    un aviso que no se puede cerrar entierra al que si importaba.
    """
    import estadias as est
    a, b = _mudanza()
    a["punto_salida_sin_confirmar"] = "Se van temprano, coordinar"
    b["punto_entrada_sin_confirmar"] = "Llegan por su cuenta"
    with _base([a, b]) as conn:
        abiertas = lambda: [dict(x) for x in conn.execute(  # noqa: E731
            "SELECT referencia_texto, mensaje FROM alerta "
            "WHERE tipo = 'TRANSPORTE_SIN_CONFIRMAR' AND resuelto = 0")]
        antes = abiertas()
        c.igual(len(antes), 2, "antes de confirmar, las dos piden su punto")

        _confirmar(conn)
        despues = abiertas()
        c.igual(len(despues), 0,
                "al confirmar la mudanza, las dos habitaciones dejan de pedirlo")

        # Y NO VUELVE EN LA SIGUIENTE CARGA, que es por donde volveria de verdad: el
        # aviso lo pone el cargador en cada ciclo.
        cargar([a, b])
        c.igual(len(abiertas()), 0, "ni despues de otra sincronizacion de Opera")


def la_habitacion_nueva_sale_en_casa_en_la_hoja_del_dia(c):
    """LO QUE PIDIO EL LODGE: «si la 3 se pasa a la 5, la 3 no aparece como check out,
    pero aparece la 5 como en casa».

    Es el otro lado de la misma regla. Quitarle el viaje a las dos mitades estaba hecho;
    lo que faltaba comprobar es que la habitacion no se CAIGA de la hoja — un huesped que
    esta durmiendo en el lodge y no sale en ninguna lista es peor que uno contado dos
    veces, porque al menos ese se ve.
    """
    import main
    with _base(_mudanza(), confirmado=True) as conn:
        d = main._datos_del_resumen(HOY.isoformat())

        c.igual([r["room_no"] for r in d["ingresos"]], [],
                "la habitacion nueva NO sale como ingreso: nadie llego al lodge")
        c.igual([r["room_no"] for r in d["salidas"]], [],
                "y la vieja no sale como salida: nadie se fue")

        en_casa = [r["room_no"] for r in d["en_casa"]]
        c.cierto("08" in en_casa, "la habitacion nueva SI sale como en casa")
        c.cierto("06" not in en_casa,
                 "y la vieja no, para no contar al mismo huesped dos veces")
        c.igual(d["total_en_casa"], 1, "una sola habitacion alojada")
        c.igual(d["pax_en_casa"], 2, "y la gente contada una vez")

        # Y EL DIA ANTES manda la vieja, que es donde el huesped amanece.
        ayer = main._datos_del_resumen((HOY - datetime.timedelta(days=1)).isoformat())
        habs = [r["room_no"] for r in ayer["en_casa"]]
        c.cierto("06" in habs and "08" not in habs,
                 "el dia antes del cambio el huesped esta en la vieja")


def el_cargador_no_pide_el_punto_de_una_mudanza_confirmada(c):
    """La nota puede no decir nada de una mudanza y el cambio estar confirmado igual
    —por el nombre y las fechas, o porque lo marco recepcion a mano—. Ahi ya no se esta
    adivinando: hay una decision tomada, y pedir el punto de un viaje que no ocurre es
    pedir algo que nadie puede contestar."""
    import estadias as est
    a, b = _mudanza()
    # Texto que NO se parece a una mudanza: asi se prueba el camino de la decision y no
    # el de la nota, que ya tiene su propia comprobacion en el cargador.
    a["punto_salida_sin_confirmar"] = "Coordinar con el capitan"
    b["punto_entrada_sin_confirmar"] = "Llegan por su cuenta"
    with _base([a, b], confirmado=True) as conn:
        c.igual(est.sin_viaje(conn, A), {"salida"},
                "la que continua no tiene salida que confirmar")
        c.igual(est.sin_viaje(conn, B), {"entrada"},
                "y la que sigue no tiene entrada que confirmar")

        # Las dos preguntas que dejo la carga de ANTES de confirmar. Ahi todavia no habia
        # decision tomada y preguntar estaba bien; quedaron cerradas al confirmar.
        filas = lambda: conn.execute(  # noqa: E731
            "SELECT COUNT(*) n FROM alerta "
            "WHERE tipo = 'TRANSPORTE_SIN_CONFIRMAR'").fetchone()["n"]
        habia = filas()

        cargar([a, b])
        abiertas = conn.execute(
            "SELECT COUNT(*) n FROM alerta WHERE tipo = 'TRANSPORTE_SIN_CONFIRMAR' "
            "AND resuelto = 0").fetchone()["n"]
        c.igual(abiertas, 0,
                "y la carga de Opera no los vuelve a pedir ciclo tras ciclo")

        # CONTAR LOS ABIERTOS NO ALCANZA PARA PROBAR ESTO, y asi se quedo la regla sin
        # prueba. `avisar` corre al final de la MISMA carga y cierra lo que el cargador
        # acabe de poner, de modo que los abiertos dan 0 con el filtro y tambien sin el.
        # Lo que distingue es que la fila no llegue a escribirse.
        #
        # Y la diferencia no es cosmetica: el aviso se deduplica contra los ABIERTOS
        # (`AND resuelto = 0`), y el de la vuelta anterior quedo cerrado, asi que cada
        # carga mete filas nuevas. Dos por ciclo y por mudanza, para siempre — la misma
        # forma de crecer que ya convirtio 48 reservas en 165 avisos.
        cargar([a, b])
        c.igual(filas(), habia,
                "y no deja una fila nueva por ciclo: la pregunta ni se escribe")

        # El de la OTRA punta sigue pidiendose: la llegada al lodge y la salida del lodge
        # son viajes de verdad. Una regla que ademas los tapara dejaria al huesped sin bote.
        c.igual(est.sin_viaje(conn, "no-existe"), set(),
                "una reserva que no empalma con nada no se salta ningun lado")


# ---------------------------------------------------------------------------
# Lo que cuelga de la reserva y la estadia parte en dos
# ---------------------------------------------------------------------------

def _catalogo_de_tours(conn, *codigos):
    for cod in codigos:
        conn.execute(
            "INSERT OR REPLACE INTO tour_catalogo "
            "(codigo, nombre, horario_inicio, max_pax_guia, requiere_bote) "
            "VALUES (?,?,?,?,1)", (cod, cod, "08:00", 12))
    conn.commit()


def _tour(dia, codigo="PNC", **extra):
    """Un tour como lo trae la fuente: en `operacion`, con el DIA del mes.

    No en `agenda`: esa llave la reconstruye el importador desde `operacion` y la pisa.
    Una prueba que escriba la llave de salida se cuela entera sin pasar por el lector.
    """
    return {"tour": codigo, "dia": dia.day, "mes": dia.month, **extra}


def _con_tour(lote, dia, codigo="PNC", **extra):
    """Le pone el MISMO tour a las dos mitades, que es lo que manda Opera de verdad: al
    abrir la reserva nueva se copia el paquete y el reporte lo trae en las dos."""
    for r in lote:
        r["operacion"] = list(r.get("operacion") or []) + [_tour(dia, codigo, **extra)]
    return lote


def _tours(conn):
    return [dict(t) for t in conn.execute(
        "SELECT id, conf_no, fecha, tour_codigo, pax, guia_nombre, bote_nombre, "
        "       pax_editado_a_mano, es_privado, grupo_operativo "
        "FROM tour_asignado ORDER BY id")]


def el_mismo_tour_no_sale_dos_veces_por_una_mudanza(c):
    """LO QUE REPORTO EL LODGE. En la agenda salia «Tillman/John · 22» y
    «Tillman/John · 03», el mismo tour, el mismo dia, 2 pax cada uno. Son dos filas en
    `tour_asignado`, una por reserva, y todo lo que suma las cuenta: cuatro asientos en
    el bote y cuatro tiquetes del SINAC para dos personas que son las mismas."""
    import estadias as est
    dia = HOY + datetime.timedelta(days=1)
    with _base() as conn:
        _catalogo_de_tours(conn, "PNC")
        cargar(_con_tour(_mudanza(), dia))

        c.igual(len(_tours(conn)), 2, "Opera lo manda en las dos mitades")
        _confirmar(conn)

        quedan = _tours(conn)
        c.igual(len(quedan), 1, "unida la estadia, el tour es UNO")
        if quedan:
            c.igual(quedan[0]["conf_no"], A, "y vive en la reserva ancla")
            c.igual(quedan[0]["pax"], 2, "con la gente contada una vez, no cuatro")

        # Y NO VUELVE EN LA SIGUIENTE SINCRONIZACION. El reporte sigue trayendolo en las
        # dos mitades: si la union solo corriera al confirmar, el duplicado reaparecia
        # media hora despues y nadie lo relacionaria con la mudanza.
        cargar(_con_tour(_mudanza(), dia))
        c.igual(len(_tours(conn)), 1, "ni vuelve cuando Opera lo manda otra vez")

        # Deshecho el cambio, cada reserva vuelve a ser suya y el tour de la otra mitad
        # regresa con la carga: unir no puede perder el tour de nadie.
        tramo = est.confirmados(conn)[0]["id"]
        est.deshacer(conn, tramo, "pruebas")
        conn.commit()
        cargar(_con_tour(_mudanza(), dia))
        c.igual(len(_tours(conn)), 2, "separadas otra vez, cada una tiene el suyo")


def al_unir_el_tour_no_se_pierde_lo_que_asigno_recepcion(c):
    """Recepcion asigna el guia sobre la mitad que tenga abierta, que puede ser la que
    se va. Borrar esa fila a secas obliga a asignarlo otra vez, y nadie se entera de que
    hay que hacerlo: el tour sale sin guia el dia del tour."""
    dia = HOY + datetime.timedelta(days=1)
    with _base() as conn:
        _catalogo_de_tours(conn, "PNC")
        cargar(_con_tour(_mudanza(), dia))

        # EL TRABAJO ESTA REPARTIDO ENTRE LAS DOS MITADES, que es lo que pasa de verdad:
        # el bote se eligio en Transporte cuando el huesped estaba en la 6 y el guia en
        # la Agenda cuando ya figuraba en la 8. Sobreviva la que sobreviva, no se puede
        # perder ninguno de los dos. Con el trabajo en una sola fila esta prueba pasaba
        # sin ejercitar el traspaso: ganaba justo la que ya lo tenia todo.
        conn.execute("INSERT OR IGNORE INTO guia (nombre) VALUES ('Andrey')")
        conn.execute("INSERT OR IGNORE INTO bote (nombre) VALUES ('Tiburon')")
        conn.execute("UPDATE tour_asignado SET bote_nombre = 'Tiburon' WHERE conf_no = ?",
                     (A,))
        conn.execute("UPDATE tour_asignado SET guia_nombre = 'Andrey', pax = 1, "
                     "pax_editado_a_mano = 1 WHERE conf_no = ?", (B,))
        conn.commit()
        _confirmar(conn)

        quedan = _tours(conn)
        c.igual(len(quedan), 1, "queda un solo tour")
        if quedan:
            c.igual(quedan[0]["guia_nombre"], "Andrey", "con el guia que ya se asigno")
            c.igual(quedan[0]["bote_nombre"], "Tiburon",
                    "y con el bote, que se habia elegido sobre la OTRA mitad")
            c.igual(quedan[0]["pax"], 1, "y con el pax corregido a mano")
            c.igual(quedan[0]["pax_editado_a_mano"], 1,
                    "marcado, para que la carga siguiente no lo devuelva a la habitacion")


def dos_salidas_distintas_el_mismo_dia_siguen_siendo_dos(c):
    """El limite de la regla. Un PNC privado y uno compartido el mismo dia son DOS
    salidas, cada una con su guia y su bote; unirlas dejaria gente sin cupo. Lo mismo
    con un tour partido en grupo A y grupo B."""
    dia = HOY + datetime.timedelta(days=1)
    otro = HOY + datetime.timedelta(days=2)
    with _base() as conn:
        _catalogo_de_tours(conn, "PNC", "SNK")
        lote = _mudanza()
        lote[0]["operacion"] = [_tour(dia, "PNC"), _tour(dia, "SNK")]
        lote[1]["operacion"] = [_tour(dia, "PNC", privado=True), _tour(otro, "PNC")]
        cargar(lote)
        _confirmar(conn)

        quedan = _tours(conn)
        c.igual(len(quedan), 4,
                "cuatro salidas distintas: no las une por ser de la misma estadia")

        # Y el grupo operativo tampoco se une: partir un tour en A y B es lo que se hace
        # cuando no cabe la gente en un guia.
        otro_iso = otro.isoformat()
        conn.execute("UPDATE tour_asignado SET grupo_operativo = 'B' WHERE conf_no = ? "
                     "AND tour_codigo = 'PNC' AND fecha = ?", (B, otro_iso))
        conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, "
                     "grupo_operativo, origen) VALUES (?,?,?,?,'A','PDF')",
                     (A, otro_iso, "PNC", 2))
        conn.commit()
        import estadias as est
        est.unificar_tours(conn)
        quedan = _tours(conn)
        c.igual(len([t for t in quedan if t["fecha"] == otro_iso]), 2,
                "el grupo A y el grupo B del mismo tour siguen siendo dos")

        # DOS FILAS IGUALES DE LA MISMA RESERVA NO SE TOCAN. Eso no lo trajo la mudanza:
        # es un problema de donde se escriben, y taparlo aqui lo deja vivo y sin sintoma.
        # La decision queda fijada para que nadie la cambie sin querer al ampliar la regla.
        conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, "
                     "grupo_operativo, origen) VALUES (?,?,?,?,'A','PDF')",
                     (A, otro_iso, "SNK", 2))
        conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, "
                     "grupo_operativo, origen) VALUES (?,?,?,?,'A','PDF')",
                     (A, otro_iso, "SNK", 2))
        conn.commit()
        est.unificar_tours(conn)
        c.igual(len([t for t in _tours(conn) if t["tour_codigo"] == "SNK"
                     and t["fecha"] == otro_iso]), 2,
                "las dos de la misma reserva se quedan: ese duplicado es de otra cosa")


def _bt(conn, conf_no, dia, hora, nota=None):
    conn.execute("INSERT INTO traslado_extra (conf_no, fecha, hora, nota, origen) "
                 "VALUES (?,?,?,?,'Opera')", (conf_no, dia.isoformat(), hora, nota))


def _corridas_extra(conn, dia):
    import traslados as tr
    return [g for g in tr.corridas(conn, dia.isoformat(), dia.isoformat())
            if g.get("tipo") == "extra"]


def el_bote_extra_no_se_parte_en_dos_corridas(c):
    """La misma forma que los tours, pero duele distinto: Transporte arma una corrida
    por CUARTO, asi que el duplicado no sale como una linea repetida sino como DOS
    corridas —la 6 y la 8— a la misma hora del mismo dia. Dos botes apartados y dos
    capitanes buscados para un viaje que es uno."""
    dia = HOY + datetime.timedelta(days=1)
    with _base(_mudanza()) as conn:
        _bt(conn, A, dia, "14:00", "Clientes solicitan BT para tour con Pacheco")
        _bt(conn, B, dia, "14:00", None)
        conn.commit()

        c.igual(len(_corridas_extra(conn, dia)), 2, "sin unir, Transporte ve dos botes")
        _confirmar(conn)

        corridas = _corridas_extra(conn, dia)
        c.igual(len(corridas), 1, "unida la estadia, es UN bote a las 14:00")
        if corridas:
            c.igual(corridas[0]["pax"], 2, "con la gente contada una vez")
        queda = [dict(t) for t in conn.execute("SELECT * FROM traslado_extra")]
        c.igual(len(queda), 1, "y una sola fila")
        if queda:
            c.cierto("Pacheco" in (queda[0]["nota"] or ""),
                     "con la nota que explica el viaje, aunque viniera en la otra mitad")

        # DOS HORAS DISTINTAS SON DOS VIAJES. Es el limite de la regla.
        #
        # Va en la OTRA mitad a proposito: el de las 14:00 quedo en el ancla, y dos filas
        # de la misma reserva no las toca la union. Poniendolo ahi la prueba no ejercitaba
        # nada y pasaba aunque la hora desapareciera de la llave.
        _bt(conn, B, dia, "18:00")
        conn.commit()
        import estadias as est
        est.unificar_traslados_extra(conn)
        c.igual(len([t for t in conn.execute("SELECT * FROM traslado_extra")]), 2,
                "el de las 18:00 no se une con el de las 14:00")


def al_unir_el_bote_no_se_pierde_el_capitan_ya_elegido(c):
    """Quien lleva la corrida se guarda en `traslado`, y esa llave lleva el NUMERO DE
    CUARTO. Borrando la fila de la habitacion nueva se perdia el capitan que alguien ya
    eligio para «la 8 a las 14:00», sin ningun aviso: el dia del viaje no habria bote."""
    dia = HOY + datetime.timedelta(days=1)
    with _base(_mudanza()) as conn:
        _bt(conn, A, dia, "14:00")
        _bt(conn, B, dia, "14:00")
        # El capitan se eligio sobre la corrida de la habitacion NUEVA; el ancla es la
        # vieja, asi que sin mirar esto ganaria la 6 y el capitan quedaria colgando.
        conn.execute("INSERT OR IGNORE INTO capitan (nombre) VALUES ('Chepe')")
        conn.execute("INSERT INTO traslado (fecha, tipo, punto, hora, capitan_nombre) "
                     "VALUES (?,'extra','08','14:00','Chepe')", (dia.isoformat(),))
        conn.commit()
        _confirmar(conn)

        queda = [dict(t) for t in conn.execute("SELECT * FROM traslado_extra")]
        c.igual(len(queda), 1, "queda un solo bote")
        if queda:
            c.igual(str(queda[0]["conf_no"]), B,
                    "y es el de la corrida que ya tiene capitan, no el del ancla")
        corridas = _corridas_extra(conn, dia)
        if corridas:
            c.igual(corridas[0].get("capitan_nombre") or corridas[0].get("capitan"),
                    "Chepe", "el capitan sigue puesto en la corrida que queda")


def la_union_se_hace_en_los_datos_y_no_en_cada_pantalla(c):
    """Si cada pantalla tuviera que acordarse de agrupar por estadia, la que se olvidara
    contaria doble en silencio. Son seis sitios que leen el mismo tour."""
    import estadias as est
    fuente = inspect.getsource(est.avisar)
    c.cierto("unificar_tours(" in fuente,
             "se unen desde avisar, que corre en los cinco caminos")
    c.cierto("unificar_traslados_extra(" in fuente,
             "y los botes extra por el mismo sitio, no en otro camino aparte")

    with open(os.path.join(RAIZ, "backend", "loader.py"), encoding="utf-8") as f:
        cargador = f.read()
    c.cierto("estadias.avisar(conn)" in cargador,
             "y la carga de Opera pasa por ahi: el duplicado lo trae el reporte")

    # La agenda NO agrupa por estadia, y es correcto: si lo hiciera, seria la segunda
    # regla diciendo lo mismo, y el dia que una de las dos cambie dirian cosas distintas.
    servidor = _fuente()
    # Se corta desde el `def`, no desde el decorador: el decorador EMPIEZA por «@app.»,
    # asi que buscando el siguiente «def |@app.» desde ahi el corte cae en la primera
    # linea y el cuerpo sale vacio. La comprobacion pasaria o fallaria por el corte.
    i = servidor.find("def agenda(fecha")
    sig = re.search(r"\n(?=def |@app\.)", servidor[i:]) if i > 0 else None
    cuerpo = servidor[i:i + sig.start()] if sig else ""
    c.cierto(len(cuerpo) > 500, "se encuentra el cuerpo de la agenda")
    c.cierto('key = r["conf_no"]' in cuerpo,
             "la agenda sigue agrupando por reserva: la union ya paso antes")


def el_aviso_de_la_pregunta_tambien_se_cierra_al_confirmar(c):
    import estadias as est
    with _base(_mudanza(dia_del_cambio=2)) as conn:
        abiertos = lambda: conn.execute(  # noqa: E731
            "SELECT COUNT(*) n FROM alerta WHERE tipo = ? AND resuelto = 0",
            (est.TIPO_AVISO,)).fetchone()["n"]
        c.igual(abiertos(), 1, "mientras no se conteste, el aviso esta puesto")
        _confirmar(conn)
        c.igual(abiertos(), 0, "y al confirmar desaparece")


def la_pregunta_del_mismo_cuarto_no_se_redacta_como_una_mudanza(c):
    """«¿La hab. 26 se pasa a la 26?» no se entiende, y lo que no se entiende no se
    contesta: el aviso se queda ahi y ensena a no mirar los avisos. Es contra lo que
    esta escrito medio este modulo.
    """
    import estadias as est
    with _base(_noche_adicional(dia_del_empalme=2)) as conn:
        avisos = comun.alertas(conn, est.TIPO_AVISO)
        c.igual(len(avisos), 1, "el aviso del empalme esta puesto")
        if avisos:
            c.cierto("se pasa a la" not in avisos[0],
                     "no dice que se muda: no se muda a ningun lado")
            c.cierto("sin salir" in avisos[0],
                     "dice lo unico que hay que decidir, que es que NO sale")
            c.cierto("26" in avisos[0], "y de que habitacion se habla")

    with _base(_mudanza(dia_del_cambio=2)) as conn:
        avisos = comun.alertas(conn, est.TIPO_AVISO)
        c.cierto(bool(avisos) and "se pasa a la" in avisos[0],
                 "y la mudanza se sigue preguntando como una mudanza")


def la_pantalla_distingue_las_dos_formas(c):
    """La flecha «Hab. 26 → Hab. 26» dice dos veces lo mismo y calla lo unico que
    importa. Se mira la POSICION y no si el texto esta: una condicion que quede DESPUES
    de lo que tendria que envolver deja la pantalla igual de rota y la prueba en verde.
    """
    pantalla = _pantalla()
    c.cierto("¿Son una sola estadía?" in pantalla,
             "el titulo cubre las dos formas, no solo la mudanza")
    partes = pantalla.split("¿Son una sola estadía?")
    panel = partes[1].split("cambiosHab.confirmados")[0] if len(partes) > 1 else ""

    cond = panel.find("t.mismo_cuarto")
    flecha = panel.find("t.hacia.room_no")
    c.cierto(cond >= 0, "la pantalla usa lo que ya decidio el servidor")
    c.cierto(0 <= cond < flecha,
             "la pregunta por el cuarto va DELANTE: es la que decide si se dibuja "
             "la flecha al otro cuarto")
    c.cierto("sigue en la misma, sin salir" in panel,
             "y en vez de la flecha se dice que no sale")

    boton = panel.find("responderCambioHabitacion(${t.id}, true)")
    trozo = panel[boton:boton + 260] if boton > 0 else ""
    c.cierto("t.mismo_cuarto" in trozo,
             "el boton de «si» tambien se redacta segun el caso")
    c.cierto("es una sola estadía" in trozo and "cambio de habitación" in trozo,
             "con las dos redacciones, para no confirmar una mudanza que no existe")


# ---------------------------------------------------------------------------
# Lo que a proposito NO cambia
# ---------------------------------------------------------------------------

def housekeeping_sigue_viendo_dos_cuartos(c):
    """EL ERROR FACIL: que «es una sola estadia» termine queriendo decir «es uno solo de
    todo». La 6 hay que limpiarla y la 8 hay que prepararla; eso si son dos cosas."""
    import housekeeping
    fuente = inspect.getsource(housekeeping)
    c.cierto("estadias" not in fuente and "_est." not in fuente,
             "housekeeping no mira los cambios de habitacion, y es a proposito")

    with _base(_mudanza(), confirmado=True) as conn:
        cuartos = {r["room_no"] for r in conn.execute(
            "SELECT room_no FROM reserva WHERE res_status != 'CANCELADA'")}
        c.igual(cuartos, {"06", "08"}, "las dos habitaciones siguen existiendo")


# ---------------------------------------------------------------------------
# Las puertas
# ---------------------------------------------------------------------------

def las_puertas_del_cambio_estan_cerradas(c):
    """`exige(...)` es una dependencia de FastAPI: llamar la funcion en una prueba no
    comprueba NADA. Lo que se mira es como esta declarada."""
    import main
    puertas = [
        (main.cambios_de_habitacion, False, "ver los cambios pide permiso de Reservas"),
        (main.confirmar_cambio_habitacion, True, "confirmar pide permiso de escribir"),
        (main.descartar_cambio_habitacion, True, "descartar pide permiso de escribir"),
        (main.deshacer_cambio_habitacion, True, "deshacer pide permiso de escribir"),
        (main.ligar_cambio_habitacion, True, "ligar a mano pide permiso de escribir"),
        (main.habitaciones_para_mudar, False,
         "ver que cuartos quedan libres pide permiso de Reservas"),
        (main.mover_de_habitacion, True, "mover a otro cuarto pide permiso de escribir"),
    ]
    for fn, escribe, que in puertas:
        fuente = inspect.getsource(fn)
        c.cierto('exige("reservas"' in fuente, que)
        c.igual("escribir=True" in fuente, escribe, f"{que} — y solo lo que corresponde")

    # Que el error se entienda. Un `CambioInvalido` sin atrapar sale como un 500, y un
    # 500 en pantalla es «no se pudo guardar» sin decir por que — y recepcion reintenta.
    for fn in (main.confirmar_cambio_habitacion, main.ligar_cambio_habitacion,
               main.mover_de_habitacion):
        fuente = inspect.getsource(fn)
        c.cierto("CambioInvalido" in fuente and "400" in fuente,
                 f"{fn.__name__} contesta por que no se pudo, no un error pelado")


def la_decision_se_guarda_aunque_el_itinerario_falle(c):
    """LO QUE REPORTO EL LODGE, por el otro camino. Todo iba en UNA transaccion con el
    commit al final: si rearmar el itinerario reventaba, la excepcion salia por el
    `finally` sin commitear y SQLite revertia tambien la confirmacion. Recepcion tocaba
    «Si», la fila no se iba, y el motivo era un problema de otra cosa.

    Y hay con que reventar: en la base de verdad hay itinerarios editados a mano, con
    filas que el sistema no escribio.
    """
    import main
    import estadias as est

    fuente = inspect.getsource(main.confirmar_cambio_habitacion)
    antes = fuente.find("conn.commit()")
    despues = fuente.find("_consecuencias_del_cambio(")
    c.cierto(antes > 0 and despues > antes,
             "la decision se commitea ANTES de tocar ningun itinerario")

    helper = inspect.getsource(main._consecuencias_del_cambio)
    c.cierto("rollback()" in helper,
             "y si el itinerario falla se revierte solo esa parte")
    c.cierto("return 0, (" in helper or "aviso" in helper,
             "y se devuelve el motivo, en vez de tragarselo")

    # SE DEVUELVE LA CUENTA, NO LA LISTA. Mandando la lista, el mensaje de la pantalla
    # salia «[object Object] itinerario(s) rehechos» — y salia igual con cero rehechos,
    # porque una lista vacia en JavaScript es verdadera.
    c.cierto("len(hechos)" in helper, "el servidor manda cuantos, no cuales")
    pantalla = _pantalla()
    i = pantalla.find("function _itinsRehechos")
    bloque = pantalla[i:i + 300] if i > 0 else ""
    c.cierto("Number(" in bloque, "y la pantalla lo trata como numero")
    c.igual(pantalla.count("${d.itinerarios}"), 0,
            "no queda ningun sitio que imprima la lista cruda")

    # El camino de verdad: se rompe el itinerario a proposito y la decision tiene que
    # quedar igual. Se rompe con `filas_json` ilegible, que es exactamente lo que hace
    # fallar el `json.loads` de _rehacer_itinerarios.
    with _base(_mudanza()) as conn:
        pend = est.pendientes(conn)
        conn.execute(
            """INSERT OR REPLACE INTO itinerario
               (conf_no, nombre_bienvenida, filas_json, editado)
               VALUES (?,?,?,1)""", (A, "Smith", "{esto no es json}"))
        conn.commit()

        hechos, aviso = main._consecuencias_del_cambio(conn, [A], "prueba")
        c.igual(hechos, 0, "el itinerario no se pudo rearmar")
        c.cierto(bool(aviso), "y se dice por que, con un texto para recepcion")

        # La decision no se toco: es lo unico que importaba de esta prueba.
        est.confirmar(conn, pend[0]["id"], "pruebas")
        conn.commit()
        hechos, aviso = main._consecuencias_del_cambio(conn, [A], "prueba")
        c.cierto(bool(aviso), "sigue fallando el itinerario")
        c.igual(est.cadena_de(conn, A), [A, B],
                "y la estadia quedo unida igual: la decision sobrevive al fallo")
        c.igual(len(est.pendientes(conn)), 0, "la pregunta ya no esta pendiente")


def confirmar_rehace_los_itinerarios_de_verdad(c):
    """Confirmar sin rehacer el itinerario deja la decision tomada y el documento viejo.
    Es el fallo de «existe pero no esta conectado», que en esta casa ya paso seis veces."""
    import main
    # Los cuatro caminos pasan por el MISMO sitio. Con la llamada copiada en cada uno,
    # el dia que se corrija algo —como la transaccion separada— se corrige en tres de
    # los cuatro, y el que falte no da error: hace la mitad del trabajo en silencio.
    for nombre in ("confirmar_cambio_habitacion", "deshacer_cambio_habitacion",
                   "ligar_cambio_habitacion", "mover_de_habitacion"):
        fuente = inspect.getsource(getattr(main, nombre))
        c.cierto("_consecuencias_del_cambio(" in fuente,
                 f"{nombre} rehace los itinerarios")
        c.cierto("_est.avisar(" in fuente, f"{nombre} actualiza los avisos")

    helper = inspect.getsource(main._consecuencias_del_cambio)
    c.cierto("_rehacer_itinerarios(" in helper, "y ahi es donde se rehacen")
    c.cierto("_limpiar_itinerarios_sueltos(" in helper,
             "y donde se borra el itinerario suelto de la mitad que ya no manda")

    # DESHACER NO LIMPIA, y es lo correcto: al separarlas cada reserva vuelve a tener el
    # suyo. Los otros tres si, porque dejan una sola ancla.
    for nombre in ("confirmar_cambio_habitacion", "ligar_cambio_habitacion",
                   "mover_de_habitacion"):
        fuente = inspect.getsource(getattr(main, nombre))
        c.cierto("limpiar=" in fuente,
                 f"{nombre} manda la cadena que hay que limpiar")
    c.igual("limpiar=" in inspect.getsource(main.deshacer_cambio_habitacion), False,
            "deshacer no limpia: cada reserva recupera su propio itinerario")


# ---------------------------------------------------------------------------
# La pantalla
# ---------------------------------------------------------------------------

def la_pantalla_pregunta_y_deja_contestar(c):
    pantalla = _pantalla()
    c.cierto("/api/estadias/cambios" in pantalla, "Reservas pide los cambios")
    c.cierto("responderCambioHabitacion(" in pantalla, "y se puede contestar")
    c.cierto("deshacerCambioHabitacion(" in pantalla, "y deshacer lo confirmado")

    i = pantalla.find("async function responderCambioHabitacion")
    bloque = pantalla[i:i + 900] if i > 0 else ""
    c.cierto("confirmar" in bloque and "descartar" in bloque,
             "el boton de si y el de no van a puertas distintas")
    c.cierto("loadReservas()" in bloque,
             "y la pantalla se recarga: si no, la pregunta contestada sigue ahi")

    # Deshacer PREGUNTA antes. Puede partir un itinerario ya mandado, y eso no puede
    # pasar por rozar un boton que esta al lado de los demas.
    j = pantalla.find("async function deshacerCambioHabitacion")
    c.cierto(j > 0 and "confirm(" in pantalla[j:j + 500],
             "deshacer avisa antes de separarlas")


def el_boton_manual_elige_un_huesped_y_un_cuarto_libre(c):
    """LA MITAD QUE IMPORTA CUANDO EL CAMBIO ES DE HOY. Sin esto, el caso del dano en la
    habitacion no tiene camino: no hay nada que detectar.

    Se elige UN HUESPED y UN CUARTO, en ese orden, que es como pasa de verdad: se sabe a
    quien hay que mover antes de saber a donde.
    """
    pantalla = _pantalla()
    c.cierto("abrirCambioHabitacion()" in pantalla, "hay un boton para marcarlo a mano")
    c.cierto("/api/estadias/cambios/mover" in pantalla, "que manda a la puerta de mover")
    c.cierto("/api/estadias/habitaciones?conf_no=" in pantalla,
             "y los cuartos salen del servidor, no de lo que haya en pantalla")

    i = pantalla.find("async function guardarCambioHabitacion")
    bloque = pantalla[i:i + 1200] if i > 0 else ""
    c.cierto("conf_no:" in bloque and "room_no:" in bloque,
             "manda la reserva y la habitacion")
    c.cierto("!C.reserva" in bloque and "!C.destino" in bloque,
             "y no deja mandar a medias, diciendo cual de las dos falta")

    # LAS OCUPADAS SE VEN PERO NO SE ELIGEN. Esconderlas deja la pregunta «¿y por que no
    # puedo usar la 12?» sin respuesta en pantalla, y entonces se contesta por radio.
    j = pantalla.find("function _cuartoDelCambioHTML")
    cuarto = pantalla[j:j + 1800] if j > 0 else ""
    c.cierto('h.estado === "libre" || h.estado === "entra"' in cuarto,
             "solo se puede elegir un cuarto libre, o uno donde entra la otra mitad")
    c.cierto("disabled" in cuarto, "la ocupada se dibuja pero no se puede tocar")
    c.cierto("h.nombre" in cuarto,
             "y dice quien esta adentro, para que se entienda por que no se puede")

    k = pantalla.find("function elegirCuartoDelCambio")
    elegir = pantalla[k:k + 500] if k > 0 else ""
    c.cierto('h.estado === "ocupada"' in elegir and "return" in elegir,
             "elegir una ocupada no hace nada, ni aunque se llame la funcion a mano")


# LA NOTA DE LAS HABITACIONES 24 Y 27 (30-12 → 05-01), con los nombres cambiados. Son
# dos reservas por habitación: la noche adicional del 30 y el paquete desde el 31.
NOTA_NOCHE_EXTRA = """Extension de reserva 1N + Pension completa
--------------------------------------------------
Entrada:  Via Drake Adventure Air @9:00 AM
Salida:
--------------------------------------------------
Rooming:
Ana Prueba A00000001
Luis Prueba A00000002
--------------------------------------------------
Operación:
30: IN
01:
RSV continua en la misma habitación
--------------------------------------------------
Notas:

Noche adicional para reserva principal {principal}
"""
NOTA_PAQUETE = """Paquete 5N/6D Inmersión Extendida
Pensión completa
 PNC + CIS + NW + C-EBT + SIR + SFH
--------------------------------------------------
Entrada:  Via Drake Adventure Air @9:00 AM
Salida: Via Drake Sansa RZ1069 @9:00 AM
--------------------------------------------------
Rooming:
Ana Prueba A00000001
Luis Prueba A00000002
--------------------------------------------------
Operación:
31: In
01: SFH / TNE
02: PNC 209329 / 204083
03: CIS
03: NW
04: SIR 209331
04: SPA
05: Out

Solicitan coordinar serv. de spa para el 01/03
-------------------------------------------------
Notas:
TIENEN CREDITO DEL TN POR CANCELACION
"""


def la_noche_adicional_que_la_nota_dice_se_confirma_sola(c):
    """LO REPORTO EL LODGE con las habitaciones 24 y 27: «se habia hecho una extension de
    noches… confundio fechas de tours y no jalaba la info al resumen (previsualizacion)».

    Eran DOS fallos en la misma estadia, y se prueban los dos hasta la previsualizacion:

      1. «02: PNC 209329 / 204083» —dos entradas del parque separadas por una barra— se
         tomaba por una nota con fecha («29 / 20» parecia un dd/mm) y el PNC del 2 de
         enero no existia. La 27, con «02: PNC 204083», si salia.
      2. La nota de la noche extra dice «Noche adicional para reserva principal X». El
         sistema lo detectaba con confianza ALTA y se quedaba esperando a que alguien lo
         confirmara; como nadie lo hizo, el 31 la habitacion salia ENTRANDO Y SALIENDO.
         Ahora ese caso —la nota cita una sola reserva, mismo cuarto, fechas pegadas— se
         confirma solo.

    Y como toda proteccion, se prueba como se esquiva: una mudanza a otro cuarto, una nota
    que cita dos reservas o una decision de recepcion NO se confirman ni se pisan solas.
    """
    import estadias as est
    import main
    import opera_mapeo as om

    NOCHE, PAQ = "600900001", "600900002"

    def par(cuarto_paquete="24", nota_extra=None):
        a = reserva(NOCHE, "24", "30-12-26", "31-12-26", estado="SALIO",
                    nombre_principal="Prueba/Quien Paga")
        b = reserva(PAQ, cuarto_paquete, "31-12-26", "05-01-27", estado="EN CASA",
                    nombre_principal="Prueba/Quien Duerme")
        om.incorporar_texto_de_nota(a, nota_extra or NOTA_NOCHE_EXTRA.format(principal=PAQ))
        om.incorporar_texto_de_nota(b, NOTA_PAQUETE)
        return [a, b]

    def resumen(dia):
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            return main._datos_del_resumen(dia)

    def en(d, clave):
        return sorted(str(x["conf_no"]) for x in d.get(clave) or [] if str(x["conf_no"]) in (NOCHE, PAQ))

    with _base(par()) as conn:
        # 1. LOS TOURS, CON SU DIA, CRUZANDO EL AÑO.
        tours = sorted((t["fecha"], t["tour_codigo"]) for t in conn.execute(
            "SELECT fecha, tour_codigo FROM tour_asignado WHERE conf_no = ?", (PAQ,)))
        c.cierto(("2027-01-02", "PNC") in tours,
                 "el PNC del 02 entra aunque lleve dos entradas separadas por una barra")
        for esperado in (("2027-01-01", "PESCA"), ("2027-01-01", "TREENET"),
                         ("2027-01-03", "SNORKEL"), ("2027-01-03", "NW"),
                         ("2027-01-04", "SIRENA")):
            c.cierto(esperado in tours, f"y {esperado[1]} el {esperado[0]}")
        c.cierto(all(f.startswith("2027-01") for f, _ in tours),
                 "ningun tour cae en diciembre: los dias 01-05 son de enero")
        notas = conn.execute("SELECT notas_operacion FROM reserva WHERE conf_no = ?",
                             (PAQ,)).fetchone()[0] or ""
        c.cierto("PNC" not in notas, "y el renglon del PNC ya no se aparta como nota")

        # 2. LA ESTADIA QUEDA UNIDA SOLA.
        c.igual(len(est.pendientes(conn)), 0, "no queda ninguna pregunta pendiente")
        c.igual([(x["desde"]["conf_no"], x["hacia"]["conf_no"], x["resuelto_por"])
                 for x in est.confirmados(conn)], [(NOCHE, PAQ, est.POR_LA_NOTA)],
                "la noche extra y el paquete son UNA estadia, confirmada por la nota")

        # HASTA LA PREVISUALIZACION.
        d31 = resumen("2026-12-31")
        c.igual(en(d31, "ingresos"), [], "el 31 la habitacion NO entra")
        c.igual(en(d31, "salidas"), [], "el 31 la habitacion NO sale")
        c.igual(en(d31, "en_casa"), [PAQ], "el 31 esta en casa")
        c.igual(en(resumen("2027-01-05"), "salidas"), [PAQ], "y sale el 05, una sola vez")
        pnc = [t for t in resumen("2027-01-02")["tours"] if t["tour_codigo"] == "PNC"]
        c.cierto(any(PAQ in str(t.get("reservas")) for t in pnc),
                 "la previsualizacion del 02 lleva a la habitacion en el PNC")

        # LA SIGUIENTE SINCRONIZACION no duplica nada ni deshace la union.
        cargar(par())
        c.igual(len(est.confirmados(conn)), 1, "otra carga de Opera deja la misma union")
        c.igual(conn.execute("SELECT COUNT(*) FROM tour_asignado WHERE conf_no = ? AND "
                             "tour_codigo = 'PNC'", (PAQ,)).fetchone()[0], 1,
                "y el PNC sigue siendo uno")

        # LAS QUE YA ESTABAN PENDIENTES ANTES DE ESTE ARREGLO (como en produccion): la
        # siguiente carga las confirma.
        conn.execute("UPDATE estadia_tramo SET estado = 'PENDIENTE', resuelto_por = NULL")
        conn.commit()
        c.igual(len(est.pendientes(conn)), 1, "(asi estaba: pendiente de confirmar)")
        cargar(par())
        c.igual(len(est.pendientes(conn)), 0,
                "la siguiente sincronizacion confirma la que estaba pendiente")

        # LA DECISION DE RECEPCION MANDA: lo que se deshace no vuelve a unirse solo.
        tramo = conn.execute("SELECT id FROM estadia_tramo").fetchone()[0]
        est.deshacer(conn, tramo, "recepcion")
        conn.commit()
        cargar(par())
        c.igual(len(est.confirmados(conn)), 0,
                "si recepcion la separo, la siguiente carga no la vuelve a unir")
        c.igual(len(resumen("2026-12-31")["salidas"]) >= 1, True,
                "(y entonces el 31 vuelve a contar la salida, como decidio recepcion)")

    # COMO SE ESQUIVA: una MUDANZA a otro cuarto sigue preguntandose.
    with _base(par(cuarto_paquete="27")) as conn:
        c.igual(len(est.confirmados(conn)), 0, "con cambio de cuarto no se confirma solo")
        c.igual(len(est.pendientes(conn)), 1, "se sigue preguntando a recepcion")

    # Y una nota que cita DOS reservas tampoco: ahi hay que elegir.
    otra = reserva("600900003", "24", "31-12-26", "03-01-27", estado="CANCELADA")
    dos = par(nota_extra=NOTA_NOCHE_EXTRA.format(principal=f"{PAQ} y 600900004"))
    cuarta = reserva("600900004", "25", "31-12-26", "03-01-27", estado="EN CASA",
                     nombre_principal="Otra/Persona")
    with _base(dos + [otra, cuarta]) as conn:
        c.igual(len(est.confirmados(conn)), 0, "si la nota cita dos reservas, no se elige sola")


def los_tours_se_agregan_en_toda_la_estadia_partida(c):
    """LO REPORTO EL LODGE (2026-12-30, hab. 24): «trato de agregar un tour para el 1 de
    enero de forma manual y no me lo permite». Dos reservas de Opera, la noche adicional
    del 30 al 31 y el paquete del 31 al 5; el itinerario ya las juntaba, pero agregar un
    tour miraba solo la reserva abierta y ofrecia del 30 al 31.

    Hasta el efecto: el tour queda en la reserva en que el huesped esta ESE dia (la
    Agenda le pone su cuarto), sale en el itinerario, y no se duplica desde la otra mitad.
    Y la forma de esquivarlo: dos reservas SIN ligar no se tratan como una estadia."""
    import asyncio
    import main
    import itinerario as itin
    from fastapi import HTTPException
    user = {"id": 1, "username": "recepcion", "rol": "admin", "permisos_json": "{}"}
    empalme = HOY + datetime.timedelta(days=5)
    iso = lambda d: d.isoformat()
    llegada, salida = empalme - datetime.timedelta(days=1), empalme + datetime.timedelta(days=3)
    dia_paquete = empalme + datetime.timedelta(days=1)

    def agregar(conf, codigo, dia):
        return asyncio.run(main.agregar_tour({"conf_no": conf, "tour_codigo": codigo, "fecha": iso(dia)},
                                             user=user))

    # SIN LIGAR, son dos huespedes: desde la primera no se agrega en la segunda.
    with _base(_noche_adicional(dia_del_empalme=5)) as conn:
        codigo = conn.execute("SELECT codigo FROM tour_catalogo WHERE activo = 1 "
                              "AND IFNULL(requiere_entrada_sinac, 0) = 0 ORDER BY codigo LIMIT 1").fetchone()[0]
        try:
            agregar(A, codigo, dia_paquete)
            c.cierto(False, "sin ligar, la primera reserva no deberia recibir un tour de la segunda")
        except HTTPException as e:
            c.igual(e.status_code, 400, "sin ligar, cada reserva tiene su estadia")

    with _base(_noche_adicional(dia_del_empalme=5), confirmado=True) as conn:
        # EL SELECTOR: la estadia entera, abriendo cualquiera de las dos.
        for conf in (A, B):
            it = main.obtener_itinerario(conf, user=user)
            c.igual((it["estadia_desde"], it["estadia_hasta"]), (iso(llegada), iso(salida)),
                    f"abriendo {conf}, el selector va de la llegada de la primera a la salida de la ultima")

        # AGREGAR desde la primera un dia de la segunda: entra, y va a la reserva del dia.
        r = agregar(A, codigo, dia_paquete)
        c.igual(r["status"], "ok", "el tour del paquete se agrega desde la noche adicional")
        fila = conn.execute("SELECT conf_no, origen FROM tour_asignado WHERE id = ?", (r["id"],)).fetchone()
        c.igual((fila[0], fila[1]), (B, "MANUAL"), "y queda en la reserva en que el huesped esta ese dia")
        it = main.obtener_itinerario(A, user=user)
        c.cierto(any(t["id"] == r["id"] for t in it["tours_reserva"]),
                 "la pantalla lo lista entre los tours de la estadia")
        c.cierto(any((f.get("dia") or "").strip() == itin._fecha_larga(iso(dia_paquete)) for f in it["filas"]),
                 "y sale en el itinerario del huesped")
        # EL DIA DEL EMPALME es de la que empieza.
        r2 = agregar(A, codigo, empalme)
        c.igual(conn.execute("SELECT conf_no FROM tour_asignado WHERE id = ?", (r2["id"],)).fetchone()[0], B,
                "el dia del empalme el tour va a la reserva que empieza")
        # NO SE DUPLICA desde la otra mitad.
        try:
            agregar(B, codigo, dia_paquete)
            c.cierto(False, "el mismo tour el mismo dia no deberia agregarse otra vez desde la otra mitad")
        except HTTPException as e:
            c.igual(e.status_code, 409, "el mismo tour el mismo dia se rechaza aunque se pida desde la otra mitad")
        # Y AUNQUE EL QUE YA ESTA VIVA EN LA OTRA MITAD: Opera le puso a la noche adicional
        # un tour el dia del empalme, que hoy iria a la segunda reserva.
        otro = conn.execute("SELECT codigo FROM tour_catalogo WHERE activo = 1 AND codigo != ? "
                            "AND IFNULL(requiere_entrada_sinac, 0) = 0 ORDER BY codigo LIMIT 1",
                            (codigo,)).fetchone()[0]
        conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, origen) "
                     "VALUES (?, ?, ?, 2, 'PDF')", (A, iso(empalme), otro))
        conn.commit()
        try:
            agregar(A, otro, empalme)
            c.cierto(False, "un tour que ya esta en la otra mitad ese dia no deberia duplicarse")
        except HTTPException as e:
            c.igual(e.status_code, 409, "el que ya esta en la otra mitad ese dia tambien cuenta como repetido")
        # FUERA DE LA ESTADIA ENTERA sigue sin entrar.
        for dia, que in ((salida + datetime.timedelta(days=1), "despues de la salida"),
                         (llegada - datetime.timedelta(days=1), "antes de la llegada")):
            try:
                agregar(A, codigo, dia)
                c.cierto(False, f"un tour {que} no deberia entrar")
            except HTTPException as e:
                c.igual(e.status_code, 400, f"un tour {que} de la estadia entera se rechaza")

        # MOVER un tour de la primera a un dia de la segunda: entra, y se queda en su reserva
        # (uno que vino de Opera lo rehace la sincronizacion de SU reserva).
        cur = conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, origen) "
                           "VALUES (?, ?, ?, 2, 'PDF')", (A, iso(llegada), codigo))
        conn.commit()
        movido = main.cambiar_fecha_tour(cur.lastrowid, iso(salida - datetime.timedelta(days=1)), user=user)
        c.igual(movido["status"], "ok", "un tour de la noche adicional se mueve a un dia del paquete")
        c.igual(conn.execute("SELECT conf_no FROM tour_asignado WHERE id = ?", (cur.lastrowid,)).fetchone()[0], A,
                "y se queda en su reserva")

        # LA AGENDA ofrece en cada tour la estadia entera.
        filas = main.agenda(desde=iso(llegada), hasta=iso(salida), user=user)
        de_a = [f for f in filas if str(f.get("conf_no")) == A]
        c.cierto(bool(de_a) and (de_a[0]["estadia_desde"], de_a[0]["estadia_hasta"]) == (iso(llegada), iso(salida)),
                 "la Agenda deja mover el tour de la primera mitad a cualquier dia de la estadia")

    # CON CAMBIO DE CUARTO, el tour del dia nuevo va a la reserva del cuarto nuevo.
    with _base(_mudanza(dia_del_cambio=5), confirmado=True) as conn:
        r = agregar(A, codigo, HOY + datetime.timedelta(days=6))
        fila = conn.execute("SELECT ta.conf_no, r.room_no FROM tour_asignado ta JOIN reserva r "
                            "ON r.conf_no = ta.conf_no WHERE ta.id = ?", (r["id"],)).fetchone()
        c.igual((fila[0], fila[1]), (B, "08"), "despues de la mudanza, el tour sale con el cuarto nuevo")


PRUEBAS = [
    # Que el sistema sospeche
    uno_sale_y_otro_entra_con_el_mismo_nombre,
    la_noche_adicional_en_el_mismo_cuarto_si_se_pregunta,
    dos_huespedes_distintos_en_el_mismo_cuarto_no_se_unen,
    la_mudanza_sigue_sabiendo_que_cambia_de_cuarto,
    dos_familias_con_el_mismo_apellido_no_se_unen,
    el_mismo_nombre_escrito_de_dos_maneras_si_se_propone,
    la_nota_que_cita_la_otra_reserva_pesa_mas,
    la_nota_de_la_noche_adicional_la_caza_sin_el_nombre,
    una_nota_que_solo_cita_otra_reserva_no_une_nada,
    una_nota_de_continuacion_que_apunta_lejos_no_une_nada,
    la_nota_al_reves_igual_sale_en_orden,
    la_nota_escrita_del_lado_equivocado_igual_sale_en_orden,
    una_pregunta_que_ya_no_se_puede_contestar_no_se_muestra,
    lo_descartado_no_se_vuelve_a_preguntar,
    lo_confirmado_tampoco_se_vuelve_a_preguntar,
    la_carga_de_opera_deja_la_pregunta_hecha,
    el_aviso_sale_desde_antes_del_dia_del_cambio,
    # Lo que no se puede ligar
    una_estadia_no_puede_continuar_en_si_misma,
    la_que_sigue_no_puede_entrar_antes,
    una_cancelada_no_es_parte_de_ninguna_estadia,
    una_reserva_no_continua_en_dos_cuartos,
    la_estadia_no_puede_dar_vueltas_sobre_si_misma,
    # El bote y la hoja del dia
    el_dia_del_cambio_no_entra_ni_sale_nadie,
    la_habitacion_de_la_noche_adicional_deja_de_entrar_y_salir,
    si_opera_cancela_la_otra_mitad_vuelve_a_haber_viaje,
    la_regla_esta_escrita_una_sola_vez,
    el_que_se_muda_igual_desayuna,
    # El comedor
    no_hay_una_segunda_cena_de_bienvenida,
    la_rotacion_del_comedor_no_se_reinicia,
    la_estadia_completa_decide_cuantas_noches_quedan,
    sin_confirmar_el_comedor_sigue_viendo_dos_reservas,
    # El itinerario
    el_huesped_recibe_un_solo_itinerario,
    el_itinerario_dice_que_cambia_de_cuarto,
    el_itinerario_de_la_noche_adicional_no_dice_que_se_muda,
    el_itinerario_vive_en_la_primera_reserva,
    deshacerlo_devuelve_cada_reserva_a_lo_suyo,
    # Mover a un cuarto libre: el cambio de hoy
    solo_se_ofrecen_los_cuartos_que_estan_libres,
    un_cuarto_vendido_para_manana_no_esta_libre,
    mover_a_un_cuarto_libre_crea_la_reserva_que_falta,
    mover_a_un_cuarto_donde_ya_entra_alguien_liga_en_vez_de_inventar,
    la_reserva_que_crea_el_lodge_no_se_cancela_sola,
    cuando_opera_se_pone_al_dia_la_del_lodge_se_retira,
    el_traslape_no_llena_dos_cuartos_en_la_ocupacion,
    # La hoja del dia
    la_habitacion_nueva_sale_en_casa_en_la_hoja_del_dia,
    # Lo que cuelga de la reserva
    el_mismo_tour_no_sale_dos_veces_por_una_mudanza,
    al_unir_el_tour_no_se_pierde_lo_que_asigno_recepcion,
    dos_salidas_distintas_el_mismo_dia_siguen_siendo_dos,
    el_bote_extra_no_se_parte_en_dos_corridas,
    al_unir_el_bote_no_se_pierde_el_capitan_ya_elegido,
    la_union_se_hace_en_los_datos_y_no_en_cada_pantalla,
    # Los avisos que se cierran
    la_habitacion_deja_de_pedir_punto_de_embarque,
    el_cargador_no_pide_el_punto_de_una_mudanza_confirmada,
    el_aviso_de_la_pregunta_tambien_se_cierra_al_confirmar,
    la_pregunta_del_mismo_cuarto_no_se_redacta_como_una_mudanza,
    la_pantalla_distingue_las_dos_formas,
    # Lo que no cambia
    housekeeping_sigue_viendo_dos_cuartos,
    # Las puertas y la pantalla
    las_puertas_del_cambio_estan_cerradas,
    la_decision_se_guarda_aunque_el_itinerario_falle,
    confirmar_rehace_los_itinerarios_de_verdad,
    la_pantalla_pregunta_y_deja_contestar,
    el_boton_manual_elige_un_huesped_y_un_cuarto_libre,
    # Los tours de una estadia partida
    los_tours_se_agregan_en_toda_la_estadia_partida,
    la_noche_adicional_que_la_nota_dice_se_confirma_sola,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Cambio de habitacion", PRUEBAS))
