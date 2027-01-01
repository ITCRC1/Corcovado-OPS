"""Fija el LUGAR COMPARTIDO: spa, Wellness Program y cenas privadas en el mismo sitio.

LO QUE PIDIO EL LODGE (2027-01-01): «el spa, actividades de wellness y algunas cenas
privadas pueda que se realicen en una misma locacion (Casa Shebo). Cuando esto sucede
necesito que se bloquee»:

  · cena a las 19:00 → ni masaje ni wellness ahi desde 2 horas antes;
  · masaje a las 17:00 → ni cena ni wellness 1 hora antes y 1 hora despues.

Decidido con el lodge: el masaje es en Casa Shebo o en la habitacion (en la habitacion
no bloquea nada); la cena sin hora se toma a las 19:00 y dura 2 horas; y el bloqueo es
para TODOS, personal y huesped.

Lo que esta suite cuida es que el bloqueo no tenga puertas traseras. Se puede poner algo
en Casa Shebo desde muchos sitios —alta de cita, cambio de hora, de tratamiento o de
lugar, reactivar una cancelada, el enlace del huesped, y del lado de la cena: el dia, el
lugar, la hora, el alta en Amenidades y la noche desde Restaurantes— y un bloqueo que
se revisa en nueve y se olvida en el decimo no bloquea nada.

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
MANANA = HOY + datetime.timedelta(days=1)
USUARIO = {"id": 1, "username": "prueba", "usuario": "prueba", "rol": "recepcion"}
SHEBO = "Casa Shebo"


def _pms(fecha):
    return fecha.strftime("%d-%m-%y")


def _reserva(conn, conf, hab, noches=3, nombre="Prueba/Ana", estado="POR INGRESAR"):
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status)
           VALUES (?,?,?,?,?,2,0,1,?)""",
        (conf, hab, nombre, _pms(HOY), _pms(HOY + datetime.timedelta(days=noches)), estado))


def _base():
    """Tres reservas en casa: la 07 cena en privado, la 15 y la 21 quieren spa."""
    conn = comun.base_limpia()
    _reserva(conn, "930107", "07", nombre="Montero/Ilse")
    _reserva(conn, "930115", "15", nombre="Quiros/Tomas")
    _reserva(conn, "930121", "21", nombre="Vargas/Lia")
    conn.commit()
    return conn


def _cena(conn, lugar=SHEBO, hora="19:00", fecha=None, conf="930107", oculta=0):
    cur = conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, tarea, area_responsable,
                                       fecha, lugar, hora, oculta)
           VALUES (?, 'Cena privada', 'MANUAL', 'Preparar cena privada', 'Cocina',
                   ?, ?, ?, ?)""",
        (conf, (fecha or HOY).isoformat(), lugar, hora, oculta))
    conn.commit()
    return cur.lastrowid


def _cierto(c, condicion, que, detalle=None):
    """c.cierto, mostrando el detalle cuando falla (el mensaje o la lista de horas)."""
    c.cierto(condicion, que if condicion or detalle is None else f"{que} — {detalle}")


def _http(funcion, *args, **kw):
    """(status, respuesta o detalle) de un endpoint que puede lanzar HTTPException."""
    from fastapi import HTTPException
    try:
        r = funcion(*args, **kw)
        if asyncio.iscoroutine(r):
            r = asyncio.run(r)
        return 200, r
    except HTTPException as e:
        return e.status_code, e.detail


def _masaje(hora, lugar=None, conf="930115", servicio="PACHA", fecha=None):
    """Una cita del spa desde la pantalla. PACHA dura 60 minutos."""
    import main
    payload = {"conf_no": conf, "servicio_codigo": servicio,
               "fecha": (fecha or HOY).isoformat(), "hora": hora}
    if lugar is not None:
        payload["lugar"] = lugar
    return _http(main.crear_cita_spa, payload, user=USUARIO)


def _citas():
    conn = comun.conexion()
    n = conn.execute("SELECT COUNT(*) FROM spa_cita").fetchone()[0]
    conn.close()
    return n


def _yoga_en_shebo(horas=("07:00", "16:00", "18:00")):
    """Una actividad del wellness que se da en Casa Shebo."""
    import main
    _spa.guardar_config_wellness({"horas": list(horas)})
    asyncio.run(main.crear_servicio_spa(
        {"codigo": "yoga", "nombre": "Sunrise Flow", "minutos": 60,
         "programa": "WELLNESS", "cupo": 6, "lugar": SHEBO}, user=USUARIO))


# ---------------------------------------------------------------------------
# La base que ya existe
# ---------------------------------------------------------------------------

def la_base_ya_instalada_recibe_la_hora_y_casa_shebo(c):
    """EL CAMINO DE PRODUCCION: una base con cenas de verdad y SIN la columna de la hora,
    que todavia no conoce Casa Shebo. Se arranca como arranca produccion."""
    import init_db
    conn = comun.base_limpia()
    try:
        _reserva(conn, "930107", "07")
        conn.execute("DELETE FROM cena_lugar WHERE nombre = 'Casa Shebo'")
        conn.execute("DELETE FROM wellness_lugar WHERE nombre = 'Casa Shebo'")
        # Alguien ya lo habia escrito a su manera en la lista del wellness.
        conn.execute("INSERT INTO wellness_lugar (nombre) VALUES ('casa shebo')")
        conn.execute("DELETE FROM sistema_meta WHERE clave = 'casa_shebo_sembrada'")
        conn.execute(
            """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, tarea,
                                           area_responsable, fecha, lugar)
               VALUES ('930107', 'Cena privada', 'MANUAL', 'Preparar cena privada',
                       'Cocina', ?, 'Bar el Bosque')""", (HOY.isoformat(),))
        # La tabla como era: su MISMA definición (clave primaria incluida, que es a la que
        # apunta amenidad_area) sin la columna de la hora. CREATE TABLE ... AS no sirve:
        # pierde la clave primaria y la base queda rota de otra forma.
        import re
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'amenidad_tarea'"
                           ).fetchone()[0]
        sin_hora = re.sub(r",(\s*--[^\n]*)*\s*hora TEXT", "", sql)
        c.cierto(sin_hora != sql, "(control) se encontró la columna de la hora en la tabla")
        viejas = [r[1] for r in conn.execute("PRAGMA table_info(amenidad_tarea)")
                  if r[1] != "hora"]
        conn.commit()
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute(sin_hora.replace("amenidad_tarea", "amenidad_tarea_vieja", 1))
        conn.execute(f"INSERT INTO amenidad_tarea_vieja ({', '.join(viejas)}) "
                     f"SELECT {', '.join(viejas)} FROM amenidad_tarea")
        conn.execute("DROP TABLE amenidad_tarea")
        conn.execute("ALTER TABLE amenidad_tarea_vieja RENAME TO amenidad_tarea")
        conn.commit()
        _cierto(c, "hora" not in {r[1] for r in conn.execute("PRAGMA table_info(amenidad_tarea)")},
                 "(control) la base simulada no tiene la columna de la hora")
    finally:
        conn.close()

    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)

    conn = comun.conexion()
    try:
        c.igual(conn.execute("SELECT lugar, hora FROM amenidad_tarea").fetchone()[:],
                ("Bar el Bosque", None), "la cena que ya estaba sigue ahi, sin hora")
        c.igual([r[0] for r in conn.execute(
                    "SELECT nombre FROM cena_lugar ORDER BY nombre")],
                ["Bar el Bosque", "Casa Shebo"], "Casa Shebo entra en los lugares de cena")
        c.igual([r[0] for r in conn.execute("SELECT nombre FROM wellness_lugar")],
                ["casa shebo"],
                "y en el wellness no se duplica el que ya estaba escrito en minusculas")
    finally:
        conn.close()
    # Y el de minusculas ES el mismo lugar para el bloqueo.
    import lugar_compartido as lc
    c.igual(lc.clave(" casa  shebo "), lc.clave("Casa Shebo"),
            "para el bloqueo, «casa shebo» y «Casa Shebo» son el mismo sitio")


# ---------------------------------------------------------------------------
# Las dos reglas
# ---------------------------------------------------------------------------

def la_cena_bloquea_el_spa_dos_horas_antes(c):
    conn = _base()
    _cena(conn, hora="19:00")
    conn.close()

    st, det = _masaje("17:00")
    c.igual(st, 409, "masaje a las 17:00 con la cena de las 19:00 en Casa Shebo: bloqueado")
    _cierto(c, "Casa Shebo" in det and "17:00" in det and "22:00" in det,
             "y dice donde, y desde y hasta que hora no se puede", det)
    _cierto(c, "hab. 07" in det, "al personal si le dice de que cuarto es la cena", det)
    c.igual(_citas(), 0, "y no quedo nada guardado")

    c.igual(_masaje("16:00")[0], 200, "el de las 16:00 termina a las 17:00: entra")
    c.igual(_masaje("16:15", conf="930121")[0], 409,
            "el de las 16:15 terminaria a las 17:15, ya montando la mesa: no")
    c.igual(_masaje("21:30", conf="930121")[0], 409,
            "despues de la cena tampoco, hasta 1 hora despues de que termine")
    c.igual(_masaje("17:00", lugar="Habitación", conf="930121")[0], 200,
            "el mismo masaje en la habitacion no ocupa Casa Shebo: entra")


def el_masaje_bloquea_la_cena_y_el_wellness(c):
    import main
    conn = _base()
    cena = _cena(conn, lugar="Bar el Bosque", hora=None)
    conn.close()
    _yoga_en_shebo()
    c.igual(_masaje("17:00")[0], 200, "masaje de 17:00 a 18:00 en Casa Shebo")
    main.cambiar_hora_cena(cena, {"hora": "19:00"}, user=USUARIO)

    st, det = _http(main.cambiar_lugar_cena, cena, {"lugar": SHEBO}, user=USUARIO)
    c.igual(st, 409, "pasar la cena de las 19:00 a Casa Shebo: bloqueado")
    _cierto(c, "20:00 o después" in det and "14:00 o antes" in det,
             "y dice a que hora si podria ser la cena", det)
    conn = comun.conexion()
    c.igual(conn.execute("SELECT lugar FROM amenidad_tarea WHERE id = ?",
                         (cena,)).fetchone()[0], "Bar el Bosque",
            "la cena se queda donde estaba")
    conn.close()

    c.igual(_http(main.cambiar_hora_cena, cena, {"hora": "20:00"}, user=USUARIO)[0], 200,
            "a las 20:00 (2 horas despues del masaje) si")
    c.igual(_http(main.cambiar_lugar_cena, cena, {"lugar": SHEBO}, user=USUARIO)[0], 200,
            "y entonces si entra en Casa Shebo")
    st, det = _http(main.cambiar_hora_cena, cena, {"hora": "18:30"}, user=USUARIO)
    c.igual(st, 409, "ya en Casa Shebo, moverla a las 18:30 se bloquea")
    c.igual(_http(main.cambiar_hora_cena, cena, {"hora": "14:00"}, user=USUARIO)[0], 200,
            "a las 14:00 termina a las 16:00 y deja su hora: entra")

    # El wellness frente al masaje de las 17:00: una hora libre de cada lado.
    def yoga(hora, conf="930121"):
        return _http(main.crear_cita_spa, {"conf_no": conf, "servicio_codigo": "YOGA",
                                           "fecha": HOY.isoformat(), "hora": hora},
                     user=USUARIO)[0]
    # La cena de las 14:00 ocupa Casa Shebo hasta las 17:00: se quita para mirar solo
    # el masaje.
    main.cambiar_lugar_cena(cena, {"lugar": ""}, user=USUARIO)
    c.igual(yoga("16:00"), 409, "yoga de 16:00 a 17:00, pegado al masaje: bloqueado")
    c.igual(yoga("18:00"), 409, "yoga a las 18:00, justo al terminar el masaje: bloqueado")
    c.igual(yoga("15:00"), 200, "yoga de 15:00 a 16:00 deja la hora: entra")
    c.igual(yoga("19:00", conf="930107"), 200, "yoga a las 19:00 deja la hora: entra")


def el_orden_en_que_se_agenda_no_cambia_nada(c):
    """El mismo par —masaje a las 17:00, cena a las 19:00— choca lo agende quien lo agende
    primero. Si cada regla se mirara solo desde su lado, con el masaje puesto primero la
    cena de las 19:00 entraria (el masaje deja su hora a las 19:00)."""
    import main
    conn = _base()
    _cena(conn, hora="19:00")
    conn.close()
    c.igual(_masaje("17:00")[0], 409, "cena primero: el masaje no entra")

    conn = _base()
    cena = _cena(conn, lugar=None, hora="19:00")
    conn.close()
    c.igual(_masaje("17:00")[0], 200, "masaje primero")
    c.igual(_http(main.cambiar_lugar_cena, cena, {"lugar": SHEBO}, user=USUARIO)[0], 409,
            "y la cena de las 19:00 tampoco entra: el mismo par, el mismo resultado")


def sin_hora_la_cena_se_toma_a_las_siete(c):
    conn = _base()
    _cena(conn, hora=None)
    conn.close()
    st, det = _masaje("17:30")
    c.igual(st, 409, "cena en Casa Shebo sin hora: se toma a las 19:00 y bloquea")
    _cierto(c, "sin hora puesta" in det, "y lo dice, para que alguien le ponga la hora", det)
    c.igual(_masaje("15:00")[0], 200, "antes de las 17:00 si hay lugar")


def lo_que_no_es_el_mismo_lugar_no_bloquea(c):
    import main
    conn = _base()
    _cena(conn, lugar="Bar el Bosque", hora="19:00")
    conn.close()
    c.igual(_masaje("17:30")[0], 200, "una cena en Bar el Bosque no toca el spa")

    conn = _base()
    _cena(conn, hora="19:00", oculta=1)
    conn.execute("UPDATE reserva SET res_status = 'CANCELADA' WHERE conf_no = '930121'")
    conn.commit()
    _cena(conn, hora="19:00", conf="930121")
    conn.close()
    c.igual(_masaje("17:30")[0], 200,
            "ni una cena quitada de la lista ni la de una reserva cancelada")

    conn = _base()
    _cena(conn, hora="19:00", fecha=MANANA)
    conn.close()
    c.igual(_masaje("17:30")[0], 200, "ni una cena de otro dia")

    # Dos masajes a la vez en Casa Shebo no se bloquean aqui: eso lo miran las cabinas.
    c.igual(_masaje("10:00")[0], 200, "masaje a las 10:00")
    st, r = _masaje("10:00", conf="930121")
    c.igual(st, 200, "y otro a la misma hora entra: lo de las cabinas sigue siendo aviso")


# ---------------------------------------------------------------------------
# Lo que se ofrece es lo que se acepta
# ---------------------------------------------------------------------------

def las_horas_que_se_ofrecen_son_las_que_se_aceptan(c):
    import main
    conn = _base()
    _cena(conn, hora="19:00")
    t = _spa.token_de_reserva(conn, "930115")
    conn.commit()
    conn.close()

    d = main.disponibilidad_spa(fecha=HOY.isoformat(), servicio="PACHA", user=USUARIO)
    _cierto(c, "16:00" in d["horas"] and "16:15" not in d["horas"]
             and "17:00" not in d["horas"],
             "la pantalla no ofrece las horas que chocan con la cena", d["horas"])
    d = main.disponibilidad_spa(fecha=HOY.isoformat(), servicio="PACHA",
                                lugar="Habitación", user=USUARIO)
    _cierto(c, "17:00" in d["horas"], "en la habitacion si las ofrece", d["horas"])

    h = main.spa_publico_horas("930115", t, HOY.isoformat(), "PACHA")["horas"]
    _cierto(c, "16:00" in h and "17:00" not in h and "18:00" not in h,
             "al huesped tampoco se le ofrecen", h)

    pedido = {"servicio_codigo": "PACHA", "fecha": HOY.isoformat(), "hora": "17:00",
              "nombre_huesped": "Tomas Quiros", "acepto_terminos": True}
    st, det = _http(main.spa_publico_pedir, "930115", t, dict(pedido))
    c.igual(st, 409, "y si la pide igual (enlace tocado a mano), se bloquea")
    _cierto(c, "07" not in det and "Casa Shebo" not in det and "cena" not in det,
             "sin contarle al huesped que otro cuarto cena ahi esa noche", det)

    # LA PUERTA TRASERA: pedirla «en la habitacion» desde el enlace.
    st, _ = _http(main.spa_publico_pedir, "930115", t, dict(pedido, lugar="Habitación"))
    c.igual(st, 409, "escribir «Habitación» en el pedido no se salta el bloqueo")
    st, r = _http(main.spa_publico_pedir, "930115", t,
                  dict(pedido, hora="11:00", lugar="Habitación"))
    c.igual(st, 200, "a una hora libre si entra")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT lugar FROM spa_cita WHERE id = ?", (r["id"],)).fetchone()[0],
            None, "y queda en el spa: el lugar lo decide el equipo, no el enlace")
    conn.close()


def el_enlace_del_wellness_tampoco_ofrece_lo_bloqueado(c):
    import main
    conn = _base()
    _cena(conn, hora="19:00")
    t = _spa.token_de_reserva(conn, "930115")
    conn.commit()
    conn.close()
    _yoga_en_shebo(("07:00", "16:00", "18:00"))

    h = main.spa_publico_horas("930115", t, HOY.isoformat(), "YOGA")["horas"]
    c.igual(h, ["07:00", "16:00"], "la sesion de las 18:00 en Casa Shebo no se ofrece")
    d = main.disponibilidad_spa(fecha=HOY.isoformat(), servicio="YOGA", user=USUARIO)
    c.igual(d["horas"], ["07:00", "16:00"], "ni en la pantalla")
    st, _ = _http(main.spa_publico_pedir, "930115", t, {
        "servicio_codigo": "YOGA", "fecha": HOY.isoformat(), "hora": "18:00",
        "nombre_huesped": "Tomas Quiros", "acepto_terminos": True})
    c.igual(st, 409, "y pedirla igual se bloquea")
    d = main.disponibilidad_spa(fecha=HOY.isoformat(), servicio="YOGA", lugar="Deck",
                                user=USUARIO)
    c.igual(d["horas"], ["07:00", "16:00", "18:00"],
            "en otro lugar la de las 18:00 si esta libre")


# ---------------------------------------------------------------------------
# Las otras puertas del lado del spa
# ---------------------------------------------------------------------------

def cambiar_una_cita_tambien_se_bloquea(c):
    import main
    conn = _base()
    _cena(conn, hora="19:00")
    conn.close()
    st, r = _masaje("15:00")
    cita = r["id"]

    st, det = _http(main.mover_cita_spa, cita, {"hora": "17:30"}, user=USUARIO)
    c.igual(st, 409, "moverla a las 17:30 se bloquea")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT hora FROM spa_cita WHERE id = ?", (cita,)).fetchone()[0],
            "15:00", "y la cita se queda a las 15:00")
    conn.close()

    c.igual(_http(main.mover_cita_spa, cita, {"lugar": "Habitación"}, user=USUARIO)[0], 200,
            "pasarla a la habitacion")
    c.igual(_http(main.mover_cita_spa, cita, {"hora": "17:30"}, user=USUARIO)[0], 200,
            "y ahi si puede ser a las 17:30")
    c.igual(_http(main.mover_cita_spa, cita, {"lugar": ""}, user=USUARIO)[0], 409,
            "devolverla al spa a las 17:30 se bloquea")
    c.igual(_http(main.mover_cita_spa, cita, {"lugar": "Piscina"}, user=USUARIO)[0], 400,
            "un lugar que no es el spa ni la habitacion no se acepta")

    # EL TRATAMIENTO ALARGA LA CITA: de 60 a 90 minutos termina ya montando la mesa.
    st, r = _masaje("15:45", conf="930121")
    c.igual(_http(main.mover_cita_spa, r["id"], {"servicio": "FRESH"}, user=USUARIO)[0], 409,
            "cambiarla a un tratamiento de 90′ que termina a las 17:15 se bloquea")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT servicio_codigo, minutos FROM spa_cita WHERE id = ?",
                         (r["id"],)).fetchone()[:], ("PACHA", 60),
            "y se queda con su tratamiento y su duracion")
    conn.close()

    # Una cita vieja que ya quedo encima (la cena se fecho despues): cambiarle la
    # terapeuta no puede quedar trabado por un choque que no causa ese cambio.
    conn = comun.conexion()
    vieja = conn.execute(
        """INSERT INTO spa_cita (conf_no, room_no, servicio_codigo, fecha, hora, minutos,
                                 estado, origen, programa)
           VALUES ('930107', '07', 'PACHA', ?, '18:00', 60, 'CONFIRMADA', 'RECEPCION',
                   'SPA')""", (HOY.isoformat(),)).lastrowid
    conn.commit()
    conn.close()
    c.igual(_http(main.mover_cita_spa, vieja, {"terapeuta": "Hellen"}, user=USUARIO)[0], 200,
            "a la que ya estaba encima se le puede cambiar la terapeuta")
    agenda = main.listar_citas_spa(fecha=HOY.isoformat(), user=USUARIO)
    fila = next(x for x in agenda["citas"] if x["id"] == vieja)
    _cierto(c, any("Casa Shebo" in m for m in fila["choques"]),
             "y la agenda la marca, para que alguien la resuelva", fila["choques"])


def reactivar_una_cancelada_tambien(c):
    import main
    conn = _base()
    conn.close()
    st, r = _masaje("17:00")
    main.estado_cita_spa(r["id"], "CANCELADA", user=USUARIO)
    conn = comun.conexion()
    _cena(conn, hora="19:00")
    conn.close()
    st, det = _http(main.estado_cita_spa, r["id"], "CONFIRMADA", user=USUARIO)
    c.igual(st, 409, "mientras estuvo cancelada entro una cena: reactivarla se bloquea")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT estado FROM spa_cita WHERE id = ?", (r["id"],)).fetchone()[0],
            "CANCELADA", "y sigue cancelada")
    conn.close()


# ---------------------------------------------------------------------------
# Las otras puertas del lado de la cena
# ---------------------------------------------------------------------------

def la_cena_tampoco_entra_por_otro_lado(c):
    import main
    conn = _base()
    otra_noche = _cena(conn, hora="19:00", fecha=MANANA)
    conn.close()
    c.igual(_masaje("17:00")[0], 200, "masaje de hoy a las 17:00 en Casa Shebo")

    st, _ = _http(main.cambiar_fecha_amenidad, otra_noche, {"fecha": HOY.isoformat()},
                  user=USUARIO)
    c.igual(st, 409, "pasar la cena de mañana a hoy se bloquea")
    conn = comun.conexion()
    c.igual(conn.execute("SELECT fecha FROM amenidad_tarea WHERE id = ?",
                         (otra_noche,)).fetchone()[0], MANANA.isoformat(),
            "y se queda mañana")
    conn.close()

    antes = _contar_cenas()
    st, _ = _http(main.crear_amenidad_manual,
                  {"conf_no": "930121", "amenidad": "Cena privada", "fecha": HOY.isoformat(),
                   "lugar": SHEBO, "hora": "19:00", "areas": ["Cocina"]}, user=USUARIO)
    c.igual(st, 409, "crear una cena de hoy en Casa Shebo a las 19:00 se bloquea")
    c.igual(_contar_cenas(), antes, "y no queda creada a medias")
    st, _ = _http(main.crear_amenidad_manual,
                  {"conf_no": "930121", "amenidad": "Cena privada", "fecha": HOY.isoformat(),
                   "lugar": SHEBO, "areas": ["Cocina"]}, user=USUARIO)
    c.igual(st, 409, "sin hora tambien: se toma a las 19:00")
    st, _ = _http(main.crear_amenidad_manual,
                  {"conf_no": "930121", "amenidad": "Cena privada", "fecha": HOY.isoformat(),
                   "lugar": SHEBO, "hora": "20:00", "areas": ["Cocina"]}, user=USUARIO)
    c.igual(st, 200, "a las 20:00 si se crea")
    st, _ = _http(main.crear_amenidad_manual,
                  {"conf_no": "930121", "amenidad": "Preferencia del huésped",
                   "hora": "19:00", "areas": ["Recepción"]}, user=USUARIO)
    c.igual(st, 400, "la hora es solo de las cenas privadas")

    # La noche desde Restaurantes (la otra puerta que le pone el dia a la cena).
    conn = _base()
    _cena(conn, hora="19:00", fecha=MANANA, conf="930107")
    conn.close()
    c.igual(_masaje("17:00")[0], 200, "otra vez el masaje de las 17:00")
    st, _ = _http(main.restaurantes_cena_privada,
                  {"conf_no": "930107", "fecha": HOY.isoformat()},
                  user={"id": 1, "username": "prueba", "rol": "recepcion",
                        "permisos_json": '{"restaurantes": "escribir"}'})
    c.igual(st, 409, "ponerle la noche de hoy desde Restaurantes tambien se bloquea")


def _contar_cenas():
    conn = comun.conexion()
    n = conn.execute("SELECT COUNT(*) FROM amenidad_tarea WHERE amenidad = 'Cena privada'"
                     ).fetchone()[0]
    conn.close()
    return n


def recargar_el_reporte_no_borra_la_hora(c):
    """La hora la pone recepcion y el reporte no la sabe: la siguiente carga del PDF la
    tiene que respetar, como respeta el lugar."""
    import main
    comun.base_limpia().close()
    d = lambda n: _pms(HOY + datetime.timedelta(days=n))
    rs = [dict(comun.reserva(931001, "07", d(0), d(3), adl=2,
                             nombre_principal="Ilse Montero"),
               notas="Cena privada para el aniversario, 2 pax")]
    comun.cargar(rs, vistas=rs)
    conn = comun.conexion()
    cena = conn.execute("SELECT id FROM amenidad_tarea WHERE amenidad LIKE '%rivad%'"
                        ).fetchone()
    conn.close()
    _cierto(c, cena is not None, "(control) el reporte trae la cena privada")
    if not cena:
        return
    main.cambiar_hora_cena(cena[0], {"hora": "19:30"}, user=USUARIO)
    comun.cargar(rs, vistas=rs)
    conn = comun.conexion()
    c.igual(conn.execute("SELECT hora FROM amenidad_tarea WHERE amenidad LIKE '%rivad%'"
                         ).fetchone()[0], "19:30", "la hora sigue despues de recargar")
    conn.close()
    st, _ = _http(main.cambiar_hora_cena, cena[0], {"hora": "siete"}, user=USUARIO)
    c.igual(st, 400, "una hora que no es hora se rechaza")


# ---------------------------------------------------------------------------
# La configuracion, el itinerario y la pantalla
# ---------------------------------------------------------------------------

def el_lugar_del_spa_se_configura(c):
    import main
    conn = _base()
    _cena(conn, hora="19:00")
    conn.close()
    c.igual(_spa.cargar_config()["lugar"], "Casa Shebo", "el spa esta en Casa Shebo")
    _spa.guardar_config({"abre": "09:30", "cierra": "20:00", "minutos_entre": 30,
                         "lugar": "Villa Norte"})
    c.igual(_masaje("17:00")[0], 200,
            "si el spa se muda a otro sitio, la cena de Casa Shebo ya no lo bloquea")
    _spa.guardar_config({"abre": "09:00", "cierra": "20:00", "minutos_entre": 30})
    c.igual(_spa.cargar_config()["lugar"], "Villa Norte",
            "guardar el horario sin el lugar no lo borra")
    try:
        _spa.guardar_config({"abre": "09:00", "cierra": "20:00", "lugar": "  "})
        _cierto(c, False, "el lugar del spa no puede quedar vacio")
    except ValueError:
        _cierto(c, True, "el lugar del spa no puede quedar vacio")
    _spa.guardar_config({"abre": "09:30", "cierra": "20:00", "minutos_entre": 30,
                         "lugar": "casa shebo"})
    c.igual(_masaje("17:00", conf="930121")[0], 409,
            "escrito en minusculas sigue siendo Casa Shebo")


def el_itinerario_dice_si_es_en_la_habitacion(c):
    import itinerario
    import traducciones
    en_cuarto = itinerario.texto_cita_spa({"tratamiento": "Jungle Bliss", "minutos": 40,
                                           "hora": "17:00", "lugar": "Habitación"})
    _cierto(c, "come to your room" in en_cuarto["detalles"]
             and "at the spa" not in en_cuarto["detalles"],
             "en la habitacion no le dice que vaya al spa", en_cuarto["detalles"])
    en_spa = itinerario.texto_cita_spa({"tratamiento": "Jungle Bliss", "minutos": 40,
                                        "hora": "17:00", "lugar": None})
    _cierto(c, "at the spa" in en_spa["detalles"], "en el spa, como siempre")
    _cierto(c, "irá a tu habitación" in traducciones.traducir_texto(en_cuarto["detalles"], "es"),
             "y se traduce", traducciones.traducir_texto(en_cuarto["detalles"], "es"))


def la_pantalla_tiene_donde_elegir(c):
    html = io.open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                                "frontend", "index.html"), encoding="utf-8").read()
    for pieza, que in (("function opcionesLugarSpa", "el masaje se elige en el spa o la habitación"),
                       ("function guardarHoraCena", "la cena tiene su hora en Amenidades"),
                       ('id="na-hora"', "y al agregarla"),
                       ('id="hs-lugar"', "el sitio del spa se define en su horario"),
                       ("res.status === 409", "los bloqueos se muestran en una ventana")):
        _cierto(c, pieza in html, que)


PRUEBAS = [
    la_base_ya_instalada_recibe_la_hora_y_casa_shebo,
    la_cena_bloquea_el_spa_dos_horas_antes,
    el_masaje_bloquea_la_cena_y_el_wellness,
    el_orden_en_que_se_agenda_no_cambia_nada,
    sin_hora_la_cena_se_toma_a_las_siete,
    lo_que_no_es_el_mismo_lugar_no_bloquea,
    las_horas_que_se_ofrecen_son_las_que_se_aceptan,
    el_enlace_del_wellness_tampoco_ofrece_lo_bloqueado,
    cambiar_una_cita_tambien_se_bloquea,
    reactivar_una_cancelada_tambien,
    la_cena_tampoco_entra_por_otro_lado,
    recargar_el_reporte_no_borra_la_hora,
    el_lugar_del_spa_se_configura,
    el_itinerario_dice_si_es_en_la_habitacion,
    la_pantalla_tiene_donde_elegir,
]

if __name__ == "__main__":
    sys.exit(comun.correr("lugar compartido", PRUEBAS))
