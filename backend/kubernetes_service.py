import json
import re

from fastapi import HTTPException
from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.config.config_exception import ConfigException
from urllib3.exceptions import HTTPError
from botocore.exceptions import BotoCoreError, ClientError

from ecr_service import get_ecr_client, ECR_REPOSITORY


# Kubernetes Configuration
KUBERNETES_CONTEXT = "docker-desktop"
NAMESPACE = "deployflow-apps"
ECR_SECRET_NAME = "deployflow-ecr-secret"


# Connect to Kubernetes Cluster
def get_kubernetes_client():

    try:
        return config.new_client_from_config(
            context=KUBERNETES_CONTEXT
        )

    except ConfigException:
        raise HTTPException(
            status_code=500,
            detail="Unable to load Kubernetes configuration"
        )


# Get Kubernetes Cluster Status
def get_cluster_status():

    try:
        with get_kubernetes_client() as api_client:

            core_api = client.CoreV1Api(api_client)

            nodes = core_api.list_node(
                _request_timeout=10
            )

            node_details = []

            for node in nodes.items:

                ready = any(
                    condition.type == "Ready"
                    and condition.status == "True"
                    for condition in (node.status.conditions or [])
                )

                node_details.append({
                    "node_name": node.metadata.name,
                    "status": "Ready" if ready else "NotReady",
                    "kubernetes_version": (
                        node.status.node_info.kubelet_version
                    )
                })

            return {
                "status": "connected",
                "context": KUBERNETES_CONTEXT,
                "total_nodes": len(node_details),
                "nodes": node_details
            }

    except (ApiException, HTTPError):
        raise HTTPException(
            status_code=503,
            detail="Unable to communicate with Kubernetes cluster"
        )


# Create Namespace if Required
def ensure_namespace():

    try:
        with get_kubernetes_client() as api_client:

            core_api = client.CoreV1Api(api_client)

            try:
                core_api.read_namespace(
                    name=NAMESPACE,
                    _request_timeout=10
                )

                return {
                    "namespace": NAMESPACE,
                    "status": "already_exists"
                }

            except ApiException as error:

                if error.status != 404:
                    raise

                namespace_body = client.V1Namespace(
                    metadata=client.V1ObjectMeta(
                        name=NAMESPACE,
                        labels={
                            "managed-by": "deployflow"
                        }
                    )
                )

                try:
                    core_api.create_namespace(
                        body=namespace_body,
                        _request_timeout=10
                    )

                    status = "created"

                except ApiException as create_error:

                    if create_error.status != 409:
                        raise

                    status = "already_exists"

                return {
                    "namespace": NAMESPACE,
                    "status": status
                }

    except (ApiException, HTTPError):
        raise HTTPException(
            status_code=503,
            detail="Failed to configure Kubernetes namespace"
        )


# Create or Update AWS ECR Image Pull Secret
def ensure_ecr_secret():

    try:
        ensure_namespace()

        ecr, registry = get_ecr_client()

        response = ecr.get_authorization_token()

        auth_data = response["authorizationData"][0]

        token = auth_data["authorizationToken"]

        docker_config = {
            "auths": {
                registry: {
                    "auth": token
                }
            }
        }

        secret_body = client.V1Secret(
            api_version="v1",
            kind="Secret",
            metadata=client.V1ObjectMeta(
                name=ECR_SECRET_NAME,
                namespace=NAMESPACE,
                labels={
                    "managed-by": "deployflow"
                }
            ),
            type="kubernetes.io/dockerconfigjson",
            string_data={
                ".dockerconfigjson": json.dumps(docker_config)
            }
        )

        with get_kubernetes_client() as api_client:

            core_api = client.CoreV1Api(api_client)

            try:
                core_api.create_namespaced_secret(
                    namespace=NAMESPACE,
                    body=secret_body,
                    _request_timeout=10
                )

                secret_status = "created"

            except ApiException as error:

                if error.status != 409:
                    raise

                existing_secret = core_api.read_namespaced_secret(
                    name=ECR_SECRET_NAME,
                    namespace=NAMESPACE,
                    _request_timeout=10
                )

                labels = existing_secret.metadata.labels or {}

                if labels.get("managed-by") != "deployflow":
                    raise HTTPException(
                        status_code=409,
                        detail="Secret is not managed by DeployFlow"
                    )

                core_api.patch_namespaced_secret(
                    name=ECR_SECRET_NAME,
                    namespace=NAMESPACE,
                    body=secret_body,
                    _request_timeout=10
                )

                secret_status = "updated"

        return {
            "secret_name": ECR_SECRET_NAME,
            "namespace": NAMESPACE,
            "status": secret_status,
            "registry": registry,
            "expires_at": auth_data["expiresAt"].isoformat()
        }

    except (ClientError, BotoCoreError):
        raise HTTPException(
            status_code=502,
            detail="Failed to obtain AWS ECR authentication"
        )

    except (ApiException, HTTPError):
        raise HTTPException(
            status_code=503,
            detail="Failed to configure Kubernetes ECR secret"
        )


# Create or Update Dynamic Kubernetes Deployment
def create_deployment(
    app_name: str,
    image_uri: str,
    port: int,
    replicas: int
):

    if not re.fullmatch(
        r"[a-z](?:[a-z0-9-]*[a-z0-9])?",
        app_name
    ) or len(app_name) > 50:

        raise HTTPException(
            status_code=400,
            detail="Invalid application name"
        )

    if not 1 <= replicas <= 5:
        raise HTTPException(
            status_code=400,
            detail="Replicas must be between 1 and 5"
        )

    if not 1 <= port <= 65535:
        raise HTTPException(
            status_code=400,
            detail="Invalid container port"
        )

    # Refresh ECR authentication
    secret_details = ensure_ecr_secret()

    registry = secret_details["registry"]

    # Allow images from the configured ECR repository only
    image_prefix = f"{registry}/{ECR_REPOSITORY}:"

    if not image_uri.startswith(image_prefix):
        raise HTTPException(
            status_code=403,
            detail="Image repository is not approved"
        )

    image_tag = image_uri[len(image_prefix):]

    if not re.fullmatch(
        r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,127}",
        image_tag
    ):
        raise HTTPException(
            status_code=400,
            detail="Invalid image tag"
        )

    labels = {
        "app": app_name,
        "managed-by": "deployflow"
    }

    # Generate Deployment Configuration
    deployment_body = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",

        "metadata": {
            "name": app_name,
            "namespace": NAMESPACE,
            "labels": labels
        },

        "spec": {
            "replicas": replicas,

            "selector": {
                "matchLabels": {
                    "app": app_name
                }
            },

            "strategy": {
                "type": "RollingUpdate",
                "rollingUpdate": {
                    "maxSurge": 1,
                    "maxUnavailable": 0
                }
            },

            "template": {
                "metadata": {
                    "labels": labels
                },

                "spec": {
                    "automountServiceAccountToken": False,

                    "imagePullSecrets": [
                        {
                            "name": ECR_SECRET_NAME
                        }
                    ],

                    "containers": [
                        {
                            "name": app_name,
                            "image": image_uri,
                            "imagePullPolicy": "Always",

                            "ports": [
                                {
                                    "containerPort": port
                                }
                            ],

                            "resources": {
                                "requests": {
                                    "cpu": "100m",
                                    "memory": "128Mi"
                                },
                                "limits": {
                                    "cpu": "500m",
                                    "memory": "256Mi"
                                }
                            },

                            "securityContext": {
                                "allowPrivilegeEscalation": False,
                                "capabilities": {
                                    "drop": ["ALL"]
                                }
                            },

                            "readinessProbe": {
                                "httpGet": {
                                    "path": "/health",
                                    "port": port
                                },
                                "initialDelaySeconds": 5,
                                "periodSeconds": 5,
                                "timeoutSeconds": 3,
                                "failureThreshold": 3
                            },

                            "livenessProbe": {
                                "httpGet": {
                                    "path": "/health",
                                    "port": port
                                },
                                "initialDelaySeconds": 15,
                                "periodSeconds": 10,
                                "timeoutSeconds": 3,
                                "failureThreshold": 3
                            }
                        }
                    ]
                }
            }
        }
    }

    try:
        with get_kubernetes_client() as api_client:

            apps_api = client.AppsV1Api(api_client)

            try:
                existing = apps_api.read_namespaced_deployment(
                    name=app_name,
                    namespace=NAMESPACE,
                    _request_timeout=10
                )

            except ApiException as error:

                if error.status != 404:
                    raise

                apps_api.create_namespaced_deployment(
                    namespace=NAMESPACE,
                    body=deployment_body,
                    _request_timeout=15
                )

                deployment_status = "created"

            else:
                existing_labels = existing.metadata.labels or {}

                if existing_labels.get("managed-by") != "deployflow":
                    raise HTTPException(
                        status_code=409,
                        detail="Deployment is not managed by DeployFlow"
                    )

                apps_api.patch_namespaced_deployment(
                    name=app_name,
                    namespace=NAMESPACE,
                    body=deployment_body,
                    _request_timeout=15
                )

                deployment_status = "updated"

        return {
            "application": app_name,
            "namespace": NAMESPACE,
            "deployment_status": deployment_status,
            "image": image_uri,
            "port": port,
            "replicas": replicas,
            "image_pull_secret": ECR_SECRET_NAME,
            "rollout_status": "pending"
        }

    except ApiException as error:
        raise HTTPException(
            status_code=502,
            detail=(
                f"Kubernetes deployment failed: "
                f"{error.status} {error.reason}"
            )
        )

    except HTTPError:
        raise HTTPException(
            status_code=503,
            detail="Kubernetes cluster is unreachable"
        )