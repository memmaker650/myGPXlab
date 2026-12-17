"""Registro (log) de la aplicación en ficheros diarios.

Los ficheros van a ~/Library/<bundle>/<app>/Log, es decir,
~/Library/com.skullwithgasmask/myGPXlab/Log, igual que en el resto de
aplicaciones. Hay un fichero por día, log_AAAAMMDD.log, y se conservan como
máximo los 10 más recientes: los más antiguos se borran.

Además del uso normal de `logging`, se guardan en el log:
  - las excepciones no capturadas (hilo principal, otros hilos y asyncio);
  - todo lo que se escribe en la salida de errores (stderr), porque Toga
    informa ahí de los errores en los manejadores de eventos.

Variables de entorno (útiles para pruebas):
  MYGPXLAB_LOG_DIR    otra carpeta para los logs.
  MYGPXLAB_LOG_LEVEL  nivel mínimo (DEBUG, INFO, WARNING…); por defecto INFO.
"""

from __future__ import annotations

import asyncio
import atexit
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path

BUNDLE = "com.skullwithgasmask"
APP_NAME = "myGPXlab"
MAX_LOG_FILES = 10

LOG_NAME_RE = re.compile(r"^log_(\d{8})\.log$")
LOG_FORMAT = "%(asctime)s %(levelname)-8s %(name)s: %(message)s"

log = logging.getLogger(APP_NAME)

_configured = False


def default_log_dir() -> Path:
    custom = os.environ.get("MYGPXLAB_LOG_DIR")
    if custom:
        return Path(custom).expanduser()
    return Path.home() / "Library" / BUNDLE / APP_NAME / "Log"


def log_file_name(day: str) -> str:
    """Nombre del fichero de log de un día (`day` en formato AAAAMMDD)."""
    return f"log_{day}.log"


def prune_logs(directory: Path, keep: int = MAX_LOG_FILES) -> list[Path]:
    """Borra los ficheros de log más antiguos y deja solo los `keep` últimos.

    Solo toca ficheros con el nombre log_AAAAMMDD.log; la antigüedad se toma
    de la fecha del nombre. Devuelve los ficheros borrados.
    """
    logs = sorted(
        (p for p in directory.iterdir() if p.is_file() and LOG_NAME_RE.match(p.name)),
        key=lambda p: p.name,
    )
    removed = []
    for path in logs[: max(len(logs) - keep, 0)]:
        try:
            path.unlink()
            removed.append(path)
        except OSError:
            pass
    return removed


class DailyFileHandler(logging.FileHandler):
    """Escribe en log_AAAAMMDD.log y cambia de fichero al cambiar el día.

    El día se toma de la hora de cada mensaje, así que si la app sigue abierta
    pasada la medianoche, los mensajes siguientes van al fichero del día nuevo.
    Justo después de abrir cada fichero se borran los que sobran de
    MAX_LOG_FILES (contando ya el del día).
    """

    def __init__(self, directory: Path, keep: int = MAX_LOG_FILES, encoding: str = "utf-8"):
        self.directory = Path(directory)
        self.keep = keep
        self.directory.mkdir(parents=True, exist_ok=True)
        self.day = time.strftime("%Y%m%d")
        super().__init__(self.directory / log_file_name(self.day), encoding=encoding, delay=True)

    def emit(self, record: logging.LogRecord) -> None:
        day = time.strftime("%Y%m%d", time.localtime(record.created))
        if day != self.day:
            self._switch_to(day)
        super().emit(record)

    def _switch_to(self, day: str) -> None:
        if self.stream:
            self.stream.close()
            self.stream = None  # se abre al escribir (delay=True)
        self.day = day
        self.baseFilename = os.path.abspath(self.directory / log_file_name(day))

    def _open(self):
        stream = super()._open()
        prune_logs(self.directory, self.keep)
        return stream


class _StderrToLog:
    """Envuelve stderr: lo escrito sigue saliendo igual y además va al log.

    Se agrupa por líneas; cada línea es un mensaje del logger
    `myGPXlab.stderr` con nivel WARNING.
    """

    def __init__(self, stream, logger: logging.Logger):
        self._stream = stream
        self._logger = logger
        self._buffer = ""
        self._local = threading.local()

    def write(self, text: str) -> int:
        written = self._stream.write(text) if self._stream else len(text)
        if getattr(self._local, "busy", False):
            return written  # evita bucles si el propio logging escribe en stderr
        self._local.busy = True
        try:
            self._buffer += text
            *lines, self._buffer = self._buffer.split("\n")
            for line in lines:
                if line.strip():
                    self._logger.warning(line.rstrip())
        finally:
            self._local.busy = False
        return written

    def flush(self) -> None:
        if self._stream:
            self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


def setup_logging(directory: Path | None = None, level: int | str | None = None) -> Path:
    """Configura el log de la app y devuelve la carpeta de los ficheros.

    Se puede llamar varias veces: solo configura la primera.
    """
    global _configured
    directory = Path(directory) if directory else default_log_dir()
    if _configured:
        return directory

    if level is None:
        level = os.environ.get("MYGPXLAB_LOG_LEVEL", "INFO").upper()

    original_stderr = sys.stderr
    formatter = logging.Formatter(LOG_FORMAT)

    log.setLevel(level)
    log.propagate = False
    try:
        file_handler = DailyFileHandler(directory)
        file_handler.setFormatter(formatter)
        log.addHandler(file_handler)
    except OSError as exc:
        # Sin log en fichero la app debe seguir funcionando.
        print(f"No se puede escribir el log en {directory}: {exc}", file=original_stderr)

    # Los avisos y errores siguen viéndose en la terminal / Consola de macOS.
    # Se usa el stderr original para no volver a pasar por _StderrToLog.
    if original_stderr is not None:
        console = logging.StreamHandler(original_stderr)
        console.setLevel(logging.WARNING)
        console.setFormatter(formatter)
        log.addHandler(console)
        # Lo que llega a stderr ya se ve en la terminal: solo va al fichero.
        stderr_log = logging.getLogger(f"{APP_NAME}.stderr")
        stderr_log.propagate = False
        for handler in log.handlers:
            if isinstance(handler, DailyFileHandler):
                stderr_log.addHandler(handler)
        sys.stderr = _StderrToLog(original_stderr, stderr_log)

    _install_exception_hooks()
    atexit.register(shutdown_logging)
    _configured = True
    log.info("==== %s arrancado (Python %s, %s) ====", APP_NAME, sys.version.split()[0], sys.platform)
    log.info("Log en %s", directory)
    return directory


def _install_exception_hooks() -> None:
    previous_hook = sys.excepthook

    def excepthook(exc_type, exc, tb):
        if not issubclass(exc_type, KeyboardInterrupt):
            log.critical("Excepción no capturada", exc_info=(exc_type, exc, tb))
        previous_hook(exc_type, exc, tb)

    sys.excepthook = excepthook

    previous_thread_hook = threading.excepthook

    def thread_hook(args):
        log.critical(
            "Excepción no capturada en el hilo %s",
            args.thread.name if args.thread else "?",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
        previous_thread_hook(args)

    threading.excepthook = thread_hook


def install_asyncio_handler(loop: asyncio.AbstractEventLoop) -> None:
    """Registra en el log los errores de tareas asyncio que nadie recoge."""
    previous = loop.get_exception_handler()

    def handler(loop, context):
        exc = context.get("exception")
        log.error(
            "Error en asyncio: %s",
            context.get("message", ""),
            exc_info=(type(exc), exc, exc.__traceback__) if exc else None,
        )
        if previous:
            previous(loop, context)
        else:
            loop.default_exception_handler(context)

    loop.set_exception_handler(handler)


def shutdown_logging() -> None:
    log.info("==== %s cerrado ====", APP_NAME)
    for handler in list(log.handlers):
        handler.flush()
