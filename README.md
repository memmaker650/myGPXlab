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
- `src/myGPXlab/icons.py`: paleta de colores e iconos de color de la lista.
- `tests/`: tests del lector de GPX y dos GPX de ejemplo en `tests/data/`
  (coordenadas sintéticas cerca de Cercedilla).

## Ejecutar

```bash
briefcase dev                                         # macOS
briefcase dev -- tests/data/*.gpx                     # abriendo GPX al arrancar
PYTHONPATH=src python3 -m myGPXlab tests/data/*.gpx   # sin Briefcase (p. ej. desde PyCharm)
briefcase run iOS                                     # simulador de iPhone
```

Tests:

```bash
PYTHONPATH=src python3 -m pytest tests
```

## Limitaciones conocidas

- Si seleccionas una ruta haciendo clic en el mapa, la ficha y el perfil cambian, pero la
  fila no se resalta en la lista, porque Toga no permite seleccionar filas desde código.
- Todavía no se ha probado en iPhone.

---

Generada con [Briefcase](https://briefcase.beeware.org/), parte de [The BeeWare Project](https://beeware.org/).

## Licencia

Copyright (C) 2026 Jorge Vega Sánchez. Todos los derechos reservados (ver `LICENSE`).
