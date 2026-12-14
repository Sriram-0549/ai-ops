import re
import secrets

RFC1123_LABEL_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?$")


def validate_rfc1123_label(value: str) -> str:
    cleaned = value.strip().lower()
    if not cleaned or len(cleaned) > 63 or not RFC1123_LABEL_RE.match(cleaned):
        raise ValueError(f"Invalid RFC 1123 DNS label: '{value}'")
    return cleaned


def validate_allowed_namespaces(namespaces: list[str]) -> list[str]:
    result: list[str] = []
    for raw in namespaces:
        if not raw.strip():
            continue
        ns = validate_rfc1123_label(raw)
        if ns not in result:
            result.append(ns)
    return result


def is_namespace_authorized(namespace: str, allowed_namespaces: list[str]) -> bool:
    if not allowed_namespaces:
        return False
    return namespace.strip().lower() in {ns.lower() for ns in allowed_namespaces}


def generate_nonce() -> str:
    """Generate a high-entropy request nonce for replay protection."""
    return secrets.token_urlsafe(16)
