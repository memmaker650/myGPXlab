"""Colecciones .mgl: carpetas y rutas GPX en un único fichero.

Formato (texto UTF-8, se puede abrir con cualquier editor):

    MYGPXLAB-COLLECTION 1 <N>\\n      ← cabecera: versión y tamaño en bytes del índice
    { ...índice JSON (N bytes)... }\\n  ← carpetas y rutas
    <GPX 1>\\n<GPX 2>\\n...             ← los GPX originales, uno tras otro

En el índice, cada ruta indica dónde está su GPX dentro de la zona de datos
(`offset` y `length` en bytes, contando desde el primer byte tras el índice)
y su huella `sha256`, que sirve para detectar ficheros dañados. Los GPX se
guardan exactamente como eran (con toda su información, extensiones incluidas).

Las carpetas tienen campo `parent`: el uid de la carpeta que las contiene, o
null si están en la raíz (subcarpetas).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from .foldertree import path_name, sanitize_parents
from datetime import datetime, timezone
from pathlib import Path

from .gpx import GpxError, GpxTrack, parse_gpx

MAGIC = b"MYGPXLAB-COLLECTION"
FORMAT_VERSION = 1
EXTENSION = "mgl"


class CollectionError(Exception):
    """El fichero no es una colección válida (no se puede importar nada)."""


@dataclass
class CollectionFolder:
    uid: str
    name: str
    parent: str | None = None


@dataclass
class CollectionTrack:
    uid: str
    name: str
    folder: str | None  # uid de la carpeta, o None si está suelta
    file: str = ""  # nombre del GPX original (informativo)
    color: str | None = None
    activity: str | None = None
    visible: bool = True
    sha256: str = ""
    raw: bytes = field(default=b"", repr=False)


@dataclass
class Manifest:
    """Índice de una colección (sin los datos GPX)."""

    folders: list[CollectionFolder] = field(default_factory=list)
    tracks: list[CollectionTrack] = field(default_factory=list)


@dataclass
class ImportedTrack:
    entry: CollectionTrack
    track: GpxTrack


@dataclass
class ReadResult:
    folders: list[CollectionFolder] = field(default_factory=list)
    tracks: list[ImportedTrack] = field(default_factory=list)
    folder_errors: list[str] = field(default_factory=list)
    track_errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Escritura
# ---------------------------------------------------------------------------


def write_collection(path: str | Path, manifest: Manifest) -> None:
    """Escribe la colección (de forma atómica: temporal + rename)."""
    data = bytearray()
    tracks_json = []
    for t in manifest.tracks:
        offset = len(data)
        data += t.raw
        data += b"\n"
        tracks_json.append(
            {
                "uid": t.uid,
                "name": t.name,
                "folder": t.folder,
                "file": t.file,
                "color": t.color,
                "activity": t.activity,
                "visible": t.visible,
                "sha256": hashlib.sha256(t.raw).hexdigest(),
                "offset": offset,
                "length": len(t.raw),
            }
        )
    index = {
        "format": "myGPXlab-collection",
        "version": FORMAT_VERSION,
        "saved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "folders": [
            {"uid": f.uid, "name": f.name, "parent": f.parent} for f in manifest.folders
        ],
        "tracks": tracks_json,
    }
    index_bytes = json.dumps(index, ensure_ascii=False, indent=2).encode("utf-8")
    header = MAGIC + f" {FORMAT_VERSION} {len(index_bytes)}\n".encode("ascii")

    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(header)
        fh.write(index_bytes)
        fh.write(b"\n")
        fh.write(data)
    tmp.replace(path)


# ---------------------------------------------------------------------------
# Lectura
# ---------------------------------------------------------------------------


def _split(content: bytes) -> tuple[dict, bytes]:
    """Separa el índice JSON y la zona de datos."""
    newline = content.find(b"\n")
    if newline < 0:
        raise CollectionError("No es una colección de myGPXlab (falta la cabecera).")
    parts = content[:newline].split()
    if len(parts) != 3 or parts[0] != MAGIC:
        raise CollectionError("No es una colección de myGPXlab.")
    try:
        version, size = int(parts[1]), int(parts[2])
    except ValueError as exc:
        raise CollectionError("Cabecera de colección dañada.") from exc
    if version > FORMAT_VERSION:
        raise CollectionError(
            f"La colección es de una versión más nueva de myGPXlab (formato {version})."
        )
    start = newline + 1
    if size < 0 or start + size > len(content):
        raise CollectionError("El índice de la colección está incompleto.")
    try:
        index = json.loads(content[start : start + size].decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise CollectionError(f"El índice de la colección no es JSON válido: {exc}") from exc
    if not isinstance(index, dict):
        raise CollectionError("El índice de la colección no es válido.")
    data = content[start + size + 1 :]  # +1: salto de línea tras el índice
    return index, data


def _str(value) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _parse_folders(index: dict, result: ReadResult | None) -> list[CollectionFolder]:
    folders: list[CollectionFolder] = []
    seen: set[str] = set()
    for i, f in enumerate(index.get("folders") or []):
        uid = _str(f.get("uid")) if isinstance(f, dict) else None
        name = _str(f.get("name")) if isinstance(f, dict) else None
        if uid is None or name is None or uid in seen:
            if result is not None:
                why = "repetida" if uid in seen else "sin nombre o identificador"
                result.folder_errors.append(f"Carpeta {i + 1}: {why}")
            continue
        seen.add(uid)
        folders.append(CollectionFolder(uid=uid, name=name.strip(), parent=_str(f.get("parent"))))
    # Subcarpetas: un padre que no existe (o un ciclo) deja la carpeta en la raíz.
    fixed = sanitize_parents({f.uid: f.parent for f in folders})
    for f in folders:
        f.parent = fixed[f.uid]
    return folders


def _track_meta(t: dict, folder_uids: set[str]) -> CollectionTrack:
    folder = _str(t.get("folder"))
    return CollectionTrack(
        uid=_str(t.get("uid")) or "",
        name=_str(t.get("name")) or "",
        folder=folder if folder in folder_uids else None,
        file=_str(t.get("file")) or "",
        color=_str(t.get("color")),
        activity=_str(t.get("activity")),
        visible=bool(t.get("visible", True)),
        sha256=_str(t.get("sha256")) or "",
    )


def read_manifest(path: str | Path) -> Manifest:
    """Lee solo el índice (para comparar con lo que hay en la app)."""
    index, _ = _split(Path(path).read_bytes())
    folders = _parse_folders(index, None)
    uids = {f.uid for f in folders}
    tracks = [
        _track_meta(t, uids) for t in index.get("tracks") or [] if isinstance(t, dict)
    ]
    return Manifest(folders=folders, tracks=tracks)


def read_collection(path: str | Path) -> ReadResult:
    """Lee la colección completa y analiza cada GPX.

    Los problemas de una carpeta o ruta concreta no detienen la lectura: se
    anotan en `folder_errors` / `track_errors`. Solo un fichero ilegible en
    conjunto lanza CollectionError.
    """
    try:
        content = Path(path).read_bytes()
    except OSError as exc:
        raise CollectionError(f"No se puede leer el fichero: {exc}") from exc
    index, data = _split(content)

    result = ReadResult()
    result.folders = _parse_folders(index, result)
    folder_uids = {f.uid for f in result.folders}

    seen: set[str] = set()
    for i, t in enumerate(index.get("tracks") or []):
        label = f"Ruta {i + 1}"
        if not isinstance(t, dict):
            result.track_errors.append(f"{label}: entrada no válida")
            continue
        meta = _track_meta(t, folder_uids)
        label = f"Ruta {i + 1} ({meta.name or meta.file or 'sin nombre'})"
        offset, length = t.get("offset"), t.get("length")
        if not isinstance(offset, int) or not isinstance(length, int):
            result.track_errors.append(f"{label}: falta la posición de sus datos")
            continue
        if offset < 0 or length <= 0 or offset + length > len(data):
            result.track_errors.append(f"{label}: datos fuera del fichero (¿colección cortada?)")
            continue
        raw = bytes(data[offset : offset + length])
        digest = hashlib.sha256(raw).hexdigest()
        if meta.sha256 and digest != meta.sha256:
            result.track_errors.append(f"{label}: los datos GPX están dañados")
            continue
        try:
            track = parse_gpx(raw, name=meta.name or None, path=meta.file or None)
        except GpxError as exc:
            result.track_errors.append(f"{label}: {exc}")
            continue
        meta.raw = raw
        meta.sha256 = digest
        if not meta.uid or meta.uid in seen:
            meta.uid = ""  # la app le asignará uno nuevo
        else:
            seen.add(meta.uid)
        result.tracks.append(ImportedTrack(entry=meta, track=track))
    return result


# ---------------------------------------------------------------------------
# Cambios respecto al fichero (para ⌘S)
# ---------------------------------------------------------------------------

def compute_changes(
    current: Manifest,
    saved: Manifest | None,
    color_names: dict[str, str] | None = None,
    activity_names: dict[str, str] | None = None,
) -> list[tuple[str, str]]:
    """Diferencias entre lo que hay en la app y lo guardado en el fichero.

    Devuelve filas (elemento, cambio) listas para mostrar. Las rutas se
    emparejan por su identificador y, si no coincide, por su contenido GPX.
    """
    saved = saved or Manifest()
    color_names = color_names or {}
    activity_names = activity_names or {}
    rows: list[tuple[str, str]] = []

    # --- Carpetas ---
    old_folders = {f.uid: f for f in saved.folders}
    new_folders = {f.uid: f for f in current.folders}
    old_parents = {u: f.parent for u, f in old_folders.items()}
    new_parents = {u: f.parent for u, f in new_folders.items()}
    old_names = {u: f.name for u, f in old_folders.items()}
    new_names = {u: f.name for u, f in new_folders.items()}

    def folder_name(manifest_folders: dict, uid: str | None) -> str:
        if uid is None or uid not in manifest_folders:
            return "(sin carpeta)"
        if manifest_folders is old_folders:
            return f"«{path_name(old_parents, old_names, uid)}»"
        return f"«{path_name(new_parents, new_names, uid)}»"

    for uid, f in new_folders.items():
        label = f"📁 {path_name(new_parents, new_names, uid)}"
        if uid not in old_folders:
            rows.append((label, "Carpeta nueva"))
            continue
        old = old_folders[uid]
        if old.name != f.name:
            rows.append((label, f"Carpeta renombrada (antes «{old.name}»)"))
        if old.parent != f.parent:
            rows.append(
                (
                    label,
                    f"Carpeta movida {folder_name(old_folders, old.parent).replace('(sin carpeta)', '(raíz)')}"
                    f" → {folder_name(new_folders, f.parent).replace('(sin carpeta)', '(raíz)')}",
                )
            )
    for uid, f in old_folders.items():
        if uid not in new_folders:
            rows.append((f"📁 {path_name(old_parents, old_names, uid)}", "Carpeta eliminada"))

    # --- Rutas ---
    old_by_uid = {t.uid: t for t in saved.tracks if t.uid}
    old_by_sha = {t.sha256: t for t in saved.tracks if t.sha256}
    matched: set[int] = set()
    for t in current.tracks:
        old = old_by_uid.get(t.uid) or old_by_sha.get(t.sha256)
        if old is None:
            rows.append((t.name, "Ruta nueva"))
            continue
        matched.add(id(old))
        changes = []
        if old.sha256 and t.sha256 and old.sha256 != t.sha256:
            changes.append("Datos GPX distintos")
        old_folder = folder_name(old_folders, old.folder)
        new_folder = folder_name(new_folders, t.folder)
        if old_folder != new_folder:
            changes.append(f"Movida {old_folder} → {new_folder}")
        if old.color != t.color:
            changes.append(
                f"Color {color_names.get(old.color or '', old.color or '—')}"
                f" → {color_names.get(t.color or '', t.color or '—')}"
            )
        if old.activity != t.activity:
            changes.append(
                f"Actividad {activity_names.get(old.activity or '', old.activity or '—')}"
                f" → {activity_names.get(t.activity or '', t.activity or '—')}"
            )
        if old.visible != t.visible:
            changes.append("Ahora visible" if t.visible else "Ahora oculta")
        # Un cambio por fila, para que quepa en la tabla.
        rows.extend((t.name, change) for change in changes)
    for t in saved.tracks:
        if id(t) not in matched:
            rows.append((t.name or t.file or "Ruta", "Ruta eliminada"))
    return rows
