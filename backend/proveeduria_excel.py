"""Lee la hoja de proveeduría del lodge («INVENTARIO CWL») y la carga en la base.

POR QUÉ SOLO CUATRO PESTAÑAS. La hoja tiene 19, pero quince de ellas son vistas: las
nueve «INV_<área>» y «INVENTARIO_GENERAL» son SUMIFS sobre el historial, y las cuatro de
categoría (ABARROTES, VERDURA, CARNE Y MARISCOS, LIMPIEZA) son un SEGUNDO sistema con
códigos propios —«ACAP» donde el catálogo dice «108194»— que no cruza con el primero.

Importar las dos cosas sería estrenar la pantalla con el problema que la hoja ya tiene:
dos inventarios del mismo almacén. Así que se lee lo que es dato —Productos, Provedores,
Detalle de cuentas e HISTORIAL GENERAL— y lo demás se recalcula. Si el lodge decide que
las pestañas de categoría son las buenas, se migran esos códigos al catálogo y esto no
cambia.

NO SE INVENTA NADA Y NO SE PIERDE NADA. Lo que no se entiende no se descarta en silencio:
cada fila rechazada vuelve en el informe, con su motivo, para que proveeduría la vea.
"""
import io

import proveeduria as pv

# Las pestañas que SÍ son datos.
HOJA_PRODUCTOS = "Productos"
HOJA_PROVEEDORES = "Provedores"      # así está escrito en la hoja del lodge
HOJA_CUENTAS = "Detalle de cuentas"
HOJA_HISTORIAL = "HISTORIAL GENERAL"


def _celdas(ws, desde=1):
    for i, fila in enumerate(ws.iter_rows(values_only=True), start=1):
        if i < desde:
            continue
        if all(v is None or str(v).strip() == "" for v in fila):
            continue
        yield i, fila


def _col(fila, n):
    return fila[n] if n is not None and n < len(fila) else None


def _numero(valor):
    """Un número de la hoja, o None. El cero SÍ es un número: «mínimo 0» significa que
    de ese producto no hace falta tener nada, y tirarlo lo dejaría sin nivel."""
    if valor is None or str(valor).strip() == "":
        return None
    try:
        return float(str(valor).replace(",", ".").strip())
    except (TypeError, ValueError):
        return None


def leer(ruta):
    """Devuelve {'productos': [...], 'proveedores': [...], 'cuentas': [...],
    'movimientos': [...], 'rechazos': [...]} desde el archivo .xlsx."""
    from openpyxl import load_workbook

    wb = load_workbook(ruta, data_only=True, read_only=True)
    hojas = set(wb.sheetnames)
    faltan = [h for h in (HOJA_PRODUCTOS, HOJA_HISTORIAL) if h not in hojas]
    if faltan:
        raise ValueError(
            "El archivo no parece la hoja de proveeduría: le faltan las pestañas "
            + ", ".join(f"«{h}»" for h in faltan))

    rechazos = []

    def rechazar(hoja, fila, motivo, texto=""):
        rechazos.append({"hoja": hoja, "fila": fila, "motivo": motivo,
                         "texto": pv.normalizar_texto(texto)[:70]})

    # --- Proveedores ---
    proveedores = []
    if HOJA_PROVEEDORES in hojas:
        for i, f in _celdas(wb[HOJA_PROVEEDORES], desde=2):
            nombre = pv.normalizar_texto(_col(f, 0))
            if not nombre:
                rechazar(HOJA_PROVEEDORES, i, "sin nombre")
                continue
            try:
                dias = int(float(_col(f, 6)))
            except (TypeError, ValueError):
                dias = None
            proveedores.append({
                "nombre": nombre, "tipo_compra": pv.normalizar_texto(_col(f, 1)),
                "contacto": pv.normalizar_texto(_col(f, 2)),
                "correo": pv.normalizar_texto(_col(f, 3)),
                "nombre_contacto": pv.normalizar_texto(_col(f, 4)),
                "condicion": pv.normalizar_texto(_col(f, 5)).title(),
                "dias_credito": dias,
                "dias_pedido": pv.normalizar_texto(_col(f, 7)),
                "dias_entrega": pv.normalizar_texto(_col(f, 8)),
            })

    # --- Productos ---
    #
    # EL CÓDIGO REPETIDO NO SE FUNDE. Medido: 94 de 1.464. Fundirlos sumaría el stock de
    # dos productos distintos que comparten código por error de captura, y el resultado
    # se vería perfectamente normal en pantalla. Se queda el primero y los demás se
    # listan para que proveeduría diga cuál vale.
    productos, vistos = [], {}
    for i, f in _celdas(wb[HOJA_PRODUCTOS], desde=2):
        codigo = pv.normalizar_codigo(_col(f, 1))
        descripcion = pv.normalizar_texto(_col(f, 2))
        if not codigo:
            rechazar(HOJA_PRODUCTOS, i, "sin código", descripcion)
            continue
        if codigo in vistos:
            rechazar(HOJA_PRODUCTOS, i,
                     f"código repetido (ya estaba en la fila {vistos[codigo]})",
                     f"{codigo} · {descripcion}")
            continue
        vistos[codigo] = i
        productos.append({
            "codigo": codigo,
            "descripcion": descripcion or codigo,
            "unidad": pv.normalizar_texto(_col(f, 3)).upper(),
            "area": pv.normalizar_texto(_col(f, 0)).upper(),
            "departamento": pv.normalizar_texto(_col(f, 7)).upper(),
            "valor_unitario": pv.centimos(_col(f, 4)),
            "proveedor": pv.normalizar_texto(_col(f, 5)),
        })

    # --- Plan de cuentas ---
    cuentas = []
    if HOJA_CUENTAS in hojas:
        for i, f in _celdas(wb[HOJA_CUENTAS], desde=6):
            codigo = pv.normalizar_texto(_col(f, 0))
            if not codigo:
                continue
            cuentas.append({"codigo": codigo,
                            "grupo": pv.normalizar_texto(_col(f, 1)),
                            "nombre": pv.normalizar_texto(_col(f, 3)),
                            "detalle": pv.normalizar_texto(_col(f, 4))})

    # --- Los mínimos y máximos de cada bodega ---
    #
    # SON LAS ÚNICAS COLUMNAS DE LAS PESTAÑAS «INV_<área>» QUE SON DATO. Todo lo demás de
    # esas quince pestañas es un SUMIFS sobre el historial, pero el mínimo y el máximo
    # están escritos a mano por quien lleva la bodega, y sin ellos no hay pedido sugerido.
    #
    # Las columnas se buscan POR SU ENCABEZADO y no por su posición: las pestañas tienen
    # entre 12 y 14 columnas, y en dos de ellas la primera columna ni siquiera se titula
    # «Código» —en INV_BAR dice «50000 - Cost of Sale» y en INV_STAFF_COMEDOR dice «f»—.
    # Buscando por posición, esas dos se perdían enteras: 362 de los 735 productos que
    # tienen niveles puestos.
    niveles = []
    for hoja in hojas:
        if not hoja.upper().startswith("INV") or hoja == "INVENTARIO_GENERAL":
            continue
        ws = wb[hoja]
        filas = list(ws.iter_rows(values_only=True))
        cab_i = next((i for i, f in enumerate(filas[:8])
                      if any("NIMO" in str(v or "").upper() for v in f)), None)
        if cab_i is None:
            rechazar(hoja, 1, "no se encontró la columna de mínimo")
            continue
        cab = [str(v or "").strip().upper() for v in filas[cab_i]]
        i_min = next((i for i, t in enumerate(cab) if "NIMO" in t), None)
        i_max = next((i for i, t in enumerate(cab) if "XIMO" in t), None)
        i_dep = next((i for i, t in enumerate(cab) if "DEPARTAMENTO" in t), 1)
        for n, f in enumerate(filas[cab_i + 1:], start=cab_i + 2):
            codigo = pv.normalizar_codigo(_col(f, 0))
            if not codigo:
                continue
            mn = _numero(_col(f, i_min))
            mx = _numero(_col(f, i_max)) if i_max is not None else None
            # Un producto sin ninguno de los dos no es una fila de niveles: es una fila
            # de la pestaña que todavía no tiene nivel puesto.
            if mn is None and mx is None:
                continue
            niveles.append({
                "codigo": codigo,
                "departamento": pv.normalizar_texto(_col(f, i_dep)).upper(),
                "minimo": mn, "maximo": mx,
            })

    # --- El historial, que es el libro ---
    movimientos = []
    for i, f in _celdas(wb[HOJA_HISTORIAL], desde=2):
        signo = pv.signo_de(_col(f, 3))
        codigo = pv.normalizar_codigo(_col(f, 4))
        fecha = pv.fecha_iso(_col(f, 1))
        descripcion = pv.normalizar_texto(_col(f, 5))
        try:
            cantidad = float(_col(f, 6))
        except (TypeError, ValueError):
            cantidad = None
        # CADA UNO DE ESTOS TRES RECHAZOS SE DICE. Un movimiento que se cae en silencio
        # es stock que falta en la pantalla sin que nada lo explique.
        if signo is None:
            rechazar(HOJA_HISTORIAL, i, "no dice si entra o sale", descripcion)
            continue
        if not codigo:
            rechazar(HOJA_HISTORIAL, i, "sin código de producto", descripcion)
            continue
        if cantidad is None:
            rechazar(HOJA_HISTORIAL, i, "cantidad ilegible", descripcion)
            continue
        if not fecha:
            rechazar(HOJA_HISTORIAL, i, "fecha ilegible", descripcion)
            continue
        numero = pv.normalizar_codigo(_col(f, 0)) or f"SN-{i}"
        tipo = pv.normalizar_texto(_col(f, 8)).upper() or "AJUSTE INVENTARIO"
        estado = pv.normalizar_texto(_col(f, 9)) or pv.ESTADO_EN_BODEGA
        movimientos.append({
            "numero": numero, "tipo": tipo, "fecha": fecha,
            "proveedor": pv.normalizar_texto(_col(f, 2)),
            "estado": estado,
            "codigo": codigo, "descripcion": descripcion,
            "cantidad": cantidad, "signo": signo,
            "departamento": pv.normalizar_texto(_col(f, 7)).upper(),
        })

    wb.close()
    return {"productos": productos, "proveedores": proveedores, "cuentas": cuentas,
            "movimientos": movimientos, "niveles": niveles, "rechazos": rechazos}


# ---------------------------------------------------------------------------
# El inventario inicial: de dónde se empieza a contar
# ---------------------------------------------------------------------------
#
# QUÉ ES Y EN QUÉ SE DIFERENCIA DE TODO LO DEMÁS. La hoja del lodge trae el conteo de
# cada bodega repartido en sus pestañas «INV_<área>», y hasta ahora de esas quince
# pestañas se leían DOS columnas: el mínimo y el máximo. El resto se descartaba porque
# era SUMIFS sobre el historial — o sea, una cuenta que la aplicación ya sabe hacer.
#
# Al ARRANCAR un período eso se da vuelta. No hay historial del que derivar nada: lo que
# hay es lo que alguien contó en el estante, y esa columna de «Stock Actual» deja de ser
# una cuenta repetida para ser EL dato. Es el único momento en que hay que creerle.
#
# POR ESO NO VA POR LA PUERTA DEL CONTEO FÍSICO, aunque se parezcan. Un conteo corrige
# un inventario que ya existe y su diferencia es noticia; esto declara desde dónde se
# empieza y su «diferencia» no significa nada. Ver `pv.TIPO_INICIAL`.
#
# EL GENERAL NO SE LEE, Y ES LA DECISIÓN QUE EVITA DUPLICAR EL INVENTARIO ENTERO:
# «INVENTARIO_GENERAL» es la suma de las demás pestañas, y la aplicación ya suma las
# bodegas sola cuando se le pide el general. Cargándolo como una bodega más, cada
# producto entraría dos veces y el inventario del lodge saldría al doble.

# Las columnas de una pestaña «INV_<área>», buscadas POR SU ENCABEZADO. No por posición:
# las pestañas tienen entre 12 y 14 columnas y en dos de ellas la primera ni siquiera se
# titula «Código» —en INV_BAR dice «50000 - Cost of Sale» y en INV_STAFF_COMEDOR, «f»—.
_COLUMNAS_DE_BODEGA = (
    ("stock", ("STOCK ACTUAL", "STOCK", "EXISTENCIA")),
    ("minimo", ("NIMO",)),
    ("maximo", ("XIMO",)),
    ("departamento", ("DEPARTAMENTO",)),
    ("descripcion", ("DESCRIPCI", "ARTICULO", "ARTÍCULO", "PRODUCTO")),
    ("unidad", ("UNIDAD", "UND")),
)

HOJA_GENERAL = "INVENTARIO_GENERAL"


def _bodega_del_nombre(hoja):
    """«INV_BAR» -> «BAR». La misma regla que usa el conteo físico."""
    nombre = hoja
    for prefijo in ("INV_", "INV ", "CONTEO_", "CONTEO "):
        if nombre.upper().startswith(prefijo):
            nombre = nombre[len(prefijo):]
            break
    return pv.normalizar_texto(nombre.replace("_", " ")).upper()


def leer_inventario_inicial(ruta):
    """Lo contado en cada bodega, con sus mínimos y máximos, desde las pestañas «INV_».

    Devuelve {'bodegas': [...], 'rechazos': [...], 'sin_valores': [...]}. No toca nada:
    aplicarlo es otro paso, y con la vista delante.
    """
    from openpyxl import load_workbook

    wb = load_workbook(ruta, data_only=True, read_only=True)
    pestañas = [h for h in wb.sheetnames
                if h.upper().startswith("INV") and h != HOJA_GENERAL]
    # Se dice que existe y que NO se leyó, en vez de callarlo: quien sube el archivo tiene
    # que poder comprobar que el general quedó fuera a propósito y no por un descuido.
    tenia_general = HOJA_GENERAL in wb.sheetnames
    if not pestañas:
        wb.close()
        raise ValueError(
            "El archivo no trae ninguna pestaña de bodega («INV_<área>»). El inventario "
            "inicial se lee de ahí: una pestaña por bodega, con su «Stock Actual».")

    bodegas, rechazos, sin_valores, todas = [], [], [], []

    def rechazar(hoja, fila, motivo, texto=""):
        rechazos.append({"hoja": hoja, "fila": fila, "motivo": motivo,
                         "texto": pv.normalizar_texto(texto)[:70]})

    for hoja in pestañas:
        filas = list(wb[hoja].iter_rows(values_only=True))
        # El encabezado es la primera fila de las ocho de arriba que nombre alguna de las
        # columnas que importan. No se da por hecho que sea la primera: varias pestañas
        # llevan títulos y una fila de ocupación encima.
        cab_i = next((i for i, f in enumerate(filas[:8])
                      if any(c in str(v or "").upper()
                             for v in f for c in ("STOCK", "NIMO", "XIMO"))), None)
        if cab_i is None:
            rechazar(hoja, 1, "no se encontró el encabezado de la pestaña")
            continue
        cab = [str(v or "").strip().upper() for v in filas[cab_i]]
        col = {}
        for campo, nombres in _COLUMNAS_DE_BODEGA:
            col[campo] = next((i for i, t in enumerate(cab)
                               if any(n in t for n in nombres)), None)
        if col["stock"] is None:
            rechazar(hoja, cab_i + 1, "no tiene columna de «Stock Actual»")
            continue

        de_la_hoja = _bodega_del_nombre(hoja)
        lineas, con_numero = [], 0
        for n, f in enumerate(filas[cab_i + 1:], start=cab_i + 2):
            codigo = pv.normalizar_codigo(_col(f, 0))
            if not codigo:
                continue
            stock = _numero(_col(f, col["stock"]))
            if stock is not None:
                con_numero += 1
            bodega = (pv.normalizar_texto(_col(f, col["departamento"])).upper()
                      or de_la_hoja) if col["departamento"] is not None else de_la_hoja
            if not bodega:
                rechazar(hoja, n, "no se sabe de qué bodega es", codigo)
                continue
            lineas.append({
                "bodega": bodega, "codigo": codigo, "stock": stock,
                "minimo": _numero(_col(f, col["minimo"])),
                "maximo": _numero(_col(f, col["maximo"])),
                "descripcion": pv.normalizar_texto(_col(f, col["descripcion"])),
                "unidad": pv.normalizar_texto(_col(f, col["unidad"])).upper(),
            })

        # UNA PESTAÑA ENTERA SIN UN SOLO NÚMERO NO SE CARGA COMO CEROS. «Stock Actual» es
        # una fórmula, y un archivo guardado por algo que no es Excel no trae el valor
        # calculado: openpyxl devuelve vacío en TODAS las filas. Cargarlo tal cual
        # pondría esa bodega entera en cero —y el estante lleno—, y la forma de enterarse
        # sería ir a buscar algo y encontrarlo «sin existencias».
        if lineas and not con_numero:
            sin_valores.append({"hoja": hoja, "bodega": de_la_hoja, "filas": len(lineas)})
            continue
        for l in lineas:
            todas.append((hoja, l))

    # SE AGRUPA POR LA BODEGA DE LA FILA, NO POR LA PESTAÑA. «INV_RESTAURANTE» dice en su
    # columna de departamento que es «F&B», y es ese nombre el que usa el resto del
    # sistema: agrupando por el de la pestaña, el inventario entraría en una bodega
    # llamada «RESTAURANTE» que no existe en ningún otro sitio, y el restaurante seguiría
    # viéndose vacío. El nombre de la pestaña solo se usa cuando la columna no está.
    por_bodega = {}
    for hoja, l in todas:
        g = por_bodega.setdefault(l["bodega"], {"bodega": l["bodega"], "hojas": [],
                                                "lineas": []})
        if hoja not in g["hojas"]:
            g["hojas"].append(hoja)
        g["lineas"].append(l)
    for g in por_bodega.values():
        lineas = g["lineas"]
        bodegas.append({
            "bodega": g["bodega"], "hoja": " + ".join(g["hojas"]), "lineas": lineas,
            "productos": len(lineas),
            "con_stock": sum(1 for l in lineas if (l["stock"] or 0) > 0),
            "unidades": round(sum(l["stock"] or 0 for l in lineas), 3),
            "niveles": sum(1 for l in lineas
                           if l["minimo"] is not None or l["maximo"] is not None),
        })
    bodegas.sort(key=lambda b: b["bodega"])

    wb.close()
    return {"bodegas": bodegas, "rechazos": rechazos, "sin_valores": sin_valores,
            "general_ignorado": tenia_general}


# ---------------------------------------------------------------------------
# El conteo físico: subir lo que se contó en bodega para poner el inventario al día
# ---------------------------------------------------------------------------
# NO ES LA MISMA IMPORTACIÓN QUE LA HOJA. Aquella reemplaza el catálogo y el historial;
# ésta no toca ni una ficha: entra como un AJUSTE INVENTARIO más, con su documento, su
# fecha y su diferencia por línea. O sea que se puede ver después quién puso el inventario
# en ese número y contra qué, igual que si se hubiera contado a mano en la pantalla.
#
# SE LEE EL ARCHIVO COMO VENGA. Un conteo se hace en papel y se pasa a Excel a las once de
# la noche: pedirle a quien lo hizo que además acomode las columnas en un orden exacto es
# conseguir que el archivo no se suba. Se buscan los encabezados por lo que dicen, y la
# bodega se saca del nombre de la pestaña cuando no hay una columna que la diga.

# Lo que puede decir cada encabezado. En minúsculas y sin acentos, y basta con que lo
# CONTENGA: la hoja de un conteo dice «CODIGO», «Código del producto» o «cod.».
# Las pestañas de datos de la hoja de proveeduría NO son conteos, aunque dos de ellas lo
# parezcan: tienen columna de código y columna de cantidad. Se nombran aquí para saltarlas
# cuando vengan sueltas dentro de otro archivo.
_NO_SON_CONTEO = {HOJA_PRODUCTOS, HOJA_PROVEEDORES, HOJA_CUENTAS, HOJA_HISTORIAL,
                  "Orden de compra"}

_ENCABEZADOS = {
    "codigo": ("codigo", "cod.", "cod ", "sku"),
    "cantidad": ("contado", "conteo", "cantidad", "fisico", "físico", "existencia",
                 "stock", "hay", "total"),
    "bodega": ("bodega", "departamento", "depto", "almacen", "almacén"),
    # LAS TRES DE ABAJO SON OPCIONALES y ponen la ficha al día — lo pidió el lodge: «que
    # se actualice según la info subida». Si la columna no viene, la ficha no se toca:
    # un conteo que solo trae cantidades no tiene por qué borrar el precio de nadie.
    "descripcion": ("descripcion", "descripción", "producto", "articulo", "artículo",
                    "detalle", "nombre"),
    "unidad": ("unidad", "medida", "u.m"),
    "precio": ("precio", "valor", "costo"),
}


def _sin_acentos(texto):
    pares = (("á", "a"), ("é", "e"), ("í", "i"), ("ó", "o"), ("ú", "u"), ("ñ", "n"))
    t = str(texto or "").strip().lower()
    for de, a in pares:
        t = t.replace(de, a)
    return t


def _buscar_encabezados(fila, sin_codigo=False):
    """{campo: índice} de la fila que parece el encabezado, o {} si no lo parece.

    Con `sin_codigo` se acepta la fila a la que le falta el título de la columna de
    código, siempre que se reconozcan la cantidad y dos columnas más: eso ya no es una
    fila cualquiera, es un encabezado al que le falta un título. Quien llama pone
    entonces el código en la primera columna, igual que hace `leer` con los niveles.
    """
    hallado = {}
    for i, celda in enumerate(fila):
        texto = _sin_acentos(celda)
        if not texto:
            continue
        for campo, señales in _ENCABEZADOS.items():
            if campo in hallado:
                continue
            if any(_sin_acentos(s) in texto for s in señales):
                hallado[campo] = i
                break
    if sin_codigo:
        return hallado if "cantidad" in hallado and len(hallado) >= 3 else {}
    # Sin código y cantidad no es un encabezado de conteo, es una fila cualquiera.
    return hallado if "codigo" in hallado and "cantidad" in hallado else {}


def leer_conteo(ruta):
    """Lee un Excel de conteo físico. Devuelve {'lineas', 'rechazos', 'hojas'}.

    Acepta las dos formas en que se escribe un conteo, porque las dos existen: una
    pestaña por bodega —y entonces la bodega es el nombre de la pestaña— o una sola hoja
    con una columna que la diga. Si están las dos, manda la columna: es más específica.

    NO SE INVENTA NADA Y NO SE PIERDE NADA, igual que la otra importación: la fila que no
    se entiende vuelve en `rechazos` con su motivo, en vez de desaparecer.
    """
    from openpyxl import load_workbook
    wb = load_workbook(ruta, data_only=True, read_only=True)

    # EL ARCHIVO EQUIVOCADO SE DICE ENSEGUIDA Y NO SE LEE. Los dos botones están uno al
    # lado del otro, los dos piden un .xlsx, y subir aquí la hoja de proveeduría entera es
    # la equivocación fácil. Leída como conteo no da error: «HISTORIAL GENERAL» tiene una
    # columna «Código» y otra «Cantidad», así que encaja — y son 11.506 filas de
    # movimientos que entrarían como existencias contadas. Aplicar eso deja todas las
    # bodegas del lodge en cualquier cosa, y la forma de enterarse sería ir a buscar un
    # producto y no encontrarlo.
    if {HOJA_PRODUCTOS, HOJA_HISTORIAL} <= set(wb.sheetnames):
        wb.close()
        raise ValueError(
            "Esto es la hoja de proveeduría completa, no un conteo físico. Para cargarla "
            "usá el botón «Importar la hoja»; aquí va solo el archivo con lo que se "
            "contó en bodega.")

    lineas, rechazos, hojas = [], [], []
    try:
        for ws in wb.worksheets:
            if ws.title in _NO_SON_CONTEO:
                hojas.append({"hoja": ws.title, "lineas": 0, "columnas": {},
                              "motivo": "es una pestaña de la hoja de proveeduría, no un "
                                        "conteo: no se leyó"})
                continue
            cols, encabezado_en, sin_titulo = {}, None, False
            filas = list(_celdas(ws))
            for n, fila in filas[:15]:          # el encabezado no está más abajo
                cols = _buscar_encabezados(fila)
                if cols:
                    encabezado_en = n
                    break
            # EL ENCABEZADO AL QUE LE FALTA EL TÍTULO DEL CÓDIGO. En la hoja del lodge,
            # encima de los códigos de INV_STAFF_COMEDOR dice «f», y en INV_BAR «50000 -
            # Cost of Sale - F&B». El archivo de conteo que alguien saca de ahí hereda el
            # título roto, y la pestaña entera se perdía: 0 líneas leídas, sin una palabra
            # de por qué, y la pantalla lo contaba como que todo coincidía.
            if not cols:
                for n, fila in filas[:15]:
                    otras = _buscar_encabezados(fila, sin_codigo=True)
                    if otras:
                        cols = dict(otras, codigo=0)
                        encabezado_en, sin_titulo = n, True
                        break
            if not cols:
                hojas.append({"hoja": ws.title, "lineas": 0, "columnas": {},
                              "motivo": "no se encontró una columna de código y otra de "
                                        "cantidad contada"})
                continue

            # CON QUÉ COLUMNAS SE LEYÓ, para que se pueda mirar antes de aplicar. Es lo
            # único que distingue un conteo bien leído de uno que agarró la columna de al
            # lado, y las dos cosas se ven igual en la lista de diferencias.
            fila_enc = next(f for n, f in filas if n == encabezado_en)
            columnas = {campo: (str(_col(fila_enc, i) or "").strip() or f"columna {i + 1}")
                        for campo, i in cols.items()}
            if sin_titulo:
                columnas["codigo"] = "primera columna (no tenía título)"
            # LA BODEGA DEL NOMBRE DE LA PESTAÑA: «INV_BAR» y «Bar» son la misma bodega,
            # así que se le quita el prefijo y se compara en mayúsculas.
            de_la_hoja = pv.normalizar_texto(ws.title).upper()
            for prefijo in ("INV_", "INV ", "CONTEO_", "CONTEO "):
                if de_la_hoja.startswith(prefijo):
                    de_la_hoja = de_la_hoja[len(prefijo):]
            de_la_hoja = de_la_hoja.replace("_", " ").strip()

            cuantas = 0
            for n, fila in filas:
                if n <= encabezado_en:
                    continue
                codigo = pv.normalizar_codigo(_col(fila, cols["codigo"]))
                bruto = _col(fila, cols["cantidad"])
                bodega = pv.normalizar_texto(
                    _col(fila, cols.get("bodega"))).upper() or de_la_hoja
                if not codigo:
                    continue                  # fila de total o separador
                if bruto is None or str(bruto).strip() == "":
                    rechazos.append({"hoja": ws.title, "fila": n, "codigo": codigo,
                                     "motivo": "sin cantidad contada"})
                    continue
                try:
                    contado = float(str(bruto).replace(",", ".").strip())
                except (TypeError, ValueError):
                    rechazos.append({"hoja": ws.title, "fila": n, "codigo": codigo,
                                     "motivo": f"«{bruto}» no es un número"})
                    continue
                if contado < 0:
                    rechazos.append({"hoja": ws.title, "fila": n, "codigo": codigo,
                                     "motivo": "no se puede contar menos que cero"})
                    continue
                if not bodega:
                    rechazos.append({"hoja": ws.title, "fila": n, "codigo": codigo,
                                     "motivo": "no se sabe de qué bodega es"})
                    continue
                fila_leida = {"bodega": bodega, "codigo": codigo, "contado": contado}
                # Lo opcional solo viaja cuando viene escrito: una celda vacía NO quiere
                # decir «borrale la descripción», quiere decir que esa columna no se
                # llenó en esa fila.
                for campo in ("descripcion", "unidad", "precio"):
                    if campo not in cols:
                        continue
                    valor = _col(fila, cols[campo])
                    if valor is None or str(valor).strip() == "":
                        continue
                    fila_leida[campo] = str(valor).strip()
                lineas.append(fila_leida)
                cuantas += 1
            hojas.append({"hoja": ws.title, "lineas": cuantas, "columnas": columnas,
                          "motivo": "" if cuantas else
                                    "se encontraron las columnas pero ninguna fila "
                                    "traía código y cantidad"})
    finally:
        wb.close()
    return {"lineas": lineas, "rechazos": rechazos, "hojas": hojas}


def excel_de_revisiones(revisiones):
    """Lo que hay que revisar, en un .xlsx para trabajarlo.

    POR QUÉ UN ARCHIVO Y NO SOLO LA PANTALLA. Lo que sale aquí no lo arregla el sistema:
    son decisiones de proveeduría —cuál de los dos productos con el mismo código vale,
    si un stock negativo es una compra sin registrar o una salida de más— y eso se
    trabaja en una lista, tachando, al lado de la bodega. Dejarlo solo en pantalla es
    pedirle a alguien que lo copie a mano, y entonces no se hace.

    Una pestaña por problema, porque son tres trabajos distintos y los hace gente
    distinta.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    wb.remove(wb.active)
    negrita = Font(bold=True)

    hojas = [
        ("Stock negativo", ["Código", "Producto", "Bodega", "Stock", "Qué pasó"],
         [(f["codigo"], f["descripcion"], f["departamento"], f["stock"], "")
          for f in revisiones.get("negativos") or []],
         "Salió más de lo que entró. O falta registrar una compra, o la salida está "
         "mal. Se arregla con un ajuste por conteo."),
        ("Sin ficha", ["Código", "Como se escribió", "Movimientos", "Qué producto es"],
         [(f["codigo"], f["descripcion"], f["movimientos"], "")
          for f in revisiones.get("huerfanos") or []],
         "Se movió un código que no está en la pestaña Productos. Hay que darle ficha "
         "o corregir el código del movimiento."),
        ("Sin precio", ["Código", "Producto", "Bodega", "Precio"],
         [(f["codigo"], f["descripcion"], f["departamento"], "")
          for f in revisiones.get("sin_precio") or []],
         "No entran en la inversión ni en el costo del consumo. Sin precio no se "
         "inventa uno: la cifra saldría más baja de lo que es."),
    ]
    for nombre, cabecera, filas, explica in hojas:
        ws = wb.create_sheet(nombre[:31])
        ws.append([explica])
        ws.append([])
        ws.append(cabecera)
        for celda in ws[3]:
            celda.font = negrita
        for f in filas:
            ws.append(list(f))
        # Anchos a ojo pero suficientes: una columna de 8 con un nombre de producto
        # dentro obliga a ensancharla a mano antes de poder leer nada.
        for i, ancho in enumerate((16, 46, 20, 12, 30), start=1):
            if i <= len(cabecera):
                ws.column_dimensions[ws.cell(row=3, column=i).column_letter].width = ancho

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def cargar(conn, datos, usuario=None):
    """Mete en la base lo que devolvió `leer`. Devuelve el recuento de cada cosa.

    SE REEMPLAZA LO DE LA HOJA, no se va sumando. La hoja es la fuente de lo suyo
    mientras dure la convivencia, así que importarla dos veces tiene que dar el mismo
    inventario y no el doble — y eso es justo lo que pasaría acumulando: nadie lo
    notaría hasta que alguien mirara una existencia y le pareciera alta.

    Y SOLO LO DE LA HOJA. Lo que alguien registró desde la aplicación —una salida del
    restaurante, un ajuste de bodega— se queda. Sin esa distinción, trabajar en la
    aplicación sería una trampa: se registra todo el día, alguien vuelve a importar «para
    actualizar» y el trabajo desaparece sin que nada lo diga. Ver `origen` en schema.sql.
    """
    cur = conn.cursor()

    # LO QUE SE RECIBIÓ DESDE LA APLICACIÓN SOBRE ÓRDENES DE LA HOJA, antes de borrar
    # nada. La hoja no sabe de esos recibos —se marcaron aquí después de la última
    # exportación— así que al recargarla esas líneas volverían a estar «en camino»: la
    # mercadería que está en la bodega desaparecería del inventario y nadie lo vería
    # hasta mirar una existencia y encontrarla baja. Es la misma trampa que ya tenían los
    # movimientos y los niveles, y se tapa igual.
    #
    # Se guarda CUÁNTAS líneas de cada (orden, código, bodega) se recibieron y no solo
    # que se recibió alguna: en la hoja del lodge hay 20 órdenes que repiten el mismo
    # producto en dos renglones, y marcar los dos porque uno llegó sería inventar
    # mercadería.
    recibos = {}
    for r in cur.execute(
            """SELECT d.numero, d.tipo, m.codigo, IFNULL(m.departamento, '') AS dep,
                      m.recibido_en, m.recibido_por
                 FROM pv_movimiento m JOIN pv_documento d ON d.id = m.documento_id
                WHERE d.origen = ? AND m.recibido_en IS NOT NULL""",
            (pv.ORIGEN_HOJA,)).fetchall():
        recibos.setdefault((r["tipo"], r["numero"], r["codigo"], r["dep"]), []).append(
            (r["recibido_en"], r["recibido_por"]))

    cur.execute("DELETE FROM pv_movimiento WHERE documento_id IN "
                "(SELECT id FROM pv_documento WHERE origen = ?)", (pv.ORIGEN_HOJA,))
    cur.execute("DELETE FROM pv_documento WHERE origen = ?", (pv.ORIGEN_HOJA,))
    # SOLO LO DE LA HOJA, TAMBIÉN EN EL CATÁLOGO. Hasta que se pudieron crear productos y
    # proveedores desde la pantalla, estas dos tablas se borraban enteras — y era
    # correcto, porque la hoja era lo único que las escribía. Ahora no: borrarlas enteras
    # se llevaría por delante el producto que alguien dio de alta, dejando sus movimientos
    # colgados de un código sin ficha.
    cur.execute("DELETE FROM pv_producto WHERE origen = ?", (pv.ORIGEN_HOJA,))

    # Y TAMPOCO SE BORRA LO QUE ALGO DE LA APLICACIÓN ESTÉ USANDO, aunque sea de la hoja.
    # Las claves foráneas están encendidas (PRAGMA foreign_keys = ON), así que borrar una
    # cuenta a la que apunta una línea, o un proveedor del que cuelga una orden hecha
    # aquí, no deja una fila huérfana: tumba la importación entera con «FOREIGN KEY
    # constraint failed».
    #
    # PASÓ EN PRODUCCIÓN Y DE LA PEOR MANERA. El error se escapaba del endpoint, el
    # servidor contestaba «Internal Server Error» en texto plano —que no es JSON—, y la
    # pantalla se quedaba sin ningún motivo que enseñar: salía «No se pudo importar» a
    # secas. Empezó el día que se hizo la primera orden de compra desde la aplicación con
    # una cuenta contable puesta, y hasta entonces no había manera de que apareciera.
    cur.execute("DELETE FROM pv_cuenta WHERE id NOT IN "
                "(SELECT cuenta_id FROM pv_movimiento WHERE cuenta_id IS NOT NULL)")
    cur.execute(
        """DELETE FROM pv_proveedor
            WHERE origen = ?
              AND id NOT IN (SELECT proveedor_id FROM pv_producto
                              WHERE proveedor_id IS NOT NULL)
              AND id NOT IN (SELECT proveedor_id FROM pv_documento
                              WHERE proveedor_id IS NOT NULL)""",
        (pv.ORIGEN_HOJA,))

    # LO QUE SE QUEDÓ, para poder decirlo al final. Una fila de la hoja que no entra
    # porque aquí ya hay una editada a mano no es un error, pero callarlo sería dejar a
    # alguien creyendo que importó un precio que no importó.
    fichas_conservadas = {"proveedores": 0, "productos": 0}

    ids_prov = {}
    for p in datos["proveedores"]:
        # OR IGNORE: si ese nombre ya existe es porque alguien lo creó o lo corrigió desde
        # la pantalla. MANDA LO QUE PUSO LA PERSONA — la hoja no sabe de ese cambio y lo
        # pisaría en cada importación. Es la misma regla que ya tienen los niveles.
        cur.execute(
            """INSERT OR IGNORE INTO pv_proveedor (nombre, tipo_compra, contacto, correo,
                   nombre_contacto, condicion, dias_credito, dias_pedido, dias_entrega,
                   origen)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (p["nombre"], p["tipo_compra"], p["contacto"], p["correo"],
             p["nombre_contacto"], p["condicion"], p["dias_credito"],
             p["dias_pedido"], p["dias_entrega"], pv.ORIGEN_HOJA))
        if not cur.rowcount:
            # SALVO EL QUE SÍ ERA DE LA HOJA y no se pudo borrar arriba porque una orden
            # hecha aquí cuelga de él. Ese no es la corrección de nadie: es el de la hoja
            # de la importación anterior, y la hoja manda sobre lo suyo. Sin esto se
            # quedaría congelado en los datos viejos y además se contaría como «ficha de
            # la aplicación», que es decirle a quien importa que respetó una corrección
            # que nunca existió.
            cur.execute(
                """UPDATE pv_proveedor SET tipo_compra = ?, contacto = ?, correo = ?,
                       nombre_contacto = ?, condicion = ?, dias_credito = ?,
                       dias_pedido = ?, dias_entrega = ?
                    WHERE nombre = ? AND origen = ?""",
                (p["tipo_compra"], p["contacto"], p["correo"], p["nombre_contacto"],
                 p["condicion"], p["dias_credito"], p["dias_pedido"], p["dias_entrega"],
                 p["nombre"], pv.ORIGEN_HOJA))
            if not cur.rowcount:
                fichas_conservadas["proveedores"] += 1
        fila = cur.execute("SELECT id FROM pv_proveedor WHERE nombre = ?",
                           (p["nombre"],)).fetchone()
        if fila:
            ids_prov[p["nombre"].upper()] = fila[0]

    for p in datos["productos"]:
        cur.execute(
            """INSERT OR IGNORE INTO pv_producto (codigo, descripcion, unidad,
                   departamento, area, valor_unitario, proveedor_id, origen)
               VALUES (?,?,?,?,?,?,?,?)""",
            (p["codigo"], p["descripcion"], p["unidad"], p["departamento"], p["area"],
             p["valor_unitario"], ids_prov.get(p["proveedor"].upper()), pv.ORIGEN_HOJA))
        if not cur.rowcount:
            fichas_conservadas["productos"] += 1

    # Los niveles se reemplazan enteros, como el resto de lo que manda la hoja. Se usa
    # OR REPLACE porque la misma (codigo, bodega) puede venir en dos pestañas si alguien
    # la copió: la última gana, en vez de reventar la importación entera por una fila.
    # SOLO LOS DE LA HOJA. Lo que alguien puso desde la pantalla se queda: seis de las
    # bodegas del lodge no tienen ningún nivel en la hoja, así que son justo las que se
    # ponen a mano aquí — y las que lo perderían al reimportar.
    cur.execute("DELETE FROM pv_nivel WHERE origen = ?", (pv.ORIGEN_HOJA,))
    for n in datos.get("niveles") or []:
        # INSERT OR IGNORE y no REPLACE: si alguien ya lo puso a mano en la pantalla,
        # manda lo que puso. La hoja no sabe de ese cambio y lo pisaría cada vez.
        cur.execute(
            "INSERT OR IGNORE INTO pv_nivel "
            "(codigo, departamento, minimo, maximo, origen) VALUES (?,?,?,?,?)",
            (n["codigo"], n["departamento"], n["minimo"], n["maximo"], pv.ORIGEN_HOJA))
    # CUÁNTOS QUEDARON, no cuántos se leyeron. La misma (código, bodega) aparece repetida
    # entre pestañas —medido en la hoja del lodge: 1.046 filas leídas, 971 niveles
    # distintos— y decir «1.046» sería contar 75 veces lo mismo.
    niveles_guardados = cur.execute("SELECT COUNT(*) FROM pv_nivel").fetchone()[0]

    for c in datos["cuentas"]:
        # UPSERT Y NO «OR IGNORE»: la cuenta que no se pudo borrar arriba —porque una
        # línea la está usando— tiene que quedar con lo que dice la hoja AHORA. Con OR
        # IGNORE se quedaría con el nombre y el grupo de la importación anterior, y una
        # cuenta contable con el nombre viejo es un asiento mal clasificado.
        cur.execute(
            """INSERT INTO pv_cuenta (codigo, grupo, nombre, detalle) VALUES (?,?,?,?)
               ON CONFLICT(codigo) DO UPDATE SET grupo = excluded.grupo,
                   nombre = excluded.nombre, detalle = excluded.detalle""",
            (c["codigo"], c["grupo"], c["nombre"], c["detalle"]))

    # Las líneas se agrupan por su documento: en la hoja el número de orden se repite en
    # cada línea con su proveedor y su fecha copiados, y aquí va una sola vez.
    ids_doc = {}
    for m in datos["movimientos"]:
        clave = (m["tipo"], m["numero"])
        doc = ids_doc.get(clave)
        if doc is None:
            cur.execute(
                """INSERT INTO pv_documento (numero, tipo, fecha, proveedor_id,
                       departamento, origen, creado_por)
                   VALUES (?,?,?,?,?,?,?)""",
                (m["numero"], m["tipo"], m["fecha"],
                 ids_prov.get(m["proveedor"].upper()), m["departamento"],
                 pv.ORIGEN_HOJA, usuario))
            doc = ids_doc[clave] = cur.lastrowid
        # EL ESTADO VA EN LA LINEA. Una orden llega a medias: medido en la hoja del
        # lodge, 25 órdenes traen líneas en dos estados y tocan 218 productos. Puesto en
        # la cabecera daba 61 productos con el stock equivocado contra la propia hoja.
        cur.execute(
            """INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad,
                   signo, estado, departamento)
               VALUES (?,?,?,?,?,?,?)""",
            (doc, m["codigo"], m["descripcion"], m["cantidad"], m["signo"],
             m["estado"], m["departamento"]))

    # Y SE VUELVEN A PONER LOS RECIBOS. La hoja manda en lo suyo, pero no puede mandar
    # sobre algo que no sabe: lo que entró a la bodega después de exportarla, entró.
    conservados = 0
    for (tipo, numero, codigo, dep), marcas in recibos.items():
        lineas = cur.execute(
            """SELECT m.id, m.estado
                 FROM pv_movimiento m JOIN pv_documento d ON d.id = m.documento_id
                WHERE d.origen = ? AND d.tipo = ? AND d.numero = ? AND m.codigo = ?
                  AND IFNULL(m.departamento, '') = ?
                ORDER BY m.id""",
            (pv.ORIGEN_HOJA, tipo, numero, codigo, dep)).fetchall()
        # SE MARCAN LAS QUE LA HOJA TRAE SIN RECIBIR, y no las primeras. Cuando el mismo
        # producto va en dos renglones de la misma orden —20 órdenes así en la hoja del
        # lodge— coger la primera marcaría la que la hoja ya daba por recibida y dejaría
        # la otra en camino: la mercadería entró y el inventario seguiría sin verla.
        esperando = [l for l in lineas if l["estado"] != pv.ESTADO_EN_BODEGA]
        for fila, (cuando, quien) in zip(esperando, marcas):
            cur.execute(
                """UPDATE pv_movimiento SET estado = ?, recibido_en = ?, recibido_por = ?
                    WHERE id = ?""",
                (pv.ESTADO_EN_BODEGA, cuando, quien, fila["id"]))
        # Cuenta como conservado también lo que la hoja ya trae recibido: el recibo se
        # respetó igual, y avisar de una pérdida que no hubo enseña a ignorar el aviso.
        recibidas_ahora = (len(lineas) - len(esperando)) + min(len(esperando), len(marcas))
        conservados += min(len(marcas), recibidas_ahora)

    conn.commit()
    return {"proveedores": len(datos["proveedores"]),
            # Cuántos recibos hechos aquí sobrevivieron a la recarga. Se dice en la
            # pantalla: si alguna vez sale menos de lo que se recibió —porque la hoja ya
            # no trae esa orden—, quien importa tiene que enterarse en el momento.
            "recibos_conservados": conservados,
            "recibos_previos": sum(len(v) for v in recibos.values()),
            "productos": len(datos["productos"]),
            # LAS FICHAS QUE LA HOJA NO PISÓ porque aquí ya había una creada o corregida
            # desde la pantalla. No es un error, pero callarlo dejaría a alguien creyendo
            # que importó un precio que no importó.
            "fichas_de_la_app": fichas_conservadas["productos"],
            "proveedores_de_la_app": fichas_conservadas["proveedores"],
            "niveles": niveles_guardados,
            "niveles_repetidos": len(datos.get("niveles") or []) - niveles_guardados,
            "cuentas": len(datos["cuentas"]),
            "documentos": len(ids_doc),
            "movimientos": len(datos["movimientos"]),
            "rechazos": len(datos["rechazos"])}
