"""Keeps the retired AWS infrastructure switched off.

The owner shut it down on 2026-12-30 to save about $70 a month. Its Terraform is kept to
refer to or use again, but it must refuse to run unless the owner turns it on. See
"Retired" in AGENTS.md.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

RETIRED_TERRAFORM = (
    "infra/tf/aws/environment",
    "infra/tf/aws/shared",
    "projects/aipet_be/infra/tf/aws/environment",
    "projects/monitor/infra/tf/aws/environment",
)
# Only infra/tf/aws/shared, which manages their ECR repositories, is still in use
RETIRED_PROJECTS = ("projects/aipet_be", "projects/monitor")

OFF_BY_DEFAULT = re.compile(r"^\s*default\s*=\s*false$", re.MULTILINE)
REFUSES_WHEN_OFF = re.compile(
    r"^\s*condition\s*=\s*var\.allow_retired_infra$", re.MULTILINE
)
# Without this, `terraform apply -target` skips the check
PROVIDER_USES_SWITCH = re.compile(
    r'provider "aws" \{[^}]*region\s*=\s*var\.allow_retired_infra \?'
)
SWITCHES_ON = re.compile(r"allow_retired_infra\s*=\s*[\"']?true")
DESTROYS_ECR = re.compile(r"infra/tf/aws/shared.*terraform destroy")


class RetiredInfraTest(unittest.TestCase):
    def test_retired_terraform_refuses_to_run(self):
        for folder in RETIRED_TERRAFORM:
            with self.subTest(folder=folder):
                switch = (ROOT / folder / "retired.tf").read_text()
                main = (ROOT / folder / "main.tf").read_text()

                self.assertRegex(switch, OFF_BY_DEFAULT)
                self.assertRegex(switch, REFUSES_WHEN_OFF)
                self.assertRegex(main, PROVIDER_USES_SWITCH)

    def test_nothing_in_the_retired_folders_switches_it_on(self):
        for folder in (*RETIRED_TERRAFORM, *RETIRED_PROJECTS, "infra", "."):
            for name in ("Makefile", "terraform.tfvars", "retired.auto.tfvars"):
                path = ROOT / folder / name
                if path.exists():
                    with self.subTest(path=path):
                        self.assertNotRegex(path.read_text(), SWITCHES_ON)

    def test_retired_projects_never_destroy_their_ecr_repository(self):
        for project in RETIRED_PROJECTS:
            with self.subTest(project=project):
                makefile = (ROOT / project / "Makefile").read_text()

                self.assertNotRegex(makefile, DESTROYS_ECR)


if __name__ == "__main__":
    unittest.main()
