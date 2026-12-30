"""El control de combustible: el inventario de diésel y gasolina del lodge.

Owner, 2026-12-30: «en el control financiero diseñemos un apartado llamado control de
combustible, en donde tome las solicitudes de transporte, mantenimiento y hacienda, haga
un control de inventario de combustible, en donde en este mismo apartado se harán las
salidas a los distintos departamentos (botes, planta eléctrica, vehículos), y una vez
hecha la salida refleje el inventario real disponible». Y después: un saldo en Hacienda
y otro en el Lodge, confirmar al ingresar, el detalle por bote y vehículo, y «las
salidas las registra una sola persona encargada».

LAS PIEZAS
  · Las boletas de las tres áreas (combustible.py) son las SOLICITUDES. Una solicitud no
    es combustible en bodega: entra al inventario cuando el encargado confirma que llegó,
    con los galones que llegaron de verdad y en el lugar donde quedó.
  · Todo lo demás es un LIBRO DE MOVIMIENTOS (comb_mov): entradas, salidas, traslados
    entre Hacienda y el Lodge, y ajustes por conteo físico. El saldo no se guarda: se
    suma del libro, así que no puede quedar desacordado con lo que pasó.
  · EL CONTEO FÍSICO es lo que hace que el saldo sea el real. Lo calculado siempre se
    desvía —un derrame, una medición a ojo, una boleta que nadie registró—, y sin una
    forma de corregirlo a los tres meses nadie le cree al número. El conteo no borra la
    diferencia: la deja anotada como ajuste.
  · UNA SOLA PERSONA registra movimientos. La nombra quien administra; los demás con
    el permiso «Control de combustible» miran.
  · EL PERMISO ES PROPIO ('combustible'), no el de Controles financieros: quien lleva la
    bodega de combustible ve esa pestaña y nada del Budget ni del OPEX.

Diésel y gasolina son dos inventarios: no se suman nunca entre sí.
"""
import datetime

import combustible as cb
import reloj

LUGARES = {"hacienda": "Hacienda (Sierpe)", "lodge": "Lodge"}
COMBUSTIBLES = {"diesel": "Diésel", "gasolina": "Gasolina"}
# Los destinos de una salida. Botes y vehículos llevan además la UNIDAD —cuál bote, cuál
# vehículo—, que es lo que deja saber cuánto gasta cada uno y no solo «botes».
DESTINOS = {"botes": "Botes", "planta": "Planta eléctrica",
            "vehiculos": "Vehículos", "otros": "Otros"}
CON_UNIDAD = ("botes", "vehiculos")
TIPOS = {"entrada": "Entrada", "salida": "Salida", "traslado": "Traslado",
         "ajuste": "Conteo físico"}

META_ENCARGADO = "combustible_encargado"
_TOLERANCIA = 1e-6


class MovimientoInvalido(Exception):
    """Lo que llegó no se puede registrar."""


class FaltaConfirmar(Exception):
    """Sale más de lo que hay. No se bloquea —un bote que tiene que salir no se queda
    en el muelle porque alguien olvidó registrar una entrada—, pero se pregunta antes."""

    def __init__(self, saldo, pedido, lugar, combustible):
        self.saldo, self.pedido = saldo, pedido
        super().__init__(
            f"En {LUGARES[lugar]} hay {_gal(saldo)} de {COMBUSTIBLES[combustible].lower()} "
            f"según el control, y salen {_gal(pedido)}. ¿Registrarlo igual? El saldo "
            f"quedará en negativo hasta que se registre la entrada que falta o se haga "
            f"un conteo físico.")


def _gal(v):
    n = round(float(v or 0), 2)
    return f"{n:g} gls"


def _texto(v):
    return " ".join(str(v or "").split())


def combustible_de(producto):
    """Qué combustible es un renglón de boleta: 'diesel', 'gasolina' o None.

    None quiere decir que no es combustible —un aceite escrito a mano en la boleta de
    Transporte—, y entonces no entra a ninguno de los dos inventarios.
    """
    for tipo in ("diesel", "gasolina"):
        if cb.es_del_tipo(producto, tipo):
            return tipo
    return None


def _fecha(valor):
    texto = _texto(valor)
    if not texto:
        return reloj.hoy().isoformat()
    try:
        f = datetime.date.fromisoformat(texto[:10])
    except ValueError:
        raise MovimientoInvalido(f"La fecha «{texto}» no se entiende.")
    if f > reloj.hoy():
        raise MovimientoInvalido("No se registra un movimiento de un día que todavía no pasó.")
    return f.isoformat()


def _galones(valor, que="los galones", permitir_cero=False):
    if valor in (None, ""):
        raise MovimientoInvalido(f"Faltan {que}.")
    try:
        n = float(str(valor).replace(",", ".").strip())
    except ValueError:
        raise MovimientoInvalido(f"{que.capitalize()}: «{valor}» no es un número.")
    if n < 0 or (n == 0 and not permitir_cero):
        raise MovimientoInvalido(f"{que.capitalize()} tienen que ser más que cero.")
    return round(n, 3)


def _lugar(valor, que="El lugar"):
    clave = _texto(valor).lower()
    if clave not in LUGARES:
        raise MovimientoInvalido(f"{que} tiene que ser Hacienda o el Lodge.")
    return clave


def _combustible(valor):
    clave = _texto(valor).lower().replace("é", "e")
    if clave not in COMBUSTIBLES:
        raise MovimientoInvalido("El combustible tiene que ser diésel o gasolina.")
    return clave


# ───────────────────────────── el encargado ─────────────────────────────

def encargado(conn):
    """Quién registra los movimientos, o None si todavía no hay nadie nombrado."""
    fila = conn.execute("SELECT valor FROM sistema_meta WHERE clave = ?",
                        (META_ENCARGADO,)).fetchone()
    if not fila or not fila["valor"]:
        return None
    u = conn.execute("SELECT id, username, nombre_completo, activo FROM usuario "
                     "WHERE id = ?", (fila["valor"],)).fetchone()
    if not u:
        return None
    return {"id": u["id"], "username": u["username"], "nombre": u["nombre_completo"],
            "activo": bool(u["activo"])}


PERMISO = "combustible"


def puede_mirar(user):
    """Si el usuario abre el apartado: con el permiso propio (owner, 2026-12-30: «un
    permiso solo para esta pestaña») o porque administra, que es quien nombra al
    encargado y no puede quedarse sin ver a quién nombra."""
    import auth
    return auth.puede(user, PERMISO) or auth.puede(user, "usuarios", escribir=True)


def candidatos(conn):
    """Quiénes pueden ser encargados: activos y con el permiso de combustible en
    «modificar».

    SOLO ELLOS: nombrar a alguien que no puede abrir la pestaña, o que la tiene solo para
    mirar, dejaría el inventario sin nadie que pueda registrar nada, sin ningún aviso.
    """
    import auth
    salida = []
    for u in conn.execute("SELECT id, username, nombre_completo, permisos_json FROM usuario "
                          "WHERE COALESCE(activo, 1) = 1 ORDER BY nombre_completo"):
        if auth.puede(dict(u), PERMISO, escribir=True):
            salida.append({"id": u["id"], "username": u["username"],
                           "nombre": u["nombre_completo"]})
    return salida


def fijar_encargado(conn, usuario_id):
    """Nombra al encargado. Uno solo: nombrar a otro reemplaza al anterior."""
    if usuario_id in (None, "", 0, "0"):
        conn.execute("DELETE FROM sistema_meta WHERE clave = ?", (META_ENCARGADO,))
        conn.commit()
        return None
    try:
        uid = int(usuario_id)
    except (TypeError, ValueError):
        raise MovimientoInvalido("Ese usuario no existe.")
    if uid not in {c["id"] for c in candidatos(conn)}:
        raise MovimientoInvalido(
            "Ese usuario no puede ser encargado: tiene que estar activo y tener el permiso "
            "«Control de combustible» en modificar (se da en Usuarios).")
    conn.execute("INSERT INTO sistema_meta (clave, valor) VALUES (?, ?) "
                 "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                 (META_ENCARGADO, str(uid)))
    conn.commit()
    return encargado(conn)


def es_encargado(conn, user):
    """El nombrado, activo y con el permiso todavía en «modificar». Quitarle el permiso
    en Usuarios le quita también el registrar, sin tener que acordarse de venir acá."""
    import auth
    e = encargado(conn)
    return bool(e and e["activo"] and user and user.get("id") == e["id"]
                and auth.puede(user, PERMISO, escribir=True))


# ───────────────────────────── los saldos ─────────────────────────────

def saldos(conn, hasta=None):
    """Lo que hay en cada lugar de cada combustible, sumado del libro.

    Con `hasta`, lo que había al cierre de ese día: es contra lo que se compara un conteo
    físico fechado en el pasado.
    """
    s = {l: {c: 0.0 for c in COMBUSTIBLES} for l in LUGARES}
    sql = "SELECT tipo, combustible, galones, lugar, lugar_destino FROM comb_mov"
    params = []
    if hasta:
        sql += " WHERE fecha <= ?"
        params.append(hasta)
    for m in conn.execute(sql, params):
        if m["lugar"] not in s or m["combustible"] not in COMBUSTIBLES:
            continue
        g = float(m["galones"] or 0)
        if m["tipo"] in ("entrada", "ajuste"):
            s[m["lugar"]][m["combustible"]] += g
        elif m["tipo"] == "salida":
            s[m["lugar"]][m["combustible"]] -= g
        elif m["tipo"] == "traslado":
            s[m["lugar"]][m["combustible"]] -= g
            if m["lugar_destino"] in s:
                s[m["lugar_destino"]][m["combustible"]] += g
    return {l: {c: round(v, 2) for c, v in d.items()} for l, d in s.items()}


def ultimos_conteos(conn):
    """El último conteo físico de cada lugar y combustible: cuánto hace que el saldo se
    comparó con la realidad."""
    salida = {}
    for r in conn.execute(
            "SELECT lugar, combustible, MAX(fecha) AS fecha FROM comb_mov "
            "WHERE tipo = 'ajuste' GROUP BY lugar, combustible"):
        salida.setdefault(r["lugar"], {})[r["combustible"]] = r["fecha"]
    return salida


# ───────────────────────────── las solicitudes ─────────────────────────────

def _lineas(conn, boleta_id):
    """Los renglones de una boleta, con su combustible y sus galones pedidos."""
    salida = []
    for l in conn.execute("SELECT id, producto, cantidad FROM comb_linea "
                          "WHERE boleta_id = ? ORDER BY orden, id", (boleta_id,)):
        por_unidad = cb.galones_por_unidad(l["producto"])
        salida.append({
            "id": l["id"], "producto": l["producto"], "cantidad": l["cantidad"],
            "combustible": combustible_de(l["producto"]),
            "galones": (round(l["cantidad"] * por_unidad, 2)
                        if por_unidad is not None else None),
        })
    return salida


def pendientes(conn):
    """Las boletas que todavía no entraron al inventario, de las tres áreas."""
    filas = conn.execute(
        """SELECT b.* FROM comb_boleta b
            WHERE NOT EXISTS (SELECT 1 FROM comb_recepcion r WHERE r.boleta_id = b.id)
            ORDER BY b.fecha, b.area, b.numero""").fetchall()
    salida = []
    for b in filas:
        d = dict(b)
        d["area_nombre"] = cb.AREAS.get(d["area"], {}).get("nombre", d["area"])
        d["lineas"] = _lineas(conn, d["id"])
        salida.append(d)
    return salida


def recibir(conn, boleta_id, datos, usuario=None):
    """La boleta llegó: entra al inventario en `lugar`, con los galones que llegaron.

    `datos["galones"]` es {id del renglón: galones recibidos}. Si un renglón no viene, se
    toma lo pedido —el caso normal es que llegó lo que se pidió—; un renglón SIN MEDIDA
    en el nombre no tiene «lo pedido» en galones, así que hay que escribirlo. Un cero es
    «de esto no llegó nada» y no deja movimiento.
    """
    b = conn.execute("SELECT * FROM comb_boleta WHERE id = ?", (boleta_id,)).fetchone()
    if not b:
        raise MovimientoInvalido("Esa boleta no existe.")
    if conn.execute("SELECT 1 FROM comb_recepcion WHERE boleta_id = ?",
                    (boleta_id,)).fetchone():
        raise MovimientoInvalido(f"La boleta {b['numero']} ya se cerró en el control.")
    lugar = _lugar(datos.get("lugar"), "Donde quedó el combustible")
    fecha = _fecha(datos.get("fecha"))
    recibidos = {str(k): v for k, v in (datos.get("galones") or {}).items()}

    entradas = []
    for l in _lineas(conn, boleta_id):
        if not l["combustible"]:
            continue
        bruto = recibidos.get(str(l["id"]))
        if bruto in (None, ""):
            if l["galones"] is None:
                raise MovimientoInvalido(
                    f"«{l['producto']}» no dice de cuántos galones es: escribí cuántos "
                    f"galones llegaron.")
            gal = l["galones"]
        else:
            gal = _galones(bruto, f"los galones de «{l['producto']}»", permitir_cero=True)
        if gal > 0:
            entradas.append((l, gal))

    conn.execute("INSERT INTO comb_recepcion (boleta_id, estado, lugar, fecha, por, nota) "
                 "VALUES (?, 'recibida', ?, ?, ?, ?)",
                 (boleta_id, lugar, fecha, usuario, _texto(datos.get("nota")) or None))
    for l, gal in entradas:
        conn.execute(
            "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, boleta_id, "
            "producto, creado_por) VALUES (?, 'entrada', ?, ?, ?, ?, ?, ?)",
            (fecha, l["combustible"], gal, lugar, boleta_id, l["producto"], usuario))
    conn.commit()
    return {"boleta": b["numero"], "area": b["area"], "lugar": lugar,
            "entradas": len(entradas), "galones": round(sum(g for _, g in entradas), 2)}


def sin_ingreso(conn, boleta_id, usuario=None, nota=None):
    """Cierra una boleta SIN que entre nada: no llegó, se anuló, o es de antes de que
    existiera el control y ese combustible ya se gastó."""
    b = conn.execute("SELECT numero FROM comb_boleta WHERE id = ?", (boleta_id,)).fetchone()
    if not b:
        raise MovimientoInvalido("Esa boleta no existe.")
    if conn.execute("SELECT 1 FROM comb_recepcion WHERE boleta_id = ?",
                    (boleta_id,)).fetchone():
        raise MovimientoInvalido(f"La boleta {b['numero']} ya se cerró en el control.")
    conn.execute("INSERT INTO comb_recepcion (boleta_id, estado, fecha, por, nota) "
                 "VALUES (?, 'sin_ingreso', ?, ?, ?)",
                 (boleta_id, reloj.hoy().isoformat(), usuario, _texto(nota) or None))
    conn.commit()
    return {"boleta": b["numero"]}


def cerrar_anteriores(conn, antes_de, usuario=None):
    """Cierra sin ingreso las boletas pendientes de ANTES de una fecha.

    PARA EL PRIMER DÍA. Las boletas de antes de que existiera el control saldrían como
    pendientes para siempre —ese combustible ya se gastó hace semanas—, y cerrarlas una
    por una es la clase de tarea que no se hace. El saldo de partida lo pone el primer
    conteo físico.
    """
    fecha = _fecha(antes_de)
    ids = [r[0] for r in conn.execute(
        """SELECT b.id FROM comb_boleta b WHERE b.fecha < ? AND NOT EXISTS
               (SELECT 1 FROM comb_recepcion r WHERE r.boleta_id = b.id)""", (fecha,))]
    for i in ids:
        conn.execute("INSERT INTO comb_recepcion (boleta_id, estado, fecha, por, nota) "
                     "VALUES (?, 'sin_ingreso', ?, ?, ?)",
                     (i, reloj.hoy().isoformat(), usuario,
                      f"anterior al inicio del control ({fecha})"))
    conn.commit()
    return len(ids)


def anular_recepcion(conn, boleta_id):
    """Deshace el cierre de una boleta: sus entradas salen del saldo y vuelve a pendientes."""
    r = conn.execute("SELECT estado FROM comb_recepcion WHERE boleta_id = ?",
                     (boleta_id,)).fetchone()
    if not r:
        raise MovimientoInvalido("Esa boleta no está cerrada en el control.")
    quitadas = conn.execute("DELETE FROM comb_mov WHERE tipo = 'entrada' AND boleta_id = ?",
                            (boleta_id,)).rowcount
    conn.execute("DELETE FROM comb_recepcion WHERE boleta_id = ?", (boleta_id,))
    conn.commit()
    return {"entradas": quitadas}


# ───────────────────────────── salidas, traslados y conteos ─────────────────────────────

def _revisar_saldo(conn, lugar, comb, galones, confirmar):
    disponible = saldos(conn)[lugar][comb]
    if galones > disponible + _TOLERANCIA and not confirmar:
        raise FaltaConfirmar(disponible, galones, lugar, comb)


def salida(conn, datos, usuario=None):
    """Sale combustible de un lugar hacia un destino: un bote, la planta, un vehículo."""
    lugar = _lugar(datos.get("lugar"), "De dónde sale")
    comb = _combustible(datos.get("combustible"))
    galones = _galones(datos.get("galones"))
    destino = _texto(datos.get("destino")).lower()
    if destino not in DESTINOS:
        raise MovimientoInvalido("Elegí a dónde va: botes, planta eléctrica, vehículos u otros.")
    unidad = _texto(datos.get("unidad")) or None
    if destino in CON_UNIDAD and not unidad:
        raise MovimientoInvalido(
            f"Elegí {'cuál bote' if destino == 'botes' else 'cuál vehículo'}: es lo que "
            f"deja saber cuánto gasta cada uno.")
    if destino == "planta":
        unidad = None
    if destino == "otros" and not (unidad or _texto(datos.get("nota"))):
        raise MovimientoInvalido("En «Otros» escribí a qué fue.")
    fecha = _fecha(datos.get("fecha"))
    _revisar_saldo(conn, lugar, comb, galones, datos.get("confirmar"))
    cur = conn.execute(
        "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, destino, unidad, "
        "retira, nota, creado_por) VALUES (?, 'salida', ?, ?, ?, ?, ?, ?, ?, ?)",
        (fecha, comb, galones, lugar, destino, unidad, _texto(datos.get("retira")) or None,
         _texto(datos.get("nota")) or None, usuario))
    conn.commit()
    return {"id": cur.lastrowid, "saldo": saldos(conn)[lugar][comb]}


def traslado(conn, datos, usuario=None):
    """Pasa combustible de Hacienda al Lodge, o al revés. No es consumo: el total no cambia."""
    origen = _lugar(datos.get("lugar"), "De dónde sale")
    llega = _lugar(datos.get("lugar_destino"), "A dónde llega")
    if origen == llega:
        raise MovimientoInvalido("Un traslado va de un lugar al otro.")
    comb = _combustible(datos.get("combustible"))
    galones = _galones(datos.get("galones"))
    fecha = _fecha(datos.get("fecha"))
    _revisar_saldo(conn, origen, comb, galones, datos.get("confirmar"))
    cur = conn.execute(
        "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, lugar_destino, "
        "retira, nota, creado_por) VALUES (?, 'traslado', ?, ?, ?, ?, ?, ?, ?)",
        (fecha, comb, galones, origen, llega, _texto(datos.get("retira")) or None,
         _texto(datos.get("nota")) or None, usuario))
    conn.commit()
    return {"id": cur.lastrowid}


def conteo(conn, datos, usuario=None):
    """Lo que hay de verdad en un lugar. Deja el saldo en ese número y anota la diferencia.

    LA DIFERENCIA ES CONTRA EL SALDO DE ESE DÍA, no contra el de hoy: un conteo de ayer
    registrado hoy no puede comerse lo que salió esta mañana.
    """
    lugar = _lugar(datos.get("lugar"))
    comb = _combustible(datos.get("combustible"))
    contado = _galones(datos.get("contado"), "los galones contados", permitir_cero=True)
    fecha = _fecha(datos.get("fecha"))
    calculado = saldos(conn, hasta=fecha)[lugar][comb]
    diferencia = round(contado - calculado, 3)
    cur = conn.execute(
        "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, contado, nota, "
        "creado_por) VALUES (?, 'ajuste', ?, ?, ?, ?, ?, ?)",
        (fecha, comb, diferencia, lugar, contado, _texto(datos.get("nota")) or None, usuario))
    conn.commit()
    return {"id": cur.lastrowid, "calculado": calculado, "contado": contado,
            "diferencia": diferencia}


def borrar_mov(conn, mov_id):
    """Borra una salida, un traslado o un conteo hecho por error.

    LAS ENTRADAS NO: son de una boleta, y se deshacen anulando su recepción, que la
    devuelve a pendientes. Borrar solo el movimiento dejaría la boleta cerrada y sin
    nada en el saldo.
    """
    m = conn.execute("SELECT tipo FROM comb_mov WHERE id = ?", (mov_id,)).fetchone()
    if not m:
        raise MovimientoInvalido("Ese movimiento no existe.")
    if m["tipo"] == "entrada":
        raise MovimientoInvalido("Una entrada se deshace anulando la recepción de su boleta.")
    conn.execute("DELETE FROM comb_mov WHERE id = ?", (mov_id,))
    conn.commit()
    return {"tipo": m["tipo"]}


# ───────────────────────────── lo que se mira ─────────────────────────────

def movimientos(conn, desde=None, hasta=None):
    donde, params = [], []
    if desde:
        donde.append("m.fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("m.fecha <= ?")
        params.append(hasta)
    sql = ("SELECT m.*, b.area AS boleta_area, b.numero AS boleta_numero FROM comb_mov m "
           "LEFT JOIN comb_boleta b ON b.id = m.boleta_id")
    if donde:
        sql += " WHERE " + " AND ".join(donde)
    sql += " ORDER BY m.fecha DESC, m.id DESC"
    salida = []
    for r in conn.execute(sql, params):
        d = dict(r)
        d["boleta_area_nombre"] = (cb.AREAS.get(d["boleta_area"], {}).get("nombre")
                                   if d["boleta_area"] else None)
        salida.append(d)
    return salida


def por_destino(conn, desde=None, hasta=None):
    """Las salidas del período por destino y unidad, separando diésel y gasolina.

    Es la otra mitad de la razón de tener esto: cuánto se llevó cada bote, la planta,
    cada vehículo.
    """
    donde, params = ["tipo = 'salida'"], []
    if desde:
        donde.append("fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("fecha <= ?")
        params.append(hasta)
    filas = {}
    for r in conn.execute(
            "SELECT destino, COALESCE(unidad, '') AS unidad, combustible, SUM(galones) AS g, "
            "COUNT(*) AS n FROM comb_mov WHERE " + " AND ".join(donde)
            + " GROUP BY destino, COALESCE(unidad, ''), combustible", params):
        clave = (r["destino"], r["unidad"])
        f = filas.setdefault(clave, {"destino": r["destino"], "unidad": r["unidad"] or None,
                                     "diesel": 0.0, "gasolina": 0.0, "salidas": 0})
        f[r["combustible"]] = round(r["g"], 2)
        f["salidas"] += r["n"]
    orden = list(DESTINOS)
    return sorted(filas.values(), key=lambda f: (orden.index(f["destino"])
                                                 if f["destino"] in orden else 99,
                                                 f["unidad"] or ""))


def unidades(conn):
    """Qué ofrecer como unidad: los botes del lodge y los vehículos propios, activos."""
    return {
        "botes": [r[0] for r in conn.execute(
            "SELECT nombre FROM bote WHERE gestionado_por_hotel = 1 AND activo = 1 "
            "ORDER BY nombre")],
        "vehiculos": [r[0] for r in conn.execute(
            "SELECT nombre FROM transporte_terrestre WHERE propio = 1 AND activo = 1 "
            "ORDER BY nombre")],
    }


def inicio(conn):
    """El día del primer movimiento: desde ahí el control lleva las cuentas."""
    return conn.execute("SELECT MIN(fecha) FROM comb_mov").fetchone()[0]


def salidas_a_planta(conn, desde, hasta):
    """Galones de diésel que salieron hacia la planta eléctrica, por día."""
    por_dia = {}
    for r in conn.execute(
            "SELECT fecha, SUM(galones) AS g FROM comb_mov WHERE tipo = 'salida' "
            "AND destino = 'planta' AND combustible = 'diesel' AND fecha BETWEEN ? AND ? "
            "GROUP BY fecha", (desde, hasta)):
        por_dia[r["fecha"]] = float(r["g"] or 0)
    return por_dia
