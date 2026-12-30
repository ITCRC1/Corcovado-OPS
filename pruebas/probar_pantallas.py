"""Fija que el menú de la interfaz y los permisos del servidor sigan alineados.

POR QUÉ ESTA SUITE. La interfaz resuelve cada pantalla por POSICIÓN: el índice del botón
del menú es el que elige su permiso (`CLAVE_PANTALLA`), su filtro
(`FILTRO_DE_PANTALLA`), su cargador (`cargadoresPantalla`) y si se refresca sola
(`PANTALLAS_QUE_SE_REFRESCAN`). Son cinco listas que tienen que decir lo mismo en el
mismo orden, más la lista de permisos del servidor (`auth.PANTALLAS`).

Desalinearlas NO da ningún error: abre la pantalla equivocada, o esconde un botón a quien
sí tiene permiso. El propio código lo advierte en un comentario y menciona un verificador
que no estaba en el repositorio; esto es ese verificador, escrito para que corra solo.

Se lee el HTML como texto a propósito. Ejecutarlo haría falta un navegador, y lo que hay
que comprobar es justamente lo que está escrito en el archivo.
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INDEX = os.path.join(RAIZ, "frontend", "index.html")


def _html():
    with open(INDEX, encoding="utf-8") as f:
        return f.read()


def _sin_comentarios(texto):
    """El mismo trozo de JavaScript sin sus renglones de comentario.

    Estas pruebas leen el HTML como texto, asi que un comentario que NOMBRA una funcion
    pesa igual que una llamada de verdad. Pasó: el comentario que explica por qué tras
    asignar se recarga Transporte dice «antes esto decía loadAgenda()», y la prueba de
    que ya no se llama a la Agenda fallaba por esa frase, con el código correcto.

    Se quitan solo los renglones que EMPIEZAN por //, para no partir un `https://`.
    """
    return "\n".join(r for r in texto.split("\n") if not r.lstrip().startswith("//"))


def _cuerpo_de_funcion(html, nombre):
    """El cuerpo de UNA funcion del index.html, hasta donde empieza la siguiente.

    El corte mira «\\nfunction » ademas de «\\nasync function »: seccionTraslados esta
    definida justo despues de loadAgenda y NO es async, asi que cortando solo por async
    el recorte se la tragaba entera y la comprobacion encontraba su definicion creyendo
    que era una llamada. Fallaba la prueba, no el codigo.

    Es la forma FIABLE de acotar: buscar un trozo de HTML suelto no sirve porque el
    mismo encabezado —«Huésped / Hab.», «No hay tours para esta fecha»— aparece tambien
    en la tarjeta del Dashboard, y el recorte se quedaba en esa.
    """
    i = html.find(f"async function {nombre}(")
    if i < 0:
        i = html.find(f"function {nombre}(")
    if i < 0:
        return ""
    siguientes = [x for x in (html.find("\nfunction ", i + 20),
                              html.find("\nasync function ", i + 20)) if x > i]
    trozo = html[i:min(siguientes)] if siguientes else html[i:i + 9000]
    return _sin_comentarios(trozo)


def _lista(html, nombre):
    """El contenido de un `const NOMBRE = [...]` como lista de textos entre comillas."""
    m = re.search(nombre + r"\s*=\s*\[(.*?)\]", html, re.S)
    if not m:
        return None
    return re.findall(r'"([^"]*)"', m.group(1))


def _botones(html):
    """Los botones del menú, en orden, con el índice que le pasan a irAPantalla()."""
    nav = re.search(r"<nav[^>]*>(.*?)</nav>", html, re.S)
    if not nav:
        return []
    return [(int(i), t.strip()) for i, t in
            re.findall(r'onclick="irAPantalla\((\d+)\)"[^>]*>\s*<span class="largo">([^<]*)',
                       nav.group(1))]


def _cargadores(html):
    m = re.search(r"function cargadoresPantalla\(\)\s*\{\s*return \[(.*?)\];", html, re.S)
    if not m:
        return []
    return [x.strip() for x in m.group(1).replace("\n", " ").split(",") if x.strip()]


def _funcion(html, nombre):
    """El cuerpo de una función de JavaScript, contando las llaves."""
    i = html.find(f"function {nombre}(")
    if i < 0:
        return None
    nivel, j = 0, i
    while j < len(html):
        if html[j] == "{":
            nivel += 1
        elif html[j] == "}":
            nivel -= 1
            if nivel == 0:
                return html[i:j + 1]
        j += 1
    return None


# ---------------------------------------------------------------------------

def el_estado_del_dia_tiene_un_solo_color_en_toda_la_app(c):
    """Entra dorado, en casa verde, sale terracota. Lo pidio el lodge para leer un dia de
    un vistazo.

    POR QUE HAY QUE FIJARLO. Habia DOS sistemas de color a la vez: unas pantallas pintaban
    la fila con otro criterio —azul para «en casa», verde para «por ingresar»— que es justo
    al reves de lo que el verde significa en el resto del sistema. Y el mismo color decia
    cosas distintas segun la pantalla, que es la forma de equivocarse que nadie reporta:
    el dato es correcto y el color miente.
    """
    html = _html()
    for token in ("--entra-bg", "--entra-filo", "--encasa-bg", "--encasa-filo",
                  "--sale-bg", "--sale-filo"):
        c.cierto(token in html, f"existe el token {token}")

    # Los fondos pastel de antes, con el criterio viejo.
    c.cierto("#E6F0FA" not in html, "ya no hay fondo azul para «en casa»")
    c.cierto("#E8F5E9" not in html, "ni fondo verde para «por ingresar»")

    fn = _funcion(html, "pintarEstados")
    c.cierto(fn is not None, "pintarEstados() existe")
    if not fn:
        return
    # El estado del PMS NO se pinta: dice en que punto del papeleo va la reserva, no si
    # se mueve hoy. Pintarlo haria leer «entra hoy» a quien entra el jueves.
    for ajeno in ("POR INGRESAR", "CKIN", "SALIO"):
        c.cierto(ajeno not in html.split("const ESTADOS")[1].split("]")[0],
                 f"«{ajeno}» no entra en los estados que se pintan")

    # El orden en el observador: primero se pinta y despues se adapta. Al reves, la
    # insignia entraria despues de medir y la ficha del telefono quedaria con la etiqueta
    # de la columna equivocada.
    obs = html.split("new MutationObserver")[1][:400]
    c.cierto(obs.find("pintarEstados()") < obs.find("adaptarTablasMovil()"),
             "se pintan los estados ANTES de adaptar las tablas")


def ni_una_alergia_ni_un_plazo_se_pintan_como_un_movimiento(c):
    """Las clases de fila se reusaban para otra cosa: una alergia iba con «fila-sale» y un
    plazo del SINAC urgente con «fila-entra». Con el color unificado eso pasa a leerse como
    que ese huesped se va hoy, o que entra."""
    html = _html()
    c.cierto('VENCIDA:"fila-vencida"' in html.replace("'", '"'),
             "el plazo vencido tiene su propia clase")
    c.cierto('URGENTE:"fila-urgente"' in html.replace("'", '"'),
             "y el urgente tambien")
    c.cierto('restricciones_cocina.map(x => `<tr class="fila-aviso">' in html,
             "la alergia de cocina va como aviso, no como salida")
    for clase in ("fila-aviso", "fila-urgente", "fila-vencida"):
        c.cierto(f".{clase}" in html, f"y {clase} tiene su estilo")


def la_cifra_de_cada_tarjeta_se_lee_de_golpe(c):
    """LO REPORTO EL LODGE: «poner los numeros del resumen de un color mas visible, que
    no cueste distinguir el numero».

    Medido sobre el pantallazo, el color NO era el problema: la cifra ya se dibujaba en
    #1D332A —casi negro— con 12.7:1 de contraste contra la tarjeta, muy por encima del
    4.5:1 que pide la norma. Lo que costaba era el TRAZO. Las cifras iban en Playfair,
    que es una didone: alterna astas gruesas con enlaces finisimos, y en un «30» de 25 px
    los finos casi desaparecen. En un titulo eso se lee como elegancia; en un dato que
    alguien mira de reojo entre dos tareas, se lee mal.

    Asi que las cifras salen de la serif de titulos y pasan a la tipografia de DATOS, que
    es de trazo uniforme —la misma que ya llevan todas las tablas— y al negro de texto
    del sistema. Los titulos se quedan en la serif: ahi si es lo que se quiere.
    """
    html = _html()
    sin = _sin_comentarios(html)

    # La regla que pone la serif ya no alcanza a las cifras.
    #
    # Se mira el SELECTOR —lo que hay entre el ultimo «}» o «*/» y el «{»— y no una
    # ventana de tantos caracteres hacia atras: con un tope fijo, escribir un comentario
    # que NOMBRA la clase tumbaba esta prueba con el CSS correcto. Paso al escribirla.
    i = sin.find("font-family: 'Display', Georgia, serif")
    c.cierto(i > 0, "existe la regla de la tipografia de titulos")
    selector = sin[:i].rsplit("}", 1)[-1].rsplit("*/", 1)[-1]
    c.cierto(".stat-value" not in selector,
             "la cifra de la tarjeta ya NO hereda la serif de titulos")
    for titulo in (".title", "h1, h2, h3, h4"):
        c.cierto(titulo in selector, f"y los titulos siguen en la serif ({titulo})")

    # Y tiene la suya, de trazo uniforme y en negro.
    j = sin.find(".stat-value {")
    c.cierto(j > 0, "existe la regla de la cifra")
    cifra = sin[j:j + 400]
    c.cierto("'Datos'" in cifra, "la cifra va en la tipografia de datos")
    c.cierto("var(--text)" in cifra, "y en el negro del sistema, no en el verde")
    c.cierto("tabular-nums" in cifra,
             "con cifras de ancho fijo, para que las columnas de digitos se alineen")

    # La cifra grande de los restaurantes es el mismo dato y sigue el mismo criterio: si
    # una se arreglara y la otra no, la misma pantalla tendria dos clases de numero.
    k = sin.find(".rest-col .cifra {")
    c.cierto(k > 0, "existe la cifra grande de restaurantes")
    grande = sin[k:k + 400]
    c.cierto("'Datos'" in grande and "var(--text)" in grande,
             "la cifra grande de cada restaurante va igual que la de las tarjetas")


def el_aviso_que_pide_atencion_dura_lo_que_cuesta_leerlo(c):
    """LO PIDIO EL LODGE despues de ver el de las tres mesas a la misma hora: «haz que el
    mensaje de alerta se mantenga unos segundos mas».

    Y tenia razon: todos los avisos duraban 2,6 segundos, el mismo tiempo para «Guardado»
    que para «Ya hay 2 mesas a las 19:00 en Terra Kitchen: hab. 02 (2 pax) · hab. 03
    (2 pax). Esta seria la 3ª.» — cien caracteres y una decision que tomar. Un aviso que
    no da tiempo a leer es lo mismo que no darlo.

    SE AJUSTA TAMBIEN AL LARGO. Un tiempo fijo para los de alerta dejaria corto el largo
    y clavado en pantalla el corto.
    """
    html = _html()
    # La funcion se evalua de verdad, traduciendo los tres renglones de aritmetica: asi
    # lo que se fija son los TIEMPOS y no el texto con el que estan escritos.
    cuerpo = _funcion(html, "duracionDelAviso")
    c.cierto(cuerpo, "existe duracionDelAviso")
    valores = {}
    for nombre in ("AVISO_AJENO", "AVISO_NORMAL", "AVISO_ALERTA",
                   "AVISO_POR_CARACTER", "AVISO_EXTRA_MAX"):
        m = re.search(rf"\b{nombre}\s*=\s*(\d+)", html)
        c.cierto(m, f"esta {nombre}")
        valores[nombre] = int(m.group(1)) if m else 0

    def dura(texto, es_alerta=False, tipo=None):
        if tipo == "ajeno":
            return valores["AVISO_AJENO"]
        base = valores["AVISO_ALERTA"] if es_alerta else valores["AVISO_NORMAL"]
        extra = min(valores["AVISO_EXTRA_MAX"],
                    max(0, len(texto) - 60) * valores["AVISO_POR_CARACTER"])
        return base + extra

    c.cierto(valores["AVISO_ALERTA"] >= 6000,
             "un aviso que pide atencion dura al menos seis segundos")
    c.cierto(valores["AVISO_ALERTA"] > valores["AVISO_NORMAL"],
             "y mas que una confirmacion de las de un vistazo")
    c.cierto(valores["AVISO_NORMAL"] > valores["AVISO_AJENO"],
             "y el de otra persona sigue siendo el mas corto: solo hay que enterarse")

    EL_DE_LAS_MESAS = ("Mesa a las 19:00. ⚠ Ya hay 2 mesas a las 19:00 en Terra Kitchen: "
                       "hab. 02 (2 pax) · hab. 03 (2 pax). Esta sería la 3ª.")
    c.cierto(dura(EL_DE_LAS_MESAS, es_alerta=True) >= 9000,
             "el de las tres mesas dura nueve segundos o mas: hay que leerlo entero")
    c.igual(dura("Guardado"), valores["AVISO_NORMAL"],
            "y un «Guardado» no se queda mas de lo suyo")
    # EL TOPE SE FIJA EN SEGUNDOS, no contra la propia constante: comparandolo consigo
    # mismo, subir el tope a un minuto habria seguido pasando la prueba. Ya paso.
    c.cierto(dura("x" * 2000, es_alerta=True) <= 12000,
             "ni el mas largo pasa de doce segundos: un cartel clavado estorba")

    # Y se puede quitar tocandolo, que es lo que hace que durar mas no estorbe: en el
    # telefono el cartel queda sobre la barra de abajo.
    c.cierto("el.onclick" in _funcion(html, "avisar"), "el cartel se cierra al tocarlo")
    i = html.find(".aviso-flotante.visible")
    c.cierto(i > 0 and "pointer-events:auto" in html[i:i + 160],
             "y mientras se ve, se deja tocar")


def los_botones_se_pueden_tocar_con_el_dedo(c):
    """En el telefono median 30 px de alto y se tocaban con la punta de la uña."""
    html = _html()
    movil = html.split("@media (max-width: 760px) {")[-1]
    c.cierto("min-height: 40px" in movil.split(".topbar")[0],
             "en el telefono el boton mide al menos 40 px")
    c.cierto(".btn-peligro" in html,
             "y lo que borra se distingue de lo que guarda")


def los_iconos_del_menu_dicen_lo_que_abren(c):
    """Lo reporto el lodge: «para tours hay un zapato, lo que es confuso»."""
    html = _html()
    nav = html.split("<nav>")[1].split("</nav>")[0]
    c.cierto("🥾" not in nav, "la bota ya no esta en el menu")
    c.cierto('data-icono="🧭"' in nav, "Tours lleva una brujula")
    c.cierto('data-icono="🚤"' in nav, "y Transporte sigue con su bote")
    # Dos pantallas distintas no pueden compartir icono: en la barra del telefono es lo
    # unico que se ve.
    iconos = re.findall(r'data-icono="([^"]+)"', nav)
    c.igual(len(iconos), len(set(iconos)), "ningun icono se repite en el menu")


def los_ninos_se_ven_donde_se_mira_el_pax(c):
    """LO PIDIO EL LODGE con la reserva 601049123: Opera dice «2 adultos, 2 niños» y en
    la app los cuatro se veian iguales.

    La marca se pone donde ya se mira el numero de pax, en TODAS las pantallas: el que
    arma el bote necesita saber cuantos chalecos de niño, cocina cuantas porciones y
    quien reparte tours que no todos pueden hacer el mismo.
    """
    html = _html()
    fn = _funcion(html, "marcaNinos")
    c.cierto(fn is not None, "existe una sola funcion que la dibuja")
    if not fn:
        return
    c.cierto("niños" in fn and "niño`" in fn.replace('"', "`"),
             "dice «niño» o «niños» segun cuantos sean")
    # Que LEA el dato, no solo que exista: esta es una comprobacion de texto —no hay
    # navegador aqui— y sin esta linea vaciar la funcion la dejaria pasar.
    c.cierto("parseInt(chl" in fn, "lee cuantos niños trae la reserva")
    c.cierto("if (!n) return" in fn, "y no dibuja nada cuando no hay ninguno")
    c.cierto(".ninos" in html, "y tiene su estilo propio")
    # NO lleva el color de un estado del dia: no es un movimiento, es algo de esa gente.
    estilo = html.split(".ninos {")[1].split("}")[0]
    for prohibido in ("--entra-", "--sale-", "--encasa-"):
        c.cierto(prohibido not in estilo,
                 f"y no reusa el color de los estados ({prohibido})")

    # Las pantallas donde el lodge mira el pax.
    usos = len(re.findall(r"marcaNinos\(", _sin_comentarios(html)))
    c.cierto(usos >= 7, f"se usa en las pantallas que miran pax (son {usos})")
    for pantalla, marca in (
            ("Reservas", "${r.adl + r.chl}${marcaNinos(r.chl)}"),
            ("Transporte", "${r.adl+r.chl}${marcaNinos(r.chl)}"),
            ("Restaurantes", "${x.pax}${marcaNinos(x.ninos)}")):
        c.cierto(marca in html, f"en {pantalla}")


def las_etiquetas_del_telefono_cuentan_el_rowspan(c):
    """En el telefono las tablas se vuelven tarjetas y cada dato lleva su etiqueta.

    La etiqueta la pone adaptarTablasMovil() leyendo el encabezado, y durante un tiempo
    la eligio por la POSICION de la celda en su fila. Con eso, cualquier tabla que use
    rowspan queda mal etiquetada sin dar ningun error: en la agenda de tours la celda del
    huesped abarca todos los tours de la reserva, asi que en el segundo tour esa celda no
    existe y las etiquetas se corren una a la izquierda. En el telefono se leia la
    asignacion de guias bajo el titulo «Grupo» y los botes bajo «Guia».

    Es la peor forma de equivocarse: el dato es correcto y el nombre no, asi que nadie
    duda de lo que esta leyendo. Lo reporto el hotel desde la app del telefono.

    Esto es una comprobacion de TEXTO —no hay navegador aqui— y sirve para que nadie
    vuelva a la version por posicion. La comprobacion de verdad, con un navegador y la
    tabla real, esta en pruebas/etiquetas_movil.html: se abre y dice 16/16.
    """
    html = _html()
    fn = _funcion(html, "adaptarTablasMovil")
    c.cierto(fn is not None, "adaptarTablasMovil sigue existiendo")
    if not fn:
        return
    c.cierto("rowspan" in fn,
             "tiene en cuenta el rowspan al decidir la columna de cada celda")
    c.cierto("colspan" in fn, "y el colspan")
    # La forma vieja: la etiqueta salia del indice de la celda dentro de la fila.
    c.igual(re.search(r"forEach\(\s*\(\s*celda\s*,\s*i\s*\)", fn) is not None, False,
            "ya no elige la etiqueta por la posicion de la celda en su fila")

    # Y que la tabla que lo destapo siga usando rowspan: si algun dia deja de usarlo, esta
    # prueba dejaria de proteger nada y conviene enterarse.
    #
    # Se ancla en «Fecha del tour», que solo esta en la agenda: «Huésped / Hab.» tambien
    # es el encabezado de la hoja del dia, y buscando por ahi se media la tabla
    # equivocada — que no usa rowspan y hacia fallar la comprobacion.
    i = html.find("<th>Fecha del tour</th>")
    c.cierto(i > 0, "se encuentra la tabla de la agenda de tours")
    if i > 0:
        c.cierto("rowspan" in html[i:i + 1400],
                 "la agenda de tours sigue uniendo filas con rowspan")


def quien_se_va_hoy_no_esta_en_casa(c):
    """Lo que reporto el hotel: el dashboard contaba como «en casa» a los que se van.

    El huesped que sale durmio anoche, pero se va en el bote de la manana y su
    habitacion queda libre. Contandolo, aparecia a la vez en «salen hoy» y en «en casa»
    —dos veces— y el dashboard decia que habia mas gente en el lodge de la que habia.

    La regla ya existia y estaba escrita en tres sitios (el Resumen de operacion, la
    ocupacion y el reparto del comedor): se cuenta la noche que el huesped DUERME ahi,
    o sea hasta el dia ANTES de su salida. El dashboard era el unico que usaba `>=`.
    """
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()

    # La consulta del dashboard: se busca por su comentario, que es lo unico estable.
    i = servidor.find("QUIEN SE VA HOY NO ESTÁ EN CASA")
    c.cierto(i > 0, "la consulta del dashboard dice por que excluye a los que salen")
    if i > 0:
        bloque = servidor[i:i + 700]
        c.cierto(re.search(r"sql_fecha\('dep_date'\)\}\s*>\s*\?", bloque),
                 "y compara con «>», no con «>=»")
        c.igual(">= ?" in bloque.split("fetchall")[0], False,
                "no queda ningun «>=» en esa consulta")

    # Y las otras dos de main.py siguen igual, que es con lo que tiene que coincidir.
    # 'desayunos' es la excepcion a proposito: el que se va SI desayuna.
    #
    # La consulta ya no esta pegada dentro del Resumen: vive en desayunos_del_dia, que es
    # la que miran las DOS pantallas que la necesitan —el Resumen, de donde sale la hoja
    # del dia, y Restaurantes, donde el lodge la pidio para el control del salon—. Lo que
    # se comprueba sigue siendo lo mismo: que ahi el que se va cuenta.
    #
    # Se recorta la funcion ENTERA —hasta el proximo `def` pegado al margen— en vez de
    # contar caracteres: con una ventana fija, el dia que alguien escriba un comentario
    # largo dentro, la consulta se sale de la ventana y la prueba falla sin que nadie
    # haya tocado la regla. Paso de verdad al agregar la nota de la mudanza.
    i = servidor.find("def desayunos_del_dia(")
    c.cierto(i > 0, "se encuentra la consulta de los desayunos")
    if i > 0:
        sig = re.search(r"\n(?=def |@app\.)", servidor[i:])
        cuerpo = servidor[i:i + sig.start()] if sig else servidor[i:]
        c.cierto(">= ?" in cuerpo,
                 "los desayunos SI incluyen a quien se va: desayuna antes del bote")

    with open(os.path.join(RAIZ, "backend", "informe.py"), encoding="utf-8") as f:
        c.cierto("dia < sale" in f.read(),
                 "el informe cuenta la noche que se duerme, no el dia de salida")


def el_filtro_de_fecha_manda_en_toda_la_pantalla(c):
    """Lo reporto el lodge: «cuando se elige una fecha, que aparezca solo la info de esa
    fecha, que no cargue las anteriores».

    El caso concreto: en Transporte la tabla de arriba iba filtrada por dia, pero la
    lista de «pendientes de confirmar» de abajo se pedia SIN fecha y devolvia las 56 de
    toda la base. Una lista de pendientes que mezcla hoy con diciembre no se puede
    cerrar, y lo que no se puede cerrar se deja de mirar."""
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find('def transporte_pendientes(')
    c.cierto(i > 0, "existe el endpoint de pendientes")
    firma = servidor[i:i + 200]
    for parametro in ("fecha", "desde", "hasta"):
        c.cierto(parametro in firma, f"los pendientes reciben «{parametro}»")

    # Hasta el final de la funcion, no a tantos caracteres: con un tope fijo, escribir un
    # parrafo mas en el comentario de arriba tumbaba esta prueba sin que el codigo
    # hubiera cambiado en nada. Ya paso.
    fin = servidor.find("\n@app.", i)
    cuerpo = servidor[i:fin if fin > 0 else i + 4000]
    c.cierto("res_status != 'CANCELADA'" in cuerpo,
             "y tampoco muestran las canceladas")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    j = pantalla.find("/api/transporte/pendientes")
    c.cierto(j > 0, "la pantalla pide los pendientes")
    c.cierto("fecha=" in pantalla[j - 200:j + 200] or "desde=" in pantalla[j:j + 200],
             "y le pasa el filtro que tiene puesto, no la lista entera")


def las_canceladas_no_salen_en_reservas(c):
    """Lo pidio el lodge dos veces: «en el modulo de reservas siguen apareciendo las
    canceladas y ya se solicito que no aparezcan del todo».

    Una reserva caida no es trabajo de nadie, y mezclada con las vivas obliga a leer el
    estado de cada fila para saber cuales cuentan. No se borran de la base —la fila se
    queda con su estado— pero esta pantalla no las lista."""
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find("LAS CANCELADAS NO SALEN EN RESERVAS")
    c.cierto(i > 0, "la consulta de reservas dice por que las excluye")
    # La ventana se mide hasta el ORDER BY, no por un numero de caracteres: los
    # comentarios de esa funcion crecieron y empujaron el filtro fuera de los 1200 que
    # habia puesto, asi que la comprobacion fallaba por el tamaño de la ventana y no por
    # el codigo.
    fin = servidor.find("ORDER BY r.arr_date", i)
    bloque = servidor[i:fin if fin > i else i + 2500]
    c.cierto("res_status != 'CANCELADA'" in bloque, "y las filtra de verdad")
    # El filtro de fecha tiene que seguir funcionando: se SUMA con AND al WHERE de las
    # canceladas, no lo reemplaza. Si abriera su propio WHERE, una de las dos reglas se
    # perderia en silencio.
    c.cierto('query += f" AND ' in bloque,
             "el filtro de fecha se suma con AND, no lo reemplaza")
    c.igual(bloque.count("WHERE r.res_status"), 1,
            "hay un solo WHERE en esa consulta")


def reservas_muestra_los_ingresos_de_la_fecha_elegida(c):
    """Lo reporto el lodge dos veces: «cuando se elige una fecha en reservas se cargan
    tambien las fechas anteriores».

    Y era cierto: el 12 de noviembre devolvia TRECE filas, doce de ellas llegadas el 8 y
    el 11 —seguian en casa— y NINGUNA del 12. Se incluian las que 'tocaban' el rango para
    no dejar fuera a quien ya estaba hospedado, pero desde fuera se lee como que la
    pantalla arrastra lo viejo.

    Decision del lodge: la lista son los INGRESOS del periodo. Quien esta alojado se ve
    en el Dashboard y en el Resumen de operacion, que es donde esa pregunta se hace."""
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find("SOLO LAS QUE LLEGAN EN EL PERIODO")
    c.cierto(i > 0, "la consulta de reservas dice que son los ingresos")
    bloque = servidor[i:i + 1200]
    c.cierto("arr_date')} BETWEEN ? AND ?" in bloque,
             "filtra por la fecha de LLEGADA")
    c.igual("dep_date" in bloque, False,
            "y ya no mete a los que salen dentro del rango")

    with open(os.path.join(RAIZ, "frontend", "index.html"), encoding="utf-8") as f:
        pantalla = f.read()
    # Un dia puede quedar vacio aunque el lodge este lleno: hay que decirlo, o se lee
    # como una pantalla rota.
    c.cierto("Reservas · ingresos" in pantalla,
             "el titulo dice que la lista son los ingresos")
    c.cierto("Nadie ingresa" in pantalla,
             "y el dia vacio se explica en vez de salir en blanco")


def se_pueden_ligar_habitaciones_que_entran_dias_distintos(c):
    """LO REPORTO EL LODGE: «al momento de ligar habitaciones solo me permite ligar las
    habitaciones de ingreso del mismo dia, pero necesito ligar habitaciones con distintos
    dias de entrada —ayer ingreso una y hoy otra pero son familia y van ligadas—; el tema
    es que tampoco quiero que aparezcan todas las reservas existentes porque se veria muy
    cargado».

    Y era justo eso: la ventana ofrecia `_reservasEnPantalla`, que es lo que llega en el
    rango elegido. El servidor nunca puso esa regla —`/api/grupos/ligar` liga lo que le
    manden— asi que la familia de ayer y hoy no era imposible: era INALCANZABLE desde la
    pantalla, que es la clase de limite que no deja ningun error que mirar.

    LA BUSQUEDA ES EL TERMINO MEDIO que pidio el lodge: ni la lista del dia sola, ni la
    lista entera.
    """
    import datetime

    from comun import cargar, reserva

    # La base se crea ANTES de importar main: al importarse abre una conexion de arranque,
    # y esta suite es casi toda de leer texto, asi que puede ser la primera que la toca.
    comun.base_limpia().close()
    import main

    hoy = datetime.date.today()
    ayer = hoy - datetime.timedelta(days=1)

    def dd(d):
        return f"{d.day:02d}-{d.month:02d}-{str(d.year)[2:]}"

    lejos = hoy + datetime.timedelta(days=120)
    cargar([
        reserva("L0001", "10", dd(ayer), dd(hoy + datetime.timedelta(days=3)),
                estado="EN CASA"),
        reserva("L0002", "11", dd(hoy), dd(hoy + datetime.timedelta(days=3))),
        # La lejana lleva el numero de cuarto MAS BAJO a proposito: asi ordenar por
        # habitacion y ordenar por cercania dan resultados distintos, y la prueba
        # distingue cual de los dos hace el servidor. Con el numero mas alto las dos
        # formas coincidian y quitar el orden por cercania no hacia caer nada.
        reserva("L0003", "01", dd(lejos), dd(lejos + datetime.timedelta(days=2))),
        reserva("L0004", "13", dd(hoy), dd(hoy + datetime.timedelta(days=2)),
                estado="CANCELADA"),
    ])
    usuario = {"id": 1, "usuario": "pruebas", "username": "pruebas", "rol": "ADMIN",
               "permisos_json": None}

    # La de AYER se encuentra por su numero de cuarto, que es el gesto natural.
    c.igual([x["conf_no"] for x in main.buscar_reservas(q="10", user=usuario)],
            ["L0001"], "la habitacion que entro ayer se encuentra buscandola")
    c.igual([x["conf_no"] for x in main.buscar_reservas(q="Huesped L0002", user=usuario)],
            ["L0002"], "y tambien por nombre")

    # CON UNA SOLA LETRA NO SE BUSCA: «1» devolveria media base y volvemos a la lista
    # cargada que el lodge no quiere.
    c.igual(main.buscar_reservas(q="1", user=usuario), [],
            "con una sola letra no se busca")
    c.igual(main.buscar_reservas(q="  ", user=usuario), [],
            "ni con el campo vacio")

    # LAS CANCELADAS NO. Ligar a una reserva caida es crear un grupo con un fantasma.
    c.cierto(all(x["conf_no"] != "L0004"
                 for x in main.buscar_reservas(q="13", user=usuario)),
             "una cancelada no sale en la busqueda")

    # EL ORDEN ES POR CERCANIA EN EL TIEMPO: el caso real es «ayer y hoy», asi que lo de
    # dentro de cuatro meses no puede ir delante. Se comprueba eso y no el orden exacto
    # entre ayer y hoy: eso depende de la hora a la que se corra, y fijarlo haria una
    # prueba que falla sola a media tarde.
    orden = [x["conf_no"] for x in main.buscar_reservas(q="Huesped", user=usuario)]
    c.igual(set(orden[:2]), {"L0001", "L0002"},
            "ayer y hoy van primero, por delante de la de dentro de cuatro meses")
    c.igual(orden[2], "L0003", "y la lejana al final")

    # Y EL TOPE, para que una busqueda ancha no devuelva la base entera.
    c.cierto(len(main.buscar_reservas(q="Huesped", limite=2, user=usuario)) <= 2,
             "la busqueda tiene tope")
    c.cierto(main.MAXIMO_DE_LA_BUSQUEDA <= 50, "y el de por defecto es corto")

    # DE PUNTA A PUNTA: las dos quedan en el mismo grupo aunque entren dias distintos.
    main.ligar_habitaciones({"conf_nos": ["L0001", "L0002"]}, user=usuario)
    conn = comun.conexion()
    grupos = {r["conf_no"]: r["grupo_id"] for r in conn.execute(
        "SELECT conf_no, grupo_id FROM reserva WHERE conf_no IN ('L0001','L0002')")}
    conn.close()
    c.cierto(grupos.get("L0001") and grupos["L0001"] == grupos["L0002"],
             "la de ayer y la de hoy quedan en el mismo grupo")


def la_ventana_de_ligar_no_lista_toda_la_base(c):
    """La otra mitad de lo que pidio el lodge: «tampoco quiero que aparezcan todas las
    reservas existentes porque se veria muy cargado».

    Asi que la ventana arranca con lo de siempre —lo que esta en pantalla— y lo demas solo
    aparece si alguien lo busca. Y lo que se marca se queda en su propia tira: sin eso,
    escribir en el buscador redibuja la lista y se lleva por delante lo ya elegido sin
    decir nada, que es la forma de perder trabajo que no deja rastro."""
    html = _html()
    i = html.find("function abrirLigarHabitaciones(")
    c.cierto(i > 0, "existe la ventana de ligar")
    fn = _sin_comentarios(html[i:html.find("\nfunction filaDeLigar(", i)])
    c.cierto("ligar-busca" in fn, "tiene un buscador")
    c.cierto("buscarParaLigar(" in fn, "que llama a la busqueda")
    c.cierto("ligar-en-pantalla" in fn, "y sigue enseñando lo que esta en pantalla")

    j = html.find("async function buscarParaLigar(")
    c.cierto(j > 0, "existe la busqueda")
    buscar = _sin_comentarios(html[j:html.find("\nasync function ", j + 1)])
    c.cierto("/api/reservas/buscar" in buscar, "pide al endpoint de busqueda")
    c.cierto("q.length < 2" in buscar, "y no busca con menos de dos letras")
    c.cierto("setTimeout" in buscar, "espera a que dejen de teclear")
    c.cierto("_ligarBuscado !== q" in buscar,
             "y descarta la respuesta de una busqueda que ya no es la ultima")

    # LO ELEGIDO SOBREVIVE A LA BUSQUEDA. Es lo que hace usable la ventana.
    k = html.find("function pintarListaDeLigar(")
    c.cierto(k > 0, "existe el dibujado de las listas")
    pintar = _sin_comentarios(html[k:html.find("\nlet _ligarTimer", k)])
    for caja in ("ligar-elegidas", "ligar-resultados", "ligar-en-pantalla"):
        c.cierto(caja in pintar, f"las tres listas se dibujan juntas ({caja})")
    c.cierto("_ligarElegidas" in pintar, "desde lo que hay elegido")

    # Y SE MANDA LO ELEGIDO, no lo que quede marcado en la pantalla: tras una busqueda,
    # las casillas de lo que ya no se enseña no existen.
    m = html.find("async function ligarHabitaciones(")
    ligar = _sin_comentarios(html[m:html.find("\nasync function ", m + 1)])
    c.cierto("Object.keys(window._ligarElegidas" in ligar,
             "se manda lo elegido, no lo que quede dibujado")

    # El apellido con comilla no puede romper la fila: O'Brien cerraria el atributo.
    fila = _sin_comentarios(
        html[html.find("function filaDeLigar("):html.find("function elegirParaLigar(")])
    c.cierto("escaparAtributo(JSON.stringify(r))" in fila,
             "la reserva viaja escapada en un atributo")


def el_bote_se_elige_en_transporte_y_el_guia_en_la_agenda(c):
    """El reparto que pidio el lodge, y la razon por la que importa.

    «Que cuando en la agenda de tours se coloca el guia se jale automatico a la parte de
    transporte, pero que en transporte no sea editable», y al reves con el bote: «se
    asignan en la parte de transportes... y se refleja de manera automatica en la hoja de
    agenda de tours».

    O sea: CADA DATO SE ESCRIBE EN UNA SOLA PANTALLA y se lee en las dos. Si las dos
    pudieran escribirlo, dos personas mirando pantallas distintas podrian poner cosas
    distintas y la ultima en guardar se llevaria la otra por delante.

    Por eso se comprueban las dos mitades. Que el bote no sea editable en la Agenda no
    sirve de nada si tampoco lo es en Transporte: el dato no tendria donde ponerse."""
    html = _html()

    def cuerpo(nombre):
        trozo = _cuerpo_de_funcion(html, nombre)
        c.cierto(bool(trozo), f"existe {nombre}")
        return trozo

    agenda = cuerpo("loadAgenda")
    transporte = cuerpo("loadTransporte")

    # --- La seccion de BOTES de la Agenda: no esta ---
    c.igual("seccionTraslados" in agenda, False,
            "la agenda ya no dibuja las corridas de bote")
    c.cierto("seccionTraslados" in transporte,
             "y Transporte SI las dibuja")
    c.cierto("seccionToursEnBote" in transporte,
             "Transporte tambien dibuja los tours que van en bote")
    c.igual("seccionToursEnBote" in agenda, False,
            "y la agenda no: el bote del tour se pone en Transporte")

    # La Agenda SI pide /api/traslados, pero para ponerles el GUIA, no el bote. Una
    # corrida de muelle no tiene tour detras del cual sacarlo, asi que si no se eligiera
    # aqui no se podria elegir en ningun lado.
    c.cierto("seccionGuiasDeCorridas" in agenda,
             "la agenda pone el guia de las corridas")
    c.cierto("/api/traslados" in agenda, "para lo cual si las pide")

    # --- Volver a la pantalla desde la que se llamo ---
    # Las corridas se tocan desde las dos pantallas, asi que recargar siempre la misma
    # mandaria al usuario a la otra cada vez que asigna a alguien.
    bloque = cuerpo("asignarTraslado")
    c.cierto("loadTransporte()" in bloque and "loadAgenda()" in bloque,
             "tras asignar se recarga la pantalla de la que se vino")
    c.cierto('volver === "agenda"' in bloque, "y se sabe cual es porque se manda")


def el_guia_no_se_edita_en_transporte_ni_el_bote_en_la_agenda(c):
    """La otra mitad: que la pantalla que solo LEE el dato no ofrezca cambiarlo.

    Un desplegable que se puede tocar pero no guarda nada es peor que no tenerlo: quien
    lo usa se queda creyendo que asigno a alguien."""
    html = _html()

    # En TRANSPORTE el guia es texto, no un <select>.
    corridas = _cuerpo_de_funcion(html, "seccionTraslados")
    c.cierto("celdaGuia(c.guia_nombre)" in corridas,
             "la corrida enseña el guia sin dejar cambiarlo")
    c.igual("'guia',this.value" in corridas, False,
            "y no hay forma de mandarlo desde aqui")

    tours = _cuerpo_de_funcion(html, "seccionToursEnBote")
    c.cierto("celdaGuia(t.guia_nombre)" in tours,
             "y el tour en bote tampoco deja cambiar el guia")
    for campo in ("bote", "capitan", "ayudante"):
        c.cierto(f"asignarTourBote('${{k}}','{campo}'" in tours,
                 f"pero si el {campo}")

    # En la AGENDA el bote y la tripulacion son texto.
    agenda = _cuerpo_de_funcion(html, "loadAgenda")
    c.cierto("soloLectura(t.bote_nombre" in agenda,
             "la agenda enseña el bote sin dejar cambiarlo")
    for titulo in ("Capitán", "Ayudante"):
        c.cierto(f"<th>{titulo}</th>" in agenda,
                 f"y tambien el {titulo.lower()}")
    c.igual('id="b-' in agenda, False,
            "ya no queda el desplegable de bote de la agenda")

    # Y lo que la agenda guarda del tour es SOLO el guia: mandar un bote vacio desde una
    # pantalla que ya no lo enseña borraria el que Transporte acaba de poner.
    guardar = _cuerpo_de_funcion(html, "guardarAsignacion")
    c.cierto('params.append("guia"' in guardar, "la agenda guarda el guia")
    c.igual('params.append("bote"' in guardar, False, "y no toca el bote")


def el_tour_privado_se_ve_y_se_cuenta_aparte(c):
    """Lo pidio el lodge: «que los tours que vienen declarados como privados aparezcan asi
    tanto en reserva, itinerario y mas importante en la agenda de tours o transporte... y
    que no se sume de manera automatica con los tours normales sino en una casilla resumen
    aparte».

    Las dos mitades importan por separado:

      · VERSE. Un privado lleva su propio guia y su propio bote. Si en la pantalla se lee
        igual que un compartido, quien asigna no tiene como saberlo.
      · CONTARSE APARTE. Es lo que de verdad rompe: sumados dan una salida donde hay dos,
        con un pax que ningun bote va a llevar junto."""
    html = _html()

    # Una sola forma de dibujar la marca, para que las tres pantallas digan lo mismo.
    c.cierto("function insigniaPrivado(" in html, "hay UNA insignia compartida")
    c.cierto("function claveTipoTour(" in html, "y UNA forma de armar la clave")

    resumen = _cuerpo_de_funcion(html, "resumenPorTour")
    c.cierto("claveTipoTour(t)" in resumen,
             "el resumen agrupa por codigo Y modalidad")
    c.igual("const k = t.tour_codigo" in resumen, False,
            "ya no agrupa solo por codigo, que era lo que los sumaba")

    clave = _cuerpo_de_funcion(html, "claveTipoTour")
    c.cierto("es_privado" in clave and "PRIV" in clave,
             "la clave lleva la modalidad dentro")

    # Transporte: la modalidad viaja en la clave de la corrida, o el bote del privado
    # acabaria puesto tambien en el compartido.
    tours = _cuerpo_de_funcion(html, "seccionToursEnBote")
    c.cierto("t.privado" in tours, "Transporte distingue la salida privada")
    c.cierto("insigniaPrivado()" in tours, "y la marca")
    envio = _cuerpo_de_funcion(html, "asignarTourBote")
    c.cierto("privado: priv" in envio, "y se manda al servidor al asignar")

    # Agenda y detalle de la reserva.
    agenda = _cuerpo_de_funcion(html, "loadAgenda")
    c.cierto("t.es_privado" in agenda and "insigniaPrivado()" in agenda,
             "la agenda marca la fila privada")
    c.cierto(html.count("insigniaPrivado()") >= 4,
             "la marca sale en el resumen, la agenda, transporte y la reserva")


def la_alergia_se_puede_corregir_desde_la_hoja_de_cocina(c):
    """Lo pidio el lodge: «crear opcion para editar las alergias».

    Se edita DONDE SE LEE. Antes habia que irse a Amenidades a buscarla, y una alergia
    mal escrita que hay que ir a buscar a otra pantalla se queda mal escrita."""
    html = _html()
    hoja = _cuerpo_de_funcion(html, "detalleAlergias")
    c.cierto("editarRestriccion(" in hoja, "la hoja ofrece corregir la restriccion")
    c.cierto("marcarRestriccion(" in hoja, "y marcarla avisada, como antes")

    editar = _cuerpo_de_funcion(html, "editarRestriccion")
    c.cierto("/api/amenidades/" in editar and "/texto" in editar,
             "y escribe por la ruta que ya existia")
    # Si el texto queda vacio no se guarda: una restriccion sin texto es una fila que
    # dice que hay una alergia y no dice cual, que es peor que no tenerla.
    c.cierto("no puede quedar vacío" in editar, "no deja guardar un texto vacio")

    # Una nota copiada en dos reservas se corrige en LAS DOS: es el mismo texto, y dejar
    # una vieja volveria a enseñar dos versiones de la misma alergia.
    c.cierto("for (const id of lista)" in editar, "corrige todas las que comparten texto")
    marcar = _cuerpo_de_funcion(html, "marcarRestriccion")
    c.cierto("split(\",\")" in marcar, "y marcarla avisada tambien las marca todas")

    # Y se puede quitar CUALQUIERA, y agregar una nueva. Lo pidio el lodge: «que tambien
    # las alergias se puedan eliminar o agregar de forma manual».
    c.cierto("quitarRestriccion(" in hoja, "se puede quitar")
    c.cierto("agregarRestriccion()" in hoja, "y agregar una que no venia en la reserva")

    # Y EL BOTON TAMBIEN CUANDO NO HAY NINGUNA. Lo pidio el lodge despues de quedarse
    # sin ninguna: «crea una opcion de hacer una alergia ahi mismo en esa pantalla en
    # caso de que no hayan alergias». El dia vacio era un callejon sin salida — el unico
    # sitio para anotar una era la lista, y la lista no existia—, justo cuando mas falta
    # hace: alguien avisa de una alergia y no hay ninguna anotada.
    vacio = hoja[:hoja.find("Agrupadas por habitación") if "Agrupadas por habitación" in hoja
                 else hoja.find("const puedoEditar")]
    c.cierto("agregarRestriccion()" in vacio,
             "el dia sin alergias tambien deja anotar una")

    # Quitar no borra, asi que tiene que haber donde devolverlas.
    c.cierto("panelQuitadas(" in hoja, "las quitadas se pueden ver")
    devolver = _cuerpo_de_funcion(html, "devolverRestriccion")
    c.cierto("/devolver" in devolver, "y devolver a la hoja")

    agregar = _cuerpo_de_funcion(html, "agregarRestriccion")
    c.cierto("/api/amenidades" in agregar, "la nueva se guarda por la ruta que ya existia")
    # La habitacion se ELIGE de entre las que comen, no se escribe a mano: una alergia
    # anotada en el cuarto equivocado es peor que no anotarla, porque cocina se confia.
    c.cierto("d.cena" in agregar and "terra_kitchen" in agregar,
             "y la habitacion sale de quienes comen esa noche")
    c.cierto("no come esta noche" in agregar,
             "si la habitacion no come, se dice en vez de guardar mal")


def las_canceladas_no_salen_en_ningun_modulo(c):
    """Lo pidio el lodge: «eliminar las reservas canceladas del dashboard y de todos los
    modulos para no crear confusion».

    No es solo ruido: hay 98 canceladas cargadas, y cuando una habitacion tiene a la vez
    una cancelada y una viva, la lista del dia enseña dos huespedes donde hay uno.

    Se comprueba que la regla este escrita UNA vez y que las consultas la usen. Una
    condicion copiada a mano en quince consultas se desalinea en la primera que alguien
    agregue, y la que falta no da error: enseña de mas, que es la forma de fallar que
    nadie revisa."""
    raiz = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(raiz, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()

    c.cierto('VIVA = "res_status != \'CANCELADA\'"' in servidor,
             "la regla esta escrita una sola vez")
    c.cierto("def viva(" in servidor, "y hay una forma de usarla con alias")

    # El dashboard: las tres listas del dia tienen que decidir igual. 'en_casa' ya la
    # filtraba y las otras dos no, asi que el mismo dia podia decir que entraban 6 y que
    # habia 4 en casa.
    i = servidor.find("def dashboard(")
    c.cierto(i > 0, "existe el dashboard")
    bloque = servidor[i:i + 2600]
    # Se busca la consulta COMPLETA, con su parametro. Mirar solo «arr_date = ?» no sirve
    # —es un prefijo del texto nuevo, asi que la comprobacion pasaba igual— y una prueba
    # que pasa con el codigo viejo y con el nuevo no comprueba nada.
    for vieja in ('"SELECT * FROM reserva WHERE arr_date = ?", (dd,)',
                  '"SELECT * FROM reserva WHERE dep_date = ?", (dd,)'):
        c.igual(vieja in bloque, False, f"ya no queda la consulta sin filtrar: {vieja[:46]}")
    for que in ("arr_date = ? AND {VIVA}", "dep_date = ? AND {VIVA}"):
        c.cierto(que in bloque, f"se filtra en «{que.split()[0]}»")
    c.cierto("res_status != 'CANCELADA'" in bloque, "y en_casa sigue filtrando")


def la_hoja_del_dia_se_puede_ver_antes_de_imprimir(c):
    """Lo pidio el lodge: «en la parte de resumen de operacion necesito tener una vista
    previa antes de imprimir un pdf».

    Se enseña EL PDF DE VERDAD, no un dibujo parecido hecho en HTML. Esta hoja se
    imprime y se fotografia para mandarla al grupo, asi que una vista previa que no sea
    el documento final podria mentir justo en lo que se reparte: una columna que alla se
    recorta, una fila que se va a la segunda pagina. Ya paso una vez — la tabla se salia
    de la hoja y el PDF se generaba sin error.

    QUIEN PIDE LA HOJA ES `cargarEnElVisorDeLaHoja`, no `vistaPreviaHoja`: desde que el
    lodge pidio cambiar de fecha «ahi mismo, sin devolverse a la pantalla principal», la
    segunda solo apunta a que dia hay que mirar y la primera lo trae, una vez por fecha.

    Y SE ENSEÑA COMO IMAGEN, NO COMO PDF DENTRO DE UN MARCO. Android no dibuja un PDF en
    un marco: pone un recuadro gris con el nombre del archivo y un boton «Abrir» que se
    lo pasa al gestor de descargas. El lodge lo reporto dos veces con una foto de la
    pantalla —la tarjeta de cocina primero, la hoja de operacion en la tablet despues— y
    las dos veces habia pasado la primera vuelta porque en iPhone y en computadora si se
    ve. La imagen no es otro dibujo: es el mismo PDF rasterizado en el servidor."""
    html = _html()
    # LAS DOS VISTAS la ofrecen: la del dia y la del periodo. El dibujo vive en ellas,
    # no en el cargador, desde que la pantalla tiene las dos.
    for vista in ("vistaResumenDia", "vistaResumenPeriodo"):
        c.cierto("vistaPreviaHoja(" in _cuerpo_de_funcion(html, vista),
                 f"{vista} ofrece la vista previa")

    previa = _cuerpo_de_funcion(html, "cargarEnElVisorDeLaHoja")
    c.cierto('direccionDeLaHoja("png"' in previa, "la hoja se pide como IMAGEN")
    # UNA sola generacion para ver, imprimir y descargar: si se pidiera otra vez, lo
    # que se mira y lo que se manda podrian ser archivos distintos. Se cuentan las
    # PETICIONES, no las veces que aparece la direccion: desde que hay vista de periodo
    # la direccion se escribe de dos formas —un dia o un rango— en la misma peticion.
    c.igual(previa.count("fetchAuth("), 1, "se pide una sola vez y se reutiliza")
    c.cierto("mostrarImagen(" in previa, "y se enseña con el visor compartido")
    # Y AL CAMBIAR DE DIA SE REEMPLAZA, no se vuelve a abrir: armar otro modal perderia
    # el sitio del desplazamiento y dejaria el documento anterior sin liberar.
    c.cierto("visor.cambiar(" in previa,
             "y al cambiar de fecha se reemplaza el documento, no el visor")
    # El PDF no desaparece: sigue a un clic para quien lo quiera imprimir o archivar.
    c.cierto('direccionDeLaHoja("pdf")' in previa, "y el PDF sigue estando a un clic")

    # LA DIRECCION ES UNA SOLA. Lo que se mira, lo que se imprime y lo que se baja tienen
    # que salir del mismo sitio; con una copia por cada uso, el dia que cambie un
    # parametro se estaria imprimiendo un documento distinto del que se mira.
    direccion = _cuerpo_de_funcion(html, "direccionDeLaHoja")
    c.cierto("/api/export/resumen-operacion" in direccion and "formato=" in direccion,
             "la direccion de la hoja se arma en un solo sitio")

    # EL VISOR ES UNO SOLO para todo lo que se mira y se imprime: la hoja del dia, la del
    # rango y la tarjeta de alergias. Si cada pantalla armara el suyo, una acabaria sin
    # liberar el objeto o imprimiendo la pagina entera.
    c.cierto("function mostrarPDF(" not in html,
             "ya no queda un visor que meta el PDF en un marco")
    visor = _cuerpo_de_funcion(html, "mostrarImagen")
    c.cierto("<iframe" not in visor,
             "el visor no enseña el documento dentro de un marco")
    c.cierto("img-imprimir" in visor and "img-descargar" in visor,
             "con imprimir y descargar sobre el mismo archivo")
    # Y el objeto se libera al cerrar: son megabytes por cada vez que se abre.
    c.cierto("revokeObjectURL" in visor, "y se libera la memoria al cerrar")


def imprimir_un_periodo_lleva_todas_sus_paginas(c):
    """La hoja de un periodo ocupa varias paginas. Imprimir en silencio solo la que se
    esta mirando es la clase de fallo del que nadie se entera hasta que busca en el papel
    lo que no esta.

    Las demas se piden SOLO al mandar a imprimir: traerlas al abrir gastaria el internet
    del lodge en ocho paginas que casi siempre nadie va a mirar.
    """
    html = _html()
    traer = _cuerpo_de_funcion(html, "paginasDeLaHojaParaImprimir")
    c.cierto("HOJA.paginas" in traer and "for (" in traer,
             "al imprimir se traen todas las paginas")
    c.cierto("revokeObjectURL" in traer, "y se sueltan despues")

    visor = _cuerpo_de_funcion(html, "mostrarImagen")
    c.cierto("alImprimir" in visor, "el visor las pide antes de imprimir")
    c.cierto("page-break-after" in visor, "y cada una sale en su propia hoja")
    # Apaisada si la imagen es mas ancha que alta: la hoja de operacion lo es, y en un
    # folio vertical saldria reducida a un tercio y sin poder leerse.
    c.cierto("naturalWidth" in visor and "landscape" in visor,
             "y la hoja apaisada se imprime apaisada")

    # Pasar de pagina no puede borrar lo que se este escribiendo en las notas.
    cargar = _cuerpo_de_funcion(html, "cargarEnElVisorDeLaHoja")
    c.cierto("soloPagina" in cargar and "if (!soloPagina) await cargarNotasDeLaHoja()" in cargar,
             "y pasar de pagina no vuelve a pedir las notas")


def la_hoja_se_mueve_de_fecha_sin_cerrar_el_visor(c):
    """Lo pidio el lodge: «que ahi mismo en la pantalla de previsualizacion se puedan
    cambiar las fechas sin devolverse a la pantalla principal».

    Los controles son LOS MISMOS que los de la pantalla de Resumen y en el mismo orden:
    quien ya sabe moverse por dias no tiene que aprender otra cosa porque este mirando el
    papel. Y al cerrar, la pantalla de atras se va al dia que acabo viendose — si no,
    alguien que repasa cinco dias cierra y se encuentra el primero, sin las notas que
    acaba de escribir.
    """
    html = _html()
    barra = _cuerpo_de_funcion(html, "barraDeFechasDelVisor")
    for control in ("irEnElVisor(-1)", "irEnElVisor(1)", "verDiaEnElVisor(hoyISO())",
                    "verDiaEnElVisor(masDiasISO(1))", "verRangoEnElVisor()"):
        c.cierto(control in barra, f"el visor trae «{control}»")
    c.cierto('id="hoja-dia"' in barra and 'id="hoja-desde"' in barra
             and 'id="hoja-hasta"' in barra, "con su dia y su rango")

    # El modal se queda abierto: lo unico que se vuelve a pedir es el documento.
    ir = _cuerpo_de_funcion(html, "verDiaEnElVisor")
    c.cierto("cargarEnElVisorDeLaHoja()" in ir and "mostrarPDF(" not in ir,
             "cambiar de dia recarga el documento, no vuelve a abrir el visor")

    cerrar = _cuerpo_de_funcion(html, "cerrarVisorDeLaHoja")
    c.cierto("loadResumenOperacion(" in cerrar,
             "y al cerrar, la pantalla de atras se pone en la fecha que se acabo viendo")


def las_notas_de_la_hoja_se_escriben_en_la_vista_previa(c):
    """Lo pidio el lodge: «que tambien sea editable en la parte de notas, ahi mismo … las
    notas escritas ahi permanecen solo ahi, no en ninguna otra parte de la app».

    SE ESCRIBEN DEBAJO DEL DOCUMENTO, NO ENCIMA. Lo de arriba es el PDF de verdad y un
    PDF no se escribe desde el navegador; dibujar en HTML una copia editable de la hoja
    daria dos dibujos de la misma cosa, y el dia que se separaran lo que diferiria seria
    una nota de operacion. Al guardar, la hoja se vuelve a pedir: lo que queda dibujado
    arriba es la prueba de que se guardo.
    """
    html = _html()
    panel = _cuerpo_de_funcion(html, "panelDeNotasDeLaHoja")
    c.cierto("hoja-nota-dia" in panel, "hay una casilla para la nota del dia")
    c.cierto("nota-de-fila" in panel, "y una por habitacion")
    c.cierto('data-conf=' in panel,
             "cada casilla va atada a la RESERVA, no al numero de cuarto")
    c.cierto("puedeEscribir(\"resumen\")" in panel,
             "y quien solo puede ver la hoja no puede escribir en ella")

    guardar = _cuerpo_de_funcion(html, "mandarNotasDeLaHoja")
    c.cierto("/api/notas-hoja" in guardar and 'method: "POST"' in guardar,
             "se guardan en el servidor, no en el telefono")
    c.cierto("cargarEnElVisorDeLaHoja()" in guardar,
             "y al guardar se vuelve a pedir la hoja, que es la prueba de que quedo")

    # Lo tecleado se recoge ANTES de volver a dibujar el panel: sin eso, cerrar la caja
    # para mirar la hoja y volver a abrirla borraria lo escrito, y sin decir nada.
    alternar = _cuerpo_de_funcion(html, "alternarNotasDeLaHoja")
    c.cierto("recogerNotasDeLaHoja()" in alternar,
             "cerrar y abrir la caja no borra lo que se estaba escribiendo")
    salir = _cuerpo_de_funcion(html, "hayQueSalirDeLaFecha")
    c.cierto("confirm(" in salir,
             "y cambiar de dia con notas sin guardar avisa antes")


def la_tarjeta_de_alergias_se_ve_desde_el_boton_de_alergias(c):
    """Lo pidio el lodge: «en el boton de alergia, un pequeño boton o signo de descarga,
    donde las alergias se puedan ver en previsualizacion».

    Es el formato que ya arman a mano y mandan al grupo de cocina, asi que se imita: lo
    que se reparte por WhatsApp tiene que verse como lo que la gente lleva meses leyendo.
    """
    html = _html()
    rest = _cuerpo_de_funcion(html, "loadRestaurantes")
    c.cierto("vistaPreviaAlergias(" in rest, "el recuadro de alergias trae el boton")
    # SIN ESTO SE ABREN LAS DOS COSAS: el recuadro entero ya abre el detalle, y el boton
    # va dentro. Un clic que hace dos cosas es un clic que no se sabe lo que hace.
    c.cierto("event.stopPropagation(); vistaPreviaAlergias(" in rest,
             "y el boton no dispara tambien el detalle del recuadro")

    previa = _cuerpo_de_funcion(html, "vistaPreviaAlergias")
    c.cierto("/api/export/alergias-cocina" in previa, "pide la tarjeta de verdad")
    c.igual(previa.count("fetchAuth("), 1, "una sola vez")

    # COMO IMAGEN, NO COMO PDF. Android no dibuja un PDF dentro de un marco: enseña un
    # recuadro gris con el nombre del archivo y un boton «Abrir» que ademas se lo pasa al
    # gestor de descargas. Lo reporto el lodge con una foto de la pantalla. Una imagen la
    # dibuja cualquier telefono sin descargar nada.
    c.cierto("mostrarImagen(" in previa, "y la enseña como IMAGEN")
    c.cierto("mostrarPDF(" not in previa,
             "nunca como PDF en un marco: en Android eso no se ve")

    visor = _cuerpo_de_funcion(html, "mostrarImagen")
    c.cierto("<img" in visor, "el visor de imagenes usa <img>, que lo dibuja todo telefono")
    c.cierto("revokeObjectURL" in visor, "y libera la memoria al cerrar")
    # Imprimir imprime SOLO la imagen, y en un marco oculto: una ventana nueva es lo que
    # los bloqueadores cortan en el telefono.
    c.cierto("srcdoc" in visor and "window.print()" in visor,
             "imprime solo la imagen, en un marco oculto")
    c.cierto("window.open" not in visor, "sin abrir ventanas nuevas")


def el_capitan_y_el_ayudante_se_eligen_en_transporte(c):
    """Los dos selectores nuevos, y que salgan de la misma lista de capitanes."""
    html = _html()
    i = html.find("function seccionTraslados(")
    bloque = _sin_comentarios(html[i:html.find("async function asignarTraslado(", i)])
    for campo in ("capitan", "ayudante"):
        c.cierto(f"'{campo}'" in bloque, f"la corrida tiene selector de {campo}")
    c.cierto("Capitán" in bloque and "Ayudante" in bloque,
             "y las dos columnas tienen su titulo")
    # Se le quita al selector quien ya esta en el OTRO puesto: ofrecer algo que el
    # servidor va a rechazar es peor que no ofrecerlo.
    c.cierto("c.nombre !== ocupado" in bloque,
             "no se ofrece a quien ya esta en el otro puesto de esa corrida")

    # Y el catalogo tiene su seccion de capitanes.
    c.cierto("Catálogo — Capitanes" in html, "el catalogo tiene seccion de capitanes")
    c.cierto("crearCapitan" in html and "estadoCapitan" in html,
             "con crear y activar/desactivar, como el resto del catalogo")


def las_canceladas_no_salen_en_transporte(c):
    """Lo reporto el lodge: «el dia 8 la habitacion 13 aparece como cancelada y en Opera
    hay una reserva nueva en esa misma fecha y habitacion».

    Las dos existian de verdad. La pantalla de Transporte no filtraba canceladas, asi
    que la hab 13 salia DOS veces el dia 8 —la reserva viva y una de mayo, cancelada—.
    Quien arma el bote no tiene forma de saber cual de las dos filas es la buena."""
    with open(os.path.join(RAIZ, "backend", "main.py"), encoding="utf-8") as f:
        servidor = f.read()
    i = servidor.find("LAS CANCELADAS NO VIAJAN")
    c.cierto(i > 0, "la consulta de transporte dice por que excluye a las canceladas")
    bloque = servidor[i:i + 1400]
    c.igual(bloque.count("res_status != 'CANCELADA'"), 2,
            "y lo filtran las DOS consultas, la de entradas y la de salidas")


def en_el_telefono_cada_fila_es_una_ficha_compacta(c):
    """Lo reporto el lodge: «cuando son muchas, la busqueda es tediosa; necesito que se
    despliegue en forma de lista que facilite la busqueda y la edicion».

    Antes cada celda ocupaba un renglon entero con su etiqueta a la izquierda, asi que
    una fila de siete columnas se abria en SIETE lineas: la cena de catorce habitaciones
    eran casi cien renglones de desplazamiento para encontrar un cuarto.

    Ahora la fila es una ficha de dos o tres lineas: lo que identifica la fila grande y
    sin etiqueta —nadie necesita que le digan que «04» es la habitacion—, el resto
    seguido con su etiqueta pequeña, y lo que se toca en su propio renglon.

    NO se pasa a la tabla de verdad con desplazamiento lateral, que es lo que se pidio
    primero: con siete columnas mide unos 900 px sobre una pantalla de 390, asi que leer
    una fila obligaria a deslizar a los lados en cada renglon. La regla de que nada se
    salga de la pantalla esta medida y probada aqui al lado.
    """
    html = _html()
    movil = _bloque_movil(html)
    c.cierto(movil is not None, "existe el bloque de estilos del telefono")
    if not movil:
        return

    # La fila es una caja que envuelve, no una pila de renglones.
    m = re.search(r"table tr\s*\{([^}]*)\}", movil, re.S)
    c.cierto(m is not None, "la fila tiene su regla en el telefono")
    if m:
        regla = m.group(1)
        c.cierto("display: flex" in regla, "la fila es una ficha que envuelve")
        c.cierto("flex-wrap: wrap" in regla, "y lo que no cabe baja de linea")

    # Las dos primeras columnas, sin etiqueta: son lo que se busca.
    c.cierto('table td[data-col="0"]' in movil,
             "la primera columna se distingue de las demas")
    c.cierto('table td[data-col="0"]::before, table td[data-col="1"]::before' in movil
             or 'data-col="1"]::before' in movil,
             "y las dos primeras van sin etiqueta")
    # Lo que se toca, a renglon completo: una casilla de hora o un boton metidos en una
    # linea compartida se vuelven imposibles de acertar con el dedo.
    c.cierto('table td[data-celda="ancha"]' in movil,
             "lo que lleva un control ocupa su propio renglon")

    # Y la marca la pone la misma funcion que ya pone las etiquetas, leyendo la tabla:
    # asi vale para TODAS las pantallas sin tocar ninguna a mano.
    fn = _funcion(html, "adaptarTablasMovil")
    c.cierto(fn is not None, "adaptarTablasMovil sigue existiendo")
    if fn:
        c.cierto('setAttribute("data-col"' in fn, "marca en que columna va cada celda")
        c.cierto('"data-celda", "ancha"' in fn, "y cual lleva algo que se toca")
        c.cierto('setAttribute("data-encabezado"' in fn,
                 "y marca la fila de encabezados, para esconderla entera")
    # Escondiendo solo sus `th`, la fila seguia ahi: con borde y relleno dejaba una
    # ficha VACIA encabezando cada tabla.
    c.cierto("table tr[data-encabezado]" in movil,
             "la fila de encabezados se esconde entera, no solo sus celdas")


def en_el_telefono_nada_se_sale_de_la_pantalla(c):
    """Lo que reporto el hotel: al navegar, la pantalla se hacia grande o chica y al
    deslizar a la derecha quedaba una franja en blanco.

    La causa era una sola y esta medida: la barra de filtros es hija de un flex y por
    omision un hijo de flex NO se encoge por debajo de su contenido (min-width: auto).
    Con los filtros en una fila que no envuelve, su contenido mide ~1030 px, asi que la
    barra se plantaba en 1030 sobre una pantalla de 390 y estiraba la hoja entera. Su
    `overflow-x: auto` no llegaba a actuar nunca porque la caja no estaba limitada.

    Medido antes del arreglo: Reservas 1022 px, Amenidades 1168, Spa 1020, con el body
    en 390. Despues: las 15 pantallas caben a 320, 360 y 390.
    """
    html = _html()
    movil = _bloque_movil(html)
    c.cierto(movil is not None, "existe el bloque de estilos del telefono")
    if not movil:
        return

    # El min-width: 0 es lo que hace que la barra se pueda encoger. Sin el, el
    # overflow-x de la linea siguiente es decorativo.
    m = re.search(r"\.filterbar\s*\{([^}]*)\}", movil, re.S)
    c.cierto(m is not None, "la barra de filtros tiene su regla en el telefono")
    if m:
        regla = m.group(1)
        c.cierto(re.search(r"min-width:\s*0", regla),
                 "la barra de filtros puede encogerse (min-width: 0)")
        c.cierto("overflow-x: auto" in regla,
                 "y lo que no quepa se desliza dentro de ella, no en la pagina")

    # Las rejillas de cifras traen su numero de columnas en el `style=` de cada pantalla
    # —4, 5, 6...— y en el telefono no caben ni tres. La del Resumen de operacion usa
    # otra clase y se habia quedado fuera: sus cifras salian de 53 px y la hoja se
    # pasaba 13.
    m = re.search(r"\.stats[^{]*\{[^}]*grid-template-columns:[^;]*!important", movil)
    c.cierto(m is not None,
             "las rejillas de cifras se fuerzan a dos columnas en el telefono")
    if m:
        c.cierto("summary-grid" in m.group(0),
                 "incluida la del Resumen de operacion (.summary-grid)")

    # Y la red general: ninguna caja del contenido se pasa del ancho de la pantalla.
    c.cierto(re.search(r"\.header\s*>\s*\*,\s*\.card\s*>\s*\*\s*\{[^}]*min-width:\s*0",
                       movil),
             "los hijos de las tarjetas tampoco estiran a su madre")
    c.cierto(re.search(r"input,\s*select,\s*textarea,\s*img[^{]*\{[^}]*max-width:\s*100%",
                       movil),
             "y ningun campo ni imagen se pasa del ancho")


def _bloque_movil(html):
    """El contenido del @media del telefono, para mirar solo lo que aplica ahi.

    Hay DOS «@media (max-width: 760px)»: uno de una linea suelta y el bloque grande. Se
    busca el que abre con salto de linea, que es el bloque; quedarse con el primero que
    aparezca hace que las comprobaciones miren un trozo que no tiene nada de esto.
    """
    m = re.search(r"@media \(max-width: 760px\)\s*\{\s*\n", html)
    if not m:
        return None
    i = m.start()
    j = html.find("@media", m.end())
    return html[i:j if j > 0 else i + 12000]


def la_tarjeta_de_cada_tour_abre_su_detalle(c):
    """En la agenda, las tarjetas del resumen por tipo de tour se tocan y despliegan
    QUIEN lo guio y QUE DIAS. Sale de los tours que la pantalla ya tiene cargados: si
    fuera otra consulta, la tarjeta y el detalle podrian decir cosas distintas."""
    html = _html()
    c.cierto('onclick="detalleTipoDeTour(' in html, "la tarjeta se puede tocar")
    c.cierto('id="detalle-tipo-tour"' in html, "y tiene donde desplegarse")
    c.cierto("function detalleTipoDeTour" in html, "existe el manejador")
    c.cierto("function vistaDeTipoDeTour" in html, "y quien dibuja el detalle")

    fn = _funcion(html, "vistaDeTipoDeTour")
    c.cierto(fn is not None, "se encuentra la funcion del detalle")
    if fn:
        c.cierto("_agendaRows" in fn,
                 "usa los tours ya cargados y no pide otra consulta")
        c.cierto("porFecha" in fn, "agrupa por FECHA, que es lo que se pidio")
        c.cierto("guia" in fn, "y muestra el guia")
    c.cierto("window._agendaRows = rows" in html,
             "loadAgenda guarda las filas para el detalle")
    # Al guardar un guia la pantalla se redibuja entera; sin esto el panel se cerraba
    # justo despues de asignar, que es cuando se quiere mirar si quedo bien.
    c.cierto("window._tourAbierto" in html, "el detalle abierto se recuerda")


def los_botones_del_menu_van_numerados_en_orden(c):
    """Un salto o un repetido aquí manda a la pantalla de al lado sin avisar."""
    botones = _botones(_html())
    c.cierto(botones, "tiene que haber botones en el menu")
    c.igual([i for i, _ in botones], list(range(len(botones))),
            "los indices de irAPantalla() tienen que ir 0,1,2… sin saltos ni repetidos")


def las_cinco_listas_de_la_interfaz_miden_lo_mismo(c):
    html = _html()
    botones = _botones(html)
    claves = _lista(html, "const CLAVE_PANTALLA")
    filtros = _lista(html, "const FILTRO_DE_PANTALLA")
    cargadores = _cargadores(html)

    c.igual(len(claves or []), len(botones),
            "CLAVE_PANTALLA tiene que tener una entrada por boton del menu")
    c.igual(len(cargadores), len(botones),
            "cargadoresPantalla() tiene que tener un cargador por boton del menu")
    # FILTRO_DE_PANTALLA lleva null en las pantallas sin fecha, y el null no queda
    # recogido por las comillas: se cuentan las comas.
    m = re.search(r"const FILTRO_DE_PANTALLA\s*=\s*\[(.*?)\]", html, re.S)
    cuantos = len([x for x in m.group(1).split(",") if x.strip()]) if m else 0
    c.igual(cuantos, len(botones),
            "FILTRO_DE_PANTALLA tiene que tener una entrada por boton del menu")


def cada_cargador_existe_de_verdad(c):
    """Un nombre mal escrito aquí deja la pantalla en blanco sin decir por qué."""
    html = _html()
    for nombre in _cargadores(html):
        c.cierto(re.search(r"function\s+" + re.escape(nombre) + r"\s*\(", html),
                 f"el cargador {nombre} tiene que existir")


def cada_pantalla_tiene_su_filtro_por_defecto(c):
    html = _html()
    defectos = re.search(r"const DEFECTOS_FILTRO\s*=\s*\{(.*?)\n\};", html, re.S)
    tiene = set(re.findall(r"^\s*(\w+)\s*:", defectos.group(1), re.M)) if defectos else set()
    m = re.search(r"const FILTRO_DE_PANTALLA\s*=\s*\[(.*?)\]", html, re.S)
    usados = set(re.findall(r'"([^"]*)"', m.group(1))) if m else set()
    faltan = usados - tiene
    c.igual(sorted(faltan), [],
            "toda pantalla nombrada en FILTRO_DE_PANTALLA necesita su DEFECTOS_FILTRO")


# Permisos que el servidor conoce y que NO son una pantalla del menu.
#
# 'pasaportes': las fotos se toman desde la columna de Reservas y se ensenan desde el
# boton de cada tour en la Agenda, asi que tiene permiso propio pero no boton.
#
# 'pv_hacienda' y 'pv_bodega': son los dos filtros de una compra externa, y se dan desde
# los botones de la orden dentro de Proveeduria. No son sitios a los que se navegue: son
# dos permisos que parten en dos lo que antes hacia uno, para que quien verifica en el
# punto de entrega no pueda darse el visto bueno en la bodega.
#
# 'combustible': la pestaña de Control de combustible dentro de Controles financieros,
# con permiso propio para que quien lleva el combustible no vea el resto de la hoja. Se
# entra por el boton Finanzas, que ese permiso tambien hace salir (puedeAbrir).
#
# Esta lista tiene que quedarse CORTA. Cada entrada es un permiso que no se encuentra
# navegando, y si crece, el menu deja de ser el mapa de lo que hace el sistema.
SIN_PANTALLA = ["pasaportes", "pv_hacienda", "pv_bodega", "combustible"]


def el_menu_y_los_permisos_del_servidor_dicen_lo_mismo(c):
    """Si el servidor no conoce la pantalla, sus rutas responden 403 y el boton no sale.

    Es el fallo que ya pasó al agregar el Spa: se desplegó bien y no le aparecía a nadie.
    """
    import auth
    claves_ui = _lista(_html(), "const CLAVE_PANTALLA") or []
    claves_servidor = [k for k, _ in auth.PANTALLAS if k not in SIN_PANTALLA]
    c.igual(claves_ui, claves_servidor,
            "CLAVE_PANTALLA y auth.PANTALLAS tienen que ser la MISMA lista en el mismo orden")
    # Y al reves: lo que no tiene pantalla NO puede colarse en las listas por posicion.
    for clave in SIN_PANTALLA:
        c.cierto(clave not in claves_ui,
                 f"«{clave}» es un permiso, no una pantalla: no va en CLAVE_PANTALLA")
        c.cierto(clave in [k for k, _ in auth.PANTALLAS],
                 f"pero el servidor si tiene que conocer el permiso «{clave}»")


def las_que_se_refrescan_solas_existen(c):
    html = _html()
    botones = _botones(html)
    m = re.search(r"const PANTALLAS_QUE_SE_REFRESCAN\s*=\s*\[([^\]]*)\]", html)
    indices = [int(x) for x in re.findall(r"\d+", m.group(1))] if m else []
    fuera = [i for i in indices if i >= len(botones)]
    c.igual(fuera, [],
            "PANTALLAS_QUE_SE_REFRESCAN no puede nombrar un boton que no existe")


def housekeeping_quedo_enganchada_en_las_cinco_listas(c):
    """La pantalla nueva: que no falte en ninguna de las cinco."""
    html = _html()
    claves = _lista(html, "const CLAVE_PANTALLA") or []
    c.cierto("housekeeping" in claves, "housekeeping tiene que estar en CLAVE_PANTALLA")
    c.cierto("loadHousekeeping" in _cargadores(html),
             "y su cargador en cargadoresPantalla()")
    m = re.search(r"const FILTRO_DE_PANTALLA\s*=\s*\[(.*?)\]", html, re.S)
    c.cierto(m and "housekeeping" in m.group(1),
             "y su filtro en FILTRO_DE_PANTALLA")
    c.cierto(re.search(r'irAPantalla\(\d+\)"[^>]*>\s*<span class="largo">Housekeeping', html),
             "y su boton en el menu")

    import auth
    c.cierto("housekeeping" in [k for k, _ in auth.PANTALLAS],
             "y el permiso en el servidor")
    c.cierto("Housekeeping" in auth.PERFILES,
             "con un perfil para crear usuarios de housekeeping rapido")


# ---------------------------------------------------------------------------
# Sin señal
# ---------------------------------------------------------------------------

def no_contestar_no_es_decir_que_no(c):
    """EL FALLO QUE ECHABA AL GUIA DEL SISTEMA.

    `tryAutoLogin` pedia /api/auth/me al abrir. Sin señal ese fetch REVIENTA —no devuelve
    401, revienta— y el catch borraba el token: aparecia la pantalla de entrada, que sin
    internet no se puede pasar. Justo en el puesto del parque, con el guardaparques
    esperando y el pasaporte del huesped dentro de la app.

    La regla, escrita como prueba: el 401 cierra sesion, el fallo de red NO.
    """
    cuerpo = _sin_comentarios(_cuerpo_de_funcion(_html(), "tryAutoLogin"))
    c.cierto("catch" in cuerpo, "tryAutoLogin sigue atrapando el fallo de red")
    # En el catch —lo que pasa cuando NO contesta nadie— no se puede borrar la sesion.
    catch = cuerpo[cuerpo.find("catch"):]
    c.cierto("olvidarSesion()" not in catch,
             "sin señal NO se borra la sesion guardada")
    c.cierto("showApp()" in catch,
             "sin señal se entra igual, con el perfil que ya estaba guardado")
    # Y cuando el servidor SI contesta que no, se sale: esa parte no se puede perder.
    antes = cuerpo[:cuerpo.find("catch")]
    c.cierto("olvidarSesion()" in antes,
             "si el servidor contesta que no, la sesion se cierra de verdad")


def el_perfil_se_guarda_para_poder_entrar_sin_senal(c):
    """Sin el perfil guardado no hay con que dibujar la pantalla, y la correccion de
    arriba no sirve de nada. Se guarda por los DOS caminos que lo traen."""
    html = _html()
    for funcion in ("doLogin", "tryAutoLogin"):
        c.cierto("recordarSesion(" in _sin_comentarios(_cuerpo_de_funcion(html, funcion)),
                 f"{funcion} guarda el perfil para el proximo arranque sin señal")


def sin_senal_no_se_ofrece_borrar_la_cache(c):
    """Es el consejo CONTRARIO al que sirve. Sin señal la copia guardada es lo unico que
    le queda al guia: borrarla en el parque lo deja sin pasaportes y sin tiquetes."""
    cuerpo = _cuerpo_de_funcion(_html(), "mostrarFalloPantalla")
    c.cierto("navigator.onLine" in cuerpo,
             "el aviso de pantalla rota mira si hay señal antes de aconsejar nada")
    i = cuerpo.find("Recargar sin caché")
    j = cuerpo.find("sin señal")
    c.cierto(i > 0 and j > 0 and j < i,
             "el mensaje de sin señal va primero y el de recargar queda para cuando SI hay")


def guardar_sin_senal_se_avisa_no_se_simula(c):
    """Encolar cambios y sincronizarlos despues es otro problema entero. Hacerlo a medias
    seria peor que no hacerlo: el guia creeria que quedo guardado."""
    cuerpo = _sin_comentarios(_cuerpo_de_funcion(_html(), "fetchAuth"))
    c.cierto("navigator.onLine" in cuerpo and "GET" in cuerpo,
             "fetchAuth frena las escrituras cuando no hay señal")
    c.cierto("Sin señal" in cuerpo, "y lo dice con esas palabras, no con «Failed to fetch»")


def la_conexion_no_se_mide_con_lo_que_sale_de_la_cache(c):
    """Sin señal el programa de servicio contesta desde el telefono y la respuesta llega
    igual de bien. Si eso contara como «hay internet», la franja se apagaria sola justo
    cuando mas falta hace.

    Solo valen las rutas que NUNCA se guardan: /api/cambios y /api/auth/me."""
    html = _html()
    cuerpo = _sin_comentarios(_cuerpo_de_funcion(html, "fetchAuth"))
    c.cierto("marcarConexion(true)" not in cuerpo,
             "una respuesta cualquiera NO basta para declarar que hay internet")
    c.cierto("marcarConexion(false)" in cuerpo,
             "pero un fallo de red si enciende la franja")
    sonda = _sin_comentarios(_cuerpo_de_funcion(html, "ponerAlDiaVersion"))
    c.cierto("/api/cambios" in sonda and "marcarConexion" in sonda,
             "la sonda es /api/cambios, que no se guarda nunca")
    # Y esa ruta tiene que seguir fuera de la cache, o la sonda empieza a mentir.
    sw = open(os.path.join(RAIZ, "frontend", "sw.js"), encoding="utf-8").read()
    c.cierto('"/api/cambios"' in sw and "/api/auth/" in sw,
             "el programa de servicio sigue sin guardar las dos rutas de la sonda")


def el_pasaporte_se_mira_y_no_se_guarda(c):
    """Lo pidio el lodge: «que no se descarguen las fotos en el telefono, que solo se
    maneje por vista previa». La foto se enseña en la app y no se ofrece guardarla; la
    clase 'solo-ver' apaga ademas el menu de «guardar imagen» del telefono."""
    html = _html()
    for funcion in ("verPasaporte", "verTiquete"):
        cuerpo = _cuerpo_de_funcion(html, funcion)
        c.cierto("solo-ver" in cuerpo, f"{funcion} enseña la imagen en modo solo ver")
        c.cierto(".download" not in cuerpo,
                 f"{funcion} no ofrece descargar el documento")
    c.cierto("img.solo-ver" in html and "-webkit-touch-callout:none" in html,
             "y el estilo que lo apaga esta definido")
    # El PDF a pantalla completa se agranda DENTRO de la app: window.open sobre un blob
    # se lo pasa al gestor de descargas de Android y acaba en la carpeta de Descargas.
    cuerpo = _sin_comentarios(_cuerpo_de_funcion(html, "verTiquete"))
    c.cierto("window.open" not in cuerpo,
             "agrandar el tiquete no sale de la app (eso lo descargaria en Android)")


def el_resumen_se_puede_ver_por_rango_de_fechas(c):
    """Lo pidio el lodge: «ver la informacion total entre periodos de fechas».

    Se comprueba el camino entero: que el cargador sepa pedir un rango, que haya una
    vista distinta para el periodo y que esa vista NO llame «en casa» a lo que es
    pax-noche — que es el numero que se inventaria si se sumara una foto de un momento.
    """
    html = _html()
    cargador = _sin_comentarios(_cuerpo_de_funcion(html, "loadResumenOperacion"))
    c.cierto('modo = "rango"' in cargador or "modo = 'rango'" in cargador,
             "el resumen sabe pasar a modo rango")
    c.cierto("desde=" in cargador and "hasta=" in cargador,
             "y le pide al servidor el rango")
    c.cierto("vistaResumenPeriodo(" in cargador and "vistaResumenDia(" in cargador,
             "con una vista para cada modo")

    periodo = _sin_comentarios(_cuerpo_de_funcion(html, "vistaResumenPeriodo"))
    c.cierto("Pax-noche" in periodo, "el periodo habla de pax-noche")
    c.cierto("por_dia" in periodo, "y enseña el dia a dia que compone el total")
    # El dia a dia no es decoracion: es lo que hace auditable el total. Sin el, un total
    # que no cuadre con lo que alguien recuerda deja de creerse entero.
    c.cierto("TOTAL" in periodo, "con su fila de total al final")

    # Y el filtro de fechas es el MISMO en las dos vistas: cambiar de una a otra no puede
    # obligar a buscar los botones en otro sitio.
    for vista in ("vistaResumenDia", "vistaResumenPeriodo"):
        c.cierto("barraFechasResumen(" in _cuerpo_de_funcion(html, vista),
                 f"{vista} usa la misma barra de fechas")


def _node():
    """Donde esta node, si esta. Devuelve None si no se encuentra."""
    import shutil
    return shutil.which("node") or next(
        (r for r in (r"C:\Program Files\nodejs\node.exe",
                     r"C:\Program Files (x86)\nodejs\node.exe")
         if os.path.exists(r)), None)


def la_pantalla_entera_se_tiene_que_poder_leer(c):
    """TODA LA INTERFAZ ES UN SOLO <script> DE MEDIO MILLON DE CARACTERES. Un error de
    sintaxis en cualquier rincon no rompe una pantalla: deja la aplicacion ENTERA en
    blanco, sin mensaje, y el resto de las pruebas de esta suite no se entera porque
    todas leen el archivo como TEXTO.

    Me paso escribiendo la pantalla de ordenes de compra: una comilla invertida dentro de
    un comentario HTML que vivia dentro de una plantilla de texto cerro la plantilla. Las
    pruebas pasaban --las 383 de proveeduria incluidas-- y la aplicacion no arrancaba. Lo
    vio el navegador, en la unica comprobacion que no se puede hacer leyendo.
    """
    import subprocess
    import tempfile

    html = _html()
    bloques = re.findall(r"<script>(.*?)</script>", html, re.S)
    c.igual(len(bloques), 1, "la interfaz es un solo bloque de script")

    node = _node()
    if not node:
        # Se dice en vez de pasar en silencio: una comprobacion que no corrio no es una
        # comprobacion que paso.
        print("   (sin node a mano: no se pudo comprobar la sintaxis de la pantalla)")
        return
    ruta = os.path.join(tempfile.mkdtemp(prefix="sintaxis_"), "pantalla.js")
    with open(ruta, "w", encoding="utf-8") as f:
        f.write("\n".join(bloques))
    p = subprocess.run([node, "--check", ruta], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    c.igual(p.returncode, 0,
            "la pantalla es JavaScript valido\n" + (p.stderr or "")[:600])


def _fuera_de_la_hoja_y_de_lo_imprimible(html):
    """El HTML de la aplicacion, sin la hoja de estilos ni la pagina imprimible del QR.

    Son los dos sitios donde un tamano en px esta bien: la hoja decide a proposito que
    la barra de arriba no escale, y la pagina del QR es OTRO documento —ahi '--escala'
    no existe, y un calc() con una variable que no existe tira la linea entera—.
    """
    desde = html.index("</style>") + len("</style>")
    i = html.find("<!doctype html", desde)
    while i >= 0 and "QR lavanderia" not in html[i:i + 600]:
        i = html.find("<!doctype html", i + 1)
    if i < 0:
        return html[desde:]
    return html[desde:i] + html[html.index("</html>", i):]


def el_texto_de_las_filas_crece_cuando_alguien_aprieta_mas_grande(c):
    """EL BOTON A+ FUNCIONABA A MEDIAS, Y ESO ERA PEOR QUE NO FUNCIONAR.

    La barra tiene un boton que agranda el texto en tres pasos, multiplicando por
    '--escala'. Lo obedecian QUINCE reglas de la hoja de estilos. Los 840 tamanos
    escritos a mano dentro de las filas —etiquetas, notas al pie, insignias— no, asi que
    al apretarlo crecian las tablas y las tarjetas y el resto se quedaba igual: en varias
    pantallas la jerarquia se INVERTIA, y el pie de una cifra quedaba del mismo tamano
    que la cifra.

    Quien lo aprieta es alguien que no esta leyendo bien —sol en la pantalla, vista
    cansada, un telefono pequeno—, y lo que recibia era media pantalla sin crecer.
    """
    cuerpo = _fuera_de_la_hoja_y_de_lo_imprimible(_html())
    sueltos = re.findall(r"font-size:\s*\d+(?:\.\d+)?px", cuerpo)
    c.igual(sueltos, [],
            f"ningun tamano escrito a mano se queda sin escalar (hay {len(sueltos)})")
    con_escala = len(re.findall(r"font-size:calc\(var\(--t-[a-z]+\) \* var\(--escala\)\)",
                                cuerpo))
    c.cierto(con_escala > 700,
             f"y los que hay pasan por la escala del sistema (son {con_escala})")


def la_pantalla_usa_los_seis_tamanos_del_sistema_y_no_catorce(c):
    """Habia catorce tamanos distintos donde el sistema define seis: 9.5, 10, 10.5, 11,
    11.5, 12, 12.5, 13, 13.5, 14, 15, 16, 17 y 18 px. Medio pixel de diferencia no se lee
    como jerarquia —no se ve—: se lee como descuido, y obliga a adivinar cada vez que
    alguien escribe una fila nueva."""
    cuerpo = _fuera_de_la_hoja_y_de_lo_imprimible(_html())
    usados = set(re.findall(r"font-size:calc\(var\((--t-[a-z]+)\)", cuerpo))
    conocidos = {"--t-xs", "--t-sm", "--t-md", "--t-lg", "--t-xl", "--t-xxl"}
    c.igual(sorted(usados - conocidos), [], "no se inventan tamanos nuevos")
    c.cierto(len(usados) <= 6, f"se usan los del sistema y no mas (son {len(usados)})")


def la_escala_de_texto_tiene_seis_pasos_y_no_mas(c):
    """Y SE VIGILA LA ESCALA, NO SOLO QUIEN LA USA. Lo que se descosio la primera vez no
    fue usar mal los tokens: fue que cada pantalla nueva escribia el tamano que le
    parecia, y acabaron catorce. Agregar un paso mas a la paleta es la misma puerta,
    solo que por arriba: se puede hacer, pero tiene que ser una decision —cambiar esta
    prueba— y no un descuido."""
    html = _html()
    raiz = html[html.index(":root {"):html.index("* { box-sizing")]
    pasos = sorted(re.findall(r"(--t-[a-z]+)\s*:", raiz))
    c.igual(pasos, ["--t-lg", "--t-md", "--t-sm", "--t-xl", "--t-xs", "--t-xxl"],
            "la escala de texto son estos seis pasos")


def la_pagina_imprimible_no_depende_de_la_escala(c):
    """Es otro documento: ahi '--escala' no esta definida, y una medida que la use se
    descarta entera. La hoja saldria con el texto del tamano que herede."""
    html = _html()
    i = html.find("<!doctype html", html.index("</style>"))
    while i >= 0 and "QR lavanderia" not in html[i:i + 600]:
        i = html.find("<!doctype html", i + 1)
    c.cierto(i > 0, "la pagina imprimible del QR sigue ahi")
    if i > 0:
        imprimible = html[i:html.index("</html>", i)]
        c.cierto("var(--escala)" not in imprimible,
                 "y no usa la escala de la aplicacion")


PRUEBAS = [
    la_pantalla_entera_se_tiene_que_poder_leer,
    el_texto_de_las_filas_crece_cuando_alguien_aprieta_mas_grande,
    la_pantalla_usa_los_seis_tamanos_del_sistema_y_no_catorce,
    la_escala_de_texto_tiene_seis_pasos_y_no_mas,
    la_pagina_imprimible_no_depende_de_la_escala,
    el_estado_del_dia_tiene_un_solo_color_en_toda_la_app,
    ni_una_alergia_ni_un_plazo_se_pintan_como_un_movimiento,
    la_cifra_de_cada_tarjeta_se_lee_de_golpe,
    el_aviso_que_pide_atencion_dura_lo_que_cuesta_leerlo,
    los_botones_se_pueden_tocar_con_el_dedo,
    los_iconos_del_menu_dicen_lo_que_abren,
    los_ninos_se_ven_donde_se_mira_el_pax,
    el_resumen_se_puede_ver_por_rango_de_fechas,
    no_contestar_no_es_decir_que_no,
    el_perfil_se_guarda_para_poder_entrar_sin_senal,
    sin_senal_no_se_ofrece_borrar_la_cache,
    guardar_sin_senal_se_avisa_no_se_simula,
    la_conexion_no_se_mide_con_lo_que_sale_de_la_cache,
    el_pasaporte_se_mira_y_no_se_guarda,
    los_botones_del_menu_van_numerados_en_orden,
    las_cinco_listas_de_la_interfaz_miden_lo_mismo,
    cada_cargador_existe_de_verdad,
    cada_pantalla_tiene_su_filtro_por_defecto,
    el_menu_y_los_permisos_del_servidor_dicen_lo_mismo,
    las_que_se_refrescan_solas_existen,
    housekeeping_quedo_enganchada_en_las_cinco_listas,
    las_etiquetas_del_telefono_cuentan_el_rowspan,
    la_tarjeta_de_cada_tour_abre_su_detalle,
    en_el_telefono_cada_fila_es_una_ficha_compacta,
    en_el_telefono_nada_se_sale_de_la_pantalla,
    quien_se_va_hoy_no_esta_en_casa,
    el_filtro_de_fecha_manda_en_toda_la_pantalla,
    las_canceladas_no_salen_en_transporte,
    las_canceladas_no_salen_en_reservas,
    el_bote_se_elige_en_transporte_y_el_guia_en_la_agenda,
    el_guia_no_se_edita_en_transporte_ni_el_bote_en_la_agenda,
    el_tour_privado_se_ve_y_se_cuenta_aparte,
    la_alergia_se_puede_corregir_desde_la_hoja_de_cocina,
    las_canceladas_no_salen_en_ningun_modulo,
    la_hoja_del_dia_se_puede_ver_antes_de_imprimir,
    imprimir_un_periodo_lleva_todas_sus_paginas,
    la_hoja_se_mueve_de_fecha_sin_cerrar_el_visor,
    las_notas_de_la_hoja_se_escriben_en_la_vista_previa,
    la_tarjeta_de_alergias_se_ve_desde_el_boton_de_alergias,
    el_capitan_y_el_ayudante_se_eligen_en_transporte,
    reservas_muestra_los_ingresos_de_la_fecha_elegida,
    se_pueden_ligar_habitaciones_que_entran_dias_distintos,
    la_ventana_de_ligar_no_lista_toda_la_base,
]


if __name__ == "__main__":
    sys.exit(comun.correr("pantallas del menu", PRUEBAS))
