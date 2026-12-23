"""Fija la lectura del itinerario cuando recepción lo escribe en prosa, y la modalidad.

POR QUE ESTA SUITE. El lodge reportó que faltaban tours —«sirena privado»— y que había
nomenclaturas que el sistema no leía. Medido sobre las 376 reservas de la base real:

  · 71 líneas nombraban un tour con su fecha y NO producían ninguno. Ahí estaban
    «PRV-CID 26/11», «PRV-PNC 11/12», «PRIV-SIR 03/12», «25/11 PRIVADO SIRENA» y días
    enteros de itinerario escritos en una frase.
  · «22:PRV-MGS» —sin espacio tras los dos puntos— se perdía entero.
  · 'PRIV-' perdía el privado en los 19 tours del catálogo: el servicio entraba como
    compartido y salía en un bote con otra gente.
  · Los códigos de opera_paquetes (CEBT, SPS, SCI, TSP…) solo valían leyendo el paquete,
    no el texto.

Pasado por el camino real contra Opera: 357 -> 432 tours, 0 perdidos, 12 -> 22 privados.

LO QUE DE VERDAD VIGILA, que es lo contrario de lo que parece: que NO se invente nada.
Leer de más es peor que leer de menos — un tour que nadie pidió se lleva un guía, un
bote y una entrada del parque, y nadie lo descubre hasta ese día. Por eso la mitad de
esta suite son frases que NO tienen que producir tours.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402

import importer                                  # noqa: E402
import opera_paquetes as op                      # noqa: E402
import pdf_parser                                # noqa: E402


def _leer(texto):
    """{(tour, dia, mes): (privado, cortesia)} de lo que saca el lector de prosa."""
    return {(t["tour"], t["dia"], t["mes"]): (t["privado"], t["cortesia"])
            for t in pdf_parser.tours_en_prosa(texto)}


def _tours(texto):
    return sorted({t["tour"] for t in pdf_parser.tours_en_prosa(texto)})


def _itinerario(lineas):
    """Lo que el lector saca de una nota con su sección de Operación."""
    texto = "Operacion:\n" + "\n".join(lineas)
    return pdf_parser.leer_texto_de_reserva(texto).get("operacion") or []


# ---------------------------------------------------------------------------
# Lo que SÍ hay que leer — frases copiadas de la base real
# ---------------------------------------------------------------------------

def el_codigo_con_su_fecha_se_lee(c):
    """La forma más común de todas, y la que el lodge echó en falta."""
    casos = [
        ("PRV-CID 26/11", "BUCEO", 26, 11, True),
        ("PRV-PNC 11/12", "PNC", 11, 12, True),
        ("PRIV-SIR 03/12", "SIRENA", 3, 12, True),
        ("NW 9/11", "NW", 9, 11, False),
        ("MGS 05/12", "MANGLAR", 5, 12, False),
        ("C-EBT 07/11", "PAJAREO", 7, 11, False),
    ]
    for texto, tour, dia, mes, privado in casos:
        leido = _leer(texto)
        c.igual(list(leido), [(tour, dia, mes)], f"«{texto}» da {tour} el {dia}/{mes}")
        if leido:
            c.igual(leido[(tour, dia, mes)][0], privado,
                    f"«{texto}»: privado = {privado}")


def varios_tours_en_una_frase_van_cada_uno_a_su_dia(c):
    """Tantas fechas como tours: van en orden. Es como recepción escribe el itinerario
    completo en una línea."""
    leido = _leer("A solicitud del cliente PNC 17/12 - CIS 18/12")
    c.igual(leido.get(("PNC", 17, 12)), (False, False), "PNC al 17")
    c.igual(leido.get(("SNORKEL", 18, 12)), (False, False), "CIS al 18")

    # La fecha puede ir DELANTE del código, y mezclada con la otra forma.
    leido = _leer("AGENCIA SOLICITA 19/12 PNC + CIS 20/12")
    c.igual(leido.get(("PNC", 19, 12)), (False, False), "PNC al 19")
    c.igual(leido.get(("SNORKEL", 20, 12)), (False, False), "CIS al 20")

    # Cinco de una, con un privado en medio y el prefijo escrito sin guion.
    leido = _leer("A SOLICITUD DE LA CLIENTA: NW 13/12 - PRIV|CPLEBT 14/12 "
                  "+ PNC 15/12 + MGS 16/12 + SIR 17/12")
    c.igual(len(leido), 5, "los cinco tours de la frase")
    c.igual(leido.get(("PAJAREO", 14, 12)), (True, True),
            "PRIV|CPLEBT es privado Y cortesia, con el prefijo pegado al codigo")
    c.igual(leido.get(("SIRENA", 17, 12)), (False, False), "y el SIR del final")


def una_fecha_manda_sobre_todos_los_codigos_pegados(c):
    """«07/12: C-EBT + CLW» son dos tours el mismo día. El «|» separa los grupos."""
    leido = _leer("KATIANA SOLICITA - 07/12: C-EBT + CLW | 08/12: CIS | 09/12: HBR + NW")
    c.igual(sorted(leido), sorted([("PAJAREO", 7, 12), ("CLW", 7, 12),
                                   ("SNORKEL", 8, 12), ("CABALGATA", 9, 12),
                                   ("NW", 9, 12)]),
            "cada grupo va a su dia")


def el_dia_sin_mes_tambien_vale(c):
    """«CIS el 26», «PNC para el 18»: recepción escribe el día suelto, como en el
    itinerario. El mes lo deduce la estadía, igual que siempre."""
    # El C- de C-EBT es cortesia, y eso no se pierde por estar escrito en una frase.
    c.igual(_leer("Cliente solicita C-EBT el 09"), {("PAJAREO", 9, None): (False, True)},
            "«el 09», y el C- sigue siendo cortesia")
    c.igual(_leer("Cliente solicita PNC para el 18"), {("PNC", 18, None): (False, False)},
            "«para el 18»")
    leido = _leer("Cliente solicita PNC el 9, CIS el 10, KSJ el 11")
    c.igual(sorted(leido), sorted([("PNC", 9, None), ("SNORKEL", 10, None),
                                   ("SAN JOSECITO", 11, None)]),
            "tres dias sueltos, cada uno con el suyo")
    # Y «el 01/03» sigue siendo una fecha entera, no el día 1.
    c.igual(_leer("spa para el 01/03"), {("SPA", 1, 3): (False, False)},
            "«el 01/03» es el 1 de marzo, no el dia 1")
    # Un porcentaje no es un día.
    c.igual(_leer("PNC con el 15% de descuento"), {}, "«el 15%» no es el dia 15")


def la_palabra_privado_marca_el_tour_de_al_lado(c):
    """«25/11 PRIVADO SIRENA» — lo que el lodge reportó. Antes la palabra cortaba el
    camino entre la fecha y el código, así que no salía ni el tour ni el privado."""
    c.igual(_leer("25/11 PRIVADO SIRENA"), {("SIRENA", 25, 11): (True, False)},
            "delante del codigo")
    c.igual(_leer("SIRENA PRIVADO 25/11"), {("SIRENA", 25, 11): (True, False)},
            "y detras tambien")
    c.igual(_leer("PNC PRIVATE 03/12"), {("PNC", 3, 12): (True, False)},
            "en ingles igual")


# ---------------------------------------------------------------------------
# Lo que NO hay que leer — también copiado de la base real
# ---------------------------------------------------------------------------

def una_frase_no_es_un_itinerario(c):
    """LA MITAD QUE IMPORTA. Un tour que nadie pidió se lleva un guía, un bote y una
    entrada del parque, y no se descubre hasta ese día.

    Lo que separa una instrucción de una frase es la ADYACENCIA: en «PNC 22/11» el
    código y la fecha están pegados; en las de abajo hay palabras por medio.
    """
    no_son_tours = [
        # El caso que lo justifica: 11/08 leído al derecho es agosto, y la estadía es
        # de noviembre. Además nadie pidió ese PNC: es una inspección.
        "PNC E INSPECCIÓN 11/08 Sin restricciones alimenticias",
        "Para el 25 solicitan BT roundtrip a un bote de unos amigos que van para Sirena",
        "Ocupan servicio de niñera para el día 26/11 que realizaran snorkeling",
        "SE LE COBRA MGS POR 4 PAX PARA CUMPLIR EL MINIMO",
        "INTERESADOS EN RESERVAR CIS EN EL HOTEL",
        "AGENCIA INDICA: No quieren hacer el tour de snorkeling",
        "ATENCION FRONT DESK: LOS CLIENTES VAN A OVERNIGHT 2 NOCHES EN SIRENA",
        "SE LES CAMBIO CIS POR EL TOUR DE BALLENAS, DIFERENCIA DE 356 + TAXES",
        "Precio por el manglar de $150 pp + taxes.",
        # «o» no es «y»: no se sabe cuál de los dos.
        "CPL EN TRANSPORTE EN BOTE/PENSIÓN COMPLETA/ HOSPEDAJE/ CIS O PNC",
    ]
    for texto in no_son_tours:
        c.igual(_tours(texto), [], f"no inventa nada en «{texto[:50]}»")


def lo_que_no_cuadra_no_se_reparte(c):
    """Con dos fechas y tres tours no se sabe cuál va con cuál. El ejemplo lo trae el
    propio comentario del lector, de una nota real."""
    c.igual(_tours("08/08 SNK para bruce - shared DIVING 09/08 PNC"), [],
            "tres tours y dos fechas: no se adivina")


def el_transporte_no_es_un_tour(c):
    """BT, TT y TRB son traslados. Meterlos aquí pondría una salida de bote en la
    agenda de guías; tienen su propio camino."""
    for texto in ("BT 12/12", "TT 12/12", "TRB 12/12", "MGX 12/12"):
        c.igual(_tours(texto), [], f"«{texto}» no es un tour")


# ---------------------------------------------------------------------------
# Todas las nomenclaturas del catálogo
# ---------------------------------------------------------------------------

def los_23_codigos_del_catalogo_se_reconocen(c):
    """El catálogo maestro del lodge: 23 códigos base y cuatro modalidades cada uno.

    Se comprueban las cuatro del documento MÁS las dos formas que la base tiene escritas
    de verdad y que el documento no contempla: 'PRIV-' y el prefijo pegado sin guion.
    """
    tours = [cod for cod, _e, _s, _n in op.CATALOGO_2027]
    c.cierto(len(tours) >= 19, f"hay {len(tours)} codigos base en la tabla")
    for cod in tours:
        for pref, privado, cortesia in (("", False, False),
                                        ("C-", False, True),
                                        ("CPL-", False, True),
                                        ("PRV-", True, False),
                                        ("PRIV-", True, False),
                                        ("PRV|CPL-", True, True),
                                        ("PRV|CPL", True, True)):
            leido = pdf_parser.tours_en_prosa(f"{pref}{cod} 05/12")
            c.igual(len(leido), 1, f"«{pref}{cod}» se reconoce")
            if leido:
                c.igual((leido[0]["privado"], leido[0]["cortesia"]), (privado, cortesia),
                        f"«{pref}{cod}» es privado={privado} cortesia={cortesia}")


def los_codigos_de_los_paquetes_tambien_se_leen_en_el_texto(c):
    """EL HUECO QUE TAPA: CEBT vivía en opera_paquetes.TOURS_POR_RAIZ y esa tabla no
    llegaba al lector de texto, así que «CEBT Y PNC 09/12» perdía el CEBT.

    Son las formas que el lodge escribe de verdad: la misma tabla que ya traduce el
    paquete tiene que traducir el comentario."""
    for codigo, esperado in (("CEBT", "PAJAREO"), ("SPS", "SIRENA"), ("SCI", "SNORKEL"),
                             ("TSP", "PNC"), ("NQ", "NW"), ("WWE", "BALLENAS")):
        c.igual(_tours(f"{codigo} 05/12"), [esperado],
                f"«{codigo}» se lee como {esperado} tambien en el texto")
    c.igual(sorted(_tours("CEBT Y PNC 09/12")), ["PAJAREO", "PNC"],
            "y los dos de la frase real salen")


# ---------------------------------------------------------------------------
# El itinerario con formato, que es el camino de siempre
# ---------------------------------------------------------------------------

def el_dia_sin_espacio_tras_los_dos_puntos_se_lee(c):
    """«22:PRV-MGS» es una línea real de una reserva real, y se perdía entera: el patrón
    exigía un espacio detrás de los dos puntos.

    Esa reserva —seis tours, todos privados— llegaba al lodge con tres."""
    ops = _itinerario(["21: PRV-PNC 203133", "22:PRV-MGS", "23: PRV-CIS",
                       "24: C-EBT-PRV-NW", "25: PRV-SIR"])
    por_tour = {o["tour"]: o for o in ops}
    for tour in ("PNC", "MANGLAR", "SNORKEL", "NW", "PAJAREO", "SIRENA"):
        c.cierto(tour in por_tour, f"{tour} se lee")
    c.igual(por_tour.get("MANGLAR", {}).get("dia"), "22", "el MGS pegado va al dia 22")
    c.igual(por_tour.get("MANGLAR", {}).get("privado"), True, "y es privado")
    c.igual(por_tour.get("PAJAREO", {}).get("cortesia"), True,
            "el C-EBT de la linea compartida es cortesia")
    c.igual(por_tour.get("NW", {}).get("privado"), True, "y el PRV-NW de la misma, privado")


def una_hora_no_es_un_dia(c):
    """El (?=[^\\d]) que protege el cambio de arriba: sin él «14:30» sería el día 14, y
    el 30 acabaría buscándose como número de entrada del parque."""
    ops = _itinerario(["14:30 el guia pasa por la habitacion"])
    c.igual([o for o in ops if o.get("tour")], [], "«14:30» no crea ningun tour")


# ---------------------------------------------------------------------------
# Cómo se junta con lo que ya se sabía
# ---------------------------------------------------------------------------

def el_itinerario_manda_sobre_la_frase(c):
    """Si los dos colocan el mismo tour el mismo día, la frase solo aporta la modalidad.
    Si lo ponen en días distintos, no se elige: se deja el del itinerario y se avisa."""
    leido = pdf_parser.leer_texto_de_reserva(
        "Operacion:\n22: PNC\nNOTAS:\nPRV-PNC 22/11")
    pncs = [o for o in leido["operacion"] if o.get("tour") == "PNC"]
    c.igual(len(pncs), 1, "no se duplica el PNC")
    c.igual(pncs[0].get("privado"), True, "pero la frase le pone el privado")

    leido = pdf_parser.leer_texto_de_reserva(
        "Operacion:\n22: PNC\nNOTAS:\nPNC 25/11")
    pncs = [o for o in leido["operacion"] if o.get("tour") == "PNC"]
    c.igual(len(pncs), 1, "con dias distintos no se crea un segundo PNC")
    c.igual(pncs[0]["dia"], "22", "manda el del itinerario")
    avisos = " ".join(a["texto"] for a in leido.get("actividades_no_reconocidas") or [])
    c.cierto("Revisar" in avisos, "y queda avisado para que recepcion lo mire")


def una_frase_suma_a_los_paquetes_y_no_los_borra(c):
    """EL FALLO QUE ESTO EVITA, y que no se ve hasta que pasa.

    El itinerario escrito reemplaza a los paquetes de Opera a propósito: es lo que
    recepción corrigió a mano. Pero una frase suelta NO es un itinerario. Si reemplazara,
    una reserva con tres tours en sus paquetes y un «NW 11/11» escrito de paso se
    quedaría con el NW y perdería los otros tres, sin dar ningún error.
    """
    import opera_mapeo
    reserva = {"operacion": [
        {"dia": "21", "tour": "PNC", "privado": False},
        {"dia": "23", "tour": "SNORKEL", "privado": False},
        {"dia": "25", "tour": "SIRENA", "privado": False},
    ]}
    opera_mapeo.incorporar_texto_de_nota(reserva, "NOTAS:\nNW 24/11")
    tours = sorted(o["tour"] for o in reserva["operacion"])
    c.igual(tours, ["NW", "PNC", "SIRENA", "SNORKEL"],
            "el NW se suma y los tres de los paquetes siguen")

    # Y si la frase habla de un tour que el paquete ya trae, no lo duplica: le pone la
    # marca de privado, que es lo que el paquete no sabe.
    reserva = {"operacion": [{"dia": "25", "tour": "SIRENA", "privado": False}]}
    opera_mapeo.incorporar_texto_de_nota(reserva, "NOTAS:\n25/11 PRIVADO SIRENA")
    c.igual(len(reserva["operacion"]), 1, "no se duplica la SIRENA")
    c.igual(reserva["operacion"][0]["privado"], True, "y queda privada")


def el_itinerario_manda_pero_no_borra_lo_que_no_nombra(c):
    """EL OTRO FALLO QUE ESTO EVITA, medido: 162 paquetes de tour en 94 reservas se
    estaban tirando.

    El caso que lo explica es la reserva 592199719: la cabecera de su nota dice
    «CEBT+SIR+NW», el itinerario solo coloca «19: SIR» —los dias 18 y 20 estan en
    blanco— y Opera declara el CEBT con su fecha. El huesped tiene tres tours y al lodge
    le llegaba uno.

    La regla queda en dos mitades, y las dos importan:
      · un tour que el itinerario SI nombra manda tal cual (ahi recepcion corrigio el
        dia o la modalidad);
      · uno que no aparece en ninguna linea no es una correccion: es que todavia no se
        ha repartido, y no se borra.
    """
    import opera_mapeo
    reserva = {"operacion": [
        {"dia": "21", "tour": "PNC", "privado": False},        # lo nombra el itinerario
        {"dia": "23", "tour": "SNORKEL", "privado": False},    # NO lo nombra
    ]}
    opera_mapeo.incorporar_texto_de_nota(reserva, "Operacion:\n22: PNC\n23: NW")
    por_tour = {o["tour"]: o for o in reserva["operacion"]}
    c.igual(sorted(por_tour), ["NW", "PNC", "SNORKEL"],
            "el SNORKEL que el itinerario no nombra NO se pierde")
    c.igual(por_tour["PNC"]["dia"], "22",
            "y el PNC se queda con el dia del itinerario, no con el del paquete")
    c.igual(len([o for o in reserva["operacion"] if o["tour"] == "PNC"]), 1,
            "sin duplicarlo")


# ---------------------------------------------------------------------------
# De día a fecha
# ---------------------------------------------------------------------------

def el_mes_escrito_manda_sobre_el_deducido(c):
    """Cuando la nota dice el mes, no se deduce. Deducirlo teniendo el dato delante es
    como se acaba poniendo el tour en el mes que no era."""
    # Llega el 28 de noviembre: el día 3 suelto se deduce como diciembre.
    c.igual(importer.to_iso_date("28-11-26", "3"), "2026-12-03", "sin mes, se deduce")
    # Con el mes escrito, manda lo escrito.
    c.igual(importer.to_iso_date("28-11-26", "3", 12), "2026-12-03", "con mes, diciembre")
    c.igual(importer.to_iso_date("28-11-26", "29", 11), "2026-11-29", "y noviembre")
    # Fin de año: llega el 29/12 y la nota dice 01/01.
    c.igual(importer.to_iso_date("29-12-26", "1", 1), "2027-01-01", "cruza el año")
    # Un día que no existe no revienta.
    c.igual(importer.to_iso_date("28-11-26", "31", 11), None, "el 31 de noviembre no es")


def un_tour_fuera_de_la_estadia_no_entra(c):
    """Lo que caza una fecha escrita al revés. «SNK 26/11» en una reserva que sale el 25
    no es un tour: es una nota de otra cosa, o un error que recepción tiene que ver."""
    r = {"arr_date": "24-11-26", "dep_date": "25-11-26"}
    c.igual(importer._dentro_de_la_estadia(r, "2026-11-24"), True, "el dia de llegada si")
    c.igual(importer._dentro_de_la_estadia(r, "2026-11-25"), True, "el de salida tambien")
    c.igual(importer._dentro_de_la_estadia(r, "2026-11-26"), False, "el siguiente no")
    c.igual(importer._dentro_de_la_estadia(r, "2026-08-11"), False, "ni agosto")
    # Sin fechas claras no se descarta nada: es mejor un tour de mas que uno perdido
    # cuando ni siquiera se sabe cuando viene el huesped.
    c.igual(importer._dentro_de_la_estadia({}, "2026-11-26"), True,
            "sin estadia conocida no se descarta")


def el_camino_completo_de_una_nota_real(c):
    """De la nota tal cual la manda Opera hasta los tours guardados, sin saltarse pasos.

    Es la reserva 595019418 de la base real: seis tours, todos privados, de los que el
    lodge estaba viendo tres."""
    nota = """Paquete 6N/7D + Full board
PRV-NW + PRV-CIS + C-EBT + PRV-PNC + PRV-MGS + PRV-SIR
-------------------------------------------
Rooming:
Kyle Lauret A73209212
-------------------------------------------
Operacion:
20: In
21: PRV-PNC 203133
22:PRV-MGS
23: PRV-CIS
24: C-EBT-PRV-NW
25: PRV-SIR
26: Out
--------------------------------------------
NOTAS:
CLIENTES SE HIPER CUIDAN CON EL COVID, Y POR ESO RESERVARON TODO PRIVADO."""
    leido = pdf_parser.leer_texto_de_reserva(nota)
    por_tour = {o["tour"]: o for o in leido["operacion"] if o.get("tour")}
    c.igual(sorted(por_tour),
            ["MANGLAR", "NW", "PAJAREO", "PNC", "SIRENA", "SNORKEL"],
            "los seis tours de la nota")
    for tour in ("PNC", "MANGLAR", "SNORKEL", "NW", "SIRENA"):
        c.igual(por_tour[tour].get("privado"), True, f"{tour} es privado")
    c.igual(por_tour["PAJAREO"].get("privado"), False,
            "el C-EBT NO es privado: es cortesia, y son cosas distintas")

    # Y de ahi a la fecha, con la llegada de verdad.
    fechas = {t: importer.to_iso_date("20-11-26", o["dia"], o.get("mes"))
              for t, o in por_tour.items()}
    c.igual(fechas["PNC"], "2026-11-21", "el PNC cae el 21")
    c.igual(fechas["MANGLAR"], "2026-11-22", "y el manglar el 22")
    c.igual(fechas["SIRENA"], "2026-11-25", "y la sirena el 25")


# ---------------------------------------------------------------------------
# El itinerario escrito SIN el encabezado «Operacion:»
# ---------------------------------------------------------------------------

# El comentario REAL de la reserva 596685904 —cuarto 26, entrada del 30 de noviembre—,
# tal como lo trae Opera. Lo reportó el lodge: «en opera hay informacion que el sistema
# no esta jalando». Separa los bloques SOLO con rayas; no dice «Operacion:» en ninguna
# parte, y por eso el lector seguia creyendo que leia el rooming.
NOTA_26 = """Paquete 4N/5D+Pension completa
PNC+SIR+Del chef experience +Tour de aves sujeto a dispo + Experiencia del Jardín a la mesa + Regalo de bienvenida
* Adicional Queque pequeño de Chocolate *
-----------------------------------------------------------
Rooming:
Erich Fleischmann-Vörös 2884906
Sarah Gaelle Fleischmann-Vörös 2884797
-----------------------------------------------------------
Entrada: via Sierpe
Salida: via Sierpe
-----------------------------------------------------------
30: in
01: C-EBT / GTT
02: SIR 204050
03: PNC 206997
04: out
-----------------------------------------------------------
Birthday Mr Fleischmann 03.DEC PLEASE PROVIDE A SURPRISE
Autorizado por gerente general una botella de vino
Se cambia CIS x SIR cobrar 824.90 en recepcion a los clientes"""


def un_itinerario_sin_encabezado_tambien_es_un_itinerario(c):
    """EL FORMATO CON «Operacion:» NO ES EL UNICO QUE SE ESCRIBE. Esta reserva separa los
    bloques solo con rayas, y el lector se quedaba en la seccion anterior: los tres tours
    del huesped no llegaban a ninguna parte y la pantalla decia «La reserva no tiene tours
    registrados» con el itinerario escrito a la vista en Opera.

    Lo caro no es el tour que falta en una lista: es el guia que nadie asigna, el bote que
    nadie cuenta y la entrada del parque que nadie compra."""
    leido = pdf_parser.leer_texto_de_reserva(NOTA_26)
    por_tour = {o["tour"]: o for o in leido["operacion"] if o.get("tour")}
    c.igual(sorted(por_tour), ["CLARO", "PAJAREO", "PNC", "SIRENA"],
            "los cuatro tours del itinerario, sin encabezado que los anuncie")
    c.igual(por_tour["PAJAREO"]["dia"], "01", "el EBT el dia 01")
    c.igual(por_tour["CLARO"]["dia"], "01", "el GTT tambien el 01")
    c.igual(por_tour["SIRENA"]["dia"], "02", "Sirena el 02")
    c.igual(por_tour["PNC"]["dia"], "03", "San Pedrillo el 03")
    # LOS NUMEROS DE ENTRADA DEL PARQUE. Es lo que el paquete no tiene y solo esta aqui:
    # sin ellos hay que volver a comprarlas o ir a buscarlas a Opera a mano.
    c.igual(por_tour["SIRENA"]["conf_entrada"], "204050", "con su entrada del SINAC")
    c.igual(por_tour["PNC"]["conf_entrada"], "206997", "y la del otro")
    c.igual(por_tour["PAJAREO"]["cortesia"], True,
            "el «C-» del C-EBT sigue leyendose: es de cortesia")
    # Y los dos eventos, que son los que cierran la estadia.
    eventos = {o["evento"]: o["dia"] for o in leido["operacion"] if o.get("evento")}
    c.igual(eventos, {"IN": "30", "OUT": "04"}, "la entrada y la salida del itinerario")

    # Y DE AHI A LA FECHA, que es donde esta el peligro: esta estadia CRUZA DE MES
    # —entra el 30 de noviembre y sale el 4 de diciembre— asi que el dia «01» es el 1 de
    # diciembre y no el 1 de noviembre. Un tour un mes antes no lo ve nadie hasta que el
    # guia no aparece.
    fechas = {t: importer.to_iso_date("30-11-26", o["dia"], o.get("mes"))
              for t, o in por_tour.items()}
    c.igual(fechas["PAJAREO"], "2026-12-01", "el pajareo cae el 1 de diciembre")
    c.igual(fechas["CLARO"], "2026-12-01", "y el jardin a la mesa tambien")
    c.igual(fechas["SIRENA"], "2026-12-02", "Sirena el 2")
    # El 3 es ademas el cumpleaños que pide la nota: «Birthday Mr Fleischmann 03.DEC».
    c.igual(fechas["PNC"], "2026-12-03", "y San Pedrillo el 3, el dia del cumpleaños")


def una_hora_suelta_no_abre_un_itinerario(c):
    """La seccion de operacion ahora se reconoce sola, y POR ESO tiene que ser dificil de
    abrir: un «NN:» a secas tambien es una hora, un precio o un numero de cuarto. Si una
    hora escrita en medio del rooming cambiara de seccion, los huespedes de las lineas
    siguientes se perderian sin que nada lo diga.

    De ahi que se exija que detras del dia venga algo reconocible: un evento o un tour."""
    nota = ("Rooming:\n"
            "Erich Fleischmann-Vörös 2884906\n"
            "14:30 llegan al muelle\n"
            "Sarah Gaelle Fleischmann-Vörös 2884797\n")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    c.igual([h["nombre"] for h in leido["rooming"]],
            ["Erich Fleischmann-Vörös", "Sarah Gaelle Fleischmann-Vörös"],
            "los dos huespedes siguen leyendose con una hora en medio")
    c.igual(leido["operacion"], [], "y la hora no inventa ningun itinerario")

    # Y un dia con texto que no nombra nada del catalogo tampoco abre la seccion.
    otra = ("Rooming:\n"
            "Mary Cline 1234567\n"
            "12: pendiente\n"
            "John Smith 7654321\n")
    leido2 = pdf_parser.leer_texto_de_reserva(otra)
    c.igual(len(leido2["rooming"]), 2, "ni un «12: pendiente» se lleva por delante nada")
    c.igual(leido2["operacion"], [], "y no produce tours")


def lo_que_viene_detras_del_itinerario_no_son_huespedes(c):
    """«Autorizado por gerente general una botella de vino» entraba en el rooming como un
    huesped mas, y salia impreso en el titulo del itinerario del cuarto 26:
    «Fleischmann, Erich, Sarah & Autorizado».

    Sin documento, lo unico que distingue un nombre de una frase es como esta escrito."""
    leido = pdf_parser.leer_texto_de_reserva(NOTA_26)
    c.igual([h["nombre"] for h in leido["rooming"]],
            ["Erich Fleischmann-Vörös", "Sarah Gaelle Fleischmann-Vörös"],
            "los dos huespedes de verdad, y nadie mas")

    # Y las tres lineas de despues NO se pierden: son instrucciones de operacion.
    notas = " · ".join(leido.get("notas_operacion") or [])
    for pedazo in ("Birthday", "botella de vino", "cobrar 824.90"):
        c.cierto(pedazo in notas, f"«{pedazo}» queda escrito en las notas de operacion")


def una_frase_larga_no_es_un_nombre_pero_un_nombre_largo_si(c):
    """La regla no puede dejar fuera a nadie de verdad. Un nombre lleva sus palabras en
    mayuscula; una frase, solo la primera."""
    def rooming(linea):
        return [h["nombre"] for h in
                pdf_parser.leer_texto_de_reserva(f"Rooming:\n{linea}")["rooming"]]

    c.igual(rooming("Maria de los Angeles Rodriguez Vargas"),
            ["Maria de los Angeles Rodriguez Vargas"],
            "seis palabras, cuatro en mayuscula: es un nombre")
    c.igual(rooming("Mary Cline"), ["Mary Cline"], "dos palabras sueltas tambien")
    c.igual(rooming("maria jose perez"), ["maria jose perez"],
            "y escrito todo en minuscula, si es corto, tambien")
    c.igual(rooming("Autorizado por gerente general una botella de vino"), [],
            "pero una frase de ocho palabras con una sola mayuscula, no")
    c.igual(rooming("se les cambia la habitacion por una superior"), [],
            "ni una frase larga en minusculas")


def un_pasaporte_en_minusculas_sigue_siendo_un_pasaporte(c):
    """LO REPORTO EL LODGE con el cuarto 13 (reserva 591915921): Pasaportes decia «0/2» y
    no habia a quien cargarle la foto, con los dos huespedes escritos en la nota.

    La agencia escribe el documento en minusculas —«C241c8l2k»— y la expresion que lo
    reconoce solo admitia mayusculas. Sin documento, la linea cae en la rama del «nombre
    suelto», que descarta todo lo que lleve digitos: los dos huespedes se perdian enteros.

    No es solo un nombre que falta. Sin huesped no hay a quien colgarle el pasaporte, y
    sin pasaporte el lodge no puede registrar la entrada de esa persona."""
    nota = ("Rooming:\n"
            "\n"
            "Frank Dieter Günter Riehl - C241c8l2k | 62AÑOS\n"
            "Ute Riehl - C241vt4x7 | 57 años\n")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    c.igual([(h["nombre"], h["pasaporte"]) for h in leido["rooming"]],
            [("Frank Dieter Günter Riehl", "C241c8l2k"),
             ("Ute Riehl", "C241vt4x7")],
            "los dos huespedes con su documento, en minusculas")

    # Y las formas que ya funcionaban siguen funcionando. Son de reservas reales.
    for linea, nombre, doc in (
            ("Jaume Lopez Martinez PAL945702", "Jaume Lopez Martinez", "PAL945702"),
            ("Mr. Peter Kane Livingstone PB3952734", "Peter Kane Livingstone",
             "PB3952734"),
            ("Erich Fleischmann-Vörös 2884906", "Erich Fleischmann-Vörös", "2884906"),
            ("Alexandra Eloise Bradford A49668023 15años Buceo",
             "Alexandra Eloise Bradford", "A49668023"),
            ("Jordan Coutts: US passport # A91576900", "Jordan Coutts", "A91576900")):
        salida = pdf_parser.leer_texto_de_reserva(f"Rooming:\n{linea}")["rooming"]
        c.igual([(h["nombre"], h["pasaporte"]) for h in salida], [(nombre, doc)],
                f"sigue leyendose «{linea[:34]}…»")


def la_cena_del_chef_se_reconoce_aunque_no_diga_cena(c):
    """«Del chef experience» es como el lodge la vende, y a veces es lo unico que dice.
    Cocina tiene que enterarse: es la que mas trabajo da."""
    # La reserva tal como queda despues de leer la nota, que es con lo que el importador
    # busca amenidades: lee 'texto_completo'.
    reserva = dict(pdf_parser.leer_texto_de_reserva(NOTA_26))
    encontradas = importer.detectar_amenidades(reserva)
    for esperada in ("Cena privada", "Decoración por cumpleaños",
                     "Botella de vino cortesía", "Pastel / queque",
                     "Tarjeta de bienvenida"):
        c.cierto(esperada in encontradas, f"se detecta «{esperada}»")
    # Y la forma larga, que ya se cazaba, sigue cazandose por su propio lado.
    c.cierto("Cena privada" in importer.detectar_amenidades(
        {"texto_completo": "Una cena especial privada en la playa"}),
        "la cena escrita con todas sus letras tambien")


# ---------------------------------------------------------------------------
# El bloque «Cliente solicita» debajo del itinerario
# ---------------------------------------------------------------------------

# La forma de la nota que mando el lodge en una foto (reserva de la hab 29, entrada del
# 29 de diciembre). Los nombres son inventados.
NOTA_SOLICITA = """4N/5D Lodging + Pension completa
NW + TNE
--------------------------------------------
Entrada: Via Drake Sansa RZ1068 @7:00 AM
Salida: Via Drake Sansa RZ5771 @1:00 PM
--------------------------------------------
Rooming:
Ana Prueba A11111111
Luis Ejemplo A22222222
--------------------------------------------
Operación:
29: In /  NW
30:
31: TNE
01: CIS
02: Out

Cliente solicita
29: NW
30: CIS
31: TNE
--------------------------------------------
Notas: Cliente solicita reserva en Terra Kitchen 31 dic a las 8:30 PM"""


def el_bloque_cliente_solicita_no_duplica_los_tours(c):
    """LO REPORTO EL LODGE con una foto de la nota de Opera: debajo del itinerario de
    recepcion, reservas copia lo que pidio el cliente con el MISMO formato, y el lector,
    que seguia en la seccion de operacion, lo leia como un segundo itinerario. Cada tour
    salia dos veces; y el CIS, que recepcion movio del 30 al 01, salia en los dos dias.

    EL ITINERARIO MANDA: lo pedido y ya colocado no se repite, y lo pedido otro dia queda
    como aviso para que recepcion lo mire."""
    leido = pdf_parser.leer_texto_de_reserva(NOTA_SOLICITA)
    tours = sorted((o["tour"], o["dia"]) for o in leido["operacion"] if o.get("tour"))
    c.igual(tours, [("NW", "29"), ("SNORKEL", "01"), ("TREENET", "31")],
            "cada tour UNA vez, en el dia del itinerario de recepcion")
    avisos = " · ".join(a["texto"] for a in leido.get("actividades_no_reconocidas") or [])
    c.cierto("SNORKEL" in avisos and "30" in avisos,
             "y el CIS pedido para el 30 queda como aviso, no como otro tour")
    eventos = sorted((o["evento"], o["dia"]) for o in leido["operacion"] if o.get("evento"))
    c.igual(eventos, [("IN", "29"), ("OUT", "02")],
            "la entrada y la salida siguen siendo las del itinerario")
    # «Notas: Cliente solicita reserva en Terra Kitchen…» cierra el bloque: es el
    # encabezado de NOTAS, y lo que dice no se lee como un pedido de tours.
    c.cierto("Terra Kitchen" in leido["texto_completo"]
             and "Terra Kitchen" not in avisos,
             "y la nota de abajo sigue siendo nota, no un pedido")


def el_bloque_igual_al_itinerario_no_duplica_nada(c):
    """El caso de dos reservas del 2 de febrero: el bloque copia el itinerario renglon
    por renglon, incluso con un dia escrito sin los dos puntos («03 PNC»)."""
    nota = ("Operación:\n02: In /  NW\n03: PNC\n04: CIS\n05: SIR\n06: Out\n\n"
            "Cliente solicita: \n02: NW\n03 PNC\n04: CIS\n05: SIR\n"
            "-----------------------\nNotas:")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    tours = [(o["tour"], o["dia"]) for o in leido["operacion"] if o.get("tour")]
    c.igual(sorted(tours), [("NW", "02"), ("PNC", "03"), ("SIRENA", "05"),
                            ("SNORKEL", "04")], "cuatro tours, no ocho")
    c.igual(leido.get("actividades_no_reconocidas") or [], [],
            "y sin avisos: el pedido coincide con el itinerario")


def lo_pedido_que_nadie_coloco_si_entra(c):
    """LO QUE NO SE PUEDE PERDER. Si el itinerario de recepcion todavia esta en blanco,
    el bloque del cliente es lo unico que dice que tours hay: quitarlo dejaria la reserva
    sin tours. Y lo que el cliente pidio y el itinerario no nombra tambien entra."""
    nota = ("Operacion:\n\n10: In\n11:\n12:: Out\n\n"
            "Cliente solicita:\n10: TNE + NW\n11: PNC\n12: C-EBT\n"
            "-----------------------\nNotas:")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    tours = sorted((o["tour"], o["dia"]) for o in leido["operacion"] if o.get("tour"))
    c.igual(tours, [("NW", "10"), ("PAJAREO", "12"), ("PNC", "11"), ("TREENET", "10")],
            "con el itinerario en blanco, los cuatro tours pedidos entran")
    cebt = [o for o in leido["operacion"] if o.get("tour") == "PAJAREO"][0]
    c.igual(cebt["cortesia"], True, "con su modalidad: el C-EBT es de cortesia")

    # El mismo tour pedido dos dias, con el itinerario en blanco, son dos dias.
    nota = ("Operacion:\n27: IN\n28:\n29:\n30:\n31: OUT\n\n"
            "Cliente solicita:\n29: CID\n30: CID\n---------\nNotas:")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    c.igual(sorted(o["dia"] for o in leido["operacion"] if o.get("tour") == "BUCEO"),
            ["29", "30"], "el buceo pedido el 29 y el 30 son dos dias, no un aviso")

    # Y lo pedido que el itinerario no nombra se suma a lo que si nombra.
    nota = ("Operación:\n02: In\n03: PNC\n04: CIS\n05: SIR\n06: Out\n\n"
            "Cliente solicita: \n02: NW\n03 PNC\n04: CIS\n05: SIR\n---------\nNotas:")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    tours = sorted((o["tour"], o["dia"]) for o in leido["operacion"] if o.get("tour"))
    c.igual(tours, [("NW", "02"), ("PNC", "03"), ("SIRENA", "05"), ("SNORKEL", "04")],
            "el NW pedido para el 02 entra una vez, y los demas no se repiten")


def cliente_solicita_dentro_de_las_notas_sigue_siendo_nota(c):
    """La seccion nueva solo se abre desde el itinerario. Dentro de NOTAS, una frase que
    empieza por «Cliente solicita» es una nota mas: si abriera la seccion, las lineas
    siguientes dejarian de ser notas."""
    nota = ("Operación:\n18: In\n19: C-EBT\n20: Out\n-----------\n"
            "Notas:\nCliente solicita CEBT el 19/12\nTT de Drake a Lapa Rios\n"
            "Anna is gluten free")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    c.cierto("TT de Drake a Lapa Rios" in leido["notas"]
             and "gluten free" in leido["notas"], "las lineas de despues siguen en notas")
    c.igual([(o["tour"], o["dia"]) for o in leido["operacion"] if o.get("tour")],
            [("PAJAREO", "19")], "y el C-EBT sale una vez")


def el_pdf_tambien_suma_lo_pedido_sin_duplicar(c):
    """El PDF lee con el mismo procesar_linea pero cierra cada reserva por su lado. Sin
    el cierre, los renglones apartados del bloque se habrian perdido en el PDF."""
    current = pdf_parser.bloque_vacio()
    seccion = None
    for linea in NOTA_SOLICITA.splitlines():
        if linea.strip():
            seccion = pdf_parser.procesar_linea(linea, current, seccion)
    pdf_parser._cerrar_bloque(current)
    tours = sorted((o["tour"], o["dia"]) for o in current["operacion"] if o.get("tour"))
    c.igual(tours, [("NW", "29"), ("SNORKEL", "01"), ("TREENET", "31")],
            "el PDF da los mismos tres tours, una vez cada uno")
    c.cierto("operacion_solicitada" not in current, "y no deja nada apartado")


def el_bloque_cliente_solicita_llega_a_la_base_una_sola_vez(c):
    """Hasta el efecto final: los tours guardados en la agenda, que es lo que el lodge
    veia duplicado."""
    import datetime
    from comun import cargar, reserva
    conn = comun.base_limpia()
    conn.close()
    hoy = datetime.date.today()
    llegada = hoy + datetime.timedelta(days=5)

    def ddmmyy(d):
        return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"

    d = lambda n: f"{(llegada + datetime.timedelta(days=n)).day:02d}"
    nota = (f"Operación:\n{d(0)}: In /  NW\n{d(1)}:\n{d(2)}: TNE\n{d(3)}: CIS\n"
            f"{d(4)}: Out\n\nCliente solicita\n{d(0)}: NW\n{d(1)}: CIS\n{d(2)}: TNE\n"
            "----------\nNotas:")
    leido = pdf_parser.leer_texto_de_reserva(nota)
    r = reserva("97029", "29", ddmmyy(llegada), ddmmyy(llegada + datetime.timedelta(days=4)),
                operacion=leido["operacion"],
                actividades_no_reconocidas=leido.get("actividades_no_reconocidas") or [])
    cargar([r], vistas=[r])
    conn = comun.conexion()
    try:
        filas = [(f["tour_codigo"], f["fecha"]) for f in conn.execute(
            "SELECT tour_codigo, fecha FROM tour_asignado WHERE conf_no = '97029' "
            "ORDER BY fecha, tour_codigo")]
    finally:
        conn.close()
    iso = lambda n: (llegada + datetime.timedelta(days=n)).isoformat()
    c.igual(filas, [("NW", iso(0)), ("TREENET", iso(2)), ("SNORKEL", iso(3))],
            "en la agenda, tres tours y cada uno una vez")


PRUEBAS = [
    el_bloque_cliente_solicita_no_duplica_los_tours,
    el_bloque_igual_al_itinerario_no_duplica_nada,
    lo_pedido_que_nadie_coloco_si_entra,
    cliente_solicita_dentro_de_las_notas_sigue_siendo_nota,
    el_pdf_tambien_suma_lo_pedido_sin_duplicar,
    el_bloque_cliente_solicita_llega_a_la_base_una_sola_vez,
    un_itinerario_sin_encabezado_tambien_es_un_itinerario,
    una_hora_suelta_no_abre_un_itinerario,
    lo_que_viene_detras_del_itinerario_no_son_huespedes,
    una_frase_larga_no_es_un_nombre_pero_un_nombre_largo_si,
    un_pasaporte_en_minusculas_sigue_siendo_un_pasaporte,
    la_cena_del_chef_se_reconoce_aunque_no_diga_cena,
    el_codigo_con_su_fecha_se_lee,
    varios_tours_en_una_frase_van_cada_uno_a_su_dia,
    una_fecha_manda_sobre_todos_los_codigos_pegados,
    el_dia_sin_mes_tambien_vale,
    la_palabra_privado_marca_el_tour_de_al_lado,
    una_frase_no_es_un_itinerario,
    lo_que_no_cuadra_no_se_reparte,
    el_transporte_no_es_un_tour,
    los_23_codigos_del_catalogo_se_reconocen,
    los_codigos_de_los_paquetes_tambien_se_leen_en_el_texto,
    el_dia_sin_espacio_tras_los_dos_puntos_se_lee,
    una_hora_no_es_un_dia,
    el_itinerario_manda_sobre_la_frase,
    una_frase_suma_a_los_paquetes_y_no_los_borra,
    el_itinerario_manda_pero_no_borra_lo_que_no_nombra,
    el_mes_escrito_manda_sobre_el_deducido,
    un_tour_fuera_de_la_estadia_no_entra,
    el_camino_completo_de_una_nota_real,
]


if __name__ == "__main__":
    sys.exit(comun.correr("Tours escritos en prosa", PRUEBAS))
