"""Stops retired AWS infrastructure from coming back.

The owner shut it down on 2026-12-30 to save about $70 a month. Applying its Terraform
again would create servers and databases that cost money. See "Retired" in AGENTS.md.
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
# Their `shared` folders stay: they manage ECR repositories the owner is keeping
RETIRED_PROJECTS = ("projects/aipet_be", "projects/monitor")
RUNS_TERRAFORM = re.compile(
    r"terraform\b.*\b(apply|destroy)|deploy-projects|deploy\.sh"
)


class RetiredInfraTest(unittest.TestCase):
    def test_retired_terraform_is_not_added_back(self):
        found = [
            path.relative_to(ROOT).as_posix()
            for folder in RETIRED_TERRAFORM
            for path in (ROOT / folder).glob("*.tf")
        ]

        self.assertEqual(found, [])

    def test_retired_projects_have_no_command_that_changes_aws(self):
        for project in RETIRED_PROJECTS:
            with self.subTest(project=project):
                makefile = (ROOT / project / "Makefile").read_text()

                self.assertNotRegex(makefile, RUNS_TERRAFORM)


if __name__ == "__main__":
    unittest.main()
