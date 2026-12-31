from pathlib import Path

import pytest

from harness.settings import (
    APP_KEY_FILE,
    APPROVER,
    APPROVER_KEY_FILE,
    NOTION,
    REQUIRED,
    SettingsError,
    find_missing,
    find_unsafe,
    main,
    render_files,
    required_names,
    write_staging,
)

ENV = {
    **{name: f"value-{name.lower()}" for name in REQUIRED},
    "ALLOWED_EMAIL": "me@example.com",
}


def test_blank_values_count_as_missing() -> None:
    assert find_missing(["A", "B", "C"], {"A": "x", "B": " "}) == ("B", "C")


@pytest.mark.parametrize("value", ["a b", "a$b", 'a"b', "a'b", "a\nb", "a\\b", "a#b"])
def test_values_that_env_files_would_change_are_unsafe(value: str) -> None:
    assert find_unsafe(["A"], {"A": value}) == ("A",)


def test_agent_service_only_receives_its_own_key() -> None:
    canvas = render_files(ENV)["canvas.env"]

    assert canvas == (
        f"LOCAL_BACKEND_API_KEY={ENV['LOCAL_BACKEND_API_KEY']}\n"
        f"OH_ALLOWED_HOSTS={ENV['UI_HOST']}\n"
    )


def test_auth0_issuer_keeps_its_trailing_slash() -> None:
    edge = render_files({**ENV, "AUTH0_DOMAIN": "me.eu.auth0.com"})["edge.env"]

    assert "OAUTH2_PROXY_OIDC_ISSUER_URL=https://me.eu.auth0.com/\n" in edge


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("me@example.com", "me@example.com\n"),
        ("me@example.com,you+ai@example.org", "me@example.com\nyou+ai@example.org\n"),
    ],
    ids=["one", "several"],
)
def test_login_list_holds_only_the_allowed_emails(setting: str, expected: str) -> None:
    files = render_files({**ENV, "ALLOWED_EMAIL": setting})

    assert files["allowed-emails.txt"] == expected


@pytest.mark.parametrize(
    "second",
    ["", "*", "*@example.com", "@example.com", "example.com", "a@b@example.com", "a@b"],
)
def test_rejects_anything_but_full_addresses(tmp_path: Path, second: str) -> None:
    key = tmp_path / APP_KEY_FILE
    key.write_text("key")
    env = {**ENV, "ALLOWED_EMAIL": f"me@example.com,{second}"}

    with pytest.raises(SettingsError, match="ALLOWED_EMAIL") as error:
        write_staging(env, key, tmp_path / "out")

    assert "me@example.com" not in str(error.value)
    assert not (tmp_path / "out").exists()


def test_staging_names_missing_settings_and_writes_nothing(tmp_path: Path) -> None:
    env = {**ENV, "AUTH0_DOMAIN": ""}

    with pytest.raises(SettingsError, match="AUTH0_DOMAIN"):
        write_staging(env, tmp_path / APP_KEY_FILE, tmp_path / "out")

    assert not (tmp_path / "out").exists()


def test_errors_name_the_setting_but_not_its_value(tmp_path: Path) -> None:
    env = {**ENV, "OAUTH2_PROXY_CLIENT_SECRET": "top secret"}

    with pytest.raises(SettingsError) as error:
        write_staging(env, tmp_path / APP_KEY_FILE, tmp_path / "out")

    assert "OAUTH2_PROXY_CLIENT_SECRET" in str(error.value)
    assert "top secret" not in str(error.value)


def test_staging_needs_the_github_app_key(tmp_path: Path) -> None:
    with pytest.raises(SettingsError, match=APP_KEY_FILE):
        write_staging(ENV, tmp_path / APP_KEY_FILE, tmp_path / "out")


def test_staged_files_are_private(tmp_path: Path) -> None:
    key = tmp_path / APP_KEY_FILE
    key.write_text("key")

    write_staging(ENV, key, tmp_path / "out")

    modes = {
        path.name: path.stat().st_mode & 0o777 for path in (tmp_path / "out").iterdir()
    }
    assert set(modes) == {*render_files(ENV), APP_KEY_FILE}
    assert set(modes.values()) == {0o600}


def test_command_reads_the_project_folder(tmp_path: Path) -> None:
    (tmp_path / ".env.host").write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
    (tmp_path / APP_KEY_FILE).write_text("key")

    assert main([str(tmp_path), str(tmp_path / "out")]) == 0
    assert (tmp_path / "out" / "edge.env").exists()


def test_command_fails_with_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path), str(tmp_path / "out")]) == 1
    assert "AUTH0_DOMAIN" in capsys.readouterr().err


def test_token_job_receives_the_repository_list() -> None:
    github = render_files(ENV)["github.env"]

    assert f"GITHUB_REPOSITORIES={ENV['GITHUB_REPOSITORIES']}\n" in github


def test_command_can_check_without_writing(tmp_path: Path) -> None:
    (tmp_path / ".env.host").write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
    (tmp_path / APP_KEY_FILE).write_text("key")
    before = sorted(tmp_path.iterdir())

    assert main([str(tmp_path)]) == 0
    assert sorted(tmp_path.iterdir()) == before


def test_command_reads_the_named_env_file(tmp_path: Path) -> None:
    env = {**ENV, "UI_HOST": "agents-k3s.example.com"}
    (tmp_path / ".env.k3s").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    (tmp_path / APP_KEY_FILE).write_text("key")
    out = tmp_path / "out"

    assert main([str(tmp_path), str(out), "--env-file", ".env.k3s"]) == 0
    assert (
        "OH_ALLOWED_HOSTS=agents-k3s.example.com\n" in (out / "canvas.env").read_text()
    )


def test_error_names_the_env_file_used(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(tmp_path), "--env-file", ".env.k3s"]) == 1
    assert "Missing in .env.k3s" in capsys.readouterr().err


NOTION_ENV = {
    **ENV,
    "NOTION_TOKEN": "ntn_1",
    "NOTION_DATABASE_ID": "db",
    "NOTION_VIEW_ID": "view",
}


def test_notion_file_exists_only_when_notion_is_set_up() -> None:
    assert "notion.env" not in render_files(ENV)
    assert "notion.env" not in render_files({**ENV, "NOTION_TOKEN": ""})
    assert "notion.env" in render_files(NOTION_ENV)


def test_notion_service_works_on_the_first_repository() -> None:
    env = {**NOTION_ENV, "GITHUB_REPOSITORIES": "hexrepo, aipet"}

    assert render_files(env)["notion.env"] == (
        "NOTION_TOKEN=ntn_1\nNOTION_DATABASE_ID=db\nNOTION_VIEW_ID=view\n"
        f"TASK_REPOSITORY=hexrepo\nUI_HOST={ENV['UI_HOST']}\n"
    )


def test_notion_token_is_in_no_other_file() -> None:
    files = render_files(NOTION_ENV)

    assert [name for name, text in files.items() if "ntn_1" in text] == ["notion.env"]


@pytest.mark.parametrize("missing", NOTION)
def test_notion_needs_all_its_settings(tmp_path: Path, missing: str) -> None:
    key = tmp_path / APP_KEY_FILE
    key.write_text("key")

    with pytest.raises(SettingsError, match=missing):
        write_staging({**NOTION_ENV, missing: ""}, key, tmp_path / "out")


def test_notion_values_are_checked_too(tmp_path: Path) -> None:
    key = tmp_path / APP_KEY_FILE
    key.write_text("key")

    with pytest.raises(SettingsError, match="NOTION_TOKEN"):
        write_staging({**NOTION_ENV, "NOTION_TOKEN": "a b"}, key, tmp_path / "out")


ROAM_ENV = {
    **{name: f"value-{name.lower()}" for name in required_names({}, "roam")},
    "ALLOWED_EMAIL": "me@example.com,them@example.com",
}


def test_openhands_is_the_default_service() -> None:
    assert required_names(ENV) == REQUIRED
    assert render_files(ENV) == render_files(ENV, "openhands")


def test_roam_gets_a_claude_key_instead_of_the_openhands_key() -> None:
    files = render_files(ROAM_ENV, "roam")

    assert "LOCAL_BACKEND_API_KEY" not in ROAM_ENV
    assert "canvas.env" not in files
    # Only the first person allowed in is the owner
    assert files["roam.env"] == (
        "ANTHROPIC_API_KEY=value-anthropic_api_key\nOWNER_EMAIL=me@example.com\n"
    )
    assert [n for n, text in files.items() if "anthropic" in text] == ["roam.env"]


def test_roam_needs_a_claude_key(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    env = {**ROAM_ENV, "ANTHROPIC_API_KEY": ""}
    (tmp_path / ".env.roam").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    (tmp_path / APP_KEY_FILE).write_text("key")
    args = [str(tmp_path), "--env-file", ".env.roam", "--service", "roam"]

    assert main(args) == 1
    assert "Missing in .env.roam: ANTHROPIC_API_KEY" in capsys.readouterr().err


ROAM_NOTION_ENV = {**ROAM_ENV, **{name: NOTION_ENV[name] for name in NOTION}}


def test_roam_can_have_notion_too() -> None:
    files = render_files(ROAM_NOTION_ENV, "roam")

    names = [line.split("=")[0] for line in files["notion.env"].splitlines()]
    assert names == [*NOTION, "TASK_REPOSITORY", "UI_HOST"]
    assert [name for name, text in files.items() if "ntn_1" in text] == ["notion.env"]
    assert "notion.env" not in render_files(ROAM_ENV, "roam")
    assert set(NOTION) <= set(required_names({"NOTION_TOKEN": "x"}, "roam"))


APPROVER_ENV = {
    **ENV,
    **{name: f"value-{name.lower()}" for name in (*NOTION, *APPROVER)},
    "GITHUB_REPOSITORIES": "hexrepo,aipet",
}


def test_the_approver_only_reaches_the_repository_with_tasks() -> None:
    files = render_files(APPROVER_ENV)

    assert "TASK_REPOSITORY=hexrepo\n" in files["approver.env"]
    others = "".join(text for name, text in files.items() if name != "approver.env")
    assert "approver" not in others
    assert "approver.env" not in render_files(ENV)


@pytest.mark.parametrize("missing", [APPROVER[2], NOTION[0], APPROVER_KEY_FILE])
def test_the_approver_needs_all_its_settings(tmp_path: Path, missing: str) -> None:
    for name in {APP_KEY_FILE, APPROVER_KEY_FILE} - {missing}:
        (tmp_path / name).write_text("key")
    env = {name: value for name, value in APPROVER_ENV.items() if name != missing}

    with pytest.raises(SettingsError, match=missing):
        write_staging(env, tmp_path / APP_KEY_FILE, tmp_path / "out")
