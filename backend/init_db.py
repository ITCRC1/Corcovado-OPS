"""
Inicializa la base de datos SQLite y carga el catálogo de reglas de negocio
definido en el Documento de Requerimientos (tours, botes, guías, amenidades).
"""
import sqlite3
import os

_data_dir = os.environ.get("HOTEL_DATA_DIR") or os.path.join(os.path.dirname(__file__), "..", "data")
_resource_dir = os.environ.get("HOTEL_RESOURCE_DIR") or os.path.dirname(__file__)
DB_PATH = os.path.join(_data_dir, "hotel.db")
SCHEMA_PATH = os.path.join(_resource_dir, "schema.sql")


_wal_puesto = False


def get_connection():
    global _wal_puesto
    conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    # El modo WAL queda escrito en el propio archivo de la base: se pone UNA vez y
    # sobrevive a los reinicios. Antes se pedía en cada conexión —y hay unas 170 por
    # ronda de pantalla—, y cada una tomaba un bloqueo momentáneo del archivo para
    # confirmar algo que ya estaba puesto.
    if not _wal_puesto:
        conn.execute("PRAGMA journal_mode = WAL")
        _wal_puesto = True
    # Caché de páginas por conexión (16 MB). Es lo que evita volver al disco al recorrer
    # la misma tabla varias veces dentro de una sola petición.
    conn.execute("PRAGMA cache_size = -16000")
    # Los ORDER BY y los GROUP BY grandes se resuelven en memoria en vez de escribir
    # un archivo temporal en el volumen.
    conn.execute("PRAGMA temp_store = MEMORY")
    # Con WAL, NORMAL no espera a que el disco confirme cada commit. Un corte de luz
    # del servidor puede costar las últimas transacciones; una caída del programa, no
    # (el WAL se recupera igual). Es el ajuste recomendado para WAL y el que más rinde
    # al importar un PDF, que son cientos de escrituras seguidas.
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


TOURS = [
    # codigo, nombre, h_ini, h_fin, h_alt_ini, h_alt_fin, max_pax_guia, requiere_entrada, requiere_bote, es_privado, tour_base
    ("BALLENAS", "Ballenas", "08:00", "12:00", None, None, 8, 0, 1, 0, None),
    ("BUCEO", "Buceo", "07:15", "12:30", None, None, 6, 1, 1, 0, None),
    ("BUCEO PRIVADO", "Buceo privado", "07:15", "12:30", None, None, 6, 1, 1, 1, "BUCEO"),
    ("CABALGATA", "Cabalgata", "07:30", "11:30", "14:00", "16:30", 6, 0, 0, 0, None),
    # GTT YA NO ESTÁ AQUÍ: es el mismo tour que CLARO —lo confirmó el lodge— y estaba
    # partiendo el mismo tour en dos filas de la agenda. En una base que ya lo tenga, la
    # unificación del arranque le mueve las salidas a CLARO y borra la fila.
    # ISLA NI ISLA PRIVADO ESTÁN AQUÍ: son el mismo tour que SNORKEL —el snorkel en Isla
    # del Caño, mismo horario, mismo bote, misma entrada del parque— y estaban partiendo
    # la salida en dos filas de la agenda. En una base que ya los tenga, la unificación
    # del arranque les mueve las salidas a SNORKEL y borra las filas.
    ("MANGLAR", "Manglar", "06:30", "13:00", None, None, 7, 0, 1, 0, None),
    ("NW", "NW", "17:45", "19:45", None, None, 4, 0, 0, 0, None),
    ("PAJAREO", "Pajareo", "06:00", "08:00", None, None, 6, 0, 0, 0, None),
    ("PAJAREO PRIVADO", "Pajareo privado", "06:00", "08:00", None, None, 6, 0, 0, 1, "PAJAREO"),
    ("PESCA", "Pesca (medio día)", "08:00", "12:00", None, None, 6, 0, 1, 0, None),
    # PNC va por tierra: lo dijo el lodge al pedir que no se le pidiera bote ni capitán.
    # Sigue necesitando entrada al SINAC —es el parque— pero no ocupa un bote ni sale en
    # la pantalla de Transporte.
    ("PNC", "PNC", "07:30", "12:30", None, None, 8, 1, 0, 0, None),
    ("PNC PRIVADO", "PNC privado", "07:30", "12:30", None, None, 8, 1, 0, 1, "PNC"),
    ("SIRENA", "Sirena", "06:15", "13:30", None, None, 8, 1, 1, 0, None),
    ("SNORKEL", "Snorkel", "07:15", "12:30", None, None, 8, 1, 1, 0, None),
    # Actividades en el lodge: no llevan bote ni entrada al SINAC. El horario es
    # variable (lo coordina recepción), así que se deja sin hora fija y el
    # itinerario del huésped lo pide completar.
    ("CLARO", "Claro del Bosque", None, None, None, None, 10, 0, 0, 0, None),
    ("SPA", "Spa / Masajes", None, None, None, None, 20, 0, 0, 0, None),
    ("TREENET", "Treenet", "16:00", "18:00", None, None, 4, 0, 0, 0, None),
    # San Josecito ya existía en el itinerario del huésped —con su hora y su duración—
    # pero NO en este catálogo. Eso lo dejaba fuera de la agenda y del reparto de guías,
    # y además hacía imposible que la nomenclatura nueva (KSJ) apuntara a él: la clave
    # foránea de tour_asignado exige que el código exista aquí.
    #
    # El horario es el que ya dice su propia ficha de itinerario, no uno inventado. El
    # bote y la entrada del SINAC quedan sin marcar: eso no está escrito en ninguna
    # parte y se completa desde la pantalla de Catálogo.
    # EL KAYAK VA EN BOTE. Lo corrigió el lodge. Entró sin bote porque el comunicado de
    # la nomenclatura 2027 da el nombre y nada más, y aquí se prefirió no inventar; pero
    # a San Josecito se llega por mar, así que la salida necesita bote, capitán y
    # ayudante como cualquier otra. Sin la marca no salía siquiera en Transporte.
    ("SAN JOSECITO", "San Josecito", "07:30", "11:30", None, None, 8, 0, 1, 0, None),
]

# Los tours del catálogo de abreviaturas 2027 que NO tienen equivalente en la lista de
# arriba. Entran para que una reserva que los use genere su salida en vez de quedar como
# «paquete desconocido».
#
# VAN SIN HORARIO A PROPÓSITO, y sin bote ni entrada del SINAC. El documento da el
# nombre y la modalidad, no la operación: cuánto dura un Kayak a San Josecito, cuánta
# gente lleva un guía o si el Discovery Scuba necesita bote no está escrito en ninguna
# parte, y ponerlo a ojo llenaría la hoja del día de horarios inventados que nadie
# comprobó. Sin horario el sistema ya sabe comportarse —lo mismo hace con Claro del
# Bosque y el Spa— y el itinerario del huésped pide completarlo.
#
# Se editan desde la pantalla de Catálogo, sin tocar código.
TOURS_2027_NUEVOS = [
    # KSJ NO está aquí: es el SAN JOSECITO que ya existe, con el nombre nuevo. Ver la
    # tabla de equivalencias en opera_paquetes.CATALOGO_2027.
    ("DSD", "Discovery Scuba Diving"),
    ("SFF", "Pesca deportiva · día completo"),
    ("CLW", "Pared de escalada"),
    ("HDA", "Media jornada de aventura"),
    ("NGW", "Caminata naturalista en los jardines"),
]
TOURS += [(cod, nombre, None, None, None, None, 8, 0, 0, 0, None)
          for cod, nombre in TOURS_2027_NUEVOS]

BOTES = [
    ("CHULIN", 13, 1),
    ("COATI", 10, 1),
    ("TIBURON", 20, 1),
    ("TAMANDUA", 8, 1),
    ("PRIVADO", None, 0),
    ("EXTERNO", None, 0),
]

GUIAS = [
    ("DIEGO", 0), ("JOSE", 0), ("RAFA", 0), ("STEVEN", 0),
    ("TIBI", 0), ("JOHAN", 0), ("EXTERNO", 1),
]

# Los capitanes del lodge. De aquí salen TAMBIÉN los ayudantes: la misma persona es
# capitán un día y ayudante otro, según con quién le toque el bote.
CAPITANES = ["WILL", "JUNIOR", "EZEQUIEL", "NERYS", "DYLAN"]

# Quién hace el trecho de tierra de Drake: de la playa de Agujitas a la pista. Lo pidió
# el lodge con estas dos opciones. EXTERNO no es una persona: es la respuesta «ese viaje
# no lo ponemos nosotros», y tiene que poder decirse porque dejarlo sin asignar significa
# otra cosa —que nadie lo ha resuelto—. Ver la tabla en schema.sql.
TERRESTRES = [("JONATHAN", 1), ("EXTERNO", 0)]

AMENIDADES = [
    ("Cena privada", "Notificar a cocina/servicio para coordinar montaje y menú", "Cocina/Servicio"),
    # El cóctel o mocktail con una tapa al atardecer de la primera noche. A diferencia de
    # la cena privada no hay día que elegir: es siempre el día de llegada, a las 4:30 p.m.
    # en Terra Kitchen (ver restaurantes.SUNSET_*). Sale en Restaurantes, en «Actividades
    # especiales», debajo de las cenas privadas.
    ("Sunset Activity",
     "Cóctel o mocktail al atardecer + 1 tapa por persona · 4:30 p.m. en Terra Kitchen, "
     "el día de llegada",
     "Cocina/Servicio"),
    ("Decoración por cumpleaños", "Notificar a housekeeping para preparar decoración en la habitación", "Housekeeping"),
    ("Luna de miel / cliente VIP", "Marcar reserva como VIP en el dashboard + notificar a gerencia/recepción", "Gerencia/Recepción"),
    ("Botella de vino cortesía", "Notificar a bar/bodega para dejarla en la habitación antes del check-in", "Bar/Bodega"),
    ("Frutas de cortesía", "Notificar a cocina para preparar canasta antes del check-in", "Cocina"),
    ("Tarjeta de bienvenida", "Notificar a recepción para colocarla antes del check-in", "Recepción"),
    ("Frutas con chocolate cortesía", "Notificar a cocina para preparar antes del check-in", "Cocina"),
    # El queque de cumpleaños. Lo encargan por la reserva, con sabor y número de
    # personas, y hasta ahora no estaba en ninguna lista: la nota lo pedía y la hoja de
    # cocina no decía nada. Es una tarea con antelación —hay que hornearlo— así que
    # perderla no se arregla el mismo día.
    ("Pastel / queque", "Notificar a cocina — confirmar sabor y para cuántas personas", "Cocina"),
    ("Sofá cama extra", "Notificar a housekeeping para armar la habitación con anticipación", "Housekeeping"),
    ("Restricción alimentaria / alergia", "AVISAR A COCINA antes del check-in — revisar el detalle en la reserva", "Cocina"),
    ("Requerimiento de movilidad / accesibilidad", "Coordinar habitación accesible y apoyo en traslados", "Recepción/Operaciones"),
    ("Cuna / bebé", "Notificar a housekeeping para colocar cuna en la habitación", "Housekeeping"),
    # Lo que el huésped PIDE en su reserva y hay que dejarle puesto antes de que llegue.
    # Lo pidió el lodge: «todo request del cliente que aparezca en la reserva manejarlo
    # como amenidad según corresponda». Venía escrito al final de la nota —«EXTRA
    # PILLOWS», «Extra pillows and towels, please»— y no lo recogía nadie.
    ("Almohadas o toallas extra",
     "Notificar a housekeeping para dejarlas en la habitación antes del check-in",
     "Housekeeping"),
]
# Nota: las BEBIDAS INCLUIDAS estuvieron aquí un día y se quitaron. No son una amenidad:
# una amenidad es algo que hay que PREPARAR —la cuna, la decoración, la canasta— y esto
# no se prepara, se sabe. Van en reserva.bebidas_incluidas y se muestran junto al régimen
# en la hoja de restaurantes, que es donde el salonero mira antes de servir.


# Los tratamientos del spa, con los nombres y las duraciones EXACTAS del formulario que
# el spa ya le manda al huésped. Se siembran para que el sistema arranque con lo que ya
# se ofrece, y son editables desde el Catálogo: la duración, el nombre y "Promo of the
# week" cambian sin tocar código.
#
# (codigo, nombre, minutos, tipo, orden)
SERVICIOS_SPA = [
    ("DEEP",    "Deep Connection",    90, "MASAJE", 1),
    ("PACHA",   "Pachamama Touch",    60, "MASAJE", 2),
    ("FRESH",   "Fresh Soul",         90, "MASAJE", 3),
    ("FLORA",   "Flora Experience",   60, "FACIAL", 4),
    ("OCEAN",   "Ocean Breeze",       60, "MASAJE", 5),
    ("RAIN",    "Rainforest Delight", 60, "MASAJE", 6),
    ("JUNGLE",  "Jungle Bliss",       40, "MASAJE", 7),
    ("SOUL",    "Soul and Body",      30, "MASAJE", 8),
    ("PROMO",   "Promo of the week",  60, "OTRO",   9),
]

# El equipo del spa. Se siembra para que la agenda pueda repartir citas desde el primer
# día sin tener que configurar nada, y se edita desde el Catálogo.
#
# VA CON «OR IGNORE», NO CON «REPLACE», y eso es lo que hace que agregar un nombre aquí
# alcance: en la base ya instalada entran solo las que faltan, y a las que el lodge haya
# apagado desde el Catálogo no se les toca el interruptor — la fila sigue existiendo, así
# que el arranque siguiente la salta.
#
# CUÁNTAS SON NO ES SOLO UNA LISTA: el aviso de choques del spa cuenta las terapeutas
# activas para saber cuántas citas caben a la misma hora. Con dos, dos; con cuatro,
# cuatro. Agregar un nombre de más aquí abriría huecos que nadie puede atender.
TERAPEUTAS_SPA = [("Hellen",), ("Rocío",), ("Ivania",), ("Xinia",)]

# Las que se sembraron sin nombre antes de que el lodge los diera. Se renombran una sola
# vez al arrancar, arrastrando sus citas: el nombre es la llave y 'spa_cita.terapeuta'
# lo guarda como texto, así que cambiarlo a secas dejaría las citas apuntando a alguien
# que ya no existe.
TERAPEUTAS_RENOMBRADAS = [("Terapeuta 1", "Hellen"), ("Terapeuta 2", "Rocío")]
_MARCA_TERAPEUTAS = "terapeutas_con_nombre_v1"

# Las prendas de lavandería: las ocho del formulario de Google que se le manda hoy al
# huésped, en el mismo orden.
#
# Dos erratas del original NO se heredan: decía "Long slevee shirts" y "preffer". La
# lista es editable desde la pantalla, así que agregar 'Chaqueta' o 'Toalla' es una fila.
PRENDAS_HK = [
    ("SOCKS",  "Pares de medias",     "Pair of socks",      1),
    ("SHORTS", "Pantalones cortos",   "Shorts",             2),
    ("PANTS",  "Pantalones largos",   "Long pants",         3),
    ("TSHIRT", "Camisetas",           "T-shirt",            4),
    ("LSHIRT", "Camisas manga larga", "Long sleeve shirts", 5),
    ("UNDER",  "Ropa interior",       "Underwear",          6),
    ("BLOUSE", "Blusas",              "Blouse",             7),
    ("DRESS",  "Vestidos",            "Dress",              8),
]


# Columnas agregadas después de que el sistema ya estaba en uso. El esquema se crea
# con CREATE TABLE IF NOT EXISTS, así que en una base que ya existe estas columnas
# NO aparecen solas: hay que agregarlas explícitamente. Sin esto fallan al importar
# el PDF, al abrir Restaurantes y al guardar permisos.
COLUMNAS_NUEVAS = [
    # PROVEEDURÍA. Las dos llegaron con la fase de registrar movimientos, y sin esto una
    # base creada con la fase anterior se queda sin ellas: el esquema no las agrega
    # porque la tabla ya existe. Lo vi en una base de pruebas —«table pv_documento has
    # no column named origen»— y en el servidor habría sido lo mismo con la pantalla
    # abierta.
    #
    # 'origen' es lo que permite que la hoja y la aplicación convivan: reimportar borra
    # y recarga lo de la hoja y no se lleva lo registrado aquí. 'estado' va en la LÍNEA
    # porque una orden de compra llega a medias.
    ("pv_documento", "origen", "TEXT NOT NULL DEFAULT 'APP'"),
    ("pv_movimiento", "estado", "TEXT NOT NULL DEFAULT 'Recibido'"),
    # El nivel (mínimo y máximo) también lleva su origen, y por lo mismo: sin él,
    # reimportar la hoja borraba los que alguien hubiera puesto desde la pantalla.
    # 'HOJA' por defecto aquí y NO 'APP': los que ya existan en una base vinieron todos
    # de la importación, que es lo único que los escribía hasta ahora.
    ("pv_nivel", "origen", "TEXT NOT NULL DEFAULT 'HOJA'"),
    ("pv_nivel", "actualizado_en", "TEXT"),
    ("pv_nivel", "actualizado_por", "TEXT"),
    # Y EL CATÁLOGO, por exactamente lo mismo. Mientras la hoja fue lo único que escribía
    # productos y proveedores, reimportar borraba las dos tablas enteras y las volvía a
    # llenar — y eso era correcto. Con el alta desde la pantalla pasó a ser una trampa con
    # fecha: alguien crea un producto, al mes otro reimporta «para actualizar», y el
    # producto desaparece dejando sus movimientos colgados de un código sin ficha, que es
    # el problema de los 68 huérfanos otra vez.
    #
    # 'HOJA' por defecto y NO 'APP': todo lo que ya exista en una base vino de la
    # importación, que es lo único que las escribía hasta ahora.
    ("pv_proveedor", "origen", "TEXT NOT NULL DEFAULT 'HOJA'"),
    ("pv_producto", "origen", "TEXT NOT NULL DEFAULT 'HOJA'"),
    # EL TEXTO QUE EL HUÉSPED LEE de cada tour, editable desde el Catálogo.
    #
    # Hasta ahora vivía escrito en catalogo_itinerario.py, o sea que cambiarle la
    # descripción a un tour exigía tocar un archivo y desplegar. Y entonces no se cambia:
    # la descripción se queda vieja y recepción la corrige a mano en cada itinerario, una
    # reserva por vez — que es trabajo repetido y además queda distinta cada vez.
    #
    # VACÍAS POR DEFECTO, y es deliberado: vacío quiere decir «usá el texto de siempre».
    # Copiarles lo que hay hoy en el archivo haría que el día que se corrija una
    # descripción ahí, las fichas ya copiadas siguieran diciendo lo viejo — y nadie
    # sabría por qué dos tours iguales salen distintos.
    ("tour_catalogo", "itin_nombre", "TEXT"),
    ("tour_catalogo", "itin_duracion", "TEXT"),
    ("tour_catalogo", "itin_horario", "TEXT"),
    ("tour_catalogo", "itin_detalles", "TEXT"),
    # LA RESERVA QUE CREÓ EL LODGE, no Opera. La pone el cambio de habitación de
    # emergencia: se daña la 6 y hay que mover al huésped a un cuarto libre YA, y ese
    # cuarto todavía no tiene reserva porque Opera se actualiza después.
    #
    # Hace falta como columna y no como una marca en el número: la regla de cancelar por
    # ausencia mira todas las reservas de las fechas que Opera cubre y cancela las que no
    # vinieron en el lote. Esta nunca va a venir en el lote —Opera no la conoce— así que
    # sin esta marca se cancelaría sola en la siguiente sincronización, media hora
    # después de que recepción movió al huésped, y sin que nada avisara.
    ("reserva", "creada_por_el_lodge", "INTEGER NOT NULL DEFAULT 0"),
    # Quién y cuándo dio por recibida la línea DESDE LA APLICACIÓN. Vacío en todo lo que
    # ya existe, y es lo correcto: ese estado lo trajo la hoja. Es lo que hace que
    # reimportar no borre un recibo hecho aquí; ver la columna en schema.sql.
    ("pv_movimiento", "recibido_en", "TEXT"),
    ("pv_movimiento", "recibido_por", "TEXT"),
    # Lo que la bodega contó, si no fue lo que la orden pedía. Vacío en todo lo que ya
    # existe, y es lo correcto: de esas líneas nadie dijo nunca que faltara nada.
    ("pv_movimiento", "cantidad_recibida", "REAL"),
    # Si la nota escrita a mano SUSTITUYE a la que la hoja ya decía, en vez de ir
    # delante. Lo pidió el lodge; ver el comentario de la columna en schema.sql.
    ("nota_hoja", "reemplaza", "INTEGER NOT NULL DEFAULT 0"),
    # Lo que el huésped COMPRÓ, según los paquetes de Opera. No son salidas de la agenda
    # —la fecha del paquete es la de facturación— pero sí es lo que permite ver que a una
    # reserva le quedan tours por repartir aunque su itinerario ya tenga alguno. Ver
    # loader.COLUMNAS_POR_AREA.
    ("reserva", "tours_vendidos", "TEXT"),
    ("reserva", "block_code", "TEXT"),
    ("reserva", "forzar_restaurante", "TEXT"),
    ("usuario", "permisos_json", "TEXT"),
    ("amenidad_tarea", "fecha", "TEXT"),
    ("reserva", "regimen", "TEXT"),
    # Las dos que protegen el trabajo hecho a mano de la siguiente importación del PDF.
    # Ver los comentarios en schema.sql y en loader.py.
    ("amenidad_tarea", "editado_a_mano", "INTEGER NOT NULL DEFAULT 0"),
    # Quitada a mano. Ver el comentario de la columna en schema.sql.
    ("amenidad_tarea", "oculta", "INTEGER NOT NULL DEFAULT 0"),
    ("tour_asignado", "origen", "TEXT NOT NULL DEFAULT 'PDF'"),
    ("tour_asignado", "pax_editado_a_mano", "INTEGER NOT NULL DEFAULT 0"),
    # El día del reporte de un tour que recepción movió, y lo que el sistema generó la
    # última vez en cada itinerario. Ver los comentarios en schema.sql.
    ("tour_asignado", "fecha_reporte", "TEXT"),
    ("itinerario", "filas_base_json", "TEXT"),
    # La marca de modificación de Opera, para no reprocesar lo que no cambió.
    ("reserva", "opera_modificado_en", "TEXT"),
    # El punto de embarque que puso recepción a mano. Ver el comentario de las columnas
    # en schema.sql: sin esto, la corrección duraba hasta el siguiente ciclo de Opera.
    ("reserva", "punto_entrada_a_mano", "INTEGER NOT NULL DEFAULT 0"),
    ("reserva", "punto_salida_a_mano", "INTEGER NOT NULL DEFAULT 0"),
    # La hora escrita es la del bote y no la de un vuelo: una recogida en otro lodge.
    # Ver el comentario de las columnas en schema.sql.
    ("reserva", "hora_entrada_fija", "INTEGER NOT NULL DEFAULT 0"),
    ("reserva", "hora_salida_fija", "INTEGER NOT NULL DEFAULT 0"),
    # La foto del reparto de restaurantes que sostiene un movimiento manual, para que
    # mover una habitación no mueva a las demás. Ver restaurantes.fijar_el_resto.
    ("restaurante_cambio", "congelado", "INTEGER NOT NULL DEFAULT 0"),
    # Quién maneja el bote de cada corrida y quién lo acompaña. La tabla 'traslado' ya
    # existe en la base instalada, así que el CREATE TABLE IF NOT EXISTS no corre y estas
    # dos no aparecerían solas.
    ("traslado", "capitan_nombre", "TEXT"),
    ("traslado", "ayudante_nombre", "TEXT"),
    # Lo mismo para la tripulación del bote de un TOUR acuático: se elige en Transporte,
    # igual que la de una corrida de muelle, así que el tour también tiene que guardarla.
    ("tour_asignado", "capitan_nombre", "TEXT"),
    ("tour_asignado", "ayudante_nombre", "TEXT"),
    # La reserva de un aviso regenerado por una fuente. Ver el comentario en schema.sql.
    ("alerta", "referencia_texto", "TEXT"),
    # La modalidad privada de CADA salida. La siembra recupera lo que ya estaba guardado
    # de otra forma: las importaciones de PDF escribían el código «PNC PRIVADO», que el
    # catálogo marca como privado. Sin esta línea esas filas seguirían contándose con las
    # normales hasta que alguien las volviera a importar.
    ("tour_asignado", "es_privado", "INTEGER NOT NULL DEFAULT 0",
     "UPDATE tour_asignado SET es_privado = 1 WHERE tour_codigo IN "
     "(SELECT codigo FROM tour_catalogo WHERE es_privado = 1)"),
    # Los precios de la lavandería. Van aquí y no solo en schema.sql porque las tablas de
    # housekeeping ya existen en la base instalada: el CREATE TABLE IF NOT EXISTS no corre
    # y las columnas nuevas no aparecerían solas.
    ("hk_prenda", "precio_centavos", "INTEGER"),
    ("hk_pedido_item", "precio_centavos", "INTEGER"),
    ("hk_pedido", "total_centavos", "INTEGER"),
    # El desglose del impuesto. Los pedidos hechos antes de esto quedan con estas tres en
    # NULL, y eso es correcto: se cotizaron sin IVA y su total sigue siendo el que se les
    # dijo. La pantalla no les muestra la línea de impuesto.
    ("hk_pedido", "subtotal_centavos", "INTEGER"),
    ("hk_pedido", "iva_centavos", "INTEGER"),
    ("hk_pedido", "iva_porcentaje", "REAL"),
    # Lo que la reserva trae pagado además de las comidas. Va junto al régimen y se
    # muestra en la hoja de restaurantes: el salonero lo necesita antes de servir y
    # antes de pasar la cuenta.
    ("reserva", "bebidas_incluidas", "TEXT"),
    ("reserva", "cortesia", "TEXT"),
    # El plan de tarifa de Opera, de donde sale el régimen cuando la reserva no tiene
    # nota. La tabla 'reserva' ya existe en la base instalada, así que el CREATE TABLE
    # IF NOT EXISTS no corre y esta columna no aparecería sola.
    ("reserva", "plan_tarifa", "TEXT"),
    # La firma de lo último escrito, para releerlo todo sin reescribirlo todo. Ver
    # opera_sync.huella_de.
    ("reserva", "huella_opera", "TEXT"),
    # Quién hace el trecho de tierra de Drake: de la playa de Agujitas a la pista. La
    # tabla 'traslado' ya existe en la base instalada, así que el CREATE TABLE IF NOT
    # EXISTS no corre y esta columna no aparecería sola. Ver transporte_terrestre.
    ("traslado", "terrestre_nombre", "TEXT"),
    # El área que registró una salida desde su pantalla (Transporte, Mantenimiento o
    # Proveeduría); NULL es desde el Control de combustible. Lo pidió el lodge
    # (2026-12-31) para cuando el encargado no esté. Ver ci.salida.
    ("comb_mov", "area", "TEXT"),
    # Dónde se monta la cena privada (uno de cena_lugar). Lo pidió el lodge (2026-12-31).
    ("amenidad_tarea", "lugar", "TEXT"),
    # El Wellness Program (2027-01-01): las actividades y sus citas viven en las tablas
    # del spa, marcadas con su programa. Lo viejo queda como SPA por el DEFAULT, que es
    # lo que era. Ver spa.revisar_choque_wellness.
    ("spa_servicio", "programa", "TEXT NOT NULL DEFAULT 'SPA'"),
    ("spa_servicio", "cupo", "INTEGER NOT NULL DEFAULT 1"),
    ("spa_servicio", "lugar", "TEXT"),
    ("spa_cita", "programa", "TEXT NOT NULL DEFAULT 'SPA'"),
    ("spa_cita", "lugar", "TEXT"),
    # La hora de la cena privada (2027-01-01), para el lugar compartido: una cena en
    # Casa Shebo bloquea ahí el spa y el wellness. Ver lugar_compartido.py.
    ("amenidad_tarea", "hora", "TEXT"),
]


# ---------------------------------------------------------------------------
# Índices
# ---------------------------------------------------------------------------
# La base no tenía ninguno (solo el UNIQUE de entrada_sinac, que está por corrección
# y no por velocidad), así que cada consulta por fecha, por reserva o por habitación
# leía la tabla entera. No se nota con pocos datos: se nota cada mes que pasa.
#
# Van aquí y no en schema.sql porque schema.sql se ejecuta con CREATE TABLE IF NOT
# EXISTS y no vuelve a correr sobre una base que ya existe; esto sí corre en cada
# arranque, así que una base vieja también los recibe.


def _iso_de(columna):
    """La expresión con que el sistema reordena 'DD-MM-YY' a 'YY-MM-DD' para comparar.

    TIENE que ser idéntica, carácter por carácter, a la que generan main.sql_fecha() y
    qr_huesped.sql_fecha(): SQLite solo usa un índice por expresión cuando la consulta
    trae exactamente la misma expresión. Si alguien cambia una de las dos, el índice
    deja de servir en silencio y todo vuelve a escanear la tabla.
    """
    return (f"(substr({columna},7,2)||'-'||substr({columna},4,2)"
            f"||'-'||substr({columna},1,2))")


INDICES = [
    # --- reserva ---
    # Igualdad exacta sobre el texto 'DD-MM-YY': quién entra y quién sale ese día.
    ("idx_reserva_arr_date", "CREATE INDEX IF NOT EXISTS idx_reserva_arr_date ON reserva (arr_date)"),
    ("idx_reserva_dep_date", "CREATE INDEX IF NOT EXISTS idx_reserva_dep_date ON reserva (dep_date)"),
    # Rangos de fechas. Sin estos, pedir un mes de reservas recorre toda la historia.
    ("idx_reserva_arr_iso",
     f"CREATE INDEX IF NOT EXISTS idx_reserva_arr_iso ON reserva ({_iso_de('arr_date')})"),
    ("idx_reserva_dep_iso",
     f"CREATE INDEX IF NOT EXISTS idx_reserva_dep_iso ON reserva ({_iso_de('dep_date')})"),
    # El que más se usa de todos: la página del huésped busca "quién ocupa esta
    # habitación hoy" y se consulta una vez por habitación en cada carga.
    ("idx_reserva_room_arr",
     f"CREATE INDEX IF NOT EXISTS idx_reserva_room_arr ON reserva (room_no, {_iso_de('arr_date')})"),
    ("idx_reserva_grupo", "CREATE INDEX IF NOT EXISTS idx_reserva_grupo ON reserva (grupo_id)"),
    # --- tours ---
    ("idx_tour_asig_fecha", "CREATE INDEX IF NOT EXISTS idx_tour_asig_fecha ON tour_asignado (fecha)"),
    ("idx_tour_asig_conf", "CREATE INDEX IF NOT EXISTS idx_tour_asig_conf ON tour_asignado (conf_no)"),
    ("idx_tour_asig_tour_fecha",
     "CREATE INDEX IF NOT EXISTS idx_tour_asig_tour_fecha ON tour_asignado (tour_codigo, fecha)"),
    # --- el resto de los JOIN por número de reserva ---
    ("idx_huesped_conf", "CREATE INDEX IF NOT EXISTS idx_huesped_conf ON huesped (conf_no)"),
    ("idx_amenidad_conf", "CREATE INDEX IF NOT EXISTS idx_amenidad_conf ON amenidad_tarea (conf_no)"),
    ("idx_amenidad_fecha", "CREATE INDEX IF NOT EXISTS idx_amenidad_fecha ON amenidad_tarea (fecha)"),
    ("idx_amenidad_estado", "CREATE INDEX IF NOT EXISTS idx_amenidad_estado ON amenidad_tarea (estado)"),
    # Por área: es como agrupa la pantalla de Amenidades y como filtra el resumen las
    # restricciones de cocina. La clave primaria (amenidad_id, area) ya sirve para buscar
    # las áreas DE una amenidad; esto sirve para el camino contrario.
    ("idx_amenidad_area_area",
     "CREATE INDEX IF NOT EXISTS idx_amenidad_area_area ON amenidad_area (area)"),
    ("idx_entrada_sinac_fecha", "CREATE INDEX IF NOT EXISTS idx_entrada_sinac_fecha ON entrada_sinac (fecha)"),
    # --- housekeeping ---
    # La consulta de la pantalla: los pedidos de un día, en orden de hora de recolección.
    ("idx_hk_pedido_fecha",
     "CREATE INDEX IF NOT EXISTS idx_hk_pedido_fecha ON hk_pedido (fecha, hora)"),
    # Y los de una reserva, que es lo que ve el huésped al abrir su enlace.
    ("idx_hk_pedido_conf",
     "CREATE INDEX IF NOT EXISTS idx_hk_pedido_conf ON hk_pedido (conf_no)"),
    ("idx_hk_item_pedido",
     "CREATE INDEX IF NOT EXISTS idx_hk_item_pedido ON hk_pedido_item (pedido_id)"),
    ("idx_alerta_resuelto", "CREATE INDEX IF NOT EXISTS idx_alerta_resuelto ON alerta (resuelto)"),
    # --- pasaportes ---
    # Siempre se piden por reserva: la pantalla del guía resuelve primero qué reservas van
    # en su salida y después busca las fotos de cada una.
    ("idx_pasaporte_conf",
     "CREATE INDEX IF NOT EXISTS idx_pasaporte_conf ON pasaporte_foto (conf_no)"),
    ("idx_sugerencia_estado",
     "CREATE INDEX IF NOT EXISTS idx_sugerencia_estado ON sugerencia_grupo (estado)"),
    # --- sync_log, la bitácora de cambios ---
    # Los nueve disparadores de schema.sql hacen 'SELECT MAX(version) FROM sync_log' en
    # CADA alta y CADA modificación. Sin índice eso recorre la tabla, y sync_log no se
    # purgaba nunca: importar un PDF era más lento cada mes. Medido: 48 veces más rápido.
    # (Ahora sí se purga — ver podar_bitacora— pero el índice sigue haciendo falta.)
    ("idx_sync_log_version", "CREATE INDEX IF NOT EXISTS idx_sync_log_version ON sync_log (version)"),
    # No se indexa sync_log(sincronizado): ese índice era de la sincronización entre
    # estaciones, que se retiró. La columna vale 0 en todas las filas, así que el índice
    # no distinguía nada y solo cobraba una escritura más por cada cambio. Se borra en
    # _retirar_indices_que_sobran.
    # No se indexa restaurante_historico(fecha): su clave primaria (fecha, conf_no) ya
    # sirve las consultas por fecha. Un índice más ahí solo costaría escrituras.
]


def _crear_indices(conn):
    """Crea los índices que falten. Idempotente, y no puede impedir el arranque.

    Cada índice va por separado a propósito: si uno falla —una versión de SQLite sin
    índices por expresión, una tabla que todavía no existe— se anota y se sigue con los
    demás. Un sistema sin un índice va lento; un sistema que no arranca no sirve.
    """
    creados, fallos = [], []
    existentes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index'")}
    for nombre, sql in INDICES:
        if nombre in existentes:
            continue
        try:
            conn.execute(sql)
            creados.append(nombre)
        except sqlite3.Error as e:
            fallos.append(f"{nombre} ({e})")
    if creados:
        conn.commit()
        # Con los índices recién puestos, el planificador todavía no sabe cuántas filas
        # hay en cada uno. ANALYZE se lo dice, y solo se paga cuando se crearon.
        try:
            conn.execute("ANALYZE")
            conn.commit()
        except sqlite3.Error:
            pass
        print(f"Índices creados: {len(creados)} ({', '.join(creados)})")
    if fallos:
        print("AVISO: no se pudieron crear estos índices: " + "; ".join(fallos))
    return creados


# Índices que en su momento hicieron falta y ya no. Borrarlos no es cosmética: un índice
# cuesta una escritura más en CADA alta y CADA modificación de su tabla, para siempre.
INDICES_QUE_SOBRAN = [
    # Era de la sincronización entre estaciones, que se retiró. 'sincronizado' vale 0 en
    # todas las filas de la bitácora, así que el índice no separaba nada.
    "idx_sync_log_pendiente",
]


def _retirar_indices_que_sobran(conn):
    """Borra los índices de la lista de arriba. Idempotente, y no puede tumbar el arranque."""
    borrados = []
    existentes = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'index'")}
    for nombre in INDICES_QUE_SOBRAN:
        if nombre not in existentes:
            continue
        try:
            conn.execute(f"DROP INDEX IF EXISTS {nombre}")
            borrados.append(nombre)
        except sqlite3.Error:
            continue
    if borrados:
        conn.commit()
        print(f"Índices retirados: {', '.join(borrados)}")
    return borrados


# Cuántos cambios se conservan en la bitácora.
#
# POR QUÉ HAY QUE PODARLA. 'sync_log' guarda una fila por cada alta y cada modificación
# de nueve tablas, desde el primer día. Nació como el diario de la sincronización entre
# estaciones —que se retiró— y de todo eso hoy se usa UNA sola cosa: el número más alto,
# que es lo que /api/cambios compara para saber si alguien tocó algo. Para responder esa
# pregunta no hace falta ninguna fila vieja.
#
# POR QUÉ 5.000 Y NO UNA. Porque la tabla sigue sirviendo para mirar qué pasó cuando algo
# sale raro —«¿se tocó esta reserva ayer?»— y 5.000 cambios son varias semanas de
# operación. Lo que no puede es crecer sin fin en el mismo disco que lleva la operación.
#
# SE BORRAN LAS VIEJAS, NUNCA LAS NUEVAS, y eso importa: /api/cambios usa MAX(id), así
# que el número que mira no se mueve al podar. Si se borrara por el otro lado, el número
# retrocedería y todas las pantallas abiertas se refrescarían de golpe.
CAMBIOS_QUE_SE_GUARDAN = 5000


def podar_bitacora(conn, cuantos=CAMBIOS_QUE_SE_GUARDAN):
    """Deja en la bitácora de cambios solo los últimos. Devuelve cuántos borró.

    No puede fallar hacia afuera: si esto reventara, impediría arrancar el sistema por no
    poder limpiar una tabla de diagnóstico.
    """
    try:
        borrados = conn.execute(
            """DELETE FROM sync_log WHERE id NOT IN
               (SELECT id FROM sync_log ORDER BY id DESC LIMIT ?)""",
            (max(int(cuantos), 1),)).rowcount
        conn.commit()
        return max(borrados, 0)
    except sqlite3.Error:
        return 0


def _migrar(conn):
    """Agrega las columnas que falten. Es idempotente: se puede correr siempre."""
    agregadas = []
    for fila in COLUMNAS_NUEVAS:
        # El cuarto elemento es OPCIONAL: un SQL que se corre UNA sola vez, justo después
        # de crear la columna, para rellenarla con lo que ya se sabe. Hace falta porque
        # el DEFAULT solo sirve para un valor fijo, y a veces el valor correcto está en
        # otra tabla —la modalidad privada de un tour, por ejemplo, que el catálogo ya
        # conoce—. Sin esto, las filas viejas se quedarían en el valor por defecto hasta
        # que alguien las volviera a importar, que puede no pasar nunca.
        tabla, columna, tipo = fila[0], fila[1], fila[2]
        siembra = fila[3] if len(fila) > 3 else None
        existentes = {r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")}
        if not existentes:
            continue          # la tabla aún no existe; el esquema ya la creará con la columna
        if columna not in existentes:
            conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")
            if siembra:
                conn.execute(siembra)
            agregadas.append(f"{tabla}.{columna}")
    if agregadas:
        conn.commit()
        print("Base actualizada, columnas agregadas: " + ", ".join(agregadas))
    _sin_tumbar_el_arranque(conn, _combustible_por_area)
    _sin_tumbar_el_arranque(conn, _sembrar_unidades_de_combustible)
    _sin_tumbar_el_arranque(conn, _sembrar_lugares_de_cena)
    _sin_tumbar_el_arranque(conn, _sembrar_casa_shebo)
    _renombrar_restaurante(conn, "Vitrales", "Bar el Bosque")
    _corregir_tours_por_tierra(conn)
    _corregir_tours_en_bote(conn)
    _normalizar_horas_del_catalogo(conn)
    _limpiar_lo_que_dejo_una_reserva_caida(conn)
    _poner_nombre_a_las_terapeutas(conn)
    _materializar_permisos(conn)
    # Después de materializar: primero se le da rejilla a quien no la tenga, y luego se
    # le agregan a todos las pantallas nuevas. En ese orden, un usuario recién creado no
    # pasa dos veces por lo mismo.
    _pantallas_nuevas_a_las_rejillas(conn)
    # Después de las pantallas nuevas: esta reparte UNA que aquella deja fuera a
    # propósito, y solo a quien administra. Ver la función.
    _sin_tumbar_el_arranque(conn, _proveeduria_para_quien_administra)
    _sin_tumbar_el_arranque(conn, _controles_fin_para_quien_administra)
    _sin_tumbar_el_arranque(conn, _combustible_para_quien_administra)
    _sin_tumbar_el_arranque(conn, _controles_fin_sin_260_ni_270)
    # Y después de ésa: reparte los dos filtros de la compra externa a quien acaba de
    # quedarse con Proveeduría, para que el día del cambio nadie se quede sin poder
    # recibir. Ver la función.
    _sin_tumbar_el_arranque(conn, _los_dos_filtros_a_quien_ya_recibia)
    _sin_tumbar_el_arranque(conn, _sacar_el_paso_de_facturada)
    _sembrar_perfiles(conn)
    # Después de sembrar los perfiles: estos dos CORRIGEN el de «Guías», que ya existe
    # en la base y que la siembra no toca. En este orden: primero se completa lo que le
    # falta, después se le baja lo que el lodge pidió bajar.
    _tiquetes_del_sinac_a_los_guias(conn)
    _el_guia_no_reparte_la_operacion(conn)
    _arreglar_entradas_sinac(conn)
    _sembrar_areas_de_amenidades(conn)
    _limpiar_grupos_sueltos(conn)
    _quitar_bebidas_de_amenidades(conn)
    _sin_tumbar_el_arranque(conn, _unificar_tours_de_la_nomenclatura)
    _sin_tumbar_el_arranque(conn, _ordenar_los_itinerarios_por_hora)
    _sin_tumbar_el_arranque(conn, _renombrar_los_cuartos_de_guias)
    _sin_tumbar_el_arranque(conn, _agregar_los_bt_a_los_itinerarios)
    # DESPUÉS de las dos de arriba: las dos agregan filas, y esta limpia lo que haya
    # quedado repetido —por ellas o por el error que tenía `_identidad`—.
    _sin_tumbar_el_arranque(conn, _quitar_las_filas_repetidas_del_itinerario)
    _sin_tumbar_el_arranque(conn, _pasar_los_desayunos_a_la_tabla_de_comidas)
    _sin_tumbar_el_arranque(conn, _limpiar_los_nombres_del_rooming)
    _sin_tumbar_el_arranque(conn, _externo_es_siempre_de_fuera)
    _purgar_sesiones(conn)
    # Al final, con las tablas ya creadas y los duplicados ya limpios.
    _crear_indices(conn)
    _retirar_indices_que_sobran(conn)
    _sin_tumbar_el_arranque(conn, podar_bitacora)
    return agregadas


def _sacar_el_paso_de_facturada(conn):
    """Devuelve a «Pendiente de Ingreso» las líneas que quedaron en «Facturada».

    EL PASO SE QUITÓ porque lo pidió el lodge, y con razón: la factura llega por correo
    días antes o viene en la mano del transportista, así que el paso se salteaba casi
    siempre y una orden podía estar verificada en Hacienda sin haber pasado por él. Un
    paso que se saltea no mide nada.

    Quitarlo deja un problema con fecha: una línea guardada en «Facturada» queda en un
    estado que ya no está en la lista, y entonces el sistema no sabe cuán avanzada está —
    la pantalla la pinta fuera del camino y el botón del paso siguiente no aparece.

    SE VUELVE ATRÁS Y NO ADELANTE. «Facturada» quería decir que llegó el papel, no que
    alguien hubiera visto la mercadería; moverla a «En Hacienda» sería dar por hecha una
    verificación física que nadie hizo. Hacia atrás no se pierde nada real: el número de
    factura sigue guardado en el documento y en su paso.
    """
    if "pv_movimiento" not in {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}:
        return 0
    cur = conn.execute(
        "UPDATE pv_movimiento SET estado = 'Pendiente de Ingreso' "
        "WHERE estado = 'Facturada'")
    # El paso en sí se queda en el historial: es cierto que alguien lo marcó ese día, y
    # borrarlo sería reescribir lo que pasó. Solo deja de poder darse de nuevo.
    if cur.rowcount:
        print(f"[proveeduría] {cur.rowcount} línea(s) volvieron de «Facturada» a "
              "«Pendiente de Ingreso»: ese paso ya no existe.")
    conn.commit()
    return cur.rowcount or 0


def _sembrar_areas_de_amenidades(conn):
    """Le da a cada amenidad existente su fila en amenidad_area.

    Las amenidades de antes tenían un solo departamento, guardado en
    amenidad_tarea.area_responsable. Se copia tal cual, con su estado, para que sigan
    comportándose EXACTAMENTE igual: un solo área, un solo estado.

    Se corre en cada arranque y solo toca las que no tengan ninguna fila. Así una base
    vieja se pone al día sola, y las que ya se migraron no se vuelven a tocar.

    Un requerimiento SIN filas de área sería invisible para todos los departamentos, y
    eso es una tarea perdida. Por eso esto corre siempre y no una sola vez.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(amenidad_area)")}:
        return 0
    if not {r[1] for r in conn.execute("PRAGMA table_info(amenidad_tarea)")}:
        return 0
    cur = conn.execute(
        """INSERT OR IGNORE INTO amenidad_area (amenidad_id, area, estado)
           SELECT a.id, a.area_responsable, a.estado
           FROM amenidad_tarea a
           WHERE a.area_responsable IS NOT NULL AND TRIM(a.area_responsable) != ''
             AND NOT EXISTS (SELECT 1 FROM amenidad_area x WHERE x.amenidad_id = a.id)""")
    n = cur.rowcount or 0
    if n:
        conn.commit()
        print(f"Departamentos de amenidades sembrados: {n}")
    return n


def _quitar_bebidas_de_amenidades(conn):
    """Borra las tareas de «Bebidas incluidas», que estuvieron un día como amenidad.

    Se sacaron del catálogo porque no lo son: una amenidad es algo que hay que PREPARAR
    y esto no se prepara, se sabe. Ahora va en reserva.bebidas_incluidas.

    Si no se borraran, las que se hubieran creado quedarían para siempre en la lista de
    tareas pendientes de cocina, sin nada que hacer y sin forma de cerrarlas — y una
    lista con tareas que no se pueden completar deja de leerse entera.
    """
    n = conn.execute(
        "DELETE FROM amenidad_tarea WHERE amenidad = 'Bebidas incluidas'").rowcount
    conn.execute(
        "DELETE FROM amenidad_catalogo WHERE nombre = 'Bebidas incluidas'")
    if n:
        conn.commit()
        print(f"Se quitaron {n} amenidades de «Bebidas incluidas»: ahora van con el régimen.")


def _ordenar_los_itinerarios_por_hora(conn):
    """Pone en hora las filas de los itinerarios YA GUARDADOS.

    El orden por hora se arregló donde se arma el itinerario, pero eso solo alcanza a
    los que se armen de ahora en adelante: el itinerario se guarda una vez y después se
    lee de la base —el PDF, la página del QR y la pantalla salen todos de ahí—, así que
    sin esto los que ya existen seguirían saliendo en desorden hasta que alguien le
    diera a «Rehacer automático». Y nadie se lo da, porque el desorden no se ve en la
    pantalla de recepción: se ve en el documento que recibe el huésped.

    Solo REORDENA. No toca una palabra de lo que dice cada fila, así que lo que
    recepción haya escrito a mano se conserva igual, en su sitio.

    Medido en la base del lodge: 270 itinerarios guardados, 15 con dos actividades el
    mismo día, 3 de ellos en desorden.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(itinerario)")}:
        return 0
    import json as _json
    import itinerario as _itin

    cambiados = 0
    for fila in conn.execute("SELECT conf_no, filas_json FROM itinerario").fetchall():
        try:
            filas = _json.loads(fila["filas_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(filas, list):
            continue
        ordenadas = _itin.incorporar_faltantes(filas, [])
        if ordenadas == filas:
            continue
        conn.execute("UPDATE itinerario SET filas_json = ? WHERE conf_no = ?",
                     (_json.dumps(ordenadas, ensure_ascii=False), fila["conf_no"]))
        cambiados += 1
    if cambiados:
        conn.commit()
        print(f"Itinerarios reordenados por hora: {cambiados}")
    return cambiados


def _renombrar_los_cuartos_de_guias(conn):
    """Las reservas que ya entraron con el número de Opera pasan al del lodge.

    Opera manda los cuartos de la casa de guías como «31G» y «32G»; aquí dentro se
    llaman «G16» y «G15». La traducción se hace al cargar, pero las que YA estaban
    cargadas se quedarían con el número de Opera para siempre: el itinerario, el spa y la
    publicación guardan una copia del número, y en la hoja del día el renglón del guía
    diría «31G», que no le dice nada a quien la lee en el muelle.

    Ver habitaciones.py, que es donde está el mapa y el porqué.
    """
    import habitaciones as _habs
    cambiadas = 0
    for viejo, nuevo in _habs.CUARTOS_DE_GUIA.items():
        for tabla, col in (("reserva", "room_no"), ("spa_cita", "room_no"),
                           ("spa_cita", "room_no_pedida")):
            if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")}:
                continue
            cambiadas += conn.execute(
                f"UPDATE {tabla} SET {col} = ? WHERE {col} = ?", (nuevo, viejo)).rowcount
    if cambiadas:
        conn.commit()
        print(f"Cuartos de guías renombrados al número del lodge: {cambiadas} fila(s)")
    return cambiadas


def _agregar_los_bt_a_los_itinerarios(conn):
    """Mete el viaje de bote EXTRA en los itinerarios YA GUARDADOS.

    El BT entró al itinerario donde el itinerario se arma, pero eso solo alcanza a los
    que se armen de ahora en adelante: el documento se guarda una vez y después se lee de
    la base —el PDF, la página del QR y la pantalla salen todos de ahí—, así que sin esto
    el huésped que ya tiene su itinerario impreso seguiría sin saber que hay un bote.

    Medido en la base del lodge: la reserva de la habitación 25 tiene un BT el 08 de
    noviembre a las 6:25 a.m. y su itinerario guardado no tiene NINGUNA fila ese día.

    SOLO AGREGA LA FILA DEL BOTE. No vuelve a armar el itinerario: si recepción borró un
    tour a propósito, se queda borrado. Y si la fila del bote ya está —porque el
    itinerario se regeneró en la última sincronización— no se duplica.
    """
    tablas = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"itinerario", "traslado_extra"} <= tablas:
        return 0
    import json as _json
    import itinerario as _itin

    cambiados = 0
    for fila in conn.execute(
            "SELECT DISTINCT conf_no FROM traslado_extra WHERE conf_no IS NOT NULL"
    ).fetchall():
        conf_no = fila["conf_no"]
        guardado = conn.execute(
            "SELECT filas_json FROM itinerario WHERE conf_no = ?", (conf_no,)).fetchone()
        if not guardado:
            continue
        try:
            guardadas = _json.loads(guardado["filas_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(guardadas, list):
            continue
        datos = _itin.datos_de_reserva(conn, conf_no)
        if not datos:
            continue
        actuales, _avisos = _itin.construir_itinerario(datos)
        solo_el_bote = [f for f in actuales if f.get("actividad") == "Boat Transfer"]
        faltan = _itin.detectar_faltantes(guardadas, solo_el_bote)
        if not faltan:
            continue
        conn.execute(
            "UPDATE itinerario SET filas_json = ? WHERE conf_no = ?",
            (_json.dumps(_itin.incorporar_faltantes(guardadas, faltan),
                         ensure_ascii=False), conf_no))
        cambiados += 1
    if cambiados:
        conn.commit()
        print(f"Itinerarios con el traslado en bote agregado: {cambiados}")
    return cambiados


def _quitar_las_filas_repetidas_del_itinerario(conn):
    """Junta las filas que quedaron repetidas en los itinerarios YA GUARDADOS.

    DE DÓNDE SALIERON. `detectar_faltantes` comparaba el TEXTO CRUDO de la actividad
    mientras el resto del módulo comparaba el nombre normalizado. Así que cada vez que
    recepción le agregaba algo a una fila —«Claro del Bosque — con Andrey»—, la siguiente
    sincronización reconstruía la fila con el nombre pelado, no la reconocía como la
    misma, y la agregaba. Una vez por cada fila editada: por eso en una reserva aparecen
    repetidas «muchas cosas» y no una sola. Lo encontró el lodge en la habitación 20.

    ARREGLAR LA COMPARACIÓN NO ALCANZA: el itinerario se guarda una vez y después se lee
    de la base —el PDF, la página del QR y la pantalla salen todos de ahí—, así que los
    que ya están repetidos lo seguirían estando. Y rehacerlos a mano borra lo que
    recepción escribió, que es justo lo que no se puede perder.

    No inventa ni quita actividades: solo junta las que son la misma, conservando la fila
    más completa. Lo que puede ser dos cosas de verdad —dos horas distintas el mismo
    día— se deja como está. Ver `itinerario.quitar_duplicadas`.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(itinerario)")}:
        return 0
    import json as _json
    import itinerario as _itin

    cambiados = quitadas_total = 0
    for fila in conn.execute("SELECT conf_no, filas_json FROM itinerario").fetchall():
        try:
            filas = _json.loads(fila["filas_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(filas, list):
            continue
        limpias, quitadas = _itin.quitar_duplicadas(filas)
        if not quitadas:
            continue
        conn.execute("UPDATE itinerario SET filas_json = ? WHERE conf_no = ?",
                     (_json.dumps(limpias, ensure_ascii=False), fila["conf_no"]))
        cambiados += 1
        quitadas_total += quitadas
    if cambiados:
        conn.commit()
        print(f"Itinerarios con filas repetidas juntadas: {cambiados} "
              f"({quitadas_total} filas de más)")
    return cambiados


def _pasar_los_desayunos_a_la_tabla_de_comidas(conn):
    """Los desayunos ya marcados pasan a la tabla que vale para las dos comidas.

    El control del salón empezó siendo solo del desayuno y tenía su propia tabla. Al
    pedirse también para las dos cenas, las dos opciones eran una segunda tabla igual
    —dos esquemas, dos endpoints, dos listas que mantener— o una sola con la comida en la
    clave. Es lo segundo, y esto trae lo que ya estaba.

    HACE FALTA AUNQUE AQUÍ NO HAYA NADA. La base del lodge lleva días con la versión
    anterior: lo que el salón marcó esta mañana está en la tabla vieja, y sin esto se
    quedaría ahí mientras la pantalla enseña la lista en blanco — a media mañana, con el
    comedor abierto.

    No borra la tabla vieja: si hubiera que volver atrás, lo de antes sigue donde estaba.
    """
    tablas = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not {"desayuno_servido", "comida_servida"} <= tablas:
        return 0
    cur = conn.execute(
        """INSERT OR IGNORE INTO comida_servida
                  (fecha, conf_no, comida, servido_en, servido_por)
           SELECT fecha, conf_no, 'DESAYUNO', servido_en, servido_por
             FROM desayuno_servido""")
    if cur.rowcount > 0:
        conn.commit()
        print(f"Desayunos marcados que pasan al control de comidas: {cur.rowcount}")
    return cur.rowcount


def _limpiar_los_nombres_del_rooming(conn):
    """Pasa el rooming YA GUARDADO por la regla de nombres_huesped.

    ARREGLAR EL LECTOR NO ALCANZA. Cuando la nota de Opera se corrige y deja de traer
    rooming, la sincronización no borra el que había —a propósito: una nota a medias no
    debe vaciar un cuarto—. Así que «LISTA DE PASAPORTES EN ATTACHMENTS» o «ADJUNTO EN
    ATTACHMENTS», guardados con la nota vieja, seguían impresos en la hoja días después
    de que recepción había corregido la reserva.

    Quita la fila que no es una persona y deja limpia la que sí («Nombre Apellido DOB
    Passport No» -> «Nombre Apellido»). Si al limpiar quedan dos iguales en la misma
    reserva, se queda una. Corre en cada arranque y no hace nada si no hay nada sucio.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(huesped)")}:
        return 0
    import nombres_huesped as _nh

    quitadas = cambiadas = 0
    vistos = set()
    for f in conn.execute(
            "SELECT id, conf_no, nombre_completo FROM huesped ORDER BY conf_no, id").fetchall():
        limpio = _nh.limpiar(f["nombre_completo"])
        llave = (f["conf_no"], (limpio or "").upper())
        if not limpio or llave in vistos:
            conn.execute("DELETE FROM huesped WHERE id = ?", (f["id"],))
            quitadas += 1
            continue
        vistos.add(llave)
        if limpio != f["nombre_completo"]:
            conn.execute("UPDATE huesped SET nombre_completo = ? WHERE id = ?",
                         (limpio, f["id"]))
            cambiadas += 1
    if quitadas or cambiadas:
        conn.commit()
        print(f"Rooming limpio: {quitadas} filas que no eran un huésped quitadas, "
              f"{cambiadas} nombres corregidos")
    return quitadas + cambiadas


def _externo_es_siempre_de_fuera(conn):
    """«EXTERNO» queda marcado como de fuera en los tres catálogos, aunque la base diga otra cosa.

    LOS VOUCHERS DEPENDEN DE ESTA MARCA: un servicio pide voucher porque su nombre está
    marcado como de fuera (bote no gestionado por el hotel, guía externo, terrestre no
    propio). Ver vouchers.catalogos_externos.

    Y LA SIEMBRA NO LA CORRIGE. Los catálogos se siembran con INSERT OR IGNORE: si en una
    base el EXTERNO ya existía con la marca de fábrica de la tabla —un bote «gestionado
    por el hotel», un guía «no externo»—, porque se creó a mano desde Catálogo o antes de
    que existiera la columna, la siembra lo deja como estaba. Y entonces nada de lo que se
    programa como EXTERNO llega a vouchers, sin ningún aviso. Lo pidió verificar el lodge.

    Solo toca la fila que se llama EXTERNO, que por definición no es del lodge. Los demás
    nombres se marcan desde Catálogo.
    """
    cambiadas = 0
    for sql in ("UPDATE bote SET gestionado_por_hotel = 0, capacidad_max = NULL "
                "WHERE UPPER(nombre) = 'EXTERNO' AND gestionado_por_hotel != 0",
                "UPDATE guia SET es_externo = 1 "
                "WHERE UPPER(nombre) = 'EXTERNO' AND es_externo != 1",
                "UPDATE transporte_terrestre SET propio = 0 "
                "WHERE UPPER(nombre) = 'EXTERNO' AND propio != 0"):
        cambiadas += conn.execute(sql).rowcount or 0
    if cambiadas:
        conn.commit()
        print(f"EXTERNO marcado como de fuera en {cambiadas} catálogo(s)")
    return cambiadas


_COMB_BOLETA_NUEVA = """
CREATE TABLE comb_boleta_nueva (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    area TEXT NOT NULL DEFAULT 'transporte',
    numero INTEGER NOT NULL,
    fecha TEXT NOT NULL,
    solicitado_por TEXT,
    observaciones TEXT,
    creado_por TEXT,
    creado_en TEXT DEFAULT (datetime('now')),
    UNIQUE (area, numero)
)"""


def _combustible_por_area(conn):
    """Lleva las boletas de combustible a una numeración por área.

    Desde 2026-12-30 piden combustible tres áreas —Transporte, Mantenimiento (diésel) y
    Proveeduría (gasolina)— y cada una numera las suyas desde uno. La tabla vieja tenía
    `numero UNIQUE` a secas, y un UNIQUE no se quita con ALTER TABLE: hay que rehacer la
    tabla. Todas las boletas que ya existían son de Transporte, que era la única.

    CON LAS LLAVES FORÁNEAS APAGADAS, y no es un detalle. Los renglones (comb_linea)
    apuntan a la boleta con ON DELETE CASCADE: con las llaves encendidas, el DROP de la
    tabla vieja borra TODOS los renglones de todas las boletas sin decir nada, y las
    boletas quedan vacías. Antes de confirmar se comprueba que cada renglón siga teniendo
    su boleta; si no, no se confirma nada.
    """
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(comb_boleta)")}
    if not columnas:
        return 0
    solo_numero = False
    for idx in conn.execute("PRAGMA index_list(comb_boleta)").fetchall():
        if idx[2]:   # unique
            cols = [r[2] for r in conn.execute(f"PRAGMA index_info('{idx[1]}')")]
            if cols == ["numero"]:
                solo_numero = True
    if "area" in columnas and not solo_numero:
        return 0

    area = "COALESCE(area, 'transporte')" if "area" in columnas else "'transporte'"
    conn.commit()
    # Fuera de toda transacción: dentro de una, SQLite ignora este PRAGMA sin avisar.
    conn.execute("PRAGMA foreign_keys = OFF")
    try:
        conn.execute("BEGIN")
        renglones = conn.execute("SELECT COUNT(*) FROM comb_linea").fetchone()[0]
        conn.execute("DROP TABLE IF EXISTS comb_boleta_nueva")
        conn.execute(_COMB_BOLETA_NUEVA)
        conn.execute(
            f"""INSERT INTO comb_boleta_nueva (id, area, numero, fecha, solicitado_por,
                    observaciones, creado_por, creado_en)
                SELECT id, {area}, numero, fecha, solicitado_por, observaciones,
                       creado_por, creado_en FROM comb_boleta""")
        boletas = conn.execute("SELECT COUNT(*) FROM comb_boleta").fetchone()[0]
        conn.execute("DROP TABLE comb_boleta")
        conn.execute("ALTER TABLE comb_boleta_nueva RENAME TO comb_boleta")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_comb_fecha ON comb_boleta(fecha)")
        huerfanos = conn.execute("PRAGMA foreign_key_check(comb_linea)").fetchall()
        quedan = conn.execute("SELECT COUNT(*) FROM comb_linea").fetchone()[0]
        if huerfanos or quedan != renglones:
            raise RuntimeError(f"{len(huerfanos)} renglón(es) sin boleta, "
                               f"{quedan} de {renglones} renglones")
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.execute("PRAGMA foreign_keys = ON")
    print(f"Boletas de combustible con numeración por área: {boletas} boleta(s) "
          f"de Transporte, {renglones} renglón(es)")
    return boletas


def _sin_tumbar_el_arranque(conn, limpieza):
    """Corre una limpieza de datos sin que pueda impedir que el sistema arranque.

    ESTO YA PASÓ, y por eso está aquí. La unificación de tours chocó contra el UNIQUE de
    las entradas del parque, la excepción subió por init_db() —que corre al arrancar— y
    el hotel se quedó SIN SISTEMA: 502 en todas las pantallas, con la operación del día
    en marcha.

    Ninguna limpieza vale eso. Son mejoras de datos: si una falla, lo correcto es que la
    base quede como estaba, que quede dicho en el registro, y que el sistema levante
    igual. La siguiente versión la vuelve a intentar.
    """
    try:
        limpieza(conn)
    except Exception as e:
        conn.rollback()
        print(f"AVISO: la limpieza «{limpieza.__name__}» no se pudo aplicar y se dejó "
              f"para después ({type(e).__name__}: {e}). El sistema arranca igual y los "
              f"datos quedan como estaban.")


def _parejas_que_se_unifican(conn, del_catalogo):
    """Los pares (código retirado, código bueno, si el retirado era la variante privada).

    Salen de las MISMAS tablas de equivalencias que usa la importación, y son DOS porque
    hay dos formas de que un tour entre al sistema: el código del paquete de Opera
    (`CATALOGO_2027`) y el nombre que el lodge escribe a mano en el itinerario
    (`TOUR_ALIASES`). GTT llegó por la primera; ISLA por la segunda, que nunca fue un
    código de paquete. Mirar solo una dejaba la mitad de los casos sin arreglar.

    Solo cuentan los que llegaron a existir como tour propio en el catálogo: los demás
    siempre fueron alias y nunca tuvieron fila que arreglar.

    Y la VARIANTE PRIVADA se va con su tour. «ISLA PRIVADO» se quedaría en el catálogo
    apuntando a un tour que ya no existe con ese nombre, y en la pantalla seguiría
    leyéndose la palabra que acabamos de retirar.
    """
    import opera_paquetes as op
    import pdf_parser

    equivalencias = {}
    for cod, equivalente, _es, _en in op.CATALOGO_2027:
        if equivalente and equivalente != cod:
            equivalencias[cod] = equivalente
    for cod, equivalente in pdf_parser.TOUR_ALIASES.items():
        if equivalente and equivalente != cod:
            equivalencias.setdefault(cod, equivalente)

    parejas = []
    for cod, equivalente in sorted(equivalencias.items()):
        if cod not in del_catalogo or equivalente not in del_catalogo:
            continue
        parejas.append((cod, equivalente, False))
        for v in conn.execute(
                "SELECT codigo FROM tour_catalogo WHERE tour_base = ? AND codigo != ?",
                (cod, cod)).fetchall():
            if v["codigo"] in del_catalogo:
                parejas.append((v["codigo"], equivalente, True))
    return parejas


def _unificar_tours_de_la_nomenclatura(conn):
    """Lleva los tours ya guardados con un código retirado al tour que de verdad son.

    POR QUÉ HACE FALTA. Arreglar la tabla de equivalencias no arregla lo YA guardado. KSJ
    estuvo un tiempo como tour propio, así que en la base hay salidas con ese código, una
    fila suya en el catálogo y itinerarios escritos con ese nombre. La agenda las muestra
    como un tour aparte del San Josecito de siempre —el mismo huésped en dos filas— y
    nada de eso se arregla solo: la importación solo vuelve a tocar las reservas que
    cambian, y el catálogo nunca se borra.

    Se hace por RENOMBRADO, no por borrado: ninguna salida se pierde, cambia el código al
    que apuntan. Lo único que se elimina es la fila duplicada cuando la misma reserva ya
    tenía el tour bueno el mismo día, que es la única forma de acabar con dos.

    La lista sale de las MISMAS tablas de equivalencias que usa la importación, así que
    un código que se retire mañana se unifica solo al arrancar.
    """
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(tour_catalogo)")}
    if "codigo" not in columnas:
        return

    del_catalogo = {r["codigo"] for r in conn.execute("SELECT codigo FROM tour_catalogo")}
    movidas, quitadas, retirados = 0, 0, []

    for cod, equivalente, privada in _parejas_que_se_unifican(conn, del_catalogo):
        # LA MARCA DE PRIVADO, ANTES DE MOVER NADA. Al retirar «ISLA PRIVADO» sus salidas
        # pasan a SNORKEL, y moverlas a secas convertiría una salida privada en una
        # compartida: un bote y un guía menos, sin un solo error en pantalla.
        if privada:
            conn.execute("UPDATE tour_asignado SET es_privado = 1 WHERE tour_codigo = ?",
                         (cod,))

        # Primero las que chocarían: la reserva ya tiene el tour bueno ese día, así que
        # la del código viejo es la MISMA salida contada dos veces. Se compara TAMBIÉN
        # por es_privado, porque una salida privada y una compartida del mismo tour el
        # mismo día son dos salidas de verdad —dos botes, dos guías, dos entradas— y
        # juntarlas sería el error contrario.
        quitadas += conn.execute(
            """DELETE FROM tour_asignado WHERE tour_codigo = ? AND EXISTS (
                   SELECT 1 FROM tour_asignado b
                   WHERE b.conf_no = tour_asignado.conf_no
                     AND b.fecha = tour_asignado.fecha
                     AND b.tour_codigo = ?
                     AND IFNULL(b.es_privado, 0) = IFNULL(tour_asignado.es_privado, 0))""",
            (cod, equivalente)).rowcount
        movidas += conn.execute(
            "UPDATE tour_asignado SET tour_codigo = ? WHERE tour_codigo = ?",
            (equivalente, cod)).rowcount

        # Las entradas del parque llevan UNIQUE(tour_codigo, fecha, conf_entrada), así
        # que renombrar a secas choca contra una que ya exista para el mismo día: la
        # misma entrada anotada dos veces, una con cada código. Se resuelve ANTES de
        # renombrar, y se conserva la COMPRADA: esa está pagada y su número de
        # confirmación es lo único que no se puede volver a conseguir.
        for vieja in conn.execute(
                """SELECT a.id, a.estado, a.conf_entrada, a.pax_total_grupo, a.fecha,
                          b.id AS id_buena, b.estado AS estado_buena
                   FROM entrada_sinac a JOIN entrada_sinac b
                     ON b.tour_codigo = ? AND b.fecha = a.fecha
                    AND IFNULL(b.conf_entrada,'') = IFNULL(a.conf_entrada,'')
                   WHERE a.tour_codigo = ?""", (equivalente, cod)).fetchall():
            if vieja["estado"] == "COMPRADA" and vieja["estado_buena"] != "COMPRADA":
                conn.execute(
                    """UPDATE entrada_sinac SET estado = 'COMPRADA', conf_entrada = ?,
                           pax_total_grupo = ? WHERE id = ?""",
                    (vieja["conf_entrada"], vieja["pax_total_grupo"], vieja["id_buena"]))
            conn.execute("DELETE FROM entrada_sinac WHERE id = ?", (vieja["id"],))
        conn.execute("UPDATE entrada_sinac SET tour_codigo = ? WHERE tour_codigo = ?",
                     (equivalente, cod))

        # Los tiquetes del SINAC NO tienen clave foránea —se anclan a la fecha a
        # propósito, ver schema.sql— así que nadie los arrastra solo. Un comprobante que
        # se quedara con el código retirado dejaría de emparejar con su entrada sin dar
        # ningún error: el botón del guía saldría vacío en el puesto del parque.
        if {r[1] for r in conn.execute("PRAGMA table_info(tiquete_sinac)")}:
            conn.execute("UPDATE tiquete_sinac SET tour_codigo = ? WHERE tour_codigo = ?",
                         (equivalente, cod))
        # Y si alguna variante privada lo tenía como tour base, se queda apuntando a un
        # código que ya no existe.
        conn.execute("UPDATE tour_catalogo SET tour_base = ? WHERE tour_base = ?",
                     (equivalente, cod))
        # LO QUE EL RETIRADO SABÍA Y EL BUENO NO, dicho en voz alta antes de borrarlo.
        # Su fila del catálogo desaparece con todo lo que llevara configurado —horario,
        # cupo por guía, si pide bote o entrada—, y si el tour bueno tiene otra cosa, la
        # que manda a partir de ahora es la del bueno. No se copia nada: el tour que
        # sobrevive es el que el hotel configuró, y pisarle el horario con el del código
        # retirado cambiaría en silencio todas sus salidas. Pero sí queda escrito, para
        # que no se descubra dentro de un mes mirando una hoja del día rara.
        diferencias = _lo_que_se_queda_atras(conn, cod, equivalente)
        if diferencias:
            print(f"AVISO: al unificar {cod} en {equivalente}, {cod} tenía "
                  f"{diferencias} y {equivalente} no. Manda lo de {equivalente}; "
                  f"se cambia desde la pantalla de Catálogo si hace falta.")
        conn.execute("DELETE FROM tour_catalogo WHERE codigo = ?", (cod,))
        del_catalogo.discard(cod)
        retirados.append(f"{cod}->{equivalente}")

    if not retirados:
        return

    # LA ENTRADA DEL PARQUE SE COMPRA POR CABEZA, y acaba de cambiar cuánta gente va.
    # Al juntar dos códigos en uno, la entrada que sobrevive se queda con el pax que
    # tenía ANTES de recibir las salidas del otro: el 23 de diciembre decía 7 cuando ya
    # eran 15. Eso no da ningún error —se descubre en la taquilla del parque, con el
    # plazo de 15 días encima— así que se recalcula aquí, con la MISMA función que usan
    # la agenda y la importación para que las cuatro vías digan lo mismo.
    import tours_pax
    recalculadas = 0
    for e in conn.execute(
            """SELECT id, tour_codigo, fecha FROM entrada_sinac
               WHERE estado != 'COMPRADA' AND IFNULL(conf_entrada,'') = ''""").fetchall():
        total = tours_pax.pax_sinac_pendiente(conn, e["tour_codigo"], e["fecha"])
        recalculadas += conn.execute(
            "UPDATE entrada_sinac SET pax_total_grupo = ? WHERE id = ? "
            "AND IFNULL(pax_total_grupo, -1) != ?",
            (total, e["id"], total)).rowcount

    # El itinerario del huésped se guarda escrito. El que nadie editó a mano se borra
    # para que se vuelva a generar con el nombre bueno; el editado NO se toca, que ahí
    # hay texto de una persona.
    rehacer = conn.execute(
        "DELETE FROM itinerario WHERE IFNULL(editado, 0) = 0").rowcount
    conn.commit()
    print(f"Tours unificados ({', '.join(retirados)}): {movidas} salidas movidas, "
          f"{quitadas} duplicadas quitadas, {recalculadas} entradas del SINAC "
          f"recalculadas, {rehacer} itinerarios a rehacer.")


def _lo_que_se_queda_atras(conn, retirado, bueno):
    """Qué traía configurado el tour que se retira y el que se queda no tiene.

    Existe para que una unificación no borre un dato sin que nadie se entere. El caso
    real: GTT llevaba horario 15:00–17:00 y Claro del Bosque va SIN hora fija a
    propósito —la coordina recepción— así que al unificarlos ese horario desaparece. Es
    lo correcto, pero tiene que quedar dicho.
    """
    campos = [("horario_inicio", "horario"), ("horario_fin", None),
              ("max_pax_guia", "cupo por guía"),
              ("requiere_entrada_sinac", "entrada del SINAC"),
              ("requiere_bote", "bote")]
    columnas = {r[1] for r in conn.execute("PRAGMA table_info(tour_catalogo)")}
    a = conn.execute("SELECT * FROM tour_catalogo WHERE codigo = ?", (retirado,)).fetchone()
    b = conn.execute("SELECT * FROM tour_catalogo WHERE codigo = ?", (bueno,)).fetchone()
    if not a or not b:
        return ""
    a, b = dict(a), dict(b)
    dichas = []
    for col, etiqueta in campos:
        if col not in columnas or not etiqueta:
            continue
        if a.get(col) and a.get(col) != b.get(col):
            dichas.append(f"{etiqueta} {a[col]}"
                          + (f" (y {bueno}, {b[col]})" if b.get(col) else ""))
    return ", ".join(dichas)


def _limpiar_grupos_sueltos(conn):
    """Grupos de una sola habitación, que no son grupos.

    Los creaba la importación al leer 'Viene con rsv 594008465': le ponía el grupo a la
    reserva que TRAÍA la nota y no a la nombrada, así que quedaba un grupo de uno solo
    que ninguna pantalla mostraba —piden dos habitaciones o más—. Ahora esos vínculos se
    proponen y los confirma recepción, así que estos restos solo estorban.

    Se tocan únicamente los que nadie confirmó: si recepción ya dijo que sí, se respeta
    aunque haya quedado con una sola habitación (la otra pudo cancelarse).
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(grupo)")}:
        return 0
    sueltos = [r[0] for r in conn.execute(
        """SELECT g.id FROM grupo g
           WHERE g.confirmado_por_recepcion = 0
             AND (SELECT COUNT(*) FROM reserva r WHERE r.grupo_id = g.id) < 2""")]
    import grupos
    for gid in sueltos:
        # Soltando antes TODO lo que lo nombra, no solo las reservas: con una sugerencia
        # que le apuntara, el borrado fallaba por la clave foránea. Ver grupos.borrar_grupo.
        grupos.borrar_grupo(conn, gid)
    if sueltos:
        conn.commit()
        print(f"Grupos de una sola habitación eliminados: {len(sueltos)}")
    return len(sueltos)


def _arreglar_entradas_sinac(conn):
    """Quita las entradas del SINAC duplicadas y evita que vuelvan a aparecer.

    La tabla declaraba UNIQUE(tour_codigo, fecha, conf_entrada), pero en SQLite dos
    valores NULL NO se consideran iguales. Y justamente las entradas pendientes de
    comprar son las que no tienen número de confirmación: cada vez que se reimportaba
    el reporte de llegadas se insertaba otra copia de cada una.

    Se corrige en dos pasos:
      1. Se juntan las que ya están duplicadas, conservando la comprada si hay alguna
         —una entrada ya pagada no se puede perder— y el pax más alto registrado.
      2. Se crea un índice único que trata la ausencia de número como un valor más,
         así la base misma impide que vuelva a pasar.

    El índice se crea aquí y no en el esquema a propósito: en una base que ya tiene
    duplicados, crearlo antes de limpiarlos falla y el sistema no arrancaría.
    """
    existentes = {r[1] for r in conn.execute("PRAGMA table_info(entrada_sinac)")}
    if not existentes:
        return 0

    grupos_dup = conn.execute(
        """SELECT tour_codigo, fecha, IFNULL(conf_entrada,'') AS conf, COUNT(*) AS n
           FROM entrada_sinac
           GROUP BY tour_codigo, fecha, IFNULL(conf_entrada,'')
           HAVING n > 1""").fetchall()

    borradas = 0
    for g in grupos_dup:
        filas = conn.execute(
            """SELECT id, estado, pax_total_grupo, nota FROM entrada_sinac
               WHERE tour_codigo = ? AND fecha = ? AND IFNULL(conf_entrada,'') = ?
               ORDER BY id""", (g["tour_codigo"], g["fecha"], g["conf"])).fetchall()
        # Se conserva la comprada si existe; si no, la más antigua (su id es la que
        # referencian los avisos y el botón de marcar).
        compradas = [f for f in filas if f["estado"] == "COMPRADA"]
        queda = (compradas or filas)[0]
        pax = max((f["pax_total_grupo"] or 0) for f in filas)
        nota = next((f["nota"] for f in filas if f["nota"]), None)
        conn.execute("UPDATE entrada_sinac SET pax_total_grupo = ?, nota = ? WHERE id = ?",
                     (pax, nota, queda["id"]))
        for f in filas:
            if f["id"] != queda["id"]:
                conn.execute("DELETE FROM entrada_sinac WHERE id = ?", (f["id"],))
                borradas += 1

    conn.execute(
        """CREATE UNIQUE INDEX IF NOT EXISTS idx_entrada_sinac_unica
           ON entrada_sinac (tour_codigo, fecha, IFNULL(conf_entrada, ''))""")

    # Y las que quedaron sin dueño se limpian aquí también, no solo al importar un PDF:
    # las que ya están en la base tienen que desaparecer al arrancar, sin obligar a
    # nadie a volver a subir el reporte para que la pantalla se vea bien.
    import sinac
    sin_duenio, anotadas = sinac.limpiar_huerfanas(conn)

    conn.commit()
    if borradas:
        print(f"Entradas SINAC duplicadas unificadas: se quitaron {borradas}")
    if sin_duenio or anotadas:
        print(f"Entradas SINAC sin reservas: {sin_duenio} borradas, {anotadas} anotadas")
    return borradas


def _materializar_permisos(conn):
    """Escribe en cada usuario los permisos que hoy le da su rol.

    El rol deja de otorgar permisos y pasa a ser solo una etiqueta: manda lo que está
    en la rejilla de cada usuario. Para que nadie pierda ni gane acceso el día del
    cambio, aquí se copia tal cual lo que su rol le daba hasta ahora.

    Es idempotente: solo toca a quien no tenga rejilla propia. Si mañana se crea un
    usuario a mano en la base sin permisos, este paso le pone los de su rol.
    """
    import json as _json
    try:
        import auth
    except ImportError:
        return 0
    filas = conn.execute(
        "SELECT id, rol FROM usuario WHERE permisos_json IS NULL OR permisos_json = ''"
    ).fetchall()
    if not filas:
        return 0
    for f in filas:
        permisos = auth.POR_ROL.get(f["rol"]) or auth.POR_ROL["staff"]
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(permisos, ensure_ascii=False), f["id"]))
    conn.commit()
    print(f"Permisos materializados desde el rol en {len(filas)} usuario(s)")
    return len(filas)


def _meta(conn, clave, valor=None):
    """Lee o escribe un dato que el propio sistema necesita recordar entre arranques."""
    if valor is None:
        fila = conn.execute("SELECT valor FROM sistema_meta WHERE clave = ?",
                            (clave,)).fetchone()
        return dict(fila)["valor"] if fila else None
    conn.execute(
        "INSERT INTO sistema_meta (clave, valor) VALUES (?,?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor", (clave, valor))
    conn.commit()
    return valor


def _sembrar_lugares_de_cena(conn):
    """Pone UNA VEZ el primer lugar de cena privada: Bar el Bosque, que es donde se
    monta casi siempre (ver restaurantes.py). Los demás los agrega el lodge en Catálogo:
    aquí no se inventan nombres de sitios que no se conocen.

    Con marca, como las unidades de combustible: si alguien lo borra o lo renombra, el
    siguiente arranque no lo vuelve a poner."""
    if not {r[1] for r in conn.execute("PRAGMA table_info(cena_lugar)")}:
        return 0
    if _meta(conn, "cena_lugares_sembrados"):
        return 0
    n = conn.execute("INSERT OR IGNORE INTO cena_lugar (nombre) VALUES ('Bar el Bosque')").rowcount
    _meta(conn, "cena_lugares_sembrados", "1")
    conn.commit()
    return n


def _sembrar_casa_shebo(conn):
    """Pone UNA VEZ «Casa Shebo» en los lugares de cena privada y en los del Wellness
    Program. Lo nombró el lodge (2027-01-01) como el sitio que comparten el spa, el
    wellness y algunas cenas: el bloqueo entre ellos compara los lugares por nombre (ver
    lugar_compartido.py), así que el nombre tiene que estar escrito igual en las dos
    listas y en el del spa.

    Se compara sin mayúsculas: si alguien ya lo había escrito como «casa shebo», no se
    agrega otro. Con marca, para no volver a ponerlo si el lodge lo borra."""
    tablas = [t for t in ("cena_lugar", "wellness_lugar")
              if {r[1] for r in conn.execute(f"PRAGMA table_info({t})")}]
    if not tablas or _meta(conn, "casa_shebo_sembrada"):
        return 0
    n = 0
    for t in tablas:
        ya = {" ".join(r[0].split()).casefold() for r in conn.execute(f"SELECT nombre FROM {t}")}
        if "casa shebo" not in ya:
            n += conn.execute(f"INSERT INTO {t} (nombre) VALUES ('Casa Shebo')").rowcount
    _meta(conn, "casa_shebo_sembrada", "1")
    conn.commit()
    return n


def _sembrar_unidades_de_combustible(conn):
    """Llena una sola vez el catálogo de a qué se le da combustible (comb_unidad).

    Las dos plantas que nombró el lodge (2026-12-30): la del Lodge, que es la del tanque
    del indicador de Utilities, y la de Claro Bosque, que tiene la suya y por eso no
    cuenta en esa cuenta. Y los vehículos y equipos que ya aparezcan en salidas
    registradas, para que no se pierdan del selector.

    NO SE COPIA 'transporte_terrestre': no es una lista de vehículos sino de quién hace
    el trecho de tierra de Drake («JONATHAN», «EXTERNO»).

    UNA SOLA VEZ, con marca: si alguien borra o renombra una planta en el Catálogo, el
    siguiente arranque no la vuelve a poner.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(comb_unidad)")}:
        return 0
    if _meta(conn, "comb_unidades_sembradas"):
        return 0
    filas = [("planta", "Planta eléctrica Lodge", 1),
             ("planta", "Planta eléctrica Claro Bosque", 0)]
    for destino in ("vehiculos", "otros"):
        filas += [(destino, r[0], 0) for r in conn.execute(
            "SELECT DISTINCT unidad FROM comb_mov WHERE tipo = 'salida' AND destino = ? "
            "AND unidad IS NOT NULL AND TRIM(unidad) != ''", (destino,))]
    n = 0
    for destino, nombre, ind in filas:
        n += conn.execute("INSERT OR IGNORE INTO comb_unidad (destino, nombre, en_indicador) "
                          "VALUES (?, ?, ?)", (destino, nombre, ind)).rowcount
    _meta(conn, "comb_unidades_sembradas", "1")
    conn.commit()
    return n


def _pantallas_nuevas_a_las_rejillas(conn):
    """Le agrega a cada usuario las pantallas NUEVAS del sistema, al nivel de su rol.

    EL PROBLEMA QUE RESUELVE, que pasó de verdad: al agregar la pantalla del Spa, el
    sistema se desplegó bien pero el botón no le aparecía a nadie y las rutas del spa
    respondían 403. La razón es que _materializar_permisos solo le pone la rejilla a
    quien NO la tiene, y en una instalación que lleva meses corriendo todos la tienen.
    La pantalla nueva quedaba fuera de la rejilla de todos, y una pantalla que no está
    en la rejilla es una pantalla que no existe.

    Se veía como "el despliegue no funcionó", que es lo peor: manda a buscar el problema
    donde no está.

    POR QUÉ HACE FALTA RECORDAR QUÉ PANTALLAS HABÍA. Sin eso, "está en el sistema y no
    en la rejilla" es ambiguo: puede ser una pantalla nueva, o una que alguien le quitó
    a ese usuario a propósito. Devolverle un acceso que se le quitó es peor que no
    agregarle uno nuevo. Con la lista guardada, solo se agregan las que de verdad son
    nuevas desde el último arranque.

    Se respeta el rol: solo se agrega lo que POR_ROL le daría. Así el staff de campo no
    recibe pantallas que su rol nunca le dio.
    """
    import json as _json
    try:
        import auth
    except ImportError:
        return 0
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0

    actuales = [k for k, _ in auth.PANTALLAS]
    guardadas = _meta(conn, "pantallas_conocidas")
    if guardadas:
        try:
            conocidas = _json.loads(guardadas)
        except ValueError:
            conocidas = []
        nuevas = [p for p in actuales if p not in conocidas]
    else:
        # Primera vez con este mecanismo: no hay lista anterior, así que se completa lo
        # que le falte a cada rejilla según el rol. Es el caso de la instalación que ya
        # está corriendo, y es lo que hace aparecer la pantalla del Spa.
        nuevas = actuales

    if not nuevas:
        return 0

    tocados = 0
    for u in conn.execute(
            "SELECT id, rol, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        del_rol = auth.POR_ROL.get(u["rol"]) or {}
        agregadas = []
        for p in nuevas:
            # Nunca se toca lo que ya está: ni para dar más ni para quitar.
            if p not in rejilla and p in del_rol:
                rejilla[p] = del_rol[p]
                agregadas.append(p)
        if agregadas:
            conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                         (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
            tocados += 1

    if tocados:
        conn.commit()
        print(f"Pantallas nuevas agregadas a la rejilla de {tocados} usuario(s): "
              f"{', '.join(nuevas)}")
    _meta(conn, "pantallas_conocidas", _json.dumps(actuales))
    return tocados


def _controles_fin_para_quien_administra(conn):
    """Enciende «Controles diarios financieros» a quien administra, una sola vez.

    Lo mismo que Proveeduría (ver la función de abajo): la pantalla tiene números del
    negocio y no puede salirle de golpe a todos, pero quien administra tiene que poder
    abrirla para asignarle a cada gerente su departamento. Corre una vez, con su marca
    en sistema_meta, para que quitársela a alguien no se deshaga en el siguiente arranque.
    """
    import json as _json
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0
    if _meta(conn, "controles_fin_repartida"):
        return 0
    tocados = []
    for u in conn.execute(
            "SELECT id, username, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        if rejilla.get("usuarios") != "escribir" or "controles_fin" in rejilla:
            continue
        rejilla["controles_fin"] = "escribir"
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
        tocados.append(dict(u)["username"])
    _meta(conn, "controles_fin_repartida", "1")
    if tocados:
        conn.commit()
        print("Controles diarios financieros encendidos para quien administra: " + ", ".join(tocados))
    return len(tocados)


def _combustible_para_quien_administra(conn):
    """Le da «Control de combustible» en modificar a quien administra, una sola vez.

    Owner, 2026-12-30: «por ahora en modificar a administración, y después se les otorga
    en ver o modificar a los demás según corresponda». El permiso está fuera de POR_ROL a
    propósito (auth.NO_AUTOMATICAS), así que sin esto no lo tendría nadie.

    «ADMINISTRACIÓN» ES QUIEN ADMINISTRA USUARIOS, la misma definición que Proveeduría y
    Controles financieros (ver _proveeduria_para_quien_administra): no depende de cómo se
    llame el rol en cada instalación.

    CORRE UNA SOLA VEZ, con su marca en sistema_meta: quitárselo después a alguien no se
    deshace en el siguiente arranque. Y no pisa lo ya decidido: quien lo tiene en «ver»
    se queda en «ver».
    """
    import json as _json
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0
    if _meta(conn, "combustible_repartido"):
        return 0
    tocados = []
    for u in conn.execute(
            "SELECT id, username, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        if rejilla.get("usuarios") != "escribir" or "combustible" in rejilla:
            continue
        rejilla["combustible"] = "escribir"
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
        tocados.append(dict(u)["username"])
    _meta(conn, "combustible_repartido", "1")
    if tocados:
        conn.commit()
        print("Control de combustible (modificar) para quien administra: " + ", ".join(tocados))
    return len(tocados)


def _controles_fin_sin_260_ni_270(conn):
    """Borra, una sola vez, las marcas del Club Madresal (260) y el Área Recreativa (270).

    Owner, 2026-12-18. Los dos están apagados para Corcovado en FinPlan y desde ese día el
    servicio ya no los manda, así que en «Asignar departamentos» no se ven; pero a quien
    los tenía marcados le quedaron guardados. Corre una vez, con su marca en sistema_meta:
    si algún día se prenden para el lodge y alguien los vuelve a marcar, no se le borran
    en el siguiente arranque.
    """
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0
    if not {r[1] for r in conn.execute("PRAGMA table_info(controles_fin_area)")}:
        return 0
    if _meta(conn, "controles_fin_sin_260_270"):
        return 0
    n = conn.execute("DELETE FROM controles_fin_area WHERE dept IN ('260', '270')").rowcount
    _meta(conn, "controles_fin_sin_260_270", "1")
    if n:
        print(f"Controles diarios financieros: {n} marca(s) de 260/270 borradas")
    return n


def _proveeduria_para_quien_administra(conn):
    """Le enciende Proveeduría a quien administra el sistema, y a nadie más.

    LO PIDIÓ EL LODGE: «haz que el botón solo me aparezca a mí como admin y luego otorgo
    permisos al resto». La pantalla se está construyendo, así que no puede salirle de
    golpe a los catorce usuarios; pero tampoco tiene sentido que haya que ir a Usuarios a
    dárselo a uno mismo antes de poder abrirla por primera vez.

    QUIÉN ES «ADMIN» NO SE ADIVINA POR EL ROL. Se mira quién puede administrar usuarios,
    que es la definición que ya usa el resto del sistema —ver `_sin_dejar_sin_
    administrador`— y la única que no depende de cómo se llame el rol en cada instalación.
    Medido en la base del lodge: de los tres usuarios, dos tienen 'usuarios: escribir' y
    el staff de campo no.

    POR QUÉ NO BASTABA CON PONERLA EN POR_ROL. Los tres usuarios de la base YA tienen su
    rejilla de permisos guardada, y entonces POR_ROL no se mira: `_pantallas_nuevas_a_las_
    rejillas` solo reparte lo que el rol daría, y Proveeduría está fuera de POR_ROL a
    propósito (ver auth.NO_AUTOMATICAS). Sin esto, el botón no le aparecería a nadie.

    CORRE UNA SOLA VEZ, y por eso lleva su marca en sistema_meta. Sin ella, el día que
    alguien le QUITE Proveeduría a un administrador, el siguiente arranque se la
    devolvería — que es exactamente el fallo que `pantallas_conocidas` existe para evitar
    en la función de al lado.
    """
    import json as _json
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0
    if _meta(conn, "proveeduria_repartida"):
        return 0

    tocados = []
    for u in conn.execute(
            "SELECT id, username, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        # Solo quien administra, y solo si no lo tiene ya decidido de alguna forma.
        if rejilla.get("usuarios") != "escribir" or "proveeduria" in rejilla:
            continue
        rejilla["proveeduria"] = "escribir"
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
        tocados.append(dict(u)["username"])

    _meta(conn, "proveeduria_repartida", "1")
    if tocados:
        conn.commit()
        print("Proveeduría encendida para quien administra: " + ", ".join(tocados))
    return len(tocados)


def _los_dos_filtros_a_quien_ya_recibia(conn):
    """Le da los dos permisos de la trazabilidad a quien hoy ya puede recibir.

    POR QUÉ HACE FALTA. Hasta ahora, recibir una orden pedía 'proveeduria: escribir' y
    nada más. Al separar los dos filtros —Hacienda y bodega—, quien venía recibiendo se
    quedaría sin poder hacerlo de un día para otro, y la mercadería se quedaría en el
    muelle hasta que alguien se diera cuenta de que hay que ir a Usuarios.

    ASÍ QUE EL DÍA DEL CAMBIO NO CAMBIA NADA: quien podía recibir sigue pudiendo, y el
    lodge reparte desde la pantalla de Usuarios quitándole a quien no le toque. Es más
    seguro en ese orden —primero que funcione, después que se restrinja— que al revés:
    un permiso que falta se nota cuando hay un camión esperando.

    CORRE UNA SOLA VEZ, con su marca en sistema_meta: sin ella, el día que alguien le
    quite 'pv_bodega' a una persona, el siguiente arranque se lo devolvería.
    """
    import json as _json
    if not {r[1] for r in conn.execute("PRAGMA table_info(sistema_meta)")}:
        return 0
    if _meta(conn, "filtros_de_compra_repartidos"):
        return 0

    tocados = []
    for u in conn.execute(
            "SELECT id, username, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        # Solo a quien YA podía recibir, y solo si no está ya decidido de alguna forma.
        if rejilla.get("proveeduria") != "escribir":
            continue
        nuevos = [p for p in ("pv_hacienda", "pv_bodega") if p not in rejilla]
        if not nuevos:
            continue
        for p in nuevos:
            rejilla[p] = "escribir"
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
        tocados.append(dict(u)["username"])

    _meta(conn, "filtros_de_compra_repartidos", "1")
    if tocados:
        conn.commit()
        print("Filtros de compra (Hacienda y bodega) para: " + ", ".join(tocados))
    return len(tocados)


def _el_guia_no_reparte_la_operacion(conn):
    """Le baja 'agenda' de escribir a VER a los guías. Lo pidió el lodge.

    QUÉ CAMBIA EN LA PANTALLA: el guía sigue abriendo la Agenda entera —el resumen por
    tour, la tabla, las horas, el botón de pasaportes— pero el selector de guía, el de
    grupo, la fecha del tour y el pax salen como texto. Quién lleva cada tour y cómo se
    reparten los grupos lo decide recepción.

    ESTE PASO QUITA UN PERMISO, que es lo contrario de lo que suelen hacer estos
    arreglos, así que la condición es estrecha a propósito: solo se toca a quien tenga
    'agenda' en escribir Y NO tenga ninguna de las pantallas de oficina —Reservas,
    Usuarios, Importar PDF—. Eso es un guía y nadie más: recepción y gerencia las llevan
    todas, y quien atiende el spa o housekeeping no tiene 'agenda'.

    Corre UNA SOLA VEZ: si mañana el lodge decide que un guía sí reparta, se lo da desde
    la pantalla de Usuarios y el siguiente arranque no se lo deshace.
    """
    import json as _json
    if _meta(conn, "el_guia_no_reparte"):
        return 0
    try:
        import auth
    except ImportError:
        return 0

    fila = conn.execute(
        "SELECT permisos_json FROM perfil_permisos WHERE nombre = 'Guías'").fetchone()
    if fila:
        try:
            rejilla = _json.loads(dict(fila)["permisos_json"])
        except ValueError:
            rejilla = None
        if isinstance(rejilla, dict) and rejilla.get("agenda") == "escribir":
            rejilla["agenda"] = "ver"
            conn.execute(
                "UPDATE perfil_permisos SET permisos_json = ? WHERE nombre = 'Guías'",
                (_json.dumps(rejilla, ensure_ascii=False),))
            print("Perfil «Guías»: la Agenda pasa a solo lectura")

    DE_OFICINA = ("reservas", "usuarios", "importar")
    tocados = 0
    for u in conn.execute(
            "SELECT id, username, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        if rejilla.get("agenda") != "escribir":
            continue
        if any(rejilla.get(p) for p in DE_OFICINA):
            continue              # recepción o gerencia: no se toca
        rejilla["agenda"] = "ver"
        conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                     (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
        tocados += 1

    conn.commit()
    _meta(conn, "el_guia_no_reparte", "1")
    if tocados:
        print(f"Agenda en solo lectura para {tocados} guía(s): el reparto de guías y "
              f"grupos queda en recepción")
    return tocados


def _purgar_sesiones(conn):
    """Quita las sesiones vencidas al arrancar. No hace nada si nadie encendió el
    vencimiento (HOTEL_SESION_HORAS), que es el caso por omisión."""
    try:
        import auth
    except ImportError:
        return 0
    if not {r[1] for r in conn.execute("PRAGMA table_info(sesion)")}:
        return 0          # la tabla aún no existe
    return auth.purgar_sesiones_vencidas(conn)


def _tiquetes_del_sinac_a_los_guias(conn):
    """Le da 'sinac' en VER a los guías, para que puedan abrir el tiquete de la entrada.

    POR QUÉ HACE FALTA UN PASO APARTE, y no basta con cambiar auth.PERFILES:

      · _sembrar_perfiles usa INSERT OR IGNORE, así que el perfil «Guías» que ya está en
        la base se queda como estaba por mucho que cambie el del código;
      · _pantallas_nuevas_a_las_rejillas solo agrega pantallas NUEVAS, y 'sinac' lleva
        aquí desde el principio — para ese paso no hay nada que agregar.

    Sin esto, el botón de tiquetes se despliega, recepción sube los comprobantes, y el
    guía no ve nada: ni el botón ni la pantalla. Es exactamente el fallo que ya pasó con
    la pantalla del Spa, y que se ve como «el despliegue no funcionó».

    A QUIÉN TOCA: a quien tenga 'agenda' y NO tenga 'sinac'. Eso son los guías y solo
    ellos — recepción, gerencia y «Solo lectura» ya traen 'sinac'. Y solo AGREGA, nunca
    sube un 'ver' a 'escribir' ni quita nada: comprar entradas sigue siendo de recepción.

    Se anota para que corra una sola vez: si mañana alguien le quita 'sinac' a un guía a
    propósito, este paso no se lo devuelve en el siguiente arranque.
    """
    import json as _json
    if _meta(conn, "sinac_ver_a_los_guias"):
        return 0
    try:
        import auth
    except ImportError:
        return 0

    # EL PERFIL GUARDADO, que es lo que se usa al crear un guía nuevo. Se le completa
    # TODO lo que el perfil del código tiene y el guardado no, no solo 'sinac'.
    #
    # Medido sobre la base del lodge: el perfil guardado era
    # {agenda, transporte, resumen} — se quedó como estaba el día que se creó. Le
    # faltaba 'pasaportes', que se le agregó al perfil del código al poner las fotos de
    # pasaporte, y por INSERT OR IGNORE nunca llegó a la base. O sea que un guía creado
    # hoy desde el perfil «Guías» no habría podido abrir ni un pasaporte, y eso se habría
    # visto como «la función de pasaportes no sirve».
    #
    # Solo se AGREGA lo que falta: nunca se pisa un nivel que el hotel haya cambiado a
    # mano, ni se quita nada que le hayan añadido.
    fila = conn.execute(
        "SELECT permisos_json FROM perfil_permisos WHERE nombre = 'Guías'").fetchone()
    if fila:
        try:
            rejilla = _json.loads(dict(fila)["permisos_json"])
        except ValueError:
            rejilla = None
        if isinstance(rejilla, dict):
            faltaban = [p for p, nivel in auth.PERFILES["Guías"].items()
                        if p not in rejilla]
            for p in faltaban:
                rejilla[p] = auth.PERFILES["Guías"][p]
            if faltaban:
                conn.execute(
                    "UPDATE perfil_permisos SET permisos_json = ? WHERE nombre = 'Guías'",
                    (_json.dumps(rejilla, ensure_ascii=False),))
                print(f"Perfil «Guías» completado con: {', '.join(faltaban)}")

    tocados = 0
    for u in conn.execute(
            "SELECT id, permisos_json FROM usuario "
            "WHERE permisos_json IS NOT NULL AND permisos_json != ''").fetchall():
        try:
            rejilla = _json.loads(dict(u)["permisos_json"])
        except ValueError:
            continue
        if not isinstance(rejilla, dict):
            continue
        if rejilla.get("agenda") and not rejilla.get("sinac"):
            rejilla["sinac"] = "ver"
            conn.execute("UPDATE usuario SET permisos_json = ? WHERE id = ?",
                         (_json.dumps(rejilla, ensure_ascii=False), u["id"]))
            tocados += 1

    conn.commit()
    _meta(conn, "sinac_ver_a_los_guias", "1")
    if tocados:
        print(f"Entradas SINAC en 'ver' para {tocados} guía(s), para que puedan abrir "
              f"el tiquete en el puesto del parque")
    return tocados


def _sembrar_perfiles(conn):
    """Deja los perfiles sugeridos como punto de partida, sin pisar los del hotel."""
    import json as _json
    try:
        import auth
    except ImportError:
        return
    for nombre, permisos in auth.PERFILES.items():
        conn.execute(
            "INSERT OR IGNORE INTO perfil_permisos (nombre, permisos_json) VALUES (?,?)",
            (nombre, _json.dumps(permisos, ensure_ascii=False)))
    conn.commit()


# Dónde quedó guardado el nombre del restaurante. Son los tres lugares donde el
# sistema lo escribe como texto, no como referencia a un catálogo.
CAMPOS_CON_RESTAURANTE = [
    ("restaurante_cambio", "restaurante"),      # cambios manuales de una fecha
    ("restaurante_historico", "cena"),          # histórico congelado de la rotación
    ("restaurante_historico", "almuerzo"),
    ("reserva", "forzar_restaurante"),          # restaurante fijo de toda la estadía
]


# Tours que el catálogo instalado tiene como «lleva bote» y que el lodge corrigió: van
# por tierra. La corrección se aplica UNA SOLA VEZ y queda anotada, porque el catálogo es
# editable desde la pantalla: si corriera en cada arranque, el día que alguien marcara
# uno como de bote a propósito el sistema se lo desharía solo al reiniciar.
TOURS_QUE_VAN_POR_TIERRA = ["PNC", "PNC PRIVADO"]
_MARCA_TIERRA = "tours_por_tierra_v1"

# Y al revés: los que entraron sin bote y sí lo llevan. Mismo trato —una vez y anotado—
# por el mismo motivo: el catálogo se edita desde la pantalla y nadie quiere que el
# sistema le deshaga un cambio al reiniciar.
TOURS_QUE_VAN_EN_BOTE = ["SAN JOSECITO"]
_MARCA_BOTE = "tours_en_bote_v1"


def _corregir_tours_por_tierra(conn):
    """Les quita el bote a los tours terrestres, una sola vez.

    POR QUÉ IMPORTA: con el bote puesto, PNC salía en Transporte pidiendo bote, capitán y
    ayudante —137 salidas, el tour más común del lodge— y contaba como «sin bote» todos
    los días. Un aviso que sale siempre se deja de mirar, y el día que falta un bote de
    verdad se pierde entre los que nunca lo necesitaron.
    """
    if _meta(conn, _MARCA_TIERRA):
        return 0
    marcadores = ",".join("?" for _ in TOURS_QUE_VAN_POR_TIERRA)
    cur = conn.execute(
        f"UPDATE tour_catalogo SET requiere_bote = 0 "
        f"WHERE codigo IN ({marcadores}) AND requiere_bote = 1",
        TOURS_QUE_VAN_POR_TIERRA)
    cambiados = cur.rowcount or 0
    conn.commit()
    _meta(conn, _MARCA_TIERRA, "hecho")
    if cambiados:
        print(f"Catálogo corregido: {cambiados} tour(s) pasan a ir por tierra "
              f"({', '.join(TOURS_QUE_VAN_POR_TIERRA)}).")
    return cambiados


def _corregir_tours_en_bote(conn):
    """Le pone el bote al kayak de San Josecito, una sola vez.

    POR QUÉ ESTABA MAL: San Josecito entró al catálogo con la nomenclatura 2027 (KSJ,
    «Kayak a San Josecito»), y ese comunicado da el nombre y la modalidad, no la
    operación. Se dejó sin bote para no inventar nada. Pero a San Josecito se va por mar,
    así que sin la marca el tour no aparecía en Transporte: no había dónde asignarle
    bote, capitán ni ayudante, y nadie lo echaba de menos porque un tour que no sale en
    la pantalla no deja hueco donde mirar.

    Una sola vez y anotado: el catálogo se edita desde la pantalla y un cambio hecho a
    mano no se deshace al reiniciar.
    """
    if _meta(conn, _MARCA_BOTE):
        return 0
    marcadores = ",".join("?" for _ in TOURS_QUE_VAN_EN_BOTE)
    cur = conn.execute(
        f"UPDATE tour_catalogo SET requiere_bote = 1 "
        f"WHERE codigo IN ({marcadores}) AND requiere_bote = 0",
        TOURS_QUE_VAN_EN_BOTE)
    cambiados = cur.rowcount or 0
    conn.commit()
    _meta(conn, _MARCA_BOTE, "hecho")
    if cambiados:
        print(f"Catálogo corregido: {cambiados} tour(s) pasan a ir en bote "
              f"({', '.join(TOURS_QUE_VAN_EN_BOTE)}).")
    return cambiados


def _limpiar_lo_que_dejo_una_reserva_caida(conn):
    """Lo que quedó colgando de las reservas que ya no existen.

    Dos cosas, las dos reportadas con la reserva 598425862 —un huésped que salió antes y
    desapareció de Opera—:

    1. EL AVISO QUE NO SE PUEDE CUMPLIR. Decía «Revisar tours y entradas asociadas»
       cuando los tours ya se habían quitado solos, y como no hay forma de cerrar un
       aviso a mano se quedaba en pantalla para siempre. Se retiran los que ya no
       nombran nada que exista; los que sí tienen algo pendiente se quedan.

    2. LA CITA DEL SPA. La agenda del spa no mira el estado de la reserva, así que la
       terapeuta seguía con la hora apartada para alguien que ya no está.

    Las dos se corrigen desde ahora en el cargador; esto arregla lo que ya estaba.
    """
    import re
    import loader as _loader

    cur = conn.cursor()
    citas = cur.execute(
        """UPDATE spa_cita SET estado = 'CANCELADA',
                               cancelada_motivo = 'la reserva ya no está en el sistema'
           WHERE estado IN ('SOLICITADA', 'CONFIRMADA')
             AND conf_no IN (SELECT conf_no FROM reserva WHERE res_status = 'CANCELADA')"""
    ).rowcount or 0

    cerrados = 0
    for a in cur.execute(
            "SELECT id, mensaje, referencia_texto FROM alerta "
            "WHERE tipo = 'RESERVA_CANCELADA' AND resuelto = 0").fetchall():
        conf = a["referencia_texto"]
        if not conf:
            m = re.search(r"conf (\w+)\)", a["mensaje"] or "")
            conf = m.group(1) if m else None
        if not conf:
            continue
        if _loader.lo_que_queda_de_la_reserva(cur, conf):
            continue          # algo quedó de verdad: el aviso se gana su sitio
        cur.execute("UPDATE alerta SET resuelto = 1 WHERE id = ?", (a["id"],))
        cerrados += 1

    if citas or cerrados:
        conn.commit()
        print(f"Reservas caídas: {cerrados} aviso(s) sin nada que revisar retirados, "
              f"{citas} cita(s) de spa canceladas.")
    return cerrados


def _normalizar_horas_del_catalogo(conn):
    """Deja las horas del catálogo escritas en «HH:MM».

    El horario se escribe en una caja de texto libre y se guardaba tal cual. Una
    cabalgata de la tarde anotada «2:00 pm» se leía como las dos de la madrugada: la
    línea del día la dibujaba fuera de la jornada, tapada por otra salida, y el detector
    de choques —que no podía leerla— avisaba de un conflicto que no existía. Desde la
    corrección la hora se normaliza al guardarla; esto arregla lo que ya está guardado.

    NO LLEVA MARCA de hecho, a propósito: cuesta 26 filas y es idempotente —solo escribe
    las que cambian—, así que vale como red por si alguna vez entra una hora por otra
    vía. Lo que no se entiende se deja como está y se dice en el registro: borrarlo sería
    perder el único rastro de lo que alguien quiso escribir.
    """
    import horas as _horas
    columnas = [c for c in ("horario_inicio", "horario_fin",
                            "horario_alterno_inicio", "horario_alterno_fin")
                if c in {r[1] for r in conn.execute("PRAGMA table_info(tour_catalogo)")}]
    if not columnas:
        return 0

    arreglados, sin_entender = 0, []
    for fila in conn.execute(
            f"SELECT codigo, {', '.join(columnas)} FROM tour_catalogo").fetchall():
        cambios = {}
        for col in columnas:
            valor = fila[col]
            if _horas.esta_en_blanco(valor):
                continue
            buena = _horas.normalizar(valor)
            if buena is None:
                sin_entender.append(f"{fila['codigo']} ({col.replace('_', ' ')}): «{valor}»")
            elif buena != valor:
                cambios[col] = buena
        if cambios:
            conn.execute(
                f"UPDATE tour_catalogo SET {', '.join(f'{c} = ?' for c in cambios)} "
                f"WHERE codigo = ?", [*cambios.values(), fila["codigo"]])
            arreglados += 1

    if arreglados:
        conn.commit()
        print(f"Catálogo: {arreglados} tour(s) con el horario reescrito en HH:MM.")
    if sin_entender:
        print("Catálogo: horas que no se entienden y quedaron como estaban — "
              + "; ".join(sin_entender))
    return arreglados


def _poner_nombre_a_las_terapeutas(conn):
    """«Terapeuta 1» y «Terapeuta 2» pasan a Hellen y Rocío, con sus citas.

    El nombre es la LLAVE de spa_terapeuta y spa_cita lo guarda como texto, así que un
    UPDATE a secas dejaría las citas apuntando a una terapeuta que ya no existe: la
    agenda del spa las mostraría sin nadie asignado y el reparto de carga contaría una
    terapeuta de menos.

    Corre UNA sola vez y SOLO si el nombre sigue siendo el de fábrica. Si alguien ya lo
    cambió desde el Catálogo, eso manda: deshacérselo al reiniciar sería peor que no
    haber hecho nada.
    """
    if _meta(conn, _MARCA_TERAPEUTAS):
        return 0
    cambiadas = 0
    for viejo, nuevo in TERAPEUTAS_RENOMBRADAS:
        if not conn.execute("SELECT 1 FROM spa_terapeuta WHERE nombre = ?",
                            (viejo,)).fetchone():
            continue
        if conn.execute("SELECT 1 FROM spa_terapeuta WHERE nombre = ? COLLATE NOCASE",
                        (nuevo,)).fetchone():
            continue          # ya existe con el nombre nuevo: no se duplica
        # Primero la fila nueva, después las citas, y al final se borra la vieja: así
        # en ningún momento hay una cita apuntando a alguien que no existe.
        fila = dict(conn.execute("SELECT * FROM spa_terapeuta WHERE nombre = ?",
                                 (viejo,)).fetchone())
        fila["nombre"] = nuevo
        columnas = list(fila.keys())
        conn.execute(
            f"INSERT INTO spa_terapeuta ({','.join(columnas)}) "
            f"VALUES ({','.join('?' for _ in columnas)})", [fila[c] for c in columnas])
        conn.execute("UPDATE spa_cita SET terapeuta = ? WHERE terapeuta = ?",
                     (nuevo, viejo))
        conn.execute("DELETE FROM spa_terapeuta WHERE nombre = ?", (viejo,))
        cambiadas += 1
    conn.commit()
    _meta(conn, _MARCA_TERAPEUTAS, "hecho")
    if cambiadas:
        print(f"Spa: {cambiadas} terapeuta(s) renombradas "
              f"({', '.join(n for _, n in TERAPEUTAS_RENOMBRADAS)}).")
    return cambiadas


def _renombrar_restaurante(conn, viejo, nuevo):
    """Pasa al nombre nuevo los datos que quedaron guardados con el anterior.

    El nombre del restaurante se guarda como texto en el histórico de rotación, en los
    cambios manuales y en el restaurante fijo de estadía. Si solo se cambiara el nombre
    en el código, esas filas dejarían de coincidir: la rotación perdería el historial,
    los cambios manuales dejarían de aplicarse y una cena de bienvenida pendiente
    desaparecería sin que nadie se enterara.

    Es idempotente: corre en cada arranque y no hace nada cuando ya no queda nada
    con el nombre viejo.
    """
    cambiadas = 0
    for tabla, columna in CAMPOS_CON_RESTAURANTE:
        existentes = {r[1] for r in conn.execute(f"PRAGMA table_info({tabla})")}
        if columna not in existentes:
            continue
        cur = conn.execute(
            f"UPDATE {tabla} SET {columna} = ? WHERE {columna} = ?", (nuevo, viejo))
        cambiadas += cur.rowcount or 0
    if cambiadas:
        conn.commit()
        print(f"Restaurante renombrado: «{viejo}» → «{nuevo}» en {cambiadas} registro(s)")
    return cambiadas


def init_db(reset=False):
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    if reset and os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    conn = get_connection()
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())

    _migrar(conn)

    cur = conn.cursor()

    cur.executemany(
        """INSERT OR IGNORE INTO tour_catalogo
           (codigo, nombre, horario_inicio, horario_fin, horario_alterno_inicio,
            horario_alterno_fin, max_pax_guia, requiere_entrada_sinac, requiere_bote,
            es_privado, tour_base)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        TOURS,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO bote (nombre, capacidad_max, gestionado_por_hotel) VALUES (?,?,?)",
        BOTES,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO guia (nombre, es_externo) VALUES (?,?)",
        GUIAS,
    )
    # OR IGNORE, no REPLACE: si alguien apagó a un capitán desde el Catálogo, el
    # siguiente arranque no vuelve a encenderlo.
    cur.executemany("INSERT OR IGNORE INTO capitan (nombre) VALUES (?)",
                    [(c,) for c in CAPITANES])
    cur.executemany(
        "INSERT OR IGNORE INTO transporte_terrestre (nombre, propio) VALUES (?,?)",
        TERRESTRES,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO amenidad_catalogo (nombre, tarea_automatica, area_responsable) VALUES (?,?,?)",
        AMENIDADES,
    )
    cur.executemany(
        """INSERT OR IGNORE INTO spa_servicio (codigo, nombre, minutos, tipo, orden)
           VALUES (?,?,?,?,?)""",
        SERVICIOS_SPA,
    )
    cur.executemany(
        "INSERT OR IGNORE INTO spa_terapeuta (nombre) VALUES (?)",
        TERAPEUTAS_SPA,
    )
    cur.executemany(
        """INSERT OR IGNORE INTO hk_prenda (codigo, nombre, nombre_en, orden)
           VALUES (?,?,?,?)""",
        PRENDAS_HK,
    )

    conn.commit()
    conn.close()
    print(f"Base de datos inicializada en {DB_PATH}")
    print(f"Catálogo cargado: {len(TOURS)} tours, {len(BOTES)} botes, {len(GUIAS)} guías, "
          f"{len(AMENIDADES)} amenidades, {len(SERVICIOS_SPA)} servicios de spa, "
          f"{len(PRENDAS_HK)} prendas de lavandería")


if __name__ == "__main__":
    init_db(reset=True)
