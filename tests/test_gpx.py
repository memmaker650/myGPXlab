from pathlib import Path

import pytest

from myGPXlab.gpx import (
    Activity,
    GpxError,
    elevation_gain_loss,
    haversine_m,
    parse_gpx,
)

DATA = Path(__file__).parent / "data"


def test_haversine_one_degree_latitude():
    assert haversine_m(40.0, -4.0, 41.0, -4.0) == pytest.approx(111_195, rel=1e-3)


def test_elevation_gain_loss_filters_noise():
    # Oscilaciones de 1 m no cuentan; la subida de 100 m y la bajada de 50 m sí.
    eles = [100, 101, 100, 101, 150, 200, 199, 200, 150]
    gain, loss = elevation_gain_loss(eles)
    assert gain == pytest.approx(100)
    assert loss == pytest.approx(50)


def test_parse_cycling_sample():
    track = parse_gpx(DATA / "bici_cercedilla.gpx")
    assert track.name == "Vuelta en bici por Cercedilla"
    assert track.activity is Activity.CYCLING
    assert track.stats.num_points == 701
    assert 20_000 < track.stats.distance_m < 40_000
    assert track.stats.gain_m > 300
    assert track.stats.duration is not None
    dist, ele, idx = track.profile()
    assert len(dist) == len(ele) == len(idx) == 701
    assert dist == sorted(dist)


def test_parse_hiking_sample_with_waypoints():
    track = parse_gpx(DATA / "senderismo_navacerrada.gpx")
    assert track.activity is Activity.WALKING
    assert [w.name for w in track.waypoints][-1] == "Puerto de Navacerrada"
    assert track.stats.max_ele > track.stats.min_ele + 600


GPX10_ROUTE = b"""<?xml version="1.0"?>
<gpx version="1.0" xmlns="http://www.topografix.com/GPX/1/0">
  <rte><name>Ruta planificada</name>
    <rtept lat="40.0" lon="-4.0"/>
    <rtept lat="40.01" lon="-4.0"/>
  </rte>
</gpx>"""


def test_parse_route_without_elevation_or_time():
    track = parse_gpx(GPX10_ROUTE)
    assert track.name == "Ruta planificada"
    assert not track.has_elevation
    assert track.activity is Activity.UNKNOWN
    assert track.stats.distance_m == pytest.approx(1112, rel=1e-2)


def test_speed_based_activity_guess():
    pts = "".join(
        f'<trkpt lat="{40 + i * 0.001:.4f}" lon="-4"><time>2026-01-01T10:{i:02d}:00Z</time></trkpt>'
        for i in range(10)
    )
    # ~111 m por minuto ≈ 6.7 km/h → andando
    gpx = f'<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>{pts}</trkseg></trk></gpx>'
    assert parse_gpx(gpx.encode()).activity is Activity.WALKING


def test_invalid_files():
    with pytest.raises(GpxError):
        parse_gpx(b"<html></html>")
    with pytest.raises(GpxError):
        parse_gpx(b"<gpx><trk></trk></gpx>")
    with pytest.raises(GpxError):
        parse_gpx(b"not xml")
