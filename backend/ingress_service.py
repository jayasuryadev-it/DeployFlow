import re

from kubernetes import client
from kubernetes.client.exceptions import ApiException
from fastapi import HTTPException
from urllib3.exceptions import HTTPError

from kubernetes_service import (
    get_kubernetes_client,
    NAMESPACE
)


INGRESS_CLASS = "traefik"
BASE_DOMAIN = "localhost"


def create_ingress(app_name: str):

    if not re.fullmatch(
        r"[a-z](?:[a-z0-9-]{0,53}[a-z0-9])?",
        app_name
    ):
        raise HTTPException(
            status_code=422,
            detail="Invalid application name"
        )

    ingress_name = f"{app_name}-ingress"
    service_name = f"{app_name}-service"
    hostname = f"{app_name}.{BASE_DOMAIN}"

    try:
        with get_kubernetes_client() as api_client:

            networking_api = client.NetworkingV1Api(
                api_client
            )

            core_api = client.CoreV1Api(api_client)

            try:
                core_api.read_namespaced_service(
                    name=service_name,
                    namespace=NAMESPACE,
                    _request_timeout=10
                )

            except ApiException as error:
                if error.status == 404:
                    raise HTTPException(
                        status_code=404,
                        detail="Application service not found"
                    )
                raise

            ingress_body = client.V1Ingress(
                api_version="networking.k8s.io/v1",
                kind="Ingress",

                metadata=client.V1ObjectMeta(
                    name=ingress_name,
                    namespace=NAMESPACE,
                    labels={
                        "app": app_name,
                        "managed-by": "deployflow"
                    }
                ),

                spec=client.V1IngressSpec(
                    ingress_class_name=INGRESS_CLASS,

                    rules=[
                        client.V1IngressRule(
                            host=hostname,

                            http=client.V1HTTPIngressRuleValue(
                                paths=[
                                    client.V1HTTPIngressPath(
                                        path="/",
                                        path_type="Prefix",

                                        backend=client.V1IngressBackend(
                                            service=client.V1IngressServiceBackend(
                                                name=service_name,
                                                port=client.V1ServiceBackendPort(
                                                    number=80
                                                )
                                            )
                                        )
                                    )
                                ]
                            )
                        )
                    ]
                )
            )

            try:
                networking_api.create_namespaced_ingress(
                    namespace=NAMESPACE,
                    body=ingress_body,
                    _request_timeout=10
                )

                ingress_status = "created"

            except ApiException as error:

                if error.status != 409:
                    raise

                existing = networking_api.read_namespaced_ingress(
                    name=ingress_name,
                    namespace=NAMESPACE,
                    _request_timeout=10
                )

                labels = existing.metadata.labels or {}

                if labels.get("managed-by") != "deployflow":
                    raise HTTPException(
                        status_code=409,
                        detail="Ingress exists outside DeployFlow management"
                    )

                networking_api.patch_namespaced_ingress(
                    name=ingress_name,
                    namespace=NAMESPACE,
                    body=ingress_body,
                    _request_timeout=10
                )

                ingress_status = "updated"

            return {
                "application": app_name,
                "ingress_name": ingress_name,
                "namespace": NAMESPACE,
                "ingress_status": ingress_status,
                "ingress_class": INGRESS_CLASS,
                "hostname": hostname,
                "service_name": service_name,
                "service_port": 80,
                "application_url": f"http://{hostname}"
            }

    except (ApiException, HTTPError):
        raise HTTPException(
            status_code=503,
            detail="Failed to configure Kubernetes Ingress"
        )