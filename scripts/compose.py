from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as project_file:
        version = tomllib.load(project_file)["project"]["version"]
    git_executable = shutil.which("git")
    if git_executable is None:
        raise RuntimeError("Git executable was not found on PATH")
    commit = subprocess.run(  # noqa: S603
        [git_executable, "rev-parse", "--short=12", "HEAD"],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if not commit:
        raise RuntimeError("Git returned an empty commit ID")

    environment = os.environ.copy()
    environment["API_IMAGE_TAG"] = f"m{version}-{commit}"
    docker_executable = shutil.which("docker")
    if docker_executable is None:
        raise RuntimeError("Docker executable was not found on PATH")
    result = subprocess.run(  # noqa: S603
        [docker_executable, "compose", *sys.argv[1:]],
        cwd=PROJECT_ROOT,
        env=environment,
        check=False,
    )
    raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
