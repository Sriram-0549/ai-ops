# NEXUS AI — Lightweight Infrastructure Connector

Standalone, outbound-only Python agent that enrolls with the NEXUS AI control plane, maintains authenticated heartbeats, and performs **read-only, namespace-scoped** Kubernetes resource discovery.

## Architecture

- `app/` — Configuration (`config.py`), HTTP/WSS client (`client.py`), heartbeat manager (`heartbeat.py`), runtime state & exponential backoff (`state.py`), and async lifecycle runner (`runner.py`).
- `adapters/kubernetes/` — Read-only Kubernetes Python client wrapper (`client.py`), structured discovery models (`resources.py`), and namespace-scoped collector (`discovery.py`).
- `security/` — Atomic `0o600` credential store (`credentials.py`), TLS 1.2+ transport & auth headers (`transport.py`), RFC 1123 & nonce helpers (`validation.py`), and secret redaction (`redaction.py`).

## Local Development Setup (No Docker or Kubernetes Required)

1. Create a virtual environment and install dependencies:
   ```powershell
   cd connector
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Configure environment variables (for local HTTP dev only, set `NEXUS_CONNECTOR_ALLOW_INSECURE_LOCAL_DEV=true`):
   ```powershell
   $env:NEXUS_CONNECTOR_API_URL="http://localhost:8000"
   $env:NEXUS_CONNECTOR_ALLOW_INSECURE_LOCAL_DEV="true"
   $env:NEXUS_CONNECTOR_BOOTSTRAP_TOKEN="nx_boot_<paste-one-time-token>"
   $env:NEXUS_CONNECTOR_ALLOWED_NAMESPACES="app-dev"
   ```
3. Run the connector:
   ```powershell
   python -m app.main
   ```
   Press `Ctrl+C` for graceful shutdown. If no kubeconfig or cluster is available locally, the connector safely reports `discovery_status="unavailable"` without fabricating resources.

## Running Tests

```powershell
cd connector
pytest -v
```
