"""
El spa: citas, horarios y choques.

CÓMO FUNCIONA, Y POR QUÉ ASÍ
----------------------------
El huésped **pide** una cita; el spa la **confirma**. No es una reserva en firme desde el
primer momento. Es como se trabaja hoy en el lodge —la hora se acuerda con el spa— y
tiene una ventaja concreta: el sistema no promete una hora que después no se puede
cumplir porque un tratamiento se alargó o la terapeuta llegó tarde.

Lo que el sistema SÍ aporta, y es lo que no daba el formulario de Google:

  · Avisa de CHOQUES. Con la duración de cada tratamiento, el espacio entre citas y
    cuántas terapeutas hay, sabe cuándo dos citas no caben. Antes dos huéspedes podían
    pedir las 10:00 y nadie se enteraba hasta el día.
  · Sabe QUIÉN es el huésped. La cita queda ligada a su reserva, así que solo ofrece
    días de su estadía y la ficha médica no depende de que escriba bien su habitación.
  · Cruza el BUCEO. La pregunta del formulario se conserva tal cual —es de salud y la
    contesta el huésped— pero además el sistema mira si tiene un tour de buceo cerca de
    la cita y lo señala. Dos redes en vez de una.

El precio en dinero queda fuera a propósito: es otro proceso del hotel.
"""
import os
import json
import datetime
import secrets

CONFIG_PATH = os.path.join(
    os.environ.get("HOTEL_DATA_DIR") or os.path.join(os.path.dirname(__file__), "..", "data"),
    "config_spa.json",
)

# Los valores del lodge. Se pueden cambiar desde la pantalla del spa.
CONFIG_POR_DEFECTO = {
    "abre": "09:30",
    "cierra": "20:00",
    # Espacio entre una cita y la siguiente de la MISMA terapeuta: limpiar la cabina,
    # cambiar sábanas, recibir al siguiente huésped. No es tiempo muerto.
    "minutos_entre": 30,
    # Cada cuántos minutos se ofrecen horas de inicio. 15 da opciones sin marear.
    "paso_minutos": 15,
    # DÓNDE ESTÁ EL SPA (2027-01-01). Un masaje se da aquí o en la habitación del huésped,
    # y este sitio puede ser el mismo de una cena privada o de una clase del Wellness
    # Program: entonces se bloquean entre ellos. Ver lugar_compartido.py.
    "lugar": "Casa Shebo",
}

# EL WELLNESS PROGRAM (2027-01-01). Lo pidió el lodge: un botón en el spa «que trabaje de
# la misma forma que se agenda un tratamiento», con lugares y horas por definir, su enlace
# para el huésped, y en «Nueva cita» poder escoger si es spa o wellness.
#
# Por eso vive en las MISMAS tablas, con una columna `programa`: el itinerario, la hoja
# del día, el resumen, la cancelación cuando cae una reserva y el cambio de cuarto ya
# saben tratar una cita, y una tabla aparte obligaba a enseñárselo a cada uno otra vez —
# que es como en este sistema una regla queda arreglada en un sitio y rota en otro.
#
# Lo que SÍ es distinto es cómo se reparte la hora, y no se mezcla:
#   · SPA: horario de apertura, terapeutas libres, espacio entre citas.
#   · WELLNESS: HORAS FIJAS (las sesiones empiezan a horas establecidas), un CUPO por
#     sesión (una clase de yoga admite a varios) y un LUGAR que no puede tener dos
#     actividades distintas a la vez.
PROGRAMAS = ("SPA", "WELLNESS")
NOMBRE_PROGRAMA = {"SPA": "Spa", "WELLNESS": "Wellness Program"}

CONFIG_WELLNESS_PATH = os.path.join(os.path.dirname(CONFIG_PATH), "config_wellness.json")

# Sin horas: «por definir», dijo el lodge. Mientras esté vacía el huésped no puede pedir
# por su enlace —no hay a qué hora ofrecerle nada— y recepción agenda a mano a la hora
# que acuerde.
CONFIG_WELLNESS_POR_DEFECTO = {"horas": []}
MAXIMO_HORAS_WELLNESS = 24


def programa_de(valor):
    """'SPA' o 'WELLNESS'. Lo que no se reconoce es SPA, que es lo que era todo antes."""
    p = str(valor or "").strip().upper()
    return p if p in PROGRAMAS else "SPA"


def es_wellness(cita_o_servicio):
    return programa_de((cita_o_servicio or {}).get("programa")) == "WELLNESS"


ESTADOS = ("SOLICITADA", "CONFIRMADA", "HECHA", "CANCELADA")
# Las que ocupan a una terapeuta. Una cancelada no estorba, y una hecha ya pasó pero
# sigue ocupando su hueco en el día que se está mirando.
ESTADOS_QUE_OCUPAN = ("SOLICITADA", "CONFIRMADA", "HECHA")


# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------

def cargar_config():
    cfg = dict(CONFIG_POR_DEFECTO)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8-sig") as f:
                guardada = json.load(f)
            if isinstance(guardada, dict):
                cfg.update({k: v for k, v in guardada.items() if k in CONFIG_POR_DEFECTO})
        except (OSError, ValueError):
            # Un archivo torcido no puede dejar el spa sin horario: se siguen usando los
            # valores por defecto, que son los del lodge.
            pass
    return cfg


def guardar_config(cfg):
    limpia = dict(CONFIG_POR_DEFECTO)
    for clave in ("abre", "cierra"):
        if cfg.get(clave) and _minutos(cfg[clave]) is not None:
            limpia[clave] = _hhmm(_minutos(cfg[clave]))
    for clave, minimo, maximo in (("minutos_entre", 0, 180), ("paso_minutos", 5, 60)):
        try:
            limpia[clave] = max(minimo, min(int(cfg[clave]), maximo))
        except (TypeError, ValueError, KeyError):
            pass
    if "lugar" in cfg:
        lugar = " ".join(str(cfg.get("lugar") or "").split())
        if not lugar:
            raise ValueError("Falta el nombre del lugar del spa.")
        if len(lugar) > 60:
            raise ValueError("El nombre del lugar del spa es muy largo.")
        limpia["lugar"] = lugar
    else:
        # Guardar el horario no puede borrar el lugar que ya estaba puesto.
        limpia["lugar"] = cargar_config()["lugar"]
    if _minutos(limpia["cierra"]) <= _minutos(limpia["abre"]):
        raise ValueError("La hora de cierre tiene que ser después de la de apertura.")
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(limpia, f, ensure_ascii=False, indent=2)
    return limpia


def _horas_limpias(horas):
    """Las horas del programa: normalizadas, sin repetir y en orden.

    «7:00», «07:00» y «07:00 » son la misma sesión. Sin normalizar, la misma hora
    saldría dos veces en el enlace del huésped y cada mitad llenaría su propio cupo.
    """
    if isinstance(horas, str):
        horas = horas.replace(";", ",").split(",")
    vistas = set()
    for h in horas or []:
        m = _minutos(h)
        if m is not None:
            vistas.add(m)
    return [_hhmm(m) for m in sorted(vistas)]


def cargar_config_wellness():
    cfg = {"horas": list(CONFIG_WELLNESS_POR_DEFECTO["horas"])}
    if os.path.exists(CONFIG_WELLNESS_PATH):
        try:
            with open(CONFIG_WELLNESS_PATH, encoding="utf-8-sig") as f:
                guardada = json.load(f)
            if isinstance(guardada, dict):
                cfg["horas"] = _horas_limpias(guardada.get("horas"))
        except (OSError, ValueError):
            pass      # un archivo torcido no puede tumbar la pantalla del spa
    return cfg


def guardar_config_wellness(cfg):
    horas_pedidas = (cfg or {}).get("horas")
    if isinstance(horas_pedidas, str):
        horas_pedidas = horas_pedidas.replace(";", ",").split(",")
    horas_pedidas = [h for h in (horas_pedidas or []) if str(h).strip()]
    malas = [str(h).strip() for h in horas_pedidas if _minutos(h) is None]
    if malas:
        raise ValueError(f"Estas horas no tienen el formato hora:minutos: {', '.join(malas)}.")
    horas = _horas_limpias(horas_pedidas)
    if len(horas) > MAXIMO_HORAS_WELLNESS:
        raise ValueError(f"Son demasiadas horas: el máximo es {MAXIMO_HORAS_WELLNESS}.")
    limpia = {"horas": horas}
    os.makedirs(os.path.dirname(CONFIG_WELLNESS_PATH), exist_ok=True)
    with open(CONFIG_WELLNESS_PATH, "w", encoding="utf-8") as f:
        json.dump(limpia, f, ensure_ascii=False, indent=2)
    return limpia


# ---------------------------------------------------------------------------
# Horas
# ---------------------------------------------------------------------------

def _minutos(hhmm):
    """'09:30' -> 570. None si no es una hora."""
    try:
        h, m = str(hhmm).strip().split(":")[:2]
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h * 60 + m
    except (ValueError, AttributeError, TypeError):
        pass
    return None


def _hhmm(minutos):
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def normalizar_hora(hhmm):
    m = _minutos(hhmm)
    return _hhmm(m) if m is not None else None


# Tope del nombre. No es paranoia de formulario público: el nombre sale en la agenda del
# spa, en el dashboard y en la hoja del día, que es un PDF de columnas fijas. Un nombre
# de trescientos caracteres no da error en ninguna parte — desmaqueta la hoja que el
# staff lee por WhatsApp, que es la forma de fallar que nadie reporta.
LARGO_NOMBRE = 60


def nombre_de_la_cita(escrito, titular):
    """Quién recibe el tratamiento: lo que escribió el huésped y, si no escribió, el
    titular de la reserva.

    EN UNA HABITACIÓN DE DOS LA RESERVA TRAE UN SOLO NOMBRE. Lo pidió el lodge: «en
    algunas habitaciones hay 2 pax y no sabemos cuál toma el masaje». Sin preguntarlo, la
    cita entraba siempre a nombre del titular, y eso no falla de forma visible: la cita
    llega completa, con su hora y su ficha médica, solo que a nombre de quien no se va a
    acostar en la camilla. La terapeuta se entera cuando ya está delante.

    Las dos puertas —el enlace del huésped y el alta de recepción— tienen que decidir
    esto IGUAL, así que lo deciden aquí y no cada una por su lado.
    """
    return ((escrito or "").strip()[:LARGO_NOMBRE]
            or (titular or "").strip()[:LARGO_NOMBRE]
            or None)


def _ocupa(cita, cfg, con_espacio=True):
    """(desde, hasta) en minutos del día que esta cita le quita a una terapeuta.

    Se le suma el espacio entre citas AL FINAL: la terapeuta no queda libre en el
    momento en que termina el masaje —hay que limpiar la cabina, cambiar sábanas y
    recibir al siguiente huésped.

    `con_espacio=False` la deja en su duración pelada. Es para dos citas seguidas de la
    MISMA HABITACIÓN, donde ese tiempo no se usa en nada: no hay siguiente huésped que
    recibir ni cabina que voltear. Ver revisar_choque.
    """
    inicio = _minutos(cita.get("hora"))
    if inicio is None:
        return None
    dura = int(cita.get("minutos") or 60)
    fin = inicio + dura
    return inicio, (fin + int(cfg.get("minutos_entre", 30)) if con_espacio else fin)


def _hab(valor):
    """La habitación comparable: «02» y «2» son la misma."""
    texto = str(valor or "").strip().upper()
    return texto.lstrip("0") or texto


def _es_la_misma_habitacion(cita, room_no):
    """¿Esa cita es de la misma habitación que la que se está mirando?

    POR HABITACIÓN Y NO POR NOMBRE, a propósito. El nombre lo escribe el huésped en el
    enlace y en una doble las dos citas suelen entrar a nombre del titular —es justo el
    caso que el lodge reportó—, así que comparando nombres se eximirían unas sí y otras
    no, sin ninguna lógica que el spa pueda seguir. Y la habitación es además lo que de
    verdad importa: el espacio entre citas existe para cambiar de cuarto y de huésped.
    """
    propia = _hab(cita.get("room_no"))
    return bool(propia) and propia == _hab(room_no)


# ---------------------------------------------------------------------------
# Choques
# ---------------------------------------------------------------------------

def revisar_choque(citas_del_dia, hora, minutos, terapeutas, cfg, excluir_id=None,
                   terapeuta=None, room_no=None):
    """¿Cabe una cita a esa hora? Devuelve una lista de avisos (vacía si cabe).

    Dos comprobaciones distintas, y las dos importan:

      · El HORARIO del spa. Una cita que empieza a las 19:30 y dura 90 minutos termina
        a las 21:00, con el spa cerrado desde las 20:00.
      · La CAPACIDAD. Con dos terapeutas caben dos citas a la vez y no tres. Si la cita
        trae terapeuta asignada, se mira solo la de ella: puede haber hueco en general
        y no con la persona que se eligió.

    DOS CITAS SEGUIDAS DE LA MISMA HABITACIÓN NO CHOCAN. Lo pidió el lodge sobre un caso
    real: la hab. 02 con «Soul and Body» de 30′ a las 15:45 y «Jungle Bliss» de 40′ a
    las 16:15, las dos con Hellen. No se solapan ni un minuto —la primera termina
    exactamente cuando empieza la segunda—; lo que saltaba era el espacio ENTRE citas,
    que son 30 minutos para limpiar la cabina y recibir al siguiente huésped. Aquí no
    hay siguiente huésped: es la misma gente en el mismo cuarto, encadenando sus
    tratamientos. Por eso entre citas de la misma habitación se mira solo la duración.

    Lo que sí sigue siendo choque es que se SOLAPEN de verdad, misma habitación o no:
    una terapeuta no puede estar en dos camillas a la vez.

    `room_no` es la habitación de la cita que se está mirando. Sin ella el espacio se
    aplica contra todas, como antes.

    No lo impide, avisa. Es la misma decisión que en la Agenda de tours: el spa sabe si
    puede absorber algo que el sistema ve apretado, y bloquearlo obligaría a inventar
    citas falsas para saltarse el sistema.
    """
    avisos = []
    inicio = _minutos(hora)
    if inicio is None:
        return ["La hora no tiene el formato hora:minutos."]
    dura = int(minutos or 60)
    fin = inicio + dura

    abre, cierra = _minutos(cfg["abre"]), _minutos(cfg["cierra"])
    if inicio < abre:
        avisos.append(f"El spa abre a las {cfg['abre']}.")
    if fin > cierra:
        avisos.append(
            f"Terminaría a las {_hhmm(fin)} y el spa cierra a las {cfg['cierra']}.")

    entre = int(cfg.get("minutos_entre", 30))
    activas = [c for c in citas_del_dia
               if c.get("estado") in ESTADOS_QUE_OCUPAN and c.get("id") != excluir_id]

    def le_quita_el_hueco(c):
        """¿Esa cita y esta no caben juntas?

        El espacio entre citas se quita de LOS DOS LADOS cuando son de la misma
        habitación, porque cualquiera de las dos puede ser la primera: el aviso salía
        por duplicado —una vez desde cada cita— y arreglarlo de un solo lado habría
        dejado la mitad en pie.
        """
        seguida = _es_la_misma_habitacion(c, room_no)
        otra = _ocupa(c, cfg, con_espacio=not seguida)
        if not otra:
            return False
        mia = (inicio, fin if seguida else fin + entre)
        return mia[0] < otra[1] and otra[0] < mia[1]

    if terapeuta:
        for c in activas:
            if (c.get("terapeuta") or "") == terapeuta and le_quita_el_hueco(c):
                avisos.append(
                    f"{terapeuta} ya tiene una cita a las {c.get('hora')} "
                    f"({c.get('servicio_nombre') or c.get('servicio_codigo')}, "
                    f"hab. {c.get('room_no') or '?'}).")
                break
    else:
        # Sin terapeuta elegida: se cuenta cuántas citas se solapan con esta.
        #
        # LAS DEL WELLNESS PROGRAM NO OCUPAN CABINA. Una clase de yoga en el deck no le
        # quita una terapeuta al spa... salvo que la dé una de ellas. Entonces cuenta UNA
        # vez por terapeuta, no una por huésped: seis personas en la misma clase son una
        # sola terapeuta ocupada, no seis.
        solapan = sum(1 for c in activas if not es_wellness(c) and le_quita_el_hueco(c))
        ocupadas_en_wellness = {c.get("terapeuta") for c in activas
                                if es_wellness(c) and c.get("terapeuta") in terapeutas
                                and le_quita_el_hueco(c)}
        solapan += len(ocupadas_en_wellness)
        libres = max(len(terapeutas), 0) - solapan
        if libres <= 0:
            avisos.append(
                f"A esa hora ya hay {solapan} cita(s) y solo hay {len(terapeutas)} "
                f"terapeuta(s). No alcanza.")
    return avisos


def horas_libres(citas_del_dia, minutos, terapeutas, cfg, excluir_id=None, room_no=None):
    """Las horas de inicio en que esa duración cabe con alguna terapeuta.

    Se usa para SUGERIR, no para reservar: el huésped pide una hora y el spa confirma.
    Aun así vale mucho, porque evita que pida una hora que no existe.

    `room_no` va porque las horas que se OFRECEN tienen que ser las mismas que después
    se ACEPTAN: quien ya tiene una cita a las 15:45 puede encadenar la siguiente a las
    16:15, y sin la habitación esa hora no aparecería en la lista aunque al pedirla
    entrara sin problema.
    """
    abre, cierra = _minutos(cfg["abre"]), _minutos(cfg["cierra"])
    paso = int(cfg.get("paso_minutos", 15))
    dura = int(minutos or 60)
    libres = []
    hora = abre
    while hora + dura <= cierra:
        if not revisar_choque(citas_del_dia, _hhmm(hora), dura, terapeutas, cfg,
                              excluir_id=excluir_id, room_no=room_no):
            libres.append(_hhmm(hora))
        hora += paso
    return libres


def terapeuta_sugerida(citas_del_dia, hora, minutos, terapeutas, cfg, excluir_id=None,
                       room_no=None):
    """La primera terapeuta que tiene el hueco libre. None si ninguna.

    Sirve para que el spa no tenga que ir probando: al confirmar una cita se le propone
    quién puede tomarla. Con la habitación, dos citas seguidas del mismo cuarto le caen
    a la MISMA terapeuta — que es lo que el lodge hace y lo que el huésped espera.
    """
    for t in terapeutas:
        if not revisar_choque(citas_del_dia, hora, minutos, terapeutas, cfg,
                              excluir_id=excluir_id, terapeuta=t, room_no=room_no):
            return t
    return None


# ---------------------------------------------------------------------------
# Choques del Wellness Program
# ---------------------------------------------------------------------------

def _tramo(cita):
    """(desde, hasta) en minutos, sin espacio entre citas. None si no tiene hora."""
    inicio = _minutos(cita.get("hora"))
    if inicio is None:
        return None
    return inicio, inicio + int(cita.get("minutos") or 60)


def _se_cruzan(a, b):
    return bool(a and b) and a[0] < b[1] and b[0] < a[1]


def _misma_sesion(c, codigo, hora):
    """¿Esa cita es de la MISMA sesión —misma actividad, misma hora—?

    Es lo que distingue al wellness del spa: seis huéspedes en la clase de yoga de las
    7:00 no chocan entre ellos, comparten sesión. Sin esto, la segunda persona que se
    apunta vería «el deck ya está ocupado» — por su propia clase.
    """
    return (es_wellness(c) and (c.get("servicio_codigo") or "") == (codigo or "")
            and normalizar_hora(c.get("hora")) == normalizar_hora(hora))


def revisar_choque_wellness(citas_del_dia, servicio, hora, cfg_w, excluir_id=None,
                            terapeuta=None, lugar=None):
    """¿Cabe esta persona en esa sesión? Devuelve los avisos (vacío si cabe).

    `servicio` es la actividad: {codigo, nombre, minutos, cupo}. Se miran cuatro cosas:

      · LA HORA, contra las horas establecidas del programa. Si todavía no hay ninguna
        definida no se avisa: recepción agenda a la hora que acuerde.
      · EL CUPO de esa sesión. Con cupo 8, la novena no entra.
      · EL LUGAR: dos actividades distintas no pueden estar en el deck a la vez.
      · QUIEN LA DA: si ya tiene otra cosa a esa hora —otra clase, o un masaje del spa,
        porque las terapeutas pueden dar las dos cosas—.

    Igual que en el spa, en la pantalla esto AVISA y no bloquea; al huésped por su enlace
    sí se le bloquea, porque se iría creyendo que tiene un lugar que no existe.
    """
    avisos = []
    hora = normalizar_hora(hora)
    if hora is None:
        return ["La hora no tiene el formato hora:minutos."]
    codigo = (servicio or {}).get("codigo") or ""
    dura = int((servicio or {}).get("minutos") or 60)
    mio = (_minutos(hora), _minutos(hora) + dura)

    horas = (cfg_w or {}).get("horas") or []
    if horas and hora not in horas:
        avisos.append(f"Las {hora} no es una de las horas del programa "
                      f"({', '.join(horas)}).")

    activas = [c for c in citas_del_dia
               if c.get("estado") in ESTADOS_QUE_OCUPAN and c.get("id") != excluir_id]

    cupo = max(int((servicio or {}).get("cupo") or 1), 1)
    ya = sum(1 for c in activas if _misma_sesion(c, codigo, hora))
    if ya >= cupo:
        avisos.append(f"La sesión de las {hora} ya está llena ({ya} de {cupo}).")

    if lugar:
        for c in activas:
            if (es_wellness(c) and (c.get("lugar") or "") == lugar
                    and not _misma_sesion(c, codigo, hora)
                    and _se_cruzan(mio, _tramo(c))):
                avisos.append(
                    f"«{lugar}» ya está ocupado a las {c.get('hora')} con "
                    f"{c.get('servicio_nombre') or c.get('servicio_codigo')}.")
                break

    if terapeuta:
        for c in activas:
            if ((c.get("terapeuta") or "") == terapeuta
                    and not _misma_sesion(c, codigo, hora)
                    and _se_cruzan(mio, _tramo(c))):
                avisos.append(
                    f"{terapeuta} ya tiene {c.get('servicio_nombre') or c.get('servicio_codigo')} "
                    f"a las {c.get('hora')}.")
                break
    return avisos


def horas_libres_wellness(citas_del_dia, servicio, cfg_w, excluir_id=None):
    """Las horas establecidas en que esa actividad todavía tiene lugar.

    SOLO las establecidas: al huésped no se le ofrece una sesión que el programa no da.
    Sin horas definidas, la lista sale vacía y el enlace se lo dice.
    """
    lugar = (servicio or {}).get("lugar")
    return [h for h in (cfg_w or {}).get("horas") or []
            if not revisar_choque_wellness(citas_del_dia, servicio, h, cfg_w,
                                           excluir_id=excluir_id, lugar=lugar)]


def choques_de(cita, citas_del_dia, terapeutas, cfg, cfg_w):
    """Los avisos de una cita ya guardada, con la regla de SU programa.

    Un solo sitio que decide cuál aplica, para que la agenda, el alta y el cambio de hora
    no puedan mirar una cita de yoga con la regla de las cabinas.
    """
    if not cita.get("hora") or cita.get("estado") == "CANCELADA":
        return []
    if es_wellness(cita):
        servicio = {"codigo": cita.get("servicio_codigo"),
                    "nombre": cita.get("servicio_nombre"),
                    "minutos": cita.get("minutos"),
                    "cupo": cita.get("servicio_cupo") or 1}
        return revisar_choque_wellness(citas_del_dia, servicio, cita["hora"], cfg_w,
                                       excluir_id=cita.get("id"),
                                       terapeuta=cita.get("terapeuta"),
                                       lugar=cita.get("lugar"))
    return revisar_choque(citas_del_dia, cita["hora"], cita.get("minutos"), terapeutas,
                          cfg, excluir_id=cita.get("id"), terapeuta=cita.get("terapeuta"),
                          room_no=cita.get("room_no"))


# ---------------------------------------------------------------------------
# Los lugares del Wellness Program
# ---------------------------------------------------------------------------

class LugarInvalido(Exception):
    """El lugar no se puede guardar o poner así."""


LARGO_LUGAR = 60


def lugares_wellness(conn, solo_activos=False):
    sql = "SELECT id, nombre, activo FROM wellness_lugar"
    if solo_activos:
        sql += " WHERE activo = 1"
    return [dict(r) for r in conn.execute(sql + " ORDER BY nombre COLLATE NOCASE")]


def guardar_lugar_wellness(conn, nombre, lugar_id=None):
    """Agrega un lugar o lo renombra. RENOMBRAR ARRASTRA las actividades y las citas que
    ya lo tenían: sirve para corregir un nombre mal escrito sin dejar citas huérfanas."""
    nombre = " ".join(str(nombre or "").split())
    if not nombre:
        raise LugarInvalido("Falta el nombre del lugar.")
    if len(nombre) > LARGO_LUGAR:
        raise LugarInvalido("El nombre es muy largo.")
    # Se compara aquí y no con LOWER() de SQLite, que no baja las tildes.
    for r in conn.execute("SELECT id, nombre FROM wellness_lugar"):
        if r["nombre"].casefold() == nombre.casefold() and r["id"] != lugar_id:
            raise LugarInvalido(f"Ya existe el lugar «{r['nombre']}».")
    if lugar_id is None:
        cur = conn.execute("INSERT INTO wellness_lugar (nombre) VALUES (?)", (nombre,))
        conn.commit()
        return cur.lastrowid
    antes = conn.execute("SELECT nombre FROM wellness_lugar WHERE id = ?",
                         (lugar_id,)).fetchone()
    if not antes:
        raise LugarInvalido("Ese lugar no existe.")
    conn.execute("UPDATE wellness_lugar SET nombre = ? WHERE id = ?", (nombre, lugar_id))
    conn.execute("UPDATE spa_servicio SET lugar = ? WHERE lugar = ?", (nombre, antes["nombre"]))
    conn.execute("UPDATE spa_cita SET lugar = ? WHERE lugar = ?", (nombre, antes["nombre"]))
    conn.commit()
    return lugar_id


def estado_lugar_wellness(conn, lugar_id, activo):
    """Apagar lo saca de las listas; lo que ya lo tiene se queda como está."""
    n = conn.execute("UPDATE wellness_lugar SET activo = ? WHERE id = ?",
                     (1 if activo else 0, lugar_id)).rowcount
    conn.commit()
    if not n:
        raise LugarInvalido("Ese lugar no existe.")


def lugar_valido(conn, lugar):
    """El nombre del lugar tal como está en el catálogo, None si viene vacío.

    Tiene que existir: un lugar escrito a mano que no está en la lista es el «deck» y
    «Deck » que la lista existe para evitar. Uno APAGADO sí vale, para no obligar a
    cambiarle el lugar a una cita vieja al tocarle la hora.
    """
    lugar = " ".join(str(lugar or "").split())
    if not lugar:
        return None
    for r in conn.execute("SELECT nombre FROM wellness_lugar"):
        if r["nombre"].casefold() == lugar.casefold():
            return r["nombre"]
    raise LugarInvalido(f"«{lugar}» no está en la lista de lugares del Wellness Program.")


# ---------------------------------------------------------------------------
# Cambiar el tratamiento de una cita
# ---------------------------------------------------------------------------

class TratamientoInvalido(Exception):
    """El tratamiento que se pidió no se puede poner en la cita."""


def cambiar_tratamiento(conn, cita_id, codigo):
    """El tratamiento de una cita, SIN cancelarla. Devuelve (codigo, minutos).

    Lo pidió el lodge: «editar el tipo de masaje en caso que el cliente quiera cambiarlo
    y no cancelar del todo la reserva del masaje». Cancelar y volver a crear perdía dos
    cosas: la ficha médica —que es un consentimiento para ESA cita— y el sitio en la
    agenda, que en temporada alta no se recupera.

    LOS MINUTOS SE RECALCULAN, y es la mitad que importa. La duración se copia del
    catálogo al crear la cita, así que cambiar el tratamiento sin tocarla dejaría un
    masaje de 90 minutos ocupando el hueco de 40: la agenda diría que cabe, el aviso de
    choque no saltaría, y el spa lo descubriría con la huésped ya en la camilla.

    Vive aquí, con las demás reglas del spa, y no dentro del endpoint, porque la regla
    de la duración tiene que poder comprobarse sola.
    """
    cita = conn.execute("SELECT * FROM spa_cita WHERE id = ?", (cita_id,)).fetchone()
    if not cita:
        raise TratamientoInvalido("No existe esa cita")
    actual = dict(cita)

    codigo = (codigo or "").strip()
    if not codigo or codigo == actual["servicio_codigo"]:
        return actual["servicio_codigo"], actual["minutos"]

    fila = conn.execute(
        "SELECT codigo, minutos, programa FROM spa_servicio WHERE codigo = ? AND activo = 1",
        (codigo,)).fetchone()
    if not fila:
        raise TratamientoInvalido("Ese tratamiento no está en el catálogo activo")
    # Un masaje no se convierte en una clase de yoga cambiando el selector: son agendas
    # distintas, con reglas distintas, y la cita quedaría contada en la que no es.
    if programa_de(fila["programa"]) != programa_de(actual.get("programa")):
        raise TratamientoInvalido(
            "Esa actividad es de otro programa. Cancela esta cita y crea la nueva.")

    # Si el tratamiento nuevo no trae duración se conserva la que tenía. Dejarla en
    # blanco haría INVISIBLE el choque, que es peor que una duración aproximada.
    minutos = fila["minutos"] or actual["minutos"]
    conn.execute("UPDATE spa_cita SET servicio_codigo = ?, minutos = ? WHERE id = ?",
                 (fila["codigo"], minutos, cita_id))
    return fila["codigo"], minutos


# ---------------------------------------------------------------------------
# Avisos de salud
# ---------------------------------------------------------------------------

def avisos_de_salud(cita, tours_de_buceo=()):
    """Lo que la terapeuta tiene que saber ANTES de empezar.

    La ficha médica la contesta el huésped y se guarda tal cual. Esto solo la traduce a
    avisos: un dato guardado que nadie lee no protege a nadie.

    'tours_de_buceo' son las fechas ISO en que ese huésped tiene buceo según el sistema.
    Se cruza con la fecha de la cita porque la pregunta del formulario depende de que el
    huésped recuerde —y es una pregunta de salud y seguridad, no de logística.
    """
    avisos = []
    if cita.get("embarazo"):
        avisos.append("Embarazo: confirmar qué tratamientos son adecuados.")
    if cita.get("cirugia_reciente"):
        avisos.append("Cirugía reciente: revisar antes de empezar.")
    if cita.get("buceo_24h"):
        avisos.append("Buceó en las últimas 24 h (lo dijo el huésped).")

    fecha = cita.get("fecha")
    if fecha:
        try:
            dia = datetime.date.fromisoformat(str(fecha))
        except ValueError:
            dia = None
        if dia:
            for f in tours_de_buceo:
                try:
                    d = datetime.date.fromisoformat(str(f))
                except (ValueError, TypeError):
                    continue
                dias = (dia - d).days
                if 0 <= dias <= 1:
                    cuando = "el mismo día" if dias == 0 else "el día anterior"
                    avisos.append(
                        f"El sistema tiene un tour de BUCEO {cuando} ({f}). "
                        f"Confirmar con el huésped antes del tratamiento.")
                    break

    texto = " ".join(str(cita.get(c) or "") for c in ("condicion_medica", "alergias")).strip()
    if texto and texto.lower() not in ("no", "ninguna", "ninguno", "n/a", "na", "none"):
        avisos.append("Tiene anotada condición médica o alergia: leer la ficha.")
    return avisos


# ---------------------------------------------------------------------------
# El enlace personal del huésped
# ---------------------------------------------------------------------------

def token_de_reserva(conn, conf_no, crear=True):
    """El código del enlace que se le manda al huésped. Se crea la primera vez.

    Va por RESERVA y no por habitación: el código de la habitación no cambia nunca
    —los QR se imprimen y se pegan— así que serviría para siempre y un huésped anterior
    podría abrir el enlace del siguiente. Este solo vale mientras esa reserva exista.
    """
    fila = conn.execute("SELECT token FROM spa_enlace WHERE conf_no = ?",
                        (conf_no,)).fetchone()
    if fila and dict(fila).get("token"):
        return dict(fila)["token"]
    if not crear:
        return None
    token = secrets.token_urlsafe(9)
    conn.execute(
        "INSERT INTO spa_enlace (conf_no, token) VALUES (?,?) "
        "ON CONFLICT(conf_no) DO UPDATE SET token = excluded.token",
        (conf_no, token))
    conn.commit()
    return token


def reserva_de_token(conn, conf_no, token):
    """La reserva si el código coincide, o None. Nunca dice cuál de los dos falló."""
    if not conf_no or not token:
        return None
    fila = conn.execute("SELECT token FROM spa_enlace WHERE conf_no = ?",
                        (conf_no,)).fetchone()
    if not fila:
        return None
    if not secrets.compare_digest(str(dict(fila)["token"]), str(token)):
        return None
    # adl y chl: con ellos la página sabe si el rooming ya nombra a todo el cuarto. Ver
    # hoja_dia._nombre_legible.
    r = conn.execute(
        """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date, res_status,
                  adl, chl
           FROM reserva WHERE conf_no = ?""", (conf_no,)).fetchone()
    if not r or (dict(r)["res_status"] or "").upper() == "CANCELADA":
        return None
    return dict(r)
