"""La fecha y la hora DEL LODGE, que no son las del servidor.

EL PROBLEMA, Y ES VIEJO. El servidor corre en Railway, y Railway corre en UTC. Costa
Rica está seis horas atrás. Así que entre las seis de la tarde y la medianoche el «hoy»
del servidor YA ES MAÑANA, mientras en el lodge todavía es hoy.

Eso no es una rareza de calendario: es la hora en que recepción prepara el día
siguiente, cuando más se usa el sistema. Durante esas seis horas, todo lo que el
servidor decidía mirando su propio reloj miraba el día equivocado:

  · qué huésped enseña el código QR de una habitación —el de mañana, no el de hoy—;
  · desde qué día se le piden las reservas a Opera;
  · qué se cuenta como «de hoy» en housekeeping, restaurantes, mantenimiento y
    proveeduría.

Se fue tapando caso por caso: hay un comentario en 'alertas.py' explicando que 'hoy'
solo cuenta para un contador para que el error no se vea, y otro en la pantalla
adelantando el día de los tiquetes a mano. Cada parche nuevo había que acordarse de
escribirlo. Este módulo lo arregla en el único sitio donde se puede arreglar una vez:
preguntándole la fecha a un reloj que sabe dónde está el lodge.

POR QUÉ UN DESFASE FIJO Y NO UNA BASE DE ZONAS HORARIAS. Costa Rica no cambia la hora:
no tiene horario de verano desde 1992, y antes de eso lo intentó dos veces y lo quitó.
UTC-6 todo el año, siempre. Un desfase fijo no necesita que la imagen del contenedor
traiga la tabla de zonas horarias —'python:3.12-slim' no la trae completa— ni depende de
una variable de entorno que alguien tenga que acordarse de poner en Railway.

LO QUE ESTE MÓDULO NO TOCA. Las marcas de tiempo que ya están guardadas en la base
—todas las columnas que SQLite llena con datetime('now')— siguen en UTC y siguen
comparándose entre ellas en UTC. Cambiarlas partiría el historial en dos: las filas
viejas en una hora y las nuevas en otra, en la misma columna. Aquí se cambia lo que
DECIDE qué día es, no lo que quedó escrito.
"""
import datetime
import os

# Cuántas horas va el lodge por detrás de UTC. Se deja configurable por si algún día
# el sistema corre en otra propiedad, pero el valor de aquí es el bueno para Costa Rica
# y no hay que ponerlo en ningún lado.
try:
    HORAS_DETRAS_DE_UTC = int(os.environ.get("HOTEL_HORAS_UTC") or 6)
except ValueError:
    HORAS_DETRAS_DE_UTC = 6

ZONA = datetime.timezone(datetime.timedelta(hours=-HORAS_DETRAS_DE_UTC))


def ahora():
    """La hora del lodge, sin zona pegada.

    Se devuelve «ingenua» —sin la marca de zona— a propósito: todo el sistema guarda y
    compara textos de la forma '2026-12-09T09:30:00', y una fecha con zona se escribiría
    '2026-12-09T09:30:00-06:00'. Ese sufijo ordenaría distinto al comparar como texto, que
    es como se comparan en varias consultas.
    """
    return datetime.datetime.now(ZONA).replace(tzinfo=None)


def hoy():
    """Qué día es en el lodge. Esto es lo que casi todo el sistema necesita."""
    return ahora().date()


def hoy_iso():
    """Qué día es en el lodge, como '2026-12-09'."""
    return hoy().isoformat()


def marca():
    """La hora del lodge como '2026-12-09T09:30:00', para dejarla anotada."""
    return ahora().isoformat(timespec="seconds")
