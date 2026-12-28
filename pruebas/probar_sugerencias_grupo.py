"""Las sospechas de «posibles familias o grupos» que recepción confirma o descarta.

EL FALLO QUE ESTA SUITE FIJA lo reportó el lodge: «aparecen unas reservas con el nombre
de Blake que preguntan si son grupo; se le da que sí pero no realiza ninguna acción».

Eran cuatro habitaciones a nombre de BLAKE que llegaban el mismo día por la misma
agencia. La regla del apellido las proponía DE A PAREJAS: seis sugerencias casi
iguales. Contestar «sí» a una ligaba esa pareja, y las otras cinco seguían ahí con los
mismos nombres —así que, mirando la pantalla, no había pasado nada—.

Los nombres de esta suite son inventados.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
from comun import cargar, conexion, reserva      # noqa: E402

import sugerencias                               # noqa: E402

HOY = datetime.date.today()
USUARIO = {"usuario": "pruebas", "rol": "ADMIN"}


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


LLEGA = HOY + datetime.timedelta(days=12)
SALE = LLEGA + datetime.timedelta(days=2)


def _cuatro_del_mismo_apellido():
    """Cuatro habitaciones a nombre de la misma familia, mismo día, misma agencia."""
    return [dict(reserva(conf, hab, ddmmyy(LLEGA), ddmmyy(SALE)),
                 nombre_principal="TORREALBA", company_travel_agent="AGENCIA DE PRUEBA")
            for conf, hab in (("810001", "09"), ("810002", "11"),
                              ("810003", "20"), ("810004", "21"))]


def _sembrar():
    comun.base_limpia().close()
    lote = _cuatro_del_mismo_apellido()
    cargar(lote, vistas=lote)


def _pendientes():
    conn = conexion()
    try:
        sugerencias.detectar(conn)
        conn.commit()
        return sugerencias.pendientes(conn)
    finally:
        conn.close()


def cuatro_del_mismo_apellido_son_UNA_pregunta(c):
    """Antes: seis parejas. Ahora: una sugerencia con las cuatro habitaciones."""
    _sembrar()
    p = _pendientes()
    c.igual(len(p), 1, "las cuatro habitaciones se preguntan UNA vez")
    if p:
        c.igual(sorted(m["room_no"] for m in p[0]["miembros"]), ["09", "11", "20", "21"],
                "con las cuatro juntas")
        c.igual(p[0]["pax"], 8, "y el pax del conjunto")


def contestar_si_liga_a_las_cuatro_y_ya_no_pregunta(c):
    """Hasta el final: el «sí» por el endpoint, como la pantalla, y después las cuatro
    están en el MISMO grupo y la pregunta no vuelve."""
    import main
    _sembrar()
    p = _pendientes()
    c.igual(len(p), 1, "hay una sugerencia")
    if not p:
        return
    r = main.confirmar_sugerencia(p[0]["id"], user=USUARIO)
    c.igual(r["status"], "ok", "el «sí» se guarda")
    conn = conexion()
    try:
        grupos_ = {g for (g,) in conn.execute(
            "SELECT grupo_id FROM reserva WHERE conf_no LIKE '81000%'")}
        c.igual(len(grupos_), 1, "las cuatro quedan en un solo grupo")
        c.cierto(None not in grupos_, "y de verdad ligadas")
        confirmado = conn.execute("SELECT confirmado_por_recepcion FROM grupo WHERE id = ?",
                                  (next(iter(grupos_)),)).fetchone()[0]
        c.igual(confirmado, 1, "confirmado por recepción")
    finally:
        conn.close()
    c.igual(_pendientes(), [], "y ya no se pregunta nada de esas habitaciones")

    # Y SOBREVIVE A LA SIGUIENTE CARGA DE OPERA, que reescribe las reservas.
    lote = _cuatro_del_mismo_apellido()
    cargar(lote, vistas=lote)
    conn = conexion()
    try:
        grupos_ = {g for (g,) in conn.execute(
            "SELECT grupo_id FROM reserva WHERE conf_no LIKE '81000%'")}
        c.igual(len(grupos_), 1, "después de recargar de Opera siguen en un grupo")
        c.cierto(None not in grupos_, "sin perder el vínculo")
    finally:
        conn.close()
    c.igual(_pendientes(), [], "y la pregunta no vuelve después de recargar")


def las_parejas_viejas_no_se_quedan_preguntando(c):
    """LA BASE DE PRODUCCIÓN YA TIENE LAS SEIS PAREJAS guardadas como pendientes, de
    antes de este cambio. Se ponen a mano —una base nueva nunca las tendría— y se
    comprueba que la pantalla enseña una sola pregunta y que contestarla las cierra."""
    import main
    _sembrar()
    conn = conexion()
    try:
        confs = ["810001", "810002", "810003", "810004"]
        for i, a in enumerate(confs):
            for b in confs[i + 1:]:
                conn.execute(
                    "INSERT INTO sugerencia_grupo (clave, conf_nos, motivo, detalle, confianza) "
                    "VALUES (?,?,?,?,?)",
                    (f"{a}+{b}", json.dumps([a, b]), "apellido",
                     "Mismo apellido Torrealba, llegan el mismo día", "MEDIA"))
        conn.commit()
    finally:
        conn.close()
    p = _pendientes()
    c.igual(len(p), 1, "con las seis parejas viejas guardadas, se ve UNA pregunta")
    if not p:
        return
    c.igual(len(p[0]["miembros"]), 4, "la de las cuatro")
    main.confirmar_sugerencia(p[0]["id"], user=USUARIO)
    conn = conexion()
    try:
        quedan = conn.execute("SELECT COUNT(*) FROM sugerencia_grupo "
                              "WHERE estado = 'PENDIENTE'").fetchone()[0]
    finally:
        conn.close()
    c.igual(quedan, 0, "al confirmarla, las seis parejas quedan cerradas")


def una_pareja_vieja_contestada_sola_tambien_cierra_las_cubiertas(c):
    """Si alguien llega a contestar una pareja vieja (por ejemplo, desde otra pestaña
    abierta antes del cambio), las sugerencias que ya quedaron cubiertas por el grupo se
    cierran solas, y las que todavía no, siguen."""
    import main
    _sembrar()
    conn = conexion()
    try:
        for a, b in (("810001", "810002"), ("810001", "810003")):
            conn.execute(
                "INSERT INTO sugerencia_grupo (clave, conf_nos, motivo, detalle, confianza) "
                "VALUES (?,?,?,?,?)",
                (f"{a}+{b}", json.dumps([a, b]), "apellido", "x", "MEDIA"))
        conn.commit()
        primera = conn.execute("SELECT id FROM sugerencia_grupo WHERE clave = '810001+810002'"
                               ).fetchone()[0]
    finally:
        conn.close()
    main.confirmar_sugerencia(primera, user=USUARIO)
    conn = conexion()
    try:
        estado = dict(conn.execute("SELECT clave, estado FROM sugerencia_grupo").fetchall())
    finally:
        conn.close()
    c.igual(estado.get("810001+810002"), "CONFIRMADA", "la contestada queda confirmada")
    c.igual(estado.get("810001+810003"), "PENDIENTE",
            "la que suma otra habitación sigue pendiente: todavía hay algo que decidir")


def decir_que_no_descarta_tambien_las_parejas_escondidas(c):
    """La forma de esquivarlo: decir «no» a la grande y que reaparezcan las parejas que
    estaban detrás. No debe pasar, ni tampoco volver a proponerse después."""
    import main
    _sembrar()
    conn = conexion()
    try:
        conn.execute(
            "INSERT INTO sugerencia_grupo (clave, conf_nos, motivo, detalle, confianza) "
            "VALUES ('810001+810002', ?, 'apellido', 'x', 'MEDIA')",
            (json.dumps(["810001", "810002"]),))
        conn.commit()
    finally:
        conn.close()
    p = _pendientes()
    c.igual(len(p), 1, "se ve solo la de las cuatro")
    if not p:
        return
    main.descartar_sugerencia(p[0]["id"], user=USUARIO)
    c.igual(_pendientes(), [], "al decir que no, no reaparece ninguna pareja")
    lote = _cuatro_del_mismo_apellido()
    cargar(lote, vistas=lote)
    c.igual(_pendientes(), [], "ni después de recargar de Opera")


def dos_familias_distintas_del_mismo_apellido_no_se_mezclan(c):
    """Para lo que existe la regla: el mismo apellido en fechas que no se tocan no es
    un grupo, aunque se junten conjuntos."""
    comun.base_limpia().close()
    otra_llegada = LLEGA + datetime.timedelta(days=10)
    lote = _cuatro_del_mismo_apellido()[:2] + [
        dict(reserva("810009", "05", ddmmyy(otra_llegada),
                     ddmmyy(otra_llegada + datetime.timedelta(days=2))),
             nombre_principal="TORREALBA", company_travel_agent="AGENCIA DE PRUEBA")]
    cargar(lote, vistas=lote)
    p = _pendientes()
    c.igual(len(p), 1, "una sola sugerencia")
    if p:
        c.igual(sorted(m["conf_no"] for m in p[0]["miembros"]), ["810001", "810002"],
                "solo con las dos que coinciden en fechas")


PRUEBAS = [
    cuatro_del_mismo_apellido_son_UNA_pregunta,
    contestar_si_liga_a_las_cuatro_y_ya_no_pregunta,
    las_parejas_viejas_no_se_quedan_preguntando,
    una_pareja_vieja_contestada_sola_tambien_cierra_las_cubiertas,
    decir_que_no_descarta_tambien_las_parejas_escondidas,
    dos_familias_distintas_del_mismo_apellido_no_se_mezclan,
]


if __name__ == "__main__":
    sys.exit(comun.correr("sugerencias de grupo", PRUEBAS))
