"""Consulta de solo lectura para TCRC_CHAT (el chat de finanzas de The Costa Rica Collection).

El chat necesita contestar preguntas de operación —¿cuántos entran por Drake?, ¿cuántos
hay en casa?, ¿cuánta gente va a cada tour?— y esta base es un SQLite dentro de este
servicio, así que no la puede leer directo como lee las bases Postgres de las otras apps.

Reglas de esta puerta:
- Solo LEE. Abre la base en modo solo lectura (mode=ro): aunque alguien cambie el código
  de abajo, SQLite rechaza cualquier escritura.
- No devuelve nombres de huéspedes, números de confirmación ni notas: conteos por día,
  punto y tour, y el detalle de entradas/salidas solo por NÚMERO DE HABITACIÓN (para
  cruzarlo con el estado de limpieza de Opera). El chat lo usan gerencia y finanzas.
- Se identifica con el secreto compartido TCRC_CHAT_TOKEN (encabezado X-Tcrc-Token). Sin
  esa variable la puerta queda apagada (404), igual que la sincronización y el portal.
- Rango máximo de 92 días por consulta.
"""
import datetime
import os
import secrets
import sqlite3

from fastapi import HTTPException

TOKEN = (os.environ.get("TCRC_CHAT_TOKEN") or "").strip()
MAX_DIAS = 92


def exigir_token(recibido):
    if not TOKEN:
        raise HTTPException(status_code=404, detail="No habilitado")
    if not recibido or not secrets.compare_digest(recibido.strip(), TOKEN):
        raise HTTPException(status_code=401, detail="Token inválido")


def _conexion_lectura():
    from init_db import DB_PATH
    ruta = os.path.abspath(DB_PATH).replace("\\", "/")
    conn = sqlite3.connect(f"file:{ruta}?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def _iso(ddmmyy):
    """'09-12-26' -> '2026-12-09'. Devuelve None si no tiene ese formato."""
    try:
        d, m, y = (ddmmyy or "").strip().split("-")
        return datetime.date(2000 + int(y), int(m), int(d)).isoformat()
    except (ValueError, AttributeError):
        return None


def _fecha(txt, nombre):
    try:
        return datetime.date.fromisoformat(txt)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"'{nombre}' debe ser AAAA-MM-DD")


def _linea(r, es_entrada, conn=None):
    """Una entrada o salida por habitación: número de cuarto, punto, pax, vuelo y hora del
    traslado (la MISMA regla de Transporte). Sin nombre ni número de reserva."""
    d = dict(r)
    try:
        import traslados as _tras
        # La hora que solo trae otra habitación del grupo: la misma que ve Transporte.
        if conn is not None:
            _tras.completar_hora_del_grupo(conn, [d], es_entrada)
        hora, origen = _tras.hora_de_traslado(d, es_entrada)
    except Exception:
        hora, origen = None, None
    return {
        "habitacion": d.get("room_no"),
        "punto": d.get("punto_entrada" if es_entrada else "punto_salida") or "Sin definir",
        "pax": (d.get("adl") or 0) + (d.get("chl") or 0),
        "vuelo": d.get("vuelo_entrada" if es_entrada else "vuelo_salida"),
        "hora_vuelo": d.get("hora_vuelo_entrada" if es_entrada else "hora_vuelo_salida"),
        "hora_traslado": hora, "origen_hora": origen,
    }


def movimiento(desde, hasta):
    d0, d1 = _fecha(desde, "desde"), _fecha(hasta, "hasta")
    if d1 < d0:
        d0, d1 = d1, d0
    if (d1 - d0).days + 1 > MAX_DIAS:
        raise HTTPException(status_code=400, detail=f"Máximo {MAX_DIAS} días por consulta")

    dias = {}
    d = d0
    while d <= d1:
        dias[d.isoformat()] = {
            "fecha": d.isoformat(),
            "entradas": {}, "salidas": {},
            "en_casa": {"habitaciones": 0, "adultos": 0, "ninos": 0, "pax": 0},
            "detalle_entradas": [], "detalle_salidas": [],
        }
        d += datetime.timedelta(days=1)

    conn = _conexion_lectura()
    try:
        # Se traen todas las reservas no canceladas y se filtran en Python: las fechas
        # están como texto 'DD-MM-YY' y así no hay que pelear con su orden en SQL. Son
        # unos pocos miles de filas como mucho.
        # Una estadía partida en dos reservas (noche adicional, cambio de cuarto) NO es una
        # salida y una entrada: se usa la MISMA regla que el dashboard y Transporte
        # (estadias.llegada_real / salida_real). Sin esto el 9-dic contaba la hab 26 como
        # llegada por Drake cuando había entrado el 8.
        import estadias as _est
        reservas = conn.execute(
            f"""SELECT *,
                       CASE WHEN {_est.llegada_real('reserva')} THEN 1 ELSE 0 END AS llega_de_verdad,
                       CASE WHEN {_est.salida_real('reserva')} THEN 1 ELSE 0 END AS sale_de_verdad
                FROM reserva WHERE res_status IS NULL OR res_status != 'CANCELADA'""").fetchall()

        sin_fecha = 0
        for r in reservas:
            llega, sale = _iso(r["arr_date"]), _iso(r["dep_date"])
            if not llega:
                sin_fecha += 1
                continue
            adl, chl = r["adl"] or 0, r["chl"] or 0
            hab = r["rooms"] or 1

            def sumar(caja):
                caja["habitaciones"] += hab
                caja["adultos"] += adl
                caja["ninos"] += chl
                caja["pax"] += adl + chl

            def caja_punto(grupo, punto):
                p = (punto or "").strip() or "Sin definir"
                return grupo.setdefault(p, {"habitaciones": 0, "adultos": 0, "ninos": 0, "pax": 0})

            if llega in dias and r["llega_de_verdad"]:
                sumar(caja_punto(dias[llega]["entradas"], r["punto_entrada"]))
                dias[llega]["detalle_entradas"].append(_linea(r, True, conn))
            if sale and sale in dias and r["sale_de_verdad"]:
                sumar(caja_punto(dias[sale]["salidas"], r["punto_salida"]))
                dias[sale]["detalle_salidas"].append(_linea(r, False, conn))
            # En casa la noche de ese día: llegó ese día o antes y se va después.
            # Los que se van ese día NO cuentan (misma regla que el dashboard).
            for f, info in dias.items():
                if llega <= f and (not sale or sale > f):
                    sumar(info["en_casa"])

        tours = conn.execute(
            """SELECT t.fecha, t.tour_codigo, COALESCE(c.nombre, t.tour_codigo) AS tour,
                      SUM(t.pax) AS pax, COUNT(DISTINCT t.conf_no) AS reservas,
                      COUNT(DISTINCT t.grupo_operativo) AS grupos
               FROM tour_asignado t
               LEFT JOIN tour_catalogo c ON c.codigo = t.tour_codigo
               LEFT JOIN reserva r ON r.conf_no = t.conf_no
               WHERE t.fecha BETWEEN ? AND ?
                 AND (r.res_status IS NULL OR r.res_status != 'CANCELADA')
               GROUP BY t.fecha, t.tour_codigo
               ORDER BY t.fecha, pax DESC""",
            (d0.isoformat(), d1.isoformat())).fetchall()
        for t in tours:
            if t["fecha"] in dias:
                dias[t["fecha"]].setdefault("tours", []).append({
                    "codigo": t["tour_codigo"], "tour": t["tour"], "pax": t["pax"] or 0,
                    "reservas": t["reservas"], "grupos": t["grupos"]})

        ultima = conn.execute("SELECT MAX(creado_en) FROM tour_asignado").fetchone()[0]
    finally:
        conn.close()

    total = {"entradas": {}, "salidas": {}}
    for info in dias.values():
        for tipo in ("entradas", "salidas"):
            for p, c in info[tipo].items():
                t = total[tipo].setdefault(p, {"habitaciones": 0, "adultos": 0, "ninos": 0, "pax": 0})
                for k in t:
                    t[k] += c[k]

    return {
        "fuente": "CWL OPS (cwl-ops.up.railway.app): Reservas, Transporte y Agenda de tours",
        "desde": d0.isoformat(), "hasta": d1.isoformat(),
        "reglas": ("Sin reservas canceladas. pax = adultos + niños. 'En casa' = huéspedes "
                   "que duermen esa noche (no cuenta a los que salen ese día). Una estadía partida "
                   "en dos reservas (noche adicional o cambio de cuarto) no cuenta como salida "
                   "ni entrada, igual que en Transporte y el dashboard. Puntos de "
                   "embarque: Sierpe (bote) o Drake (aeropuerto)."),
        "ultimo_cambio_agenda": ultima,
        "reservas_sin_fecha_valida": sin_fecha,
        "total": total,
        "dias": list(dias.values()),
    }
