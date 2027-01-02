-- Usuarios del sistema y control de acceso por rol
CREATE TABLE IF NOT EXISTS usuario (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    salt TEXT NOT NULL,
    nombre_completo TEXT NOT NULL,
    rol TEXT NOT NULL, -- 'recepcion' (lectura/escritura) | 'gerencia' (solo lectura) | 'staff' (solo lectura)
    -- Permisos por pantalla. JSON del tipo {"restaurantes":"escribir","resumen":"ver"}.
    -- Si viene NULL se usan los permisos del rol, para no romper los usuarios ya creados.
    permisos_json TEXT,
    activo INTEGER NOT NULL DEFAULT 1,
    creado_en TEXT DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sesion (
    token TEXT PRIMARY KEY,
    usuario_id INTEGER REFERENCES usuario(id),
    creado_en TEXT DEFAULT (datetime('now'))
);

-- ============================================================
-- Sistema de Operación Hotelera - Sierpe / Drake
-- Esquema de base de datos (SQLite)
-- ============================================================

-- Catálogo de tours (reglas fijas: horario, capacidad por guía, si requiere entrada SINAC)
CREATE TABLE IF NOT EXISTS tour_catalogo (
    codigo TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,
    horario_inicio TEXT,
    horario_fin TEXT,
    horario_alterno_inicio TEXT,
    horario_alterno_fin TEXT,
    max_pax_guia INTEGER NOT NULL,
    requiere_entrada_sinac INTEGER NOT NULL DEFAULT 0,
    requiere_bote INTEGER NOT NULL DEFAULT 0,  -- las caminatas y actividades en el lodge no llevan bote
    es_privado INTEGER NOT NULL DEFAULT 0,
    tour_base TEXT, -- si es privado, referencia al tour normal equivalente
    activo INTEGER NOT NULL DEFAULT 1
);

-- INFORMACION EXTRA DEL ITINERARIO: lo que NO es un tour.
--
-- Lo pidio el lodge: «un rubro que diga informacion extra que no son tours -- es mas como
-- recogidas de equipaje, cambios de habitacion u otra informacion -- que necesitamos sea
-- adicionada al itinerario tambien, siguiendo el formato que ya tiene».
--
-- POR QUE UNA TABLA Y NO ESCRIBIRLO A MANO CADA VEZ. Recepcion ya puede agregar una fila
-- al itinerario y escribirla entera; lo que no puede es que diga lo mismo dos veces. Una
-- recogida de equipaje escrita a mano sale distinta en cada reserva -- distinta hora,
-- distinta redaccion, a veces en español-- y el huesped recibe un documento que no
-- parece del mismo hotel. Escrita una vez aqui, se jala igual siempre.
--
-- MISMAS COLUMNAS QUE UNA FILA DEL ITINERARIO (nombre, duracion, horario, detalles)
-- porque es exactamente eso: una fila. No es una cosa nueva que haya que convertir.
CREATE TABLE IF NOT EXISTS itin_extra (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,             -- «Luggage pick-up», «Room change»
    duracion TEXT,
    horario TEXT,
    detalles TEXT,
    orden INTEGER NOT NULL DEFAULT 0, -- para que la lista salga como el lodge la piensa
    activo INTEGER NOT NULL DEFAULT 1
);

-- Catálogo de botes
CREATE TABLE IF NOT EXISTS bote (
    nombre TEXT PRIMARY KEY,
    capacidad_max INTEGER, -- NULL para Privado/Externo (no gestionado por el hotel)
    gestionado_por_hotel INTEGER NOT NULL DEFAULT 1,
    activo INTEGER NOT NULL DEFAULT 1
);

-- Catálogo de guías
CREATE TABLE IF NOT EXISTS guia (
    nombre TEXT PRIMARY KEY,
    es_externo INTEGER NOT NULL DEFAULT 0,
    activo INTEGER NOT NULL DEFAULT 1
);

-- Catálogo de capitanes.
--
-- Mismo formato que el de guías, y por el mismo motivo: son personas que se asignan a
-- una corrida y que un día dejan de estar. Por eso 'activo' en vez de borrarlas: una
-- corrida vieja seguiría nombrando a quien ya no trabaja aquí, y el histórico tiene que
-- poder leerse.
--
-- EL AYUDANTE SALE DE ESTA MISMA TABLA, no de otra. En el lodge la misma persona es
-- capitán un día y ayudante otro, según con quién le toque el bote. Dos catálogos
-- obligarían a escribir a cada uno dos veces y a acordarse de apagarlo en los dos.
CREATE TABLE IF NOT EXISTS capitan (
    nombre TEXT PRIMARY KEY,
    activo INTEGER NOT NULL DEFAULT 1
);

-- Catálogo de transporte TERRESTRE.
--
-- SOLO SE USA POR DRAKE, y la razón es física: por Sierpe el bote llega al muelle y de
-- ahí el huésped sigue por carretera en un viaje que arma la agencia; por Drake el bote
-- toca la playa de Agujitas y queda un trecho hasta la pista que alguien del lodge tiene
-- que manejar. Ese trecho se acordaba por radio y no quedaba escrito en ninguna parte,
-- así que quien leía la hoja del día no sabía quién iba a recoger.
--
-- Mismo formato que el catálogo de capitanes y por el mismo motivo: son quienes se
-- asignan a una corrida y que un día dejan de estar. Por eso 'activo' en vez de
-- borrarlos — una corrida vieja seguiría nombrando a quien ya no trabaja aquí, y el
-- histórico tiene que poder leerse.
--
-- 'propio' distingue al del lodge del que pone otro. EXTERNO no es una persona sino la
-- respuesta «no lo ponemos nosotros», igual que en el catálogo de botes: hay que poder
-- decirlo, porque dejarlo sin asignar significa otra cosa —que nadie lo ha resuelto
-- todavía— y en el muelle esas dos cosas se ejecutan distinto.
CREATE TABLE IF NOT EXISTS transporte_terrestre (
    nombre TEXT PRIMARY KEY,
    propio INTEGER NOT NULL DEFAULT 1,
    activo INTEGER NOT NULL DEFAULT 1
);

-- El voucher de lo que se le contrata a alguien de fuera: bote, guía o terrestre.
--
-- Lo acordaba un teléfono y lo cobraba una factura semanas después, sin nada escrito en
-- medio: lo único que quedaba era la palabra «EXTERNO» en una casilla de Transporte.
-- Este es el papel que faltaba, con su consecutivo, y es lo que contabilidad pone al
-- lado de la factura cuando llega. Ver vouchers.py.
--
-- SOLO SE GUARDA EL VOUCHER. El USO —qué corrida, qué tour— se deriva de lo asignado
-- cada vez que se pregunta, igual que las corridas en 'traslado': así el pendiente
-- aparece solo al elegir un externo y desaparece solo si alguien cambia de opinión.
--
-- (origen, clave, recurso) es la identidad del servicio que cubre, y es UNIQUE: en una
-- misma corrida puede haber bote externo Y guía externo —dos proveedores, dos facturas—
-- pero el mismo recurso del mismo servicio no puede tener dos vouchers.
--
-- NI EL NÚMERO NI LA FILA SE REUSAN. Ese consecutivo viaja en un PDF que el proveedor ya
-- tiene en la mano.
CREATE TABLE IF NOT EXISTS voucher_externo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero INTEGER NOT NULL UNIQUE,   -- el consecutivo que ve el proveedor

    -- QUÉ SERVICIO CUBRE
    recurso TEXT NOT NULL,            -- 'bote' | 'guia' | 'terrestre'
    nombre TEXT NOT NULL,             -- como se llama en el catálogo ('EXTERNO')
    origen TEXT NOT NULL,             -- 'traslado' | 'tour'
    clave TEXT NOT NULL,              -- la misma con que Transporte identifica el uso
    fecha_uso TEXT NOT NULL,          -- ISO, el día del servicio
    detalle TEXT,                     -- cómo se lee ese uso: «Salida por Drake · 09:00»

    -- LA FICHA, tal como la pidió el lodge
    fecha TEXT NOT NULL,              -- el día de la SOLICITUD; se pone sola
    proveedor TEXT,
    -- En céntimos enteros, igual que proveeduría: con decimales flotantes la suma de
    -- cien vouchers no cuadra con la suma a mano, y es justo el número que contabilidad
    -- compara contra las facturas. La moneda va aparte porque sumar colones con dólares
    -- da un número que no existe.
    precio_centavos INTEGER,
    moneda TEXT NOT NULL DEFAULT 'CRC',
    motivo TEXT,
    descripcion TEXT,
    pax INTEGER,
    notas TEXT,

    creado_por TEXT,
    creado_en TEXT DEFAULT (datetime('now')),
    editado_por TEXT,
    editado_en TEXT,
    UNIQUE(origen, clave, recurso)
);
CREATE INDEX IF NOT EXISTS idx_voucher_fecha_uso ON voucher_externo(fecha_uso);

-- El consecutivo de los vouchers, en su propia tabla y no derivado de la anterior.
--
-- NO PUEDE SALIR DE MAX(numero). Al borrar el último voucher el máximo baja, y el
-- siguiente repetiría un número que ya viajó en un PDF que el proveedor tiene en la
-- mano: dos papeles distintos diciendo ser el mismo, y contabilidad cruzando una factura
-- contra el voucher equivocado. Aquí el número solo sube, se borre lo que se borre.
CREATE TABLE IF NOT EXISTS voucher_consecutivo (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    ultimo INTEGER NOT NULL DEFAULT 0
);

-- Los proveedores de los vouchers: a quién se le pide un bote, un guía o un transporte.
--
-- Lo pidió el lodge: «donde dice proveedores no hay forma de agregar un proveedor». La
-- lista salía solo de los vouchers ya hechos, así que con cero vouchers estaba vacía y
-- la única forma de «agregar» uno era escribirlo a mano en la ficha de un voucher, sin
-- que nada lo dijera.
--
-- NO ES LA TABLA DE PROVEEDURÍA. Esa es de compras —abarrotes, limpieza, con su bodega y
-- su correo para órdenes— y quien hace un voucher de bote no tiene por qué ver ochenta
-- distribuidores de comida en la lista.
--
-- 'servicio' es para qué se le suele pedir ('bote' | 'guia' | 'terrestre'), o NULL si
-- para varios: ordena la lista en la ficha, pero no impide elegir a otro.
-- 'activo' en vez de borrar: un voucher viejo sigue nombrando a quien lo hizo.
CREATE TABLE IF NOT EXISTS voucher_proveedor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE COLLATE NOCASE,
    servicio TEXT,
    contacto TEXT,
    telefono TEXT,
    correo TEXT,
    notas TEXT,
    activo INTEGER NOT NULL DEFAULT 1,
    creado_por TEXT,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Catálogo de amenidades y su tarea automática asociada
CREATE TABLE IF NOT EXISTS amenidad_catalogo (
    nombre TEXT PRIMARY KEY,
    tarea_automatica TEXT NOT NULL,
    area_responsable TEXT NOT NULL
);

-- Grupos (vinculación entre reservas)
CREATE TABLE IF NOT EXISTS grupo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no_principal TEXT,
    origen_vinculo TEXT, -- 'texto_explicito' | 'coincidencia_nombre' | 'manual'
    confianza TEXT, -- 'ALTA' | 'MEDIA'
    confirmado_por_recepcion INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- CAMBIO DE HABITACION A MITAD DE ESTADIA: dos reservas que son UNA estadia.
--
-- El huesped esta en la 6 dos noches y pasa a la 8 otras dos. En Opera eso es un
-- check-out y un check-in --dos reservas con dos numeros distintos-- y para la operacion
-- del lodge es una sola estadia con una mudanza en medio. Lo pidio el lodge.
--
-- POR QUE UNA TABLA Y NO FUSIONAR LAS RESERVAS. Opera sigue mandando las dos, y la carga
-- hace INSERT OR REPLACE INTO reserva: cualquier fusion se deshace sola en la siguiente
-- sincronizacion, sin dar error. El camino que SI sobrevive ya esta probado aqui --es el
-- de grupo_id, que el cargador vuelve a escribir a proposito y solo si recepcion lo
-- confirmo--. Esto se guarda igual: aparte, y pegado a la decision de una persona.
--
-- UNA FILA POR EMPALME, no por estadia: 6 -> 8 -> 12 son dos filas. Pensarlo como cadena
-- desde el principio es gratis; retrofitearlo despues, no.
--
-- La clave es el PAR de reservas (UNIQUE), asi que volver a subir el reporte no repite
-- la pregunta y lo que se descarto una vez no vuelve a preguntarse nunca.
CREATE TABLE IF NOT EXISTS estadia_tramo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no_anterior TEXT NOT NULL,     -- la reserva que "termina"
    conf_no_siguiente TEXT NOT NULL,    -- la que continua la misma estadia
    fecha TEXT,                         -- DD-MM-YY en que empalman (se muda, o continua)
    estado TEXT NOT NULL DEFAULT 'PENDIENTE',  -- PENDIENTE | CONFIRMADO | DESCARTADO
    -- 'nota' | 'noche_adicional' | 'nombre_y_fechas' | 'manual'
    motivo TEXT,
    detalle TEXT,                       -- lo que se le ensena a recepcion al preguntar
    confianza TEXT,                     -- 'ALTA' | 'MEDIA'
    creado_en TEXT DEFAULT (datetime('now')),
    resuelto_en TEXT,
    resuelto_por TEXT,
    UNIQUE (conf_no_anterior, conf_no_siguiente)
);

CREATE INDEX IF NOT EXISTS idx_estadia_anterior
    ON estadia_tramo (conf_no_anterior, estado);
CREATE INDEX IF NOT EXISTS idx_estadia_siguiente
    ON estadia_tramo (conf_no_siguiente, estado);

-- Reservas
CREATE TABLE IF NOT EXISTS reserva (
    conf_no TEXT PRIMARY KEY,
    grupo_id INTEGER REFERENCES grupo(id),
    room_no TEXT,
    nombre_principal TEXT,
    company_travel_agent TEXT,
    arr_date TEXT NOT NULL,
    dep_date TEXT,
    arr_time TEXT,
    room_type TEXT,
    adl INTEGER DEFAULT 0,
    chl INTEGER DEFAULT 0,
    rooms INTEGER DEFAULT 1,
    mkt_code TEXT,
    src_code TEXT,
    res_status TEXT, -- CKIN | POR INGRESAR | EN CASA | SALIO | CANCELADA
    vip INTEGER DEFAULT 0,
    guia_sugerido TEXT,
    guia_confirmado INTEGER NOT NULL DEFAULT 0,
    punto_entrada TEXT, -- Sierpe | Drake
    punto_salida TEXT,
    punto_entrada_sin_confirmar TEXT,
    punto_salida_sin_confirmar TEXT,
    -- PUESTO A MANO POR RECEPCIÓN. Mientras esté marcado, ninguna fuente vuelve a
    -- escribir ese punto: ni la sincronización de Opera cada media hora ni una
    -- reimportación del PDF.
    --
    -- Hace falta porque el lodge sabe cosas que la reserva no dice. Pasó con la hab 13:
    -- el huésped entraba por Sierpe y el sistema decía Drake. Sin esta marca, corregirlo
    -- duraba hasta el siguiente ciclo —media hora— y volvía a quedar mal sin que nadie
    -- tocara nada, que es la peor forma de fallar: el dato se arregla, se comprueba, y
    -- se vuelve a romper solo.
    --
    -- Se quita desde la misma pantalla eligiendo «lo que diga Opera», para que la marca
    -- no sea una puerta de un solo sentido.
    punto_entrada_a_mano INTEGER NOT NULL DEFAULT 0,
    punto_salida_a_mano INTEGER NOT NULL DEFAULT 0,
    -- LA HORA ESCRITA ES LA DEL BOTE, no la de un vuelo.
    --
    -- Pasa cuando la reserva no dice «Sierpe» ni «Drake» sino el nombre de otro lodge o
    -- de una playa —«Aguila de Osa 10 am», «playa Agujitas», «Copa de Árbol 14:30»— y
    -- recepción lo confirma. Eso es una RECOGIDA acordada con otro operador a una hora
    -- concreta, no un huésped que va a tomar un avión.
    --
    -- Importa porque por Drake la hora del bote se calcula dos horas antes del vuelo, y
    -- por Sierpe se usa el horario fijo. Las dos reglas son correctas para quien vuela,
    -- y las dos mandan el bote a una hora que nadie acordó cuando lo que hay es una
    -- recogida: a las 8 para una cita a las 10. Lo pidió el lodge con la hab 18 del
    -- 18-11-26. Con esta marca la hora escrita se respeta tal cual, en los dos sentidos.
    hora_entrada_fija INTEGER NOT NULL DEFAULT 0,
    hora_salida_fija INTEGER NOT NULL DEFAULT 0,
    -- Código de bloque del PMS (ej. 2608RUSSTI). Sirve para agrupar reservas que
    -- viajan juntas y que no traen la nota "viene con rsv".
    block_code TEXT,
    -- LA RESERVA LA CREÓ EL LODGE, no Opera. Hoy la pone una sola cosa: el cambio de
    -- habitación de emergencia, cuando el cuarto nuevo todavía no tiene reserva porque
    -- Opera se actualiza después. Sirve para que la regla de «cancelar lo que Opera
    -- dejó de mandar» no se la lleve por delante — Opera no la conoce y nunca la va a
    -- mandar. Ver estadias.mover() y loader.load_batch().
    creada_por_el_lodge INTEGER NOT NULL DEFAULT 0,
    -- Restaurante fijo para toda la estadía, si recepción lo define
    forzar_restaurante TEXT,
    -- Comidas que trae pagadas la reserva, según lo que diga el PDF:
    -- PENSION_COMPLETA | DESAYUNO_CENA | SOLO_DESAYUNO | COMEDOR_TRABAJADORES | NULL
    -- NULL significa que el PDF no lo dijo, no que no tenga comidas.
    regimen TEXT,
    -- El plan de tarifa de Opera ('BKFN', 'A30OL', 'WEBF'...). Es lo que el lodge mira
    -- en Opera para saber que comidas trae la reserva, y de el sale el regimen cuando la
    -- reserva viene con la nota vacia: los paquetes dicen lo que se COBRA, no lo que
    -- esta incluido. Ver opera_paquetes.PLANES_DE_COMIDAS.
    plan_tarifa TEXT,
    -- Lo que la reserva trae pagado además de las comidas. Va junto al régimen y no
    -- como amenidad: una amenidad es algo que hay que PREPARAR —la cuna, la canasta de
    -- frutas— y esto no se prepara, se sabe antes de servir.
    -- Guardan el TEXTO de la reserva por el que se reconocieron, no un sí/no: el hotel
    -- decide leyéndolo, porque «CPL en hospedaje» y «CPL boat transfer» no son lo mismo.
    bebidas_incluidas TEXT,
    cortesia TEXT,
    hora_vuelo_entrada TEXT,
    hora_vuelo_salida TEXT,
    vuelo_entrada TEXT,
    vuelo_salida TEXT,
    nota_ingreso TEXT,
    nota_en_casa TEXT,
    nota_salida TEXT,
    notas_operacion TEXT,  -- notas en texto libre que aparecen tras el itinerario
    notas_libres TEXT,
    fuente_pdf TEXT,
    -- La firma de lo ultimo que la sincronizacion escribio de esta reserva. Permite
    -- releer TODO de Opera en cada ciclo y aun asi escribir solo lo que cambio de
    -- verdad: sin esto, reescribir 451 reservas cada media hora movería el disparador
    -- de sync_log de todas y las pantallas del lodge se refrescarian solas cada 30
    -- minutos. Ver opera_sync.huella_de.
    huella_opera TEXT,
    -- Marca de última modificación que informa Opera Cloud ('lastModifyDateTime').
    -- Guardarla permite que el ciclo automático solo vuelva a procesar las reservas que
    -- de verdad cambiaron, en vez de reescribirlas todas cada media hora.
    -- Si una importación de PDF la deja en blanco no pasa nada: el siguiente ciclo de
    -- Opera vuelve a escribir el núcleo una vez y queda al día otra vez.
    opera_modificado_en TEXT,
    actualizado_en TEXT DEFAULT (datetime('now'))
);

-- Huéspedes (rooming list)
CREATE TABLE IF NOT EXISTS huesped (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    nombre_completo TEXT NOT NULL,
    pasaporte TEXT,
    nacionalidad TEXT
);

-- La FOTO del pasaporte, para enseñarla en el puesto del parque sin que el huésped
-- tenga que llevarse el documento a la selva.
--
-- NO APUNTA A huesped.id, Y ESO ES LO IMPORTANTE DE ESTA TABLA. El rooming se borra y
-- se vuelve a escribir entero en CADA importación (ver loader._guardar_rooming), así que
-- esos id cambian cada media hora: una clave foránea ahí dejaría todas las fotos
-- apuntando a filas que ya no existen, y lo haría en silencio —la foto seguiría en el
-- disco, el guía abriría la pantalla y no vería nada—.
--
-- Se ancla a lo que SÍ es estable: el número de reserva, y el nombre normalizado para
-- volver a emparejarla con su fila del rooming. El nombre y el número de pasaporte se
-- copian aquí además de leerse del rooming, por dos razones: hay 19 reservas vivas sin
-- rooming cargado y una cuyo único «huésped» se llama «LISTA DE PASAPORTES EN
-- ATTACHMENTS», así que tiene que poder fotografiarse a alguien que el PMS no listó.
CREATE TABLE IF NOT EXISTS pasaporte_foto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT NOT NULL REFERENCES reserva(conf_no),
    nombre TEXT NOT NULL,          -- como se escribe en la pantalla
    nombre_clave TEXT NOT NULL,    -- sin tildes y en mayúsculas, para emparejar
    pasaporte TEXT,                -- el número, cuando se sabe
    archivo TEXT NOT NULL,         -- ruta relativa dentro de data/pasaportes
    bytes INTEGER,
    -- Quién la tomó y cuándo. Un documento de identidad guardado sin saber quién lo
    -- subió no se puede auditar, y es lo primero que se pregunta si algo pasa.
    tomada_por TEXT,
    tomada_en TEXT DEFAULT (datetime('now')),
    origen TEXT NOT NULL DEFAULT 'RECEPCION',   -- RECEPCION | GUIA
    nota TEXT
);
CREATE INDEX IF NOT EXISTS idx_pasaporte_conf ON pasaporte_foto (conf_no);

-- Tours asignados (agenda real, día por día)
-- El BT («boat transfer»): el viaje de bote EXTRA que pide una reserva, aparte del de
-- llegada y el de salida. Se lee de la nota —ver boat_transfer.py— y existe para que
-- aparezca en Transporte y alguien le asigne bote, capitán y ayudante.
--
-- La fila la regenera la fuente en cada carga, como las amenidades: lo que manda es lo
-- que diga la reserva. La ASIGNACIÓN no vive aquí sino en 'traslado', con la misma
-- clave que las demás corridas, para que una sola pantalla las cubra todas.
CREATE TABLE IF NOT EXISTS traslado_extra (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    fecha TEXT NOT NULL,              -- ISO, el día del viaje
    hora TEXT,                        -- 'HH:MM', o NULL si la nota no lo dice
    nota TEXT,                        -- el trozo de la reserva, para quien lo coordine
    origen TEXT NOT NULL DEFAULT 'PDF',
    creado_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_traslado_extra_fecha ON traslado_extra(fecha);

CREATE TABLE IF NOT EXISTS tour_asignado (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    fecha TEXT NOT NULL,
    tour_codigo TEXT REFERENCES tour_catalogo(codigo),
    -- El BOTE, el CAPITÁN y el AYUDANTE se eligen en TRANSPORTE, no en la Agenda: el
    -- lodge quiso una sola pantalla donde se vea todo lo que se mueve en bote ese día.
    -- La Agenda los enseña, pero de solo lectura. Con el GUÍA es al revés: se elige en
    -- la Agenda y Transporte lo enseña. Cada dato se escribe en un solo lugar, así que
    -- no hay dos pantallas que puedan contradecirse.
    bote_nombre TEXT REFERENCES bote(nombre),
    capitan_nombre TEXT REFERENCES capitan(nombre),
    ayudante_nombre TEXT REFERENCES capitan(nombre),
    guia_nombre TEXT REFERENCES guia(nombre),
    -- Si ESTA salida va en modalidad privada. No es lo mismo que tour_catalogo.es_privado:
    -- Opera manda la modalidad pegada al código («PRV-PNC») y el tour sigue siendo el
    -- mismo PNC, así que la privacidad es de la RESERVA, no del catálogo. Las dos vías
    -- acaban aquí: al cargar, un código privado del catálogo también marca esta columna,
    -- para que ninguna pantalla tenga que mirar en dos sitios y puedan contradecirse.
    --
    -- Importa porque un tour privado lleva SU PROPIO guía y SU PROPIO bote: sumarlo con
    -- el tour normal del mismo día daría una sola salida donde hay dos, y alguien se
    -- quedaría sin guía el día del tour.
    es_privado INTEGER NOT NULL DEFAULT 0,
    -- Cuánta gente de ESA reserva va a ESTE tour. Por defecto va la habitación entera,
    -- pero no siempre: de dos huéspedes uno puede quedarse. Se edita desde la agenda.
    pax INTEGER NOT NULL DEFAULT 1,
    -- Puesto a mano desde la agenda. Sin esta marca, la siguiente importación vuelve a
    -- poner la habitación entera y se pierde la corrección, igual que pasaba con el guía
    -- y el bote antes de conservarlos. Ver loader.py.
    pax_editado_a_mano INTEGER NOT NULL DEFAULT 0,
    conf_entrada_sinac TEXT, -- número de confirmación (si aplica)
    es_cambio_ultimo_momento INTEGER NOT NULL DEFAULT 0,
    -- Cuando un tour excede la capacidad de un guía o bote, se divide en grupos
    -- separados (A, B, C...), cada uno con su propio guía y bote. Si el tour no
    -- está dividido, grupo_operativo queda como 'A' por defecto.
    grupo_operativo TEXT NOT NULL DEFAULT 'A',
    dividido_de_id INTEGER,  -- id del registro original del que se dividió
    -- 'PDF' | 'MANUAL'. Al reimportar, los tours de la reserva se borran y se rehacen
    -- desde el reporte. Los agregados a mano desde el itinerario no están en el reporte,
    -- así que sin esta marca desaparecían en la siguiente importación.
    origen TEXT NOT NULL DEFAULT 'PDF',
    -- El día que dice el REPORTE, cuando recepción movió el tour a otro. Sin esto la
    -- siguiente sincronización de Opera lo devolvía al día de la nota —lo vio el lodge
    -- con el Treenet de la hab. 27, movido del 1 al 2 de enero—. Mientras el reporte siga
    -- diciendo ese mismo día, manda el de recepción; si el reporte cambia de día, manda
    -- el reporte, porque entonces alguien lo corrigió en Opera. Ver loader._guardar_tours.
    fecha_reporte TEXT,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Quién lleva cada traslado de entrada o salida del lodge.
--
-- Una CORRIDA es un viaje del bote: fecha + dirección + punto + hora. Lo que la
-- distingue de otra del mismo día y punto es la HORA, no un número de grupo: el lodge
-- manda el mismo bote con el mismo guía varias veces, sobre todo por Drake, donde cada
-- vuelo llega a una hora distinta.
--
-- Aquí solo va la ASIGNACIÓN. Los huéspedes de cada corrida, su pax y sus horas se
-- derivan de las reservas cada vez que se consulta (ver traslados.py): así no hay nada
-- que se pueda desincronizar cuando cambia un vuelo o se cancela una reserva.
--
-- La hora es parte de la identidad de la corrida, así que va en la clave. Se guarda como
-- texto vacío —no NULL— cuando todavía no se sabe: en SQLite dos NULL no chocan entre sí
-- bajo UNIQUE, así que con NULL se habrían podido crear dos corridas «sin hora» para el
-- mismo punto y el mismo día.
CREATE TABLE IF NOT EXISTS traslado (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,              -- ISO (2026-09-11)
    tipo TEXT NOT NULL,               -- 'entrada' | 'salida'
    punto TEXT NOT NULL,              -- 'Sierpe' | 'Drake'
    hora TEXT NOT NULL DEFAULT '',    -- 'HH:MM', o '' si todavía no se sabe
    guia_nombre TEXT REFERENCES guia(nombre),
    bote_nombre TEXT REFERENCES bote(nombre),
    -- Quién maneja el bote y quién lo acompaña. Los dos salen del catálogo de capitanes:
    -- ver el comentario de esa tabla.
    capitan_nombre TEXT REFERENCES capitan(nombre),
    ayudante_nombre TEXT REFERENCES capitan(nombre),
    nota TEXT,
    creado_en TEXT DEFAULT (datetime('now')),
    UNIQUE(fecha, tipo, punto, hora)
);

CREATE INDEX IF NOT EXISTS idx_traslado_fecha ON traslado(fecha);

-- Sospechas de que varias habitaciones son familia o vienen juntas.
-- El sistema no las une solo: las propone y recepción decide. La clave es la lista de
-- números de reserva ordenada, para que una sospecha descartada NO vuelva a preguntarse
-- en cada importación del reporte —si vuelve, en dos semanas nadie le hace caso.
CREATE TABLE IF NOT EXISTS sugerencia_grupo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    clave TEXT NOT NULL UNIQUE,
    conf_nos TEXT NOT NULL,          -- JSON con los números de reserva involucrados
    motivo TEXT NOT NULL,            -- 'nota_rsv' | 'nota_hab' | 'apellido' | 'manual'
    detalle TEXT,                    -- qué se vio: el texto de la nota, el apellido
    confianza TEXT NOT NULL DEFAULT 'MEDIA',   -- ALTA | MEDIA
    estado TEXT NOT NULL DEFAULT 'PENDIENTE',  -- PENDIENTE | CONFIRMADA | DESCARTADA
    grupo_id INTEGER REFERENCES grupo(id),
    creado_en TEXT DEFAULT (datetime('now')),
    resuelto_en TEXT,
    resuelto_por TEXT
);

-- Entradas SINAC (deduplicadas por tour+fecha+conf_entrada)
CREATE TABLE IF NOT EXISTS entrada_sinac (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tour_codigo TEXT REFERENCES tour_catalogo(codigo),
    fecha TEXT NOT NULL,
    conf_entrada TEXT,
    pax_total_grupo INTEGER NOT NULL,
    estado TEXT NOT NULL DEFAULT 'SIN_COMPRAR', -- SIN_COMPRAR | COMPRADA | VER_NOTA
    nota TEXT,
    UNIQUE(tour_codigo, fecha, conf_entrada)
);

-- EL TIQUETE: el comprobante que recepción compró en el SINAC, para que el guía lo
-- enseñe en el puesto del parque sin llevar papel y sin señal.
--
-- NO APUNTA A entrada_sinac.id, y es deliberado —el mismo razonamiento que en
-- pasaporte_foto—. Las entradas pendientes SE BORRAN: sinac.limpiar_huerfanas() quita
-- las que se quedan sin reservas detrás cuando un tour cambia de fecha o se cancela, y
-- el importador vuelve a crearlas con otro id. Una clave foránea ahí dejaría el tiquete
-- apuntando a una fila que ya no existe, y lo haría en silencio: el archivo seguiría en
-- el disco, el botón del guía saldría vacío, y nadie se enteraría hasta el puesto del
-- parque.
--
-- Se ancla a lo que SÍ sobrevive: la FECHA del tour —que es además por lo que filtra la
-- pantalla y lo que el guía necesita— y, cuando se saben, el tour y el número de
-- confirmación del SINAC. Esos dos son opcionales a propósito: recepción compra de una
-- vez las entradas de varios tours del mismo día, y un tiquete que no se puede subir
-- hasta saber a qué fila pertenece es un tiquete que se queda en el correo.
CREATE TABLE IF NOT EXISTS tiquete_sinac (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,           -- el día del tour que cubre
    tour_codigo TEXT,              -- opcional: si el tiquete es de un tour concreto
    conf_entrada TEXT,             -- el número que da el SINAC, cuando se sabe
    titulo TEXT,                   -- lo que escribe recepción para reconocerlo
    archivo TEXT NOT NULL,         -- ruta relativa dentro de data/tiquetes_sinac
    bytes INTEGER,
    pax INTEGER,                   -- cuántas entradas cubre, si se sabe
    nota TEXT,
    -- Quién lo subió y cuándo: es un comprobante de pago, y lo primero que se pregunta
    -- si algo no cuadra es quién lo cargó.
    subido_por TEXT,
    subido_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_tiquete_sinac_fecha ON tiquete_sinac (fecha);

-- Tareas generadas por amenidades
CREATE TABLE IF NOT EXISTS amenidad_tarea (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    -- Sin clave foránea: además de las amenidades del catálogo (detectadas del PDF),
    -- recepción puede agregar requerimientos libres del huésped (alergias que llegan
    -- por teléfono, preferencias, peticiones especiales).
    amenidad TEXT,
    -- 'PDF' | 'MANUAL' | 'OPERA'
    -- Cada fuente administra SOLO sus propias filas. Importa: las amenidades casi
    -- siempre están escritas en las notas de la reserva, y esas notas no se pueden
    -- leer por el API —Oracle no concede el bloque—. Si la sincronización con Opera
    -- borrara las del PDF para poner las suyas, borraría casi todas: medido, los
    -- paquetes de Opera traen una amenidad en 1 de 223 reservas.
    origen TEXT NOT NULL DEFAULT 'PDF',
    detalle TEXT,
    tarea TEXT NOT NULL,
    area_responsable TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'PENDIENTE', -- PENDIENTE | HECHA
    -- Quitada a mano. No se borra la fila: la que viene de una fuente volvería en la
    -- siguiente sincronización, y el botón de «quitar» parecería no funcionar. Con la
    -- marca, el cargador la respeta y las pantallas no la muestran.
    --
    -- Importa que quede el rastro: lo que se quita aquí suele ser una alergia que no
    -- aplica, y si mañana alguien se pregunta por qué desapareció, la fila sigue ahí.
    oculta INTEGER NOT NULL DEFAULT 0,
    -- Noche concreta a la que aplica, en formato ISO. La usa la cena privada: el PDF
    -- avisa que existe pero casi nunca dice el día, así que recepción lo confirma
    -- desde la pantalla de restaurantes.
    fecha TEXT,
    -- Marca de que recepción tocó esta amenidad (le puso día, o le cambió el texto).
    -- Al reimportar el PDF las amenidades se borran y se vuelven a generar, y sin esta
    -- marca ese trabajo se perdía en silencio: la noche que recepción le había puesto a
    -- una cena privada volvía a quedar vacía. Con la marca, el importador la respeta.
    editado_a_mano INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now')),
    -- DÓNDE SE MONTA LA CENA PRIVADA (solo esa amenidad): uno de cena_lugar. Lo pidió el
    -- lodge (2026-12-31): «se están habilitando varios lugares distintos para las cenas».
    lugar TEXT,
    -- A QUÉ HORA ES LA CENA PRIVADA (2027-01-01). Hace falta para el lugar compartido:
    -- una cena en Casa Shebo bloquea el spa y el wellness ahí desde 2 horas antes. Sin
    -- hora se toma a las 19:00. Ver lugar_compartido.py.
    hora TEXT
);

-- Los lugares donde se monta una cena privada. Se editan en Catálogo. Es una lista y no
-- texto libre para que «Playa» y «playa » no salgan como dos lugares en la hoja del día.
CREATE TABLE IF NOT EXISTS cena_lugar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    activo INTEGER NOT NULL DEFAULT 1
);

-- Los departamentos de un requerimiento, con el estado de CADA UNO.
--
-- Antes cada amenidad tenía un solo área, y por eso el catálogo llegó a tener nombres
-- compuestos como "Gerencia/Recepción" y "Recepción/Operaciones": la necesidad de
-- asignar varias ya existía y se resolvía inventando etiquetas. El problema de esas
-- etiquetas es que la tarea aparece en un grupo propio y no en el de cada área, así que
-- ninguna de las dos la ve en su lista.
--
-- El estado va POR ÁREA a propósito. Con una sola marca compartida, cocina cerraría la
-- tarea y desaparecería de la lista de housekeeping sin que housekeeping hiciera nada —
-- justo lo que este sistema existe para evitar.
--
-- amenidad_tarea.area_responsable sigue guardando el PRIMER área y amenidad_tarea.estado
-- el estado GENERAL (hecha solo cuando todas lo están). Así todo lo que ya leía esas dos
-- columnas —el resumen, los avisos, los reportes— sigue funcionando igual, y una
-- amenidad de un solo departamento se comporta exactamente como antes.
CREATE TABLE IF NOT EXISTS amenidad_area (
    amenidad_id INTEGER NOT NULL REFERENCES amenidad_tarea(id) ON DELETE CASCADE,
    area TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'PENDIENTE',  -- PENDIENTE | HECHA
    PRIMARY KEY (amenidad_id, area)
);

-- ---------------------------------------------------------------------------
-- SPA
-- ---------------------------------------------------------------------------
-- El huésped PIDE una cita y el spa la confirma. No es una reserva en firme desde el
-- primer momento, y eso es deliberado: así funciona hoy en el lodge —la hora se acuerda
-- con el spa— y un sistema que prometa horas por su cuenta se equivoca el día que la
-- terapeuta llega tarde o un tratamiento se alarga.
--
-- Lo que el sistema SÍ hace es avisar de choques: con la duración de cada servicio, el
-- espacio entre citas y cuántas terapeutas hay, sabe cuándo dos citas no caben.

CREATE TABLE IF NOT EXISTS spa_servicio (
    codigo TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,
    minutos INTEGER NOT NULL,
    tipo TEXT NOT NULL DEFAULT 'MASAJE',   -- MASAJE | FACIAL | OTRO
    orden INTEGER NOT NULL DEFAULT 0,      -- para que la lista salga como en el formulario
    activo INTEGER NOT NULL DEFAULT 1,
    -- WELLNESS PROGRAM (2027-01-01): yoga, meditación y demás actividades se agendan
    -- igual que un tratamiento, así que viven en esta misma tabla con programa
    -- 'WELLNESS'. Lo que cambia es cómo se reparte la hora: el spa mira terapeutas
    -- libres; una actividad mira su CUPO (cuántos huéspedes caben en la sesión) y su
    -- LUGAR. Ver spa.revisar_choque_wellness.
    programa TEXT NOT NULL DEFAULT 'SPA',  -- SPA | WELLNESS
    cupo INTEGER NOT NULL DEFAULT 1,       -- huéspedes por sesión; solo lo usa WELLNESS
    lugar TEXT                             -- el lugar de siempre (uno de wellness_lugar)
);

-- Dónde se hacen las actividades del Wellness Program. Se definen desde la pantalla, no
-- en el código: el lodge todavía los está habilitando. Lista y no texto libre por lo
-- mismo que los lugares de cena: «Deck» y «deck » no pueden salir como dos lugares.
CREATE TABLE IF NOT EXISTS wellness_lugar (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS spa_terapeuta (
    nombre TEXT PRIMARY KEY,
    activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS spa_cita (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    -- Se copian la habitación y el nombre al crear la cita. Suena redundante teniendo
    -- conf_no, pero hace falta: una cita pedida a mano puede no tener reserva (un
    -- visitante del día), y el número de habitación del momento es el que la terapeuta
    -- necesita aunque después la reserva cambie de cuarto.
    room_no TEXT,
    nombre_huesped TEXT,
    servicio_codigo TEXT REFERENCES spa_servicio(codigo),
    fecha TEXT NOT NULL,                   -- ISO, el día de la cita
    hora TEXT,                             -- 'HH:MM'. Si está SOLICITADA es la preferida
    minutos INTEGER,                       -- duración copiada del servicio al crear
    terapeuta TEXT REFERENCES spa_terapeuta(nombre),
    estado TEXT NOT NULL DEFAULT 'SOLICITADA',  -- SOLICITADA | CONFIRMADA | HECHA | CANCELADA
    origen TEXT NOT NULL DEFAULT 'HUESPED',     -- HUESPED | RECEPCION

    -- La ficha médica, con las MISMAS preguntas del formulario que ya usa el spa.
    -- Se guarda con la cita y no con el huésped: es un consentimiento de una fecha
    -- concreta, y cambiarlo después le quitaría el valor que tiene.
    condicion_medica TEXT,
    cirugia_reciente INTEGER,              -- 1 sí, 0 no, NULL sin contestar
    alergias TEXT,
    embarazo INTEGER,
    -- Buceo en las últimas 24 horas, aquí o antes de llegar. Es una pregunta de salud
    -- y seguridad: se conserva la respuesta del huésped tal cual, y aparte el sistema
    -- avisa si además tiene un tour de buceo cerca de la cita.
    buceo_24h INTEGER,
    acepto_terminos INTEGER NOT NULL DEFAULT 0,
    acepto_en TEXT,                        -- cuándo aceptó, para que el consentimiento tenga fecha

    nota_operacion TEXT,                   -- lo que anota el spa o recepción
    cancelada_motivo TEXT,
    creada_en TEXT DEFAULT (datetime('now')),
    -- SPA | WELLNESS. Lo decide la actividad, no quien la agenda: ver main._crear_cita.
    programa TEXT NOT NULL DEFAULT 'SPA',
    lugar TEXT                             -- dónde; solo las del Wellness Program
);

-- El enlace personal que se le manda al huésped para que pida su cita.
--
-- Va por RESERVA y no por habitación: el código de la habitación no cambia nunca
-- —los QR se imprimen una vez y se pegan en el cuarto— así que un huésped anterior
-- podría abrir el enlace del siguiente. Este muere con la reserva.
CREATE TABLE IF NOT EXISTS spa_enlace (
    conf_no TEXT PRIMARY KEY REFERENCES reserva(conf_no),
    token TEXT NOT NULL UNIQUE,
    creado_en TEXT DEFAULT (datetime('now'))
);


-- ============================================================
-- HOUSEKEEPING — la lavandería
-- ============================================================
-- Mismo trato que el spa, y por las mismas razones: el huésped PIDE por un enlace que ya
-- sabe quién es, y housekeeping CONFIRMA. Reemplaza al formulario de Google que se le
-- mandaba por WhatsApp.
--
-- Lo que ese formulario no podía hacer, y esto sí:
--
--   · No le pide el nombre ni la habitación. Eran dos de sus seis preguntas y las dos
--     eran el error fácil: quien escribía mal su cuarto no recibía su ropa. Y si el
--     huésped se cambia de cuarto, la pantalla muestra dónde está AHORA.
--   · Solo ofrece días de su estadía, y el enlace deja de servir cuando la reserva
--     termina.
--   · Le dice si su ropa vuelve el mismo día. El formulario le preguntaba la hora de
--     recolección y no le contestaba nada; el reclamo llegaba al día siguiente.
--   · Las cantidades son un número. La cuadrícula del formulario llegaba hasta 6 porque
--     es lo que da Google Forms, no porque el hotel lave de a seis.

-- Las prendas que se pueden mandar a lavar. Catálogo editable, como los servicios del
-- spa: agregar 'Chaqueta' tiene que ser una fila, no un despliegue.
--
-- Con el nombre en los dos idiomas porque la lista la lee el HUÉSPED en su página (en
-- inglés por omisión) y el PERSONAL en la suya (en español).
CREATE TABLE IF NOT EXISTS hk_prenda (
    codigo TEXT PRIMARY KEY,
    nombre TEXT NOT NULL,                  -- como lo ve el personal
    nombre_en TEXT,                        -- como lo ve el huésped
    orden INTEGER NOT NULL DEFAULT 0,      -- para que salga en el orden del formulario
    -- El precio por pieza, en CENTAVOS enteros. En coma flotante, sumar doce veces 2.10
    -- da 25.199999999999996, y ese número acaba impreso en la cuenta de un huésped.
    -- NULL = sin precio puesto todavía: al huésped se le dice «a consultar» en vez de
    -- inventarle un cero.
    precio_centavos INTEGER,
    activo INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS hk_pedido (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conf_no TEXT REFERENCES reserva(conf_no),
    -- Se copian igual que en el spa: un pedido puede entrar a mano sin reserva, y la
    -- habitación del momento es la que housekeeping necesita para ir a recoger.
    room_no TEXT,
    nombre_huesped TEXT,
    fecha TEXT NOT NULL,                   -- ISO, el día de la recolección
    hora TEXT,                             -- 'HH:MM' preferida por el huésped
    -- SOLICITADO | CONFIRMADO | RECOGIDO | ENTREGADO | CANCELADO
    -- Dos pasos más que el spa, a pedido del hotel: "¿ya se la llevaron?" y "¿ya está
    -- lista?" son dos preguntas distintas, y las dos llegaban a recepción.
    estado TEXT NOT NULL DEFAULT 'SOLICITADO',
    origen TEXT NOT NULL DEFAULT 'HUESPED',     -- HUESPED | RECEPCION
    nota_huesped TEXT,                     -- lo que escribió él
    nota_operacion TEXT,                   -- lo que anota housekeeping
    atendido_por TEXT,
    -- Cada paso con su hora. Es lo que después permite ajustar la hora tope con datos y
    -- no de memoria: cuánto tarda de verdad el circuito.
    confirmado_en TEXT,
    recogido_en TEXT,
    entregado_en TEXT,
    cancelado_motivo TEXT,
    -- Si al pedirlo la ropa alcanzaba a volver el mismo día. Se guarda lo que se le DIJO
    -- al huésped y no se recalcula: si mañana se cambia la hora tope, lo que se prometió
    -- ayer no cambia.
    mismo_dia INTEGER,
    -- La cuenta cotizada, en centavos, y el porcentaje de impuesto que se le aplicó.
    -- Los tres se guardan y no se recalculan al mostrarlos, por lo mismo que 'mismo_dia':
    -- es lo que se le prometió a esta persona ese día. Si mañana el IVA pasa a 14%, este
    -- pedido tiene que seguir diciendo 13% y el mismo monto.
    --
    -- Quedan en NULL cuando alguna prenda del pedido no tenía precio puesto: entonces la
    -- cuenta está incompleta y decir un número sería mentir.
    subtotal_centavos INTEGER,
    iva_centavos INTEGER,
    iva_porcentaje REAL,
    total_centavos INTEGER,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Lo que trae el pedido, una fila por prenda. Aparte y no en un campo de texto porque
-- así se puede contar: cuántas camisetas se lavaron este mes es una pregunta que hoy no
-- se puede contestar.
CREATE TABLE IF NOT EXISTS hk_pedido_item (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    pedido_id INTEGER NOT NULL REFERENCES hk_pedido(id) ON DELETE CASCADE,
    prenda_codigo TEXT REFERENCES hk_prenda(codigo),
    -- El nombre se COPIA al crear el pedido. Si housekeeping renombra o apaga una prenda,
    -- el pedido de la semana pasada tiene que seguir diciendo qué se recogió: es el
    -- registro de lo que se entregó, no un reflejo del catálogo de hoy.
    prenda_nombre TEXT NOT NULL,
    cantidad INTEGER NOT NULL DEFAULT 1,
    -- El precio por pieza AL MOMENTO DE PEDIR, copiado por lo mismo que el nombre: si
    -- housekeeping sube la lista el mes que viene, el pedido de la semana pasada tiene
    -- que seguir diciendo lo que se le cotizó. Un huésped que ve un total en su teléfono
    -- y otro en su cuenta no vuelve a confiar en ninguno de los dos.
    precio_centavos INTEGER
);

-- El enlace del huésped, por RESERVA y no por habitación, por lo mismo que en el spa:
-- el código del QR de la puerta no cambia nunca y le serviría al huésped siguiente.
--
-- Es un token APARTE del de spa a propósito. Compartir uno solo sería más cómodo para
-- recepción —un enlace por habitación en vez de dos— pero obligaría a tocar el spa, que
-- ya está en producción. Si se decide unificarlos, se hace después y en un solo sitio.
CREATE TABLE IF NOT EXISTS hk_enlace (
    conf_no TEXT PRIMARY KEY REFERENCES reserva(conf_no),
    token TEXT NOT NULL UNIQUE,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Memoria del propio sistema, para las migraciones que necesitan recordar algo.
--
-- La primera que la usa: qué pantallas existían la última vez que se arrancó. Sin eso
-- no hay forma de distinguir "esta pantalla es nueva" de "a este usuario le quitaron
-- esta pantalla a propósito", y una migración que no los distinga le devuelve accesos
-- que alguien decidió quitar.
CREATE TABLE IF NOT EXISTS sistema_meta (
    clave TEXT PRIMARY KEY,
    valor TEXT
);

-- ============================================================
-- COMBUSTIBLE: las boletas de solicitud del hotel
-- ============================================================
--
-- REEMPLAZA UNA BOLETA DE PAPEL que se llena a mano y se firma con lapicero. Lo que el
-- papel no puede hacer, y es la razon de traerla: sumar. Con las boletas en una carpeta,
-- «cuanto diesel se pidio en noviembre» es contar a mano hoja por hoja, asi que no se
-- cuenta nunca.
--
-- EL PDF NO SE GUARDA, SE GENERA. La boleta se arma desde estas filas cada vez que
-- alguien la baja, igual que el PDF de una orden de compra. Guardar el archivo seria
-- guardar dos veces lo mismo -- y el dia que se corrigiera una fila, el PDF guardado
-- seguiria diciendo lo de antes.
--
-- 'area' es quien la pide: transporte (la de siempre), mantenimiento (diesel) o
-- proveeduria (gasolina). CADA AREA NUMERA LAS SUYAS, por eso el UNIQUE es del par y no
-- del numero solo. Una base anterior tenia 'numero UNIQUE' a secas: la reconstruye
-- init_db._combustible_por_area, porque un UNIQUE no se puede quitar con ALTER TABLE.
CREATE TABLE IF NOT EXISTS comb_boleta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    area TEXT NOT NULL DEFAULT 'transporte',
    numero INTEGER NOT NULL,          -- el consecutivo que se lee en el papel
    fecha TEXT NOT NULL,
    solicitado_por TEXT,              -- lo que en el papel es la firma
    observaciones TEXT,
    creado_por TEXT,                  -- el usuario del sistema, aparte de la firma
    creado_en TEXT DEFAULT (datetime('now')),
    UNIQUE (area, numero)
);
CREATE INDEX IF NOT EXISTS idx_comb_fecha ON comb_boleta(fecha);

-- LOS RENGLONES. Van en su propia tabla y no en columnas de la boleta a proposito: el
-- papel trae cuatro fijos, pero el lodge escribe otros a mano cuando hace falta (en la
-- foto hay uno agregado con lapicero encima del primero). Con una columna por producto,
-- agregar uno seria cambiar el esquema.
--
-- 'cantidad' es lo que se escribe en el rengl0n, con el nombre del producto al lado --
-- «Diesel pichinga 20 gls» -- que es donde vive la medida. La suma por tipo se hace
-- agrupando por ese nombre, que es como lo lee quien llena la boleta.
CREATE TABLE IF NOT EXISTS comb_linea (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    boleta_id INTEGER NOT NULL REFERENCES comb_boleta(id) ON DELETE CASCADE,
    producto TEXT NOT NULL,           -- «Diesel pichinga 20 gls»
    cantidad REAL NOT NULL,
    orden INTEGER NOT NULL DEFAULT 0  -- para que salgan como en el papel
);
CREATE INDEX IF NOT EXISTS idx_comb_linea_bol ON comb_linea(boleta_id);

-- ============================================================
-- CONTROL DE COMBUSTIBLE: el inventario (Controles financieros)
-- ============================================================
--
-- Owner, 2026-12-30: «tome las solicitudes de transporte, mantenimiento y hacienda, haga
-- un control de inventario, haga las salidas a los departamentos (botes, planta
-- electrica, vehiculos) y refleje el inventario real disponible». Dos saldos: Hacienda
-- (Sierpe) y el Lodge. Lo registra UNA persona encargada. Ver combustible_inventario.py.
--
-- UNA SOLICITUD NO ES COMBUSTIBLE EN BODEGA. La boleta entra al inventario cuando el
-- encargado confirma que llego, y con lo que llego de verdad: si la bomba entrega menos,
-- el saldo no puede decir lo que se pidio.
CREATE TABLE IF NOT EXISTS comb_recepcion (
    boleta_id INTEGER PRIMARY KEY,    -- comb_boleta.id; sin FK: ver combustible.borrar
    estado TEXT NOT NULL,             -- 'recibida' | 'sin_ingreso'
    lugar TEXT,                       -- 'hacienda' | 'lodge' (NULL si no entro)
    fecha TEXT NOT NULL,
    por TEXT,
    nota TEXT,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- EL LIBRO DE MOVIMIENTOS. El saldo no se guarda: se suma de aqui, asi que no puede
-- quedar desacordado con lo que paso. Todo en GALONES.
--   entrada : llego una boleta (boleta_id, producto) a 'lugar'.
--   salida  : sale de 'lugar' hacia un destino (botes, planta, vehiculos, otros) y una
--             unidad (el bote, el vehiculo).
--   traslado: de 'lugar' a 'lugar_destino' (Hacienda <-> Lodge).
--   ajuste  : un conteo fisico en 'lugar'; 'contado' es lo que habia y 'galones' la
--             diferencia con lo calculado (con signo). Es lo que deja el saldo en el real.
CREATE TABLE IF NOT EXISTS comb_mov (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha TEXT NOT NULL,
    tipo TEXT NOT NULL,
    combustible TEXT NOT NULL,        -- 'diesel' | 'gasolina'
    galones REAL NOT NULL,
    lugar TEXT NOT NULL,
    lugar_destino TEXT,
    destino TEXT,
    unidad TEXT,
    boleta_id INTEGER,
    producto TEXT,
    contado REAL,
    retira TEXT,
    nota TEXT,
    creado_por TEXT,
    creado_en TEXT DEFAULT (datetime('now')),
    -- El área que registró la salida desde su pantalla; NULL = desde el Control.
    area TEXT
);
CREATE INDEX IF NOT EXISTS idx_comb_mov_fecha ON comb_mov(fecha);
CREATE INDEX IF NOT EXISTS idx_comb_mov_boleta ON comb_mov(boleta_id);

-- A QUÉ SE LE DA COMBUSTIBLE: las plantas eléctricas, los vehículos y otros equipos.
-- Lo pidió el lodge (2026-12-30): «agrega la planta eléctrica de Claro Bosque, o agrega
-- esto al catálogo para agregar más a mano o modificar algo». Se edita en Catálogo.
--
-- LOS BOTES NO VAN AQUÍ: salen del catálogo de botes, que ya es la lista del lodge.
-- LOS VEHÍCULOS SÍ, y no salen de 'transporte_terrestre': esa es la lista del trecho de
-- tierra de Drake, y agregarle un tractor lo haría aparecer como opción de traslado.
--
-- 'en_indicador' es solo de las plantas: si el diésel que va a esa planta cuenta en el
-- indicador de diésel de la planta (Utilities), que mide UN tanque. Una planta con su
-- propio tanque, como la de Claro Bosque, no se mezcla en esa cuenta.
CREATE TABLE IF NOT EXISTS comb_unidad (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    destino TEXT NOT NULL CHECK (destino IN ('planta', 'vehiculos', 'otros')),
    nombre TEXT NOT NULL,
    en_indicador INTEGER NOT NULL DEFAULT 0,
    activo INTEGER NOT NULL DEFAULT 1,
    UNIQUE (destino, nombre)
);

-- ============================================================
-- MANTENIMIENTO: los reportes de fallas del hotel
-- ============================================================
--
-- REEMPLAZA UN FORMULARIO DE GOOGLE. Los campos son los MISMOS que ya tenia ese
-- formulario, a proposito: la gente que reporta no tiene que aprender nada nuevo, y los
-- reportes viejos de la hoja se pueden traer sin inventar correspondencias.
--
-- QUIEN REPORTA NO NECESITA CUENTA. Se entra por un enlace o un QR pegado en cada area,
-- igual que la pagina de lavanderia: el mucamo que encuentra una fuga reporta desde su
-- telefono. El seguimiento y el cierre si viven dentro de la aplicacion, con permiso.
CREATE TABLE IF NOT EXISTS mant_reporte (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Lo que contesta quien reporta. Los nombres siguen las preguntas del formulario.
    reportado_por TEXT,               -- «¿Cual es su nombre?»
    fecha TEXT NOT NULL,              -- «Fecha de la solicitud»
    hora TEXT,                        -- «Hora aproximada en que se detecto»
    prioridad TEXT,                   -- «Prioridad de la solicitud»
    area TEXT,                        -- «¿En que area o ubicacion se presenta?»
    ubicacion TEXT,                   -- cabina/habitacion o ubicacion exacta
    naturaleza TEXT,                  -- «¿Cual es la naturaleza del problema o falla?»
    descripcion TEXT,                 -- que sucede, cuando empezo, cual es el impacto
    severidad INTEGER,                -- 1 minimo/estetico .. 5 grave/inoperable
    -- Y lo que pasa despues, que es lo que el formulario no podia llevar.
    estado TEXT NOT NULL DEFAULT 'Reportado',
    resolucion TEXT,                  -- que se hizo, al cerrarlo
    creado_en TEXT DEFAULT (datetime('now')),
    cerrado_en TEXT,
    cerrado_por TEXT
);
CREATE INDEX IF NOT EXISTS idx_mant_estado ON mant_reporte(estado);
CREATE INDEX IF NOT EXISTS idx_mant_fecha ON mant_reporte(fecha);

-- EL HISTORIAL: quien movio el reporte y cuando. Sin esto, «¿desde cuando esta en
-- proceso?» no tiene respuesta, y es la pregunta que se hace cuando algo lleva tres
-- semanas sin arreglarse.
CREATE TABLE IF NOT EXISTS mant_paso (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporte_id INTEGER NOT NULL REFERENCES mant_reporte(id) ON DELETE CASCADE,
    estado TEXT NOT NULL,
    nota TEXT,
    usuario TEXT,
    fecha TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_mant_paso_rep ON mant_paso(reporte_id);

-- LAS FOTOS DEL PROBLEMA. Se guardan con el mismo mecanismo que los pasaportes y las
-- pruebas de proveeduria (archivos.py), asi que no hay una tercera copia de las
-- comprobaciones de «esto es de verdad una imagen».
--
-- SE BORRAN AL CERRAR EL REPORTE. Lo pidio el lodge, para que el volumen no crezca sin
-- limite: un reporte con tres fotos son unos 2 MB, y cien reportes al mes son 200 MB al
-- año. La fila se queda con el nombre de lo que hubo, para que el historial no mienta
-- diciendo que nunca hubo foto.
CREATE TABLE IF NOT EXISTS mant_foto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reporte_id INTEGER NOT NULL REFERENCES mant_reporte(id) ON DELETE CASCADE,
    archivo TEXT,                     -- ruta relativa; NULL cuando ya se borro
    bytes INTEGER,
    titulo TEXT,
    subido_por TEXT,
    subido_en TEXT DEFAULT (datetime('now')),
    borrada_en TEXT                   -- cuando se borro el archivo del disco
);
CREATE INDEX IF NOT EXISTS idx_mant_foto_rep ON mant_foto(reporte_id);

-- Alertas de cambios de último momento
CREATE TABLE IF NOT EXISTS alerta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tipo TEXT NOT NULL, -- 'CAMBIO_ULTIMO_MOMENTO' | 'CAPACIDAD_BOTE' | 'CAPACIDAD_GUIA' | 'ENTRADA_SINAC_VENCE'
                        -- | 'RESERVA_CANCELADA' | 'CANCELACION_SOSPECHOSA' | 'CUARTO_DOBLE'
                        -- | 'TRANSPORTE_SIN_CONFIRMAR' | 'TOUR_FUERA_DE_ESTADIA'
                        -- | 'TOUR_EL_DIA_QUE_SE_VA' | 'HORA_DE_VUELO_SIN_LEER'
    referencia_id INTEGER,
    -- La reserva a la que pertenece el aviso, cuando lo regenera una fuente. Las
    -- alertas de Opera se vuelven a leer en cada ciclo, así que hay que poder borrar
    -- las de ESA reserva sin tocar las demás; 'referencia_id' no sirve porque apunta a
    -- filas con id numérico y el número de confirmación es texto.
    referencia_texto TEXT,
    mensaje TEXT NOT NULL,
    resuelto INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Itinerario de bienvenida de cada reserva.
-- Se genera automáticamente al importar el PDF y recepción puede editarlo libremente.
-- Las filas se guardan como JSON para permitir agregar, quitar y reordenar sin
-- restricciones, que es lo que necesita recepción para cambios de último momento.
CREATE TABLE IF NOT EXISTS itinerario (
    conf_no TEXT PRIMARY KEY REFERENCES reserva(conf_no),
    nombre_bienvenida TEXT,
    filas_json TEXT NOT NULL,
    editado INTEGER NOT NULL DEFAULT 0,   -- 1 si recepción lo modificó a mano
    idioma TEXT NOT NULL DEFAULT 'en',   -- idioma en que se entrega al huésped
    aviso_cambios TEXT,                   -- si la reserva cambió tras la edición
    -- Lo que el SISTEMA generó la última vez que se puso al día. Es lo que deja seguir
    -- a los tours en un itinerario editado a mano sin pisar lo escrito: lo que cambió
    -- entre esta base y lo que sale hoy es lo único que se aplica. Ver
    -- itinerario.aplicar_cambios. NULL en los itinerarios anteriores a la columna.
    filas_base_json TEXT,
    actualizado_en TEXT DEFAULT (datetime('now'))
);

-- Código fijo de cada habitación para su enlace público.
-- Se genera UNA sola vez y nunca cambia: es lo que hace que el código QR impreso
-- siga sirviendo para siempre, aunque cambie el huésped. El código aleatorio evita
-- que alguien adivine el enlace de otra habitación probando números.
CREATE TABLE IF NOT EXISTS habitacion_qr (
    room_no TEXT PRIMARY KEY,
    token TEXT NOT NULL,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Registro de publicaciones del sitio de itinerarios
CREATE TABLE IF NOT EXISTS publicacion (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    estado TEXT NOT NULL,          -- 'PENDIENTE' | 'PUBLICADO' | 'ERROR'
    detalle TEXT,
    habitaciones INTEGER,
    intentos INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now')),
    publicado_en TEXT
);

-- Qué se publicó de cada habitación, para saber si su contenido cambió desde la
-- última publicación (y así avisar cuáles quedan pendientes de publicar).
CREATE TABLE IF NOT EXISTS publicacion_habitacion (
    room_no TEXT PRIMARY KEY,
    conf_no TEXT,                  -- huésped que estaba publicado
    huella TEXT,                   -- huella del contenido publicado
    publicado_en TEXT
);

-- ---------------------------------------------------------------------------
-- Distribución de restaurantes
-- ---------------------------------------------------------------------------

-- Cambios manuales de restaurante. Solo se guarda la EXCEPCIÓN: el resto se
-- calcula al vuelo con las reglas. Afecta una sola fecha y una sola reserva.
CREATE TABLE IF NOT EXISTS restaurante_cambio (
    fecha TEXT NOT NULL,
    conf_no TEXT NOT NULL,
    comida TEXT NOT NULL,          -- 'ALMUERZO' | 'CENA'
    restaurante TEXT NOT NULL,     -- 'Terra Kitchen' | 'Bar el Bosque'
    motivo TEXT,
    -- ESTA FILA NO LA DECIDIÓ NADIE. El reparto no se guarda: se recalcula entero cada
    -- vez, así que al mover UNA habitación a mano el equilibrio se rehacía desde cero y
    -- el hueco lo llenaba otra —«de Bar el Bosque a Terra Kitchen»— sin que nadie lo
    -- pidiera. Al hacer un movimiento manual se anota dónde estaba cada quien con esta
    -- marca, y así la noche queda tal como se dejó. Ver restaurantes.fijar_el_resto.
    congelado INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now')),
    PRIMARY KEY (fecha, conf_no, comida),
    FOREIGN KEY (conf_no) REFERENCES reserva(conf_no) ON DELETE CASCADE
);

-- Asignación de los días que ya pasaron. Se congela al terminar el día para que
-- el historial de rotación no se reescriba cuando entra un PDF nuevo, y para que
-- una deuda de cena en Terra Kitchen no desaparezca sola.
CREATE TABLE IF NOT EXISTS restaurante_historico (
    fecha TEXT NOT NULL,
    conf_no TEXT NOT NULL,
    almuerzo TEXT,
    cena TEXT,
    era_entrada INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (fecha, conf_no)
);

-- Hora reservada de cada mesa para la cena. La registra el salonero.
CREATE TABLE IF NOT EXISTS restaurante_hora (
    fecha TEXT NOT NULL,
    conf_no TEXT NOT NULL,
    hora TEXT,
    PRIMARY KEY (fecha, conf_no)
);

-- QUIÉN YA VINO A COMER. Lo pidió el lodge primero para el desayuno —«poner una cajita
-- para agregar un check al lado de cada habitación para indicar que esa reserva ya
-- desayunó y el salón lleve un control»— y después para las dos cenas: «colocquemos la
-- función de los check al igual que en los total de desayunos para llevar el control de
-- quién ya vino a cenar y las reservas faltantes».
--
-- UNA SOLA TABLA PARA LAS DOS COMIDAS, con la comida en la clave. La alternativa era una
-- tabla por comida, y eso son dos esquemas, dos endpoints y dos listas que marcar: el día
-- que una aprendiera algo —quién lo marcó, deshacer, un tope— la otra se quedaría atrás.
-- Es el fallo que este sistema ya ha pagado cuatro veces, la última con la casilla NOTAS
-- escrita en dos sitios que acabaron diciendo cosas distintas.
--
-- 'comida' es DESAYUNO o CENA. ALMUERZO cabe sin tocar nada el día que lo pidan.
--
-- NO SE GUARDA EL RESTAURANTE. Una habitación cena UNA vez por noche, y dónde le toca ya
-- lo decide el reparto: guardarlo aquí sería un segundo sitio donde vive la asignación, y
-- mover una mesa de Terra Kitchen al Bosque dejaría la marca apuntando al sitio viejo.
--
-- Es un registro de lo que PASÓ, no una lista de lo que debería pasar: quién come cada
-- día se calcula de las reservas y no se guarda. Aquí solo se anota la marca, que es lo
-- único que nadie puede deducir.
--
-- POR RESERVA Y NO POR HABITACIÓN, como en todo lo demás de este sistema: el número de
-- cuarto se reutiliza y el día que cambia de huésped la marca del que se fue se le
-- quedaría puesta al que llega.
--
-- Solo existe la fila de lo marcado. Destildar BORRA la fila en vez de guardar un cero:
-- «no está marcado» y «nadie lo ha mirado» son lo mismo para el salón.
CREATE TABLE IF NOT EXISTS comida_servida (
    fecha TEXT NOT NULL,              -- ISO (2026-11-24), el día de la comida
    conf_no TEXT NOT NULL,
    comida TEXT NOT NULL,             -- DESAYUNO / ALMUERZO / CENA
    servido_en TEXT DEFAULT (datetime('now')),
    servido_por TEXT,                 -- quién lo marcó, para poder preguntarle
    PRIMARY KEY (fecha, conf_no, comida),
    FOREIGN KEY (conf_no) REFERENCES reserva(conf_no) ON DELETE CASCADE
);

-- SUSTITUIDA POR comida_servida. Se deja creada para que una base que venía marcando
-- desayunos con la versión anterior no pierda lo de hoy al arrancar la nueva: la
-- migración copia sus filas y después nadie vuelve a escribir aquí. Ver init_db.
--
-- Es un registro de lo que PASÓ, no una lista de lo que debería pasar: quién desayuna
-- cada día se calcula de las reservas (sale hoy + está en casa) y no se guarda. Aquí solo
-- se anota la marca, que es lo único que nadie puede deducir.
--
-- POR RESERVA Y NO POR HABITACIÓN, como en todo lo demás de este sistema: el número de
-- cuarto se reutiliza y el día que cambia de huésped la marca del que se fue se le
-- quedaría puesta al que llega.
--
-- Solo existe la fila de lo marcado. Destildar BORRA la fila en vez de guardar un cero:
-- «no está marcado» y «nadie lo ha mirado» son lo mismo para el salón, y con una columna
-- de sí/no habría que decidir qué significa una fila que no existe.
CREATE TABLE IF NOT EXISTS desayuno_servido (
    fecha TEXT NOT NULL,              -- ISO (2026-11-21), el día del desayuno
    conf_no TEXT NOT NULL,
    servido_en TEXT DEFAULT (datetime('now')),
    servido_por TEXT,                 -- quién lo marcó, para poder preguntarle
    PRIMARY KEY (fecha, conf_no),
    FOREIGN KEY (conf_no) REFERENCES reserva(conf_no) ON DELETE CASCADE
);

-- Log de sincronización (para el modelo offline-first Sierpe/Drake)
CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tabla TEXT NOT NULL,
    registro_id TEXT NOT NULL,
    accion TEXT NOT NULL, -- INSERT | UPDATE | DELETE
    origen_estacion TEXT, -- 'Sierpe' | 'Drake'
    version INTEGER NOT NULL,
    sincronizado INTEGER NOT NULL DEFAULT 0,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Reportes del PMS que llegaron por correo y se importaron solos.
-- Queda todo anotado, lo importado y lo rechazado: una importación automática que
-- falla en silencio es peor que no tenerla.
CREATE TABLE IF NOT EXISTS importacion_buzon (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recibido_en TEXT DEFAULT (datetime('now')),
    remitente TEXT,
    asunto TEXT,
    archivo TEXT,
    -- Huella del contenido: evita importar dos veces el mismo reporte reenviado.
    huella TEXT,
    reservas INTEGER DEFAULT 0,
    estado TEXT NOT NULL,   -- IMPORTADO | IGNORADO | REPETIDO | ERROR
    detalle TEXT
);

-- Perfiles de permisos que arma el propio hotel. Antes estaban escritos en el código,
-- así que agregar uno nuevo ("Salonero", "Housekeeping") exigía cambiar el programa.
CREATE TABLE IF NOT EXISTS perfil_permisos (
    nombre TEXT PRIMARY KEY,
    permisos_json TEXT NOT NULL,
    creado_en TEXT DEFAULT (datetime('now'))
);

-- Configuración local de esta instalación (estación, contador de versión)
CREATE TABLE IF NOT EXISTS config_estacion (
    clave TEXT PRIMARY KEY,
    valor TEXT
);

-- Celulares y computadoras que pidieron recibir notificaciones.
--
-- Cada aparato de cada persona guarda una fila: alguien con celular y computadora tiene
-- dos, y las dos son válidas. La 'endpoint' es la dirección que da el navegador para
-- llegar a ese aparato (de los servidores de Google, Apple o Mozilla, según el
-- navegador) y es la que identifica la suscripción, así que es la clave.
--
-- Las filas se borran solas cuando el servidor de notificaciones responde que ese
-- aparato ya no existe (la persona desinstaló la app o borró los datos del navegador).
-- Sin eso, la tabla se llenaría de aparatos muertos y cada aviso intentaría enviarles.
CREATE TABLE IF NOT EXISTS suscripcion_push (
    endpoint TEXT PRIMARY KEY,
    usuario_id INTEGER REFERENCES usuario(id),
    p256dh TEXT NOT NULL,          -- llave pública del aparato, para cifrarle el aviso
    auth TEXT NOT NULL,            -- secreto del aparato, parte del mismo cifrado
    aparato TEXT,                  -- para que la persona reconozca cuál es cuál
    creado_en TEXT DEFAULT (datetime('now')),
    ultimo_envio TEXT,
    fallos INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_suscripcion_usuario ON suscripcion_push (usuario_id);

-- ============================================================
-- Triggers: cada cambio en las tablas sincronizables se anota
-- automáticamente en sync_log, usando el nombre de estación
-- guardado en config_estacion (clave 'nombre_estacion').
-- ============================================================
CREATE TRIGGER IF NOT EXISTS trg_huesped_insert AFTER INSERT ON huesped
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('huesped', NEW.id, 'INSERT',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_reserva_insert AFTER INSERT ON reserva
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('reserva', NEW.conf_no, 'INSERT',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_reserva_update AFTER UPDATE ON reserva
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('reserva', NEW.conf_no, 'UPDATE',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_tour_asignado_insert AFTER INSERT ON tour_asignado
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('tour_asignado', NEW.id, 'INSERT',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_tour_asignado_update AFTER UPDATE ON tour_asignado
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('tour_asignado', NEW.id, 'UPDATE',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_entrada_sinac_insert AFTER INSERT ON entrada_sinac
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('entrada_sinac', NEW.id, 'INSERT',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_entrada_sinac_update AFTER UPDATE ON entrada_sinac
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('entrada_sinac', NEW.id, 'UPDATE',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_grupo_insert AFTER INSERT ON grupo
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('grupo', NEW.id, 'INSERT',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;

CREATE TRIGGER IF NOT EXISTS trg_grupo_update AFTER UPDATE ON grupo
BEGIN
    INSERT INTO sync_log (tabla, registro_id, accion, origen_estacion, version)
    VALUES ('grupo', NEW.id, 'UPDATE',
            (SELECT valor FROM config_estacion WHERE clave='nombre_estacion'),
            (SELECT COALESCE(MAX(version),0)+1 FROM sync_log));
END;


-- ---------------------------------------------------------------------------
-- Historial de la sincronizacion con Opera Cloud
-- ---------------------------------------------------------------------------
-- Cada ciclo deja una fila aqui. Existe porque el estado del ultimo ciclo vivia
-- SOLO en memoria: cada redespliegue de Railway lo borraba y la pantalla volvia a
-- decir "nunca ejecutado", sin manera de distinguir "esta apagada" de "el
-- contenedor reinicio hace un rato". Con eso nadie podia responder la pregunta que
-- de verdad importa -- "?sincronizo ayer?" -- ni enterarse de que llevaba tres dias
-- fallando.
--
-- No lleva disparador de sync_log a proposito: es diagnostico de ESTE servidor, no
-- un dato de la operacion que haya que sincronizar con otra estacion.
CREATE TABLE IF NOT EXISTS opera_ciclo (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Momento local en que termino el ciclo, en ISO ('2026-09-07T17:28:47').
    ocurrio_en TEXT NOT NULL,
    -- 'OK' | 'SIN_CAMBIOS' | 'SIN_CONEXION' | 'ERROR_AL_CARGAR' | 'SIN_CONFIGURAR'...
    resultado TEXT NOT NULL,
    -- 'AUTOMATICO' | 'MANUAL'. Sin esto no se puede saber si el ciclo lo disparo el
    -- reloj o alguien apretando el boton, que es justo lo que se pregunta cuando algo
    -- se ve raro.
    disparo TEXT NOT NULL DEFAULT 'AUTOMATICO',
    reservas_cargadas INTEGER NOT NULL DEFAULT 0,
    revisadas INTEGER NOT NULL DEFAULT 0,
    descartadas INTEGER NOT NULL DEFAULT 0,
    -- Si la descarga vino completa. Cuando es 0 no se cancelo ninguna reserva ausente.
    completo INTEGER,
    -- Cuanto tardo, para ver si se esta degradando.
    segundos REAL,
    -- El motivo del fallo, o los problemas secundarios de un ciclo que igual salio bien.
    detalle TEXT,
    ventana_desde TEXT,
    ventana_hasta TEXT
);

CREATE INDEX IF NOT EXISTS idx_opera_ciclo_fecha ON opera_ciclo (ocurrio_en DESC);


-- ---------------------------------------------------------------------------
-- Las notas escritas A MANO sobre la hoja de operacion
-- ---------------------------------------------------------------------------
-- Lo pidio el lodge: «que tambien sea editable en la parte de notas, ahi mismo
-- [en la previsualizacion] ... las notas escritas ahi permanecen solo ahi, no en
-- ninguna otra parte de la app».
--
-- Esa frase es la razon de que esto sea una tabla propia y no un campo mas de la
-- reserva. La columna NOTAS de la hoja la llena sola la carga de Opera -- la nota
-- de la reserva, el vuelo, el BT -- asi que escribir encima tendria dos fallos
-- callados: la siguiente importacion lo borraria, y lo escrito para UN dia saldria
-- en los otros cuatro que el huesped esta alojado. Ver backend/notas_hoja.py.
CREATE TABLE IF NOT EXISTS nota_hoja (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    -- El dia de la hoja, en ISO. Una nota es SIEMPRE de un dia concreto.
    fecha TEXT NOT NULL,
    -- Vacio = la nota del dia entero, la que va al pie de la hoja. Si no, el
    -- conf_no de la reserva: POR RESERVA Y NO POR HABITACION, porque el cuarto se
    -- reutiliza y el dia que cambia de huesped el que sale y el que entra tienen el
    -- mismo numero. Va vacio y no NULL para que el UNIQUE de abajo sirva: en SQLite
    -- dos NULL no chocan entre si, asi que con NULL cabrian catorce notas del dia.
    destino TEXT NOT NULL DEFAULT '',
    texto TEXT NOT NULL,
    -- SI LO ESCRITO SUSTITUYE A LO QUE LA HOJA YA DECIA, en vez de ir delante.
    --
    -- Lo pidio el lodge: «tambien debes habilitar poder modificar las notas ya
    -- existentes del sistema». Hasta ahora la nota a mano solo se podia AÑADIR; la que
    -- trae Opera se enseñaba en gris y no habia forma de corregirla desde la hoja.
    --
    -- Sigue sin tocar la reserva: lo que cambia es lo que SALE EN ESTA HOJA Y ESTE DIA.
    -- Escribir encima de la nota de la reserva tendria los dos fallos de siempre —la
    -- siguiente importacion lo borraria, y lo escrito para un dia saldria en los otros
    -- cuatro—, que es justo lo que esta tabla existe para evitar.
    reemplaza INTEGER NOT NULL DEFAULT 0,
    actualizado_en TEXT NOT NULL,
    actualizado_por TEXT,
    UNIQUE (fecha, destino)
);


-- ===========================================================================
-- PROVEEDURIA
-- ===========================================================================
--
-- Reemplaza la hoja de calculo del lodge («INVENTARIO CWL», 19 pestañas). De esas 19,
-- SOLO CUATRO tienen datos: el historial de movimientos, el catalogo de productos, los
-- proveedores y el plan de cuentas. Las otras quince son vistas calculadas con SUMIFS
-- sobre el historial -- las nueve «INV_<area>» son literalmente la misma formula con el
-- departamento cambiado.
--
-- Por eso aqui hay CINCO tablas y no quince: el stock no es un dato, es una resta.
--
-- Medido sobre la hoja de verdad: 11.506 movimientos del 24/06 al 24/11/2026 en 1.161
-- ordenes, 1.464 productos y 37 proveedores.

-- A quien se le compra. 'dias_pedido' y 'dias_entrega' son texto libre («Martes y
-- viernes») porque asi los escribe el lodge y porque de momento solo se leen.
CREATE TABLE IF NOT EXISTS pv_proveedor (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL UNIQUE,
    tipo_compra TEXT,
    contacto TEXT,
    correo TEXT,
    nombre_contacto TEXT,
    condicion TEXT,                   -- Credito / Contado
    dias_credito INTEGER,
    dias_pedido TEXT,
    dias_entrega TEXT,
    activo INTEGER NOT NULL DEFAULT 1,
    -- DE DONDE SALIO ESTA FICHA. Reimportar la hoja borra y recarga lo suyo; sin esta
    -- columna se llevaba por delante tambien al proveedor que alguien creo desde la
    -- pantalla. Es la misma marca que ya llevan los documentos y los niveles, y esta
    -- aqui por la misma razon: que la hoja y la aplicacion puedan convivir.
    origen TEXT NOT NULL DEFAULT 'HOJA'
);

-- El catalogo. EL CODIGO ES LA LLAVE y por eso es UNIQUE, aunque en la hoja no lo sea:
-- medido, 94 codigos repetidos de 1.464 filas. Repetido, el stock de ese producto se
-- suma dos veces y nadie lo nota. La importacion no los inventa ni los funde en
-- silencio: se quedan fuera y se listan para que proveeduria decida cual vale.
--
-- 'valor_unitario' en CENTIMOS, enteros: 395 de los 1.464 productos vienen sin precio, y
-- con decimales en coma flotante la suma de la inversion de 1.400 productos no cuadra
-- con la de cada uno. Es lo mismo que ya se hace con los precios de lavanderia.
CREATE TABLE IF NOT EXISTS pv_producto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT NOT NULL UNIQUE,
    descripcion TEXT NOT NULL,
    unidad TEXT,
    departamento TEXT,                -- F&B, BAR EL BOSQUE, ROOMS, MANTENIMIENTO...
    area TEXT,                        -- COCINA, BAR, HABITACIONES... (como lo dice la hoja)
    valor_unitario INTEGER,           -- centimos; NULL = la hoja no trae precio
    proveedor_id INTEGER REFERENCES pv_proveedor(id),
    -- EL MINIMO Y EL MAXIMO NO ESTAN AQUI: estan en pv_nivel, por (producto, bodega).
    -- Estuvieron en esta tabla y fue un error: del mismo refresco el BAR necesita 48 y
    -- el RESTAURANTE 6, asi que un solo par de numeros por producto no puede ser cierto.
    --
    -- En una base creada antes de ese cambio las dos columnas siguen existiendo, vacias.
    -- Nadie las lee ni las escribe; se dejan en vez de reconstruir la tabla, que es una
    -- operacion con mas riesgo que provecho. Si alguien las ve, lo que vale es pv_nivel.
    activo INTEGER NOT NULL DEFAULT 1,
    -- DE DONDE SALIO ESTA FICHA, igual que en pv_proveedor y por lo mismo: reimportar la
    -- hoja borraba tambien el producto creado o corregido desde la pantalla, y sus
    -- movimientos quedaban colgados de un codigo sin ficha.
    origen TEXT NOT NULL DEFAULT 'HOJA'
);
CREATE INDEX IF NOT EXISTS idx_pv_producto_depto ON pv_producto(departamento);

-- El plan de cuentas (USALI): «50000 - Cost of Sale - F&B», «Room - 60000 - Salary».
-- Se usa en las lineas de una orden de compra, que es donde el lodge lo escribe hoy.
CREATE TABLE IF NOT EXISTS pv_cuenta (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    codigo TEXT NOT NULL UNIQUE,      -- el texto completo, como se elige en la hoja
    grupo TEXT,                       -- ROOMS, F&B...
    nombre TEXT,
    detalle TEXT
);

-- LA CABECERA DE UN MOVIMIENTO DE PROVEEDURIA: una orden de compra, una orden interna,
-- un ajuste, una merma o una nota de credito. En la hoja esto no existe como fila: el
-- numero de orden se repite en cada linea del historial, con su proveedor y su fecha
-- copiados. Aqui va una vez.
--
-- EL ESTADO NO VIVE AQUI, vive en la linea. UNA ORDEN PUEDE LLEGAR A MEDIAS: medido en
-- la hoja del lodge, 25 ordenes de 1.165 traen lineas en dos estados a la vez
-- («Pendiente de Ingreso» y «Recibido»), y tocan 218 productos. Es lo normal cuando el
-- bote trae media orden y el resto queda para el viaje siguiente.
--
-- Ponerlo en la cabecera parecia mas ordenado y daba 61 productos con el stock
-- equivocado contra la propia hoja. Se descubrio comparando producto por producto; un
-- recuento global lo habria dado por bueno, porque cuadraba el 91%.
CREATE TABLE IF NOT EXISTS pv_documento (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    numero TEXT NOT NULL,
    tipo TEXT NOT NULL,               -- ORDEN DE COMPRA / ORDEN INTERNA / AJUSTE INVENTARIO / MERMA / NOTA DE CREDITO
    fecha TEXT NOT NULL,              -- ISO
    proveedor_id INTEGER REFERENCES pv_proveedor(id),
    departamento TEXT,
    solicitado_por TEXT,
    factura TEXT,
    observaciones TEXT,
    -- DE DONDE SALIO: 'HOJA' lo trajo la importacion del Excel, 'APP' lo registro
    -- alguien aqui. Es lo que permite que las dos cosas convivan mientras dure la
    -- transicion: reimportar la hoja borra y recarga LO SUYO, y no se lleva por delante
    -- la salida que el restaurante registro esta mañana.
    --
    -- Sin esto, la fase de registrar seria una trampa: se trabaja todo el dia en la
    -- aplicacion, alguien vuelve a importar la hoja «para actualizar» y el trabajo
    -- desaparece sin que nada lo diga. Es el mismo patron que ya usan traslado_extra y
    -- las amenidades, por la misma razon.
    origen TEXT NOT NULL DEFAULT 'APP',
    creado_en TEXT DEFAULT (datetime('now')),
    creado_por TEXT,
    -- El origen entra en la llave: la hoja numera sus ordenes por su cuenta y la
    -- aplicacion por la suya, asi que el numero 1200 puede existir en las dos sin que
    -- una importacion choque contra un documento registrado aqui.
    UNIQUE (tipo, numero, origen)
);
CREATE INDEX IF NOT EXISTS idx_pv_documento_fecha ON pv_documento(fecha);

-- LAS LINEAS. Esto es el libro: todo lo demas se deriva de aqui.
--
-- 'signo' es +1 (entra) o -1 (sale), y no el texto «INGRESO»/«SALIDA» de la hoja. En la
-- hoja ese texto viene escrito de dos formas -- «INGRESO» y «Ingreso», 308 filas; «SALIDA»
-- y «Salida», 73 -- y a Excel le da igual porque SUMIFS ignora mayusculas. Portado tal
-- cual a SQL, esas 381 filas desapareceran del stock sin dar ningun error. Con un signo
-- numerico el problema no puede volver.
--
-- El DEPARTAMENTO va en la linea y no solo en la cabecera, a proposito: una orden interna
-- saca de una bodega para un departamento, y el stock de la hoja se calcula por
-- departamento. Es el dato que decide de que inventario sale.
CREATE TABLE IF NOT EXISTS pv_movimiento (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    documento_id INTEGER NOT NULL REFERENCES pv_documento(id) ON DELETE CASCADE,
    codigo TEXT NOT NULL,             -- el del producto; se guarda el texto, no el id
    descripcion TEXT,                 -- como venia escrito, para los codigos huerfanos
    cantidad REAL NOT NULL,
    signo INTEGER NOT NULL,           -- +1 entra, -1 sale
    -- El ciclo que la hoja ya usa: Solicitado -> Pendiente de Ingreso -> Recibido. Va
    -- POR LINEA porque una orden llega a medias (ver pv_documento), y porque es lo que
    -- decide si una entrada cuenta como existencias: lo pedido y no llegado no es
    -- mercaderia que haya en la bodega.
    estado TEXT NOT NULL DEFAULT 'Recibido',
    departamento TEXT,
    valor_unitario INTEGER,           -- centimos AL MOMENTO de la compra, si se sabe
    cuenta_id INTEGER REFERENCES pv_cuenta(id),
    -- CUANDO Y QUIEN DIO POR RECIBIDA ESTA LINEA DESDE LA APLICACION. Vacio quiere decir
    -- que el estado lo trajo la hoja, no que no se haya recibido.
    --
    -- Hace dos cosas. La primera es que reimportar la hoja NO borre el recibo: la hoja no
    -- sabe de el --se marco aqui despues de la ultima exportacion-- y al recargarla la
    -- linea volveria a estar «en camino» y el stock de la bodega bajaria solo, sin que
    -- nada lo diga. La importacion lee estas marcas antes de borrar y las vuelve a poner.
    -- Es la misma regla que pv_nivel.origen.
    --
    -- La segunda es que la fecha de recibido no existe en ningun otro lado: la hoja
    -- guarda la de la orden y nada mas, asi que cuanto tarda un proveedor en entregar hoy
    -- no se puede saber. Desde aqui si.
    recibido_en TEXT,
    recibido_por TEXT,
    -- LO QUE LA BODEGA CONTO DE VERDAD, si no fue lo que la orden pedia. Vacio quiere
    -- decir «llego lo que decia la orden», que es el caso normal.
    --
    -- Va APARTE de 'cantidad' y no encima: lo pedido y lo llegado son dos datos
    -- distintos y los dos hacen falta. Pisando 'cantidad' se perderia contra que
    -- reclamarle al proveedor, que es justo lo que sustenta la nota de credito.
    cantidad_recibida REAL
);
CREATE INDEX IF NOT EXISTS idx_pv_movimiento_codigo ON pv_movimiento(codigo);
CREATE INDEX IF NOT EXISTS idx_pv_movimiento_doc ON pv_movimiento(documento_id);

-- LA TRAZABILIDAD DE UNA ORDEN DE COMPRA EXTERNA.
--
-- Una compra al proveedor pasa por tres manos antes de ser inventario, y hasta ahora el
-- sistema solo guardaba la ultima:
--
--   1. llega la FACTURA real y se compara con lo que se pidio
--   2. primer filtro en HACIENDA, que es donde el proveedor entrega
--   3. segundo filtro en la BODEGA del lodge, al llegar en bote -- y solo ahi entra
--      al inventario
--
-- CADA PASO ES UNA FILA AQUI, con quien lo hizo y cuando. El estado de la linea dice
-- DONDE esta; esta tabla dice COMO llego hasta ahi, y es lo que no se puede reconstruir
-- despues: quien verifico, que dia, y que encontro.
--
-- POR QUE EL PASO ES DEL DOCUMENTO Y NO DE LA LINEA. La prueba digital --la foto de lo
-- que llego, la factura-- es una sola para todo lo que se verifico de una vez. Guardada
-- por linea habria que subir la misma foto catorce veces. Que lineas entraron en cada
-- paso lo dice pv_paso_linea.
CREATE TABLE IF NOT EXISTS pv_paso (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    documento_id INTEGER NOT NULL REFERENCES pv_documento(id) ON DELETE CASCADE,
    paso TEXT NOT NULL,               -- Facturada / En Hacienda / Recibido
    fecha TEXT DEFAULT (datetime('now')),
    usuario TEXT,
    -- El numero de factura que se vio en ESE paso. Va aqui y no solo en la cabecera
    -- porque una entrega puede traer su propia factura.
    factura TEXT,
    observaciones TEXT
);
CREATE INDEX IF NOT EXISTS idx_pv_paso_doc ON pv_paso(documento_id);

-- LO QUE SE ESCRIBE A MANO EN EL «RESUMEN BRIEFING» DE UN DIA (2026-12-28): si el
-- desayuno es BUFFET o CARTA, y la nota de la tarde, que el lodge escribe porque cambia
-- («no siempre es sunset activity»). Lo demas de la ficha se calcula. Ver briefing.py.
CREATE TABLE IF NOT EXISTS briefing_dia (
    fecha TEXT PRIMARY KEY,           -- YYYY-MM-DD
    desayuno TEXT,                    -- BUFFET / CARTA; NULL = nadie lo eligio todavia
    nota TEXT,
    actualizado_por TEXT,
    actualizado_en TEXT
);

-- EL BORRADOR DE UNA ORDEN DE COMPRA que se estaba armando y no se termino. Lo pidio el
-- lodge (2026-12-28): que lo escrito no se pierda al cerrar la ventana o cambiar de
-- pantalla. No es un pv_documento a proposito: una orden «Solicitado» ya tiene numero y
-- cuenta como «en camino» en el pedido sugerido; un borrador todavia no es nada de eso.
-- 'datos' es el JSON de la ventana (proveedor, bodega, cuenta, lineas). Es de quien lo
-- empezo: cada persona ve y sigue los suyos. Se borra solo al crear la orden.
CREATE TABLE IF NOT EXISTS pv_borrador_compra (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario TEXT NOT NULL,
    datos TEXT NOT NULL,
    creado_en TEXT,
    actualizado_en TEXT
);
CREATE INDEX IF NOT EXISTS idx_pv_borrador_usuario ON pv_borrador_compra(usuario);

-- QUE LINEAS PASARON, Y CUANTO LLEGO DE CADA UNA.
--
-- 'cantidad' es lo que quien verifica CONTO, no lo que la orden pedia. Es la misma regla
-- que el ajuste de inventario: lo contado es el dato y la diferencia es una resta. Si la
-- orden pedia 10 y llegaron 9, al inventario entran 9 y la diferencia queda escrita --
-- que es lo que despues sustenta la nota de credito al proveedor.
CREATE TABLE IF NOT EXISTS pv_paso_linea (
    paso_id INTEGER NOT NULL REFERENCES pv_paso(id) ON DELETE CASCADE,
    movimiento_id INTEGER NOT NULL REFERENCES pv_movimiento(id) ON DELETE CASCADE,
    cantidad REAL,                    -- lo CONTADO en ese paso; NULL = lo que pedia
    observacion TEXT,
    PRIMARY KEY (paso_id, movimiento_id)
);

-- LA PRUEBA DIGITAL DE CADA PASO: la factura, la foto de lo que llego al muelle, la del
-- conteo en la bodega.
--
-- POR QUE HACE FALTA. Un paso sin prueba es la palabra de quien lo dio. El dia que una
-- caja no aparezca, la pregunta no va a ser «quien lo marco» --eso ya esta en pv_paso--
-- sino «que fue lo que vio»; y eso, o esta la foto, o no esta.
--
-- CUELGA DEL PASO Y NO DE LA LINEA, como pv_paso: la foto de lo que llego es una sola
-- para todo lo que se verifico de una vez. Colgada de la linea habria que subir la misma
-- foto catorce veces.
--
-- SE PUEDE ADJUNTAR DESPUES. Lo normal es subirla en el momento, pero el paso se da en
-- el muelle y a veces la senal no da; obligar a tener la foto para poder marcar el paso
-- seria hacer que alguien NO marque el paso.
CREATE TABLE IF NOT EXISTS pv_adjunto (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paso_id INTEGER NOT NULL REFERENCES pv_paso(id) ON DELETE CASCADE,
    archivo TEXT NOT NULL,            -- ruta relativa dentro de data/proveeduria
    bytes INTEGER,
    titulo TEXT,                      -- lo que escribe quien sube, para reconocerlo
    subido_por TEXT,
    subido_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pv_adjunto_paso ON pv_adjunto(paso_id);

-- COMO TERMINA LO QUE NO LLEGO.
--
-- Cuando la bodega cuenta menos de lo que la orden pedia, la diferencia queda escrita en
-- la linea (pv_movimiento.cantidad_recibida) y el inventario entra con lo contado. Lo
-- que falta por cerrar es el DINERO: la factura cobra diez y llegaron nueve.
--
-- Eso se arregla con una nota de credito que emite el proveedor, a mano y fuera de este
-- sistema -- es un documento fiscal suyo --. Aqui se anota cual fue, por cuanto, y se
-- aplica el rebajo a lo que el lodge debe por esa orden.
--
-- 'ASUMIDO' existe porque si no, la lista de reclamos crece para siempre. A veces el
-- proveedor no acredita, o la diferencia era un error del lodge: hay que poder cerrarlo
-- DICIENDO POR QUE. Una lista de pendientes que no se puede cerrar se deja de mirar, y
-- entonces no sirve ni para lo que si hay que reclamar.
--
-- NO TOCA EL INVENTARIO, y es importante: el stock ya entro con lo que la bodega conto.
-- Bajarlo otra vez aqui restaria dos veces lo mismo y dejaria la bodega en numeros que
-- nadie puede cuadrar contra lo que hay en el estante.
CREATE TABLE IF NOT EXISTS pv_credito (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    documento_id INTEGER NOT NULL REFERENCES pv_documento(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL DEFAULT 'NOTA',   -- NOTA (la emitio el proveedor) / ASUMIDO
    numero TEXT,                         -- el que trae el papel del proveedor
    fecha TEXT,
    monto INTEGER,                       -- centimos acreditados; NULL si no se sabe
    motivo TEXT,                         -- obligatorio cuando se asume sin nota
    -- La entrada que deja en la trazabilidad, para colgarle el PDF de la nota: la prueba
    -- se guarda con el mismo mecanismo que las de los demas pasos, en vez de inventar
    -- un segundo sitio donde buscar archivos.
    paso_id INTEGER REFERENCES pv_paso(id) ON DELETE SET NULL,
    registrada_por TEXT,
    registrada_en TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_pv_credito_doc ON pv_credito(documento_id);

-- CUANTO TIENE QUE HABER DE CADA PRODUCTO EN CADA BODEGA.
--
-- VA POR (PRODUCTO, BODEGA) y no por producto, porque asi esta en la hoja y porque es lo
-- cierto: del mismo refresco el BAR necesita 48 y el RESTAURANTE 6. En la hoja estos dos
-- numeros estan escritos A MANO en cada pestaña «INV_<area>» -- son las unicas columnas
-- de esas pestañas que son dato y no formula.
--
-- Medido en la hoja del lodge: 735 filas los tienen puestos (RESTAURANTE 298, BAR 275,
-- STAFF COMEDOR 87, HOUSEKEEPING 75). Las otras seis bodegas no los tienen todavia, y
-- sin ellos no hay pedido sugerido que valga: la pantalla lo dice en vez de sugerir cero.
--
-- 'minimo' es lo que hay que tener con el lodge VACIO y 'maximo' con el lodge LLENO. El
-- pedido sugerido interpola entre los dos segun la ocupacion de verdad -- que es lo unico
-- que la hoja no podia hacer, porque ahi la ocupacion es un numero escrito a mano.
CREATE TABLE IF NOT EXISTS pv_nivel (
    codigo TEXT NOT NULL,
    departamento TEXT NOT NULL,
    minimo REAL,
    maximo REAL,
    -- DE DONDE SALIO, igual que en pv_documento y por lo mismo: 'HOJA' lo trajo la
    -- importacion, 'APP' lo escribio alguien aqui. Reimportar borra y recarga LO DE LA
    -- HOJA y deja lo que alguien puso en la pantalla.
    --
    -- Sin esto, poner un minimo desde la aplicacion era trabajo que desaparecia la
    -- siguiente vez que alguien importara «para actualizar», sin que nada lo dijera.
    -- Seis de las bodegas del lodge no tienen ningun nivel en la hoja, asi que son
    -- justo las que se pondrian a mano aqui — y las que lo perderian.
    origen TEXT NOT NULL DEFAULT 'APP',
    actualizado_en TEXT,
    actualizado_por TEXT,
    PRIMARY KEY (codigo, departamento)
);

CREATE INDEX IF NOT EXISTS idx_nota_hoja_fecha ON nota_hoja (fecha);

-- CONTROLES DIARIOS FINANCIEROS (lo pidió el lodge, 2026-12-11). La plata viene de
-- FinPlan y del Daily-Ops; acá se guarda solo lo que no existe en ningún otro lado.
--
-- El costo diario de alimentos y de bebidas, que anota cocina/restaurante. El ingreso
-- del mismo día NO se guarda: se lee del Daily Report, que es la fuente. En céntimos de
-- dólar, como el resto de la plata de la app.
CREATE TABLE IF NOT EXISTS controles_fin_costo_ayb (
    fecha TEXT PRIMARY KEY,
    costo_food INTEGER,               -- céntimos USD; NULL = todavía no se anotó
    costo_bev INTEGER,                -- céntimos USD
    nota TEXT,
    actualizado_por TEXT,
    actualizado_en TEXT
);

-- La categoría corregida a mano de un artículo de A&B (owner, 2026-12-16). La categoría
-- normal sale de reglas por nombre (costo_ayb.py); acá va solo lo que alguien cambió.
CREATE TABLE IF NOT EXISTS controles_fin_categoria (
    tipo TEXT NOT NULL,               -- 'food' | 'bev'
    articulo TEXT NOT NULL,           -- como lo trae el mayor, en mayúsculas y sin acentos
    categoria TEXT NOT NULL,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (tipo, articulo)
);

-- La nota de un día en la comida de empleados (tipo 'emp'). La de A&B vive con su costo.
CREATE TABLE IF NOT EXISTS controles_fin_nota_dia (
    tipo TEXT NOT NULL,
    fecha TEXT NOT NULL,
    nota TEXT,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (tipo, fecha)
);

-- Qué departamentos de FinPlan ve cada usuario en la pantalla. Quien administra
-- usuarios los ve todos sin estar acá.
CREATE TABLE IF NOT EXISTS controles_fin_area (
    usuario_id INTEGER NOT NULL REFERENCES usuario(id) ON DELETE CASCADE,
    dept TEXT NOT NULL,
    PRIMARY KEY (usuario_id, dept)
);

-- Las cuentas que NO cuentan para un departamento (owner, 2026-12-15: «no todos los GL
-- cuentan para cada departamento… hay unos que vienen en automático; necesito poder
-- escoger para cada departamento cuáles son sus cuentas», con check o uncheck).
-- Se guardan las DESMARCADAS: una cuenta nueva que aparezca en el mayor se ve sola,
-- para que un gasto nuevo nunca quede escondido sin que alguien lo decida.
-- Una cuenta acá no la ve el gerente y no suma en los totales ni en el Resumen.
-- Comentarios de fin de mes de cada departamento (owner, 2026-12-15): dos apartados,
-- OPEX y Overtime. Las preguntas guía viven en la pantalla como texto de ayuda: acá se
-- guarda solo la respuesta, para que las preguntas no queden impresas.
CREATE TABLE IF NOT EXISTS controles_fin_comentario (
    dept TEXT NOT NULL,
    anio INTEGER NOT NULL,
    mes INTEGER NOT NULL,
    seccion TEXT NOT NULL,            -- 'opex' | 'overtime'
    texto TEXT NOT NULL,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (dept, anio, mes, seccion)
);

-- A qué departamento y cuenta de FinPlan va cada pedido de Proveeduría (owner,
-- 2026-12-15: «en checkbook una línea que diga pedidos: contabilidad más pedidos igual
-- al total de la cuenta, y se compara contra el forecast»). La orden trae la bodega y
-- una cuenta USALI de la hoja («50000 - Cost of Sale - F&B»), no la cuenta del mayor.
-- cuenta_pv '*' = cualquier cuenta de esa bodega. dept '' = no va al Checkbook.
CREATE TABLE IF NOT EXISTS controles_fin_pedido_mapa (
    bodega TEXT NOT NULL,
    cuenta_pv TEXT NOT NULL,
    dept TEXT NOT NULL,
    cuenta TEXT NOT NULL,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (bodega, cuenta_pv)
);

CREATE TABLE IF NOT EXISTS controles_fin_cuenta_oculta (
    dept TEXT NOT NULL,
    cuenta TEXT NOT NULL,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (dept, cuenta)
);

-- Lo que el Daily Report dice de cada día (ingreso de alimentos y bebidas, habitaciones
-- comp), guardado para no volver a pedirlo: el Daily-Ops arma el reporte entero por
-- cada día que se le pide (~0,6 s cada uno) y en paralelo se traba. Un día ya cargado
-- y con más de tres días de viejo no se vuelve a pedir. En céntimos USD.
CREATE TABLE IF NOT EXISTS controles_fin_ingreso_dia (
    fecha TEXT PRIMARY KEY,
    ingreso_food INTEGER, ingreso_bev INTEGER, ingreso_misc INTEGER,
    comps_hab REAL, comps_pax REAL,
    cargado INTEGER NOT NULL DEFAULT 0,  -- el Daily Report de ese día ya estaba cargado
    leido_en TEXT                        -- cuándo se le pidió al Daily-Ops (UTC)
);

-- ============================================================
-- INDICADORES DIARIOS POR DEPARTAMENTO (Controles diarios financieros)
-- ============================================================
-- Owner, 2026-12-12. Ver backend/indicadores.py.
--
-- Kilos lavados por día y por departamento (Rooms, Villas, A&B, Spa, uniformes,
-- huéspedes, Tours, Transporte, Cafetería). Los anota Lavandería.
CREATE TABLE IF NOT EXISTS controles_fin_kilos (
    fecha TEXT NOT NULL,
    area TEXT NOT NULL,
    kilos REAL NOT NULL,
    actualizado_por TEXT,
    actualizado_en TEXT,
    PRIMARY KEY (fecha, area)
);

-- Lectura diaria del tanque de diésel de la planta, en litros. Lo comprado sale de
-- las boletas de combustible; el consumo es la diferencia entre lecturas.
CREATE TABLE IF NOT EXISTS controles_fin_tanque (
    fecha TEXT PRIMARY KEY,
    litros REAL NOT NULL,
    nota TEXT,
    actualizado_por TEXT,
    actualizado_en TEXT
);

-- Foto diaria del estado de housekeeping que da Opera: la primera lectura del día
-- (la carga de trabajo de la mañana) y la última. JSON con la cuenta y los cuartos
-- (número, estado, sección): sin datos de huéspedes.
CREATE TABLE IF NOT EXISTS controles_fin_hk_dia (
    fecha TEXT PRIMARY KEY,
    primera TEXT NOT NULL,
    ultima TEXT NOT NULL,
    primera_en TEXT,
    ultima_en TEXT
);
