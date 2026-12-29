"""Controles diarios financieros: el Budget por departamento y el food/beverage cost.

POR QUE ESTA SUITE. La pantalla muestra plata del negocio y la trae de otros dos
sistemas. Lo que tiene que quedar fijo:

  · CADA GERENTE VE SU DEPARTAMENTO. El permiso abre el boton; el departamento lo decide
    la asignacion. Si un gerente sin asignar ve el Budget de todos, la pantalla deja de
    poder darse a nadie.
  · EL % ACUMULADO SE DIVIDE SOLO POR LOS DIAS CON COSTO ANOTADO. Si se divide por el
    ingreso del mes entero, tres dias sin anotar dan un food cost mas bajo del real, y
    el numero que se mira para decidir miente a favor.
  · EL INGRESO NO SE INVENTA: sale del Daily Report y se guarda en centimos. Un dia
    viejo ya cargado no se vuelve a pedir (el Daily-Ops es lento por dia).

Sin red: la llamada al Daily-Ops se reemplaza por una de mentira.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402

LLAMADAS = []


def _daily_ops_de_mentira(url, headers=None, timeout=120):
    LLAMADAS.append(url)
    dia = int(url.rsplit("-", 1)[1])
    return {"today_loaded": True,
            "fb_detail": {"today": {"food": 1000.0 + dia, "beverage": 200.0, "misc": 0}},
            "room_categories_comps": {"stay_rooms": 1 if dia == 2 else 0, "stay_persons": 2 if dia == 2 else 0}}


def _preparar():
    import controles_fin as cf
    cf._pedir = _daily_ops_de_mentira
    cf.DAILYOPS_URL = "http://daily-ops.prueba"
    LLAMADAS.clear()
    return cf


def _cierra(prueba):
    """Windows no deja borrar la base si quedo una conexion abierta: la siguiente prueba
    falla por eso y no por lo que mide."""
    def envuelta(c):
        import init_db
        abiertas = []
        original = init_db.get_connection

        def registra():
            conn = original()
            abiertas.append(conn)
            return conn
        init_db.get_connection = registra
        try:
            prueba(c)
        finally:
            init_db.get_connection = original
            for conn in abiertas:
                conn.close()
    envuelta.__name__ = prueba.__name__
    return envuelta


def _usuario(conn, username, rejilla):
    import json
    conn.execute("INSERT INTO usuario (username, password_hash, salt, nombre_completo, rol, permisos_json) "
                 "VALUES (?, 'x', 'x', ?, 'staff', ?)", (username, username, json.dumps(rejilla)))
    conn.commit()
    return dict(conn.execute("SELECT * FROM usuario WHERE username = ?", (username,)).fetchone())


def cada_gerente_ve_solo_su_departamento(c):
    conn = comun.base_limpia()
    cf = _preparar()
    admin = _usuario(conn, "jefa", {"usuarios": "escribir", "controles_fin": "escribir"})
    cocina = _usuario(conn, "chef", {"controles_fin": "escribir"})
    nadie = _usuario(conn, "nuevo", {"controles_fin": "ver"})
    cf.guardar_areas(conn, cocina["id"], ["0120"])
    c.igual(cf.areas_de(conn, admin), None, "quien administra ve todos")
    c.igual(cf.areas_de(conn, cocina), ["0120"], "el chef ve A&B")
    c.cierto(cf.puede_ver_depto(conn, cocina, "0120"), "el chef puede abrir A&B")
    c.cierto(not cf.puede_ver_depto(conn, cocina, "0200"), "el chef NO puede abrir Mantenimiento")
    c.igual(cf.areas_de(conn, nadie), [], "sin asignar no ve ninguno")
    cf.guardar_areas(conn, cocina["id"], ["0120", "0120", "bad;drop", ""])
    c.igual(cf.areas_de(conn, cocina), ["0120"], "la asignacion se limpia: sin repetidos ni basura")


def las_marcas_de_260_y_270_se_borran_una_sola_vez(c):
    """Owner, 2026-12-18: el Club Madresal y el Área Recreativa no son de Corcovado."""
    import init_db
    conn = comun.base_limpia()
    cf = _preparar()
    isaac = _usuario(conn, "isaac", {"controles_fin": "ver"})
    chef = _usuario(conn, "chef", {"controles_fin": "ver"})
    cf.guardar_areas(conn, isaac["id"], ["0151", "0165", "260", "270"])
    cf.guardar_areas(conn, chef["id"], ["0120"])
    conn.execute("DELETE FROM sistema_meta WHERE clave = 'controles_fin_sin_260_270'")
    conn.commit()
    c.igual(init_db._controles_fin_sin_260_ni_270(conn), 2, "se borran las dos marcas viejas")
    c.igual(cf.areas_de(conn, isaac), ["0151", "0165"], "Isaac se queda con lo de Corcovado")
    c.igual(cf.areas_de(conn, chef), ["0120"], "a los demas no se les toca nada")
    cf.guardar_areas(conn, isaac["id"], ["0151", "260"])
    c.igual(init_db._controles_fin_sin_260_ni_270(conn), 0, "corre una sola vez")
    c.igual(cf.areas_de(conn, isaac), ["0151", "260"], "si alguien lo vuelve a marcar, no se le borra")


def el_resumen_se_filtra_por_departamento(c):
    conn = comun.base_limpia()
    cf = _preparar()
    cocina = _usuario(conn, "chef", {"controles_fin": "ver"})
    cf.guardar_areas(conn, cocina["id"], ["0120"])
    cf.finplan = lambda ruta: {"anio": 2027, "departamentos": [{"dept": "0120"}, {"dept": "0200"}],
                               "sdg": {"sin_departamento": [{"nombre": "X"}]}}
    r = cf.resumen(conn, cocina, 2027)
    c.igual([d["dept"] for d in r["departamentos"]], ["0120"], "el resumen trae solo su departamento")
    c.igual(r["sdg"]["sin_departamento"], [], "la gente sin ubicar es asunto de quien administra")
    c.igual(r["es_admin"], False, "y se sabe que no administra")


def el_porcentaje_acumulado_usa_solo_los_dias_con_costo(c):
    conn = comun.base_limpia()
    cf = _preparar()
    hoy = cf.reloj.hoy()
    anio, mes = (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)  # un mes ya pasado entero
    d1, d2 = datetime.date(anio, mes, 1).isoformat(), datetime.date(anio, mes, 2).isoformat()
    cf.guardar_costo_ayb(conn, d1, "301.50", "50", "", "chef")
    r = cf.costos_ayb(conn, anio, mes)
    dia1, ult = r["dias"][0], r["dias"][-1]
    c.igual(dia1["ingreso_food"], 1001.0, "el ingreso del dia sale del Daily Report")
    c.igual(dia1["costo_food"], 301.5, "el costo se guarda con centavos")
    c.igual(dia1["pct_food"], round(301.5 / 1001, 4), "el % del dia")
    c.igual(ult["acum_pct_food"], round(301.5 / 1001, 4),
            "el % del mes divide solo por el ingreso de los dias con costo anotado")
    c.cierto(ult["acum_ingreso_food"] > 1001.0, "el ingreso del mes si es el de todos los dias")
    c.igual(ult["acum_pct_bev"], 0.25, "bebidas igual: 50 / 200")
    c.igual(r["dias"][1]["comps_hab"], 1.0, "las habitaciones comp del dia llegan")
    cf.guardar_costo_ayb(conn, d2, "", "", "nota", "chef")
    r = cf.costos_ayb(conn, anio, mes)
    c.igual(r["dias"][1]["costo_food"], None, "una casilla vacia es «sin anotar», no cero")


def un_dia_viejo_no_se_vuelve_a_pedir(c):
    conn = comun.base_limpia()
    cf = _preparar()
    hoy = cf.reloj.hoy()
    anio, mes = (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)
    cf.costos_ayb(conn, anio, mes)
    primeras = len(LLAMADAS)
    cf.costos_ayb(conn, anio, mes)
    c.cierto(primeras >= 28, "la primera vez se pide cada dia del mes")
    c.igual(len(LLAMADAS), primeras, "la segunda vez no se pide ninguno: ya estaban guardados")


def un_costo_negativo_no_se_guarda(c):
    conn = comun.base_limpia()
    cf = _preparar()
    try:
        cf.guardar_costo_ayb(conn, "2026-12-01", "-5", None, "", "chef")
        c.cierto(False, "un costo negativo se rechaza")
    except ValueError:
        c.cierto(True, "un costo negativo se rechaza")


def la_pantalla_no_lleva_salarios(c):
    """La pantalla la ven gerentes: el Budget de planilla va por FTE, nunca por salario."""
    aqui = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(aqui, "..", "backend", "controles_fin.py"), encoding="utf-8") as f:
        fuente = f.read()
    with open(os.path.join(aqui, "..", "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    bloque = html[html.find("CONTROLES DIARIOS FINANCIEROS"):html.find("async function loadMantenimiento(")]
    for palabra in ("salary", "salario"):
        c.cierto(palabra not in fuente.lower().replace("sin salarios", ""), f"el backend no menciona «{palabra}»")
        c.cierto(palabra not in bloque.lower().replace("sin salarios", ""), f"la pantalla no muestra «{palabra}»")


def un_gerente_no_recibe_nombres(c):
    """Owner 2026-12-11: «para los gerentes, solo poner posición». El nombre no viaja al
    navegador del gerente; quien administra sí lo ve."""
    cf = _preparar()
    original = cf.finplan
    cf.finplan = lambda ruta: {
        "posiciones": [{"nombre": "PEREZ JUAN", "puesto": "COCINERO", "fte": [1] * 12}],
        "cambios": [{"salen": [{"nombre": "PEREZ JUAN", "puesto": "COCINERO", "fte_antes": 1, "fte_ahora": 0}],
                     "entran": []}, None],
        "personas_sdg": [{"nombre": "JUAN", "apellidos": "PEREZ", "puesto": "COCINERO", "fecha_ingreso": "2026-01-01"}],
        "exceso_sdg": [{"mes": 1, "candidatos": [{"nombre": "JUAN", "apellidos": "PEREZ", "puesto": "COCINERO"}]}, None],
        "cuentas": [{"cuenta": "5101"}, {"cuenta": "6000"}, {"cuenta": "7065"}]}
    try:
        gerente = repr(cf.detalle(2027, "0120", ver_nombres=False))
        admin = repr(cf.detalle(2027, "0120", ver_nombres=True))
    finally:
        cf.finplan = original
    c.cierto("PEREZ" not in gerente and "JUAN" not in gerente, "el gerente no recibe ningún nombre")
    c.cierto("COCINERO" in gerente, "el gerente sí recibe el puesto")
    c.cierto("PEREZ" in admin, "quien administra ve el nombre")
    # Owner 2026-12-11: «en la nómina solo deben ver el headcount»: la planilla en
    # plata no viaja. 2026-12-12: el costo de ventas sí, en su propia sección.
    for quien, texto in (("gerente", gerente), ("administrador", admin)):
        c.cierto("7065" in texto and "5101" in texto and "6000" not in texto,
                 f"al {quien} le llegan OPEX y costo de ventas, sin planilla")


def las_noches_reales_cuentan_solo_dias_pasados(c):
    """Owner 2026-12-12: «rooms… costo por habitación ocupada». Manda el ACTUAL de
    FinPlan; si falta, el Daily Report, solo con los días que ya pasaron (un mes a
    medias se compara contra las noches de esos mismos días, no del mes entero)."""
    cf = _preparar()
    import reloj
    hoy = reloj.hoy()
    original = cf.dailyops
    cf.dailyops = lambda ruta, segundos=600: {"months": [
        {"month": hoy.month, "days": [{"day": d, "sold": 10} for d in range(1, 29)]},
        {"month": 1 if hoy.month != 1 else 2, "days": [{"day": 1, "sold": 999}]}]}
    try:
        noches, fuente, dias = cf.noches_reales(hoy.year, [500.0] + [None] * 11)
    finally:
        cf.dailyops = original
    i = hoy.month - 1
    pasados = min(28, hoy.day - 1)
    c.cierto(noches[i] == (10.0 * pasados if pasados else None), "el mes en curso suma solo los días ya pasados")
    c.cierto(fuente[i] == ("daily" if pasados else ""), "y dice que salió del Daily Report")
    if hoy.month != 1:
        c.cierto(noches[0] == 500.0 and fuente[0] == "actual", "donde FinPlan tiene el real, manda FinPlan")


def el_detalle_de_compras_es_solo_opex_y_del_mes(c):
    """Owner 2026-12-12: detalle por proveedor y factura, «solo del mes en estudio».
    Se pide un solo mes y solo de cuentas OPEX (7xxx)."""
    cf = _preparar()
    pedidas = []
    original = cf.finplan
    cf.finplan = lambda ruta: pedidas.append(ruta) or {"lineas": 0}
    try:
        cf.gasto_de_cuenta(2026, "0110", "7065", 12, 12)
        try:
            cf.gasto_de_cuenta(2026, "0110", "6000", 12, 12)
            c.cierto(False, "una cuenta de planilla se rechaza")
        except ValueError:
            c.cierto(True, "una cuenta de planilla se rechaza")
    finally:
        cf.finplan = original
    c.cierto(len(pedidas) == 1 and "desde=12&hasta=12" in pedidas[0], "se pide solo el mes en estudio")
    aqui = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(aqui, "..", "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    # Owner 2026-12-15: «no quiero acumulado… solo el mes», aunque la tabla esté en YTD.
    c.cierto("desde=${s.mes}&hasta=${s.mes}" in html, "la pantalla pide el mes elegido, sin acumulado")


@_cierra
def el_horario_trae_ocupacion_y_sin_nombres_al_gerente(c):
    """Owner 2026-12-12: labour schedule por departamento, desde SDG. Al gerente le
    llega el puesto, no el nombre; cada día lleva sus habitaciones ocupadas."""
    conn = comun.base_limpia()
    cf = _preparar()
    hoy = cf.reloj.hoy()
    d = lambda n: (hoy + datetime.timedelta(days=n))
    conn.execute("INSERT INTO reserva (conf_no, room_no, arr_date, dep_date, res_status, adl) VALUES "
                 "('H1', '05', ?, ?, 'EN CASA', 2)", (d(0).strftime("%d-%m-%y"), d(2).strftime("%d-%m-%y")))
    conn.commit()
    pedidas = []
    original = cf.finplan
    cf.finplan = lambda ruta: pedidas.append(ruta) or {
        "conectado": True, "dias": [d(0).isoformat(), d(1).isoformat()],
        "personas": [{"nombre": "Ana", "apellidos": "Pérez", "puesto": "Camarera", "subdepto": "0113",
                      "turnos": {}, "horas": 16}],
        "por_dia": [{"fecha": d(0).isoformat(), "personas": 1, "horas": 8},
                    {"fecha": d(1).isoformat(), "personas": 1, "horas": 8}]}
    try:
        r = cf.horario(conn, hoy.year, "0110", d(0).isoformat(), d(1).isoformat())
        a = cf.horario(conn, hoy.year, "0110", d(0).isoformat(), d(1).isoformat(), ver_nombres=True)
        try:
            cf.horario(conn, hoy.year, "0110", d(0).isoformat(), d(90).isoformat())
            c.cierto(False, "más de 62 días se rechaza")
        except ValueError:
            c.cierto(True, "más de 62 días se rechaza")
    finally:
        cf.finplan = original
    c.cierto("/horario/?desde=" in pedidas[0], "se pide el horario del rango a FinPlan")
    c.cierto("nombre" not in r["personas"][0] and r["personas"][0]["puesto"] == "Camarera",
             "al gerente le llega el puesto, sin el nombre")
    c.igual(a["personas"][0]["nombre"], "Ana", "quien administra ve el nombre")
    c.igual([x["ocupadas"] for x in r["por_dia"]], [1, 1], "cada día lleva sus habitaciones ocupadas")


def una_cuenta_desmarcada_no_la_ve_el_gerente_ni_suma(c):
    """Owner 2026-12-15: «necesito yo como administrador poder escoger para cada
    departamento cuáles son sus cuentas, para que le sean visibles», con check o
    uncheck. La desmarcada no viaja al gerente y sale de los totales del Resumen."""
    conn = comun.base_limpia()
    cf = _preparar()
    admin = _usuario(conn, "jefa", {"usuarios": "escribir", "controles_fin": "escribir"})
    m = lambda v, mes=11: [v if i == mes - 1 else 0.0 for i in range(12)]
    det = {"cuentas": [
        {"cuenta": "5420", "presupuesto": m(0), "permitido": m(0), "gastado": m(17177)},
        {"cuenta": "7060", "presupuesto": m(50), "permitido": m(50), "gastado": m(0)},
        {"cuenta": "7310", "presupuesto": m(0), "permitido": m(0), "gastado": m(1242)},
        {"cuenta": "7380", "presupuesto": m(0), "permitido": m(0), "gastado": m(2273)}]}
    res = {"anio": 2026, "umbral": 0.9, "meses_reales": list(range(1, 13)), "departamentos": [
        {"dept": "0220", "presupuesto": m(50), "permitido": m(50), "gastado": m(3515), "nivel": [""] * 12,
         "costo": {"presupuesto": m(0), "permitido": m(0), "gastado": m(17177), "nivel": [""] * 12}},
        {"dept": "0200", "presupuesto": m(10), "permitido": m(10), "gastado": m(99), "nivel": [""] * 12, "costo": None}]}
    original = cf.finplan
    cf.finplan = lambda ruta: det if "/dept/" in ruta else res
    try:
        cf.marcar_cuenta(conn, "0220", "7310", False, "jefa")
        cf.marcar_cuenta(conn, "0220", "7380", False, "jefa")
        cf.marcar_cuenta(conn, "0220", "7380", True, "jefa")
        c.igual(cf.cuentas_ocultas(conn), {"0220": {"7310"}}, "se guarda solo la que quedó desmarcada")
        gerente = cf.detalle(2026, "0220", ocultas={"7310"})
        jefa = cf.detalle(2026, "0220", ver_nombres=True, ocultas={"7310"}, ver_ocultas=True)
        r = cf.resumen(conn, admin, 2026)
    finally:
        cf.finplan = original
    c.cierto("7310" not in repr(gerente), "el gerente no recibe la cuenta desmarcada")
    c.igual([x["cuenta"] for x in jefa["cuentas_ocultas"]], ["7310"], "quien administra la recibe aparte")
    c.cierto("7310" not in [x["cuenta"] for x in jefa["cuentas"]], "y no suma con las del departamento")
    d0220 = r["departamentos"][0]
    c.igual(d0220["gastado"][10], 2273, "el OPEX del Resumen ya no suma los $1,242 de la 7310")
    c.igual(d0220["nivel"][10], "rojo", "y el semáforo se recalcula ($2,273 sin presupuesto)")
    c.igual(d0220["costo"]["gastado"][10], 17177, "el costo de ventas no se toca")
    c.igual(r["departamentos"][1]["gastado"][10], 99, "otro departamento queda igual")
    c.igual(res["departamentos"][0]["gastado"][10], 3515, "no se modifica la respuesta guardada de FinPlan")
    for malo in (("0220", "6000"), ("02;20", "7310"), ("0220", "abc")):
        try:
            cf.marcar_cuenta(conn, *malo, False, "jefa")
            c.cierto(False, f"{malo} no se debía aceptar")
        except ValueError:
            c.cierto(True, f"{malo} se rechaza: solo cuentas 5xxx o 7xxx de un departamento válido")


def las_sugerencias_de_la_cafeteria(c):
    """Owner 2026-12-15: total por artículo de mayor a menor y sugerencias de lo que
    probablemente está mal clasificado o es para huéspedes (artículos reales de 5420)."""
    cf = _preparar()
    sg = lambda a, cta="5420": cf.sugerencia(a, cta)
    c.igual(sg("LAVAPLATOS LIQUIDO")["cuenta_sugerida"], "7065", "el lavaplatos va a Cleaning Supplies")
    c.igual(sg("FIBRA SCOTCH BRITE D")["cuenta_sugerida"], "7065", "la fibra también")
    c.igual(sg("TOALLA BASIC ROLLO 1")["cuenta_sugerida"], "7460", "la toalla de papel va a Paper and Plastics")
    c.igual(sg("PAPEL ALUMINIO BELCA")["cuenta_sugerida"], "7460", "el papel aluminio también")
    c.igual(sg("MEDIA 2GOOD HOMB 10")["tipo"], "reclasificar", "unas medias no son comida")
    c.igual(sg("FILET DE CONGRIO")["tipo"], "huespedes", "el filet de congrio puede ser de huéspedes")
    c.igual(sg("FILETE PARGO STAFF"), None, "el que dice STAFF es del personal")
    c.igual(sg("PAÑO P/PISO COLOR RO")["cuenta_sugerida"], "7065", "las tildes y la Ñ no esconden nada")
    c.igual(sg("R.MANUAL")["tipo"], "ajuste", "un asiento manual es ajuste, no compra")
    c.igual(sg("ARROZ 95 GRANEL DON"), None, "el arroz es comida del personal")
    c.igual(sg("HUEVOS CARTÓN 30 U"), None, "los huevos también")
    c.igual(sg("FILET DE CONGRIO", "7065"), None, "fuera del costo de comida no se sugiere")
    filas = [{"articulo": "Arroz", "monto": 10, "proveedor": "A"}, {"articulo": "Filet de congrio", "monto": 50, "proveedor": "B"},
             {"articulo": "ARROZ ", "monto": 15, "proveedor": "C"}, {"articulo": "Lavaplatos liquido", "monto": 5, "proveedor": "B"}]
    arts = cf.por_articulo(filas, "5420")
    c.igual([a["articulo"] for a in arts], ["FILET DE CONGRIO", "ARROZ", "LAVAPLATOS LIQUIDO"], "por artículo, de mayor a menor y sin duplicar por mayúsculas")
    c.igual(arts[1]["proveedores"], ["A", "C"], "con sus proveedores")
    grupos = cf.resumen_sugerencias(arts)
    c.igual([(x["tipo"], x["total"]) for x in grupos], [("huespedes", 50.0), ("reclasificar", 5.0)], "sugerencias agrupadas de mayor a menor")


def la_comida_por_empleado_usa_la_gente_del_hotel(c):
    """Owner 2026-12-15: costo de comida por empleado. La cafetería da de comer a todo
    el hotel: se suma la gente de TODOS los departamentos, sin nombres."""
    cf = _preparar()
    original = cf.finplan
    cf.finplan = lambda ruta: {"departamentos": [
        {"dept": "0120", "headcount_presupuesto": [10.0] * 12, "headcount_real": [None] * 11 + [9.0], "personas_sdg": 3},
        {"dept": "0220", "headcount_presupuesto": [2.0] * 12, "headcount_real": [None] * 11 + [2.0], "personas_sdg": 1}],
        "sdg": {"conectado": True, "sin_departamento": [{"nombre": "X"}, {"nombre": "Y"}]}}
    try:
        p = cf.plantilla_hotel(2026)
    finally:
        cf.finplan = original
    c.igual(p["fte_budget"][0], 12.0, "el FTE del Budget suma todos los departamentos")
    c.igual(p["fte_real"][0], None, "un mes sin FTE real queda vacío, no en cero")
    c.igual(p["fte_real"][11], 11.0, "el FTE real cargado se suma")
    c.igual(p["sdg_activos"], 6, "los activos de SDG incluyen a los que no tienen departamento")
    c.cierto("X" not in repr(p), "sin nombres")


def los_comentarios_de_fin_de_mes(c):
    """Owner 2026-12-15: Comentarios de Fin de Mes por departamento y mes, en tres
    apartados (opex, costo, overtime). Se guarda solo la respuesta; vacío = se borra."""
    conn = comun.base_limpia()
    cf = _preparar()
    c.igual(cf.comentarios(conn, "0220", 2026, 11), {"opex": None, "costo": None, "overtime": None},
            "sin nada escrito, los tres apartados vienen vacíos")
    cf.guardar_comentario(conn, "0220", 2026, 11, "opex", "  Se pasó el gas.  ", "gerente")
    cf.guardar_comentario(conn, "0220", 2026, 11, "costo", "Filet para huéspedes.", "gerente")
    r = cf.comentarios(conn, "0220", 2026, 11)
    c.igual(r["opex"]["texto"], "Se pasó el gas.", "guarda la respuesta sin espacios de más")
    c.igual(r["opex"]["por"], "gerente", "guarda quién lo escribió")
    c.cierto(bool(r["opex"]["en"]), "y cuándo")
    c.igual(cf.comentarios(conn, "0220", 2026, 12)["opex"], None, "cada mes tiene sus propios comentarios")
    c.igual(cf.comentarios(conn, "0110", 2026, 11)["opex"], None, "y cada departamento")
    cf.guardar_comentario(conn, "0220", 2026, 11, "opex", "Corregido.", "jefa")
    c.igual(cf.comentarios(conn, "0220", 2026, 11)["opex"]["texto"], "Corregido.", "se puede corregir")
    cf.guardar_comentario(conn, "0220", 2026, 11, "costo", "   ", "jefa")
    c.igual(cf.comentarios(conn, "0220", 2026, 11)["costo"], None, "vacío lo borra")
    for malo in (("0220", 2026, 11, "otro"), ("0220", 2026, 13, "opex"), ("02-20", 2026, 11, "opex")):
        try:
            cf.guardar_comentario(conn, *malo, "x", "jefa")
            c.cierto(False, f"rechaza {malo}")
        except ValueError:
            c.cierto(True, f"rechaza {malo}")
    cf.guardar_comentario(conn, "0220", 2026, 11, "overtime", "x" * 9000, "jefa")
    c.igual(len(cf.comentarios(conn, "0220", 2026, 11)["overtime"]["texto"]), cf.MAX_COMENTARIO, "corta el texto muy largo")
    conn.close()


def los_pedidos_suman_lo_que_la_contabilidad_no_tiene(c):
    """Owner 2026-12-15: contabilidad + pedidos = total de la cuenta. Un pedido cuenta
    solo si la contabilidad todavía no lo tiene, y en dólares al TC del Pre-Cierre."""
    conn = comun.base_limpia()
    cf = _preparar()

    def orden(numero, fecha, bodega, estado, recibido_en=None, cant=2, precio=500000):
        doc = conn.execute("INSERT INTO pv_documento (numero, tipo, fecha, departamento) VALUES (?,?,?,?)",
                           (numero, "ORDEN DE COMPRA", fecha, bodega)).lastrowid
        conn.execute("INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad, signo, estado, "
                     "departamento, valor_unitario, recibido_en) VALUES (?,?,?,?,?,?,?,?,?)",
                     (doc, "X" + numero, "ARROZ " + numero, cant, 1, estado, bodega, precio, recibido_en))
    orden("1", "2026-11-05", "STAFF COMEDOR", "Recibido", "2026-12-10 10:00:00")   # antes del corte
    orden("2", "2026-11-20", "STAFF COMEDOR", "Recibido", "2026-12-15 05:00:00")   # después del corte
    orden("3", "2026-11-25", "STAFF COMEDOR", "Pendiente de Ingreso")
    orden("4", "2026-11-26", "STAFF COMEDOR", "Solicitado")                        # sin aprobar
    orden("5", "2026-10-10", "STAFF COMEDOR", "Pendiente de Ingreso")              # mes cerrado
    orden("6", "2026-12-02", "STAFF COMEDOR", "Recibido")                          # de la hoja, sin hora
    orden("7", "2026-11-27", "BAR EL BOSQUE", "En Hacienda")
    orden("8", "2026-11-28", "STAFF COMEDOR", "En Hacienda", precio=None)
    orden("9", "2026-11-29", "STAFF COMEDOR", "Recibido", "2026-12-15 04:00:00")   # entre las dos cargas
    orden("11", "2026-12-20", "STAFF COMEDOR", "Recibido", "2027-01-05 15:00:00")  # recibido el año siguiente
    conn.commit()
    info = {"meses_reales": list(range(1, 13)), "meses_precierre": [11, 12],
            "precierre_por_mes": {"11": {"subido": "2026-12-15T03:17:09.388+00:00", "tipo_cambio": 500.0},
                                  "12": {"subido": "2026-12-15T04:51:04+00:00", "tipo_cambio": 500.0}}}
    p = cf.pedidos(conn, 2026, info)
    v = p["por_dept"]["0220"]["5420"]
    # Owner 2026-12-15: con noviembre y diciembre abiertos, todo se acumula en diciembre.
    c.igual(v[11], 40.0, "diciembre: lo recibido después de la última carga y lo pendiente (2 × ₡5.000 ÷ 500 = $20 c/u)")
    c.igual(v[10], 0.0, "con dos Pre-Cierres abiertos, noviembre no se queda con pedidos")
    c.igual(v[9], 0.0, "un mes cerrado no suma pedidos")
    # Owner 2026-12-15: «ya con status recibido, queda en el mes que se posteó recibido».
    solo_nov = dict(info, meses_precierre=[11], meses_reales=list(range(1, 12)))
    v = cf.pedidos(conn, 2026, solo_nov)["por_dept"]["0220"]["5420"]
    c.igual(v[10], 20.0, "con solo noviembre abierto, lo pendiente de noviembre se queda en noviembre")
    c.igual(v[11], 80.0, "y lo recibido en diciembre (sin contabilidad todavía) va todo a diciembre, aunque la orden sea de noviembre")
    nov_final = dict(info, meses_precierre=[12])
    v = cf.pedidos(conn, 2026, nov_final)["por_dept"]["0220"]["5420"]
    c.igual(v[10], 0.0, "noviembre con Final deja de acumular pedidos")
    c.igual(v[11], 20.0, "lo recibido en diciembre después de su carga sigue sumando en diciembre")
    c.igual(cf._hora_lodge("2026-12-01 03:00:00"), "2026-11-30", "el mes de recibido es el del lodge (UTC-6)")
    c.igual(p["sin_precio"], 1, "la línea sin precio se cuenta aparte")
    bar = [x for x in p["pares"] if x["bodega"] == "BAR EL BOSQUE"][0]
    c.igual(bar["dept"], None, "una bodega sin asignar no suma en ningún departamento")
    c.cierto("0120" not in p["por_dept"], "y no aparece en ninguno")
    cf.asignar_pedido(conn, "BAR EL BOSQUE", "", "0120", "5100", "jefa")
    p = cf.pedidos(conn, 2026, info)
    c.igual(p["por_dept"]["0120"]["5100"][11], 20.0, "asignada, suma en su departamento y cuenta")
    cf.asignar_pedido(conn, "STAFF COMEDOR", "", "", "", "jefa")
    p = cf.pedidos(conn, 2026, info)
    c.cierto("0220" not in p["por_dept"], "«no va al Checkbook» saca la bodega")
    cf.quitar_asignacion_pedido(conn, "STAFF COMEDOR", "")
    c.cierto("0220" in cf.pedidos(conn, 2026, info)["por_dept"], "quitar la asignación vuelve a la regla por defecto")
    lineas = cf.pedidos(conn, 2026, info)["lineas"]["0220|5420"]
    c.igual(sorted(x["orden"] for x in lineas if x["mes"] == 12), ["2", "3", "8"], "las órdenes que suman, para abrir la cuenta")
    c.igual({x["orden"]: x["mes_orden"] for x in lineas}, {"2": 12, "3": 11, "8": 11},
            "y dicen de qué mes vienen: la recibida, del mes en que se recibió")
    c.igual([x["recibido"] for x in lineas if x["orden"] == "2"], ["2026-12-14"], "con su fecha de recibido")
    # Owner 2026-12-29: la lista de lo pedido debajo de la tabla, con su unidad.
    conn.execute("INSERT INTO pv_producto (codigo, descripcion, unidad) VALUES ('X3', 'ARROZ 3', 'KG')")
    uni = {x["orden"]: x["unidad"] for x in cf.pedidos(conn, 2026, info)["lineas"]["0220|5420"]}
    c.igual((uni["3"], uni["2"]), ("KG", ""), "la línea trae la unidad del producto; vacía si no está en el catálogo")
    for malo in (("", "", "0220", "5420"), ("X", "", "0220", "abc"), ("X", "", "", "5420")):
        try:
            cf.asignar_pedido(conn, *malo, "jefa")
            c.cierto(False, f"rechaza {malo}")
        except ValueError:
            c.cierto(True, f"rechaza {malo}")
    conn.close()


def _ayb_de_mentira(cf, anio, mes, filas, meses_con_mayor=None):
    """FinPlan de mentira: el mayor de 5101/5150 y los % del Budget de A&B."""
    z = [0.0] * 12
    def lista(v):
        r = list(z); r[mes - 1] = v; return r
    def finplan(ruta):
        if "/cuenta/" in ruta:
            return {"filas": [dict(f) for f in filas], "total": round(sum(f["monto"] for f in filas), 2),
                    "meses_con_mayor": [mes] if meses_con_mayor is None else meses_con_mayor, "recortado": False}
        return {"metricas": [
            {"nombre": "Food cost %", "costo_presupuesto": lista(280), "ingreso_presupuesto": lista(1000), "costo_real": lista(460), "ingreso_real": lista(1000)},
            {"nombre": "Beverage cost %", "costo_presupuesto": lista(250), "ingreso_presupuesto": lista(1000), "costo_real": lista(0), "ingreso_real": lista(0)}]}
    cf.finplan = finplan


def _linea(fecha, articulo, monto, detalle="CXP, FACTURA", proveedor="PROV"):
    return {"fecha": fecha, "articulo": articulo, "monto": monto, "detalle": detalle, "proveedor": proveedor, "documento": "", "asiento": "1"}


def _mes_pasado(cf):
    hoy = cf.reloj.hoy()
    return (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)


def el_food_cost_sale_del_mayor_dia_a_dia(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    cf = _preparar()
    anio, mes = _mes_pasado(cf)
    f = lambda d: f"{d:02d}/{mes:02d}/{anio % 100:02d}"
    _ayb_de_mentira(cf, anio, mes, [
        _linea(f(2), "TOMATE PRIMERA", 100.10), _linea(f(2), "FILETE ROBALO", 200), _linea(f(4), "TOMATE PRIMERA", 50),
        _linea("15/01/20", "RES LOMITO TENDERIZA", 10),
        _linea(f(28), "R. Manual", -60, "REGISTRO DE AJUSTES DE CIERRE EN INVENTARIOS")])
    r = ca.mes_de_costo(conn, anio, mes, "food")
    c.igual(r["total_compras"], 360.1, "las compras no incluyen el ajuste de inventario")
    c.igual(r["total_asientos"], -60.0, "el ajuste va aparte")
    c.igual(r["total_contable"], 300.1, "y juntos dan el total de la cuenta")
    c.igual(r["dias"][0]["compras"], 10.0, "una factura con fecha vieja cae en el dia 1, no se pierde")
    d2 = r["dias"][1]
    c.igual(d2["compras"], 300.1, "las compras del dia 2")
    c.igual(d2["ingreso"], 1002.0, "contra el ingreso de alimentos del Daily Report")
    c.igual(d2["pct"], round(300.1 / 1002, 4), "el food cost del dia")
    c.igual(d2["acum_pct"], round(310.1 / 2003, 4), "y el acumulado")
    c.igual(d2["acum_var"], round(0.28 - d2["acum_pct"], 4), "variacion = Budget menos food cost, como en el Excel")
    frutas = next(x for x in r["categorias"] if x["nombre"] == "FRUTAS Y VERDURAS")
    c.igual((frutas["dias"][1], frutas["dias"][3], frutas["total"]), (100.1, 50.0, 150.1), "la categoria por dia y su total")
    c.igual(sum(x["total"] for x in r["categorias"]), 360.1, "las categorias suman el total de compras")
    c.igual(r["pct_contable"], 0.46, "el % de contabilidad es el del Resumen")


def la_bebida_usa_su_ingreso_y_su_budget(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    cf = _preparar()
    anio, mes = _mes_pasado(cf)
    _ayb_de_mentira(cf, anio, mes, [_linea(f"01/{mes:02d}/{anio % 100:02d}", "SANDIA", 50)])
    r = ca.mes_de_costo(conn, anio, mes, "bev")
    c.igual((r["cuenta"], r["budget"], r["dias"][0]["pct"]), ("5150", 0.25, 0.25), "cuenta 5150, 25% de Budget y 50 / 200 de bebidas")
    c.igual(r["pct_contable"], None, "sin cifras contables no se inventa un %")
    _ayb_de_mentira(cf, anio, mes, [], meses_con_mayor=[])
    r = ca.mes_de_costo(conn, anio, mes, "bev")
    c.igual((r["con_mayor"], r["pct"], r["corte"]), (False, None, 0), "sin mayor no hay 0%: no hay dato")


def en_el_mes_en_curso_el_pct_llega_hasta_la_ultima_compra(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    cf = _preparar()
    hoy = cf.reloj.hoy()
    original = cf.reloj.hoy
    cf.reloj.hoy = lambda: datetime.date(hoy.year, hoy.month, 20)
    try:
        _ayb_de_mentira(cf, hoy.year, hoy.month, [_linea(f"03/{hoy.month:02d}/{hoy.year % 100:02d}", "PULPO", 300)])
        r = ca.mes_de_costo(conn, hoy.year, hoy.month, "food")
    finally:
        cf.reloj.hoy = original
    c.igual(r["corte"], 3, "el corte es el dia de la ultima compra subida")
    c.igual(r["dias"][3]["acum_pct"], None, "despues no hay %: el ingreso sigue y el costo todavia no llega")
    c.igual(r["pct"], round(300 / (1001 + 1002 + 1003), 4), "el % del mes usa el ingreso hasta el corte")


def la_categoria_se_corrige_y_se_recuerda(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    _preparar()
    for articulo, tipo, espera in (("REPOLLO MORADO", "food", "FRUTAS Y VERDURAS"), ("SALSA PESCADO UD 25", "food", "ABARROTES"),
                                   ("HONGO OSTRA", "food", "FRUTAS Y VERDURAS"), ("LENTEJA SECA DON PAN", "food", "GRANOS Y CEREALES"),
                                   ("Piña", "bev", "FRUTAS Y HIERBAS"), ("ARTICULO RARO", "food", ca.REVISAR)):
        c.igual(ca.categoria_de(articulo, tipo), espera, f"{articulo} en {tipo}")
    ca.corregir_categoria(conn, "food", "Artículo raro", "ABARROTES", "chef")
    c.igual(ca.categoria_de("ARTICULO RARO", "food", ca.categorias_corregidas(conn, "food")), "ABARROTES", "la correccion manda")
    c.igual(ca.categorias_corregidas(conn, "bev"), {}, "y no toca las bebidas")
    ca.corregir_categoria(conn, "food", "ARTICULO RARO", ca.REVISAR, "chef")
    c.igual(ca.categorias_corregidas(conn, "food"), {}, "volver a lo que dice la regla borra la correccion")
    try:
        ca.corregir_categoria(conn, "food", "X", "NO EXISTE", "chef"); c.cierto(False, "una categoria inventada se rechaza")
    except ValueError:
        c.cierto(True, "una categoria inventada se rechaza")


def la_nota_del_dia_no_borra_el_costo_anotado(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    cf = _preparar()
    cf.guardar_costo_ayb(conn, "2026-11-02", "301.50", "50", "", "chef")
    ca.guardar_nota(conn, "2026-11-02", "boda", "chef")
    f = conn.execute("SELECT costo_food, costo_bev, nota FROM controles_fin_costo_ayb WHERE fecha = '2026-11-02'").fetchone()
    c.igual((f["costo_food"], f["costo_bev"], f["nota"]), (30150, 5000, "boda"), "la nota se guarda y los costos quedan")


def la_comida_de_empleados_va_en_plata_y_sin_pct(c):
    import costo_ayb as ca
    conn = comun.base_limpia()
    cf = _preparar()
    anio, mes = _mes_pasado(cf)
    f = f"05/{mes:02d}/{anio % 100:02d}"
    def lista(v):
        r = [0.0] * 12; r[mes - 1] = v; return r
    filas = [_linea(f, "RES BISTEC EL ARREO", 300), _linea(f, "AXION LIMON 850 G", 20), _linea(f, "R.manual", -90, "TRASLADO ALIMENTACION CAPEX")]
    def finplan(ruta):
        if "/cuenta/" in ruta:
            c.cierto("/dept/0220/cuenta/5420/" in ruta, "las compras son las de la 5420 de la Cafeteria")
            return {"filas": filas, "total": 230.0, "meses_con_mayor": [mes], "recortado": False}
        if "/dept/" in ruta:
            return {"cuentas": [{"cuenta": "5420", "presupuesto": lista(0), "forecast": lista(0), "gastado": lista(230)},
                                {"cuenta": "5700", "presupuesto": lista(1000), "forecast": lista(900), "gastado": lista(0)},
                                {"cuenta": "7065", "presupuesto": lista(555), "forecast": lista(555), "gastado": lista(555)}]}
        return {"departamentos": [{"dept": "0220", "headcount_presupuesto": lista(10), "personas_sdg": 20}], "sdg": {"conectado": True, "sin_departamento": []}}
    cf.finplan = finplan
    r = ca.mes_de_costo(conn, anio, mes, "emp")
    c.igual(len(LLAMADAS), 0, "no le pregunta nada al Daily Report")
    c.igual((r["con_pct"], r["pct"], r["dias"][4]["pct"]), (False, None, None), "sin porcentajes")
    c.igual((r["total_compras"], r["total_asientos"]), (320.0, -90.0), "solo compras: el traslado a Capex va aparte")
    c.igual((r["budget_usd"], r["forecast_usd"]), (1000.0, 900.0), "Budget y Forecast suman las 5xxx (el Budget esta en la 5700), no el OPEX")
    c.igual((r["teorico"], r["gente"], r["gente_aprox"]), (100.0, 20, True), "teorico = Budget / FTE del Budget; la gente sale de SDG si no hay FTE real")
    c.igual({x["nombre"] for x in r["categorias"]}, {"CARNES ROJAS", "LIMPIEZA Y SUMINISTROS"}, "el lavaplatos de limon no es fruta")
    ca.guardar_nota(conn, f"{anio}-{mes:02d}-05", "fiesta", "chef", "emp")
    c.igual(ca.mes_de_costo(conn, anio, mes, "emp")["dias"][4]["nota"], "fiesta", "la nota es propia de empleados")
    c.igual(conn.execute("SELECT COUNT(*) AS n FROM controles_fin_costo_ayb").fetchone()["n"], 0, "y no se mezcla con la de A&B")


def actualizar_vuelve_a_leer_finplan(c):
    import importlib
    import controles_fin
    importlib.reload(controles_fin)          # las otras pruebas cambian cf.finplan por uno de mentira
    conn = comun.base_limpia()
    cf = _preparar()
    pedidos = []
    cf.FINPLAN_URL, cf.FINPLAN_KEY = "http://finplan.prueba", "x"
    cf._pedir = lambda url, headers=None, timeout=120: pedidos.append(url) or {"n": len(pedidos)}
    c.igual((cf.finplan("/a"), cf.finplan("/a")), ({"n": 1}, {"n": 1}), "seguido sale de la memoria")
    hoy = cf.reloj.hoy()
    for dias in (1, 20):
        conn.execute("INSERT INTO controles_fin_ingreso_dia (fecha, ingreso_food, cargado, leido_en) VALUES (?, 5000, 1, datetime('now'))",
                     ((hoy - datetime.timedelta(days=dias)).isoformat(),))
    cf.refrescar(conn)
    c.igual(cf.finplan("/a"), {"n": 2}, "despues de Actualizar se le pregunta de nuevo a FinPlan")
    f = conn.execute("SELECT ingreso_food, leido_en < datetime('now', '-1 hour') AS viejo FROM controles_fin_ingreso_dia ORDER BY fecha DESC").fetchall()
    c.igual([(x["ingreso_food"], x["viejo"]) for x in f], [(5000, 1), (5000, 0)], "el ingreso reciente se vuelve a pedir y ninguno se borra")


def actualizar_relee_todo_el_mes_del_daily(c):
    """Owner, 2026-12-29: una venta corregida en el Daily hace más de tres días no llegaba."""
    import importlib
    import controles_fin
    importlib.reload(controles_fin)
    conn = comun.base_limpia()
    cf = _preparar()
    hoy = cf.reloj.hoy()
    anio, mes = (hoy.year, hoy.month - 1) if hoy.month > 1 else (hoy.year - 1, 12)
    otro = (anio, mes - 1) if mes > 1 else (anio - 1, 12)
    antes = cf.costos_ayb(conn, anio, mes)["dias"][9]["ingreso_food"]
    cf.costos_ayb(conn, *otro)
    venta, caido = [7777.0], [False]

    def daily(url, headers=None, timeout=120):
        LLAMADAS.append(url)
        if caido[0]:
            raise cf.FuenteError("caido")
        return {"today_loaded": True, "fb_detail": {"today": {"food": venta[0], "beverage": 1.0}}}
    cf._pedir = daily
    LLAMADAS.clear()
    cf.refrescar(conn)
    c.igual(cf.costos_ayb(conn, anio, mes)["dias"][9]["ingreso_food"] in (antes, 7777.0), True, "sin mes no revienta")
    cf.refrescar(conn, anio, mes)
    r = cf.costos_ayb(conn, anio, mes)
    c.igual({d["ingreso_food"] for d in r["dias"]}, {7777.0}, "con el mes en pantalla llegan todas las correcciones")
    LLAMADAS.clear()
    cf.costos_ayb(conn, anio, mes)
    viejos = [u for u in LLAMADAS if u[-10:] < (hoy - datetime.timedelta(days=3)).isoformat()]
    c.igual(viejos, [], "despues queda guardado otra vez")
    cf.costos_ayb(conn, *otro)
    c.igual([u for u in LLAMADAS if f"{otro[0]:04d}-{otro[1]:02d}-" in u], [], "los otros meses no se vuelven a pedir")
    caido[0] = True
    LLAMADAS.clear()
    cf.refrescar(conn, anio, mes)
    r = cf.costos_ayb(conn, anio, mes)
    c.igual({d["ingreso_food"] for d in r["dias"]}, {7777.0}, "con el Daily caido se queda el monto guardado")
    c.cierto(r["daily_ops_caido"], "y se avisa")
    c.igual(len(LLAMADAS), 2, "a la segunda falla no se sigue esperando dia por dia")
    caido[0], venta[0] = False, 8888.0
    c.igual({d["ingreso_food"] for d in cf.costos_ayb(conn, anio, mes)["dias"]}, {8888.0}, "cuando vuelve, se pide solo")


def ver_como_empleado_recorta_en_el_servidor(c):
    """Owner, 2026-12-29: «cómo me pongo en modo empleados»."""
    from fastapi import HTTPException
    conn = comun.base_limpia()
    import main                               # despues de crear la base: al cargar la lee
    cf = _preparar()
    jefa = _usuario(conn, "jefa", {"usuarios": "escribir", "controles_fin": "escribir"})
    chef = _usuario(conn, "chef", {"controles_fin": "ver"})
    cf.guardar_areas(conn, chef["id"], ["0120"])
    ver, guardar = main.exige("controles_fin"), main.exige("controles_fin", escribir=True)
    c.igual(cf.areas_de(conn, ver(jefa)), None, "sin el modo, quien administra ve todo")
    como = ver(jefa, "0220")
    c.igual(cf.areas_de(conn, como), ["0220"], "en el modo ve solo ese departamento")
    c.cierto(not cf.es_admin(como), "y no como administrador: ni nombres ni cuentas ocultas")
    try:
        guardar(jefa, "0220")
        c.cierto(False, "en el modo no se guarda")
    except HTTPException as e:
        c.igual(e.status_code, 403, "en el modo no se guarda")
    c.cierto(cf.es_admin(jefa) and guardar(jefa)["id"] == jefa["id"], "al volver, todo como antes")
    c.igual(cf.areas_de(conn, ver(chef, "0220")), ["0120"], "un empleado no lo puede usar para ver otro departamento")


PRUEBAS = [
    _cierra(ver_como_empleado_recorta_en_el_servidor),
    _cierra(actualizar_relee_todo_el_mes_del_daily),
    _cierra(actualizar_vuelve_a_leer_finplan),
    _cierra(la_comida_de_empleados_va_en_plata_y_sin_pct),
    _cierra(el_food_cost_sale_del_mayor_dia_a_dia),
    _cierra(la_bebida_usa_su_ingreso_y_su_budget),
    _cierra(en_el_mes_en_curso_el_pct_llega_hasta_la_ultima_compra),
    _cierra(la_categoria_se_corrige_y_se_recuerda),
    _cierra(la_nota_del_dia_no_borra_el_costo_anotado),
    _cierra(cada_gerente_ve_solo_su_departamento),
    _cierra(las_marcas_de_260_y_270_se_borran_una_sola_vez),
    _cierra(el_resumen_se_filtra_por_departamento),
    _cierra(el_porcentaje_acumulado_usa_solo_los_dias_con_costo),
    _cierra(un_dia_viejo_no_se_vuelve_a_pedir),
    _cierra(un_costo_negativo_no_se_guarda),
    la_pantalla_no_lleva_salarios,
    un_gerente_no_recibe_nombres,
    las_noches_reales_cuentan_solo_dias_pasados,
    el_detalle_de_compras_es_solo_opex_y_del_mes,
    el_horario_trae_ocupacion_y_sin_nombres_al_gerente,
    _cierra(una_cuenta_desmarcada_no_la_ve_el_gerente_ni_suma),
    las_sugerencias_de_la_cafeteria,
    la_comida_por_empleado_usa_la_gente_del_hotel,
    los_comentarios_de_fin_de_mes,
    los_pedidos_suman_lo_que_la_contabilidad_no_tiene,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Controles diarios financieros", PRUEBAS))
