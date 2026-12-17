from myGPXlab.library import Folder, LibraryData, TrackEntry, load_library, save_library


def test_roundtrip(tmp_path):
    path = tmp_path / "sub" / "biblioteca.json"
    data = LibraryData(
        folders=[Folder(1, "Bici"), Folder(2, "Montaña")],
        tracks=[
            TrackEntry("/rutas/a.gpx", folder=1, color="#e6194b", activity="cycling"),
            TrackEntry("/rutas/b.gpx", folder=None, visible=False),
        ],
    )
    save_library(path, data)
    assert load_library(path) == data


def test_missing_or_corrupt_file_gives_empty_library(tmp_path):
    assert load_library(tmp_path / "no-existe.json") == LibraryData()
    bad = tmp_path / "mal.json"
    bad.write_text("{no es json")
    assert load_library(bad) == LibraryData()


def test_track_in_unknown_folder_goes_to_root(tmp_path):
    path = tmp_path / "b.json"
    path.write_text('{"folders": [], "tracks": [{"path": "/x.gpx", "folder": 7}]}')
    assert load_library(path).tracks[0].folder is None
