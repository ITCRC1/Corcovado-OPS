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


def _pantalla():
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        return f.read()


def _funcion(pantalla, cabeza):
    """El cuerpo de una funcion de la pantalla, hasta su llave de cierre en la columna 0."""
    i = pantalla.find(cabeza)
    if i < 0:
        return ""
    return pantalla[i:pantalla.find("\n}", i)]


def _reserva_de_la_pantalla(pantalla, area):
    """La lista 'renglones' de un area dentro de COMB_AREAS."""
    bloque = pantalla[pantalla.find("const COMB_AREAS = {"):]
    bloque = bloque[:bloque.find("\n};")]
    i = bloque.find(f"\n  {area}: {{")
    if i < 0:
        return ""
    j = bloque.find("renglones: [", i)
    return bloque[j:bloque.find("]", j)]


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
    #
    # Desde que hay tres areas, la lista de reserva es una por area (COMB_AREAS), y cada
    # una tiene que traer exactamente lo que el backend le da a esa area.
    pantalla = _pantalla()
    c.cierto("const renglones = (d.renglones || []).length ? d.renglones : a.renglones"
             in pantalla, "la pantalla trae una lista de reserva")
    for area in cb.AREAS:
        reserva = _reserva_de_la_pantalla(pantalla, area)
        c.cierto(bool(reserva), f"hay lista de reserva para {area}")
        for renglon in cb.renglones_de(area):
            c.cierto(renglon in reserva,
                     f"y la de {area} tambien trae «{renglon}»")
        c.igual(reserva.count('"'), 2 * len(cb.renglones_de(area)),
                f"y no trae renglones que su boleta rechazaria ({area})")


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

        c.cierto("exige_combustible" not in fuente,
                 f"{nombre} no pide el permiso del inventario")

    # El permiso 'combustible' existe, pero es el del INVENTARIO de Controles financieros
    # (probar_inventario_combustible): pedir combustible no lo necesita.
    import auth
    c.cierto("Controles financieros" in dict(auth.PANTALLAS).get("combustible", ""),
             "el permiso 'combustible' es el de la pestaña del inventario, no el de pedir")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    # VA DENTRO DE TRANSPORTE y no en el menu: no hay boton nuevo en la barra.
    # (Antes se miraba que no existiera «irAPantalla(17)»; desde 2026-12 ese botón es el
    # de Controles diarios financieros, así que se mira el nombre.)
    c.cierto('<span class="largo">Combustible' not in pantalla, "no agrega un boton al menu")
    # (Desde que la comparten tres areas, la seccion la arma seccionCombustible(area).)
    c.cierto('${seccionCombustible("transporte")}' in pantalla,
             "vive dentro de la pantalla de Transporte")
    c.cierto('panel: "comb-panel",' in pantalla and '<div id="${a.panel}"></div>' in pantalla,
             "con su panel, que arranca vacio")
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


def mantenimiento_pide_diesel_y_proveeduria_gasolina(c):
    """LO PIDIO EL LODGE (2026-12-30): «en mantenimiento hay que hacer un control de
    solicitud de diesel, similar al que ya existe en transporte, y otro de gasolina en
    proveeduria».

    Es la misma boleta con otro dueño. Lo que tiene que quedar fijo:
      · CADA AREA NUMERA LAS SUYAS desde uno: el numero se lee en el papel, y con un
        consecutivo compartido a Transporte le saltarian numeros que nunca hizo.
      · CADA UNA PIDE SOLO LO SUYO: un renglon de gasolina en la boleta de diesel haria
        que «cuanto diesel pidio Mantenimiento» contara galones que no son diesel.
      · LAS SUMAS NO SE MEZCLAN: la pantalla de cada area enseña lo suyo."""
    conn, cb = _base()

    # LOS RENGLONES DEL PAPEL DE CADA AREA son los de su combustible.
    c.igual(cb.renglones_de("transporte"), cb.RENGLONES,
            "Transporte sigue con los seis renglones del papel")
    c.igual(cb.renglones_de("mantenimiento"),
            ("Diesel pichinga 20 gls", "Diesel tanqueta 277 gls"),
            "Mantenimiento trae solo los de diesel")
    c.igual(len(cb.renglones_de("proveeduria")), 4, "Proveeduria trae los cuatro de gasolina")
    c.cierto(all("Gasolina" in r for r in cb.renglones_de("proveeduria")),
             "y ninguno es de diesel")

    t1 = cb.crear(conn, {"fecha": "2026-12-10", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "4"}]})
    t2 = cb.crear(conn, {"fecha": "2026-12-11", "lineas": [
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": "2"}]})
    m1 = cb.crear(conn, {"fecha": "2026-12-12", "solicitado_por": "Tobías Arce",
                         "lineas": [
                             {"producto": "Diesel tanqueta 277 gls", "cantidad": "1"},
                             # EN BLANCO, de otro combustible: no se guarda, asi que no
                             # tiene por que rechazar la boleta.
                             {"producto": "Gasolina regular pichinga 18 gls",
                              "cantidad": ""}]},
                  usuario="pruebas", area="mantenimiento")
    p1 = cb.crear(conn, {"fecha": "2026-12-12", "lineas": [
        {"producto": "Gasolina regular pichinga 15 gls", "cantidad": "6"}]},
        area="proveeduria")
    c.igual((t1["numero"], t2["numero"]), (1, 2), "Transporte numera las suyas")
    c.igual(m1["numero"], 1, "Mantenimiento empieza en uno, aunque Transporte vaya por el 2")
    c.igual(p1["numero"], 1, "y Proveeduria tambien")
    c.igual((m1["area"], p1["area"], t1["area"]),
            ("mantenimiento", "proveeduria", "transporte"), "cada una sabe de quien es")
    c.igual(len(m1["lineas"]), 1, "el renglon en blanco no entra")
    c.igual(cb.siguiente_numero(conn, "mantenimiento"), 2, "la proxima de Mantenimiento es la 2")
    c.igual(cb.siguiente_numero(conn), 3, "y la de Transporte la 3")

    # CADA UNA PIDE SOLO LO SUYO.
    for area, producto, dice in (
            ("mantenimiento", "Gasolina regular pichinga 18 gls", "Proveeduría"),
            ("proveeduria", "Diesel pichinga 20 gls", "Mantenimiento"),
            ("mantenimiento", "Diesel o gasolina 20 gls", "solo de diesel")):
        try:
            cb.crear(conn, {"lineas": [{"producto": producto, "cantidad": "3"}]}, area=area)
            c.cierto(False, f"«{producto}» no deberia entrar en la boleta de {area}")
        except cb.BoletaInvalida as e:
            c.cierto(dice in str(e), f"«{producto}» se rechaza en {area} y dice por que")
    c.igual(cb.siguiente_numero(conn, "mantenimiento"), 2,
            "y una boleta rechazada no gasta numero")
    # «disel» sin la e es la falta mas comun al escribir el renglon a mano.
    m2 = cb.crear(conn, {"lineas": [{"producto": "Disel pichinga 15 gls", "cantidad": "2"}]},
                  area="mantenimiento")
    c.igual(m2["numero"], 2, "«disel» escrito a mano tambien es diesel")
    c.cierto("Disel pichinga 15 gls" in cb.productos(conn, "mantenimiento"),
             "y queda ofrecido la proxima vez en Mantenimiento")
    c.cierto("Disel pichinga 15 gls" not in cb.productos(conn),
             "pero no en Transporte, que no lo escribio")
    c.cierto(not any("Gasolina" in p for p in cb.productos(conn, "mantenimiento")),
             "a Mantenimiento no se le ofrece gasolina, aunque Transporte la haya pedido")

    # LAS SUMAS NO SE MEZCLAN.
    c.igual(cb.resumen(conn, area="mantenimiento")["galones"], 277 + 30,
            "Mantenimiento: una tanqueta y dos pichingas de 15")
    c.igual(cb.resumen(conn, area="mantenimiento")["boletas"], 2, "en dos boletas")
    c.igual(cb.resumen(conn, area="proveeduria")["galones"], 90, "Proveeduria: 6 de 15")
    c.igual(cb.resumen(conn)["galones"], 80 + 36, "y Transporte sigue con lo suyo")
    c.igual([b["numero"] for b in cb.listar(conn, area="proveeduria")], [1],
            "la lista de Proveeduria solo trae la suya")
    c.igual(len(cb.listar(conn)), 2, "y la de Transporte las suyas")

    # UN AREA QUE NO EXISTE NO SE INVENTA.
    try:
        cb.crear(conn, {"lineas": [{"producto": "Diesel 20 gls", "cantidad": "1"}]},
                 area="cocina")
        c.cierto(False, "un area desconocida no deberia entrar")
    except cb.BoletaInvalida:
        c.cierto(True, "un area desconocida se rechaza")

    # EL DIESEL DE MANTENIMIENTO ENTRA AL TANQUE DE LA PLANTA (Controles financieros): es
    # diesel que entro al lodge. La gasolina de Proveeduria no.
    import indicadores
    compras, _ = indicadores.compras_diesel(conn, datetime.date(2026, 12, 12),
                                            datetime.date(2026, 12, 12))
    c.igual(round(compras.get("2026-12-12", 0), 1), round(277 * indicadores.LITROS_POR_GALON, 1),
            "la tanqueta de Mantenimiento cuenta como diesel comprado; la gasolina no")
    conn.close()

    # EL PDF DICE DE QUE AREA ES: en la bomba, la n.º 1 de Mantenimiento y la n.º 1 de
    # Transporte solo se distinguen por el encabezado.
    import combustible_pdf as cbpdf
    for d, titulo in ((m1, "DI\\311SEL MANTENIMIENTO"), (p1, "GASOLINA PROVEEDUR\\315A"),
                      (t1, "COMBUSTIBLE HOTEL")):
        texto = _texto_del_pdf(cbpdf.generar(d, {}).getvalue())
        c.cierto(titulo in texto, f"la boleta de {d['area']} dice «{titulo}»")


def un_permiso_no_alcanza_para_las_boletas_de_otra_area(c):
    """CADA AREA CON SU PERMISO, a la vista en la firma del endpoint: quien pide diesel
    para la planta es quien maneja Mantenimiento, y la gasolina la maneja Proveeduria.

    Y LA FORMA DE ESQUIVARLO: las boletas se piden por id, que es un numero en la
    direccion. Sin comprobar el area, quien tiene permiso de Mantenimiento bajaria o
    BORRARIA las de Transporte probando numeros."""
    conn, cb = _base()
    import main
    from fastapi import HTTPException

    t = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "5"}]})
    m = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]},
                 area="mantenimiento")
    conn.close()

    # EL PERMISO, PROBADO DE VERDAD: se corre la dependencia que FastAPI le pone a cada
    # ruta, con un usuario que solo tiene Transporte.
    solo_transporte = {"usuario": "t", "permisos_json": '{"transporte": "escribir"}'}
    solo_mant = {"usuario": "m", "permisos_json": '{"mantenimiento": "escribir"}'}
    solo_pv = {"usuario": "p", "permisos_json": '{"proveeduria": "escribir"}'}

    def deja(ruta, metodo, user):
        for r in main.app.routes:
            if getattr(r, "path", None) == ruta and metodo in getattr(r, "methods", ()):
                for dep in r.dependant.dependencies:
                    if dep.name == "user":
                        try:
                            dep.call(user=user)
                            return True
                        except HTTPException:
                            return False
        raise AssertionError(f"no existe {metodo} {ruta}")

    for ruta, metodo, quien, otro in (
            ("/api/mantenimiento/diesel", "GET", solo_mant, solo_transporte),
            ("/api/mantenimiento/diesel", "POST", solo_mant, solo_pv),
            ("/api/mantenimiento/diesel/{boleta_id}/pdf", "GET", solo_mant, solo_transporte),
            ("/api/mantenimiento/diesel/{boleta_id}", "DELETE", solo_mant, solo_pv),
            ("/api/proveeduria/gasolina", "GET", solo_pv, solo_mant),
            ("/api/proveeduria/gasolina", "POST", solo_pv, solo_transporte),
            ("/api/proveeduria/gasolina/{boleta_id}/pdf", "GET", solo_pv, solo_mant),
            ("/api/proveeduria/gasolina/{boleta_id}", "DELETE", solo_pv, solo_transporte),
            ("/api/combustible", "POST", solo_transporte, solo_mant)):
        c.cierto(deja(ruta, metodo, quien), f"{metodo} {ruta}: su area entra")
        c.cierto(not deja(ruta, metodo, otro), f"{metodo} {ruta}: otra area no")
    solo_ver = {"usuario": "v", "permisos_json": '{"mantenimiento": "ver"}'}
    c.cierto(deja("/api/mantenimiento/diesel", "GET", solo_ver), "con solo ver, se mira")
    c.cierto(not deja("/api/mantenimiento/diesel", "POST", solo_ver), "pero no se crea")

    # LA FORMA DE ESQUIVARLO: pedir por la ruta de Mantenimiento el id de Transporte.
    for llamada, que in ((lambda: main.diesel_mant_pdf(t["id"], user=solo_mant), "bajar"),
                         (lambda: main.gasolina_pv_pdf(m["id"], user=solo_pv), "bajar")):
        try:
            llamada()
            c.cierto(False, f"no deberia poder {que} la boleta de otra area")
        except HTTPException as e:
            c.igual(e.status_code, 404, f"{que} la boleta de otra area da «no existe»")
    try:
        main.diesel_mant_borrar(t["id"], user=solo_mant)
        c.cierto(False, "Mantenimiento no deberia borrar una boleta de Transporte")
    except HTTPException as e:
        c.igual(e.status_code, 400, "borrar la de otra area se rechaza")
    conn = comun.conexion()
    c.cierto(cb.boleta(conn, t["id"]) is not None, "y la boleta de Transporte sigue ahi")
    conn.close()

    # Y POR SU RUTA, LO SUYO SI: el listado trae lo de su area y el PDF sale.
    lst = main.diesel_mant_listar(user=solo_mant)
    c.igual([b["numero"] for b in lst["boletas"]], [1], "Mantenimiento ve solo la suya")
    c.igual(lst["renglones"], list(cb.renglones_de("mantenimiento")),
            "con los renglones de diesel")
    c.igual(lst["siguiente"], 2, "y el numero de su proxima boleta")
    r = main.diesel_mant_pdf(m["id"], user=solo_mant)
    c.cierto(r.body[:4] == b"%PDF", "el PDF de Mantenimiento sale")
    c.cierto('filename="Diesel_Mantenimiento_1.pdf"' in r.headers["content-disposition"],
             "con un nombre que dice de quien es")
    creada = main.gasolina_pv_crear({"lineas": [
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": "3"}]}, user=solo_pv)
    c.igual((creada["boleta"]["area"], creada["boleta"]["numero"]), ("proveeduria", 1),
            "Proveeduria crea la suya por su ruta")
    try:
        main.gasolina_pv_crear({"lineas": [
            {"producto": "Diesel pichinga 20 gls", "cantidad": "3"}]}, user=solo_pv)
        c.cierto(False, "diesel por la ruta de gasolina no deberia entrar")
    except HTTPException as e:
        c.igual(e.status_code, 400, "y el diesel por su ruta se rechaza con un 400 que dice por que")


def la_base_vieja_pasa_a_numerar_por_area_sin_perder_renglones(c):
    """LA BASE DE PRODUCCION TIENE LA TABLA VIEJA, con `numero UNIQUE` a secas. Un
    UNIQUE no se quita con ALTER TABLE, asi que init_db rehace la tabla.

    EL PELIGRO ES SILENCIOSO: los renglones apuntan a la boleta con ON DELETE CASCADE, y
    con las llaves foraneas encendidas el DROP de la tabla vieja borra TODOS los
    renglones. Las boletas quedarian ahi, con su numero y su fecha, y vacias.

    Se prueba sobre una base con la tabla VIEJA puesta a mano y datos dentro: una base
    nueva nace con la tabla nueva y la migracion no llegaria a correr."""
    comun.base_limpia().close()
    conn = comun.conexion()
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.executescript("""
        DROP TABLE comb_linea;
        DROP TABLE comb_boleta;
        CREATE TABLE comb_boleta (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            numero INTEGER NOT NULL UNIQUE,
            fecha TEXT NOT NULL,
            solicitado_por TEXT,
            observaciones TEXT,
            creado_por TEXT,
            creado_en TEXT DEFAULT (datetime('now'))
        );
        CREATE INDEX idx_comb_fecha ON comb_boleta(fecha);
        CREATE TABLE comb_linea (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            boleta_id INTEGER NOT NULL REFERENCES comb_boleta(id) ON DELETE CASCADE,
            producto TEXT NOT NULL,
            cantidad REAL NOT NULL,
            orden INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX idx_comb_linea_bol ON comb_linea(boleta_id);
        INSERT INTO comb_boleta (id, numero, fecha, solicitado_por, creado_por)
            VALUES (1, 41, '2026-11-02', 'Iker Solano', 'pruebas'),
                   (2, 42, '2026-11-20', NULL, 'pruebas'),
                   (5, 43, '2026-12-01', 'Iker Solano', NULL);
        INSERT INTO comb_linea (boleta_id, producto, cantidad, orden) VALUES
            (1, 'Diesel pichinga 20 gls', 10, 0),
            (1, 'Gasolina regular pichinga 18 gls', 8, 1),
            (2, 'Diesel tanqueta 277 gls', 1, 0),
            (5, 'Diesel pichinga 20 gls', 3, 0);
    """)
    conn.commit()
    conn.close()

    import init_db
    import combustible as cb
    init_db.init_db(reset=False)

    conn = comun.conexion()
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(comb_boleta)")}
    c.cierto("area" in columnas, "la tabla tiene la columna del area")
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_linea").fetchone()[0], 4,
            "LOS CUATRO RENGLONES SIGUEN AHI: el DROP no los arrastro en cascada")
    c.igual([(r["id"], r["numero"], r["area"]) for r in conn.execute(
                "SELECT id, numero, area FROM comb_boleta ORDER BY id")],
            [(1, 41, "transporte"), (2, 42, "transporte"), (5, 43, "transporte")],
            "las boletas conservan su id y su numero, y son todas de Transporte")
    b1 = cb.boleta(conn, 1)
    c.igual([(l["producto"], l["cantidad"]) for l in b1["lineas"]],
            [("Diesel pichinga 20 gls", 10), ("Gasolina regular pichinga 18 gls", 8)],
            "y cada una con sus renglones, en su orden")
    c.igual(b1["solicitado_por"], "Iker Solano", "y con quien la pidio")
    c.igual(cb.resumen(conn)["galones"], 200 + 144 + 277 + 60,
            "el total de Transporte es el mismo de antes")
    c.igual(cb.siguiente_numero(conn), 44, "Transporte sigue su numeracion: la proxima es la 44")

    # LO QUE LA TABLA VIEJA NO DEJABA: un 1 de Mantenimiento con un 41 de Transporte ya
    # existente no choca, y un numero repetido DENTRO del area si.
    m = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "2"}]},
                 area="mantenimiento")
    c.igual(m["numero"], 1, "Mantenimiento empieza en uno")
    import sqlite3
    try:
        conn.execute("INSERT INTO comb_boleta (area, numero, fecha) "
                     "VALUES ('transporte', 41, '2026-12-30')")
        c.cierto(False, "dos boletas de Transporte con el mismo numero no deberian caber")
    except sqlite3.IntegrityError:
        c.cierto(True, "y dentro de un area el numero sigue siendo unico")
    conn.rollback()

    # LA LLAVE FORANEA SIGUE VIVA despues de rehacer la tabla: borrar una boleta se lleva
    # sus renglones, que es de lo que depende cb.borrar.
    c.igual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1,
            "las llaves foraneas quedan encendidas")
    cb.borrar(conn, 2)
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_linea WHERE boleta_id = 2").fetchone()[0],
            0, "borrar una boleta se lleva sus renglones")
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_linea").fetchone()[0], 4,
            "y solo los suyos (quedan 3 viejos y el de Mantenimiento)")
    conn.close()

    # Y CORRERLA OTRA VEZ NO HACE NADA: es lo que pasa en cada arranque.
    conn = comun.conexion()
    c.igual(init_db._combustible_por_area(conn), 0, "la segunda vez no rehace nada")
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_boleta").fetchone()[0], 3,
            "y no toca las boletas")
    conn.close()


def el_diesel_y_la_gasolina_viven_en_sus_pantallas(c):
    """EL DIESEL, AL PIE DE MANTENIMIENTO, plegado como en Transporte: los reportes son lo
    que se mira cada dia. LA GASOLINA, COMO PESTAÑA DE PROVEEDURIA: ahi debajo hay
    cientos de productos, y una seccion al final quedaria donde nadie llega."""
    import combustible as cb
    import main
    pantalla = _pantalla()

    mant = _funcion(pantalla, "function pintarMantenimiento(")
    c.cierto('${seccionCombustible("mantenimiento")}' in mant,
             "la seccion del diesel esta en la pantalla de Mantenimiento")
    pv = _funcion(pantalla, "function pintarProveeduria(")
    c.cierto('["gasolina", "⛽ Gasolina", null]' in pv, "Proveeduria tiene la pestaña Gasolina")
    c.cierto('window._pvVista === "gasolina" ? seccionCombustible("proveeduria")' in pv,
             "que enseña la seccion de la gasolina")
    vista = _funcion(pantalla, "function verVistaPv(")
    c.cierto('clave === "gasolina") verCombustible({}, "proveeduria")' in vista,
             "y la abre de una vez al entrar a la pestaña")

    # CADA AREA HABLA CON SU RUTA Y MIRA SU PERMISO: si la pantalla de Mantenimiento
    # mandara a /api/combustible, crearia boletas de Transporte con el permiso de otro.
    for area, ruta, permiso in (("transporte", "/api/combustible", "transporte"),
                                ("mantenimiento", "/api/mantenimiento/diesel", "mantenimiento"),
                                ("proveeduria", "/api/proveeduria/gasolina", "proveeduria")):
        bloque = pantalla[pantalla.find(f"\n  {area}: {{", pantalla.find("const COMB_AREAS")):]
        bloque = bloque[:bloque.find("\n  },")]
        c.cierto(f'api: "{ruta}", permiso: "{permiso}"' in bloque,
                 f"{area} usa {ruta} y el permiso de {permiso}")
        c.cierto(any(getattr(r, "path", None) == ruta for r in main.app.routes),
                 f"y {ruta} existe en el servidor")
    for cabeza in ("async function guardarBoletaComb(", "async function bajarBoletaComb(",
                   "async function borrarBoletaComb(", "async function verCombustible("):
        cuerpo = _funcion(pantalla, cabeza)
        c.cierto("/api/combustible" not in cuerpo,
                 f"{cabeza.split('function ')[1]} no lleva la ruta de Transporte escrita a mano")
    c.cierto("window._combArea = area" in _funcion(pantalla, "function nuevaBoletaComb("),
             "la boleta abierta recuerda de que area es, para guardarla en la suya")
    c.cierto(set(cb.AREAS) == {"transporte", "mantenimiento", "proveeduria"},
             "son las tres areas")


PRUEBAS = [
    mantenimiento_pide_diesel_y_proveeduria_gasolina,
    un_permiso_no_alcanza_para_las_boletas_de_otra_area,
    la_base_vieja_pasa_a_numerar_por_area_sin_perder_renglones,
    el_diesel_y_la_gasolina_viven_en_sus_pantallas,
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
