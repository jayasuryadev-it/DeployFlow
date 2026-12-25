import base64
import os
import subprocess

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException


AWS_PROFILE = "personal"
AWS_REGION = "us-east-1"
ECR_REPOSITORY = "deployflow"


def get_ecr_client():

    expected_account = os.getenv("DEPLOYFLOW_AWS_ACCOUNT_ID")

    if not expected_account:
        raise HTTPException(
            status_code=500,
            detail="Personal AWS account ID is not configured"
        )

    session = boto3.Session(
        profile_name=AWS_PROFILE,
        region_name=AWS_REGION
    )

    sts = session.client("sts")
    account_id = sts.get_caller_identity()["Account"]

    if account_id != expected_account:
        raise HTTPException(
            status_code=403,
            detail="AWS account mismatch. Operation blocked."
        )

    ecr = session.client("ecr")

    registry = (
        f"{account_id}.dkr.ecr."
        f"{AWS_REGION}.amazonaws.com"
    )

    return ecr, registry


def push_image_to_ecr(image_name: str, image_tag: str):

    try:
        ecr, registry = get_ecr_client()

        repository_uri = f"{registry}/{ECR_REPOSITORY}"
        ecr_image = f"{repository_uri}:{image_tag}"

        # Check whether the tag already exists
        try:
            existing_image = ecr.describe_images(
                repositoryName=ECR_REPOSITORY,
                imageIds=[{"imageTag": image_tag}]
            )

            return {
                "push_status": "already_exists",
                "repository": ECR_REPOSITORY,
                "image_uri": ecr_image,
                "image_digest": existing_image[
                    "imageDetails"
                ][0]["imageDigest"]
            }

        except ecr.exceptions.ImageNotFoundException:
            pass

        # Get ECR authentication token
        response = ecr.get_authorization_token()

        token = response["authorizationData"][0][
            "authorizationToken"
        ]

        decoded_token = base64.b64decode(token).decode("utf-8")

        username, password = decoded_token.split(":", 1)

        # Docker login
        subprocess.run(
            [
                "docker",
                "login",
                "--username",
                username,
                "--password-stdin",
                registry
            ],
            input=password,
            text=True,
            capture_output=True,
            check=True,
            timeout=60
        )

        # Docker image tagging
        subprocess.run(
            [
                "docker",
                "tag",
                image_name,
                ecr_image
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=30
        )

        # Push image to ECR
        subprocess.run(
            [
                "docker",
                "push",
                ecr_image
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=300
        )

        # Verify uploaded image
        result = ecr.describe_images(
            repositoryName=ECR_REPOSITORY,
            imageIds=[{"imageTag": image_tag}]
        )

        return {
            "push_status": "success",
            "repository": ECR_REPOSITORY,
            "image_uri": ecr_image,
            "image_digest": result[
                "imageDetails"
            ][0]["imageDigest"]
        }

    except (ClientError, BotoCoreError):
        raise HTTPException(
            status_code=502,
            detail="AWS authentication or ECR operation failed"
        )

    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="Docker CLI not found"
        )

    except subprocess.TimeoutExpired:
        raise HTTPException(
            status_code=504,
            detail="Docker operation timed out"
        )

    except subprocess.CalledProcessError:
        raise HTTPException(
            status_code=500,
            detail="Docker login, tagging or push failed"
        )