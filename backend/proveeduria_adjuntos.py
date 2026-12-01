"""La prueba digital de cada paso de una orden de compra.

QUÉ GUARDA. La factura que mandó el proveedor, la foto de lo que llegó al punto de
entrega, la del conteo en la bodega. Una por paso, o varias.

POR QUÉ HACE FALTA. `pv_paso` ya dice quién dio cada paso y cuándo; eso contesta «quién
lo marcó». Lo que no contesta es «qué fue lo que vio», y esa es la pregunta que se hace
el día que una caja no aparece. O está la foto, o no está.

POR QUÉ ESTE MÓDULO ES TAN CORTO. Todo lo difícil —comprobar que los bytes son de verdad
una imagen o un PDF, el tope de tamaño, un nombre de carpeta que no se salga del
volumen— ya está resuelto UNA VEZ en `archivos.py`, y lo usan también los pasaportes y
los tiquetes del SINAC. Escribir aquí una tercera copia de esas comprobaciones sería la
forma de que una se corrija y las otras dos no.
"""
import os

import archivos
from init_db import DB_PATH

# Se acepta lo mismo que en los tiquetes del SINAC: imágenes —una foto del albarán, del
# camión, de la estiba— y PDF, que es como llega una factura electrónica.
TIPOS = dict(archivos.IMAGENES)
TIPOS.update(archivos.DOCUMENTOS)

LIMITE_BYTES = archivos.LIMITE_BYTES


class AdjuntoInvalido(Exception):
    """Lo que llegó no es una prueba que se pueda guardar."""


def carpeta():
    """Dónde viven las pruebas: al lado de la base, dentro del volumen."""
    return os.path.join(os.path.dirname(DB_PATH), "proveeduria")


def revisar(datos):
    """Comprueba el archivo ANTES de tocar el disco. Devuelve (extensión, tipo)."""
    try:
        return archivos.revisar(datos, TIPOS, que="archivo")
    except archivos.ArchivoInvalido as e:
        raise AdjuntoInvalido(str(e))


def guardar(conn, paso_id, datos, titulo=None, quien=None):
    """Escribe la prueba en el disco y su fila en la base. Devuelve la fila.

    EL ORDEN IMPORTA: primero el archivo, después la fila. Al revés, un fallo al escribir
    dejaría una fila que promete una prueba que no existe, y quien la busque el día del
    reclamo encontraría un botón que no abre nada. Así, lo peor que puede pasar es un
    archivo huérfano en el disco, que no le miente a nadie.
    """
    paso = conn.execute(
        "SELECT id, documento_id, paso FROM pv_paso WHERE id = ?", (paso_id,)).fetchone()
    if not paso:
        raise AdjuntoInvalido("Ese paso de la orden no existe.")
    ext, _mime = revisar(datos)
    # La carpeta es la del DOCUMENTO, no la del paso: todas las pruebas de una misma
    # orden quedan juntas, que es como se buscan cuando hay que reclamar.
    relativa = archivos.escribir(
        carpeta(), archivos.nombre_nuevo(f"orden_{paso['documento_id']}", ext), datos)
    cur = conn.execute(
        """INSERT INTO pv_adjunto (paso_id, archivo, bytes, titulo, subido_por)
           VALUES (?,?,?,?,?)""",
        (paso_id, relativa, len(datos), _texto(titulo), quien))
    conn.commit()
    return dict(conn.execute("SELECT * FROM pv_adjunto WHERE id = ?",
                             (cur.lastrowid,)).fetchone())


def de_los_pasos(conn, paso_ids):
    """{paso_id: [adjuntos]} de una tanda de pasos, en una sola consulta.

    En una sola y no una por paso: la ventana de una orden pinta su historial entero, y
    con una consulta por fila sería una ventana que tarda más cuanto más completa esté
    la trazabilidad — justo al revés de lo que conviene.
    """
    if not paso_ids:
        return {}
    marcas = ",".join("?" for _ in paso_ids)
    salida = {}
    for fila in conn.execute(
            f"""SELECT id, paso_id, archivo, bytes, titulo, subido_por, subido_en
                  FROM pv_adjunto WHERE paso_id IN ({marcas}) ORDER BY id""",
            list(paso_ids)):
        d = dict(fila)
        # El tipo viaja a la pantalla para que sepa si puede enseñarlo como imagen o
        # tiene que ofrecer abrirlo. La ruta NO viaja: es de dentro del servidor.
        d["tipo"] = archivos.tipo_por_nombre(d.pop("archivo"))
        salida.setdefault(d["paso_id"], []).append(d)
    return salida


def fila(conn, adjunto_id):
    f = conn.execute("SELECT * FROM pv_adjunto WHERE id = ?", (adjunto_id,)).fetchone()
    return dict(f) if f else None


def ruta_de(fila_adjunto):
    """La ruta en disco de una fila, o None si el archivo ya no está."""
    return archivos.ruta_en(carpeta(), fila_adjunto["archivo"])


def tipo_de(fila_adjunto):
    return archivos.tipo_por_nombre(fila_adjunto["archivo"])


def borrar(conn, adjunto_id):
    """Quita la fila y el archivo. Devuelve True si había algo que quitar.

    La fila se borra aunque el archivo ya no esté: una fila que promete una prueba
    perdida es peor que no tener fila, porque la pantalla la cuenta como que hay prueba.
    """
    f = fila(conn, adjunto_id)
    if not f:
        return False
    destino = ruta_de(f)
    conn.execute("DELETE FROM pv_adjunto WHERE id = ?", (adjunto_id,))
    conn.commit()
    if destino:
        try:
            os.remove(destino)
        except OSError:
            pass
    return True


def _texto(valor):
    limpio = " ".join(str(valor or "").split())
    return limpio or None
