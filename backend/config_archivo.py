"""Leer y escribir los archivos de configuración sin poder perderlos a medias.

POR QUÉ EXISTE ESTE MÓDULO. `open(ruta, "w")` VACÍA el archivo antes de escribir la
primera letra. Si el proceso se muere en ese hueco —y un despliegue de Railway corta el
contenedor en cualquier momento— lo que queda en el disco es un archivo de cero bytes o
un JSON cortado por la mitad.

Y entonces no falla nada, que es lo peor: quien lo lee hace `json.load`, recibe un error,
se queda con los valores por defecto y sigue como si el archivo nunca hubiera existido.

ESO SE LLEVÓ EL ENLACE DE LAVANDERÍA. El código del ÚNICO enlace del hotel vive en uno de
estos archivos. Al perderse, todos los enlaces mandados por WhatsApp y todos los QR
pegados en los cuartos empezaron a contestar «Enlace no válido»; y la primera persona que
abrió la pantalla de Housekeeping acuñó un código nuevo encima, que es lo que volvió la
pérdida definitiva.

Tres reglas, y las tres hacen falta:

  · SE ESCRIBE APARTE Y SE MUEVE ENCIMA. `os.replace` es atómico: en el disco queda o el
    archivo viejo entero o el nuevo entero, nunca medio. El hueco deja de existir.

  · SE GUARDA LA COPIA ANTERIOR. Si el bueno no se puede leer —porque ya estaba roto de
    antes, o porque el disco se corrompió— se lee la copia antes de darse por vencido.

  · UN ARCHIVO ILEGIBLE NO ES UN ARCHIVO VACÍO. `leer()` dice CUÁL de las dos cosas pasó.
    Quien guarda un secreto mira ese estado y NO acuña uno nuevo encima de algo que a lo
    mejor todavía se puede recuperar: un enlace que hoy no abre se arregla; uno que se
    sobrescribió no vuelve.

No se usa para la base de datos: SQLite ya se encarga de eso. Esto es solo para los
archivos JSON de configuración que hay al lado.
"""
import json
import os
import tempfile

# Lo que devuelve `leer` como segundo valor.
OK = "ok"                  # se leyó
NO_EXISTE = "no_existe"    # nunca se escribió, o se borró: no hay nada que perder
ILEGIBLE = "ilegible"      # HAY un archivo y no se entiende. Cuidado con lo que se pisa.


def _copia(ruta):
    return ruta + ".bak"


def leer(ruta):
    """Devuelve (datos, estado). `datos` es None si no se pudo leer nada.

    Se intenta el archivo y, si no se deja, la copia anterior. Que la copia sirva se
    informa igual como `ok`: para quien llama es un archivo que se leyó.

    `utf-8-sig` porque alguna vez se editó a mano desde Windows y quedó con BOM.
    """
    for candidato in (ruta, _copia(ruta)):
        if not os.path.exists(candidato):
            continue
        try:
            with open(candidato, encoding="utf-8-sig") as f:
                return json.load(f), OK
        except (OSError, ValueError):
            continue

    # Si el archivo principal ESTÁ pero no se pudo leer, esto no es «no hay nada»: es
    # «hay algo y está roto», y las dos cosas se tratan distinto más arriba.
    if os.path.exists(ruta):
        return None, ILEGIBLE
    return None, NO_EXISTE


def estado(ruta):
    """Solo el estado, para quien ya tiene los datos y lo único que quiere es saber si
    puede escribir encima sin riesgo."""
    return leer(ruta)[1]


def escribir(ruta, datos):
    """Guarda el JSON de forma que no pueda quedar a medias. Devuelve `datos`.

    El archivo temporal se crea EN LA MISMA CARPETA a propósito: `os.replace` solo es
    atómico dentro del mismo sistema de archivos, y la carpeta de datos del lodge es un
    volumen aparte del disco del contenedor.
    """
    carpeta = os.path.dirname(ruta) or "."
    os.makedirs(carpeta, exist_ok=True)

    # La copia se hace ANTES de tocar nada, con lo que haya ahora mismo en el disco.
    if os.path.exists(ruta):
        try:
            with open(ruta, "rb") as origen:
                contenido = origen.read()
            # Una copia vacía no es una copia: si lo que hay ya estaba roto, guardarlo
            # taparía la copia buena que quizá todavía estaba ahí.
            if contenido.strip():
                with open(_copia(ruta), "wb") as destino:
                    destino.write(contenido)
        except OSError:
            pass          # sin copia se sigue: lo importante es no romper el bueno

    descriptor, temporal = tempfile.mkstemp(dir=carpeta, prefix=".tmp_",
                                            suffix=".json")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, indent=2)
            f.flush()
            # Al disco de verdad antes de mover: sin esto el contenido puede estar
            # todavía en memoria del sistema cuando el contenedor se apaga, y el
            # archivo nuevo aparece con el nombre bueno y por dentro vacío.
            os.fsync(f.fileno())
        os.replace(temporal, ruta)
    except BaseException:
        try:
            os.unlink(temporal)
        except OSError:
            pass
        raise
    return datos
