"""El formulario de mantenimiento que abre el QR. Una sola pantalla, sin cuenta.

POR QUÉ UNA PÁGINA APARTE Y NO LA APLICACIÓN. Quien reporta una fuga es el mucamo que la
encontró, a las once de la noche, desde su teléfono. No tiene usuario, y no debería
necesitarlo: pedirle uno consigue que la fuga no exista para nadie. Es la misma decisión
que la página de lavandería del huésped, y se parece a propósito.

SE PARECE AL FORMULARIO DE GOOGLE QUE REEMPLAZA. Las preguntas son las mismas y en el
mismo orden: quien ya lo usaba no tiene que aprender nada, y lo único que cambia es que
ahora el reporte entra a la aplicación en vez de a una hoja que nadie mira.

LA PÁGINA SE ESCRIBE AQUÍ Y NO EN UN ARCHIVO SUELTO porque es una sola pantalla y vive
con su endpoint. Es lo mismo que hace hk_pagina.py.
"""
import html as _html


def html(token):
    """La página entera. `token` es el del enlace, y viaja en cada llamada."""
    t = _html.escape(str(token or ""), quote=True)
    return _PAGINA.replace("___TOKEN___", t)


_PAGINA = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Reportar a mantenimiento</title>
<style>
  :root {
    --fondo: #F7F6F3; --papel: #FFFFFF; --tinta: #23201C; --suave: #6B655C;
    --borde: #E2DED7; --verde: #2C4A3E; --alarma: #A8432F; --alarma-fondo: #FBECE8;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --fondo: #17150F; --papel: #211E18; --tinta: #F0ECE4; --suave: #A8A196;
      --borde: #37322A; --verde: #7FB69B; --alarma: #E8A08F; --alarma-fondo: #3A241F;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--fondo); color: var(--tinta);
    font: 16px/1.5 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    padding: 16px; padding-bottom: 40px;
  }
  .caja { max-width: 560px; margin: 0 auto; }
  h1 { font-size: 21px; margin: 4px 0 2px; }
  .sub { color: var(--suave); font-size: 13.5px; margin: 0 0 18px; }
  label { display: block; margin: 0 0 14px; font-size: 13.5px; color: var(--suave); }
  .pide::after { content: " *"; color: var(--alarma); }
  input, select, textarea {
    display: block; width: 100%; margin-top: 5px; padding: 10px 11px;
    font: inherit; font-size: 16px;   /* 16px evita que el iPhone haga zoom al tocar */
    color: var(--tinta); background: var(--papel);
    border: 1px solid var(--borde); border-radius: 9px;
  }
  textarea { min-height: 96px; resize: vertical; }
  .ayuda { font-size: 12px; color: var(--suave); margin-top: 4px; }
  .fila { display: flex; gap: 10px; }
  .fila > * { flex: 1; min-width: 0; }
  .foto {
    display: inline-block; padding: 11px 15px; border: 1px dashed var(--borde);
    border-radius: 9px; background: var(--papel); cursor: pointer; font-size: 14.5px;
  }
  .miniaturas { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 9px; }
  .miniaturas img {
    width: 74px; height: 74px; object-fit: cover; border-radius: 8px;
    border: 1px solid var(--borde);
  }
  button.enviar {
    width: 100%; padding: 15px; margin-top: 8px; font: inherit; font-size: 16.5px;
    font-weight: 600; color: #fff; background: var(--verde);
    border: 0; border-radius: 11px; cursor: pointer;
  }
  button.enviar:disabled { opacity: .55; }
  .aviso {
    background: var(--alarma-fondo); color: var(--alarma); border-radius: 9px;
    padding: 11px 13px; font-size: 14px; margin: 0 0 14px;
  }
  .listo { text-align: center; padding: 38px 10px; }
  .listo .tic { font-size: 52px; line-height: 1; }
  .listo h2 { margin: 14px 0 6px; font-size: 20px; }
  .listo p { color: var(--suave); margin: 0 0 22px; }
  .otra {
    padding: 12px 20px; font: inherit; font-size: 15px; background: var(--papel);
    color: var(--tinta); border: 1px solid var(--borde); border-radius: 10px;
    cursor: pointer;
  }
</style>
</head>
<body>
<div class="caja" id="caja">
  <h1>Reportar a mantenimiento</h1>
  <p class="sub">Contá qué pasa y dónde. Si podés, sacale una foto.</p>

  <div id="error" class="aviso" style="display:none;"></div>

  <label>¿Cuál es su nombre?
    <input id="nombre" autocomplete="name" placeholder="para poder preguntarte si hace falta">
  </label>

  <div class="fila">
    <label>Fecha de la solicitud
      <input id="fecha" type="date">
    </label>
    <label>Hora en que lo detectó
      <input id="hora" type="time">
    </label>
  </div>

  <label>Prioridad de la solicitud
    <select id="prioridad"></select>
  </label>

  <label class="pide">¿En qué área o ubicación se presenta el problema?
    <input id="area" list="l-areas" placeholder="escribí o elegí">
    <datalist id="l-areas"></datalist>
  </label>

  <label>Número de cabina/habitación o ubicación exacta
    <input id="ubicacion" placeholder="si aplica">
    <span class="ayuda">Mientras más exacto, menos vueltas da quien va a arreglarlo.</span>
  </label>

  <label>¿Cuál es la naturaleza del problema o falla?
    <input id="naturaleza" list="l-naturalezas" placeholder="escribí o elegí">
    <datalist id="l-naturalezas"></datalist>
  </label>

  <label class="pide">Describa brevemente el problema
    <textarea id="descripcion"
      placeholder="¿Qué sucede? ¿Cuándo empezó? ¿Cuál es el impacto?"></textarea>
  </label>

  <label>Severidad del daño
    <select id="severidad">
      <option value="">— sin estimar —</option>
      <option value="1">1 · Mínimo / estético</option>
      <option value="2">2</option>
      <option value="3">3</option>
      <option value="4">4</option>
      <option value="5">5 · Grave / inoperable</option>
    </select>
  </label>

  <label>Fotografía o evidencia del problema
    <span style="display:block;margin-top:5px;">
      <!-- LA CÁMARA DEL TELÉFONO DIRECTAMENTE. 'capture' abre la que la persona ya sabe
           usar: funciona igual en iPhone y Android y no se rompe si el navegador le
           niega el permiso de cámara a la página. -->
      <label class="foto">📷 Tomar foto
        <input type="file" accept="image/*" capture="environment"
               style="display:none;" onchange="sumarFoto(this)">
      </label>
      <label class="foto">Elegir una
        <input type="file" accept="image/*" multiple
               style="display:none;" onchange="sumarFoto(this)">
      </label>
    </span>
    <span class="ayuda">Opcional, pero ayuda mucho. Podés poner varias.</span>
    <span class="miniaturas" id="miniaturas"></span>
  </label>

  <button class="enviar" id="enviar" onclick="enviar()">Enviar reporte</button>
</div>

<script>
const TOKEN = "___TOKEN___";
const FOTOS = [];

// Las fotos se juntan en una lista y no se leen del campo al final: la cámara reemplaza
// el contenido del campo en cada disparo, así que un problema de dos fotos perdía la
// primera.
function sumarFoto(campo) {
  for (const f of campo.files) FOTOS.push(f);
  campo.value = "";
  pintarMiniaturas();
}

function pintarMiniaturas() {
  const caja = document.getElementById("miniaturas");
  caja.innerHTML = "";
  FOTOS.forEach((f, i) => {
    const img = document.createElement("img");
    img.src = URL.createObjectURL(f);
    img.title = "Tocar para quitar";
    img.onclick = () => { FOTOS.splice(i, 1); pintarMiniaturas(); };
    caja.appendChild(img);
  });
}

function mostrarError(texto) {
  const caja = document.getElementById("error");
  caja.textContent = texto;
  caja.style.display = texto ? "block" : "none";
  if (texto) window.scrollTo({ top: 0, behavior: "smooth" });
}

// LA FOTO SE ACHICA ANTES DE SUBIRLA. Un teléfono de hoy saca fotos de 4 MB, y en el
// internet del lodge eso es una subida que no termina — y un reporte que no termina de
// subirse es un reporte que no existe. 1600 px alcanza de sobra para ver una gotera.
function achicar(archivo) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => {
      const max = 1600;
      const escala = Math.min(1, max / Math.max(img.width, img.height));
      const lienzo = document.createElement("canvas");
      lienzo.width = Math.round(img.width * escala);
      lienzo.height = Math.round(img.height * escala);
      lienzo.getContext("2d").drawImage(img, 0, 0, lienzo.width, lienzo.height);
      lienzo.toBlob(b => resolve(b || archivo), "image/jpeg", 0.82);
      URL.revokeObjectURL(img.src);
    };
    // Si el navegador no puede leerla, se sube tal cual: vale más una foto grande que
    // ninguna.
    img.onerror = () => resolve(archivo);
    img.src = URL.createObjectURL(archivo);
  });
}

async function cargarCampos() {
  document.getElementById("fecha").value = new Date().toISOString().slice(0, 10);
  const ahora = new Date();
  document.getElementById("hora").value =
    String(ahora.getHours()).padStart(2, "0") + ":" +
    String(ahora.getMinutes()).padStart(2, "0");
  try {
    const res = await fetch(`/api/mantenimiento/publico/campos?token=${TOKEN}`);
    if (!res.ok) return;
    const d = await res.json();
    const pri = document.getElementById("prioridad");
    pri.innerHTML = (d.prioridades || []).map(
      p => `<option value="${p}"${p === "Media" ? " selected" : ""}>${p}</option>`).join("");
    document.getElementById("l-areas").innerHTML =
      (d.areas || []).map(a => `<option value="${a}">`).join("");
    document.getElementById("l-naturalezas").innerHTML =
      (d.naturalezas || []).map(n => `<option value="${n}">`).join("");
  } catch (e) { /* sin señal: el formulario sirve igual, solo sin sugerencias */ }
}

async function enviar() {
  const v = (id) => document.getElementById(id).value.trim();
  if (!v("descripcion")) { mostrarError("Falta contar qué pasa."); return; }
  if (!v("area") && !v("ubicacion")) {
    mostrarError("Falta decir dónde: el área, o la cabina o habitación.");
    return;
  }
  mostrarError("");
  const boton = document.getElementById("enviar");
  boton.disabled = true;
  boton.textContent = "Enviando…";

  try {
    const res = await fetch(`/api/mantenimiento/publico?token=${TOKEN}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        reportado_por: v("nombre"), fecha: v("fecha"), hora: v("hora"),
        prioridad: v("prioridad"), area: v("area"), ubicacion: v("ubicacion"),
        naturaleza: v("naturaleza"), descripcion: v("descripcion"),
        severidad: v("severidad"),
      }),
    });
    if (!res.ok) {
      const d = await res.json().catch(() => ({}));
      throw new Error(d.detail || "No se pudo enviar");
    }
    const { id } = await res.json();

    // EL REPORTE YA ENTRÓ. Las fotos van después y si una falla NO se pierde el reporte:
    // lo que hace falta que llegue es el texto, y una foto que no sube no puede
    // llevarse por delante el aviso de que hay una fuga.
    let fallaron = 0;
    for (const foto of FOTOS) {
      try {
        const cuerpo = new FormData();
        cuerpo.append("file", await achicar(foto), foto.name || "foto.jpg");
        const r = await fetch(
          `/api/mantenimiento/publico/${id}/foto?token=${TOKEN}`,
          { method: "POST", body: cuerpo });
        if (!r.ok) fallaron++;
      } catch (e) { fallaron++; }
    }
    listo(id, fallaron);
  } catch (e) {
    mostrarError(e.message + ". Probá de nuevo.");
    boton.disabled = false;
    boton.textContent = "Enviar reporte";
  }
}

function listo(id, fallaron) {
  document.getElementById("caja").innerHTML = `
    <div class="listo">
      <div class="tic">✓</div>
      <h2>Reporte enviado</h2>
      <p>Quedó anotado con el número <strong>${id}</strong>.
        ${fallaron ? `<br>${fallaron} foto(s) no se pudieron subir, pero el reporte sí llegó.` : ""}</p>
      <button class="otra" onclick="location.reload()">Reportar otra cosa</button>
    </div>`;
}

cargarCampos();
</script>
</body>
</html>
"""
