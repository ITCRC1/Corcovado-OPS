"""
Genera el PDF de bienvenida que recibe el huésped, replicando el diseño oficial
del lodge: fondo fotográfico, tarjeta blanca con ornamentos, tabla del itinerario
y la página de horarios.

El fondo y la página de horarios se toman del documento original del hotel para
que el resultado sea idéntico al que se entrega hoy a mano.
"""
import io
import os
import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import Paragraph, Table, TableStyle
from reportlab.pdfgen import canvas as canvas_mod
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

import catalogo_itinerario as cat
import horas as _horas

# Lo que no dice hora va al final de su día: no se le puede adivinar una, y ponerla de
# primera diría algo que nadie comprobó.
SIN_HORA = 24 * 60 + 1


def _minuto_de_inicio(horario):
    """A qué hora empieza lo que dice esa casilla, en minutos desde la medianoche.

    Se lee del TEXTO que ve el huésped, no del catálogo, y es a propósito: es la hora
    que está impresa en la columna de la derecha, así que el orden del documento se
    puede comprobar leyéndolo. Además es la única que hay para las filas que recepción
    escribió o editó a mano, y esas también tienen que caer en su sitio.
    """
    minutos = _horas.primera_en(horario)
    return SIN_HORA if minutos is None else minutos

# --- Colores exactos medidos del documento original ---
VERDE = colors.Color(0.1216, 0.2275, 0.1804)   # #1F3A2E
BLANCO = colors.white

ANCHO, ALTO = letter  # 612 x 792

# --- Geometría medida del original (en puntos, origen arriba-izquierda) ---
TABLA_X = 27
TABLA_ANCHO_COLS = [116, 97, 150, 197]         # Day, Activity, Schedule, Details
TABLA_Y_ENCABEZADO = 139
ALTO_ENCABEZADO = 32

# HASTA DÓNDE PUEDE BAJAR LA TABLA, medido desde el borde de abajo de la hoja.
#
# En el fondo impreso, el lema «Where luxury meets the wild nature of Corcovado» ocupa
# de y=101 a y=135, y la tarjeta blanca termina en y=77. Dejando el pie en 150 la tabla
# nunca lo pisa y queda un dedo de aire.
#
# ESTO ES LO QUE ANTES NO EXISTÍA. La tabla se dibujaba de una sola pieza desde arriba,
# midiera lo que midiera: con catorce filas ya tapaba el lema, y con dieciocho se salía
# 137 puntos por debajo de la hoja —o sea que las últimas actividades, incluida la
# salida del huésped, NO ESTABAN en el PDF—. Y no fallaba nada: el archivo se descargaba
# igual, con menos días adentro. Lo reportó el lodge con la reserva de la habitación 22.
TABLA_Y_PIE = 150
TITULO_Y = 66
SUBTITULO_Y1, SUBTITULO_Y2 = 63, 76

_base = os.environ.get("HOTEL_RESOURCE_DIR") or os.path.join(os.path.dirname(__file__), "..")
ASSETS = os.path.join(_base, "frontend", "assets")
if not os.path.isdir(ASSETS):
    ASSETS = os.path.join(os.path.dirname(__file__), "..", "frontend", "assets")
DIR_ITIN = os.path.join(ASSETS, "itinerario")
DIR_FUENTES = os.path.join(ASSETS, "fonts")

MESES_EN = ["January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December"]

_fuentes_ok = False


_fuentes_por_idioma = set()


def _registrar_fuentes(idioma="en"):
    """Registra las tipografías del idioma. Se usan alternativas libres muy parecidas
    a las del diseño original (The Seasons -> Playfair, Agrandir Narrow -> Archivo
    Narrow), porque las originales vienen incrustadas solo como subconjunto de letras.
    Para el ruso se usan versiones con alfabeto cirílico."""
    global _fuentes_ok
    import traducciones as _tr
    sufijo = "Cyr" if idioma in _tr.IDIOMAS_CIRILICOS else "Lat"
    if sufijo in _fuentes_por_idioma:
        _fuentes_ok = True
        return True
    archivos = _tr.fuentes_para(idioma)
    try:
        pdfmetrics.registerFont(TTFont(f"Titulo{sufijo}", os.path.join(DIR_FUENTES, archivos["titulo"])))
        pdfmetrics.registerFont(TTFont(f"Encabezado{sufijo}", os.path.join(DIR_FUENTES, archivos["encabezado"])))
        pdfmetrics.registerFont(TTFont(f"Cuerpo{sufijo}", os.path.join(DIR_FUENTES, archivos["cuerpo"])))
        pdfmetrics.registerFont(TTFont(f"CuerpoBold{sufijo}", os.path.join(DIR_FUENTES, archivos["cuerpo_bold"])))
        pdfmetrics.registerFont(TTFont(f"Italica{sufijo}", os.path.join(DIR_FUENTES, archivos["italica"])))
        _fuentes_por_idioma.add(sufijo)
        _fuentes_ok = True
    except Exception:
        _fuentes_ok = False
    return _fuentes_ok


def _f(nombre, respaldo, sufijo="Lat"):
    return f"{nombre}{sufijo}" if _fuentes_ok else respaldo


def _fecha_larga(iso):
    try:
        d = datetime.date.fromisoformat(iso)
        return f"{MESES_EN[d.month - 1]} {d.day:02d}"
    except (ValueError, TypeError):
        return iso or ""


def nombre_bienvenida(nombre_principal, huespedes):
    """'Welcome ___' con los nombres de pila de todos los huéspedes: 'Mark & Honi'."""
    import unicodedata
    nombres, vistos = [], set()

    def sin_acentos(s):
        base = unicodedata.normalize("NFD", s)
        return "".join(ch for ch in base if unicodedata.category(ch) != "Mn").lower()

    def agregar(n):
        if not n:
            return
        limpio = n.replace("–", " ").replace("-", " ").strip()
        partes = [p for p in limpio.split() if p.isalpha() and len(p) > 1]
        if not partes:
            return
        nombre = partes[0].capitalize()
        # Se comparan sin acentos para no repetir variantes del mismo nombre
        # (ej. "Soeren" y "Sören" son la misma persona escrita distinto).
        clave = sin_acentos(nombre).replace("oe", "o").replace("ae", "a").replace("ue", "u")
        if clave not in vistos:
            vistos.add(clave)
            nombres.append(nombre)

    if nombre_principal and "," in nombre_principal:
        agregar(nombre_principal.split(",", 1)[1])
    elif nombre_principal:
        agregar(nombre_principal)
    for h in huespedes or []:
        agregar(h)

    if not nombres:
        return "Guest"
    if len(nombres) == 1:
        return nombres[0]
    if len(nombres) == 2:
        return " & ".join(nombres)
    return ", ".join(nombres[:-1]) + " & " + nombres[-1]


def calcular_logistica_salida(hora_vuelo):
    """Horarios del día de salida por Drake, calculados desde la hora del vuelo:
      · Bote: 2 horas antes del vuelo
      · Equipaje listo: 3 horas antes
      · Check-out: 20 minutos antes del bote
    Excepción: si el equipaje quedara antes de las 5:45 a.m., se deja a las 5:45 a.m.,
    porque más temprano no es razonable para el huésped."""
    if not hora_vuelo:
        return None
    try:
        texto = hora_vuelo.lower().replace(".", "").replace(" ", "")
        es_pm = "pm" in texto
        es_am = "am" in texto
        reloj = texto.replace("pm", "").replace("am", "")
        h, m = [int(x) for x in reloj.split(":")]
        if es_pm and h < 12:
            h += 12
        if es_am and h == 12:
            h = 0
    except (ValueError, AttributeError):
        return None

    vuelo = datetime.datetime(2000, 1, 1, h, m)
    bote = vuelo - datetime.timedelta(hours=2)
    equipaje = vuelo - datetime.timedelta(hours=3)

    # Excepción para vuelos muy tempranos: no se recoge equipaje antes de las 5:45 a.m.
    # ni sale el bote antes de las 6:00 a.m., aunque la resta diera más temprano.
    # (Ej. vuelo 7:30 a.m.: la regla daría equipaje 4:30 y bote 5:30, que no es razonable.)
    min_equipaje = datetime.datetime(2000, 1, 1, 5, 45)
    min_bote = datetime.datetime(2000, 1, 1, 6, 0)
    excepcion = equipaje < min_equipaje or bote < min_bote
    equipaje = max(equipaje, min_equipaje)
    bote = max(bote, min_bote)

    # El check-out va entre la recogida de equipaje y la salida del bote
    checkout = max(bote - datetime.timedelta(minutes=20),
                   equipaje + datetime.timedelta(minutes=5))

    def fmt(t):
        h12 = t.hour % 12 or 12
        return f"{h12}:{t.minute:02d} {'a' if t.hour < 12 else 'p'}.m."

    return {"equipaje": fmt(equipaje), "checkout": fmt(checkout), "bote": fmt(bote),
            "excepcion_vuelo_temprano": excepcion}


def texto_cita_spa(cita):
    """La fila del itinerario para una cita de spa, EN INGLÉS.

    En inglés porque así funciona el itinerario: las filas se guardan en el idioma base
    y se traducen al mostrarlas, según el idioma que tenga el documento. Así una misma
    cita se lee en español, portugués, francés o ruso sin guardarla cinco veces.

    El nombre del tratamiento NO se traduce: «Deep Connection» se llama igual en la
    carta del spa y en la factura, y traducirlo haría que el huésped pidiera una cosa y
    leyera otra.
    """
    minutos = cita.get("minutos")
    if str(cita.get("programa") or "").upper() == "WELLNESS":
        # EL WELLNESS PROGRAM, con su propio encabezado y DÓNDE: una clase de yoga no es
        # en el spa, y «Please arrive at the spa» mandaría al huésped al sitio que no es.
        # Como el tratamiento, el nombre de la actividad y el del lugar no se traducen.
        actividad = (cita.get("tratamiento") or "").strip()
        detalles = [actividad + "."] if actividad else []
        if cita.get("lugar"):
            detalles.append(f"Location: {cita['lugar']}.")
        detalles.append("Please arrive 10 minutes early.")
        detalles.append("Confirmed with the wellness team.")
        return {
            "nombre": "Wellness Program",
            "duracion": f"{minutos} minutes" if minutos else "",
            "horario": cita.get("hora") or "",
            "detalles": " ".join(detalles),
        }
    nombre = (cita.get("tratamiento") or "Spa").strip()
    # La ACTIVIDAD va sola: 'traducir_actividad' busca la cadena COMPLETA en el catálogo,
    # así que pegarle el nombre del tratamiento haría que no coincidiera con nada y el
    # encabezado se quedara en inglés aunque el itinerario esté en español. El nombre del
    # tratamiento va en los detalles, donde no se traduce —y así debe ser.
    detalles = [nombre + "."] if nombre else []
    # EN LA HABITACIÓN (2027-01-01): decirle «llega al spa» lo mandaría a esperar a una
    # terapeuta que va camino de su cuarto.
    if (cita.get("lugar") or "").strip() == "Habitación":
        detalles.append("The therapist will come to your room.")
    else:
        detalles.append("Please arrive 10 minutes early at the spa.")
    detalles.append("Confirmed with the spa.")
    return {
        "nombre": "Spa Treatment",
        "duracion": f"{minutos} minutes" if minutos else "",
        "horario": cita.get("hora") or "",
        "detalles": " ".join(detalles),
    }


def texto_traslado_extra(horas):
    """La fila del itinerario para un BT —el viaje de bote EXTRA—, EN INGLÉS.

    QUÉ ES UN BT. Aparte del bote con el que el huésped llega y el que se lo lleva, hay
    reservas que piden un traslado suelto a mitad de estadía: para un tour con otro
    operador, para subirse al bote de unos amigos, para ir al pueblo. Ver boat_transfer.

    POR QUÉ ENTRA AL DOCUMENTO DEL HUÉSPED. Hasta ahora el BT existía solo del lado de la
    operación —salía en Transporte para que alguien le asignara bote y capitán— y el
    itinerario que recibe el huésped no lo mencionaba. Medido en la base del lodge: la
    reserva de la habitación 25 tiene un BT el 08 de noviembre a las 6:25 a.m. y su
    itinerario guardado NO TIENE NINGUNA FILA ese día. El huésped leía un día en blanco y
    el bote salía a las seis y veinticinco de la mañana. Lo pidió el lodge: «¿es posible
    que este tipo de acontecimientos los agregue al itinerario en el mismo formato como
    agrega los tours?».

    `horas` son las de ese día, en «HH:MM». Una sola es un viaje de ida; DOS son ida y
    vuelta —así las devuelve boat_transfer cuando la nota lo dice— y van en la MISMA fila
    porque para el huésped es un solo acontecimiento: se va a las 6:25 y vuelve a las
    2:00. En Transporte sí son dos corridas, y ahí está bien que lo sean: cada movimiento
    de bote necesita su capitán.

    LA NOTA INTERNA NO SE COPIA. En la base dice «Clientes solicitan BT el 08 para tour
    con Pacheco… C-EBT 07/11 Pago pendiente»: eso es para quien coordina el bote, no para
    el huésped. La fila dice lo que el huésped necesita saber —que hay un bote y a qué
    hora— y manda el resto a recepción, que es quien sabe el destino. Recepción puede
    editar la fila como cualquier otra del itinerario.
    """
    legibles = [cat.hora_legible(h) for h in horas if h]
    if not legibles:
        horario = "Boat departure at ___"
    elif len(legibles) == 2:
        horario = f"Boat departure at {legibles[0]}\nReturn at {legibles[1]}"
    else:
        horario = "\n".join(f"Boat departure at {h}" for h in legibles)
    return {
        "nombre": "Boat Transfer",
        "duracion": "",
        "horario": horario,
        "detalles": "Extra boat transfer.\nPlease confirm the details at reception.",
        # Sin hora el documento diría «Boat departure at ___», que no le sirve a nadie:
        # se marca para que recepción la escriba, igual que un tour sin horario.
        "requiere_revision": not legibles,
    }


def construir_filas(datos):
    """Las filas del itinerario, EN EL ORDEN EN QUE PASAN LAS COSAS.

    La llegada abre el documento y la salida lo cierra; en medio van los tours y el spa
    ordenados por fecha y, dentro del mismo día, por hora: de la más temprana a la más
    tarde. Lo pidió el lodge y es lo que espera quien lo lee — un itinerario se lee como
    la agenda del día, no como una lista.

    Antes no era así por dos motivos, y los dos se arreglan aquí: los tours venían en el
    orden que los devolvía la base (por fecha, pero sin mirar la hora), así que un
    pajareo de las 6 de la mañana se imprimía debajo de la caminata nocturna del mismo
    día; y las citas de spa se pegaban TODAS al final, después del último tour, aunque
    fueran del segundo día de la estadía.
    """
    llegada = cat.texto_llegada(datos.get("punto_entrada"), datos.get("vuelo_entrada"),
                                datos.get("hora_vuelo_entrada"))
    filas = [(_fecha_larga(datos["arr_date_iso"]), llegada)]

    # (fecha, hora, cuántas van) : lo tercero mantiene el orden original entre dos
    # actividades que empiezan a la misma hora, en vez de dejarlo al azar.
    enmedio = []
    for t in datos.get("tours", []):
        externo = (t.get("guia_nombre") or "").upper() == "EXTERNO"
        info = cat.texto_tour(t["tour_codigo"], guia_es_externo=externo,
                              horario_del_catalogo=t.get("horario_inicio"),
                              privado=t.get("es_privado"),
                              # Lo que el lodge escribió en el Catálogo manda sobre el
                              # texto del archivo, campo por campo.
                              ficha={"nombre": t.get("itin_nombre"),
                                     "duracion": t.get("itin_duracion"),
                                     "horario": t.get("itin_horario"),
                                     "detalles": t.get("itin_detalles")})
        enmedio.append((t["fecha"] or "", _minuto_de_inicio(info["horario"]),
                        len(enmedio), info))

    for s in datos.get("spa", []):
        info = texto_cita_spa(s)
        enmedio.append((s["fecha"] or "", _minuto_de_inicio(info["horario"]),
                        len(enmedio), info))

    # LA MUDANZA VA EN SU DÍA, entre lo demás, no al principio ni al final: el huésped
    # lee su itinerario como la agenda del día, y el cambio de cuarto pasa ese día como
    # pasa un tour. Ver catalogo_itinerario.texto_cambio_habitacion.
    for c in datos.get("cambios_de_habitacion", []):
        info = cat.texto_cambio_habitacion(c.get("de"), c.get("a"), c.get("ficha"))
        enmedio.append((c.get("fecha") or "", _minuto_de_inicio(info["horario"]),
                        len(enmedio), info))

    # Los BT: UNA fila por día, no una por movimiento de bote. Ver texto_traslado_extra.
    #
    # Se quitan las horas repetidas antes de agruparlas porque la misma reserva puede
    # tener el BT guardado dos veces —una por el PDF y otra por Opera, que son orígenes
    # distintos y cada uno escribe su fila— y el huésped no tiene por qué leer dos veces
    # el mismo bote.
    por_dia = {}
    for t in datos.get("traslados_extra", []):
        horas = por_dia.setdefault(t.get("fecha") or "", [])
        if t.get("hora") and t["hora"] not in horas:
            horas.append(t["hora"])
    for fecha in sorted(por_dia):
        info = texto_traslado_extra(sorted(por_dia[fecha]))
        enmedio.append((fecha, _minuto_de_inicio(info["horario"]), len(enmedio), info))

    enmedio.sort(key=lambda x: (x[0], x[1], x[2]))
    for fecha, _hora, _n, info in enmedio:
        filas.append((_fecha_larga(fecha), info))

    logistica = datos.get("logistica_salida")
    if logistica is None and (datos.get("punto_salida") or "").lower() == "drake":
        logistica = calcular_logistica_salida(datos.get("hora_vuelo_salida"))
    salida = cat.texto_salida(datos.get("punto_salida"), datos.get("vuelo_salida"),
                              datos.get("hora_vuelo_salida"), logistica)
    filas.append((_fecha_larga(datos["dep_date_iso"]), salida))
    return filas


def _hoja_del_itinerario(c, titulo, idioma, sufijo):
    """Todo lo que lleva una hoja del itinerario MENOS la tabla: fondo, «Welcome ___»,
    el subtítulo y el lema del pie.

    Es una función aparte porque se dibuja en CADA hoja del itinerario, no solo en la
    primera. Cuando las actividades no caben en una, las que siguen tienen que salir en
    el mismo papel y con el nombre del huésped: si dos hojas se separan en recepción,
    cada una se sabe de quién es.
    """
    import traducciones as tr

    base = os.path.join(DIR_ITIN, "pagina1_base.jpg")
    if os.path.exists(base):
        c.drawImage(base, 0, 0, width=ANCHO, height=ALTO, mask="auto")

    # Título "Welcome ___"
    c.setFillColor(colors.black)
    tam = 19.1
    fuente = _f("Titulo", "Times-Bold", sufijo)
    # Si el nombre es largo, se reduce para que no se salga de la tarjeta
    while tam > 12 and pdfmetrics.stringWidth(titulo, fuente, tam) > 430:
        tam -= 0.5
    c.setFont(fuente, tam)
    c.drawCentredString(ANCHO / 2, ALTO - TITULO_Y - tam * 0.75, titulo)

    # En inglés el subtítulo ya viene impreso en la plantilla. En los demás idiomas
    # se tapa con blanco y se escribe el texto traducido.
    if idioma != "en":
        c.setFillColor(colors.white)
        c.rect(66, ALTO - 134, ANCHO - 132, 48, stroke=0, fill=1)
        c.setFillColor(colors.black)
        c.setFont(_f("Italica", "Times-Italic", sufijo), 10.5)
        c.drawCentredString(ANCHO / 2, ALTO - 104, tr.t("sub1", idioma))
        sub2 = tr.t("sub2", idioma)
        tam2 = 10.5
        while tam2 > 7 and pdfmetrics.stringWidth(sub2, _f("Italica", "Times-Italic", sufijo), tam2) > ANCHO - 150:
            tam2 -= 0.5
        c.setFont(_f("Italica", "Times-Italic", sufijo), tam2)
        c.drawCentredString(ANCHO / 2, ALTO - 118, sub2)

    # El lema del pie también viene impreso en inglés en el diseño base
    if idioma != "en":
        c.setFillColor(colors.white)
        c.rect(120, ALTO - 690, ANCHO - 240, 48, stroke=0, fill=1)
        c.setFillColor(colors.Color(0.114, 0.2, 0.165))
        lema = tr.t("lema", idioma)
        tam_l = 15
        fuente_l = _f("Titulo", "Times-Bold", sufijo)
        # Se parte en dos líneas si no cabe, como en el original
        if pdfmetrics.stringWidth(lema, fuente_l, tam_l) > ANCHO - 250:
            palabras = lema.split()
            mitad = len(palabras) // 2
            for i in range(mitad, len(palabras)):
                if pdfmetrics.stringWidth(" ".join(palabras[:i]), fuente_l, tam_l) > (ANCHO - 250) / 2:
                    mitad = i
                    break
            lineas = [" ".join(palabras[:mitad]), " ".join(palabras[mitad:])]
        else:
            lineas = [lema]
        c.setFont(fuente_l, tam_l)
        yl = ALTO - 658
        for l in lineas:
            c.drawCentredString(ANCHO / 2, yl, l)
            yl -= 18


def _tabla_del_itinerario(filas_tabla, idioma, sufijo):
    """La tabla del itinerario, lista para medir y para partir."""
    import traducciones as tr

    est_dia = ParagraphStyle("dia", fontName=_f("Encabezado", "Times-Roman", sufijo), fontSize=13,
                             textColor=BLANCO, alignment=TA_CENTER, leading=16)
    est_th = ParagraphStyle("th", fontName=_f("Encabezado", "Times-Roman", sufijo), fontSize=13,
                            textColor=BLANCO, alignment=TA_CENTER, leading=16)
    est_act = ParagraphStyle("act", fontName=_f("Cuerpo", "Helvetica", sufijo), fontSize=11,
                             textColor=VERDE, alignment=TA_CENTER, leading=13)
    est_cel = ParagraphStyle("cel", fontName=_f("Cuerpo", "Helvetica", sufijo), fontSize=10.5,
                             textColor=VERDE, alignment=TA_CENTER, leading=12.5)

    data = [[Paragraph(tr.t(k, idioma), est_th)
             for k in ("dia", "actividad", "horario", "detalles")]]

    for fecha, info in filas_tabla:
        nombre_tr = tr.traducir_actividad(info["nombre"], idioma)
        nombre = nombre_tr.replace("\n", "<br/>")
        if info.get("duracion"):
            dur = tr.traducir_texto(info["duracion"], idioma)
            nombre += f'<br/><font size="8">{dur}</font>'
        horario = tr.formatear_horas(tr.traducir_texto(info["horario"], idioma), idioma)
        detalles = tr.formatear_horas(tr.traducir_texto(info["detalles"], idioma), idioma)
        data.append([
            Paragraph(fecha, est_dia),
            Paragraph(nombre, est_act),
            Paragraph(horario.replace("\n", "<br/>"), est_cel),
            Paragraph(detalles.replace("\n", "<br/>"), est_cel),
        ])

    # repeatRows=1: al pasar a otra hoja, el encabezado Day/Activity/Schedule/Details se
    # repite. Sin eso la segunda hoja son cuatro columnas sin nombre.
    #
    # NO se usa splitInRow. Deja partir una fila por dentro, que suena a lo que hace
    # falta, pero medido con esta tabla el resto que devuelve sale MÁS ALTO que lo que
    # recibió —740 puntos entran, 971 salen— y a partir de ahí cada hoja se lleva un
    # renglón: sesenta hojas para una celda. Las filas que no caben se parten antes, en
    # `_filas_que_quepan`.
    tabla = Table(data, colWidths=TABLA_ANCHO_COLS, repeatRows=1)
    tabla.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), VERDE),      # encabezado completo en verde
        ("BACKGROUND", (0, 1), (0, -1), VERDE),      # columna de fecha en verde
        ("BACKGROUND", (1, 1), (-1, -1), BLANCO),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.Color(0.85, 0.82, 0.76)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    return tabla


def _alto_disponible():
    """Lo que mide la banda donde cabe la tabla, de arriba de todo al pie de la tarjeta."""
    return (ALTO - TABLA_Y_ENCABEZADO) - TABLA_Y_PIE


# Por debajo de esto no hace falta ni medir: la columna de detalles tiene 197 puntos y
# cabe un renglón de unos 38 caracteres, así que 400 caracteres son once renglones —muy
# lejos de llenar una hoja—. Es solo para no armar una tabla de prueba por cada fila.
LARGO_QUE_VALE_MEDIR = 400


def _filas_que_quepan(c, filas_tabla, idioma, sufijo):
    """Parte las filas que no cabrían NI EN UNA HOJA VACÍA.

    POR QUÉ ACÁ Y NO AL REPARTIR. Una fila es indivisible al dibujar: o entra entera en
    la hoja o se sale. Reportlab tiene una opción para partirla por dentro (`splitInRow`)
    y con esta tabla sale mal —el resto que devuelve mide más que lo que recibió, 740
    puntos entran y 971 salen, y desde ahí cada hoja se lleva un renglón suelto—. Así
    que lo que no cabe se parte antes de armar la tabla: el texto sigue en otra fila con
    el mismo día, y la actividad y el horario van en blanco porque es la misma actividad.

    En la práctica no se usa casi nunca: hace falta un detalle de más de mil caracteres,
    y eso solo sale de una edición a mano. Está porque la alternativa es que ese texto
    desaparezca del documento sin que nada avise, que es justo lo que se está arreglando.
    """
    disponible = _alto_disponible()
    salida = []
    for fecha, info in filas_tabla:
        largo = len(info.get("detalles") or "") + len(info.get("nombre") or "")
        if largo <= LARGO_QUE_VALE_MEDIR:
            salida.append((fecha, info))
            continue
        salida.extend(_partir_hasta_que_quepa(c, fecha, info, idioma, sufijo, disponible))
    return salida


def _partir_hasta_que_quepa(c, fecha, info, idioma, sufijo, disponible):
    """Esta fila, o los pedazos en que hubo que partirla. Se mide de verdad."""
    _, alto = _tabla_del_itinerario([(fecha, info)], idioma, sufijo).wrapOn(
        c, sum(TABLA_ANCHO_COLS), disponible)
    # El encabezado va incluido en la medida; por eso se compara contra la hoja entera.
    if alto <= disponible:
        return [(fecha, info)]

    palabras = (info.get("detalles") or "").split()
    if len(palabras) < 2:
        # Ya no hay por dónde cortar: una sola palabra, o el texto largo está en la
        # columna de la actividad. Se deja como está; partirla más no arregla nada.
        return [(fecha, info)]

    mitad = len(palabras) // 2
    primera = dict(info, detalles=" ".join(palabras[:mitad]))
    # La continuación repite el día —para que se sepa de qué día es si la hoja se
    # separa— y deja actividad y horario en blanco: es la misma actividad de arriba.
    segunda = {"nombre": "", "duracion": "", "horario": "",
               "detalles": " ".join(palabras[mitad:])}
    return (_partir_hasta_que_quepa(c, fecha, primera, idioma, sufijo, disponible)
            + _partir_hasta_que_quepa(c, fecha, segunda, idioma, sufijo, disponible))


def _dibujar_tabla_por_hojas(c, tabla, titulo, idioma, sufijo):
    """Reparte la tabla en las hojas que haga falta. Devuelve cuántas usó.

    LO QUE ESTO ARREGLA: antes se dibujaba de una sola pieza, midiera lo que midiera, y
    lo que no cabía en la hoja no se veía en ninguna parte. No es que saliera apretado:
    las últimas actividades del huésped —la salida incluida— simplemente no estaban en
    el archivo, y nada avisaba. Ahora, cuando no cabe, se corta por una línea de la
    tabla y lo que sigue arranca en otra hoja con el mismo diseño.
    """
    ancho = sum(TABLA_ANCHO_COLS)
    disponible = _alto_disponible()

    hojas = 0
    pendiente = tabla
    while pendiente is not None:
        if hojas:
            c.showPage()
            _hoja_del_itinerario(c, titulo, idioma, sufijo)
        hojas += 1

        _, alto = pendiente.wrapOn(c, ancho, disponible)
        parte = pendiente
        if alto <= disponible:
            pendiente = None
        else:
            trozos = pendiente.split(ancho, disponible)
            # QUE CADA HOJA SE LLEVE ALGO, medido en altura. Si lo que sobra no es más
            # corto que lo que había, partir no sirvió de nada y seguir sería un bucle
            # que no termina: se dibuja lo que hay y se corta aquí. Una hoja apretada es
            # un problema; un servidor colgado deja al lodge sin documento.
            resto = trozos[1] if len(trozos) >= 2 else None
            alto_resto = None
            if resto is not None:
                _, alto_resto = resto.wrapOn(c, ancho, disponible)
            if alto_resto is None or alto_resto >= alto:
                pendiente = None
            else:
                parte, pendiente = trozos[0], resto
                _, alto = parte.wrapOn(c, ancho, disponible)

        parte.drawOn(c, TABLA_X, ALTO - TABLA_Y_ENCABEZADO - alto)
    return hojas


def generar_pdf(datos, idioma="en"):
    import traducciones as tr
    _registrar_fuentes(idioma)
    sufijo = "Cyr" if idioma in tr.IDIOMAS_CIRILICOS else "Lat"
    buf = io.BytesIO()
    c = canvas_mod.Canvas(buf, pagesize=letter)

    titulo = f"{tr.t('bienvenida', idioma)} {datos.get('nombre_bienvenida','')}"
    _hoja_del_itinerario(c, titulo, idioma, sufijo)

    # Si vienen filas ya armadas (por ejemplo editadas por recepción) se usan tal cual;
    # si no, se construyen desde los datos de la reserva.
    if datos.get("_filas_listas") is not None:
        filas_tabla = [(_fecha_en_idioma(f.get("dia", ""), idioma), {
            "nombre": f.get("actividad", ""), "duracion": f.get("duracion", ""),
            "horario": f.get("horario", ""), "detalles": f.get("detalles", ""),
        }) for f in datos["_filas_listas"]]
    else:
        filas_tabla = [(_fecha_en_idioma(fe, idioma), inf) for fe, inf in construir_filas(datos)]

    filas_tabla = _filas_que_quepan(c, filas_tabla, idioma, sufijo)
    _dibujar_tabla_por_hojas(
        c, _tabla_del_itinerario(filas_tabla, idioma, sufijo), titulo, idioma, sufijo)

    c.showPage()

    # --- Página 2: horarios del lodge, escritos como texto para poder traducirlos ---
    base2 = os.path.join(DIR_ITIN, "pagina2_base.jpg")
    if os.path.exists(base2):
        c.drawImage(base2, 0, 0, width=ANCHO, height=ALTO, mask="auto")

    y = ALTO - 118
    c.setFillColor(colors.Color(0.114, 0.2, 0.165))
    c.setFont(_f("Titulo", "Times-Bold", sufijo), 26)
    c.drawCentredString(ANCHO / 2, y, tr.t("titulo_horarios", idioma))
    y -= 40

    # Marco del cuadro de horarios, como en el diseño original
    alto_cuadro = 300
    c.setStrokeColor(colors.Color(0.85, 0.82, 0.76))
    c.setLineWidth(0.8)
    c.rect(96, y - alto_cuadro + 26, ANCHO - 192, alto_cuadro, stroke=1, fill=0)

    c.setFillColor(colors.black)
    for nombre, horario in cat.HORARIOS_LODGE:
        if not nombre:
            y -= 11
            continue
        etiqueta = tr.traducir_servicio(nombre, idioma)
        linea = f"{etiqueta}: {tr.formatear_horas(horario, idioma)}"
        tam = 11.5
        while tam > 8 and pdfmetrics.stringWidth(linea, _f("Cuerpo", "Helvetica", sufijo), tam) > ANCHO - 220:
            tam -= 0.5
        c.setFont(_f("Cuerpo", "Helvetica", sufijo), tam)
        c.drawCentredString(ANCHO / 2, y, linea)
        y -= 19

    y -= 16
    c.setFont(_f("Cuerpo", "Helvetica", sufijo), 11)
    c.drawCentredString(ANCHO / 2, y, tr.t("snacks", idioma))
    y -= 26
    c.drawCentredString(ANCHO / 2, y, tr.t("whatsapp", idioma))
    y -= 18
    c.setFont(_f("CuerpoBold", "Helvetica-Bold", sufijo), 13)
    c.drawCentredString(ANCHO / 2, y, cat.WHATSAPP_RECEPCION)

    y -= 44
    c.setFillColor(colors.Color(0.114, 0.2, 0.165))
    c.setFont(_f("Titulo", "Times-Bold", sufijo), 11.5)
    for linea in tr.t("cierre", idioma).split("\n"):
        c.drawCentredString(ANCHO / 2, y, linea)
        y -= 15

    c.showPage()

    c.save()
    buf.seek(0)
    return buf


# ---------------------------------------------------------------------------
# Armado del itinerario a partir de los datos de una reserva
# ---------------------------------------------------------------------------

def datos_de_reserva(conn, conf_no):
    """Reúne de la base de datos todo lo que necesita el itinerario.

    UNA ESTADÍA, UN DOCUMENTO. Cuando el huésped se muda de la 6 a la 8 a mitad de
    estadía, Opera manda DOS reservas —un check-out y un check-in— y el huésped recibía
    dos itinerarios: el primero cerraba con «Departure Day, boat to Sierpe» el día del
    cambio, y el segundo abría con la llegada. Leía que se iba del lodge, y sus tours
    quedaban repartidos entre los dos papeles.

    SE ARREGLA AQUÍ Y NO EN CADA PANTALLA, a propósito: todo lo que toca itinerarios
    —abrirlo, regenerarlo, incorporar cambios, el PDF, el QR del huésped, reflejar un
    tour nuevo— pasa por esta función. Arreglándola quedan arreglados los seis caminos
    de una vez, en vez de seis sitios que después se desalinean.

    Qué sale de dónde en una estadía partida: la LLEGADA de la primera, la SALIDA de la
    última, y los tours, el spa y los botes de TODAS. Ver estadias.py.
    """
    import estadias as est

    cadena = est.cadena_de(conn, conf_no)
    marcas = ",".join("?" * len(cadena))
    filas = {str(f["conf_no"]): dict(f) for f in conn.execute(
        f"SELECT * FROM reserva WHERE conf_no IN ({marcas})", cadena)}
    if str(conf_no) not in filas:
        return None
    # Si algún eslabón ya no está, se sigue con los que sí: un itinerario a medias es
    # mejor que ninguno.
    cadena = [c for c in cadena if c in filas]
    marcas = ",".join("?" * len(cadena))
    r = filas[cadena[0]]            # la primera manda: el saludo y el día de llegada
    ultima = filas[cadena[-1]]      # la última: el día de salida y por dónde se va

    # Los huéspedes de TODA la estadía, sin repetir y en orden. Repetidos, el saludo del
    # documento diría dos veces el mismo nombre.
    huespedes, vistos = [], set()
    for h in conn.execute(
            f"SELECT nombre_completo FROM huesped WHERE conf_no IN ({marcas})", cadena):
        nombre = dict(h)["nombre_completo"]
        if nombre and nombre not in vistos:
            vistos.add(nombre)
            huespedes.append(nombre)
    # El horario del catálogo viene para poder rellenar la hora de las fichas que la
    # tienen en blanco: un tour agregado desde la pantalla de Catálogo trae su hora ahí,
    # y sin esto el itinerario del huésped seguía diciendo «___» aunque estuviera puesta.
    # LEFT JOIN y no JOIN: un tour sin fila en el catálogo tiene que seguir apareciendo
    # en el itinerario del huésped, no desaparecer de él.
    # Y LA DESCRIPCIÓN QUE EL LODGE ESCRIBIÓ EN EL CATÁLOGO, por la misma razón que el
    # horario: lo que alguien puso en la pantalla tiene que llegar al documento del
    # huésped. Antes esa descripción solo existía escrita en catalogo_itinerario.py, así
    # que corregirla pedía tocar un archivo y desplegar.
    #
    # Se piden las columnas con COALESCE a vacío: una base que todavía no tenga la
    # migración aplicada devolvería NULL, y vacío ya quiere decir «usá el de siempre».
    tours = [dict(t) for t in conn.execute(
        """SELECT ta.fecha, ta.tour_codigo, ta.guia_nombre, ta.es_privado,
                  tc.horario_inicio,
                  COALESCE(tc.itin_nombre, '')   AS itin_nombre,
                  COALESCE(tc.itin_duracion, '') AS itin_duracion,
                  COALESCE(tc.itin_horario, '')  AS itin_horario,
                  COALESCE(tc.itin_detalles, '') AS itin_detalles
           FROM tour_asignado ta
           LEFT JOIN tour_catalogo tc ON tc.codigo = ta.tour_codigo
           WHERE ta.conf_no IN (""" + marcas + ") ORDER BY ta.fecha", cadena)]

    # Las citas de spa CONFIRMADAS. Solo esas: una solicitud que el spa todavía no
    # confirmó no se le puede prometer al huésped en su itinerario — si después no
    # alcanza la hora, el itinerario ya se lo prometió.
    #
    # El texto se guarda en INGLÉS porque así funciona el itinerario: las filas se
    # guardan en inglés y se traducen al mostrarlas, en el idioma que tenga el
    # documento. Ver traducir_actividad y traducir_texto en traducciones.py.
    try:
        spa = [dict(s) for s in conn.execute(
            """SELECT c.fecha, c.hora, c.minutos, s.nombre AS tratamiento,
                      c.programa, c.lugar
               FROM spa_cita c LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
               WHERE c.conf_no IN (""" + marcas + """) AND c.estado IN ('CONFIRMADA','HECHA')
                 AND c.hora IS NOT NULL
               ORDER BY c.fecha, c.hora""", cadena)]
    except Exception:
        # Una base sin las tablas del spa (antes de migrar) no puede dejar sin
        # itinerario a nadie.
        spa = []

    # Los BT: el viaje de bote EXTRA que pide la reserva a mitad de estadía. Se leen de
    # la MISMA tabla que usa Transporte, para que el huésped y quien prepara el bote no
    # puedan leer días ni horas distintas. Es la lección que este sistema ya pagó cuatro
    # veces: una regla arreglada en una función y rota donde otra pantalla arma su SQL.
    try:
        traslados = [dict(t) for t in conn.execute(
            """SELECT fecha, hora FROM traslado_extra
               WHERE conf_no IN (""" + marcas + ") ORDER BY fecha, hora", cadena)]
    except Exception:
        traslados = []     # una base sin la tabla no deja sin itinerario a nadie

    def a_iso(dd):
        if not dd:
            return None
        try:
            d, m, y = dd.split("-")
            return f"20{y}-{m}-{d}"
        except ValueError:
            return dd

    # LAS MUDANZAS, una por empalme. El huésped tiene que leer que el día 3 duerme en
    # otro cuarto: es lo único de su estadía que cambia sin que él lo pida.
    #
    # La redacción puede estar escrita en el Catálogo, en Información extra, con el
    # nombre «Room change». Es la misma regla que las descripciones de los tours: lo que
    # el lodge escribió en la pantalla manda sobre lo que está escrito en el código.
    try:
        ficha_cambio = conn.execute(
            """SELECT nombre, duracion, horario, detalles FROM itin_extra
               WHERE activo = 1 AND LOWER(TRIM(nombre)) IN ('room change','cambio de habitación',
                                                            'cambio de habitacion')
               ORDER BY orden, id LIMIT 1""").fetchone()
        ficha_cambio = dict(ficha_cambio) if ficha_cambio else None
    except Exception:
        ficha_cambio = None     # base sin la tabla todavía

    cambios = []
    for anterior, siguiente in zip(cadena, cadena[1:]):
        # QUIEN NO SE MUDA NO TIENE QUE LEER UNA MUDANZA. Una estadía partida también
        # puede ser la noche adicional pegada por delante del paquete, y entonces las
        # dos reservas son del MISMO cuarto: la fila saldría «Room change · From room 26
        # to room 26». El huésped la lee, entiende que a mitad de viaje tiene que mover
        # el equipaje, y llama a recepción a preguntar a qué hora. Se salta aquí y no en
        # el catálogo porque aquí es donde se sabe de qué dos cuartos se habla.
        if est._mismo_cuarto(filas[anterior]["room_no"], filas[siguiente]["room_no"]):
            continue
        cambios.append({
            # EN ISO, como todo lo demás de este diccionario. `arr_date` es «06-12-26» y
            # el resto de las fechas del itinerario —tours, spa, botes— son «2026-12-06».
            # Sin convertirla, `_fecha_larga` no la entiende y la devuelve tal cual; el
            # día impreso queda «06-12-26», `_clave_orden` no le saca mes ni día, y la
            # fila cae en el montón de «sin fecha reconocible» que se imprime AL FINAL.
            # El huésped leía su cambio de cuarto después del día de salida.
            "fecha": a_iso(filas[siguiente]["arr_date"]),
            "de": filas[anterior]["room_no"],
            "a": filas[siguiente]["room_no"],
            "ficha": ficha_cambio,
        })

    # LA HORA QUE SOLO TRAE OTRA HABITACIÓN DEL GRUPO. Dos habitaciones ligadas: la nota de
    # la 9 dice «@9:00 AM» y la de la 27 no, y van en el mismo viaje. Sin esto, el papel de
    # la 27 salía sin hora mientras el de la 9 la traía. La regla —y sus límites— es la
    # de Transporte: ver traslados.completar_hora_del_grupo.
    import traslados as _tras
    r, ultima = dict(r), dict(ultima)
    _tras.completar_hora_del_grupo(conn, [r], True)
    _tras.completar_hora_del_grupo(conn, [ultima], False)

    return {
        "nombre_bienvenida": nombre_bienvenida(r["nombre_principal"], huespedes),
        # LA LLEGADA ES DE LA PRIMERA Y LA SALIDA DE LA ÚLTIMA. Es lo que convierte dos
        # medios documentos en uno: sin esto el papel cerraba el día del cambio.
        "arr_date_iso": a_iso(r["arr_date"]), "dep_date_iso": a_iso(ultima["dep_date"]),
        "punto_entrada": r["punto_entrada"], "punto_salida": ultima["punto_salida"],
        "vuelo_entrada": r.get("vuelo_entrada"), "hora_vuelo_entrada": r.get("hora_vuelo_entrada"),
        "vuelo_salida": ultima.get("vuelo_salida"),
        "hora_vuelo_salida": ultima.get("hora_vuelo_salida"),
        "tours": tours,
        "spa": spa,
        "traslados_extra": traslados,
        "cambios_de_habitacion": cambios,
    }


def construir_itinerario(datos):
    """Devuelve las filas del itinerario como lista de diccionarios editables,
    junto con los avisos de lo que quedó incompleto."""
    filas, avisos = [], []
    for fecha, info in construir_filas(datos):
        filas.append({
            "dia": fecha,
            "actividad": info["nombre"],
            "duracion": info.get("duracion", ""),
            "horario": info["horario"],
            "detalles": info.get("detalles", ""),
            "revisar": bool(info.get("requiere_revision")),
        })
        if info.get("requiere_revision"):
            avisos.append(f"{fecha} · {info['nombre'].replace(chr(10),' ')}: falta completar el horario")

    if not datos.get("punto_entrada"):
        avisos.append("No se sabe si la llegada es por Sierpe o Drake")
    if not datos.get("punto_salida"):
        avisos.append("No se sabe si la salida es por Sierpe o Drake")
    if (datos.get("punto_entrada") or "").lower() == "drake" and not datos.get("vuelo_entrada"):
        avisos.append("Falta el número de vuelo de llegada")
    if (datos.get("punto_salida") or "").lower() == "drake" and not datos.get("vuelo_salida"):
        avisos.append("Falta el número de vuelo de salida")
    if not datos.get("tours"):
        avisos.append("La reserva no tiene tours registrados")

    return filas, avisos


def generar_pdf_de_filas(nombre_bienvenida_txt, filas, idioma="en"):
    """Genera el PDF a partir de las filas ya armadas (incluyendo ediciones manuales)."""
    datos = {"nombre_bienvenida": nombre_bienvenida_txt, "_filas_listas": filas}
    return generar_pdf(datos, idioma)


# ---------------------------------------------------------------------------
# Detección de cambios en la reserva posteriores a una edición manual
# ---------------------------------------------------------------------------

_MES_NUM = {m: i + 1 for i, m in enumerate(MESES_EN)}


def _tramo(fila):
    """La llegada abre su día y la salida lo cierra, digan lo que digan las horas.

    Hace falta porque el día de llegada puede traer una actividad más temprana que el
    bote —medido en la base del lodge: una reserva con el snorkel de las 7:15 a.m. el
    mismo día que el bote de Sierpe de las 11:30—, y ordenando solo por hora el
    documento abriría con el tour, como si el huésped lo hiciera antes de llegar. El día
    de salida es lo mismo al revés: el pajareo de las 6 se hace ANTES de irse, aunque el
    equipaje se recoja a las 5:45.
    """
    nombre = " ".join((fila.get("actividad") or "").split()).lower()
    if nombre.startswith("arrival day"):
        return 0
    if nombre.startswith("departure day"):
        return 2
    return 1


def _sin_fecha(fila):
    """Una fila que recepción escribió sin día reconocible. Van al final, como siempre."""
    return _clave_orden(fila)[:2] == (0, 0)


def _clave_orden(fila):
    """Ordena por fecha —aunque el día venga como 'August 14'— y, dentro del día, por
    hora: de la más temprana a la más tarde.

    La hora se agregó porque el lodge lo pidió y porque el documento se lee como la
    agenda del día: un pajareo de las 6 de la mañana impreso debajo de la caminata
    nocturna del mismo día se lee como si fuera al día siguiente. Medido en la base del
    lodge: de 270 itinerarios guardados, 15 tienen dos actividades el mismo día y 3
    estaban en desorden.
    """
    texto = (fila.get("dia") or "").strip()
    partes = texto.replace(",", " ").split()
    mes = dia = 0
    for p in partes:
        if p in _MES_NUM:
            mes = _MES_NUM[p]
        elif p.isdigit():
            dia = int(p)
    return (mes, dia, _tramo(fila), _minuto_de_inicio(fila.get("horario")))


def _ordenar(filas):
    """Las filas de un itinerario en el orden en que pasan las cosas.

    EL AÑO NO ESTÁ ESCRITO EN LAS FILAS. Dicen «December 29» y «January 01», porque así
    es como se imprime el día en el documento del huésped. Ordenando por (mes, día) a
    secas, enero va antes que diciembre y el itinerario de quien pasa aquí el Fin de Año
    sale al revés: primero el día de salida y después el de llegada. Medido en la base
    del lodge: 20 reservas de esta temporada cruzan el 31 de diciembre.

    Como una estadía dura días y no medio año, basta con mirar qué meses hay en la
    lista: si aparecen a la vez uno de fin de año y uno de principio, los de principio
    son del año siguiente.
    """
    meses = {_clave_orden(f)[0] for f in filas}
    cruza_el_ano = any(m >= 10 for m in meses) and any(1 <= m <= 3 for m in meses)

    def clave(fila):
        mes, dia, tramo, hora = _clave_orden(fila)
        return (mes + 12 if cruza_el_ano and 1 <= mes <= 3 else mes, dia, tramo, hora)

    return sorted(filas, key=clave)


def _identidad(fila):
    """Identifica una fila para comparar. Ignora lo que recepción le agregó al nombre.

    AQUÍ ESTABA EL DUPLICADO, y es el error de siempre en este módulo: la misma regla
    escrita dos veces diciendo cosas distintas. Ya existía `_normalizar_actividad` —que
    corta el texto agregado a mano: «Claro del Bosque — con Andrey» → «claro del
    bosque»— y `reconciliar_itinerario` la usaba. Esta función comparaba el TEXTO CRUDO.

    La consecuencia, que es exactamente lo que pasa a diario: recepción le agrega el
    nombre del guía a una fila; en la siguiente sincronización el sistema reconstruye esa
    fila con el nombre pelado, `detectar_faltantes` no la reconoce como la misma y la
    agrega. El huésped recibe el itinerario con el tour dos veces. Y pasa UNA VEZ POR
    CADA FILA QUE ALGUIEN HAYA EDITADO — por eso en una reserva se duplican «muchas
    cosas» y no una sola.

    LA HORA NO ENTRA en la identidad, a propósito: una fila editada a mano puede llevar
    la hora escrita y la reconstruida no, y entonces volverían a ser dos.
    """
    dia = (fila.get("dia") or "").strip().lower()
    return f"{dia}|{_normalizar_actividad(fila.get('actividad'))}"


def quitar_duplicadas(filas):
    """Junta las filas que son la misma actividad el mismo día. Devuelve (filas, cuántas).

    LIMPIA LO QUE YA SE DUPLICÓ. Arreglar `_identidad` evita duplicados nuevos, pero el
    itinerario se guarda una vez y después se lee de la base —el PDF, la página del QR y
    la pantalla salen todos de ahí—, así que los que ya están duplicados lo seguirían
    estando hasta que alguien los rehiciera a mano. Y rehacerlos a mano borra lo que
    recepción escribió.

    SE CONSERVA LA FILA MÁS COMPLETA, que es la editada: entre «Claro del Bosque» y
    «Claro del Bosque — con Andrey», el nombre del guía es justamente lo que alguien se
    tomó el trabajo de escribir. Y lo que a esa fila le falte —la hora, los detalles— se
    rellena con lo que traiga la otra, en vez de perderse.

    NO SE JUNTAN LAS QUE PUEDEN SER DOS COSAS DE VERDAD. Si las dos traen hora y son
    horas distintas, son dos actividades: un bote a las 6:25 y otro a las 14:00 el mismo
    día es lo normal aquí. Juntarlas le borraría un viaje al huésped, que es peor que
    dejarle una línea repetida.
    """
    grupos, orden = {}, []
    for f in filas or []:
        clave = _identidad(f)
        if clave not in grupos:
            grupos[clave] = []
            orden.append(clave)
        grupos[clave].append(f)

    salida, quitadas = [], 0
    for clave in orden:
        grupo = grupos[clave]
        if len(grupo) == 1:
            salida.append(grupo[0])
            continue
        # Las que traen hora, y si son horas DISTINTAS no se juntan.
        horas = {_texto_plano(f.get("horario")) for f in grupo
                 if _texto_plano(f.get("horario"))}
        if len(horas) > 1:
            salida.extend(grupo)
            continue
        # La más completa manda, y lo que le falte se rellena con lo de las demás.
        mejor = max(grupo, key=lambda f: len(_texto_plano(f.get("actividad"))))
        junta = dict(mejor)
        for f in grupo:
            for campo in ("horario", "duracion", "detalles"):
                if not _texto_plano(junta.get(campo)) and _texto_plano(f.get(campo)):
                    junta[campo] = f[campo]
            # Si alguna pedía revisión, la junta también: se avisa de más y no de menos.
            if f.get("revisar"):
                junta["revisar"] = True
        salida.append(junta)
        quitadas += len(grupo) - 1
    return salida, quitadas


def _texto_plano(valor):
    return " ".join(str(valor or "").split())


def detectar_faltantes(filas_guardadas, filas_actuales):
    """Devuelve las filas que la reserva tiene hoy y no están en el itinerario guardado.
    Sirve para avisar a recepción cuando el PDF trae un tour nuevo después de que ya
    editó el itinerario a mano."""
    existentes = {_identidad(f) for f in filas_guardadas}
    return [f for f in filas_actuales if _identidad(f) not in existentes]


def ordenar_filas(filas):
    """Las filas de un itinerario en el orden en que se imprimen: por fecha, con la
    llegada abriendo su día y la salida cerrándolo, y por hora dentro del día.

    LAS QUE NO TRAEN UN DÍA RECONOCIBLE VAN AL FINAL, no al principio —que es donde las
    dejaría ordenar por (mes, día) con el día en cero—. Una fila que recepción escribió
    con otro formato, «Dec 9» en vez de «December 09», no se puede colocar; al final
    estorba menos que partiendo el documento en dos.

    ES LA MISMA REGLA PARA TODOS LOS CAMINOS: el tour que aparece en el PDF después de
    editar, el extra que recepción jala del catálogo y cualquier guardado a mano. Escrita
    una sola vez a propósito — en este mismo módulo ya pasó lo contrario (ver
    `_identidad`) y las dos copias terminaron diciendo cosas distintas.
    """
    con_fecha = [f for f in filas if not _sin_fecha(f)]
    sin_fecha = [f for f in filas if _sin_fecha(f)]
    return _ordenar(con_fecha) + sin_fecha


def incorporar_faltantes(filas_guardadas, faltantes):
    """Agrega las filas nuevas al itinerario editado, en su lugar por fecha, sin
    tocar nada de lo que recepción ya había ajustado."""
    return ordenar_filas(list(filas_guardadas) + list(faltantes))


def _fecha_en_idioma(texto_dia, idioma):
    """Convierte 'August 05' (como se guarda) al formato del idioma elegido.
    Si recepción escribió algo distinto a mano, se deja tal cual."""
    if idioma == "en" or not texto_dia:
        return texto_dia
    import traducciones as tr
    partes = texto_dia.replace(",", " ").split()
    mes = dia = None
    for p in partes:
        if p in MESES_EN:
            mes = MESES_EN.index(p) + 1
        elif p.isdigit():
            dia = int(p)
    if not mes or not dia:
        return texto_dia
    nombre_mes = tr.MESES.get(idioma, tr.MESES["en"])[mes - 1]
    return tr.FORMATO_FECHA.get(idioma, tr.FORMATO_FECHA["en"]).format(dia=dia, mes=nombre_mes)


# ---------------------------------------------------------------------------
# Reconciliación del itinerario cuando la reserva cambia de fechas
# ---------------------------------------------------------------------------

def _normalizar_actividad(texto):
    """Deja el nombre de la actividad comparable, ignorando el texto que recepción
    haya agregado (ej. 'Scuba Diving — SALIDA ESPECIAL' -> 'scuba diving')."""
    t = " ".join((texto or "").split()).lower()
    for corte in ("—", " - ", "(", "·"):
        if corte in t:
            t = t.split(corte)[0].strip()
    return t


def reconciliar_itinerario(filas_guardadas, filas_nuevas):
    """Ajusta un itinerario editado a mano cuando la reserva cambió de fechas.

    El problema que resuelve: si recepción editó el itinerario y después el PDF trae
    la estadía corrida (o el tour movido), las filas guardadas quedaban con la fecha
    vieja y el huésped recibía datos incorrectos. Antes se avisaba tratándolas como
    "faltantes", lo que al incorporarlas producía filas duplicadas.

    Ahora cada fila guardada se empareja con su equivalente en los datos nuevos por
    el nombre de la actividad, y solo se le actualiza la fecha: se conserva todo el
    texto que recepción haya escrito.

    Devuelve (filas_resultantes, movidas, faltantes).
    """
    # Se agrupan las filas nuevas por actividad, en orden de fecha
    pendientes = {}
    for f in filas_nuevas:
        pendientes.setdefault(_normalizar_actividad(f.get("actividad")), []).append(f)
    for clave_act, lista in pendientes.items():
        pendientes[clave_act] = _ordenar(lista)

    resultado, movidas = [], []
    for guardada in _ordenar(filas_guardadas):
        clave = _normalizar_actividad(guardada.get("actividad"))
        candidatas = pendientes.get(clave)
        nueva = candidatas.pop(0) if candidatas else None
        if nueva and nueva.get("dia") != guardada.get("dia"):
            movidas.append({
                "actividad": " ".join((guardada.get("actividad") or "").split()),
                "de": guardada.get("dia"), "a": nueva.get("dia"),
            })
            guardada = {**guardada, "dia": nueva.get("dia")}
        resultado.append(guardada)

    # Lo que quedó sin emparejar en los datos nuevos es realmente nuevo
    faltantes = [f for lista in pendientes.values() for f in lista]
    resultado = incorporar_faltantes(resultado, [])   # reordena por fecha
    return resultado, movidas, faltantes


# ---------------------------------------------------------------------------
# Un itinerario editado a mano que SIGUE a la reserva
# ---------------------------------------------------------------------------
#
# LO REPORTÓ EL LODGE (2027-01-02, hab. 27): «aparece el Treenet arriba y no en el
# itinerario ni en la previsualización». El tour estaba en la reserva; el documento del
# huésped no lo decía. Y el 1 de enero decía dos veces la pesca: «Private Sportfishing
# Tour» y «Sportfishing Tour».
#
# Era la misma causa las dos veces. Un itinerario editado a mano se congelaba: cada
# cambio de tour le AGREGABA la fila nueva y no le quitaba la vieja —pasar la pesca a
# privada deja las dos—, o solo ponía un aviso —mover el Treenet de día, si la fila no
# aparecía con el nombre exacto—. Y el sistema no podía hacer más porque no sabía qué
# filas había escrito él y cuáles recepción.
#
# Ahora lo sabe: el itinerario guarda también LO QUE EL SISTEMA GENERÓ la última vez (la
# «base»). Lo que cambió entre esa base y lo que sale hoy es lo único que se aplica, y se
# aplica campo por campo: si recepción le cambió la hora a una fila, la hora se queda
# aunque el tour se mueva de día. Es la mezcla de tres vías de toda la vida, la misma
# que hace git con un archivo que tocaron dos personas.

CAMPOS_DE_FILA = ("dia", "actividad", "horario", "duracion", "detalles")


def _sin_private(texto):
    t = _normalizar_actividad(texto)
    return t[len("private "):] if t.startswith("private ") else t


def _por_identidad(filas):
    grupos = {}
    for f in filas or []:
        grupos.setdefault(_identidad(f), []).append(f)
    return grupos


def _mezclar_fila(guardada, antes, despues):
    """La fila de recepción con lo que el sistema cambió y ella no tocó.

    Cada campo que recepción dejó como lo escribió el sistema toma el valor nuevo; el
    que ella cambió se queda como lo dejó. El nombre tiene una regla más: si recepción
    le AGREGÓ texto al final («Tree Net Experience — con Andrey»), se cambia el nombre y
    se conserva lo agregado.
    """
    junta = dict(guardada)
    for campo in CAMPOS_DE_FILA:
        mio, era, es = (_texto_plano(guardada.get(campo)), _texto_plano(antes.get(campo)),
                        _texto_plano(despues.get(campo)))
        if mio == era:
            junta[campo] = despues.get(campo)
        elif campo == "actividad" and era and mio.startswith(era) and era != es:
            junta[campo] = _texto_plano(despues.get(campo)) + mio[len(era):]
    for k, v in despues.items():
        if k not in junta:
            junta[k] = v
    return junta


def _intacta(guardada, antes):
    return all(_texto_plano(guardada.get(c)) == _texto_plano(antes.get(c))
               for c in CAMPOS_DE_FILA)


def aplicar_cambios(guardadas, base, actuales):
    """Aplica a un itinerario editado lo que cambió en la reserva desde `base`.

    Devuelve (filas, informe). El informe dice lo que no se pudo hacer solo:
      'conservadas': filas que ya no corresponden a nada de la reserva pero que
                     recepción había modificado — no se borran; se avisa.

    LO QUE RECEPCIÓN BORRÓ NO VUELVE. Si quitó la caminata nocturna porque el huésped no
    va, la caminata sigue en la base y sigue en lo de hoy: no cambió nada, así que no se
    toca. Solo entra lo que de verdad es nuevo desde la última vez.

    LO QUE SE BORRA SOLO ES LO QUE EL SISTEMA ESCRIBIÓ Y NADIE TOCÓ. Una fila que ya no
    corresponde a ningún tour se quita si es idéntica a como la generó el sistema; si
    recepción le cambió algo, se conserva y se avisa. Es la regla de siempre de este
    módulo —no se borra texto de una persona—, ahora aplicada con la información para
    saber de quién es cada fila.
    """
    base_ids = {_identidad(b) for b in base or []}
    act_ids = {_identidad(a) for a in actuales or []}
    quitadas = [b for b in base or [] if _identidad(b) not in act_ids]
    nuevas = [a for a in actuales or [] if _identidad(a) not in base_ids]

    # CADA QUITADA SE EMPAREJA CON SU NUEVA, si la tiene: es la misma actividad que
    # cambió. Primero por nombre (un tour movido de día), después el mismo tour en la
    # otra modalidad el mismo día (la pesca que pasó a privada).
    #
    # UN TOUR CAMBIADO POR OTRO NO SE EMPAREJA: la hora que recepción le escribió al
    # pajareo no es la de la pesca que lo reemplaza. Ese sale y el otro entra.
    pareja = {}
    libres = list(nuevas)

    def emparejar(mismo):
        for q in quitadas:
            if id(q) in pareja:
                continue
            for n in libres:
                if mismo(q, n):
                    pareja[id(q)] = n
                    libres.remove(n)
                    break

    emparejar(lambda q, n: _normalizar_actividad(q.get("actividad"))
              == _normalizar_actividad(n.get("actividad")))
    emparejar(lambda q, n: (q.get("dia") or "").strip().lower()
              == (n.get("dia") or "").strip().lower()
              and _sin_private(q.get("actividad")) == _sin_private(n.get("actividad")))

    # Lo que sigue igual en la reserva pero cambió de texto (la hora del catálogo, el
    # guía externo del Sirena): también se mezcla campo por campo.
    cambio_de = {}
    base_g, act_g = _por_identidad(base), _por_identidad(actuales)
    for clave, antes in base_g.items():
        despues = act_g.get(clave)
        if despues:
            for a, d in zip(antes, despues):
                if any(_texto_plano(a.get(c)) != _texto_plano(d.get(c)) for c in CAMPOS_DE_FILA):
                    cambio_de.setdefault(clave, []).append((a, d))
    quitadas_g = _por_identidad(quitadas)

    salida, conservadas = [], []
    for g in guardadas or []:
        clave = _identidad(g)
        if quitadas_g.get(clave):
            q = quitadas_g[clave][0]
            n = pareja.get(id(q))
            if n is not None:
                salida.append(_mezclar_fila(g, q, n))
            elif _intacta(g, q):
                continue                      # la escribió el sistema y ya no va
            else:
                salida.append(g)
                conservadas.append(g)
            continue
        if cambio_de.get(clave):
            a, d = cambio_de[clave][0]
            salida.append(_mezclar_fila(g, a, d))
            continue
        salida.append(g)

    # Lo nuevo de verdad. Si recepción ya lo había escrito, no se repite.
    puestas = {_identidad(f) for f in salida}
    for n in libres:
        if _identidad(n) not in puestas:
            salida.append(n)
            puestas.add(_identidad(n))

    salida, _ = quitar_duplicadas(salida)
    return ordenar_filas(salida), {"conservadas": conservadas}


def poner_al_dia_sin_base(guardadas, actuales):
    """Lo mismo para un itinerario editado ANTES de que existiera la base.

    Sin base no se sabe qué borró recepción a propósito, así que lo que falta se AGREGA
    —es lo que hace el botón «incorporar», y se avisa para que lo revise—. Y se quitan
    las dos clases de fila que seguro sobran, que son justo las de la hab. 27:

      · la misma actividad dos veces el mismo día (ver quitar_duplicadas);
      · la gemela de otra modalidad: «Sportfishing Tour» al lado de «Private
        Sportfishing Tour» cuando la reserva solo tiene una de las dos.

    Los días se ajustan como en cada importación (ver reconciliar_itinerario).

    Devuelve (filas, agregadas, quitadas).
    """
    ajustadas, _movidas, faltantes = reconciliar_itinerario(guardadas or [], actuales or [])
    act_ids = {_identidad(a) for a in actuales or []}
    # Los nombres que la reserva tiene hoy, por día.
    del_dia = {}
    for a in actuales or []:
        del_dia.setdefault((a.get("dia") or "").strip().lower(), set()).add(
            _normalizar_actividad(a.get("actividad")))
    quitadas, quedan = [], []
    for f in ajustadas:
        if _identidad(f) not in act_ids:
            nombre = _normalizar_actividad(f.get("actividad"))
            gemela = _sin_private(nombre) if nombre.startswith("private ") else "private " + nombre
            if gemela in del_dia.get((f.get("dia") or "").strip().lower(), set()):
                quitadas.append(f)
                continue
        quedan.append(f)
    puestas = {_identidad(f) for f in quedan}
    agregadas = [f for f in faltantes if _identidad(f) not in puestas]
    filas, _ = quitar_duplicadas(quedan + agregadas)
    return ordenar_filas(filas), agregadas, quitadas


# ---------------------------------------------------------------------------
# La hora que recepción escribió en el itinerario
# ---------------------------------------------------------------------------

def hora_escrita_del_tour(filas, tour_codigo, fecha_iso):
    """La hora que el itinerario del huésped dice para ese tour ese día, en «HH:MM».

    POR QUÉ HACE FALTA. Hay tours cuya hora NO puede estar en el catálogo porque cambia
    cada día: el Claro del Bosque, la clase de cocina, el spa. El catálogo los trae con
    la hora en blanco a propósito —está escrito en init_db— y recepción la acuerda con
    cada huésped y la escribe en SU itinerario.

    Hasta ahora nadie más miraba ahí. La línea del día dejaba esas salidas fuera del
    dibujo, en el renglón de «Sin hora», pidiendo «ponele horario en Catálogo» — que es
    justo lo que no hay que hacer: una hora en el catálogo se la pondría a TODOS los
    Claros de todos los días. Lo reportó el lodge: «Claro no aparece en el dashboard y
    tira ese mensaje, pero sí está la hora en el itinerario».

    La hora sale del MISMO texto que lee el huésped —«Be at the guide house at 3:00
    p.m.»— con el mismo lector que ordena el itinerario por hora, así que la línea del
    día y el documento del huésped no pueden decir horas distintas.

    Devuelve None si no hay fila para ese día, si no se reconoce el tour o si la casilla
    todavía dice «___»: eso es no saber la hora, y no se inventa.
    """
    if not filas or not tour_codigo or not fecha_iso:
        return None
    try:
        dia = _fecha_larga(fecha_iso).strip().lower()
    except Exception:
        return None
    nombre = _normalizar_actividad(cat.texto_tour(tour_codigo)["nombre"])
    if not nombre:
        return None
    for f in filas:
        if (f.get("dia") or "").strip().lower() != dia:
            continue
        act = _normalizar_actividad(f.get("actividad"))
        # El mismo emparejamiento flexible que usa el movimiento de un tour de fecha:
        # recepción le agrega texto al nombre («Claro del Bosque — con Andrey») y sigue
        # siendo el mismo tour.
        if not (act == nombre or nombre in act or act.startswith(nombre[:14])):
            continue
        minutos = _horas.primera_en(f.get("horario"))
        if minutos is not None:
            return _horas.hhmm(minutos)
    return None


def completar_horas(conn, filas, conf_nos=None):
    """A las salidas SIN hora de catálogo les pone la que recepción escribió a mano.

    SE HACE EN UNA SOLA FUNCIÓN y se llama desde las CUATRO cosas que miran la hora de
    una salida —la línea del día, la agenda, el resumen y el detector de choques de
    guía—, porque si cada una lo resolviera por su lado la misma salida saldría a las 3
    en una y «sin hora» en otra. Es exactamente lo que ya pasó dos veces en este sistema:
    una regla arreglada en una función y rota donde otra pantalla arma su propio SQL.

    `filas` son los tours, cada uno con 'tour_codigo', 'fecha' y 'horario_inicio'.
    `conf_nos` dice de qué reservas es cada fila (por omisión, su 'conf_no'): en el
    resumen una salida junta varias habitaciones y la hora puede estar escrita en el
    itinerario de cualquiera de ellas.

    Solo RELLENA el hueco: una hora de catálogo nunca se pisa. A lo que completa le deja
    la marca 'hora_del_itinerario', para que la pantalla pueda decir de dónde salió.

    Devuelve cuántas completó.
    """
    import json as _json
    sacar = conf_nos or (lambda f: [f.get("conf_no")])
    pendientes = [f for f in filas if not str(f.get("horario_inicio") or "").strip()]
    if not pendientes:
        return 0

    # El itinerario de cada reserva implicada, de una vez. Son pocas: medido en la base
    # del lodge, 6 salidas sin hora de catálogo en toda la temporada.
    quienes = sorted({str(c) for f in pendientes for c in sacar(f) if c})
    guardados = {}
    for i in range(0, len(quienes), 400):
        lote = quienes[i:i + 400]
        marcas = ",".join("?" * len(lote))
        try:
            filas_db = conn.execute(
                f"SELECT conf_no, filas_json FROM itinerario WHERE conf_no IN ({marcas})",
                lote).fetchall()
        except Exception:
            return 0      # una base sin la tabla no puede dejar sin agenda a nadie
        for r in filas_db:
            d = dict(r)
            try:
                guardados[d["conf_no"]] = _json.loads(d["filas_json"])
            except (TypeError, ValueError):
                pass

    puestas = 0
    for f in pendientes:
        for conf in sacar(f):
            hora = hora_escrita_del_tour(guardados.get(str(conf)),
                                         f.get("tour_codigo"), f.get("fecha"))
            if hora:
                f["horario_inicio"] = hora
                f["hora_del_itinerario"] = True
                puestas += 1
                break
    return puestas
