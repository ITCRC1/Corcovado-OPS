"""Las boletas de solicitud de combustible.

POR QUE ESTA SUITE. Lo que se reemplaza es una boleta de papel que se llena a mano y se
firma con lapicero. El papel funciona para lo suyo -- se entrega en la bomba y alguien la
firma -- y falla en lo otro: con las boletas en una carpeta, «cuanto diesel se pidio en
noviembre» es contar a mano hoja por hoja, asi que NO SE CUENTA NUNCA. Y entonces nadie
sabe cuanto combustible entra al lodge.

Lo que hay que fijar:

  · LA SUMA POR TIPO es la razon de digitalizar esto. Si agrupa mal, el numero que
    aparece es peor que no tenerlo: se lee como si fuera cierto.
  · EL PDF TIENE QUE SALIR DE VERDAD. La boleta se imprime y se lleva; un PDF que no se
    genera convierte el boton en papel mojado justo cuando alguien esta saliendo.
  · EL NUMERO NO SE REUSA. Se lee en el papel que alguien ya tiene en la mano.
  · LOS RENGLONES EN BLANCO NO ENTRAN. En el papel casi siempre se pide uno o dos
    productos, no los cuatro, y guardar ceros haria que la suma contara boletas que no
    pidieron nada de ese producto.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
USUARIO = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
           "permisos_json": '{"transporte": "escribir"}'}


def _base():
    comun.base_limpia().close()
    import combustible as cb
    return comun.conexion(), cb


def _texto_del_pdf(crudo):
    """Lo que el PDF DICE, descomprimiendo sus flujos.

    HACE FALTA DESCOMPRIMIR: reportlab guarda el contenido de la pagina con FlateDecode,
    asi que buscar el texto en los bytes crudos no encuentra nada -- y una prueba que
    buscara ahi pasaria por vacia, diciendo que el PDF dice lo que haga falta.

    Se mira lo que dice el archivo y no lo que el codigo pretende escribir: son dos cosas
    distintas, y la que importa es la que llega a la bomba.
    """
    import base64
    import re
    import zlib
    salida = []
    for trozo in re.findall(rb"stream\r?\n(.*?)endstream", crudo, re.S):
        datos = trozo.strip()
        # SON DOS CAPAS, no una: reportlab guarda el contenido como ASCII85Decode +
        # FlateDecode. Buscando el texto en los bytes crudos no aparece nada, y
        # descomprimiendo solo con zlib tampoco -- el flujo empieza con «Gasb», que es
        # ASCII85 y no un encabezado de zlib. Costo un rato encontrarlo.
        if datos.endswith(b"~>"):
            try:
                datos = base64.a85decode(datos[:-2])
            except ValueError:
                pass
        try:
            # decompressobj() y no decompress(): para en cuanto el flujo termina y no se
            # queja de lo que venga despues.
            salida.append(zlib.decompressobj().decompress(datos).decode("latin-1"))
        except zlib.error:
            salida.append(datos.decode("latin-1", "ignore"))
    return "\n".join(salida)


def una_boleta_se_llena_como_el_papel(c):
    """LOS CAMPOS SON LOS DE LA BOLETA DE PAPEL -- fecha, renglones de producto y
    «solicitado por»-- porque quien la llena ya los conoce. Pedirle campos nuevos seria
    hacerle aprender un formulario para hacer lo que ya hacia."""
    conn, cb = _base()

    d = cb.crear(conn, {
        "fecha": "2026-12-03", "solicitado_por": "Marvin",
        "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "15"},
                   {"producto": "Gasolina regular / pichinga 20 gls", "cantidad": "16"}]},
        usuario="pruebas")
    c.igual(d["numero"], 1, "la primera boleta lleva el numero 1")
    c.igual(d["fecha"], "2026-12-03", "con su fecha")
    c.igual(d["solicitado_por"], "Marvin", "y quien la pide")
    c.igual(len(d["lineas"]), 2, "y los renglones que se llenaron")
    c.igual(d["creado_por"], "pruebas",
            "y aparte, quien la hizo en el sistema: es distinto de la firma")

    # LOS RENGLONES DEL PAPEL VIENEN PUESTOS, para que llenarla sea escribir numeros.
    c.igual(len(cb.RENGLONES), 6, "son los seis renglones de la boleta")
    c.cierto(any("Diesel" in r for r in cb.RENGLONES), "con el diesel")
    c.cierto(all("gls" in r.lower() for r in cb.RENGLONES),
             "y cada uno dice su medida, que es donde vive el tamaño del envase")

    # LOS RENGLONES EN BLANCO NO ENTRAN. En el papel casi siempre se piden uno o dos
    # productos; guardar ceros haria que la suma por tipo contara boletas que no pidieron
    # nada de ese producto.
    d2 = cb.crear(conn, {"lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "8"},
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": ""},
        {"producto": "Gasolina regular pichinga 15 gls", "cantidad": "0"},
        {"producto": "", "cantidad": "5"}]})
    c.igual(len(d2["lineas"]), 1, "solo entra el renglon con cantidad")
    c.igual(d2["fecha"], datetime.date.today().isoformat(),
            "y sin fecha escrita se pone la de hoy")

    # UNA BOLETA QUE NO PIDE NADA NO ES UNA BOLETA.
    try:
        cb.crear(conn, {"lineas": [{"producto": "Diesel", "cantidad": ""}]})
        c.cierto(False, "una boleta vacia no deberia entrar")
    except cb.BoletaInvalida as e:
        c.cierto("no pide nada" in str(e), "se dice que no pide nada")
    try:
        cb.crear(conn, {"lineas": [{"producto": "Diesel", "cantidad": "ocho"}]})
        c.cierto(False, "una cantidad que no es un numero no deberia entrar")
    except cb.BoletaInvalida as e:
        c.cierto("no se entiende" in str(e), "y que la cantidad no se entiende")

    # EL NUMERO SIGUE AL ULTIMO. Quien entrega el combustible lee ese numero en el papel.
    c.igual(d2["numero"], 2, "la segunda lleva el 2")
    c.igual(cb.siguiente_numero(conn), 3, "y la proxima seria la 3")
    conn.close()


def se_puede_agregar_un_renglon_escrito_a_mano(c):
    """LO PIDIO EL LODGE mirando su propia boleta: «agregar esa linea con el nombre
    escrito en lapicero a la solicitud».

    En la foto, encima del primer renglon hay uno agregado a mano. O sea que los cuatro
    del papel son un punto de partida y no una lista cerrada -- y una lista cerrada
    obligaria a anotar ese pedido en el renglon equivocado, que es justo lo que ensucia
    la suma por tipo."""
    conn, cb = _base()

    c.cierto("Diesel pichinga 15 gls" not in cb.productos(conn),
             "de entrada ese renglon no existe")
    cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 15 gls", "cantidad": "2"}]})
    c.cierto("Diesel pichinga 15 gls" in cb.productos(conn),
             "escrito una vez, queda ofrecido para la proxima")
    # Y SIN DUPLICAR los que ya estaban en la lista del papel.
    c.igual(cb.productos(conn).count("Diesel pichinga 20 gls"), 1,
            "sin duplicar los del papel")
    c.cierto(len(cb.productos(conn)) == len(cb.RENGLONES) + 1,
             "la lista crece de a uno")

    # Y CUENTA APARTE EN LA SUMA, que es el punto: una pichinga de 15 no es una de 20.
    tot = {t["producto"]: t["cantidad"] for t in cb.totales(conn)}
    c.igual(tot.get("Diesel pichinga 15 gls"), 2, "y se suma como lo que es")
    c.cierto("Diesel pichinga 20 gls" not in tot,
             "sin mezclarse con la pichinga de otra medida")
    conn.close()


def las_tanquetas_son_un_renglon_mas_y_miden_277_galones(c):
    """LO PIDIO EL LODGE: una tanqueta de gasolina y otra de diesel, de 277 galones.

    VAN COMO UN RENGLON MAS Y NO COMO UNA COSA APARTE. Una tanqueta es otro envase, igual
    que la pichinga: lo unico que cambia es cuanto le cabe. Tratarlas como un tipo
    distinto obligaria a sumar dos cosas por separado y volver a juntarlas para saber
    cuanto combustible entro al lodge, que es justo lo que esta pantalla existe para no
    tener que hacer.

    Y EL NUMERO QUE SE ESCRIBE SON TANQUETAS, NO GALONES, como en todos los demas
    renglones. Un «1» son 277 galones. Si algun dia alguien le quitara el «277 gls» al
    nombre, el renglon dejaria de sumar en el total SIN AVISAR -- se guardaria igual y la
    cantidad se seguiria viendo, pero quedaria fuera de los galones. Por eso aqui se
    comprueba que la medida se lee del nombre, y no solo que el renglon exista."""
    conn, cb = _base()

    diesel = "Diesel tanqueta 277 gls"
    gasolina = "Gasolina regular tanqueta 277 gls"
    c.cierto(diesel in cb.RENGLONES, "la tanqueta de diesel viene puesta en la boleta")
    c.cierto(gasolina in cb.RENGLONES, "y la de gasolina tambien")

    # LA MEDIDA SE LEE DEL NOMBRE. Es lo que convierte tanquetas en galones.
    c.igual(cb.galones_por_unidad(diesel), 277, "una tanqueta de diesel son 277 galones")
    c.igual(cb.galones_por_unidad(gasolina), 277, "y una de gasolina, otros 277")

    # VAN AL FINAL: las pichingas son el pedido de todos los dias y se llenan primero.
    c.cierto(cb.RENGLONES.index(diesel) > cb.RENGLONES.index("Diesel pichinga 20 gls"),
             "y van despues de las pichingas, que es lo que se pide a diario")

    # SE SUMAN CON LO DEMAS, que es la razon de que la medida viva en el nombre.
    cb.crear(conn, {"fecha": "2026-12-09", "lineas": [
        {"producto": diesel, "cantidad": "2"},
        {"producto": "Diesel pichinga 20 gls", "cantidad": "3"}]})
    tot = {t["producto"]: t for t in cb.totales(conn)}
    c.igual(tot[diesel]["galones"], 554, "dos tanquetas de diesel son 554 galones")
    c.igual(tot["Diesel pichinga 20 gls"]["galones"], 60,
            "y la pichinga de diesel cuenta aparte: 277 galones no son 20")
    r = cb.resumen(conn)
    c.igual(r["galones"], 614, "el total suma tanquetas con pichingas: 554 + 60")
    c.igual(r["sin_medida"], [],
            "y ninguna queda fuera del total por no decir su medida")

    # UNA TANQUETA A MEDIAS TAMBIEN. Un tanque de 277 galones casi nunca se llena exacto,
    # y el renglon tiene que aguantar el decimal sin convertirlo en otra cosa.
    cb.crear(conn, {"lineas": [{"producto": gasolina, "cantidad": "0.5"}]})
    tot = {t["producto"]: t for t in cb.totales(conn)}
    c.igual(tot[gasolina]["galones"], 138.5, "media tanqueta son 138.5 galones")
    conn.close()

    # LA PANTALLA TIENE SU PROPIA COPIA DE LA LISTA, para cuando la API todavia no
    # contesto. Si se agrega un renglon en el backend y ahi no, la boleta sale incompleta
    # justo el dia que la carga falle -- y ese dia nadie esta revisando la lista.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    i = pantalla.find("const renglones = (d.renglones")
    c.cierto(i > 0, "la pantalla trae una lista de reserva")
    reserva = pantalla[i:pantalla.find("];", i)]
    for renglon in cb.RENGLONES:
        c.cierto(renglon in reserva,
                 f"y su lista de reserva tambien trae «{renglon}»")


def la_suma_por_tipo_es_la_razon_de_digitalizar_esto(c):
    """EN PAPEL ESTE NUMERO NO EXISTE. Habria que contar hoja por hoja, asi que no se
    cuenta -- y nadie sabe cuanto combustible entra al lodge.

    SE AGRUPA POR EL NOMBRE DEL RENGLON, que es donde vive la medida. Agrupar por «diesel»
    a secas juntaria pichingas de 20 con pichingas de 15 en un numero que no quiere decir
    nada, y que ademas se leeria como si fuera cierto."""
    conn, cb = _base()

    cb.crear(conn, {"fecha": "2026-11-05", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "10"}]})
    cb.crear(conn, {"fecha": "2026-11-20", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "5"},
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": "8"}]})
    cb.crear(conn, {"fecha": "2026-12-03", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "7"}]})

    todo = {t["producto"]: t for t in cb.totales(conn)}
    c.igual(todo["Diesel pichinga 20 gls"]["cantidad"], 22, "suma los tres pedidos")
    c.igual(todo["Diesel pichinga 20 gls"]["boletas"], 3,
            "y dice en cuantas boletas fue: 22 en tres viajes no es lo mismo que en uno")
    c.igual(todo["Gasolina regular pichinga 18 gls"]["cantidad"], 8, "y el otro producto")

    # LO QUE SE ESCRIBE SON PICHINGAS, NO GALONES. Lo confirmo el lodge mirando su propia
    # boleta: el «8» del renglon de 18 gls son OCHO PICHINGAS, o sea 144 galones.
    #
    # Y el galon es la unica unidad en que los renglones se pueden sumar entre si: «8» de
    # una medida y «22» de otra no se pueden ni comparar.
    c.igual(todo["Gasolina regular pichinga 18 gls"]["galones"], 144,
            "8 pichingas de 18 son 144 galones")
    c.igual(todo["Diesel pichinga 20 gls"]["galones"], 440, "y 22 de 20 son 440")
    c.igual(todo["Diesel pichinga 20 gls"]["galones_por_unidad"], 20,
            "el tamaño sale del NOMBRE del renglon, que es donde lo escribe el lodge")
    c.igual(cb.resumen(conn)["galones"], 584, "y el total del periodo son 584 galones")

    # FILTRABLE POR FECHA, que es la otra mitad de lo que se pidio.
    nov = {t["producto"]: t["cantidad"]
           for t in cb.totales(conn, desde="2026-11-01", hasta="2026-11-30")}
    c.igual(nov["Diesel pichinga 20 gls"], 15, "en noviembre, 15")
    c.igual(nov["Gasolina regular pichinga 18 gls"], 8, "y 8 de la otra")
    dic = {t["producto"]: t["cantidad"]
           for t in cb.totales(conn, desde="2026-12-01")}
    c.igual(dic["Diesel pichinga 20 gls"], 7, "en diciembre, 7")
    c.cierto("Gasolina regular pichinga 18 gls" not in dic,
             "y lo que no se pidio en diciembre no aparece con cero")

    # LA LISTA USA EL MISMO FILTRO que el total: si enseñaran periodos distintos, la suma
    # de arriba no cuadraria con las boletas de abajo y nadie sabria cual creer.
    c.igual(len(cb.listar(conn, desde="2026-11-01", hasta="2026-11-30")), 2,
            "la lista acota igual que el total")
    c.igual(len(cb.listar(conn)), 3, "y sin filtro salen todas")
    # De la mas nueva a la mas vieja: lo ultimo que se pidio es lo que se busca.
    c.igual([b["fecha"] for b in cb.listar(conn)][0], "2026-12-03",
            "la mas reciente primero")
    conn.close()


def el_renglon_sin_medida_no_se_suma_en_galones(c):
    """NO SE INVENTA UN TAMAÑO. El lodge escribe renglones a mano, y uno sin la medida
    --«diesel extra»-- no se puede pasar a galones.

    SUMARLO COMO CERO haria que el total pareciera completo cuando no lo esta, que es la
    peor de las dos mentiras posibles: un total bajo se nota, un total que parece
    completo no. SUPONERLE UN TAMAÑO seria peor todavia: inventaria combustible que nadie
    pidio. Se deja fuera y se dice cual."""
    conn, cb = _base()

    c.igual(cb.galones_por_unidad("Diesel pichinga 20 gls"), 20, "lee «20 gls»")
    c.igual(cb.galones_por_unidad("Gasolina regular / pichinga 20 gls"), 20,
            "aunque el nombre traiga una barra")
    c.igual(cb.galones_por_unidad("Diesel pichinga 15 gl"), 15, "y «gl» en singular")
    c.igual(cb.galones_por_unidad("Aceite 5 galones"), 5, "y «galones» escrito entero")
    c.igual(cb.galones_por_unidad("Diesel extra"), None,
            "pero si el nombre no dice la medida, no se inventa una")
    # CON DOS MEDIDAS EN EL NOMBRE manda la ULTIMA, que es la de la pichinga: el nombre
    # se lee «tantos galones, EN pichinga de tanto», y lo que multiplica la cantidad es
    # el tamaño del envase.
    #
    # Hizo falta un nombre con DOS coincidencias de verdad para probarlo: con «Diesel 2
    # pichingas 20 gls» hay una sola --«pichingas» no empieza por «gl»-- asi que la
    # prueba pasaba igual tomando la primera, y no probaba nada.
    c.igual(cb.galones_por_unidad("Aceite 1 gl / pichinga 5 gls"), 5,
            "con dos medidas manda la ultima, que es la de la pichinga")
    c.igual(cb.galones_por_unidad("Diesel 2 pichingas 20 gls"), 20,
            "y un numero suelto que no es medida no estorba")

    cb.crear(conn, {"lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "3"},
        {"producto": "Diesel extra", "cantidad": "9"}]})
    r = cb.resumen(conn)
    c.igual(r["galones"], 60, "el total solo cuenta lo que se puede convertir")
    c.igual(r["sin_medida"], ["Diesel extra"], "y dice cual quedo fuera")
    # LA CANTIDAD SI SE GUARDA Y SE ENSEÑA: lo que no se puede es pasarla a galones.
    cantidades = {t["producto"]: t["cantidad"] for t in r["productos"]}
    c.igual(cantidades["Diesel extra"], 9, "la cantidad se sigue viendo")
    conn.close()

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    c.cierto("sin medida" in pantalla, "la pantalla lo marca")
    c.cierto("No entran en el total" in pantalla,
             "y dice que ese renglon no entra en el total, en vez de dejarlo pasar")
    c.cierto("<th>Pichingas</th>" in pantalla and "<th>Galones</th>" in pantalla,
             "y van las dos columnas: lo que se escribio y lo que significa")


def el_pdf_sale_de_verdad_y_se_parece_al_papel(c):
    """LA BOLETA SE IMPRIME Y SE LLEVA A LA BOMBA. Un PDF que no se genera convierte el
    boton en papel mojado justo cuando alguien esta saliendo.

    SE GENERA, NO SE GUARDA: se arma desde las filas cada vez, igual que el de una orden
    de compra. Guardar el archivo seria guardar dos veces lo mismo, y el dia que se
    corrigiera una fila el PDF guardado seguiria diciendo lo de antes."""
    conn, cb = _base()
    import combustible_pdf as cbpdf

    d = cb.crear(conn, {"fecha": "2026-12-03", "solicitado_por": "Marvin",
                        "observaciones": "para el bote",
                        "lineas": [
                            {"producto": "Diesel pichinga 20 gls", "cantidad": "15"},
                            {"producto": "Gasolina regular pichinga 18 gls",
                             "cantidad": "8"}]},
                 usuario="pruebas")
    buf = cbpdf.generar(d, {"razon_social": "Corcovado Wilderness Lodge"})
    crudo = buf.getvalue()
    c.cierto(crudo[:4] == b"%PDF", "es un PDF de verdad")
    c.cierto(len(crudo) > 1000, "con contenido, no un archivo vacio")

    # LO QUE TIENE QUE DECIR, leido del archivo y no del codigo.
    texto = _texto_del_pdf(crudo)
    for trozo in ("SOLICITUD DE PRODUCTO", "COMBUSTIBLE HOTEL", "FECHA",
                  "SOLICITADO POR"):
        c.cierto(trozo in texto, f"la boleta dice «{trozo}», como el papel")
    c.cierto("Marvin" in texto, "y quien la pide")
    c.cierto("Boleta N" in texto, "con su numero, que es por lo que se busca despues")

    # LA FECHA COMO SE ESCRIBE EN EL PAPEL: «3-12-26» y no «2026-12-03».
    c.igual(cbpdf._fecha("2026-12-03"), "3-12-26", "la fecha va como en el papel")
    # Y LA CANTIDAD SIN DECIMALES cuando no los tiene: en el papel se escribe «8».
    c.igual(cbpdf._cantidad(8.0), "8", "«8» y no «8.0»")
    c.igual(cbpdf._cantidad(15.5), "15.5", "pero los decimales de verdad se respetan")

    # NO SE GUARDA EN NINGUN LADO: no hay columna de archivo ni carpeta.
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(comb_boleta)")}
    c.cierto("archivo" not in columnas and "pdf" not in columnas,
             "el PDF no se guarda: se genera cada vez")
    conn.close()


def una_boleta_creada_por_error_se_borra_sin_reusar_el_numero(c):
    """EL NUMERO SE LEE EN EL PAPEL que alguien ya tiene en la mano. Reutilizarlo haria
    que dos boletas distintas llevaran el mismo numero, y la que se entrego seguiria
    existiendo fuera del sistema."""
    conn, cb = _base()
    b1 = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls",
                                     "cantidad": "5"}]})
    b2 = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls",
                                     "cantidad": "6"}]})
    c.igual((b1["numero"], b2["numero"]), (1, 2), "van una detras de otra")

    cb.borrar(conn, b2["id"])
    c.igual(cb.boleta(conn, b2["id"]), None, "la boleta ya no esta")
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_linea WHERE boleta_id = ?",
                         (b2["id"],)).fetchone()[0], 0, "ni sus renglones")
    # Y SU CANTIDAD SALE DE LA SUMA, que es lo que hace que borrar sirva de algo.
    c.igual({t["producto"]: t["cantidad"] for t in cb.totales(conn)}
            ["Diesel pichinga 20 gls"], 5, "y deja de contar en el total")

    b3 = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls",
                                     "cantidad": "7"}]})
    c.igual(b3["numero"], 2,
            "el numero sigue al mayor que QUEDA: el 2 se puede volver a usar solo "
            "porque la boleta que lo tenia ya no existe")

    try:
        cb.borrar(conn, 9999)
        c.cierto(False, "borrar algo que no existe deberia avisar")
    except cb.BoletaInvalida:
        c.cierto(True, "borrar lo que no existe se rechaza")
    conn.close()


def vive_en_transporte_sin_estorbar(c):
    """LO PIDIO EL LODGE: «no quiero que sea tan invasivo en la parte de transporte, mas
    como una funcion adicional ahi en ese tab».

    Y es correcto por tamaño: las entradas y salidas del dia son lo que se mira cada
    mañana en esa pantalla, y una seccion abierta encima les quitaria el sitio aunque se
    use una vez al dia."""
    import main
    import inspect

    # CON EL PERMISO DE TRANSPORTE y no con uno propio: un permiso mas es una casilla mas
    # que repartir en Usuarios, y quien pide combustible es quien ya maneja el transporte.
    for nombre, pide in (("combustible_listar", 'exige("transporte")'),
                         ("combustible_crear", 'exige("transporte", escribir=True)'),
                         ("combustible_pdf", 'exige("transporte")'),
                         ("combustible_borrar", 'exige("transporte", escribir=True)')):
        fuente = inspect.getsource(getattr(main, nombre))
        c.cierto(pide in fuente, f"{nombre} pide el permiso de transporte")

    import auth
    c.cierto("combustible" not in [k for k, _ in auth.PANTALLAS],
             "no estrena un permiso propio")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    # VA DENTRO DE TRANSPORTE y no en el menu: no hay boton nuevo en la barra.
    # (Antes se miraba que no existiera «irAPantalla(17)»; desde 2026-12 ese botón es el
    # de Controles diarios financieros, así que se mira el nombre.)
    c.cierto('<span class="largo">Combustible' not in pantalla, "no agrega un boton al menu")
    c.cierto('<div id="comb-panel">' in pantalla, "vive dentro de la pantalla de Transporte")
    # Y PLEGADA: el panel arranca vacio y el boton lo alterna.
    ver = pantalla[pantalla.find("async function verCombustible("):]
    ver = ver[:ver.find("\n}")]
    c.cierto('panel.dataset.abierto === "si"' in ver,
             "el boton alterna: se abre para mirar y se cierra")
    c.cierto('panel.innerHTML = ""' in ver, "y arranca plegada, sin quitarle sitio al dia")

    # EL PDF SE BAJA SOLO AL CREARLA: la boleta se hace para imprimirla y llevarla, asi
    # que dejarlo en otro boton significaria acordarse de dos pasos.
    guardar = pantalla[pantalla.find("async function guardarBoletaComb("):]
    guardar = guardar[:guardar.find("\n}")]
    c.cierto("bajarBoletaComb(" in guardar, "crear la boleta baja el PDF de una vez")

    # Y BORRAR AVISA de que el numero no se reutiliza y de que el papel ya entregado
    # sigue existiendo fuera del sistema.
    bor = pantalla[pantalla.find("async function borrarBoletaComb("):]
    bor = bor[:bor.find("\n}")]
    c.cierto("if (!confirm(" in bor, "borrar pregunta antes")
    # LAS DOS MITADES DEL AVISO, no una: son dos cosas distintas y cada una cambia la
    # decision. Mirando solo una, romper la otra pasaba desapercibido.
    c.cierto("NO se reutiliza" in bor,
             "diciendo que el numero no se vuelve a usar")
    c.cierto("fuera del sistema" in bor,
             "y que la hoja impresa sigue existiendo aunque se borre aqui")


PRUEBAS = [
    una_boleta_se_llena_como_el_papel,
    se_puede_agregar_un_renglon_escrito_a_mano,
    las_tanquetas_son_un_renglon_mas_y_miden_277_galones,
    la_suma_por_tipo_es_la_razon_de_digitalizar_esto,
    el_renglon_sin_medida_no_se_suma_en_galones,
    el_pdf_sale_de_verdad_y_se_parece_al_papel,
    una_boleta_creada_por_error_se_borra_sin_reusar_el_numero,
    vive_en_transporte_sin_estorbar,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Combustible", PRUEBAS))
