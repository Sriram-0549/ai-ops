import hashlib
import re

ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
NEXUS_TOKEN_RE = re.compile(r"nx_(?:boot|conn|rt|inv)_[A-Za-z0-9_\-]+")
BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\b")
AWS_KEY_RE = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
KV_SECRET_RE = re.compile(
    r"((?:password|passwd|secret|token|api_key|apikey|authorization|kubeconfig)\s*[=:]\s*)([^\s,;'\"]+)",
    re.IGNORECASE,
)
SENSITIVE_KEY_NAMES = {
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "kubeconfig",
    "access_token",
    "bootstrap_token",
    "refresh_token",
}


def sanitize_untrusted_text(text: str, max_length: int = 4096) -> str:
    """Strip ANSI codes, redact credentials, and bound untrusted log/event text."""
    cleaned = ANSI_ESCAPE_RE.sub("", text)
    cleaned = NEXUS_TOKEN_RE.sub("[REDACTED_NEXUS_TOKEN]", cleaned)
    cleaned = BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = AWS_KEY_RE.sub("[REDACTED_AWS_KEY]", cleaned)
    cleaned = KV_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned[:max_length]


def sanitize_attributes(attrs: dict) -> dict:
    """Recursively redact sensitive keys and string values in structured log attributes."""
    sanitized: dict = {}
    for k, v in list(attrs.items())[:50]:
        key_str = str(k)[:100]
        if key_str.lower() in SENSITIVE_KEY_NAMES:
            sanitized[key_str] = "[REDACTED]"
        elif isinstance(v, dict):
            sanitized[key_str] = sanitize_attributes(v)
        elif isinstance(v, str):
            sanitized[key_str] = sanitize_untrusted_text(v, max_length=1024)
        else:
            sanitized[key_str] = v
    return sanitized


def compute_log_fingerprint(
    *,
    timestamp_iso: str,
    source: str,
    namespace: str,
    pod_name: str | None,
    message: str,
) -> str:
    raw = f"{timestamp_iso}|{source}|{namespace}|{pod_name or ''}|{message}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def compute_event_fingerprint(
    *,
    namespace: str,
    involved_kind: str,
    involved_name: str,
    reason: str,
    last_observed_iso: str,
) -> str:
    raw = f"{namespace}|{involved_kind}|{involved_name}|{reason}|{last_observed_iso}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
