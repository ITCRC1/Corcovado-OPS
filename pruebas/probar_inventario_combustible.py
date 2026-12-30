"""El control de combustible: el inventario de Controles financieros.

POR QUE ESTA SUITE. Lo pidio el lodge (2026-12-30): tomar las solicitudes de Transporte,
Mantenimiento y Hacienda (Proveeduria), llevar el inventario con un saldo en Hacienda y
otro en el Lodge, registrar las salidas a botes, planta y vehiculos, y que el saldo diga
lo que hay de verdad. Las salidas las registra una sola persona.

Lo que hay que fijar, siempre hasta el SALDO, que es lo unico que alguien mira:
  · UNA SOLICITUD NO ES COMBUSTIBLE EN BODEGA: entra al confirmar, con lo que llego.
  · Diesel y gasolina, Hacienda y Lodge: cuatro saldos que no se mezclan.
  · El conteo fisico deja el saldo en el real y anota la diferencia.
  · Solo el encargado mueve el inventario, y la forma de esquivarlo no funciona.
  · Una boleta que ya entro no se borra desde su area.
  · La planta toma sus salidas, no todo el diesel de las boletas.
"""
import datetime
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun  # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOY = datetime.date.today()
AYER = (HOY - datetime.timedelta(days=1)).isoformat()


# EL CONTROL EMPIEZA EL 1 DE ENERO DE 2027 (ci.INICIO_POR_DEFECTO), y estas pruebas
# corren con la fecha de verdad. Cada una pone el inicio hace un mes —para eso es una
# configuración y no una constante—; el_control_empieza_el_dia_de_inicio prueba el de
# verdad y el «antes».
INICIO_PRUEBA = (HOY - datetime.timedelta(days=30)).isoformat()
PLANTA = "Planta eléctrica Lodge"


def _base(inicio=INICIO_PRUEBA):
    comun.base_limpia().close()
    import combustible as cb
    import combustible_inventario as ci
    conn = comun.conexion()
    if inicio:
        conn.execute("INSERT OR REPLACE INTO sistema_meta (clave, valor) VALUES (?, ?)",
                     (ci.META_INICIO, inicio))
        conn.commit()
    return conn, cb, ci


def _usuario(conn, username, permisos):
    cur = conn.execute(
        "INSERT INTO usuario (username, password_hash, salt, nombre_completo, rol, "
        "permisos_json) VALUES (?, 'x', 'x', ?, 'staff', ?)",
        (username, username.capitalize() + " Prueba", permisos))
    conn.commit()
    return dict(conn.execute("SELECT id, username, nombre_completo, rol, permisos_json "
                             "FROM usuario WHERE id = ?", (cur.lastrowid,)).fetchone())


def _gasolina_lodge(ci, conn):
    return ci.saldos(conn)["lodge"]["gasolina"]


def una_solicitud_entra_al_saldo_cuando_llega(c):
    """UNA SOLICITUD NO ES COMBUSTIBLE EN BODEGA. Si el saldo subiera al crear la boleta y
    la bomba entregara menos, o un dia despues, el saldo mentiria desde el primer dia."""
    conn, cb, ci = _base()
    t = cb.crear(conn, {"fecha": AYER, "solicitado_por": "Iker Solano", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "5"},
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": "2"},
        {"producto": "Aceite 2T galon", "cantidad": "1"}]})
    m = cb.crear(conn, {"fecha": AYER, "lineas": [
        {"producto": "Diesel tanqueta 277 gls", "cantidad": "1"}]}, area="mantenimiento")
    p = cb.crear(conn, {"fecha": AYER, "lineas": [
        {"producto": "Gasolina regular pichinga 15 gls", "cantidad": "4"},
        {"producto": "Gasolina extra", "cantidad": "1"}]}, area="proveeduria")

    c.igual(ci.saldos(conn), {"hacienda": {"diesel": 0, "gasolina": 0},
                              "lodge": {"diesel": 0, "gasolina": 0}},
            "crear las boletas NO sube el saldo")
    pend = ci.pendientes(conn)
    c.igual(sorted((b["area"], b["numero"]) for b in pend),
            [("mantenimiento", 1), ("proveeduria", 1), ("transporte", 1)],
            "las solicitudes de las tres areas esperan para entrar")
    c.igual({b["area"]: b["area_nombre"] for b in pend}["proveeduria"], "Proveeduría",
            "con el nombre del area")

    # LA DE TRANSPORTE LLEGA AL LODGE, con MENOS diesel del pedido. El aceite no es
    # combustible: no entra a ninguno de los dos saldos.
    lineas = {l["producto"]: l for l in ci._lineas(conn, t["id"])}
    c.igual(lineas["Aceite 2T galon"]["combustible"], None, "el aceite no es combustible")
    r = ci.recibir(conn, t["id"], {"lugar": "lodge", "fecha": AYER, "galones": {
        lineas["Diesel pichinga 20 gls"]["id"]: "80"}}, usuario="encargado")
    c.igual(r["galones"], 80 + 36, "entran los 80 de diesel que llegaron y los 36 de gasolina pedidos")
    s = ci.saldos(conn)
    c.igual(s["lodge"], {"diesel": 80, "gasolina": 36},
            "el saldo del Lodge es lo que LLEGO, no lo pedido (100 de diesel)")
    c.igual(s["hacienda"], {"diesel": 0, "gasolina": 0}, "y Hacienda no se toca")

    # LA DE MANTENIMIENTO, EN HACIENDA.
    ci.recibir(conn, m["id"], {"lugar": "hacienda"})
    c.igual(ci.saldos(conn)["hacienda"]["diesel"], 277, "la tanqueta entra en Hacienda")

    # LA DE PROVEEDURIA TRAE UN RENGLON SIN MEDIDA: no hay «lo pedido» en galones, asi que
    # no se inventa — hay que escribirlo.
    try:
        ci.recibir(conn, p["id"], {"lugar": "hacienda"})
        c.cierto(False, "un renglon sin medida no deberia entrar sin escribir los galones")
    except ci.MovimientoInvalido as e:
        c.cierto("Gasolina extra" in str(e), "se pide escribir los galones del renglon sin medida")
    c.cierto(any(b["id"] == p["id"] for b in ci.pendientes(conn)),
             "y la boleta sigue pendiente: no quedo medio recibida")
    lp = {l["producto"]: l["id"] for l in ci._lineas(conn, p["id"])}
    ci.recibir(conn, p["id"], {"lugar": "hacienda", "galones": {
        lp["Gasolina extra"]: "5", lp["Gasolina regular pichinga 15 gls"]: "0"}})
    c.igual(ci.saldos(conn)["hacienda"]["gasolina"], 5,
            "un 0 es «no llego» y no suma; el renglon escrito a mano si")

    c.igual(ci.pendientes(conn), [], "ya no queda nada por recibir")
    try:
        ci.recibir(conn, t["id"], {"lugar": "lodge"})
        c.cierto(False, "recibir dos veces la misma boleta no deberia poderse")
    except ci.MovimientoInvalido as e:
        c.cierto("ya se cerró" in str(e), "la misma boleta no entra dos veces")
    for mal, dice in (({"lugar": "bodega"}, "Hacienda o el Lodge"),
                      ({"lugar": "lodge", "fecha": "2999-01-01"}, "todavía no pasó")):
        b = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]})
        try:
            ci.recibir(conn, b["id"], mal)
            c.cierto(False, f"{mal} no deberia entrar")
        except ci.MovimientoInvalido as e:
            c.cierto(dice in str(e), f"se rechaza {mal}")
    conn.close()


def salidas_traslados_y_conteos_dejan_el_saldo_real(c):
    """LO QUE SALE, LO QUE SE PASA DE UN LUGAR AL OTRO Y LO QUE HAY DE VERDAD."""
    conn, cb, ci = _base()
    b = cb.crear(conn, {"fecha": AYER, "lineas": [
        {"producto": "Gasolina regular tanqueta 277 gls", "cantidad": "1"},
        {"producto": "Diesel tanqueta 277 gls", "cantidad": "1"}]}, area="transporte")
    ci.recibir(conn, b["id"], {"lugar": "hacienda", "fecha": AYER})

    # EL TRASLADO NO ES CONSUMO: el total no cambia.
    ci.traslado(conn, {"lugar": "hacienda", "lugar_destino": "lodge",
                       "combustible": "gasolina", "galones": "100", "fecha": AYER})
    s = ci.saldos(conn)
    c.igual((s["hacienda"]["gasolina"], s["lodge"]["gasolina"]), (177, 100),
            "pasan 100 de Hacienda al Lodge")
    c.igual(s["hacienda"]["gasolina"] + s["lodge"]["gasolina"], 277, "y el total sigue igual")

    # LAS SALIDAS, con su destino y su unidad.
    ci.salida(conn, {"lugar": "lodge", "combustible": "gasolina", "galones": "30",
                     "destino": "botes", "unidad": "CHULIN", "retira": "Will"})
    ci.salida(conn, {"lugar": "lodge", "combustible": "gasolina", "galones": "12.5",
                     "destino": "vehiculos", "unidad": "Pickup"})
    ci.salida(conn, {"lugar": "hacienda", "combustible": "diesel", "galones": "200",
                     "destino": "planta", "unidad": PLANTA})
    s = ci.saldos(conn)
    c.igual(s["lodge"]["gasolina"], 57.5, "el Lodge queda en 100 - 30 - 12.5")
    c.igual(s["hacienda"]["diesel"], 77, "y Hacienda en 277 - 200 de diesel")
    destinos = {(x["destino"], x["unidad"]): x for x in ci.por_destino(conn)}
    c.igual(destinos[("botes", "CHULIN")]["gasolina"], 30, "las salidas se ven por bote")
    c.igual(destinos[("planta", PLANTA)]["diesel"], 200, "y por planta")
    c.igual(destinos[("vehiculos", "Pickup")]["salidas"], 1, "y por vehiculo")

    # SALE MAS DE LO QUE HAY: se pregunta, no se bloquea.
    try:
        ci.salida(conn, {"lugar": "lodge", "combustible": "gasolina", "galones": "60",
                         "destino": "botes", "unidad": "COATI"})
        c.cierto(False, "sacar mas de lo que hay deberia pedir confirmacion")
    except ci.FaltaConfirmar as e:
        c.cierto("57.5 gls" in str(e) and "60 gls" in str(e), "y dice cuanto hay y cuanto sale")
    c.igual(_gasolina_lodge(ci, conn), 57.5, "sin confirmar no se registra nada")
    ci.salida(conn, {"lugar": "lodge", "combustible": "gasolina", "galones": "60",
                     "destino": "botes", "unidad": "COATI", "confirmar": True})
    c.igual(_gasolina_lodge(ci, conn), -2.5, "confirmado, se registra y el saldo queda en negativo")
    try:
        ci.traslado(conn, {"lugar": "lodge", "lugar_destino": "hacienda",
                           "combustible": "gasolina", "galones": "1"})
        c.cierto(False, "trasladar desde un saldo negativo deberia preguntar")
    except ci.FaltaConfirmar:
        c.cierto(True, "el traslado tambien pregunta")

    # EL CONTEO FISICO deja el saldo en lo que hay y anota la diferencia.
    r = ci.conteo(conn, {"lugar": "lodge", "combustible": "gasolina", "contado": "4"})
    c.igual((r["calculado"], r["diferencia"]), (-2.5, 6.5), "el conteo compara con lo calculado")
    c.igual(_gasolina_lodge(ci, conn), 4, "y el saldo queda en lo contado")
    c.igual(ci.ultimos_conteos(conn)["lodge"]["gasolina"], HOY.isoformat(),
            "con la fecha del ultimo conteo")
    # UN CONTEO DE AYER se compara con el saldo de AYER: no se come lo de hoy.
    r = ci.conteo(conn, {"lugar": "hacienda", "combustible": "gasolina", "contado": "170",
                         "fecha": AYER})
    c.igual((r["calculado"], r["diferencia"]), (177, -7),
            "el conteo de ayer se compara con lo que habia ayer")

    # VALIDACIONES, cada una con su motivo.
    for datos, dice in (
            ({"lugar": "lodge", "combustible": "diesel", "galones": "0", "destino": "planta"}, "más que cero"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "cocina"}, "a dónde va"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "botes"}, "cuál bote"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "vehiculos"}, "cuál vehículo"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "otros"}, "a qué fue"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "planta"}, "cuál planta"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "planta",
              "unidad": "planta claro bosk"}, "no es una planta del catálogo"),
            ({"lugar": "lodge", "combustible": "kerosene", "galones": "5", "destino": "planta"}, "diésel o gasolina"),
            ({"lugar": "lodge", "combustible": "diesel", "galones": "x", "destino": "planta"}, "no es un número")):
        try:
            ci.salida(conn, dict(datos, confirmar=True))
            c.cierto(False, f"{datos} no deberia entrar")
        except ci.MovimientoInvalido as e:
            c.cierto(dice in str(e), f"se rechaza y dice «{dice}»")
    try:
        ci.traslado(conn, {"lugar": "lodge", "lugar_destino": "lodge", "combustible": "diesel",
                           "galones": "1"})
        c.cierto(False, "un traslado al mismo lugar no deberia entrar")
    except ci.MovimientoInvalido:
        c.cierto(True, "un traslado al mismo lugar se rechaza")

    # BORRAR una salida hecha por error devuelve sus galones; una entrada no se borra asi.
    sal = [m for m in ci.movimientos(conn) if m["tipo"] == "salida" and m["unidad"] == "Pickup"][0]
    antes = _gasolina_lodge(ci, conn)
    ci.borrar_mov(conn, sal["id"])
    c.igual(_gasolina_lodge(ci, conn), antes + 12.5, "borrar la salida devuelve sus galones")
    ent = [m for m in ci.movimientos(conn) if m["tipo"] == "entrada"][0]
    try:
        ci.borrar_mov(conn, ent["id"])
        c.cierto(False, "una entrada no deberia borrarse sola")
    except ci.MovimientoInvalido as e:
        c.cierto("anulando la recepción" in str(e), "una entrada se deshace anulando la recepcion")
    conn.close()


def la_boleta_recibida_no_se_borra_y_se_puede_anular(c):
    """UNA BOLETA QUE YA ENTRO AL SALDO NO SE BORRA DESDE SU AREA: el saldo seguiria
    contando su combustible y nadie sabria de donde salio. Se anula la recepcion primero.
    Y las de antes de que empezara el control no aparecen ni se reciben."""
    conn, cb, ci = _base()
    import main
    from fastapi import HTTPException
    viejo = (HOY - datetime.timedelta(days=40)).isoformat()
    v1 = cb.crear(conn, {"fecha": viejo, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "3"}]})
    v2 = cb.crear(conn, {"fecha": viejo, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "3"}]},
                  area="mantenimiento")
    m = cb.crear(conn, {"fecha": AYER, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "4"}]},
                 area="mantenimiento")
    conn.close()

    # LAS DE ANTES DEL CONTROL no aparecen, sin que nadie tenga que cerrarlas.
    conn = comun.conexion()
    c.igual([b["id"] for b in ci.pendientes(conn)], [m["id"]],
            "las dos viejas no esperan; la de ayer si")

    ci.recibir(conn, m["id"], {"lugar": "lodge"})
    conn.close()
    mant = {"username": "m", "permisos_json": '{"mantenimiento": "escribir"}'}
    try:
        main.diesel_mant_borrar(m["id"], user=mant)
        c.cierto(False, "una boleta ya recibida no deberia borrarse desde Mantenimiento")
    except HTTPException as e:
        c.cierto(e.status_code == 400 and "anular la recepción" in e.detail,
                 "se rechaza y dice que hay que anular la recepcion")
    conn = comun.conexion()
    c.igual(ci.saldos(conn)["lodge"]["diesel"], 80, "y su combustible sigue en el saldo")

    ci.anular_recepcion(conn, m["id"])
    c.igual(ci.saldos(conn)["lodge"]["diesel"], 0, "anular la recepcion saca sus galones")
    c.cierto(any(b["id"] == m["id"] for b in ci.pendientes(conn)), "y la devuelve a pendientes")
    conn.close()
    main.diesel_mant_borrar(m["id"], user=mant)
    # UNA DE ANTES DEL CONTROL no se recibe —su combustible esta en el inventario
    # inicial—, pero si se borra desde su area.
    conn = comun.conexion()
    try:
        ci.recibir(conn, v1["id"], {"lugar": "lodge"})
        c.cierto(False, "una boleta de antes del control no deberia entrar al saldo")
    except ci.MovimientoInvalido as e:
        c.cierto("antes de que empezara el control" in str(e),
                 "la de antes del control no se recibe, y se dice por que")
    conn.close()
    main.combustible_borrar(v1["id"], user={"username": "t", "permisos_json": '{"transporte": "escribir"}'})
    conn = comun.conexion()
    c.igual(conn.execute("SELECT COUNT(*) FROM comb_recepcion WHERE boleta_id IN (?, ?)",
                         (m["id"], v1["id"])).fetchone()[0], 0,
            "borrar las boletas no deja recepciones sueltas")
    c.cierto(cb.boleta(conn, v2["id"]) is not None, "y la otra vieja sigue ahi")
    conn.close()


def solo_el_encargado_mueve_el_inventario(c):
    """«LAS SALIDAS LAS REGISTRA UNA SOLA PERSONA ENCARGADA». Con el permiso «Control de
    combustible» se mira; registrar, solo el encargado. Y lo nombra quien administra."""
    conn, cb, ci = _base()
    import main
    from fastapi import HTTPException
    # Quien administra NO tiene el permiso de combustible: lo ve igual, porque nombra.
    admin = _usuario(conn, "gerente", '{"usuarios": "escribir", "controles_fin": "escribir"}')
    enc = _usuario(conn, "bodeguero", '{"combustible": "escribir"}')
    otro = _usuario(conn, "contadora", '{"combustible": "escribir"}')
    sin = _usuario(conn, "cocinero", '{"restaurantes": "escribir"}')
    b = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "2"}]})
    conn.close()

    def salida(user, **extra):
        return main.comb_inv_salida(dict({"lugar": "lodge", "combustible": "diesel",
                                          "galones": "5", "destino": "planta", "unidad": PLANTA},
                                         **extra), user=user)

    # SIN ENCARGADO NADIE REGISTRA, ni quien administra.
    for u, quien in ((admin, "quien administra"), (enc, "el futuro encargado")):
        try:
            salida(u)
            c.cierto(False, f"sin encargado, {quien} no deberia registrar")
        except HTTPException as e:
            c.cierto(e.status_code == 403 and "nadie nombrado" in e.detail,
                     f"sin encargado, {quien} tampoco registra, y se dice por que")

    # NOMBRARLO: solo quien administra, y solo a quien tiene el permiso en «modificar».
    conn = comun.conexion()
    mira = _usuario(conn, "vigilante", '{"combustible": "ver"}')
    fin = _usuario(conn, "contralor", '{"controles_fin": "escribir"}')
    conn.close()
    try:
        main.comb_inv_encargado({"usuario_id": enc["id"]}, user=otro)
        c.cierto(False, "quien no administra no deberia nombrar al encargado")
    except HTTPException as e:
        c.igual(e.status_code, 403, "quien no administra no nombra")
    for u, quien in ((sin, "sin el permiso"), (mira, "con el permiso solo en ver"),
                     (fin, "con Controles financieros pero sin el de combustible")):
        try:
            main.comb_inv_encargado({"usuario_id": u["id"]}, user=admin)
            c.cierto(False, f"no deberia poder nombrarse a alguien {quien}")
        except HTTPException as e:
            c.cierto(e.status_code == 400 and "Control de combustible" in e.detail,
                     f"a alguien {quien} no se lo nombra, y se dice que permiso falta")
    r = main.comb_inv_encargado({"usuario_id": enc["id"]}, user=admin)
    c.igual(r["encargado"]["username"], "bodeguero", "quien administra nombra al encargado")
    conn = comun.conexion()
    c.igual(sorted(u["username"] for u in ci.candidatos(conn)), ["bodeguero", "contadora"],
            "la lista de candidatos ofrece solo a quien tiene el permiso en modificar")
    conn.close()

    # EL ENCARGADO REGISTRA. Los demas no, aunque tengan el permiso en «modificar»: el
    # permiso no alcanza, hace falta ser el nombrado.
    res = main.comb_inv_recibir(b["id"], {"lugar": "lodge"}, user=enc)
    c.igual(res["resultado"]["galones"], 40, "el encargado recibe la boleta")
    salida(enc)
    for u, quien in ((admin, "quien administra"), (otro, "quien tiene el permiso en modificar")):
        try:
            salida(u)
            c.cierto(False, f"{quien} no deberia registrar")
        except HTTPException as e:
            c.cierto(e.status_code == 403 and "Bodeguero Prueba" in e.detail,
                     f"{quien} no registra, y se dice quien es el encargado")
    # Y LO MISMO EN CADA PUERTA, no solo en la salida.
    for llamada, que in ((lambda u: main.comb_inv_conteo({"lugar": "lodge", "combustible": "diesel", "contado": "1"}, user=u), "conteo"),
                         (lambda u: main.comb_inv_traslado({"lugar": "lodge", "lugar_destino": "hacienda", "combustible": "diesel", "galones": "1"}, user=u), "traslado"),
                         (lambda u: main.comb_inv_anular_recepcion(b["id"], user=u), "anular"),
                         (lambda u: main.comb_inv_inicial({"inicial": {"lodge": {"diesel": "10"}}}, user=u), "inventario inicial"),
                         (lambda u: main.comb_inv_editar_boleta(b["id"], {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]}, user=u), "editar boleta"),
                         (lambda u: main.comb_inv_borrar_boleta(b["id"], user=u), "borrar boleta"),
                         (lambda u: main.comb_inv_borrar(1, user=u), "borrar")):
        try:
            llamada(otro)
            c.cierto(False, f"{que}: quien no es encargado no deberia poder")
        except HTTPException as e:
            c.igual(e.status_code, 403, f"{que}: solo el encargado")

    # LAS FORMAS DE ESQUIVARLO. Quitarle el permiso (o dejarlo en «ver») le quita el
    # registrar aunque siga nombrado: nadie tiene que acordarse de venir a desnombrarlo.
    try:
        salida(dict(enc, permisos_json='{"combustible": "ver"}'))
        c.cierto(False, "el encargado con el permiso en ver no deberia registrar")
    except HTTPException as e:
        c.cierto(e.status_code == 403 and "Sos el encargado" in e.detail,
                 "el encargado sin el permiso en modificar no registra, y se le dice por que")
    try:
        salida(dict(enc, permisos_json='{"controles_fin": "escribir"}'))
        c.cierto(False, "el encargado sin el permiso no deberia registrar")
    except HTTPException as e:
        c.igual(e.status_code, 403, "ni con Controles financieros en su lugar")
    # Un usuario desactivado deja de ser encargado.
    conn = comun.conexion()
    conn.execute("UPDATE usuario SET activo = 0 WHERE id = ?", (enc["id"],))
    conn.commit()
    conn.close()
    try:
        salida(enc)
        c.cierto(False, "un encargado desactivado no deberia registrar")
    except HTTPException as e:
        c.igual(e.status_code, 403, "un encargado desactivado ya no registra")

    # 409 Y NO 400 cuando sale mas de lo que hay: es una pregunta.
    conn = comun.conexion()
    conn.execute("UPDATE usuario SET activo = 1 WHERE id = ?", (enc["id"],))
    conn.commit()
    conn.close()
    try:
        salida(enc, galones="500")
        c.cierto(False, "sacar mas de lo que hay deberia preguntar")
    except HTTPException as e:
        c.igual(e.status_code, 409, "sacar mas de lo que hay contesta 409, para preguntar")
    c.igual(salida(enc, galones="500", confirmar=True)["status"], "ok", "y confirmado entra")

    # MIRAR: con el permiso. La respuesta dice si quien mira es el encargado.
    v = main.comb_inv_ver(user=mira)
    c.igual((v["soy_encargado"], v["encargado"]["username"]), (False, "bodeguero"),
            "quien mira sabe quien es el encargado")
    c.igual(main.comb_inv_ver(user=enc)["soy_encargado"], True, "y el encargado sabe que es el")
    c.igual(main.comb_inv_ver(user=admin)["candidatos"] != [], True,
            "quien administra recibe la lista para nombrar")
    c.igual(main.comb_inv_ver(user=otro)["candidatos"], [], "los demas no")

    # LA PUERTA DE CADA RUTA: el permiso propio, y NO el de Controles financieros.
    def abre(dep, user, **extra):
        try:
            dep.call(user=user, **extra)
            return True
        except HTTPException as e:
            c.igual(e.status_code, 403, "lo que no abre contesta 403")
            return False
    rutas = 0
    for r in main.app.routes:
        if getattr(r, "path", "").startswith("/api/controles-fin/combustible"):
            for dep in r.dependant.dependencies:
                if dep.name == "user":
                    rutas += 1
                    c.cierto(not abre(dep, sin), f"{r.path}: sin el permiso no abre")
                    c.cierto(not abre(dep, fin),
                             f"{r.path}: Controles financieros NO abre el combustible")
                    c.cierto(abre(dep, mira), f"{r.path}: el permiso en ver abre la puerta")
                    c.cierto(abre(dep, admin), f"{r.path}: quien administra tambien")
                    # «Ver como empleado»: un empleado tiene Controles financieros, no esto.
                    c.cierto(not abre(dep, admin, como_depto="0210"),
                             f"{r.path}: viendo como empleado no abre")
    c.igual(rutas, 13, "las trece rutas del control pasan por esa puerta")


def el_permiso_abre_solo_la_pestana(c):
    """«UN PERMISO SOLO PARA ESTA PESTAÑA, NO TODA LA HOJA DE FINANCIERO» (owner,
    2026-12-30). Quien tiene solo 'combustible' entra por el boton Finanzas y adentro ve
    esa pestaña y nada mas; el resto de la hoja le contesta 403 aunque la pida a mano."""
    import auth
    import main
    from fastapi import HTTPException
    claves = [k for k, _ in auth.PANTALLAS]
    c.cierto("combustible" in claves, "el permiso existe y sale en la rejilla de Usuarios")
    c.cierto("combustible" in auth.NO_AUTOMATICAS, "y no se reparte solo")
    for rol, rejilla in auth.POR_ROL.items():
        c.cierto("combustible" not in rejilla, f"ni por el rol {rol}")
    for nombre, rejilla in auth.PERFILES.items():
        c.cierto("combustible" not in rejilla, f"ni por el perfil {nombre}")

    # EL SERVIDOR: el resto de la hoja de financiero no se abre con este permiso.
    solo = {"id": 999, "username": "bodega", "permisos_json": '{"combustible": "escribir"}'}
    cerradas = 0
    for r in main.app.routes:
        p = getattr(r, "path", "")
        if not (p.startswith("/api/controles-fin") or p.startswith("/api/vouchers")):
            continue
        if p.startswith("/api/controles-fin/combustible") or p == "/api/controles-fin/comps":
            continue
        for dep in r.dependant.dependencies:
            if dep.name == "user":
                try:
                    dep.call(user=solo)
                    c.cierto(False, f"{p} no deberia abrirse con el permiso de combustible")
                except HTTPException as e:
                    if e.status_code == 403:
                        cerradas += 1
    c.cierto(cerradas >= 20, f"el resto de la hoja contesta 403 ({cerradas} rutas)")

    # LA PANTALLA: el boton Finanzas sale con este permiso, y adentro solo la pestaña.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        h = f.read()
    def funcion(nombre):
        t = h[h.find(nombre):]
        return t[:t.find("\n}")]
    c.cierto("puedeAbrir(clave)" in funcion("function aplicarPermisos("),
             "el boton del menu se decide con puedeAbrir, que cuenta el permiso de combustible")
    c.cierto('clave === "controles_fin" && puedeVerComb()' in funcion("function puedeAbrir("),
             "y puedeAbrir abre Finanzas a quien tiene solo el combustible")
    carga = funcion("async function loadControlesFin(")
    c.cierto(0 < carga.find("cfSoloComb()") < carga.find("/api/controles-fin/resumen"),
             "con solo el combustible no se le pide nada a FinPlan")
    pintar = funcion("function pintarControlesFin(")
    c.cierto("soloComb ? [[tabComb]]" in pintar, "y las pestañas son solo la de combustible")
    c.cierto("puedeVerComb() && !s.comoDepto ? [tabComb]" in pintar,
             "quien tiene Controles financieros sin el permiso no ve la pestaña de combustible")


def el_arranque_se_lo_da_a_administracion_una_vez(c):
    """«POR AHORA EN MODIFICAR A ADMINISTRACION, y despues se les otorga a los demas»
    (owner, 2026-12-30). Sobre una base que ya tiene usuarios, como la de produccion: el
    arranque se lo da a quien administra usuarios y a nadie mas, no pisa lo ya decidido,
    y quitarselo despues no se deshace en el siguiente arranque."""
    import json
    conn, cb, ci = _base()
    conn.execute("DELETE FROM sistema_meta WHERE clave = 'combustible_repartido'")
    conn.commit()
    jefa = _usuario(conn, "jefa", '{"usuarios": "escribir", "controles_fin": "escribir"}')
    vista = _usuario(conn, "auditor", '{"usuarios": "escribir", "combustible": "ver"}')
    lector = _usuario(conn, "lector", '{"usuarios": "ver", "controles_fin": "ver"}')
    campo = _usuario(conn, "lancha", '{"transporte": "escribir"}')
    conn.close()

    import init_db
    import main
    init_db.init_db(reset=False)

    def rejilla(u):
        cx = comun.conexion()
        fila = cx.execute("SELECT permisos_json FROM usuario WHERE id = ?", (u["id"],)).fetchone()
        cx.close()
        return json.loads(fila[0])
    c.igual(rejilla(jefa).get("combustible"), "escribir",
            "quien administra queda con el combustible en modificar")
    c.igual(rejilla(jefa).get("controles_fin"), "escribir", "sin tocarle lo demas")
    c.igual(rejilla(vista).get("combustible"), "ver",
            "a quien ya lo tenia decidido en ver no se le sube")
    c.igual(rejilla(lector).get("combustible"), None, "quien solo mira Usuarios no lo recibe")
    c.igual(rejilla(campo).get("combustible"), None, "ni el resto")

    # HASTA EL EFECTO: con eso ya puede abrir la pestaña y ser nombrada encargada.
    cx = comun.conexion()
    c.cierto(jefa["id"] in [u["id"] for u in ci.candidatos(cx)],
             "y ya se la puede nombrar encargada")
    cx.close()
    jefa_hoy = dict(jefa, permisos_json=json.dumps(rejilla(jefa)))
    main.comb_inv_encargado({"usuario_id": jefa["id"]}, user=jefa_hoy)
    r = main.comb_inv_salida({"lugar": "lodge", "combustible": "diesel", "galones": "5",
                              "destino": "planta", "unidad": PLANTA, "confirmar": True},
                             user=jefa_hoy)
    c.igual(r["status"], "ok", "nombrada, registra")

    # LA FORMA DE ESQUIVARLO: se lo quitan y el siguiente arranque se lo devuelve.
    sin = rejilla(jefa)
    del sin["combustible"]
    cx = comun.conexion()
    cx.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?", (json.dumps(sin), jefa["id"]))
    cx.commit()
    cx.close()
    init_db.init_db(reset=False)
    c.igual(rejilla(jefa).get("combustible"), None,
            "quitado a mano, el siguiente arranque NO se lo devuelve")


def una_boleta_pendiente_se_corrige_o_se_borra(c):
    """«COMO ELIMINAR UNA BOLETA O EDITARLA» (owner, 2026-12-30). Desde su area y desde el
    Control. Hasta el efecto: lo corregido es lo que entra al saldo. Y las formas de
    esquivarlo: corregir una que ya entro, la de otra area, o sin ser el encargado."""
    conn, cb, ci = _base()
    import main
    from fastapi import HTTPException
    enc = _usuario(conn, "bodeguera", '{"combustible": "escribir"}')
    mira = _usuario(conn, "mirona", '{"combustible": "ver"}')
    ci.fijar_encargado(conn, enc["id"])
    m = cb.crear(conn, {"fecha": AYER, "solicitado_por": "Noa Brenes", "lineas": [
        {"producto": "Diesel pichinga 20 gls", "cantidad": "6"}]}, area="mantenimiento")
    t = cb.crear(conn, {"fecha": AYER, "lineas": [
        {"producto": "Gasolina regular pichinga 18 gls", "cantidad": "2"}]}, area="transporte")
    conn.close()
    mant = {"username": "m", "permisos_json": '{"mantenimiento": "escribir"}'}

    # DESDE EL AREA: corregir la cantidad; el numero no cambia.
    r = main.diesel_mant_editar(m["id"], {"fecha": AYER, "solicitado_por": "Noa Brenes",
                                          "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "4"}]},
                                user=mant)
    c.igual((r["boleta"]["numero"], r["boleta"]["lineas"][0]["cantidad"]), (m["numero"], 4),
            "el area corrige su boleta y el numero sigue siendo el mismo")
    for mal, que in (({"lineas": [{"producto": "Gasolina extra", "cantidad": "1"}]}, "gasolina en la de diesel"),
                     ({"lineas": []}, "una boleta vacia")):
        try:
            main.diesel_mant_editar(m["id"], mal, user=mant)
            c.cierto(False, f"no deberia poder guardarse {que}")
        except HTTPException as e:
            c.igual(e.status_code, 400, f"corregir no deja guardar {que}")
    try:
        main.diesel_mant_editar(t["id"], {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]}, user=mant)
        c.cierto(False, "Mantenimiento no deberia corregir una boleta de Transporte")
    except HTTPException as e:
        c.igual(e.status_code, 400, "la boleta de otra area no se corrige desde aqui")

    # DESDE EL CONTROL: solo el encargado corrige o borra; mirar no alcanza.
    cuerpo = {"fecha": AYER, "lineas": [{"producto": "Gasolina regular pichinga 18 gls", "cantidad": "3"}]}
    try:
        main.comb_inv_editar_boleta(t["id"], cuerpo, user=mira)
        c.cierto(False, "quien solo mira no deberia corregir")
    except HTTPException as e:
        c.igual(e.status_code, 403, "quien solo mira no corrige desde el control")
    r = main.comb_inv_editar_boleta(t["id"], cuerpo, user=enc)
    c.igual(r["resultado"]["lineas"][0]["cantidad"], 3, "el encargado corrige desde el control")
    # Desde el control se valida con el combustible del area DE LA BOLETA.
    try:
        main.comb_inv_editar_boleta(m["id"], {"lineas": [{"producto": "Gasolina extra", "cantidad": "1"}]}, user=enc)
        c.cierto(False, "desde el control no deberia entrar gasolina en la boleta de diesel")
    except HTTPException as e:
        c.igual(e.status_code, 400, "desde el control rige el combustible del area de la boleta")
    c.cierto(main.comb_inv_pdf_boleta(t["id"], user=mira) is not None, "el PDF lo baja quien mira")

    # HASTA EL SALDO: lo que entra es lo corregido (4 pichingas de 20 = 80), no lo de antes.
    main.comb_inv_recibir(m["id"], {"lugar": "lodge"}, user=enc)
    cx = comun.conexion()
    c.igual(ci.saldos(cx)["lodge"]["diesel"], 80, "al recibirla entra lo corregido: 80 y no 120")
    cx.close()
    # LA FORMA DE ESQUIVARLO: corregir o borrar una que ya entro al saldo.
    for llamada, que in ((lambda: main.diesel_mant_editar(m["id"], {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "9"}]}, user=mant), "corregirla desde el area"),
                         (lambda: main.comb_inv_editar_boleta(m["id"], {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "9"}]}, user=enc), "corregirla desde el control"),
                         (lambda: main.comb_inv_borrar_boleta(m["id"], user=enc), "borrarla desde el control")):
        try:
            llamada()
            c.cierto(False, f"una boleta que ya entro no deberia dejar {que}")
        except HTTPException as e:
            c.cierto(e.status_code == 400 and "anular la recepción" in e.detail,
                     f"ya recibida no deja {que}, y dice que hay que anular la recepcion")
    cx = comun.conexion()
    c.igual(ci.saldos(cx)["lodge"]["diesel"], 80, "y el saldo sigue igual")
    cx.close()

    # Borrar una pendiente desde el control: sale de la lista y no deja nada colgando.
    try:
        main.comb_inv_borrar_boleta(t["id"], user=mira)
        c.cierto(False, "quien solo mira no deberia borrar")
    except HTTPException as e:
        c.igual(e.status_code, 403, "quien solo mira no borra")
    main.comb_inv_borrar_boleta(t["id"], user=enc)
    cx = comun.conexion()
    c.cierto(cb.boleta(cx, t["id"]) is None, "el encargado borra una pendiente desde el control")
    c.igual([b["id"] for b in ci.pendientes(cx)], [], "y ya no espera para entrar")
    cx.close()

    # LA PANTALLA DEL AREA tiene su boton de corregir, con el mismo formulario.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        h = f.read()
    c.cierto('onclick="editarBoletaComb(${b.id}, \'${area}\')">Editar</button>' in h,
             "la lista de boletas del area tiene Editar")
    g = h[h.find("async function guardarBoletaComb("):]
    g = g[:g.find("\n}")]
    c.cierto('method: ed ? "PUT" : "POST"' in g, "y corregir manda PUT con el mismo formulario")


def la_planta_toma_sus_salidas_y_no_todo_el_diesel(c):
    """ANTES, el diesel de planta contaba como comprado TODO el diesel de las boletas,
    tambien el de Transporte, que va a los botes. Desde el control, lo que entra al tanque
    es lo que sale hacia la planta. Los dias de antes siguen con las boletas: cambiarles
    la fuente cambiaria el consumo de meses ya cerrados."""
    conn, cb, ci = _base()
    import indicadores as ind
    L = ind.LITROS_POR_GALON
    d1 = (HOY - datetime.timedelta(days=10)).isoformat()
    d2 = (HOY - datetime.timedelta(days=3)).isoformat()
    cb.crear(conn, {"fecha": d1, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]})
    desde, hasta = HOY - datetime.timedelta(days=15), HOY
    compras, _ = ind.compras_diesel(conn, desde, hasta)
    c.igual(round(compras.get(d1, 0), 2), round(20 * L, 2),
            "sin control, la boleta cuenta como antes")

    # EMPIEZA EL CONTROL (d2): una boleta de Transporte despues de esa fecha ya no cuenta;
    # una salida a los botes tampoco; la salida a la planta si.
    b = cb.crear(conn, {"fecha": d2, "lineas": [{"producto": "Diesel tanqueta 277 gls", "cantidad": "1"}]})
    ci.recibir(conn, b["id"], {"lugar": "lodge", "fecha": d2})
    ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "100",
                     "destino": "botes", "unidad": "CHULIN", "fecha": d2})
    ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "50",
                     "destino": "planta", "unidad": PLANTA, "fecha": d2})
    # LA PLANTA DE CLARO BOSQUE tiene su propio tanque: el indicador de Utilities mide
    # el del Lodge, y sus galones lo inflarian.
    ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "70",
                     "destino": "planta", "unidad": "Planta eléctrica Claro Bosque", "fecha": d2})
    compras, _ = ind.compras_diesel(conn, desde, hasta)
    c.igual(round(compras.get(d1, 0), 2), round(20 * L, 2),
            "la boleta de ANTES del control sigue contando")
    c.igual(round(compras.get(d2, 0), 2), round(50 * L, 2),
            "despues, solo los 50 que salieron a la planta del Lodge: ni la tanqueta pedida, "
            "ni los del bote, ni los 70 de Claro Bosque")
    # Y SE PUEDE CAMBIAR: si Claro Bosque pasa a contar, la marca del catalogo manda.
    cb_id = conn.execute("SELECT id FROM comb_unidad WHERE nombre LIKE '%Claro Bosque'").fetchone()[0]
    ci.guardar_unidad(conn, {"destino": "planta", "nombre": "Planta eléctrica Claro Bosque",
                             "en_indicador": True}, cb_id)
    compras, _ = ind.compras_diesel(conn, desde, hasta)
    c.igual(round(compras.get(d2, 0), 2), round(120 * L, 2),
            "marcada en el catalogo, Claro Bosque suma al indicador")
    mes = ind.diesel_del_mes(conn, HOY.year, HOY.month)
    c.cierto(mes["comprado_mes"] >= 0, "el control del mes se sigue armando")
    conn.close()


def el_control_vive_en_controles_financieros(c):
    """UNA PESTAÑA MAS de Controles financieros, junto a los vouchers: datos del lodge,
    no de FinPlan, asi que no depende del departamento elegido."""
    import main
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        p = f.read()
    c.cierto('["comb", "⛽ Control de combustible"' in p, "la pestaña existe")
    pintar = p[p.find("function pintarControlesFin("):]
    pintar = pintar[:pintar.find("\n}")]
    i_comb, i_dep = pintar.find('s.sub === "comb") cuerpo = cfComb()'), pintar.find("!r.departamentos.length")
    c.cierto(0 < i_comb < i_dep, "y se dibuja antes del aviso de «sin departamento asignado»")
    c.cierto('s.sub === "comb" && !s.comb.datos) await cfCargarComb()' in p, "carga sus datos al entrar")
    rutas = {getattr(r, "path", "") for r in main.app.routes}
    for ruta in ("", "/encargado", "/recibir/{boleta_id}", "/sin-ingreso/{boleta_id}",
                 "/inventario-inicial", "/recepcion/{boleta_id}", "/salida", "/traslado",
                 "/conteo", "/mov/{mov_id}", "/boleta/{boleta_id}", "/boleta/{boleta_id}/pdf"):
        c.cierto("/api/controles-fin/combustible" + ruta in rutas, f"existe la ruta combustible{ruta}")
    post = p[p.find("async function cfCombPost("):]
    post = post[:post.find("\n}")]
    c.cierto("r.status === 409" in post and "confirmar: true" in post,
             "un 409 se pregunta y se reenvia con confirmar")
    comb = p[p.find("function cfComb() {"):]
    comb = comb[:comb.find("\n}")]
    # LOS BOTONES SE VEN SIEMPRE (owner, 2026-12-30: «no veo cómo hacer una salida»), y
    # para quien no es el encargado salen apagados con el motivo. Se SIGUE exigiendo en el
    # servidor (solo_el_encargado_mueve_el_inventario): esto es solo que se vean.
    for boton in ("cfCombAbrir('salida')\" ${apagadoMov}", "cfCombAbrir('recibir', ${b.id})\" ${apagado}",
                  "cfCombEditarBoleta(${b.id})\" ${apagado}", "cfCombBorrar(${m.id})\" ${apagado}"):
        c.cierto(boton in comb, f"el boton {boton.split('(')[0]} se ve, apagado para quien no es el encargado")
    c.cierto('const apagado = soy ? "" : `disabled title=' in comb, "apagado = deshabilitado y con el motivo")
    c.cierto("¿Cómo funciona?" in comb and "Se aprueba al llegar" in comb, "el recorrido esta explicado")
    c.cierto("Nombrarme encargado" in comb, "quien administra puede nombrarse de un toque")
    c.cierto("negativos ?" in comb, "un saldo negativo se avisa")
    # BORRAR UNA BOLETA dice el motivo del rechazo: es lo que lleva a anular la recepcion.
    bor = p[p.find("async function borrarBoletaComb("):]
    bor = bor[:bor.find("\n}")]
    c.cierto(".detail ||" in bor, "borrar una boleta enseña el motivo si se rechaza")


def la_base_ya_instalada_recibe_las_tablas(c):
    """Una base de antes no tiene las tablas del control: las crea el arranque, sin tocar
    las boletas que ya estaban."""
    conn, cb, ci = _base()
    b = cb.crear(conn, {"lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]})
    conn.executescript("DROP TABLE comb_mov; DROP TABLE comb_recepcion;")
    conn.commit()
    conn.close()
    import init_db
    init_db.init_db(reset=False)
    conn = comun.conexion()
    tablas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    c.cierto({"comb_mov", "comb_recepcion"} <= tablas, "el arranque crea las tablas del control")
    c.igual([x["id"] for x in ci.pendientes(conn)], [b["id"]],
            "y la boleta que ya existia aparece por recibir")
    conn.close()


def el_control_empieza_el_dia_de_inicio(c):
    """«APLICA EL INVENTARIO A PARTIR DEL 1 DE ENERO, ELIMINA DE ESTE APARTADO LAS BOLETAS
    ANTERIORES Y QUE HAYA FORMA DE COLOCAR EL INVENTARIO REAL» (owner, 2026-12-30).

    Lo de antes NO SE BORRA: deja de verse en el control y de contar en el saldo, pero
    las boletas siguen en la pantalla de su area, marcadas «antes del control». El saldo
    de partida es el inventario inicial, que se puede cargar la vispera y corregir."""
    import main
    from fastapi import HTTPException

    # SIN CONFIGURAR, el inicio es el 1 de enero de 2027.
    conn, cb, ci = _base(inicio=None)
    c.igual(ci.fecha_inicio(conn), "2027-01-01", "sin configurar, el control empieza el 1 de enero")
    conn.close()

    # ── LA VISPERA: el inicio todavia no llego. ──
    manana = (HOY + datetime.timedelta(days=2)).isoformat()
    conn, cb, ci = _base(inicio=manana)
    enc = _usuario(conn, "bodeguera", '{"combustible": "escribir"}')
    mira = _usuario(conn, "mirona", '{"combustible": "ver"}')
    ci.fijar_encargado(conn, enc["id"])
    vieja = cb.crear(conn, {"fecha": AYER, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "2"}]})
    c.igual(ci.pendientes(conn), [], "una boleta de antes del inicio no espera en el control")
    for que, llamada in (
            ("una salida", lambda: ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "5",
                                                     "destino": "botes", "unidad": "CHULIN", "confirmar": True})),
            ("un traslado", lambda: ci.traslado(conn, {"lugar": "lodge", "lugar_destino": "hacienda",
                                                       "combustible": "diesel", "galones": "1", "confirmar": True})),
            ("un conteo", lambda: ci.conteo(conn, {"lugar": "lodge", "combustible": "diesel", "contado": "1"})),
            ("recibir la boleta vieja", lambda: ci.recibir(conn, vieja["id"], {"lugar": "lodge"}))):
        try:
            llamada()
            c.cierto(False, f"antes del inicio no deberia registrarse {que}")
        except ci.MovimientoInvalido as e:
            c.cierto("empieza" in str(e) or "empezara" in str(e),
                     f"antes del inicio se rechaza {que}, y se dice por que")
    conn.close()

    # EL INVENTARIO INICIAL SE CARGA LA VISPERA, solo el encargado, y queda en el dia de inicio.
    try:
        main.comb_inv_inicial({"inicial": {"lodge": {"diesel": "300"}}}, user=mira)
        c.cierto(False, "quien solo mira no deberia cargar el inventario inicial")
    except HTTPException as e:
        c.igual(e.status_code, 403, "quien solo mira no carga el inventario inicial")
    r = main.comb_inv_inicial({"inicial": {"lodge": {"diesel": "300", "gasolina": ""},
                                           "hacienda": {"gasolina": "120"}}}, user=enc)
    c.igual(r["resultado"]["inicial"], {"lodge": {"diesel": 300}, "hacienda": {"gasolina": 120}},
            "el encargado lo carga la vispera; lo vacio no se toca")
    conn = comun.conexion()
    c.igual(ci.saldos(conn)["lodge"]["diesel"], 300, "el saldo de partida es lo cargado")
    c.igual({m["fecha"] for m in ci.movimientos(conn)}, {manana}, "fechado el dia de inicio")
    conn.close()
    # SE CORRIGE: volver a cargarlo reemplaza, no suma.
    main.comb_inv_inicial({"inicial": {"lodge": {"diesel": "280"}}}, user=enc)
    conn = comun.conexion()
    s = ci.saldos(conn)
    c.igual((s["lodge"]["diesel"], s["hacienda"]["gasolina"]), (280, 120),
            "corregido queda en 280 (no 580), y lo que no se corrigio sigue igual")
    c.igual(len(ci.movimientos(conn)), 2, "y no se acumulan filas")
    try:
        ci.inventario_inicial(conn, {"lodge": {"diesel": ""}})
        c.cierto(False, "un inventario inicial vacio no deberia guardarse")
    except ci.MovimientoInvalido:
        c.cierto(True, "un inventario inicial vacio se rechaza")
    v = main.comb_inv_ver(user=mira)
    c.igual((v["inicio"], v["inicial"]["lodge"]["diesel"], v["hoy"] < v["inicio"]), (manana, 280, True),
            "la pantalla recibe el inicio, lo cargado y si todavia no empezo")
    conn.close()

    # ── YA EMPEZO: lo de antes no cuenta ni se ve; lo de despues si. ──
    inicio = (HOY - datetime.timedelta(days=3)).isoformat()
    antes = (HOY - datetime.timedelta(days=10)).isoformat()
    conn, cb, ci = _base(inicio=inicio)
    enc = _usuario(conn, "bodeguera", '{"combustible": "escribir"}')
    ci.fijar_encargado(conn, enc["id"])
    # Un movimiento de prueba de antes del inicio (como los de estos dias de ensayo).
    conn.execute("INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar) "
                 "VALUES (?, 'entrada', 'diesel', 500, 'lodge')", (antes,))
    conn.commit()
    vieja = cb.crear(conn, {"fecha": antes, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "1"}]})
    nueva = cb.crear(conn, {"fecha": AYER, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "2"}]})
    otra = cb.crear(conn, {"fecha": AYER, "lineas": [{"producto": "Diesel pichinga 20 gls", "cantidad": "5"}]})
    c.igual(ci.saldos(conn)["lodge"]["diesel"], 0, "el movimiento de antes del inicio no cuenta")
    c.igual(ci.movimientos(conn), [], "ni se lista")
    c.igual([b["id"] for b in ci.pendientes(conn)], [nueva["id"], otra["id"]],
            "esperan solo las boletas del inicio en adelante")
    ci.inventario_inicial(conn, {"lodge": {"diesel": "100"}})
    ci.recibir(conn, nueva["id"], {"lugar": "lodge", "fecha": AYER})
    ci.sin_ingreso(conn, otra["id"])
    c.igual(ci.saldos(conn)["lodge"]["diesel"], 140, "inventario inicial 100 + la boleta de 40")
    try:
        ci.conteo(conn, {"lugar": "lodge", "combustible": "diesel", "contado": "1", "fecha": antes})
        c.cierto(False, "un conteo de antes del inicio no deberia entrar")
    except ci.MovimientoInvalido:
        c.cierto(True, "un conteo de antes del inicio se rechaza")
    conn.close()

    # HASTA LA PANTALLA DEL AREA: cada boleta dice en que quedo, y la vieja no se borro.
    r = main.combustible_listar(desde=antes, hasta=HOY.isoformat(),
                                user={"username": "t", "permisos_json": '{"transporte": "ver"}'})
    estados = {b["id"]: b["control"] for b in r["boletas"]}
    c.igual(estados[vieja["id"]]["estado"], "anterior", "la vieja sigue en su area, «antes del control»")
    c.igual((estados[nueva["id"]]["estado"], estados[nueva["id"]]["galones"],
             estados[nueva["id"]]["lugar"], estados[nueva["id"]]["fecha"]),
            ("recibida", 40, "Lodge", AYER), "la recibida dice cuanto, donde y cuando")
    c.igual(estados[otra["id"]]["estado"], "sin_ingreso", "la cerrada sin ingreso lo dice")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        h = f.read()
    pintar = h[h.find("function pintarCombustible("):]
    pintar = pintar[:pintar.find("\n}")]
    c.cierto("estadoControlComb(b.control)" in pintar, "la lista del area dibuja en que quedo")
    c.cierto("cerrar-anteriores" not in h and "cfCombCerrarAnteriores" not in h,
             "el boton de cerrar las anteriores ya no existe")
    comb = h[h.find("function cfComb() {"):]
    comb = comb[:comb.find("\n}")]
    c.cierto("cfCombAbrir('inicial')" in comb, "el encargado tiene el boton del inventario inicial")


def el_catalogo_de_combustible(c):
    """«AGREGA LA PLANTA ELECTRICA DE CLARO BOSQUE, O AGREGA ESTO AL CATALOGO PARA AGREGAR
    MAS A MANO O MODIFICAR ALGO» (owner, 2026-12-30). Plantas, vehiculos y otros equipos
    en Catalogo; la salida los ofrece y la planta solo se elige de la lista."""
    import main
    import init_db
    from fastapi import HTTPException
    conn, cb, ci = _base()
    cat = {u["nombre"]: u for u in ci.catalogo(conn)}
    c.igual((cat[PLANTA]["en_indicador"], cat["Planta eléctrica Claro Bosque"]["en_indicador"]), (1, 0),
            "vienen las dos plantas; solo la del Lodge cuenta en el indicador de Utilities")
    c.igual(ci.unidades(conn)["planta"], [PLANTA, "Planta eléctrica Claro Bosque"],
            "y la salida las ofrece, primero la del Lodge (la que queda elegida)")

    # AGREGAR a mano; el indicador solo es de las plantas.
    hid = ci.guardar_unidad(conn, {"destino": "vehiculos", "nombre": "Pickup Hilux", "en_indicador": True})
    c.igual(ci.unidades(conn)["vehiculos"], ["Pickup Hilux"], "un vehiculo agregado sale en la salida")
    c.igual({u["id"]: u for u in ci.catalogo(conn)}[hid]["en_indicador"], 0,
            "a un vehiculo no se le marca el indicador aunque lo manden")
    for datos, dice in (({"destino": "vehiculos", "nombre": "  pickup HILUX "}, "Ya hay"),
                        ({"destino": "vehiculos", "nombre": ""}, "Falta el nombre"),
                        ({"destino": "cocina", "nombre": "Estufa"}, "Elegí qué es"),
                        ({"destino": "otros", "nombre": "x" * 61}, "muy largo")):
        try:
            ci.guardar_unidad(conn, datos)
            c.cierto(False, f"{datos} no deberia entrar")
        except ci.MovimientoInvalido as e:
            c.cierto(dice in str(e), f"se rechaza y dice «{dice}»")

    # RENOMBRAR ARRASTRA LAS SALIDAS: lo ya consumido no queda bajo el nombre viejo.
    ci.salida(conn, {"lugar": "lodge", "combustible": "gasolina", "galones": "9",
                     "destino": "vehiculos", "unidad": "Pickup Hilux", "confirmar": True})
    ci.guardar_unidad(conn, {"destino": "vehiculos", "nombre": "Pickup Toyota Hilux"}, hid)
    c.igual([(x["unidad"], x["gasolina"]) for x in ci.por_destino(conn)],
            [("Pickup Toyota Hilux", 9)], "renombrado, sus salidas pasan al nombre nuevo")

    # APAGAR saca del selector; lo pasado se queda. Una planta apagada no se elige.
    cb_id = cat["Planta eléctrica Claro Bosque"]["id"]
    ci.estado_unidad(conn, cb_id, False)
    c.igual(ci.unidades(conn)["planta"], [PLANTA], "apagada, Claro Bosque sale del selector")
    try:
        ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "5", "destino": "planta",
                         "unidad": "Planta eléctrica Claro Bosque", "confirmar": True})
        c.cierto(False, "una planta apagada no deberia elegirse")
    except ci.MovimientoInvalido:
        c.cierto(True, "una planta apagada no se elige")
    ci.estado_unidad(conn, cb_id, True)
    conn.close()

    # LA PUERTA: mirar el catalogo con «ver»; cambiarlo, solo con «escribir».
    lector = {"id": 1, "username": "l", "rol": "staff", "permisos_json": '{"catalogo": "ver"}'}
    editor = {"id": 2, "username": "e", "rol": "staff", "permisos_json": '{"catalogo": "escribir"}'}
    nadie = {"id": 3, "username": "n", "rol": "staff", "permisos_json": '{"transporte": "escribir"}'}
    rutas = 0
    for r in main.app.routes:
        if not getattr(r, "path", "").startswith("/api/catalogo/combustible"):
            continue
        escribe = "POST" in r.methods
        for dep in r.dependant.dependencies:
            if dep.name != "user":
                continue
            rutas += 1
            for u, debe in ((nadie, False), (lector, not escribe), (editor, True)):
                try:
                    dep.call(user=u)
                    abre = True
                except HTTPException:
                    abre = False
                c.igual(abre, debe, f"{sorted(r.methods)} {r.path} con {u['permisos_json']}")
    c.igual(rutas, 4, "las cuatro rutas del catalogo pasan por esa puerta")
    try:
        main.comb_catalogo_agregar({"destino": "planta", "nombre": PLANTA.upper()}, user=editor)
        c.cierto(False, "una planta repetida no deberia entrar por la ruta")
    except HTTPException as e:
        c.cierto(e.status_code == 400 and "Ya hay" in e.detail, "la ruta contesta 400 con el motivo")

    # LA SIEMBRA ES UNA VEZ: lo que se borra a mano no vuelve en el siguiente arranque.
    conn = comun.conexion()
    conn.execute("DELETE FROM comb_unidad WHERE id = ?", (cb_id,))
    conn.commit()
    conn.close()
    init_db.init_db(reset=False)
    conn = comun.conexion()
    c.cierto("Planta eléctrica Claro Bosque" not in ci.unidades(conn)["planta"],
             "borrada a mano, el arranque no la vuelve a poner")
    # UNA BASE DE ANTES: los vehiculos que ya tenian salidas entran al catalogo.
    conn.executescript("DROP TABLE comb_unidad; DELETE FROM sistema_meta WHERE clave = 'comb_unidades_sembradas';")
    conn.execute("INSERT INTO comb_mov (fecha, tipo, combustible, galones, lugar, destino, unidad) "
                 "VALUES (?, 'salida', 'gasolina', 3, 'lodge', 'vehiculos', 'Cuadra roja')", (AYER,))
    conn.commit()
    conn.close()
    init_db.init_db(reset=False)
    conn = comun.conexion()
    u = ci.unidades(conn)
    c.cierto(PLANTA in u["planta"] and "Planta eléctrica Claro Bosque" in u["planta"],
             "una base de antes recibe las dos plantas")
    c.cierto("Cuadra roja" in u["vehiculos"], "y los vehiculos que ya tenian salidas")
    conn.close()

    # LA PANTALLA: la tarjeta en Catalogo, y la planta se elige de una lista.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        h = f.read()
    carga = h[h.find("async function loadCatalogoAdmin("):]
    carga = carga[:carga.find("\n}")]
    c.cierto("cargarCatalogoComb()" in carga and 'id="cat-comb"' in carga,
             "el Catalogo tiene su tarjeta de combustible")
    tarjeta = h[h.find("async function cargarCatalogoComb("):]
    tarjeta = tarjeta[:tarjeta.find("\n}")]
    c.cierto('puedeEscribir("catalogo")' in tarjeta, "y los botones de cambiar son de quien escribe")
    form = h[h.find("function cfCombForm("):]
    form = form[:form.find("\n}")]
    c.cierto('f.destino === "planta"' in form and "<select onchange=\"cfCombCampo('unidad'" in form,
             "la salida elige la planta de una lista")


def las_areas_registran_salidas_sin_el_encargado(c):
    """«COLOQUEMOS EN MANTENIMIENTO, TRANSPORTE Y PROVEEDURIA LA BOLETA DE SALIDA, Y QUE
    ESAS SALIDAS CARGUEN Y MODIFIQUEN EL INVENTARIO... EN CASO QUE LA PERSONA PRINCIPAL NO
    ESTE» (owner, 2026-12-31). Hasta el efecto: el saldo del Control baja y alli queda
    dicho que la registro el area. Y las formas de esquivarlo: otro combustible, el
    permiso en ver, borrar lo de otra area o lo del encargado."""
    import main
    import init_db
    from fastapi import HTTPException
    conn, cb, ci = _base()
    enc = _usuario(conn, "bodeguera", '{"combustible": "escribir"}')
    ci.fijar_encargado(conn, enc["id"])
    ci.inventario_inicial(conn, {"lodge": {"diesel": "200", "gasolina": "100"}})
    control = ci.salida(conn, {"lugar": "lodge", "combustible": "diesel", "galones": "10",
                               "destino": "botes", "unidad": "CHULIN"}, usuario="bodeguera")["id"]
    conn.close()
    mant = {"id": 91, "username": "mecanico", "rol": "staff", "permisos_json": '{"mantenimiento": "escribir"}'}
    prov = {"id": 92, "username": "proveedora", "rol": "staff", "permisos_json": '{"proveeduria": "escribir"}'}
    trans = {"id": 93, "username": "capitan", "rol": "staff", "permisos_json": '{"transporte": "escribir"}'}

    # MANTENIMIENTO SACA DIESEL PARA LA PLANTA sin ser el encargado.
    r = main.diesel_mant_salida({"lugar": "lodge", "combustible": "diesel", "galones": "30",
                                 "destino": "planta", "unidad": PLANTA, "retira": "Leo Prueba"}, user=mant)
    c.igual(r["resultado"]["saldo"], 160, "Mantenimiento registra la salida y el saldo baja: 200 - 10 - 30")
    cx = comun.conexion()
    c.igual(ci.saldos(cx)["lodge"]["diesel"], 160, "es el MISMO saldo del Control")
    mov = [m for m in ci.movimientos(cx) if m["id"] == r["resultado"]["id"]][0]
    c.igual((mov["area"], mov["area_nombre"], mov["creado_por"]), ("mantenimiento", "Mantenimiento", "mecanico"),
            "y en el Control queda dicho que la registro Mantenimiento, y quien")
    c.igual([x["diesel"] for x in ci.por_destino(cx) if x["unidad"] == PLANTA], [30],
            "y cuenta en las salidas por destino")
    cx.close()

    # CADA AREA, SU COMBUSTIBLE.
    for llamada, que, dice in (
            (lambda: main.diesel_mant_salida({"lugar": "lodge", "combustible": "gasolina", "galones": "1",
                                              "destino": "otros", "unidad": "Motosierra"}, user=mant),
             "Mantenimiento gasolina", "diésel"),
            (lambda: main.gasolina_pv_salida({"lugar": "lodge", "combustible": "diesel", "galones": "1",
                                              "destino": "vehiculos", "unidad": "Pickup"}, user=prov),
             "Proveeduria diesel", "gasolina")):
        try:
            llamada()
            c.cierto(False, f"{que} no deberia registrarse")
        except HTTPException as e:
            c.cierto(e.status_code == 400 and dice in e.detail, f"{que} se rechaza y dice que es {dice}")
    main.combustible_salida({"lugar": "lodge", "combustible": "gasolina", "galones": "15",
                             "destino": "botes", "unidad": "COATI"}, user=trans)
    main.combustible_salida({"lugar": "lodge", "combustible": "diesel", "galones": "5",
                             "destino": "botes", "unidad": "COATI"}, user=trans)
    c.cierto(True, "Transporte registra diesel y gasolina")

    # SALE MAS DE LO QUE HAY: se pregunta, igual que en el Control.
    pv_sal = {"lugar": "lodge", "combustible": "gasolina", "galones": "90",
              "destino": "vehiculos", "unidad": "Pickup Hilux"}
    try:
        main.gasolina_pv_salida(pv_sal, user=prov)
        c.cierto(False, "sacar mas de lo que hay deberia preguntar")
    except HTTPException as e:
        c.igual(e.status_code, 409, "sacar mas de lo que hay contesta 409 para preguntar")
    r = main.gasolina_pv_salida(dict(pv_sal, confirmar=True), user=prov)
    c.igual(r["resultado"]["saldo"], -5, "confirmada, entra: 100 - 15 - 90")
    try:
        main.gasolina_pv_salida(dict(pv_sal, galones="1", fecha=(HOY - datetime.timedelta(days=40)).isoformat(),
                                     confirmar=True), user=prov)
        c.cierto(False, "una salida de antes del inicio no deberia entrar")
    except HTTPException as e:
        c.igual(e.status_code, 400, "desde el area tampoco se registra antes del inicio")

    # LA PANTALLA DEL AREA: sus salidas y el saldo de SU combustible.
    hasta = HOY.isoformat()
    s = main.diesel_mant_listar(desde=INICIO_PRUEBA, hasta=hasta, user=mant)["salidas"]
    c.igual([m["creado_por"] for m in s["lista"]], ["mecanico"], "Mantenimiento ve solo sus salidas")
    c.igual((list(s["combustibles"]), s["saldos"]["lodge"], s["empezo"]), (["diesel"], {"diesel": 155}, True),
            "y cuanto hay de diesel, que es lo suyo")
    s = main.combustible_listar(desde=INICIO_PRUEBA, hasta=hasta, user=trans)["salidas"]
    c.igual(sorted(s["combustibles"]), ["diesel", "gasolina"], "Transporte ve los dos combustibles")
    c.igual(len(s["lista"]), 2, "y sus dos salidas, no la del encargado")

    # BORRAR desde el area: solo lo suyo.
    id_mant = main.diesel_mant_listar(desde=INICIO_PRUEBA, hasta=hasta, user=mant)["salidas"]["lista"][0]["id"]
    id_prov = r["resultado"]["id"]
    for mov_id, que in ((id_prov, "la de Proveeduria"), (control, "la del encargado")):
        try:
            main.diesel_mant_salida_borrar(mov_id, user=mant)
            c.cierto(False, f"Mantenimiento no deberia borrar {que}")
        except HTTPException as e:
            c.igual(e.status_code, 400, f"Mantenimiento no borra {que}")
    main.diesel_mant_salida_borrar(id_mant, user=mant)
    cx = comun.conexion()
    c.igual(ci.saldos(cx)["lodge"]["diesel"], 185, "borrar la suya devuelve sus 30 galones")
    # El encargado sigue pudiendo deshacer lo que registro un area.
    ci.borrar_mov(cx, id_prov)
    c.igual(ci.saldos(cx)["lodge"]["gasolina"], 85, "y el encargado borra desde el Control la de un area")
    cx.close()

    # LA PUERTA: escribir en el area; mirar no alcanza, ni el permiso de otra area.
    rutas = 0
    for ruta in main.app.routes:
        p = getattr(ruta, "path", "")
        if "/salida" not in p or p.startswith("/api/controles-fin"):
            continue
        area = ("transporte" if p.startswith("/api/combustible") else
                "mantenimiento" if p.startswith("/api/mantenimiento") else "proveeduria")
        for dep in ruta.dependant.dependencies:
            if dep.name != "user":
                continue
            rutas += 1
            for permisos, debe in (({area: "escribir"}, True), ({area: "ver"}, False),
                                   ({"combustible": "escribir"}, False)):
                try:
                    dep.call(user={"id": 1, "username": "x", "rol": "staff", "permisos_json": json.dumps(permisos)})
                    abre = True
                except HTTPException:
                    abre = False
                c.igual(abre, debe, f"{sorted(ruta.methods)} {p} con {permisos}")
    c.igual(rutas, 6, "las seis rutas de salida de las areas pasan por la puerta de su area")

    # UNA BASE DE ANTES no tiene la columna: la agrega el arranque sin perder movimientos.
    cx = comun.conexion()
    n = cx.execute("SELECT COUNT(*) FROM comb_mov").fetchone()[0]
    cx.execute("ALTER TABLE comb_mov DROP COLUMN area")
    cx.commit()
    cx.close()
    init_db.init_db(reset=False)
    cx = comun.conexion()
    c.cierto("area" in {r[1] for r in cx.execute("PRAGMA table_info(comb_mov)")},
             "el arranque agrega la columna area a una base de antes")
    c.igual(cx.execute("SELECT COUNT(*) FROM comb_mov").fetchone()[0], n, "sin perder movimientos")
    cx.close()

    # LA PANTALLA: el boton en las tres areas, el 409 se pregunta, y el Control lo dice.
    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        h = f.read()
    def funcion(nombre):
        t = h[h.find(nombre):]
        return t[:t.find("\n}")]
    c.cierto("abrirSalidaComb('${area}')" in funcion("function seccionCombustible("),
             "la seccion de combustible de cada area tiene Registrar salida")
    c.cierto("seccionSalidasComb(area, d.salidas, puede)" in funcion("function pintarCombustible("),
             "y la lista del area dibuja sus salidas")
    # ANTES DEL INICIO EL FORMULARIO SE ABRE IGUAL (owner, 2026-12-30: «le doy registrar
    # salida y no despliega ninguna boleta»). Se escondía, y el aviso quedaba al fondo en
    # letra chica: el boton parecia no hacer nada.
    sec = funcion("function seccionSalidasComb(")
    c.cierto("${form}" in sec and "empezo ? form" not in sec,
             "el formulario se dibuja aunque el control no haya empezado")
    c.cierto("El control de combustible empieza el ${escaparHTML(fechaInicio)}." in sec
             and 'disabled title="El control empieza el' in sec,
             "y antes del inicio dice por que arriba, con Guardar apagado")
    c.cierto('onclick="abrirSalidaComb(\'${area}\')">Registrar salida' in sec,
             "el boton de la seccion no se apaga: abre el formulario y ahi se explica")
    c.cierto("avisar(" in funcion("async function abrirSalidaComb("),
             "si no llegan los datos, abrir la salida lo avisa en vez de callar")
    g = funcion("async function guardarSalidaComb(")
    c.cierto("${a.api}/salida" in g and "r.status === 409" in g and "confirm(" in g,
             "guardar va a la ruta del area y un 409 se pregunta")
    c.cierto("registrada en ${escaparHTML(m.area_nombre)}" in funcion("function cfCombDetalle("),
             "en el Control la salida dice en que area se registro")


PRUEBAS = [
    una_solicitud_entra_al_saldo_cuando_llega,
    salidas_traslados_y_conteos_dejan_el_saldo_real,
    la_boleta_recibida_no_se_borra_y_se_puede_anular,
    solo_el_encargado_mueve_el_inventario,
    el_permiso_abre_solo_la_pestana,
    el_arranque_se_lo_da_a_administracion_una_vez,
    una_boleta_pendiente_se_corrige_o_se_borra,
    la_planta_toma_sus_salidas_y_no_todo_el_diesel,
    el_control_vive_en_controles_financieros,
    la_base_ya_instalada_recibe_las_tablas,
    el_control_empieza_el_dia_de_inicio,
    el_catalogo_de_combustible,
    las_areas_registran_salidas_sin_el_encargado,
]

if __name__ == "__main__":
    sys.exit(comun.correr("Control de combustible", PRUEBAS))
