import os
import subprocess
import sys
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parents[1]
OVERRIDDEN_KEYS = ("GEMINI_API_KEY", "ENV_FILE", "ENVIRONMENT")


def load_gemini_key(project_dir: Path, **extra_env: str) -> str:
    """Import config in a clean process, as the app does at startup."""
    base_env = {k: v for k, v in os.environ.items() if k not in OVERRIDDEN_KEYS}
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from config import config; print(config.GEMINI_API_KEY)",
        ],
        cwd=project_dir,
        env={**base_env, "PYTHONPATH": str(SRC_DIR), **extra_env},
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def create_env_dir(project_dir: Path) -> Path:
    env_dir = project_dir / "env"
    env_dir.mkdir()
    (env_dir / "local.env").write_text("GEMINI_API_KEY=\n")
    return env_dir


def test_uses_local_secrets_file_when_committed_value_is_blank(tmp_path):
    env_dir = create_env_dir(tmp_path)
    (env_dir / "secrets.env").write_text("GEMINI_API_KEY=from-secrets-file\n")

    assert load_gemini_key(tmp_path) == "from-secrets-file"


def test_real_environment_wins_over_local_secrets_file(tmp_path):
    env_dir = create_env_dir(tmp_path)
    (env_dir / "secrets.env").write_text("GEMINI_API_KEY=from-secrets-file\n")

    key = load_gemini_key(tmp_path, GEMINI_API_KEY="from-environment")

    assert key == "from-environment"


def test_starts_without_local_secrets_file(tmp_path):
    create_env_dir(tmp_path)

    assert load_gemini_key(tmp_path) == ""
