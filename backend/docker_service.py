import logging
import subprocess
from pathlib import Path

from fastapi import HTTPException


logger = logging.getLogger(__name__)


def build_docker_image(
    app_name: str,
    commit_id: str,
    dockerfile_path: Path
):
    image_tag = commit_id[:12]
    image_name = f"{app_name}:{image_tag}"

    build_context = dockerfile_path.parent

    try:
        result = subprocess.run(
            [
                "docker",
                "build",
                "-t",
                image_name,
                "-f",
                str(dockerfile_path),
                str(build_context)
            ],
            capture_output=True,
            text=True,
            timeout=300
        )

        if result.returncode != 0:
            logger.error(
                "Docker build failed: %s",
                result.stderr[-3000:]
            )

            raise HTTPException(
                status_code=500,
                detail="Docker image build failed"
            )

        image_id = subprocess.run(
            [
                "docker",
                "image",
                "inspect",
                image_name,
                "--format",
                "{{.Id}}"
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=15
        )

        return {
            "image_name": image_name,
            "image_tag": image_tag,
            "image_id": image_id.stdout.strip(),
            "build_status": "success"
        }

    except FileNotFoundError:
        raise HTTPException(
            status_code=500,
            detail="Docker CLI is not installed"
        )

    except subprocess.TimeoutExpired:
        raise HTTPException(
            status_code=504,
            detail="Docker operation timed out"
        )

    except subprocess.CalledProcessError:
        raise HTTPException(
            status_code=500,
            detail="Docker image verification failed"
        )