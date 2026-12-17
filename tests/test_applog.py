import logging
import time

from myGPXlab.applog import (
    MAX_LOG_FILES,
    DailyFileHandler,
    _StderrToLog,
    log_file_name,
    prune_logs,
)


def _record(msg, when):
    record = logging.LogRecord("myGPXlab.test", logging.INFO, __file__, 1, msg, None, None)
    record.created = when
    return record


def _ts(day):  # mediodía del día AAAAMMDD, hora local
    return time.mktime(time.strptime(day + " 12", "%Y%m%d %H"))


def test_file_name():
    assert log_file_name("20261217") == "log_20261217.log"


def test_one_file_per_day(tmp_path):
    handler = DailyFileHandler(tmp_path)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.emit(_record("primero", _ts("20261216")))
    handler.emit(_record("segundo", _ts("20261216")))
    handler.emit(_record("tercero", _ts("20261217")))
    handler.close()
    assert (tmp_path / "log_20261216.log").read_text() == "primero\nsegundo\n"
    assert (tmp_path / "log_20261217.log").read_text() == "tercero\n"


def test_same_day_appends(tmp_path):
    for msg in ("arranque 1", "arranque 2"):
        handler = DailyFileHandler(tmp_path)
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler.emit(_record(msg, time.time()))
        handler.close()
    today = tmp_path / log_file_name(time.strftime("%Y%m%d"))
    assert today.read_text() == "arranque 1\narranque 2\n"


def test_prune_keeps_ten_newest(tmp_path):
    days = [f"202612{d:02d}" for d in range(1, 16)]  # 15 días
    for day in days:
        (tmp_path / log_file_name(day)).write_text(day)
    (tmp_path / "otro.txt").write_text("no se toca")
    removed = prune_logs(tmp_path)
    assert sorted(p.name for p in removed) == [log_file_name(d) for d in days[:5]]
    left = sorted(p.name for p in tmp_path.glob("log_*.log"))
    assert left == [log_file_name(d) for d in days[5:]]
    assert len(left) == MAX_LOG_FILES
    assert (tmp_path / "otro.txt").exists()


def test_new_day_prunes_old_files(tmp_path):
    for d in range(1, 11):  # ya hay 10 ficheros
        (tmp_path / log_file_name(f"202611{d:02d}")).write_text("x")
    handler = DailyFileHandler(tmp_path)
    handler.setFormatter(logging.Formatter("%(message)s"))
    handler.emit(_record("hoy", _ts("20261217")))
    handler.close()
    names = sorted(p.name for p in tmp_path.glob("log_*.log"))
    assert len(names) == MAX_LOG_FILES
    assert "log_20261101.log" not in names
    assert names[-1] == "log_20261217.log"


def test_stderr_lines_go_to_log(tmp_path):
    import io

    logger = logging.getLogger("myGPXlab.test.stderr")
    logger.propagate = False
    handler = DailyFileHandler(tmp_path)
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    out = io.StringIO()
    tee = _StderrToLog(out, logger)
    tee.write("Error in handler: boom\nTraceback (most")
    tee.write(" recent call last):\n")
    handler.close()
    logger.removeHandler(handler)
    assert out.getvalue() == "Error in handler: boom\nTraceback (most recent call last):\n"
    text = (tmp_path / log_file_name(time.strftime("%Y%m%d"))).read_text()
    assert text == "Error in handler: boom\nTraceback (most recent call last):\n"
