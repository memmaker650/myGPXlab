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


# --- Tipo de recorrido -------------------------------------------------------

from myGPXlab.gpx import RouteShape  # noqa: E402


def _gpx(coords):
    pts = "".join(f'<trkpt lat="{la:.6f}" lon="{lo:.6f}"/>' for la, lo in coords)
    return f'<gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>{pts}</trkseg></trk></gpx>'.encode()


def test_shape_of_samples():
    assert parse_gpx(DATA / "bici_cercedilla.gpx").shape is RouteShape.LOOP
    assert parse_gpx(DATA / "senderismo_navacerrada.gpx").shape is RouteShape.LINEAR


def test_shape_out_and_back_same_path():
    # 5 km hacia el norte con puntos cada ~220 m y vuelta por el mismo camino
    # (desplazada ~15 m, como haría el GPS).
    ida = [(40.0 + i * 0.002, -4.0) for i in range(23)]
    vuelta = [(la - 0.001, lo + 0.00018) for la, lo in reversed(ida)]
    track = parse_gpx(_gpx(ida + vuelta))
    assert track.shape is RouteShape.OUT_AND_BACK
    assert not track.shape.shows_direction


def test_shape_loop_with_different_return():
    # Ida hacia el norte y vuelta por un camino paralelo a ~1 km.
    ida = [(40.0 + i * 0.002, -4.0) for i in range(23)]
    vuelta = [(la, lo + 0.012) for la, lo in reversed(ida)]
    track = parse_gpx(_gpx(ida + vuelta + [ida[0]]))
    assert track.shape is RouteShape.LOOP
    assert track.shape.shows_direction


def test_shape_linear_needs_3_km_between_start_and_end():
    # Inicio y fin a ~2.2 km: no cuenta como lineal (se trata como circular).
    cerca = [(40.0 + i * 0.001, -4.0) for i in range(21)]
    assert parse_gpx(_gpx(cerca)).shape is RouteShape.LOOP
    # Inicio y fin a ~4.4 km: lineal.
    lejos = [(40.0 + i * 0.001, -4.0) for i in range(41)]
    assert parse_gpx(_gpx(lejos)).shape is RouteShape.LINEAR


def test_shape_out_and_back_sample():
    assert parse_gpx(DATA / "carrera_ida_vuelta.gpx").shape is RouteShape.OUT_AND_BACK
