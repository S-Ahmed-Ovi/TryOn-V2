"""Logging: plain text for development, one JSON object per line for production (TRYON_LOG_FORMAT=json), with the request ID
of the HTTP request being served. Secrets never reach the log: values that look like keys or tokens are masked."""
from __future__ import annotations

import json
import logging
import re
import sys
from contextvars import ContextVar
from datetime import datetime, timezone

request_id_var: ContextVar[str] = ContextVar("request_id", default="")
_SECRETS = re.compile(r"(sk_(?:test|live)_[A-Za-z0-9]{6})[A-Za-z0-9]+|(Bearer\s+)[A-Za-z0-9._-]{12,}")


def mask(text: str) -> str:
    return _SECRETS.sub(lambda m: (m.group(1) + "…") if m.group(1) else (m.group(2) + "…"), text)


class _RequestId(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", ""):
            record.request_id = request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
               "level": record.levelname.lower(), "logger": record.name, "message": mask(record.getMessage())}
        if getattr(record, "request_id", ""):
            out["request_id"] = record.request_id
        if getattr(record, "status", None) is not None:
            out["status"] = record.status
        if record.exc_info:
            out["error"] = mask(self.formatException(record.exc_info))
        return json.dumps(out, ensure_ascii=False)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        record.msg, record.args = mask(record.getMessage()), ()
        return super().format(record)


_configured = False


def configure_logging(fmt: str = "text", level: int = logging.INFO) -> None:
    global _configured
    if _configured:
        return
    _configured = True
    handler = logging.StreamHandler(sys.stdout)
    handler.addFilter(_RequestId())
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s"))
    root = logging.getLogger("tryon")
    root.setLevel(level)
    root.handlers[:] = [handler]
    root.propagate = False
