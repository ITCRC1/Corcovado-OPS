from fastapi import (FastAPI, Query, UploadFile, File, Form, Header, HTTPException, Depends,
                     Request)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from init_db import get_connection
import os
import sys
import secrets
import tempfile
import datetime
import traceback

sys.path.insert(0, os.path.dirname(__file__))
from importer import build_review_batch
import habitaciones as _habs
from loader import load_batch as _load_batch
from validations import (validar_todos_los_tours, validar_tour_asignado,
                         detectar_conflictos_asignacion, guias_ocupados)
import validations as _val
import auth
import tours_pax
import alertas as _alertas
import horas as _horas
import estadias as _est
import reloj

app = FastAPI(title="Sistema de Operación Hotelera - Sierpe/Drake")

# El sistema sirve su propia pantalla desde esta misma dirección (ver el app.mount del
# final), así que el navegador nunca hace una petición de origen cruzado y no hace falta
# permitir ninguno. Antes estaba en "*", que le daba permiso a cualquier página de
# internet para llamar a esta API con la sesión del usuario abierta.
#
# Solo se abre si HOTEL_CORS_ORIGINS lo pide, separando las direcciones por coma. Hace
# falta únicamente si algún día la pantalla se sirve desde otro dominio.
_origenes = [o.strip() for o in (os.environ.get("HOTEL_CORS_ORIGINS") or "").split(",") if o.strip()]
if _origenes:
    app.add_middleware(CORSMiddleware, allow_origins=_origenes,
                       allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# Comprimir lo que se manda al navegador. No cambia ni un dato: el navegador lo
# descomprime antes de que la página lo vea, y solo se aplica si el navegador dice que
# lo acepta. Es la mejora que más se nota desde el lodge, donde el internet es lento:
# la pantalla completa pasa de unos 215 KB a unos 45, y una lista larga de reservas
# baja bastante más que eso.
#
# El mínimo de 1 KB deja fuera las respuestas cortas, donde comprimir cuesta más de lo
# que ahorra.
#
# Nivel 6 y no el 9 que trae puesto de fábrica: el 9 aprieta un 2% más y cuesta el doble
# de tiempo del servidor. Medido en la pantalla completa, que es la respuesta más grande:
# con nivel 9 la petición tardaba 15 ms más de lo que tardaba sin comprimir nada. El 6
# es el que usan los servidores web por norma, por esta misma razón.

# Las fotos y las tipografías ya vienen comprimidas de fábrica. Comprimirlas otra vez no
# ahorra nada: el JPG del itinerario medía 305.207 bytes y salía en 305.275 —sesenta y
# ocho bytes MÁS— después de gastar el tiempo de apretarlo. Se dejan pasar tal cual.
YA_COMPRIMIDO = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".woff", ".woff2",
                 ".zip", ".gz", ".pdf", ".xlsx", ".mp4", ".ico")


class _GZipSaltandoBinarios(GZipMiddleware):
    """Como la compresión normal, pero sin tocar lo que ya viene comprimido.

    La decisión se toma con la dirección pedida, antes de generar la respuesta, así que
    no cambia ni un byte de lo que se entrega: solo evita el trabajo inútil.
    """

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and \
                scope.get("path", "").lower().endswith(YA_COMPRIMIDO):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)


app.add_middleware(_GZipSaltandoBinarios, minimum_size=1024, compresslevel=6)

# ---------------------------------------------------------------------------
# Lo que ve alguien de fuera cuando una dirección pública falla
# ---------------------------------------------------------------------------
# El huésped escanea el QR del cuarto o toca el enlace del grupo de WhatsApp, y lo que
# le llegaba cuando algo iba mal era esto, tal cual, en la pantalla del teléfono:
#
#     {"detail":"Enlace no vÃ¡lido"}
#
# Dos cosas mal en una sola línea. La primera es que es la respuesta de una API, no una
# página: el huésped no sabe qué hacer con ella y recepción tampoco. La segunda son los
# acentos rotos: FastAPI manda `application/json` SIN decir en qué codificación, y el
# teléfono lee los bytes UTF-8 como si fueran latin-1.
#
# Las direcciones que abre una persona desde fuera —lavandería, spa, mantenimiento, el
# itinerario— contestan ahora una página que se entiende, en español y en inglés, porque
# los huéspedes del lodge son internacionales. Las de `/api/` siguen contestando JSON:
# esas las lee la pantalla, no una persona.
from fastapi.responses import HTMLResponse as _HTMLResponse  # noqa: E402
from starlette.exceptions import HTTPException as _HTTPExcepcionBase  # noqa: E402


def _es_pagina_publica(ruta):
    """Si esa dirección la abre una persona desde su teléfono, y no la pantalla."""
    return not ruta.startswith("/api/")


def _pagina_de_aviso(codigo, mensaje_es, mensaje_en):
    """La página de un enlace que no abre. Sin menú, sin sesión y sin culpar a nadie.

    Dice QUÉ HACER, que es lo único que le sirve a quien la está leyendo: el enlace de
    lavandería cambia cuando alguien lo rehace, y el huésped no tiene forma de saberlo.
    """
    return _HTMLResponse(status_code=codigo, content=f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Corcovado Wilderness Lodge</title>
<style>
  body {{ margin:0; padding:40px 22px; background:#F7F5EF; color:#2E3A2F;
         font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
         line-height:1.5; }}
  .caja {{ max-width:30rem; margin:0 auto; background:#fff; border:1px solid #E2DED2;
           border-radius:14px; padding:26px 24px; }}
  h1 {{ font-size:19px; margin:0 0 10px; color:#2F4F3A; }}
  p {{ margin:0 0 12px; font-size:15px; }}
  .en {{ color:#6A6A5E; font-size:14px; border-top:1px solid #E2DED2;
         margin-top:18px; padding-top:14px; }}
</style></head>
<body><div class="caja">
  <h1>Corcovado Wilderness Lodge</h1>
  <p>{mensaje_es}</p>
  <p class="en">{mensaje_en}</p>
</div></body></html>""")


@app.exception_handler(_HTTPExcepcionBase)
async def _error_para_personas(request, exc):
    from fastapi.responses import JSONResponse
    if not _es_pagina_publica(request.url.path):
        return JSONResponse(status_code=exc.status_code,
                            content={"detail": exc.detail},
                            headers=getattr(exc, "headers", None))
    if exc.status_code == 404:
        return _pagina_de_aviso(
            404,
            "Este enlace ya no está activo. Pedile a recepción el enlace o el código QR "
            "más reciente y con gusto te atendemos.",
            "This link is no longer active. Please ask the front desk for the current "
            "link or QR code and we will be happy to help.")
    return _pagina_de_aviso(
        exc.status_code,
        "No pudimos abrir esta página. Avisale a recepción y lo resolvemos.",
        "We could not open this page. Please let the front desk know and we will sort "
        "it out.")


@app.get("/api/salud")
def salud():
    """Comprobación de estado para el servidor donde está instalado el sistema.

    No pide usuario ni contraseña: es la dirección que consulta la plataforma para
    saber si el programa quedó bien levantado después de un despliegue. Si falla,
    la plataforma da por mala la versión nueva y no la publica.

    Se abre la base de datos a propósito: si el programa responde pero no puede
    leer el disco, no está sano y es mejor que el despliegue se detenga.
    """
    try:
        c = get_connection()
        reservas = c.execute("SELECT COUNT(*) n FROM reserva").fetchone()["n"]
        c.close()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Base de datos no disponible: {e}")
    return {"estado": "ok", "reservas": reservas}


# Crear usuarios por defecto la primera vez que arranca el sistema
_auth_conn = get_connection()
auth.seed_default_users(_auth_conn)
_auth_conn.close()


def current_user(authorization: str = Header(None)):
    return auth.get_current_user(authorization, get_connection)


def exige(*pantallas, escribir=False):
    """Dependencia que exige permiso sobre una pantalla concreta.

    El permiso queda declarado en la firma del endpoint, a la vista, en vez de
    escondido en una línea del cuerpo. Se usa así:

        def reservas(..., user: dict = Depends(exige("reservas"))):
        def asignar(..., user: dict = Depends(exige("agenda", escribir=True))):

    Antes de esto, casi todas las escrituras preguntaban solo por el ROL del usuario
    ("¿es recepción o gerencia?"), así que la configuración por pantalla no se
    aplicaba: a un usuario con solo lectura en Agenda se le ocultaba el botón, pero el
    servidor le aceptaba igual el cambio. Y casi todas las lecturas se conformaban con
    tener sesión, así que cualquiera podía leer los datos de los huéspedes.

    Con varias pantallas alcanza con tener permiso en una: es para los datos que
    consulta más de una pantalla, como el catálogo de guías y botes.
    """
    def dependencia(user: dict = Depends(current_user), como_depto: str = None):
        if como_depto and "controles_fin" in pantallas:
            import controles_fin as cf
            user = cf.como_empleado(user, como_depto)
            if escribir and user.get("solo_depto"):
                raise HTTPException(status_code=403, detail="Estás viendo como empleado: "
                                    "volvé a la vista de administrador para guardar.")
        if not auth.puede_alguna(user, pantallas, escribir=escribir):
            donde = " o ".join(pantallas)
            raise HTTPException(
                status_code=403,
                detail=(f"Tu usuario no tiene permiso para {'modificar' if escribir else 'ver'} "
                        f"{donde}."))
        return user
    return dependencia


def ddmmyy(iso_date):
    y, m, d = iso_date.split("-")
    return f"{d}-{m}-{y[2:]}"


def sql_fecha_py(ddmmyy_str):
    """'05-08-26' -> '2026-08-05', para comparar fechas en Python."""
    try:
        d, m, y = ddmmyy_str.split("-")
        return f"20{y}-{m}-{d}"
    except (ValueError, AttributeError):
        return ""


def sql_fecha(col):
    """Las fechas se guardan como texto 'DD-MM-YY', que al compararse como texto da
    resultados incorrectos cuando el rango cruza de un mes a otro. Esta expresión las
    reordena a 'YY-MM-DD' dentro del SQL, que sí se compara correctamente."""
    return f"(substr({col},7,2)||'-'||substr({col},4,2)||'-'||substr({col},1,2))"


# UNA RESERVA CANCELADA NO ES PARTE DE LA OPERACIÓN. No entra, no sale, no duerme, no
# come y no va a ningún tour. El lodge lo pidió expresamente —«eliminar las reservas
# canceladas del dashboard y de todos los módulos para no crear confusión»— y no es solo
# ruido: hay 98 canceladas cargadas, y cuando una habitación tiene a la vez una cancelada
# y una viva, la lista del día enseña dos huéspedes donde hay uno.
#
# Se escribe UNA sola vez. Una condición copiada a mano en quince consultas se desalinea
# en la primera que alguien agregue, y el que falta no da error: enseña de más, que es la
# forma de fallar que nadie revisa.
#
# OJO con lo que NO lleva esta condición: abrir UNA reserva por su número, su itinerario
# o su ficha. Ahí el usuario pidió ver esa reserva concreta, y esconderla porque está
# cancelada sería mentirle sobre algo que existe.
VIVA = "res_status != 'CANCELADA'"


def viva(alias="r"):
    """La misma regla cuando la tabla va con alias ('r.res_status != ...')."""
    return f"{alias}.{VIVA}"


def yymmdd(iso_date):
    """Convierte '2026-08-01' a '26-08-01', el formato que produce sql_fecha()."""
    y, m, d = iso_date.split("-")
    return f"{y[2:]}-{m}-{d}"


def en_lotes(valores, tam=400):
    """Parte una lista para consultarla con 'IN (?,?,...)' sin pasarse del límite.

    SQLite topa la cantidad de parámetros de una consulta (999 en las versiones viejas).
    Varias pantallas piden TODAS las reservas sin filtro de fecha, así que la lista puede
    ser de miles: sin trocear, la consulta fallaría justo en el hotel que más datos tiene.
    """
    valores = list(valores)
    for i in range(0, len(valores), tam):
        yield valores[i:i + tam]


def agrupar_por(conn, sql, claves, columna="conf_no"):
    """Ejecuta 'sql' (que debe traer un 'IN ({marcas})') por lotes y agrupa el resultado.

    Reemplaza el patrón de "una consulta por fila" que tenían varias pantallas: se pide
    todo de una vez y se reparte en Python, que es lo mismo pero sin ir y venir a la
    base una vez por reserva.
    """
    salida = {}
    for lote in en_lotes(claves):
        marcas = ",".join("?" * len(lote))
        for fila in conn.execute(sql.format(marcas=marcas), lote).fetchall():
            d = dict(fila)
            salida.setdefault(d.pop(columna), []).append(d)
    return salida


def reserva_resumen(row):
    return {
        "conf_no": row["conf_no"], "room_no": row["room_no"], "nombre_principal": row["nombre_principal"],
        "arr_date": row["arr_date"], "dep_date": row["dep_date"],
        "notas_libres": row["notas_libres"], "adl": row["adl"], "chl": row["chl"],
    }


# ---------- AUTENTICACIÓN ----------
@app.post("/api/auth/login")
async def login(payload: dict):
    conn = get_connection()
    # El nombre de usuario se compara sin distinguir mayúsculas y sin espacios de más:
    # en el celular el teclado escribe la primera letra en mayúscula por su cuenta, y
    # el ingreso fallaba con un "usuario o contraseña incorrectos" que no explicaba nada.
    # La contraseña sí distingue mayúsculas, como corresponde.
    usuario = (payload.get("username") or "").strip()
    user = conn.execute(
        "SELECT * FROM usuario WHERE username = ? COLLATE NOCASE AND activo = 1", (usuario,)
    ).fetchone()
    if not user or not auth.verify_password(payload.get("password", ""), user["password_hash"], user["salt"]):
        conn.close()
        raise HTTPException(status_code=401, detail="Usuario o contraseña incorrectos")
    token = auth.crear_sesion(conn, user["id"])
    conn.close()
    return {"token": token, "username": user["username"],
            "nombre_completo": user["nombre_completo"], "rol": user["rol"],
            "permisos": auth.permisos_de(dict(user))}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)):
    return {**user, "permisos": auth.permisos_de(user)}


@app.post("/api/auth/logout")
def logout(authorization: str = Header(None)):
    if authorization and authorization.startswith("Bearer "):
        conn = get_connection()
        conn.execute("DELETE FROM sesion WHERE token = ?", (authorization.split(" ", 1)[1],))
        conn.commit()
        conn.close()
    return {"status": "ok"}


# ---------- LECTURA (cualquier rol autenticado) ----------
@app.get("/api/dashboard/{fecha}")
def dashboard(fecha: str, user: dict = Depends(exige("dashboard"))):
    conn = get_connection()
    dd = ddmmyy(fecha)
    yy = yymmdd(fecha)   # formato comparable cronológicamente
    # Las canceladas no entran ni salen. 'en_casa' ya las dejaba fuera y estas dos no,
    # así que el mismo día podía decir que entraban 6 y que había 4 en casa.
    #
    # Y UNA MUDANZA NO ES NI UNA ENTRADA NI UNA SALIDA. Cuando el huésped pasa de la 6 a
    # la 8 a mitad de estadía, Opera lo manda como dos reservas —un check-out y un
    # check-in— y este día decía que entraba uno y salía otro. No sale del lodge y no
    # llega de ninguna parte: ya está aquí. Ver estadias.py.
    entran = conn.execute(
        f"SELECT * FROM reserva WHERE arr_date = ? AND {VIVA} "
        f"AND {_est.llegada_real()}", (dd,)).fetchall()
    salen = conn.execute(
        f"SELECT * FROM reserva WHERE dep_date = ? AND {VIVA} "
        f"AND {_est.salida_real()}", (dd,)).fetchall()
    en_casa = conn.execute(
        # Se cuenta por fechas de estadía, no por estado: el PMS marca CKIN solo
        # cuando el huésped ya ingresó, así que exigirlo dejaba en cero cualquier
        # día futuro y volvía inútil la planificación.
        #
        # QUIEN SE VA HOY NO ESTÁ EN CASA. La comparación es `>` y no `>=`: el huésped
        # que sale durmió anoche, pero se va en el bote de la mañana y su habitación
        # queda libre. Con `>=` aparecía a la vez en «salen hoy» y en «en casa» —contado
        # dos veces— y el dashboard decía que había más gente en el lodge de la que
        # había. Es la MISMA regla que ya usan el Resumen de operación, la ocupación y
        # el reparto del comedor; esta consulta era la única que se salía.
        f"""SELECT * FROM reserva WHERE res_status != 'CANCELADA'
             AND {sql_fecha('arr_date')} <= ?
             AND (dep_date IS NULL OR {sql_fecha('dep_date')} > ?)""",
        (yy, yy),
    ).fetchall()

    tours = [dict(r) for r in conn.execute(
        f"""SELECT ta.fecha, ta.conf_no, ta.tour_codigo, ta.grupo_operativo, ta.es_privado,
                   tc.horario_inicio, tc.horario_fin, tc.requiere_bote, ta.pax,
                   ta.guia_nombre, ta.bote_nombre, r.nombre_principal, r.room_no
            FROM tour_asignado ta
            JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
            JOIN reserva r ON r.conf_no = ta.conf_no
            WHERE ta.fecha = ? AND {viva()}
            ORDER BY tc.horario_inicio""",
        (fecha,),
    ).fetchall()]
    # El Claro del Bosque no tiene hora en el catálogo porque cambia cada día: la acuerda
    # recepción con el huésped y la escribe en SU itinerario. Sin mirar ahí, esta salida
    # se caía de la línea del día. Ver itinerario.completar_horas.
    itin.completar_horas(conn, tours)
    tours.sort(key=lambda t: (t.get("horario_inicio") or "99:99", t.get("tour_codigo") or ""))

    # LOS AVISOS SON DEL DÍA QUE SE ESTÁ MIRANDO, igual que todo lo demás en esta
    # pantalla. Antes solo los de Opera se acotaban al día y el resto salía entero, de
    # cualquier fecha y aunque ya hubiera pasado: trece avisos de capacidad repartidos
    # por toda la ventana, y entre ellos el de hoy. Lo pidió el lodge —«eliminar las
    # alertas con fechas vencidas y solo mostrar las alertas que el usuario filtre por
    # fechas»— y la regla vive en alertas.py, que es donde se explica cómo se le saca la
    # fecha a un aviso que no tiene columna de fecha.
    del_dia, sin_fecha, alertas_otros_dias = _alertas.repartir(
        conn,
        conn.execute("""SELECT id, tipo, mensaje, referencia_id, referencia_texto
                        FROM alerta WHERE resuelto = 0""").fetchall(),
        fecha)
    alertas = del_dia

    # «ALERTAS DEL DÍA» CUENTA SOLO LAS DEL DÍA. Antes contaba también las que no son de
    # ningún día, y esas no se van nunca: el número de la tarjeta subía y no bajaba más,
    # así que dejaba de querer decir «esto hay que atender hoy». Lo pidió el lodge —«solo
    # mostrar las alertas de la fecha en curso o las seleccionadas, no todas las
    # acumuladas»—.
    #
    # Las que se quitan de ahí no se pierden: casi todas son de UNA reserva y se ven en
    # su ficha, con el ⚠ junto al número en la lista de Reservas. Las que no son de
    # ninguna —un paquete de Opera sin mapear, una sincronización sospechosa— se quedan
    # aquí, rotuladas aparte y FUERA del contador: no hay otra pantalla donde ponerlas.
    duenos = _alertas.de_quien_son(conn, sin_fecha)
    alertas_sueltas = [a for a in sin_fecha if a["id"] not in duenos]
    alertas_en_reservas = len(sin_fecha) - len(alertas_sueltas)

    # Resumen de entradas SINAC cuyo plazo de compra (15 días antes) está vencido o
    # por vencer, para avisarlo en el dashboard sin tener que entrar a esa pantalla.
    hoy_d = reloj.hoy()
    pendientes = conn.execute(
        "SELECT fecha, tour_codigo, pax_total_grupo FROM entrada_sinac WHERE estado != 'COMPRADA'"
    ).fetchall()
    sinac_vencidas, sinac_urgentes = [], []
    for p in pendientes:
        try:
            ft = datetime.date.fromisoformat(p["fecha"])
        except (ValueError, TypeError):
            continue
        if ft < hoy_d:
            continue
        dias = (ft - datetime.timedelta(days=15) - hoy_d).days
        item = {"fecha": p["fecha"], "tour": p["tour_codigo"], "pax": p["pax_total_grupo"], "dias": dias}
        if dias < 0:
            sinac_vencidas.append(item)
        elif dias <= 7:
            sinac_urgentes.append(item)

    # El spa del día. Va con las citas que están vivas —una cancelada no es trabajo— y
    # con las solicitudes contadas aparte: esas son lo que hay que resolver hoy, no lo
    # que hay que atender. Se pidió que el spa se refleje aquí cuando aplique para el día.
    # La habitación es la de la RESERVA, no la copiada al crear la cita: si el huésped
    # se cambió de cuarto, la terapeuta tiene que ir al de ahora.
    citas_hoy = conn.execute(
        """SELECT c.hora, c.minutos, c.estado, c.terapeuta,
                  COALESCE(r.room_no, c.room_no) AS room_no,
                  c.room_no AS room_no_pedida,
                  c.nombre_huesped, c.embarazo, c.cirugia_reciente, c.buceo_24h,
                  s.nombre AS servicio_nombre, c.programa, c.lugar
           FROM spa_cita c
           LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
           LEFT JOIN reserva r ON r.conf_no = c.conf_no
           WHERE c.fecha = ? AND c.estado != 'CANCELADA'
           ORDER BY CASE WHEN c.hora IS NULL THEN 1 ELSE 0 END, c.hora""",
        (fecha,)).fetchall()
    spa_citas = [dict(c) for c in citas_hoy]
    for c in spa_citas:
        # Solo si hay ALGO que revisar. Un aviso vacío en la hoja del día es ruido.
        c["revisar"] = bool(c.get("embarazo") or c.get("cirugia_reciente")
                            or c.get("buceo_24h"))

    conn.close()
    return {
        "fecha": fecha,
        "sinac_vencidas": sinac_vencidas,
        "sinac_urgentes": sinac_urgentes,
        "entran_hoy": [reserva_resumen(r) for r in entran],
        "salen_hoy": [reserva_resumen(r) for r in salen],
        "en_casa": [reserva_resumen(r) for r in en_casa],
        "tours": [dict(t) for t in tours],
        "alertas": [dict(a) for a in alertas],
        "alertas_sueltas": [dict(a) for a in alertas_sueltas],
        "alertas_en_reservas": alertas_en_reservas,
        "alertas_otros_dias": alertas_otros_dias,
        "spa": spa_citas,
        "spa_por_confirmar": len([c for c in spa_citas if c["estado"] == "SOLICITADA"]),
    }


@app.get("/api/resumen-operacion")
def resumen_operacion(fecha: str = None, desde: str = None, hasta: str = None,
                      user: dict = Depends(exige("resumen"))):
    """Resumen pensado para que cada departamento encuentre lo suyo: recepción, cocina,
    housekeeping, guías y transporte.

    De UN DÍA con `fecha`, o de un PERIODO con `desde` y `hasta`. Lo pidió el lodge:
    «necesito activar también la opción de rango de fechas para ver la información total
    entre periodos».
    """
    if desde and hasta:
        return _resumen_del_periodo(desde, hasta)
    if not fecha:
        raise HTTPException(status_code=400,
                            detail="Falta la fecha, o el rango (desde y hasta)")
    return _datos_del_resumen(fecha)


# ---------------------------------------------------------------------------
# Las notas escritas a mano sobre la hoja de operación
# ---------------------------------------------------------------------------
#
# Lo pidió el lodge: «que también sea editable en la parte de notas, ahí mismo [en la
# previsualización] … las notas escritas ahí permanecen solo ahí, no en ninguna otra
# parte de la app». Viven en su propia tabla por eso: ver backend/notas_hoja.py.
#
# SE DEVUELVEN LOS RENGLONES DE LA HOJA, no solo las notas guardadas. La pantalla de
# notas tiene que enseñar una casilla por habitación del día —con el nombre del huésped y
# con lo que la hoja ya dice de él— y quien la abre puede estar mirando cualquier fecha,
# incluso una de dentro de tres meses que la pantalla de atrás no ha cargado nunca.
def _notas_de_la_hoja(fecha):
    import hoja_dia
    import notas_hoja

    conn = get_connection()
    try:
        d = hoja_dia.definicion(conn, fecha, _datos_del_resumen(fecha))
        guardadas = notas_hoja.leer(conn, fecha)
    finally:
        conn.close()

    filas = [{"conf_no": f.get("conf_no"), "hab": f.get("hab"),
              "huesped": f.get("huesped"), "estado": f.get("estado"),
              "nota": f.get("nota_mano") or "",
              # Lo que la hoja ya dice de ese renglón, para no repetirlo a mano —y, desde
              # que se puede corregir, para poder traerlo al cuadro y editarlo.
              "auto": (f.get("notas") or "")[:hoja_dia.TOPE_NOTA_AUTO],
              # Si lo escrito SUSTITUYE a eso en vez de ir delante.
              "reemplaza": bool(f.get("nota_mano_reemplaza"))}
             for f in d["filas"]]

    # Las que quedaron sin renglón: la reserva se canceló, se movió de día o cambió de
    # número. Se devuelven en vez de callarlas porque si no, lo escrito desaparece de la
    # hoja sin que nadie se entere de que sigue ahí guardado — y quien lo escribió
    # pensaría que no se guardó.
    vivas = {str(f["conf_no"]) for f in filas if f["conf_no"]}
    huerfanas = [{"destino": k, "texto": v}
                 for k, v in guardadas["filas"].items() if k not in vivas]

    return {"fecha": fecha, "dia": guardadas["dia"], "filas": filas,
            "huerfanas": huerfanas,
            "actualizado_en": guardadas["actualizado_en"],
            "actualizado_por": guardadas["actualizado_por"],
            "limite_dia": notas_hoja.LIMITE_DIA,
            "limite_fila": notas_hoja.LIMITE_FILA}


@app.get("/api/notas-hoja")
def notas_hoja_leer(fecha: str, habs: str = None,
                    user: dict = Depends(exige("resumen"))):
    """Lo escrito a mano sobre la hoja de un día, con los renglones de esa hoja.

    Con `habs` —el filtro de habitaciones de la vista previa— cada renglón dice si entra
    en él. NO SE QUITAN los que no entran: guardar manda todos los renglones, y uno que
    faltara se guardaría como nota borrada. La pantalla solo los esconde.
    """
    import filtro_habitaciones as _fh
    try:
        filtro = _fh.leer(habs)
    except _fh.FiltroInvalido as e:
        raise HTTPException(status_code=400, detail=f"Filtro de habitaciones: {e}.")
    datos = _notas_de_la_hoja(fecha)
    for f in datos.get("filas", []):
        f["en_filtro"] = _fh.incluye(filtro, f.get("hab"))
    return datos


@app.post("/api/notas-hoja")
def notas_hoja_guardar(payload: dict,
                       user: dict = Depends(exige("resumen", escribir=True))):
    """Guarda las notas de un día. Devuelve la hoja entera, no un «ok».

    Devolver lo guardado y no un acuse sirve para algo concreto: el texto pasa por un
    recorte y una limpieza al guardarse, así que lo que queda en la base puede no ser
    exactamente lo que se escribió. Con el acuse, la pantalla seguiría enseñando lo que
    el usuario tecleó mientras la hoja impresa diría otra cosa.
    """
    import notas_hoja

    fecha = (payload or {}).get("fecha")
    if not fecha:
        raise HTTPException(status_code=400, detail="Falta la fecha.")
    filas = (payload or {}).get("filas") or {}
    if not isinstance(filas, dict):
        raise HTTPException(status_code=400,
                            detail="«filas» tiene que venir como {reserva: texto}.")
    # Los renglones cuya nota SUSTITUYE a la que la hoja ya decía. Van aparte del texto
    # para no tener que inventarse una marca dentro de la cadena, que acabaría saliendo
    # impresa el día que alguien escribiera esos caracteres a propósito.
    reemplazan = (payload or {}).get("reemplazan") or []
    if not isinstance(reemplazan, (list, tuple, set)):
        raise HTTPException(status_code=400,
                            detail="«reemplazan» tiene que venir como una lista.")
    conn = get_connection()
    try:
        notas_hoja.guardar_varias(conn, fecha, dia=(payload or {}).get("dia"),
                                  filas={str(k): v for k, v in filas.items()},
                                  usuario=user.get("username"),
                                  reemplazan={str(x) for x in reemplazan})
    finally:
        conn.close()
    return _notas_de_la_hoja(fecha)


# Cuántos días como mucho. No es una limitación técnica —un día cuesta 7 ms medidos, así
# que un año entero serían dos segundos y medio— sino de sentido: lo que se devuelve
# incluye las listas de cocina y de spa, y un rango de años no se lee, se descarga.
TOPE_DIAS_PERIODO = 400


def _dias_entre(desde, hasta):
    d0 = datetime.date.fromisoformat(desde)
    d1 = datetime.date.fromisoformat(hasta)
    if d1 < d0:
        d0, d1 = d1, d0
    if (d1 - d0).days + 1 > TOPE_DIAS_PERIODO:
        raise HTTPException(
            status_code=400,
            detail=f"El rango no puede pasar de {TOPE_DIAS_PERIODO} días.")
    return [(d0 + datetime.timedelta(days=i)).isoformat()
            for i in range((d1 - d0).days + 1)]


def _resumen_del_periodo(desde, hasta):
    """El resumen de un rango de fechas, sumando DÍA POR DÍA el resumen de cada día.

    SE REUSA EL CÁLCULO DEL DÍA, no se escribe una consulta nueva por periodo. Es la
    misma razón por la que la hoja del día y la pantalla salen de la misma función: dos
    cuentas distintas del mismo número acaban discrepando, y entonces nadie sabe cuál
    creer. Aquí además se puede comprobar: el total del periodo tiene que ser la suma de
    los días que se enseñan debajo, y se enseñan.

    Y cuesta lo que cuesta sumar: medido sobre la base del lodge, 7 ms por día. Un mes
    son 0,2 s.

    LO QUE SE SUMA Y LO QUE NO. Entradas, salidas y desayunos son MOVIMIENTO: se suman y
    el total significa algo. «En casa» no: es cuánta gente hay en un momento dado, y
    sumarlo a lo largo de un mes no da «cuántos hay», da PAX-NOCHE. Se devuelve con ese
    nombre para que nadie lo lea como lo otro, y se devuelve además el día de más
    ocupación, que es el número que de verdad se busca cuando se pregunta «cuánta gente
    hubo».
    """
    fechas = _dias_entre(desde, hasta)
    dias = [_datos_del_resumen(f) for f in fechas]

    def suma(campo):
        return sum(d.get(campo) or 0 for d in dias)

    # --- Puntos de embarque ---
    puntos = {}
    for d in dias:
        for p in d["puntos"]:
            k = puntos.setdefault(p["punto"], {"punto": p["punto"], "entradas": 0,
                                               "salidas": 0, "pax_entradas": 0,
                                               "pax_salidas": 0, "detalle": []})
            for campo in ("entradas", "salidas", "pax_entradas", "pax_salidas"):
                k[campo] += p.get(campo) or 0
            # El detalle lleva SU fecha: en un periodo, «hab. 14 a las 7:10» sin el día
            # no se puede ejecutar ni contrastar.
            k["detalle"] += [dict(x, fecha=d["fecha"]) for x in p.get("detalle") or []]

    # --- Tours, agrupados por código y modalidad ---
    # El privado va aparte del compartido por lo mismo que en el día: son dos salidas
    # distintas, con dos botes, dos guías y dos entradas del parque.
    tours = {}
    for d in dias:
        for t in d["tours"]:
            k = (t["tour_codigo"], t.get("es_privado") or 0)
            fila = tours.setdefault(k, {
                "tour_codigo": t["tour_codigo"], "es_privado": k[1],
                "salidas": 0, "pax_total": 0, "dias": set(),
                "sin_guia": 0, "sin_bote": 0})
            fila["salidas"] += 1
            fila["pax_total"] += t.get("pax_total") or 0
            fila["dias"].add(d["fecha"])
            fila["sin_guia"] += 0 if t.get("guia_nombre") else 1
            fila["sin_bote"] += 0 if t.get("bote_nombre") else 1
    lista_tours = sorted(
        ({**t, "dias": len(t["dias"])} for t in tours.values()),
        key=lambda t: (-t["pax_total"], t["tour_codigo"]))

    # --- Lo que se repite día tras día se dice UNA vez ---
    #
    # Una alergia la trae el huésped mientras está alojado, así que aparece en el resumen
    # de cada uno de sus días. En un mes, la misma persona saldría cinco veces en la
    # lista de cocina y la lista dejaría de poder leerse. Se deja la primera y se guarda
    # entre qué días estuvo.
    def sin_repetir(campo, llave):
        vistos = {}
        for d in dias:
            for x in d.get(campo) or []:
                k = tuple(str(x.get(c) or "") for c in llave)
                if k in vistos:
                    vistos[k]["hasta"] = d["fecha"]
                else:
                    vistos[k] = dict(x, desde=d["fecha"], hasta=d["fecha"])
        return list(vistos.values())

    llave_cocina = ("conf_no", "amenidad", "detalle", "tarea")
    restricciones = sin_repetir("restricciones_cocina", llave_cocina)
    restricciones_salen = sin_repetir("restricciones_cocina_salen", llave_cocina)
    amenidades = sin_repetir("amenidades", ("conf_no", "amenidad", "detalle", "tarea"))

    # El spa y los BT son EVENTOS con fecha propia: no se deduplican, se listan.
    spa, bts, fuera = [], [], []
    for d in dias:
        spa += [dict(c, fecha=d["fecha"]) for c in d.get("spa") or []]
        bts += [dict(b, fecha=d["fecha"]) for b in d.get("bts") or []]
        fuera += [f"{d['fecha']} · {x}" for x in d.get("tours_fuera_por_salida") or []]

    # --- Restaurantes ---
    rest = None
    if any(d.get("restaurantes") for d in dias):
        rest = {"almuerzo_tk": 0, "almuerzo_bosque": 0,
                "cena_tk": 0, "cena_bosque": 0, "avisos": []}
        for d in dias:
            r = d.get("restaurantes") or {}
            for campo in ("almuerzo_tk", "almuerzo_bosque", "cena_tk", "cena_bosque"):
                rest[campo] += r.get(campo) or 0

    # --- El día a día, que es lo que hace auditable el total ---
    por_dia = [{
        "fecha": d["fecha"],
        "total_ingresos": d["total_ingresos"], "pax_ingresos": d["pax_ingresos"],
        "total_salidas": d["total_salidas"], "pax_salidas": d["pax_salidas"],
        "total_en_casa": d["total_en_casa"], "pax_en_casa": d["pax_en_casa"],
        "total_desayunos": d["total_desayunos"], "pax_desayunos": d["pax_desayunos"],
        "tours": len(d["tours"]),
        "pax_tours": sum(t.get("pax_total") or 0 for t in d["tours"]),
        "puntos": {p["punto"]: {"entradas": p["pax_entradas"], "salidas": p["pax_salidas"]}
                   for p in d["puntos"]},
    } for d in dias]

    lleno = max(por_dia, key=lambda x: x["pax_en_casa"]) if por_dia else {}

    return {
        "modo": "periodo",
        "desde": fechas[0], "hasta": fechas[-1], "dias": len(fechas),
        "total_ingresos": suma("total_ingresos"), "pax_ingresos": suma("pax_ingresos"),
        "total_salidas": suma("total_salidas"), "pax_salidas": suma("pax_salidas"),
        "total_desayunos": suma("total_desayunos"),
        "pax_desayunos": suma("pax_desayunos"),
        # NO es «cuántos hay»: es cuántas noches de huésped suma el periodo.
        "habitaciones_noche": suma("total_en_casa"), "pax_noche": suma("pax_en_casa"),
        "dia_mas_lleno": {"fecha": lleno.get("fecha"),
                          "pax": lleno.get("pax_en_casa", 0),
                          "habitaciones": lleno.get("total_en_casa", 0)},
        "puntos": sorted(puntos.values(), key=lambda x: x["punto"]),
        "tours": lista_tours,
        "tours_fuera_por_salida": fuera,
        "restricciones_cocina": restricciones,
        "restricciones_cocina_salen": restricciones_salen,
        "amenidades": amenidades,
        "restaurantes": rest,
        "spa": spa,
        "bts": bts,
        "por_dia": por_dia,
    }


def desayunos_del_dia(conn, fecha):
    """Quién desayuna ese día: el que SALE y el que está EN CASA, sin los que ingresan.

    El que se va desayuna antes del bote —por eso cuenta— y el que llega todavía no está:
    el primer desayuno de una llegada es el del día siguiente.

    ESTÁ EN SU PROPIA FUNCIÓN porque la miran DOS pantallas: el Resumen —de donde sale
    también la hoja del día que circula por WhatsApp— y Restaurantes, que es donde el
    lodge la pidió para el control del salón. Con una consulta copiada en cada una, el día
    que alguien ajustara una el papel diría un número y la pantalla otro, y no habría
    forma de saber cuál creer. Es la misma razón por la que existe _datos_del_resumen.

    Cada fila trae `servido`: si alguien del salón ya marcó que esa habitación desayunó.
    La marca la lee `restaurantes.servidos_del_dia`, que es la MISMA que usan las dos
    listas de la cena — el control del salón es uno solo, con la comida como etiqueta.
    """
    import restaurantes as rest
    dd, yy = ddmmyy(fecha), yymmdd(fecha)
    # A ESTA CONSULTA **NO** SE LE PONE EL FILTRO DE MUDANZA, y es a propósito. Aquí no
    # se pregunta quién viaja sino quién DESAYUNA, y el que se muda desayuna. El día del
    # cambio solo entra la reserva que termina —la que continúa llega hoy y por eso no
    # cumple `arr_date < hoy`—, así que la cuenta ya sale bien: una vez, en la 6, que es
    # donde el huésped amanece. Filtrarla lo dejaría sin desayuno.
    filas = [dict(r) for r in conn.execute(
        f"""SELECT conf_no, room_no, nombre_principal, adl, chl, regimen, dep_date
            FROM reserva
            WHERE res_status != 'CANCELADA' AND (
              dep_date = ? OR ({sql_fecha('arr_date')} < ?
                               AND (dep_date IS NULL OR {sql_fecha('dep_date')} >= ?)))
            ORDER BY """ + _habs.ORDEN, (dd, yy, yy)).fetchall()]
    rest.marcar_quien_ya_vino(conn, fecha, [filas], "DESAYUNO")
    # Lo que SÍ cambia es la etiqueta: al que se muda no hay que correrle el desayuno
    # para que alcance el bote, porque no se va a ningún lado.
    sigue = {c for c, f in _est.mapa(conn).items() if f["siguiente"]}
    for f in filas:
        f["sale_hoy"] = f.get("dep_date") == dd and str(f["conf_no"]) not in sigue
    return filas


def _datos_del_resumen(fecha):
    """El cálculo del resumen, aparte del endpoint.

    Lo usan DOS cosas: la pantalla de Resumen y la hoja del día que se descarga para
    mandarle al staff. Tienen que salir del mismo sitio — si cada una contara por su
    lado, el pantallazo que circula por WhatsApp diría un número y la pantalla otro, y
    nadie sabría cuál creer.
    """
    conn = get_connection()
    dd = ddmmyy(fecha)
    yy = yymmdd(fecha)

    def lista(sql, params=()):
        return [dict(r) for r in conn.execute(sql, params).fetchall()]

    # --- Movimiento de huéspedes ---
    # conf_no viene en las cuatro listas para poder marcar en pantalla las habitaciones
    # que viajan juntas (grupos de agencia y familias con varios cuartos).
    # 'hora_entrada_fija' y 'hora_salida_fija' van en el SELECT porque la regla que
    # calcula la hora del bote las mira: una recogida en otro lodge conserva la hora que
    # acordó recepción en vez de salir dos horas antes. Sin ellas aquí, el Resumen y la
    # hoja del día seguían restando las dos horas mientras Transporte ya no lo hacía —y
    # son dos pantallas de la misma operación. Ver traslados.hora_de_traslado.
    #
    # Y LA MUDANZA NO VIAJA. Estas dos listas son las que arman las corridas de bote y
    # los puntos de embarque: de aquí salen los cupos. Un huésped que pasa de la 6 a la 8
    # apartaba un asiento para una salida que no ocurre y otro para una entrada que
    # tampoco — asientos que alguien más necesitaba ese día. Ver estadias.py.
    ingresos = lista(
        f"""SELECT conf_no, room_no, nombre_principal, adl, chl, arr_time, punto_entrada,
                  hora_entrada_fija, vuelo_entrada, hora_vuelo_entrada, nota_ingreso,
                  notas_libres
           FROM reserva WHERE arr_date = ? AND res_status != 'CANCELADA'
             AND {_est.llegada_real()}
           ORDER BY """ + _habs.ORDEN, (dd,))
    salidas = lista(
        f"""SELECT conf_no, room_no, nombre_principal, adl, chl, punto_salida,
                  hora_salida_fija, vuelo_salida, hora_vuelo_salida, nota_salida
           FROM reserva WHERE dep_date = ? AND res_status != 'CANCELADA'
             AND {_est.salida_real()}
           ORDER BY """ + _habs.ORDEN, (dd,))
    # La cuenta vive en desayunos_del_dia, que es la que mira también Restaurantes.
    desayunos = desayunos_del_dia(conn, fecha)
    en_casa = lista(
        f"""SELECT conf_no, room_no, nombre_principal, adl, chl, punto_salida, dep_date FROM reserva
           WHERE res_status != 'CANCELADA' AND (
             arr_date = ? OR ({sql_fecha('arr_date')} < ?
                              AND (dep_date IS NULL OR {sql_fecha('dep_date')} > ?)))
           ORDER BY """ + _habs.ORDEN, (dd, yy, yy))

    def pax(l):
        return sum((x["adl"] or 0) + (x["chl"] or 0) for x in l)

    # --- Movimiento por punto de embarque (Sierpe / Drake) ---
    # Cada línea trae QUIÉN la lleva. El guía y el bote se asignan en la Agenda de tours
    # («Ingresos y salidas por locación») y se leen aquí por la corrida a la que
    # pertenece cada huésped: fecha + dirección + punto + hora.
    #
    # La hora de la corrida NO es la que se muestra: la que se muestra es la del vuelo,
    # y por Sierpe el PDF no la trae porque el bote sale siempre a la misma. Usando esa
    # para buscar, todos los de Sierpe se quedarían sin guía en pantalla aunque lo
    # tengan asignado. Por eso se pregunta con la MISMA regla que arma las corridas.
    import traslados as _tras
    puestas = _tras.asignaciones(conn, [fecha])
    # La hora que solo trae otra habitación del grupo (la 27 de un grupo sin hora, la 9
    # con ella). Se completa ANTES de todo lo demás: de aquí salen las corridas, los
    # puntos y la hoja del día. Ver traslados.completar_hora_del_grupo.
    _tras.completar_hora_del_grupo(conn, ingresos, True)
    _tras.completar_hora_del_grupo(conn, salidas, False)

    # Dos vuelos a menos de 45 minutos comparten bote y por lo tanto comparten hora. Se
    # resuelve con el día entero delante y con la misma función que arma las corridas.
    def _fija(f, es_entrada):
        return bool(f.get("hora_entrada_fija") if es_entrada else f.get("hora_salida_fija"))

    acordadas = _tras.horas_acordadas(
        [(fecha, "entrada" if t == "entradas" else "salida",
          _tras.normalizar_punto(f.get(c)),
          _tras.hora_de_traslado(f, t == "entradas")[0],
          _fija(f, t == "entradas"))
         for t, filas, c in (("entradas", ingresos, "punto_entrada"),
                             ("salidas", salidas, "punto_salida"))
         for f in filas])

    puntos = {}
    for tipo, filas, campo in (("entradas", ingresos, "punto_entrada"),
                               ("salidas", salidas, "punto_salida")):
        for f in filas:
            p = f.get(campo) or "Sin definir"
            k = puntos.setdefault(p, {"punto": p, "entradas": 0, "salidas": 0,
                                      "pax_entradas": 0, "pax_salidas": 0, "detalle": []})
            k[tipo] += 1
            k[f"pax_{tipo}"] += (f["adl"] or 0) + (f["chl"] or 0)
            hora = f.get("hora_vuelo_entrada") or f.get("arr_time") if tipo == "entradas" \
                   else f.get("hora_vuelo_salida")
            vuelo = f.get("vuelo_entrada") if tipo == "entradas" else f.get("vuelo_salida")

            es_entrada = tipo == "entradas"
            hora_corrida, _ = _tras.hora_de_traslado(f, es_entrada)
            clave_tipo = "entrada" if es_entrada else "salida"
            punto_norm = _tras.normalizar_punto(f.get(campo))
            # La recogida en otro lodge no se junta con nadie: su hora la acordó una
            # persona con el otro operador.
            junta = (None if _fija(f, es_entrada)
                     else acordadas.get((fecha, clave_tipo, punto_norm, hora_corrida)))
            if junta:
                hora_corrida = junta
            puesta = puestas.get((fecha, clave_tipo, punto_norm,
                                  hora_corrida or _tras.SIN_HORA)) or {}

            k["detalle"].append({
                "tipo": "Entrada" if es_entrada else "Salida",
                # EL NÚMERO DE RESERVA, no solo la habitación. La hoja del día empareja
                # cada movimiento con su fila, y el número de habitación se reutiliza: el
                # día que un cuarto cambia de huésped, el que SE VA y el que LLEGA tienen
                # el mismo. Sin esto, la hora de vuelo de uno aparecía en el renglón del
                # otro — que es justo lo que el lodge vio en la hoja del 8 de noviembre.
                "conf_no": f["conf_no"],
                "room_no": f["room_no"], "nombre": f["nombre_principal"],
                "pax": (f["adl"] or 0) + (f["chl"] or 0),
                "hora": hora, "vuelo": vuelo,
                # La hora real del bote, que por Sierpe no viene en el PDF.
                "hora_traslado": hora_corrida,
                "guia": puesta.get("guia_nombre"),
                "bote": puesta.get("bote_nombre"),
            })

    # --- Tours del día (para guías y operación) ---
    #
    # EL DÍA QUE EL HUÉSPED SE VA NO HAY TOUR, salvo los cortos de la mañana que terminan
    # antes de que salga el bote. Lo dio el lodge y el caso que lo destapó fue la hab. 30
    # del 21 de noviembre: PAJAREO de 6:00 a 8:00 y el bote de Sierpe a las 8:00. Salía
    # en la hoja del día como un tour más, contaba para repartir guías, y el huésped
    # estaba en el muelle. La regla vive en validations para que lo que se esconde y lo
    # que se avisa no puedan decir cosas distintas.
    no_caben = _val.tours_del_dia_de_salida_que_no_caben(conn, fecha)
    sin_contar = ""
    if no_caben:
        sin_contar = f" AND ta.id NOT IN ({','.join('?' for _ in no_caben)})"
    tours = lista(
        # 'es_privado' va en el SELECT **y en el GROUP BY**, y las dos cosas hacen falta.
        # Sin él en el GROUP BY, un PNC privado y un PNC compartido del mismo día caían
        # en la misma fila y se sumaban: la hoja decía una salida de 6 pax donde hay dos
        # botes, dos guías y dos entradas del parque. Un tour privado es otra salida.
        f"""SELECT ta.tour_codigo, ta.grupo_operativo, ta.guia_nombre, ta.bote_nombre,
                  COALESCE(ta.es_privado, 0) es_privado,
                  SUM(ta.pax) pax_total, tc.horario_inicio, tc.horario_fin,
                  GROUP_CONCAT(r.room_no) habitaciones,
                  GROUP_CONCAT(ta.conf_no) reservas,
                  -- Los pax de CADA reserva, pegados a ella en la misma pieza para que no
                  -- puedan desalinearse. Los usa el filtro de habitaciones de la vista
                  -- previa para recontar el tour con solo las elegidas. Ver
                  -- filtro_habitaciones.recortar_resumen.
                  GROUP_CONCAT(ta.conf_no || ':' || IFNULL(ta.pax, 0)) pax_reservas
           FROM tour_asignado ta
           JOIN reserva r ON r.conf_no = ta.conf_no
           LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.fecha = ? AND r.res_status != 'CANCELADA'{sin_contar}
           GROUP BY ta.tour_codigo, ta.grupo_operativo, ta.guia_nombre, ta.bote_nombre,
                    COALESCE(ta.es_privado, 0)
           ORDER BY tc.horario_inicio""", (fecha, *no_caben))

    # La hora escrita a mano para los tours que no la tienen en el catálogo. Aquí la
    # salida junta VARIAS habitaciones, así que se mira el itinerario de todas: basta con
    # que una la tenga escrita. Ver itinerario.completar_horas.
    for t in tours:
        t["fecha"] = fecha
    itin.completar_horas(conn, tours,
                         conf_nos=lambda t: str(t.get("reservas") or "").split(","))
    tours.sort(key=lambda t: (t.get("horario_inicio") or "99:99",
                              t.get("tour_codigo") or ""))

    # Lo descartado se devuelve, no se traga. Esconder sin decirlo es justo lo que hace
    # que nadie arregle la reserva: la hoja sale tranquila y el tour sigue mal puesto.
    tours_fuera_por_salida = list(no_caben.values())

    # --- Cocina: restricciones alimentarias de quienes están en el hotel ---
    # El filtro se hace en la base y no en Python: antes se traía la tabla de amenidades
    # COMPLETA (con su JOIN a reservas) y se descartaba casi todo aquí. Con la lista
    # vacía no se consulta nada, porque 'IN ()' no es SQL válido y de todas formas no
    # habría nada que mostrar.
    #
    # El 'ORDER BY a.id' no está por gusto: antes estas filas salían en el orden en que
    # se recorría amenidad_tarea, y al meter el filtro en el WHERE el planificador podría
    # decidir empezar por reservas y devolverlas en otro orden. Se deja escrito para que
    # la hoja del día siga listando lo mismo en el mismo orden. 'id' es el rowid de la
    # tabla, o sea exactamente el orden que salía antes.
    #
    # SE FILTRA POR RESERVA, NO POR HABITACIÓN.
    #
    # Antes se filtraba por número de habitación, y eso traía a la hoja del día las
    # amenidades y alergias de CUALQUIER reserva que hubiera tenido ese cuarto alguna
    # vez. Medido sobre la base real: en la hoja del 5 de septiembre, 65 de las 66
    # restricciones de cocina eran de reservas de enero, marzo y mayo, y una de una
    # reserva cancelada. La hoja quedaba inservible: nadie puede distinguir en ella la
    # alergia del huésped que llega hoy de la de uno que se fue en enero.
    #
    # El número de reserva es lo único que identifica al huésped. La habitación se
    # reutiliza cada pocos días.
    def por_reserva(sql, confs):
        salida = []
        for lote in en_lotes(sorted(c for c in confs if c)):
            marcas = ",".join("?" * len(lote))
            salida += lista(sql.format(marcas=marcas), lote)
        salida.sort(key=lambda x: x["_orden"])
        for x in salida:
            del x["_orden"]          # es solo para ordenar, no es parte del dato
        return salida

    # LA LISTA PRINCIPAL ES SOLO DE QUIENES ESTÁN Y QUIENES ENTRAN.
    #
    # 'en_casa' es exactamente eso: quien llega hoy, más quien ya estaba y NO se va hoy.
    # Antes se le unía 'desayunos', que incluye a los que salen, y la hoja mezclaba
    # habitaciones que a mediodía ya estaban vacías con las que había que atender todo
    # el día. Confundía, que es lo peor que puede hacer una hoja del día.
    confs_en_casa = {x["conf_no"] for x in en_casa}

    # Cocina puede ser UNO de varios departamentos del requerimiento, no solo el
    # principal. Se busca en la lista de departamentos además de en la columna de
    # siempre: sin el EXISTS, una alergia asignada a "Cocina y Recepción" dejaría de
    # aparecer en la hoja de cocina en cuanto Recepción quedara primera.
    SQL_RESTRICCIONES = f"""
        SELECT a.id AS _orden, r.conf_no, r.room_no, r.nombre_principal, a.amenidad,
               a.detalle, a.tarea, a.estado, a.fecha, r.arr_date, a.lugar
        FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no
        WHERE (a.area_responsable = 'Cocina'
               OR EXISTS (SELECT 1 FROM amenidad_area x
                          WHERE x.amenidad_id = a.id AND x.area = 'Cocina'))
          AND {viva()}
          AND a.conf_no IN ({{marcas}})
        ORDER BY a.id"""

    def _de_hoy_para_cocina(fila):
        """Si esta fila le toca a cocina HOY.

        AQUÍ CONVIVEN DOS COSAS QUE NO SE FILTRAN IGUAL, y confundirlas se paga en las
        dos direcciones:

          · Una ALERGIA o una dieta no son de un día: son del huésped, y valen cada
            noche que se sienta a comer. Filtrarlas por fecha las enseñaría solo el día
            de llegada —justo cuando menos falta hacen— y el resto de la estadía cocina
            cocinaría a ciegas. Por eso pasan siempre.
          · Una CENA PRIVADA sí es de una noche concreta. Sin este filtro salía todos
            los días de la estadía, y cocina la veía anunciada cuatro veces seguidas sin
            saber cuál era la buena. Lo reportó el lodge con una foto de la hoja: «eso
            aparece hoy y no es de hoy», la 01 y la 14 con su cena privada en el resumen
            de un día que no era el suyo.

        La noche es la de la amenidad, y la de llegada si todavía no se le asignó
        ninguna: es la misma regla que usan la pantalla de Amenidades y la lista de
        housekeeping de esta misma hoja.
        """
        import restaurantes as _rest_cocina
        if not _rest_cocina.es_cena_privada(fila.get("amenidad"), fila.get("tarea")):
            return True
        cuando = fila.get("fecha") or sql_fecha_py(fila.get("arr_date"))
        return not cuando or cuando == fecha

    restricciones = [x for x in por_reserva(SQL_RESTRICCIONES, confs_en_casa)
                     if _de_hoy_para_cocina(x)]

    # Y aparte, las de quienes SE VAN hoy.
    #
    # No se borran del todo: el huésped que sale DESAYUNA esa mañana, así que cocina
    # todavía le sirve y su alergia sigue importando ese día. Lo que se pidió —y tiene
    # razón— es que no se mezclen con las de todo el día. Van en su propio bloque,
    # etiquetado, para que la hoja principal quede limpia sin perder la información.
    confs_salen = {x["conf_no"] for x in salidas} - confs_en_casa
    restricciones_salen = [x for x in por_reserva(SQL_RESTRICCIONES, confs_salen)
                           if _de_hoy_para_cocina(x)]

    # --- Amenidades a preparar para quienes llegan ese día ---
    confs_ingresan = {x["conf_no"] for x in ingresos}
    # El spa del día, para la hoja que se imprime y se reparte. Con la terapeuta y con
    # la marca de lo que hay que revisar antes de empezar.
    spa_dia = [dict(c) for c in conn.execute(
        """SELECT c.hora, c.minutos, c.estado, c.terapeuta,
                  COALESCE(r.room_no, c.room_no) AS room_no,
                  c.room_no AS room_no_pedida,
                  c.nombre_huesped, c.nota_operacion,
                  c.embarazo, c.cirugia_reciente, c.buceo_24h,
                  s.nombre AS servicio_nombre, c.programa, c.lugar
           FROM spa_cita c
           LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
           LEFT JOIN reserva r ON r.conf_no = c.conf_no
           WHERE c.fecha = ? AND c.estado != 'CANCELADA'
           ORDER BY CASE WHEN c.hora IS NULL THEN 1 ELSE 0 END, c.hora""", (fecha,))]
    for c in spa_dia:
        c["revisar"] = bool(c.get("embarazo") or c.get("cirugia_reciente")
                            or c.get("buceo_24h"))

    # LAS AMENIDADES DEL DÍA SON LAS QUE TOCAN HOY, NO LAS DE QUIEN LLEGA HOY.
    #
    # Antes se listaban todas las pendientes de quien INGRESA, sin mirar nunca la fecha
    # de la amenidad. Con eso, una cena privada que recepción acordó para la tercera
    # noche salía en la hoja del día de la llegada —y volvía a salir cada vez que se
    # miraba ese día— mientras que el día que de verdad tocaba no aparecía en ninguna
    # parte, porque para entonces el huésped ya no «ingresa». Lo reportó el lodge: «en
    # el resumen de hoy aparecen unas cenas privadas que en amenidades fueron hechas
    # para fechas posteriores».
    #
    # ES LA MISMA REGLA QUE YA USA LA PANTALLA DE AMENIDADES —la fecha de la amenidad si
    # la tiene, y la de llegada si no; ver `listar_amenidades`, que lo resuelve con un
    # COALESCE—. Tienen que decir lo mismo: es justo lo que el lodge comparó para
    # encontrar esto, la cena privada puesta para el 19 en una pantalla y saliendo hoy
    # en la otra.
    #
    # Son DOS consultas y no una con OR, por dos motivos: no pueden solaparse (una mira
    # 'fecha = hoy' y la otra 'fecha IS NULL'), y sobre todo porque la segunda va por
    # lotes de reservas — con una sola consulta, un día SIN ingresos no tendría lotes y
    # se perdería también la cena privada que sí toca hoy.
    #
    # 'areas' trae TODOS los departamentos separados por · para que la columna Área de la
    # hoja del día los muestre completos. Antes salía solo el principal, y una tarea que
    # también era de cocina se leía como si fuera solo de housekeeping.
    SQL_AMENIDADES = f"""
        SELECT a.id AS _orden, r.conf_no, r.room_no, r.nombre_principal, a.amenidad,
               a.detalle, a.tarea, a.area_responsable, a.estado, a.fecha,
               (SELECT GROUP_CONCAT(x.area, ' · ') FROM amenidad_area x
                WHERE x.amenidad_id = a.id) AS areas
        FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no
        WHERE a.estado = 'PENDIENTE' AND {viva()} AND {{cuando}}"""

    # 1. Las que tienen puesta ESTA fecha, sean de quien sean: la cena privada de la
    #    tercera noche es de alguien que ese día ya no ingresa, está en casa.
    amenidades = lista(SQL_AMENIDADES.format(cuando="a.fecha = ?"), (fecha,))
    # 2. Y las que no tienen fecha, de quien ingresa hoy. Sin fecha, el día de llegada es
    #    lo único que se sabe —y es a propósito que la cena privada sin noche asignada no
    #    la tenga: ver loader._guardar_amenidades—. Quitarlas de aquí las dejaría sin
    #    ninguna pantalla donde aparecer.
    for lote in en_lotes(sorted(c for c in confs_ingresan if c)):
        marcas = ",".join("?" * len(lote))
        amenidades += lista(
            SQL_AMENIDADES.format(cuando=f"a.fecha IS NULL AND a.conf_no IN ({marcas})"),
            lote)
    amenidades.sort(key=lambda x: x["_orden"])
    for x in amenidades:
        del x["_orden"]          # es solo para ordenar, no es parte del dato
    # Las restricciones alimentarias YA tienen su bloque en esta misma hoja —el de
    # cocina, unas líneas más arriba— así que aquí salían DOS veces. Una hoja del día que
    # repite la misma alergia en dos sitios hace dudar de si son dos personas distintas.
    import restaurantes as _rest_resumen
    amenidades = [a for a in amenidades
                  if not _rest_resumen.es_restriccion_alimentaria(
                      a.get("amenidad"), a.get("tarea"), a.get("detalle"))
                  and not _rest_resumen.es_alergia_no_alimentaria(
                      a.get("amenidad"), a.get("tarea"), a.get("detalle"))]

    # Se calcula ANTES de cerrar la conexión. Estaba dentro del return, o sea después
    # del close, así que siempre fallaba por dentro y _restaurantes_resumen devolvía
    # None sin decir nada: el bloque de restaurantes de esta hoja nunca se mostró.
    resumen_restaurantes = _restaurantes_resumen(conn, fecha)

    # --- Los BT del día ---
    #
    # El «boat transfer» es un viaje de bote EXTRA que pide una reserva a mitad de
    # estadía, normalmente para engancharse con otro operador a una hora concreta.
    # Hasta ahora solo salía en la pantalla de Transporte, y el resumen —que es el papel
    # que circula por WhatsApp la noche antes— no lo mencionaba: quien lee la hoja no
    # tenía forma de saber que esa habitación tiene un bote apartado, ni a qué hora.
    bts = [{
        "conf_no": str(b["conf_no"]), "room_no": b["room_no"],
        "nombre": b["nombre_principal"],
        "pax": (b["adl"] or 0) + (b["chl"] or 0),
        "hora": b["hora"] or "",
        "nota": b["nota"] or "",
        "guia": None, "bote": None, "capitan": None,
    } for b in conn.execute(
        """SELECT e.conf_no, e.fecha, e.hora, e.nota,
                  r.room_no, r.nombre_principal, r.adl, r.chl
           FROM traslado_extra e JOIN reserva r ON r.conf_no = e.conf_no
           WHERE e.fecha = ? AND r.res_status != 'CANCELADA'
           ORDER BY IFNULL(e.hora,'zz'), """ + _habs.ORDEN_R, (fecha,))]
    # Quién lo lleva, con la misma clave que usa Transporte: el BT se guarda con la
    # habitación como «punto», porque es un viaje de esa reserva y no de todos los que
    # coinciden en hora.
    for b in bts:
        puesta = puestas.get((fecha, "extra", str(b["room_no"] or b["conf_no"]),
                              b["hora"] or _tras.SIN_HORA)) or {}
        b["guia"] = puesta.get("guia_nombre")
        b["bote"] = puesta.get("bote_nombre")
        b["capitan"] = puesta.get("capitan_nombre")

    conn.close()
    return {
        "fecha": fecha,
        "bts": bts,
        "total_ingresos": len(ingresos), "pax_ingresos": pax(ingresos),
        "total_salidas": len(salidas), "pax_salidas": pax(salidas),
        "total_desayunos": len(desayunos), "pax_desayunos": pax(desayunos),
        "total_en_casa": len(en_casa), "pax_en_casa": pax(en_casa),
        "ingresos": ingresos, "salidas": salidas,
        "desayunos": desayunos, "en_casa": en_casa,
        "puntos": sorted(puntos.values(), key=lambda x: x["punto"]),
        "tours": tours,
        "tours_fuera_por_salida": tours_fuera_por_salida,
        "restricciones_cocina": restricciones,
        # Las de quienes se van hoy, aparte: solo desayunan.
        "restricciones_cocina_salen": restricciones_salen,
        "amenidades": amenidades,
        "restaurantes": resumen_restaurantes,
        "spa": spa_dia,
    }


def _restaurantes_resumen(conn, fecha):
    """Totales de cada restaurante, para que cocina los vea en la hoja del día."""
    try:
        import restaurantes as rest
        return rest.resumen_dia(conn, fecha)
    except Exception:
        return None


@app.get("/api/ocupacion")
def ocupacion(desde: str, hasta: str, user: dict = Depends(exige("analitica"))):
    """Ocupación día por día: cuántas habitaciones ocupadas, pax y porcentaje.
    Útil para gerencia, y para ver de un vistazo los días fuertes del mes."""
    conn = get_connection()
    # LA CUENTA VIVE EN ocupacion.py, no aquí. La necesita también Proveeduría —el
    # pedido sugerido depende de cuánta gente viene— y con una copia en cada sitio la
    # pantalla de Analítica diría una ocupación y el pedido de bodega se calcularía con
    # otra, sin que nada avisara. Ya pasó cuatro veces en este sistema.
    import ocupacion as _ocu
    dias, total_habitaciones = _ocu.por_dia(conn, desde, hasta)
    conn.close()

    con_datos = [d for d in dias if d["habitaciones"] > 0]
    return {
        "desde": desde, "hasta": hasta,
        "total_habitaciones": total_habitaciones,
        "dias": dias,
        "resumen": {
            "ocupacion_promedio": round(sum(d["porcentaje"] for d in dias) / len(dias)) if dias else 0,
            "noches_habitacion": sum(d["habitaciones"] for d in dias),
            "dia_mas_alto": max(dias, key=lambda d: d["habitaciones"]) if con_datos else None,
            "dia_mas_bajo": min(con_datos, key=lambda d: d["habitaciones"]) if con_datos else None,
            "pax_promedio": round(sum(d["pax"] for d in con_datos) / len(con_datos)) if con_datos else 0,
        },
    }


@app.get("/api/reservas")
def reservas(desde: str = None, hasta: str = None, user: dict = Depends(exige("reservas"))):
    conn = get_connection()
    # LAS CANCELADAS NO SALEN EN RESERVAS. Lo pidió el lodge dos veces: «que no aparezcan
    # del todo». Una reserva caída no es trabajo de nadie, y mezclada con las vivas lo
    # único que hace es que haya que leer el estado de cada fila para saber cuáles
    # cuentan — justo lo que paso con la hab 13 del 8 de noviembre, que salía dos veces.
    #
    # No se BORRAN de la base: la fila se queda, con su estado, y el registro de que
    # existió también. Lo que cambia es que esta pantalla no las lista.
    query = """SELECT r.*, g.confianza, g.confirmado_por_recepcion
               FROM reserva r LEFT JOIN grupo g ON g.id = r.grupo_id
               WHERE r.res_status != 'CANCELADA'"""
    params = ()
    if desde and hasta:
        # SOLO LAS QUE LLEGAN EN EL PERIODO. Lo decidió el lodge el 1 de noviembre.
        #
        # Antes se incluían todas las que "tocaban" el rango —las que llegaban dentro,
        # las que salían dentro y las que estaban en casa todo el periodo—, para no dejar
        # fuera a quien ya estaba hospedado. Pero al elegir UN día la lista salía llena de
        # filas con fecha anterior: el 12 de noviembre devolvía trece, doce de ellas
        # llegadas el 8 y el 11, y ninguna del 12. Desde fuera se lee como que la pantalla
        # arrastra lo viejo, y lo reportaron dos veces.
        #
        # Quién está alojado ese día se sigue viendo en el Dashboard y en el Resumen de
        # operación, que es donde esa pregunta se hace.
        query += f" AND {sql_fecha('r.arr_date')} BETWEEN ? AND ?"
        params = (yymmdd(desde), yymmdd(hasta))
    query += " ORDER BY r.arr_date, r.room_no"
    rows = conn.execute(query, params).fetchall()

    # Las amenidades de todas las reservas en UNA consulta, en vez de una consulta por
    # reserva. Con 780 reservas eran 781 consultas; ahora son 2. El orden dentro de cada
    # reserva se mantiene igual que antes: 'id' es el rowid de amenidad_tarea, que es el
    # orden en que las devolvía la consulta de una sola reserva.
    por_reserva = agrupar_por(
        conn,
        """SELECT conf_no, amenidad, tarea, area_responsable, estado
           FROM amenidad_tarea WHERE conf_no IN ({marcas}) ORDER BY id""",
        [r["conf_no"] for r in rows])

    # CUÁNTOS AVISOS ABIERTOS TIENE CADA UNA, para el ⚠ junto al número. Es un número, no
    # el texto: el texto se lee al abrir la ficha, que es lo que el signo invita a hacer.
    # Ver alertas.de_quien_son — a quién pertenece un aviso se decide en un solo sitio.
    avisos = _alertas.cuantos_por_reserva(conn)

    result = []
    for r in rows:
        d = dict(r)
        d["amenidades"] = por_reserva.get(r["conf_no"], [])
        d["avisos"] = avisos.get(str(r["conf_no"]), 0)
        result.append(d)
    conn.close()
    return result


MAXIMO_DE_LA_BUSQUEDA = 20


@app.get("/api/reservas/buscar")
def buscar_reservas(q: str = "", limite: int = MAXIMO_DE_LA_BUSQUEDA,
                    user: dict = Depends(exige("reservas"))):
    """Busca reservas vivas por habitación, nombre o número, sin mirar la fecha.

    PARA QUÉ. La pantalla de Reservas lista lo que llega en el rango elegido, y ligar
    habitaciones solo ofrece eso. Lo reportó el lodge: «solo me permite ligar las
    habitaciones de ingreso del mismo día, pero necesito ligar habitaciones con distintos
    días de entrada —ayer ingresó una y hoy otra pero son familia y van ligadas—; el tema
    es que tampoco quiero que aparezcan todas las reservas existentes porque se vería muy
    cargado».

    O sea: ni la lista del día sola, ni la lista entera. Se busca, y aparecen las pocas
    que contestan a lo que se escribió.

    SE PIDEN AL MENOS DOS LETRAS. Con una, «1» devuelve media base y volvemos a la lista
    cargada que el lodge no quiere; además escribir una letra es algo que pasa de camino a
    escribir dos, así que buscar con una sola es trabajo que nadie pidió.

    EL ORDEN ES POR CERCANÍA EN EL TIEMPO, no alfabético ni por número de cuarto: el caso
    real es «ayer y hoy», así que lo que se busca casi siempre está a un par de días. Una
    lista ordenada por habitación pondría la reserva de marzo antes que la de ayer.

    LAS CANCELADAS NO SALEN, como en el resto de la pantalla: ligar a una reserva caída
    es crear un grupo con un fantasma dentro.
    """
    texto = " ".join(str(q or "").split())
    if len(texto) < 2:
        return []
    limite = max(1, min(int(limite or MAXIMO_DE_LA_BUSQUEDA), 50))
    como = f"%{texto}%"
    # La fecha guardada es 'DD-MM-YY'; aquí se arma la ISO para poder restarla de hoy.
    iso_llegada = ("('20'||substr(r.arr_date,7,2)||'-'||substr(r.arr_date,4,2)"
                   "||'-'||substr(r.arr_date,1,2))")
    conn = get_connection()
    try:
        filas = [dict(x) for x in conn.execute(
            f"""SELECT r.conf_no, r.room_no, r.nombre_principal, r.arr_date, r.dep_date,
                       r.res_status, r.grupo_id
                  FROM reserva r
                 WHERE r.res_status != 'CANCELADA'
                   AND (r.room_no = ? OR r.room_no LIKE ?
                        OR r.nombre_principal LIKE ? OR r.conf_no LIKE ?)
                 ORDER BY ABS(julianday({iso_llegada}) - julianday('now')), r.room_no
                 LIMIT ?""",
            (texto, f"{texto}%", como, f"{texto}%", limite))]
    finally:
        conn.close()
    return filas


# ---------------------------------------------------------------------------
# Proveeduría
# ---------------------------------------------------------------------------

@app.get("/api/proveeduria")
def proveeduria_existencias(departamento: str = None, q: str = None,
                            user: dict = Depends(exige("proveeduria"))):
    """Las existencias: el general, o el inventario de un departamento.

    CADA DEPARTAMENTO LLEVA EL SUYO, además del general — es como trabaja el lodge y como
    está armada la hoja. La diferencia entre las dos vistas no es un filtro: el general
    es UNA fila por producto con sus bodegas sumadas, y el de un departamento es lo que
    hay en esa bodega. Las dos salen de la misma función, ver proveeduria.existencias.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        filas = pv.existencias(conn, departamento=departamento, buscar=q)
        # El mínimo y el máximo de ESA bodega, pegados a cada fila: es donde alguien
        # mira «cuánto hay» y piensa «y cuánto debería haber». Pedirlo en otra pantalla
        # haría que no se pusieran nunca — y seis de las once bodegas no los tienen.
        if departamento:
            niveles = pv.niveles_de(conn, departamento)
            for f in filas:
                n = niveles.get(f["codigo"]) or {}
                f["minimo"] = n.get("minimo")
                f["maximo"] = n.get("maximo")
                f["nivel_origen"] = n.get("origen")
        return {
            "departamento": departamento or "",
            "departamentos": pv.departamentos(conn),
            "filas": filas,
            "resumen": pv.resumen(filas),
            # Lo que hay que revisar viaja SIEMPRE con las existencias y no en su propia
            # llamada: son cifras que están mal y la pantalla que las enseña tiene que
            # poder decirlo en el mismo sitio donde las enseña.
            "revisiones": pv.revisiones(conn),
            # LAS CIFRAS QUE VAN EN LAS PESTAÑAS. Un botón con número se mira; uno sin
            # número se ignora. «Órdenes de compra» no dice si hay que entrar; «Órdenes
            # de compra · 73 esperando» sí.
            "compras": {
                "esperando": pv.cuantas_ordenes(conn, pendientes=True),
                "reclamos": len(pv.reclamos(conn)["ordenes"]),
            },
        }
    finally:
        conn.close()


@app.get("/api/proveeduria/productos")
def proveeduria_buscar_productos(q: str = "", departamento: str = None, limite: int = 15,
                                 user: dict = Depends(exige("proveeduria"))):
    """Busca en el CATALOGO, diciendo cuánto hay de cada uno en esa bodega.

    Se busca en el catálogo y no en las existencias porque para sacar o ajustar hace
    falta llegar también a lo que está en cero: un producto que se acabó sigue
    existiendo, y es justo el que hay que poder ajustar cuando aparece una caja olvidada.

    Van las dos cosas juntas —qué es y cuánto hay aquí— porque quien escribe una salida
    necesita ver lo que queda antes de poner la cantidad, y pedirlo en dos pasos haría
    que no lo mirara.
    """
    import proveeduria as pv
    texto = " ".join(str(q or "").split())
    if len(texto) < 2:
        return {"productos": []}
    conn = get_connection()
    try:
        aguja = f"%{texto.upper()}%"
        filas = [dict(r) for r in conn.execute(
            """SELECT codigo, descripcion, unidad, departamento, valor_unitario
                 FROM pv_producto
                WHERE activo = 1 AND (UPPER(descripcion) LIKE ? OR codigo LIKE ?)
                ORDER BY descripcion LIMIT ?""",
            (aguja, f"{texto.upper()}%", max(1, min(limite, 50))))]
        if departamento and filas:
            hay = {f["codigo"]: f["stock"] for f in
                   pv.existencias(conn, departamento=departamento)}
            for f in filas:
                f["stock"] = hay.get(f["codigo"], 0)
        return {"productos": filas}
    finally:
        conn.close()


@app.post("/api/proveeduria/movimiento")
def proveeduria_registrar(payload: dict,
                          user: dict = Depends(exige("proveeduria", escribir=True))):
    """Registra una salida interna, una merma o un ajuste de inventario.

    Es lo que se hace a diario: el restaurante saca producto de bodega, se tira algo que
    se dañó, o se cuenta un estante y el sistema no decía eso.

    EL AJUSTE SE ESCRIBE COMO LO CONTADO, no como la diferencia: quien cuenta tiene
    delante doce latas, no «menos tres». Ver proveeduria.registrar.

    LOS AVISOS SE DEVUELVEN Y NO BLOQUEAN. Una salida que deja la bodega en negativo se
    anota igual y se señala: en la hoja del lodge hay 53 negativos vivos, y bloquear
    haría que el primer día alguien no pudiera registrar una salida real y volviera al
    Excel.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        doc, avisos = pv.registrar(
            conn,
            tipo=payload.get("tipo"),
            departamento=payload.get("departamento"),
            lineas=payload.get("lineas") or [],
            fecha=(payload.get("fecha") or "").strip() or None,
            observaciones=payload.get("observaciones") or "",
            solicitado_por=payload.get("solicitado_por") or "",
            usuario=user.get("usuario"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "documento": doc, "avisos": avisos}


@app.get("/api/proveeduria/movimientos")
def proveeduria_movimientos(departamento: str = None, limite: int = 40,
                            user: dict = Depends(exige("proveeduria"))):
    """Los últimos movimientos, con su origen a la vista."""
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"documentos": pv.documentos(conn, limite=max(1, min(limite, 200)),
                                            departamento=departamento)}
    finally:
        conn.close()


@app.delete("/api/proveeduria/movimiento/{doc_id}")
def proveeduria_anular(doc_id: int,
                       user: dict = Depends(exige("proveeduria", escribir=True))):
    """Borra un movimiento registrado desde aquí.

    Quien anota una salida de 100 donde eran 10 lo nota en el momento, y lo que necesita
    es quitarla. Los de la hoja no se tocan: los manda la hoja.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", **pv.anular(conn, doc_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.get("/api/proveeduria/revisiones.xlsx")
def proveeduria_revisiones_excel(user: dict = Depends(exige("proveeduria"))):
    """Lo que hay que revisar, en Excel, para trabajarlo al lado de la bodega.

    No lo arregla el sistema: son decisiones de proveeduría. Dejarlo solo en pantalla es
    pedirle a alguien que lo copie a mano, y entonces no se hace.
    """
    import proveeduria as pv
    import proveeduria_excel as pvx
    conn = get_connection()
    try:
        buf = pvx.excel_de_revisiones(pv.revisiones(conn))
    finally:
        conn.close()
    return Response(
        content=buf.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":
                 'attachment; filename="Proveeduria_por_revisar.xlsx"'})


@app.post("/api/proveeduria/nivel")
def proveeduria_guardar_nivel(payload: dict,
                              user: dict = Depends(exige("proveeduria",
                                                         escribir=True))):
    """Pone el mínimo y el máximo de un producto en una bodega.

    Hace falta porque la hoja no los tiene todos: de las once bodegas, solo cuatro traen
    niveles, y sin ellos el pedido sugerido no puede decir nada de las otras seis. Hasta
    ahora la única forma de ponerlos era editar el Excel y reimportar.

    Los dos vacíos BORRAN el nivel: «sin nivel» y «nivel cero» no son lo mismo.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        nivel = pv.guardar_nivel(conn,
                                 codigo=payload.get("codigo"),
                                 departamento=payload.get("departamento"),
                                 minimo=payload.get("minimo"),
                                 maximo=payload.get("maximo"),
                                 usuario=user.get("usuario"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "nivel": nivel}


@app.get("/api/proveeduria/consumo")
def proveeduria_consumo(departamento: str = None, dias: int = 7,
                        desde: str = None, hasta: str = None,
                        user: dict = Depends(exige("proveeduria"))):
    """Qué se gastó, por cuánta gente, y cómo va contra el periodo anterior.

    Cierra el círculo que abrió el pedido sugerido: aquella cuenta predice con la gente
    que viene, y esta mira hacia atrás y dice cuánto costó de verdad cada huésped-noche.
    La cifra que importa no es el total —una semana llena gasta más y eso no dice nada—
    sino el total POR PERSONA, que es lo que se puede comparar entre semanas.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return pv.consumo(conn, desde=desde, hasta=hasta,
                          dias=max(1, min(int(dias or 7), 180)),
                          departamento=departamento)
    finally:
        conn.close()


@app.get("/api/proveeduria/sugerido")
def proveeduria_sugerido(departamento: str = None, dias: int = 7,
                         desde: str = None, hasta: str = None,
                         user: dict = Depends(exige("proveeduria"))):
    """Qué conviene pedir, calculado con la OCUPACIÓN REAL de esos días.

    Es lo único de proveeduría que la hoja de cálculo no podía hacer: ahí la ocupación
    es un número escrito a mano, y el día que nadie lo actualiza el pedido sale con la
    de la semana pasada. La ocupación sale de la misma función que la pantalla de
    Analítica — ver ocupacion.py.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return pv.pedido_sugerido(conn, departamento=departamento,
                                  desde=desde, hasta=hasta,
                                  dias=max(1, min(int(dias or 7), 60)))
    finally:
        conn.close()


# ---------- La orden de compra ----------

@app.get("/api/proveeduria/compras")
def proveeduria_compras(estado: str = None, desde: str = None, hasta: str = None,
                        pendientes: bool = False, limite: int = 60,
                        user: dict = Depends(exige("proveeduria"))):
    """Las órdenes de compra, con proveedores y cuentas para poder armar una nueva.

    `desde`/`hasta` acotan por la fecha de la orden y `pendientes` deja solo las que
    esperan mercadería. La pantalla abre en el día; sin filtro son 493 órdenes, una lista
    que nadie lee.

    Va también `conteo`, que es lo que hay FUERA del filtro: un día sin órdenes se lee
    igual que «no hay órdenes» si la pantalla no puede decir cuántas hay en otras fechas.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        ordenes = pv.ordenes(conn, estado=estado, desde=desde, hasta=hasta,
                             pendientes=pendientes, limite=limite)
        # Si el corte dejó órdenes fuera DE ESTE MISMO filtro. Sin esto la lista se corta
        # en silencio y parece completa. Con `estado` no se puede contar en SQL —se
        # deriva de las líneas— así que lo único cierto es si se llegó al tope.
        cuantas = pv.cuantas_ordenes(conn, desde=desde, hasta=hasta,
                                     pendientes=pendientes)
        return {
            "ordenes": ordenes,
            "filtro": {"desde": desde, "hasta": hasta, "pendientes": pendientes},
            "conteo": pv.conteo_de_ordenes(conn),
            "hay_mas": (len(ordenes) >= limite if estado else cuantas > len(ordenes)),
            # EL CAMINO, desde el servidor. La pantalla lo pinta pero no lo decide: con
            # la lista escrita también en el navegador, el día que se agregue un paso
            # habría que acordarse de cambiarla en dos sitios.
            "camino": list(pv.ESTADOS),
            # CÓMO SE LLAMA CADA ESTADO, desde el servidor y por lo mismo que el camino:
            # escrito también en el navegador, agregar o quitar un estado obligaba a
            # acordarse de dos sitios. Y no pasó — «En Hacienda» no estaba en la pantalla,
            # así que una orden verificada en Hacienda se enseñaba como «solicitada».
            "etiquetas": dict(pv.ETIQUETA_DE_ESTADO),
            # 'puedo' dice si ESTE usuario puede dar ese paso. Va desde aquí para que la
            # pantalla no enseñe un botón que al tocarlo contesta que no: en esta misma
            # pantalla ya hubo un botón de recibir que estaba puesto y muerto, y lo que
            # enseña un botón así es a desconfiar de todos los demás.
            "pasos": [{"paso": p, "que_es": pv.QUE_ES_CADA_PASO[p],
                       "puedo": auth.puede(user, pv.PERMISO_DE_CADA_PASO[p],
                                           escribir=True)}
                      for p in pv.PASOS],
            # POR LA MISMA FUNCIÓN QUE LA FICHA DE UN PRODUCTO. Escrita dos veces, una de
            # las dos listas se queda sin el proveedor que la otra sí enseña — y «activo
            # = 1» ya dejaba fuera, sin error, a las filas con el activo en nulo.
            "proveedores": pv.proveedores(conn),
            "cuentas": [dict(r) for r in conn.execute(
                "SELECT id, codigo FROM pv_cuenta ORDER BY codigo")],
            "config": pv.cargar_config(),
            # Las órdenes que esta persona empezó y no terminó. Ver pv.borradores_de_compra.
            "borradores": pv.borradores_de_compra(conn, _quien_escribe(user)),
        }
    finally:
        conn.close()


def _quien_escribe(user):
    return (user or {}).get("usuario") or (user or {}).get("username") or ""


@app.post("/api/proveeduria/borradores")
def proveeduria_guardar_borrador(payload: dict,
                                 user: dict = Depends(exige("proveeduria", escribir=True))):
    """Guarda lo que se está armando en la ventana de «Nueva orden», mientras se escribe.

    Sin `id` crea el borrador; con `id` lo actualiza si es de quien escribe."""
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", "borrador": pv.guardar_borrador_compra(
            conn, _quien_escribe(user), payload.get("datos") or {},
            borrador_id=payload.get("id"))}
    finally:
        conn.close()


@app.delete("/api/proveeduria/borradores/{borrador_id}")
def proveeduria_borrar_borrador(borrador_id: int,
                                user: dict = Depends(exige("proveeduria", escribir=True))):
    import proveeduria as pv
    conn = get_connection()
    try:
        if not pv.borrar_borrador_compra(conn, _quien_escribe(user), borrador_id):
            raise HTTPException(status_code=404, detail="Ese borrador ya no está")
        return {"status": "ok"}
    finally:
        conn.close()


@app.post("/api/proveeduria/compras")
def proveeduria_crear_compra(payload: dict,
                             user: dict = Depends(exige("proveeduria", escribir=True))):
    """Arma una orden de compra. Nace «Solicitado» y NO suma stock todavía.

    Es lo único de proveeduría que no mueve el inventario al escribirlo: se pide, se
    manda al proveedor, y la mercadería aparece en bodega cuando llega.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        orden = pv.crear_orden_compra(
            conn,
            proveedor_id=payload.get("proveedor_id"),
            departamento=payload.get("departamento"),
            lineas=payload.get("lineas") or [],
            fecha=(payload.get("fecha") or "").strip() or None,
            solicitado_por=payload.get("solicitado_por") or "",
            observaciones=payload.get("observaciones") or "",
            usuario=user.get("usuario"),
            cuenta_id=payload.get("cuenta_id"))
        # EL BORRADOR SE VA CON LA ORDEN QUE SALIÓ DE ÉL, y solo si salió: si la orden
        # rebota, lo escrito sigue guardado para corregirlo.
        if payload.get("borrador_id"):
            pv.borrar_borrador_compra(conn, _quien_escribe(user), payload["borrador_id"])
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "orden": orden}



@app.post("/api/proveeduria/compras/lote")
def proveeduria_crear_compras_en_lote(payload: dict,
                                      user: dict = Depends(exige("proveeduria",
                                                                 escribir=True))):
    """Genera varias órdenes del pedido sugerido, una por proveedor y bodega.

    NACEN SOLICITADAS: son borradores. No sale nada al proveedor hasta que alguien abra
    cada una, la revise y la marque como enviada — y por eso no existe un endpoint que
    las mande todas de una vez.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        hecho = pv.crear_ordenes_en_lote(conn, payload.get("grupos") or [],
                                         usuario=user.get("usuario"))
    finally:
        conn.close()
    return {"status": "ok", **hecho}


@app.get("/api/proveeduria/compras/{doc_id}")
def proveeduria_ver_compra(doc_id: int, user: dict = Depends(exige("proveeduria"))):
    import proveeduria as pv
    conn = get_connection()
    try:
        orden = pv.orden(conn, doc_id)
        if not orden:
            raise HTTPException(status_code=404, detail="Esa orden no existe")
        return orden
    finally:
        conn.close()


@app.post("/api/proveeduria/compras/{doc_id}/pedida")
def proveeduria_marcar_pedida(doc_id: int,
                              user: dict = Depends(exige("proveeduria", escribir=True))):
    """De «Solicitado» a «Pendiente de Ingreso»: ya se le mandó al proveedor."""
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", "orden": pv.marcar_pedida(conn, doc_id)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.delete("/api/proveeduria/compras/{doc_id}")
def proveeduria_borrar_orden(doc_id: int,
                             user: dict = Depends(exige("proveeduria", escribir=True))):
    """Borra una orden de compra generada por error.

    El sugerido genera EN LOTE —un botón y nacen varias—, así que una tanda equivocada
    sin forma de deshacerla se quedaba ensuciando los pendientes y el «en camino» de cada
    bodega, que es justo lo que hace que después no se pida lo que sí falta.

    Lo que no se puede borrar y por qué está en `pv.borrar_orden`.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        borrada = pv.borrar_orden(conn, doc_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "borrada": borrada}


@app.get("/api/proveeduria/limpieza")
def proveeduria_limpieza_previa(hasta: str, incluir_hoja: bool = False,
                                user: dict = Depends(exige("proveeduria", escribir=True))):
    """Qué se llevaría la limpieza de arranque, sin tocar nada.

    Va antes de cualquiera de las dos acciones de abajo porque las dos son
    irreversibles, y «se borraron 184 órdenes» no se puede revisar después.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return pv.limpieza_previa(conn, hasta, incluir_hoja=incluir_hoja)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/limpieza/lineas")
def proveeduria_cerrar_lineas_viejas(payload: dict,
                                     user: dict = Depends(exige("proveeduria", escribir=True))):
    """Quita las líneas que quedaron a medio camino en órdenes viejas.

    LA LIMPIEZA SEGURA: no toca ni una unidad de inventario —solo «Recibido» cuenta como
    existencias— pero saca del «en camino» las compras que nunca van a llegar, que es lo
    que hace que el pedido sugerido deje de pedir cosas que sí faltan.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok",
                "resultado": pv.cerrar_lineas_viejas(
                    conn, (payload or {}).get("hasta"), usuario=user.get("usuario"))}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/limpieza/ordenes")
def proveeduria_borrar_ordenes_viejas(payload: dict,
                                      user: dict = Depends(exige("proveeduria", escribir=True))):
    """Borra órdenes de compra anteriores a una fecha. Irreversible.

    Los dos frenos —las recibidas y las de la hoja— y por qué se pueden soltar están en
    `pv.borrar_ordenes_anteriores`. Aquí lo único que se agrega es que hay que pedirlo:
    ninguno de los dos se suelta por omisión.
    """
    import proveeduria as pv
    payload = payload or {}
    conn = get_connection()
    try:
        return {"status": "ok",
                "resultado": pv.borrar_ordenes_anteriores(
                    conn, payload.get("hasta"),
                    incluir_hoja=bool(payload.get("incluir_hoja")),
                    incluir_recibidas=bool(payload.get("incluir_recibidas")),
                    usuario=user.get("usuario"))}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/compras/{doc_id}/paso")
def proveeduria_avanzar_paso(doc_id: int, payload: dict,
                             user: dict = Depends(exige("proveeduria", escribir=True))):
    """Da un paso de la trazabilidad: facturada, verificada en Hacienda, o recibida.

    UNA COMPRA EXTERNA PASA POR TRES MANOS antes de ser inventario —la factura, el filtro
    de Hacienda y la bodega del lodge— y hasta ahora el sistema solo guardaba la última.
    Cada paso deja escrito quién, cuándo y cuánto se contó, que es lo que después
    sustenta la nota de crédito si faltó algo.
    """
    import proveeduria as pv

    # EL PERMISO DEL PASO, antes de tocar nada. No puede ir en el Depends de arriba
    # porque cuál es el paso viene en el cuerpo de la petición, y el Depends se resuelve
    # antes de leerlo.
    paso = payload.get("paso")
    permiso = pv.PERMISO_DE_CADA_PASO.get(paso)
    if permiso and not auth.puede(user, permiso, escribir=True):
        raise HTTPException(
            status_code=403,
            detail=(f"No tenés permiso para el paso «{paso}». Lo da el administrador "
                    "desde la pantalla de Usuarios."))

    conn = get_connection()
    try:
        orden, avisos = pv.avanzar_paso(
            conn, doc_id,
            paso=payload.get("paso"),
            lineas=payload.get("lineas"),
            factura=payload.get("factura"),
            observaciones=payload.get("observaciones") or "",
            usuario=user.get("usuario"),
            # EL PRECIO CORREGIDO AL RECIBIR, ¿va también a la ficha del catálogo? Por
            # omisión sí: es lo que hace que «precio actualizado» signifique algo, porque
            # el inventario se valora con el de la ficha. La pantalla deja desmarcarlo
            # cuando el precio de hoy es de una vez y no el nuevo de verdad.
            actualizar_fichas=payload.get("actualizar_fichas", True))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    # 'paso_dado' es a qué paso hay que colgarle la prueba, y viene vacío cuando el paso
    # no se dio. La pantalla sube la foto justo después, con ese número.
    return {"status": "ok", "orden": orden, "avisos": avisos,
            "paso_id": orden.get("paso_dado")}


@app.get("/api/proveeduria/reclamos")
def proveeduria_reclamos(user: dict = Depends(exige("proveeduria"))):
    """Las órdenes a las que les faltó mercadería y nadie ha cerrado todavía.

    Es la lista que no existía: lo que no llegaba se descubría abriendo órdenes de una en
    una, o sea que no se descubría y se pagaba completo.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return pv.reclamos(conn)
    finally:
        conn.close()


@app.post("/api/proveeduria/compras/{doc_id}/credito")
def proveeduria_registrar_credito(doc_id: int, payload: dict,
                                  user: dict = Depends(exige("proveeduria",
                                                             escribir=True))):
    """Cierra el faltante de una orden: con la nota de crédito, o asumiéndolo.

    La nota la emite el proveedor fuera de este sistema —es un documento fiscal suyo—;
    aquí se anota cuál fue y se aplica el rebajo a lo que el lodge debe por esa orden.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        orden = pv.registrar_credito(
            conn, doc_id,
            tipo=payload.get("tipo") or "NOTA",
            numero=payload.get("numero"),
            fecha=(payload.get("fecha") or "").strip() or None,
            monto=payload.get("monto"),
            # QUÉ SE ACREDITA Y CUÁNTO, en cantidades. Lo pidió el lodge: el monto sale
            # de multiplicar por el precio, y lo hace el servidor.
            lineas=payload.get("lineas"),
            motivo=payload.get("motivo") or "",
            usuario=user.get("usuario"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "orden": orden, "paso_id": orden.get("paso_dado")}


@app.post("/api/proveeduria/pasos/{paso_id}/adjunto")
async def proveeduria_subir_adjunto(paso_id: int, file: UploadFile = File(...),
                                    titulo: str = Form(None),
                                    user: dict = Depends(exige("proveeduria",
                                                               escribir=True))):
    """La prueba digital de un paso: la factura, la foto de lo que llegó.

    SE SUBE DESPUÉS DE DAR EL PASO y no antes, a propósito. El paso se da en el muelle y
    a veces la señal no da; exigir la foto para poder marcarlo sería conseguir que nadie
    marque el paso. Si la subida falla, el paso ya quedó — que es lo que de verdad pasó.
    """
    import proveeduria_adjuntos as pva

    datos = await file.read()
    conn = get_connection()
    try:
        fila = pva.guardar(conn, paso_id, datos, titulo=titulo,
                           quien=user.get("usuario"))
    except pva.AdjuntoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    fila.pop("archivo", None)   # la ruta es de dentro del servidor
    return {"status": "ok", "adjunto": fila}


@app.get("/api/proveeduria/adjuntos/{adjunto_id}")
def proveeduria_ver_adjunto(adjunto_id: int,
                            user: dict = Depends(exige("proveeduria"))):
    """Devuelve la prueba para enseñarla. Ver un paso no es poder tocarlo."""
    import proveeduria_adjuntos as pva
    from fastapi.responses import FileResponse

    conn = get_connection()
    try:
        fila = pva.fila(conn, adjunto_id)
    finally:
        conn.close()
    if not fila:
        raise HTTPException(status_code=404, detail="Esa prueba no existe")
    ruta = pva.ruta_de(fila)
    if not ruta:
        # LA FILA EXISTE Y EL ARCHIVO NO. Se dice en vez de devolver un 404 pelado: no
        # es que nadie lo subiera, es que el archivo se perdió — y eso hay que saberlo.
        raise HTTPException(
            status_code=410,
            detail="La prueba está anotada pero el archivo ya no está en el disco.")
    return FileResponse(ruta, media_type=pva.tipo_de(fila))


@app.delete("/api/proveeduria/adjuntos/{adjunto_id}")
def proveeduria_borrar_adjunto(adjunto_id: int,
                               user: dict = Depends(exige("proveeduria",
                                                          escribir=True))):
    """Quita una prueba mal subida. El paso NO se toca: sigue dado."""
    import proveeduria_adjuntos as pva
    conn = get_connection()
    try:
        if not pva.borrar(conn, adjunto_id):
            raise HTTPException(status_code=404, detail="Esa prueba no existe")
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/proveeduria/compras/{doc_id}/recibir")
def proveeduria_recibir(doc_id: int, payload: dict = None,
                        user: dict = Depends(exige("proveeduria", escribir=True))):
    """Da por recibidas unas líneas. RECIBIR ES LO QUE SUMA EL STOCK.

    Se puede recibir a medias, y es el caso normal: el bote trae lo que cabe y el resto
    queda para el viaje siguiente.
    """
    import proveeduria as pv
    payload = payload or {}
    conn = get_connection()
    try:
        orden, avisos = pv.recibir(conn, doc_id,
                                   lineas_ids=payload.get("lineas"),
                                   factura=payload.get("factura"),
                                   usuario=user.get("usuario"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "orden": orden, "avisos": avisos}


@app.get("/api/proveeduria/compras/{doc_id}/pdf")
def proveeduria_pdf_compra(doc_id: int, user: dict = Depends(exige("proveeduria"))):
    """El papel que recibe el proveedor."""
    import proveeduria as pv
    import proveeduria_pdf as pvpdf
    conn = get_connection()
    try:
        orden = pv.orden(conn, doc_id)
        if not orden:
            raise HTTPException(status_code=404, detail="Esa orden no existe")
        buf = pvpdf.generar(orden, pv.cargar_config())
    finally:
        conn.close()
    nombre = f"Orden_de_compra_{orden['numero']}.pdf"
    return Response(
        content=buf.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


# ---------------------------------------------------------------------------
# El envío automático de órdenes: lo hace un script de Google, no este servidor
# ---------------------------------------------------------------------------
# POR QUÉ ASÍ. La hoja de Excel del lodge mandaba las órdenes sola porque su script
# corría DENTRO de un programa que ya tenía la sesión de correo abierta. Esta aplicación
# no: el navegador no puede adjuntar un archivo a un correo, y el servidor no tiene —ni
# debería tener— la contraseña de ninguna cuenta del lodge.
#
# Así que se reproduce exactamente aquello: un script en una cuenta de Google del lodge
# le pide a la aplicación las órdenes que faltan por mandar, las manda él con el PDF
# adjunto, y avisa de vuelta. Google lo autoriza una vez con un clic. Ninguna contraseña
# se guarda en ningún lado.
#
# Estos dos endpoints son los únicos sin sesión, y por eso hacen SOLO dos cosas: listar
# lo que falta por mandar y marcarlo como mandado. Con la llave en la mano no se llega a
# ninguna otra parte del sistema.

def _token_de_correo_valido(token):
    """Compara la llave sin filtrar por cuánto tardó la comparación."""
    import secrets as _secrets
    import proveeduria as pv
    if not token:
        return False
    conn = get_connection()
    try:
        return _secrets.compare_digest(str(token), pv.token_de_correo(conn))
    finally:
        conn.close()


@app.get("/api/proveeduria/correo/pendientes")
def proveeduria_correo_pendientes(token: str = "", limite: int = 10):
    """Las órdenes que faltan por mandar, con su PDF, listas para que el script las mande.

    EL CORREO YA VIENE ESCRITO DESDE AQUÍ —asunto, cuerpo y adjunto— para que el script
    quede mínimo. Quien lo pega en Google lo hace una sola vez; si mañana cambia el texto
    de la orden, cambia aquí y nadie tiene que volver a tocar el script.
    """
    import base64
    import proveeduria as pv
    import proveeduria_pdf as pvpdf

    if not _token_de_correo_valido(token):
        raise HTTPException(status_code=403, detail="Llave no válida")

    conn = get_connection()
    try:
        cfg = pv.cargar_config()
        salida = []
        for o in pv.ordenes_sin_mandar(conn, limite):
            pdf = pvpdf.generar(o, cfg)
            salida.append({
                "id": o["id"],
                "numero": o["numero"],
                # LOS MISMOS DESTINATARIOS, ASUNTO Y CUERPO QUE MANDABA LA HOJA: el
                # proveedor tiene que recibir el correo de siempre.
                "para": pv.destinatarios_del_correo(o, cfg),
                "asunto": (f"Orden de Compra No. {o['numero']} - "
                           f"{o.get('proveedor') or 'Sin proveedor'}"),
                "cuerpo": pv.cuerpo_del_correo(o, cfg),
                "archivo": f"Orden_de_Compra_No_{o['numero']}.pdf",
                "pdf": base64.b64encode(pdf.getvalue()).decode("ascii"),
            })
    finally:
        conn.close()
    return {"destino": cfg.get("correo_ordenes") or "", "ordenes": salida}


@app.post("/api/proveeduria/correo/enviado")
def proveeduria_correo_enviado(payload: dict, token: str = ""):
    """El script avisa que ya mandó una orden, para que no salga dos veces.

    Queda escrito como un paso más de la trazabilidad, igual que la factura o el recibido:
    el día que un proveedor diga que nunca le llegó la orden, la fecha de envío está.
    """
    import proveeduria as pv
    if not _token_de_correo_valido(token):
        raise HTTPException(status_code=403, detail="Llave no válida")
    conn = get_connection()
    try:
        pv.anotar_envio(conn, int(payload.get("id") or 0), bool(payload.get("ok", True)),
                        detalle=str(payload.get("detalle") or ""),
                        usuario="Script de correo")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok"}


@app.get("/api/proveeduria/correo/conexion")
def proveeduria_correo_conexion(request: Request,
                                user: dict = Depends(exige("usuarios"))):
    """El código del script, con la llave y la dirección ya puestas, listo para pegar.

    DETRÁS DE «usuarios» y no de «proveeduria»: la llave es la que deja pedir las órdenes
    sin sesión, así que la ve quien administra el sistema, no todo el que usa la bodega.

    SE ENTREGA ARMADO y no como instrucciones a seguir: quien lo instala no tiene por qué
    saber dónde va cada dato, y un script que hay que completar a mano es un script que se
    instala mal una vez de cada tres.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        token = pv.token_de_correo(conn)
        destino = pv.cargar_config().get("correo_ordenes") or ""
        pendientes = len(pv.ordenes_sin_mandar(conn, 25))
    finally:
        conn.close()
    with open(os.path.join(os.path.dirname(__file__), "script_de_correo.js"),
              encoding="utf-8") as f:
        codigo = f.read()
    base = str(request.base_url).rstrip("/")
    # SIEMPRE https FUERA DE LA MÁQUINA LOCAL. Railway atiende detrás de un proxy, y según
    # cómo arranque el servidor puede verse a sí mismo como «http». Google seguiría la
    # redirección a https, pero al seguirla convierte el POST del aviso de vuelta en un
    # GET: el correo saldría y el aviso de «ya salió» no llegaría nunca — o sea, la misma
    # orden saliendo cada cinco minutos.
    if base.startswith("http://") and "localhost" not in base and "127.0.0.1" not in base:
        base = "https://" + base[len("http://"):]
    codigo = codigo.replace("___URL___", base).replace("___LLAVE___", token)
    return {"token": token, "destino": destino, "url": base,
            "pendientes": pendientes, "codigo": codigo}


@app.post("/api/proveeduria/correo/conexion/rehacer")
def proveeduria_correo_rehacer(user: dict = Depends(exige("usuarios", escribir=True))):
    """Cambia la llave. La anterior deja de servir — que es el punto si se filtró."""
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", "token": pv.token_de_correo(conn, regenerar=True)}
    finally:
        conn.close()


@app.get("/api/proveeduria/productos")
def proveeduria_ficha_producto(codigo: str = "",
                               user: dict = Depends(exige("proveeduria"))):
    """La ficha de un producto y las listas para llenarla, en una sola llamada.

    Las listas van aquí y no se escriben en la pantalla porque son del lodge, no del
    programa: las bodegas, las áreas y las unidades que de verdad se usan salen de lo que
    ya hay cargado. Escritas a mano en el navegador, el día que el lodge estrene una
    bodega habría que tocar el código para poder elegirla.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        ficha = pv._producto(conn, codigo) if codigo else None
        if codigo and not ficha:
            raise HTTPException(status_code=404, detail="Ese producto no existe")
        usos = conn.execute("SELECT COUNT(*) FROM pv_movimiento WHERE codigo = ?",
                            (pv.normalizar_codigo(codigo),)).fetchone()[0] if codigo else 0
        def columna(nombre):
            return [r[0] for r in conn.execute(
                f"SELECT DISTINCT {nombre} FROM pv_producto "
                f"WHERE {nombre} IS NOT NULL AND {nombre} != '' ORDER BY {nombre}")]
        return {
            "producto": dict(ficha) if ficha else None,
            # CUÁNTOS MOVIMIENTOS TIENE: es lo que decide si borrarlo lo borra o lo
            # desactiva, y la pantalla tiene que poder decirlo ANTES de preguntar.
            "movimientos": usos,
            "bodegas": columna("departamento"),
            "areas": columna("area"),
            "unidades": columna("unidad"),
            "proveedores": pv.proveedores(conn),
        }
    finally:
        conn.close()


@app.post("/api/proveeduria/proveedores")
def proveeduria_guardar_proveedor(payload: dict,
                                  user: dict = Depends(exige("proveeduria",
                                                             escribir=True))):
    """Crea un proveedor o corrige su ficha.

    NO HABÍA NINGUNA FORMA DE CREAR UNO: los 37 que hay entraron con la hoja. En la ficha
    de un producto eso se nota enseguida — hay que elegir de una lista donde no está.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", "proveedor": pv.guardar_proveedor(conn, payload)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/productos")
def proveeduria_guardar_producto(payload: dict,
                                 user: dict = Depends(exige("proveeduria",
                                                            escribir=True))):
    """Crea un producto del catálogo o corrige su ficha.

    HASTA AHORA EL CATÁLOGO SOLO ENTRABA POR LA HOJA: un producto nuevo obligaba a abrir
    el Excel, agregarlo e importar el archivo entero. En la práctica eso quiere decir que
    no se agregaba, y la salida se registraba contra un código parecido.
    """
    import proveeduria as pv
    conn = get_connection()
    try:
        ficha, avisos = pv.guardar_producto(conn, payload, usuario=user.get("usuario"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "producto": ficha, "avisos": avisos}


@app.delete("/api/proveeduria/productos/{codigo}")
def proveeduria_borrar_producto(codigo: str,
                                user: dict = Depends(exige("proveeduria",
                                                           escribir=True))):
    """Da de baja un producto: lo borra si nunca se movió, lo desactiva si ya tiene
    historial. Ver `pv.borrar_producto` para por qué no es lo mismo."""
    import proveeduria as pv
    conn = get_connection()
    try:
        return {"status": "ok", "resultado": pv.borrar_producto(conn, codigo)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/conteo/leer")
async def proveeduria_leer_conteo(file: UploadFile = File(...),
                                  user: dict = Depends(exige("proveeduria",
                                                             escribir=True))):
    """Lee un Excel de conteo físico y dice QUÉ CAMBIARÍA. No escribe nada.

    DOS PASOS A PROPÓSITO. Un archivo que pone el inventario al día lo reescribe entero, y
    un conteo se pasa a Excel de noche: la columna equivocada, una bodega mal escrita o el
    archivo del mes pasado dejan la bodega en cualquier cosa, y la forma de enterarse
    sería encontrarla vacía. Primero se enseña qué va a pasar; aplicar es otro botón.
    """
    import proveeduria as pv
    import proveeduria_excel as pvx
    datos_crudos = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(datos_crudos)
        ruta = tmp.name
    conn = get_connection()
    try:
        leido = pvx.leer_conteo(ruta)
        return {"status": "ok", **leido,
                **pv.revisar_conteo(conn, leido["lineas"])}
    except ValueError as e:
        # El lector ya explicó qué pasa con este archivo —por ejemplo, que es la hoja de
        # proveeduría entera y no un conteo—. Envolverlo en «¿Es el Excel del conteo?»
        # sería contestar con una pregunta a alguien que ya tiene la respuesta delante.
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"No se pudo leer el archivo: {e}. ¿Es el Excel del conteo?")
    finally:
        conn.close()
        try:
            os.remove(ruta)
        except OSError:
            pass


@app.post("/api/proveeduria/conteo/aplicar")
def proveeduria_aplicar_conteo(payload: dict,
                               user: dict = Depends(exige("proveeduria", escribir=True))):
    """Aplica el conteo ya revisado: un ajuste de inventario por bodega.

    Recibe las líneas que la pantalla acaba de enseñar, no el archivo otra vez: lo que se
    aplica tiene que ser exactamente lo que alguien miró y aprobó.
    """
    import proveeduria as pv
    lineas = payload.get("lineas") or []
    if not lineas:
        raise HTTPException(status_code=400, detail="No hay ninguna línea que aplicar.")
    conn = get_connection()
    try:
        return {"status": "ok", **pv.aplicar_conteo(
            conn, lineas, fecha=payload.get("fecha"),
            observaciones=payload.get("observaciones") or "",
            usuario=user.get("usuario"))}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/inicial/leer")
async def proveeduria_leer_inventario_inicial(
        file: UploadFile = File(...),
        user: dict = Depends(exige("proveeduria", escribir=True))):
    """Lee las pestañas de bodega de la hoja y dice CON QUÉ arrancaría cada una.

    No escribe nada. Aplicarlo es otro botón, por lo mismo que el conteo: un archivo que
    fija el inventario de arranque lo fija entero, y si la columna es la que no era, la
    forma de enterarse sería encontrar las bodegas vacías.
    """
    import proveeduria as pv
    import proveeduria_excel as pvx
    datos_crudos = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(datos_crudos)
        ruta = tmp.name
    conn = get_connection()
    try:
        leido = pvx.leer_inventario_inicial(ruta)
        return {"status": "ok", **leido,
                "vista": pv.vista_del_inventario_inicial(conn, leido["bodegas"])}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"No se pudo leer el archivo: {e}. ¿Es la hoja de proveeduría?")
    finally:
        conn.close()
        try:
            os.remove(ruta)
        except OSError:
            pass


@app.post("/api/proveeduria/inicial/aplicar")
def proveeduria_aplicar_inventario_inicial(
        payload: dict, user: dict = Depends(exige("proveeduria", escribir=True))):
    """Deja cada bodega exactamente en el stock del archivo, y pone sus niveles.

    Recibe las bodegas que la pantalla acaba de enseñar, no el archivo otra vez: lo que
    se aplica tiene que ser exactamente lo que alguien miró y aprobó.
    """
    import proveeduria as pv
    bodegas = (payload or {}).get("bodegas") or []
    if not bodegas:
        raise HTTPException(status_code=400,
                            detail="No hay ninguna bodega que cargar.")
    solo = payload.get("solo")
    conn = get_connection()
    try:
        return {"status": "ok", **pv.aplicar_inventario_inicial(
            conn, bodegas, fecha=payload.get("fecha"),
            observaciones=payload.get("observaciones") or "",
            usuario=user.get("usuario"),
            solo=set(solo) if solo else None)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/proveeduria/importar")
async def proveeduria_importar(file: UploadFile = File(...),
                               user: dict = Depends(exige("proveeduria",
                                                          escribir=True))):
    """Carga la hoja de proveeduría del lodge («INVENTARIO CWL.xlsx»).

    ES UN BOTÓN QUE ALGUIEN APRIETA, no algo que corre solo, y reemplaza lo que hubiera.
    Mientras la hoja siga siendo la fuente, importarla dos veces tiene que dar el mismo
    inventario y no el doble. El día que proveeduría empiece a registrar DESDE aquí, esto
    deja de usarse — y por eso no está automatizado.
    """
    import proveeduria_excel as pvx
    datos_crudos = await file.read()
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tmp:
        tmp.write(datos_crudos)
        ruta = tmp.name
    try:
        datos = pvx.leer(ruta)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(
            status_code=400,
            detail=f"No se pudo leer el archivo ({type(e).__name__}). "
                   "Tiene que ser el .xlsx de la hoja de proveeduría.")
    finally:
        os.unlink(ruta)

    conn = get_connection()
    try:
        cuenta = pvx.cargar(conn, datos, usuario=user.get("usuario"))
    except Exception as e:
        # GUARDAR TAMBIÉN PUEDE FALLAR, y tiene que decirlo. Sin este `except` el error se
        # escapaba del endpoint y FastAPI contestaba «Internal Server Error» en TEXTO
        # PLANO: la pantalla intenta leer la respuesta como JSON, no puede, y se queda sin
        # ningún motivo que enseñar. Quien importaba veía «No se pudo importar» a secas y
        # no había por dónde empezar a buscar. Así pasó con el choque de claves foráneas
        # que arreglamos en `proveeduria_excel.cargar`.
        conn.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"La hoja se leyó bien, pero no se pudo guardar "
                   f"({type(e).__name__}: {e}). No se cambió nada del inventario.")
    finally:
        conn.close()
    # Los rechazos se devuelven, no se cuentan y ya: una fila que se cae en silencio es
    # stock que falta en la pantalla sin que nada lo explique.
    return {"status": "ok", **cuenta, "detalle_rechazos": datos["rechazos"][:200]}


@app.get("/api/entradas-sinac")
def entradas_sinac(desde: str = None, hasta: str = None, user: dict = Depends(exige("sinac"))):
    conn = get_connection()
    query = "SELECT * FROM entrada_sinac"
    params = ()
    if desde and hasta:
        query += " WHERE fecha BETWEEN ? AND ?"
        params = (desde, hasta)
    query += " ORDER BY fecha"
    rows = [dict(r) for r in conn.execute(query, params).fetchall()]

    # Se buscan las reservas que tienen ese tour en esa fecha, para saber a quiénes
    # corresponde cada entrada. La relación sale de los tours asignados, y quién
    # corresponde a quién lo define sinac.py: la limpieza de entradas sin dueño usa esa
    # misma regla, y cuando no coincidían sobrevivían entradas fantasma.
    #
    # Se piden todas juntas: antes era una consulta por entrada, y además se abría una
    # SEGUNDA conexión a la base para hacerlo. Ahora una consulta y una conexión.
    import sinac
    relacionadas = sinac.reservas_de_varias(
        conn, [(r["tour_codigo"], r["fecha"], r["conf_entrada"]) for r in rows])

    # Qué comprobante cubre cada fila. Se resuelve AQUÍ y no en la pantalla a propósito:
    # la regla de «este tiquete sirve para esta entrada» es una sola, vive en
    # tiquetes.cubre(), y escribirla otra vez en JavaScript es la forma segura de que
    # dentro de seis meses las dos digan cosas distintas y nadie se entere.
    import tiquetes
    comprobantes = tiquetes.del_rango(conn, desde, hasta) if rows else []

    hoy = reloj.hoy()
    for r in rows:
        r["tiquetes"] = [t["id"] for t in comprobantes if tiquetes.cubre(t, r)]
        reservas_rel = relacionadas.get(
            (r["tour_codigo"], r["fecha"], r["conf_entrada"] or ""), [])
        r["reservas"] = reservas_rel
        r["pax_huespedes"] = sum(x["adl"] + x["chl"] for x in reservas_rel)
        # Sin reservas detrás, la fila salía con todo en cero y sin habitación, y parecía
        # una entrada por comprar. Se marca para que la pantalla explique qué pasó: son
        # entradas ya compradas que se quedaron sin nadie porque el tour cambió de fecha
        # o la reserva se canceló. Las pendientes en esa situación ya se limpian al
        # importar, así que aquí solo deberían quedar compradas.
        r["huerfana"] = not reservas_rel

        try:
            fecha_tour = datetime.date.fromisoformat(r["fecha"])
        except (ValueError, TypeError):
            r["fecha_limite_compra"] = None
            r["dias_para_limite"] = None
            r["urgencia"] = "SIN_FECHA"
            continue
        limite = fecha_tour - datetime.timedelta(days=15)
        dias = (limite - hoy).days
        r["fecha_limite_compra"] = limite.isoformat()
        r["dias_para_limite"] = dias
        if r["estado"] == "COMPRADA":
            r["urgencia"] = "OK"
        elif fecha_tour < hoy:
            r["urgencia"] = "PASADA"          # el tour ya ocurrió
        elif dias < 0:
            r["urgencia"] = "VENCIDA"         # ya pasó el plazo de 15 días
        elif dias <= 7:
            r["urgencia"] = "URGENTE"         # quedan 7 días o menos
        else:
            r["urgencia"] = "A_TIEMPO"
    conn.close()
    return rows


@app.get("/api/tours/agenda")
def agenda(fecha: str = None, desde: str = None, hasta: str = None, user: dict = Depends(exige("agenda"))):
    conn = get_connection()
    # arr_date y dep_date vienen para poder acotar el selector de fecha de cada tour a la
    # estadía del huésped, y para señalar los que quedaron fuera de ella. Pasa con las
    # actividades que el reporte no fecha —NW, pajareo, Claro del Bosque— donde el día se
    # deduce y puede caer en un día en que el huésped ni siquiera está en el lodge.
    # adl y chl vienen para poder decir cuánta gente hay en la habitación: es el tope de
    # lo que se puede escribir en el pax del tour, y el número al que vuelve si se borra.
    query = """SELECT ta.*, r.nombre_principal, r.room_no, r.arr_date, r.dep_date,
                      r.adl, r.chl,
                      tc.horario_inicio, tc.horario_fin, tc.max_pax_guia,
                      tc.requiere_bote
               FROM tour_asignado ta
               -- LAS CANCELADAS NO SALEN, igual que en Reservas y en Transporte. Al
               -- caerse una reserva el sistema le quita los tours, así que no debería
               -- quedar ninguno; esto es la segunda línea, para que un tour que
               -- sobreviva por cualquier vía no aparezca en la agenda de alguien que ya
               -- no está. Era la única pantalla de las tres sin el filtro.
               JOIN reserva r ON r.conf_no = ta.conf_no AND r.res_status != 'CANCELADA'
               JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo"""
    params = ()
    if fecha:
        query += " WHERE ta.fecha = ?"
        params = (fecha,)
    elif desde and hasta:
        query += " WHERE ta.fecha BETWEEN ? AND ?"
        params = (desde, hasta)
    query += " ORDER BY ta.fecha, tc.horario_inicio, ta.conf_no"
    rows = [dict(r) for r in conn.execute(query, params).fetchall()]
    # La hora que recepción le escribió en el itinerario a los tours que no la tienen en
    # el catálogo —el Claro del Bosque y compañía—. Ver itinerario.completar_horas.
    itin.completar_horas(conn, rows)
    rows.sort(key=lambda r: (r.get("fecha") or "", r.get("horario_inicio") or "99:99",
                             str(r.get("conf_no") or "")))
    # QUIÉN VIAJA CON QUIÉN, para que asignar guías no sea reconocer apellidos a ojo.
    # La regla vive en grupos.py y es LA MISMA que usa el reparto de restaurantes para no
    # separar nunca a un grupo: con dos definiciones, el comedor y la agenda acabarían
    # diciendo que las mismas habitaciones van juntas y no van juntas. Lo pidió el lodge.
    import grupos as _grupos
    de_grupo = _grupos.resumen(conn, {r["conf_no"] for r in rows})
    # La estadía ENTERA de cada reserva, para el selector de fecha de cada tour: si está
    # partida en dos reservas, mover un tour a un día de la otra mitad es válido (ver
    # _tramos_de_estadia). El mapa se calcula una vez para todas.
    mapa_est = _est.mapa(conn)
    estadia_de = {c: _estadia_de_tramos(_tramos_de_estadia(conn, c, mapa_est))
                  for c in {r["conf_no"] for r in rows} if str(c) in mapa_est}
    conn.close()

    agrupado = {}
    orden = []
    for r in rows:
        # Se agrupa solo por reserva: los tours de un mismo huésped pueden estar en
        # fechas distintas, y cada uno lleva su propia fecha editable.
        key = r["conf_no"]
        llegada, salida = estadia_de.get(r["conf_no"]) or _noches_de_estadia(r)
        entry = {"id": r["id"], "tour_codigo": r["tour_codigo"], "fecha": r["fecha"],
                 "guia_nombre": r["guia_nombre"], "bote_nombre": r["bote_nombre"],
                 # La tripulación se elige en Transporte; la agenda solo la enseña.
                 # 'requiere_bote' va para saber si un bote vacío es algo que falta o un
                 # tour que sencillamente no lleva bote (una caminata, una cabalgata).
                 "capitan_nombre": r.get("capitan_nombre"),
                 "ayudante_nombre": r.get("ayudante_nombre"),
                 "requiere_bote": bool(r.get("requiere_bote")),
                 # La modalidad. Un tour privado lleva su propio guía y su propio bote,
                 # así que la agenda tiene que distinguirlo del compartido del mismo día
                 # en vez de sumarlos en una sola salida.
                 "es_privado": bool(r.get("es_privado")),
                 "horario_inicio": r["horario_inicio"], "horario_fin": r["horario_fin"],
                 "grupo_operativo": r.get("grupo_operativo", "A"),
                 # El pax es de CADA tour, no de la reserva: de dos huéspedes, uno puede
                 # ir al manglar y los dos al nocturno. Antes la agenda solo enseñaba el
                 # de la reserva —el de la primera fila, repetido con rowspan— y no había
                 # dónde ver la diferencia ni dónde corregirla.
                 "pax": r["pax"],
                 "pax_editado_a_mano": bool(r.get("pax_editado_a_mano")),
                 "pax_habitacion": (r.get("adl") or 0) + (r.get("chl") or 0),
                 # Un tour en un día en que el huésped no está en el lodge no lo puede
                 # hacer nadie. Se marca para que salte a la vista en la agenda en vez de
                 # descubrirse el día del tour, cuando ya no hay nada que hacer.
                 "fuera_de_estadia": bool(
                     llegada and salida and r["fecha"]
                     and not (llegada <= r["fecha"] <= salida))}
        if key not in agrupado:
            g = de_grupo.get(r["conf_no"])
            agrupado[key] = {
                **r, "tours": [entry],
                "estadia_desde": llegada, "estadia_hasta": salida,
                # Las habitaciones del grupo van en la fila, no solo el nombre: quien
                # asigna necesita saber A CUÁLES tiene que ponerles el mismo guía, y
                # esas filas no siempre quedan juntas en la tabla —el orden es por hora
                # de salida, no por grupo—.
                #
                # 'confirmado' NO se esconde: un vínculo sacado de una nota escrita a
                # mano («Viene con rsv 594008465») todavía no es un hecho, y juntar dos
                # familias que no viajan juntas por culpa de una nota mal leída es peor
                # que no agruparlas. El código de bloque del PMS sí es un hecho.
                "grupo": ({"clave": g["clave"], "etiqueta": g["etiqueta"],
                           "origen": g["origen"], "confirmado": g["confirmado"],
                           "habitaciones": g["habitaciones"], "pax": g["pax"],
                           "cuartos": [m["room_no"] for m in g["miembros"]]}
                          if g else None)}
            orden.append(key)
        else:
            agrupado[key]["tours"].append(entry)
    return [agrupado[k] for k in orden]


def _hora_traslado(fila, es_entrada):
    """La hora real del traslado. La regla vive en traslados.py.

    Se movió allí porque es la que decide en qué CORRIDA va cada huésped —los que se
    mueven a la misma hora suben al mismo bote— y la asignación de guía y bote depende
    de ella. Las dos tienen que leer exactamente lo mismo: si esta pantalla dijera una
    hora y la corrida se armara con otra, alguien quedaría fuera del bote que le toca.
    """
    import traslados as _tras
    return _tras.hora_de_traslado(fila, es_entrada)


@app.get("/api/transporte")
def transporte(fecha: str = None, desde: str = None, hasta: str = None, user: dict = Depends(exige("transporte"))):
    conn = get_connection()
    if fecha:
        cond_e, params_e = "arr_date = ?", (ddmmyy(fecha),)
        cond_s, params_s = "dep_date = ?", (ddmmyy(fecha),)
    else:
        cond_e = f"{sql_fecha('arr_date')} BETWEEN ? AND ?"
        cond_s = f"{sql_fecha('dep_date')} BETWEEN ? AND ?"
        params_e = params_s = (yymmdd(desde), yymmdd(hasta))
    # EL QUE SE MUDA NO VIAJA. Pasar de la 6 a la 8 a mitad de estadía llega a esta
    # pantalla como una salida y una entrada, y de aquí salen los cupos del bote: dos
    # asientos apartados para dos viajes que no existen. Ver estadias.py.
    cond_e += f" AND {_est.llegada_real()}"
    cond_s += f" AND {_est.salida_real()}"
    # El 'ORDER BY rowid' conserva el orden que esta pantalla ha mostrado siempre.
    # Estas dos consultas no ordenaban nada, así que las filas salían en el orden en que
    # se recorría la tabla, que es el orden en que se importaron. Al haber índice de
    # fechas, el motor las devolvería ordenadas por fecha de salida: el mismo contenido,
    # pero la lista de Transporte aparecería en otra secuencia. Se deja escrito el orden
    # de antes para no cambiar lo que ve recepción.
    # LAS CANCELADAS NO VIAJAN. Esta pantalla no las filtraba y el lodge lo vio: el 8 de
    # noviembre la habitación 13 salía DOS veces —la reserva viva de Marcano y una de
    # mayo, cancelada, que decía «PRUEBA CORCOVADO»—, y el cuarto 10, 11 y 12 salían con
    # un grupo cancelado entero. Quien arma el bote no tiene forma de saber cuál de las
    # dos filas es la buena.
    entradas = conn.execute(
        # conf_no viene para poder marcar en pantalla si esa habitación viaja con otras.
        # 'punto_entrada_a_mano' viaja a la pantalla para que el selector del punto
        # pueda ofrecer «volver a lo que diga la reserva» solo cuando hay algo que
        # soltar, y para marcar la fila que tocó recepción.
        f"SELECT conf_no, room_no, nombre_principal, punto_entrada, punto_entrada_a_mano,"
        f" punto_entrada_sin_confirmar,"
        f" hora_entrada_fija, arr_time, hora_vuelo_entrada, adl, chl, arr_date"
        f" FROM reserva WHERE {cond_e}"
        f" AND res_status != 'CANCELADA' ORDER BY rowid",
        params_e,
    ).fetchall()
    salidas = conn.execute(
        f"SELECT conf_no, room_no, nombre_principal, punto_salida, punto_salida_a_mano,"
        f" punto_salida_sin_confirmar,"
        f" hora_salida_fija, hora_vuelo_salida, adl, chl, dep_date"
        f" FROM reserva WHERE {cond_s}"
        f" AND res_status != 'CANCELADA' ORDER BY rowid",
        params_s,
    ).fetchall()
    # La hora que solo trae otra habitación del grupo. Ver
    # traslados.completar_hora_del_grupo: la MISMA que usan las corridas, o esta pantalla
    # diría «sin hora» mientras la corrida ya lo lleva en el bote de las 7:00.
    import traslados as _tras
    entradas = [dict(f) for f in entradas]
    salidas = [dict(f) for f in salidas]
    _tras.completar_hora_del_grupo(conn, entradas, True)
    _tras.completar_hora_del_grupo(conn, salidas, False)
    conn.close()

    # Quién lleva cada corrida, para poder decirlo aquí también. Esta pantalla es la que
    # se mira el día del movimiento: mostrar el punto y la hora sin decir quién va es
    # justo lo que hacía falta preguntar por radio.
    import traslados as _tras
    conn2 = get_connection()
    try:
        puestas = _tras.asignaciones(conn2)
    finally:
        conn2.close()

    import pdf_parser as _pp

    def con_hora(filas, es_entrada):
        salida = []
        tipo = "entrada" if es_entrada else "salida"
        for f in filas:
            d = dict(f)
            # QUE ESE DÍA NO VIAJA: se muda de habitación dentro del lodge. El lodge lo
            # escribe en el mismo campo que el punto, así que la fila salía como «sin
            # definir» y parecía que faltaba un dato. Ver pdf_parser.
            d["cambio_de_habitacion"] = _pp.es_un_cambio_de_habitacion(
                d.get("punto_entrada_sin_confirmar") if es_entrada
                else d.get("punto_salida_sin_confirmar"))
            d["hora_efectiva"], d["hora_origen"] = _hora_traslado(d, es_entrada)
            d["_punto"] = _tras.normalizar_punto(
                d.get("punto_entrada") if es_entrada else d.get("punto_salida"))
            d["_fecha"] = _tras._iso(
                d.get("arr_date") if es_entrada else d.get("dep_date"))
            salida.append(d)
        # Dos vuelos a menos de 45 minutos viajan en el mismo bote, así que comparten
        # hora. Se resuelve con el día entero delante —no se puede saber mirando una
        # reserva— y con la MISMA función que arma las corridas: si esta pantalla dijera
        # una hora y la corrida se armara con otra, alguien se quedaría fuera del bote.
        # La recogida en otro lodge va con su hora y no se junta con nadie: ver
        # traslados.horas_acordadas.
        def _fija(d):
            return bool(d.get("hora_entrada_fija") if es_entrada
                        else d.get("hora_salida_fija"))

        acordadas = _tras.horas_acordadas(
            [(d["_fecha"], tipo, d["_punto"], d["hora_efectiva"], _fija(d))
             for d in salida])
        for d in salida:
            nueva = (None if _fija(d) else
                     acordadas.get((d["_fecha"], tipo, d["_punto"], d["hora_efectiva"])))
            if nueva:
                d["hora_propia"] = d["hora_efectiva"]
                d["hora_efectiva"] = nueva
                d["hora_origen"] = (f"{d['hora_origen']} · con el vuelo de las "
                                    f"{d['hora_propia']}")
            clave = (d["_fecha"], tipo, d["_punto"],
                     d["hora_efectiva"] or _tras.SIN_HORA)
            puesta = puestas.get(clave) or {}
            d["guia_traslado"] = puesta.get("guia_nombre")
            d["bote_traslado"] = puesta.get("bote_nombre")
        return salida

    return {
        "entradas": con_hora(entradas, True),
        "salidas": con_hora(salidas, False),
    }


@app.get("/api/analitica")
def analitica(desde: str, hasta: str, user: dict = Depends(exige("analitica"))):
    conn = get_connection()
    uso_botes = conn.execute(
        """SELECT bote_nombre, COUNT(*) tours FROM tour_asignado
           WHERE fecha BETWEEN ? AND ? AND bote_nombre IS NOT NULL
           GROUP BY bote_nombre ORDER BY tours DESC""",
        (desde, hasta),
    ).fetchall()
    por_guia = conn.execute(
        """SELECT guia_nombre, COUNT(*) tours FROM tour_asignado
           WHERE fecha BETWEEN ? AND ? AND guia_nombre IS NOT NULL
           GROUP BY guia_nombre ORDER BY tours DESC""",
        (desde, hasta),
    ).fetchall()
    movimiento = conn.execute(
        f"""SELECT punto_entrada AS punto, SUM(adl + chl) pax FROM reserva
           WHERE {sql_fecha('arr_date')} BETWEEN ? AND ? AND punto_entrada IS NOT NULL
             AND {VIVA}
           GROUP BY punto_entrada""",
        (yymmdd(desde), yymmdd(hasta)),
    ).fetchall()
    # ---- Spa ----
    # Solo se cuentan las ATENDIDAS y las CONFIRMADAS: una solicitud sin confirmar no es
    # trabajo hecho ni comprometido, y meterla infla el número. Las canceladas quedan
    # fuera por lo mismo.
    spa_por_tratamiento = conn.execute(
        """SELECT COALESCE(s.nombre, c.servicio_codigo) AS tratamiento, c.programa,
                  COUNT(*) AS citas, COALESCE(SUM(c.minutos), 0) AS minutos
           FROM spa_cita c LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
           WHERE c.fecha BETWEEN ? AND ? AND c.estado IN ('HECHA','CONFIRMADA')
           GROUP BY tratamiento, c.programa ORDER BY citas DESC, tratamiento""",
        (desde, hasta)).fetchall()
    spa_por_terapeuta = conn.execute(
        """SELECT c.terapeuta, COUNT(*) AS citas, COALESCE(SUM(c.minutos), 0) AS minutos
           FROM spa_cita c
           WHERE c.fecha BETWEEN ? AND ? AND c.estado IN ('HECHA','CONFIRMADA')
             AND c.terapeuta IS NOT NULL
           GROUP BY c.terapeuta ORDER BY citas DESC""",
        (desde, hasta)).fetchall()
    spa_totales = dict(conn.execute(
        """SELECT
             COUNT(*) AS total,
             SUM(CASE WHEN estado = 'HECHA' THEN 1 ELSE 0 END) AS atendidas,
             SUM(CASE WHEN estado = 'CONFIRMADA' THEN 1 ELSE 0 END) AS confirmadas,
             SUM(CASE WHEN estado = 'SOLICITADA' THEN 1 ELSE 0 END) AS por_confirmar,
             SUM(CASE WHEN estado = 'CANCELADA' THEN 1 ELSE 0 END) AS canceladas,
             SUM(CASE WHEN origen = 'HUESPED' THEN 1 ELSE 0 END) AS las_pidio_el_huesped
           FROM spa_cita WHERE fecha BETWEEN ? AND ?""", (desde, hasta)).fetchone())

    conn.close()
    return {
        "uso_botes": [dict(r) for r in uso_botes],
        "actividades_por_guia": [dict(r) for r in por_guia],
        "movimiento_por_punto": [dict(r) for r in movimiento],
        "spa_por_tratamiento": [dict(r) for r in spa_por_tratamiento],
        "spa_por_terapeuta": [dict(r) for r in spa_por_terapeuta],
        "spa_totales": spa_totales,
    }


@app.get("/api/analitica/bote/{nombre}")
def analitica_bote_detalle(nombre: str, desde: str, hasta: str, user: dict = Depends(exige("analitica"))):
    conn = get_connection()
    rows = conn.execute(
        f"""SELECT ta.fecha, ta.tour_codigo, ta.pax, ta.guia_nombre, r.nombre_principal, r.room_no
            FROM tour_asignado ta JOIN reserva r ON r.conf_no = ta.conf_no
            WHERE ta.bote_nombre = ? AND ta.fecha BETWEEN ? AND ? AND {viva()}
            ORDER BY ta.fecha""",
        (nombre, desde, hasta),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.get("/api/analitica/guia/{nombre}")
def analitica_guia_detalle(nombre: str, desde: str, hasta: str, user: dict = Depends(exige("analitica"))):
    conn = get_connection()
    rows = conn.execute(
        f"""SELECT ta.fecha, ta.tour_codigo, ta.pax, ta.bote_nombre, r.nombre_principal, r.room_no
            FROM tour_asignado ta JOIN reserva r ON r.conf_no = ta.conf_no
            WHERE ta.guia_nombre = ? AND ta.fecha BETWEEN ? AND ? AND {viva()}
           ORDER BY ta.fecha""",
        (nombre, desde, hasta),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.get("/api/catalogo")
def catalogo(todos: bool = False, user: dict = Depends(exige("agenda", "catalogo", "amenidades", "restaurantes"))):
    conn = get_connection()
    cond = "" if todos else "WHERE activo = 1"
    tours = conn.execute(f"SELECT * FROM tour_catalogo {cond} ORDER BY codigo").fetchall()
    botes = conn.execute(f"SELECT * FROM bote {cond} ORDER BY nombre").fetchall()
    guias = conn.execute(f"SELECT * FROM guia {cond} ORDER BY nombre").fetchall()
    capitanes = conn.execute(f"SELECT * FROM capitan {cond} ORDER BY nombre").fetchall()
    conn.close()
    return {
        "tours": [dict(t) for t in tours],
        "botes": [dict(b) for b in botes],
        "guias": [dict(g) for g in guias],
        # De aquí salen el capitán Y el ayudante de cada corrida: en el lodge la misma
        # persona hace de una cosa o de la otra según con quién le toque el bote.
        "capitanes": [dict(c) for c in capitanes],
    }


# Análisis del último PDF revisado, para no volver a leerlo al confirmar.
# Leer un PDF de 77 reservas toma unos segundos; hacerlo dos veces (vista previa y
# confirmación) duplicaba la espera sin necesidad.
_ultimo_analisis = {"huella": None, "batch": None}


def _huella_archivo(datos):
    import hashlib
    return hashlib.sha256(datos).hexdigest()


def _analizar_pdf(datos, nombre="archivo.pdf"):
    """Analiza el PDF, reutilizando el resultado si es el mismo archivo de la vista previa."""
    huella = _huella_archivo(datos)
    if _ultimo_analisis["huella"] == huella and _ultimo_analisis["batch"] is not None:
        return _ultimo_analisis["batch"]
    with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tmp:
        tmp.write(datos)
        tmp_path = tmp.name
    try:
        batch = build_review_batch(tmp_path)
    finally:
        os.unlink(tmp_path)
    _ultimo_analisis["huella"] = huella
    _ultimo_analisis["batch"] = batch
    return batch


# ---------- ESCRITURA (solo rol recepción) ----------
@app.post("/api/pdf/preview")
async def pdf_preview(file: UploadFile = File(...), user: dict = Depends(exige("importar", escribir=True))):
    batch = _analizar_pdf(await file.read(), file.filename)
    simplified = []
    for item in batch["reservas"]:
        r = item["reserva"]
        simplified.append({
            "conf_no": r["conf_no"], "room_no": r["room_no"], "nombre": r["nombre_principal"],
            "arr_date": r["arr_date"], "dep_date": r["dep_date"], "adl": r["adl"], "chl": r["chl"],
            "punto_entrada": r["punto_entrada"], "punto_salida": r["punto_salida"],
            "tours_detectados": r["tours_detectados"], "guia_sugerido": r["guia_sugerido"],
            "grupo_link": r["grupo_link"], "agenda": r["agenda"], "needs_review": item["needs_review"],
            "amenidades_detectadas": r.get("amenidades_detectadas", []),
        })
    return {"reservas": simplified, "entradas_sinac": batch["entradas_sinac"]}


@app.post("/api/pdf/confirm")
async def pdf_confirm(file: UploadFile = File(...), user: dict = Depends(exige("importar", escribir=True))):
    batch = _analizar_pdf(await file.read(), file.filename)
    _load_batch(batch, fuente_pdf=file.filename)
    alertas = validar_todos_los_tours()

    # La publicación del sitio de itinerarios se hace en segundo plano: genera 30
    # páginas con sus PDF y sube unos 13 MB, y con el internet del lodge eso puede
    # tardar minutos. No tiene por qué hacer esperar a recepción.
    publicacion = _publicar_en_segundo_plano()
    _avisar_amenidades_del_reporte()

    return {"status": "ok", "reservas_cargadas": len(batch["reservas"]),
            "alertas_generadas": len(alertas), "publicacion": publicacion}


def _avisar_amenidades_del_reporte():
    """UN aviso con el total de amenidades pendientes para hoy y mañana.

    Uno solo, no uno por amenidad: un reporte puede traer treinta, y treinta
    notificaciones seguidas hacen que la persona silencie la app el primer día — y
    entonces tampoco recibe la que sí importaba.

    Nunca levanta: la importación ya terminó bien y un aviso no puede estropearla.
    """
    try:
        import notificaciones as notif
        if not notif.habilitado():
            return
        conn = get_connection()
        try:
            hoy = reloj.hoy()
            de_hoy = notif.pendientes_para(conn, hoy.isoformat())
            de_manana = notif.pendientes_para(
                conn, (hoy + datetime.timedelta(days=1)).isoformat())
            notif.aviso_amenidades_importadas(conn, len(de_hoy) + len(de_manana),
                                              para_manana=len(de_manana))
        finally:
            conn.close()
    except Exception as e:
        print(f"[avisos] no se pudo avisar tras la importación: {type(e).__name__}: {e}")


@app.get("/api/buzon/estado")
def buzon_estado(user: dict = Depends(exige("importar"))):
    """Cómo viene funcionando la importación automática del reporte del PMS."""
    import buzon_pdf
    conn = get_connection()
    try:
        return buzon_pdf.resumen_estado(conn)
    finally:
        conn.close()


@app.post("/api/buzon/revisar")
def buzon_revisar(user: dict = Depends(exige("importar", escribir=True))):
    """Mira el buzón ahora mismo, sin esperar el turno del reloj.

    Sirve para el día que alguien reenvía el reporte a mano y quiere verlo ya.
    """
    import buzon_pdf
    if not buzon_pdf.configurado():
        raise HTTPException(
            status_code=400,
            detail=("El buzón no está configurado. Hacen falta las variables "
                    "BUZON_HOST, BUZON_USUARIO y BUZON_CLAVE en el servidor."))
    return buzon_pdf.revisar(get_connection)


def _revisar_buzon_periodicamente():
    """Revisa el buzón cada cierto tiempo, en segundo plano.

    Se arranca solo si el buzón está configurado, así que en una instalación sin correo
    —o en las pruebas— este hilo no existe y nadie intenta conectarse a nada.
    """
    import time as _time
    import buzon_pdf
    # Un momento de gracia al arrancar: primero que el servidor quede sirviendo.
    _time.sleep(45)
    while True:
        try:
            r = buzon_pdf.revisar(get_connection)
            if r.get("importados"):
                print(f"[buzón] {r['importados']} reporte(s) importado(s), "
                      f"{r['reservas']} reservas")
            elif r.get("fallo"):
                print(f"[buzón] no se pudo revisar: {r['fallo']}")
        except Exception as e:
            # Una caída del correo no puede tumbar el sistema: se reintenta después.
            print(f"[buzón] error inesperado: {type(e).__name__}: {e}")
        _time.sleep(buzon_pdf.MINUTOS * 60)


def _corren_las_pruebas():
    """Si este proceso es una suite de pruebas (correr_todo.py pone PRUEBAS=1).

    LOS HILOS DE FONDO NO ARRANCAN EN LAS PRUEBAS. Cada prueba borra la base y la vuelve
    a crear; un hilo que se despierta a su hora y abre la base justo en ese momento la
    deja tomada, y en Windows el borrado falla con «WinError 32». PASÓ: el repaso de
    avisos se despierta a los 60 s de importar main, y las suites que duran más de un
    minuto fallaban o no según dónde las agarrara, sin que el cambio probado tuviera
    nada que ver.
    """
    return bool(os.environ.get("PRUEBAS") or os.environ.get("PYTEST_CURRENT_TEST"))


def _arrancar_buzon():
    import threading
    import buzon_pdf
    if not buzon_pdf.configurado() or _corren_las_pruebas():
        return
    threading.Thread(target=_revisar_buzon_periodicamente, daemon=True).start()
    print(f"[buzón] importación automática activa: {buzon_pdf.USUARIO} "
          f"cada {buzon_pdf.MINUTOS} min")


_arrancar_buzon()


def _arrancar_avisos():
    """Enciende el repaso diario de amenidades, si las notificaciones están configuradas.

    Como el buzón: si no hay llaves, este hilo no existe y nadie intenta enviar nada.
    Y en las pruebas tampoco: ver _corren_las_pruebas.
    """
    if _corren_las_pruebas():
        return
    try:
        import notificaciones as notif
        notif.arrancar()
    except Exception as e:
        print(f"[avisos] no se pudieron arrancar: {type(e).__name__}: {e}")


_arrancar_avisos()


def _publicar_en_segundo_plano():
    """Se mantiene por compatibilidad: ya no hay nada que publicar.

    El itinerario se arma en el instante en que el huésped escanea su código, así que
    cualquier cambio —editar el itinerario, mover un tour, cambiar de restaurante—
    se ve de inmediato sin que nadie tenga que hacer nada.
    """
    return "en vivo"
def _mismo_guia_para_el_grupo(conn, tour_id, guia):
    """El guía de una habitación se le pone a las demás que viajan con ella.

    LO PIDIÓ EL LODGE: «cuando sea un grupo o reservas ligadas, si se le asigna a una
    reserva de ese grupo un guía, que de forma automática se le asigne a las demás el
    mismo guía». Es lo que ya pasa en la realidad —una familia en dos cuartos sale con
    un guía— y hasta ahora había que ponerlo cuarto por cuarto, con el riesgo de que uno
    se quedara sin nadie y nadie lo notara hasta el muelle.

    LA EXCEPCIÓN, que también la puso el lodge: «excepto que sobrepase el límite del
    tour y se deba asignar otros guías y dividir en grupos». Si el grupo entero no cabe
    con un solo guía, no se extiende nada: eso es una división en grupos operativos
    (A, B, C…), que es otra decisión y ya tiene su mecanismo.

    Se mueve DENTRO de la misma salida: misma fecha, mismo tour, mismo grupo operativo y
    misma modalidad. Así una familia ya dividida en A y B conserva su división —cada
    grupo con su guía— y nunca se pisan entre sí.

    Devuelve (habitaciones que recibieron el guía, motivo por el que no se extendió).
    """
    import grupos as _grupos
    if not guia:
        return [], None
    base = conn.execute(
        """SELECT ta.id, ta.fecha, ta.tour_codigo, ta.grupo_operativo, ta.pax,
                  COALESCE(ta.es_privado, 0) es_privado,
                  r.grupo_id, r.block_code, r.conf_no, tc.max_pax_guia
           FROM tour_asignado ta
           JOIN reserva r ON r.conf_no = ta.conf_no
           LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.id = ?""", (tour_id,)).fetchone()
    if not base:
        return [], None
    base = dict(base)
    clave = _grupos.clave_de(base)
    # Una clave que empieza por 'r' es la reserva sola: no viaja con nadie. El vínculo
    # tiene que estar CONFIRMADO (grupo_id) o venir del código de bloque de la agencia;
    # una nota que dice «vienen junto con la rsv X» es una sugerencia hasta que recepción
    # la confirma en Reservas, y hasta entonces son dos reservas independientes.
    if clave.startswith("r"):
        return [], None

    companeras = [dict(f) for f in conn.execute(
        """SELECT ta.id, ta.pax, ta.guia_nombre, r.room_no, r.grupo_id, r.block_code,
                  r.conf_no
           FROM tour_asignado ta
           JOIN reserva r ON r.conf_no = ta.conf_no
           WHERE ta.fecha = ? AND ta.tour_codigo = ? AND ta.grupo_operativo = ?
             AND COALESCE(ta.es_privado, 0) = ? AND ta.id != ?
             AND r.res_status != 'CANCELADA'""",
        (base["fecha"], base["tour_codigo"], base["grupo_operativo"],
         base["es_privado"], tour_id)).fetchall()]
    companeras = [c for c in companeras if _grupos.clave_de(c) == clave]
    if not companeras:
        return [], None

    tope = base.get("max_pax_guia") or 0
    total = (base["pax"] or 0) + sum(c["pax"] or 0 for c in companeras)
    if tope and total > tope:
        return [], (
            f"El grupo suma {total} pax en {base['tour_codigo']} y un guía lleva hasta "
            f"{tope}: el guía se le puso solo a esta habitación. Hay que dividir la "
            f"salida en grupos y darle un guía a cada uno.")

    puestas = []
    for c in companeras:
        if c["guia_nombre"] == guia:
            continue
        conn.execute("UPDATE tour_asignado SET guia_nombre = ? WHERE id = ?",
                     (guia, c["id"]))
        puestas.append({"room_no": c["room_no"], "conf_no": c["conf_no"],
                        "antes": c["guia_nombre"]})
    return puestas, None


@app.post("/api/tours/agenda/{tour_id}/asignar")
def asignar_guia_bote(tour_id: int, guia: str = None, bote: str = None, user: dict = Depends(exige("agenda", escribir=True))):
    """Asigna guía y bote a una salida.

    Se distingue "no me mandaron el dato" de "lo dejaron en Sin asignar":

      · parámetro ausente  → el valor anterior se queda como estaba.
      · parámetro vacío    → se borra la asignación y queda en NULL.

    Lo segundo antes no se podía: se usaba COALESCE, así que elegir "Sin asignar" no
    hacía nada y no había forma de dejar una salida sin guía desde la pantalla. Tiene
    que quedar en NULL y no en texto vacío, porque los avisos de "sin guía" y "sin
    bote" buscan justamente NULL y una cadena vacía se les escaparía.
    """
    conn = get_connection()
    anterior = conn.execute(
        "SELECT fecha, guia_nombre, bote_nombre FROM tour_asignado WHERE id = ?", (tour_id,)
    ).fetchone()

    campos, valores = [], []
    nuevo_guia = None if guia is None else (guia.strip() or None)
    nuevo_bote = None if bote is None else (bote.strip() or None)
    if guia is not None:
        campos.append("guia_nombre = ?")
        valores.append(nuevo_guia)
    if bote is not None:
        campos.append("bote_nombre = ?")
        valores.append(nuevo_bote)
    if campos:
        conn.execute(
            f"UPDATE tour_asignado SET {', '.join(campos)} WHERE id = ?",
            (*valores, tour_id),
        )

    # EL GUÍA SE LE PONE AL GRUPO ENTERO. Solo el guía: el bote y la tripulación se
    # eligen en Transporte, por salida, y ahí ya van juntos por definición.
    del_grupo, no_cupo = ([], None)
    if guia is not None:
        del_grupo, no_cupo = _mismo_guia_para_el_grupo(conn, tour_id, nuevo_guia)

    cambio_ultimo_momento = None
    if anterior:
        hoy = reloj.hoy().isoformat()
        # Quitar un guía el mismo día del tour también es un cambio de último momento.
        cambio_real = ((guia is not None and nuevo_guia != anterior["guia_nombre"])
                       or (bote is not None and nuevo_bote != anterior["bote_nombre"]))
        if anterior["fecha"] == hoy and cambio_real:
            conn.execute("UPDATE tour_asignado SET es_cambio_ultimo_momento = 1 WHERE id = ?", (tour_id,))
            info = conn.execute(
                """SELECT ta.tour_codigo, r.nombre_principal, r.room_no FROM tour_asignado ta
                   JOIN reserva r ON r.conf_no = ta.conf_no WHERE ta.id = ?""",
                (tour_id,),
            ).fetchone()
            guia_final = nuevo_guia if guia is not None else anterior["guia_nombre"]
            bote_final = nuevo_bote if bote is not None else anterior["bote_nombre"]
            mensaje = (
                f"Cambio de último momento: {info['tour_codigo']} de {info['nombre_principal']} "
                f"(hab. {info['room_no']}) modificado el mismo día del tour "
                f"(guía: {anterior['guia_nombre'] or '—'} → {guia_final or 'sin asignar'}, "
                f"bote: {anterior['bote_nombre'] or '—'} → {bote_final or 'sin asignar'})."
            )
            conn.execute(
                "INSERT INTO alerta (tipo, referencia_id, mensaje) VALUES ('CAMBIO_ULTIMO_MOMENTO', ?, ?)",
                (tour_id, mensaje),
            )
            cambio_ultimo_momento = mensaje

    conn.commit()
    conn.close()
    alertas = validar_tour_asignado(tour_id)
    if cambio_ultimo_momento:
        alertas.append(cambio_ultimo_momento)
    # Se avisa si el guía o el bote quedaron en dos salidas que coinciden en horario
    if anterior:
        for cf in detectar_conflictos_asignacion(anterior["fecha"]):
            if cf["mensaje"] not in alertas:
                alertas.append(cf["mensaje"])
    # Lo que no cupo con un guía SÍ es un aviso: hay que dividir la salida.
    if no_cupo:
        alertas.append(no_cupo)
    return {"status": "ok", "alertas": alertas, "grupo": del_grupo}


@app.post("/api/grupos/{grupo_id}/confirmar")
def confirmar_grupo(grupo_id: int, confirmar: bool = True, user: dict = Depends(exige("reservas", escribir=True))):
    """Confirma un grupo, o lo deshace si confirmar=false."""
    import sugerencias
    conn = get_connection()
    try:
        if confirmar:
            conn.execute("UPDATE grupo SET confirmado_por_recepcion = 1 WHERE id = ?", (grupo_id,))
        else:
            # Deshacerlo también descarta la sospecha que lo originó: si alguien lo separó
            # es porque estaba mal, y volver a proponérselo mañana sería discutirle.
            sugerencias.deshacer(conn, grupo_id, user.get("username"))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.get("/api/grupos/sugerencias")
def grupos_sugerencias(user: dict = Depends(exige("reservas"))):
    """Habitaciones que podrían ser familia o venir juntas, para que recepción decida.

    Se recalcula al pedirla —igual que el congelado de restaurantes— para que aparezcan
    también las que surgen de un cambio hecho a mano y no solo de la última importación.
    """
    import sugerencias
    conn = get_connection()
    try:
        sugerencias.detectar(conn)
        conn.commit()
        return sugerencias.pendientes(conn)
    finally:
        conn.close()


@app.post("/api/grupos/sugerencias/{sugerencia_id}/confirmar")
def confirmar_sugerencia(sugerencia_id: int,
                         user: dict = Depends(exige("reservas", escribir=True))):
    """Sí son familia: quedan ligadas con todo lo que eso implica."""
    import sugerencias
    conn = get_connection()
    try:
        grupo_id = sugerencias.confirmar(conn, sugerencia_id, user.get("username"))
        if grupo_id is None:
            raise HTTPException(status_code=404, detail="Esa sugerencia ya fue contestada")
        conn.commit()
    finally:
        conn.close()
    # El itinerario del huésped y el reparto del comedor cambian con el grupo.
    _publicar_en_segundo_plano()
    return {"status": "ok", "grupo_id": grupo_id}


# ---------- CAMBIO DE HABITACIÓN A MITAD DE ESTADÍA ----------
#
# Dos reservas que son UNA estadía. Lo pidió el lodge: «a nivel de Opera se maneja como
# un check out y un check in en la nueva habitación, pero para nosotros a nivel operativo
# debería manejarse como un simple cambio de habitación».
#
# El porqué de cada decisión está en estadias.py. Aquí van las puertas, y lo que hay que
# rehacer cuando alguien contesta: el itinerario del huésped, que puede haberse mandado ya.

def _rehacer_itinerarios(conn, conf_nos, motivo):
    """Rearma el itinerario de estas estadías después de ligarlas o separarlas.

    LO EDITADO A MANO NO SE PISA. Es la regla que ya aplica el sistema cuando se quita
    un tour: ahí hay texto de una persona y no hay forma segura de saber qué parte
    corresponde a qué. Se le agrega lo que falta, se le quitan las filas repetidas y se
    avisa para que recepción lo revise antes de mandarlo.

    Hace falta porque el cambio puede confirmarse TARDE —se rompe algo en la 6 y hay que
    mover al huésped hoy—, cuando el itinerario ya existe y quizá ya se mandó.
    """
    import json as _j
    hechos = []
    for conf_no in {_est.ancla(conn, c) for c in conf_nos}:
        datos = itin.datos_de_reserva(conn, conf_no)
        if not datos:
            continue
        actuales, _ = itin.construir_itinerario(datos)
        fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?",
                            (conf_no,)).fetchone()
        if not fila or not dict(fila)["editado"]:
            _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], actuales,
                                editado=0)
            hechos.append({"conf_no": conf_no, "resultado": "regenerado"})
            continue
        d = dict(fila)
        guardadas = _j.loads(d["filas_json"])
        faltantes = itin.detectar_faltantes(guardadas, actuales)
        combinadas, _repetidas = itin.quitar_duplicadas(
            itin.incorporar_faltantes(guardadas, faltantes))
        _guardar_itinerario(
            conn, conf_no, d["nombre_bienvenida"], combinadas, editado=1,
            aviso=(f"{motivo} El itinerario estaba editado a mano, así que se le agregó "
                   f"lo nuevo pero no se le quitó nada. Revisá el día de llegada y el de "
                   f"salida antes de volver a mandarlo."))
        hechos.append({"conf_no": conf_no, "resultado": "revisar a mano"})
    return hechos


def _limpiar_itinerarios_sueltos(conn, cadena):
    """Borra el itinerario de las mitades que ya no son el ancla.

    Si se quedaran, el huésped tendría dos documentos otra vez — y el de la segunda
    mitad seguiría abriendo con una llegada que no existe.
    """
    sobran = [c for c in cadena[1:]]
    if not sobran:
        return 0
    marcas = ",".join("?" * len(sobran))
    return conn.execute(
        f"DELETE FROM itinerario WHERE conf_no IN ({marcas})", sobran).rowcount


def _consecuencias_del_cambio(conn, conf_nos, motivo, limpiar=None):
    """Rearma los itinerarios DESPUÉS de que la decisión ya quedó guardada.

    LA DECISIÓN Y SU CONSECUENCIA VAN EN TRANSACCIONES SEPARADAS, y hace falta de
    verdad. Antes todo iba en una sola con el `commit` al final: si rearmar el itinerario
    reventaba, la excepción salía por el `finally` sin commitear y SQLite revertía
    también la confirmación. Recepción tocaba «Sí», la fila no se iba, y no había forma
    de saber por qué — la decisión se perdía por un problema de otra cosa.

    Y hay con qué reventar: en la base de verdad hay itinerarios editados a mano, con
    filas que el sistema no escribió. Si eso falla, el cambio queda confirmado igual y se
    devuelve el motivo para decirlo en pantalla, en vez de tragárselo.
    """
    try:
        if limpiar:
            _limpiar_itinerarios_sueltos(conn, limpiar)
        hechos = _rehacer_itinerarios(conn, conf_nos, motivo)
        conn.commit()
        return len(hechos), None
    except Exception as e:
        conn.rollback()
        traceback.print_exc()
        return 0, (f"El cambio quedó guardado, pero el itinerario no se pudo rearmar "
                   f"({type(e).__name__}). Abrilo desde Reservas y revisalo a mano.")


@app.get("/api/estadias/cambios")
def cambios_de_habitacion(user: dict = Depends(exige("reservas"))):
    """Lo que hay por contestar y lo ya confirmado, para la pantalla de Reservas.

    Se vuelve a detectar al pedirlo —igual que las sugerencias de grupo— para que
    aparezcan también los cambios que surgen de una corrección hecha a mano y no solo
    los de la última importación.
    """
    conn = get_connection()
    try:
        _est.detectar(conn)
        _est.avisar(conn)
        conn.commit()
        return {"pendientes": _est.pendientes(conn),
                "confirmados": _est.confirmados(conn)}
    finally:
        conn.close()


@app.post("/api/estadias/cambios/{tramo_id}/confirmar")
def confirmar_cambio_habitacion(tramo_id: int,
                                user: dict = Depends(exige("reservas", escribir=True))):
    """Sí es un cambio de habitación: las dos reservas pasan a ser una sola estadía."""
    conn = get_connection()
    try:
        try:
            t = _est.confirmar(conn, tramo_id, user.get("username"))
        except _est.CambioInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        if not t:
            raise HTTPException(status_code=404, detail="Ese cambio ya fue contestado")
        # LA DECISIÓN SE GUARDA AQUÍ, antes de tocar ningún itinerario.
        _est.avisar(conn)
        conn.commit()
        hechos, aviso = _consecuencias_del_cambio(
            conn, [t["conf_no_anterior"]],
            "Se confirmó que es un cambio de habitación y las dos reservas pasaron a ser "
            "un solo itinerario.",
            limpiar=_est.cadena_de(conn, t["conf_no_anterior"]))
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "itinerarios": hechos, "aviso": aviso}


@app.post("/api/estadias/cambios/{tramo_id}/descartar")
def descartar_cambio_habitacion(tramo_id: int,
                                user: dict = Depends(exige("reservas", escribir=True))):
    """No es un cambio de habitación. No se vuelve a preguntar por este par."""
    conn = get_connection()
    try:
        _est.descartar(conn, tramo_id, user.get("username"))
        _est.avisar(conn)
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/estadias/cambios/{tramo_id}/deshacer")
def deshacer_cambio_habitacion(tramo_id: int,
                               user: dict = Depends(exige("reservas", escribir=True))):
    """Vuelve a separarlas. Esta decisión se puede equivocar y pesa más que la de grupos.

    Al separarlas cada reserva recupera su propio itinerario — con su llegada y su
    salida—, que es como estaba antes de confirmar.
    """
    conn = get_connection()
    try:
        t = _est.deshacer(conn, tramo_id, user.get("username"))
        if not t:
            raise HTTPException(status_code=404, detail="Ese cambio no está confirmado")
        _est.avisar(conn)
        conn.commit()
        hechos, aviso = _consecuencias_del_cambio(
            conn, [t["conf_no_anterior"], t["conf_no_siguiente"]],
            "Se deshizo el cambio de habitación y cada reserva volvió a tener su propio "
            "itinerario.")
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "itinerarios": hechos, "aviso": aviso}


@app.post("/api/estadias/cambios/ligar")
def ligar_cambio_habitacion(payload: dict,
                            user: dict = Depends(exige("reservas", escribir=True))):
    """Marca a mano que una reserva continúa en otra habitación.

    ES LA MITAD QUE IMPORTA CUANDO EL CAMBIO ES DE HOY. Se rompe algo en la 6 y hay que
    mover al huésped ya: no hay nada que detectar con días de anticipación, lo sabe una
    persona y tiene que poder decirlo en el momento — aunque el itinerario ya se haya
    mandado.
    """
    anterior = str(payload.get("conf_no_anterior") or "").strip()
    siguiente = str(payload.get("conf_no_siguiente") or "").strip()
    if not anterior or not siguiente:
        raise HTTPException(status_code=400,
                            detail="Hay que elegir las dos reservas.")
    conn = get_connection()
    try:
        try:
            _est.ligar(conn, anterior, siguiente, usuario=user.get("username"))
        except _est.CambioInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        _est.avisar(conn)
        conn.commit()
        hechos, aviso = _consecuencias_del_cambio(
            conn, [anterior],
            "Se marcó un cambio de habitación y las dos reservas pasaron a ser un solo "
            "itinerario.",
            limpiar=_est.cadena_de(conn, anterior))
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "itinerarios": hechos, "aviso": aviso}


@app.get("/api/estadias/habitaciones")
def habitaciones_para_mudar(conf_no: str, user: dict = Depends(exige("reservas"))):
    """Cada habitación del lodge y en qué estado está para las noches que le quedan.

    Es lo que mira recepción al elegir a dónde mover al huésped: las libres se pueden
    elegir y las ocupadas se ven, con el nombre de quién está adentro, pero no se pueden
    elegir. Enseñar las ocupadas en gris y no esconderlas es a propósito — si no
    aparecen, la pregunta «¿y por qué no puedo usar la 12?» no tiene respuesta en
    pantalla y se contesta llamando por radio.
    """
    conn = get_connection()
    try:
        filas = _est.estado_de_las_habitaciones(conn, conf_no)
    finally:
        conn.close()
    return {"habitaciones": filas,
            "libres": sum(1 for f in filas if f["estado"] == "libre")}


@app.post("/api/estadias/cambios/mover")
def mover_de_habitacion(payload: dict,
                        user: dict = Depends(exige("reservas", escribir=True))):
    """Mueve una reserva a otra habitación. ES EL CAMBIO DE HOY, EL DEL DAÑO.

    Se rompe algo en la 6 y hay que pasar al huésped a la 8 ya. El cuarto nuevo todavía
    no tiene reserva —Opera lo registra después— así que el lodge crea la que falta y
    la estadía queda con la misma forma que una mudanza pactada. Ver estadias.mover().
    """
    conf_no = str(payload.get("conf_no") or "").strip()
    room_no = str(payload.get("room_no") or "").strip()
    if not conf_no or not room_no:
        raise HTTPException(status_code=400,
                            detail="Hay que elegir la reserva y la habitación.")
    conn = get_connection()
    try:
        try:
            _tramo, nuevo = _est.mover(conn, conf_no, room_no,
                                       usuario=user.get("username"))
        except _est.CambioInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        # La mudanza queda guardada ANTES de tocar el itinerario: el huésped ya está en
        # el cuarto nuevo y la operación de esta noche depende de eso, no del documento.
        _est.avisar(conn)
        conn.commit()
        hechos, aviso = _consecuencias_del_cambio(
            conn, [conf_no],
            f"Se movió al huésped a la habitación {room_no} y el itinerario pasó a ser "
            f"uno solo para toda la estadía.",
            limpiar=_est.cadena_de(conn, conf_no))
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "conf_no_nuevo": nuevo, "itinerarios": hechos,
            "aviso": aviso}


@app.post("/api/grupos/sugerencias/{sugerencia_id}/descartar")
def descartar_sugerencia(sugerencia_id: int,
                         user: dict = Depends(exige("reservas", escribir=True))):
    """No son familia. No se vuelve a preguntar."""
    import sugerencias
    conn = get_connection()
    sugerencias.descartar(conn, sugerencia_id, user.get("username"))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/grupos/ligar")
def ligar_habitaciones(payload: dict, user: dict = Depends(exige("reservas", escribir=True))):
    """Liga habitaciones a mano, cuando el sistema no lo sospechó.

    Hace falta porque recepción se entera de cosas que el reporte no dice: la familia
    que llamó por teléfono, los dos cuartos que reservaron por separado.
    """
    import sugerencias
    conf_nos = [str(c).strip() for c in (payload.get("conf_nos") or []) if str(c).strip()]
    if len(set(conf_nos)) < 2:
        raise HTTPException(status_code=400,
                            detail="Hay que elegir al menos dos habitaciones")
    conn = get_connection()
    try:
        existen = {r["conf_no"] for r in conn.execute(
            f"SELECT conf_no FROM reserva WHERE conf_no IN ({','.join('?' * len(conf_nos))})",
            conf_nos)}
        faltan = [c for c in conf_nos if c not in existen]
        if faltan:
            raise HTTPException(status_code=400,
                                detail=f"No existe la reserva {', '.join(faltan)}")
        grupo_id = sugerencias.ligar(conn, conf_nos, motivo="manual")
        conn.commit()
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "grupo_id": grupo_id}


@app.post("/api/reservas/{conf_no}/guia")
def confirmar_guia_reserva(conf_no: str, guia: str = None, confirmar: bool = True, user: dict = Depends(exige("reservas", escribir=True))):
    conn = get_connection()
    if guia:
        conn.execute("UPDATE reserva SET guia_sugerido = ?, guia_confirmado = 1 WHERE conf_no = ?", (guia, conf_no))
    elif confirmar:
        conn.execute("UPDATE reserva SET guia_confirmado = 1 WHERE conf_no = ?", (conf_no,))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/entradas-sinac/{entrada_id}/marcar")
def marcar_entrada(entrada_id: int, estado: str = "COMPRADA", user: dict = Depends(exige("sinac", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE entrada_sinac SET estado = ? WHERE id = ?", (estado, entrada_id))
    conn.commit()
    conn.close()
    return {"status": "ok"}


# ---------- LA BITÁCORA DE CAMBIOS ----------
#
# AQUÍ VIVÍA LA SINCRONIZACIÓN ENTRE DOS ESTACIONES. El sistema se diseñó para correr en
# Sierpe y en Drake, cada una con su base, intercambiándose los cambios cuando hubiera
# señal. Nunca llegó a haber una segunda estación: corre en un solo servidor, y el
# secreto que habilitaba esas puertas (HOTEL_SYNC_TOKEN) nunca se puso, así que
# respondían 404 desde el primer día.
#
# Lo que quedaba era un hilo despertándose cada 30 segundos, para siempre, a leer un
# archivo de configuración que no existe, y cuatro direcciones abiertas que de haberse
# encendido por error leían todas las reservas y escribían en la base.
#
# LO QUE SÍ SE QUEDA, Y HAY QUE DECIRLO CLARO: la tabla 'sync_log' y sus nueve
# disparadores. Ya no son el diario de una sincronización — son LA BITÁCORA DE CAMBIOS,
# y es de lo que vive /api/cambios: cada computadora del lodge pregunta cada seis
# segundos si alguien tocó algo, y la respuesta es el último número de esa tabla.
# Quitarla dejaría todas las pantallas sin refresco automático.
import init_db as _bd

_startup_conn = get_connection()
_bd.podar_bitacora(_startup_conn)
_startup_conn.close()


@app.get("/api/cambios")
def cambios(user: dict = Depends(current_user)):
    """Huella del estado de los datos compartidos, para refrescar solo si hace falta.

    Todas las computadoras la piden cada pocos segundos, así que tiene que ser barata:
    son agregados sobre índices o sobre tablas chicas, nunca un recorrido de reserva
    ni de tour_asignado. Si el número que devuelve cambió, alguien tocó algo.

    Lo que se vigila:
      · sync_log      — reservas, tours, guías, botes, grupos y entradas SINAC, que ya
                        anotan cada cambio ahí por medio de los disparadores.
      · itinerario    — su fecha de actualización cambia con cada edición.
      · amenidad_tarea, alerta — cuántas hay y cuántas están cerradas.
      · restaurantes  — cambios de mesa y horas de cena; la hora se suma en número
                        ('19:30' → 1930) porque cambiar la hora no cambia el total.
      · entrada_sinac — cuántas hay. Hace falta contarlas aparte porque los disparadores
                        solo anotan altas y modificaciones: cuando el sistema BORRA
                        entradas duplicadas o sin dueño, sync_log no se mueve y una
                        pantalla abierta seguía mostrando filas que ya no existen.
    """
    conn = get_connection()
    fila = conn.execute("""
        SELECT (SELECT COALESCE(MAX(id), 0)              FROM sync_log)            AS operacion,
               (SELECT COUNT(*)                          FROM itinerario)          AS itinerarios,
               (SELECT COALESCE(MAX(actualizado_en), '') FROM itinerario)          AS itin_fecha,
               (SELECT COUNT(*)                          FROM amenidad_tarea)      AS amenidades,
               (SELECT COUNT(*) FROM amenidad_tarea WHERE estado = 'HECHA')        AS amen_hechas,
               (SELECT COALESCE(MAX(id), 0)              FROM alerta)              AS alertas,
               (SELECT COUNT(*) FROM alerta WHERE resuelto = 0)                    AS alertas_abiertas,
               (SELECT COUNT(*)                          FROM restaurante_cambio)  AS rest_cambios,
               (SELECT COUNT(*)                          FROM restaurante_hora)    AS rest_horas,
               (SELECT COALESCE(SUM(CAST(REPLACE(COALESCE(hora, '0'), ':', '') AS INTEGER)), 0)
                  FROM restaurante_hora)                                           AS rest_suma,
               (SELECT COUNT(*)                          FROM entrada_sinac)        AS sinac,
               (SELECT COUNT(*) FROM sugerencia_grupo WHERE estado = 'PENDIENTE')   AS sug_grupo
    """).fetchone()
    conn.close()
    # Se manda también la versión del sistema, aprovechando que esta consulta ya va y
    # viene cada pocos segundos: así la pantalla puede avisar sola si el servidor fue
    # actualizado mientras alguien tenía el sistema abierto.
    return {"version": "-".join(str(v) for v in tuple(fila)),
            "version_sistema": _version_sistema()["version"]}


# ---------------------------------------------------------------------------
# Avisos al celular
# ---------------------------------------------------------------------------
# Apagados si no están las llaves (HOTEL_PUSH_PRIVADA y HOTEL_PUSH_PUBLICA), igual que
# la sincronización y la puerta del portal. Ver notificaciones.py.

@app.get("/api/avisos/estado")
def avisos_estado(user: dict = Depends(current_user)):
    """Si los avisos están configurados, y qué le falta a quien pregunta.

    Devuelve también la llave pública, que es lo que el navegador necesita para poder
    suscribirse, y cuántos aparatos tiene ya registrados esta persona.
    """
    import notificaciones as notif
    est = notif.estado()
    conn = get_connection()
    try:
        est["mis_aparatos"] = notif.suscripciones_de(conn, user["id"])
        # Los avisos van a todo el personal, sin mirar permisos: fue una decisión del
        # hotel. Quien tiene que preparar algo se entera, tenga o no esa pantalla.
        est["puede_recibir"] = True
        # Aun así se le dice si no podrá abrir la pantalla al tocar el aviso, para que
        # no parezca que la app falla cuando en realidad es su permiso.
        est["abre_amenidades"] = auth.puede(user, "amenidades")
    finally:
        conn.close()
    if est["activo"] and not est["abre_amenidades"]:
        est["motivo"] = ("Recibirás los avisos, pero tu usuario no tiene acceso a la "
                         "pantalla Amenidades, así que al tocarlos no se abrirá.")
    return est


@app.post("/api/avisos/suscribir")
async def avisos_suscribir(payload: dict, user: dict = Depends(current_user)):
    """Registra este aparato para recibir avisos."""
    import notificaciones as notif
    if not notif.habilitado():
        raise HTTPException(status_code=503,
                            detail="Los avisos al celular no están configurados.")
    conn = get_connection()
    try:
        ok, problema = notif.guardar_suscripcion(
            conn, user["id"], payload.get("suscripcion"), payload.get("aparato"))
        if not ok:
            raise HTTPException(status_code=400, detail=problema)
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/avisos/baja")
async def avisos_baja(payload: dict, user: dict = Depends(current_user)):
    """Quita este aparato. Solo puede quitar los suyos."""
    import notificaciones as notif
    endpoint = (payload or {}).get("endpoint")
    if not endpoint:
        raise HTTPException(status_code=400, detail="Falta la dirección del aparato.")
    conn = get_connection()
    try:
        suya = conn.execute(
            "SELECT 1 FROM suscripcion_push WHERE endpoint = ? AND usuario_id = ?",
            (endpoint, user["id"])).fetchone()
        if not suya:
            raise HTTPException(status_code=404, detail="Ese aparato no es tuyo.")
        notif.borrar_suscripcion(conn, endpoint)
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/avisos/prueba")
def avisos_prueba(user: dict = Depends(current_user)):
    """Se manda un aviso a sí mismo.

    Existe porque activar las notificaciones tiene varios pasos que pueden fallar en
    silencio —el permiso del navegador, la app instalada en el iPhone, las llaves del
    servidor—. Sin un botón de prueba, la persona no sabe si quedó activo hasta que pase
    algo de verdad, y si no pasa nada no sabe si es que no hay avisos o que no funciona.
    """
    import notificaciones as notif
    if not notif.habilitado():
        raise HTTPException(status_code=503,
                            detail="Los avisos al celular no están configurados.")
    conn = get_connection()
    try:
        aparatos = notif.suscripciones_de(conn, user["id"])
    finally:
        conn.close()
    if not aparatos:
        raise HTTPException(
            status_code=400,
            detail="Este aparato todavía no está activado para recibir avisos.")
    notif.enviar_a_uno(user["id"], "Prueba de aviso",
                       "Si ves esto, los avisos funcionan en este aparato.")
    return {"status": "ok", "aparatos": len(aparatos)}


# ---------------------------------------------------------------------------
# Puerta del portal del huésped
# ---------------------------------------------------------------------------
# El portal del huésped es OTRO sistema, con su propia base y su propio despliegue. Lo
# único que necesita de aquí es poder comprobar que una reserva existe, para que el
# huésped que se registra en su celular sea de verdad un huésped.
#
# Va aquí, con las rutas de sincronización, porque es de la misma naturaleza: la llama
# otra máquina, no una persona, así que se identifica con un secreto compartido y no con
# una sesión de usuario. Y como esas, si no hay secreto definido queda apagada (404): una
# puerta que lee datos de huéspedes no debe quedar abierta en una instalación que no la
# usa. Toda la lógica está en portal.py, que solo LEE la base.

# ---------- TCRC_CHAT (chat de finanzas): conteos de operación, solo lectura ----------
# La llama el servidor de TCRC_CHAT, no una persona: se identifica con TCRC_CHAT_TOKEN.
# Sin esa variable queda apagada (404). No devuelve nombres; ver tcrc_chat.py.
import tcrc_chat as _tcrc_chat


@app.get("/api/externo/movimiento")
def externo_movimiento(desde: str, hasta: str, x_tcrc_token: str = Header(None)):
    _tcrc_chat.exigir_token(x_tcrc_token)
    return _tcrc_chat.movimiento(desde, hasta)


@app.post("/api/portal/verificar")
async def portal_verificar(payload: dict, x_portal_token: str = Header(None)):
    """Comprueba una reserva por número + apellido + fecha de llegada.

    Responde {"encontrada": false} para cualquier fallo, sin decir en qué campo falló:
    distinguir 'ese número no existe' de 'el apellido no coincide' le confirmaría a un
    extraño que el número es bueno.
    """
    import portal as _portal
    if not _portal.habilitado():
        raise HTTPException(status_code=404,
                            detail="El portal del huésped no está habilitado")
    if not _portal.token_valido(x_portal_token):
        raise HTTPException(status_code=401, detail="Token de portal inválido")

    conn = get_connection()
    try:
        return _portal.verificar(conn,
                                 payload.get("conf_no"),
                                 payload.get("apellido"),
                                 payload.get("llegada"))
    finally:
        conn.close()


# AQUÍ ESTABAN /api/sync/estado, /api/sync/ahora, /api/sync/pending y /api/sync/apply.
# Las dos últimas no llevaban sesión de usuario —las llamaba la otra estación, no una
# persona— y leían todas las reservas o escribían en la base. Se fueron con el resto de
# la sincronización entre estaciones: ver la nota de la bitácora de cambios, más arriba.


# ---------- OPERA CLOUD (traer reservas del PMS automáticamente) ----------
import opera_sync

# El hilo arranca siempre, esté o no configurado: por dentro comprueba en cada vuelta
# y no hace nada hasta que haya credenciales y alguien lo encienda desde la pantalla.
# Así encender la sincronización no obliga a reiniciar el servidor.
opera_sync.iniciar_en_segundo_plano()


@app.get("/api/opera/estado")
def opera_estado(user: dict = Depends(exige("importar"))):
    """Cómo va la conexión con Opera, para la pantalla de Importar."""
    cfg = opera_sync.cargar_config()
    desde, hasta = opera_sync.ventana(cfg)
    atras, adelante = opera_sync.dias_de_ventana(cfg)
    faltan = opera_sync.faltantes()
    return {
        "configurado": not faltan,
        # Solo los NOMBRES de las variables que faltan. Los valores son credenciales y
        # no salen nunca del servidor, ni siquiera hacia un usuario con permisos.
        "faltantes": faltan,
        "config": cfg,
        # Los días EFECTIVOS, que es lo que la pantalla debe mostrar. Antes se pintaba
        # el valor guardado y podía contradecir a la ventana de al lado —"1 día atrás"
        # sobre un rango de 15—, justo cuando alguien estaba diagnosticando algo.
        "ventana": {"desde": desde, "hasta": hasta,
                    "dias_atras": atras, "dias_adelante": adelante},
        "ultimo_ciclo": opera_sync.estado(),
        # El historial sí sobrevive a un reinicio, así que es lo que permite responder
        # "¿sincronizó ayer?" y ver una racha de fallos.
        "por_dia": opera_sync.resumen_de_dias(7),
        "historial": opera_sync.historial(15),
    }


@app.post("/api/opera/config")
async def opera_config(payload: dict, user: dict = Depends(exige("importar", escribir=True))):
    """Guarda el encendido, los dos intervalos y la ventana de fechas.

    Se aceptan solo esos valores y se acotan a rangos con sentido: esta configuración la
    escribe una pantalla, y un intervalo de 0 minutos o una ventana de tres años dejarían
    al sistema llamando a Opera sin parar.

    'minutos_entre_cambios' admite el 0 y los demás no: ahí el 0 no es un descuido, es
    apagar la pasada corta y quedarse solo con el recorrido profundo. Por eso su mínimo
    es 0 y el acotado lo respeta.
    """
    cfg = opera_sync.cargar_config()
    if "activo" in payload:
        cfg["activo"] = bool(payload["activo"])
    for clave, minimo, maximo in (("intervalo_minutos", 5, 1440),
                                  ("minutos_entre_cambios", 0, 1440),
                                  ("dias_atras", 0, 30),
                                  ("dias_adelante", 1, 365)):
        if clave in payload:
            try:
                cfg[clave] = max(minimo, min(int(payload[clave]), maximo))
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail=f"{clave} debe ser un número")
    opera_sync.guardar_config(cfg)
    return {"guardado": True, "config": cfg}


@app.post("/api/opera/probar")
def opera_probar(user: dict = Depends(exige("importar", escribir=True))):
    """Comprueba que las credenciales sirven, sin tocar la base."""
    import opera_cloud
    faltan = opera_sync.faltantes()
    if faltan:
        return {"estado": "SIN_CONFIGURAR", "faltantes": faltan}
    try:
        opera_cloud.obtener_token()
    except Exception as e:
        return {"estado": "FALLO", "detalle": str(e).splitlines()[0][:300]}
    return {"estado": "OK", "esquema": opera_cloud.tipo_de_autenticacion()}


@app.post("/api/opera/vista-previa")
def opera_vista_previa(user: dict = Depends(exige("importar", escribir=True))):
    """Descarga de Opera y muestra qué llegaría, SIN escribir nada en la base.

    Es el paso previo obligado antes de encender la sincronización: los nombres de
    campo de OHIP cambian entre instalaciones, y así se ve si algún dato viene vacío
    antes de que entre a la operación.
    """
    return opera_sync.sincronizar(cargar=False)


@app.post("/api/opera/sincronizar")
def opera_sincronizar(user: dict = Depends(exige("importar", escribir=True))):
    """Ejecuta un ciclo completo ahora mismo, sin esperar al automático."""
    return opera_sync.sincronizar(cargar=True)


@app.post("/api/opera/credenciales")
async def opera_credenciales(payload: dict,
                             user: dict = Depends(exige("usuarios", escribir=True))):
    """Guarda las credenciales de Opera en el servidor y las aplica de inmediato.

    Lo normal es ponerlas como variables de entorno en el hosting, y si están puestas
    ahí, MANDAN sobre esto. Pero quien opera el hotel no siempre tiene acceso a ese
    panel —puede estar a nombre de otra persona—, y entonces la conexión queda
    bloqueada por un trámite que no depende del sistema. Esto le da una salida.

    Se guardan en un archivo de la carpeta de datos, NO en la base: la base se descarga
    entera desde la pantalla de respaldo, y unas credenciales ahí viajarían en cada
    copia.

    Pide permiso de administración de usuarios, no el de Importar: es configuración del
    servidor, no una tarea del día.

    NUNCA devuelve valores, solo qué nombres se guardaron y cuáles siguen faltando.
    """
    import opera_cloud as oc

    valores = payload.get("credenciales")
    if isinstance(payload.get("texto"), str) and payload["texto"].strip():
        # Se acepta pegar el mismo bloque 'NOMBRE=valor' del panel del hosting, para no
        # tener que reescribir campo por campo lo que ya se tiene preparado.
        valores = oc.leer_texto_de_credenciales(payload["texto"])
    if not isinstance(valores, dict):
        raise HTTPException(status_code=400,
                            detail="No se reconoció ninguna credencial")
    try:
        guardadas, faltan = oc.guardar_credenciales(valores)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    return {"guardadas": guardadas, "faltantes": faltan,
            "configurado": not faltan}


# ---------------------------------------------------------------------------
# Cuándo fue el último respaldo
# ---------------------------------------------------------------------------
#
# EL BOTÓN NO ALCANZA. Bajar el respaldo es un botón que alguien tiene que acordarse de
# apretar, y nada en la pantalla decía cuándo se apretó por última vez. Un respaldo que
# se cree hecho y lleva cuatro meses sin hacerse es peor que no tener botón: da una
# tranquilidad falsa. Aquí queda anotado, y la pantalla lo dice.
#
# SE ANOTA AL TERMINAR DE MANDAR EL ARCHIVO, no al pedirlo: si se corta a mitad —el
# internet del lodge se cae a mitad de una descarga de varios megas— no se anota nada,
# que es lo correcto.
#
# LO QUE ESTO NO PUEDE SABER es si el archivo se guardó en un lugar seguro después. Por
# eso la pantalla dice «última descarga» y no «último respaldo»: lo que el sistema vio
# fue una descarga.
RESPALDO_BASE = "ultimo_respaldo_base"
RESPALDO_ARCHIVOS = "ultimo_respaldo_archivos"

# A partir de cuántos días sin bajar nada la pantalla lo marca en rojo. Un mes: la
# instrucción de la pantalla es «una vez por semana y antes de cada despliegue», así que
# treinta días son cuatro avisos desoídos, no un descuido de un día.
DIAS_SIN_RESPALDO_QUE_PREOCUPAN = 30


def _anotar_respaldo(clave):
    """Deja escrito que ese respaldo terminó de bajarse. No puede fallar hacia afuera:
    tumbar una descarga que ya salió bien por no poder anotarla sería al revés."""
    try:
        conn = get_connection()
        try:
            conn.execute(
                "INSERT INTO config_estacion (clave, valor) VALUES (?, ?) "
                "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
                (clave, reloj.marca()))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _terminar_respaldo(carpeta, clave):
    """Limpia la carpeta temporal y anota el respaldo, en ese orden."""
    import shutil as _sh
    _sh.rmtree(carpeta, ignore_errors=True)
    _anotar_respaldo(clave)


def _cuanto_hace(marca_iso):
    """{cuando, dias, hace_falta} a partir de la marca guardada."""
    if not marca_iso:
        return {"cuando": None, "dias": None, "hace_falta": True}
    try:
        dia = datetime.date.fromisoformat(str(marca_iso)[:10])
    except ValueError:
        return {"cuando": None, "dias": None, "hace_falta": True}
    dias = (reloj.hoy() - dia).days
    return {"cuando": marca_iso, "dias": dias,
            "hace_falta": dias >= DIAS_SIN_RESPALDO_QUE_PREOCUPAN}


@app.get("/api/respaldo/estado")
def respaldo_estado(user: dict = Depends(exige("usuarios"))):
    """Cuándo se bajó por última vez cada respaldo. Lo pide la pantalla de Usuarios."""
    conn = get_connection()
    try:
        guardado = {r["clave"]: r["valor"] for r in conn.execute(
            "SELECT clave, valor FROM config_estacion WHERE clave IN (?, ?)",
            (RESPALDO_BASE, RESPALDO_ARCHIVOS))}
    finally:
        conn.close()
    return {"base": _cuanto_hace(guardado.get(RESPALDO_BASE)),
            "archivos": _cuanto_hace(guardado.get(RESPALDO_ARCHIVOS)),
            "dias_que_preocupan": DIAS_SIN_RESPALDO_QUE_PREOCUPAN}


@app.get("/api/respaldo")
def descargar_respaldo(user: dict = Depends(exige("usuarios"))):
    """Una copia completa y consistente de la base, para descargar y guardar afuera.

    POR QUÉ ESTO EXISTE. Hasta ahora el respaldo estaba solo documentado, y hacerlo
    exigía el CLI de Railway y tres comandos encadenados con base64. En la práctica eso
    significa que no se hace nunca. El volumen de Railway tampoco se respalda solo: si
    se pierde, se pierde todo.

    POR QUÉ NO SE COPIA EL ARCHIVO Y YA. La base corre en modo WAL: los últimos cambios
    viven en 'hotel.db-wal' hasta que SQLite los integra. Copiar 'hotel.db' tal cual
    puede dejar afuera justo lo más reciente —y un respaldo al que le falta el último
    día es peor que ninguno, porque nadie lo sabe hasta que hace falta—. Se usa
    'sqlite3.backup()', que es el mecanismo propio de SQLite y produce una copia
    consistente aunque haya escrituras en curso.

    Lo pide la pantalla de Usuarios, que es la de administración.
    """
    import shutil
    import sqlite3
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask

    origen = get_connection()
    carpeta = tempfile.mkdtemp(prefix="respaldo_")
    destino_ruta = os.path.join(carpeta, "hotel.db")
    try:
        destino = sqlite3.connect(destino_ruta)
        try:
            origen.backup(destino)
        finally:
            destino.close()
    finally:
        origen.close()

    marca = reloj.ahora().strftime("%Y-%m-%d_%H%M")
    return FileResponse(
        destino_ruta, media_type="application/octet-stream",
        filename=f"corcovado_respaldo_{marca}.db",
        # Se borra la carpeta temporal cuando termina de enviarse —sin esto, cada
        # respaldo dejaría una copia entera de la base en el disco del servidor— y ahí
        # mismo queda anotada la fecha, que es cuando se sabe que el archivo salió.
        background=BackgroundTask(_terminar_respaldo, carpeta, RESPALDO_BASE))


# ---------------------------------------------------------------------------
# Combustible: las boletas de solicitud
# ---------------------------------------------------------------------------
# VAN CON EL PERMISO DE TRANSPORTE y no con uno propio. Lo pidió el lodge así —«no quiero
# que sea tan invasivo, más como una función adicional en ese tab»— y es correcto además
# por tamaño: un permiso más es una casilla más que repartir en Usuarios, y quien pide
# combustible es quien ya maneja el transporte.

#
# MANTENIMIENTO (diésel) Y PROVEEDURÍA (gasolina) tienen la suya desde 2026-12-30. Es la
# misma boleta con otro dueño, así que las cuatro operaciones viven una sola vez aquí
# abajo y cada área pone su ruta y SU PERMISO en la firma, a la vista: quien pide diésel
# para la planta es quien ya maneja Mantenimiento, igual que en Transporte.

def _comb_listar(area, desde, hasta):
    """Las boletas del período y cuánto se pidió de cada producto.

    EL TOTAL ES LA RAZÓN DE DIGITALIZAR ESTO. Con las boletas en una carpeta, «cuánto
    diésel se pidió en noviembre» es contar a mano hoja por hoja, así que no se cuenta
    nunca — y entonces nadie sabe cuánto combustible entra al lodge.
    """
    import combustible as cb
    import combustible_inventario as ci
    conn = get_connection()
    try:
        resumen = cb.resumen(conn, desde=desde, hasta=hasta, area=area)
        boletas = cb.listar(conn, desde=desde, hasta=hasta, area=area)
        # EN QUÉ QUEDÓ CADA UNA en el Control de combustible: por recibir, recibida (cuánto
        # y dónde), no entró, o de antes de que empezara el control. Quien la pidió lo ve
        # sin tener acceso al Control (lo pidió el lodge: «cómo se verá el movimiento»).
        control = ci.estado_de_boletas(conn, [b["id"] for b in boletas])
        for b in boletas:
            b["control"] = control.get(b["id"])
        return {
            "area": area,
            "titulo": cb.AREAS[area]["titulo"],
            "tipo": cb.AREAS[area]["tipo"],
            "boletas": boletas,
            # 'totales' es por producto y 'resumen' lo junta en galones: lo que se
            # escribe son PICHINGAS, y ocho de 18 no se pueden comparar con cinco de 20
            # hasta pasarlas a la misma unidad.
            "totales": resumen["productos"],
            "resumen": resumen,
            "productos": cb.productos(conn, area=area),
            "renglones": list(cb.renglones_de(area)),
            "siguiente": cb.siguiente_numero(conn, area=area),
            "salidas": _comb_salidas_de_area(conn, ci, area, desde, hasta),
        }
    finally:
        conn.close()


def _comb_salidas_de_area(conn, ci, area, desde, hasta):
    """Lo que la pantalla del área necesita para registrar salidas: sus salidas del
    período, cuánto hay de SU combustible en cada lugar (para no sacar a ciegas) y las
    listas del formulario. Ver ci.salida con `area`."""
    combs = ci.combustibles_de_area(area)
    s = ci.saldos(conn)
    inicio = ci.fecha_inicio(conn)
    hoy = reloj.hoy().isoformat()
    return {
        "lista": ci.movimientos(conn, desde=desde, hasta=hasta, area=area),
        "saldos": {l: {k: s[l][k] for k in combs} for l in ci.LUGARES},
        "combustibles": {k: ci.COMBUSTIBLES[k] for k in combs},
        "lugares": ci.LUGARES,
        "destinos": ci.DESTINOS,
        "unidades": ci.unidades(conn),
        "inicio": inicio,
        "hoy": hoy,
        "empezo": hoy >= inicio,
    }


def _comb_salida_area(area, payload, user):
    """Registra una salida desde la pantalla del área. Igual que la del Control (409 si
    sale más de lo que hay, para preguntar), pero sin ser el encargado y marcada con el
    área. El permiso lo pone la ruta: el de escribir en esa área."""
    import combustible_inventario as ci
    conn = get_connection()
    try:
        return {"status": "ok", "resultado": ci.salida(
            conn, payload, usuario=user.get("username"), area=area)}
    except ci.FaltaConfirmar as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ci.MovimientoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


def _comb_borrar_salida_area(area, mov_id):
    """Borra una salida hecha por error desde su área: solo las que registró esa área."""
    import combustible_inventario as ci
    conn = get_connection()
    try:
        return {"status": "ok", "resultado": ci.borrar_mov(conn, mov_id, area=area)}
    except ci.MovimientoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


def _comb_crear(area, payload, user):
    """Crea una boleta. El PDF se baja aparte: no se guarda, se genera."""
    import combustible as cb
    conn = get_connection()
    try:
        # 'username' es lo que trae la sesión (auth._SQL_SESION). Se leía 'usuario', que
        # no existe, y todas las boletas quedaban sin quién las hizo en el sistema.
        quien = user.get("username") or user.get("usuario")
        return {"status": "ok", "boleta": cb.crear(conn, payload, usuario=quien, area=area)}
    except cb.BoletaInvalida as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


def _comb_pdf(area, boleta_id):
    """La boleta en PDF, para imprimirla y llevarla a la bomba.

    SE GENERA CADA VEZ y no se guarda: guardar el archivo sería guardar dos veces lo
    mismo, y el día que se corrigiera una fila el PDF guardado seguiría diciendo lo de
    antes. Es lo mismo que hace la orden de compra.

    SOLO LA DEL ÁREA: la boleta se pide por id, y sin esto quien tiene un permiso bajaría
    las de las otras áreas probando números.
    """
    import combustible as cb
    import combustible_pdf as cbpdf
    import proveeduria as pv
    conn = get_connection()
    try:
        d = cb.boleta(conn, boleta_id, area=area)
        if not d:
            raise HTTPException(status_code=404, detail="Esa boleta no existe")
        # La razón social sale de la configuración de proveeduría, que es donde ya vive:
        # escribirla otra vez aquí haría que el día que cambie saliera distinta en la
        # orden de compra y en la boleta.
        buf = cbpdf.generar(d, pv.cargar_config())
    finally:
        conn.close()
    return Response(
        content=buf.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition":
                 f'attachment; filename="{cb.AREAS[area]["archivo"]}_{d["numero"]}.pdf"'})


def _comb_borrar(area, boleta_id):
    """Borra una boleta creada por error. El número NO se reutiliza: ver cb.borrar."""
    import combustible as cb
    conn = get_connection()
    try:
        return {"status": "ok", "borrada": cb.borrar(conn, boleta_id, area=area)}
    except cb.BoletaInvalida as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


def _comb_editar(area, boleta_id, payload):
    """Corrige una boleta sin cambiarle el número. Con área, solo una de esa área (ver
    cb.editar); con None, la del Control de combustible."""
    import combustible as cb
    conn = get_connection()
    try:
        return {"status": "ok", "boleta": cb.editar(conn, boleta_id, payload, area=area)}
    except cb.BoletaInvalida as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


# LAS SALIDAS DESDE CADA ÁREA (2026-12-31). Van antes de las rutas con {boleta_id} y de
# las de reportes de Mantenimiento ({reporte_id}): «salida» caería en esas y daría 422.
@app.post("/api/combustible/salida")
def combustible_salida(payload: dict, user: dict = Depends(exige("transporte", escribir=True))):
    return _comb_salida_area("transporte", payload, user)


@app.delete("/api/combustible/salida/{mov_id}")
def combustible_salida_borrar(mov_id: int,
                              user: dict = Depends(exige("transporte", escribir=True))):
    return _comb_borrar_salida_area("transporte", mov_id)


@app.post("/api/mantenimiento/diesel/salida")
def diesel_mant_salida(payload: dict, user: dict = Depends(exige("mantenimiento", escribir=True))):
    return _comb_salida_area("mantenimiento", payload, user)


@app.delete("/api/mantenimiento/diesel/salida/{mov_id}")
def diesel_mant_salida_borrar(mov_id: int,
                              user: dict = Depends(exige("mantenimiento", escribir=True))):
    return _comb_borrar_salida_area("mantenimiento", mov_id)


@app.post("/api/proveeduria/gasolina/salida")
def gasolina_pv_salida(payload: dict, user: dict = Depends(exige("proveeduria", escribir=True))):
    return _comb_salida_area("proveeduria", payload, user)


@app.delete("/api/proveeduria/gasolina/salida/{mov_id}")
def gasolina_pv_salida_borrar(mov_id: int,
                              user: dict = Depends(exige("proveeduria", escribir=True))):
    return _comb_borrar_salida_area("proveeduria", mov_id)


@app.put("/api/combustible/{boleta_id}")
def combustible_editar(boleta_id: int, payload: dict,
                       user: dict = Depends(exige("transporte", escribir=True))):
    return _comb_editar("transporte", boleta_id, payload)


@app.put("/api/mantenimiento/diesel/{boleta_id}")
def diesel_mant_editar(boleta_id: int, payload: dict,
                       user: dict = Depends(exige("mantenimiento", escribir=True))):
    return _comb_editar("mantenimiento", boleta_id, payload)


@app.put("/api/proveeduria/gasolina/{boleta_id}")
def gasolina_pv_editar(boleta_id: int, payload: dict,
                       user: dict = Depends(exige("proveeduria", escribir=True))):
    return _comb_editar("proveeduria", boleta_id, payload)


@app.get("/api/combustible")
def combustible_listar(desde: str = None, hasta: str = None,
                       user: dict = Depends(exige("transporte"))):
    return _comb_listar("transporte", desde, hasta)


@app.post("/api/combustible")
def combustible_crear(payload: dict,
                      user: dict = Depends(exige("transporte", escribir=True))):
    return _comb_crear("transporte", payload, user)


@app.get("/api/combustible/{boleta_id}/pdf")
def combustible_pdf(boleta_id: int, user: dict = Depends(exige("transporte"))):
    return _comb_pdf("transporte", boleta_id)


@app.delete("/api/combustible/{boleta_id}")
def combustible_borrar(boleta_id: int,
                       user: dict = Depends(exige("transporte", escribir=True))):
    return _comb_borrar("transporte", boleta_id)


# El diésel de Mantenimiento. Las rutas van ANTES de las de los reportes por claridad;
# no chocan con ellas, que llevan un número donde éstas dicen «diesel».
@app.get("/api/mantenimiento/diesel")
def diesel_mant_listar(desde: str = None, hasta: str = None,
                       user: dict = Depends(exige("mantenimiento"))):
    return _comb_listar("mantenimiento", desde, hasta)


@app.post("/api/mantenimiento/diesel")
def diesel_mant_crear(payload: dict,
                      user: dict = Depends(exige("mantenimiento", escribir=True))):
    return _comb_crear("mantenimiento", payload, user)


@app.get("/api/mantenimiento/diesel/{boleta_id}/pdf")
def diesel_mant_pdf(boleta_id: int, user: dict = Depends(exige("mantenimiento"))):
    return _comb_pdf("mantenimiento", boleta_id)


@app.delete("/api/mantenimiento/diesel/{boleta_id}")
def diesel_mant_borrar(boleta_id: int,
                       user: dict = Depends(exige("mantenimiento", escribir=True))):
    return _comb_borrar("mantenimiento", boleta_id)


# La gasolina de Proveeduría.
@app.get("/api/proveeduria/gasolina")
def gasolina_pv_listar(desde: str = None, hasta: str = None,
                       user: dict = Depends(exige("proveeduria"))):
    return _comb_listar("proveeduria", desde, hasta)


@app.post("/api/proveeduria/gasolina")
def gasolina_pv_crear(payload: dict,
                      user: dict = Depends(exige("proveeduria", escribir=True))):
    return _comb_crear("proveeduria", payload, user)


@app.get("/api/proveeduria/gasolina/{boleta_id}/pdf")
def gasolina_pv_pdf(boleta_id: int, user: dict = Depends(exige("proveeduria"))):
    return _comb_pdf("proveeduria", boleta_id)


@app.delete("/api/proveeduria/gasolina/{boleta_id}")
def gasolina_pv_borrar(boleta_id: int,
                       user: dict = Depends(exige("proveeduria", escribir=True))):
    return _comb_borrar("proveeduria", boleta_id)


# ---------------------------------------------------------------------------
# Control de combustible (Controles financieros): el inventario
# ---------------------------------------------------------------------------
# MIRAR, CON EL PERMISO «Control de combustible». REGISTRAR, SOLO EL ENCARGADO: lo pidió
# el lodge —«las salidas las registra una sola persona encargada»—, así que el permiso en
# modificar no alcanza. Al encargado lo nombra quien administra.
#
# EL PERMISO ES PROPIO Y NO EL DE CONTROLES FINANCIEROS (owner, 2026-12-30: «un permiso
# solo para esta pestaña, no toda la hoja de financiero»). Tener Controles financieros
# NO abre el combustible, y tener el combustible no abre nada de FinPlan: son dos llaves.

def exige_combustible():
    """Abre el apartado a quien tiene el permiso propio o administra (ver
    combustible_inventario.puede_mirar).

    «Ver como empleado» se respeta: un empleado de un departamento tiene Controles
    financieros, no el combustible, así que la vista simulada no lo abre.
    """
    def dependencia(user: dict = Depends(current_user), como_depto: str = None):
        import combustible_inventario as ci
        if como_depto or not ci.puede_mirar(user):
            raise HTTPException(status_code=403, detail=(
                "Tu usuario no tiene el permiso «Control de combustible». "
                "Se da en Usuarios."))
        return user
    return dependencia


def _exige_encargado(conn, user):
    import combustible_inventario as ci
    if not ci.es_encargado(conn, user):
        e = ci.encargado(conn)
        if e and user.get("id") == e["id"]:
            # Es el nombrado, pero le quitaron el permiso (o se lo dejaron en «ver»).
            raise HTTPException(status_code=403, detail=(
                "Sos el encargado de combustible, pero tu usuario no tiene el permiso "
                "«Control de combustible» en modificar. Se da en Usuarios."))
        raise HTTPException(status_code=403, detail=(
            f"Los movimientos de combustible los registra solo el encargado"
            f"{' (' + e['nombre'] + ')' if e else ''}."
            + ("" if e else " Todavía no hay nadie nombrado: lo nombra quien administra.")))


def _comb_mover(user, accion):
    """Corre un movimiento del encargado y traduce sus errores a respuestas."""
    import combustible_inventario as ci
    conn = get_connection()
    try:
        _exige_encargado(conn, user)
        return {"status": "ok", "resultado": accion(conn, ci)}
    except ci.FaltaConfirmar as e:
        # 409 Y NO 400: no es un error, es una pregunta. La pantalla la hace y, si la
        # respuesta es sí, manda lo mismo con confirmar.
        raise HTTPException(status_code=409, detail=str(e))
    except ci.MovimientoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.get("/api/controles-fin/combustible")
def comb_inv_ver(desde: str = None, hasta: str = None,
                 user: dict = Depends(exige_combustible())):
    """Todo el apartado en una respuesta: saldos, pendientes, movimientos del período y
    salidas por destino. El período arranca en el mes corriente."""
    import combustible_inventario as ci
    import controles_fin as cf
    hoy = reloj.hoy()
    conn = get_connection()
    try:
        # El período por defecto no arranca antes del inicio del control. La víspera
        # (hoy antes del inicio) se mira el día de inicio, que es donde queda el
        # inventario inicial.
        inicio = ci.fecha_inicio(conn)
        desde = desde or max(hoy.replace(day=1).isoformat(), inicio)
        hasta = hasta or max(hoy.isoformat(), inicio)
        admin = cf.es_admin(user)
        return {
            "desde": desde, "hasta": hasta,
            "saldos": ci.saldos(conn),
            "ultimos_conteos": ci.ultimos_conteos(conn),
            "pendientes": ci.pendientes(conn),
            "movimientos": ci.movimientos(conn, desde, hasta),
            "por_destino": ci.por_destino(conn, desde, hasta),
            "encargado": ci.encargado(conn),
            "soy_encargado": ci.es_encargado(conn, user),
            # El día que empieza el control y lo cargado como inventario inicial.
            "inicio": ci.fecha_inicio(conn),
            "inicial": ci.inicial(conn),
            "hoy": reloj.hoy().isoformat(),
            # Quién mira: para que quien administra pueda nombrarse a sí mismo de un toque.
            "yo": user.get("id"),
            "es_admin": admin,
            "candidatos": ci.candidatos(conn) if admin else [],
            "unidades": ci.unidades(conn),
            "lugares": ci.LUGARES, "combustibles": ci.COMBUSTIBLES,
            "destinos": ci.DESTINOS, "tipos": ci.TIPOS,
        }
    finally:
        conn.close()


@app.post("/api/controles-fin/combustible/encargado")
def comb_inv_encargado(payload: dict,
                       user: dict = Depends(exige_combustible())):
    """Nombra al encargado. Solo quien administra: es decidir quién mueve el inventario."""
    import combustible_inventario as ci
    import controles_fin as cf
    if not cf.es_admin(user):
        raise HTTPException(status_code=403,
                            detail="Al encargado de combustible lo nombra quien administra.")
    conn = get_connection()
    try:
        return {"status": "ok", "encargado": ci.fijar_encargado(conn, payload.get("usuario_id"))}
    except ci.MovimientoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/controles-fin/combustible/recibir/{boleta_id}")
def comb_inv_recibir(boleta_id: int, payload: dict,
                     user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.recibir(conn, boleta_id, payload,
                                                         usuario=user.get("username")))


@app.post("/api/controles-fin/combustible/sin-ingreso/{boleta_id}")
def comb_inv_sin_ingreso(boleta_id: int, payload: dict = None,
                         user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.sin_ingreso(
        conn, boleta_id, usuario=user.get("username"), nota=(payload or {}).get("nota")))


@app.post("/api/controles-fin/combustible/inventario-inicial")
def comb_inv_inicial(payload: dict, user: dict = Depends(exige_combustible())):
    """Lo que hay de verdad el día que empieza el control. Solo el encargado; se puede
    cargar la víspera y corregir. Ver ci.inventario_inicial."""
    return _comb_mover(user, lambda conn, ci: ci.inventario_inicial(
        conn, payload.get("inicial") or {}, usuario=user.get("username")))


@app.delete("/api/controles-fin/combustible/recepcion/{boleta_id}")
def comb_inv_anular_recepcion(boleta_id: int, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.anular_recepcion(conn, boleta_id))


@app.post("/api/controles-fin/combustible/salida")
def comb_inv_salida(payload: dict, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.salida(conn, payload,
                                                        usuario=user.get("username")))


@app.post("/api/controles-fin/combustible/traslado")
def comb_inv_traslado(payload: dict, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.traslado(conn, payload,
                                                          usuario=user.get("username")))


@app.post("/api/controles-fin/combustible/conteo")
def comb_inv_conteo(payload: dict, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.conteo(conn, payload,
                                                        usuario=user.get("username")))


@app.delete("/api/controles-fin/combustible/mov/{mov_id}")
def comb_inv_borrar(mov_id: int, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: ci.borrar_mov(conn, mov_id))


# EL CATÁLOGO DE A QUÉ SE LE DA COMBUSTIBLE (plantas, vehículos, otros). Vive en la
# pantalla Catálogo y pide su permiso, como los guías y los botes.

@app.get("/api/catalogo/combustible")
def comb_catalogo(user: dict = Depends(exige("catalogo"))):
    import combustible_inventario as ci
    conn = get_connection()
    try:
        return {"unidades": ci.catalogo(conn), "destinos": {
            k: ci.DESTINOS[k] for k in ci.DESTINOS_DE_CATALOGO}}
    finally:
        conn.close()


def _comb_catalogo_guardar(accion):
    import combustible_inventario as ci
    conn = get_connection()
    try:
        return {"status": "ok", "id": accion(conn, ci)}
    except ci.MovimientoInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/catalogo/combustible")
def comb_catalogo_agregar(payload: dict, user: dict = Depends(exige("catalogo", escribir=True))):
    return _comb_catalogo_guardar(lambda conn, ci: ci.guardar_unidad(conn, payload))


@app.post("/api/catalogo/combustible/{unidad_id}/editar")
def comb_catalogo_editar(unidad_id: int, payload: dict,
                         user: dict = Depends(exige("catalogo", escribir=True))):
    return _comb_catalogo_guardar(lambda conn, ci: ci.guardar_unidad(conn, payload, unidad_id))


@app.post("/api/catalogo/combustible/{unidad_id}/estado")
def comb_catalogo_estado(unidad_id: int, payload: dict,
                         user: dict = Depends(exige("catalogo", escribir=True))):
    return _comb_catalogo_guardar(
        lambda conn, ci: ci.estado_unidad(conn, unidad_id, bool(payload.get("activo"))))


# LAS BOLETAS DESDE EL CONTROL. El encargado corrige o borra una boleta pendiente sin ir
# a la pantalla del área que la pidió (lo pidió el lodge: «cómo eliminar una boleta o
# editarla»). Mismas reglas que desde el área —cb.editar y cb.borrar—: una que ya entró
# al saldo no se toca hasta anular la recepción.

def _comb_boleta_del_control(conn, ci, boleta_id, accion):
    import combustible as cb
    d = cb.boleta(conn, boleta_id)
    if not d:
        raise ci.MovimientoInvalido("Esa boleta no existe.")
    try:
        return accion(cb, d)
    except cb.BoletaInvalida as e:
        raise ci.MovimientoInvalido(str(e))


@app.put("/api/controles-fin/combustible/boleta/{boleta_id}")
def comb_inv_editar_boleta(boleta_id: int, payload: dict,
                           user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: _comb_boleta_del_control(
        conn, ci, boleta_id, lambda cb, d: cb.editar(conn, boleta_id, payload)))


@app.delete("/api/controles-fin/combustible/boleta/{boleta_id}")
def comb_inv_borrar_boleta(boleta_id: int, user: dict = Depends(exige_combustible())):
    return _comb_mover(user, lambda conn, ci: _comb_boleta_del_control(
        conn, ci, boleta_id, lambda cb, d: cb.borrar(conn, boleta_id, area=d["area"])))


@app.get("/api/controles-fin/combustible/boleta/{boleta_id}/pdf")
def comb_inv_pdf_boleta(boleta_id: int, user: dict = Depends(exige_combustible())):
    """El PDF de cualquier boleta: mirarla no es moverla, así que no pide ser encargado."""
    import combustible as cb
    conn = get_connection()
    try:
        d = cb.boleta(conn, boleta_id)
    finally:
        conn.close()
    if not d:
        raise HTTPException(status_code=404, detail="Esa boleta no existe")
    return _comb_pdf(d["area"], boleta_id)


# ---------------------------------------------------------------------------
# Mantenimiento: los reportes de fallas del hotel
# ---------------------------------------------------------------------------
# DOS PUERTAS Y SON DISTINTAS A PROPÓSITO. Reportar se hace por un enlace o un QR, sin
# cuenta: el mucamo que encuentra una fuga a las once de la noche no tiene usuario, y
# exigirle uno consigue que la fuga no exista para nadie. Seguir y cerrar sí pide permiso,
# porque es trabajo de quien arregla y porque cerrar un reporte es afirmar algo.

@app.get("/api/mantenimiento")
def mantenimiento_listar(estado: str = None, desde: str = None, hasta: str = None,
                         user: dict = Depends(exige("mantenimiento"))):
    """Los reportes, con su estado, sus fotos y cuántos días llevan abiertos."""
    import mantenimiento as mt
    conn = get_connection()
    try:
        # LAS FOTOS VENCIDAS SE BORRAN AL MIRAR LA PANTALLA. No hace falta un proceso
        # aparte para algo que puede esperar a que alguien abra esto.
        mt.limpiar_fotos_viejas(conn)
        return {
            "reportes": mt.listar(conn, estado=estado, desde=desde, hasta=hasta),
            "conteo": mt.conteo(conn),
            "estados": list(mt.ESTADOS),
            "sugerencias": mt.sugerencias(conn),
            "dias_que_se_guarda_la_foto": mt.DIAS_QUE_SE_GUARDA_LA_FOTO,
            # El enlace público, para pegarlo en un QR. Lo ve quien administra la
            # pantalla, que es quien lo reparte.
            "enlace": f"/mantenimiento/{mt.token()}",
        }
    finally:
        conn.close()


@app.post("/api/mantenimiento")
def mantenimiento_crear(payload: dict,
                        user: dict = Depends(exige("mantenimiento", escribir=True))):
    """Un reporte hecho desde dentro de la aplicación."""
    import mantenimiento as mt
    conn = get_connection()
    try:
        return {"status": "ok",
                "reporte": mt.crear(conn, payload, usuario=user.get("usuario"))}
    except mt.ReporteInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/mantenimiento/{reporte_id}/estado")
def mantenimiento_avanzar(reporte_id: int, payload: dict,
                          user: dict = Depends(exige("mantenimiento", escribir=True))):
    """Mueve un reporte de estado. Cerrarlo pide decir qué se hizo."""
    import mantenimiento as mt
    conn = get_connection()
    try:
        reporte, avisos = mt.avanzar(conn, reporte_id, payload.get("estado"),
                                     nota=payload.get("nota") or "",
                                     usuario=user.get("usuario"))
    except mt.ReporteInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "reporte": reporte, "avisos": avisos}


@app.delete("/api/mantenimiento/{reporte_id}")
def mantenimiento_borrar(reporte_id: int,
                         user: dict = Depends(exige("mantenimiento", escribir=True))):
    """Borra un reporte entero. Para el que se cargó por error o duplicado."""
    import mantenimiento as mt
    conn = get_connection()
    try:
        return {"status": "ok", "borrado": mt.borrar(conn, reporte_id)}
    except mt.ReporteInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


async def _guardar_foto_mant(reporte_id, file, titulo, quien):
    """Lo que hacen las dos puertas de subir foto. En un solo sitio: si una validara
    distinto de la otra, por una de las dos entrarían archivos que la otra rechaza."""
    import mantenimiento as mt
    datos = await file.read()
    conn = get_connection()
    try:
        fila = mt.guardar_foto(conn, reporte_id, datos,
                               titulo=titulo or getattr(file, "filename", None),
                               quien=quien)
    except mt.ReporteInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "foto_id": fila["id"]}


@app.post("/api/mantenimiento/{reporte_id}/foto")
async def mantenimiento_subir_foto(reporte_id: int, file: UploadFile = File(...),
                                   titulo: str = Form(None),
                                   user: dict = Depends(exige("mantenimiento",
                                                              escribir=True))):
    """Agrega una foto a un reporte desde dentro de la aplicación.

    Es la de después: la foto del arreglo, o la que alguien saca al ir a ver el problema.
    La del momento de reportar entra por la puerta pública.
    """
    return await _guardar_foto_mant(reporte_id, file, titulo, user.get("usuario"))


@app.get("/api/mantenimiento/fotos/{foto_id}")
def mantenimiento_ver_foto(foto_id: int,
                           user: dict = Depends(exige("mantenimiento"))):
    """La foto de un reporte. Solo para quien tiene la pantalla."""
    from fastapi.responses import FileResponse

    import mantenimiento as mt
    conn = get_connection()
    try:
        fila = mt.fila_foto(conn, foto_id)
    finally:
        conn.close()
    if not fila:
        raise HTTPException(status_code=404, detail="Esa foto no existe")
    ruta = mt.ruta_de(fila)
    if not ruta:
        # SE DISTINGUE DE «no existe»: una foto borrada por el plazo no es un error ni
        # un enlace roto, y decirlo evita que alguien la busque.
        raise HTTPException(
            status_code=410,
            detail="Esa foto ya se borró: las de un reporte cerrado se guardan "
                   f"{mt.DIAS_QUE_SE_GUARDA_LA_FOTO} días.")
    return FileResponse(ruta)


@app.post("/api/mantenimiento/enlace/rehacer")
def mantenimiento_rehacer_enlace(user: dict = Depends(exige("mantenimiento",
                                                            escribir=True))):
    """Cambia el enlace público. El anterior deja de abrir — y los QR impresos también."""
    import mantenimiento as mt
    return {"status": "ok", "enlace": f"/mantenimiento/{mt.rehacer_token()}"}


# --- La puerta pública: sin cuenta, por el enlace ---

@app.get("/api/mantenimiento/publico/campos")
def mantenimiento_campos(token: str = ""):
    """Qué ofrecer en cada campo del formulario público."""
    import mantenimiento as mt
    if not mt.token_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    conn = get_connection()
    try:
        return mt.sugerencias(conn)
    finally:
        conn.close()


@app.post("/api/mantenimiento/publico")
def mantenimiento_crear_publico(payload: dict, token: str = ""):
    """Un reporte hecho desde el enlace público, sin cuenta."""
    import mantenimiento as mt
    if not mt.token_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    conn = get_connection()
    try:
        reporte = mt.crear(conn, payload)
    except mt.ReporteInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return {"status": "ok", "id": reporte["id"], "reporte": reporte}


@app.post("/api/mantenimiento/publico/{reporte_id}/foto")
async def mantenimiento_foto_publica(reporte_id: int, file: UploadFile = File(...),
                                     titulo: str = Form(None), token: str = ""):
    """La foto que manda quien reporta, sin cuenta.

    LA FOTO ES PARTE DE REPORTAR: quien ve el problema es quien lo fotografía, y casi
    nunca tiene cuenta. Pedirle que la mande por otro lado es conseguir que el reporte
    llegue sin foto — que es la mitad del reporte.
    """
    import mantenimiento as mt
    if not mt.token_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    return await _guardar_foto_mant(reporte_id, file, titulo, None)


# El import va AQUÍ y no más abajo con los otros: `response_class` se evalúa al declarar
# el endpoint, o sea al importar el módulo, y ahí el nombre todavía no existía.
from fastapi.responses import HTMLResponse  # noqa: E402


@app.get("/mantenimiento/{token}", response_class=HTMLResponse)
def pagina_mantenimiento(token: str):
    """El formulario que abre el QR. Sin cuenta y sin menú: una sola pantalla."""
    import mantenimiento as mt
    if not mt.token_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    import mant_pagina
    return HTMLResponse(mant_pagina.html(token))


@app.get("/api/usuarios")
def listar_usuarios(user: dict = Depends(exige("usuarios"))):
    conn = get_connection()
    # permisos_json hace falta aquí: es lo que la pantalla de Usuarios muestra y lo que
    # el editor de permisos precarga. Sin esta columna el editor abría siempre en
    # blanco y, al guardar, borraba lo que el usuario ya tenía configurado.
    rows = conn.execute(
        """SELECT id, username, nombre_completo, rol, activo, permisos_json
           FROM usuario ORDER BY username""").fetchall()
    conn.close()
    return [dict(r) for r in rows]


@app.post("/api/usuarios")
async def crear_usuario(payload: dict, user: dict = Depends(exige("usuarios", escribir=True))):
    if payload.get("rol") not in ("recepcion", "gerencia", "staff"):
        raise HTTPException(status_code=400, detail="Rol inválido")
    conn = get_connection()
    # Sin distinguir mayúsculas: si existiera "transporte" y se creara "Transporte", el
    # ingreso —que ya no distingue— no sabría a cuál de los dos corresponde.
    existe = conn.execute("SELECT id FROM usuario WHERE username = ? COLLATE NOCASE",
                          (payload["username"],)).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail="Ese nombre de usuario ya existe")
    h, salt = auth.hash_password(payload["password"])
    # Los permisos por pantalla se pueden fijar al crear, sin tener que abrir después el
    # editor: es cuando se sabe para qué se está creando el usuario.
    permisos = auth.limpiar_permisos(payload.get("permisos"))
    if not permisos:
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=("Marca al menos una pantalla en los permisos, o aplica un perfil. "
                    "El rol por sí solo no da acceso a nada."))
    conn.execute(
        """INSERT INTO usuario (username, password_hash, salt, nombre_completo, rol, permisos_json)
           VALUES (?,?,?,?,?,?)""",
        (payload["username"], h, salt, payload["nombre_completo"], payload["rol"],
         _json.dumps(permisos, ensure_ascii=False) if permisos else None),
    )
    conn.commit()
    conn.close()
    return {"status": "ok", "permisos": permisos}


@app.post("/api/usuarios/{usuario_id}/estado")
def cambiar_estado_usuario(usuario_id: int, activo: bool, user: dict = Depends(exige("usuarios", escribir=True))):
    if usuario_id == user["id"] and not activo:
        raise HTTPException(status_code=400,
                            detail="No puedes desactivar tu propia cuenta.")
    conn = get_connection()
    conn.execute("UPDATE usuario SET activo = ? WHERE id = ?", (1 if activo else 0, usuario_id))
    # Desactivar al último que administra usuarios deja el sistema igual de trabado que
    # quitarle el permiso, así que se comprueba lo mismo.
    _sin_dejar_sin_administrador(conn, "desactivar este usuario")
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/usuarios/{usuario_id}/password")
async def cambiar_password_usuario(usuario_id: int, payload: dict, user: dict = Depends(exige("usuarios", escribir=True))):
    h, salt = auth.hash_password(payload["password"])
    conn = get_connection()
    conn.execute("UPDATE usuario SET password_hash = ?, salt = ? WHERE id = ?", (h, salt, usuario_id))
    conn.commit()
    conn.close()
    return {"status": "ok"}


# AQUÍ ESTABA /api/catalogo/guias. Decía servir para «enlazar cada cuenta de usuario con
# su guía, que es lo que decide qué pasaportes ve», y ese enlace no existe: la tabla
# 'usuario' no tiene ninguna columna de guía y nada en el sistema la busca. La lista de
# guías activos ya viene dentro de /api/catalogo, que es de donde la saca la pantalla.


@app.post("/api/catalogo/guia")
async def crear_guia(payload: dict, user: dict = Depends(exige("catalogo", escribir=True))):
    conn = get_connection()
    existe = conn.execute("SELECT nombre FROM guia WHERE nombre = ?", (payload["nombre"],)).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail="Ya existe un guía con ese nombre")
    conn.execute(
        "INSERT INTO guia (nombre, es_externo) VALUES (?, ?)",
        (payload["nombre"], 1 if payload.get("es_externo") else 0),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/guia/{nombre}/estado")
def estado_guia(nombre: str, activo: bool, user: dict = Depends(exige("catalogo", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE guia SET activo = ? WHERE nombre = ?", (1 if activo else 0, nombre))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/capitan")
async def crear_capitan(payload: dict,
                        user: dict = Depends(exige("catalogo", escribir=True))):
    nombre = (payload.get("nombre") or "").strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="Falta el nombre del capitán")
    conn = get_connection()
    existe = conn.execute("SELECT nombre FROM capitan WHERE nombre = ? COLLATE NOCASE",
                          (nombre,)).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail="Ya existe un capitán con ese nombre")
    conn.execute("INSERT INTO capitan (nombre) VALUES (?)", (nombre,))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/capitan/{nombre}/estado")
def estado_capitan(nombre: str, activo: bool,
                   user: dict = Depends(exige("catalogo", escribir=True))):
    """Apagar un capitán no lo borra: las corridas viejas tienen que seguir diciendo
    quién las llevó. Deja de ofrecerse para las nuevas, y nada más."""
    conn = get_connection()
    conn.execute("UPDATE capitan SET activo = ? WHERE nombre = ?",
                 (1 if activo else 0, nombre))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/bote")
async def crear_bote(payload: dict, user: dict = Depends(exige("catalogo", escribir=True))):
    conn = get_connection()
    existe = conn.execute("SELECT nombre FROM bote WHERE nombre = ?", (payload["nombre"],)).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail="Ya existe un bote con ese nombre")
    conn.execute(
        "INSERT INTO bote (nombre, capacidad_max, gestionado_por_hotel) VALUES (?, ?, ?)",
        (payload["nombre"], payload.get("capacidad_max"), 1 if payload.get("gestionado_por_hotel", True) else 0),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/bote/{nombre}/estado")
def estado_bote(nombre: str, activo: bool, user: dict = Depends(exige("catalogo", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE bote SET activo = ? WHERE nombre = ?", (1 if activo else 0, nombre))
    conn.commit()
    conn.close()
    return {"status": "ok"}


# Los cuatro campos de hora del catálogo, con el nombre que hay que usar al decir que
# uno no se entiende: el mensaje sale tal cual en la pantalla de Catálogo.
HORAS_DEL_TOUR = (("horario_inicio", "hora de inicio"),
                  ("horario_fin", "hora de fin"),
                  ("horario_alterno_inicio", "hora de inicio del horario alterno"),
                  ("horario_alterno_fin", "hora de fin del horario alterno"))


def _horas_del_tour(payload):
    """Las horas que trae el payload, ya en «HH:MM». 400 si alguna no se entiende.

    SE RECHAZA, NO SE LIMPIA EN SILENCIO. Guardar None cuando alguien escribió algo deja
    el tour sin hora, y un tour sin hora no sale en la línea del día ni ordena en la
    agenda: el error se convierte en una ausencia, que es justo lo que nadie busca.
    Devolver el 400 hace que la pantalla lo diga debajo de la caja, con el tour todavía
    abierto para corregirlo. Ver horas.py para el caso real que lo motivó.
    """
    limpias = {}
    for campo, como_se_llama in HORAS_DEL_TOUR:
        if campo not in payload:
            continue                      # lo que no se manda, no se toca
        try:
            limpias[campo] = _horas.exigir(payload[campo], como_se_llama)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))
    # El fin antes que el inicio es siempre un dedazo: ningún tour del lodge cruza la
    # medianoche. Con las horas al revés la salida se dibuja con duración negativa y el
    # detector de choques compara un rango imposible, así que se ataja aquí.
    for inicio, fin in (("horario_inicio", "horario_fin"),
                        ("horario_alterno_inicio", "horario_alterno_fin")):
        a, b = limpias.get(inicio), limpias.get(fin)
        if a and b and _horas.a_minutos(b) <= _horas.a_minutos(a):
            raise HTTPException(
                status_code=400,
                detail=f"La hora de fin ({b}) no puede ser anterior ni igual a la de inicio ({a}).")
    return limpias


@app.post("/api/catalogo/tour")
async def crear_tour(payload: dict, user: dict = Depends(exige("catalogo", escribir=True))):
    horarios = _horas_del_tour(payload)
    conn = get_connection()
    existe = conn.execute("SELECT codigo FROM tour_catalogo WHERE codigo = ?", (payload["codigo"],)).fetchone()
    if existe:
        conn.close()
        raise HTTPException(status_code=400, detail="Ya existe un tour con ese código")
    # La descripción del itinerario entra YA AL CREARLO, no solo al editar: un tour nuevo
    # que no esté escrito en catalogo_itinerario.py no tiene ningún texto, así que si no
    # se pudiera poner aquí el itinerario del huésped saldría con el código y un «___»
    # hasta que alguien se acordara de volver a abrir la ficha. Vacío sigue queriendo
    # decir «usá el texto de siempre»; ver catalogo_itinerario.texto_tour.
    conn.execute(
        """INSERT INTO tour_catalogo
           (codigo, nombre, horario_inicio, horario_fin, max_pax_guia, requiere_entrada_sinac, es_privado, tour_base,
            itin_nombre, itin_duracion, itin_horario, itin_detalles)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            payload["codigo"].upper(), payload["nombre"],
            horarios.get("horario_inicio"), horarios.get("horario_fin"),
            payload["max_pax_guia"], 1 if payload.get("requiere_entrada_sinac") else 0,
            1 if payload.get("es_privado") else 0, payload.get("tour_base"),
            _texto(payload.get("itin_nombre")), _texto(payload.get("itin_duracion")),
            _texto(payload.get("itin_horario")), _texto(payload.get("itin_detalles")),
        ),
    )
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/catalogo/tour/{codigo}/estado")
def estado_tour(codigo: str, activo: bool, user: dict = Depends(exige("catalogo", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE tour_catalogo SET activo = ? WHERE codigo = ?", (1 if activo else 0, codigo))
    conn.commit()
    conn.close()
    return {"status": "ok"}


# ---------- EDITAR LO QUE YA ESTÁ EN EL CATÁLOGO ----------
#
# Hasta ahora del catálogo solo se podía crear y desactivar. Para corregir la capacidad
# de un bote, el horario de un tour o un nombre mal escrito había que desactivar el
# viejo y crear uno nuevo — y eso parte la historia en dos: los tours ya asignados
# siguen apuntando al viejo, y la analítica cuenta al mismo guía como dos personas.
#
# Dónde queda escrito el nombre de cada cosa. El nombre ES la llave primaria, así que
# renombrar no es un UPDATE: hay claves foráneas activas (PRAGMA foreign_keys = ON) y
# columnas de texto suelto que también lo guardan. Si esta lista se queda corta, un
# renombre deja tours huérfanos, así que va aquí, a la vista, y no repartida.
REFERENCIAS_CATALOGO = {
    "guia": [("tour_asignado", "guia_nombre"),
             # Sin clave foránea, pero guarda el nombre igual: es el guía que el reporte
             # sugiere y el que recepción confirma.
             ("reserva", "guia_sugerido")],
    "bote": [("tour_asignado", "bote_nombre")],
    "tour": [("tour_asignado", "tour_codigo"),
             ("entrada_sinac", "tour_codigo"),
             # Un tour privado apunta al normal equivalente por su código.
             ("tour_catalogo", "tour_base")],
    # El spa usa el mismo editor: renombrar un tratamiento o una terapeuta arrastra las
    # citas que ya los tenían, igual que con los tours.
    "spa_servicio": [("spa_cita", "servicio_codigo")],
    "spa_terapeuta": [("spa_cita", "terapeuta")],
}


def _renombrar_en_catalogo(conn, tipo, tabla, llave, viejo, nuevo):
    """Cambia la llave de una fila del catálogo arrastrando todo lo que la referencia.

    No es un UPDATE de la fila: con las claves foráneas encendidas, cambiar el padre
    antes que los hijos lo rechaza la base. El orden es crear la fila nueva, mover a los
    hijos, y recién ahí borrar la vieja — así en ningún momento hay un tour apuntando a
    un guía que no existe.

    Devuelve cuántos registros quedaron apuntando al nombre nuevo, para poder decírselo
    a quien hizo el cambio: renombrar un guía con 40 tours asignados no es lo mismo que
    renombrar uno recién creado.
    """
    columnas = [r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")]
    fila = dict(conn.execute(f"SELECT * FROM {tabla} WHERE {llave} = ?", (viejo,)).fetchone())
    fila[llave] = nuevo
    marcas = ",".join("?" for _ in columnas)
    conn.execute(f"INSERT INTO {tabla} ({','.join(columnas)}) VALUES ({marcas})",
                 [fila[c] for c in columnas])

    movidos = 0
    for tabla_hija, columna in REFERENCIAS_CATALOGO[tipo]:
        cur = conn.execute(
            f"UPDATE {tabla_hija} SET {columna} = ? WHERE {columna} = ?", (nuevo, viejo))
        movidos += cur.rowcount or 0

    conn.execute(f"DELETE FROM {tabla} WHERE {llave} = ?", (viejo,))
    return movidos


def _editar_catalogo(tipo, tabla, llave, valor, payload, campos):
    """El tronco común de los tres editores: existe, no choca, se aplica, se avisa."""
    nuevo = (payload.get(llave) or "").strip()
    if llave == "codigo":
        nuevo = nuevo.upper()

    conn = get_connection()
    try:
        actual = conn.execute(f"SELECT * FROM {tabla} WHERE {llave} = ?", (valor,)).fetchone()
        if not actual:
            raise HTTPException(status_code=404, detail="No existe en el catálogo")

        renombrado, movidos = False, 0
        if nuevo and nuevo != valor:
            choca = conn.execute(
                f"SELECT 1 FROM {tabla} WHERE {llave} = ? COLLATE NOCASE", (nuevo,)).fetchone()
            if choca:
                raise HTTPException(status_code=400, detail=f"Ya existe «{nuevo}» en el catálogo")
            movidos = _renombrar_en_catalogo(conn, tipo, tabla, llave, valor, nuevo)
            renombrado, valor = True, nuevo

        cambios, params = [], []
        for campo, transformar in campos.items():
            if campo not in payload:
                continue          # lo que no se manda, no se toca
            cambios.append(f"{campo} = ?")
            params.append(transformar(payload[campo]))
        if cambios:
            params.append(valor)
            conn.execute(f"UPDATE {tabla} SET {', '.join(cambios)} WHERE {llave} = ?", params)

        conn.commit()
        resultado = dict(conn.execute(
            f"SELECT * FROM {tabla} WHERE {llave} = ?", (valor,)).fetchone())
    finally:
        conn.close()

    aviso = None
    if renombrado:
        aviso = (f"Renombrado. {movidos} registro(s) que lo mencionaban quedaron "
                 f"apuntando al nombre nuevo." if movidos
                 else "Renombrado. No había nada asignado a ese nombre.")
    return {"status": "ok", tipo: resultado, "renombrado": renombrado,
            "registros_movidos": movidos, "aviso": aviso}


def _texto(v):
    return (str(v).strip() or None) if v is not None else None


def _si_no(v):
    return 1 if v else 0


def _entero(v):
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


@app.post("/api/catalogo/guia/{nombre}/editar")
async def editar_guia(nombre: str, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    """Corrige un guía: su nombre y si es externo."""
    return _editar_catalogo("guia", "guia", "nombre", nombre, payload,
                            {"es_externo": _si_no})


@app.post("/api/catalogo/bote/{nombre}/editar")
async def editar_bote(nombre: str, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    """Corrige un bote: nombre, capacidad y si lo maneja el hotel.

    La capacidad es la que usan las alertas de sobrecupo, así que corregirla aquí
    corrige de inmediato lo que la Agenda avisa.
    """
    return _editar_catalogo("bote", "bote", "nombre", nombre, payload,
                            {"capacidad_max": _entero,
                             "gestionado_por_hotel": _si_no})


@app.post("/api/catalogo/tour/{codigo}/editar")
async def editar_tour(codigo: str, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    """Corrige un tour: nombre, horarios, capacidad por guía, qué requiere, y el TEXTO
    QUE LEE EL HUÉSPED en su itinerario.

    'requiere_entrada_sinac' es el que más pesa: es la marca por la que el sistema crea
    sola la entrada al parque cuando se agrega el tour a una reserva. Marcarla aquí
    alcanza para que un tour nuevo empiece a generarla, sin tocar el código.

    Las horas entran por aquí ya normalizadas a «HH:MM» (ver _horas_del_tour): es el
    único sitio por donde se editan, así que es donde hay que atajarlas.

    LOS CUATRO CAMPOS 'itin_' SON LA DESCRIPCIÓN DEL ITINERARIO. Hasta ahora vivían
    escritos en catalogo_itinerario.py, o sea que corregir una descripción exigía tocar
    un archivo y desplegar — y entonces no se corregía: recepción la arreglaba a mano en
    cada itinerario, una reserva por vez. Lo que se deje vacío vuelve a salir del texto
    de siempre; ver catalogo_itinerario.texto_tour.

    Pasan por `_texto` como el resto, que solo recorta los bordes: los saltos de línea
    van adentro y hay que conservarlos —el nombre se imprime en dos renglones, las
    recomendaciones en varias—, y aplastarlos dejaría el itinerario en un párrafo corrido.
    """
    if "max_pax_guia" in payload and not _entero(payload["max_pax_guia"]):
        raise HTTPException(
            status_code=400,
            detail="El máximo de pasajeros por guía tiene que ser un número mayor que 0.")
    payload = {**payload, **_horas_del_tour(payload)}
    return _editar_catalogo(
        "tour", "tour_catalogo", "codigo", codigo.upper(), payload,
        {"nombre": _texto, "horario_inicio": _texto, "horario_fin": _texto,
         "horario_alterno_inicio": _texto, "horario_alterno_fin": _texto,
         "max_pax_guia": _entero, "requiere_entrada_sinac": _si_no,
         "requiere_bote": _si_no, "es_privado": _si_no, "tour_base": _texto,
         "itin_nombre": _texto, "itin_duracion": _texto,
         "itin_horario": _texto, "itin_detalles": _texto})


# ---------- INFORMACIÓN EXTRA DEL ITINERARIO ----------
#
# Lo que NO es un tour: recogida de equipaje, cambio de habitación, cualquier otra cosa
# que haya que decirle al huésped. Lo pidió el lodge.
#
# POR QUÉ EN EL CATÁLOGO Y NO ESCRITO A MANO EN CADA ITINERARIO. Recepción ya puede
# agregar una fila y escribirla entera; lo que no puede es que diga lo mismo dos veces.
# Una recogida de equipaje escrita a mano sale distinta en cada reserva —distinta hora,
# distinta redacción, a veces en español— y el huésped recibe un documento que no parece
# del mismo hotel. Escrita una vez aquí, se jala igual siempre.

@app.get("/api/catalogo/itinerario-extra")
def listar_itin_extra(todos: bool = False,
                      user: dict = Depends(exige("catalogo", "reservas"))):
    """Los textos extra del itinerario. Los lee el Catálogo y también Reservas, que es
    desde donde se jalan a un itinerario."""
    conn = get_connection()
    try:
        cond = "" if todos else "WHERE activo = 1"
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM itin_extra {cond} ORDER BY orden, nombre")]
    finally:
        conn.close()


@app.post("/api/catalogo/itinerario-extra")
def crear_itin_extra(payload: dict,
                     user: dict = Depends(exige("catalogo", escribir=True))):
    """Crea un texto extra. El nombre es lo único obligatorio: es lo que se lee en la
    lista al jalarlo, y una fila sin nombre no se puede elegir."""
    nombre = str(payload.get("nombre") or "").strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="Falta el nombre.")
    conn = get_connection()
    try:
        cur = conn.execute(
            """INSERT INTO itin_extra (nombre, duracion, horario, detalles, orden)
               VALUES (?,?,?,?,?)""",
            (nombre, str(payload.get("duracion") or "").strip(),
             str(payload.get("horario") or "").strip(),
             str(payload.get("detalles") or "").strip(),
             int(payload.get("orden") or 0)))
        conn.commit()
        return {"status": "ok", "id": cur.lastrowid}
    finally:
        conn.close()


@app.post("/api/catalogo/itinerario-extra/{extra_id}/editar")
def editar_itin_extra(extra_id: int, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    """Corrige un texto extra. Lo corregido vale para lo que se jale de aquí en adelante:
    lo que ya está escrito en un itinerario no se toca, porque recepción pudo ajustarlo
    para esa reserva.

    NO PASA POR `_editar_catalogo` a propósito: ese editor renombra la llave y arrastra
    lo que la mencione, porque en el resto del catálogo el NOMBRE es la llave primaria.
    Aquí la llave es un número que no significa nada y que nadie escribe en ningún lado,
    así que no hay nada que arrastrar — y pasarle un payload con «id» le haría intentar
    un renombre sobre una tabla que no conoce.
    """
    conn = get_connection()
    try:
        if not conn.execute("SELECT 1 FROM itin_extra WHERE id = ?",
                            (extra_id,)).fetchone():
            raise HTTPException(status_code=404, detail="No existe en el catálogo")
        cambios, params = [], []
        for campo in ("nombre", "duracion", "horario", "detalles"):
            if campo in payload:
                cambios.append(f"{campo} = ?")
                params.append(str(payload[campo] or "").strip())
        if "orden" in payload:
            cambios.append("orden = ?")
            params.append(int(payload.get("orden") or 0))
        if cambios:
            conn.execute(f"UPDATE itin_extra SET {', '.join(cambios)} WHERE id = ?",
                         params + [extra_id])
            conn.commit()
        return {"status": "ok", "extra": dict(conn.execute(
            "SELECT * FROM itin_extra WHERE id = ?", (extra_id,)).fetchone())}
    finally:
        conn.close()


@app.post("/api/catalogo/itinerario-extra/{extra_id}/estado")
def estado_itin_extra(extra_id: int, activo: bool,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    """Apagarlo no lo borra: deja de ofrecerse para jalar, y lo que ya se puso en un
    itinerario se queda — el huésped ya lo leyó."""
    conn = get_connection()
    try:
        conn.execute("UPDATE itin_extra SET activo = ? WHERE id = ?",
                     (1 if activo else 0, extra_id))
        conn.commit()
        return {"status": "ok"}
    finally:
        conn.close()


# ---------- SPA ----------
#
# El huésped PIDE la cita y el spa la CONFIRMA. Ver el encabezado de spa.py para el
# por qué, y el de la tabla spa_cita en schema.sql para el modelo de datos.
import spa as _spa
# HTMLResponse se importa aquí y no solo abajo con las rutas del QR: la página del spa
# la usa en su decorador, y un decorador se ejecuta al cargar el módulo — así que un
# import más abajo llega tarde y el servidor no arranca.
from fastapi.responses import HTMLResponse


def _servicios_spa(conn, todos=False, programa=None):
    """Los tratamientos y las actividades. Con `programa`, solo los de ese programa."""
    cond, params = [], []
    if not todos:
        cond.append("activo = 1")
    if programa:
        cond.append("programa = ?")
        params.append(_spa.programa_de(programa))
    donde = (" WHERE " + " AND ".join(cond)) if cond else ""
    return [dict(r) for r in conn.execute(
        f"SELECT * FROM spa_servicio{donde} ORDER BY orden, nombre", params)]


def _terapeutas_spa(conn, todas=False):
    cond = "" if todas else "WHERE activo = 1"
    return [dict(r)["nombre"] for r in conn.execute(
        f"SELECT nombre FROM spa_terapeuta {cond} ORDER BY nombre")]


def _citas_spa(conn, desde=None, hasta=None, conf_no=None, incluir_canceladas=True):
    """Las citas del rango, ya con el nombre del tratamiento y sus minutos.

    LA HABITACIÓN QUE SE DEVUELVE ES LA DE LA RESERVA, no la que se copió al crear la
    cita. Si el huésped se cambió de cuarto a mitad de estadía, la terapeuta tiene que
    ir al cuarto donde está AHORA — con la copia iba al equivocado.

    La copia se conserva en 'room_no_pedida' por dos razones: una cita sin reserva (un
    visitante del día) no tiene de dónde sacar la habitación, y cuando las dos difieren
    la pantalla lo puede señalar en vez de cambiar el número en silencio.
    """
    # OJO CON 'c.*' Y LOS ALIAS: si se pide 'c.*' y además un
    # 'COALESCE(r.room_no, c.room_no) AS room_no', quedan DOS columnas llamadas igual y
    # sqlite3.Row devuelve la primera — la de c.* — así que el alias no sirve para nada
    # y no da ningún error. Se resolvió: la habitación de la reserva viene con otro
    # nombre y la sustitución se hace abajo, a la vista.
    query = """SELECT c.*,
                      r.room_no AS room_no_reserva,
                      s.nombre AS servicio_nombre, s.tipo AS servicio_tipo,
                      s.cupo AS servicio_cupo,
                      r.nombre_principal, r.arr_date, r.dep_date, r.res_status
               FROM spa_cita c
               LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
               LEFT JOIN reserva r ON r.conf_no = c.conf_no"""
    cond, params = [], []
    if desde and hasta:
        cond.append("c.fecha BETWEEN ? AND ?")
        params += [desde, hasta]
    if conf_no:
        cond.append("c.conf_no = ?")
        params.append(conf_no)
    if not incluir_canceladas:
        cond.append("c.estado != 'CANCELADA'")
    if cond:
        query += " WHERE " + " AND ".join(cond)
    # Las que no tienen hora van al final: son solicitudes a las que el spa todavía no
    # les puso hora, y lo que se mira primero es la agenda de la que sí está armada.
    query += " ORDER BY c.fecha, CASE WHEN c.hora IS NULL THEN 1 ELSE 0 END, c.hora, c.id"
    salida = []
    for fila in conn.execute(query, params):
        d = dict(fila)
        # La habitación que manda es la de la RESERVA: si el huésped se cambió de cuarto,
        # la terapeuta tiene que ir al de ahora. Se conserva la que se pidió para que la
        # pantalla pueda señalar el cambio en vez de mover el número en silencio.
        d["room_no_pedida"] = d.get("room_no")
        d["room_no"] = d.pop("room_no_reserva", None) or d.get("room_no")
        salida.append(d)
    return salida


def _buceo_de(conn, conf_no):
    """Las fechas en que esa reserva tiene tour de buceo, según el sistema.

    Es la segunda red de la pregunta de buceo del formulario: esa la contesta el huésped
    de memoria, y esto lo sabe de los tours cargados. Se usa para avisar, nunca para
    contradecirlo.
    """
    if not conf_no:
        return []
    return [dict(r)["fecha"] for r in conn.execute(
        """SELECT ta.fecha FROM tour_asignado ta
           JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.conf_no = ?
             AND (ta.tour_codigo LIKE '%BUCEO%' OR UPPER(tc.nombre) LIKE '%DIV%'
                  OR UPPER(tc.nombre) LIKE '%BUCE%')""", (conf_no,))]


def _con_avisos(conn, citas):
    """Le agrega a cada cita los avisos de salud, resueltos en pocas consultas."""
    buceo = {}
    for c in citas:
        if c.get("conf_no") and c["conf_no"] not in buceo:
            buceo[c["conf_no"]] = _buceo_de(conn, c["conf_no"])
    for c in citas:
        c["avisos_salud"] = _spa.avisos_de_salud(c, buceo.get(c.get("conf_no")) or [])
    return citas


@app.get("/api/spa/catalogo")
def spa_catalogo(todos: bool = False, user: dict = Depends(exige("spa", "catalogo"))):
    """Los tratamientos, las terapeutas y el horario del spa. Y lo del Wellness Program:
    sus actividades van en `servicios` con programa 'WELLNESS', más sus lugares y sus
    horas establecidas."""
    conn = get_connection()
    try:
        return {"servicios": _servicios_spa(conn, todos),
                "terapeutas": _terapeutas_spa(conn, todos),
                "config": _spa.cargar_config(),
                "wellness": _spa.cargar_config_wellness(),
                "lugares": _spa.lugares_wellness(conn)}
    finally:
        conn.close()


@app.post("/api/spa/config")
async def spa_config(payload: dict, user: dict = Depends(exige("spa", escribir=True))):
    """Cambia el horario del spa y el espacio entre citas."""
    try:
        return {"status": "ok", "config": _spa.guardar_config(payload)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/spa/wellness/config")
async def wellness_config(payload: dict, user: dict = Depends(exige("spa", escribir=True))):
    """Las horas establecidas del Wellness Program: a qué horas empiezan las sesiones."""
    try:
        return {"status": "ok", "config": _spa.guardar_config_wellness(payload)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/spa/lugares")
def wellness_lugares(user: dict = Depends(exige("spa", "catalogo"))):
    """Los lugares del Wellness Program, todos; la pantalla usa los activos al elegir."""
    conn = get_connection()
    try:
        return _spa.lugares_wellness(conn)
    finally:
        conn.close()


def _lugar_wellness(accion):
    conn = get_connection()
    try:
        return {"status": "ok", "id": accion(conn)}
    except _spa.LugarInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/spa/lugares")
def wellness_lugar_agregar(payload: dict,
                           user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    return _lugar_wellness(lambda conn: _spa.guardar_lugar_wellness(conn, payload.get("nombre")))


@app.post("/api/spa/lugares/{lugar_id}/editar")
def wellness_lugar_editar(lugar_id: int, payload: dict,
                          user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    return _lugar_wellness(
        lambda conn: _spa.guardar_lugar_wellness(conn, payload.get("nombre"), lugar_id))


@app.post("/api/spa/lugares/{lugar_id}/estado")
def wellness_lugar_estado(lugar_id: int, payload: dict,
                          user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    return _lugar_wellness(
        lambda conn: _spa.estado_lugar_wellness(conn, lugar_id, bool(payload.get("activo"))))


@app.post("/api/spa/servicio")
async def crear_servicio_spa(payload: dict,
                             user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    codigo = (payload.get("codigo") or "").strip().upper()
    nombre = (payload.get("nombre") or "").strip()
    if not codigo or not nombre:
        raise HTTPException(status_code=400, detail="Hacen falta el código y el nombre.")
    try:
        minutos = int(payload.get("minutos") or 0)
    except (TypeError, ValueError):
        minutos = 0
    if minutos < 5:
        raise HTTPException(status_code=400,
                            detail="La duración tiene que ser de al menos 5 minutos.")
    # SPA o WELLNESS: se decide al crearla y no se cambia después, porque las citas que ya
    # tiene quedarían contadas en la agenda que no es. Ver spa.cambiar_tratamiento.
    programa = _spa.programa_de(payload.get("programa"))
    cupo = _cupo_valido(payload.get("cupo"))
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM spa_servicio WHERE codigo = ? COLLATE NOCASE",
                        (codigo,)).fetchone():
            raise HTTPException(status_code=400, detail="Ya existe un tratamiento con ese código")
        try:
            lugar = _spa.lugar_valido(conn, payload.get("lugar")) if programa == "WELLNESS" else None
        except _spa.LugarInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        orden = (conn.execute("SELECT COALESCE(MAX(orden), 0) o FROM spa_servicio")
                 .fetchone()["o"] or 0) + 1
        tipo_por_defecto = "ACTIVIDAD" if programa == "WELLNESS" else "MASAJE"
        conn.execute(
            """INSERT INTO spa_servicio (codigo, nombre, minutos, tipo, orden,
                                         programa, cupo, lugar)
               VALUES (?,?,?,?,?,?,?,?)""",
            (codigo, nombre, minutos,
             (payload.get("tipo") or tipo_por_defecto).upper()[:10], orden,
             programa, cupo if programa == "WELLNESS" else 1, lugar))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


def _cupo_valido(valor):
    """Cuántos huéspedes caben en una sesión del Wellness Program: de 1 a 100.

    Vacío es 1, una sesión privada — que es como funciona el spa y lo más prudente: un
    cupo inventado de más deja entrar gente que no cabe; uno de menos se corrige con un
    aviso que el equipo puede saltar.
    """
    if valor in (None, ""):
        return 1
    try:
        cupo = int(valor)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="El cupo tiene que ser un número de personas.")
    if not 1 <= cupo <= 100:
        raise HTTPException(status_code=400, detail="El cupo va de 1 a 100 personas.")
    return cupo


@app.post("/api/spa/servicio/{codigo}/editar")
async def editar_servicio_spa(codigo: str, payload: dict,
                              user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    """Cambia un tratamiento: nombre, duración y tipo.

    Aquí se resuelve «Promo of the week»: se le cambia el nombre y la duración cada
    semana sin tocar el código, así las citas que ya la tenían siguen apuntando a ella.
    """
    if "minutos" in payload and not _entero(payload["minutos"]):
        raise HTTPException(status_code=400,
                            detail="La duración tiene que ser un número de minutos.")
    payload = dict(payload)
    # El programa no se edita: ver crear_servicio_spa. Se descarta si viene.
    payload.pop("programa", None)
    if "cupo" in payload:
        payload["cupo"] = _cupo_valido(payload["cupo"])
    if "lugar" in payload:
        conn = get_connection()
        try:
            payload["lugar"] = _spa.lugar_valido(conn, payload["lugar"])
        except _spa.LugarInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        finally:
            conn.close()
    return _editar_catalogo(
        "spa_servicio", "spa_servicio", "codigo", codigo.upper(), payload,
        {"nombre": _texto, "minutos": _entero, "tipo": _texto, "orden": _entero,
         "cupo": _entero, "lugar": _texto})


@app.post("/api/spa/servicio/{codigo}/estado")
def estado_servicio_spa(codigo: str, activo: bool,
                        user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE spa_servicio SET activo = ? WHERE codigo = ?",
                 (1 if activo else 0, codigo.upper()))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/spa/terapeuta")
async def crear_terapeuta(payload: dict,
                          user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    nombre = " ".join((payload.get("nombre") or "").split())[:60]
    if not nombre:
        raise HTTPException(status_code=400, detail="Falta el nombre.")
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM spa_terapeuta WHERE nombre = ? COLLATE NOCASE",
                        (nombre,)).fetchone():
            raise HTTPException(status_code=400, detail="Ya existe una terapeuta con ese nombre")
        conn.execute("INSERT INTO spa_terapeuta (nombre) VALUES (?)", (nombre,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/spa/terapeuta/{nombre}/editar")
async def editar_terapeuta(nombre: str, payload: dict,
                           user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    """Renombra una terapeuta arrastrando sus citas, igual que con los guías."""
    return _editar_catalogo("spa_terapeuta", "spa_terapeuta", "nombre", nombre,
                            payload, {})


@app.post("/api/spa/terapeuta/{nombre}/estado")
def estado_terapeuta(nombre: str, activo: bool,
                     user: dict = Depends(exige("spa", "catalogo", escribir=True))):
    conn = get_connection()
    conn.execute("UPDATE spa_terapeuta SET activo = ? WHERE nombre = ?",
                 (1 if activo else 0, nombre))
    conn.commit()
    conn.close()
    return {"status": "ok"}


# ---------- Las citas ----------

def _revisar_fecha_cita(conn, conf_no, fecha):
    """(fecha_iso, error). La cita tiene que caer en la estadía del huésped.

    Es la misma comprobación que para las amenidades y los tours: una cita en un día en
    que el huésped no está no la puede hacer nadie, y es el error fácil de cometer.
    Una cita SIN reserva (un visitante del día) no se acota: no hay estadía contra la
    que comparar.
    """
    try:
        iso = datetime.date.fromisoformat(str(fecha).strip()).isoformat()
    except (ValueError, AttributeError):
        return None, "La fecha no tiene el formato año-mes-día."
    if not conf_no:
        return iso, None
    r = conn.execute("SELECT arr_date, dep_date FROM reserva WHERE conf_no = ?",
                     (conf_no,)).fetchone()
    if not r:
        return None, "No existe una reserva con ese número."
    llegada, salida = _noches_de_estadia(r)
    if llegada and iso < llegada:
        return None, f"El huésped llega el {llegada}: no puede tener una cita antes."
    if salida and iso > salida:
        return None, f"El huésped se va el {salida}: no puede tener una cita después."
    return iso, None


def _crear_cita(conn, payload, origen, user_id=None):
    """El tronco común del alta: la usa recepción desde la pantalla y el huésped desde
    su enlace. Un solo sitio para que las dos puertas validen igual."""
    codigo = (payload.get("servicio_codigo") or "").strip().upper()
    servicio = conn.execute("SELECT * FROM spa_servicio WHERE codigo = ?",
                            (codigo,)).fetchone()
    if not servicio:
        raise HTTPException(status_code=404, detail="Ese tratamiento no está en la lista")
    if not servicio["activo"]:
        raise HTTPException(status_code=400,
                            detail=f"«{servicio['nombre']}» ya no se está ofreciendo.")

    # EL PROGRAMA LO DICE LA ACTIVIDAD, no quien agenda. El formulario de «Nueva cita»
    # manda el que se eligió en su selector, y si no coincide es que se eligió mal: mejor
    # un error que un masaje contado en la agenda del yoga.
    programa = _spa.programa_de(servicio["programa"])
    if payload.get("programa") and _spa.programa_de(payload["programa"]) != programa:
        raise HTTPException(
            status_code=400,
            detail=(f"«{servicio['nombre']}» es del {_spa.NOMBRE_PROGRAMA[programa]}, "
                    f"no del {_spa.NOMBRE_PROGRAMA[_spa.programa_de(payload['programa'])]}."))
    import lugar_compartido as _lc
    lugar = None
    if programa == "WELLNESS":
        # El lugar que se eligió, y si no, el de siempre de esa actividad.
        try:
            lugar = _spa.lugar_valido(conn, payload.get("lugar")) or servicio["lugar"]
        except _spa.LugarInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
    else:
        # Un masaje se da en el spa (Casa Shebo) o en la habitación (2027-01-01).
        try:
            lugar = _lc.lugar_de_cita_spa(payload.get("lugar"))
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e))

    conf_no = (payload.get("conf_no") or "").strip() or None
    fecha, problema = _revisar_fecha_cita(conn, conf_no, payload.get("fecha"))
    if problema:
        raise HTTPException(status_code=400, detail=problema)

    hora = _spa.normalizar_hora(payload.get("hora"))
    if payload.get("hora") and not hora:
        raise HTTPException(status_code=400, detail="La hora no tiene el formato hora:minutos.")

    room_no = (payload.get("room_no") or "").strip() or None
    nombre = _spa.nombre_de_la_cita(payload.get("nombre_huesped"), None)
    if conf_no:
        r = conn.execute("SELECT room_no, nombre_principal FROM reserva WHERE conf_no = ?",
                         (conf_no,)).fetchone()
        if r:
            # LA HABITACIÓN sale de la reserva, porque tecleada se escribe mal y ese era
            # justo el error del formulario de Google. EL NOMBRE no: en una doble la
            # reserva trae solo al titular y hay que poder decir cuál de los dos recibe
            # el tratamiento. La regla vive en spa.nombre_de_la_cita, para que esta
            # puerta y la del enlace del huésped decidan igual.
            room_no = room_no or r["room_no"]
            nombre = _spa.nombre_de_la_cita(payload.get("nombre_huesped"),
                                            r["nombre_principal"])
    if not room_no and not conf_no:
        raise HTTPException(
            status_code=400,
            detail="Hace falta la reserva o al menos el número de habitación.")

    # EL LUGAR COMPARTIDO BLOQUEA, a todos (lo decidió el lodge, 2027-01-01): un masaje
    # o una sesión no entra en Casa Shebo cerca de una cena privada ni del otro programa.
    # Al huésped no se le dice con qué choca: es la cena de otro huésped.
    _bloqueo_de_cita(conn, {"programa": programa, "hora": hora,
                            "minutos": servicio["minutos"], "lugar": lugar},
                     fecha, huesped=(origen == "HUESPED"))

    def si_no(v):
        if v in (None, ""):
            return None
        if isinstance(v, str):
            return 1 if v.strip().lower() in ("1", "si", "sí", "yes", "true") else 0
        return 1 if v else 0

    acepto = 1 if si_no(payload.get("acepto_terminos")) else 0
    cur = conn.execute(
        """INSERT INTO spa_cita
             (conf_no, room_no, nombre_huesped, servicio_codigo, fecha, hora, minutos,
              terapeuta, estado, origen, condicion_medica, cirugia_reciente, alergias,
              embarazo, buceo_24h, acepto_terminos, acepto_en, nota_operacion,
              programa, lugar)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (conf_no, room_no, nombre, codigo, fecha, hora, servicio["minutos"],
         (payload.get("terapeuta") or "").strip() or None,
         payload.get("estado") if payload.get("estado") in _spa.ESTADOS else "SOLICITADA",
         origen,
         (payload.get("condicion_medica") or "").strip() or None,
         si_no(payload.get("cirugia_reciente")),
         (payload.get("alergias") or "").strip() or None,
         si_no(payload.get("embarazo")),
         si_no(payload.get("buceo_24h")),
         acepto,
         datetime.datetime.now().isoformat(timespec="seconds") if acepto else None,
         (payload.get("nota_operacion") or "").strip() or None,
         programa, lugar))
    conn.commit()
    return cur.lastrowid


def _bloqueo_de_cita(conn, cita, fecha, excluir_id=None, huesped=False):
    """409 si la cita cae encima de una cena privada o del otro programa en Casa Shebo
    (o el sitio compartido que sea). Ver lugar_compartido.py.

    Al HUÉSPED no se le dice con qué choca —es la cena de otro huésped, con su cuarto—:
    solo que esa hora ya no está, igual que cuando se llena."""
    import lugar_compartido as _lc
    if not cita.get("hora") or not fecha:
        return
    mensajes = _lc.revisar_cita(conn, cita, fecha, excluir_id=excluir_id,
                                con_habitacion=not huesped)
    if not mensajes:
        return
    if huesped:
        raise HTTPException(status_code=409,
                            detail=("Esa hora ya no está disponible. Elige otra de las "
                                    "que aparecen y volvemos a intentarlo."))
    raise HTTPException(status_code=409, detail=" ".join(mensajes))


@app.get("/api/spa/citas")
def listar_citas_spa(fecha: str = None, desde: str = None, hasta: str = None,
                     programa: str = None, user: dict = Depends(exige("spa"))):
    """La agenda del spa. Con 'fecha' es el día; con 'desde/hasta', el rango.

    Con `programa` (SPA o WELLNESS) devuelve solo las de ese programa. Los choques se
    calculan igual con el día ENTERO, los dos programas juntos: una terapeuta que da la
    clase de yoga de las 9 no puede estar a esa hora en una cabina, y mirando cada
    agenda por separado eso no se vería en ninguna.
    """
    if fecha:
        desde = hasta = fecha
    conn = get_connection()
    try:
        citas = _citas_spa(conn, desde, hasta)
        _con_avisos(conn, citas)
        cfg = _spa.cargar_config()
        cfg_w = _spa.cargar_config_wellness()
        terapeutas = _terapeutas_spa(conn)
        # Se marca cada cita que choca, con la agenda del mismo día como referencia.
        por_dia = {}
        for c in citas:
            por_dia.setdefault(c["fecha"], []).append(c)
        import lugar_compartido as _lc
        ocupado = {}
        for c in citas:
            c["choques"] = _spa.choques_de(c, por_dia.get(c["fecha"], []), terapeutas,
                                          cfg, cfg_w)
            # Lo que ya quedó montado encima de otra cosa en Casa Shebo (una cena a la que
            # después se le puso hora, por ejemplo) se marca también aquí.
            if c.get("estado") in _spa.ESTADOS_QUE_OCUPAN:
                if c["fecha"] not in ocupado:
                    ocupado[c["fecha"]] = _lc.ocupaciones_del_dia(conn, c["fecha"], cfg)
                c["choques"] += _lc.conflictos(_lc.ocupacion_de_cita(c, cfg),
                                               ocupado[c["fecha"]],
                                               excluir=("CITA", c["id"]))
            c["lugar_efectivo"] = _lc.lugar_efectivo(c, cfg)
        if programa:
            p = _spa.programa_de(programa)
            citas = [c for c in citas if _spa.programa_de(c.get("programa")) == p]
        pendientes = [c for c in citas if c["estado"] == "SOLICITADA"]
        return {"citas": citas, "config": cfg, "terapeutas": terapeutas,
                "wellness": cfg_w, "lugares": _spa.lugares_wellness(conn),
                "solicitudes_pendientes": len(pendientes)}
    finally:
        conn.close()


@app.get("/api/spa/disponibilidad")
def disponibilidad_spa(fecha: str, servicio: str = None, minutos: int = None,
                       excluir: int = None, room_no: str = None, lugar: str = None,
                       user: dict = Depends(exige("spa"))):
    """Las horas en que ese tratamiento cabe ese día.

    Se usa para SUGERIR. El huésped pide y el spa confirma, así que esto no reserva
    nada — pero evita que pida una hora que no existe, que es la mitad del problema.
    """
    import lugar_compartido as _lc
    conn = get_connection()
    try:
        dura = minutos
        s = None
        if servicio:
            s = conn.execute("SELECT * FROM spa_servicio WHERE codigo = ?",
                             (servicio.upper(),)).fetchone()
            if not dura:
                dura = s["minutos"] if s else None
        if s and _spa.es_wellness(dict(s)):
            # Del Wellness Program: solo las horas establecidas en que la sesión tiene
            # lugar. El lugar elegido manda sobre el de siempre de la actividad.
            cfg_w = _spa.cargar_config_wellness()
            actividad = dict(s)
            if lugar:
                actividad["lugar"] = lugar
            citas = _citas_spa(conn, fecha, fecha, incluir_canceladas=False)
            horas = _spa.horas_libres_wellness(citas, actividad, cfg_w, excluir_id=excluir)
            # Sin las que Casa Shebo tiene bloqueadas (ver lugar_compartido.py).
            horas = _lc.filtrar_horas(conn, fecha, horas, actividad, excluir_id=excluir)
            return {"fecha": fecha, "minutos": s["minutos"], "programa": "WELLNESS",
                    "horas": horas,
                    "horas_del_programa": cfg_w["horas"], "config": cfg_w}
        cfg = _spa.cargar_config()
        citas = _citas_spa(conn, fecha, fecha, incluir_canceladas=False)
        terapeutas = _terapeutas_spa(conn)
        # Con la habitación: quien ya tiene una cita puede encadenar la siguiente sin el
        # espacio de limpieza, y esas horas tienen que aparecer en la lista.
        libres = _spa.horas_libres(citas, dura or 60, terapeutas, cfg,
                                   excluir_id=excluir, room_no=room_no)
        # En el spa (no en la habitación), sin las horas que Casa Shebo tiene bloqueadas.
        try:
            donde = _lc.lugar_de_cita_spa(lugar)
        except ValueError:
            donde = None
        libres = _lc.filtrar_horas(conn, fecha, libres,
                                   {"programa": "SPA", "minutos": dura or 60,
                                    "lugar": donde}, excluir_id=excluir, cfg=cfg)
        return {"fecha": fecha, "minutos": dura or 60, "horas": libres,
                "terapeutas": len(terapeutas), "config": cfg,
                "lugar_del_spa": _lc.lugar_del_spa(cfg)}
    finally:
        conn.close()


@app.post("/api/spa/citas")
async def crear_cita_spa(payload: dict, user: dict = Depends(exige("spa", escribir=True))):
    """Alta a mano, desde la pantalla del Spa. Para las citas que llegan por teléfono o
    en el mostrador — y es el único sitio donde se crean a mano, como se pidió."""
    conn = get_connection()
    try:
        # Por defecto una cita creada por el spa entra CONFIRMADA: la está tomando quien
        # atiende, no es una solicitud que alguien tenga que revisar después.
        payload.setdefault("estado", "CONFIRMADA")
        cita_id = _crear_cita(conn, payload, origen="RECEPCION", user_id=user.get("id"))
        cfg = _spa.cargar_config()
        citas = _citas_spa(conn, payload.get("fecha"), payload.get("fecha"),
                           incluir_canceladas=False)
        terapeutas = _terapeutas_spa(conn)
        nueva = next((c for c in citas if c["id"] == cita_id), None)
        avisos = []
        if nueva:
            # Con la regla de SU programa: una clase de yoga no se mide por cabinas.
            avisos = _spa.choques_de(nueva, citas, terapeutas, cfg,
                                     _spa.cargar_config_wellness())
        salud = _spa.avisos_de_salud(nueva or {}, _buceo_de(conn, payload.get("conf_no")))
    finally:
        conn.close()
    return {"status": "ok", "id": cita_id, "avisos": avisos, "avisos_salud": salud}


@app.post("/api/spa/citas/{cita_id}/estado")
def estado_cita_spa(cita_id: int, estado: str, motivo: str = None,
                    user: dict = Depends(exige("spa", escribir=True))):
    """Confirmar, marcar hecha o cancelar."""
    if estado not in _spa.ESTADOS:
        raise HTTPException(status_code=400, detail="Estado inválido")
    conn = get_connection()
    try:
        cita = conn.execute("SELECT * FROM spa_cita WHERE id = ?", (cita_id,)).fetchone()
        if not cita:
            raise HTTPException(status_code=404, detail="No existe esa cita")
        if estado == "CONFIRMADA" and not cita["hora"]:
            raise HTTPException(
                status_code=400,
                detail=("Ponle hora antes de confirmarla: una cita confirmada sin hora "
                        "no le sirve a nadie."))
        # Reactivar una cancelada vuelve a ocupar su lugar: en el tiempo que estuvo
        # cancelada pudo entrar una cena en Casa Shebo a esa hora.
        if cita["estado"] == "CANCELADA" and estado in _spa.ESTADOS_QUE_OCUPAN:
            _bloqueo_de_cita(conn, dict(cita), cita["fecha"], excluir_id=cita_id)
        conn.execute(
            "UPDATE spa_cita SET estado = ?, cancelada_motivo = ? WHERE id = ?",
            (estado, (motivo or "").strip() or None if estado == "CANCELADA" else None,
             cita_id))
        conn.commit()
        # El itinerario del huésped. Solo entran las citas CONFIRMADAS, así que
        # confirmar una la agrega y cancelarla la quita — y en las dos direcciones hay
        # que rehacerlo. Se reutiliza el mismo camino que los tours.
        itinerario = _reflejar_cita_en_itinerario(conn, dict(cita)["conf_no"], estado)
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok", "estado": estado, "itinerario": itinerario}


def _reflejar_cita_en_itinerario(conn, conf_no, estado):
    """Pone al día el itinerario del huésped tras confirmar o cancelar una cita.

    Al CANCELAR de un itinerario editado a mano no se borra nada solo: no hay forma
    segura de saber cuál de las filas escritas a mano es la cita, y borrar la equivocada
    le quita al huésped algo que sí va a hacer. Se avisa y decide recepción — igual que
    con los tours.
    """
    if not conf_no:
        return "sin reserva"
    quitado = None
    if estado in ("CANCELADA", "SOLICITADA"):
        quitado = "una cita de spa"
    return _reflejar_tour_en_itinerario(conn, conf_no, quitado=quitado)


@app.post("/api/spa/citas/{cita_id}/mover")
async def mover_cita_spa(cita_id: int, payload: dict,
                         user: dict = Depends(exige("spa", escribir=True))):
    """Cambia una cita sin cancelarla: la fecha, la hora, la terapeuta o EL SERVICIO.

    Lo pidió el lodge para el servicio: «poder editar el tipo de masaje en caso que el
    cliente quiera cambiarlo y no cancelar del todo la reserva del masaje». Cancelar y
    volver a crear perdía la ficha médica —que es un consentimiento de esa cita— y el
    sitio en la agenda.

    Devuelve los avisos de choque en vez de bloquear: el spa sabe si puede absorber algo
    que el sistema ve apretado, y bloquearlo llevaría a inventar citas para saltárselo.
    """
    conn = get_connection()
    try:
        cita = conn.execute("SELECT * FROM spa_cita WHERE id = ?", (cita_id,)).fetchone()
        if not cita:
            raise HTTPException(status_code=404, detail="No existe esa cita")
        d = dict(cita)

        # EL TRATAMIENTO, y con él la DURACIÓN. La regla vive en spa.py.
        try:
            servicio, minutos = _spa.cambiar_tratamiento(
                conn, cita_id, payload.get("servicio"))
        except _spa.TratamientoInvalido as e:
            raise HTTPException(status_code=404, detail=str(e))

        fecha = d["fecha"]
        if payload.get("fecha"):
            fecha, problema = _revisar_fecha_cita(conn, d["conf_no"], payload["fecha"])
            if problema:
                raise HTTPException(status_code=400, detail=problema)

        hora = d["hora"]
        if "hora" in payload:
            hora = _spa.normalizar_hora(payload.get("hora"))
            if payload.get("hora") and not hora:
                raise HTTPException(status_code=400,
                                    detail="La hora no tiene el formato hora:minutos.")

        terapeuta = d["terapeuta"]
        if "terapeuta" in payload:
            terapeuta = (payload.get("terapeuta") or "").strip() or None
            if terapeuta and not conn.execute(
                    "SELECT 1 FROM spa_terapeuta WHERE nombre = ?", (terapeuta,)).fetchone():
                raise HTTPException(status_code=404, detail="Esa terapeuta no está en la lista")

        # EL LUGAR. En el Wellness Program, uno de su lista (vacío lo quita); en el spa,
        # el spa o la habitación.
        import lugar_compartido as _lc
        lugar = d.get("lugar")
        if "lugar" in payload and _spa.es_wellness(d):
            try:
                lugar = _spa.lugar_valido(conn, payload.get("lugar"))
            except _spa.LugarInvalido as e:
                raise HTTPException(status_code=400, detail=str(e))
        elif "lugar" in payload:
            try:
                lugar = _lc.lugar_de_cita_spa(payload.get("lugar"))
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))

        # EL LUGAR COMPARTIDO, solo si cambió algo que lo toca: cambiarle la terapeuta a
        # una cita vieja no puede quedar trabado por un choque que no causa ese cambio.
        if d["estado"] in _spa.ESTADOS_QUE_OCUPAN and (
                fecha, hora, lugar, minutos) != (d["fecha"], d["hora"], d.get("lugar"),
                                                 d["minutos"]):
            _bloqueo_de_cita(conn, dict(d, hora=hora, lugar=lugar, minutos=minutos),
                             fecha, excluir_id=cita_id)

        conn.execute(
            """UPDATE spa_cita SET fecha = ?, hora = ?, terapeuta = ?,
                                   servicio_codigo = ?, minutos = ?, lugar = ?
               WHERE id = ?""",
            (fecha, hora, terapeuta, servicio, minutos, lugar, cita_id))
        conn.commit()

        cfg = _spa.cargar_config()
        citas = _citas_spa(conn, fecha, fecha, incluir_canceladas=False)
        terapeutas = _terapeutas_spa(conn)
        avisos = []
        # La habitación sale de la lista ya armada y no de la fila de la cita: ahí es la
        # de la RESERVA, que es la que vale si el huésped se cambió de cuarto.
        actual = next((c for c in citas if c["id"] == cita_id), None)
        hab = (actual or {}).get("room_no") or d.get("room_no")
        # Con los minutos NUEVOS: el choque hay que mirarlo con lo que va a durar la
        # cita ahora, no con lo que duraba antes. Y con la regla de su programa.
        if actual:
            avisos = _spa.choques_de(actual, citas, terapeutas, cfg,
                                     _spa.cargar_config_wellness())
        sugerida = None
        if hora and not terapeuta and not _spa.es_wellness(d):
            sugerida = _spa.terapeuta_sugerida(citas, hora, minutos, terapeutas,
                                               cfg, excluir_id=cita_id, room_no=hab)
        # Si la cita ya estaba confirmada, su fila del itinerario tiene la hora vieja.
        itinerario = None
        if d["estado"] in ("CONFIRMADA", "HECHA"):
            itinerario = _reflejar_cita_en_itinerario(conn, d["conf_no"], d["estado"])
            conn.commit()
    finally:
        conn.close()
    return {"status": "ok", "fecha": fecha, "hora": hora, "terapeuta": terapeuta,
            "servicio": servicio, "minutos": minutos, "lugar": lugar,
            "avisos": avisos, "terapeuta_sugerida": sugerida, "itinerario": itinerario}


@app.post("/api/spa/citas/{cita_id}/nota")
async def nota_cita_spa(cita_id: int, payload: dict,
                        user: dict = Depends(exige("spa", escribir=True))):
    conn = get_connection()
    try:
        if not conn.execute("SELECT 1 FROM spa_cita WHERE id = ?", (cita_id,)).fetchone():
            raise HTTPException(status_code=404, detail="No existe esa cita")
        conn.execute("UPDATE spa_cita SET nota_operacion = ? WHERE id = ?",
                     ((payload.get("nota_operacion") or "").strip() or None, cita_id))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.get("/api/spa/enlaces")
def enlaces_spa(fecha: str = None, programa: str = None,
                user: dict = Depends(exige("spa", escribir=True))):
    """Los enlaces personales de los huéspedes que están en el lodge ESE DÍA.

    De aquí se copia el enlace y se le manda por WhatsApp, igual que hoy se manda el del
    formulario de Google. La diferencia es que este enlace ya sabe quién es el huésped:
    no escribe su nombre ni su habitación, y solo se le ofrecen días de su estadía.

    UN SOLO DÍA, no dos semanas. Antes listaba desde hoy hasta catorce días por delante,
    así que la misma habitación aparecía tres y cuatro veces —una por cada reserva que
    le viene— y había que adivinar cuál era la del huésped que está en el cuarto ahora.
    Lo reportó el lodge: «despliega de la misma habitación todas las reservas próximas a
    llegar, lo cual es confuso». Para preparar los de mañana se mueve la fecha de la
    pantalla, que es como se mira todo lo demás.

    QUIEN SE VA ESE DÍA NO ESTÁ: salió en el bote de la mañana y no le queda ninguna
    noche que reservar. Es la misma regla que ya usan el Resumen, la ocupación y el
    reparto del comedor.

    Va por RESERVA. El código de la habitación no sirve para esto: no cambia nunca
    —los QR se imprimen una vez— así que un huésped anterior podría abrir el del
    siguiente.
    """
    fecha = fecha or reloj.hoy().isoformat()
    yy = yymmdd(fecha)
    # EL DEL WELLNESS PROGRAM es el mismo código de la reserva con otra dirección
    # (/wellness/...). Un código por reserva alcanza: los dos enlaces son del mismo
    # huésped, y dos códigos serían dos cosas más que se pueden perder.
    programa = _spa.programa_de(programa)
    prefijo = "/wellness" if programa == "WELLNESS" else "/spa"
    conn = get_connection()
    try:
        # Quien llega ese día y quien ya está en casa: a esos se les manda el enlace.
        filas = conn.execute(
            f"""SELECT conf_no, room_no, nombre_principal, arr_date, dep_date
                FROM reserva
                WHERE res_status != 'CANCELADA'
                  AND {sql_fecha('arr_date')} <= ?
                  AND (dep_date IS NULL OR {sql_fecha('dep_date')} > ?)
                ORDER BY """ + _habs.ORDEN,
            (yy, yy)).fetchall()
        import spa_pagina as _pag
        salida = []
        for f in filas:
            d = dict(f)
            d["token"] = _spa.token_de_reserva(conn, d["conf_no"])
            # El enlace lleva el idioma del ITINERARIO de ese huésped. Así el que
            # recepción copia sale ya en su idioma y nadie tiene que acordarse; el
            # huésped puede cambiarlo igual con el botón EN/ES de la página.
            d["idioma"] = _pag.idioma_valido(_idioma_del_itinerario(conn, d["conf_no"]))
            d["ruta"] = f"{prefijo}/{d['conf_no']}/{d['token']}"
            if d["idioma"] != _pag.IDIOMA_POR_DEFECTO:
                d["ruta"] += f"?idioma={d['idioma']}"
            d["citas"] = conn.execute(
                """SELECT COUNT(*) n FROM spa_cita
                   WHERE conf_no = ? AND estado != 'CANCELADA' AND programa = ?""",
                (d["conf_no"], programa)).fetchone()["n"]
            salida.append(d)
        # La dirección base es la misma que ya se configuró para los itinerarios QR: si
        # el hotel ya la puso ahí, esto funciona sin configurar nada más.
        base = (pub.cargar_config().get("base_url") or "").rstrip("/")
        # La fecha vuelve para que la pantalla pueda decir de qué día es la lista: una
        # lista de habitaciones sin fecha se lee como «todas».
        return {"base_url": base, "fecha": fecha, "programa": programa,
                "prefijo": prefijo, "huespedes": salida}
    finally:
        conn.close()


# ---------- La página del huésped ----------
#
# Pública, sin iniciar sesión, y solo con SU reserva: el código del enlace es lo que la
# abre. Las respuestas médicas NO vienen precargadas a propósito —un enlace se reenvía
# por WhatsApp y no tiene por qué exponer las alergias de la habitación 23—. El huésped
# las contesta y el sistema cruza después contra lo que ya sabe.

def _datos_publicos_spa(conn, reserva, programa="SPA"):
    """Lo que ve el huésped en su enlace. Con programa 'WELLNESS' es el del Wellness
    Program: sus actividades, sus horas establecidas y solo sus citas de wellness."""
    programa = _spa.programa_de(programa)
    llegada, salida = _noches_de_estadia(reserva)
    servicios = [{"codigo": s["codigo"], "nombre": s["nombre"], "minutos": s["minutos"],
                  "tipo": s["tipo"], "lugar": s.get("lugar")}
                 for s in _servicios_spa(conn, programa=programa)]
    mias = conn.execute(
        # El nombre va en la lista para que, en una habitación de dos, cada quien vea
        # cuál cita es suya. Sin él las dos se ven iguales y la segunda parece repetida.
        """SELECT c.id, c.fecha, c.hora, c.estado, c.nombre_huesped, c.lugar,
                  s.nombre AS servicio_nombre
           FROM spa_cita c LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
           WHERE c.conf_no = ? AND c.estado != 'CANCELADA' AND c.programa = ?
           ORDER BY c.fecha, c.hora""", (reserva["conf_no"], programa)).fetchall()
    # TODOS LOS QUE ESTÁN EN EL CUARTO, no solo el titular. Lo pidió el lodge: «que
    # aparezcan los 2 nombres o los que correspondan a las personas que están en la
    # habitación». En una doble, saludar solo al titular deja fuera al otro de un enlace
    # que también es suyo — y es justo quien puede estar pidiendo el masaje.
    #
    # La composición sale de la MISMA función que escribe el nombre en la hoja del día,
    # para que el enlace y la hoja no nombren a gente distinta. Allá va en mayúsculas
    # porque es una hoja de operación; aquí no, que la lee el huésped.
    import hoja_dia as _hoja
    acompanantes = _hoja._acompanantes(conn, [reserva["conf_no"]])
    return {
        "conf_no": reserva["conf_no"],
        "room_no": reserva["room_no"],
        "nombre": reserva["nombre_principal"],
        "nombres": _hoja._nombre_legible(acompanantes.get(reserva["conf_no"]),
                                         reserva["nombre_principal"],
                                         mayusculas=False,
                                         pax=(reserva.get("adl") or 0)
                                             + (reserva.get("chl") or 0)),
        "estadia_desde": llegada,
        "estadia_hasta": salida,
        "servicios": servicios,
        "programa": programa,
        "config": (_spa.cargar_config_wellness() if programa == "WELLNESS"
                   else _spa.cargar_config()),
        "mis_citas": [dict(m) for m in mias],
    }


@app.get("/api/spa/publico/{conf_no}/{token}")
def spa_publico_datos(conf_no: str, token: str, programa: str = None):
    """Lo que la página del huésped necesita para armarse. Sin datos de nadie más."""
    conn = get_connection()
    try:
        reserva = _spa.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        return _datos_publicos_spa(conn, reserva, programa)
    finally:
        conn.close()


@app.get("/api/spa/publico/{conf_no}/{token}/horas")
def spa_publico_horas(conf_no: str, token: str, fecha: str, servicio: str):
    """Las horas libres de ese día, para que el huésped no pida una que no existe."""
    conn = get_connection()
    try:
        reserva = _spa.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        s = conn.execute("SELECT * FROM spa_servicio WHERE codigo = ? AND activo = 1",
                         (servicio.upper(),)).fetchone()
        if not s:
            raise HTTPException(status_code=404, detail="Ese tratamiento no está disponible")
        import lugar_compartido as _lc
        if _spa.es_wellness(dict(s)):
            # Solo las horas establecidas con lugar en la sesión: lo que el huésped
            # puede pedir tiene que ser lo mismo que después se le acepta.
            citas = _citas_spa(conn, fecha, fecha, incluir_canceladas=False)
            horas = _spa.horas_libres_wellness(citas, dict(s), _spa.cargar_config_wellness())
            return {"fecha": fecha, "minutos": s["minutos"],
                    "horas": _lc.filtrar_horas(conn, fecha, horas, dict(s))}
        cfg = _spa.cargar_config()
        citas = _citas_spa(conn, fecha, fecha, incluir_canceladas=False)
        # Con SU habitación: quien ya tiene una cita puede encadenar la siguiente justo
        # después, sin el espacio de limpieza. Si no se pasara, esa hora no saldría en la
        # lista aunque al pedirla entrara — y la lista es todo lo que el huésped ve.
        libres = _spa.horas_libres(citas, s["minutos"], _terapeutas_spa(conn), cfg,
                                   room_no=reserva["room_no"])
        # El huésped pide en el spa, nunca en la habitación: sin las horas que Casa Shebo
        # tiene bloqueadas por una cena o una sesión de wellness.
        libres = _lc.filtrar_horas(conn, fecha, libres,
                                   {"programa": "SPA", "minutos": s["minutos"], "lugar": None},
                                   cfg=cfg)
        return {"fecha": fecha, "minutos": s["minutos"], "horas": libres}
    finally:
        conn.close()


@app.post("/api/spa/publico/{conf_no}/{token}")
async def spa_publico_pedir(conf_no: str, token: str, payload: dict):
    """El huésped pide su cita. Entra como SOLICITADA y el spa la confirma."""
    conn = get_connection()
    try:
        reserva = _spa.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        if not payload.get("acepto_terminos"):
            raise HTTPException(
                status_code=400,
                detail="Hay que aceptar los términos para reservar el tratamiento.")
        # El programa lo dice la actividad que eligió, no la página desde la que pide.
        elegida = conn.execute(
            "SELECT programa FROM spa_servicio WHERE codigo = ?",
            ((payload.get("servicio_codigo") or "").strip().upper(),)).fetchone()
        programa = _spa.programa_de(elegida["programa"] if elegida else None)
        # Un tope por reserva Y PROGRAMA: sin él, este enlace es público y una sola
        # persona podría dejar la agenda llena de solicitudes. Por programa, para que
        # tres masajes no le cierren al huésped la clase de yoga.
        ya = conn.execute(
            """SELECT COUNT(*) n FROM spa_cita
               WHERE conf_no = ? AND estado IN ('SOLICITADA','CONFIRMADA')
                 AND programa = ?""",
            (conf_no, programa)).fetchone()["n"]
        if ya >= 12:
            raise HTTPException(
                status_code=429,
                detail=("Ya hay varias citas pedidas para esta habitación. "
                        "Habla con recepción para agregar otra."))

        datos = dict(payload)
        # Lo que decide el sistema y no el formulario: de qué reserva es, qué habitación
        # y en qué estado entra. El cuarto sale de la reserva porque tecleado se escribe
        # mal, y ese era el error del formulario de Google.
        datos["conf_no"] = conf_no
        datos["room_no"] = reserva["room_no"]
        datos["estado"] = "SOLICITADA"

        # EL NOMBRE NO. Lo pidió el lodge: «en algunas habitaciones hay 2 pax y no
        # sabemos cuál toma el masaje». Aquí se pisaba siempre con el titular de la
        # reserva, así que en una doble el spa recibía el nombre equivocado la mitad de
        # las veces —y sin dar error: la cita llegaba completa, solo que a nombre de
        # quien no se iba a acostar en la camilla, con la ficha médica del otro.
        datos["nombre_huesped"] = _spa.nombre_de_la_cita(
            payload.get("nombre_huesped"), reserva["nombre_principal"])
        datos.pop("terapeuta", None)      # la asigna el spa al confirmar
        # EL LUGAR TAMPOCO. Un masaje pedido por el enlace es en el spa, y una sesión en el
        # lugar de su actividad. Si el huésped pudiera mandar «Habitación» se saltaría el
        # bloqueo de Casa Shebo con solo escribirlo.
        datos.pop("lugar", None)

        # LA HORA TOMADA SE BLOQUEA, aquí sí. En la pantalla del spa los choques solo se
        # avisan —quien atiende sabe si puede absorber algo apretado— pero al huésped no
        # se le puede dejar pedir una hora que no existe: se iría creyendo que la tiene.
        #
        # BEGIN IMMEDIATE toma el bloqueo de escritura ANTES de comprobar. Sin eso hay
        # una carrera real: dos huéspedes tocan las 10:00 en el mismo segundo, los dos
        # pasan la comprobación y los dos entran. Con dos terapeutas y una hora, no puede
        # haber tres citas.
        # Se toma el control de las transacciones: por omisión, sqlite3 de Python abre
        # una implícita al escribir, y un BEGIN encima de esa da error.
        conn.isolation_level = None
        conn.execute("BEGIN IMMEDIATE")
        try:
            hora = _spa.normalizar_hora(datos.get("hora"))
            servicio = conn.execute(
                "SELECT * FROM spa_servicio WHERE codigo = ?",
                ((datos.get("servicio_codigo") or "").strip().upper(),)).fetchone()
            if servicio and _spa.es_wellness(dict(servicio)):
                # DEL WELLNESS PROGRAM: el huésped solo puede pedir una hora establecida
                # y con lugar en la sesión — ni una hora inventada ni una clase llena. El
                # lugar no lo elige él: es el de siempre de la actividad.
                datos.pop("lugar", None)
                cfg_w = _spa.cargar_config_wellness()
                choques = ([] if hora and hora in cfg_w["horas"]
                           else ["fuera de las horas del programa"])
                if not choques:
                    choques = _spa.revisar_choque_wellness(
                        _citas_spa(conn, datos.get("fecha"), datos.get("fecha"),
                                   incluir_canceladas=False),
                        dict(servicio), hora, cfg_w, lugar=servicio["lugar"])
                if choques:
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail=("Esa sesión ya no tiene lugar a esa hora. Elige otra de "
                                "las que aparecen y volvemos a intentarlo."))
            elif hora and servicio:
                cfg = _spa.cargar_config()
                choques = _spa.revisar_choque(
                    _citas_spa(conn, datos.get("fecha"), datos.get("fecha"),
                               incluir_canceladas=False),
                    hora, servicio["minutos"], _terapeutas_spa(conn), cfg,
                    room_no=reserva["room_no"])
                if choques:
                    conn.rollback()
                    raise HTTPException(
                        status_code=409,
                        detail=("Esa hora ya se ocupó mientras llenabas el formulario. "
                                "Elige otra de las que aparecen y volvemos a intentarlo."))
            cita_id = _crear_cita(conn, datos, origen="HUESPED")
        except HTTPException:
            raise
        except Exception:
            conn.rollback()
            raise
        respuesta = _datos_publicos_spa(conn, reserva, programa)
    finally:
        conn.close()

    # Aviso al celular de recepción y del spa. Va después de guardar: si el aviso falla,
    # la solicitud ya está anotada.
    try:
        import notificaciones as notif
        notif.aviso_cita_spa(
            # El nombre del aviso es el de QUIEN RECIBE el tratamiento, no el del titular
            # de la reserva: el aviso sirve para saber a quién se espera en la camilla.
            {"room_no": reserva["room_no"], "nombre": datos["nombre_huesped"],
             "fecha": datos.get("fecha"), "hora": datos.get("hora"),
             "servicio": datos.get("servicio_codigo"), "programa": programa})
    except Exception as e:
        print(f"[avisos] no se pudo avisar de la cita de spa: {type(e).__name__}: {e}")

    return {"status": "ok", "id": cita_id, **respuesta}


@app.get("/spa/{conf_no}/{token}", response_class=HTMLResponse)
def pagina_spa_huesped(conf_no: str, token: str, idioma: str = None):
    """La página que abre el huésped con su enlace.

    El idioma va por omisión en inglés y la propia página tiene un botón EN/ES. Si el
    enlace lo trae puesto (`?idioma=es`) manda ese: lo puso recepción a propósito, con
    el idioma del itinerario de ese huésped.
    """
    conn = get_connection()
    try:
        reserva = _spa.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        if not idioma:
            idioma = _idioma_del_itinerario(conn, conf_no)
    finally:
        conn.close()
    import spa_pagina
    return HTMLResponse(spa_pagina.html(conf_no, token, idioma))


@app.get("/wellness/{conf_no}/{token}", response_class=HTMLResponse)
def pagina_wellness_huesped(conf_no: str, token: str, idioma: str = None):
    """La página del Wellness Program. El mismo código de la reserva que el del spa —es
    el mismo huésped— y la misma página, con sus actividades y sus horas establecidas."""
    conn = get_connection()
    try:
        reserva = _spa.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        if not idioma:
            idioma = _idioma_del_itinerario(conn, conf_no)
    finally:
        conn.close()
    import spa_pagina
    return HTMLResponse(spa_pagina.html(conf_no, token, idioma, programa="WELLNESS"))


def _idioma_del_itinerario(conn, conf_no):
    """El idioma en que el huésped ve su itinerario, si ya tiene uno.

    Sirve para que el formulario del spa le salga en el mismo idioma sin que nadie
    tenga que acordarse. Si no tiene itinerario todavía, se devuelve None y la página
    se queda en inglés, que es el idioma base.
    """
    try:
        fila = conn.execute("SELECT idioma FROM itinerario WHERE conf_no = ?",
                            (conf_no,)).fetchone()
        return dict(fila)["idioma"] if fila else None
    except Exception:
        return None


@app.delete("/api/spa/citas/{cita_id}")
def borrar_cita_spa(cita_id: int, user: dict = Depends(exige("spa", escribir=True))):
    """Borra una cita del todo.

    Se permite solo con las que nunca se confirmaron: una cita atendida o cancelada es
    historia del spa —y su ficha médica es un consentimiento con fecha— así que esas se
    cancelan, no se borran.
    """
    conn = get_connection()
    try:
        cita = conn.execute("SELECT estado FROM spa_cita WHERE id = ?", (cita_id,)).fetchone()
        if not cita:
            raise HTTPException(status_code=404, detail="No existe esa cita")
        if cita["estado"] != "SOLICITADA":
            raise HTTPException(
                status_code=400,
                detail=("Solo se borran las solicitudes que nunca se confirmaron. "
                        "Esta cancélala: queda el registro de que existió."))
        conn.execute("DELETE FROM spa_cita WHERE id = ?", (cita_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


# ===========================================================================
# HOUSEKEEPING — la lavandería
# ===========================================================================
# Mismo trato que el spa: el huésped pide por su enlace, housekeeping confirma. Reemplaza
# al formulario de Google que hoy se le manda por WhatsApp. El porqué de cada decisión
# está en housekeeping.py.

import housekeeping as _hk


def _prendas_hk(conn, solo_activas=True):
    cond = " WHERE activo = 1" if solo_activas else ""
    filas = [dict(f) for f in conn.execute(
        f"SELECT codigo, nombre, nombre_en, orden, activo, precio_centavos "
        f"FROM hk_prenda{cond} ORDER BY orden, nombre")]
    for f in filas:
        f["precio"] = _hk.formato_precio(f["precio_centavos"])
    return filas


def _items_de(conn, ids):
    """Las prendas de varios pedidos de una vez, para no consultar dentro del bucle."""
    if not ids:
        return {}
    marcas = ",".join("?" * len(ids))
    filas = conn.execute(
        f"""SELECT pedido_id, prenda_codigo, prenda_nombre, cantidad, precio_centavos
            FROM hk_pedido_item WHERE pedido_id IN ({marcas})
            ORDER BY id""", list(ids)).fetchall()
    por_pedido = {}
    for f in filas:
        d = dict(f)
        d["precio"] = _hk.formato_precio(d["precio_centavos"])
        # El subtotal de la línea, ya calculado: es lo que housekeeping revisa contra la
        # bolsa cuando el huésped pregunta de dónde salió el total.
        d["subtotal"] = (_hk.formato_precio(d["precio_centavos"] * (d["cantidad"] or 0))
                         if d["precio_centavos"] is not None else "")
        por_pedido.setdefault(f["pedido_id"], []).append(d)
    return por_pedido


def _pedidos_hk(conn, desde=None, hasta=None, conf_no=None, incluir_canceladas=True):
    """Los pedidos de un rango de días, con sus prendas.

    La habitación que se devuelve es la de la RESERVA, no la copiada al pedir: si el
    huésped se cambió de cuarto, housekeeping tiene que ir al de ahora. Es la misma
    decisión que en el spa.
    """
    cond, params = [], []
    if desde:
        cond.append("p.fecha >= ?")
        params.append(desde)
    if hasta:
        cond.append("p.fecha <= ?")
        params.append(hasta)
    if conf_no:
        cond.append("p.conf_no = ?")
        params.append(conf_no)
    if not incluir_canceladas:
        cond.append("p.estado != 'CANCELADO'")
    donde = (" WHERE " + " AND ".join(cond)) if cond else ""

    filas = conn.execute(
        f"""SELECT p.*, r.room_no AS room_actual, r.nombre_principal
            FROM hk_pedido p
            LEFT JOIN reserva r ON r.conf_no = p.conf_no
            {donde}
            ORDER BY p.fecha, p.hora, p.id""", params).fetchall()
    items = _items_de(conn, [f["id"] for f in filas])
    salida = []
    for f in filas:
        d = dict(f)
        d["room_no"] = d.pop("room_actual", None) or d.get("room_no")
        d["nombre_huesped"] = d.get("nombre_principal") or d.get("nombre_huesped")
        d.pop("nombre_principal", None)
        d["items"] = items.get(f["id"], [])
        d["total_prendas"] = sum(int(i["cantidad"] or 0) for i in d["items"])
        d["resumen"] = " · ".join(
            f"{i['cantidad']} {str(i['prenda_nombre']).lower()}" for i in d["items"])
        # La cuenta COTIZADA, no una recalculada con los precios ni el IVA de hoy: es lo
        # que se le dijo a esta persona ese día.
        d["subtotal"] = _hk.formato_precio(d.get("subtotal_centavos"))
        d["iva"] = _hk.formato_precio(d.get("iva_centavos"))
        d["total"] = _hk.formato_precio(d.get("total_centavos"))
        d["total_incompleto"] = (d.get("total_centavos") is None
                                 and any(i["precio_centavos"] is None for i in d["items"]))
        salida.append(d)
    return salida


def _crear_pedido_hk(conn, datos, items, origen="RECEPCION"):
    """Guarda el pedido y sus prendas. Devuelve el id."""
    cfg = _hk.cargar_config()
    hora = _hk.normalizar_hora(datos.get("hora"))
    # La cuenta se guarda desglosada y con el porcentaje del día. Si a alguna prenda le
    # falta el precio queda todo en NULL: una cuenta a la que le falta una línea no es una
    # cuenta, y decirla igual sería darle al huésped un número que no va a coincidir.
    cuenta = _hk.cuenta_de(items, cfg)
    completo = cuenta["completo"]
    cur = conn.execute(
        """INSERT INTO hk_pedido
             (conf_no, room_no, nombre_huesped, fecha, hora, estado, origen,
              nota_huesped, nota_operacion, mismo_dia,
              subtotal_centavos, iva_centavos, iva_porcentaje, total_centavos)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        ((datos.get("conf_no") or "").strip() or None,
         (datos.get("room_no") or "").strip() or None,
         (datos.get("nombre_huesped") or "").strip() or None,
         (datos.get("fecha") or "").strip(),
         hora,
         datos.get("estado") or ("SOLICITADO" if origen == "HUESPED" else "CONFIRMADO"),
         origen,
         (datos.get("nota_huesped") or "").strip() or None,
         (datos.get("nota_operacion") or "").strip() or None,
         # Lo que se le DIJO al huésped queda guardado. Si mañana se mueve la hora tope,
         # lo prometido ayer no cambia.
         None if _hk.vuelve_mismo_dia(hora, cfg) is None
         else (1 if _hk.vuelve_mismo_dia(hora, cfg) else 0),
         cuenta["subtotal_centavos"] if completo else None,
         cuenta["iva_centavos"] if completo else None,
         cuenta["iva_porcentaje"] if completo else None,
         cuenta["total_centavos"] if completo else None))
    pedido_id = cur.lastrowid
    conn.executemany(
        """INSERT INTO hk_pedido_item
             (pedido_id, prenda_codigo, prenda_nombre, cantidad, precio_centavos)
           VALUES (?,?,?,?,?)""",
        [(pedido_id, i["codigo"], i["nombre"], i["cantidad"], i.get("precio_centavos"))
         for i in items])
    conn.commit()
    return pedido_id


# ---------- Catálogo y horario ----------

@app.get("/api/housekeeping/catalogo")
def catalogo_hk(user: dict = Depends(exige("housekeeping"))):
    conn = get_connection()
    try:
        return {"prendas": _prendas_hk(conn, solo_activas=False),
                "config": _hk.cargar_config(),
                "estados": list(_hk.ESTADOS)}
    finally:
        conn.close()


@app.post("/api/housekeeping/config")
async def guardar_config_hk(payload: dict,
                            user: dict = Depends(exige("housekeeping", escribir=True))):
    try:
        return {"status": "ok", "config": _hk.guardar_config(payload or {})}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/housekeeping/prenda")
async def crear_prenda_hk(payload: dict,
                          user: dict = Depends(exige("housekeeping", escribir=True))):
    codigo = (payload.get("codigo") or "").strip().upper()
    nombre = (payload.get("nombre") or "").strip()
    if not codigo or not nombre:
        raise HTTPException(status_code=400, detail="Hacen falta el código y el nombre.")
    precio = _hk.centavos_de(payload.get("precio"))
    if precio is False:
        raise HTTPException(
            status_code=400,
            detail="El precio va como 2.50. Déjalo vacío si todavía no lo tienes.")
    conn = get_connection()
    try:
        if conn.execute("SELECT 1 FROM hk_prenda WHERE codigo = ?", (codigo,)).fetchone():
            raise HTTPException(status_code=400, detail=f"Ya existe la prenda {codigo}.")
        orden = conn.execute(
            "SELECT COALESCE(MAX(orden), 0) + 1 n FROM hk_prenda").fetchone()["n"]
        conn.execute(
            """INSERT INTO hk_prenda (codigo, nombre, nombre_en, orden, precio_centavos)
               VALUES (?,?,?,?,?)""",
            (codigo, nombre, (payload.get("nombre_en") or "").strip() or None,
             payload.get("orden") or orden, precio))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/housekeeping/prenda/{codigo}/editar")
async def editar_prenda_hk(codigo: str, payload: dict,
                           user: dict = Depends(exige("housekeeping", escribir=True))):
    """Corregir una prenda sin crear otra.

    Igual que en el catálogo de tours y en el del spa: renombrar tiene que ser posible,
    porque si no la gente crea una prenda nueva y quedan dos que son la misma.
    """
    campos, valores = [], []
    for clave in ("nombre", "nombre_en", "orden"):
        if clave in payload:
            campos.append(f"{clave} = ?")
            v = payload[clave]
            valores.append(str(v).strip() if isinstance(v, str) else v)
    # El precio se cambia aquí y afecta a los pedidos NUEVOS. Los ya hechos conservan el
    # que se cotizó: por eso el precio viaja copiado en cada línea del pedido.
    if "precio" in payload:
        precio = _hk.centavos_de(payload["precio"])
        if precio is False:
            raise HTTPException(
                status_code=400,
                detail="El precio va como 2.50. Déjalo vacío si todavía no lo tienes.")
        campos.append("precio_centavos = ?")
        valores.append(precio)
    if not campos:
        return {"status": "ok"}
    conn = get_connection()
    try:
        cur = conn.execute(f"UPDATE hk_prenda SET {', '.join(campos)} WHERE codigo = ?",
                           valores + [codigo.upper()])
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="No existe esa prenda")
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/housekeeping/prenda/{codigo}/estado")
async def estado_prenda_hk(codigo: str, payload: dict,
                           user: dict = Depends(exige("housekeeping", escribir=True))):
    """Apaga o enciende una prenda. NO se borra: los pedidos viejos la mencionan."""
    conn = get_connection()
    try:
        cur = conn.execute("UPDATE hk_prenda SET activo = ? WHERE codigo = ?",
                           (1 if payload.get("activo") else 0, codigo.upper()))
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="No existe esa prenda")
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


# ---------- Los pedidos ----------

@app.get("/api/housekeeping/pedidos")
def pedidos_hk(desde: str = None, hasta: str = None, conf_no: str = None,
               user: dict = Depends(exige("housekeeping"))):
    hoy = reloj.hoy().isoformat()
    conn = get_connection()
    try:
        return {"pedidos": _pedidos_hk(conn, desde or hoy, hasta or desde or hoy,
                                       conf_no=conf_no),
                "config": _hk.cargar_config()}
    finally:
        conn.close()


@app.post("/api/housekeeping/pedidos")
async def crear_pedido_hk(payload: dict,
                          user: dict = Depends(exige("housekeeping", escribir=True))):
    """Un pedido tomado por teléfono o en el mostrador. Entra ya confirmado."""
    if not (payload.get("fecha") or "").strip():
        raise HTTPException(status_code=400, detail="Falta el día de la recolección.")
    conn = get_connection()
    try:
        # El precio sale del catálogo, no del formulario: es lo que impide que un pedido
        # llegue con los precios puestos por quien lo mandó.
        prendas = {p["codigo"]: {"nombre": p["nombre"],
                                 "precio_centavos": p["precio_centavos"]}
                   for p in _prendas_hk(conn)}
        items, problema = _hk.limpiar_items(payload.get("items"), prendas)
        if problema:
            raise HTTPException(status_code=400, detail=problema)
        pedido_id = _crear_pedido_hk(conn, payload, items, origen="RECEPCION")
    finally:
        conn.close()
    return {"status": "ok", "id": pedido_id}


@app.post("/api/housekeeping/pedidos/{pedido_id}/estado")
async def estado_pedido_hk(pedido_id: int, payload: dict,
                           user: dict = Depends(exige("housekeeping", escribir=True))):
    """Confirmar, marcar recogido, marcar entregado o cancelar.

    Cada paso anota SU hora. Es lo que después permite ajustar la hora tope con datos y
    no de memoria.
    """
    nuevo = (payload.get("estado") or "").strip().upper()
    conn = get_connection()
    try:
        fila = conn.execute("SELECT estado FROM hk_pedido WHERE id = ?",
                            (pedido_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No existe ese pedido")
        ok, motivo = _hk.puede_pasar_a(fila["estado"], nuevo)
        if not ok:
            raise HTTPException(status_code=400, detail=motivo)

        campos = ["estado = ?"]
        valores = [nuevo]
        marca = {"CONFIRMADO": "confirmado_en", "RECOGIDO": "recogido_en",
                 "ENTREGADO": "entregado_en"}.get(nuevo)
        if marca:
            campos.append(f"{marca} = datetime('now')")
        if nuevo == "CANCELADO":
            campos.append("cancelado_motivo = ?")
            valores.append((payload.get("motivo") or "").strip() or None)
        if payload.get("atendido_por"):
            campos.append("atendido_por = ?")
            valores.append(str(payload["atendido_por"]).strip()[:60])
        elif nuevo in ("RECOGIDO", "ENTREGADO"):
            campos.append("atendido_por = COALESCE(atendido_por, ?)")
            valores.append(user.get("username") or user.get("nombre") or None)

        conn.execute(f"UPDATE hk_pedido SET {', '.join(campos)} WHERE id = ?",
                     valores + [pedido_id])
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/housekeeping/pedidos/{pedido_id}/nota")
async def nota_pedido_hk(pedido_id: int, payload: dict,
                         user: dict = Depends(exige("housekeeping", escribir=True))):
    conn = get_connection()
    try:
        cur = conn.execute("UPDATE hk_pedido SET nota_operacion = ? WHERE id = ?",
                           ((payload.get("nota") or "").strip() or None, pedido_id))
        if not cur.rowcount:
            raise HTTPException(status_code=404, detail="No existe ese pedido")
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.delete("/api/housekeeping/pedidos/{pedido_id}")
def borrar_pedido_hk(pedido_id: int,
                     user: dict = Depends(exige("housekeeping", escribir=True))):
    """Borra un pedido del todo. Solo los que nunca se confirmaron.

    Uno ya recogido o entregado es historia de lo que se hizo con la ropa de un huésped:
    ese se cancela, y queda el registro de que existió.
    """
    conn = get_connection()
    try:
        fila = conn.execute("SELECT estado FROM hk_pedido WHERE id = ?",
                            (pedido_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No existe ese pedido")
        if fila["estado"] != "SOLICITADO":
            raise HTTPException(
                status_code=400,
                detail=("Solo se borran los pedidos que nunca se confirmaron. "
                        "Este cancélalo: queda el registro de que existió."))
        conn.execute("DELETE FROM hk_pedido WHERE id = ?", (pedido_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


# ---------- Los enlaces que se le mandan al huésped ----------

def _qr_data_uri(url, tamano=8):
    """El QR de una dirección, listo para meter en un <img>. '' si no se pudo.

    Se dibuja con el MISMO generador que los QR de las habitaciones (qr_huesped), para
    que un código impreso del lodge se lea igual que otro: mismo nivel de corrección de
    errores y mismo margen. Un QR con menos margen del que toca lo lee un teléfono nuevo
    y no lo lee uno viejo, y eso no se descubre hasta que el huésped está delante.

    Si algo falla devuelve cadena vacía en vez de romper: la pantalla sigue enseñando el
    enlace en texto, que es con lo que se venía trabajando.
    """
    import base64
    try:
        import qr_huesped as _qrh
        return ("data:image/png;base64,"
                + base64.b64encode(_qrh.generar_qr_png(url, tamano).getvalue()).decode())
    except Exception:
        return ""


@app.get("/api/housekeeping/enlaces")
def enlaces_hk(desde: str = None, hasta: str = None,
               user: dict = Depends(exige("housekeeping", escribir=True))):
    """El enlace de lavandería. Es UNO SOLO para todo el hotel.

    Antes esto devolvía un enlace por habitación y la pantalla los listaba para copiarlos
    de a uno. Se quitaron: con el enlace único no se ocupan, y tener las dos cosas en la
    misma ventana solo daba la duda de cuál mandar.

    Las rutas del enlace por reserva NO se borraron: siguen abriendo. Los que ya se le
    mandaron a un huésped que está en casa tienen que seguir funcionando — dejarlos en
    404 sería romperle el pedido a alguien a mitad de su estadía, sin ganar nada.
    """
    base = (pub.cargar_config().get("base_url") or "").rstrip("/")
    # SIN CÓDIGO NO SE ARMA UN ENLACE. `token_general()` devuelve None cuando el archivo
    # donde vive está ilegible y no hay copia — ahí NO acuña uno nuevo, a propósito, para
    # no pisar el que quizá todavía se pueda devolver. Pegándolo igual, la pantalla
    # enseñaría «…/housekeeping/general/None» y alguien lo mandaría por WhatsApp.
    codigo = _hk.token_general()
    ruta = f"/housekeeping/general/{codigo}" if codigo else ""
    # 'huespedes' se deja vacía y no se quita: la pantalla vieja que siga cargada en
    # algún navegador la recorre, y sin la clave reventaría en vez de mostrar la lista
    # vacía. Cuesta una línea y evita un error en la pantalla de alguien.
    return {"base_url": base, "ruta_general": ruta, "huespedes": [],
            # Para que la pantalla sepa DECIR qué pasó en vez de enseñar un enlace roto:
            # el código no se pudo leer y hay que devolver el que ya se mandó.
            "sin_codigo": not codigo,
            # EL QR DEL MISMO ENLACE. Lo pidió el lodge: «generar un código QR para el
            # link de lavandería, y evitar enviar el link y que accedan por QR, más
            # fácil». Un enlace de 60 caracteres con un código dentro no se teclea: o se
            # manda por WhatsApp o se escanea, y escanear es lo que se puede imprimir y
            # dejar en el cuarto.
            #
            # VA EN LA MISMA RESPUESTA y no en su propia dirección, a propósito: así el
            # QR y el texto del enlace salen SIEMPRE del mismo sitio. Con dos llamadas,
            # cambiar el enlace podría dejar el QR dibujando el anterior —y un QR que
            # abre un enlace muerto es peor que no tenerlo, porque parece que funciona.
            #
            # Como data URI para que la pantalla lo pinte y lo deje descargar sin una
            # segunda petición con su token. Son ~1 KB.
            "qr": _qr_data_uri(base + ruta) if ruta else ""}


# ---------- La página del huésped ----------

def _datos_publicos_hk(conn, reserva):
    llegada, salida = _noches_de_estadia(reserva)
    cfg = _hk.cargar_config()
    mios = _pedidos_hk(conn, conf_no=reserva["conf_no"], incluir_canceladas=False)
    return {
        "conf_no": reserva["conf_no"],
        "room_no": reserva["room_no"],
        "nombre": reserva["nombre_principal"],
        "estadia_desde": llegada,
        "estadia_hasta": salida,
        "prendas": [{"codigo": p["codigo"],
                     "nombre": p["nombre_en"] or p["nombre"],
                     # En centavos, para que la página sume enteros y no decimales.
                     "precio_centavos": p["precio_centavos"],
                     "precio": p["precio"]}
                    for p in _prendas_hk(conn)],
        "moneda": _hk.MONEDA,
        "config": cfg,
        "horas": _hk.horas_de_recoleccion(cfg),
        "mis_pedidos": [
            {"id": m["id"], "fecha": m["fecha"], "hora": m["hora"],
             "estado": m["estado"], "resumen": m["resumen"],
             "mismo_dia": m["mismo_dia"], "total": m["total"]}
            for m in mios],
    }


@app.get("/api/housekeeping/publico/{conf_no}/{token}")
def hk_publico_datos(conf_no: str, token: str):
    """Lo que la página del huésped necesita. Sin datos de nadie más."""
    conn = get_connection()
    try:
        reserva = _hk.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        return _datos_publicos_hk(conn, reserva)
    finally:
        conn.close()


@app.post("/api/housekeeping/publico/{conf_no}/{token}")
async def hk_publico_pedir(conf_no: str, token: str, payload: dict):
    """El huésped manda su ropa. Entra como SOLICITADO y housekeeping confirma."""
    conn = get_connection()
    try:
        reserva = _hk.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")

        fecha = (payload.get("fecha") or "").strip()
        if not fecha:
            raise HTTPException(status_code=400, detail="Falta el día de la recolección.")
        llegada, salida = _noches_de_estadia(reserva)
        if llegada and salida and not (llegada <= fecha <= salida):
            raise HTTPException(
                status_code=400,
                detail="Ese día no cae dentro de tu estadía.")

        # Un tope por reserva, igual que en el spa: el enlace es público y sin esto una
        # sola habitación podría llenar la lista de housekeeping.
        ya = conn.execute(
            """SELECT COUNT(*) n FROM hk_pedido
               WHERE conf_no = ? AND estado IN ('SOLICITADO','CONFIRMADO','RECOGIDO')""",
            (conf_no,)).fetchone()["n"]
        if ya >= 10:
            raise HTTPException(
                status_code=429,
                detail=("Ya hay varios pedidos abiertos para esta habitación. "
                        "Habla con recepción para agregar otro."))

        # Con el nombre en inglés, que es el que va a ver el huésped en su pedido, y el
        # precio del catálogo — nunca el que venga en la petición: esta página es pública.
        prendas = {p["codigo"]: {"nombre": p["nombre_en"] or p["nombre"],
                                 "precio_centavos": p["precio_centavos"]}
                   for p in _prendas_hk(conn)}
        items, problema = _hk.limpiar_items(payload.get("items"), prendas)
        if problema:
            raise HTTPException(status_code=400, detail=problema)

        datos = {
            "conf_no": conf_no,
            "room_no": reserva["room_no"],
            "nombre_huesped": reserva["nombre_principal"],
            "fecha": fecha,
            "hora": payload.get("hora"),
            "nota_huesped": payload.get("nota"),
            "estado": "SOLICITADO",
        }
        pedido_id = _crear_pedido_hk(conn, datos, items, origen="HUESPED")
        respuesta = _datos_publicos_hk(conn, reserva)
    finally:
        conn.close()

    # Aviso al celular de recepción y de housekeeping. Va después de guardar: si el aviso
    # falla, el pedido ya está anotado.
    try:
        import notificaciones as notif
        notif.aviso_pedido_housekeeping(
            {"room_no": reserva["room_no"], "fecha": fecha,
             "hora": _hk.normalizar_hora(payload.get("hora")),
             "resumen": _hk.resumen_items(items),
             "total": _hk.total_prendas(items)})
    except Exception as e:
        print(f"[avisos] no se pudo avisar del pedido de lavandería: "
              f"{type(e).__name__}: {e}")

    return {"status": "ok", "id": pedido_id, **respuesta}


# ---------------------------------------------------------------------------
# El enlace ÚNICO de lavandería
# ---------------------------------------------------------------------------
# Uno solo para todo el hotel, en vez de uno por reserva. Con este, el formulario sí le
# pregunta el nombre y la habitación al huésped. Ver housekeeping.token_general().

@app.get("/api/housekeeping/general/{token}")
def hk_general_datos(token: str):
    """Lo que necesita la página cuando no sabe quién la abrió.

    NO devuelve reservas ni pedidos de nadie: el enlace es uno solo y lo tiene todo el
    mundo, así que aquí no puede viajar el dato de ningún huésped. Solo el catálogo de
    prendas, las horas y la configuración.
    """
    if not _hk.token_general_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    conn = get_connection()
    try:
        cfg = _hk.cargar_config()
        return {
            "general": True,
            "prendas": [{"codigo": p["codigo"],
                         "nombre": p["nombre_en"] or p["nombre"],
                         "precio_centavos": p["precio_centavos"],
                         "precio": p["precio"]}
                        for p in _prendas_hk(conn)],
            "moneda": _hk.MONEDA,
            "config": {k: v for k, v in cfg.items() if k != "token_general"},
            "horas": _hk.horas_de_recoleccion(cfg),
        }
    finally:
        conn.close()


@app.post("/api/housekeeping/general/{token}/comprobar")
async def hk_general_comprobar(token: str, payload: dict):
    """¿Reconocemos esa habitación? Se contesta SIN decir quién está en ella.

    Sirve para que el huésped se dé cuenta en el momento de que escribió mal el número,
    que es el error que este enlace reintrodujo al no saber ya quién lo abre.

    NO devuelve el nombre a propósito. Este enlace lo tiene todo el hotel: si la página
    contestara «habitación 12 → Ana Mora», cualquiera probaría del 01 al 30 y tendría la
    lista completa de quién duerme en cada cuarto. Eso es justo lo que un hotel no puede
    dejar circular. La orden SÍ se guarda con el nombre real de la reserva; lo que no
    viaja de vuelta al navegador es el nombre.
    """
    if not _hk.token_general_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    room_no = (payload.get("room_no") or "").strip()[:10]
    if not room_no:
        return {"reconocida": False}
    conn = get_connection()
    try:
        reserva, _ = _hk.buscar_reserva(conn, payload.get("nombre"), room_no)
    finally:
        conn.close()
    return {"reconocida": bool(reserva)}


@app.post("/api/housekeeping/general/{token}")
async def hk_general_pedir(token: str, payload: dict):
    """El huésped manda su ropa desde el enlace único, diciendo quién es.

    Si lo que escribió coincide con una reserva en casa, el pedido queda ligado a ella.
    Si NO coincide, el pedido entra igual con el nombre y la habitación tal como los
    escribió, marcado en la nota de operación. Rechazarlo sería repetir el fallo del
    formulario de Google: quien ponía 23 en vez de 32 no recibía su ropa y nadie se
    enteraba. Aquí housekeeping ve el pedido y lo resuelve.
    """
    if not _hk.token_general_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")

    nombre = (payload.get("nombre") or "").strip()[:80]
    room_no = (payload.get("room_no") or "").strip()[:10]
    if not room_no:
        raise HTTPException(status_code=400, detail="Falta tu número de habitación.")
    fecha = (payload.get("fecha") or "").strip()
    if not fecha:
        raise HTTPException(status_code=400, detail="Falta el día de la recolección.")

    conn = get_connection()
    try:
        reserva, motivo = _hk.buscar_reserva(conn, nombre, room_no, fecha)

        # La habitación es la llave. Si se reconoce, el nombre lo pone el PMS y no lo
        # que haya escrito el huésped: así la orden queda bajo el nombre con el que la
        # reserva existe en el sistema, que es como housekeeping y recepción la buscan.
        # El nombre solo hace falta cuando NO se reconoce la habitación — ahí es lo
        # único que queda para saber de quién es la ropa.
        if not reserva and not nombre:
            raise HTTPException(
                status_code=400,
                detail=("No reconocemos esa habitación. Revisa el número, o escribe "
                        "tu nombre para que housekeeping pueda ubicarte."))

        # El tope de pedidos abiertos. Con reserva se cuenta por reserva, como siempre;
        # sin ella, por habitación — el enlace es público y sin tope una sola persona
        # podría llenar la lista de housekeeping.
        if reserva:
            ya = conn.execute(
                """SELECT COUNT(*) n FROM hk_pedido WHERE conf_no = ?
                   AND estado IN ('SOLICITADO','CONFIRMADO','RECOGIDO')""",
                (reserva["conf_no"],)).fetchone()["n"]
        else:
            ya = conn.execute(
                """SELECT COUNT(*) n FROM hk_pedido WHERE room_no = ?
                   AND estado IN ('SOLICITADO','CONFIRMADO','RECOGIDO')""",
                (room_no,)).fetchone()["n"]
        if ya >= 10:
            raise HTTPException(
                status_code=429,
                detail=("Ya hay varios pedidos abiertos para esta habitación. "
                        "Habla con recepción para agregar otro."))

        prendas = {p["codigo"]: {"nombre": p["nombre_en"] or p["nombre"],
                                 "precio_centavos": p["precio_centavos"]}
                   for p in _prendas_hk(conn)}
        items, problema = _hk.limpiar_items(payload.get("items"), prendas)
        if problema:
            raise HTTPException(status_code=400, detail=problema)

        nota_op = None
        if not reserva:
            nota_op = f"Escrito por el huésped desde el enlace general — {motivo}."
        elif motivo:
            nota_op = f"Enlace general — {motivo}."

        datos = {
            "conf_no": reserva["conf_no"] if reserva else None,
            # La habitación de la RESERVA cuando se encontró: si el huésped se cambió de
            # cuarto, housekeeping tiene que ir a donde está ahora, no a donde él cree.
            "room_no": (reserva["room_no"] if reserva else room_no),
            "nombre_huesped": (reserva["nombre_principal"] if reserva else nombre),
            "fecha": fecha,
            "hora": payload.get("hora"),
            "nota_huesped": payload.get("nota"),
            "nota_operacion": nota_op,
            "estado": "SOLICITADO",
        }
        pedido_id = _crear_pedido_hk(conn, datos, items, origen="HUESPED")
        room_final = datos["room_no"]
    finally:
        conn.close()

    try:
        import notificaciones as notif
        notif.aviso_pedido_housekeeping(
            {"room_no": room_final, "fecha": fecha,
             "hora": _hk.normalizar_hora(payload.get("hora")),
             "resumen": _hk.resumen_items(items),
             "total": _hk.total_prendas(items)})
    except Exception as e:
        print(f"[avisos] no se pudo avisar del pedido de lavandería: "
              f"{type(e).__name__}: {e}")

    return {"status": "ok", "id": pedido_id, "reconocida": bool(reserva)}


@app.get("/housekeeping", response_class=HTMLResponse)
@app.get("/housekeeping/", response_class=HTMLResponse)
def pagina_hk_general_sin_codigo():
    """Sin el código no se abre, pero se explica en vez de dar un 404 pelado."""
    raise HTTPException(
        status_code=404,
        detail="Falta el código del enlace. Pídele a recepción el enlace de lavandería.")


@app.get("/housekeeping/general/{token}", response_class=HTMLResponse)
def pagina_hk_general(token: str, idioma: str = None):
    """La página de lavandería del enlace único."""
    if not _hk.token_general_valido(token):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    import hk_pagina
    return HTMLResponse(hk_pagina.html(None, token, idioma, general=True))


@app.post("/api/housekeeping/enlace-general/rehacer")
def hk_rehacer_enlace_general(user: dict = Depends(exige("housekeeping", escribir=True))):
    """Cambia el enlace general. El anterior deja de abrir — que es el punto: sirve
    para cuando el enlace se filtró fuera del hotel."""
    return {"status": "ok", "token": _hk.rehacer_token_general()}


@app.post("/api/housekeeping/enlace-general/restaurar")
def hk_restaurar_enlace_general(payload: dict,
                                user: dict = Depends(exige("housekeeping",
                                                           escribir=True))):
    """Vuelve a poner en servicio un enlace que YA se había mandado.

    Hace falta porque el código se puede perder del lado del servidor, y pasó: el
    archivo de configuración quedó ilegible tras un despliegue y el enlace empezó a
    contestar «Enlace no válido». Generar otro no alcanza — hay QR impresos y pegados en
    los cuartos, y mensajes mandados a huéspedes que están en casa—, así que lo que hace
    falta es poder devolver el de antes.

    Se pega el enlace entero, que es lo que recepción tiene a mano: el mensaje de
    WhatsApp que sí abría.
    """
    try:
        codigo = _hk.poner_token_general((payload or {}).get("enlace"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "ok", "token": codigo}


@app.get("/housekeeping/{conf_no}/{token}", response_class=HTMLResponse)
def pagina_hk_huesped(conf_no: str, token: str, idioma: str = None):
    """La página que abre el huésped con su enlace de lavandería."""
    conn = get_connection()
    try:
        reserva = _hk.reserva_de_token(conn, conf_no, token)
        if not reserva:
            raise HTTPException(status_code=404, detail="Enlace no válido")
        if not idioma:
            idioma = _idioma_del_itinerario(conn, conf_no)
    finally:
        conn.close()
    import hk_pagina
    return HTMLResponse(hk_pagina.html(conf_no, token, idioma))


from fastapi.responses import Response
import exports


TIPOS_DE_EXPORTACION = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pdf": "application/pdf",
    "png": "image/png",
}


def export_response(buf, filename, formato, adjunto=True, cabeceras=None):
    """La descarga. `adjunto=False` la sirve para MIRARLA en vez de bajarla.

    La diferencia es `Content-Disposition`: con «attachment» el navegador la guarda, y
    una imagen que se quiere enseñar dentro de la pantalla tiene que llegar «inline».

    `cabeceras` son las que añade quien llama: la hoja de un periodo manda cuántas
    páginas tiene, para que la pantalla sepa si hay que ofrecer la siguiente.
    """
    todas = {"Content-Disposition":
             f'{"attachment" if adjunto else "inline"}; filename="{filename}.{formato}"'}
    todas.update(cabeceras or {})
    return Response(
        content=buf.getvalue(),
        media_type=TIPOS_DE_EXPORTACION.get(formato, "application/pdf"),
        headers=todas,
    )


def _rango_de_informe(fecha=None, desde=None, hasta=None):
    """El periodo del informe. Un día suelto es un rango de un día.

    Sin nada, el mes en curso: es lo que se quiere ver al abrir, y un informe necesita
    un periodo —antes estos botones aceptaban «todas», que en un informe no significa
    nada porque no hay contra qué comparar.
    """
    if fecha:
        return fecha, fecha
    if desde and hasta:
        return desde, hasta
    hoy = reloj.hoy()
    import calendar as _cal
    return (desde or hoy.replace(day=1).isoformat(),
            hasta or hoy.replace(day=_cal.monthrange(hoy.year, hoy.month)[1]).isoformat())


def _informe(area, nombre, fecha=None, desde=None, hasta=None, formato="xlsx"):
    """El informe de un área. UNA definición por área, en informes_areas.py.

    Todos los botones pasan por aquí, que es lo que hace que el informe de Restaurantes
    se lea igual que el de Analítica y que el PDF y el Excel no puedan decir cosas
    distintas: salen de la misma definición.
    """
    import informes_areas
    d0, d1 = _rango_de_informe(fecha, desde, hasta)
    conn = get_connection()
    try:
        buf = informes_areas.construir(area, conn, d0, d1, formato)
    finally:
        conn.close()
    return export_response(buf, f"{nombre}-{d0}_{d1}", formato)


@app.get("/api/export/reservas")
def export_reservas(desde: str = None, hasta: str = None, formato: str = "xlsx",
                    user: dict = Depends(exige("reservas"))):
    return _informe("reservas", "reservations", desde=desde, hasta=hasta, formato=formato)


@app.get("/api/export/agenda")
def export_agenda(fecha: str = None, desde: str = None, hasta: str = None,
                  formato: str = "xlsx", user: dict = Depends(exige("agenda"))):
    return _informe("agenda", "tour-agenda", fecha, desde, hasta, formato)


@app.get("/api/export/transporte")
def export_transporte(fecha: str = None, desde: str = None, hasta: str = None,
                      formato: str = "xlsx", user: dict = Depends(exige("transporte"))):
    return _informe("transporte", "arrivals-departures", fecha, desde, hasta, formato)


@app.get("/api/export/entradas-sinac")
def export_entradas(desde: str = None, hasta: str = None, formato: str = "xlsx",
                    user: dict = Depends(exige("sinac"))):
    return _informe("sinac", "park-entries", desde=desde, hasta=hasta, formato=formato)


@app.get("/api/export/resumen-operacion")
def export_resumen(fecha: str = None, desde: str = None, hasta: str = None,
                   formato: str = "xlsx", pagina: int = 1, habs: str = None,
                   user: dict = Depends(exige("resumen"))):
    """La hoja del día, con el formato que el lodge ya manda al staff.

    No es el informe analítico de las demás áreas: esto se imprime o se fotografía y se
    manda al grupo, así que imita el Excel que el lodge lleva meses armando a mano. El
    PDF sale apaisado y de una hoja por eso mismo.

    Los datos son los MISMOS que ve la pantalla de Resumen —se piden a la misma
    función— para que el pantallazo que circula no pueda decir un número distinto del
    que se ve al abrir la app.

    TRES FORMATOS, UN SOLO DOCUMENTO. El PDF es el que se imprime; el Excel, el que se
    toca; y el PNG es ese mismo PDF rasterizado, porque ANDROID NO DIBUJA UN PDF DENTRO
    DE UN MARCO —en la tablet del lodge la vista previa salía como un recuadro gris con
    un botón «Abrir»—. La imagen no es otro dibujo: es el PDF fotografiado, así que no
    puede decir algo distinto de lo que se imprime. `pagina` solo sirve para el PNG de un
    periodo, que ocupa varias; la respuesta dice cuántas hay en la cabecera X-Paginas.

    `habs` deja solo las habitaciones pedidas («20-30», «21, 2»). Lo pidió el lodge para
    la vista previa. Se recorta el resumen ANTES de armar la hoja, así que los totales de
    arriba son los de esas habitaciones; y el papel dice que está recortado, para que
    nadie lo tome por la hoja entera. Ver filtro_habitaciones.py.
    """
    import hoja_dia
    import filtro_habitaciones as _fh
    try:
        filtro = _fh.leer(habs)
    except _fh.FiltroInvalido as e:
        raise HTTPException(status_code=400, detail=f"Filtro de habitaciones: {e}.")
    sufijo = f"-{_fh.para_archivo(filtro)}" if filtro else ""

    def resumen_de(f):
        return _fh.recortar_resumen(_datos_del_resumen(f), filtro)

    # EL RANGO ES LA MISMA HOJA, con una columna de fecha delante y las páginas que haga
    # falta. Lo pidió el lodge en dos pasos: «que aplique este mismo formato al rango de
    # fechas» y, al decirle que no cabría en una página, «no importa que no quede en una
    # sola página si es por rango, para que se vea a manera de resumen siguiendo el
    # formato». Lleva solo entradas y salidas, que es lo que lo hace un resumen.
    if desde and hasta:
        fechas = _dias_entre(desde, hasta)
        conn = get_connection()
        try:
            dias = [hoja_dia.definicion(conn, f, resumen_de(f)) for f in fechas]
        finally:
            conn.close()
        d = hoja_dia.definicion_rango(dias)
        d["filtro"] = _fh.describir(filtro)
        nombre = f"operacion-{fechas[0]}_a_{fechas[-1]}{sufijo}"
        if formato == "png":
            return _hoja_en_imagen(hoja_dia.pdf_rango(d), nombre, pagina)
        buf = hoja_dia.excel_rango(d) if formato == "xlsx" else hoja_dia.pdf_rango(d)
        return export_response(buf, nombre, formato)

    if not fecha:
        raise HTTPException(status_code=400,
                            detail="Falta la fecha, o el rango (desde y hasta)")
    conn = get_connection()
    try:
        d = hoja_dia.definicion(conn, fecha, resumen_de(fecha))
    finally:
        conn.close()
    d["filtro"] = _fh.describir(filtro)
    nombre = f"operacion-{fecha}{sufijo}"
    if formato == "png":
        return _hoja_en_imagen(hoja_dia.pdf(d), nombre, pagina)
    buf = hoja_dia.excel(d) if formato == "xlsx" else hoja_dia.pdf(d)
    return export_response(buf, nombre, formato)


def _hoja_en_imagen(pdf, nombre, pagina):
    """El PDF de la hoja, rasterizado, servido para MIRARLO dentro de la pantalla.

    Va «inline» y no como descarga: lo que se quiere es que se dibuje en el visor, que
    es justo lo que un PDF no hace en Android. Y lleva el total de páginas, porque una
    hoja de periodo ocupa varias y quien la mira tiene que poder pasarlas —y, al
    imprimir, llevárselas todas.
    """
    import exports

    imagen, total = exports.pagina_en_imagen(pdf, pagina)
    n = min(max(int(pagina or 1), 1), total)
    sufijo = f"-p{n}" if total > 1 else ""
    return export_response(imagen, nombre + sufijo, "png", adjunto=False,
                           cabeceras={"X-Paginas": str(total),
                                      "Access-Control-Expose-Headers": "X-Paginas"})


@app.get("/api/export/alergias-cocina")
def export_alergias_cocina(fecha: str, formato: str = "png",
                           user: dict = Depends(exige("restaurantes"))):
    """La tarjeta de alergias y preferencias que se le manda al grupo de cocina.

    Es un formato aparte del informe de restaurantes a propósito: lo pidió el lodge con
    el dibujo que ya usa, y lo que se reparte por WhatsApp tiene que verse como lo que
    la gente de cocina lleva meses leyendo.

    SALE COMO IMAGEN, no como PDF. Android no dibuja un PDF dentro de un marco: en vez de
    la tarjeta enseña un recuadro gris con el nombre del archivo y un botón «Abrir», que
    es justo lo que el lodge reportó. Una imagen la dibuja cualquier teléfono sin
    descargar nada — y además es lo que se acaba reenviando por WhatsApp.
    """
    import hoja_alergias
    conn = get_connection()
    try:
        d = hoja_alergias.definicion(conn, fecha)
    finally:
        conn.close()
    if formato == "pdf":
        return export_response(hoja_alergias.pdf(d), f"alergias-{fecha}", "pdf")
    return export_response(hoja_alergias.imagen(d), f"alergias-{fecha}", "png",
                           adjunto=False)


# ---------------------------------------------------------------------------
# El «Resumen briefing»: la ficha del día para el grupo del staff. Ver briefing.py.
# ---------------------------------------------------------------------------

def _definicion_briefing(fecha):
    import briefing
    try:
        datetime.date.fromisoformat(str(fecha))
    except ValueError:
        raise HTTPException(status_code=400, detail="La fecha no se entiende")
    resumen = _datos_del_resumen(fecha)
    conn = get_connection()
    try:
        return briefing.definicion(conn, fecha, resumen)
    finally:
        conn.close()


@app.get("/api/briefing")
def briefing_leer(fecha: str, user: dict = Depends(exige("resumen"))):
    """Los datos de la ficha de un día: lo calculado y lo escrito a mano."""
    return _definicion_briefing(fecha)


@app.post("/api/briefing")
def briefing_guardar(payload: dict, user: dict = Depends(exige("resumen", escribir=True))):
    """Guarda el modo del desayuno y/o la nota de un día. Lo que no venga, no se toca."""
    import briefing
    fecha = str(payload.get("fecha") or "")
    conn = get_connection()
    try:
        briefing.guardar(conn, fecha, desayuno=payload.get("desayuno"),
                         nota=payload.get("nota"),
                         usuario=user.get("usuario") or user.get("username"))
    except briefing.BriefingInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()
    return _definicion_briefing(fecha)


@app.get("/api/export/briefing")
def export_briefing(fecha: str, formato: str = "png",
                    user: dict = Depends(exige("resumen"))):
    """La ficha como imagen (para mirarla y reenviarla) o en PDF."""
    import briefing
    d = _definicion_briefing(fecha)
    if formato == "pdf":
        return export_response(briefing.pdf(d), f"briefing-{fecha}", "pdf")
    return export_response(briefing.imagen(d), f"briefing-{fecha}", "png", adjunto=False)


@app.get("/api/export/restaurantes")
def export_restaurantes(fecha: str = None, desde: str = None, hasta: str = None,
                        formato: str = "xlsx",
                        user: dict = Depends(exige("restaurantes"))):
    return _informe("restaurantes", "restaurants", fecha, desde, hasta, formato)


@app.get("/api/export/analitica")
def export_analitica(desde: str = None, hasta: str = None, formato: str = "xlsx",
                     user: dict = Depends(exige("analitica"))):
    """El informe de operación del periodo.

    Sirve cualquier rango: un día, un mes o lo que se pida. El informe se adapta solo
    —con qué se compara y cómo grafica la tendencia— pero el formato es el mismo, que es
    justamente lo que hace que se pueda leer uno al lado del otro.
    """
    return _informe("analitica", "operations-report", desde=desde, hasta=hasta,
                    formato=formato)


@app.post("/api/reservas/{conf_no}/transporte")
def confirmar_transporte(conf_no: str, tipo: str, punto: str,
                         user: dict = Depends(exige("transporte", escribir=True))):
    """Recepción fija por dónde entra o sale esta reserva.

    NO ES SOLO PARA LAS PENDIENTES. También corrige un punto que ya venía puesto, que es
    lo que faltaba: el lodge sabe cosas que la reserva no dice —el huésped avisó que
    viene por tierra, cambió de vuelo— y antes no había dónde cambiarlo. Lo reportaron
    con la hab 13: entraba por Sierpe y el sistema decía Drake.

    Lo que se fija aquí QUEDA FIJO: se marca como puesto a mano y ninguna fuente lo
    vuelve a escribir (ver loader.PUNTOS_A_MANO). Sin esa marca la corrección duraba
    hasta el siguiente ciclo de Opera, media hora, y se deshacía sola.

    'punto' acepta «Sierpe», «Drake» y «automatico». El último suelta la marca y
    devuelve el mando a la reserva: la corrección no es una puerta de un solo sentido.
    """
    if tipo not in ("entrada", "salida"):
        raise HTTPException(status_code=400, detail="El tipo es «entrada» o «salida».")
    if punto not in ("Sierpe", "Drake", "automatico"):
        raise HTTPException(
            status_code=400,
            detail="El punto es «Sierpe», «Drake» o «automatico» para volver a lo que diga la reserva.")

    conn = get_connection()
    existe = conn.execute(
        f"""SELECT punto_{tipo}_sin_confirmar AS pendiente FROM reserva
            WHERE conf_no = ?""", (conf_no,)).fetchone()
    if not existe:
        conn.close()
        raise HTTPException(status_code=404, detail="No existe esa reserva")

    # ¿LA HORA ESCRITA ES LA DEL BOTE? Lo es cuando el punto venía PENDIENTE, o sea
    # cuando la reserva no decía «Sierpe» ni «Drake» sino el nombre de otro lodge o de
    # una playa —«Aguila de Osa 10 am», «playa Agujitas»—: eso es una recogida acordada
    # con otro operador a una hora concreta, no alguien que va a tomar un avión. Con el
    # punto ya reconocido no se marca nada: ahí la hora es la del vuelo y las reglas de
    # siempre (horario fijo por Sierpe, dos horas antes por Drake) son las correctas.
    # Ver traslados.hora_de_traslado y el comentario de la columna en schema.sql.
    era_una_recogida = bool((dict(existe).get("pendiente") or "").strip())

    if punto == "automatico":
        # Se suelta la marca y se deja el valor como está: el siguiente ciclo de Opera
        # lo reescribirá con lo que diga la reserva. Borrarlo aquí dejaría la pantalla
        # en blanco durante media hora.
        conn.execute(
            f"""UPDATE reserva SET punto_{tipo}_a_mano = 0, hora_{tipo}_fija = 0
                WHERE conf_no = ?""", (conf_no,))
    else:
        conn.execute(
            f"""UPDATE reserva SET punto_{tipo} = ?, punto_{tipo}_sin_confirmar = NULL,
                                   punto_{tipo}_a_mano = 1, hora_{tipo}_fija = ?
                WHERE conf_no = ?""", (punto, 1 if era_una_recogida else 0, conf_no))

    # El aviso de ESTA reserva y de ESTE lado. Antes el filtro era solo «%de {tipo} de%»,
    # así que confirmar una habitación cerraba de golpe el aviso de todas las demás:
    # recepción dejaba de ver puntos que seguían sin confirmar, y nadie podía notarlo.
    conn.execute(
        "UPDATE alerta SET resuelto = 1 WHERE tipo = 'TRANSPORTE_SIN_CONFIRMAR' "
        "AND resuelto = 0 AND referencia_texto = ? AND mensaje LIKE ?",
        (str(conf_no), f"%punto de {tipo} de%"))
    conn.commit()
    # EL ITINERARIO DEL HUÉSPED DICE POR DÓNDE LLEGA Y POR DÓNDE SALE, así que cambiar
    # el punto y no rehacerlo deja dos papeles diciendo cosas distintas: Transporte
    # manda el bote a un sitio y el huésped tiene en la mano otro. Es lo que se vio en
    # la hab 13 —el itinerario decía Sierpe y la pantalla Drake— y no daba ningún error
    # porque el itinerario se guarda escrito y solo se rehace cuando la reserva cambia
    # en Opera, cosa que al tocar el punto desde aquí no pasa.
    itinerario = _reflejar_punto_en_itinerario(conn, conf_no, tipo)
    conn.commit()
    conn.close()
    return {"status": "ok", "itinerario": itinerario}


def _reflejar_punto_en_itinerario(conn, conf_no, tipo):
    """Pone al día el itinerario del huésped tras cambiarle el punto de embarque.

    Si nadie lo editó a mano se rehace entero y queda exacto. Si sí, NO se toca —ahí hay
    texto de una persona— pero se avisa en la pantalla de Itinerario: el día de llegada
    o de salida de ese itinerario quedó diciendo el punto viejo, y lo cambia quien lo
    escribió. Es la misma regla que ya se aplica al quitar un tour o una cita de spa.
    """
    conf_no = _est.ancla(conn, conf_no)   # un itinerario por estadía, no por reserva
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    if not fila:
        return "sin itinerario guardado"
    datos = itin.datos_de_reserva(conn, conf_no)
    if not datos:
        return "sin datos"
    if not dict(fila)["editado"]:
        filas, _ = itin.construir_itinerario(datos)
        _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], filas, editado=0)
        return "regenerado"
    dia = "llegada" if tipo == "entrada" else "salida"
    conn.execute(
        "UPDATE itinerario SET aviso_cambios = ? WHERE conf_no = ?",
        (f"Cambió el punto de {tipo}, pero el itinerario fue editado a mano y no se "
         f"ajustó solo. Revisá el día de {dia} antes de enviarlo.", conf_no))
    return "requiere revisión manual"


@app.get("/api/transporte/pendientes")
def transporte_pendientes(fecha: str = None, desde: str = None, hasta: str = None,
                          user: dict = Depends(exige("transporte"))):
    """Los ingresos y salidas de los que no se sabe el punto, DEL PERIODO QUE SE MIRA.

    Antes no recibía fecha y devolvía las 56 de toda la base, debajo de una pantalla que
    sí estaba filtrada por día. El lodge lo reportó: eliges un día y abajo siguen las
    anteriores. Una lista de pendientes que mezcla el día de hoy con diciembre no se
    puede cerrar, y lo que no se puede cerrar se deja de mirar.

    Una fila pendiente puede serlo por la ENTRADA o por la SALIDA, y cada una tiene su
    propia fecha. Así que entra en el periodo si cualquiera de las dos cae dentro —y se
    mira la fecha que corresponde a lo que está pendiente, no las dos a ciegas.

    PENDIENTE ES NO TENER PUNTO, NO SOLO TENER UN TEXTO RARO. Esto miraba
    `punto_*_sin_confirmar`, que solo se llena cuando la reserva SÍ habla de la entrada
    o la salida pero sin nombrar Sierpe ni Drake. La reserva que no dice nada —porque la
    nota no llegó, o porque nadie la escribió— no tiene ese texto, así que no salía aquí
    ni en ninguna otra lista: el sistema no sabía por dónde viaja y no se lo decía a
    nadie. Lo reportó el lodge con una reserva que en Opera dice «Entrada: Sierpe» y en
    la hoja del día salía en DRAKE.

    Las dos cosas son lo mismo para quien tiene que mandar el bote: no se sabe. La única
    diferencia es qué se le puede enseñar al confirmar, y eso va en el texto.
    """
    conn = get_connection()
    cond, params = "", []
    # NO SE PIDE EL PUNTO DE UN VIAJE QUE NO EXISTE. El que pasa de la 6 a la 8 no entra
    # ni sale por ningún lado, así que preguntarle por dónde viaja es trabajo inventado
    # — y esta lista vale justamente porque se puede cerrar. Ver estadias.py.
    llega, sale = _est.llegada_real(), _est.salida_real()
    if fecha:
        cond = (f" AND ((punto_entrada IS NULL AND arr_date = ? AND {llega})"
                f"   OR (punto_salida IS NULL AND dep_date = ? AND {sale}))")
        params = [ddmmyy(fecha), ddmmyy(fecha)]
    elif desde and hasta:
        cond = (f" AND ((punto_entrada IS NULL AND {llega}"
                f"        AND {sql_fecha('arr_date')} BETWEEN ? AND ?)"
                f"   OR (punto_salida IS NULL AND {sale}"
                f"        AND {sql_fecha('dep_date')} BETWEEN ? AND ?))")
        params = [yymmdd(desde), yymmdd(hasta), yymmdd(desde), yymmdd(hasta)]
    rows = conn.execute(
        f"""SELECT conf_no, room_no, nombre_principal, arr_date, dep_date,
                   punto_entrada, punto_salida,
                   punto_entrada_sin_confirmar, punto_salida_sin_confirmar
            FROM reserva
            WHERE (punto_entrada IS NULL OR punto_salida IS NULL)
              AND res_status != 'CANCELADA'{cond}
            ORDER BY arr_date""", params
    ).fetchall()
    conn.close()

    # CADA LADO SE MARCA SOLO SI SU PROPIA FECHA CAE EN LO QUE SE ESTÁ MIRANDO. Sin esto,
    # quien llega hoy sin punto arrastraría también su salida de dentro de cuatro días a
    # la lista de hoy, y la lista volvería a ser imposible de cerrar — que es justo lo
    # que el lodge ya había reportado.
    def dentro(cuando):
        if not cuando:
            return False
        if fecha:
            return cuando == ddmmyy(fecha)
        if desde and hasta:
            # sql_fecha_py devuelve ISO; se compara contra el rango en ISO, que es como
            # se comparan las fechas en todo el resto del archivo.
            iso = sql_fecha_py(cuando)
            return bool(iso) and desde <= iso <= hasta
        return True

    # UN CAMBIO DE HABITACIÓN NO SE PUEDE CONFIRMAR, porque no hay bote que mandar. El
    # lodge escribe la mudanza en el mismo campo que el punto —«Salida: Se pasan el 24/11
    # a Agujas room rsv 597370448»— y esas filas llenaban esta lista de cosas que nadie
    # puede cerrar. Lo reportó: «estas notas no corresponden ahí». Ver
    # pdf_parser.es_un_cambio_de_habitacion.
    import pdf_parser as _pp

    salida = []
    for fila in rows:
        d = dict(fila)
        d["cambio_entrada"] = _pp.es_un_cambio_de_habitacion(
            d.get("punto_entrada_sin_confirmar"))
        d["cambio_salida"] = _pp.es_un_cambio_de_habitacion(
            d.get("punto_salida_sin_confirmar"))
        d["falta_entrada"] = (d["punto_entrada"] is None and dentro(d["arr_date"])
                              and not d["cambio_entrada"])
        d["falta_salida"] = (d["punto_salida"] is None and dentro(d["dep_date"])
                             and not d["cambio_salida"])
        if d["falta_entrada"] or d["falta_salida"]:
            salida.append(d)
    return salida


@app.get("/api/reservas/{conf_no}/detalle")
def detalle_reserva(conf_no: str, user: dict = Depends(exige("reservas"))):
    """Devuelve toda la información de una reserva: datos, huéspedes, tours,
    amenidades y notas — para mostrarla en un cuadro de detalle."""
    conn = get_connection()
    r = conn.execute(
        """SELECT r.*, g.confianza, g.confirmado_por_recepcion
           FROM reserva r LEFT JOIN grupo g ON g.id = r.grupo_id
           WHERE r.conf_no = ?""",
        (conf_no,),
    ).fetchone()
    if not r:
        conn.close()
        raise HTTPException(status_code=404, detail="Reserva no encontrada")

    huespedes = conn.execute(
        "SELECT nombre_completo, pasaporte, nacionalidad FROM huesped WHERE conf_no = ?", (conf_no,)
    ).fetchall()
    # Las alertas que el lodge escribió en Opera para ESTA reserva. Es donde tienen
    # sentido: se leen al abrir la reserva, que es cuando alguien va a atender a esa
    # persona. Ver alertas_opera.py.
    alertas_reserva = [dict(a)["mensaje"] for a in conn.execute(
        "SELECT mensaje FROM alerta WHERE tipo = 'ALERTA_OPERA' "
        "AND referencia_texto = ? AND resuelto = 0 ORDER BY id", (conf_no,))]
    # Y LOS AVISOS QUE EL PROPIO SISTEMA LEVANTÓ SOBRE ESTA RESERVA: el transporte sin
    # confirmar, la hora de vuelo que no se pudo leer, el cuarto doble, el régimen en
    # conflicto. Antes solo vivían en el dashboard, mezclados con los de todo el mundo, y
    # los que no caían en ningún día se quedaban ahí para siempre sin que nadie supiera
    # de quién eran. Aquí están donde se usan: en la ficha de la persona.
    avisos_del_sistema = [
        {"tipo": a["tipo"], "mensaje": a["mensaje"]}
        for a in _alertas.de_la_reserva(conn, conf_no)
        if a["tipo"] != "ALERTA_OPERA"]      # esos ya van arriba, con su explicación
    tours = conn.execute(
        """SELECT ta.fecha, ta.tour_codigo, ta.guia_nombre, ta.bote_nombre, ta.pax,
                  ta.es_privado, ta.capitan_nombre, ta.ayudante_nombre,
                  ta.conf_entrada_sinac, tc.horario_inicio, tc.horario_fin,
                  tc.requiere_bote
           FROM tour_asignado ta LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.conf_no = ? ORDER BY ta.fecha, tc.horario_inicio""",
        (conf_no,),
    ).fetchall()
    # 'id' y 'fecha' vienen para que el detalle de la reserva también pueda poner el día
    # de una amenidad, sin obligar a ir a la pantalla de Amenidades.
    amenidades = conn.execute(
        """SELECT id, amenidad, tarea, area_responsable, estado, fecha
           FROM amenidad_tarea WHERE conf_no = ? ORDER BY id""",
        (conf_no,),
    ).fetchall()
    # Reservas del mismo grupo (si aplica)
    grupo_reservas = []
    if r["grupo_id"]:
        grupo_reservas = conn.execute(
            "SELECT conf_no, room_no, nombre_principal FROM reserva WHERE grupo_id = ? AND conf_no != ?",
            (r["grupo_id"], conf_no),
        ).fetchall()
    conn.close()

    d = dict(r)
    d["huespedes"] = [dict(h) for h in huespedes]
    d["tours"] = [dict(t) for t in tours]
    d["amenidades"] = [dict(a) for a in amenidades]
    d["grupo_reservas"] = [dict(g) for g in grupo_reservas]
    d["alertas_opera"] = alertas_reserva
    d["avisos"] = avisos_del_sistema

    # LO VENDIDO QUE TODAVÍA NO ESTÁ REPARTIDO.
    #
    # El huésped compra tres tours y el itinerario coloca uno: los otros dos no estaban
    # en ninguna pantalla. La reserva 592199719 lo enseña entero — su nota dice
    # «CEBT+SIR+NW» en la cabecera y el itinerario solo tiene «19: SIR», con los días 18
    # y 20 en blanco.
    #
    # NO se les pone fecha. La del paquete de Opera es la de FACTURACIÓN —medido: en 15
    # reservas no coincidió NUNCA con la del itinerario— así que inventar una salida con
    # ella mandaría el bote el día equivocado. Lo que falta no es la fecha: es que se
    # vea que hay trabajo pendiente.
    vendidos = [x.strip() for x in str(d.get("tours_vendidos") or "").split(",")
                if x.strip()]
    ya_repartidos = {t["tour_codigo"] for t in d["tours"]}
    d["vendidos_sin_repartir"] = [v for v in vendidos if v not in ya_repartidos]
    return d


@app.post("/api/tours/agenda/{tour_id}/pax")
def cambiar_pax_tour(tour_id: int, pax: str = "",
                     user: dict = Depends(exige("agenda", escribir=True))):
    """Cuánta gente de la reserva va a ESTE tour. La regla vive en tours_pax.py."""
    conn = get_connection()
    try:
        try:
            res = tours_pax.cambiar_pax(conn, tour_id, pax)
        except tours_pax.PaxInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        if res is None:
            raise HTTPException(status_code=404, detail="Ese tour ya no existe")
        conn.commit()
    finally:
        conn.close()

    res["alertas"] = validar_tour_asignado(tour_id)
    res["status"] = "ok"
    _publicar_en_segundo_plano()
    return res


@app.post("/api/tours/agenda/{tour_id}/grupo")
def cambiar_grupo_operativo(tour_id: int, grupo: str, user: dict = Depends(exige("agenda", escribir=True))):
    """Mueve un tour a otro grupo operativo (A, B, C...). Sirve para dividir un tour
    grande en grupos separados, cada uno con su propio guía y bote."""
    grupo = (grupo or "A").strip().upper()
    if not grupo or len(grupo) > 2:
        raise HTTPException(status_code=400, detail="Grupo inválido (usa A, B, C...)")
    conn = get_connection()
    ta = conn.execute("SELECT * FROM tour_asignado WHERE id = ?", (tour_id,)).fetchone()
    if not ta:
        conn.close()
        raise HTTPException(status_code=404, detail="Tour no encontrado")
    # Al mover a otro grupo se limpia el guía (cada grupo lleva el suyo), pero se
    # CONSERVA el bote: dos grupos con guías distintos pueden viajar en el mismo bote.
    # Si se necesita un bote aparte, se cambia manualmente desde la agenda.
    conn.execute(
        "UPDATE tour_asignado SET grupo_operativo = ?, guia_nombre = NULL WHERE id = ?",
        (grupo, tour_id),
    )
    # Resolver alertas previas de este tour/fecha, ya que la división cambia el escenario
    conn.execute(
        "UPDATE alerta SET resuelto = 1 WHERE referencia_id = ? AND tipo IN ('CAPACIDAD_GUIA','CAPACIDAD_BOTE')",
        (tour_id,),
    )
    conn.commit()
    conn.close()
    alertas = validar_tour_asignado(tour_id)
    return {"status": "ok", "grupo": grupo, "alertas": alertas}


# ---------------------------------------------------------------------------
# Traslados: quién lleva y quién trae
# ---------------------------------------------------------------------------
# Las corridas se DERIVAN de las reservas y solo se guarda la asignación. Ver
# traslados.py, que explica por qué la hora es parte de la identidad de la corrida.

@app.get("/api/traslados")
def traslados_listar(fecha: str = None, desde: str = None, hasta: str = None,
                     user: dict = Depends(exige("agenda", "transporte"))):
    """Los viajes de bote que hay que cubrir, con su guía y su bote.

    Se lee con permiso de Agenda o de Transporte: es el mismo dato visto desde los dos
    lados —quien asigna y quien coordina el día del movimiento—.
    """
    import traslados as _tras
    if fecha:
        desde = hasta = fecha
    if not desde or not hasta:
        hoy = reloj.hoy()
        desde = desde or hoy.isoformat()
        hasta = hasta or (hoy + datetime.timedelta(days=7)).isoformat()

    conn = get_connection()
    try:
        lista = _tras.corridas(conn, desde, hasta)
        # Las salidas de tour que llevan bote. Van en la misma respuesta porque son la
        # otra mitad de lo que se mueve en bote ese día, y porque los tres catálogos de
        # abajo —guías, botes, capitanes— les sirven igual.
        tours = _tras.salidas_de_tour(conn, desde, hasta)
        guias = [dict(r) for r in conn.execute(
            "SELECT nombre, es_externo FROM guia WHERE activo = 1 ORDER BY nombre")]
        botes = [dict(r) for r in conn.execute(
            "SELECT nombre, capacidad_max, gestionado_por_hotel FROM bote "
            "WHERE activo = 1 ORDER BY nombre")]
        # Una sola lista para los dos selectores: el capitán y el ayudante salen del
        # mismo catálogo. Ver el comentario de la tabla en schema.sql.
        capitanes = [dict(r) for r in conn.execute(
            "SELECT nombre FROM capitan WHERE activo = 1 ORDER BY nombre")]
        # Quién hace el trecho de tierra de Drake. Va en la MISMA respuesta que lo demás
        # porque se asigna sobre las mismas corridas: pedirlo aparte sería una segunda
        # llamada para pintar una columna de la misma tabla.
        terrestres = _tras.catalogo_terrestre(conn)
    finally:
        conn.close()

    return {
        "desde": desde, "hasta": hasta,
        "corridas": lista,
        "tours": tours,
        "resumen": _tras.resumen(lista),
        "conflictos": _tras.conflictos(lista),
        "guias": guias,
        "botes": botes,
        "capitanes": capitanes,
        "terrestres": terrestres,
    }


@app.post("/api/traslados/asignar")
async def traslados_asignar(payload: dict,
                            user: dict = Depends(exige("agenda", "transporte",
                                                       escribir=True))):
    """Pone el guía, el bote, el capitán y el ayudante de una corrida.

    La corrida se identifica por fecha + tipo + punto + hora, no por un id: no existe
    como fila hasta que alguien le asigna algo, porque sale de las reservas. Así no hay
    que crearla antes de poder usarla, ni limpiarla si el vuelo se mueve.

    Vale el permiso de Agenda O el de Transporte: desde que el lodge partió la pantalla,
    el guía se elige en la Agenda y el bote, el capitán y el ayudante en Transporte, así
    que exigir solo 'agenda' le habría cerrado la puerta a quien coordina el movimiento.
    """
    import traslados as _tras
    conn = get_connection()
    try:
        ok, problema = _tras.asignar(
            conn,
            (payload.get("fecha") or "").strip(),
            payload.get("tipo"),
            payload.get("punto"),
            payload.get("hora"),
            guia=payload.get("guia"),
            bote=payload.get("bote"),
            capitan=payload.get("capitan"),
            ayudante=payload.get("ayudante"),
            nota=payload.get("nota"),
            terrestre=payload.get("terrestre"))
        if problema:
            raise HTTPException(status_code=400, detail=problema)
        fecha = (payload.get("fecha") or "").strip()
        lista = _tras.corridas(conn, fecha, fecha)
    finally:
        conn.close()

    avisos = _tras.conflictos(lista)
    for c in lista:
        if c["aviso_capacidad"]:
            avisos.append(c["aviso_capacidad"])
    return {"status": "ok", "alertas": avisos}


@app.post("/api/traslados/tour")
async def traslados_asignar_tour(payload: dict,
                                 user: dict = Depends(exige("transporte",
                                                            escribir=True))):
    """Pone el bote, el capitán y el ayudante de una salida de tour.

    La salida se identifica por fecha + tour + grupo, y se escribe al grupo ENTERO: el
    grupo es lo que sube al mismo bote. El guía no se toca aquí —se elige en la Agenda—,
    así que ningún dato tiene dos pantallas donde escribirse.
    """
    import traslados as _tras
    fecha = (payload.get("fecha") or "").strip()
    codigo = (payload.get("tour_codigo") or "").strip()
    grupo = (payload.get("grupo") or "A").strip() or "A"
    privado = 1 if payload.get("privado") else 0
    # Una salida privada va sola, así que se identifica además por SU reserva.
    conf_no = (payload.get("conf_no") or "").strip() or None
    conn = get_connection()
    try:
        cuantas, problema = _tras.asignar_tour(
            conn, fecha, codigo, grupo,
            bote=payload.get("bote"),
            capitan=payload.get("capitan"),
            ayudante=payload.get("ayudante"),
            privado=privado, conf_no=conf_no)
        if problema:
            raise HTTPException(status_code=400, detail=problema)
        # El id de una fila cualquiera del grupo, para pasar por la validación de
        # capacidad que ya existe: cuenta el pax de todo el tour, no el de esa fila.
        cond = ""
        extra = ()
        if privado and conf_no:
            cond, extra = " AND conf_no = ?", (conf_no,)
        una = conn.execute(
            f"""SELECT id FROM tour_asignado
                WHERE fecha = ? AND tour_codigo = ? AND COALESCE(grupo_operativo,'A') = ?
                  AND COALESCE(es_privado,0) = ?{cond}
                LIMIT 1""", (fecha, codigo, grupo, privado, *extra)).fetchone()
    finally:
        conn.close()

    alertas = validar_tour_asignado(una["id"]) if una else []
    for cf in detectar_conflictos_asignacion(fecha):
        if cf["mensaje"] not in alertas:
            alertas.append(cf["mensaje"])
    return {"status": "ok", "reservas": cuantas, "alertas": alertas}


@app.get("/api/tours/grupos-disponibles")
def grupos_disponibles(fecha: str, tour_codigo: str, user: dict = Depends(exige("agenda"))):
    """Devuelve los grupos operativos ya usados para un tour en una fecha, con su
    pax total, guía y bote — para mostrar el panorama al dividir."""
    conn = get_connection()
    rows = conn.execute(
        """SELECT grupo_operativo, SUM(pax) pax_total,
                  GROUP_CONCAT(DISTINCT guia_nombre) guias,
                  GROUP_CONCAT(DISTINCT bote_nombre) botes
           FROM tour_asignado WHERE fecha = ? AND tour_codigo = ?
           GROUP BY grupo_operativo ORDER BY grupo_operativo""",
        (fecha, tour_codigo),
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _noches_de_estadia(reserva):
    """Las noches en que el huésped está en el hotel, en ISO.

    Sirve para dos cosas: acotar el selector de fecha en la pantalla, y comprobar que
    nadie le ponga a una amenidad una fecha en la que el huésped no está — que es el
    error fácil de cometer y el que hace que la tarea no le aparezca a nadie.

    Se incluye el día de llegada y el de salida. La cena privada solo tiene sentido en
    una noche que duerme aquí, pero el desayuno del día de salida y la canasta del día
    de llegada también son tareas, así que el rango va de punta a punta.
    """
    llegada = sql_fecha_py(reserva["arr_date"]) if reserva["arr_date"] else ""
    salida = sql_fecha_py(reserva["dep_date"]) if reserva["dep_date"] else ""
    return llegada, (salida or llegada)


# LA ESTADÍA PARTIDA Y LOS TOURS. Opera manda a veces UNA estadía en DOS reservas: la
# noche adicional pegada por delante del paquete, o un cambio de habitación. El
# itinerario ya las junta (estadias.py), así que el huésped lee su estadía entera; pero
# agregar o mover un tour miraba solo la reserva abierta, y recepción no podía ponerle un
# tour el 1 de enero a quien tenía «30 al 31 de diciembre» en la primera mitad y «31 de
# diciembre al 5 de enero» en la otra (owner, 2026-12-30, hab. 24). Se mira la estadía
# entera, y el tour queda en la reserva en que el huésped está ESE día: así la Agenda le
# pone la habitación correcta si hubo cambio de cuarto.

def _tramos_de_estadia(conn, conf_no, mapa=None):
    """[(conf_no, llegada, salida)] de la estadía entera, en orden y en ISO. Una sola
    reserva si no está partida. `mapa` (estadias.mapa) evita recalcularlo en un bucle."""
    ficha = (mapa if mapa is not None else _est.mapa(conn)).get(str(conf_no))
    cadena = list(ficha["cadena"]) if ficha else [str(conf_no)]
    marcas = ",".join("?" * len(cadena))
    filas = {str(f["conf_no"]): f for f in conn.execute(
        f"SELECT conf_no, arr_date, dep_date FROM reserva WHERE conf_no IN ({marcas})", cadena)}
    return [(c, *_noches_de_estadia(filas[c])) for c in cadena if c in filas]


def _estadia_de_tramos(tramos):
    """(desde, hasta) de toda la estadía: la llegada de la primera, la salida de la última."""
    llegadas = [a for _, a, _ in tramos if a]
    salidas = [s for _, _, s in tramos if s]
    return (min(llegadas) if llegadas else ""), (max(salidas) if salidas else "")


def _reserva_del_dia(tramos, fecha):
    """La reserva en que el huésped está ese día. El día del empalme es de la que
    empieza: ese día ya duerme allí."""
    for c, llegada, salida in tramos:
        if llegada and salida and llegada <= fecha < salida:
            return c
    for c, llegada, salida in reversed(tramos):
        if llegada and llegada <= fecha <= (salida or llegada):
            return c
    return None


def _revisar_fecha_amenidad(conn, conf_no, fecha):
    """Devuelve (fecha_normalizada, error). Una fecha vacía es válida: significa
    'todavía no se sabe qué día', que es el estado normal de una cena privada recién
    importada."""
    if fecha in (None, "", "null"):
        return None, None
    try:
        iso = datetime.date.fromisoformat(str(fecha).strip()).isoformat()
    except (ValueError, AttributeError):
        return None, "La fecha no tiene el formato año-mes-día."
    r = conn.execute("SELECT arr_date, dep_date FROM reserva WHERE conf_no = ?",
                     (conf_no,)).fetchone()
    if not r:
        return None, "No existe una reserva con ese número."
    llegada, salida = _noches_de_estadia(r)
    if llegada and iso < llegada:
        return None, f"Esa fecha es antes de que el huésped llegue ({llegada})."
    if salida and iso > salida:
        return None, f"Esa fecha es después de que el huésped se vaya ({salida})."
    return iso, None


# ---------- LOS DEPARTAMENTOS DE UN REQUERIMIENTO ----------
#
# Un requerimiento puede tocarle a varios departamentos (la decoración de aniversario la
# monta housekeeping y la canasta la prepara cocina), y cada uno marca SU parte. Ver el
# comentario de la tabla amenidad_area en schema.sql para el por qué.
#
# Los de siempre. No es una tabla porque no hace falta administrarlos: quien necesite uno
# que no está lo escribe en el momento, y a partir de ahí aparece en la lista porque la
# lista se arma con estos MÁS los que ya estén en uso en la base.
AREAS_BASE = ["Cocina", "Housekeeping", "Recepción", "Bar/Bodega", "Mantenimiento",
              "Operaciones", "Gerencia", "Transporte", "Guías"]


def _limpiar_areas(valores):
    """Deja la lista de departamentos en orden, sin vacíos ni repetidos.

    Se conserva el ORDEN en que los eligieron porque el primero se guarda en
    amenidad_tarea.area_responsable, que es el que ven las pantallas que todavía leen un
    solo área. Así el departamento principal es el que la persona puso primero y no uno
    al azar.
    """
    limpias = []
    for v in (valores or []):
        nombre = " ".join(str(v or "").split())[:60]
        if nombre and nombre.lower() not in [x.lower() for x in limpias]:
            limpias.append(nombre)
    return limpias


def _areas_del_payload(payload):
    """Los departamentos que manda la pantalla, aceptando las dos formas.

    'areas' es la nueva (una lista). 'area_responsable' es la de antes (un texto), y se
    sigue aceptando para no romper nada que la mande — incluida una versión vieja de la
    pantalla abierta en el teléfono de alguien mientras se despliega.
    """
    areas = _limpiar_areas(payload.get("areas"))
    if not areas:
        areas = _limpiar_areas([payload.get("area_responsable")])
    return areas


def _fijar_areas(conn, amenidad_id, areas):
    """Deja exactamente estos departamentos, conservando lo ya marcado como hecho.

    Si a un requerimiento se le agrega un departamento, lo que otro ya había hecho NO se
    reabre: solo el nuevo entra pendiente. Y si se le quita uno, su marca desaparece con
    él. Sin conservar el estado, editar los departamentos reabriría trabajo ya hecho y
    nadie volvería a confiar en las marcas.
    """
    previos = {r["area"]: r["estado"] for r in conn.execute(
        "SELECT area, estado FROM amenidad_area WHERE amenidad_id = ?", (amenidad_id,))}
    conn.execute("DELETE FROM amenidad_area WHERE amenidad_id = ?", (amenidad_id,))
    for area in areas:
        conn.execute(
            "INSERT INTO amenidad_area (amenidad_id, area, estado) VALUES (?,?,?)",
            (amenidad_id, area, previos.get(area, "PENDIENTE")))
    _sincronizar_amenidad(conn, amenidad_id)


def _sincronizar_amenidad(conn, amenidad_id):
    """Pone al día las dos columnas de resumen de amenidad_tarea.

    · area_responsable = el primer departamento
    · estado           = HECHA solo si TODOS lo marcaron

    Existen para que todo lo que ya leía esas columnas —el resumen del día, los avisos al
    celular, los reportes de Excel y PDF, los contadores de la pantalla— siga funcionando
    sin cambios. Una amenidad de un solo departamento queda idéntica a como estaba.
    """
    filas = conn.execute(
        "SELECT area, estado FROM amenidad_area WHERE amenidad_id = ? ORDER BY rowid",
        (amenidad_id,)).fetchall()
    if not filas:
        return
    principal = filas[0]["area"]
    general = "HECHA" if all(f["estado"] == "HECHA" for f in filas) else "PENDIENTE"
    conn.execute("UPDATE amenidad_tarea SET area_responsable = ?, estado = ? WHERE id = ?",
                 (principal, general, amenidad_id))


def _areas_por_amenidad(conn, ids):
    """{id: [{'area':..., 'estado':...}]} para una lista de amenidades, en dos consultas
    en vez de una por fila."""
    salida = {}
    for lote in en_lotes(ids):
        marcas = ",".join("?" * len(lote))
        for f in conn.execute(
                f"""SELECT amenidad_id, area, estado FROM amenidad_area
                    WHERE amenidad_id IN ({marcas}) ORDER BY amenidad_id, rowid""", lote):
            salida.setdefault(f["amenidad_id"], []).append(
                {"area": f["area"], "estado": f["estado"]})
    return salida


@app.get("/api/amenidades/departamentos")
def departamentos_amenidades(user: dict = Depends(exige("amenidades"))):
    """Los departamentos que ofrece el selector: los de siempre más los que ya se usan.

    Así, un departamento que alguien escribió a mano una vez queda disponible para todos
    la próxima, sin tener que administrar un catálogo aparte.
    """
    conn = get_connection()
    usados = [r["area"] for r in conn.execute(
        "SELECT DISTINCT area FROM amenidad_area WHERE area IS NOT NULL ORDER BY area")]
    conn.close()
    conocidos = list(AREAS_BASE)
    for a in usados:
        if a.lower() not in [x.lower() for x in conocidos]:
            conocidos.append(a)
    return {"base": AREAS_BASE, "departamentos": conocidos}


@app.post("/api/amenidades/{amenidad_id}/areas")
async def cambiar_areas_amenidad(amenidad_id: int, payload: dict,
                                 user: dict = Depends(exige("amenidades", escribir=True))):
    """Cambia a qué departamentos le toca un requerimiento."""
    areas = _areas_del_payload(payload)
    if not areas:
        raise HTTPException(
            status_code=400,
            detail=("Tiene que quedar al menos un departamento. Un requerimiento sin "
                    "departamento no le aparece a nadie."))
    conn = get_connection()
    try:
        existe = conn.execute("SELECT id FROM amenidad_tarea WHERE id = ?",
                              (amenidad_id,)).fetchone()
        if not existe:
            raise HTTPException(status_code=404, detail="No existe esa amenidad")
        _fijar_areas(conn, amenidad_id, areas)
        conn.execute("UPDATE amenidad_tarea SET editado_a_mano = 1 WHERE id = ?",
                     (amenidad_id,))
        conn.commit()
        estado = conn.execute("SELECT estado FROM amenidad_tarea WHERE id = ?",
                              (amenidad_id,)).fetchone()["estado"]
        detalle = _areas_por_amenidad(conn, [amenidad_id]).get(amenidad_id, [])
    finally:
        conn.close()
    return {"status": "ok", "areas": detalle, "estado": estado}


@app.post("/api/amenidades")
async def crear_amenidad_manual(payload: dict,
                                user: dict = Depends(exige("amenidades", "restaurantes",
                                                           escribir=True))):
    """Permite a recepción/gerencia agregar un requerimiento del huésped que no venía
    en el PDF: alergias reportadas por teléfono, preferencias, peticiones especiales.

    Vale también el permiso de Restaurantes: una alergia que el huésped avisa al
    sentarse a comer se anota en la hoja de cocina, que es donde está quien la escucha.

    La fecha es opcional. Si no viene, se pone la de llegada —que es cuando hay que
    tener listas casi todas las amenidades—, salvo en la cena privada, que se deja sin
    fecha para que recepción confirme la noche. Es la misma regla que usa la importación
    del PDF, y vive en restaurantes.es_cena_privada() para que no se separen.
    """
    if not payload.get("conf_no") or not payload.get("amenidad"):
        raise HTTPException(status_code=400, detail="Falta la reserva o la descripción")
    conn = get_connection()
    try:
        r = conn.execute("SELECT arr_date, dep_date FROM reserva WHERE conf_no = ?",
                         (payload["conf_no"],)).fetchone()
        if not r:
            raise HTTPException(status_code=404,
                                detail="No existe una reserva con ese número")

        amenidad = payload["amenidad"]
        tarea = payload.get("tarea") or amenidad
        import restaurantes as _rest

        if "fecha" in payload:
            fecha, problema = _revisar_fecha_amenidad(conn, payload["conf_no"],
                                                      payload.get("fecha"))
            if problema:
                raise HTTPException(status_code=400, detail=problema)
        elif _rest.es_cena_privada(amenidad, tarea):
            fecha = None
        else:
            fecha, _ = _noches_de_estadia(r)
            fecha = fecha or None

        # El lugar de la cena privada, si ya se sabe al crearla. Se revisa ANTES de
        # guardar —con las mismas reglas que el selector de la fila— para no dejar una
        # cena creada a medias cuando el lugar no sirve.
        lugar = " ".join(str(payload.get("lugar") or "").split()) or None
        if lugar:
            if not _rest.es_cena_privada(amenidad, tarea):
                raise HTTPException(status_code=400, detail="El lugar es de las cenas privadas.")
            if lugar not in {x["nombre"] for x in _rest.lugares_de_cena(conn, solo_activos=True)}:
                raise HTTPException(
                    status_code=400,
                    detail=(f"«{lugar}» no está en el catálogo de lugares. Se agregan en "
                            f"Catálogo → Lugares de cena privada."))

        # La hora de la cena privada (2027-01-01), y con día, lugar y hora ya sabidos,
        # el lugar compartido: no se crea una cena encima de un masaje en Casa Shebo.
        hora = None
        if (payload.get("hora") or "").strip():
            if not _rest.es_cena_privada(amenidad, tarea):
                raise HTTPException(status_code=400, detail="La hora es de las cenas privadas.")
            hora = _spa.normalizar_hora(payload.get("hora"))
            if not hora:
                raise HTTPException(status_code=400,
                                    detail="La hora no tiene el formato hora:minutos.")
        if _rest.es_cena_privada(amenidad, tarea):
            _bloqueo_de_cena(conn, fecha, lugar, hora)

        areas = _areas_del_payload(payload) or ["Recepción"]
        area = areas[0]
        cur = conn.execute(
            """INSERT INTO amenidad_tarea (conf_no, amenidad, detalle, tarea,
                                           area_responsable, origen, fecha, lugar, hora)
               VALUES (?,?,?,?,?,'MANUAL',?,?,?)""",
            (payload["conf_no"], amenidad, payload.get("detalle"), tarea, area, fecha, lugar,
             hora),
        )
        _fijar_areas(conn, cur.lastrowid, areas)
        conn.commit()

        # Aviso al celular de los demás. Va después del commit: si el aviso fallara, la
        # amenidad ya está guardada. Y no le llega a quien la acaba de escribir.
        try:
            import notificaciones as notif
            hab = conn.execute("SELECT room_no FROM reserva WHERE conf_no = ?",
                               (payload["conf_no"],)).fetchone()
            notif.aviso_amenidad_nueva(
                conn,
                {"room_no": hab["room_no"] if hab else None, "amenidad": amenidad,
                 "fecha": fecha,
                 # Van TODOS los departamentos en el aviso: si le toca a cocina y a
                 # housekeeping, el aviso que dice solo "Cocina" hace que housekeeping
                 # lo lea y piense que no es con ellos.
                 "area_responsable": " y ".join(areas)},
                quien_la_creo=user.get("id"))
        except Exception as e:
            # Un aviso que no sale no puede hacer fallar el guardado.
            print(f"[avisos] no se pudo avisar de la amenidad nueva: {type(e).__name__}: {e}")
    finally:
        conn.close()
    return {"status": "ok", "fecha": fecha}


@app.post("/api/amenidades/{amenidad_id}/fecha")
async def cambiar_fecha_amenidad(amenidad_id: int, payload: dict,
                                 user: dict = Depends(exige("amenidades", escribir=True))):
    """Pone, cambia o quita el día de una amenidad — cualquiera, no solo la cena privada.

    Antes esto solo se podía hacer con la cena privada y desde la pantalla de
    Restaurantes, que además solo permitía asignarle la noche que se estuviera viendo:
    para ponerla en la tercera noche había que navegar hasta esa noche primero.

    Escribe el MISMO campo que lee la hoja de restaurantes (amenidad_tarea.fecha), así
    que una cena privada fechada desde aquí aparece sola en el comedor de esa noche, fija
    en Bar el Bosque y contando para su capacidad. No hay nada que sincronizar.
    """
    conn = get_connection()
    try:
        fila = conn.execute(
            """SELECT a.id, a.conf_no, a.amenidad, a.tarea, a.lugar, a.hora,
                      r.arr_date, r.dep_date
               FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no
               WHERE a.id = ?""", (amenidad_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No existe esa amenidad")

        fecha, problema = _revisar_fecha_amenidad(conn, fila["conf_no"],
                                                  payload.get("fecha"))
        if problema:
            raise HTTPException(status_code=400, detail=problema)

        # Mover una cena privada con lugar a otro día puede ponerla encima de un masaje
        # en Casa Shebo. Ver lugar_compartido.py.
        import restaurantes as _rest_f
        if _rest_f.es_cena_privada(fila["amenidad"], fila["tarea"]):
            _bloqueo_de_cena(conn, fecha, fila["lugar"], fila["hora"], amenidad_id)

        # 'editado_a_mano' marca que este día lo puso una persona y no el reporte. Lo
        # usa el importador para no pisarlo en la siguiente carga del PDF: sin la marca,
        # la noche que recepción le asignó a una cena privada volvía a quedar vacía.
        conn.execute(
            "UPDATE amenidad_tarea SET fecha = ?, editado_a_mano = 1 WHERE id = ?",
            (fecha, amenidad_id))
        conn.commit()
        llegada, salida = _noches_de_estadia(fila)
    finally:
        conn.close()

    import restaurantes as _rest
    return {"status": "ok", "fecha": fecha,
            "es_cena_privada": _rest.es_cena_privada(fila["amenidad"], fila["tarea"]),
            "llegada": llegada, "salida": salida}


@app.post("/api/amenidades/{amenidad_id}/texto")
async def cambiar_texto_amenidad(amenidad_id: int, payload: dict,
                                 user: dict = Depends(exige("amenidades", "restaurantes",
                                                            escribir=True))):
    """Cambia la descripción de una amenidad: el detalle y la tarea.

    Vale el permiso de Amenidades O el de Restaurantes: las alergias se corrigen desde la
    hoja de cocina, que es donde se leen y donde se nota que están mal. Exigir solo
    'amenidades' obligaba a quien ve el error a pedírselo a otra persona, y una alergia
    mal escrita que hay que delegar para arreglar se queda mal escrita.

    Hasta ahora de una amenidad solo se podía cambiar el día. El texto venía del catálogo
    y no se tocaba, así que cuando el huésped llamaba para decir que la alergia era
    también a la lactosa, o que la decoración era de aniversario y no de cumpleaños, no
    había dónde escribirlo: había que agregar un requerimiento nuevo al lado y quedaban
    dos filas diciendo cosas distintas de lo mismo.

    · El DETALLE es lo particular de este huésped ("sin gluten y sin mariscos").
    · La TAREA es la instrucción para el área ("AVISAR A COCINA antes del check-in").

    Se puede editar cualquiera, venga del PDF o agregada a mano. Queda marcada como
    editada para que la siguiente importación del reporte no la pise.
    """
    detalle = (payload.get("detalle") or "").strip() or None
    tarea = (payload.get("tarea") or "").strip()

    conn = get_connection()
    try:
        fila = conn.execute(
            "SELECT id, amenidad, tarea, detalle FROM amenidad_tarea WHERE id = ?",
            (amenidad_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No existe esa amenidad")
        # La tarea es obligatoria: es lo que lee el área responsable en su hoja del día, y
        # una fila en blanco ahí es una tarea que nadie hace. Si la borran, se cae al
        # detalle y, si tampoco hay, al nombre de la amenidad.
        if not tarea:
            tarea = detalle or fila["amenidad"]

        import restaurantes as _rest
        antes_privada = _rest.es_cena_privada(fila["amenidad"], fila["tarea"])
        despues_privada = _rest.es_cena_privada(fila["amenidad"], tarea)

        conn.execute(
            """UPDATE amenidad_tarea SET detalle = ?, tarea = ?, editado_a_mano = 1
               WHERE id = ?""", (detalle, tarea, amenidad_id))
        conn.commit()
    finally:
        conn.close()

    # Cambiar el texto puede cambiar lo que ESTA amenidad es: la hoja de restaurantes
    # reconoce la cena privada por las palabras del nombre y de la tarea. Si al reescribir
    # se le quita la palabra, la cena deja de aparecer en el comedor esa noche — y eso hay
    # que decirlo en el momento, no descubrirlo cuando el huésped se siente a cenar.
    aviso = None
    if antes_privada and not despues_privada:
        aviso = ("Al cambiar el texto esta amenidad dejó de reconocerse como cena "
                 "privada, así que ya no aparecerá en la hoja de restaurantes. Si sigue "
                 "siendo una cena privada, deja la palabra «privada» en la tarea.")
    elif despues_privada and not antes_privada:
        aviso = ("Con el texto nuevo esta amenidad pasa a contarse como cena privada y "
                 "aparecerá en la hoja de restaurantes de la noche que tenga asignada.")

    return {"status": "ok", "detalle": detalle, "tarea": tarea,
            "es_cena_privada": despues_privada, "aviso": aviso}


def _bloqueo_de_cena(conn, fecha, lugar, hora, amenidad_id=None):
    """409 si la cena privada cae encima de un masaje o una sesión de wellness en su
    lugar. El mensaje dice con qué choca y a qué hora sí se puede. Ver
    lugar_compartido.py."""
    import lugar_compartido as _lc
    mensajes = _lc.revisar_cena(conn, fecha, lugar, hora, amenidad_id)
    if mensajes:
        raise HTTPException(status_code=409, detail=" ".join(mensajes))


@app.post("/api/amenidades/{amenidad_id}/lugar")
def cambiar_lugar_cena(amenidad_id: int, payload: dict,
                       user: dict = Depends(exige("amenidades", "restaurantes", escribir=True))):
    """Dónde se monta una cena privada (owner, 2026-12-31). Uno del catálogo de lugares;
    vacío lo quita. Ver restaurantes.poner_lugar_de_cena. Vale también el permiso de
    Restaurantes: es donde se ve la cena esa noche."""
    import restaurantes as _rest
    import lugar_compartido as _lc
    conn = get_connection()
    try:
        lugar = _rest.poner_lugar_de_cena(conn, amenidad_id, payload.get("lugar"))
    except _rest.LugarInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    except _lc.Bloqueo as e:
        raise HTTPException(status_code=409, detail=str(e))
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "lugar": lugar}


@app.post("/api/amenidades/{amenidad_id}/hora")
def cambiar_hora_cena(amenidad_id: int, payload: dict,
                      user: dict = Depends(exige("amenidades", "restaurantes", escribir=True))):
    """A qué hora es una cena privada (2027-01-01). Vacía la quita: para el lugar
    compartido se toma entonces a las 19:00. Se BLOQUEA si en su lugar hay un masaje o
    una sesión de wellness demasiado cerca. Ver lugar_compartido.py."""
    import restaurantes as _rest
    import lugar_compartido as _lc
    conn = get_connection()
    try:
        hora = _rest.poner_hora_de_cena(conn, amenidad_id, payload.get("hora"))
    except _rest.LugarInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    except _lc.Bloqueo as e:
        raise HTTPException(status_code=409, detail=str(e))
    finally:
        conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "hora": hora}


@app.get("/api/catalogo/cena-lugares")
def cena_lugares(user: dict = Depends(exige("catalogo", "amenidades", "restaurantes"))):
    """Los lugares de cena privada. Lo piden el Catálogo (todos) y Amenidades (el
    selector, que usa solo los activos)."""
    import restaurantes as _rest
    conn = get_connection()
    try:
        return _rest.lugares_de_cena(conn)
    finally:
        conn.close()


def _cena_lugar_guardar(accion):
    import restaurantes as _rest
    conn = get_connection()
    try:
        return {"status": "ok", "id": accion(conn, _rest)}
    except _rest.LugarInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/catalogo/cena-lugares")
def cena_lugar_agregar(payload: dict, user: dict = Depends(exige("catalogo", escribir=True))):
    return _cena_lugar_guardar(lambda conn, r: r.guardar_lugar_de_cena(conn, payload.get("nombre")))


@app.post("/api/catalogo/cena-lugares/{lugar_id}/editar")
def cena_lugar_editar(lugar_id: int, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    return _cena_lugar_guardar(
        lambda conn, r: r.guardar_lugar_de_cena(conn, payload.get("nombre"), lugar_id))


@app.post("/api/catalogo/cena-lugares/{lugar_id}/estado")
def cena_lugar_estado(lugar_id: int, payload: dict,
                      user: dict = Depends(exige("catalogo", escribir=True))):
    return _cena_lugar_guardar(
        lambda conn, r: r.estado_lugar_de_cena(conn, lugar_id, bool(payload.get("activo"))))


@app.delete("/api/amenidades/{amenidad_id}")
def eliminar_amenidad(amenidad_id: int,
                      user: dict = Depends(exige("amenidades", "restaurantes",
                                                 escribir=True))):
    """Quita un requerimiento. Se puede quitar CUALQUIERA, pero de dos formas distintas.

    · La agregada a mano se BORRA: no la genera nadie, así que no vuelve.
    · La que vino del PDF o de Opera se MARCA como quitada y se deja la fila. Borrarla
      no serviría —la siguiente sincronización la regenera— y el botón parecería no
      haber hecho nada: se usa, parece que funcionó, y la alergia reaparece al día
      siguiente. Con la marca, el cargador la respeta y las pantallas no la muestran.

    Antes esto rechazaba todo lo que no fuera manual, así que una alergia que no aplicaba
    no había forma de sacarla de la hoja de cocina.

    Vale también el permiso de Restaurantes, por lo mismo que cambiar el texto: las
    alergias se revisan en la hoja de cocina."""
    conn = get_connection()
    row = conn.execute("SELECT origen FROM amenidad_tarea WHERE id = ?", (amenidad_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="No encontrado")
    if row["origen"] == "MANUAL":
        # Las filas de departamento se borran a mano: la clave foránea tiene ON DELETE
        # CASCADE, pero solo actúa si el PRAGMA foreign_keys está encendido en ESA
        # conexión, y no vale la pena que la limpieza dependa de eso.
        conn.execute("DELETE FROM amenidad_area WHERE amenidad_id = ?", (amenidad_id,))
        conn.execute("DELETE FROM amenidad_tarea WHERE id = ?", (amenidad_id,))
        como = "borrada"
    else:
        conn.execute("UPDATE amenidad_tarea SET oculta = 1 WHERE id = ?", (amenidad_id,))
        como = "quitada"
    conn.commit()
    conn.close()
    return {"status": "ok", "como": como}


@app.get("/api/amenidades")
def listar_amenidades(desde: str = None, hasta: str = None, estado: str = None,
                      user: dict = Depends(exige("amenidades"))):
    """Lista las amenidades a preparar, filtradas por la fecha de llegada del huésped
    (que es cuando normalmente hay que tenerlas listas)."""
    conn = get_connection()
    # 'a.fecha' es el día en que hay que tener lista la amenidad, y es el MISMO campo que
    # lee la hoja de restaurantes para las cenas privadas. Viene aquí para que la pantalla
    # pueda mostrarlo y cambiarlo sin tener que ir a Restaurantes.
    query = f"""SELECT a.id, a.amenidad, a.tarea, a.area_responsable, a.estado, a.origen,
                       a.detalle, a.fecha, a.editado_a_mano, a.lugar, a.hora,
                       r.conf_no, r.room_no, r.nombre_principal, r.arr_date, r.dep_date
                FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no"""
    # LA FECHA POR LA QUE SE FILTRA es la de la amenidad si la tiene, y la de llegada del
    # huésped si no. Antes se filtraba SIEMPRE por la llegada, y eso tenía un efecto que
    # se notó en cuanto las amenidades pudieron tener día propio: una cena privada movida
    # a la tercera noche no aparecía esa noche, sino el día que el huésped llegó. Quien la
    # buscaba para cambiarla no la encontraba donde tenía sentido buscarla.
    #
    # 'substr(a.fecha, 3)' pasa '2026-09-03' a '26-09-03', que es el formato en que
    # sql_fecha() deja las fechas de la reserva. Sin eso se compararían dos formatos
    # distintos y el filtro no encontraría nada.
    FECHA_EFECTIVA = f"COALESCE(substr(a.fecha, 3), {sql_fecha('r.arr_date')})"
    # Una amenidad de una reserva cancelada no hay que prepararla. El cargador ya las
    # borra al cancelar, pero la condición va igual: así la pantalla no depende de que
    # la limpieza haya corrido, y una amenidad escrita a mano sobre una reserva que
    # luego se cancela tampoco se cuela.
    # Y las que alguien quitó a mano tampoco: ver el comentario de 'oculta' en schema.sql.
    condiciones, params = [viva(), "COALESCE(a.oculta, 0) = 0"], []
    if desde and hasta:
        condiciones.append(f"{FECHA_EFECTIVA} BETWEEN ? AND ?")
        params += [yymmdd(desde), yymmdd(hasta)]
    if estado in ("PENDIENTE", "HECHA"):
        condiciones.append("a.estado = ?")
        params.append(estado)
    query += " WHERE " + " AND ".join(condiciones)
    query += f" ORDER BY {FECHA_EFECTIVA}, r.room_no"
    rows = conn.execute(query, params).fetchall()
    conn.close()

    # El rango de la estadía en ISO, para acotar el selector de fecha en la pantalla y
    # que nadie pueda elegir un día en que el huésped no está. Y si es cena privada, para
    # que la pantalla lo señale: es la única cuya fecha cambia el comedor.
    import restaurantes as _rest
    conn2 = get_connection()
    try:
        areas = _areas_por_amenidad(conn2, [r["id"] for r in rows])
    finally:
        conn2.close()

    salida = []
    for r in rows:
        d = dict(r)
        # LAS RESTRICCIONES ALIMENTARIAS NO SALEN AQUÍ. Lo pidió el lodge: que se vean
        # SOLO en la pestaña de alergias de Restaurantes, que es donde cocina las mira
        # antes de servir. En esta hoja ocupaban sitio entre tareas que hay que preparar
        # —una cuna, una decoración— y una alergia no se prepara, se sabe.
        #
        # La FILA NO SE BORRA: sigue en amenidad_tarea, con su estado y su detalle, y es
        # la que lee Restaurantes. Lo único que cambia es quién la muestra. Por eso el
        # botón de «marcar avisada» sigue funcionando desde allá sobre la misma fila.
        #
        # Se usa la MISMA función que usa Restaurantes para elegirlas. Es lo que garantiza
        # que las dos pantallas sean complementarias exactas: con dos reglas distintas,
        # una fila podría caer fuera de las dos y no aparecer en ninguna parte.
        # Y la alergia que NO es de comida tampoco: el lodge decidió que esas van como
        # ALERTA de la reserva «y nada más». Tampoco se prepara una alergia a las plumas
        # desde esta hoja; lo que hace falta es que alguien la vea al abrir la reserva.
        if (_rest.es_restriccion_alimentaria(d["amenidad"], d["tarea"], d["detalle"])
                or _rest.es_alergia_no_alimentaria(d["amenidad"], d["tarea"],
                                                   d["detalle"])):
            continue
        d["estadia_desde"], d["estadia_hasta"] = _noches_de_estadia(r)
        d["es_cena_privada"] = _rest.es_cena_privada(d["amenidad"], d["tarea"])
        # Los departamentos con el estado de cada uno. Si por lo que sea no tuviera
        # ninguno, se devuelve el de la columna de siempre: así la pantalla lo muestra
        # igual y la tarea no se le pierde a nadie.
        d["areas"] = areas.get(d["id"]) or (
            [{"area": d["area_responsable"], "estado": d["estado"]}]
            if d["area_responsable"] else [])
        salida.append(d)
    return salida


@app.post("/api/amenidades/{amenidad_id}/estado")
def cambiar_estado_amenidad(amenidad_id: int, estado: str, area: str = None,
                            user: dict = Depends(exige("amenidades", escribir=True))):
    """Marca un requerimiento como hecho o pendiente.

    Con 'area', se marca SOLO la parte de ese departamento: cocina puede cerrar la suya y
    el requerimiento sigue pendiente para housekeeping hasta que ellos cierren la suya.
    Sin 'area' se marcan todos, que es lo que hacía antes — así una versión vieja de la
    pantalla, o cualquier otra cosa que llame a esto, sigue funcionando igual.
    """
    if estado not in ("PENDIENTE", "HECHA"):
        raise HTTPException(status_code=400, detail="Estado inválido")
    conn = get_connection()
    try:
        existe = conn.execute("SELECT id FROM amenidad_tarea WHERE id = ?",
                              (amenidad_id,)).fetchone()
        if not existe:
            raise HTTPException(status_code=404, detail="No existe esa amenidad")

        if area:
            cur = conn.execute(
                "UPDATE amenidad_area SET estado = ? WHERE amenidad_id = ? AND area = ?",
                (estado, amenidad_id, area))
            if not cur.rowcount:
                raise HTTPException(
                    status_code=404,
                    detail=f"Este requerimiento no está asignado a {area}.")
        else:
            conn.execute("UPDATE amenidad_area SET estado = ? WHERE amenidad_id = ?",
                         (estado, amenidad_id))
        _sincronizar_amenidad(conn, amenidad_id)
        # Si por lo que sea no tuviera filas de área, se escribe igual el estado general:
        # más vale una marca sin desglose que un botón que no hace nada.
        conn.execute("UPDATE amenidad_tarea SET estado = ? WHERE id = ? AND NOT EXISTS "
                     "(SELECT 1 FROM amenidad_area WHERE amenidad_id = ?)",
                     (estado, amenidad_id, amenidad_id))
        conn.commit()
        fila = conn.execute("SELECT estado FROM amenidad_tarea WHERE id = ?",
                            (amenidad_id,)).fetchone()
        detalle = _areas_por_amenidad(conn, [amenidad_id]).get(amenidad_id, [])
    finally:
        conn.close()
    pendientes = [a["area"] for a in detalle if a["estado"] != "HECHA"]
    return {"status": "ok", "estado": fila["estado"], "areas": detalle,
            "pendientes": pendientes}


@app.get("/api/export/amenidades")
def export_amenidades(desde: str = None, hasta: str = None, formato: str = "xlsx",
                      user: dict = Depends(exige("amenidades"))):
    return _informe("amenidades", "guest-requirements", desde=desde, hasta=hasta,
                    formato=formato)


import json as _json
import itinerario as itin


# UN ITINERARIO POR ESTADÍA, NO POR RESERVA.
#
# El documento se guarda por número de reserva. Cuando el huésped se muda de la 6 a la 8
# son DOS reservas, así que cada mitad guardaría el suyo — y volverían a ser dos
# documentos, que es justo lo que se está arreglando: editar uno no se vería en el otro.
#
# Todo lo que lee o escribe un itinerario pasa por estas dos funciones, y las dos
# resuelven primero el ANCLA: la primera reserva de la cadena. Para una reserva sin
# cambio de habitación el ancla es ella misma, así que no cambia nada. Ver estadias.py.

def _itinerario_guardado(conn, conf_no):
    """La fila del itinerario de ESTA estadía, o None."""
    return conn.execute("SELECT * FROM itinerario WHERE conf_no = ?",
                        (_est.ancla(conn, conf_no),)).fetchone()


def _guardar_itinerario(conn, conf_no, nombre, filas, editado=0, aviso=None, idioma=None):
    conf_no = _est.ancla(conn, conf_no)
    # EN SU ORDEN, Y AQUÍ, que es por donde pasan TODOS los guardados: el de recepción, el
    # de regenerar y el de incorporar lo que la reserva trajo nueva. El documento se
    # imprime en el orden en que se guardaron las filas, así que una actividad agregada
    # después salía al final del itinerario entero — una cena privada del 18 impresa
    # debajo del día de salida, que es el 19. Lo vio el lodge en la hab 22.
    #
    # Puesto en el guardado y no en cada pantalla porque es UNA regla: ver
    # itinerario.ordenar_filas.
    filas = itin.ordenar_filas(filas or [])
    if idioma is None:
        prev = conn.execute("SELECT idioma FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
        idioma = dict(prev)["idioma"] if prev else "en"
    conn.execute(
        """INSERT INTO itinerario (conf_no, nombre_bienvenida, filas_json, editado,
                                   aviso_cambios, idioma, actualizado_en)
           VALUES (?,?,?,?,?,?,datetime('now'))
           ON CONFLICT(conf_no) DO UPDATE SET
             nombre_bienvenida=excluded.nombre_bienvenida, filas_json=excluded.filas_json,
             editado=excluded.editado, aviso_cambios=excluded.aviso_cambios,
             idioma=excluded.idioma, actualizado_en=datetime('now')""",
        (conf_no, nombre, _json.dumps(filas, ensure_ascii=False), editado, aviso, idioma),
    )


@app.post("/api/tours/agenda")
async def agregar_tour(payload: dict,
                       user: dict = Depends(exige("agenda", "reservas", escribir=True))):
    """Agrega un tour a una reserva, con todo lo que eso arrastra.

    POR QUÉ HACÍA FALTA: hasta ahora los tours SOLO podían nacer del reporte del PMS —
    'INSERT INTO tour_asignado' existía en un único sitio, el importador—. Si recepción
    le agregaba un tour al itinerario del huésped, eso era nada más texto: el huésped lo
    veía prometido en su código QR y la operación no se enteraba. Nadie le asignaba guía
    ni bote, no contaba para la capacidad, y si el tour necesitaba entrada al parque,
    nadie la compraba. Se descubría el día del tour.

    Este endpoint crea el tour DE VERDAD, así que aparece en la Agenda, en el Resumen de
    operación, en la Analítica y en los reportes, y pasa por las mismas validaciones de
    capacidad que los del reporte.

    Se permite desde Agenda o desde Reservas: el itinerario se edita desde Reservas, y es
    justo ahí donde recepción decide agregar un tour hablando con el huésped.
    """
    conf_no = (payload.get("conf_no") or "").strip()
    codigo = (payload.get("tour_codigo") or "").strip()
    fecha = (payload.get("fecha") or "").strip()
    if not conf_no or not codigo or not fecha:
        raise HTTPException(status_code=400,
                            detail="Faltan la reserva, el tour o la fecha.")
    try:
        datetime.date.fromisoformat(fecha)
    except ValueError:
        raise HTTPException(status_code=400, detail="Fecha inválida (usa AAAA-MM-DD)")

    conn = get_connection()
    try:
        r = conn.execute(
            "SELECT conf_no, room_no, adl, chl, arr_date, dep_date, res_status "
            "FROM reserva WHERE conf_no = ?", (conf_no,)).fetchone()
        if not r:
            raise HTTPException(status_code=404, detail="No existe esa reserva")
        if (r["res_status"] or "").upper() == "CANCELADA":
            raise HTTPException(status_code=400,
                                detail="Esa reserva está cancelada.")

        tc = conn.execute(
            "SELECT * FROM tour_catalogo WHERE codigo = ?", (codigo,)).fetchone()
        if not tc:
            raise HTTPException(status_code=404, detail="Ese tour no está en el catálogo")
        if not tc["activo"]:
            raise HTTPException(status_code=400,
                                detail=f"El tour {codigo} está desactivado en el catálogo.")

        # Dentro de la ESTADÍA ENTERA, igual que al mover uno existente: si está partida en
        # dos reservas, cuenta toda (ver _tramos_de_estadia).
        tramos = _tramos_de_estadia(conn, conf_no)
        llegada, salida = _estadia_de_tramos(tramos)
        if llegada and fecha < llegada:
            raise HTTPException(
                status_code=400,
                detail=f"El huésped llega el {llegada}: no puede tener un tour antes.")
        if salida and fecha > salida:
            raise HTTPException(
                status_code=400,
                detail=f"El huésped se va el {salida}: no puede tener un tour después.")
        # El tour va a la reserva en que el huésped está ese día.
        del_dia = _reserva_del_dia(tramos, fecha) or conf_no
        if del_dia != conf_no:
            r = conn.execute(
                "SELECT conf_no, room_no, adl, chl, arr_date, dep_date, res_status "
                "FROM reserva WHERE conf_no = ?", (del_dia,)).fetchone()
            conf_no = del_dia

        cadena = [t[0] for t in tramos] or [conf_no]
        repetido = conn.execute(
            f"SELECT id FROM tour_asignado WHERE conf_no IN ({','.join('?' * len(cadena))}) "
            "AND tour_codigo = ? AND fecha = ?", (*cadena, codigo, fecha)).fetchone()
        if repetido:
            raise HTTPException(
                status_code=409,
                detail=f"Esa reserva ya tiene {codigo} ese día.")

        pax = payload.get("pax")
        try:
            pax = int(pax) if pax not in (None, "") else (r["adl"] or 0) + (r["chl"] or 0)
        except (TypeError, ValueError):
            pax = (r["adl"] or 0) + (r["chl"] or 0)
        if pax < 1:
            pax = 1

        # origen='MANUAL' es lo que lo salva de la siguiente importación del reporte: el
        # importador borra y rehace los tours de la reserva desde el PDF, y este no está
        # en el PDF. Sin la marca, el tour que recepción le prometió al huésped
        # desaparecía en la siguiente carga, sin aviso.
        cur = conn.execute(
            """INSERT INTO tour_asignado
                 (conf_no, fecha, tour_codigo, pax, guia_nombre, bote_nombre,
                  grupo_operativo, origen)
               VALUES (?,?,?,?,?,?,?,'MANUAL')""",
            (conf_no, fecha, codigo, pax,
             payload.get("guia") or None, payload.get("bote") or None,
             (payload.get("grupo") or "A").upper()[:2]))
        tour_id = cur.lastrowid

        # La entrada al parque. Se usa la marca del CATÁLOGO y no una lista escrita en el
        # código: así un tour nuevo que requiera entrada la genera solo con marcarlo ahí.
        sinac = None
        if tc["requiere_entrada_sinac"]:
            total = tours_pax.pax_sinac_pendiente(conn, codigo, fecha)
            previa = conn.execute(
                """SELECT id, estado FROM entrada_sinac
                   WHERE tour_codigo = ? AND fecha = ? AND IFNULL(conf_entrada,'') = ''""",
                (codigo, fecha)).fetchone()
            if previa:
                conn.execute("UPDATE entrada_sinac SET pax_total_grupo = ? WHERE id = ?",
                             (total, previa["id"]))
            else:
                conn.execute(
                    """INSERT INTO entrada_sinac
                         (tour_codigo, fecha, conf_entrada, pax_total_grupo, estado)
                       VALUES (?,?,NULL,?,'SIN_COMPRAR')""", (codigo, fecha, total))
            limite = datetime.date.fromisoformat(fecha) - datetime.timedelta(days=15)
            dias = (limite - reloj.hoy()).days
            sinac = {"pax_total": total, "fecha_limite": limite.isoformat(),
                     "dias_para_limite": dias, "a_tiempo": dias >= 0}

        conn.commit()

        # El itinerario del huésped, para que vea el tour que se le acaba de prometer.
        itinerario = _reflejar_tour_en_itinerario(conn, conf_no)
        conn.commit()
    finally:
        conn.close()

    # Las validaciones de capacidad, las MISMAS que corren para los tours del reporte.
    alertas = validar_tour_asignado(tour_id)
    for cf in detectar_conflictos_asignacion(fecha):
        if cf["mensaje"] not in alertas:
            alertas.append(cf["mensaje"])

    _publicar_en_segundo_plano()
    return {"status": "ok", "id": tour_id, "fecha": fecha, "pax": pax,
            "sinac": sinac, "itinerario": itinerario, "alertas": alertas}


@app.get("/api/tours/disponibles")
def tours_disponibles(user: dict = Depends(exige("agenda", "reservas"))):
    """Los tours que se pueden agregar a una reserva.

    Existe aparte de /api/catalogo porque ese pide permiso de Agenda o Catálogo, y el
    itinerario se edita desde Reservas: un usuario de recepción con permiso solo ahí
    tenía la pantalla pero no la lista. Devuelve lo justo para el selector, sin
    capacidades ni horarios que esa pantalla no usa.
    """
    conn = get_connection()
    filas = conn.execute(
        """SELECT codigo, nombre, requiere_entrada_sinac, es_privado
           FROM tour_catalogo WHERE activo = 1 ORDER BY es_privado, nombre""").fetchall()
    conn.close()
    return [dict(f) for f in filas]


@app.delete("/api/tours/agenda/{tour_id}")
def quitar_tour(tour_id: int, user: dict = Depends(exige("agenda", "reservas", escribir=True))):
    """Quita un tour de una reserva.

    Hace falta junto al de agregar: sin esto, un tour agregado con el dedo equivocado se
    queda para siempre ocupando cupo de guía y de bote, y contando en la entrada del
    parque. La entrada del SINAC se recalcula, y si ya nadie va queda en cero para que se
    vea que sobra —no se borra, porque puede estar comprada y pagada—.
    """
    conn = get_connection()
    try:
        ta = conn.execute("SELECT * FROM tour_asignado WHERE id = ?", (tour_id,)).fetchone()
        if not ta:
            raise HTTPException(status_code=404, detail="Ese tour ya no existe")
        conf_no, codigo, fecha = ta["conf_no"], ta["tour_codigo"], ta["fecha"]
        conn.execute("DELETE FROM tour_asignado WHERE id = ?", (tour_id,))

        entrada = conn.execute(
            """SELECT id, estado FROM entrada_sinac
               WHERE tour_codigo = ? AND fecha = ? AND IFNULL(conf_entrada,'') = ''""",
            (codigo, fecha)).fetchone()
        aviso_sinac = None
        if entrada:
            total = tours_pax.pax_sinac_pendiente(conn, codigo, fecha)
            if total == 0 and entrada["estado"] != "COMPRADA":
                # Ya no va nadie y no se compró: se borra en vez de dejarla en cero. Una
                # entrada fantasma en la pantalla del SINAC es ruido, y el ruido ahí es
                # caro: es la pantalla donde se decide qué comprar con 15 días de plazo.
                conn.execute("DELETE FROM entrada_sinac WHERE id = ?", (entrada["id"],))
            else:
                conn.execute("UPDATE entrada_sinac SET pax_total_grupo = ? WHERE id = ?",
                             (total, entrada["id"]))
                if total == 0:
                    aviso_sinac = (f"La entrada del SINAC de {codigo} el {fecha} ya está "
                                   f"comprada y ahora no va nadie. Revisa si se puede usar "
                                   f"o hay que gestionarla.")
        conn.commit()
        itinerario = _reflejar_tour_en_itinerario(
            conn, conf_no, quitado=f"{codigo} del {fecha}")
        conn.commit()
    finally:
        conn.close()

    _publicar_en_segundo_plano()
    return {"status": "ok", "conf_no": conf_no, "tour_codigo": codigo, "fecha": fecha,
            "itinerario": itinerario, "aviso_sinac": aviso_sinac}


def _reflejar_tour_en_itinerario(conn, conf_no, quitado=None):
    """Pone al día el itinerario del huésped después de agregarle o quitarle un tour.

    Si nadie lo editó a mano, se rearma completo y queda exacto. Si sí, se le agregan
    solo las filas que faltan y se conservan las ediciones — que es lo que ya hace el
    botón "incorporar cambios", reutilizado aquí para que se comporten igual.

    Al QUITAR un tour de un itinerario editado no se borra nada solo: no hay forma
    segura de saber cuál de las filas escritas a mano corresponde al tour, y borrar la
    equivocada le quita al huésped algo que sí va a hacer. Se avisa y decide recepción,
    que es lo mismo que el sistema ya hace cuando el reporte cambia.
    """
    conf_no = _est.ancla(conn, conf_no)   # un itinerario por estadía, no por reserva
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    datos = itin.datos_de_reserva(conn, conf_no)
    if not datos:
        return "sin datos"
    if not fila:
        # Todavía no existe: se crea entero, ya con el tour nuevo dentro.
        filas, _ = itin.construir_itinerario(datos)
        _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], filas, editado=0)
        return "creado"

    d = dict(fila)
    actuales, _ = itin.construir_itinerario(datos)
    if not d["editado"]:
        _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], actuales, editado=0)
        return "regenerado"

    guardadas = _json.loads(d["filas_json"])
    if quitado:
        aviso = (f"Se quitó {quitado} de esta reserva, pero el itinerario fue editado a "
                 f"mano y no se pudo ajustar solo. Quita esa fila antes de enviarlo.")
        conn.execute("UPDATE itinerario SET aviso_cambios = ? WHERE conf_no = ?",
                     (aviso, conf_no))
        return "requiere revisión manual"

    faltantes = itin.detectar_faltantes(guardadas, actuales)
    if not faltantes:
        return "sin cambios"
    combinadas = itin.incorporar_faltantes(guardadas, faltantes)
    _guardar_itinerario(conn, conf_no, d["nombre_bienvenida"], combinadas,
                        editado=1, aviso=None)
    return "agregado al editado"


@app.post("/api/tours/agenda/{tour_id}/fecha")
def cambiar_fecha_tour(tour_id: int, fecha: str, user: dict = Depends(exige("agenda", escribir=True))):
    """Cambia la fecha de un tour. La fecha que trae la reserva es una intención, pero
    la operación real puede moverla (clima, mareas, cupos, decisión del huésped).

    Al mover un tour se actualiza todo lo que dependa de esa fecha:
      · la entrada al SINAC, cuyo plazo de compra se recalcula
      · el itinerario del huésped, para que reciba la fecha correcta
      · las validaciones de capacidad y los conflictos de horario de ambos días
    """
    try:
        datetime.date.fromisoformat(fecha)
    except ValueError:
        raise HTTPException(status_code=400, detail="Fecha inválida (usa AAAA-MM-DD)")

    conn = get_connection()
    ta = conn.execute("SELECT * FROM tour_asignado WHERE id = ?", (tour_id,)).fetchone()
    if not ta:
        conn.close()
        raise HTTPException(status_code=404, detail="Tour no encontrado")
    ta = dict(ta)

    # El tour tiene que caer dentro de la estadía. Antes no se comprobaba, y con las
    # actividades que el reporte no fecha —NW, pajareo, Claro del Bosque— el día se deduce
    # y puede quedar fuera: un tour agendado para un día en que el huésped no está no lo puede
    # hacer nadie, y no se descubre hasta que llega ese día.
    #
    # Se permite MOVERLO SIEMPRE QUE ENTRE en la estadía, aunque hoy esté fuera: así uno
    # que quedó mal colocado se puede arreglar, que es justo para lo que hace falta esto.
    #
    # LA ESTADÍA ENTERA si está partida en dos reservas (ver _tramos_de_estadia). El tour
    # SE QUEDA EN SU RESERVA: uno que vino de Opera lo rehace la sincronización de esa
    # reserva, y pasarlo a la otra lo duplicaría o lo perdería en la siguiente carga.
    tramos = _tramos_de_estadia(conn, ta["conf_no"])
    if tramos:
        llegada, salida = _estadia_de_tramos(tramos)
        if llegada and fecha < llegada:
            conn.close()
            raise HTTPException(
                status_code=400,
                detail=f"El huésped llega el {llegada}: no puede tener un tour antes.")
        if salida and fecha > salida:
            conn.close()
            raise HTTPException(
                status_code=400,
                detail=f"El huésped se va el {salida}: no puede tener un tour después.")

    fecha_anterior = ta["fecha"]
    if fecha_anterior == fecha:
        conn.close()
        return {"status": "ok", "sin_cambios": True}

    conn.execute("UPDATE tour_asignado SET fecha = ? WHERE id = ?", (fecha, tour_id))

    # La entrada al SINAC va atada al tour y a su fecha: si el tour se mueve, la
    # entrada también, y con ella el plazo de compra de 15 días.
    entrada_movida = None
    if ta.get("conf_entrada_sinac"):
        otros = conn.execute(
            """SELECT COUNT(*) c FROM tour_asignado
               WHERE fecha = ? AND tour_codigo = ? AND conf_entrada_sinac = ? AND id != ?""",
            (fecha_anterior, ta["tour_codigo"], ta["conf_entrada_sinac"], tour_id)).fetchone()["c"]
        if otros == 0:
            # Nadie más queda en la fecha vieja con esa entrada: se mueve
            conn.execute(
                """UPDATE entrada_sinac SET fecha = ?
                   WHERE tour_codigo = ? AND fecha = ? AND conf_entrada IS ?""",
                (fecha, ta["tour_codigo"], fecha_anterior, ta["conf_entrada_sinac"]))
            entrada_movida = ta["conf_entrada_sinac"]

    # Si el tour se mueve al día de hoy o a mañana, es un cambio de último momento
    hoy = reloj.hoy()
    try:
        nueva = datetime.date.fromisoformat(fecha)
        if (nueva - hoy).days <= 1:
            conn.execute("UPDATE tour_asignado SET es_cambio_ultimo_momento = 1 WHERE id = ?", (tour_id,))
    except ValueError:
        pass

    conn.commit()

    # El itinerario del huésped debe reflejar la fecha nueva
    aviso_itinerario = _actualizar_itinerario_por_fecha(
        conn, ta["conf_no"], ta["tour_codigo"], fecha_anterior, fecha)
    conn.commit()
    conn.close()

    # Se revalidan los dos días: el que se libera y el que recibe el tour
    alertas = validar_tour_asignado(tour_id)
    for f in (fecha_anterior, fecha):
        for cf in detectar_conflictos_asignacion(f):
            if cf["mensaje"] not in alertas:
                alertas.append(cf["mensaje"])

    _publicar_en_segundo_plano()
    return {"status": "ok", "de": fecha_anterior, "a": fecha,
            "entrada_sinac_movida": entrada_movida,
            "itinerario": aviso_itinerario, "alertas": alertas}


def _actualizar_itinerario_por_fecha(conn, conf_no, tour_codigo, fecha_vieja, fecha_nueva):
    """Mueve la fila del itinerario que corresponde a ese tour a la fecha nueva,
    conservando cualquier texto que recepción haya ajustado a mano."""
    conf_no = _est.ancla(conn, conf_no)   # un itinerario por estadía, no por reserva
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    if not fila:
        return "sin itinerario"
    d = dict(fila)
    filas = _json.loads(d["filas_json"])

    import catalogo_itinerario as cat
    nombre_en = cat.texto_tour(tour_codigo)["nombre"].replace("\n", " ").strip().lower()
    dia_viejo = itin._fecha_larga(fecha_vieja).lower()
    dia_nuevo = itin._fecha_larga(fecha_nueva)

    movida = False
    for f in filas:
        actividad = " ".join((f.get("actividad") or "").split()).lower()
        if (f.get("dia") or "").strip().lower() != dia_viejo:
            continue
        # Coincidencia flexible: recepción puede haberle agregado texto al nombre
        # (ej. "Scuba Diving — SALIDA ESPECIAL"), y aun así es el mismo tour.
        if actividad == nombre_en or nombre_en in actividad or actividad.startswith(nombre_en[:14]):
            f["dia"] = dia_nuevo
            movida = True
            break

    if movida:
        filas = itin.incorporar_faltantes(filas, [])   # reordena por fecha
        _guardar_itinerario(conn, conf_no, d["nombre_bienvenida"], filas,
                            editado=d["editado"], aviso=None)
        return "actualizado"

    # No se encontró la fila (itinerario editado con otro texto): se avisa
    if d["editado"]:
        aviso = (f"El tour {tour_codigo} se movió del {fecha_vieja} al {fecha_nueva}, "
                 f"pero el itinerario fue editado a mano y no se pudo ajustar solo. "
                 f"Revísalo antes de enviarlo.")
        conn.execute("UPDATE itinerario SET aviso_cambios = ? WHERE conf_no = ?", (aviso, conf_no))
        return "requiere revisión manual"

    # Si no está editado se rearma completo
    datos = itin.datos_de_reserva(conn, conf_no)
    if datos:
        nuevas, _ = itin.construir_itinerario(datos)
        _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], nuevas, editado=0)
        return "regenerado"
    return "sin cambios"


@app.get("/api/reservas/{conf_no}/itinerario")
def obtener_itinerario(conf_no: str, user: dict = Depends(exige("reservas"))):
    """Devuelve el itinerario de la ESTADÍA. Si aún no existe, lo genera al momento.

    Si la reserva es la segunda mitad de un cambio de habitación, se abre el documento
    de la estadía entera: es uno solo, y abrirlo por cualquiera de las dos habitaciones
    tiene que enseñar lo mismo.
    """
    conn = get_connection()
    conf_no = _est.ancla(conn, conf_no)
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    datos = itin.datos_de_reserva(conn, conf_no)
    if not datos:
        conn.close()
        raise HTTPException(status_code=404, detail="Reserva no encontrada")

    filas_auto, avisos = itin.construir_itinerario(datos)

    if fila:
        d = dict(fila)
        filas = _json.loads(d["filas_json"])
        editado = bool(d["editado"])
        aviso_cambios = d["aviso_cambios"]
        # Si recepción ya lo editó, se compara contra lo que saldría hoy para avisar
        # si la reserva cambió después (ej. se agregó un tour en el PDF actualizado).
        if editado:
            dias_actuales = {f["dia"] + "|" + f["actividad"] for f in filas}
            nuevos = [f for f in filas_auto if f["dia"] + "|" + f["actividad"] not in dias_actuales]
            if nuevos:
                aviso_cambios = ("La reserva cambió después de editar el itinerario. "
                                 "No está incluido: "
                                 + "; ".join(f"{f['dia']} {f['actividad']}".replace("\n", " ") for f in nuevos))
            else:
                aviso_cambios = None
            conn.execute("UPDATE itinerario SET aviso_cambios = ? WHERE conf_no = ?", (aviso_cambios, conf_no))
            conn.commit()
    else:
        filas, editado, aviso_cambios = filas_auto, False, None
        _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], filas)
        conn.commit()

    # La estadía y los tours que la reserva YA tiene. Van aquí para que el botón de
    # agregar un tour pueda acotar el selector de fecha y no ofrecer uno repetido, sin
    # que la pantalla tenga que pedir la reserva por separado.
    #
    # DE LA ESTADÍA ENTERA, como el documento: si está partida en dos reservas, el
    # selector tiene que ofrecer también los días de la segunda (ver _tramos_de_estadia).
    tramos = _tramos_de_estadia(conn, conf_no)
    estadia_desde, estadia_hasta = _estadia_de_tramos(tramos)
    cadena = [t[0] for t in tramos] or [conf_no]
    ya_tiene = [dict(x) for x in conn.execute(
        f"""SELECT ta.id, ta.tour_codigo, ta.fecha, ta.pax,
                  COALESCE(ta.es_privado, 0) es_privado, tc.nombre
           FROM tour_asignado ta
           LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.conf_no IN ({','.join('?' * len(cadena))})
           ORDER BY ta.fecha, ta.tour_codigo""", cadena)]

    conn.close()
    if aviso_cambios:
        estado = "CAMBIOS"
    elif editado:
        estado = "EDITADO"
    elif avisos:
        estado = "REVISAR"
    else:
        estado = "LISTO"
    import traducciones as _tr
    idioma = dict(fila)["idioma"] if fila else "en"
    return {"conf_no": conf_no, "nombre_bienvenida": datos["nombre_bienvenida"],
            "filas": filas, "editado": editado, "estado": estado,
            "avisos": avisos, "aviso_cambios": aviso_cambios,
            "idioma": idioma, "idiomas": _tr.IDIOMAS,
            "estadia_desde": estadia_desde, "estadia_hasta": estadia_hasta,
            "tours_reserva": ya_tiene}


@app.put("/api/reservas/{conf_no}/itinerario")
async def guardar_itinerario(conf_no: str, payload: dict, user: dict = Depends(exige("reservas", escribir=True))):
    conn = get_connection()
    _guardar_itinerario(conn, conf_no, payload.get("nombre_bienvenida"),
                        payload.get("filas", []), editado=1, aviso=None,
                        idioma=payload.get("idioma"))
    conn.commit()
    conn.close()
    # El huésped debe ver el cambio de inmediato al escanear su código
    _publicar_en_segundo_plano()
    return {"status": "ok"}


@app.post("/api/reservas/{conf_no}/itinerario/regenerar")
def regenerar_itinerario(conf_no: str, user: dict = Depends(exige("reservas", escribir=True))):
    """Descarta las ediciones manuales y vuelve a armarlo desde la reserva."""
    conn = get_connection()
    datos = itin.datos_de_reserva(conn, conf_no)
    if not datos:
        conn.close()
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    filas, _ = itin.construir_itinerario(datos)
    _guardar_itinerario(conn, conf_no, datos["nombre_bienvenida"], filas, editado=0)
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/reservas/{conf_no}/itinerario/incorporar")
def incorporar_cambios_itinerario(conf_no: str, user: dict = Depends(exige("reservas", escribir=True))):
    """Agrega al itinerario editado lo que la reserva trae de nuevo, conservando
    todas las ediciones manuales que recepción ya había hecho."""
    conn = get_connection()
    conf_no = _est.ancla(conn, conf_no)   # un itinerario por estadía, no por reserva
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    datos = itin.datos_de_reserva(conn, conf_no)
    if not fila or not datos:
        conn.close()
        raise HTTPException(status_code=404, detail="No encontrado")
    guardadas = _json.loads(dict(fila)["filas_json"])
    actuales, _ = itin.construir_itinerario(datos)
    faltantes = itin.detectar_faltantes(guardadas, actuales)
    combinadas = itin.incorporar_faltantes(guardadas, faltantes)
    _guardar_itinerario(conn, conf_no, dict(fila)["nombre_bienvenida"], combinadas,
                        editado=1, aviso=None)
    conn.execute("UPDATE alerta SET resuelto = 1 WHERE tipo='ITINERARIO_DESACTUALIZADO' "
                 "AND mensaje LIKE ?", (f"%{conf_no}%",))
    conn.commit()
    conn.close()
    return {"status": "ok", "incorporadas": len(faltantes)}


@app.get("/api/reservas/{conf_no}/itinerario/pdf")
def descargar_itinerario(conf_no: str, user: dict = Depends(exige("reservas"))):
    conn = get_connection()
    conf_no = _est.ancla(conn, conf_no)   # un PDF por estadía, no por reserva
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
    datos = itin.datos_de_reserva(conn, conf_no)
    conn.close()
    if not datos:
        raise HTTPException(status_code=404, detail="Reserva no encontrada")
    if fila:
        d = dict(fila)
        buf = itin.generar_pdf_de_filas(d["nombre_bienvenida"] or datos["nombre_bienvenida"],
                                        _json.loads(d["filas_json"]), d.get("idioma") or "en")
    else:
        buf = itin.generar_pdf(datos)
    nombre = (datos["nombre_bienvenida"] or conf_no).replace(" ", "_").replace("&", "y")
    return Response(content=buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="Itinerary_{nombre}.pdf"'})


@app.get("/api/grupos")
def grupos_del_sistema(if_none_match: str = Header(None), user: dict = Depends(exige(
        "dashboard", "reservas", "agenda", "transporte", "amenidades", "restaurantes",
        "resumen", "publicacion"))):
    """Qué reservas viajan juntas, para marcarlo donde se vea la habitación.

    Es informativo: una sola consulta, indexada por número de reserva, que cada pantalla
    usa para poner la etiqueta de grupo en sus filas. Así no hay que agregar el dato a
    cada endpoint, y todas las pantallas dicen lo mismo.

    Alcanza con tener acceso a cualquiera de las pantallas que muestran habitaciones,
    porque son las que ponen la etiqueta. Devuelve nombres de huéspedes, así que no se
    deja con solo tener sesión: alguien con acceso únicamente a Analítica o a Catálogo
    no tiene por qué leer la lista de reservas.

    VA CON ETIQUETA, Y ESTO ES LO QUE AHORRA. La pantalla la vuelve a pedir cada vez que
    alguien toca el menú —a propósito: una importación nueva puede haber ligado
    habitaciones y la etiqueta tiene que salir al instante—. Pero son 45 KB, y de un
    clic al siguiente casi nunca cambia nada. Con la etiqueta se sigue preguntando
    siempre y solo se baja cuando de verdad cambió.
    """
    import grupos as _grupos
    conn = get_connection()
    try:
        return _sin_volver_a_bajarlo(_grupos.resumen(conn), if_none_match)
    finally:
        conn.close()


@app.get("/api/itinerarios/estados")
def estados_itinerarios(desde: str = None, hasta: str = None, user: dict = Depends(exige("reservas"))):
    """Estado del itinerario de cada reserva, para pintarlo en la lista de Reservas."""
    conn = get_connection()
    q = "SELECT conf_no, editado, aviso_cambios, idioma FROM itinerario"
    filas = {r["conf_no"]: dict(r) for r in conn.execute(q).fetchall()}
    conn.close()
    return filas


import qr_huesped as qrh
import publicador as pub
from fastapi.responses import HTMLResponse


def _pagina_huesped(room_no: str):
    """Arma la página del huésped de esa habitación.

    Quien puede verla se decide en las rutas de abajo; aquí solo se construye.
    """
    conn = get_connection()
    reserva = qrh.ocupante_actual(conn, room_no)
    filas, nombre, idioma_pag = [], "", "en"
    if reserva:
        # EL QR DE LA 8 ENSEÑA LA ESTADÍA ENTERA, no solo la mitad que se vive ahí. El
        # huésped que se mudó escanea el código de su cuarto nuevo y tiene que seguir
        # viendo sus tours de los primeros días y su día de salida. Ver estadias.py.
        it = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?",
                          (_est.ancla(conn, reserva["conf_no"]),)).fetchone()
        if it:
            d = dict(it)
            filas = _json.loads(d["filas_json"])
            nombre = d["nombre_bienvenida"] or ""
            idioma_pag = d.get("idioma") or "en"
        else:
            datos = itin.datos_de_reserva(conn, reserva["conf_no"])
            if datos:
                filas, _ = itin.construir_itinerario(datos)
                nombre = datos["nombre_bienvenida"]
    # Los restaurantes se calculan aquí mismo, así el huésped ve la distribución
    # vigente aunque haya cambiado hoy. Por eso no van en el PDF impreso.
    comidas = pub.comidas_de(conn, reserva, idioma_pag) if reserva else None
    conn.close()
    import catalogo_itinerario as _cat
    html = qrh.pagina_huesped_html(reserva, filas, nombre,
                                   _cat.HORARIOS_LODGE, _cat.WHATSAPP_RECEPCION,
                                   room_no=room_no, idioma=idioma_pag, comidas=comidas)
    return HTMLResponse(content=html)


@app.get("/i/{room_no}", response_class=HTMLResponse)
def itinerario_publico(room_no: str):
    """Página que ve el huésped al escanear el QR de su habitación.

    NO requiere iniciar sesión: es la única parte pública del sistema, y solo
    muestra el itinerario de quien ocupa esa habitación hoy — ningún otro dato.

    Si están activados los enlaces con código, esta dirección corta deja de servir:
    de nada valdría el código secreto si bastara con quitarlo de la dirección para
    ver el itinerario de cualquier otro cuarto.
    """
    if pub.cargar_config().get("enlaces_con_codigo"):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    return _pagina_huesped(room_no)


@app.get("/i/{room_no}/{token}", response_class=HTMLResponse)
def itinerario_publico_con_codigo(room_no: str, token: str):
    """Misma página, cuando están activados los enlaces con código secreto.

    Sirve para que un huésped no pueda adivinar el enlace de otra habitación
    cambiando el número en la dirección.
    """
    conn = get_connection()
    esperado = pub.token_habitacion(conn, room_no)
    conn.close()
    if not secrets.compare_digest(token, esperado):
        raise HTTPException(status_code=404, detail="Enlace no válido")
    return _pagina_huesped(room_no)


# AQUÍ ESTABAN /api/qr/config (leer y guardar), /api/qr/hoja y /api/qr/estado.
#
# ERAN LA GENERACIÓN ANTERIOR DE LO DE ABAJO. Cuando los códigos QR y la publicación del
# itinerario se juntaron en una sola pantalla, estas cuatro direcciones quedaron
# duplicadas: /api/publicacion/estado, /api/publicacion/config y /api/publicacion/qr
# hacen lo mismo, y son las que llama la pantalla. Ninguna pantalla llamaba a estas.
#
# No era solo peso muerto: /api/qr/config GUARDABA la misma configuración que la de
# publicación, pero sin pasar por 'enlaces_con_codigo'. Dos puertas que escriben el mismo
# archivo con reglas distintas es la clase de cosa que un día deja los QR impresos
# apuntando a una página que ya no abre.


@app.get("/api/publicacion/estado")
def publicacion_estado(fecha: str = None, filtro: str = "todas",
                       user: dict = Depends(exige("publicacion"))):
    """Qué muestra el código QR de cada habitación.

    Ya no hay estados de publicación: la página se arma en el momento en que el
    huésped escanea su código, así que siempre refleja lo que hay en el sistema.
    Esta lista sirve para revisar y para ver los movimientos de una fecha.

    filtro: 'todas' | 'movimiento' (entran o salen ese día) | 'con_huesped'
    """
    conn = get_connection()
    cfg = pub.cargar_config()
    por_hab = {h["room_no"]: h for h in pub.estado_por_habitacion(conn)}
    hoy = fecha or reloj.hoy().isoformat()
    y, m, d = hoy.split("-")
    dd = f"{d}-{m}-{y[2:]}"

    detalle = []
    for room in cfg.get("habitaciones") or []:
        h = por_hab.get(room, {})
        r = qrh.ocupante_actual(conn, room, hoy)
        movimiento = None
        if r:
            if r["arr_date"] == dd:
                movimiento = "ENTRA"
            elif r["dep_date"] == dd:
                movimiento = "SALE"
            elif sql_fecha_py(r["arr_date"]) > hoy:
                movimiento = "PROXIMO"
            else:
                movimiento = "EN_CASA"
        detalle.append({
            "room_no": room, "url": h.get("url", ""),
            "huesped": r["nombre_principal"] if r else None,
            "conf_no": r["conf_no"] if r else None,
            "arr_date": r["arr_date"] if r else None,
            "dep_date": r["dep_date"] if r else None,
            "movimiento": movimiento,
            "idioma": h.get("idioma", "en"), "editado": h.get("editado", False),
        })

    if filtro == "movimiento":
        detalle = [x for x in detalle if x["movimiento"] in ("ENTRA", "SALE")]
    elif filtro == "con_huesped":
        detalle = [x for x in detalle if x["huesped"]]

    conn.close()
    return {
        "fecha": hoy, "filtro": filtro,
        "base_url": cfg.get("base_url", ""),
        "habitaciones": cfg.get("habitaciones") or [],
        "enlaces_con_codigo": bool(cfg.get("enlaces_con_codigo")),
        "configurado": pub.esta_configurado(),
        "detalle": detalle,
        "resumen": {"habitaciones": len(por_hab),
                    "con_huesped": sum(1 for x in por_hab.values() if x["huesped"]),
                    "sin_ocupante": sum(1 for x in por_hab.values() if not x["huesped"])},
    }


@app.post("/api/publicacion/config")
async def publicacion_config(payload: dict, user: dict = Depends(current_user)):
    """Dirección por la que se alcanza el sistema y habitaciones del hotel.

    Ya no hace falta cuenta externa, Site ID ni token de acceso: los itinerarios los
    sirve este mismo programa cuando el huésped escanea su código.
    """
    auth.requiere_permiso(user, "publicacion")
    # Se pasa tal cual lo que llegue: lo que el formulario no mande se queda como
    # estaba. Antes un guardado incompleto borraba la lista de habitaciones.
    cfg = pub.guardar_config({
        "base_url": payload.get("base_url"),
        "habitaciones": payload.get("habitaciones"),
        "enlaces_con_codigo": payload.get("enlaces_con_codigo"),
    })
    return {"status": "ok", "configurado": pub.esta_configurado(),
            "habitaciones": cfg.get("habitaciones")}


@app.get("/api/publicacion/qr")
def publicacion_qr(user: dict = Depends(exige("publicacion"))):
    """Hoja imprimible con el QR de cada habitación. Se imprime una sola vez:
    el enlace de cada habitación no cambia nunca."""
    conn = get_connection()
    cfg = pub.cargar_config()
    if not cfg.get("base_url"):
        conn.close()
        raise HTTPException(status_code=400, detail="Primero configura la dirección del sitio")
    pares = [(room, pub.url_habitacion(conn, room)) for room in cfg.get("habitaciones", [])]
    conn.close()
    buf = qrh.hoja_qr_pdf_urls(pares)
    return Response(content=buf.getvalue(), media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="Codigos_QR_habitaciones.pdf"'})


# AQUÍ ESTABA /api/publicacion/vista-previa/{habitación}, para que recepción viera la
# página del huésped saltándose el código secreto. No la llamaba nadie, y resultó que no
# hace falta: el botón «Ver» de cada fila abre la MISMA página por el enlace de verdad
# —el que lleva impreso el código QR, con su código secreto si está activado—, que
# además es mejor prueba, porque comprueba el enlace que el huésped va a usar.


@app.get("/api/buscar")
def buscar(q: str, user: dict = Depends(exige("reservas"))):
    """Busca por nombre de huésped, número de habitación o número de reserva.
    Pensado para el mostrador: se escribe cualquier dato y aparece la reserva."""
    termino = (q or "").strip()
    # Se permite 1 carácter solo si es un número (para buscar habitación 5, 7...);
    # para texto se piden 2 para no devolver media lista.
    if len(termino) < 2 and not termino.isdigit():
        return {"resultados": [], "mensaje": "Escribe al menos 2 caracteres"}

    conn = get_connection()
    like = f"%{termino}%"
    # Las habitaciones se guardan con cero adelante ("05"), pero el usuario puede
    # escribir "5" o "05". Se comparan ambas formas.
    es_numero = termino.strip().isdigit()
    num_hab = termino.strip().zfill(2) if es_numero else termino.strip()
    # Se ordena por relevancia: primero la habitación exacta, luego el nombre del
    # titular, después los acompañantes y por último el número de reserva. Sin esto,
    # buscar "26" devolvía reservas cuyo número contenía 26 antes que la habitación 26.
    filas = conn.execute(
        f"""SELECT DISTINCT r.conf_no, r.room_no, r.nombre_principal, r.arr_date, r.dep_date,
                   r.adl, r.chl, r.res_status, r.punto_entrada, r.punto_salida,
                   CASE
                     WHEN r.room_no = ? THEN 1
                     WHEN r.nombre_principal LIKE ? COLLATE NOCASE THEN 2
                     WHEN EXISTS (SELECT 1 FROM huesped h2 WHERE h2.conf_no = r.conf_no
                                  AND h2.nombre_completo LIKE ? COLLATE NOCASE) THEN 3
                     ELSE 4
                   END AS relevancia
            FROM reserva r
            LEFT JOIN huesped h ON h.conf_no = r.conf_no
            WHERE r.nombre_principal LIKE ? COLLATE NOCASE
               OR h.nombre_completo LIKE ? COLLATE NOCASE
               OR r.conf_no LIKE ?
               OR r.room_no = ?
            ORDER BY relevancia, {sql_fecha('r.arr_date')} DESC
            LIMIT 40""",
        (num_hab, like, like, like, like, like, num_hab),
    ).fetchall()

    # Los acompañantes y la cuenta de tours de los 40 resultados, en dos consultas en vez
    # de dos por resultado (eran hasta 80 por búsqueda, y la búsqueda se dispara mientras
    # se teclea). El orden de los acompañantes se conserva: 'id' es el rowid de huesped,
    # que es el orden en que los devolvía la consulta de una sola reserva.
    confs_res = [dict(f)["conf_no"] for f in filas]
    acomp_por_conf = agrupar_por(
        conn,
        """SELECT conf_no, nombre_completo FROM huesped
           WHERE conf_no IN ({marcas}) ORDER BY id""", confs_res)
    tours_por_conf = {}
    for lote in en_lotes(confs_res):
        marcas = ",".join("?" * len(lote))
        for x in conn.execute(
            f"""SELECT conf_no, COUNT(*) c FROM tour_asignado
                WHERE conf_no IN ({marcas}) GROUP BY conf_no""", lote).fetchall():
            tours_por_conf[x["conf_no"]] = x["c"]

    hoy = reloj.hoy()
    resultados = []
    for f in filas:
        d = dict(f)
        acompanantes = [x["nombre_completo"] for x in acomp_por_conf.get(d["conf_no"], [])]
        tours = tours_por_conf.get(d["conf_no"], 0)

        # Estado respecto a hoy, para ubicar rápido de qué reserva se trata
        def a_fecha(dd):
            try:
                p = dd.split("-")
                return datetime.date(2000 + int(p[2]), int(p[1]), int(p[0]))
            except (ValueError, AttributeError, IndexError):
                return None
        llega, sale = a_fecha(d["arr_date"]), a_fecha(d["dep_date"])
        if d["res_status"] == "CANCELADA":
            estado = "Cancelada"
        elif sale and sale < hoy:
            estado = "Ya salió"
        elif llega and llega > hoy:
            estado = "Por ingresar"
        elif llega == hoy:
            estado = "Entra hoy"
        elif sale == hoy:
            estado = "Sale hoy"
        else:
            estado = "En casa"

        resultados.append({**d, "pax": d["adl"] + d["chl"], "tours": tours,
                           "acompanantes": acompanantes, "estado_estadia": estado})
    conn.close()
    return {"resultados": resultados, "total": len(resultados)}


@app.get("/api/agenda/conflictos")
def agenda_conflictos(fecha: str = None, user: dict = Depends(exige("dashboard", "agenda"))):
    """Guías o botes asignados a dos salidas que coinciden en horario."""
    return {"conflictos": detectar_conflictos_asignacion(fecha)}


@app.get("/api/agenda/disponibilidad")
def agenda_disponibilidad(fecha: str, tour_codigo: str = None, excluir_id: int = None,
                          user: dict = Depends(exige("agenda"))):
    """Quién está libre y quién ocupado en el horario de ese tour, para asignar sin
    tener que revisarlo mentalmente."""
    conn = get_connection()
    horario = (None, None)
    if tour_codigo:
        t = conn.execute(
            "SELECT horario_inicio, horario_fin FROM tour_catalogo WHERE codigo = ?",
            (tour_codigo,)).fetchone()
        if t:
            horario = (t["horario_inicio"], t["horario_fin"])
    todos_guias = [dict(g)["nombre"] for g in conn.execute(
        "SELECT nombre FROM guia WHERE activo = 1 ORDER BY nombre")]
    todos_botes = [dict(b)["nombre"] for b in conn.execute(
        "SELECT nombre FROM bote WHERE activo = 1 AND gestionado_por_hotel = 1 ORDER BY nombre")]
    conn.close()

    ocupados = guias_ocupados(fecha, horario[0], horario[1], excluir_id)
    return {
        "fecha": fecha, "tour_codigo": tour_codigo,
        "horario": f"{horario[0] or '?'}–{horario[1] or '?'}",
        "guias_libres": [g for g in todos_guias if g not in ocupados["guias_ocupados"]],
        "guias_ocupados": ocupados["guias_ocupados"],
        "botes_libres": [b for b in todos_botes if b not in ocupados["botes_ocupados"]],
        "botes_ocupados": ocupados["botes_ocupados"],
    }


@app.get("/api/pendientes-manana")
def pendientes_manana(fecha: str = None, user: dict = Depends(exige("dashboard"))):
    """Lo que falta asignar para la operación del día siguiente. Se cuenta solo el día
    relevante, no el mes: '3 tours de mañana sin guía' es útil, '74 del mes' es ruido."""
    objetivo = fecha or (reloj.hoy() + datetime.timedelta(days=1)).isoformat()
    conn = get_connection()
    filas = [dict(r) for r in conn.execute(
        """SELECT ta.id, ta.tour_codigo, ta.grupo_operativo, ta.guia_nombre, ta.bote_nombre,
                  ta.pax, ta.es_privado, ta.conf_no,
                  tc.horario_inicio, tc.requiere_bote, r.room_no, r.nombre_principal
           FROM tour_asignado ta
           JOIN reserva r ON r.conf_no = ta.conf_no
           LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.fecha = ? AND r.res_status != 'CANCELADA'
           ORDER BY tc.horario_inicio""", (objetivo,)).fetchall()]
    conn.close()

    # Se agrupa por salida (tour + modalidad + grupo), que es la unidad que lleva guía y
    # bote. Una salida privada va además por reserva: va sola, por definición.
    salidas = {}
    for f in filas:
        priv = 1 if f["es_privado"] else 0
        k = (f["tour_codigo"], priv, f["grupo_operativo"],
             f["conf_no"] if priv else "")
        if k not in salidas:
            salidas[k] = {"tour_codigo": f["tour_codigo"], "grupo": f["grupo_operativo"],
                          "privado": bool(priv),
                          "horario": f["horario_inicio"], "guia": f["guia_nombre"],
                          "bote": f["bote_nombre"],
                          "requiere_bote": bool(f["requiere_bote"]),
                          "pax": 0, "habitaciones": []}
        salidas[k]["pax"] += f["pax"] or 0
        salidas[k]["habitaciones"].append(f["room_no"])
    lista = list(salidas.values())
    return {
        "fecha": objetivo,
        "salidas": lista,
        "total_salidas": len(lista),
        "sin_guia": [s for s in lista if not s["guia"]],
        # UN TOUR TERRESTRE NO FALTA DE BOTE. Una caminata por los senderos del lodge no
        # lleva ninguno, y contarla aquí ponía en amarillo el aviso de la tarde anterior
        # todos los días: cuando un aviso sale siempre, se deja de mirar y el día que
        # falta un bote de verdad pasa igual de desapercibido.
        "sin_bote": [s for s in lista if s["requiere_bote"] and not s["bote"]],
        "conflictos": detectar_conflictos_asignacion(objetivo),
    }


# ---------------------------------------------------------------------------
# Restaurantes
# ---------------------------------------------------------------------------

def _administradores_activos(conn):
    """Cuántos usuarios activos pueden administrar usuarios.

    Si llegara a cero, nadie podría volver a dar permisos ni crear cuentas, y habría
    que entrar a la base de datos a mano. Por eso todo cambio que pueda dejarlo en cero
    se deshace antes de confirmarse.
    """
    filas = conn.execute("SELECT rol, permisos_json FROM usuario WHERE activo = 1").fetchall()
    return sum(1 for f in filas if auth.puede(dict(f), "usuarios", escribir=True))


def _sin_dejar_sin_administrador(conn, que_paso):
    """Deshace el cambio si dejó al sistema sin nadie que administre usuarios."""
    if _administradores_activos(conn) == 0:
        conn.rollback()
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=(f"No se puede {que_paso}: quedaría sin ningún usuario capaz de "
                    "administrar usuarios, y nadie podría volver a dar permisos."))


def _perfiles_guardados(conn):
    filas = conn.execute(
        "SELECT nombre, permisos_json FROM perfil_permisos ORDER BY nombre").fetchall()
    salida = {}
    for f in filas:
        try:
            salida[f["nombre"]] = _json.loads(f["permisos_json"])
        except (ValueError, TypeError):
            continue
    return salida


@app.get("/api/permisos/catalogo")
def permisos_catalogo(user: dict = Depends(exige("usuarios"))):
    """Pantallas disponibles y perfiles guardados, para la pantalla de Usuarios."""
    conn = get_connection()
    try:
        return {"pantallas": [{"clave": k, "nombre": n} for k, n in auth.PANTALLAS],
                "perfiles": _perfiles_guardados(conn),
                "administradores": _administradores_activos(conn)}
    finally:
        conn.close()


@app.post("/api/permisos/perfiles")
def guardar_perfil(payload: dict, user: dict = Depends(exige("usuarios", escribir=True))):
    """Guarda un perfil de permisos con el nombre que le ponga el hotel.

    Sirve para no marcar trece pantallas cada vez: se arma una combinación una sola vez
    ("Salonero", "Housekeeping") y después se aplica a quien haga falta.
    """
    nombre = (payload.get("nombre") or "").strip()
    if not nombre:
        raise HTTPException(status_code=400, detail="Ponle un nombre al perfil")
    if len(nombre) > 40:
        raise HTTPException(status_code=400, detail="El nombre del perfil es muy largo")
    permisos = auth.limpiar_permisos(payload.get("permisos"))
    if not permisos:
        raise HTTPException(status_code=400,
                            detail="El perfil no tiene ninguna pantalla marcada")
    conn = get_connection()
    conn.execute(
        """INSERT INTO perfil_permisos (nombre, permisos_json) VALUES (?,?)
           ON CONFLICT(nombre) DO UPDATE SET permisos_json = excluded.permisos_json""",
        (nombre, _json.dumps(permisos, ensure_ascii=False)))
    conn.commit()
    conn.close()
    return {"status": "ok", "nombre": nombre, "permisos": permisos}


@app.delete("/api/permisos/perfiles/{nombre}")
def borrar_perfil(nombre: str, user: dict = Depends(exige("usuarios", escribir=True))):
    """Borra un perfil. No toca a los usuarios que ya lo tenían aplicado."""
    conn = get_connection()
    conn.execute("DELETE FROM perfil_permisos WHERE nombre = ?", (nombre,))
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/usuarios/{usuario_id}/editar")
async def editar_usuario(usuario_id: int, payload: dict,
                         user: dict = Depends(exige("usuarios", escribir=True))):
    """Cambia el nombre de usuario, el nombre completo o el rol de una cuenta.

    El rol es solo una etiqueta, así que cambiarlo no altera lo que la persona puede
    hacer: eso está en su rejilla de permisos.
    """
    conn = get_connection()
    actual = conn.execute("SELECT * FROM usuario WHERE id = ?", (usuario_id,)).fetchone()
    if not actual:
        conn.close()
        raise HTTPException(status_code=404, detail="Ese usuario no existe")

    campos, valores = [], []
    if payload.get("username") is not None:
        nuevo = (payload["username"] or "").strip()
        if not nuevo or " " in nuevo:
            conn.close()
            raise HTTPException(status_code=400, detail="El usuario no puede ir vacío ni llevar espacios")
        repetido = conn.execute(
            "SELECT id FROM usuario WHERE username = ? COLLATE NOCASE AND id != ?",
            (nuevo, usuario_id)).fetchone()
        if repetido:
            conn.close()
            raise HTTPException(status_code=400, detail="Ya existe otro usuario con ese nombre")
        campos.append("username = ?")
        valores.append(nuevo)
    if payload.get("nombre_completo") is not None:
        nombre = (payload["nombre_completo"] or "").strip()
        if not nombre:
            conn.close()
            raise HTTPException(status_code=400, detail="El nombre completo no puede ir vacío")
        campos.append("nombre_completo = ?")
        valores.append(nombre)
    if payload.get("rol") is not None:
        if payload["rol"] not in ("recepcion", "gerencia", "staff"):
            conn.close()
            raise HTTPException(status_code=400, detail="Rol inválido")
        campos.append("rol = ?")
        valores.append(payload["rol"])

    if not campos:
        conn.close()
        return {"status": "ok", "sin_cambios": True}

    conn.execute(f"UPDATE usuario SET {', '.join(campos)} WHERE id = ?", (*valores, usuario_id))
    _sin_dejar_sin_administrador(conn, "cambiar este usuario")
    conn.commit()
    conn.close()
    return {"status": "ok"}


@app.post("/api/usuarios/{user_id}/permisos")
def guardar_permisos(user_id: int, payload: dict,
                     user: dict = Depends(exige("usuarios", escribir=True))):
    """Define a qué pantallas entra un usuario y si puede modificar en ellas."""
    limpios = auth.limpiar_permisos(payload.get("permisos"))
    # Quitarse a uno mismo el permiso de administrar usuarios deja la pantalla cerrada
    # en el acto y hay que pedirle a otra persona que lo devuelva. Es un tropiezo fácil
    # y sin ninguna ventaja, así que no se permite.
    if user_id == user["id"] and limpios.get("usuarios") != "escribir":
        raise HTTPException(
            status_code=400,
            detail=("No puedes quitarte a ti mismo el permiso de administrar usuarios. "
                    "Pídele a otra persona con ese permiso que lo haga."))
    conn = get_connection()
    conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                 (_json.dumps(limpios, ensure_ascii=False) if limpios else None, user_id))
    _sin_dejar_sin_administrador(conn, "guardar estos permisos")
    conn.commit()
    conn.close()
    return {"status": "ok", "permisos": limpios}


@app.get("/api/restaurantes")
def restaurantes_dia(fecha: str, user: dict = Depends(exige("restaurantes"))):
    """Distribución de almuerzo y cena de esa fecha, con las alergias de quien come."""
    import restaurantes as rest
    conn = get_connection()
    try:
        rest.congelar_dias_pasados(conn)
        datos = rest.distribuir(conn, fecha)
        # Las restricciones alimentarias se calculan AQUÍ y no dentro de distribuir(),
        # a propósito: distribuir() también lo usa la página que ve el huésped al
        # escanear su QR, una vez por cada noche de su estadía. Meterle esta consulta
        # ahí le cargaría al huésped un trabajo que solo le sirve a la cocina.
        #
        # Se reutiliza la lista de comensales que distribuir() ya calculó, así que esto
        # no vuelve a leer las reservas: es una sola consulta más.
        comen = datos["cena"]["terra_kitchen"] + datos["cena"]["bar_el_bosque"]
        datos["restricciones"] = rest.restricciones_del_dia(conn, fecha, comen)
        # Y las que alguien quitó a mano, para poder devolverlas. Van aparte y no se
        # cuentan como alergias del día: quitarlas fue una decisión, y volver a
        # enseñarlas en la lista principal la desharía sola.
        #
        # Existe porque quitar es fácil de hacer por equivocación —el lodge borró las de
        # un día creyendo que estaban duplicadas— y una alergia perdida sin forma de
        # recuperarla es de las cosas caras de esta pantalla.
        datos["restricciones_quitadas"] = rest.restricciones_del_dia(
            conn, fecha, comen, solo_quitadas=True)
        # EL DESAYUNO VIVE AQUÍ, no en el Resumen. Lo movió el lodge, y es su sitio: el
        # desayuno es una comida, y esta es la pantalla del comedor. En el Resumen era un
        # número que nadie podía usar para nada —ahí no se sirve a nadie— y aquí es la
        # lista con la que el salón va marcando quién ya bajó.
        #
        # La cuenta es la MISMA función que usa el Resumen para su total y para la hoja
        # del día: ver desayunos_del_dia.
        datos["desayunos"] = desayunos_del_dia(conn, fecha)
        datos["pax_desayunos"] = sum((x["adl"] or 0) + (x["chl"] or 0)
                                     for x in datos["desayunos"])
        # Y LA CENA IGUAL. Lo pidió el lodge: «para los botones de cenas de ambos
        # restaurantes colocquemos la función de los check al igual que en los total de
        # desayunos, para llevar el control de quién ya vino a cenar y las reservas
        # faltantes».
        #
        # La marca se le pone AQUÍ a las listas que ya calculó distribuir() —no es una
        # consulta más por restaurante— y por la misma función que el desayuno, así que
        # las tres listas no pueden contar de formas distintas.
        #
        # El comedor del staff entra también: son gente que viene a comer, y dejarlo
        # fuera haría que una habitación movida ahí perdiera su marca al mirarla.
        rest.marcar_quien_ya_vino(
            conn, fecha,
            [datos["cena"]["terra_kitchen"], datos["cena"]["bar_el_bosque"],
             datos["cena"]["comedor_staff"]],
            "CENA")
        # Y EL ALMUERZO, con el mismo control. Lo pidió el lodge: «en la sección de
        # almuerzos agregar la casilla para poner el check de asistencia así como en los
        # módulos de cena». Entran también el staff y Tortuga, por lo mismo que en la
        # cena: una habitación movida ahí no puede perder su marca.
        rest.marcar_quien_ya_vino(
            conn, fecha,
            [datos["almuerzo"]["terra_kitchen"], datos["almuerzo"]["bar_el_bosque"],
             datos["almuerzo"]["comedor_staff"], datos["almuerzo"].get("tortuga")],
            "ALMUERZO")
    finally:
        conn.close()
    return datos


@app.post("/api/restaurantes/servido")
def restaurantes_marcar_servido(payload: dict,
                                user: dict = Depends(exige("restaurantes",
                                                           escribir=True))):
    """Marca (o desmarca) que una habitación ya vino a comer.

    Lo pidió el lodge primero para el desayuno —«una cajita para agregar un check al lado
    de cada habitación para indicar que esa reserva ya desayunó y el salón lleve un
    control»— y después para las dos cenas, con las mismas palabras: «para llevar el
    control de quién ya vino a cenar y las reservas faltantes».

    UN SOLO ENDPOINT para las dos, con la comida en el cuerpo. Dos endpoints serían dos
    sitios donde comprobar el permiso, dos donde validar la reserva y dos donde arreglar
    el día que haga falta deshacer o registrar algo más.
    """
    import restaurantes as rest
    fecha = (payload.get("fecha") or "").strip()
    conf_no = str(payload.get("conf_no") or "").strip()
    servido = payload.get("servido")
    servido = True if servido is None else bool(servido)
    if not fecha or not conf_no:
        raise HTTPException(status_code=400, detail="Faltan la fecha o la reserva.")
    try:
        comida = rest._comida_valida(payload.get("comida") or "DESAYUNO")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    conn = get_connection()
    try:
        if not conn.execute("SELECT 1 FROM reserva WHERE conf_no = ?",
                            (conf_no,)).fetchone():
            raise HTTPException(status_code=404, detail="No existe esa reserva")
        servidos = rest.marcar_servido(conn, fecha, conf_no, comida, servido,
                                       user.get("usuario"))
    finally:
        conn.close()
    return {"status": "ok", "comida": comida, "servido": servido, "servidos": servidos}


@app.post("/api/restaurantes/desayuno")
def restaurantes_marcar_desayuno(payload: dict,
                                 user: dict = Depends(exige("restaurantes",
                                                            escribir=True))):
    """La dirección vieja del check del desayuno. Hace lo mismo que la de arriba.

    Se mantiene porque la pantalla se guarda en el teléfono —hay un service worker— y un
    aparato que todavía tenga la versión anterior en caché seguiría llamando aquí. Marcar
    un desayuno y que no se guarde es justo la forma de fallar que este control existe
    para evitar: el salón daría la lista por buena.
    """
    return restaurantes_marcar_servido({**(payload or {}), "comida": "DESAYUNO"},
                                       user=user)


@app.post("/api/amenidades/{amenidad_id}/devolver")
def devolver_amenidad(amenidad_id: int,
                      user: dict = Depends(exige("amenidades", "restaurantes",
                                                 escribir=True))):
    """Deshace un «quitar»: la amenidad vuelve a la hoja.

    Solo se puede devolver lo que se quitó marcándolo, que es todo lo que venía de una
    fuente. Lo agregado a mano se borra de verdad al quitarlo y no hay nada que devolver
    —se vuelve a escribir, que para eso está el botón de agregar—.
    """
    conn = get_connection()
    try:
        fila = conn.execute(
            "SELECT id, oculta FROM amenidad_tarea WHERE id = ?", (amenidad_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No encontrado")
        conn.execute("UPDATE amenidad_tarea SET oculta = 0 WHERE id = ?", (amenidad_id,))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok"}


@app.post("/api/restaurantes/restriccion/{amenidad_id}/estado")
async def restaurantes_marcar_restriccion(
        amenidad_id: int, payload: dict,
        user: dict = Depends(exige("restaurantes", "amenidades", escribir=True))):
    """Marca una restricción alimentaria como atendida, desde la pantalla de Restaurantes.

    POR QUÉ NO SE USA /api/amenidades/{id}/estado: ese endpoint exige permiso de escritura
    en Amenidades, y quien está montando las mesas puede tener solo Restaurantes —un
    perfil de salonero, por ejemplo—. Con el endpoint de Amenidades vería la alergia en su
    pantalla y no podría tocarla, que es exactamente lo que pasaba.

    POR QUÉ NO SE AMPLÍA EL OTRO en vez de crear este: ampliarlo dejaría a un usuario de
    solo Restaurantes marcando cualquier amenidad —sofás cama, cunas, decoraciones— desde
    la API. Aquí se comprueba que la amenidad SEA una restricción alimentaria antes de
    tocarla, así que el permiso queda acotado a lo que esa persona sí maneja.
    """
    estado = (payload or {}).get("estado")
    if estado not in ("PENDIENTE", "HECHA"):
        raise HTTPException(status_code=400, detail="Estado inválido")

    import restaurantes as rest
    conn = get_connection()
    try:
        fila = conn.execute(
            "SELECT id, amenidad, tarea, detalle FROM amenidad_tarea WHERE id = ?",
            (amenidad_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="No existe esa amenidad")
        if not rest.es_restriccion_alimentaria(fila["amenidad"], fila["tarea"],
                                              fila["detalle"]):
            raise HTTPException(
                status_code=403,
                detail=("Desde Restaurantes solo se pueden marcar las restricciones "
                        "alimentarias. El resto se maneja en Amenidades."))
        # Se marcan TODOS los departamentos, no solo la columna de resumen. Si se tocara
        # nada más 'amenidad_tarea.estado', la próxima vez que alguien marcara algo en
        # Amenidades el estado general se recalcularía desde los departamentos —que
        # seguirían pendientes— y esta marca se desharía sola. Una alergia que se
        # "desmarca" sin que nadie la toque es exactamente lo que no puede pasar.
        conn.execute("UPDATE amenidad_area SET estado = ? WHERE amenidad_id = ?",
                     (estado, amenidad_id))
        conn.execute("UPDATE amenidad_tarea SET estado = ? WHERE id = ?",
                     (estado, amenidad_id))
        conn.commit()
    finally:
        conn.close()
    return {"status": "ok", "estado": estado}


@app.post("/api/restaurantes/cambiar")
def restaurantes_cambiar(payload: dict, user: dict = Depends(current_user)):
    """Cambia de restaurante a una reserva en una fecha concreta.

    Si la reserva va en grupo, se lleva al grupo entero: el reparto automático no separa
    a un grupo y el cambio a mano tampoco debe hacerlo. Mandar `solo_esta` mueve
    únicamente esa reserva. La regla está en restaurantes.mover_grupo.

    Se permite aunque el restaurante quede por encima de su tope: recepción sabe si la
    cocina puede absorberlo, pero el sistema lo advierte.
    """
    auth.requiere_permiso(user, "restaurantes")
    import restaurantes as rest
    fecha = payload.get("fecha")
    conf_no = payload.get("conf_no")
    comida = (payload.get("comida") or "CENA").upper()
    restaurante = payload.get("restaurante")
    # El comedor del staff es un destino válido como los otros dos: ver restaurantes.STAFF.
    if not (fecha and conf_no and restaurante in rest.RESTAURANTES):
        raise HTTPException(status_code=400, detail="Faltan datos o el restaurante no es válido")
    # Y NO TODO DESTINO VALE PARA TODA COMIDA: Tortuga es solo de almuerzo. Se rechaza
    # aquí y no solo escondiendo el botón, porque un botón escondido no impide una
    # petición — y una cena en un sitio que no participa del equilibrio sacaría pax de la
    # cuenta sin que nadie lo note, que es el error que el comedor del staff vino a
    # arreglar. Ver restaurantes.DESTINOS_POR_COMIDA.
    if not rest.destino_valido(restaurante, comida):
        raise HTTPException(
            status_code=400,
            detail=(f"A {restaurante} solo se le asignan almuerzos. "
                    "La cena se reparte entre Terra Kitchen y Bar el Bosque."))

    conn = get_connection()
    aplicadas, excepciones = rest.mover_grupo(
        conn, fecha, conf_no, comida, restaurante,
        solo_esta=bool(payload.get("solo_esta")),
        motivo=payload.get("motivo") or "solicitud del huésped")
    conn.commit()
    datos = rest.distribuir(conn, fecha)
    conn.close()

    # El itinerario del huésped cambió, así que se republica el sitio del QR. Una sola
    # vez para todo el grupo: es un trabajo caro y el resultado es el mismo.
    _publicar_en_segundo_plano()

    # El aviso mira el restaurante al que se movió. Antes solo miraba Terra Kitchen, así
    # que llevar un grupo de doce a Bar el Bosque podía pasarse de sus 45 en silencio —y
    # moviendo grupos enteros eso deja de ser un caso raro—.
    bloque = datos["cena"] if comida == "CENA" else datos["almuerzo"]
    if restaurante == rest.TERRA:
        pax, cap, donde = bloque["pax_tk"], bloque["cap_tk"], rest.TERRA
    else:
        pax, cap, donde = (bloque.get("pax_bosque"), bloque.get("cap_bosque"),
                           rest.BOSQUE)
    aviso = None
    if pax is not None and cap is not None and pax > cap:
        aviso = f"{donde} queda con {pax} pax y su tope es {cap}. Avisa a cocina."
    return {"status": "ok", "distribucion": datos, "aviso_capacidad": aviso,
            "grupo": aplicadas, "excepciones": excepciones}


@app.delete("/api/restaurantes/cambiar")
def restaurantes_quitar_cambio(fecha: str, conf_no: str, comida: str = "CENA",
                               user: dict = Depends(current_user)):
    """Deshace un cambio manual y devuelve la reserva a la asignación automática.

    SOLO ESA RESERVA. Las filas que sostienen la foto del día (congelado = 1) se quedan:
    quien no se tocó sigue donde está, que es justamente lo que se pidió. Para devolver
    la noche entera al reparto automático está el endpoint de abajo.
    """
    auth.requiere_permiso(user, "restaurantes")
    conn = get_connection()
    conn.execute(
        "DELETE FROM restaurante_cambio WHERE fecha=? AND conf_no=? AND comida=?",
        (fecha, conf_no, comida.upper()))
    conn.commit()
    conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok"}


@app.post("/api/reservas/{conf_no}/hora-del-bote")
def fijar_hora_del_bote(conf_no: str, tipo: str, fija: bool = True,
                        user: dict = Depends(exige("transporte", escribir=True))):
    """Dice que la hora escrita en la reserva ES la del bote, y no la de un vuelo.

    POR QUÉ LO DECIDE UNA PERSONA Y NO EL SISTEMA. Cuando la nota dice «LLEVAR A DRAKE
    BAY BOUTIQUE HOTEL, SALEN 11 AM» eso es un traslado acordado con otro operador: el
    bote sale a las 11, no a las 9. Pero el texto nombra «Drake», así que el sistema lo
    lee como la pista y le resta las dos horas del vuelo.

    No hay forma segura de distinguirlo solo. Se midió sobre la base del lodge:

      · Por palabras («hotel», «llevar a», «recoger»): de 5 notas vivas que las usan, 2
        no son traslados —«coordinar con ellos la salida del hotel» es una frase sobre
        la agencia—, así que adivinar por ahí manda el bote a la hora equivocada.
      · Por «no trae número de vuelo»: 32 salidas por Drake tienen hora y ningún número,
        y sus horas son las de Sansa (9:00, 10:20, 11:00, 12:50). Son vuelos a los que
        nadie les escribió el código. Con esa regla, 32 huéspedes llegarían tarde a la
        pista.

    Así que lo marca quien lo sabe, desde la columna de Hora de Transporte, y queda
    escrito. Es reversible: con fija=false vuelve a calcularse del vuelo.
    """
    if tipo not in ("entrada", "salida"):
        raise HTTPException(status_code=400, detail="El tipo es «entrada» o «salida».")
    conn = get_connection()
    existe = conn.execute("SELECT 1 FROM reserva WHERE conf_no = ?", (conf_no,)).fetchone()
    if not existe:
        conn.close()
        raise HTTPException(status_code=404, detail="No existe esa reserva")
    conn.execute(f"UPDATE reserva SET hora_{tipo}_fija = ? WHERE conf_no = ?",
                 (1 if fija else 0, conf_no))
    conn.commit()
    conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "fija": bool(fija)}


@app.post("/api/restaurantes/soltar")
def restaurantes_soltar(payload: dict, user: dict = Depends(current_user)):
    """Devuelve un día al reparto automático.

    Un movimiento manual deja la noche fijada tal como quedó: nadie más se reacomoda
    solo (ver restaurantes.fijar_el_resto). Esto suelta esa foto y vuelve a equilibrar,
    conservando los cambios que puso una persona — son decisiones, no foto.

    Existe para que fijar la noche no sea una puerta de un solo sentido.
    """
    auth.requiere_permiso(user, "restaurantes")
    import restaurantes as rest
    fecha = payload.get("fecha")
    if not fecha:
        raise HTTPException(status_code=400, detail="Falta la fecha")
    comida = (payload.get("comida") or "").upper() or None
    if comida and comida not in ("CENA", "ALMUERZO"):
        raise HTTPException(status_code=400, detail="La comida es CENA o ALMUERZO")
    conn = get_connection()
    soltadas = rest.soltar_el_reparto(conn, fecha, comida)
    conn.commit()
    datos = rest.distribuir(conn, fecha)
    conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok", "soltadas": soltadas, "distribucion": datos}


def _hora_guardada(conn, fecha, conf_no):
    fila = conn.execute("SELECT hora FROM restaurante_hora WHERE fecha=? AND conf_no=?",
                        (fecha, conf_no)).fetchone()
    return (dict(fila)["hora"] or None) if fila else None


def _guardar_hora_mesa(conn, fecha, conf_no, hora):
    """Guarda la hora de una mesa, o la borra si viene vacía.

    Vaciar la casilla en pantalla es quitar la reserva de mesa, así que se borra la
    fila en vez de dejarla en blanco: una hora vacía guardada y una hora sin poner
    tendrían que significar lo mismo, y guardándola ya no se sabría cuál es cuál.
    """
    if hora:
        conn.execute(
            """INSERT INTO restaurante_hora (fecha, conf_no, hora) VALUES (?,?,?)
               ON CONFLICT(fecha, conf_no) DO UPDATE SET hora = excluded.hora""",
            (fecha, conf_no, hora))
    else:
        conn.execute("DELETE FROM restaurante_hora WHERE fecha=? AND conf_no=?",
                     (fecha, conf_no))


@app.post("/api/restaurantes/hora")
def restaurantes_hora(payload: dict, user: dict = Depends(current_user)):
    """Hora reservada de la mesa. La registra el salonero en la mañana.

    Si la reserva viaja en grupo o en familia, la hora se le pone también al resto de
    las habitaciones del grupo que cenan esa noche: el reparto ya las sienta juntas,
    así que ponerle la hora a una y dejar las otras en blanco solo servía para que la
    cocina viera cuatro mesas donde hay una. Borrar la hora se propaga igual.

    Lo único que no se toca es la habitación a la que alguien le puso a mano una hora
    distinta: eso es una excepción deliberada —el abuelo que baja más temprano— y el
    sistema no está para deshacerla sin avisar. Se devuelve en 'excepciones' para que
    la pantalla lo diga y el salonero decida.

    Con 'solo_esta' se guarda únicamente esa habitación. Hace falta porque una mesa
    grande a veces se parte en dos turnos, y si el grupo arrastrara siempre no habría
    forma de darle otra hora a una sola habitación.
    """
    auth.requiere_permiso(user, "restaurantes")
    import restaurantes as rest
    fecha = payload.get("fecha")
    conf_no = payload.get("conf_no")
    hora = (payload.get("hora") or "").strip() or None
    if not (fecha and conf_no):
        raise HTTPException(status_code=400, detail="Faltan la fecha o la reserva")

    conn = get_connection()
    try:
        # La hora que tenía ANTES sirve para saber quién estaba sincronizado con ella:
        # si un compañero la tenía igual, venía siguiendo al grupo y se le actualiza.
        anterior = _hora_guardada(conn, fecha, conf_no)
        _guardar_hora_mesa(conn, fecha, conf_no, hora)

        aplicadas, excepciones = [], []
        companeros = [] if payload.get("solo_esta") else rest.companeros_de_mesa(
            conn, fecha, conf_no)
        for c in companeros:
            suya = _hora_guardada(conn, fecha, c["conf_no"])
            if suya and suya != anterior and suya != hora:
                excepciones.append(dict(c, hora=suya))
                continue
            _guardar_hora_mesa(conn, fecha, c["conf_no"], hora)
            aplicadas.append(c)
        conn.commit()
        # CUÁNTAS MESAS MÁS HAY A ESA HORA. Lo pidió el lodge: a la tercera se avisa, no
        # se bloquea. Se mira DESPUÉS de guardar y con la hora ya puesta, así que la
        # propia mesa —y sus compañeras de grupo— no se cuentan a sí mismas. Ver
        # restaurantes.aviso_de_horario.
        aviso = rest.aviso_de_horario(conn, fecha, hora, conf_no)
    finally:
        conn.close()
    return {"status": "ok", "hora": hora, "grupo": aplicadas,
            "excepciones": excepciones, "aviso_horario": aviso}


@app.post("/api/restaurantes/cena-privada")
def restaurantes_cena_privada(payload: dict, user: dict = Depends(current_user)):
    """Marca (o desmarca) la noche de una cena privada.

    El PDF avisa que la reserva tiene cena privada pero casi nunca dice el día, así
    que recepción confirma la fecha aquí. Queda fija en Bar el Bosque.
    """
    auth.requiere_permiso(user, "restaurantes")
    conf_no, fecha = payload.get("conf_no"), payload.get("fecha")
    conn = get_connection()
    # Se comprueba que la noche caiga dentro de la estadía. Antes esta ventana asignaba
    # siempre la fecha que se estuviera viendo en la pantalla, así que el caso no podía
    # darse; ahora que la noche se elige, sí puede — y una cena privada puesta en un día
    # en que el huésped no está no le aparece a nadie, ni a cocina ni al comedor.
    # Es la misma comprobación que usa la pantalla de Amenidades, en un solo lugar.
    if not payload.get("quitar"):
        fecha, problema = _revisar_fecha_amenidad(conn, conf_no, fecha)
        if problema or not fecha:
            conn.close()
            raise HTTPException(status_code=400,
                                detail=problema or "Falta la noche de la cena.")
    if payload.get("quitar"):
        conn.execute(
            "UPDATE amenidad_tarea SET fecha = NULL WHERE conf_no = ? AND fecha = ? "
            "AND (amenidad LIKE '%privada%' OR tarea LIKE '%privada%')", (conf_no, fecha))
    else:
        fila = conn.execute(
            "SELECT id, lugar, hora FROM amenidad_tarea WHERE conf_no = ? "
            "AND (amenidad LIKE '%privada%' OR tarea LIKE '%privada%') LIMIT 1",
            (conf_no,)).fetchone()
        if fila:
            try:
                _bloqueo_de_cena(conn, fecha, fila["lugar"], fila["hora"], fila["id"])
            except HTTPException:
                conn.close()
                raise
            conn.execute("UPDATE amenidad_tarea SET fecha = ? WHERE id = ?",
                         (fecha, dict(fila)["id"]))
        else:
            # No venía en el PDF: recepción la registra ahora
            conn.execute(
                """INSERT INTO amenidad_tarea (conf_no, amenidad, origen, detalle, tarea,
                                               area_responsable, fecha)
                   VALUES (?,?,'MANUAL',?,?,?,?)""",
                (conf_no, "Cena privada", payload.get("detalle"),
                 "Preparar cena privada", "Cocina", fecha))
    conn.commit()
    conn.close()
    _publicar_en_segundo_plano()
    return {"status": "ok"}


# Cuántos días como mucho puede abarcar el rango de régimen. El lodge mira MESES para
# comprar —«cuántas personas vamos a tener en solo desayunos y full board en x cantidad
# de meses»— y con 92 días no se llegaba ni a la mitad de la temporada.
#
# No es caro: las reservas se leen UNA vez para todo el rango y cada día solo recorre esa
# lista que ya está en memoria. Medido sobre una tabla de 6000 reservas —más de las que
# el lodge llega a tener— un año entero son 1,05 s y 101 KB de respuesta.
TOPE_DIAS_REGIMEN = 400

# Hasta aquí viaja el detalle de QUIÉNES son, habitación por habitación y día por día.
# Más allá nadie lo lee, y pesa: con la lista son ~1,8 KB por día, así que un año serían
# unos 700 KB bajando por el internet del lodge para una tabla de la que solo se miran
# los totales del mes. Sin ella, ese mismo año son 101 KB.
TOPE_DIAS_CON_LISTA = 31


def _sumar_regimen(destino, resumen):
    """Acumula el resumen de un día sobre un acumulador (el del mes o el del rango)."""
    for clave, valor in resumen.items():
        acum = destino.setdefault(clave, {"habitaciones": 0, "pax": 0})
        acum["habitaciones"] += valor["habitaciones"]
        acum["pax"] += valor["pax"]


@app.get("/api/restaurantes/regimen")
def restaurantes_regimen(fecha: str = None, desde: str = None, hasta: str = None,
                         user: dict = Depends(exige("restaurantes"))):
    """Quiénes tienen las comidas incluidas y quiénes no, día por día y mes por mes.

    Para un solo día basta con lo que ya devuelve /api/restaurantes; esto existe para
    poder mirar un rango: cuántos huéspedes con pensión completa hay cada día de la
    semana entrante, que es lo que sirve para compras y para planear el servicio.

    Se cuentan los que comen ese día —quien entra y quien está en casa—, igual que el
    reparto. Los que salen no cuentan: el bote se va de madrugada.

    DOS CIFRAS DISTINTAS, Y HAY QUE DAR LAS DOS. «Cuántas personas vamos a tener en
    full board en marzo» tiene dos respuestas buenas y una mala:

      · `pax`          noches-huésped. Es lo que se SIRVE y lo que se compra: quien se
                       queda cinco noches son cinco desayunos.
      · `personas`     gente distinta. Es lo que se RECIBE: ese mismo huésped es una
                       persona, no cinco.

    La mala es dar solo la primera y leerla como gente: el número sale cinco veces más
    grande de lo que es, y con eso se le pide al proveedor. Van las dos, nombradas
    distinto, para que no haya que adivinar cuál se está mirando.

    Las personas se cuentan por ESTADÍA y no por número de reserva: el huésped que se
    muda de la 6 a la 8 tiene dos reservas y es una sola persona. Es la misma definición
    de estadía que usan el bote y la hoja del día —ver estadias.py—, que es justo lo que
    evita que el comedor cuente a nadie dos veces.
    """
    import restaurantes as rest
    import traducciones as tr

    hoy = reloj.hoy()
    if fecha:
        inicio = fin = datetime.date.fromisoformat(fecha)
    else:
        inicio = datetime.date.fromisoformat(desde) if desde else hoy
        fin = datetime.date.fromisoformat(hasta) if hasta else inicio
    if fin < inicio:
        inicio, fin = fin, inicio
    recortado = (fin - inicio).days + 1 > TOPE_DIAS_REGIMEN
    if recortado:
        fin = inicio + datetime.timedelta(days=TOPE_DIAS_REGIMEN - 1)
    con_lista = (fin - inicio).days + 1 <= TOPE_DIAS_CON_LISTA

    conn = get_connection()
    try:
        dias, totales, meses = [], {}, {}
        # régimen -> mes -> {estadía: pax}. Se guarda la estadía y no un contador para
        # poder contar gente distinta sin repetirla: la misma clave en dos días del mes
        # es la misma persona, y al sumar los meses para el total se repite la operación
        # sobre la unión, no sobre las sumas.
        quienes = {}
        # Las reservas se leen una sola vez para todo el rango. Antes era una lectura de
        # la tabla completa por cada día: pedir tres meses eran 92 recorridos de toda la
        # historia de reservas.
        cache = {}
        d = inicio
        while d <= fin:
            entradas, en_casa, _ = rest._reservas_del_dia(conn, d, cache)
            clave_mes = d.strftime("%Y-%m")
            categorias = {}
            for r in entradas + en_casa:
                clave = r.get("regimen") or "SIN_DATO"
                categorias.setdefault(clave, []).append({
                    "conf_no": r["conf_no"], "room_no": r["room_no"],
                    "nombre": r["nombre_principal"], "pax": r["pax"],
                    "tipo": r["tipo"],
                })
                vistos = quienes.setdefault(clave, {}).setdefault(clave_mes, {})
                ancla = str(r.get("ancla") or r["conf_no"])
                # El mayor pax de la estadía, no el último: una mudanza puede dejar la
                # segunda mitad con menos gente y quedarse con ese número sería contar
                # de menos a una familia que sí estuvo entera.
                vistos[ancla] = max(vistos.get(ancla, 0), r["pax"])
            resumen = {k: {"habitaciones": len(v), "pax": sum(x["pax"] for x in v)}
                       for k, v in categorias.items()}
            _sumar_regimen(totales, resumen)
            mes = meses.setdefault(clave_mes, {"dias": 0, "resumen": {}})
            mes["dias"] += 1
            _sumar_regimen(mes["resumen"], resumen)
            dias.append({"fecha": d.isoformat(), "resumen": resumen,
                         "categorias": categorias if con_lista else {}})
            d += datetime.timedelta(days=1)
    finally:
        conn.close()

    # La gente distinta, una vez por mes y una vez para todo el rango. El total NO es la
    # suma de los meses: quien llega el 28 de febrero y se va el 3 de marzo está en los
    # dos meses y es una sola persona.
    for regimen, por_mes in quienes.items():
        del_rango = {}
        for clave_mes, vistos in por_mes.items():
            casilla = meses[clave_mes]["resumen"].setdefault(
                regimen, {"habitaciones": 0, "pax": 0})
            casilla["personas"] = sum(vistos.values())
            casilla["estadias"] = len(vistos)
            for ancla, pax in vistos.items():
                del_rango[ancla] = max(del_rango.get(ancla, 0), pax)
        casilla = totales.setdefault(regimen, {"habitaciones": 0, "pax": 0})
        casilla["personas"] = sum(del_rango.values())
        casilla["estadias"] = len(del_rango)

    nombres = tr.MESES["es"]
    lista_meses = []
    for clave_mes in sorted(meses):
        anio, numero = clave_mes.split("-")
        lista_meses.append({
            "mes": clave_mes,
            "etiqueta": f"{nombres[int(numero) - 1]} {anio}",
            "dias": meses[clave_mes]["dias"],
            "resumen": meses[clave_mes]["resumen"],
        })

    return {
        "desde": inicio.isoformat(), "hasta": fin.isoformat(),
        "dias": dias,
        "meses": lista_meses,
        # `pax` suma noches-huésped y `personas` cuenta gente distinta. Ver el docstring:
        # son dos preguntas distintas y las dos se hacen en el lodge.
        "totales": totales,
        "textos": rest.TEXTO_REGIMEN,
        "recortado": recortado,
        "tope_dias": TOPE_DIAS_REGIMEN,
        # Si es falso, `dias[].categorias` viene vacío: el rango es largo y la lista de
        # quién es quién no viaja. Los totales y los resúmenes no cambian.
        "con_lista": con_lista,
    }


@app.get("/api/restaurantes/avisos")
def restaurantes_avisos(dias: int = 30, user: dict = Depends(exige("restaurantes"))):
    """Noches futuras que no van a caber o no se van a poder equilibrar."""
    import restaurantes as rest
    conn = get_connection()
    try:
        return {"avisos": rest.avisos_anticipados(conn, dias)}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Pasaportes
# ---------------------------------------------------------------------------
# El guardaparques pide identificación en San Pedrillo, Sirena y la Isla del Caño, y
# hasta ahora eso significaba que el huésped se llevara el pasaporte a la selva o a un
# bote. Se fotografía una vez y el guía lo enseña desde el teléfono.
#
# NO HAY PANTALLA DE PASAPORTES. Se entra por los dos sitios donde la gente ya está:
#
#   · la columna de Reservas, donde recepción —o el guía— toma la foto al recibir;
#   · un botón por salida en la Agenda de tours, que es lo que el guía abre en el muelle.
#
# 'pasaportes' sigue siendo un PERMISO propio aunque no sea una pantalla: es un documento
# de identidad y no se reparte solo (ver auth.POR_ROL). Quien lo tiene, lo tiene para los
# dos sitios; el recorte lo pone el sitio, no el usuario — en una salida se ve la gente
# de esa salida, en una reserva la de esa reserva.
import pasaportes as _pass


@app.get("/api/pasaportes/dia")
def pasaportes_del_dia(fecha: str = None, user: dict = Depends(exige("pasaportes"))):
    """Las salidas de un día con su gente y sus fotos.

    Una sola petición para todo el día, no una por salida: la Agenda ya dibuja todas las
    salidas juntas, y es la misma respuesta que usa la carga silenciosa para dejar las
    fotos en el teléfono antes de que el guía salga del lodge.
    """
    fecha = fecha or reloj.hoy().isoformat()
    conn = get_connection()
    try:
        return {
            "fecha": fecha,
            "salidas": _pass.salidas_del_dia(conn, fecha),
            "puede_tomar": auth.puede(user, "pasaportes", escribir=True),
        }
    finally:
        conn.close()


@app.get("/api/pasaportes/estados")
def estados_de_pasaportes(user: dict = Depends(exige("pasaportes"))):
    """Cuánta gente lleva cada reserva y cuántas fotos hay, para la columna de Reservas.

    LAS ESPERADAS SON EL MÁXIMO entre el rooming y el pax de la reserva, no el rooming a
    secas. Medido: 19 reservas vivas no traen rooming, y con solo contar esa tabla la
    columna diría «0 de 0 · listo» en las que más falta hacen.
    """
    conn = get_connection()
    try:
        rooming = {str(r["conf_no"]): r["n"] for r in conn.execute(
            "SELECT conf_no, COUNT(*) n FROM huesped GROUP BY conf_no")}
        fotos = {str(r["conf_no"]): r["n"] for r in conn.execute(
            "SELECT conf_no, COUNT(DISTINCT nombre_clave) n "
            "FROM pasaporte_foto GROUP BY conf_no")}
        salida = {}
        for r in conn.execute(
                "SELECT conf_no, adl, chl FROM reserva WHERE res_status != 'CANCELADA'"):
            conf = str(r["conf_no"])
            esperadas = max(rooming.get(conf, 0), (r["adl"] or 0) + (r["chl"] or 0))
            con_foto = fotos.get(conf, 0)
            if esperadas or con_foto:
                salida[conf] = {"esperadas": esperadas, "con_foto": con_foto}
        return salida
    finally:
        conn.close()


@app.get("/api/reservas/{conf_no}/pasaportes")
def pasaportes_de_reserva(conf_no: str, user: dict = Depends(exige("pasaportes"))):
    conn = get_connection()
    try:
        return {"conf_no": conf_no, "gente": _pass.de_la_reserva(
            conn, conf_no, esperadas=_pass.pax_de_la_reserva(conn, conf_no))}
    finally:
        conn.close()


@app.post("/api/reservas/{conf_no}/pasaportes")
async def subir_pasaporte(conf_no: str, nombre: str = Form(...),
                          pasaporte: str = Form(None), nota: str = Form(None),
                          foto: UploadFile = File(...),
                          user: dict = Depends(exige("pasaportes", escribir=True))):
    conn = get_connection()
    try:
        if not conn.execute("SELECT 1 FROM reserva WHERE conf_no = ?",
                            (str(conf_no),)).fetchone():
            raise HTTPException(status_code=404, detail="Esa reserva no existe.")
        datos = await foto.read()
        try:
            # El rol queda anotado en la foto: sirve para saber quién la tomó y desde
            # dónde, que es lo primero que se pregunta si algún día hay que revisarlo.
            fila = _pass.guardar(
                conn, conf_no, nombre, datos, quien=user.get("username"),
                pasaporte=pasaporte, nota=nota,
                origen="RECEPCION" if user.get("rol") == "recepcion" else "GUIA")
        except _pass.FotoInvalida as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"status": "ok", "id": fila["id"],
                "gente": _pass.de_la_reserva(
                    conn, conf_no, esperadas=_pass.pax_de_la_reserva(conn, conf_no))}
    finally:
        conn.close()


@app.get("/api/pasaportes/{foto_id}/imagen")
def ver_pasaporte(foto_id: int, user: dict = Depends(exige("pasaportes"))):
    """La imagen, con su permiso. No se sirve desde /assets ni desde una carpeta pública.

    Va con Cache-Control largo a propósito: la imagen de una foto NO cambia nunca —si se
    retoma, es otra fila con otra dirección—, y es lo que hace que el teléfono del guía
    la tenga guardada cuando llega al puesto del parque sin señal.
    """
    from fastapi.responses import FileResponse
    conn = get_connection()
    try:
        fila = conn.execute("SELECT * FROM pasaporte_foto WHERE id = ?",
                            (foto_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="Esa foto ya no está.")
        ruta = _pass.ruta_de(fila)
        if not ruta:
            raise HTTPException(
                status_code=404,
                detail="La foto está anotada pero el archivo no aparece. Hay que volver "
                       "a tomarla.")
        return FileResponse(ruta, media_type=_pass.tipo_de(fila),
                            headers={"Cache-Control": "private, max-age=2592000"})
    finally:
        conn.close()


@app.delete("/api/pasaportes/{foto_id}")
def borrar_pasaporte(foto_id: int,
                     user: dict = Depends(exige("pasaportes", escribir=True))):
    conn = get_connection()
    try:
        fila = conn.execute("SELECT conf_no FROM pasaporte_foto WHERE id = ?",
                            (foto_id,)).fetchone()
        if not fila:
            return {"status": "ok", "borrada": False}
        return {"status": "ok", "borrada": _pass.borrar(conn, foto_id),
                "gente": _pass.de_la_reserva(
                    conn, fila["conf_no"],
                    esperadas=_pass.pax_de_la_reserva(conn, fila["conf_no"]))}
    finally:
        conn.close()


@app.get("/api/pasaportes/uso")
def uso_de_pasaportes(user: dict = Depends(exige("usuarios"))):
    conn = get_connection()
    try:
        return _pass.uso(conn)
    finally:
        conn.close()


@app.get("/api/respaldo/archivos")
def respaldo_de_archivos(user: dict = Depends(exige("usuarios"))):
    """Los archivos del volumen —fotos de pasaporte y tiquetes del SINAC— en un ZIP.

    POR QUÉ APARTE DE LA BASE. El respaldo de la base es un archivo de pocos megas que se
    baja en segundos; las fotos crecen unos 400 MB al año. Metidas en el mismo ZIP, el
    respaldo entero se volvería una descarga que por el internet del lodge no termina
    nunca — y un respaldo que no se hace es exactamente el problema que el botón vino a
    resolver.

    POR QUÉ LOS DOS JUNTOS, Y NO UN BOTÓN CADA UNO. Son lo mismo desde el punto de vista
    del respaldo: archivos que viven en el volumen y que la copia de la base NO incluye.
    Un segundo botón sería un segundo sitio del que acordarse, y el día que alguien se
    olvide de uno habrá perdido esos archivos sin enterarse. Se baja una vez y están los
    dos.

    Lo que NO se puede dejar sin decir: el respaldo de la base NO incluye nada de esto.
    Son dos descargas, y la pantalla de administración lo dice en letra grande.
    """
    import zipfile
    from fastapi.responses import FileResponse
    from starlette.background import BackgroundTask

    conn = get_connection()
    try:
        fotos = [dict(f) for f in conn.execute(
            "SELECT * FROM pasaporte_foto ORDER BY conf_no, tomada_en")]
        tiqs = [dict(f) for f in conn.execute(
            "SELECT * FROM tiquete_sinac ORDER BY fecha, id")]
        # LAS PRUEBAS DE LA TRAZABILIDAD DE COMPRAS. Entran aquí por lo mismo que las
        # otras dos: viven en el volumen y el respaldo de la base NO las incluye. Una
        # prueba que se pierde con el servidor no prueba nada.
        pruebas = [dict(f) for f in conn.execute(
            """SELECT a.*, p.paso, p.documento_id, d.numero
                 FROM pv_adjunto a
                 JOIN pv_paso p ON p.id = a.paso_id
                 JOIN pv_documento d ON d.id = p.documento_id
                ORDER BY p.documento_id, a.id""")]
    finally:
        conn.close()

    def _legible(texto):
        return "".join(c if c.isalnum() or c in " -_" else "_" for c in str(texto or ""))

    import proveeduria_adjuntos as _pva

    carpeta_tmp = tempfile.mkdtemp(prefix="archivos_")
    destino = os.path.join(carpeta_tmp, "archivos.zip")
    faltan = faltan_t = faltan_p = 0
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for f in fotos:
            ruta = _pass.ruta_de(f)
            if not ruta:
                faltan += 1
                continue
            # El nombre dentro del ZIP dice de quién es: un montón de archivos con nombre
            # de marca de tiempo no le sirve a nadie el día que haya que buscar uno.
            ext = str(f["archivo"]).rsplit(".", 1)[-1]
            z.write(ruta, f"pasaportes/{f['conf_no']}/"
                          f"{f['id']}_{_legible(f['nombre']).strip()}.{ext}")
        for t in tiqs:
            ruta = _tiq.ruta_de(t)
            if not ruta:
                faltan_t += 1
                continue
            ext = str(t["archivo"]).rsplit(".", 1)[-1]
            etiqueta = _legible(t["titulo"] or t["tour_codigo"] or "tiquete").strip()
            z.write(ruta, f"tiquetes_sinac/{t['fecha']}/{t['id']}_{etiqueta}.{ext}")
        for p in pruebas:
            ruta = _pva.ruta_de(p)
            if not ruta:
                faltan_p += 1
                continue
            ext = str(p["archivo"]).rsplit(".", 1)[-1]
            # El nombre dice de qué orden y de qué paso es: una carpeta de fotos con
            # nombre de marca de tiempo no le sirve a nadie el día del reclamo.
            etiqueta = _legible(p["titulo"] or p["paso"]).strip()
            z.write(ruta, f"proveeduria/orden_{_legible(p['numero'])}/"
                          f"{p['id']}_{_legible(p['paso'])}_{etiqueta}.{ext}")
        z.writestr("LEEME.txt",
                   f"Archivos del Corcovado Wilderness Lodge\n"
                   f"Generado: {reloj.ahora():%Y-%m-%d %H:%M}\n"
                   f"\nFotos de pasaporte: {len(fotos) - faltan} de {len(fotos)} anotadas\n"
                   f"{'FALTAN ' + str(faltan) + ' archivos de foto en el disco.' if faltan else ''}\n"
                   f"Tiquetes del SINAC: {len(tiqs) - faltan_t} de {len(tiqs)} anotados\n"
                   f"{'FALTAN ' + str(faltan_t) + ' archivos de tiquete en el disco.' if faltan_t else ''}\n"
                   f"Pruebas de proveeduría: {len(pruebas) - faltan_p} de {len(pruebas)} anotadas\n"
                   f"{'FALTAN ' + str(faltan_p) + ' pruebas en el disco.' if faltan_p else ''}\n"
                   f"\nEste ZIP NO incluye la base de datos. El respaldo de la base se\n"
                   f"baja aparte, desde el mismo sitio.\n")

    marca = reloj.ahora().strftime("%Y-%m-%d_%H%M")
    return FileResponse(
        destino, media_type="application/zip",
        filename=f"corcovado_archivos_{marca}.zip",
        background=BackgroundTask(_terminar_respaldo, carpeta_tmp, RESPALDO_ARCHIVOS))


# ---------------------------------------------------------------------------
# Tiquetes del SINAC
# ---------------------------------------------------------------------------
# El comprobante de la entrada al parque. Recepción lo compra en línea, el SINAC lo manda
# por correo, y hasta ahora el guía salía con una impresión, con una captura, o sin nada.
# En el puesto del parque no hay señal: «lo busco en el correo» no existe como opción.
#
# VIVE EN LA PANTALLA DE ENTRADAS SINAC, que es donde ya se mira qué falta comprar, y usa
# SU filtro de fechas. No es una pantalla nueva: es un botón más, al lado de «Ya
# compradas», con la misma forma que los otros cuatro.
#
# EL PERMISO ES 'sinac', EL MISMO DE LA PANTALLA. Ver los tiquetes es ver; subirlos y
# borrarlos es escribir. Un comprobante de entrada no es un documento de identidad: no
# necesita permiso propio como los pasaportes, necesita que el guía pueda abrirlo — y por
# eso el perfil «Guías» pasa a llevar 'sinac' en ver (ver auth.PERFILES).
import tiquetes as _tiq


@app.get("/api/tiquetes-sinac")
def tiquetes_sinac(desde: str = None, hasta: str = None,
                   user: dict = Depends(exige("sinac"))):
    """Los comprobantes de un rango de fechas, el mismo rango que filtra la pantalla."""
    conn = get_connection()
    try:
        return {
            "tiquetes": _tiq.del_rango(conn, desde, hasta),
            "puede_subir": auth.puede(user, "sinac", escribir=True),
        }
    finally:
        conn.close()


@app.post("/api/tiquetes-sinac")
async def subir_tiquete_sinac(fecha: str = Form(...), tour_codigo: str = Form(None),
                              conf_entrada: str = Form(None), titulo: str = Form(None),
                              pax: str = Form(None), nota: str = Form(None),
                              archivo: UploadFile = File(...),
                              user: dict = Depends(exige("sinac", escribir=True))):
    conn = get_connection()
    try:
        datos = await archivo.read()
        try:
            fila = _tiq.guardar(
                conn, fecha, datos, tour_codigo=tour_codigo, conf_entrada=conf_entrada,
                titulo=titulo or (archivo.filename or "").strip() or None,
                pax=pax, nota=nota, quien=user.get("username"))
        except _tiq.TiqueteInvalido as e:
            raise HTTPException(status_code=400, detail=str(e))
        return {"status": "ok", "id": fila["id"],
                "tiquetes": _tiq.del_rango(conn, fila["fecha"], fila["fecha"])}
    finally:
        conn.close()


@app.get("/api/tiquetes-sinac/{tiquete_id}/archivo")
def ver_tiquete_sinac(tiquete_id: int, user: dict = Depends(exige("sinac"))):
    """El comprobante, con su permiso. No se sirve desde /assets ni desde carpeta pública.

    Va con Cache-Control largo a propósito: el archivo de un tiquete NO cambia nunca —si
    se vuelve a subir, es otra fila con otra dirección—, y es lo que hace que el teléfono
    del guía lo tenga guardado cuando llega al puesto del parque sin señal.
    """
    from fastapi.responses import FileResponse
    conn = get_connection()
    try:
        fila = conn.execute("SELECT * FROM tiquete_sinac WHERE id = ?",
                            (tiquete_id,)).fetchone()
        if not fila:
            raise HTTPException(status_code=404, detail="Ese tiquete ya no está.")
        ruta = _tiq.ruta_de(fila)
        if not ruta:
            raise HTTPException(
                status_code=404,
                detail="El tiquete está anotado pero el archivo no aparece. Hay que "
                       "volver a subirlo.")
        return FileResponse(ruta, media_type=_tiq.tipo_de(fila),
                            headers={"Cache-Control": "private, max-age=2592000"})
    finally:
        conn.close()


@app.delete("/api/tiquetes-sinac/{tiquete_id}")
def borrar_tiquete_sinac(tiquete_id: int,
                         user: dict = Depends(exige("sinac", escribir=True))):
    conn = get_connection()
    try:
        fila = conn.execute("SELECT fecha FROM tiquete_sinac WHERE id = ?",
                            (tiquete_id,)).fetchone()
        if not fila:
            return {"status": "ok", "borrado": False, "tiquetes": []}
        fecha = fila["fecha"]
        return {"status": "ok", "borrado": _tiq.borrar(conn, tiquete_id),
                "tiquetes": _tiq.del_rango(conn, fecha, fecha)}
    finally:
        conn.close()


@app.get("/api/tiquetes-sinac/uso")
def uso_de_tiquetes(user: dict = Depends(exige("usuarios"))):
    conn = get_connection()
    try:
        return _tiq.uso(conn)
    finally:
        conn.close()


# HOTEL_RESOURCE_DIR significa DOS cosas distintas según quién la lea: para init_db es
# la carpeta donde está schema.sql —o sea backend/— y aquí se estaba leyendo como si
# fuera la raíz del proyecto. Con la variable puesta a backend/ se buscaba el frontend en
# «backend/frontend», que no existe, y StaticFiles no avisa: revienta al importar y la
# aplicación entera no arranca. Así que se comprueba, como ya hacen itinerario.py y
# exports.py con los mismos assets.
_resource_dir = os.environ.get("HOTEL_RESOURCE_DIR")
frontend_dir = os.path.join(os.path.dirname(__file__), "..", "frontend")
for _candidato in ([os.path.join(_resource_dir, "frontend"),
                    os.path.join(_resource_dir, "..", "frontend")] if _resource_dir else []):
    if os.path.isdir(_candidato):
        frontend_dir = _candidato
        break

INDEX_PATH = os.path.join(frontend_dir, "index.html")

# ---------------------------------------------------------------------------
# Sello de versión
# ---------------------------------------------------------------------------
# Sirve para responder de un vistazo la pregunta que aparece cada vez que se
# despliega algo: "¿el sistema que estoy viendo ya trae el cambio?". El sello se saca
# de la fecha de los propios archivos, así que no hay que acordarse de subirlo a mano
# ni hace falta un paso de compilación.
#
# Se inyecta ADEMÁS dentro del index.html que se entrega, para que la página sepa con
# qué versión se cargó: si el navegador tiene una copia vieja, el sello de la página y
# el del servidor no coinciden y el propio sistema lo avisa.

_version_cache = None


def _version_sistema():
    """Fecha del archivo más nuevo entre el frontend y el backend, en UTC.

    La hora se devuelve en ISO para que la muestre el navegador en la hora de quien
    mira, y no en la del servidor (que en Railway va en UTC).

    Se calcula UNA vez por proceso. Los archivos del programa no cambian mientras el
    programa corre —un despliegue arranca un proceso nuevo, y ahí se vuelve a calcular—,
    así que el resultado es el mismo. Lo que se evita es el precio de averiguarlo: son
    siete consultas al disco, y /api/cambios las pedía en cada sondeo. Con seis
    pestañas abiertas eran 420 consultas al disco por minuto, en reposo, sobre el
    volumen de red del servidor, para responder siempre lo mismo.
    """
    global _version_cache
    if _version_cache is None:
        rutas = [INDEX_PATH] + [os.path.join(os.path.dirname(__file__), f)
                                for f in ("main.py", "restaurantes.py", "publicador.py",
                                          "itinerario.py", "importer.py", "loader.py")]
        reciente = 0.0
        for r in rutas:
            try:
                reciente = max(reciente, os.path.getmtime(r))
            except OSError:
                continue
        sello = datetime.datetime.fromtimestamp(
            reciente, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        commit = (os.environ.get("RAILWAY_GIT_COMMIT_SHA") or "")[:7]
        _version_cache = {"version": sello, "commit": commit}
    return _version_cache


@app.get("/api/version")
def version():
    """Qué versión tiene el servidor. Sin sesión: la usa la propia pantalla de ingreso."""
    return _version_sistema()


_index_cache = {"version": None, "html": None, "gz": None}


def _index_comprimido():
    """La pantalla completa, ya comprimida y guardada.

    Es la respuesta más grande del sistema (unos 215 KB) y la primera que espera
    cualquiera que entra. Comprimirla en cada petición cuesta unos 8 ms de servidor
    siempre para el mismo resultado, porque el archivo no cambia mientras el programa
    corre. Comprimida una sola vez, se entrega la cuarta parte de los bytes sin gastar
    nada: sale más rápido que antes de comprimir, no solo más liviana.
    """
    _index_con_version()          # deja el html y la versión al día
    if _index_cache["gz"] is None:
        import gzip as _gzip
        _index_cache["gz"] = _gzip.compress(
            _index_cache["html"].encode("utf-8"), compresslevel=6)
    return _index_cache["gz"]


def _index_con_version():
    """El index.html con su sello de versión puesto.

    Se guarda en memoria usando como llave el propio sello, no la fecha del archivo:
    si se despliega un cambio solo del backend, el index no cambia pero el sello sí, y
    con la fecha del archivo como llave se habría seguido entregando la página con el
    sello anterior. El navegador la habría visto siempre en desacuerdo con el servidor
    y habría avisado "versión nueva" sin fin, incluso recién recargada.
    """
    v = _version_sistema()
    if _index_cache["version"] != v["version"]:
        with open(INDEX_PATH, "r", encoding="utf-8") as f:
            html = f.read()
        marca = f'<meta name="version-sistema" content="{v["version"]}" data-commit="{v["commit"]}">'
        _index_cache["html"] = html.replace("<!--VERSION-->", marca)
        _index_cache["version"] = v["version"]
        _index_cache["gz"] = None      # cambió la página: hay que volver a comprimirla
    return _index_cache["html"]


@app.get("/manifest.webmanifest")
def manifest():
    """Datos de la app para el teléfono: nombre, icono y colores.

    Se sirve desde aquí y no como archivo estático porque el navegador necesita el tipo
    de contenido correcto para ofrecer "Instalar aplicación".
    """
    with open(os.path.join(frontend_dir, "manifest.webmanifest"), "r", encoding="utf-8") as f:
        return Response(content=f.read(), media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker():
    """El programa que hace que la app abra sin señal.

    Tiene que servirse desde la raíz: un programa de servicio solo controla las
    direcciones que están por debajo de la suya. Y sin caché, o un cambio aquí no
    llegaría nunca a los teléfonos que ya lo tienen instalado.
    """
    with open(os.path.join(frontend_dir, "sw.js"), "r", encoding="utf-8") as f:
        return Response(content=f.read(), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


def _sin_volver_a_bajarlo(datos, if_none_match):
    """Entrega `datos` con etiqueta, o un 304 si el navegador ya tiene esa misma versión.

    PARA QUÉ. Algunas respuestas pesan mucho y cambian poco. /api/grupos son 45 KB y se
    vuelve a pedir CADA vez que alguien toca el menú —diecisiete pantallas, todo el día,
    por el internet del lodge— aunque nadie haya ligado una habitación en toda la semana.

    La etiqueta es el hash de la respuesta, no una versión inventada: así no hay nada que
    acordarse de subir cuando cambie el contenido. Si el contenido es el mismo, la
    etiqueta es la misma, y el navegador se queda con lo que ya tenía.

    EL NAVEGADOR HACE EL RESTO SOLO. Con `no-cache` + `ETag` guarda la respuesta y en la
    siguiente vuelve a preguntar mandando `If-None-Match`; al recibir el 304 le entrega a
    la aplicación la copia que ya tenía, con estado 200. Por eso NO hay que tocar el
    JavaScript: `cargarGrupos()` sigue viendo una respuesta normal.

    `private` va explícito porque estas respuestas viajan con cabecera de autorización:
    sin él, un navegador puede decidir no guardarlas. Y si decide no guardarlas igual, no
    se rompe nada — se vuelve a bajar entera, que es justo lo que pasaba antes.
    """
    import hashlib as _hl
    import json as _js

    cuerpo = _js.dumps(datos, ensure_ascii=False, default=str).encode("utf-8")
    sello = '"' + _hl.sha256(cuerpo).hexdigest()[:32] + '"'
    cabeceras = {"Cache-Control": "private, no-cache, must-revalidate", "ETag": sello}
    if _el_navegador_ya_la_tiene(if_none_match, sello):
        return Response(status_code=304, headers=cabeceras)
    return Response(content=cuerpo, media_type="application/json", headers=cabeceras)


def _sello_de_la_pantalla(comprimida):
    """La etiqueta que identifica ESTA versión de la pantalla.

    Se arma con el sello de versión y el commit, que es justo lo que cambia en cada
    despliegue y nada más. Va legible a propósito: si algún día hay que mirar por qué
    un navegador no se actualiza, en el registro se lee la versión, no un revoltijo.

    Y distingue la copia comprimida de la que no lo está: son bytes distintos, y darles
    la misma etiqueta le permitiría a un intermediario entregar una por la otra.
    """
    v = _version_sistema()
    return f'"{v["version"]}-{v["commit"] or "local"}-{"gz" if comprimida else "txt"}"'


def _el_navegador_ya_la_tiene(if_none_match, sello):
    """Si lo que el navegador dice tener es exactamente esta versión.

    La cabecera puede traer VARIAS etiquetas separadas por comas, y cada una puede venir
    con el prefijo 'W/' —la marca de comparación débil—. Comparar la cabecera entera
    contra el sello diría que no la tiene en cuanto venga más de una.
    """
    if not if_none_match:
        return False
    for etiqueta in if_none_match.split(","):
        etiqueta = etiqueta.strip()
        if etiqueta.startswith("W/"):
            etiqueta = etiqueta[2:].strip()
        if etiqueta == "*" or etiqueta == sello:
            return True
    return False


@app.get("/", response_class=HTMLResponse)
@app.get("/index.html", response_class=HTMLResponse)
def index(accept_encoding: str = Header(None), if_none_match: str = Header(None)):
    """Entrega la aplicación con el sello de versión dentro.

    Va antes del montaje de archivos estáticos, así que gana sobre él; el resto de
    los archivos (fuentes, fotos, logo) los sigue sirviendo el montaje de abajo.

    Si el navegador acepta contenido comprimido se le manda la copia ya comprimida. Al
    venir con Content-Encoding puesto, la compresión general del sistema la deja pasar
    tal cual en vez de comprimirla otra vez. Y si no lo acepta —un navegador viejo, o
    alguna herramienta— recibe el HTML de siempre.

    Y SI YA LA TIENE, NO SE LE MANDA OTRA VEZ. 'no-cache' no quiere decir «no la
    guardes»: quiere decir «antes de usarla, preguntá». Pero sin una etiqueta que
    comparar no hay nada que preguntar, así que el navegador se bajaba la pantalla
    ENTERA en cada carga —212 KB comprimidos, 806 sin comprimir— para acabar con lo
    mismo que ya tenía. Con la etiqueta, una recarga sin cambios son unos 200 bytes.
    Por el internet del lodge eso se nota, y en el teléfono del muelle más.

    Lo que NO cambia: un despliegue nuevo se sigue viendo de inmediato. La etiqueta
    lleva dentro el sello de la versión, así que cambia en el mismo momento en que
    cambia la pantalla, y entonces el servidor manda la nueva entera.
    """
    comprimida = "gzip" in (accept_encoding or "").lower()
    sello = _sello_de_la_pantalla(comprimida)
    cabeceras = {"Cache-Control": "no-cache, must-revalidate",
                 "Vary": "Accept-Encoding",
                 "ETag": sello}
    if _el_navegador_ya_la_tiene(if_none_match, sello):
        return Response(status_code=304, headers=cabeceras)
    if comprimida:
        return Response(content=_index_comprimido(), media_type="text/html; charset=utf-8",
                        headers={**cabeceras, "Content-Encoding": "gzip"})
    return HTMLResponse(content=_index_con_version(), headers=cabeceras)


# Un mes. Las fuentes y las fotos no cambian nunca en la práctica, y el programa de
# servicio (sw.js) ya las guarda en el teléfono sin fecha de vencimiento, así que este
# plazo no agrega ningún riesgo nuevo: es el mismo que ya corre la app instalada, y más
# corto. Lo que arregla es el navegador del mostrador, que hasta ahora volvía a preguntar
# por las ocho tipografías y las siete imágenes —1,8 MB en quince peticiones— en cada
# carga de la pantalla.
#
# Si algún día hay que cambiar una fuente o una foto, hay que darle OTRO nombre de
# archivo; con el mismo nombre, a quien ya la tenga le puede seguir apareciendo la
# anterior hasta un mes.
CACHE_ASSETS = "public, max-age=2592000"


# ═════════════════════ CONTROLES DIARIOS FINANCIEROS ═════════════════════
# El Budget por departamento (FinPlan), el ritmo semanal de la ocupación (Daily-Ops) y
# la plantilla diaria de food cost y beverage cost. Ver controles_fin.py.
#
# Cada llamada a FinPlan o al Daily-Ops es de red: estas rutas son `def` (no async)
# para que FastAPI las corra en su pool de hilos y no frenen al resto de la app.
def _cf_error(e):
    import controles_fin as cf
    if isinstance(e, cf.FuenteError):
        raise HTTPException(status_code=503, detail=str(e))
    raise e


@app.post("/api/controles-fin/refrescar")
def controles_fin_refrescar(anio: int = Query(None, ge=2020, le=2100), mes: int = Query(None, ge=1, le=12),
                            user: dict = Depends(exige("controles_fin"))):
    """El botón Actualizar: lo próximo que se pida sale de FinPlan y, para el mes en
    pantalla, del Daily Report; no de lo guardado."""
    import controles_fin as cf
    conn = get_connection()
    try:
        cf.refrescar(conn, anio, mes)
        return {"ok": True}
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Vouchers de servicios externos
# ---------------------------------------------------------------------------
# Viven bajo Controles financieros porque el destinatario es contabilidad: estos papeles
# existen para cruzarse contra facturas. Ver vouchers.py, que explica por qué el
# PENDIENTE se deriva de lo asignado y no se guarda.

def _vouchers_rango(desde, hasta):
    """El período que se está mirando. Por defecto, el mes corriente: es la unidad en
    que contabilidad cierra, y es lo que alguien quiere ver al abrir la pantalla."""
    hoy = reloj.hoy()
    return (desde or hoy.replace(day=1).isoformat(),
            hasta or (hoy.replace(day=28) + datetime.timedelta(days=4)
                      ).replace(day=1).isoformat())


@app.get("/api/vouchers")
def vouchers_listar(desde: str = None, hasta: str = None, proveedor: str = None,
                    user: dict = Depends(exige("controles_fin"))):
    """Los vouchers del período, lo que todavía está pendiente, y con qué llenar los
    filtros. Todo en una respuesta: es una sola pantalla."""
    import vouchers as vo
    desde, hasta = _vouchers_rango(desde, hasta)
    conn = get_connection()
    try:
        # LO PENDIENTE RESPETA EL FILTRO DE FECHAS. La primera versión de la ventana amplia
        # los mezclaba en la misma tabla, y el lodge lo vio como lo que parecía: «al
        # seleccionar un rango de fechas continúa mostrando todas las fechas». Ahora la
        # tabla es del período, y lo que cae fuera va APARTE —contado y a un clic— para no
        # volver a esconder lo del mes que viene. Ver vouchers.pendientes_de_la_alerta.
        alerta = vo.pendientes_de_la_alerta(conn, desde, hasta)
        return {
            "desde": desde, "hasta": hasta, "proveedor": proveedor or "",
            "vouchers": vo.listar(conn, desde, hasta, proveedor),
            "pendientes": [p for p in alerta if not p["fuera_del_periodo"]],
            "pendientes_fuera": [p for p in alerta if p["fuera_del_periodo"]],
            "proveedores": vo.proveedores(conn),
            "catalogo_proveedores": vo.catalogo_proveedores(conn),
            "siguiente_numero": vo.siguiente_numero(conn),
            "puede_escribir": bool(auth.puede(user, "controles_fin", escribir=True)),
        }
    finally:
        conn.close()


@app.get("/api/vouchers/reporte")
def vouchers_reporte(desde: str = None, hasta: str = None, proveedor: str = None,
                     user: dict = Depends(exige("controles_fin"))):
    """Lo que se le entrega a contabilidad: por proveedor, con su total."""
    import vouchers as vo
    desde, hasta = _vouchers_rango(desde, hasta)
    conn = get_connection()
    try:
        return vo.reporte(conn, desde, hasta, proveedor)
    finally:
        conn.close()


@app.get("/api/vouchers/proveedores")
def vouchers_proveedores(user: dict = Depends(exige("controles_fin"))):
    """El catálogo de proveedores de los vouchers. Ver vouchers.catalogo_proveedores."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"proveedores": vo.catalogo_proveedores(conn)}
    finally:
        conn.close()


@app.post("/api/vouchers/proveedores")
async def vouchers_proveedor_crear(payload: dict,
                                   user: dict = Depends(exige("controles_fin", escribir=True))):
    """Da de alta un proveedor. Lo pidió el lodge: no había forma de agregar uno."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"status": "ok",
                "proveedor": vo.guardar_proveedor(conn, payload or {},
                                                  usuario=user.get("usuario"))}
    except vo.VoucherInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/vouchers/proveedores/{proveedor_id}")
async def vouchers_proveedor_editar(proveedor_id: int, payload: dict,
                                    user: dict = Depends(exige("controles_fin", escribir=True))):
    """Corrige un proveedor, o lo apaga/enciende con `activo`. No se borra: los vouchers
    viejos siguen nombrándolo."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"status": "ok",
                "proveedor": vo.guardar_proveedor(conn, payload or {}, proveedor_id,
                                                  usuario=user.get("usuario"))}
    except vo.VoucherInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/vouchers")
async def vouchers_crear(payload: dict,
                         user: dict = Depends(exige("controles_fin", escribir=True))):
    """Abre el voucher de un servicio pendiente."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"status": "ok",
                "voucher": vo.crear(conn, payload, usuario=user.get("usuario"))}
    except vo.VoucherInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.post("/api/vouchers/{voucher_id}")
async def vouchers_editar(voucher_id: int, payload: dict,
                          user: dict = Depends(exige("controles_fin", escribir=True))):
    """Corrige un voucher. El número y el servicio no se tocan: ver vouchers.actualizar."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"status": "ok",
                "voucher": vo.actualizar(conn, voucher_id, payload,
                                         usuario=user.get("usuario"))}
    except vo.VoucherInvalido as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        conn.close()


@app.delete("/api/vouchers/{voucher_id}")
def vouchers_borrar(voucher_id: int,
                    user: dict = Depends(exige("controles_fin", escribir=True))):
    """Borra un voucher. El servicio vuelve a salir como pendiente y el número NO se
    reutiliza: ese consecutivo ya viajó en un PDF."""
    import vouchers as vo
    conn = get_connection()
    try:
        return {"status": "ok", "borrado": vo.borrar(conn, voucher_id)}
    except vo.VoucherInvalido as e:
        raise HTTPException(status_code=404, detail=str(e))
    finally:
        conn.close()


@app.get("/api/vouchers/{voucher_id}/pdf")
def vouchers_pdf_(voucher_id: int, descargar: int = 1,
                  user: dict = Depends(exige("controles_fin"))):
    """El voucher en PDF, para mandárselo al proveedor.

    `descargar=0` lo sirve EN LÍNEA, que es lo que necesita la vista previa: con
    `attachment` el navegador lo baja en vez de enseñarlo dentro del marco, y revisar
    cinco vouchers sería bajar cinco archivos.

    SE GENERA CADA VEZ y no se guarda: el día que se corrigiera el precio, un PDF
    guardado seguiría diciendo el de antes. Es lo mismo que hace la boleta de
    combustible.
    """
    import proveeduria as pv
    import vouchers as vo
    import vouchers_pdf as vpdf
    conn = get_connection()
    try:
        d = vo.voucher(conn, voucher_id)
        if not d:
            raise HTTPException(status_code=404, detail="Ese voucher no existe")
        # La razón social sale de la configuración de proveeduría, que es donde ya vive.
        buf = vpdf.generar(d, pv.cargar_config())
    finally:
        conn.close()
    como = "attachment" if descargar else "inline"
    return Response(
        content=buf.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'{como}; filename="Voucher_{d["numero"]}.pdf"'})


@app.get("/api/controles-fin/resumen")
def controles_fin_resumen(anio: int, user: dict = Depends(exige("controles_fin"))):
    import controles_fin as cf
    conn = get_connection()
    try:
        return cf.resumen(conn, user, anio)
    except Exception as e:
        _cf_error(e)
    finally:
        conn.close()


@app.get("/api/controles-fin/depto/{dept}")
def controles_fin_depto(dept: str, anio: int, user: dict = Depends(exige("controles_fin"))):
    import controles_fin as cf
    if not dept.isalnum():
        raise HTTPException(status_code=422, detail="Departamento inválido.")
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, dept):
            raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")
        ocultas = cf.cuentas_ocultas(conn, dept).get(dept, set())
        try:
            admin = cf.es_admin(user)
            d = cf.detalle(anio, dept, ver_nombres=admin, ocultas=ocultas, ver_ocultas=admin)
        except Exception as e:
            _cf_error(e)
        # Owner, 2026-12-15: contabilidad + pedidos de Proveeduría = total de la cuenta.
        return cf.agregar_pedidos(conn, d, anio, dept, admin)
    finally:
        conn.close()


@app.get("/api/controles-fin/depto/{dept}/cuenta/{cuenta}")
def controles_fin_cuenta(dept: str, cuenta: str, anio: int, desde: int = 1, hasta: int = 12,
                         user: dict = Depends(exige("controles_fin"))):
    """El detalle de una cuenta OPEX del departamento: proveedores y líneas del mayor."""
    import controles_fin as cf
    if not dept.isalnum() or not 1 <= desde <= hasta <= 12:
        raise HTTPException(status_code=422, detail="Departamento o meses inválidos.")
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, dept):
            raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")
        if not cf.es_admin(user) and cuenta in cf.cuentas_ocultas(conn, dept).get(dept, set()):
            raise HTTPException(status_code=403, detail="Esa cuenta no es de este departamento.")
    finally:
        conn.close()
    try:
        return cf.gasto_de_cuenta(anio, dept, cuenta, desde, hasta)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        _cf_error(e)


@app.get("/api/controles-fin/depto/{dept}/horario")
def controles_fin_horario(dept: str, anio: int, desde: str, hasta: str,
                          user: dict = Depends(exige("controles_fin"))):
    """El labour schedule del departamento: turnos de SDG por persona y día."""
    import controles_fin as cf
    if not dept.isalnum():
        raise HTTPException(status_code=422, detail="Departamento inválido.")
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, dept):
            raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")
        try:
            return cf.horario(conn, anio, dept, desde, hasta, ver_nombres=cf.es_admin(user))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        except Exception as e:
            _cf_error(e)
    finally:
        conn.close()


@app.get("/api/controles-fin/semanas")
def controles_fin_semanas(anio: int, user: dict = Depends(exige("controles_fin"))):
    import controles_fin as cf
    try:
        return cf.semanas(anio)
    except Exception as e:
        _cf_error(e)


@app.get("/api/controles-fin/costo-ayb")
def controles_fin_costo_ayb(anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    import controles_fin as cf
    if not 1 <= mes <= 12:
        raise HTTPException(status_code=422, detail="Mes inválido.")
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, cf.DEPTO_AYB):
            raise HTTPException(status_code=403, detail="Alimentos y Bebidas no está asignado a tu usuario.")
        return cf.costos_ayb(conn, anio, mes)
    finally:
        conn.close()


def _ve_costo(conn, user, tipo):
    """Food y Beverage son de A&B (0120); la comida de empleados, de la Cafetería (0220)."""
    import controles_fin as cf
    import costo_ayb
    if tipo not in costo_ayb.TIPOS:
        raise HTTPException(status_code=422, detail="Tipo de costo inválido.")
    if not cf.puede_ver_depto(conn, user, costo_ayb.depto_de(tipo)):
        raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")


@app.get("/api/controles-fin/ayb/{tipo}")
def controles_fin_ayb(tipo: str, anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    """Food cost («food»), Beverage cost («bev») o comida de empleados («emp») del mes: compras día a día y vista principal."""
    import costo_ayb
    if tipo not in costo_ayb.TIPOS or not 1 <= mes <= 12 or not 2000 <= anio <= 2100:
        raise HTTPException(status_code=422, detail="Mes o tipo inválido.")
    conn = get_connection()
    try:
        _ve_costo(conn, user, tipo)
        try:
            return costo_ayb.mes_de_costo(conn, anio, mes, tipo)
        except Exception as e:
            _cf_error(e)
    finally:
        conn.close()


@app.put("/api/controles-fin/ayb/{tipo}/categoria")
def controles_fin_ayb_categoria(tipo: str, payload: dict, user: dict = Depends(exige("controles_fin", escribir=True))):
    """Corrige la categoría de un artículo: vale para todas sus compras."""
    import costo_ayb
    conn = get_connection()
    try:
        _ve_costo(conn, user, tipo)
        try:
            costo_ayb.corregir_categoria(conn, tipo, str(payload.get("articulo") or ""), str(payload.get("categoria") or ""),
                                         user.get("username") or "")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return {"ok": True}
    finally:
        conn.close()


@app.put("/api/controles-fin/ayb-nota/{fecha}")
def controles_fin_ayb_nota(fecha: str, payload: dict, user: dict = Depends(exige("controles_fin", escribir=True))):
    import costo_ayb
    conn = get_connection()
    try:
        tipo = str(payload.get("tipo") or "food")
        _ve_costo(conn, user, tipo)
        try:
            costo_ayb.guardar_nota(conn, fecha, str(payload.get("nota") or ""), user.get("username") or "", tipo)
        except ValueError:
            raise HTTPException(status_code=422, detail="Fecha inválida.")
        return {"ok": True}
    finally:
        conn.close()


@app.put("/api/controles-fin/costo-ayb/{fecha}")
def controles_fin_costo_ayb_guardar(fecha: str, payload: dict,
                                    user: dict = Depends(exige("controles_fin", escribir=True))):
    import controles_fin as cf
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, cf.DEPTO_AYB):
            raise HTTPException(status_code=403, detail="Alimentos y Bebidas no está asignado a tu usuario.")
        try:
            cf.guardar_costo_ayb(conn, fecha, payload.get("costo_food"), payload.get("costo_bev"),
                                 payload.get("nota") or "", user.get("username") or "")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e) or "Valor inválido.")
        return {"ok": True}
    finally:
        conn.close()


@app.get("/api/controles-fin/comps")
def controles_fin_comps(user: dict = Depends(current_user)):
    """Para el aviso de comps/in-house del Dashboard: lo ve cualquiera con sesión,
    porque el aviso es para toda la operación. No lleva plata."""
    import controles_fin as cf
    conn = get_connection()
    try:
        return {"dias": cf.comps_recientes(conn)}
    except Exception:
        return {"dias": []}
    finally:
        conn.close()


# ─────────── Indicadores diarios por departamento (owner, 2026-12-12) ───────────
# Kilos lavados (Lavandería), housekeeping del día (Rooms) y diésel de planta
# (Utilities). Cada uno lo ve quien tiene ese departamento asignado; ver indicadores.py.
def _ind_depto(conn, user, dept, nombre):
    import controles_fin as cf
    if not cf.puede_ver_depto(conn, user, dept):
        raise HTTPException(status_code=403, detail=f"{nombre} no está asignado a tu usuario.")


def _ind_mes(mes):
    if not 1 <= mes <= 12:
        raise HTTPException(status_code=422, detail="Mes inválido.")


@app.get("/api/controles-fin/kilos")
def controles_fin_kilos(anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    import indicadores as ind
    _ind_mes(mes)
    conn = get_connection()
    try:
        _ind_depto(conn, user, ind.DEPTO_LAVANDERIA, "Lavandería")
        return ind.kilos_del_mes(conn, anio, mes)
    finally:
        conn.close()


@app.put("/api/controles-fin/kilos/{fecha}")
def controles_fin_kilos_guardar(fecha: str, payload: dict,
                                user: dict = Depends(exige("controles_fin", escribir=True))):
    import indicadores as ind
    conn = get_connection()
    try:
        _ind_depto(conn, user, ind.DEPTO_LAVANDERIA, "Lavandería")
        try:
            ind.guardar_kilos(conn, fecha, payload.get("kilos") or {}, user.get("username") or "")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e) or "Valor inválido.")
        return {"ok": True}
    finally:
        conn.close()


@app.get("/api/controles-fin/housekeeping")
def controles_fin_housekeeping(anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    import indicadores as ind
    _ind_mes(mes)
    conn = get_connection()
    try:
        _ind_depto(conn, user, ind.DEPTO_ROOMS, "Rooms")
        return ind.housekeeping_del_mes(conn, anio, mes)
    finally:
        conn.close()


@app.put("/api/controles-fin/housekeeping/pesos")
def controles_fin_housekeeping_pesos(payload: dict, user: dict = Depends(exige("controles_fin", escribir=True))):
    import controles_fin as cf
    import indicadores as ind
    if not cf.es_admin(user):
        raise HTTPException(status_code=403, detail="Solo gerencia cambia el peso de los créditos.")
    conn = get_connection()
    try:
        try:
            ind.guardar_pesos(conn, payload.get("salida"), payload.get("estadia"))
        except (TypeError, ValueError) as e:
            raise HTTPException(status_code=422, detail=str(e) or "Valor inválido.")
        return {"ok": True}
    finally:
        conn.close()


@app.get("/api/controles-fin/diesel")
def controles_fin_diesel(anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    import indicadores as ind
    _ind_mes(mes)
    conn = get_connection()
    try:
        _ind_depto(conn, user, ind.DEPTO_UTILITIES, "Utilities")
        return ind.diesel_del_mes(conn, anio, mes)
    finally:
        conn.close()


@app.put("/api/controles-fin/diesel/{fecha}")
def controles_fin_diesel_guardar(fecha: str, payload: dict,
                                 user: dict = Depends(exige("controles_fin", escribir=True))):
    import indicadores as ind
    conn = get_connection()
    try:
        _ind_depto(conn, user, ind.DEPTO_UTILITIES, "Utilities")
        try:
            ind.guardar_lectura(conn, fecha, payload.get("litros"), payload.get("nota") or "",
                                user.get("username") or "")
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e) or "Valor inválido.")
        return {"ok": True}
    finally:
        conn.close()


def _foto_housekeeping_periodica():
    """Cada media hora guarda el estado de housekeeping de Opera: así la primera foto
    del día (la carga de la mañana) existe aunque nadie abra la pantalla."""
    import time as _time
    import indicadores as ind
    _time.sleep(90)
    while True:
        try:
            ind.foto_periodica(get_connection)
        except Exception as e:
            print(f"[housekeeping] no se pudo leer Opera: {type(e).__name__}: {str(e)[:160]}")
        _time.sleep(30 * 60)


def _arrancar_foto_housekeeping():
    import threading
    try:
        import opera_cloud as oc
        if oc._faltantes():
            return
    except Exception:
        return
    if _corren_las_pruebas():
        return
    threading.Thread(target=_foto_housekeeping_periodica, daemon=True).start()


_arrancar_foto_housekeeping()


@app.get("/api/controles-fin/areas")
def controles_fin_areas(user: dict = Depends(exige("usuarios", escribir=True))):
    import controles_fin as cf
    conn = get_connection()
    try:
        return {"usuarios": cf.listar_areas(conn)}
    finally:
        conn.close()


@app.put("/api/controles-fin/areas/{usuario_id}")
def controles_fin_areas_guardar(usuario_id: int, payload: dict,
                                user: dict = Depends(exige("usuarios", escribir=True))):
    import controles_fin as cf
    conn = get_connection()
    try:
        cf.guardar_areas(conn, usuario_id, list(payload.get("deptos") or []))
        return {"ok": True}
    finally:
        conn.close()


@app.get("/api/controles-fin/depto/{dept}/comentarios")
def controles_fin_comentarios(dept: str, anio: int, mes: int, user: dict = Depends(exige("controles_fin"))):
    """Los comentarios de fin de mes del departamento (OPEX y Overtime)."""
    import controles_fin as cf
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, dept):
            raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")
        return cf.comentarios(conn, dept, anio, mes)
    finally:
        conn.close()


@app.put("/api/controles-fin/depto/{dept}/comentarios")
def controles_fin_comentarios_guardar(dept: str, payload: dict,
                                      user: dict = Depends(exige("controles_fin", escribir=True))):
    """Guarda la respuesta de un apartado. Vacío = se borra."""
    import controles_fin as cf
    conn = get_connection()
    try:
        if not cf.puede_ver_depto(conn, user, dept):
            raise HTTPException(status_code=403, detail="Ese departamento no está asignado a tu usuario.")
        try:
            cf.guardar_comentario(conn, dept, int(payload.get("anio") or 0), int(payload.get("mes") or 0),
                                  str(payload.get("seccion") or ""), str(payload.get("texto") or ""),
                                  user.get("username") or str(user.get("id")))
        except (ValueError, TypeError) as e:
            raise HTTPException(status_code=422, detail=str(e) or "Valor inválido.")
        return {"ok": True}
    finally:
        conn.close()


@app.put("/api/controles-fin/pedidos-mapa")
def controles_fin_pedidos_mapa(payload: dict, user: dict = Depends(exige("usuarios", escribir=True))):
    """A qué departamento y cuenta de FinPlan va una bodega (y cuenta de la hoja) de
    Proveeduría. dept vacío = no va al Checkbook; quitar = vuelve a la regla por defecto."""
    import controles_fin as cf
    conn = get_connection()
    try:
        try:
            if payload.get("quitar"):
                cf.quitar_asignacion_pedido(conn, payload.get("bodega"), payload.get("cuenta_pv"))
            else:
                cf.asignar_pedido(conn, payload.get("bodega"), payload.get("cuenta_pv"),
                                  payload.get("dept"), payload.get("cuenta"),
                                  user.get("username") or str(user.get("id")))
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))
        return {"ok": True}
    finally:
        conn.close()


@app.put("/api/controles-fin/depto/{dept}/cuenta/{cuenta}/visible")
def controles_fin_cuenta_visible(dept: str, cuenta: str, payload: dict,
                                 user: dict = Depends(exige("usuarios", escribir=True))):
    """Marcar o desmarcar una cuenta del departamento (solo quien administra usuarios)."""
    import controles_fin as cf
    conn = get_connection()
    try:
        cf.marcar_cuenta(conn, dept, cuenta, bool(payload.get("visible")),
                         user.get("username") or str(user.get("id")))
        return {"ok": True}
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    finally:
        conn.close()


class _FrontendSinCache(StaticFiles):
    """Sirve el frontend pidiendo al navegador que revise si hay versión nueva.

    Toda la aplicación es un solo index.html. Si el navegador se lo guarda en caché,
    después de un despliegue se sigue viendo la pantalla vieja y parece que el cambio
    no funcionó — y no hay forma de darse cuenta desde el sistema. Las fuentes y las
    fotos sí se dejan cachear: pesan y casi nunca cambian.
    """

    async def get_response(self, path, scope):
        respuesta = await super().get_response(path, scope)
        es_html = path.endswith((".html", "/")) or path in ("", ".") or \
            (respuesta.headers.get("content-type") or "").startswith("text/html")
        if es_html:
            respuesta.headers["Cache-Control"] = "no-cache, must-revalidate"
        elif respuesta.status_code == 200 and path.replace("\\", "/").startswith("assets/"):
            # Solo lo de assets/: es lo único que se puede dar por inmutable.
            respuesta.headers["Cache-Control"] = CACHE_ASSETS
        return respuesta


app.mount("/", _FrontendSinCache(directory=frontend_dir, html=True), name="frontend")
