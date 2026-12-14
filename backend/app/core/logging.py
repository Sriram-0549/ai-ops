import logging
import re

SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|passwd|secret|token|api_key|authorization|kubeconfig)",
    re.IGNORECASE,
)


class SecretScrubbingFilter(logging.Filter):
    """Redacts obvious credential patterns from log messages."""

    BEARER_PATTERN = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
    KV_PATTERN = re.compile(
        r"((?:password|secret|token|api_key)\s*[=:]\s*)([^\s,;]+)",
        re.IGNORECASE,
    )

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            msg = self.BEARER_PATTERN.sub(r"\1[REDACTED]", record.msg)
            msg = self.KV_PATTERN.sub(r"\1[REDACTED]", msg)
            record.msg = msg
        return True


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    scrub_filter = SecretScrubbingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(scrub_filter)
