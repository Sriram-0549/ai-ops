import ssl

import certifi


def build_ssl_context(ca_bundle: str | None = None) -> ssl.SSLContext:
    """Build a strict TLS context with certificate verification always enabled."""
    ca_file = ca_bundle or certifi.where()
    ctx = ssl.create_default_context(cafile=ca_file)
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def build_auth_headers(
    connector_id: str,
    access_token: str,
    nonce: str | None = None,
) -> dict[str, str]:
    """Construct authenticated connector wire headers."""
    headers = {
        "Authorization": f"Bearer {access_token}",
        "X-Connector-Id": connector_id,
    }
    if nonce:
        headers["X-Nonce"] = nonce
    return headers
