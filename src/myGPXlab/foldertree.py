"""Jerarquía de carpetas (subcarpetas).

Funciones sobre un diccionario `id → id de la carpeta padre` (None = raíz).
Sirven igual para los ids enteros de la biblioteca que para los uid de las
colecciones .mgl.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable, Mapping
from typing import TypeVar

K = TypeVar("K", bound=Hashable)

PATH_SEPARATOR = " / "


def sanitize_parents(parents: Mapping[K, K | None]) -> dict[K, K | None]:
    """Corrige padres imposibles: los que no existen y los ciclos.

    Una carpeta cuyo padre no existe, o que forma parte de un ciclo (A dentro
    de B y B dentro de A), pasa a la raíz. Devuelve un diccionario nuevo.
    """
    fixed: dict[K, K | None] = {k: (p if p in parents and p != k else None) for k, p in parents.items()}
    for start in fixed:
        seen = {start}
        node = fixed[start]
        while node is not None:
            if node in seen:
                fixed[start] = None  # ciclo: esta carpeta se cuelga de la raíz
                break
            seen.add(node)
            node = fixed[node]
    return fixed


def ancestors(parents: Mapping[K, K | None], key: K) -> list[K]:
    """Carpetas que contienen a `key`, de la más cercana a la raíz."""
    result: list[K] = []
    node = parents.get(key)
    while node is not None and node not in result and node != key:
        result.append(node)
        node = parents.get(node)
    return result


def descendants(parents: Mapping[K, K | None], key: K) -> set[K]:
    """Todas las subcarpetas de `key`, a cualquier profundidad (sin ella)."""
    children: dict[K | None, list[K]] = {}
    for k, p in parents.items():
        children.setdefault(p, []).append(k)
    result: set[K] = set()
    pending = list(children.get(key, []))
    while pending:
        k = pending.pop()
        if k not in result and k != key:
            result.add(k)
            pending.extend(children.get(k, []))
    return result


def can_move(parents: Mapping[K, K | None], key: K, new_parent: K | None) -> bool:
    """¿Se puede meter la carpeta `key` en `new_parent`? (no dentro de sí misma
    ni de una de sus subcarpetas)."""
    if new_parent is None:
        return True
    if new_parent == key or new_parent not in parents:
        return False
    return new_parent not in descendants(parents, key)


def walk(
    parents: Mapping[K, K | None],
    sort_key: Callable[[K], object] | None = None,
) -> list[tuple[K, int]]:
    """Recorrido en profundidad: (id, nivel) con cada carpeta antes que sus
    subcarpetas. Los hermanos se ordenan con `sort_key` (o en el orden dado).
    """
    children: dict[K | None, list[K]] = {}
    for k, p in parents.items():
        children.setdefault(p, []).append(k)
    if sort_key is not None:
        for kids in children.values():
            kids.sort(key=sort_key)
    result: list[tuple[K, int]] = []
    seen: set[K] = set()

    def visit(parent: K | None, depth: int) -> None:
        for k in children.get(parent, []):
            if k in seen:
                continue
            seen.add(k)
            result.append((k, depth))
            visit(k, depth + 1)

    visit(None, 0)
    return result


def path_name(
    parents: Mapping[K, K | None],
    names: Mapping[K, str],
    key: K,
    separator: str = PATH_SEPARATOR,
) -> str:
    """Nombre con sus carpetas padre: «Bici / Carretera / 2026»."""
    chain = [key, *ancestors(parents, key)]
    return separator.join(names.get(k, "?") for k in reversed(chain))


def parents_of(items: Iterable, key_attr: str = "id", parent_attr: str = "parent") -> dict:
    """Atajo: diccionario id → padre a partir de objetos con esos atributos."""
    return {getattr(i, key_attr): getattr(i, parent_attr) for i in items}
