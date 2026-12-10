"""Las boletas de solicitud de combustible del hotel.

REEMPLAZA UNA BOLETA DE PAPEL. Se llena a mano, se firma con lapicero y se entrega. Los
campos son los mismos que el papel —fecha, los renglones de producto y «solicitado por»—
porque quien la llena ya los conoce.

LO QUE EL PAPEL NO PUEDE HACER, y es la razón de traerla: sumar. Con las boletas en una
carpeta, «cuánto diésel se pidió en noviembre» es contar a mano hoja por hoja, así que no
se cuenta nunca — y entonces nadie sabe cuánto combustible entra al lodge.

VIVE EN TRANSPORTE Y NO ES UNA PANTALLA PROPIA. Lo pidió el lodge así: «no quiero que sea
tan invasivo, más como una función adicional en ese tab». Es correcto además por su
tamaño: una boleta son seis campos, y una pantalla entera del menú para eso le quitaría
sitio a cosas que se usan todo el día.
"""
import datetime
import re
import reloj

# LOS RENGLONES DEL PAPEL, en su orden. Vienen puestos al abrir una boleta nueva para que
# llenarla sea escribir números, igual que en el papel.
#
# SON UN PUNTO DE PARTIDA, NO UNA LISTA CERRADA: en la foto de la boleta del lodge hay un
# renglón agregado a mano con lapicero encima del primero. Se puede agregar cualquier
# otro, y el que se agregue queda ofrecido la próxima vez (ver `productos`).
#
# LAS TANQUETAS VAN AL FINAL, después de las pichingas. Las pichingas son lo de todos los
# días —se piden de a diez o quince— y las tanquetas son el pedido grande, el que se hace
# de vez en cuando. Poniéndolas arriba, el renglón que casi nadie llena quedaría primero.
#
# Y LLEVAN SU MEDIDA EN EL NOMBRE como todos los demás, que es de donde la lee
# `galones_por_unidad`. Por eso el número que se escribe en una tanqueta son TANQUETAS,
# no galones: un «1» son 277 galones y un «0.5» son 138.5. Es la misma regla de la
# pichinga, y es lo que permite que el total del período sume unas con otras.
RENGLONES = (
    "Diesel pichinga 20 gls",
    "Gasolina regular / pichinga 20 gls",
    "Gasolina regular pichinga 18 gls",
    "Gasolina regular pichinga 15 gls",
    "Diesel tanqueta 277 gls",
    "Gasolina regular tanqueta 277 gls",
)


class BoletaInvalida(Exception):
    """Lo que llegó no se puede guardar como boleta."""


# EL NÚMERO QUE SE ESCRIBE SON PICHINGAS, NO GALONES. Lo confirmó el lodge mirando su
# propia boleta: el «8» del renglón «Gasolina regular pichinga 18 gls» son ocho pichingas
# de dieciocho galones, o sea 144 galones.
#
# Por eso el tamaño vive en el NOMBRE del renglón y se lee de ahí. Guardarlo en una
# columna aparte obligaría a mantener las dos cosas de acuerdo, y el día que alguien
# escribiera un renglón nuevo a mano —que es lo que el lodge hace— el tamaño quedaría
# vacío o, peor, con el de otro producto.
_GALONES = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:gls?\b|galones?\b)", re.IGNORECASE)


def galones_por_unidad(producto):
    """Cuántos galones trae una pichinga de ese renglón. None si el nombre no lo dice.

    NONE Y NO CERO: un renglón escrito a mano puede no traer la medida, y suponerle cero
    galones haría que desapareciera del total sin decir nada. Suponerle un tamaño sería
    peor: inventaría combustible que nadie pidió.
    """
    hallados = _GALONES.findall(str(producto or ""))
    if not hallados:
        return None
    try:
        # El ÚLTIMO, que es el pegado a «gls»: «Diesel 2 pichingas 20 gls» son de 20.
        return float(hallados[-1].replace(",", "."))
    except ValueError:
        return None


def _texto(valor):
    return " ".join(str(valor or "").split())


def siguiente_numero(conn):
    """El consecutivo de la próxima boleta.

    SIGUE AL ÚLTIMO y no empieza de uno: quien entrega el combustible lee ese número en
    el papel, y que el sistema arranque en «1» haría que convivieran dos numeraciones.
    """
    ultimo = conn.execute("SELECT MAX(numero) FROM comb_boleta").fetchone()[0]
    return (ultimo or 0) + 1


def crear(conn, datos, usuario=None):
    """Guarda una boleta. Devuelve la boleta entera.

    SE GUARDA SOLO LO QUE TIENE CANTIDAD. El papel se entrega con renglones en blanco
    —casi siempre se pide uno o dos productos, no los cuatro— y guardar ceros haría que
    la suma por tipo contara boletas que no pidieron nada de ese producto.
    """
    fecha = _texto(datos.get("fecha")) or reloj.hoy().isoformat()
    lineas = []
    for i, l in enumerate(datos.get("lineas") or []):
        producto = _texto(l.get("producto"))
        bruto = l.get("cantidad")
        if not producto or bruto in (None, ""):
            continue
        try:
            cantidad = float(str(bruto).replace(",", ".").strip())
        except (TypeError, ValueError):
            raise BoletaInvalida(f"«{producto}»: la cantidad no se entiende.")
        if cantidad <= 0:
            continue
        lineas.append((producto, cantidad, i))
    if not lineas:
        raise BoletaInvalida(
            "La boleta no pide nada: poné la cantidad de al menos un producto.")

    numero = siguiente_numero(conn)
    cur = conn.execute(
        """INSERT INTO comb_boleta (numero, fecha, solicitado_por, observaciones,
               creado_por)
           VALUES (?,?,?,?,?)""",
        (numero, fecha, _texto(datos.get("solicitado_por")) or None,
         _texto(datos.get("observaciones")) or None, usuario))
    boleta_id = cur.lastrowid
    for producto, cantidad, orden in lineas:
        conn.execute(
            "INSERT INTO comb_linea (boleta_id, producto, cantidad, orden) "
            "VALUES (?,?,?,?)", (boleta_id, producto, cantidad, orden))
    conn.commit()
    return boleta(conn, boleta_id)


def boleta(conn, boleta_id):
    """Una boleta entera, con sus renglones."""
    f = conn.execute("SELECT * FROM comb_boleta WHERE id = ?", (boleta_id,)).fetchone()
    if not f:
        return None
    d = dict(f)
    d["lineas"] = [dict(r) for r in conn.execute(
        "SELECT producto, cantidad FROM comb_linea WHERE boleta_id = ? "
        "ORDER BY orden, id", (boleta_id,))]
    return d


def listar(conn, desde=None, hasta=None, limite=300):
    """Las boletas del período, con sus renglones.

    Las líneas vienen en UNA consulta y no una por boleta: la pantalla pinta la lista
    entera, y con una consulta por fila sería una pantalla que tarda más cuanto más
    trabajo haya.
    """
    donde, params = [], []
    if desde:
        donde.append("fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("fecha <= ?")
        params.append(hasta)
    sql = "SELECT * FROM comb_boleta"
    if donde:
        sql += " WHERE " + " AND ".join(donde)
    sql += " ORDER BY fecha DESC, numero DESC LIMIT ?"
    filas = [dict(r) for r in conn.execute(
        sql, params + [max(1, min(int(limite or 300), 1000))])]
    if not filas:
        return []
    marcas = ",".join("?" for _ in filas)
    por_boleta = {}
    for r in conn.execute(
            f"""SELECT boleta_id, producto, cantidad FROM comb_linea
                 WHERE boleta_id IN ({marcas}) ORDER BY orden, id""",
            [f["id"] for f in filas]):
        por_boleta.setdefault(r["boleta_id"], []).append(dict(r))
    for f in filas:
        f["lineas"] = por_boleta.get(f["id"], [])
    return filas


def totales(conn, desde=None, hasta=None):
    """Cuánto se pidió de cada producto en el período. Es la razón de digitalizar esto.

    SE AGRUPA POR EL NOMBRE DEL RENGLÓN, que es donde vive la medida —«Diesel pichinga 20
    gls»— y es como lo lee quien llena la boleta. Agrupar por «diésel» a secas juntaría
    pichingas de 20 con pichingas de 15 en un número que no quiere decir nada.

    Y VA TAMBIÉN EN GALONES, porque lo que se escribe son PICHINGAS: ocho pichingas de 18
    son 144 galones, y «8» no se puede comparar con «5» de otra medida. El galón es la
    única unidad en que los renglones se pueden sumar entre sí.
    """
    donde, params = [], []
    if desde:
        donde.append("b.fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("b.fecha <= ?")
        params.append(hasta)
    sql = """SELECT l.producto, SUM(l.cantidad) AS cantidad,
                    COUNT(DISTINCT b.id) AS boletas
               FROM comb_linea l JOIN comb_boleta b ON b.id = l.boleta_id"""
    if donde:
        sql += " WHERE " + " AND ".join(donde)
    sql += " GROUP BY l.producto ORDER BY SUM(l.cantidad) DESC"
    salida = []
    for r in conn.execute(sql, params):
        d = dict(r)
        por_unidad = galones_por_unidad(d["producto"])
        d["galones_por_unidad"] = por_unidad
        d["galones"] = (round(d["cantidad"] * por_unidad, 2)
                        if por_unidad is not None else None)
        salida.append(d)
    # De más galones a menos: lo que más combustible se llevó se mira primero. Los que no
    # dicen su medida van al final, porque no se pueden comparar con los demás.
    salida.sort(key=lambda x: (x["galones"] is None, -(x["galones"] or 0)))
    return salida


def resumen(conn, desde=None, hasta=None):
    """El total del período en galones, y qué quedó fuera de esa cuenta.

    LO QUE NO ENTRA SE DICE. Un renglón escrito a mano sin la medida —«diesel extra»— no
    se puede pasar a galones, y sumarlo como cero haría que el total pareciera completo
    cuando no lo está. Es la misma regla que el inventario con los productos sin precio.
    """
    filas = totales(conn, desde, hasta)
    con_medida = [f for f in filas if f["galones"] is not None]
    return {
        "productos": filas,
        "galones": round(sum(f["galones"] for f in con_medida), 2),
        "sin_medida": [f["producto"] for f in filas if f["galones"] is None],
        "boletas": conn.execute(
            "SELECT COUNT(*) FROM comb_boleta WHERE 1=1"
            + (" AND fecha >= ?" if desde else "")
            + (" AND fecha <= ?" if hasta else ""),
            [x for x in (desde, hasta) if x]).fetchone()[0],
    }


def productos(conn):
    """Los renglones que ofrecer: los del papel más los que ya se escribieron.

    SALE DE LO QUE SE USÓ y no solo de la lista fija: el lodge agrega renglones a mano
    —en la foto hay uno escrito con lapicero—, y escribirlo una vez tiene que alcanzar
    para que aparezca la próxima. Es lo mismo que hacen las bodegas en la ficha de un
    producto.
    """
    vistos, salida = set(), []
    usados = [r[0] for r in conn.execute(
        "SELECT DISTINCT producto FROM comb_linea ORDER BY producto")]
    for p in list(RENGLONES) + usados:
        clave = p.strip().lower()
        if clave and clave not in vistos:
            vistos.add(clave)
            salida.append(p)
    return salida


def borrar(conn, boleta_id):
    """Borra una boleta. Para la que se creó por error.

    NO SE REUSA EL NÚMERO. El consecutivo se lee en el papel que alguien ya tiene en la
    mano: reutilizarlo haría que dos boletas distintas llevaran el mismo número, y la que
    se entregó seguiría existiendo fuera del sistema.
    """
    d = boleta(conn, boleta_id)
    if not d:
        raise BoletaInvalida("Esa boleta no existe.")
    conn.execute("DELETE FROM comb_linea WHERE boleta_id = ?", (boleta_id,))
    conn.execute("DELETE FROM comb_boleta WHERE id = ?", (boleta_id,))
    conn.commit()
    return {"numero": d["numero"], "lineas": len(d["lineas"])}
