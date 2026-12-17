"""Detección de subidas y de su pendiente, para colorear el perfil.

Solo se marcan las subidas de al menos CLIMB_MIN_LENGTH_M metros. Dentro de
una subida se enlazan tramos de distinta pendiente, y cada tramo se colorea
según su pendiente:

    2–5 %    verde
    5–10 %   naranja
    10–17 %  rojo
    > 17 %   negro

Los tramos de menos del 2 % que hay dentro de una subida (un llano corto, un
pequeño descenso) no se colorean, pero no la cortan si son cortos.

Cálculo:
  1. El perfil se remuestrea cada SAMPLE_M metros; la altitud en cada marca
     es la media de los puntos cercanos (±SMOOTH_M), porque la del GPS tiene
     ruido y daría pendientes absurdas entre puntos muy próximos.
  2. Cada tramo de SAMPLE_M metros tiene su pendiente.
  3. Una subida es una sucesión de tramos de al menos el 2 %, que admite
     interrupciones de como mucho MAX_GAP_M metros y MAX_GAP_LOSS_M metros
     de bajada.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field

CLIMB_MIN_LENGTH_M = 300.0  # longitud mínima de una subida para colorearla
SAMPLE_M = 100.0  # longitud de cada tramo en el que se mide la pendiente
SMOOTH_M = 25.0  # radio de la media que quita el ruido de altitud del GPS
MAX_GAP_M = 100.0  # interrupción máxima (llano o bajada) dentro de una subida
MAX_GAP_LOSS_M = 5.0  # bajada máxima en esa interrupción
MIN_GRADE = 2.0  # por debajo de esta pendiente no se colorea

# (desde %, hasta %, color, etiqueta)
GRADE_BANDS: list[tuple[float, float, str, str]] = [
    (2.0, 5.0, "#2ca02c", "2–5 %"),
    (5.0, 10.0, "#ff8c00", "5–10 %"),
    (10.0, 17.0, "#d62728", "10–17 %"),
    (17.0, float("inf"), "#111111", "> 17 %"),
]


def grade_color(grade: float) -> str | None:
    """Color de una pendiente (en %), o None si no llega al 2 %."""
    for low, high, color, _ in GRADE_BANDS:
        if low <= grade < high:
            return color
    return None


@dataclass
class SlopeSection:
    """Tramo de una subida con la misma banda de pendiente (km, %)."""

    start_km: float
    end_km: float
    grade: float  # pendiente media del tramo
    color: str


@dataclass
class Climb:
    start_km: float
    end_km: float
    gain_m: float
    sections: list[SlopeSection] = field(default_factory=list)

    @property
    def length_m(self) -> float:
        return (self.end_km - self.start_km) * 1000

    @property
    def grade(self) -> float:
        return self.gain_m / self.length_m * 100 if self.length_m > 0 else 0.0


def _interp(xs: list[float], ys: list[float], x: float) -> float:
    i = bisect_left(xs, x)
    if i <= 0:
        return ys[0]
    if i >= len(xs):
        return ys[-1]
    x0, x1 = xs[i - 1], xs[i]
    if x1 == x0:
        return ys[i]
    return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - x0) / (x1 - x0)


def _resample(dist_m: list[float], ele: list[float], step: float) -> tuple[list[float], list[float]]:
    """Altitud cada `step` metros.

    Cada valor es la media de los puntos que hay a ±SMOOTH_M de la marca (o la
    interpolación si no hay ninguno): quita el ruido del GPS sin ensanchar las
    subidas.
    """
    total = dist_m[-1] - dist_m[0]
    n = int(total // step)
    xs = [dist_m[0] + k * step for k in range(n + 1)]
    if total - n * step > step / 5:  # último trozo, si no es despreciable
        xs.append(dist_m[-1])
    ys = []
    for x in xs:
        lo = bisect_left(dist_m, x - SMOOTH_M)
        hi = bisect_right(dist_m, x + SMOOTH_M)
        if hi > lo:
            ys.append(sum(ele[lo:hi]) / (hi - lo))
        else:
            ys.append(_interp(dist_m, ele, x))
    return xs, ys


def find_climbs(
    dist_km: list[float],
    ele: list[float],
    min_length_m: float = CLIMB_MIN_LENGTH_M,
) -> list[Climb]:
    """Subidas del perfil (distancias en km, altitudes en m)."""
    if len(dist_km) < 2 or len(dist_km) != len(ele):
        return []
    dist_m = [d * 1000 for d in dist_km]
    if dist_m[-1] - dist_m[0] < min_length_m:
        return []
    xs, ys = _resample(dist_m, ele, SAMPLE_M)
    if len(xs) < 2:
        return []

    # Pendiente de cada tramo entre muestras.
    segs = []  # (inicio m, fin m, subida m, pendiente %)
    for k in range(len(xs) - 1):
        length = xs[k + 1] - xs[k]
        rise = ys[k + 1] - ys[k]
        segs.append((xs[k], xs[k + 1], rise, rise / length * 100 if length > 0 else 0.0))

    # Agrupar en subidas: tramos >= 2 % con interrupciones cortas.
    runs: list[tuple[int, int]] = []  # índices [primero, último] de tramos
    k = 0
    while k < len(segs):
        if segs[k][3] < MIN_GRADE:
            k += 1
            continue
        first = last = k
        j = k + 1
        gap_len = gap_loss = 0.0
        while j < len(segs):
            s0, s1, rise, grade = segs[j]
            if grade >= MIN_GRADE:
                last = j
                gap_len = gap_loss = 0.0
            else:
                gap_len += s1 - s0
                gap_loss += max(0.0, -rise)
                if gap_len > MAX_GAP_M or gap_loss > MAX_GAP_LOSS_M:
                    break
            j += 1
        runs.append((first, last))
        k = last + 1

    climbs = []
    for first, last in runs:
        start, end = segs[first][0], segs[last][1]
        if end - start < min_length_m:
            continue
        climb = Climb(
            start_km=start / 1000,
            end_km=end / 1000,
            gain_m=sum(max(0.0, s[2]) for s in segs[first : last + 1]),
        )
        # Tramos consecutivos de la misma banda se unen en una sección.
        for s0, s1, rise, grade in segs[first : last + 1]:
            color = grade_color(grade)
            if color is None:
                continue
            prev = climb.sections[-1] if climb.sections else None
            if prev and prev.color == color and abs(prev.end_km - s0 / 1000) < 1e-9:
                length = (s1 - prev.start_km * 1000)
                prev_rise = prev.grade / 100 * (prev.end_km - prev.start_km) * 1000
                prev.end_km = s1 / 1000
                prev.grade = (prev_rise + rise) / length * 100
            else:
                climb.sections.append(SlopeSection(s0 / 1000, s1 / 1000, grade, color))
        climbs.append(climb)
    return climbs
