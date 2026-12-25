from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field, HttpUrl

from github_service import clone_repository
from docker_service import build_docker_image
from ecr_service import push_image_to_ecr

from kubernetes_service import (
    get_cluster_status,
    create_deployment,
    KUBERNETES_CONTEXT,
    NAMESPACE
)

from network_service import create_service
from ingress_service import create_ingress

from application_service import (
    list_applications,
    restart_application,
    scale_application,
    delete_application,
    get_application_logs
)


# FastAPI Application Configuration
app = FastAPI(
    title="DeployFlow",
    description="Automated Application Deployment Platform",
    version="2.2.0"
)


# Deployment Request Schema
class DeploymentRequest(BaseModel):

    app_name: str = Field(
        min_length=1,
        max_length=50,
        pattern=r"^[a-z]([a-z0-9-]*[a-z0-9])?$"
    )

    repository_url: HttpUrl

    branch: str = Field(
        default="main",
        min_length=1,
        max_length=100
    )

    port: int = Field(ge=1, le=65535)

    replicas: int = Field(default=1, ge=1, le=5)


# Scaling Request Schema
class ScaleRequest(BaseModel):

    replicas: int = Field(ge=0, le=5, strict=True)


# Health Check API
@app.get("/health", tags=["System"])
def health_check():

    return {
        "status": "healthy",
        "service": "DeployFlow Backend",
        "version": app.version,
        "environment": "development"
    }


# Kubernetes Cluster Status API
@app.get("/cluster/status", tags=["System"])
def cluster_status():

    return get_cluster_status()


# Deploy Application API
@app.post(
    "/deploy",
    status_code=202,
    tags=["Deployment"]
)
def deploy_application(request: DeploymentRequest):

    if request.port != 8000:
        raise HTTPException(
            status_code=400,
            detail="Current application requires port 8000"
        )

    # Step 1 - Verify Kubernetes Cluster
    cluster = get_cluster_status()

    if not any(
        node["status"] == "Ready"
        for node in cluster["nodes"]
    ):
        raise HTTPException(
            status_code=503,
            detail="No Kubernetes nodes are ready"
        )

    # Step 2 - Clone GitHub Repository
    with clone_repository(
        repository_url=str(request.repository_url),
        branch=request.branch
    ) as repository_details:

        # Step 3 - Build Docker Image
        docker_details = build_docker_image(
            app_name=request.app_name,
            commit_id=repository_details["commit_id"],
            dockerfile_path=repository_details["dockerfile_path"]
        )

        # Step 4 - Generate ECR Image Tag
        ecr_tag = (
            f"{request.app_name}-"
            f"{docker_details['image_tag']}"
        )

        # Step 5 - Push Docker Image to AWS ECR
        ecr_details = push_image_to_ecr(
            image_name=docker_details["image_name"],
            image_tag=ecr_tag
        )

    # Step 6 - Create Kubernetes Deployment
    deployment_details = create_deployment(
        app_name=request.app_name,
        image_uri=ecr_details["image_uri"],
        port=request.port,
        replicas=request.replicas
    )

    # Step 7 - Create Kubernetes Service
    service_details = create_service(
        app_name=request.app_name,
        port=request.port
    )

    # Step 8 - Create Kubernetes Ingress
    ingress_details = create_ingress(
        app_name=request.app_name
    )

    # Step 9 - Generate Application URLs
    application_url = ingress_details["application_url"]

    health_url = f"{application_url}/health"

    docs_url = f"{application_url}/docs"

    service_name = service_details["service_name"]

    # Optional Port Forward Access
    port_forward_command = (
        f"kubectl --context {KUBERNETES_CONTEXT} "
        f"port-forward service/{service_name} "
        f"9091:80 -n {NAMESPACE}"
    )

    # Deployment Response
    return {
        "status": "deployment_submitted",

        "message": (
            "Deployment, service and ingress configured. "
            "Rollout pending."
        ),

        "application": request.app_name,

        "port": request.port,

        "replicas": request.replicas,

        "repository_details": {
            "repository": repository_details["repository"],
            "branch": repository_details["branch"],
            "commit_id": repository_details["commit_id"],
            "dockerfile": repository_details["dockerfile"],
            "clone_status": repository_details["clone_status"]
        },

        "docker_details": docker_details,

        "ecr_details": ecr_details,

        "kubernetes_details": deployment_details,

        "service_details": service_details,

        "ingress_details": ingress_details,

        "access_details": {
            "application_url": application_url,
            "health_url": health_url,
            "docs_url": docs_url,
            "internal_url": service_details["internal_url"],
            "port_forward_command": port_forward_command,
            "local_url_after_forwarding": "http://127.0.0.1:9091"
        }
    }


# List All Applications
@app.get(
    "/applications",
    tags=["Application Management"]
)
def get_applications():

    return list_applications()


# Restart Application
@app.post(
    "/applications/{app_name}/restart",
    status_code=202,
    tags=["Application Management"]
)
def restart_deployed_application(app_name: str):

    return restart_application(app_name)


# Scale Application
@app.patch(
    "/applications/{app_name}/scale",
    status_code=202,
    tags=["Application Management"]
)
def scale_deployed_application(
    app_name: str,
    request: ScaleRequest
):

    return scale_application(
        app_name=app_name,
        replicas=request.replicas
    )


# Delete Application
@app.delete(
    "/applications/{app_name}",
    status_code=202,
    tags=["Application Management"]
)
def remove_application(app_name: str):

    return delete_application(app_name)


# Application Logs
@app.get(
    "/applications/{app_name}/logs",
    tags=["Application Management"]
)
def application_logs(
    app_name: str,
    lines: int = Query(default=100, ge=1, le=500)
):

    return get_application_logs(
        app_name=app_name,
        lines=lines
    )