"""Application logging.

The codebase logs through ``logging.getLogger(__name__)`` everywhere, but nothing ever
installed a handler, so those messages only reached stderr at WARNING and above (and
``logger.info`` was dropped entirely). ``setup_logging`` installs a console handler — and
an optional file handler — so model calls, pipeline stages and failures are visible.

Environment:
  LOG_LEVEL  level for the console/file output (default INFO, DEBUG for everything)
  LOG_FILE   optional path to also write the log to (e.g. logs/app.log)
"""
import logging
import os
import sys
from pathlib import Path

FORMAT = "%(asctime)s %(levelname)-7s %(name)s | %(message)s"
# Tag we put on our own handlers so a second call (e.g. from tests) doesn't add them twice.
HANDLER_MARKER = "_knowledgehub_handler"
NOISY_LOGGERS = ("httpx", "httpcore", "urllib3", "docker", "chonkie", "asyncio", "multipart")

_CONFIGURED = False


def setup_logging() -> None:
    """Install handlers on the root logger. Safe to call more than once."""
    global _CONFIGURED
    if _CONFIGURED:
        return
    _CONFIGURED = True

    level = _level()
    formatter = logging.Formatter(FORMAT)
    root = logging.getLogger()
    if not any(getattr(handler, HANDLER_MARKER, False) for handler in root.handlers):
        console = logging.StreamHandler()
        console.setFormatter(formatter)
        setattr(console, HANDLER_MARKER, True)
        root.addHandler(console)

    log_file = (os.environ.get("LOG_FILE") or "").strip()
    if log_file:
        path = Path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(path, encoding="utf-8")
        file_handler.setFormatter(formatter)
        setattr(file_handler, HANDLER_MARKER, True)
        root.addHandler(file_handler)

    root.setLevel(level)
    for noisy in NOISY_LOGGERS:
        logging.getLogger(noisy).setLevel(logging.WARNING)

    logging.getLogger("app").info(
        "Logging ready at %s%s",
        logging.getLevelName(level),
        f", also writing to {log_file}" if log_file else "",
    )


def _level() -> int:
    name = (os.environ.get("LOG_LEVEL") or "").strip().upper()
    if name:
        return getattr(logging, name, logging.INFO)
    # Keep the test suite quiet unless a level is explicitly asked for. `pytest` is already
    # imported during collection, before PYTEST_CURRENT_TEST exists for the first test.
    if "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST"):
        return logging.WARNING
    return logging.INFO
