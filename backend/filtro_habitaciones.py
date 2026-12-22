"""Qué habitaciones se quieren ver en la hoja de operación.

Lo pidió el lodge para la vista previa del Resumen: «poder elegir las habitaciones que
deseo ver solamente — por ejemplo de la 20 a la 30, o solo la 21 y la 2». Todo lo demás
de la vista previa sigue igual (días, rango, notas, imprimir, PDF); esto solo recorta.

SE RECORTA EL RESUMEN, NO EL DIBUJO. La hoja se arma con `hoja_dia.definicion` a partir
de lo que devuelve `_datos_del_resumen`. Quitando las habitaciones ANTES de eso, todo lo
que la hoja cuenta —ENTRA / SALE / EN CASA, el IN HOUSE, los pax por muelle, los pax de
cada tour— sale ya de las habitaciones elegidas. Recortando solo los renglones, arriba
diría «12 entran» sobre una tabla con tres: un papel que se contradice a sí mismo.

El texto se escribe como se diría: «20-30», «20 a 30», «21, 2», «21 y 2», «20-30, 5».
Los cuartos de la casa de guías van sueltos, como se escriben: «G16».
"""
import re

import habitaciones as _habs


class FiltroInvalido(ValueError):
    """El texto no se entiende como una lista de habitaciones."""


# «del 20 al 30», «20 a 30», «20 hasta 30», «20–30» → «20-30».
_RANGO_EN_PALABRAS = re.compile(
    r"(?:\bdel?\s+)?(\w+)\s*(?:-|–|—|\bal?\b|\bhasta\b)\s*(\w+)", re.IGNORECASE)
_SEPARADORES = re.compile(r"[,;/\s]+|\by\b|\be\b", re.IGNORECASE)
_PALABRAS_DE_RELLENO = {"HAB", "HABS", "HABITACION", "HABITACIÓN", "HABITACIONES",
                        "ROOM", "ROOMS", "LA", "LAS", "DE", "SOLO", "SÓLO", "SOLAMENTE"}


def _sin_ceros(numero):
    return str(int(numero))


def _guia(hab):
    """Un cuarto de guías escrito siempre igual: «31G», «g16» y «G16» son el mismo."""
    return str(_habs.normalizar(str(hab).strip().upper())).upper()


def leer(texto):
    """El filtro escrito, o None si no hay filtro (vacío = todas las habitaciones).

    Devuelve {"rangos": [(20, 30)], "sueltas": {"21", "2"}}. Lanza FiltroInvalido si hay
    algo que no es un número de habitación: un filtro que se tragara el error en silencio
    enseñaría una hoja con menos habitaciones de las pedidas sin que nadie lo notara.
    """
    texto = (texto or "").strip()
    if not texto:
        return None
    texto = texto.replace(".", " ")
    for palabra in _PALABRAS_DE_RELLENO:
        texto = re.sub(rf"\b{palabra}\b\.?", " ", texto, flags=re.IGNORECASE)
    rangos, sueltas = [], set()

    def a_rango(m):
        a, b = m.group(1), m.group(2)
        if not (a.isdigit() and b.isdigit()):
            raise FiltroInvalido(f"«{m.group(0).strip()}» no es un rango de habitaciones")
        a, b = int(a), int(b)
        rangos.append((min(a, b), max(a, b)))
        return " "

    texto = _RANGO_EN_PALABRAS.sub(a_rango, texto)
    for pieza in _SEPARADORES.split(texto):
        pieza = (pieza or "").strip()
        if not pieza:
            continue
        if pieza.isdigit():
            sueltas.add(_sin_ceros(pieza))
        elif _habs.es_de_guia(pieza):
            # Los cuartos de la casa de guías: «G16», o «31G» como lo escribe Opera.
            sueltas.add(_guia(pieza))
        else:
            raise FiltroInvalido(f"«{pieza}» no es un número de habitación")
    if not rangos and not sueltas:
        return None
    return {"rangos": rangos, "sueltas": sueltas}


def incluye(filtro, habitacion):
    """Si la habitación entra en el filtro. Sin filtro entran todas.

    Una reserva SIN habitación asignada no entra cuando hay filtro: quien pidió «de la 20
    a la 30» no la pidió, y no hay forma de saber si será una de ellas.
    """
    if not filtro:
        return True
    hab = str(habitacion or "").strip()
    if not hab:
        return False
    if hab.isdigit():
        n = int(hab)
        return str(n) in filtro["sueltas"] or any(a <= n <= b for a, b in filtro["rangos"])
    return _guia(hab) in filtro["sueltas"]


def describir(filtro):
    """Cómo se escribe el filtro en el papel: «20 a 30 · 2 · 21»."""
    if not filtro:
        return ""
    partes = [f"{a} a {b}" if a != b else str(a) for a, b in sorted(filtro["rangos"])]
    partes += sorted(filtro["sueltas"],
                     key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
    return " · ".join(partes)


def para_archivo(filtro):
    """El mismo filtro, apto para el nombre de un archivo: «hab20-30_2_21»."""
    if not filtro:
        return ""
    partes = [f"{a}-{b}" if a != b else str(a) for a, b in sorted(filtro["rangos"])]
    partes += sorted(filtro["sueltas"],
                     key=lambda x: (0, int(x)) if x.isdigit() else (1, x))
    return "hab" + "_".join(partes)


def _pax(x):
    return (x.get("adl") or 0) + (x.get("chl") or 0)


def recortar_resumen(resumen, filtro):
    """El resumen del día con solo las habitaciones del filtro, y los totales recontados.

    No toca el original: el mismo resumen lo usa la pantalla, que no se filtra.
    """
    if not filtro:
        return resumen
    r = dict(resumen)

    def dentro(x):
        return incluye(filtro, x.get("room_no"))

    for clave in ("ingresos", "salidas", "desayunos", "en_casa"):
        r[clave] = [x for x in resumen.get(clave, []) if dentro(x)]
    confs = {str(x.get("conf_no")) for clave in ("ingresos", "salidas", "desayunos",
                                                 "en_casa")
             for x in r[clave]}

    for clave, lista in (("ingresos", "ingresos"), ("salidas", "salidas"),
                         ("desayunos", "desayunos"), ("en_casa", "en_casa")):
        r[f"total_{clave}"] = len(r[lista])
        r[f"pax_{clave}"] = sum(_pax(x) for x in r[lista])

    # Los muelles: el detalle es por reserva, y de ahí salen los totales del punto.
    puntos = []
    for p in resumen.get("puntos", []):
        detalle = [x for x in p.get("detalle", [])
                   if str(x.get("conf_no")) in confs or dentro(x)]
        if not detalle:
            continue
        nuevo = dict(p, detalle=detalle, entradas=0, salidas=0,
                     pax_entradas=0, pax_salidas=0)
        for x in detalle:
            tipo = "entradas" if str(x.get("tipo") or "").lower().startswith("entrada") \
                else "salidas"
            nuevo[tipo] += 1
            nuevo[f"pax_{tipo}"] += x.get("pax") or 0
        puntos.append(nuevo)
    r["puntos"] = puntos

    r["bts"] = [b for b in resumen.get("bts", [])
                if str(b.get("conf_no")) in confs or dentro(b)]

    # Los tours: solo los que lleva alguna de estas habitaciones, y con SUS pax. El guía
    # y el bote siguen siendo los de la salida —son los mismos para todos los que van—,
    # pero el número de pax es el de las habitaciones elegidas, que es lo que suma la
    # tabla de abajo.
    tours = []
    for t in resumen.get("tours", []):
        pares = []
        for pieza in str(t.get("pax_reservas") or "").split(","):
            conf, _, pax = pieza.partition(":")
            if conf.strip() in confs:
                pares.append((conf.strip(), int(pax or 0) if pax.strip().isdigit() else 0))
        if not pares:
            continue
        tours.append(dict(t, reservas=",".join(c for c, _ in pares),
                          pax_total=sum(p for _, p in pares)))
    r["tours"] = tours

    r["tours_fuera_por_salida"] = [x for x in resumen.get("tours_fuera_por_salida", [])
                                   if not isinstance(x, dict)
                                   or str(x.get("conf_no")) in confs or dentro(x)]
    r["filtro_habitaciones"] = describir(filtro)
    return r
