from types import SimpleNamespace

from adapters.kubernetes.executor import KubernetesExecutor


class _FakeAppsV1:
    def __init__(self, *, ready_replicas: int = 2, desired_replicas: int = 2) -> None:
        self.ready_replicas = ready_replicas
        self.desired_replicas = desired_replicas
        self.image = "ghcr.io/nexus/web-api:v1.0.0"
        self.generation = 5
        self.observed_generation = 5
        self.patched_bodies: list[tuple[str, str, dict]] = []
        self.scaled_bodies: list[tuple[str, str, dict]] = []

    def read_namespaced_deployment(self, name: str, namespace: str):
        return SimpleNamespace(
            metadata=SimpleNamespace(
                name=name,
                namespace=namespace,
                generation=self.generation,
                annotations={"deployment.kubernetes.io/revision": "4"},
            ),
            spec=SimpleNamespace(
                replicas=self.desired_replicas,
                template=SimpleNamespace(
                    spec=SimpleNamespace(
                        containers=[SimpleNamespace(name="web-api", image=self.image)]
                    )
                ),
            ),
            status=SimpleNamespace(
                ready_replicas=self.ready_replicas,
                observed_generation=self.observed_generation,
            ),
        )

    def patch_namespaced_deployment(self, name: str, namespace: str, body: dict):
        self.patched_bodies.append((name, namespace, body))
        containers = body.get("spec", {}).get("template", {}).get("spec", {}).get("containers")
        if containers:
            self.image = containers[0]["image"]

    def patch_namespaced_deployment_scale(self, name: str, namespace: str, body: dict):
        self.scaled_bodies.append((name, namespace, body))
        self.desired_replicas = int(body["spec"]["replicas"])
        self.ready_replicas = self.desired_replicas

    def list_namespaced_replica_set(self, namespace: str):
        rs_prev = SimpleNamespace(
            metadata=SimpleNamespace(
                owner_references=[SimpleNamespace(kind="Deployment", name="web-api")],
                annotations={"deployment.kubernetes.io/revision": "3"},
            ),
            spec=SimpleNamespace(
                template={
                    "spec": {
                        "containers": [{"name": "web-api", "image": "ghcr.io/nexus/web-api:v0.9.0"}]
                    }
                }
            ),
        )
        return SimpleNamespace(items=[rs_prev])


class _FakeWrapper:
    def __init__(self, apps: _FakeAppsV1) -> None:
        self._apps = apps

    def apps_v1(self) -> _FakeAppsV1:
        return self._apps


def test_k8s_executor_deploy_scale_restart_rollback_and_boundaries() -> None:
    apps = _FakeAppsV1(ready_replicas=2, desired_replicas=2)
    executor = KubernetesExecutor(
        allowed_namespaces=["app-prod"],
        client_factory=lambda: _FakeWrapper(apps),
    )

    # 1. Deploy version succeeds and verifies image + readiness
    deploy_out = executor.execute_and_verify(
        action_name="k8s.deploy_version",
        parameters={
            "namespace": "app-prod",
            "deployment": "web-api",
            "image": "ghcr.io/nexus/web-api",
            "tag": "v1.2.0",
        },
    )
    assert deploy_out.completed is True
    assert deploy_out.verified is True
    assert apps.image == "ghcr.io/nexus/web-api:v1.2.0"

    # 2. Scale deployment succeeds and verifies replicas
    scale_out = executor.execute_and_verify(
        action_name="k8s.scale_deployment",
        parameters={"namespace": "app-prod", "deployment": "web-api", "replicas": 4},
    )
    assert scale_out.completed is True
    assert scale_out.verified is True
    assert apps.desired_replicas == 4

    # 3. Rollout restart patches annotation and verifies
    restart_out = executor.execute_and_verify(
        action_name="k8s.rollout_restart",
        parameters={"namespace": "app-prod", "deployment": "web-api"},
    )
    assert restart_out.completed is True
    assert restart_out.verified is True

    # 4. Rollback selects prior ReplicaSet revision 3 and verifies
    rb_out = executor.execute_and_verify(
        action_name="k8s.rollback_deployment",
        parameters={"namespace": "app-prod", "deployment": "web-api"},
    )
    assert rb_out.completed is True
    assert rb_out.verified is True
    assert "revision 3" in rb_out.output_summary

    # 5. Cross-namespace boundary rejected
    ns_err = executor.execute_and_verify(
        action_name="k8s.scale_deployment",
        parameters={"namespace": "kube-system", "deployment": "coredns", "replicas": 1},
    )
    assert ns_err.completed is False
    assert "allowed_namespaces" in (ns_err.error or "")

    # 6. Unready rollout reports verified=False (never falsely claims success)
    apps.ready_replicas = 1
    apps.desired_replicas = 4
    unready = executor.execute_and_verify(
        action_name="k8s.rollout_restart",
        parameters={"namespace": "app-prod", "deployment": "web-api"},
    )
    assert unready.completed is True
    assert unready.verified is False
