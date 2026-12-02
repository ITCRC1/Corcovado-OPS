function config() { return {app: "___URL___", llave: "___LLAVE___"}; }

// ARRIBA DEL TODO Y EN UNA SOLA LÍNEA, a propósito. Es lo único del archivo que lleva un
// valor escrito, así que es lo único que puede llegar mal. Puesta en la línea 1, si algo
// se estropeó al copiar, Google señala la línea 1 y se ve entera de un vistazo — en vez
// de señalar una línea 40 que obliga a buscar. Con comillas dobles porque son las que
// menos se convierten solas en comillas tipográficas al pasar por un portapapeles.

/**
 * CORCOVADO WILDERNESS LODGE
 * Envío automático de las órdenes de compra, con el PDF adjunto.
 *
 * QUÉ ES ESTO. Es el reemplazo del script que vivía dentro de la hoja de Excel. Hace lo
 * mismo que hacía aquel —manda la orden al correo de proveeduría y al del proveedor, con
 * el PDF adjunto— pero tomando las órdenes de la aplicación en vez de la hoja.
 *
 * POR QUÉ TIENE QUE VIVIR AQUÍ Y NO EN EL SERVIDOR. Para mandar un correo hace falta una
 * sesión de correo. La hoja la tenía porque corría dentro de la cuenta de Google del
 * lodge. El servidor de la aplicación no la tiene, y dársela significaría guardarle la
 * contraseña de una cuenta del lodge. Así no hace falta ninguna contraseña: Google
 * autoriza este script una sola vez, con un clic, y el correo sale de esta cuenta.
 *
 * CÓMO SE INSTALA (una sola vez, unos tres minutos):
 *   1. Entrar a script.google.com con una cuenta de Google del lodge y crear un proyecto
 *      nuevo.
 *   2. VACIAR EL EDITOR ANTES DE PEGAR. Google abre con un «function myFunction() {}» ya
 *      escrito: clic adentro, Ctrl+A, Supr, y mirar que quede en blanco. Si este código
 *      cae DENTRO de esa función en vez de reemplazarla, Google dice «SyntaxError:
 *      Unexpected token 'var'» y no se instala.
 *   3. Pegar TODO este archivo y guardar con Ctrl+S. Hay que guardar antes del paso
 *      siguiente, si no el menú de funciones sale vacío.
 *   4. Arriba, elegir la función «instalar» y darle a ▷ Ejecutar.
 *   5. Google pregunta si se le da permiso para mandar correos. El botón que hace falta
 *      está escondido: «Revisar permisos» → elegir la cuenta → sale «Google no ha
 *      verificado esta aplicación» → «Configuración avanzada» (letra chica, abajo a la
 *      izquierda) → «Ir a (nombre del proyecto) (no seguro)» → «Permitir». Ese «no
 *      seguro» es porque el script lo hicieron ustedes y no está publicado en la tienda
 *      de Google; es lo normal para un script propio.
 *   6. Listo. De ahí en adelante revisa cada 5 minutos y manda lo que haya.
 *
 * PARA PROBARLO sin esperar: elegir la función «mandarOrdenesPendientes» y darle ▷.
 */

// La dirección de la aplicación y la llave para pedirle las órdenes están arriba del
// todo, en config(). La llave NO es una contraseña de correo: solo sirve para leer las
// órdenes que faltan por mandar y marcarlas como mandadas. Se cambia desde la aplicación.


function instalar() {
  // Deja un solo disparador aunque se corra «instalar» varias veces: con dos instalados,
  // cada orden saldría dos veces.
  var puestos = ScriptApp.getProjectTriggers();
  for (var i = 0; i < puestos.length; i++) {
    if (puestos[i].getHandlerFunction() === 'mandarOrdenesPendientes') {
      ScriptApp.deleteTrigger(puestos[i]);
    }
  }
  ScriptApp.newTrigger('mandarOrdenesPendientes').timeBased().everyMinutes(5).create();
  mandarOrdenesPendientes();
  Logger.log('Instalado. Revisa cada 5 minutos.');
}


function mandarOrdenesPendientes() {
  // Primero los avisos que quedaron a medias: ver avisarQueSeMando().
  reintentarAvisos();

  var respuesta = pedir('/api/proveeduria/correo/pendientes?token=', 'get', null);
  if (!respuesta) { return; }

  var ordenes = JSON.parse(respuesta).ordenes || [];
  if (!ordenes.length) { return; }

  // EL LÍMITE DIARIO DE GMAIL es real —100 correos al día en una cuenta normal— y
  // sobrepasarlo no devuelve un error claro, sino correos que no llegan. Mejor parar y
  // que queden pendientes para mañana, que es exactamente lo que hará la próxima corrida.
  var quedan = MailApp.getRemainingDailyQuota();

  for (var i = 0; i < ordenes.length; i++) {
    var o = ordenes[i];
    if (!o.para || !o.para.length) {
      Logger.log('Orden ' + o.numero + ': sin destinatario, no se manda.');
      continue;
    }
    if (quedan <= 0) {
      Logger.log('Se acabó la cuota diaria de Gmail. Lo que falta sale mañana.');
      return;
    }

    // SE ANOTA ANTES DE MANDAR, no después. Si el correo sale y el aviso de vuelta falla
    // —se cayó el internet justo ahí—, la próxima corrida volvería a encontrar la orden
    // como pendiente y el proveedor recibiría el mismo pedido dos veces. Anotado aquí, la
    // próxima corrida solo reintenta el aviso.
    anotarPendienteDeAviso(o.id);

    var pdf = Utilities.newBlob(
      Utilities.base64Decode(o.pdf), 'application/pdf', o.archivo);
    try {
      MailApp.sendEmail(o.para.join(','), o.asunto, o.cuerpo, {attachments: [pdf]});
      quedan = quedan - 1;
    } catch (e) {
      // No salió: se borra la anotación para que la próxima corrida sí lo intente.
      olvidarPendienteDeAviso(o.id);
      Logger.log('Orden ' + o.numero + ' no se pudo mandar: ' + e.message);
      continue;
    }
    avisarQueSeMando(o.id, o.para.join(', '));
  }
}


// ---------------------------------------------------------------------------
// Hablar con la aplicación
// ---------------------------------------------------------------------------

function pedir(ruta, metodo, cuerpo) {
  var opciones = {method: metodo, muteHttpExceptions: true};
  if (cuerpo) {
    opciones.contentType = 'application/json';
    opciones.payload = JSON.stringify(cuerpo);
  }
  var c = config();
  var r;
  try {
    r = UrlFetchApp.fetch(c.app + ruta + encodeURIComponent(c.llave), opciones);
  } catch (e) {
    Logger.log('No se pudo hablar con la aplicación: ' + e.message);
    return null;
  }
  if (r.getResponseCode() === 403) {
    Logger.log('La llave no es válida. Sacá la nueva de la aplicación, en Usuarios.');
    return null;
  }
  if (r.getResponseCode() !== 200) {
    Logger.log('La aplicación respondió ' + r.getResponseCode() + ': ' + r.getContentText());
    return null;
  }
  return r.getContentText();
}


function avisarQueSeMando(id, aQuien) {
  var ok = pedir('/api/proveeduria/correo/enviado?token=', 'post',
                 {id: id, ok: true, detalle: 'Enviada a ' + aQuien});
  if (ok) { olvidarPendienteDeAviso(id); }
}


function reintentarAvisos() {
  var lista = leerPendientesDeAviso();
  for (var i = 0; i < lista.length; i++) {
    avisarQueSeMando(lista[i], 'destinatarios de la orden');
  }
}


// ---------------------------------------------------------------------------
// La libreta de «esto ya salió pero falta avisarlo»
// ---------------------------------------------------------------------------
// Vive en el script y no en la aplicación a propósito: es justamente para cuando no se
// puede hablar con la aplicación.

function leerPendientesDeAviso() {
  var crudo = PropertiesService.getScriptProperties().getProperty('pendientes_de_aviso');
  return crudo ? JSON.parse(crudo) : [];
}

function anotarPendienteDeAviso(id) {
  var lista = leerPendientesDeAviso();
  if (lista.indexOf(id) === -1) { lista.push(id); }
  PropertiesService.getScriptProperties()
    .setProperty('pendientes_de_aviso', JSON.stringify(lista));
}

function olvidarPendienteDeAviso(id) {
  var lista = leerPendientesDeAviso();
  var quedan = [];
  for (var i = 0; i < lista.length; i++) {
    if (lista[i] !== id) { quedan.push(lista[i]); }
  }
  PropertiesService.getScriptProperties()
    .setProperty('pendientes_de_aviso', JSON.stringify(quedan));
}
