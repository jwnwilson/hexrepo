import os
import subprocess
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1]


def import_settings(cwd: Path, **extra_env: str) -> subprocess.CompletedProcess[str]:
    """Import Django settings in a clean process, with no env file to fall back on."""
    base_env = {k: v for k, v in os.environ.items() if k != "SECRET_KEY"}
    return subprocess.run(
        [sys.executable, "-c", "from main import settings; print(settings.SECRET_KEY)"],
        cwd=cwd,
        env={
            **base_env,
            "PYTHONPATH": str(SRC_DIR),
            "ENVIRONMENT": "no-such-environment",
            **extra_env,
        },
        capture_output=True,
        text=True,
    )


def test_refuses_to_start_without_a_secret_key(tmp_path):
    result = import_settings(tmp_path)

    assert result.returncode != 0
    assert "SECRET_KEY must be set" in result.stderr


def test_uses_secret_key_from_environment(tmp_path):
    result = import_settings(tmp_path, SECRET_KEY="private-value")

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "private-value"
