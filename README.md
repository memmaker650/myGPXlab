# myGPXlab

Aplicación para gestionar ficheros GPX de rutas a pie, corriendo o en bicicleta.
Está hecha en Python 3.14 con [Toga](https://toga.beeware.org/) y se empaqueta con
[Briefcase](https://briefcase.beeware.org/). Funciona principalmente en macOS y también en iPhone.

## Funciones

### Barra lateral

- Lista de los ficheros cargados. Cada ruta tiene su color, un icono de actividad
  (🚴 bicicleta, 🏃 correr, 🥾 andar/senderismo), su distancia y su desnivel positivo.
- Los ficheros se abren con «Abrir…» o ⌘O, y se pueden elegir varios a la vez.
- Ficha de la ruta seleccionada: distancia, número de puntos y segmentos, desnivel
  positivo y negativo, altitud mínima y máxima, fecha, tiempo total y en movimiento,
  velocidad media y waypoints.
- Desde la ficha se puede cambiar la actividad y el color, ocultar la ruta, centrarla
  en el mapa o quitarla.

### Carpetas

- «Nueva carpeta» (⇧⌘N) crea una carpeta en la raíz de la barra lateral. Las carpetas
  son de la app, no del disco: los ficheros GPX no se mueven.
- **Subcarpetas**: las carpetas pueden estar unas dentro de otras, a cualquier
  profundidad. «Nueva subcarpeta», en la ficha de una carpeta, crea una dentro de ella.
- En macOS, las rutas y las carpetas se arrastran a otra carpeta para meterlas en ella;
  soltándolas en el hueco libre de la lista pasan a la raíz. Una carpeta no se puede
  soltar dentro de sí misma ni de una de sus subcarpetas. En iPhone (sin arrastre) se
  elige en la ficha: «Carpeta» para una ruta y «Dentro de» para una carpeta (ambas
  también disponibles en macOS).
- El número junto a cada carpeta, su ficha, «Ver sus rutas en el mapa» y las estadísticas
  cuentan también las rutas de sus subcarpetas.
- Al seleccionar una carpeta se puede renombrar (o con doble clic sobre ella), ver sus
  rutas en el mapa o eliminarla. Al eliminarla no se borra nada de lo que contiene: sus
  rutas y subcarpetas suben un nivel. No puede haber dos carpetas con el mismo nombre
  dentro de la misma carpeta (se numeran: «Nueva carpeta 2»).
- Si hay una carpeta (o una ruta de una carpeta) seleccionada, los GPX que se abren
  se añaden a esa carpeta.

### Colecciones (.mgl)

Una colección guarda en un solo fichero `.mgl` toda la estructura de carpetas y las
rutas que cuelgan de ellas, con los GPX completos (byte a byte, sin perder nada).

- **Importar colección…** (⇧⌘O). Si la app está vacía se importa directamente. Si ya hay
  rutas o carpetas, pregunta si **añadir** a lo existente o **reemplazarlo** (reemplazar
  borra primero todo lo que hay). Al añadir, las carpetas con el mismo nombre se juntan
  y las rutas que ya están (mismo contenido GPX) no se duplican.
- Al terminar se muestra un resumen: carpetas y rutas importadas y, si los hay, cuántas
  carpetas y rutas han dado error, con el motivo de cada una.
- **Guardar colección** (⌘S) guarda todo en la colección abierta. Antes muestra una
  ventana con los cambios respecto al fichero (carpetas nuevas, renombradas o eliminadas;
  rutas nuevas, eliminadas, movidas de carpeta o con otro color, actividad o visibilidad)
  y pregunta si continuar. Si no hay colección abierta, pide dónde guardarla.
- **Guardar colección como…** (⇧⌘S) guarda en un fichero nuevo.
- Tras guardar se muestra un resumen con las carpetas y rutas guardadas. En los
  resúmenes, los recuentos correctos llevan 🟢 y los errores 🔴.
- La colección abierta aparece en el título de la ventana. Hay un ejemplo en
  `tests/data/ejemplo.mgl`.

Formato del fichero (texto UTF-8):

```text
MYGPXLAB-COLLECTION 1 <N>          ← cabecera: versión y tamaño en bytes del índice
{ ...índice JSON de N bytes... }   ← carpetas y rutas
<GPX 1>
<GPX 2>                            ← los GPX originales, uno tras otro
...
```

En el índice, cada ruta indica su carpeta, color, actividad y visibilidad, y dónde está
su GPX (`offset` y `length` en bytes desde el final del índice) con su huella `sha256`
para detectar datos dañados. Las carpetas llevan un campo `parent` con el `uid` de la carpeta que las
contiene (`null` si están en la raíz). Al importar en modo «Añadir», una carpeta se junta
con la que tenga el mismo nombre en el mismo sitio.

### Biblioteca

Las carpetas y las rutas abiertas (con su carpeta, color, actividad y visibilidad) y la
colección abierta se guardan en `biblioteca.json`, en la carpeta de datos de la app
(`~/Library/Application Support/com.skullwithgasmask.myGPXlab/Data/` en macOS), y se
recuperan al abrirla. De cada GPX se guarda una copia exacta en la subcarpeta `gpx/`,
así que la app no depende de que el fichero original siga en su sitio.
Para usar otra biblioteca (p. ej. en pruebas): `MYGPXLAB_LIBRARY=/ruta/otra.json`.

### Mapa

- Muestra todas las rutas con sus colores, el inicio en verde, el final en rojo y los waypoints.
- Los puntos del GPX aparecen al acercarse (zoom 13 o más). Al pulsar uno se ven su
  altitud, distancia, hora y coordenadas.
- Capas: OpenStreetMap, OpenTopoMap, CyclOSM y satélite (Esri).
- Al hacer clic en una ruta del mapa, se selecciona.
- Flechas de sentido (`--->-->-->--`) en las rutas circulares y lineales, para ver por
  dónde se empieza. Las rutas de ida y vuelta por el mismo camino se dibujan con una
  línea lisa, porque las flechas de ida y de vuelta se pisarían.

### Tipo de recorrido

- **Lineal:** inicio y fin separados al menos 3 km.
- **Ida y vuelta:** inicio y fin a menos de 3 km y al menos el 60 % de la vuelta pasa
  a menos de 60 m del camino de ida.
- **Circular:** el resto (inicio y fin a menos de 3 km y la vuelta por otro camino).

Los umbrales están en `src/myGPXlab/gpx.py` (`LINEAR_MIN_START_END_M`,
`OUT_AND_BACK_TOLERANCE_M`, `OUT_AND_BACK_MIN_OVERLAP`).

### Perfil de elevación

- Franja en la parte baja con el perfil de la ruta seleccionada, ejes en km y metros,
  y un resumen arriba.
- Al pulsar o arrastrar sobre el perfil aparece un cursor con la distancia y la altitud,
  y el mismo punto se marca en el mapa.

- En las subidas de al menos 300 m de longitud, cada tramo se colorea según su pendiente:
  verde 2–5 %, naranja 5–10 %, rojo 10–17 % y negro más del 17 %. Una subida puede
  enlazar tramos de distinta pendiente y admite llanos o bajadas cortas (hasta 100 m y
  5 m de desnivel) sin cortarse. La pendiente se mide en tramos de 100 m con la altitud
  algo suavizada para quitar el ruido del GPS. Hay una leyenda arriba a la derecha.

### Estadísticas

- El selector **🗺 Mapa | 📊 Estadísticas**, encima del mapa, cambia entre las dos vistas
  (atajo ⌘E, también en el menú Visualización). Las estadísticas muestran, en lugar del
  mapa y el perfil, una tarjeta
  por carpeta con el número de rutas, la distancia y el desnivel totales y medios, la ruta
  más larga y la de mayor desnivel. Cada carpeta suma también sus subcarpetas, que
  aparecen debajo, con sangría y con su ruta completa («Bici / Carretera»). Las rutas
  sueltas van en «Sin carpeta» y al final hay un total (cada ruta cuenta una sola vez).
- El desnivel es el desnivel positivo acumulado. Las cifras se actualizan solas si se
  añaden, quitan o mueven rutas con la pantalla abierta.

### Tipo de actividad

Se deduce de la etiqueta `<type>` del GPX, del nombre de la ruta o del fichero, o de la
velocidad media. Se puede corregir a mano desde la ficha.

## Plataformas

- **macOS:** barra lateral y mapa en un panel dividido.
- **iPhone:** dos pestañas, «Rutas» y «Mapa».

El mapa necesita conexión a Internet: tanto Leaflet como las imágenes del mapa se descargan de la red.

## Estructura

- `src/myGPXlab/app.py`: ventana principal (barra lateral, mapa y perfil).
- `src/myGPXlab/gpx.py`: lectura de GPX (trk/rte/wpt) y estadísticas. Solo usa la
  librería estándar, así que funciona igual en iOS.
- `src/myGPXlab/mappanel.py`: mapa con Leaflet dentro de un `toga.WebView`
  (`toga.MapView` no sabe dibujar líneas).
- `src/myGPXlab/profile.py`: perfil de elevación dibujado con `toga.Canvas`.
- `src/myGPXlab/foldertree.py`: jerarquía de carpetas (subcarpetas, rutas «A / B»,
  comprobación de que una carpeta no acabe dentro de sí misma).
- `src/myGPXlab/slope.py`: detección de subidas y pendiente de cada tramo.
- `src/myGPXlab/stats.py` y `statsview.py`: cálculo y pantalla de estadísticas por carpeta.
- `src/myGPXlab/icons.py`: paleta de colores e iconos de color de la lista.
- `src/myGPXlab/library.py`: biblioteca (carpetas y rutas) guardada en JSON, y copia
  de los GPX.
- `src/myGPXlab/collection.py`: formato `.mgl` (escribir, leer y comparar cambios).
- `src/myGPXlab/applog.py`: log diario en fichero, con rotación de 10 ficheros.
- `src/myGPXlab/dialogs.py`: ventanas propias con varios botones o tabla (Añadir /
  Reemplazar, resumen de importación, cambios al guardar).
- `src/myGPXlab/libraryview.py`: lista de la barra lateral (árbol en escritorio,
  lista plana en iPhone).
- `src/myGPXlab/cocoa_tree.py`: arrastrar y soltar en el árbol (código nativo de macOS,
  porque Toga no lo ofrece).
- `tests/`: tests del lector de GPX y dos GPX de ejemplo en `tests/data/`
  (coordenadas sintéticas cerca de Cercedilla).

## Log

La app escribe un registro en `~/Library/com.skullwithgasmask/myGPXlab/Log/`, con un
fichero por día: `log_AAAAMMDD.log`. Si se abre varias veces el mismo día, todo va al
mismo fichero, y si sigue abierta pasada la medianoche, continúa en el del día nuevo. Se
guardan los 10 ficheros más recientes; los más antiguos se borran solos.

Qué queda registrado: arranque y cierre, la biblioteca cargada, rutas abiertas, quitadas
o movidas, carpetas creadas, renombradas o eliminadas, importaciones y guardados de
colecciones (con sus errores), y cualquier error inesperado con su traza, también los que
Toga solo imprime por la salida de errores. Los avisos y errores siguen saliendo además
por la terminal.

Para pruebas: `MYGPXLAB_LOG_DIR` cambia la carpeta y `MYGPXLAB_LOG_LEVEL=DEBUG` el nivel
(por defecto `INFO`).

## Icono

El icono está dibujado en `icons/mygpxlab.svg` (vectorial, se puede editar con Inkscape).
`icons/build_icons.sh` genera a partir de él todos los tamaños que usa Briefcase (y
`src/myGPXlab/resources/mygpxlab.png`, el que se ve en el Dock al lanzar la app sin empaquetar): el
`.icns` de macOS, el `.ico` de Windows, los PNG de 16 a 1024 px y, en `icons/ios/`, la
versión cuadrada y opaca que exige iOS. Necesita Inkscape e ImageMagick.

## Ejecutar

```bash
briefcase dev                                         # macOS
briefcase dev -- tests/data/*.gpx                     # abriendo GPX al arrancar
briefcase dev -- tests/data/ejemplo.mgl               # importando una colección al arrancar
PYTHONPATH=src python3 -m myGPXlab tests/data/*.gpx   # sin Briefcase (p. ej. desde PyCharm)
briefcase run iOS                                     # simulador de iPhone
```

Tests:

```bash
PYTHONPATH=src python3 -m pytest tests
```

## Generar una versión (.dmg)

`scripts/release.sh` genera el instalador de macOS de una versión a partir de su tag:

```bash
git tag v0.3                                   # el tag marca el código de la versión
./scripts/release.sh v0.3                      # → dist/myGPXlab-0.3.0.dmg
```

- El número de versión sale del tag (`v0.3` → `0.3.0`, `v1.2.1` → `1.2.1`) y se pone en
  `pyproject.toml` antes de empaquetar.
- Se compila una copia del repositorio en ese tag (`git worktree` temporal): se empaqueta
  exactamente lo que hay en el tag aunque tengas cambios sin commitear, y ni tu carpeta
  de trabajo ni tu `pyproject.toml` se tocan. No hace commits.
- Antes de empaquetar pasa los tests (`--skip-tests` para saltarlos).
- Por defecto firma «ad hoc»: la app funciona en este Mac. Para distribuirla hace falta un
  certificado «Developer ID Application» de Apple: `--identity "Developer ID Application: …"`
  firma y notariza.
- Todo se crea desde cero a partir del tag: el código, los recursos y el icono son los
  del tag. El script comprueba que el icono empaquetado es `icons/mygpxlab.icns` y avisa
  si el SVG del icono se cambió después de generar los iconos (falta
  `./icons/build_icons.sh`).
- `--install` instala además la app en `/Applications` (sustituye la que haya) y pide a
  macOS que refresque su icono. Si tras instalar a mano una versión nueva el Finder o el
  Dock siguen mostrando el icono antiguo, es la caché de iconos de macOS (`killall Dock`).
- Otras opciones: `--dry-run` (comprueba el tag y la versión sin compilar), `--force`
  (sobrescribe un .dmg ya generado) y `--keep` (conserva la copia temporal).

## Limitaciones conocidas

- Si seleccionas una ruta haciendo clic en el mapa, la ficha y el perfil cambian, pero la
  fila no se resalta en la lista, porque Toga no permite seleccionar filas desde código.
- Todavía no se ha probado en iPhone.

---

Generada con [Briefcase](https://briefcase.beeware.org/), parte de [The BeeWare Project](https://beeware.org/).

## Licencia

Copyright (C) 2026 Jorge Vega Sánchez. Todos los derechos reservados (ver `LICENSE`).
