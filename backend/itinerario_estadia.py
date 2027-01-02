"""
El itinerario de una ESTADÍA: dónde se guarda y cómo se pone al día.

POR QUÉ UN MÓDULO APARTE. Lo reportó el lodge el 2027-01-02 con la hab. 27: «aparece el
Treenet arriba y no en el itinerario ni en la previsualización». La estadía eran dos
reservas de Opera —la noche adicional del 30 y el paquete desde el 31—, y había TRES
cosas que decidían qué decía el documento del huésped, cada una por su lado:

  · el cargador de Opera escribía un itinerario POR RESERVA, así que la mitad que no es
    el ancla tenía su propio documento, y ahí iban a parar los cambios de su paquete;
  · la unión automática de la noche adicional (estadias.confirmar_lo_que_la_reserva_dice)
    juntaba las reservas pero no los documentos: el que recepción había editado se
    quedaba huérfano en la segunda mitad y la pantalla abría el otro;
  · un itinerario editado a mano dejaba de seguir a los tours (ver
    itinerario.aplicar_cambios), y uno sin editar se servía tal como había quedado
    guardado, aunque los tours hubieran cambiado después.

Aquí se junta todo eso en un solo sitio, que es el que usan el cargador, la pantalla, la
página del QR, el PDF y cada cambio de tour. Una regla escrita en cinco sitios acaba
diciendo cinco cosas: en este sistema ya pasó más de una vez.
"""
import json

import estadias as est
import itinerario as itin


def guardar(conn, conf_no, nombre, filas, editado=0, aviso=None, idioma=None, base=None):
    """LA ÚNICA PUERTA de escritura del itinerario. Siempre en el ancla de la estadía.

    `base` es lo que el sistema generó y contra lo que se comparará la próxima vez. Un
    itinerario sin editar ES lo que generó el sistema, así que su base son sus filas. Uno
    editado conserva la base anterior si no se da otra: lo que recepción escribe no
    cambia lo que el sistema había generado.
    """
    conf_no = est.ancla(conn, conf_no)
    # EN SU ORDEN, y aquí, que es por donde pasan TODOS los guardados. Ver
    # itinerario.ordenar_filas: el documento se imprime en el orden en que se guardó.
    filas = itin.ordenar_filas(filas or [])
    if base is None and not editado:
        base = filas
    if idioma is None:
        prev = conn.execute("SELECT idioma FROM itinerario WHERE conf_no = ?",
                            (conf_no,)).fetchone()
        idioma = dict(prev)["idioma"] if prev else "en"
    conn.execute(
        """INSERT INTO itinerario (conf_no, nombre_bienvenida, filas_json, editado,
                                   aviso_cambios, idioma, filas_base_json, actualizado_en)
           VALUES (?,?,?,?,?,?,?,datetime('now'))
           ON CONFLICT(conf_no) DO UPDATE SET
             nombre_bienvenida=excluded.nombre_bienvenida, filas_json=excluded.filas_json,
             editado=excluded.editado, aviso_cambios=excluded.aviso_cambios,
             idioma=excluded.idioma,
             filas_base_json=COALESCE(excluded.filas_base_json, itinerario.filas_base_json),
             actualizado_en=datetime('now')""",
        (conf_no, nombre, json.dumps(filas, ensure_ascii=False), 1 if editado else 0,
         aviso, idioma,
         json.dumps(base, ensure_ascii=False) if base is not None else None),
    )
    return conf_no


def _linea(f):
    return f"{f.get('dia')} {' '.join((f.get('actividad') or '').split())}"


def poner_al_dia(conn, conf_no, guardar_cambios=True):
    """El itinerario de la estadía tal como tiene que verse HOY.

    Devuelve un dict con 'conf_no' (el ancla), 'datos', 'filas', 'editado', 'aviso',
    'avisos' (los de construir_itinerario), 'idioma', 'nombre' y 'cambio' (qué pasó:
    creado, regenerado, aplicado, sin cambios). None si la reserva no existe.

    · Sin editar: es lo que sale de la reserva, siempre. Antes se servía lo guardado, y
      si un tour se movía por un camino que no rehacía el documento, la pantalla, el PDF
      y el QR seguían enseñando el día viejo.
    · Editado: se le aplica lo que cambió desde la última vez, sin pisar lo escrito.

    Con `guardar_cambios=False` no escribe nada —la página pública del QR lo usa así: una
    página que cualquiera abre no tiene por qué escribir en la base—.
    """
    ancla = est.ancla(conn, conf_no)
    datos = itin.datos_de_reserva(conn, ancla)
    if not datos:
        return None
    actuales, avisos = itin.construir_itinerario(datos)
    fila = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (ancla,)).fetchone()
    salida = {"conf_no": ancla, "datos": datos, "avisos": avisos, "actuales": actuales,
              "nombre": datos["nombre_bienvenida"], "idioma": "en"}

    if not fila:
        if guardar_cambios:
            guardar(conn, ancla, datos["nombre_bienvenida"], actuales, editado=0)
        salida.update(filas=actuales, editado=False, aviso=None, cambio="creado")
        return salida

    d = dict(fila)
    guardadas = json.loads(d["filas_json"] or "[]")
    base = json.loads(d["filas_base_json"]) if d.get("filas_base_json") else None
    salida["idioma"] = d.get("idioma") or "en"
    salida["nombre"] = d.get("nombre_bienvenida") or datos["nombre_bienvenida"]

    if not d["editado"]:
        cambio = "regenerado" if guardadas != actuales else "sin cambios"
        if guardar_cambios and (cambio != "sin cambios" or base != actuales
                                or d.get("nombre_bienvenida") != datos["nombre_bienvenida"]):
            guardar(conn, ancla, datos["nombre_bienvenida"], actuales, editado=0,
                    aviso=None, idioma=d.get("idioma"))
        salida.update(filas=actuales, editado=False, aviso=None, cambio=cambio,
                      nombre=datos["nombre_bienvenida"])
        return salida

    partes = []
    if base is not None:
        filas, informe = itin.aplicar_cambios(guardadas, base, actuales)
        if informe["conservadas"]:
            partes.append("Ya no están en la reserva, pero se dejaron porque fueron "
                          "editadas a mano: " + "; ".join(_linea(f) for f in informe["conservadas"])
                          + ". Quítalas si ya no van.")
    else:
        # Editado antes de que existiera la base: no se sabe qué borró recepción a
        # propósito, así que lo que falta se agrega y se dice.
        filas, agregadas, quitadas = itin.poner_al_dia_sin_base(guardadas, actuales)
        if agregadas:
            partes.append("Se agregó lo que la reserva tiene y el itinerario no decía: "
                          + "; ".join(_linea(f) for f in agregadas) + ".")
        if quitadas:
            partes.append("Se quitaron filas repetidas: "
                          + "; ".join(_linea(f) for f in quitadas) + ".")
    aviso_nuevo = (" ".join(partes) + " Revisalo antes de enviarlo.") if partes else None

    cambio = "aplicado" if filas != guardadas else "sin cambios"
    # EL AVISO VIEJO SE QUEDA hasta que recepción guarde el itinerario o llegue uno
    # nuevo. Borrarlo porque el documento cambió por OTRA cosa —quitar el snorkel— se
    # llevaba el que pedía revisar la caminata que recepción había escrito a mano.
    aviso = aviso_nuevo or d.get("aviso_cambios")
    if guardar_cambios and (cambio == "aplicado" or base != actuales
                            or aviso != d.get("aviso_cambios")):
        guardar(conn, ancla, d["nombre_bienvenida"], filas, editado=1, aviso=aviso,
                idioma=d.get("idioma"), base=actuales)
    salida.update(filas=filas, editado=True, aviso=aviso, cambio=cambio,
                  aviso_nuevo=aviso_nuevo)
    return salida


def resultado_para_pantalla(r):
    """La palabra que las pantallas ya entienden (ver frontend: «itinerario actualizado»,
    «requiere revisión manual»). Se conserva el vocabulario de antes a propósito."""
    if not r:
        return "sin datos"
    if r.get("aviso_nuevo"):
        return "requiere revisión manual"
    return {"creado": "creado", "regenerado": "regenerado",
            "aplicado": "actualizado"}.get(r["cambio"], "sin cambios")


def unificar(conn):
    """UN DOCUMENTO POR ESTADÍA. Devuelve cuántos documentos sobrantes se juntaron.

    Se llama desde estadias.avisar, que es el sitio por el que pasan TODOS los caminos
    que ligan reservas —confirmar, ligar, mover, y la unión automática de cada carga de
    Opera—. Hasta ahora solo los botones de recepción juntaban los itinerarios; la unión
    automática los dejaba separados, y es lo que le pasó a la hab. 27.

    LO EDITADO A MANO NO SE PIERDE. Si la mitad que no es el ancla tenía el documento
    editado y el ancla no, ese documento pasa a ser el de la estadía (y se pone al día con
    la estadía entera). Si los dos estaban editados se juntan las filas, sin repetidas, y
    se avisa. Lo que no estaba editado se descarta: el sistema lo vuelve a generar igual.
    """
    juntados = 0
    for cadena in est.cadenas(conn):
        # UNA ESTADÍA QUE FALLA NO TUMBA LAS DEMÁS, ni la carga de Opera que llama a esto:
        # en la base de verdad hay itinerarios con filas que el sistema no escribió.
        try:
            juntados += _unificar_cadena(conn, cadena)
        except Exception:
            import traceback
            traceback.print_exc()
    return juntados


def _unificar_cadena(conn, cadena):
    """Junta en el ancla los documentos de las demás reservas de UNA estadía."""
    ancla, resto = cadena[0], cadena[1:]
    marcas = ",".join("?" * len(resto))
    sobrantes = [dict(r) for r in conn.execute(
        f"SELECT * FROM itinerario WHERE conf_no IN ({marcas}) ORDER BY conf_no", resto)]
    if not sobrantes:
        return 0
    editados = [s for s in sobrantes if s["editado"]]
    if not editados:
        # Lo generado se descarta: el sistema lo vuelve a generar igual en el ancla.
        conn.execute(f"DELETE FROM itinerario WHERE conf_no IN ({marcas})", resto)
        return len(sobrantes)

    propio = conn.execute("SELECT * FROM itinerario WHERE conf_no = ?", (ancla,)).fetchone()
    propio = dict(propio) if propio else None
    filas, base = [], None
    if propio and propio["editado"]:
        # Los dos editados: se juntan, y sin base —no hay una sola base de la que partir—,
        # así que la puesta al día agrega lo que falte y lo dice.
        for doc in [propio] + editados:
            filas += json.loads(doc["filas_json"] or "[]")
        donante = propio
        aviso = ("Esta estadía tenía dos itinerarios editados a mano, uno por reserva, y "
                 "se juntaron en uno. Revisá el día de llegada y el de salida antes de "
                 "enviarlo.")
    else:
        donante = editados[0]
        for doc in editados:
            filas += json.loads(doc["filas_json"] or "[]")
        if len(editados) == 1 and donante.get("filas_base_json"):
            base = json.loads(donante["filas_base_json"])
        aviso = ("Las reservas de esta estadía pasaron a ser una sola y se conservó el "
                 "itinerario que estaba editado. Revisalo antes de enviarlo.")
    filas, _ = itin.quitar_duplicadas(filas)
    guardar(conn, ancla, donante.get("nombre_bienvenida"), filas, editado=1,
            aviso=aviso, idioma=donante.get("idioma"), base=base)
    if base is None:
        # La base del ancla era la de SU documento, no la de este: sin base se pone al día
        # agregando lo que falta y avisando, que es lo seguro.
        conn.execute("UPDATE itinerario SET filas_base_json = NULL WHERE conf_no = ?",
                     (ancla,))
    conn.execute(f"DELETE FROM itinerario WHERE conf_no IN ({marcas})", resto)

    r = poner_al_dia(conn, ancla)
    # El aviso de la unión va primero: es lo primero que recepción tiene que saber de
    # este documento. Lo que diga la puesta al día va detrás.
    if r:
        extra = r.get("aviso_nuevo")
        conn.execute("UPDATE itinerario SET aviso_cambios = ? WHERE conf_no = ?",
                     (f"{aviso} {extra}" if extra else aviso, ancla))
    return len(sobrantes)
