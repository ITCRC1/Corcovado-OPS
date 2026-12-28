"""Los vouchers de lo que se le contrata a alguien de fuera: bote, guía o transporte
terrestre.

QUÉ PROBLEMA RESUELVE
---------------------
Cuando un movimiento no lo cubre el lodge —no hay bote libre, el guía propio ya está en
otro tour, el carro de Drake está ocupado— se le pide a alguien de fuera. Ese viaje se
acuerda por teléfono y la factura llega semanas después, a veces por un monto que nadie
recuerda haber acordado. Contabilidad no tiene contra qué cruzarla: lo único escrito es
el nombre «EXTERNO» en una casilla de Transporte.

El voucher es ese papel que faltaba: lleva un consecutivo, se le manda al proveedor, y es
lo que contabilidad pone al lado de la factura cuando llega.

EL PENDIENTE SE DERIVA, NO SE CREA
----------------------------------
Nadie tiene que acordarse de abrir un voucher. En cuanto alguien elige un bote, un guía o
un transporte terrestre EXTERNO en Transporte o en la Agenda, ese uso aparece aquí como
pendiente — y deja de aparecer en cuanto se le hace el voucher. Es la misma idea que las
corridas de traslados.py: lo único que se guarda es el voucher; los usos salen de lo
asignado cada vez que se pregunta.

Y por eso la lista de pendientes NO se puede desincronizar: si se le cambia el bote
externo a uno propio, el pendiente desaparece solo. Si el voucher ya estaba hecho, queda
—porque el viaje se pidió y probablemente se va a facturar— pero se marca, que es
distinto de borrarlo en silencio.

UN VOUCHER POR USO
------------------
Lo eligió el lodge. Si el mismo proveedor hace dos viajes el mismo día son dos vouchers,
cada uno con su consecutivo, su pax y su actividad: es como contabilidad cruza voucher
contra factura, uno a uno. Un voucher que cubriera varios viajes dejaría un solo precio
para todos y no se podría discutir una línea sin discutir el resto.
"""
import datetime

import reloj

# Los tres recursos que se pueden contratar fuera. El orden es el de la pantalla.
RECURSOS = ("bote", "guia", "terrestre")
COMO_SE_LLAMA = {"bote": "Bote", "guia": "Guía", "terrestre": "Transporte terrestre"}

# NO TODO LO QUE NO ES DEL LODGE SE FACTURA.
#
# «PRIVADO» no es un proveedor: es la marca de que ese bote lo pone la agencia o el
# huésped. El lodge no lo contrata y nadie le va a mandar una factura, así que pedir un
# voucher por él sería un aviso diario de algo que nunca se va a pagar — y un aviso que
# siempre sobra enseña a no mirar la lista donde también están los que sí importan.
#
# Lo decidió el lodge cuando se le preguntó cuáles debían avisar.
NO_SE_FACTURAN = {"PRIVADO"}

MONEDAS = ("CRC", "USD")


class VoucherInvalido(Exception):
    """Lo que llegó no se puede guardar como voucher."""


def _texto(valor, tope=None):
    t = " ".join(str(valor or "").split())
    return t[:tope] if tope else t


def centimos(valor):
    """'85.000' -> 8500000. None si no se entiende; None también si viene vacío.

    LA PLATA SE GUARDA EN ENTEROS, igual que en proveeduría y por lo mismo: con decimales
    flotantes, sumar cien vouchers da un total que no cuadra con la suma a mano, y es
    justo el número que contabilidad va a comparar contra las facturas.

    ESTO SE TECLEA A MANO, y ahí está la parte difícil. «85.000» son ochenta y cinco mil
    colones para cualquiera que lo escriba aquí, pero `float("85.000")` da ochenta y
    cinco: un voucher por mil veces menos de lo acordado, que se descubre cuando llega la
    factura. Las reglas, en orden:

      · con los DOS separadores, el último es el decimal: «1.250,50» y «1,250.50» son lo
        mismo escrito en dos convenciones;
      · un separador REPETIDO es de miles: «1.234.567»;
      · un separador con EXACTAMENTE 3 dígitos detrás es de miles: nadie escribe un
        precio con tres decimales, ni en colones ni en dólares;
      · con 1 o 2 dígitos detrás es decimal: «120.50», «1,5».

    La tercera regla es una decisión, no un hecho, y por eso está escrita: «85.000» es
    ambiguo mirándolo solo. Se resuelve a favor de los miles porque es lo que se escribe
    aquí todos los días, y porque equivocarse al otro lado —cobrar de más— lo discute el
    proveedor, mientras que cobrar de menos no lo reclama nadie.
    """
    if valor is None or str(valor).strip() == "":
        return None
    t = str(valor).strip().replace("₡", "").replace("$", "")
    t = t.replace(" ", "").replace(" ", "")
    if "," in t and "." in t:
        t = (t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".")
             else t.replace(",", ""))
    else:
        for sep in (",", "."):
            if sep not in t:
                continue
            detras = len(t) - t.rfind(sep) - 1
            if t.count(sep) > 1 or detras == 3:
                t = t.replace(sep, "")          # separador de miles
            elif sep == ",":
                t = t.replace(",", ".")         # decimal escrito con coma
            break
    try:
        return int(round(float(t) * 100))
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Quién es «de fuera»
# ---------------------------------------------------------------------------

def catalogos_externos(conn):
    """{recurso: {nombres de fuera}}, leídos del catálogo que ya existe.

    SE LEE DEL CATÁLOGO y no se escribe aquí una lista de nombres. Hoy los tres se llaman
    «EXTERNO», pero el día que el lodge dé de alta a un proveedor con nombre propio
    —«Transportes Osa»— tiene que empezar a pedir voucher solo por estar marcado como de
    fuera, sin que nadie se acuerde de tocar este archivo.
    """
    def nombres(sql):
        try:
            return {r[0] for r in conn.execute(sql) if r[0] not in NO_SE_FACTURAN}
        except Exception:
            # Un catálogo que todavía no existe en esta base no puede tumbar la pantalla.
            return set()

    return {
        "bote": nombres("SELECT nombre FROM bote WHERE gestionado_por_hotel = 0"),
        "guia": nombres("SELECT nombre FROM guia WHERE es_externo = 1"),
        "terrestre": nombres("SELECT nombre FROM transporte_terrestre WHERE propio = 0"),
    }


# ---------------------------------------------------------------------------
# Los usos que piden voucher
# ---------------------------------------------------------------------------
#
# La CLAVE de un uso es lo que lo identifica para siempre: con ella se sabe que esa
# corrida ya tiene su voucher y deja de avisar. Lleva de dónde sale el uso, cuál es, y
# QUÉ recurso se contrató — en una misma corrida puede haber bote externo y guía externo,
# que son dos proveedores distintos y dos facturas distintas.

def clave_de_traslado(corrida):
    """La misma clave con la que Transporte identifica una corrida."""
    return "|".join(str(corrida.get(k) or "") for k in ("fecha", "tipo", "punto", "hora"))


def clave_de_tour(salida):
    """La misma con la que Transporte identifica una salida de tour."""
    return "|".join(str(x) for x in (
        salida.get("fecha") or "", salida.get("tour_codigo") or "",
        1 if salida.get("privado") else 0, salida.get("grupo") or "A",
        salida.get("conf_no") or ""))


def _habitaciones(lista, campo="room_no"):
    return ", ".join(str(h.get(campo) or "?") for h in lista or [])


def usos(conn, desde, hasta):
    """Todo lo que se le contrató a alguien de fuera entre dos fechas.

    Sale de lo ASIGNADO, no de una tabla propia: el uso existe porque alguien eligió
    «EXTERNO» en una casilla, y deja de existir si lo cambia. Ver la cabecera.
    """
    import traslados as _tras

    fuera = catalogos_externos(conn)
    salida = []

    for c in _tras.corridas(conn, desde, hasta):
        clave = clave_de_traslado(c)
        if c.get("tipo") == "extra":
            que = f"BT de la hab. {c.get('punto')}"
        else:
            que = f"{'Entrada' if c.get('tipo') == 'entrada' else 'Salida'} por {c.get('punto')}"
        detalle = f"{que} · {c.get('hora') or 'sin hora'}"
        habs = _habitaciones(c.get("huespedes"))
        for recurso, campo in (("bote", "bote_nombre"), ("guia", "guia_nombre"),
                               ("terrestre", "terrestre_nombre")):
            nombre = c.get(campo)
            if nombre and nombre in fuera[recurso]:
                salida.append({
                    "origen": "traslado", "clave": clave, "recurso": recurso,
                    "nombre": nombre, "fecha_uso": c.get("fecha"),
                    "detalle": detalle, "habitaciones": habs,
                    "pax": c.get("pax") or 0,
                    "actividad": que,
                })

    # TODOS LOS TOURS, no solo los de bote: el guía EXTERNO de una caminata nocturna se
    # factura igual. Con el filtro de bote —que es el de la pantalla de Transporte— esos
    # servicios no llegaban nunca aquí. La clave es la misma, así que los vouchers ya
    # hechos siguen reconociendo su servicio.
    for t in _tras.salidas_de_tour(conn, desde, hasta, solo_con_bote=False):
        clave = clave_de_tour(t)
        que = f"{t.get('tour_nombre') or t.get('tour_codigo')}"
        if t.get("privado"):
            que += " (privado)"
        detalle = f"{que} · grupo {t.get('grupo')}"
        habs = _habitaciones(t.get("habitaciones"))
        for recurso, campo in (("bote", "bote_nombre"), ("guia", "guia_nombre")):
            # Un grupo puede traer varios nombres unidos por « · » —el guía viene de la
            # Agenda fila por fila— así que se mira uno por uno: si dos de los tres son
            # propios y uno es externo, el voucher es por ese uno.
            for nombre in str(t.get(campo) or "").split(" · "):
                nombre = nombre.strip()
                if nombre and nombre in fuera[recurso]:
                    salida.append({
                        "origen": "tour", "clave": clave, "recurso": recurso,
                        "nombre": nombre, "fecha_uso": t.get("fecha"),
                        "detalle": detalle, "habitaciones": habs,
                        "pax": t.get("pax") or 0,
                        "actividad": que,
                    })

    salida.sort(key=lambda x: (x["fecha_uso"] or "", x["recurso"], x["detalle"]))
    return salida


def pendientes(conn, desde, hasta):
    """Los usos que todavía no tienen voucher. Es la alerta de la pantalla."""
    hechos = {(v["origen"], v["clave"], v["recurso"]) for v in conn.execute(
        "SELECT origen, clave, recurso FROM voucher_externo WHERE fecha_uso BETWEEN ? AND ?",
        (desde, hasta))}
    return [u for u in usos(conn, desde, hasta)
            if (u["origen"], u["clave"], u["recurso"]) not in hechos]


# CUÁNTO MIRA LA ALERTA, aparte del período de la lista. Lo reportó el lodge: «verificar
# que lo programado como externo sí está llegando». Llegaba, pero la alerta solo miraba el
# MES que se estaba viendo: un bote externo programado hoy para el 2 de enero no aparecía
# en la pantalla de diciembre, y uno de noviembre que se quedó sin voucher dejaba de verse
# en cuanto cambiaba el mes. Lo externo se programa con días o semanas de anticipación,
# y es justo cuando hay que pedirlo y hacerle el voucher.
DIAS_ATRAS = 90
DIAS_ADELANTE = 180


def pendientes_de_la_alerta(conn, desde, hasta):
    """Lo pendiente del período MÁS lo de la ventana alrededor de hoy.

    Cada uno dice si está fuera del período que se mira (`fuera_del_periodo`), para que la
    pantalla lo pueda señalar: no es un error que aparezca, es lo que se vino a arreglar.
    """
    hoy = reloj.hoy()
    inicio = min(desde, (hoy - datetime.timedelta(days=DIAS_ATRAS)).isoformat())
    fin = max(hasta, (hoy + datetime.timedelta(days=DIAS_ADELANTE)).isoformat())
    lista = pendientes(conn, inicio, fin)
    for u in lista:
        u["fuera_del_periodo"] = not (desde <= (u.get("fecha_uso") or "") <= hasta)
    return lista


# ---------------------------------------------------------------------------
# El voucher
# ---------------------------------------------------------------------------

def _ultimo_entregado(conn):
    """El mayor consecutivo que se haya entregado, esté o no la fila todavía.

    SE MIRAN LOS DOS SITIOS. El contador es la verdad —solo sube—, pero se compara contra
    MAX(numero) por si la tabla del contador nació después de que ya hubiera vouchers:
    quedarse corto ahí haría que el primer voucher después de la actualización repitiera
    un número ya usado, que es exactamente lo que el contador viene a evitar.
    """
    guardado = conn.execute(
        "SELECT ultimo FROM voucher_consecutivo WHERE id = 1").fetchone()
    en_tabla = conn.execute("SELECT MAX(numero) FROM voucher_externo").fetchone()[0]
    return max((guardado["ultimo"] if guardado else 0) or 0, en_tabla or 0)


def siguiente_numero(conn):
    """El consecutivo del próximo voucher.

    NO SE REUTILIZA NUNCA, ni después de borrar: ese número viaja en el PDF que ya está
    en manos del proveedor y en la contabilidad del lodge. Dos vouchers con el mismo
    número son dos papeles que dicen ser el mismo, y una factura cruzada contra el
    equivocado. Por eso el contador vive aparte — ver voucher_consecutivo en schema.sql.
    """
    return _ultimo_entregado(conn) + 1


def _tomar_numero(conn):
    """Aparta el próximo consecutivo y lo deja anotado como entregado."""
    numero = siguiente_numero(conn)
    conn.execute(
        "INSERT INTO voucher_consecutivo (id, ultimo) VALUES (1, ?) "
        "ON CONFLICT(id) DO UPDATE SET ultimo = ?", (numero, numero))
    return numero


def _ficha(datos, previo=None):
    """Valida y normaliza los campos que se llenan a mano. Devuelve un dict de columnas.

    LO ÚNICO OBLIGATORIO ES EL PROVEEDOR. Es lo que hace que el voucher sirva para algo:
    sin él no se le puede mandar a nadie ni cruzar contra una factura. Los demás campos
    pueden quedarse en blanco a propósito — el voucher se abre al pedir el servicio y a
    veces el precio se acuerda después, y obligar a inventarlo ahí es peor que dejarlo
    vacío.
    """
    previo = previo or {}
    proveedor = _texto(datos.get("proveedor"), 160) or previo.get("proveedor")
    if not proveedor:
        raise VoucherInvalido("Falta el proveedor: es a quien se le manda el voucher.")

    if "precio" in datos:
        bruto = datos.get("precio")
        precio = centimos(bruto)
        if precio is None and str(bruto or "").strip() != "":
            raise VoucherInvalido("El precio no se entiende.")
        if precio is not None and precio < 0:
            raise VoucherInvalido("El precio no puede ser negativo.")
    else:
        precio = previo.get("precio_centavos")

    moneda = (_texto(datos.get("moneda")) or previo.get("moneda") or "CRC").upper()
    if moneda not in MONEDAS:
        raise VoucherInvalido("La moneda tiene que ser CRC o USD.")

    if "pax" in datos:
        bruto = datos.get("pax")
        if bruto in (None, ""):
            pax = None
        else:
            try:
                pax = int(str(bruto).strip())
            except (TypeError, ValueError):
                raise VoucherInvalido("La cantidad de pax no se entiende.")
            if pax < 0:
                raise VoucherInvalido("La cantidad de pax no puede ser negativa.")
    else:
        pax = previo.get("pax")

    def campo(nombre, tope):
        if nombre in datos:
            return _texto(datos.get(nombre), tope) or None
        return previo.get(nombre)

    return {
        "proveedor": proveedor,
        "precio_centavos": precio,
        "moneda": moneda,
        "motivo": campo("motivo", 400),
        "descripcion": campo("descripcion", 1000),
        "pax": pax,
        "notas": campo("notas", 1000),
    }


def crear(conn, datos, usuario=None):
    """Abre el voucher de un uso pendiente. Devuelve el voucher entero.

    LA FECHA SE PONE SOLA: es la del día en que se solicita, como pidió el lodge. Se
    guarda aparte de la fecha del USO porque no son lo mismo — un viaje de mañana se
    puede pedir hoy, y la factura se cruza contra el día del servicio.
    """
    origen = _texto(datos.get("origen"))
    clave = _texto(datos.get("clave"))
    recurso = _texto(datos.get("recurso"))
    if origen not in ("traslado", "tour") or not clave:
        raise VoucherInvalido("No se sabe de qué servicio es este voucher.")
    if recurso not in RECURSOS:
        raise VoucherInvalido("El servicio es un bote, un guía o un transporte terrestre.")

    ya = conn.execute(
        "SELECT numero FROM voucher_externo WHERE origen = ? AND clave = ? AND recurso = ?",
        (origen, clave, recurso)).fetchone()
    if ya:
        raise VoucherInvalido(
            f"Ese servicio ya tiene el voucher N° {ya['numero']}.")

    ficha = _ficha(datos)
    fecha_uso = _texto(datos.get("fecha_uso"))
    if not fecha_uso:
        raise VoucherInvalido("Falta la fecha del servicio.")

    cur = conn.execute(
        """INSERT INTO voucher_externo
               (numero, recurso, nombre, origen, clave, fecha_uso, detalle,
                fecha, proveedor, precio_centavos, moneda, motivo, descripcion, pax,
                notas, creado_por)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (_tomar_numero(conn), recurso, _texto(datos.get("nombre")) or "EXTERNO",
         origen, clave, fecha_uso, _texto(datos.get("detalle"), 300) or None,
         _texto(datos.get("fecha")) or reloj.hoy().isoformat(),
         ficha["proveedor"], ficha["precio_centavos"], ficha["moneda"],
         ficha["motivo"], ficha["descripcion"], ficha["pax"], ficha["notas"], usuario))
    conn.commit()
    return voucher(conn, cur.lastrowid)


def actualizar(conn, voucher_id, datos, usuario=None):
    """Corrige un voucher ya abierto. El número y el servicio NO se tocan.

    El consecutivo ya viajó en un PDF; y mover un voucher a otro servicio dejaría al
    primero pendiente otra vez sin que nadie se enterara. Para eso se borra y se hace uno
    nuevo, que es visible.
    """
    previo = voucher(conn, voucher_id)
    if not previo:
        raise VoucherInvalido("Ese voucher no existe.")
    ficha = _ficha(datos, previo)
    conn.execute(
        """UPDATE voucher_externo
              SET proveedor = ?, precio_centavos = ?, moneda = ?, motivo = ?,
                  descripcion = ?, pax = ?, notas = ?,
                  editado_por = ?, editado_en = ?
            WHERE id = ?""",
        (ficha["proveedor"], ficha["precio_centavos"], ficha["moneda"], ficha["motivo"],
         ficha["descripcion"], ficha["pax"], ficha["notas"],
         usuario, datetime.datetime.now().isoformat(timespec="seconds"), voucher_id))
    conn.commit()
    return voucher(conn, voucher_id)


def borrar(conn, voucher_id):
    """Borra un voucher. El servicio vuelve a salir como pendiente.

    EL NÚMERO NO SE REUSA, igual que en una boleta de combustible: ese consecutivo está
    en un PDF que el proveedor ya tiene. El siguiente voucher sigue al mayor de todos.
    """
    d = voucher(conn, voucher_id)
    if not d:
        raise VoucherInvalido("Ese voucher no existe.")
    conn.execute("DELETE FROM voucher_externo WHERE id = ?", (voucher_id,))
    conn.commit()
    return {"numero": d["numero"], "proveedor": d["proveedor"]}


def _completar(d, vivos=None):
    """Lo que la pantalla necesita y no está en la fila: la plata legible y si el servicio
    sigue en pie."""
    d["precio"] = (None if d.get("precio_centavos") is None
                   else round(d["precio_centavos"] / 100, 2))
    d["recurso_nombre"] = COMO_SE_LLAMA.get(d.get("recurso"), d.get("recurso"))
    if vivos is not None:
        # SI EL SERVICIO SIGUE ASIGNADO. Se marca en vez de borrar el voucher: el viaje
        # se pidió y probablemente se va a facturar igual, así que hacerlo desaparecer
        # escondería una factura que va a llegar. Pero quien revisa tiene que poder verlo.
        d["sigue_asignado"] = (d.get("origen"), d.get("clave"),
                               d.get("recurso")) in vivos
    return d


def voucher(conn, voucher_id):
    f = conn.execute("SELECT * FROM voucher_externo WHERE id = ?",
                     (voucher_id,)).fetchone()
    return _completar(dict(f)) if f else None


def listar(conn, desde=None, hasta=None, proveedor=None, limite=500):
    """Los vouchers del período. Se filtra por la fecha del SERVICIO, no por la de
    creación: es el día contra el que contabilidad cruza la factura."""
    donde, params = [], []
    if desde:
        donde.append("fecha_uso >= ?")
        params.append(desde)
    if hasta:
        donde.append("fecha_uso <= ?")
        params.append(hasta)
    if proveedor:
        donde.append("LOWER(proveedor) = LOWER(?)")
        params.append(_texto(proveedor))
    sql = "SELECT * FROM voucher_externo"
    if donde:
        sql += " WHERE " + " AND ".join(donde)
    sql += " ORDER BY fecha_uso DESC, numero DESC LIMIT ?"
    filas = [dict(r) for r in conn.execute(
        sql, params + [max(1, min(int(limite or 500), 2000))])]
    if not filas:
        return []
    # Qué servicios siguen asignados, en UNA pasada: preguntarlo voucher por voucher
    # releería las corridas de todo el período una vez por fila.
    rango = (min(f["fecha_uso"] for f in filas), max(f["fecha_uso"] for f in filas))
    vivos = {(u["origen"], u["clave"], u["recurso"]) for u in usos(conn, *rango)}
    return [_completar(f, vivos) for f in filas]


def proveedores(conn):
    """Los nombres que se ofrecen al llenar la ficha y al filtrar.

    LOS DEL CATÁLOGO MÁS LOS YA USADOS. Antes eran solo los usados, así que con cero
    vouchers la lista estaba vacía y no había forma de agregar a nadie: lo reportó el
    lodge. Ahora se dan de alta en el catálogo (ver catalogo_proveedores). Los escritos a
    mano en un voucher siguen saliendo, para no perder a nadie que ya se usó.
    """
    nombres = {}
    for (n,) in conn.execute(
            "SELECT nombre FROM voucher_proveedor WHERE activo = 1"):
        nombres.setdefault(n.casefold(), n)
    for (n,) in conn.execute(
            "SELECT DISTINCT proveedor FROM voucher_externo "
            "WHERE proveedor IS NOT NULL AND proveedor != ''"):
        nombres.setdefault(n.casefold(), n)
    return sorted(nombres.values(), key=str.casefold)


# ---------------------------------------------------------------------------
# El catálogo de proveedores
# ---------------------------------------------------------------------------

def catalogo_proveedores(conn):
    """Todos los del catálogo, activos primero, con cuántos vouchers lleva cada uno."""
    usados = {(r[0] or "").casefold(): r[1] for r in conn.execute(
        "SELECT proveedor, COUNT(*) FROM voucher_externo GROUP BY LOWER(proveedor)")}
    filas = [dict(r) for r in conn.execute(
        "SELECT id, nombre, servicio, contacto, telefono, correo, notas, activo "
        "FROM voucher_proveedor ORDER BY activo DESC, nombre COLLATE NOCASE")]
    for f in filas:
        f["vouchers"] = usados.get(f["nombre"].casefold(), 0)
        f["servicio_nombre"] = COMO_SE_LLAMA.get(f["servicio"]) if f["servicio"] else "Varios"
    return filas


def guardar_proveedor(conn, datos, proveedor_id=None, usuario=None):
    """Da de alta un proveedor o corrige uno. Devuelve la fila guardada.

    Lo único obligatorio es el nombre, y no puede repetirse (sin distinguir mayúsculas):
    dos «Transportes Osa» partirían en dos el reporte de contabilidad de un solo
    proveedor.

    RENOMBRAR NO TOCA LOS VOUCHERS YA HECHOS: el nombre de cada voucher es el que viajó
    en su PDF, y cambiarlo después haría que el papel que tiene el proveedor dijera una
    cosa y la base otra.
    """
    previo = None
    if proveedor_id is not None:
        previo = conn.execute("SELECT * FROM voucher_proveedor WHERE id = ?",
                              (proveedor_id,)).fetchone()
        if not previo:
            raise VoucherInvalido("Ese proveedor no existe.")
        previo = dict(previo)

    def campo(nombre, tope):
        if nombre in datos:
            return _texto(datos.get(nombre), tope) or None
        return (previo or {}).get(nombre)

    nombre = campo("nombre", 160)
    if not nombre:
        raise VoucherInvalido("Falta el nombre del proveedor.")
    servicio = campo("servicio", 20)
    if servicio and servicio not in RECURSOS:
        raise VoucherInvalido("El servicio es bote, guía, terrestre o varios.")
    correo = campo("correo", 160)
    if correo and ("@" not in correo or " " in correo):
        raise VoucherInvalido("El correo no parece un correo.")
    if "activo" in datos:
        activo = 0 if datos["activo"] in (False, 0, "0", "false") else 1
    else:
        activo = previo["activo"] if previo else 1

    otro = conn.execute(
        "SELECT id FROM voucher_proveedor WHERE nombre = ? COLLATE NOCASE AND id != ?",
        (nombre, proveedor_id or 0)).fetchone()
    if otro:
        raise VoucherInvalido(f"Ya hay un proveedor llamado «{nombre}».")

    valores = (nombre, servicio, campo("contacto", 160), campo("telefono", 60), correo,
               campo("notas", 1000), activo)
    if previo is None:
        cur = conn.execute(
            "INSERT INTO voucher_proveedor (nombre, servicio, contacto, telefono, correo, "
            "notas, activo, creado_por) VALUES (?,?,?,?,?,?,?,?)", valores + (usuario,))
        proveedor_id = cur.lastrowid
    else:
        conn.execute(
            "UPDATE voucher_proveedor SET nombre = ?, servicio = ?, contacto = ?, "
            "telefono = ?, correo = ?, notas = ?, activo = ? WHERE id = ?",
            valores + (proveedor_id,))
    conn.commit()
    return dict(conn.execute("SELECT * FROM voucher_proveedor WHERE id = ?",
                             (proveedor_id,)).fetchone())


def reporte(conn, desde=None, hasta=None, proveedor=None):
    """Lo que se le entrega a contabilidad: por proveedor, con su total.

    EL TOTAL DICE LO QUE NO ESTÁ INCLUIDO. Un voucher abierto sin precio —porque se
    acordó después— no suma, y callarlo haría que el total pareciera completo cuando no
    lo está. Es la misma regla que el inventario con los productos sin precio.

    Y SE SEPARA POR MONEDA. Sumar colones con dólares da un número que no existe.
    """
    filas = listar(conn, desde, hasta, proveedor, limite=2000)
    por_prov = {}
    for v in filas:
        p = por_prov.setdefault(v["proveedor"] or "—", {
            "proveedor": v["proveedor"] or "—", "vouchers": 0, "pax": 0,
            "totales": {}, "sin_precio": 0, "numeros": []})
        p["vouchers"] += 1
        p["pax"] += v.get("pax") or 0
        p["numeros"].append(v["numero"])
        if v.get("precio_centavos") is None:
            p["sin_precio"] += 1
        else:
            m = v.get("moneda") or "CRC"
            p["totales"][m] = p["totales"].get(m, 0) + v["precio_centavos"]

    lista = sorted(por_prov.values(),
                   key=lambda p: -sum(p["totales"].values()))
    general = {}
    for p in lista:
        for m, v in p["totales"].items():
            general[m] = general.get(m, 0) + v
    return {
        "desde": desde, "hasta": hasta, "proveedor": proveedor,
        "proveedores": lista,
        "vouchers": len(filas),
        "totales": general,
        "sin_precio": sum(p["sin_precio"] for p in lista),
    }
