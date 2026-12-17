"""Mapa interactivo: Leaflet dentro de un toga.WebView.

toga.MapView solo admite chinchetas, así que para dibujar las rutas se usa un
WebView con Leaflet. Python se comunica con el mapa llamando a funciones JS
(`evaluate_javascript`) y el mapa avisa a Python navegando a URLs
`gpxlab://...` que se interceptan en `on_navigation_starting`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from urllib.parse import unquote, urlparse

import toga
from toga.style import Pack

from .gpx import GpxTrack

# URL base de la página. WebKit la envía como Referer al pedir las teselas,
# que es lo que exige la política de uso de los servidores de OpenStreetMap.
ROOT_URL = "https://skullwithgasmask.com/myGPXlab/"

LEAFLET_VERSION = "1.9.4"

MAP_HTML = """<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<link rel="stylesheet" href="https://unpkg.com/leaflet@__LEAFLET__/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@__LEAFLET__/dist/leaflet.js"></script>
<style>
  html, body, #map { margin: 0; padding: 0; height: 100%; width: 100%; }
  body { font: 13px -apple-system, BlinkMacSystemFont, sans-serif; }
  .pt-popup b { display: inline-block; min-width: 62px; }
  .wpt-label { font-weight: 600; }
  #offline { position: absolute; inset: 0; display: none; align-items: center;
             justify-content: center; color: #666; background: #f4f4f4; }
</style>
</head>
<body>
<div id="map"></div>
<div id="offline">No se ha podido cargar Leaflet: comprueba la conexión a Internet.</div>
<script>
if (typeof L === 'undefined') {
  document.getElementById('offline').style.display = 'flex';
} else {

const POINTS_MIN_ZOOM = 13;
const map = L.map('map', { preferCanvas: true }).setView([40.4168, -3.7038], 6);

const baseLayers = {
  'OpenStreetMap': L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '&copy; OpenStreetMap contributors' }),
  'OpenTopoMap': L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', {
    maxZoom: 17, attribution: '&copy; OpenStreetMap, SRTM | &copy; OpenTopoMap (CC-BY-SA)' }),
  'CyclOSM': L.tileLayer('https://{s}.tile-cyclosm.openstreetmap.fr/cyclosm/{z}/{x}/{y}.png', {
    maxZoom: 20, attribution: '&copy; CyclOSM | &copy; OpenStreetMap contributors' }),
  'Satélite (Esri)': L.tileLayer(
    'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
    maxZoom: 19, attribution: 'Tiles &copy; Esri' }),
};
baseLayers['OpenStreetMap'].addTo(map);
L.control.layers(baseLayers, null, { position: 'topright' }).addTo(map);
L.control.scale({ imperial: false }).addTo(map);

const tracks = {};
let showPoints = true;
let selectedId = null;
const cursor = L.circleMarker([0, 0], {
  radius: 7, color: '#ffffff', weight: 3, fillColor: '#222', fillOpacity: 1,
  interactive: false });

function notify(action, value) {
  // Python intercepta esta navegación y la cancela.
  window.location.href = 'gpxlab://' + action + '/' + encodeURIComponent(value);
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;',
                                               '"': '&quot;', "'": '&#39;' }[c]));
}

function pointPopup(t, p, i) {
  let html = '<div class="pt-popup"><b>' + esc(t.name) + '</b><br>';
  html += '<b>Punto</b> ' + (i + 1) + ' / ' + t.npoints + '<br>';
  html += '<b>Distancia</b> ' + p[3].toFixed(2) + ' km<br>';
  if (p[2] !== null) html += '<b>Altitud</b> ' + p[2].toFixed(0) + ' m<br>';
  if (p[4]) html += '<b>Hora</b> ' + p[4] + '<br>';
  html += '<b>Lat/Lon</b> ' + p[0].toFixed(5) + ', ' + p[1].toFixed(5) + '</div>';
  return html;
}

function refreshPoints() {
  const z = map.getZoom();
  for (const id in tracks) {
    const t = tracks[id];
    const visible = showPoints && t.visible && z >= POINTS_MIN_ZOOM;
    if (visible && !map.hasLayer(t.points)) t.points.addTo(map);
    if (!visible && map.hasLayer(t.points)) map.removeLayer(t.points);
  }
}
map.on('zoomend', refreshPoints);

// --- Flechas de sentido: ">" repartidos a lo largo de la línea ------------
const ARROW_SPACING_PX = 90;   // separación entre flechas en pantalla
const ARROW_SIZE_PX = 6;       // medio tamaño de cada flecha

function buildArrows(t) {
  t.arrows.clearLayers();
  if (!t.showArrows) return;
  const sel = (t.id === selectedId);
  const zoom = map.getZoom();
  t.segLatLngs.forEach(latlngs => {
    const pts = latlngs.map(ll => map.project(ll, zoom));
    let next = ARROW_SPACING_PX / 2;   // distancia a la siguiente flecha
    let walked = 0;
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i];
      const dx = b.x - a.x, dy = b.y - a.y;
      const len = Math.hypot(dx, dy);
      if (len === 0) continue;
      const ux = dx / len, uy = dy / len;          // dirección del tramo
      const px = -uy, py = ux;                      // perpendicular
      while (next <= walked + len) {
        const f = (next - walked) / len;
        const tip = L.point(a.x + dx * f + ux * ARROW_SIZE_PX, a.y + dy * f + uy * ARROW_SIZE_PX);
        const back = L.point(tip.x - ux * ARROW_SIZE_PX * 2, tip.y - uy * ARROW_SIZE_PX * 2);
        const chevron = [
          L.point(back.x + px * ARROW_SIZE_PX, back.y + py * ARROW_SIZE_PX),
          tip,
          L.point(back.x - px * ARROW_SIZE_PX, back.y - py * ARROW_SIZE_PX),
        ].map(q => map.unproject(q, zoom));
        // Halo blanco debajo y flecha del color de la ruta encima.
        t.arrows.addLayer(L.polyline(chevron, {
          color: '#ffffff', weight: sel ? 6 : 5, opacity: 0.9, interactive: false,
          lineCap: 'round', lineJoin: 'round' }));
        t.arrows.addLayer(L.polyline(chevron, {
          color: t.color, weight: sel ? 3 : 2.5, opacity: 1, interactive: false,
          lineCap: 'round', lineJoin: 'round' }));
        next += ARROW_SPACING_PX;
      }
      walked += len;
    }
  });
}

function rebuildAllArrows() {
  for (const id in tracks) buildArrows(tracks[id]);
}
map.on('zoomend', rebuildAllArrows);

function styleTrack(t) {
  const sel = (t.id === selectedId);
  t.lines.forEach(l => l.setStyle({ color: t.color, weight: sel ? 6 : 4, opacity: sel ? 1 : 0.8 }));
  t.points.eachLayer(m => m.setStyle({ color: t.color }));
  buildArrows(t);
  if (sel && t.visible) t.group.bringToFront();
}

window.gpx = {
  addTrack(data) {
    this.removeTrack(data.id);
    const t = { id: data.id, name: data.name, color: data.color, visible: true,
                npoints: 0, lines: [], showArrows: !!data.arrows,
                segLatLngs: data.segments.map(seg => seg.map(p => L.latLng(p[0], p[1]))) };
    t.group = L.featureGroup();
    t.arrows = L.featureGroup();
    t.points = L.layerGroup();
    let idx = 0;
    data.segments.forEach(seg => {
      const line = L.polyline(seg.map(p => [p[0], p[1]]), { color: data.color, weight: 4 });
      line.bindTooltip(esc(data.name), { sticky: true });
      line.on('click', () => notify('select', data.id));
      t.lines.push(line);
      t.group.addLayer(line);
      seg.forEach(p => {
        const i = idx++;
        const m = L.circleMarker([p[0], p[1]], {
          radius: 3, color: data.color, weight: 1.5, fillColor: '#ffffff', fillOpacity: 1 });
        m.bindPopup(() => pointPopup(t, p, i));
        t.points.addLayer(m);
      });
    });
    t.npoints = idx;
    const first = data.segments[0][0];
    const lastSeg = data.segments[data.segments.length - 1];
    const last = lastSeg[lastSeg.length - 1];
    t.group.addLayer(L.circleMarker([first[0], first[1]], {
      radius: 7, color: '#ffffff', weight: 2, fillColor: '#2e7d32', fillOpacity: 1 })
      .bindTooltip('Inicio: ' + esc(data.name)));
    t.group.addLayer(L.circleMarker([last[0], last[1]], {
      radius: 7, color: '#ffffff', weight: 2, fillColor: '#c62828', fillOpacity: 1 })
      .bindTooltip('Fin: ' + esc(data.name)));
    data.waypoints.forEach(w => {
      t.group.addLayer(L.marker([w[0], w[1]]).bindPopup(
        '<span class="wpt-label">' + esc(w[2] || 'Waypoint') + '</span>' +
        (w[3] !== null ? '<br>' + w[3].toFixed(0) + ' m' : '')));
    });
    t.group.addLayer(t.arrows);
    t.group.addTo(map);
    tracks[data.id] = t;
    buildArrows(t);
    refreshPoints();
  },
  removeTrack(id) {
    const t = tracks[id];
    if (!t) return;
    map.removeLayer(t.group);
    map.removeLayer(t.points);
    delete tracks[id];
  },
  setColor(id, color) {
    const t = tracks[id];
    if (!t) return;
    t.color = color;
    styleTrack(t);
  },
  setVisible(id, visible) {
    const t = tracks[id];
    if (!t) return;
    t.visible = visible;
    if (visible) t.group.addTo(map); else map.removeLayer(t.group);
    refreshPoints();
  },
  select(id) {
    selectedId = id;
    for (const k in tracks) styleTrack(tracks[k]);
  },
  setShowPoints(value) {
    showPoints = value;
    refreshPoints();
  },
  fitTrack(id) {
    const t = tracks[id];
    if (t) map.fitBounds(t.group.getBounds(), { padding: [30, 30] });
  },
  fitTracks(ids) {
    const bounds = L.latLngBounds([]);
    ids.forEach(id => { const t = tracks[id]; if (t && t.visible) bounds.extend(t.group.getBounds()); });
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [30, 30] });
  },
  fitAll() {
    const bounds = L.latLngBounds([]);
    for (const k in tracks) if (tracks[k].visible) bounds.extend(tracks[k].group.getBounds());
    if (bounds.isValid()) map.fitBounds(bounds, { padding: [30, 30] });
  },
  setCursor(lat, lon, color) {
    cursor.setLatLng([lat, lon]);
    cursor.setStyle({ fillColor: color || '#222' });
    if (!map.hasLayer(cursor)) cursor.addTo(map);
    if (!map.getBounds().contains(cursor.getLatLng())) map.panTo(cursor.getLatLng());
  },
  hideCursor() {
    if (map.hasLayer(cursor)) map.removeLayer(cursor);
  },
  invalidate() { map.invalidateSize(); },
  state() {
    // Útil para depurar desde Python: evaluate_javascript('gpx.state()')
    return JSON.stringify({ zoom: map.getZoom(), center: map.getCenter(), selected: selectedId,
      tracks: Object.values(tracks).map(t => ({ id: t.id, visible: t.visible, points: t.npoints,
        shape: t.showArrows ? 'arrows' : 'plain', arrows: t.arrows.getLayers().length / 2,
        pointsShown: map.hasLayer(t.points) })) });
  },
};

}
</script>
</body>
</html>
""".replace("__LEAFLET__", LEAFLET_VERSION)


def _track_payload(track_id: int, track: GpxTrack, color: str) -> dict:
    """Convierte una ruta en el JSON compacto que espera `gpx.addTrack`."""
    cumulative = iter(track.cumulative_distance)
    segments = []
    for seg in track.segments:
        out = []
        for p in seg:
            out.append(
                [
                    round(p.lat, 6),
                    round(p.lon, 6),
                    None if p.ele is None else round(p.ele, 1),
                    round(next(cumulative) / 1000.0, 3),
                    p.time.strftime("%Y-%m-%d %H:%M:%S") if p.time else None,
                ]
            )
        segments.append(out)
    return {
        "id": track_id,
        "name": track.name,
        "color": color,
        "segments": segments,
        "waypoints": [[w.lat, w.lon, w.name, w.ele] for w in track.waypoints],
        # Flechas de sentido: rutas lineales y circulares, no las de ida y vuelta.
        "arrows": track.shape.shows_direction,
    }


class MapPanel:
    """Envoltorio de alto nivel sobre el WebView con Leaflet."""

    def __init__(self, on_select_track: Callable[[int], None] | None = None):
        self.on_select_track = on_select_track
        self._ready = False
        self._waiting = False
        self._pending: list[str] = []
        self.widget = toga.WebView(
            style=Pack(flex=1),
            on_webview_load=self._on_load,
            on_navigation_starting=self._on_navigation,
        )
        self.widget.set_content(ROOT_URL, MAP_HTML)

    # -- comunicación con JS ------------------------------------------------

    async def _on_load(self, widget, **kwargs):
        # El evento de carga puede llegar antes de que la página haya definido
        # `window.gpx`, así que se espera a que el mapa esté listo de verdad
        # antes de enviarle las llamadas pendientes.
        if self._ready or self._waiting:
            return
        self._waiting = True
        try:
            for _ in range(100):  # hasta ~20 s (Leaflet se descarga de un CDN)
                try:
                    kind = await self.widget.evaluate_javascript("typeof window.gpx")
                except Exception:
                    kind = None
                if kind == "object":
                    break
                await asyncio.sleep(0.2)
            else:
                return  # Leaflet no ha cargado (sin conexión): la página lo indica.
            self._ready = True
            pending, self._pending = self._pending, []
            for js in pending:
                self.widget.evaluate_javascript(js)
        finally:
            self._waiting = False

    def _on_navigation(self, widget, url, **kwargs) -> bool:
        if url and url.startswith("gpxlab://"):
            parsed = urlparse(url)
            value = unquote(parsed.path.lstrip("/"))
            if parsed.netloc == "select" and self.on_select_track:
                try:
                    self.on_select_track(int(value))
                except ValueError:
                    pass
            return False
        # La página principal se carga con set_content; cualquier otro enlace
        # (p. ej. el de atribución de Leaflet) no debe sustituir al mapa.
        return url in (None, "", ROOT_URL, "about:blank")

    def _call(self, func: str, *args) -> None:
        js = f"window.gpx && window.gpx.{func}({', '.join(json.dumps(a) for a in args)});"
        if self._ready:
            self.widget.evaluate_javascript(js)
        else:
            self._pending.append(js)

    # -- API pública ---------------------------------------------------------

    def add_track(self, track_id: int, track: GpxTrack, color: str) -> None:
        self._call("addTrack", _track_payload(track_id, track, color))

    def remove_track(self, track_id: int) -> None:
        self._call("removeTrack", track_id)

    def set_color(self, track_id: int, color: str) -> None:
        self._call("setColor", track_id, color)

    def set_visible(self, track_id: int, visible: bool) -> None:
        self._call("setVisible", track_id, visible)

    def select(self, track_id: int | None) -> None:
        self._call("select", track_id)

    def set_show_points(self, value: bool) -> None:
        self._call("setShowPoints", value)

    def fit_track(self, track_id: int) -> None:
        self._call("fitTrack", track_id)

    def fit_tracks(self, track_ids: list[int]) -> None:
        self._call("fitTracks", track_ids)

    def fit_all(self) -> None:
        self._call("fitAll")

    def set_cursor(self, lat: float, lon: float, color: str | None = None) -> None:
        self._call("setCursor", lat, lon, color)

    def hide_cursor(self) -> None:
        self._call("hideCursor")
