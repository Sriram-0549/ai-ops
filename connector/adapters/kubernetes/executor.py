from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from adapters.kubernetes.client import KubernetesClientWrapper
from security.redaction import sanitize_error

ALLOWED_K8S_ACTIONS = frozenset(
    {
        "k8s.deploy_version",
        "k8s.rollback_deployment",
        "k8s.rollout_restart",
        "k8s.scale_deployment",
    }
)


@dataclass(frozen=True)
class KubernetesExecutionOutcome:
    completed: bool
    verified: bool
    output_summary: str
    error: str | None = None
    verification_summary: str = ""
    verification_details: dict[str, Any] | None = None


class KubernetesExecutor:
    """Safely executes allowlisted, human-approved Kubernetes Deployment operations."""

    def __init__(
        self,
        *,
        allowed_namespaces: list[str] | None = None,
        client_factory=None,
    ) -> None:
        self.allowed_namespaces = [ns.strip() for ns in (allowed_namespaces or []) if ns.strip()]
        self._client_factory = client_factory

    def _check_namespace(self, namespace: str, job_allowed: list[str] | None = None) -> None:
        effective = (
            [ns.strip() for ns in job_allowed if ns.strip()]
            if job_allowed
            else self.allowed_namespaces
        )
        if effective and namespace not in effective:
            raise PermissionError(
                f"Target namespace '{namespace}' is outside connector allowed_namespaces."
            )

    def execute_and_verify(
        self,
        *,
        action_name: str,
        parameters: dict[str, Any],
        job_allowed_namespaces: list[str] | None = None,
    ) -> KubernetesExecutionOutcome:
        if action_name not in ALLOWED_K8S_ACTIONS:
            return KubernetesExecutionOutcome(
                completed=False,
                verified=False,
                output_summary="",
                error=f"Action '{action_name}' is not allowlisted for Kubernetes execution.",
            )

        namespace = str(parameters.get("namespace", "")).strip()
        deployment = str(parameters.get("deployment", "")).strip()
        if not namespace or not deployment:
            return KubernetesExecutionOutcome(
                completed=False,
                verified=False,
                output_summary="",
                error="Both 'namespace' and 'deployment' are required.",
            )

        try:
            self._check_namespace(namespace, job_allowed_namespaces)
        except PermissionError as exc:
            return KubernetesExecutionOutcome(
                completed=False,
                verified=False,
                output_summary="",
                error=str(exc),
            )

        wrapper: KubernetesClientWrapper = self._client_factory()
        try:
            apps_api = wrapper.apps_v1()
            if action_name == "k8s.deploy_version":
                image = str(parameters["image"]).strip()
                tag = str(parameters["tag"]).strip()
                target_image = f"{image}:{tag}"
                current = apps_api.read_namespaced_deployment(name=deployment, namespace=namespace)
                containers = current.spec.template.spec.containers
                if not containers:
                    return KubernetesExecutionOutcome(
                        completed=False,
                        verified=False,
                        output_summary="",
                        error=f"Deployment '{namespace}/{deployment}' has no containers.",
                    )
                container_name = containers[0].name
                apps_api.patch_namespaced_deployment(
                    name=deployment,
                    namespace=namespace,
                    body={
                        "spec": {
                            "template": {
                                "spec": {
                                    "containers": [{"name": container_name, "image": target_image}]
                                }
                            }
                        }
                    },
                )
                output_summary = (
                    f"[k8s-connector] Patched '{namespace}/{deployment}' container "
                    f"'{container_name}' to '{target_image}'."
                )
            elif action_name == "k8s.scale_deployment":
                replicas = int(parameters["replicas"])
                if replicas < 0 or replicas > 50:
                    raise ValueError("replicas must be between 0 and 50")
                apps_api.patch_namespaced_deployment_scale(
                    name=deployment,
                    namespace=namespace,
                    body={"spec": {"replicas": replicas}},
                )
                output_summary = (
                    f"[k8s-connector] Scaled '{namespace}/{deployment}' to {replicas} replicas."
                )
            elif action_name == "k8s.rollout_restart":
                restarted_at = datetime.now(timezone.utc).isoformat()
                apps_api.patch_namespaced_deployment(
                    name=deployment,
                    namespace=namespace,
                    body={
                        "spec": {
                            "template": {
                                "metadata": {
                                    "annotations": {
                                        "kubectl.kubernetes.io/restartedAt": restarted_at
                                    }
                                }
                            }
                        }
                    },
                )
                output_summary = (
                    f"[k8s-connector] Triggered rollout restart for '{namespace}/{deployment}'."
                )
            else:  # k8s.rollback_deployment
                target_rev = parameters.get("revision")
                current = apps_api.read_namespaced_deployment(name=deployment, namespace=namespace)
                current_rev = int(
                    (current.metadata.annotations or {}).get("deployment.kubernetes.io/revision")
                    or 0
                )
                rs_list = apps_api.list_namespaced_replica_set(namespace=namespace).items
                owned = [
                    rs
                    for rs in rs_list
                    if any(
                        ref.kind == "Deployment" and ref.name == deployment
                        for ref in (rs.metadata.owner_references or [])
                    )
                ]
                candidates: list[tuple[int, Any]] = []
                for rs in owned:
                    rev_str = (rs.metadata.annotations or {}).get(
                        "deployment.kubernetes.io/revision"
                    )
                    if rev_str and str(rev_str).isdigit():
                        candidates.append((int(rev_str), rs))
                candidates.sort(key=lambda item: item[0], reverse=True)

                chosen = None
                if target_rev is not None:
                    for rev_num, rs in candidates:
                        if rev_num == int(target_rev):
                            chosen = (rev_num, rs)
                            break
                else:
                    for rev_num, rs in candidates:
                        if current_rev == 0 or rev_num < current_rev:
                            chosen = (rev_num, rs)
                            break

                if chosen is None:
                    return KubernetesExecutionOutcome(
                        completed=False,
                        verified=False,
                        output_summary="",
                        error=(
                            f"No matching prior ReplicaSet revision found for "
                            f"'{namespace}/{deployment}'."
                        ),
                    )

                rev_num, rs = chosen
                apps_api.patch_namespaced_deployment(
                    name=deployment,
                    namespace=namespace,
                    body={"spec": {"template": rs.spec.template}},
                )
                output_summary = (
                    f"[k8s-connector] Rolled back '{namespace}/{deployment}' to revision {rev_num}."
                )

            # Read-only Kubernetes rollout verification
            updated = apps_api.read_namespaced_deployment(name=deployment, namespace=namespace)
            desired = int(updated.spec.replicas or 0)
            ready = int(updated.status.ready_replicas or 0)
            obs_gen = int(updated.status.observed_generation or 0)
            gen = int(updated.metadata.generation or 0)

            verified = obs_gen >= gen and ready == desired
            if action_name == "k8s.deploy_version":
                expected_img = f"{parameters['image']}:{parameters['tag']}"
                actual_imgs = [c.image for c in (updated.spec.template.spec.containers or [])]
                verified = verified and expected_img in actual_imgs
            elif action_name == "k8s.scale_deployment":
                verified = verified and desired == int(parameters["replicas"])

            ver_summary = (
                f"Kubernetes confirmed '{namespace}/{deployment}': "
                f"ready={ready}/{desired}, observedGeneration={obs_gen}/{gen}."
            )
            return KubernetesExecutionOutcome(
                completed=True,
                verified=verified,
                output_summary=output_summary,
                verification_summary=ver_summary,
                verification_details={
                    "namespace": namespace,
                    "deployment": deployment,
                    "desired_replicas": desired,
                    "ready_replicas": ready,
                    "observed_generation": obs_gen,
                    "generation": gen,
                },
            )
        except Exception as exc:
            return KubernetesExecutionOutcome(
                completed=False,
                verified=False,
                output_summary="",
                error=f"Kubernetes execution failed: {sanitize_error(exc)}",
            )
