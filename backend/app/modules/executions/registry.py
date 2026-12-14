import re
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

_RFC1123_LABEL = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$")
_CONTAINER_NAME = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
_IMAGE_NAME = re.compile(r"^[a-z0-9]+([._/-][a-z0-9]+)*(:[a-zA-Z0-9_.-]{1,128})?$")
_IMAGE_TAG = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
_FORBIDDEN_SHELL_CHARS = re.compile(r"[;&|`$><\\\n\r]")


def _check_safe_text(value: str, pattern: re.Pattern[str], field_name: str) -> str:
    cleaned = value.strip()
    if _FORBIDDEN_SHELL_CHARS.search(cleaned):
        raise ValueError(f"{field_name} contains forbidden shell characters")
    if not pattern.match(cleaned):
        raise ValueError(f"{field_name} does not match allowed identifier format")
    return cleaned


class RolloutRestartParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)

    @field_validator("namespace")
    @classmethod
    def validate_ns(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "namespace")

    @field_validator("deployment")
    @classmethod
    def validate_dep(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "deployment")


class ScaleDeploymentParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    replicas: int = Field(ge=0, le=50)

    @field_validator("namespace")
    @classmethod
    def validate_ns(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "namespace")

    @field_validator("deployment")
    @classmethod
    def validate_dep(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "deployment")


class RollbackDeploymentParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    revision: int | None = Field(default=None, ge=1, le=10000)

    @field_validator("namespace")
    @classmethod
    def validate_ns(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "namespace")

    @field_validator("deployment")
    @classmethod
    def validate_dep(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "deployment")


class DeployVersionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    namespace: str = Field(min_length=1, max_length=63)
    deployment: str = Field(min_length=1, max_length=63)
    image: str = Field(min_length=1, max_length=255)
    tag: str = Field(min_length=1, max_length=128)

    @field_validator("namespace")
    @classmethod
    def validate_ns(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "namespace")

    @field_validator("deployment")
    @classmethod
    def validate_dep(cls, v: str) -> str:
        return _check_safe_text(v, _RFC1123_LABEL, "deployment")

    @field_validator("image")
    @classmethod
    def validate_image(cls, v: str) -> str:
        return _check_safe_text(v, _IMAGE_NAME, "image")

    @field_validator("tag")
    @classmethod
    def validate_tag(cls, v: str) -> str:
        return _check_safe_text(v, _IMAGE_TAG, "tag")


class RestartContainerParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    container_name: str = Field(min_length=1, max_length=128)

    @field_validator("container_name")
    @classmethod
    def validate_container(cls, v: str) -> str:
        return _check_safe_text(v, _CONTAINER_NAME, "container_name")


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    description: str
    resource_type: str
    param_model: type[BaseModel]
    required_permission: str
    risk_level: str
    expected_outcome: str
    verification_procedure: str
    timeout_seconds: int


ACTION_REGISTRY: dict[str, ActionSpec] = {
    "k8s.rollout_restart": ActionSpec(
        action_id="k8s.rollout_restart",
        description="Trigger a controlled Kubernetes Deployment rollout restart.",
        resource_type="Deployment",
        param_model=RolloutRestartParams,
        required_permission="executions.run",
        risk_level="medium",
        expected_outcome="Deployment pods roll cleanly and reach Ready status.",
        verification_procedure="Read-only check of Deployment readyReplicas == desired replicas.",
        timeout_seconds=120,
    ),
    "k8s.scale_deployment": ActionSpec(
        action_id="k8s.scale_deployment",
        description="Scale a Kubernetes Deployment within bounded replica limits (0-50).",
        resource_type="Deployment",
        param_model=ScaleDeploymentParams,
        required_permission="executions.run",
        risk_level="high",
        expected_outcome="Deployment replica count converges to the approved target.",
        verification_procedure="Read-only check of Deployment spec.replicas and readyReplicas.",
        timeout_seconds=120,
    ),
    "k8s.rollback_deployment": ActionSpec(
        action_id="k8s.rollback_deployment",
        description="Roll back a Kubernetes Deployment to the prior or specified revision.",
        resource_type="Deployment",
        param_model=RollbackDeploymentParams,
        required_permission="executions.run",
        risk_level="high",
        expected_outcome="Deployment rolls back to target revision and stabilizes.",
        verification_procedure="Read-only check of Deployment revision and Pod readiness.",
        timeout_seconds=180,
    ),
    "k8s.deploy_version": ActionSpec(
        action_id="k8s.deploy_version",
        description="Deploy an approved application image/tag update to a Kubernetes Deployment.",
        resource_type="Deployment",
        param_model=DeployVersionParams,
        required_permission="executions.run",
        risk_level="high",
        expected_outcome="Deployment rolls out the approved image/tag and reaches Ready state.",
        verification_procedure="Read-only check of Deployment image/tag and readyReplicas.",
        timeout_seconds=180,
    ),
    "docker.restart_container": ActionSpec(
        action_id="docker.restart_container",
        description="Restart a specific allowlisted Docker container.",
        resource_type="Container",
        param_model=RestartContainerParams,
        required_permission="executions.run",
        risk_level="medium",
        expected_outcome="Container restarts and passes health/running state check.",
        verification_procedure="Read-only inspection of container running state.",
        timeout_seconds=60,
    ),
}


def validate_allowlisted_action(
    action_name: str,
    parameters: dict,
    affected_resource: dict | None = None,
) -> tuple[ActionSpec, dict]:
    """Validate that action_name is allowlisted and parameters/targets conform strictly."""
    spec = ACTION_REGISTRY.get(action_name)
    if spec is None:
        raise ValueError(
            f"Action '{action_name}' is not in the allowlisted execution registry."
        )
    if not isinstance(parameters, dict):
        raise ValueError("Action parameters must be a JSON object.")
    try:
        validated = spec.param_model.model_validate(parameters)
    except ValidationError as exc:
        raise ValueError(f"Invalid parameters for '{action_name}': {exc}") from exc

    clean_params = validated.model_dump()

    if affected_resource:
        res_kind = affected_resource.get("kind")
        if res_kind and str(res_kind).lower() != spec.resource_type.lower():
            raise ValueError(
                f"Target resource kind '{res_kind}' does not match '{spec.resource_type}'."
            )
        res_ns = affected_resource.get("namespace")
        if res_ns and "namespace" in clean_params and str(res_ns) != clean_params["namespace"]:
            raise ValueError("Target namespace in parameters does not match affected_resource.")
        res_name = affected_resource.get("name")
        if (
            res_name
            and "deployment" in clean_params
            and str(res_name) != clean_params["deployment"]
        ):
            raise ValueError("Target deployment in parameters does not match affected_resource.")
        if (
            res_name
            and "container_name" in clean_params
            and str(res_name) != clean_params["container_name"]
        ):
            raise ValueError("Target container in parameters does not match affected_resource.")

    return spec, clean_params
