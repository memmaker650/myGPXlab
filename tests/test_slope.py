import pytest

from myGPXlab.slope import CLIMB_MIN_LENGTH_M, find_climbs, grade_color


def _profile(*legs, step_m=10.0):
    """Perfil sintético: cada tramo es (longitud m, pendiente %)."""
    dist, ele = [0.0], [1000.0]
    for length, grade in legs:
        n = int(length / step_m)
        for _ in range(n):
            dist.append(dist[-1] + step_m / 1000)
            ele.append(ele[-1] + step_m * grade / 100)
    return dist, ele


@pytest.mark.parametrize(
    "grade, color",
    [
        (1.9, None),
        (2.0, "#2ca02c"),
        (4.9, "#2ca02c"),
        (5.0, "#ff8c00"),
        (9.9, "#ff8c00"),
        (10.0, "#d62728"),
        (16.9, "#d62728"),
        (17.0, "#111111"),
        (30.0, "#111111"),
        (-8.0, None),
    ],
)
def test_grade_bands(grade, color):
    assert grade_color(grade) == color


def test_flat_and_descents_have_no_climbs():
    assert find_climbs(*_profile((1000, 0), (1000, -6))) == []


def test_short_climb_is_ignored():
    dist, ele = _profile((1000, 0), (200, 8), (1000, 0))
    assert find_climbs(dist, ele) == []


def test_climb_with_linked_grades():
    # Llano, subida que enlaza 4 %, 8 %, 13 % y 20 %, y llano.
    dist, ele = _profile((1000, 0), (500, 4), (500, 8), (500, 13), (500, 20), (1000, 0))
    climbs = find_climbs(dist, ele)
    assert len(climbs) == 1
    climb = climbs[0]
    assert climb.length_m >= CLIMB_MIN_LENGTH_M
    assert 0.9 <= climb.start_km <= 1.1
    assert 2.9 <= climb.end_km <= 3.1
    colors = [s.color for s in climb.sections]
    # Las cuatro bandas, en orden y sin repetirse (los tramos iguales se unen).
    assert colors == ["#2ca02c", "#ff8c00", "#d62728", "#111111"]


def test_short_flat_does_not_split_a_climb():
    dist, ele = _profile((1000, 0), (400, 7), (100, 0), (400, 7), (1000, 0))
    climbs = find_climbs(dist, ele)
    assert len(climbs) == 1
    assert climbs[0].length_m >= 800


def test_long_flat_splits_climbs():
    dist, ele = _profile((1000, 0), (400, 7), (600, 0), (400, 7), (1000, 0))
    assert len(find_climbs(dist, ele)) == 2


def test_gps_noise_on_flat_is_not_a_climb():
    dist, ele = _profile((3000, 0))
    ele = [e + (0.6 if i % 2 else -0.6) for i, e in enumerate(ele)]  # ruido ±0,6 m
    assert find_climbs(dist, ele) == []


def test_empty_profile():
    assert find_climbs([], []) == []
    assert find_climbs([0.0], [1000.0]) == []
