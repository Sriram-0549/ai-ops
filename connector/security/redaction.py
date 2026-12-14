import logging
import re

TOKEN_PATTERNS = [
    re.compile(r"nx_boot_[A-Za-z0-9_\-]+"),
    re.compile(r"nx_conn_[A-Za-z0-9_\-]+"),
    re.compile(r"nx_rt_[A-Za-z0-9_\-]+"),
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(
        r"((?:password|passwd|secret|token|api_key|bootstrap_token|access_token)\s*[=:]\s*)([^\s,;'\"]+)",
        re.IGNORECASE,
    ),
]


def redact_secrets(text: str) -> str:
    """Redact connector tokens, bearer credentials, and key-value secrets from text."""
    result = text
    result = TOKEN_PATTERNS[0].sub("nx_boot_[REDACTED]", result)
    result = TOKEN_PATTERNS[1].sub("nx_conn_[REDACTED]", result)
    result = TOKEN_PATTERNS[2].sub("nx_rt_[REDACTED]", result)
    result = TOKEN_PATTERNS[3].sub(r"\1[REDACTED]", result)
    result = TOKEN_PATTERNS[4].sub(r"\1[REDACTED]", result)
    return result


def sanitize_error(exc: BaseException) -> str:
    """Return a bounded, secret-redacted error summary safe for logs and telemetry."""
    msg = redact_secrets(str(exc) or exc.__class__.__name__)
    return msg[:450]


class SecretScrubbingFilter(logging.Filter):
    """Logging filter that strips secrets from all emitted log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_secrets(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    redact_secrets(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: redact_secrets(v) if isinstance(v, str) else v
                    for k, v in record.args.items()
                }
        return True
