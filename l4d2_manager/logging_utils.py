"""Rotating file logging under ``<data-dir>/logs/manager.log``."""
from __future__ import annotations

import logging
import os
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .constants import LOG_BACKUP_COUNT, LOG_MAX_BYTES

LOGGER_NAME = "l4d2_manager"


class _CloseOnEmitRotatingFileHandler(RotatingFileHandler):
    """Rotating handler that closes its stream after each record.

    Keeps the log file unlocked on Windows so temp data directories can be
    removed cleanly, while preserving standard rotation semantics.
    """

    def emit(self, record: logging.LogRecord) -> None:
        try:
            super().emit(record)
        finally:
            self.acquire()
            try:
                stream = self.stream
                self.stream = None
                if stream is not None:
                    try:
                        stream.flush()
                    except OSError:
                        pass
                    stream.close()
            finally:
                self.release()


_lock = threading.Lock()
_configured_path: Path | None = None
_handler: _CloseOnEmitRotatingFileHandler | None = None


def configure_logging(data_dir: str | os.PathLike[str], *, level: int = logging.INFO) -> logging.Logger:
    """Attach one rotating file handler for the active data directory."""
    global _configured_path, _handler
    log_dir = Path(data_dir) / "logs"
    log_path = (log_dir / "manager.log").resolve()
    logger = logging.getLogger(LOGGER_NAME)
    with _lock:
        if _configured_path == log_path and _handler is not None:
            return logger
        log_dir.mkdir(parents=True, exist_ok=True)
        old_handler = _handler
        handler = _CloseOnEmitRotatingFileHandler(
            log_path,
            maxBytes=LOG_MAX_BYTES,
            backupCount=LOG_BACKUP_COUNT,
            encoding="utf-8",
            delay=True,
        )
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
        )
        logger.setLevel(level)
        logger.propagate = False
        if old_handler is not None:
            logger.removeHandler(old_handler)
            try:
                old_handler.close()
            except Exception:
                pass
        logger.addHandler(handler)
        _handler = handler
        _configured_path = log_path
    return logger


def get_logger(name: str | None = None) -> logging.Logger:
    """Return the package logger or a named child logger."""
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)


def shutdown_logging() -> None:
    """Close the active log handler (used on orderly shutdown/tests)."""
    global _configured_path, _handler
    with _lock:
        if _handler is not None:
            logger = logging.getLogger(LOGGER_NAME)
            logger.removeHandler(_handler)
            try:
                _handler.close()
            except Exception:
                pass
        _handler = None
        _configured_path = None
