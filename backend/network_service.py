import re

from fastapi import HTTPException
from kubernetes import client
from kubernetes.client.exceptions import ApiException
from urllib3.exceptions import HTTPError

from kubernetes_service import (
    get_kubernetes_client,
    NAMESPACE
)


# Create or Update Kubernetes Service
def create_service(
    app_name: str,
    port: int
):

    if not re.fullmatch(
        r"[a-z](?:[a-z0-9-]*[a-z0-9])?",
        app_name
    ) or len(app_name) > 50:

        raise HTTPException(
            status_code=400,
            detail="Invalid application name"
        )

    if not 1 <= port <= 65535:
        raise HTTPException(
            status_code=400,
            detail="Invalid application port"
        )

    service_name = f"{app_name}-service"

    labels = {
        "app": app_name,
        "managed-by": "deployflow"
    }

    # Generate Kubernetes Service Configuration
    service_body = {
        "apiVersion": "v1",
        "kind": "Service",

        "metadata": {
            "name": service_name,
            "namespace": NAMESPACE,
            "labels": labels
        },

        "spec": {
            "type": "ClusterIP",

            "selector": labels,

            "ports": [
                {
                    "name": "http",
                    "protocol": "TCP",
                    "port": 80,
                    "targetPort": port
                }
            ]
        }
    }

    try:
        with get_kubernetes_client() as api_client:

            core_api = client.CoreV1Api(api_client)

            try:
                existing_service = (
                    core_api.read_namespaced_service(
                        name=service_name,
                        namespace=NAMESPACE,
                        _request_timeout=10
                    )
                )

            except ApiException as error:

                if error.status != 404:
                    raise

                # Create new Service
                service = core_api.create_namespaced_service(
                    namespace=NAMESPACE,
                    body=service_body,
                    _request_timeout=15
                )

                service_status = "created"

            else:

                existing_labels = (
                    existing_service.metadata.labels or {}
                )

                if (
                    existing_labels.get("managed-by")
                    != "deployflow"
                ):
                    raise HTTPException(
                        status_code=409,
                        detail="Service is not managed by DeployFlow"
                    )

                # Update existing Service
                service = core_api.patch_namespaced_service(
                    name=service_name,
                    namespace=NAMESPACE,
                    body=service_body,
                    _request_timeout=15
                )

                service_status = "updated"

            internal_url = (
                f"http://{service_name}."
                f"{NAMESPACE}.svc.cluster.local"
            )

            return {
                "application": app_name,
                "service_name": service_name,
                "namespace": NAMESPACE,
                "service_status": service_status,
                "service_type": service.spec.type,
                "cluster_ip": service.spec.cluster_ip,
                "service_port": 80,
                "target_port": port,
                "internal_url": internal_url
            }

    except ApiException as error:
        raise HTTPException(
            status_code=502,
            detail=(
                f"Kubernetes service operation failed: "
                f"{error.status} {error.reason}"
            )
        )

    except HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Kubernetes cluster is unreachable"
        )