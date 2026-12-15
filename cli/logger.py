import logging
import sys
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

from core.config import AppConfig


class MemoryLogHandler(logging.Handler):
    """Thread-safe ring buffer log handler to expose live logs inside the GUI."""

    def __init__(self, capacity: int = 2000) -> None:
        super().__init__()
        self.buffer: deque[str] = deque(maxlen=capacity)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.buffer.append(msg)
        except Exception:
            self.handleError(record)

    def get_logs_text(self) -> str:
        return "\n".join(self.buffer)

    def clear(self) -> None:
        self.buffer.clear()


GLOBAL_MEMORY_HANDLER = MemoryLogHandler()
_DEBUG_ENABLED = False


def is_debug_enabled() -> bool:
    return _DEBUG_ENABLED


def set_debug_mode(enabled: bool) -> None:
    global _DEBUG_ENABLED
    _DEBUG_ENABLED = bool(enabled)
    level = logging.DEBUG if _DEBUG_ENABLED else logging.INFO
    logger = logging.getLogger("DMAN")
    logger.setLevel(level)
    for h in logger.handlers:
        h.setLevel(level)
    logger.info("Logging level switched to %s", "DEBUG" if _DEBUG_ENABLED else "INFO")


def setup_cli_logging(
    debug: bool = False,
    verbose: bool = False,
    log_file: Optional[Path] = None,
) -> logging.Logger:
    global _DEBUG_ENABLED
    _DEBUG_ENABLED = bool(debug or verbose)
    level = logging.DEBUG if _DEBUG_ENABLED else logging.INFO
    log_format = "%(asctime)s [%(levelname)-5s] %(name)s: %(message)s"
    date_format = "%H:%M:%S"

    logger = logging.getLogger("DMAN")
    logger.setLevel(level)
    logger.propagate = False

    while logger.handlers:
        h = logger.handlers.pop()
        if h is not GLOBAL_MEMORY_HANDLER:
            try:
                h.close()
            except Exception:
                pass

    formatter = logging.Formatter(log_format, datefmt=date_format)

    stdout_handler = logging.StreamHandler(sys.stdout)
    stdout_handler.setLevel(level)
    stdout_handler.setFormatter(formatter)
    logger.addHandler(stdout_handler)

    GLOBAL_MEMORY_HANDLER.setLevel(level)
    GLOBAL_MEMORY_HANDLER.setFormatter(formatter)
    logger.addHandler(GLOBAL_MEMORY_HANDLER)

    target_log = log_file or AppConfig.get_log_file()
    try:
        target_log.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(
            str(target_log),
            maxBytes=5 * 1024 * 1024,
            backupCount=3,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)-5s] %(name)s: %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
        )
        logger.addHandler(file_handler)
    except Exception:
        pass

    return logger
