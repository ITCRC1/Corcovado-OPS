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
# La planta también lleva unidad desde que hay más de una (owner, 2026-12-30: la de Claro
# Bosque). Las plantas, los vehículos y los otros equipos salen de comb_unidad (Catálogo
# → Combustible); los botes, del catálogo de botes.
CON_UNIDAD = ("botes", "planta", "vehiculos")
DESTINOS_DE_CATALOGO = ("planta", "vehiculos", "otros")
TIPOS = {"entrada": "Entrada", "salida": "Salida", "traslado": "Traslado",
         "ajuste": "Conteo físico"}

META_ENCARGADO = "combustible_encargado"

# EL DÍA QUE EMPIEZA EL CONTROL (owner, 2026-12-30: «aplica el inventario a partir del 1
# de enero, quita de este apartado las boletas anteriores, y que haya forma de colocar el
# inventario real para iniciar en esa fecha»). Antes de este día nada cuenta: ni las
# boletas —siguen en la pantalla de su área, pero aquí no aparecen ni se reciben— ni los
# movimientos. El saldo de partida es el INVENTARIO INICIAL, fechado este día.
#
# Vive en sistema_meta, con este valor si no hay otro, para poder moverlo sin tocar código.
META_INICIO = "combustible_inicio"
INICIO_POR_DEFECTO = "2027-01-01"
NOTA_INICIAL = "Inventario inicial"


def fecha_inicio(conn):
    """El primer día del control, 'AAAA-MM-DD'."""
    f = conn.execute("SELECT valor FROM sistema_meta WHERE clave = ?", (META_INICIO,)).fetchone()
    return (f["valor"] if f and f["valor"] else INICIO_POR_DEFECTO)[:10]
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


def _fecha(valor, conn=None):
    """La fecha de un movimiento: hoy si no viene, nunca futura, y —con `conn`— nunca de
    antes de que empezara el control."""
    texto = _texto(valor)
    if not texto:
        f = reloj.hoy()
    else:
        try:
            f = datetime.date.fromisoformat(texto[:10])
        except ValueError:
            raise MovimientoInvalido(f"La fecha «{texto}» no se entiende.")
    if f > reloj.hoy():
        raise MovimientoInvalido("No se registra un movimiento de un día que todavía no pasó.")
    if conn is not None and f.isoformat() < fecha_inicio(conn):
        raise MovimientoInvalido(
            f"El control de combustible empieza el {fecha_inicio(conn)}: no se registra nada "
            f"de antes. El saldo de partida es el inventario inicial.")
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
    # Desde el día de inicio: lo de antes no cuenta, el saldo arranca del inventario inicial.
    sql = "SELECT tipo, combustible, galones, lugar, lugar_destino FROM comb_mov WHERE fecha >= ?"
    params = [fecha_inicio(conn)]
    if hasta:
        sql += " AND fecha <= ?"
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
            "WHERE tipo = 'ajuste' AND fecha >= ? GROUP BY lugar, combustible",
            (fecha_inicio(conn),)):
        salida.setdefault(r["lugar"], {})[r["combustible"]] = r["fecha"]
    return salida


# ───────────────────────────── el inventario inicial ─────────────────────────────

def inicial(conn):
    """Lo cargado como inventario inicial: {lugar: {combustible: galones}}. Lo que no se
    cargó no viene."""
    salida = {}
    for r in conn.execute(
            "SELECT lugar, combustible, galones, creado_por, creado_en FROM comb_mov "
            "WHERE tipo = 'ajuste' AND nota = ? AND fecha = ?", (NOTA_INICIAL, fecha_inicio(conn))):
        salida.setdefault(r["lugar"], {})[r["combustible"]] = round(float(r["galones"] or 0), 2)
    return salida


def inventario_inicial(conn, datos, usuario=None):
    """Lo que hay DE VERDAD el día que empieza el control, en cada lugar y combustible.

    `datos` es {lugar: {combustible: galones}}; lo que no viene no se toca. SE PUEDE CARGAR
    ANTES de ese día —es lo que se mide la víspera— y queda fechado el día de inicio.
    SE PUEDE CORREGIR: volver a cargarlo reemplaza el anterior, no lo suma.

    Se guarda como un conteo físico (ajuste) con la nota «Inventario inicial». Como antes
    del inicio no cuenta nada, el saldo de partida es exactamente lo cargado.
    """
    inicio = fecha_inicio(conn)
    cargados = 0
    for lugar, por_comb in (datos or {}).items():
        lugar = _lugar(lugar)
        if not isinstance(por_comb, dict):
            continue
        for comb, valor in por_comb.items():
            comb = _combustible(comb)
            if valor in (None, ""):
                continue
            galones = _galones(valor, f"los galones de {COMBUSTIBLES[comb].lower()} en "
                                      f"{LUGARES[lugar]}", permitir_cero=True)
            conn.execute("DELETE FROM comb_mov WHERE tipo = 'ajuste' AND nota = ? AND fecha = ? "
                         "AND lugar = ? AND combustible = ?", (NOTA_INICIAL, inicio, lugar, comb))
            conn.execute(
                "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, contado, nota, "
                "creado_por) VALUES (?, 'ajuste', ?, ?, ?, ?, ?, ?)",
                (inicio, comb, galones, lugar, galones, NOTA_INICIAL, usuario))
            cargados += 1
    if not cargados:
        raise MovimientoInvalido("Escribí los galones de al menos un lugar y combustible.")
    conn.commit()
    return {"cargados": cargados, "inicial": inicial(conn), "saldos": saldos(conn)}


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
    """Las boletas que todavía no entraron al inventario, de las tres áreas.

    SOLO DESDE EL DÍA DE INICIO: las de antes no aparecen aquí (siguen en la pantalla de su
    área). Su combustible ya está —o ya no está— en lo que mida el inventario inicial."""
    filas = conn.execute(
        """SELECT b.* FROM comb_boleta b
            WHERE b.fecha >= ?
              AND NOT EXISTS (SELECT 1 FROM comb_recepcion r WHERE r.boleta_id = b.id)
            ORDER BY b.fecha, b.area, b.numero""", (fecha_inicio(conn),)).fetchall()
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
    b = _boleta_abierta(conn, boleta_id)
    lugar = _lugar(datos.get("lugar"), "Donde quedó el combustible")
    fecha = _fecha(datos.get("fecha"), conn)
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


def _boleta_abierta(conn, boleta_id):
    """La boleta, si todavía se puede cerrar en el control: existe, no se cerró, y es del
    día de inicio en adelante (las de antes no son del control)."""
    b = conn.execute("SELECT * FROM comb_boleta WHERE id = ?", (boleta_id,)).fetchone()
    if not b:
        raise MovimientoInvalido("Esa boleta no existe.")
    if (b["fecha"] or "") < fecha_inicio(conn):
        raise MovimientoInvalido(
            f"La boleta {b['numero']} es del {b['fecha']}, de antes de que empezara el control "
            f"({fecha_inicio(conn)}): no entra al inventario. Lo que hubiera de ella está en el "
            f"inventario inicial.")
    if conn.execute("SELECT 1 FROM comb_recepcion WHERE boleta_id = ?",
                    (boleta_id,)).fetchone():
        raise MovimientoInvalido(f"La boleta {b['numero']} ya se cerró en el control.")
    return b


def sin_ingreso(conn, boleta_id, usuario=None, nota=None):
    """Cierra una boleta SIN que entre nada: no llegó, o se anuló."""
    b = _boleta_abierta(conn, boleta_id)
    conn.execute("INSERT INTO comb_recepcion (boleta_id, estado, fecha, por, nota) "
                 "VALUES (?, 'sin_ingreso', ?, ?, ?)",
                 (boleta_id, reloj.hoy().isoformat(), usuario, _texto(nota) or None))
    conn.commit()
    return {"boleta": b["numero"]}


def estado_de_boletas(conn, ids):
    """En qué quedó cada boleta en el control, para la pantalla de su área:
    {id: {estado, galones, lugar, fecha}}. Estados: 'por_recibir', 'recibida',
    'sin_ingreso' y 'anterior' (de antes de que empezara el control)."""
    if not ids:
        return {}
    inicio = fecha_inicio(conn)
    marcas = ",".join("?" for _ in ids)
    salida = {}
    for b in conn.execute(f"SELECT id, fecha FROM comb_boleta WHERE id IN ({marcas})", ids):
        salida[b["id"]] = {"estado": "anterior" if (b["fecha"] or "") < inicio else "por_recibir"}
    for r in conn.execute(f"SELECT boleta_id, estado, lugar, fecha FROM comb_recepcion "
                          f"WHERE boleta_id IN ({marcas})", ids):
        if r["boleta_id"] in salida and salida[r["boleta_id"]]["estado"] != "anterior":
            salida[r["boleta_id"]] = {"estado": r["estado"], "fecha": r["fecha"],
                                      "lugar": LUGARES.get(r["lugar"]) if r["lugar"] else None}
    for r in conn.execute(f"SELECT boleta_id, SUM(galones) AS g FROM comb_mov WHERE tipo = "
                          f"'entrada' AND boleta_id IN ({marcas}) GROUP BY boleta_id", ids):
        if r["boleta_id"] in salida:
            salida[r["boleta_id"]]["galones"] = round(float(r["g"] or 0), 2)
    return salida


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


def combustibles_de_area(area):
    """Qué combustible registra cada área en sus salidas: el de sus boletas. Mantenimiento
    pide diésel y Proveeduría gasolina; Transporte, los dos (botes y vehículos)."""
    tipo = cb.AREAS[area]["tipo"]
    return [tipo] if tipo else list(COMBUSTIBLES)


def salida(conn, datos, usuario=None, area=None):
    """Sale combustible de un lugar hacia un destino: un bote, la planta, un vehículo.

    CON `area`, la registra el departamento desde su pantalla, sin ser el encargado (lo
    pidió el lodge, 2026-12-31: «en caso que la persona principal no esté o no se dejen
    de registrar salidas»). Es la misma salida —baja el mismo saldo— y queda marcada con
    el área, para que el Control sepa de dónde vino. Cada área, solo su combustible.
    """
    lugar = _lugar(datos.get("lugar"), "De dónde sale")
    comb = _combustible(datos.get("combustible"))
    if area is not None and comb not in combustibles_de_area(area):
        raise MovimientoInvalido(
            f"Desde {cb.AREAS[area]['nombre']} se registran salidas de "
            f"{COMBUSTIBLES[combustibles_de_area(area)[0]].lower()}.")
    galones = _galones(datos.get("galones"))
    destino = _texto(datos.get("destino")).lower()
    if destino not in DESTINOS:
        raise MovimientoInvalido("Elegí a dónde va: botes, planta eléctrica, vehículos u otros.")
    unidad = _texto(datos.get("unidad")) or None
    plantas = _plantas(conn)
    if destino in CON_UNIDAD and not unidad and (destino != "planta" or plantas):
        cual = {"botes": "cuál bote", "planta": "cuál planta", "vehiculos": "cuál vehículo"}
        raise MovimientoInvalido(
            f"Elegí {cual[destino]}: es lo que deja saber cuánto gasta cada uno.")
    # LA PLANTA SE ELIGE DE LA LISTA, no se escribe: de su nombre depende si el diésel
    # cuenta en el indicador de Utilities, y «planta claro bosque» mal escrito caería en
    # la cuenta equivocada sin que nadie lo note.
    if destino == "planta" and unidad and unidad not in plantas:
        raise MovimientoInvalido(
            f"«{unidad}» no es una planta del catálogo. Las plantas se agregan en Catálogo "
            f"→ Combustible.")
    if destino == "otros" and not (unidad or _texto(datos.get("nota"))):
        raise MovimientoInvalido("En «Otros» escribí a qué fue.")
    fecha = _fecha(datos.get("fecha"), conn)
    _revisar_saldo(conn, lugar, comb, galones, datos.get("confirmar"))
    cur = conn.execute(
        "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, destino, unidad, "
        "retira, nota, creado_por, area) VALUES (?, 'salida', ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (fecha, comb, galones, lugar, destino, unidad, _texto(datos.get("retira")) or None,
         _texto(datos.get("nota")) or None, usuario, area))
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
    fecha = _fecha(datos.get("fecha"), conn)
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
    fecha = _fecha(datos.get("fecha"), conn)
    calculado = saldos(conn, hasta=fecha)[lugar][comb]
    diferencia = round(contado - calculado, 3)
    cur = conn.execute(
        "INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, contado, nota, "
        "creado_por) VALUES (?, 'ajuste', ?, ?, ?, ?, ?, ?)",
        (fecha, comb, diferencia, lugar, contado, _texto(datos.get("nota")) or None, usuario))
    conn.commit()
    return {"id": cur.lastrowid, "calculado": calculado, "contado": contado,
            "diferencia": diferencia}


def borrar_mov(conn, mov_id, area=None):
    """Borra una salida, un traslado o un conteo hecho por error.

    LAS ENTRADAS NO: son de una boleta, y se deshacen anulando su recepción, que la
    devuelve a pendientes. Borrar solo el movimiento dejaría la boleta cerrada y sin
    nada en el saldo.

    CON `area` (desde la pantalla de un departamento), solo una salida que registró ESA
    área: ni la de otra, ni la del encargado, ni un conteo. Sin esto, el permiso de
    Proveeduría alcanzaría para deshacer cualquier movimiento del inventario.
    """
    m = conn.execute("SELECT tipo, area FROM comb_mov WHERE id = ?", (mov_id,)).fetchone()
    if not m or (area is not None and (m["tipo"] != "salida" or m["area"] != area)):
        raise MovimientoInvalido("Ese movimiento no existe." if not m or area is None else
                                 "Desde aquí solo se borran las salidas registradas en esta "
                                 "pantalla. Las demás, en el Control de combustible.")
    if m["tipo"] == "entrada":
        raise MovimientoInvalido("Una entrada se deshace anulando la recepción de su boleta.")
    conn.execute("DELETE FROM comb_mov WHERE id = ?", (mov_id,))
    conn.commit()
    return {"tipo": m["tipo"]}


# ───────────────────────────── lo que se mira ─────────────────────────────

def movimientos(conn, desde=None, hasta=None, area=None):
    """Con `area`, solo las salidas que registró ese departamento (su pantalla)."""
    # Lo de antes del inicio no es del control: no se lista (no cuenta en el saldo).
    donde, params = ["m.fecha >= ?"], [fecha_inicio(conn)]
    if area is not None:
        donde.append("m.tipo = 'salida' AND m.area = ?")
        params.append(area)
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
        # Quién la registró, si no fue el Control: «registrada en Mantenimiento».
        d["area_nombre"] = (cb.AREAS.get(d.get("area"), {}).get("nombre")
                            if d.get("area") else None)
        salida.append(d)
    return salida


def por_destino(conn, desde=None, hasta=None):
    """Las salidas del período por destino y unidad, separando diésel y gasolina.

    Es la otra mitad de la razón de tener esto: cuánto se llevó cada bote, la planta,
    cada vehículo.
    """
    donde, params = ["tipo = 'salida'", "fecha >= ?"], [fecha_inicio(conn)]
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
    """Qué ofrecer como unidad: los botes del lodge y lo del catálogo de combustible."""
    salida = {"botes": [r[0] for r in conn.execute(
        "SELECT nombre FROM bote WHERE gestionado_por_hotel = 1 AND activo = 1 "
        "ORDER BY nombre")]}
    # Primero la que cuenta en el indicador: la planta del Lodge, la de todos los días,
    # es la que la salida deja elegida de entrada.
    for destino in DESTINOS_DE_CATALOGO:
        salida[destino] = [r[0] for r in conn.execute(
            "SELECT nombre FROM comb_unidad WHERE destino = ? AND activo = 1 "
            "ORDER BY en_indicador DESC, nombre", (destino,))]
    return salida


def _plantas(conn):
    return [r[0] for r in conn.execute(
        "SELECT nombre FROM comb_unidad WHERE destino = 'planta' AND activo = 1")]


# ───────────────────────────── el catálogo de unidades ─────────────────────────────
#
# Owner, 2026-12-30: «agrega la planta eléctrica de Claro Bosque, o agrega esto al
# catálogo para agregar más a mano o modificar algo». Vive en la pantalla Catálogo.

def catalogo(conn):
    """Todo el catálogo, activos y apagados, para la pantalla Catálogo."""
    return [dict(r) for r in conn.execute(
        "SELECT id, destino, nombre, en_indicador, activo FROM comb_unidad "
        "ORDER BY CASE destino WHEN 'planta' THEN 0 WHEN 'vehiculos' THEN 1 ELSE 2 END, nombre")]


def guardar_unidad(conn, datos, unidad_id=None):
    """Agrega una unidad, o la corrige si viene `unidad_id`.

    RENOMBRAR ARRASTRA LAS SALIDAS que ya tenía, como al renombrar un guía: sirve para
    corregir un nombre mal escrito. Sin eso, lo ya consumido quedaría bajo el nombre viejo
    y, en las plantas, saldría de la cuenta del indicador.
    """
    destino = _texto(datos.get("destino")).lower()
    if destino not in DESTINOS_DE_CATALOGO:
        raise MovimientoInvalido("Elegí qué es: planta eléctrica, vehículo u otro equipo.")
    nombre = _texto(datos.get("nombre"))
    if not nombre:
        raise MovimientoInvalido("Falta el nombre.")
    if len(nombre) > 60:
        raise MovimientoInvalido("El nombre es muy largo.")
    ind = 1 if (destino == "planta" and datos.get("en_indicador")) else 0
    # LA COMPARACIÓN SE HACE AQUÍ Y NO CON LOWER() de SQLite: ese solo baja las letras
    # ASCII, y «PLANTA ELÉCTRICA» no salía repetida de «Planta eléctrica».
    clave = " ".join(nombre.split()).casefold()
    repetida = next((r for r in conn.execute(
        "SELECT id, nombre FROM comb_unidad WHERE destino = ?", (destino,))
        if " ".join(r["nombre"].split()).casefold() == clave), None)
    if repetida and repetida["id"] != unidad_id:
        raise MovimientoInvalido(f"Ya hay una «{nombre}» en {DESTINOS[destino].lower()}.")
    if unidad_id is None:
        cur = conn.execute("INSERT INTO comb_unidad (destino, nombre, en_indicador) "
                           "VALUES (?, ?, ?)", (destino, nombre, ind))
        conn.commit()
        return cur.lastrowid
    antes = conn.execute("SELECT destino, nombre FROM comb_unidad WHERE id = ?",
                         (unidad_id,)).fetchone()
    if not antes:
        raise MovimientoInvalido("Esa unidad no existe.")
    conn.execute("UPDATE comb_unidad SET destino = ?, nombre = ?, en_indicador = ? WHERE id = ?",
                 (destino, nombre, ind, unidad_id))
    conn.execute("UPDATE comb_mov SET unidad = ?, destino = ? WHERE tipo = 'salida' "
                 "AND destino = ? AND unidad = ?",
                 (nombre, destino, antes["destino"], antes["nombre"]))
    conn.commit()
    return unidad_id


def estado_unidad(conn, unidad_id, activo):
    """Apagar saca la unidad del selector; sus salidas pasadas se quedan como estaban."""
    n = conn.execute("UPDATE comb_unidad SET activo = ? WHERE id = ?",
                     (1 if activo else 0, unidad_id)).rowcount
    conn.commit()
    if not n:
        raise MovimientoInvalido("Esa unidad no existe.")


def inicio(conn):
    """El día del primer movimiento: desde ahí el control lleva las cuentas."""
    # Desde el día de inicio: un movimiento de prueba de antes no adelanta el cambio de
    # fuente del indicador de la planta.
    return conn.execute("SELECT MIN(fecha) FROM comb_mov WHERE fecha >= ?",
                        (fecha_inicio(conn),)).fetchone()[0]


def salidas_a_planta(conn, desde, hasta):
    """Galones de diésel que salieron hacia la planta del indicador, por día.

    SOLO LAS PLANTAS MARCADAS «en el indicador» en el catálogo, y las salidas viejas sin
    planta (de antes de que hubiera más de una). El indicador de Utilities mide UN
    tanque: el diésel de la planta de Claro Bosque, que tiene el suyo, haría parecer que
    la del Lodge consume más de lo que consume.
    """
    por_dia = {}
    for r in conn.execute(
            "SELECT fecha, SUM(galones) AS g FROM comb_mov WHERE tipo = 'salida' "
            "AND destino = 'planta' AND combustible = 'diesel' AND fecha BETWEEN ? AND ? "
            "AND (unidad IS NULL OR unidad IN (SELECT nombre FROM comb_unidad "
            "     WHERE destino = 'planta' AND en_indicador = 1)) "
            "GROUP BY fecha", (desde, hasta)):
        por_dia[r["fecha"]] = float(r["g"] or 0)
    return por_dia
