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
from .library import (
    Folder,
    LibraryData,
    TrackEntry,
    library_path,
    load_library,
    save_library,
)
from .libraryview import FOLDER, TRACK, create_library_view
from .mappanel import MapPanel
from .profile import ProfileView

SIDEBAR_WIDTH = 320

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

NO_FOLDER_LABEL = "(Sin carpeta)"
NEW_FOLDER_NAME = "Nueva carpeta"

IS_MOBILE = toga.platform.current_platform in {"iOS", "android"}


@dataclass
class LoadedTrack:
    id: int
    track: GpxTrack
    color: str
    visible: bool = True
    folder_id: int | None = None

    @property
    def label(self) -> tuple[toga.Image, str]:
        """Icono y texto de la fila en la lista de la barra lateral."""
        st = self.track.stats
        text = f"{self.track.activity.emoji} {self.track.name} · {format_distance(st.distance_m)}"
        if not self.visible:
            text += " (oculta)"
        return color_icon(self.color, faded=not self.visible), text


class myGPXlab(toga.App):
    def startup(self):
        self.tracks: dict[int, LoadedTrack] = {}
        self.folders: dict[int, Folder] = {}
        self.selected_id: int | None = None  # ruta seleccionada
        self.selected_folder_id: int | None = None  # carpeta seleccionada
        self._track_ids = itertools.count(1)
        self._updating_detail = False
        self._restoring = False
        self.library_file = library_path(self.paths.data)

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
        await self.restore_library()
        # Permite abrir ficheros desde la línea de comandos:
        #   briefcase dev -- ruta1.gpx ruta2.gpx
        paths = [Path(a) for a in sys.argv[1:] if a.lower().endswith(".gpx")]
        if paths:
            await self.load_files(paths)
        elif self.tracks:
            self.map.fit_all()

    # ------------------------------------------------------------------
    # Construcción de la interfaz
    # ------------------------------------------------------------------

    def build_sidebar(self) -> toga.Box:
        title = toga.Label("Rutas GPX", style=Pack(font_size=15, font_weight="bold", flex=1))
        open_btn = toga.Button("Abrir…", on_press=self.on_open)
        folder_btn = toga.Button("Nueva carpeta", on_press=self.on_new_folder, style=Pack(margin_left=4))
        header = toga.Box(
            style=Pack(direction="row", align_items="center", margin_bottom=8),
            children=[title, open_btn, folder_btn],
        )

        self.library_view = create_library_view(
            on_select=self.on_library_select,
            on_activate=self.on_library_activate,
            on_drop_track=self.move_track,
            mobile=IS_MOBILE,
        )
        hint = (
            "Arrastra las rutas a las carpetas."
            if self.library_view.supports_drag
            else "Cambia una ruta de carpeta desde su ficha."
        )
        self.hint_label = toga.Label(hint, style=Pack(font_size=10, color="#888888", margin_top=4))

        # --- Ficha de la ruta seleccionada ---
        self.detail_title = toga.Label("", style=Pack(font_weight="bold", margin_bottom=4))
        self.detail_info = toga.Label("", style=Pack(margin_bottom=6))
        self.activity_select = toga.Selection(
            items=[a.label for a in Activity],
            on_change=self.on_activity_change,
            style=Pack(flex=1),
        )
        self.color_select = toga.Selection(
            items=COLOR_NAMES, on_change=self.on_color_change, style=Pack(flex=1)
        )
        self.folder_select = toga.Selection(
            items=[{"name": NO_FOLDER_LABEL, "id": None}],
            accessor="name",
            on_change=self.on_folder_select_change,
            style=Pack(flex=1),
        )
        self.visible_switch = toga.Switch("Visible en el mapa", on_change=self.on_visible_change)

        def row(label: str, widget: toga.Widget) -> toga.Box:
            return toga.Box(
                style=Pack(direction="row", align_items="center", margin_bottom=4),
                children=[toga.Label(label, style=Pack(width=70)), widget],
            )

        self.track_panel = toga.Box(
            style=Pack(direction="column"),
            children=[
                self.detail_title,
                self.detail_info,
                row("Actividad", self.activity_select),
                row("Color", self.color_select),
                row("Carpeta", self.folder_select),
                self.visible_switch,
                toga.Box(
                    style=Pack(direction="row", margin_top=6),
                    children=[
                        toga.Button("Centrar en el mapa", on_press=self.on_fit_selected),
                        toga.Box(style=Pack(flex=1)),
                        toga.Button("Quitar ruta", on_press=self.on_remove_selected),
                    ],
                ),
            ],
        )

        # --- Ficha de la carpeta seleccionada ---
        self.folder_name_input = toga.TextInput(
            style=Pack(flex=1), on_confirm=self.on_rename_folder
        )
        self.folder_info = toga.Label("", style=Pack(margin_top=6, margin_bottom=6))
        self.folder_panel = toga.Box(
            style=Pack(direction="column"),
            children=[
                toga.Label("📁 Carpeta", style=Pack(font_weight="bold", margin_bottom=4)),
                toga.Box(
                    style=Pack(direction="row", align_items="center"),
                    children=[
                        self.folder_name_input,
                        toga.Button("Renombrar", on_press=self.on_rename_folder, style=Pack(margin_left=4)),
                    ],
                ),
                self.folder_info,
                toga.Box(
                    style=Pack(direction="row"),
                    children=[
                        toga.Button("Ver sus rutas en el mapa", on_press=self.on_fit_folder),
                        toga.Box(style=Pack(flex=1)),
                        toga.Button("Eliminar carpeta", on_press=self.on_delete_folder),
                    ],
                ),
            ],
        )

        self.empty_panel = toga.Label(
            "Abre uno o varios ficheros GPX (⌘O) o crea una carpeta.",
            style=Pack(margin_bottom=6),
        )
        self.detail_container = toga.Box(style=Pack(direction="column"))

        # --- Opciones globales del mapa ---
        self.points_switch = toga.Switch(
            "Mostrar puntos GPX (zoom ≥ 13)", value=True, on_change=self.on_points_change
        )
        fit_all_btn = toga.Button("Ver todas las rutas", on_press=self.on_fit_all)

        return toga.Box(
            style=Pack(direction="column", margin=10, width=None if IS_MOBILE else SIDEBAR_WIDTH),
            children=[
                header,
                self.library_view.widget,
                self.hint_label,
                toga.Divider(style=Pack(margin_top=8, margin_bottom=8)),
                self.detail_container,
                toga.Divider(style=Pack(margin_top=8, margin_bottom=8)),
                self.points_switch,
                toga.Box(style=Pack(margin_top=6), children=[fit_all_btn]),
            ],
        )

    def build_commands(self) -> None:
        self.commands.add(
            toga.Command(
                self.on_open,
                text="Abrir GPX…",
                shortcut=toga.Key.MOD_1 + "o",
                group=toga.Group.FILE,
                section=0,
                order=1,
            ),
            toga.Command(
                self.on_new_folder,
                text="Nueva carpeta",
                shortcut=toga.Key.MOD_1 + toga.Key.SHIFT + "n",
                group=toga.Group.FILE,
                section=0,
                order=2,
            ),
            toga.Command(
                self.on_remove_selected,
                text="Quitar ruta o carpeta seleccionada",
                shortcut=toga.Key.MOD_1 + toga.Key.BACKSPACE,
                group=toga.Group.FILE,
                section=0,
                order=3,
            ),
            toga.Command(
                self.on_fit_all,
                text="Ver todas las rutas",
                shortcut=toga.Key.MOD_1 + "0",
                group=toga.Group.VIEW,
            ),
        )

    # ------------------------------------------------------------------
    # Biblioteca (persistencia)
    # ------------------------------------------------------------------

    def save_library(self) -> None:
        if self._restoring:
            return
        data = LibraryData(
            folders=list(self.folders.values()),
            tracks=[
                TrackEntry(
                    path=str(Path(t.track.path).resolve()),
                    folder=t.folder_id,
                    color=t.color,
                    activity=t.track.activity.value,
                    visible=t.visible,
                )
                for t in self.tracks.values()
                if t.track.path is not None
            ],
        )
        try:
            save_library(self.library_file, data)
        except OSError as exc:
            print(f"No se pudo guardar la biblioteca: {exc}", file=sys.stderr)

    async def restore_library(self) -> None:
        data = load_library(self.library_file)
        self._restoring = True
        missing = []
        try:
            for folder in data.folders:
                self.add_folder(folder)
            for entry in data.tracks:
                path = Path(entry.path)
                try:
                    track = await asyncio.to_thread(parse_gpx, path)
                except (GpxError, OSError):
                    missing.append(path.name)
                    continue
                if entry.activity:
                    try:
                        track.activity = Activity(entry.activity)
                    except ValueError:
                        pass
                self.add_track(
                    track,
                    folder_id=entry.folder,
                    color=entry.color,
                    visible=entry.visible,
                )
        finally:
            self._restoring = False
        if missing:
            self.save_library()  # quita de la biblioteca los que ya no existen
            await self.main_window.dialog(
                toga.InfoDialog(
                    "Rutas no encontradas",
                    "Estos ficheros ya no existen y se han quitado de la lista:\n"
                    + "\n".join(missing),
                )
            )

    # ------------------------------------------------------------------
    # Carpetas
    # ------------------------------------------------------------------

    def folder_label(self, folder: Folder) -> tuple[None, str]:
        count = sum(1 for t in self.tracks.values() if t.folder_id == folder.id)
        return None, f"📁 {folder.name}  ({count})"

    def refresh_folder(self, folder_id: int | None) -> None:
        if folder_id is not None and folder_id in self.folders:
            self.library_view.update_folder(folder_id, self.folder_label(self.folders[folder_id]))

    def refresh_folder_choices(self) -> None:
        """Actualiza el desplegable "Carpeta" de la ficha de ruta."""
        self._updating_detail = True
        try:
            self.folder_select.items = [{"name": NO_FOLDER_LABEL, "id": None}] + [
                {"name": f.name, "id": f.id}
                for f in sorted(self.folders.values(), key=lambda f: f.name.lower())
            ]
        finally:
            self._updating_detail = False

    def add_folder(self, folder: Folder) -> None:
        self.folders[folder.id] = folder
        self.library_view.add_folder(folder.id, self.folder_label(folder))
        self.refresh_folder_choices()

    def unique_folder_name(self, base: str, exclude: int | None = None) -> str:
        names = {f.name.lower() for f in self.folders.values() if f.id != exclude}
        if base.lower() not in names:
            return base
        n = 2
        while f"{base} {n}".lower() in names:
            n += 1
        return f"{base} {n}"

    def on_new_folder(self, widget=None, **kwargs):
        folder_id = max(self.folders, default=0) + 1
        folder = Folder(id=folder_id, name=self.unique_folder_name(NEW_FOLDER_NAME))
        self.add_folder(folder)
        self.save_library()
        # Se muestra su ficha con el nombre listo para cambiarlo.
        self.select_folder(folder_id)
        self.folder_name_input.focus()

    def on_rename_folder(self, widget=None, **kwargs):
        folder = self.folders.get(self.selected_folder_id)
        if folder is None:
            return
        name = self.folder_name_input.value.strip()
        if not name:
            self.folder_name_input.value = folder.name
            return
        folder.name = self.unique_folder_name(name, exclude=folder.id)
        self.folder_name_input.value = folder.name
        self.refresh_folder(folder.id)
        self.refresh_folder_choices()
        self.save_library()
        self.update_detail()

    def on_delete_folder(self, widget=None, **kwargs):
        folder_id = self.selected_folder_id
        if folder_id not in self.folders:
            return
        # Las rutas de la carpeta no se borran: pasan a estar sueltas.
        for loaded in [t for t in self.tracks.values() if t.folder_id == folder_id]:
            loaded.folder_id = None
            self.library_view.move_track(loaded.id, loaded.label, None)
        del self.folders[folder_id]
        self.library_view.remove_folder(folder_id)
        self.refresh_folder_choices()
        self.selected_folder_id = None
        self.save_library()
        self.update_detail()

    def move_track(self, track_id: int, folder_id: int | None) -> None:
        """Cuelga la ruta de una carpeta (None = sin carpeta)."""
        loaded = self.tracks.get(track_id)
        if loaded is None or (folder_id is not None and folder_id not in self.folders):
            return
        if loaded.folder_id == folder_id:
            return
        old = loaded.folder_id
        loaded.folder_id = folder_id
        self.library_view.move_track(track_id, loaded.label, folder_id)
        self.refresh_folder(old)
        self.refresh_folder(folder_id)
        self.save_library()
        self.update_detail()

    def on_fit_folder(self, widget=None, **kwargs):
        ids = [t.id for t in self.tracks.values() if t.folder_id == self.selected_folder_id]
        if ids:
            self.map.fit_tracks(ids)
            if self.option_container is not None:
                self.option_container.current_tab = 1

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
            await self.load_files(paths, folder_id=self.target_folder())

    def target_folder(self) -> int | None:
        """Carpeta donde se añaden los ficheros abiertos: la seleccionada, o la
        de la ruta seleccionada."""
        if self.selected_folder_id is not None:
            return self.selected_folder_id
        if self.selected is not None:
            return self.selected.folder_id
        return None

    def find_by_path(self, path: Path) -> LoadedTrack | None:
        resolved = Path(path).resolve()
        for t in self.tracks.values():
            if t.track.path is not None and Path(t.track.path).resolve() == resolved:
                return t
        return None

    async def load_files(self, paths: list[Path], folder_id: int | None = None) -> None:
        errors = []
        last_id = None
        for path in paths:
            if existing := self.find_by_path(path):
                last_id = existing.id  # ya estaba abierto: solo se selecciona
                continue
            try:
                track = await asyncio.to_thread(parse_gpx, path)
            except (GpxError, OSError) as exc:
                errors.append(f"{Path(path).name}: {exc}")
                continue
            last_id = self.add_track(track, folder_id=folder_id)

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

    def add_track(
        self,
        track: GpxTrack,
        folder_id: int | None = None,
        color: str | None = None,
        visible: bool = True,
    ) -> int:
        if folder_id not in self.folders:
            folder_id = None
        loaded = LoadedTrack(
            id=next(self._track_ids),
            track=track,
            color=color if color in PALETTE else self.next_color(),
            visible=visible,
            folder_id=folder_id,
        )
        self.tracks[loaded.id] = loaded
        self.library_view.add_track(loaded.id, loaded.label, folder_id)
        self.refresh_folder(folder_id)
        self.map.add_track(loaded.id, track, loaded.color)
        if not visible:
            self.map.set_visible(loaded.id, False)
        self.save_library()
        return loaded.id

    def refresh_track(self, loaded: LoadedTrack) -> None:
        self.library_view.update_track(loaded.id, loaded.label)

    def remove_track(self, track_id: int) -> None:
        loaded = self.tracks.pop(track_id, None)
        if loaded is None:
            return
        self.library_view.remove_track(track_id)
        self.refresh_folder(loaded.folder_id)
        self.map.remove_track(track_id)
        self.save_library()
        if self.selected_id == track_id:
            self.selected_id = None
            self.map.hide_cursor()
            self.select_track(None)

    def select_track(self, track_id: int | None) -> None:
        if track_id is not None and track_id not in self.tracks:
            track_id = None
        self.selected_id = track_id
        if track_id is not None:
            self.selected_folder_id = None
        loaded = self.tracks.get(track_id) if track_id is not None else None
        self.map.select(track_id)
        self.map.hide_cursor()
        if loaded:
            self.profile.set_track(loaded.track, loaded.color)
        else:
            self.profile.set_track(None)
        self.update_detail()

    def select_folder(self, folder_id: int | None) -> None:
        self.selected_folder_id = folder_id if folder_id in self.folders else None
        if self.selected_folder_id is not None:
            self.selected_id = None
            self.map.select(None)
            self.map.hide_cursor()
            self.profile.set_track(None)
        self.update_detail()

    @property
    def selected(self) -> LoadedTrack | None:
        return self.tracks.get(self.selected_id) if self.selected_id is not None else None

    def _show_panel(self, panel: toga.Widget) -> None:
        if self.detail_container.children != [panel]:
            self.detail_container.clear()
            self.detail_container.add(panel)

    def update_detail(self) -> None:
        self._updating_detail = True
        try:
            folder = self.folders.get(self.selected_folder_id)
            if folder is not None:
                self._show_folder_detail(folder)
            elif self.selected is not None:
                self._show_track_detail(self.selected)
            else:
                self._show_panel(self.empty_panel)
        finally:
            self._updating_detail = False

    def _show_folder_detail(self, folder: Folder) -> None:
        self._show_panel(self.folder_panel)
        if self.folder_name_input.value != folder.name:
            self.folder_name_input.value = folder.name
        inside = [t for t in self.tracks.values() if t.folder_id == folder.id]
        total = sum(t.track.stats.distance_m for t in inside)
        gain = sum(t.track.stats.gain_m for t in inside)
        if inside:
            self.folder_info.text = (
                f"{len(inside)} ruta{'s' if len(inside) != 1 else ''} · "
                f"{format_distance(total)} · ↗ {gain:.0f} m en total"
            )
        else:
            self.folder_info.text = (
                "Carpeta vacía. Arrastra rutas hasta ella."
                if self.library_view.supports_drag
                else "Carpeta vacía. Asigna rutas desde su ficha."
            )

    def _show_track_detail(self, loaded: LoadedTrack) -> None:
        self._show_panel(self.track_panel)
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
            COLOR_NAMES[PALETTE.index(loaded.color)] if loaded.color in PALETTE else COLOR_NAMES[0]
        )
        for item in self.folder_select.items:
            if item.id == loaded.folder_id:
                self.folder_select.value = item
                break
        self.visible_switch.value = loaded.visible

    # ------------------------------------------------------------------
    # Manejadores de eventos
    # ------------------------------------------------------------------

    def on_library_select(self, kind: str | None, ref: int | None) -> None:
        if kind == TRACK and ref != self.selected_id:
            self.select_track(ref)
        elif kind == FOLDER and ref != self.selected_folder_id:
            self.select_folder(ref)

    def on_library_activate(self, kind: str | None, ref: int | None) -> None:
        # Doble clic: en una carpeta, renombrarla; en una ruta, centrarla.
        if kind == FOLDER:
            self.select_folder(ref)
            self.folder_name_input.focus()
        elif kind == TRACK:
            self.select_track(ref)
            self.map.fit_track(ref)

    def on_remove_selected(self, widget=None, **kwargs):
        if self.selected_id is not None:
            self.remove_track(self.selected_id)
        elif self.selected_folder_id is not None:
            self.on_delete_folder()

    def set_visible(self, loaded: LoadedTrack, visible: bool) -> None:
        loaded.visible = visible
        self.map.set_visible(loaded.id, visible)
        self.refresh_track(loaded)
        self.save_library()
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
        self.refresh_track(loaded)
        self.profile.redraw()
        self.save_library()

    def on_color_change(self, widget, **kwargs):
        if self._updating_detail or not self.selected or widget.value is None:
            return
        loaded = self.selected
        loaded.color = PALETTE[COLOR_NAMES.index(widget.value)]
        self.refresh_track(loaded)
        self.map.set_color(loaded.id, loaded.color)
        self.profile.set_color(loaded.color)
        self.save_library()

    def on_folder_select_change(self, widget, **kwargs):
        if self._updating_detail or not self.selected or widget.value is None:
            return
        self.move_track(self.selected.id, widget.value.id)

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
