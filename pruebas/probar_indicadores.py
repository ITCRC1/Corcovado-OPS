"""Indicadores diarios por departamento: kilos lavados, housekeeping y diésel de planta.

POR QUE ESTA SUITE. Owner, 2026-12-12: «agregar bastantes indicadores» — kilos lavados
por día y por departamento (con Villas aparte), habitaciones sucias y bloqueadas para
los créditos diarios, y el tanque de diésel que baja con el consumo. Lo que tiene que
quedar fijo:

  · LOS KILOS SON POR DÍA Y POR DEPARTAMENTO, Villas aparte de Rooms. No se anotan días
    que no pasaron ni kilos negativos, y una casilla en blanco borra lo anotado.
  · EL CONSUMO DE DIÉSEL ES lectura anterior + lo comprado desde entonces − lectura de
    hoy. Lo comprado sale de las boletas: solo los renglones de diésel, en litros.
  · LOS CRÉDITOS salen de las reservas (salida 1, estadía 0,5, ajustables) y el estado
    de cada cuarto, de Opera. La primera foto del día no se pisa: es la carga de la
    mañana.

Sin red: Opera se reemplaza por una respuesta de mentira.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402


def _dmy(d):
    return d.strftime("%d-%m-%y")


def _mes_pasado():
    import reloj
    hoy = reloj.hoy()
    return (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)


def _reserva(conn, conf, room, llega, sale, estado="SALIO"):
    conn.execute("INSERT INTO reserva (conf_no, room_no, arr_date, dep_date, res_status, adl) "
                 "VALUES (?, ?, ?, ?, ?, 2)", (conf, room, _dmy(llega), _dmy(sale), estado))
    conn.commit()


def los_kilos_son_por_dia_y_por_departamento(c):
    conn = comun.base_limpia()
    import indicadores as ind
    anio, mes = _mes_pasado()
    d1 = datetime.date(anio, mes, 1)
    _reserva(conn, "R1", "05", d1, d1 + datetime.timedelta(days=2))
    _reserva(conn, "R2", "06", d1, d1 + datetime.timedelta(days=1))
    ind.guardar_kilos(conn, d1.isoformat(), {"rooms": "30", "villas": "10", "ayb": "5.5"}, "lav")
    ind.guardar_kilos(conn, (d1 + datetime.timedelta(days=1)).isoformat(), {"rooms": "12"}, "lav")
    r = ind.kilos_del_mes(conn, anio, mes)
    c.cierto("villas" in [a["clave"] for a in r["areas"]], "Villas va aparte de Rooms")
    c.igual(r["dias"][0]["total"], 45.5, "el total del día suma los departamentos")
    c.igual(r["dias"][1]["acum_total"], 57.5, "el acumulado sigue día a día")
    c.igual(r["acum"]["rooms"], 42.0, "el acumulado de cada departamento")
    c.igual(r["dias"][0]["kg_por_noche"], 20.0, "kg por noche = (Rooms + Villas) ÷ habitaciones ocupadas")
    c.igual(r["dias_anotados"], 2, "se cuentan los días anotados")
    ind.guardar_kilos(conn, d1.isoformat(), {"ayb": ""}, "lav")
    c.igual(ind.kilos_del_mes(conn, anio, mes)["dias"][0]["total"], 40.0, "en blanco borra lo anotado")
    for valores, que in (({"rooms": "-1"}, "negativo"), ({"club": "3"}, "departamento desconocido")):
        try:
            ind.guardar_kilos(conn, d1.isoformat(), valores, "lav")
            c.cierto(False, f"un kilo {que} se rechaza")
        except ValueError:
            c.cierto(True, f"un kilo {que} se rechaza")
    manana = (ind.reloj.hoy() + datetime.timedelta(days=1)).isoformat()
    try:
        ind.guardar_kilos(conn, manana, {"rooms": "3"}, "lav")
        c.cierto(False, "no se anotan kilos de mañana")
    except ValueError:
        c.cierto(True, "no se anotan kilos de mañana")
    conn.close()


def el_consumo_de_diesel_sale_de_lecturas_y_boletas(c):
    conn = comun.base_limpia()
    import indicadores as ind
    anio, mes = _mes_pasado()
    d = lambda n: datetime.date(anio, mes, n).isoformat()
    conn.execute("INSERT INTO comb_boleta (numero, fecha) VALUES (1, ?)", (d(2),))
    b = conn.execute("SELECT id FROM comb_boleta WHERE numero = 1").fetchone()[0]
    conn.executemany("INSERT INTO comb_linea (boleta_id, producto, cantidad) VALUES (?, ?, ?)",
                     [(b, "Diesel tanqueta 277 gls", 1), (b, "Gasolina regular pichinga 18 gls", 8),
                      (b, "Diesel a mano", 2)])
    conn.commit()
    ind.guardar_lectura(conn, d(1), "2000", "", "util")
    ind.guardar_lectura(conn, d(3), "2500", "", "util")
    r = ind.diesel_del_mes(conn, anio, mes)
    litros = 277 * ind.LITROS_POR_GALON
    c.igual(r["dias"][1]["comprado"], round(litros, 1), "lo comprado: solo el diésel, galones a litros")
    c.igual(r["dias"][2]["consumo"], round(2000 + litros - 2500, 1),
            "consumo = lectura anterior + comprado − lectura de hoy")
    c.igual(r["dias"][2]["dias"], 2, "y dice cuántos días cubre")
    c.cierto(any("Diesel a mano" in x for x in r["sin_medida"]), "un renglón sin medida se avisa, no se inventa")
    c.igual(r["saldo_estimado"], 2500.0, "lo que queda es la última lectura más lo comprado después")
    ind.guardar_lectura(conn, d(3), "", "", "util")
    c.igual(ind.diesel_del_mes(conn, anio, mes)["dias"][2]["lectura"], None, "en blanco borra la lectura")
    conn.close()


def los_creditos_salen_de_reservas_y_el_estado_de_opera(c):
    conn = comun.base_limpia()
    import indicadores as ind
    hoy = ind.reloj.hoy()
    ayer, manana = hoy - datetime.timedelta(days=1), hoy + datetime.timedelta(days=1)
    _reserva(conn, "S1", "01", ayer, hoy, "EN CASA")       # sale hoy: 1 crédito
    _reserva(conn, "E1", "02", ayer, manana, "EN CASA")    # se queda: 0,5
    estados = {"1": "Dirty", "2": "Inspected", "3": "OutOfOrder"}

    def opera(offset):
        return {"housekeepingRoomInfo": {"hasMore": False, "housekeepingRooms": {"room": [
            {"roomId": n, "roomSection": {"daySectionCode": "100" if n != "3" else "101"},
             "housekeeping": {"housekeepingRoomStatus": {
                 "housekeepingRoomStatus": e, "frontOfficeStatus": "Occupied" if n != "3" else "Vacant"}}}
            for n, e in estados.items()]}}}
    r = ind.housekeeping_del_mes(conn, hoy.year, hoy.month, pedir=opera)
    a = r["actual"]
    c.igual(a["sucias"], ["1"], "las sucias salen de Opera")
    c.igual([b["habitacion"] for b in a["bloqueadas"]], ["3"], "las bloqueadas también")
    c.igual(a["creditos"], 1.5, "créditos de hoy: una salida (1) y una estadía (0,5)")
    sec = {x["seccion"]: x for x in a["secciones"]}
    c.igual(sec["100"]["creditos"], 1.5, "los créditos se reparten por sección de camarera")
    estados["1"] = "Clean"
    ind.housekeeping_del_mes(conn, hoy.year, hoy.month, pedir=opera)
    fila = [f for f in ind.housekeeping_del_mes(conn, hoy.year, hoy.month, en_vivo=False)["dias"]
            if f["fecha"] == hoy.isoformat()][0]
    c.igual(fila["foto"]["estados"]["Dirty"], 1, "la primera foto del día no se pisa")
    ind.guardar_pesos(conn, 2, 1)
    r2 = ind.housekeeping_del_mes(conn, hoy.year, hoy.month, en_vivo=False)
    c.igual(r2["actual"]["creditos"], 3.0, "los pesos se ajustan")
    try:
        ind.guardar_pesos(conn, 9, 1)
        c.cierto(False, "un peso fuera de rango se rechaza")
    except ValueError:
        c.cierto(True, "un peso fuera de rango se rechaza")

    def caido(offset):
        raise RuntimeError("Opera no contesta")
    r3 = ind.housekeeping_del_mes(conn, hoy.year, hoy.month, pedir=caido)
    c.cierto(r3["error_opera"] and r3["actual"], "Opera caído: avisa y queda la última foto")
    conn.close()


def cada_indicador_vive_en_su_departamento(c):
    import indicadores as ind
    aqui = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(aqui, "..", "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    for dept, ruta in ((ind.DEPTO_ROOMS, "housekeeping"), (ind.DEPTO_LAVANDERIA, "kilos"),
                       (ind.DEPTO_UTILITIES, "diesel")):
        c.cierto(f'"{dept}": {{ titulo:' in html and f'ruta: "{ruta}"' in html,
                 f"la pestaña de {ruta} está en el departamento {dept}")
    with open(os.path.join(aqui, "..", "backend", "main.py"), encoding="utf-8") as f:
        main = f.read()
    for dept in ("DEPTO_LAVANDERIA", "DEPTO_ROOMS", "DEPTO_UTILITIES"):
        c.cierto(f"_ind_depto(conn, user, ind.{dept}" in main, f"la ruta exige tener {dept} asignado")


PRUEBAS = [
    los_kilos_son_por_dia_y_por_departamento,
    el_consumo_de_diesel_sale_de_lecturas_y_boletas,
    los_creditos_salen_de_reservas_y_el_estado_de_opera,
    cada_indicador_vive_en_su_departamento,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Indicadores diarios por departamento", PRUEBAS))
