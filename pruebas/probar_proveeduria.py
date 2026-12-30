"""Proveeduria: el inventario que reemplaza la hoja de calculo del lodge.

POR QUE ESTA SUITE. Lo que se esta sustituyendo es una hoja de 19 pestañas donde el stock
sale de SUMIFS sobre un historial de 11.506 movimientos. Casi todo lo que puede salir mal
aqui falla EN SILENCIO: el inventario no da error, simplemente dice otro numero. Y un
numero de bodega equivocado se descubre el dia que falta el producto.

Lo que hay que fijar, y por que cada cosa es cara si se rompe:

  · EL STOCK ES UNA RESTA, NO UN DATO. Guardado en una columna, el dia que alguien
    corrija un movimiento viejo la columna y el libro dirian cosas distintas.
  · UNA ORDEN PEDIDA NO ES MERCADERIA. Contar los ingresos no recibidos hincha el
    inventario y hace que no se pida lo que si hace falta.
  · CADA DEPARTAMENTO LLEVA SU BODEGA, y el general NO es la lista de todas pegada: es
    una fila por producto. Repitiendo el producto por bodega, el general enseñaria el
    mismo aceite cuatro veces.
  · «INGRESO» y «Ingreso» son lo mismo. A Excel le da igual; a SQL no, y son 381 filas
    de la hoja real que desaparecerian del stock sin dar ningun error.
  · LO QUE LA HOJA TRAE MAL SE ENSEÑA. 94 codigos repetidos, 68 movimientos sin ficha y
    17 stocks negativos. Arreglarlos solo seria inventar datos de bodega; esconderlos
    seria estrenar una pantalla que da cifras con toda seguridad y estan mal.
"""
import datetime
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USUARIO = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
           "permisos_json": None}


# ---------------------------------------------------------------------------
# Una miniatura de la hoja de verdad, con TODAS sus trampas
# ---------------------------------------------------------------------------

PRODUCTOS = [
    # area, codigo, articulo, unidad, valor, proveedor, (vacio), departamento
    ["COCINA", 108194, "Aceite Canola Aerosol", "UNIDAD", 5279, "BELCA", "", "F&B"],
    ["COCINA", "ARSU", "Arroz Sushi", "KG", 3200, "BELCA", "", "F&B"],
    ["BAR", 111180, "Chile En Polvo Tajin", "UNIDAD", 2435, "BELCA", "", "BAR EL BOSQUE"],
    # SIN PRECIO: 395 de los 1.464 de la hoja real estan asi.
    ["COCINA", "SINPRE", "Producto sin precio", "UNIDAD", None, "BELCA", "", "F&B"],
    # CODIGO REPETIDO: 94 en la hoja real. No se funde con el de arriba.
    ["COCINA", 108194, "Aceite Canola DUPLICADO", "UNIDAD", 9999, "BELCA", "", "F&B"],
    # Sin codigo: tambien se rechaza, y se dice.
    ["COCINA", None, "Fila sin codigo", "UNIDAD", 100, "BELCA", "", "F&B"],
    # CODIGO CON ESPACIO AL FINAL. Pasa en la hoja real con «KALE »: el catalogo lo
    # escribe con espacio y el historial sin el, asi que Excel no los cruza y da 0.
    ["COCINA", "KALE ", "Kale Rizado", "UNIDAD", 1500, "BELCA", "", "F&B"],
    # Para la orden que llega a medias.
    ["COCINA", "MIXTO", "Producto de orden partida", "UNIDAD", 1000, "BELCA", "", "F&B"],
]

PROVEEDORES = [
    ["BELCA", "Abarrotes", "64845720", "", "Priscila", "Credito", 30,
     "Martes y viernes", "Miercoles"],
]

CUENTAS = [
    ["50000 - Cost of Sale - F&B", "F&B", "50000", "Costo de ventas", "Detalle"],
]

HOY = datetime.date.today()


def _mov(orden, tipo_mov, tipo, codigo, cantidad, depto, estado="Recibido",
         descripcion=""):
    """Una fila del HISTORIAL GENERAL, en el orden de columnas de la hoja."""
    return [orden, HOY, "BELCA", tipo, codigo, descripcion or str(codigo),
            cantidad, depto, tipo_mov, estado]


MOVIMIENTOS = [
    # El aceite: entran 10 a F&B, salen 3. Stock F&B = 7.
    _mov(1, "ORDEN DE COMPRA", "INGRESO", 108194, 10, "F&B"),
    _mov(2, "ORDEN INTERNA", "SALIDA", 108194, 3, "F&B"),
    # El MISMO aceite tambien vive en BAR EL BOSQUE: entran 4, no sale nada.
    # Stock BAR = 4, y el general del aceite tiene que ser 11 en UNA fila.
    _mov(3, "ORDEN DE COMPRA", "INGRESO", 108194, 4, "BAR EL BOSQUE"),
    # MAYUSCULAS MEZCLADAS, como en la hoja: 'Ingreso' y 'Salida'.
    _mov(4, "ORDEN DE COMPRA", "Ingreso", "ARSU", 20, "F&B"),
    _mov(5, "ORDEN INTERNA", "Salida", "ARSU", 5, "F&B"),
    # PEDIDO Y NO LLEGADO: no es mercaderia en bodega.
    _mov(6, "ORDEN DE COMPRA", "INGRESO", "ARSU", 50, "F&B",
         estado="Pendiente de Ingreso"),
    # STOCK NEGATIVO: sale sin haber entrado. 17 asi en la hoja real.
    _mov(7, "ORDEN INTERNA", "SALIDA", 111180, 2, "BAR EL BOSQUE"),
    # MOVIMIENTO HUERFANO: el codigo no esta en Productos. 68 en la hoja real.
    _mov(8, "ORDEN DE COMPRA", "INGRESO", "FANTASMA", 6, "F&B",
         descripcion="Algo que no tiene ficha"),
    # Sin cantidad legible: se rechaza y se dice.
    _mov(9, "ORDEN DE COMPRA", "INGRESO", "ARSU", "muchas", "F&B"),
    # El codigo que Excel devuelve como numero con coma: '108194.0' es el mismo aceite.
    _mov(10, "ORDEN DE COMPRA", "INGRESO", 108194.0, 1, "F&B"),
    # EL CODIGO CON ESPACIO: el movimiento dice «KALE» y el catalogo «KALE ».
    _mov(11, "ORDEN DE COMPRA", "INGRESO", "KALE", 9, "F&B"),
    # UNA ORDEN QUE LLEGA A MEDIAS: la misma orden, dos lineas, dos estados. 25 asi en
    # la hoja real, tocando 218 productos.
    _mov(12, "ORDEN DE COMPRA", "INGRESO", "MIXTO", 5, "F&B"),
    _mov(12, "ORDEN DE COMPRA", "INGRESO", "MIXTO", 7, "F&B",
         estado="Pendiente de Ingreso"),
]


def _hoja(ruta):
    """Escribe el .xlsx de prueba con las cuatro pestañas que la importacion lee."""
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Productos"
    ws.append(["0", "Codigo producto", "Articulos", "Und.medida", "Valor unitario",
               "S.A (BELCA)", "", "Lista Departamentos"])
    for f in PRODUCTOS:
        ws.append(f)

    ws = wb.create_sheet("Provedores")
    ws.append(["PROVEEDOR", "Tipo de compra", "CONTACTO", "CORREO",
               "NOMBRE DEL CONTACTO", "CONDICION", "DIAS DE CREDITO",
               "DIAS DE PEDIDO", "DIAS DE ENTREGA"])
    for f in PROVEEDORES:
        ws.append(f)

    ws = wb.create_sheet("Detalle de cuentas")
    for _ in range(5):
        ws.append([])
    for f in CUENTAS:
        ws.append(f)

    ws = wb.create_sheet("HISTORIAL GENERAL")
    ws.append(["Orden", "Fecha", "Proveedor", "Tipo", "Código", "Descripción",
               "Cantidad", "Departamento", "Tipo de Movimiento", "Estado"])
    for f in MOVIMIENTOS:
        ws.append(f)

    # LAS PESTAÑAS POR BODEGA. Todo en ellas es formula menos el minimo y el maximo,
    # que estan escritos a mano: son lo unico que se importa de aqui.
    #
    # La segunda lleva el encabezado de la primera columna MAL, como la hoja de verdad:
    # en INV_BAR dice «50000 - Cost of Sale» y en INV_STAFF_COMEDOR dice «f». Buscando
    # las columnas por posicion, esas dos pestañas se perdian enteras.
    # La cuarta posicion de cada fila es el STOCK ACTUAL contado. En la hoja real es una
    # formula; aqui va escrito, que es lo que openpyxl ve con data_only cuando Excel ya
    # calculo el archivo. Lo usa el inventario inicial, que es lo unico que le cree.
    def pestaña_de_bodega(nombre, titulo_primera, depto, filas):
        ws = wb.create_sheet(nombre)
        ws.append([titulo_primera, "Departamento", "Descripción", "Unidad",
                   "Valor Unitario", "Ingresos", "Salidas", "Stock Actual",
                   "Inversión", "Mínimo Base (0%)", "Máximo Base (100%)",
                   "Pedido Sugerido"])
        for fila in filas:
            codigo, mn, mx = fila[0], fila[1], fila[2]
            stock = fila[3] if len(fila) > 3 else 0
            ws.append([codigo, depto, "", "UNIDAD", 0, 0, 0, stock, 0, mn, mx, 0])

    pestaña_de_bodega("INV_RESTAURANTE", "Código", "F&B",
                      [(108194, 4, 12, 40), ("ARSU", 10, 50, 25),
                       ("SINNIVEL", None, None, 3)])
    pestaña_de_bodega("INV_BAR", "50000 - Cost of Sale - F&B", "BAR EL BOSQUE",
                      [(108194, 20, 60, 11), (111180, 2, 6, 6)])

    # Una pestaña de las CALCULADAS, para comprobar que NO se importa como un segundo
    # inventario: en la hoja real esas cuatro tienen codigos propios que no cruzan.
    ws = wb.create_sheet("ABARROTES")
    ws.append(["", "OCUPACION SEMANAL", 500, "PAX"])
    ws.append([])
    ws.append(["CODIGO", "DESCRIPCIÓN", "UNIDAD DE MEDIDA", "EXISTENCIAS"])
    ws.append(["ACAP", "ACEITE CANOLA AEROSOL", "UNIDAD", 999])

    wb.save(ruta)
    return ruta


def _importar(c=None):
    """Base limpia + la hoja de prueba cargada. Devuelve (conn, recuento, datos)."""
    comun.base_limpia().close()
    import proveeduria_excel as pvx
    carpeta = os.environ.get("HOTEL_DATA_DIR") or "."
    ruta = _hoja(os.path.join(carpeta, "hoja_de_prueba.xlsx"))
    datos = pvx.leer(ruta)
    conn = comun.conexion()
    cuenta = pvx.cargar(conn, datos, usuario="pruebas")
    return conn, cuenta, datos


def _stock(filas):
    return {f["codigo"]: f["stock"] for f in filas}


def _celdas_excel(buf):
    """Todo el texto de un Excel, para buscar dentro sin saber en que fila cayo."""
    from openpyxl import load_workbook
    buf.seek(0)
    wb = load_workbook(buf)
    return [str(c.value) for ws in wb for fila in ws.iter_rows()
            for c in fila if c.value is not None]


def _paginas(buf):
    """El texto de un PDF, para comprobar lo que el proveedor va a LEER y no que la
    funcion devolvio algo."""
    import pdfplumber
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        return len(pdf.pages), "\n".join((p.extract_text() or "") for p in pdf.pages)


# ---------------------------------------------------------------------------

def el_stock_es_una_resta_y_no_una_columna(c):
    """La regla que ordena todo el modulo. En la hoja el stock sale de restar los
    SUMIFS; aqui sale de restar el libro. Si existiera una columna 'stock' ademas del
    libro, el dia que alguien corrigiera un movimiento viejo los dos dirian cosas
    distintas y no habria forma de saber cual creer."""
    conn, _, _ = _importar()
    import proveeduria as pv

    # No hay ninguna columna que guarde el stock.
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(pv_producto)")}
    c.cierto("stock" not in columnas, "el producto NO guarda su stock")
    columnas_mov = {r[1] for r in conn.execute("PRAGMA table_info(pv_movimiento)")}
    c.cierto("stock" not in columnas_mov, "el movimiento tampoco")

    fnb = _stock(pv.existencias(conn, departamento="F&B"))
    c.igual(fnb.get("108194"), 8, "aceite en F&B: entran 10 y 1, sale 3")
    c.igual(fnb.get("ARSU"), 15, "arroz en F&B: entran 20, salen 5")
    conn.close()


def una_orden_pedida_no_es_mercaderia_en_bodega(c):
    """La hoja ya lo hace bien y es la mitad que importa: el SUMIFS de los ingresos pide
    Estado = «Recibido», el de las salidas no. Contar lo pedido hincha el inventario y
    hace que no se pida lo que si hace falta — y nadie lo nota hasta que falta."""
    conn, _, _ = _importar()
    import proveeduria as pv

    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "ARSU"][0]
    c.igual(fila["stock"], 15, "los 50 pedidos y no llegados NO cuentan como stock")
    c.igual(fila["en_camino"], 50, "pero se enseñan aparte: estan pedidos")
    conn.close()


def cada_departamento_lleva_su_bodega_y_el_general_las_suma(c):
    """LO RECORDO EL LODGE: «cada departamento maneja su inventario por aparte, esto
    aparte del general».

    Y el general NO es la lista de las bodegas pegada: es UNA fila por producto. Medido
    en la hoja real: 1.464 filas en INVENTARIO_GENERAL —exactamente el numero de
    productos— contra 532 en RESTAURANTE y 338 en BAR. Repitiendo el producto una vez por
    bodega, el general enseñaria el mismo aceite cuatro veces y la inversion saldria bien
    pero ilegible."""
    conn, _, _ = _importar()
    import proveeduria as pv

    fnb = _stock(pv.existencias(conn, departamento="F&B"))
    bar = _stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))
    c.igual(fnb.get("108194"), 8, "el aceite en F&B")
    c.igual(bar.get("108194"), 4, "y el mismo aceite en BAR, aparte")
    c.cierto("ARSU" not in bar, "lo de F&B no se cuela en la bodega del BAR")

    general = pv.existencias(conn)
    veces = [f for f in general if f["codigo"] == "108194"]
    c.igual(len(veces), 1, "en el general el aceite sale UNA vez")
    c.igual(veces[0]["stock"], 12, "con sus dos bodegas sumadas (8 + 4)")
    c.igual(veces[0]["bodegas"], 2, "y diciendo en cuantas bodegas esta")
    c.igual(veces[0]["departamento"], "F&B",
            "con el departamento del catalogo, que es el unico valor cierto de esa fila")

    # Y el desglose sigue existiendo para quien lo necesite.
    desglosado = pv.existencias(conn, desglosar=True)
    c.igual(sorted(f["departamento"] for f in desglosado if f["codigo"] == "108194"),
            ["BAR EL BOSQUE", "F&B"], "desglosado se ven las dos bodegas")
    conn.close()


def ingreso_y_Ingreso_son_lo_mismo(c):
    """A Excel le da igual porque SUMIFS no distingue mayusculas. A SQL no: en la hoja
    real son 308 filas «Ingreso» y 73 «Salida» que, portadas tal cual, desaparecerian del
    stock sin dar ningun error. Por eso se guarda un SIGNO y no el texto."""
    import proveeduria as pv
    for texto, esperado in (("INGRESO", 1), ("Ingreso", 1), ("ingreso", 1),
                            ("SALIDA", -1), ("Salida", -1), ("salida", -1)):
        c.igual(pv.signo_de(texto), esperado, f"«{texto}» se entiende")
    c.igual(pv.signo_de("cualquier cosa"), None, "lo que no se entiende se dice")
    c.igual(pv.signo_de(None), None, "y el vacio tambien")

    conn, _, _ = _importar()
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(pv_movimiento)")}
    c.cierto("signo" in columnas and "tipo" not in columnas,
             "en la base vive el signo, no el texto")
    # El arroz entro con «Ingreso» y salio con «Salida»: si se hubieran perdido, su
    # stock seria 0 en vez de 15.
    fnb = _stock(pv.existencias(conn, departamento="F&B"))
    c.igual(fnb.get("ARSU"), 15, "las filas en minuscula cuentan igual")
    conn.close()


def el_codigo_que_excel_devuelve_con_coma_es_el_mismo_producto(c):
    """Excel guarda los codigos numericos como numeros, asi que «108194» vuelve como
    «108194.0». Sin normalizarlo, el mismo producto son dos y el stock se parte en dos
    mitades que nadie suma — y las dos se ven perfectamente normales."""
    import proveeduria as pv
    c.igual(pv.normalizar_codigo(108194.0), "108194", "el .0 se quita")
    c.igual(pv.normalizar_codigo("108194.0"), "108194", "tambien escrito como texto")
    c.igual(pv.normalizar_codigo("ARSU"), "ARSU", "y un codigo de letras no se toca")
    c.igual(pv.normalizar_codigo(" arsu "), "ARSU", "sin espacios y en mayuscula")

    conn, _, _ = _importar()
    filas = [f for f in pv.existencias(conn, departamento="F&B")
             if f["codigo"] == "108194"]
    c.igual(len(filas), 1, "el aceite es UN producto, no dos")
    c.igual(filas[0]["stock"], 8, "y el movimiento con coma suma en el mismo")
    conn.close()


def una_orden_puede_llegar_a_medias(c):
    """EL ESTADO ES DE LA LINEA, NO DE LA ORDEN. Medido en la hoja del lodge: 25 ordenes
    de 1.165 traen lineas en dos estados a la vez, y tocan 218 productos. Es lo normal
    cuando el bote trae media orden y el resto queda para el viaje siguiente.

    ESTE FALLO LO TUVE PUESTO. El estado estaba en la cabecera —parecia mas ordenado— y
    daba 61 productos con el stock equivocado contra la propia hoja. Se vio comparando
    producto por producto contra el Excel real; el recuento global lo daba por bueno,
    porque cuadraba el 91%."""
    conn, _, _ = _importar()
    import proveeduria as pv

    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "MIXTO"][0]
    c.igual(fila["stock"], 5, "solo cuenta la mitad que llego")
    c.igual(fila["en_camino"], 7, "y la otra mitad queda como pedida")

    # El estado vive en la linea, no en la cabecera: si volviera a la cabecera, las dos
    # lineas de la orden 12 tendrian el mismo y una de las dos cifras saldria mal.
    columnas_doc = {r[1] for r in conn.execute("PRAGMA table_info(pv_documento)")}
    columnas_mov = {r[1] for r in conn.execute("PRAGMA table_info(pv_movimiento)")}
    c.cierto("estado" in columnas_mov, "el estado esta en la linea")
    c.cierto("estado" not in columnas_doc,
             "y NO en la cabecera, para que no haya dos que puedan discrepar")

    estados = sorted(r[0] for r in conn.execute(
        """SELECT m.estado FROM pv_movimiento m JOIN pv_documento d
                ON d.id = m.documento_id
            WHERE d.numero = '12'"""))
    c.igual(estados, ["Pendiente de Ingreso", "Recibido"],
            "la misma orden guarda sus dos estados")
    conn.close()


def un_espacio_al_final_del_codigo_no_pierde_la_mercaderia(c):
    """PASA EN LA HOJA DE VERDAD. El catalogo escribe «KALE » con un espacio y el
    historial «KALE»; Excel no cruza los dos y da existencia CERO para un producto del
    que hay nueve. Lo encontre comparando los 694 codigos uno a uno: era el unico que no
    cuadraba, y el numero bueno resulto ser el de la aplicacion, no el de la hoja.

    Es la clase de fallo que justifica dejar la hoja: no da error, da un cero."""
    conn, _, _ = _importar()
    import proveeduria as pv

    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "KALE"]
    c.igual(len(fila), 1, "el producto aparece una vez, sin el espacio")
    c.igual(fila[0]["stock"], 9, "con las nueve unidades que la hoja perdia")
    c.igual(fila[0]["huerfano"], False,
            "y emparejado con su ficha, que es lo que a Excel no le cuadraba")
    c.igual(fila[0]["descripcion"], "Kale Rizado", "con el nombre del catalogo")
    conn.close()


def el_codigo_repetido_no_se_funde_en_silencio(c):
    """94 codigos repetidos en la hoja real. Fundirlos sumaria el stock de dos productos
    distintos que comparten codigo por error de captura, y el resultado se veria
    perfectamente normal. Se queda el primero y el otro se LISTA."""
    conn, cuenta, datos = _importar()

    c.igual(cuenta["productos"], len(PRODUCTOS) - 2,
            "entran todas menos dos: la repetida y la que no tiene codigo")
    motivos = [r["motivo"] for r in datos["rechazos"]]
    c.cierto(any("repetido" in m for m in motivos), "se dice que habia un repetido")
    c.cierto(any("sin código" in m for m in motivos), "y la que no tenia codigo")

    fila = conn.execute(
        "SELECT descripcion, valor_unitario FROM pv_producto WHERE codigo = '108194'"
    ).fetchone()
    c.igual(fila["descripcion"], "Aceite Canola Aerosol",
            "se queda el primero, no el duplicado")
    c.igual(fila["valor_unitario"], 527900, "con su precio, en centimos")
    conn.close()


def lo_que_la_hoja_trae_mal_se_enseña(c):
    """La decision mas importante del modulo. Arreglarlo solo seria inventar datos de
    bodega; esconderlo seria estrenar una pantalla que da cifras con toda seguridad y
    estan mal. Asi que se enseña y proveeduria decide."""
    conn, _, _ = _importar()
    import proveeduria as pv

    rev = pv.revisiones(conn)

    negativos = {f["codigo"]: f for f in rev["negativos"]}
    c.cierto("111180" in negativos, "el chile salio sin haber entrado: sale en negativo")
    c.igual(negativos["111180"]["stock"], -2, "con cuanto falta")
    c.igual(negativos["111180"]["departamento"], "BAR EL BOSQUE",
            "y en que bodega, que es quien tiene que cuadrarlo")

    huerfanos = {f["codigo"] for f in rev["huerfanos"]}
    c.cierto("FANTASMA" in huerfanos, "el movimiento sin ficha se lista")

    sin_precio = {f["codigo"] for f in rev["sin_precio"]}
    c.cierto("SINPRE" in sin_precio, "y el producto sin precio tambien")
    conn.close()


def sin_precio_no_se_inventa_un_cero(c):
    """395 de los 1.464 productos de la hoja no traen precio. Poniendoles cero, la
    inversion total del lodge saldria mas baja de lo que es y nadie veria que falta un
    dato: la pantalla diria «0» con toda seguridad."""
    conn, _, _ = _importar()
    import proveeduria as pv

    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "SINPRE"]
    c.igual(len(fila), 0, "sin movimientos no aparece")

    todas = pv.existencias(conn)
    con_precio = [f for f in todas if not f["sin_precio"]]
    r = pv.resumen(todas)
    c.igual(r["inversion"], sum(f["inversion"] for f in con_precio),
            "la inversion suma SOLO lo que tiene precio")
    # El huerfano no tiene ficha, asi que tampoco tiene precio: tiene que contarse como
    # lo que queda fuera del total.
    c.cierto(r["sin_precio"] >= 1, "y se dice cuantos quedan fuera de esa cifra")

    fantasma = [f for f in todas if f["codigo"] == "FANTASMA"][0]
    c.igual(fantasma["inversion"], None, "sin precio, la inversion es «no se sabe»")
    c.igual(fantasma["huerfano"], True, "y queda marcado como sin ficha")
    c.igual(fantasma["stock"], 6, "pero su stock SI cuenta: la mercaderia esta ahi")
    conn.close()


def importar_dos_veces_da_lo_mismo_y_no_el_doble(c):
    """La hoja manda mientras siga siendo la fuente. Acumulando, nadie lo notaria hasta
    que alguien mirara una existencia y le pareciera alta — y para entonces ya no se
    sabria cuantas veces se importo."""
    conn, cuenta1, _ = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    antes = _stock(pv.existencias(conn))
    ruta = os.path.join(os.environ.get("HOTEL_DATA_DIR") or ".", "hoja_de_prueba.xlsx")
    cuenta2 = pvx.cargar(conn, pvx.leer(ruta), usuario="pruebas")
    despues = _stock(pv.existencias(conn))

    c.igual(despues, antes, "el inventario es el mismo tras importar otra vez")
    c.igual(cuenta2["movimientos"], cuenta1["movimientos"], "y los movimientos tambien")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_producto").fetchone()[0],
            cuenta1["productos"], "sin productos duplicados")
    conn.close()


def las_pestañas_calculadas_no_entran_como_un_segundo_inventario(c):
    """La hoja tiene CUATRO pestañas de categoria (ABARROTES, VERDURA, CARNE Y MARISCOS,
    LIMPIEZA) con codigos propios —«ACAP» donde el catalogo dice «108194»— que no cruzan
    con el historial. Importarlas seria estrenar la pantalla con el problema que la hoja
    ya tiene: dos inventarios del mismo almacen."""
    conn, _, _ = _importar()
    hay = conn.execute(
        "SELECT COUNT(*) FROM pv_producto WHERE codigo = 'ACAP'").fetchone()[0]
    c.igual(hay, 0, "el codigo paralelo de ABARROTES no entra al catalogo")
    movs = conn.execute(
        "SELECT COUNT(*) FROM pv_movimiento WHERE codigo = 'ACAP'").fetchone()[0]
    c.igual(movs, 0, "ni como movimiento")
    conn.close()


def ninguna_fila_se_pierde_en_silencio(c):
    """Una fila que se cae sin decirlo es stock que falta en la pantalla sin que nada lo
    explique. Las que no se entienden vuelven en el informe, con su motivo."""
    conn, cuenta, datos = _importar()
    c.igual(cuenta["movimientos"], len(MOVIMIENTOS) - 1,
            "entra todo menos la fila de cantidad ilegible")
    motivos = [r["motivo"] for r in datos["rechazos"]]
    c.cierto(any("cantidad" in m for m in motivos),
             "y se dice por que se quedo fuera")
    c.igual(cuenta["rechazos"], len(datos["rechazos"]),
            "el recuento de rechazos es el de la lista, no otro numero")
    for r in datos["rechazos"]:
        c.cierto(r["hoja"] and r["fila"] and r["motivo"],
                 "cada rechazo dice pestaña, fila y motivo")
    conn.close()


def el_documento_se_guarda_una_vez_y_no_por_linea(c):
    """En la hoja el numero de orden se repite en cada linea con su proveedor y su fecha
    copiados: 11.506 filas para 1.161 ordenes. Aqui la cabecera va una vez."""
    conn, cuenta, _ = _importar()
    # Doce ordenes en la hoja de prueba, pero la 9 entera se rechaza por cantidad
    # ilegible; la 12 tiene DOS lineas y sigue siendo UN documento.
    c.igual(cuenta["documentos"], 11, "once documentos distintos")
    c.cierto(cuenta["movimientos"] > cuenta["documentos"],
             "con mas lineas que documentos: la orden partida tiene dos")
    dobles = conn.execute(
        """SELECT COUNT(*) FROM pv_movimiento m JOIN pv_documento d
                ON d.id = m.documento_id WHERE d.numero = '12'""").fetchone()[0]
    c.igual(dobles, 2, "las dos lineas de la orden 12 cuelgan de la misma cabecera")
    huerfanas = conn.execute(
        """SELECT COUNT(*) FROM pv_movimiento m
            LEFT JOIN pv_documento d ON d.id = m.documento_id
            WHERE d.id IS NULL""").fetchone()[0]
    c.igual(huerfanas, 0, "ninguna linea queda sin su cabecera")
    conn.close()


# ---------------------------------------------------------------------------
# Fase 2: registrar salidas, mermas y ajustes
# ---------------------------------------------------------------------------

def el_restaurante_registra_una_salida_de_bodega(c):
    """Es lo que se hace a diario, y lo que la hoja hacia escribiendo una fila a mano."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B")).get("ARSU")
    doc, avisos = pv.registrar(conn, "ORDEN INTERNA", "F&B",
                               [{"codigo": "ARSU", "cantidad": 4}],
                               usuario="bodega", observaciones="para el almuerzo")
    c.igual(avisos, [], "con existencia de sobra no hay nada que avisar")
    c.igual(doc["tipo"], "ORDEN INTERNA", "queda como orden interna")
    c.igual(doc["origen"], "APP", "y marcado como registrado aqui")
    c.igual(doc["creado_por"], "bodega", "con quien lo registro, para poder preguntarle")
    c.igual(doc["lineas"][0]["signo"], -1, "la linea SALE")

    despues = _stock(pv.existencias(conn, departamento="F&B")).get("ARSU")
    c.igual(despues, antes - 4, "y el stock baja justo lo que salio")
    # La OTRA bodega no se toca: se saco de F&B.
    c.igual(_stock(pv.existencias(conn, departamento="BAR EL BOSQUE")).get("ARSU"), None,
            "la bodega de al lado no se entera")
    conn.close()


def una_salida_que_deja_la_bodega_en_negativo_avisa_pero_no_bloquea(c):
    """EN LA HOJA DEL LODGE HAY 53 NEGATIVOS VIVOS. Si esto bloqueara, el primer dia
    alguien no podria registrar una salida que de verdad ocurrio y volveria al Excel.

    Lo que falta es el ingreso que nadie anoto, y eso se arregla con un ajuste, no
    impidiendo trabajar. Es la misma regla que el spa y los horarios del restaurante:
    avisar y dejar decidir."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc, avisos = pv.registrar(conn, "ORDEN INTERNA", "F&B",
                               [{"codigo": "ARSU", "cantidad": 999}], usuario="bodega")
    c.cierto(doc is not None, "la salida SE REGISTRA igual")
    c.igual(len(avisos), 1, "y se avisa")
    c.cierto("queda en" in avisos[0], "diciendo como queda la bodega")
    c.cierto("ARSU" in avisos[0], "y de que producto habla")
    c.cierto(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"] < 0,
             "el negativo queda a la vista, que es el punto")
    conn.close()


def el_ajuste_se_escribe_como_lo_contado_y_no_como_la_diferencia(c):
    """Quien cuenta la bodega tiene delante doce latas, no «menos tres». Pedirle la resta
    es pedirle una cuenta que el sistema puede hacer, y una resta mal hecha en un
    inventario no se descubre hasta el conteo siguiente.

    Es ademas lo que arregla los 53 stocks negativos de la hoja."""
    conn, _, _ = _importar()
    import proveeduria as pv

    # El chile esta en -2 en BAR: se cuenta y hay 6.
    c.igual(_stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))["111180"], -2,
            "parte del negativo que trae la hoja")
    doc, _ = pv.registrar(conn, "AJUSTE INVENTARIO", "BAR EL BOSQUE",
                          [{"codigo": "111180", "contado": 6}], usuario="bodega")
    c.igual(_stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))["111180"], 6,
            "despues del conteo, la bodega dice lo que se conto")
    c.igual(doc["lineas"][0]["cantidad"], 8, "se anoto la diferencia (de -2 a 6 son 8)")
    c.igual(doc["lineas"][0]["signo"], 1, "como una entrada")

    # Y al reves: se cuenta menos de lo que decia.
    pv.registrar(conn, "AJUSTE INVENTARIO", "BAR EL BOSQUE",
                 [{"codigo": "111180", "contado": 2}], usuario="bodega")
    c.igual(_stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))["111180"], 2,
            "tambien baja")

    # LO QUE COINCIDE NO SE ANOTA: un documento vacio ensuciaria el historial y haria
    # parecer que hubo movimiento donde no lo hubo.
    doc, avisos = pv.registrar(conn, "AJUSTE INVENTARIO", "BAR EL BOSQUE",
                               [{"codigo": "111180", "contado": 2}], usuario="bodega")
    c.igual(doc, None, "contar lo mismo no crea ningun documento")
    c.cierto(avisos and "coincide" in avisos[0], "y se dice por que")
    conn.close()


def no_se_mueve_un_codigo_que_no_esta_en_el_catalogo(c):
    """Un codigo que no esta es casi siempre un codigo mal escrito. Dandole ficha
    automaticamente se crea un producto fantasma que a partir de ahi parece legitimo —y
    la hoja ya tiene 68 movimientos asi."""
    conn, _, _ = _importar()
    import proveeduria as pv

    for mal in ({"codigo": "NOEXISTE", "cantidad": 1}, {"codigo": "", "cantidad": 1}):
        try:
            pv.registrar(conn, "ORDEN INTERNA", "F&B", [mal], usuario="bodega")
            c.cierto(False, f"tenia que rechazar {mal}")
        except ValueError as e:
            c.cierto("catálogo" in str(e) or "sin código" in str(e),
                     "y se dice por que se rechaza")

    for mala in (0, -3, "muchas"):
        try:
            pv.registrar(conn, "ORDEN INTERNA", "F&B",
                         [{"codigo": "ARSU", "cantidad": mala}], usuario="bodega")
            c.cierto(False, f"tenia que rechazar la cantidad {mala!r}")
        except ValueError:
            c.ok += 1
    # Y una bodega vacia tampoco: un movimiento sale o entra en alguna.
    try:
        pv.registrar(conn, "ORDEN INTERNA", "", [{"codigo": "ARSU", "cantidad": 1}])
        c.cierto(False, "tenia que exigir la bodega")
    except ValueError as e:
        c.cierto("bodega" in str(e), "se exige la bodega")
    conn.close()


def reimportar_la_hoja_no_borra_lo_registrado_en_la_app(c):
    """LA TRAMPA QUE ESTA FASE OBLIGABA A RESOLVER. Sin esto se trabaja todo el dia en la
    aplicacion, alguien vuelve a importar la hoja «para actualizar» y el trabajo
    desaparece sin que nada lo diga.

    La hoja manda sobre LO SUYO: se borra y se recarga lo que vino de ella, y lo que
    alguien registro aqui se queda."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    pv.registrar(conn, "ORDEN INTERNA", "F&B", [{"codigo": "ARSU", "cantidad": 4}],
                 usuario="bodega")
    con_salida = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]

    ruta = os.path.join(os.environ.get("HOTEL_DATA_DIR") or ".", "hoja_de_prueba.xlsx")
    pvx.cargar(conn, pvx.leer(ruta), usuario="pruebas")

    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], con_salida,
            "la salida registrada aqui SIGUE descontada tras reimportar")
    origenes = {r[0]: r[1] for r in conn.execute(
        "SELECT origen, COUNT(*) FROM pv_documento GROUP BY origen")}
    c.igual(origenes.get("APP"), 1, "queda el documento de la aplicacion")
    c.cierto(origenes.get("HOJA", 0) > 1, "y los de la hoja, recargados")

    # Y LA HOJA SIGUE SIN DUPLICARSE: importar dos veces da lo mismo.
    pvx.cargar(conn, pvx.leer(ruta), usuario="pruebas")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], con_salida,
            "y a la tercera importacion, igual")
    conn.close()


def un_movimiento_mal_puesto_se_puede_borrar_y_el_de_la_hoja_no(c):
    """Quien anota una salida de 100 donde eran 10 lo nota en el momento y lo que
    necesita es quitarla, no dejar dos lineas falsas que se anulan entre si y que el dia
    del conteo hay que entender.

    Los de la hoja no: los manda la hoja. Borrar uno aqui haria que la siguiente
    importacion lo trajera de vuelta."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    doc, _ = pv.registrar(conn, "ORDEN INTERNA", "F&B",
                          [{"codigo": "ARSU", "cantidad": 100}], usuario="bodega")
    c.cierto(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"] < antes,
             "la salida equivocada baja el stock")

    pv.anular(conn, doc["id"])
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes,
            "al borrarla, el inventario vuelve exactamente a como estaba")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE documento_id = ?",
                         (doc["id"],)).fetchone()[0], 0, "sin dejar lineas sueltas")

    de_la_hoja = conn.execute(
        "SELECT id FROM pv_documento WHERE origen = 'HOJA' LIMIT 1").fetchone()[0]
    try:
        pv.anular(conn, de_la_hoja)
        c.cierto(False, "un documento de la hoja no se tenia que poder borrar")
    except ValueError as e:
        c.cierto("hoja" in str(e), "y se explica que se corrige en la hoja")
    conn.close()


def la_numeracion_sigue_la_que_ya_hay(c):
    """Quien lleva la bodega lee ese numero en el papel y en la hoja. Empezar en «1»
    haria convivir dos series y habria que preguntar de cual es cada documento."""
    conn, _, _ = _importar()
    import proveeduria as pv

    maximo = conn.execute(
        "SELECT MAX(CAST(numero AS INTEGER)) FROM pv_documento "
        "WHERE numero GLOB '[0-9]*'").fetchone()[0]
    doc, _ = pv.registrar(conn, "ORDEN INTERNA", "F&B",
                          [{"codigo": "ARSU", "cantidad": 1}], usuario="bodega")
    c.igual(int(doc["numero"]), maximo + 1, "el siguiente numero continua la serie")
    doc2, _ = pv.registrar(conn, "MERMA", "F&B",
                           [{"codigo": "ARSU", "cantidad": 1}], usuario="bodega")
    c.igual(int(doc2["numero"]), maximo + 2, "y el siguiente tambien")
    conn.close()


def la_pantalla_deja_registrar_las_tres_cosas(c):
    """Las tres con la MISMA ventana, porque son el mismo gesto con otro nombre: elegir
    bodega, elegir productos y poner un numero. Lo que cambia es que significa el
    numero."""
    conn, _, _ = _importar()
    conn.close()
    import main

    # Por el endpoint, que es por donde entra desde la pantalla.
    r = main.proveeduria_registrar(
        {"tipo": "ORDEN INTERNA", "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 2}]}, user=USUARIO)
    c.igual(r["status"], "ok", "el endpoint registra")
    c.cierto(r["documento"]["numero"], "y devuelve el documento con su numero")

    docs = main.proveeduria_movimientos(user=USUARIO)["documentos"]
    c.cierto(any(d["origen"] == "APP" for d in docs), "sale en la lista de movimientos")
    c.cierto(any(d["origen"] == "HOJA" for d in docs), "junto a los de la hoja")

    # El buscador del formulario mira el CATALOGO, para llegar tambien a lo que esta en
    # cero: un producto que se acabo sigue existiendo y es justo el que hay que ajustar.
    hallados = main.proveeduria_buscar_productos(q="sin precio", departamento="F&B",
                                                 user=USUARIO)["productos"]
    c.igual([p["codigo"] for p in hallados], ["SINPRE"],
            "encuentra un producto que no tiene ningun movimiento")
    c.igual(hallados[0]["stock"], 0, "diciendo que hay cero en esa bodega")
    c.igual(main.proveeduria_buscar_productos(q="a", user=USUARIO)["productos"], [],
            "con una sola letra no busca")

    from fastapi import HTTPException
    try:
        main.proveeduria_registrar(
            {"tipo": "ORDEN DE COMPRA", "departamento": "F&B",
             "lineas": [{"codigo": "ARSU", "cantidad": 1}]}, user=USUARIO)
        c.cierto(False, "la orden de compra todavia no se registra aqui")
    except HTTPException as e:
        c.igual(e.status_code, 400, "y se rechaza con 400, no con un error raro")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    for tipo in ("ORDEN INTERNA", "AJUSTE INVENTARIO", "MERMA"):
        c.cierto(f"abrirMovimientoPv('{tipo}')" in pantalla, f"hay boton para {tipo}")
    c.cierto("function guardarMovimientoPv(" in pantalla, "y la ventana guarda")
    c.cierto("avisarDeLaBodegaPv" in pantalla,
             "los avisos de negativo se enseñan en un cartel que no se va solo")

    # CAMBIAR DE BODEGA VACIA LAS LINEAS, y se comprueba que lo HAGA, no que la funcion
    # exista: las cantidades se escribieron mirando lo que habia en la otra bodega, y
    # dejarlas puestas saca de una lo que se conto en la otra. Lo destape deshaciendolo
    # a mano — con la comprobacion anterior no caia nadie.
    i = pantalla.find("function cambiarBodegaPv(")
    c.cierto(i > 0, "existe el cambio de bodega")
    fn = pantalla[i:pantalla.find("\nlet _pvBuscaTimer", i)]
    c.cierto("window._pvMov.lineas = []" in fn, "al cambiar de bodega se vacian")
    c.cierto("avisar(" in fn, "y se dice, en vez de que desaparezcan en silencio")
    # Y la CONDICION, no solo las dos lineas de dentro: apagando el `if` el codigo sigue
    # ahi y la comprobacion de arriba pasa igual con las lineas sin vaciar.
    c.cierto(re.search(r"if \(\s*window\._pvMov\.lineas\.length\s*\)", fn) is not None,
             "y se vacian cuando hay lineas puestas, no nunca")


# ---------------------------------------------------------------------------
# Fase 3: la orden de compra
# ---------------------------------------------------------------------------

def _proveedor(conn):
    return conn.execute("SELECT id FROM pv_proveedor LIMIT 1").fetchone()[0]


def una_orden_de_compra_no_suma_al_inventario_hasta_que_llega(c):
    """ES LO UNICO DE PROVEEDURIA QUE NO MUEVE EL INVENTARIO AL ESCRIBIRLO. Se pide, se
    manda al proveedor, y la mercaderia aparece en bodega cuando llega.

    Si sumara al crearla, la pantalla diria que hay arroz desde el momento en que
    alguien escribe que lo va a pedir — y el cocinero bajaria a buscarlo."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 30, "precio": "3200"}],
                              solicitado_por="Alejandro", usuario="bodega")
    c.igual(o["estado"], "Solicitado", "nace como solicitada")
    c.igual(o["lineas"][0]["signo"] if "signo" in o["lineas"][0] else 1, 1,
            "la linea es una entrada")
    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "ARSU"][0]
    c.igual(fila["stock"], antes, "pero el stock NO cambia todavia")
    c.igual(fila["en_camino"], 30 + 50, "y los 30 se suman a lo que ya venia en camino")

    # RECIBIR ES LO QUE SUMA.
    o2, _ = pv.recibir(conn, o["id"], usuario="bodega")
    c.igual(o2["estado"], "Recibido", "al recibirla queda recibida")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes + 30,
            "y AHI entra a la bodega")
    conn.close()


def una_orden_se_puede_recibir_a_medias(c):
    """ES EL CASO NORMAL, NO LA EXCEPCION: el bote trae lo que cabe y el resto queda para
    el viaje siguiente. Medido en la hoja del lodge: 25 ordenes de 1.165 traen lineas en
    dos estados a la vez."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B"))
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B", [
        {"codigo": "ARSU", "cantidad": 10},
        {"codigo": "108194", "cantidad": 5},
    ], usuario="bodega")
    llego = o["lineas"][0]["id"]

    o2, _ = pv.recibir(conn, o["id"], lineas_ids=[llego], factura="F-001",
                       usuario="bodega")
    c.igual(o2["estado"], "Recibida a medias", "la orden queda a medias")
    c.igual(o2["recibidas"], 1, "con una linea recibida")
    c.igual(o2["lineas_total"], 2, "de dos")
    c.igual(o2["factura"], "F-001", "y queda el numero de factura")

    ahora = _stock(pv.existencias(conn, departamento="F&B"))
    c.igual(ahora["ARSU"], antes["ARSU"] + 10, "entra lo que llego")
    c.igual(ahora["108194"], antes["108194"], "y lo que no llego NO entra")

    # Lo que falta sigue en camino, que es lo que hay que perseguir.
    pendiente = [f for f in pv.existencias(conn, departamento="F&B")
                 if f["codigo"] == "108194"][0]
    c.igual(pendiente["en_camino"], 5, "lo que falta sigue contando como en camino")

    # Y al recibir el resto, se cierra.
    o3, _ = pv.recibir(conn, o["id"], usuario="bodega")
    c.igual(o3["estado"], "Recibido", "al llegar el resto, queda recibida entera")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["108194"],
            antes["108194"] + 5, "y entra el resto")

    # Recibir dos veces no duplica: ya estaban recibidas.
    o4, avisos = pv.recibir(conn, o["id"], usuario="bodega")
    c.cierto(avisos and "ya estaban" in avisos[0], "se avisa en vez de duplicar")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["108194"],
            antes["108194"] + 5, "y el stock no se mueve otra vez")
    conn.close()


def solicitada_y_pedida_al_proveedor_son_dos_cosas(c):
    """La hoja las distingue —69 solicitadas y 449 pendientes de ingreso— y es util: una
    esta pedida dentro de la casa y la otra esta en manos del proveedor. A quien
    persigue un pedido le cambia a quien llamar."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 3}], usuario="bodega")
    c.igual(o["estado"], "Solicitado", "nace solicitada")
    o2 = pv.marcar_pedida(conn, o["id"])
    c.igual(o2["estado"], "Pendiente de Ingreso", "y pasa a pedida al proveedor")
    # Ninguno de los dos estados es stock.
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], 15,
            "ni solicitada ni pedida suman al inventario")
    conn.close()


def la_orden_guarda_el_precio_que_se_pidio(c):
    """Lo que se le pidio al proveedor es lo que decia la orden ESE dia. El catalogo
    cambia, y una orden que recalculara su total con el precio de hoy diria otra cosa
    que el papel que firmo alguien."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B", [
        {"codigo": "ARSU", "cantidad": 2, "precio": "1000"},
        {"codigo": "108194", "cantidad": 3},            # sin precio: toma el del catalogo
        {"codigo": "SINPRE", "cantidad": 1},            # el catalogo tampoco lo tiene
    ], usuario="bodega")
    por_codigo = {l["codigo"]: l for l in o["lineas"]}
    c.igual(por_codigo["ARSU"]["valor_unitario"], 100000, "el precio escrito, en centimos")
    c.igual(por_codigo["ARSU"]["total"], 200000, "y su total")
    c.igual(por_codigo["108194"]["valor_unitario"], 527900,
            "sin escribirlo, se copia el del catalogo")
    c.igual(por_codigo["SINPRE"]["valor_unitario"], None,
            "y si el catalogo no lo tiene, se queda sin precio: no se inventa un cero")
    c.igual(o["total"], 200000 + 527900 * 3, "el total suma solo lo que tiene precio")
    c.igual(o["lineas_sin_precio"], 1, "y se dice cuantas lineas quedan fuera")

    # El catalogo cambia y la orden NO se mueve.
    conn.execute("UPDATE pv_producto SET valor_unitario = 999999 WHERE codigo = 'ARSU'")
    conn.commit()
    c.igual(pv.orden(conn, o["id"])["lineas"][0]["valor_unitario"], 100000,
            "la orden sigue diciendo lo que se pidio")
    conn.close()


def el_precio_se_puede_corregir_al_recibir(c):
    """LO PIDIO EL LODGE. El proveedor sube el precio entre que se pide y que llega, y
    hasta ahora no habia ningun momento del camino en que corregirlo: la mercaderia
    entraba valorada al precio del catalogo, que es el de la ultima importacion del
    Excel. El sitio es al recibir, que es cuando alguien tiene la factura delante."""
    conn, _, _ = _importar()
    import proveeduria as pv

    def ficha(codigo="ARSU"):
        return conn.execute("SELECT valor_unitario FROM pv_producto WHERE codigo = ?",
                            (codigo,)).fetchone()[0]

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 10, "precio": "3200"}],
                              usuario="bodega")
    c.igual(o["lineas"][0]["valor_unitario"], 320000, "nace con el precio que se pidio")

    # LLEGA LA FACTURA Y EL PRECIO ES OTRO.
    o2, avisos = pv.recibir(
        conn, o["id"], lineas_ids=[{"id": o["lineas"][0]["id"], "precio": "4100"}],
        usuario="bodega")
    c.igual(o2["lineas"][0]["valor_unitario"], 410000,
            "la mercaderia entra al precio que se pago de verdad")
    c.igual(o2["total"], 4100000, "y el total de la orden lo refleja")
    c.cierto(any("precio" in a for a in avisos),
             "el cambio se dice, no se hace callado")
    # Y LA FICHA DEL CATALOGO, que es con lo que se valora TODO el stock de ese producto.
    # Corregir solo la linea dejaria la bodega valorada al precio viejo para siempre.
    c.igual(ficha(), 410000, "la ficha del catalogo queda actualizada")
    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "ARSU"][0]
    c.igual(fila["valor_unitario"], 410000,
            "y las existencias se valoran ya con el precio nuevo")

    # PERO NO SIEMPRE SE QUIERE. Un flete de una vez no es el precio nuevo del producto,
    # y revaluar todo el estante por eso seria peor que no tocar nada.
    o3 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 2}], usuario="bodega")
    o4, avisos4 = pv.recibir(
        conn, o3["id"], lineas_ids=[{"id": o3["lineas"][0]["id"], "precio": "9900"}],
        usuario="bodega", actualizar_fichas=False)
    c.igual(o4["lineas"][0]["valor_unitario"], 990000, "la linea si queda con ese precio")
    c.igual(ficha(), 410000, "pero la ficha del catalogo NO se toca")
    c.cierto(any("solo en esta orden" in a for a in avisos4),
             "y el aviso dice que se quedo en la orden")

    # UN PRECIO QUE NO SE ENTIENDE SE RECHAZA, no se guarda como cero: un cero silencioso
    # en el catalogo deja de valorar el inventario entero de ese producto.
    o5 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 1}], usuario="bodega")
    try:
        pv.recibir(conn, o5["id"],
                   lineas_ids=[{"id": o5["lineas"][0]["id"], "precio": "como sea"}],
                   usuario="bodega")
        c.cierto(False, "un precio ilegible tiene que dar error")
    except ValueError as e:
        c.cierto("precio" in str(e), "y el error dice que es el precio")
    conn.close()

    # Y QUE LA PANTALLA LO MANDE. Un campo que se escribe y no viaja es peor que no
    # tener el campo: quien recibe cree que corrigio el precio y no corrigio nada.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto('class="pv-precio"' in pantalla, "hay donde escribir el precio al recibir")
    c.cierto("precios[parseInt(campo.dataset.linea, 10)]" in pantalla,
             "y se recoge por linea")
    c.cierto("precio: precios[x]" in pantalla, "y viaja en el cuerpo de la peticion")
    c.cierto('id="pv-precio-ficha"' in pantalla,
             "y se puede decir si va tambien al catalogo")
    c.cierto("actualizar_fichas:" in pantalla, "que es lo que el servidor espera")


def las_lineas_a_medio_camino_se_limpian_sin_tocar_el_inventario(c):
    """LA LIMPIEZA SEGURA, y la que de verdad hacia falta.

    De 493 ordenes importadas del lodge, 73 seguian esperando mercaderia, la mas vieja de
    agosto. Esas lineas no son stock —solo «Recibido» cuenta como existencias— pero si
    cuentan como EN CAMINO, y el pedido sugerido las descuenta de lo que hay que pedir.
    El dano de dejarlas no es una cifra de mas: es que el sistema deja de pedir algo que
    si falta porque cree que viene en un bote de agosto."""
    conn, _, _ = _importar()
    import proveeduria as pv
    manana = (HOY + datetime.timedelta(days=1)).isoformat()

    def f_b():
        return {f["codigo"]: f for f in pv.existencias(conn, departamento="F&B")}

    antes = f_b()
    c.cierto(antes["ARSU"]["en_camino"] > 0, "de salida hay mercaderia «en camino»")
    stock_antes = {k: v["stock"] for k, v in antes.items()}

    previa = pv.limpieza_previa(conn, manana, incluir_hoja=True)
    c.cierto(previa["lineas_a_medias"]["total"] > 0,
             "la vista previa las cuenta ANTES de borrar nada")
    c.igual(f_b()["ARSU"]["en_camino"], antes["ARSU"]["en_camino"],
            "y mirar no cambia nada")

    r = pv.cerrar_lineas_viejas(conn, manana)
    c.cierto(r["lineas"] > 0, "se quitan las que estaban a medio camino")

    # LO QUE IMPORTA: NI UNA UNIDAD DE INVENTARIO SE MOVIO.
    c.igual({k: v["stock"] for k, v in f_b().items()}, stock_antes,
            "el inventario no se movio ni una unidad")
    c.igual(f_b()["ARSU"]["en_camino"], 0, "pero el «en camino» fantasma desaparecio")

    # LA ORDEN QUE LLEGO A MEDIAS CONSERVA LO QUE SI LLEGO: se va la linea pendiente y se
    # queda la recibida, con su orden.
    c.igual(f_b()["MIXTO"]["stock"], antes["MIXTO"]["stock"],
            "lo que si llego sigue en la bodega")
    c.cierto(r["ordenes_vaciadas"] >= 1,
             "y la orden que se queda sin ninguna linea se va con ellas")
    # Volver a correrla no encuentra nada que hacer.
    c.igual(pv.cerrar_lineas_viejas(conn, manana)["lineas"], 0,
            "correrla dos veces no hace nada la segunda")
    conn.close()


def el_inventario_inicial_queda_TAL_CUAL_lo_dice_el_archivo(c):
    """LO PIDIO EL LODGE: «toma solo el stock actual de cada departamento y cargalo tal
    cual sin ajustes ni nada; ese seria el stock real a iniciar».

    Las pestañas «INV_<area>» ya se leian, pero solo para sacarles el minimo y el maximo:
    el resto era SUMIFS sobre el historial, o sea una cuenta que la aplicacion ya sabe
    hacer. Al ARRANCAR eso se da vuelta — no hay historial del que derivar nada, y esa
    columna pasa a ser EL dato."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    # El archivo de prueba trae INV_RESTAURANTE (F&B) e INV_BAR (BAR EL BOSQUE), y ahora
    # con numeros en «Stock Actual».
    carpeta = os.environ.get("HOTEL_DATA_DIR") or "."
    leido = pvx.leer_inventario_inicial(os.path.join(carpeta, "hoja_de_prueba.xlsx"))
    por_bodega = {b["bodega"]: b for b in leido["bodegas"]}
    c.cierto("RESTAURANTE" in por_bodega or "F&B" in por_bodega,
             "lee la pestaña del restaurante")

    # EL GENERAL NO SE LEE: es la suma de las demas y cargarlo duplicaria el inventario
    # entero. Se dice que estaba, para que se note que quedo fuera a proposito.
    c.cierto(all("GENERAL" not in b["bodega"] for b in leido["bodegas"]),
             "el inventario general NO entra como una bodega mas")

    # LO QUE HABIA ANTES NO IMPORTA: al terminar, el stock es el del archivo.
    vista = pv.vista_del_inventario_inicial(conn, leido["bodegas"])
    c.cierto(any(v["habia_unidades"] for v in vista),
             "la vista previa dice que las bodegas NO estaban vacias")

    # UN CODIGO SIN FICHA NO TIRA LA BODEGA ENTERA. «SINNIVEL» no esta en el catalogo:
    # con 1.400 productos esperando, que uno viejo impida arrancar es no poder arrancar.
    c.cierto(any("SINNIVEL" in v["sin_ficha"] for v in vista),
             "la vista previa nombra el codigo que no tiene ficha")

    r = pv.aplicar_inventario_inicial(conn, leido["bodegas"], usuario="pruebas")
    c.cierto(r["bodegas"], "se carga al menos una bodega")
    c.igual(r["fallos"], [], "y ninguna se cae")
    c.cierto(any("SINNIVEL" in s["codigos"] for s in r["sin_catalogo"]),
             "el que no tiene ficha se aparta y se dice, en vez de tumbar la bodega")

    # LA COMPROBACION QUE IMPORTA: producto por producto, el stock ES el del archivo.
    for b in leido["bodegas"]:
        hay = _stock(pv.existencias(conn, departamento=b["bodega"]))
        for l in b["lineas"]:
            if l["stock"] is None or not _producto_existe(conn, l["codigo"]):
                continue
            c.igual(hay.get(l["codigo"], 0), l["stock"],
                    f"{b['bodega']}/{l['codigo']} queda en lo que dice el archivo")

    # Y NO ES UN AJUSTE: el arranque de un periodo no puede aparecer como el mayor ajuste
    # del año y enterrar los ajustes de verdad.
    tipos = [f["tipo"] for f in conn.execute(
        "SELECT DISTINCT tipo FROM pv_documento WHERE origen = ?", (pv.ORIGEN_APP,))]
    c.cierto(pv.TIPO_INICIAL in tipos, "queda con su propio tipo")
    c.cierto(pv.TIPO_INICIAL not in pv.TIPOS_DE_CONSUMO
             and pv.TIPO_INICIAL not in pv.TIPOS_DE_MERMA,
             "y no entra en el consumo ni en la merma: no se gasto nada, se conto")

    # LOS MINIMOS Y MAXIMOS, que es la otra mitad de lo que se pidio.
    c.cierto(r["niveles"] > 0, "se cargan los niveles de cada bodega")
    puestos = conn.execute(
        "SELECT COUNT(*) FROM pv_nivel WHERE origen = ?", (pv.ORIGEN_APP,)).fetchone()[0]
    c.cierto(puestos > 0,
             "y quedan como de la aplicacion, que a partir de ahora es la que manda")

    # VOLVER A CARGARLO DA LO MISMO, NO EL DOBLE. Es la misma regla que importar la hoja:
    # el stock queda en lo que dice el archivo, se corra una vez o tres.
    pv.aplicar_inventario_inicial(conn, leido["bodegas"], usuario="pruebas")
    for b in leido["bodegas"]:
        hay = _stock(pv.existencias(conn, departamento=b["bodega"]))
        for l in b["lineas"]:
            if l["stock"] is None or not _producto_existe(conn, l["codigo"]):
                continue
            c.igual(hay.get(l["codigo"], 0), l["stock"],
                    f"{b['bodega']}/{l['codigo']} sigue igual al cargarlo dos veces")
    conn.close()


def _producto_existe(conn, codigo):
    return bool(conn.execute("SELECT 1 FROM pv_producto WHERE codigo = ?",
                             (codigo,)).fetchone())


def un_codigo_repetido_en_el_archivo_no_hunde_el_stock(c):
    """ESTO PASO DE VERDAD, cargando el inventario real del lodge: quedaron lineas en
    negativo con un archivo donde no habia ni un numero negativo.

    La causa estaba en `registrar`, que leia el stock de la bodega UNA SOLA VEZ antes de
    recorrer las lineas. Con un codigo repetido, las dos filas calculaban su diferencia
    contra el mismo punto de partida y las dos se escribian: bodega en 100, archivo
    diciendo 10, la primera sacaba 90 y la segunda sacaba otros 90. El producto acababa
    en -80. Y no saltaba ningun aviso, porque cada linea por separado cuadraba.

    Un codigo repetido NO es un caso raro aqui: la hoja del lodge trae 94 repetidos, y
    ademas la bodega la dice la COLUMNA de cada fila y no la pestaña, asi que un producto
    que este en «INV_COCINA» y en «INV_RESTAURANTE» diciendo las dos «F&B» llega dos
    veces a la misma bodega."""
    conn, _, _ = _importar()
    import proveeduria as pv

    def archivo(lineas, bodega="F&B"):
        return [{"bodega": bodega, "hoja": "INV_COCINA",
                 "lineas": [{"bodega": bodega, "codigo": cod, "stock": st,
                             "minimo": None, "maximo": None} for cod, st in lineas]}]

    def stock(bodega, codigo):
        return _stock(pv.existencias(conn, departamento=bodega)).get(codigo, 0)

    # LA BODEGA NO ESTA VACIA: es el caso que hundia el stock, y es el normal cuando la
    # limpieza de arranque no se hizo o quedo a medias.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B", [{"codigo": "ARSU", "contado": 100}])
    c.igual(stock("F&B", "ARSU"), 100, "la bodega arranca con 100")

    r = pv.aplicar_inventario_inicial(conn, archivo([("ARSU", 10), ("ARSU", 10)]),
                                      usuario="pruebas")
    c.igual(stock("F&B", "ARSU"), 10,
            "el codigo repetido deja la bodega en lo que dice el archivo, no en -80")
    c.cierto(any(x["codigo"] == "ARSU" and x["veces"] == 2 for x in r["repetidos"]),
             "y se dice que venia repetido, en vez de callarlo")

    # CON LA BODEGA VACIA el mismo fallo sumaba en vez de restar: 10 y 10 daban 20.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B", [{"codigo": "KALE", "contado": 0}])
    pv.aplicar_inventario_inicial(conn, archivo([("KALE", 7), ("KALE", 7)]),
                                  usuario="pruebas")
    c.igual(stock("F&B", "KALE"), 7, "repetido sobre bodega vacia tampoco suma dos veces")

    # DOS NUMEROS DISTINTOS NO SE RESUELVEN SOLOS. Elegir uno seria inventar inventario,
    # asi que ese producto se queda como estaba y se nombra.
    antes = stock("F&B", "MIXTO")
    r2 = pv.aplicar_inventario_inicial(conn, archivo([("MIXTO", 3), ("MIXTO", 8)]),
                                       usuario="pruebas")
    c.igual(stock("F&B", "MIXTO"), antes,
            "un repetido con numeros distintos NO se carga: no se adivina cual es")
    c.igual(r2["en_conflicto_total"], 1,
            "y se cuenta aparte, que es lo que hay que arreglar")
    # LOS MISMOS NOMBRES Y TIPOS QUE LA VISTA PREVIA: la pantalla pinta las dos cosas.
    c.cierto(isinstance(r2["en_conflicto"], list),
             "«en_conflicto» es una lista en los dos sitios, no una lista y un numero")
    c.cierto(any(x["codigo"] == "MIXTO" and x["stock"] is None
                 and x["valores"] == [3, 8] for x in r2["repetidos"]),
             "con los dos numeros que traia, para poder mirarlos en la hoja")

    # LA VISTA PREVIA CUENTA LO QUE VA A QUEDAR, no las filas del archivo: con un codigo
    # repetido las dos cifras no coinciden, y la pantalla prometeria un numero de
    # productos y de unidades que no es el que va a tener la bodega.
    vista = pv.vista_del_inventario_inicial(
        conn, archivo([("ARSU", 10), ("ARSU", 10), ("KALE", 5)]))
    c.igual(vista[0]["productos"], 2, "la vista previa cuenta codigos, no filas")
    c.igual(vista[0]["unidades"], 15, "y las unidades que de verdad van a quedar")
    c.igual(vista[0]["repetidos_total"], 1, "diciendo cual venia repetido")

    # Y SE PUEDE VOLVER A CARGAR. Con el fallo, repetir el archivo lo empeoraba cada vez:
    # 20, despues 0, despues -20. Es la promesa que este modulo hace por escrito.
    for _ in range(2):
        pv.aplicar_inventario_inicial(conn, archivo([("ARSU", 10), ("ARSU", 10)]),
                                      usuario="pruebas")
        c.igual(stock("F&B", "ARSU"), 10, "cargar el mismo archivo otra vez da lo mismo")

    # EL MISMO FALLO ESTABA EN LAS SALIDAS DEL DIA A DIA, que es lo que lo hacia caro: dos
    # lineas del mismo producto en una orden interna sacaban las dos contra el stock de
    # antes de empezar, asi que la bodega podia quedar en negativo SIN avisar.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B", [{"codigo": "ARSU", "contado": 100}])
    doc, avisos = pv.registrar(conn, "ORDEN INTERNA", "F&B",
                               [{"codigo": "ARSU", "cantidad": 60},
                                {"codigo": "ARSU", "cantidad": 60}])
    c.igual(stock("F&B", "ARSU"), -20, "las dos salidas se restan de verdad")
    c.cierto(any("-20" in a for a in avisos),
             "y la segunda avisa que la bodega queda en negativo, que antes no pasaba")

    # EL ARCHIVO NO ARREGLA LO QUE NO TRAE, y eso tambien se dice al terminar: un producto
    # con salidas viejas que la pestaña no menciona se queda en el rojo que ya tenia.
    r3 = pv.aplicar_inventario_inicial(conn, archivo([("KALE", 7)]), usuario="pruebas")
    c.cierto(r3["negativos_total"] >= 1,
             "al cargar se dice cuantas lineas quedan en negativo")
    c.cierto(any(n["codigo"] == "ARSU" for n in r3["negativos"]),
             "nombrando cual, para no tener que ir a buscarlo")

    # Y SE REPARA RECARGANDO EL MISMO ARCHIVO. Es lo que hace que el destrozo del lodge
    # se arregle subiendo la hoja otra vez, en vez de producto por producto: el
    # inventario inicial fija el stock en lo contado SALGA DE DONDE SALGA, incluido el
    # -80 que dejo el fallo. Sin esta comprobacion, el arreglo serviria para la proxima
    # carga pero no para la que ya se hizo mal, que es justo la que hay que reparar.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B", [{"codigo": "ARSU", "quitar": 60}])
    c.igual(stock("F&B", "ARSU"), -80, "la bodega arranca hundida, como quedo de verdad")
    pv.aplicar_inventario_inicial(conn, archivo([("ARSU", 10), ("ARSU", 10)]),
                                  usuario="pruebas")
    c.igual(stock("F&B", "ARSU"), 10,
            "volver a subir el archivo saca la bodega del negativo y la deja en su numero")
    conn.close()


def una_pestaña_sin_valores_calculados_no_vacia_la_bodega(c):
    """«Stock Actual» ES UNA FORMULA. Un archivo guardado por algo que no es Excel no trae
    el valor calculado, y openpyxl devuelve vacio en TODAS las filas.

    Cargarlo tal cual pondria esa bodega entera en cero con el estante lleno, y la forma
    de enterarse seria ir a buscar algo y encontrarlo «sin existencias». Es el mismo error
    que el conteo que leia cero lineas y decia que todo coincidia."""
    import proveeduria_excel as pvx
    from openpyxl import Workbook

    carpeta = os.environ.get("HOTEL_DATA_DIR") or "."
    ruta = os.path.join(carpeta, "sin_calcular.xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "INV_RESTAURANTE"
    ws.append(["Código", "Departamento", "Descripción", "Unidad", "Valor Unitario",
               "Ingresos", "Salidas", "Stock Actual", "Inversión",
               "Mínimo Base (0%)", "Máximo Base (100%)"])
    # Formulas sin valor calculado, que es justo lo que trae un archivo no abierto por Excel.
    for codigo in ("ARSU", "108194"):
        ws.append([codigo, "F&B", "", "UNIDAD", 0, 0, 0, "=SUMIFS(A:A,B:B,1)", 0, 2, 9])
    wb.save(ruta)

    leido = pvx.leer_inventario_inicial(ruta)
    c.igual(leido["bodegas"], [],
            "una pestaña sin un solo numero NO se carga")
    c.cierto(leido["sin_valores"], "se dice cual fue y cuantas filas tenia")
    c.igual(leido["sin_valores"][0]["filas"], 2, "con el recuento, para reconocerla")

    # Y LA PANTALLA LO DICE, en vez de enseñar una tabla vacia que se lee como «no habia
    # nada». Con la instruccion de que hacer: abrirlo en Excel y volver a guardarlo.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("leerInicialPv(" in pantalla, "se puede subir el inventario inicial")
    c.cierto("/api/proveeduria/inicial/leer" in pantalla
             and "/api/proveeduria/inicial/aplicar" in pantalla,
             "y son dos pasos: primero mirar, despues aplicar")
    cuerpo = pantalla[pantalla.find("function pintarInicialPv("):]
    cuerpo = cuerpo[:cuerpo.find("\nasync function")]
    c.cierto("sin_valores" in cuerpo and "Excel" in cuerpo,
             "la pantalla avisa de la pestaña sin valores y dice que hacer")
    c.cierto("habia_unidades" in cuerpo,
             "y avisa si la bodega no estaba vacia")
    c.cierto("sin_ficha" in cuerpo, "y nombra los codigos que se van a saltar")
    c.cierto("general_ignorado" in cuerpo,
             "y dice que el inventario general quedo fuera a proposito")


def la_vista_previa_no_esconde_lo_que_NO_va_a_borrar(c):
    """LO TRAJO UNA FOTO DEL LODGE: «siguen apareciendo las ordenes de compra viejas».

    La vista previa contaba SOLO lo que iba a borrar. Como las ordenes de la hoja no se
    tocan sin marcar la casilla, con cientos de ordenes viejas detras la pantalla
    contestaba «ninguna anterior a esa fecha» — y «ninguna» se lee como «ya esta limpio»,
    que es justo lo contrario de lo que pasa.

    Es el mismo error que el guion del itinerario del huesped: una respuesta en blanco
    que parece contestada. Lo que no se va a hacer hay que decirlo, no omitirlo."""
    conn, _, _ = _importar()
    import proveeduria as pv
    manana = (HOY + datetime.timedelta(days=1)).isoformat()

    sin_hoja = pv.limpieza_previa(conn, manana)
    c.igual(sin_hoja["ordenes"]["total"], 0,
            "sin marcar la casilla no se borraria ninguna")
    # Y AUN ASI SE DICE QUE LAS HAY. Esto es todo el arreglo.
    c.cierto(sin_hoja["ordenes"]["hay_en_total"] > 0,
             "pero la pantalla sabe que SI hay ordenes viejas ahi")
    c.igual(sin_hoja["ordenes"]["fuera_por_la_hoja"],
            sin_hoja["ordenes"]["hay_en_total"],
            "y que todas quedan fuera por venir de la hoja")

    con_hoja = pv.limpieza_previa(conn, manana, incluir_hoja=True)
    c.igual(con_hoja["ordenes"]["total"], sin_hoja["ordenes"]["hay_en_total"],
            "marcando la casilla, esas mismas son las que se irian")
    c.igual(con_hoja["ordenes"]["fuera_por_la_hoja"], 0, "y ya no queda ninguna fuera")

    # MIRAR NO BORRA, las dos veces.
    c.igual(pv.limpieza_previa(conn, manana, incluir_hoja=True)["ordenes"]["hay_en_total"],
            con_hoja["ordenes"]["hay_en_total"], "y mirar no cambio nada")
    conn.close()


def borrar_ordenes_viejas_no_suelta_sus_frenos_solo(c):
    """BORRAR ORDENES ES OTRA COSA que limpiar lineas, y por eso tiene sus propios frenos.

    Una orden recibida es de donde salio la mercaderia que esta en el estante: borrarla
    no la saca del estante, borra la explicacion y el stock baja solo. Y lo de la hoja lo
    manda la hoja. Los dos frenos se pueden soltar —arrancar un inventario de cero es el
    caso real— pero ninguno por descuido."""
    conn, _, _ = _importar()
    import proveeduria as pv
    viejo = (HOY - datetime.timedelta(days=40)).isoformat()
    corte = (HOY - datetime.timedelta(days=5)).isoformat()
    prov = _proveedor(conn)

    sin_recibir = pv.crear_orden_compra(conn, prov, "F&B",
                                        [{"codigo": "ARSU", "cantidad": 4}],
                                        fecha=viejo, usuario="bodega")
    recibida = pv.crear_orden_compra(conn, prov, "F&B",
                                     [{"codigo": "ARSU", "cantidad": 6, "precio": "1000"}],
                                     fecha=viejo, usuario="bodega")
    pv.recibir(conn, recibida["id"], usuario="bodega")
    stock_antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]

    previa = pv.limpieza_previa(conn, corte)
    c.igual(previa["ordenes"]["total"], 2, "la vista previa ve las dos")
    c.igual(previa["ordenes"]["fuera_por_la_hoja"], 0,
            "y no hay ninguna de la hoja en ese corte")
    c.igual(previa["ordenes"]["con_recibidas"], 1,
            "y dice cual de ellas ya habia entrado al inventario")
    c.cierto(previa["ordenes"]["valor_recibido"] > 0,
             "con cuanta plata representa, que es lo que se revisa antes de decir que si")

    r = pv.borrar_ordenes_anteriores(conn, corte)
    c.igual(r["borradas"], 1, "por omision solo se va la que NO era inventario")
    c.igual(pv.orden(conn, sin_recibir["id"]), None, "esa ya no esta")
    c.cierto(pv.orden(conn, recibida["id"]), "y la recibida sigue ahi")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], stock_antes,
            "el stock no se movio")

    # SOLTANDO EL FRENO A CONCIENCIA SI SE VA, y el stock baja: ese es el precio, y por
    # eso esto solo tiene sentido si justo despues se carga un conteo que lo vuelva a fijar.
    r2 = pv.borrar_ordenes_anteriores(conn, corte, incluir_recibidas=True)
    c.igual(r2["borradas"], 1, "se va tambien la recibida")
    c.igual(r2["recibidas"], 1, "y el resumen dice que era inventario")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], stock_antes - 6,
            "el stock baja, que es justo lo que el conteo nuevo vuelve a fijar")

    # LO DE LA HOJA NO SE VA SIN PEDIRLO, aunque entre en la fecha.
    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    c.igual(pv.borrar_ordenes_anteriores(conn, manana)["hoja"], 0,
            "las de la hoja no se tocan por omision")
    c.cierto(pv.borrar_ordenes_anteriores(
        conn, manana, incluir_hoja=True, incluir_recibidas=True)["hoja"] > 0,
        "y se van solo cuando se pide")

    # SIN FECHA NO SE BORRA NADA: un corte vacio que se tomara como «todo» seria la peor
    # forma posible de equivocarse con esto.
    for malo in (None, "", "cuando sea"):
        try:
            pv.borrar_ordenes_anteriores(conn, malo)
            c.cierto(False, f"«{malo}» como fecha tiene que dar error")
        except ValueError:
            c.cierto(True, "sin fecha de corte no se borra nada")

    conn.close()

    # LA PANTALLA: que se llegue a esto, que se mire ANTES, y que las dos acciones esten
    # separadas. Un boton que hiciera las dos juntas convertiria la limpieza segura en
    # una que puede bajar el stock.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("abrirLimpiezaPv()" in pantalla, "se llega a la limpieza desde la pantalla")
    c.cierto("/api/proveeduria/limpieza?hasta=" in pantalla,
             "y lo primero que hace es mirar, sin tocar nada")
    c.cierto("/api/proveeduria/limpieza/lineas" in pantalla
             and "/api/proveeduria/limpieza/ordenes" in pantalla,
             "las dos acciones van por caminos distintos")
    c.cierto("function limpiarLineasPv(" in pantalla
             and "function borrarOrdenesViejasPv(" in pantalla,
             "y son dos botones, no uno")
    # LO IRREVERSIBLE SE PREGUNTA. Las dos borran, las dos confirman.
    for f_js in ("limpiarLineasPv", "borrarOrdenesViejasPv"):
        cuerpo = pantalla[pantalla.find(f"async function {f_js}("):]
        cuerpo = cuerpo[:cuerpo.find("\nasync function")]
        c.cierto("confirm(" in cuerpo, f"{f_js} pregunta antes de borrar")
    # Y EL AVISO DE QUE EL STOCK PUEDE BAJAR, que es el unico que de verdad importa.
    cuerpo = pantalla[pantalla.find("async function borrarOrdenesViejasPv("):]
    cuerpo = cuerpo[:cuerpo.find("\nasync function")]
    c.cierto("BAJAR" in cuerpo and "conteo" in cuerpo,
             "y dice que el stock baja y que hay que cargar el conteo")
    # Y QUE LO QUE QUEDA FUERA SE PINTE, no solo que el servidor lo devuelva.
    c.cierto("fuera_por_la_hoja" in pantalla and "hay_en_total" in pantalla,
             "la pantalla enseña las que quedan fuera por venir de la hoja")
    # SE LLEGA DESDE LA LISTA DE ORDENES, que es donde se ve el problema. Vivia solo al
    # pie de Existencias, que es otra pantalla: quien miraba esta lista y veia ordenes de
    # hace tres meses no tenia como saber que el boton existia.
    lista = pantalla[pantalla.find("function pintarComprasPv("):]
    lista = lista[:lista.find("\nfunction ", 10)]
    c.cierto("abrirLimpiezaPv()" in lista,
             "y se llega a la limpieza desde la propia lista de ordenes")


def una_orden_de_compra_no_se_arma_con_cualquier_cosa(c):
    """Sin proveedor no hay a quien comprarle, y un codigo que no esta en el catalogo es
    casi siempre un codigo mal escrito."""
    conn, _, _ = _importar()
    import proveeduria as pv

    casos = [
        ((None, "F&B", [{"codigo": "ARSU", "cantidad": 1}]), "proveedor"),
        ((_proveedor(conn), "", [{"codigo": "ARSU", "cantidad": 1}]), "departamento"),
        ((_proveedor(conn), "F&B", []), "línea"),
        ((_proveedor(conn), "F&B", [{"codigo": "NOEXISTE", "cantidad": 1}]), "catálogo"),
        ((_proveedor(conn), "F&B", [{"codigo": "ARSU", "cantidad": 0}]), "mayor que cero"),
    ]
    for (prov, depto, lineas), pedazo in casos:
        try:
            pv.crear_orden_compra(conn, prov, depto, lineas, usuario="bodega")
            c.cierto(False, f"tenia que rechazar: {pedazo}")
        except ValueError as e:
            c.cierto(pedazo in str(e), f"se explica el motivo ({pedazo})")
    conn.close()


def el_PDF_de_la_orden_lleva_la_direccion_de_ENTREGA(c):
    """EL DATO QUE UN PROVEEDOR NUEVO SE EQUIVOCA. La mercaderia no llega al lodge: llega
    al muelle de Sierpe y de ahi sube en bote. Un proveedor que lee la direccion del
    lodge intenta entregar en un sitio al que no se llega por carretera.

    Tambien tiene que llevar la cedula juridica —con eso factura— y el numero de orden,
    que es con lo que despues se cruza la factura."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_pdf as pvpdf

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 7, "precio": "3200"}],
                              solicitado_por="Alejandro",
                              observaciones="Mandar con el bote del jueves",
                              usuario="bodega")
    conn.close()

    cfg = pv.cargar_config()
    _, texto = _paginas(pvpdf.generar(o, cfg))

    c.cierto(cfg["cedula_juridica"] in texto, "lleva la cedula juridica")
    # La direccion se parte en renglones para que quepa, asi que se busca un trozo
    # inconfundible en vez de la frase entera.
    c.cierto("Hacienda Corcovado" in texto.replace("\n", " "),
             "lleva la direccion de ENTREGA, no solo la del lodge")
    c.cierto("ENTREGAR EN" in texto, "y dice claramente que es donde se entrega")
    c.cierto(o["numero"] in texto, "lleva el numero de orden")
    c.cierto("Arroz Sushi" in texto, "y la linea que se pidio")
    c.cierto("Alejandro" in texto, "con quien la pidio, que es a quien se le reclama")
    c.cierto("Mandar con el bote" in texto.replace("\n", " "),
             "y las observaciones")
    c.cierto("TOTAL" in texto, "con su total")
    # EN «CRC» Y NO EN «₡»: Helvetica no trae el simbolo del colon y reportlab lo dibuja
    # como un cuadro negro. Se vio en el papel, no en el codigo.
    c.cierto("CRC" in texto, "la moneda escrita con letras, que el PDF si puede dibujar")
    c.cierto("₡" not in texto, "y no el simbolo, que sale como un cuadro")

    # EL NOMBRE LARGO NO SE METE ENCIMA DE LA COLUMNA DE AL LADO. El proveedor real se
    # llama «CENTRO INTERNACIONAL DE INVERSIONES, S.A (BELCA)»: cabe en 48 caracteres y
    # NO cabe en media pagina, y se dibujaba sobre «SOLICITADO POR». Se recorta por
    # ancho medido.
    import proveeduria_pdf as _pdf
    from reportlab.pdfgen import canvas as _canvas
    lienzo = _canvas.Canvas(io.BytesIO())
    largo = "CENTRO INTERNACIONAL DE INVERSIONES, S.A (BELCA)"
    recortado = _pdf._cabe(lienzo, largo, 120, "Helvetica-Bold", 8.5)
    c.cierto(lienzo.stringWidth(recortado, "Helvetica-Bold", 8.5) <= 120,
             "lo que no cabe se recorta al ancho de verdad")
    c.cierto(recortado.endswith("…"), "y se dice que esta recortado")
    c.igual(_pdf._cabe(lienzo, "corto", 120, "Helvetica-Bold", 8.5), "corto",
            "lo que cabe no se toca")


def el_PDF_dice_cuando_el_total_esta_incompleto(c):
    """El total de una orden es lo que el lodge se compromete a pagar. Enseñarlo como si
    estuviera completo cuando falta el precio de tres renglones es la clase de cifra que
    se firma sin mirar."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_pdf as pvpdf

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B", [
        {"codigo": "ARSU", "cantidad": 1, "precio": "1000"},
        {"codigo": "SINPRE", "cantidad": 1},
    ], usuario="bodega")
    conn.close()
    _, texto = _paginas(pvpdf.generar(o, pv.cargar_config()))
    plano = " ".join(texto.split())
    # Se busca «no incluye», que SOLO esta en el renglon del total. Buscar «sin precio»
    # pasaba sola: el producto de prueba se llama «Producto sin precio» y su nombre sale
    # en la tabla. Lo destape al deshacer el renglon a mano — no caia nadie.
    c.cierto("no incluye" in plano,
             "el papel dice que el total no las incluye a todas")
    c.cierto("1 línea" in plano or "1 linea" in plano, "y cuantas quedan fuera")


def una_orden_larga_sale_entera_en_varias_paginas(c):
    """LO REPORTO EL LODGE, ordenes 1780 y 1781: «cuando se genera una orden de compra
    con muchas lineas el PDF sale cortado o omite lineas».

    La tabla se dibujaba entera en la primera hoja: con muchas lineas seguia de largo
    por debajo del borde del papel y lo que no cabia no salia, y el total y la firma
    quedaban encima de las ultimas lineas. Se arma una orden de 90 lineas —con
    descripciones largas, que ocupan dos renglones como en la hoja real— y se lee el PDF
    de verdad: cada codigo tiene que estar, dentro del papel."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_pdf as pvpdf
    import pdfplumber
    codigos = [f"LARGO{i:03d}" for i in range(90)]
    for i, cod in enumerate(codigos):
        desc = (f"Producto de prueba numero {i} con una descripcion larga que ocupa mas "
                f"de un renglon en la columna" if i % 3 == 0 else f"Producto {i}")
        conn.execute("INSERT INTO pv_producto (codigo, descripcion, unidad, departamento, "
                     "valor_unitario, origen) VALUES (?,?,?,?,?,'APP')",
                     (cod, desc, "UNIDAD", "F&B", 100000 + i))
    conn.commit()
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": cod, "cantidad": 2} for cod in codigos],
                              observaciones="Entregar todo junto", usuario="bodega")
    conn.close()
    c.igual(len(o["lineas"]), 90, "la orden tiene las 90 lineas")

    buf = pvpdf.generar(o, pv.cargar_config())
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        paginas = pdf.pages
        n = len(paginas)
        textos = [(p.extract_text() or "") for p in paginas]
        fuera = sum(1 for p in paginas for ch in p.chars
                    if ch["top"] < 0 or ch["bottom"] > p.height
                    or ch["x0"] < 0 or ch["x1"] > p.width)
        # Y DENTRO DEL MARGEN, no solo del papel: la tabla llegaba al borde mismo de la
        # hoja y al imprimir la columna TOTAL salia cortada. Lo dibujado mas a la derecha
        # —letras y lineas de la tabla— tiene que quedar antes del margen derecho.
        margen = pvpdf.MARGEN
        borde = max([ch["x1"] for p in paginas for ch in p.chars]
                    + [ln["x1"] for p in paginas for ln in p.lines]
                    + [r["x1"] for p in paginas for r in p.rects])
        ancho_hoja = paginas[0].width
    todo = "\n".join(textos)
    c.cierto(n >= 2, f"ocupa varias paginas ({n})")
    faltan = [cod for cod in codigos if cod not in todo]
    c.igual(faltan, [], "ninguna linea se pierde: estan los 90 codigos")
    c.igual(fuera, 0, "y nada queda dibujado fuera del papel")
    c.cierto(borde <= ancho_hoja - margen + 1,
             f"ni pasado el margen derecho (llega a {borde:.0f} de {ancho_hoja - margen:.0f})")
    for i, t in enumerate(textos, start=1):
        c.cierto(f"Página {i} de {n}" in t, f"la pagina {i} dice «Página {i} de {n}»")
    for t in textos[1:]:
        c.cierto(f"N.º {o['numero']} (continuación)" in t,
                 "cada hoja siguiente dice de que orden es")
        c.cierto("DESCRIPCIÓN" in t, "y repite los titulos de las columnas")
    c.cierto("TOTAL" in textos[-1] and "Autorizado por" in textos[-1],
             "el total y la firma van en la ultima hoja")
    c.cierto("Entregar todo junto" in textos[-1], "con las observaciones")
    c.igual(sum(t.count("LARGO089") for t in textos), 1,
            "la ultima linea sale una vez, no repetida al partir")

    # Y LA CORTA SIGUE EN UNA SOLA HOJA.
    conn = comun.conexion()
    corta = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                                  [{"codigo": "ARSU", "cantidad": 1}], usuario="bodega")
    conn.close()
    n1, t1 = _paginas(pvpdf.generar(corta, pv.cargar_config()))
    c.igual(n1, 1, "una orden corta sigue en una sola hoja")
    c.cierto("Página 1 de 1" in t1, "y lo dice")


def la_pantalla_tiene_el_ciclo_entero_de_la_compra(c):
    """De punta a punta por los endpoints, que es por donde entra desde la pantalla."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    conn.close()
    import main

    d = main.proveeduria_compras(user=USUARIO)
    c.cierto(d["proveedores"], "la pantalla recibe los proveedores para elegir")
    c.cierto(d["config"]["cedula_juridica"], "y los datos del lodge para el papel")

    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 5, "precio": "3200"}]}, user=USUARIO)
    doc_id = r["orden"]["id"]
    c.igual(r["orden"]["estado"], "Solicitado", "se crea solicitada")

    c.igual(main.proveeduria_marcar_pedida(doc_id, user=USUARIO)["orden"]["estado"],
            "Pendiente de Ingreso", "se marca como pedida")
    rec = main.proveeduria_recibir(doc_id, {"factura": "F-99"}, user=USUARIO)
    c.igual(rec["orden"]["estado"], "Recibido", "y se recibe")
    c.igual(rec["orden"]["factura"], "F-99", "con su factura")

    pdf = main.proveeduria_pdf_compra(doc_id, user=USUARIO)
    c.igual(pdf.media_type, "application/pdf", "el PDF se descarga")
    c.cierto(len(pdf.body) > 1000, "y no viene vacio")
    c.cierto(r["orden"]["numero"] in pdf.headers.get("content-disposition", ""),
             "con el numero en el nombre del archivo")

    ordenes = main.proveeduria_compras(user=USUARIO)["ordenes"]
    c.cierto(any(o["id"] == doc_id for o in ordenes), "sale en la lista")
    c.cierto(all("lineas" not in o for o in ordenes),
             "la lista no arrastra las lineas de cada orden")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    for pieza in ("function verComprasPv(", "function abrirNuevaCompraPv(",
                  "function darPasoPv(", "function descargarOrdenPv(",
                  "function marcarPedidaPv("):
        c.cierto(pieza in pantalla, f"la pantalla tiene {pieza}")
    c.cierto("no suma al inventario" in pantalla.lower().replace("í", "i")
             or "NO suma al inventario" in pantalla,
             "y lo dice: una orden no suma hasta recibirla")


# ---------------------------------------------------------------------------
# Fase 4: el pedido sugerido, con la ocupacion de verdad
# ---------------------------------------------------------------------------

def _llenar_el_lodge(conn, cuantas, dias=7):
    """Mete reservas que cubren `dias` ANTES y DESPUES de hoy, para mover la ocupacion.

    Hacia los dos lados a proposito: «que pedir» mira hacia adelante y «consumo» mira
    hacia atras (termina ayer, porque hoy todavia no acabo). Llenando solo el futuro, el
    consumo se calculaba con cero huespedes y dividia entre cero.
    """
    import datetime as dt
    hoy = dt.date.today()
    inicio = hoy - dt.timedelta(days=dias)
    fin = hoy + dt.timedelta(days=dias)

    def dd(d):
        return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"

    conn.execute("DELETE FROM reserva WHERE conf_no LIKE 'OCU%'")
    for i in range(cuantas):
        conn.execute(
            """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date,
                   dep_date, adl, chl, res_status)
               VALUES (?,?,?,?,?,2,0,'EN CASA')""",
            (f"OCU{i:03d}", f"{i + 1:02d}", f"Huesped {i}", dd(inicio), dd(fin)))
    conn.commit()


def _nivel(conn, codigo, depto, minimo, maximo):
    conn.execute(
        "INSERT OR REPLACE INTO pv_nivel (codigo, departamento, minimo, maximo) "
        "VALUES (?,?,?,?)", (codigo, depto, minimo, maximo))
    conn.commit()


def la_ocupacion_sale_de_UNA_funcion_para_las_dos_pantallas(c):
    """LA QUINTA VEZ QUE ESTO IBA A PASAR. La cuenta de la ocupacion vivia DENTRO del
    endpoint de Analitica, y el pedido sugerido la necesita. Copiada, la pantalla de
    Analitica diria una ocupacion y el pedido de bodega se calcularia con otra, sin que
    nada avisara — como ya paso con el muelle, la hora del Claro, la casilla NOTAS y el
    BT."""
    import datetime as dt

    import ocupacion as ocu

    conn, _, _ = _importar()
    try:
        _llenar_el_lodge(conn, 15)
        hoy = dt.date.today().isoformat()
        manana = (dt.date.today() + dt.timedelta(days=1)).isoformat()

        dias, total = ocu.por_dia(conn, hoy, manana)
        c.igual(len(dias), 2, "una fila por dia")
        c.igual(dias[0]["habitaciones"], 15, "cuenta las habitaciones ocupadas")
        c.cierto(total > 0, "y sabe cuantas se venden")
    finally:
        conn.close()

    # El endpoint de Analitica usa la MISMA funcion, no una copia.
    import main
    d = main.ocupacion(desde=hoy, hasta=manana, user=USUARIO)
    c.igual([x["habitaciones"] for x in d["dias"]],
            [x["habitaciones"] for x in dias],
            "Analitica y el modulo dicen lo mismo, porque son el mismo codigo")

    raiz = RAIZ
    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find("def ocupacion(")
    fn = servidor[i:servidor.find("\n@app.", i)]
    c.cierto("_ocu.por_dia(" in fn, "el endpoint llama a la funcion compartida")
    c.cierto("solo_las_que_se_venden" not in fn,
             "y ya no lleva su propia copia de la cuenta")


def el_cuarto_de_guias_no_sube_la_ocupacion(c):
    """Ya estaba resuelto y hay que no romperlo: con 31 ocupados sobre 30 vendibles el
    porcentaje pasaba del 100% sin que nadie hubiera vendido de mas."""
    import datetime as dt

    import ocupacion as ocu

    conn, _, _ = _importar()
    try:
        _llenar_el_lodge(conn, 3)
        hoy = dt.date.today()
        luego = hoy + dt.timedelta(days=3)

        def dd(d):
            return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"

        conn.execute(
            """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date,
                   dep_date, adl, chl, res_status)
               VALUES ('OCUG','G16','Guia', ?, ?, 1, 0, 'EN CASA')""",
            (dd(hoy), dd(luego)))
        conn.commit()

        dias, _ = ocu.por_dia(conn, hoy.isoformat(), hoy.isoformat())
        c.igual(dias[0]["habitaciones"], 3,
                "el cuarto de guias no cuenta como habitacion")
        c.igual(dias[0]["pax"], 3 * 2 + 1,
                "pero el guia SI cuenta en el pax: duerme y come")
    finally:
        conn.close()


def el_pedido_sugerido_se_mueve_con_la_ocupacion(c):
    """ES LA RAZON POR LA QUE ESTO MERECE DEJAR DE SER UNA HOJA. En la hoja la ocupacion
    es un numero escrito a mano en INVENTARIO_GENERAL!C1: el dia que nadie lo actualiza,
    el pedido sale calculado con la ocupacion de la semana pasada.

    La formula es la de la hoja (la de INV_GUIAS, la unica de las tres que mira la
    ocupacion): objetivo = minimo + (maximo - minimo) x ocupacion."""
    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        # El aceite: en F&B hay 8 y no tiene nada pedido. Minimo 5 con el lodge vacio,
        # maximo 40 lleno. (Se usa este y no el arroz porque el arroz trae 50 en camino
        # en la hoja de prueba, y entonces lo que se mide seria otra cosa.)
        _nivel(conn, "108194", "F&B", 5, 40)

        _llenar_el_lodge(conn, 0)
        vacio = pv.pedido_sugerido(conn, departamento="F&B")
        c.igual(vacio["ocupacion_pct"], 0, "lodge vacio: ocupacion cero")
        c.igual([f["sugerido"] for f in vacio["filas"] if f["codigo"] == "108194"], [],
                "con 8 en bodega y objetivo 5, no hay que pedir nada")

        _llenar_el_lodge(conn, 30)
        lleno = pv.pedido_sugerido(conn, departamento="F&B")
        c.cierto(lleno["ocupacion_pct"] > vacio["ocupacion_pct"],
                 "con el lodge lleno la ocupacion sube")
        fila = [f for f in lleno["filas"] if f["codigo"] == "108194"]
        c.igual(len(fila), 1, "y AHORA si hay que pedir aceite")
        if fila:
            c.cierto(fila[0]["objetivo"] > 5,
                     "porque el objetivo subio con la ocupacion, no por nada mas")
            c.igual(fila[0]["stock"], 8, "diciendo cuanto hay")
            c.igual((fila[0]["minimo"], fila[0]["maximo"]), (5, 40),
                    "y de que minimo y maximo sale")
    finally:
        conn.close()


def lo_que_ya_esta_pedido_no_se_vuelve_a_pedir(c):
    """LO QUE SE AÑADE A LA HOJA. Sin esto, el lunes se sugiere comprar 20, se pide, y
    el martes se vuelve a sugerir lo mismo porque todavia no ha llegado — y se compra
    dos veces."""
    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        _nivel(conn, "108194", "F&B", 5, 40)
        _llenar_el_lodge(conn, 30)

        def sugerido_de(codigo):
            return [f for f in pv.pedido_sugerido(conn, departamento="F&B")["filas"]
                    if f["codigo"] == codigo]

        antes = sugerido_de("108194")[0]
        c.cierto(antes["sugerido"] > 0, "hay algo que pedir")

        # Se pide justo eso, y queda en camino (no recibido).
        pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "108194", "cantidad": antes["sugerido"]}],
                              usuario="bodega")
        c.igual(sugerido_de("108194"), [], "ya pedido, deja de sugerirse")

        # Y si se pide la mitad, se sugiere la otra mitad.
        conn.execute("DELETE FROM pv_movimiento WHERE documento_id IN "
                     "(SELECT id FROM pv_documento WHERE origen = 'APP')")
        conn.execute("DELETE FROM pv_documento WHERE origen = 'APP'")
        conn.commit()
        mitad = max(1, antes["sugerido"] // 2)
        pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "108194", "cantidad": mitad}],
                              usuario="bodega")
        resto = sugerido_de("108194")
        c.igual(len(resto), 1, "vuelve a sugerirse lo que falta")
        if resto:
            c.igual(resto[0]["en_camino"], mitad, "se ve lo que viene en camino")
            c.igual(resto[0]["sugerido"], antes["sugerido"] - mitad,
                    "y se sugiere solo el resto")
    finally:
        conn.close()


def no_se_le_inventa_un_minimo_a_nadie(c):
    """Cuanto tiene que haber de algo lo decide quien lleva la bodega. Inventarlo seria
    decidir por el lodge; lo que se hace es DECIR cuantos quedan fuera, para que una
    lista vacia no se lea como «no hace falta pedir nada»."""
    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        # Se parte de una bodega SIN niveles: los de la hoja de prueba se quitan.
        conn.execute("DELETE FROM pv_nivel")
        conn.commit()
        _llenar_el_lodge(conn, 30)
        s = pv.pedido_sugerido(conn, departamento="F&B")
        c.igual(s["filas"], [], "sin niveles puestos no se sugiere nada")
        c.cierto(s["sin_nivel"] > 0, "pero se dice cuantos productos quedan fuera")

        _nivel(conn, "108194", "F&B", 5, 40)
        s2 = pv.pedido_sugerido(conn, departamento="F&B")
        c.cierto(s2["filas"], "al poner un nivel, ese si se sugiere")
        c.igual(s2["sin_nivel"], s["sin_nivel"] - 1, "y queda uno menos fuera")

        # UN NIVEL DE ALGO QUE NO ESTA EN EL CATALOGO se sugiere, pero no se puede
        # comprar: la orden exige ficha. Se marca para que la pantalla lo diga en vez de
        # ofrecer un boton que despues falla. Pasa en la hoja de verdad.
        _nivel(conn, "FANTASMA2", "F&B", 5, 40)
        s3 = pv.pedido_sugerido(conn, departamento="F&B")
        fila = [f for f in s3["filas"] if f["codigo"] == "FANTASMA2"]
        c.igual(len(fila), 1, "el nivel sin ficha se sugiere igual")
        if fila:
            c.igual(fila[0]["huerfano"], True, "marcado como sin ficha")
            c.igual(fila[0]["descripcion"], "FANTASMA2",
                    "y enseñando el codigo, que es lo unico que se sabe de el")
            c.igual(fila[0]["proveedor_id"], None,
                    "sin proveedor, asi que no cae en ningun grupo con boton de comprar")
        c.igual(s3["sin_ficha"], 1, "y se dice cuantos hay asi")
    finally:
        conn.close()


def los_niveles_vienen_de_la_hoja_y_son_por_bodega(c):
    """Del mismo refresco el BAR necesita 48 y el RESTAURANTE 6: el nivel es de
    (producto, bodega), no del producto.

    Y las columnas se buscan POR SU ENCABEZADO: en INV_BAR la primera columna se titula
    «50000 - Cost of Sale» y en INV_STAFF_COMEDOR dice «f». Buscandolas por posicion se
    perdian esas dos pestañas enteras — 362 de los 735 productos con nivel puesto."""
    conn, cuenta, datos = _importar()
    try:
        c.cierto(cuenta["niveles"] >= 2, "la importacion trae los niveles")
        filas = {(r[0], r[1]): (r[2], r[3]) for r in conn.execute(
            "SELECT codigo, departamento, minimo, maximo FROM pv_nivel")}
        c.igual(filas.get(("108194", "F&B")), (4.0, 12.0), "el nivel de F&B")
        c.igual(filas.get(("108194", "BAR EL BOSQUE")), (20.0, 60.0),
                "y el MISMO producto con otro nivel en la otra bodega, de la pestaña "
                "cuya primera columna tiene el encabezado mal")
        c.cierto(("SINNIVEL", "F&B") not in filas,
                 "una fila sin minimo ni maximo no es un nivel")
        # SE CUENTAN LOS QUE QUEDARON, no los que se leyeron: la misma (codigo, bodega)
        # viene repetida entre pestañas. Medido en la hoja del lodge: 1.046 filas
        # leidas, 971 niveles distintos. Decir «1.046» seria contar 75 veces lo mismo.
        c.igual(cuenta["niveles"],
                conn.execute("SELECT COUNT(*) FROM pv_nivel").fetchone()[0],
                "el recuento es el de los niveles guardados")

        # Reimportar no duplica ni acumula.
        import proveeduria_excel as pvx
        ruta = os.path.join(os.environ.get("HOTEL_DATA_DIR") or ".",
                            "hoja_de_prueba.xlsx")
        pvx.cargar(conn, pvx.leer(ruta), usuario="pruebas")
        c.igual(conn.execute("SELECT COUNT(*) FROM pv_nivel").fetchone()[0], len(filas),
                "reimportar deja los mismos niveles, no el doble")
    finally:
        conn.close()


def se_dice_a_que_proveedor_toca_pedirle_hoy(c):
    """Un proveedor que recibe pedidos los martes y entrega los miercoles no acepta uno
    el jueves. Pedirle tarde no se nota el jueves: se nota el domingo, cuando no llego.
    El dato ya estaba en su ficha y no lo miraba nadie."""
    import datetime as dt

    import proveeduria as pv

    c.igual(pv.dias_de_pedido("Martes y viernes"), [1, 4], "se leen los dos dias")
    c.igual(pv.dias_de_pedido("Miercoles"), [2], "sin tilde tambien")
    c.igual(pv.dias_de_pedido("Miércoles"), [2], "y con tilde")
    c.igual(pv.dias_de_pedido("No aplica"), [], "lo que no nombra dias no inventa ninguno")
    c.igual(pv.dias_de_pedido(None), [], "ni el vacio")

    conn, _, _ = _importar()
    try:
        conn.execute("UPDATE pv_proveedor SET dias_pedido = 'Martes y viernes'")
        conn.commit()
        martes = dt.date(2026, 11, 24)      # un martes
        jueves = dt.date(2026, 11, 26)
        c.cierto(pv.a_quien_toca_pedirle(conn, martes), "el martes si toca")
        c.igual(pv.a_quien_toca_pedirle(conn, jueves), [], "el jueves no")
    finally:
        conn.close()


def la_pantalla_lleva_del_sugerido_a_la_orden(c):
    """Una lista que hay que copiar a mano a la orden se deja de usar a la semana."""
    conn, _, _ = _importar()
    try:
        _nivel(conn, "108194", "F&B", 5, 40)
        _llenar_el_lodge(conn, 30)
    finally:
        conn.close()
    import main

    s = main.proveeduria_sugerido(departamento="F&B", user=USUARIO)
    c.cierto(s["filas"], "el endpoint sugiere")
    c.cierto(s["ocupacion_pct"] > 0, "con la ocupacion a la vista")
    c.cierto(s["desde"] and s["hasta"], "y las fechas con las que se calculo")

    # El periodo se puede cambiar: no es lo mismo pedir para una semana que para un mes.
    largo = main.proveeduria_sugerido(departamento="F&B", dias=30, user=USUARIO)
    c.cierto(largo["hasta"] > s["hasta"], "se puede pedir para mas dias")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function verSugeridoPv(" in pantalla, "la pantalla tiene «Qué pedir»")
    c.cierto("function generarOrdenesPv(" in pantalla,
             "y lleva de la sugerencia a las ordenes sin copiar nada a mano")
    i = pantalla.find("function pintarSugeridoPv(")
    fn = pantalla[i:pantalla.find("\n// DE LA SUGERENCIA A LAS ÓRDENES", i)]
    c.cierto("ocupacion_pct" in fn, "enseña con que ocupacion se calculo")
    c.cierto("s.desde" in fn and "s.hasta" in fn, "y para que fechas")
    c.cierto("sin_nivel" in fn, "y cuantos productos quedan fuera por no tener minimo")


# ---------------------------------------------------------------------------
# Fase 5: el consumo, enlazado con la operacion
# ---------------------------------------------------------------------------

def _salida_el_dia(conn, dia, codigo, cantidad, depto="F&B", tipo="ORDEN INTERNA"):
    """Una salida de bodega CON FECHA, que es lo que el consumo mira."""
    import proveeduria as pv
    doc, _ = pv.registrar(conn, tipo, depto, [{"codigo": codigo, "cantidad": cantidad}],
                          fecha=dia.isoformat(), usuario="bodega")
    return doc


def el_consumo_se_mide_POR_PERSONA_y_no_en_total(c):
    """LA CIFRA QUE IMPORTA NO ES EL TOTAL. Una semana llena gasta mas que una vacia y
    eso no dice nada; lo que dice algo es que el costo por huesped-noche suba con la
    misma ocupacion.

    Esa pregunta no se podia hacer en la hoja: habria que cruzar a mano el historial con
    una ocupacion que esta escrita en otra celda y que nadie actualiza."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        ayer = dt.date.today() - dt.timedelta(days=1)
        _llenar_el_lodge(conn, 10, dias=10)
        # El aceite vale 5279 colones. Salen 4.
        _salida_el_dia(conn, ayer, "108194", 4)

        d = pv.consumo(conn, dias=3)
        c.cierto(d["pax_noche"] > 0, "sabe cuanta gente hubo")
        c.igual(d["costo"], 527900 * 4, "valora lo que salio con el precio del catalogo")
        c.igual(d["costo_por_pax"], int(round(d["costo"] / d["pax_noche"])),
                "y lo divide entre los huesped-noche")

        # CON EL DOBLE DE GENTE Y EL MISMO GASTO, el costo por persona BAJA. Es lo que
        # el total no puede decir.
        por_pax_antes = d["costo_por_pax"]
        _llenar_el_lodge(conn, 20, dias=10)
        d2 = pv.consumo(conn, dias=3)
        c.igual(d2["costo"], d["costo"], "el total es el mismo")
        c.cierto(d2["costo_por_pax"] < por_pax_antes,
                 "pero el costo por persona baja, que es lo que se compara")
    finally:
        conn.close()


def el_ajuste_de_inventario_no_es_consumo(c):
    """UN AJUSTE ES UNA CORRECCION DE CONTEO: aparece una caja olvidada, o faltaba
    registrar una compra. Meterlo en el consumo le echa a la cocina la culpa de un error
    de inventario.

    Pero tampoco se esconde: un periodo con muchos ajustes dice que el inventario no
    esta cuadrando, y eso tambien hay que verlo."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        ayer = dt.date.today() - dt.timedelta(days=1)
        _llenar_el_lodge(conn, 10, dias=10)
        _salida_el_dia(conn, ayer, "108194", 2)
        solo_salida = pv.consumo(conn, dias=3)

        # Un ajuste hacia abajo: habia 6 y se cuentan 1.
        pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                     [{"codigo": "108194", "contado": 1}],
                     fecha=ayer.isoformat(), usuario="bodega")
        con_ajuste = pv.consumo(conn, dias=3)

        c.igual(con_ajuste["costo"], solo_salida["costo"],
                "el ajuste NO sube el consumo")
        c.cierto(con_ajuste["ajustes_costo"] > 0,
                 "pero se enseña aparte, para que no desaparezca")
    finally:
        conn.close()


def la_merma_se_cuenta_aparte_del_consumo(c):
    """Tirar producto es gasto, pero no es lo mismo que haberlo servido. Juntarlos
    esconde justo lo que hay que mirar."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        ayer = dt.date.today() - dt.timedelta(days=1)
        _llenar_el_lodge(conn, 10, dias=10)
        _salida_el_dia(conn, ayer, "108194", 2)
        _salida_el_dia(conn, ayer, "108194", 1, tipo="MERMA")

        d = pv.consumo(conn, dias=3)
        c.igual(d["costo"], 527900 * 2, "el consumo es solo lo que salio para servir")
        c.igual(d["merma"], 527900 * 1, "y la merma va en su propia cifra")
        fnb = [b for b in d["bodegas"] if b["departamento"] == "F&B"][0]
        c.igual(fnb["merma_costo"], 527900, "tambien por bodega")
    finally:
        conn.close()


def cada_bodega_se_divide_entre_lo_que_le_toca(c):
    """La cocina se divide entre huespedes; housekeeping entre habitaciones. Y el
    comedor del STAFF no se divide entre nada: se reparte entre el personal, y cuanta
    gente trabaja ese dia no esta en este sistema.

    Inventar que se divide entre los huespedes daria un numero que parece bueno y no
    significa nada — el comedor del staff no come mas porque el hotel este lleno."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        ayer = dt.date.today() - dt.timedelta(days=1)
        _llenar_el_lodge(conn, 10, dias=10)
        # Se le da ficha a un producto en cada bodega para poder sacarlo.
        conn.execute("UPDATE pv_producto SET departamento = 'HOUSEKEEPING' "
                     "WHERE codigo = 'SINPRE'")
        conn.execute("UPDATE pv_producto SET valor_unitario = 100000 "
                     "WHERE codigo = 'SINPRE'")
        conn.commit()
        _salida_el_dia(conn, ayer, "108194", 2, depto="F&B")
        _salida_el_dia(conn, ayer, "SINPRE", 2, depto="HOUSEKEEPING")
        _salida_el_dia(conn, ayer, "ARSU", 2, depto="STAFF COMEDOR")

        d = pv.consumo(conn, dias=3)
        por_depto = {b["departamento"]: b for b in d["bodegas"]}
        c.igual(por_depto["F&B"]["base"], "pax", "la cocina se divide entre huespedes")
        c.igual(por_depto["HOUSEKEEPING"]["base"], "habitacion",
                "housekeeping entre habitaciones")
        c.igual(por_depto["STAFF COMEDOR"]["base"], None,
                "y el comedor del staff entre nada")
        c.igual(por_depto["STAFF COMEDOR"]["por_unidad"], None,
                "asi que no se le inventa una cifra por persona")
        c.cierto(por_depto["F&B"]["por_unidad"] > 0, "las otras si la tienen")
        c.cierto(por_depto["HOUSEKEEPING"]["por_unidad"] > 0, "")
        c.cierto(por_depto["HOUSEKEEPING"]["cuantos"] != por_depto["F&B"]["cuantos"],
                 "y cada una con su propio denominador, no el mismo")
    finally:
        conn.close()


def el_consumo_se_compara_con_el_periodo_anterior(c):
    """Un numero suelto no se puede juzgar. Lo que hace util la cifra es «subio un 40%
    por huesped contra los siete dias anteriores»."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        hoy = dt.date.today()
        _llenar_el_lodge(conn, 10, dias=20)
        # Mismo gasto en los dos periodos de 3 dias: la variacion tiene que ser 0.
        _salida_el_dia(conn, hoy - dt.timedelta(days=1), "108194", 3)
        _salida_el_dia(conn, hoy - dt.timedelta(days=5), "108194", 3)
        igual = pv.consumo(conn, dias=3)
        c.igual(igual["anterior"]["desde"],
                (dt.date.fromisoformat(igual["desde"]) - dt.timedelta(days=3)).isoformat(),
                "el periodo anterior es igual de largo y pegado al de ahora")
        c.igual(igual["variacion_pct"], 0, "mismo gasto por persona: 0%")

        # Se duplica el gasto del periodo de ahora.
        _salida_el_dia(conn, hoy - dt.timedelta(days=1), "108194", 3)
        doble = pv.consumo(conn, dias=3)
        c.igual(doble["variacion_pct"], 100, "el doble por persona: +100%")
    finally:
        conn.close()


def el_consumo_del_dia_de_hoy_no_entra(c):
    """Hoy todavia no termino. Metiendolo, la cifra de la mañana pareceria siempre
    buenisima y la de la noche siempre mala, sin que nada hubiera cambiado."""
    import datetime as dt

    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        hoy = dt.date.today()
        _llenar_el_lodge(conn, 10, dias=10)
        _salida_el_dia(conn, hoy, "108194", 9)       # hoy: no cuenta
        d = pv.consumo(conn, dias=3)
        c.igual(d["hasta"], (hoy - dt.timedelta(days=1)).isoformat(),
                "el periodo termina ayer")
        c.igual(d["costo"], 0, "lo de hoy todavia no cuenta")
    finally:
        conn.close()


def la_pantalla_de_consumo_dice_con_que_lo_calculo(c):
    """Una cifra de bodega que no dice de donde sale no se usa para decidir: se mira una
    vez y se deja de mirar."""
    conn, _, _ = _importar()
    conn.close()
    import main

    d = main.proveeduria_consumo(user=USUARIO)
    for clave in ("desde", "hasta", "pax_noche", "habitacion_noche", "costo",
                  "merma", "ajustes_costo", "anterior", "variacion_pct"):
        c.cierto(clave in d, f"el endpoint devuelve «{clave}»")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function verConsumoPv(" in pantalla, "la pantalla tiene «Consumo»")
    i = pantalla.find("function pintarConsumoPv(")
    fn = pantalla[i:pantalla.find("\n// ---------- Qué pedir", i)]
    c.cierto("costo_por_pax" in fn, "enseña el costo por huesped-noche")
    c.cierto("variacion_pct" in fn, "y como va contra el periodo anterior")
    c.cierto("pax_noche" in fn and "habitacion_noche" in fn,
             "diciendo entre cuanta gente lo dividio")
    c.cierto("ajustes_costo" in fn, "los ajustes se enseñan aparte")
    c.cierto("precio del catálogo" in fn,
             "y se dice con que precio esta valorado todo")


# ---------------------------------------------------------------------------
# Los niveles puestos a mano, y la lista para trabajar fuera
# ---------------------------------------------------------------------------

def el_minimo_se_puede_poner_desde_la_pantalla(c):
    """LA HOJA NO LOS TIENE TODOS: de las once bodegas del lodge, solo cuatro traen
    niveles. Sin ellos el pedido sugerido no puede decir nada de las otras seis, y hasta
    ahora la unica forma de ponerlos era editar el Excel y reimportar."""
    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        conn.execute("DELETE FROM pv_nivel")
        conn.commit()
        _llenar_el_lodge(conn, 30)
        c.igual(pv.pedido_sugerido(conn, departamento="F&B")["filas"], [],
                "sin niveles no hay nada que sugerir")

        pv.guardar_nivel(conn, "108194", "F&B", 5, 40, usuario="bodega")
        s = pv.pedido_sugerido(conn, departamento="F&B")
        c.cierto([f for f in s["filas"] if f["codigo"] == "108194"],
                 "puesto desde la pantalla, el pedido ya lo sugiere")

        guardado = conn.execute(
            "SELECT minimo, maximo, origen, actualizado_por FROM pv_nivel "
            "WHERE codigo = '108194' AND departamento = 'F&B'").fetchone()
        c.igual((guardado["minimo"], guardado["maximo"]), (5.0, 40.0), "con sus numeros")
        c.igual(guardado["origen"], "APP", "marcado como puesto aqui")
        c.igual(guardado["actualizado_por"], "bodega", "y por quien")

        # LOS DOS VACIOS BORRAN EL NIVEL: «sin nivel» y «nivel cero» no son lo mismo. Con
        # un cero, el pedido diria que de ese producto no hace falta tener nada.
        c.igual(pv.guardar_nivel(conn, "108194", "F&B", "", "", usuario="bodega"), None,
                "los dos vacios borran el nivel")
        c.igual(conn.execute(
            "SELECT COUNT(*) FROM pv_nivel WHERE codigo = '108194'").fetchone()[0], 0,
            "y no queda un cero en su lugar")
    finally:
        conn.close()


def el_maximo_no_puede_ser_menor_que_el_minimo(c):
    """El objetivo interpola entre los dos. Al reves, el pedido BAJA cuanto mas lleno
    este el lodge — lo contrario de lo que nadie espera, y sin ningun error."""
    import proveeduria as pv

    conn, _, _ = _importar()
    try:
        for mn, mx, pedazo in ((10, 5, "menor que el mínimo"),
                               (-1, 5, "negativos"),
                               ("mucho", 5, "números")):
            try:
                pv.guardar_nivel(conn, "108194", "F&B", mn, mx, usuario="bodega")
                c.cierto(False, f"tenia que rechazar {mn}/{mx}")
            except ValueError as e:
                c.cierto(pedazo in str(e), f"y decir por que ({pedazo})")
        try:
            pv.guardar_nivel(conn, "NOEXISTE", "F&B", 1, 2, usuario="bodega")
            c.cierto(False, "un codigo que no esta en el catalogo tenia que rechazarse")
        except ValueError as e:
            c.cierto("catálogo" in str(e), "y se dice por que")
        # Iguales SI se puede: hay productos de los que siempre se tiene la misma
        # cantidad, llene o vacio. En la hoja del lodge los hay.
        c.cierto(pv.guardar_nivel(conn, "108194", "F&B", 6, 6, usuario="bodega"),
                 "minimo y maximo iguales se aceptan")
    finally:
        conn.close()


def reimportar_la_hoja_no_borra_los_niveles_puestos_a_mano(c):
    """EL MISMO FALLO QUE YA ESTABA ARREGLADO PARA LOS MOVIMIENTOS, y que estaba otra vez
    aqui: la importacion borraba pv_nivel ENTERA. Seis bodegas no tienen ningun nivel en
    la hoja, asi que son justo las que se ponen a mano — y las que lo perderian la
    siguiente vez que alguien importara «para actualizar»."""
    import proveeduria as pv
    import proveeduria_excel as pvx

    conn, _, _ = _importar()
    try:
        # Uno en una bodega que la hoja no trae, y otro PISANDO uno que si trae.
        pv.guardar_nivel(conn, "108194", "RECEPCION", 3, 9, usuario="bodega")
        pv.guardar_nivel(conn, "108194", "F&B", 99, 199, usuario="bodega")

        ruta = os.path.join(os.environ.get("HOTEL_DATA_DIR") or ".",
                            "hoja_de_prueba.xlsx")
        pvx.cargar(conn, pvx.leer(ruta), usuario="pruebas")

        puestos = {(r[0], r[1]): (r[2], r[3], r[4]) for r in conn.execute(
            "SELECT codigo, departamento, minimo, maximo, origen FROM pv_nivel")}
        c.igual(puestos.get(("108194", "RECEPCION")), (3.0, 9.0, "APP"),
                "el de la bodega que la hoja no trae SOBREVIVE")
        c.igual(puestos.get(("108194", "F&B")), (99.0, 199.0, "APP"),
                "y el puesto a mano manda sobre el de la hoja, que no sabe del cambio")
        c.cierto(puestos.get(("111180", "BAR EL BOSQUE")),
                 "los de la hoja se recargan igual")
    finally:
        conn.close()


def la_lista_de_lo_que_hay_que_revisar_se_puede_bajar(c):
    """NO LO ARREGLA EL SISTEMA: cual de los dos productos con el mismo codigo vale, o si
    un stock negativo es una compra sin registrar, lo decide proveeduria. Y eso se
    trabaja en una lista, tachando, al lado de la bodega. Dejarlo solo en pantalla es
    pedirle a alguien que lo copie a mano, y entonces no se hace."""
    import proveeduria as pv
    import proveeduria_excel as pvx

    conn, _, _ = _importar()
    try:
        rev = pv.revisiones(conn)
        buf = pvx.excel_de_revisiones(rev)
    finally:
        conn.close()

    celdas = _celdas_excel(buf)
    texto = " | ".join(celdas)
    c.cierto("Stock negativo" in texto or "111180" in texto,
             "lleva los stocks negativos")
    c.cierto("FANTASMA" in texto, "y los movimientos sin ficha")
    c.cierto("SINPRE" in texto, "y los productos sin precio")
    # CADA PROBLEMA EN SU PESTAÑA: son tres trabajos distintos y los hace gente distinta.
    from openpyxl import load_workbook
    buf.seek(0)
    wb = load_workbook(buf)
    c.igual(len(wb.sheetnames), 3, "una pestaña por problema")
    for ws in wb:
        c.cierto(len(str(ws["A1"].value or "")) > 30,
                 f"«{ws.title}» explica arriba que hay que hacer con esa lista")

    import main
    r = main.proveeduria_revisiones_excel(user=USUARIO)
    c.cierto("spreadsheetml" in r.media_type, "se descarga como Excel")
    c.cierto("por_revisar" in r.headers.get("content-disposition", ""),
             "con un nombre que dice lo que es")


def la_pantalla_deja_poner_el_nivel_donde_se_mira_el_stock(c):
    """En otra pantalla no se pondrian nunca. Se mira «cuanto hay» y se piensa «y cuanto
    deberia haber»: es el mismo momento."""
    conn, _, _ = _importar()
    conn.close()
    import main

    d = main.proveeduria_existencias(departamento="F&B", user=USUARIO)
    c.cierto(all("minimo" in f for f in d["filas"]),
             "pidiendo una bodega, cada fila trae su minimo")
    c.cierto(all("maximo" in f for f in d["filas"]), "y su maximo")
    general = main.proveeduria_existencias(user=USUARIO)
    c.cierto(all("minimo" not in f for f in general["filas"]),
             "en el general no, porque el nivel es de una bodega y no del producto")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function guardarNivelPv(" in pantalla, "la pantalla guarda el nivel")
    c.cierto("function descargarRevisionesPv(" in pantalla,
             "y deja bajar la lista de lo que hay que revisar")
    i = pantalla.find("async function guardarNivelPv(")
    fn = pantalla[i:pantalla.find("\nasync function descargarRevisionesPv(", i)]
    # SE GUARDA SIN REDIBUJAR: poner niveles es teclear veinte numeros seguidos.
    c.cierto("loadProveeduria(" not in fn,
             "sin recargar la pantalla entre un numero y el siguiente")
    c.cierto("campo.value" in fn,
             "y si el servidor dice que no, el campo vuelve a lo que habia")


def el_boton_no_le_aparece_a_nadie_hasta_que_se_enciende(c):
    """LO PIDIO EL LODGE: «que sea un boton aparte, que mientras trabajemos en el la app
    pueda seguir funcionando de forma normal».

    Un permiso nuevo metido en PANTALLAS le sale de golpe a todo el que no tenga permisos
    propios, porque los roles dan «todo». Que a los catorce usuarios les aparezca una
    pantalla a medio hacer es justo lo contrario de lo que se pidio."""
    import auth

    claves = {k for k, _ in auth.PANTALLAS}
    c.cierto("proveeduria" in claves, "el permiso existe")
    c.cierto("proveeduria" in auth.NO_AUTOMATICAS, "y NO se reparte solo")
    for rol in ("recepcion", "gerencia", "staff"):
        c.cierto("proveeduria" not in auth.POR_ROL[rol],
                 f"el rol «{rol}» no lo recibe automaticamente")
    for perfil in ("Recepción", "Gerencia", "Solo lectura"):
        c.cierto("proveeduria" not in auth.PERFILES[perfil],
                 f"el perfil «{perfil}» tampoco")
    # Pero SE PUEDE encender, que es el punto: hay un perfil para quien lleva la bodega.
    c.igual(auth.PERFILES["Proveeduría"]["proveeduria"], "escribir",
            "y existe el perfil de Proveeduria para darselo a quien corresponde")
    # Y el permiso se limpia como cualquier otro, o no se podria guardar.
    c.igual(auth.limpiar_permisos({"proveeduria": "escribir"}),
            {"proveeduria": "escribir"}, "el permiso se puede guardar")


def al_arrancar_se_le_enciende_SOLO_a_quien_administra(c):
    """LO PIDIO EL LODGE: «haz que el boton solo me aparezca a mi como admin y luego
    otorgo permisos al resto».

    QUIEN ES ADMIN NO SE ADIVINA POR EL ROL: se mira quien puede administrar usuarios,
    que es la definicion que ya usa el resto del sistema y la unica que no depende de
    como se llame el rol en cada instalacion.

    Y NO BASTABA CON PONERLO EN POR_ROL: los usuarios de la base YA tienen su rejilla
    guardada, asi que POR_ROL no se mira. Sin esta migracion el boton no le aparece a
    nadie — que es justo lo contrario de lo que se pidio."""
    import json

    import init_db

    import contextlib
    import io

    import auth

    conn = comun.base_limpia()
    try:
        # Las cuentas iniciales NO las crea init_db: las siembra auth al arrancar el
        # servidor. En una base recien hecha no hay ninguna, asi que se siembran aqui.
        with contextlib.redirect_stdout(io.StringIO()):
            auth.seed_default_users(conn)
        # Se parte de las cuentas que el arranque ya creo y se les deja la rejilla como
        # la tiene el lodge: 'usuarios: escribir' solo para quien administra. No se
        # insertan usuarios a mano, para no depender de las columnas de esa tabla.
        def rejilla_de(nombre, administra):
            r = {"dashboard": "ver"}
            if administra:
                r["usuarios"] = "escribir"
            conn.execute("UPDATE usuario SET permisos_json = ? WHERE username = ?",
                         (json.dumps(r), nombre))

        rejilla_de("gerencia", True)
        rejilla_de("recepcion", True)
        rejilla_de("staff", False)
        conn.execute("DELETE FROM sistema_meta WHERE clave = 'proveeduria_repartida'")
        conn.commit()

        c.igual(init_db._proveeduria_para_quien_administra(conn), 2,
                "se le enciende a los dos que administran")

        def tiene(nombre):
            fila = conn.execute(
                "SELECT permisos_json FROM usuario WHERE username = ?",
                (nombre,)).fetchone()
            return json.loads(fila[0]).get("proveeduria")

        c.igual(tiene("gerencia"), "escribir", "quien administra la ve, y puede escribir")
        c.igual(tiene("recepcion"), "escribir", "el otro administrador tambien")
        c.igual(tiene("staff"), None, "quien NO administra no la recibe")

        # CORRE UNA SOLA VEZ. Sin la marca, el dia que alguien le QUITE Proveeduria a un
        # administrador el siguiente arranque se la devolveria.
        rejilla_de("recepcion", True)
        conn.commit()
        c.igual(init_db._proveeduria_para_quien_administra(conn), 0,
                "la segunda vez no toca a nadie")
        c.igual(tiene("recepcion"), None,
                "lo que un administrador quita NO vuelve en el siguiente arranque")
    finally:
        conn.close()


def la_pantalla_pide_las_dos_vistas_y_enseña_lo_que_hay_que_revisar(c):
    """La pantalla es UNA con selector de bodega, no quince. Y las revisiones viajan con
    las existencias: son cifras que estan mal, y quien las enseña tiene que poder decirlo
    en el mismo sitio donde las enseña."""
    conn, _, _ = _importar()
    conn.close()
    import main

    d = main.proveeduria_existencias(user=USUARIO)
    c.cierto(d["filas"], "el general trae filas")
    c.igual(d["departamento"], "", "y se sabe que es el general")
    c.cierto("F&B" in d["departamentos"] and "BAR EL BOSQUE" in d["departamentos"],
             "con la lista de bodegas para los botones")
    c.cierto(d["revisiones"]["negativos"], "y lo que hay que revisar, en la misma puerta")
    c.cierto(d["resumen"]["productos"] > 0, "con su resumen")

    solo_bar = main.proveeduria_existencias(departamento="BAR EL BOSQUE", user=USUARIO)
    c.igual(solo_bar["departamento"], "BAR EL BOSQUE", "y se puede pedir una bodega")
    c.cierto(all(f["departamento"] == "BAR EL BOSQUE" for f in solo_bar["filas"]),
             "que trae solo lo suyo")

    buscado = main.proveeduria_existencias(q="aceite", user=USUARIO)
    c.cierto(buscado["filas"] and all("ACEITE" in f["descripcion"].upper()
                                      for f in buscado["filas"]),
             "el buscador filtra por nombre")

    raiz = RAIZ
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function loadProveeduria(" in pantalla, "la pantalla existe")
    c.cierto("irAPantalla(15)" in pantalla, "con su boton en el menu")
    c.cierto("verRevisionesProveeduria(" in pantalla,
             "y la lista de lo que hay que revisar")
    c.cierto("sin precio" in pantalla,
             "la inversion dice cuando un producto no tiene precio")

    # LOS BOTONES, ORDENADOS. El lodge lo reporto: «es muy confuso». Eran nueve botones
    # iguales en una fila haciendo DOS cosas distintas -- tres abrian un formulario para
    # escribir en la bodega y cinco cambiaban la vista del panel de abajo, sin marcar
    # cual estaba abierta, mientras la fila de bodegas de tres centimetros mas abajo SI
    # la marcaba. La misma pantalla con dos criterios.
    pintar = pantalla[pantalla.find("function pintarProveeduria("):
                      pantalla.find("function verVistaPv(")]
    c.cierto("function verVistaPv(" in pantalla, "hay UNA vista a la vez, y se sabe cual")
    c.cierto('window._pvVista === clave ? " btn-primary"' in pintar,
             "la pestaña abierta se marca, igual que la bodega elegida")
    c.cierto('window._pvVista !== "existencias" ? ""' in pintar,
             "y las existencias son una pestaña mas: se esconden si hay otra abierta")
    # Las tres que ESCRIBEN siguen juntas arriba; las que MIRAN, abajo y aparte.
    i_acciones = pintar.find("abrirMovimientoPv('MERMA')")
    i_pestanas = pintar.find("verVistaPv('${clave}')")
    c.cierto(0 < i_acciones < i_pestanas,
             "lo que escribe va arriba y lo que se mira, despues")
    # Y el numero en la pestaña: un boton con cifra se mira, uno sin cifra se ignora.
    c.cierto('(d.compras || {}).esperando' in pintar,
             "«Ordenes de compra» dice cuantas esperan mercaderia")
    c.cierto('(d.compras || {}).reclamos' in pintar,
             "y «Que reclamar», cuantas hay")
    # LA CIFRA LA CALCULA EL SERVIDOR, y eso se comprueba aparte: que la pantalla LEA el
    # campo no dice nada si el campo viene siempre en cero. Lo destapo la vuelta atras.
    import main
    import proveeduria as pv
    conn2 = comun.conexion()
    esperadas = pv.cuantas_ordenes(conn2, pendientes=True)
    conn2.close()
    c.cierto(esperadas > 0, "la base de prueba tiene ordenes esperando mercaderia")
    c.igual(main.proveeduria_existencias(user=USUARIO)["compras"]["esperando"],
            esperadas, "y el servidor manda ESA cifra, no un cero")

    # LA BODEGA, EN UN SELECTOR. Once bodegas mas el general ocupaban dos lineas de
    # botones: mas sitio que la tabla en un telefono.
    c.cierto('<select id="pv-depto"' in pintar, "la bodega se elige en un selector")
    c.cierto('onchange="loadProveeduria(this.value)"' in pintar,
             "y al cambiarla se recarga esa bodega")
    c.cierto('window._pvDepto === x ? " selected"' in pintar,
             "con la elegida marcada, que es lo que hacian los botones")
    c.cierto("loadProveeduria('')\">General</button>" not in pintar,
             "y ya no quedan trece botones de bodega")
    # Importar REEMPLAZA el inventario entero: no puede pesar lo mismo que el boton que
    # se usa veinte veces al dia.
    i_importar = pintar.find("abrirImportarProveeduria()")
    c.cierto(i_importar > i_pestanas,
             "«Importar la hoja» sale de la fila de arriba y queda al pie")


# ---------------------------------------------------------------------------
# Fase 6: recibir la orden del proveedor, y la lista por fecha
# ---------------------------------------------------------------------------

def _orden_de_la_hoja(conn, codigo="MIXTO"):
    """El id de una orden de compra de las que trajo la importacion."""
    return conn.execute(
        """SELECT d.id FROM pv_documento d JOIN pv_movimiento m ON m.documento_id = d.id
            WHERE d.tipo = 'ORDEN DE COMPRA' AND d.origen = 'HOJA' AND m.codigo = ?
            LIMIT 1""", (codigo,)).fetchone()[0]


def una_orden_de_la_hoja_se_recibe_desde_la_app(c):
    """ERA UN BOTON PUESTO Y MUERTO. Las 493 ordenes de compra del lodge vinieron de la
    hoja --no hay ni una nacida en la aplicacion-- y 73 esperan mercaderia, la mas vieja
    de agosto. Recibir solo las de la aplicacion dejaba fuera el 100% de lo que hay que
    recibir: el boton estaba en la pantalla y contestaba «se recibe en la hoja», o sea,
    seguir abriendo el Excel para lo unico que se hace a diario con una orden."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc = _orden_de_la_hoja(conn)
    o = pv.orden(conn, doc)
    c.igual(o["origen"], "HOJA", "la orden viene de la hoja")
    c.igual(o["estado"], "Recibida a medias", "y le falta una linea por llegar")
    antes = _stock(pv.existencias(conn, departamento="F&B"))["MIXTO"]

    pendiente = [l for l in o["lineas"] if l["estado"] != "Recibido"][0]
    o2, _ = pv.recibir(conn, doc, lineas_ids=[pendiente["id"]], usuario="bodega")
    c.igual(o2["estado"], "Recibido", "se recibe desde aqui")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["MIXTO"], antes + 7,
            "y la mercaderia entra de verdad a la bodega")

    linea = [l for l in o2["lineas"] if l["id"] == pendiente["id"]][0]
    c.igual(linea["recibido_por"], "bodega", "queda escrito quien la recibio")
    # La fecha de recibido no existe en ningun otro sitio: la hoja guarda la de la orden
    # y nada mas, asi que cuanto tarda un proveedor en entregar no se puede saber.
    c.cierto(linea["recibido_en"], "y cuando")
    conn.close()


def reimportar_la_hoja_no_borra_lo_recibido_aqui(c):
    """LA MISMA TRAMPA QUE YA TENIAN LOS MOVIMIENTOS Y LOS NIVELES, por tercera vez. La
    hoja no sabe de un recibo hecho aqui --se marco despues de exportarla--, asi que al
    recargarla la linea volveria a estar «en camino»: la mercaderia que ESTA en la bodega
    desaparece del inventario y nadie lo ve hasta que alguien mire esa existencia y le
    parezca baja."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    doc = _orden_de_la_hoja(conn)
    pendiente = [l for l in pv.orden(conn, doc)["lineas"]
                 if l["estado"] != "Recibido"][0]
    pv.recibir(conn, doc, lineas_ids=[pendiente["id"]], usuario="bodega")
    con_mercaderia = _stock(pv.existencias(conn, departamento="F&B"))["MIXTO"]

    carpeta = os.environ.get("HOTEL_DATA_DIR") or "."
    datos = pvx.leer(os.path.join(carpeta, "hoja_de_prueba.xlsx"))
    cuenta = pvx.cargar(conn, datos, usuario="pruebas")

    c.igual(cuenta["recibos_previos"], 1, "se vio el recibo ANTES de borrar")
    c.igual(cuenta["recibos_conservados"], 1, "y se volvio a poner")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["MIXTO"], con_mercaderia,
            "la mercaderia recibida aqui sigue en la bodega")

    o = pv.orden(conn, _orden_de_la_hoja(conn))
    c.igual(o["estado"], "Recibido", "y la orden sigue recibida entera")
    # LA LINEA BUENA, no la primera. Las dos lineas son del mismo producto y la misma
    # bodega: marcando la primera se marcaria la que la hoja YA daba por recibida y la
    # otra volveria a estar en camino, con el stock a medias y sin que nada lo diga.
    marcadas = [l for l in o["lineas"] if l["recibido_en"]]
    c.igual(len(marcadas), 1, "se marco una sola linea")
    c.igual(marcadas[0]["cantidad"], 7, "y es la que estaba esperando, no la otra")
    conn.close()


def la_mercaderia_entra_a_la_bodega_de_la_linea(c):
    """AL DEPARTAMENTO QUE CORRESPONDE. La orden tiene una bodega en la cabecera, pero la
    linea puede traer otra --27 asi en la hoja del lodge-- o no traer ninguna --19--.
    Recibiendo todo contra la cabecera, el jabon que pidio housekeeping aparece en el
    restaurante: el inventario cuadra en total y esta mal en las dos bodegas, que es el
    error que solo se descubre cuando alguien baja a buscar algo y no esta."""
    conn, _, _ = _importar()
    import proveeduria as pv

    # Una orden como las que trae la hoja: cabecera F&B y tres lineas distintas.
    doc = conn.execute(
        "INSERT INTO pv_documento (numero, tipo, fecha, departamento, origen) "
        "VALUES ('900', 'ORDEN DE COMPRA', ?, 'F&B', 'HOJA')",
        (HOY.isoformat(),)).lastrowid
    for codigo, cantidad, depto in (("ARSU", 2, "F&B"),
                                    ("108194", 3, "BAR EL BOSQUE"),
                                    ("KALE", 4, None)):
        conn.execute(
            """INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad,
                   signo, estado, departamento)
               VALUES (?,?,?,?,1,'Pendiente de Ingreso',?)""",
            (doc, codigo, codigo, cantidad, depto))
    conn.commit()

    destinos = {l["codigo"]: l["destino"] for l in pv.orden(conn, doc)["lineas"]}
    c.igual(destinos["108194"], "BAR EL BOSQUE", "la bodega de la linea manda")
    c.igual(destinos["KALE"], "F&B", "y sin bodega en la linea, la de la orden")

    antes_fb = _stock(pv.existencias(conn, departamento="F&B"))
    antes_bar = _stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))
    pv.recibir(conn, doc, usuario="bodega")
    ahora_fb = _stock(pv.existencias(conn, departamento="F&B"))
    ahora_bar = _stock(pv.existencias(conn, departamento="BAR EL BOSQUE"))

    c.igual(ahora_bar["108194"], antes_bar["108194"] + 3, "el aceite entra AL BAR")
    c.igual(ahora_fb["108194"], antes_fb["108194"], "y no al restaurante")
    c.igual(ahora_fb["ARSU"], antes_fb["ARSU"] + 2, "lo del restaurante, al restaurante")
    c.igual(ahora_fb["KALE"], antes_fb["KALE"] + 4,
            "y lo que no decia bodega, a la de la orden")
    conn.close()


def una_linea_sin_bodega_ninguna_no_se_recibe(c):
    """Un ingreso sin departamento no entra en ninguna bodega: quedaria «recibido» y no
    aparecria en ningun inventario, asi que la mercaderia estaria dada por llegada y no se
    podria encontrar. Mejor negarse y decir por que."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc = conn.execute(
        "INSERT INTO pv_documento (numero, tipo, fecha, departamento, origen) "
        "VALUES ('901', 'ORDEN DE COMPRA', ?, NULL, 'HOJA')",
        (HOY.isoformat(),)).lastrowid
    conn.execute(
        """INSERT INTO pv_movimiento (documento_id, codigo, descripcion, cantidad,
               signo, estado, departamento)
           VALUES (?, 'ARSU', 'Arroz', 5, 1, 'Pendiente de Ingreso', NULL)""", (doc,))
    conn.commit()

    try:
        pv.recibir(conn, doc, usuario="bodega")
        c.cierto(False, "tenia que negarse a recibir sin bodega")
    except ValueError as e:
        c.cierto("bodega" in str(e), "y decir que no se sabe a que bodega entra")
    c.igual(pv.orden(conn, doc)["estado"], "Pendiente de Ingreso",
            "la orden se queda como estaba")
    conn.close()


def las_ordenes_se_piden_por_fecha_y_por_lo_que_falta(c):
    """CON 493 ORDENES LA LISTA NO SE LEE. Y la que habia se cortaba en las 60 ultimas sin
    decirlo: de las 73 que esperan mercaderia, 27 no cabian --y son justo las viejas, las
    que hay que perseguir--.

    Las dos preguntas son distintas y las dos se hacen a diario: «que pedi hoy» y «que
    estoy esperando». La segunda no se puede contestar con un filtro de fecha, porque una
    orden se pide un dia y llega otro."""
    conn, _, _ = _importar()
    import proveeduria as pv
    prov = _proveedor(conn)
    ayer = (HOY - datetime.timedelta(days=1)).isoformat()

    vieja = pv.crear_orden_compra(conn, prov, "F&B",
                                  [{"codigo": "ARSU", "cantidad": 1}],
                                  fecha=ayer, usuario="bodega")
    de_hoy = pv.crear_orden_compra(conn, prov, "F&B",
                                   [{"codigo": "ARSU", "cantidad": 2}], usuario="bodega")

    hoy_iso = HOY.isoformat()
    del_dia = pv.ordenes(conn, desde=hoy_iso, hasta=hoy_iso)
    c.cierto(any(o["id"] == de_hoy["id"] for o in del_dia), "la del dia sale")
    c.cierto(not any(o["id"] == vieja["id"] for o in del_dia), "la de ayer no")
    de_ayer = pv.ordenes(conn, desde=ayer, hasta=ayer)
    c.igual([o["id"] for o in de_ayer], [vieja["id"]], "y eligiendo el dia, aparece")

    # Y UN RANGO, que es la otra pregunta de siempre: «que se pidio esta semana». Es el
    # mismo control que Reservas y la Agenda ya tienen.
    semana = [o["id"] for o in pv.ordenes(conn, desde=ayer, hasta=hoy_iso, limite=300)]
    c.cierto(vieja["id"] in semana and de_hoy["id"] in semana,
             "un rango trae los dos dias")
    c.cierto(vieja["id"] not in [o["id"] for o in
                                 pv.ordenes(conn, desde=hoy_iso, hasta=hoy_iso)],
             "y el rango acota de verdad: fuera de el no aparece")

    pv.recibir(conn, de_hoy["id"], usuario="bodega")
    esperando = pv.ordenes(conn, pendientes=True, limite=300)
    c.cierto(any(o["id"] == vieja["id"] for o in esperando),
             "la de ayer sigue esperando mercaderia")
    c.cierto(not any(o["id"] == de_hoy["id"] for o in esperando),
             "y la que ya llego no")
    # ESTE ES EL MOTIVO DE QUE LA VISTA EXISTA: por fecha de hoy, la orden que hay que
    # recibir no esta en ningun sitio al que se llegue sin acordarse de cuando se pidio.
    c.cierto(not any(o["id"] == vieja["id"]
                     for o in pv.ordenes(conn, desde=hoy_iso, hasta=hoy_iso)),
             "con solo el filtro de fecha, lo pendiente de otro dia no se encuentra")

    cont = pv.conteo_de_ordenes(conn)
    c.igual(cont["total"], pv.cuantas_ordenes(conn), "el recuento cuenta todas")
    c.igual(cont["pendientes"], pv.cuantas_ordenes(conn, pendientes=True),
            "y las que esperan mercaderia")
    c.igual(cont["ultima_fecha"], hoy_iso, "con la fecha de la ultima orden")
    c.cierto(cont["ultima_pendiente"], "y la de la ultima que espera algo")
    c.igual(pv.cuantas_ordenes(conn, desde=ayer, hasta=ayer), 1,
            "el recuento usa el MISMO filtro que la lista")
    conn.close()


def la_lista_de_ordenes_dice_lo_que_deja_fuera(c):
    """UN FILTRO QUE VACIA LA LISTA SE LEE COMO «NO HAY ORDENES», y son dos cosas muy
    distintas. Con 493 ordenes y 73 esperando mercaderia, una pantalla que abre en el dia
    y no dice nada mas convierte en invisible todo lo demas."""
    conn, _, _ = _importar()
    conn.close()
    import main

    manana = (HOY + datetime.timedelta(days=1)).isoformat()
    d = main.proveeduria_compras(desde=manana, hasta=manana, user=USUARIO)
    c.igual(d["ordenes"], [], "manana todavia no hay ninguna")
    c.cierto(d["conteo"]["total"] > 0, "pero la pantalla sabe cuantas hay en total")
    c.igual(d["conteo"]["ultima_fecha"], HOY.isoformat(), "y de cuando es la ultima")
    c.cierto(d["conteo"]["pendientes"] > 0, "y cuantas esperan mercaderia")
    c.igual(d["filtro"]["desde"], manana, "la respuesta dice con que filtro se armo")

    d2 = main.proveeduria_compras(limite=1, user=USUARIO)
    c.igual(len(d2["ordenes"]), 1, "se puede pedir un tope")
    c.cierto(d2["hay_mas"], "y se avisa de que hay mas, en vez de parecer completa")
    c.cierto(not main.proveeduria_compras(limite=300, user=USUARIO)["hay_mas"],
             "sin corte, no se avisa de nada")

    pendientes = main.proveeduria_compras(pendientes=True, limite=300,
                                          user=USUARIO)["ordenes"]
    c.cierto(pendientes, "se pueden pedir solo las que esperan mercaderia")
    c.cierto(all(o["recibidas"] < o["lineas_total"] for o in pendientes),
             "y todas tienen algo sin recibir")


def la_pantalla_abre_en_el_dia_y_deja_llegar_a_lo_pendiente(c):
    """Lo que la pantalla tiene que hacer con todo esto: abrir en el dia, dejar elegir
    otra fecha, llegar a lo que espera mercaderia, y decir a que bodega va a entrar lo
    que se tilde ANTES de tocar el boton -- despues ya no sirve de nada."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto('window._pvFiltroCompras = {\n  vista: "dia"' in pantalla,
             "la lista abre en el dia")
    # CADA VISTA CON SUS PROPIAS FECHAS. Lo pidio el lodge: «un filtro de fechas propio
    # de ese boton sin que afecte el principal». Con un solo juego, acotar «Esperando
    # mercaderia» a una semana cambiaba tambien el dia que se estaba mirando.
    for campo in ("pend_desde", "pend_hasta", "pend_todas",
                  "todas_desde", "todas_hasta", "todas_todas"):
        c.cierto(campo in pantalla, f"«Esperando» y «Todas» llevan su {campo}")
    sub = pantalla[pantalla.find("function rangoPropioPv("):]
    sub = sub[:sub.find("\n}")]
    c.cierto("pend" in sub and "todas" in sub, "y se escriben por separado")
    c.cierto("f.fecha" not in sub and "f.desde" not in sub,
             "sin tocar las fechas del filtro principal, que es lo que se pidio")
    i = pantalla.find("function pintarComprasPv(")
    lista = pantalla[i:pantalla.find("async function descargarOrdenPv(", i)]
    c.cierto(i > 0 and "verComprasPv({vista:'dia', fecha:this.value})" in lista,
             "cambiar la fecha recarga la lista")
    c.cierto("boton(\"pendientes\"" in lista,
             "y hay por donde llegar a lo que espera mercaderia")

    # LOS MISMOS CONTROLES QUE EL RESTO DE LA APP, y con las mismas palabras. Esta
    # pantalla tenia un filtro inventado aparte: quien usa Reservas y la Agenda todos los
    # dias no tiene por que aprender un control nuevo porque cambio de pantalla.
    c.cierto('class="filterbar"' in lista, "usa la barra de filtros de siempre")
    for pieza in ("‹ Día ant.", "Día sig. ›", ">Hoy</button>", "o rango:", "Ver rango"):
        c.cierto(pieza in lista, f"con «{pieza}», igual que Reservas y la Agenda")
    c.cierto("shiftDate(" in lista, "las flechas mueven un dia, como alla")
    c.cierto("vista:'rango'" in lista, "y se puede pedir un periodo entero")
    # El rango se lee al apretar, no al escribir: si no, la lista salta al cambiar la
    # primera fecha, cuando la segunda todavia dice otra cosa.
    c.cierto("document.getElementById('pv-oc-desde').value" in lista,
             "el rango se lee de los campos al apretar «Ver rango»")
    # Y que el cargador PIDA ese periodo. El boton puede estar y no servir de nada.
    cargador = pantalla[pantalla.find("async function verComprasPv("):
                        pantalla.find("function estadoCompraPv(")]
    c.cierto('f.vista === "rango"' in cargador
             and 'p.set("desde", f.desde)' in cargador,
             "y el cargador le pide al servidor ese periodo")
    c.cierto("c.ultima_fecha" in lista,
             "un dia sin ordenes dice de cuando es la ultima, en vez de parecer vacio")
    c.cierto("d.hay_mas" in lista, "y avisa cuando la lista se corta")
    # Las 493 ordenes de la hoja no traen precio en ninguna linea. Un «₡0» al lado de
    # «faltan 14 precios» se lee como que esa compra no cuesta nada.
    c.cierto("o.lineas_sin_precio >= o.lineas_total" in lista,
             "una orden sin ningun precio dice «sin precios», no cero")

    j = pantalla.find("async function abrirOrdenPv(")
    modal = pantalla[j:pantalla.find("async function marcarPedidaPv(", j)]
    # Que la IMPRIMA, no que la nombre. La misma celda usa `l.destino` en el estilo para
    # resaltar cuando no coincide con la cabecera, asi que buscar «l.destino» a secas
    # pasaba igual con la celda enseñando la bodega de la orden. Lo destape deshaciendolo.
    c.cierto(j > 0 and "escaparHTML(l.destino" in modal,
             "cada linea dice a que bodega entra")
    c.cierto('onchange="resumirRecibirPv()"' in modal,
             "y el recuento se rehace al tildar y destildar")
    c.cierto("function resumirRecibirPv(" in pantalla, "ese recuento existe")
    c.cierto("marcadas.bodegas.join" in pantalla,
             "y al recibir se dice a que bodega entro la mercaderia")

    # Y una orden recien creada tiene que SALIR en la lista. Con el filtro puesto en otro
    # dia, crearla dejaba un aviso de «orden creada» y una lista donde no estaba.
    i = pantalla.find("function guardarNuevaCompraPv(")
    cuerpo = pantalla[i:pantalla.find("\n}", pantalla.find("verComprasPv(", i))]
    c.cierto(i > 0 and 'verComprasPv({ vista: "dia"' in cuerpo,
             "guardarNuevaCompraPv deja la lista en el dia de la orden nueva")
    # GENERAR EN LOTE SE QUEDA EN «QUE PEDIR», que es otra cosa: ahi es donde ahora
    # aparecen para aprobarlas. Saltando a la pestaña de ordenes, las recien generadas
    # quedaban mezcladas con las 493 de la hoja y el paso siguiente -- revisarlas --
    # empezaba buscandolas.
    i = pantalla.find("async function generarOrdenesPv(")
    gen = pantalla[i:pantalla.find("\n}\n", i)]
    c.cierto(i > 0 and "verSugeridoPv(" in gen,
             "generarOrdenesPv se queda en «Que pedir», donde se aprueban")
    c.cierto("verComprasPv(" not in gen,
             "y ya no salta a la pestaña de ordenes")


# ---------------------------------------------------------------------------
# Fase 7: la trazabilidad de la compra externa
# ---------------------------------------------------------------------------

def una_compra_externa_pasa_por_tres_manos_antes_de_ser_inventario(c):
    """LA FACTURA, EL FILTRO DE HACIENDA Y LA BODEGA DEL LODGE. Hasta ahora el sistema
    solo guardaba la ultima: una orden pasaba de «pedida» a «recibida» de un clic y no
    quedaba ni rastro de quien la habia verificado en el punto de entrega.

    Lo que importa de cada paso es que NO mueve el inventario hasta el ultimo: mercaderia
    verificada en Hacienda es mercaderia que existe y que todavia va en el bote."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 10}], usuario="bodega")
    pv.marcar_pedida(conn, o["id"])

    # «FACTURADA» YA NO ES UN PASO. Lo quito el lodge, y con razon: la factura llega por
    # correo dias antes o viene en la mano del transportista, asi que el paso se salteaba
    # casi siempre y una orden podia estar verificada en Hacienda sin haber pasado por el.
    # Un paso que se saltea no mide nada. El numero de factura NO se perdio: se escribe
    # al dar cualquier paso.
    try:
        pv.avanzar_paso(conn, o["id"], "Facturada", usuario="contabilidad")
        c.cierto(False, "«Facturada» ya no deberia ser un paso")
    except ValueError as e:
        c.cierto("no es un paso" in str(e), "«Facturada» ya no es un paso de la orden")

    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", factura="F-500",
                            usuario="hacienda")
    c.igual(o2["estado"], "En Hacienda", "primer filtro en el punto de entrega")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes,
            "tampoco: lo verificado en Hacienda va en el bote, no en la bodega")
    fila = [f for f in pv.existencias(conn, departamento="F&B")
            if f["codigo"] == "ARSU"][0]
    c.igual(fila["en_camino"], 10 + 50, "y sigue contando como en camino")

    o3, _ = pv.avanzar_paso(conn, o["id"], "Recibido", usuario="bodega")
    c.igual(o3["estado"], "Recibido", "visto bueno de la bodega")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes + 10,
            "y AHI entra al inventario")

    # EL HISTORIAL, que es lo que no se puede reconstruir despues.
    pasos = [(p["paso"], p["usuario"]) for p in o3["pasos"]]
    c.igual(pasos, [("En Hacienda", "hacienda"), ("Recibido", "bodega")],
            "queda escrito quien dio cada paso")
    c.cierto(all(p["fecha"] for p in o3["pasos"]), "y cuando")
    c.igual(o3["pasos"][0]["factura"], "F-500", "con la factura del paso que la trajo")
    conn.close()


def lo_que_entra_al_inventario_es_lo_que_la_bodega_conto(c):
    """Si se pidieron 10 y llegaron 9, en la bodega hay 9. Es la misma regla que el
    ajuste por conteo: lo contado es el dato y la diferencia es una resta.

    Y LA DIFERENCIA NO SE PIERDE: es exactamente lo que hay que reclamarle al proveedor,
    y lo que sustenta la nota de credito. Metiendo los 10 que decia la orden, el
    inventario diria que hay una unidad que nadie va a encontrar."""
    conn, _, _ = _importar()
    import proveeduria as pv

    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 10}], usuario="bodega")
    linea = o["lineas"][0]["id"]
    o2, avisos = pv.avanzar_paso(conn, o["id"], "Recibido",
                                 lineas=[{"id": linea, "cantidad": 9}],
                                 usuario="bodega")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes + 9,
            "entran los 9 que se contaron, no los 10 que se pidieron")
    c.igual(o2["lineas"][0]["cantidad"], 10, "la orden sigue diciendo lo que se pidio")
    c.igual(o2["lineas"][0]["cantidad_recibida"], 9, "y la linea, lo que llego")
    c.igual(o2["lineas"][0]["diferencia"], 1, "la diferencia queda calculada")
    c.igual(o2["lineas_con_diferencia"], 1, "y contada en la cabecera")
    c.cierto(any("nota de crédito" in a for a in avisos),
             "se avisa de que eso va a una nota de credito, en vez de callarselo")

    # La cantidad contada queda tambien en el paso: quien la conto y cuando.
    c.igual(o2["pasos"][0]["lineas"][0]["cantidad"], 9,
            "el paso guarda lo que se conto en ESE momento")
    conn.close()


def un_paso_se_puede_saltar_pero_no_se_puede_desandar(c):
    """SE PUEDE SALTAR: la mercaderia a veces entra directo a la bodega sin pasar por el
    punto de entrega. Obligar a marcar «En Hacienda» antes que «Recibido» seria pedirle a
    alguien que mienta para poder seguir.

    NO SE PUEDE IR PARA ATRAS: un paso dado es un hecho con fecha y con nombre, y
    deshacerlo seria borrar la prueba de que alguien lo dio."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 4}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "Recibido", usuario="bodega")
    c.igual(o2["estado"], "Recibido", "se salto el filtro de Hacienda")

    o3, avisos = pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="hacienda")
    c.igual(o3["estado"], "Recibido", "y pedir un paso anterior NO la devuelve")
    c.cierto(avisos and "ya estaban" in avisos[0], "se dice, en vez de hacerlo callado")
    c.igual(len(o3["pasos"]), 1, "y no se apunta un paso que no se dio")

    # Un paso que no existe tampoco se inventa.
    try:
        pv.avanzar_paso(conn, o["id"], "Entregado al chef", usuario="x")
        c.cierto(False, "tenia que rechazar un paso inventado")
    except ValueError as e:
        c.cierto("no es un paso" in str(e), "y explicar por que")
    conn.close()


def el_estado_de_la_orden_es_el_de_su_linea_menos_avanzada(c):
    """Una orden no esta verificada en Hacienda si de catorce lineas se verificaron
    trece. El bote trae lo que cabe, asi que una orden a medias es lo normal."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B", [
        {"codigo": "ARSU", "cantidad": 3},
        {"codigo": "108194", "cantidad": 2},
    ], usuario="bodega")
    primera = o["lineas"][0]["id"]
    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", lineas=[primera],
                            usuario="hacienda")
    c.igual(o2["estado"], "Recibida a medias", "la orden va a medias")
    c.igual(o2["paso"], pv.ESTADOS.index("Solicitado"),
            "y el paso de la orden es el de la linea mas atrasada")

    o3, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="hacienda")
    c.igual(o3["paso"], pv.ESTADOS.index("En Hacienda"),
            "cuando pasan todas, la orden pasa")
    conn.close()


def recibir_sigue_siendo_el_ultimo_paso_y_no_un_camino_aparte(c):
    """`recibir` es lo que el lodge llama recibir y lo que mueve el inventario, pero por
    dentro es el ultimo paso de la cadena. Con dos caminos que escriban el estado, el dia
    que uno cambie los dos contarian historias distintas."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 2}], usuario="bodega")
    o2, _ = pv.recibir(conn, o["id"], factura="F-77", usuario="bodega")
    c.igual(o2["estado"], "Recibido", "recibir deja la orden recibida")
    c.igual([p["paso"] for p in o2["pasos"]], ["Recibido"],
            "y deja su paso en el historial, como cualquier otro")
    c.igual(o2["factura"], "F-77", "con su factura")
    conn.close()


def la_pantalla_enseña_el_camino_y_quien_dio_cada_paso(c):
    """El camino lo manda el servidor: escrito tambien en el navegador, el dia que se
    agregue un paso habria que acordarse de cambiarlo en dos sitios."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    conn.close()
    import main

    d = main.proveeduria_compras(user=USUARIO)
    c.igual(d["camino"][-1], "Recibido", "el camino llega hasta la bodega")
    c.igual([p["paso"] for p in d["pasos"]],
            ["En Hacienda", "Recibido"], "con los dos pasos que se dan")
    c.cierto(all(p["que_es"] for p in d["pasos"]), "y lo que significa cada uno")

    # Y EL CAMINO ENTERO POR DONDE ENTRA DESDE LA PANTALLA, que es lo que de verdad usa
    # el lodge: la funcion puede estar bien y el endpoint no llamarla.
    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 6, "precio": "3200"}]}, user=USUARIO)
    doc_id = r["orden"]["id"]
    linea = r["orden"]["lineas"][0]["id"]
    # CON LOS DOS FILTROS: es lo que tiene el administrador del lodge despues de la
    # migracion. Que cada filtro pida su permiso se comprueba aparte.
    admin = _usuario_con(usuario="pruebas", proveeduria="escribir",
                         pv_hacienda="escribir", pv_bodega="escribir")
    paso1 = main.proveeduria_avanzar_paso(
        doc_id, {"paso": "En Hacienda", "factura": "F-900",
                 "observaciones": "llego en el camion de las 10"}, user=admin)
    c.igual(paso1["orden"]["estado"], "En Hacienda", "el endpoint da el paso")
    c.igual(paso1["orden"]["pasos"][0]["observaciones"], "llego en el camion de las 10",
            "con su observacion")

    paso2 = main.proveeduria_avanzar_paso(
        doc_id, {"paso": "Recibido", "lineas": [{"id": linea, "cantidad": 5}]},
        user=admin)
    c.igual(paso2["orden"]["estado"], "Recibido", "y el ultimo")
    c.igual(paso2["orden"]["lineas"][0]["diferencia"], 1,
            "con la diferencia de lo que no llego")
    c.cierto(any("nota de crédito" in a for a in paso2["avisos"]),
             "y el aviso llega a la pantalla")

    try:
        main.proveeduria_avanzar_paso(doc_id, {"paso": "Inventado"}, user=admin)
        c.cierto(False, "un paso inventado tenia que dar error")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 400, "y es un error de peticion, no un 500")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function caminoPv(" in pantalla, "la pantalla pinta el camino")
    camino = pantalla[pantalla.find("function caminoPv("):
                      pantalla.find("// A QUÉ BODEGA VA A ENTRAR")]
    c.cierto("window._pvCompras || {}).camino" in camino,
             "y lo toma del servidor, no de una lista escrita aqui")
    c.cierto("i <= o.paso" in camino, "pintando hasta donde llego la orden")
    c.cierto("lineas_con_diferencia" in camino,
             "y avisando de lo que llego incompleto")
    c.cierto("class=\"pv-contada\"" in pantalla,
             "cada linea deja escribir lo que llego de verdad")
    c.cierto("Trazabilidad" in pantalla, "y se enseña quien dio cada paso")


# ---------------------------------------------------------------------------
# Fase 2: la prueba digital de cada paso
# ---------------------------------------------------------------------------

# Un JPEG de verdad, de un pixel. Hace falta que lo SEA: el guardado mira los primeros
# bytes y no la extension, que es justo lo que hay que comprobar.
JPEG_DE_UN_PIXEL = bytes.fromhex(
    "ffd8ffe000104a46494600010100000100010000ffdb004300ff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffffffffffffffffffffffff"
    "ffffffffffffffffffffffffffffffc00011080001000103011100"
    "021101031101ffc4001f0000010501010101010100000000000000"
    "000102030405060708090a0bffc400b5100002010303020403050504"
    "040000017d01020300041105122131410613516107227114328191a1"
    "082342b1c11552d1f02433627282090a161718191a25262728292a34"
    "35363738393a434445464748494a535455565758595a63646566676"
    "8696a737475767778797a838485868788898a9293949596979899"
    "9aa2a3a4a5a6a7a8a9aab2b3b4b5b6b7b8b9bac2c3c4c5c6c7c8c9"
    "cad2d3d4d5d6d7d8d9dae1e2e3e4e5e6e7e8e9eaf1f2f3f4f5f6f7"
    "f8f9faffda0008010100003f00fb7e8a28a2803fffd9")


def cada_paso_puede_llevar_su_prueba(c):
    """UN PASO SIN PRUEBA ES LA PALABRA DE QUIEN LO DIO. El dia que una caja no aparezca,
    la pregunta no va a ser quien lo marco --eso ya esta en el historial-- sino QUE FUE
    LO QUE VIO, y eso o esta la foto o no esta."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_adjuntos as pva

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 5}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="hacienda")
    paso_id = o2["paso_dado"]
    c.cierto(paso_id, "el paso dado se dice, para poder colgarle la prueba")

    fila = pva.guardar(conn, paso_id, JPEG_DE_UN_PIXEL, titulo="albaran.jpg",
                       quien="hacienda")
    c.igual(fila["bytes"], len(JPEG_DE_UN_PIXEL), "queda el tamaño")
    c.igual(fila["subido_por"], "hacienda", "y quien la subio")
    c.cierto(pva.ruta_de(fila), "el archivo esta en el disco de verdad")
    c.igual(pva.tipo_de(fila), "image/jpeg", "y se sabe que es")

    # Y VIAJA CON EL HISTORIAL, que es donde se busca.
    o3 = pv.orden(conn, o["id"])
    paso = [p for p in o3["pasos"] if p["id"] == paso_id][0]
    c.igual(len(paso["adjuntos"]), 1, "la prueba sale en el historial del paso")
    c.igual(paso["adjuntos"][0]["tipo"], "image/jpeg", "con su tipo")
    c.cierto("archivo" not in paso["adjuntos"][0],
             "pero NO la ruta: es de dentro del servidor")
    conn.close()


def una_prueba_que_no_es_una_prueba_no_se_guarda(c):
    """LOS BYTES MANDAN, NO LA EXTENSION. Quien sube elige el nombre del archivo; un
    «.jpg» no garantiza nada. La comprobacion es la misma de los pasaportes y los
    tiquetes, escrita una sola vez en archivos.py."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_adjuntos as pva

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 1}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="hacienda")

    for datos, pedazo in ((b"esto es texto, no una foto", "tipo aceptado"),
                          (b"", "no lleg")):
        try:
            pva.guardar(conn, o2["paso_dado"], datos, quien="x")
            c.cierto(False, f"tenia que rechazar: {pedazo}")
        except pva.AdjuntoInvalido as e:
            c.cierto(pedazo.lower() in str(e).lower(), f"y explicarlo ({pedazo})")

    # Ni a un paso que no existe.
    try:
        pva.guardar(conn, 999999, JPEG_DE_UN_PIXEL, quien="x")
        c.cierto(False, "tenia que rechazar un paso inexistente")
    except pva.AdjuntoInvalido as e:
        c.cierto("no existe" in str(e), "y decirlo")

    # Y lo que pesa de mas tampoco: es el muro que evita que un telefono llene el disco.
    try:
        pva.guardar(conn, o2["paso_dado"],
                    JPEG_DE_UN_PIXEL + b"\0" * (pva.LIMITE_BYTES + 1), quien="x")
        c.cierto(False, "tenia que rechazar un archivo enorme")
    except pva.AdjuntoInvalido as e:
        c.cierto("MB" in str(e), "diciendo cuanto pesa y cuanto se admite")
    conn.close()


def borrar_una_prueba_no_deshace_el_paso(c):
    """Una foto mal subida se quita. El paso NO: es un hecho con fecha y con nombre, y
    borrarlo seria borrar la prueba de que alguien lo dio."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_adjuntos as pva

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 2}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="hacienda")
    fila = pva.guardar(conn, o2["paso_dado"], JPEG_DE_UN_PIXEL, quien="hacienda")
    ruta = pva.ruta_de(fila)

    c.cierto(pva.borrar(conn, fila["id"]), "la prueba se puede quitar")
    c.igual(pva.fila(conn, fila["id"]), None, "y deja de estar anotada")
    c.cierto(not os.path.exists(ruta), "el archivo tambien se va del disco")
    o3 = pv.orden(conn, o["id"])
    c.igual(len(o3["pasos"]), 1, "pero el paso sigue dado")
    c.igual(o3["estado"], "En Hacienda", "y la orden donde estaba")
    c.igual(pva.borrar(conn, fila["id"]), False, "borrar dos veces no revienta")
    conn.close()


def la_prueba_entra_en_el_respaldo_de_archivos(c):
    """SI NO ENTRA EN EL RESPALDO, NO PRUEBA NADA. Vive en el volumen y el respaldo de la
    base NO lo incluye: el dia que se pierda el servidor se irian con el. Es lo mismo que
    ya pasa con las fotos de pasaporte y los tiquetes del SINAC, y por eso van en el
    MISMO ZIP: un segundo boton es un segundo sitio del que acordarse."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_adjuntos as pva

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 3}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "Recibido", usuario="bodega")
    pva.guardar(conn, o2["paso_dado"], JPEG_DE_UN_PIXEL, titulo="conteo", quien="bodega")
    numero = o["numero"]
    conn.close()

    import zipfile
    import main

    resp = main.respaldo_de_archivos(user=USUARIO)
    with zipfile.ZipFile(resp.path) as z:
        nombres = z.namelist()
        leeme = z.read("LEEME.txt").decode("utf-8")
    dentro = [n for n in nombres if n.startswith("proveeduria/")]
    c.igual(len(dentro), 1, "la prueba va dentro del ZIP")
    c.cierto(f"orden_{numero}" in dentro[0],
             "en una carpeta con el numero de la orden, no con una marca de tiempo")
    c.cierto("Recibido" in dentro[0], "y el nombre dice de que paso es")
    c.cierto("Pruebas de proveeduría: 1 de 1" in leeme,
             "y el LEEME las cuenta, como a las otras dos")


def la_pantalla_sube_la_prueba_y_dice_cuando_falta(c):
    """Se sube DESPUES de dar el paso, no antes: el paso se da en el muelle y a veces la
    señal no da. Exigir la foto para poder marcarlo seria conseguir que nadie lo marque.

    Y si la subida falla, el paso YA quedo --que es lo que de verdad paso-- asi que se
    dice que falta la foto en vez de dejarlo como si todo hubiera salido bien."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    c.cierto("function subirPruebasPv(" in pantalla, "la pantalla sabe subir la prueba")
    subir = pantalla[pantalla.find("async function subirPruebasPv("):
                     pantalla.find("// Adjuntar una prueba a un paso YA DADO")]
    c.cierto("achicarFoto(" in subir,
             "y achica la foto con la MISMA funcion que los pasaportes")
    c.cierto("esPdf ? archivo" in subir,
             "pero un PDF va tal cual: achicarlo lo romperia")

    dar = pantalla[pantalla.find("async function darPasoPv("):
                   pantalla.find("function abrirNuevaCompraPv(")]
    c.cierto("d.paso_id" in dar, "sube al paso que se acaba de dar")
    c.cierto("El paso quedó" in dar,
             "y si falla dice que el paso quedo y la foto no")
    c.cierto("agregarPruebaPv(" in pantalla,
             "se puede adjuntar despues a un paso ya dado")
    c.cierto("sin prueba" in pantalla,
             "y un paso sin prueba lo dice, en vez de dejarlo en blanco")


# ---------------------------------------------------------------------------
# Fase 3: los dos filtros, con permisos separados
# ---------------------------------------------------------------------------

def _usuario_con(**permisos):
    """Un usuario de prueba con esa rejilla y nada mas."""
    import json
    return {"id": 9, "usuario": permisos.pop("usuario", "prueba"),
            "username": "prueba", "rol": "staff",
            "permisos_json": json.dumps(permisos)}


def cada_filtro_pide_su_propio_permiso(c):
    """LO PIDIO EL LODGE: «quien verifica en Hacienda no puede darse el visto bueno en
    bodega». Con un solo permiso para todo, el doble filtro es decorativo: la misma
    persona marca los dos pasos y nadie reviso nada.

    La factura se queda con el permiso general: compararla con la orden es trabajo de
    oficina y no uno de los dos filtros fisicos."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    conn.close()
    import main
    import proveeduria as pv

    c.igual(pv.PERMISO_DE_CADA_PASO,
            {"En Hacienda": "pv_hacienda", "Recibido": "pv_bodega"},
            "cada paso pide lo suyo")

    hacienda = _usuario_con(usuario="juan", proveeduria="escribir",
                            pv_hacienda="escribir")
    bodega = _usuario_con(usuario="ana", proveeduria="escribir", pv_bodega="escribir")

    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 4}]}, user=hacienda)
    doc_id = r["orden"]["id"]

    # El de Hacienda verifica en Hacienda...
    paso = main.proveeduria_avanzar_paso(doc_id, {"paso": "En Hacienda"}, user=hacienda)
    c.igual(paso["orden"]["estado"], "En Hacienda", "el de Hacienda puede su paso")

    # ...y NO puede darse el visto bueno en la bodega.
    try:
        main.proveeduria_avanzar_paso(doc_id, {"paso": "Recibido"}, user=hacienda)
        c.cierto(False, "el de Hacienda NO tenia que poder recibir")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 403, "se rechaza con un 403")
        c.cierto("Usuarios" in str(getattr(e, "detail", "")),
                 "y se dice donde se da ese permiso, en vez de solo negarlo")

    # El de bodega sí, y ahí entra al inventario.
    final = main.proveeduria_avanzar_paso(doc_id, {"paso": "Recibido"}, user=bodega)
    c.igual(final["orden"]["estado"], "Recibido", "el de bodega sí puede")

    # Y al reves: el de bodega no verifica en Hacienda.
    r2 = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 2}]}, user=bodega)
    try:
        main.proveeduria_avanzar_paso(r2["orden"]["id"], {"paso": "En Hacienda"},
                                      user=bodega)
        c.cierto(False, "el de bodega NO tenia que poder verificar en Hacienda")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 403, "tambien se rechaza")


def la_pantalla_no_enseña_un_paso_que_no_se_puede_dar(c):
    """UN BOTON QUE AL TOCARLO CONTESTA QUE NO ES UN BOTON MUERTO, y en esta misma
    pantalla ya hubo uno: el de recibir, que fallaba en el 100% de los casos porque todas
    las ordenes venian de la hoja. Lo que enseña un boton asi es a desconfiar de los
    demas."""
    conn, _, _ = _importar()
    conn.close()
    import main

    hacienda = _usuario_con(proveeduria="escribir", pv_hacienda="escribir")
    d = main.proveeduria_compras(user=hacienda)
    puede = {p["paso"]: p["puedo"] for p in d["pasos"]}
    c.igual(puede, {"En Hacienda": True, "Recibido": False},
            "el servidor dice que puede dar ESTE usuario")

    sin_nada = _usuario_con(proveeduria="escribir")
    d2 = main.proveeduria_compras(user=sin_nada)
    c.igual({p["paso"]: p["puedo"] for p in d2["pasos"]},
            {"En Hacienda": False, "Recibido": False},
            "y quien no tiene ninguno de los dos filtros no puede dar ningun paso")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    modal = pantalla[pantalla.find("async function abrirOrdenPv("):
                     pantalla.find("// LAS PRUEBAS DE UN PASO")]
    c.cierto(".filter(p => p.puedo)" in modal,
             "la pantalla solo pinta los pasos que este usuario puede dar")
    c.cierto("Los pasos de verificación los dan quienes tengan" in modal,
             "y si no puede ninguno, dice por que en vez de dejar la ventana vacia")


def se_señala_cuando_el_doble_filtro_lo_dio_una_sola_persona(c):
    """NO SE IMPIDE: si el lodge le dio los dos permisos a alguien, es una decision suya,
    y una noche con una sola persona no puede dejar la mercaderia sin entrar a la bodega.

    PERO SE SEÑALA. El doble filtro existe para que miren dos pares de ojos, y cuando fue
    uno solo hay que poder verlo sin reconstruir el historial a mano."""
    conn, _, _ = _importar()
    import proveeduria as pv

    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 3}], usuario="x")
    pv.avanzar_paso(conn, o["id"], "En Hacienda", usuario="juan")
    dos, _ = pv.avanzar_paso(conn, o["id"], "Recibido", usuario="ana")
    c.igual(dos["mismo_verifico_y_recibio"], False,
            "dos personas distintas: no se señala nada")

    o2 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 3}], usuario="x")
    pv.avanzar_paso(conn, o2["id"], "En Hacienda", usuario="juan")
    una, _ = pv.avanzar_paso(conn, o2["id"], "Recibido", usuario="juan")
    c.igual(una["mismo_verifico_y_recibio"], True,
            "la misma persona en los dos filtros: se señala")
    c.igual(una["estado"], "Recibido", "pero la mercaderia entra igual")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("mismo_verifico_y_recibio" in pantalla, "y la pantalla lo enseña")
    conn.close()


def los_dos_permisos_no_le_salen_a_nadie_por_su_cuenta(c):
    """Un permiso nuevo metido en PANTALLAS le aparece de golpe a todo el que no tenga
    rejilla propia, porque los roles dan «todo». Estos dos NO: deciden quien puede meter
    mercaderia al inventario, y eso lo reparte alguien a mano.

    Y NO ENTRAN EN LAS LISTAS POR POSICION del menu, como 'pasaportes': no son pantallas,
    son permisos, y van al final para no mover el indice de ninguna otra."""
    import auth

    claves = [k for k, _ in auth.PANTALLAS]
    i = claves.index("pasaportes")
    c.igual(claves[i + 1:i + 3], ["pv_hacienda", "pv_bodega"],
            "van al final, despues de pasaportes")
    for p in ("pv_hacienda", "pv_bodega"):
        c.cierto(p in auth.NO_AUTOMATICAS, f"{p} no se reparte sola")
        for rol, rejilla in auth.POR_ROL.items():
            c.cierto(p not in rejilla, f"ni por el rol {rol}")


def el_dia_del_cambio_quien_ya_recibia_sigue_recibiendo(c):
    """Al separar los filtros, quien venia recibiendo se quedaria sin poder hacerlo de un
    dia para otro, y la mercaderia se quedaria en el muelle hasta que alguien cayera en
    que hay que ir a Usuarios. Primero que funcione, despues que se restrinja."""
    import contextlib
    import io
    import json

    import auth
    import init_db

    conn = comun.base_limpia()
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            auth.seed_default_users(conn)
        conn.execute("UPDATE usuario SET permisos_json = ?",
                     (json.dumps({"dashboard": "ver"}),))
        conn.execute(
            "UPDATE usuario SET permisos_json = ? WHERE username = 'recepcion'",
            (json.dumps({"proveeduria": "escribir"}),))
        conn.execute("DELETE FROM sistema_meta WHERE clave = 'filtros_de_compra_repartidos'")
        conn.commit()

        c.igual(init_db._los_dos_filtros_a_quien_ya_recibia(conn), 1,
                "se le dan solo a quien ya podia recibir")

        def rejilla(nombre):
            fila = conn.execute("SELECT permisos_json FROM usuario WHERE username = ?",
                                (nombre,)).fetchone()
            return json.loads(fila[0])

        r = rejilla("recepcion")
        c.igual(r.get("pv_hacienda"), "escribir", "con el filtro de Hacienda")
        c.igual(r.get("pv_bodega"), "escribir", "y el de bodega")
        c.igual(rejilla("staff").get("pv_bodega"), None,
                "y a quien no tenia Proveeduria, nada")

        # CORRE UNA SOLA VEZ. Sin la marca, el dia que alguien QUITE un filtro el
        # siguiente arranque se lo devolveria.
        quitada = rejilla("recepcion")
        del quitada["pv_bodega"]
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE username = 'recepcion'",
                     (json.dumps(quitada),))
        conn.commit()
        c.igual(init_db._los_dos_filtros_a_quien_ya_recibia(conn), 0,
                "la segunda vez no toca a nadie")
        c.igual(rejilla("recepcion").get("pv_bodega"), None,
                "lo que un administrador quita NO vuelve en el siguiente arranque")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Fase 4: la nota de credito por lo que no llego
# ---------------------------------------------------------------------------

def _orden_con_faltante(conn, pedido=10, llego=9, precio="1000"):
    """Una orden recibida de menos: se pidieron `pedido` y llegaron `llego`."""
    import proveeduria as pv
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": pedido,
                                "precio": precio}], usuario="bodega")
    pv.avanzar_paso(conn, o["id"], "Recibido",
                    lineas=[{"id": o["lineas"][0]["id"], "cantidad": llego}],
                    usuario="bodega")
    return o["id"]


def lo_que_falto_se_pone_en_dinero(c):
    """SIN CIFRA NADIE SABE SI VALE LA PENA EL TELEFONO. La diferencia en unidades ya
    estaba desde la fase 1; lo que faltaba es cuanto vale."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc = _orden_con_faltante(conn, pedido=10, llego=9, precio="1000")
    o = pv.orden(conn, doc)
    c.igual(o["lineas"][0]["diferencia"], 1, "falta una unidad")
    c.igual(o["faltante_valor"], 100000, "que vale 1.000, en centimos")
    c.igual(o["faltante_sin_precio"], 0, "y se sabe el precio de todo lo que falta")
    c.igual(o["pendiente_de_credito"], True, "asi que queda pendiente de reclamar")

    # SIN PRECIO NO SE INVENTA UN CERO. 373 productos de la hoja no lo traen, y un total
    # que los contara como cero saldria mas bajo de lo que es sin advertirlo.
    sin = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                                [{"codigo": "SINPRE", "cantidad": 4}], usuario="bodega")
    pv.avanzar_paso(conn, sin["id"], "Recibido",
                    lineas=[{"id": sin["lineas"][0]["id"], "cantidad": 1}],
                    usuario="bodega")
    o2 = pv.orden(conn, sin["id"])
    c.igual(o2["faltante_valor"], 0, "lo que no tiene precio no suma")
    c.igual(o2["faltante_sin_precio"], 1, "pero se dice que queda fuera del total")
    conn.close()


def la_nota_de_credito_aplica_el_rebajo(c):
    """El inventario ya quedo bien: entro lo que la bodega conto. Lo que queda abierto es
    el DINERO -- la factura cobra diez y llegaron nueve -- y eso lo cierra la nota."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc = _orden_con_faltante(conn, pedido=10, llego=9, precio="1000")
    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    o = pv.registrar_credito(conn, doc, tipo="NOTA", numero="NC-77", monto="1000",
                             usuario="contabilidad")
    c.igual(o["acreditado"], 100000, "queda acreditado lo de la nota")
    c.igual(o["total"], 1000000, "el total de la orden NO se toca: es lo que se pidio")
    c.igual(o["total_a_pagar"], 900000, "y el rebajo se ve en lo que hay que pagar")
    c.igual(o["pendiente_de_credito"], False, "deja de estar pendiente de reclamar")

    # LA NOTA NO TOCA EL INVENTARIO. El stock ya entro con lo contado; bajarlo otra vez
    # restaria dos veces lo mismo y dejaria la bodega en numeros que nadie puede cuadrar.
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], antes,
            "el stock se queda como estaba")

    # Y DEJA SU ENTRADA EN LA TRAZABILIDAD, que es donde alguien va a buscarla.
    paso = [p for p in o["pasos"] if p["paso"] == "Nota de crédito"]
    c.igual(len(paso), 1, "la nota sale en el historial")
    c.igual(paso[0]["usuario"], "contabilidad", "con quien la registro")
    c.igual(paso[0]["factura"], "NC-77", "y el numero del papel")
    c.igual(o["creditos"][0]["paso_id"], paso[0]["id"],
            "enganchada a esa entrada, para poder colgarle el PDF")
    conn.close()


def asumir_un_faltante_pide_un_motivo(c):
    """ES LA UNICA FORMA DE QUE LA LISTA SE PUEDA CERRAR SIN QUE CERRARLA SEA GRATIS.
    Dentro de tres meses, «¿por que no se reclamaron estos 1.000?» tiene que tener
    respuesta escrita; sin el motivo, asumir seria una tecla para hacer desaparecer un
    pendiente.

    Y ASUMIR NO ES UN REBAJO: es una perdida. Sumarlo a lo acreditado haria que la orden
    pareciera cobrada de menos cuando lo que paso es que se pago de mas."""
    conn, _, _ = _importar()
    import proveeduria as pv

    doc = _orden_con_faltante(conn, pedido=10, llego=9, precio="1000")
    try:
        pv.registrar_credito(conn, doc, tipo="ASUMIDO", usuario="gerencia")
        c.cierto(False, "asumir sin motivo tenia que rechazarse")
    except ValueError as e:
        c.cierto("por qué" in str(e), "y pedir que se escriba por que")

    # CON SU MONTO: cuanto se comio el lodge es un numero que hace falta, y si no se
    # anota aqui no se anota en ningun lado.
    o = pv.registrar_credito(conn, doc, tipo="ASUMIDO", monto="1000",
                             motivo="El proveedor no acredita menos de 5.000",
                             usuario="gerencia")
    c.igual(o["pendiente_de_credito"], False, "cerrado, deja de salir en la lista")
    c.igual(o["asumido"], 100000, "queda anotado cuanto se comio el lodge")
    c.igual(o["acreditado"], 0, "pero NO cuenta como rebajo")
    c.igual(o["total_a_pagar"], o["total"], "se paga la orden entera")
    c.igual(o["creditos"][0]["motivo"], "El proveedor no acredita menos de 5.000",
            "y queda escrito por que")
    conn.close()


def no_se_acredita_una_orden_que_llego_completa(c):
    """Una nota de credito sobre una orden sin faltante es dinero que nadie debe. Y una
    nota sin monto, o de cero, no cierra nada."""
    conn, _, _ = _importar()
    import proveeduria as pv

    completa = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                                     [{"codigo": "ARSU", "cantidad": 5,
                                       "precio": "1000"}], usuario="bodega")
    pv.avanzar_paso(conn, completa["id"], "Recibido", usuario="bodega")
    try:
        pv.registrar_credito(conn, completa["id"], monto="500", usuario="x")
        c.cierto(False, "no tenia que dejar acreditar una orden completa")
    except ValueError as e:
        c.cierto("completa" in str(e), "y decir que llego completa")

    doc = _orden_con_faltante(conn, pedido=10, llego=9, precio="1000")
    for monto, pedazo in ((None, "por cuánto"), ("0", "mayor que cero")):
        try:
            pv.registrar_credito(conn, doc, monto=monto, usuario="x")
            c.cierto(False, f"tenia que rechazar: {pedazo}")
        except ValueError as e:
            c.cierto(pedazo in str(e), f"y explicarlo ({pedazo})")

    try:
        pv.registrar_credito(conn, doc, tipo="REGALO", monto="100", usuario="x")
        c.cierto(False, "un tipo inventado tenia que rechazarse")
    except ValueError as e:
        c.cierto("nota" in str(e).lower(), "y decir cuales hay")
    conn.close()


def la_lista_de_reclamos_ordena_por_lo_que_duele(c):
    """RECLAMAR CUESTA UNA LLAMADA Y UN CORREO. Con la lista por fecha, lo primero que se
    mira es lo ultimo que paso, que no siempre es lo que mas duele."""
    conn, _, _ = _importar()
    import proveeduria as pv

    chico = _orden_con_faltante(conn, pedido=10, llego=9, precio="1000")     # falta 1.000
    grande = _orden_con_faltante(conn, pedido=10, llego=2, precio="5000")    # falta 40.000
    cerrado = _orden_con_faltante(conn, pedido=4, llego=3, precio="2000")
    pv.registrar_credito(conn, cerrado, numero="NC-1", monto="2000", usuario="x")

    d = pv.reclamos(conn)
    ids = [o["id"] for o in d["ordenes"]]
    c.igual(ids, [grande, chico], "el de mas plata primero, y el cerrado ya no sale")
    c.igual(d["total"], 4000000 + 100000, "con el total de lo que hay que reclamar")
    c.igual(d["incompletas"], 0, "y ninguna con lineas sin precio")

    # Una con linea sin precio: el total vale mas de lo que dice, y se avisa.
    sin = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                                [{"codigo": "SINPRE", "cantidad": 3}], usuario="bodega")
    pv.avanzar_paso(conn, sin["id"], "Recibido",
                    lineas=[{"id": sin["lineas"][0]["id"], "cantidad": 1}],
                    usuario="bodega")
    c.igual(pv.reclamos(conn)["incompletas"], 1,
            "se dice cuantas ordenes tienen faltantes sin precio")
    conn.close()


def el_camino_entero_del_reclamo_por_la_pantalla(c):
    """De punta a punta por los endpoints, que es por donde entra desde la pantalla."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    conn.close()
    import main

    admin = _usuario_con(usuario="gerencia", proveeduria="escribir",
                         pv_hacienda="escribir", pv_bodega="escribir")
    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 10, "precio": "1000"}]}, user=admin)
    doc_id = r["orden"]["id"]
    linea = r["orden"]["lineas"][0]["id"]
    main.proveeduria_avanzar_paso(
        doc_id, {"paso": "Recibido", "lineas": [{"id": linea, "cantidad": 7}]},
        user=admin)

    lista = main.proveeduria_reclamos(user=admin)
    c.igual([o["id"] for o in lista["ordenes"]], [doc_id], "sale en los reclamos")
    c.igual(lista["total"], 300000, "por lo que valen las tres que faltan")

    hecho = main.proveeduria_registrar_credito(
        doc_id, {"tipo": "NOTA", "numero": "NC-9", "monto": "3000"}, user=admin)
    c.igual(hecho["orden"]["total_a_pagar"], 700000, "el rebajo se aplica")
    c.cierto(hecho["paso_id"], "y se dice a que entrada colgarle el PDF de la nota")
    c.igual(main.proveeduria_reclamos(user=admin)["ordenes"], [],
            "y deja de salir en la lista")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function verReclamosPv(" in pantalla, "la pantalla tiene la lista")
    c.cierto('["reclamos", "Qué reclamar"' in pantalla, "con su pestaña")
    c.cierto("function registrarCreditoPv(" in pantalla, "y el registro de la nota")
    bloque = pantalla[pantalla.find("async function registrarCreditoPv("):
                      pantalla.find("// LA LISTA DE LO QUE HAY QUE RECLAMARLE")]
    c.cierto("subirPruebasPv(" in bloque,
             "el papel de la nota se adjunta como cualquier otra prueba")
    # Y LO ASUMIDO SE ENSEÑA, aparte del rebajo. Si no se ve, nadie sabe nunca cuanto
    # cuesta al año no reclamar.
    c.cierto("se asumieron: se pagan igual" in pantalla,
             "la pantalla enseña lo que el lodge se comio, sin restarlo")


# ---------------------------------------------------------------------------
# Fase 5: las ordenes del sugerido, generadas en lote
# ---------------------------------------------------------------------------

def el_sugerido_genera_una_orden_por_proveedor_y_bodega(c):
    """CADA BODEGA LLEVA SU INVENTARIO APARTE, asi que cada una tiene su orden, su numero
    y su control. Lo pidio el lodge.

    Antes el boton creaba UNA orden con la primera bodega y avisaba «para las otras,
    repeti el paso cambiando de bodega arriba»: pedirle a alguien que haga a mano lo que
    la pantalla ya sabe."""
    conn, _, _ = _importar()
    import proveeduria as pv
    prov = _proveedor(conn)

    d = pv.crear_ordenes_en_lote(conn, [
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 5}]},
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "BAR EL BOSQUE",
         "lineas": [{"codigo": "111180", "cantidad": 3}]},
    ], usuario="bodega")
    c.igual(len(d["creadas"]), 2, "el mismo proveedor genera una orden por bodega")
    c.igual(d["fallos"], [], "y ninguna falla")
    c.igual(sorted(o["departamento"] for o in d["creadas"]),
            ["BAR EL BOSQUE", "F&B"], "cada una con la suya")
    c.cierto(d["creadas"][0]["numero"] != d["creadas"][1]["numero"],
             "y cada una con su numero")

    # NACEN SOLICITADAS: son borradores. No sale nada al proveedor hasta que alguien las
    # abra, las revise y las marque como enviadas.
    c.cierto(all(o["estado"] == "Solicitado" for o in d["creadas"]),
             "nacen solicitadas, que es un borrador")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], 15,
            "y no tocan el inventario")
    conn.close()


def una_orden_que_falla_no_tumba_a_las_demas(c):
    """Decirle a alguien «no se creo ninguna porque un producto no tiene ficha» es
    hacerle perder el trabajo de las diecisiete que si estaban bien."""
    conn, _, _ = _importar()
    import proveeduria as pv
    prov = _proveedor(conn)

    d = pv.crear_ordenes_en_lote(conn, [
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 2}]},
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "F&B",
         "lineas": [{"codigo": "NOEXISTE", "cantidad": 1}]},
        {"proveedor_id": None, "proveedor": None, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 1}]},
    ], usuario="bodega")
    c.igual(len(d["creadas"]), 1, "la buena se crea igual")
    c.igual(len(d["fallos"]), 2, "y las dos malas se devuelven")
    c.cierto(any("catálogo" in f["motivo"] for f in d["fallos"]),
             "diciendo cual es el problema de cada una")
    c.cierto(any("proveedor" in f["motivo"] for f in d["fallos"]),
             "tambien la que no tiene proveedor")
    c.cierto(all(f["departamento"] for f in d["fallos"]),
             "y de que bodega era, para poder ir a arreglarla")
    conn.close()


def la_pantalla_genera_en_lote_pero_no_manda_nada(c):
    """GENERAR NO ES ENVIAR. Las ordenes nacen en borrador y no sale nada al proveedor
    hasta que proveeduria abra cada una y la marque como enviada. Por eso generar
    dieciocho de un golpe es seguro -- y por eso NO existe un boton que las mande todas,
    ni aqui ni en el servidor."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    conn.close()
    import main

    admin = _usuario_con(usuario="gerencia", proveeduria="escribir")
    d = main.proveeduria_crear_compras_en_lote({"grupos": [
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 4}]},
        {"proveedor_id": prov, "proveedor": "BELCA", "departamento": "BAR EL BOSQUE",
         "lineas": [{"codigo": "111180", "cantidad": 2}]},
    ]}, user=admin)
    c.igual(len(d["creadas"]), 2, "el endpoint genera las dos")
    c.cierto(all(o["estado"] == "Solicitado" for o in d["creadas"]),
             "las dos en borrador")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function generarOrdenesPv(" in pantalla, "la pantalla genera en lote")
    gen = pantalla[pantalla.find("async function generarOrdenesPv("):
                   pantalla.find("// ---------- Órdenes de compra ----------")]
    c.cierto("compras/lote" in gen, "contra el endpoint de lote")
    c.cierto("esperando aprobación" in gen and "nadie las mandó todavía" in gen,
             "y le dice a quien lo aprieta que nadie las mando")
    c.cierto("d.fallos" in gen, "lo que no salio se dice, con su motivo")

    # Y APARECEN AHI MISMO PARA APROBARLAS. Lo pidio el lodge: «en que pedir debe
    # aparecer la orden de compra por sugerencia para la aprobacion». Sin esto, una orden
    # generada y olvidada se quedaba meses en «solicitada» sin que nadie lo notara: el
    # sitio donde mirarla era otra pantalla, mezclada con las 493 de la hoja.
    ver = pantalla[pantalla.find("async function verSugeridoPv("):]
    ver = ver[:ver.find("\n}")]
    c.cierto("estado=Solicitado" in ver,
             "«Que pedir» pide las ordenes que nadie aprobo")
    c.cierto("_pvPorAprobar" in ver, "y las guarda para pintarlas")
    pin = pantalla[pantalla.find("function pintarSugeridoPv("):
                   pantalla.find("async function generarOrdenesPv(")]
    c.cierto("esperando aprobación" in pin, "las enseña con su cartel")
    c.cierto("Revisar y aprobar" in pin, "y el boton para abrirlas")
    c.cierto("abrirOrdenPv(" in pin,
             "que abre la orden entera: aprobar sin verla no es aprobar")
    # Y APROBAR NO ECHA DE LA LISTA. Se aprueba una tanda, y recargar siempre la pestaña
    # de ordenes obligaba a volver a «Que pedir» despues de cada una.
    c.cierto("function volverAPintarPv(" in pantalla, "se vuelve a la lista de donde se salio")
    vol = pantalla[pantalla.find("function volverAPintarPv("):]
    vol = vol[:vol.find("\n}")]
    c.cierto('_pvVista === "sugerido"' in vol and "verSugeridoPv(" in vol,
             "y si se estaba en «Que pedir», ahi se queda")

    # EL BOTON QUE NO EXISTE, y no puede aparecer por descuido: mandar en lote es lo
    # unico de esta pantalla que no se puede deshacer desde aqui.
    c.cierto("marcarPedidaPv(" in pantalla, "marcar como enviada sigue existiendo")
    i = pantalla.find("async function generarOrdenesPv(")
    c.cierto("marcarPedidaPv" not in pantalla[i:i + 2600],
             "pero generar en lote NO manda ninguna")

    pintar = pantalla[pantalla.find("function pintarSugeridoPv("):
                      pantalla.find("async function generarOrdenesPv(")]
    c.cierto("f.proveedor_id || 0}|${f.departamento" in pintar,
             "y se agrupa por proveedor Y bodega, que es lo que hace una orden")
    # LA CUENTA, no la frase. «no tienen proveedor en la ficha» tambien esta escrito en
    # el comentario que explica el bloque, asi que buscarla a secas pasaba igual con el
    # aviso borrado. Lo destapo deshacerlo. Se busca lo que SOLO existe si el aviso se
    # dibuja: la suma de los productos y la de su plata.
    c.cierto("huerfanos.reduce((n, g) => n + g.filas.length, 0)" in pintar,
             "el aviso cuenta cuantos productos no se pueden pedir")
    c.cierto("huerfanos.reduce((n, g) => n + g.costo, 0)" in pintar,
             "y cuanto valen: sin la cifra, nadie sabe que es la tarea mas rentable")


# ---------------------------------------------------------------------------
# El correo de salida: la orden se manda sola al generarla
# ---------------------------------------------------------------------------

def el_correo_lo_manda_el_script_y_nadie_mas(c):
    """UNA SOLA FORMA DE MANDAR UNA ORDEN, y es el script de Google.

    HUBO UN BOTON DE MANDAR A MANO mientras el script no existia: abria Gmail con la orden
    escrita en el cuerpo y bajaba el PDF aparte para arrastrarlo. Con el envio automatico
    andando, ese boton es un segundo camino que manda OTRA COSA —texto sin adjunto, y sin
    dejar el paso «Enviada por correo»—, asi que lo que lograria es que una orden saliera
    dos veces sin que el sistema se entere de ninguna. Lo pidio el lodge: «eliminar el
    boton de mandar por correo, ya no es funcional».

    Se intento ademas mandarlo desde el servidor por SMTP y se quito entero: pedia una
    contraseña de correo que el lodge no tiene, y codigo que espera una credencial que no
    va a llegar es codigo muerto."""
    conn, _, _ = _importar()
    conn.close()
    import main
    import proveeduria as pv

    # LAS DOS DIRECCIONES, Y SEPARADAS: una se imprime para que el proveedor responda y
    # la otra es a donde se manda la orden generada. Hoy son la misma cuenta.
    cfg = pv.cargar_config()
    c.igual(cfg["correo"], "proveduria.cwl@gmail.com",
            "el correo que ve el proveedor en la orden")
    c.igual(cfg["correo_ordenes"], "proveduria.cwl@gmail.com",
            "y a donde se manda la orden generada")
    c.cierto("correo_ordenes" in pv.CONFIG_POR_DEFECTO,
             "son dos campos y no uno: el dia que cambie uno, el otro se queda")

    d = main.proveeduria_compras(user=USUARIO)
    c.igual(d["config"]["correo_ordenes"], "proveduria.cwl@gmail.com",
            "la pantalla sigue sabiendo a donde se manda")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    # EL BOTON DE MANDAR A MANO YA NO ESTA, ni el suyo ni nada de lo que usaba.
    for resto in ("mandarOrdenPorCorreoPv", "mail.google.com/mail/?view=cm",
                  "Mandar por correo"):
        c.cierto(resto not in pantalla, f"no queda «{resto}» en la pantalla")
    # PERO EL PDF SE QUEDA: hace falta para imprimirla, archivarla o mandarla aparte.
    c.cierto("PDF para el proveedor" in pantalla, "el PDF se puede seguir bajando")

    # Y NO QUEDA NADA DEL ENVIO AUTOMATICO que se intento y se quito.
    c.cierto(not os.path.exists(
        os.path.join(RAIZ, "backend", "correo.py")), "el modulo de SMTP ya no existe")
    for resto in ("estadoCorreoSalida", "probarCorreoSalida", "Correo de salida"):
        c.cierto(resto not in pantalla, f"ni «{resto}» en la pantalla")


def la_orden_generada_por_error_se_puede_borrar(c):
    """LO PIDIO EL LODGE despues de que una tanda saliera sola: «la opcion de eliminar una
    orden de compra que se genero por error».

    HACE FALTA PORQUE EL SUGERIDO GENERA EN LOTE: se aprieta un boton y nacen varias
    ordenes de una vez. Sin forma de deshacerlo, una tanda equivocada se queda para
    siempre ensuciando los pendientes y el «en camino» de cada bodega — que es justo lo
    que despues hace que no se pida lo que si hace falta."""
    conn, _, _ = _importar()
    import proveeduria as pv

    prov = _proveedor(conn)
    antes = pv.cuantas_ordenes(conn)
    o = pv.crear_orden_compra(conn, prov, "F&B",
                              [{"codigo": "ARSU", "cantidad": 9, "precio": "3200"}],
                              solicitado_por="Alejandro", usuario="bodega")
    # EL «EN CAMINO» SUBE AL CREARLA, que es la razon de ser de esto: una orden fantasma
    # le dice a la bodega que vienen 9 kilos de arroz que no viene nadie a traer.
    en_camino = {f["codigo"]: f["en_camino"]
                 for f in pv.existencias(conn, departamento="F&B")}["ARSU"]
    borrada = pv.borrar_orden(conn, o["id"])
    c.igual(borrada["numero"], o["numero"], "dice cual borro")
    c.igual(pv.orden(conn, o["id"]), None, "y la orden ya no esta")
    c.igual(pv.cuantas_ordenes(conn), antes, "la lista queda como estaba")
    c.igual({f["codigo"]: f["en_camino"]
             for f in pv.existencias(conn, departamento="F&B")}["ARSU"],
            en_camino - 9, "y el «en camino» de la bodega baja: eso es lo que se arregla")
    # NI UNA FILA SUELTA. Las lineas no se ven desde ninguna pantalla cuando su documento
    # ya no esta —las consultas pasan por pv_documento—, asi que dejarlas no rompe nada
    # hoy: solo engorda la base en silencio y espera a la consulta que no haga el JOIN.
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE documento_id = ?",
                         (o["id"],)).fetchone()[0], 0, "no quedan lineas huerfanas")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_documento WHERE id = ?",
                         (o["id"],)).fetchone()[0], 0, "ni la cabecera")

    # LO QUE YA ENTRO AL INVENTARIO NO SE BORRA. Esa mercaderia esta en un estante:
    # borrar la orden no la saca de ahi, solo borra de donde salio.
    o2 = pv.crear_orden_compra(conn, prov, "F&B",
                               [{"codigo": "ARSU", "cantidad": 3, "precio": "3200"}],
                               usuario="bodega")
    stock_antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    pv.recibir(conn, o2["id"], usuario="bodega")
    try:
        pv.borrar_orden(conn, o2["id"])
        c.cierto(False, "una orden recibida no se deberia poder borrar")
    except ValueError as e:
        c.cierto("ajuste de inventario" in str(e),
                 "se explica que para eso esta el ajuste, en vez de decir que no")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], stock_antes + 3,
            "y el stock sigue estando, que es lo que no se podia perder")

    # LAS DE LA HOJA TAMPOCO: ahi la verdad la lleva la hoja, y la proxima importacion la
    # traeria de vuelta.
    de_la_hoja = conn.execute(
        "SELECT id FROM pv_documento WHERE tipo = ? AND origen = ? LIMIT 1",
        (pv.TIPO_COMPRA, pv.ORIGEN_HOJA)).fetchone()
    c.cierto(de_la_hoja is not None, "hay ordenes de la hoja con las que probarlo")
    try:
        pv.borrar_orden(conn, de_la_hoja[0])
        c.cierto(False, "una orden de la hoja no se deberia poder borrar")
    except ValueError as e:
        c.cierto("hoja" in str(e).lower(), "se dice que se corrige en la hoja")

    # SE LLEVA LAS PRUEBAS Y SUS ARCHIVOS: una foto colgada de una orden que ya no existe
    # no la encuentra nadie y ocupa el volumen para siempre.
    import proveeduria_adjuntos as pva
    o3 = pv.crear_orden_compra(conn, prov, "F&B",
                               [{"codigo": "ARSU", "cantidad": 2, "precio": "3200"}],
                               usuario="bodega")
    o3, _ = pv.avanzar_paso(conn, o3["id"], paso="En Hacienda", usuario="bodega")
    paso_id = o3["paso_dado"]
    adj = pva.guardar(conn, paso_id, JPEG_DE_UN_PIXEL, "factura", "bodega")
    ruta = pva.ruta_de(pva.fila(conn, adj["id"]))
    c.cierto(ruta and os.path.exists(ruta), "la prueba esta en el disco")
    pv.borrar_orden(conn, o3["id"])
    c.igual(pva.fila(conn, adj["id"]), None, "al borrar la orden, la fila de la prueba se va")
    c.cierto(not os.path.exists(ruta), "y el archivo tambien, no se queda ocupando sitio")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_paso WHERE documento_id = ?",
                         (o3["id"],)).fetchone()[0], 0, "ni queda el paso huerfano")

    # Y LA PANTALLA: el boton, y que pregunte diciendo lo que hace falta saber.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("Borrar orden" in pantalla, "el boton existe")
    fn = pantalla[pantalla.find("async function borrarOrdenPv("):]
    fn = fn[:fn.find("\n// CERRAR EL FALTANTE")]
    # «if (!confirm(» y no solo «confirm(»: lo que importa es que la respuesta FRENE el
    # borrado. Un confirm cuyo resultado no se mira es una pregunta decorativa, y la
    # prueba pasaba igual con el borrado desatado.
    c.cierto("if (!confirm(" in fn, "la respuesta frena el borrado, no solo pregunta")
    c.cierto(fn.find("if (!confirm(") < fn.find("method: \"DELETE\""),
             "y pregunta ANTES de borrar")
    # QUE YA SE LE HAYA MANDADO AL PROVEEDOR CAMBIA LO QUE HAY QUE HACER DESPUES —borrarla
    # aqui no le avisa a nadie— y es justo lo que no se ve mirando la lista.
    c.cierto("Enviada por correo" in fn, "y mira si ya se le mando al proveedor")
    c.cierto("hay que llamarlo" in fn, "para decir que eso hay que resolverlo por telefono")
    # SIN ESTO LA SIGUIENTE PRUEBA NO PUEDE EMPEZAR: base_limpia borra el archivo, y en
    # Windows no se borra un archivo con una conexion abierta. No se noto mientras la
    # prueba de al lado no abria base.
    conn.close()


def _excel_de_conteo(hojas):
    """Un .xlsx de conteo fisico como el que haria alguien en bodega.

    `hojas` es {nombre_pestaña: [fila, ...]} y la primera fila es el encabezado. Se
    construye aqui en vez de guardar un archivo de ejemplo: asi la prueba dice en su
    propio texto que forma tiene que aceptar el lector.
    """
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    for nombre, filas in hojas.items():
        ws = wb.create_sheet(title=nombre)
        for fila in filas:
            ws.append(fila)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def la_nota_de_credito_se_escribe_en_cantidades(c):
    """LO PIDIO EL LODGE: «a la hora de ejecutar una nota de credito es mejor colocar la
    cantidad faltante o rechazada en cantidades, no en montos; el monto debe aparecer
    despues, segun el precio».

    QUIEN RECLAMA TIENE DELANTE TRES SACOS QUE NO LLEGARON, no ₡9.600. Escribir la plata
    directamente obliga a hacer una multiplicacion a mano -- que es donde se equivoca
    cualquiera y nadie lo revisa despues-- y deja una nota que seis meses mas tarde no se
    puede discutir con el proveedor, porque no dice de que era.

    LA MULTIPLICACION LA HACE EL SERVIDOR. Hecha tambien en el navegador, el dia que una
    cambiara habria dos respuestas para cuanto se le debe al proveedor, y la que se
    guarda es la del servidor: la pantalla estaria mintiendo sin que nadie lo notara."""
    conn, _, _ = _importar()
    import proveeduria as pv

    # Una orden de 10 sacos a ₡3.200 de la que llegan 7.
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 10, "precio": "3200"}],
                              usuario="bodega")
    pv.marcar_pedida(conn, o["id"])
    linea = pv.orden(conn, o["id"])["lineas"][0]
    pv.avanzar_paso(conn, o["id"], "Recibido",
                    lineas=[{"id": linea["id"], "cantidad": 7}], usuario="bodega")
    d = pv.orden(conn, o["id"])
    c.igual(d["lineas"][0]["diferencia"], 3, "faltaron 3")

    # SE ACREDITA EN CANTIDADES y el monto sale del precio: 3 x 3.200 = 9.600.
    d2 = pv.registrar_credito(conn, o["id"], tipo="NOTA", numero="NC-1",
                              lineas=[{"id": linea["id"], "cantidad": 3}],
                              usuario="proveeduria")
    c.igual(d2["acreditado"], 960000, "el monto sale de multiplicar por el precio")
    c.igual(d2["total_a_pagar"], 3200 * 100 * 10 - 960000,
            "y se rebaja de lo que hay que pagar")

    # Y QUEDA ESCRITO QUE SE ACREDITO, no solo cuanto: es lo que el proveedor va a
    # discutir, y una nota por «₡9.600» no se puede revisar seis meses despues.
    paso = [p for p in d2["pasos"] if p["paso"] == "Nota de crédito"][0]
    c.igual(len(paso["lineas"]), 1, "la nota deja su desglose")
    c.igual(paso["lineas"][0]["codigo"], "ARSU", "con el producto")
    c.igual(paso["lineas"][0]["cantidad"], 3, "y la cantidad acreditada")

    # NO SE ACREDITA MAS DE LO QUE SE PIDIO: seria una nota por mercaderia que nunca
    # estuvo en la orden.
    o2 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 5, "precio": "3200"}],
                               usuario="bodega")
    l2 = pv.orden(conn, o2["id"])["lineas"][0]
    pv.avanzar_paso(conn, o2["id"], "Recibido",
                    lineas=[{"id": l2["id"], "cantidad": 1}], usuario="bodega")
    try:
        pv.registrar_credito(conn, o2["id"], tipo="NOTA",
                             lineas=[{"id": l2["id"], "cantidad": 9}], usuario="x")
        c.cierto(False, "no deberia dejar acreditar mas de lo pedido")
    except ValueError as e:
        c.cierto("más de lo que se pidió" in str(e), "se explica por que no")

    # UNA LINEA DE OTRA ORDEN TAMPOCO: el monto saldria de un precio que no es el de esta.
    try:
        pv.registrar_credito(conn, o2["id"], tipo="NOTA",
                             lineas=[{"id": linea["id"], "cantidad": 1}], usuario="x")
        c.cierto(False, "una linea de otra orden no deberia entrar")
    except ValueError as e:
        c.cierto("no es de esta orden" in str(e), "se dice que no es de esta orden")

    # SIN PRECIO NO SE INVENTA UNO: la nota saldria corta y nadie lo notaria.
    o3 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 4}], usuario="bodega")
    conn.execute("UPDATE pv_movimiento SET valor_unitario = NULL WHERE documento_id = ?",
                 (o3["id"],))
    conn.commit()
    l3 = pv.orden(conn, o3["id"])["lineas"][0]
    pv.avanzar_paso(conn, o3["id"], "Recibido",
                    lineas=[{"id": l3["id"], "cantidad": 1}], usuario="bodega")
    try:
        pv.registrar_credito(conn, o3["id"], tipo="NOTA",
                             lineas=[{"id": l3["id"], "cantidad": 3}], usuario="x")
        c.cierto(False, "sin precio no se deberia poder sacar el monto")
    except ValueError as e:
        c.cierto("no tienen precio" in str(e), "se dice que falta el precio")
    conn.close()

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("pv-cr-monto" not in pantalla,
             "la pantalla ya no pide un monto escrito a mano")
    c.cierto('class="pv-cr-cant"' in pantalla, "pide la cantidad por producto")
    c.cierto("A acreditar" in pantalla, "con su columna")
    c.cierto('value="${l.diferencia}"' in pantalla,
             "precargada con lo que falto, que es el caso normal")
    fn = pantalla[pantalla.find("async function registrarCreditoPv("):]
    fn = fn[:fn.find("\nasync function")]
    c.cierto("lineas," in fn, "y manda las cantidades")
    # NO MANDA PLATA. La cuenta la hace el servidor con el precio de cada linea, que es
    # donde vive el precio.
    c.cierto('val("pv-cr-monto")' not in fn and "monto:" not in fn,
             "no manda ningun monto: la cuenta la hace el servidor")
    # Y EL ADELANTO DE LA PANTALLA ES SOLO ESO, un adelanto para ver mientras se escribe.
    c.cierto("function totalCreditoPv(" in pantalla,
             "la pantalla adelanta el monto mientras se escribe")


def la_cuenta_se_busca_escribiendo(c):
    """LO PIDIO EL LODGE: «en la parte donde despliega las cuentas a elegir aplica la
    funcion de busqueda con solo escribir las letras del nombre».

    EL PLAN DE CUENTAS DEL LODGE SON RENGLONES LARGOS -- «50000 - Cost of Sale - F&B» -- y
    en un desplegable eso es bajar con la rueda leyendo uno por uno. Escribiendo «sale»
    quedan tres."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto('<datalist id="pv-l-cuentas">' in pantalla,
             "las cuentas van en una lista que el navegador filtra al escribir")
    c.cierto('list="pv-l-cuentas"' in pantalla, "y el campo la usa")
    c.igual(pantalla.count('<datalist id="pv-l-cuentas">'), 1,
            "la lista se escribe una sola vez")

    fn = pantalla[pantalla.find("function cuentaDeOrdenPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("includes(texto.toLowerCase())" in fn,
             "escribir un pedazo alcanza si no hay dudas")
    # LO QUE NO COINCIDE SE AVISA. Vaciarlo en silencio porque alguien escribio «5000» en
    # vez de «50000 - …» dejaria la linea sin cuenta y nadie lo notaria hasta cerrar el
    # mes.
    c.cierto("avisar(" in fn, "y lo que no coincide se avisa, no se vacia callado")
    c.cierto("escribí un poco más" in fn,
             "diciendo que hace falta escribir mas cuando hay varias")


def _segunda_cuenta(conn):
    conn.execute("INSERT INTO pv_cuenta (codigo, grupo, nombre, detalle) VALUES (?,?,?,?)",
                 ("51000 - Cost of Sale - Bar", "BAR", "51000", "Detalle"))
    conn.commit()
    return [r[0] for r in conn.execute("SELECT id FROM pv_cuenta ORDER BY codigo")]


def la_cuenta_es_una_para_toda_la_orden(c):
    """LO PIDIO EL LODGE, 2026-12-28: «que la cuenta a elegir no sea por producto, sino
    una sola cuenta para toda la orden».

    Se sigue guardando en cada linea —ahi la leen Controles y el PDF—, pero se elige una
    vez y vale para todas, aunque alguna linea traiga otra."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    f_b, bar = _segunda_cuenta(conn)
    conn.close()
    import main

    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B", "cuenta_id": bar,
         "lineas": [{"codigo": "ARSU", "cantidad": 2},
                    {"codigo": "KALE", "cantidad": 3, "cuenta_id": f_b},
                    {"codigo": "MIXTO", "cantidad": 1}]}, user=USUARIO)
    lineas = main.proveeduria_ver_compra(r["orden"]["id"], user=USUARIO)["lineas"]
    c.igual(len(lineas), 3, "las tres lineas entran")
    c.igual({l["cuenta_id"] for l in lineas}, {bar},
            "todas llevan la cuenta de la orden, aunque una traia otra")
    c.igual({l["cuenta"] for l in lineas}, {"51000 - Cost of Sale - Bar"},
            "y es la que sale en la orden y en el PDF")

    # Sin cuenta de la orden, sigue valiendo la de cada linea: es lo que manda el lote
    # del pedido sugerido.
    r2 = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B",
         "lineas": [{"codigo": "ARSU", "cantidad": 2, "cuenta_id": f_b},
                    {"codigo": "KALE", "cantidad": 1}]}, user=USUARIO)
    l2 = main.proveeduria_ver_compra(r2["orden"]["id"], user=USUARIO)["lineas"]
    c.igual(sorted([l["cuenta_id"] or 0 for l in l2]), sorted([f_b, 0]),
            "sin cuenta de orden, cada linea conserva la suya (o ninguna)")

    # Una cuenta que no existe se rechaza: no se guarda una orden con la cuenta rota.
    try:
        main.proveeduria_crear_compra(
            {"proveedor_id": prov, "departamento": "F&B", "cuenta_id": 999999,
             "lineas": [{"codigo": "ARSU", "cantidad": 1}]}, user=USUARIO)
        c.cierto(False, "una cuenta inexistente tenia que rechazarse")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 400, "una cuenta inexistente da 400")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    fn = pantalla[pantalla.find("function pintarNuevaCompraPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("pv-l-cuentas" not in fn and "<th>Cuenta</th>" not in fn,
             "la tabla de lineas ya no tiene una columna de cuenta")
    ab = pantalla[pantalla.find("function abrirNuevaCompraPv("):]
    ab = ab[:ab.find("\n}")]
    c.cierto('id="pv-nc-cuenta" list="pv-l-cuentas"' in ab,
             "la cuenta se elige una vez, en la cabecera de la orden")
    g = pantalla[pantalla.find("async function guardarNuevaCompraPv("):]
    g = g[:g.find("\n}")]
    c.cierto("cuenta_id: n.cuenta_id" in g, "y se manda con la orden")
    c.cierto("cuenta_id: l.cuenta_id" not in g, "no por linea")


def la_orden_a_medio_armar_queda_como_borrador(c):
    """LO PIDIO EL LODGE, 2026-12-28: «cuando se esta creando una orden y por alguna razon
    no se termine o se cambie a otra pestaña del sistema, necesito que se guarde como un
    borrador para seguir trabajandola posterior, no que se pierda la informacion»."""
    conn, _, _ = _importar()
    prov = _proveedor(conn)
    _, bar = _segunda_cuenta(conn)
    ordenes_antes = conn.execute("SELECT COUNT(*) FROM pv_documento").fetchone()[0]
    conn.close()
    import main

    ana = _usuario_con(usuario="ana", proveeduria="escribir")
    luis = _usuario_con(usuario="luis", proveeduria="escribir")
    datos = {"proveedor": prov, "depto": "F&B", "quien": "Chef", "obs": "urgente",
             "cuenta_id": bar,
             "lineas": [{"codigo": "ARSU", "descripcion": "Arroz Sushi", "unidad": "KG",
                         "stock": 4, "cantidad": "5", "precio": "3200"},
                        # Una cantidad a medio escribir es parte del borrador.
                        {"codigo": "KALE", "descripcion": "Kale", "cantidad": "",
                         "precio": ""}]}
    b = main.proveeduria_guardar_borrador({"datos": datos}, user=ana)["borrador"]
    c.cierto(b["id"], "el borrador se guarda")
    c.igual(b["proveedor"], "BELCA", "con el nombre del proveedor para la lista")
    c.igual(b["lineas"], 2, "y cuantas lineas lleva")

    # VUELVE AL ABRIR ÓRDENES DE COMPRA, con todo lo escrito.
    lista = main.proveeduria_compras(user=ana)["borradores"]
    c.igual([x["id"] for x in lista], [b["id"]], "sale en la lista de quien lo empezo")
    d = lista[0]["datos"]
    c.igual((d["proveedor"], d["depto"], d["quien"], d["obs"], d["cuenta_id"]),
            (prov, "F&B", "Chef", "urgente", bar), "con proveedor, bodega, quien, notas y cuenta")
    c.igual([(l["codigo"], l["cantidad"], l["precio"]) for l in d["lineas"]],
            [("ARSU", "5", "3200"), ("KALE", "", "")], "y cada linea tal cual se dejo")

    # NO ES UNA ORDEN: no tiene numero ni cuenta como «en camino».
    conn = comun.conexion()
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_documento").fetchone()[0], ordenes_antes,
            "un borrador no crea ninguna orden")
    conn.close()

    # Seguir escribiendo actualiza el MISMO borrador, no uno nuevo.
    datos["lineas"][1]["cantidad"] = "2"
    b2 = main.proveeduria_guardar_borrador({"id": b["id"], "datos": datos}, user=ana)["borrador"]
    c.igual(b2["id"], b["id"], "seguir escribiendo actualiza el mismo borrador")
    c.igual(len(main.proveeduria_compras(user=ana)["borradores"]), 1, "y no lo duplica")

    # ES DE QUIEN LO EMPEZÓ. Luis no lo ve, y si intenta escribir sobre ese id no lo toca.
    c.igual(main.proveeduria_compras(user=luis)["borradores"], [],
            "otra persona no ve los borradores ajenos")
    otro = main.proveeduria_guardar_borrador(
        {"id": b["id"], "datos": {"proveedor": prov, "lineas": []}}, user=luis)["borrador"]
    c.cierto(otro["id"] != b["id"], "escribir sobre un id ajeno crea uno propio")
    c.igual(main.proveeduria_compras(user=ana)["borradores"][0]["lineas"], 2,
            "y el de Ana queda intacto")
    try:
        main.proveeduria_borrar_borrador(b["id"], user=luis)
        c.cierto(False, "Luis no tenia que poder descartar el borrador de Ana")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 404, "descartar uno ajeno da 404")
    main.proveeduria_borrar_borrador(otro["id"], user=luis)

    # UNA ORDEN QUE REBOTA NO SE LLEVA EL BORRADOR: lo escrito sigue para corregirlo.
    try:
        main.proveeduria_crear_compra(
            {"proveedor_id": prov, "departamento": "F&B", "borrador_id": b["id"],
             "lineas": [{"codigo": "NOEXISTE", "cantidad": 1}]}, user=ana)
        c.cierto(False, "un codigo inexistente tenia que rebotar")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 400, "la orden con un error rebota")
    c.igual(len(main.proveeduria_compras(user=ana)["borradores"]), 1,
            "y el borrador sigue ahi")

    # LA ORDEN QUE SALE DEL BORRADOR SE LO LLEVA, con todo lo que traia.
    r = main.proveeduria_crear_compra(
        {"proveedor_id": prov, "departamento": "F&B", "borrador_id": b["id"],
         "cuenta_id": bar, "solicitado_por": "Chef", "observaciones": "urgente",
         "lineas": [{"codigo": "ARSU", "cantidad": "5", "precio": "3200"},
                    {"codigo": "KALE", "cantidad": "2"}]}, user=ana)
    c.igual(r["orden"]["estado"], "Solicitado", "la orden se crea")
    c.igual(main.proveeduria_compras(user=ana)["borradores"], [],
            "y el borrador desaparece al crearla")
    try:
        main.proveeduria_borrar_borrador(b["id"], user=ana)
        c.cierto(False, "el borrador ya no tenia que existir")
    except Exception as e:
        c.igual(getattr(e, "status_code", None), 404, "ya no existe")

    # Descartar a mano tambien lo borra.
    b3 = main.proveeduria_guardar_borrador({"datos": datos}, user=ana)["borrador"]
    main.proveeduria_borrar_borrador(b3["id"], user=ana)
    c.igual(main.proveeduria_compras(user=ana)["borradores"], [], "descartar lo borra")


def la_tabla_de_borradores_nace_en_una_base_que_ya_existia(c):
    """Producción arranca con su base de siempre: la tabla nueva tiene que aparecer al
    migrar, sin borrar nada."""
    conn, _, _ = _importar()
    conn.execute("DROP TABLE IF EXISTS pv_borrador_compra")
    conn.commit()
    ordenes = conn.execute("SELECT COUNT(*) FROM pv_documento").fetchone()[0]
    conn.close()
    import init_db
    init_db.init_db(reset=False)
    conn = comun.conexion()
    c.cierto(conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'pv_borrador_compra'")
             .fetchone(), "la tabla aparece al migrar")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_documento").fetchone()[0], ordenes,
            "y lo que habia sigue ahi")
    conn.close()
    import main
    b = main.proveeduria_guardar_borrador({"datos": {"lineas": []}, }, user=USUARIO)
    c.cierto(b["borrador"]["id"], "y se puede guardar un borrador enseguida")


def la_pantalla_guarda_el_borrador_mientras_se_escribe(c):
    """La ventana se cierra por muchos caminos —Cerrar, tocar fuera, Esc, otra pantalla
    que cierra todas las ventanas—. Si el borrador se guardara solo al apretar «Cerrar»,
    los otros caminos seguirian perdiendo lo escrito."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    def fn(nombre):
        t = pantalla[pantalla.find(nombre):]
        return t[:t.find("\n}")]

    ab = fn("function abrirNuevaCompraPv(")
    for campo in ("pv-nc-prov", "pv-nc-depto", "pv-nc-quien", "pv-nc-obs"):
        trozo = ab[ab.find(f'id="{campo}"'):]
        trozo = trozo[:trozo.find(">")]
        c.cierto("guardarBorradorCompraPvLuego()" in trozo,
                 f"{campo} se guarda en el borrador al cambiar")
    c.cierto("cerrarNuevaCompraPv()" in ab and "fondo.remove()" not in ab,
             "tocar fuera de la ventana pasa por el cierre que guarda")
    for nombre in ("function agregarLineaCompraPv(", "function campoLineaCompraPv(",
                   "function quitarLineaCompraPv(", "function cuentaDeOrdenPv("):
        c.cierto("guardarBorradorCompraPvLuego()" in fn(nombre),
                 f"{nombre} guarda el borrador")
    pinta = fn("function pintarNuevaCompraPv(")
    c.cierto("oninput=\"campoLineaCompraPv" in pinta and "onchange=\"campoLineaCompraPv" not in pinta,
             "la cantidad se toma al escribirla, no al salir del campo")

    # EL GUARDADO LEE DEL ESTADO, NO DEL FORMULARIO: cuando corre, la ventana puede ya
    # no existir (Esc la quita sin preguntar).
    g = fn("function guardarBorradorCompraPv(")
    c.cierto("getElementById(\"pv-nc-" not in g.replace('getElementById("pv-nc-guardado")', ""),
             "el guardado no lee los campos de la ventana")
    c.cierto("_pvBorradorCola" in g, "los guardados van en fila: no nacen dos borradores")

    # CREAR LA ORDEN CIERRA EL BORRADOR ANTES de mandarla.
    cr = fn("async function guardarNuevaCompraPv(")
    i, j = cr.find("n.terminada = true"), cr.find("/api/proveeduria/compras")
    c.cierto(0 < i < j, "el borrador se cierra antes de mandar la orden")
    c.cierto("borrador_id: n.borrador_id" in cr, "y la orden dice de que borrador sale")
    c.cierto("n.terminada = false" in cr, "si la orden rebota, el borrador sigue vivo")

    # SI NO SE PUDO GUARDAR, NO SE CIERRA.
    ce = fn("async function cerrarNuevaCompraPv(")
    i, j = ce.find("if (n.sinGuardar)"), ce.rfind('getElementById("modal-pv-nueva")?.remove()')
    c.cierto(0 < i < j, "sin guardar, la ventana no se cierra")

    # Y LOS BORRADORES SE VEN DONDE SE ARMAN LAS ÓRDENES.
    c.cierto("borradoresComprasHtml(d)" in fn("function pintarComprasPv("),
             "la lista de ordenes enseña los borradores")
    lista = fn("function borradoresComprasHtml(")
    c.cierto("abrirNuevaCompraPv(" in lista and "descartarBorradorCompraPv(" in lista,
             "con Seguir y Descartar")


def el_estado_de_la_orden_cambia_con_el_avance(c):
    """LO PIDIO EL LODGE mandando una captura: una orden decia «pedida al proveedor» y no
    cambiaba. «Necesito que ese estado vaya cambiando segun el avance».

    LA PANTALLA NOMBRABA TRES ESTADOS DE LOS QUE HAY, con una escalera de «if», y todo lo
    demas caia en «solicitada». O sea que una orden ya verificada en Hacienda se enseñaba
    como si nadie la hubiera tocado -- lo contrario de lo que el estado tiene que decir.
    Las etiquetas salen ahora de la misma lista que los estados, en el servidor: escritas
    en los dos sitios, agregar o quitar un estado obliga a acordarse de dos, y no paso."""
    conn, _, _ = _importar()
    conn.close()
    import main
    import proveeduria as pv

    # NINGUN ESTADO SE QUEDA SIN NOMBRE. Es lo que fallaba.
    for estado in pv.ESTADOS:
        c.cierto(pv.ETIQUETA_DE_ESTADO.get(estado),
                 f"«{estado}» tiene como se llama en la pantalla")
    c.igual(sorted(pv.ETIQUETA_DE_ESTADO), sorted(pv.ESTADOS),
            "y no sobra ninguno: las dos listas son la misma")

    d = main.proveeduria_compras(user=USUARIO)
    c.igual(d["etiquetas"], dict(pv.ETIQUETA_DE_ESTADO),
            "la pantalla las recibe del servidor")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    fn = pantalla[pantalla.find("function estadoCompraPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("etiquetas[o.estado]" in fn, "y las usa, en vez de una escalera de «if»")
    # LA ESCALERA ERA EL ERROR: con ella, el estado que nadie escribio se lee como el
    # primero de todos.
    c.cierto('"solicitada"' not in fn,
             "sin ningun nombre de estado escrito a mano en el navegador")
    c.cierto("Recibida a medias" in fn,
             "salvo «a medias», que no es un estado sino una mezcla de dos")


def el_paso_de_facturada_ya_no_existe(c):
    """LO PIDIO EL LODGE: «en esa linea de trazabilidad hay que eliminar el paso de
    facturada».

    Y TIENE RAZON: la factura llega por correo dias antes o viene en la mano del
    transportista, asi que el paso se salteaba casi siempre y una orden podia estar
    verificada en Hacienda sin haber pasado por el. Un paso que se saltea no mide nada, y
    encima hacia que el camino enseñara cuatro casillas donde solo tres son sitios de
    verdad.

    QUITARLO DEJABA UN PROBLEMA CON FECHA: una linea guardada en «Facturada» queda en un
    estado que ya no esta en la lista, y entonces el sistema no sabe cuan avanzada esta --
    la pantalla la pinta fuera del camino y el boton del paso siguiente no aparece."""
    conn, _, _ = _importar()
    import proveeduria as pv
    import init_db

    c.cierto("Facturada" not in pv.ESTADOS, "no esta entre los estados")
    c.cierto("Facturada" not in pv.PASOS, "ni entre los pasos que se dan")
    c.cierto("Facturada" not in pv.PERMISO_DE_CADA_PASO, "ni pide ningun permiso")
    c.igual(pv._posicion("Facturada"), -1, "y no tiene sitio en el camino")

    # EL NUMERO DE FACTURA NO SE PERDIO, que es lo unico que ese paso aportaba: se sigue
    # escribiendo al dar cualquier paso, y es por donde se busca cuando hay que reclamar.
    o = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                              [{"codigo": "ARSU", "cantidad": 3}], usuario="bodega")
    o2, _ = pv.avanzar_paso(conn, o["id"], "En Hacienda", factura="F-77",
                            usuario="hacienda")
    c.igual(o2["pasos"][0]["factura"], "F-77", "la factura se sigue anotando")
    c.igual(pv.orden(conn, o["id"])["factura"], "F-77", "y queda en la orden")

    # LA MIGRACION: una linea que quedo en «Facturada» vuelve a «Pendiente de Ingreso».
    # Hacia atras y no hacia adelante: «Facturada» queria decir que llego el papel, no que
    # alguien hubiera visto la mercaderia, asi que moverla a «En Hacienda» seria dar por
    # hecha una verificacion fisica que nadie hizo.
    o3 = pv.crear_orden_compra(conn, _proveedor(conn), "F&B",
                               [{"codigo": "ARSU", "cantidad": 2}], usuario="bodega")
    conn.execute("UPDATE pv_movimiento SET estado = 'Facturada' WHERE documento_id = ?",
                 (o3["id"],))
    conn.commit()
    c.igual(pv.orden(conn, o3["id"])["paso"], -1,
            "una linea en «Facturada» queda fuera del camino: ese es el problema")
    init_db._sacar_el_paso_de_facturada(conn)
    d = pv.orden(conn, o3["id"])
    c.igual(d["estado"], "Pendiente de Ingreso", "la migracion la devuelve al camino")
    c.cierto(d["paso"] >= 0, "y vuelve a tener sitio, asi que se le puede dar el siguiente")
    conn.close()


def la_prueba_del_envio_por_correo_es_el_pdf_de_la_orden(c):
    """LO PIDIO EL LODGE: «en el estado de enviada por correo, en la evidencia cargue el
    pdf de la orden de compra y no solicite la prueba».

    Y ES LO CORRECTO: ese PDF es literalmente el archivo que se le mando al proveedor.
    Pedir que alguien suba una prueba de eso es pedirle que fotografie un documento que el
    sistema genera -- y mientras nadie lo haga, el paso se enseña en rojo como «sin
    prueba», que es mentira: la prueba existe y la tiene el sistema."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    i = pantalla.find("UN PASO SIN PRUEBA SE DICE")
    c.cierto(i > 0, "la celda de la prueba existe")
    celda = pantalla[i:pantalla.find("</tr>", i)]
    c.cierto('p.paso === "Enviada por correo"' in celda,
             "el envio por correo se trata aparte")
    c.cierto("PDF de la orden" in celda, "y ofrece el PDF de la orden como su prueba")
    c.cierto("descargarOrdenPv(" in celda, "que es el mismo que se le mando al proveedor")
    # Y NO PIDE NADA MAS: los botones de adjuntar no salen en ese paso.
    j = celda.find('p.paso !== "Enviada por correo"')
    c.cierto(j > 0, "los botones de subir prueba no salen en ese paso")
    c.cierto(celda.find("agregarPruebaPv(") > j,
             "o sea que adjuntar queda detras de esa condicion")


def el_conteo_fisico_se_sube_desde_un_excel(c):
    """LO PIDIO EL LODGE: «que se pueda cargar o importar el inventario real mediante un
    excel para actualizar las existencias y llevar el inventario al dia».

    NO ES LA IMPORTACION DE LA HOJA. Aquella reemplaza el catalogo y el historial; esta no
    toca ni una ficha: entra como un AJUSTE INVENTARIO por bodega, con su documento, su
    fecha y su diferencia por linea. O sea que despues se puede ver quien puso el
    inventario en ese numero y contra que.

    Y SE LEE EL ARCHIVO COMO VENGA. Un conteo se hace en papel y se pasa a Excel a las
    once de la noche: pedirle a quien lo hizo que ademas acomode las columnas en un orden
    exacto es conseguir que el archivo no se suba nunca."""
    import tempfile
    conn, _, _ = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    def hay(cod, depto="F&B"):
        return _stock(pv.existencias(conn, departamento=depto)).get(cod)

    arsu_antes = hay("ARSU")

    # UNA PESTAÑA POR BODEGA, con la bodega en el NOMBRE de la pestaña y el prefijo
    # «INV_» que usa la hoja del lodge. Y los encabezados escritos como los escribiria
    # una persona, no como los querria el programa.
    buf = _excel_de_conteo({
        "INV_F&B": [
            ["Código", "Descripción", "Cantidad contada"],
            ["ARSU", "Arroz Sushi", arsu_antes + 6],
            ["108194", "Aceite Canola", 3],
            ["NO-EXISTE", "Algo mal escrito", 5],
            [None, "subtotal", 99],                      # fila de total: se ignora
            ["ARSU-X", "Sin cantidad", None],
        ],
    })
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf.getvalue())
        ruta = tmp.name
    leido = pvx.leer_conteo(ruta)
    os.remove(ruta)

    codigos = {l["codigo"] for l in leido["lineas"]}
    c.cierto("ARSU" in codigos, "lee las lineas del conteo")
    c.cierto(all(l["bodega"] == "F&B" for l in leido["lineas"]),
             "y saca la bodega del nombre de la pestaña, quitandole el «INV_»")
    c.cierto("ARSU-X" not in codigos, "la fila sin cantidad no entra")
    c.cierto(any(r["codigo"] == "ARSU-X" and "sin cantidad" in r["motivo"]
                 for r in leido["rechazos"]),
             "pero vuelve en los rechazos, con su motivo: no se pierde en silencio")
    c.igual(len([l for l in leido["lineas"] if l["codigo"] == ""]), 0,
            "la fila de subtotal no se cuela")

    # LA VISTA PREVIA NO ESCRIBE NADA. Un archivo que reescribe el inventario entero no se
    # aplica a ciegas: un conteo se pasa a Excel de noche, y la columna equivocada o el
    # archivo del mes pasado dejan la bodega en cualquier cosa.
    previa = pv.revisar_conteo(conn, leido["lineas"])
    c.igual(hay("ARSU"), arsu_antes, "revisar NO toca el inventario")
    arsu = [l for l in previa["lineas"] if l["codigo"] == "ARSU"][0]
    c.igual(arsu["hay"], arsu_antes, "dice lo que hay")
    c.igual(arsu["diferencia"], 6, "y cuanto cambiaria")
    # EL CODIGO QUE NO ESTA SE VA A CREAR -- lo eligio el lodge: «todo lo que traiga el
    # archivo»-- PERO SE DICE CUAL, aparte y antes de aplicar. Un codigo que no esta en
    # el catalogo es casi siempre un codigo mal escrito, y crearlo en silencio fabrica un
    # producto fantasma que a partir de ahi parece legitimo. Dicho antes, quien mira lo
    # reconoce enseguida: son tres renglones raros en una lista de mil.
    c.cierto(any(x["codigo"] == "NO-EXISTE" for x in previa["nuevos"]),
             "el codigo que no esta en el catalogo se enseña aparte como producto nuevo")
    c.igual(pv._producto(conn, "NO-EXISTE"), None,
            "y la VISTA PREVIA no lo crea: no escribe nada")
    c.igual([b["bodega"] for b in previa["bodegas"]], ["F&B"], "resume por bodega")

    # Y AHORA SE APLICA.
    r = pv.aplicar_conteo(conn, [l for l in previa["lineas"] if l["diferencia"]],
                          usuario="pruebas")
    c.igual(hay("ARSU"), arsu_antes + 6, "aplicado, el stock queda en lo contado")
    c.igual(len(r["documentos"]), 1, "con un ajuste por bodega")
    c.igual(r["documentos"][0]["bodega"], "F&B", "el de esa bodega")
    # QUEDA COMO UN AJUSTE NORMAL, que es lo que permite revisarlo despues: quien lo hizo,
    # cuando, y contra que.
    doc = pv.documento(conn, r["documentos"][0]["id"])
    c.igual(doc["tipo"], "AJUSTE INVENTARIO", "es un ajuste de inventario de los de siempre")
    c.cierto("Conteo" in (doc["observaciones"] or ""), "y dice que vino de un conteo")

    # Y AL APLICAR SI SE CREA, con la descripcion que traia el archivo.
    nuevo = pv._producto(conn, "NO-EXISTE")
    c.cierto(nuevo is not None, "aplicado, el producto nuevo queda creado")
    c.igual(nuevo["descripcion"], "Algo mal escrito",
            "con la descripcion que traia el archivo")
    c.igual(nuevo["departamento"], "F&B", "y en la bodega donde se conto")
    c.cierto("NO-EXISTE" in r["creados"], "y se dice cual se creo")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["NO-EXISTE"], 5,
            "con su existencia puesta en lo contado")

    # LA FICHA SE PONE AL DIA con lo que traiga el archivo. Lo eligio el lodge.
    buf3 = _excel_de_conteo({
        "INV_F&B": [
            ["Codigo", "Producto", "Unidad", "Precio", "Contado"],
            ["ARSU", "Arroz Sushi Premium", "SACO", "4500", 7],
        ],
    })
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf3.getvalue())
        ruta = tmp.name
    leido3 = pvx.leer_conteo(ruta)
    os.remove(ruta)
    c.igual(leido3["lineas"][0].get("precio"), "4500", "lee el precio si viene")
    previa3 = pv.revisar_conteo(conn, leido3["lineas"])
    cambios = {x["campo"] for x in previa3["lineas"][0]["cambios"]}
    c.igual(cambios, {"descripción", "unidad", "precio"},
            "y dice campo por campo que cambiaria, antes de aplicar")
    c.igual(pv._producto(conn, "ARSU")["descripcion"], "Arroz Sushi",
            "pero la previa sigue sin tocar la ficha")
    pv.aplicar_conteo(conn, previa3["lineas"], usuario="pruebas")
    ficha = pv._producto(conn, "ARSU")
    c.igual(ficha["descripcion"], "Arroz Sushi Premium", "aplicado, la ficha se actualiza")
    c.igual(ficha["unidad"], "SACO", "la unidad tambien")
    c.igual(ficha["valor_unitario"], 450000, "y el precio, en centimos")
    # LO QUE EL ARCHIVO NO TRAE NO SE BORRA: una columna que no vino no quiere decir
    # «vacialo». Sin esta regla, un conteo de solo cantidades borraria el precio de todo.
    antes_prov = ficha["proveedor_id"]
    buf4 = _excel_de_conteo({"INV_F&B": [["Codigo", "Contado"], ["ARSU", 9]]})
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf4.getvalue())
        ruta = tmp.name
    leido4 = pvx.leer_conteo(ruta)
    os.remove(ruta)
    pv.aplicar_conteo(conn, pv.revisar_conteo(conn, leido4["lineas"])["lineas"],
                      usuario="pruebas")
    ficha = pv._producto(conn, "ARSU")
    c.igual(ficha["valor_unitario"], 450000, "un conteo sin columna de precio no lo borra")
    c.igual(ficha["unidad"], "SACO", "ni la unidad")
    c.igual(ficha["proveedor_id"], antes_prov, "ni el proveedor")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARSU"], 9,
            "y la cantidad si se aplica")

    # UNA CELDA VACIA DENTRO DE UNA COLUMNA QUE SI VIENE. Es distinto de que la columna no
    # exista, y es el caso de verdad: el conteo trae columna de precio y alguien la lleno
    # en veinte filas de cuarenta. Esa celda NO quiere decir «borralo» ni «el precio es
    # None»; quiere decir que no se lleno.
    buf5 = _excel_de_conteo({
        "INV_F&B": [
            ["Codigo", "Descripcion", "Precio", "Contado"],
            ["ARSU", None, None, 11],
        ],
    })
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf5.getvalue())
        ruta = tmp.name
    leido5 = pvx.leer_conteo(ruta)
    os.remove(ruta)
    fila5 = leido5["lineas"][0]
    c.cierto("descripcion" not in fila5,
             "la celda vacia no viaja: ni como texto vacio ni como «None»")
    c.cierto("precio" not in fila5, "el precio vacio tampoco")
    previa5 = pv.revisar_conteo(conn, leido5["lineas"])
    c.igual(previa5["lineas"][0]["cambios"], [],
            "asi que no figura como un cambio de ficha")
    pv.aplicar_conteo(conn, previa5["lineas"], usuario="pruebas")
    ficha = pv._producto(conn, "ARSU")
    c.igual(ficha["descripcion"], "Arroz Sushi Premium",
            "y la descripcion queda como estaba, no en «None»")
    c.igual(ficha["valor_unitario"], 450000, "ni el precio se pierde")

    # DOS BODEGAS EN UNA SOLA HOJA, con una columna que las diga. Es la otra forma en que
    # se escribe un conteo, y las dos existen.
    buf = _excel_de_conteo({
        "Conteo": [
            ["BODEGA", "COD.", "Existencia física"],
            ["F&B", "ARSU", 1],
            ["BAR EL BOSQUE", "ARSU", 2],
        ],
    })
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf.getvalue())
        ruta = tmp.name
    leido2 = pvx.leer_conteo(ruta)
    os.remove(ruta)
    c.igual(sorted({l["bodega"] for l in leido2["lineas"]}),
            ["BAR EL BOSQUE", "F&B"], "la columna de bodega manda sobre el nombre de la hoja")
    r2 = pv.aplicar_conteo(conn, leido2["lineas"], usuario="pruebas")
    c.igual(len(r2["documentos"]), 2, "y sale un ajuste por cada bodega, no uno con todo")
    c.igual(hay("ARSU"), 1, "cada bodega queda con lo suyo")
    c.igual(hay("ARSU", "BAR EL BOSQUE"), 2, "y la otra con lo suyo")
    conn.close()

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("Subir conteo físico" in pantalla, "la pantalla deja subirlo")
    c.cierto("function leerConteoPv(" in pantalla and "function aplicarConteoPv(" in pantalla,
             "en dos pasos: leer y aplicar")
    fn = pantalla[pantalla.find("async function aplicarConteoPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("if (!confirm(" in fn, "aplicar pregunta antes")
    c.cierto("l.diferencia !== 0" in fn,
             "y manda solo lo que cambia, que es lo que se acaba de enseñar")
    pin = pantalla[pantalla.find("function pintarConteoPv("):
                   pantalla.find("async function aplicarConteoPv(")]
    c.cierto("nada se aplicó todavía" in pin, "la vista previa dice que no aplico nada")
    # LO QUE TOCA EL CATALOGO SE ENSEÑA ANTES DE TOCARLO: son las dos cosas que no se
    # pueden revisar despues. Un codigo mal escrito se vuelve un producto fantasma que a
    # partir de ahi parece legitimo, y un precio viejo pisa el bueno sin hacer ruido.
    c.cierto("Se van a CREAR" in pin,
             "avisa de los productos que va a crear, ANTES de crearlos")
    c.cierto("códigos mal escritos" in pin,
             "diciendo que hay que mirar que no sean codigos mal escritos")
    c.cierto("Se van a cambiar" in pin and "ficha(s)" in pin,
             "y de las fichas que va a cambiar")
    c.cierto("ca.antes" in pin and "ca.despues" in pin,
             "campo por campo, con el valor de antes y el de despues")
    c.cierto("l.diferencia !== 0 || (l.cambios || []).length" in fn,
             "y se aplican tambien las que solo cambian de ficha, sin cambiar cantidad")


def el_ajuste_tambien_sabe_quitar_y_agregar(c):
    """LO PIDIO EL LODGE, DOS VECES: «no aparece la opcion de restar o disminuir en caso
    de ser necesario».

    LA PRIMERA VEZ CONTESTE QUE YA SE PODIA, y estaba equivocado. Es cierto que contar
    menos de lo que hay baja el stock, pero eso solo sirve si se sabe cuanto queda
    DESPUES: un producto que esta en CERO no se puede bajar, porque no existe un contado
    menor que cero. Y la pantalla, con un boton «Quitar» al lado que solo sacaba el
    renglon de la lista, lo empeoraba.

    Son tres situaciones distintas de bodega: contar el estante («quedan doce»), y
    corregir sin recontar («se rompieron tres»). La cuenta la hace el SERVIDOR en un solo
    sitio: con la resta escrita tambien en el navegador, el dia que una cambie habria dos
    respuestas para «cuanto hay»."""
    conn, _, _ = _importar()
    import proveeduria as pv

    def hay(cod="ARSU"):
        return _stock(pv.existencias(conn, departamento="F&B"))[cod]

    # CONTADO: lo de siempre, y sigue valiendo.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                 [{"codigo": "ARSU", "contado": 20}], usuario="pruebas")
    c.igual(hay(), 20, "«quedan 20» deja 20")

    # QUITAR: lo que faltaba.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                 [{"codigo": "ARSU", "quitar": 3}], usuario="pruebas")
    c.igual(hay(), 17, "«quitar 3» saca 3, sin tener que saber cuanto queda")

    # AGREGAR: lo mismo al reves.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                 [{"codigo": "ARSU", "agregar": 5}], usuario="pruebas")
    c.igual(hay(), 22, "«agregar 5» suma 5")

    # Y SE GUARDA COMO UN MOVIMIENTO NORMAL, con su signo: el inventario es una resta, no
    # un numero guardado, asi que lo que importa es que la linea quede bien escrita.
    doc, _ = pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                          [{"codigo": "ARSU", "quitar": 2}], usuario="pruebas")
    fila = conn.execute("SELECT signo, cantidad FROM pv_movimiento WHERE documento_id = ?",
                        (doc["id"],)).fetchone()
    c.igual((fila["signo"], fila["cantidad"]), (-1, 2.0), "queda como una salida de 2")

    # EL QUE ESTA EN CERO SE PUEDE BAJAR, que es el caso que no tenia salida: con
    # «contado» no hay forma, porque no se puede contar menos que cero.
    pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                 [{"codigo": "ARSU", "contado": 0}], usuario="pruebas")
    c.igual(hay(), 0, "el producto queda en cero")
    try:
        pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                     [{"codigo": "ARSU", "contado": -4}], usuario="pruebas")
        c.cierto(False, "contar menos que cero no deberia poder")
    except ValueError as e:
        c.cierto("menos que cero" in str(e), "contar en negativo se sigue rechazando")
    doc, avisos = pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                               [{"codigo": "ARSU", "quitar": 4}], usuario="pruebas")
    c.igual(hay(), -4, "pero quitar 4 de lo que esta en cero si se puede")
    # NO SE BLOQUEA, SE AVISA. En la hoja del lodge hay 53 negativos vivos: bloquear seria
    # conseguir que alguien no pueda registrar lo que de verdad paso y vuelva al Excel.
    c.cierto(any("queda en -4" in a for a in avisos),
             "y se avisa de que la bodega queda en negativo")

    # UN NUMERO NEGATIVO EN «QUITAR» NO ES UN ATAJO PARA AGREGAR: se dice, en vez de
    # hacer silenciosamente lo contrario de lo que dice el boton que se eligio.
    try:
        pv.registrar(conn, "AJUSTE INVENTARIO", "F&B",
                     [{"codigo": "ARSU", "quitar": -5}], usuario="pruebas")
        c.cierto(False, "un quitar negativo no deberia pasar")
    except ValueError as e:
        c.cierto("positivo" in str(e), "se pide un numero positivo y se explica")
    conn.close()

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function modoLineaPv(" in pantalla, "la pantalla elige el modo por renglon")
    # DENTRO DEL DESPLEGABLE Y NO EN CUALQUIER PARTE: «Quitar…» aparece tambien en el
    # parrafo que lo explica debajo, asi que buscarlo en la pantalla entera pasaba igual
    # con la opcion borrada. Se mira el <select> que llama a modoLineaPv.
    i = pantalla.find('onchange="modoLineaPv(')
    c.cierto(i > 0, "el desplegable existe")
    sel = pantalla[i:pantalla.find("</select>", i)]
    for valor, texto in (("contado", "Quedan…"), ("quitar", "Quitar…"),
                         ("agregar", "Agregar…")):
        c.cierto(f'value="{valor}"' in sel, f"el desplegable ofrece «{valor}»")
        c.cierto(texto in sel, f"escrito como «{texto}»")
    g = pantalla[pantalla.find("async function guardarMovimientoPv("):]
    g = g[:g.find("\n}")]
    c.cierto('"quitar"' in g and '"agregar"' in g and '"contado"' in g,
             "y manda la palabra, no una cuenta ya hecha")
    # LA PANTALLA NO HACE LA RESTA. Hecha en los dos sitios, el dia que una cambie habria
    # dos respuestas distintas para «cuanto hay».
    c.cierto("l.stock -" not in g and "- l.valor" not in g,
             "la resta la hace el servidor, no el navegador")
    # Y EL BOTON QUE SACA EL RENGLON YA NO SE LLAMA «Quitar»: al lado de un ajuste que
    # ahora si quita stock, ese nombre era una trampa.
    c.cierto('onclick="quitarLineaPv(' in pantalla, "el renglon se puede sacar")
    i = pantalla.find('onclick="quitarLineaPv(')
    c.cierto(">Quitar</button>" not in pantalla[i - 200:i + 200],
             "pero ese boton ya no dice «Quitar»")


def la_sugerencia_que_no_se_va_a_pedir_se_descarta(c):
    """LO PIDIO EL LODGE: «ocupamos un boton de descartar en caso de no querer usar la
    sugerencia».

    SIN ESTO LAS UNICAS SALIDAS ERAN MALAS: aprobarla —y mandarle al proveedor algo que
    nadie queria— o dejarla para siempre en la lista de pendientes, donde infla el «en
    camino» de la bodega y hace que el sugerido deje de pedir lo que si falta."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    pin = pantalla[pantalla.find("function pintarSugeridoPv("):
                   pantalla.find("async function generarOrdenesPv(")]
    # QUE EL BOTON LLAME A LA FUNCION, no solo que la palabra «Descartar» este escrita:
    # con el onclick desconectado, el texto seguia ahi y la prueba pasaba igual.
    c.cierto('onclick="descartarSugeridaPv(' in pin,
             "el boton de la lista llama de verdad a descartar")
    c.cierto(pin.find('onclick="descartarSugeridaPv(') < pin.find(">Descartar</button>"),
             "y es el que dice «Descartar»")
    fn = pantalla[pantalla.find("async function descartarSugeridaPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("if (!confirm(" in fn, "pregunta antes")
    c.cierto('method: "DELETE"' in fn, "y la borra de verdad")
    # NUNCA SALIO, asi que no hay nada que avisarle a nadie -- y decirlo es lo que deja
    # descartarla sin dudar. Es lo contrario de borrar una que ya se mando.
    c.cierto("Nunca se mandó" in fn,
             "diciendo que no hay que avisarle al proveedor, que es lo que da confianza")
    c.cierto("abrirOrdenPv(" not in fn,
             "sin obligar a abrirla: la decision ya se tomo mirando la lista")


def reimportar_la_hoja_no_se_lleva_lo_creado_aqui(c):
    """UNA TRAMPA CON FECHA, puesta sin querer al dar de alta productos y proveedores.

    Mientras la hoja fue lo UNICO que escribia el catalogo, reimportarla borraba
    pv_producto y pv_proveedor ENTERAS y las volvia a llenar -- y era correcto. Con el
    alta desde la pantalla deja de serlo: alguien crea un producto, al mes otro reimporta
    «para actualizar», y el producto desaparece dejando sus movimientos colgados de un
    codigo sin ficha. Es el problema de los 68 huerfanos otra vez, pero fabricado por
    nosotros.

    Lo mismo vale para una ficha de la hoja CORREGIDA aqui: si siguiera siendo «de la
    hoja», la proxima importacion la devolveria a como estaba y la correccion
    desapareceria sin que nada lo dijera."""
    conn, _, datos = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    # Lo que trajo la hoja nace marcado como suyo.
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_producto WHERE origen = ?",
                         (pv.ORIGEN_APP,)).fetchone()[0], 0,
            "de entrada no hay nada de la aplicacion")

    # UNO NUEVO, uno de la hoja CORREGIDO, y un proveedor nuevo.
    pv.guardar_producto(conn, {"codigo": "NUEVO-1", "descripcion": "Creado aqui",
                               "unidad": "KG", "departamento": "F&B"})
    _, avisos = pv.guardar_producto(conn, {
        "codigo_anterior": "ARSU", "codigo": "ARSU", "descripcion": "Arroz Sushi",
        "unidad": "KG", "departamento": "F&B", "precio": "9999"})
    c.cierto(any("próxima importación" in a for a in avisos),
             "al corregir una de la hoja se avisa de que ya no la van a pisar")
    prov = pv.guardar_proveedor(conn, {"nombre": "Pescaderia Drake"})
    conn.commit()

    # Y SE REIMPORTA LA MISMA HOJA, que es lo que pasa «para actualizar».
    recuento = pvx.cargar(conn, datos, usuario="pruebas")

    c.cierto(pv._producto(conn, "NUEVO-1") is not None,
             "el producto creado aqui sobrevive a la reimportacion")
    c.igual(pv._producto(conn, "ARSU")["valor_unitario"], 999900,
            "y la correccion de precio de uno de la hoja tambien")
    c.cierto(any(x["nombre"] == "Pescaderia Drake" for x in pv.proveedores(conn)),
             "el proveedor creado aqui tambien sobrevive")
    # Y LO DE LA HOJA SIGUE RECARGANDOSE, que es para lo que sirve importar: si
    # sobreviviera todo, importar dos veces daria el doble de inventario.
    c.cierto(conn.execute("SELECT COUNT(*) FROM pv_producto WHERE origen = ?",
                          (pv.ORIGEN_HOJA,)).fetchone()[0] > 0,
             "lo de la hoja se vuelve a cargar")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_producto WHERE codigo = 'ARSU'")
            .fetchone()[0], 1, "sin duplicar la ficha que se conservo")

    # Y SE DICE CUANTAS NO SE PISARON. Callarlo dejaria a alguien creyendo que importo un
    # precio que no importo.
    c.igual(recuento["fichas_de_la_app"], 1,
            "se dice cuantas fichas de la hoja no entraron por haber una editada aqui")
    conn.close()


def reimportar_no_revienta_por_lo_que_la_aplicacion_esta_usando(c):
    """EL FALLO QUE VIO EL LODGE: «se trato de subir un documento pero dio ese error».

    Lo unico que decia la pantalla era «No se pudo importar», sin motivo, y por una razon
    que vale la pena dejar escrita: la excepcion se escapaba del endpoint, FastAPI
    contestaba «Internal Server Error» en TEXTO PLANO -- que no es JSON-- y el navegador
    no tenia ningun `detail` que enseñar. Un error sin motivo no se puede ni empezar a
    buscar.

    Y debajo habia dos choques de claves foraneas. `cargar` borraba TODAS las cuentas y
    todos los proveedores de la hoja antes de recargarlos; con las claves encendidas
    (PRAGMA foreign_keys = ON) eso explota en cuanto algo hecho AQUI cuelga de ellos: una
    orden de compra guarda su cuenta contable en la linea y su proveedor en la cabecera.

    LA FECHA DEL ESTRENO NO ES LA FECHA DEL FALLO. Mientras nadie hubiera hecho una orden
    desde la aplicacion no habia manera de que apareciera: la hoja se importaba cien veces
    sin problema. Empieza a fallar el dia que la aplicacion se empieza a usar de verdad, y
    entonces falla SIEMPRE, que es el peor momento para quedarse sin importacion."""
    conn, _, datos = _importar()
    import proveeduria as pv
    import proveeduria_excel as pvx

    cuenta_id = conn.execute("SELECT id FROM pv_cuenta LIMIT 1").fetchone()[0]
    proveedor_id = _proveedor(conn)

    # UNA ORDEN HECHA DESDE LA PANTALLA: cuelga del proveedor de la hoja y guarda la
    # cuenta contable en su linea. Es lo normal, no un caso raro.
    orden = pv.crear_orden_compra(
        conn, proveedor_id, "F&B",
        [{"codigo": "ARSU", "cantidad": 5, "cuenta_id": cuenta_id}], usuario="bodega")
    c.igual(pv.orden(conn, orden["id"])["lineas"][0]["cuenta_id"], cuenta_id,
            "la orden nace con su cuenta contable puesta")

    # UNA CUENTA QUE NO USA NADIE Y QUE LA HOJA NO TRAE: esa si se tiene que ir, o
    # importar dejaria de servir para poner las cuentas al dia.
    conn.execute("INSERT INTO pv_cuenta (codigo, grupo, nombre, detalle) VALUES (?,?,?,?)",
                 ("99999 - Cuenta vieja", "F&B", "Vieja", ""))
    conn.commit()

    # Y SE REIMPORTA LA MISMA HOJA. Esto es lo que reventaba.
    pvx.cargar(conn, datos, usuario="pruebas")

    d = pv.orden(conn, orden["id"])
    c.igual(d["lineas"][0]["cuenta_id"], cuenta_id,
            "la orden hecha aqui sobrevive con su cuenta: no se borro lo que usa")
    c.igual(d["proveedor_id"], proveedor_id, "y con su proveedor")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_cuenta WHERE codigo = ?",
                         ("99999 - Cuenta vieja",)).fetchone()[0], 0,
            "pero la cuenta que no usa nadie y la hoja ya no trae si se va")

    # LA CUENTA QUE SE SALVO QUEDA CON LO QUE DICE LA HOJA AHORA, no con lo de la vez
    # pasada: una cuenta contable con el nombre viejo es un asiento mal clasificado.
    conn.execute("UPDATE pv_cuenta SET nombre = 'nombre viejo' WHERE id = ?", (cuenta_id,))
    conn.commit()
    pvx.cargar(conn, datos, usuario="pruebas")
    c.igual(conn.execute("SELECT nombre FROM pv_cuenta WHERE id = ?",
                         (cuenta_id,)).fetchone()[0], CUENTAS[0][3],
            "la cuenta que no se pudo borrar se pone al dia con la hoja igual")

    # Y EL PROVEEDOR TAMBIEN, por lo mismo: se salvo porque una orden cuelga de el, no
    # porque alguien lo hubiera corregido a mano.
    conn.execute("UPDATE pv_proveedor SET contacto = 'telefono viejo' WHERE id = ?",
                 (proveedor_id,))
    conn.commit()
    recuento = pvx.cargar(conn, datos, usuario="pruebas")
    c.igual(conn.execute("SELECT contacto FROM pv_proveedor WHERE id = ?",
                         (proveedor_id,)).fetchone()[0], PROVEEDORES[0][2],
            "el proveedor que se salvo tambien se pone al dia con la hoja")
    c.igual(recuento["proveedores_de_la_app"], 0,
            "y no se cuenta como «corregido aqui»: eso seria decir que se respeto una "
            "correccion que nadie hizo")

    # EL ENDPOINT TIENE QUE DECIR EL MOTIVO si guardar falla, en vez de dejar escapar la
    # excepcion. Es la mitad del arreglo que no se ve en la base.
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    cuerpo = servidor[servidor.find("async def proveeduria_importar("):]
    cuerpo = cuerpo[:cuerpo.find("@app.", 10)]
    c.cierto("pvx.cargar(" in cuerpo and "no se pudo guardar" in cuerpo,
             "guardar va dentro de un except que explica que paso")
    c.cierto(cuerpo.find("except Exception") < cuerpo.find("conn.rollback()"),
             "y deshace lo que llevara hecho antes de contestar")

    # Y LA PANTALLA TIENE QUE ENSEÑAR ALGO aunque la respuesta no sea JSON, que es
    # justamente el caso en que se cayo el servidor.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("async function motivoDelFallo(" in pantalla,
             "la pantalla saca el motivo de la respuesta, sea JSON o no")
    c.cierto("res.status" in pantalla[pantalla.find("async function motivoDelFallo("):]
             [:900], "y si no hay motivo, al menos dice el codigo que contesto el servidor")
    c.igual(pantalla.count('.detail || "No se pudo importar"'), 0,
            "ya no queda el aviso que se tragaba el motivo")
    conn.close()


def un_conteo_que_no_se_entiende_no_se_cuenta_como_que_coincide(c):
    """EL OTRO FALLO DE LA MISMA PANTALLA, y el mas caro de los dos porque no parece uno.

    El lodge subio un conteo de STAFF COMEDOR y la pantalla contesto «LINEAS LEIDAS 0» y,
    debajo, «Lo contado coincide con lo que dice el sistema: no hay nada que ajustar».
    Cero lineas leidas NO es un conteo que coincide: es un archivo que no se entendio. El
    mensaje daba por bueno el inventario sin haber mirado nada.

    Y EL MOTIVO YA EXISTIA. `leer_conteo` devuelve `hojas` con el motivo pestaña por
    pestaña desde el primer dia; la pantalla nunca lo enseño. Todo el trabajo de explicar
    el fallo estaba hecho y se tiraba a la basura un renglon antes de pintarlo.

    POR QUE NO SE ENTENDIA. En la hoja del lodge, el titulo de la columna de codigos de
    INV_STAFF_COMEDOR dice «f» y el de INV_BAR «50000 - Cost of Sale - F&B». El archivo
    de conteo que alguien saca de ahi hereda el titulo roto. Se lee igual que los niveles:
    el codigo es la PRIMERA COLUMNA cuando el titulo no lo dice."""
    import tempfile
    import proveeduria_excel as pvx

    def leer(hojas):
        buf = _excel_de_conteo(hojas)
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
            tmp.write(buf.getvalue())
            ruta = tmp.name
        try:
            return pvx.leer_conteo(ruta)
        finally:
            os.remove(ruta)

    # LA PESTAÑA CON EL TITULO ROTO, tal como viene de la hoja del lodge.
    leido = leer({"INV_STAFF_COMEDOR": [
        ["f", "Departamento", "Descripción", "Unidad", "Valor Unitario", "Stock Actual"],
        [221122, "STAFF COMEDOR", "Carne Molida", "UNIDAD", 4135, 26],
        [58, "STAFF COMEDOR", "Brocoli", "KG", 1500, 4],
    ]})
    c.igual(len(leido["lineas"]), 2,
            "la pestaña sin titulo en la columna de codigos ya se lee")
    c.igual([l["codigo"] for l in leido["lineas"]], ["221122", "58"],
            "y el codigo sale de la primera columna, igual que en los niveles")
    c.igual(leido["lineas"][0]["contado"], 26, "con lo contado de su columna")

    # SE DICE CON QUE COLUMNAS SE LEYO. Un conteo que agarro la columna de al lado se ve
    # igual de creible que uno bien leido, y aplicado deja la bodega en cualquier cosa.
    hoja = leido["hojas"][0]
    c.cierto("primera columna" in hoja["columnas"]["codigo"],
             "y se avisa de que el codigo se tomo por posicion, no por su titulo")
    c.igual(hoja["columnas"]["cantidad"], "Stock Actual",
            "y de cual columna se tomo lo contado, que es lo que hay que revisar")

    # LA QUE DE VERDAD NO SE ENTIENDE SIGUE SIN LEERSE, pero DICE POR QUE.
    vacio = leer({"Hoja1": [["lo que sea", "otra cosa"], ["a", "b"]]})
    c.igual(len(vacio["lineas"]), 0, "lo que no es un conteo no se lee")
    c.cierto(any(h["motivo"] for h in vacio["hojas"]),
             "pero cada pestaña vuelve con su motivo, que es lo que habia que enseñar")

    # Y LA PANTALLA NO PUEDE LLAMARLE «COINCIDE» A ESO.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    fn = pantalla[pantalla.find("function pintarConteoPv("):]
    fn = fn[:fn.find("\nfunction ", 10)]
    i_guarda = fn.find("const leidas")
    i_coincide = fn.find("Lo contado coincide")
    c.cierto(0 <= i_guarda < i_coincide, "la pantalla cuenta las lineas leidas")
    c.cierto("leidas ?" in fn[i_guarda:i_coincide],
             "y el «coincide» queda detras de haber leido alguna: cero lineas no es "
             "un inventario que cuadra")
    c.cierto("No se leyó ni una línea" in fn,
             "cuando no se leyo nada se dice eso, no que todo este bien")
    c.cierto(fn.find("h.motivo") > 0 and fn.find("h.columnas") > 0,
             "y se enseña el motivo y las columnas de cada pestaña, que ya venian")


def la_hoja_de_proveeduria_no_se_puede_subir_como_conteo(c):
    """LOS DOS BOTONES ESTAN JUNTOS Y LOS DOS PIDEN UN .xlsx.

    Subir la hoja entera en «conteo fisico» no daba ningun error: «HISTORIAL GENERAL»
    tiene una columna «Código» y otra «Cantidad», asi que encajaba con lo que busca el
    lector. Medido contra la hoja de verdad del lodge, entraban 14.077 lineas -- 11.506 de
    ellas movimientos del historial leidos como existencias contadas.

    APLICAR ESO REESCRIBE TODAS LAS BODEGAS. Y como entra igual que un conteo legitimo
    --un ajuste por bodega, con su documento-- no habria nada raro que mirar: la forma de
    enterarse seria ir a buscar un producto y no encontrarlo. Vale mas rechazarlo."""
    import tempfile
    import proveeduria_excel as pvx

    carpeta = os.environ.get("HOTEL_DATA_DIR") or "."
    ruta = _hoja(os.path.join(carpeta, "hoja_de_prueba.xlsx"))
    try:
        pvx.leer_conteo(ruta)
        c.cierto(False, "la hoja de proveeduria entera NO se puede leer como un conteo")
    except ValueError as e:
        c.cierto("Importar la hoja" in str(e),
                 "y se dice cual es el boton que si la carga, no solo que esta mal")

    # LA PESTAÑA SUELTA TAMPOCO, por si viene copiada dentro de otro archivo.
    buf = _excel_de_conteo({
        "HISTORIAL GENERAL": [
            ["Orden", "Código", "Descripción", "Cantidad", "Departamento"],
            [1, "ARSU", "Arroz Sushi", 20, "F&B"],
        ],
        "INV_F&B": [["Código", "Contado"], ["ARSU", 3]],
    })
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(buf.getvalue())
        ruta2 = tmp.name
    try:
        leido = pvx.leer_conteo(ruta2)
    finally:
        os.remove(ruta2)
    c.igual(len(leido["lineas"]), 1,
            "del historial no entra ni una linea: no son existencias contadas")
    c.igual(leido["lineas"][0]["bodega"], "F&B", "y lo que si es un conteo se lee igual")
    c.cierto(any(h["hoja"] == "HISTORIAL GENERAL" and h["motivo"] for h in leido["hojas"]),
             "y se dice que esa pestaña se salto, en vez de dejarla caer en silencio")


def el_proveedor_se_puede_crear_desde_la_ficha(c):
    """LO ENCONTRO EL LODGE: «como elijo o agrego el proveedor ahi, no me da opcion, solo
    dice sin proveedor».

    NO HABIA NINGUNA FORMA DE CREAR UNO. Los que hay entraron con la hoja, asi que si la
    base no los tiene cargados la lista sale con un solo «sin proveedor» -- que se lee
    como que el sistema no deja elegir, no como que no hay nada cargado. Las dos mitades
    del arreglo son decir por que esta vacia y dejar llenarla ahi mismo."""
    conn, _, _ = _importar()
    import proveeduria as pv

    c.cierto(len(pv.proveedores(conn)) > 0, "de entrada se ven los que trajo la hoja")
    # El que SE DESACTIVO a proposito si se va: es una decision de alguien, no un hueco.
    conn.execute("UPDATE pv_proveedor SET activo = 0")
    conn.commit()
    c.igual(len(pv.proveedores(conn)), 0, "el desactivado a proposito no se ofrece")
    c.cierto(len(pv.proveedores(conn, incluir_inactivos=True)) > 0,
             "pero se puede pedir la lista entera cuando hace falta")
    conn.execute("UPDATE pv_proveedor SET activo = 1")
    conn.commit()
    # LA LISTA LA ARMA UNA SOLA FUNCION, y la usan la ficha del producto y la orden de
    # compra. Escrita dos veces, una de las dos se queda sin el proveedor que la otra si
    # enseña y nadie sabe cual tiene razon.
    import main
    campos = pv.proveedores(conn)[0]
    for clave in ("id", "nombre", "correo", "condicion", "dias_credito",
                  "dias_pedido", "dias_entrega"):
        c.cierto(clave in campos, f"la lista trae {clave}, que es lo que piden las dos")

    # CREAR UNO DESDE LA FICHA DEL PRODUCTO. Hasta ahora no habia NINGUNA forma: los 37
    # que hay entraron con la hoja, y uno nuevo obligaba a importar el archivo entero.
    p = pv.guardar_proveedor(conn, {"nombre": "Pescaderia Drake",
                                    "correo": "ventas@drake.cr"})
    c.cierto(p["id"], "el proveedor nuevo queda creado")
    c.igual(p["correo"], "ventas@drake.cr",
            "con su correo, que es a donde le va a llegar la orden")
    c.cierto(any(x["nombre"] == "Pescaderia Drake" for x in pv.proveedores(conn)),
             "y sale en la lista para elegirlo")

    # CREAR UNO QUE YA EXISTE NO ES UN ERROR: es el que se estaba buscando. El nombre es
    # la llave, asi que duplicarlo no es una opcion, y dar error obligaria a cerrar la
    # ficha a medio llenar para ir a buscarlo.
    otra = pv.guardar_proveedor(conn, {"nombre": "Pescaderia Drake"})
    c.igual(otra["id"], p["id"], "pedirlo de nuevo devuelve el que ya estaba")
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_proveedor WHERE nombre = ?",
                         ("Pescaderia Drake",)).fetchone()[0], 1, "sin duplicarlo")

    try:
        pv.guardar_proveedor(conn, {"nombre": "   "})
        c.cierto(False, "sin nombre no se deberia crear")
    except ValueError as e:
        c.cierto("nombre" in str(e), "se pide el nombre")

    # Y SE PUEDE LIGAR A UN PRODUCTO, que es para lo que se creo.
    ficha, _ = pv.guardar_producto(conn, {
        "codigo": "PESC-1", "descripcion": "Pescado fresco", "unidad": "KG",
        "departamento": "F&B", "proveedor_id": p["id"]})
    c.igual(ficha["proveedor_id"], p["id"], "el producto queda ligado al proveedor nuevo")
    conn.close()

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function nuevoProveedorPv(" in pantalla, "la pantalla deja crearlo")
    fn = pantalla[pantalla.find("async function nuevoProveedorPv("):]
    fn = fn[:fn.find("\nasync function")]
    c.cierto("proveeduria/proveedores" in fn, "contra su endpoint")
    # SIN RECARGAR LA FICHA: lo escrito en ella se perderia, y es justo lo que se estaba
    # llenando cuando se descubrio que el proveedor no estaba.
    c.cierto("sel.appendChild" in fn and "sel.value" in fn,
             "se agrega a la lista y queda elegido, sin recargar")
    c.cierto("abrirProductoPv(" not in fn, "o sea que no se vuelve a abrir la ficha")
    # Y SI NO HAY NINGUNO, SE DICE POR QUE. Una lista con un solo «sin proveedor» se lee
    # como que el sistema no deja elegir, no como que no hay nada cargado.
    c.cierto("No hay ningún proveedor cargado todavía" in pantalla,
             "y si la lista esta vacia se explica, en vez de parecer rota")


def el_catalogo_se_edita_desde_la_pantalla(c):
    """LO PIDIO EL LODGE: «una opcion en existencias para todos los departamentos para
    agregar, editar o eliminar productos, precios, departamentos, codigos, unidad».

    HASTA AHORA EL CATALOGO SOLO ENTRABA POR LA HOJA. Un producto nuevo obligaba a abrir
    el Excel, agregarlo e importar el archivo entero -- o sea que en la practica no se
    agregaba, y la salida se registraba contra un codigo parecido. Es la misma razon por
    la que `registrar` se niega a crear la ficha sola: lo que faltaba no era inventar el
    producto, era poder crearlo a proposito."""
    conn, _, _ = _importar()
    import main
    import proveeduria as pv

    # ALTA.
    ficha, avisos = pv.guardar_producto(conn, {
        "codigo": "cafe-01", "descripcion": "Café en grano", "unidad": "kg",
        "departamento": "f&b", "area": "cocina", "precio": "8500.50"})
    c.igual(ficha["codigo"], "CAFE-01", "el codigo se guarda normalizado")
    c.igual(ficha["departamento"], "F&B", "y la bodega en mayusculas, como el resto")
    # EL PRECIO EN CENTIMOS ENTEROS: con decimales en coma flotante, la suma de la
    # inversion de 1.400 productos no cuadra con la de cada uno.
    c.igual(ficha["valor_unitario"], 850050, "el precio entra en centimos enteros")

    # SIN DESCRIPCION NO SE CREA: un codigo suelto no lo reconoce nadie.
    for malo, trozo in (({"codigo": "X1"}, "descripción"),
                        ({"descripcion": "Sin codigo"}, "código")):
        try:
            pv.guardar_producto(conn, malo)
            c.cierto(False, f"deberia faltar: {trozo}")
        except ValueError as e:
            c.cierto(trozo in str(e), f"se pide la {trozo}")

    # NO SE CREA UN DUPLICADO EN SILENCIO, y se dice cual es el que ya estaba: casi
    # siempre el producto existia y se estaba por partir el stock en dos mitades.
    try:
        pv.guardar_producto(conn, {"codigo": "ARSU", "descripcion": "Otro arroz"})
        c.cierto(False, "no deberia dejar duplicar un codigo")
    except ValueError as e:
        c.cierto("Arroz Sushi" in str(e), "dice cual es el producto que ya tenia ese codigo")

    # EDICION.
    ficha, _ = pv.guardar_producto(conn, {
        "codigo_anterior": "CAFE-01", "codigo": "CAFE-01",
        "descripcion": "Café en grano premium", "unidad": "KG",
        "departamento": "BAR", "precio": "9000"})
    c.igual(ficha["descripcion"], "Café en grano premium", "se corrige la descripcion")
    c.igual(ficha["departamento"], "BAR", "y la bodega")
    c.igual(pv.cuantas_fichas(conn) if hasattr(pv, "cuantas_fichas") else
            conn.execute("SELECT COUNT(*) FROM pv_producto WHERE codigo LIKE 'CAFE%'")
            .fetchone()[0], 1, "sin crear una segunda ficha")

    # RENOMBRAR ARRASTRA EL HISTORIAL. El codigo se guarda COMO TEXTO en cada movimiento:
    # cambiarlo solo en la ficha dejaria el stock colgado de un codigo sin ficha. Ese
    # problema ya existe y esta medido -- 68 codigos huerfanos en la hoja del lodge -- y
    # no hay que fabricar mas.
    pv.registrar(conn, "ORDEN INTERNA", "F&B", [{"codigo": "ARSU", "cantidad": 2}],
                 usuario="pruebas")
    antes = _stock(pv.existencias(conn, departamento="F&B"))["ARSU"]
    _, avisos = pv.guardar_producto(conn, {
        "codigo_anterior": "ARSU", "codigo": "ARROZ-SUSHI",
        "descripcion": "Arroz Sushi", "unidad": "KG", "departamento": "F&B"})
    c.igual(conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE codigo = 'ARSU'")
            .fetchone()[0], 0, "no queda ningun movimiento con el codigo viejo")
    c.igual(_stock(pv.existencias(conn, departamento="F&B"))["ARROZ-SUSHI"], antes,
            "y el stock sigue siendo el mismo, ahora bajo el codigo nuevo")
    c.cierto(any("ARROZ-SUSHI" in a for a in avisos),
             "y se avisa de que el historial se movio, en vez de hacerlo en silencio")

    # BAJA. CON HISTORIAL NO SE BORRA, SE DESACTIVA: los movimientos guardan el codigo
    # como texto, asi que borrar la ficha no borra el stock, lo deja sin nombre.
    r = pv.borrar_producto(conn, "ARROZ-SUSHI")
    c.cierto(not r["borrado"], "la que tiene movimientos no se borra")
    c.cierto(r["movimientos"] > 0 and "desactiv" in r["detalle"],
             "se desactiva, y se dice por que")
    c.igual(conn.execute("SELECT activo FROM pv_producto WHERE codigo = 'ARROZ-SUSHI'")
            .fetchone()[0], 0, "queda inactiva")
    c.cierto(conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE codigo='ARROZ-SUSHI'")
             .fetchone()[0] > 0, "y sus movimientos siguen ahi, con nombre")

    # SIN HISTORIAL SI SE BORRA ENTERA: es el caso real de esto, el producto que se acaba
    # de crear con el codigo mal escrito.
    pv.guardar_producto(conn, {"codigo": "TYPO-9", "descripcion": "Se escribio mal"})
    r = pv.borrar_producto(conn, "TYPO-9")
    c.cierto(r["borrado"], "la que nunca se movio se borra entera")
    c.igual(pv._producto(conn, "TYPO-9"), None, "y deja de existir")

    # LOS ENDPOINTS, con las listas que la pantalla necesita para llenar el formulario.
    # Despues de cerrar la conexion de la prueba: main abre la suya, y las dos sobre el
    # mismo archivo se estorban en Windows.
    conn.close()
    d = main.proveeduria_ficha_producto(codigo="CAFE-01", user=USUARIO)
    c.igual(d["producto"]["descripcion"], "Café en grano premium", "la ficha se lee")
    c.igual(d["movimientos"], 0, "con cuantos movimientos tiene, que decide si se borra")
    c.cierto("BAR" in d["bodegas"], "y las bodegas que de verdad se usan")
    c.cierto(len(d["unidades"]) > 0, "las unidades tambien")
    # Salen de lo cargado y no escritas a mano en el navegador: el dia que el lodge
    # estrene una bodega habria que tocar el codigo para poder elegirla.
    c.cierto(len(d["proveedores"]) > 0,
             "y los proveedores llegan de verdad, no una lista vacia")
    c.cierto(any(p["nombre"] == "BELCA" for p in d["proveedores"]),
             "con los que ya estaban cargados")

    # Y LA PANTALLA, desde Existencias, que es donde se descubre el problema.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function abrirProductoPv(" in pantalla, "la ficha se abre desde la pantalla")
    c.cierto("Nuevo producto" in pantalla, "con su boton de alta")
    c.cierto('onclick="abrirProductoPv(\'${escaparAtributo(f.codigo)}\')"' in pantalla,
             "y uno por fila para corregirla")
    fn = pantalla[pantalla.find("async function abrirProductoPv("):
                  pantalla.find("async function guardarProductoPv(")]
    for campo in ("pv-p-codigo", "pv-p-desc", "pv-p-unidad", "pv-p-depto", "pv-p-area",
                  "pv-p-precio", "pv-p-prov"):
        c.cierto(campo in fn, f"el formulario lleva {campo}")
    # EL PRECIO SE ENSEÑA EN COLONES aunque por dentro sean centimos: quien escribe la
    # ficha tiene la factura delante, y ahi dice colones.
    c.cierto("f.valor_unitario / 100" in fn, "el precio se enseña en colones")
    bor = pantalla[pantalla.find("async function borrarProductoPv("):]
    bor = bor[:bor.find("\n}")]
    c.cierto("if (!confirm(" in bor, "borrar pregunta antes")
    c.cierto("movimientos" in bor and "se desactiva" in bor,
             "y la pregunta dice lo que va a pasar de verdad, que no es lo mismo segun "
             "el historial")


def la_factura_se_fotografia_con_la_camara(c):
    """LO PIDIO EL LODGE: «en vez de la opcion de adjuntar archivo seria poder tomarle una
    foto a la factura y que se almacene ahi, como la funcion de los pasaportes».

    LA CAMARA ES LA DEL TELEFONO, no una dibujada dentro de la pagina: 'capture' abre la
    que la persona ya sabe usar, funciona igual en iPhone y Android, y no se rompe si el
    navegador le niega el permiso de camara a la pagina. Es el mismo mecanismo que ya
    usan los pasaportes, y por eso no hay codigo nuevo de camara en ningun lado.

    SUBIR ARCHIVO SE QUEDA porque la factura electronica llega en PDF, y a un PDF no se le
    toma una foto."""
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()

    # EN EL PASO QUE SE ESTA DANDO.
    caja = pantalla[pantalla.find("Prueba <span"):]
    caja = caja[:caja.find("</p>")]
    c.cierto('capture="environment"' in caja, "la camara se abre directo")
    c.cierto("Tomar foto" in caja, "y el boton lo dice")
    c.cierto('accept="image/*,.pdf"' in caja, "subir archivo se queda, por los PDF")

    # Y EN UN PASO YA DADO, el que se marco sin señal en el muelle.
    fn = pantalla[pantalla.find("function agregarPruebaPv("):]
    fn = fn[:fn.find("\n}")]
    # Atado al parametro, no solo presente: «campo.capture» a secas pasaba igual con la
    # camara apagada detras de un if que nunca se cumple.
    c.cierto("if (camara) campo.capture" in fn,
             "tambien se puede fotografiar despues, y depende del boton que se apreto")
    c.cierto('campo.accept = camara ? "image/*"' in fn,
             "y entonces solo ofrece imagenes, que es lo que la camara da")
    c.cierto("agregarPruebaPv(${o.id}, ${p.id}, true)" in pantalla,
             "con su boton en el historial")

    # VARIAS FOTOS, NO UNA. La camara reemplaza el contenido del campo en cada disparo,
    # asi que leerlo al final perdia la primera pagina de una factura de dos.
    c.cierto("function sumarPruebaPv(" in pantalla, "las fotos se van juntando")
    suma = pantalla[pantalla.find("function sumarPruebaPv("):]
    suma = suma[:suma.find("\n}")]
    c.cierto("campo.value = \"\"" in suma,
             "y el campo se vacia, si no la camara no deja repetir")
    dar = pantalla[pantalla.find("async function darPasoPv("):]
    dar = dar[:dar.find("\n}")]
    c.cierto("_pvPruebas" in dar, "y el paso sube lo que se junto, no lo que quedo en el campo")
    c.cierto('document.getElementById("pv-paso-archivo")' not in dar,
             "ya no se lee un solo campo: ahi se perdian las fotos anteriores")

    # SE GUARDA DONDE SE GUARDABA, con el mismo modulo que valida que sea una imagen de
    # verdad y la mete en el volumen. No hay un segundo sitio donde buscar archivos.
    import proveeduria_adjuntos as pva
    c.cierto("image/jpeg" in pva.TIPOS.values() or
             any("jpeg" in str(v) for v in pva.TIPOS.values()),
             "y una foto es un tipo que se acepta")


def el_script_de_google_manda_la_orden_con_el_pdf_adjunto(c):
    """LO QUE PIDIO EL LODGE: «lo unico que deseo es que al darle enviar se ejecute el
    envio», y con el PDF adjunto, sin contraseñas.

    POR QUE UN SCRIPT DE GOOGLE Y NO ESTE SERVIDOR. Para mandar un correo hace falta una
    sesion de correo. La hoja de Excel del lodge mandaba sus ordenes solas porque su
    script corria DENTRO de la cuenta de Google del lodge; el navegador no puede adjuntar
    archivos y el servidor no tiene sesion de correo. Darsela seria guardarle aqui la
    contraseña de una cuenta del lodge. Un script en Google reproduce lo que ya habia:
    autorizado una vez con un clic, sin contraseña en ningun lado.

    Esta prueba cubre las dos puertas que el script usa y lo que el script manda."""
    conn, _, _ = _importar()
    import main
    import proveeduria as pv

    # LA LLAVE. No es una contraseña de correo: solo abre estas dos puertas.
    tok = pv.token_de_correo(conn)
    c.cierto(len(tok) >= 30, "la llave es larga de verdad")
    c.igual(pv.token_de_correo(conn), tok, "y es la misma cada vez que se pide")
    otra = pv.token_de_correo(conn, regenerar=True)
    c.cierto(otra != tok, "pero se puede cambiar si se filtra")

    # LAS ORDENES QUE FALTAN POR MANDAR.
    prov = _proveedor(conn)
    o = pv.crear_orden_compra(conn, prov, "F&B",
                              [{"codigo": "ARSU", "cantidad": 10, "precio": "3200"}],
                              solicitado_por="Alejandro", usuario="bodega")
    # RECIEN NACIDA NO SALE. Lo pidio el lodge: «solo se genere, no se envie hasta que no
    # sea revisada y aprobada por proveeduria». Sin esta puerta, una orden generada desde
    # el sugerido se le mandaba sola al proveedor a los cinco minutos.
    c.igual(o["estado"], "Solicitado", "nace solicitada, o sea pedida dentro de la casa")
    c.cierto(o["id"] not in [x["id"] for x in pv.ordenes_sin_mandar(conn)],
             "y asi NO se manda: todavia no la reviso nadie")

    # «MARCAR PEDIDA» ES LA APROBACION, y ahora es ademas lo que dispara el correo: es
    # justo el boton que dice que la orden pasa a manos del proveedor.
    pv.marcar_pedida(conn, o["id"])
    pendientes = pv.ordenes_sin_mandar(conn)
    c.cierto(o["id"] in [x["id"] for x in pendientes],
             "aprobada por proveeduria, ahi si sale")
    # LAS 493 QUE TRAJO LA IMPORTACION NO: ya se mandaron en su dia por los medios de
    # entonces, y mandarlas ahora seria inundar a los proveedores con pedidos de agosto.
    c.cierto(all(x["origen"] == pv.ORIGEN_APP for x in pendientes),
             "y ninguna de las que vinieron de la hoja")
    deLaHoja = conn.execute(
        "SELECT COUNT(*) FROM pv_documento WHERE tipo = ? AND origen = ?",
        (pv.TIPO_COMPRA, pv.ORIGEN_HOJA)).fetchone()[0]
    c.cierto(deLaHoja > 0, "y es una exclusion que de verdad pesa, no una teorica")

    # Y UNA VEZ MANDADA NO VUELVE A SALIR, que es lo que evita que el proveedor reciba el
    # mismo pedido cada cinco minutos para siempre.
    pv.anotar_envio(conn, o["id"], True, "Enviada a proveduria.cwl@gmail.com", "Script")
    c.cierto(o["id"] not in [x["id"] for x in pv.ordenes_sin_mandar(conn)],
             "mandada, deja de estar pendiente")
    c.cierto(pv.se_envio_por_correo(pv.orden(conn, o["id"])),
             "y queda escrito en la trazabilidad de la orden")

    # A QUIEN LE LLEGA: lo mismo que hacia la hoja —proveeduria siempre, y el proveedor
    # cuando su ficha tiene correo.
    o2 = pv.crear_orden_compra(conn, prov, "F&B",
                               [{"codigo": "ARSU", "cantidad": 4, "precio": "3200"}],
                               solicitado_por="Alejandro", usuario="bodega")
    pv.marcar_pedida(conn, o2["id"])
    para = pv.destinatarios_del_correo(pv.orden(conn, o2["id"]))
    c.igual(para, ["proveduria.cwl@gmail.com"],
            "sin correo en la ficha, le llega solo a proveeduria")
    conn.execute("UPDATE pv_proveedor SET correo = ? WHERE id = ?",
                 ("ventas@proveedor.cr", prov))
    conn.commit()
    para = pv.destinatarios_del_correo(pv.orden(conn, o2["id"]))
    c.igual(para, ["proveduria.cwl@gmail.com", "ventas@proveedor.cr"],
            "con correo en la ficha, a los dos")
    # UNA DIRECCION MAL ESCRITA SE DESCARTA EN VEZ DE MANDARSE: Gmail rechaza el correo
    # ENTERO cuando una direccion no es valida, y se perderia tambien la copia de
    # proveeduria, que es la que nunca puede faltar. Se escribieron a mano en una hoja.
    # Las rotas que importan son las que SE PARECEN a una direccion —tienen su arroba— y
    # aun asi Gmail rechaza. Son las que de verdad se escriben mal a mano.
    for rota in ("ventas@proveedor", "ventas @proveedor.cr", "ventas@", "@proveedor.cr",
                 "ventas arroba proveedor"):
        conn.execute("UPDATE pv_proveedor SET correo = ? WHERE id = ?", (rota, prov))
        conn.commit()
        c.igual(pv.destinatarios_del_correo(pv.orden(conn, o2["id"])),
                ["proveduria.cwl@gmail.com"],
                f"«{rota}» se descarta en vez de romper el envio entero")
    conn.execute("UPDATE pv_proveedor SET correo = ? WHERE id = ?",
                 ("PROVEDURIA.CWL@gmail.com", prov))
    conn.commit()
    c.igual(len(pv.destinatarios_del_correo(pv.orden(conn, o2["id"]))), 1,
            "y la misma direccion dos veces no manda el correo dos veces")

    # EL TEXTO ES EL QUE LOS PROVEEDORES YA CONOCEN, palabra por palabra el de la hoja:
    # cambiarlo porque ahora lo manda otro programa solo lograria que pareciera otro
    # remitente.
    cuerpo = pv.cuerpo_del_correo(pv.orden(conn, o2["id"]))
    for trozo in ("Estimado Proveedor", "Se ha generado una nueva orden de compra formal",
                  "Por favor confirmar de recibido y tiempo estimado de entrega",
                  "Sistema de Automatización de Inventarios"):
        c.cierto(trozo in cuerpo, f"el correo dice «{trozo[:38]}»")
    c.cierto(f"Orden No: {o2['numero']}" in cuerpo, "con el numero de la orden")
    c.cierto("Alejandro (F&B)" in cuerpo, "y quien la pidio, con su departamento")

    # LA PUERTA QUE USA EL SCRIPT. Sin la llave no se abre.
    tok = pv.token_de_correo(conn)
    for malo in ("", "no-es-la-llave", tok[:-1]):
        try:
            main.proveeduria_correo_pendientes(token=malo)
            c.cierto(False, f"con la llave «{malo[:12]}» no deberia abrir")
        except main.HTTPException as e:
            c.igual(e.status_code, 403, "sin la llave buena responde 403")

    d = main.proveeduria_correo_pendientes(token=tok)
    cual = [x for x in d["ordenes"] if x["id"] == o2["id"]]
    c.igual(len(cual), 1, "con la llave buena entrega la orden pendiente")
    paquete = cual[0]
    c.cierto(paquete["para"], "con sus destinatarios")
    c.cierto(f"Orden de Compra No. {o2['numero']}" in paquete["asunto"],
             "el asunto que ya conocen los proveedores")
    # EL PDF VA ADJUNTO DE VERDAD, que es todo el punto de hacerlo asi y lo que el boton
    # del navegador no puede hacer.
    import base64
    crudo = base64.b64decode(paquete["pdf"])
    c.cierto(crudo[:4] == b"%PDF", "y el adjunto es un PDF de verdad")
    c.cierto(len(crudo) > 800, "con contenido, no un archivo vacio")

    # Y LA PUERTA DE VUELTA, la que evita que salga dos veces.
    main.proveeduria_correo_enviado({"id": o2["id"], "ok": True, "detalle": "x"}, token=tok)
    c.cierto(o2["id"] not in [x["id"] for x in pv.ordenes_sin_mandar(conn)],
             "avisada por el script, deja de estar pendiente")
    try:
        main.proveeduria_correo_enviado({"id": o2["id"]}, token="no")
        c.cierto(False, "avisar sin llave no deberia funcionar")
    except main.HTTPException as e:
        c.igual(e.status_code, 403, "avisar tambien pide la llave")

    # EL CODIGO SE ENTREGA ARMADO, con la direccion y la llave ya puestas: un script que
    # hay que completar a mano se instala mal una vez de cada tres.
    class _Pedido:
        base_url = "https://cwl-ops.up.railway.app/"
    armado = main.proveeduria_correo_conexion(_Pedido(), user=USUARIO)
    # RAILWAY ATIENDE DETRAS DE UN PROXY y segun como arranque el servidor puede verse a
    # si mismo como «http». Google seguiria la redireccion a https, pero al seguirla
    # convierte el POST del aviso de vuelta en un GET: el correo saldria y el aviso de «ya
    # salio» no llegaria nunca, o sea la misma orden saliendo cada cinco minutos.
    class _PedidoSinTls:
        base_url = "http://cwl-ops.up.railway.app/"
    c.cierto("http://cwl-ops" not in
             main.proveeduria_correo_conexion(_PedidoSinTls(), user=USUARIO)["codigo"],
             "el script apunta a https aunque el servidor se vea a si mismo como http")
    # Pero en la maquina de alguien que lo prueba, http es lo correcto y no hay proxy.
    class _PedidoLocal:
        base_url = "http://localhost:8000/"
    c.cierto("http://localhost:8000" in
             main.proveeduria_correo_conexion(_PedidoLocal(), user=USUARIO)["codigo"],
             "y en local se deja http, que es lo que hay")
    c.cierto("___URL___" not in armado["codigo"] and "___LLAVE___" not in armado["codigo"],
             "no quedan huecos por llenar a mano")
    c.cierto(tok in armado["codigo"], "la llave va puesta")
    c.cierto("https://cwl-ops.up.railway.app/api/proveeduria/correo/pendientes"
             in armado["codigo"].replace("' + ruta + '", "")
             or "cwl-ops.up.railway.app" in armado["codigo"], "y la direccion tambien")
    c.cierto("MailApp.sendEmail" in armado["codigo"], "es el script que manda el correo")
    c.cierto("attachments" in armado["codigo"], "con el PDF adjunto")

    # LOS DOS VALORES VAN EN LA LINEA 1 Y EN UNA SOLA LINEA. Son lo unico del archivo que
    # lleva un valor escrito, o sea lo unico que puede llegar mal de un portapapeles: una
    # comilla recta que se vuelve tipografica se ve igual en pantalla y rompe el parseo.
    # En la linea 1 Google señala la linea 1, que se lee entera de un vistazo. Pasado dos
    # veces: señalaba la linea 31 primero y la 40 despues, y hubo que ir a buscarla.
    primera = armado["codigo"].split("\n")[0]
    c.cierto(primera.startswith("function config()"), "la configuracion va en la linea 1")
    c.cierto(tok in primera and "cwl-ops" in primera,
             "con la llave y la direccion las dos ahi")
    c.cierto("'" not in primera,
             "con comillas dobles, que son las que menos se convierten solas")
    c.cierto("var APP" not in armado["codigo"] and "var LLAVE" not in armado["codigo"],
             "y no quedan sueltas en medio del archivo")

    # EL ORDEN IMPORTA: se anota ANTES de mandar. Si el correo sale y el aviso de vuelta
    # falla —se cayo el internet justo ahi—, la proxima corrida volveria a encontrarla
    # pendiente y el proveedor recibiria el mismo pedido dos veces.
    cod = armado["codigo"]
    # Primero que la anotacion EXISTA: comparar dos posiciones cuando una es -1 da
    # «si» por casualidad, y la prueba pasaria con el script sin anotar nada.
    donde_anota = cod.find("anotarPendienteDeAviso(o.id)")
    donde_manda = cod.find("MailApp.sendEmail")
    c.cierto(donde_anota >= 0, "el script anota la orden antes de que salga")
    c.cierto(donde_manda >= 0, "y manda el correo")
    c.cierto(donde_anota < donde_manda, "se anota antes de mandar, no despues")
    c.cierto("getRemainingDailyQuota" in cod,
             "y mira la cuota de Gmail antes: pasarse no da error, da correos que no llegan")

    # Y LA LLAVE SOLO LA VE QUIEN ADMINISTRA, no todo el que usa la bodega: con ella en la
    # mano se piden las ordenes sin sesion.
    import inspect
    firma = inspect.getsource(main.proveeduria_correo_conexion)
    c.cierto('exige("usuarios")' in firma, "la pantalla de la llave pide ser administrador")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("function verScriptDeCorreo(" in pantalla, "y la pantalla lo entrega")
    c.cierto("correo/conexion/rehacer" in pantalla, "con como cambiar la llave")

    # EL BOTON DICE LO QUE HACE Y PREGUNTA ANTES. Antes decia «Ya se le mandó al
    # proveedor» —una anotacion de algo ya hecho— y ahora es lo que lo manda: la unica
    # accion de la pantalla que sale del lodge y que no se puede deshacer.
    c.cierto("Aprobar y mandar al proveedor" in pantalla,
             "el boton dice que aprueba y manda")
    c.cierto("Ya se le mandó al proveedor" not in pantalla,
             "y no queda el texto viejo, que decia lo contrario")
    fn = pantalla[pantalla.find("async function marcarPedidaPv("):]
    fn = fn[:fn.find("\n}")]
    c.cierto("confirm(" in fn, "pregunta antes de mandarla")
    c.cierto("proveedor_correo" in fn, "y dice a quien le va a llegar")
    conn.close()


PRUEBAS = [
    el_stock_es_una_resta_y_no_una_columna,
    una_orden_pedida_no_es_mercaderia_en_bodega,
    cada_departamento_lleva_su_bodega_y_el_general_las_suma,
    ingreso_y_Ingreso_son_lo_mismo,
    el_codigo_que_excel_devuelve_con_coma_es_el_mismo_producto,
    una_orden_puede_llegar_a_medias,
    un_espacio_al_final_del_codigo_no_pierde_la_mercaderia,
    el_codigo_repetido_no_se_funde_en_silencio,
    lo_que_la_hoja_trae_mal_se_enseña,
    sin_precio_no_se_inventa_un_cero,
    importar_dos_veces_da_lo_mismo_y_no_el_doble,
    las_pestañas_calculadas_no_entran_como_un_segundo_inventario,
    ninguna_fila_se_pierde_en_silencio,
    el_documento_se_guarda_una_vez_y_no_por_linea,
    el_restaurante_registra_una_salida_de_bodega,
    una_salida_que_deja_la_bodega_en_negativo_avisa_pero_no_bloquea,
    el_ajuste_se_escribe_como_lo_contado_y_no_como_la_diferencia,
    no_se_mueve_un_codigo_que_no_esta_en_el_catalogo,
    reimportar_la_hoja_no_borra_lo_registrado_en_la_app,
    un_movimiento_mal_puesto_se_puede_borrar_y_el_de_la_hoja_no,
    la_numeracion_sigue_la_que_ya_hay,
    la_pantalla_deja_registrar_las_tres_cosas,
    una_orden_de_compra_no_suma_al_inventario_hasta_que_llega,
    una_orden_se_puede_recibir_a_medias,
    solicitada_y_pedida_al_proveedor_son_dos_cosas,
    la_orden_guarda_el_precio_que_se_pidio,
    el_precio_se_puede_corregir_al_recibir,
    las_lineas_a_medio_camino_se_limpian_sin_tocar_el_inventario,
    el_inventario_inicial_queda_TAL_CUAL_lo_dice_el_archivo,
    un_codigo_repetido_en_el_archivo_no_hunde_el_stock,
    una_pestaña_sin_valores_calculados_no_vacia_la_bodega,
    la_vista_previa_no_esconde_lo_que_NO_va_a_borrar,
    borrar_ordenes_viejas_no_suelta_sus_frenos_solo,
    una_orden_de_compra_no_se_arma_con_cualquier_cosa,
    el_PDF_de_la_orden_lleva_la_direccion_de_ENTREGA,
    el_PDF_dice_cuando_el_total_esta_incompleto,
    una_orden_larga_sale_entera_en_varias_paginas,
    la_pantalla_tiene_el_ciclo_entero_de_la_compra,
    la_ocupacion_sale_de_UNA_funcion_para_las_dos_pantallas,
    el_cuarto_de_guias_no_sube_la_ocupacion,
    el_pedido_sugerido_se_mueve_con_la_ocupacion,
    lo_que_ya_esta_pedido_no_se_vuelve_a_pedir,
    no_se_le_inventa_un_minimo_a_nadie,
    los_niveles_vienen_de_la_hoja_y_son_por_bodega,
    se_dice_a_que_proveedor_toca_pedirle_hoy,
    la_pantalla_lleva_del_sugerido_a_la_orden,
    el_consumo_se_mide_POR_PERSONA_y_no_en_total,
    el_ajuste_de_inventario_no_es_consumo,
    la_merma_se_cuenta_aparte_del_consumo,
    cada_bodega_se_divide_entre_lo_que_le_toca,
    el_consumo_se_compara_con_el_periodo_anterior,
    el_consumo_del_dia_de_hoy_no_entra,
    la_pantalla_de_consumo_dice_con_que_lo_calculo,
    el_minimo_se_puede_poner_desde_la_pantalla,
    el_maximo_no_puede_ser_menor_que_el_minimo,
    reimportar_la_hoja_no_borra_los_niveles_puestos_a_mano,
    la_lista_de_lo_que_hay_que_revisar_se_puede_bajar,
    la_pantalla_deja_poner_el_nivel_donde_se_mira_el_stock,
    el_boton_no_le_aparece_a_nadie_hasta_que_se_enciende,
    al_arrancar_se_le_enciende_SOLO_a_quien_administra,
    la_pantalla_pide_las_dos_vistas_y_enseña_lo_que_hay_que_revisar,
    una_orden_de_la_hoja_se_recibe_desde_la_app,
    reimportar_la_hoja_no_borra_lo_recibido_aqui,
    la_mercaderia_entra_a_la_bodega_de_la_linea,
    una_linea_sin_bodega_ninguna_no_se_recibe,
    las_ordenes_se_piden_por_fecha_y_por_lo_que_falta,
    la_lista_de_ordenes_dice_lo_que_deja_fuera,
    la_pantalla_abre_en_el_dia_y_deja_llegar_a_lo_pendiente,
    una_compra_externa_pasa_por_tres_manos_antes_de_ser_inventario,
    lo_que_entra_al_inventario_es_lo_que_la_bodega_conto,
    un_paso_se_puede_saltar_pero_no_se_puede_desandar,
    el_estado_de_la_orden_es_el_de_su_linea_menos_avanzada,
    recibir_sigue_siendo_el_ultimo_paso_y_no_un_camino_aparte,
    la_pantalla_enseña_el_camino_y_quien_dio_cada_paso,
    cada_paso_puede_llevar_su_prueba,
    una_prueba_que_no_es_una_prueba_no_se_guarda,
    borrar_una_prueba_no_deshace_el_paso,
    la_prueba_entra_en_el_respaldo_de_archivos,
    la_pantalla_sube_la_prueba_y_dice_cuando_falta,
    cada_filtro_pide_su_propio_permiso,
    la_pantalla_no_enseña_un_paso_que_no_se_puede_dar,
    se_señala_cuando_el_doble_filtro_lo_dio_una_sola_persona,
    los_dos_permisos_no_le_salen_a_nadie_por_su_cuenta,
    el_dia_del_cambio_quien_ya_recibia_sigue_recibiendo,
    lo_que_falto_se_pone_en_dinero,
    la_nota_de_credito_aplica_el_rebajo,
    asumir_un_faltante_pide_un_motivo,
    no_se_acredita_una_orden_que_llego_completa,
    la_lista_de_reclamos_ordena_por_lo_que_duele,
    el_camino_entero_del_reclamo_por_la_pantalla,
    el_sugerido_genera_una_orden_por_proveedor_y_bodega,
    una_orden_que_falla_no_tumba_a_las_demas,
    la_pantalla_genera_en_lote_pero_no_manda_nada,
    el_correo_lo_manda_el_script_y_nadie_mas,
    el_script_de_google_manda_la_orden_con_el_pdf_adjunto,
    la_orden_generada_por_error_se_puede_borrar,
    el_proveedor_se_puede_crear_desde_la_ficha,
    reimportar_la_hoja_no_se_lleva_lo_creado_aqui,
    reimportar_no_revienta_por_lo_que_la_aplicacion_esta_usando,
    un_conteo_que_no_se_entiende_no_se_cuenta_como_que_coincide,
    la_hoja_de_proveeduria_no_se_puede_subir_como_conteo,
    el_ajuste_tambien_sabe_quitar_y_agregar,
    el_conteo_fisico_se_sube_desde_un_excel,
    la_nota_de_credito_se_escribe_en_cantidades,
    la_cuenta_se_busca_escribiendo,
    la_cuenta_es_una_para_toda_la_orden,
    la_orden_a_medio_armar_queda_como_borrador,
    la_tabla_de_borradores_nace_en_una_base_que_ya_existia,
    la_pantalla_guarda_el_borrador_mientras_se_escribe,
    el_estado_de_la_orden_cambia_con_el_avance,
    el_paso_de_facturada_ya_no_existe,
    la_prueba_del_envio_por_correo_es_el_pdf_de_la_orden,
    la_sugerencia_que_no_se_va_a_pedir_se_descarta,
    el_catalogo_se_edita_desde_la_pantalla,
    la_factura_se_fotografia_con_la_camara,
]


if __name__ == "__main__":
    sys.exit(comun.correr("proveeduria", PRUEBAS))
