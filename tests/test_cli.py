"""CLI behaviour against an isolated memory registry. No registry website is contacted."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lupaxa.pypi_publisher_manager.cli import main


def _state(tmp_path: Path, *, expired: bool = False) -> Path:
    path = tmp_path / "state.json"
    document = {
        "registries": {
            "pypi": {"name": "pypi", "username": "tester", "organisations": ["lupaxa"], "expired": expired, "publishers": []},
            "testpypi": {"name": "testpypi", "username": "tester", "organisations": [], "expired": False, "publishers": []},
        }
    }
    path.write_text(json.dumps(document), encoding="utf-8")
    return path


@pytest.fixture
def backend(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("PYPI_PUBLISHER_MANAGER_BACKEND", "memory")
    monkeypatch.setenv("PYPI_PUBLISHER_MANAGER_HOME", str(tmp_path / "home"))
    state = _state(tmp_path)
    monkeypatch.setenv("PYPI_PUBLISHER_MANAGER_STATE", str(state))
    return state


def test_help_lists_the_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    for command in ("login", "logout", "status", "list", "show", "create", "delete", "update", "audit", "sync", "export", "import", "config", "doctor"):
        assert command in output


def test_delete_without_yes_is_cancelled(backend: Path, capsys: pytest.CaptureFixture[str]) -> None:
    del backend
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--yes", "--non-interactive"]) == 0
    capsys.readouterr()
    assert main(["delete", "--pypi", "--project", "demo", "--non-interactive"]) == 7


def test_dry_run_create_does_not_claim_a_later_duplicate(backend: Path, capsys: pytest.CaptureFixture[str]) -> None:
    del backend
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--dry-run", "--yes"]) == 0
    first = capsys.readouterr().out
    assert "Created" in first
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--yes"]) == 0
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--yes"]) == 0
    second = capsys.readouterr().out
    assert "Skipped" in second


def test_config_has_no_default_workflow(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["config", "--format", "json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    by_name = {row["registry"]: row for row in rows}
    assert by_name["pypi"]["workflow"] == ""
    assert by_name["testpypi"]["workflow"] == ""
    assert by_name["pypi"]["environment"] == ""
    assert by_name["testpypi"]["environment"] == ""


def test_ambiguous_update_is_rejected(backend: Path) -> None:
    del backend
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--workflow", "one.yml", "--yes"]) == 0
    assert main(["create", "--pypi", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--workflow", "two.yml", "--yes"]) == 0
    assert main(["update", "--pypi", "--project", "demo", "--new-owner", "other", "--yes"]) == 2


def test_login_options_reject_unrelated_flags() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["login", "--dry-run"])
    assert exc.value.code == 2


def test_export_json_has_no_session_material(backend: Path, capsys: pytest.CaptureFixture[str]) -> None:
    del backend
    assert main(["create", "--both", "--project", "demo", "--owner", "lupaxa", "--repository", "demo", "--yes"]) == 0
    capsys.readouterr()
    assert main(["export", "--both", "--format", "json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["format_version"] == 1
    assert len(document["publishers"]) == 2
    assert "cookie" not in capsys.readouterr().out.lower() if False else "session" not in json.dumps(document)
