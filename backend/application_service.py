import re

from datetime import datetime, timezone
from contextlib import contextmanager

from fastapi import HTTPException
from kubernetes import client
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from kubernetes_service import (
    get_kubernetes_client,
    ensure_ecr_secret,
    NAMESPACE
)


# Kubernetes API Connection
@contextmanager
def kubernetes_apis():

    try:
        with get_kubernetes_client() as api_client:

            apps_api = client.AppsV1Api(api_client)
            core_api = client.CoreV1Api(api_client)

            yield apps_api, core_api

    except ApiException as error:

        if error.status == 404:
            raise HTTPException(
                status_code=404,
                detail="Kubernetes resource not found"
            )

        raise HTTPException(
            status_code=502,
            detail=(
                f"Kubernetes operation failed: "
                f"{error.status} {error.reason}"
            )
        )

    except HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Kubernetes cluster is unreachable"
        )


# Validate Application and Ownership
def get_managed_deployment(apps_api, app_name: str):

    if not re.fullmatch(
        r"[a-z](?:[a-z0-9-]*[a-z0-9])?",
        app_name
    ) or len(app_name) > 50:

        raise HTTPException(
            status_code=400,
            detail="Invalid application name"
        )

    deployment = apps_api.read_namespaced_deployment(
        name=app_name,
        namespace=NAMESPACE,
        _request_timeout=10
    )

    labels = deployment.metadata.labels or {}

    if (
        labels.get("managed-by") != "deployflow"
        or labels.get("app") != app_name
    ):
        raise HTTPException(
            status_code=403,
            detail="Application is not managed by DeployFlow"
        )

    return deployment


def _route_urls(ingresses):
    # Include manual routes for display only. Only expose our local host pattern.
    urls = {}
    for ingress in ingresses:
        spec = ingress.spec
        if (ingress.metadata.deletion_timestamp or not spec
                or spec.ingress_class_name != "traefik"):
            continue
        for rule in spec.rules or []:
            host = rule.host or ""
            if not rule.http or not host.endswith(".localhost"):
                continue
            name = host.removesuffix(".localhost")
            if not re.fullmatch(r"[a-z](?:[a-z0-9-]{0,48}[a-z0-9])?", name):
                continue
            for path in rule.http.paths or []:
                target = path.backend.service if path.backend else None
                if (path.path == "/" and path.path_type == "Prefix"
                        and target and target.name == f"{name}-service"
                        and target.port and target.port.number == 80):
                    urls[target.name] = f"http://{host}"
    return urls


# List Applications
def list_applications():

    with kubernetes_apis() as (apps_api, core_api):

        deployments = apps_api.list_namespaced_deployment(
            namespace=NAMESPACE,
            label_selector="managed-by=deployflow",
            _request_timeout=10
        )

        pods = core_api.list_namespaced_pod(
            namespace=NAMESPACE,
            label_selector="managed-by=deployflow",
            _request_timeout=10
        )

        services = core_api.list_namespaced_service(
            namespace=NAMESPACE,
            label_selector="managed-by=deployflow",
            _request_timeout=10
        )

        networking = client.NetworkingV1Api(core_api.api_client)
        ingresses = networking.list_namespaced_ingress(
            namespace=NAMESPACE, _request_timeout=10
        )
        routes = _route_urls(ingresses.items)
        applications = []

        for deployment in deployments.items:

            app_name = deployment.metadata.name

            desired = deployment.spec.replicas or 0
            ready = deployment.status.ready_replicas or 0
            available = deployment.status.available_replicas or 0
            updated = deployment.status.updated_replicas or 0

            container = deployment.spec.template.spec.containers[0]

            app_pods = [
                pod for pod in pods.items
                if (pod.metadata.labels or {}).get("app") == app_name
                and not pod.metadata.deletion_timestamp
            ]

            pod_details = []
            total_restarts = 0

            for pod in app_pods:

                restarts = sum(
                    item.restart_count or 0
                    for item in (pod.status.container_statuses or [])
                )

                total_restarts += restarts

                pod_ready = any(
                    condition.type == "Ready"
                    and condition.status == "True"
                    for condition in (pod.status.conditions or [])
                )

                pod_details.append({
                    "pod_name": pod.metadata.name,
                    "status": pod.status.phase,
                    "ready": pod_ready,
                    "restarts": restarts,
                    "pod_ip": pod.status.pod_ip
                })

            service = next(
                (
                    item for item in services.items
                    if item.metadata.name == f"{app_name}-service"
                ),
                None
            )

            rollout_failed = any(
                condition.type == "Progressing"
                and condition.status == "False"
                and condition.reason == "ProgressDeadlineExceeded"
                for condition in (deployment.status.conditions or [])
            )

            observed = deployment.status.observed_generation or 0

            if desired == 0 and not app_pods:
                status = "Stopped"

            elif observed < deployment.metadata.generation:
                status = "Deploying"

            elif rollout_failed:
                status = "Failed"

            elif (
                ready == desired
                and available == desired
                and updated == desired
                and (deployment.status.replicas or 0) == desired
                and desired > 0
            ):
                status = "Running"

            elif ready > 0:
                status = "Partially Available"

            else:
                status = "Deploying"

            url = routes.get(service.metadata.name) if service else None
            applications.append({
                "application_url": url,
                "health_url": f"{url}/health" if url else None,
                "docs_url": f"{url}/docs" if url else None,
                "application": app_name,
                "namespace": NAMESPACE,
                "status": status,
                "image": container.image,
                "port": (
                    container.ports[0].container_port
                    if container.ports else None
                ),
                "desired_replicas": desired,
                "ready_replicas": ready,
                "available_replicas": available,
                "total_restarts": total_restarts,
                "service_name": (
                    service.metadata.name if service else None
                ),
                "cluster_ip": (
                    service.spec.cluster_ip if service else None
                ),
                "internal_url": (
                    f"http://{service.metadata.name}."
                    f"{NAMESPACE}.svc.cluster.local"
                    if service else None
                ),
                "created_at": (
                    deployment.metadata.creation_timestamp.isoformat()
                ),
                "pods": pod_details
            })

        return {
            "total_applications": len(applications),
            "running_applications": sum(
                app["status"] == "Running"
                for app in applications
            ),
            "failed_applications": sum(
                app["status"] == "Failed"
                for app in applications
            ),
            "total_pods": sum(
                len(app["pods"])
                for app in applications
            ),
            "applications": applications
        }


# Restart Application
def restart_application(app_name: str):

    with kubernetes_apis() as (apps_api, core_api):

        deployment = get_managed_deployment(
            apps_api,
            app_name
        )

        if not deployment.spec.replicas:
            raise HTTPException(
                status_code=409,
                detail="Scale the stopped application above zero first"
            )

        ensure_ecr_secret()

        restart_time = datetime.now(timezone.utc).isoformat()

        body = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {
                            "kubectl.kubernetes.io/restartedAt":
                                restart_time
                        }
                    }
                }
            }
        }

        apps_api.patch_namespaced_deployment(
            name=app_name,
            namespace=NAMESPACE,
            body=body,
            _request_timeout=15
        )

        return {
            "application": app_name,
            "status": "restart_initiated",
            "restarted_at": restart_time,
            "message": "Rolling restart initiated"
        }


# Scale Application
def scale_application(app_name: str, replicas: int):

    if not 0 <= replicas <= 5:
        raise HTTPException(
            status_code=400,
            detail="Replicas must be between 0 and 5"
        )

    with kubernetes_apis() as (apps_api, core_api):

        deployment = get_managed_deployment(
            apps_api,
            app_name
        )

        previous_replicas = deployment.spec.replicas or 0

        if replicas > previous_replicas:
            ensure_ecr_secret()

        body = {
            "spec": {
                "replicas": replicas
            }
        }

        apps_api.patch_namespaced_deployment_scale(
            name=app_name,
            namespace=NAMESPACE,
            body=body,
            _request_timeout=15
        )

        return {
            "application": app_name,
            "previous_replicas": previous_replicas,
            "requested_replicas": replicas,
            "status": "scaling_initiated"
        }


# Delete Application
def delete_application(app_name: str):

    with kubernetes_apis() as (apps_api, core_api):

        deployment = get_managed_deployment(
            apps_api,
            app_name
        )

        service_name = f"{app_name}-service"

        networking = client.NetworkingV1Api(core_api.api_client)
        ingress_name = f"{app_name}-ingress"

        def read_optional(read, name):
            try:
                return read(name=name, namespace=NAMESPACE, _request_timeout=10)
            except ApiException as error:
                if error.status != 404:
                    raise
                return None

        def owned(resource):
            labels = resource.metadata.labels or {}
            return (labels.get("managed-by") == "deployflow"
                    and labels.get("app") == app_name)

        def request_delete(delete, resource):
            try:
                delete(
                    name=resource.metadata.name,
                    namespace=NAMESPACE,
                    body=client.V1DeleteOptions(
                        preconditions=client.V1Preconditions(
                            uid=resource.metadata.uid,
                            resource_version=resource.metadata.resource_version
                        )
                    ),
                    _request_timeout=15
                )
                return True
            except ApiException as error:
                if error.status != 404:
                    raise
                return False

        service = read_optional(core_api.read_namespaced_service, service_name)
        if service and not owned(service):
            raise HTTPException(
                status_code=403, detail="Service is not managed by DeployFlow"
            )

        ingress = read_optional(networking.read_namespaced_ingress, ingress_name)
        ingress_deleted = False
        if ingress and owned(ingress):
            ingress_deleted = request_delete(
                networking.delete_namespaced_ingress, ingress
            )

        service_deleted = False
        if service:
            service_deleted = request_delete(
                core_api.delete_namespaced_service, service
            )

        apps_api.delete_namespaced_deployment(
            name=app_name,
            namespace=NAMESPACE,
            body=client.V1DeleteOptions(
                propagation_policy="Foreground",
                preconditions=client.V1Preconditions(
                    uid=deployment.metadata.uid
                )
            ),
            _request_timeout=15
        )

        return {
            "application": app_name,
            "status": "deletion_initiated",
            "ingress_deletion_requested": ingress_deleted,
            "service_deletion_requested": service_deleted,
            "deployment_deletion_requested": True,
            "ecr_image_deleted": False
        }


# Get Application Logs
def get_application_logs(app_name: str, lines: int = 100):

    if not 1 <= lines <= 500:
        raise HTTPException(
            status_code=400,
            detail="Log lines must be between 1 and 500"
        )

    with kubernetes_apis() as (apps_api, core_api):

        get_managed_deployment(apps_api, app_name)

        pods = core_api.list_namespaced_pod(
            namespace=NAMESPACE,
            label_selector=(
                f"app={app_name},managed-by=deployflow"
            ),
            _request_timeout=10
        )

        logs = []

        for pod in pods.items:

            if pod.metadata.deletion_timestamp:
                continue

            try:
                pod_logs = core_api.read_namespaced_pod_log(
                    name=pod.metadata.name,
                    namespace=NAMESPACE,
                    container=app_name,
                    tail_lines=lines,
                    limit_bytes=100000,
                    timestamps=True,
                    _request_timeout=10
                )

                logs.append({
                    "pod_name": pod.metadata.name,
                    "logs": pod_logs
                })

            except ApiException as error:

                logs.append({
                    "pod_name": pod.metadata.name,
                    "logs": None,
                    "error": error.reason
                })

        return {
            "application": app_name,
            "total_pods": len(logs),
            "lines_requested": lines,
            "pod_logs": logs
        }
