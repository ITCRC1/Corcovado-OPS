"""Los reportes de mantenimiento: hacerlos sin cuenta, seguirlos y cerrarlos.

POR QUE ESTA SUITE. Lo que se esta reemplazando es un formulario de Google con una hoja
de respuestas, y lo que falla ahi falla EN SILENCIO: la columna «Estado» la escribia
alguien a mano, asi que casi nunca estaba al dia -- nadie abre una hoja de calculo para
decir que arreglo una cerradura. Una lista de pendientes que miente es peor que no
tenerla, porque se deja de mirar.

Lo que hay que fijar, y por que cada cosa es cara si se rompe:

  · QUIEN REPORTA NO NECESITA CUENTA. El mucamo que encuentra una fuga a las once de la
    noche no tiene usuario. Si el enlace publico deja de funcionar, la fuga no existe
    para nadie -- y eso no da ningun error en ningun lado.
  · EL ENLACE ES UNA PUERTA. Lo que entra por ahi puede crear reportes y subir fotos,
    nada mas. El dia que esa puerta deje leer o cerrar reportes, cualquiera con el QR
    pegado en la pared cierra pendientes.
  · CERRAR PIDE DECIR QUE SE HIZO. Sin eso, «Resuelto» es una tecla para hacer
    desaparecer un pendiente, y dentro de tres meses «¿que se le hizo a la ducha de la
    14?» no tiene respuesta.
  · LAS FOTOS SE BORRAN SOLAS A LOS 30 DIAS de cerrar, pero la FILA se queda. Borrarla
    haria que el historial dijera que ese reporte nunca tuvo foto, que es distinto de
    «tuvo una y vencio el plazo».
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USUARIO = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
           "permisos_json": '{"mantenimiento": "escribir"}'}
SIN_PERMISO = {"id": 2, "usuario": "nadie", "username": "nadie", "rol": "staff",
               "permisos_json": '{"reservas": "ver"}'}

def _base():
    """Base limpia y una conexion. Devuelve (conn, mantenimiento)."""
    comun.base_limpia().close()
    import mantenimiento as mt
    return comun.conexion(), mt


def _jpeg():
    """Un JPEG minimo que archivos.revisar() acepta."""
    # Cabecera JPEG real + relleno. Se arma aqui en vez de guardar un archivo: asi la
    # prueba dice en su propio texto que es lo que tiene que aceptar el guardado.
    return (bytes.fromhex("ffd8ffe000104a46494600010100000100010000")
            + b"\x00" * 200 + bytes.fromhex("ffd9"))


# ---------------------------------------------------------------------------

def un_reporte_se_hace_sin_cuenta(c):
    """LO QUE PIDIO EL LODGE: «un link o QR para que abra el formulario y se llene la
    solicitud, tal como funciona ahorita pero en la app».

    QUIEN REPORTA NO TIENE USUARIO. El mucamo que encuentra una fuga a las once de la
    noche no lo tiene, y exigirle uno consigue que la fuga no exista para nadie. Es la
    misma decision que la pagina de lavanderia."""
    conn, mt = _base()

    d = mt.crear(conn, {
        "reportado_por": "Marta", "area": "Cabinas", "ubicacion": "14",
        "naturaleza": "Plomería", "descripcion": "Gotea la ducha desde anoche",
        "prioridad": "Alta", "severidad": "4", "hora": "23:10"})
    c.igual(d["estado"], "Reportado", "nace reportado")
    c.igual(d["ubicacion"], "14", "con la ubicacion exacta")
    c.igual(d["severidad"], 4, "y la severidad como numero, para poder ordenar por ella")
    c.igual(d["fecha"], datetime.date.today().isoformat(),
            "sin fecha escrita, se pone la de hoy")
    c.igual(len(d["pasos"]), 1, "y arranca su historial")

    # LOS CAMPOS SON LOS DEL FORMULARIO DE GOOGLE que se reemplaza. Quien ya lo usaba no
    # tiene que aprender nada, y los reportes viejos se pueden traer sin inventar
    # correspondencias.
    for campo in ("reportado_por", "fecha", "hora", "prioridad", "area", "ubicacion",
                  "naturaleza", "descripcion", "severidad", "estado"):
        c.cierto(campo in d, f"el reporte lleva «{campo}», como el formulario")

    # PIDE POCO. Exigir diez campos consigue que alguien que ve una fuga a las once de la
    # noche cierre el formulario y no reporte.
    try:
        mt.crear(conn, {"area": "Bar"})
        c.cierto(False, "sin descripcion no deberia entrar")
    except mt.ReporteInvalido as e:
        c.cierto("qué pasa" in str(e), "se pide decir que pasa")
    try:
        mt.crear(conn, {"descripcion": "algo"})
        c.cierto(False, "sin donde no deberia entrar")
    except mt.ReporteInvalido as e:
        c.cierto("dónde" in str(e), "y donde")
    # Con el area SOLA alcanza, y con la ubicacion sola tambien: son dos formas de decir
    # lo mismo y exigir las dos es exigir de mas.
    c.cierto(mt.crear(conn, {"descripcion": "x", "area": "Bar"}), "con el area alcanza")
    c.cierto(mt.crear(conn, {"descripcion": "x", "ubicacion": "Cabina 3"}),
             "y con la ubicacion sola tambien")

    try:
        mt.crear(conn, {"descripcion": "x", "area": "Bar", "severidad": "9"})
        c.cierto(False, "una severidad de 9 no deberia entrar")
    except mt.ReporteInvalido as e:
        c.cierto("1 al 5" in str(e), "la severidad va del 1 al 5")
    conn.close()


def el_enlace_publico_solo_abre_lo_que_tiene_que_abrir(c):
    """EL QR ESTA PEGADO EN LA PARED, asi que el enlace lo tiene cualquiera que pase.

    Lo que entra por ahi puede crear reportes y subir fotos, nada mas. El dia que esa
    puerta deje LEER la lista o CERRAR un reporte, cualquiera con el QR cierra
    pendientes -- y nadie se entera, porque un pendiente cerrado no se ve."""
    conn, mt = _base()
    conn.close()
    import main

    bueno = mt.token()
    c.cierto(bueno and len(bueno) >= 8, "hay un enlace, y es largo")
    c.cierto(mt.token_valido(bueno), "el enlace bueno vale")
    for malo in ("", "no-es", bueno[:-1], bueno + "x"):
        c.cierto(not mt.token_valido(malo), f"«{malo[:10]}» no")

    # CREAR SI, por el enlace.
    d = main.mantenimiento_crear_publico(
        {"descripcion": "Se quemo un foco", "area": "Senderos"}, token=bueno)
    c.igual(d["status"], "ok", "con el enlace bueno se puede reportar")
    reporte_id = d["id"]

    # Y SIN EL ENLACE NO.
    try:
        main.mantenimiento_crear_publico({"descripcion": "x", "area": "y"}, token="no")
        c.cierto(False, "sin enlace no deberia dejar reportar")
    except main.HTTPException as e:
        c.igual(e.status_code, 404, "sin enlace valido no se abre")

    # LEER NO. La lista tiene nombres, habitaciones y lo que esta roto en el hotel: no es
    # para quien pasa por el pasillo.
    #
    # SE MIRA LA DECLARACION Y NO SE LLAMA A LA FUNCION. Llamarla directamente NO aplica
    # el permiso: FastAPI resuelve Depends() al servir la peticion, no al invocar la
    # funcion en Python, asi que una prueba que la llama pasaria aunque el endpoint no
    # pidiera nada.
    import inspect
    for nombre, pide in (("mantenimiento_listar", 'exige("mantenimiento")'),
                         ("mantenimiento_crear", 'exige("mantenimiento", escribir=True)'),
                         ("mantenimiento_avanzar", 'exige("mantenimiento"'),
                         ("mantenimiento_borrar", 'exige("mantenimiento"'),
                         ("mantenimiento_ver_foto", 'exige("mantenimiento")')):
        fuente = inspect.getsource(getattr(main, nombre))
        c.cierto(pide in fuente, f"{nombre} pide permiso de mantenimiento")

    # CERRAR TAMPOCO: NINGUNA puerta que abra con el enlace mueve el estado. Se mira
    # cuales usan el enlace y cuales son, en vez de confiar en como se llaman.
    con_enlace = sorted(
        n for n in dir(main) if n.startswith("mantenimiento_")
        and "token_valido" in inspect.getsource(getattr(main, n)))
    c.igual(con_enlace,
            ["mantenimiento_campos", "mantenimiento_crear_publico",
             "mantenimiento_foto_publica"],
            "por el enlace solo se piden campos, se reporta y se sube foto: nada mas")
    conn = comun.conexion()
    c.igual(mt.reporte(conn, reporte_id)["estado"], "Reportado",
            "y el reporte sigue como entro")

    # EL ENLACE SE PUEDE CAMBIAR si se filtra, y el viejo deja de abrir.
    nuevo = mt.rehacer_token()
    c.cierto(nuevo != bueno, "se cambia")
    c.cierto(not mt.token_valido(bueno), "y el anterior deja de servir")
    conn.close()


def el_seguimiento_es_lo_que_el_formulario_no_podia_hacer(c):
    """EN LA HOJA EL ESTADO ERA UNA COLUMNA QUE ALGUIEN ESCRIBIA A MANO, asi que casi
    nunca estaba al dia: nadie abre una hoja de calculo para decir que arreglo una
    cerradura. Aqui lo mueve quien hace el trabajo, desde donde ve el reporte, y queda
    escrito cuando y quien."""
    conn, mt = _base()

    d = mt.crear(conn, {"descripcion": "Cerradura trabada", "area": "Cabinas",
                        "ubicacion": "7"})
    d2, _ = mt.avanzar(conn, d["id"], "En proceso", nota="Pedí el repuesto",
                       usuario="carlos")
    c.igual(d2["estado"], "En proceso", "se mueve de estado")
    c.igual(len(d2["pasos"]), 2, "y queda el paso en el historial")
    c.igual(d2["pasos"][1]["usuario"], "carlos", "con quien lo movio")
    c.cierto(d2["pasos"][1]["fecha"], "y cuando")

    # CERRAR PIDE DECIR QUE SE HIZO. Sin eso, «Resuelto» es una tecla para hacer
    # desaparecer un pendiente.
    try:
        mt.avanzar(conn, d["id"], "Resuelto", usuario="carlos")
        c.cierto(False, "cerrar sin decir que se hizo no deberia poder")
    except mt.ReporteInvalido as e:
        c.cierto("qué se hizo" in str(e), "se pide decir que se hizo")

    d3, _ = mt.avanzar(conn, d["id"], "Resuelto", nota="Se cambió la cerradura",
                       usuario="carlos")
    c.igual(d3["estado"], "Resuelto", "cerrado")
    c.igual(d3["resolucion"], "Se cambió la cerradura", "con lo que se hizo")
    c.cierto(d3["cerrado_en"], "y cuando se cerro")
    c.igual(d3["cerrado_por"], "carlos", "y quien")

    # UN ESTADO QUE NO EXISTE NO SE INVENTA.
    try:
        mt.avanzar(conn, d["id"], "Mas o menos", nota="x", usuario="x")
        c.cierto(False, "un estado inventado no deberia entrar")
    except mt.ReporteInvalido as e:
        c.cierto("estado" in str(e), "se rechaza y se dice cuales son")

    # VOLVER A PEDIR EL MISMO ESTADO NO DUPLICA EL PASO: se dice y no se hace.
    _, avisos = mt.avanzar(conn, d["id"], "Resuelto", nota="otra vez", usuario="x")
    c.cierto(avisos and "ya estaba" in avisos[0], "se dice que ya estaba ahi")
    conn.close()


def lo_viejo_sin_resolver_no_se_hunde_en_la_lista(c):
    """UNA LISTA DE MANTENIMIENTO SE MIRA PARA DECIDIR QUE HACER HOY, no para leer
    historia. Ordenada solo por fecha, lo que lleva tres semanas sin resolverse queda
    debajo de lo de esta mañana -- que es exactamente al reves de lo que hace falta."""
    conn, mt = _base()

    hace_un_mes = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    viejo = mt.crear(conn, {"descripcion": "Gotera del techo", "area": "Restaurante",
                            "fecha": hace_un_mes})
    nuevo = mt.crear(conn, {"descripcion": "Foco quemado", "area": "Bar"})
    cerrado = mt.crear(conn, {"descripcion": "Ya se arregló", "area": "Spa"})
    mt.avanzar(conn, cerrado["id"], "Resuelto", nota="listo", usuario="x")

    lista = mt.listar(conn)
    ids = [r["id"] for r in lista]
    c.igual(ids[0], viejo["id"], "lo mas viejo sin resolver va primero")
    c.cierto(ids.index(nuevo["id"]) < ids.index(cerrado["id"]),
             "y lo resuelto se va al final, aunque sea de hoy")

    # LOS DIAS ABIERTO, para que se lea de un vistazo: «hace 30 dias» no hay que
    # calcularlo y «2026-11-04» si.
    d = [r for r in lista if r["id"] == viejo["id"]][0]
    c.igual(d["dias_abierto"], 30, "se dice cuantos dias lleva abierto")
    c.igual([r for r in lista if r["id"] == cerrado["id"]][0]["dias_abierto"], None,
            "y lo cerrado no cuenta dias: ya no espera a nadie")

    # EL CONTEO, que es lo que deja decir un numero sin traer la lista -- y lo que hace
    # que un reporte olvidado se vea desde el menu en vez de dentro de la pantalla.
    cuenta = mt.conteo(conn)
    c.igual(cuenta["abiertos"], 2, "cuantos hay abiertos")
    c.igual(cuenta["viejos"], 1, "y cuantos llevan mas de una semana sin resolver")
    c.igual(cuenta["por_estado"]["Resuelto"], 1, "y cuantos en cada estado")
    conn.close()


def se_puede_ir_a_buscar_por_fecha_sin_perder_lo_viejo(c):
    """LO PIDIO EL LODGE: «filtros de fechas para el boton de mantenimiento, con el fin
    de ver los reportes anteriores o futuros».

    Y LA PANTALLA ABRE SIN FILTRO DE FECHA, al reves que el resto de la aplicacion. Es
    deliberado: en Reservas o en Agenda abrir en el dia de hoy es lo correcto, porque lo
    que pasa hoy es el trabajo de hoy. Aca no -- un reporte de hace tres semanas sin
    resolver es JUSTAMENTE el que hay que ver hoy, y abrir filtrado por hoy esconderia lo
    unico que importa detras de un filtro que nadie recordaria que esta puesto.

    El filtro existe para ir a BUSCAR algo concreto, no para decidir que se ve al
    entrar."""
    conn, mt = _base()

    hace_un_mes = (datetime.date.today() - datetime.timedelta(days=30)).isoformat()
    en_una_semana = (datetime.date.today() + datetime.timedelta(days=7)).isoformat()
    viejo = mt.crear(conn, {"descripcion": "De hace un mes", "area": "Bar",
                            "fecha": hace_un_mes})
    hoy = mt.crear(conn, {"descripcion": "De hoy", "area": "Spa"})
    # FUTURO: la fecha la escribe quien reporta, asi que puede ser de adelante -- un
    # mantenimiento programado, o alguien que se equivoco al escribirla. En los dos casos
    # tiene que poder encontrarse.
    futuro = mt.crear(conn, {"descripcion": "Programado", "area": "Piscina",
                             "fecha": en_una_semana})

    c.igual(len(mt.listar(conn)), 3, "sin filtro se ven los tres")

    def ids(**kw):
        return sorted(r["id"] for r in mt.listar(conn, **kw))

    c.igual(ids(desde=hace_un_mes, hasta=hace_un_mes), [viejo["id"]],
            "acotando a un dia sale solo el de ese dia")
    c.igual(ids(desde=datetime.date.today().isoformat()),
            sorted([hoy["id"], futuro["id"]]), "de hoy en adelante, los dos de adelante")
    c.igual(ids(hasta=datetime.date.today().isoformat()),
            sorted([viejo["id"], hoy["id"]]), "hasta hoy, los dos de atras")
    c.igual(ids(desde=en_una_semana, hasta=en_una_semana), [futuro["id"]],
            "y los futuros tambien se encuentran")
    c.igual(ids(desde=hace_un_mes, hasta=en_una_semana), sorted(
        [viejo["id"], hoy["id"], futuro["id"]]), "un rango que los cubre, los tres")

    # EL FILTRO DE FECHA Y EL DE ESTADO SE COMBINAN: «¿que quedo sin resolver en
    # noviembre?» es la pregunta que de verdad se hace.
    mt.avanzar(conn, hoy["id"], "Resuelto", nota="listo", usuario="x")
    c.igual(ids(estado="Resuelto"), [hoy["id"]], "se puede filtrar por estado")
    c.igual(ids(estado="Reportado", desde=hace_un_mes, hasta=hace_un_mes),
            [viejo["id"]], "y por los dos a la vez")
    conn.close()

    # LA PANTALLA: los mismos controles que Reservas y la Agenda, pero arrancando sin
    # acotar.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto('window._mtFechas = { modo: "todas"' in pantalla,
             "la pantalla abre SIN filtro de fecha, que es lo contrario de las demas")
    carga = pantalla[pantalla.find("async function loadMantenimiento("):]
    carga = carga[:carga.find("\n}")]
    c.cierto('f.modo === "dia"' in carga and 'f.modo === "rango"' in carga,
             "y sabe acotar por dia y por rango")
    c.cierto("p.set(\"desde\"" in carga and "p.set(\"hasta\"" in carga,
             "mandandoselo al servidor, que es quien acota")
    # DENTRO DE LA PANTALLA DE MANTENIMIENTO Y NO EN CUALQUIER PARTE: «Todas las fechas»
    # tambien es un boton de proveeduria, asi que buscarlo en el archivo entero pasaba
    # igual con el de aqui borrado.
    pin = pantalla[pantalla.find("function pintarMantenimiento("):
                   pantalla.find("function copiarEnlaceMt(")]
    c.cierto("Todas las fechas" in pin, "y se puede volver a verlo todo")
    c.cierto("loadMantenimiento(undefined, {modo:'todas'})" in pin,
             "con su boton, que quita el filtro de verdad")
    c.cierto("function rangoMt(" in pantalla, "el rango se lee al apretar el boton")
    # EL VACIO QUE MIENTE: una fecha sin reportes se lee igual que «no hay reportes», y
    # son cosas muy distintas cuando hay doce abiertos en otras fechas.
    c.cierto("abierto(s) en otras fechas" in pantalla,
             "y un dia vacio dice cuantos hay fuera del filtro, en vez de parecer que no hay")


def la_foto_se_guarda_treinta_dias_despues_de_cerrar(c):
    """LO PIDIO EL LODGE, con el numero puesto despues de ver lo que costaba cada opcion.

    El volumen no puede crecer sin limite: un reporte con tres fotos son unos 2 MB, y
    cien reportes al mes son 200 MB al año guardando algo que ya no se mira. Pero
    borrarlas al cerrar borra tambien la prueba de que el daño existio, que es lo unico
    que sostiene cobrarselo a un huesped -- y eso se descubre semanas despues, cuando
    llega el reclamo. Un mes cubre el reclamo y acota el volumen.

    LA FILA SE QUEDA aunque el archivo se vaya: borrarla haria que el historial dijera
    que ese reporte nunca tuvo foto, que es distinto de «tuvo una y vencio el plazo»."""
    conn, mt = _base()

    d = mt.crear(conn, {"descripcion": "Vidrio roto", "area": "Cabinas",
                        "ubicacion": "9"})
    fila = mt.guardar_foto(conn, d["id"], _jpeg(), titulo="vidrio.jpg")
    ruta = mt.ruta_de(mt.fila_foto(conn, fila["id"]))
    c.cierto(ruta and os.path.exists(ruta), "la foto queda en el disco")
    c.cierto(mt.reporte(conn, d["id"])["fotos"][0]["esta"], "y el reporte la enseña")

    # LO QUE NO ES UNA FOTO NO ENTRA. El guardado mira los primeros bytes, justamente
    # para que no entre un ejecutable con nombre de foto.
    try:
        mt.guardar_foto(conn, d["id"], b"MZ esto es un ejecutable")
        c.cierto(False, "eso no es una foto")
    except mt.ReporteInvalido:
        c.cierto(True, "lo que no es una imagen se rechaza")

    # CERRAR NO BORRA: arranca el reloj, y se avisa para que quien la necesite la baje.
    _, avisos = mt.avanzar(conn, d["id"], "Resuelto", nota="se cambió", usuario="x")
    c.cierto(os.path.exists(ruta), "al cerrar la foto sigue estando")
    c.cierto(any("30 días" in a for a in avisos),
             "y se avisa de que se borra en 30 dias, hoy que hay alguien mirando")

    # A LOS 30 DIAS SE VA. Se simula moviendo la fecha de cierre hacia atras.
    hace_mucho = (datetime.date.today() - datetime.timedelta(days=40)).isoformat()
    conn.execute("UPDATE mant_reporte SET cerrado_en = ? WHERE id = ?",
                 (hace_mucho + "T10:00:00", d["id"]))
    conn.commit()
    c.igual(mt.limpiar_fotos_viejas(conn), 1, "la limpieza se la lleva")
    c.cierto(not os.path.exists(ruta), "el archivo ya no esta en el disco")

    fotos = mt.reporte(conn, d["id"])["fotos"]
    c.igual(len(fotos), 1, "pero la FILA se queda")
    c.cierto(not fotos[0]["esta"], "marcada como que ya no esta")
    c.cierto(fotos[0]["borrada_en"], "con la fecha en que se borro")
    # Si la fila se borrara, el historial diria que este reporte nunca tuvo foto -- que
    # es mentira, y distinto de «tuvo una y vencio el plazo».

    # Y UNO ABIERTO NO PIERDE LA SUYA, por viejo que sea: el plazo cuenta desde el
    # cierre, no desde el reporte.
    d2 = mt.crear(conn, {"descripcion": "Otra cosa", "area": "Bar",
                         "fecha": hace_mucho})
    f2 = mt.guardar_foto(conn, d2["id"], _jpeg())
    mt.limpiar_fotos_viejas(conn)
    c.cierto(mt.ruta_de(mt.fila_foto(conn, f2["id"])),
             "un reporte abierto conserva su foto por viejo que sea")
    conn.close()


def la_pantalla_quedo_enganchada_donde_tenia_que_quedar(c):
    """EL MENU RESUELVE LA PANTALLA POR POSICION: cinco listas que tienen que decir lo
    mismo en el mismo orden. Una desalineacion ahi no da error, abre la pantalla
    equivocada -- ya paso al agregar el Spa, que se desplego bien y no le aparecia a
    nadie. La suite de pantallas lo vigila; esto fija lo propio de mantenimiento."""
    import auth
    c.cierto(("mantenimiento", "Mantenimiento") in auth.PANTALLAS,
             "el permiso existe en el servidor")
    # VA AL FINAL. Meterlo en medio moveria el indice de todas las de abajo.
    claves = [k for k, _ in auth.PANTALLAS]
    c.cierto(claves.index("mantenimiento") > claves.index("proveeduria"),
             "y va despues de Proveeduria, al final de la lista")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("loadMantenimiento" in pantalla, "la pantalla tiene su cargador")
    c.cierto("irAPantalla(16)" in pantalla, "y su boton en el menu")
    # LOS REPORTES ENTRAN DESDE FUERA, asi que la pantalla se refresca sola: quien la
    # tiene abierta es justo quien tiene que enterarse de que entro uno.
    import re
    m = re.search(r"const PANTALLAS_QUE_SE_REFRESCAN\s*=\s*\[([^\]]*)\]", pantalla)
    c.cierto(m and "16" in [x.strip() for x in m.group(1).split(",")],
             "y se refresca sola: los reportes entran desde fuera de la aplicacion")

    # EL ENLACE PUBLICO SE PUEDE REPARTIR Y CAMBIAR desde la pantalla.
    c.cierto("copiarEnlaceMt" in pantalla, "el enlace se puede copiar")
    c.cierto("rehacerEnlaceMt" in pantalla, "y cambiar si se filtra")
    reh = pantalla[pantalla.find("async function rehacerEnlaceMt("):]
    reh = reh[:reh.find("\n}")]
    c.cierto("QR" in reh and "if (!confirm(" in reh,
             "avisando de que los QR impresos dejan de servir")

    # CERRAR PIDE LA NOTA TAMBIEN EN LA PANTALLA. El servidor lo rechaza igual, pero un
    # error del servidor se lee como «la aplicacion fallo» y no como «falta un dato».
    av = pantalla[pantalla.find("async function avanzarMt("):]
    av = av[:av.find("\n}")]
    c.cierto('estado === "Resuelto" && !nota.trim()' in av,
             "la pantalla pide la nota antes de mandar")

    # Y LA FOTO BORRADA SE DICE, no desaparece de la ventana.
    c.cierto("foto borrada" in pantalla,
             "una foto vencida se dice, en vez de hacer como que nunca hubo")


def la_pagina_publica_se_puede_abrir_en_un_telefono(c):
    """ES UNA SOLA PANTALLA Y SE USA DESDE UN TELEFONO, de noche, con una mano.

    Y CON EL INTERNET DEL LODGE: la foto se achica antes de subirla. Un telefono de hoy
    saca fotos de 4 MB, y eso aqui es una subida que no termina -- o sea un reporte que
    no existe."""
    import mant_pagina
    html = mant_pagina.html("abc123")
    c.cierto("abc123" in html, "la pagina lleva el enlace adentro")
    c.cierto("___TOKEN___" not in html, "y no queda el hueco sin rellenar")

    # LAS PREGUNTAS SON LAS DEL FORMULARIO DE GOOGLE que se reemplaza: quien ya lo usaba
    # no tiene que aprender nada.
    for pregunta in ("¿Cuál es su nombre?", "Fecha de la solicitud",
                     "Prioridad de la solicitud", "naturaleza del problema",
                     "Severidad", "ubicación exacta"):
        c.cierto(pregunta in html, f"esta la pregunta «{pregunta}»")

    c.cierto('capture="environment"' in html, "la camara se abre directo")
    c.cierto("toBlob" in html and "1600" in html,
             "y la foto se achica antes de subirla, por el internet del lodge")
    # 16px en los campos: menos que eso y el iPhone hace zoom al tocarlos, que en un
    # formulario de ocho campos es pelearse con la pantalla.
    c.cierto("font-size: 16px" in html, "los campos no hacen que el iPhone haga zoom")
    # EL REPORTE ENTRA AUNQUE LA FOTO FALLE: lo que hace falta que llegue es el texto, y
    # una foto que no sube no puede llevarse por delante el aviso de que hay una fuga.
    #
    # SE MIRA EL «catch» DEL BUCLE y no el texto del mensaje: el mensaje sigue escrito
    # aunque el error se propague y tire el envio entero. Es lo que paso al probarlo.
    bucle = html[html.find("for (const foto of FOTOS)"):]
    bucle = bucle[:bucle.find("listo(")]
    c.cierto("fallaron++" in bucle, "una foto que falla se cuenta")
    c.cierto("throw" not in bucle,
             "y NO se propaga: el reporte ya entro y no se puede perder por una foto")
    c.cierto("el reporte sí llegó" in html, "y se dice cuantas no subieron")
    c.cierto("prefers-color-scheme" in html, "y se ve de noche, que es cuando se usa")


def un_reporte_cargado_por_error_se_puede_borrar(c):
    """PARA EL DUPLICADO Y EL DE PRUEBA. Lo que NO es: la forma de cerrar algo que paso
    de verdad -- eso se cierra, para que quede escrito que se hizo."""
    conn, mt = _base()
    d = mt.crear(conn, {"descripcion": "Duplicado", "area": "Bar"})
    fila = mt.guardar_foto(conn, d["id"], _jpeg())
    ruta = mt.ruta_de(mt.fila_foto(conn, fila["id"]))

    mt.borrar(conn, d["id"])
    c.igual(mt.reporte(conn, d["id"]), None, "el reporte ya no esta")
    c.cierto(not os.path.exists(ruta), "y su foto tampoco ocupa sitio")
    c.igual(conn.execute("SELECT COUNT(*) FROM mant_paso WHERE reporte_id = ?",
                         (d["id"],)).fetchone()[0], 0, "ni queda el historial huerfano")

    try:
        mt.borrar(conn, 9999)
        c.cierto(False, "borrar algo que no existe deberia avisar")
    except mt.ReporteInvalido:
        c.cierto(True, "borrar lo que no existe se rechaza")
    conn.close()


def las_sugerencias_salen_de_lo_que_ya_se_uso(c):
    """EL DIA QUE EL LODGE ESTRENE UN AREA, escribirla una vez tiene que alcanzar para
    que aparezca la proxima. Una lista cerrada obliga a tocar el codigo para poder
    reportar una falla en un sitio nuevo -- y entonces se reporta en «Otro»."""
    conn, mt = _base()
    s = mt.sugerencias(conn)
    c.cierto("Cabinas" in s["areas"], "de entrada estan las areas conocidas")
    c.cierto("Plomería" in s["naturalezas"], "y las naturalezas")

    mt.crear(conn, {"descripcion": "x", "area": "Planta eléctrica",
                    "naturaleza": "Generador"})
    s2 = mt.sugerencias(conn)
    c.cierto("Planta eléctrica" in s2["areas"], "lo que se escribio una vez queda")
    c.cierto("Generador" in s2["naturalezas"], "la naturaleza tambien")
    # SIN DUPLICAR lo que ya estaba en la lista fija.
    c.igual(s2["areas"].count("Cabinas"), 1, "y no se duplica lo que ya estaba")
    conn.close()


def el_enlace_pegado_en_la_pared_no_se_puede_perder(c):
    """ESTE QR ESTA PEGADO EN TRECE AREAS. Si el codigo del enlace se pierde, no se
    repara desde una pantalla: hay que volver a imprimir y volver a pegar.

    Lo que lo perdia estaba en lavanderia, que tiene el mismo mecanismo: el archivo
    donde vive el codigo quedaba a medias tras un corte, el que lo leia no se enteraba
    —se quedaba con los valores por defecto— y el siguiente que abria la pantalla
    acuñaba un codigo nuevo ENCIMA. Dos cosas lo evitan: que el archivo se escriba
    aparte y se mueva —nunca a medias—, y que sobre un archivo ilegible no se acuñe
    nada. Ver config_archivo y probar_housekeeping.
    """
    comun.base_limpia().close()
    import config_archivo
    import mantenimiento as mt

    ruta = mt._ruta_config()
    for r in (ruta, ruta + ".bak"):
        if os.path.exists(r):
            os.remove(r)

    codigo = mt.token()
    c.cierto(codigo, "el codigo se acuña la primera vez que hace falta")
    # Se guarda una segunda vez —lo que pasa en cuanto alguien toca algo—: ese guardado
    # es el que deja copia del anterior.
    mt._escribir_config(mt.cargar_config())

    with open(ruta, "w", encoding="utf-8") as f:              # cero bytes, como tras un corte
        f.write("")
    c.igual(mt.token_valido(codigo), True,
            "con el archivo vacio el QR de la pared sigue abriendo")

    for r in (ruta, ruta + ".bak"):                           # ahora sin copia que leer
        os.remove(r)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("{roto")
    c.igual(mt.token(), None, "sobre un archivo ilegible NO se acuña otro codigo")
    with open(ruta, encoding="utf-8") as f:
        c.igual(f.read(), "{roto", "y lo roto se deja como esta, por si se puede leer")
    c.igual(config_archivo.estado(ruta), config_archivo.ILEGIBLE,
            "lo ilegible se distingue de lo que no existe: solo asi se puede frenar")


PRUEBAS = [
    un_reporte_se_hace_sin_cuenta,
    el_enlace_publico_solo_abre_lo_que_tiene_que_abrir,
    el_seguimiento_es_lo_que_el_formulario_no_podia_hacer,
    lo_viejo_sin_resolver_no_se_hunde_en_la_lista,
    se_puede_ir_a_buscar_por_fecha_sin_perder_lo_viejo,
    la_foto_se_guarda_treinta_dias_despues_de_cerrar,
    un_reporte_cargado_por_error_se_puede_borrar,
    las_sugerencias_salen_de_lo_que_ya_se_uso,
    la_pantalla_quedo_enganchada_donde_tenia_que_quedar,
    la_pagina_publica_se_puede_abrir_en_un_telefono,
    el_enlace_pegado_en_la_pared_no_se_puede_perder,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Mantenimiento", PRUEBAS))
