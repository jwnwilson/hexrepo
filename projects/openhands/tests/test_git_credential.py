import subprocess
from pathlib import Path

HELPER = (
    Path(__file__).resolve().parents[1] / "infra" / "host" / "git-credential-harness"
)


def run_helper(token_path: Path, action: str, request: str) -> str:
    return subprocess.run(
        ["sh", str(HELPER), action],
        input=request,
        env={"HARNESS_TOKEN_FILE": str(token_path), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


def token_file(tmp_path: Path) -> Path:
    path = tmp_path / "github-token"
    path.write_text("ghs_x")
    return path


def test_gives_github_the_current_token(tmp_path: Path) -> None:
    output = run_helper(
        token_file(tmp_path), "get", "protocol=https\nhost=github.com\n\n"
    )

    assert output == "username=x-access-token\npassword=ghs_x\n"


def test_gives_nothing_to_other_hosts_or_plain_http(tmp_path: Path) -> None:
    path = token_file(tmp_path)

    assert run_helper(path, "get", "protocol=https\nhost=github.com.evil.io\n\n") == ""
    assert run_helper(path, "get", "protocol=http\nhost=github.com\n\n") == ""


def test_ignores_requests_to_store_or_erase(tmp_path: Path) -> None:
    request = "protocol=https\nhost=github.com\n\n"

    assert run_helper(token_file(tmp_path), "store", request) == ""
