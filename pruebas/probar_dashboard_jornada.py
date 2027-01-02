"""El dashboard rehecho (2027-01-02): la jornada con toda la operación y el calendario.

LO QUE PIDIÓ EL LODGE: quitar del dashboard las entradas SINAC y la preparación de
mañana; los tours de hoy plegados como el spa; en la jornada, las comidas, el spa y el
wellness a su hora, las cenas privadas y lo especial, y los botes de Drake y de Sierpe;
y un calendario para ver las jornadas que vienen.

LO QUE FIJA ESTA SUITE. La jornada y el calendario no calculan nada propio: juntan lo
que ya saben Transporte, Restaurantes, el spa y las tarjetas del día. El fallo que se
quiere impedir es el que ya pasó dos veces en este sistema: dos pantallas que cuentan
lo mismo con dos consultas, y un día dicen cosas distintas. Así que cada prueba compara
contra la fuente —traslados.corridas, el horario del huésped, el dashboard de ese día—
y no contra un número escrito a mano que pasaría igual si las dos se equivocan juntas.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(RAIZ, "frontend", "index.html")

HOY = datetime.date.today()
USUARIO = {"usuario": "pruebas", "rol": "ADMIN"}


def _pms(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _dia(n):
    return HOY + datetime.timedelta(days=n)


def _amenidad(conn, conf_no, amenidad, fecha, hora=None, lugar=None, oculta=0):
    cur = conn.execute(
        """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, tarea, area_responsable,
                                       fecha, hora, lugar, oculta)
           VALUES (?,?, 'MANUAL', ?, 'Restaurante', ?,?,?,?)""",
        (conf_no, amenidad, amenidad, fecha, hora, lugar, oculta))
    conn.commit()
    return cur.lastrowid


def _cita(conn, conf_no, room_no, hora, programa="SPA", estado="CONFIRMADA", fecha=None):
    servicio = conn.execute(
        "SELECT codigo FROM spa_servicio ORDER BY codigo LIMIT 1").fetchone()[0]
    conn.execute(
        """INSERT INTO spa_cita (conf_no, room_no, nombre_huesped, servicio_codigo, fecha,
                                 hora, minutos, estado, origen, programa)
           VALUES (?,?, 'Prueba', ?,?,?, 60, ?, 'RECEPCION', ?)""",
        (conf_no, room_no, servicio, (fecha or HOY).isoformat(), hora, estado, programa))
    conn.commit()


def _tour(conn, conf_no, fecha, codigo=None, grupo="A"):
    if codigo is None:
        codigo = conn.execute("SELECT codigo FROM tour_catalogo WHERE activo = 1 "
                              "ORDER BY codigo LIMIT 1").fetchone()[0]
    conn.execute("INSERT INTO tour_asignado (conf_no, fecha, tour_codigo, pax, "
                 "grupo_operativo, origen) VALUES (?,?,?,2,?, 'MANUAL')",
                 (conf_no, fecha.isoformat(), codigo, grupo))
    conn.commit()
    return codigo


def _html():
    with open(INDEX, encoding="utf-8") as f:
        return f.read()


def _funcion(html, firma):
    """El cuerpo de una función del frontend, hasta la siguiente función de primer nivel."""
    i = html.index(firma)
    m = re.compile(r"\n(async )?function ").search(html, i + len(firma))
    return html[i:m.start() if m else len(html)]


# ---------------------------------------------------------------------------
# La jornada de un día
# ---------------------------------------------------------------------------

def los_botes_de_la_jornada_son_los_de_transporte(c):
    """Drake y Sierpe, entradas y salidas, a la misma hora que Transporte."""
    import jornada
    import traslados
    comun.base_limpia().close()
    lote = [
        comun.reserva(810001, "07", _pms(HOY), _pms(_dia(3)), punto_entrada="Drake",
                      hora_vuelo_entrada="08:30"),
        comun.reserva(810002, "12", _pms(HOY), _pms(_dia(3)), punto_entrada="Sierpe"),
        comun.reserva(810003, "21", _pms(_dia(-2)), _pms(HOY), estado="EN CASA",
                      punto_salida="Drake", hora_vuelo_salida="10:00"),
        comun.reserva(810004, "22", _pms(_dia(-2)), _pms(HOY), estado="EN CASA",
                      punto_salida="Sierpe"),
        comun.reserva(810005, "15", _pms(HOY), _pms(_dia(2)), estado="CANCELADA",
                      punto_entrada="Drake", hora_vuelo_entrada="13:00"),
    ]
    comun.cargar(lote, vistas=lote)
    conn = comun.conexion()
    f = HOY.isoformat()
    botes = jornada.traslados_del_dia(conn, f)
    corridas = traslados.corridas(conn, f, f)
    import horas
    c.igual(sorted((b["tipo"], b["punto"], b["hora"], b["pax"]) for b in botes),
            sorted((x["tipo"], x["punto"], horas.normalizar(x["hora"]), x.get("pax") or 0)
                   for x in corridas),
            "cada bote de la jornada es una corrida de Transporte, con su hora (escrita "
            "HH:MM para poder dibujarla: «8:00 a.m.» es las 08:00) y sus pax")
    c.igual(sorted({(b["tipo"], b["punto"]) for b in botes}),
            [("entrada", "Drake"), ("entrada", "Sierpe"), ("salida", "Drake"), ("salida", "Sierpe")],
            "salen los ingresos y las salidas de Drake y de Sierpe")
    c.cierto(all(b["hora"] for b in botes), "y todos con hora, para poder dibujarlos")
    c.cierto(not any("15" in b["habitaciones"] for b in botes),
             "la reserva cancelada no trae bote")
    d = __import__("main").dashboard(f, user=USUARIO)
    c.igual(d["jornada"]["traslados"], botes, "el dashboard manda esos mismos botes")
    conn.close()


def las_comidas_salen_del_horario_del_huesped(c):
    """Si el lodge cambia el horario del itinerario, la jornada lo dice igual."""
    import catalogo_itinerario as cat
    import jornada
    comidas = jornada.comidas()
    c.igual([m["nombre"] for m in comidas], ["Desayuno", "Almuerzo", "Cena"],
            "salen las tres comidas, en el orden del día")
    c.igual(comidas[0]["ini"], 5 * 60 + 45, "el desayuno empieza cuando dice el itinerario")
    c.cierto(all(m["ini"] < m["fin"] for m in comidas), "cada comida termina después de empezar")
    original = list(cat.HORARIOS_LODGE)
    try:
        cat.HORARIOS_LODGE[:] = [("Breakfast", "6:30 a.m. – 9:30 a.m."),
                                 ("Lunch", "12:30 p.m. – 2:00 p.m."),
                                 ("Dinner", "sin horario")]
        cambiadas = jornada.comidas()
        c.igual([(m["nombre"], m["horario"]) for m in cambiadas],
                [("Desayuno", "06:30–09:30"), ("Almuerzo", "12:30–14:00")],
                "el horario cambiado se lee tal cual, y el que no se entiende no se inventa")
    finally:
        cat.HORARIOS_LODGE[:] = original


def las_cenas_y_lo_especial_van_a_su_hora(c):
    import jornada
    comun.base_limpia().close()
    lote = [comun.reserva(820001, "03", _pms(_dia(-1)), _pms(_dia(3)), estado="EN CASA"),
            comun.reserva(820002, "05", _pms(_dia(-1)), _pms(_dia(3)), estado="EN CASA"),
            comun.reserva(820003, "09", _pms(_dia(-1)), _pms(_dia(3)), estado="CANCELADA")]
    comun.cargar(lote, vistas=lote)
    conn = comun.conexion()
    f = HOY.isoformat()
    _amenidad(conn, "820001", "Cena privada", f, hora="8:00 pm", lugar="Casa Shebo")
    _amenidad(conn, "820002", "Cena privada", f)
    _amenidad(conn, "820002", "Fogata en la playa", f, hora="17:30")
    _amenidad(conn, "820002", "Botella de vino", f)                 # sin hora, no es cena
    _amenidad(conn, "820001", "Cena privada", f, hora="19:00", oculta=1)
    _amenidad(conn, "820003", "Cena privada", f, hora="19:00")      # reserva cancelada
    _amenidad(conn, "820001", "Cena privada", _dia(1).isoformat(), hora="19:00")
    cenas = jornada.cenas_del_dia(conn, f)
    por_hab = sorted((x["room_no"], x["que"], x["hora"], x["hora_supuesta"]) for x in cenas)
    c.igual(por_hab, [("03", "Cena privada", "20:00", False),
                      ("05", "Cena privada", "19:00", True),
                      ("05", "Fogata en la playa", "17:30", False)],
            "la cena con hora va a su hora normalizada, la que no tiene se supone a las 19:00 "
            "y lo especial con hora también sale")
    lugar = [x["lugar"] for x in cenas if x["room_no"] == "03"]
    c.igual(lugar, ["Casa Shebo"], "la cena lleva su lugar")
    c.igual(sorted(x["minutos"] for x in cenas), [60, 120, 120],
            "una cena ocupa dos horas en la línea; lo especial, una")
    c.cierto(not any(x["que"] == "Botella de vino" for x in cenas),
             "una amenidad sin hora que no es cena no se dibuja en la jornada")
    conn.close()


# ---------------------------------------------------------------------------
# El calendario
# ---------------------------------------------------------------------------

def _escenario_de_varios_dias():
    comun.base_limpia().close()
    lote = [
        comun.reserva(830001, "07", _pms(HOY), _pms(_dia(3)), punto_entrada="Drake",
                      hora_vuelo_entrada="09:00"),
        comun.reserva(830002, "12", _pms(_dia(1)), _pms(_dia(4)), adl=3, punto_entrada="Sierpe"),
        comun.reserva(830003, "21", _pms(_dia(-3)), _pms(_dia(2)), estado="EN CASA",
                      punto_salida="Drake", hora_vuelo_salida="11:00"),
        comun.reserva(830004, "15", _pms(_dia(2)), _pms(_dia(5)), estado="CANCELADA"),
        # La mudanza: la 06 hasta pasado mañana, y desde ahí la 08. No entra ni sale nadie.
        comun.reserva(830005, "06", _pms(_dia(-1)), _pms(_dia(2)), estado="EN CASA",
                      nombre_principal="Mudanza/Ada"),
        comun.reserva(830006, "08", _pms(_dia(2)), _pms(_dia(5)), nombre_principal="Mudanza/Ada"),
        comun.reserva(830007, "10", _pms(_dia(-10)), _pms(_dia(20)), estado="EN CASA"),
    ]
    comun.cargar(lote, vistas=lote)
    conn = comun.conexion()
    conn.execute("DELETE FROM estadia_tramo WHERE conf_no_anterior = '830005'")
    conn.execute("""INSERT INTO estadia_tramo (conf_no_anterior, conf_no_siguiente, fecha,
                                               estado, motivo)
                    VALUES ('830005', '830006', ?, 'CONFIRMADO', 'manual')""", (_pms(_dia(2)),))
    codigo = _tour(conn, "830001", _dia(1))
    _tour(conn, "830003", _dia(1), codigo)                     # la misma salida: cuenta una
    _tour(conn, "830003", _dia(1), codigo, grupo="B")          # otro grupo: otra salida
    _tour(conn, "830004", _dia(2))                             # reserva cancelada
    _cita(conn, "830001", "07", "10:00", fecha=_dia(1))
    _cita(conn, "830001", "07", "07:00", programa="WELLNESS", fecha=_dia(1))
    _cita(conn, "830003", "21", "15:00", estado="SOLICITADA", fecha=_dia(1))
    _cita(conn, "830003", "21", "16:00", estado="CANCELADA", fecha=_dia(1))
    _amenidad(conn, "830001", "Cena privada", _dia(2).isoformat())
    _amenidad(conn, "830004", "Cena privada", _dia(2).isoformat())
    conn.close()


def el_calendario_dice_lo_mismo_que_el_dashboard_de_cada_dia(c):
    """La prueba central: abrir un día desde el calendario no puede cambiar los números."""
    import main
    _escenario_de_varios_dias()
    desde, hasta = _dia(-1), _dia(6)
    cal = main.calendario_de_jornadas(desde.isoformat(), hasta.isoformat(), user=USUARIO)["dias"]
    c.igual(len(cal), 8, "trae un día por cada fecha del rango, los dos extremos incluidos")
    for n in range(-1, 7):
        f = _dia(n).isoformat()
        d = main.dashboard(f, user=USUARIO)
        v = cal[f]
        c.igual((v["entran"], v["salen"], v["en_casa"]),
                (len(d["entran_hoy"]), len(d["salen_hoy"]), len(d["en_casa"])),
                f"{f}: entran, salen y en casa como las tarjetas del día")
        c.igual(v["pax_en_casa"], sum((r.get("adl") or 0) + (r.get("chl") or 0)
                                      for r in d["en_casa"]), f"{f}: los pax en casa")
        c.igual(v["tours"], len({(t["tour_codigo"], t["grupo_operativo"], t["es_privado"] or 0)
                                 for t in d["tours"]}), f"{f}: las salidas de tour")
        c.igual((v["spa"], v["wellness"]),
                (sum(1 for x in d["spa"] if (x["programa"] or "SPA") != "WELLNESS"),
                 sum(1 for x in d["spa"] if x["programa"] == "WELLNESS")),
                f"{f}: el spa y el wellness")
        c.igual(v["cenas"], sum(1 for x in d["jornada"]["cenas"] if x["es_cena"]),
                f"{f}: las cenas privadas")
        c.igual(v["botes"], sum(1 for x in d["jornada"]["traslados"]
                                if x["tipo"] in ("entrada", "salida")), f"{f}: los botes")


def el_calendario_cuenta_lo_que_hay_que_contar(c):
    """Los mismos datos, comprobados por su significado y no solo por coincidir."""
    import jornada
    _escenario_de_varios_dias()
    conn = comun.conexion()
    cal = jornada.calendario(conn, _dia(0).isoformat(), _dia(3).isoformat())
    conn.close()
    hoy, manana, pasado = cal[_dia(0).isoformat()], cal[_dia(1).isoformat()], cal[_dia(2).isoformat()]
    c.igual(manana["tours"], 2, "dos reservas en la misma salida son una; otro grupo es otra")
    c.igual((manana["spa"], manana["wellness"]), (2, 1),
            "la solicitada cuenta como spa, la cancelada no, y el wellness va aparte")
    c.igual(pasado["cenas"], 1, "la cena de una reserva cancelada no cuenta")
    c.igual(pasado["tours"], 0, "ni el tour de una reserva cancelada")
    c.igual((pasado["entran"], pasado["salen"]), (0, 1),
            "la mudanza no es ni una entrada ni una salida; el 21 sí se va")
    c.igual(pasado["en_casa"], 4, "y quien se va ese día ya no está en casa esa noche")
    c.igual(hoy["entran"], 1, "hoy entra la 07")


def el_calendario_acepta_un_mes_y_rechaza_lo_demas(c):
    import main
    from fastapi import HTTPException
    comun.base_limpia().close()
    r = main.calendario_de_jornadas("2027-02-01", "2027-03-31", user=USUARIO)
    c.igual(len(r["dias"]), 59, "dos meses seguidos se pueden pedir")
    for desde, hasta, que in (("2027-01-01", "2027-06-30", "medio año"),
                              ("2027-02-10", "2027-02-01", "al revés"),
                              ("2027-02-30", "2027-03-05", "una fecha que no existe"),
                              ("hoy", "2027-03-05", "algo que no es fecha")):
        try:
            main.calendario_de_jornadas(desde, hasta, user=USUARIO)
            c.cierto(False, f"{que} tenía que rechazarse")
        except HTTPException as e:
            c.igual(e.status_code, 400, f"{que} se rechaza con un 400 y no revienta")


# ---------------------------------------------------------------------------
# La pantalla
# ---------------------------------------------------------------------------

def el_dashboard_ya_no_trae_sinac_ni_manana(c):
    import main
    comun.base_limpia().close()
    d = main.dashboard(HOY.isoformat(), user=USUARIO)
    c.cierto("sinac_vencidas" not in d and "sinac_urgentes" not in d,
             "el servidor ya no manda las entradas SINAC en el dashboard")
    c.cierto(set(d["jornada"]) == {"comidas", "traslados", "cenas"},
             "y sí manda la jornada completa")
    cuerpo = _funcion(_html(), "async function loadDashboard(")
    c.cierto("pendientes-manana" not in cuerpo, "la pantalla ya no pide la preparación de mañana")
    c.cierto("Preparación de mañana" not in cuerpo, "ni la dibuja")
    codigo = "\n".join(l for l in cuerpo.splitlines() if not l.strip().startswith("//"))
    c.cierto("sinac" not in codigo.lower(), "ni dibuja nada del SINAC (el comentario que "
                                            "explica por qué se quitó no cuenta)")
    c.cierto('seccionPlegableDash("tours"' in cuerpo and 'seccionPlegableDash("spa"' in cuerpo,
             "los tours y el spa van en secciones plegables")
    c.cierto("alternarCalendarioJornadas()" in cuerpo and 'id="dash-calendario"' in cuerpo,
             "el calendario tiene su botón y su lugar")
    html = _html()
    c.cierto("loadSinac" in html or "Entradas SINAC" in html,
             "la pantalla de Entradas SINAC sigue existiendo, solo sale del dashboard")


def las_secciones_nacen_plegadas_y_recuerdan_su_estado(c):
    cuerpo = _funcion(_html(), "function seccionPlegableDash(")
    c.cierto("_dashPlegables" in cuerpo, "el estado vive en memoria mientras se navega")
    c.cierto(re.search(r"_dashPlegables\s*(\|\|)?.*\[id\]", cuerpo) is not None,
             "y se mira por sección")
    plegar = _funcion(_html(), "function plegarDash(")
    c.cierto("!" in plegar, "el botón alterna abierto y cerrado")


def la_jornada_dibuja_cada_carril(c):
    html = _html()
    linea = _funcion(html, "function lineaDelDia(")
    for carril in ("Botes", "Tours", "Spa", "Wellness", "Cenas y especiales"):
        c.cierto(f'"{carril}"' in linea, f"la jornada tiene el carril «{carril}»")
    c.cierto("extra.comidas" in linea, "las comidas se leen de lo que manda el servidor")
    c.cierto("ANCHO_OTRA" in linea and "t.minimo" in linea,
             "las cajas cortas tienen un ancho en que se lee su nombre, y se reparten por él")
    eventos = _funcion(html, "function eventosDeLaJornada(")
    for que in ("traslados", "spa", "cenas", "WELLNESS", "SOLICITADA", "hora_supuesta"):
        c.cierto(que in eventos, f"los eventos de la jornada miran «{que}»")
    cal = _funcion(html, "async function pintarCalendarioJornadas(")
    c.cierto("/api/jornadas/calendario" in cal, "el calendario pide su ruta")
    c.cierto("loadDashboard(" in cal, "y tocar un día abre su jornada")


if __name__ == "__main__":
    sys.exit(comun.correr("dashboard y jornada", [
        los_botes_de_la_jornada_son_los_de_transporte,
        las_comidas_salen_del_horario_del_huesped,
        las_cenas_y_lo_especial_van_a_su_hora,
        el_calendario_dice_lo_mismo_que_el_dashboard_de_cada_dia,
        el_calendario_cuenta_lo_que_hay_que_contar,
        el_calendario_acepta_un_mes_y_rechaza_lo_demas,
        el_dashboard_ya_no_trae_sinac_ni_manana,
        las_secciones_nacen_plegadas_y_recuerdan_su_estado,
        la_jornada_dibuja_cada_carril,
    ]))
