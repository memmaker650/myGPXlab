"""toga.Tree con arrastrar y soltar (solo macOS).

Toga no ofrece drag & drop, así que se sustituye el NSOutlineView de
toga_cocoa por una subclase que:

- permite arrastrar las filas de tipo "track",
- acepta soltarlas sobre una carpeta (o sobre una ruta, que equivale a su
  carpeta) o sobre el espacio vacío (raíz: la ruta sale de su carpeta),
- avisa a Python con `on_drop_track(track_id, folder_id | None)`.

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

DRAG_TYPE = "com.skullwithgasmask.mygpxlab.track"
NSDragOperationNone = 0
NSDragOperationMove = 16
NSOutlineViewDropOnItemIndex = -1


def _node(item):
    return item.attrs["node"] if item is not None else None


class GPXOutlineView(TogaTree):
    # --- origen del arrastre -------------------------------------------------

    @objc_method
    def outlineView_pasteboardWriterForItem_(self, tree, item):
        node = _node(item)
        if getattr(node, "kind", None) != "track":
            return None  # las carpetas no se arrastran
        pb_item = NSPasteboardItem.alloc().init()
        pb_item.setString(str(node.ref), forType=at(DRAG_TYPE))
        return pb_item

    # --- destino del arrastre ------------------------------------------------

    @objc_method
    def outlineView_validateDrop_proposedItem_proposedChildIndex_(
        self, tree, info, item, index: int
    ) -> int:
        if info.draggingPasteboard.stringForType(at(DRAG_TYPE)) is None:
            return NSDragOperationNone
        node = _node(item)
        if node is not None and node.kind == "track":
            # Soltar sobre una ruta = soltar en la carpeta que la contiene.
            parent = self.parentForItem(item)
            tree.setDropItem(parent, dropChildIndex=NSOutlineViewDropOnItemIndex)
        elif node is not None:
            tree.setDropItem(item, dropChildIndex=NSOutlineViewDropOnItemIndex)
        else:
            tree.setDropItem(None, dropChildIndex=NSOutlineViewDropOnItemIndex)
        return NSDragOperationMove

    @objc_method
    def outlineView_acceptDrop_item_childIndex_(self, tree, info, item, index: int) -> bool:
        value = info.draggingPasteboard.stringForType(at(DRAG_TYPE))
        if value is None:
            return False
        try:
            track_id = int(str(value))
        except ValueError:
            return False
        node = _node(item)
        folder_id = node.ref if node is not None and node.kind == "folder" else None
        handler = getattr(self.interface, "on_drop_track", None)
        if handler is not None:
            # Se aplaza para no modificar el árbol mientras AppKit termina el drop.
            toga.App.app.loop.call_soon(handler, track_id, folder_id)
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
    """toga.Tree que admite arrastrar rutas a carpetas (macOS)."""

    def __init__(
        self,
        *args,
        on_drop_track: Callable[[int, int | None], None] | None = None,
        **kwargs,
    ):
        self.on_drop_track = on_drop_track
        super().__init__(*args, **kwargs)

    def _create(self):
        return CocoaFolderTreeImpl(interface=self)
