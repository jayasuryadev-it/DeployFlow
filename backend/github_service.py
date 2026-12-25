import os
import subprocess
import tempfile
from pathlib import Path
from contextlib import contextmanager

from fastapi import HTTPException


APPROVED_REPOSITORIES = {
    "https://github.com/jayasuryadev-it/DeployFlow": {
        "branch": "main",
        "dockerfile": "backend/Dockerfile"
    }
}


@contextmanager
def clone_repository(repository_url: str, branch: str):

    repository_url = repository_url.rstrip("/")
    config = APPROVED_REPOSITORIES.get(repository_url)

    if not config:
        raise HTTPException(
            status_code=403,
            detail="Repository is not approved"
        )

    if branch != config["branch"]:
        raise HTTPException(
            status_code=400,
            detail="Branch is not approved"
        )

    with tempfile.TemporaryDirectory() as temp_dir:

        repo_path = Path(temp_dir) / "source"

        try:
            subprocess.run(
                [
                    "git",
                    "clone",
                    "--depth",
                    "1",
                    "--single-branch",
                    "--branch",
                    branch,
                    "--",
                    repository_url,
                    str(repo_path)
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=60,
                env={
                    **os.environ,
                    "GIT_TERMINAL_PROMPT": "0"
                }
            )

            dockerfile_path = repo_path / config["dockerfile"]

            if not dockerfile_path.is_file():
                raise HTTPException(
                    status_code=400,
                    detail="Dockerfile not found"
                )

            commit = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=repo_path,
                check=True,
                capture_output=True,
                text=True,
                timeout=10
            )

        except FileNotFoundError:
            raise HTTPException(
                status_code=500,
                detail="Git executable not found"
            )

        except subprocess.TimeoutExpired:
            raise HTTPException(
                status_code=504,
                detail="Git operation timed out"
            )

        except subprocess.CalledProcessError:
            raise HTTPException(
                status_code=502,
                detail="Git repository operation failed"
            )

        yield {
            "repository": repository_url,
            "branch": branch,
            "commit_id": commit.stdout.strip(),
            "dockerfile": config["dockerfile"],
            "dockerfile_path": dockerfile_path,
            "dockerfile_found": True,
            "clone_status": "success"
        }