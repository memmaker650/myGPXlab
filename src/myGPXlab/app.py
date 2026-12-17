"""
App to manage GPX files. Edit metadata, little modifs, see route profile, etc.
"""

from __future__ import annotations

import asyncio
import itertools
import logging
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
from .collection import (
    EXTENSION as COLLECTION_EXT,
    CollectionError,
    CollectionFolder,
    CollectionTrack,
    Manifest,
    ReadResult,
    compute_changes,
    read_collection,
    read_manifest,
    write_collection,
)
from .applog import install_asyncio_handler, setup_logging
from .dialogs import ask
from .foldertree import ancestors, can_move, descendants, path_name, walk
from .icons import PALETTE, color_icon
from .library import (
    Folder,
    LibraryData,
    TrackEntry,
    library_path,
    load_library,
    new_uid,
    prune_store,
    save_library,
    store_file,
    store_gpx,
)
from .libraryview import FOLDER, TRACK, create_library_view
from .mappanel import MapPanel
from .profile import ProfileView
from .stats import RouteInfo, compute_stats
from .statsview import StatsView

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
ROOT_FOLDER_LABEL = "(Ninguna: en la raíz)"
NEW_FOLDER_NAME = "Nueva carpeta"

IS_MOBILE = toga.platform.current_platform in {"iOS", "android"}


log = logging.getLogger("myGPXlab.app")

# Azul de los botones destacados («−» y la vista activa del selector).
SELECTED_BUTTON_COLOR = "#1e6fd9"

# Líneas de recuento en los resúmenes de importar/guardar colección.
OK_MARK = "\t🟢 "
ERROR_MARK = "\t🔴 "


def _set_tooltip(widget: toga.Widget, text: str) -> None:
    """Texto de ayuda al pasar el ratón (Toga no lo ofrece; solo en macOS)."""
    try:
        widget._impl.native.toolTip = text
    except AttributeError:
        pass


@dataclass
class LoadedTrack:
    id: int
    track: GpxTrack
    color: str
    visible: bool = True
    folder_id: int | None = None
    uid: str = ""  # identificador estable (biblioteca y colecciones)
    source: str | None = None  # fichero GPX original, si se abrió del disco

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
        self.collection_path: Path | None = None  # colección .mgl abierta (⌘S)
        self.stats_visible = False

        self.map = MapPanel(on_select_track=self.select_track)
        self.profile = ProfileView(on_cursor=self.on_profile_cursor)

        sidebar = self.build_sidebar()
        # Panel derecho: mapa + perfil, o la pantalla de estadísticas en su lugar.
        self.stats_view = StatsView()
        self.stats_view.widget.style.display = "none"
        self.map_divider = toga.Divider()
        right = toga.Box(
            style=Pack(direction="column", flex=1),
            children=[
                self.build_view_selector(),
                self.map.widget,
                self.map_divider,
                self.profile.widget,
                self.stats_view.widget,
            ],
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
        install_asyncio_handler(asyncio.get_running_loop())
        await self.restore_library()
        # Permite abrir ficheros desde la línea de comandos:
        #   briefcase dev -- ruta1.gpx ruta2.gpx coleccion.mgl
        args = [Path(a) for a in sys.argv[1:]]
        if args:
            log.info("Ficheros indicados al arrancar: %s", ", ".join(map(str, args)))
        for path in [a for a in args if a.suffix.lower() == f".{COLLECTION_EXT}"]:
            await self.import_collection(path)
        paths = [a for a in args if a.suffix.lower() == ".gpx"]
        if paths:
            await self.load_files(paths)
        elif self.tracks:
            self.map.fit_all()

    # ------------------------------------------------------------------
    # Construcción de la interfaz
    # ------------------------------------------------------------------

    def build_sidebar(self) -> toga.Box:
        self.library_view = create_library_view(
            on_select=self.on_library_select,
            on_activate=self.on_library_activate,
            on_drop_track=self.move_track,
            mobile=IS_MOBILE,
            on_drop_folder=self.move_folder,
            can_drop_folder=self.can_move_folder,
        )

        title = toga.Label("Rutas GPX", style=Pack(font_size=15, font_weight="bold", flex=1))
        buttons: list[toga.Widget] = []
        if self.library_view.supports_collapse:
            # Como «Collapse All» de Eclipse: pliega todas las carpetas.
            collapse_btn = toga.Button(
                "−",
                on_press=self.on_collapse_all,
                style=Pack(
                    width=32,
                    margin_right=4,
                    background_color=SELECTED_BUTTON_COLOR,
                    color="#ffffff",
                    font_weight="bold",
                ),
            )
            _set_tooltip(collapse_btn, "Plegar todas las carpetas")
            buttons.append(collapse_btn)
        buttons.append(toga.Button("Abrir…", on_press=self.on_open))
        buttons.append(
            toga.Button("Nueva carpeta", on_press=self.on_new_folder, style=Pack(margin_left=4))
        )
        header = toga.Box(
            style=Pack(direction="row", align_items="center", margin_bottom=8),
            children=[title, *buttons],
        )
        hint = (
            "Arrastra rutas y carpetas a otras carpetas."
            if self.library_view.supports_drag
            else "Cambia rutas y carpetas de sitio desde su ficha."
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
        self.folder_parent_select = toga.Selection(
            items=[{"name": ROOT_FOLDER_LABEL, "id": None}],
            accessor="name",
            on_change=self.on_folder_parent_change,
            style=Pack(flex=1),
        )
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
                toga.Box(
                    style=Pack(direction="row", align_items="center", margin_top=4),
                    children=[
                        toga.Label("Dentro de", style=Pack(width=70)),
                        self.folder_parent_select,
                    ],
                ),
                self.folder_info,
                toga.Box(
                    style=Pack(direction="row", margin_bottom=4),
                    children=[
                        toga.Button("Ver sus rutas en el mapa", on_press=self.on_fit_folder),
                        toga.Box(style=Pack(flex=1)),
                        toga.Button("Nueva subcarpeta", on_press=self.on_new_subfolder),
                    ],
                ),
                toga.Box(
                    style=Pack(direction="row"),
                    children=[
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

    def build_view_selector(self) -> toga.Box:
        """Selector «Mapa | Estadísticas» centrado encima del panel derecho.

        Toga no tiene control segmentado: son dos botones y el activo va en azul.
        """
        self.view_buttons = {
            False: toga.Button(
                "🗺  Mapa", on_press=lambda w: self.show_stats(False), style=Pack(width=150)
            ),
            True: toga.Button(
                "📊  Estadísticas", on_press=lambda w: self.show_stats(True), style=Pack(width=150)
            ),
        }
        self._style_view_buttons()
        return toga.Box(
            style=Pack(direction="row", margin=(6, 0, 6, 0)),
            children=[
                toga.Box(style=Pack(flex=1)),
                self.view_buttons[False],
                self.view_buttons[True],
                toga.Box(style=Pack(flex=1)),
            ],
        )

    def _style_view_buttons(self) -> None:
        for is_stats, button in self.view_buttons.items():
            if is_stats == self.stats_visible:
                button.style.background_color = SELECTED_BUTTON_COLOR
                button.style.color = "#ffffff"
                button.style.font_weight = "bold"
            else:
                del button.style.background_color
                del button.style.color
                del button.style.font_weight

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
                self.on_import_collection,
                text="Importar colección…",
                shortcut=toga.Key.MOD_1 + toga.Key.SHIFT + "o",
                group=toga.Group.FILE,
                section=1,
                order=1,
            ),
            toga.Command(
                self.on_save_collection,
                text="Guardar colección",
                shortcut=toga.Key.MOD_1 + "s",
                group=toga.Group.FILE,
                section=1,
                order=2,
            ),
            toga.Command(
                self.on_save_collection_as,
                text="Guardar colección como…",
                shortcut=toga.Key.MOD_1 + toga.Key.SHIFT + "s",
                group=toga.Group.FILE,
                section=1,
                order=3,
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
            # Atajo del selector «Mapa | Estadísticas».
            toga.Command(
                self.on_toggle_stats,
                text="Estadísticas",
                shortcut=toga.Key.MOD_1 + "e",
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
                    uid=t.uid,
                    sha256=t.track.sha256,
                    source=t.source,
                    folder=t.folder_id,
                    color=t.color,
                    activity=t.track.activity.value,
                    visible=t.visible,
                )
                for t in self.tracks.values()
            ],
            collection=str(self.collection_path) if self.collection_path else None,
        )
        if self.stats_visible:
            self.refresh_stats()
        try:
            save_library(self.library_file, data)
            prune_store(self.library_file, keep={t.track.sha256 for t in self.tracks.values()})
        except OSError:
            log.exception("No se pudo guardar la biblioteca en %s", self.library_file)

    def _read_entry(self, entry: TrackEntry) -> GpxTrack:
        """Carga una ruta de la biblioteca: de su copia o, si no hay, del original."""
        raw = None
        if entry.sha256:
            copy = store_file(self.library_file, entry.sha256)
            if copy.exists():
                raw = copy.read_bytes()
        if raw is None:
            if not entry.source:
                raise OSError("no hay copia del GPX")
            raw = Path(entry.source).read_bytes()
        return parse_gpx(raw, path=entry.source)

    async def restore_library(self) -> None:
        log.info("Biblioteca: %s", self.library_file)
        data = load_library(self.library_file)
        self._restoring = True
        missing = []
        try:
            by_id = {f.id: f for f in data.folders}
            for folder_id, _ in walk({f.id: f.parent for f in data.folders}):
                self.add_folder(by_id[folder_id])
            for entry in data.tracks:
                try:
                    track = await asyncio.to_thread(self._read_entry, entry)
                except (GpxError, OSError) as exc:
                    missing.append(Path(entry.source).name if entry.source else entry.uid)
                    log.warning("No se pudo cargar la ruta %s (%s): %s", entry.uid, entry.source, exc)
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
                    uid=entry.uid,
                    source=entry.source,
                )
            if data.collection:
                self.set_collection(Path(data.collection))
        finally:
            self._restoring = False
        log.info(
            "Biblioteca cargada: %d carpeta(s), %d ruta(s), %d no encontrada(s)%s",
            len(self.folders),
            len(self.tracks),
            len(missing),
            f"; colección {self.collection_path}" if self.collection_path else "",
        )
        # Guarda ya en el formato actual (copia los GPX de bibliotecas antiguas).
        self.save_library()
        if missing:
            await self.main_window.dialog(
                toga.InfoDialog(
                    "Rutas no encontradas",
                    "Estas rutas no se han podido cargar y se han quitado de la lista:\n"
                    + "\n".join(missing),
                )
            )

    # ------------------------------------------------------------------
    # Colecciones .mgl
    # ------------------------------------------------------------------

    def set_collection(self, path: Path | None) -> None:
        self.collection_path = Path(path) if path else None
        title = self.formal_name
        if self.collection_path:
            title += f" — {self.collection_path.name}"
        self.main_window.title = title

    def clear_all(self) -> None:
        """Quita todas las rutas y carpetas (para reemplazar por una colección)."""
        log.info("Se quitan todas las rutas (%d) y carpetas (%d)", len(self.tracks), len(self.folders))
        self._restoring = True
        try:
            for track_id in list(self.tracks):
                self.remove_track(track_id)
            # De las más profundas a la raíz: cada carpeta se quita ya vacía.
            for folder_id, _ in reversed(walk(self.folder_parents())):
                self.library_view.remove_folder(folder_id)
                del self.folders[folder_id]
        finally:
            self._restoring = False
        self.selected_id = None
        self.selected_folder_id = None
        self.refresh_folder_choices()
        self.select_track(None)
        self.save_library()

    async def on_import_collection(self, widget=None, **kwargs):
        path = await self.main_window.dialog(
            toga.OpenFileDialog("Importar colección", file_types=[COLLECTION_EXT])
        )
        if path:
            await self.import_collection(Path(path))

    async def import_collection(self, path: Path) -> None:
        log.info("Importando colección %s", path)
        try:
            result = await asyncio.to_thread(read_collection, path)
        except CollectionError as exc:
            log.error("No se puede importar la colección %s: %s", path, exc)
            await self.main_window.dialog(
                toga.ErrorDialog("No se puede importar la colección", f"{path.name}: {exc}")
            )
            return

        had_content = bool(self.tracks or self.folders)
        mode = "replace"
        if had_content:
            mode = await ask(
                self,
                "Importar colección",
                f"Ya tienes {len(self.tracks)} ruta(s) y {len(self.folders)} carpeta(s).\n"
                f"¿Quieres añadir el contenido de «{path.name}» a lo que ya hay, "
                "o reemplazarlo?\n\n"
                "Reemplazar quita primero todas las rutas y carpetas actuales.",
                buttons=[("Cancelar", None), ("Añadir", "add"), ("Reemplazar", "replace")],
                cancel_value=None,
            )
            if mode is None:
                log.info("Importación de %s cancelada", path.name)
                return
            log.info("Importación de %s: modo %s", path.name, "añadir" if mode == "add" else "reemplazar")
            if mode == "replace":
                self.clear_all()

        stats = self._apply_import(result, merge=(mode == "add"))
        log.info(
            "Colección %s importada: %d carpeta(s), %d ruta(s); %d carpeta(s) unidas, "
            "%d ruta(s) repetidas; errores: %d carpeta(s), %d ruta(s)",
            path.name,
            stats["folders"],
            stats["tracks"],
            stats["merged"],
            stats["skipped"],
            len(result.folder_errors),
            len(result.track_errors),
        )
        for error in result.folder_errors + result.track_errors:
            log.warning("Error al importar %s: %s", path.name, error)
        if mode == "replace":
            self.set_collection(path)
        self.save_library()
        if self.tracks:
            self.map.fit_all()
        await self._show_import_summary(path, result, stats)

    def _apply_import(self, result: ReadResult, merge: bool) -> dict[str, int]:
        """Crea las carpetas y rutas leídas. Con `merge`, una carpeta con el
        mismo nombre que una existente en el mismo sitio (misma carpeta padre)
        se junta con ella, y las rutas que ya están (mismo contenido GPX) no se
        duplican."""
        stats = {"folders": 0, "merged": 0, "tracks": 0, "skipped": 0}
        folder_map: dict[str, int] = {}  # uid en la colección -> id en la app
        used_folder_uids = {f.uid for f in self.folders.values()}
        known_sha = {t.track.sha256 for t in self.tracks.values()}
        used_track_uids = {t.uid for t in self.tracks.values()}

        self._restoring = True
        try:
            # Primero las carpetas padre, luego sus subcarpetas.
            by_uid = {cf.uid: cf for cf in result.folders}
            for uid, _ in walk({cf.uid: cf.parent for cf in result.folders}):
                cf = by_uid[uid]
                parent_id = folder_map.get(cf.parent) if cf.parent else None
                if merge:
                    same = next(
                        (
                            f
                            for f in self.folders.values()
                            if f.parent == parent_id and f.name.lower() == cf.name.lower()
                        ),
                        None,
                    )
                    if same is not None:
                        folder_map[cf.uid] = same.id
                        stats["merged"] += 1
                        continue
                folder = Folder(
                    id=max(self.folders, default=0) + 1,
                    name=self.unique_folder_name(cf.name, parent=parent_id),
                    uid=cf.uid if cf.uid not in used_folder_uids else new_uid(),
                    parent=parent_id,
                )
                used_folder_uids.add(folder.uid)
                self.add_folder(folder)
                folder_map[cf.uid] = folder.id
                stats["folders"] += 1

            for item in result.tracks:
                if item.track.sha256 in known_sha:
                    stats["skipped"] += 1
                    continue
                entry = item.entry
                if entry.activity:
                    try:
                        item.track.activity = Activity(entry.activity)
                    except ValueError:
                        pass
                uid = entry.uid if entry.uid and entry.uid not in used_track_uids else new_uid()
                self.add_track(
                    item.track,
                    folder_id=folder_map.get(entry.folder) if entry.folder else None,
                    color=entry.color,
                    visible=entry.visible,
                    uid=uid,
                )
                used_track_uids.add(uid)
                known_sha.add(item.track.sha256)
                stats["tracks"] += 1
        finally:
            self._restoring = False
        return stats

    async def _show_import_summary(self, path: Path, result: ReadResult, stats: dict) -> None:
        lines = [
            f"Colección «{path.name}»",
            "",
            f"{OK_MARK}{stats['folders']} carpeta(s) importada(s)",
            f"{OK_MARK}{stats['tracks']} ruta(s) importada(s)",
        ]
        if stats["merged"]:
            lines.append(
                f"{OK_MARK}{stats['merged']} carpeta(s) ya existían: sus rutas se han añadido a ellas"
            )
        if stats["skipped"]:
            lines.append(
                f"{OK_MARK}{stats['skipped']} ruta(s) ya estaban en la app y no se han duplicado"
            )
        errors = [e.split(": ", 1) for e in result.folder_errors + result.track_errors]
        if errors:
            lines += [
                "",
                "Errores:",
                f"{ERROR_MARK}{len(result.folder_errors)} carpeta(s) con error",
                f"{ERROR_MARK}{len(result.track_errors)} ruta(s) con error",
            ]
        await ask(
            self,
            "Importación terminada",
            "\n".join(lines),
            buttons=[("Cerrar", None)],
            rows=[(e[0], e[1] if len(e) > 1 else "") for e in errors] or None,
            headings=("Elemento", "Error"),
            size=(560, 420) if errors else (460, 260),
        )

    def current_manifest(self) -> Manifest:
        """Lo que hay ahora en la app, con la estructura de una colección."""
        return Manifest(
            folders=[
                CollectionFolder(
                    uid=self.folders[fid].uid,
                    name=self.folders[fid].name,
                    parent=self.folders[self.folders[fid].parent].uid
                    if self.folders[fid].parent in self.folders
                    else None,
                )
                for fid, _ in walk(self.folder_parents())
            ],
            tracks=[
                CollectionTrack(
                    uid=t.uid,
                    name=t.track.name,
                    folder=self.folders[t.folder_id].uid if t.folder_id in self.folders else None,
                    file=Path(t.source).name if t.source else (
                        t.track.path.name if t.track.path else ""
                    ),
                    color=t.color,
                    activity=t.track.activity.value,
                    visible=t.visible,
                    sha256=t.track.sha256,
                    raw=t.track.raw,
                )
                for t in self.tracks.values()
            ],
        )

    async def on_save_collection(self, widget=None, **kwargs):
        path = self.collection_path
        if path is None:
            await self.on_save_collection_as()
            return
        try:
            saved = await asyncio.to_thread(read_manifest, path)
            note = ""
        except (OSError, CollectionError) as exc:
            log.warning("No se pudo leer %s para comparar: %s", path, exc)
            saved = None
            note = " (no se ha podido leer el fichero; se guardará entero de nuevo)"
        rows = compute_changes(
            self.current_manifest(),
            saved,
            color_names=dict(zip(PALETTE, COLOR_NAMES)),
            activity_names={a.value: a.label for a in Activity},
        )
        if not rows:
            log.info("Guardar colección %s: sin cambios", path.name)
            await self.main_window.dialog(
                toga.InfoDialog("Guardar colección", f"No hay cambios respecto a «{path.name}».")
            )
            return
        go = await ask(
            self,
            "Guardar colección",
            f"Colección «{path.name}»{note}\n\n"
            f"{OK_MARK}{len(rows)} cambio(s) respecto al fichero\n\n"
            "¿Quieres guardarlos?",
            buttons=[("Cancelar", False), ("Guardar", True)],
            cancel_value=False,
            rows=rows,
        )
        if go:
            await self._write_collection(path)
        else:
            log.info("Guardar colección %s: cancelado (%d cambio(s) sin guardar)", path.name, len(rows))

    async def on_save_collection_as(self, widget=None, **kwargs):
        suggested = self.collection_path.name if self.collection_path else f"coleccion.{COLLECTION_EXT}"
        path = await self.main_window.dialog(
            toga.SaveFileDialog(
                "Guardar colección como",
                suggested_filename=suggested,
                file_types=[COLLECTION_EXT],
            )
        )
        if path:
            path = Path(path)
            if path.suffix.lower() != f".{COLLECTION_EXT}":
                path = path.with_name(path.name + f".{COLLECTION_EXT}")
            await self._write_collection(path)

    async def _write_collection(self, path: Path) -> None:
        try:
            await asyncio.to_thread(write_collection, path, self.current_manifest())
        except OSError as exc:
            log.exception("No se pudo guardar la colección %s", path)
            await self.main_window.dialog(
                toga.ErrorDialog("No se pudo guardar la colección", f"{path.name}: {exc}")
            )
            return
        log.info(
            "Colección guardada en %s: %d carpeta(s), %d ruta(s)",
            path,
            len(self.folders),
            len(self.tracks),
        )
        self.set_collection(path)
        self.save_library()
        await ask(
            self,
            "Colección guardada",
            "\n".join(
                [
                    f"Colección «{path.name}»",
                    "",
                    f"{OK_MARK}{len(self.folders)} carpeta(s) guardada(s)",
                    f"{OK_MARK}{len(self.tracks)} ruta(s) guardada(s)",
                ]
            ),
            buttons=[("Cerrar", None)],
            size=(460, 220),
        )

    # ------------------------------------------------------------------
    # Carpetas
    # ------------------------------------------------------------------

    def folder_parents(self) -> dict[int, int | None]:
        return {f.id: f.parent for f in self.folders.values()}

    def folder_path(self, folder_id: int | None) -> str:
        """«Bici / Carretera»; NO_FOLDER_LABEL si no hay carpeta."""
        if folder_id not in self.folders:
            return NO_FOLDER_LABEL
        names = {f.id: f.name for f in self.folders.values()}
        return path_name(self.folder_parents(), names, folder_id)

    def folder_tree_ids(self, folder_id: int) -> set[int]:
        """La carpeta y todas sus subcarpetas."""
        return {folder_id} | descendants(self.folder_parents(), folder_id)

    def tracks_in(self, folder_id: int) -> list[LoadedTrack]:
        """Rutas de la carpeta, incluidas las de sus subcarpetas."""
        ids = self.folder_tree_ids(folder_id)
        return [t for t in self.tracks.values() if t.folder_id in ids]

    def _sorted_walk(self) -> list[tuple[int, int]]:
        return walk(self.folder_parents(), sort_key=lambda fid: self.folders[fid].name.lower())

    def folder_label(self, folder: Folder) -> tuple[None, str]:
        # El número incluye las rutas de las subcarpetas.
        return None, f"📁 {folder.name}  ({len(self.tracks_in(folder.id))})"

    def refresh_folder(self, folder_id: int | None) -> None:
        """Actualiza el rótulo de la carpeta y de las que la contienen."""
        if folder_id is None or folder_id not in self.folders:
            return
        for fid in [folder_id, *ancestors(self.folder_parents(), folder_id)]:
            if fid in self.folders:
                self.library_view.update_folder(fid, self.folder_label(self.folders[fid]))

    def refresh_folder_choices(self) -> None:
        """Actualiza el desplegable "Carpeta" de la ficha de ruta."""
        self._updating_detail = True
        try:
            self.folder_select.items = [{"name": NO_FOLDER_LABEL, "id": None}] + [
                {"name": self.folder_path(fid), "id": fid} for fid, _ in self._sorted_walk()
            ]
        finally:
            self._updating_detail = False

    def add_folder(self, folder: Folder) -> None:
        if folder.parent not in self.folders:
            folder.parent = None
        self.folders[folder.id] = folder
        self.library_view.add_folder(folder.id, self.folder_label(folder), folder.parent)
        self.refresh_folder_choices()

    def unique_folder_name(
        self, base: str, exclude: int | None = None, parent: int | None = None
    ) -> str:
        """Nombre sin repetir entre las carpetas hermanas (mismo padre)."""
        names = {
            f.name.lower()
            for f in self.folders.values()
            if f.id != exclude and f.parent == parent
        }
        if base.lower() not in names:
            return base
        n = 2
        while f"{base} {n}".lower() in names:
            n += 1
        return f"{base} {n}"

    def on_new_folder(self, widget=None, **kwargs):
        self._create_folder(parent=None)

    def on_new_subfolder(self, widget=None, **kwargs):
        if self.selected_folder_id in self.folders:
            self._create_folder(parent=self.selected_folder_id)

    def _create_folder(self, parent: int | None) -> None:
        folder_id = max(self.folders, default=0) + 1
        folder = Folder(
            id=folder_id, name=self.unique_folder_name(NEW_FOLDER_NAME, parent=parent), parent=parent
        )
        self.add_folder(folder)
        log.info("Carpeta creada: %s", self.folder_path(folder_id))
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
        old_name = folder.name
        folder.name = self.unique_folder_name(name, exclude=folder.id, parent=folder.parent)
        if folder.name != old_name:
            log.info("Carpeta renombrada: %s → %s", old_name, folder.name)
        self.folder_name_input.value = folder.name
        self.refresh_folder(folder.id)
        self.refresh_folder_choices()
        self.save_library()
        self.update_detail()

    def on_delete_folder(self, widget=None, **kwargs):
        folder_id = self.selected_folder_id
        if folder_id not in self.folders:
            return
        # Ni sus rutas ni sus subcarpetas se borran: suben un nivel.
        parent = self.folders[folder_id].parent
        log.info("Carpeta eliminada: %s", self.folder_path(folder_id))
        for child in [f for f in self.folders.values() if f.parent == folder_id]:
            child.parent = parent
            child.name = self.unique_folder_name(child.name, exclude=child.id, parent=parent)
            self.library_view.update_folder(child.id, self.folder_label(child))
            self.library_view.move_folder(child.id, parent)
        for loaded in [t for t in self.tracks.values() if t.folder_id == folder_id]:
            loaded.folder_id = parent
            self.library_view.move_track(loaded.id, loaded.label, parent)
        del self.folders[folder_id]
        self.library_view.remove_folder(folder_id)
        self.refresh_folder(parent)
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
        log.info(
            "Ruta %s movida: %s → %s",
            loaded.track.name,
            self.folder_path(old),
            self.folder_path(folder_id),
        )
        loaded.folder_id = folder_id
        self.library_view.move_track(track_id, loaded.label, folder_id)
        self.refresh_folder(old)
        self.refresh_folder(folder_id)
        self.save_library()
        self.update_detail()

    def can_move_folder(self, folder_id: int, parent_id: int | None) -> bool:
        """¿Se puede meter la carpeta en `parent_id`? (no en sí misma ni en una
        de sus subcarpetas)."""
        return folder_id in self.folders and can_move(self.folder_parents(), folder_id, parent_id)

    def move_folder(self, folder_id: int, parent_id: int | None) -> None:
        """Mete la carpeta (con su contenido) dentro de otra, o en la raíz."""
        folder = self.folders.get(folder_id)
        if folder is None or folder.parent == parent_id:
            return
        if not self.can_move_folder(folder_id, parent_id):
            log.warning(
                "No se puede mover %s dentro de sí misma o de una de sus subcarpetas",
                self.folder_path(folder_id),
            )
            return
        old_parent = folder.parent
        old_path = self.folder_path(folder_id)
        folder.parent = parent_id
        folder.name = self.unique_folder_name(folder.name, exclude=folder.id, parent=parent_id)
        log.info("Carpeta movida: %s → %s", old_path, self.folder_path(folder_id))
        self.library_view.update_folder(folder_id, self.folder_label(folder))
        self.library_view.move_folder(folder_id, parent_id)
        self.refresh_folder(old_parent)
        self.refresh_folder(parent_id)
        self.refresh_folder_choices()
        self.save_library()
        self.update_detail()

    def on_folder_parent_change(self, widget, **kwargs):
        if self._updating_detail or self.selected_folder_id is None or widget.value is None:
            return
        self.move_folder(self.selected_folder_id, widget.value.id)

    # ------------------------------------------------------------------
    # Estadísticas
    # ------------------------------------------------------------------

    def refresh_stats(self) -> None:
        self.stats_view.update(
            compute_stats(
                [(f.id, f.name, f.parent) for f in self.folders.values()],
                [
                    (
                        t.folder_id,
                        RouteInfo(t.track.name, t.track.stats.distance_m, t.track.stats.gain_m),
                    )
                    for t in self.tracks.values()
                ],
            )
        )

    def show_stats(self, visible: bool) -> None:
        """Muestra las estadísticas en lugar del mapa y el perfil (o al revés)."""
        self.stats_visible = visible
        if visible:
            self.refresh_stats()
        for widget in (self.map.widget, self.map_divider, self.profile.widget):
            widget.style.display = "none" if visible else "pack"
        self.stats_view.widget.style.display = "pack" if visible else "none"
        self._style_view_buttons()
        if self.option_container is not None:  # iPhone: ir a la pestaña del panel
            self.option_container.current_tab = 1
        log.info("Pantalla de %s", "estadísticas" if visible else "mapa")

    def on_toggle_stats(self, widget=None, **kwargs):
        self.show_stats(not self.stats_visible)

    def on_collapse_all(self, widget=None, **kwargs):
        self.library_view.collapse_all()

    def on_fit_folder(self, widget=None, **kwargs):
        if self.selected_folder_id not in self.folders:
            return
        ids = [t.id for t in self.tracks_in(self.selected_folder_id)]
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

    def find_by_sha(self, sha256: str) -> LoadedTrack | None:
        for t in self.tracks.values():
            if t.track.sha256 == sha256:
                return t
        return None

    async def load_files(self, paths: list[Path], folder_id: int | None = None) -> None:
        errors = []
        last_id = None
        for path in paths:
            try:
                track = await asyncio.to_thread(parse_gpx, path)
            except (GpxError, OSError) as exc:
                log.warning("No se pudo abrir %s: %s", path, exc)
                errors.append(f"{Path(path).name}: {exc}")
                continue
            if existing := self.find_by_sha(track.sha256):
                log.info("%s ya estaba abierta como «%s»", path, existing.track.name)
                last_id = existing.id  # ya estaba abierta: solo se selecciona
                continue
            log.info(
                "Ruta abierta: %s (%s, %.2f km, %d puntos)",
                path,
                track.name,
                track.stats.distance_m / 1000,
                len(track.points),
            )
            last_id = self.add_track(
                track, folder_id=folder_id, source=str(Path(path).resolve())
            )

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
        uid: str | None = None,
        source: str | None = None,
    ) -> int:
        if folder_id not in self.folders:
            folder_id = None
        loaded = LoadedTrack(
            id=next(self._track_ids),
            track=track,
            color=color if color in PALETTE else self.next_color(),
            visible=visible,
            folder_id=folder_id,
            uid=uid or new_uid(),
            source=source,
        )
        try:
            store_gpx(self.library_file, track.sha256, track.raw)
        except OSError:
            log.exception("No se pudo guardar la copia del GPX de %s", track.name)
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
        if not self._restoring:
            log.info("Ruta quitada: %s", loaded.track.name)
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
        # Carpetas donde se puede meter: todas menos ella y sus subcarpetas.
        excluded = self.folder_tree_ids(folder.id)
        self._updating_detail = True
        try:
            self.folder_parent_select.items = [{"name": ROOT_FOLDER_LABEL, "id": None}] + [
                {"name": self.folder_path(fid), "id": fid}
                for fid, _ in self._sorted_walk()
                if fid not in excluded
            ]
            for item in self.folder_parent_select.items:
                if item.id == folder.parent:
                    self.folder_parent_select.value = item
                    break
        finally:
            self._updating_detail = False

        inside = self.tracks_in(folder.id)
        subfolders = len(excluded) - 1
        total = sum(t.track.stats.distance_m for t in inside)
        gain = sum(t.track.stats.gain_m for t in inside)
        sub_text = (
            f"{subfolders} subcarpeta{'s' if subfolders != 1 else ''} · " if subfolders else ""
        )
        if inside:
            self.folder_info.text = (
                f"{sub_text}{len(inside)} ruta{'s' if len(inside) != 1 else ''} · "
                f"{format_distance(total)} · ↗ {gain:.0f} m en total"
            )
        elif subfolders:
            self.folder_info.text = f"{sub_text}sin rutas."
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
    setup_logging()
    # Valores iguales a los de pyproject.toml. Briefcase los aporta como
    # metadatos del paquete, pero así la app también arranca con
    # `python -m myGPXlab` (p. ej. desde PyCharm) sin instalarla.
    # El icono de resources/ se ve también en el Dock al lanzar la app sin
    # empaquetar; al empaquetar, Briefcase usa los de icons/ (pyproject.toml).
    return myGPXlab(
        formal_name="myGPXlab",
        app_id="com.skullwithgasmask.myGPXlab",
        icon="resources/mygpxlab",
    )
