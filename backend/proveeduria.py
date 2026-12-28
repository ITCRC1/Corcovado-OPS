"""Proveeduría: el inventario del lodge.

QUÉ REEMPLAZA. Una hoja de cálculo de 19 pestañas («INVENTARIO CWL»). De esas 19, solo
cuatro tienen datos —el historial de movimientos, los productos, los proveedores y el
plan de cuentas—; las otras quince son vistas calculadas con SUMIFS sobre el historial.
Las nueve «INV_<área>» son literalmente la misma fórmula con el departamento cambiado.

De ahí la regla que ordena todo este módulo: EL STOCK NO ES UN DATO, ES UNA RESTA. No se
guarda en ninguna columna. En el momento en que existiera una columna `stock` y además el
libro de movimientos, los dos dirían cosas distintas y no habría forma de saber cuál
creer — que es exactamente lo que ya le pasa a la hoja consigo misma (ver `revisiones`).

LA FÓRMULA ES LA DE LA HOJA, sin cambiarla:

    stock = Σ(entradas RECIBIDAS de ese código en ese departamento)
          − Σ(salidas de ese código en ese departamento)

La asimetría es de la hoja y es correcta: una orden de compra pedida y no llegada no es
mercadería que haya en la bodega, pero una salida es una salida en cuanto se anota.

POR QUÉ MERECE DEJAR DE SER UNA HOJA. Por una sola cosa, y es la que Excel no puede
hacer: el pedido sugerido depende de la OCUPACIÓN, y en la hoja la ocupación es un número
escrito a mano en `INVENTARIO_GENERAL!C1`. Esta aplicación ya sabe la ocupación real, día
por día, y además cuántos desayunan, cuántos cenan en cada restaurante y cuánta ropa entra
a lavandería. Todo lo demás —registrar, sumar, imprimir— la hoja lo hacía bien.
"""
import datetime
import json
import os
import re
import reloj

# ---------------------------------------------------------------------------
# Los datos del lodge que van en la orden de compra
# ---------------------------------------------------------------------------
#
# Salen de la cabecera de la pestaña «Orden de compra» de la hoja, que es la que el
# proveedor recibe hoy. Van aquí como valores por defecto y se pueden cambiar sin tocar
# el código: si el lodge se muda o cambia el teléfono, se edita el archivo de
# configuración y la orden siguiente ya sale bien.
CONFIG_POR_DEFECTO = {
    "razon_social": "Corcovado Wilderness Lodge",
    "cedula_juridica": "3-102-865727",
    "direccion": ("Puntarenas, Osa, Sierpe, 400 metros Este de Estación Playa "
                  "San Pedrillo."),
    # EL CORREO QUE VA IMPRESO EN LA ORDEN: a donde el proveedor responde. Es la cuenta
    # de proveeduría, que es la que lleva las órdenes y la que las recibe.
    "correo": "proveduria.cwl@gmail.com",
    # Y A DÓNDE LLEGA LA ORDEN cuando el sistema la manda sola. NO es la misma: la de
    # arriba se imprime para el proveedor, ésta es la bandeja del lodge donde se reciben
    # las órdenes generadas. Separadas a propósito — juntarlas en un solo campo fue un
    # error y acabó apuntando las órdenes a una cuenta que nadie abre.
    #
    # Hoy es la misma que la de arriba, y aun así va en su propio campo: una es lo que
    # el proveedor ve impreso y la otra es a dónde manda el sistema. El día que quieran
    # que las órdenes lleguen a otra bandeja —contabilidad, un archivo— se cambia una
    # sola y la otra se queda donde está.
    #
    # SE PUEDE EDITAR DESDE LA PANTALLA, y eso importa más que el valor: en una sola
    # conversación esta dirección se corrigió tres veces. Teniéndola solo aquí, cada
    # corrección es un cambio de código y un despliegue.
    "correo_ordenes": "proveduria.cwl@gmail.com",
    "telefono1": "+506 86756555",
    "telefono2": "+506 84257901",
    # A dónde se le dice al proveedor que entregue. No es la misma que la de arriba: la
    # mercadería no llega al lodge, llega al muelle de Sierpe y de ahí sube en bote.
    "direccion_entrega": ("Puntarenas, Osa, Sierpe, Hacienda Corcovado, 50 metros oeste "
                          "del Hotel Oleaje Sereno (Perla del Sur), mano izquierda, "
                          "tapia color blanco con negro."),
}

_CONFIG_PATH = os.path.join(
    os.environ.get("HOTEL_DATA_DIR")
    or os.path.join(os.path.dirname(__file__), "..", "data"),
    "config_proveeduria.json")


def cargar_config():
    """Los datos del lodge para la orden de compra, con lo guardado encima."""
    cfg = dict(CONFIG_POR_DEFECTO)
    try:
        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            guardado = json.load(f)
        if isinstance(guardado, dict):
            cfg.update({k: v for k, v in guardado.items() if k in CONFIG_POR_DEFECTO})
    except (OSError, ValueError):
        pass
    return cfg


def guardar_config(cambios):
    cfg = cargar_config()
    cfg.update({k: normalizar_texto(v) for k, v in (cambios or {}).items()
                if k in CONFIG_POR_DEFECTO})
    os.makedirs(os.path.dirname(_CONFIG_PATH), exist_ok=True)
    with open(_CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


# Los tipos de documento que mueven inventario, tal como los escribe la hoja.
TIPOS = ("ORDEN DE COMPRA", "ORDEN INTERNA", "AJUSTE INVENTARIO", "MERMA",
         "NOTA DE CREDITO")

# EL CAMINO DE UNA ORDEN DE COMPRA, de punta a punta.
#
# Los tres de los extremos son los de la hoja y se respetan tal cual: 493 órdenes
# importadas los usan. Los dos del medio los agrega la trazabilidad de la compra externa,
# y van donde la mercadería está de verdad: facturada, verificada en el punto de entrega
# (Hacienda), y recién entonces en la bodega del lodge.
#
# SOLO EL ÚLTIMO CUENTA COMO EXISTENCIAS, y es lo que hace que agregar los del medio no
# toque la fórmula del stock: todo lo que no es «Recibido» ya contaba como «en camino».
# Una orden verificada en Hacienda es mercadería que existe y que todavía no está en la
# bodega — que es exactamente lo que va en el bote.
#
# «FACTURADA» SE QUITÓ. Lo pidió el lodge. No era un sitio donde la mercadería estuviera:
# la factura llega por correo días antes o viene en la mano del transportista, así que el
# paso se saltaba casi siempre y una orden podía estar verificada en Hacienda sin haber
# pasado por él. Un paso que se saltea no mide nada, y encima hacía que el camino
# enseñara cuatro casillas donde solo tres son sitios de verdad. El número de factura NO
# se perdió: se sigue escribiendo al dar cualquier paso y se guarda en el documento y en
# el paso, que es donde se busca cuando hay que reclamar.
ESTADOS = ("Solicitado", "Pendiente de Ingreso", "En Hacienda", "Recibido")
ESTADO_EN_BODEGA = "Recibido"

# Los pasos que alguien da desde la pantalla, en orden. «Solicitado» no está porque no es
# un paso —es como nace la orden— y «Pendiente de Ingreso» ya tiene su propio botón.
PASOS = ("En Hacienda", ESTADO_EN_BODEGA)

# Qué quiere decir cada paso, para que la pantalla no tenga que repetirlo.
QUE_ES_CADA_PASO = {
    "En Hacienda": "Primer filtro: se verificó en el punto de entrega",
    ESTADO_EN_BODEGA: "Visto bueno de la bodega del lodge — entra al inventario",
}

# CÓMO SE LLAMA CADA ESTADO EN LA PANTALLA. Vive aquí, al lado de la lista, porque es la
# misma cosa dicha para quien mira: escrito en el navegador, agregar o quitar un estado
# obligaba a acordarse de dos sitios — y no pasó: «Facturada» y «En Hacienda» no estaban
# en la pantalla, así que una orden verificada en Hacienda se enseñaba como «solicitada».
ETIQUETA_DE_ESTADO = {
    "Solicitado": "solicitada",
    "Pendiente de Ingreso": "pedida al proveedor",
    "En Hacienda": "verificada en Hacienda",
    ESTADO_EN_BODEGA: "recibida",
}

# QUÉ PERMISO PIDE CADA PASO. Lo pidió el lodge: «quien verifica en Hacienda no puede
# darse el visto bueno en bodega». Con un solo permiso para todo, el doble filtro es
# decorativo — la misma persona marca los dos pasos y nadie revisó nada.
#
# VIVE AQUÍ y no en main.py porque es una regla de cómo funciona una orden de compra, no
# de cómo se sirve una petición. Y porque la pantalla también necesita saberla: un botón
# que al tocarlo contesta que no es un botón muerto, y en esta misma pantalla ya hubo uno.
PERMISO_DE_CADA_PASO = {
    "En Hacienda": "pv_hacienda",
    ESTADO_EN_BODEGA: "pv_bodega",
}


def _posicion(estado):
    """Cuán avanzada está una línea. -1 si el estado no se reconoce."""
    try:
        return ESTADOS.index(estado)
    except ValueError:
        return -1

ENTRA, SALE = 1, -1


def centimos(valor):
    """Un precio a céntimos enteros. None si no hay precio.

    EN ENTEROS porque 395 de los 1.464 productos de la hoja vienen sin precio y los que
    sí lo traen tienen decimales: sumando en coma flotante, la inversión total no cuadra
    con la suma de cada línea. Es lo mismo que ya se hace con los precios de lavandería.
    """
    if valor is None or valor == "":
        return None
    try:
        return int(round(float(str(valor).replace(",", ".").strip()) * 100))
    except (TypeError, ValueError):
        return None


def _plata(centavos):
    """Céntimos a «₡5.279», para los avisos que lee una persona.

    Un cambio de precio contado en céntimos —«de 527900 a 610000»— no lo revisa nadie, y
    el aviso existe justamente para que lo revisen.
    """
    if centavos is None:
        return "sin precio"
    return "₡{:,.2f}".format(centavos / 100).replace(",", "·").replace(".", ",").replace("·", ".")


def normalizar_codigo(valor):
    """El código de un producto, comparable.

    Excel guarda los códigos numéricos como números, así que «108194» vuelve como
    «108194.0». Sin esto, el mismo producto es dos productos distintos según de qué
    pestaña venga, y el stock se parte en dos mitades que nadie suma.
    """
    texto = "" if valor is None else str(valor).strip()
    if texto.endswith(".0") and texto[:-2].replace("-", "").isdigit():
        texto = texto[:-2]
    return texto.upper()


def normalizar_texto(valor):
    return " ".join(str(valor or "").split())


def signo_de(valor):
    """«INGRESO»/«Ingreso» -> +1, «SALIDA»/«Salida» -> -1. None si no se entiende.

    SE GUARDA EL SIGNO Y NO EL TEXTO. En la hoja el tipo viene escrito de dos formas
    —«INGRESO» y «Ingreso» (308 filas), «SALIDA» y «Salida» (73)— y a Excel le da igual
    porque SUMIFS no distingue mayúsculas. Portado tal cual a SQL, esas 381 filas
    desaparecerían del stock sin dar ningún error: el inventario diría de menos y nadie
    sabría por qué. Con un signo numérico el problema no puede volver.
    """
    t = normalizar_texto(valor).upper()
    if t.startswith("INGRESO") or t in ("ENTRADA", "COMPRA"):
        return ENTRA
    if t.startswith("SALIDA") or t in ("CONSUMO", "EGRESO"):
        return SALE
    return None


def fecha_iso(valor):
    """La fecha de un movimiento en ISO. '' si no se entiende."""
    if isinstance(valor, datetime.datetime):
        return valor.date().isoformat()
    if isinstance(valor, datetime.date):
        return valor.isoformat()
    texto = normalizar_texto(valor)
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.datetime.strptime(texto[:19], formato).date().isoformat()
        except ValueError:
            continue
    return ""


# ---------------------------------------------------------------------------
# Las existencias
# ---------------------------------------------------------------------------

def existencias(conn, departamento=None, buscar=None, solo_con_stock=False,
                desglosar=False):
    """Lo que hay en bodega hoy. UNA fila por producto en el general; una fila por
    producto Y departamento cuando se pide el de un departamento.

    CADA DEPARTAMENTO LLEVA SU INVENTARIO APARTE, además del general — lo recordó el
    lodge y es como funciona la hoja: nueve pestañas «INV_<área>» más
    «INVENTARIO_GENERAL». Y el general NO es la lista de las nueve pegadas: es una fila
    por producto con todos sus departamentos sumados. Medido en la hoja: 1.464 filas en
    el general —exactamente el número de productos— contra 532 en RESTAURANTE y 338 en
    BAR. Si el general repitiera el mismo producto una vez por departamento, la pantalla
    enseñaría el aceite cuatro veces y la inversión total saldría bien pero ilegible.

    EN UNA SOLA FUNCIÓN las dos vistas, y aquí está el porqué: en la hoja esta cuenta
    está escrita diez veces, una por pestaña, y ya se separaron — «pedido sugerido» tiene
    TRES fórmulas distintas según dónde se mire. Es el fallo que este sistema lleva
    cuatro arreglos persiguiendo: una regla escrita dos veces acaba diciendo dos cosas.
    """
    # `desglosar` pide el detalle por bodega SIN filtrar por una: es lo que necesita la
    # revisión de stocks negativos, porque un departamento puede estar en rojo mientras
    # el general da positivo, y el que tiene que cuadrar la bodega es el departamento.
    por_departamento = bool(departamento) or desglosar
    donde, params = [], []
    if departamento:
        donde.append("m.departamento = ?")
        params.append(departamento)
    if buscar:
        donde.append("(m.codigo LIKE ? OR UPPER(COALESCE(p.descripcion, m.descripcion))"
                     " LIKE ?)")
        aguja = f"%{normalizar_texto(buscar).upper()}%"
        params += [aguja, aguja]
    filtro = (" WHERE " + " AND ".join(donde)) if donde else ""

    # En el general el departamento que se enseña es el del CATÁLOGO —a qué área
    # pertenece el producto—, no el del movimiento: el movimiento tiene uno por cada
    # bodega que lo tocó, y en una fila que los suma no hay un solo valor que sea cierto.
    columna_depto = "m.departamento" if por_departamento else "p.departamento"
    agrupar = "m.codigo, m.departamento" if por_departamento else "m.codigo"

    # El CASE es la fórmula de la hoja, entera y en un solo sitio: una entrada cuenta
    # SOLO si el documento está recibido; una salida cuenta siempre.
    filas = [dict(r) for r in conn.execute(f"""
        SELECT m.codigo,
               {columna_depto} AS departamento,
               COALESCE(p.descripcion, MAX(m.descripcion)) AS descripcion,
               p.unidad,
               p.valor_unitario,
               p.id AS producto_id,
               COUNT(DISTINCT m.departamento) AS bodegas,
               -- LO QUE LA BODEGA CONTÓ, y si no contó nada, lo que la orden pedía.
               -- Es la misma regla que el ajuste de inventario: lo contado es el dato.
               -- Si se pidieron 10 y llegaron 9, en la bodega hay 9 — y el 1 que falta
               -- queda escrito en la línea para sustentar la nota de crédito.
               SUM(CASE WHEN m.signo = 1 AND m.estado = '{ESTADO_EN_BODEGA}'
                        THEN COALESCE(m.cantidad_recibida, m.cantidad) ELSE 0 END)
                   AS entradas,
               SUM(CASE WHEN m.signo = -1 THEN m.cantidad ELSE 0 END) AS salidas,
               SUM(CASE WHEN m.signo = 1 AND m.estado != '{ESTADO_EN_BODEGA}'
                        THEN m.cantidad ELSE 0 END) AS en_camino
          FROM pv_movimiento m
          LEFT JOIN pv_producto p ON p.codigo = m.codigo
          {filtro}
         GROUP BY {agrupar}
         ORDER BY COALESCE(p.descripcion, MAX(m.descripcion))""", params)]

    salida = []
    for f in filas:
        f["stock"] = round((f["entradas"] or 0) - (f["salidas"] or 0), 3)
        if solo_con_stock and not f["stock"]:
            continue
        precio = f["valor_unitario"]
        f["inversion"] = int(round(precio * f["stock"])) if precio is not None else None
        # SIN PRECIO NO SE INVENTA UNO. 395 de los 1.464 productos de la hoja vienen sin
        # valor unitario; poniéndoles cero, la inversión total del lodge saldría más baja
        # de lo que es y nadie vería que falta un dato — diría «0» con toda seguridad.
        f["sin_precio"] = precio is None
        f["huerfano"] = f["producto_id"] is None
        salida.append(f)
    return salida


def resumen(filas):
    """Los totales de una lista de existencias, para la cabecera de la pantalla."""
    con_precio = [f for f in filas if f["inversion"] is not None]
    return {
        "productos": len(filas),
        "con_stock": sum(1 for f in filas if f["stock"] > 0),
        "en_cero": sum(1 for f in filas if f["stock"] == 0),
        "negativos": sum(1 for f in filas if f["stock"] < 0),
        "inversion": sum(f["inversion"] for f in con_precio),
        # Cuántos quedan fuera del total, para que la cifra no se lea como completa.
        "sin_precio": sum(1 for f in filas if f["sin_precio"]),
    }


def departamentos(conn):
    """Los departamentos que tienen movimiento, para los botones de la pantalla."""
    return [r[0] for r in conn.execute(
        """SELECT DISTINCT departamento FROM pv_movimiento
            WHERE departamento IS NOT NULL AND departamento != ''
            ORDER BY departamento""")]


# ---------------------------------------------------------------------------
# Registrar movimientos: lo que se hace a diario
# ---------------------------------------------------------------------------

# Lo que se puede registrar desde la pantalla. La ORDEN DE COMPRA no está: tiene su
# propio ciclo —proveedor, cuenta contable, factura, recibido a medias— y es la fase
# siguiente. Meterla aquí a medias sería peor que no tenerla.
# EL INVENTARIO INICIAL ES SU PROPIO TIPO, y no un ajuste más. Los dos dejan el stock en
# lo contado —la cuenta es la misma— pero no son la misma cosa y confundirlos cuesta caro
# en los dos sentidos:
#
#   · Un AJUSTE es una corrección: apareció una caja olvidada, faltaba registrar una
#     compra. La diferencia es noticia y hay que mirarla.
#   · Un INVENTARIO INICIAL no corrige nada. Declara desde dónde se empieza a contar, y
#     su «diferencia» contra lo que hubiera antes no significa absolutamente nada —es la
#     distancia hasta un punto de partida que todavía no existía—.
#
# Mezclados, el arranque de un período aparecería como el mayor ajuste del año y
# enterraría los ajustes de verdad, que son los que hay que revisar. Ninguno de los dos
# entra en el consumo (ver TIPOS_DE_CONSUMO): no se gastó nada, se contó.
TIPO_INICIAL = "INVENTARIO INICIAL"

TIPOS_QUE_SE_REGISTRAN = ("ORDEN INTERNA", "AJUSTE INVENTARIO", "MERMA", TIPO_INICIAL)

# Los que se escriben diciendo LO QUE SE CONTÓ y no la diferencia. Quien cuenta la bodega
# tiene delante doce latas, no «menos tres»: pedirle que reste es pedirle una cuenta que
# el sistema hace mejor, y una resta mal hecha en un inventario no se descubre hasta el
# conteo siguiente.
TIPOS_QUE_SE_CUENTAN = ("AJUSTE INVENTARIO", TIPO_INICIAL)

ORIGEN_HOJA, ORIGEN_APP = "HOJA", "APP"


def siguiente_numero(conn):
    """El número que le toca al próximo documento.

    SIGUE LA NUMERACIÓN QUE YA HAY, no empieza de uno: quien lleva la bodega lee ese
    número en el papel y en la hoja, y que la aplicación arranque en «1» haría que
    convivieran dos series y hubiera que preguntar de cuál es cada documento.

    El choque con la hoja no puede pasar aunque después se reimporte: el origen entra en
    la llave (ver schema.sql).
    """
    fila = conn.execute(
        "SELECT MAX(CAST(numero AS INTEGER)) FROM pv_documento "
        "WHERE numero GLOB '[0-9]*'").fetchone()
    return str((fila[0] or 0) + 1)


def _producto(conn, codigo):
    return conn.execute(
        "SELECT * FROM pv_producto WHERE codigo = ?",
        (normalizar_codigo(codigo),)).fetchone()


# ---------------------------------------------------------------------------
# El catálogo: dar de alta, corregir y dar de baja productos
# ---------------------------------------------------------------------------
# HASTA AHORA EL CATÁLOGO SOLO ENTRABA POR LA HOJA. Un producto nuevo obligaba a abrir el
# Excel, agregarlo e importar otra vez el archivo entero — o sea que en la práctica no se
# agregaba, y la salida se registraba contra un código parecido. Es la misma razón por la
# que `registrar` se niega a crear la ficha sola: lo que hacía falta no era inventar el
# producto, era poder crearlo a propósito.

def guardar_producto(conn, datos, usuario=None):
    """Crea un producto o corrige su ficha. Devuelve (ficha, avisos).

    `datos` lleva codigo, descripcion, unidad, departamento, area, precio y proveedor_id.
    Con `codigo_anterior` distinto del código, renombra.

    RENOMBRAR ARRASTRA EL HISTORIAL. El código del producto se guarda COMO TEXTO en cada
    movimiento y en cada nivel de bodega, no como una referencia: cambiarlo solo en la
    ficha dejaría el stock colgado del código viejo, que ya no tiene ficha. Ese problema
    existe y está medido —68 códigos de movimiento sin ficha en la hoja del lodge—, y no
    hay que fabricar más.
    """
    codigo = normalizar_codigo(datos.get("codigo"))
    if not codigo:
        raise ValueError("Falta el código del producto.")
    descripcion = normalizar_texto(datos.get("descripcion"))
    if not descripcion:
        raise ValueError("Falta la descripción: un código suelto no lo reconoce nadie.")

    anterior = normalizar_codigo(datos.get("codigo_anterior"))
    actual = _producto(conn, anterior) if anterior else None
    if anterior and not actual:
        raise ValueError(f"No existe ningún producto con el código «{anterior}».")

    # El código es único. Si choca con OTRO producto, se dice cuál: casi siempre es que
    # el producto ya existía y se estaba por crear un duplicado.
    choque = _producto(conn, codigo)
    if choque and (not actual or choque["id"] != actual["id"]):
        raise ValueError(
            f"Ya hay un producto con el código «{codigo}»: {choque['descripcion']}. "
            "Usá ese, o poné otro código.")

    campos = {
        "codigo": codigo,
        "descripcion": descripcion,
        "unidad": normalizar_texto(datos.get("unidad")).upper() or None,
        "departamento": normalizar_texto(datos.get("departamento")).upper() or None,
        "area": normalizar_texto(datos.get("area")).upper() or None,
        "valor_unitario": centimos(datos.get("precio")),
        "proveedor_id": datos.get("proveedor_id") or None,
        "activo": 1 if datos.get("activo", 1) else 0,
        # CORREGIRLA AQUÍ LA HACE DE LA APLICACIÓN, aunque hubiera venido de la hoja. Si
        # siguiera siendo «de la hoja», la próxima importación la borraría y la volvería a
        # crear como estaba, y la corrección desaparecería sin que nada lo dijera — que es
        # justo la trampa que esta columna existe para quitar. Es la misma regla que ya
        # tienen los niveles: manda lo que puso la persona.
        "origen": ORIGEN_APP,
    }

    avisos = []
    if actual:
        conn.execute(
            """UPDATE pv_producto SET codigo = :codigo, descripcion = :descripcion,
                   unidad = :unidad, departamento = :departamento, area = :area,
                   valor_unitario = :valor_unitario, proveedor_id = :proveedor_id,
                   activo = :activo, origen = :origen
                 WHERE id = :id""", dict(campos, id=actual["id"]))
        if actual["origen"] != ORIGEN_APP:
            avisos.append(
                "Esta ficha venía de la hoja. Corregida aquí, la próxima importación ya "
                "no la pisa — manda lo que acabás de poner.")
        if codigo != anterior:
            movidos = conn.execute(
                "UPDATE pv_movimiento SET codigo = ? WHERE codigo = ?",
                (codigo, anterior)).rowcount
            conn.execute("UPDATE pv_nivel SET codigo = ? WHERE codigo = ?",
                         (codigo, anterior))
            avisos.append(
                f"El código pasó de «{anterior}» a «{codigo}» y se cambió también en "
                f"{movidos} movimiento(s), para que el stock no quede colgado del viejo.")
    else:
        conn.execute(
            """INSERT INTO pv_producto (codigo, descripcion, unidad, departamento, area,
                   valor_unitario, proveedor_id, activo, origen)
               VALUES (:codigo, :descripcion, :unidad, :departamento, :area,
                   :valor_unitario, :proveedor_id, :activo, :origen)""", campos)
    conn.commit()
    if not campos["valor_unitario"]:
        avisos.append("Queda sin precio. El pedido sugerido no va a poder decir cuánto "
                      "cuesta, y la orden de compra va a salir con ese renglón en blanco.")
    return dict(_producto(conn, codigo)), avisos


def revisar_conteo(conn, lineas):
    """Qué cambiaría si se aplicara este conteo. No escribe nada.

    UN ARCHIVO QUE REESCRIBE EL INVENTARIO ENTERO NO SE APLICA A CIEGAS. Un conteo se pasa
    a Excel de noche y con sueño; la columna equivocada, una bodega mal escrita o un
    archivo del mes pasado dejan el inventario en cualquier cosa, y la forma de darse
    cuenta sería encontrar la bodega vacía. Así que primero se dice qué va a pasar —cuánto
    sube, cuánto baja y qué no se reconoce— y alguien lo mira antes de apretar.

    Devuelve las líneas con su diferencia, los códigos que no están en el catálogo y las
    bodegas que no se conocen, con el total de lo que se movería en cada una.
    """
    bodegas_conocidas = {r[0] for r in conn.execute(
        "SELECT DISTINCT departamento FROM pv_movimiento WHERE departamento IS NOT NULL")}
    bodegas_conocidas |= {r[0] for r in conn.execute(
        "SELECT DISTINCT departamento FROM pv_producto WHERE departamento IS NOT NULL")}

    stock_por_bodega, salida, sin_ficha, bodegas_raras = {}, [], [], set()
    nuevos = []
    for l in lineas:
        bodega = normalizar_texto(l.get("bodega")).upper()
        codigo = normalizar_codigo(l.get("codigo"))
        if bodega not in stock_por_bodega:
            stock_por_bodega[bodega] = {
                f["codigo"]: f["stock"] for f in existencias(conn, departamento=bodega)}
        prod = _producto(conn, codigo)
        try:
            contado = float(l.get("contado"))
        except (TypeError, ValueError):
            sin_ficha.append({"bodega": bodega, "codigo": codigo,
                              "contado": l.get("contado"),
                              "motivo": "la cantidad no es un número"})
            continue
        if bodega not in bodegas_conocidas:
            bodegas_raras.add(bodega)

        # EL PRODUCTO QUE NO ESTÁ SE CREA, porque lo pidió el lodge. Pero se dice CUÁL,
        # aparte y antes de aplicar: un código que no está en el catálogo es casi siempre
        # un código mal escrito, y crearlo en silencio fabrica un producto fantasma que a
        # partir de ahí parece legítimo. Dicho antes, quien mira lo reconoce enseguida —
        # son tres o cuatro renglones raros en una lista de mil.
        if not prod:
            nuevos.append({"bodega": bodega, "codigo": codigo, "contado": contado,
                           "descripcion": normalizar_texto(l.get("descripcion"))
                                          or f"Creado por conteo ({codigo})",
                           "unidad": normalizar_texto(l.get("unidad")).upper() or None,
                           "precio": l.get("precio")})
            salida.append({"bodega": bodega, "codigo": codigo, "nuevo": True,
                           "descripcion": normalizar_texto(l.get("descripcion"))
                                          or f"Creado por conteo ({codigo})",
                           "unidad": normalizar_texto(l.get("unidad")).upper() or "",
                           "hay": 0, "contado": contado, "diferencia": contado,
                           "cambios": []})
            continue

        # Y LO QUE CAMBIARÍA DE UNA FICHA QUE YA EXISTE, campo por campo. En una lista de
        # mil renglones, «se actualizaron 340 fichas» no se puede revisar; «el precio del
        # aceite pasa de 5.279 a 1.200» sí.
        cambios = []
        for campo, ahora, nuevo in (
                ("descripción", prod["descripcion"],
                 normalizar_texto(l.get("descripcion")) or None),
                ("unidad", prod["unidad"],
                 normalizar_texto(l.get("unidad")).upper() or None),
                ("precio", prod["valor_unitario"], centimos(l.get("precio")))):
            if nuevo is not None and nuevo != ahora:
                cambios.append({"campo": campo, "antes": ahora, "despues": nuevo})

        hay = stock_por_bodega[bodega].get(codigo) or 0
        salida.append({"bodega": bodega, "codigo": codigo, "nuevo": False,
                       "descripcion": prod["descripcion"], "unidad": prod["unidad"],
                       "hay": hay, "contado": contado,
                       "diferencia": round(contado - hay, 3),
                       "cambios": cambios,
                       "descripcion_nueva": normalizar_texto(l.get("descripcion")) or None,
                       "unidad_nueva": normalizar_texto(l.get("unidad")).upper() or None,
                       "precio_nuevo": l.get("precio")})

    por_bodega = {}
    for x in salida:
        d = por_bodega.setdefault(x["bodega"], {"bodega": x["bodega"], "lineas": 0,
                                                "suben": 0, "bajan": 0, "iguales": 0,
                                                "desconocida": x["bodega"] in bodegas_raras})
        d["lineas"] += 1
        if x["diferencia"] > 0:
            d["suben"] += 1
        elif x["diferencia"] < 0:
            d["bajan"] += 1
        else:
            d["iguales"] += 1
    return {"lineas": salida, "sin_ficha": sin_ficha, "nuevos": nuevos,
            # Las fichas que cambiarían, aparte: son lo que hay que mirar con más cuidado
            # porque un precio viejo en el archivo pisa el bueno sin ruido.
            "fichas_que_cambian": [x for x in salida if x.get("cambios")],
            "bodegas": sorted(por_bodega.values(), key=lambda x: x["bodega"])}


def aplicar_conteo(conn, lineas, fecha=None, observaciones="", usuario=None):
    """Aplica un conteo físico: un AJUSTE INVENTARIO por bodega. Devuelve el resumen.

    UNO POR BODEGA y no uno solo con todo adentro: un ajuste es de una bodega —es lo que
    decide de qué inventario sale— y además así cada bodega queda con su documento, su
    número y su diferencia, que es como se revisa después. Mezclados, «el ajuste del 3 de
    diciembre» sería una cosa de nueve bodegas que nadie puede revisar por separado.

    LO QUE NO CAMBIA NO SE ANOTA, que es lo que hace esto legible: de 1.400 productos
    contados, los que coinciden con el sistema no son noticia. `registrar` ya lo hace.
    """
    # PRIMERO EL CATÁLOGO Y DESPUÉS LAS CANTIDADES, en ese orden y no al revés: un ajuste
    # contra un código sin ficha se rechaza, así que crear después no serviría de nada.
    creados, actualizados = [], []
    for l in lineas:
        codigo = normalizar_codigo(l.get("codigo"))
        bodega = normalizar_texto(l.get("bodega")).upper()
        if not codigo:
            continue
        ficha = _producto(conn, codigo)
        trae = {k: l.get(k) for k in ("descripcion", "unidad", "precio")
                if l.get(k) not in (None, "")}
        # Lo que la pantalla ya calculó viaja con otro nombre, para no confundirlo con lo
        # que tiene hoy la ficha.
        for de, a in (("descripcion_nueva", "descripcion"), ("unidad_nueva", "unidad"),
                      ("precio_nuevo", "precio")):
            if l.get(de) not in (None, ""):
                trae[a] = l[de]
        if not ficha:
            guardar_producto(conn, {
                "codigo": codigo,
                "descripcion": trae.get("descripcion")
                               or l.get("descripcion") or f"Creado por conteo ({codigo})",
                "unidad": trae.get("unidad"), "departamento": bodega,
                "precio": trae.get("precio")})
            creados.append(codigo)
        elif trae:
            # SOLO LOS CAMPOS QUE EL ARCHIVO TRAE. Lo demás se copia de la ficha: pasar
            # None borraría la unidad o el proveedor de un producto porque esa columna no
            # venía en el conteo.
            guardar_producto(conn, {
                "codigo_anterior": codigo, "codigo": codigo,
                "descripcion": trae.get("descripcion") or ficha["descripcion"],
                "unidad": trae.get("unidad") or ficha["unidad"],
                "departamento": ficha["departamento"], "area": ficha["area"],
                "precio": (trae["precio"] if "precio" in trae
                           else (ficha["valor_unitario"] / 100
                                 if ficha["valor_unitario"] is not None else None)),
                "proveedor_id": ficha["proveedor_id"]})
            actualizados.append(codigo)

    por_bodega = {}
    for l in lineas:
        bodega = normalizar_texto(l.get("bodega")).upper()
        if not bodega:
            continue
        por_bodega.setdefault(bodega, []).append(
            {"codigo": l.get("codigo"), "contado": l.get("contado")})

    documentos, avisos, fallos = [], [], []
    for bodega, suyas in sorted(por_bodega.items()):
        try:
            doc, avs = registrar(
                conn, "AJUSTE INVENTARIO", bodega, suyas, fecha=fecha,
                observaciones=(observaciones
                               or "Conteo físico importado desde Excel").strip(),
                usuario=usuario)
        except ValueError as e:
            # UNA BODEGA QUE FALLA NO TUMBA A LAS DEMÁS. Con todo en una transacción, un
            # código mal escrito en la última hoja tiraría el conteo entero y habría que
            # volver a empezar.
            fallos.append({"bodega": bodega, "motivo": str(e), "lineas": len(suyas)})
            continue
        avisos.extend(avs)
        if doc:
            documentos.append({"bodega": bodega, "numero": doc["numero"],
                               "id": doc["id"], "lineas": len(doc.get("lineas") or [])})
    return {"documentos": documentos, "avisos": avisos, "fallos": fallos,
            "bodegas": len(por_bodega),
            # Cuántas fichas tocó, que es lo que después hay que poder explicar si algo
            # del catálogo amaneció distinto.
            "creados": creados, "actualizados": actualizados}


def proveedores(conn, incluir_inactivos=False):
    """Los proveedores para elegir en una ficha o en una orden.

    `COALESCE(activo, 1)` y no `activo = 1`, por precaución y no por un caso visto: hoy la
    columna es NOT NULL DEFAULT 1 y no puede estar en nulo. Pero en SQL `NULL = 1` no es
    falso sino NULL, así que el día que alguien agregue la columna a una tabla que ya
    existe —que es como se agregan todas aquí— las filas de entonces desaparecerían de
    esta lista sin dar ningún error. Un proveedor que no se puede elegir y tampoco se
    explica es peor que uno que no está: quien lo busca cree que no lo cargó nunca y lo
    crea otra vez, con el nombre un poco distinto. Y el nombre es la llave.
    """
    donde = "" if incluir_inactivos else "WHERE COALESCE(activo, 1) = 1"
    return [dict(r) for r in conn.execute(
        "SELECT id, nombre, correo, nombre_contacto, contacto, condicion, dias_credito, "
        "dias_pedido, dias_entrega, COALESCE(activo, 1) AS activo "
        f"FROM pv_proveedor {donde} ORDER BY nombre")]


def guardar_proveedor(conn, datos):
    """Crea un proveedor o corrige su ficha. Devuelve la ficha.

    NO HABÍA NINGUNA FORMA DE CREAR UNO. Los 37 que hay entraron con la hoja, y uno nuevo
    obligaba a abrir el Excel e importar el archivo entero. En la ficha de un producto eso
    se nota enseguida: hay que elegir el proveedor de una lista donde no está, y no queda
    nada que hacer sin salir de la pantalla.
    """
    nombre = normalizar_texto(datos.get("nombre"))
    if not nombre:
        raise ValueError("Falta el nombre del proveedor.")
    prov_id = datos.get("id")
    choque = conn.execute("SELECT id FROM pv_proveedor WHERE nombre = ?",
                          (nombre,)).fetchone()
    if choque and str(choque["id"]) != str(prov_id or ""):
        if prov_id:
            raise ValueError(f"Ya hay otro proveedor llamado «{nombre}».")
        # CREAR UNO QUE YA EXISTE NO ES UN ERROR: es el que se estaba buscando. Dar error
        # obligaría a cerrar, buscarlo en la lista y volver — y el nombre es la llave, así
        # que duplicarlo no es una opción.
        prov_id = choque["id"]

    campos = {
        "nombre": nombre,
        "correo": normalizar_texto(datos.get("correo")) or None,
        "nombre_contacto": normalizar_texto(datos.get("nombre_contacto")) or None,
        "contacto": normalizar_texto(datos.get("contacto")) or None,
        "condicion": normalizar_texto(datos.get("condicion")) or None,
        "dias_credito": (int(datos["dias_credito"])
                         if str(datos.get("dias_credito") or "").strip().isdigit()
                         else None),
        "activo": 1 if datos.get("activo", 1) else 0,
        # Igual que en el producto: tocarlo aquí lo pasa a ser de la aplicación, y la
        # próxima importación deja de pisarlo.
        "origen": ORIGEN_APP,
    }
    if prov_id:
        conn.execute(
            """UPDATE pv_proveedor SET nombre = :nombre, correo = :correo,
                   nombre_contacto = :nombre_contacto, contacto = :contacto,
                   condicion = :condicion, dias_credito = :dias_credito,
                   activo = :activo, origen = :origen
                 WHERE id = :id""", dict(campos, id=prov_id))
    else:
        cur = conn.execute(
            """INSERT INTO pv_proveedor (nombre, correo, nombre_contacto, contacto,
                   condicion, dias_credito, activo, origen)
               VALUES (:nombre, :correo, :nombre_contacto, :contacto, :condicion,
                   :dias_credito, :activo, :origen)""", campos)
        prov_id = cur.lastrowid
    conn.commit()
    return dict(conn.execute(
        "SELECT id, nombre, correo, condicion, dias_credito, "
        "COALESCE(activo, 1) AS activo FROM pv_proveedor WHERE id = ?",
        (prov_id,)).fetchone())


def borrar_producto(conn, codigo):
    """Da de baja un producto. Devuelve qué se hizo con él.

    CON HISTORIAL NO SE BORRA, SE DESACTIVA, y no es una media tinta: los movimientos
    guardan el código como texto, así que borrar la ficha no borra el stock — lo deja sin
    nombre. Una salida de hace tres meses pasaría a decir un código y nada más, y el
    inventario seguiría contándola. Desactivado, deja de ofrecerse para movimientos
    nuevos y todo lo viejo se sigue leyendo.

    Sin historial sí se borra entero: ahí no hay nada que dejar huérfano, y es el caso
    real de esto — el producto que se acaba de crear con el código mal escrito.
    """
    codigo = normalizar_codigo(codigo)
    p = _producto(conn, codigo)
    if not p:
        raise ValueError(f"No existe ningún producto con el código «{codigo}».")
    usos = conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE codigo = ?",
                        (codigo,)).fetchone()[0]
    if usos:
        conn.execute("UPDATE pv_producto SET activo = 0 WHERE id = ?", (p["id"],))
        conn.commit()
        return {"codigo": codigo, "descripcion": p["descripcion"], "borrado": False,
                "movimientos": usos,
                "detalle": (f"«{p['descripcion']}» tiene {usos} movimiento(s) en el "
                            "historial, así que se desactivó en vez de borrarse: borrar "
                            "la ficha dejaría ese stock sin nombre. Ya no se ofrece para "
                            "movimientos nuevos.")}
    conn.execute("DELETE FROM pv_nivel WHERE codigo = ?", (codigo,))
    conn.execute("DELETE FROM pv_producto WHERE id = ?", (p["id"],))
    conn.commit()
    return {"codigo": codigo, "descripcion": p["descripcion"], "borrado": True,
            "movimientos": 0,
            "detalle": f"«{p['descripcion']}» se borró del catálogo."}


def _numero_de(valor, codigo, que):
    try:
        return float(str(valor).replace(",", ".").strip())
    except (TypeError, ValueError):
        raise ValueError(f"«{codigo}»: {que} no se entiende.")


def _diferencia_de_ajuste(linea, codigo, hay):
    """Cuánto cambia el stock esta línea de un ajuste. 0 si no cambia nada.

    TRES FORMAS DE ESCRIBIR UN AJUSTE, porque son tres situaciones distintas y las tres
    pasan en una bodega:

      · `contado`  — «quedan doce». Es la de contar el estante, y la que había desde el
        principio: quien cuenta tiene doce latas delante, no «menos tres», y pedirle que
        reste es pedirle una cuenta que el sistema puede hacer.
      · `quitar`   — «sacá tres». Es la de corregir sin recontar: se rompieron tres y no
        hace falta volver a contar el estante entero. Sin esto no había forma de bajar un
        producto que está en cero, porque no existe un contado menor que cero.
      · `agregar`  — «entraron tres» por la misma razón, al revés.

    LA RESTA LA HACE EL SERVIDOR, no la pantalla: con la cuenta hecha en los dos sitios,
    el día que una cambie habría dos respuestas distintas para «cuánto hay».
    """
    for clave, señal in (("quitar", -1), ("agregar", 1)):
        bruto = linea.get(clave)
        if bruto not in (None, ""):
            cuanto = _numero_de(bruto, codigo, f"lo que se {clave[:-1]}a")
            if cuanto < 0:
                raise ValueError(
                    f"«{codigo}»: para {clave} se escribe un número positivo. "
                    "Si querés lo contrario, usá el otro modo.")
            return round(señal * cuanto, 3)
    contado = _numero_de(linea.get("contado"), codigo, "la cantidad contada")
    if contado < 0:
        raise ValueError(f"«{codigo}»: no se puede contar menos que cero.")
    return round(contado - hay, 3)


def registrar(conn, tipo, departamento, lineas, fecha=None, observaciones="",
              usuario=None, solicitado_por=""):
    """Anota un movimiento de bodega. Devuelve (documento, avisos).

    `lineas` es [{'codigo', 'cantidad'}] para una salida o una merma —la cantidad es lo
    que SALE, en positivo—. Para un ajuste se puede escribir `contado` (lo que se contó
    físicamente, y el sistema calcula la diferencia), `quitar` o `agregar` (cuánto cambia
    el stock, sin recontar). Ver `_diferencia_de_ajuste`.

    EL AJUSTE SE ESCRIBE COMO LO QUE SE CONTÓ, no como la diferencia. Quien cuenta la
    bodega tiene delante doce latas, no «menos tres»: pedirle que reste es pedirle que
    haga una cuenta que el sistema puede hacer, y una resta mal hecha en un inventario no
    se descubre hasta el conteo siguiente. Es además lo que arregla los stocks negativos.

    NO BLOQUEA UNA SALIDA QUE DEJA LA BODEGA EN NEGATIVO; AVISA. En la hoja del lodge hay
    53 negativos vivos: si esto bloqueara, el primer día alguien no podría registrar una
    salida real y volvería al Excel. Lo que falta es el ingreso que nadie anotó, y eso se
    arregla con un ajuste, no impidiendo trabajar. Es la misma regla que el spa y los
    horarios del restaurante: avisar y dejar decidir.
    """
    tipo = normalizar_texto(tipo).upper()
    if tipo not in TIPOS_QUE_SE_REGISTRAN:
        raise ValueError("Ese tipo de movimiento no se registra desde aquí. Son: "
                         + ", ".join(TIPOS_QUE_SE_REGISTRAN))
    departamento = normalizar_texto(departamento).upper()
    if not departamento:
        raise ValueError("Falta la bodega: un movimiento sale o entra en alguna.")
    if not lineas:
        raise ValueError("No hay ninguna línea que registrar.")

    es_ajuste = tipo in TIPOS_QUE_SE_CUENTAN
    # El stock de esa bodega, de una vez: el ajuste lo necesita para sacar la diferencia.
    actual = {f["codigo"]: f["stock"]
              for f in existencias(conn, departamento=departamento)}

    preparadas, avisos = [], []
    veces = {}
    for linea in lineas:
        codigo = normalizar_codigo(linea.get("codigo"))
        if not codigo:
            raise ValueError("Hay una línea sin código de producto.")
        prod = _producto(conn, codigo)
        if not prod:
            # NO SE CREA LA FICHA SOLA. Un código que no está en el catálogo es casi
            # siempre un código mal escrito, y dándole ficha automáticamente se crea un
            # producto fantasma que a partir de ahí parece legítimo.
            raise ValueError(
                f"El código «{codigo}» no está en el catálogo. Revisalo, o agregá el "
                "producto antes de moverlo.")
        veces[codigo] = veces.get(codigo, 0) + 1
        if es_ajuste:
            diferencia = _diferencia_de_ajuste(linea, codigo, actual.get(codigo) or 0)
            if not diferencia:
                continue          # lo contado coincide: no hay nada que anotar
            cantidad, signo = abs(diferencia), (ENTRA if diferencia > 0 else SALE)
            queda = round((actual.get(codigo) or 0) + diferencia, 3)
            if queda < 0:
                avisos.append(
                    f"{prod['descripcion']} ({codigo}): quitando {cantidad:g}, "
                    f"{departamento} queda en {queda:g}. Falta registrar un ingreso, o "
                    "lo que se saca está de más.")
        else:
            try:
                cantidad = float(linea.get("cantidad"))
            except (TypeError, ValueError):
                raise ValueError(f"«{codigo}»: la cantidad no se entiende.")
            if cantidad <= 0:
                raise ValueError(f"«{codigo}»: la cantidad tiene que ser mayor que cero.")
            signo = SALE
            queda = round((actual.get(codigo) or 0) - cantidad, 3)
            if queda < 0:
                avisos.append(
                    f"{prod['descripcion']} ({codigo}): quedan {actual.get(codigo) or 0} "
                    f"en {departamento} y salen {cantidad:g}. La bodega queda en "
                    f"{queda:g}. Falta registrar un ingreso, o la salida está de más.")
        # EL STOCK AVANZA CON LAS LÍNEAS. Sin esto, dos líneas del mismo código calculan
        # las dos su diferencia contra el stock de ANTES de empezar, y las dos se
        # escriben. Con la bodega en 100 y un conteo que dice 10 repetido, la primera
        # línea saca 90 y la segunda saca otros 90: el producto acaba en -80, por un
        # archivo donde no había ni un número negativo. Y no salta ningún aviso, porque
        # cada línea por separado cuadra (100 - 90 = 10). Pasó de verdad al cargar el
        # inventario inicial del lodge, cuya hoja trae 94 códigos repetidos.
        actual[codigo] = queda
        preparadas.append((codigo, prod["descripcion"], cantidad, signo))

    # Y SE DICE QUE VENÍAN REPETIDOS. Ya no hacen daño —la cuenta de arriba los encadena—
    # pero un código dos veces en el mismo documento casi nunca es a propósito, y quien
    # lo mandó es el único que puede decidir si sobra una línea o si son dos estantes.
    repetidos = sorted(c for c, n in veces.items() if n > 1)
    if repetidos:
        avisos.append(
            f"{len(repetidos)} código(s) venían más de una vez en el mismo documento "
            f"({', '.join(repetidos[:8])}{'…' if len(repetidos) > 8 else ''}). Se "
            "aplicaron en orden, uno después de otro: revisá que sea lo que querías.")

    if not preparadas:
        return None, (avisos
                      + ["Lo contado coincide con lo que dice el sistema: no hay nada "
                         "que ajustar."])

    numero = siguiente_numero(conn)
    cur = conn.execute(
        """INSERT INTO pv_documento (numero, tipo, fecha, departamento, solicitado_por,
               observaciones, origen, creado_por)
           VALUES (?,?,?,?,?,?,?,?)""",
        (numero, tipo, fecha or reloj.hoy().isoformat(), departamento,
         normalizar_texto(solicitado_por), normalizar_texto(observaciones),
         ORIGEN_APP, usuario))
    doc_id = cur.lastrowid
    for codigo, descripcion, cantidad, signo in preparadas:
        conn.execute(
            """INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad,
                   signo, estado, departamento)
               VALUES (?,?,?,?,?,?,?)""",
            (doc_id, codigo, descripcion, cantidad, signo, ESTADO_EN_BODEGA,
             departamento))
    conn.commit()
    return documento(conn, doc_id), avisos


def documento(conn, doc_id):
    """Un documento con sus líneas, como lo enseña la pantalla."""
    d = conn.execute("SELECT * FROM pv_documento WHERE id = ?", (doc_id,)).fetchone()
    if not d:
        return None
    salida = dict(d)
    salida["lineas"] = [dict(x) for x in conn.execute(
        """SELECT codigo, descripcion, cantidad, signo, estado
             FROM pv_movimiento WHERE documento_id = ? ORDER BY id""", (doc_id,))]
    return salida


def documentos(conn, limite=40, departamento=None):
    """Los últimos movimientos registrados, para poder mirarlos y deshacerlos.

    SE ENSEÑAN LOS DE LA APLICACIÓN Y LOS DE LA HOJA JUNTOS, con su origen a la vista: la
    bodega es una sola, y dos listas separadas obligarían a mirar en dos sitios para
    saber qué pasó con un producto.
    """
    donde, params = [], []
    if departamento:
        donde.append("d.departamento = ?")
        params.append(normalizar_texto(departamento).upper())
    filtro = (" WHERE " + " AND ".join(donde)) if donde else ""
    params.append(limite)
    return [dict(r) for r in conn.execute(f"""
        SELECT d.id, d.numero, d.tipo, d.fecha, d.departamento, d.observaciones,
               d.origen, d.creado_por, d.creado_en,
               COUNT(m.id) AS lineas,
               SUM(CASE WHEN m.signo = 1 THEN m.cantidad ELSE 0 END) AS entra,
               SUM(CASE WHEN m.signo = -1 THEN m.cantidad ELSE 0 END) AS sale
          FROM pv_documento d
          LEFT JOIN pv_movimiento m ON m.documento_id = d.id
          {filtro}
         GROUP BY d.id
         ORDER BY d.fecha DESC, d.id DESC
         LIMIT ?""", params)]


def anular(conn, doc_id):
    """Borra un documento registrado AQUÍ, con sus líneas.

    SOLO LOS DE LA APLICACIÓN. Los que vinieron de la hoja los manda la hoja: borrar uno
    aquí haría que la siguiente importación lo trajera de vuelta, y entre medias el
    inventario diría una cosa distinta según cuándo se mire.

    SE BORRA Y NO SE COMPENSA CON UN CONTRAMOVIMIENTO, a propósito. Quien registra una
    salida de 100 donde eran 10 lo nota en el momento, y lo que necesita es quitarla, no
    dejar dos líneas falsas que se anulan entre sí y que el día del conteo hay que
    entender. Lo que ya no se puede deshacer así es lo de la hoja, que es historia.
    """
    d = conn.execute("SELECT origen, numero, tipo FROM pv_documento WHERE id = ?",
                     (doc_id,)).fetchone()
    if not d:
        raise ValueError("Ese movimiento ya no existe.")
    if d["origen"] != ORIGEN_APP:
        raise ValueError(
            "Ese movimiento vino de la hoja de cálculo y no se puede borrar desde aquí. "
            "Corregilo en la hoja, o registrá un ajuste de inventario.")
    conn.execute("DELETE FROM pv_movimiento WHERE documento_id = ?", (doc_id,))
    conn.execute("DELETE FROM pv_documento WHERE id = ?", (doc_id,))
    conn.commit()
    return {"numero": d["numero"], "tipo": d["tipo"]}


# ---------------------------------------------------------------------------
# El consumo: qué se gastó y por cuánta gente
# ---------------------------------------------------------------------------
#
# CIERRA EL CÍRCULO QUE ABRIÓ EL PEDIDO SUGERIDO. La fase anterior predice cuánto hará
# falta según la gente que viene; esta mira hacia atrás y dice cuánto se gastó de verdad
# por cada huésped. Sin eso, el pedido sugerido es una cuenta que nadie puede contrastar.
#
# LA CIFRA QUE IMPORTA NO ES EL TOTAL, ES EL TOTAL POR PERSONA. Una semana llena gasta
# más que una vacía y eso no dice nada; lo que dice algo es que el costo por
# huésped-noche suba un 40% con la misma ocupación. Esa pregunta no se podía hacer en la
# hoja: habría que cruzar a mano el historial con una ocupación que está escrita en otra
# celda y que nadie actualiza.

# De qué se compone el consumo. El AJUSTE NO ENTRA, y es la decisión que hace que la
# cifra sirva: un ajuste es una corrección de conteo —aparece una caja olvidada, o
# faltaba registrar una compra— y meterlo en el consumo le echa a la cocina la culpa de
# un error de inventario. Se cuenta aparte, para que no desaparezca.
TIPOS_DE_CONSUMO = ("ORDEN INTERNA",)
TIPOS_DE_MERMA = ("MERMA",)

# Con qué se divide el gasto de cada bodega. Es lo que convierte un total en una cifra
# que se puede comparar entre semanas.
#
# STAFF COMEDOR NO TIENE DENOMINADOR y se deja sin él a propósito: se divide entre el
# personal, y cuánto personal hay ese día no está en este sistema. Inventar que se
# divide entre los huéspedes daría un número que parece bueno y no significa nada —el
# comedor del staff no se come más porque el hotel esté lleno.
DENOMINADOR = {
    "F&B": "pax", "RESTAURANTE": "pax", "BAR": "pax", "BAR EL BOSQUE": "pax",
    "COCINA": "pax", "COMEDOR": "pax",
    "HOUSEKEEPING": "habitacion", "ROOMS": "habitacion", "LAUNDRY": "habitacion",
}


def _gasto_de(conn, desde, hasta, tipos, departamento=None):
    """Lo que salió de bodega en ese periodo, por departamento y por producto.

    SE VALORA CON EL PRECIO DEL CATÁLOGO, que es el mismo con el que esta pantalla
    calcula la inversión. No es el precio que se pagó cada vez —para eso haría falta
    llevar un costo promedio— pero es coherente con el resto: dos cifras de la misma
    pantalla calculadas con bases distintas no se pueden ni sumar ni comparar.
    """
    marcas = ",".join("?" * len(tipos))
    donde, params = "", [desde, hasta] + list(tipos)
    if departamento:
        donde = " AND m.departamento = ?"
        params.append(normalizar_texto(departamento).upper())
    return [dict(r) for r in conn.execute(f"""
        SELECT m.departamento, m.codigo,
               COALESCE(p.descripcion, m.descripcion) AS descripcion,
               p.unidad, p.valor_unitario,
               SUM(m.cantidad) AS unidades
          FROM pv_movimiento m
          JOIN pv_documento d ON d.id = m.documento_id
          LEFT JOIN pv_producto p ON p.codigo = m.codigo
         WHERE m.signo = -1 AND d.fecha BETWEEN ? AND ?
           AND d.tipo IN ({marcas}){donde}
         GROUP BY m.departamento, m.codigo""", params)]


def _resumir(filas):
    """Agrupa las filas de gasto por departamento, sumando lo que tiene precio."""
    por_depto = {}
    for f in filas:
        d = por_depto.setdefault(f["departamento"] or "—",
                                 {"departamento": f["departamento"] or "—",
                                  "unidades": 0.0, "costo": 0, "sin_precio": 0,
                                  "productos": 0})
        d["productos"] += 1
        d["unidades"] += f["unidades"] or 0
        if f["valor_unitario"] is None:
            d["sin_precio"] += 1
        else:
            d["costo"] += int(round(f["valor_unitario"] * (f["unidades"] or 0)))
    for d in por_depto.values():
        d["unidades"] = round(d["unidades"], 2)
    return por_depto


def consumo(conn, desde=None, hasta=None, dias=7, departamento=None):
    """Qué se gastó, por cuánta gente, y cómo va contra el periodo anterior.

    `desde`/`hasta` por omisión los últimos `dias` días terminando ayer: hoy todavía no
    terminó, y meterlo haría que la cifra de la mañana pareciera siempre buenísima.
    """
    import datetime as _dt

    import ocupacion as _ocu

    hoy = reloj.hoy()
    if not hasta:
        hasta = (hoy - _dt.timedelta(days=1)).isoformat()
    if not desde:
        desde = (_dt.date.fromisoformat(hasta)
                 - _dt.timedelta(days=max(1, dias) - 1)).isoformat()
    largo = (_dt.date.fromisoformat(hasta) - _dt.date.fromisoformat(desde)).days + 1

    def medir(d1, d2):
        dias_ocu, _total = _ocu.por_dia(conn, d1, d2)
        pax = sum(x["pax"] for x in dias_ocu)
        hab = sum(x["habitaciones"] for x in dias_ocu)
        gasto = _resumir(_gasto_de(conn, d1, d2, TIPOS_DE_CONSUMO, departamento))
        merma = _resumir(_gasto_de(conn, d1, d2, TIPOS_DE_MERMA, departamento))
        for nombre, d in gasto.items():
            d["merma_costo"] = merma.get(nombre, {}).get("costo", 0)
            base = DENOMINADOR.get(nombre)
            cuantos = pax if base == "pax" else hab if base == "habitacion" else 0
            d["base"] = base
            d["cuantos"] = cuantos
            # SIN DENOMINADOR NO SE INVENTA UNO: se deja en None y la pantalla enseña
            # solo el total. Un número que parece comparable y no lo es es peor que no
            # tenerlo, porque se usa para decidir.
            d["por_unidad"] = (int(round(d["costo"] / cuantos))
                               if base and cuantos else None)
        # Las bodegas que SOLO tuvieron merma también se enseñan: tirar producto es
        # gasto aunque no haya salido nada por la puerta de la cocina.
        for nombre, m in merma.items():
            if nombre not in gasto:
                gasto[nombre] = {**m, "merma_costo": m["costo"], "costo": 0,
                                 "unidades": 0.0, "base": DENOMINADOR.get(nombre),
                                 "cuantos": 0, "por_unidad": None}
        return {
            "desde": d1, "hasta": d2, "pax_noche": pax, "habitacion_noche": hab,
            "bodegas": sorted(gasto.values(), key=lambda x: -x["costo"]),
            "costo": sum(x["costo"] for x in gasto.values()),
            "merma": sum(x["merma_costo"] for x in gasto.values()),
        }

    ahora = medir(desde, hasta)
    fin_antes = (_dt.date.fromisoformat(desde) - _dt.timedelta(days=1))
    antes = medir((fin_antes - _dt.timedelta(days=largo - 1)).isoformat(),
                  fin_antes.isoformat())

    # LA COMPARACIÓN SE HACE POR PERSONA, no por total: dos semanas con ocupación
    # distinta tienen totales distintos y eso no dice nada. Lo que dice algo es que el
    # costo por huésped suba con la misma gente.
    def por_pax(m):
        return (m["costo"] / m["pax_noche"]) if m["pax_noche"] else None

    a, b = por_pax(ahora), por_pax(antes)
    variacion = round(100 * (a - b) / b) if (a is not None and b) else None

    # Los productos que más pesan: es donde mirar primero si la cifra se disparó.
    productos = []
    for f in _gasto_de(conn, desde, hasta, TIPOS_DE_CONSUMO, departamento):
        if f["valor_unitario"] is None:
            continue
        productos.append({**f, "costo": int(round(f["valor_unitario"] * f["unidades"]))})
    productos.sort(key=lambda x: -x["costo"])

    # Los ajustes, aparte y a la vista: no son consumo, pero un periodo con muchos
    # ajustes dice que el inventario no está cuadrando, y eso también hay que verlo.
    ajustes = _resumir(_gasto_de(conn, desde, hasta, ("AJUSTE INVENTARIO",),
                                 departamento))
    return {
        **ahora, "dias": largo, "departamento": departamento or "",
        "anterior": antes,
        "costo_por_pax": int(round(a)) if a is not None else None,
        "costo_por_pax_antes": int(round(b)) if b is not None else None,
        "variacion_pct": variacion,
        "productos": productos[:20],
        "ajustes_costo": sum(x["costo"] for x in ajustes.values()),
    }


# ---------------------------------------------------------------------------
# El pedido sugerido
# ---------------------------------------------------------------------------
#
# ES LA RAZÓN POR LA QUE ESTO MERECE DEJAR DE SER UNA HOJA DE CÁLCULO. Todo lo demás
# —registrar, sumar, imprimir— Excel lo hacía bien. Pero el pedido sugerido depende de
# CUÁNTA GENTE VIENE, y en la hoja la ocupación es un número escrito a mano en
# `INVENTARIO_GENERAL!C1`: alguien tiene que acordarse de actualizarlo, y el día que no
# lo haga el pedido sale calculado con la ocupación de la semana pasada.
#
# Esta aplicación ya sabe la ocupación de verdad, día por día. Ver ocupacion.py.
#
# LA FÓRMULA ES LA DE LA HOJA — la de INV_GUIAS, que es la única de las tres que usa la
# ocupación:
#
#     objetivo  = mínimo + (máximo − mínimo) × ocupación
#     sugerido  = objetivo − lo que hay − lo que ya viene en camino
#
# LAS TRES FÓRMULAS DE LA HOJA. INV_RESTAURANTE usa «si stock < mínimo, pedir hasta el
# máximo»; INV_GUIAS la de arriba; y ABARROTES interpola entre 360 y 898 pax con
# constantes escritas a mano. Tres respuestas a la misma pregunta, y hay que elegir una:
# se eligió la que mira la ocupación, porque es la que el lodge quiso y la única que
# sabe que una semana llena gasta más que una vacía.
#
# LO QUE SE AÑADE A LA HOJA: restar lo que YA ESTÁ PEDIDO. Sin eso, el lunes se sugiere
# comprar 20, se pide, y el martes se vuelve a sugerir lo mismo porque todavía no ha
# llegado — y se compra dos veces.

DIAS_SEMANA = {
    "LUNES": 0, "MARTES": 1, "MIERCOLES": 2, "MIÉRCOLES": 2, "JUEVES": 3,
    "VIERNES": 4, "SABADO": 5, "SÁBADO": 5, "DOMINGO": 6,
}


def _sin_tildes(texto):
    import unicodedata
    base = unicodedata.normalize("NFD", str(texto or ""))
    return "".join(ch for ch in base if unicodedata.category(ch) != "Mn").upper()


def dias_de_pedido(texto):
    """Los días de la semana que nombra un texto como «Martes y viernes». [] si ninguno.

    El lodge los escribe en texto libre en la ficha del proveedor —«Martes y viernes»,
    «Jueves», «No aplica»— y así se importan: convertirlos a una lista cerrada al cargar
    habría tirado lo que no se entendiera, que es justo lo que hay que poder leer.
    """
    limpio = _sin_tildes(texto)
    return sorted({n for nombre, n in DIAS_SEMANA.items()
                   if _sin_tildes(nombre) in limpio})


def a_quien_toca_pedirle(conn, cuando=None):
    """Los proveedores a los que hoy toca pedirles, según sus días de pedido.

    POR QUÉ IMPORTA: un proveedor que recibe pedidos los martes y entrega los miércoles
    no acepta uno el jueves. Pedirle tarde no se nota el jueves, se nota el domingo
    cuando no llegó. El dato ya está en su ficha y hasta ahora no lo miraba nadie.
    """
    hoy = cuando or reloj.hoy()
    salida = []
    for r in conn.execute(
            "SELECT id, nombre, dias_pedido, dias_entrega, condicion, dias_credito "
            "FROM pv_proveedor WHERE activo = 1 ORDER BY nombre"):
        d = dict(r)
        dias = dias_de_pedido(d["dias_pedido"])
        if hoy.weekday() in dias:
            salida.append(d)
    return salida


def guardar_nivel(conn, codigo, departamento, minimo, maximo, usuario=None):
    """Pone (o quita) el mínimo y el máximo de un producto en una bodega.

    HACE FALTA PORQUE LA HOJA NO LOS TIENE TODOS. Medido: de las once bodegas, solo
    cuatro traen niveles —RESTAURANTE, BAR, STAFF COMEDOR y HOUSEKEEPING—; las otras
    seis no tienen ninguno, y sin niveles el pedido sugerido no puede decir nada de
    ellas. Hasta ahora la única forma de ponerlos era editar el Excel y reimportar.

    Lo que se escriba aquí queda marcado como de la aplicación y la importación ya no se
    lo lleva por delante. Ver `origen` en schema.sql.

    LOS DOS VACÍOS BORRAN EL NIVEL, igual que una nota vacía borra la nota: «sin nivel»
    y «nivel cero» no son lo mismo —el primero quiere decir que nadie lo ha decidido— y
    con un cero el pedido sugerido diría que de ese producto no hace falta tener nada.
    """
    codigo = normalizar_codigo(codigo)
    departamento = normalizar_texto(departamento).upper()
    if not codigo or not departamento:
        raise ValueError("Falta el producto o la bodega.")
    if not _producto(conn, codigo):
        raise ValueError(f"El código «{codigo}» no está en el catálogo.")

    def numero(v):
        if v is None or str(v).strip() == "":
            return None
        try:
            n = float(str(v).replace(",", ".").strip())
        except (TypeError, ValueError):
            raise ValueError("El mínimo y el máximo tienen que ser números.")
        if n < 0:
            raise ValueError("El mínimo y el máximo no pueden ser negativos.")
        return n

    mn, mx = numero(minimo), numero(maximo)
    if mn is None and mx is None:
        conn.execute("DELETE FROM pv_nivel WHERE codigo = ? AND departamento = ?",
                     (codigo, departamento))
        conn.commit()
        return None
    # EL MÁXIMO NO PUEDE SER MENOR QUE EL MÍNIMO: el objetivo interpola entre los dos, y
    # al revés el pedido BAJA cuanto más lleno esté el lodge, que es lo contrario de lo
    # que nadie espera y no da ningún error.
    if mn is not None and mx is not None and mx < mn:
        raise ValueError(
            f"El máximo ({mx:g}) no puede ser menor que el mínimo ({mn:g}): el pedido "
            "bajaría cuanto más lleno estuviera el lodge.")
    conn.execute(
        """INSERT INTO pv_nivel (codigo, departamento, minimo, maximo, origen,
               actualizado_en, actualizado_por)
           VALUES (?,?,?,?,?,datetime('now'),?)
           ON CONFLICT(codigo, departamento) DO UPDATE SET
             minimo = excluded.minimo, maximo = excluded.maximo,
             origen = excluded.origen, actualizado_en = excluded.actualizado_en,
             actualizado_por = excluded.actualizado_por""",
        (codigo, departamento, mn, mx, ORIGEN_APP, usuario))
    conn.commit()
    return {"codigo": codigo, "departamento": departamento, "minimo": mn, "maximo": mx}


def niveles_de(conn, departamento):
    """{codigo: {minimo, maximo, origen}} de esa bodega, para pintarlos en la lista."""
    return {r["codigo"]: dict(r) for r in conn.execute(
        "SELECT codigo, minimo, maximo, origen FROM pv_nivel WHERE departamento = ?",
        (normalizar_texto(departamento).upper(),))}


def pedido_sugerido(conn, departamento=None, desde=None, hasta=None, dias=7):
    """Qué conviene pedir, y por qué. Devuelve {ocupacion, filas, sin_nivel, …}.

    `desde`/`hasta` es el periodo que se va a cubrir; por omisión los próximos `dias`
    días, que es lo que dura un ciclo de pedido en el lodge.

    SOLO SUGIERE LO QUE TIENE NIVELES PUESTOS. Medido en la hoja: 735 productos los
    tienen y el resto no. Inventarle un mínimo a un producto sería decidir por el lodge
    cuánto tiene que haber de algo, y eso lo sabe quien lleva la bodega; lo que se hace
    es DECIR cuántos quedan fuera, para que no parezca que no hace falta pedir nada.
    """
    import ocupacion as _ocu

    hoy = reloj.hoy()
    desde = desde or hoy.isoformat()
    hasta = hasta or (hoy + datetime.timedelta(days=max(1, dias) - 1)).isoformat()
    factor = _ocu.fraccion(conn, desde, hasta)

    hay = {(f["codigo"], f["departamento"]): f
           for f in existencias(conn, desglosar=True)}
    donde, params = ("WHERE n.departamento = ?", [departamento]) if departamento \
        else ("", [])
    niveles = [dict(r) for r in conn.execute(f"""
        SELECT n.codigo, n.departamento, n.minimo, n.maximo,
               p.descripcion, p.unidad, p.valor_unitario, p.proveedor_id,
               pr.nombre AS proveedor
          FROM pv_nivel n
          LEFT JOIN pv_producto p ON p.codigo = n.codigo
          LEFT JOIN pv_proveedor pr ON pr.id = p.proveedor_id
          {donde}
         ORDER BY p.descripcion""", params)]

    filas = []
    for n in niveles:
        minimo = n["minimo"] or 0
        maximo = n["maximo"] if n["maximo"] is not None else minimo
        objetivo = minimo + (maximo - minimo) * factor
        actual = hay.get((n["codigo"], n["departamento"]))
        stock = actual["stock"] if actual else 0
        en_camino = (actual["en_camino"] or 0) if actual else 0
        sugerido = objetivo - stock - en_camino
        # Se redondea HACIA ARRIBA: medio tarro de algo no se compra, y quedarse corto
        # cuesta más que el medio tarro de más.
        import math
        sugerido = max(0, int(math.ceil(round(sugerido, 3))))
        if not sugerido:
            continue
        filas.append({
            "codigo": n["codigo"], "departamento": n["departamento"],
            "descripcion": n["descripcion"] or n["codigo"],
            # UN NIVEL DE ALGO QUE NO ESTÁ EN EL CATÁLOGO. Medido en la hoja: pasa, y
            # entonces la fila solo puede enseñar el código. No se puede comprar —la
            # orden exige ficha— así que se marca para que la pantalla lo diga en vez de
            # ofrecer un botón que después falla.
            "huerfano": n["descripcion"] is None,
            "unidad": n["unidad"], "minimo": minimo, "maximo": maximo,
            "objetivo": round(objetivo, 2), "stock": stock, "en_camino": en_camino,
            "sugerido": sugerido,
            "valor_unitario": n["valor_unitario"],
            "costo": (int(round(n["valor_unitario"] * sugerido))
                      if n["valor_unitario"] is not None else None),
            "proveedor_id": n["proveedor_id"], "proveedor": n["proveedor"],
        })

    # Cuántos productos de esa bodega se quedan fuera por no tener niveles puestos. Sin
    # esta cifra, una bodega sin niveles enseñaría una lista vacía que se lee como «no
    # hace falta pedir nada».
    con_nivel = {(n["codigo"], n["departamento"]) for n in niveles}
    sin_nivel = sum(1 for (cod, dep) in hay
                    if (not departamento or dep == departamento)
                    and (cod, dep) not in con_nivel)
    con_costo = [f for f in filas if f["costo"] is not None]
    return {
        "desde": desde, "hasta": hasta,
        "ocupacion": round(factor, 4),
        "ocupacion_pct": round(100 * factor),
        "filas": filas,
        "sin_nivel": sin_nivel,
        # Los que tienen nivel puesto pero no ficha: se sugieren, pero no se pueden
        # comprar desde aquí hasta que alguien les dé ficha en el catálogo.
        "sin_ficha": sum(1 for f in filas if f["huerfano"]),
        "costo": sum(f["costo"] for f in con_costo),
        "sin_precio": len(filas) - len(con_costo),
        "proveedores_de_hoy": a_quien_toca_pedirle(conn),
    }


# ---------------------------------------------------------------------------
# La orden de compra
# ---------------------------------------------------------------------------
#
# TIENE SU PROPIO CAMINO y no entra en `registrar`, a propósito: una orden de compra es
# lo único de proveeduría que NO mueve el inventario en el momento de escribirla. Se
# pide, se manda al proveedor, y la mercadería aparece en bodega cuando llega — a veces
# a medias, porque el bote trae lo que cabe.
#
# De ahí que el estado viva en la LÍNEA: medido en la hoja del lodge, 25 órdenes de 1.165
# traen líneas en dos estados a la vez.

TIPO_COMPRA = "ORDEN DE COMPRA"


def crear_orden_compra(conn, proveedor_id, departamento, lineas, fecha=None,
                       solicitado_por="", observaciones="", usuario=None,
                       cuenta_id=None):
    """Arma una orden de compra. Nace como «Solicitado» y NO suma stock todavía.

    `lineas` es [{'codigo', 'cantidad', 'precio'(opcional), 'cuenta_id'(opcional)}]. El
    precio se guarda EN LA LÍNEA y no se lee del catálogo cada vez: lo que se le pidió al
    proveedor es lo que decía la orden ese día, y el catálogo cambia. Si no se escribe,
    se copia el del catálogo como punto de partida.

    UNA SOLA CUENTA PARA TODA LA ORDEN. Lo pidió el lodge, 2026-12-28: «que la cuenta a
    elegir no sea por producto, sino una sola cuenta para toda la orden». Con `cuenta_id`
    se escribe la misma en cada línea —y manda sobre la que traiga la línea—. Se sigue
    guardando EN LA LÍNEA porque ahí la leen Controles financieros y el PDF; lo que
    cambia es que se elige una vez. Sin `cuenta_id` vale la de cada línea, que es lo que
    usan las órdenes en lote del pedido sugerido.
    """
    departamento = normalizar_texto(departamento).upper()
    if not departamento:
        raise ValueError("Falta el departamento que pide la compra.")
    if not lineas:
        raise ValueError("La orden no tiene ninguna línea.")
    prov = conn.execute("SELECT id, nombre FROM pv_proveedor WHERE id = ?",
                        (proveedor_id,)).fetchone() if proveedor_id else None
    if not prov:
        raise ValueError("Elegí el proveedor al que se le compra.")
    if str(cuenta_id or "").strip() == "":
        cuenta_id = None
    else:
        # UNA CUENTA QUE NO EXISTE NO SE GUARDA COMO SI FUERA BUENA: la orden saldría
        # con la cuenta en blanco en el PDF y en Controles, y nadie sabría por qué.
        fila = conn.execute("SELECT id FROM pv_cuenta WHERE id = ?",
                            (cuenta_id,)).fetchone()
        if not fila:
            raise ValueError("Esa cuenta no está en el plan de cuentas.")
        cuenta_id = fila["id"]

    preparadas = []
    for linea in lineas:
        codigo = normalizar_codigo(linea.get("codigo"))
        prod = _producto(conn, codigo) if codigo else None
        if not prod:
            raise ValueError(
                f"El código «{codigo}» no está en el catálogo. Revisalo, o agregá el "
                "producto antes de comprarlo.")
        try:
            cantidad = float(linea.get("cantidad"))
        except (TypeError, ValueError):
            raise ValueError(f"«{codigo}»: la cantidad no se entiende.")
        if cantidad <= 0:
            raise ValueError(f"«{codigo}»: la cantidad tiene que ser mayor que cero.")
        precio = (centimos(linea.get("precio"))
                  if str(linea.get("precio") or "").strip() != ""
                  else prod["valor_unitario"])
        preparadas.append((codigo, prod["descripcion"], cantidad, precio,
                           cuenta_id if cuenta_id is not None
                           else (linea.get("cuenta_id") or None)))

    numero = siguiente_numero(conn)
    cur = conn.execute(
        """INSERT INTO pv_documento (numero, tipo, fecha, proveedor_id, departamento,
               solicitado_por, observaciones, origen, creado_por)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (numero, TIPO_COMPRA, fecha or reloj.hoy().isoformat(), prov["id"],
         departamento, normalizar_texto(solicitado_por),
         normalizar_texto(observaciones), ORIGEN_APP, usuario))
    doc_id = cur.lastrowid
    for codigo, descripcion, cantidad, precio, cuenta_id in preparadas:
        conn.execute(
            """INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad,
                   signo, estado, departamento, valor_unitario, cuenta_id)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (doc_id, codigo, descripcion, cantidad, ENTRA, "Solicitado", departamento,
             precio, cuenta_id))
    conn.commit()
    return orden(conn, doc_id)


def crear_ordenes_en_lote(conn, grupos, usuario=None):
    """Varias órdenes de una vez, una por proveedor y bodega. Devuelve qué salió y qué no.

    DE DÓNDE SALE. El pedido sugerido de una semana son 223 productos de 18 proveedores
    repartidos en 6 bodegas: armarlas a mano es abrir la ventana de «nueva orden»
    dieciocho veces y copiar las cantidades. Hecho así, no se hace.

    UNA POR PROVEEDOR Y BODEGA, que es lo que pidió el lodge: cada bodega lleva su
    inventario aparte, así que cada una tiene su orden, su número y su control. Un solo
    proveedor puede generar cinco.

    NACEN SOLICITADAS, QUE ES UN BORRADOR. No sale nada al proveedor hasta que alguien
    abra la orden, la mire y la marque como enviada. Generar en lote es seguro
    justamente porque generar no es enviar; por eso no hay —a propósito— un botón que
    mande todas de una vez.

    UNA QUE FALLA NO TUMBA A LAS DEMÁS. Si un grupo trae un código sin ficha, esa orden
    no se crea y las otras diecisiete sí: decirle a alguien «no se creó ninguna porque un
    producto no tiene ficha» es hacerle perder el trabajo de las que sí estaban bien.
    """
    creadas, fallos = [], []
    for g in (grupos or []):
        etiqueta = {"proveedor": g.get("proveedor"),
                    "departamento": g.get("departamento")}
        try:
            o = crear_orden_compra(
                conn, g.get("proveedor_id"), g.get("departamento"),
                g.get("lineas") or [],
                solicitado_por=normalizar_texto(g.get("solicitado_por")),
                observaciones=normalizar_texto(g.get("observaciones")),
                usuario=usuario)
        except ValueError as e:
            fallos.append({**etiqueta, "motivo": str(e)})
            continue
        o.pop("lineas", None)
        o.pop("pasos", None)
        creadas.append(o)
    return {"creadas": creadas, "fallos": fallos}


# ---------------------------------------------------------------------------
# El borrador de la orden de compra
# ---------------------------------------------------------------------------
#
# Lo pidió el lodge, 2026-12-28: «cuando se está creando una orden y por alguna razón no
# se termine o se cambie a otra pestaña del sistema, necesito que se guarde como un
# borrador para seguir trabajándola posterior, no que se pierda la información».
#
# POR QUÉ NO ES UNA ORDEN «Solicitado». Una orden solicitada ya tiene número, cuenta como
# «en camino» en el pedido sugerido y sale en la lista que se le manda al proveedor. Lo
# que se está armando todavía no es nada de eso: puede no tener cantidades, ni siquiera
# líneas. Meterlo en pv_documento ensuciaría el inventario esperado con pedidos que
# nadie hizo.
#
# POR QUÉ EN EL SERVIDOR Y NO EN EL NAVEGADOR. La ventana se cierra por muchos caminos
# —Cerrar, tocar fuera, Esc, recargar, otra pantalla que cierra las ventanas— y en el
# lodge la misma persona empieza en la computadora de la bodega y termina en otra.
# Guardado solo en el navegador, el borrador se quedaba en la máquina donde se empezó.
#
# ES DE QUIEN LO EMPEZÓ. Dos personas escribiendo sobre el mismo borrador se pisarían sin
# saberlo: cada una ve los suyos.

TOPE_LINEAS_BORRADOR = 500


def _numero_o_nada(valor):
    try:
        return int(valor) if str(valor or "").strip() != "" else None
    except (TypeError, ValueError):
        return None


def _datos_del_borrador(datos):
    """Lo que se guarda de un borrador: solo los campos de la ventana, y limpios.

    Se guarda lo que la persona escribió TAL CUAL —una cantidad a medio escribir es
    parte del borrador—: validar es cosa de crear la orden, no de guardarla."""
    datos = datos or {}
    lineas = []
    for l in (datos.get("lineas") or [])[:TOPE_LINEAS_BORRADOR]:
        if not isinstance(l, dict):
            continue
        codigo = normalizar_codigo(l.get("codigo"))
        if not codigo:
            continue
        lineas.append({
            "codigo": codigo,
            "descripcion": normalizar_texto(l.get("descripcion"))[:200],
            "unidad": normalizar_texto(l.get("unidad"))[:40],
            "stock": l.get("stock") if isinstance(l.get("stock"), (int, float)) else 0,
            "cantidad": str(l.get("cantidad") if l.get("cantidad") is not None else "")[:20],
            "precio": str(l.get("precio") if l.get("precio") is not None else "")[:20],
        })
    return {
        "proveedor": _numero_o_nada(datos.get("proveedor")),
        "depto": normalizar_texto(datos.get("depto"))[:60],
        "quien": normalizar_texto(datos.get("quien"))[:80],
        "obs": str(datos.get("obs") or "")[:200],
        "cuenta_id": _numero_o_nada(datos.get("cuenta_id")),
        "lineas": lineas,
    }


def _borrador(conn, fila):
    datos = json.loads(fila["datos"] or "{}")
    prov = (conn.execute("SELECT nombre FROM pv_proveedor WHERE id = ?",
                         (datos.get("proveedor"),)).fetchone()
            if datos.get("proveedor") else None)
    return {"id": fila["id"], "usuario": fila["usuario"],
            "creado_en": fila["creado_en"], "actualizado_en": fila["actualizado_en"],
            "proveedor": prov["nombre"] if prov else "",
            "lineas": len(datos.get("lineas") or []),
            "datos": datos}


def borradores_de_compra(conn, usuario):
    """Los borradores de esta persona, el último que tocó primero."""
    return [_borrador(conn, f) for f in conn.execute(
        """SELECT * FROM pv_borrador_compra WHERE usuario = ?
            ORDER BY actualizado_en DESC, id DESC""", (usuario or "",))]


def guardar_borrador_compra(conn, usuario, datos, borrador_id=None):
    """Crea el borrador, o lo actualiza si ya es suyo.

    UN ID QUE YA NO EXISTE NO PIERDE LO ESCRITO: si el borrador se descartó desde otra
    pestaña mientras la ventana seguía abierta, lo que se siga escribiendo se guarda en
    uno nuevo en vez de rebotar. El de otra persona no se toca nunca: también va a uno
    nuevo, de quien lo escribe."""
    usuario = usuario or ""
    limpio = json.dumps(_datos_del_borrador(datos), ensure_ascii=False)
    ahora = reloj.ahora().isoformat(timespec="seconds")
    fila = (conn.execute("SELECT id FROM pv_borrador_compra WHERE id = ? AND usuario = ?",
                         (borrador_id, usuario)).fetchone()
            if _numero_o_nada(borrador_id) else None)
    if fila:
        conn.execute("UPDATE pv_borrador_compra SET datos = ?, actualizado_en = ? "
                     "WHERE id = ?", (limpio, ahora, fila["id"]))
        nuevo_id = fila["id"]
    else:
        nuevo_id = conn.execute(
            """INSERT INTO pv_borrador_compra (usuario, datos, creado_en, actualizado_en)
               VALUES (?,?,?,?)""", (usuario, limpio, ahora, ahora)).lastrowid
    conn.commit()
    return _borrador(conn, conn.execute(
        "SELECT * FROM pv_borrador_compra WHERE id = ?", (nuevo_id,)).fetchone())


def borrar_borrador_compra(conn, usuario, borrador_id):
    """Descarta un borrador suyo. Devuelve si había algo que borrar."""
    n = conn.execute("DELETE FROM pv_borrador_compra WHERE id = ? AND usuario = ?",
                     (_numero_o_nada(borrador_id), usuario or "")).rowcount
    conn.commit()
    return n > 0


def orden(conn, doc_id):
    """Una orden de compra entera: cabecera, líneas, estado y total."""
    d = conn.execute(
        """SELECT d.*, p.nombre AS proveedor, p.correo AS proveedor_correo,
                  p.contacto AS proveedor_telefono,
                  p.nombre_contacto AS proveedor_contacto, p.condicion, p.dias_credito
             FROM pv_documento d LEFT JOIN pv_proveedor p ON p.id = d.proveedor_id
            WHERE d.id = ?""", (doc_id,)).fetchone()
    if not d or d["tipo"] != TIPO_COMPRA:
        return None
    salida = dict(d)
    salida["lineas"] = [dict(x) for x in conn.execute(
        """SELECT m.id, m.codigo, m.descripcion, m.cantidad, m.estado,
                  m.departamento, m.recibido_en, m.recibido_por, m.cantidad_recibida,
                  m.valor_unitario, m.cuenta_id, p.unidad, c.codigo AS cuenta
             FROM pv_movimiento m
             LEFT JOIN pv_producto p ON p.codigo = m.codigo
             LEFT JOIN pv_cuenta c ON c.id = m.cuenta_id
            WHERE m.documento_id = ? ORDER BY m.id""", (doc_id,))]
    cabecera = normalizar_texto(d["departamento"])
    for l in salida["lineas"]:
        l["total"] = (int(round(l["valor_unitario"] * l["cantidad"]))
                      if l["valor_unitario"] is not None else None)
        # A QUÉ BODEGA ENTRA LA LÍNEA cuando se reciba. Casi siempre la de la cabecera,
        # pero no siempre: medido en la hoja del lodge, 27 líneas traen una bodega
        # distinta de la de su orden y 19 no traen ninguna. Se resuelve AQUÍ y en un solo
        # sitio —la pantalla lo enseña y `recibir` lo aplica— porque con la cuenta hecha
        # dos veces llegaría el día en que lo que se vio y lo que entró no coincidieran.
        l["destino"] = normalizar_texto(l["departamento"]) or cabecera
        # DÓNDE VA ESTA LÍNEA en el camino, para que la pantalla lo pinte sin repetir la
        # lista de estados.
        l["paso"] = _posicion(l["estado"])
        # LO QUE FALTÓ. Positivo quiere decir que llegó menos de lo pedido, y es lo que
        # hay que reclamarle al proveedor. Se calcula aquí, en un solo sitio.
        l["diferencia"] = (round(l["cantidad"] - l["cantidad_recibida"], 3)
                           if l["cantidad_recibida"] is not None else 0)
    con_precio = [l for l in salida["lineas"] if l["total"] is not None]
    salida["total"] = sum(l["total"] for l in con_precio)
    # CUÁNTAS LÍNEAS QUEDAN SIN PRECIO. El total de una orden de compra es lo que el
    # lodge se compromete a pagar: enseñarlo como si estuviera completo cuando falta el
    # precio de tres renglones es la clase de cifra que se firma sin mirar.
    salida["lineas_sin_precio"] = len(salida["lineas"]) - len(con_precio)
    estados = {l["estado"] for l in salida["lineas"]}
    # El estado de la ORDEN se deriva de sus líneas; no se guarda, por lo mismo de
    # siempre: con los dos, el día que una línea cambie los dos dirían cosas distintas.
    salida["estado"] = (estados.pop() if len(estados) == 1
                        else "Recibida a medias")
    salida["recibidas"] = sum(1 for l in salida["lineas"]
                              if l["estado"] == ESTADO_EN_BODEGA)
    # Va en la cabecera y no se cuenta en la pantalla: la lista de órdenes no trae las
    # líneas —serían cientos— y aun así tiene que poder decir «3 de 7 recibidas».
    salida["lineas_total"] = len(salida["lineas"])
    # EN QUÉ PASO ESTÁ LA ORDEN: el de la línea MENOS avanzada. Una orden no está
    # verificada en Hacienda si de catorce líneas se verificaron trece.
    salida["paso"] = min((l["paso"] for l in salida["lineas"]), default=-1)
    # LO QUE FALTÓ, de toda la orden. Es lo que sustenta la nota de crédito, así que la
    # pantalla tiene que poder decirlo sin abrir línea por línea.
    salida["lineas_con_diferencia"] = sum(1 for l in salida["lineas"]
                                          if l["diferencia"])
    # Y EL HISTORIAL: quién dio cada paso y cuándo. Es lo que no se puede reconstruir
    # después de los hechos.
    salida["pasos"] = pasos_de(conn, doc_id)
    # LOS DOS FILTROS DADOS POR LA MISMA PERSONA. No se impide: si el lodge le dio los dos
    # permisos a alguien, es una decisión suya, y una noche con una sola persona no puede
    # dejar la mercadería sin entrar a la bodega. Pero SÍ se señala — el doble filtro
    # existe para que miren dos pares de ojos, y cuando fue uno solo hay que poder verlo
    # sin ponerse a reconstruir el historial a mano.
    quien = {p["paso"]: p["usuario"] for p in salida["pasos"]}
    salida["mismo_verifico_y_recibio"] = bool(
        quien.get("En Hacienda")
        and quien.get("En Hacienda") == quien.get(ESTADO_EN_BODEGA))

    # LO QUE FALTÓ, EN DINERO. Es lo que hay que reclamarle al proveedor, y sin ponerle
    # cifra nadie sabe si vale la pena el teléfono. Se suma SOLO lo que tiene precio y se
    # dice cuántas líneas quedan fuera: 373 productos de la hoja no lo traen, y un total
    # que las contara como cero saldría más bajo de lo que es sin advertirlo.
    con_falta = [l for l in salida["lineas"] if l["diferencia"] > 0]
    con_precio_falta = [l for l in con_falta if l["valor_unitario"] is not None]
    salida["faltante_valor"] = sum(
        int(round(l["valor_unitario"] * l["diferencia"])) for l in con_precio_falta)
    salida["faltante_sin_precio"] = len(con_falta) - len(con_precio_falta)
    salida["creditos"] = [dict(x) for x in conn.execute(
        """SELECT id, tipo, numero, fecha, monto, motivo, paso_id, registrada_por,
                  registrada_en
             FROM pv_credito WHERE documento_id = ? ORDER BY id""", (doc_id,))]
    # EL REBAJO: lo que el lodge deja de deber por esa orden. Solo cuenta lo acreditado
    # DE VERDAD — lo asumido no es un rebajo, es una pérdida, y sumarlo haría que la
    # orden pareciera cobrada de menos cuando lo que pasó es que se pagó de más.
    salida["acreditado"] = sum(cr["monto"] or 0 for cr in salida["creditos"]
                               if cr["tipo"] == "NOTA")
    # Y LO QUE SE COMIÓ EL LODGE, aparte. Sumado al rebajo haría que la orden pareciera
    # cobrada de menos cuando lo que pasó es que se pagó de más — pero callado, nadie
    # sabría nunca cuánto cuesta al año no reclamar.
    salida["asumido"] = sum(cr["monto"] or 0 for cr in salida["creditos"]
                            if cr["tipo"] == "ASUMIDO")
    salida["total_a_pagar"] = salida["total"] - salida["acreditado"]
    # PENDIENTE DE RECLAMAR mientras falte algo y nadie lo haya cerrado, ni con nota ni
    # asumiéndolo. Es lo que arma la lista de reclamos.
    salida["pendiente_de_credito"] = bool(con_falta) and not salida["creditos"]
    return salida


def _filtro_de_ordenes(desde=None, hasta=None, pendientes=False):
    """El WHERE que comparten la lista y su recuento.

    EN UN SOLO SITIO a propósito. Con la condición escrita dos veces, el día que cambie
    una la lista enseñaría unas órdenes y el «hay N más» contaría otras — que es el
    mismo error que este módulo lleva evitando desde la primera fase.
    """
    donde, params = ["d.tipo = ?"], [TIPO_COMPRA]
    if desde:
        donde.append("d.fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("d.fecha <= ?")
        params.append(hasta)
    if pendientes:
        donde.append("EXISTS (SELECT 1 FROM pv_movimiento m "
                     "WHERE m.documento_id = d.id AND m.estado != ?)")
        params.append(ESTADO_EN_BODEGA)
    return " AND ".join(donde), params


def ordenes(conn, estado=None, limite=60, desde=None, hasta=None, pendientes=False):
    """Las órdenes de compra que pida el filtro, con su estado derivado de las líneas.

    `desde`/`hasta` acotan por la FECHA DE LA ORDEN, y `pendientes` deja solo las que
    tienen alguna línea sin recibir — que son dos preguntas distintas y las dos se hacen
    a diario: «qué pedí hoy» y «qué estoy esperando».

    Sin filtro se enseñan las últimas `limite`, y eso es un corte, no la lista entera:
    el lodge tiene 493 órdenes. De ahí que `cuantas_ordenes` exista, para que la pantalla
    pueda decir cuántas se quedaron fuera en vez de hacerlas desaparecer en silencio.
    """
    donde, params = _filtro_de_ordenes(desde, hasta, pendientes)
    filas = [dict(r) for r in conn.execute(
        f"""SELECT d.id FROM pv_documento d
             WHERE {donde} ORDER BY d.fecha DESC, d.id DESC LIMIT ?""",
        params + [max(1, min(int(limite or 60), 500))])]
    salida = []
    for f in filas:
        o = orden(conn, f["id"])
        if o and (not estado or o["estado"] == estado):
            # La lista no necesita cada línea: solo cuántas y cómo van.
            o.pop("lineas", None)
            salida.append(o)
    return salida


def cuantas_ordenes(conn, desde=None, hasta=None, pendientes=False):
    """Cuántas órdenes cumplen ese filtro, sin traerlas."""
    donde, params = _filtro_de_ordenes(desde, hasta, pendientes)
    return conn.execute(
        f"SELECT COUNT(*) FROM pv_documento d WHERE {donde}", params).fetchone()[0]


def conteo_de_ordenes(conn):
    """Lo que hay FUERA de lo que la pantalla está enseñando.

    Es lo que permite filtrar por día sin mentir. Un filtro que deja la lista vacía se
    lee igual que «no hay órdenes», y las dos cosas son muy distintas: el lodge tiene 493
    órdenes y 73 esperando mercadería, la más vieja de agosto. Con estas cifras la
    pantalla puede decir «hoy ninguna; la última es del 24 y hay 73 sin recibir» y
    llevar a quien mira hasta ellas.
    """
    ultima = conn.execute(
        "SELECT MAX(fecha) FROM pv_documento WHERE tipo = ?", (TIPO_COMPRA,)).fetchone()[0]
    donde, params = _filtro_de_ordenes(pendientes=True)
    ultima_pendiente = conn.execute(
        f"SELECT MAX(d.fecha) FROM pv_documento d WHERE {donde}", params).fetchone()[0]
    return {
        "total": cuantas_ordenes(conn),
        "pendientes": cuantas_ordenes(conn, pendientes=True),
        "ultima_fecha": ultima,
        "ultima_pendiente": ultima_pendiente,
    }


def pasos_de(conn, doc_id):
    """El historial de la orden: qué se verificó, quién, cuándo y con qué prueba."""
    import proveeduria_adjuntos as pva

    salida = []
    for p in conn.execute(
            """SELECT id, paso, fecha, usuario, factura, observaciones
                 FROM pv_paso WHERE documento_id = ? ORDER BY id""", (doc_id,)):
        fila = dict(p)
        fila["lineas"] = [dict(x) for x in conn.execute(
            """SELECT pl.movimiento_id, pl.cantidad, pl.observacion,
                      m.codigo, m.descripcion, m.cantidad AS pedida
                 FROM pv_paso_linea pl
                 JOIN pv_movimiento m ON m.id = pl.movimiento_id
                WHERE pl.paso_id = ? ORDER BY pl.movimiento_id""", (fila["id"],))]
        salida.append(fila)
    # LAS PRUEBAS, en UNA consulta para todos los pasos y no una por paso: ver
    # `de_los_pasos`. Sin ellas el historial dice quién lo marcó, y lo que hace falta el
    # día del reclamo es qué fue lo que vio.
    adjuntos = pva.de_los_pasos(conn, [p["id"] for p in salida])
    for p in salida:
        p["adjuntos"] = adjuntos.get(p["id"], [])
    return salida


def avanzar_paso(conn, doc_id, paso, lineas=None, factura=None, observaciones="",
                 usuario=None, actualizar_fichas=True):
    """Da un paso de la trazabilidad sobre unas líneas de una orden de compra.

    ES EL ÚNICO QUE MUEVE EL ESTADO DE UNA LÍNEA, a propósito. El estado dice DÓNDE está
    la mercadería y `pv_paso` dice CÓMO llegó hasta ahí; con dos sitios que escriban el
    estado, el día que uno cambie los dos contarían historias distintas — que es el error
    que este módulo lleva evitando desde la primera fase.

    `lineas` es [{'id', 'cantidad'(opcional), 'precio'(opcional), 'observacion'(opcional)}],
    o una lista de ids a secas. Sin nada, van todas las que todavía no hayan dado ese paso.

    LA CANTIDAD ES LO QUE SE CONTÓ, no lo que la orden pedía. Si se pidieron 10 y llegaron
    9, entran 9 al inventario y el 1 que falta queda escrito: es lo que sustenta la nota
    de crédito al proveedor.

    Y EL PRECIO, LO QUE SE PAGÓ DE VERDAD. El proveedor sube el precio entre que se pide y
    que llega, y hasta ahora no había ningún momento del camino en que corregirlo: la
    mercadería entraba valorada al precio del catálogo, que es el de la última
    importación del Excel. Lo pidió el lodge, y el sitio es este: al recibir es cuando
    alguien tiene la factura delante.

    `actualizar_fichas` lleva ese precio nuevo también al catálogo. Va aparte porque no es
    lo mismo: la línea es lo que se pagó ESTA vez —un hecho—, y la ficha es con lo que se
    valora TODO el stock de ese producto, incluido el que ya estaba en el estante comprado
    más barato. Quien recibe sabe si el precio es el nuevo de verdad o un flete de una vez.

    SE PUEDE SALTAR UN PASO. La factura unas veces llega antes por correo y otras viene en
    la mano del transportista; obligar a marcar «Facturada» antes que «En Hacienda» sería
    pedirle a alguien que mienta para poder seguir.

    LO QUE NO SE PUEDE ES IR PARA ATRÁS. Un paso dado es un hecho con fecha y con nombre;
    deshacerlo sería borrar la prueba de que alguien lo dio.
    """
    if paso not in PASOS:
        raise ValueError(f"«{paso}» no es un paso de la orden de compra.")
    o = orden(conn, doc_id)
    if not o:
        raise ValueError("Esa orden de compra no existe.")

    destino = _posicion(paso)
    pedidas = {}
    for x in (lineas or []):
        if isinstance(x, dict):
            pedidas[int(x["id"])] = x
        else:
            pedidas[int(x)] = {}
    candidatas = [l for l in o["lineas"] if not pedidas or l["id"] in pedidas]
    avanzan = [l for l in candidatas if l["paso"] < destino]
    avisos = []
    if not avanzan:
        return o, [f"Esas líneas ya estaban en «{paso}» o más adelante."]
    quedan = len(candidatas) - len(avanzan)
    if quedan:
        avisos.append(f"{quedan} línea(s) ya estaban en ese paso o más adelante.")

    # SIN BODEGA NO SE RECIBE. Un ingreso sin departamento no entra en ninguna bodega:
    # quedaría «recibido» y no aparecería en ningún inventario, con la mercadería dada
    # por llegada y sin forma de encontrarla. Solo aplica al último paso, que es el que
    # mueve el stock.
    if paso == ESTADO_EN_BODEGA:
        huerfanas = [l for l in avanzan if not l["destino"]]
        if huerfanas:
            raise ValueError(
                f"{len(huerfanas)} línea(s) no dicen a qué bodega entran, y la orden "
                "tampoco. Ponele departamento a la orden antes de recibirla.")

    cur = conn.execute(
        """INSERT INTO pv_paso (documento_id, paso, usuario, factura, observaciones)
           VALUES (?,?,?,?,?)""",
        (doc_id, paso, usuario, normalizar_texto(factura) or None,
         normalizar_texto(observaciones) or None))
    paso_id = cur.lastrowid

    precios_nuevos = {}
    for l in avanzan:
        pedida = pedidas.get(l["id"], {})
        contada = pedida.get("cantidad")
        if contada is not None and str(contada).strip() != "":
            try:
                contada = float(str(contada).replace(",", ".").strip())
            except (TypeError, ValueError):
                raise ValueError(f"«{l['codigo']}»: la cantidad no se entiende.")
            if contada < 0:
                raise ValueError(f"«{l['codigo']}»: la cantidad no puede ser negativa.")
        else:
            contada = None
        conn.execute(
            """INSERT INTO pv_paso_linea (paso_id, movimiento_id, cantidad, observacion)
               VALUES (?,?,?,?)""",
            (paso_id, l["id"], contada,
             normalizar_texto(pedida.get("observacion")) or None))
        campos = ["estado = ?"]
        valores = [paso]
        # LA CANTIDAD CONTADA SE GUARDA EN CUALQUIER PASO, no solo al recibir: la
        # diferencia que se ve en Hacienda es la que hay que reclamar, y esperar a la
        # bodega para anotarla es perder quién la vio primero.
        if contada is not None:
            campos.append("cantidad_recibida = ?")
            valores.append(contada)
            if contada != l["cantidad"]:
                avisos.append(
                    f"{l['codigo']}: se pidieron {l['cantidad']:g} y se contaron "
                    f"{contada:g}. Queda para la nota de crédito.")
        # EL PRECIO AL QUE LLEGÓ DE VERDAD, si quien recibe lo corrige con la factura
        # delante. Vacío quiere decir «el que ya tenía», que es el caso normal.
        crudo = pedida.get("precio")
        if crudo is not None and str(crudo).strip() != "":
            nuevo = centimos(crudo)
            if nuevo is None:
                raise ValueError(f"«{l['codigo']}»: el precio no se entiende.")
            if nuevo < 0:
                raise ValueError(f"«{l['codigo']}»: el precio no puede ser negativo.")
            if nuevo != l["valor_unitario"]:
                campos.append("valor_unitario = ?")
                valores.append(nuevo)
                precios_nuevos[l["codigo"]] = nuevo
                avisos.append(
                    f"{l['codigo']}: precio {_plata(l['valor_unitario'])} → {_plata(nuevo)}"
                    + (" (y la ficha del catálogo)" if actualizar_fichas else
                       " (solo en esta orden)"))
        if paso == ESTADO_EN_BODEGA:
            campos += ["departamento = ?", "recibido_en = datetime('now')",
                       "recibido_por = ?"]
            valores += [l["destino"], usuario]
        valores.append(l["id"])
        conn.execute(f"UPDATE pv_movimiento SET {', '.join(campos)} WHERE id = ?",
                     valores)

    # Y LA FICHA DEL CATÁLOGO, si se pidió. Es lo que hace que «precio actualizado»
    # signifique algo: las existencias y el consumo se valoran con el precio de la FICHA y
    # no con el de cada línea (ver `existencias` y `_gasto_de`), así que corregir solo la
    # línea deja la bodega entera valorada al precio viejo para siempre.
    #
    # DETRÁS DE UNA DECISIÓN Y NO SOLO, por lo que dice el encabezado: esto revalúa todo
    # el stock de ese producto. Y se escribe en los avisos pase lo que pase, porque un
    # precio de catálogo que cambia sin que nadie lo vea es exactamente el error que la
    # pantalla del conteo ya evita enseñando ficha por ficha qué cambiaría.
    if actualizar_fichas and precios_nuevos:
        for codigo, valor in precios_nuevos.items():
            conn.execute("UPDATE pv_producto SET valor_unitario = ? WHERE codigo = ?",
                         (valor, codigo))

    if factura is not None:
        conn.execute("UPDATE pv_documento SET factura = ? WHERE id = ?",
                     (normalizar_texto(factura), doc_id))
    conn.commit()
    salida = orden(conn, doc_id)
    # EL PASO QUE SE ACABA DE DAR, para colgarle la prueba. Va explícito y no «el último
    # del historial»: cuando el paso no se da —porque esas líneas ya estaban más
    # adelante— no se crea ninguno, y la foto acabaría colgada del paso anterior.
    salida["paso_dado"] = paso_id
    return salida, avisos


def recibir(conn, doc_id, lineas_ids=None, factura=None, usuario=None,
            actualizar_fichas=True):
    """Da por RECIBIDAS unas líneas de una orden: a partir de ahí son stock.

    SE PUEDE RECIBIR A MEDIAS, y es el caso normal, no la excepción: el bote trae lo que
    cabe y el resto queda para el viaje siguiente. `lineas_ids` dice cuáles llegaron;
    sin él, llegaron todas.

    RECIBIR ES LO QUE SUMA EL STOCK. Hasta ese momento la orden existe, se puede imprimir
    y se le puede mandar al proveedor, pero en la bodega no hay nada — que es la verdad.

    SE RECIBEN TAMBIÉN LAS ÓRDENES DE LA HOJA, que hoy son todas: las 493 órdenes de
    compra del lodge vinieron de la importación y 73 esperan mercadería, la más vieja de
    agosto. Negarse a recibirlas dejaba el botón puesto y muerto, y obligaba a seguir
    abriendo el Excel justo para lo único que se hace a diario con una orden.

    Lo que hace que eso sea seguro es la marca de recibido: queda escrito quién y cuándo
    en la línea, y al reimportar la hoja se vuelve a poner. Sin ella, recargar la hoja
    devolvería la mercadería a «en camino» y el stock de la bodega bajaría solo, sin que
    nada lo diga. Ver `recibido_en` en schema.sql.

    LA MERCADERÍA ENTRA A LA BODEGA DE LA LÍNEA, que no siempre es la de la cabecera (27
    líneas de la hoja traen otra) y a veces no está escrita (19). Cuando falta se usa la
    de la orden, y es la misma cuenta que la pantalla enseñó antes de tocar nada: la hace
    `orden()` en `destino`.

    ES EL ÚLTIMO PASO DE LA TRAZABILIDAD y no un camino aparte: hace exactamente lo que
    `avanzar_paso` con el paso de la bodega. Se conserva con su nombre porque es lo que
    el lodge llama recibir, y porque es el único paso que mueve el inventario.
    """
    return avanzar_paso(conn, doc_id, ESTADO_EN_BODEGA, lineas=lineas_ids,
                        factura=factura, usuario=usuario,
                        actualizar_fichas=actualizar_fichas)


# ---------------------------------------------------------------------------
# Lo que no llegó: la nota de crédito
# ---------------------------------------------------------------------------
#
# El inventario ya quedó bien —entró lo que la bodega contó—. Lo que queda abierto es el
# DINERO: la factura cobra diez y llegaron nueve. Eso lo arregla una nota de crédito que
# emite el proveedor, a mano y fuera de este sistema, porque es un documento fiscal suyo.
# Aquí se anota cuál fue y se aplica el rebajo.

TIPOS_DE_CREDITO = ("NOTA", "ASUMIDO")


def _monto_de_las_lineas(orden_dict, lineas):
    """Cuánto suman esas cantidades, al precio de cada línea. Devuelve (céntimos, detalle).

    SE ACREDITA EN CANTIDADES, NO EN PLATA. Lo pidió el lodge: «colocar la cantidad
    faltante o rechazada en cantidades, no en montos; el monto debe aparecer después,
    según el precio». Quien reclama tiene delante tres sacos que no llegaron, no
    ₡9.600 — y escribir la plata directamente obliga a hacer una multiplicación a mano,
    que es donde se equivoca cualquiera y nadie lo revisa después.

    Y DEJA ESCRITO QUÉ SE ACREDITÓ. Una nota por «₡9.600» no se puede revisar seis meses
    después; «3 sacos de arroz a ₡3.200» sí, y es lo que el proveedor va a discutir.

    LA MULTIPLICACIÓN LA HACE EL SERVIDOR. Hecha también en el navegador, el día que una
    cambie habría dos respuestas para cuánto se le debe al proveedor.
    """
    por_id = {l["id"]: l for l in orden_dict["lineas"]}
    total, detalle, sin_precio = 0, [], []
    for x in lineas or []:
        mid = x.get("id") or x.get("movimiento_id")
        l = por_id.get(mid)
        if not l:
            raise ValueError("Una de las líneas a acreditar no es de esta orden.")
        try:
            cantidad = float(x.get("cantidad"))
        except (TypeError, ValueError):
            raise ValueError(f"«{l['codigo']}»: la cantidad a acreditar no se entiende.")
        if cantidad <= 0:
            continue
        if cantidad > l["cantidad"]:
            raise ValueError(
                f"«{l['codigo']}»: se pidieron {l['cantidad']:g} y se quiere acreditar "
                f"{cantidad:g}. No se puede acreditar más de lo que se pidió.")
        if l["valor_unitario"] is None:
            # NO SE INVENTA UN PRECIO. Sin él, esa línea no puede entrar en el monto, y
            # callarlo haría que la nota saliera corta sin que nadie lo notara.
            sin_precio.append(l["codigo"])
            continue
        total += int(round(l["valor_unitario"] * cantidad))
        detalle.append({"movimiento_id": l["id"], "cantidad": cantidad,
                        "codigo": l["codigo"]})
    if sin_precio:
        raise ValueError(
            "No se puede sacar el monto de " + ", ".join(sin_precio)
            + ": no tienen precio en la orden. Poneles el precio o acreditá aparte.")
    return total, detalle


def registrar_credito(conn, doc_id, tipo="NOTA", numero=None, fecha=None, monto=None,
                      motivo="", usuario=None, lineas=None):
    """Cierra el faltante de una orden: con nota de crédito, o asumiéndolo.

    `lineas` es [{'id', 'cantidad'}] — qué productos se acreditan y cuántos— y es la
    forma normal de usar esto: el monto sale de multiplicar cada cantidad por el precio
    de su línea. Ver `_monto_de_las_lineas`.

    `monto` sigue aceptándose para cuando no hay líneas que señalar —el proveedor manda
    una nota por un redondeo, por un flete— y va en la misma moneda que la orden.

    ASUMIR PIDE UN MOTIVO. Es la única forma de que la lista de reclamos se pueda cerrar
    sin que cerrarla sea gratis: dentro de tres meses, «¿por qué no se reclamaron estos
    ₡12.400?» tiene que tener respuesta escrita. Sin el motivo, asumir sería una tecla
    para hacer desaparecer un pendiente.

    DEJA SU ENTRADA EN LA TRAZABILIDAD, en la misma lista que los otros pasos, para que
    se le pueda colgar el PDF de la nota con el mismo mecanismo — y porque es donde
    alguien va a ir a buscarla.
    """
    o = orden(conn, doc_id)
    if not o:
        raise ValueError("Esa orden de compra no existe.")
    tipo = (tipo or "NOTA").strip().upper()
    if tipo not in TIPOS_DE_CREDITO:
        raise ValueError("El crédito es una nota del proveedor o un faltante asumido.")
    motivo = normalizar_texto(motivo)
    if tipo == "ASUMIDO" and not motivo:
        raise ValueError(
            "Para cerrar un faltante sin nota de crédito hay que escribir por qué.")
    # EL MONTO SE GUARDA TAMBIÉN CUANDO SE ASUME, y no es un detalle de más: cuánto se
    # comió el lodge en faltantes durante el año es un número que hace falta, y si no se
    # anota aquí no se anota en ningún lado.
    #
    # Que no cuente como rebajo lo decide UNA sola línea —la suma de `acreditado` mira el
    # tipo— y no el hecho de guardarlo vacío. Con las dos cosas a la vez, la regla estaba
    # escrita dos veces y la prueba que la vigilaba pasaba por el lado equivocado: con el
    # filtro deshecho seguía en verde. Lo destapó la vuelta atrás.
    # LAS CANTIDADES MANDAN SOBRE EL MONTO. Si vienen líneas, el monto sale de ellas y lo
    # que hubiera escrito a mano se ignora: con los dos, el día que no coincidan nadie
    # sabría cuál de los dos es la nota de verdad.
    detalle = []
    if lineas:
        monto, detalle = _monto_de_las_lineas(o, lineas)
    else:
        monto = centimos(monto)
    if tipo == "NOTA":
        if monto is None:
            raise ValueError("Falta por cuánto es la nota de crédito.")
        if monto <= 0:
            raise ValueError("La nota de crédito tiene que ser mayor que cero.")
    elif monto is not None and monto < 0:
        raise ValueError("Lo que se asume no puede ser negativo.")
    if not o["lineas_con_diferencia"]:
        raise ValueError(
            "Esa orden llegó completa: no hay nada que acreditar. Si falta algo, "
            "anotá primero cuánto llegó de cada línea.")

    # La entrada del historial, con su quién y su cuándo, para poder adjuntarle el papel.
    cur = conn.execute(
        """INSERT INTO pv_paso (documento_id, paso, usuario, factura, observaciones)
           VALUES (?,?,?,?,?)""",
        (doc_id, "Nota de crédito" if tipo == "NOTA" else "Faltante asumido",
         usuario, normalizar_texto(numero) or None,
         motivo or (f"Acreditado {monto / 100:.2f}" if monto else None)))
    paso_id = cur.lastrowid
    # QUÉ SE ACREDITÓ Y CUÁNTO, línea por línea. Va en la misma tabla que las líneas de
    # los otros pasos: así el historial de la orden enseña la nota con su desglose sin
    # inventar un segundo sitio donde buscarlo. Es lo que el proveedor va a discutir.
    for x in detalle:
        conn.execute(
            """INSERT INTO pv_paso_linea (paso_id, movimiento_id, cantidad, observacion)
               VALUES (?,?,?,?)""",
            (paso_id, x["movimiento_id"], x["cantidad"], "acreditado"))
    conn.execute(
        """INSERT INTO pv_credito (documento_id, tipo, numero, fecha, monto, motivo,
               paso_id, registrada_por)
           VALUES (?,?,?,?,?,?,?,?)""",
        (doc_id, tipo, normalizar_texto(numero) or None,
         (fecha or reloj.hoy().isoformat()), monto, motivo or None,
         paso_id, usuario))
    conn.commit()
    salida = orden(conn, doc_id)
    salida["paso_dado"] = paso_id
    return salida


def token_de_correo(conn, regenerar=False):
    """La llave con la que el script de Google pide las órdenes que faltan por mandar.

    POR QUÉ UN TOKEN Y NO UNA CONTRASEÑA DE CORREO. El servidor no manda el correo: lo
    manda un script dentro de la cuenta de Google del lodge, igual que lo hacía la hoja
    de Excel. Google lo autoriza una vez, con un clic del dueño de la cuenta, y nunca
    hay una contraseña de correo guardada en ningún lado — ni aquí, ni en el script.

    Lo único que viaja es esta llave, que sirve para UNA cosa: leer las órdenes que
    faltan por mandar y marcarlas como mandadas. No abre nada más del sistema, y se
    puede cambiar cuando se quiera sin tocar ninguna cuenta.
    """
    import secrets
    fila = conn.execute(
        "SELECT valor FROM sistema_meta WHERE clave = 'pv_token_correo'").fetchone()
    if fila and fila[0] and not regenerar:
        return fila[0]
    token = secrets.token_urlsafe(32)
    conn.execute(
        "INSERT INTO sistema_meta (clave, valor) VALUES ('pv_token_correo', ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (token,))
    conn.commit()
    return token


def ordenes_sin_mandar(conn, limite=10):
    """Las órdenes que todavía no salieron por correo. Para el script de Google.

    SOLO LAS NACIDAS AQUÍ: las 493 que trajo la importación ya se mandaron en su día por
    los medios de entonces, y mandarlas ahora sería inundar al proveedor con pedidos de
    agosto.

    Y SOLO LAS QUE PROVEEDURÍA YA APROBÓ. Lo pidió el lodge con todas las letras: «que
    solo se genere, no se envíe hasta que no sea revisada y aprobada por proveeduría».
    Una orden nace «Solicitado», que quiere decir pedida dentro de la casa; sale de ese
    estado cuando alguien le da a «Marcar pedida», que es justamente el momento en que
    pasa a manos del proveedor. Ese botón es la aprobación, y ahora es además lo que
    dispara el correo.

    Sin esta puerta, una orden generada desde el sugerido se le mandaba sola al proveedor
    a los cinco minutos sin que nadie la mirara — lo contrario de lo que se pidió.

    De pocas en pocas —`limite`— porque cada una lleva su PDF: una respuesta con
    cincuenta PDF dentro no la recibe nadie, y con el internet del lodge menos.
    """
    pendientes = []
    for fila in conn.execute(
            """SELECT d.id FROM pv_documento d
                WHERE d.tipo = ? AND d.origen = ?
                ORDER BY d.id DESC LIMIT 60""", (TIPO_COMPRA, ORIGEN_APP)):
        o = orden(conn, fila["id"])
        if not o or se_envio_por_correo(o) or o["estado"] == "Solicitado":
            continue
        pendientes.append(o)
        if len(pendientes) >= max(1, min(int(limite or 10), 25)):
            break
    # De la más vieja a la más nueva: si hay cola, que salga primero lo que más esperó.
    pendientes.reverse()
    return pendientes


_CORREO_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]{2,}$")


def destinatarios_del_correo(orden_dict, config=None):
    """A quién va la orden: siempre a proveeduría, y al proveedor si su ficha tiene correo.

    ES LO QUE YA HACÍA LA HOJA. Proveeduría recibe copia de TODA orden —es su archivo, y
    la que reclama cuando algo no llega—; el proveedor recibe la suya solo si alguien le
    anotó el correo en la ficha. Hoy lo tienen 7 de 37 proveedores, así que la mayoría de
    las órdenes siguen llegando solo a proveeduría, igual que antes.

    UNA DIRECCIÓN MAL ESCRITA SE DESCARTA EN VEZ DE MANDARSE. Gmail rechaza el correo
    entero cuando una de las direcciones no es válida, y esos correos se escribieron a
    mano en una hoja de cálculo: con un espacio de más se perdería también la copia de
    proveeduría, que es la que nunca puede faltar.
    """
    cfg = config if config is not None else cargar_config()
    salida, vistos = [], set()
    for bruto in [cfg.get("correo_ordenes"), orden_dict.get("proveedor_correo")]:
        for pedazo in re.split(r"[;,]", str(bruto or "")):
            direccion = pedazo.strip()
            if not _CORREO_RE.match(direccion) or direccion.lower() in vistos:
                continue
            vistos.add(direccion.lower())
            salida.append(direccion)
    return salida


def cuerpo_del_correo(orden_dict, config=None):
    """El texto que recibe el proveedor.

    PALABRA POR PALABRA EL DE LA HOJA. Los proveedores llevan años recibiendo este correo;
    cambiarle la redacción porque ahora lo manda otro programa solo lograría que pareciera
    otro remitente. Lo único que cambia es de dónde salen los datos.
    """
    quien = normalizar_texto(orden_dict.get("solicitado_por") or "")
    depto = normalizar_texto(orden_dict.get("departamento") or "")
    firma = quien + (f" ({depto})" if depto else "") if quien else depto
    return (
        "Estimado Proveedor,\n\n"
        "Se ha generado una nueva orden de compra formal con los siguientes detalles:\n\n"
        f"• Orden No: {orden_dict.get('numero') or ''}\n"
        f"• Fecha: {orden_dict.get('fecha') or ''}\n"
        f"• Proveedor: {orden_dict.get('proveedor') or 'Sin proveedor'}\n"
        f"• Solicitado por: {firma}\n\n"
        "Adjunto a este correo electrónico encontrará el documento oficial en formato PDF "
        "con el desglose y detalle completo de nuestro pedido.\n\n"
        "Por favor confirmar de recibido y tiempo estimado de entrega.\n\n"
        "Saludos cordiales,\n"
        "Sistema de Automatización de Inventarios.")


def anotar_envio(conn, doc_id, ok, detalle="", usuario=None):
    """Deja constancia de si la orden salió por correo, y de qué pasó si no salió.

    VA EN EL HISTORIAL y no en una columna: es un hecho con fecha, igual que los demás
    pasos, y es donde alguien va a mirar el día que el proveedor diga que nunca le llegó.

    NO ES UN PASO DE LA CADENA —no mueve la línea de sitio— así que se escribe aquí
    directamente y no por `avanzar_paso`: mandar el papel no es recibir la mercadería.

    Y EL FALLO SE ANOTA IGUAL QUE EL ACIERTO. Un correo que no salió y no deja rastro es
    una orden que todos dan por mandada: el proveedor no despacha, nadie entiende por qué,
    y se descubre el día que falta la mercadería.
    """
    conn.execute(
        """INSERT INTO pv_paso (documento_id, paso, usuario, observaciones)
           VALUES (?,?,?,?)""",
        (doc_id, "Enviada por correo" if ok else "El correo NO salió",
         usuario, normalizar_texto(detalle) or None))
    conn.commit()


def se_envio_por_correo(orden_dict):
    """Si esa orden ya salió por correo alguna vez. Para no mandarla dos veces sola."""
    return any(p["paso"] == "Enviada por correo"
               for p in (orden_dict.get("pasos") or []))


def reclamos(conn, limite=200):
    """Las órdenes a las que les falta mercadería y nadie ha cerrado todavía.

    ES LA LISTA QUE NO EXISTÍA. Hasta ahora, lo que no llegaba se descubría línea por
    línea abriendo órdenes de una en una — o sea, no se descubría: se pagaba completo.

    Va ordenada por lo que vale el faltante, de mayor a menor. Reclamar cuesta una
    llamada y un correo, y con la lista por fecha lo primero que se mira es lo último que
    pasó, que no siempre es lo que más duele.
    """
    pendientes = []
    for fila in conn.execute(
            """SELECT DISTINCT d.id FROM pv_documento d
                 JOIN pv_movimiento m ON m.documento_id = d.id
                WHERE d.tipo = ? AND m.cantidad_recibida IS NOT NULL
                  AND m.cantidad_recibida < m.cantidad
                ORDER BY d.fecha DESC LIMIT ?""",
            (TIPO_COMPRA, max(1, min(int(limite or 200), 500)))):
        o = orden(conn, fila["id"])
        if not o or not o["pendiente_de_credito"]:
            continue
        o.pop("lineas", None)
        o.pop("pasos", None)
        pendientes.append(o)
    pendientes.sort(key=lambda o: -o["faltante_valor"])
    con_precio = [o for o in pendientes if not o["faltante_sin_precio"]]
    return {
        "ordenes": pendientes,
        "total": sum(o["faltante_valor"] for o in pendientes),
        # Cuántas órdenes tienen alguna línea sin precio: su faltante vale más de lo que
        # dice el total, y decirlo es la diferencia entre una cifra y una cifra creíble.
        "incompletas": len(pendientes) - len(con_precio),
    }


def marcar_pedida(conn, doc_id):
    """De «Solicitado» a «Pendiente de Ingreso»: ya se le mandó al proveedor.

    Son dos cosas distintas y la hoja las distingue —69 solicitadas y 449 pendientes de
    ingreso—: una está pedida dentro de la casa y la otra está en manos del proveedor. A
    quien persigue un pedido le cambia a quién llamar.
    """
    o = orden(conn, doc_id)
    if not o:
        raise ValueError("Esa orden de compra no existe.")
    conn.execute(
        "UPDATE pv_movimiento SET estado = 'Pendiente de Ingreso' "
        "WHERE documento_id = ? AND estado = 'Solicitado'", (doc_id,))
    conn.commit()
    return orden(conn, doc_id)


def borrar_orden(conn, doc_id):
    """Borra una orden de compra entera. Para la que se generó por error.

    HACÍA FALTA PORQUE EL SUGERIDO GENERA EN LOTE: se aprieta un botón y nacen varias
    órdenes de una vez. Sin forma de deshacerlo, una tanda equivocada se quedaba para
    siempre ensuciando la lista de pendientes y el «en camino» de cada bodega, que es lo
    que después hace que no se pida lo que sí hace falta.

    DOS COSAS NO SE PUEDEN BORRAR, y las dos por la misma razón —que ya no son solo un
    papel de la casa—:

      · Las que vinieron de la hoja. Ahí la verdad la lleva la hoja; borrarla aquí haría
        que las dos dijeran cosas distintas, y la próxima importación la traería de vuelta.
      · Las que ya entraron al inventario. Esa mercadería está en una bodega: borrar la
        orden no la saca del estante, solo borra de dónde salió. Para eso está registrar
        un ajuste de inventario, que deja escrito qué se corrigió y por qué.

    Que ya se le haya mandado al proveedor NO lo impide: justamente la orden mandada por
    error es la que más urge sacar de la lista. Pero el proveedor ya la tiene, así que lo
    que esto no hace es avisarle — eso es una llamada, y la pantalla lo dice.

    Se lleva las pruebas con sus archivos: una foto colgando de un paso de una orden que
    ya no existe no la encuentra nadie, y ocupa el volumen para siempre.
    """
    o = orden(conn, doc_id)
    if not o:
        raise ValueError("Esa orden de compra no existe.")
    if o["origen"] != ORIGEN_APP:
        raise ValueError(
            "Esa orden vino de la hoja de cálculo y no se puede borrar desde aquí. "
            "Corregila en la hoja.")
    recibidas = [l for l in o["lineas"] if l["estado"] == ESTADO_EN_BODEGA]
    if recibidas:
        raise ValueError(
            f"Esa orden ya entró al inventario ({len(recibidas)} de "
            f"{len(o['lineas'])} líneas recibidas), así que borrarla dejaría mercadería "
            "en la bodega sin decir de dónde salió. Registrá un ajuste de inventario.")

    # LOS ARCHIVOS NO SE BORRAN SOLOS. Las filas sí: las claves foráneas están encendidas
    # y todo cuelga del documento con ON DELETE CASCADE, así que borrar la cabecera se
    # lleva líneas, pasos y adjuntos. Lo que la base no sabe es que detrás de cada fila de
    # pv_adjunto hay un archivo en el disco; sin esta vuelta quedarían fotos de órdenes
    # que ya no existen, ocupando el volumen para siempre y sin forma de llegar a ellas.
    # Los DELETE de abajo son redundantes con la cascada a propósito: dicen en voz alta
    # qué se lleva esto, y no dependen de que el PRAGMA esté puesto en la conexión.
    _borrar_documento(conn, doc_id)
    conn.commit()
    return {"numero": o["numero"], "proveedor": o["proveedor"],
            "lineas": len(o["lineas"]), "se_habia_mandado": se_envio_por_correo(o)}


def _borrar_documento(conn, doc_id):
    """Borra un documento y todo lo que cuelga de él, archivos incluidos. NO pregunta.

    Si se puede o no es de quien llama: `borrar_orden` tiene sus reglas y la limpieza de
    arranque tiene las suyas. Esto es solo el CÓMO, escrito una vez — con dos copias,
    el día que aparezca una tabla nueva colgando del documento una de las dos se queda
    sin actualizar y deja filas huérfanas que nadie busca.

    Los DELETE son redundantes con la cascada a propósito: dicen en voz alta qué se lleva
    esto, y no dependen de que el PRAGMA esté puesto en la conexión.
    """
    import proveeduria_adjuntos as pva
    pasos = [p["id"] for p in conn.execute(
        "SELECT id FROM pv_paso WHERE documento_id = ?", (doc_id,))]
    # LOS ARCHIVOS NO SE BORRAN SOLOS. Las filas sí, por la cascada; lo que la base no
    # sabe es que detrás de cada fila de pv_adjunto hay un archivo en el disco. Sin esta
    # vuelta quedarían fotos de órdenes que ya no existen, ocupando el volumen para
    # siempre y sin forma de llegar a ellas.
    for lista in pva.de_los_pasos(conn, pasos).values():
        for adjunto in lista:
            pva.borrar(conn, adjunto["id"])
    conn.execute("DELETE FROM pv_paso_linea WHERE paso_id IN "
                 "(SELECT id FROM pv_paso WHERE documento_id = ?)", (doc_id,))
    conn.execute("DELETE FROM pv_paso WHERE documento_id = ?", (doc_id,))
    conn.execute("DELETE FROM pv_credito WHERE documento_id = ?", (doc_id,))
    conn.execute("DELETE FROM pv_movimiento WHERE documento_id = ?", (doc_id,))
    conn.execute("DELETE FROM pv_documento WHERE id = ?", (doc_id,))


# ---------------------------------------------------------------------------
# El inventario inicial: dejar el stock exactamente en lo que dice el archivo
# ---------------------------------------------------------------------------

def contados_del_archivo(bodega):
    """Lo que una pestaña dice que hay, UNA SOLA LÍNEA POR CÓDIGO.

    Devuelve `(lineas, repetidos)`: las líneas listas para `registrar` y la lista de los
    códigos que venían más de una vez, con los valores que traían.

    POR QUÉ HAY QUE JUNTARLOS ANTES. Un código repetido no es raro en esta hoja: trae 94
    repetidos en el catálogo, y además la bodega la dice la COLUMNA de cada fila, no la
    pestaña — así que un producto que esté en «INV_COCINA» y en «INV_RESTAURANTE»
    diciendo las dos «F&B» llega aquí dos veces en la misma bodega. Mandadas tal cual,
    son dos líneas que fijan el mismo stock y la segunda deshace a la primera.

    DOS VECES EL MISMO NÚMERO ES UN DATO REPETIDO, NO DOS ESTANTES, y por eso se queda en
    uno en vez de sumarse. En la hoja el «Stock Actual» de cada fila es un SUMIFS sobre el
    historial de esa bodega: dos filas del mismo producto y la misma bodega calculan
    forzosamente lo mismo. Sumándolas, el inventario arrancaría al doble.

    DOS NÚMEROS DISTINTOS NO SE RESUELVEN SOLOS. No hay forma de saber cuál de los dos es
    el estante, y elegir uno sería inventar inventario; así que ese producto se deja
    fuera —se queda como estaba— y se nombra, que es lo que se puede arreglar en la hoja.
    Es la misma regla que el resto del módulo: lo que no se sabe se señala, no se adivina.
    """
    por_codigo, orden = {}, []
    for l in (bodega.get("lineas") or []):
        codigo = normalizar_codigo(l.get("codigo"))
        if not codigo:
            continue
        # Una celda vacía no es un cero: es una fila que la pestaña todavía no cuenta.
        # Un número que no se entiende tampoco, y por lo mismo se trata igual.
        try:
            contado = round(float(str(l.get("stock")).replace(",", ".").strip()), 3)
        except (TypeError, ValueError):
            continue
        if codigo not in por_codigo:
            por_codigo[codigo] = []
            orden.append(codigo)
        por_codigo[codigo].append(contado)

    lineas, repetidos = [], []
    for codigo in orden:
        valores = por_codigo[codigo]
        distintos = sorted(set(valores))
        if len(valores) > 1:
            repetidos.append({
                "codigo": codigo, "veces": len(valores), "valores": distintos,
                # None cuando no coinciden: es la marca de que ese NO se cargó.
                "stock": distintos[0] if len(distintos) == 1 else None})
        if len(distintos) > 1:
            continue
        lineas.append({"codigo": codigo, "contado": distintos[0]})
    return lineas, repetidos


def aplicar_inventario_inicial(conn, bodegas, fecha=None, usuario=None,
                               observaciones="", solo=None):
    """Deja cada bodega EXACTAMENTE en el stock que trae el archivo, y pone sus niveles.

    «TAL CUAL Y SIN AJUSTES» ES LO QUE SE PIDIÓ, y es lo que hace: al terminar, el stock
    de cada producto en cada bodega es el número del archivo. Ni más ni menos, sin que
    haya que revisar ninguna diferencia.

    LO QUE SE ESCRIBE POR DEBAJO ES UN MOVIMIENTO, y conviene saberlo: en este sistema el
    stock no es una columna que se pise, es la suma del libro (ver `existencias`). Así que
    «poner el stock en 40» se escribe como el movimiento que hace que la suma dé 40. La
    cuenta la hace `registrar`, que ya sabe hacerla, y queda con tipo INVENTARIO INICIAL
    —no AJUSTE— para que el arranque de un período no aparezca como el mayor ajuste del
    año y entierre los ajustes de verdad.

    Lo normal es correrlo con las bodegas vacías, justo después de la limpieza: entonces
    el movimiento ES el número del archivo, sin resta ninguna. Si algo quedaba, el stock
    acaba igual en lo que dice el archivo — que es lo que se pidió— y la vista previa ya
    había dicho cuánto había antes.

    `solo` limita a ciertas bodegas, para poder cargarlas de a una.
    """
    hechas, avisos, fallos, sin_catalogo = [], [], [], []
    repetidos = []
    for b in bodegas or []:
        nombre = normalizar_texto(b.get("bodega")).upper()
        if solo is not None and nombre not in solo:
            continue
        # UNA SOLA LÍNEA POR CÓDIGO, y solo las que traen número. El porqué de las dos
        # cosas está en `contados_del_archivo`.
        con_numero, repes = contados_del_archivo(b)
        for r in repes:
            repetidos.append(dict(r, bodega=nombre))
        # Y SOLO LO QUE TIENE FICHA. `registrar` se niega a mover un código que no está en
        # el catálogo —con razón: casi siempre es un código mal escrito, y creándolo solo
        # se fabrica un producto fantasma que a partir de ahí parece legítimo—. Pero aquí
        # eso tiraría la bodega ENTERA por un código viejo, y con 1.400 productos esperando
        # eso es no poder arrancar. Se apartan, se cuentan y se cargan los demás; la vista
        # previa ya los había nombrado uno por uno, que es cuando se pueden arreglar.
        lineas = [l for l in con_numero if _producto(conn, l["codigo"])]
        saltadas = [l["codigo"] for l in con_numero if not _producto(conn, l["codigo"])]
        if saltadas:
            sin_catalogo.append({"bodega": nombre, "codigos": sorted(set(saltadas))[:50],
                                 "total": len(saltadas)})
        if not lineas:
            continue
        try:
            doc, avisa = registrar(conn, TIPO_INICIAL, nombre, lineas, fecha=fecha,
                                   observaciones=observaciones
                                   or f"Inventario inicial de {nombre}",
                                   usuario=usuario)
        except ValueError as e:
            # UNA BODEGA QUE FALLA NO TUMBA A LAS DEMÁS, y se dice cuál y por qué. Lo
            # normal que la tira es un código que no está en el catálogo, y eso se
            # arregla en una pestaña sin tener que volver a cargarlo todo.
            fallos.append({"bodega": nombre, "motivo": str(e)})
            continue
        avisos.extend(avisa)
        # DOCUMENTO VACÍO QUIERE DECIR QUE YA ESTABA ASÍ, y no es un error: `registrar` no
        # escribe un documento cuando lo contado coincide con lo que hay. Pasa al cargar
        # el mismo archivo dos veces, que es lo que lo vuelve seguro de repetir — el
        # stock queda en lo que dice el archivo, se corra una vez o tres.
        hechas.append({"bodega": nombre,
                       "numero": doc["numero"] if doc else None,
                       "lineas": len(doc.get("lineas") or []) if doc else 0,
                       "ya_estaba": doc is None,
                       "productos": len(lineas)})

    # Y LOS NIVELES, DESPUÉS DEL STOCK. En este orden porque `guardar_nivel` exige que el
    # producto esté en el catálogo, igual que `registrar`: si algo va a fallar por un
    # código que no existe, que falle antes de dejar medio inventario puesto.
    niveles, sin_ficha = 0, []
    for b in bodegas or []:
        nombre = normalizar_texto(b.get("bodega")).upper()
        if solo is not None and nombre not in solo:
            continue
        for l in b.get("lineas") or []:
            if l.get("minimo") is None and l.get("maximo") is None:
                continue
            try:
                if guardar_nivel(conn, l["codigo"], l.get("bodega") or nombre,
                                 l.get("minimo"), l.get("maximo"), usuario=usuario):
                    niveles += 1
            except ValueError as e:
                sin_ficha.append({"codigo": l["codigo"], "bodega": nombre,
                                  "motivo": str(e)})

    # CÓMO QUEDARON LAS BODEGAS QUE SE TOCARON, y en concreto cuántas líneas quedan en
    # rojo. No todas las arregla este archivo: un producto con salidas viejas que la
    # pestaña no trae —o que trae con la celda de stock vacía— no se toca, a propósito,
    # y se queda en el negativo que ya tenía. Contándolas aquí, eso se sabe al terminar
    # de cargar y no el día que alguien vaya a buscar el producto; calladas, la carga
    # parece que dejó el inventario limpio cuando no es verdad.
    negativos = []
    for h in hechas:
        for f in existencias(conn, departamento=h["bodega"]):
            if f["stock"] < 0:
                negativos.append({"bodega": h["bodega"], "codigo": f["codigo"],
                                  "descripcion": f["descripcion"],
                                  "stock": f["stock"]})
    negativos.sort(key=lambda n: n["stock"])

    return {"bodegas": hechas, "niveles": niveles, "avisos": avisos,
            "negativos": negativos[:200], "negativos_total": len(negativos),
            "fallos": fallos, "niveles_sin_poner": sin_ficha[:200],
            # LOS QUE NO SE CARGARON POR NO TENER FICHA. Van en el resultado y no solo en
            # la vista previa: lo que se saltó hay que poder leerlo DESPUÉS de aplicar,
            # cuando alguien se pregunte por qué un producto no aparece en la bodega.
            "sin_catalogo": sin_catalogo,
            # LOS REPETIDOS, por lo mismo. Los que traían el mismo número se cargaron una
            # vez; los que traían números distintos NO se cargaron, y esos son los que
            # hay que arreglar en la hoja para que la próxima carga los deje puestos.
            # Los mismos nombres y los mismos tipos que en la vista previa: la pantalla
            # pinta las dos cosas, y un campo que es una lista antes y un número después
            # es exactamente el fallo que este módulo lleva cuatro arreglos persiguiendo.
            "repetidos": repetidos[:200],
            "repetidos_total": len(repetidos),
            "en_conflicto": [r for r in repetidos if r["stock"] is None][:200],
            "en_conflicto_total": len([r for r in repetidos if r["stock"] is None])}


def vista_del_inventario_inicial(conn, bodegas):
    """Qué quedaría en cada bodega si se aplicara, SIN tocar nada.

    Lo que hay hoy va al lado de lo que dice el archivo, bodega por bodega. No para
    revisar diferencias —un inventario inicial no corrige nada— sino para contestar la
    única pregunta que importa antes de apretar: ¿están las bodegas vacías, o esto se va
    a montar encima de algo que quedó sin limpiar?
    """
    salida = []
    for b in bodegas or []:
        nombre = normalizar_texto(b.get("bodega")).upper()
        hay = {f["codigo"]: f["stock"] for f in existencias(conn, departamento=nombre)}
        # LAS MISMAS LÍNEAS QUE SE VAN A CARGAR, no las filas del archivo: con un código
        # repetido las dos cifras no coinciden, y la pantalla estaría prometiendo un
        # número de productos y de unidades que no es el que va a quedar en la bodega.
        lineas, repetidos = contados_del_archivo(b)
        en_catalogo = {l["codigo"] for l in lineas if _producto(conn, l["codigo"])}
        salida.append({
            "bodega": nombre,
            "hoja": b.get("hoja"),
            "productos": len(lineas),
            "unidades": round(sum(l["contado"] for l in lineas), 3),
            "niveles": sum(1 for l in (b.get("lineas") or [])
                           if l.get("minimo") is not None or l.get("maximo") is not None),
            # LO QUE YA HABÍA. Si esto no es cero, la limpieza no se hizo (o se hizo a
            # medias), y conviene saberlo ANTES y no al ver un stock que no cuadra.
            "habia_productos": sum(1 for v in hay.values() if v),
            "habia_unidades": round(sum(v for v in hay.values() if v), 3),
            # LOS CÓDIGOS QUE NO ESTÁN EN EL CATÁLOGO tiran la bodega entera al aplicar
            # (`registrar` no inventa fichas, a propósito). Se dicen aquí, que es cuando
            # todavía se pueden arreglar.
            "sin_ficha": sorted({l["codigo"] for l in lineas
                                 if l["codigo"] not in en_catalogo})[:50],
            "sin_ficha_total": len([l for l in lineas
                                    if l["codigo"] not in en_catalogo]),
            # LOS CÓDIGOS REPETIDOS, ANTES DE APRETAR. Los que traen el mismo número se
            # cargan una sola vez y no hacen daño; los que traen números distintos NO se
            # cargan, porque no hay forma de saber cuál es el estante. Aquí es cuando se
            # pueden arreglar en la hoja — después hay que volver a subirla entera.
            "repetidos": repetidos[:50],
            "repetidos_total": len(repetidos),
            "en_conflicto": [r for r in repetidos if r["stock"] is None][:50],
            "en_conflicto_total": len([r for r in repetidos if r["stock"] is None]),
        })
    return salida


# ---------------------------------------------------------------------------
# La limpieza de arranque: empezar un período sin arrastres
# ---------------------------------------------------------------------------
#
# QUÉ PROBLEMA RESUELVE. Al arrancar un inventario nuevo queda detrás un rastro de
# órdenes viejas, y la parte que estorba de verdad no son las recibidas —esas son
# historia, y la historia no molesta— sino las que quedaron A MEDIO CAMINO: líneas en
# «Solicitado» o «Pendiente de Ingreso» de compras que nunca llegaron y ya nunca van a
# llegar. Medido en la hoja del lodge: de 493 órdenes importadas, 73 seguían esperando
# mercadería, la más vieja de agosto.
#
# Esas líneas no son stock —solo «Recibido» cuenta como existencias— pero sí cuentan como
# «en camino», y el pedido sugerido las resta de lo que hay que pedir. O sea que el
# sistema deja de pedir cosas que sí faltan porque cree que vienen en un bote de agosto.
# Esa es la limpieza que de verdad hace falta, y la buena noticia es que es la segura: no
# toca ni una unidad de inventario.
#
# BORRAR ÓRDENES ENTERAS ES OTRA COSA, y por eso va aparte y con sus propios frenos. Una
# orden recibida es de dónde salió la mercadería que está en el estante; borrarla no la
# saca del estante, solo borra la explicación. Y las órdenes alimentan el Checkbook por
# mes, así que borrar las de noviembre cambia cifras de un mes ya cerrado.

def _anteriores(conn, hasta, incluir_hoja):
    """Las órdenes de compra con fecha ANTERIOR a `hasta`, con lo que hace falta para
    decidir: de dónde vinieron, cuántas líneas ya entraron al inventario y cuánto valen."""
    origenes = (ORIGEN_APP, ORIGEN_HOJA) if incluir_hoja else (ORIGEN_APP,)
    marcas = ",".join("?" * len(origenes))
    return [dict(x) for x in conn.execute(
        f"""SELECT d.id, d.numero, d.fecha, d.origen, p.nombre AS proveedor,
                   COUNT(m.id) AS lineas,
                   SUM(CASE WHEN m.estado = ? THEN 1 ELSE 0 END) AS recibidas,
                   SUM(CASE WHEN m.estado = ?
                            THEN COALESCE(m.valor_unitario, 0)
                                 * COALESCE(m.cantidad_recibida, m.cantidad)
                            ELSE 0 END) AS valor_recibido
              FROM pv_documento d
              LEFT JOIN pv_movimiento m ON m.documento_id = d.id
              LEFT JOIN pv_proveedor p ON p.id = d.proveedor_id
             WHERE d.tipo = ? AND d.fecha < ? AND d.origen IN ({marcas})
             GROUP BY d.id ORDER BY d.fecha, d.id""",
        (ESTADO_EN_BODEGA, ESTADO_EN_BODEGA, TIPO_COMPRA, hasta) + origenes)]


def _corte(hasta):
    iso = fecha_iso(hasta)
    if not iso:
        raise ValueError("Falta la fecha de corte, o no se entiende.")
    return iso


def limpieza_previa(conn, hasta, incluir_hoja=False):
    """Qué se llevaría la limpieza, SIN tocar nada.

    Va antes de borrar, y es la mitad importante de esto. Borrar órdenes no se deshace, y
    «se borraron 184 órdenes» no se puede revisar: hace falta saber cuántas ya habían
    entrado al inventario y cuánta plata representan ANTES de decir que sí. Es la misma
    regla que la pantalla del conteo, que enseña ficha por ficha qué cambiaría.
    """
    hasta = _corte(hasta)
    # SE CUENTAN LAS DOS SIEMPRE, aunque la casilla de la hoja esté sin marcar, y después
    # se filtra. Contando solo lo que se va a borrar, la pantalla decía «ninguna anterior
    # a esa fecha» con 184 esperando detrás — y «ninguna» se lee como «ya está limpio»,
    # que es justo lo contrario de lo que pasa. Es el mismo error que el guión del
    # itinerario: una respuesta en blanco que parece contestada.
    todas = _anteriores(conn, hasta, True)
    ordenes = [o for o in todas if incluir_hoja or o["origen"] == ORIGEN_APP]
    con_recibidas = [o for o in ordenes if o["recibidas"]]
    pendientes = [dict(x) for x in conn.execute(
        """SELECT COALESCE(NULLIF(TRIM(COALESCE(m.departamento, d.departamento)), ''),
                           'sin bodega') AS bodega,
                  d.origen, COUNT(*) AS lineas, COUNT(DISTINCT d.id) AS ordenes
             FROM pv_movimiento m JOIN pv_documento d ON d.id = m.documento_id
            WHERE d.tipo = ? AND d.fecha < ? AND m.estado <> ?
            GROUP BY bodega, d.origen ORDER BY lineas DESC""",
        (TIPO_COMPRA, hasta, ESTADO_EN_BODEGA))]
    return {
        "hasta": hasta,
        "incluye_hoja": incluir_hoja,
        "ordenes": {
            "total": len(ordenes),
            "app": sum(1 for o in ordenes if o["origen"] == ORIGEN_APP),
            "hoja": sum(1 for o in ordenes if o["origen"] == ORIGEN_HOJA),
            "con_recibidas": len(con_recibidas),
            "valor_recibido": sum(o["valor_recibido"] or 0 for o in con_recibidas),
            "lista": ordenes[:300],
            # CUÁNTAS HAY ANTES DE FILTRAR, y cuántas se quedan fuera por venir de la
            # hoja. Sin estas dos, la pantalla no tiene cómo distinguir «no hay nada
            # viejo» de «hay 184 y ninguna se va a tocar», que es la diferencia entre
            # dar el trabajo por hecho y saber que falta marcar una casilla.
            "hay_en_total": len(todas),
            "fuera_por_la_hoja": len(todas) - len(ordenes),
        },
        # LAS LÍNEAS A MEDIO CAMINO VAN APARTE porque son otra decisión: borrarlas no
        # toca el inventario, borrar la orden entera sí puede.
        "lineas_a_medias": {
            "total": sum(p["lineas"] for p in pendientes),
            "de_la_hoja": sum(p["lineas"] for p in pendientes
                              if p["origen"] == ORIGEN_HOJA),
            "por_bodega": pendientes,
        },
    }


def cerrar_lineas_viejas(conn, hasta, usuario=None):
    """Quita las líneas que quedaron a medio camino en órdenes anteriores a `hasta`.

    NO TOCA EL INVENTARIO, y por eso es la limpieza segura: solo «Recibido» cuenta como
    existencias, así que lo que esto se lleva no estaba en ninguna bodega. Lo que sí
    estaba es en el «en camino», que es de donde el pedido sugerido descuenta — el daño
    de dejarlas no es una cifra de más, es que el sistema no pida algo que sí falta.

    VAN LAS DE LA HOJA TAMBIÉN, al revés que `anular` y `borrar_orden`. La razón por la
    que ellas se niegan es que la hoja las traería de vuelta y entre medias el inventario
    diría una cosa distinta según cuándo se mire; aquí no aplica, porque esto se hace
    JUSTO ANTES de importar el archivo nuevo y porque lo que se quita no es inventario.
    Si el archivo nuevo todavía las trae, volverán — y entonces lo que hay que arreglar
    es el archivo, no la base.

    LA ORDEN QUE SE QUEDA SIN NINGUNA LÍNEA SE VA CON ELLAS: una cabecera sin líneas no
    es una orden, es un número en una lista que al abrirlo no tiene nada.
    """
    hasta = _corte(hasta)
    afectadas = [dict(x) for x in conn.execute(
        """SELECT d.id, d.numero, d.origen, COUNT(*) AS a_medias
             FROM pv_movimiento m JOIN pv_documento d ON d.id = m.documento_id
            WHERE d.tipo = ? AND d.fecha < ? AND m.estado <> ?
            GROUP BY d.id ORDER BY d.id""",
        (TIPO_COMPRA, hasta, ESTADO_EN_BODEGA))]
    if not afectadas:
        return {"hasta": hasta, "lineas": 0, "ordenes": 0, "ordenes_vaciadas": 0,
                "numeros": []}

    quitadas = vaciadas = 0
    numeros = []
    for o in afectadas:
        cur = conn.execute(
            "DELETE FROM pv_movimiento WHERE documento_id = ? AND estado <> ?",
            (o["id"], ESTADO_EN_BODEGA))
        quitadas += cur.rowcount or 0
        numeros.append(o["numero"])
        queda = conn.execute(
            "SELECT COUNT(*) FROM pv_movimiento WHERE documento_id = ?",
            (o["id"],)).fetchone()[0]
        if not queda:
            _borrar_documento(conn, o["id"])
            vaciadas += 1
    conn.commit()
    return {"hasta": hasta, "lineas": quitadas, "ordenes": len(afectadas),
            "ordenes_vaciadas": vaciadas, "numeros": numeros[:300]}


def borrar_ordenes_anteriores(conn, hasta, incluir_hoja=False, incluir_recibidas=False,
                              usuario=None):
    """Borra las órdenes de compra anteriores a `hasta`. Es irreversible.

    DOS FRENOS, y los dos se pueden soltar a conciencia porque hay un caso real en que
    hay que soltarlos —arrancar un inventario de cero— pero ninguno por descuido:

      · `incluir_recibidas`. Una orden recibida es de dónde salió la mercadería que está
        en el estante. Borrarla no la saca del estante: borra la explicación, y el stock
        de esos productos baja solo. SOLO tiene sentido si justo después se carga un
        conteo físico que vuelva a fijar las existencias — que es exactamente lo que se
        hace al arrancar un período.
      · `incluir_hoja`. Lo de la hoja lo manda la hoja, y la siguiente importación lo
        trae de vuelta; borrarlo aquí casi nunca sirve de nada, porque `cargar()` ya
        borra TODO lo suyo antes de recargar. Está para el caso en que el archivo nuevo
        ya no las trae y hay que sacarlas de en medio mientras tanto.

    Lo que esto NO hace es avisar a nadie: las órdenes borradas que se le habían mandado
    al proveedor siguen estando en su correo. Eso es una llamada.
    """
    hasta = _corte(hasta)
    ordenes = _anteriores(conn, hasta, incluir_hoja)
    if not incluir_recibidas:
        ordenes = [o for o in ordenes if not o["recibidas"]]
    if not ordenes:
        return {"hasta": hasta, "borradas": 0, "app": 0, "hoja": 0, "recibidas": 0,
                "valor_recibido": 0, "numeros": []}

    for o in ordenes:
        _borrar_documento(conn, o["id"])
    conn.commit()
    return {
        "hasta": hasta,
        "borradas": len(ordenes),
        "app": sum(1 for o in ordenes if o["origen"] == ORIGEN_APP),
        "hoja": sum(1 for o in ordenes if o["origen"] == ORIGEN_HOJA),
        # CUÁNTAS DE LAS BORRADAS YA ERAN INVENTARIO, para que el resumen pueda decirlo.
        # Es el dato que convierte «se borraron 184 órdenes» en algo que se puede revisar.
        "recibidas": sum(1 for o in ordenes if o["recibidas"]),
        "valor_recibido": sum(o["valor_recibido"] or 0 for o in ordenes),
        "numeros": [o["numero"] for o in ordenes][:300],
    }


# ---------------------------------------------------------------------------
# Lo que hay que revisar
# ---------------------------------------------------------------------------

def revisiones(conn):
    """Lo que la hoja trae mal y nadie puede arreglar automáticamente.

    SE ENSEÑA EN VEZ DE CALLARSE, y es la decisión más importante de este módulo. Medido
    sobre la hoja del lodge: 94 códigos repetidos, 68 códigos movidos que no existen en el
    catálogo, 17 productos con stock negativo y 395 sin precio. Arreglarlo por mi cuenta
    sería inventar datos de bodega; esconderlo sería estrenar una pantalla que da cifras
    con toda seguridad y están mal.

    Así que la pantalla lo dice, y proveeduría decide. Es la misma regla que el resto del
    sistema: lo que no se sabe se señala, no se adivina.
    """
    def uno(sql, params=()):
        return [dict(r) for r in conn.execute(sql, params)]

    # Desglosado por bodega: quien tiene que cuadrar un stock negativo es el
    # departamento donde está, y en el general ese rojo puede quedar tapado por el
    # positivo de otra bodega del mismo producto.
    negativos = [f for f in existencias(conn, desglosar=True) if f["stock"] < 0]
    huerfanos = uno(
        """SELECT m.codigo, MAX(m.descripcion) AS descripcion,
                  COUNT(*) AS movimientos
             FROM pv_movimiento m
             LEFT JOIN pv_producto p ON p.codigo = m.codigo
            WHERE p.id IS NULL
            GROUP BY m.codigo ORDER BY COUNT(*) DESC""")
    sin_precio = uno(
        """SELECT codigo, descripcion, departamento FROM pv_producto
            WHERE valor_unitario IS NULL ORDER BY descripcion""")
    return {
        "negativos": [{"codigo": f["codigo"], "descripcion": f["descripcion"],
                       "departamento": f["departamento"], "stock": f["stock"]}
                      for f in negativos],
        "huerfanos": huerfanos,
        "sin_precio": sin_precio,
    }
