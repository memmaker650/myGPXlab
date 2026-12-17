from myGPXlab.library import (
    Folder,
    LibraryData,
    TrackEntry,
    load_library,
    prune_store,
    save_library,
    store_file,
    store_gpx,
)


def test_roundtrip(tmp_path):
    path = tmp_path / "sub" / "biblioteca.json"
    data = LibraryData(
        folders=[Folder(1, "Bici", "f1"), Folder(2, "Montaña", "f2")],
        tracks=[
            TrackEntry("t1", "aaa", "/rutas/a.gpx", folder=1, color="#e6194b", activity="cycling"),
            TrackEntry("t2", "bbb", None, folder=None, visible=False),
        ],
        collection="/colecciones/mias.mgl",
    )
    save_library(path, data)
    assert load_library(path) == data


def test_reads_version_1_format(tmp_path):
    path = tmp_path / "b.json"
    path.write_text(
        '{"version": 1, "folders": [{"id": 1, "name": "Bici"}],'
        ' "tracks": [{"path": "/x.gpx", "folder": 1, "color": "#e6194b"}]}'
    )
    lib = load_library(path)
    assert lib.folders[0].name == "Bici" and lib.folders[0].uid
    assert lib.tracks[0].source == "/x.gpx" and lib.tracks[0].sha256 is None
    assert lib.tracks[0].folder == 1 and lib.tracks[0].uid


def test_missing_or_corrupt_file_gives_empty_library(tmp_path):
    assert load_library(tmp_path / "no-existe.json") == LibraryData()
    bad = tmp_path / "mal.json"
    bad.write_text("{no es json")
    assert load_library(bad) == LibraryData()


def test_track_in_unknown_folder_goes_to_root(tmp_path):
    path = tmp_path / "b.json"
    path.write_text('{"folders": [], "tracks": [{"source": "/x.gpx", "folder": 7}]}')
    assert load_library(path).tracks[0].folder is None


def test_store_and_prune(tmp_path):
    lib = tmp_path / "biblioteca.json"
    store_gpx(lib, "aaa", b"<gpx/>")
    store_gpx(lib, "bbb", b"<gpx></gpx>")
    prune_store(lib, keep={"aaa"})
    assert store_file(lib, "aaa").read_bytes() == b"<gpx/>"
    assert not store_file(lib, "bbb").exists()


def test_folder_parents_saved_and_sanitized(tmp_path):
    from myGPXlab.library import Folder, LibraryData, load_library, save_library

    path = tmp_path / "biblioteca.json"
    data = LibraryData(
        folders=[
            Folder(1, "Bici"),
            Folder(2, "Carretera", parent=1),
            Folder(3, "Rota", parent=42),
            Folder(4, "A", parent=5),
            Folder(5, "B", parent=4),
        ]
    )
    save_library(path, data)
    loaded = {f.id: f.parent for f in load_library(path).folders}
    assert loaded[2] == 1
    assert loaded[3] is None
    assert None in (loaded[4], loaded[5])
