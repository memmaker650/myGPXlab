from pathlib import Path

import pytest

from myGPXlab.collection import (
    CollectionError,
    CollectionFolder,
    CollectionTrack,
    Manifest,
    compute_changes,
    read_collection,
    read_manifest,
    write_collection,
)

DATA = Path(__file__).parent / "data"


def _manifest():
    bici = (DATA / "bici_cercedilla.gpx").read_bytes()
    sender = (DATA / "senderismo_navacerrada.gpx").read_bytes()
    return Manifest(
        folders=[CollectionFolder("f1", "Bici"), CollectionFolder("f2", "Montaña")],
        tracks=[
            CollectionTrack("t1", "Vuelta", "f1", "bici.gpx", "#e6194b", "cycling", True, raw=bici),
            CollectionTrack("t2", "Senderismo", None, "sender.gpx", None, "walking", False, raw=sender),
        ],
    )


def test_roundtrip_keeps_gpx_bytes(tmp_path):
    path = tmp_path / "c.mgl"
    m = _manifest()
    write_collection(path, m)
    assert path.read_bytes().startswith(b"MYGPXLAB-COLLECTION 1 ")
    result = read_collection(path)
    assert not result.folder_errors and not result.track_errors
    assert [f.name for f in result.folders] == ["Bici", "Montaña"]
    assert [t.entry.folder for t in result.tracks] == ["f1", None]
    assert result.tracks[0].entry.raw == m.tracks[0].raw  # GPX idéntico byte a byte
    assert result.tracks[1].entry.visible is False
    assert result.tracks[0].track.stats.num_points == 701


def test_corrupted_track_is_reported_but_others_import(tmp_path):
    path = tmp_path / "c.mgl"
    write_collection(path, _manifest())
    content = bytearray(path.read_bytes())
    # Estropear un byte dentro de los datos de la segunda ruta (al final del fichero).
    content[-200] = ord("#")
    path.write_bytes(bytes(content))
    result = read_collection(path)
    assert len(result.tracks) == 1
    assert len(result.track_errors) == 1


def test_bad_folder_entries_are_errors(tmp_path):
    path = tmp_path / "c.mgl"
    m = _manifest()
    m.folders.append(CollectionFolder("f1", "Duplicada"))
    m.folders.append(CollectionFolder("f3", " "))
    write_collection(path, m)
    result = read_collection(path)
    assert len(result.folders) == 2
    assert len(result.folder_errors) == 2


def test_not_a_collection(tmp_path):
    path = tmp_path / "x.mgl"
    path.write_bytes(b"hola\n")
    with pytest.raises(CollectionError):
        read_collection(path)


def test_compute_changes(tmp_path):
    path = tmp_path / "c.mgl"
    saved = _manifest()
    write_collection(path, saved)
    current = read_manifest(path)
    assert compute_changes(current, read_manifest(path)) == []

    current.folders[1].name = "Sierra"  # renombrar
    current.folders.append(CollectionFolder("f9", "Nueva"))
    current.tracks[0].folder = "f2"  # mover
    current.tracks[1].visible = True
    del current.tracks[1:]  # quitar la segunda (antes se cambió, da igual)
    current.tracks.append(CollectionTrack("t9", "Otra", None, sha256="abc"))
    rows = dict(compute_changes(current, read_manifest(path)))
    assert rows["📁 Sierra"].startswith("Carpeta renombrada")
    assert rows["📁 Nueva"] == "Carpeta nueva"
    assert rows["Vuelta"] == "Movida «Bici» → «Sierra»"
    assert rows["Senderismo"] == "Ruta eliminada"
    assert rows["Otra"] == "Ruta nueva"


def test_changes_against_missing_file_are_all_new():
    rows = compute_changes(_manifest(), None)
    assert ("Vuelta", "Ruta nueva") in rows and ("📁 Bici", "Carpeta nueva") in rows


def test_sample_collection_imports_cleanly():
    result = read_collection(DATA / "ejemplo.mgl")
    assert not result.folder_errors and not result.track_errors
    assert len(result.folders) == 2 and len(result.tracks) == 3


def test_compute_changes_one_row_per_change(tmp_path):
    path = tmp_path / "c.mgl"
    write_collection(path, _manifest())
    current = read_manifest(path)
    current.tracks[0].folder = "f2"
    current.tracks[0].color = "#000000"
    current.tracks[0].visible = not current.tracks[0].visible
    rows = [r for r in compute_changes(current, read_manifest(path)) if r[0] == "Vuelta"]
    assert len(rows) == 3
    assert rows[0][1].startswith("Movida ")
    assert rows[1][1].startswith("Color ")
    assert rows[2][1].startswith("Ahora ")


def test_subfolders_roundtrip_and_changes(tmp_path):
    path = tmp_path / "c.mgl"
    m = _manifest()
    m.folders.append(CollectionFolder("f3", "Carretera", parent="f1"))
    m.folders.append(CollectionFolder("f4", "Huérfana", parent="no-existe"))
    write_collection(path, m)
    result = read_collection(path)
    parents = {f.name: f.parent for f in result.folders}
    assert parents["Carretera"] == "f1"
    assert parents["Huérfana"] is None  # padre que no existe: a la raíz

    current = read_manifest(path)
    for f in current.folders:
        if f.uid == "f3":
            f.parent = "f2"  # Carretera pasa de Bici a Montaña
    rows = compute_changes(current, read_manifest(path))
    assert ("📁 Montaña / Carretera", "Carpeta movida «Bici» → «Montaña»") in rows
