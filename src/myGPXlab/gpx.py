"""Lectura de ficheros GPX y cálculo de estadísticas de la ruta.

Solo usa la librería estándar (xml.etree), de modo que funciona igual en
macOS que en iOS sin dependencias compiladas.
"""

from __future__ import annotations

import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from functools import cached_property
from datetime import datetime, timedelta
from enum import Enum
from pathlib import Path

EARTH_RADIUS_M = 6_371_008.8

# Umbral (m) para el cálculo de desnivel con histéresis: filtra el ruido del GPS.
ELEVATION_THRESHOLD_M = 3.0

# Entre dos puntos consecutivos, se considera "en movimiento" si la velocidad
# supera este valor y el intervalo no es una pausa larga.
MOVING_SPEED_MIN_MS = 0.3
MOVING_MAX_GAP_S = 300


class Activity(Enum):
    CYCLING = "cycling"
    RUNNING = "running"
    WALKING = "walking"
    UNKNOWN = "unknown"

    @property
    def label(self) -> str:
        return _ACTIVITY_LABELS[self]

    @property
    def emoji(self) -> str:
        return _ACTIVITY_EMOJI[self]

    @classmethod
    def from_label(cls, label: str) -> Activity:
        for activity, text in _ACTIVITY_LABELS.items():
            if text == label:
                return activity
        return cls.UNKNOWN


_ACTIVITY_LABELS = {
    Activity.CYCLING: "Bicicleta",
    Activity.RUNNING: "Correr",
    Activity.WALKING: "Andar / senderismo",
    Activity.UNKNOWN: "Sin definir",
}

_ACTIVITY_EMOJI = {
    Activity.CYCLING: "🚴",
    Activity.RUNNING: "🏃",
    Activity.WALKING: "🥾",
    Activity.UNKNOWN: "📍",
}

# Palabras clave (en minúsculas) para deducir la actividad a partir del
# elemento <type>, el nombre de la ruta o el nombre del fichero.
_ACTIVITY_KEYWORDS = (
    (Activity.CYCLING, ("bik", "cycl", "ride", "bici", "mtb", "gravel", "ciclis")),
    (Activity.RUNNING, ("run", "corr", "trail_run", "jog")),
    (Activity.WALKING, ("walk", "hik", "sender", "andar", "camin", "trek", "paseo")),
)

# Códigos numéricos que usan algunos exportadores (p. ej. Strava) en <type>.
_NUMERIC_TYPES = {
    "1": Activity.CYCLING,
    "9": Activity.RUNNING,
    "10": Activity.WALKING,
    "4": Activity.WALKING,
}


@dataclass(slots=True)
class TrackPoint:
    lat: float
    lon: float
    ele: float | None = None
    time: datetime | None = None


@dataclass(slots=True)
class Waypoint:
    lat: float
    lon: float
    name: str = ""
    ele: float | None = None


@dataclass
class TrackStats:
    distance_m: float = 0.0
    gain_m: float = 0.0
    loss_m: float = 0.0
    min_ele: float | None = None
    max_ele: float | None = None
    start_time: datetime | None = None
    end_time: datetime | None = None
    moving_time: timedelta | None = None
    num_points: int = 0

    @property
    def duration(self) -> timedelta | None:
        if self.start_time and self.end_time:
            return self.end_time - self.start_time
        return None

    @property
    def avg_speed_kmh(self) -> float | None:
        """Velocidad media en movimiento (km/h)."""
        if self.moving_time and self.moving_time.total_seconds() > 0:
            return self.distance_m / self.moving_time.total_seconds() * 3.6
        return None


@dataclass
class GpxTrack:
    """Una ruta cargada de un fichero GPX.

    `segments` contiene los tramos continuos (un <trkseg> o un <rte>); el mapa
    los dibuja por separado para no unir huecos con una línea recta.
    """

    name: str
    path: Path | None = None
    segments: list[list[TrackPoint]] = field(default_factory=list)
    waypoints: list[Waypoint] = field(default_factory=list)
    activity: Activity = Activity.UNKNOWN
    type_text: str = ""
    stats: TrackStats = field(default_factory=TrackStats)

    # Distancia acumulada (m) de cada punto, en el mismo orden que `points`.
    _cumulative: list[float] = field(default_factory=list, repr=False)

    @cached_property
    def points(self) -> list[TrackPoint]:
        """Todos los puntos de todos los segmentos, en orden."""
        return [p for seg in self.segments for p in seg]

    @property
    def cumulative_distance(self) -> list[float]:
        return self._cumulative

    @property
    def has_elevation(self) -> bool:
        return self.stats.min_ele is not None

    def bounds(self) -> tuple[float, float, float, float] | None:
        """(min_lat, min_lon, max_lat, max_lon) de todos los puntos."""
        pts = self.points
        if not pts:
            return None
        lats = [p.lat for p in pts]
        lons = [p.lon for p in pts]
        return min(lats), min(lons), max(lats), max(lons)

    def profile(self) -> tuple[list[float], list[float], list[int]]:
        """Datos del perfil: distancias (km), altitudes (m) e índice del punto.

        Solo incluye los puntos que tienen altitud.
        """
        dist, ele, idx = [], [], []
        for i, (p, d) in enumerate(zip(self.points, self._cumulative)):
            if p.ele is not None:
                dist.append(d / 1000.0)
                ele.append(p.ele)
                idx.append(i)
        return dist, ele, idx


class GpxError(Exception):
    """El fichero no es un GPX válido o no contiene puntos."""


# ---------------------------------------------------------------------------
# Utilidades XML (ignorando el espacio de nombres: GPX 1.0, 1.1 y extensiones)
# ---------------------------------------------------------------------------


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _children(el: ET.Element, name: str) -> list[ET.Element]:
    return [c for c in el if _local(c.tag) == name]


def _child_text(el: ET.Element, name: str) -> str:
    for c in el:
        if _local(c.tag) == name and c.text:
            return c.text.strip()
    return ""


def _parse_float(text: str) -> float | None:
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _parse_time(text: str) -> datetime | None:
    if not text:
        return None
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def _parse_point(el: ET.Element) -> TrackPoint | None:
    lat = _parse_float(el.get("lat", ""))
    lon = _parse_float(el.get("lon", ""))
    if lat is None or lon is None:
        return None
    return TrackPoint(
        lat=lat,
        lon=lon,
        ele=_parse_float(_child_text(el, "ele")),
        time=_parse_time(_child_text(el, "time")),
    )


# ---------------------------------------------------------------------------
# Cálculos
# ---------------------------------------------------------------------------


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distancia en metros entre dos coordenadas."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = phi2 - phi1
    dlmb = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlmb / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def elevation_gain_loss(
    elevations: list[float], threshold: float = ELEVATION_THRESHOLD_M
) -> tuple[float, float]:
    """Desnivel positivo y negativo, con histéresis para filtrar ruido."""
    if not elevations:
        return 0.0, 0.0
    gain = loss = 0.0
    ref = elevations[0]
    for e in elevations[1:]:
        delta = e - ref
        if delta >= threshold:
            gain += delta
            ref = e
        elif delta <= -threshold:
            loss -= delta
            ref = e
    return gain, loss


def _compute(track: GpxTrack) -> None:
    stats = TrackStats()
    cumulative: list[float] = []
    total = 0.0
    moving = 0.0
    has_times = False
    elevations: list[float] = []

    for seg in track.segments:
        prev: TrackPoint | None = None
        for p in seg:
            if prev is not None:
                d = haversine_m(prev.lat, prev.lon, p.lat, p.lon)
                total += d
                if prev.time and p.time:
                    dt = (p.time - prev.time).total_seconds()
                    if 0 < dt <= MOVING_MAX_GAP_S and d / dt >= MOVING_SPEED_MIN_MS:
                        moving += dt
            cumulative.append(total)
            if p.ele is not None:
                elevations.append(p.ele)
            if p.time:
                has_times = True
                if stats.start_time is None or p.time < stats.start_time:
                    stats.start_time = p.time
                if stats.end_time is None or p.time > stats.end_time:
                    stats.end_time = p.time
            prev = p

    stats.distance_m = total
    stats.num_points = len(cumulative)
    if elevations:
        stats.min_ele = min(elevations)
        stats.max_ele = max(elevations)
        stats.gain_m, stats.loss_m = elevation_gain_loss(elevations)
    if has_times:
        stats.moving_time = timedelta(seconds=moving)

    track.stats = stats
    track._cumulative = cumulative


def guess_activity(track: GpxTrack) -> Activity:
    """Deduce si la ruta es de bicicleta, carrera o a pie."""
    type_text = track.type_text.strip().lower()
    if type_text in _NUMERIC_TYPES:
        return _NUMERIC_TYPES[type_text]

    sources = [type_text, track.name.lower()]
    if track.path is not None:
        sources.append(track.path.stem.lower())
    for text in sources:
        if not text:
            continue
        for activity, keywords in _ACTIVITY_KEYWORDS:
            if any(k in text for k in keywords):
                return activity

    # Sin pistas en el texto: usar la velocidad media en movimiento.
    speed = track.stats.avg_speed_kmh
    if speed is None:
        return Activity.UNKNOWN
    if speed >= 13.0:
        return Activity.CYCLING
    if speed >= 7.5:
        return Activity.RUNNING
    return Activity.WALKING


# ---------------------------------------------------------------------------
# Punto de entrada
# ---------------------------------------------------------------------------


def parse_gpx(source: str | Path | bytes, name: str | None = None) -> GpxTrack:
    """Lee un GPX (ruta de fichero o contenido en bytes) y devuelve un GpxTrack.

    Si el fichero tiene varios <trk>, se unen como segmentos de una sola ruta.
    Si no tiene <trk>, se usan las rutas <rte>.
    """
    path: Path | None = None
    try:
        if isinstance(source, bytes):
            root = ET.fromstring(source)
        else:
            path = Path(source)
            root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise GpxError(f"XML no válido: {exc}") from exc

    if _local(root.tag) != "gpx":
        raise GpxError("El fichero no es un documento GPX")

    segments: list[list[TrackPoint]] = []
    track_name = ""
    type_text = ""

    for trk in _children(root, "trk"):
        track_name = track_name or _child_text(trk, "name")
        type_text = type_text or _child_text(trk, "type")
        for trkseg in _children(trk, "trkseg"):
            seg = [p for el in _children(trkseg, "trkpt") if (p := _parse_point(el))]
            if seg:
                segments.append(seg)

    if not segments:
        for rte in _children(root, "rte"):
            track_name = track_name or _child_text(rte, "name")
            type_text = type_text or _child_text(rte, "type")
            seg = [p for el in _children(rte, "rtept") if (p := _parse_point(el))]
            if seg:
                segments.append(seg)

    waypoints = []
    for el in _children(root, "wpt"):
        p = _parse_point(el)
        if p:
            waypoints.append(Waypoint(p.lat, p.lon, _child_text(el, "name"), p.ele))

    if not segments:
        raise GpxError("El fichero no contiene puntos de track ni de ruta")

    if not track_name:
        metadata = _children(root, "metadata")
        if metadata:
            track_name = _child_text(metadata[0], "name")
    if not track_name:
        track_name = name or (path.stem if path else "Ruta sin nombre")

    track = GpxTrack(
        name=track_name,
        path=path,
        segments=segments,
        waypoints=waypoints,
        type_text=type_text,
    )
    _compute(track)
    track.activity = guess_activity(track)
    return track


# ---------------------------------------------------------------------------
# Formato para la interfaz
# ---------------------------------------------------------------------------


def format_distance(meters: float) -> str:
    if meters >= 1000:
        return f"{meters / 1000:.2f} km"
    return f"{meters:.0f} m"


def format_duration(td: timedelta | None) -> str:
    if td is None:
        return "—"
    total = int(td.total_seconds())
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}"
