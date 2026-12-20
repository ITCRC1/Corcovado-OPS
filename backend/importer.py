"""
Toma las reservas parseadas del PDF y las prepara para el panel de revisión:
- Cruza tours contra el catálogo
- Detecta vínculos de grupo (alta/media confianza)
- Deduplica entradas SINAC compartidas
- Detecta contradicciones (ej. tour opcional con entrada ya comprada)
"""
import re
from datetime import date
from pdf_parser import parse_reservations, cross_reference_tours

# Tours que requieren comprar entrada al SINAC con anticipación (incluye sus
# versiones privadas). Debe coincidir con requiere_entrada_sinac del catálogo.
# ISLA no está porque ya no existe como código: es SNORKEL, el snorkel en Isla del Caño.
TOURS_CON_ENTRADA_SINAC = {"PNC", "SIRENA", "SNORKEL", "BUCEO"}

CONTRADICTION_KEYWORDS = [
    "deciden en el hotel", "si desean agregar", "por confirmar",
    "en caso de que lo confirmen", "pendiente de confirmar",
]

INGRESO_KEYWORDS = ["entrada", "llegada", "check in", "check-in", "arribo", "recibir", "pre-registr"]
SALIDA_KEYWORDS = ["salida", "checkout", "check out", "check-out", "vuelo", "sansa", "traslado de salida", "despedir"]

# Cada amenidad del catálogo se detecta con varios patrones, porque el PDF la escribe
# de formas distintas ("AGREGAR SOFA CAMA", "COLOCAR SOFÁ CAMA EN LA HABITACIÓN",
# "5th wedding anniversary", "VIP experience package", etc.). Se usan expresiones
# regulares para tolerar acentos, plurales y palabras intermedias.
#
# CADA AMENIDAD SE BUSCA EN LOS DOS IDIOMAS. Con el PDF bastaba el español para casi
# todo, pero la conexión con Opera Cloud trae las notas tal como las escribe el PMS, y
# ahí vienen en inglés. Una amenidad que no se detecta no genera tarea: nadie pone el
# sofá cama y se descubre cuando el huésped llega. Medido sobre las 589 reservas con
# texto de la base real: agregar el inglés no cambia NINGUNA detección existente —solo
# caza lo que hoy se perdería.
AMENIDADES_PATRONES = [
    ("Sofá cama extra", r"sof[áa]\s*cama|sofa[\s-]*bed|extra\s+bed|rollaway|roll-away"),
    # Nota: se busca "cliente VIP" y no solo "VIP", porque varios paquetes comerciales
    # se llaman "VIP Experience Package" y eso no implica una amenidad que preparar.
    ("Luna de miel / cliente VIP", r"luna\s+de\s+miel|honeymoon|aniversario|anniversary|cliente\s+vip|hu[ée]sped\s+vip"),
    ("Decoración por cumpleaños", r"cumplea[ñn]os|birthday|decoraci[óo]n|decorat"),
    # La cena privada se escribe de muchas formas y con palabras en medio ("cena
    # romántica privada", "cena privada en la playa", "private candlelight dinner").
    # Importa detectarla bien porque no es solo una tarea de cocina: fija la mesa en
    # Bar el Bosque y ocupa uno de sus lugares, así que afecta el reparto del restaurante.
    # «Del chef experience» es como el lodge vende esa cena en el paquete, y a veces es
    # lo ÚNICO que dice: la reserva 596685904 escribe «PNC+SIR+Del chef experience +Tour
    # de aves…» y en ningún lado aparece la palabra «cena». Sin esto, cocina no se
    # enteraba de que hay que preparar una cena del chef, que es justo la que más trabajo
    # da. Otras reservas sí la escriben entera —«Del chef Experience. Una cena especial
    # privada»— y ésas ya se cazaban por «cena … privada».
    ("Cena privada", (
        r"cena\s+(?:\w+\s+){0,2}privada|cena\s+rom[áa]ntica|"
        r"private\s+(?:\w+\s+){0,2}dinner|romantic\s+dinner|"
        r"chef\s*[''´`]?s?\s+experience"
    )),
    # SUNSET ACTIVITY: el cóctel o mocktail con una tapa al atardecer de la primera
    # noche. Lo pidió el lodge al ver que venía en varias reservas sin que nadie lo
    # preparara. Formas reales de las notas de Opera:
    #   «Cóctel o mocktail al atardecer de la primera noche pp+1 tapa»
    #   «Regalo de bienvenida - Un coctel o mocktail al atardecer de la primera noche pp»
    #   «Regalo de bienvenida Coctail o moctail al atardecer de la primera noche»
    # La tercera trae las dos palabras mal escritas, y por eso el patrón acepta cóctel,
    # coctel, coctail, cocktail y mocktail, moctail. Medido contra Opera (dic–feb): 87
    # reservas lo traen; sin las erratas se perdían 2.
    # Se pide «mocktail», o el cóctel AL ATARDECER, y no «cóctel» a secas: un cóctel de
    # bienvenida en el muelle o una cortesía del bar no son esta actividad.
    # «Sunset Drinks» NO está a propósito: aparece con otro lugar y otra hora («Sunset
    # Drinks at Inspiration Point 5:30PM»), así que es otra cosa. Sumarlo lo decide el lodge.
    ("Sunset Activity", (
        r"\bmo(?:ck|c|k)tails?\b|sunset\s+activit|"
        r"\bc[óo]c?k?t[ea]i?l\w*\s+(?:\S+\s+){0,3}(?:al\s+)?(?:atardecer|sunset)"
    )),
    ("Botella de vino cortesía", r"botella\s+de\s+vino|vino\s+de\s+cortes[íi]a|champ[áa]n|champagne|"
                                 r"bottle\s+of\s+wine|wine\s+bottle|complimentary\s+wine"),
    # FRESAS, no solo «frutas», y con el precio en medio.
    #
    # La reserva real decía «Agregar unas fresas ($28.25) con chocolate en la habitación»
    # y no la reconocía por dos motivos a la vez: «fresas» no es «frutas», y el patrón
    # exigía las dos palabras pegadas mientras el PMS mete el precio entre ellas. Cocina
    # no se enteró de que había que prepararlas.
    #
    # Se admiten hasta dos trozos de por medio, igual que en la cena privada: es como
    # escribe esta gente —«fresas ($28.25) con chocolate»— y no abre la puerta a
    # cualquier cosa, porque las dos palabras tienen que seguir estando.
    ("Frutas con chocolate cortesía",
     r"(?:frutas?|fresas?|frutillas?|fresones?)\s+(?:\S+\s+){0,2}con\s+chocolate|"
     r"chocolate[\s-]*covered|chocolate[\s-]*dipped|"
     r"(?:strawberr(?:y|ies))\s+(?:\S+\s+){0,2}(?:with|in)\s+chocolate"),
    # EL QUEQUE DE CUMPLEAÑOS. Se encarga por la reserva, con sabor y número de
    # personas, y hay que hornearlo: perderlo no se arregla el mismo día.
    #
    # «cake» va con \b a los dos lados a propósito: sin eso cazaría «pancakes» del
    # desayuno y «cheesecake» de la carta, y una amenidad que salta con el menú enseña
    # a ignorar la lista.
    ("Pastel / queque",
     r"\bqueque\w*|\bpastel(?:es)?\b|\bbizcocho\b|\btarta\b|\bcake\b|birthday\s+cake"),
    ("Frutas de cortesía", r"frutas?\s+(?:de\s+)?cortes[íi]a|canasta\s+de\s+frutas|"
                           r"fruit\s+basket|basket\s+of\s+fruit|complimentary\s+fruit"),
    # «con una tarjeta que diga: Dear Ann…» es un encargo igual que la tarjeta de
    # bienvenida: alguien tiene que escribirla y ponerla en la habitación. El patrón
    # pedía la palabra «bienvenida» y se perdía justo la que trae el texto a copiar,
    # que es la que más trabajo da.
    ("Tarjeta de bienvenida",
     r"tarjeta\s+de\s+bienvenida|regalo\s+de\s+bienvenida|welcome\s+(?:card|gift)|"
     r"(?:tarjeta|nota)\s+que\s+diga|(?:card|note)\s+that\s+says"),
    # Restricciones alimentarias y de salud: información crítica para cocina, que el
    # PDF suele escribir en inglés ("Dietary Restrictions: No seafood") o en español.
    # «Dietary:» a secas, sin la palabra «restriction», es como lo escribe media agencia:
    # «Dietary: Kate - No chickpeas / garbanzos + Jonathan - No Spinach». Exigir
    # «dietary restriction» dejaba esa reserva SIN restricción, y cocina no se enteraba.
    ("Restricción alimentaria / alergia", (
        r"dietary\s+restriction|dietar\w*\s*:|\bdieta\s*:|restricci[óo]n(?:es)?\s+aliment|"
        r"alerg|allerg|intoleran|"
        r"celiac|cel[íi]ac|gluten|sin\s+lactosa|lactose\s+free|"
        r"vegetarian|vegan|vegetarian[oa]|pescatarian|no\s+pork|no\s+seafood|no\s+meat|"
        r"no\s+shellfish|no\s+fish|no\s+dairy|"
        r"no\s+come\s+|no\s+consume\s+|diab[ée]tic"
    )),
    ("Requerimiento de movilidad / accesibilidad", r"silla\s+de\s+rueda|wheelchair|movilidad\s+reducida|accesibilidad"),
    ("Cuna / bebé", r"\bcuna\b|\bcrib\b|beb[ée]\s+de\s+|pack\s?n\s?play"),
    # Lo que el huésped pide para su habitación. Va al final de la lista a propósito:
    # 'extra bed' es un sofá cama y ya lo caza la primera entrada, así que aquí se pide
    # la almohada o la toalla por su nombre y no un 'extra' suelto.
    ("Almohadas o toallas extra",
     r"(?:extra|additional|m[áa]s)\s+(?:\w+\s+){0,2}(?:pillow|almohada|toalla|towel)s?|"
     r"(?:almohada|toalla)s?\s+(?:extra|adicional)"),
]

# LAS BEBIDAS Y LA CORTESÍA NO SON AMENIDADES: son parte de lo que trae pagado la
# reserva, igual que el régimen. Van en su propia columna y se muestran junto al
# régimen en la hoja de restaurantes, que es donde el salonero mira antes de servir.
#
# Estuvieron un día como amenidad y estaba mal puesto: una amenidad es algo que hay que
# PREPARAR —la cuna, la decoración, la canasta de frutas— y esto no se prepara, se sabe.
# Mezcladas, aparecían en la lista de tareas pendientes de cocina sin que hubiera nada
# que hacer, y eso enseña a ignorar esa lista.
#
# Los patrones salieron de LEER las reservas reales de Opera, no de imaginar cómo se
# escribiría. Las tres formas que aparecen hoy en el PMS:
#
#   · «Paquete 2N/3D+Pensión completa, incluyendo jugo del día o gaseosa»
#   · «PAQUETE 4D/3N+FULL BOARD+JUGO NATURAL DEL DIA»
#   · «Paquete 3N/4D + Pensión completa + Bebida natural + PNC»
#
# La tercera es la que enseña algo: «Bebida natural» no dice «incluida» en ninguna
# parte. Un patrón que exigiera la palabra «incluye» la perdía.
BEBIDAS_PATRON = (
    r"refresco|gaseosa|"
    # «jugo natural», «bebida natural», «jugo del día», y sus plurales
    r"(?:jugo|bebida)s?\s+natural(?:es)?|"
    r"(?:jugo|bebida)s?\s+del\s+d[íi]a|"
    r"natural\s+juice|juice\s+of\s+the\s+day|"
    # «incluyendo jugo…», «incluye bebida…», «… incluido» hasta tres palabras de por
    # medio, que es como el PMS separa el paquete de lo que trae.
    r"inclu\w*\s+(?:\w+\s+){0,3}(?:jugo|bebida|gaseosa|refresco|soda)|"
    r"(?:jugo|bebida|gaseosa|refresco|soda)s?\s+(?:\w+\s+){0,2}inclu\w*|"
    r"soft\s*drinks?|"
    r"beverages?\s+included|includes?\s+beverages?|juice\s+included|"
    r"barra\s+libre|open\s+bar|todo\s+incluido|all\s+inclusive"
)

# CORTESÍA (CPL / Complementary). Reservas que el hotel no cobra, en todo o en parte.
# El salonero tiene que saberlo antes de pasar una cuenta.
#
# Formas reales en Opera: «CPL EN HOSPEDAJE+FULL BOARD», «RESERVA CPL SOLICITDA POR
# ANA ARTAVIA», «CPL para Costa Rica Focus», «COMPLEMENTARY PNC+SNK CPL BOAT TRANSFER».
#
# 'CPL' va con límite de palabra: sin eso cazaría cualquier palabra que lo contenga.
CORTESIA_PATRON = r"\bCPL\b|\bCOMPLEMENTARY\b|\bCOMPLIMENTARY\b|\bcortes[íi]a\b"

# Se mantiene la lista simple por compatibilidad con código existente
AMENIDADES_CATALOGO = [nombre for nombre, _ in AMENIDADES_PATRONES]


# ---------------------------------------------------------------------------
# Régimen de comidas
# ---------------------------------------------------------------------------
# El PDF dice qué comidas trae pagadas cada reserva, pero lo escribe en texto libre y
# de muchas formas. Los patrones de abajo salieron de leer reportes reales del PMS.
#
# Importa por comida, no como un sí/no: "Breakfast & Dinner" trae la cena pero NO el
# almuerzo, así que ese huésped tiene que aparecer en la cena y no en el almuerzo.
#
# El orden importa: se evalúa de lo más específico a lo más general, porque una misma
# reserva puede decir "Paquete 3N/4D+ Breakfast & Dinner" y también "Total $...".
REGIMENES = [
    # Personal de mantenimiento y proveedores: duermen en el lodge pero comen aparte.
    #
    # SE PIDE EL COMEDOR, NO LA FRASE ENTERA. Antes se exigía «comen en el comedor de
    # trabajadores» tal cual, y el lodge lo escribe de varias formas: «FULL BOARD EN
    # COMEDOR DE EMPLEADOS / VISITA TECNICA» (hab 16, 15 de noviembre) y «para el
    # electricista y un acompañante+ alimentacion en comedor de empleados» (hab 11, 16
    # de noviembre). Las dos caían fuera, y la primera además decía «FULL BOARD»: el
    # técnico entraba a la distribución del restaurante de huéspedes.
    #
    # Va PRIMERO a propósito, antes que «full board», justo por ese caso: comer de todo
    # en el comedor de empleados sigue siendo comer en el comedor de empleados.
    ("COMEDOR_TRABAJADORES", r"comedor\s+de\s+(?:trabajador|empleado)"),
    # Desayuno y cena, sin almuerzo.
    ("DESAYUNO_CENA", r"breakfast\s*&\s*dinner|breakfast\s+and\s+dinner|desayuno\s+y\s+cena"),
    # Solo desayuno.
    ("SOLO_DESAYUNO", r"only\s+breakfast|breakfast\s+only|solo\s+desayuno|"
                      r"[uú]nicamente\s+desayuno"),
    # Todas las comidas. 'FULL BOARDBENEFICIO' aparece pegado en el PDF, sin espacio,
    # así que no se exige un límite de palabra al final de 'board'.
    #
    # 'FUL{1,2}' Y EL GUION SON POR LAS ERRATAS. «PAQUETE 3N/4D+FULBOARD», con una sola
    # L, lo escribió el lodge en la plantilla de un grupo entero: las habs 16 y 20 del 6
    # de diciembre llegaron las dos así y las dos se quedaron sin régimen estando en
    # casa. Una errata de una letra no puede costarle el almuerzo a nadie.
    ("PENSION_COMPLETA", r"ful{1,2}[\s-]*board|pensi[oó]n\s+completa|pension\s+completa|"
                         r"\bFB\b|alimentaci[oó]n\s+y\s+tours|"
                         r"hospedaje,?\s+transporte,?\s+alimentaci[oó]n"),

    # LA FORMA DEL LODGE: el régimen va pegado al paquete con un '+'.
    #
    #     Paquete 7N/8D+Breakfast            -> solo desayuno
    #     4N/5D VIP Experience+Pension completa
    #     PAQUTE 4N/5D+FULLBOARD
    #
    # Esta entrada va la ÚLTIMA a propósito, y por eso SOLO_DESAYUNO aparece dos veces en
    # la lista. '+Breakfast' a secas es mucho menos específico que 'only breakfast': si
    # fuera arriba, una reserva que dijera 'Pensión completa + Breakfast' se registraría
    # como solo desayuno y a ese huésped se le negarían el almuerzo y la cena en el
    # comedor. Abajo solo decide cuando nada más lo hizo.
    #
    # Lo reportó el lodge con la reserva 598887051 (hab 21, 3 de noviembre): decía
    # '+Breakfast' y el sistema la dejaba sin régimen, así que no aparecía en la hoja del
    # restaurante ni para incluirla ni para excluirla.
    ("SOLO_DESAYUNO", r"\+\s*breakfast\b|\+\s*desayuno\b"),

    # Y LA PALABRA SOLA EN SU RENGLÓN, que es la otra forma del lodge:
    #
    #     1 NOCHE ADICIONAL RSV 595761344
    #     BREAKFAST
    #     ENTRADA: Via Drake RZ1070 12:50
    #
    # Esa es la hab 26 del 8 de diciembre, una noche extra pegada a una reserva de solo
    # desayuno. No lleva «only» ni «+», así que no la cazaba nada.
    #
    # SE EXIGE QUE SEA EL RENGLÓN ENTERO, y es lo que hace que esto no sea peligroso. Un
    # «breakfast» suelto dentro de una frase aparece en cualquier parte —«breakfast at
    # 7am», «breakfast included in the rate»— y daría solo desayuno a medio hotel. Un
    # renglón que no dice NADA MÁS que «breakfast» no es una frase: es el rótulo del
    # paquete, escrito por alguien que lo estaba declarando.
    #
    # Va la última, igual que la anterior y por el mismo motivo: solo decide cuando
    # ninguna de las de arriba lo hizo.
    ("SOLO_DESAYUNO", r"^\W*(?:breakfast|desayuno)\W*$"),
]

# Qué come cada régimen en los restaurantes del lodge.
COMIDAS_DE_REGIMEN = {
    "PENSION_COMPLETA":     {"almuerzo": True,  "cena": True},
    "DESAYUNO_CENA":        {"almuerzo": False, "cena": True},
    "SOLO_DESAYUNO":        {"almuerzo": False, "cena": False},
    "COMEDOR_TRABAJADORES": {"almuerzo": False, "cena": False},
}


def detectar_regimen(reserva):
    """Qué comidas trae pagadas la reserva, según lo que diga el PDF.

    Devuelve None cuando el PDF no lo menciona: son muchas las reservas que no lo
    escriben, y suponer que no tienen comidas sería peor que no saberlo.
    """
    texto = reserva.get("texto_completo") or \
        f"{reserva.get('adicionales_raw','')} {reserva.get('notas','')}"
    # MULTILINE es para el último patrón, el del renglón suelto: sin él, '^' y '$' solo
    # valdrían al principio y al final de todo el texto, y la nota tiene veinte
    # renglones. Ningún otro patrón de la lista usa '^' ni '$', así que no cambia nada
    # más — se comprueba en la suite.
    for nombre, patron in REGIMENES:
        if re.search(patron, texto, re.IGNORECASE | re.MULTILINE):
            return nombre
    return None


def clasificar_notas(notas_libres):
    """Clasifica cada oración de las notas en ingreso / en_casa / salida (heurística por palabras clave)."""
    oraciones = re.split(r"(?<=[.!?])\s+", (notas_libres or "").strip())
    resultado = {"ingreso": [], "en_casa": [], "salida": []}
    for oracion in oraciones:
        if not oracion.strip():
            continue
        o_lower = oracion.lower()
        if any(kw in o_lower for kw in SALIDA_KEYWORDS):
            resultado["salida"].append(oracion.strip())
        elif any(kw in o_lower for kw in INGRESO_KEYWORDS):
            resultado["ingreso"].append(oracion.strip())
        else:
            resultado["en_casa"].append(oracion.strip())
    return {
        "nota_ingreso": " ".join(resultado["ingreso"]) or None,
        "nota_en_casa": " ".join(resultado["en_casa"]) or None,
        "nota_salida": " ".join(resultado["salida"]) or None,
    }


def _texto_de(reserva):
    return (reserva.get("texto_completo")
            or f"{reserva.get('adicionales_raw','')} {reserva.get('notas','')}")


_NEGACION = re.compile(r"\b(?:no|sin|not|without)\b", re.IGNORECASE)


def _sin_negar(patron, texto):
    """La primera coincidencia que NO esté negada, o None.

    Real, encontrada en Opera: «FULLBOARD ( bebidas no incluidas)». Dar esa reserva por
    "con bebidas incluidas" es PEOR que no detectar nada: el salonero regalaría bebidas,
    o le diría al huésped que trae algo que no trae.

    Se mira dentro de lo que coincidió y un poco antes: «bebidas no incluidas» trae el
    «no» dentro, y «sin bebidas» justo delante. Si hay otra mención más adelante que no
    esté negada, esa vale — una reserva puede decir las dos cosas.

    NO se usa para las amenidades: en la restricción alimentaria el «no» es parte de la
    señal —«no seafood», «no pork»— y descartarla ahí perdería justamente las alergias,
    que es lo más grave que se puede perder.
    """
    for m in re.finditer(patron, texto, re.IGNORECASE):
        antes = texto[max(0, m.start() - 12):m.start()]
        if _NEGACION.search(m.group(0)) or _NEGACION.search(antes):
            continue
        return m
    return None


# «NO tiene alergias» no es una alergia.
#
# Es la trampa de este detector. En la restricción alimentaria el «no» suele ser parte de
# la señal —«no seafood», «no pork»— y por eso las amenidades no llevan guardia de
# negación. Pero cuando el «no» cae sobre la palabra ALERGIA en vez de sobre una comida,
# dice lo contrario: «Los clientes no tienen alergia o restricciones alimenticias» es una
# reserva SIN restricciones, y aparecía en la pestaña de Alergias de la cocina.
#
# Por eso la guardia mira qué se está negando: solo tapa la frase cuando lo negado es el
# SUSTANTIVO —alergia, intolerancia, restricción, dietary restriction—, nunca una comida.
# Así «no shellfish - mild allergy» se sigue detectando y «sin alergias» no.
_NEGADOR = r"(?:\bno\b|\bsin\b|\bning[uú]n[ao]?\b|\bwithout\b|\bnone\b|\bnot\b)"
_RELLENO = (r"(?:\s+(?:se|le|les|hay|tiene|tienen|presenta|presentan|reporta|reportan|"
            r"indica|indican|posee|poseen|refiere|refieren|manifiesta|manifiestan|"
            r"known|reported|food|conocidas?|ning[uú]n[ao]?|tipo|clase|de))*")
_SUSTANTIVO_RESTRICCION = (r"(?:alerg\w*|allerg\w*|intoleran\w*|"
                           r"restricci\w*(?:\s+(?:aliment\w*|dietar\w*))?|"
                           r"dietary\s+restrictions?)")
# «no tienen alergia O RESTRICCIONES ALIMENTICIAS»: la negación se reparte entre los dos.
_ENCADENADO = (r"(?:\s*(?:,|/|\bo\b|\bu\b|\by\b|\be\b|\bni\b|\bor\b|\band\b)\s*"
               r"(?:ning[uú]n[ao]?\s+)?" + _SUSTANTIVO_RESTRICCION + r")*")
_SIN_RESTRICCIONES = re.compile(
    _NEGADOR + _RELLENO + r"\s+" + _SUSTANTIVO_RESTRICCION + _ENCADENADO,
    re.IGNORECASE)


def sin_restricciones(texto):
    """True si el texto SOLO dice que no hay alergias ni restricciones.

    Se usa también desde restaurantes.py: recepción puede escribir «sin alergias» a mano
    y esa nota tampoco tiene que salir en la pestaña de la cocina.
    """
    if not texto or not texto.strip():
        return False
    limpio = _sin_lo_negado(texto)
    return bool(_SIN_RESTRICCIONES.search(texto)) and not re.search(
        PATRON_RESTRICCION, limpio, re.IGNORECASE)


def _sin_lo_negado(texto):
    """El texto con las frases de «no hay alergias» tapadas.

    Se tapan con espacios y no se borran para que las posiciones sigan valiendo sobre el
    texto ORIGINAL: el fragmento que se le enseña a cocina se recorta del original, no de
    esta copia.
    """
    return _SIN_RESTRICCIONES.sub(lambda m: " " * len(m.group(0)), texto)


# Dónde termina lo que tiene que ver con la alergia y empieza otra cosa.
#
# El fragmento salía con ±60 caracteres a cada lado y arrastraba lo que hubiera al lado:
# tours, tarifas, la agencia, el número de pasaporte. Real, de Opera: «…in the boat for
# the Isla del cano snorkel! Linda She is diabetic. AGENCIA WAY TO GO TOURS,PENDIENTE DE
# RECIBIR INFORMACION…». A cocina le llega una fila que hay que leer entera para
# encontrar las dos palabras que importan.
#
# Estos son los cortes que de verdad separan un asunto de otro en las notas del lodge.
_LIMITE = re.compile(
    r"[\r\n]+"                                   # un renglón nuevo es otro asunto
    r"|[-=_]{3,}"                                # las rayas que separan secciones
    r"|~|//|\|"                                  # los marcadores de ~GUEST ... GUEST~
    r"|(?<=[.!?;])\s"                            # fin de oración
    r"|\b(?:NOTAS?|ROOMING|OPERACI[ÓO]N|ADICIONALES|INGRESO|SALIDA|ENTRADA)\s*:",
    re.IGNORECASE)


def _limites_del_asunto(texto, ini, fin):
    """(desde, hasta) del trozo de texto que habla de lo mismo que lo reconocido."""
    desde, hasta = 0, len(texto)
    for m in _LIMITE.finditer(texto):
        if m.end() <= ini:
            desde = m.end()
        elif m.start() >= fin:
            hasta = m.start()
            break
    return desde, hasta


def _codigos_de_tour():
    """Los códigos del catálogo, para poder quitarlos del borde del detalle."""
    from pdf_parser import TOUR_ALIASES, TOUR_CODES
    return {c.upper() for c in list(TOUR_CODES) + list(TOUR_ALIASES)
            if c and " " not in c}


def _sin_tours_en_el_borde(trozo):
    """Quita los códigos de tour pegados al principio o al final del detalle.

    En las notas del lodge el itinerario y el rooming van en el mismo renglón —«PNC JODI
    MINDELL A04340625 Allergy to raw onions»—, así que el corte por asunto no los separa.
    Un código suelto en el borde no dice nada de la alergia y es justo lo que no debe
    salir en la pestaña de la cocina.

    Solo se toca el BORDE: uno en medio —«Dietary Restrictions: No Pork BUCEO»— podría
    estar diciendo para qué tour aplica, y quitarlo de en medio partiría la frase.
    """
    codigos = _codigos_de_tour()
    partes = trozo.split()
    while partes and partes[0].strip(":,.-").upper() in codigos:
        partes.pop(0)
    while partes and partes[-1].strip(":,.-").upper() in codigos:
        partes.pop()
    return " ".join(partes)


# Separadores con espacios a los lados. SOLO estos: la coma NO entra, y es a propósito.
# «Lactose, hazelnut and peanut allergy» es una alergia sola escrita con comas, y
# cortarla ahí le dejaría a cocina media lista — justo el error que esto viene a evitar.
_SEPARADOR_DE_LISTA = re.compile(r"\s+[+\-·]\s+")


def _solo_el_renglon_que_importa(trozo, m):
    """Si el detalle cayó dentro de una lista, se queda SOLO con el elemento que importa.

    Las notas del lodge enumeran lo que trae el paquete en un renglón seguido:

        Del chef experience + C-EBT sujeto a dispo + GTT + Regalo de bienvenida

    El corte por asunto no lo parte, porque es un renglón solo. Así que la pestaña de
    amenidades mostraba la lista ENTERA como detalle del regalo de bienvenida: cuatro
    tours y una experiencia, donde lo único que hacía falta leer eran tres palabras.
    Lo reportó el lodge: «siguen apareciendo notas de tours que no deberían ir ahí».

    Se parte por ' + ' / ' - ' y se devuelve el pedazo donde está lo reconocido. Si no
    hay separadores, el trozo queda como estaba.
    """
    if not trozo:
        return trozo
    partes = _SEPARADOR_DE_LISTA.split(trozo)
    if len(partes) < 2:
        return trozo
    reconocido = " ".join((m.group(0) or "").split()).lower()
    if not reconocido:
        return trozo
    for parte in partes:
        if reconocido in parte.lower():
            return parte.strip(" -+·,")
    return trozo


def _fragmento(texto, m, contexto=None, maximo=None):
    """El trozo de texto alrededor de lo que se reconoció, recortado por palabras.

    El corte se marca con «…» del lado donde quedó texto afuera. No es adorno: sin la
    marca, «RESERVA CPL SOLICITADA POR… + FULLBOARD ( bebidas no» se lee como una frase
    terminada y dice lo contrario de lo que dice la reserva completa —«bebidas no
    incluidas»—. Quien pasa la cuenta tiene que poder ver que hay más antes de decidir.

    La ventana NUNCA cruza un límite de asunto: si a 20 caracteres hay un salto de línea
    o empieza «NOTAS:», ahí se corta aunque sobre espacio. Es lo que evita que en la
    pestaña de alergias salgan tours, tarifas y el nombre de la agencia.
    """
    contexto = DETALLE_CONTEXTO if contexto is None else contexto
    maximo = DETALLE_MAXIMO if maximo is None else maximo
    tope_ini, tope_fin = _limites_del_asunto(texto, m.start(), m.end())
    desde = max(tope_ini, m.start() - contexto)
    hasta = min(tope_fin, m.end() + contexto)
    trozo = " ".join(texto[desde:hasta].split())
    # Solo se recorta la palabra partida cuando el corte lo hizo la VENTANA. Si lo hizo
    # un límite de asunto, la palabra está entera y quitarla se comería una de verdad.
    if desde > tope_ini and " " in trozo:
        trozo = trozo.split(" ", 1)[1]
    if hasta < tope_fin and " " in trozo:
        trozo = trozo.rsplit(" ", 1)[0]
    trozo = trozo.strip(" ·-,;:")
    if not trozo:
        return trozo
    # Las marcas cuentan dentro del máximo: el largo es lo que tiene que caber en la
    # celda de la hoja, y da igual si lo que la llena es texto o puntos suspensivos.
    #
    # El «…» dice «esta frase sigue», no «la nota tiene más cosas». Por eso solo se pone
    # cuando cortó la VENTANA: si cortó un límite de asunto, la frase está completa y la
    # marca haría dudar de un detalle que no le falta nada.
    inicio = "…" if desde > tope_ini else ""
    falta_al_final = hasta < tope_fin or len(inicio) + len(trozo) + 1 > maximo
    fin = "…" if falta_al_final else ""
    cabe = maximo - len(inicio) - len(fin)
    return inicio + trozo[:cabe].strip(" ·-,;:") + fin


def detectar_bebidas(reserva):
    """Qué bebidas trae incluida la tarifa, o None. Devuelve el texto de la reserva."""
    texto = _texto_de(reserva)
    m = _sin_negar(BEBIDAS_PATRON, texto) if texto.strip() else None
    return _fragmento(texto, m) if m else None


def detectar_cortesia(reserva):
    """Si la reserva es de cortesía (CPL), y con qué texto lo dice. None si no lo es.

    No se intenta averiguar QUÉ es cortesía —a veces el hospedaje, a veces un tour, a
    veces el bote— porque el texto no lo dice de forma regular. Se devuelve el fragmento
    para que quien pase la cuenta lo lea y decida, que es lo que hace hoy.
    """
    texto = _texto_de(reserva)
    if not texto.strip():
        return None
    m = re.search(CORTESIA_PATRON, texto, re.IGNORECASE)
    return _fragmento(texto, m) if m else None


RESTRICCION = "Restricción alimentaria / alergia"
# El patrón de la restricción, por nombre, para poder reusarlo desde fuera.
PATRON_RESTRICCION = next(p for n, p in AMENIDADES_PATRONES if n == RESTRICCION)


def _coincidencia(nombre, patron, texto):
    """La primera coincidencia de una amenidad.

    Las amenidades no llevan guardia de negación: ahí el «no» suele ser parte de la señal
    —«no seafood», «no pork»—. La ÚNICA excepción es la restricción alimentaria, y solo
    cuando lo negado es la palabra alergia y no una comida: ver _sin_lo_negado.
    """
    if nombre == RESTRICCION:
        texto = _sin_lo_negado(texto)
    return re.search(patron, texto, re.IGNORECASE)


def detectar_amenidades(reserva):
    """Devuelve los nombres exactos del catálogo de amenidades mencionadas en la reserva.
    Busca en 'Adicionales' y en las notas libres, tolerando variantes de escritura."""
    texto = _texto_de(reserva)
    encontradas = []
    for nombre_catalogo, patron in AMENIDADES_PATRONES:
        if (_coincidencia(nombre_catalogo, patron, texto)
                and nombre_catalogo not in encontradas):
            encontradas.append(nombre_catalogo)
    return encontradas


# Cuánto texto se guarda alrededor de lo que se reconoció. Suficiente para entender de
# qué se trata, corto para que quepa en una fila de la hoja del día.
DETALLE_CONTEXTO = 60
DETALLE_MAXIMO = 160


def detallar_amenidades(reserva):
    """{nombre de amenidad: el trozo de texto por el que se reconoció}.

    POR QUÉ HACE FALTA. Hasta ahora una amenidad detectada se guardaba con el detalle
    VACÍO, así que a cocina le llegaba «Restricción alimentaria / alergia» sin decir de
    qué era la alergia. El dato estaba en el reporte y se perdía en el camino: solo
    aparecía si recepción lo volvía a escribir a mano. Con lo mismo pasaba con todo el
    resto — «Cuna / bebé» sin decir para qué edad, «Cena privada» sin decir qué noche.

    Se guarda el fragmento y no el texto entero de la reserva: entero no cabe en la hoja
    del día y ahí dentro va también información de otras cosas. Se recorta por palabras
    completas, porque un detalle cortado a la mitad de una palabra se lee peor que uno
    corto.

    El detalle que haya escrito recepción SIEMPRE manda sobre esto: ver loader.py.
    """
    texto = _texto_de(reserva)
    if not texto.strip():
        return {}
    salida = {}
    for nombre_catalogo, patron in AMENIDADES_PATRONES:
        m = _coincidencia(nombre_catalogo, patron, texto)
        if not m or nombre_catalogo in salida:
            continue
        trozo = _fragmento(texto, m)
        # Quitar los tours del borde vale para TODAS. Se aplicaba solo a la alergia
        # porque ahí se vio el problema primero; el lodge reportó después que la pestaña
        # de amenidades tenía el mismo ruido.
        #
        # Quedarse con un solo renglón de la lista vale para todas MENOS la alergia, y la
        # excepción no es un parche: la alergia ES una lista por naturaleza —«Dietary:
        # Kate - No chickpeas + Jonathan - No Spinach» son dos personas y tres comidas—,
        # así que partirla deja a cocina con la mitad. Las demás amenidades son un hecho
        # suelto y lo que las rodea en el renglón es el paquete, que no dice nada de
        # ellas.
        if nombre_catalogo != RESTRICCION:
            trozo = _solo_el_renglon_que_importa(trozo, m)
        trozo = _sin_tours_en_el_borde(trozo)
        if trozo:
            salida[nombre_catalogo] = trozo
    return salida


def _dentro_de_la_estadia(reserva, fecha_iso):
    """¿Esa fecha cae entre la llegada y la salida? Sin fechas claras, no se descarta.

    Se usa solo para los tours que se leen de una frase. Los del itinerario ya vienen
    con el día dentro de la estadía por construcción, y hay un aviso aparte
    —TOUR_FUERA_DE_ESTADIA— para cuando el día deducido se sale.
    """
    try:
        ad, am, ay = (int(x) for x in str(reserva.get("arr_date")).split("-"))
        dd, dm, dy = (int(x) for x in str(reserva.get("dep_date")).split("-"))
        llegada = date(2000 + ay, am, ad)
        salida = date(2000 + dy, dm, dd)
    except (ValueError, AttributeError, TypeError):
        return True
    try:
        cuando = date.fromisoformat(fecha_iso)
    except (ValueError, TypeError):
        return True
    return llegada <= cuando <= salida


def to_iso_date(arr_date_ddmmyy, dia_num, mes_num=None):
    """El día del itinerario ('11') convertido a fecha, usando la llegada de referencia.

    'mes_num' es para cuando la nota SÍ dice el mes —«PRV-CID 26/11»—. Entonces el mes
    no se deduce: manda lo que está escrito. Deducirlo teniendo el dato delante es como
    se acaba poniendo el tour en el mes que no era cuando la estadía cruza de mes.

    Devuelve None si no se puede formar una fecha, y eso NO es un caso raro: el
    itinerario lo escribe recepción a mano, así que aparecen días que no existen en ese
    mes —llega el 30 de septiembre y el itinerario dice 31—, números de más y erratas.

    POR QUÉ DEVUELVE None Y NO LEVANTA: antes hacía `date(...)` a pelo. Una sola nota
    con un día imposible reventaba la conversión, la excepción subía por el importador
    y se llevaba puesto el ciclo de sincronización COMPLETO. El hotel lo veía como
    "no se pudo sincronizar" —aunque las reservas ya se hubieran guardado—, sin ninguna
    pista de que la causa era el día 31 de una nota. Una nota mal escrita puede costar
    ese tour; no puede costar la sincronización de todo el hotel.
    """
    try:
        dd, mm, yy = str(arr_date_ddmmyy).split("-")
        year, month, arr_day, dia_num = 2000 + int(yy), int(mm), int(dd), int(dia_num)
    except (ValueError, AttributeError, TypeError):
        return None
    if mes_num:
        # El mes viene escrito. Solo queda el año, que la nota nunca dice: es el de la
        # llegada, salvo que la estadía cruce el fin de año (llega el 29/12 y la nota
        # dice 01/01).
        try:
            mes_num = int(mes_num)
        except (TypeError, ValueError):
            return None
        if mes_num < month:
            year += 1
        try:
            return date(year, mes_num, dia_num).isoformat()
        except ValueError:
            return None
    # Si el día de "Operacion" es menor que el día de llegada, la estadía cruzó de mes
    # (ej. llega el 29 de julio, día "1" de Operacion es en realidad 1 de agosto).
    if dia_num < arr_day:
        month += 1
        if month > 12:
            month = 1
            year += 1
    try:
        return date(year, month, dia_num).isoformat()
    except ValueError:
        return None


def detect_group_link(reserva):
    texto = reserva.get("vinculo_texto") or ""
    m_alta = re.search(r"rsvs?\.?\s*(?:de\s+)?([\d\s,y&\-]+)", texto, re.IGNORECASE)
    if m_alta:
        referencias = re.findall(r"\d{6,}", m_alta.group(1))
        if referencias:
            return {"tipo": "ALTA", "referencias_conf_no": referencias, "texto": texto}
    if texto:
        return {"tipo": "MEDIA", "referencias_conf_no": [], "texto": texto}
    return None


def detect_contradiction(reserva, tour_code):
    notas = (reserva.get("notas") or "").lower()
    tour_nombre = tour_code.lower()
    for kw in CONTRADICTION_KEYWORDS:
        if kw in notas and tour_nombre in notas:
            return True
    return False


def build_group_sets(reservas):
    """Une reservas en un mismo grupo solo cuando el vínculo es de ALTA confianza
    (referencia explícita a un Conf. No.). Los vínculos de MEDIA confianza no se
    fusionan automáticamente porque requieren confirmación de recepción."""
    parent = {r["conf_no"]: r["conf_no"] for r in reservas}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for r in reservas:
        link = r.get("grupo_link")
        if link and link["tipo"] == "ALTA":
            for ref in link["referencias_conf_no"]:
                if ref in parent and ref != r["conf_no"]:
                    union(r["conf_no"], ref)

    return {conf_no: find(conf_no) for conf_no in parent}


def build_review_batch(pdf_path):
    """Lote de revisión a partir del PDF del PMS."""
    return build_review_batch_desde_reservas(parse_reservations(pdf_path))


RESTRICCION = "Restricción alimentaria / alergia"


def _restriccion_desde_las_alertas(r):
    """Una alerta de Opera que habla de comida entra a la hoja de cocina aunque su
    texto no case con ningún patrón.

    POR QUÉ HACE FALTA. Los patrones están escritos para cómo se anota una alergia en
    una nota: «alergia a X», «dietary», «no pork». En una ALERTA el lodge explica el
    caso entero, y eso no se parece: «Andrea es una paciente con trasplante de corazón…
    necesita seguir precauciones específicas de higiene y seguridad alimentaria», o
    «toma tacrolimus, por lo que debe evitar los siguientes alimentos». Ninguna de las
    dos disparaba nada, y es justo la información que cocina no puede no tener.

    Además Opera trae códigos propios —ALG_SFD, ALG_NUT, DIET_VEGN— donde la alergia
    viene MARCADA y no deducida. Esa es mejor fuente que cualquier patrón.
    """
    de_cocina = [a for a in (r.get("alertas_opera") or []) if a.get("para_cocina")]
    if not de_cocina:
        return
    import alertas_opera as _al
    textos = [_al.sin_encabezado(a["texto"]) for a in de_cocina]

    detectadas = list(r.get("amenidades_detectadas") or [])
    if RESTRICCION not in detectadas:
        detectadas.append(RESTRICCION)
        r["amenidades_detectadas"] = detectadas

    detalles = dict(r.get("detalles_de_amenidad") or {})
    ya = (detalles.get(RESTRICCION) or "").strip()
    # Lo que ya se habia reconocido NO se pisa: puede venir de la nota y decir algo que
    # la alerta no repite. Se suma, que es lo que hace falta antes de servir un plato.
    nuevos = [t for t in textos if t and t not in ya]
    if nuevos:
        detalles[RESTRICCION] = " · ".join(([ya] if ya else []) + nuevos)[:600]
        r["detalles_de_amenidad"] = detalles


def build_review_batch_desde_reservas(reservas):
    """Aplica las reglas del lodge a una lista de reservas ya extraídas.

    Está separado de build_review_batch para que Opera Cloud entre por el mismo
    camino que el PDF. Lo que cambia entre una fuente y otra es de dónde salen los
    datos, no las reglas: los tours, los grupos, las entradas del SINAC y las
    amenidades se deciden igual vengan de donde vengan. Si esto estuviera duplicado,
    una corrección hecha para el PDF no llegaría a las reservas de Opera.
    """
    for r in reservas:
        r["tours_detectados"] = cross_reference_tours(r["adicionales_raw"])
        r["grupo_link"] = detect_group_link(r)
        r.update(clasificar_notas(r["notas"]))
        r["amenidades_detectadas"] = detectar_amenidades(r)
        # Con qué texto se reconoció cada una, para que el detalle no se pierda.
        r["detalles_de_amenidad"] = detallar_amenidades(r)
        _restriccion_desde_las_alertas(r)
        r["regimen"] = detectar_regimen(r)
        # Lo que trae pagado la reserva más allá de las comidas. Va junto al régimen,
        # no como amenidad: no hay nada que preparar, hay algo que saber.
        r["bebidas_incluidas"] = detectar_bebidas(r)
        r["cortesia"] = detectar_cortesia(r)

    grupo_de = build_group_sets(reservas)

    entradas_sinac = {}  # key: (tour, fecha, conf_entrada) -> {pax_total, grupos: set, conf_nos: []}
    review_items = []

    for r in reservas:
        agenda = []
        for op in r["operacion"]:
            if "tour" not in op:
                continue
            fecha_iso = to_iso_date(r["arr_date"], op["dia"], op.get("mes"))
            if not fecha_iso:
                # El día del itinerario no forma una fecha válida (un 31 en un mes de
                # 30, una errata). No se descarta en silencio: se guarda para revisión,
                # que es lo mismo que se hace con una actividad que no está en el
                # catálogo. Recepción lo ve y lo corrige en la nota.
                r.setdefault("actividades_no_reconocidas", []).append(
                    {"dia": op["dia"], "texto": f"{op['tour']} — el día "
                     f"{op['dia']} no existe en ese mes, revisar la nota"})
                continue
            # EL FILTRO QUE PROTEGE A LOS QUE SE LEEN DE UNA FRASE. El itinerario lleva
            # el día suelto y el mes se deduce de la estadía, así que siempre cae dentro;
            # una nota en prosa trae la fecha entera y puede estar escrita al revés —en
            # la base hay un «PNC E INSPECCIÓN 11/08» para una estadía de noviembre— o
            # hablar de otro viaje. Un tour fuera de la estadía no lo puede hacer nadie.
            if op.get("de_prosa") and not _dentro_de_la_estadia(r, fecha_iso):
                r.setdefault("actividades_no_reconocidas", []).append(
                    {"dia": op["dia"], "texto":
                     f"{op['tour']} — una nota lo pone el {fecha_iso}, y el huésped no "
                     f"está en el lodge ese día. Revisar la nota."})
                continue
            contradiccion = detect_contradiction(r, op["tour"])
            agenda.append({
                "fecha": fecha_iso,
                "tour": op["tour"],
                "conf_entrada": op.get("conf_entrada"),
                "contradiccion": contradiccion,
                # Cuánta gente va A ESTE tour, si la fuente lo sabe. Opera lo dice
                # ('totalQuantity' del paquete) y no siempre coincide con la gente de
                # la habitación: medido en una reserva real, 3 adultos con solo 2 en
                # el snorkel. Usar el pax de la habitación pediría un asiento de bote
                # y una entrada del parque de más, todos los días.
                "pax": op.get("pax_opera"),
                # La MODALIDAD. Opera la manda pegada al código —«PRV-PNC»— y hasta aquí
                # llegaba y se perdía: opera_mapeo la leía, la ponía en la operación, y
                # este diccionario no la copiaba, así que un tour privado entraba a la
                # agenda igual que uno compartido. Lleva su propio guía y su propio bote,
                # y nadie lo sabía hasta el día del tour.
                "privado": bool(op.get("privado")),
            })
            # Se registra la necesidad de entrada SINAC para TODOS los tours que la
            # requieren, tengan o no número de confirmación. Antes solo se registraban
            # las que ya traían confirmación (o sea, las ya compradas), por lo que las
            # pendientes de comprar —justo las importantes— nunca aparecían.
            tour_base = op["tour"].replace(" PRIVADO", "").strip()
            if tour_base in TOURS_CON_ENTRADA_SINAC:
                key = (op["tour"], fecha_iso, op.get("conf_entrada"))
                if key not in entradas_sinac:
                    entradas_sinac[key] = {"pax_total": 0, "grupos": set(), "conf_nos": [], "contradiccion": False}
                # La misma cuenta que el tour: si la fuente sabe cuánta gente va, se
                # compran esas entradas y no una por cada persona de la habitación.
                pax_tour = op.get("pax_opera")
                entradas_sinac[key]["pax_total"] += (
                    pax_tour if isinstance(pax_tour, int) and pax_tour > 0
                    else r["adl"] + r["chl"])
                entradas_sinac[key]["grupos"].add(grupo_de[r["conf_no"]])
                entradas_sinac[key]["conf_nos"].append(r["conf_no"])
                entradas_sinac[key]["contradiccion"] = (
                    entradas_sinac[key]["contradiccion"] or contradiccion
                )
        r["agenda"] = agenda

        needs_review = bool(
            r["grupo_link"] or r["guia_sugerido"] or
            any(a["contradiccion"] for a in agenda) or
            r.get("punto_entrada_sin_confirmar") or r.get("punto_salida_sin_confirmar") or
            r.get("actividades_no_reconocidas")
        )
        review_items.append({"reserva": r, "needs_review": needs_review})

    entradas_resumen = []
    for (tour, fecha, conf), info in entradas_sinac.items():
        if info["contradiccion"]:
            estado = "VER_NOTA"
        elif conf:
            estado = "COMPRADA"   # el número de confirmación es la prueba de compra
        else:
            estado = "SIN_COMPRAR"
        entradas_resumen.append({
            "tour": tour,
            "fecha": fecha,
            "conf_entrada": conf,
            # +1 entrada de guía por cada salida de tour (no por grupo familiar):
            # si varias reservas van al mismo tour el mismo día, salen con un solo guía.
            # Si recepción divide la salida en grupos operativos (A/B), cada grupo lleva
            # su guía y esa entrada extra se ajusta manualmente.
            "pax_total_grupo": info["pax_total"] + 1,
            "reservas_vinculadas": list(set(info["conf_nos"])),
            "estado": estado,
        })

    return {"reservas": review_items, "entradas_sinac": entradas_resumen}


if __name__ == "__main__":
    import json
    batch = build_review_batch("/mnt/user-data/uploads/Arrivals__Detailed.PDF")
    print(f"=== {len(batch['reservas'])} reservas procesadas ===\n")
    for item in batch["reservas"]:
        r = item["reserva"]
        flag = "REVISAR" if item["needs_review"] else "auto"
        print(f"[{flag}] Room {r['room_no']} - {r['nombre_principal']} (conf {r['conf_no']})")
        if r["grupo_link"]:
            print(f"    Grupo: {r['grupo_link']}")
        if r["guia_sugerido"]:
            print(f"    Guía sugerido: {r['guia_sugerido']}")
    print(f"\n=== {len(batch['entradas_sinac'])} entradas SINAC detectadas ===\n")
    for e in batch["entradas_sinac"]:
        print(f"{e['tour']} {e['fecha']} conf={e['conf_entrada']} pax_total={e['pax_total_grupo']} "
              f"estado={e['estado']} reservas={e['reservas_vinculadas']}")
