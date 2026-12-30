"""Indicadores diarios por departamento, para «Controles diarios financieros».

Owner, 2026-12-12: «agregar bastantes indicadores. En Rooms, Housekeeping: habitaciones
bloqueadas, sucias… con el objetivo de crear los créditos diarios. En Laundry, que
aparezcan los kilos lavados por departamento, acumulado diario, para hacer un indicador
de productividad. En Utilities… capturar la cantidad comprada y que vaya bajando
conforme se lleva el control diario de consumo; quizás no tan accurate al principio,
pero va a ir mejorando». Y sobre los kilos: «por departamento… debe ser por día…
todos los departamentos y ahora Villas».

Tres piezas, cada una en la pestaña de su departamento:

  · KILOS LAVADOS (Lavandería, 0161). Los anota un usuario del sistema con Lavandería
    asignada, por día y por departamento. El indicador sale de ahí: kilos por noche
    ocupada, costo por kilo y kilos por persona de lavandería.
  · HOUSEKEEPING DEL DÍA (Rooms, 0110). El estado de cada habitación lo da Opera
    (sucia, limpia, inspeccionada, fuera de orden, fuera de servicio) y se guarda una
    foto por día para tener historia. Los créditos salen de las reservas que ya tiene
    este sistema: cada salida vale 1 y cada estadía 0,5 (ajustables).
  · DIÉSEL DE PLANTA (Utilities, 0210). Lo comprado son las salidas hacia la planta del
    Control de combustible (antes de que existiera, los renglones de diésel de las
    boletas; ver compras_diesel) y lo que queda, de la lectura diaria del tanque en
    litros. El consumo de un día es: lectura anterior + lo comprado desde entonces −
    lectura de hoy.
"""
import calendar
import json
from datetime import date, timedelta

import reloj

DEPTO_LAVANDERIA = "0161"
DEPTO_ROOMS = "0110"
DEPTO_UTILITIES = "0210"

# Los departamentos de la hoja de kilos, en el orden de la planilla de lavandería.
# Villas va aparte de Rooms (owner, 2026-12-12: «todos los departamentos y ahora Villas»).
AREAS_KILOS = (
    ("rooms", "Rooms"),
    ("villas", "Villas"),
    ("ayb", "A&B"),
    ("spa", "Spa"),
    ("uniformes", "Uniformes del personal"),
    ("huespedes", "Lavandería de huéspedes"),
    ("tours", "Tours"),
    ("transporte", "Transporte"),
    ("cafeteria", "Cafetería"),
)
_CLAVES_KILOS = {k for k, _ in AREAS_KILOS}

# Los créditos de housekeeping: cuánto «pesa» limpiar una habitación según el caso.
PESO_SALIDA = 1.0
PESO_ESTADIA = 0.5
LITROS_POR_GALON = 3.78541


def _dias_del_mes(anio: int, mes: int) -> list[date]:
    return [date(anio, mes, i) for i in range(1, calendar.monthrange(anio, mes)[1] + 1)]


def _meta(conn, clave: str, defecto):
    fila = conn.execute("SELECT valor FROM sistema_meta WHERE clave = ?", (clave,)).fetchone()
    try:
        return type(defecto)(fila[0]) if fila and fila[0] is not None else defecto
    except (TypeError, ValueError):
        return defecto


def _guardar_meta(conn, clave: str, valor) -> None:
    conn.execute("INSERT INTO sistema_meta (clave, valor) VALUES (?, ?) "
                 "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (clave, str(valor)))


def _ocupacion(conn, desde: date, hasta: date) -> dict[str, dict]:
    """Habitaciones ocupadas, llegadas y salidas de cada día, de las reservas."""
    import ocupacion
    filas, _ = ocupacion.por_dia(conn, desde.isoformat(), hasta.isoformat())
    return {f["fecha"]: f for f in filas}


# ───────────────────────────── kilos lavados ─────────────────────────────
def _kilos(v):
    if v is None or v == "":
        return None
    n = round(float(v), 2)
    if n < 0:
        raise ValueError("Los kilos no pueden ser negativos.")
    if n > 5000:
        raise ValueError("Más de 5.000 kilos en un día: revisá el número.")
    return n


def kilos_del_mes(conn, anio: int, mes: int) -> dict:
    """La hoja del mes: por día, kilos de cada departamento, total y acumulado."""
    dias = _dias_del_mes(anio, mes)
    hoy = reloj.hoy()
    guardado: dict[str, dict] = {}
    for r in conn.execute(
            "SELECT fecha, area, kilos, actualizado_por FROM controles_fin_kilos "
            "WHERE fecha BETWEEN ? AND ?", (dias[0].isoformat(), dias[-1].isoformat())):
        guardado.setdefault(r["fecha"], {})[r["area"]] = (r["kilos"], r["actualizado_por"])
    occ = _ocupacion(conn, dias[0], min(dias[-1], hoy))
    acum = {k: 0.0 for k in _CLAVES_KILOS}
    acum_total = acum_noches = acum_hab = 0.0
    filas = []
    for d in dias:
        k = d.isoformat()
        g = guardado.get(k, {})
        valores = {a: g[a][0] if a in g else None for a, _ in AREAS_KILOS}
        total = sum(v for v in valores.values() if v is not None)
        anotado = any(v is not None for v in valores.values())
        for a, v in valores.items():
            acum[a] += v or 0
        acum_total += total
        noches = (occ.get(k) or {}).get("habitaciones", 0)
        # Kilos de habitaciones (Rooms + Villas) por noche ocupada: solo días anotados.
        if anotado:
            acum_noches += noches
            acum_hab += (valores["rooms"] or 0) + (valores["villas"] or 0)
        filas.append({
            "fecha": k, "futuro": d > hoy, "anotado": anotado, "kilos": valores,
            "total": round(total, 2), "acum_total": round(acum_total, 2),
            "noches": noches,
            "kg_por_noche": round(((valores["rooms"] or 0) + (valores["villas"] or 0)) / noches, 2)
            if anotado and noches else None,
            "por": sorted({p for _, p in g.values() if p}),
        })
    return {
        "anio": anio, "mes": mes, "areas": [{"clave": a, "nombre": n} for a, n in AREAS_KILOS],
        "dias": filas, "acum": {a: round(v, 2) for a, v in acum.items()},
        "total": round(acum_total, 2),
        "dias_anotados": sum(1 for f in filas if f["anotado"]),
        "kg_hab_por_noche": round(acum_hab / acum_noches, 2) if acum_noches else None,
    }


def guardar_kilos(conn, fecha: str, valores: dict, quien: str) -> None:
    """Los kilos de un día. Un departamento en blanco borra lo anotado."""
    d = date.fromisoformat(fecha)
    if d > reloj.hoy():
        raise ValueError("No se anotan kilos de un día que todavía no pasó.")
    for area, v in (valores or {}).items():
        if area not in _CLAVES_KILOS:
            raise ValueError(f"Departamento desconocido: {area}")
        n = _kilos(v)
        if n is None:
            conn.execute("DELETE FROM controles_fin_kilos WHERE fecha = ? AND area = ?", (fecha, area))
        else:
            conn.execute(
                "INSERT INTO controles_fin_kilos (fecha, area, kilos, actualizado_por, actualizado_en) "
                "VALUES (?, ?, ?, ?, datetime('now')) ON CONFLICT(fecha, area) DO UPDATE SET "
                "kilos = excluded.kilos, actualizado_por = excluded.actualizado_por, "
                "actualizado_en = excluded.actualizado_en", (fecha, area, n, quien))
    conn.commit()


# ───────────────────────────── diésel de planta ─────────────────────────────
def es_diesel(producto: str) -> bool:
    """Un renglón de la boleta que entra al tanque de la planta: los de diésel."""
    return "diesel" in (producto or "").lower().replace("é", "e")


def compras_diesel(conn, desde: date, hasta: date) -> tuple[dict[str, float], list[str]]:
    """Litros de diésel que entraron al tanque de la planta, por día. Y los renglones sin
    medida.

    DOS FUENTES, PARTIDAS POR UNA FECHA. Desde que existe el Control de combustible
    (2026-12-30), lo que entra al tanque es lo que el encargado registra como SALIDA HACIA
    LA PLANTA ELÉCTRICA. Antes, lo único que había eran las boletas, y se tomaba todo el
    diésel pedido — también el de Transporte, que va a los botes y no a la planta.

    Los días anteriores al primer movimiento del control siguen saliendo de las boletas:
    cambiarles la fuente cambiaría el consumo de meses ya cerrados.
    """
    import combustible
    import combustible_inventario as ci
    por_dia: dict[str, float] = {}
    sin_medida: list[str] = []
    arranque = ci.inicio(conn)
    for r in conn.execute(
            "SELECT b.fecha, l.producto, l.cantidad FROM comb_linea l "
            "JOIN comb_boleta b ON b.id = l.boleta_id WHERE b.fecha BETWEEN ? AND ?",
            (desde.isoformat(), hasta.isoformat())):
        if arranque and r["fecha"] >= arranque:
            continue
        if not es_diesel(r["producto"]):
            continue
        gal = combustible.galones_por_unidad(r["producto"])
        if gal is None:
            sin_medida.append(f'{r["fecha"]}: {r["producto"]}')
            continue
        por_dia[r["fecha"]] = por_dia.get(r["fecha"], 0.0) + float(r["cantidad"] or 0) * gal * LITROS_POR_GALON
    if arranque:
        desde_control = max(desde.isoformat(), arranque)
        for fecha, gal in ci.salidas_a_planta(conn, desde_control, hasta.isoformat()).items():
            por_dia[fecha] = por_dia.get(fecha, 0.0) + gal * LITROS_POR_GALON
    return por_dia, sin_medida


def diesel_del_mes(conn, anio: int, mes: int) -> dict:
    """Por día: comprado, lectura del tanque y consumo calculado."""
    dias = _dias_del_mes(anio, mes)
    hoy = reloj.hoy()
    previa = conn.execute(
        "SELECT fecha, litros FROM controles_fin_tanque WHERE fecha < ? ORDER BY fecha DESC LIMIT 1",
        (dias[0].isoformat(),)).fetchone()
    lecturas = {r["fecha"]: dict(r) for r in conn.execute(
        "SELECT fecha, litros, nota, actualizado_por FROM controles_fin_tanque WHERE fecha BETWEEN ? AND ?",
        (dias[0].isoformat(), dias[-1].isoformat()))}
    desde_compras = date.fromisoformat(previa["fecha"]) + timedelta(days=1) if previa else dias[0]
    compras, sin_medida = compras_diesel(conn, desde_compras, dias[-1])
    occ = _ocupacion(conn, dias[0], min(dias[-1], hoy))

    ultima = (previa["fecha"], float(previa["litros"])) if previa else None
    recibido_desde_ultima = sum(v for f, v in compras.items() if f < dias[0].isoformat())
    filas, consumo_mes, dias_cubiertos, comprado_mes, noches_cubiertas = [], 0.0, 0, 0.0, 0
    for d in dias:
        k = d.isoformat()
        compra = compras.get(k, 0.0)
        comprado_mes += compra
        recibido_desde_ultima += compra
        lec = lecturas.get(k)
        consumo = periodo = None
        if lec is not None and ultima is not None:
            consumo = ultima[1] + recibido_desde_ultima - float(lec["litros"])
            periodo = (d - date.fromisoformat(ultima[0])).days
            consumo_mes += consumo
            dias_cubiertos += periodo
            noches_cubiertas += sum((occ.get((d - timedelta(days=j)).isoformat()) or {}).get("habitaciones", 0)
                                    for j in range(periodo))
        if lec is not None:
            ultima = (k, float(lec["litros"]))
            recibido_desde_ultima = 0.0
        filas.append({
            "fecha": k, "futuro": d > hoy, "comprado": round(compra, 1),
            "lectura": float(lec["litros"]) if lec else None,
            "consumo": round(consumo, 1) if consumo is not None else None,
            "dias": periodo, "nota": (lec or {}).get("nota") or "",
            "por": (lec or {}).get("actualizado_por"),
        })
    prom = consumo_mes / dias_cubiertos if dias_cubiertos else None
    saldo = (ultima[1] + recibido_desde_ultima) if ultima else None
    return {
        "anio": anio, "mes": mes, "dias": filas,
        "comprado_mes": round(comprado_mes, 1), "consumo_mes": round(consumo_mes, 1),
        "dias_cubiertos": dias_cubiertos,
        "promedio_diario": round(prom, 1) if prom is not None else None,
        "litros_por_noche": round(consumo_mes / noches_cubiertas, 2) if noches_cubiertas else None,
        "ultima_lectura": {"fecha": ultima[0], "litros": ultima[1]} if ultima else None,
        "saldo_estimado": round(saldo, 1) if saldo is not None else None,
        "autonomia_dias": round(saldo / prom, 1) if saldo is not None and prom else None,
        "sin_medida": sin_medida,
    }


def guardar_lectura(conn, fecha: str, litros, nota: str, quien: str) -> None:
    d = date.fromisoformat(fecha)
    if d > reloj.hoy():
        raise ValueError("No se anota la lectura de un día que todavía no pasó.")
    if litros is None or litros == "":
        conn.execute("DELETE FROM controles_fin_tanque WHERE fecha = ?", (fecha,))
    else:
        n = round(float(litros), 1)
        if n < 0:
            raise ValueError("La lectura no puede ser negativa.")
        conn.execute(
            "INSERT INTO controles_fin_tanque (fecha, litros, nota, actualizado_por, actualizado_en) "
            "VALUES (?, ?, ?, ?, datetime('now')) ON CONFLICT(fecha) DO UPDATE SET "
            "litros = excluded.litros, nota = excluded.nota, actualizado_por = excluded.actualizado_por, "
            "actualizado_en = excluded.actualizado_en", (fecha, n, (nota or "").strip()[:300], quien))
    conn.commit()


# ───────────────────────────── housekeeping ─────────────────────────────
# Lo que Opera dice de cada habitación (medido el 2026-12-12 contra COWLCR: 30 cuartos,
# estados Inspected / Dirty / OutOfOrder, y dos secciones de camarera, 100 y 101).
ESTADOS_HK = ("Dirty", "Pickup", "Clean", "Inspected", "OutOfOrder", "OutOfService")
NOMBRE_ESTADO = {"Dirty": "Sucia", "Pickup": "Repaso", "Clean": "Limpia", "Inspected": "Inspeccionada",
                 "OutOfOrder": "Fuera de orden", "OutOfService": "Fuera de servicio"}


def estado_de_opera(pedir=None) -> list[dict]:
    """Las habitaciones con su estado de housekeeping, de Opera Cloud. Sin huéspedes."""
    if pedir is None:
        import opera_cloud as oc
        import urllib.request

        def pedir(offset):
            ruta = f"/hsk/v1/hotels/{oc.HOTEL_ID}/housekeepingOverview?limit=100&offset={offset}"
            return oc._con_reintento(lambda t: oc._pedir(
                urllib.request.Request(oc.BASE_URL + ruta, headers=oc._cabeceras(t))))
    salida, offset = [], 0
    while True:
        r = pedir(offset)
        info = (r or {}).get("housekeepingRoomInfo") or {}
        cuartos = ((info.get("housekeepingRooms") or {}).get("room")) or []
        for c in cuartos:
            st = ((c.get("housekeeping") or {}).get("housekeepingRoomStatus")) or {}
            salida.append({
                "habitacion": str(c.get("roomId") or ""),
                "estado": st.get("housekeepingRoomStatus") or "",
                "recepcion": st.get("frontOfficeStatus") or "",
                "seccion": str(((c.get("roomSection") or {}).get("daySectionCode")) or ""),
                "tipo": str(((c.get("roomType") or {}).get("roomType")) or ""),
            })
        if not info.get("hasMore") or not cuartos:
            break
        offset += len(cuartos)
    return salida


def pesos(conn) -> tuple[float, float]:
    return _meta(conn, "hk_peso_salida", PESO_SALIDA), _meta(conn, "hk_peso_estadia", PESO_ESTADIA)


def guardar_pesos(conn, salida, estadia) -> None:
    s, e = float(salida), float(estadia)
    if not (0 <= s <= 5 and 0 <= e <= 5):
        raise ValueError("Cada peso va de 0 a 5 créditos.")
    _guardar_meta(conn, "hk_peso_salida", s)
    _guardar_meta(conn, "hk_peso_estadia", e)
    conn.commit()


def _cuenta(cuartos: list[dict]) -> dict:
    por = {e: 0 for e in ESTADOS_HK}
    for c in cuartos:
        if c["estado"] in por:
            por[c["estado"]] += 1
    ocupadas = sum(1 for c in cuartos if c["recepcion"] == "Occupied")
    return {"estados": por, "ocupadas": ocupadas, "vacias": len(cuartos) - ocupadas,
            "bloqueadas": por["OutOfOrder"] + por["OutOfService"], "habitaciones": len(cuartos)}


def guardar_foto(conn, fecha: str, cuartos: list[dict]) -> None:
    """La primera lectura del día queda como «mañana»; la última se va pisando."""
    dato = json.dumps({"cuenta": _cuenta(cuartos), "cuartos": cuartos}, ensure_ascii=False)
    conn.execute(
        "INSERT INTO controles_fin_hk_dia (fecha, primera, ultima, primera_en, ultima_en) "
        "VALUES (?, ?, ?, datetime('now'), datetime('now')) ON CONFLICT(fecha) DO UPDATE SET "
        "ultima = excluded.ultima, ultima_en = excluded.ultima_en", (fecha, dato, dato))
    conn.commit()


def creditos(conn, desde: date, hasta: date) -> dict[str, dict]:
    """Por día: salidas, estadías y créditos, de las reservas."""
    ps, pe = pesos(conn)
    out = {}
    for k, f in _ocupacion(conn, desde, hasta).items():
        salidas = f.get("salen", 0)
        # Una estadía es una habitación ocupada esa noche que no llegó ese día.
        estadias = max(f.get("habitaciones", 0) - f.get("entran", 0), 0)
        out[k] = {"salidas": salidas, "estadias": estadias, "llegadas": f.get("entran", 0),
                  "ocupadas": f.get("habitaciones", 0),
                  "creditos": round(salidas * ps + estadias * pe, 2)}
    return out


def housekeeping_del_mes(conn, anio: int, mes: int, en_vivo: bool = True, pedir=None) -> dict:
    """El tablero: estado de hoy (de Opera) y, por día, créditos y la foto guardada."""
    dias = _dias_del_mes(anio, mes)
    hoy = reloj.hoy()
    error = None
    if en_vivo and dias[0] <= hoy <= dias[-1]:
        try:
            guardar_foto(conn, hoy.isoformat(), estado_de_opera(pedir))
        except Exception as e:  # Opera caído no tumba la pantalla: queda la última foto
            error = f"{type(e).__name__}: {str(e)[:200]}"
    fotos = {r["fecha"]: dict(r) for r in conn.execute(
        "SELECT fecha, primera, ultima, primera_en, ultima_en FROM controles_fin_hk_dia "
        "WHERE fecha BETWEEN ? AND ?", (dias[0].isoformat(), dias[-1].isoformat()))}
    cred = creditos(conn, dias[0], dias[-1])
    ps, pe = pesos(conn)
    filas = []
    for d in dias:
        k = d.isoformat()
        f = fotos.get(k)
        prim = json.loads(f["primera"])["cuenta"] if f else None
        filas.append({"fecha": k, "futuro": d > hoy, **cred.get(k, {}),
                      "foto": prim, "foto_en": f["primera_en"] if f else None})
    actual = None
    ref = fotos.get(hoy.isoformat()) or (max(fotos.values(), key=lambda x: x["fecha"]) if fotos else None)
    if ref:
        dato = json.loads(ref["ultima"])
        cuartos = dato["cuartos"]
        c_hoy = cred.get(ref["fecha"], {})
        # Créditos de hoy por sección de camarera (la sección es la que asigna Opera).
        salen = _salen_hoy(conn, date.fromisoformat(ref["fecha"]))
        por_seccion: dict[str, dict] = {}
        for c in cuartos:
            sec = por_seccion.setdefault(c["seccion"] or "(sin sección)", {"habitaciones": 0, "creditos": 0.0,
                                                                          "sucias": 0, "bloqueadas": 0})
            sec["habitaciones"] += 1
            if _llave_hab(c["habitacion"]) in salen:
                sec["creditos"] += ps
            elif c["recepcion"] == "Occupied":
                sec["creditos"] += pe
            sec["sucias"] += c["estado"] in ("Dirty", "Pickup")
            sec["bloqueadas"] += c["estado"] in ("OutOfOrder", "OutOfService")
        actual = {
            "fecha": ref["fecha"], "leido_en": ref["ultima_en"], **dato["cuenta"],
            "sucias": [c["habitacion"] for c in cuartos if c["estado"] in ("Dirty", "Pickup")],
            "bloqueadas": [{"habitacion": c["habitacion"], "estado": NOMBRE_ESTADO.get(c["estado"], c["estado"])}
                           for c in cuartos if c["estado"] in ("OutOfOrder", "OutOfService")],
            "secciones": [{"seccion": s, **{k: round(v, 2) if isinstance(v, float) else v for k, v in x.items()}}
                          for s, x in sorted(por_seccion.items())],
            "creditos": c_hoy.get("creditos"),
        }
    pasados = [f for f in filas if not f["futuro"]]
    return {
        "anio": anio, "mes": mes, "dias": filas, "actual": actual, "error_opera": error,
        "peso_salida": ps, "peso_estadia": pe,
        "creditos_mes": round(sum(f.get("creditos", 0) for f in pasados), 2),
        "estados": {k: NOMBRE_ESTADO[k] for k in ESTADOS_HK},
    }


def _llave_hab(room_no) -> str:
    """El mismo cuarto escrito por Opera («1») y por la reserva («01»)."""
    h = str(room_no or "").strip().upper()
    return str(int(h)) if h.isdigit() else h


def _salen_hoy(conn, d: date) -> set[str]:
    """Las habitaciones con salida ese día (la reserva guarda fechas dd-mm-yy)."""
    clave = d.strftime("%d-%m-%y")
    return {_llave_hab(r["room_no"]) for r in conn.execute(
        "SELECT room_no FROM reserva WHERE dep_date = ? AND res_status != 'CANCELADA' AND room_no IS NOT NULL",
        (clave,))}


def foto_periodica(get_connection) -> None:
    """Para el hilo de fondo: guarda el estado de Opera de hoy (la «mañana» queda fija)."""
    conn = get_connection()
    try:
        guardar_foto(conn, reloj.hoy().isoformat(), estado_de_opera())
    finally:
        conn.close()
