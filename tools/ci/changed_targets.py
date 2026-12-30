"""Lists what CI must test, deploy and validate for a change.

Usage, from the root of the repo: python3 tools/ci/changed_targets.py HEAD^1 HEAD
For a manual deploy, which doesn't need a change: changed_targets.py --deployed
Prints one `name=<JSON list>` line per list, ready for $GITHUB_OUTPUT.
Uses only the standard library, so CI needn't install anything to run it.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

# job_finder_9000 is left out: it isn't deployed, and its own tests fail
PROJECTS = ("projects/monitor", "projects/fastapi_admin", "projects/aipet_be")
# The owner disabled monitor and fastapi_admin, so CI tests them but never deploys them
DEPLOYED_PROJECTS = ("projects/aipet_be",)
# libs/cache and libs/search have never been in CI
TESTED_LIBS = ("libs/api", "libs/cloud", "libs/db", "libs/log", "libs/task")

# A change here can break any test, but gives no reason to deploy
SHARED_BY_TESTS = (
    ".github/actions/",
    ".github/workflows/be_projects.yaml",
    ".github/workflows/libs.yaml",
    "tools/bash_scripts/",
    "tools/ci/",
)
TERRAFORM_MODULES = "infra/tf/aws/modules/"
TERRAFORM_CHECK = (".github/workflows/terraform.yaml", "tools/ci/")
TERRAFORM_SUFFIXES = (".tf", ".hcl", ".tfvars")
# CI doesn't apply this, and it was already invalid when this was added.
# Remove a folder from this list once it is fixed.
INVALID_TERRAFORM_ROOTS = ("projects/job_finder_9000/infra/tf/aws/environment",)

LIB_REFERENCE = re.compile(r"\.\./libs/([\w-]+)")
SIBLING_LIB_REFERENCE = re.compile(r'"\.\./([\w-]+)"')

SHARED_DOCKERFILE = re.compile(r"infra/docker/[\w.-]+")


def is_under(path: str, folder: str) -> bool:
    return path.startswith(f"{folder.rstrip('/')}/")


def has_changes(folder: str, changed: list[str]) -> bool:
    return any(is_under(path, folder) for path in changed)


def direct_libs(root: Path, folder: str) -> set[str]:
    manifest = root / folder / "pyproject.toml"
    if not manifest.exists():
        return set()
    pattern = SIBLING_LIB_REFERENCE if is_under(folder, "libs") else LIB_REFERENCE
    return {f"libs/{name}" for name in pattern.findall(manifest.read_text())}


def all_libs(root: Path, folder: str, seen: frozenset[str] = frozenset()) -> set[str]:
    """The libraries a folder uses, and the ones those use."""
    new = direct_libs(root, folder) - seen
    nested = (all_libs(root, lib, seen | new) for lib in new)
    return new.union(*nested)


def shared_dockerfiles(root: Path, folder: str) -> set[str]:
    compose = root / folder / "docker-compose.yml"
    if not compose.exists():
        return set()
    return set(SHARED_DOCKERFILE.findall(compose.read_text()))


def is_affected(root: Path, folder: str, changed: list[str]) -> bool:
    if not shared_dockerfiles(root, folder).isdisjoint(changed):
        return True
    return any(has_changes(f, changed) for f in {folder, *all_libs(root, folder)})


def affected(root: Path, folders: tuple[str, ...], changed: list[str]) -> list[str]:
    return [folder for folder in folders if is_affected(root, folder, changed)]


def terraform_roots(root: Path, changed: list[str]) -> list[str]:
    folders = {
        path.parent.relative_to(root).as_posix()
        for pattern in ("infra/tf/aws/*/*.tf", "projects/*/infra/tf/aws/*/*.tf")
        for path in root.glob(pattern)
    } - {TERRAFORM_MODULES.rstrip("/"), *INVALID_TERRAFORM_ROOTS}
    terraform = [path for path in changed if path.endswith(TERRAFORM_SUFFIXES)]
    check_changed = any(path.startswith(TERRAFORM_CHECK) for path in changed)
    if check_changed or has_changes(TERRAFORM_MODULES, terraform):
        return sorted(folders)
    return sorted(folder for folder in folders if has_changes(folder, terraform))


def find_targets(root: Path, changed: list[str]) -> dict[str, list[str]]:
    test_everything = any(path.startswith(SHARED_BY_TESTS) for path in changed)
    return {
        "test_projects": list(PROJECTS)
        if test_everything
        else affected(root, PROJECTS, changed),
        "deploy_projects": affected(root, DEPLOYED_PROJECTS, changed),
        "test_libs": list(TESTED_LIBS)
        if test_everything
        else affected(root, TESTED_LIBS, changed),
        "changed_libs": [lib for lib in TESTED_LIBS if has_changes(lib, changed)],
        "terraform_roots": terraform_roots(root, changed),
    }


def deployed_targets() -> dict[str, list[str]]:
    """Every project CI deploys, whether or not it changed."""
    return {
        "test_projects": list(DEPLOYED_PROJECTS),
        "deploy_projects": list(DEPLOYED_PROJECTS),
        "test_libs": [],
        "changed_libs": [],
        "terraform_roots": [],
    }


def changed_files(base: str, head: str) -> list[str]:
    # Without --no-renames, moving a file out of a folder would hide the change
    command = ["git", "diff", "--name-only", "--no-renames", "-z", base, head]
    result = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
    return [path for path in result.stdout.split("\0") if path]


def main() -> None:
    arguments = sys.argv[1:]
    if arguments == ["--deployed"]:
        targets = deployed_targets()
    elif len(arguments) == 2:
        targets = find_targets(Path.cwd(), changed_files(*arguments))
    else:
        sys.exit("Usage: changed_targets.py <base commit> <head commit> | --deployed")
    for name, folders in targets.items():
        print(f"{name}={json.dumps(folders)}")


if __name__ == "__main__":
    main()
