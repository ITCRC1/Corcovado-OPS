"""El reloj del lodge, que no es el del servidor.

EL FALLO QUE ESTO FIJA. El servidor corre en UTC y el lodge esta seis horas atras, asi
que entre las seis de la tarde y la medianoche el «hoy» del servidor YA ES MANANA. Esas
seis horas son justo cuando recepcion prepara el dia siguiente, y durante ellas todo lo
que el sistema decidia mirando el reloj del servidor miraba el dia equivocado: que
huesped enseña el QR de una habitacion, desde que dia se le piden las reservas a Opera,
que se cuenta como «de hoy» en housekeeping, restaurantes y proveeduria.
"""
import datetime
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun                                                    # noqa: E402

import reloj                                                    # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(RAIZ, "backend")

UTC = datetime.timezone.utc


# ---------------------------------------------------------------------------
# Un reloj que se puede parar
# ---------------------------------------------------------------------------

def _con_el_reloj_en(iso_utc, que_hace):
    """Corre 'que_hace()' como si en UTC fueran las 'iso_utc'.

    Se le cambia a 'reloj' el modulo datetime por uno de mentira en vez de tocar el
    sistema operativo: la prueba tiene que valer igual en la maquina de quien la corre,
    que puede estar en cualquier huso.
    """
    momento = datetime.datetime.fromisoformat(iso_utc).replace(tzinfo=UTC)

    class _Falso(datetime.datetime):
        @classmethod
        def now(cls, zona=None):
            return momento if zona is None else momento.astimezone(zona)

    original = reloj.datetime
    reloj.datetime = types.SimpleNamespace(
        datetime=_Falso, timedelta=datetime.timedelta, timezone=datetime.timezone)
    try:
        return que_hace()
    finally:
        reloj.datetime = original


# ---------------------------------------------------------------------------
# Las pruebas
# ---------------------------------------------------------------------------

def a_las_siete_de_la_noche_el_lodge_sigue_en_el_mismo_dia(c):
    """ESTE ES EL FALLO. A la una de la madrugada UTC en el lodge son las siete de la
    tarde del dia ANTERIOR. El reloj del servidor decia 10 de diciembre; el lodge
    estaba viviendo el 9."""
    c.igual(_con_el_reloj_en("2026-12-10T01:00:00", reloj.hoy_iso), "2026-12-09",
            "a las 7 de la tarde del 9 en el lodge, 'hoy' es el 9")
    c.igual(_con_el_reloj_en("2026-12-10T01:00:00", lambda: reloj.ahora().hour), 19,
            "y son las 19, no la 1")


def justo_antes_de_medianoche_todavia_no_cambia_el_dia(c):
    """Las 05:59 UTC son las 23:59 del dia anterior en el lodge. El ultimo minuto."""
    c.igual(_con_el_reloj_en("2026-12-10T05:59:00", reloj.hoy_iso), "2026-12-09",
            "a las 23:59 del 9 sigue siendo el 9")
    c.igual(_con_el_reloj_en("2026-12-10T06:00:00", reloj.hoy_iso), "2026-12-10",
            "y a las 00:00 del 10 ya es el 10")


def de_dia_el_servidor_y_el_lodge_coinciden(c):
    """Durante el dia no habia fallo que ver, y por eso vivio tanto tiempo."""
    c.igual(_con_el_reloj_en("2026-12-09T15:30:00", reloj.hoy_iso), "2026-12-09",
            "a media manana los dos relojes dicen lo mismo")
    c.igual(_con_el_reloj_en("2026-12-09T15:30:00", lambda: reloj.ahora().hour), 9,
            "pero la hora ya es la del lodge: las 9:30, no las 15:30")


def la_marca_se_guarda_sin_zona_pegada(c):
    """Todo el sistema compara estos textos tal cual. Una marca con '-06:00' al final
    ordenaria distinto que una sin el, y las dos acabarian en la misma columna."""
    m = _con_el_reloj_en("2026-12-10T01:00:00", reloj.marca)
    c.igual(m, "2026-12-09T19:00:00", "la marca es la hora del lodge, sin sufijo")
    c.cierto("+" not in m and not m.endswith("Z"), "y no lleva zona pegada")


def el_desfase_es_seis_horas_fijas(c):
    """Costa Rica no cambia la hora: no tiene horario de verano desde 1992. Por eso
    vale un desfase fijo y no hace falta la tabla de zonas horarias del sistema, que
    la imagen del contenedor no trae completa."""
    c.igual(reloj.ZONA.utcoffset(None), datetime.timedelta(hours=-6),
            "el lodge va seis horas detras de UTC")
    # En junio tambien: si esto fuera una zona con horario de verano, cambiaria.
    c.igual(_con_el_reloj_en("2026-06-15T01:00:00", reloj.hoy_iso), "2026-06-14",
            "y en junio igual que en diciembre")


def nadie_del_backend_le_pregunta_la_fecha_al_servidor(c):
    """LA DEFENSA QUE IMPORTA DENTRO DE SEIS MESES. Arreglar los 37 sitios de una vez
    no sirve de nada si el que viene escribe 'datetime.date.today()' otra vez: el fallo
    vuelve, y solo se ve despues de las seis de la tarde.

    'reloj.py' es el unico que puede preguntarle la hora al sistema."""
    culpables = []
    for nombre in sorted(os.listdir(BACKEND)):
        if not nombre.endswith(".py") or nombre == "reloj.py":
            continue
        with open(os.path.join(BACKEND, nombre), encoding="utf-8") as f:
            texto = f.read()
        if "date.today()" in texto:
            culpables.append(nombre)
    c.igual(culpables, [], "ningun modulo del backend usa date.today()")


def el_reloj_del_lodge_se_usa_donde_se_decide_el_dia(c):
    """Que el reemplazo llegara de verdad a los sitios que mas dolian."""
    for nombre, por_que in [
            ("qr_huesped.py", "que huesped enseña el QR de la habitacion"),
            ("opera_sync.py", "desde que dia se le piden las reservas a Opera"),
            ("housekeeping.py", "que camas se cuentan como de hoy"),
            ("restaurantes.py", "las cenas del dia"),
            ("proveeduria.py", "las ordenes del dia"),
            ("mantenimiento.py", "los reportes del dia")]:
        with open(os.path.join(BACKEND, nombre), encoding="utf-8") as f:
            texto = f.read()
        c.cierto("reloj.hoy()" in texto, f"{nombre} usa el reloj del lodge ({por_que})")


def las_marcas_ya_guardadas_no_se_mueven(c):
    """LO QUE A PROPOSITO NO SE TOCO. Las columnas que llena SQLite con datetime('now')
    siguen en UTC y siguen comparandose entre ellas en UTC. Cambiarlas partiria el
    historial en dos horas distintas dentro de la misma columna."""
    sql_en_utc = 0
    for nombre in sorted(os.listdir(BACKEND)):
        if not nombre.endswith((".py", ".sql")):
            continue
        with open(os.path.join(BACKEND, nombre), encoding="utf-8") as f:
            sql_en_utc += f.read().count("datetime('now')")
    c.cierto(sql_en_utc > 20,
             "las marcas que escribe SQLite siguen donde estaban, en UTC")


def hoy_y_ahora_son_el_mismo_momento(c):
    """Que 'hoy()' no se calcule por un camino distinto que 'ahora()': si lo hiciera,
    una llamada justo en el cambio de dia podria dar la fecha de uno y la hora de otro."""
    def ambos():
        return reloj.ahora().date(), reloj.hoy()
    a, b = _con_el_reloj_en("2026-12-10T05:59:59", ambos)
    c.igual(a, b, "la fecha de 'ahora' y la de 'hoy' son la misma")
    c.igual(b.isoformat(), "2026-12-09", "y es la del lodge")


PRUEBAS = [
    a_las_siete_de_la_noche_el_lodge_sigue_en_el_mismo_dia,
    justo_antes_de_medianoche_todavia_no_cambia_el_dia,
    de_dia_el_servidor_y_el_lodge_coinciden,
    la_marca_se_guarda_sin_zona_pegada,
    el_desfase_es_seis_horas_fijas,
    nadie_del_backend_le_pregunta_la_fecha_al_servidor,
    el_reloj_del_lodge_se_usa_donde_se_decide_el_dia,
    las_marcas_ya_guardadas_no_se_mueven,
    hoy_y_ahora_son_el_mismo_momento,
]

if __name__ == "__main__":
    sys.exit(comun.correr("el reloj del lodge", PRUEBAS))
