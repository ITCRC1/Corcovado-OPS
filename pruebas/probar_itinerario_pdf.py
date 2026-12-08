"""El PDF del huesped no pierde actividades, tenga las que tenga.

POR QUE ESTA SUITE. El lodge lo reporto con la reserva de la habitacion 22: «como
incluye varias actividades sale cortado». Y era literal. La tabla del itinerario se
dibujaba de una sola pieza desde arriba de la tarjeta, midiera lo que midiera. Con
catorce filas ya tapaba el lema del pie; con dieciocho se salia 137 puntos por debajo
del papel.

LO QUE NO SE VE NO ES QUE QUEDE APRETADO: NO ESTA. El archivo se descarga igual, con el
mismo nombre y sin un solo error, y adentro faltan los ultimos dias del huesped — la
salida incluida, que es la fila que dice a que hora lo recogen para irse. Nadie en
recepcion tiene por que abrir el PDF y contar las filas, asi que esto puede vivir meses.
Vivio.

Lo que esta suite fija:

  · QUE NINGUNA ACTIVIDAD SE PIERDA, con cinco o con ciento veinte. Se lee el texto del
    PDF generado —con pdfplumber, que ya es dependencia del sistema— y se busca cada
    actividad. No se mide por dentro: se mide lo que el huesped puede leer.
  · QUE NADA BAJE DEL PIE DE LA TARJETA. Que las filas existan en alguna hoja no alcanza
    si la ultima tapa el lema o se va del papel.
  · QUE CADA HOJA SEA LA MISMA HOJA. Mismo fondo, nombre del huesped y encabezado de
    columnas: si dos hojas se separan en recepcion, cada una se sabe de quien es y que
    columna es cual.
  · QUE EL DOCUMENTO TERMINE. Partir una tabla es un bucle, y un bucle que no avanza
    deja al lodge sin documento y con el servidor colgado. Se comprueba con un caso que
    de verdad no se puede partir.
"""
import io
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402

import itinerario as itin                        # noqa: E402

# DONDE EMPIEZA EL LEMA DEL PIE, en coordenadas de pdfplumber, que miden desde ARRIBA de
# la hoja. Nada de la tabla puede llegar hasta aqui.
#
# ESTE NUMERO ESTA MEDIDO DEL DISEÑO Y NO SE LEE DE `itinerario.TABLA_Y_PIE`, a proposito.
# Leyendo la constante, la prueba compara el error consigo mismo: bajando el pie a cero
# —o sea dejando que la tabla llegue al borde del papel— los dos lados bajan juntos y la
# prueba pasa igual. Lo comprobe deshaciendo el cambio a mano: no lo cachaba nadie.
#
# De donde sale: en la version traducida, el generador tapa el lema impreso con un
# rectangulo blanco que va de 642 a 690 contando desde arriba. 642 es donde empieza esa
# franja, asi que es hasta donde puede llegar la tabla.
PIE = 642

NOMBRE = "Mark & Honi"


def _actividades(n, detalle="Meeting point: main lobby. Bring sunscreen and water."):
    """n actividades repartidas de a dos por dia, con llegada y salida como en el real."""
    filas = [{"dia": "December 04", "actividad": "Arrival by boat from Sierpe",
              "duracion": "", "horario": "11:30 a.m.",
              "detalles": "Transfer from Sierpe dock."}]
    for i in range(n):
        filas.append({"dia": f"December {5 + i // 2:02d}",
                      "actividad": f"Actividad numero {i:02d}",
                      "duracion": "3 hours", "horario": "8:00 a.m.",
                      "detalles": detalle})
    filas.append({"dia": "December 30", "actividad": "Departure by boat to Sierpe",
                  "duracion": "", "horario": "8:00 a.m.",
                  "detalles": "Luggage pick-up at 7:30 a.m."})
    return filas


# De donde a donde va la columna «Activity» en la hoja. Leer SOLO esa franja es lo que
# hace fiable buscar el nombre de una actividad: `extract_text()` de la hoja entera va
# renglon por renglon de lado a lado, asi que un nombre que ocupa dos renglones sale con
# el horario y los detalles metidos en medio —«Arrival by boat from 11:30 a.m. Transfer
# from Sierpe dock. Sierpe»— y buscarlo entero no lo encuentra nunca.
COL_ACTIVIDAD = (TABLA_X_ACT := itin.TABLA_X + itin.TABLA_ANCHO_COLS[0],
                 TABLA_X_ACT + itin.TABLA_ANCHO_COLS[1])


def _leer(crudo):
    """El texto y el borde mas bajo de cada hoja, leidos del PDF ya hecho.

    Se abre el archivo de verdad en vez de mirar por dentro del generador: lo que
    importa es lo que queda escrito en el papel, no lo que el codigo creia dibujar.
    """
    import pdfplumber
    hojas = []
    with pdfplumber.open(io.BytesIO(crudo)) as pdf:
        for pagina in pdf.pages:
            letras = pagina.chars
            franja = pagina.crop((COL_ACTIVIDAD[0], 0, COL_ACTIVIDAD[1], pagina.height))
            hojas.append({
                "texto": pagina.extract_text() or "",
                "actividades": franja.extract_text() or "",
                # EL BORDE DE ABAJO DE LA TABLA, que son las rayas de la cuadricula.
                # Se miran las rayas y no las letras porque en los idiomas traducidos el
                # lema del pie tambien es texto —y esta mas abajo que la tabla a
                # proposito—, asi que midiendo letras toda hoja en español daria «se
                # sale» sin salirse nada.
                "fondo_tabla": max((l["bottom"] for l in pagina.lines), default=0),
                "mas_abajo": max((ch["bottom"] for ch in letras), default=0),
                "alto": pagina.height,
            })
    return hojas


def _pdf(filas, idioma="en"):
    return _leer(itin.generar_pdf_de_filas(NOMBRE, filas, idioma).getvalue())


def _todo_el_texto(hojas):
    """Todo el texto de un tiron y con los espacios normalizados.

    HACE FALTA NORMALIZAR: dentro de una casilla el texto se parte en renglones, asi que
    un nombre de dos palabras sale en dos lineas. Buscandolo tal cual no aparece nunca,
    y la prueba diria que falta algo que SI esta.
    """
    return " ".join("\n".join(h["texto"] for h in hojas).split())


def _nombres_de_actividad(hojas):
    """Solo la columna «Activity», de todas las hojas, en una sola linea."""
    return " ".join("\n".join(h["actividades"] for h in hojas).split())


def _faltan(filas, hojas):
    """Las actividades de `filas` que NO quedaron escritas en ninguna hoja."""
    escrito = _nombres_de_actividad(hojas)
    return [f["actividad"] for f in filas
            if f["actividad"] and " ".join(f["actividad"].split()) not in escrito]


# ---------------------------------------------------------------------------

def ninguna_actividad_se_queda_fuera_del_pdf(c):
    """LA PRUEBA DEL FALLO. Con dieciocho filas se perdian las cuatro ultimas, la salida
    del huesped entre ellas, y el archivo se descargaba igual."""
    for n in (3, 12, 16, 28, 60):
        filas = _actividades(n)
        hojas = _pdf(filas)
        c.igual(_faltan(filas, hojas), [],
                f"con {len(filas)} filas no falta ninguna actividad")
        c.cierto("Departure by boat to Sierpe" in _nombres_de_actividad(hojas),
                 f"con {len(filas)} filas, la salida del huesped sigue en el documento")


def nada_baja_del_pie_de_la_tarjeta(c):
    """Que las filas esten en alguna hoja no alcanza: la ultima no puede tapar el lema
    del pie ni salirse del papel."""
    for n in (12, 13, 16, 40):
        for idioma in ("en", "es"):
            hojas = _pdf(_actividades(n), idioma)
            # La ultima hoja es la de horarios del lodge, que tiene su propio diseño.
            for i, hoja in enumerate(hojas[:-1], 1):
                c.cierto(hoja["fondo_tabla"] <= PIE,
                         f"[{idioma}] con {n + 2} filas, la tabla de la hoja {i} no "
                         f"llega al lema del pie (termina en "
                         f"{hoja['fondo_tabla']:.0f}, el lema empieza en {PIE})")
                c.cierto(hoja["mas_abajo"] <= hoja["alto"],
                         f"[{idioma}] con {n + 2} filas, la hoja {i} no se sale del papel")


def cada_hoja_del_itinerario_es_la_misma_hoja(c):
    """Mismo papel, mismo nombre y mismas columnas. Dos hojas se separan en recepcion:
    cada una tiene que saberse de quien es y que columna es cual."""
    hojas = _pdf(_actividades(28))
    c.cierto(len(hojas) >= 3, "con treinta filas hace falta mas de una hoja")
    for i, hoja in enumerate(hojas[:-1], 1):
        c.cierto(NOMBRE in hoja["texto"],
                 f"la hoja {i} lleva el nombre del huesped")
        for columna in ("Day", "Activity", "Schedule", "Details"):
            c.cierto(columna in hoja["texto"],
                     f"la hoja {i} repite el encabezado «{columna}»")


def la_hoja_de_horarios_va_al_final(c):
    """Las hojas de mas del itinerario se meten ANTES, no despues: los horarios del
    lodge cierran el documento con o sin actividades de mas."""
    for n in (2, 28):
        hojas = _pdf(_actividades(n))
        c.cierto("Breakfast" in hojas[-1]["texto"],
                 f"con {n + 2} filas, la ultima hoja es la de horarios")
        c.cierto("Actividad numero" not in " ".join(hojas[-1]["texto"].split()),
                 f"con {n + 2} filas, no quedan actividades despues de los horarios")


def el_idioma_viaja_a_todas_las_hojas(c):
    """El subtitulo y el lema traducidos se dibujan ENCIMA del fondo, que viene impreso
    en ingles. Si eso solo pasara en la primera hoja, la segunda saldria en ingles."""
    hojas = _pdf(_actividades(28), "es")
    c.cierto(len(hojas) >= 3, "con treinta filas hace falta mas de una hoja")
    for i, hoja in enumerate(hojas[:-1], 1):
        c.cierto("Bienvenidos" in hoja["texto"],
                 f"la hoja {i} saluda en español")
        c.cierto("Donde el lujo se encuentra" in hoja["texto"],
                 f"y la hoja {i} lleva el lema en español, no el impreso en ingles")
        c.cierto("Día" in hoja["texto"] and "Detalles" in hoja["texto"],
                 f"y el encabezado de la hoja {i} tambien")


def un_detalle_larguisimo_no_se_pierde(c):
    """EL CASO QUE NO SE PUEDE PARTIR POR UNA LINEA DE LA TABLA. Una fila es indivisible
    al dibujar: si recepcion pega un parrafo enorme a mano, esa fila sola no cabe en
    ninguna hoja. Se parte el texto en varias filas antes de armar la tabla.

    Reportlab trae una opcion para partir la fila por dentro y con esta tabla sale mal:
    el resto que devuelve mide MAS que lo que recibio —740 puntos entran y 971 salen— y
    desde ahi cada hoja se lleva un renglon. Por eso no se usa; ver itinerario.
    """
    marcas = [f"marca{i:03d}" for i in range(120)]
    enorme = " ".join(f"Texto de relleno {m} escrito a mano por recepcion." for m in marcas)
    filas = [{"dia": "December 04", "actividad": "Nota larga", "duracion": "",
              "horario": "8:00 a.m.", "detalles": enorme},
             {"dia": "December 05", "actividad": "Actividad numero 00", "duracion": "",
              "horario": "9:00 a.m.", "detalles": "Corta."}]
    hojas = _pdf(filas)
    todo = _todo_el_texto(hojas)

    perdidas = [m for m in marcas if m not in todo]
    c.igual(perdidas, [], "no se pierde ni un pedazo del texto largo")
    c.cierto("Actividad numero 00" in todo,
             "y la actividad que venia despues tampoco se pierde")
    for i, hoja in enumerate(hojas[:-1], 1):
        c.cierto(hoja["fondo_tabla"] <= PIE,
                 f"la hoja {i} del texto largo tampoco llega al lema del pie")


def el_documento_siempre_termina(c):
    """Repartir una tabla es un bucle. Si una vuelta no avanza, el bucle no termina: el
    huesped no recibe nada y el servidor se queda colgado. Con ciento veinte actividades
    el documento tiene que salir, y con un numero de hojas que tenga sentido."""
    filas = _actividades(120)
    hojas = _pdf(filas)
    c.cierto(8 <= len(hojas) <= 20,
             f"ciento veintidos filas salen en una cantidad razonable de hojas "
             f"(salieron {len(hojas)})")
    c.igual(_faltan(filas, hojas), [], "y no falta ninguna")


def el_pdf_que_se_descarga_es_el_que_sale_bien(c):
    """EL CAMINO COMPLETO, desde la direccion que aprieta recepcion. El generador puede
    estar bien y la descarga entregar otra cosa: lo que el lodge abre es esto."""
    # La base se deja limpia ANTES de importar main: al importarse crea las cuentas
    # iniciales, y resetear la base despues se las lleva por delante.
    comun.base_limpia().close()
    import main

    conn = comun.conexion()
    filas = _actividades(28)
    conn.execute(
        """INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, dep_date,
                                res_status, adl, chl)
           VALUES ('880022','22','Mark Smith','04-12-26','30-12-26','RESERVADO',2,0)""")
    conn.execute(
        """INSERT INTO itinerario (conf_no, nombre_bienvenida, filas_json, editado, idioma)
           VALUES ('880022', ?, ?, 1, 'en')""", (NOMBRE, json.dumps(filas)))
    conn.commit()
    conn.close()

    usuario = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
               "permisos_json": None}
    respuesta = main.descargar_itinerario("880022", user=usuario)
    c.igual(respuesta.media_type, "application/pdf", "la descarga entrega un PDF")

    hojas = _leer(respuesta.body)
    c.igual(_faltan(filas, hojas), [],
            "con todas las actividades de la reserva adentro")
    for i, hoja in enumerate(hojas[:-1], 1):
        c.cierto(hoja["fondo_tabla"] <= PIE,
                 f"y la tabla de la hoja {i} no llega al lema del pie")


PRUEBAS = [
    ninguna_actividad_se_queda_fuera_del_pdf,
    nada_baja_del_pie_de_la_tarjeta,
    cada_hoja_del_itinerario_es_la_misma_hoja,
    la_hoja_de_horarios_va_al_final,
    el_idioma_viaja_a_todas_las_hojas,
    un_detalle_larguisimo_no_se_pierde,
    el_documento_siempre_termina,
    el_pdf_que_se_descarga_es_el_que_sale_bien,
]


if __name__ == "__main__":
    sys.exit(comun.correr("itinerario en PDF", PRUEBAS))
