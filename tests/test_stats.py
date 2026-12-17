import pytest

from myGPXlab.stats import NO_FOLDER_NAME, TOTAL_NAME, RouteInfo, compute_stats
from myGPXlab.statsview import format_gain

A = RouteInfo("A", 10_000, 300)
B = RouteInfo("B", 30_000, 200)
C = RouteInfo("C", 5_000, 900)
D = RouteInfo("D", 8_000, 100)


def test_groups_by_folder_with_loose_and_total():
    groups = compute_stats(
        [(2, "Montaña"), (1, "bici"), (3, "Vacía")],
        [(1, A), (1, B), (2, C), (None, D)],
    )
    assert [g.name for g in groups] == ["bici", "Montaña", "Vacía", NO_FOLDER_NAME, TOTAL_NAME]
    bici, monte, vacia, loose, total = groups

    assert bici.count == 2
    assert bici.distance_m == 40_000
    assert bici.gain_m == 500
    assert bici.avg_distance_m == 20_000
    assert bici.avg_gain_m == 250
    assert bici.longest == B
    assert bici.most_gain == A

    assert monte.longest == monte.most_gain == C
    assert vacia.count == 0 and vacia.avg_distance_m is None and vacia.longest is None
    assert loose.routes == [D] and not loose.is_folder

    assert total.is_total and total.count == 4
    assert total.distance_m == 53_000
    assert total.gain_m == 1_500
    assert total.avg_gain_m == pytest.approx(375)
    assert total.longest == B and total.most_gain == C


def test_no_loose_group_when_all_routes_are_in_folders():
    groups = compute_stats([(1, "X")], [(1, A)])
    assert [g.name for g in groups] == ["X", TOTAL_NAME]


def test_unknown_folder_counts_as_loose():
    groups = compute_stats([], [(99, A)])
    assert [g.name for g in groups] == [NO_FOLDER_NAME, TOTAL_NAME]


def test_empty():
    (total,) = compute_stats([], [])
    assert total.count == 0 and total.distance_m == 0 and total.longest is None


def test_format_gain():
    assert format_gain(752.4) == "752 m"
    assert format_gain(12345.6) == "12.346 m"
