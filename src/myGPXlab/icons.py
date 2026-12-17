"""Iconos de color para la lista de rutas, generados como PNG en memoria."""

from __future__ import annotations

import struct
import zlib
from functools import cache

import toga

# Paleta de colores bien diferenciados para las rutas (se asignan en orden).
PALETTE = [
    "#e6194b",  # rojo
    "#3c78d8",  # azul
    "#2ca02c",  # verde
    "#ff7f0e",  # naranja
    "#9467bd",  # violeta
    "#17becf",  # turquesa
    "#d62790",  # magenta
    "#8c564b",  # marrón
    "#bcbd22",  # oliva
    "#1a237e",  # azul marino
]


def _png(width: int, height: int, pixels: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + kind
            + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    rows = b"".join(
        b"\x00" + pixels[y * width * 4 : (y + 1) * width * 4] for y in range(height)
    )
    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)  # RGBA 8 bits
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def color_dot_png(color: str, size: int = 64, faded: bool = False) -> bytes:
    """PNG con un círculo relleno del color dado (con borde blanco y antialias)."""
    c = color.lstrip("#")
    r, g, b = int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    alpha_scale = 0.3 if faded else 1.0
    radius = size / 2 - 2
    border = size / 14
    center = (size - 1) / 2
    px = bytearray()
    for y in range(size):
        for x in range(size):
            dist = ((x - center) ** 2 + (y - center) ** 2) ** 0.5
            coverage = max(0.0, min(1.0, radius - dist + 0.5))
            # Relleno del color de la ruta con un anillo exterior gris claro.
            pr, pg, pb = (r, g, b) if dist < radius - border else (210, 210, 210)
            px += bytes((pr, pg, pb, int(255 * coverage * alpha_scale)))
    return _png(size, size, bytes(px))


@cache
def color_icon(color: str, faded: bool = False) -> toga.Image:
    return toga.Image(src=color_dot_png(color, faded=faded))
