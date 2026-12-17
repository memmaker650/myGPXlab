"""Pantalla de estadísticas: una tarjeta por carpeta, más el total.

Cada tarjeta muestra el número de rutas, la distancia y el desnivel totales y
medios, la ruta más larga y la de mayor desnivel.
"""

from __future__ import annotations

import toga
from toga.style import Pack

from .gpx import format_distance
from .stats import GroupStats

CAPTION = "#8a8a8a"
VALUE_FONT_SIZE = 17
TILE_WIDTH = 150
SUBFOLDER_INDENT = 28


def format_gain(meters: float) -> str:
    """Desnivel con separador de miles: 1234.4 → «1.234 m»."""
    return f"{meters:,.0f} m".replace(",", ".")


def _tile(value: str, caption: str) -> toga.Box:
    return toga.Box(
        style=Pack(direction="column", width=TILE_WIDTH, margin_right=12),
        children=[
            toga.Label(value, style=Pack(font_size=VALUE_FONT_SIZE, font_weight="bold")),
            toga.Label(caption, style=Pack(font_size=10, color=CAPTION)),
        ],
    )


def _card(group: GroupStats) -> toga.Box:
    icon = "📁" if group.is_folder else ("Σ" if group.is_total else "🗂")
    routes = f"{group.count} ruta" + ("" if group.count == 1 else "s")
    header = toga.Label(
        f"{icon}  {group.name}   ·   {routes}",
        style=Pack(font_size=14, font_weight="bold", margin_bottom=8),
    )
    children: list[toga.Widget] = [header]
    if not group.routes:
        children.append(
            toga.Label("Esta carpeta no tiene rutas.", style=Pack(color=CAPTION, margin_bottom=4))
        )
    else:
        children.append(
            toga.Box(
                style=Pack(direction="row", margin_bottom=10),
                children=[
                    _tile(format_distance(group.distance_m), "Distancia total"),
                    _tile(f"↗ {format_gain(group.gain_m)}", "Desnivel total"),
                    _tile(format_distance(group.avg_distance_m), "Distancia media"),
                    _tile(f"↗ {format_gain(group.avg_gain_m)}", "Desnivel medio"),
                ],
            )
        )
        longest, most_gain = group.longest, group.most_gain
        children.append(
            toga.Label(
                f"🏁  Ruta más larga:  {longest.name}  —  {format_distance(longest.distance_m)}",
                style=Pack(margin_bottom=3),
            )
        )
        children.append(
            toga.Label(
                f"⛰️  Mayor desnivel:  {most_gain.name}  —  ↗ {format_gain(most_gain.gain_m)}",
                style=Pack(margin_bottom=3),
            )
        )
    # Las subcarpetas, con sangría según su nivel.
    indent = 4 + SUBFOLDER_INDENT * group.depth
    return toga.Box(style=Pack(direction="column", margin=(12, 4, 12, indent)), children=children)


class StatsView:
    """Widget con la pantalla de estadísticas."""

    def __init__(self):
        header = toga.Label(
            "📊  Estadísticas", style=Pack(font_size=18, font_weight="bold", margin_bottom=4)
        )
        self.subtitle = toga.Label("", style=Pack(font_size=11, color=CAPTION, margin_bottom=6))
        self.cards = toga.Box(style=Pack(direction="column"))
        self.widget = toga.Box(
            style=Pack(direction="column", flex=1, margin=(4, 16, 16, 16)),
            children=[
                header,
                self.subtitle,
                toga.Divider(),
                toga.ScrollContainer(content=self.cards, horizontal=False, style=Pack(flex=1)),
            ],
        )

    def update(self, groups: list[GroupStats]) -> None:
        folders = sum(1 for g in groups if g.is_folder)
        total = groups[-1] if groups else None
        n = total.count if total else 0
        self.subtitle.text = (
            f"{folders} carpeta(s) y {n} ruta(s). Cada carpeta incluye sus subcarpetas. "
            "El desnivel es lo que se sube (desnivel positivo acumulado)."
        )
        self.cards.clear()
        for i, group in enumerate(groups):
            if i:
                self.cards.add(toga.Divider())
            self.cards.add(_card(group))
