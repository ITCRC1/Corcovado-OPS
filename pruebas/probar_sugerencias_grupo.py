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


def _confirmar_pareja_vieja(main, a, b):
    """Una pareja guardada y contestada «sí» como se hacía antes del cambio."""
    conn = conexion()
    try:
        conn.execute(
            "INSERT INTO sugerencia_grupo (clave, conf_nos, motivo, detalle, confianza) "
            "VALUES (?,?,?,?,?)",
            (f"{a}+{b}", json.dumps([a, b]), "apellido", "x", "MEDIA"))
        conn.commit()
        sid = conn.execute("SELECT id FROM sugerencia_grupo WHERE clave = ?",
                           (f"{a}+{b}",)).fetchone()[0]
    finally:
        conn.close()
    return main.confirmar_sugerencia(sid, user=USUARIO)["grupo_id"]


def con_dos_parejas_ya_ligadas_el_si_por_las_cuatro_funciona(c):
    """EL ESTADO REAL DE PRODUCCIÓN, que la prueba de arriba no tenía. Lo volvió a
    reportar el lodge con una captura: «aún siguen sin poder ligarse».

    Antes del arreglo de las parejas, recepción contestó «sí» a parejas sueltas: la 09
    con la 11 quedaron en un grupo, la 20 con la 21 en otro. Al proponerse las cuatro
    juntas, «sí» tiene que juntar DOS grupos en uno — y al borrar el que sobra, la
    sugerencia ya contestada seguía apuntándole: «FOREIGN KEY constraint failed», un 500,
    y la pantalla sin decir nada. Se reconstruye ese estado y se contesta por el
    endpoint, como la pantalla."""
    import main
    _sembrar()
    g1 = _confirmar_pareja_vieja(main, "810001", "810002")
    g2 = _confirmar_pareja_vieja(main, "810003", "810004")
    c.cierto(g1 and g2 and g1 != g2, "quedan dos grupos, uno por pareja (como en producción)")

    p = _pendientes()
    c.igual(len(p), 1, "y se pregunta por las cuatro")
    if not p:
        return
    c.igual(len(p[0]["miembros"]), 4, "con las cuatro habitaciones")
    r = main.confirmar_sugerencia(p[0]["id"], user=USUARIO)
    c.igual(r["status"], "ok", "el «sí» ya no revienta")

    conn = conexion()
    try:
        grupos_ = {g for (g,) in conn.execute(
            "SELECT grupo_id FROM reserva WHERE conf_no LIKE '81000%'")}
        c.igual(grupos_, {r["grupo_id"]}, "las cuatro quedan en UN grupo")
        c.igual(conn.execute("SELECT COUNT(*) FROM grupo").fetchone()[0], 1,
                "el grupo que sobraba se borró")
        apuntan = {g for (g,) in conn.execute(
            "SELECT DISTINCT grupo_id FROM sugerencia_grupo WHERE grupo_id IS NOT NULL")}
        c.igual(apuntan, {r["grupo_id"]},
                "las sugerencias ya contestadas apuntan al grupo que quedó")
        c.igual(conn.execute("PRAGMA foreign_key_check").fetchall(), [],
                "y no queda ninguna referencia rota")
    finally:
        conn.close()
    c.igual(_pendientes(), [], "y no queda nada por preguntar")


def deshacer_un_grupo_contestado_no_revienta(c):
    """La otra puerta con el mismo defecto: «No vincular» / desvincular un grupo que vino
    de una sugerencia contestada. Borraba el grupo con la sugerencia apuntándole."""
    import main
    _sembrar()
    p = _pendientes()
    gid = main.confirmar_sugerencia(p[0]["id"], user=USUARIO)["grupo_id"]
    r = main.confirmar_grupo(gid, confirmar=False, user=USUARIO)
    c.igual(r["status"], "ok", "desvincular se guarda")
    conn = conexion()
    try:
        c.igual({g for (g,) in conn.execute(
            "SELECT grupo_id FROM reserva WHERE conf_no LIKE '81000%'")}, {None},
            "las cuatro quedan sueltas")
        c.igual(conn.execute("SELECT estado, grupo_id FROM sugerencia_grupo WHERE id = ?",
                             (p[0]["id"],)).fetchone()[:], ("DESCARTADA", None),
                "la sugerencia queda descartada y sin apuntar a un grupo que ya no existe")
        c.igual(conn.execute("PRAGMA foreign_key_check").fetchall(), [], "sin referencias rotas")
    finally:
        conn.close()
    c.igual(_pendientes(), [], "y no se vuelve a preguntar: ya se dijo que no")


def la_limpieza_del_arranque_no_tumba_por_una_sugerencia(c):
    """Al arrancar se borran los grupos de una sola habitación sin confirmar. Si una
    sugerencia les apuntaba, el borrado fallaba igual. Se prueba sobre una base que ya
    tiene ese estado, puesto a mano, que es el camino de producción."""
    _sembrar()
    conn = conexion()
    try:
        gid = conn.execute("INSERT INTO grupo (conf_no_principal, origen_vinculo, confianza, "
                           "confirmado_por_recepcion) VALUES ('810001','nota_rsv','MEDIA',0)"
                           ).lastrowid
        conn.execute("UPDATE reserva SET grupo_id = ? WHERE conf_no = '810001'", (gid,))
        conn.execute("INSERT INTO sugerencia_grupo (clave, conf_nos, motivo, estado, grupo_id) "
                     "VALUES ('x+y', '[\"x\",\"y\"]', 'nota_rsv', 'CONFIRMADA', ?)", (gid,))
        conn.commit()
    finally:
        conn.close()
    import init_db
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)
    conn = conexion()
    try:
        c.igual(conn.execute("SELECT COUNT(*) FROM grupo WHERE id = ?", (gid,)).fetchone()[0], 0,
                "el grupo suelto se limpió")
        c.igual(conn.execute("PRAGMA foreign_key_check").fetchall(), [], "sin referencias rotas")
    finally:
        conn.close()


def la_pantalla_dice_cuando_el_servidor_falla(c):
    """El fallo se vio como «no hace nada» porque la pantalla leía el error con
    res.json() a secas: un 500 llega como texto, eso revienta y nadie se entera. Y dos
    botones ni miraban la respuesta: anunciaban «Grupo desvinculado» pasara lo que
    pasara."""
    with open(os.path.join(comun.RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    def fn(nombre):
        t = pantalla[pantalla.find(nombre):]
        return t[:t.find("\n}")]

    e = fn("async function errorDelServidor(")
    c.cierto(".catch(" in e and "res.status" in e,
             "el error se lee aunque no sea JSON, y dice el código")
    for nombre in ("async function responderSugerencia(", "async function confirmarGrupo(",
                   "async function confirmarGrupoDesdePanel(",
                   "async function responderCambioHabitacion("):
        cuerpo = fn(nombre)
        c.cierto("res.ok" in cuerpo and "errorDelServidor(res)" in cuerpo,
                 f"{nombre} avisa cuando el servidor falla")
        c.cierto("(await res.json()).detail" not in cuerpo,
                 f"{nombre} ya no lee el error de la forma que revienta")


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
    con_dos_parejas_ya_ligadas_el_si_por_las_cuatro_funciona,
    deshacer_un_grupo_contestado_no_revienta,
    la_limpieza_del_arranque_no_tumba_por_una_sugerencia,
    la_pantalla_dice_cuando_el_servidor_falla,
    dos_familias_distintas_del_mismo_apellido_no_se_mezclan,
]


if __name__ == "__main__":
    sys.exit(comun.correr("sugerencias de grupo", PRUEBAS))
