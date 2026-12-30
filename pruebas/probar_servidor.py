"""El servidor: como entrega la pantalla, que puertas tiene abiertas y que no crece sin fin.

Tres cosas que no se ven desde ninguna pantalla y que cuestan dinero o datos:

  · LA PANTALLA SE BAJABA ENTERA EN CADA CARGA. 806 KB sin comprimir, 212 comprimidos,
    y vuelta a bajar aunque no hubiera cambiado nada, porque la respuesta no llevaba
    ninguna etiqueta que el navegador pudiera comparar.
  · LA BITACORA DE CAMBIOS NO SE PODABA NUNCA. Una fila por cada alta y cada
    modificacion de nueve tablas, desde el primer dia, para responder una sola pregunta
    que solo necesita el ultimo numero.
  · LA SINCRONIZACION ENTRE ESTACIONES NUNCA EXISTIO. Dos de sus cuatro puertas no
    llevaban sesion de usuario y leian todas las reservas.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun                                                    # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(RAIZ, "backend")

USUARIO = {"id": 1, "username": "prueba", "rol": "recepcion"}


def _main():
    """Deja la base recién hecha y devuelve 'main'.

    EL ORDEN IMPORTA: al importarse, main crea los usuarios por defecto, así que si la
    base no existe todavía el import revienta a medias y deja una conexión abierta —y en
    Windows eso hace fallar a la siguiente prueba que intente borrar el archivo, con un
    error que no tiene nada que ver con lo que se estaba probando.
    """
    comun.base_limpia().close()
    import main as _modulo
    return _modulo


def _rutas():
    return {getattr(r, "path", "") for r in _main().app.routes}


# ---------------------------------------------------------------------------
# La etiqueta de la pantalla
# ---------------------------------------------------------------------------

def la_pantalla_viene_con_etiqueta(c):
    main = _main()
    r = main.index(accept_encoding="gzip", if_none_match=None)
    c.igual(r.status_code, 200, "sin etiqueta previa se manda la pantalla entera")
    c.cierto(bool(r.headers.get("etag")), "y viene con etiqueta")
    c.cierto(len(r.body) > 1000, "con la pantalla dentro")


def si_el_navegador_ya_la_tiene_no_se_le_manda(c):
    """ESTE ES EL AHORRO. 212 KB se vuelven unos 200 bytes."""
    main = _main()
    primera = main.index(accept_encoding="gzip", if_none_match=None)
    etiqueta = primera.headers["etag"]
    segunda = main.index(accept_encoding="gzip", if_none_match=etiqueta)
    c.igual(segunda.status_code, 304, "con la misma etiqueta se contesta 304")
    c.igual(len(segunda.body), 0, "y sin cuerpo")
    c.igual(segunda.headers.get("etag"), etiqueta, "la respuesta corta repite la etiqueta")


def una_etiqueta_vieja_si_baja_la_pantalla(c):
    """Lo que hace que un despliegue nuevo se vea de inmediato."""
    main = _main()
    r = main.index(accept_encoding="gzip", if_none_match='"de-otro-despliegue"')
    c.igual(r.status_code, 200, "con una etiqueta que no es la de ahora, se manda entera")


def la_copia_comprimida_y_la_otra_no_comparten_etiqueta(c):
    """Son bytes distintos. Con la misma etiqueta, algo en el camino podria entregar
    una por la otra y el navegador recibiria un revoltijo."""
    main = _main()
    con = main.index(accept_encoding="gzip", if_none_match=None).headers["etag"]
    sin = main.index(accept_encoding=None, if_none_match=None).headers["etag"]
    c.cierto(con != sin, "la comprimida lleva otra etiqueta")
    # Y cruzadas no valen: pedir sin comprimir con la etiqueta de la comprimida baja todo.
    cruzada = main.index(accept_encoding=None, if_none_match=con)
    c.igual(cruzada.status_code, 200, "una etiqueta cruzada no sirve de atajo")


def la_cabecera_puede_traer_varias_etiquetas(c):
    """LO QUE SE ROMPE SI SE COMPARA LA CABECERA ENTERA. If-None-Match admite una lista
    separada por comas, y cada etiqueta puede venir con el prefijo 'W/'. Comparando el
    texto completo, el 304 dejaria de salir en cuanto el navegador mandara dos."""
    main = _main()
    e = main.index(accept_encoding="gzip", if_none_match=None).headers["etag"]
    for cabecera, que in [
            (f'"otra", {e}', "con otra etiqueta delante"),
            (f'W/{e}', "con el prefijo de comparacion debil"),
            (f'  {e}  ', "con espacios alrededor"),
            ("*", "con el comodin")]:
        r = main.index(accept_encoding="gzip", if_none_match=cabecera)
        c.igual(r.status_code, 304, f"se reconoce {que}")


def los_grupos_no_se_vuelven_a_bajar_si_no_cambiaron(c):
    """LO QUE SE PIDE MAS VECES AL DIA. La pantalla relee los grupos cada vez que alguien
    toca el menu —a proposito: una importacion nueva pudo haber ligado habitaciones y la
    etiqueta tiene que salir al instante—. Son 49 KB sin comprimir, diecisiete pantallas,
    todo el dia, y casi nunca cambia nada entre un clic y el siguiente.

    Con etiqueta se sigue PREGUNTANDO siempre —no se pierde frescura— y solo se baja
    cuando de verdad cambio."""
    main = _main()
    primera = main.grupos_del_sistema(if_none_match=None, user=USUARIO)
    c.igual(primera.status_code, 200, "la primera vez vienen enteros")
    etiqueta = primera.headers.get("etag")
    c.cierto(bool(etiqueta), "y vienen con etiqueta")

    segunda = main.grupos_del_sistema(if_none_match=etiqueta, user=USUARIO)
    c.igual(segunda.status_code, 304, "con la misma etiqueta no se vuelven a mandar")
    c.igual(len(segunda.body), 0, "y sin cuerpo")

    vieja = main.grupos_del_sistema(if_none_match='"de-antes"', user=USUARIO)
    c.igual(vieja.status_code, 200, "con una etiqueta que no es, se mandan enteros")


def la_etiqueta_sale_del_contenido_y_no_de_una_version_a_mano(c):
    """LO QUE NO PODIA PASAR: que la etiqueta se quede pegada cuando el dato cambia.

    Por eso es el hash de la respuesta y no un numero que alguien tenga que acordarse de
    subir: si cambia una sola letra, cambia la etiqueta. Si fuera a mano, ligar dos
    habitaciones dejaria de verse hasta que alguien recargara —y esa etiqueta es lo que
    evita separar a una familia en el comedor—."""
    main = _main()
    a = main._sin_volver_a_bajarlo({"12": {"clave": "g1"}}, None)
    b = main._sin_volver_a_bajarlo({"12": {"clave": "g2"}}, None)
    c.cierto(a.headers["etag"] != b.headers["etag"],
             "dos contenidos distintos llevan etiquetas distintas")
    otra_vez = main._sin_volver_a_bajarlo({"12": {"clave": "g1"}}, None)
    c.igual(otra_vez.headers["etag"], a.headers["etag"],
            "y el mismo contenido, la misma etiqueta")
    # Con la etiqueta de ANTES en la mano se baja lo nuevo entero, no un 304.
    r = main._sin_volver_a_bajarlo({"12": {"clave": "g2"}}, a.headers["etag"])
    c.igual(r.status_code, 200, "quien tenia la vieja recibe lo nuevo")
    c.cierto(b'"g2"' in r.body, "y es de verdad lo nuevo")


def la_respuesta_se_puede_guardar_pero_no_compartir(c):
    """Viaja con cabecera de autorizacion: 'private' es lo que le dice al navegador que
    puede quedarsela el, y a cualquier intermediario que no. Sin 'no-cache' se la
    quedaria sin volver a preguntar, y ahi si se perderia la frescura."""
    main = _main()
    cc = main.grupos_del_sistema(if_none_match=None, user=USUARIO).headers["cache-control"]
    c.cierto("private" in cc, "solo la guarda el navegador de la persona")
    c.cierto("no-cache" in cc, "y vuelve a preguntar siempre")


def el_refresco_automatico_devuelve_a_donde_se_estaba_leyendo(c):
    """Cada seis segundos, si otra persona cambia algo, la pantalla se repinta entera y
    la pagina salta al principio. Quien estaba a media tabla de Reservas perdia el sitio
    por algo que no hizo."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    i = pantalla.find("async function revisarCambios()")
    c.cierto(i > 0, "el refresco automatico sigue ahi")
    cuerpo = pantalla[i:i + 4000]
    c.cierto("window.scrollY" in cuerpo, "se anota donde iba la persona")
    c.cierto("window.scrollTo(0, ibaPor)" in cuerpo, "y se vuelve ahi")
    # DESPUES de pintar: antes, la pagina todavia no tiene altura y el salto se recorta.
    c.cierto(cuerpo.index("const ibaPor") < cuerpo.index("cargar()"),
             "se anota antes de repintar")
    c.cierto(cuerpo.index("cargar()") < cuerpo.index("window.scrollTo(0, ibaPor)"),
             "y se vuelve despues de repintar")


def los_carteles_de_abajo_no_tapan_el_final_de_la_pantalla(c):
    """En el telefono, «instalalo en este telefono» y «hay una version nueva» van fijos
    encima de la barra de abajo. El aire reservado al final de la pagina era solo el de
    la barra, asi que el cartel tapaba las ultimas filas —y no habia forma de verlas—.
    Se veia en Restaurantes: el cartel se comia el primer renglon de «Movimientos del
    dia»."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("body.con-cartel-abajo .container" in pantalla,
             "hay una regla que hace sitio cuando hay cartel")
    c.cierto("function marcarCartelAbajo()" in pantalla,
             "y alguien la enciende y la apaga")
    # LA MARCA SE MIRA, NO SE CUENTA: con dos carteles a la vez, apagarla al cerrar uno
    # dejaria el otro tapando igual.
    i = pantalla.find("function marcarCartelAbajo()")
    c.cierto(".instalar-aviso, .aviso-version" in pantalla[i:i + 400],
             "y mira si queda alguno, en vez de llevar la cuenta")
    # Que se llame en los cuatro sitios: los dos que ponen cartel y los dos que lo quitan.
    c.cierto(pantalla.count("marcarCartelAbajo();") >= 4,
             "se llama tanto al poner el cartel como al quitarlo")


def una_cabecera_vacia_no_confunde(c):
    main = _main()
    for cabecera in (None, "", "   ", '""'):
        r = main.index(accept_encoding="gzip", if_none_match=cabecera)
        c.igual(r.status_code, 200, f"con {cabecera!r} se manda la pantalla")


# ---------------------------------------------------------------------------
# La bitácora de cambios
# ---------------------------------------------------------------------------

def _llenar_bitacora(conn, cuantas):
    for n in range(cuantas):
        conn.execute(
            """INSERT INTO sync_log (tabla, registro_id, accion, version)
               VALUES ('reserva', ?, 'UPDATE', ?)""", (str(n), n + 1))
    conn.commit()


def la_bitacora_se_poda(c):
    import init_db
    conn = comun.base_limpia()
    try:
        conn.execute("DELETE FROM sync_log")
        conn.commit()
        _llenar_bitacora(conn, 50)
        init_db.podar_bitacora(conn, cuantos=10)
        quedan = conn.execute("SELECT COUNT(*) n FROM sync_log").fetchone()["n"]
        c.igual(quedan, 10, "quedan las ultimas diez")
    finally:
        conn.close()


def se_borran_las_viejas_y_nunca_las_nuevas(c):
    """IMPORTA MAS DE LO QUE PARECE. /api/cambios mira MAX(id): si la poda tocara las
    filas nuevas, ese numero RETROCEDERIA y todas las pantallas abiertas en el lodge se
    refrescarian de golpe, pensando que alguien acaba de cambiar algo."""
    import init_db
    conn = comun.base_limpia()
    try:
        conn.execute("DELETE FROM sync_log")
        conn.commit()
        _llenar_bitacora(conn, 40)
        antes = conn.execute("SELECT MAX(id) m FROM sync_log").fetchone()["m"]
        init_db.podar_bitacora(conn, cuantos=5)
        despues = conn.execute("SELECT MAX(id) m FROM sync_log").fetchone()["m"]
        c.igual(despues, antes, "el numero mas alto no se mueve")
        minimo = conn.execute("SELECT MIN(id) m FROM sync_log").fetchone()["m"]
        c.igual(minimo, antes - 4, "y lo que queda son las cinco ultimas")
    finally:
        conn.close()


def la_poda_nunca_deja_la_bitacora_vacia(c):
    """Vacia, COALESCE(MAX(version),0)+1 empezaria otra vez en 1 y el detector de
    cambios veria un salto hacia atras."""
    import init_db
    conn = comun.base_limpia()
    try:
        conn.execute("DELETE FROM sync_log")
        conn.commit()
        _llenar_bitacora(conn, 8)
        for cuantos in (0, -5, 1):
            init_db.podar_bitacora(conn, cuantos=cuantos)
            quedan = conn.execute("SELECT COUNT(*) n FROM sync_log").fetchone()["n"]
            c.cierto(quedan >= 1, f"con cuantos={cuantos} queda al menos una fila")
    finally:
        conn.close()


def podar_una_bitacora_corta_no_borra_nada(c):
    import init_db
    conn = comun.base_limpia()
    try:
        conn.execute("DELETE FROM sync_log")
        conn.commit()
        _llenar_bitacora(conn, 3)
        c.igual(init_db.podar_bitacora(conn, cuantos=100), 0, "no borra nada")
        c.igual(conn.execute("SELECT COUNT(*) n FROM sync_log").fetchone()["n"], 3,
                "y las tres siguen ahi")
    finally:
        conn.close()


def el_tope_de_la_bitacora_es_holgado_pero_existe(c):
    import init_db
    c.cierto(1000 <= init_db.CAMBIOS_QUE_SE_GUARDAN <= 50000,
             "se guardan bastantes cambios, pero no infinitos")


def la_bitacora_sigue_anotando_cada_cambio(c):
    """LO QUE NO SE PODIA ROMPER. Retirando la sincronizacion entre estaciones era facil
    llevarse por delante los disparadores — y con ellos /api/cambios, o sea el refresco
    automatico de todas las pantallas del lodge."""
    conn = comun.base_limpia()
    try:
        disparadores = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger' AND sql LIKE '%sync_log%'")]
        c.cierto(len(disparadores) >= 9,
                 f"siguen los nueve disparadores (hay {len(disparadores)})")

        antes = conn.execute("SELECT COALESCE(MAX(id),0) m FROM sync_log").fetchone()["m"]
        comun.cargar([comun.reserva("990001", "12", "10-12-26", "13-12-26")])
        otra = comun.conexion()
        try:
            despues = otra.execute(
                "SELECT COALESCE(MAX(id),0) m FROM sync_log").fetchone()["m"]
        finally:
            otra.close()
        c.cierto(despues > antes, "cargar una reserva mueve la bitacora")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Las puertas que se cerraron
# ---------------------------------------------------------------------------

def la_sincronizacion_entre_estaciones_ya_no_esta(c):
    """Nunca hubo una segunda estacion: respondian 404 desde el primer dia. Dos de ellas
    no llevaban sesion de usuario y leian todas las reservas o escribian en la base."""
    rutas = _rutas()
    for ruta in ("/api/sync/estado", "/api/sync/ahora", "/api/sync/pending", "/api/sync/apply"):
        c.cierto(ruta not in rutas, f"{ruta} ya no existe")
    c.cierto(not os.path.exists(os.path.join(BACKEND, "sync_engine.py")),
             "y el modulo tampoco")


def no_queda_ningun_hilo_de_la_sincronizacion(c):
    """Se despertaba cada 30 segundos, para siempre, a leer un archivo que no existe."""
    culpables = []
    for nombre in sorted(os.listdir(BACKEND)):
        if not nombre.endswith(".py"):
            continue
        with open(os.path.join(BACKEND, nombre), encoding="utf-8") as f:
            if "sync_engine" in f.read():
                culpables.append(nombre)
    c.igual(culpables, [], "ningun modulo del backend nombra sync_engine")


def en_las_pruebas_no_arranca_ningun_hilo_de_fondo(c):
    """PASO (2026-12-30): el repaso de avisos se despierta a los 60 s de importar main y
    abre la base. Si en ese momento una prueba la estaba borrando para empezar de cero,
    Windows no la deja borrar («WinError 32») y caen todas las pruebas que siguen. Fallaba
    o no segun donde agarrara a la suite: primero en proveeduria, despues en traslados, y
    las dos veces parecia culpa del cambio que se estaba probando.

    Se mira las dos mitades: con la marca de pruebas no queda ningun hilo vivo, y SIN la
    marca el hilo de avisos si arranca -- si no, esta prueba pasaria igual el dia que los
    avisos dejaran de arrancar en el servidor, sin probar nada."""
    import subprocess
    import threading

    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "correr_todo.py"),
              encoding="utf-8") as f:
        c.cierto('entorno["PRUEBAS"] = "1"' in f.read(),
                 "correr_todo marca cada suite como prueba")
    c.cierto(os.environ.get("PRUEBAS"), "y esta suite corre con la marca puesta")

    import main  # noqa: F401
    de_fondo = ("_bucle_repaso", "_foto_housekeeping_periodica", "_revisar_buzon_periodicamente")
    vivos = [getattr(getattr(h, "_target", None), "__name__", "") for h in threading.enumerate()]
    c.igual([v for v in vivos if v in de_fondo], [],
            "con la marca, importar main no deja hilos de fondo")

    # LA CONTRAPRUEBA: el mismo import sin la marca, en otro proceso y otra carpeta.
    import tempfile
    entorno = {k: v for k, v in os.environ.items() if k not in ("PRUEBAS",)}
    entorno["HOTEL_DATA_DIR"] = tempfile.mkdtemp(prefix="sin_marca_")
    # La base primero (en la carpeta temporal de arriba): main no arranca sin ella.
    codigo = ("import init_db; init_db.init_db(reset=False); "
              "import threading, main; print('HILOS:' + ','.join("
              "getattr(getattr(h, '_target', None), '__name__', '') "
              "for h in threading.enumerate()))")
    p = subprocess.run([sys.executable, "-c", codigo], env=entorno, cwd=BACKEND,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    linea = next((l for l in p.stdout.splitlines() if l.startswith("HILOS:")), "")
    c.cierto("_bucle_repaso" in linea,
             "sin la marca, el repaso de avisos si arranca (si falla: ¿falta pywebpush?)")


def las_direcciones_viejas_del_qr_ya_no_estan(c):
    """Eran la generacion anterior de /api/publicacion/*. Una de ellas GUARDABA la misma
    configuracion con reglas distintas: dos puertas escribiendo el mismo archivo."""
    rutas = _rutas()
    for ruta in ("/api/qr/config", "/api/qr/hoja", "/api/qr/estado",
                 "/api/publicacion/vista-previa/{room_no}"):
        c.cierto(ruta not in rutas, f"{ruta} ya no existe")


def las_direcciones_de_la_publicacion_siguen_enteras(c):
    """Son las que si llama la pantalla. Quitar las viejas no podia tocarlas."""
    rutas = _rutas()
    for ruta in ("/api/publicacion/estado", "/api/publicacion/config", "/api/publicacion/qr",
                 "/i/{room_no}", "/i/{room_no}/{token}"):
        c.cierto(ruta in rutas, f"{ruta} sigue")


def la_lista_suelta_de_guias_ya_no_esta(c):
    """Decia servir para enlazar cada cuenta con su guia, y ese enlace no existe: la
    tabla 'usuario' no tiene ninguna columna de guia."""
    c.cierto("/api/catalogo/guias" not in _rutas(), "la direccion suelta ya no esta")
    conn = comun.base_limpia()
    try:
        columnas = {r[1] for r in conn.execute("PRAGMA table_info(usuario)")}
        c.cierto(not any("guia" in x for x in columnas),
                 "y sigue sin haber columna de guia en usuario")
    finally:
        conn.close()
    main = _main()
    cat = main.catalogo(todos=True, user=USUARIO)
    c.cierto("guias" in cat, "la lista de guias sigue viniendo en /api/catalogo")


# ---------------------------------------------------------------------------
# Cuándo fue el último respaldo
# ---------------------------------------------------------------------------

def sin_ningun_respaldo_la_pantalla_lo_dice(c):
    main = _main()
    conn = comun.base_limpia()
    conn.close()
    e = main.respaldo_estado(user=USUARIO)
    c.igual(e["base"]["cuando"], None, "no hay fecha de respaldo de la base")
    c.cierto(e["base"]["hace_falta"], "y se marca que hace falta")
    c.igual(e["archivos"]["cuando"], None, "ni de los archivos")


def un_respaldo_de_hoy_no_preocupa(c):
    main = _main()
    import reloj
    comun.base_limpia().close()
    main._anotar_respaldo(main.RESPALDO_BASE)
    e = main.respaldo_estado(user=USUARIO)
    c.igual(e["base"]["dias"], 0, "el respaldo es de hoy")
    c.cierto(not e["base"]["hace_falta"], "y no hace falta otro")
    c.cierto(str(e["base"]["cuando"]).startswith(reloj.hoy_iso()),
             "la fecha anotada es la del lodge, no la del servidor")


def un_respaldo_viejo_si_preocupa(c):
    main = _main()
    import reloj
    conn = comun.base_limpia()
    try:
        viejo = (reloj.hoy() - datetime.timedelta(days=45)).isoformat() + "T08:00:00"
        conn.execute("INSERT INTO config_estacion (clave, valor) VALUES (?, ?) "
                     "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                     (main.RESPALDO_BASE, viejo))
        conn.commit()
    finally:
        conn.close()
    e = main.respaldo_estado(user=USUARIO)
    c.igual(e["base"]["dias"], 45, "se cuentan los dias")
    c.cierto(e["base"]["hace_falta"], "y a los 45 dias se avisa")


def el_respaldo_se_anota_al_terminar_de_mandarlo_no_al_pedirlo(c):
    """Si la descarga se corta a mitad —el internet del lodge— no se anota nada.
    Anotarlo al pedirlo diria que hay respaldo cuando no lo hay."""
    import inspect
    main = _main()
    fuente = inspect.getsource(main.descargar_respaldo)
    c.cierto("_terminar_respaldo" in fuente and "BackgroundTask" in fuente,
             "la base se anota en la tarea de despues de enviar")
    c.cierto("_anotar_respaldo(" not in fuente,
             "y no se anota en mitad del endpoint")
    fuente_arch = inspect.getsource(main.respaldo_de_archivos)
    c.cierto("_terminar_respaldo" in fuente_arch,
             "los archivos tambien")


def la_pantalla_ensena_cuando_fue(c):
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("/api/respaldo/estado" in pantalla, "la pantalla lo pregunta")
    c.cierto("avisoDeRespaldo(resp && resp.base" in pantalla,
             "y lo ensena en la tarjeta de la base")
    c.cierto("avisoDeRespaldo(resp && resp.archivos" in pantalla,
             "y en la de los archivos")
    # SE DICE «DESCARGA» Y NO «RESPALDO»: lo unico que el sistema vio fue que el archivo
    # salio de aqui. Si despues se guardo en un lugar seguro, eso no puede saberlo.
    c.cierto("Última descarga" in pantalla,
             "y lo llama descarga, que es lo unico que el sistema sabe")


PRUEBAS = [
    la_pantalla_viene_con_etiqueta,
    si_el_navegador_ya_la_tiene_no_se_le_manda,
    una_etiqueta_vieja_si_baja_la_pantalla,
    la_copia_comprimida_y_la_otra_no_comparten_etiqueta,
    la_cabecera_puede_traer_varias_etiquetas,
    una_cabecera_vacia_no_confunde,

    los_grupos_no_se_vuelven_a_bajar_si_no_cambiaron,
    la_etiqueta_sale_del_contenido_y_no_de_una_version_a_mano,
    la_respuesta_se_puede_guardar_pero_no_compartir,
    el_refresco_automatico_devuelve_a_donde_se_estaba_leyendo,
    los_carteles_de_abajo_no_tapan_el_final_de_la_pantalla,

    la_bitacora_se_poda,
    se_borran_las_viejas_y_nunca_las_nuevas,
    la_poda_nunca_deja_la_bitacora_vacia,
    podar_una_bitacora_corta_no_borra_nada,
    el_tope_de_la_bitacora_es_holgado_pero_existe,
    la_bitacora_sigue_anotando_cada_cambio,

    la_sincronizacion_entre_estaciones_ya_no_esta,
    no_queda_ningun_hilo_de_la_sincronizacion,
    en_las_pruebas_no_arranca_ningun_hilo_de_fondo,
    las_direcciones_viejas_del_qr_ya_no_estan,
    las_direcciones_de_la_publicacion_siguen_enteras,
    la_lista_suelta_de_guias_ya_no_esta,

    sin_ningun_respaldo_la_pantalla_lo_dice,
    un_respaldo_de_hoy_no_preocupa,
    un_respaldo_viejo_si_preocupa,
    el_respaldo_se_anota_al_terminar_de_mandarlo_no_al_pedirlo,
    la_pantalla_ensena_cuando_fue,
]

if __name__ == "__main__":
    sys.exit(comun.correr("el servidor", PRUEBAS))
