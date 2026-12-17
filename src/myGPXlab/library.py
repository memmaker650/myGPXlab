"""Biblioteca de la app: carpetas y rutas abiertas, guardadas en un JSON.

Las carpetas son internas de la app (no son carpetas del disco) y pueden
estar unas dentro de otras (campo `parent`). De cada GPX se
guarda una copia exacta en `<datos>/gpx/<sha256>.gpx`, de modo que la app no
depende de que el fichero original siga existiendo (y las rutas importadas de
una colección .mgl, que no tienen fichero propio, también se conservan).

El JSON guarda además lo que el usuario ha cambiado (carpeta, color,
actividad, visibilidad) y la colección .mgl abierta, para ⌘S.
"""

from __future__ import annotations

import json
import os
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .foldertree import sanitize_parents

LIBRARY_FILENAME = "biblioteca.json"
STORE_DIRNAME = "gpx"
LIBRARY_VERSION = 2

# Permite usar otra biblioteca (p. ej. en pruebas): MYGPXLAB_LIBRARY=/ruta/fichero.json
# La copia de los GPX va entonces a una carpeta "gpx" junto a ese fichero.
LIBRARY_ENV = "MYGPXLAB_LIBRARY"


def new_uid() -> str:
    return uuid.uuid4().hex


@dataclass
class Folder:
    id: int
    name: str
    uid: str = field(default_factory=new_uid)
    parent: int | None = None  # carpeta que la contiene (None = raíz)


@dataclass
class TrackEntry:
    uid: str = field(default_factory=new_uid)
    sha256: str | None = None  # copia en el almacén de la app
    source: str | None = None  # fichero GPX original (informativo)
    folder: int | None = None
    color: str | None = None
    activity: str | None = None
    visible: bool = True


@dataclass
class LibraryData:
    folders: list[Folder] = field(default_factory=list)
    tracks: list[TrackEntry] = field(default_factory=list)
    collection: str | None = None  # colección .mgl abierta (destino de ⌘S)


def library_path(data_dir: Path) -> Path:
    if env := os.environ.get(LIBRARY_ENV):
        return Path(env)
    return Path(data_dir) / LIBRARY_FILENAME


def store_dir(library_file: Path) -> Path:
    return Path(library_file).parent / STORE_DIRNAME


def store_file(library_file: Path, sha256: str) -> Path:
    return store_dir(library_file) / f"{sha256}.gpx"


def store_gpx(library_file: Path, sha256: str, raw: bytes) -> None:
    """Guarda la copia del GPX en el almacén (si no estaba ya)."""
    target = store_file(library_file, sha256)
    if target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(target)


def prune_store(library_file: Path, keep: set[str]) -> None:
    """Borra del almacén las copias de GPX que ya no usa ninguna ruta."""
    directory = store_dir(library_file)
    if not directory.is_dir():
        return
    for f in directory.glob("*.gpx"):
        if f.stem not in keep:
            try:
                f.unlink()
            except OSError:
                pass


def load_library(path: Path) -> LibraryData:
    """Lee la biblioteca. Si no existe o está dañada, devuelve una vacía.

    Acepta también el formato anterior (versión 1), que solo guardaba la ruta
    del fichero original en "path".
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return LibraryData()
    if not isinstance(raw, dict):
        return LibraryData()

    folders = []
    for f in raw.get("folders", []):
        try:
            parent = f.get("parent")
            folders.append(
                Folder(
                    id=int(f["id"]),
                    name=str(f["name"]),
                    uid=str(f.get("uid") or new_uid()),
                    parent=int(parent) if parent is not None else None,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    # Padres que no existen o ciclos (fichero editado a mano): a la raíz.
    fixed = sanitize_parents({f.id: f.parent for f in folders})
    for f in folders:
        f.parent = fixed[f.id]
    folder_ids = {f.id for f in folders}

    tracks = []
    for t in raw.get("tracks", []):
        if not isinstance(t, dict):
            continue
        source = t.get("source") or t.get("path")
        sha = t.get("sha256")
        if not sha and not source:
            continue
        folder = t.get("folder")
        tracks.append(
            TrackEntry(
                uid=str(t.get("uid") or new_uid()),
                sha256=sha,
                source=source,
                folder=folder if folder in folder_ids else None,
                color=t.get("color"),
                activity=t.get("activity"),
                visible=bool(t.get("visible", True)),
            )
        )
    collection = raw.get("collection")
    return LibraryData(
        folders=folders,
        tracks=tracks,
        collection=str(collection) if collection else None,
    )


def save_library(path: Path, data: LibraryData) -> None:
    """Guarda la biblioteca de forma atómica (fichero temporal + rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": LIBRARY_VERSION,
        "collection": data.collection,
        "folders": [asdict(f) for f in data.folders],
        "tracks": [asdict(t) for t in data.tracks],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
