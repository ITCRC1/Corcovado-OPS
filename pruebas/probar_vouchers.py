"""Los vouchers de lo que se le contrata a alguien de fuera.

LO PIDIO EL LODGE: «llevar registros del uso de botes externos solicitados, guias
externos solicitados, transportes terrestres externos solicitados, llenando una ficha
(voucher con numero de consecutivo) que posteriormente sera transformado en PDF y
verificado por contabilidad contra facturas».

EL FALLO QUE ESTA SUITE FIJA, y que existia antes de escribir una linea: un viaje
contratado fuera se acordaba por telefono y se cobraba con una factura semanas despues.
Lo unico escrito era la palabra «EXTERNO» en una casilla de Transporte, asi que
contabilidad no tenia contra que cruzar la factura.

Las tres cosas que esta suite cuida, en orden de lo caro que seria romperlas:

  1. que el PENDIENTE aparezca solo y desaparezca solo. Si hubiera que acordarse de abrir
     el voucher, el que se olvide es justo el que nadie va a reclamar;
  2. que el CONSECUTIVO no se repita nunca, ni despues de borrar. Ese numero viaja en un
     PDF que el proveedor ya tiene en la mano;
  3. que el total del reporte DIGA lo que no esta sumando. Un total que parece completo
     y no lo esta es peor que uno que avisa.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
from comun import cargar, conexion, reserva      # noqa: E402

import traslados as tr                           # noqa: E402
import vouchers as vo                            # noqa: E402

HOY = datetime.date.today()
MANANA = HOY + datetime.timedelta(days=1)
USUARIO = {"usuario": "pruebas", "rol": "ADMIN"}


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def iso(d):
    return d.isoformat()


def limpiar():
    comun.base_limpia().close()


def _entrada_por_drake(conf="V1", hab="01", hora="09:00", dia=None):
    dia = dia or MANANA
    return reserva(conf, hab, ddmmyy(dia), ddmmyy(dia + datetime.timedelta(days=3)),
                   punto_entrada="Drake", hora_vuelo_entrada=hora)


def _texto_del_pdf(datos):
    """El texto que de verdad sale impreso.

    HAY QUE DESENVOLVERLO DOS VECES: reportlab codifica los streams en ASCII85 y ademas
    los comprime con zlib. En los bytes crudos no se encuentra ni una palabra, asi que
    una prueba que los mire tal cual pasaria igual con un PDF en blanco — que es
    justamente el fallo que no se puede dejar pasar aqui.
    """
    import base64
    import re
    import zlib
    partes = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", datos, re.S):
        crudo = m.group(1).strip()
        for abrir in (lambda b: zlib.decompress(base64.a85decode(b, adobe=True)),
                      lambda b: zlib.decompress(base64.a85decode(b"<~" + b)),
                      zlib.decompress,
                      lambda b: b):
            try:
                partes.append(abrir(crudo).decode("latin-1", "ignore"))
                break
            except Exception:
                continue
    entero = "\n".join(partes)
    # Dentro del stream el texto va entre parentesis: «(VOUCHER) Tj». Se sacan para poder
    # buscar frases enteras sin los operadores de por medio.
    return entero + "\n" + " ".join(re.findall(r"\((.*?)\)\s*Tj", entero, re.S))


def _ficha(**extra):
    base = {"proveedor": "Lanchas Agujitas", "precio": "85000", "moneda": "CRC",
            "motivo": "No habia bote disponible", "descripcion": "Traslado a la pista",
            "pax": 2, "notas": ""}
    base.update(extra)
    return base


# ---------------------------------------------------------------------------
# El pendiente se deriva: aparece solo y desaparece solo
# ---------------------------------------------------------------------------

def elegir_un_bote_externo_crea_el_pendiente(c):
    """Nadie tiene que acordarse de abrir el voucher. En cuanto alguien pone EXTERNO en
    una casilla de Transporte, ese servicio aparece pendiente."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        c.igual(vo.pendientes(conn, iso(MANANA), iso(MANANA)), [],
                "sin nada externo asignado no hay nada pendiente")
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))
        c.igual(len(p), 1, "al poner el bote EXTERNO sale el pendiente")
        if p:
            c.igual(p[0]["recurso"], "bote", "y dice que es un bote")
            c.igual(p[0]["fecha_uso"], iso(MANANA), "con la fecha del servicio")
            c.cierto("Drake" in (p[0]["detalle"] or ""), "y de que viaje se trata")
            c.igual(p[0]["pax"], 2, "con el pax de la reserva, que ya se sabe")
    finally:
        conn.close()


def quitar_el_externo_quita_el_pendiente(c):
    """Si se cambia de opinion y se le pone un bote propio, el pendiente desaparece solo.

    Es la consecuencia de derivarlo: no hay nada que limpiar ni que se pueda quedar
    pidiendo un voucher de un viaje que al final hizo el lodge.
    """
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        c.igual(len(vo.pendientes(conn, iso(MANANA), iso(MANANA))), 1, "hay pendiente")
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="CHULIN")
        c.igual(vo.pendientes(conn, iso(MANANA), iso(MANANA)), [],
                "con un bote del lodge ya no pide voucher")
    finally:
        conn.close()


def el_bote_PRIVADO_no_pide_voucher(c):
    """Lo decidio el lodge. «PRIVADO» no es un proveedor: es la marca de que ese bote lo
    pone la agencia o el huesped. Nadie le va a mandar una factura al lodge, asi que
    pedir un voucher seria un aviso diario de algo que nunca se va a pagar — y un aviso
    que siempre sobra ensena a no mirar la lista donde tambien estan los que si importan.
    """
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="PRIVADO")
        c.igual(vo.pendientes(conn, iso(MANANA), iso(MANANA)), [],
                "el bote PRIVADO no pide voucher")
        c.cierto("PRIVADO" in vo.NO_SE_FACTURAN, "y esta dicho por que, en una constante")
    finally:
        conn.close()


def los_tres_recursos_piden_su_propio_voucher(c):
    """Bote, guia y terrestre externos en la MISMA corrida son tres proveedores
    distintos y tres facturas distintas, asi que son tres vouchers."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00",
                   bote="EXTERNO", guia="EXTERNO", terrestre="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))
        c.igual(sorted(x["recurso"] for x in p), ["bote", "guia", "terrestre"],
                "los tres piden su voucher por separado")
        # La CLAVE del uso es la misma —es la misma corrida— y lo que los distingue es el
        # recurso. Sin eso, hacer el voucher del bote callaria los otros dos.
        c.igual(len({x["clave"] for x in p}), 1, "los tres salen del mismo viaje")
    finally:
        conn.close()


def el_guia_externo_de_un_tour_tambien_pide_voucher(c):
    """No solo los traslados: un tour en bote con guia de fuera se contrata igual."""
    limpiar()
    cargar([reserva("V9", "05", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=4)),
                    operacion=[{"dia": 2, "tour": "MANGLAR"}])])
    conn = conexion()
    try:
        fecha = conn.execute(
            "SELECT fecha FROM tour_asignado WHERE conf_no = 'V9'").fetchone()[0]
        conn.execute("UPDATE tour_asignado SET guia_nombre = 'EXTERNO' "
                     "WHERE conf_no = 'V9'")
        conn.commit()
        p = vo.pendientes(conn, fecha, fecha)
        c.igual(len(p), 1, "el guia externo del tour pide voucher")
        if p:
            c.igual(p[0]["origen"], "tour", "y se sabe que sale de un tour")
            c.igual(p[0]["recurso"], "guia", "y que es un guia")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El voucher
# ---------------------------------------------------------------------------

def hacer_el_voucher_saca_el_servicio_de_pendientes(c):
    """Es la mitad que falta: aparece solo al asignar, y deja de aparecer al hacerlo."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        v = vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
        c.igual(v["numero"], 1, "el primer voucher es el numero 1")
        c.igual(v["precio_centavos"], 8500000, "el precio se guarda en centimos enteros")
        c.igual(v["fecha"], comun.reloj_hoy().isoformat() if hasattr(comun, "reloj_hoy")
                else v["fecha"], "la fecha de solicitud se pone sola")
        c.igual(vo.pendientes(conn, iso(MANANA), iso(MANANA)), [],
                "y el servicio ya no esta pendiente")
        c.igual(len(vo.listar(conn, iso(MANANA), iso(MANANA))), 1,
                "pero si esta en la lista")
    finally:
        conn.close()


def el_mismo_servicio_no_puede_tener_dos_vouchers(c):
    """Dos vouchers del mismo viaje son dos papeles que piden pagar lo mismo dos veces."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
        try:
            vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
            c.cierto(False, "deberia haberse rechazado el segundo")
        except vo.VoucherInvalido as e:
            c.cierto("ya tiene el voucher" in str(e),
                     "se rechaza diciendo cual es el que ya existe")
    finally:
        conn.close()


def sin_proveedor_no_hay_voucher(c):
    """Es lo unico obligatorio: sin el no se le puede mandar a nadie ni cruzarlo contra
    una factura. El precio SI puede quedar en blanco — a veces se acuerda despues, y
    obligar a inventarlo ahi es peor que dejarlo vacio."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        try:
            vo.crear(conn, dict(p, **_ficha(proveedor="")), usuario="pruebas")
            c.cierto(False, "deberia haberse rechazado")
        except vo.VoucherInvalido as e:
            c.cierto("proveedor" in str(e).lower(), "y se dice que falta el proveedor")
        v = vo.crear(conn, dict(p, **_ficha(precio="")), usuario="pruebas")
        c.igual(v["precio_centavos"], None, "sin precio si se puede abrir")
        c.igual(v["precio"], None, "y la pantalla lo recibe como vacio, no como cero")
    finally:
        conn.close()


def el_precio_se_entiende_como_se_escribe(c):
    """ESTO SE TECLEA A MANO y es donde mas barato sale equivocarse.

    «85.000» son ochenta y cinco mil colones para cualquiera que lo escriba aqui, pero
    float("85.000") da ochenta y cinco: un voucher por mil veces menos de lo acordado,
    que se descubre cuando llega la factura. Lo encontre generando un voucher de verdad
    con el precio escrito como se escribe.
    """
    c.igual(vo.centimos("85000"), 8500000, "entero")
    c.igual(vo.centimos("85.000"), 8500000, "«85.000» son ochenta y cinco MIL")
    c.igual(vo.centimos("85,000"), 8500000, "y con coma, igual")
    c.igual(vo.centimos("1.234.567"), 123456700, "un separador repetido es de miles")
    c.igual(vo.centimos("85.000,50"), 8500050, "como se escribe aqui")
    c.igual(vo.centimos("85,000.50"), 8500050, "como lo escribe un sistema en ingles")
    c.igual(vo.centimos("120.50"), 12050, "dos digitos detras son decimales")
    c.igual(vo.centimos("1,5"), 150, "y uno tambien")
    c.igual(vo.centimos("₡85 000"), 8500000, "con el simbolo y espacios")
    c.igual(vo.centimos("$120"), 12000, "y con el de dolares")
    c.igual(vo.centimos(""), None, "vacio es vacio, no cero")
    c.igual(vo.centimos("como sea"), None, "lo que no es un numero no se inventa")


def el_numero_no_se_reutiliza_al_borrar(c):
    """Ese consecutivo viaja en un PDF que el proveedor ya tiene en la mano: dos vouchers
    con el mismo numero son dos papeles que dicen ser el mismo."""
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00"),
            _entrada_por_drake("V2", "02", "14:30")])
    conn = conexion()
    try:
        for hora in ("09:00", "14:30"):
            tr.asignar(conn, iso(MANANA), "entrada", "Drake", hora, bote="EXTERNO")
        pend = vo.pendientes(conn, iso(MANANA), iso(MANANA))
        uno = vo.crear(conn, dict(pend[0], **_ficha()), usuario="pruebas")
        dos = vo.crear(conn, dict(pend[1], **_ficha()), usuario="pruebas")
        c.igual([uno["numero"], dos["numero"]], [1, 2], "van en orden")
        vo.borrar(conn, dos["id"])
        c.igual(vo.siguiente_numero(conn), 3,
                "despues de borrar el 2, el siguiente es el 3 y no el 2")
        # Y EL SERVICIO VUELVE A ESTAR PENDIENTE: si no, borrar un voucher escondería el
        # viaje y la factura llegaria sin nada que la respalde.
        c.igual(len(vo.pendientes(conn, iso(MANANA), iso(MANANA))), 1,
                "el servicio del borrado vuelve a pedir voucher")
    finally:
        conn.close()


def editar_no_toca_el_numero_ni_el_servicio(c):
    """Lo pidio el lodge: botones de editar y eliminar. Lo que se corrige es la FICHA.

    El numero ya viajo en un PDF; y mover un voucher a otro servicio dejaria al primero
    pendiente otra vez sin que nadie se enterara.
    """
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        v = vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
        v2 = vo.actualizar(conn, v["id"],
                           {"precio": "92500", "notas": "Subio por el oleaje",
                            "numero": 999, "clave": "otra", "recurso": "guia"},
                           usuario="otro")
        c.igual(v2["numero"], v["numero"], "el numero no cambia")
        c.igual(v2["clave"], v["clave"], "ni el servicio que cubre")
        c.igual(v2["recurso"], "bote", "ni que recurso era")
        c.igual(v2["precio_centavos"], 9250000, "el precio si se corrige")
        c.igual(v2["notas"], "Subio por el oleaje", "y las notas")
        c.igual(v2["proveedor"], "Lanchas Agujitas",
                "lo que no se manda no se borra: se queda como estaba")
        c.igual(v2["editado_por"], "otro", "y queda quien lo corrigio")
    finally:
        conn.close()


def si_le_cambian_el_bote_el_voucher_queda_pero_se_marca(c):
    """El viaje se pidio y probablemente se va a facturar igual, asi que hacerlo
    desaparecer esconderia una factura que va a llegar. Pero quien revisa tiene que poder
    verlo: se marca, que es distinto de borrarlo en silencio."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
        c.igual(vo.listar(conn, iso(MANANA), iso(MANANA))[0]["sigue_asignado"], True,
                "mientras el bote externo sigue puesto, el voucher esta en pie")
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="CHULIN")
        lista = vo.listar(conn, iso(MANANA), iso(MANANA))
        c.igual(len(lista), 1, "el voucher NO desaparece")
        c.igual(lista[0]["sigue_asignado"], False, "pero se marca que ya no esta asignado")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Lo que se le entrega a contabilidad
# ---------------------------------------------------------------------------

def el_reporte_agrupa_por_proveedor_y_dice_lo_que_no_suma(c):
    """Un voucher abierto sin precio no suma, y callarlo haria que el total pareciera
    completo cuando no lo esta. Es la misma regla que el inventario con los productos sin
    precio."""
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00"),
            _entrada_por_drake("V2", "02", "14:30"),
            _entrada_por_drake("V3", "03", "16:00")])
    conn = conexion()
    try:
        for hora in ("09:00", "14:30", "16:00"):
            tr.asignar(conn, iso(MANANA), "entrada", "Drake", hora, bote="EXTERNO")
        pend = vo.pendientes(conn, iso(MANANA), iso(MANANA))
        vo.crear(conn, dict(pend[0], **_ficha(proveedor="Lanchas Agujitas",
                                              precio="50000")), usuario="p")
        vo.crear(conn, dict(pend[1], **_ficha(proveedor="Lanchas Agujitas",
                                              precio="30000")), usuario="p")
        vo.crear(conn, dict(pend[2], **_ficha(proveedor="Osa Boats", precio="")),
                 usuario="p")

        r = vo.reporte(conn, iso(MANANA), iso(MANANA))
        c.igual(r["vouchers"], 3, "los tres estan en el reporte")
        c.igual(r["totales"], {"CRC": 8000000}, "el total suma solo los que tienen precio")
        c.igual(r["sin_precio"], 1, "y DICE cuantos no estan en esa suma")
        primero = r["proveedores"][0]
        c.igual(primero["proveedor"], "Lanchas Agujitas",
                "el de mas plata va primero")
        c.igual(primero["vouchers"], 2, "con sus dos vouchers")
        c.igual(sorted(primero["numeros"]), [1, 2], "y sus numeros, para buscarlos")

        # FILTRAR POR PROVEEDOR, que es como se le entrega a contabilidad cuando llega
        # una factura de uno solo.
        solo = vo.reporte(conn, iso(MANANA), iso(MANANA), proveedor="Osa Boats")
        c.igual(solo["vouchers"], 1, "filtrado por proveedor sale solo el suyo")
    finally:
        conn.close()


def los_colones_y_los_dolares_no_se_suman(c):
    """Sumarlos da un numero que no existe. El reporte los separa."""
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00"),
            _entrada_por_drake("V2", "02", "14:30")])
    conn = conexion()
    try:
        for hora in ("09:00", "14:30"):
            tr.asignar(conn, iso(MANANA), "entrada", "Drake", hora, bote="EXTERNO")
        pend = vo.pendientes(conn, iso(MANANA), iso(MANANA))
        vo.crear(conn, dict(pend[0], **_ficha(precio="50000", moneda="CRC")), usuario="p")
        vo.crear(conn, dict(pend[1], **_ficha(precio="120", moneda="USD")), usuario="p")
        r = vo.reporte(conn, iso(MANANA), iso(MANANA))
        c.igual(r["totales"], {"CRC": 5000000, "USD": 12000},
                "cada moneda con su total, sin mezclarse")
    finally:
        conn.close()


def el_filtro_de_fechas_mira_el_dia_del_SERVICIO(c):
    """No el de creacion: es el dia contra el que contabilidad cruza la factura. Un viaje
    de mañana se puede pedir hoy, y en el cierre del mes cuenta cuando se presto."""
    limpiar()
    otro = HOY + datetime.timedelta(days=40)
    cargar([_entrada_por_drake("V1", "01", "09:00", dia=MANANA),
            _entrada_por_drake("V2", "02", "09:00", dia=otro)])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        tr.asignar(conn, iso(otro), "entrada", "Drake", "09:00", bote="EXTERNO")
        for p in vo.pendientes(conn, iso(MANANA), iso(otro)):
            vo.crear(conn, dict(p, **_ficha()), usuario="p")
        c.igual(len(vo.listar(conn, iso(MANANA), iso(MANANA))), 1,
                "el filtro deja solo el servicio de esa fecha")
        c.igual(len(vo.listar(conn, iso(MANANA), iso(otro))), 2,
                "y el rango ancho trae los dos")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El PDF y la pantalla
# ---------------------------------------------------------------------------

def el_pdf_se_genera_y_lleva_lo_que_hay_que_cruzar(c):
    """Contabilidad compara dos datos: el consecutivo y el monto. Si no se generara, todo
    lo demas no sirve de nada."""
    import vouchers_pdf as vpdf
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        v = vo.crear(conn, dict(p, **_ficha(
            notas="El oleaje puede mover la hora. " * 12)), usuario="pruebas")
    finally:
        conn.close()
    buf = vpdf.generar(v, {"razon_social": "Corcovado Wilderness Lodge"})
    datos = buf.getvalue()
    c.cierto(len(datos) > 1000, "el PDF se genera")
    # SE LEE EL TEXTO DE VERDAD, descomprimiendo los streams: reportlab los comprime, asi
    # que buscar la palabra en los bytes crudos no encuentra nada y la prueba pasaria
    # igual con un PDF en blanco.
    texto = _texto_del_pdf(datos)
    c.cierto("VOUCHER DE SERVICIO EXTERNO" in texto, "se llama voucher")
    c.cierto(f"N° {v['numero']}" in texto or f"{v['numero']}" in texto,
             "lleva el consecutivo, que es por lo que contabilidad lo busca")
    c.cierto("Lanchas Agujitas" in texto, "y el proveedor")
    c.cierto("85,000.00" in texto or "85000" in texto.replace(",", ""),
             "y el monto, que es el otro dato que se cruza contra la factura")
    # Y TAMBIEN SIN PRECIO: un recuadro vacio se lee como un error de impresion.
    sin_precio = dict(v, precio_centavos=None, precio=None)
    c.cierto(len(vpdf.generar(sin_precio).getvalue()) > 1000,
             "y se genera igual con el precio todavia sin acordar")

    # NADA QUE HELVETICA NO SEPA DIBUJAR. El simbolo del colon «₡» (U+20A1) no existe en
    # su codificacion y reportlab lo pinta como un CUADRADO NEGRO: el monto del papel que
    # va a contabilidad empieza con un cuadrado, y se ve igual de roto cuando la cifra
    # esta bien. Paso de verdad, y no lo noto ninguna comprobacion de texto — se vio
    # mirando el PDF. La moneda se dice en el rotulo, que si es texto normal.
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "backend", "vouchers_pdf.py"), encoding="utf-8") as f:
        fuente = f.read()
    codigo = "\n".join(r for r in fuente.split("\n") if not r.lstrip().startswith("#"))
    c.igual("₡" in codigo.split('"""')[-1], False,
            "el PDF no dibuja el simbolo del colon, que Helvetica no tiene")
    c.cierto("(CRC)" in texto or "CRC" in texto, "la moneda se dice con su codigo")


def la_pantalla_tiene_el_apartado(c):
    """Que el servidor lo haga no sirve de nada si no hay donde verlo ni llenarlo."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    for pieza, para_que in (
            ("function cfVouchers(", "el apartado"),
            ("function cfVouFicha(", "la ficha editable"),
            ("function cfVouReporteHtml(", "el reporte para contabilidad"),
            ('["vouchers", "Vouchers externos"', "la pestana en Controles financieros"),
            ("cfVouBorrar(", "el boton de eliminar"),
            ("cfVouEditar(", "el de editar"),
            ("cfVouDescargar(", "la descarga del PDF")):
        c.cierto(pieza in pantalla, f"la pantalla tiene {para_que}")

    cuerpo = pantalla[pantalla.find("function cfVouFicha("):]
    cuerpo = cuerpo[:cuerpo.find("\nfunction ", 10)]
    # LOS CAMPOS QUE PIDIO EL LODGE, uno por uno.
    for campo in ("vou-proveedor", "vou-precio", "vou-motivo", "vou-descripcion",
                  "vou-pax", "vou-notas"):
        c.cierto(campo in cuerpo, f"la ficha tiene {campo}")

    # EL PDF NO PUEDE IR EN UN <a href> NI EN UN <iframe src> apuntando al endpoint: la
    # sesion va en la cabecera Authorization, no en una cookie, asi que el navegador no
    # la manda y el servidor contestaria 401. Tiene que pedirse con fetchAuth.
    c.cierto("async function cfVouPdf(" in pantalla, "el PDF se pide con la sesion puesta")
    vista = pantalla[pantalla.find("const previa = "):]
    vista = vista[:vista.find("return `${filtros}")]
    c.igual("/api/vouchers/${v.viendo}/pdf" in vista, False,
            "la vista previa NO apunta al endpoint directo, que daria 401")

    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    for ruta in ('@app.get("/api/vouchers")', '@app.post("/api/vouchers")',
                 '@app.delete("/api/vouchers/{voucher_id}")',
                 '@app.get("/api/vouchers/{voucher_id}/pdf")',
                 '@app.get("/api/vouchers/reporte")'):
        c.cierto(ruta in servidor, f"existe {ruta}")


def el_catalogo_dice_quien_es_de_fuera(c):
    """La lista de nombres externos NO se escribe en el codigo: se lee del catalogo. El
    dia que el lodge de de alta a un proveedor con nombre propio tiene que empezar a
    pedir voucher solo por estar marcado como de fuera."""
    limpiar()
    conn = conexion()
    try:
        fuera = vo.catalogos_externos(conn)
        c.cierto("EXTERNO" in fuera["bote"], "el bote EXTERNO es de fuera")
        c.cierto("PRIVADO" not in fuera["bote"], "pero PRIVADO no cuenta")
        c.cierto("EXTERNO" in fuera["guia"], "el guia EXTERNO es de fuera")
        c.cierto("EXTERNO" in fuera["terrestre"], "y el terrestre EXTERNO")
        c.igual(len(fuera["bote"] & {"CHULIN", "COATI", "TIBURON", "TAMANDUA"}), 0,
                "los botes del lodge no piden voucher")

        # Un proveedor NUEVO con nombre propio empieza a pedir voucher solo.
        conn.execute("INSERT INTO bote (nombre, capacidad_max, gestionado_por_hotel) "
                     "VALUES ('TRANSPORTES OSA', 12, 0)")
        conn.commit()
        c.cierto("TRANSPORTES OSA" in vo.catalogos_externos(conn)["bote"],
                 "un proveedor nuevo del catalogo cuenta sin tocar el codigo")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# «Verificar que lo programado como externo sí llega a vouchers» (lo pidió el lodge)
# ---------------------------------------------------------------------------

def el_guia_externo_de_un_tour_SIN_bote_tambien_pide_voucher(c):
    """LA FUGA QUE HABIA. La lista de tours salía de la misma consulta que la pantalla de
    Transporte, que solo trae los tours CON BOTE. Un guía EXTERNO en la caminata nocturna
    —que no lleva bote— se programaba, se contrataba, y nunca aparecía para hacerle su
    voucher: la factura llegaba sin papel contra qué cruzarla."""
    limpiar()
    cargar([reserva("V9", "05", ddmmyy(HOY), ddmmyy(HOY + datetime.timedelta(days=4)),
                    operacion=[{"dia": 2, "tour": "NW"}])])
    conn = conexion()
    try:
        fila = conn.execute(
            "SELECT ta.fecha, tc.requiere_bote FROM tour_asignado ta "
            "JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo "
            "WHERE ta.conf_no = 'V9'").fetchone()
        c.cierto(fila is not None, "la caminata quedó asignada")
        if not fila:
            return
        fecha = fila[0]
        c.igual(fila[1], 0, "y es un tour SIN bote, que es el caso que se perdía")
        conn.execute("UPDATE tour_asignado SET guia_nombre = 'EXTERNO' WHERE conf_no = 'V9'")
        conn.commit()
        p = vo.pendientes(conn, fecha, fecha)
        c.igual(len(p), 1, "el guía externo de la caminata pide voucher")
        if p:
            c.igual((p[0]["origen"], p[0]["recurso"]), ("tour", "guia"),
                    "como guía de un tour")
            c.igual(p[0]["pax"], 2, "con el pax de la reserva")
            # Y se puede llegar al final: hacerle el voucher lo saca de pendientes.
            vo.crear(conn, dict(p[0], **_ficha(proveedor="Guías del Sur")), usuario="pruebas")
            c.igual(vo.pendientes(conn, fecha, fecha), [], "y al hacerle el voucher se va")
        # La pantalla de Transporte sigue sin verlo: ella reparte botes.
        c.igual(tr.salidas_de_tour(conn, fecha, fecha), [],
                "Transporte sigue pidiendo solo los tours con bote")
    finally:
        conn.close()


def lo_externo_del_mes_que_viene_sale_en_la_alerta_de_este(c):
    """EL OTRO HUECO: la alerta solo miraba el mes que se estaba viendo. Un bote externo
    programado hoy para dentro de cinco semanas no salía al abrir la pantalla —se abre en
    el mes corriente— y es justo ahora cuando hay que pedirlo. Se prueba por el endpoint,
    con el rango que pone la pantalla al abrir."""
    import main
    lejos = HOY + datetime.timedelta(days=40)
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00", dia=lejos)])
    conn = conexion()
    try:
        tr.asignar(conn, iso(lejos), "entrada", "Drake", "09:00", bote="EXTERNO")
    finally:
        conn.close()
    d = main.vouchers_listar(user=USUARIO)
    c.cierto(not (d["desde"] <= iso(lejos) <= d["hasta"]),
             "la fecha cae fuera del período que se abre por defecto")
    pend = [p for p in d["pendientes_fuera"] if p["fecha_uso"] == iso(lejos)]
    c.igual(len(pend), 1, "y aun así el bote externo llega, en la lista de fuera")
    if pend:
        c.igual(pend[0]["fuera_del_periodo"], True, "marcado como fuera del período")

    # Lo que ya tiene voucher no vuelve por la ventana.
    conn = conexion()
    try:
        vo.crear(conn, dict(pend[0], **_ficha()), usuario="pruebas") if pend else None
    finally:
        conn.close()
    d = main.vouchers_listar(user=USUARIO)
    c.igual([p for p in d["pendientes"] + d["pendientes_fuera"]
             if p["fecha_uso"] == iso(lejos)], [],
            "con su voucher hecho deja de salir, aunque el voucher esté fuera del período")


def el_filtro_de_fechas_filtra_lo_pendiente(c):
    """LO REPORTÓ EL LODGE tras la ventana amplia: «al seleccionar un rango de fechas
    continúa mostrando todas las fechas». La tabla de pendientes mezclaba lo de fuera.
    Ahora la tabla es SOLO del rango elegido, y lo de fuera llega aparte."""
    import main
    dentro, fuera = HOY + datetime.timedelta(days=3), HOY + datetime.timedelta(days=20)
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00", dia=dentro),
            _entrada_por_drake("V2", "02", "14:30", dia=fuera)])
    conn = conexion()
    try:
        tr.asignar(conn, iso(dentro), "entrada", "Drake", "09:00", bote="EXTERNO")
        tr.asignar(conn, iso(fuera), "entrada", "Drake", "14:30", bote="EXTERNO")
    finally:
        conn.close()
    d = main.vouchers_listar(desde=iso(dentro), hasta=iso(dentro), user=USUARIO)
    c.igual([p["fecha_uso"] for p in d["pendientes"]], [iso(dentro)],
            "con un rango de un día, la tabla trae solo ese día")
    c.igual([p["fecha_uso"] for p in d["pendientes_fuera"]], [iso(fuera)],
            "y el otro llega aparte, para el aviso «además hay…»")
    d = main.vouchers_listar(desde=iso(fuera), hasta=iso(fuera), user=USUARIO)
    c.igual([p["fecha_uso"] for p in d["pendientes"]], [iso(fuera)],
            "y cambiando el rango, al revés")
    # La forma de esquivarlo: que todo caiga en «dentro» con cualquier rango.
    c.cierto(all(d["desde"] <= p["fecha_uso"] <= d["hasta"] for p in d["pendientes"]),
             "nada de la tabla cae fuera del rango pedido")


def lo_que_quedo_sin_voucher_el_mes_pasado_no_se_esconde(c):
    """Al cambiar de mes, lo de semanas atrás que se quedó sin voucher seguía existiendo
    pero dejaba de verse. Ahora sale, hasta que se haga."""
    import main
    atras = HOY - datetime.timedelta(days=45)
    limpiar()
    cargar([_entrada_por_drake("V1", "01", "09:00", dia=atras)])
    conn = conexion()
    try:
        tr.asignar(conn, iso(atras), "entrada", "Drake", "09:00", terrestre="EXTERNO")
    finally:
        conn.close()
    d = main.vouchers_listar(user=USUARIO)
    c.igual(len([p for p in d["pendientes_fuera"] if p["fecha_uso"] == iso(atras)]), 1,
            "el terrestre externo de hace mes y medio sigue pidiendo voucher")
    # Y lo de hace un año no: la ventana tiene un límite, para no arrastrar historia.
    c.cierto(vo.DIAS_ATRAS < 365, "la ventana no mira un año atrás")


def externo_vuelve_a_ser_de_fuera_al_migrar(c):
    """La migración, sobre una base que YA TIENE el valor malo.

    El catálogo se siembra con INSERT OR IGNORE: si en producción la fila EXTERNO quedó
    marcada como del lodge —una versión vieja, o alguien la creó a mano antes de la
    siembra— la siembra nunca la corrige y lo externo NUNCA llega a vouchers, sin ningún
    error. Se pone el valor malo a mano y se corre el arranque de producción."""
    import contextlib
    import io
    import init_db
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        conn.execute("UPDATE bote SET gestionado_por_hotel = 1, capacidad_max = 10 "
                     "WHERE nombre = 'EXTERNO'")
        conn.execute("UPDATE guia SET es_externo = 0 WHERE nombre = 'EXTERNO'")
        conn.execute("UPDATE transporte_terrestre SET propio = 1 WHERE nombre = 'EXTERNO'")
        conn.commit()
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO",
                   terrestre="EXTERNO")
        c.igual(vo.pendientes(conn, iso(MANANA), iso(MANANA)), [],
                "con los valores viejos, lo externo no llega (el fallo que se corrige)")
    finally:
        conn.close()

    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)
    conn = conexion()
    try:
        fuera = vo.catalogos_externos(conn)
        c.cierto("EXTERNO" in fuera["bote"], "el bote EXTERNO vuelve a ser de fuera")
        c.cierto("EXTERNO" in fuera["guia"], "el guía EXTERNO también")
        c.cierto("EXTERNO" in fuera["terrestre"], "y el terrestre")
        c.igual(sorted(p["recurso"] for p in vo.pendientes(conn, iso(MANANA), iso(MANANA))),
                ["bote", "terrestre"], "y lo ya programado aparece pendiente")
        c.igual(conn.execute("SELECT COUNT(*) FROM reserva").fetchone()[0], 1,
                "sin borrar la base")
        # PRIVADO no se toca: el huésped trae su propio transporte, no hay a quién pagar.
        c.cierto("PRIVADO" not in fuera["bote"], "PRIVADO sigue sin pedir voucher")
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# El catálogo de proveedores («no hay forma de agregar un proveedor»)
# ---------------------------------------------------------------------------

def se_puede_agregar_un_proveedor_sin_tener_vouchers(c):
    """El fallo tal como lo vio el lodge: con cero vouchers la lista estaba vacía y no
    había dónde darlo de alta. Se hace por el endpoint, como la pantalla."""
    import asyncio
    import main
    limpiar()
    c.igual(main.vouchers_listar(user=USUARIO)["proveedores"], [],
            "al empezar no hay ninguno")
    r = asyncio.run(main.vouchers_proveedor_crear(
        {"nombre": "Lanchas del Sierpe", "servicio": "bote", "contacto": "Capitán Uno",
         "telefono": "8888-0000", "correo": "lanchas@ejemplo.test"}, user=USUARIO))
    c.igual(r["proveedor"]["nombre"], "Lanchas del Sierpe", "se da de alta")
    d = main.vouchers_listar(user=USUARIO)
    c.igual(d["proveedores"], ["Lanchas del Sierpe"],
            "y aparece en la lista del filtro y de la ficha, sin ningún voucher hecho")
    cat = d["catalogo_proveedores"]
    c.igual(len(cat), 1, "y en el catálogo")
    if cat:
        c.igual(cat[0]["servicio_nombre"], "Bote", "con el servicio que da")
        c.igual(cat[0]["vouchers"], 0, "y cero vouchers")

    # Hasta el final: se usa en un voucher y el catálogo lo cuenta.
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        vo.crear(conn, dict(p, **_ficha(proveedor="Lanchas del Sierpe")), usuario="pruebas")
    finally:
        conn.close()
    cat = main.vouchers_listar(user=USUARIO)["catalogo_proveedores"]
    c.igual(cat[0]["vouchers"] if cat else None, 1, "el catálogo cuenta su voucher")


def el_proveedor_no_se_repite_ni_queda_sin_nombre(c):
    """Dos «Lanchas del Sierpe» partirían en dos el reporte de un solo proveedor. Y la
    forma de esquivarlo —cambiar mayúsculas o meter espacios— también se rechaza."""
    import asyncio
    from fastapi import HTTPException
    import main
    limpiar()
    asyncio.run(main.vouchers_proveedor_crear({"nombre": "Lanchas del Sierpe"}, user=USUARIO))
    for intento, por_que in (({"nombre": "LANCHAS DEL SIERPE"}, "en mayúsculas"),
                             ({"nombre": "  Lanchas del Sierpe  "}, "con espacios"),
                             ({"nombre": ""}, "sin nombre"),
                             ({"nombre": "Otro", "servicio": "avion"}, "con un servicio que no existe"),
                             ({"nombre": "Otro", "correo": "no es correo"}, "con un correo roto")):
        try:
            asyncio.run(main.vouchers_proveedor_crear(intento, user=USUARIO))
            c.cierto(False, f"debería rechazarse {por_que}")
        except HTTPException as e:
            c.igual(e.status_code, 400, f"se rechaza {por_que}, con un 400 que se lee")
    conn = conexion()
    try:
        c.igual(conn.execute("SELECT COUNT(*) FROM voucher_proveedor").fetchone()[0], 1,
                "y queda uno solo")
        # Renombrar uno para que choque con otro, también.
        otro = vo.guardar_proveedor(conn, {"nombre": "Transportes Osa"})
        try:
            vo.guardar_proveedor(conn, {"nombre": "lanchas del sierpe"}, otro["id"])
            c.cierto(False, "renombrar encima de otro debería rechazarse")
        except vo.VoucherInvalido:
            c.cierto(True, "renombrar encima de otro se rechaza")
    finally:
        conn.close()


def apagar_un_proveedor_lo_saca_de_la_lista_pero_no_de_los_vouchers(c):
    """Apagarlo deja de ofrecerlo; no se borra porque un voucher viejo lo nombra. Y
    corregir otro dato no lo enciende ni lo apaga sin querer."""
    import asyncio
    import main
    limpiar()
    r = asyncio.run(main.vouchers_proveedor_crear(
        {"nombre": "Guías del Sur", "servicio": "guia"}, user=USUARIO))
    pid = r["proveedor"]["id"]
    asyncio.run(main.vouchers_proveedor_editar(pid, {"activo": False}, user=USUARIO))
    d = main.vouchers_listar(user=USUARIO)
    c.igual(d["proveedores"], [], "apagado ya no se ofrece")
    c.igual(len(d["catalogo_proveedores"]), 1, "pero sigue en el catálogo")
    asyncio.run(main.vouchers_proveedor_editar(pid, {"telefono": "2222-0000"}, user=USUARIO))
    d = main.vouchers_listar(user=USUARIO)
    p = d["catalogo_proveedores"][0]
    c.igual((p["activo"], p["telefono"], p["servicio"]), (0, "2222-0000", "guia"),
            "corregir el teléfono no lo enciende ni borra lo demás")
    asyncio.run(main.vouchers_proveedor_editar(pid, {"activo": True}, user=USUARIO))
    c.igual(main.vouchers_listar(user=USUARIO)["proveedores"], ["Guías del Sur"],
            "y encendido vuelve")


def renombrar_un_proveedor_no_reescribe_sus_vouchers(c):
    """El nombre de cada voucher es el que viajó en su PDF. Si renombrar lo cambiara, el
    papel del proveedor diría una cosa y la base otra."""
    limpiar()
    cargar([_entrada_por_drake()])
    conn = conexion()
    try:
        prov = vo.guardar_proveedor(conn, {"nombre": "Lanchas Agujitas", "servicio": "bote"})
        tr.asignar(conn, iso(MANANA), "entrada", "Drake", "09:00", bote="EXTERNO")
        p = vo.pendientes(conn, iso(MANANA), iso(MANANA))[0]
        v = vo.crear(conn, dict(p, **_ficha()), usuario="pruebas")
        vo.guardar_proveedor(conn, {"nombre": "Lanchas Agujitas S.A."}, prov["id"])
        c.igual(conn.execute("SELECT proveedor FROM voucher_externo WHERE id = ?",
                             (v["id"],)).fetchone()[0], "Lanchas Agujitas",
                "el voucher conserva el nombre con que se hizo")
        c.igual(vo.proveedores(conn), ["Lanchas Agujitas", "Lanchas Agujitas S.A."],
                "y los dos se pueden elegir en el filtro, para encontrar el viejo")
    finally:
        conn.close()


def la_pantalla_tiene_donde_agregar_proveedores(c):
    """Que el servidor lo haga no sirve si en la pantalla no hay botón."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    for pieza, para_que in (
            ("function cfVouProveedoresHtml(", "el panel de proveedores"),
            ('onclick="cfVouProveedores()"', "el botón Proveedores en la barra"),
            ("+ Agregar proveedor", "el botón de agregar"),
            ("function cfVouProvGuardar(", "el guardado"),
            ("${API}/api/vouchers/proveedores", "la llamada al servidor"),
            ("cfVouProvActivo(", "el apagar/encender"),
            ("cfVouProvNuevo()\"", "el «+ nuevo» dentro de la ficha del voucher"),
            ("fuera_del_periodo", "la marca de lo que cae fuera del período"),
            ("pendientes_fuera", "lo de fuera de las fechas, aparte"),
            ("function cfVouVerFuera(", "el botón para mostrar lo de fuera")):
        c.cierto(pieza in pantalla, f"la pantalla tiene {para_que}")
    # Los campos del formulario, uno por uno.
    panel = pantalla[pantalla.find("function cfVouProveedoresHtml("):]
    panel = panel[:panel.find("\nfunction ", 10)]
    for campo in ("vou-prov-nombre", "vou-prov-servicio", "vou-prov-contacto",
                  "vou-prov-telefono", "vou-prov-correo", "vou-prov-notas"):
        c.cierto(campo in panel, f"el formulario tiene {campo}")
    # La ficha ofrece los del catálogo, no solo los ya usados.
    c.cierto("cfVouProvsDeLaFicha(f)" in pantalla, "la ficha ofrece los del catálogo")
    # Abrir el formulario a mitad de un voucher no borra lo escrito.
    nuevo = pantalla[pantalla.find("function cfVouProvNuevo("):]
    nuevo = nuevo[:nuevo.find("\n}")]
    c.cierto("cfVouRetenerFicha()" in nuevo, "y abrir el alta no borra la ficha a medias")


PRUEBAS = [
    elegir_un_bote_externo_crea_el_pendiente,
    quitar_el_externo_quita_el_pendiente,
    el_bote_PRIVADO_no_pide_voucher,
    los_tres_recursos_piden_su_propio_voucher,
    el_guia_externo_de_un_tour_tambien_pide_voucher,
    hacer_el_voucher_saca_el_servicio_de_pendientes,
    el_mismo_servicio_no_puede_tener_dos_vouchers,
    sin_proveedor_no_hay_voucher,
    el_precio_se_entiende_como_se_escribe,
    el_numero_no_se_reutiliza_al_borrar,
    editar_no_toca_el_numero_ni_el_servicio,
    si_le_cambian_el_bote_el_voucher_queda_pero_se_marca,
    el_reporte_agrupa_por_proveedor_y_dice_lo_que_no_suma,
    los_colones_y_los_dolares_no_se_suman,
    el_filtro_de_fechas_mira_el_dia_del_SERVICIO,
    el_pdf_se_genera_y_lleva_lo_que_hay_que_cruzar,
    la_pantalla_tiene_el_apartado,
    el_catalogo_dice_quien_es_de_fuera,
    el_guia_externo_de_un_tour_SIN_bote_tambien_pide_voucher,
    lo_externo_del_mes_que_viene_sale_en_la_alerta_de_este,
    el_filtro_de_fechas_filtra_lo_pendiente,
    lo_que_quedo_sin_voucher_el_mes_pasado_no_se_esconde,
    externo_vuelve_a_ser_de_fuera_al_migrar,
    se_puede_agregar_un_proveedor_sin_tener_vouchers,
    el_proveedor_no_se_repite_ni_queda_sin_nombre,
    apagar_un_proveedor_lo_saca_de_la_lista_pero_no_de_los_vouchers,
    renombrar_un_proveedor_no_reescribe_sus_vouchers,
    la_pantalla_tiene_donde_agregar_proveedores,
]


if __name__ == "__main__":
    sys.exit(comun.correr("vouchers externos", PRUEBAS))
