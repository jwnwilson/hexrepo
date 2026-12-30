"""Run with: python3 -m unittest discover -s tools/ci"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from changed_targets import find_targets

SCRIPT = Path(__file__).with_name("changed_targets.py")
REPO = {
    "libs/cloud/pyproject.toml": "",
    "libs/db/pyproject.toml": 'hexrepo-cloud = { path = "../cloud", editable = true }',
    "libs/log/pyproject.toml": "",
    "projects/aipet_be/pyproject.toml": 'hexrepo-db = { path = "../../libs/db" }',
    "projects/monitor/pyproject.toml": '"hexrepo-log @ file:///${ROOT}/../../libs/log"',
    "projects/fastapi_admin/pyproject.toml": "",
    "projects/monitor/docker-compose.yml": "dockerfile: infra/docker/lambda.Dockerfile",
    "projects/monitor/infra/tf/aws/shared/main.tf": "",
    "projects/openhands/infra/tf/main.tf": "",
    "infra/tf/aws/shared/main.tf": "",
    "infra/tf/aws/users/main.tf": "",
    "projects/job_finder_9000/infra/tf/aws/environment/main.tf": "",
    "infra/tf/aws/modules/s3/main.tf": "",
}


def write_repo(root: Path) -> None:
    for name, content in REPO.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


class FindTargetsTest(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        write_repo(self.root)

    def targets(self, *changed: str) -> dict[str, list[str]]:
        return find_targets(self.root, list(changed))

    def test_selects_only_the_changed_project(self) -> None:
        targets = self.targets("projects/aipet_be/src/main.py")

        self.assertEqual(targets["test_projects"], ["projects/aipet_be"])
        self.assertEqual(targets["deploy_projects"], ["projects/aipet_be"])

    def test_selects_nothing_for_an_unrelated_project(self) -> None:
        targets = self.targets("projects/openhands/README.md", "README.md")

        self.assertEqual([name for name, found in targets.items() if found], [])

    def test_selects_projects_built_from_a_changed_dockerfile(self) -> None:
        targets = self.targets("infra/docker/lambda.Dockerfile")

        self.assertEqual(targets["test_projects"], ["projects/monitor"])
        self.assertEqual(targets["deploy_projects"], [])

    def test_tests_disabled_projects_but_never_deploys_them(self) -> None:
        targets = self.targets(
            "projects/fastapi_admin/src/main.py",
            "projects/monitor/src/main.py",
        )

        self.assertEqual(
            targets["test_projects"], ["projects/monitor", "projects/fastapi_admin"]
        )
        self.assertEqual(targets["deploy_projects"], [])

    def test_does_not_confuse_projects_whose_names_start_the_same(self) -> None:
        targets = self.targets("projects/monitor_two/src/main.py")

        self.assertEqual(targets["test_projects"], [])

    def test_selects_projects_that_use_a_changed_library_indirectly(self) -> None:
        targets = self.targets("libs/cloud/src/s3.py")

        self.assertEqual(targets["test_projects"], ["projects/aipet_be"])
        self.assertEqual(targets["deploy_projects"], ["projects/aipet_be"])

    def test_tests_libraries_that_depend_on_a_changed_one(self) -> None:
        targets = self.targets("libs/cloud/src/s3.py")

        self.assertEqual(targets["test_libs"], ["libs/cloud", "libs/db"])
        self.assertEqual(targets["changed_libs"], ["libs/cloud"])

    def test_a_ci_change_tests_everything_and_deploys_nothing(self) -> None:
        targets = self.targets(".github/workflows/be_projects.yaml")

        self.assertEqual(len(targets["test_projects"]), 3)
        self.assertEqual(targets["deploy_projects"], [])
        self.assertEqual(targets["changed_libs"], [])

    def test_validates_the_changed_terraform_root(self) -> None:
        targets = self.targets("projects/monitor/infra/tf/aws/shared/main.tf")

        self.assertEqual(
            targets["terraform_roots"], ["projects/monitor/infra/tf/aws/shared"]
        )

    def test_a_module_change_validates_every_root_that_is_not_excluded(self) -> None:
        targets = self.targets("infra/tf/aws/modules/s3/main.tf")

        self.assertEqual(
            targets["terraform_roots"],
            [
                "infra/tf/aws/shared",
                "infra/tf/aws/users",
                "projects/monitor/infra/tf/aws/shared",
            ],
        )

    def test_a_change_to_the_terraform_check_validates_every_root(self) -> None:
        targets = self.targets(".github/workflows/terraform.yaml")

        self.assertEqual(len(targets["terraform_roots"]), 3)
        self.assertEqual(targets["test_projects"], [])


class CommandTest(unittest.TestCase):
    def test_prints_outputs_for_a_deleted_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            write_repo(root)
            doomed = root / "projects/monitor/old.py"
            doomed.write_text("")
            identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
            git = ["git", "-C", directory, *identity]
            subprocess.run([*git, "init", "-q"], check=True)
            for message in ("first", "second"):
                subprocess.run([*git, "add", "-A"], check=True)
                subprocess.run([*git, "commit", "-qm", message], check=True)
                doomed.unlink(missing_ok=True)

            result = subprocess.run(
                [sys.executable, str(SCRIPT), "HEAD^1", "HEAD"],
                cwd=root,
                capture_output=True,
                text=True,
                check=True,
            )

        outputs = dict(line.split("=", 1) for line in result.stdout.splitlines())
        self.assertEqual(json.loads(outputs["test_projects"]), ["projects/monitor"])

    def test_a_manual_deploy_selects_only_the_deployed_projects(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--deployed"],
            capture_output=True,
            text=True,
            check=True,
        )

        outputs = dict(line.split("=", 1) for line in result.stdout.splitlines())
        selected = {name: json.loads(found) for name, found in outputs.items()}
        self.assertEqual(
            selected,
            {
                "test_projects": ["projects/aipet_be"],
                "deploy_projects": ["projects/aipet_be"],
                "test_libs": [],
                "changed_libs": [],
                "terraform_roots": [],
            },
        )

    def test_fails_when_the_commits_cannot_be_compared(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "HEAD^1", "HEAD"],
                cwd=directory,
                check=False,
                capture_output=True,
                text=True,
            )

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
