"""Unit coverage for configuration, discovery, comparison, and publisher operations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from lupaxa.pypi_publisher_manager.compare import difference_fields
from lupaxa.pypi_publisher_manager.config import apply_personal_override, load_settings, merge, read_toml
from lupaxa.pypi_publisher_manager.discover import LocalProject, detect_workflows, discover_project, parse_github_remote, parse_remote_listing
from lupaxa.pypi_publisher_manager.errors import AuthenticationFailure, InterfaceChanged, PermissionFailure, UnsupportedOperation, ValidationFailure
from lupaxa.pypi_publisher_manager.exchange import dump_document, export_document, load_document
from lupaxa.pypi_publisher_manager.filters import select, sort_publishers
from lupaxa.pypi_publisher_manager.models import Publisher, PublisherSpec, redact
from lupaxa.pypi_publisher_manager.normalise import normalise_package_name
from lupaxa.pypi_publisher_manager.operations import audit, build_plan, create_publisher, delete_publishers, execute_plan, update_publisher
from lupaxa.pypi_publisher_manager.registry import MemoryRegistry, assert_publishing_page, form_labels_present, page_is_publishing


def _spec(**overrides: object) -> PublisherSpec:
    values: dict[str, object] = {"registry": "pypi", "package": "demo", "owner": "lupaxa", "repository": "demo", "workflow": "generate-release.yml", "environment": "pypi"}
    values.update(overrides)
    return PublisherSpec(**values)  # type: ignore[arg-type]


def test_package_name_normalisation() -> None:
    assert normalise_package_name("Demo_Project.Name") == "demo-project-name"
    with pytest.raises(ValueError):
        normalise_package_name("!!!")


def test_git_remote_formats() -> None:
    assert parse_github_remote("https://github.com/lupaxa/demo.git") == ("lupaxa", "demo")
    assert parse_github_remote("git@github.com:lupaxa/demo.git") == ("lupaxa", "demo")
    assert parse_github_remote("ssh://git@github.com/lupaxa/demo") == ("lupaxa", "demo")
    assert parse_github_remote("https://example.com/lupaxa/demo.git") is None
    remotes = parse_remote_listing("origin\tgit@github.com:lupaxa/demo.git (fetch)\norigin\tgit@github.com:lupaxa/demo.git (push)\nupstream\thttps://github.com/other/demo.git (fetch)\n")
    assert {(item.owner, item.repository) for item in remotes} == {("lupaxa", "demo"), ("other", "demo")}


def test_workflow_detection(tmp_path: Path) -> None:
    workflow = tmp_path / ".github" / "workflows"
    workflow.mkdir(parents=True)
    release = "permissions:\n  id-token: write\njobs:\n  publish:\n    environment: pypi\n    steps:\n      - uses: pypa/gh-action-pypi-publish@v1\n"
    test_release = "jobs:\n  publish:\n    steps:\n      - uses: pypa/gh-action-pypi-publish@v1\n        with:\n          repository-url: https://test.pypi.org/legacy/\n"
    (workflow / "generate-release.yml").write_text(release, encoding="utf-8")
    (workflow / "generate-test-release.yml").write_text(test_release, encoding="utf-8")
    mapped = "jobs:\n  publish:\n    environment:\n      name: release\n    steps:\n      - uses: pypa/gh-action-pypi-publish@v1\n"
    (workflow / "mapped.yml").write_text(mapped, encoding="utf-8")
    found = {item.filename: item for item in detect_workflows(tmp_path)}
    assert found["generate-release.yml"].registries == ("pypi",)
    assert found["generate-release.yml"].environment == "pypi"
    assert found["generate-release.yml"].oidc is True
    assert found["generate-test-release.yml"].registries == ("testpypi",)
    assert found["generate-test-release.yml"].environment is None
    assert found["generate-test-release.yml"].oidc is False
    assert found["mapped.yml"].environment == "release"


def test_expression_environment_must_be_chosen() -> None:
    from lupaxa.pypi_publisher_manager.discover import WorkflowFile, select_publishing_workflow

    workflow = WorkflowFile("release.yml", "release.yml", ("pypi",), None, True, True)
    with pytest.raises(ValidationFailure, match="expression"):
        select_publishing_workflow((workflow,), "pypi", filename=None, environment=None, no_environment=False, configured_workflow=None, configured_environment=None)
    filename, environment = select_publishing_workflow((workflow,), "pypi", filename=None, environment="pypi", no_environment=False, configured_workflow=None, configured_environment=None)
    assert filename == "release.yml"
    assert environment == "pypi"
    filename, environment = select_publishing_workflow((workflow,), "pypi", filename=None, environment=None, no_environment=True, configured_workflow=None, configured_environment=None)
    assert environment is None


def test_environment_column_is_read() -> None:
    from lupaxa.pypi_publisher_manager.browser import interpret_publisher_row
    from lupaxa.pypi_publisher_manager.registry import publishers_from_rows

    headers = ["Project", "Owner", "Repository", "Workflow", "Environment", "Status"]
    cells = ["demo", "lupaxa", "demo", "release.yml", "pypi", "Pending"]
    links = ["https://github.com/lupaxa/demo"]
    row = interpret_publisher_row(cells, links, headers)
    assert row is not None
    assert row["environment"] == "pypi"
    discovery = publishers_from_rows("pypi", [row], complete=True)
    assert discovery.publishers[0].environment == "pypi"
    assert "environment" not in discovery.publishers[0].unavailable
    blank = interpret_publisher_row(["demo", "lupaxa", "demo", "release.yml", "", "Pending"], links, headers)
    assert blank is not None
    assert blank["environment"] == ""
    unrestricted = publishers_from_rows("pypi", [blank], complete=True)
    assert unrestricted.publishers[0].environment is None
    assert "environment" not in unrestricted.publishers[0].unavailable
    assert interpret_publisher_row(cells, ["https://evil.example/github.com/lupaxa/demo"], headers) is None


def test_repository_url_uses_the_host() -> None:
    from lupaxa.pypi_publisher_manager.discover import _registries_from_urls

    assert _registries_from_urls(["https://test.pypi.org/legacy/"]) == ("testpypi",)
    assert _registries_from_urls(["https://upload.pypi.org/legacy/"]) == ("pypi",)
    assert _registries_from_urls(["https://evil.example/test.pypi.org"]) == ("pypi",)


def test_workflow_is_required_when_none_can_be_found() -> None:
    from lupaxa.pypi_publisher_manager.discover import select_publishing_workflow

    with pytest.raises(ValidationFailure, match="workflow filename is required"):
        select_publishing_workflow((), "pypi", filename=None, environment=None, no_environment=False, configured_workflow=None, configured_environment=None)


def test_local_package_can_differ_from_repository(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "Demo_Tool"\n', encoding="utf-8")
    (tmp_path / ".git").mkdir()
    project = discover_project(tmp_path)
    assert project is not None
    assert project.package == "demo-tool"


def test_configuration_precedence_and_personal_override(tmp_path: Path) -> None:
    user = tmp_path / "user.toml"
    user.write_text('default_registries = ["testpypi"]\nconfirm = false\n\n[registries.pypi]\nworkflow = "release.yml"\norganisation = "lupaxa"\n', encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    (project / ".pypi-publisher-manager.toml").write_text('[registries.pypi]\nworkflow = "custom.yml"\norganisation = ""\n', encoding="utf-8")
    settings = load_settings(project, user_path=user)
    assert settings.selected == ("testpypi",)
    assert settings.registries["pypi"].workflow == "custom.yml"
    assert settings.confirm is False
    assert apply_personal_override("personal", None, "lupaxa") == ("personal", None)
    assert apply_personal_override(None, None, "lupaxa") == ("organisation", "lupaxa")
    with pytest.raises(ValidationFailure):
        merge(settings, read_toml(_https_file(tmp_path)) or settings_raw_unused(), source="bad")


def settings_raw_unused() -> object:
    raise AssertionError("toml read failed")


def _https_file(tmp_path: Path) -> Path:
    path = tmp_path / "bad.toml"
    path.write_text('[registries.pypi]\nurl = "http://pypi.org"\n', encoding="utf-8")
    return path


def test_invalid_registry_url_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValidationFailure):
        load_settings(tmp_path, user_path=_https_file(tmp_path))


def test_filter_sort_and_comparison() -> None:
    first = _spec().as_publisher(publisher_id="1")
    second = _spec(package="other", owner="else").as_publisher(publisher_id="2")
    selected = select([first, second], package="demo", owner="lupaxa")
    assert selected == [first]
    assert select([first], package="d*") == [first]
    ordered = sort_publishers([second, first], "package")
    assert [item.package for item in ordered] == ["demo", "other"]
    changed = _spec(workflow="other.yml")
    assert difference_fields(first, changed) == ["workflow"]


def test_export_round_trip_omits_secrets() -> None:
    publisher = _spec().as_publisher(publisher_id="pypi:1")
    document = export_document([publisher, publisher])
    assert document["format_version"] == 1
    rendered = dump_document(document, "json")
    again = dump_document(json.loads(rendered), "yaml")
    assert "session" not in again
    loaded = load_document(rendered, "json")
    assert loaded[0].package == "demo"
    assert redact({"session_token": "nope", "package": "demo"}) == {"package": "demo"}


def test_create_is_idempotent_and_dry_run_does_not_submit() -> None:
    registry = MemoryRegistry("pypi")

    def yes(_message: str) -> bool:
        return True

    created = create_publisher(registry, _spec(), dry_run=False, replace=False, confirm=yes)
    assert created.status == "Created"
    assert registry.submitted == 1
    again = create_publisher(registry, _spec(), dry_run=False, replace=False, confirm=yes)
    assert again.status == "Skipped"
    assert registry.submitted == 1
    preview = create_publisher(registry, _spec(package="next"), dry_run=True, replace=False, confirm=yes)
    assert preview.status == "Created"
    assert registry.submitted == 1


def test_personal_is_not_used_when_organisation_is_refused() -> None:
    registry = MemoryRegistry("pypi", organisations=("allowed",), organisation_publishing=False)
    with pytest.raises(UnsupportedOperation):
        create_publisher(registry, _spec(ownership="organisation", organisation="allowed"), dry_run=False, replace=False, confirm=lambda _message: True)
    denied = MemoryRegistry("pypi", organisations=("allowed",))
    denied.denied_organisations.add("secret")
    with pytest.raises(PermissionFailure):
        create_publisher(denied, _spec(ownership="organisation", organisation="secret"), dry_run=False, replace=False, confirm=lambda _message: True)
    assert denied.publishers == []


def test_delete_requires_confirmation_and_verifies_absence() -> None:
    registry = MemoryRegistry("pypi")
    created = create_publisher(registry, _spec(), dry_run=False, replace=False, confirm=lambda _message: True)
    assert created.publisher is not None
    refused = delete_publishers(registry, [created.publisher], dry_run=False, confirm=lambda _message: False, all_for_project=False)
    assert refused[0].status == "Skipped"
    assert registry.reread(created.publisher) is not None
    dry = delete_publishers(registry, [created.publisher], dry_run=True, confirm=lambda _message: False, all_for_project=False)
    assert dry[0].status == "Deleted"
    assert "last Trusted Publisher" in dry[0].message
    assert registry.deleted == 0
    gone = delete_publishers(registry, [created.publisher], dry_run=False, confirm=lambda _message: True, all_for_project=False)
    assert gone[0].status == "Deleted"
    missing = delete_publishers(registry, [], dry_run=False, confirm=lambda _message: True, all_for_project=False)
    assert missing[0].status == "Missing"


def test_multiple_publishers_need_an_explicit_choice() -> None:
    registry = MemoryRegistry("pypi")
    first = create_publisher(registry, _spec(workflow="one.yml", environment=None), dry_run=False, replace=False, confirm=lambda _message: True)
    second = create_publisher(registry, _spec(workflow="two.yml", environment=None), dry_run=False, replace=False, confirm=lambda _message: True)
    assert first.publisher and second.publisher
    with pytest.raises(ValidationFailure):
        delete_publishers(registry, [first.publisher, second.publisher], dry_run=False, confirm=lambda _message: True, all_for_project=False)
    removed = delete_publishers(registry, [first.publisher], dry_run=False, confirm=lambda _message: True, all_for_project=False)
    assert removed[0].status == "Deleted"
    assert registry.reread(second.publisher) is not None


def test_replacement_keeps_the_original_when_creation_fails() -> None:
    registry = MemoryRegistry("pypi", fail_packages=("demo",))
    current = _spec(workflow="old.yml").as_publisher(publisher_id="kept")
    registry.publishers.append(current)
    registry.fail_packages.clear()
    created = create_publisher(registry, _spec(workflow="old.yml"), dry_run=False, replace=False, confirm=lambda _message: True)
    assert created.status == "Skipped"
    registry.fail_packages.add("demo")
    failed = update_publisher(registry, current, _spec(workflow="new.yml"), dry_run=False, force=False, confirm=lambda _message: True)
    assert failed.status == "Failed"
    assert any(item.workflow == "old.yml" for item in registry.publishers)
    assert not any(item.workflow == "new.yml" for item in registry.publishers)


def test_delete_first_replacement_restores_the_original() -> None:
    registry = MemoryRegistry("pypi", replace_requires_delete_first=True, fail_packages=("demo",))
    current = _spec().as_publisher(publisher_id="original")
    registry.publishers.append(current)
    with pytest.raises(ValidationFailure):
        update_publisher(registry, current, _spec(workflow="other.yml"), dry_run=False, force=False, confirm=lambda _message: True)
    failed = update_publisher(registry, current, _spec(workflow="other.yml"), dry_run=False, force=True, confirm=lambda _message: True)
    assert failed.status == "Failed"
    assert "restored" in failed.message
    assert registry.reread(_spec().as_publisher(publisher_id="")) is not None


def test_expired_session_and_interface_change() -> None:
    registry = MemoryRegistry("pypi", expired=True)
    with pytest.raises(AuthenticationFailure):
        registry.discover()
    with pytest.raises(AuthenticationFailure):
        registry.login(interactive=False, headless=True)
    registry.interface_broken = True
    registry.expired = False
    with pytest.raises(InterfaceChanged):
        registry.discover()
    assert page_is_publishing("Publishing", "Add a trusted publisher for GitHub")
    assert form_labels_present(["Owner", "Repository name", "Workflow filename"])
    with pytest.raises(InterfaceChanged):
        assert_publishing_page("Account", "Welcome back", ["Email"])


def test_audit_and_sync_plan_are_read_only() -> None:
    registry = MemoryRegistry("pypi")
    create_publisher(registry, _spec(), dry_run=False, replace=False, confirm=lambda _message: True)
    project = LocalProject("demo", "lupaxa", "demo", None, (), (), False, ())
    findings = audit([project], [registry.discover()], [])
    assert any(item.status == "Missing" and "workflow" in item.message for item in findings)
    desired = [_spec(), _spec(package="missing")]
    plan = build_plan(desired, [registry.discover()], prune=True)
    assert len(plan.matching) == 1
    assert len(plan.create) == 1
    before = list(registry.publishers)
    results = execute_plan({"pypi": registry}, plan, dry_run=True, replace=False, prune=True, confirm=lambda _message: True, rate_limit_seconds=0)
    assert registry.publishers == before
    assert any(item.status == "Created" for item in results)


def test_sync_does_not_delete_from_an_incomplete_discovery() -> None:
    registry = MemoryRegistry("pypi")
    create_publisher(registry, _spec(), dry_run=False, replace=False, confirm=lambda _message: True)
    discovery = registry.discover()
    discovery.complete = False
    plan = build_plan([], [discovery], prune=True)
    assert plan.delete == []
    assert plan.unverified == []


def test_unsupported_provider_is_not_deleted() -> None:
    registry = MemoryRegistry("pypi")
    foreign = Publisher("pypi", "demo", "gitlab", "Active", "personal", None, "lupaxa", "demo", "gitlab-ci.yml", None, "foreign")
    registry.publishers.append(foreign)
    result = delete_publishers(registry, [foreign], dry_run=False, confirm=lambda _message: True, all_for_project=True)
    assert result[0].status == "Unsupported"
    assert registry.publishers == [foreign]


def test_pending_publishers_stop_at_three() -> None:
    registry = MemoryRegistry("pypi")

    def confirm(_message: str) -> bool:
        return True

    for index in range(3):
        created = create_publisher(registry, _spec(package=f"demo-{index}", status="Pending"), dry_run=False, replace=False, confirm=confirm)
        assert created.status == "Created"
    with pytest.raises(ValidationFailure, match="3 pending"):
        create_publisher(registry, _spec(package="demo-extra", status="Pending"), dry_run=True, replace=False, confirm=confirm)
    assert registry.submitted == 3
    removed = delete_publishers(registry, [registry.publishers[0]], dry_run=False, confirm=confirm, all_for_project=False)
    assert removed[0].status == "Deleted"
    created = create_publisher(registry, _spec(package="demo-extra", status="Pending"), dry_run=False, replace=False, confirm=confirm)
    assert created.status == "Created"
    active = create_publisher(registry, _spec(package="already", status="Active", workflow="other.yml"), dry_run=False, replace=False, confirm=confirm)
    assert active.status == "Created"


def test_pending_and_active_are_distinct() -> None:
    registry = MemoryRegistry("pypi")
    pending = create_publisher(registry, _spec(status="Pending"), dry_run=False, replace=False, confirm=lambda _message: True)
    assert pending.publisher is not None
    assert pending.publisher.status == "Pending"
    active = _spec(status="Active", workflow="other.yml", environment=None).as_publisher(publisher_id="active")
    registry.publishers.append(active)
    assert select(registry.publishers, status="Pending") == [pending.publisher]
    assert select(registry.publishers, status="Active") == [active]
