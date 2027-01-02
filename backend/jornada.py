"""
La jornada del lodge: TODO lo que pasa en el hotel un día, con su hora.

Lo pidió el lodge (2027-01-02): «en el apartado de jornada vamos a agregar los tiempos
de desayuno, almuerzo, cena, los tratamientos de spa según las horas reservadas,
tratamientos wellness según la hora definida, cenas privadas o actividades especiales
programadas según la hora, ingresos de Drake, salidas Drake, ingresos de Sierpe; la idea
es hacer algo más visual con toda la operación que está sucediendo en el hotel». Y un
calendario para ver las jornadas que vienen.

ESTE MÓDULO NO INVENTA NINGÚN DATO: junta lo que ya calculan los que saben de cada cosa.
Los botes salen de traslados.corridas —la misma lista que Transporte, con la misma hora
acordada y los mismos vuelos que se juntan—; las cenas privadas, del mismo filtro que
Restaurantes; el spa y el wellness, de sus citas. Si cada pantalla armara su propia
consulta, la jornada diría que el bote de Drake sale a las 9 y Transporte a las 9:30, que
es justo lo que ya pasó en este sistema con otras dos pantallas.
"""
import datetime

import catalogo_itinerario as cat
import horas as _horas

# Los nombres de las comidas en HORARIOS_LODGE (el texto de la segunda página del
# itinerario del huésped) y cómo se dicen en la pantalla. Se leen de ahí para que la
# jornada y el documento del huésped no puedan decir horarios distintos.
_COMIDAS = (("Breakfast", "Desayuno"), ("Lunch", "Almuerzo"), ("Dinner", "Cena"))

# La hora que se le supone a una cena privada que todavía no la tiene. La misma que usa
# el bloqueo de Casa Shebo (lugar_compartido.HORA_CENA_POR_DEFECTO).
HORA_CENA_POR_DEFECTO = "19:00"
DURACION_CENA = 120


def comidas():
    """[{nombre, ini, fin}] en minutos, leídos del horario del lodge."""
    por_nombre = dict(cat.HORARIOS_LODGE)
    salida = []
    for clave, nombre in _COMIDAS:
        texto = por_nombre.get(clave) or ""
        partes = [p for p in texto.replace("–", "-").split("-") if p.strip()]
        if len(partes) != 2:
            continue
        ini, fin = _horas.a_minutos(partes[0]), _horas.a_minutos(partes[1])
        if ini is None or fin is None:
            continue
        salida.append({"nombre": nombre, "ini": ini, "fin": fin,
                       "horario": f"{_horas.hhmm(ini)}–{_horas.hhmm(fin)}"})
    return salida


def traslados_del_dia(conn, fecha):
    """Los botes de entrada y salida del día —y los BT—, como los ve Transporte."""
    import traslados
    salida = []
    for c in traslados.corridas(conn, fecha, fecha):
        hora = _horas.normalizar(c.get("hora"))
        salida.append({
            "tipo": c["tipo"],                 # entrada | salida | extra
            "punto": c["punto"],               # Drake | Sierpe | (la hab. en un BT)
            "hora": hora,
            "pax": c.get("pax") or 0,
            "habitaciones": [h.get("room_no") for h in c.get("huespedes") or []],
            "huespedes": [h.get("nombre") for h in c.get("huespedes") or []],
            "bote_nombre": c.get("bote_nombre"),
            "capitan_nombre": c.get("capitan_nombre"),
            "falta": c.get("falta") or [],
        })
    return salida


def cenas_del_dia(conn, fecha):
    """Las cenas privadas del día y lo especial que ya tiene hora puesta.

    Una cena sin hora se dibuja a las 19:00 y se dice que es supuesta: es la misma hora
    que toma el bloqueo de Casa Shebo, así que la jornada enseña lo que el sistema ya
    está reservando.
    """
    import restaurantes as _rest
    salida = []
    for f in conn.execute(
            f"""SELECT a.id, a.amenidad, a.detalle, a.hora, a.lugar, a.conf_no,
                       r.room_no, r.nombre_principal,
                       CASE WHEN {_rest._filtro_privada('a')} THEN 1 ELSE 0 END AS es_cena
                FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no
                WHERE a.fecha = ? AND a.oculta = 0 AND r.res_status != 'CANCELADA'
                  AND ({_rest._filtro_privada('a')}
                       OR (a.hora IS NOT NULL AND a.hora <> ''))
                ORDER BY a.hora""", (fecha,)):
        d = dict(f)
        hora = _horas.normalizar(d.get("hora"))
        supuesta = False
        if not hora and d["es_cena"]:
            hora, supuesta = HORA_CENA_POR_DEFECTO, True
        salida.append({
            "id": d["id"], "que": "Cena privada" if d["es_cena"] else (d["amenidad"] or "Actividad"),
            "es_cena": bool(d["es_cena"]), "hora": hora, "hora_supuesta": supuesta,
            "minutos": DURACION_CENA if d["es_cena"] else 60,
            "lugar": d.get("lugar"), "room_no": d.get("room_no"),
            "huesped": d.get("nombre_principal"),
        })
    return salida


def del_dia(conn, fecha):
    """Lo que la línea del día dibuja además de los tours. El spa y el wellness ya vienen
    en el dashboard ('spa', con su programa), así que no se repiten aquí."""
    return {
        "comidas": comidas(),
        "traslados": traslados_del_dia(conn, fecha),
        "cenas": cenas_del_dia(conn, fecha),
    }


# ---------------------------------------------------------------------------
# El calendario: cómo viene cada día, de un vistazo
# ---------------------------------------------------------------------------

def _iso(ddmmyy):
    try:
        d, m, y = str(ddmmyy).split("-")
        return f"20{y}-{m}-{d}"
    except (ValueError, AttributeError):
        return None


def calendario(conn, desde, hasta):
    """{fecha ISO: {entran, salen, en_casa, pax_en_casa, tours, spa, wellness, cenas,
    botes}} para cada día entre `desde` y `hasta` (ISO, los dos incluidos).

    LAS MISMAS REGLAS QUE EL DASHBOARD DE UN DÍA, para que el número del calendario y el
    de la tarjeta al abrir ese día sean el mismo: las canceladas no cuentan, una mudanza
    no es ni una entrada ni una salida (estadias.llegada_real / salida_real), y quien sale
    ese día ya no está en casa esa noche.
    """
    import estadias as _est
    d0 = datetime.date.fromisoformat(desde)
    d1 = datetime.date.fromisoformat(hasta)
    if d1 < d0 or (d1 - d0).days > 62:
        raise ValueError("El calendario se pide de a un mes, como mucho dos")
    dias = {}
    d = d0
    while d <= d1:
        dias[d.isoformat()] = {"entran": 0, "salen": 0, "en_casa": 0, "pax_en_casa": 0,
                               "tours": 0, "spa": 0, "wellness": 0, "cenas": 0, "botes": 0}
        d += datetime.timedelta(days=1)

    for f in conn.execute(
            f"SELECT arr_date FROM reserva WHERE res_status != 'CANCELADA' "
            f"AND {_est.llegada_real()}"):
        k = _iso(f[0])
        if k in dias:
            dias[k]["entran"] += 1
    for f in conn.execute(
            f"SELECT dep_date FROM reserva WHERE res_status != 'CANCELADA' "
            f"AND {_est.salida_real()}"):
        k = _iso(f[0])
        if k in dias:
            dias[k]["salen"] += 1
    for f in conn.execute("SELECT arr_date, dep_date, adl, chl FROM reserva "
                          "WHERE res_status != 'CANCELADA'"):
        llega, sale = _iso(f[0]), _iso(f[1])
        if not llega:
            continue
        for k, v in dias.items():
            if llega <= k and (not sale or sale > k):
                v["en_casa"] += 1
                v["pax_en_casa"] += (f[2] or 0) + (f[3] or 0)

    # Salidas de tour (no reservas): el mismo tour, grupo y modalidad es UNA salida.
    for f in conn.execute(
            """SELECT ta.fecha, COUNT(DISTINCT ta.tour_codigo || '|' || ta.grupo_operativo
                                      || '|' || COALESCE(ta.es_privado, 0))
               FROM tour_asignado ta JOIN reserva r ON r.conf_no = ta.conf_no
               WHERE ta.fecha BETWEEN ? AND ? AND r.res_status != 'CANCELADA'
               GROUP BY ta.fecha""", (desde, hasta)):
        if f[0] in dias:
            dias[f[0]]["tours"] = f[1]
    for f in conn.execute(
            """SELECT fecha, COALESCE(programa, 'SPA'), COUNT(*) FROM spa_cita
               WHERE fecha BETWEEN ? AND ? AND estado != 'CANCELADA'
               GROUP BY fecha, COALESCE(programa, 'SPA')""", (desde, hasta)):
        if f[0] in dias:
            dias[f[0]]["wellness" if f[1] == "WELLNESS" else "spa"] += f[2]
    import restaurantes as _rest
    for f in conn.execute(
            f"""SELECT a.fecha, COUNT(*) FROM amenidad_tarea a
                JOIN reserva r ON r.conf_no = a.conf_no
                WHERE a.fecha BETWEEN ? AND ? AND a.oculta = 0
                  AND r.res_status != 'CANCELADA' AND {_rest._filtro_privada('a')}
                GROUP BY a.fecha""", (desde, hasta)):
        if f[0] in dias:
            dias[f[0]]["cenas"] = f[1]
    import traslados
    for c in traslados.corridas(conn, desde, hasta):
        if c["fecha"] in dias and c["tipo"] in ("entrada", "salida"):
            dias[c["fecha"]]["botes"] += 1
    return dias
