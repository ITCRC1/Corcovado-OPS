"""Fija qué entra como huésped en el rooming y qué no. Ver backend/nombres_huesped.py.

POR QUE ESTA SUITE. La hoja del día imprimía como huéspedes la plantilla de la agencia
(«... DOB PASSPORT NO»), la edad del niño («(8)»), el cargo de alguien («DIRECTOR
COMMECIAL DE ...») y el aviso de que el rooming va adjunto («LISTA DE PASAPORTES EN
ATTACHMENTS»). El lodge lo había reportado varias veces: se arreglaba en un lector y
volvía por otro, y las filas ya guardadas se quedaban porque una nota corregida que deja
de traer rooming no borra el que había.

LO QUE VIGILA, de punta a punta: el lector de la nota, los acompañantes de Opera, la
puerta de la base, la hoja que se imprime, la limpieza de lo ya guardado en una base con
los valores viejos, y que una foto de pasaporte tomada con el nombre sucio no se pierda.
Y la otra mitad, que es la que más importa: que no se borre a nadie de verdad.

Los nombres son inventados. Las frases que NO son nombres son las de verdad.
"""
import contextlib
import datetime
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                      # noqa: E402

import nombres_huesped as N                       # noqa: E402
import opera_mapeo as om                          # noqa: E402
import pdf_parser                                 # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 600 + b"\xff\xd9"

HOY = datetime.date(2026, 12, 25)


def _pms(d):
    return d.strftime("%d-%m-%y")


def _rooming_de_la_nota(texto):
    return [(h["nombre"], h["pasaporte"])
            for h in pdf_parser.leer_texto_de_reserva(texto)["rooming"]]


def _huespedes(conn, conf_no):
    return [f["nombre_completo"] for f in conn.execute(
        "SELECT nombre_completo FROM huesped WHERE conf_no = ? ORDER BY id", (conf_no,))]


# ---------------------------------------------------------------------------
# El lector de la nota
# ---------------------------------------------------------------------------

def la_plantilla_de_la_agencia_no_se_pega_al_nombre(c):
    """«Nombre Apellido DOB  Passport No A44888603»: el lector cortaba en el número y se
    quedaba con «Nombre Apellido DOB Passport No» como si fuera el nombre."""
    nota = ("Rooming:\n\n"
            "Ana Prueba DOB  Passport No A40000001\n"
            "Luis Prueba Ejemplo DOB Passport No 550000002\n")
    c.igual(_rooming_de_la_nota(nota),
            [("Ana Prueba", "A40000001"), ("Luis Prueba Ejemplo", "550000002")],
            "el nombre solo, y el pasaporte se conserva")


def la_edad_entre_parentesis_no_es_parte_del_nombre(c):
    nota = ("ROOMING\n"
            "Carla Ejemplo PRUEBA 551000001\n"
            "Nina Vinci EJEMPLO PRUEBA (8)  135000003\n")
    c.igual(_rooming_de_la_nota(nota),
            [("Carla Ejemplo PRUEBA", "551000001"), ("Nina Vinci EJEMPLO PRUEBA", "135000003")],
            "«(8)» es la edad del niño, no su apellido")


def los_avisos_y_los_cargos_no_son_huespedes(c):
    """Las frases son las de verdad: así llegaron en las notas de Opera."""
    nota = ("Rooming:\n\n"
            "Pedro Ejemplo\n\n"
            "Director commecial de CR SUN TOURS\n"
            "LISTA DE PASAPORTES EN ATTACHMENTS\n"
            "ADJUNTO EN ATTACHMENTS\n"
            "Lista de pasaportes en attachments\n"
            "Passports to follow\n"
            "OCUPA 1 CAMA KING\n")
    c.igual(_rooming_de_la_nota(nota), [("Pedro Ejemplo", None)],
            "queda la persona y nada más")


# ---------------------------------------------------------------------------
# Los acompañantes de Opera
# ---------------------------------------------------------------------------

def el_acompanante_sin_nombre_de_opera_no_es_nadie(c):
    cruda = {"reservationGuest": {"accompanyGuests": [
        {"firstName": "UNKNOWN", "lastName": "UNKNOWN"},
        {"firstName": "Guest", "lastName": "Guest"},
        {"firstName": "Paula", "lastName": "Prueba"},
    ]}}
    c.igual([g["nombre"] for g in om._acompanantes(cruda)], ["Prueba/Paula"],
            "UNKNOWN/UNKNOWN y Guest/Guest no son nadie; Paula sí")


# ---------------------------------------------------------------------------
# La puerta de la base y la hoja impresa
# ---------------------------------------------------------------------------

def la_basura_no_entra_a_la_base_ni_a_la_hoja(c):
    """La base es la que alimenta la hoja, Pasaportes y el itinerario. Se le entrega
    un rooming SUCIO directamente —como lo haría una fuente que no limpia— para probar
    la puerta y no los lectores."""
    comun.base_limpia().close()
    # TRES pax: el titular y los dos del rooming. Con dos —como estaba— la reserva decía
    # que en el cuarto van dos y el renglón esperaba tres nombres, que es justo el
    # renglón que el lodge reportó como duplicado. Con un rooming que ya nombra a tantos
    # como pax, el titular no se agrega aparte. Ver hoja_dia._nombre_legible.
    r = comun.reserva("880001", "10", _pms(HOY - datetime.timedelta(days=3)), _pms(HOY),
                      adl=3,
                      estado="EN CASA", nombre_principal="Prueba/Titular",
                      punto_salida="Sierpe",
                      rooming=[{"nombre": "Ana Prueba DOB  Passport No", "pasaporte": "A1"},
                               {"nombre": "LISTA DE PASAPORTES EN ATTACHMENTS",
                                "pasaporte": None},
                               {"nombre": "Luis Prueba (8)", "pasaporte": "B2"},
                               {"nombre": "Ana Prueba", "pasaporte": "A1"},
                               {"nombre": "UNKNOWN/UNKNOWN", "pasaporte": None}])
    comun.cargar([r])
    conn = comun.conexion()
    c.igual(_huespedes(conn, "880001"), ["Ana Prueba", "Luis Prueba"],
            "en la base solo las personas, limpias y sin repetir")
    conn.close()

    import hoja_dia
    import main
    resumen = main._datos_del_resumen(HOY.isoformat())
    conn = comun.conexion()
    d = hoja_dia.definicion(conn, HOY.isoformat(), resumen)
    conn.close()
    fila = next((f for f in d["filas"] if str(f["hab"]) == "10"), None)
    c.cierto(fila, "la habitación sale en la hoja del día")
    nombre = (fila or {}).get("huesped", "")
    c.igual(nombre, "TITULAR PRUEBA Y ANA PRUEBA Y LUIS PRUEBA",
            "y el renglón dice quién va, nada más")
    for basura in ("DOB", "PASSPORT", "ATTACHMENTS", "(8)", "UNKNOWN"):
        c.cierto(basura not in nombre, f"«{basura}» no se imprime")


# ---------------------------------------------------------------------------
# Lo que ya estaba guardado
# ---------------------------------------------------------------------------

def lo_ya_guardado_se_limpia_al_arrancar(c):
    """EL CAMINO DE PRODUCCIÓN: una base que YA tiene las filas sucias de antes —puestas
    a mano, como las dejó la versión vieja— y el arranque que migra sin borrar.

    Y lo que lo hacía persistente: la nota se corrige, deja de traer rooming, y la
    sincronización no borra el que había. Eso se prueba también."""
    import init_db
    import pasaportes as P
    conn = comun.base_limpia()
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                adl, chl, rooms, res_status)
           VALUES ('880002','13','Prueba/Cristina', ?, ?, 2,0,1,'EN CASA')""",
        (_pms(HOY - datetime.timedelta(days=2)), _pms(HOY + datetime.timedelta(days=2))))
    conn.executemany(
        "INSERT INTO huesped (conf_no, nombre_completo, pasaporte) VALUES ('880002',?,?)",
        [("LISTA DE PASAPORTES EN ATTACHMENTS", None),
         ("Rosa Prueba DOB Passport No", "A30000001"),
         ("Rosa Prueba", "A30000001"),
         ("Director commecial de CR SUN TOURS", None),
         ("Marta Ejemplo", "X1")])
    conn.commit()
    # La foto se tomó con el nombre como estaba en la pantalla: sucio.
    P.guardar(conn, "880002", "Rosa Prueba DOB Passport No", JPEG, quien="recepcion")
    conn.close()

    with contextlib.redirect_stdout(io.StringIO()):
        init_db.init_db(reset=False)
    conn = comun.conexion()
    c.igual(_huespedes(conn, "880002"), ["Rosa Prueba", "Marta Ejemplo"],
            "el arranque quita lo que no es persona y limpia el resto")

    gente = P.de_la_reserva(conn, "880002", esperadas=2)
    c.igual([(g["nombre"], len(g["fotos"])) for g in gente],
            [("Rosa Prueba", 1), ("Marta Ejemplo", 0)],
            "la foto tomada con el nombre sucio sigue siendo de esa persona")
    c.cierto(not any(g.get("sin_nombre") for g in gente),
             "y no aparece nadie de más ni una fila vacía de sobra")

    c.igual(init_db._limpiar_los_nombres_del_rooming(conn), 0,
            "la segunda vez no hay nada que hacer")
    conn.close()

    # La nota se corrigió en Opera y ya no trae rooming: lo que hay se queda, limpio.
    r = comun.reserva("880002", "13", _pms(HOY - datetime.timedelta(days=2)),
                      _pms(HOY + datetime.timedelta(days=2)), estado="EN CASA",
                      nombre_principal="Prueba/Cristina", rooming=[])
    comun.cargar([r])
    conn = comun.conexion()
    c.igual(_huespedes(conn, "880002"), ["Rosa Prueba", "Marta Ejemplo"],
            "una sincronización sin rooming no lo vacía ni lo ensucia")
    conn.close()


# ---------------------------------------------------------------------------
# Cómo se esquiva: no borrar a nadie de verdad
# ---------------------------------------------------------------------------

def no_se_borra_a_nadie_de_verdad(c):
    """La regla prefiere perder una frase a imprimirla. Esta es la prueba de que no se
    lleva por delante a una persona: nombres que contienen palabras de la lista negra
    de otras listas, apellidos que también son palabras, partículas, guiones."""
    for nombre in ("Stephen King", "Christopher Guest", "Ana Lista Prueba", "Laura Hold",
                   "Maria de los Angeles Rodriguez Vargas", "maria jose perez",
                   "Nika EJEMPLO-PRUEBA", "Sean O'Prueba", "Jean-Luc van der Ejemplo",
                   "Prueba/Paula", "Guest/Christopher", "JOSE MARIA PRUEBA",
                   "Mr. Pablo Ejemplo", "Pérez Núñez/José Ángel"):
        c.cierto(N.limpiar(nombre), f"«{nombre}» sigue siendo una persona")
    c.igual(N.limpiar("Mr. Pablo Ejemplo"), "Pablo Ejemplo", "sin el tratamiento")
    c.igual(N.limpiar("Prueba Uno: US passport #"), "Prueba Uno",
            "la etiqueta después de los dos puntos se va")
    c.igual(N.limpiar("Prueba Dos - 16 años"), "Prueba Dos", "la edad escrita se va")
    c.igual(N.limpiar("PRUEBA TRES 55 YRS OLD"), "PRUEBA TRES", "también en inglés")

    # Formas que se midieron en el rooming real de Opera (con los nombres cambiados):
    # todas llevan a la persona, ninguna se descarta entera.
    for sucio, limpio in (
            ("Laura Ejemplo June 22, 1976. Pass", "Laura Ejemplo"),
            ("June Prueba", "June Prueba"),
            ("Julia de Prueba Ejemplo - Brazilian passport number", "Julia de Prueba Ejemplo"),
            ("Susan Ejemplo (Age 67) | Pasaporte", "Susan Ejemplo"),
            ("Mme Clara Ejemplo No.Pasaporte: (", "Clara Ejemplo"),
            ("Mlle Rosa Ejemplo Nacionalidad: No.Pasaporte: (", "Rosa Ejemplo"),
            ("Pablo Prueba Ejemplo (08/06/1976)", "Pablo Prueba Ejemplo"),
            ("Guide and Contact: Andres Prueba Ejemplo  phone number",
             "Andres Prueba Ejemplo"),
            ("Ana Ejemplo (", "Ana Ejemplo")):
        c.igual(N.limpiar(sucio), limpio, f"«{sucio[:40]}»")

    for frase in ("HABITACIÓN PARA GUIA",
                  "Autorizado por gerente general una botella de vino",
                  "Names to follow", "TBA TBA", "Passport No", "HOLD/HOLD", "Child",
                  "", None, "12345"):
        c.igual(N.limpiar(frase), None, f"«{frase}» no es una persona")


PRUEBAS = [
    la_plantilla_de_la_agencia_no_se_pega_al_nombre,
    la_edad_entre_parentesis_no_es_parte_del_nombre,
    los_avisos_y_los_cargos_no_son_huespedes,
    el_acompanante_sin_nombre_de_opera_no_es_nadie,
    la_basura_no_entra_a_la_base_ni_a_la_hoja,
    lo_ya_guardado_se_limpia_al_arrancar,
    no_se_borra_a_nadie_de_verdad,
]


if __name__ == "__main__":
    sys.exit(comun.correr("Nombres del rooming", PRUEBAS))
