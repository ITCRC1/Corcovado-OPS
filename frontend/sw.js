/* Programa de servicio: lo que convierte el sistema en una app instalable.
 *
 * Dos cosas hace, y ninguna más — a propósito:
 *
 *  1. Que la app ABRA sin señal. En el lodge el internet se cae, y alguien mirando la
 *     agenda del día en el muelle no debería quedarse con la pantalla en blanco.
 *  2. Que arranque rápido, sirviendo las fuentes y las fotos desde el teléfono.
 *
 * Lo que NO hace: guardar cambios sin señal. Si no hay internet se puede consultar lo
 * último visto, pero para modificar hay que estar conectado. Encolar cambios y
 * sincronizarlos después es otro problema, y hacerlo a medias sería peor que no hacerlo.
 *
 * Sobre la estrategia, que es donde se equivocan estas cosas: el HTML y los datos van
 * SIEMPRE a la red primero, y solo se cae al teléfono si la red falla. Así un despliegue
 * nuevo se ve de inmediato — guardar el HTML sería repetir el problema de la "versión
 * vieja" que ya nos costó una tarde. Las fuentes y las imágenes sí van al revés: se
 * sirven del teléfono, porque pesan y no cambian.
 */

// Se sube el número cuando cambia lo que este archivo hace, no en cada despliegue: al
// activarse, borra todas las copias guardadas que no empiecen por esta versión. Se subió
// a v2 al agregarle el manejo de avisos, para que ningún teléfono se quede con la copia
// anterior de la pantalla.
// Se sube a v3 al agregar las fotos de pasaporte: cambia la ESTRATEGIA —pasan a servirse
// del teléfono primero— y un teléfono que se quedara con la copia anterior del programa
// las seguiría pidiendo a la red, que es justo lo que no sirve en el puesto del parque.
// Se sube a v4 al agregar los tiquetes del SINAC: son archivos nuevos que también tienen
// que servirse del teléfono, y un teléfono que se quedara con la copia anterior del
// programa los seguiría pidiendo a la red — que es justo lo que no hay en el parque.
const VERSION = "cwl-v4";
const CACHE_ESTATICO = `${VERSION}-estatico`;   // fuentes, imágenes, iconos
const CACHE_PAGINAS = `${VERSION}-paginas`;     // el HTML y las respuestas de datos

// Lo mínimo para que la app abra sin señal la primera vez.
const BASE = ["/", "/manifest.webmanifest", "/assets/logo_blanco.png", "/assets/icono-192.png"];

self.addEventListener("install", (evento) => {
  evento.waitUntil(
    caches.open(CACHE_PAGINAS)
      .then((c) => c.addAll(BASE).catch(() => {}))   // si algo falla, no se aborta la instalación
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (evento) => {
  evento.waitUntil(
    caches.keys()
      .then((claves) => Promise.all(
        claves.filter((k) => !k.startsWith(VERSION)).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function esEstatico(url) {
  return url.pathname.startsWith("/assets/")
      || esFotoDePasaporte(url)
      || esTiqueteDelSinac(url);
}

// EL TIQUETE DEL SINAC TAMPOCO CAMBIA NUNCA, por lo mismo que la foto del pasaporte: al
// volver a subirlo se guarda como otra fila, con otro número y otra dirección. Y hace
// falta por lo mismo: el guardaparques lo pide en el puesto del parque, donde no hay
// señal, así que solo se puede enseñar si sus bytes ya están en el teléfono.
function esTiqueteDelSinac(url) {
  return /^\/api\/tiquetes-sinac\/\d+\/archivo$/.test(url.pathname);
}

// LA FOTO DE UN PASAPORTE NO CAMBIA NUNCA. Al volver a tomarla se guarda como otra foto,
// con otro número y otra dirección, así que esta se sirve del teléfono sin preguntarle a
// la red — igual que las fuentes y las imágenes.
//
// No es una optimización: es lo que hace que el guía pueda enseñar el pasaporte en el
// puesto del parque. La pantalla las pide calladamente mientras hay señal en el lodge;
// con la estrategia normal —red primero— se volverían a bajar en cada vuelta y gastarían
// los megas del lodge para acabar con la misma copia.
function esFotoDePasaporte(url) {
  return /^\/api\/pasaportes\/\d+\/imagen$/.test(url.pathname);
}

// No tiene sentido guardar estas: son de un momento concreto.
function noGuardar(url) {
  return url.pathname === "/api/cambios"
      || url.pathname === "/api/version"
      || url.pathname.startsWith("/api/auth/")
      // El estado de los avisos cambia cuando se configuran las llaves en el servidor.
      // Guardado, un teléfono podría seguir mostrando "no están configurados" días
      // después de que sí lo estén, sin forma de que se entere.
      || url.pathname.startsWith("/api/avisos/")
      || url.pathname.startsWith("/api/export/")    // descargas, van siempre a la red
      // Los respaldos TAMPOCO: son un ZIP de cientos de megas, y guardarlo llenaría el
      // almacenamiento del teléfono con una copia vieja que nadie va a volver a abrir.
      || url.pathname.startsWith("/api/respaldo/")
      // Los números del Budget y del food cost: son del negocio y cambian cada viernes
      // con el Pre-Cierre. No se dejan guardados en el teléfono.
      || url.pathname.startsWith("/api/controles-fin/");
}

self.addEventListener("fetch", (evento) => {
  const peticion = evento.request;
  if (peticion.method !== "GET") return;            // guardar cambios siempre va a la red
  const url = new URL(peticion.url);
  if (url.origin !== self.location.origin) return;  // nada de otros sitios

  // Fuentes e imágenes: del teléfono primero, y se guardan la primera vez.
  if (esEstatico(url)) {
    evento.respondWith(
      caches.match(peticion).then((guardada) => guardada || fetch(peticion).then((res) => {
        if (res.ok) caches.open(CACHE_ESTATICO).then((c) => c.put(peticion, res.clone()));
        return res;
      }))
    );
    return;
  }

  if (noGuardar(url)) return;

  // HTML y datos: la red manda; el teléfono es el respaldo cuando no hay señal.
  evento.respondWith(
    fetch(peticion)
      .then((res) => {
        if (res.ok) {
          const copia = res.clone();
          caches.open(CACHE_PAGINAS).then((c) => c.put(peticion, copia));
        }
        return res;
      })
      .catch(() => caches.match(peticion).then((guardada) => guardada || (
        // Sin señal y sin copia: si pedían una pantalla, se les da la app guardada.
        peticion.mode === "navigate" ? caches.match("/") : undefined
      )))
  );
});

/* ---------- Avisos al celular ----------
 *
 * El aviso llega aquí aunque la app esté cerrada: es la única forma de que un
 * requerimiento nuevo llegue a un teléfono que está en el bolsillo.
 *
 * En iPhone esto solo funciona si la app está agregada a la pantalla de inicio. En una
 * pestaña de Safari, Apple no entrega nada. En Android funciona igual desde el navegador.
 *
 * La 'etiqueta' agrupa: dos avisos con la misma se reemplazan en vez de apilarse, así el
 * repaso de la mañana no deja siete notificaciones viejas encima.
 */
self.addEventListener("push", (evento) => {
  let d = {};
  try {
    d = evento.data ? evento.data.json() : {};
  } catch (e) {
    // Si el aviso llega con algo que no se entiende, se muestra algo antes que nada:
    // una notificación en blanco es mejor que un aviso perdido en silencio.
    d = { titulo: "Corcovado", cuerpo: "Hay algo nuevo en el sistema." };
  }
  evento.waitUntil(
    self.registration.showNotification(d.titulo || "Corcovado", {
      body: d.cuerpo || "",
      icon: "/assets/icono-192.png",
      badge: "/assets/icono-192.png",
      tag: d.etiqueta || "corcovado",
      renotify: true,
      data: { pantalla: d.pantalla, ...(d.datos || {}) },
    })
  );
});

self.addEventListener("notificationclick", (evento) => {
  evento.notification.close();
  const pantalla = (evento.notification.data || {}).pantalla;
  const destino = pantalla !== undefined && pantalla !== null
    ? `/?pantalla=${pantalla}` : "/";
  evento.waitUntil(
    // Si el sistema ya está abierto en alguna ventana, se usa esa en vez de abrir otra:
    // dos pestañas del mismo sistema abiertas es justo lo que confunde a la gente.
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((abiertas) => {
      for (const c of abiertas) {
        if (c.url.includes(self.location.origin)) {
          c.focus();
          if (pantalla !== undefined && pantalla !== null && "postMessage" in c) {
            c.postMessage({ tipo: "ir-a-pantalla", pantalla });
          }
          return;
        }
      }
      return self.clients.openWindow(destino);
    })
  );
});
