"""
El lugar compartido: cuando el spa, el Wellness Program y una cena privada caen en el
MISMO sitio el mismo día.

LO PIDIÓ EL LODGE (2027-01-01), con Casa Shebo de ejemplo: «el spa, actividades de
wellness y algunas cenas privadas pueda que se realicen en una misma locación. Cuando esto
sucede necesito que se bloquee». Con dos reglas:

  · UNA CENA necesita el lugar libre DOS HORAS ANTES —se monta la mesa— y, al terminar,
    UNA HORA para recoger. Cena a las 19:00: ni masaje ni wellness ahí desde las 17:00.
  · UN MASAJE (o una sesión de wellness) deja UNA HORA libre antes y después frente a lo
    que sea de otro tipo: masaje a las 17:00 → nada de cena ni wellness desde las 16:00.

Las dos reglas se aplican JUNTAS y en las dos direcciones, y eso es a propósito. Si cada
una se mirara solo desde el lado que la menciona, el resultado dependería de qué se agendó
primero: con la cena de las 19:00 ya puesta, el masaje de las 17:00 se bloquea; pero con
el masaje puesto primero, la cena de las 19:00 entraría (el masaje termina a las 18:00 y
deja su hora). El mismo par de cosas, permitido o no según el orden. Aquí un par choca o
no choca, lo agende quien lo agende.

QUÉ ES «EL MISMO LUGAR». Tres catálogos distintos —lugares de cena privada, lugares del
Wellness Program y el sitio del spa (config_spa.json, «Casa Shebo»)— y se comparan por
NOMBRE, sin mayúsculas ni espacios de más. Un sitio que aparece en dos de ellos ES
compartido, sin otra lista que mantener: si mañana el yoga y las cenas comparten también
la playa, basta con que las dos listas digan «Playa».

El masaje EN LA HABITACIÓN no ocupa ningún lugar compartido: cada cuarto es el suyo.

BLOQUEA, no avisa: lo decidió el lodge, para el personal y para el huésped. Es distinto
de los avisos del spa (una terapeuta apretada se puede absorber); una mesa montándose
encima de una camilla, no.

Lo que NO se mira aquí, porque ya tiene su regla: dos masajes a la vez (las cabinas y las
terapeutas, spa.revisar_choque) y dos actividades de wellness en el mismo lugar
(spa.revisar_choque_wellness).
"""
import datetime

import spa as _spa

# Las reglas del lodge, en minutos.
ANTES_DE_LA_CENA = 120       # montar la mesa
DURACION_CENA = 120          # cuánto dura una cena privada
DESPUES_DE_LA_CENA = 60      # recoger
MARGEN_SPA_WELLNESS = 60     # antes y después de un masaje o una sesión

# Una cena en un lugar compartido SIN hora puesta se toma a esta hora. Dejarla fuera de
# la regla dejaría el lugar sin protección justo cuando alguien olvidó un dato; a esta
# hora es cuando se sirven casi todas.
HORA_CENA_POR_DEFECTO = "19:00"

# El valor que guarda una cita del spa que se da en el cuarto del huésped.
HABITACION = "Habitación"

NOMBRE_TIPO = {"CENA": "una cena privada", "SPA": "un masaje",
               "WELLNESS": "una sesión del Wellness Program"}


class Bloqueo(Exception):
    """La reserva cae encima de otra cosa en el mismo lugar."""

    def __init__(self, mensajes):
        self.mensajes = list(mensajes)
        super().__init__(" ".join(self.mensajes))


def clave(lugar):
    """Cómo se comparan dos nombres de lugar: «Casa Shebo», «casa shebo » son el mismo."""
    return " ".join(str(lugar or "").split()).casefold()


def _hhmm(m):
    # Pasada la medianoche no se da la vuelta: «24:00» se entiende, «00:00» confunde.
    return f"{m // 60:02d}:{m % 60:02d}"


# ---------------------------------------------------------------------------
# El lugar de una cita del spa
# ---------------------------------------------------------------------------

def lugar_del_spa(cfg=None):
    """Dónde está el spa (config_spa.json). Es el sitio de toda cita que no sea en el
    cuarto."""
    return (cfg or _spa.cargar_config()).get("lugar") or _spa.CONFIG_POR_DEFECTO["lugar"]


def lugar_de_cita_spa(valor, cfg=None):
    """Lo que se GUARDA en spa_cita.lugar para una cita del spa: None es «en el spa»
    y HABITACION es en el cuarto. Se guarda None y no «Casa Shebo» para que, si el spa
    cambia de nombre en la configuración, las citas viejas lo sigan.

    Lanza ValueError si es otra cosa: el masaje se da en el spa o en la habitación.
    """
    v = clave(valor)
    if not v or v == clave(lugar_del_spa(cfg)) or v in ("spa", "en el spa"):
        return None
    if v in (clave(HABITACION), "habitacion", "room", "in-room", "en la habitación",
             "en la habitacion"):
        return HABITACION
    raise ValueError(f"Un masaje se da en {lugar_del_spa(cfg)} o en la habitación.")


def lugar_efectivo(cita, cfg=None):
    """El sitio que ocupa una cita, o None si no ocupa ninguno compartido."""
    if _spa.es_wellness(cita):
        return cita.get("lugar") or None
    if clave(cita.get("lugar")) == clave(HABITACION):
        return None
    return lugar_del_spa(cfg)


# ---------------------------------------------------------------------------
# Qué hay en cada lugar ese día
# ---------------------------------------------------------------------------

def _tramo(hora, minutos):
    m = _spa._minutos(hora)
    if m is None:
        return None
    return m, m + int(minutos or 60)


def ocupacion_de_cita(cita, cfg=None):
    """Una cita del spa o del wellness como ocupación: {tipo, lugar, desde, hasta, ...}.
    None si no tiene hora o no ocupa un lugar compartido."""
    lugar = lugar_efectivo(cita, cfg)
    tramo = _tramo(cita.get("hora"), cita.get("minutos"))
    if not lugar or not tramo:
        return None
    return {"tipo": "WELLNESS" if _spa.es_wellness(cita) else "SPA",
            "lugar": lugar, "desde": tramo[0], "hasta": tramo[1],
            "id": cita.get("id"),
            "que": cita.get("servicio_nombre") or cita.get("servicio_codigo") or "",
            "hab": cita.get("room_no")}


def ocupacion_de_cena(lugar, hora, amenidad_id=None, hab=None):
    """Una cena privada como ocupación. Sin lugar no ocupa nada; sin hora, a las 19:00."""
    if not lugar:
        return None
    hora = _spa.normalizar_hora(hora) or HORA_CENA_POR_DEFECTO
    inicio = _spa._minutos(hora)
    return {"tipo": "CENA", "lugar": lugar, "desde": inicio,
            "hasta": inicio + DURACION_CENA, "id": amenidad_id, "que": "cena privada",
            "hab": hab, "hora_supuesta": False}


def ocupaciones_del_dia(conn, fecha, cfg=None):
    """Todo lo que ocupa un lugar compartido ese día: citas del spa y del wellness que
    siguen en pie, y cenas privadas con lugar puesto."""
    if not fecha:
        return []
    cfg = cfg or _spa.cargar_config()
    salida = []
    for fila in conn.execute(
            """SELECT c.id, c.hora, c.minutos, c.programa, c.lugar, c.servicio_codigo,
                      c.estado, s.nombre AS servicio_nombre,
                      COALESCE(r.room_no, c.room_no) AS room_no
               FROM spa_cita c
               LEFT JOIN spa_servicio s ON s.codigo = c.servicio_codigo
               LEFT JOIN reserva r ON r.conf_no = c.conf_no
               WHERE c.fecha = ? AND c.estado IN ({})""".format(
                   ",".join("?" * len(_spa.ESTADOS_QUE_OCUPAN))),
            (fecha, *_spa.ESTADOS_QUE_OCUPAN)):
        o = ocupacion_de_cita(dict(fila), cfg)
        if o:
            salida.append(o)
    import restaurantes as _rest
    for fila in conn.execute(
            f"""SELECT a.id, a.lugar, a.hora, r.room_no
                FROM amenidad_tarea a JOIN reserva r ON r.conf_no = a.conf_no
                WHERE a.fecha = ? AND a.oculta = 0 AND a.lugar IS NOT NULL
                  AND a.lugar <> '' AND r.res_status != 'CANCELADA'
                  AND {_rest._filtro_privada('a')}""", (fecha,)):
        o = ocupacion_de_cena(fila["lugar"], fila["hora"], fila["id"], fila["room_no"])
        if o:
            o["hora_supuesta"] = not _spa.normalizar_hora(fila["hora"])
            salida.append(o)
    return salida


# ---------------------------------------------------------------------------
# La regla
# ---------------------------------------------------------------------------

def _chocan(a, b):
    """¿Estas dos ocupaciones del MISMO lugar no pueden convivir?"""
    if a["tipo"] == b["tipo"]:
        return False          # eso lo miran las reglas de cada uno (ver docstring)
    if "CENA" in (a["tipo"], b["tipo"]):
        cena, otra = (a, b) if a["tipo"] == "CENA" else (b, a)
        desde = cena["desde"] - ANTES_DE_LA_CENA
        hasta = cena["hasta"] + DESPUES_DE_LA_CENA
        return otra["desde"] < hasta and desde < otra["hasta"]
    return (a["desde"] < b["hasta"] + MARGEN_SPA_WELLNESS
            and b["desde"] < a["hasta"] + MARGEN_SPA_WELLNESS)


def _mensaje(nueva, otra, con_habitacion):
    """Por qué no entra, dicho de forma que quien agenda sepa qué hora sí puede usar."""
    lugar = otra["lugar"]
    hab = f" (hab. {otra['hab']})" if con_habitacion and otra.get("hab") else ""
    que = (f"una cena privada a las {_hhmm(otra['desde'])}"
           + (" (sin hora puesta: se toma a las 19:00)" if otra.get("hora_supuesta") else "")
           if otra["tipo"] == "CENA"
           else f"{otra['que'] or NOMBRE_TIPO[otra['tipo']]} de {_hhmm(otra['desde'])} "
                f"a {_hhmm(otra['hasta'])}")
    if otra["tipo"] == "CENA":
        libre = (f"Ahí no se agenda spa ni wellness desde las "
                 f"{_hhmm(max(otra['desde'] - ANTES_DE_LA_CENA, 0))} hasta las "
                 f"{_hhmm(otra['hasta'] + DESPUES_DE_LA_CENA)} (2 horas antes para montar "
                 f"la mesa, 1 hora después para recoger).")
    elif nueva["tipo"] == "CENA":
        dura = nueva["hasta"] - nueva["desde"]
        antes = otra["desde"] - DESPUES_DE_LA_CENA - dura
        despues = otra["hasta"] + ANTES_DE_LA_CENA
        libre = (f"Una cena ahí necesita el lugar libre 2 horas antes y 1 hora después: "
                 f"tendría que empezar a las {_hhmm(despues)} o después"
                 + (f", o a las {_hhmm(antes)} o antes" if antes >= 0 else "") + ".")
    else:
        libre = (f"Entre el spa y el wellness en el mismo lugar se deja 1 hora libre: "
                 f"antes de las {_hhmm(max(otra['desde'] - MARGEN_SPA_WELLNESS, 0))} "
                 f"o desde las {_hhmm(otra['hasta'] + MARGEN_SPA_WELLNESS)}.")
    return f"«{lugar}» tiene {que}{hab}. {libre}"


def conflictos(nueva, ocupaciones, excluir=None, con_habitacion=True):
    """Los mensajes de bloqueo de `nueva` contra lo que ya hay. Vacío si entra.

    `excluir` es ("CITA", id) o ("CENA", id): la propia reserva, para que al moverla no
    choque con su posición vieja. Las citas del spa y del wellness comparten tabla y
    numeración; las cenas tienen la suya, así que el id solo no basta. HOY ES UN
    RESGUARDO y no cambia ningún resultado —dos cosas del mismo tipo nunca chocan aquí
    (ver _chocan), así que nada puede chocar consigo mismo—, y por eso ninguna prueba lo
    puede ver. Deja de ser redundante el día que se agregue aquí un choque entre dos del
    mismo tipo (dos cenas en el mismo lugar, por ejemplo).
    `con_habitacion=False` para lo que ve el huésped, que no tiene por qué saber qué
    cuarto cena esa noche.
    """
    if not nueva:
        return []
    k = clave(nueva["lugar"])
    mensajes = []
    for o in ocupaciones:
        if (excluir and o.get("id") == excluir[1]
                and (o["tipo"] == "CENA") == (excluir[0] == "CENA")):
            continue
        if clave(o["lugar"]) == k and _chocan(nueva, o):
            mensajes.append(_mensaje(nueva, o, con_habitacion))
    return mensajes


def revisar_cita(conn, cita, fecha, excluir_id=None, con_habitacion=True, cfg=None):
    """Los bloqueos de una cita del spa o del wellness que se quiere poner ese día.

    `cita` trae programa, hora, minutos y lugar (el que se va a guardar)."""
    o = ocupacion_de_cita(cita, cfg)
    if not o:
        return []
    return conflictos(o, ocupaciones_del_dia(conn, fecha, cfg),
                      excluir=("CITA", excluir_id) if excluir_id else None,
                      con_habitacion=con_habitacion)


def revisar_cena(conn, fecha, lugar, hora, amenidad_id=None):
    """Los bloqueos de una cena privada que se quiere poner en ese lugar, ese día y a
    esa hora."""
    o = ocupacion_de_cena(lugar, hora, amenidad_id)
    if not o or not fecha:
        return []
    return conflictos(o, ocupaciones_del_dia(conn, fecha),
                      excluir=("CENA", amenidad_id) if amenidad_id else None)


def filtrar_horas(conn, fecha, horas, cita_base, excluir_id=None, cfg=None):
    """De una lista de horas, las que NO quedan bloqueadas en el lugar compartido. Es lo
    que hace que la lista que se ofrece sea la misma que después se acepta."""
    if not horas:
        return []
    if not lugar_efectivo(cita_base, cfg):
        return list(horas)
    ocupaciones = ocupaciones_del_dia(conn, fecha, cfg)
    excluir = ("CITA", excluir_id) if excluir_id else None
    libres = []
    for h in horas:
        o = ocupacion_de_cita(dict(cita_base, hora=h), cfg)
        if not conflictos(o, ocupaciones, excluir=excluir):
            libres.append(h)
    return libres
