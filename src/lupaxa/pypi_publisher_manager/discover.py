"""Read a local checkout without changing it."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from lupaxa.pypi_publisher_manager.errors import ValidationFailure
from lupaxa.pypi_publisher_manager.normalise import normalise_package_name

_GITHUB_HTTPS = re.compile(r"^https?://(?:[^@/]+@)?github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?$")
_GITHUB_SSH = re.compile(r"^(?:ssh://)?git@github\.com[:/](?P<owner>[^/]+)/(?P<repo>[^/]+?)(?:\.git)?/?$")
_PUBLISH_ACTION = "pypa/gh-action-pypi-publish"
_ID_TOKEN = re.compile(r"(?m)^[ \t]*id-token:[ \t]*write\b")
_REPOSITORY_URL = re.compile(r"(?m)repository-url:[ \t]*['\"]?(\S+)")
_NAME = re.compile(r"(?m)^name\s*=\s*['\"]([^'\"]+)['\"]")


@dataclass(frozen=True)
class GitRemote:
    """A GitHub repository named by a remote URL."""

    name: str
    owner: str
    repository: str
    url: str


@dataclass(frozen=True)
class WorkflowFile:
    """A GitHub Actions workflow that publishes with Trusted Publishing."""

    filename: str
    path: str
    registries: tuple[str, ...]
    environment: str | None
    oidc: bool
    environment_unresolved: bool = False


@dataclass
class LocalProject:
    """Facts discovered from one working tree or supplied explicitly."""

    package: str
    owner: str | None
    repository: str | None
    path: Path | None = None
    remotes: tuple[GitRemote, ...] = ()
    workflows: tuple[WorkflowFile, ...] = ()
    ambiguous_owner: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)


def parse_github_remote(url: str) -> tuple[str, str] | None:
    """Return the GitHub owner and repository from an HTTPS or SSH remote URL."""
    cleaned = url.strip()
    match = _GITHUB_HTTPS.match(cleaned) or _GITHUB_SSH.match(cleaned)
    if match is None:
        return None
    owner = match.group("owner")
    repository = match.group("repo")
    if owner.endswith(".git") or not owner or not repository:
        return None
    return owner, repository


def parse_remote_listing(text: str) -> tuple[GitRemote, ...]:
    """Parse `git remote -v` output. Fetch and push lines for the same URL collapse."""
    found: dict[tuple[str, str, str], GitRemote] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        parsed = parse_github_remote(parts[1])
        if parsed is None:
            continue
        owner, repository = parsed
        found[(parts[0], owner, repository)] = GitRemote(parts[0], owner, repository, parts[1])
    return tuple(found.values())


def detect_package_name(root: Path) -> str | None:
    """Read a distribution name from pyproject.toml, setup.cfg, or setup.py."""
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        name = _project_name_from_pyproject(pyproject.read_text(encoding="utf-8"))
        if name:
            return normalise_package_name(name)
    setup_cfg = root / "setup.cfg"
    if setup_cfg.is_file():
        match = re.search(r"(?ms)^\[metadata\].*?^name\s*=\s*(\S+)", setup_cfg.read_text(encoding="utf-8"))
        if match:
            return normalise_package_name(match.group(1))
    setup_py = root / "setup.py"
    if setup_py.is_file():
        match = re.search(r"""name\s*=\s*['"]([^'"]+)['"]""", setup_py.read_text(encoding="utf-8"))
        if match:
            return normalise_package_name(match.group(1))
    return None


def _project_name_from_pyproject(text: str) -> str | None:
    try:
        import tomllib
    except ModuleNotFoundError:
        return None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        match = _NAME.search(text)
        return match.group(1) if match else None
    project = data.get("project")
    if isinstance(project, dict) and isinstance(project.get("name"), str):
        return str(project["name"])
    return None


def detect_workflows(root: Path) -> tuple[WorkflowFile, ...]:
    """Find publishing workflows and the environment and OIDC permission each publishing job declares."""
    directory = root / ".github" / "workflows"
    if not directory.is_dir():
        return ()
    found: list[WorkflowFile] = []
    for path in sorted(directory.iterdir()):
        if path.suffix not in {".yml", ".yaml"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if _PUBLISH_ACTION not in text:
            continue
        found.extend(_workflows_from_text(path.name, str(path), text))
    return tuple(found)


def _workflows_from_text(filename: str, path: str, text: str) -> tuple[WorkflowFile, ...]:
    oidc = bool(_ID_TOKEN.search(text))
    try:
        import yaml

        loaded = yaml.safe_load(text)
    except Exception:
        loaded = None
    jobs = loaded.get("jobs") if isinstance(loaded, dict) else None
    if not isinstance(jobs, dict):
        return (WorkflowFile(filename, path, _registries_from_workflow(text), None, oidc, False),)
    found: list[WorkflowFile] = []
    for job in jobs.values():
        if not isinstance(job, dict) or not _job_publishes(job):
            continue
        environment, unresolved = _job_environment(job)
        found.append(WorkflowFile(filename, path, _registries_from_job(job), environment, oidc or _job_oidc(job), unresolved))
    return tuple(found) or (WorkflowFile(filename, path, _registries_from_workflow(text), None, oidc, False),)


def _job_publishes(job: dict[str, object]) -> bool:
    steps = job.get("steps")
    if not isinstance(steps, list):
        return False
    return any(isinstance(step, dict) and _PUBLISH_ACTION in str(step.get("uses") or "") for step in steps)


def _job_environment(job: dict[str, object]) -> tuple[str | None, bool]:
    """Return a concrete environment name, or unresolved when the workflow uses an expression."""
    environment = job.get("environment")
    if environment is None:
        return None, False
    if isinstance(environment, str):
        name = environment.strip()
        return (None, True) if not name or "${{" in name else (name, False)
    if isinstance(environment, dict):
        mapped = environment.get("name")
        if not isinstance(mapped, str) or not mapped.strip() or "${{" in mapped:
            return None, True
        return mapped.strip(), False
    return None, True


def _job_oidc(job: dict[str, object]) -> bool:
    permissions = job.get("permissions")
    return isinstance(permissions, dict) and permissions.get("id-token") == "write"


def _registries_from_job(job: dict[str, object]) -> tuple[str, ...]:
    steps = job.get("steps")
    urls: list[str] = []
    if isinstance(steps, list):
        for step in steps:
            if not isinstance(step, dict):
                continue
            options = step.get("with")
            if isinstance(options, dict) and options.get("repository-url"):
                urls.append(str(options["repository-url"]))
    return _registries_from_urls(urls)


def select_publishing_workflow(
    workflows: tuple[WorkflowFile, ...],
    registry: str,
    *,
    filename: str | None,
    environment: str | None,
    no_environment: bool,
    configured_workflow: str | None,
    configured_environment: str | None,
) -> tuple[str, str | None]:
    """Choose the workflow file and environment. There is no built-in workflow name."""
    matches = [item for item in workflows if registry in item.registries]
    if filename:
        named = [item for item in matches if item.filename == filename]
        matches = named or []
        if not named:
            return filename, None if no_environment else _blank(environment)
    if len({item.filename for item in matches}) > 1:
        raise ValidationFailure(f"{registry}: more than one publishing workflow; pass --workflow")
    environments = {item.environment for item in matches}
    if len(matches) > 1 and not no_environment and environment is None and len(environments) > 1:
        raise ValidationFailure(f"{registry}: publishing jobs declare different environments; pass --environment or --no-environment")
    if matches:
        item = matches[0]
        if item.environment_unresolved and environment is None and not no_environment:
            raise ValidationFailure(f"{item.filename}: environment is an expression; pass --environment or --no-environment")
        if no_environment:
            return item.filename, None
        if environment is not None:
            return item.filename, _blank(environment)
        return item.filename, item.environment
    chosen = filename or configured_workflow or ""
    if not chosen:
        raise ValidationFailure("workflow filename is required; pass --workflow or add a publishing workflow to the checkout")
    if no_environment:
        return chosen, None
    return chosen, _blank(environment) if environment is not None else _blank(configured_environment)


def _blank(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


def _registries_from_workflow(text: str) -> tuple[str, ...]:
    return _registries_from_urls(_REPOSITORY_URL.findall(text))


def _registries_from_urls(urls: list[str]) -> tuple[str, ...]:
    if not urls:
        return ("pypi",)
    names: list[str] = []
    for url in urls:
        registry = _registry_for_host(urlparse(url).hostname)
        if registry and registry not in names:
            names.append(registry)
    return tuple(names) or ("pypi",)


def _registry_for_host(hostname: str | None) -> str | None:
    """Map a parsed repository-url host to a registry. The path is ignored."""
    host = (hostname or "").lower().rstrip(".")
    if host == "test.pypi.org":
        return "testpypi"
    if host in {"pypi.org", "upload.pypi.org"}:
        return "pypi"
    return None


def git_remote_text(root: Path) -> str:
    """Return `git remote -v` output, or an empty string when git is unavailable."""
    try:
        completed = subprocess.run(["git", "-C", str(root), "remote", "-v"], check=False, capture_output=True, text=True)
    except OSError:
        return ""
    if completed.returncode != 0:
        return ""
    return completed.stdout


def discover_project(root: Path) -> LocalProject | None:
    """Read one repository. Returns None when no package name can be found."""
    package = detect_package_name(root)
    if package is None:
        return None
    remotes = parse_remote_listing(git_remote_text(root))
    owners = {(remote.owner, remote.repository) for remote in remotes}
    owner = remotes[0].owner if remotes else None
    repository = remotes[0].repository if remotes else None
    notes: list[str] = []
    if package.replace("-", "") != (repository or "").replace("-", "").lower() and repository:
        notes.append(f"package name {package} differs from repository {repository}")
    return LocalProject(package, owner, repository, root, remotes, detect_workflows(root), ambiguous_owner=len(owners) > 1, notes=tuple(notes))


def discover_tree(roots: list[Path], *, recursive: bool, include: tuple[str, ...] = (), exclude: tuple[str, ...] = ()) -> list[LocalProject]:
    """Discover projects at the given paths, optionally walking child directories."""
    import fnmatch

    projects: list[LocalProject] = []
    seen: set[Path] = set()
    for root in roots:
        candidates = [root]
        if recursive and root.is_dir():
            candidates = [path.parent for path in root.rglob("pyproject.toml")]
            candidates.extend(path.parent for path in root.rglob("setup.cfg"))
            candidates.extend(path.parent for path in root.rglob("setup.py"))
        for candidate in candidates:
            resolved = candidate.resolve()
            if resolved in seen or not candidate.is_dir():
                continue
            relative = str(candidate)
            if include and not any(fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(candidate.name, pattern) for pattern in include):
                continue
            if exclude and any(fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(candidate.name, pattern) for pattern in exclude):
                continue
            seen.add(resolved)
            project = discover_project(candidate)
            if project is not None:
                projects.append(project)
    return projects
