"""Local checks that do not change publishers."""

from __future__ import annotations

import shutil
import stat
from pathlib import Path

from lupaxa.pypi_publisher_manager.browser import profile_dir
from lupaxa.pypi_publisher_manager.config import Settings
from lupaxa.pypi_publisher_manager.discover import detect_workflows, discover_project
from lupaxa.pypi_publisher_manager.models import OperationResult
from lupaxa.pypi_publisher_manager.registry import RegistryClient


def doctor(settings: Settings, clients: dict[str, RegistryClient], *, project: Path | None) -> list[OperationResult]:
    """Report authentication, browser, git, and configuration health."""
    results: list[OperationResult] = []
    results.append(_browser_dependency())
    for name in settings.registries:
        results.extend(_profile(name))
        client = clients.get(name)
        if client is None:
            results.append(OperationResult("Missing", name, "", "no client configured"))
            continue
        try:
            current = client.status()
        except Exception as exc:
            results.append(OperationResult("Failed", name, "", f"status check failed: {exc}"))
            continue
        if current.authenticated:
            organisations = ", ".join(current.organisations) or "(none)"
            results.append(OperationResult("Active", name, "", f"authenticated as {current.username}; organisations: {organisations}"))
        elif current.expired:
            results.append(OperationResult("Failed", name, "", "session expired"))
        else:
            results.append(OperationResult("Missing", name, "", current.detail or "not authenticated"))
        try:
            capabilities = client.capabilities()
        except Exception as exc:
            results.append(OperationResult("Unverified", name, "", f"capabilities unavailable: {exc}"))
        else:
            edit = "direct edit" if capabilities.direct_edit else "replacement"
            results.append(OperationResult("Active", name, "", f"GitHub Actions via {edit}; organisation publishing {'available' if capabilities.organisation_publishing else 'unavailable'}"))
    results.append(OperationResult("Active" if shutil.which("git") else "Missing", "", "", "git available" if shutil.which("git") else "git is not on PATH"))
    if project is not None:
        found = discover_project(project)
        if found is None:
            results.append(OperationResult("Missing", "", "", f"no package metadata in {project}"))
        else:
            workflows = detect_workflows(project)
            names = ", ".join(item.filename for item in workflows) or "(none)"
            owner = found.owner or "(unavailable)"
            results.append(OperationResult("Active", "", found.package, f"repository {owner}/{found.repository or '(unavailable)'}; workflows {names}"))
            if found.ambiguous_owner:
                results.append(OperationResult("Conflict", "", found.package, "repository ownership is ambiguous across remotes"))
            if workflows and not any(item.oidc for item in workflows):
                results.append(OperationResult("Missing", "", found.package, "publishing workflow has no id-token: write permission"))
    results.append(OperationResult("Active", "", "", f"configuration source {settings.source}; format {settings.output_format}; browser {settings.browser}"))
    return results


def _browser_dependency() -> OperationResult:
    try:
        import playwright  # noqa: F401
    except ImportError:
        return OperationResult("Missing", "", "", "Playwright is not installed; browser commands need the browser extra")
    return OperationResult("Active", "", "", "Playwright is installed")


def _profile(registry: str) -> list[OperationResult]:
    path = profile_dir(registry)
    mode = stat.S_IMODE(path.stat().st_mode)
    if mode & 0o077:
        return [OperationResult("Failed", registry, "", f"browser profile {path} is not private ({oct(mode)})")]
    return [OperationResult("Active", registry, "", f"browser profile {path} mode {oct(mode)}")]
