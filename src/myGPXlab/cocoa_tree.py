"""toga.Tree con arrastrar y soltar (solo macOS).

Toga no ofrece drag & drop, así que se sustituye el NSOutlineView de
toga_cocoa por una subclase que:

- permite arrastrar rutas y carpetas,
- acepta soltarlas sobre una carpeta (o sobre una ruta, que equivale a su
  carpeta) o sobre el espacio vacío (raíz: sale de su carpeta),
- no deja soltar una carpeta dentro de sí misma ni de sus subcarpetas
  (lo decide `can_drop_folder(folder_id, destino)`),
- avisa a Python con `on_drop_track(track_id, destino)` u
  `on_drop_folder(folder_id, destino)`; destino es un id de carpeta o None.

Este módulo importa toga_cocoa, así que solo debe importarse en macOS.
"""

from __future__ import annotations

from collections.abc import Callable

import toga
from rubicon.objc import SEL, ObjCClass, at, objc_method
from toga_cocoa.libs import (
    NSBezelBorder,
    NSScrollView,
    NSTableViewColumnAutoresizingStyle,
)
from toga_cocoa.widgets.tree import TogaTree
from toga_cocoa.widgets.tree import Tree as CocoaTreeImpl

NSPasteboardItem = ObjCClass("NSPasteboardItem")
NSArray = ObjCClass("NSArray")

DRAG_TYPE = "com.skullwithgasmask.mygpxlab.item"  # contenido: "track:3" o "folder:5"
NSDragOperationNone = 0
NSDragOperationMove = 16
NSOutlineViewDropOnItemIndex = -1


def _node(item):
    return item.attrs["node"] if item is not None else None


def _dragged(info) -> tuple[str, int] | None:
    """(tipo, id) de lo que se arrastra, o None si no es nuestro."""
    value = info.draggingPasteboard.stringForType(at(DRAG_TYPE))
    if value is None:
        return None
    kind, _, ref = str(value).partition(":")
    if kind not in ("track", "folder"):
        return None
    try:
        return kind, int(ref)
    except ValueError:
        return None


class GPXOutlineView(TogaTree):
    # --- origen del arrastre -------------------------------------------------

    @objc_method
    def outlineView_pasteboardWriterForItem_(self, tree, item):
        node = _node(item)
        kind = getattr(node, "kind", None)
        if kind not in ("track", "folder"):
            return None
        pb_item = NSPasteboardItem.alloc().init()
        pb_item.setString(f"{kind}:{node.ref}", forType=at(DRAG_TYPE))
        return pb_item

    # --- destino del arrastre ------------------------------------------------

    @objc_method
    def outlineView_validateDrop_proposedItem_proposedChildIndex_(
        self, tree, info, item, index: int
    ) -> int:
        dragged = _dragged(info)
        if dragged is None:
            return NSDragOperationNone
        node = _node(item)
        if node is not None and node.kind == "track":
            # Soltar sobre una ruta = soltar en la carpeta que la contiene.
            item = self.parentForItem(item)
            node = _node(item)
        tree.setDropItem(item, dropChildIndex=NSOutlineViewDropOnItemIndex)
        kind, ref = dragged
        if kind == "folder":
            target = node.ref if node is not None else None
            check = getattr(self.interface, "can_drop_folder", None)
            if check is not None and not check(ref, target):
                return NSDragOperationNone
        return NSDragOperationMove

    @objc_method
    def outlineView_acceptDrop_item_childIndex_(self, tree, info, item, index: int) -> bool:
        dragged = _dragged(info)
        if dragged is None:
            return False
        kind, ref = dragged
        node = _node(item)
        folder_id = node.ref if node is not None and node.kind == "folder" else None
        handler = getattr(self.interface, f"on_drop_{kind}", None)
        if handler is not None:
            # Se aplaza para no modificar el árbol mientras AppKit termina el drop.
            toga.App.app.loop.call_soon(handler, ref, folder_id)
        return True


class CocoaFolderTreeImpl(CocoaTreeImpl):
    """Igual que el Tree de toga_cocoa, pero con GPXOutlineView."""

    def create(self):
        self.native = NSScrollView.alloc().init()
        self.native.hasVerticalScroller = True
        self.native.hasHorizontalScroller = False
        self.native.autohidesScrollers = False
        self.native.borderType = NSBezelBorder

        self.native_tree = GPXOutlineView.alloc().init()
        self.native_tree.interface = self.interface
        self.native_tree.impl = self
        self.native_tree.columnAutoresizingStyle = (
            NSTableViewColumnAutoresizingStyle.Uniform
        )
        self.native_tree.usesAlternatingRowBackgroundColors = False
        self.native_tree.allowsMultipleSelection = self.interface.multiple_select

        self.columns = []
        if not self.interface._show_headings:
            self.native_tree.setHeaderView(None)
        for index, toga_column in enumerate(self.interface._columns):
            self._insert_column(index, toga_column)
        self.native_tree.outlineTableColumn = self.columns[0]

        self.native_tree.delegate = self.native_tree
        self.native_tree.dataSource = self.native_tree
        self.native_tree.target = self.native_tree
        self.native_tree.doubleAction = SEL("onDoubleClick:")

        # Arrastrar y soltar dentro de la propia lista.
        self.native_tree.registerForDraggedTypes(NSArray.arrayWithObject(at(DRAG_TYPE)))
        self.native_tree.setDraggingSourceOperationMask(NSDragOperationMove, forLocal=True)

        self.native.documentView = self.native_tree
        self.add_constraints()


class FolderTree(toga.Tree):
    """toga.Tree que admite arrastrar rutas y carpetas a carpetas (macOS)."""

    def __init__(
        self,
        *args,
        on_drop_track: Callable[[int, int | None], None] | None = None,
        on_drop_folder: Callable[[int, int | None], None] | None = None,
        can_drop_folder: Callable[[int, int | None], bool] | None = None,
        **kwargs,
    ):
        self.on_drop_track = on_drop_track
        self.on_drop_folder = on_drop_folder
        self.can_drop_folder = can_drop_folder
        super().__init__(*args, **kwargs)

    def _create(self):
        return CocoaFolderTreeImpl(interface=self)
