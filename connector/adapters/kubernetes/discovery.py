from datetime import datetime, timezone
from typing import Any

from adapters.kubernetes.client import (
    KubernetesClientError,
    KubernetesUnavailableError,
    ReadOnlyKubernetesClient,
)
from adapters.kubernetes.resources import (
    ClusterConnectionInfo,
    CollectionError,
    ContainerResourceSpec,
    DeploymentSummary,
    K8sEventSummary,
    KubernetesDiscoveryReport,
    KubernetesEventBatch,
    NamespaceSummary,
    NodeSummary,
    PodSummary,
    ServiceSummary,
)
from security.redaction import sanitize_error


def _extract_node_ready(node: Any) -> bool:
    conditions = getattr(getattr(node, "status", None), "conditions", None) or []
    for cond in conditions:
        if getattr(cond, "type", None) == "Ready":
            return getattr(cond, "status", None) == "True"
    return False


def _extract_pod_containers(pod: Any) -> tuple[bool, int, list[ContainerResourceSpec]]:
    spec_containers = getattr(getattr(pod, "spec", None), "containers", None) or []
    statuses = getattr(getattr(pod, "status", None), "container_statuses", None) or []
    status_by_name = {getattr(cs, "name", ""): cs for cs in statuses}

    containers: list[ContainerResourceSpec] = []
    total_restarts = 0
    all_ready = bool(statuses)

    for c in spec_containers:
        c_name = getattr(c, "name", "unknown")
        cs = status_by_name.get(c_name)
        ready = bool(getattr(cs, "ready", False)) if cs else False
        restarts = int(getattr(cs, "restart_count", 0) or 0) if cs else 0
        total_restarts += restarts
        if not ready:
            all_ready = False

        resources = getattr(c, "resources", None)
        requests = (getattr(resources, "requests", None) or {}) if resources else {}
        limits = (getattr(resources, "limits", None) or {}) if resources else {}

        containers.append(
            ContainerResourceSpec(
                name=c_name,
                image=getattr(c, "image", None),
                ready=ready,
                restart_count=restarts,
                cpu_request=requests.get("cpu"),
                memory_request=requests.get("memory"),
                cpu_limit=limits.get("cpu"),
                memory_limit=limits.get("memory"),
            )
        )

    return all_ready, total_restarts, containers


class KubernetesDiscoveryCollector:
    """Read-only, namespace-scoped Kubernetes resource discovery collector."""

    def __init__(
        self,
        *,
        connector_id: str,
        project_id: str,
        allowed_namespaces: list[str],
        client_factory=None,
    ) -> None:
        self.connector_id = connector_id
        self.project_id = project_id
        self.allowed_namespaces = [ns.strip().lower() for ns in allowed_namespaces if ns.strip()]
        self._client_factory = client_factory
        self._last_successful_at: datetime | None = None

    def collect(self) -> KubernetesDiscoveryReport:
        now = datetime.now(timezone.utc)

        if not self.allowed_namespaces:
            return KubernetesDiscoveryReport(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                last_successful_collection_at=self._last_successful_at,
                discovery_status="unavailable",
                status_reason="No allowed_namespaces configured for this connector.",
            )

        try:
            client: ReadOnlyKubernetesClient = self._client_factory()
        except KubernetesUnavailableError as exc:
            return KubernetesDiscoveryReport(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                last_successful_collection_at=self._last_successful_at,
                discovery_status="unavailable",
                status_reason=sanitize_error(exc),
            )
        except Exception as exc:
            return KubernetesDiscoveryReport(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                last_successful_collection_at=self._last_successful_at,
                discovery_status="error",
                status_reason=sanitize_error(exc),
            )

        errors: list[CollectionError] = []
        namespaces: list[NamespaceSummary] = []
        nodes: list[NodeSummary] = []
        pods: list[PodSummary] = []
        deployments: list[DeploymentSummary] = []
        services: list[ServiceSummary] = []
        cluster_info: ClusterConnectionInfo | None = None

        # Cluster version info
        try:
            ver = client.get_version()
            cluster_info = ClusterConnectionInfo(
                connected=True,
                api_server=client.get_api_server(),
                kubernetes_version=getattr(ver, "git_version", None),
                platform=getattr(ver, "platform", None),
            )
        except KubernetesClientError as exc:
            errors.append(
                CollectionError(
                    resource_kind="cluster_version",
                    error_code=exc.code,
                    message=sanitize_error(exc),
                )
            )

        # Nodes (optional under namespace-scoped RBAC; forbidden is non-fatal)
        try:
            node_list = client.list_nodes()
            for node in getattr(node_list, "items", []) or []:
                meta = getattr(node, "metadata", None)
                status_obj = getattr(node, "status", None)
                node_info = getattr(status_obj, "node_info", None)
                capacity = getattr(status_obj, "capacity", None) or {}
                nodes.append(
                    NodeSummary(
                        name=getattr(meta, "name", "unknown"),
                        ready=_extract_node_ready(node),
                        kubelet_version=getattr(node_info, "kubelet_version", None),
                        os_image=getattr(node_info, "os_image", None),
                        capacity_cpu=capacity.get("cpu"),
                        capacity_memory=capacity.get("memory"),
                    )
                )
        except KubernetesClientError as exc:
            errors.append(
                CollectionError(
                    resource_kind="nodes",
                    error_code=exc.code,
                    message=sanitize_error(exc),
                )
            )

        # Authorized namespaces only
        success_ops = 1 if cluster_info is not None else 0
        for ns in self.allowed_namespaces:
            try:
                ns_obj = client.read_namespace(ns)
                ns_meta = getattr(ns_obj, "metadata", None)
                ns_status = getattr(ns_obj, "status", None)
                namespaces.append(
                    NamespaceSummary(
                        name=getattr(ns_meta, "name", ns),
                        phase=getattr(ns_status, "phase", "Active"),
                    )
                )
                success_ops += 1
            except KubernetesClientError as exc:
                errors.append(
                    CollectionError(
                        resource_kind="namespace",
                        namespace=ns,
                        error_code=exc.code,
                        message=sanitize_error(exc),
                    )
                )

            try:
                pod_list = client.list_namespaced_pods(ns)
                for pod in getattr(pod_list, "items", []) or []:
                    meta = getattr(pod, "metadata", None)
                    spec = getattr(pod, "spec", None)
                    pod_status = getattr(pod, "status", None)
                    ready, restarts, containers = _extract_pod_containers(pod)
                    pods.append(
                        PodSummary(
                            name=getattr(meta, "name", "unknown"),
                            namespace=getattr(meta, "namespace", ns),
                            phase=getattr(pod_status, "phase", "Unknown"),
                            ready=ready,
                            restart_count=restarts,
                            node_name=getattr(spec, "node_name", None),
                            containers=containers,
                        )
                    )
                success_ops += 1
            except KubernetesClientError as exc:
                errors.append(
                    CollectionError(
                        resource_kind="pods",
                        namespace=ns,
                        error_code=exc.code,
                        message=sanitize_error(exc),
                    )
                )

            try:
                dep_list = client.list_namespaced_deployments(ns)
                for dep in getattr(dep_list, "items", []) or []:
                    meta = getattr(dep, "metadata", None)
                    spec = getattr(dep, "spec", None)
                    dep_status = getattr(dep, "status", None)
                    desired = int(getattr(spec, "replicas", 0) or 0)
                    ready_rep = int(getattr(dep_status, "ready_replicas", 0) or 0)
                    avail_rep = int(getattr(dep_status, "available_replicas", 0) or 0)
                    deployments.append(
                        DeploymentSummary(
                            name=getattr(meta, "name", "unknown"),
                            namespace=getattr(meta, "namespace", ns),
                            desired_replicas=desired,
                            ready_replicas=ready_rep,
                            available_replicas=avail_rep,
                            ready=desired > 0 and ready_rep >= desired,
                        )
                    )
                success_ops += 1
            except KubernetesClientError as exc:
                errors.append(
                    CollectionError(
                        resource_kind="deployments",
                        namespace=ns,
                        error_code=exc.code,
                        message=sanitize_error(exc),
                    )
                )

            try:
                svc_list = client.list_namespaced_services(ns)
                for svc in getattr(svc_list, "items", []) or []:
                    meta = getattr(svc, "metadata", None)
                    spec = getattr(svc, "spec", None)
                    raw_ports = getattr(spec, "ports", None) or []
                    ports = [
                        f"{getattr(p, 'port', '')}/{getattr(p, 'protocol', 'TCP')}"
                        for p in raw_ports
                    ]
                    services.append(
                        ServiceSummary(
                            name=getattr(meta, "name", "unknown"),
                            namespace=getattr(meta, "namespace", ns),
                            service_type=getattr(spec, "type", "ClusterIP"),
                            cluster_ip=getattr(spec, "cluster_ip", None),
                            ports=ports,
                        )
                    )
                success_ops += 1
            except KubernetesClientError as exc:
                errors.append(
                    CollectionError(
                        resource_kind="services",
                        namespace=ns,
                        error_code=exc.code,
                        message=sanitize_error(exc),
                    )
                )

        if success_ops == 0 and errors:
            discovery_status = "error"
        elif errors:
            discovery_status = "partial"
            self._last_successful_at = now
        else:
            discovery_status = "collected"
            self._last_successful_at = now

        return KubernetesDiscoveryReport(
            connector_id=self.connector_id,
            project_id=self.project_id,
            collected_at=now,
            last_successful_collection_at=self._last_successful_at,
            discovery_status=discovery_status,
            cluster_info=cluster_info,
            namespaces=namespaces,
            nodes=nodes,
            pods=pods,
            deployments=deployments,
            services=services,
            errors=errors,
        )

    def collect_events(self) -> KubernetesEventBatch:
        """Collect read-only Kubernetes events across authorized namespaces."""
        now = datetime.now(timezone.utc)
        if not self.allowed_namespaces:
            return KubernetesEventBatch(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                discovery_status="unavailable",
                status_reason="No allowed_namespaces configured for this connector.",
            )

        try:
            client: ReadOnlyKubernetesClient = self._client_factory()
        except KubernetesUnavailableError as exc:
            return KubernetesEventBatch(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                discovery_status="unavailable",
                status_reason=sanitize_error(exc),
            )
        except Exception as exc:
            return KubernetesEventBatch(
                connector_id=self.connector_id,
                project_id=self.project_id,
                collected_at=now,
                discovery_status="error",
                status_reason=sanitize_error(exc),
            )

        events: list[K8sEventSummary] = []
        errors: list[CollectionError] = []
        success_ops = 0

        for ns in self.allowed_namespaces:
            try:
                ev_list = client.list_namespaced_events(ns)
                for ev in getattr(ev_list, "items", []) or []:
                    involved = getattr(ev, "involved_object", None)
                    src = getattr(ev, "source", None)
                    last_ts = (
                        getattr(ev, "last_timestamp", None)
                        or getattr(ev, "event_time", None)
                        or now
                    )
                    first_ts = getattr(ev, "first_timestamp", None)
                    events.append(
                        K8sEventSummary(
                            event_type=str(getattr(ev, "type", "Normal") or "Normal"),
                            reason=str(getattr(ev, "reason", "Unknown") or "Unknown"),
                            message=sanitize_error(
                                RuntimeError(str(getattr(ev, "message", "") or ""))
                            ),
                            namespace=str(
                                getattr(getattr(ev, "metadata", None), "namespace", ns) or ns
                            ),
                            involved_kind=str(getattr(involved, "kind", "") or ""),
                            involved_name=str(getattr(involved, "name", "") or ""),
                            source_component=getattr(src, "component", None) if src else None,
                            count=int(getattr(ev, "count", 1) or 1),
                            first_observed_at=first_ts,
                            last_observed_at=last_ts,
                        )
                    )
                success_ops += 1
            except KubernetesClientError as exc:
                errors.append(
                    CollectionError(
                        resource_kind="events",
                        namespace=ns,
                        error_code=exc.code,
                        message=sanitize_error(exc),
                    )
                )

        if success_ops == 0 and errors:
            status = "error"
        elif errors:
            status = "partial"
        else:
            status = "collected"

        return KubernetesEventBatch(
            connector_id=self.connector_id,
            project_id=self.project_id,
            collected_at=now,
            discovery_status=status,
            events=events[:500],
            errors=errors,
        )
