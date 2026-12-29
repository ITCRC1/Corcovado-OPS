"""Controles diarios financieros — el Budget de cada departamento, a la vista del gerente.

LO PIDIÓ EL LODGE (2026-12-11): «de las cosas más importantes en este año 2027 es
poder llevarle el ritmo al budget… un super dashboard por departamento donde los
gerentes puedan ir controlando los gastos y el headcount», con aviso por anticipado de
cuánto pueden gastar según la ocupación, «por semana según el weekly report», y una
plantilla diaria de food cost y beverage cost con el ingreso del día y el acumulado.

DE DÓNDE SALE CADA COSA. Esta app no tiene plata: la trae de los otros dos sistemas.

  * FinPlan (el presupuesto y el gasto real del Pre-Cierre de cada viernes): por
    departamento, Budget, lo que puede gastar según la ocupación, lo gastado, las
    posiciones del Budget con su FTE —sin salarios— y la gente activa de SDG.
    Se lee con la llave de solo lectura de FinPlan (FINPLAN_API_KEY).
  * Daily-Ops (el Daily Report): el ingreso de alimentos y de bebidas de cada día, las
    habitaciones comp/in-house, las semanas del Weekly Report y las noches en libros.

LO QUE SE GUARDA ACÁ es solo lo que no existe en ningún otro lado: el costo diario de
alimentos y de bebidas que anota cocina/restaurante, y qué departamentos ve cada
usuario.

QUIÉN VE QUÉ. El permiso de la pantalla (`controles_fin`) abre el botón; el
departamento lo decide la tabla `controles_fin_area`. Quien administra usuarios ve
todos. Un gerente sin departamento asignado no ve números de nadie: se le dice que
pida que se lo asignen.
"""
from __future__ import annotations

import calendar
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

import reloj  # el día del lodge, no el del servidor (ver probar_reloj)

FINPLAN_URL = os.environ.get("FINPLAN_API_URL", "").rstrip("/")
FINPLAN_KEY = os.environ.get("FINPLAN_API_KEY", "")
# El Daily-Ops es público (no tiene login), pero igual va por variable: por omisión
# este sistema no hace ninguna conexión saliente (INSTALACION_TECNICA.md, punto 9).
DAILYOPS_URL = os.environ.get("DAILYOPS_API_URL", "").rstrip("/")

# El departamento de A&B en FinPlan: el que tiene la plantilla de food/beverage cost.
DEPTO_AYB = "0120"


class FuenteError(Exception):
    """Un sistema de afuera no contestó. El mensaje es para mostrarlo tal cual."""


# ───────────────────────────── llamadas afuera ─────────────────────────────
_CACHE: dict[str, tuple[float, object]] = {}
_CACHE_LOCK = threading.Lock()


def _pedir(url: str, headers: dict | None = None, timeout: int = 120):
    req = urllib.request.Request(url, headers={"Accept": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode("utf-8")).get("detail")
        except Exception:
            detalle = None
        raise FuenteError(detalle if isinstance(detalle, str) else f"HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise FuenteError(f"No se pudo conectar: {getattr(e, 'reason', e)}") from None


def _con_cache(clave: str, segundos: int, fn):
    ahora = time.time()
    with _CACHE_LOCK:
        hit = _CACHE.get(clave)
        if hit and ahora - hit[0] < segundos:
            return hit[1]
    valor = fn()
    with _CACHE_LOCK:
        _CACHE[clave] = (ahora, valor)
    return valor


def refrescar(conn, anio: int | None = None, mes: int | None = None) -> None:
    """Olvida lo leído de FinPlan y del Daily Report: lo próximo se vuelve a pedir.

    Owner, 2026-12-16: «al actualizar los gastos en FinPlan… debes darme un botón para
    darle refresh». Solo lee de nuevo; no toca nada en las otras apps. Los ingresos
    guardados no se borran (sirven si el Daily Report no contesta): los de los últimos
    días se marcan como viejos para que se vuelvan a pedir.

    Con año y mes se vuelve a pedir ese mes ENTERO (owner, 2026-12-29): una corrección en
    el Daily de un día de más de tres días no llegaba nunca, porque ese día ya estaba
    guardado. `leido_en` vacío quiere decir «hay que volver a pedirlo»; el monto se queda
    por si el Daily no contesta.
    """
    with _CACHE_LOCK:
        _CACHE.clear()
    conn.execute("UPDATE controles_fin_ingreso_dia SET leido_en = datetime('now', '-1 day') WHERE fecha >= ?",
                 ((reloj.hoy() - timedelta(days=3)).isoformat(),))
    if anio and mes:
        conn.execute("UPDATE controles_fin_ingreso_dia SET leido_en = NULL WHERE fecha LIKE ?",
                     (f"{anio:04d}-{mes:02d}-%",))
    conn.commit()


def finplan(ruta: str):
    if not FINPLAN_URL or not FINPLAN_KEY:
        raise FuenteError("Falta conectar FinPlan: configurar FINPLAN_API_URL y FINPLAN_API_KEY en Railway.")
    return _con_cache("fp:" + ruta, 120,
                      lambda: _pedir(FINPLAN_URL + ruta, {"X-API-Key": FINPLAN_KEY}, timeout=180))


def dailyops(ruta: str, segundos: int = 600):
    if not DAILYOPS_URL:
        raise FuenteError("Falta conectar el Daily Report: configurar DAILYOPS_API_URL en Railway.")
    return _con_cache("do:" + ruta, segundos, lambda: _pedir(DAILYOPS_URL + ruta, timeout=60))


# ───────────────────────────── quién ve qué ─────────────────────────────
def es_admin(user: dict) -> bool:
    import auth
    return auth.puede(user, "usuarios", escribir=True)


def como_empleado(user: dict, dept: str) -> dict:
    """El mismo usuario, con los permisos de un empleado que solo ve `dept`.

    Owner, 2026-12-29: «cómo me pongo en modo empleados». Lo recorta el servidor, con las
    mismas reglas que a un empleado de verdad; esconder cosas en la pantalla enseñaría
    otra. Solo sirve a quien administra: a los demás los deja igual, así que con esto
    nadie puede ver un departamento que no tenga.
    """
    if not es_admin(user) or not dept.isalnum():
        return user
    return {**dict(user), "permisos_json": '{"controles_fin": "ver"}', "solo_depto": dept}


def areas_de(conn, user: dict) -> list[str] | None:
    """Los departamentos de FinPlan que ve el usuario. None = todos."""
    if es_admin(user):
        return None
    if user.get("solo_depto"):
        return [user["solo_depto"]]
    return [r["dept"] for r in conn.execute(
        "SELECT dept FROM controles_fin_area WHERE usuario_id = ? ORDER BY dept", (user["id"],))]


def puede_ver_depto(conn, user: dict, dept: str) -> bool:
    a = areas_de(conn, user)
    return a is None or dept in a


def listar_areas(conn) -> list[dict]:
    filas = conn.execute(
        "SELECT u.id, u.username, u.nombre_completo, "
        "GROUP_CONCAT(a.dept) AS deptos FROM usuario u "
        "LEFT JOIN controles_fin_area a ON a.usuario_id = u.id "
        "WHERE COALESCE(u.activo, 1) = 1 GROUP BY u.id ORDER BY u.nombre_completo").fetchall()
    return [{"usuario_id": f["id"], "username": f["username"], "nombre": f["nombre_completo"],
             "deptos": sorted((f["deptos"] or "").split(",")) if f["deptos"] else []} for f in filas]


def guardar_areas(conn, usuario_id: int, deptos: list[str]) -> None:
    limpios = sorted({d.strip() for d in deptos if d and d.strip().isalnum()})
    conn.execute("DELETE FROM controles_fin_area WHERE usuario_id = ?", (usuario_id,))
    conn.executemany("INSERT INTO controles_fin_area (usuario_id, dept) VALUES (?, ?)",
                     [(usuario_id, d) for d in limpios])
    conn.commit()


# ───────────────────────────── cuentas de cada departamento ─────────────────────────────
# Owner, 2026-12-15: «necesito yo como administrador poder escoger para cada
# departamento cuáles son sus cuentas, para que le sean visibles», con check o uncheck.
# Ver la tabla controles_fin_cuenta_oculta en schema.sql.
def cuentas_ocultas(conn, dept: str | None = None) -> dict[str, set[str]]:
    """{dept: {cuentas desmarcadas}}."""
    q, p = "SELECT dept, cuenta FROM controles_fin_cuenta_oculta", ()
    if dept is not None:
        q, p = q + " WHERE dept = ?", (dept,)
    out: dict[str, set[str]] = {}
    for f in conn.execute(q, p):
        out.setdefault(f["dept"], set()).add(f["cuenta"])
    return out


def marcar_cuenta(conn, dept: str, cuenta: str, visible: bool, quien: str) -> None:
    if not (dept.isalnum() and cuenta.isdigit() and cuenta[:1] in CLASES_CONTROLABLES):
        raise ValueError("Departamento o cuenta inválidos.")
    if visible:
        conn.execute("DELETE FROM controles_fin_cuenta_oculta WHERE dept = ? AND cuenta = ?", (dept, cuenta))
    else:
        conn.execute(
            "INSERT OR REPLACE INTO controles_fin_cuenta_oculta (dept, cuenta, actualizado_por, actualizado_en) "
            "VALUES (?, ?, ?, ?)", (dept, cuenta, quien, reloj.ahora().isoformat(timespec="seconds")))
    conn.commit()


# ───────────────────────────── pedidos de Proveeduría ─────────────────────────────
# Owner, 2026-12-15: «meter en checkbook una línea que diga pedidos. Contabilidad más
# pedidos igual al total de la cuenta, y este se compara versus forecast… en cada
# departamento». Un pedido cuenta mientras la contabilidad todavía no lo tiene:
#   * mes cerrado (ACTUAL final): nunca, la contabilidad está completa;
#   * mes en Pre-Cierre: lo que no se ha recibido, o se recibió DESPUÉS de subir el
#     Pre-Cierre (lo recibido antes se da por contabilizado);
#   * mes sin contabilidad todavía: todo lo pedido.
# Owner, 2026-12-15: «cuando hay dos precierres abiertos los pedidos se acumulan en el
# último mes, y cuando un periodo contable tiene final, ya deja de acumular pedidos».
# Un pedido de un Pre-Cierre anterior se reclasifica al ÚLTIMO Pre-Cierre abierto, y el
# corte es la carga de ese último Pre-Cierre: lo que llegó antes ya entró en él.
# Owner, 2026-12-15: «ya con status recibido, queda en el mes que se posteó recibido».
# El mes de un pedido es el de la orden mientras no llega, y el de la recepción (hora
# del lodge) cuando se marca Recibido. Lo recibido que trajo la hoja no tiene hora: se
# queda en el mes de la orden.
# Solo órdenes aprobadas (las «Solicitado» todavía no se le pidieron al proveedor). Los
# precios están en colones: se pasan a dólares con el tipo de cambio del Pre-Cierre.
PEDIDOS_POR_DEFECTO = {"STAFF COMEDOR": ("0220", "5420")}
ESTADOS_PEDIDO = ("Pendiente de Ingreso", "En Hacienda", "Recibido")


def mapa_pedidos(conn) -> dict:
    return {(f["bodega"], f["cuenta_pv"]): (f["dept"], f["cuenta"])
            for f in conn.execute("SELECT bodega, cuenta_pv, dept, cuenta FROM controles_fin_pedido_mapa")}


def _destino_pedido(mapa: dict, bodega: str, cuenta_pv: str):
    """(dept, cuenta) de FinPlan, ('', '') si no va al Checkbook, None si nadie lo asignó."""
    for k in ((bodega, cuenta_pv), (bodega, "*")):
        if k in mapa:
            return mapa[k]
    return PEDIDOS_POR_DEFECTO.get(bodega)


def asignar_pedido(conn, bodega: str, cuenta_pv: str, dept: str, cuenta: str, quien: str) -> None:
    bodega, cuenta_pv = (bodega or "").strip().upper(), (cuenta_pv or "").strip() or "*"
    dept, cuenta = (dept or "").strip(), (cuenta or "").strip()
    if not bodega or (dept and not dept.isalnum()) or (dept and not cuenta.isdigit()) or (not dept and cuenta):
        raise ValueError("Bodega, departamento o cuenta inválidos.")
    conn.execute(
        "INSERT OR REPLACE INTO controles_fin_pedido_mapa (bodega, cuenta_pv, dept, cuenta, actualizado_por, actualizado_en) "
        "VALUES (?, ?, ?, ?, ?, ?)", (bodega, cuenta_pv, dept, cuenta, quien, reloj.ahora().isoformat(timespec="seconds")))
    conn.commit()


def quitar_asignacion_pedido(conn, bodega: str, cuenta_pv: str) -> None:
    conn.execute("DELETE FROM controles_fin_pedido_mapa WHERE bodega = ? AND cuenta_pv = ?",
                 ((bodega or "").strip().upper(), (cuenta_pv or "").strip() or "*"))
    conn.commit()


def _utc(texto) -> str:
    """'2026-12-15T03:17:09.388+00:00' o '2026-12-15 03:17:09' → '2026-12-15 03:17:09' (UTC)."""
    t = str(texto or "").replace("T", " ")
    return t[:19]


def _hora_lodge(utc_texto) -> str:
    """'2026-12-01 03:00:00' (UTC, como lo guarda SQLite) → '2026-11-30' en Costa Rica (UTC-6)."""
    from datetime import datetime
    try:
        return (datetime.fromisoformat(_utc(utc_texto)) - timedelta(hours=6)).date().isoformat()
    except ValueError:
        return str(utc_texto or "")[:10]


def pedidos(conn, anio: int, info: dict) -> dict:
    """Los pedidos de Proveeduría que la contabilidad todavía no tiene, por depto, cuenta y mes.

    `info` es el resumen de FinPlan (meses_reales, meses_precierre, precierre_por_mes).
    """
    import proveeduria as pv
    reales, pre = set(info.get("meses_reales") or []), set(info.get("meses_precierre") or [])
    por_mes = {int(k): v for k, v in (info.get("precierre_por_mes") or {}).items()}
    tcs = {m: v.get("tipo_cambio") for m, v in por_mes.items() if v.get("tipo_cambio")}
    tc_ultimo = tcs[max(tcs)] if tcs else None
    ultimo_pre = max(pre) if pre else None
    mapa = mapa_pedidos(conn)
    por_dept: dict[str, dict[str, list[float]]] = {}
    pares: dict[tuple, dict] = {}
    lineas: dict[str, list[dict]] = {}
    sin_precio = 0
    marcas = ",".join("?" * len(ESTADOS_PEDIDO))
    for f in conn.execute(
            f"""SELECT d.numero, d.fecha, d.departamento AS dep_doc, pr.nombre AS proveedor,
                       m.descripcion, m.cantidad, m.cantidad_recibida, m.estado,
                       m.departamento AS dep_lin, m.recibido_en,
                       COALESCE(m.valor_unitario, p.valor_unitario) AS vu, c.codigo AS cuenta_pv, p.unidad
                  FROM pv_movimiento m JOIN pv_documento d ON d.id = m.documento_id
                  LEFT JOIN pv_producto p ON p.codigo = m.codigo
                  LEFT JOIN pv_cuenta c ON c.id = m.cuenta_id
                  LEFT JOIN pv_proveedor pr ON pr.id = d.proveedor_id
                 WHERE d.tipo = ? AND substr(d.fecha, 1, 4) IN (?, ?) AND m.estado IN ({marcas})""",
            (pv.TIPO_COMPRA, str(anio - 1), str(anio), *ESTADOS_PEDIDO)):
        recibido = f["estado"] == pv.ESTADO_EN_BODEGA
        cuando = _hora_lodge(f["recibido_en"]) if recibido and f["recibido_en"] else str(f["fecha"])[:10]
        try:
            if int(cuando[:4]) != anio:
                continue
            mes = int(cuando[5:7])
        except ValueError:
            continue
        if mes in reales and mes not in pre:
            continue                                   # mes cerrado: ya está en la contabilidad
        mes_orden = mes
        if mes in pre:
            mes = ultimo_pre                           # reclasificado al último Pre-Cierre abierto
        if mes in pre and recibido:
            corte = _utc((por_mes.get(mes) or {}).get("subido"))
            if not f["recibido_en"] or not corte or _utc(f["recibido_en"]) <= corte:
                continue                               # recibido antes de subir el Pre-Cierre
        cant = f["cantidad_recibida"] if recibido and f["cantidad_recibida"] is not None else f["cantidad"]
        tc = tcs.get(mes) or tc_ultimo
        if f["vu"] is None or not tc:
            sin_precio += 1
            usd = 0.0
        else:
            usd = float(cant or 0) * f["vu"] / 100 / tc
        bodega = (pv.normalizar_texto(f["dep_lin"]) or pv.normalizar_texto(f["dep_doc"]) or "").upper()
        cuenta_pv = (f["cuenta_pv"] or "").strip()
        destino = _destino_pedido(mapa, bodega, cuenta_pv)
        par = pares.setdefault((bodega, cuenta_pv), {"bodega": bodega, "cuenta_pv": cuenta_pv, "lineas": 0, "usd": 0.0,
                                                    "dept": destino[0] if destino else None,
                                                    "cuenta": destino[1] if destino else None,
                                                    "por_defecto": bool(destino) and (bodega, cuenta_pv) not in mapa
                                                                   and (bodega, "*") not in mapa})
        par["lineas"] += 1
        par["usd"] = round(par["usd"] + usd, 2)
        if not destino or not destino[0]:
            continue
        dept, cuenta = destino
        v = por_dept.setdefault(dept, {}).setdefault(cuenta, [0.0] * 12)
        v[mes - 1] = round(v[mes - 1] + usd, 2)
        lineas.setdefault(f"{dept}|{cuenta}", []).append({
            "mes": mes, "mes_orden": mes_orden, "fecha": f["fecha"],
            "recibido": cuando if recibido and f["recibido_en"] else None, "orden": f["numero"], "proveedor": f["proveedor"] or "",
            "articulo": f["descripcion"] or "", "cantidad": cant, "unidad": f["unidad"] or "", "estado": f["estado"],
            "usd": round(usd, 2), "sin_precio": f["vu"] is None})
    return {"por_dept": por_dept, "lineas": lineas, "sin_precio": sin_precio,
            "pares": sorted(pares.values(), key=lambda x: (x["dept"] is not None, -x["usd"]))}


def agregar_pedidos(conn, d: dict, anio: int, dept: str, admin: bool) -> dict:
    """Le pega al detalle del depto sus pedidos por cuenta (12 meses, USD) y sus líneas.

    Quien administra recibe además la tabla de bodegas y cuentas de las órdenes, para
    asignarlas. Si no se puede leer el resumen de FinPlan, el Checkbook sigue sin pedidos.
    """
    try:
        p = pedidos(conn, anio, finplan(f"/control-budget-servicio/{anio}/"))
    except Exception as e:   # noqa: BLE001 — sin pedidos, no sin Checkbook
        d["pedidos"], d["pedidos_error"] = {}, f"No se pudieron sumar los pedidos: {e}"
        return d
    ocultas = {str(c.get("cuenta")) for c in d.get("cuentas_ocultas") or []}
    d["pedidos"] = {k: v for k, v in p["por_dept"].get(dept, {}).items() if k not in ocultas}
    d["pedidos_lineas"] = {k.split("|", 1)[1]: v for k, v in p["lineas"].items()
                           if k.startswith(dept + "|") and k.split("|", 1)[1] in d["pedidos"]}
    d["pedidos_sin_precio"] = sum(1 for ls in d["pedidos_lineas"].values() for x in ls if x["sin_precio"])
    if admin:
        d["pedidos_pares"] = p["pares"]
    return d


# ───────────────────────────── comentarios de fin de mes ─────────────────────────────
# Owner, 2026-12-15: «un box que tenga como título Comentarios de Fin de Mes, y que
# sugiera preguntas para responder sin que queden impresas: cómo terminó el mes, qué
# causó la desviación, cómo se corrige, plan de acción para que no suceda. OPEX,
# Overtime. Son dos apartados», y «cost en caso de food cost y employee food cost»: un
# tercero en los departamentos con costo de ventas. Se guarda solo la respuesta.
SECCIONES_COMENTARIO = ("opex", "costo", "overtime")
MAX_COMENTARIO = 4000


def comentarios(conn, dept: str, anio: int, mes: int) -> dict:
    out = {s: None for s in SECCIONES_COMENTARIO}
    for f in conn.execute(
            "SELECT seccion, texto, actualizado_por, actualizado_en FROM controles_fin_comentario "
            "WHERE dept = ? AND anio = ? AND mes = ?", (dept, anio, mes)):
        out[f["seccion"]] = {"texto": f["texto"], "por": f["actualizado_por"], "en": f["actualizado_en"]}
    return out


def guardar_comentario(conn, dept: str, anio: int, mes: int, seccion: str, texto: str, quien: str) -> None:
    if not dept.isalnum() or seccion not in SECCIONES_COMENTARIO or not 1 <= int(mes) <= 12 or not 2000 <= int(anio) <= 2100:
        raise ValueError("Departamento, mes o apartado inválido.")
    texto = (texto or "").strip()[:MAX_COMENTARIO]
    if not texto:
        conn.execute("DELETE FROM controles_fin_comentario WHERE dept = ? AND anio = ? AND mes = ? AND seccion = ?",
                     (dept, anio, mes, seccion))
    else:
        conn.execute(
            "INSERT OR REPLACE INTO controles_fin_comentario (dept, anio, mes, seccion, texto, actualizado_por, actualizado_en) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (dept, anio, mes, seccion, texto, quien, reloj.ahora().isoformat(timespec="seconds")))
    conn.commit()


def _nivel(gastado: float, tope: float, umbral: float) -> str:
    """El mismo semáforo de FinPlan (engine/control_budget.nivel)."""
    if gastado <= 0.005:
        return "ok"
    if tope <= 0.005:
        return "rojo" if gastado >= 100.0 else "ok"
    r = gastado / tope
    return "rojo" if r > 1.0 + 1e-9 else "amarillo" if r >= umbral else "ok"


def _sin_ocultas(dep: dict, ocultas: set[str], anio: int, reales: set[int], umbral: float) -> dict:
    """Los totales de un departamento del Resumen sin sus cuentas desmarcadas.

    FinPlan suma todas las cuentas; acá se le restan las desmarcadas, cuenta por
    cuenta, con el detalle del departamento (el mismo que pide el Checkbook).
    """
    det = finplan(f"/control-budget-servicio/{anio}/dept/{dep['dept']}/")
    dep = {**dep, "presupuesto": list(dep["presupuesto"]), "permitido": list(dep["permitido"]),
           "gastado": list(dep["gastado"]),
           "costo": ({**dep["costo"], **{k: list(dep["costo"][k]) for k in ("presupuesto", "permitido", "gastado")}}
                     if dep.get("costo") else None)}
    for c in det.get("cuentas") or []:
        cta = str(c.get("cuenta", ""))
        if cta not in ocultas:
            continue
        caja = dep if cta[:1] == CLASE_OPEX else dep["costo"] if cta[:1] == CLASE_COSTO else None
        if caja is None:
            continue
        for k in ("presupuesto", "permitido", "gastado"):
            caja[k] = [a - (b or 0) for a, b in zip(caja[k], c.get(k) or [0] * 12)]
    for caja in (dep, dep["costo"]):
        if caja:
            caja["nivel"] = [_nivel(caja["gastado"][i], caja["permitido"][i], umbral) if (i + 1) in reales
                             else "" for i in range(12)]
    if dep["costo"] and not any(abs(v) > 0.005 for k in ("presupuesto", "gastado") for v in dep["costo"][k]):
        dep["costo"] = None
    return dep


# ───────────────────────────── el Budget (FinPlan) ─────────────────────────────
def resumen(conn, user: dict, anio: int) -> dict:
    r = dict(finplan(f"/control-budget-servicio/{anio}/"))
    areas = areas_de(conn, user)
    if areas is not None:
        r["departamentos"] = [d for d in r.get("departamentos", []) if d["dept"] in areas]
        # La gente que SDG no pudo ubicar en un departamento es asunto de quien administra.
        r["sdg"] = {**(r.get("sdg") or {}), "sin_departamento": []}
    ocultas = cuentas_ocultas(conn)
    if ocultas:
        reales, umbral = set(r.get("meses_reales") or []), float(r.get("umbral") or 0.9)
        r["departamentos"] = [_sin_ocultas(d, ocultas[d["dept"]], anio, reales, umbral) if ocultas.get(d["dept"]) else d
                              for d in r.get("departamentos", [])]
    r["es_admin"] = areas is None
    r["mis_areas"] = areas
    return r


def detalle(anio: int, dept: str, ver_nombres: bool = False, ocultas: set[str] | None = None,
            ver_ocultas: bool = False) -> dict:
    """Un departamento. Quien administra ve los nombres; un gerente, solo el puesto.

    LO PIDIÓ EL OWNER (2026-12-11): «para los gerentes, solo poner posición». Los
    nombres se quitan acá, en el servidor: si se escondieran en la pantalla, igual
    viajarían al navegador del gerente.
    """
    d = dict(finplan(f"/control-budget-servicio/{anio}/dept/{dept}/"))
    # La plata que el gerente controla: OPEX (7xxx) y su costo de ventas (5xxx), cada
    # uno en su sección. La planilla se mira por headcount y no viaja a esta pantalla.
    # Owner, 2026-12-11: «ellos deben preocuparse solo por OPEX, y en la nómina solo
    # deben ver el headcount»; 2026-12-12: «en Cafetería hay que meter el costo de
    # alimentos, en Transporte y Tours hay que meter el costo».
    d["cuentas"] = [c for c in d.get("cuentas") or [] if str(c.get("cuenta", ""))[:1] in CLASES_CONTROLABLES]
    # Las desmarcadas no viajan al gerente; a quien administra le llegan aparte, para
    # que pueda volver a marcarlas. Lo demás de la pantalla suma solo `cuentas`.
    ocultas = ocultas or set()
    d["cuentas_ocultas"] = [c for c in d["cuentas"] if str(c.get("cuenta")) in ocultas] if ver_ocultas else []
    d["cuentas"] = [c for c in d["cuentas"] if str(c.get("cuenta")) not in ocultas]
    if dept in DEPTOS_COMIDA_PERSONAL:
        d["plantilla_hotel"] = plantilla_hotel(anio)
    d["noches_reales"], d["noches_fuente"], d["noches_dias"] = noches_reales(anio, (d.get("ocupacion") or {}).get("real"))
    for m in d.get("meses_forecast") or []:   # un mes abierto: gasto y noches del Forecast
        if d["noches_fuente"][m - 1] == "actual":
            d["noches_fuente"][m - 1] = "forecast"
    return d if ver_nombres else sin_nombres(d)


# ───────────────────────── costo de comida por empleado ─────────────────────────
# Owner, 2026-12-15: «indicadores: costo de food por empleado Budget, Forecast y
# Actual, ya sea FTE o headcount… YTD Budget, YTD Forecast y el mes». La cafetería
# da de comer a todo el hotel: se divide entre la gente del HOTEL, no la del depto.
DEPTOS_COMIDA_PERSONAL = {"0220"}


def plantilla_hotel(anio: int) -> dict:
    """La gente del hotel por mes, para el costo por empleado. Solo totales, sin nombres.

    * fte_budget: FTE del Budget (posiciones de FinPlan), por mes.
    * fte_real: FTE real que se carga en FinPlan (Payroll → FTE real por departamento);
      None el mes que no se cargó. Medido el 15-dic-2026: vacío en todos los meses, y
      el ACTUAL y los Forecast no traen FTE por posición.
    * sdg_activos: la gente activa hoy en SDG (todo el hotel). Es de HOY: para un mes
      sin FTE real sirve de aproximación, y la pantalla lo dice.
    """
    r = finplan(f"/control-budget-servicio/{anio}/")
    deps = r.get("departamentos") or []
    fte_b = [round(sum((d.get("headcount_presupuesto") or [0] * 12)[i] or 0 for d in deps), 2) for i in range(12)]
    fte_r: list[float | None] = []
    for i in range(12):
        vs = [(d.get("headcount_real") or [None] * 12)[i] for d in deps]
        vs = [v for v in vs if v is not None]
        fte_r.append(round(sum(vs), 2) if vs and sum(vs) > 0 else None)
    sdg = r.get("sdg") or {}
    activos = (sum(d.get("personas_sdg") or 0 for d in deps) + len(sdg.get("sin_departamento") or [])
               if sdg.get("conectado") else None)
    return {"fte_budget": fte_b, "fte_real": fte_r, "sdg_activos": activos}


def gasto_de_cuenta(anio: int, dept: str, cuenta: str, desde: int, hasta: int) -> dict:
    """Lo que se compró en una cuenta OPEX o de costo: por proveedor y línea por línea, del mayor.

    Owner, 2026-12-12: «que yo pueda darle click a la cuenta y me baje hasta el
    detalle… por vendor, factura y costo». Solo OPEX (7xxx) y costo de ventas (5xxx),
    las únicas que esta pantalla muestra. El mes o el acumulado del año: el mayor se sube por mes y
    la respuesta dice qué meses lo tienen.
    """
    if not (cuenta.isdigit() and cuenta[:1] in CLASES_CONTROLABLES):
        raise ValueError("Solo cuentas OPEX (7xxx) o de costo de ventas (5xxx).")
    # Hasta 3.000 líneas (el tope de FinPlan): el total por artículo necesita todas.
    g = dict(finplan(f"/control-budget-servicio/{anio}/dept/{dept}/cuenta/{cuenta}/?desde={desde}&hasta={hasta}&limite=3000"))
    if g.get("filas"):
        g["articulos"] = por_articulo(g["filas"], cuenta)
        g["sugerencias"] = resumen_sugerencias(g["articulos"])
    return g


# ───────────────────────── qué se compró: por artículo y sugerencias ─────────────────────────
# Owner, 2026-12-15: en la cuenta de costo de la cafetería, «diferentes vistas para
# analizar: total por proveedor, total por artículo… y que sugiera qué productos
# probablemente están mal reclasificados, o que quizás sean para huéspedes».
# Son REGLAS por palabra del artículo del mayor (sin IA, sin costo): una sugerencia
# para revisar, no una corrección. Armadas con las 1.476 líneas de 5420 de 2026.
import unicodedata

_NO_COMIDA = (
    # (palabras, a qué cuenta iría, por qué)
    (("LAVAPLATOS", "AXION", "JABON", "DETERGEN", "FIBRA", "SCOTCH", "ALAMBRINA", "WHITE C",
      "CLORO", "DESINFECT", "BALDE", "GUANTE", "PANO", "MICROFIBRA", "PLANCHITA DE LAVAR", "ESPONJA"),
     "7065", "Cleaning Supplies", "artículo de limpieza"),
    (("TOALLA", "PAPEL ALUMINIO", "PLASTICO", "BOLSA", "VASO", "FILTRO", "SERVILLETA", "CREMERA",
      "RECIP", "DESECHABLE"),
     "7460", "Paper and Plastics", "papel o desechable"),
    (("ENCENDEDOR", "GILLETTE", "MEDIA 2GOOD", "KITTY", "PILAS", "BATERIA"),
     "7400", "Operating Supplies", "no es comida"),
)
_HUESPEDES = (
    (("FILET", "CONGRIO", "PARGO", "CAMARON", "LANGOSTA", "PULPO", "SALMON", "MARISCO", "LOMITO",
      "TENDERLOIN", "RIB EYE", "SOLOMO"), "proteína de menú (pescado o corte fino)"),
    (("REF ", "COCA COLA", "FANTA", "FRESCA", "CANADA DRY", "GINGER", "BEB ", "AGUA CRISTAL",
      "DEL VALLE", "MAXX"), "bebida individual"),
    (("SNACK", "GALLETA", "POZUELO", "BOKITAS", "QUEQUE", "WAFER", "YEMAS"), "snack o galleta"),
    (("YOGURT", "YOGUSRT", "CHIA", "CAPUCCINO", "CAPUCHINO", "CHEDDAR"), "producto de desayuno o de bar"),
)
# Las cuentas de comida del personal: ahí se busca lo que parece de huéspedes.
CUENTAS_COMIDA_PERSONAL = {"5420"}


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", (t or "").upper())
    return " ".join("".join(ch for ch in t if not unicodedata.combining(ch)).split())


def sugerencia(articulo: str, cuenta: str) -> dict | None:
    """{tipo, motivo, cuenta_sugerida?} o None. Solo en costo de comida (54xx)."""
    if not str(cuenta).startswith("54"):
        return None
    a = _norm(articulo)
    if not a:
        return None
    if a.startswith("R.MANUAL") or a.startswith("R MANUAL"):
        return {"tipo": "ajuste", "motivo": "asiento manual de ajuste, no una compra"}
    for palabras, cta, nombre, motivo in _NO_COMIDA:
        if any(p in a for p in palabras):
            return {"tipo": "reclasificar", "motivo": motivo, "cuenta_sugerida": cta, "cuenta_nombre": nombre}
    if str(cuenta) in CUENTAS_COMIDA_PERSONAL and "STAFF" not in a:
        for palabras, motivo in _HUESPEDES:
            if any(p in a for p in palabras):
                return {"tipo": "huespedes", "motivo": motivo}
    return None


def por_articulo(filas: list[dict], cuenta: str) -> list[dict]:
    """Total por artículo, de mayor a menor (owner, 2026-12-15)."""
    out: dict[str, dict] = {}
    for f in filas:
        k = _norm(f.get("articulo") or "") or "(SIN ARTÍCULO)"
        a = out.setdefault(k, {"articulo": k, "lineas": 0, "total": 0.0, "proveedores": set()})
        a["lineas"] += 1
        a["total"] += float(f.get("monto") or 0)
        if f.get("proveedor"):
            a["proveedores"].add(f["proveedor"].strip())
    return [{**a, "total": round(a["total"], 2), "proveedores": sorted(a["proveedores"]),
             "sugerencia": sugerencia(a["articulo"], cuenta)}
            for a in sorted(out.values(), key=lambda x: -x["total"])]


def resumen_sugerencias(articulos: list[dict]) -> list[dict]:
    """Las sugerencias agrupadas (reclasificar a una cuenta / para huéspedes / ajuste), de mayor a menor."""
    grupos: dict[tuple, dict] = {}
    for a in articulos:
        sg = a.get("sugerencia")
        if not sg:
            continue
        k = (sg["tipo"], sg.get("cuenta_sugerida") or sg["motivo"])
        g = grupos.setdefault(k, {**sg, "total": 0.0, "articulos": []})
        g["total"] += a["total"]
        g["articulos"].append({"articulo": a["articulo"], "total": a["total"]})
    return sorted(({**g, "total": round(g["total"], 2)} for g in grupos.values()), key=lambda g: -abs(g["total"]))


def noches_reales(anio: int, de_finplan: list | None) -> tuple[list, list, list]:
    """Noches ocupadas reales por mes, para el costo por noche ocupada.

    Owner, 2026-12-12: «rooms… costo por habitación ocupada». Manda la del ACTUAL de
    FinPlan; donde no hay (el Pre-Cierre no trae noches), las del Daily Report, solo
    de los días que YA PASARON: así un mes a medias compara el gasto de esos días
    contra las noches de esos mismos días. (noches, fuente, días contados) por mes.
    """
    noches = [None] * 12
    fuente = [""] * 12
    dias = [0] * 12
    for i, v in enumerate(de_finplan or []):
        if v:
            noches[i], fuente[i], dias[i] = float(v), "actual", calendar.monthrange(anio, i + 1)[1]
    if not DAILYOPS_URL:
        return noches, fuente, dias
    try:
        heat = dailyops(f"/ontb/heatmap?year={anio}")
    except Exception:   # noqa: BLE001 — sin Daily Report queda lo de FinPlan
        return noches, fuente, dias
    hoy = reloj.hoy()
    for m in heat.get("months", []):
        i = int(m["month"]) - 1
        if not 0 <= i < 12 or noches[i] is not None:
            continue
        pasados = [d for d in m.get("days", []) if date(anio, i + 1, int(d["day"])) < hoy]
        if pasados:
            noches[i] = float(sum(d.get("sold") or 0 for d in pasados))
            fuente[i], dias[i] = "daily", len(pasados)
    return noches, fuente, dias


CLASE_OPEX = "7"
CLASE_COSTO = "5"
CLASES_CONTROLABLES = (CLASE_COSTO, CLASE_OPEX)


_NOMBRES = ("nombre", "apellidos")


def sin_nombres(d: dict) -> dict:
    """El mismo detalle, sin el nombre de ninguna persona: queda el puesto."""
    def limpio(p: dict) -> dict:
        return {k: v for k, v in p.items() if k not in _NOMBRES}
    r = dict(d)
    r["posiciones"] = [limpio(p) for p in d.get("posiciones") or []]
    r["cambios"] = [None if c is None else {**c, "salen": [limpio(p) for p in c.get("salen") or []],
                                            "entran": [limpio(p) for p in c.get("entran") or []]}
                    for c in d.get("cambios") or []]
    r["personas_sdg"] = [limpio(p) for p in d.get("personas_sdg") or []]
    r["exceso_sdg"] = [None if e is None else {**e, "candidatos": [limpio(p) for p in e.get("candidatos") or []]}
                       for e in d.get("exceso_sdg") or []]
    r["ver_nombres"] = False
    return r


# ───────────────────────────── labour schedule ─────────────────────────────
def horario(conn, anio: int, dept: str, desde: str, hasta: str, ver_nombres: bool = False) -> dict:
    """El horario del departamento (turnos de SDG, vía FinPlan) con la ocupación de cada día.

    Owner, 2026-12-12: «un tab por departamento del labour schedule… a la par de
    headcount; los horarios del personal están en el app de SDG». Las habitaciones
    ocupadas salen de las reservas de este sistema, para las horas por habitación.
    Sin nombres para quien no administra (queda el puesto), igual que el headcount.
    """
    import ocupacion
    d0, d1 = date.fromisoformat(desde), date.fromisoformat(hasta)
    if d1 < d0 or (d1 - d0).days > 62:
        raise ValueError("Rango de fechas inválido (máximo 62 días).")
    r = dict(finplan(f"/control-budget-servicio/{anio}/dept/{dept}/horario/?desde={desde}&hasta={hasta}"))
    occ, _ = ocupacion.por_dia(conn, desde, hasta)
    por_fecha = {f["fecha"]: f for f in occ}
    for x in r.get("por_dia") or []:
        o = por_fecha.get(x["fecha"]) or {}
        x["ocupadas"] = o.get("habitaciones", 0)
        x["huespedes"] = o.get("pax", 0)
    if not ver_nombres:
        r["personas"] = [{k: v for k, v in p.items() if k not in _NOMBRES} for p in r.get("personas") or []]
    r["ver_nombres"] = ver_nombres
    return r


# ───────────────────────────── por semana (Weekly Report) ─────────────────────────────
def semanas(anio: int) -> dict:
    """Las semanas del Weekly Report, con las noches del Budget contra las en libros.

    Las semanas son las del calendario del Daily-Ops (Tab 6.10). Por día: el Budget
    mensual de noches repartido parejo entre los días del mes, y las noches vendidas del
    corte de OTB vigente (el mismo del heatmap 8.3). El «ritmo» de la semana es en
    libros ÷ Budget; la pantalla lo aplica a la parte variable del gasto.
    """
    cal = dailyops("/master-data/week-calendar", 3600)
    heat = dailyops(f"/ontb/heatmap?year={anio}")
    por_dia: dict[date, dict] = {}
    for m in heat.get("months", []):
        mo = m["month"]
        nd = calendar.monthrange(anio, mo)[1]
        for d in m.get("days", []):
            por_dia[date(anio, mo, d["day"])] = {
                "budget": (m.get("budget_noches") or 0) / nd,
                "otb": d.get("sold") or 0, "avail": d.get("avail") or 0}
    hoy = reloj.hoy()
    out = []
    for w in sorted(cal, key=lambda x: x["week_start"]):
        ini, fin = date.fromisoformat(w["week_start"]), date.fromisoformat(w["week_end"])
        dias = [d for d in por_dia if ini <= d <= fin]
        if not dias:
            continue
        bud = sum(por_dia[d]["budget"] for d in dias)
        otb = sum(por_dia[d]["otb"] for d in dias)
        avail = sum(por_dia[d]["avail"] for d in dias)
        por_mes: dict[int, int] = {}
        for d in dias:
            por_mes[d.month] = por_mes.get(d.month, 0) + 1
        out.append({
            "semana": int(w["week_num"]), "etiqueta": (w.get("week_label") or "").split(" | ")[0],
            "desde": ini.isoformat(), "hasta": fin.isoformat(), "dias_por_mes": por_mes,
            "noches_budget": round(bud, 1), "noches_otb": round(otb, 1),
            "ocupacion_budget": round(bud / avail, 4) if avail else None,
            "ocupacion_otb": round(otb / avail, 4) if avail else None,
            "ritmo": round(otb / bud, 3) if bud > 0 else None,
            "factor": round(max(0.0, min(1.5, otb / bud)), 3) if bud > 0 else 1.0,
            "estado": "pasada" if fin < hoy else "en_curso" if ini <= hoy else "futura",
        })
    return {"anio": anio, "corte_otb": heat.get("snapshot_date"), "semanas": out}


# ───────────────────────────── food cost y beverage cost ─────────────────────────────
def _dia_dailyops(conn, d: date, preguntar: bool = True) -> dict:
    """Lo que el Daily Report dice de un día: ingreso de A&B y habitaciones comp.

    Se guarda en `controles_fin_ingreso_dia`. Un día cargado y con más de tres días de
    viejo ya no cambia: se usa lo guardado. Los recientes se vuelven a pedir si lo
    guardado tiene más de diez minutos. Con `leido_en` vacío (el botón Actualizar) se
    vuelve a pedir aunque sea viejo. `preguntar=False`: el Daily está caído, solo lo guardado.
    """
    k = d.isoformat()
    g = conn.execute("SELECT *, (julianday('now') - julianday(leido_en)) * 1440 AS minutos "
                     "FROM controles_fin_ingreso_dia WHERE fecha = ?", (k,)).fetchone()
    viejo = d < reloj.hoy() - timedelta(days=3)
    if g and ((g["cargado"] and viejo and g["leido_en"]) or (g["minutos"] is not None and g["minutos"] < 10)):
        return _fila_ingreso(g)
    if not DAILYOPS_URL:
        return {"cargado": False, "error": True}
    if not preguntar:
        return {**_fila_ingreso(g), "error": True} if g else {"cargado": False, "error": True}
    try:
        r = _pedir(f"{DAILYOPS_URL}/revenue/{k}", timeout=60)
    except FuenteError:
        return {**_fila_ingreso(g), "error": True} if g else {"cargado": False, "error": True}
    fb = (r.get("fb_detail") or {}).get("today") or {}
    comps = r.get("room_categories_comps") or {}
    cent = lambda v: round(float(v or 0) * 100)
    conn.execute(
        "INSERT INTO controles_fin_ingreso_dia (fecha, ingreso_food, ingreso_bev, ingreso_misc, comps_hab, comps_pax, cargado, leido_en) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, datetime('now')) ON CONFLICT(fecha) DO UPDATE SET "
        "ingreso_food = excluded.ingreso_food, ingreso_bev = excluded.ingreso_bev, ingreso_misc = excluded.ingreso_misc, "
        "comps_hab = excluded.comps_hab, comps_pax = excluded.comps_pax, cargado = excluded.cargado, leido_en = excluded.leido_en",
        (k, cent(fb.get("food")), cent(fb.get("beverage")), cent(fb.get("misc")),
         float(comps.get("stay_rooms") or 0), float(comps.get("stay_persons") or 0), 1 if r.get("today_loaded") else 0))
    conn.commit()
    return _fila_ingreso(conn.execute("SELECT * FROM controles_fin_ingreso_dia WHERE fecha = ?", (k,)).fetchone())


def _fila_ingreso(g) -> dict:
    return {"cargado": bool(g["cargado"]),
            "ingreso_food": (g["ingreso_food"] or 0) / 100, "ingreso_bev": (g["ingreso_bev"] or 0) / 100,
            "ingreso_misc": (g["ingreso_misc"] or 0) / 100,
            "comps_hab": g["comps_hab"] or 0, "comps_pax": g["comps_pax"] or 0}


def costos_ayb(conn, anio: int, mes: int) -> dict:
    """La plantilla del mes: por día, ingreso (del Daily Report) y costo (anotado acá)."""
    nd = calendar.monthrange(anio, mes)[1]
    dias = [date(anio, mes, i) for i in range(1, nd + 1)]
    hasta = min(dias[-1], reloj.hoy())
    con_dato = [d for d in dias if d <= hasta]
    # Uno por uno: el Daily-Ops arma el reporte entero por cada día y, pedido en
    # paralelo, se traba (medido 2026-12-11: 11 días en paralelo, 61 s; uno por uno,
    # 0,6 s cada uno). Los días viejos salen de lo guardado.
    # Dos fallas seguidas = está caído: no se espera hasta un minuto por cada día que falta.
    dop, fallas = {}, 0
    for d in con_dato:
        dop[d] = _dia_dailyops(conn, d, preguntar=fallas < 2)
        fallas = fallas + 1 if dop[d].get("error") else (fallas if fallas >= 2 else 0)
    guardados = {r["fecha"]: dict(r) for r in conn.execute(
        "SELECT fecha, costo_food, costo_bev, nota, actualizado_por, actualizado_en "
        "FROM controles_fin_costo_ayb WHERE fecha BETWEEN ? AND ?",
        (dias[0].isoformat(), dias[-1].isoformat()))}

    # El % acumulado se divide SOLO por el ingreso de los días que ya tienen el costo
    # anotado: si no, un mes con tres días sin anotar da un food cost más bajo del real.
    filas, acum = [], {"if": 0.0, "ib": 0.0, "cf": 0.0, "cb": 0.0, "if_c": 0.0, "ib_c": 0.0}
    for d in dias:
        k = d.isoformat()
        o = dop.get(d, {})
        g = guardados.get(k, {})
        cf = g.get("costo_food") / 100 if g.get("costo_food") is not None else None
        cb = g.get("costo_bev") / 100 if g.get("costo_bev") is not None else None
        i_f, i_b = o.get("ingreso_food", 0.0), o.get("ingreso_bev", 0.0)
        acum["if"] += i_f
        acum["ib"] += i_b
        acum["cf"] += cf or 0
        acum["cb"] += cb or 0
        if cf is not None:
            acum["if_c"] += i_f
        if cb is not None:
            acum["ib_c"] += i_b
        filas.append({
            "fecha": k, "futuro": d > hasta, "cargado": o.get("cargado", False),
            "ingreso_food": round(i_f, 2), "ingreso_bev": round(i_b, 2),
            "costo_food": cf, "costo_bev": cb,
            "pct_food": round(cf / i_f, 4) if cf is not None and i_f else None,
            "pct_bev": round(cb / i_b, 4) if cb is not None and i_b else None,
            "acum_ingreso_food": round(acum["if"], 2), "acum_ingreso_bev": round(acum["ib"], 2),
            "acum_costo_food": round(acum["cf"], 2), "acum_costo_bev": round(acum["cb"], 2),
            "acum_ingreso_food_con_costo": round(acum["if_c"], 2),
            "acum_ingreso_bev_con_costo": round(acum["ib_c"], 2),
            "acum_pct_food": round(acum["cf"] / acum["if_c"], 4) if acum["if_c"] else None,
            "acum_pct_bev": round(acum["cb"] / acum["ib_c"], 4) if acum["ib_c"] else None,
            "comps_hab": o.get("comps_hab", 0), "comps_pax": o.get("comps_pax", 0),
            "nota": g.get("nota") or "", "actualizado_por": g.get("actualizado_por"),
        })
    return {"anio": anio, "mes": mes, "dias": filas,
            "daily_ops_caido": any(v.get("error") for v in dop.values())}


def guardar_costo_ayb(conn, fecha: str, costo_food, costo_bev, nota: str, quien: str) -> None:
    date.fromisoformat(fecha)  # valida

    def centimos(v):
        if v is None or v == "":
            return None
        n = round(float(v) * 100)
        if n < 0:
            raise ValueError("El costo no puede ser negativo.")
        return n

    conn.execute(
        "INSERT INTO controles_fin_costo_ayb (fecha, costo_food, costo_bev, nota, actualizado_por, actualizado_en) "
        "VALUES (?, ?, ?, ?, ?, datetime('now')) ON CONFLICT(fecha) DO UPDATE SET "
        "costo_food = excluded.costo_food, costo_bev = excluded.costo_bev, nota = excluded.nota, "
        "actualizado_por = excluded.actualizado_por, actualizado_en = excluded.actualizado_en",
        (fecha, centimos(costo_food), centimos(costo_bev), (nota or "").strip()[:300], quien))
    conn.commit()


# ───────────────────────────── comps e in-house ─────────────────────────────
def comps_recientes(conn, dias: int = 3) -> list[dict]:
    """Los últimos días del Daily Report con habitaciones comp o in-house.

    LO PIDIÓ EL LODGE: «cuando haya comps o in-house, indicar a operaciones que por
    favor revisen bien los cargos para que posten bien, y recuerden que si toman
    alcohol debe pagarse por cada empleado o comp».
    """
    hoy = reloj.hoy()
    out = []
    for i in range(dias):
        d = hoy - timedelta(days=i)
        o = _dia_dailyops(conn, d)
        if o.get("cargado") and o.get("comps_hab", 0) > 0:
            out.append({"fecha": d.isoformat(), "habitaciones": o["comps_hab"], "pax": o["comps_pax"]})
    return out
