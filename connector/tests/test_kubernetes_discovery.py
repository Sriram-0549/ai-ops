from types import SimpleNamespace

from adapters.kubernetes.client import (
    KubernetesAuthError,
    KubernetesNotFoundError,
    KubernetesTimeoutError,
    KubernetesUnavailableError,
)
from adapters.kubernetes.discovery import KubernetesDiscoveryCollector


def _ns(name: str, phase: str = "Active"):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        status=SimpleNamespace(phase=phase),
    )


def _node(name: str, ready: bool = True):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name),
        status=SimpleNamespace(
            conditions=[SimpleNamespace(type="Ready", status="True" if ready else "False")],
            node_info=SimpleNamespace(kubelet_version="v1.31.1", os_image="Ubuntu 24.04"),
            capacity={"cpu": "4", "memory": "16Gi"},
        ),
    )


def _pod(name: str, ns: str, ready: bool = True, restarts: int = 1):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=ns),
        spec=SimpleNamespace(
            node_name="node-1",
            containers=[
                SimpleNamespace(
                    name="api",
                    image="nexus/api:1.0.0",
                    resources=SimpleNamespace(
                        requests={"cpu": "100m", "memory": "128Mi"},
                        limits={"cpu": "500m", "memory": "512Mi"},
                    ),
                )
            ],
        ),
        status=SimpleNamespace(
            phase="Running",
            container_statuses=[
                SimpleNamespace(name="api", ready=ready, restart_count=restarts)
            ],
        ),
    )


def _deployment(name: str, ns: str, desired: int = 2, ready: int = 2):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=ns),
        spec=SimpleNamespace(replicas=desired),
        status=SimpleNamespace(ready_replicas=ready, available_replicas=ready),
    )


def _service(name: str, ns: str):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace=ns),
        spec=SimpleNamespace(
            type="ClusterIP",
            cluster_ip="10.96.0.10",
            ports=[SimpleNamespace(port=80, protocol="TCP")],
        ),
    )


class MockK8sClient:
    def __init__(self) -> None:
        self.queried_namespaces: list[str] = []

    def get_api_server(self) -> str:
        return "https://127.0.0.1:6443"

    def get_version(self):
        return SimpleNamespace(git_version="v1.31.1", platform="linux/amd64")

    def list_nodes(self):
        return SimpleNamespace(items=[_node("node-1", ready=True)])

    def read_namespace(self, namespace: str):
        self.queried_namespaces.append(namespace)
        return _ns(namespace)

    def list_namespaced_pods(self, namespace: str):
        return SimpleNamespace(items=[_pod("api-0", namespace, ready=True, restarts=2)])

    def list_namespaced_deployments(self, namespace: str):
        return SimpleNamespace(items=[_deployment("api", namespace, desired=2, ready=2)])

    def list_namespaced_services(self, namespace: str):
        return SimpleNamespace(items=[_service("api-svc", namespace)])


def test_kubernetes_discovery_respects_namespace_scope() -> None:
    mock_client = MockK8sClient()
    collector = KubernetesDiscoveryCollector(
        connector_id="conn-1",
        project_id="proj-1",
        allowed_namespaces=["app-prod"],
        client_factory=lambda: mock_client,
    )
    report = collector.collect()
    assert report.discovery_status == "collected"
    assert report.last_successful_collection_at is not None
    assert report.cluster_info is not None
    assert report.cluster_info.kubernetes_version == "v1.31.1"
    assert mock_client.queried_namespaces == ["app-prod"]
    assert len(report.nodes) == 1
    assert len(report.pods) == 1
    assert report.pods[0].restart_count == 2
    assert report.pods[0].containers[0].cpu_request == "100m"
    assert report.deployments[0].ready is True
    assert report.services[0].ports == ["80/TCP"]


def test_kubernetes_unavailable_reports_unavailable_without_fake_data() -> None:
    def _unavailable():
        raise KubernetesUnavailableError("No kubeconfig found")

    collector = KubernetesDiscoveryCollector(
        connector_id="conn-1",
        project_id="proj-1",
        allowed_namespaces=["app-prod"],
        client_factory=_unavailable,
    )
    report = collector.collect()
    assert report.discovery_status == "unavailable"
    assert report.pods == []
    assert report.nodes == []

    # Empty allowed_namespaces also refuses cluster-wide scan
    empty_ns = KubernetesDiscoveryCollector(
        connector_id="conn-1",
        project_id="proj-1",
        allowed_namespaces=[],
        client_factory=MockK8sClient,
    )
    assert empty_ns.collect().discovery_status == "unavailable"


def test_kubernetes_auth_missing_and_timeout_errors() -> None:
    class FailingClient(MockK8sClient):
        def list_nodes(self):
            raise KubernetesAuthError("HTTP 403 Forbidden for nodes")

        def list_namespaced_pods(self, namespace: str):
            raise KubernetesTimeoutError("Timed out")

        def list_namespaced_deployments(self, namespace: str):
            raise KubernetesNotFoundError("Not found")

    collector = KubernetesDiscoveryCollector(
        connector_id="conn-1",
        project_id="proj-1",
        allowed_namespaces=["app-prod"],
        client_factory=FailingClient,
    )
    report = collector.collect()
    assert report.discovery_status == "partial"
    codes = {e.error_code for e in report.errors}
    assert "KUBERNETES_UNAUTHORIZED" in codes
    assert "KUBERNETES_TIMEOUT" in codes
    assert "KUBERNETES_NOT_FOUND" in codes
