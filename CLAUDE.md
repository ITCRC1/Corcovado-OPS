# Cómo se trabaja en este repositorio

Notas para quien venga a cambiar algo aquí — persona o asistente. No repiten lo que ya
está en `README.md` (qué hace cada pantalla) ni en `INSTALACION_TECNICA.md` (cómo se
instala y se despliega): esto es lo que se aprendió rompiendo cosas, y que no se deduce
leyendo el código.

Este repositorio es **público**. Ninguna credencial, URL de producción ni dato de
huésped debe escribirse en un archivo versionado. Las credenciales viven en variables de
entorno del servidor o en `data/credenciales_opera.json`, que está en `.gitignore`.

---

## Las pruebas

Se corren así, **siempre**, desde la raíz del proyecto:

```
python pruebas/correr_todo.py            # las 33 suites
python pruebas/correr_todo.py traslados  # solo las que contengan ese texto
```

`correr_todo.py` le da a cada suite su propio proceso y su propia carpeta temporal
(`HOTEL_DATA_DIR`), que es lo que lo hace seguro.

### Dos formas de borrar la base de desarrollo sin querer

Las dos son silenciosas, y las dos cuestan la misma tarde:

1. **`python init_db.py` BORRA LA BASE.** Su bloque `__main__` llama a
   `init_db(reset=True)`. No es «aplicar las migraciones»: es empezar de cero.
2. **Lanzar una suite a mano** —`python pruebas/probar_traslados.py`— no define
   `HOTEL_DATA_DIR`, así que `base_limpia()` arrasa `data/hotel.db`, la de desarrollo.
   Si hace falta correr una sola, poner la variable antes:
   `$env:HOTEL_DATA_DIR = "<carpeta temporal>"`.

Engaña porque el síntoma tarda: la pantalla sale vacía más tarde y parece una regresión
del cambio recién hecho. Si ya pasó, se repuebla con `cd backend; python opera_sync.py ahora`.

### Migrar sin borrar

Lo mismo que hace producción al arrancar:

```python
import init_db; init_db.init_db(reset=False)
```

Eso corre `backend/launcher.py`, que es el `CMD` del Dockerfile. **Arrancar
`uvicorn main:app` a mano NO migra** —`main.py` no llama a `_migrar()`— así que después
de agregar una columna la pantalla revienta con un `500 no such column` que parece un
bug del cambio y es solo la forma de arrancar.

Y una trampa peor: **borrar y recrear la base no prueba el camino de producción**. Los
catálogos se siembran con `INSERT OR IGNORE`, así que una base nueva nace con los valores
del código y la corrección de migración nunca llega a ejecutarse. Una migración se prueba
sobre una base que ya tenga los valores viejos, puestos a mano por la prueba.

### Una prueba se lleva hasta el final

Aquí aparecieron defectos que las pruebas existentes no podían ver, y siempre por lo
mismo: comprobaban que un paso respondiera `200`, no que el flujo sirviera para algo. No
hay CI, así que una prueba que pasa es toda la evidencia que hay, y una que se detiene a
mitad del camino da confianza falsa.

- Llegar hasta el efecto final: ¿el huésped ve su estadía? ¿quedó duplicada?
- Para cualquier protección, escribir también la prueba de **cómo se esquiva**.
- Cuidado con las que se saltan solas: si una batería imprime «(saltado)» al correrla
  dos veces, esa comprobación dejó de existir sin que nadie se entere.

---

## Mirar el resultado, no solo que compile

Tres fallos reales salieron de *ver* la salida y ninguna prueba de texto los notó: un
símbolo `₡` dibujado como un cuadrado negro (Helvetica no tiene ese glifo), una columna
nueva que no cabía en la hoja, y una cifra mal parseada.

- **HTML**: Chrome headless con `--headless=new --screenshot=...`. En Windows, ninguna
  ruta que se le pase puede llevar espacios (falla con *«Multiple targets are not
  supported in headless mode»*, sin generar nada): usar la ruta corta 8.3.
- **PDF**: Chrome **no los dibuja** en headless — produce una captura gris en blanco.
  Se usa `pypdfium2`:

  ```python
  import pypdfium2 as p
  p.PdfDocument(ruta)[0].render(scale=2.0).to_pil().save(salida)
  ```

- **Buscar texto dentro de un PDF** desde una prueba: reportlab codifica los streams en
  **ASCII85 y además los comprime con zlib**. En los bytes crudos no aparece ni una
  palabra, así que una prueba que los mire tal cual pasa igual con un PDF en blanco.

---

## Editar archivos con acentos

Casi todo el código y los comentarios están en español. **`Get-Content` / `Set-Content`
de PowerShell destrozan la codificación del archivo entero**: hay que editar con una
herramienta que respete UTF-8, o con Python declarando el encoding explícitamente.

Para un mensaje de commit con acentos, `git commit -m` con here-string de PowerShell
falla cuando el texto trae `:` y otros caracteres que el parser se lleva. Se escribe el
mensaje a un archivo UTF-8 y se usa `git commit -F <archivo>`.

---

## Git

`git` puede no estar en el PATH: en las máquinas del lodge el binario vive dentro de
GitHub Desktop, en `%LOCALAPPDATA%\GitHubDesktop\app-<version>\resources\app\git\cmd`.
**La versión cambia sola cuando GitHub Desktop se actualiza**, así que hay que buscar la
carpeta `app-*` más nueva en vez de escribir la ruta a mano.

Desde la terminal se puede commitear pero **no hacer push**: no hay credenciales de
GitHub ahí. El push lo hace una persona desde GitHub Desktop. Al terminar, decir qué
queda pendiente con `git log --oneline origin/main..main`.

---

## Opera Cloud

La conexión es **solo lectura**, y así debe seguir: el sistema lee reservas y no escribe
nunca en el PMS. `conectar_opera.bat` hace el diagnóstico completo sin tocar la base.

Dos cosas que cuestan tiempo si no se saben:

- Los bloques de `fetchInstructions` van **cada uno en su propio parámetro repetido**, no
  separados por comas; la forma con comas se rechaza entera con un `400` que se dispara
  *antes* de comprobar permisos y tapa el error real.
- Los nombres de campo de OHIP cambian entre propiedades. Si un campo llega vacío en
  **todas** las reservas, es ruta equivocada, no dato ausente: se corrige en las rutas
  que están arriba de `opera_mapeo.py`.

El rooming tiene **dos fuentes que no significan lo mismo**: el del PDF lista a todo el
cuarto, titular incluido; el de Opera son los `accompanyGuests`, o sea *los otros*.
Cualquier código que los junte tiene que contar con las dos formas.

---

## Lo que no se puede hacer desde la máquina de trabajo

Conviene saberlo antes de prometer algo:

- **El panel de Railway** (variables de entorno, volumen, logs, la base de producción) no
  es accesible desde aquí. Cualquier cambio de configuración de producción lo hace una
  persona con esa cuenta.
- **El correo de proveeduría** no se puede enviar desde el sistema: lo manda un script de
  Google Apps Script con su propia llave.
- La base de producción vive en el volumen de Railway. `data/hotel.db` es **local** y no
  tiene relación con ella.
