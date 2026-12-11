"""Keep credentials and full account numbers out of process logs."""

import logging
import re
from collections.abc import Iterable
from threading import Lock

_REDACTED = "[redacted]"
_STELLAR_SEED = re.compile(r"S[A-Z2-7]{55}")
_BEARER = re.compile(r"(\bBearer[ \t]+)[A-Za-z0-9._~+/=-]+", re.IGNORECASE)
_ACCOUNT = re.compile(r"[0-9]{8,}")


class SensitiveDataFilter(logging.Filter):
    def __init__(self) -> None:
        super().__init__()
        self._secrets: set[str] = set()
        self._pattern: re.Pattern[str] | None = None

    def add_secrets(self, secrets: Iterable[str]) -> None:
        new_secrets = {secret for secret in secrets if secret} - self._secrets
        if new_secrets:
            self._secrets.update(new_secrets)
            self._pattern = re.compile(
                "|".join(
                    re.escape(secret) for secret in sorted(self._secrets, key=len, reverse=True)
                )
            )

    def _redact(self, value: str) -> str:
        if self._pattern is not None:
            value = self._pattern.sub(_REDACTED, value)
        value = _BEARER.sub(r"\1" + _REDACTED, value)
        value = _STELLAR_SEED.sub(_REDACTED, value)
        return _ACCOUNT.sub(lambda match: "*" * (len(match[0]) - 4) + match[0][-4:], value)

    def filter(self, record: logging.LogRecord) -> bool:
        if record.name == "uvicorn.access" and isinstance(record.args, tuple):
            # Uvicorn's access formatter unpacks the five positional arguments.
            record.args = tuple(
                self._redact(arg) if isinstance(arg, str) else arg for arg in record.args
            )
        else:
            original = record.getMessage()
            message = self._redact(original)
            if message != original:
                record.msg, record.args = message, ()
        if record.exc_info:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_info = None
        if record.exc_text:
            record.exc_text = self._redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self._redact(record.stack_info)
        return True


_FILTER = SensitiveDataFilter()
_INSTALL_LOCK = Lock()


def install_log_redaction(secrets: Iterable[str]) -> None:
    root = logging.getLogger()
    with _INSTALL_LOCK:
        _FILTER.add_secrets(secrets)
        root.addFilter(_FILTER)
        factory = logging.getLogRecordFactory()
        if getattr(factory, "_countersign_redaction", False):
            return

        # Root logger filters don't apply to records propagated by child loggers.
        def redacted_record(*args, **kwargs):
            record = factory(*args, **kwargs)
            if record.name != root.name:
                _FILTER.filter(record)
            return record

        redacted_record._countersign_redaction = True
        logging.setLogRecordFactory(redacted_record)
