"""Fija el Wellness Program: la segunda agenda de la pantalla de Wellness y Spa.

LO QUE PIDIO EL LODGE (2027-01-01): «en el apartado de Spa, un boton que se llame
Wellness Program, que trabaje de la misma forma que se agenda un tratamiento de spa
(lugares de la actividad por definir, horas establecidas por definir), crear link para
reservas de huespedes, y en el mismo boton de crear citas ya existente poder escoger si
es para spa o wellness program».

Vive en las MISMAS tablas que el spa, marcado con `programa`. Lo que esta suite fija es
que las dos agendas no se pisen, que es como esto se romperia sin dar ningun error:

  · una clase de yoga contada como cabina ocupada le cierra horas al spa;
  · un masaje medido con la regla del cupo deja entrar a dos en una camilla;
  · el huesped pide por su enlace una sesion que no existe o que ya esta llena, y se va
    creyendo que la tiene;
  · el itinerario le dice «llega al spa» para una clase que es en el deck.

Los nombres de huespedes son inventados.
"""
import asyncio
import contextlib
import datetime
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

for _clave in [k for k in os.environ if k.startswith("BUZON_")]:
    os.environ.pop(_clave)

import comun                                     # noqa: E402

import spa as _spa                               # noqa: E402

HOY = datetime.date.today()
USUARIO = {"id": 1, "username": "prueba", "usuario": "prueba", "rol": "recepcion"}


def _pms(fecha):
    return fecha.strftime("%d-%m-%y")


def _reserva(conn, conf, hab, noches=3, nombre="Prueba/Ana"):
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status)
           VALUES (?,?,?,?,?,2,0,1,'POR INGRESAR')""",
        (conf, hab, nombre, _pms(HOY), _pms(HOY + datetime.timedelta(days=noches))))


def _base_con_programa(horas=("07:00", "16:00"), cupo=2):
    """Una base con lo que el lodge va a definir: dos lugares, horas y dos actividades."""
    import main
    conn = comun.base_limpia()
    conn.close()
    _spa.guardar_config_wellness({"horas": list(horas)})
    main.wellness_lugar_agregar({"nombre": "Deck del río"}, user=USUARIO)
    main.wellness_lugar_agregar({"nombre": "Playa"}, user=USUARIO)
    asyncio.run(main.crear_servicio_spa(
        {"codigo": "yoga", "nombre": "Sunrise Flow", "minutos": 60,
         "programa": "WELLNESS", "cupo": cupo, "lugar": "Deck del río"}, user=USUARIO))
    asyncio.run(main.crear_servicio_spa(
        {"codigo": "medita", "nombre": "Meditación guiada", "minutos": 45,
         "programa": "WELLNESS", "cupo": 1, "lugar": "Playa"}, user=USUARIO))
    return comun.conexion()


def _cita(conn, servicio, hora, programa="WELLNESS", lugar=None, terapeuta=None,
          room_no="12", estado="CONFIRMADA", conf_no=None):
    minutos = conn.execute("SELECT minutos FROM spa_servicio WHERE codigo = ?",
                           (servicio,)).fetchone()[0]
    cur = conn.execute(
        """INSERT INTO spa_cita (conf_no, room_no, nombre_huesped, servicio_codigo, fecha,
                                 hora, minutos, terapeuta, estado, origen, programa, lugar)
           VALUES (?,?,'Prueba',?,?,?,?,?,?,'RECEPCION',?,?)""",
        (conf_no, room_no, servicio, HOY.isoformat(), hora, minutos, terapeuta, estado,
         programa, lugar))
    conn.commit()
    return cur.lastrowid


def _http(funcion, *args, **kw):
    """(status, detalle) de un endpoint que puede lanzar HTTPException."""
    from fastapi import HTTPException
    try:
        r = funcion(*args, **kw)
        if asyncio.iscoroutine(r):
            r = asyncio.run(r)
        return 200, r
    except HTTPException as e:
        return e.status_code, e.detail


# ---------------------------------------------------------------------------
# La base que ya existe
# ---------------------------------------------------------------------------

def la_base_ya_instalada_recibe_el_programa(c):
    """EL CAMINO DE PRODUCCION. La base de Railway tiene spa_servicio y spa_cita SIN las
    columnas nuevas, con citas de verdad. Recrear la base no prueba eso: nace con las
    columnas. Se quitan a mano y se arranca como arranca produccion."""
    import init_db
    conn = comun.base_limpia()
    try:
        _cita(conn, "JUNGLE", "10:00", programa="SPA")
        # Las tablas como estaban antes: se rehacen con sus columnas viejas. (DROP COLUMN
        # no sirve aquí: SQLite lo rechaza por los disparadores de la bitácora.)
        for tabla, nuevas in (("spa_cita", {"programa", "lugar"}),
                              ("spa_servicio", {"programa", "cupo", "lugar"})):
            viejas = [r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")
                      if r[1] not in nuevas]
            cols = ", ".join(viejas)
            conn.execute(f"CREATE TABLE {tabla}_vieja AS SELECT {cols} FROM {tabla}")
            conn.execute(f"DROP TABLE {tabla}")
            conn.execute(f"ALTER TABLE {tabla}_vieja RENAME TO {tabla}")
        conn.execute("DROP TABLE wellness_lugar")
        conn.commit()
        c.cierto("programa" not in {r[1] for r in conn.execute("PRAGMA table_info(spa_cita)")},
                 "(control) la base simulada no tiene la columna")
        c.igual(conn.execute("SELECT COUNT(*) FROM spa_cita").fetchone()[0], 1,
                "(control) y tiene la cita vieja")
    finally:
        conn.close()

    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)

    conn = comun.conexion()
    c.igual(conn.execute("SELECT programa, lugar FROM spa_cita").fetchone()[:],
            ("SPA", None), "la cita que ya estaba queda como del spa, que es lo que era")
    c.igual({r[0] for r in conn.execute("SELECT DISTINCT programa FROM spa_servicio")},
            {"SPA"}, "y los tratamientos que ya estaban, tambien")
    c.igual(conn.execute("SELECT COUNT(*) FROM wellness_lugar").fetchone()[0], 0,
            "la lista de lugares existe y nace vacia: «por definir»")
    conn.close()


# ---------------------------------------------------------------------------
# Horas, lugares y actividades
# ---------------------------------------------------------------------------

def las_horas_del_programa_se_guardan_limpias(c):
    comun.base_limpia().close()
    c.igual(_spa.cargar_config_wellness()["horas"], [],
            "sin definir, no hay horas: el lodge las va a poner")
    g = _spa.guardar_config_wellness({"horas": ["16:30 ", "7:00", "07:00", "  "]})
    c.igual(g["horas"], ["07:00", "16:30"],
            "«7:00» y «07:00» son la misma sesion, y quedan en orden")
    c.igual(_spa.cargar_config_wellness()["horas"], ["07:00", "16:30"], "y se leen igual")
    try:
        _spa.guardar_config_wellness({"horas": ["07:00", "siete"]})
        c.cierto(False, "una hora que no es hora se rechaza")
    except ValueError:
        c.cierto(True, "una hora que no es hora se rechaza")
    c.igual(_spa.cargar_config_wellness()["horas"], ["07:00", "16:30"],
            "y el rechazo no borra las que habia")


def las_actividades_se_crean_con_cupo_y_lugar(c):
    import main
    conn = _base_con_programa(cupo=8)
    f = dict(conn.execute("SELECT * FROM spa_servicio WHERE codigo = 'YOGA'").fetchone())
    conn.close()
    c.igual((f["programa"], f["cupo"], f["lugar"], f["tipo"]),
            ("WELLNESS", 8, "Deck del río", "ACTIVIDAD"),
            "la actividad queda del programa, con su cupo y su lugar de siempre")

    st, det = _http(main.crear_servicio_spa, {"codigo": "X1", "nombre": "X", "minutos": 30,
                                              "programa": "WELLNESS", "lugar": "Azotea"},
                    user=USUARIO)
    c.igual(st, 400, "un lugar que no esta en la lista se rechaza")
    st, _ = _http(main.crear_servicio_spa, {"codigo": "X2", "nombre": "X", "minutos": 30,
                                            "programa": "WELLNESS", "cupo": 0}, user=USUARIO)
    c.igual(st, 400, "un cupo de cero se rechaza")

    # Editar: cupo y lugar si; el programa NO (las citas que tiene quedarian mal contadas).
    asyncio.run(main.editar_servicio_spa("YOGA", {"cupo": "12", "lugar": "playa",
                                                  "programa": "SPA"}, user=USUARIO))
    conn = comun.conexion()
    f = dict(conn.execute("SELECT * FROM spa_servicio WHERE codigo = 'YOGA'").fetchone())
    conn.close()
    c.igual(f["cupo"], 12, "el cupo se edita")
    c.igual(f["lugar"], "Playa", "el lugar se edita, escrito como en la lista")
    c.igual(f["programa"], "WELLNESS", "y el programa no cambia aunque se mande")

    # Un tratamiento del spa creado como siempre sigue siendo del spa.
    asyncio.run(main.crear_servicio_spa({"codigo": "prueba50", "nombre": "Masaje prueba",
                                         "minutos": 50}, user=USUARIO))
    conn = comun.conexion()
    c.igual(conn.execute("SELECT programa FROM spa_servicio WHERE codigo='PRUEBA50'").fetchone()[0],
            "SPA", "lo que se crea sin decir programa es del spa, como antes")
    conn.close()


def renombrar_un_lugar_arrastra_las_citas(c):
    import main
    conn = _base_con_programa()
    cita = _cita(conn, "YOGA", "07:00", lugar="Deck del río")
    lugar_id = conn.execute("SELECT id FROM wellness_lugar WHERE nombre = 'Deck del río'").fetchone()[0]
    conn.close()
    main.wellness_lugar_editar(lugar_id, {"nombre": "Deck del Río"}, user=USUARIO)
    conn = comun.conexion()
    c.igual(conn.execute("SELECT lugar FROM spa_cita WHERE id = ?", (cita,)).fetchone()[0],
            "Deck del Río", "la cita lleva el nombre corregido")
    c.igual(conn.execute("SELECT lugar FROM spa_servicio WHERE codigo='YOGA'").fetchone()[0],
            "Deck del Río", "y la actividad tambien")
    conn.close()
    st, _ = _http(main.wellness_lugar_agregar, {"nombre": "playa "}, user=USUARIO)
    c.igual(st, 400, "«playa » no entra como un lugar nuevo: ya existe «Playa»")


# ---------------------------------------------------------------------------
# Las reglas de la hora
# ---------------------------------------------------------------------------

def el_cupo_deja_entrar_hasta_llenar(c):
    conn = _base_con_programa(cupo=2)
    cfg_w = _spa.cargar_config_wellness()
    yoga = dict(conn.execute("SELECT * FROM spa_servicio WHERE codigo='YOGA'").fetchone())
    _cita(conn, "YOGA", "07:00", lugar="Deck del río", room_no="12")
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    c.igual(_spa.revisar_choque_wellness(citas, yoga, "07:00", cfg_w, lugar="Deck del río"), [],
            "la segunda persona entra en la misma sesion: no choca con la primera")
    _cita(conn, "YOGA", "07:00", lugar="Deck del río", room_no="14")
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    avisos = _spa.revisar_choque_wellness(citas, yoga, "07:00", cfg_w, lugar="Deck del río")
    c.cierto(any("llena" in a for a in avisos), "la tercera ya no: la sesion esta llena")
    c.igual(_spa.revisar_choque_wellness(citas, yoga, "16:00", cfg_w, lugar="Deck del río"), [],
            "a las 16:00 la misma actividad tiene lugar")
    c.igual(_spa.horas_libres_wellness(citas, yoga, cfg_w), ["16:00"],
            "y al huesped solo se le ofrece la que tiene lugar")
    # Una cancelada no ocupa lugar.
    conn.execute("UPDATE spa_cita SET estado = 'CANCELADA' WHERE room_no = '14'")
    conn.commit()
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    c.igual(_spa.horas_libres_wellness(citas, yoga, cfg_w), ["07:00", "16:00"],
            "cancelar una devuelve el lugar")
    conn.close()


def fuera_de_las_horas_establecidas_se_avisa(c):
    conn = _base_con_programa()
    yoga = dict(conn.execute("SELECT * FROM spa_servicio WHERE codigo='YOGA'").fetchone())
    avisos = _spa.revisar_choque_wellness([], yoga, "09:15", _spa.cargar_config_wellness())
    c.cierto(any("horas del programa" in a for a in avisos),
             "las 9:15 no es una de las horas del programa")
    c.igual(_spa.revisar_choque_wellness([], yoga, "09:15", {"horas": []}), [],
            "sin horas definidas no se avisa: recepcion agenda a la que acuerde")
    c.igual(_spa.horas_libres_wellness([], yoga, {"horas": []}), [],
            "pero al huesped no se le ofrece ninguna")
    conn.close()


def dos_actividades_no_comparten_lugar_a_la_vez(c):
    conn = _base_con_programa()
    cfg_w = _spa.cargar_config_wellness()
    medita = dict(conn.execute("SELECT * FROM spa_servicio WHERE codigo='MEDITA'").fetchone())
    _cita(conn, "YOGA", "07:00", lugar="Playa")
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    avisos = _spa.revisar_choque_wellness(citas, medita, "07:00", cfg_w, lugar="Playa")
    c.cierto(any("Playa" in a and "ocupado" in a for a in avisos),
             "la meditacion no puede estar en la playa mientras esta el yoga")
    c.igual(_spa.revisar_choque_wellness(citas, medita, "07:00", cfg_w, lugar="Deck del río"), [],
            "en otro lugar si cabe")
    conn.close()


def la_instructora_no_puede_estar_en_dos_sitios(c):
    """Las terapeutas dan tambien las clases. Hellen no puede dar el yoga de las 7 y un
    masaje a las 7:30 — y mirando cada agenda por separado eso no se veria en ninguna."""
    import main
    conn = _base_con_programa()
    _cita(conn, "YOGA", "07:00", lugar="Deck del río", terapeuta="Hellen")
    conn.execute("UPDATE spa_terapeuta SET activo = 1")
    conn.commit()
    _cita(conn, "JUNGLE", "07:30", programa="SPA", terapeuta="Hellen", room_no="20")
    conn.close()
    d = main.listar_citas_spa(fecha=HOY.isoformat(), user=USUARIO)
    por_prog = {x["programa"]: x for x in d["citas"]}
    c.cierto(any("Hellen" in a for a in por_prog["SPA"]["choques"]),
             "el masaje avisa que Hellen esta en el yoga")
    c.cierto(any("Hellen" in a for a in por_prog["WELLNESS"]["choques"]),
             "y el yoga avisa que Hellen tiene un masaje")


def el_yoga_no_le_quita_cabina_al_spa(c):
    """Seis personas en la clase del deck no son seis terapeutas ocupadas."""
    conn = _base_con_programa(cupo=10)
    cfg = _spa.cargar_config()
    terapeutas = [r[0] for r in conn.execute(
        "SELECT nombre FROM spa_terapeuta WHERE activo = 1")]
    for i in range(6):
        _cita(conn, "YOGA", "10:00", lugar="Deck del río", room_no=str(30 + i))
    for i in range(len(terapeutas) - 1):
        _cita(conn, "JUNGLE", "10:00", programa="SPA", room_no=str(40 + i))
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    c.igual(_spa.revisar_choque(citas, "10:00", 40, terapeutas, cfg), [],
            "el ultimo masaje cabe: las del yoga no ocupan cabina")
    # Si la clase la da una terapeuta, esa SI esta ocupada — una vez, no seis.
    conn.execute("UPDATE spa_cita SET terapeuta = ? WHERE programa = 'WELLNESS'",
                 (terapeutas[0],))
    conn.commit()
    citas = [dict(r) for r in conn.execute("SELECT * FROM spa_cita")]
    avisos = _spa.revisar_choque(citas, "10:00", 40, terapeutas, cfg)
    c.cierto(avisos and f"ya hay {len(terapeutas)} cita(s)" in avisos[0],
             "con la terapeuta en la clase, el spa tiene una menos, contada una sola vez")
    conn.close()


# ---------------------------------------------------------------------------
# «Nueva cita»: el selector de spa o wellness
# ---------------------------------------------------------------------------

def la_nueva_cita_se_agenda_en_el_programa_que_se_elige(c):
    import main
    conn = _base_con_programa()
    _reserva(conn, "920001", "12")
    conn.commit()
    conn.close()

    st, r = _http(main.crear_cita_spa, {"programa": "WELLNESS", "conf_no": "920001",
                                        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(),
                                        "hora": "07:00"}, user=USUARIO)
    c.igual(st, 200, "la sesion se agenda")
    conn = comun.conexion()
    f = dict(conn.execute("SELECT * FROM spa_cita WHERE id = ?", (r["id"],)).fetchone())
    conn.close()
    c.igual((f["programa"], f["lugar"], f["estado"], f["room_no"]),
            ("WELLNESS", "Deck del río", "CONFIRMADA", "12"),
            "del programa, con el lugar de siempre, confirmada y con la habitacion de la reserva")
    c.igual(r["avisos"], [], "a una hora establecida y con lugar, sin avisos")

    st, det = _http(main.crear_cita_spa, {"programa": "SPA", "conf_no": "920001",
                                          "servicio_codigo": "YOGA",
                                          "fecha": HOY.isoformat()}, user=USUARIO)
    c.igual(st, 400, "con «Spa» elegido no se puede agendar una actividad del wellness")
    st, _ = _http(main.crear_cita_spa, {"programa": "WELLNESS", "conf_no": "920001",
                                        "servicio_codigo": "JUNGLE",
                                        "fecha": HOY.isoformat()}, user=USUARIO)
    c.igual(st, 400, "ni al reves")
    st, _ = _http(main.crear_cita_spa, {"programa": "WELLNESS", "conf_no": "920001",
                                        "servicio_codigo": "YOGA", "lugar": "Azotea",
                                        "fecha": HOY.isoformat()}, user=USUARIO)
    c.igual(st, 400, "un lugar inventado se rechaza")

    # A mano SI se puede otra hora —lo acordo recepcion— pero se avisa.
    st, r = _http(main.crear_cita_spa, {"programa": "WELLNESS", "conf_no": "920001",
                                        "servicio_codigo": "MEDITA", "lugar": "Playa",
                                        "fecha": HOY.isoformat(), "hora": "09:15"},
                  user=USUARIO)
    c.igual(st, 200, "a otra hora se guarda igual")
    c.cierto(any("horas del programa" in a for a in r["avisos"]), "pero avisando")

    # Un spa de siempre, sin decir programa, sigue siendo del spa.
    st, r = _http(main.crear_cita_spa, {"conf_no": "920001", "servicio_codigo": "JUNGLE",
                                        "fecha": HOY.isoformat(), "hora": "11:00"},
                  user=USUARIO)
    conn = comun.conexion()
    c.igual(conn.execute("SELECT programa, lugar FROM spa_cita WHERE id = ?",
                         (r["id"],)).fetchone()[:], ("SPA", None),
            "la cita de spa de siempre queda del spa y sin lugar")
    conn.close()


def la_agenda_muestra_cada_programa_por_separado(c):
    import main
    conn = _base_con_programa()
    _cita(conn, "YOGA", "07:00", lugar="Deck del río")
    _cita(conn, "JUNGLE", "10:00", programa="SPA")
    conn.close()
    w = main.listar_citas_spa(fecha=HOY.isoformat(), programa="WELLNESS", user=USUARIO)
    s = main.listar_citas_spa(fecha=HOY.isoformat(), programa="SPA", user=USUARIO)
    todo = main.listar_citas_spa(fecha=HOY.isoformat(), user=USUARIO)
    c.igual([x["servicio_codigo"] for x in w["citas"]], ["YOGA"], "la del wellness, sola")
    c.igual([x["servicio_codigo"] for x in s["citas"]], ["JUNGLE"], "la del spa, sola")
    c.igual(len(todo["citas"]), 2, "sin programa, las dos (lo que ya leia esto no cambia)")
    c.igual(w["wellness"]["horas"], ["07:00", "16:00"], "con las horas del programa")
    c.igual([l["nombre"] for l in w["lugares"]], ["Casa Shebo", "Deck del río", "Playa"],
            "y sus lugares (Casa Shebo viene sembrado)")

    # LA AGENDA MIDE CADA CITA CON LA REGLA DE SU PROGRAMA. El yoga de las 7 no es «antes
    # de que abra el spa»: con la regla de las cabinas, toda la agenda del wellness
    # saldría en amarillo y el aviso que sí importa —la sesión llena— se perdería entre
    # los falsos.
    c.igual(w["citas"][0]["choques"], [], "el yoga de las 7 no sale marcado")
    conn = comun.conexion()
    _cita(conn, "YOGA", "07:00", lugar="Deck del río", room_no="14")
    _cita(conn, "YOGA", "07:00", lugar="Deck del río", room_no="16")   # cupo 2: sobra una
    conn.close()
    w = main.listar_citas_spa(fecha=HOY.isoformat(), programa="WELLNESS", user=USUARIO)
    c.cierto(all(any("llena" in a for a in x["choques"]) for x in w["citas"]),
             "con tres en una sesion de dos, la agenda lo marca")


def cambiar_la_sesion_no_la_vuelve_masaje(c):
    import main
    conn = _base_con_programa()
    cita = _cita(conn, "YOGA", "07:00", lugar="Deck del río")
    conn.close()
    st, _ = _http(main.mover_cita_spa, cita, {"servicio": "JUNGLE"}, user=USUARIO)
    c.igual(st, 404, "un tratamiento del spa no se pone en una sesion del wellness")
    st, r = _http(main.mover_cita_spa, cita, {"servicio": "MEDITA", "lugar": "Playa"},
                  user=USUARIO)
    c.igual(st, 200, "otra actividad del mismo programa si")
    conn = comun.conexion()
    f = dict(conn.execute("SELECT * FROM spa_cita WHERE id = ?", (cita,)).fetchone())
    conn.close()
    c.igual((f["servicio_codigo"], f["minutos"], f["lugar"]), ("MEDITA", 45, "Playa"),
            "con su duracion y el lugar nuevo")
    st, _ = _http(main.mover_cita_spa, cita, {"lugar": "Azotea"}, user=USUARIO)
    c.igual(st, 400, "a un lugar que no existe no se mueve")


# ---------------------------------------------------------------------------
# El enlace del huesped
# ---------------------------------------------------------------------------

def el_enlace_del_huesped_pide_sesiones_de_verdad(c):
    """EL CAMINO COMPLETO, como lo hace el huesped: abre su enlace, ve las horas, pide.

    Lo que se fija es que lo que se le OFRECE sea lo que despues se le ACEPTA, y que no
    pueda pedir una sesion llena ni una hora que el programa no da — con el enlace
    tocado a mano, que es publico.
    """
    import main
    conn = _base_con_programa(cupo=1)
    _reserva(conn, "920101", "12", nombre="Lopez/Mara")
    _reserva(conn, "920102", "14", nombre="Diaz/Teo")
    t1 = _spa.token_de_reserva(conn, "920101")
    t2 = _spa.token_de_reserva(conn, "920102")
    conn.commit()
    conn.close()

    d = main.spa_publico_datos("920101", t1, programa="WELLNESS")
    c.igual(sorted(s["codigo"] for s in d["servicios"]), ["MEDITA", "YOGA"],
            "el enlace del wellness ofrece sus actividades y ningun masaje")
    c.igual(d["config"]["horas"], ["07:00", "16:00"], "y dice a que horas son")
    spa = main.spa_publico_datos("920101", t1)
    c.cierto("YOGA" not in [s["codigo"] for s in spa["servicios"]],
             "el del spa no ofrece el yoga")

    h = main.spa_publico_horas("920101", t1, HOY.isoformat(), "YOGA")
    c.igual(h["horas"], ["07:00", "16:00"], "se le ofrecen las dos horas")
    r = asyncio.run(main.spa_publico_pedir("920101", t1, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "hora": "07:00",
        "nombre_huesped": "Mara Lopez", "acepto_terminos": True,
        "lugar": "Azotea"}))                 # el huesped no elige lugar: se ignora
    c.igual([(m["servicio_nombre"], m["lugar"]) for m in r["mis_citas"]],
            [("Sunrise Flow", "Deck del río")],
            "su sesion sale en «lo que ya tienes pedido», con el lugar de siempre")
    conn = comun.conexion()
    f = dict(conn.execute("SELECT * FROM spa_cita WHERE id = ?", (r["id"],)).fetchone())
    conn.close()
    c.igual((f["programa"], f["estado"], f["origen"], f["lugar"]),
            ("WELLNESS", "SOLICITADA", "HUESPED", "Deck del río"),
            "entra del programa, por confirmar, pedida por el huesped")
    c.igual(main.spa_publico_datos("920101", t1)["mis_citas"], [],
            "y no aparece en su enlace del spa")

    # El otro huesped: la de las 7 ya esta llena (cupo 1).
    c.igual(main.spa_publico_horas("920102", t2, HOY.isoformat(), "YOGA")["horas"],
            ["16:00"], "al segundo huesped solo se le ofrece la de las 16:00")
    st, _ = _http(main.spa_publico_pedir, "920102", t2, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "hora": "07:00",
        "acepto_terminos": True})
    c.igual(st, 409, "pedir la llena a mano se rechaza")
    st, _ = _http(main.spa_publico_pedir, "920102", t2, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "hora": "08:00",
        "acepto_terminos": True})
    c.igual(st, 409, "una hora que el programa no da, tambien")
    st, _ = _http(main.spa_publico_pedir, "920102", t2, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "acepto_terminos": True})
    c.igual(st, 409, "y sin hora, tambien")
    st, _ = _http(main.spa_publico_pedir, "920102", t2, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "hora": "16:00",
        "acepto_terminos": True})
    c.igual(st, 200, "la de las 16:00 si")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT COUNT(*) FROM spa_cita").fetchone()[0], 2,
            "quedan exactamente las dos sesiones, ninguna de mas")
    conn.close()

    # Sin horas definidas el huesped no puede pedir nada (y no se cae nada).
    _spa.guardar_config_wellness({"horas": []})
    c.igual(main.spa_publico_horas("920102", t2, HOY.isoformat(), "MEDITA")["horas"], [],
            "sin horas establecidas no se ofrece ninguna")
    st, _ = _http(main.spa_publico_pedir, "920102", t2, {
        "servicio_codigo": "MEDITA", "fecha": HOY.isoformat(), "hora": "07:00",
        "acepto_terminos": True})
    c.igual(st, 409, "ni se acepta ninguna")


def la_pagina_del_wellness_se_sirve_con_su_nombre(c):
    import main
    conn = _base_con_programa()
    _reserva(conn, "920201", "12")
    token = _spa.token_de_reserva(conn, "920201")
    conn.commit()
    conn.close()
    w = main.pagina_wellness_huesped("920201", token).body.decode("utf-8")
    c.cierto("<h1>Wellness Program</h1>" in w, "la pagina se llama Wellness Program")
    c.cierto('PROGRAMA = "WELLNESS"' in w, "y pide los datos del programa")
    c.cierto("Book your session" in w and "Pide tu sesión" in w,
             "con sus textos en los dos idiomas")
    s = main.pagina_spa_huesped("920201", token).body.decode("utf-8")
    c.cierto("<h1>Spa</h1>" in s and 'PROGRAMA = "SPA"' in s,
             "la del spa sigue siendo la del spa")
    st, _ = _http(main.pagina_wellness_huesped, "920201", "codigo-malo")
    c.igual(st, 404, "con un codigo que no es, no abre")

    enlaces = main.enlaces_spa(fecha=HOY.isoformat(), programa="WELLNESS", user=USUARIO)
    rutas = [h["ruta"] for h in enlaces["huespedes"]]
    c.cierto(rutas and all(r.startswith("/wellness/920201/") for r in rutas),
             "el enlace que se copia desde el wellness abre el wellness")
    c.cierto(main.enlaces_spa(fecha=HOY.isoformat(), user=USUARIO)["huespedes"][0]["ruta"]
             .startswith("/spa/"), "y el del spa, el spa")


# ---------------------------------------------------------------------------
# El itinerario y el resto del sistema
# ---------------------------------------------------------------------------

def confirmar_la_sesion_la_pone_en_el_itinerario_con_su_lugar(c):
    import main
    import itinerario as itin
    import traducciones as tr
    conn = _base_con_programa()
    _reserva(conn, "920301", "12")
    conn.commit()
    cita = _cita(conn, "YOGA", "07:00", lugar="Deck del río", estado="SOLICITADA",
                 conf_no="920301")
    conn.close()

    conn = comun.conexion()
    filas = itin.construir_filas(itin.datos_de_reserva(conn, "920301"))
    conn.close()
    c.cierto(not any(i["nombre"] == "Wellness Program" for _, i in filas),
             "por confirmar todavia no se le promete en el itinerario")

    main.estado_cita_spa(cita, "CONFIRMADA", user=USUARIO)
    conn = comun.conexion()
    filas = itin.construir_filas(itin.datos_de_reserva(conn, "920301"))
    conn.close()
    fila = next((i for _, i in filas if i["nombre"] == "Wellness Program"), None)
    c.cierto(fila is not None, "confirmada, sale como Wellness Program")
    if fila:
        c.cierto("Sunrise Flow" in fila["detalles"], "con el nombre de la actividad")
        c.cierto("Location: Deck del río" in fila["detalles"], "y DONDE es")
        c.cierto("spa" not in fila["detalles"].lower(),
                 "sin mandar al huesped al spa")
        c.igual(fila["horario"], "07:00", "a su hora")
        es = tr.traducir_texto(fila["detalles"], "es")
        c.cierto("Lugar: Deck del río" in es and "equipo de bienestar" in es,
                 "y se traduce al espanol")
    c.igual(tr.traducir_actividad("Wellness Program", "es"), "Programa de bienestar",
            "el encabezado tambien")


def el_resumen_del_dia_dice_que_es_del_wellness(c):
    import main
    conn = _base_con_programa()
    _cita(conn, "YOGA", "07:00", lugar="Deck del río")
    conn.close()
    datos = main._datos_del_resumen(HOY.isoformat())
    fila = (datos.get("spa") or [{}])[0]
    c.igual((fila.get("programa"), fila.get("lugar")), ("WELLNESS", "Deck del río"),
            "la hoja del dia sabe que es del wellness y donde")


def la_pantalla_tiene_el_boton_y_el_selector(c):
    """Lo que pidio el lodge, donde lo pidio."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    c.cierto('<span class="largo">Wellness y Spa</span>' in html,
             "el boton principal se llama «Wellness y Spa»")
    i = html.find("async function loadSpa(")
    cuerpo = html[i:html.find("// HOUSEKEEPING", i)]
    c.cierto("pestana(\"WELLNESS\")" in cuerpo and "Wellness Program" in html,
             "la pantalla tiene el boton Wellness Program")
    j = html.find("async function mostrarFormCita(")
    form = html[j:j + 4000]
    c.cierto('id="nc-programa"' in form and 'value="WELLNESS"' in form,
             "«Nueva cita» deja escoger spa o wellness")
    c.cierto("programa," in html[html.find("async function crearCitaSpa("):][:800],
             "y lo manda al guardar")
    c.cierto("function mostrarHorarioWellness(" in html, "las horas y los lugares se definen ahi")
    c.cierto("Actividades del Wellness Program" in html, "y las actividades en Catalogo")
    import auth
    c.cierto(("spa", "Wellness y Spa") in auth.PANTALLAS,
             "el permiso se ve con el mismo nombre")


PRUEBAS = [
    la_base_ya_instalada_recibe_el_programa,
    las_horas_del_programa_se_guardan_limpias,
    las_actividades_se_crean_con_cupo_y_lugar,
    renombrar_un_lugar_arrastra_las_citas,
    el_cupo_deja_entrar_hasta_llenar,
    fuera_de_las_horas_establecidas_se_avisa,
    dos_actividades_no_comparten_lugar_a_la_vez,
    la_instructora_no_puede_estar_en_dos_sitios,
    el_yoga_no_le_quita_cabina_al_spa,
    la_nueva_cita_se_agenda_en_el_programa_que_se_elige,
    la_agenda_muestra_cada_programa_por_separado,
    cambiar_la_sesion_no_la_vuelve_masaje,
    el_enlace_del_huesped_pide_sesiones_de_verdad,
    la_pagina_del_wellness_se_sirve_con_su_nombre,
    confirmar_la_sesion_la_pone_en_el_itinerario_con_su_lugar,
    el_resumen_del_dia_dice_que_es_del_wellness,
    la_pantalla_tiene_el_boton_y_el_selector,
]


if __name__ == "__main__":
    sys.exit(comun.correr("wellness", PRUEBAS))
