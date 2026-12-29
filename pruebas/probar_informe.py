"""Los informes: una hoja, el mismo formato en todas las areas, y en ingles.

Lo que se descargaba antes era una tabla plana de tres columnas, la misma para todo, sin
totales ni comparacion, y con secciones enteras fuera. Ahora cada area declara su informe
UNA vez y de ahi salen el PDF y el libro de Excel.

Lo que estas pruebas fijan, que es lo facil de romper sin darse cuenta:

  1. UNA pagina, en TODAS las areas. Basta con que un mes traiga un guia mas para que se
     desborde a la segunda hoja.
  2. El MISMO formato por dia y por mes.
  3. El PDF y el Excel salen de la MISMA definicion. Si divergieran, nadie sabria cual
     creer.
  4. Todo en INGLES: se mandan afuera.
"""
import datetime
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import comun
from comun import cargar, reserva

import informe as inf
import informes_areas as areas

HOY = datetime.date.today()


def ddmmyy(d):
    return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"


def _sembrar(conn, dias=40, cuantas=30, cortesias=4):
    """Un periodo con de todo, para que los informes tengan que resumir."""
    import random
    random.seed(5)
    tours = ["PNC", "SIRENA", "SNORKEL", "MANGLAR", "NW", "BALLENAS", "CABALGATA"]
    inicio = HOY - datetime.timedelta(days=dias)
    lote = []
    for i in range(cuantas):
        llega = inicio + datetime.timedelta(days=random.randint(0, dias - 4))
        noches = random.choice([2, 3, 4])
        lote.append(reserva(
            f"80{i:04d}", f"{(i % 20) + 1:02d}", ddmmyy(llega),
            ddmmyy(llega + datetime.timedelta(days=noches)),
            estado="EN CASA", adl=random.choice([1, 2, 2, 3]),
            punto_entrada=random.choice(["Sierpe", "Drake"]),
            punto_salida=random.choice(["Sierpe", "Drake"]),
            # Ni la cortesia ni las amenidades se ponen a mano: se escriben en el texto
            # y las detecta el importador, que es como llegan de Opera.
            texto_completo=" ".join([
                "PAQUETE 3D/2N+ FULLBOARD CPL EN HOSPEDAJE" if i < cortesias
                else "PENSION COMPLETA",
                random.choice(["", "", "Gluten free diet", "no seafood",
                               "Honeymoon - luna de miel", "Vegetarian"]),
            ]).strip(),
            operacion=[{"dia": (llega + datetime.timedelta(days=d)).day,
                        "tour": random.choice(tours)}
                       for d in range(1, min(noches, 3))]))
    cargar(lote)
    botes = [r["nombre"] for r in conn.execute("SELECT nombre FROM bote")][:4]
    guias = [r["nombre"] for r in conn.execute("SELECT nombre FROM guia")][:6]
    for f in conn.execute("SELECT id FROM tour_asignado").fetchall():
        conn.execute("UPDATE tour_asignado SET bote_nombre=?, guia_nombre=? WHERE id=?",
                     (random.choice(botes), random.choice(guias), f["id"]))
    servicio = conn.execute("SELECT codigo FROM spa_servicio LIMIT 1").fetchone()
    terapeuta = conn.execute("SELECT nombre FROM spa_terapeuta LIMIT 1").fetchone()
    confs = [r["conf_no"] for r in conn.execute("SELECT conf_no FROM reserva")]
    for i in range(25):
        conn.execute(
            """INSERT INTO spa_cita (conf_no, fecha, servicio_codigo, minutos,
                                     terapeuta, estado, origen)
               VALUES (?,?,?,?,?,?,'HUESPED')""",
            (random.choice(confs),
             (inicio + datetime.timedelta(days=random.randint(0, dias))).isoformat(),
             servicio["codigo"], random.choice([50, 60, 80]),
             terapeuta["nombre"] if terapeuta else None,
             random.choice(["HECHA", "CONFIRMADA", "SOLICITADA", "CANCELADA"])))
    conn.commit()


def _paginas(buf):
    import pdfplumber
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        return len(pdf.pages), "\n".join((p.extract_text() or "") for p in pdf.pages)


def _mes_pasado():
    fin = HOY.replace(day=1) - datetime.timedelta(days=1)
    return fin.replace(day=1).isoformat(), fin.isoformat()


# ---------------------------------------------------------------------------
# Que quepan, TODAS
# ---------------------------------------------------------------------------

def todas_las_areas_caben_en_una_hoja(c):
    """Es el requisito, y vale para las ocho: un informe de dos hojas ya no es un
    informe de una hoja."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    for area in areas.AREAS:
        n, _ = _paginas(areas.construir(area, conn, ini, fin, "pdf"))
        c.igual(n, 1, f"«{area}» de un mes ocupa UNA hoja")
    conn.close()


def todas_las_areas_caben_tambien_por_dia(c):
    conn = comun.base_limpia()
    _sembrar(conn)
    for area in areas.AREAS:
        n, _ = _paginas(areas.construir(area, conn, HOY.isoformat(), HOY.isoformat(), "pdf"))
        c.igual(n, 1, f"«{area}» de un dia ocupa UNA hoja")
    conn.close()


def un_periodo_sin_nada_no_revienta(c):
    """Un dia sin movimiento tiene que dar un informe que lo diga, no un error ni una
    hoja rota: se va a pedir en temporada baja."""
    conn = comun.base_limpia()
    lejos = (HOY + datetime.timedelta(days=300)).isoformat()
    for area in areas.AREAS:
        n, texto = _paginas(areas.construir(area, conn, lejos, lejos, "pdf"))
        c.igual(n, 1, f"«{area}» sin datos sigue siendo una hoja")
        c.cierto(len(texto) > 50, f"«{area}» sin datos sigue diciendo algo")
    conn.close()


# ---------------------------------------------------------------------------
# Que sea el MISMO formato
# ---------------------------------------------------------------------------

def el_formato_es_el_mismo_por_dia_y_por_mes(c):
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    _, mes = _paginas(areas.construir("analitica", conn, ini, fin, "pdf"))
    _, dia = _paginas(areas.construir("analitica", conn, HOY.isoformat(),
                                      HOY.isoformat(), "pdf"))
    for bloque in ("TOURS BY TYPE", "GUIDES", "BOATS", "EMBARKATION POINTS", "SPA",
                   "PERIOD SUMMARY", "PAX-NIGHTS", "COMPLIMENTARY"):
        c.cierto(bloque in mes, f"«{bloque}» esta en el informe del mes")
        c.cierto(bloque in dia, f"«{bloque}» esta tambien en el del dia")
    conn.close()


def todas_las_areas_tienen_la_misma_estructura(c):
    """Es lo que se pidio: el informe de Restaurantes se lee igual que el de Analitica."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    for area in areas.AREAS:
        spec = areas.AREAS[area](conn, ini, fin)
        c.cierto(spec.get("titulo"), f"«{area}» tiene titulo")
        c.cierto(len(spec.get("kpis") or []) >= 4,
                 f"«{area}» tiene su banda de cifras")
        c.cierto(len(spec.get("bloques") or []) >= 2,
                 f"«{area}» tiene al menos dos bloques de tabla")
        c.cierto(spec.get("lectura"), f"«{area}» tiene su parrafo de lectura")
        c.cierto(spec.get("datos"), f"«{area}» tiene su tabla plana para el Excel")
        for b in spec["bloques"]:
            c.igual(len(b["anchos"]), len(b["columnas"]),
                    f"«{area} / {b['titulo']}»: un ancho por columna")
    conn.close()


def el_pdf_y_el_excel_salen_de_la_misma_definicion(c):
    """Si salieran de dos codigos distintos, uno se quedaria viejo y nadie sabria cual
    creer. El libro lleva una hoja por bloque, con el mismo nombre y en el mismo orden."""
    import openpyxl
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    spec = areas.AREAS["analitica"](conn, ini, fin)
    wb = openpyxl.load_workbook(areas.construir("analitica", conn, ini, fin, "xlsx"))
    hojas = wb.sheetnames
    c.igual(hojas[0], "Summary", "el libro abre con el resumen")
    for i, b in enumerate(spec["bloques"]):
        c.igual(hojas[i + 1], b["titulo"][:31],
                f"la hoja {i + 2} es «{b['titulo']}», igual que en el PDF")
    for esperada in ("Trend", "Data", "Glossary"):
        c.cierto(esperada in hojas, f"y el libro trae «{esperada}»")
    ws = wb["Data"]
    c.cierto("Records" in list(ws.tables),
             "la hoja de datos es una TABLA de Excel, para poder pivotear")
    c.cierto(ws.freeze_panes is not None, "con el encabezado fijo")
    conn.close()


def el_excel_guarda_numeros_no_texto(c):
    import openpyxl
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    wb = openpyxl.load_workbook(areas.construir("analitica", conn, ini, fin, "xlsx"))
    ws = wb["Summary"]
    c.cierto(any(isinstance(ws.cell(row=r, column=2).value, (int, float))
                 for r in range(5, 12)), "los valores son numeros")
    c.igual(ws.cell(row=5, column=4).number_format, "0.0%",
            "y la variacion lleva formato de porcentaje")
    conn.close()


# ---------------------------------------------------------------------------
# En ingles
# ---------------------------------------------------------------------------

def los_informes_salen_en_ingles(c):
    """Se mandan a inversionistas y socios que no leen espanol. La pantalla sigue en
    espanol; lo que cambia es lo que se imprime."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    # Palabras que delatan que quedo texto en espanol en la parte que se IMPRIME. No se
    # buscan nombres propios ni datos: Sierpe, Drake o los tours se quedan como estan.
    delatoras = re.compile(
        r"\b(Informe|Reporte|Periodo|Resumen|Guías|Botes|Cortesías|Comparado|"
        r"Generado|Página|Fecha|Huésped|Salidas|Tratamiento|Alcance)\b")
    for area in areas.AREAS:
        _, texto = _paginas(areas.construir(area, conn, ini, fin, "pdf"))
        encontradas = sorted(set(delatoras.findall(texto)))
        c.igual(encontradas, [], f"«{area}» no imprime palabras en espanol")
    conn.close()


def los_meses_y_los_estados_van_en_ingles(c):
    c.igual(inf.titulo_del_periodo("2026-03-01", "2026-03-31"), "March 2026",
            "un mes completo se dice por su nombre, en ingles")
    c.igual(inf.titulo_del_periodo("2026-03-10", "2026-03-10"), "March 10, 2026",
            "un dia, con su fecha")
    c.igual(areas._ingles_estado("HECHA"), "completed", "los estados se traducen")
    c.igual(areas._ingles_estado("SOLICITADA"), "requested", "todos")


# ---------------------------------------------------------------------------
# Lo que cambia entre un dia y un mes
# ---------------------------------------------------------------------------

def un_mes_se_compara_con_el_mes_anterior(c):
    """Comparar un mes contra «los 30 dias de antes» corre el corte y mezcla dos meses."""
    c.igual(inf.periodo_anterior("2026-03-01", "2026-03-31"),
            ("2026-02-01", "2026-02-28"), "marzo se compara con febrero entero")
    c.igual(inf.periodo_anterior("2026-01-01", "2026-01-31"),
            ("2025-12-01", "2025-12-31"), "enero, con diciembre del ano anterior")
    c.igual(inf.periodo_anterior("2026-03-05", "2026-03-11"),
            ("2026-02-26", "2026-03-04"), "una semana, con la semana de antes")
    c.igual(inf.periodo_anterior("2026-03-10", "2026-03-10"),
            ("2026-03-09", "2026-03-09"), "un dia, con el dia anterior")


def la_tendencia_se_adapta_al_largo_del_periodo(c):
    """«Por semana» no significa nada en un informe de un dia."""
    conn = comun.base_limpia()
    _sembrar(conn)
    _, _, _, titulo_mes = inf.serie_de_tendencia(
        conn, (HOY - datetime.timedelta(days=29)).isoformat(), HOY.isoformat())
    c.cierto("week" in titulo_mes, "un mes se grafica por semana")

    valores, _, dentro, titulo_dia = inf.serie_de_tendencia(
        conn, HOY.isoformat(), HOY.isoformat())
    c.cierto("day" in titulo_dia, "un dia se grafica por dia")
    c.cierto(len(valores) >= inf.MINIMO_BARRAS,
             "y se completa hacia atras para tener con que comparar")
    c.igual(dentro.count(True), 1, "solo la barra del dia pedido es del periodo")
    c.igual(dentro[-1], True, "y es la ultima")
    conn.close()


# ---------------------------------------------------------------------------
# Que los numeros sean los de la pantalla
# ---------------------------------------------------------------------------

def ninguna_tendencia_sale_entera_en_cero(c):
    """El fallo que costo mas de encontrar: las consultas que agrupan por la fecha de la
    reserva devuelven la clave en YY-MM-DD y la serie la busca en ISO. Sin convertirla no
    encontraba NADA y el grafico salia entero en cero, sin dar ningun error — que es la
    peor forma de fallar, porque un cero se lee como «no hubo nadie»."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    for area in areas.AREAS:
        spec = areas.AREAS[area](conn, ini, fin)
        t = spec.get("tendencia")
        if not t or not t["valores"]:
            continue
        c.cierto(sum(t["valores"]) > 0,
                 f"la tendencia de «{area}» tiene datos, no puros ceros")
    conn.close()


def las_etiquetas_caben_en_su_casilla(c):
    """Con siete casillas cada una tiene 26 mm. Una etiqueta larga se parte en dos
    renglones y se monta encima del numero."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    for area in areas.AREAS:
        spec = areas.AREAS[area](conn, ini, fin)
        ancho = inf.ANCHO / len(spec["kpis"]) / inf.mm
        for etiqueta, *_ in spec["kpis"]:
            # ~1.55 mm por caracter a 6.2 pt en mayusculas, medido sobre la hoja.
            c.cierto(len(etiqueta) * 1.55 <= ancho + 1,
                     f"«{area}»: la etiqueta «{etiqueta}» cabe en {ancho:.0f} mm")
        for b in spec["bloques"]:
            for i, col in enumerate(b["columnas"]):
                if col[0] == b.get("barra_en"):
                    continue
                mm_col = b["anchos"][i] / inf.mm
                c.cierto(len(col[1]) * 1.35 <= mm_col + 2,
                         f"«{area} / {b['titulo']}»: «{col[1]}» cabe en {mm_col:.0f} mm")
    conn.close()


def las_cortesias_se_cuentan_no_se_valoran(c):
    conn = comun.base_limpia()
    _sembrar(conn, cortesias=4)
    m = inf.metricas(conn, (HOY - datetime.timedelta(days=40)).isoformat(),
                     HOY.isoformat())
    c.igual(m["cortesias"], 4, "cuenta las reservas marcadas como cortesia")
    c.cierto(m["cortesias_pax"] >= 4, "y su gente")
    conn.close()


def la_ocupacion_usa_el_mismo_total_que_la_pantalla(c):
    """Si el informe contara las habitaciones de otra forma, diria un porcentaje distinto
    al de la pantalla de ocupacion y nadie sabria cual creer."""
    conn = comun.base_limpia()
    llega = HOY - datetime.timedelta(days=1)
    cargar([reserva(f"90{i}", f"{i:02d}", ddmmyy(llega),
                    ddmmyy(HOY + datetime.timedelta(days=2)), estado="EN CASA", adl=2)
            for i in range(1, 11)])
    m = inf.metricas(conn, HOY.isoformat(), HOY.isoformat(), habitaciones=20)
    c.igual(m["ocupacion"], 50, "10 habitaciones de 20 es 50%")
    c.igual(m["pax_noche"], 20, "y 20 pax durmiendo")
    conn.close()


def el_spa_si_entra_en_el_informe(c):
    """El reporte viejo dejaba el spa fuera aunque la pantalla lo mostraba."""
    conn = comun.base_limpia()
    _sembrar(conn)
    ini, fin = _mes_pasado()
    _, texto = _paginas(areas.construir("analitica", conn, ini, fin, "pdf"))
    c.cierto("SPA" in texto, "el spa aparece en la hoja")
    conn.close()


# ---------------------------------------------------------------------------
# La hoja del dia que se le manda al staff
# ---------------------------------------------------------------------------

def la_hoja_del_dia_cabe_en_el_ancho(c):
    """El fallo que esta prueba evita NO DA ERROR: recorta.

    Con las columnas sumando mas de lo que mide la hoja, la tabla se sale por los dos
    lados y la primera columna se lee «CASA» en vez de «EN CASA» — justo la que dice de
    un vistazo quien llega y quien se va. El PDF se genera igual, asi que nadie se
    entera hasta que alguien lee el pantallazo en el muelle.

    A4 apaisado son 297 mm y los margenes se comen 14."""
    import hoja_dia
    ancho = sum(col[2] for col in hoja_dia.COLUMNAS)
    c.cierto(ancho <= hoja_dia.ANCHO_UTIL_MM,
             f"las columnas caben en la hoja ({ancho} mm de {hoja_dia.ANCHO_UTIL_MM})")
    c.igual(len(hoja_dia.COLUMNAS), sum(n for _, n in hoja_dia.GRUPOS),
            "los grupos de la cabecera cubren todas las columnas")


def _hoja_falsa(cuantas, tours=0, pesadas=0):
    """Una definicion de hoja con el volumen que se le pida.

    Se arma a mano y no desde `definicion()` porque lo que se esta probando aqui es el
    DIBUJO: cuanta hoja ocupa y si cabe. Montar 40 reservas de verdad en la base para
    medir un PDF seria probar el cargador otra vez y tardar veinte veces mas.

    `pesadas` son las filas que llevan el nombre y la nota mas largos vistos en Opera
    —tres renglones cada una—. Se cuentan aparte porque son LA variable: lo que hace
    crecer la hoja no es cuantas filas hay sino cuantos renglones ocupa cada una. En el
    dia mas cargado de los proximos cuatro meses, 2 de 34 son asi.
    """
    largo = ("MARIA GUADALUPE FERNANDEZ DE LA TORRE Y JUAN SEBASTIAN ECHEVERRIA "
             "MONTOYA Y ANA CRISTINA ECHEVERRIA FERNANDEZ")
    nota = ("CLIENTES SE HIPER CUIDAN CON EL COVID Y POR ESO RESERVARON TODO PRIVADO, "
            "DE MOMENTO EL TRANSPORTE DE SALIDA ESTA PENDIENTE DE CONFIRMAR")
    filas = []
    for i in range(cuantas):
        estado = ("ENTRA", "SALE", "EN CASA")[i % 3]
        pesada = i < pesadas
        filas.append({
            "estado": estado,
            "hab": f"{i + 1:02d}",
            "huesped": largo if pesada else "DEREK JOHNSON Y ANDREA OGG",
            "conf_no": f"90{i:04d}",
            "pax": 2,
            "sierpe": 2 if estado == "ENTRA" else "",
            "drake": 2 if estado == "SALE" else "",
            "horario": "7:10 a.m." if estado != "EN CASA" else "",
            "guia_t": "", "bote_t": "",
            "notas": nota if pesada else "VUELO RZ1116",
            "tours": [],
            "tour": "SNORKEL", "tour_guia": "", "tour_bote": "",
        })
    return {
        "fecha": HOY.isoformat(),
        "filas": filas,
        "tours": [{"tour_codigo": "SNORKEL", "grupo_operativo": "A", "es_privado": 0,
                   "pax_total": 4, "guia_nombre": None, "bote_nombre": None,
                   "horario_inicio": "08:00"} for _ in range(tours)],
        "totales_punto": {"Sierpe": {"ENTRA": 4, "SALE": 0},
                          "Drake": {"ENTRA": 0, "SALE": 4}},
        "movimientos": [("ENTRA", 2, 4), ("SALE", 2, 4), ("EN CASA", 8, 16)],
        "pax_desayunos": 20, "pax_en_casa": 16,
    }


def la_hoja_del_dia_cabe_SIEMPRE_en_una_pagina(c):
    """El fallo que esta prueba evita tampoco da error: PARTE.

    Lo pidio el lodge —«hay dias que estan quedando en 2 paginas y me gustaria ver todo
    en una pagina siempre»— y la segunda pagina es la que se pierde: la hoja se
    fotografia para mandarla al grupo y nadie manda dos fotos. Con la letra fija de
    antes, 27 de los 73 dias con operacion se partian.

    Se prueban volumenes de 1 a 40 habitaciones y, encima, con UN TERCIO de las filas
    llevando el nombre y la nota mas largos de Opera — un dia bastante peor que
    cualquiera de los proximos cuatro meses.
    """
    import hoja_dia
    for cuantas in (1, 8, 18, 28, 34, 40):
        d = _hoja_falsa(cuantas, tours=4, pesadas=cuantas // 3)
        paginas, texto = _paginas(hoja_dia.pdf(d))
        c.igual(paginas, 1, f"con {cuantas} habitaciones la hoja es UNA")
        # Caber no puede significar perder filas por el camino: la primera y la ultima
        # habitacion tienen que estar las dos en el papel.
        c.cierto("01" in texto and f"{cuantas:02d}" in texto,
                 f"con {cuantas} habitaciones no se queda ninguna fuera")


def la_letra_de_la_hoja_se_adapta_al_dia(c):
    """Un dia flojo se lee mas grande, uno cargado mas chico, y los dos en una hoja.

    No es cosmetica: la hoja se mira en un telefono. Dejar la letra de un dia de 34
    habitaciones en un dia de 3 es mandar un pantallazo con el tercio de arriba escrito
    y dos tercios en blanco.
    """
    import hoja_dia
    import pdfplumber
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    ancho_hoja, alto_hoja = landscape(A4)
    ancho, alto = ancho_hoja - 14 * mm - 12, alto_hoja - 16 * mm - 12

    # 34 habitaciones con 2 filas pesadas es, medido, el peor dia de los proximos cuatro
    # meses en la base de verdad.
    peor = _hoja_falsa(34, tours=4, pesadas=2)
    flojo, _ = hoja_dia._la_letra_que_cabe(_hoja_falsa(3, tours=1), ancho, alto)
    cargado, _ = hoja_dia._la_letra_que_cabe(peor, ancho, alto)
    c.cierto(flojo > cargado,
             f"el dia flojo se escribe mas grande que el cargado ({flojo} vs {cargado})")
    c.cierto(flojo <= hoja_dia.MAS_GRANDE and cargado >= hoja_dia.MAS_CHICA,
             "los dos se quedan dentro de los limites de tamaño")
    # Y el peor dia real no se encoge de mas: tiene que seguir leyendose en el muelle.
    c.cierto(hoja_dia.FUENTE * cargado >= 5.5,
             f"el peor dia no baja de 5,5 pt (sale a {hoja_dia.FUENTE * cargado:.2f})")

    buf = hoja_dia.pdf(peor)
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        c.cierto(abs(pdf.pages[0].width - ancho_hoja) < 1
                 and abs(pdf.pages[0].height - alto_hoja) < 1,
                 "y cabe en A4 apaisado, que es el papel que hay en la oficina")


def el_renglon_de_la_hoja_encoge_con_la_letra(c):
    """La trampa que hacia que la hoja se partiera aun con letra chica.

    `FONTSIZE` en una tabla de ReportLab NO toca la interlinea, que se queda en los
    12 pt de fabrica. Sin poner `LEADING` a mano, la letra encogia y el renglon no: cada
    fila seguia midiendo lo mismo y encoger la letra no servia de nada.

    Se mide el bloque de verdad: a mitad de tamaño, la tabla tiene que ocupar mas o
    menos la mitad. Con el fallo puesto ocupaba el 85%.
    """
    import hoja_dia
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    ancho = landscape(A4)[0] - 14 * mm - 12
    d = _hoja_falsa(20)
    entera = hoja_dia._historia(d, 1.0)[-1].wrap(ancho, 0x7FFFFFFF)[1]
    mitad = hoja_dia._historia(d, 0.5)[-1].wrap(ancho, 0x7FFFFFFF)[1]
    c.cierto(mitad / entera < 0.62,
             f"a media letra la tabla ocupa media hoja (salio {mitad / entera:.0%})")


def la_hoja_no_parte_las_palabras_por_la_mitad(c):
    """«SNORKE / L» en la columna de TOUR.

    Pasaba al crecer la letra: ReportLab parte la palabra sin avisar y un codigo de tour
    partido no es un codigo ilegible, es OTRO codigo. Se comprueba la regla y no el
    sintoma: a la escala que la hoja elige, ninguna palabra de ninguna columna puede
    medir mas que su casilla. Con los codigos de verdad del catalogo, que es donde
    viven «CABALGATA» y «SAN JOSECITO».
    """
    import hoja_dia
    from reportlab.lib.units import mm
    from reportlab.pdfbase.pdfmetrics import stringWidth
    from reportlab.lib.pagesizes import A4, landscape
    ancho_hoja, alto_hoja = landscape(A4)

    conn = comun.base_limpia()
    codigos = [f["codigo"] for f in conn.execute(
        "SELECT codigo FROM tour_catalogo ORDER BY codigo")]
    conn.close()
    c.cierto(len(codigos) > 10, "el catalogo trae los codigos de verdad")

    d = _hoja_falsa(len(codigos), tours=0)
    for fila, codigo in zip(d["filas"], codigos):
        fila["tour"] = codigo
        fila["tour_bote"] = "TAMANDUA"
        fila["tour_guia"] = "EXTERNO"
    k, _ = hoja_dia._la_letra_que_cabe(
        d, ancho_hoja - 14 * mm - 12, alto_hoja - 16 * mm - 12)

    for clave, titulo, ancho in hoja_dia.COLUMNAS:
        hueco = ancho * mm - 2 * hoja_dia.MARGEN_CELDA * k
        for fila in d["filas"]:
            for palabra in str(fila.get(clave) or "").split():
                mide = stringWidth(palabra, "Helvetica", hoja_dia.FUENTE * k)
                c.cierto(mide <= hueco,
                         f"«{palabra}» cabe entero en la columna {titulo} "
                         f"({mide:.1f} pt de {hueco:.1f})")


def un_nombre_larguisimo_encoge_la_hoja_en_vez_de_partirlo(c):
    """El techo tiene que MORDER, no solo existir.

    El dia que el lodge invente un tour con un nombre mas largo que la columna, la hoja
    tiene que crecer menos — no partir la palabra. Es lo que convierte la regla en algo
    que se mantiene solo.
    """
    import hoja_dia
    normal = hoja_dia._techo_por_las_palabras(_hoja_falsa(4, tours=1))
    d = _hoja_falsa(4, tours=1)
    d["filas"][0]["tour"] = "CONTRACORRIENTE"
    apretado = hoja_dia._techo_por_las_palabras(d)
    c.cierto(apretado < normal,
             f"un codigo larguisimo baja el techo ({apretado:.2f} vs {normal:.2f})")
    c.cierto(apretado >= hoja_dia.MAS_CHICA,
             "pero nunca por debajo del suelo: eso seria arreglar la columna, no la hoja")


def un_dia_imposible_alarga_el_papel_pero_no_lo_parte(c):
    """El ultimo recurso. No se ha visto un dia asi —el peor de los proximos cuatro
    meses tiene 34 habitaciones— pero si llega, que llegue entero: antes que partir la
    hoja en dos se alarga el papel, que la impresora ajusta sola al folio."""
    import hoja_dia
    import pdfplumber
    from reportlab.lib.pagesizes import A4, landscape
    buf = hoja_dia.pdf(_hoja_falsa(120, tours=10, pesadas=60))
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        c.igual(len(pdf.pages), 1, "120 habitaciones siguen siendo UNA pagina")
        c.cierto(pdf.pages[0].height > landscape(A4)[1],
                 "el papel se alarga en vez de partirse")


# ---------------------------------------------------------------------------
# El resumen de un PERIODO
# ---------------------------------------------------------------------------

def _periodo_de_prueba(dias=7):
    """Un periodo con reservas de verdad, pasadas por el cargador real."""
    import main
    # Se CIERRA la conexion que devuelve base_limpia: en Windows una conexion viva deja
    # el archivo tomado y la siguiente prueba no puede recrear la base.
    comun.base_limpia().close()
    lote = []
    for i in range(dias):
        llega = HOY + datetime.timedelta(days=i)
        lote.append(dict(reserva(
            73000 + i, f"{(i % 20) + 1:02d}", ddmmyy(llega),
            ddmmyy(llega + datetime.timedelta(days=2)), adl=2, chl=i % 2),
            punto_entrada="Sierpe", punto_salida="Drake"))
    cargar(lote, vistas=lote)
    return main._resumen_del_periodo(
        HOY.isoformat(), (HOY + datetime.timedelta(days=dias - 1)).isoformat())


def el_total_del_periodo_es_la_suma_de_sus_dias(c):
    """LA COMPROBACION QUE SOSTIENE TODA LA VISTA DE PERIODO.

    El total sale de sumar el resumen de cada dia, no de una consulta nueva: dos cuentas
    distintas del mismo numero acaban discrepando y entonces nadie sabe cual creer. Y el
    dia a dia se enseña DEBAJO del total justamente para que cualquiera pueda sumarlo con
    el dedo. Si el total no cuadrara con lo que enseña, la pantalla se desmiente sola.
    """
    p = _periodo_de_prueba(7)
    c.igual(p["dias"], 7, "el periodo tiene los dias que se le pidieron")
    c.igual(len(p["por_dia"]), 7, "y enseña uno por uno")
    for campo in ("total_ingresos", "pax_ingresos", "total_salidas", "pax_salidas",
                  "total_desayunos", "pax_desayunos"):
        c.igual(p[campo], sum(x[campo] for x in p["por_dia"]),
                f"«{campo}» del periodo es la suma de los dias")
    c.cierto(p["pax_ingresos"] > 0, "y no es una suma de ceros")


def en_casa_no_se_suma_como_si_fuera_un_total(c):
    """«Cuanta gente hay alojada» es una FOTO de un momento, no un movimiento.

    Sumarla a lo largo de un mes no da «cuantos hubo»: da PAX-NOCHE. Devolverla como
    «total en casa» seria inventar un numero que nadie puede cuadrar con nada — y que
    ademas suena a la respuesta de la pregunta que la gente hace de verdad, que es cual
    fue el dia mas lleno. Las dos cosas se devuelven, cada una con su nombre.
    """
    p = _periodo_de_prueba(7)
    c.cierto("total_en_casa" not in p and "pax_en_casa" not in p,
             "el periodo NO devuelve «en casa» como si fuera un total")
    c.igual(p["pax_noche"], sum(x["pax_en_casa"] for x in p["por_dia"]),
            "pax-noche es la suma de los alojados de cada dia")
    c.igual(p["dia_mas_lleno"]["pax"], max(x["pax_en_casa"] for x in p["por_dia"]),
            "y el dia mas lleno es el MAXIMO, no la suma")


def lo_que_se_repite_cada_dia_se_dice_una_vez(c):
    """Una alergia la trae el huesped mientras esta alojado, asi que sale en el resumen
    de cada uno de sus dias. En un mes la misma persona apareceria cinco veces y la lista
    de cocina dejaria de poder leerse. Se deja una, con los dias que estuvo."""
    import main
    conn = comun.base_limpia()
    llega = HOY
    r = dict(reserva(73500, "08", ddmmyy(llega),
                     ddmmyy(llega + datetime.timedelta(days=4)), adl=2),
             notas="Alergia al maní")
    cargar([r], vistas=[r])
    conn.close()
    p = main._resumen_del_periodo(HOY.isoformat(),
                                  (HOY + datetime.timedelta(days=4)).isoformat())
    suyas = [x for x in p["restricciones_cocina"] if str(x.get("conf_no")) == "73500"]
    c.igual(len(suyas), 1, "la alergia sale UNA vez, no una por dia")
    if suyas:
        c.cierto(suyas[0].get("desde") and suyas[0].get("hasta"),
                 "y dice entre que dias estuvo")


def _dias_de_prueba(cuantos=5):
    dias = []
    for i in range(cuantos):
        d = _hoja_falsa(6 + i, tours=2, pesadas=i % 3)
        d["fecha"] = (HOY + datetime.timedelta(days=i)).isoformat()
        dias.append(d)
    return dias


def un_rango_es_la_misma_hoja_con_una_columna_de_fecha(c):
    """Lo pidio el lodge en dos pasos: «que aplique este mismo formato al rango de
    fechas» y, al decirle que no cabria en una pagina, «no importa que no quede en una
    sola pagina si es por rango, para que se vea a manera de resumen siguiendo el
    formato».

    Asi que es la hoja de siempre —mismas columnas, mismos colores— con una columna de
    FECHA delante y las paginas que hagan falta.
    """
    import hoja_dia
    from openpyxl import load_workbook
    dias = _dias_de_prueba(5)
    d = hoja_dia.definicion_rango(dias)

    c.igual(d["dias"], 5, "el rango sabe cuantos dias abarca")
    c.igual(d["desde"], dias[0]["fecha"], "y entre que fechas va")
    c.igual(d["hasta"], dias[-1]["fecha"], "hasta la ultima")

    paginas, texto = _paginas(hoja_dia.pdf_rango(d))
    c.cierto(paginas >= 1, "sale el PDF")
    for esperado in ("FECHA", "HUÉSPED", "INGRESOS Y SALIDAS", "ACTIVIDADES",
                     "Resumen de Movimientos"):
        c.cierto(esperado in texto, f"con «{esperado}», como la hoja de un dia")
    # Las fechas del rango van DENTRO de la tabla, que es lo que la hace un rango.
    for dia in dias:
        c.cierto(hoja_dia._dmy(dia["fecha"]) in texto,
                 f"el movimiento del {dia['fecha']} esta en la tabla")

    ws = load_workbook(hoja_dia.excel_rango(d)).active
    cabeceras = [ws.cell(row=12, column=i).value
                 for i in range(1, len(hoja_dia.COLUMNAS_RANGO) + 1)]
    c.igual(cabeceras, [col[1] for col in hoja_dia.COLUMNAS_RANGO],
            "el Excel lleva las MISMAS columnas que el PDF, en el mismo orden")


def el_rango_lleva_solo_entradas_y_salidas(c):
    """Lo eligio el lodge entre tres formas, y es lo que convierte esto en un RESUMEN.

    Quien solo esta alojado no aporta nada nuevo cada dia: metiendo sus renglones, un mes
    pasaba de 265 a 608 —de nueve paginas a veinte— para repetir veinte veces la misma
    habitacion. Los dias en que esa gente tiene tour siguen saliendo en su hoja del dia.
    """
    import hoja_dia
    dias = _dias_de_prueba(4)
    en_casa = sum(1 for x in dias for f in x["filas"] if f["estado"] == "EN CASA")
    movimientos = sum(1 for x in dias for f in x["filas"] if f["estado"] != "EN CASA")
    c.cierto(en_casa > 0 and movimientos > 0,
             "los dias de prueba traen de las dos clases, o no se prueba nada")

    d = hoja_dia.definicion_rango(dias)
    c.igual(len(d["filas"]), movimientos, "van todas las entradas y salidas")
    c.cierto(all(f["estado"] != "EN CASA" for f in d["filas"]),
             "y ninguna de quien solo esta alojado")
    c.cierto(all(f.get("fecha") for f in d["filas"]),
             "cada renglon dice de que dia es")
    # Y lo que se deja fuera se sigue contando arriba, que es lo que lo hace un resumen y
    # no un recorte: las noches de huesped no desaparecen.
    c.igual(d["habitaciones_noche"], en_casa,
            "las noches de huesped se cuentan en la cabecera, no se pierden")


def la_cabecera_del_rango_se_repite_en_cada_pagina(c):
    """Una tabla larga en papel sin cabecera repetida es, de la segunda hoja en adelante,
    catorce columnas de cifras sin un titulo que diga cual es cual."""
    import hoja_dia
    import pdfplumber
    # Bastantes dias para que no quepa en una pagina.
    dias = _dias_de_prueba(14)
    buf = hoja_dia.pdf_rango(hoja_dia.definicion_rango(dias))
    buf.seek(0)
    with pdfplumber.open(buf) as pdf:
        c.cierto(len(pdf.pages) > 1, "el rango ocupa varias paginas")
        con_cabecera = sum(1 for p in pdf.pages if "HUÉSPED" in (p.extract_text() or ""))
        c.igual(con_cabecera, len(pdf.pages), "y todas llevan la cabecera")
        pies = sum(1 for p in pdf.pages if "página" in (p.extract_text() or ""))
        c.igual(pies, len(pdf.pages), "y todas van numeradas")


def la_hoja_ya_no_lleva_la_caja_de_alertas(c):
    """La quito el lodge de la hoja que se reparte: es una lista de pendientes que
    resuelve quien coordina en la app, no quien lee la hoja en el muelle.

    Lo que decia NO se pierde de vista: los tours sin guia y sin bote siguen saliendo en
    rojo en la caja de tours, y la pantalla de Resumen sigue mostrando los contadores.
    """
    import hoja_dia
    from openpyxl import load_workbook
    d = _hoja_falsa(6, tours=3)
    _, texto = _paginas(hoja_dia.pdf(d))
    for fuera in ("Alertas / pendientes", "Pendiente", "Corridas sin cubrir",
                  "Habs. sin asignar"):
        c.cierto(fuera not in texto, f"«{fuera}» ya no sale en el papel")
    # Las dos cajas que se quedan, si.
    for queda in ("Resumen de Tours", "Resumen de Movimientos"):
        c.cierto(queda in texto, f"«{queda}» sigue estando")
    # Y el aviso que SI importa en el muelle: un tour sin guia, en su propia casilla.
    c.cierto("SIN ASIGNAR" in texto, "el tour sin guia sigue avisando donde se opera")

    ws = load_workbook(hoja_dia.excel(d)).active
    c.cierto(all(ws.cell(row=1, column=col).value != "Alertas / pendientes"
                 for col in range(1, 15)),
             "y tampoco en el Excel, que tiene que decir lo mismo que el PDF")


def la_hoja_del_dia_sale_en_pdf_y_en_excel(c):
    """De punta a punta, con datos de verdad. Y los DOS formatos de la MISMA definicion:
    el pantallazo que circula por WhatsApp es el que nadie contrasta, asi que no puede
    decir algo distinto del Excel."""
    import hoja_dia
    conn = comun.base_limpia()
    llega = ddmmyy(HOY)
    sale = ddmmyy(HOY + datetime.timedelta(days=3))
    lote = [dict(reserva(700100, "07", llega, sale, adl=2), punto_entrada="Sierpe"),
            dict(reserva(700101, "12", llega, sale, adl=2), punto_entrada="Drake",
                 hora_vuelo_entrada="14:45", vuelo_entrada="RZ1124")]
    cargar(lote, vistas=lote)

    resumen = {
        "ingresos": [{"conf_no": "700100", "room_no": "07",
                      "nombre_principal": "Johnson/Derek", "adl": 2, "chl": 0},
                     {"conf_no": "700101", "room_no": "12",
                      "nombre_principal": "Grimm/Christine", "adl": 2, "chl": 0}],
        "salidas": [], "en_casa": [], "tours": [],
        "puntos": [{"punto": "Sierpe", "detalle": [
            {"tipo": "Entrada", "room_no": "07", "pax": 2, "hora": None,
             "hora_traslado": "11:30 a.m.", "guia": None, "bote": None}]}],
        "total_ingresos": 2, "pax_ingresos": 4, "total_salidas": 0, "pax_salidas": 0,
        "total_en_casa": 2, "pax_en_casa": 4, "pax_desayunos": 4,
    }
    d = hoja_dia.definicion(conn, HOY.isoformat(), resumen)
    conn.close()

    c.igual(len(d["filas"]), 2, "una fila por habitacion")
    # El nombre se escribe como lo escribe el lodge, no como lo guarda el PMS.
    c.cierto(all("/" not in f["huesped"] for f in d["filas"]),
             "el nombre sale legible, no «Apellido/Nombre»")
    c.igual(d["totales_punto"]["Sierpe"]["ENTRA"], 2, "el pax va al muelle que le toca")

    paginas, texto = _paginas(hoja_dia.pdf(d))
    c.igual(paginas, 1, "el PDF es de UNA hoja: es lo que se fotografia")
    for esperado in ("HUÉSPEDES", "INGRESOS Y SALIDAS", "ACTIVIDADES", "IN HOUSE"):
        c.cierto(esperado in texto, f"el PDF trae «{esperado}»")
    # La columna de estado tiene que salir ENTERA. Es la comprobacion que habria
    # cazado el recorte, y la que no se ve mirando si «el PDF se genero».
    c.cierto("ENTRA" in texto, "y el estado sin recortar")

    from openpyxl import load_workbook
    wb = load_workbook(hoja_dia.excel(d))
    ws = wb.active
    cabeceras = [ws.cell(row=12, column=i).value for i in range(1, len(hoja_dia.COLUMNAS) + 1)]
    c.igual(cabeceras, [col[1] for col in hoja_dia.COLUMNAS],
            "el Excel lleva las MISMAS columnas que el PDF, en el mismo orden")


def la_hoja_del_dia_enseña_los_DOS_tours_del_mismo_dia(c):
    """Lo pidio el lodge: «cuando un cliente tiene 2 tours el mismo dia, ejemplo EBT y
    NW, solo se refleja un tour, hay que corregir el resto porque perdemos informacion».

    Es la combinacion normal: el pajareo de las 6 de la manana y la caminata nocturna de
    las 17:45. Quedarse con el primero no da error — da una hoja en la que el segundo
    guia no existe. Medido sobre la base real: nueve reservas con dos tours el mismo dia.

    Y los tres renglones tienen que leerse EN PARALELO: la primera linea de GUIA es la
    del primer tour. Si no, con un guia asignado y otro no, no habria forma de saber a
    cual de los dos le falta.
    """
    import hoja_dia
    conn = comun.base_limpia()
    resumen = {
        "ingresos": [], "salidas": [], "puntos": [],
        "en_casa": [{"conf_no": "810001", "room_no": "08",
                     "nombre_principal": "Johnson/Derek", "adl": 2, "chl": 0}],
        "tours": [
            {"tour_codigo": "NW", "horario_inicio": "17:45", "reservas": "810001",
             "habitaciones": "08", "guia_nombre": "Marvin", "bote_nombre": None},
            {"tour_codigo": "PAJAREO", "horario_inicio": "06:00", "reservas": "810001",
             "habitaciones": "08", "guia_nombre": None, "bote_nombre": None},
        ],
        "total_ingresos": 0, "pax_ingresos": 0, "total_salidas": 0, "pax_salidas": 0,
        "total_en_casa": 1, "pax_en_casa": 2, "pax_desayunos": 2,
    }
    d = hoja_dia.definicion(conn, HOY.isoformat(), resumen)
    conn.close()

    fila = d["filas"][0]
    c.igual(fila["tour"], "PAJAREO\nNW", "salen los dos, y en el orden de la jornada")
    c.igual(fila["tour_guia"], "—\nMarvin",
            "el guia va en el renglon de SU tour, con el hueco marcado")
    c.igual(fila["tour_bote"], "",
            "y sin ningun bote puesto la casilla va vacia, no una columna de guiones")

    # Y que el PDF los dibuje los dos: una celda de texto suelto no parte la linea, asi
    # que el segundo tour se saldria de la casilla sin dar error.
    paginas, texto = _paginas(hoja_dia.pdf(d))
    c.igual(paginas, 1, "sigue siendo de una hoja")
    for esperado in ("PAJAREO", "NW", "Marvin"):
        c.cierto(esperado in texto, f"el PDF trae «{esperado}»")


def _resumen_de_un_dia(conf_sale, conf_entra, hab):
    """Un dia con una habitacion que CAMBIA DE HUESPED: uno sale por Drake y otro entra
    por Sierpe, los dos en el mismo cuarto. Es el caso del 8 de noviembre."""
    return {
        "ingresos": [{"conf_no": conf_entra, "room_no": hab,
                      "nombre_principal": "Llega/Marta", "adl": 2, "chl": 0}],
        "salidas": [{"conf_no": conf_sale, "room_no": hab,
                     "nombre_principal": "SeVa/Pedro", "adl": 2, "chl": 0}],
        "en_casa": [], "tours": [],
        "puntos": [
            {"punto": "Drake", "detalle": [
                {"tipo": "Salida", "conf_no": conf_sale, "room_no": hab, "pax": 2,
                 # La hora del VUELO es las 9:10; el bote sale DOS HORAS antes.
                 "hora": "9:10 a.m.", "hora_traslado": "7:10 a.m.",
                 "vuelo": "RZ5759", "guia": None, "bote": None}]},
            {"punto": "Sierpe", "detalle": [
                {"tipo": "Entrada", "conf_no": conf_entra, "room_no": hab, "pax": 2,
                 "hora": None, "hora_traslado": "11:30 a.m.",
                 "vuelo": None, "guia": None, "bote": None}]},
        ],
        "total_ingresos": 1, "pax_ingresos": 2, "total_salidas": 1, "pax_salidas": 2,
        "total_en_casa": 0, "pax_en_casa": 0, "pax_desayunos": 2,
    }


def el_horario_de_la_hoja_es_el_del_traslado_no_el_del_vuelo(c):
    """Lo pidio el lodge y lo vio en la hoja del 8 de noviembre.

    HORARIO es la hora a la que el huesped SE MUEVE, que es lo unico que el staff puede
    ejecutar: por Sierpe el bote sale a su hora fija y por Drake sale DOS HORAS ANTES del
    vuelo. Poniendo la del vuelo, la hoja mandaba al muelle a las 9:10 a gente cuyo bote
    salia a las 7:10 — y no daba ningun error, daba una hora creible y equivocada.
    """
    import hoja_dia
    conn = comun.base_limpia()
    d = hoja_dia.definicion(conn, HOY.isoformat(),
                            _resumen_de_un_dia("820001", "820002", "04"))
    conn.close()
    sale = next(f for f in d["filas"] if f["estado"] == "SALE")
    c.igual(sale["horario"], "7:10 a.m.", "el horario es el del bote")
    c.cierto("RZ5759" in sale["notas"], "el numero del vuelo no se pierde: va en notas")
    # LA HORA DEL AVION VUELVE A NOTAS, y con la palabra «avion» delante. El lodge la
    # quito en noviembre y la volvio a pedir: «habiamos eliminado que en el numero de
    # vuelo a la par apareciera la hora real del vuelo, volvamos a agregarlo».
    #
    # El motivo por el que se habia quitado sigue siendo cierto —en HORARIO va la del
    # BOTE (7:10) y al lado aparece la del AVION (9:10), dos horas distintas en el mismo
    # renglon— asi que lo que se fija aqui es la parte que impide confundirlas: la del
    # avion va DICIENDO que es del avion. Sin esa palabra son dos cifras sueltas.
    c.cierto("9:10" in sale["notas"], "la hora del avion esta")
    c.cierto("avión 9:10" in sale["notas"] or "avion 9:10" in sale["notas"],
             f"y dice de QUE es esa hora (notas: «{sale['notas']}»)")


def el_titular_no_desaparece_de_su_propio_renglon(c):
    """EL FALLO QUE EL LODGE VIO con el grupo que entraba el 18 de diciembre: en la hoja,
    las habitaciones dobles salian con el nombre del ACOMPAÑANTE y sin el del titular.

    Medido contra Opera: la habitacion 12 es de Lawrence Portnoy y la hoja decia
    «PORTNOY/ALEX»; la 13 es de Jennifer Gibbens y decia «CLARK/THOMAS». Las sencillas
    salian bien, que es lo que hacia dificil de ver el fallo.

    POR QUE PASABA. Hay DOS fuentes de rooming y no significan lo mismo:

      · el del PDF    — lista a TODO el cuarto, titular incluido.
      · el de Opera   — son los `accompanyGuests`, o sea los OTROS.

    La hoja escribia solo el rooming cuando lo habia, lo que es correcto para la primera
    fuente y borra al titular con la segunda. Y de paso, el «Apellido/Nombre» solo se
    daba vuelta para el titular, asi que el acompañante salia con la barra puesta.
    """
    import hoja_dia
    conn = comun.base_limpia()
    try:
        cur = conn.cursor()
        # El rooming cuelga de la reserva, asi que las reservas van primero.
        for conf, hab, titular, adl in (("870001", "12", "Portnoy/Lawrence", 2),
                                        ("870002", "13", "Johnson/Derek", 2),
                                        ("870003", "17", "Werner/Nick", 1)):
            cur.execute(
                "INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, "
                "adl, chl, res_status) VALUES (?,?,?,?,?,0,'POR INGRESAR')",
                (conf, hab, titular, ddmmyy(HOY), adl))
        # 870001 — como lo entrega OPERA: el rooming trae SOLO al acompañante.
        cur.execute("INSERT INTO huesped (conf_no, nombre_completo) VALUES (?,?)",
                    ("870001", "Portnoy/Alex"))
        # 870002 — como lo entrega el PDF: el rooming trae al titular TAMBIEN, y escrito
        # al derecho. No se puede repetir en la casilla por venir dos veces.
        for n in ("Derek Johnson", "Andrea Ogg"):
            cur.execute("INSERT INTO huesped (conf_no, nombre_completo) VALUES (?,?)",
                        ("870002", n))
        conn.commit()
    except Exception:
        conn.close()
        raise

    resumen = {
        "ingresos": [
            {"conf_no": "870001", "room_no": "12",
             "nombre_principal": "Portnoy/Lawrence", "adl": 2, "chl": 0},
            {"conf_no": "870002", "room_no": "13",
             "nombre_principal": "Johnson/Derek", "adl": 2, "chl": 0},
            {"conf_no": "870003", "room_no": "17",
             "nombre_principal": "Werner/Nick", "adl": 1, "chl": 0},
        ],
        "salidas": [], "en_casa": [], "tours": [], "puntos": [],
        "total_ingresos": 3, "pax_ingresos": 5, "total_salidas": 0, "pax_salidas": 0,
        "total_en_casa": 0, "pax_en_casa": 0, "pax_desayunos": 5,
    }
    try:
        d = hoja_dia.definicion(conn, HOY.isoformat(), resumen)
    finally:
        # Cerrarla SIEMPRE: en Windows, una conexion que queda abierta por una excepcion
        # bloquea el archivo y hace fallar a las pruebas siguientes con WinError 32, por
        # un motivo que no tiene nada que ver con ellas.
        conn.close()
    por_hab = {f["hab"]: f["huesped"] for f in d["filas"]}

    c.igual(por_hab.get("12"), "LAWRENCE PORTNOY Y ALEX PORTNOY",
            "el titular va primero y el acompañante detras, los dos dados vuelta")
    c.cierto("/" not in (por_hab.get("12") or ""),
             "y ningun nombre se imprime con la barra de Opera")
    c.igual(por_hab.get("13"), "DEREK JOHNSON Y ANDREA OGG",
            "con el rooming del PDF sale igual que siempre: el titular NO se repite")
    c.igual(por_hab.get("17"), "NICK WERNER", "una sencilla sigue saliendo igual")

    # LOS CASOS SUELTOS de la funcion, que es la que comparten la hoja y el enlace del spa.
    c.igual(hoja_dia._nombre_legible(["Portnoy/Alex"], "Portnoy/Lawrence",
                                     mayusculas=False),
            "Lawrence Portnoy Y Alex Portnoy".replace(" Y ", " y "),
            "en minusculas, para la pagina que lee el huesped")
    # El mismo huesped escrito de las dos formas no sale dos veces.
    c.igual(hoja_dia._nombre_legible(["Derek Johnson"], "Johnson/Derek"),
            "DEREK JOHNSON", "«Johnson/Derek» y «Derek Johnson» son el mismo")
    c.igual(hoja_dia._nombre_legible(["JOHNSON/DEREK"], "Johnson/Derek"),
            "DEREK JOHNSON", "ni aunque cambien las mayusculas")
    # Sin nombre en Opera: si hay alguien de verdad, el marcador no se escribe al lado.
    c.igual(hoja_dia._nombre_legible(["Ogg/Andrea"], "(sin nombre en Opera)"),
            "ANDREA OGG", "el marcador no estorba cuando hay un nombre de verdad")
    c.igual(hoja_dia._nombre_legible([], "(sin nombre en Opera)"),
            "(SIN NOMBRE EN OPERA)",
            "pero si no hay ninguno se dice, en vez de dejar la casilla vacia")
    c.igual(hoja_dia._nombre_legible([], ""), "", "sin nada, nada")


def el_grupo_NH_no_sale_con_los_nombres_duplicados(c):
    """LO REPORTO EL LODGE: «en la previsualizacion del dia, los nombres del grupo
    declarado como NH se duplican».

    La agencia escribe el rooming en Opera con el codigo del grupo delante
    —«NH-Jennifer Wall Gibbens»— y ese rooming nombra a TODO el cuarto, titular incluido.
    La hoja escribia siempre al titular primero y luego el rooming quitando repetidos,
    pero no lo reconocia dentro: ni con el codigo pegado, ni con el segundo nombre que
    la reserva no trae. Salia «JENNIFER GIBBENS Y NH-JENNIFER WALL GIBBENS Y NH-THOMAS
    HIRAM CLARK» para un cuarto de dos.

    Lo mismo, sin grupo, con un apodo («Libby» en la reserva, «Elizabeth» en la lista) o
    con quien reservo y no viaja. Medido en la base del lodge: 169 renglones con mas
    nombres que pax.

    Los datos van guardados COMO ESTABAN, con el codigo puesto, y se pasa por la
    migracion del arranque: es el camino de produccion, donde esas filas ya existen.
    """
    import hoja_dia
    import init_db
    import nombres_huesped as nh
    conn = comun.base_limpia()
    casos = (
        # conf, hab, titular, adl, rooming guardado
        ("871001", "13", "Gibbens/Jennifer", 2,
         ["NH-Jennifer Wall Gibbens", "NH-Thomas Hiram Clark"]),
        ("871002", "08", "Azevedo/Susan Jean", 2,
         ["GW-Susan Jean Azevedo", "GW-Hollis Mannear Nicholson"]),
        ("871003", "19", "Lannigan/Deborah", 1, ["NH-Deborah Ann Lannigan"]),
        ("871004", "11", "Penman/Libby", 2, ["Elizabeth Jane Penman", "Michael Ace Hudson"]),
        ("871005", "24", "Kriegler/Lauren", 2, ["Blakely Kriegler", "Graham Kriegler"]),
        # Lo que NO debe cambiar: Opera con SOLO el acompañante, y un nombre con guion.
        ("871006", "12", "Portnoy/Lawrence", 2, ["Portnoy/Alex"]),
        ("871007", "25", "Moyer/David", 2, ["DAVID MOYER", "HAI-TOH LIM"]),
        ("871008", "21", "Koelbl/Lisa", 2, ["Lisa-Marie Koelbl", "Jonas Koelbl"]),
    )
    try:
        for conf, hab, titular, adl, rooming in casos:
            conn.execute(
                "INSERT INTO reserva (conf_no, room_no, nombre_principal, arr_date, "
                "adl, chl, res_status) VALUES (?,?,?,?,?,0,'POR INGRESAR')",
                (conf, hab, titular, ddmmyy(HOY), adl))
            for n in rooming:
                conn.execute("INSERT INTO huesped (conf_no, nombre_completo) VALUES (?,?)",
                             (conf, n))
        conn.commit()
    finally:
        conn.close()

    resumen = {"ingresos": [{"conf_no": conf, "room_no": hab, "nombre_principal": tit,
                             "adl": adl, "chl": 0} for conf, hab, tit, adl, _ in casos],
               "salidas": [], "en_casa": [], "tours": [], "puntos": [],
               "total_ingresos": len(casos), "pax_ingresos": 15, "total_salidas": 0,
               "pax_salidas": 0, "total_en_casa": 0, "pax_en_casa": 0,
               "pax_desayunos": 15}

    def hoja():
        conn = comun.conexion()
        try:
            return {f["hab"]: f["huesped"]
                    for f in hoja_dia.definicion(conn, HOY.isoformat(), resumen)["filas"]}
        finally:
            conn.close()

    esperado = {
        "13": "JENNIFER GIBBENS Y THOMAS HIRAM CLARK",
        "08": "SUSAN JEAN AZEVEDO Y HOLLIS MANNEAR NICHOLSON",
        "19": "DEBORAH LANNIGAN",
        "11": "ELIZABETH JANE PENMAN Y MICHAEL ACE HUDSON",
        "24": "BLAKELY KRIEGLER Y GRAHAM KRIEGLER",
        "12": "LAWRENCE PORTNOY Y ALEX PORTNOY",
        "25": "DAVID MOYER Y HAI-TOH LIM",
        "21": "LISA KOELBL Y JONAS KOELBL",
    }
    explicacion = {
        "13": "el grupo NH: Jennifer una vez, sin el codigo, aunque la reserva la nombre corta",
        "08": "el codigo GW tampoco duplica al titular",
        "19": "una sencilla del grupo sale con un solo nombre",
        "11": "el apodo: el rooming ya nombra a los dos, el titular no se agrega aparte",
        "24": "quien reservo y no viaja no aparece: el cuarto es de los otros dos",
        "12": "Opera con SOLO el acompañante: el titular sigue yendo primero",
        "25": "un nombre con guion de verdad no se toca",
        "21": "ni el guion de un nombre compuesto",
    }
    # ANTES de la migracion: la hoja tiene que salir bien aunque las filas viejas aun
    # lleven el codigo puesto.
    antes = hoja()
    for hab, txt in esperado.items():
        c.igual(antes.get(hab), txt, f"hab. {hab}: {explicacion[hab]}")
    c.cierto(not any("NH-" in (t or "") or "GW-" in (t or "") for t in antes.values()),
             "ningun renglon lleva el codigo del grupo")
    for hab, txt in antes.items():
        pax = next(a for _, h, _, a, _ in casos if h == hab)
        c.cierto(len(txt.split(" Y ")) <= pax, f"hab. {hab}: no mas nombres que pax")

    # Y DESPUES: la migracion limpia lo guardado y la hoja dice lo mismo.
    init_db.init_db(reset=False)
    conn = comun.conexion()
    try:
        guardados = [r[0] for r in conn.execute(
            "SELECT nombre_completo FROM huesped WHERE conf_no LIKE '8710%'")]
    finally:
        conn.close()
    c.cierto("Jennifer Wall Gibbens" in guardados and
             not any(g.startswith(("NH-", "GW-")) for g in guardados),
             "la migracion quita el codigo de lo ya guardado")
    c.cierto("HAI-TOH LIM" in guardados and "Lisa-Marie Koelbl" in guardados,
             "y deja los nombres con guion como estaban")
    c.igual(hoja(), antes, "la hoja dice lo mismo despues de migrar")

    # La regla, suelta.
    c.igual(nh.limpiar("GRUPO-Andres Zuñiga Barrantes"), "Andres Zuñiga Barrantes",
            "otro codigo de grupo, tambien")
    c.igual(nh.limpiar("Jörn-Oliver Menzel"), "Jörn-Oliver Menzel",
            "un nombre compuesto con acento no se confunde con un codigo")
    c.igual(hoja_dia._nombre_legible(["Derek Johnson"], "Johnson/Derek", pax=2),
            "DEREK JOHNSON", "con un solo nombre conocido en una doble, no se inventa otro")


def una_habitacion_que_cambia_de_huesped_no_mezcla_sus_horas(c):
    """EL FALLO QUE EL LODGE VIO: la habitacion 04 del 8 de noviembre salia con su vuelo
    de las 9:10 en las notas y las 11:30 del OTRO huesped en el horario.

    La hoja emparejaba cada movimiento de muelle con su fila por numero de HABITACION, y
    el numero de habitacion se reutiliza: el dia que un cuarto cambia de huesped, el que
    se va y el que llega tienen el mismo, y la fila del que se va era la ultima en
    quedarse con el cuarto. Se queda con los datos de los dos y el otro renglon, vacio.
    Ninguna de las dos mitades da error.
    """
    import hoja_dia
    conn = comun.base_limpia()
    d = hoja_dia.definicion(conn, HOY.isoformat(),
                            _resumen_de_un_dia("820010", "820011", "04"))
    conn.close()
    por_conf = {f["conf_no"]: f for f in d["filas"]}
    c.igual(len(d["filas"]), 2, "son DOS renglones, uno por reserva")

    sale = por_conf["820010"]
    entra = por_conf["820011"]
    c.igual(sale["horario"], "7:10 a.m.", "el que sale lleva su propia hora")
    c.igual(sale["drake"], 2, "y su propio muelle")
    c.igual(sale["sierpe"], "", "no el del otro")
    c.igual(entra["horario"], "11:30 a.m.", "el que entra lleva la suya")
    c.igual(entra["sierpe"], 2, "y su muelle")
    c.igual(entra["notas"], "", "sin el vuelo del que se va pegado")
    c.cierto("RZ5759" in sale["notas"], "el vuelo queda en el renglon de quien vuela")


def la_hoja_del_dia_deja_fuera_las_notas_de_plata(c):
    """«En la parte de notas solo colocar notas relevantes (no tarifas, no upgrades, no
    negociaciones)». La columna corta a 110 caracteres, asi que la factura por delante se
    come el renglon y tapa lo que habia que hacer."""
    import hoja_dia
    conn = comun.base_limpia()
    resumen = {
        "ingresos": [], "salidas": [
            {"conf_no": "810002", "room_no": "18", "nombre_principal": "Grimm/Ann",
             "adl": 2, "chl": 0,
             "nota_salida": ("se agrega adicional Sirena $772.92 facturar a la agencia "
                             "Para el vuelo de salida deben estar registrando a las "
                             "13:45 PM, favor indicar salida del Lodge.")}],
        "en_casa": [], "tours": [], "puntos": [],
        "total_ingresos": 0, "pax_ingresos": 0, "total_salidas": 1, "pax_salidas": 2,
        "total_en_casa": 0, "pax_en_casa": 0, "pax_desayunos": 2,
    }
    d = hoja_dia.definicion(conn, HOY.isoformat(), resumen)
    conn.close()

    notas = d["filas"][0]["notas"]
    c.cierto("772.92" not in notas and "facturar" not in notas, "la factura no sale")
    c.cierto("13:45" in notas,
             "pero la hora a la que tiene que registrarse para el vuelo SI")


def las_alertas_de_opera_no_salen_en_la_hoja_del_dia(c):
    """Lo pidio el lodge: «en las reservas se refleja la alerta en la ficha tecnica, lo
    que esta bien, pero tambien en las notas de la previsualizacion; eliminemos estas
    notas de alerta, que solo aparezcan notas reales».

    Revierte lo de noviembre (reserva 600382440), que las metio con un «AVISO:» delante.

    LA TRAMPA ES LA SEGUNDA PUERTA. El texto de la alerta tambien se suma a las notas de
    la reserva —para los detectores de amenidades— y el repartidor de frases manda a la
    nota de INGRESO las que dicen «llegada» o «check in». Quitar solo el «AVISO:» dejaba
    esas frases saliendo igual, sin marca. Por eso aqui la alerta habla de la llegada.
    """
    import hoja_dia
    import main
    USUARIO = {"usuario": "pruebas", "rol": "ADMIN"}

    import alertas_opera

    conn = comun.base_limpia()
    llega = HOY
    alertas = [
        {"codigo": "FRONT_DESK", "para_cocina": False,
         "texto": "ATENCION FRONT DESK: LOS CLIENTES DEJAN EL EQUIPAJE EN "
                  "PICOLINA, RECOGERLO EL 15"},
        {"codigo": "FRONT_DESK", "para_cocina": False,
         "texto": "A su llegada cobrar saldo pendiente. El capitan es Dago"}]
    # COMO LO HACE opera_mapeo.incorporar_detalle: el texto de las alertas se suma a las
    # notas de la reserva antes de repartirlas por frases.
    r = dict(reserva(74010, "17", ddmmyy(llega),
                     ddmmyy(llega + datetime.timedelta(days=3)), adl=2),
             notas=("Celebran aniversario, poner flores en la habitacion.\n"
                    + alertas_opera.texto_para_amenidades(alertas)),
             alertas_opera=alertas)
    cargar([r], vistas=[r])

    # Que la puerta trasera exista de verdad en la prueba: el texto de la alerta tiene
    # que haber llegado a la nota de ingreso de la reserva.
    nota_ingreso = conn.execute("SELECT nota_ingreso FROM reserva WHERE conf_no = '74010'"
                                ).fetchone()[0] or ""
    c.cierto("cobrar saldo" in nota_ingreso.lower(),
             "la frase de la alerta SI cae en la nota de ingreso (la puerta trasera)")

    d = hoja_dia.definicion(conn, HOY.isoformat(), main._datos_del_resumen(HOY.isoformat()))
    fila = next((f for f in d["filas"] if str(f["conf_no"]) == "74010"), None)
    c.cierto(fila, "la reserva esta en la hoja")
    if fila:
        casilla = hoja_dia.nota_de_la_fila(fila)
        c.cierto("AVISO" not in casilla, "no sale ningun «AVISO:»")
        c.cierto("PICOLINA" not in casilla.upper(), "ni la primera alerta")
        c.cierto("cobrar saldo" not in casilla.lower(),
                 "ni la frase de la alerta que se colaba por la nota de ingreso")
        c.cierto("Dago" not in casilla, "ni el resto de esa alerta")

    # LO QUE SI SIGUE: la alerta en la ficha de la reserva, que es donde el lodge la
    # quiere, y en la vista previa con sus notas a mano.
    ficha = main.detalle_reserva("74010", user=USUARIO)
    textos = " ".join(str(a.get("mensaje") or a) if isinstance(a, dict) else str(a)
                      for a in ficha.get("alertas_opera") or [])
    c.cierto("PICOLINA" in textos.upper(), "la alerta sigue en la ficha de la reserva")

    notas = main.notas_hoja_leer(HOY.isoformat(), user=USUARIO)
    auto = next((f["auto"] for f in notas["filas"] if str(f["conf_no"]) == "74010"), "")
    c.cierto("PICOLINA" not in (auto or "").upper() and "AVISO" not in (auto or ""),
             "y el panel de notas de la vista previa tampoco la trae")

    paginas, texto = _paginas(hoja_dia.pdf(d))
    c.cierto("PICOLINA" not in texto.upper(), "ni el PDF impreso")
    conn.close()


def una_nota_real_que_no_es_alerta_sigue_saliendo(c):
    """Para cualquier protección, la prueba de como se esquiva — o aqui, de cuanto se
    lleva de mas. Quitar las frases de la alerta no puede comerse la nota real del
    huesped, ni una frase que solo se PARECE."""
    import hoja_dia
    alertas = ["Cobrar saldo pendiente de $250 al llegar"]
    nota = ("Llegan en el vuelo de la tarde. Cobrar saldo pendiente de $250 al llegar. "
            "Cobrar el spa al salir.")
    queda = hoja_dia._sin_frases_de_alerta(nota, alertas)
    c.cierto("vuelo de la tarde" in queda, "la nota real se queda")
    c.cierto("spa al salir" in queda, "y una frase parecida pero distinta, tambien")
    c.cierto("$250" not in queda, "solo se va la frase de la alerta")
    c.igual(hoja_dia._sin_frases_de_alerta(nota, None), nota, "sin alertas no toca nada")
    # Una nota real SIN punto final, con la alerta sumada en el renglon siguiente como lo
    # hace la carga de Opera: no se pegan en una sola frase.
    pegada = "Llegan con un bebe\nCobrar saldo pendiente de $250 al llegar"
    c.igual(hoja_dia._sin_frases_de_alerta(pegada, alertas), "Llegan con un bebe",
            "la nota real sin punto se queda y la alerta se va")
    c.igual(hoja_dia._sin_frases_de_alerta("COBRAR SALDO PENDIENTE DE $250 AL LLEGAR.",
                                           alertas), None,
            "y se reconoce aunque cambien las mayusculas")


def lo_del_check_in_sale_el_dia_del_check_in_y_no_toda_la_estadia(c):
    """Lo pidio el lodge con una foto de la hoja: la 17, EN CASA, arrastrando los dos
    avisos de su llegada —«dejan el equipaje en Picolina», «el transporte llega entre 1 y
    1:30»— tres dias despues de haber llegado. «Solo aplican para el check in, ya no es
    necesario verlas los demas dias de estadia.»

    Y no es solo ruido: una hoja que repite cuatro dias lo mismo enseña a no leer esa
    columna, y el dia que ahi ponga algo que si hay que hacer, nadie lo va a mirar.

    EL MISMO PROBLEMA TENIA LA NOTA DE LA RESERVA. La casilla era «nota_salida o
    nota_ingreso», asi que en los dias de EN CASA —donde no hay nota de salida— caia la
    del check-in, repetida cada dia.
    """
    import hoja_dia
    import main

    conn = comun.base_limpia()
    llego = HOY - datetime.timedelta(days=2)
    r = dict(reserva(74020, "17", ddmmyy(llego),
                     ddmmyy(HOY + datetime.timedelta(days=2)), adl=2,
                     estado="EN CASA"),
             notas="Dejan el equipaje en la oficina de Picolina, recogerlo el 15",
             alertas_opera=[{"codigo": "FRONT_DESK", "para_cocina": False,
                             "texto": "El transporte llega entre 1 y 1:30 pm"}])
    cargar([r], vistas=[r])

    def casilla(dia):
        d = hoja_dia.definicion(conn, dia.isoformat(),
                                main._datos_del_resumen(dia.isoformat()))
        fila = next((f for f in d["filas"] if str(f["conf_no"]) == "74020"), None)
        return (fila or {}).get("estado"), hoja_dia.nota_de_la_fila(fila or {})

    estado_llegada, texto_llegada = casilla(llego)
    c.igual(estado_llegada, "ENTRA", "el dia que llega, su renglon dice ENTRA")
    # Las alertas de Opera ya no van en la hoja NINGUN dia (lo pidio el lodge despues):
    # ver las_alertas_de_opera_no_salen_en_la_hoja_del_dia.
    c.cierto("transporte llega" not in texto_llegada,
             "ni el dia de llegada sale la alerta de Opera")

    estado_hoy, texto_hoy = casilla(HOY)
    c.igual(estado_hoy, "EN CASA", "dos dias despues solo esta alojado")
    c.cierto("transporte llega" not in texto_hoy,
             "y el aviso del check-in YA NO sale")
    c.cierto("Picolina" not in texto_hoy,
             "ni la nota de la llegada, que es lo mismo repetido")

    # Lo que SI tiene que seguir saliendo cada dia: lo que se escribio a mano para ESE
    # dia en la vista previa. Es la salida para avisar algo a quien esta alojado.
    import notas_hoja
    conn.close()
    conn = comun.conexion()
    notas_hoja.guardar_varias(conn, HOY.isoformat(),
                              filas={"74020": "Hoy cambian de habitacion"},
                              usuario="pruebas")
    conn.close()
    conn = comun.conexion()
    _, con_mano = casilla(HOY)
    c.cierto("cambian de habitacion" in con_mano,
             "la nota escrita a mano para hoy si sale hoy")
    conn.close()


def una_nota_larga_no_empuja_fuera_el_vuelo_ni_el_BT(c):
    """EL ORDEN DE LA CASILLA ES UNA REGLA, no una preferencia.

    Antes, la casilla era una cadena a la que cada cosa se pegaba por detras y el dibujo
    cortaba a 110 caracteres el resultado: una nota larga de Opera empujaba fuera el
    VUELO y el BT, que son los dos datos que alguien tiene que ejecutar a una hora. Es la
    misma leccion que notas.py: la plata no solo sobra, desplaza.
    """
    import hoja_dia

    fila = {
        "vuelo": "VUELO RZ1116 · avión 9:10",
        "bt": "BT 11:00 · Dorado / Willy",
        "nota_opera": "y" * 400,
    }
    casilla = hoja_dia._componer_nota(fila)
    c.cierto("VUELO RZ1116" in casilla, "el vuelo sobrevive a una nota larga")
    c.cierto("avión 9:10" in casilla, "con su hora de avion")
    c.cierto("BT 11:00" in casilla, "y el BT tambien")
    c.cierto(casilla.index("VUELO") < casilla.index("yyy"),
             "y la nota libre de Opera va la ultima, que es la que se recorta")
    c.cierto(casilla.count("y") <= hoja_dia.TOPE_NOTA_AUTO + 2,
             "y se recorta a su tope")
    # Un «avisos» que llegara por error ya no se imprime.
    c.cierto("AVISO" not in hoja_dia._componer_nota(dict(fila, avisos=["COBRAR $678"])),
             "las alertas no entran a la casilla aunque vengan en la fila")


def la_hoja_se_mira_como_imagen_porque_android_no_dibuja_el_pdf(c):
    """ANDROID NO DIBUJA UN PDF DENTRO DE UN MARCO.

    En vez del documento pone un recuadro gris con el nombre del archivo y un boton
    «Abrir» que se lo pasa al gestor de descargas. El lodge lo reporto dos veces con una
    foto de la pantalla: primero la tarjeta de cocina y despues la hoja de operacion en
    la tablet. En iPhone y en computadora si se ve, y por eso las dos veces paso la
    primera vuelta.

    SE RASTERIZA EL PDF, NO SE VUELVE A DIBUJAR. Dibujar la hoja dos veces —una para el
    papel y otra para la pantalla— es garantizar que algun dia digan cosas distintas, y
    aqui lo que diferiria serian horas de bote y notas de operacion. La imagen ES el PDF,
    fotografiado: por eso sale de la misma funcion que ya usa la tarjeta de cocina.
    """
    import exports
    import hoja_dia
    import main
    from PIL import Image

    d = _hoja_falsa(20, tours=3, pesadas=2)
    imagen, total = exports.pagina_en_imagen(hoja_dia.pdf(d))
    c.igual(total, 1, "la hoja de un dia es una sola pagina")
    foto = Image.open(imagen)
    c.cierto(foto.width > 2000, f"sale nitida para ampliarla ({foto.width} px de ancho)")
    c.cierto(foto.width > foto.height, "y apaisada, como el papel")
    peso = len(imagen.getvalue()) // 1024
    c.cierto(peso < 600, f"y liviana para el internet del lodge ({peso} KB)")

    # La respuesta se sirve para MIRARLA, no para bajarla, y dice cuantas paginas hay.
    resp = main._hoja_en_imagen(hoja_dia.pdf(d), "operacion-x", 1)
    c.igual(resp.media_type, "image/png", "se sirve como imagen")
    c.igual(resp.headers.get("x-paginas"), "1", "diciendo cuantas paginas tiene")
    c.cierto("inline" in (resp.headers.get("content-disposition") or ""),
             "y para enseñarla dentro de la pantalla, no para descargarla")

    # UN PERIODO OCUPA VARIAS, y cada una tiene que poder pedirse por separado: es lo que
    # deja pasar de pagina en el visor y lo que permite imprimirlas todas.
    dias = _dias_de_prueba(30)
    pdf = hoja_dia.pdf_rango(hoja_dia.definicion_rango(dias))
    una, cuantas = exports.pagina_en_imagen(pdf, 1)
    c.cierto(cuantas > 1, f"la hoja de 30 dias ocupa varias paginas ({cuantas})")
    dos, _ = exports.pagina_en_imagen(pdf, 2)
    c.cierto(una.getvalue() != dos.getvalue(), "y cada pagina es distinta")
    # Pedir una que no existe no revienta: da la ultima. Una pantalla que se equivoque
    # de numero tiene que enseñar algo, no un error.
    fuera, _ = exports.pagina_en_imagen(pdf, 999)
    ultima, _ = exports.pagina_en_imagen(pdf, cuantas)
    c.igual(fuera.getvalue(), ultima.getvalue(),
            "y pedir una pagina que no existe da la ultima, no un error")


def un_area_inventada_se_rechaza(c):
    conn = comun.base_limpia()
    try:
        areas.construir("no-existe", conn, HOY.isoformat(), HOY.isoformat())
        c.cierto(False, "un area desconocida tiene que rebotar")
    except ValueError:
        c.ok += 1
    conn.close()


PRUEBAS = [
    todas_las_areas_caben_en_una_hoja,
    todas_las_areas_caben_tambien_por_dia,
    un_periodo_sin_nada_no_revienta,
    el_formato_es_el_mismo_por_dia_y_por_mes,
    todas_las_areas_tienen_la_misma_estructura,
    el_pdf_y_el_excel_salen_de_la_misma_definicion,
    el_excel_guarda_numeros_no_texto,
    los_informes_salen_en_ingles,
    los_meses_y_los_estados_van_en_ingles,
    un_mes_se_compara_con_el_mes_anterior,
    la_tendencia_se_adapta_al_largo_del_periodo,
    ninguna_tendencia_sale_entera_en_cero,
    las_etiquetas_caben_en_su_casilla,
    las_cortesias_se_cuentan_no_se_valoran,
    la_ocupacion_usa_el_mismo_total_que_la_pantalla,
    el_spa_si_entra_en_el_informe,
    el_total_del_periodo_es_la_suma_de_sus_dias,
    en_casa_no_se_suma_como_si_fuera_un_total,
    lo_que_se_repite_cada_dia_se_dice_una_vez,
    un_rango_es_la_misma_hoja_con_una_columna_de_fecha,
    el_rango_lleva_solo_entradas_y_salidas,
    la_cabecera_del_rango_se_repite_en_cada_pagina,
    la_hoja_ya_no_lleva_la_caja_de_alertas,
    la_hoja_del_dia_cabe_en_el_ancho,
    la_hoja_del_dia_cabe_SIEMPRE_en_una_pagina,
    la_letra_de_la_hoja_se_adapta_al_dia,
    el_renglon_de_la_hoja_encoge_con_la_letra,
    la_hoja_no_parte_las_palabras_por_la_mitad,
    un_nombre_larguisimo_encoge_la_hoja_en_vez_de_partirlo,
    un_dia_imposible_alarga_el_papel_pero_no_lo_parte,
    la_hoja_del_dia_sale_en_pdf_y_en_excel,
    la_hoja_del_dia_enseña_los_DOS_tours_del_mismo_dia,
    el_horario_de_la_hoja_es_el_del_traslado_no_el_del_vuelo,
    el_titular_no_desaparece_de_su_propio_renglon,
    el_grupo_NH_no_sale_con_los_nombres_duplicados,
    una_habitacion_que_cambia_de_huesped_no_mezcla_sus_horas,
    la_hoja_del_dia_deja_fuera_las_notas_de_plata,
    las_alertas_de_opera_no_salen_en_la_hoja_del_dia,
    una_nota_real_que_no_es_alerta_sigue_saliendo,
    lo_del_check_in_sale_el_dia_del_check_in_y_no_toda_la_estadia,
    una_nota_larga_no_empuja_fuera_el_vuelo_ni_el_BT,
    la_hoja_se_mira_como_imagen_porque_android_no_dibuja_el_pdf,
    un_area_inventada_se_rechaza,
]


if __name__ == "__main__":
    sys.exit(comun.correr("informes", PRUEBAS))
