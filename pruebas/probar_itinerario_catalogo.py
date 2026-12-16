"""La descripcion del itinerario se escribe en el Catalogo, no en el codigo.

POR QUE ESTA SUITE. Hasta ahora el texto que el huesped lee de cada tour -- el nombre de
la actividad, la duracion, la hora de encuentro, que llevar -- vivia escrito dentro de
catalogo_itinerario.py. O sea que corregir una descripcion exigia tocar un archivo y
desplegar. Y entonces no se corregia: recepcion la arreglaba a mano en cada itinerario,
una reserva por vez. Eso es trabajo repetido y, peor, sale distinto cada vez -- dos
huespedes del mismo tour reciben dos documentos que no dicen lo mismo.

Lo que hay que fijar, y lo que cuesta si se rompe:

  · VACIO QUIERE DECIR «EL TEXTO DE SIEMPRE». Es lo que hace que esto se pueda desplegar
    sin tocar ningun tour: el dia que se encienda, las 22 fichas escritas en el archivo
    tienen que seguir saliendo iguales. Si vacio pisara con vacio, todos los itinerarios
    del hotel saldrian en blanco de una sola vez y nadie lo veria hasta que un huesped
    abriera el suyo.
  · CAMPO POR CAMPO Y NO TODO O NADA. Casi siempre lo que hay que corregir es UNA cosa
    -- la hora de encuentro. Obligar a reescribir el bloque entero para cambiar una linea
    termina en bloques a medio llenar, que es peor que el texto viejo.
  · LO ESCRITO LLEGA AL DOCUMENTO DEL HUESPED. Es la unica razon de ser de todo esto. Si
    se escribe en la pantalla y no sale en el PDF, el trabajo se hizo dos veces y el
    huesped lee lo viejo. Por eso se prueba el camino COMPLETO -- catalogo, base,
    consulta, fila del itinerario -- y no solo que la funcion acepte el argumento.
  · LA INFORMACION EXTRA ES UNA FILA, no una pantalla nueva. Recogida de equipaje, cambio
    de habitacion: mismas columnas que cualquier fila del itinerario, escrita una vez y
    jalada igual en cada reserva. Escrita a mano cada vez sale con otra hora y otra
    redaccion, y el huesped recibe un documento que no parece del mismo hotel.
"""
import contextlib
import inspect
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _pantalla():
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        return f.read()


def _modulos():
    """Base limpia y SIN conexion abierta. Devuelve (catalogo_itinerario, itinerario).

    Sin conexion porque en Windows una que quede abierta impide borrar el archivo, y la
    prueba siguiente muere al pedir su base limpia -- con un error que no dice nada de lo
    que se estaba probando.
    """
    comun.base_limpia().close()
    import catalogo_itinerario as cat
    import itinerario as itin
    return cat, itin


@contextlib.contextmanager
def _base():
    """Lo mismo, con una conexion abierta, y se cierra pase lo que pase.

    Es un `with` y no una conexion suelta porque si una prueba revienta a mitad, la
    conexion abierta hace fallar a TODAS las siguientes con un PermissionError de
    Windows -- y ahi ya no se ve cual fue la que se rompio de verdad.
    """
    cat, itin = _modulos()
    conn = comun.conexion()
    try:
        yield conn, cat, itin
    finally:
        conn.close()


def _reserva_con_tour(conn, codigo, conf_no="9001"):
    """Una reserva de dos noches con UN tour asignado el dia de enmedio."""
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                res_status, adl, chl)
           VALUES (?,?,?,?,?,?,?,?)""",
        (conf_no, "20", "Ana Prueba", "10-09-26", "12-09-26", "POR INGRESAR", 2, 0))
    conn.execute(
        "INSERT INTO tour_asignado (conf_no, fecha, tour_codigo) VALUES (?,?,?)",
        (conf_no, "11-09-26", codigo))
    conn.commit()
    return conf_no


# ---------------------------------------------------------------------------
# Lo que se escribe en el catalogo manda sobre lo que dice el archivo
# ---------------------------------------------------------------------------

def sin_escribir_nada_sale_el_texto_de_siempre(c):
    """LA PRUEBA QUE PERMITE DESPLEGAR ESTO. El dia que se encienda, los 22 tours que ya
    tienen ficha escrita en el archivo tienen que salir IGUALES que ayer.

    Si vacio pisara con vacio, todos los itinerarios del hotel quedarian en blanco de una
    sola vez -- y nadie lo veria hasta que un huesped abriera el suyo."""
    cat, _itin = _modulos()

    for codigo in cat.TOURS_ITINERARIO:
        antes = cat.texto_tour(codigo)
        # Las tres formas de «no hay nada escrito» que puede traer la base: la columna
        # sin migrar (None), la fila guardada vacia ('') y el espacio que deja quien abre
        # el campo y lo vuelve a cerrar.
        for ficha in (None,
                      {"nombre": None, "duracion": None, "horario": None, "detalles": None},
                      {"nombre": "", "duracion": "", "horario": "", "detalles": ""},
                      {"nombre": "   ", "duracion": "\n", "horario": " ", "detalles": "\t"}):
            c.igual(cat.texto_tour(codigo, ficha=ficha), antes,
                    f"{codigo} sin nada escrito sale igual que siempre")


def lo_escrito_pisa_al_archivo_campo_por_campo(c):
    """CAMPO POR CAMPO Y NO TODO O NADA. Lo que casi siempre hay que corregir es UNA
    cosa; obligar a reescribir el bloque entero para cambiar una linea termina en bloques
    a medio llenar, que es peor que el texto viejo."""
    cat, _itin = _modulos()
    viejo = cat.texto_tour("PNC")

    solo_detalles = cat.texto_tour("PNC", ficha={"detalles": "Bring rubber boots."})
    c.igual(solo_detalles["detalles"], "Bring rubber boots.", "lo escrito manda")
    c.igual(solo_detalles["nombre"], viejo["nombre"], "y lo que no se toco no cambia")
    c.igual(solo_detalles["duracion"], viejo["duracion"], "la duracion tampoco")
    c.igual(solo_detalles["horario"], viejo["horario"], "ni el horario")

    solo_nombre = cat.texto_tour("PNC", ficha={"nombre": "Corcovado Day Hike"})
    c.igual(solo_nombre["nombre"], "Corcovado Day Hike", "el nombre se puede cambiar solo")
    c.igual(solo_nombre["detalles"], viejo["detalles"], "sin arrastrar los detalles")

    solo_duracion = cat.texto_tour("PNC", ficha={"duracion": "8 hours"})
    c.igual(solo_duracion["duracion"], "8 hours", "y la duracion sola tambien")
    c.igual(solo_duracion["nombre"], viejo["nombre"], "sin tocar el nombre")


def los_saltos_de_linea_se_conservan(c):
    """EL NOMBRE SE IMPRIME EN DOS RENGLONES y las recomendaciones en varios. Aplastar
    los saltos dejaria el itinerario en un parrafo corrido -- que es exactamente lo que
    hace un .split()/.join() puesto «para limpiar»."""
    cat, _itin = _modulos()
    d = cat.texto_tour("PNC", ficha={
        "nombre": "Hike in Corcovado National Park\nLa Leona Station",
        "detalles": "Bring:\n· hiking shoes\n· water"})
    c.igual(d["nombre"].count("\n"), 1, "el nombre sigue en dos renglones")
    c.igual(d["detalles"].count("\n"), 2, "y los detalles en tres")
    # Solo se recortan los BORDES: el espacio de adentro es del texto.
    c.igual(cat.texto_tour("PNC", ficha={"duracion": "  6 hours  "})["duracion"],
            "6 hours", "los bordes si se recortan")


def el_horario_escrito_le_gana_al_del_archivo(c):
    """SIRENA tiene DOS horarios en el archivo segun si el guia es del hotel o externo.
    Si alguien se tomo el trabajo de escribir el horario en la pantalla es porque ninguno
    de los dos servia, asi que el escrito gana -- tambien contra la variante."""
    cat, _itin = _modulos()
    hotel = cat.texto_tour("SIRENA")["horario"]
    externo = cat.texto_tour("SIRENA", guia_es_externo=True)["horario"]
    c.cierto(hotel != externo, "el archivo todavia distingue las dos variantes")

    escrito = "Meeting at the main dock at 5:15 a.m."
    for es_externo in (False, True):
        d = cat.texto_tour("SIRENA", guia_es_externo=es_externo,
                           ficha={"horario": escrito})
        c.igual(d["horario"], escrito,
                f"lo escrito gana con guia {'externo' if es_externo else 'del hotel'}")


def escribir_la_hora_apaga_el_aviso_de_revisar(c):
    """LOS TOURS DE HORA MANUAL salen marcados para revisar porque su ficha trae «___».
    Escribirles la hora en el catalogo es justamente completarlos: seguir pidiendo que
    alguien los revise despues de eso es pedir trabajo que ya se hizo."""
    cat, _itin = _modulos()
    c.cierto(cat.texto_tour("COOKING")["requiere_revision"],
             "sin hora, COOKING pide revision")

    d = cat.texto_tour("COOKING", ficha={"horario": "Cooking class at 4:00 p.m."})
    c.igual(d["horario"], "Cooking class at 4:00 p.m.", "sale la hora escrita")
    c.cierto(not d["requiere_revision"], "y ya no hay nada que revisar")

    # SE MIRA LO QUE QUEDO EN EL TEXTO, no lo que se recibio: un horario escrito que
    # todavia deja el hueco sigue incompleto, y el hueco lo rellena la hora del catalogo.
    con_hueco = cat.texto_tour("COOKING", ficha={"horario": "Cooking class at ___"})
    c.cierto(con_hueco["requiere_revision"], "un hueco escrito a mano sigue pidiendo hora")
    rellenado = cat.texto_tour("COOKING", ficha={"horario": "Cooking class at ___"},
                               horario_del_catalogo="16:00")
    c.igual(rellenado["horario"], "Cooking class at 4:00 p.m.",
            "y la hora del catalogo lo rellena")
    c.cierto(not rellenado["requiere_revision"], "ya completo, no pide revision")


def un_tour_nuevo_se_puede_escribir_entero(c):
    """UN TOUR QUE NO ESTA EN EL ARCHIVO. Antes su itinerario salia con el codigo y un
    «___» hasta que alguien tocara el codigo fuente. Ahora se escribe en la pantalla, y
    cuando esta escrito deja de pedir revision -- porque ya esta completo."""
    cat, _itin = _modulos()
    c.cierto("TIROLESA" not in cat.TOURS_ITINERARIO, "no esta escrito en el archivo")

    pelado = cat.texto_tour("TIROLESA")
    c.cierto("___" in pelado["horario"], "sin catalogo sale el hueco")
    c.cierto(pelado["requiere_revision"], "y marcado para completar")

    d = cat.texto_tour("TIROLESA", ficha={
        "nombre": "Zipline Canopy Tour", "duracion": "3 hours",
        "horario": "Departure from the main lodge at 8:00 a.m.",
        "detalles": "Closed-toe shoes required."})
    c.igual(d["nombre"], "Zipline Canopy Tour", "sale lo escrito")
    c.igual(d["duracion"], "3 hours", "con su duracion")
    c.igual(d["horario"], "Departure from the main lodge at 8:00 a.m.", "y su horario")
    c.igual(d["detalles"], "Closed-toe shoes required.", "y sus detalles")
    c.cierto(not d["requiere_revision"], "escrito entero, no pide revision")

    # A MEDIO ESCRIBIR sigue marcado: lo que falta es justo lo que hay que revisar.
    medias = cat.texto_tour("TIROLESA", ficha={"nombre": "Zipline Canopy Tour"})
    c.igual(medias["nombre"], "Zipline Canopy Tour", "el nombre ya sale")
    c.cierto(medias["requiere_revision"], "pero sin hora sigue pidiendo revision")


def un_tour_privado_sigue_diciendo_privado(c):
    """«Private» ES LO QUE DISTINGUE el documento del huesped que pago privado del de la
    habitacion de al lado. Escribir la descripcion no puede borrarlo: si dice lo mismo
    que el compartido, parece que no se le reservo lo que pidio."""
    cat, _itin = _modulos()
    d = cat.texto_tour("PNC", privado=True, ficha={"nombre": "Corcovado Day Hike"})
    c.igual(d["nombre"], "Private Corcovado Day Hike", "la marca va delante de lo escrito")
    nuevo = cat.texto_tour("TIROLESA PRIVADO", ficha={"nombre": "Zipline Canopy Tour"})
    c.igual(nuevo["nombre"], "Private Zipline Canopy Tour",
            "tambien en un tour que no esta en el archivo")


# ---------------------------------------------------------------------------
# El camino completo: se escribe en el catalogo y sale en el documento
# ---------------------------------------------------------------------------

def lo_escrito_en_el_catalogo_llega_al_itinerario_del_huesped(c):
    """LA PRUEBA QUE IMPORTA. Las otras fijan la funcion; esta fija el CAMINO:
    catalogo -> base -> consulta -> fila del itinerario. Es donde ya se rompio antes --
    el horario del catalogo se guardaba y el itinerario seguia diciendo «___» porque
    nadie habia unido las dos tablas, y quien agregaba el tour daba el trabajo por
    terminado mientras el huesped recibia un documento sin hora."""
    with _base() as (conn, cat, itin):
        # PNC ya viene en el catalogo que arma init_db: es uno de los tours del lodge.
        conf = _reserva_con_tour(conn, "PNC")

        de_siempre = cat.texto_tour("PNC")["nombre"]
        filas = itin.construir_itinerario(itin.datos_de_reserva(conn, conf))[0]
        c.cierto(any(f["actividad"] == de_siempre for f in filas),
                 "sin escribir nada, el itinerario dice lo de siempre")

        conn.execute("""UPDATE tour_catalogo
                        SET itin_nombre = 'Corcovado Day Hike',
                            itin_detalles = 'Bring rubber boots and 2 L of water.'
                        WHERE codigo = 'PNC'""")
        conn.commit()

        datos = itin.datos_de_reserva(conn, conf)
        c.igual(datos["tours"][0]["itin_nombre"], "Corcovado Day Hike",
                "la consulta trae lo escrito")
        filas = itin.construir_itinerario(datos)[0]
        fila = [f for f in filas if f["actividad"] == "Corcovado Day Hike"]
        c.igual(len(fila), 1, "y la fila del itinerario lo dice")
        c.igual(fila[0]["detalles"], "Bring rubber boots and 2 L of water.",
                "con los detalles escritos")
        c.cierto(not any(f["actividad"] == de_siempre for f in filas),
                 "y ya no dice el texto viejo")


def un_tour_sin_fila_en_el_catalogo_no_desaparece(c):
    """EL LEFT JOIN. Un tour asignado que no tenga fila en tour_catalogo tiene que seguir
    saliendo en el documento del huesped -- con su hueco para completar, pero saliendo.
    Con un JOIN normal desapareceria sin avisar, que es la forma de fallar que nadie
    revisa."""
    with _base() as (conn, _cat, itin):
        # SE APAGA LA LLAVE FORANEA PARA PODER CREAR EL CASO. Hoy la tabla la exige, asi
        # que un tour sin fila en el catalogo no se puede insertar «de frente» -- pero si
        # existe en la base del lodge: son los que entraron antes de que la llave se
        # exigiera, y los que quedaron cuando alguien borro la fila del catalogo. Esos
        # son los que el LEFT JOIN protege.
        conn.execute("PRAGMA foreign_keys = OFF")
        conf = _reserva_con_tour(conn, "SIN_FICHA")
        conn.execute("PRAGMA foreign_keys = ON")

        datos = itin.datos_de_reserva(conn, conf)
        c.igual(len(datos["tours"]), 1, "el tour sigue ahi")
        c.igual(datos["tours"][0]["itin_nombre"], "",
                "sin fila en el catalogo, la descripcion llega vacia y no como NULL")
        filas = itin.construir_itinerario(datos)[0]
        c.cierto(any("Sin_Ficha" in f["actividad"] for f in filas),
                 "y aparece en el itinerario para que alguien lo complete")


def la_descripcion_se_le_pasa_de_verdad_a_la_ficha(c):
    """QUE LA COLUMNA EXISTA NO ES QUE SE USE. Esta prueba mira el codigo que une las dos
    cosas: si alguien quita el `ficha=` de construir_filas, la consulta sigue trayendo las
    columnas y la funcion sigue aceptandolas -- y el huesped sigue leyendo lo viejo sin
    que nada falle."""
    _cat, itin = _modulos()
    fuente = inspect.getsource(itin.construir_filas)
    c.cierto("ficha=" in fuente, "construir_filas le pasa la ficha a texto_tour")
    for campo in ("itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"):
        c.cierto(f't.get("{campo}")' in fuente,
                 f"y toma «{campo}» del tour, no de otro sitio")

    consulta = inspect.getsource(itin.datos_de_reserva)
    for campo in ("itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"):
        c.cierto(campo in consulta, f"y la consulta pide «{campo}»")
    # COALESCE y no a secas: una base sin la migracion devolveria NULL, y la ficha espera
    # vacio para decir «usa el de siempre».
    c.cierto(consulta.count("COALESCE(tc.itin_") == 4,
             "las cuatro con COALESCE, por si la base todavia no migro")


# ---------------------------------------------------------------------------
# La base: columnas y tabla
# ---------------------------------------------------------------------------

def la_base_tiene_donde_guardarlo(c):
    """LAS COLUMNAS NACEN VACIAS A PROPOSITO. Copiarles lo que hoy dice el archivo haria
    que, el dia que se corrija una descripcion ahi, las fichas ya copiadas siguieran
    diciendo lo viejo -- y nadie sabria por que dos tours iguales salen distintos."""
    with _base() as (conn, _cat, _itin):
        columnas = {f["name"]: f for f in
                    [dict(x) for x in conn.execute("PRAGMA table_info(tour_catalogo)")]}
        for campo in ("itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"):
            c.cierto(campo in columnas, f"tour_catalogo guarda «{campo}»")
            c.cierto(not columnas[campo]["notnull"], f"«{campo}» puede quedar vacia")

        conn.execute("""INSERT INTO tour_catalogo (codigo, nombre, max_pax_guia)
                        VALUES ('NUEVO', 'Nuevo', 8)""")
        conn.commit()
        fila = dict(conn.execute(
            "SELECT * FROM tour_catalogo WHERE codigo = 'NUEVO'").fetchone())
        for campo in ("itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"):
            c.igual(fila[campo], None, f"un tour nuevo nace sin «{campo}» escrito")

        # LA MIGRACION LA CORRE EL SERVIDOR EN CADA ARRANQUE, asi que la base que ya
        # tiene el lodge tambien gana las columnas: sin esto, esto funcionaria en una
        # base nueva y no en la unica que importa.
        import init_db
        nuevas = {(f[0], f[1]) for f in init_db.COLUMNAS_NUEVAS}
        for campo in ("itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"):
            c.cierto(("tour_catalogo", campo) in nuevas,
                     f"«{campo}» esta en la migracion, asi que la base del lodge la gana")


def la_informacion_extra_es_una_fila_del_itinerario(c):
    """MISMAS COLUMNAS QUE UNA FILA, porque es exactamente eso: una fila. Si fueran otras
    habria que convertirlas al jalarlas, y una conversion es un sitio mas donde el texto
    puede salir distinto del que se escribio."""
    with _base() as (conn, _cat, _itin):
        columnas = [dict(x)["name"]
                    for x in conn.execute("PRAGMA table_info(itin_extra)")]
        for campo in ("id", "nombre", "duracion", "horario", "detalles",
                      "orden", "activo"):
            c.cierto(campo in columnas, f"itin_extra guarda «{campo}»")

        conn.execute(
            """INSERT INTO itin_extra (nombre, horario, detalles)
               VALUES ('Luggage pick-up', 'At 7:00 a.m.', 'Leave bags by the door.')""")
        conn.commit()
        fila = dict(conn.execute("SELECT * FROM itin_extra").fetchone())
        c.igual(fila["activo"], 1, "nace activa")
        c.igual(fila["orden"], 0, "y sin orden escrito")


# ---------------------------------------------------------------------------
# Las puertas del servidor
# ---------------------------------------------------------------------------

def el_editor_del_catalogo_acepta_la_descripcion(c):
    """LOS NOMBRES TIENEN QUE COINCIDIR con los que manda la pantalla. Un campo que la
    pantalla manda y el servidor no acepta se guarda «bien» sin guardarse: no hay error,
    no hay aviso, y el texto se pierde al cerrar la ficha."""
    _cat, _itin = _modulos()
    import main

    editar = inspect.getsource(main.editar_tour)
    crear = inspect.getsource(main.crear_tour)
    pantalla = _pantalla()
    # Lo que la pantalla manda al EDITAR sale de EDITOR_CATALOGO.tour.
    bloque = pantalla[pantalla.find("const EDITOR_CATALOGO"):]
    bloque = bloque[:bloque.find("\nfunction editarFilaCatalogo")]
    en_pantalla = set(re.findall(r'id: "(itin_\w+)"', bloque))
    c.igual(en_pantalla,
            {"itin_nombre", "itin_duracion", "itin_horario", "itin_detalles"},
            "la ficha del tour ofrece los cuatro campos")
    for campo in sorted(en_pantalla):
        c.cierto(f'"{campo}"' in editar, f"y el servidor acepta «{campo}» al editar")
        c.cierto(f'"{campo}"' in crear, f"y tambien al crear el tour")

    # CREAR TAMBIEN, y no solo editar: un tour nuevo no tiene texto en ningun lado, asi
    # que si la descripcion no entrara al crearlo su itinerario saldria con el codigo y
    # un «___» hasta que alguien se acordara de volver a abrir la ficha.
    envio = pantalla[pantalla.find("async function crearTour("):]
    envio = envio[:envio.find("\n}")]
    for campo in sorted(en_pantalla):
        c.cierto(campo in envio, f"la pantalla manda «{campo}» al crear")
    c.cierto("INSERT INTO tour_catalogo" in crear and "itin_detalles" in crear,
             "y el INSERT los escribe")

    # SE RECORTAN LOS BORDES Y NADA MAS: los saltos van adentro del texto.
    c.cierto('"itin_detalles": _texto' in editar,
             "pasan por _texto, que solo recorta los bordes")
    c.cierto(".replace(" not in envio.split("itin_nombre")[1][:400],
             "y la pantalla no los aplasta antes de mandarlos")


def la_informacion_extra_tiene_sus_puertas_y_estan_cerradas(c):
    """ESCRIBIR EN EL CATALOGO ES DE CATALOGO. Leerlo, tambien de Reservas: es desde ahi
    desde donde se jala a un itinerario, y si la lectura pidiera permiso de Catalogo,
    recepcion veria el boton y recibiria un 403 al tocarlo."""
    _cat, _itin = _modulos()
    import main

    rutas = {r.path: r for r in main.app.routes if hasattr(r, "path")}
    for ruta in ("/api/catalogo/itinerario-extra",
                 "/api/catalogo/itinerario-extra/{extra_id}/editar",
                 "/api/catalogo/itinerario-extra/{extra_id}/estado"):
        c.cierto(ruta in rutas, f"existe {ruta}")

    lectura = inspect.getsource(main.listar_itin_extra)
    c.cierto('exige("catalogo", "reservas")' in lectura,
             "leerla vale desde Catalogo y desde Reservas")
    c.cierto("escribir=True" not in lectura, "pero leer no exige poder escribir")
    for nombre in ("crear_itin_extra", "editar_itin_extra", "estado_itin_extra"):
        fuente = inspect.getsource(getattr(main, nombre))
        c.cierto('exige("catalogo", escribir=True)' in fuente,
                 f"{nombre} exige escribir en Catalogo")

    # NO PASA POR _editar_catalogo A PROPOSITO: ese editor RENOMBRA la llave y arrastra lo
    # que la mencione, porque en el resto del catalogo el nombre ES la llave primaria.
    # Aqui la llave es un numero que nadie escribe en ningun lado, y pasarle un payload
    # con «id» le haria intentar un renombre sobre una tabla que no conoce.
    c.cierto("_editar_catalogo(" not in inspect.getsource(main.editar_itin_extra),
             "editar la informacion extra no pasa por el editor que renombra llaves")


def una_fila_extra_se_crea_se_corrige_y_se_apaga(c):
    """APAGARLA NO LA BORRA. Lo que ya se puso en un itinerario se queda -- el huesped ya
    lo leyo, y hacerlo desaparecer del documento guardado seria mentirle al que lo abra
    manana."""
    _cat, _itin = _modulos()
    import main

    try:
        main.crear_itin_extra({"nombre": "   "}, user=None)
        c.cierto(False, "una fila sin nombre deberia rechazarse")
    except main.HTTPException as e:
        c.igual(e.status_code, 400, "sin nombre no se crea: es lo que se lee en la lista")

    d = main.crear_itin_extra(
        {"nombre": "Luggage pick-up", "horario": "At 7:00 a.m.",
         "detalles": "Please leave your bags by the door."}, user=None)
    extra_id = d["id"]
    c.igual([x["nombre"] for x in main.listar_itin_extra(user=None)],
            ["Luggage pick-up"], "y se puede jalar")

    d = main.editar_itin_extra(extra_id, {"horario": "At 6:30 a.m."}, user=None)
    c.igual(d["extra"]["horario"], "At 6:30 a.m.", "corregirla cambia lo corregido")
    c.igual(d["extra"]["nombre"], "Luggage pick-up", "y deja lo demas como estaba")

    main.estado_itin_extra(extra_id, activo=False, user=None)
    c.igual(main.listar_itin_extra(user=None), [],
            "apagada, deja de ofrecerse para jalar")
    c.igual(len(main.listar_itin_extra(todos=True, user=None)), 1,
            "pero sigue en el catalogo, para poder volver a encenderla")

    try:
        main.editar_itin_extra(9999, {"nombre": "x"}, user=None)
        c.cierto(False, "corregir algo que no existe deberia avisar")
    except main.HTTPException as e:
        c.igual(e.status_code, 404, "corregir lo que no existe da 404")


# ---------------------------------------------------------------------------
# La pantalla
# ---------------------------------------------------------------------------

def el_boton_de_jalar_del_catalogo_esta_conectado(c):
    """QUE EL BOTON EXISTA NO ES QUE FUNCIONE. Es el fallo que esta aplicacion ya cometio
    cinco veces: el texto esta, la funcion esta, y el onclick apunta a otro lado o el
    resultado se calcula y se tira. Aqui se sigue el hilo entero."""
    _cat, _itin = _modulos()
    pantalla = _pantalla()

    c.cierto('onclick="jalarDelCatalogoItin()">+ Del catálogo' in pantalla,
             "el boton del itinerario llama a la funcion")
    c.cierto("async function jalarDelCatalogoItin(" in pantalla, "y la funcion existe")

    abre = pantalla[pantalla.find("async function jalarDelCatalogoItin("):]
    abre = abre[:abre.find("\nfunction confirmarJalarItin")]
    c.cierto("/api/catalogo/itinerario-extra" in abre,
             "va a buscar la lista al servidor, no a una copia vieja")
    c.cierto("confirmarJalarItin()" in abre, "y su boton Agregar cierra el circulo")
    # SE ELIGE EL DIA DE LA ESTADIA, no se escribe: un dia escrito a mano con otro
    # formato queda fuera del orden por fecha y se imprime al final del documento.
    c.cierto("leerFilasItinerario()" in abre and "jal-dia" in abre,
             "los dias se ofrecen a partir de los que ya tiene el itinerario")
    c.cierto("No hay información extra en el catálogo" in abre,
             "y con el catalogo vacio se dice donde se crea, no se abre una lista vacia")

    pone = pantalla[pantalla.find("function confirmarJalarItin("):]
    pone = pone[:pone.find("\nfunction quitarFilaItinerario")]
    c.cierto("redibujarTablaItinerario(filas)" in pone, "y la tabla se vuelve a dibujar")
    c.cierto("window._itin.filas = filas" in pone,
             "guardando lo escrito hasta ahora, para no perder lo que ya habia")
    # LA FILA LLEVA LAS CINCO COLUMNAS que lee leerFilasItinerario: una que falte sale
    # vacia en el documento sin que nada avise. Se mira dentro del objeto que se arma, y
    # se acepta la forma corta de JavaScript (`{ dia }`) tanto como `dia: algo`.
    armado = pone[pone.find("const nueva = {"):]
    armado = armado[:armado.find("};") + 1]
    c.cierto(armado, "la fila nueva se arma en un objeto antes de colocarla")
    for campo in ("dia", "actividad", "duracion", "horario", "detalles"):
        c.cierto(re.search(rf"[{{,]\s*{campo}\s*[,:}}]", armado),
                 f"con «{campo}», como cualquier otra fila")

    # VA EN SU DIA Y NO AL FINAL DE TODO. Lo vio el lodge en la hab 22: una cena privada
    # del 18 se imprimia DEBAJO del dia de salida, que es el 19. El dia se elige de los
    # que el itinerario ya tiene, asi que hay donde colocarla y no hay excusa.
    c.cierto("splice(" in pone,
             "la fila se inserta en su sitio, no se empuja siempre al final")
    c.cierto(re.search(r"donde\s*>=\s*0.*splice.*else\s+filas\.push\(", pone, re.S),
             "y solo cae al final cuando NO se eligio dia: ahi no hay donde ponerla")
    c.cierto("departure day" in pone.lower(),
             "se queda delante del dia de salida, que cierra su dia (ver itinerario._tramo)")
    c.cierto("ordenar_filas" in pone,
             "y se dice que el servidor es quien manda en el orden al guardar")


def el_catalogo_deja_escribir_la_informacion_extra(c):
    """LA TARJETA NUEVA DEL CATALOGO, y que sus tres botones lleguen a algun lado."""
    _cat, _itin = _modulos()
    pantalla = _pantalla()

    carga = pantalla[pantalla.find("async function loadCatalogoAdmin("):]
    carga = carga[:carga.find("\nasync function cargarExtrasCatalogo")]
    c.cierto("Información extra del itinerario" in carga, "la tarjeta esta en el Catalogo")
    c.cierto("cargarExtrasCatalogo()" in carga,
             "y se llena al abrir la pantalla, no solo al tocar algo")
    c.cierto('onclick="mostrarFormExtra()"' in carga, "con su boton de crear")

    for funcion, llama, donde in (
            ("function filaExtraHTML(", "editarFilaExtra(", "la fila deja editar"),
            ("function filaExtraHTML(", "estadoExtra(", "y encender o apagar"),
            ("function mostrarFormExtra(", "crearExtra()", "el formulario crea"),
            ("function editarFilaExtra(", "guardarFilaExtra(", "y la edicion guarda")):
        trozo = pantalla[pantalla.find(funcion):]
        trozo = trozo[:trozo.find("\n}\n")]
        c.cierto(llama in trozo, donde)

    for nombre in ("cargarExtrasCatalogo", "filaExtraHTML", "mostrarFormExtra",
                   "crearExtra", "editarFilaExtra", "guardarFilaExtra", "estadoExtra"):
        c.cierto(f"function {nombre}(" in pantalla, f"{nombre} existe")

    # CADA FUNCION QUE ESCRIBE VUELVE A LEER del servidor: si se quedara con la copia de
    # memoria, la lista diria una cosa y la base otra hasta recargar la pagina.
    for nombre in ("crearExtra", "guardarFilaExtra", "estadoExtra"):
        trozo = pantalla[pantalla.find(f"function {nombre}("):]
        trozo = trozo[:trozo.find("\n}\n")]
        c.cierto("cargarExtrasCatalogo()" in trozo, f"{nombre} recarga la lista")
        c.cierto("/api/catalogo/itinerario-extra" in trozo,
                 f"{nombre} va al servidor de verdad")


def la_ficha_del_tour_deja_escribir_varias_lineas(c):
    """UN CAMPO DE UNA LINEA NO SIRVE: el nombre de la actividad se imprime en dos
    renglones y las recomendaciones en varios. En un <input> no se pueden ni escribir."""
    _cat, _itin = _modulos()
    pantalla = _pantalla()

    bloque = pantalla[pantalla.find("const EDITOR_CATALOGO"):]
    bloque = bloque[:bloque.find("\nfunction editarFilaCatalogo")]
    # CADA UNO DE LOS TRES, no «hay alguno»: con mirar si existe alguno, degradar uno
    # solo a campo de una linea pasaba la comprobacion sin que nadie se enterara -- y el
    # que se degrada es justo el que ya no se puede escribir.
    tipos = dict(re.findall(r'id: "(itin_\w+)", etiqueta: "[^"]*", tipo: "(\w+)"', bloque))
    for campo in ("itin_nombre", "itin_horario", "itin_detalles"):
        c.igual(tipos.get(campo), "bloque", f"«{campo}» se escribe en varias lineas")
    c.igual(tipos.get("itin_duracion"), "texto",
            "la duracion no: es «6 hours», y una caja grande invita a escribir un parrafo")

    editor = pantalla[pantalla.find("function editarFilaCatalogo("):]
    editor = editor[:editor.find("\nfunction cancelarFilaCatalogo")]
    c.cierto('c.tipo === "bloque"' in editor, "y el editor sabe dibujarlos")
    c.cierto("<textarea" in editor, "como caja de varias lineas")

    # Y QUE LO ESCRITO SE LEA AL GUARDAR: un textarea que el guardado no mire deja al
    # usuario escribiendo en un campo que no se guarda, sin ningun error.
    guardar = pantalla[pantalla.find("async function guardarFilaCatalogo("):]
    guardar = guardar[:guardar.find("\nfunction mostrarFormGuia")]
    c.cierto("el.value.trim()" in guardar,
             "el guardado lee el valor de cualquier campo que no sea casilla")

    # LA COLUMNA QUE DICE CUALES YA SE ESCRIBIERON: sin ella no hay forma de saberlo sin
    # abrir los tours uno por uno, y son 22.
    fila = pantalla[pantalla.find("function filaTourHTML("):]
    fila = fila[:fila.find("\n}\n")]
    c.cierto("t.itin_nombre || t.itin_horario" in fila,
             "la lista dice si la descripcion esta escrita")
    # Y LA TABLA TIENE ESA COLUMNA EN SU ENCABEZADO: una celda de mas corre todo lo demas.
    c.igual(fila.count("<td"), carga_de_encabezados(pantalla),
             "las celdas de la fila cuadran con los encabezados de la tabla")


def carga_de_encabezados(pantalla):
    """Cuantas columnas declara la tabla de TOURS del Catalogo.

    Se busca por «Máx. pax/guía», que solo esta en el encabezado de esa tabla. Anclar en
    «Código» cae en la tabla de Proveeduria y «Entrada SINAC» en la de la reserva: las
    dos existen, las dos tienen otro numero de columnas, y las dos harian pasar o fallar
    la comprobacion por un motivo que no es el que se esta mirando.
    """
    i = pantalla.find("<th>Máx. pax/guía</th>")
    return pantalla[pantalla.rfind("<tr>", 0, i):pantalla.find("</tr>", i)].count("<th")


PRUEBAS = [
    sin_escribir_nada_sale_el_texto_de_siempre,
    lo_escrito_pisa_al_archivo_campo_por_campo,
    los_saltos_de_linea_se_conservan,
    el_horario_escrito_le_gana_al_del_archivo,
    escribir_la_hora_apaga_el_aviso_de_revisar,
    un_tour_nuevo_se_puede_escribir_entero,
    un_tour_privado_sigue_diciendo_privado,
    lo_escrito_en_el_catalogo_llega_al_itinerario_del_huesped,
    un_tour_sin_fila_en_el_catalogo_no_desaparece,
    la_descripcion_se_le_pasa_de_verdad_a_la_ficha,
    la_base_tiene_donde_guardarlo,
    la_informacion_extra_es_una_fila_del_itinerario,
    el_editor_del_catalogo_acepta_la_descripcion,
    la_informacion_extra_tiene_sus_puertas_y_estan_cerradas,
    una_fila_extra_se_crea_se_corrige_y_se_apaga,
    el_boton_de_jalar_del_catalogo_esta_conectado,
    el_catalogo_deja_escribir_la_informacion_extra,
    la_ficha_del_tour_deja_escribir_varias_lineas,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Descripciones del itinerario en el catalogo", PRUEBAS))
