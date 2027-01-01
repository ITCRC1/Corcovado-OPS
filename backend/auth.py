"""
Autenticación por usuario y control de permisos por rol.

Roles:
- recepcion: lectura y escritura (puede editar todo)
- gerencia:  solo lectura (dashboards, reportes, analítica)
- staff:     solo lectura (resúmenes del día)
"""
import hashlib
import os
import secrets
from fastapi import Header, HTTPException

PBKDF2_ITERATIONS = 200_000


# ---------------------------------------------------------------------------
# Vencimiento de la sesión
# ---------------------------------------------------------------------------
# Hasta ahora un token no vencía nunca: se guardaba al ingresar y valía hasta que
# alguien apretara "salir". El manual decía que caducaba a las 12 horas y documentaba
# esta variable, pero nadie la leía.
#
# Ahora la variable existe de verdad, y viene APAGADA: sin definirla, las sesiones se
# comportan exactamente como siempre. Se enciende cuando el hotel quiera, poniendo
# HOTEL_SESION_HORAS en el servidor.
#
# Se deja apagada a propósito en vez de fijar 12 horas: encenderla cierra la sesión a
# quien esté a media tarea, y ese plazo hay que elegirlo pensando en el turno del
# personal —un turno de recepción que empieza a las 6 y termina a las 18 no aguanta un
# vencimiento de 8 horas— no en lo que decía el manual.

def _horas_de_sesion():
    """Cuántas horas vale un token. 0 significa que no vence, como funcionó siempre.

    Un valor mal escrito no impide arrancar: se avisa en el registro y se queda apagado.
    Dejar al hotel sin poder entrar por un error de tecleo en una variable sería peor
    que no tener vencimiento.
    """
    crudo = (os.environ.get("HOTEL_SESION_HORAS") or "").strip()
    if not crudo:
        return 0
    try:
        horas = int(crudo)
    except ValueError:
        print(f"AVISO: HOTEL_SESION_HORAS='{crudo}' no es un número entero de horas. "
              "Las sesiones seguirán sin vencer.")
        return 0
    if horas <= 0:
        return 0
    return horas


SESION_HORAS = _horas_de_sesion()


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), PBKDF2_ITERATIONS)
    return h.hex(), salt


def verify_password(password, password_hash, salt):
    h, _ = hash_password(password, salt)
    return secrets.compare_digest(h, password_hash)


def seed_default_users(conn):
    """Crea las cuentas iniciales, y SOLO si no hay ninguna todavía.

    En un sistema que ya tiene usuarios esto no hace nada: las cuentas y contraseñas
    existentes no se tocan nunca.

    La contraseña ya no se deduce del nombre ("recepcion2026"). Eso era predecible, y
    además estaba escrito en el código y publicado en la pantalla de ingreso, así que
    cualquiera que abriera la dirección tenía una cuenta válida. Ahora:

      · Si se define HOTEL_ADMIN_PASSWORD, se usa esa para las cuentas iniciales.
        Sirve para fijarla desde las variables del servidor.
      · Si no, se genera una al azar y se imprime UNA vez en el registro de arranque.
        Hay que leerla ahí para el primer ingreso, y cambiarla desde Usuarios.
    """
    existentes = conn.execute("SELECT COUNT(*) c FROM usuario").fetchone()["c"]
    if existentes > 0:
        return None
    fijada = os.environ.get("HOTEL_ADMIN_PASSWORD")
    clave = fijada or secrets.token_urlsafe(9)
    defaults = [
        ("recepcion", clave, "Recepción", "recepcion"),
        ("gerencia", clave, "Gerencia", "gerencia"),
        ("staff", clave, "Staff de campo", "staff"),
    ]
    import json as _json
    for username, password, nombre, rol in defaults:
        h, salt = hash_password(password)
        # Los permisos se escriben aquí mismo. El rol ya no otorga nada por sí solo, y
        # esta siembra corre DESPUÉS de la migración que rellena a los que no tienen
        # rejilla, así que un usuario creado sin permisos se quedaría sin poder entrar
        # a ninguna pantalla.
        conn.execute(
            """INSERT INTO usuario (username, password_hash, salt, nombre_completo, rol, permisos_json)
               VALUES (?,?,?,?,?,?)""",
            (username, h, salt, nombre, rol,
             _json.dumps(POR_ROL.get(rol, POR_ROL["staff"]), ensure_ascii=False)),
        )
    conn.commit()
    if fijada:
        print("Cuentas iniciales creadas con la contraseña de HOTEL_ADMIN_PASSWORD.")
    else:
        print("\n" + "=" * 66)
        print("  CUENTAS INICIALES CREADAS — esta contraseña se muestra UNA sola vez")
        print(f"     usuario: recepcion   contraseña: {clave}")
        print("  Entra con ella y cámbiala desde la pantalla de Usuarios.")
        print("  ('gerencia' y 'staff' se crearon con la misma; desactiva las que no uses.)")
        print("=" * 66 + "\n")
    return {"usuarios": [u for u, _, _, _ in defaults], "password": clave}


def crear_sesion(conn, usuario_id):
    token = secrets.token_hex(32)
    conn.execute("INSERT INTO sesion (token, usuario_id) VALUES (?, ?)", (token, usuario_id))
    conn.commit()
    return token


# permisos_json tiene que venir aquí: es lo que se consulta en CADA petición para
# decidir qué puede hacer el usuario. Sin esta columna, permisos_de() no encontraba nada
# y caía en los permisos del rol, así que lo configurado en la pantalla de Usuarios se
# guardaba pero no se aplicaba nunca.
_SQL_SESION = (
    "SELECT u.id, u.username, u.nombre_completo, u.rol, u.permisos_json FROM sesion s"
    " JOIN usuario u ON u.id = s.usuario_id WHERE s.token = ? AND u.activo = 1")


def usuario_por_token(conn, token):
    """El usuario dueño de ese token, o None si no vale.

    Con el vencimiento apagado se ejecuta exactamente la misma consulta de siempre. La
    condición de la fecha solo se agrega cuando el hotel encendió HOTEL_SESION_HORAS, así
    que por omisión no hay ni un cambio de comportamiento.

    La comparación se hace dentro de la base y no en Python: 'creado_en' lo escribe
    SQLite con datetime('now'), que va en UTC, y datetime('now', '-N hours') también.
    Restando en Python habría que adivinar la zona horaria del servidor, y en Railway no
    es la del hotel.
    """
    if SESION_HORAS:
        row = conn.execute(_SQL_SESION + " AND s.creado_en > datetime('now', ?)",
                           (token, f"-{SESION_HORAS} hours")).fetchone()
    else:
        row = conn.execute(_SQL_SESION, (token,)).fetchone()
    return dict(row) if row else None


def purgar_sesiones_vencidas(conn):
    """Borra los tokens que ya no sirven. Con el vencimiento apagado no borra nada.

    Sin esto la tabla de sesiones crecería para siempre, con una fila por cada ingreso
    de cada persona desde el primer día. Corre al arrancar, que es suficiente: las
    vencidas ya no dan acceso aunque sigan guardadas.
    """
    if not SESION_HORAS:
        return 0
    cur = conn.execute("DELETE FROM sesion WHERE creado_en <= datetime('now', ?)",
                       (f"-{SESION_HORAS} hours",))
    borradas = cur.rowcount or 0
    if borradas:
        conn.commit()
        print(f"Sesiones vencidas eliminadas: {borradas}")
    return borradas


def get_current_user(authorization: str = Header(None), get_connection=None):
    """Dependencia de FastAPI: exige un token válido en el header Authorization: Bearer <token>."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="No autenticado")
    token = authorization.split(" ", 1)[1]
    conn = get_connection()
    user = usuario_por_token(conn, token)
    conn.close()
    if not user:
        raise HTTPException(status_code=401, detail="Sesión inválida o expirada")
    return user


def puede_alguna(user, pantallas, escribir=False):
    """Si el usuario tiene el permiso pedido en AL MENOS UNA de esas pantallas.

    Hace falta para los datos que consulta más de una pantalla —el catálogo de guías y
    botes, por ejemplo, que la Agenda necesita para sus listas—. Atarlos a una sola
    pantalla dejaría sin funcionar a quien tiene acceso a la otra.
    """
    return any(puede(user, p, escribir=escribir) for p in pantallas)


# ---------------------------------------------------------------------------
# Permisos por pantalla
# ---------------------------------------------------------------------------

# Pantallas del sistema. Cada usuario puede tener 'ver', 'escribir' o nada.
PANTALLAS = [
    ("dashboard", "Dashboard"),
    ("reservas", "Reservas"),
    ("agenda", "Agenda de tours"),
    ("transporte", "Transporte"),
    ("sinac", "Entradas SINAC"),
    ("amenidades", "Amenidades"),
    ("restaurantes", "Restaurantes"),
    # El spa va aquí, junto a las pantallas de operación del día. Es su propio permiso
    # porque quien atiende el spa no necesita ver el resto, y porque los avisos de citas
    # nuevas se mandan a quien tenga este permiso: recepción y spa.
    # «Wellness y Spa» desde 2027-01-01: la pantalla lleva también el Wellness Program.
    # La llave sigue siendo 'spa' para no tocar los permisos ya guardados.
    ("spa", "Wellness y Spa"),
    ("analitica", "Analítica"),
    ("resumen", "Resumen de operación"),
    ("importar", "Importar PDF"),
    ("usuarios", "Usuarios"),
    ("catalogo", "Catálogo"),
    ("publicacion", "Publicación"),
    # Housekeeping, con el mismo trato que el spa y por lo mismo: quien lava no necesita
    # ver el resto del sistema, y los avisos de un pedido nuevo se mandan a quien tenga
    # este permiso — recepción y housekeeping.
    #
    # Va al FINAL de la lista a propósito. El menú de la interfaz resuelve la pantalla por
    # POSICIÓN, y esta lista tiene que quedar en el mismo orden: meterla en medio movería
    # el índice de todas las de abajo, y una desalineación ahí no da error, abre la
    # pantalla equivocada.
    ("housekeeping", "Housekeeping"),
    # Proveeduría: el inventario. Va al final por lo mismo que Housekeeping —el menú
    # resuelve la pantalla por POSICIÓN— y además porque se está construyendo: ver POR_ROL.
    ("proveeduria", "Proveeduría"),
    # Mantenimiento: los reportes de fallas del hotel. Va al final por lo mismo que las
    # dos de arriba —el menú resuelve la pantalla por POSICIÓN— y porque quien arregla
    # cosas no necesita ver reservas ni inventario.
    #
    # QUIEN REPORTA NO NECESITA ESTE PERMISO NI NINGUNO: se reporta por un enlace o un QR
    # público, como la lavandería. Este permiso es para SEGUIR y CERRAR, que es trabajo
    # de quien arregla.
    ("mantenimiento", "Mantenimiento"),
    # El Budget de cada departamento, el headcount y el food/beverage cost del día. Va
    # después de Mantenimiento por lo mismo que las de arriba: la posición resuelve el
    # botón (irAPantalla(17)). Y no se reparte solo (ver NO_AUTOMATICAS): son números
    # del negocio, se le da a cada gerente.
    ("controles_fin", "Controles diarios financieros"),
    # PASAPORTES NO ES UNA PANTALLA: es solo un permiso, y por eso va al final de todo.
    #
    # Las fotos se toman desde la columna de Reservas y se enseñan desde un botón de la
    # Agenda de tours, que son los dos sitios donde la gente ya está. Una pantalla aparte
    # era una cosa más que abrir y un sitio más donde buscar.
    #
    # Pero el PERMISO sí es propio y no cuelga del de Agenda ni del de Reservas: es un
    # documento de identidad, y quien reparte guías o mira la lista de llegadas no tiene
    # por qué poder abrirlos.
    #
    # Al no tener botón de menú, esta entrada NO va en las listas por posición de la
    # interfaz (CLAVE_PANTALLA y compañía). Va al final para que, si algún día se le
    # quiere dar pantalla, no haya que mover el índice de ninguna otra.
    ("pasaportes", "Pasaportes (permiso para ver y tomar las fotos)"),
    # LOS DOS FILTROS DE UNA COMPRA EXTERNA. Tampoco son pantallas: son permisos, y van
    # al final por lo mismo que 'pasaportes' —no tienen botón de menú, así que no entran
    # en las listas por posición de la interfaz—.
    #
    # POR QUÉ SEPARADOS DE 'proveeduria'. Lo pidió el lodge: «quien verifica en Hacienda
    # no puede darse el visto bueno en bodega». Con un solo permiso, el doble filtro es
    # decorativo — la misma persona marca los dos pasos y nadie revisó nada.
    #
    # Quién puede hacer qué lo decide el lodge repartiendo estos dos. Si le da los dos a
    # la misma persona, esa persona puede dar los dos pasos: es una decisión suya y queda
    # escrita en el historial, que además lo señala. Lo que el sistema NO hace es
    # impedirlo por su cuenta, porque un lodge donde una noche hay una sola persona se
    # quedaría sin poder meter la mercadería a la bodega.
    ("pv_hacienda", "Proveeduría · verificar en Hacienda (el punto de entrega)"),
    ("pv_bodega", "Proveeduría · recibir en bodega (esto entra al inventario)"),
    # EL CONTROL DE COMBUSTIBLE: una pestaña de Controles financieros con permiso propio.
    # Lo pidió el lodge (2026-12-30): «un permiso solo para esta pestaña, pero solo esa
    # pestaña, no toda la hoja de financiero». Quien lleva la bodega de combustible no
    # tiene por qué ver el Budget ni el OPEX de nadie.
    #
    # Quien lo tiene sin 'controles_fin' ve el botón Finanzas, pero adentro solo esa
    # pestaña. 'ver' es mirar los saldos; 'escribir' es poder ser el encargado que
    # registra (además hay que nombrarlo: uno solo, ver combustible_inventario.py).
    #
    # No es pantalla: no tiene botón propio, así que va al final y NO entra en las listas
    # por posición de la interfaz, igual que 'pasaportes'.
    ("combustible", "Control de combustible (solo esa pestaña de Controles financieros)"),
]

# PANTALLAS QUE NO SE REPARTEN A NADIE. Un permiso nuevo metido en PANTALLAS le aparece
# de golpe a todo el que no tenga permisos propios, porque los roles de abajo dan «todo».
#
# Proveeduría se está construyendo: lo pidió el lodge «como un botón aparte, que mientras
# trabajemos en él la app pueda seguir funcionando de forma normal». Que le salga a los
# catorce usuarios una pantalla a medio hacer es justo lo contrario de eso. Se enciende
# usuario por usuario desde la pantalla de Usuarios, que es un acto consciente de alguien.
#
# OJO: esto NO es lo mismo que el trato de 'pasaportes'. Ahí lo que no se reparte es a
# QUIEN NO LE TOCA —el staff de campo y el perfil de solo lectura— pero recepción y
# gerencia sí lo tienen, porque son quienes toman la foto. Meter 'pasaportes' aquí se la
# quitaba a recepción, y lo cazó probar_pasaportes.
NO_AUTOMATICAS = ("proveeduria", "pv_hacienda", "pv_bodega", "controles_fin", "combustible")

# Permisos que se aplican cuando el usuario no tiene una configuración propia.
# Así los usuarios creados antes de esta función siguen funcionando igual.
POR_ROL = {
    "recepcion": {k: "escribir" for k, _ in PANTALLAS if k not in NO_AUTOMATICAS},
    "gerencia": {k: "escribir" for k, _ in PANTALLAS if k not in NO_AUTOMATICAS},
    # El staff de campo mira la operación, pero Usuarios no: ahí se ven las cuentas del
    # sistema y quién puede hacer qué. Antes lo tenía en "ver" junto con todo lo demás,
    # y como los permisos no se aplicaban nadie lo notó.
    #
    # Pasaportes tampoco, y eso es deliberado: son documentos de identidad y no se
    # reparten solos. Un guía los recibe al asignarle el perfil «Guías» o marcándoselo a
    # mano, que es un acto consciente de alguien. La consecuencia es que, al desplegar
    # esto, los guías que ya existen NO lo tendrán hasta que se les dé — y es lo correcto.
    "staff": {k: "ver" for k, _ in PANTALLAS
              if k not in ("usuarios", "pasaportes") + NO_AUTOMATICAS},
}

# Perfiles sugeridos para crear usuarios rápido
PERFILES = {
    "Recepción": {k: "escribir" for k, _ in PANTALLAS if k not in NO_AUTOMATICAS},
    "Gerencia": {k: "escribir" for k, _ in PANTALLAS if k not in NO_AUTOMATICAS},
    # Proveeduría tiene su propio perfil: quien lleva la bodega necesita su pantalla y
    # poco más. Reservas y Resumen porque el pedido se decide mirando cuánta gente viene.
    "Proveeduría": {"proveeduria": "escribir", "resumen": "ver", "reservas": "ver",
                    "restaurantes": "ver"},
    "Restaurante": {"restaurantes": "escribir", "resumen": "ver", "reservas": "ver"},
    "Cocina": {"restaurantes": "ver", "amenidades": "escribir", "resumen": "ver"},
    # El guía lleva 'pasaportes' en escribir porque es quien TOMA la foto al recibir al
    # huésped y quien la enseña en el puesto del parque. Que la tenga en escribir no le
    # abre la operación entera: la pantalla le muestra solo la gente de SUS salidas, y
    # eso lo decide el nombre de guía enlazado a su cuenta, no el permiso.
    # EL GUÍA MIRA LA OPERACIÓN; NO LA REPARTE. Lo pidió el lodge: quién lleva cada tour,
    # en qué grupo va cada habitación y cuánta gente sale lo decide recepción. Con
    # 'agenda' en VER el guía abre la Agenda entera —el resumen por tour, su tabla, las
    # horas— pero el selector de guía, el de grupo, la fecha del tour y el pax salen como
    # texto: no hay nada que tocar ni botón de guardar.
    #
    # 'pasaportes' SÍ en escribir, y es a propósito: el guía es quien TOMA la foto al
    # recibir al huésped y quien la enseña en el puesto del parque. Eso no es repartir la
    # operación, y sin ello habría que llamar a recepción con el huésped delante.
    #
    # 'sinac' en VER porque tiene que poder abrir el tiquete de la entrada en el puesto
    # del parque, donde no hay señal. Comprarlas sigue siendo de recepción.
    "Guías": {"agenda": "ver", "transporte": "ver", "resumen": "ver",
              "pasaportes": "escribir", "sinac": "ver"},
    # La terapeuta del spa: su agenda y poco más. Necesita ver Reservas para saber quién
    # está en casa, y el resumen del día. Tiene 'spa' en escribir, que es además lo que
    # hace que le lleguen los avisos de citas nuevas.
    "Spa": {"spa": "escribir", "reservas": "ver", "resumen": "ver"},
    # Housekeeping: su pantalla y lo mínimo para saber quién está en casa. 'housekeeping'
    # en escribir es además lo que le hace llegar los avisos de un pedido nuevo.
    #
    # Lleva también Amenidades porque hoy es donde ve sus tareas de habitación; si mañana
    # se decide separarlo, se quita de aquí.
    "Housekeeping": {"housekeeping": "escribir", "amenidades": "escribir",
                     "reservas": "ver", "resumen": "ver"},
    # Sin 'pasaportes', por lo mismo que el staff: un perfil de conveniencia no reparte
    # documentos de identidad sin que nadie lo haya decidido.
    "Solo lectura": {k: "ver" for k, _ in PANTALLAS
                     if k not in ("pasaportes",) + NO_AUTOMATICAS},
}


def limpiar_permisos(permisos):
    """Deja solo pantallas que existen y niveles válidos.

    En un solo lugar porque se usa al crear el usuario y al editarle los permisos, y
    las dos entradas tienen que filtrar igual: es lo que decide qué puede hacer alguien.
    """
    if not isinstance(permisos, dict):
        return {}
    validas = {k for k, _ in PANTALLAS}
    return {k: v for k, v in permisos.items()
            if k in validas and v in ("ver", "escribir")}


def permisos_de(user):
    """Permisos del usuario: los de su rejilla, y nada más.

    El rol ya no otorga permisos —es solo una etiqueta para saber quién es alguien—.
    Antes servía de respaldo cuando la rejilla estaba vacía, y eso hacía que un usuario
    creado sin configurar quedara con escritura en las trece pantallas, incluidas
    Usuarios e Importar PDF. Con dos fuentes de verdad nunca quedaba claro cuál mandaba.

    init_db copia los permisos del rol a la rejilla de quien no la tenga, así que en la
    práctica siempre hay algo; si aun así estuviera vacía, no se asume nada.
    """
    import json as _json
    propios = user.get("permisos_json")
    if propios:
        try:
            p = _json.loads(propios)
            if isinstance(p, dict):
                return limpiar_permisos(p)
        except (ValueError, TypeError):
            pass
    return {}


def puede(user, pantalla, escribir=False):
    nivel = permisos_de(user).get(pantalla)
    if not nivel:
        return False
    return nivel == "escribir" if escribir else nivel in ("ver", "escribir")


def requiere_permiso(user, pantalla):
    """Exige permiso de escritura sobre esa pantalla."""
    from fastapi import HTTPException
    if not puede(user, pantalla, escribir=True):
        raise HTTPException(
            status_code=403,
            detail=f"Tu usuario no tiene permiso para modificar {pantalla}.")
    return True


def requiere_lectura(user, pantalla):
    from fastapi import HTTPException
    if not puede(user, pantalla):
        raise HTTPException(status_code=403,
                            detail=f"Tu usuario no tiene acceso a {pantalla}.")
    return True
