"""Los reportes de mantenimiento del hotel: hacerlos, seguirlos y cerrarlos.

REEMPLAZA UN FORMULARIO DE GOOGLE que el lodge ya usaba. Los campos son los mismos, a
propósito: quien reporta no tiene que aprender nada nuevo, y los reportes viejos de la
hoja se pueden traer sin inventar correspondencias.

QUÉ AGREGA SOBRE EL FORMULARIO, que es la razón de traerlo aquí. Un formulario recoge; no
sigue. La hoja de respuestas tenía una columna «Estado» que alguien escribía a mano, lo
cual quiere decir que casi nunca estaba al día: nadie abre una hoja de cálculo para decir
que arregló una cerradura. Aquí el estado lo mueve quien hace el trabajo, desde la misma
pantalla donde ve el reporte, y queda escrito cuándo y quién.

QUIEN REPORTA NO NECESITA CUENTA. Se entra por un enlace o un QR pegado en cada área,
igual que la página de lavandería. El mucamo que encuentra una fuga reporta desde su
teléfono; el seguimiento y el cierre viven dentro de la aplicación, con permiso.
"""
import datetime
import os
import secrets

import archivos
import config_archivo
from init_db import DB_PATH

# EL CAMINO DE UN REPORTE. Tres estados y no más: cada estado que se agrega es uno que
# alguien tiene que acordarse de marcar, y un estado que nadie marca es peor que no
# tenerlo porque hace que la lista mienta.
ESTADOS = ("Reportado", "En proceso", "Resuelto")
ESTADO_INICIAL = "Reportado"
ESTADO_FINAL = "Resuelto"

# Lo que ofrece el formulario, tomado del de Google. Son SUGERENCIAS y no una lista
# cerrada: el día que el lodge estrene un área, escribirla tiene que alcanzar. Lo que de
# verdad se ofrece sale de lo que ya se usó (ver `sugerencias`).
PRIORIDADES = ("Alta", "Media", "Baja")
AREAS = ("Habitaciones", "Cabinas", "Restaurante", "Bar", "Cocina", "Spa", "Piscina",
         "Lavandería", "Bodega", "Áreas comunes", "Senderos", "Muelle", "Oficina")
NATURALEZAS = ("Electricidad", "Plomería", "Carpintería", "Refrigeración",
               "Aire acondicionado", "Pintura", "Cerrajería", "Red / internet",
               "Mobiliario", "Electrodomésticos", "Estructura", "Otro")

# Cuántos días se guardan las fotos de un reporte DESPUÉS de cerrarlo.
#
# TREINTA, y el número tiene las dos razones puestas una contra la otra. El volumen no
# puede crecer sin límite: un reporte con tres fotos son unos 2 MB, y cien reportes al
# mes son 200 MB al año guardando algo que ya no se mira. Pero borrarlas en el momento
# del cierre borra también la prueba de que el daño existió, que es lo único que sostiene
# cobrárselo a un huésped — y eso se descubre semanas después, cuando llega el reclamo.
#
# Un mes cubre ese reclamo y deja el volumen acotado. Cambiarlo es cambiar este número.
DIAS_QUE_SE_GUARDA_LA_FOTO = 30

TIPOS = dict(archivos.IMAGENES)
LIMITE_BYTES = archivos.LIMITE_BYTES


class ReporteInvalido(Exception):
    """Lo que llegó no se puede guardar como reporte."""


# ---------------------------------------------------------------------------
# El enlace público
# ---------------------------------------------------------------------------
# UN SOLO ENLACE PARA TODO EL HOTEL, como el de lavandería y por lo mismo: se pega un QR
# en cada área y se manda por WhatsApp. Un enlace por área obligaría a mantener trece
# enlaces y a que alguien eligiera el correcto, que es justo lo que el formulario pregunta.

def _ruta_config():
    return os.path.join(os.path.dirname(DB_PATH), "config_mantenimiento.json")


def cargar_config():
    datos, _ = config_archivo.leer(_ruta_config())
    return datos if isinstance(datos, dict) else {}


def _escribir_config(cfg):
    config_archivo.escribir(_ruta_config(), cfg)


def token(crear=True):
    """El código del enlace público. Se crea solo la primera vez que hace falta.

    NO SE ACUÑA UNO NUEVO SOBRE UN ARCHIVO ILEGIBLE, por lo mismo que en lavandería: ahí
    esa línea convirtió un enlace roto en un enlace perdido, y este QR va pegado en trece
    áreas. Ver housekeeping.token_general() y config_archivo.
    """
    datos, estado = config_archivo.leer(_ruta_config())
    cfg = datos if isinstance(datos, dict) else {}
    if not cfg.get("token") and crear and estado != config_archivo.ILEGIBLE:
        cfg["token"] = secrets.token_urlsafe(9)
        _escribir_config(cfg)
    return cfg.get("token")


def rehacer_token():
    """Cambia el enlace. El anterior deja de abrir — que es el punto si se filtró."""
    cfg = cargar_config()
    cfg["token"] = secrets.token_urlsafe(9)
    _escribir_config(cfg)
    return cfg["token"]


def token_valido(valor):
    esperado = token(crear=False)
    if not esperado or not valor:
        return False
    return secrets.compare_digest(str(valor), str(esperado))


# ---------------------------------------------------------------------------
# Las fotos
# ---------------------------------------------------------------------------

def carpeta():
    """Dónde viven las fotos: al lado de la base, dentro del volumen."""
    return os.path.join(os.path.dirname(DB_PATH), "mantenimiento")


def revisar_foto(datos):
    """Comprueba que sea una imagen de verdad ANTES de tocar el disco."""
    try:
        return archivos.revisar(datos, TIPOS, que="foto")
    except archivos.ArchivoInvalido as e:
        raise ReporteInvalido(str(e))


def guardar_foto(conn, reporte_id, datos, titulo=None, quien=None):
    """Escribe la foto en el disco y su fila. Devuelve la fila.

    EL ORDEN IMPORTA: primero el archivo, después la fila. Al revés, un fallo al escribir
    dejaría una fila que promete una foto que no existe, y quien la busque encontraría un
    botón que no abre nada. Así, lo peor que pasa es un archivo huérfano, que no le miente
    a nadie.
    """
    if not conn.execute("SELECT 1 FROM mant_reporte WHERE id = ?",
                        (reporte_id,)).fetchone():
        raise ReporteInvalido("Ese reporte no existe.")
    ext, _mime = revisar_foto(datos)
    relativa = archivos.escribir(
        carpeta(), archivos.nombre_nuevo(f"reporte_{reporte_id}", ext), datos)
    cur = conn.execute(
        "INSERT INTO mant_foto (reporte_id, archivo, bytes, titulo, subido_por) "
        "VALUES (?,?,?,?,?)",
        (reporte_id, relativa, len(datos), _texto(titulo) or None, quien))
    conn.commit()
    return dict(conn.execute("SELECT * FROM mant_foto WHERE id = ?",
                             (cur.lastrowid,)).fetchone())


def fotos_de(conn, reporte_ids):
    """{reporte_id: [fotos]} de una tanda, en una sola consulta.

    En una sola y no una por reporte: la pantalla pinta una lista entera, y con una
    consulta por fila sería una pantalla que tarda más cuanto más trabajo haya.
    """
    if not reporte_ids:
        return {}
    marcas = ",".join("?" for _ in reporte_ids)
    salida = {}
    for fila in conn.execute(
            f"""SELECT id, reporte_id, archivo, bytes, titulo, subido_por, subido_en,
                       borrada_en
                  FROM mant_foto WHERE reporte_id IN ({marcas}) ORDER BY id""",
            list(reporte_ids)):
        d = dict(fila)
        # LA RUTA NO VIAJA a la pantalla: es de dentro del servidor. Lo que viaja es si
        # todavía está y de qué tipo es.
        d["esta"] = bool(d["archivo"]) and not d["borrada_en"]
        d["tipo"] = archivos.tipo_por_nombre(d.pop("archivo") or "")
        salida.setdefault(d["reporte_id"], []).append(d)
    return salida


def fila_foto(conn, foto_id):
    f = conn.execute("SELECT * FROM mant_foto WHERE id = ?", (foto_id,)).fetchone()
    return dict(f) if f else None


def ruta_de(fila):
    if not fila or not fila.get("archivo") or fila.get("borrada_en"):
        return None
    return archivos.ruta_en(carpeta(), fila["archivo"])


def borrar_fotos_del_reporte(conn, reporte_id):
    """Borra del disco las fotos de ese reporte. Deja la fila, marcada.

    LA FILA SE QUEDA, y no es un detalle: borrarla haría que el historial dijera que ese
    reporte nunca tuvo foto, que es distinto de «tuvo una y se borró al cerrarlo». La
    primera es mentira; la segunda es lo que pasó.
    """
    cuantas = 0
    for f in conn.execute(
            "SELECT id, archivo FROM mant_foto "
            "WHERE reporte_id = ? AND archivo IS NOT NULL AND borrada_en IS NULL",
            (reporte_id,)).fetchall():
        destino = archivos.ruta_en(carpeta(), f["archivo"])
        if destino:
            try:
                os.remove(destino)
            except OSError:
                pass
        conn.execute(
            "UPDATE mant_foto SET borrada_en = datetime('now') WHERE id = ?", (f["id"],))
        cuantas += 1
    conn.commit()
    return cuantas


def limpiar_fotos_viejas(conn, dias=None):
    """Borra las fotos de los reportes cerrados hace más de `dias`. Cuántas borró.

    ES EL MECANISMO DE VERDAD, ahora que el plazo son 30 días: cerrar un reporte no borra
    nada, solo arranca el reloj. Esto se llama al abrir la pantalla y al arrancar, que es
    suficiente — no hace falta un proceso aparte para algo que puede esperar a que
    alguien mire.

    SE BORRA EL ARCHIVO, NO LA FILA. Borrar la fila haría que el historial dijera que ese
    reporte nunca tuvo foto, que es distinto de «tuvo una y venció el plazo».
    """
    dias = DIAS_QUE_SE_GUARDA_LA_FOTO if dias is None else dias
    limite = (datetime.date.today() - datetime.timedelta(days=max(0, dias))).isoformat()
    cuantas = 0
    for r in conn.execute(
            """SELECT DISTINCT r.id FROM mant_reporte r
                 JOIN mant_foto f ON f.reporte_id = r.id
                WHERE r.estado = ? AND r.cerrado_en IS NOT NULL
                  AND substr(r.cerrado_en, 1, 10) <= ?
                  AND f.archivo IS NOT NULL AND f.borrada_en IS NULL""",
            (ESTADO_FINAL, limite)).fetchall():
        cuantas += borrar_fotos_del_reporte(conn, r[0])
    return cuantas


# ---------------------------------------------------------------------------
# Los reportes
# ---------------------------------------------------------------------------

def _texto(valor):
    return " ".join(str(valor or "").split())


def crear(conn, datos, usuario=None):
    """Guarda un reporte nuevo. Devuelve el reporte.

    PIDE POCO Y GUARDA LO QUE VENGA. Lo único obligatorio es la descripción y dónde:
    sin eso el reporte no sirve para nada. Todo lo demás es mejor tenerlo que no, pero
    exigirlo consigue que alguien que ve una fuga a las once de la noche cierre el
    formulario y no reporte — y entonces la fuga no existe para nadie.
    """
    descripcion = _texto(datos.get("descripcion"))
    area = _texto(datos.get("area"))
    ubicacion = _texto(datos.get("ubicacion"))
    if not descripcion:
        raise ReporteInvalido("Falta decir qué pasa.")
    if not area and not ubicacion:
        raise ReporteInvalido("Falta decir dónde: el área, o la cabina o habitación.")

    severidad = datos.get("severidad")
    try:
        severidad = int(severidad) if str(severidad or "").strip() else None
    except (TypeError, ValueError):
        severidad = None
    if severidad is not None and not 1 <= severidad <= 5:
        raise ReporteInvalido("La severidad va del 1 al 5.")

    hoy = datetime.date.today().isoformat()
    cur = conn.execute(
        """INSERT INTO mant_reporte (reportado_por, fecha, hora, prioridad, area,
               ubicacion, naturaleza, descripcion, severidad, estado)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (_texto(datos.get("reportado_por")) or None,
         _texto(datos.get("fecha")) or hoy,
         _texto(datos.get("hora")) or None,
         _texto(datos.get("prioridad")) or None,
         area or None, ubicacion or None,
         _texto(datos.get("naturaleza")) or None,
         descripcion, severidad, ESTADO_INICIAL))
    reporte_id = cur.lastrowid
    conn.execute(
        "INSERT INTO mant_paso (reporte_id, estado, nota, usuario) VALUES (?,?,?,?)",
        (reporte_id, ESTADO_INICIAL, "Reportado",
         usuario or _texto(datos.get("reportado_por")) or None))
    conn.commit()
    return reporte(conn, reporte_id)


def reporte(conn, reporte_id):
    """Un reporte entero, con su historial y sus fotos."""
    f = conn.execute("SELECT * FROM mant_reporte WHERE id = ?", (reporte_id,)).fetchone()
    if not f:
        return None
    d = dict(f)
    d["pasos"] = [dict(p) for p in conn.execute(
        "SELECT estado, nota, usuario, fecha FROM mant_paso "
        "WHERE reporte_id = ? ORDER BY id", (reporte_id,))]
    d["fotos"] = fotos_de(conn, [reporte_id]).get(reporte_id, [])
    d["dias_abierto"] = _dias_abierto(d)
    return d


def _dias_abierto(d):
    """Cuántos días lleva abierto. Es lo que convierte una lista en una alarma.

    Un reporte de hace tres semanas y uno de esta mañana se leen igual en una lista
    ordenada por fecha; con este número, el viejo salta.
    """
    if d.get("estado") == ESTADO_FINAL:
        return None
    try:
        desde = datetime.date.fromisoformat((d.get("fecha") or "")[:10])
    except ValueError:
        return None
    return (datetime.date.today() - desde).days


def listar(conn, estado=None, desde=None, hasta=None, limite=300):
    """Los reportes que pida el filtro, con sus fotos y el estado.

    SIN LAS LÍNEAS DEL HISTORIAL: la lista no las necesita y traerlas sería una consulta
    por reporte. El historial se trae al abrir uno.
    """
    donde, params = [], []
    if estado:
        donde.append("estado = ?")
        params.append(estado)
    if desde:
        donde.append("fecha >= ?")
        params.append(desde)
    if hasta:
        donde.append("fecha <= ?")
        params.append(hasta)
    sql = "SELECT * FROM mant_reporte"
    if donde:
        sql += " WHERE " + " AND ".join(donde)
    # LO ABIERTO PRIMERO Y LO VIEJO ARRIBA: una lista de mantenimiento se mira para
    # decidir qué hacer hoy, no para leer historia. Ordenada solo por fecha, lo que lleva
    # tres semanas sin resolverse se hunde debajo de lo de esta mañana.
    sql += (" ORDER BY CASE estado WHEN 'Resuelto' THEN 1 ELSE 0 END, "
            "fecha ASC, id ASC LIMIT ?")
    filas = [dict(r) for r in conn.execute(sql, params + [max(1, min(int(limite or 300),
                                                                    1000))])]
    fotos = fotos_de(conn, [f["id"] for f in filas])
    for f in filas:
        f["fotos"] = fotos.get(f["id"], [])
        f["dias_abierto"] = _dias_abierto(f)
    return filas


def conteo(conn):
    """Cuántos hay en cada estado y cuántos llevan mucho abiertos.

    Es lo que permite que la pestaña diga un número sin traer la lista, y lo que hace que
    un reporte olvidado se vea desde el menú en vez de dentro de una pantalla.
    """
    por_estado = {e: 0 for e in ESTADOS}
    for r in conn.execute("SELECT estado, COUNT(*) FROM mant_reporte GROUP BY estado"):
        por_estado[r[0]] = r[1]
    abiertos = sum(v for k, v in por_estado.items() if k != ESTADO_FINAL)
    hace_una_semana = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()
    viejos = conn.execute(
        "SELECT COUNT(*) FROM mant_reporte WHERE estado != ? AND fecha < ?",
        (ESTADO_FINAL, hace_una_semana)).fetchone()[0]
    return {"por_estado": por_estado, "abiertos": abiertos, "viejos": viejos}


def avanzar(conn, reporte_id, estado, nota="", usuario=None):
    """Mueve un reporte de estado. Devuelve (reporte, avisos).

    AL CERRARLO EMPIEZA A CORRER EL PLAZO DE LAS FOTOS: se guardan 30 días más y después
    se borran solas. Se le dice a quien cierra, en vez de hacerlo callado — porque si
    hace falta guardar esa foto para un reclamo, hay que bajarla dentro de ese mes.
    """
    d = reporte(conn, reporte_id)
    if not d:
        raise ReporteInvalido("Ese reporte no existe.")
    estado = _texto(estado)
    if estado not in ESTADOS:
        raise ReporteInvalido(
            "Ese no es un estado de un reporte. Son: " + ", ".join(ESTADOS))
    avisos = []
    if d["estado"] == estado:
        return d, [f"El reporte ya estaba en «{estado}»."]

    nota = _texto(nota)
    cierra = estado == ESTADO_FINAL
    if cierra and not nota:
        # CERRAR PIDE DECIR QUÉ SE HIZO. Sin eso, «Resuelto» es una tecla para hacer
        # desaparecer un pendiente, y dentro de tres meses «¿qué se le hizo a la ducha
        # de la 14?» no tiene respuesta. Es la misma regla que asumir un faltante en
        # proveeduría.
        raise ReporteInvalido("Para cerrar un reporte hay que decir qué se hizo.")

    conn.execute(
        "UPDATE mant_reporte SET estado = ?, resolucion = ?, cerrado_en = ?, "
        "cerrado_por = ? WHERE id = ?",
        (estado, nota or d["resolucion"],
         datetime.datetime.now().isoformat(timespec="seconds") if cierra else None,
         usuario if cierra else None, reporte_id))
    conn.execute(
        "INSERT INTO mant_paso (reporte_id, estado, nota, usuario) VALUES (?,?,?,?)",
        (reporte_id, estado, nota or None, usuario))
    conn.commit()

    if cierra:
        con_foto = sum(1 for f in d["fotos"] if f["esta"])
        if con_foto and DIAS_QUE_SE_GUARDA_LA_FOTO <= 0:
            cuantas = borrar_fotos_del_reporte(conn, reporte_id)
            avisos.append(
                f"Se borraron {cuantas} foto(s): las de un reporte cerrado no se "
                "guardan. Queda anotado que las hubo.")
        elif con_foto:
            # SE AVISA AHORA Y NO EL DÍA QUE SE BORREN. El día que se borren no hay nadie
            # mirando; hoy sí, y es quien puede bajarlas si las va a necesitar.
            avisos.append(
                f"Las {con_foto} foto(s) se guardan {DIAS_QUE_SE_GUARDA_LA_FOTO} días "
                "más y después se borran solas. Si hacen falta para un reclamo, "
                "bajalas antes.")
    return reporte(conn, reporte_id), avisos


def borrar(conn, reporte_id):
    """Borra un reporte entero, con sus fotos. Para el que se cargó por error."""
    d = reporte(conn, reporte_id)
    if not d:
        raise ReporteInvalido("Ese reporte no existe.")
    borrar_fotos_del_reporte(conn, reporte_id)
    conn.execute("DELETE FROM mant_foto WHERE reporte_id = ?", (reporte_id,))
    conn.execute("DELETE FROM mant_paso WHERE reporte_id = ?", (reporte_id,))
    conn.execute("DELETE FROM mant_reporte WHERE id = ?", (reporte_id,))
    conn.commit()
    return {"id": reporte_id, "descripcion": d["descripcion"]}


def sugerencias(conn):
    """Qué ofrecer en cada campo: lo de la lista más lo que ya se usó.

    SALE DE LO QUE SE USÓ y no solo de una lista escrita aquí: el día que el lodge
    estrene un área, escribirla una vez tiene que alcanzar para que aparezca la próxima.
    Es lo mismo que hace la ficha de un producto con las bodegas.
    """
    def usados(columna):
        return [r[0] for r in conn.execute(
            f"SELECT DISTINCT {columna} FROM mant_reporte "
            f"WHERE {columna} IS NOT NULL AND {columna} != '' ORDER BY {columna}")]

    def juntar(fijas, columna):
        vistos, salida = set(), []
        for v in list(fijas) + usados(columna):
            clave = v.strip().lower()
            if clave and clave not in vistos:
                vistos.add(clave)
                salida.append(v)
        return salida

    return {
        "prioridades": juntar(PRIORIDADES, "prioridad"),
        "areas": juntar(AREAS, "area"),
        "naturalezas": juntar(NATURALEZAS, "naturaleza"),
        "estados": list(ESTADOS),
    }
