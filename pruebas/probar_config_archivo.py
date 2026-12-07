"""Que un archivo de configuración no se pueda perder a medias — ni pisar cuando está roto.

POR QUÉ ESTA SUITE. Esto no empezó como una idea: empezó con la foto del teléfono de un
huésped. Abrió el enlace de lavandería desde WhatsApp y le contestó
`{"detail":"Enlace no vÃ¡lido"}`. No era el enlace: el código que lo valida vive en un
archivo JSON al lado de la base, y `open(ruta, "w")` VACÍA el archivo antes de escribir la
primera letra. Un despliegue corta el contenedor cuando quiere, y si lo corta en ese hueco
lo que queda en el disco son cero bytes.

Y entonces NO FALLA NADA, que es lo peor. Quien lo lee recibe un error de JSON, se queda
con los valores por defecto y sigue. La pantalla se ve bien. Lo único que cambia es que
todos los enlaces mandados y todos los QR impresos dejan de abrir.

Lo que volvió la pérdida definitiva fue la línea de al lado: la primera persona que abrió
la pantalla acuñó un código NUEVO encima del archivo roto. Un enlace que hoy no abre se
puede devolver pegando el que ya circula; uno que se pisó, no vuelve.

Son tres reglas y las tres hacen falta, y aquí están fijadas por separado A PROPÓSITO: la
copia de respaldo tapa la falta de atomicidad, así que una sola prueba que mire el VALOR
pasa aunque la escritura vuelva a ser la de antes. Lo comprobé deshaciendo el arreglo: la
prueba pasaba con el archivo cortado por la mitad en el disco.

Y la tercera regla —no acuñar encima de lo ilegible— tiene tres usuarios hoy. Están los
tres listados abajo porque son tres cosas que, si se pierden, no se arreglan desde una
pantalla: hay que reimprimir QR, o pedirle a cada persona que vuelva a activar los avisos
en su teléfono.
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import comun                                     # noqa: E402
import config_archivo as ca                      # noqa: E402

# Una carpeta para toda la suite, y dentro un archivo por prueba: lo que se prueba aquí
# son archivos, así que no pueden compartirse entre pruebas.
BASE = tempfile.mkdtemp(prefix="cfg_archivo_")
_CUENTA = [0]


def _ruta(nombre="config.json"):
    _CUENTA[0] += 1
    carpeta = os.path.join(BASE, str(_CUENTA[0]))
    os.makedirs(carpeta, exist_ok=True)
    return os.path.join(carpeta, nombre)


def _escribir_crudo(ruta, texto):
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(texto)


# ---------------------------------------------------------------------------
# 1. El hueco no existe: se escribe aparte y se mueve encima
# ---------------------------------------------------------------------------

def un_corte_a_mitad_de_guardar_no_deja_el_archivo_cortado(c):
    """EL BUG ORIGINAL, tal cual. Se mira el ARCHIVO EN CRUDO y no el valor que devuelve
    `leer`: leyendo el valor se mide la copia de respaldo, no la escritura, y con el
    `open(ruta,"w")` de antes la prueba pasaba igual con el archivo partido."""
    ruta = _ruta()
    ca.escribir(ruta, {"token": "elBueno", "abre": "07:00"})

    original = ca.json.dump

    def dump_que_muere(datos, f, **kw):
        f.write('{"token": "a')          # alcanza a escribir un pedazo
        raise KeyboardInterrupt("aqui se apago el contenedor")

    ca.json.dump = dump_que_muere
    try:
        ca.escribir(ruta, {"token": "elNuevo", "abre": "06:00"})
        c.cierto(False, "el corte tendria que propagarse")
    except KeyboardInterrupt:
        c.cierto(True, "el corte se propaga en vez de tragarse")
    finally:
        ca.json.dump = original

    with open(ruta, encoding="utf-8") as f:
        crudo = f.read()
    try:
        en_disco = json.loads(crudo)
    except ValueError:
        en_disco = None
    c.cierto(en_disco is not None,
             "el archivo sigue siendo un JSON entero, no un pedazo")
    c.igual((en_disco or {}).get("token"), "elBueno",
            "y con lo de antes adentro: o el viejo entero o el nuevo entero")

    # Y no queda basura suelta en la carpeta con nombre de configuración.
    carpeta = os.path.dirname(ruta)
    sueltos = [n for n in os.listdir(carpeta)
               if n.startswith(".tmp_") and n.endswith(".json")]
    c.igual(sueltos, [], "ni queda el temporal a medias tirado en la carpeta")


def guardar_bien_reemplaza_del_todo(c):
    """Lo obvio, que igual hay que fijar: cuando NO hay corte, se guarda lo nuevo."""
    ruta = _ruta()
    ca.escribir(ruta, {"token": "uno"})
    ca.escribir(ruta, {"token": "dos"})
    datos, estado = ca.leer(ruta)
    c.igual(estado, ca.OK, "se lee sin problema")
    c.igual(datos["token"], "dos", "y lo que hay es lo ultimo que se guardo")


# ---------------------------------------------------------------------------
# 2. La copia del guardado anterior
# ---------------------------------------------------------------------------

def si_el_bueno_no_se_deja_leer_se_lee_la_copia(c):
    ruta = _ruta()
    ca.escribir(ruta, {"token": "elBueno"})
    ca.escribir(ruta, {"token": "elBueno", "abre": "07:00"})   # este deja la copia

    _escribir_crudo(ruta, "")                                   # cero bytes
    datos, estado = ca.leer(ruta)
    c.igual(estado, ca.OK, "con el archivo vacio se lee igual, desde la copia")
    c.igual(datos["token"], "elBueno", "y trae lo que habia")

    _escribir_crudo(ruta, '{"token": "elBu')                    # JSON cortado
    c.igual(ca.leer(ruta)[0]["token"], "elBueno", "con el JSON cortado, tambien")


def una_copia_vacia_no_tapa_la_buena(c):
    """Si lo que hay en el disco YA estaba roto, copiarlo taparia la copia buena que
    quiza todavia estaba ahi. Una copia vacia no es una copia."""
    ruta = _ruta()
    ca.escribir(ruta, {"token": "elBueno"})
    ca.escribir(ruta, {"token": "elBueno"})                     # ahora hay copia buena
    _escribir_crudo(ruta, "")                                   # el bueno se rompe

    ca.escribir(ruta, {"token": "elNuevo"})                     # y encima se guarda otra cosa
    with open(ruta + ".bak", encoding="utf-8") as f:
        c.igual(json.load(f)["token"], "elBueno",
                "la copia sigue siendo la buena, no el archivo vacio")


# ---------------------------------------------------------------------------
# 3. Un archivo ilegible NO es un archivo vacío
# ---------------------------------------------------------------------------

def se_distingue_lo_que_no_existe_de_lo_que_esta_roto(c):
    """De esta distincion cuelga todo lo de abajo. Sin ella, «no se pudo leer» y «no hay
    nada» son la misma cosa, y la unica salida razonable para las dos es generar algo
    nuevo — que es exactamente lo que se llevo el enlace."""
    ruta = _ruta()
    c.igual(ca.estado(ruta), ca.NO_EXISTE, "lo que no se escribio nunca: no existe")

    ca.escribir(ruta, {"token": "x"})
    c.igual(ca.estado(ruta), ca.OK, "lo que se guardo bien: ok")

    _escribir_crudo(ruta, "{roto")
    c.igual(ca.estado(ruta), ca.ILEGIBLE, "lo que esta y no se entiende: ilegible")
    c.igual(ca.leer(ruta)[0], None, "y no se inventan datos para rellenar")

    os.remove(ruta)
    c.igual(ca.estado(ruta), ca.NO_EXISTE, "borrado vuelve a ser «no existe»")


# ---------------------------------------------------------------------------
# Los tres secretos que no se arreglan desde una pantalla
# ---------------------------------------------------------------------------

def ningun_secreto_se_vuelve_a_acunar_encima_de_lo_roto(c):
    """LOS TRES USUARIOS DE LA REGLA, juntos, porque es una sola regla.

      · el enlace de lavanderia — QR pegados en los cuartos y mensajes ya mandados;
      · el enlace de mantenimiento — el mismo QR pegado en trece areas;
      · las llaves de los avisos al celular — las suscripciones de cada telefono estan
        atadas a la llave publica, asi que unas llaves nuevas dejan a TODOS sin avisos,
        en silencio, y cada persona tiene que volver a activarlos a mano.

    En los tres, con el archivo roto se devuelve «no hay» y se deja todo como esta. Que
    algo no funcione se nota y se arregla; que se haya pisado, no se nota y no se
    arregla.
    """
    comun.base_limpia().close()
    import generar_llaves_push as push
    import housekeeping as hk
    import mantenimiento as mt

    casos = [
        ("el enlace de lavanderia", hk.CONFIG_PATH, lambda: hk.token_general()),
        ("el enlace de mantenimiento", mt._ruta_config(), lambda: mt.token()),
    ]
    for nombre, ruta, pedir in casos:
        for r in (ruta, ruta + ".bak"):
            if os.path.exists(r):
                os.remove(r)
        c.cierto(pedir(), f"{nombre} se acuña la primera vez, que no hay nada")

        for r in (ruta, ruta + ".bak"):
            if os.path.exists(r):
                os.remove(r)
        _escribir_crudo(ruta, "{roto")
        c.igual(pedir(), None, f"{nombre} NO se acuña encima de lo roto")
        with open(ruta, encoding="utf-8") as f:
            c.igual(f.read(), "{roto", f"y lo roto de {nombre} se deja como esta")

    # Las llaves de los avisos, que no viven en una configuración sino en su propio
    # archivo, pero cuelgan de la misma regla.
    ruta = _ruta("llaves_avisos.json")
    privada, publica = push.cargar_o_crear(ruta)
    c.cierto(privada and publica, "las llaves se generan la primera vez")
    c.igual(push.cargar_o_crear(ruta), (privada, publica),
            "y la segunda vez son las MISMAS: si cambian, ningun telefono recibe")

    _escribir_crudo(ruta, "{roto")
    if os.path.exists(ruta + ".bak"):
        os.remove(ruta + ".bak")
    c.igual(push.cargar_o_crear(ruta), (None, None),
            "con el archivo roto se arranca sin avisos, en vez de llaves nuevas")
    with open(ruta, encoding="utf-8") as f:
        c.igual(f.read(), "{roto", "y lo roto se deja, por si se puede recuperar")


PRUEBAS = [
    un_corte_a_mitad_de_guardar_no_deja_el_archivo_cortado,
    guardar_bien_reemplaza_del_todo,
    si_el_bueno_no_se_deja_leer_se_lee_la_copia,
    una_copia_vacia_no_tapa_la_buena,
    se_distingue_lo_que_no_existe_de_lo_que_esta_roto,
    ningun_secreto_se_vuelve_a_acunar_encima_de_lo_roto,
]


if __name__ == "__main__":
    try:
        codigo = comun.correr("config_archivo", PRUEBAS)
    finally:
        shutil.rmtree(BASE, ignore_errors=True)
    sys.exit(codigo)
