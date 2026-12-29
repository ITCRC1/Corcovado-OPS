"""Qué es el nombre de un huésped y qué no. Una sola regla para todas las fuentes.

POR QUÉ EXISTE. El rooming lo escribe a mano la agencia o recepción, en la nota de Opera o
en el PDF, y junto a los nombres viaja de todo. La hoja del día imprimía como «huéspedes»
cosas como estas, todas medidas en una misma hoja de diciembre:

    «NOMBRE APELLIDO DOB PASSPORT NO»      la plantilla de la agencia, sin rellenar
    «NOMBRE APELLIDO (8)»                  la edad del niño entre paréntesis
    «DIRECTOR COMMECIAL DE <AGENCIA>»      el cargo, en su propia línea del rooming
    «LISTA DE PASAPORTES EN ATTACHMENTS»   el aviso de que el rooming va adjunto
    «ADJUNTO EN ATTACHMENTS»               lo mismo, con otras palabras
    «UNKNOWN/UNKNOWN»                      el acompañante que Opera crea sin nombre

Se había corregido varias veces, y siempre en UN lugar: el lector del PDF, o el de Opera,
o la hoja. La basura volvía por el camino que no se había tocado, y además las filas ya
guardadas se quedaban: cuando la nota de Opera se corrige y deja de traer rooming, el
sistema no borra el que había —a propósito, para no vaciar un cuarto por una nota a
medias—, así que el aviso viejo seguía impreso días después.

Por eso la regla vive aquí, y la usan todos los que escriben o comparan nombres:

  - pdf_parser, al leer el bloque ROOMING (del PDF y de la nota de Opera);
  - opera_mapeo, con los acompañantes de la reserva;
  - loader._guardar_rooming, que es la ÚNICA puerta a la tabla `huesped`, así que nada
    entra sin pasar por aquí aunque mañana aparezca una fuente nueva;
  - init_db, que limpia una vez lo que ya estaba guardado;
  - pasaportes.clave, para que una foto tomada con el nombre sucio siga emparejando con
    el nombre limpio.

QUÉ HACE. `limpiar` devuelve el nombre sin lo que le sobra, o None si lo que queda no es
el nombre de una persona. Prefiere perder una línea rara a imprimir una frase como si
fuera un huésped: la reserva sigue teniendo su titular, y Pasaportes completa con filas
vacías hasta el pax de la reserva, así que nadie se queda sin dónde fotografiarse.
"""
import re
import unicodedata

# Lo que marca que ahí TERMINA el nombre y empieza el formulario: «DOB», «Passport No»,
# «Pasaporte N.°», «Cédula». Todo lo que sigue se corta.
_CORTE = {
    "DOB", "D.O.B", "PASSPORT", "PASAPORTE", "PASS", "CEDULA", "CED", "DNI", "DOCUMENTO",
    "DOC", "NACIONALIDAD", "NATIONALITY", "PHONE", "TELEFONO", "TEL", "AGE", "EDAD",
}

# La nacionalidad que se queda colgando delante de la etiqueta: «Brazilian passport
# number», «US passport #». Solo se quita si va JUSTO antes de la etiqueta.
_NACIONALIDAD = {
    "US", "USA", "UK", "CR", "BRAZILIAN", "AMERICAN", "CANADIAN", "BRITISH", "GERMAN",
    "FRENCH", "SPANISH", "ITALIAN", "MEXICAN", "DUTCH", "SWISS", "AUSTRALIAN", "ISRAELI",
    "ARGENTINIAN", "COLOMBIAN", "COSTARRICENSE", "ESTADOUNIDENSE", "CANADIENSE",
}

# El mes que precede a una fecha de nacimiento escrita en letra: «June 22, 1976».
# Solo se quita si va pegado a la cifra: June también es un nombre de pila.
_MESES = {
    "JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER",
    "OCTOBER", "NOVEMBER", "DECEMBER", "JAN", "FEB", "MAR", "APR", "JUN", "JUL", "AUG",
    "SEP", "SEPT", "OCT", "NOV", "DEC", "ENERO", "FEBRERO", "MARZO", "ABRIL", "MAYO",
    "JUNIO", "JULIO", "AGOSTO", "SEPTIEMBRE", "SETIEMBRE", "OCTUBRE", "NOVIEMBRE",
    "DICIEMBRE",
}

# Palabras que no aparecen en el nombre de nadie. Una sola basta para descartar la línea.
#
# NO ESTÁN las que también son apellidos o nombres de pila: KING, QUEEN, GUEST, HOLD,
# LISTA, NINO, NINA, ROOM. Un huésped llamado King o Guest existe; descartarlo por eso
# sería borrar a una persona de verdad para quitar una frase.
_NO_ES_NOMBRE = {
    "PASAPORTE", "PASAPORTES", "PASSPORT", "PASSPORTS",
    "ATTACHMENT", "ATTACHMENTS", "ATTACHED", "ADJUNTO", "ADJUNTOS", "ADJUNTA", "ADJUNTAS",
    "ANEXO", "ANEXOS", "ANEXADO", "ANEXADOS",
    "DIRECTOR", "DIRECTORA", "COMERCIAL", "COMMERCIAL", "COMMECIAL", "GERENTE", "MANAGER",
    "STAFF", "AGENCIA", "AGENCY", "OPERADORA", "TOURS", "TOUR",
    "UNKNOWN", "DESCONOCIDO", "DESCONOCIDA", "TBA", "TBD", "PENDIENTE", "PENDING",
    "NOMBRES", "NAMES", "HUESPED", "HUESPEDES", "GUESTS",
    "CAMA", "CAMAS", "OCUPA", "OCUPAN", "ROOMING", "HABITACION", "PAX",
    "ADULTOS", "ADULTS", "NINOS", "CHILDREN", "KIDS", "INFANT",
    "CORREO", "EMAIL", "ENVIAR", "ENVIADO", "ENVIADA", "ARCHIVO", "CONFIRMAR", "DOB",
    "GUIDE", "GUIA", "CONTACT", "CONTACTO",
}

# Las que SÍ pueden ser parte de un nombre de verdad —Guest, Hold, Child son apellidos—
# pero que solas no nombran a nadie: «Guest/Guest», «HOLD/HOLD», «Child», el relleno que
# deja el PMS cuando no le dieron el nombre. Se descarta solo si TODAS las palabras son
# de estas; «Christopher Guest» sigue siendo una persona.
_GENERICAS = {"GUEST", "HOLD", "CHILD", "BABY", "ADULT", "ADULTO", "NINO",
              "ACOMPANANTE", "COMPANION", "SHARER", "NAME", "NOMBRE", "ROOM", "MR", "MRS"}

# Las palabras en minúscula que sí van dentro de un nombre: «Maria de los Angeles».
_PARTICULAS = {"de", "del", "la", "las", "los", "y", "e", "da", "das", "do", "dos",
               "di", "van", "von", "der", "den", "le", "du", "bin", "ben", "al", "el"}

# La edad escrita después del nombre: «- 16 años», «55 YRS OLD», «15años».
_EDAD = re.compile(r"[\s,;\-–]*\d+\s*(?:a[ñn]os?|yrs?|years?|y/o)\b\.?(?:\s+old)?",
                   re.IGNORECASE)
_TRATAMIENTO = re.compile(r"^(?:Mr|Mrs|Ms|Miss|Sr|Sra|Srta|Dr|Dra|Mme|Mlle|Mmes)\.?\s+",
                          re.IGNORECASE)


# EL CÓDIGO DEL GRUPO PEGADO DELANTE DEL NOMBRE: «NH-Jennifer Wall Gibbens»,
# «GW-Susan Jean Azevedo», «GRUPO-James Ronald Barrie». Lo escribe la agencia en Opera
# para reconocer a su gente, y no es parte del nombre: con él puesto, la hoja del día no
# reconocía al titular dentro del rooming y lo escribía dos veces —«SUSAN JEAN AZEVEDO Y
# GW-SUSAN JEAN AZEVEDO»—. Lo reportó el lodge con el grupo NH.
#
# Se reconoce por la FORMA: un código entero en mayúsculas, un guion pegado y después un
# nombre escrito normal (mayúscula y minúsculas). Así no se toca un nombre compuesto de
# verdad: «Lisa-Marie», «Jörn-Oliver» (el código no va en mayúsculas) ni «HAI-TOH LIM»
# (lo que sigue también va en mayúsculas: es el nombre, no un código delante de él).
_PREFIJO_GRUPO = re.compile(r"^[A-Z]{2,6}-(?=[A-ZÁÉÍÓÚÑÄËÏÖÜ][a-záéíóúñäëïöüß])")


def sin_prefijo_de_grupo(nombre):
    """«NH-Jennifer Wall Gibbens» -> «Jennifer Wall Gibbens». Lo demás, igual."""
    return _PREFIJO_GRUPO.sub("", str(nombre or "").strip())


def _plana(palabra):
    """La palabra sin tildes, sin signos alrededor y en mayúsculas, para compararla."""
    base = unicodedata.normalize("NFKD", palabra)
    base = "".join(c for c in base if not unicodedata.combining(c))
    return base.upper().strip(" .,:;#–-_*'\"")


def _es_corte(palabra):
    """«Passport», «No.Pasaporte», «DOB:»: alguna de sus piezas es una etiqueta."""
    piezas = [_plana(x) for x in re.split(r"[.:#/]+", palabra) if x.strip()]
    return _plana(palabra) in _CORTE or any(x in _CORTE for x in piezas)


def _limpiar_parte(texto):
    """Un nombre suelto (o una mitad de «Apellido/Nombre»). None si no queda persona.

    Los dos puntos separan una etiqueta de un valor, pero el nombre puede estar a
    cualquiera de los dos lados: «Nombre Apellido: US passport #» y «Guide and
    Contact: Nombre Apellido phone number». Se prueba primero lo de antes y, si eso no
    es una persona, lo de después.
    """
    for pedazo in texto.split(":", 1):
        limpio = _limpiar_pedazo(pedazo)
        if limpio:
            return limpio
    return None


def _limpiar_pedazo(texto):
    texto = _EDAD.sub(" ", texto)
    # Lo que va después de « - » o de « | » es otra columna, no el nombre:
    # «Nombre Apellido - Brazilian passport number», «Nombre Apellido | Pasaporte».
    # El guion PEGADO —«Ejemplo-Prueba», «Jean-Luc»— es parte del nombre y no se toca.
    texto = re.split(r"\s+[-–]\s+|\s*\|\s*", texto, maxsplit=1)[0]
    palabras = texto.split()
    for i, p in enumerate(palabras):
        if _es_corte(p):
            palabras = palabras[:i]
            if palabras and _plana(palabras[-1]) in _NACIONALIDAD:
                palabras = palabras[:-1]
            break
        # La primera cifra: una fecha de nacimiento, una edad, un documento. Si la
        # precede el mes en letra («June 22, 1976»), el mes también es de la fecha.
        if re.search(r"\d", p):
            palabras = palabras[:i]
            if palabras and _plana(palabras[-1]) in _MESES:
                palabras = palabras[:-1]
            break
    texto = _TRATAMIENTO.sub("", " ".join(palabras)).strip(" .,:;#–-_*|")
    if not texto or re.search(r"\d", texto):
        return None
    if sum(ch.isalpha() for ch in texto) < 2:
        return None
    palabras = texto.split()
    if any(_plana(p) in _NO_ES_NOMBRE for p in palabras):
        return None
    # La FORMA, como último filtro: un nombre lleva sus palabras con mayúscula, una frase
    # solo la primera. Se aceptan también el nombre entero en mayúsculas y el corto
    # entero en minúsculas, que se escriben así de verdad.
    propias = [p for p in palabras if p not in _PARTICULAS]
    if not propias:
        return None
    con_mayuscula = sum(1 for p in propias if p[:1].isupper())
    if not (texto.isupper() or (texto.islower() and len(palabras) <= 4)
            or con_mayuscula * 2 >= len(propias)):
        return None
    return " ".join(palabras)


def limpiar(nombre):
    """El nombre sin lo que le sobra, o None si no es el nombre de una persona.

    Respeta la forma «Apellido/Nombre» de Opera: limpia cada mitad y conserva la barra,
    que es lo que la hoja del día sabe dar vuelta. «UNKNOWN/UNKNOWN» no deja ninguna de
    las dos, y entonces no hay nadie.
    """
    texto = sin_prefijo_de_grupo(" ".join(str(nombre or "").split()))
    if not texto:
        return None
    # Lo que va entre paréntesis o corchetes es la edad o un comentario: «(8)», «(niño)».
    texto = re.sub(r"\([^)]*\)?|\[[^\]]*\]?", " ", texto)
    if "/" in texto:
        apellido, pila = (_limpiar_parte(p) for p in texto.split("/", 1))
        limpio = f"{apellido}/{pila}" if apellido and pila else (apellido or pila)
    else:
        limpio = _limpiar_parte(texto)
    if limpio and all(_plana(p) in _GENERICAS for p in limpio.replace("/", " ").split()):
        return None
    return limpio
