from myGPXlab.foldertree import (
    ancestors,
    can_move,
    descendants,
    path_name,
    sanitize_parents,
    walk,
)

# 1 Bici ─ 2 Carretera ─ 3 2026
#        └ 4 Montaña
# 5 Andar
PARENTS = {1: None, 2: 1, 3: 2, 4: 1, 5: None}
NAMES = {1: "Bici", 2: "Carretera", 3: "2026", 4: "Montaña", 5: "Andar"}


def test_ancestors_and_descendants():
    assert ancestors(PARENTS, 3) == [2, 1]
    assert ancestors(PARENTS, 1) == []
    assert descendants(PARENTS, 1) == {2, 3, 4}
    assert descendants(PARENTS, 3) == set()


def test_path_name():
    assert path_name(PARENTS, NAMES, 3) == "Bici / Carretera / 2026"
    assert path_name(PARENTS, NAMES, 5) == "Andar"


def test_walk_parents_first_sorted():
    order = walk(PARENTS, sort_key=lambda k: NAMES[k].lower())
    assert order == [(5, 0), (1, 0), (2, 1), (3, 2), (4, 1)]


def test_can_move():
    assert can_move(PARENTS, 4, 2)  # Montaña dentro de Carretera
    assert can_move(PARENTS, 2, None)  # a la raíz
    assert not can_move(PARENTS, 1, 1)  # en sí misma
    assert not can_move(PARENTS, 1, 3)  # dentro de una subcarpeta suya
    assert not can_move(PARENTS, 1, 99)  # carpeta que no existe


def test_sanitize_parents_fixes_missing_and_cycles():
    fixed = sanitize_parents({1: None, 2: 99, 3: 4, 4: 3, 5: 5, 6: 1})
    assert fixed[1] is None
    assert fixed[2] is None  # padre inexistente
    assert fixed[5] is None  # dentro de sí misma
    assert fixed[6] == 1
    # El ciclo 3 ↔ 4 se rompe: al menos una queda en la raíz y no hay ciclo.
    assert None in (fixed[3], fixed[4])
    assert len(walk(fixed)) == 6  # todas alcanzables desde la raíz
