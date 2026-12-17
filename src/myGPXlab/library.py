"""Biblioteca de la app: carpetas y rutas abiertas, guardadas en un JSON.

Las carpetas son internas de la app (no son carpetas del disco). De cada ruta
se guarda la ruta del fichero GPX y lo que el usuario ha cambiado (carpeta,
color, actividad, visibilidad), para restaurarlo al abrir la app.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

LIBRARY_FILENAME = "biblioteca.json"
LIBRARY_VERSION = 1

# Permite usar otra biblioteca (p. ej. en pruebas): MYGPXLAB_LIBRARY=/ruta/fichero.json
LIBRARY_ENV = "MYGPXLAB_LIBRARY"


@dataclass
class Folder:
    id: int
    name: str


@dataclass
class TrackEntry:
    path: str
    folder: int | None = None
    color: str | None = None
    activity: str | None = None
    visible: bool = True


@dataclass
class LibraryData:
    folders: list[Folder] = field(default_factory=list)
    tracks: list[TrackEntry] = field(default_factory=list)


def library_path(data_dir: Path) -> Path:
    if env := os.environ.get(LIBRARY_ENV):
        return Path(env)
    return Path(data_dir) / LIBRARY_FILENAME


def load_library(path: Path) -> LibraryData:
    """Lee la biblioteca. Si no existe o está dañada, devuelve una vacía."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return LibraryData()
    folders = []
    for f in raw.get("folders", []):
        try:
            folders.append(Folder(id=int(f["id"]), name=str(f["name"])))
        except (KeyError, TypeError, ValueError):
            continue
    folder_ids = {f.id for f in folders}
    tracks = []
    for t in raw.get("tracks", []):
        if not isinstance(t, dict) or "path" not in t:
            continue
        folder = t.get("folder")
        tracks.append(
            TrackEntry(
                path=str(t["path"]),
                folder=folder if folder in folder_ids else None,
                color=t.get("color"),
                activity=t.get("activity"),
                visible=bool(t.get("visible", True)),
            )
        )
    return LibraryData(folders=folders, tracks=tracks)


def save_library(path: Path, data: LibraryData) -> None:
    """Guarda la biblioteca de forma atómica (fichero temporal + rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": LIBRARY_VERSION,
        "folders": [asdict(f) for f in data.folders],
        "tracks": [asdict(t) for t in data.tracks],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
