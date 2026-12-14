from typing import Any, Protocol

from security.redaction import sanitize_error


class KubernetesClientError(Exception):
    """Base error for Kubernetes API interactions."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class KubernetesUnavailableError(KubernetesClientError):
    def __init__(self, message: str) -> None:
        super().__init__("KUBERNETES_UNAVAILABLE", message)


class KubernetesAuthError(KubernetesClientError):
    def __init__(self, message: str) -> None:
        super().__init__("KUBERNETES_UNAUTHORIZED", message)


class KubernetesNotFoundError(KubernetesClientError):
    def __init__(self, message: str) -> None:
        super().__init__("KUBERNETES_NOT_FOUND", message)


class KubernetesTimeoutError(KubernetesClientError):
    def __init__(self, message: str) -> None:
        super().__init__("KUBERNETES_TIMEOUT", message)


class ReadOnlyKubernetesClient(Protocol):
    """Protocol for read-only Kubernetes API operations (enables clean mocking)."""

    def get_api_server(self) -> str | None: ...
    def get_version(self) -> Any: ...
    def list_nodes(self) -> Any: ...
    def read_namespace(self, namespace: str) -> Any: ...
    def list_namespaced_pods(self, namespace: str) -> Any: ...
    def list_namespaced_deployments(self, namespace: str) -> Any: ...
    def list_namespaced_services(self, namespace: str) -> Any: ...
    def list_namespaced_events(self, namespace: str) -> Any: ...


class KubernetesClientWrapper:
    """Official Kubernetes Python SDK wrapper restricted strictly to read-only calls."""

    def __init__(
        self,
        *,
        kubeconfig_path: str | None = None,
        kube_context: str | None = None,
        in_cluster: bool = False,
        timeout_seconds: int = 10,
    ) -> None:
        self._timeout = timeout_seconds
        try:
            from kubernetes import client as k8s_client
            from kubernetes import config as k8s_config
            from kubernetes.client.exceptions import ApiException
        except ImportError as exc:
            raise KubernetesUnavailableError(
                "Kubernetes Python client library is not installed."
            ) from exc

        self._api_exception_cls = ApiException
        try:
            if in_cluster:
                k8s_config.load_incluster_config()
            else:
                k8s_config.load_kube_config(
                    config_file=kubeconfig_path,
                    context=kube_context,
                )
        except Exception as exc:
            raise KubernetesUnavailableError(
                f"Kubernetes configuration unavailable: {sanitize_error(exc)}"
            ) from exc

        self._core = k8s_client.CoreV1Api()
        self._apps = k8s_client.AppsV1Api()
        self._version = k8s_client.VersionApi()

    def _call(self, fn, *args, **kwargs) -> Any:
        try:
            return fn(*args, _request_timeout=self._timeout, **kwargs)
        except self._api_exception_cls as exc:
            if exc.status in (401, 403):
                raise KubernetesAuthError(
                    f"Kubernetes API authorization failed (HTTP {exc.status})."
                ) from exc
            if exc.status == 404:
                raise KubernetesNotFoundError(
                    "Requested Kubernetes resource was not found."
                ) from exc
            raise KubernetesClientError(
                f"KUBERNETES_API_{exc.status or 'ERROR'}",
                sanitize_error(exc),
            ) from exc
        except TimeoutError as exc:
            raise KubernetesTimeoutError("Kubernetes API request timed out.") from exc
        except Exception as exc:
            msg = sanitize_error(exc)
            if "timed out" in msg.lower() or "timeout" in msg.lower():
                raise KubernetesTimeoutError(f"Kubernetes API request timed out: {msg}") from exc
            raise KubernetesClientError("KUBERNETES_CONNECTION_ERROR", msg) from exc

    def get_api_server(self) -> str | None:
        try:
            return getattr(self._core.api_client.configuration, "host", None)
        except Exception:
            return None

    def get_version(self) -> Any:
        return self._call(self._version.get_code)

    def list_nodes(self) -> Any:
        return self._call(self._core.list_node)

    def read_namespace(self, namespace: str) -> Any:
        return self._call(self._core.read_namespace, name=namespace)

    def list_namespaced_pods(self, namespace: str) -> Any:
        return self._call(self._core.list_namespaced_pod, namespace=namespace)

    def list_namespaced_deployments(self, namespace: str) -> Any:
        return self._call(self._apps.list_namespaced_deployment, namespace=namespace)

    def list_namespaced_services(self, namespace: str) -> Any:
        return self._call(self._core.list_namespaced_service, namespace=namespace)

    def list_namespaced_events(self, namespace: str) -> Any:
        return self._call(self._core.list_namespaced_event, namespace=namespace)
