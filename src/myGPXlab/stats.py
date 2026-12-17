"""Estadísticas de las rutas agrupadas por carpeta.

Para cada carpeta: número de rutas, distancia y desnivel totales, distancia y
desnivel medios, la ruta más larga y la de mayor desnivel. Una carpeta cuenta
también las rutas de sus subcarpetas. Las rutas sueltas forman el grupo «Sin
carpeta» y al final va el total de todas las rutas (cada una una sola vez).

El desnivel es el desnivel positivo acumulado (lo que se sube).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from .foldertree import descendants, path_name, walk

NO_FOLDER_NAME = "Sin carpeta"
TOTAL_NAME = "Total"


@dataclass(frozen=True)
class RouteInfo:
    name: str
    distance_m: float
    gain_m: float


@dataclass
class GroupStats:
    name: str
    routes: list[RouteInfo] = field(default_factory=list)
    is_folder: bool = True
    is_total: bool = False
    depth: int = 0  # nivel de la carpeta (0 = en la raíz)

    @property
    def count(self) -> int:
        return len(self.routes)

    @property
    def distance_m(self) -> float:
        return sum(r.distance_m for r in self.routes)

    @property
    def gain_m(self) -> float:
        return sum(r.gain_m for r in self.routes)

    @property
    def avg_distance_m(self) -> float | None:
        return self.distance_m / self.count if self.routes else None

    @property
    def avg_gain_m(self) -> float | None:
        return self.gain_m / self.count if self.routes else None

    @property
    def longest(self) -> RouteInfo | None:
        return max(self.routes, key=lambda r: r.distance_m, default=None)

    @property
    def most_gain(self) -> RouteInfo | None:
        return max(self.routes, key=lambda r: r.gain_m, default=None)


def compute_stats(
    folders: Iterable[tuple[int, str, int | None]],
    tracks: Iterable[tuple[int | None, RouteInfo]],
) -> list[GroupStats]:
    """Estadísticas por carpeta.

    `folders` son tuplas (id, nombre, id de la carpeta padre o None) y
    `tracks` pares (id de carpeta o None, ruta). Devuelve una fila por
    carpeta, cada una seguida de sus subcarpetas y los hermanos por orden
    alfabético (también las vacías), «Sin carpeta» si hay rutas sueltas y, al
    final, el total. El nombre de cada carpeta lleva su ruta: «Bici / 2026».
    """
    folders = list(folders)
    names = {fid: name for fid, name, _ in folders}
    parents = {fid: parent for fid, _, parent in folders}
    own: dict[int, list[RouteInfo]] = {fid: [] for fid in names}
    loose = GroupStats(NO_FOLDER_NAME, is_folder=False)
    total = GroupStats(TOTAL_NAME, is_folder=False, is_total=True)
    for folder_id, route in tracks:
        own.get(folder_id, loose.routes).append(route)
        total.routes.append(route)

    result = []
    for fid, depth in walk(parents, sort_key=lambda f: names[f].lower()):
        routes = own[fid] + [r for sub in descendants(parents, fid) for r in own[sub]]
        result.append(GroupStats(path_name(parents, names, fid), routes, depth=depth))
    if loose.routes:
        result.append(loose)
    result.append(total)
    return result
