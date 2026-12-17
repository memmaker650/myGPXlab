"""Lista de la barra lateral: carpetas y rutas.

Hay dos implementaciones con la misma interfaz:

- `TreeLibraryView` (escritorio): un árbol con carpetas desplegables. En macOS
  las rutas se pueden arrastrar a las carpetas.
- `FlatLibraryView` (iPhone): toga-iOS no tiene árbol ni arrastre, así que se
  usa una lista plana (cada carpeta seguida de sus rutas) y las rutas se
  cambian de carpeta desde la ficha.

La app solo les pasa textos e iconos ya preparados; el modelo vive en la app.
"""

from __future__ import annotations

from collections.abc import Callable

import toga
from toga.sources import AccessorColumn, ListSource, TreeSource
from toga.style import Pack

FOLDER = "folder"
TRACK = "track"

SelectHandler = Callable[[str | None, int | None], None]
DropHandler = Callable[[int, int | None], None]


class TreeLibraryView:
    """Árbol de carpetas y rutas (macOS y demás escritorios)."""

    supports_drag = False
    supports_collapse = True

    def __init__(
        self,
        on_select: SelectHandler,
        on_activate: SelectHandler,
        on_drop_track: DropHandler,
    ):
        self._on_select = on_select
        self._on_activate = on_activate
        self._folders: dict[int, object] = {}  # folder_id -> Node
        self._tracks: dict[int, object] = {}  # track_id -> Node
        self.source = TreeSource(accessors=["label", "kind", "ref"])
        kwargs = dict(
            columns=[AccessorColumn("Rutas", "label")],
            data=self.source,
            show_headings=False,
            on_select=self._handle_select,
            on_activate=self._handle_activate,
            style=Pack(flex=1),
        )
        if toga.platform.current_platform == "macOS":
            from .cocoa_tree import FolderTree

            self.widget = FolderTree(on_drop_track=on_drop_track, **kwargs)
            self.supports_drag = True
        else:
            self.widget = toga.Tree(**kwargs)

    def collapse_all(self) -> None:
        """Pliega todas las carpetas: solo quedan a la vista las carpetas
        y las rutas sueltas."""
        self.widget.collapse()

    # -- eventos ---------------------------------------------------------------

    def selection(self) -> tuple[str | None, int | None]:
        node = self.widget.selection
        if node is None:
            return None, None
        return node.kind, node.ref

    def _handle_select(self, widget, **kwargs):
        self._on_select(*self.selection())

    def _handle_activate(self, widget, node=None, **kwargs):
        if node is not None:
            self._on_activate(node.kind, node.ref)

    # -- carpetas --------------------------------------------------------------

    def add_folder(self, folder_id: int, label) -> None:
        # Las carpetas van delante de las rutas sueltas.
        index = len(self._folders)
        self._folders[folder_id] = self.source.insert(
            index, {"label": label, "kind": FOLDER, "ref": folder_id}, children=[]
        )

    def update_folder(self, folder_id: int, label) -> None:
        self._folders[folder_id].label = label

    def remove_folder(self, folder_id: int) -> None:
        """Quita la carpeta (debe estar vacía: la app saca antes sus rutas)."""
        node = self._folders.pop(folder_id)
        self.source.remove(node)

    # -- rutas -----------------------------------------------------------------

    def add_track(self, track_id: int, label, folder_id: int | None) -> None:
        data = {"label": label, "kind": TRACK, "ref": track_id}
        if folder_id is None:
            node = self.source.append(data)
        else:
            parent = self._folders[folder_id]
            node = parent.append(data)
            self.widget.expand(parent)
        self._tracks[track_id] = node

    def update_track(self, track_id: int, label) -> None:
        self._tracks[track_id].label = label

    def remove_track(self, track_id: int) -> None:
        node = self._tracks.pop(track_id)
        parent = node._parent
        if parent is None:
            self.source.remove(node)
        else:
            parent.remove(node)

    def move_track(self, track_id: int, label, folder_id: int | None) -> None:
        self.remove_track(track_id)
        self.add_track(track_id, label, folder_id)


class FlatLibraryView:
    """Lista plana para iPhone: cada carpeta seguida de sus rutas."""

    supports_drag = False
    supports_collapse = False  # lista plana: no hay nada que plegar

    def collapse_all(self) -> None:
        pass

    def __init__(
        self,
        on_select: SelectHandler,
        on_activate: SelectHandler,
        on_drop_track: DropHandler,
    ):
        self._on_select = on_select
        self._on_activate = on_activate
        # Orden de presentación: [(folder_id, label, [(track_id, label), ...])]
        self._folder_order: list[int] = []
        self._folder_labels: dict[int, tuple] = {}
        self._track_info: dict[int, tuple] = {}  # track_id -> (label, folder_id)
        self.source = ListSource(accessors=["title", "subtitle", "icon", "kind", "ref"])
        self.widget = toga.DetailedList(
            data=self.source,
            style=Pack(flex=1),
            primary_action=None,
            secondary_action=None,
            on_select=self._handle_select,
        )

    def selection(self) -> tuple[str | None, int | None]:
        row = self.widget.selection
        if row is None:
            return None, None
        return row.kind, row.ref

    def _handle_select(self, widget, **kwargs):
        kind, ref = self.selection()
        self._on_select(kind, ref)

    def _rebuild(self) -> None:
        rows = []

        def track_row(tid):
            (icon, text), _ = self._track_info[tid]
            return {"title": text, "subtitle": "", "icon": icon, "kind": TRACK, "ref": tid}

        for fid in self._folder_order:
            icon, text = self._folder_labels[fid]
            rows.append({"title": text, "subtitle": "", "icon": icon, "kind": FOLDER, "ref": fid})
            for tid, (_, f) in self._track_info.items():
                if f == fid:
                    row = track_row(tid)
                    row["title"] = "    " + row["title"]
                    rows.append(row)
        for tid, (_, f) in self._track_info.items():
            if f is None:
                rows.append(track_row(tid))
        self.source.clear()
        for r in rows:
            self.source.append(r)

    def add_folder(self, folder_id: int, label) -> None:
        self._folder_order.append(folder_id)
        self._folder_labels[folder_id] = label
        self._rebuild()

    def update_folder(self, folder_id: int, label) -> None:
        self._folder_labels[folder_id] = label
        self._rebuild()

    def remove_folder(self, folder_id: int) -> None:
        self._folder_order.remove(folder_id)
        self._folder_labels.pop(folder_id, None)
        self._rebuild()

    def add_track(self, track_id: int, label, folder_id: int | None) -> None:
        self._track_info[track_id] = (label, folder_id)
        self._rebuild()

    def update_track(self, track_id: int, label) -> None:
        _, folder_id = self._track_info[track_id]
        self._track_info[track_id] = (label, folder_id)
        self._rebuild()

    def remove_track(self, track_id: int) -> None:
        self._track_info.pop(track_id, None)
        self._rebuild()

    def move_track(self, track_id: int, label, folder_id: int | None) -> None:
        self._track_info[track_id] = (label, folder_id)
        self._rebuild()


def create_library_view(
    on_select: SelectHandler,
    on_activate: SelectHandler,
    on_drop_track: DropHandler,
    mobile: bool,
):
    cls = FlatLibraryView if mobile else TreeLibraryView
    return cls(on_select, on_activate, on_drop_track)
