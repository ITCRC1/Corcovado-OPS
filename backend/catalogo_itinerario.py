"""
Catálogo de textos en inglés para el itinerario de bienvenida del huésped.
Traduce cada código de tour del sistema al bloque que aparece en el PDF que
recibe el huésped: nombre de la actividad, horario y recomendaciones.

Fuente: documento "TOUR_INGLES.pdf" del hotel.
"""

# ---------------------------------------------------------------------------
# Horarios del traslado, según lo dispuesto por el lodge
# ---------------------------------------------------------------------------
# Por Sierpe el traslado es en bote y sale a la misma hora todos los días, así que el
# PDF de reservas casi nunca escribe la hora: se da por sabida. Por Drake depende del
# vuelo de cada huésped y se calcula hacia atrás (ver itinerario.calcular_logistica_salida).
# Están aquí, con nombre, porque los usan tanto el itinerario del huésped como la
# pantalla de Transporte: si algún día cambia el horario del bote, se cambia una vez.
SIERPE_BOTE_LLEGADA = "11:30 a.m."
SIERPE_SALIDA = {"equipaje": "7:00 a.m.", "checkout": "7:45 a.m.", "bote": "8:00 a.m."}

# Recomendaciones que se repiten en varios tours, para no duplicarlas
VESTIR_SELVA = "What to wear: Long pants, closed shoes or boots."
LLEVAR_SELVA = ("What to bring: Sunscreen, refillable water bottle, sun hat, "
                "and bug spray.")
VESTIR_AGUA = ("What to wear: Bathing suit, shorts or long pants, and water shoes. "
               "During the rainy season, we recommend bringing a light rain jacket.")
LLEVAR_AGUA = ("What to bring: Camera, sunscreen, sun hat, and a refillable water bottle. "
               "Towels will be provided for your convenience.")
VESTIR_COMODO = "What to wear: Comfortable clothes, a hat, and hiking shoes."
LLEVAR_COMODO = ("What to bring: Sunscreen, refillable water bottle, bug spray, "
                 "and a camera.")

# Cada entrada: código del sistema -> texto para el huésped.
# "variantes" se usa cuando el mismo tour cambia según quién lo guía.
TOURS_ITINERARIO = {
    "PNC": {
        "nombre": "Hike in Corcovado National Park\nSan Pedrillo",
        "duracion": "(5 HOURS TOUR)",
        "horario": "Be at the guide house at 7:00 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": f"{VESTIR_SELVA}\n{LLEVAR_SELVA}",
    },
    "SIRENA": {
        "nombre": "Hike in Corcovado National Park\nSirena Station",
        "duracion": "(5 HOURS TOUR)",
        # El punto y la hora de encuentro cambian según el guía sea del hotel o externo
        "variantes": {
            "HOTEL": "Breakfast at 5:45 a.m. Be at the guide house at 6:15 a.m.\n"
                     "Lunch will be around 1:30 p.m.",
            "EXTERNO": "Breakfast at 5:45 a.m. Be at front desk at 6:10 a.m.\n"
                       "Lunch will be around 1:30 p.m.",
        },
        "horario": "Breakfast at 5:45 a.m. Be at the guide house at 6:15 a.m.\n"
                   "Lunch will be around 1:30 p.m.",
        "detalles": "What to wear: Long pants or shorts, water shoes, closed shoes or boots.\n"
                    f"{LLEVAR_SELVA}",
    },
    # ISLA NO TIENE FICHA PROPIA: es el mismo tour que SNORKEL —el snorkel en Isla del
    # Caño— y entra por el código SNORKEL. Las dos fichas decían exactamente lo mismo,
    # palabra por palabra, así que no se pierde nada.
    "SNORKEL": {
        "nombre": "Snorkeling at\nCaño Island",
        "duracion": "(5 HOURS TOUR)",
        "horario": "Be at the dive center at 7:15 a.m.\nLunch will be around 1:30 p.m.",
        "detalles": f"{VESTIR_AGUA}\n{LLEVAR_AGUA}",
    },
    "BUCEO": {
        "nombre": "Scuba Diving",
        "duracion": "(5 HOURS TOUR)",
        "horario": "Be at the dive center at 7:15 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": f"{VESTIR_AGUA}\n{LLEVAR_AGUA}",
    },
    "NW": {
        "nombre": "Night Walk",
        "duracion": "",
        "horario": "Be at the guide house at 5:45 p.m.\nDinner will be around 7:30 p.m.",
        "detalles": "What to wear: Long pants, closed shoes or rubber boots.\n"
                    "What to bring: Refillable water bottle, camera, flashlight, and bug spray.",
    },
    "PAJAREO": {
        "nombre": "Bird Watching Tour",
        "duracion": "(2 HOURS TOUR)",
        "horario": "Be at the guide house at 6:00 a.m.",
        "detalles": "What to wear: Long pants or shorts, closed shoes or boots.\n"
                    f"{LLEVAR_SELVA}",
    },
    "MANGLAR": {
        "nombre": "Mangrove Tour",
        "duracion": "(5 HOURS TOUR)",
        "horario": "Be at the guide house at 6:30 a.m.\nLunch will be around 1:30 p.m.",
        "detalles": "What to wear: Long pants or shorts, long-sleeve shirt, water shoes.\n"
                    "What to bring: Refillable water bottle, camera, sun hat, bug spray "
                    "and sunscreen.",
    },
    "CABALGATA": {
        "nombre": "Horseback Riding",
        "duracion": "(4 HOURS TOUR)",
        "horario": "Be at the guide house at 7:30 a.m.\nLunch around 12:30 p.m.",
        "detalles": "What to wear: Long pants or shorts, slacks, and closed shoes "
                    "(required for horseback riding).\n"
                    "What to bring: Sunscreen, bug spray, camera, water shoes & sun hat.",
    },
    "BALLENAS": {
        "nombre": "Whale Watching Tour",
        "duracion": "(3 HOURS TOUR)",
        "horario": "Be at the guide house at 7:30 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": "What to wear: Shorts, comfortable sandals or water shoes.\n"
                    "What to bring: Small bags to safeguard belongings, sunscreen, "
                    "sun hat, and a refillable water bottle.",
    },
    "PESCA": {
        "nombre": "Sportfishing Tour",
        "duracion": "(4 HOURS TOUR)",
        "horario": "Be at the guide house at 7:00 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": "What to wear: Shorts, flip flops, and a long-sleeve shirt.\n"
                    f"{LLEVAR_SELVA}",
    },
    "TREENET": {
        "nombre": "Tree Net Experience",
        "duracion": "",
        "horario": "Be at Terra Kitchen at 9:00 a.m. / 4:00 p.m.",
        "detalles": "What to wear: Long pants, closed shoes, and a long-sleeve shirt.\n"
                    "What to bring: Sunscreen, sun hat, refillable water bottle, and bug spray.",
    },
    # GARDEN TO TABLE NO TIENE FICHA PROPIA: es el mismo tour que Claro del Bosque —lo
    # confirmó el lodge— y entra por el código CLARO, que está más abajo. Las dos fichas
    # decían exactamente lo mismo salvo el nombre, así que no se pierde nada.
    # Tours que están en el catálogo del huésped pero aún no como código del sistema.
    # Se dejan listos para cuando se agreguen desde la pantalla de Catálogo.
    "SAN JOSECITO": {
        "nombre": "San Josecito Tour",
        "duracion": "(4 HOURS TOUR)",
        "horario": "Be at the guide house at 7:30 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": "What to wear: Bathing suit, water shoes or sandals.\n"
                    "What to bring: Sunscreen, refillable water bottle, sun hat, "
                    "camera in a ziploc bag, and bug spray.",
    },
    "ATV": {
        "nombre": "ATV Tour",
        "duracion": "",
        "horario": "Be at the guide house at 6:50 a.m.\nLunch around 12:30 p.m.",
        "detalles": "What to wear: Swimsuit or comfortable clothes, and a hat.\n"
                    "What to bring: Sunscreen, sun hat, refillable water bottle, "
                    "bug spray, and a camera.",
    },
    "PERMACULTURA": {
        "nombre": "Casa Pequeña\nPermaculture Experience",
        "duracion": "",
        "horario": "Be at the guide house at 6:50 a.m.\nLunch will be around 12:30 p.m.",
        "detalles": f"{VESTIR_COMODO}\n{LLEVAR_COMODO}",
    },
    "CLARO": {
        "nombre": "Claro del Bosque\nExperience",
        "duracion": "",
        "horario": "Be at the guide house at ___",
        "detalles": f"{VESTIR_COMODO}\n{LLEVAR_COMODO}",
        "hora_manual": True,
    },
    "COOKING": {
        "nombre": "Cooking Class",
        "duracion": "",
        "horario": "Be at Terra Kitchen at ___",
        "detalles": "",
        "hora_manual": True,
    },
    "SPA": {
        "nombre": "Spa Treatment",
        "duracion": "",
        "horario": "Be at reception at ___\nBe ready at your room at ___\n"
                   "Be at Bungalow #29 at ___",
        "detalles": "Please avoid wearing earrings, watches, necklaces, bracelets, or rings.",
        "hora_manual": True,
    },

    # Los tours de la nomenclatura 2027 que NO tienen equivalente en la lista de arriba.
    #
    # Llevan el NOMBRE de verdad y la hora en blanco, a propósito. Antes el itinerario del
    # huésped mostraba «Dsd» y «Clw» —el código con la primera letra en mayúscula— porque
    # no había ficha ninguna: un documento que se le manda al huésped diciendo el código
    # interno del sistema.
    #
    # La HORA y el QUÉ LLEVAR no se inventan: cuánto dura un Discovery Scuba, a qué hora
    # sale la pared de escalada o qué hay que ponerse para la media jornada de aventura no
    # está escrito en ninguna parte del sistema, y ponerlo a ojo sería prometerle al
    # huésped algo que nadie comprobó. Quedan con «___» y marcados para revisión, que es
    # exactamente lo que hace el sistema con la clase de cocina y el spa.
    "DSD": {
        "nombre": "Discovery Scuba Diving",
        "duracion": "",
        "horario": "Be at the dive center at ___",
        "detalles": f"{VESTIR_AGUA}\n{LLEVAR_AGUA}",
        "hora_manual": True,
    },
    "SFF": {
        "nombre": "Sportfishing\nFull Day",
        "duracion": "",
        "horario": "Be at the guide house at ___",
        "detalles": f"{VESTIR_AGUA}\n{LLEVAR_AGUA}",
        "hora_manual": True,
    },
    "CLW": {
        "nombre": "Climbing Wall",
        "duracion": "",
        "horario": "Be at the guide house at ___",
        "detalles": f"{VESTIR_COMODO}\n{LLEVAR_COMODO}",
        "hora_manual": True,
    },
    "HDA": {
        "nombre": "Half-Day Adventure",
        "duracion": "",
        "horario": "Be at the guide house at ___",
        "detalles": f"{VESTIR_COMODO}\n{LLEVAR_COMODO}",
        "hora_manual": True,
    },
    "NGW": {
        "nombre": "Naturalist Walk\nHotel Trails",
        "duracion": "",
        "horario": "Be at the guide house at ___",
        "detalles": f"{VESTIR_SELVA}\n{LLEVAR_SELVA}",
        "hora_manual": True,
    },
}


def texto_tour(codigo, guia_es_externo=False, horario_del_catalogo=None, privado=False,
               ficha=None):
    """Devuelve el bloque de texto del tour para el itinerario del huésped.

    Si el tour tiene variantes según el guía (caso Sirena), usa la que corresponda.

    `privado` antepone «Private» al nombre. El huésped que pagó un tour privado tiene
    que verlo escrito en su itinerario: es lo que distingue su documento del de la
    habitación de al lado, y si dice lo mismo que el compartido parece que no se le
    reservó lo que pidió. El texto del tour es el mismo —es el mismo recorrido—, lo que
    cambia es que va solo con su guía.

    `horario_del_catalogo` es la hora de inicio que recepción puso en la pantalla de
    Catálogo. Se usa para RELLENAR el hueco de las fichas que están marcadas con hora
    manual —las que traen «at ___»—, y nunca para pisar una hora ya escrita aquí.

    Hace falta porque las dos cosas vivían separadas y nadie lo sabía: agregar un tour
    desde el Catálogo le ponía su horario a la agenda, pero el itinerario del huésped
    seguía diciendo «___» porque su texto está escrito en este archivo. Quien lo agregara
    daría el trabajo por terminado y el huésped recibiría un documento sin hora.
    """
    base = codigo.replace(" PRIVADO", "").strip().upper()
    # El código privado del catálogo YA dice que lo es: si no se mirara, un «PNC PRIVADO»
    # importado de un PDF perdería la marca al quitarle el sufijo para buscar su ficha.
    es_privado = bool(privado) or " PRIVADO" in codigo.upper()

    def marcado(nombre):
        return f"Private {nombre}" if es_privado else nombre

    # LO QUE RECEPCIÓN ESCRIBIÓ EN EL CATÁLOGO MANDA, campo por campo.
    #
    # Campo por campo y no todo o nada: casi siempre lo que hay que corregir es una cosa
    # —la hora de encuentro, qué llevar— y obligar a reescribir el bloque entero para
    # cambiar una línea termina en bloques a medio llenar. Lo que quede vacío sigue
    # saliendo del texto de siempre.
    #
    # Es la MISMA decisión que ya se tomó con `horario_del_catalogo`: lo que alguien
    # puso en la pantalla no se pisa desde el código.
    puesto = {k: _limpio(v) for k, v in (ficha or {}).items()
              if k in ("nombre", "duracion", "horario", "detalles") and _limpio(v)}

    info = TOURS_ITINERARIO.get(base)
    if not info:
        # Tour sin texto escrito en este archivo: sale lo que haya en el catálogo, y lo
        # que falte se muestra como hueco para que recepción lo complete. Un solo camino
        # para «sin ficha» aunque el catálogo traiga algo: dos caminos paralelos para el
        # mismo caso terminan diciendo cosas distintas.
        horario = _con_hora(puesto.get("horario") or "___", horario_del_catalogo)
        return {
            "nombre": marcado(puesto.get("nombre") or codigo.title()),
            "duracion": puesto.get("duracion", ""),
            "horario": horario,
            "detalles": puesto.get("detalles", ""),
            # Se marca por lo que QUEDÓ en el texto, no por lo que se recibió: si alguien
            # escribió el horario en el catálogo, ya no hay nada que revisar.
            "requiere_revision": "___" in horario,
        }
    horario = info["horario"]
    if "variantes" in info:
        horario = info["variantes"]["EXTERNO" if guia_es_externo else "HOTEL"]
    manual = bool(info.get("hora_manual"))
    # LO ESCRITO EN EL CATÁLOGO PISA AL ARCHIVO, también aquí — incluida la variante por
    # guía: si alguien se tomó el trabajo de escribir el horario de este tour, es porque
    # el del archivo no servía.
    if "horario" in puesto:
        horario = _con_hora(puesto["horario"], horario_del_catalogo)
        manual = "___" in horario
    if manual and horario_del_catalogo:
        horario = _con_hora(horario, horario_del_catalogo)
        manual = False
    return {
        "nombre": marcado(puesto.get("nombre") or info["nombre"]),
        "duracion": puesto.get("duracion", info.get("duracion", "")),
        "horario": horario,
        "detalles": puesto.get("detalles", info.get("detalles", "")),
        "requiere_revision": manual,
    }


def _limpio(valor):
    """Quita los espacios de los bordes y CONSERVA los saltos de línea.

    Los saltos son parte del texto, no ruido: «Hike in Corcovado National Park\\nSan
    Pedrillo» se imprime en dos renglones a propósito, y el bloque de recomendaciones
    son varias líneas. Aplastarlos dejaría el itinerario en un párrafo corrido.
    """
    return str(valor or "").strip()


def _con_hora(texto, hora):
    """Pone la hora del catálogo donde la ficha dejó el hueco «___».

    Se escribe como el resto del itinerario —«7:30 a.m.» y no «07:30»— porque es un
    documento para el huésped y ahí el formato de 24 horas se lee como un horario de tren.
    """
    if not hora:
        return texto
    return texto.replace("___", hora_legible(hora))


def hora_legible(hhmm):
    """'07:30' -> '7:30 a.m.'. Devuelve lo que le entre si no tiene esa forma."""
    try:
        h, m = str(hhmm).strip().split(":")
        h, m = int(h), int(m)
    except (ValueError, AttributeError):
        return str(hhmm or "")
    sufijo = "a.m." if h < 12 else "p.m."
    doce = h % 12 or 12
    return f"{doce}:{m:02d} {sufijo}"


# Lo que se le enseña al huésped cuando todavía no se sabe por dónde viaja.
#
# SIN PUNTO NO SE ELIGE UNO. Hasta hace poco, cualquier cosa que no fuera «drake» caía
# en el bloque de Sierpe: una reserva sin punto le prometía al huésped el bote de las
# 11:30 desde La Hacienda, con total seguridad y sin marca de revisar. Medido sobre la
# base del lodge: 50 reservas vivas no tienen punto, y de las que sí lo tienen la
# mayoría es DRAKE (136 contra 84), así que el que se inventaba era además el menos
# probable. El huésped recibía un documento que decía otra cosa que la operación.
SIN_PUNTO_TODAVIA = "Transfer to be confirmed:\nSierpe (boat) or Drake (flight)"


def texto_llegada(punto, vuelo=None, hora=None):
    """Bloque del día de llegada, distinto según sea por Drake (avión) o Sierpe (bote).

    Sin punto se devuelve el bloque «por confirmar», marcado para revisar: es la misma
    regla que el resto del sistema —mandar un bote por suposición es el error caro— solo
    que aquí lo que se manda equivocado es el documento del huésped.
    """
    if (punto or "").lower() == "drake":
        horario = f"Flight: {vuelo}\n{hora}" if vuelo else (hora or "___")
        return {
            "nombre": "Arrival Day",
            "duracion": "",
            "horario": horario,
            "detalles": "Drake Bay Airport\nto CWL",
            "requiere_revision": not (vuelo and hora),
        }
    if (punto or "").lower() == "sierpe":
        return {
            "nombre": "Arrival Day",
            "duracion": "",
            "horario": f"Boat departure around\n{hora or SIERPE_BOTE_LLEGADA}",
            "detalles": "From La Hacienda, Sierpe\nto CWL",
            "requiere_revision": False,
        }
    return {
        "nombre": "Arrival Day",
        "duracion": "",
        "horario": hora or "___",
        "detalles": SIN_PUNTO_TODAVIA,
        "requiere_revision": True,
    }


def texto_salida(punto, vuelo=None, hora=None, logistica=None):
    """Bloque del día de salida. Por Sierpe los horarios son fijos; por Drake dependen
    del vuelo, así que se calculan hacia atrás o los completa recepción.

    Sin punto, lo mismo que en la llegada: por confirmar y marcado para revisar.
    """
    if (punto or "").lower() == "drake":
        if logistica:
            horario = (f"Luggage pick-up in your room at {logistica['equipaje']}\n"
                       f"Check-out at {logistica['checkout']}\n"
                       f"Boat departure at {logistica['bote']}")
        else:
            horario = ("Luggage pick-up in your room at ___\n"
                       "Check-out at ___\nBoat departure at ___")
        detalles = "From CWL to\nDrake Bay Airport"
        if vuelo or hora:
            detalles += f"\nFlight: {vuelo or ''} {hora or ''}".rstrip()
        return {
            "nombre": "Departure Day", "duracion": "", "horario": horario,
            "detalles": detalles, "requiere_revision": logistica is None,
        }
    if (punto or "").lower() == "sierpe":
        return {
            "nombre": "Departure Day",
            "duracion": "",
            "horario": (f"Luggage pick-up in your room at {SIERPE_SALIDA['equipaje']}\n"
                        f"Check-out at {SIERPE_SALIDA['checkout']}\n"
                        f"Boat departure at {SIERPE_SALIDA['bote']}"),
            "detalles": "From CWL to\nLa Hacienda, Sierpe",
            "requiere_revision": False,
        }
    return {
        "nombre": "Departure Day",
        "duracion": "",
        "horario": ("Luggage pick-up in your room at ___\n"
                    "Check-out at ___\nBoat departure at ___"),
        "detalles": SIN_PUNTO_TODAVIA,
        "requiere_revision": True,
    }


def texto_cambio_habitacion(de=None, a=None, ficha=None):
    """El bloque de la mudanza dentro del lodge, para el itinerario del huésped.

    POR QUÉ VA ESCRITO EN EL DOCUMENTO. El huésped tiene que saber que el día 3 duerme
    en otro cuarto: es lo único de su estadía que cambia sin que él lo pida. Antes de
    esto recibía DOS itinerarios, y el primero cerraba con «Departure Day — boat to
    Sierpe» el día del cambio. Leía que se iba del lodge.

    ES UNA FILA, NO UN AVISO APARTE: mismo formato que todo lo demás, porque va en la
    misma tabla y el huésped la lee igual que lee un tour.

    LO QUE EL LODGE ESCRIBA EN EL CATÁLOGO MANDA, campo por campo — es la misma regla
    que `texto_tour`. Si hay una entrada «Room change» en Información extra, su texto
    gana; si no, sale este, que dice lo que se sabe sin inventar ninguna hora ni ninguna
    política de equipaje.
    """
    puesto = {k: _limpio(v) for k, v in (ficha or {}).items()
              if k in ("nombre", "duracion", "horario", "detalles") and _limpio(v)}
    entre = ""
    if de and a:
        entre = f"From room {de} to room {a}"
    elif a:
        entre = f"To room {a}"
    return {
        "nombre": puesto.get("nombre") or "Room change",
        "duracion": puesto.get("duracion", ""),
        "horario": puesto.get("horario") or entre,
        "detalles": puesto.get("detalles", entre if puesto.get("horario") else ""),
        "requiere_revision": False,
    }


# Horarios del lodge (segunda página del itinerario)
HORARIOS_LODGE = [
    ("Breakfast", "5:45 a.m. – 9:00 a.m."),
    ("Lunch", "12:00 p.m. – 2:00 p.m."),
    ("Dinner", "6:00 p.m. – 8:30 p.m."),
    ("", ""),
    ("El Bosque Bar", "6:00 a.m. – 9:00 p.m."),
    ("Bar (Terra Kitchen)", "4:30 p.m. – 6:00 p.m."),
    ("", ""),
    ("Spa", "9:00 a.m. – 11:30 a.m. / 12:00 p.m. – 5:00 p.m."),
    ("Reception", "5:30 a.m. – 10:00 p.m."),
    ("Gym", "6:00 a.m. – 6:00 p.m."),
    ("Laundry Service", "6:00 a.m. – 2:00 p.m."),
]

WHATSAPP_RECEPCION = "+506 8665 4540"
