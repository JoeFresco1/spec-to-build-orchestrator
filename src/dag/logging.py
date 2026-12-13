"""Run-scoped logging with basic secret redaction."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

_SECRET_ENV_MARKERS = ("TOKEN", "SECRET", "PASSWORD", "API_KEY", "APIKEY")


def _redact(text: str) -> str:
    for key, value in os.environ.items():
        if len(value) < 8:
            continue
        if any(marker in key.upper() for marker in _SECRET_ENV_MARKERS):
            text = text.replace(value, "[REDACTED]")
    text = re.sub(r"(?i)(bearer\s+)[A-Za-z0-9._\-]+", r"\1[REDACTED]", text)
    return text


class RedactingFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return _redact(super().format(record))


def configure_logging(run_dir: Path | None, level: str = "info") -> logging.Logger:
    logger = logging.getLogger("dag")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.handlers.clear()
    logger.propagate = False
    formatter = RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    stream = logging.StreamHandler()
    stream.setFormatter(formatter)
    logger.addHandler(stream)
    if run_dir is not None:
        logs = run_dir / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        handler = logging.FileHandler(logs / "dag.log", encoding="utf-8")
        handler.setFormatter(formatter)
        logger.addHandler(handler)
    return logger
