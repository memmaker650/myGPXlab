"""
App to manage GPX files. Edit metadata, little modifs, see route profile, etc.
"""

from __future__ import annotations

import asyncio
import itertools
import sys
from dataclasses import dataclass
from pathlib import Path

import toga
from toga.sources import ListSource
from toga.style import Pack

from .gpx import (
    Activity,
    GpxError,
    GpxTrack,
    format_distance,
    format_duration,
    parse_gpx,
)
from .icons import PALETTE, color_icon
from .mappanel import MapPanel
from .profile import ProfileView

SIDEBAR_WIDTH = 300

COLOR_NAMES = [
    "Rojo",
    "Azul",
    "Verde",
    "Naranja",
    "Violeta",
    "Turquesa",
    "Magenta",
    "Marrón",
    "Oliva",
    "Azul marino",
]

IS_MOBILE = toga.platform.current_platform in {"iOS", "android"}


@dataclass
class LoadedTrack:
    id: int
    track: GpxTrack
    color: str
    visible: bool = True

    @property
    def title(self) -> str:
        return f"{self.track.activity.emoji}  {self.track.name}"

    @property
    def subtitle(self) -> str:
        st = self.track.stats
        parts = [format_distance(st.distance_m)]
        if self.track.has_elevation:
            parts.append(f"↗ {st.gain_m:.0f} m")
        parts.append(self.track.activity.label)
        if not self.visible:
            parts.append("oculta")
        return " · ".join(parts)


class myGPXlab(toga.App):
    def startup(self):
        self.tracks: dict[int, LoadedTrack] = {}
        self.selected_id: int | None = None
        self._ids = itertools.count(1)
        self._updating_detail = False

        self.map = MapPanel(on_select_track=self.select_track)
        self.profile = ProfileView(on_cursor=self.on_profile_cursor)

        sidebar = self.build_sidebar()
        right = toga.Box(
            style=Pack(direction="column", flex=1),
            children=[self.map.widget, toga.Divider(), self.profile.widget],
        )

        if IS_MOBILE:
            # En iPhone no hay SplitContainer: pestañas "Rutas" y "Mapa".
            content = toga.OptionContainer(
                content=[("Rutas", sidebar), ("Mapa", right)],
            )
            self.option_container = content
        else:
            self.option_container = None
            content = toga.SplitContainer(content=[(sidebar, 1), (right, 4)])

        self.build_commands()

        self.main_window = toga.MainWindow(
            title=self.formal_name,
            size=(1320, 860),
        )
        self.main_window.content = content
        self.main_window.show()
        self.update_detail()

    async def on_running(self):
        # Permite abrir ficheros desde la línea de comandos:
        #   briefcase dev -- ruta1.gpx ruta2.gpx
        paths = [Path(a) for a in sys.argv[1:] if a.lower().endswith(".gpx")]
        if paths:
            await self.load_files(paths)

    # ------------------------------------------------------------------
    # Construcción de la interfaz
    # ------------------------------------------------------------------

    def build_sidebar(self) -> toga.Box:
        title = toga.Label(
            "Rutas GPX", style=Pack(font_size=15, font_weight="bold", flex=1)
        )
        open_btn = toga.Button("Abrir…", on_press=self.on_open)
        header = toga.Box(
            style=Pack(direction="row", align_items="center", margin_bottom=8),
            children=[title, open_btn],
        )

        self.track_source = ListSource(accessors=["title", "subtitle", "icon", "track_id"])
        self.track_list = toga.DetailedList(
            data=self.track_source,
            style=Pack(flex=1),
            primary_action="Quitar",
            on_primary_action=self.on_remove_row,
            secondary_action="Mostrar / ocultar",
            on_secondary_action=self.on_toggle_row,
            on_select=self.on_list_select,
        )

        # --- Panel de detalle de la ruta seleccionada ---
        self.detail_title = toga.Label(
            "Ninguna ruta seleccionada", style=Pack(font_weight="bold", margin_bottom=4)
        )
        self.detail_info = toga.Label("", style=Pack(margin_bottom=6))

        self.activity_select = toga.Selection(
            items=[a.label for a in Activity],
            on_change=self.on_activity_change,
            style=Pack(flex=1),
        )
        self.color_select = toga.Selection(
            items=COLOR_NAMES, on_change=self.on_color_change, style=Pack(flex=1)
        )
        self.visible_switch = toga.Switch("Visible en el mapa", on_change=self.on_visible_change)
        self.fit_btn = toga.Button("Centrar en el mapa", on_press=self.on_fit_selected)
        self.remove_btn = toga.Button("Quitar", on_press=self.on_remove_selected)

        def row(label: str, widget: toga.Widget) -> toga.Box:
            return toga.Box(
                style=Pack(direction="row", align_items="center", margin_bottom=4),
                children=[toga.Label(label, style=Pack(width=70)), widget],
            )

        self.detail_box = toga.Box(
            style=Pack(direction="column"),
            children=[
                self.detail_title,
                self.detail_info,
                row("Actividad", self.activity_select),
                row("Color", self.color_select),
                self.visible_switch,
                toga.Box(
                    style=Pack(direction="row", margin_top=6),
                    children=[self.fit_btn, toga.Box(style=Pack(flex=1)), self.remove_btn],
                ),
            ],
        )

        # --- Opciones globales del mapa ---
        self.points_switch = toga.Switch(
            "Mostrar puntos GPX (zoom ≥ 13)", value=True, on_change=self.on_points_change
        )
        fit_all_btn = toga.Button("Ver todas las rutas", on_press=self.on_fit_all)

        return toga.Box(
            style=Pack(direction="column", margin=10, width=None if IS_MOBILE else SIDEBAR_WIDTH),
            children=[
                header,
                self.track_list,
                toga.Divider(style=Pack(margin_top=8, margin_bottom=8)),
                self.detail_box,
                toga.Divider(style=Pack(margin_top=8, margin_bottom=8)),
                self.points_switch,
                toga.Box(style=Pack(margin_top=6), children=[fit_all_btn]),
            ],
        )

    def build_commands(self) -> None:
        open_cmd = toga.Command(
            self.on_open,
            text="Abrir GPX…",
            shortcut=toga.Key.MOD_1 + "o",
            group=toga.Group.FILE,
            section=0,
            order=1,
        )
        remove_cmd = toga.Command(
            self.on_remove_selected,
            text="Quitar ruta seleccionada",
            shortcut=toga.Key.MOD_1 + toga.Key.BACKSPACE,
            group=toga.Group.FILE,
            section=0,
            order=2,
        )
        fit_cmd = toga.Command(
            self.on_fit_all,
            text="Ver todas las rutas",
            shortcut=toga.Key.MOD_1 + "0",
            group=toga.Group.VIEW,
        )
        self.commands.add(open_cmd, remove_cmd, fit_cmd)

    # ------------------------------------------------------------------
    # Carga y gestión de rutas
    # ------------------------------------------------------------------

    async def on_open(self, widget=None, **kwargs):
        paths = await self.main_window.dialog(
            toga.OpenFileDialog(
                "Abrir ficheros GPX",
                file_types=["gpx"],
                multiple_select=True,
            )
        )
        if paths:
            await self.load_files(paths)

    async def load_files(self, paths: list[Path]) -> None:
        errors = []
        last_id = None
        for path in paths:
            try:
                track = await asyncio.to_thread(parse_gpx, path)
            except (GpxError, OSError) as exc:
                errors.append(f"{Path(path).name}: {exc}")
                continue
            last_id = self.add_track(track)

        if last_id is not None:
            self.select_track(last_id)
            if len(paths) > 1:
                self.map.fit_all()
            else:
                self.map.fit_track(last_id)

        if errors:
            await self.main_window.dialog(
                toga.ErrorDialog("No se pudieron abrir algunos ficheros", "\n".join(errors))
            )

    def next_color(self) -> str:
        used = [t.color for t in self.tracks.values()]
        for color in PALETTE:
            if color not in used:
                return color
        return PALETTE[len(self.tracks) % len(PALETTE)]

    def add_track(self, track: GpxTrack) -> int:
        loaded = LoadedTrack(id=next(self._ids), track=track, color=self.next_color())
        self.tracks[loaded.id] = loaded
        self.track_source.append(
            {
                "title": loaded.title,
                "subtitle": loaded.subtitle,
                "icon": color_icon(loaded.color),
                "track_id": loaded.id,
            }
        )
        self.map.add_track(loaded.id, track, loaded.color)
        return loaded.id

    def _row_for(self, track_id: int):
        for row in self.track_source:
            if row.track_id == track_id:
                return row
        return None

    def refresh_row(self, loaded: LoadedTrack) -> None:
        row = self._row_for(loaded.id)
        if row is not None:
            row.title = loaded.title
            row.subtitle = loaded.subtitle
            row.icon = color_icon(loaded.color, faded=not loaded.visible)

    def remove_track(self, track_id: int) -> None:
        loaded = self.tracks.pop(track_id, None)
        if loaded is None:
            return
        row = self._row_for(track_id)
        if row is not None:
            self.track_source.remove(row)
        self.map.remove_track(track_id)
        if self.selected_id == track_id:
            self.selected_id = None
            self.map.hide_cursor()
            self.select_track(next(iter(self.tracks), None))

    def select_track(self, track_id: int | None) -> None:
        if track_id is not None and track_id not in self.tracks:
            track_id = None
        self.selected_id = track_id
        loaded = self.tracks.get(track_id) if track_id is not None else None
        self.map.select(track_id)
        self.map.hide_cursor()
        if loaded:
            self.profile.set_track(loaded.track, loaded.color)
        else:
            self.profile.set_track(None)
        self.update_detail()

    @property
    def selected(self) -> LoadedTrack | None:
        return self.tracks.get(self.selected_id) if self.selected_id is not None else None

    def update_detail(self) -> None:
        loaded = self.selected
        self._updating_detail = True
        try:
            enabled = loaded is not None
            for w in (
                self.activity_select,
                self.color_select,
                self.visible_switch,
                self.fit_btn,
                self.remove_btn,
            ):
                w.enabled = enabled
            if not loaded:
                self.detail_title.text = "Ninguna ruta seleccionada"
                self.detail_info.text = "Abre uno o varios ficheros GPX (⌘O)."
                return

            t = loaded.track
            st = t.stats
            lines = [
                f"Distancia: {format_distance(st.distance_m)}",
                f"Puntos: {st.num_points}   Segmentos: {len(t.segments)}",
                f"Recorrido: {t.shape.label}"
                + ("  (con sentido en el mapa)" if t.shape.shows_direction else ""),
            ]
            if t.has_elevation:
                lines.append(f"Desnivel: ↗ {st.gain_m:.0f} m   ↘ {st.loss_m:.0f} m")
                lines.append(f"Altitud: {st.min_ele:.0f} – {st.max_ele:.0f} m")
            else:
                lines.append("Sin datos de altitud")
            if st.start_time:
                lines.append(f"Fecha: {st.start_time.astimezone():%d/%m/%Y %H:%M}")
                lines.append(
                    f"Tiempo: {format_duration(st.duration)}"
                    f"   en movimiento: {format_duration(st.moving_time)}"
                )
                if st.avg_speed_kmh:
                    lines.append(f"Velocidad media: {st.avg_speed_kmh:.1f} km/h")
            if t.waypoints:
                lines.append(f"Waypoints: {len(t.waypoints)}")
            if t.path:
                lines.append(f"Fichero: {t.path.name}")

            self.detail_title.text = t.name
            self.detail_info.text = "\n".join(lines)
            self.activity_select.value = t.activity.label
            self.color_select.value = (
                COLOR_NAMES[PALETTE.index(loaded.color)]
                if loaded.color in PALETTE
                else COLOR_NAMES[0]
            )
            self.visible_switch.value = loaded.visible
        finally:
            self._updating_detail = False

    # ------------------------------------------------------------------
    # Manejadores de eventos
    # ------------------------------------------------------------------

    def on_list_select(self, widget, **kwargs):
        row = widget.selection
        if row is not None and row.track_id != self.selected_id:
            self.select_track(row.track_id)

    def on_remove_row(self, widget, row, **kwargs):
        self.remove_track(row.track_id)

    def on_toggle_row(self, widget, row, **kwargs):
        loaded = self.tracks.get(row.track_id)
        if loaded:
            self.set_visible(loaded, not loaded.visible)

    def on_remove_selected(self, widget=None, **kwargs):
        if self.selected_id is not None:
            self.remove_track(self.selected_id)

    def set_visible(self, loaded: LoadedTrack, visible: bool) -> None:
        loaded.visible = visible
        self.map.set_visible(loaded.id, visible)
        self.refresh_row(loaded)
        if loaded.id == self.selected_id:
            self.update_detail()

    def on_visible_change(self, widget, **kwargs):
        if self._updating_detail or not self.selected:
            return
        self.set_visible(self.selected, widget.value)

    def on_activity_change(self, widget, **kwargs):
        if self._updating_detail or not self.selected or widget.value is None:
            return
        loaded = self.selected
        loaded.track.activity = Activity.from_label(widget.value)
        self.refresh_row(loaded)
        self.profile.redraw()

    def on_color_change(self, widget, **kwargs):
        if self._updating_detail or not self.selected or widget.value is None:
            return
        loaded = self.selected
        loaded.color = PALETTE[COLOR_NAMES.index(widget.value)]
        self.refresh_row(loaded)
        self.map.set_color(loaded.id, loaded.color)
        self.profile.set_color(loaded.color)

    def on_fit_selected(self, widget=None, **kwargs):
        if self.selected_id is not None:
            self.map.fit_track(self.selected_id)
            if self.option_container is not None:
                self.option_container.current_tab = 1

    def on_fit_all(self, widget=None, **kwargs):
        self.map.fit_all()

    def on_points_change(self, widget, **kwargs):
        self.map.set_show_points(widget.value)

    def on_profile_cursor(self, point_index: int | None) -> None:
        loaded = self.selected
        if loaded is None or point_index is None:
            self.map.hide_cursor()
            return
        p = loaded.track.points[point_index]
        self.map.set_cursor(p.lat, p.lon, loaded.color)


def main():
    # Valores iguales a los de pyproject.toml. Briefcase los aporta como
    # metadatos del paquete, pero así la app también arranca con
    # `python -m myGPXlab` (p. ej. desde PyCharm) sin instalarla.
    return myGPXlab(formal_name="myGPXlab", app_id="com.skullwithgasmask.myGPXlab")
