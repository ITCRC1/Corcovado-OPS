"""
Sincronización automática con Opera Cloud.

Cada ciclo trae de Opera las reservas de una ventana de fechas (por defecto desde
ayer hasta 60 días adelante), las traduce al formato del lodge, les aplica las MISMAS
reglas de negocio que al PDF y las carga en la base.

Tres principios rigen este módulo, y los tres existen por la misma razón: el sistema
lo usa recepción para operar el día, y un dato inventado es peor que un dato ausente.

- **Nunca romper la operación.** Si Opera no responde, el ciclo falla en silencio y se
  reintenta más tarde. El sistema sigue trabajando con lo que ya tiene.
- **No cancelar por dudas.** El cargador marca como CANCELADA toda reserva que Opera
  dejó de reportar. Eso solo se activa si se pudo garantizar que la descarga vino
  completa, y se compara contra TODAS las reservas de la ventana —no contra las pocas
  que se cargan en el ciclo—; ante cualquier duda se carga sin cancelar nada.
- **No pisar el trabajo de recepción.** Los puntos de embarque deducidos de texto
  libre entran como "sin confirmar", para que recepción los valide.
"""
import datetime
import json
import os
import threading
import time
import reloj

CONFIG_PATH = os.path.join(
    os.environ.get("HOTEL_DATA_DIR") or os.path.join(os.path.dirname(__file__), "..", "data"),
    "config_opera.json",
)

CONFIG_POR_DEFECTO = {
    "activo": False,
    # CADA CUÁNTO SE HACE EL RECORRIDO PROFUNDO: volver a entrar en TODAS las reservas
    # de la ventana. Es el ciclo caro —ver 'releer_todo_cada_ciclo'— y el que garantiza
    # que no se pierde una alerta nueva.
    "intervalo_minutos": 30,
    # CADA CUÁNTO SE PREGUNTA SOLO POR LO QUE CAMBIÓ. En 0 se apaga.
    #
    # LO PIDIÓ EL LODGE: «que los cambios que se hagan en Opera se actualicen de forma
    # inmediata en la app y que cada 30 minutos ya haga el recorrido profundo de todo».
    # Una reserva editada tardaba hasta 37 minutos en verse —hasta media hora de espera
    # más los 7,5 que tarda el recorrido—, y recepción no tiene cómo saber si lo que mira
    # es de ahora o de hace media hora.
    #
    # POR QUÉ ES BARATO, Y POR QUÉ NO SUSTITUYE AL PROFUNDO. La búsqueda de la ventana
    # entera son 3 o 4 peticiones —200 reservas por página— y ya trae la marca de
    # modificación de cada una; el detalle solo se pide de las que se movieron, que en
    # régimen normal son cero. Son unas 2.000 peticiones más al día sobre las 21.600 que
    # ya cuesta el profundo: un 13% más por bajar la espera de 37 minutos a 3.
    #
    # Lo que NO hace es fiarse de esa marca para todo. El recorrido profundo existe
    # porque una alerta de Opera pasó entera sin verse, y eso sigue igual: el profundo
    # cada 30 minutos no se toca. Esto solo adelanta lo que la marca SÍ sabe decir —que
    # está medido sobre 20 reservas reales: editar la nota la mueve—.
    #
    # Y «inmediato» es esto y no más: Opera no avisa cuando algo cambia, hay que
    # preguntarle. Lo que se puede bajar es cada cuánto se pregunta.
    "minutos_entre_cambios": 3,
    # CUÁNTOS DÍAS ATRÁS SE CONSULTA. Esto NO es un margen de cortesía: es lo que
    # decide si el sistema sigue viendo a los huéspedes que YA ESTÁN EN CASA.
    #
    # Opera solo deja buscar por FECHA DE LLEGADA. Una estadía de 5 noches que empezó
    # hace 3 días tiene su llegada 3 días atrás: si la ventana solo mira desde ayer,
    # esa reserva queda FUERA y el sistema no la vuelve a mirar nunca. No se entera de
    # que el huésped cambió de habitación, ni de que se fue, ni de que canceló.
    #
    # Con 'dias_atras: 1' eso pasó de verdad: un huésped que ya había salido de la
    # habitación 01 seguía apareciendo EN CASA ahí, mientras el que llegaba ese día
    # entraba bien. Dos reservas en el mismo cuarto, y parecía una duplicación.
    #
    # Medido sobre 259 estadías reales: la más larga fue de 8 noches (3 noches es lo
    # normal). Se deja 30 para que ninguna quede afuera ni con margen holgado. Cuesta
    # una página más de búsqueda por ciclo; el detalle solo se pide de lo que cambió.
    "dias_atras": 30,
    "dias_adelante": 60,
    # Cada cuántas horas se repasa TODO, ignorando las marcas de modificación.
    #
    # Es una red de seguridad, no el mecanismo normal. Lo normal es procesar solo lo
    # que cambió, comparando 'lastModifyDateTime'. Eso se comprobó sobre 20 reservas
    # reales: editar la nota SÍ mueve esa marca, así que los tours que recepción
    # agrega después se detectan.
    #
    # Pero si algún día Opera dejara de moverla en algún caso, el fallo sería
    # SILENCIOSO: la reserva se quedaría vieja para siempre y nadie se enteraría hasta
    # el día del tour. El repaso completo cierra esa puerta a un costo bajo —una vuelta
    # más al día sobre una ventana que ya se descarga igual—.
    #
    # En 0 se apaga.
    "horas_repaso_completo": 12,
    # RELEER TODO EN CADA CICLO: las reservas, sus notas, sus alertas, la nota de su PM
    # y los paquetes. Lo pidió el lodge después de que una alerta de Opera pasara entera
    # sin verse: «que cada 30 minutos, cuando actualiza el sistema, lea todas las
    # reservas, notas, alertas, PM si hay y actualizaciones».
    #
    # LO QUE CUESTA, MEDIDO contra la propiedad el 17 de noviembre: la ventana son 90
    # días y 451 reservas vivas, y el detalle de cada una tarda 1,0 s de media (los
    # paquetes, las notas y las alertas SOLO vienen entrando a la reserva una por una;
    # la búsqueda no los entrega). Son unos 7,5 minutos de cada ciclo de 30 y unas
    # 21.600 peticiones al día.
    #
    # LO QUE NO CUESTA es reescribir la base. Releer no es escribir: de cada reserva se
    # calcula una firma de lo que se iba a guardar y se compara con la de la última vez
    # (ver `huella_de`). Lo que no cambió no se toca. Sin eso, reescribir 451 filas cada
    # media hora dispararía sync_log en todas y las pantallas abiertas en el lodge se
    # refrescarían solas cada 30 minutos, sin que nada hubiera cambiado.
    #
    # Apagándolo se vuelve a lo anterior: solo se piden las reservas cuya marca de
    # modificación se movió, más el repaso completo cada 'horas_repaso_completo'.
    "releer_todo_cada_ciclo": True,
    # CUÁNTAS SE ESCRIBEN COMO MUCHO EN UN CICLO.
    #
    # Leer es barato y va por la red; ESCRIBIR es lo que pesa: cada reserva arrastra sus
    # tours, sus amenidades, sus alertas y su itinerario, y todo eso va en una sola
    # transacción. En régimen normal no cambia casi nada y este tope no se nota nunca.
    #
    # Donde sí se nota es en el PRIMER ciclo después de un despliegue: ahí no hay
    # ninguna firma guardada todavía, así que las 451 reservas de la ventana cuentan
    # como cambiadas y se escribirían todas de golpe, segundos después de arrancar el
    # servidor y mientras la plataforma todavía está comprobando que responde. Con el
    # tope, ese arranque se reparte en varios ciclos y lo que queda fuera entra en el
    # siguiente — no se pierde nada, porque su firma sigue sin coincidir.
    #
    # Se escriben primero las reservas MÁS PRÓXIMAS: si algo tiene que esperar media
    # hora, que sea lo de dentro de dos meses y no la llegada de esta tarde.
    "maximo_por_ciclo": 120,
}

# Lo que el ciclo espera antes de su primera vuelta, en segundos.
#
# POR QUÉ. El bucle arranca con 'ultimo = 0', así que la primera vuelta salía de
# inmediato: el contenedor acababa de levantarse y ya estaba pidiéndole a Opera cientos
# de reservas y escribiéndolas, justo mientras la plataforma comprueba que el servidor
# responde. Si esa comprobación no pasa, Railway reinicia el contenedor —y vuelve a
# empezar—. Con el respiro, el servidor queda sirviendo y sano antes de ponerse a
# trabajar. Es lo mismo que ya hace el repaso de avisos por la misma razón.
GRACIA_AL_ARRANCAR = 90

# Estado del último ciclo, para mostrarlo en pantalla. Vive en memoria: es información
# de diagnóstico, no datos de la operación.
_estado = {
    "ultimo_intento": None,
    "ultimo_exito": None,
    "resultado": "nunca ejecutado",
    "detalle": None,
    "reservas_cargadas": 0,
    "descartadas": 0,
    "completo": None,
}
_lock = threading.Lock()


def cargar_config():
    cfg = dict(CONFIG_POR_DEFECTO)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                guardada = json.load(f)
            if isinstance(guardada, dict):
                cfg.update(guardada)
        except (ValueError, OSError):
            # Un archivo de configuración corrupto no puede tumbar el sistema: se
            # sigue con los valores por defecto, que dejan la sincronización apagada.
            pass
    return _corregir_dias_atras(cfg)


def _corregir_dias_atras(cfg):
    """Sube a lo recomendado un 'dias_atras' que quedó guardado por debajo del piso.

    Los archivos de configuración escritos antes de que se midiera esto traen
    'dias_atras: 1', y con ese valor el sistema deja de ver a los huéspedes que ya
    están en casa. La ventana ya se protege sola en ventana(), pero el número guardado
    seguía siendo el viejo: la pantalla mostraba "1 día atrás" mientras el sistema
    consultaba 15, y esa contradicción engaña justo cuando alguien está diagnosticando.

    Solo se toca lo que está POR DEBAJO del piso, que nunca es una elección válida. Un
    valor de 20 o de 45 es deliberado y se respeta tal cual.
    """
    try:
        atras = int(cfg.get("dias_atras"))
    except (TypeError, ValueError):
        atras = None
    if atras is not None and atras >= DIAS_ATRAS_MINIMOS:
        return cfg

    cfg["dias_atras"] = CONFIG_POR_DEFECTO["dias_atras"]
    # Se deja escrito para que el archivo diga lo mismo que hace el sistema. Si no se
    # puede escribir, no importa: la corrección ya está aplicada en memoria y se vuelve
    # a aplicar en la siguiente lectura.
    try:
        if os.path.exists(CONFIG_PATH):
            guardar_config(cfg)
    except OSError:
        pass
    return cfg


def dias_de_ventana(cfg=None):
    """Los días hacia atrás y hacia adelante que se van a consultar DE VERDAD.

    Existe para que la pantalla muestre lo efectivo y no lo guardado. Son la misma
    cosa desde que cargar_config() corrige los valores viejos, pero el piso sigue
    estando y este es el único lugar que lo sabe.
    """
    cfg = cfg or cargar_config()
    try:
        atras = int(cfg.get("dias_atras", 30) or 0)
    except (TypeError, ValueError):
        atras = 30
    try:
        adelante = int(cfg.get("dias_adelante", 60) or 60)
    except (TypeError, ValueError):
        adelante = 60
    return max(atras, DIAS_ATRAS_MINIMOS), adelante


def guardar_config(cfg):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    return cfg


def esta_configurado():
    """Hay credenciales suficientes para intentar la conexión."""
    import opera_cloud as oc
    return not oc._faltantes()


def faltantes():
    import opera_cloud as oc
    return oc._faltantes()


# Lo mínimo que se puede mirar hacia atrás, aunque alguien configure menos.
#
# Es un piso a propósito, no una preferencia. Poner menos días de los que dura una
# estadía deja de ver a los huéspedes que están en casa —Opera solo busca por fecha de
# llegada—, y el sistema pierde sus cambios de habitación, sus salidas y sus
# cancelaciones sin dar ningún error. Ya pasó una vez con 'dias_atras: 1'.
#
# La estadía más larga medida en la propiedad fue de 8 noches; 15 deja margen.
DIAS_ATRAS_MINIMOS = 15


def ventana(cfg=None):
    """El rango de fechas de llegada que se le pide a Opera.

    Se respeta lo configurado, salvo que sea menos que DIAS_ATRAS_MINIMOS: ahí manda el
    piso. Ver el comentario de 'dias_atras' en CONFIG_POR_DEFECTO para el porqué.
    """
    atras, adelante = dias_de_ventana(cfg)
    hoy = reloj.hoy()
    desde = hoy - datetime.timedelta(days=atras)
    hasta = hoy + datetime.timedelta(days=adelante)
    return desde.isoformat(), hasta.isoformat()


def estado():
    with _lock:
        return dict(_estado)


def _anotar(**campos):
    with _lock:
        _estado.update(campos)


# ---------------------------------------------------------------------------
# Historial en la base: lo único que sobrevive a un reinicio
# ---------------------------------------------------------------------------
# El estado de arriba vive en memoria, así que cada redespliegue lo borra y la pantalla
# vuelve a decir "nunca ejecutado" — sin poder distinguir eso de "está apagada". Con el
# historial en la base se puede responder "¿sincronizó ayer?" y se ve de un vistazo si
# algo lleva días fallando.

# Cuántos ciclos se conservan. A 48 por día (cada 30 min) son unos 20 días, que es de
# sobra para ver una racha de fallos. No se guarda más porque esto es diagnóstico: la
# tabla no puede crecer sin fin en un disco que también tiene la operación.
CICLOS_QUE_SE_GUARDAN = 1000


def _anotar_ciclo(resumen, disparo, segundos):
    """Deja el ciclo escrito en la base. No puede fallar hacia afuera.

    Si esto reventara, tumbaría una sincronización que ya salió bien por no poder
    escribir su propia bitácora — exactamente al revés de lo que se busca.
    """
    try:
        from init_db import get_connection
        conn = get_connection()
        try:
            conn.execute(
                """INSERT INTO opera_ciclo
                   (ocurrio_en, resultado, disparo, reservas_cargadas, revisadas,
                    descartadas, completo, segundos, detalle, ventana_desde, ventana_hasta)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (reloj.marca(),
                 str(resumen.get("estado") or "DESCONOCIDO"),
                 disparo,
                 int(resumen.get("reservas_cargadas") or 0),
                 int(resumen.get("revisadas") or 0),
                 int(resumen.get("descartadas") or 0),
                 None if resumen.get("completo") is None else int(bool(resumen["completo"])),
                 round(float(segundos), 1),
                 _detalle_del_resumen(resumen),
                 resumen.get("desde"), resumen.get("hasta")))
            # Se purga aquí y no en una tarea aparte: es una fila por ciclo, así que el
            # borrado casi nunca encuentra nada que hacer.
            conn.execute(
                """DELETE FROM opera_ciclo WHERE id NOT IN
                   (SELECT id FROM opera_ciclo ORDER BY id DESC LIMIT ?)""",
                (CICLOS_QUE_SE_GUARDAN,))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _detalle_del_resumen(resumen):
    """El texto que explica un fallo, o los problemas de un ciclo que igual salió bien."""
    partes = []
    for clave in ("mensaje", "detalle"):
        v = resumen.get(clave)
        if v and v not in partes:
            partes.append(str(v))
    for p in resumen.get("problemas_secundarios") or []:
        partes.append(str(p))
    return " · ".join(partes)[:500] or None


def historial(limite=30):
    """Los últimos ciclos, del más reciente al más viejo. Nunca lanza excepción.

    Devuelve lista vacía si la tabla todavía no existe: en una base que no arrancó con
    el esquema nuevo, la pantalla debe mostrarse igual, sin historial.
    """
    try:
        from init_db import get_connection
        conn = get_connection()
        try:
            filas = conn.execute(
                """SELECT ocurrio_en, resultado, disparo, reservas_cargadas, revisadas,
                          descartadas, completo, segundos, detalle
                     FROM opera_ciclo ORDER BY id DESC LIMIT ?""",
                (max(int(limite), 1),)).fetchall()
        finally:
            conn.close()
        return [dict(f) for f in filas]
    except Exception:
        return []


def resumen_de_dias(dias=7):
    """Cuántos ciclos hubo y cuántos fallaron por día. Es la respuesta a "¿sincronizó ayer?".

    Un día sin ninguna fila significa que ese día el sistema no sincronizó — o porque
    estaba apagado, o porque el servidor estuvo caído. Las dos cosas hay que verlas.
    """
    try:
        from init_db import get_connection
        conn = get_connection()
        try:
            filas = conn.execute(
                """SELECT substr(ocurrio_en, 1, 10)                         AS dia,
                          COUNT(*)                                          AS ciclos,
                          SUM(CASE WHEN resultado IN ('OK','SIN_CAMBIOS')
                                   THEN 1 ELSE 0 END)                       AS buenos,
                          SUM(reservas_cargadas)                            AS cargadas,
                          MAX(ocurrio_en)                                   AS ultimo
                     FROM opera_ciclo
                    GROUP BY dia ORDER BY dia DESC LIMIT ?""",
                (max(int(dias), 1),)).fetchall()
        finally:
            conn.close()
        return [dict(f) for f in filas]
    except Exception:
        return []


def sincronizar(cargar=True, disparo="MANUAL", solo_cambios=False):
    """Un ciclo completo. Devuelve un resumen; nunca lanza excepción hacia afuera.

    'disparo' dice quién lo pidió: el reloj ('AUTOMATICO'), la pasada corta de cambios
    ('CAMBIOS') o alguien apretando el botón ('MANUAL'). Queda guardado porque es lo
    primero que se pregunta cuando algo se ve raro, y hasta ahora no había forma de
    saberlo.

    'solo_cambios' es la pasada corta: se busca la ventana entera igual —de ahí salen
    las marcas de modificación y la lista completa que decide las cancelaciones— pero no
    se vuelve a entrar en cada reserva. Ver 'minutos_entre_cambios'.

    La vista previa (cargar=False) no se anota: no cambia nada, y ensuciaría el
    historial con filas que no representan un ciclo de verdad.
    """
    comenzo = time.time()
    resumen = _sincronizar(cargar=cargar, solo_cambios=solo_cambios)
    if cargar and not _es_una_pasada_callada(resumen, solo_cambios):
        _anotar_ciclo(resumen, disparo, time.time() - comenzo)
    return resumen


def _es_una_pasada_callada(resumen, solo_cambios):
    """Una pasada corta que no encontró nada NO se anota, y es a propósito.

    El historial se guarda recortado a los últimos CICLOS_QUE_SE_GUARDAN ciclos, y está
    para responder «¿sincronizó ayer?» y para ver una racha de fallos. Anotando también
    las pasadas cortas serían unas 500 filas al día en vez de 48: el historial pasaría de
    cubrir veinte días a cubrir uno, y la pregunta que esa tabla existe para contestar
    dejaría de tener respuesta.

    Lo que SÍ se anota de una pasada corta: cuando trajo algo y cuando falló. Es decir,
    todo lo que alguien podría querer mirar después.
    """
    return solo_cambios and resumen.get("estado") == "SIN_CAMBIOS"


def _sincronizar(cargar=True, solo_cambios=False):
    import opera_cloud as oc
    import opera_mapeo as om

    _anotar(ultimo_intento=reloj.marca())

    faltan = faltantes()
    if faltan:
        mensaje = "Faltan credenciales de Opera Cloud: " + ", ".join(faltan)
        _anotar(resultado="SIN_CONFIGURAR", detalle=mensaje)
        return {"estado": "SIN_CONFIGURAR", "mensaje": mensaje}

    desde, hasta = ventana()
    try:
        crudas, completo = oc.traer_todas_las_reservas(desde, hasta)
    except Exception as e:
        # Cubre falta de internet, Opera caída, credenciales vencidas. No se toca la
        # base: se reintenta en el próximo ciclo con lo que ya estaba cargado.
        detalle = str(e).splitlines()[0][:300]
        _anotar(resultado="SIN_CONEXION", detalle=detalle)
        return {"estado": "SIN_CONEXION", "mensaje": "No se pudo consultar Opera Cloud",
                "detalle": detalle}

    reservas, descartadas = om.mapear_lote(crudas)

    if not cargar:
        # Se le pasan los bloques que la propiedad concede para que un campo vacío se
        # explique por su causa real: falta el bloque, o falla la ruta.
        bloques = oc.bloques_recordados()
        # En la vista previa se pide el detalle de unas pocas reservas, para que el
        # diagnóstico muestre los tours de verdad y no una lista vacía. No se guarda
        # nada: es solo para mirar.
        #
        # La muestra se REPARTE a lo largo de la ventana, no se toman las primeras.
        #
        # Esto no es un detalle: las primeras reservas de la ventana son las de la
        # fecha más antigua, y en el lodge suelen ser un bloque entero de cuartos de
        # cortesía y de personal, que no llevan tours. Con esa muestra la vista previa
        # informaba "0 tours" y parecía que la conexión no sirve. El mismo error de
        # muestreo ya costó dos diagnósticos equivocados; aquí queda cerrado.
        candidatas = [x for x in reservas
                      if (x.get("res_status") or "") not in ("SALIO", "CANCELADA")]
        candidatas = candidatas or reservas
        paso = max(len(candidatas) // 8, 1)
        muestra = candidatas[::paso][:8]
        detalles = _traer_detalles(muestra)
        return {"estado": "VISTA_PREVIA", "desde": desde, "hasta": hasta,
                "recibidas": len(crudas), "mapeadas": len(reservas),
                "descartadas": descartadas, "completo": completo,
                "bloques": bloques, "manda_en": sorted(alcance_de_opera()),
                "detalle_de_muestra": len(muestra),
                "tours_en_la_muestra": detalles["tours"],
                "paquetes_sin_reconocer": sorted(detalles["desconocidos"]),
                "diagnostico": om.diagnostico(crudas, bloques=bloques,
                                              con_detalle=muestra)}

    if not reservas:
        detalle = f"Opera devolvio {len(crudas)} registros y ninguno se pudo usar"
        _anotar(resultado="SIN_RESERVAS", detalle=detalle,
                reservas_cargadas=0, descartadas=descartadas, completo=completo)
        return {"estado": "SIN_RESERVAS", "recibidas": len(crudas),
                "descartadas": descartadas, "mensaje": detalle}

    from importer import build_review_batch_desde_reservas
    from loader import load_batch
    from validations import validar_todos_los_tours

    # QUÉ SE LE PIDE A OPERA EN ESTE CICLO.
    #
    # Lo normal ahora es pedirlo TODO: las notas, las alertas y los paquetes solo vienen
    # entrando a cada reserva una por una, así que la única forma de no perderse una
    # alerta nueva es volver a entrar. Lo pidió el lodge y está medido en
    # 'releer_todo_cada_ciclo'.
    #
    # Pedirlo todo NO es escribirlo todo: lo que no cambió se descarta más abajo, por su
    # firma. Antes esto se resolvía aquí, comparando la marca de modificación de Opera
    # —que es más barato pero se fía de que Opera la mueva siempre—, y eso sigue estando
    # para quien apague la relectura completa.
    #
    # EN LA PASADA CORTA NO SE RELEE NADA, y el repaso de reloj tampoco se consulta:
    # `_toca_repaso_completo` marca el momento en cuanto contesta que sí, así que
    # preguntárselo desde aquí le robaría el turno al recorrido profundo —el repaso se
    # daría por hecho sin que nadie hubiera releído nada—.
    cfg_ciclo = cargar_config()
    releer_todo = bool(cfg_ciclo.get("releer_todo_cada_ciclo"))
    if solo_cambios:
        repaso = False
    else:
        repaso = releer_todo or _toca_repaso_completo(cfg_ciclo)
    if repaso:
        # Se procesan todas, sin mirar las marcas. Ver 'horas_repaso_completo'.
        nuevas, cambiadas, iguales = [], list(reservas), []
    else:
        nuevas, cambiadas, iguales = _separar_por_cambio(reservas)
    a_cargar = nuevas + cambiadas

    # La limpieza de duplicadas va sobre TODAS las reservas de la ventana, no solo
    # sobre las que se van a cargar, y ANTES de la salida por "sin cambios".
    #
    # Ayer esto corría solo sobre 'a_cargar' y quedaba un hueco: una reserva que ya
    # estaba al día no se cargaba, así que su fila duplicada —la que dejó la versión
    # que guardaba el número equivocado— no se limpiaba NUNCA. Y como el ciclo salía
    # por "sin cambios", tampoco llegaba a intentarlo. El hotel seguía viendo la
    # duplicada aunque la corrección ya estuviera desplegada.
    problemas = []
    unificadas = _con_cuidado("unificar duplicadas",
                              lambda: _unificar_numero_viejo(reservas), 0, problemas)

    if not a_cargar:
        _anotar(ultimo_exito=reloj.marca(),
                resultado="SIN_CAMBIOS", detalle="; ".join(problemas) or None,
                reservas_cargadas=0,
                descartadas=descartadas, completo=completo)
        return {"estado": "SIN_CAMBIOS", "desde": desde, "hasta": hasta,
                "revisadas": len(reservas), "nuevas": 0, "cambiadas": 0,
                "sin_cambio": len(iguales), "completo": completo,
                "duplicadas_unificadas": unificadas,
                "problemas_secundarios": problemas}

    # El detalle de cada reserva que cambió: de ahí salen los tours con su fecha, el
    # régimen y las amenidades. Una petición por reserva, y solo por las que cambiaron.
    detalles = _traer_detalles(a_cargar)

    # Y lo que el grupo tiene escrito en la nota de su habitación PM. Va DESPUÉS de los
    # detalles a propósito: primero cada habitación lee la suya, y solo las que quedaron
    # sin itinerario reciben el del grupo. Ver opera_mapeo.notas_de_los_bloques.
    con_nota_de_grupo = _con_cuidado(
        "notas de grupo", lambda: _repartir_notas_de_los_bloques(crudas, a_cargar),
        0, problemas)

    # Aplicar las reglas del lodge y guardar. Va todo en el mismo resguardo porque es
    # lo único que no se puede dejar pasar en silencio: si falla, hay que decir POR QUÉ.
    #
    # Aquí adentro entra texto escrito a mano —el itinerario de las notas de Opera—, y
    # eso trae de todo: un día 31 en un mes de 30, erratas, números de más. Una nota
    # mal escrita puede costar ese tour; no puede costar la sincronización del hotel.
    manda = alcance_de_opera()
    sin_cambio_real = aplazadas = 0
    try:
        lote = build_review_batch_desde_reservas(a_cargar)
        # Las amenidades que Opera entrega como paquete se agregan DESPUÉS del
        # importador, porque el importador las deduce del texto y aquí no hay texto:
        # las sobrescribiría con una lista vacía.
        _sumar_amenidades_de_opera(lote)
        # Y AQUÍ SE CAE LO QUE NO CAMBIÓ. Se lee todo, se aplica todo, y justo antes de
        # escribir se compara con la firma de la última vez. Ver `huella_de`.
        sin_cambio_real = _quitar_lo_que_no_cambio(lote)
        # Y lo que cambió se escribe con tope, empezando por lo más próximo. Ver
        # 'maximo_por_ciclo': el que de verdad importa es el primer ciclo tras un
        # despliegue, cuando todavía no hay ninguna firma guardada.
        aplazadas = _dejar_para_el_siguiente_ciclo(lote, cfg_ciclo)
        # Solo se permite cancelar ausentes si la descarga vino completa. Con una lista
        # parcial, "no vino en el lote" no significa "cancelada": significa que falta,
        # y cancelarla sacaría de la agenda a un huésped que sí llega.
        #
        # Y se le pasan TODAS las reservas de la ventana, no solo las que se cargan.
        # 'lote' trae únicamente lo que cambió —eso es a propósito—, así que el lote no
        # sirve para saber quién sigue vivo en Opera. Sin esta línea, un cambio en una
        # reserva cancelaba a todas las que llegaban ese mismo día.
        load_batch(lote, fuente_pdf=f"Opera Cloud {desde}/{hasta}",
                   marcar_ausentes_como_canceladas=bool(completo),
                   manda_en=manda,
                   vistas_por_la_fuente=reservas)
    except Exception as e:
        detalle = f"{type(e).__name__}: {str(e).splitlines()[0][:250]}"
        _anotar(resultado="ERROR_AL_CARGAR", detalle=detalle)
        return {"estado": "ERROR_AL_CARGAR", "desde": desde, "hasta": hasta,
                "mensaje": "Opera respondió bien, pero falló al procesar o guardar",
                "detalle": detalle,
                "reservas_que_se_intentaban": len(a_cargar)}

    # Los avisos y validaciones tampoco pueden tumbar el ciclo: son útiles, pero
    # secundarios frente a tener las reservas al día.
    alertas = _con_cuidado("validar tours", validar_todos_los_tours, [], problemas)
    alertas += _con_cuidado("avisar paquetes sin mapear",
                            lambda: _avisar_paquetes_desconocidos(
                                detalles["desconocidos"]), [], problemas)
    alertas += _con_cuidado("avisar cuartos con dos reservas",
                            _avisar_cuartos_con_dos_reservas, [], problemas)
    alertas += _con_cuidado("avisar regimen en conflicto",
                            lambda: _avisar_regimen_en_conflicto(a_cargar), [],
                            problemas)

    # El ciclo fue bien: las reservas están al día. Si alguna limpieza falló, se dice,
    # pero no se presenta como si la sincronización hubiera fracasado.
    # LAS CARGADAS SON LAS QUE SE ESCRIBIERON, no las que se leyeron. Con la relectura
    # completa se le pide el detalle a todas, así que contar las leídas diría «451
    # cargadas» cada media hora y el registro dejaría de significar nada.
    escritas = len(a_cargar) - sin_cambio_real - aplazadas
    _anotar(ultimo_exito=reloj.marca(),
            resultado="OK", detalle="; ".join(problemas) or None,
            reservas_cargadas=escritas,
            descartadas=descartadas, completo=completo)
    return {"estado": "OK", "desde": desde, "hasta": hasta,
            "problemas_secundarios": problemas,
            "revisadas": len(reservas),
            "reservas_cargadas": escritas,
            "releidas": len(a_cargar),
            "sin_cambio_real": sin_cambio_real,
            # Las que se quedaron para el ciclo siguiente por el tope de escritura.
            "aplazadas": aplazadas,
            "releer_todo_cada_ciclo": releer_todo,
            "nuevas": len(nuevas), "cambiadas": len(cambiadas),
            "sin_cambio": len(iguales),
            "repaso_completo": repaso,
            "duplicadas_unificadas": unificadas,
            "descartadas": descartadas,
            # De qué está mandando Opera. Se devuelve para que la pantalla pueda decir
            # con claridad qué sigue viniendo del PDF.
            "manda_en": sorted(manda),
            "detalles_pedidos": detalles["pedidos"],
            "detalles_con_error": detalles["errores"],
            "tours_de_opera": detalles["tours"],
            "paquetes_sin_reconocer": sorted(detalles["desconocidos"]),
            # Cuántas habitaciones tomaron el itinerario de la nota de su grupo. Se
            # informa para que se vea que esa información existe y de dónde sale.
            "con_nota_de_grupo": con_nota_de_grupo,
            "alertas_generadas": len(alertas), "completo": completo}


def _traer_detalles(reservas):
    """Le pide a Opera el detalle de cada reserva y se lo incorpora.

    Una petición por reserva. Es la única forma: la búsqueda no entrega los paquetes
    —Oracle rechaza ese bloque— y entrar a la reserva sí. Como solo se llama con las
    reservas que cambiaron, en régimen normal son unas pocas por ciclo.

    Un fallo en una reserva NO detiene el ciclo: se cuenta y se sigue. Esa reserva
    entra con su núcleo al día y sin tocar nada más, que es exactamente lo que
    corresponde cuando no se pudo averiguar nada nuevo de ella.

    ESA PROMESA HAY QUE MARCARLA, NO SOLO ESCRIBIRLA. Pasó en una sincronización real:
    de 375 reservas falló el detalle de UNA, y esa reserva perdió de golpe el punto de
    embarque, la hora del vuelo, el régimen y sus tres notas. Todo eso vive en las
    Reservation Notes, que llegan SOLO por esta consulta; el listado no las trae. Sin
    detalle esos campos valen None, y el cargador los escribía encima de lo que había.
    El ciclo decía «OK, 1 detalle con error» y seguía.

    Por eso se marca `_sin_detalle`: el cargador lo mira y para esa reserva solo escribe
    el núcleo. Es una llave que empieza por guion bajo porque no es una columna — el
    cargador ignora las llaves que no conoce.
    """
    import opera_cloud as oc
    import opera_mapeo as om

    pedidos = errores = 0
    tours = 0
    desconocidos = {}
    for r in reservas:
        ident = r.get("opera_id") or r.get("conf_no")
        if not ident:
            r["_sin_detalle"] = True
            continue
        try:
            detalle = oc.traer_detalle(ident)
        except Exception as e:
            errores += 1
            r["_sin_detalle"] = True
            _anotar(detalle=f"detalle de {ident}: {str(e).splitlines()[0][:120]}")
            continue
        if not detalle:
            # Llegó una respuesta pero sin reserva dentro. Es lo mismo que no haber
            # preguntado, y tratarlo como «vino vacío» borraría lo que ya se sabía.
            errores += 1
            r["_sin_detalle"] = True
            _anotar(detalle=f"detalle de {ident}: la respuesta no traía la reserva")
            continue
        pedidos += 1
        try:
            sin_reconocer = om.incorporar_detalle(r, detalle)
        except Exception as e:
            errores += 1
            _anotar(detalle=f"mapeo del detalle de {ident}: {str(e)[:120]}")
            continue
        tours += len(r.get("operacion") or [])
        for d in sin_reconocer:
            desconocidos.setdefault(d["codigo"], d)
    return {"pedidos": pedidos, "errores": errores, "tours": tours,
            "desconocidos": desconocidos}


def es_el_sunset_cobrado_como_cena(amenidad_del_paquete, detectadas_en_la_nota):
    """Si este «Cena privada» del paquete es en realidad la Sunset Activity.

    LO REPORTÓ EL LODGE con la hab. 5 del 22-12: salía en «Actividades especiales» con
    su mocktail y tapa —bien— y ADEMÁS con una cena privada que nadie contrató. La nota
    no dice nada de cena privada: la cena venía del paquete `DINP30`, que el catálogo
    de Opera llama «Cena Privada (setting especial y menú)».

    Comercial usa ese MISMO código para cobrar dos cosas distintas. Medido en Opera
    (dic–feb, 622 reservas):

        DINP30 + cóctel/mocktail en la nota, sin cena privada      55
        DINP30 + «Del chef Experience» (la cena privada de verdad)   2
        DINP30 sin nada en la nota (holds, todos cancelados)        10

    Así que el código solo no dice cuál es, y la NOTA lo desempata: si trae la Sunset
    Activity y no nombra ninguna cena privada, el DINP30 es el cobro del cóctel y la
    cena no existe. Ponerla le reservaría una mesa en Bar el Bosque, contaría para sus
    lugares y pondría a cocina a montar una cena que nadie va a comer.

    Lo que NO se toca, a propósito:
      · Si la nota nombra la cena privada (o «Del chef experience»), es de verdad,
        aunque también traiga el cóctel: una reserva puede tener las dos.
      · Si la nota no dice nada, el paquete sigue mandando como antes: no hay con qué
        desmentirlo, y perder una cena real es peor que mostrar una de más.
    """
    import restaurantes as _rest
    if not _rest.es_cena_privada(amenidad_del_paquete.get("amenidad")):
        return False
    nota = list(detectadas_en_la_nota or [])
    if not any(_rest.es_sunset(x) for x in nota):
        return False
    return not any(_rest.es_cena_privada(x) for x in nota)


def _sumar_amenidades_de_opera(lote):
    """Devuelve al lote lo que el importador borró sin saberlo.

    El importador deduce las amenidades y el régimen del TEXTO libre de la reserva, y
    en Opera no hay texto: los deja en blanco. Como los deduce él y sobreescribe, lo
    que salió de los paquetes hay que reponerlo DESPUÉS. Si se hiciera antes, se
    perdería.
    """
    for item in lote.get("reservas") or []:
        r = item.get("reserva") or {}

        # El régimen que sale de los paquetes de comida. El del texto manda si existe
        # —es más específico—, y este llena el hueco cuando no hay texto.
        if not r.get("regimen") and r.get("regimen_de_opera"):
            r["regimen"] = r["regimen_de_opera"]

        de_opera = r.get("amenidades_de_opera") or []
        if not de_opera:
            continue
        detectadas = list(r.get("amenidades_detectadas") or [])
        fechas = dict(r.get("fechas_de_amenidad") or {})
        for a in de_opera:
            if es_el_sunset_cobrado_como_cena(a, detectadas):
                continue
            if a["amenidad"] not in detectadas:
                detectadas.append(a["amenidad"])
            # Opera SÍ sabe qué noche es la cena privada. Es mejor que la fecha por
            # omisión, que es el día de llegada.
            if a.get("fecha"):
                fechas.setdefault(a["amenidad"], a["fecha"])
        r["amenidades_detectadas"] = detectadas
        r["fechas_de_amenidad"] = fechas


# Lo que cuelga de una reserva y hay que mover, no borrar, cuando se corrige su número:
# es trabajo de la gente, no dato regenerable.
#
# Los tours y amenidades de origen 'PDF'/'OPERA' NO están aquí a propósito: se vuelven a
# generar solos en este mismo ciclo desde la nota de Opera. Mover esos duplicaría.
TRABAJO_A_MOVER = (
    ("spa_cita", "conf_no", None),
    ("tour_asignado", "conf_no", "IFNULL(origen,'PDF') = 'MANUAL'"),
    ("amenidad_tarea", "conf_no", "origen = 'MANUAL'"),
    ("restaurante_cambio", "conf_no", None),
    ("restaurante_hora", "conf_no", None),
)


def _con_cuidado(nombre, funcion, por_defecto, problemas):
    """Corre una tarea secundaria y anota el motivo si falla, en vez de tumbar el ciclo.

    Las limpiezas y los avisos son útiles, pero secundarios frente a tener las reservas
    al día. Sin esto, un error en cualquiera de ellos hacía que «Sincronizar ahora»
    dijera "no se pudo sincronizar" AUNQUE las reservas ya se hubieran guardado bien.
    """
    try:
        return funcion()
    except Exception as e:
        problemas.append(f"{nombre}: {type(e).__name__}: "
                         f"{str(e).splitlines()[0][:150]}")
        return por_defecto


def _repartir_notas_de_los_bloques(crudas, a_cargar):
    """Le pasa a cada habitación de un grupo lo que dice la nota de su PM.

    Opera guarda la información de un grupo en la nota de su habitación ficticia —la PM,
    'posting master'—, no en la de cada cuarto. El sistema filtra las PM a propósito
    (nadie duerme ahí), así que esa información se perdía entera.

    Medido con el grupo INTREPID del 11 de noviembre: nueve habitaciones del bloque
    835457, las nueve SIN nota, y la PM del cuarto 9000 con el itinerario completo. Sin
    esto, recepción veía nueve cuartos sin tours, sin régimen y sin punto de embarque.

    Devuelve a cuántas habitaciones se les aplicó.
    """
    import opera_cloud as oc
    import opera_mapeo as om

    por_bloque = om.notas_de_los_bloques(crudas, oc.traer_detalle)
    if not por_bloque:
        return 0
    aplicadas = 0
    for r in a_cargar:
        texto = por_bloque.get(str(r.get("block_code") or ""))
        if texto and om.aplicar_nota_del_bloque(r, texto):
            aplicadas += 1
    if aplicadas:
        _anotar(detalle=f"{aplicadas} habitación(es) tomaron el itinerario de la nota "
                        f"de su grupo ({len(por_bloque)} bloque(s) con nota)")
    return aplicadas


def _unificar_numero_viejo(reservas):
    """Elimina las filas creadas con el número de reserva equivocado.

    QUÉ PASÓ. Opera trae dos números por reserva, y el sistema guardaba el de
    'Reservation' cuando el reporte en PDF —y por lo tanto toda la base— usa el de
    'Confirmation'. Cada estadía que existía por las dos vías quedó dos veces, y en la
    pantalla se veía como ingresos duplicados.

    Corregir el número no alcanza: las filas mal numeradas ya están en la base y no se
    van solas. Esto las busca y las elimina, pero ANTES mueve a la fila buena lo que
    hizo la gente —una cita de spa, un tour agregado a mano, una amenidad escrita por
    recepción, un cambio de restaurante—. Los tours y amenidades que genera la
    sincronización no se mueven: se regeneran en este mismo ciclo, y moverlos los
    duplicaría.

    Solo toca filas cuya fuente sea la sincronización. Una fila que vino del PDF no se
    borra nunca, pase lo que pase: es el respaldo de la operación.
    """
    from init_db import get_connection

    pares = []
    for r in reservas:
        viejo = str(r.get("opera_id") or "").strip()
        bueno = str(r.get("conf_no") or "").strip()
        if viejo and bueno and viejo != bueno:
            pares.append((viejo, bueno))
    if not pares:
        return 0

    conn = get_connection()
    unificadas = 0
    try:
        for viejo, bueno in pares:
            fila = conn.execute(
                "SELECT fuente_pdf FROM reserva WHERE conf_no = ?", (viejo,)).fetchone()
            if not fila:
                continue
            fuente = str(fila["fuente_pdf"] or "")
            if not fuente.startswith("Opera Cloud"):
                # No la creó la sincronización: no es una duplicada nuestra y no se toca.
                continue
            # La fila buena tiene que existir antes de mover nada hacia ella.
            if not conn.execute("SELECT 1 FROM reserva WHERE conf_no = ?",
                                (bueno,)).fetchone():
                continue

            for tabla, columna, condicion in TRABAJO_A_MOVER:
                donde = f"{columna} = ?" + (f" AND {condicion}" if condicion else "")
                try:
                    conn.execute(
                        f"UPDATE OR IGNORE {tabla} SET {columna} = ? WHERE {donde}",
                        (bueno, viejo))
                    # OJO: 'OR IGNORE' se salta en silencio la fila que choque con una
                    # que ya exista en la fila buena (por ejemplo, la misma noche de
                    # restaurante). Esa fila se queda apuntando a un número que está a
                    # punto de borrarse, y ahí quedaba basura —o, en una tabla con
                    # clave foránea, el borrado explotaba y tumbaba el ciclo entero—.
                    # Lo que no se pudo mover se borra: la fila buena ya tiene su
                    # propia versión de ese dato.
                    conn.execute(f"DELETE FROM {tabla} WHERE {columna} = ?", (viejo,))
                except Exception:
                    # Una tabla que no exista en una base vieja no puede detener la
                    # limpieza: lo importante es no dejar la reserva duplicada.
                    pass

            # Y ahora lo que sí se regenera, más la fila.
            conn.execute(
                """DELETE FROM amenidad_area WHERE amenidad_id IN
                     (SELECT id FROM amenidad_tarea WHERE conf_no = ?)""", (viejo,))
            for tabla in ("amenidad_tarea", "tour_asignado", "huesped", "itinerario",
                          "spa_enlace", "restaurante_historico"):
                try:
                    conn.execute(f"DELETE FROM {tabla} WHERE conf_no = ?", (viejo,))
                except Exception:
                    pass
            conn.execute("DELETE FROM reserva WHERE conf_no = ?", (viejo,))
            unificadas += 1
        conn.commit()
    finally:
        conn.close()

    if unificadas:
        _anotar(detalle=f"{unificadas} reserva(s) duplicada(s) por el numero viejo, "
                        f"unificadas")
    return unificadas


def _avisar_cuartos_con_dos_reservas():
    """Avisa si un cuarto tiene dos reservas la misma noche.

    Un cuarto no puede tener dos huéspedes a la vez, así que sobre datos correctos esto
    está callado: medido contra Opera, 155 reservas ocupando cuarto a lo largo de 90
    días, CERO solapes. Por eso sirve — cualquier solape es un problema de verdad.

    Es justo el síntoma que reportó el hotel: "aparece duplicado el ingreso de la 7 y
    la 21". Con este aviso, la próxima vez el sistema lo dice antes de que alguien lo
    descubra mirando la hoja del día.

    No borra nada. Cuál de las dos reservas está de más es una decisión de recepción:
    puede ser una fila vieja, o puede ser un cambio de habitación mal registrado en
    Opera. Adivinar y borrar la equivocada sería peor que avisar.
    """
    from init_db import get_connection

    conn = get_connection()
    mensajes = []
    try:
        filas = conn.execute(
            """SELECT conf_no, room_no, nombre_principal, arr_date, dep_date
                 FROM reserva
                WHERE room_no IS NOT NULL AND room_no != ''
                  AND IFNULL(res_status,'') NOT IN ('CANCELADA','SALIO')
                  AND arr_date IS NOT NULL AND dep_date IS NOT NULL""").fetchall()

        import validations as _val

        ocupacion = {}
        for f in filas:
            llega, sale = _val._iso(f["arr_date"]), _val._iso(f["dep_date"])
            if not llega or not sale:
                continue
            try:
                n = datetime.date.fromisoformat(llega)
                fin = datetime.date.fromisoformat(sale)
            except ValueError:
                continue
            # El día de salida no cuenta: el cuarto queda libre esa noche.
            vueltas = 0
            while n < fin and vueltas < 60:
                ocupacion.setdefault((str(f["room_no"]), n.isoformat()), []).append(f)
                n += datetime.timedelta(days=1)
                vueltas += 1

        avisados = set()
        for (cuarto, noche), lista in sorted(ocupacion.items()):
            if len(lista) < 2:
                continue
            clave = (cuarto, tuple(sorted(str(x["conf_no"]) for x in lista)))
            if clave in avisados:
                continue          # el mismo par ya se avisó por otra noche
            avisados.add(clave)
            quienes = " y ".join(
                f"{x['nombre_principal']} (reserva {x['conf_no']}, "
                f"{x['arr_date']}→{x['dep_date']})" for x in lista)
            msg = (f"La habitación {cuarto} tiene DOS reservas la noche del {noche}: "
                   f"{quienes}. Revisar: puede ser una reserva vieja que quedó sin "
                   f"actualizar, o un cambio de habitación mal registrado.")
            ya = conn.execute(
                "SELECT 1 FROM alerta WHERE tipo='CUARTO_DOBLE' AND mensaje=? "
                "AND resuelto=0", (msg,)).fetchone()
            if not ya:
                conn.execute(
                    "INSERT INTO alerta (tipo, referencia_id, mensaje) "
                    "VALUES ('CUARTO_DOBLE', NULL, ?)", (msg,))
            mensajes.append(msg)
        conn.commit()
    finally:
        conn.close()
    return mensajes


def _avisar_paquetes_desconocidos(desconocidos):
    """Un aviso por cada paquete de Opera que el sistema no supo interpretar.

    POR QUÉ AVISAR EN VEZ DE ADIVINAR: si llega un paquete nuevo —el lodge agrega un
    tour, o cambia un código— y el sistema lo interpreta "por parecido", puede poner el
    tour equivocado en la hoja del día y nadie lo notaría. Y si lo ignorara en
    silencio, el tour simplemente no aparecería. Un aviso es la única salida honesta.
    """
    if not desconocidos:
        return []
    from init_db import get_connection

    conn = get_connection()
    mensajes = []
    try:
        for codigo, d in sorted(desconocidos.items()):
            descripcion = d.get("descripcion") or "(sin descripción)"
            nota = f" — {d['nota']}" if d.get("nota") else ""
            msg = (f"Opera trae el paquete «{codigo}» ({descripcion}) y el sistema no "
                   f"sabe qué es{nota}. Si es un tour o una amenidad, hay que agregarlo "
                   f"al mapeo para que aparezca en la agenda.")
            ya = conn.execute(
                "SELECT 1 FROM alerta WHERE tipo='PAQUETE_SIN_MAPEAR' AND mensaje=? "
                "AND resuelto=0", (msg,)).fetchone()
            if not ya:
                conn.execute(
                    "INSERT INTO alerta (tipo, referencia_id, mensaje) "
                    "VALUES ('PAQUETE_SIN_MAPEAR', NULL, ?)", (msg,))
            mensajes.append(msg)
        conn.commit()
    finally:
        conn.close()
    return mensajes


NOMBRE_DEL_REGIMEN = {
    "PENSION_COMPLETA": "pensión completa",
    "DESAYUNO_CENA": "desayuno y cena",
    "SOLO_DESAYUNO": "solo desayuno",
    "COMEDOR_TRABAJADORES": "comedor de trabajadores",
}


def _avisar_regimen_en_conflicto(reservas):
    """Un aviso por cada reserva donde el plan de tarifa y los paquetes no coinciden.

    POR QUÉ AVISAR Y NO SOLO DECIDIR. Manda el plan de tarifa —ver
    opera_paquetes.PLANES_DE_COMIDAS— porque un almuerzo pegado a una tarifa de desayuno
    casi siempre es algo que se le va a cobrar al huésped, no algo que trae incluido. Es
    lo correcto en la mayoría de los casos, pero no en todos: si el huésped SÍ compró las
    comidas, quitárselas en silencio sería negarle en el comedor algo que pagó.

    Así que la hoja del restaurante dice lo que dice el plan, y este aviso dice que hay
    que mirarlo. Si resulta que las compró, se escribe en la nota de la reserva en Opera
    —«+FULL BOARD»— y la nota manda sobre todo lo demás; es como el lodge ya trabaja.
    """
    conflictivas = [r for r in (reservas or []) if r.get("regimen_en_conflicto")]
    if not conflictivas:
        return []
    from init_db import get_connection

    conn = get_connection()
    mensajes = []
    try:
        for r in conflictivas:
            d = r["regimen_en_conflicto"]
            nombre = NOMBRE_DEL_REGIMEN.get
            msg = (f"Hab. {r.get('room_no') or '?'} (conf {r.get('conf_no')}, "
                   f"{r.get('arr_date')}): la tarifa «{d.get('plan')}» es de "
                   f"{nombre(d.get('del_plan'), d.get('del_plan'))}, pero en Opera tiene "
                   f"paquetes de {', '.join(d.get('comidas') or [])}. Se opera como "
                   f"{nombre(d.get('del_plan'), d.get('del_plan'))}. Si el huésped sí "
                   f"compró las comidas, escríbelo en la nota de la reserva.")
            ya = conn.execute(
                "SELECT 1 FROM alerta WHERE tipo='REGIMEN_EN_CONFLICTO' AND mensaje=? "
                "AND resuelto=0", (msg,)).fetchone()
            if not ya:
                # Va en 'referencia_texto' —el conf_no— y no en 'referencia_id', que
                # apunta a un tour o a una amenidad. Con eso el aviso hereda la fecha de
                # la estadía, así que sale el día que importa, y se calla solo si la
                # reserva se cancela. Ver alertas.py.
                conn.execute(
                    "INSERT INTO alerta (tipo, referencia_texto, mensaje) "
                    "VALUES ('REGIMEN_EN_CONFLICTO', ?, ?)", (r.get("conf_no"), msg))
            mensajes.append(msg)
        conn.commit()
    finally:
        conn.close()
    return mensajes


def alcance_de_opera():
    """De qué áreas es dueña la sincronización de Opera: de TODAS.

    Con la consulta individual de cada reserva llega todo lo que el PDF imprime:

      nucleo      la reserva: huésped, fechas, habitación, pax, estado, cancelaciones
      tours       de los paquetes, con su fecha de consumo y la gente que va a cada uno
      regimen     desayuno/almuerzo/cena, de los paquetes de comida
      amenidades  de las Reservation Notes, con los mismos detectores que el PDF
      rooming     de las notas, con nombre y pasaporte
      textos      las notas libres: alergias, vínculos de grupo, guía sugerido
      transporte  el punto de embarque (Sierpe o Drake), el vuelo y la hora

    Las dos últimas son las que faltaban, y salen del bloque **`Comments`** —no
    `ReservationComments`, que es el nombre que Opera rechaza—.

    Si algún día la propiedad deja de entregar ese bloque, esta función lo detecta y
    devuelve solo las áreas que sí llegan: el sistema deja de pisar el trabajo del PDF
    en vez de vaciarlo.
    """
    import opera_cloud as oc

    areas = {"nucleo", "tours", "regimen", "amenidades", "rooming"}
    if "Comments" in set(oc.BLOQUES_DE_UNA_RESERVA):
        areas |= {"textos", "transporte"}
    return frozenset(areas)


_ultimo_repaso = {"cuando": 0.0}


def _toca_repaso_completo(cfg=None):
    """¿Toca repasar TODAS las reservas, sin mirar las marcas de modificación?

    Se marca el momento en cuanto se decide que sí, para que dos ciclos seguidos no
    hagan el repaso dos veces.
    """
    cfg = cfg if cfg is not None else cargar_config()
    try:
        horas = float(cfg.get("horas_repaso_completo") or 0)
    except (TypeError, ValueError):
        horas = 0
    if horas <= 0:
        return False
    ahora = time.time()
    if ahora - _ultimo_repaso["cuando"] < horas * 3600:
        return False
    _ultimo_repaso["cuando"] = ahora
    return True


def huella_de(item):
    """La firma de lo que se iba a escribir de una reserva.

    POR QUÉ EXISTE. El lodge pidió releerlo todo cada media hora —«todas las reservas,
    notas, alertas, PM si hay y actualizaciones»— y releer está bien, pero reescribir
    no: cada UPDATE de 'reserva' deja una fila en sync_log, que es lo que miran todas
    las pantallas abiertas para saber si tienen que refrescarse. Reescribir 451 filas
    cada media hora refrescaría solas todas las pantallas del lodge, cada media hora,
    sin que hubiera cambiado nada. Con la firma, se lee todo y se escribe lo que cambió.

    SE FIRMA LA SALIDA, NO LA ENTRADA. Es decir, lo que ya pasó por las reglas del lodge
    —el régimen, los tours repartidos, las amenidades, las alertas— y no el JSON que
    mandó Opera. Firmando la entrada, el día que se corrige una REGLA las reservas
    tendrían la misma firma y la corrección no llegaría nunca a la base: habría que
    acordarse de invalidar las firmas a mano. Así no hay nada que recordar.

    Si algo no se puede firmar, devuelve None y entonces la reserva SE ESCRIBE. Ante la
    duda, escribir de más: lo caro es dejar la base vieja.
    """
    import hashlib

    try:
        texto = json.dumps(item, sort_keys=True, default=str, ensure_ascii=False)
    except Exception:
        return None
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()


def _quitar_lo_que_no_cambio(lote):
    """Saca del lote las reservas cuya firma es igual a la de la última vez.

    Devuelve cuántas se sacaron. Las entradas del SINAC se dejan: son agregados de
    varias reservas y su escritura ya no toca la fila si los números no cambiaron.
    """
    from init_db import get_connection

    items = lote.get("reservas") or []
    if not items:
        return 0
    try:
        conn = get_connection()
        try:
            guardadas = {str(f["conf_no"]): f["huella_opera"] for f in conn.execute(
                "SELECT conf_no, huella_opera FROM reserva")}
        finally:
            conn.close()
    except Exception:
        # Base sin la columna todavía (no se ha reiniciado el servidor): se escribe
        # todo, que es exactamente lo que se hacía antes.
        return 0

    quedan, saltadas = [], 0
    for item in items:
        r = (item or {}).get("reserva") or {}
        firma = huella_de(item)
        if firma and guardadas.get(str(r.get("conf_no"))) == firma:
            saltadas += 1
            continue
        # La firma se guarda CON la reserva, en el mismo UPDATE: si se guardara aparte y
        # la escritura fallara a medias, la firma diría que está al día y la fila no lo
        # estaría. Ver loader.COLUMNAS_DEL_NUCLEO.
        r["huella_opera"] = firma
        quedan.append(item)
    lote["reservas"] = quedan
    return saltadas


def _cuando_llega(item):
    """La llegada de una reserva en ISO, para poder ordenarlas. '' si no se sabe."""
    partes = str(((item or {}).get("reserva") or {}).get("arr_date") or "").split("-")
    if len(partes) != 3:
        return ""
    d, m, y = partes
    return f"20{y}-{m}-{d}"


def _dejar_para_el_siguiente_ciclo(lote, cfg):
    """Deja en el lote como mucho 'maximo_por_ciclo' reservas. Devuelve cuántas aplazó.

    LAS MÁS PRÓXIMAS PRIMERO. Si algo tiene que esperar media hora, que sea la reserva
    de dentro de dos meses y no la llegada de esta tarde. Lo que se aplaza no se pierde:
    su firma sigue sin coincidir, así que entra en el ciclo siguiente.
    """
    items = lote.get("reservas") or []
    try:
        tope = int(cfg.get("maximo_por_ciclo") or 0)
    except (TypeError, ValueError):
        tope = 0
    if tope <= 0 or len(items) <= tope:
        return 0
    items = sorted(items, key=lambda x: _cuando_llega(x) or "9999")
    lote["reservas"] = items[:tope]
    return len(items) - tope


def _separar_por_cambio(reservas):
    """(nuevas, cambiadas, iguales) comparando la marca de Opera con la guardada.

    Una reserva sin marca se trata como cambiada: es mejor reescribirla de más que
    dejarla vieja. Pasa si Opera deja de mandar 'lastModifyDateTime', y en ese caso
    esto se degrada a lo de antes —cargar todo cada vez— en vez de dejar de funcionar.

    Y una reserva que la base tiene por CANCELADA pero Opera reporta viva se recarga
    SIEMPRE, aunque su marca coincida. Es la salida de un callejón sin salida: mientras
    la marca coincidiera, el ciclo la daba por "sin cambios" y no volvía a mirarla
    nunca, así que una cancelación equivocada se quedaba puesta para siempre. Con esto,
    el propio ciclo repara lo que ya está mal en la base, sin que nadie toque nada.
    """
    from init_db import get_connection

    conn = get_connection()
    try:
        guardadas = {}
        for fila in conn.execute(
                "SELECT conf_no, opera_modificado_en, res_status FROM reserva").fetchall():
            guardadas[str(fila["conf_no"])] = (fila["opera_modificado_en"],
                                               fila["res_status"])
    except Exception:
        # Base sin la columna todavía (no se ha reiniciado el servidor): se cargan
        # todas, que es exactamente lo que hacía antes.
        return list(reservas), [], []
    finally:
        conn.close()

    nuevas, cambiadas, iguales = [], [], []
    for r in reservas:
        conf = str(r.get("conf_no"))
        if conf not in guardadas:
            nuevas.append(r)
            continue
        marca_guardada, estado_guardado = guardadas[conf]
        if (str(estado_guardado or "").upper() == "CANCELADA"
                and str(r.get("res_status") or "").upper() != "CANCELADA"):
            cambiadas.append(r)
            continue
        marca = r.get("opera_modificado_en")
        if not marca or str(marca) != str(marca_guardada or ""):
            cambiadas.append(r)
        else:
            iguales.append(r)
    return nuevas, cambiadas, iguales


# Se comprueba la configuración cada minuto en vez de dormir el intervalo entero, para
# que al encender la sincronización desde la pantalla el primer ciclo arranque enseguida
# y no hasta media hora después.
LATIDO = 60


def apagado_por_el_entorno():
    """Si alguien apagó el ciclo con una variable de entorno.

    ES EL INTERRUPTOR DE EMERGENCIA, y existe porque el otro no se alcanza cuando hace
    falta: el de la pantalla vive en la configuración, y a la pantalla se entra por la
    app. El día que el ciclo sea el que no deja arrancar la app, no habría forma de
    pararlo. Con esto se pone HOTEL_OPERA_APAGADO=1 en el panel del servidor, se
    reinicia, y el ciclo no corre.
    """
    return str(os.environ.get("HOTEL_OPERA_APAGADO") or "").strip().lower() in (
        "1", "si", "sí", "true", "yes")


def _minutos_de(cfg, clave, por_defecto, minimo):
    """Un intervalo de la configuración, en segundos. 0 significa apagado."""
    try:
        minutos = int(cfg.get(clave, por_defecto) or 0)
    except (TypeError, ValueError):
        minutos = por_defecto
    return max(minutos, minimo) * 60 if minutos else 0


def _una_vuelta(estado, cfg, ahora, correr, reloj=time.time):
    """DOS RELOJES, no uno. Decide qué toca ahora, lo corre, y dice qué hizo.

    El PROFUNDO vuelve a entrar en las 451 reservas de la ventana y tarda unos 7,5
    minutos: corre cada 'intervalo_minutos' y es el que garantiza que no se escapa una
    alerta. El CORTO solo hace la búsqueda —3 o 4 peticiones— y pide el detalle de lo
    que se movió, que casi siempre es nada.

    EL PROFUNDO MANDA cuando los dos tocan a la vez: hace todo lo que hace el corto y
    más, así que correr los dos sería pedirle a Opera dos veces lo mismo.

    Y EL CORTO CUENTA DESDE QUE EL PROFUNDO TERMINÓ, no desde que empezó. Contando desde
    el principio, al salir de un recorrido de 7,5 minutos saldría una pasada corta en el
    acto —a preguntar por lo que el profundo acababa de leer— y otra vez a los 3.

    Vive aparte del bucle porque es la única parte que tiene reglas, y un `while True`
    con un `sleep` dentro no se puede probar: la decisión quedaría fijada por lectura.
    """
    intervalo = _minutos_de(cfg, "intervalo_minutos", 30, 5) or 30 * 60
    corto = _minutos_de(cfg, "minutos_entre_cambios", 3, 1)
    if (ahora - estado["profundo"]) >= intervalo:
        estado["profundo"] = ahora
        correr(False)
        estado["corto"] = reloj()
        return "PROFUNDO"
    if corto and (ahora - estado["corto"]) >= corto:
        estado["corto"] = ahora
        correr(True)
        return "CORTO"
    return None


def _correr_del_reloj(solo_cambios):
    """Lo que `_una_vuelta` dispara de verdad.

    'AUTOMATICO' y 'CAMBIOS' distinguen los dos del que dispara el botón. Es lo primero
    que se pregunta cuando algo se ve raro en la pantalla.
    """
    sincronizar(disparo="CAMBIOS" if solo_cambios else "AUTOMATICO",
                solo_cambios=solo_cambios)


def _bucle():
    estado = {"profundo": 0.0, "corto": 0.0}
    arranque = time.time()
    while True:
        try:
            if apagado_por_el_entorno():
                _anotar(resultado="APAGADO",
                        detalle="apagado con HOTEL_OPERA_APAGADO en el servidor")
                time.sleep(LATIDO)
                continue
            cfg = cargar_config()
            # El respiro del arranque: ver GRACIA_AL_ARRANCAR.
            if (time.time() - arranque) < GRACIA_AL_ARRANCAR:
                time.sleep(LATIDO)
                continue
            if cfg.get("activo") and esta_configurado():
                _una_vuelta(estado, cfg, time.time(), _correr_del_reloj)
        except Exception as e:
            # El hilo de fondo no puede morir: si muere, la sincronización se apaga
            # sin que nadie se entere hasta que falten reservas en la agenda.
            _anotar(resultado="ERROR", detalle=str(e)[:300])
        time.sleep(LATIDO)


_hilo = None


def iniciar_en_segundo_plano():
    """Arranca el ciclo automático.

    Es seguro llamarlo siempre, aunque no haya credenciales: el bucle comprueba en
    cada vuelta y no hace nada hasta que esté configurado y activado.
    """
    global _hilo
    if _hilo and _hilo.is_alive():
        return _hilo
    _hilo = threading.Thread(target=_bucle, daemon=True, name="opera-sync")
    _hilo.start()
    return _hilo


if __name__ == "__main__":
    import sys
    accion = sys.argv[1] if len(sys.argv) > 1 else "preview"
    if accion == "preview":
        r = sincronizar(cargar=False)
        print(r.get("diagnostico") or r)
    elif accion == "ahora":
        print(sincronizar(cargar=True))
    else:
        print("Uso: python opera_sync.py [preview|ahora]")
