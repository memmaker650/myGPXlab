"""Ventanas de diálogo propias.

Toga solo trae diálogos de Aceptar o Sí/No. Para elegir entre varias opciones
(Añadir / Reemplazar / Cancelar), mostrar una tabla de cambios o un resumen
con botón "Cerrar" se usa una ventana pequeña y se espera (await) al botón
que pulse el usuario.

En iPhone no hay ventanas secundarias, así que se recurre a los diálogos
estándar de Toga.
"""

from __future__ import annotations

import asyncio
import gc
from collections.abc import Sequence

import toga
from toga.style import Pack

IS_MOBILE = toga.platform.current_platform in {"iOS", "android"}

# Ventanas ya cerradas que se retienen un momento. Si no, el recolector de
# basura de Python podría liberarlas desde un hilo secundario (p. ej. mientras
# se lee una colección con asyncio.to_thread) y macOS cierra la app cuando se
# toca la interfaz fuera del hilo principal.
_closed_windows: list[toga.Window] = []


def _retain_until_safe(window: toga.Window) -> None:
    if window in _closed_windows:
        return
    _closed_windows.append(window)

    def release():
        if window in _closed_windows:
            _closed_windows.remove(window)
        gc.collect()  # se libera aquí, en el hilo principal

    asyncio.get_running_loop().call_later(1.0, release)


async def ask(
    app: toga.App,
    title: str,
    message: str,
    buttons: Sequence[tuple[str, object]],
    cancel_value: object = None,
    rows: Sequence[tuple[str, str]] | None = None,
    headings: Sequence[str] = ("Elemento", "Cambio"),
    size: tuple[int, int] | None = None,
) -> object:
    """Muestra un mensaje con botones y devuelve el valor del botón pulsado.

    `buttons` es una lista de (texto, valor); el último es el botón principal.
    Cerrar la ventana equivale a `cancel_value`. Si se pasan `rows`, se
    muestran en una tabla bajo el mensaje.
    """
    if IS_MOBILE:
        return await _ask_mobile(app, title, message, buttons, cancel_value, rows)

    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()

    def finish(value):
        if not future.done():
            future.set_result(value)
        _retain_until_safe(window)
        window.close()

    def on_close(widget, **kwargs):
        if not future.done():
            future.set_result(cancel_value)
        _retain_until_safe(window)
        return True

    children: list[toga.Widget] = [
        toga.Label(message, style=Pack(margin_bottom=10)),
    ]
    if rows:
        children.append(
            toga.Table(
                columns=list(headings),
                data=[tuple(r) for r in rows],
                style=Pack(flex=1, margin_bottom=10),
            )
        )
    else:
        children.append(toga.Box(style=Pack(flex=1)))

    button_row = toga.Box(style=Pack(direction="row"))
    button_row.add(toga.Box(style=Pack(flex=1)))
    def handler_for(value):
        def handler(widget, *args, **kwargs):
            finish(value)

        return handler

    for text, value in buttons:
        button_row.add(
            toga.Button(
                text,
                on_press=handler_for(value),
                style=Pack(margin_left=8, width=max(110, 9 * len(text))),
            )
        )
    children.append(button_row)

    if size is None:
        size = (620, 440) if rows else (460, 200)
    window = toga.Window(
        title=title,
        size=size,
        minimizable=False,
        resizable=bool(rows),
        on_close=on_close,
        content=toga.Box(style=Pack(direction="column", margin=16), children=children),
    )
    window.show()
    return await future


async def _ask_mobile(app, title, message, buttons, cancel_value, rows):
    if rows:
        lines = [f"• {a}: {b}" for a, b in rows[:25]]
        if len(rows) > 25:
            lines.append(f"… y {len(rows) - 25} más")
        message = message + "\n\n" + "\n".join(lines)
    window = app.main_window
    options = [(t, v) for t, v in buttons if v != cancel_value]
    if not options:  # solo "Cerrar"
        await window.dialog(toga.InfoDialog(title, message))
        return cancel_value
    # Una pregunta Sí/No por cada opción, en el orden dado (la menos
    # destructiva primero); si dice que no a todas, se cancela.
    for text, value in options:
        if await window.dialog(toga.QuestionDialog(title, f"{message}\n\n¿{text}?")):
            return value
    return cancel_value
