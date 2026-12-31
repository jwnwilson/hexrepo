"""The sandbox's publisher keeps to hexrepo's layers, so that its rules stay easy to test."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

SOURCE = Path(__file__).parents[1] / "src/sandbox_github"
FILES = sorted(SOURCE.glob("*/*.py"))
# Parts of the standard library that reach files, programs or the network
REACHES_OUT = {
    "os",
    "pathlib",
    "socket",
    "subprocess",
    "sys",
    "tempfile",
    "urllib.request",
}
PLAIN = {"sandbox_github", *sys.stdlib_module_names}


def imports(file: Path) -> Iterator[str]:
    for node in ast.walk(ast.parse(file.read_text())):
        if isinstance(node, ast.Import):
            yield from (name.name for name in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, f"{file} has a relative import"
            module = node.module or ""
            yield module
            yield from (f"{module}.{name.name}" for name in node.names)


def test_every_file_is_in_a_layer() -> None:
    folders = {file.parent.name for file in SOURCE.rglob("*.py")} - {SOURCE.name}

    # The interactor comes with the service that starts all this
    assert {"domain", "adaptor"} <= folders <= {"domain", "adaptor", "interactor"}
    assert [file.name for file in SOURCE.glob("*.py")] == ["__init__.py"]


@pytest.mark.parametrize(
    "file", FILES, ids=lambda file: f"{file.parent.name}/{file.name}"
)
def test_each_layer_only_knows_the_ones_inside_it(file: Path) -> None:
    found = set(imports(file))
    layers = {
        name.split(".")[1] for name in found if name.startswith("sandbox_github.")
    }

    match file.parent.name:
        case "domain":
            assert layers <= {"domain"}
            assert {name.split(".")[0] for name in found} <= PLAIN
            assert not found & REACHES_OUT
        case "adaptor":
            assert layers <= {"domain", "adaptor"}
