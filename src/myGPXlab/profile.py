"""Perfil de elevación dibujado con toga.Canvas."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections.abc import Callable

import toga
from toga.colors import rgb, rgba
from toga.constants import Baseline
from toga.fonts import SYSTEM, Font
from toga.style import Pack

from .gpx import GpxTrack, format_distance
from .slope import GRADE_BANDS, Climb, find_climbs

PROFILE_HEIGHT = 190

MARGIN_LEFT = 52
MARGIN_RIGHT = 16
MARGIN_TOP = 26
MARGIN_BOTTOM = 26

BACKGROUND = "#fbfbfb"
GRID = "#e3e3e3"
AXIS_TEXT = "#555555"
TITLE_TEXT = "#222222"

FONT = Font(SYSTEM, 10)
TITLE_FONT = Font(SYSTEM, 11, weight="bold")


def _nice_step(span: float, max_ticks: int) -> float:
    """Paso "redondo" (1, 2, 2.5, 5 × 10^n) para las marcas de un eje."""
    if span <= 0:
        return 1.0
    raw = span / max(1, max_ticks)
    mag = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * mag:
            return m * mag
    return 10 * mag


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


class ProfileView:
    """Muestra el perfil (distancia/altitud) de la ruta seleccionada.

    Al pulsar o arrastrar sobre el perfil se llama a `on_cursor` con el índice
    del punto del track más cercano, para poder marcarlo en el mapa.
    """

    def __init__(self, on_cursor: Callable[[int | None], None] | None = None):
        self.on_cursor = on_cursor
        self.track: GpxTrack | None = None
        self.color = "#1f77b4"
        self._dist: list[float] = []
        self._ele: list[float] = []
        self._idx: list[int] = []
        self._climbs: list[Climb] = []
        self._cursor: int | None = None  # posición en self._dist
        self._size = (0, 0)
        self.widget = toga.Canvas(
            style=Pack(height=PROFILE_HEIGHT),
            on_resize=self._on_resize,
            on_press=self._on_touch,
            on_drag=self._on_touch,
        )

    # -- API pública ---------------------------------------------------------

    def set_track(self, track: GpxTrack | None, color: str | None = None) -> None:
        self.track = track
        if color:
            self.color = color
        if track is not None:
            self._dist, self._ele, self._idx = track.profile()
        else:
            self._dist, self._ele, self._idx = [], [], []
        self._climbs = find_climbs(self._dist, self._ele)
        self._cursor = None
        self.redraw()

    def set_color(self, color: str) -> None:
        self.color = color
        self.redraw()

    # -- eventos -------------------------------------------------------------

    def _on_resize(self, widget, width, height, **kwargs):
        self._size = (width, height)
        self.redraw()

    def _plot_box(self) -> tuple[float, float, float, float]:
        w, h = self._size
        return (
            MARGIN_LEFT,
            MARGIN_TOP,
            max(1.0, w - MARGIN_LEFT - MARGIN_RIGHT),
            max(1.0, h - MARGIN_TOP - MARGIN_BOTTOM),
        )

    def _on_touch(self, widget, x, y, **kwargs):
        if len(self._dist) < 2:
            return
        left, _, width, _ = self._plot_box()
        frac = min(1.0, max(0.0, (x - left) / width))
        target = self._dist[0] + frac * (self._dist[-1] - self._dist[0])
        i = bisect_left(self._dist, target)
        if i > 0 and (i == len(self._dist) or target - self._dist[i - 1] < self._dist[i] - target):
            i -= 1
        self._cursor = i
        self.redraw()
        if self.on_cursor:
            self.on_cursor(self._idx[i])

    # -- dibujo --------------------------------------------------------------

    def _text(self, text: str, x: float, y: float, *, font=FONT, color=AXIS_TEXT,
              align: str = "left", baseline=Baseline.MIDDLE) -> None:
        c = self.widget
        if align != "left":
            tw, _ = c.measure_text(text, font=font)
            x -= tw if align == "right" else tw / 2
        c.fill_style = color
        c.fill_text(text, x, y, font=font, baseline=baseline)

    def _ele_at(self, km: float) -> float:
        """Altitud interpolada en una distancia (km) del perfil."""
        d, e = self._dist, self._ele
        i = bisect_left(d, km)
        if i <= 0:
            return e[0]
        if i >= len(d):
            return e[-1]
        if d[i] == d[i - 1]:
            return e[i]
        return e[i - 1] + (e[i] - e[i - 1]) * (km - d[i - 1]) / (d[i] - d[i - 1])

    def _draw_legend(self, width: float, min_x: float) -> None:
        """Leyenda de colores de pendiente, arriba a la derecha (si cabe)."""
        c = self.widget
        items = []
        total = 0.0
        for _, _, color, label in GRADE_BANDS:
            lw, _ = c.measure_text(label, font=FONT)
            items.append((color, label, lw))
            total += 10 + 4 + lw + 12
        x = width - MARGIN_RIGHT - total + 12
        if x < min_x:
            return
        for color, label, lw in items:
            c.begin_path()
            c.rect(x, 8, 10, 10)
            c.fill(color=color)
            self._text(label, x + 14, 13)
            x += 10 + 4 + lw + 12

    def redraw(self) -> None:
        c = self.widget
        c.root_state.drawing_actions.clear()
        w, h = self._size
        if w <= 0 or h <= 0:
            c.redraw()
            return

        # Fondo
        c.begin_path()
        c.rect(0, 0, w, h)
        c.fill(color=BACKGROUND)

        if self.track is None:
            self._text("Abre un fichero GPX para ver aquí su perfil de elevación.",
                       w / 2, h / 2, align="center")
            c.redraw()
            return

        st = self.track.stats
        title = f"{self.track.activity.emoji}  {self.track.name}"
        info = f"{format_distance(st.distance_m)}   ↗ {st.gain_m:.0f} m   ↘ {st.loss_m:.0f} m"
        if st.min_ele is not None:
            info += f"   min {st.min_ele:.0f} m · max {st.max_ele:.0f} m"
        self._text(title, MARGIN_LEFT, 13, font=TITLE_FONT, color=TITLE_TEXT)
        tw, _ = c.measure_text(title, font=TITLE_FONT)
        self._text(info, MARGIN_LEFT + tw + 16, 13)
        iw, _ = c.measure_text(info, font=FONT)
        if self._climbs:
            self._draw_legend(w, MARGIN_LEFT + tw + 16 + iw + 24)

        if len(self._dist) < 2:
            self._text("Esta ruta no tiene datos de altitud.", w / 2, h / 2, align="center")
            c.redraw()
            return

        left, top, pw, ph = self._plot_box()
        x0, x1 = self._dist[0], self._dist[-1]
        e_min, e_max = min(self._ele), max(self._ele)
        # Margen vertical para que el perfil no toque los bordes.
        pad = max(10.0, (e_max - e_min) * 0.08)
        y0, y1 = e_min - pad, e_max + pad
        x_span = max(1e-6, x1 - x0)

        def sx(d: float) -> float:
            return left + (d - x0) / x_span * pw

        def sy(e: float) -> float:
            return top + ph - (e - y0) / (y1 - y0) * ph

        # Rejilla y etiquetas del eje Y (altitud)
        step = _nice_step(y1 - y0, max(2, int(ph / 28)))
        e = math.ceil(y0 / step) * step
        while e <= y1:
            y = sy(e)
            c.begin_path()
            c.move_to(left, y)
            c.line_to(left + pw, y)
            c.stroke(color=GRID, line_width=1)
            self._text(f"{e:.0f}", left - 6, y, align="right")
            e += step
        self._text("m", 6, top - 2, baseline=Baseline.BOTTOM)

        # Rejilla y etiquetas del eje X (distancia)
        step = _nice_step(x_span, max(2, int(pw / 70)))
        d = math.ceil(x0 / step) * step
        while d <= x1 + 1e-9:
            x = sx(d)
            c.begin_path()
            c.move_to(x, top)
            c.line_to(x, top + ph)
            c.stroke(color=GRID, line_width=1)
            # Sin decimales sobrantes: 2.5 → "2.5", 5.0 → "5".
            label = f"{d:.2f}".rstrip("0").rstrip(".")
            if x < left + pw - 30:  # deja sitio a la unidad "km"
                self._text(label, x, top + ph + 12, align="center")
            d += step
        self._text("km", left + pw, top + ph + 12, align="right")

        # Submuestreo: como mucho ~2 puntos por píxel.
        n = len(self._dist)
        stride = max(1, int(n / (pw * 2)))
        indices = list(range(0, n, stride))
        if indices[-1] != n - 1:
            indices.append(n - 1)

        r, g, b = _hex_to_rgb(self.color)

        # Área bajo la curva
        c.begin_path()
        c.move_to(sx(self._dist[0]), top + ph)
        for i in indices:
            c.line_to(sx(self._dist[i]), sy(self._ele[i]))
        c.line_to(sx(self._dist[-1]), top + ph)
        c.close_path()
        c.fill(color=rgba(r, g, b, 0.22))

        # Pendiente de las subidas: cada tramo, relleno con el color de su banda.
        bottom = top + ph
        for climb in self._climbs:
            for sec in climb.sections:
                lo = bisect_left(self._dist, sec.start_km)
                hi = bisect_left(self._dist, sec.end_km)
                c.begin_path()
                c.move_to(sx(sec.start_km), bottom)
                c.line_to(sx(sec.start_km), sy(self._ele_at(sec.start_km)))
                for i in range(lo, hi):
                    if sec.start_km < self._dist[i] < sec.end_km:
                        c.line_to(sx(self._dist[i]), sy(self._ele[i]))
                c.line_to(sx(sec.end_km), sy(self._ele_at(sec.end_km)))
                c.line_to(sx(sec.end_km), bottom)
                c.close_path()
                c.fill(color=sec.color)

        # Línea del perfil
        c.begin_path()
        c.move_to(sx(self._dist[0]), sy(self._ele[0]))
        for i in indices[1:]:
            c.line_to(sx(self._dist[i]), sy(self._ele[i]))
        c.stroke(color=rgb(r, g, b), line_width=2)

        # Marco
        c.begin_path()
        c.rect(left, top, pw, ph)
        c.stroke(color="#c8c8c8", line_width=1)

        # Cursor
        if self._cursor is not None:
            i = self._cursor
            cx, cy = sx(self._dist[i]), sy(self._ele[i])
            c.begin_path()
            c.move_to(cx, top)
            c.line_to(cx, top + ph)
            c.stroke(color="#333333", line_width=1, line_dash=[4, 3])
            c.begin_path()
            c.arc(cx, cy, 5)
            c.fill(color=rgb(r, g, b))
            c.begin_path()
            c.arc(cx, cy, 5)
            c.stroke(color="#ffffff", line_width=2)
            label = f"{self._dist[i]:.2f} km · {self._ele[i]:.0f} m"
            lw, _ = c.measure_text(label, font=FONT)
            bx = cx + 8 if cx + 8 + lw + 8 < left + pw else cx - 8 - lw - 8
            by = top + 4
            c.begin_path()
            c.rect(bx, by, lw + 8, 18)
            c.fill(color=rgba(255, 255, 255, 0.92))
            c.begin_path()
            c.rect(bx, by, lw + 8, 18)
            c.stroke(color="#999999", line_width=1)
            self._text(label, bx + 4, by + 9, color=TITLE_TEXT)

        c.redraw()
