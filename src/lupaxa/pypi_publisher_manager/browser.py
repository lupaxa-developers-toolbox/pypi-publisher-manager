"""Playwright session for registry pages that have no management API.

The client fills only a form it has identified, and it stops when the page
does not match the Trusted Publisher screen. It never records passwords,
recovery codes, or session tokens in the values it returns.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from lupaxa.pypi_publisher_manager.config import BUILTIN_URLS
from lupaxa.pypi_publisher_manager.errors import AuthenticationFailure, InterfaceChanged, PermissionFailure, UnsupportedOperation
from lupaxa.pypi_publisher_manager.models import GITHUB_ACTIONS, AuthStatus, Capabilities, Discovery, Publisher, PublisherSpec
from lupaxa.pypi_publisher_manager.registry import assert_publishing_page, publishers_from_rows

_OWNER_LABELS = ("Owner", "GitHub owner", "Username / Organization")
_REPOSITORY_LABELS = ("Repository name", "Repository")
_WORKFLOW_LABELS = ("Workflow filename", "Workflow name", "Workflow")
_ENVIRONMENT_LABELS = ("Environment name", "Environment")
_ORG_PATHS = ("/manage/organization/{organisation}/publishing/", "/manage/org/{organisation}/publishing/")


def profile_dir(registry: str) -> Path:
    """Return the per-registry browser profile, creating it with mode 0700."""
    root = Path(os.environ.get("PYPI_PUBLISHER_MANAGER_HOME", Path.home() / ".local" / "share" / "pypi-publisher-manager"))
    path = root / "profiles" / registry
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    root.chmod(0o700)
    (root / "profiles").chmod(0o700)
    return path


class PlaywrightRegistry:
    """Drive the PyPI or TestPyPI publishing pages in a persistent browser profile."""

    def __init__(self, name: str, url: str | None = None, *, timeout_seconds: float = 120, retries: int = 1) -> None:
        self.name = name
        self.url = (url or BUILTIN_URLS.get(name) or "").rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        if not self.url.startswith("https://"):
            raise InterfaceChanged(f"{name}: refusing a registry that is not https")
        self._organisations: tuple[str, ...] = ()
        self._username: str | None = None

    def capabilities(self) -> Capabilities:
        return Capabilities(
            self.name,
            github_actions=True,
            organisation_publishing=True,
            pending_publishers=True,
            direct_edit=False,
            replace_requires_delete_first=False,
            extra=("browser-automation",),
        )

    def status(self) -> AuthStatus:
        with self._page(headless=True, interactive=False) as page:
            return self._read_status(page)

    def login(self, *, interactive: bool, headless: bool) -> AuthStatus:
        if headless and not self._profile_has_session():
            raise AuthenticationFailure(f"{self.name}: headless login needs an existing session; run login visibly once")
        with self._page(headless=headless, interactive=interactive) as page:
            page.goto(f"{self.url}/account/login/", wait_until="domcontentloaded")
            if interactive and not headless:
                page.wait_for_url("**/manage/**", timeout=self.timeout_seconds * 1000)
            return self._read_status(page)

    def logout(self) -> None:
        path = profile_dir(self.name)
        shutil.rmtree(path)
        path.mkdir(mode=0o700)
        path.chmod(0o700)

    def discover(self) -> Discovery:
        with self._page(headless=self._profile_has_session(), interactive=False) as page:
            self._require_identity(page)
            page.goto(f"{self.url}/manage/account/publishing/", wait_until="domcontentloaded")
            self._guard_page(page, require_form=False)
            rows, complete = self._rows(page)
            inaccessible = self._inaccessible(page)
            return publishers_from_rows(self.name, rows, complete=complete, inaccessible=inaccessible)

    def create(self, spec: PublisherSpec) -> Publisher:
        if spec.provider != GITHUB_ACTIONS:
            raise UnsupportedOperation(f"{self.name}: creating {spec.provider} publishers is not supported")
        with self._page(headless=self._profile_has_session(), interactive=False) as page:
            self._require_identity(page)
            self._open_form(page, spec)
            self._guard_page(page, require_form=True)
            self._fill(page, _OWNER_LABELS, spec.owner)
            self._fill(page, _REPOSITORY_LABELS, spec.repository)
            self._fill(page, _WORKFLOW_LABELS, spec.workflow)
            if spec.environment:
                self._fill(page, _ENVIRONMENT_LABELS, spec.environment)
            button = page.get_by_role("button", name="Add")
            if button.count() == 0:
                raise InterfaceChanged(f"{self.name}: the publishing form has no Add button; nothing was submitted")
            button.first.click()
            page.wait_for_load_state("domcontentloaded")
        created = spec.as_publisher(publisher_id=f"{self.name}:{spec.package}:{spec.owner}/{spec.repository}:{spec.workflow}")
        verified = self.reread(created)
        if verified is None:
            raise InterfaceChanged(f"{self.name}: {spec.package} was not present after submit")
        return verified

    def delete(self, publisher: Publisher) -> None:
        if publisher.provider != GITHUB_ACTIONS:
            raise UnsupportedOperation(f"{self.name}: refusing to delete unsupported provider {publisher.provider}")
        with self._page(headless=self._profile_has_session(), interactive=False) as page:
            self._require_identity(page)
            self._open_form(page, _spec_from_publisher(publisher))
            self._guard_page(page, require_form=False)
            row = self._matching_row(page, publisher)
            button = row.get_by_role("button", name="Delete")
            if button.count() == 0:
                button = row.get_by_role("button", name="Remove")
            if button.count() != 1:
                raise InterfaceChanged(f"{self.name}: no single delete control for {publisher.publisher_id}; nothing was submitted")
            button.click()
            confirm = page.get_by_role("button", name="Confirm")
            if confirm.count() == 1:
                confirm.click()

    def reread(self, publisher: Publisher) -> Publisher | None:
        discovery = self.discover()
        for item in discovery.publishers:
            if item.same_configuration(publisher) or item.publisher_id == publisher.publisher_id:
                return item
        return None

    def _profile_has_session(self) -> bool:
        path = profile_dir(self.name)
        return any(path.iterdir())

    def _page(self, *, headless: bool, interactive: bool) -> _Browser:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise InterfaceChanged("Playwright is not installed. Install the browser extra: pip install 'lupaxa-pypi-publisher-manager[browser]', then run playwright install chromium") from exc
        return _Browser(sync_playwright, profile_dir(self.name), headless and not interactive, self.timeout_seconds, self.retries)

    def _read_status(self, page: Any) -> AuthStatus:
        page.goto(f"{self.url}/manage/account/", wait_until="domcontentloaded")
        body = page.inner_text("body")
        if "Log in" in body and "Your projects" not in body:
            self._username = None
            expired = "session" in body.lower() and "expired" in body.lower()
            return AuthStatus(self.name, False, None, (), expired, "not authenticated")
        username = _labelled_value(body, "Username")
        self._username = username
        self._organisations = tuple(_organisation_names(body))
        detail = "authenticated" if username else "identity unavailable"
        return AuthStatus(self.name, bool(username), username, self._organisations, False, detail)

    def _require_identity(self, page: Any) -> None:
        current = self._read_status(page)
        if current.expired:
            raise AuthenticationFailure(f"{self.name}: session expired")
        if not current.authenticated:
            raise AuthenticationFailure(f"{self.name}: authentication required")

    def _open_form(self, page: Any, spec: PublisherSpec) -> None:
        if spec.ownership == "organisation":
            if not spec.organisation:
                raise PermissionFailure(f"{self.name}: organisation name is required; personal ownership was not used")
            opened = False
            for template in _ORG_PATHS:
                target = f"{self.url}{template.format(organisation=spec.organisation)}"
                response = page.goto(target, wait_until="domcontentloaded")
                status = getattr(response, "status", 200)
                body = page.inner_text("body").lower()
                if status == 404 or "not found" in body:
                    continue
                if status in {401, 403} or "permission" in body or "not allowed" in body:
                    raise PermissionFailure(f"{self.name}: insufficient permission for organisation {spec.organisation}; personal ownership was not used")
                opened = True
                break
            if not opened:
                raise UnsupportedOperation(f"{self.name}: organisation publishing is not available; personal ownership was not used")
            return
        if spec.status == "Pending":
            page.goto(f"{self.url}/manage/account/publishing/", wait_until="domcontentloaded")
            return
        page.goto(f"{self.url}/manage/project/{spec.package}/settings/publishing/", wait_until="domcontentloaded")

    def _guard_page(self, page: Any, *, require_form: bool) -> None:
        title = page.title()
        body = page.inner_text("body")
        labels = [item.inner_text() for item in page.locator("label").all()]
        if require_form:
            assert_publishing_page(title, body, labels)
        elif "publish" not in body.lower():
            raise InterfaceChanged(f"{self.name}: publishing page was not recognised; no changes were submitted")

    def _fill(self, page: Any, labels: tuple[str, ...], value: str) -> None:
        for label in labels:
            locator = page.get_by_label(label, exact=False)
            if locator.count():
                locator.first.fill(value)
                return
        raise InterfaceChanged(f"{self.name}: publishing form has no field for {labels[0]}; nothing was submitted")

    def _rows(self, page: Any) -> tuple[list[dict[str, str]], bool]:
        extracted: list[dict[str, str]] = []
        headers = [cell.inner_text().strip() for cell in page.locator("table thead th").all()]
        for row in page.locator("table tbody tr").all():
            cells = [cell.inner_text().strip() for cell in row.locator("td").all()]
            links = [anchor.get_attribute("href") or "" for anchor in row.locator("a").all()]
            interpreted = interpret_publisher_row(cells, links, headers)
            if interpreted is None:
                return [], False
            extracted.append(interpreted)
        return extracted, True

    def _inaccessible(self, page: Any) -> list[str]:
        body = page.inner_text("body")
        if "do not have permission" in body.lower():
            return ["(permission denied)"]
        return []

    def _matching_row(self, page: Any, publisher: Publisher) -> Any:
        matches = []
        for row in page.locator("table tbody tr").all():
            text = row.inner_text()
            if publisher.owner not in text or publisher.repository not in text or publisher.workflow not in text:
                continue
            if publisher.environment and publisher.environment not in text:
                continue
            matches.append(row)
        if len(matches) != 1:
            raise InterfaceChanged(f"{self.name}: {len(matches)} rows matched {publisher.owner}/{publisher.repository}; nothing was submitted")
        return matches[0]


def _github_path(link: str) -> list[str]:
    """Return the path parts of a github.com link. Other hosts are ignored."""
    parsed = urlparse(link)
    if (parsed.hostname or "").lower().rstrip(".") != "github.com":
        return []
    return [part for part in parsed.path.split("/") if part]


def interpret_publisher_row(cells: list[str], links: list[str], headers: list[str] | None = None) -> dict[str, str] | None:
    """Map a publishing-table row onto publisher fields. Unknown layouts return None."""
    github = [(link, path) for link in links if len(path := _github_path(link)) >= 2]
    if not cells or not github:
        return None
    link, parts = github[0]
    labelled = {header.strip().lower(): cell for header, cell in zip(headers or [], cells, strict=False)}
    workflow = labelled.get("workflow filename") or labelled.get("workflow name") or labelled.get("workflow") or ""
    if not workflow:
        workflow = next((cell for cell in cells if cell.endswith(".yml") or cell.endswith(".yaml")), "")
    if not workflow:
        return None
    package = labelled.get("project") or labelled.get("package") or labelled.get("project name") or ""
    if not package:
        package = next((cell for cell in cells if cell and cell not in {parts[0], parts[1], workflow}), "")
    row = {
        "package": package,
        "provider": GITHUB_ACTIONS,
        "status": "Pending" if any(cell.lower() == "pending" for cell in cells) else "Active",
        "ownership": "organisation" if any(cell.lower().startswith("org") for cell in cells) else "personal",
        "owner": labelled.get("owner") or parts[0],
        "repository": (labelled.get("repository name") or labelled.get("repository") or parts[1]).removesuffix(".git"),
        "workflow": workflow,
        "repository_url": link,
    }
    if "environment name" in labelled or "environment" in labelled:
        row["environment"] = labelled.get("environment name", labelled.get("environment", "")).strip()
    return row


def _labelled_value(body: str, label: str) -> str | None:
    for line in body.splitlines():
        if line.strip().lower().startswith(label.lower()):
            value = line.split(":", 1)[-1].strip()
            if value and value.lower() != label.lower():
                return value
    return None


def _organisation_names(body: str) -> list[str]:
    names: list[str] = []
    collecting = False
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("organisations") or stripped.lower().startswith("organizations"):
            collecting = True
            continue
        if collecting and stripped:
            if stripped.endswith(":"):
                break
            names.append(stripped)
    return names


def _spec_from_publisher(publisher: Publisher) -> PublisherSpec:
    return PublisherSpec(
        publisher.registry,
        publisher.package,
        publisher.owner,
        publisher.repository,
        publisher.workflow,
        publisher.environment,
        publisher.ownership,
        publisher.organisation,
        publisher.provider,
        publisher.status,
    )


class _Browser:
    """Context manager around a persistent Chromium profile."""

    def __init__(self, sync_playwright: Any, profile: Path, headless: bool, timeout_seconds: float, retries: int) -> None:
        self._sync_playwright = sync_playwright
        self.profile = profile
        self.headless = headless
        self.timeout_seconds = timeout_seconds
        self.retries = retries
        self._playwright: Any = None
        self._context: Any = None
        self.page: Any = None

    def __enter__(self) -> Any:
        last_error: Exception | None = None
        for _attempt in range(self.retries + 1):
            try:
                self._playwright = self._sync_playwright().start()
                self._context = self._playwright.chromium.launch_persistent_context(str(self.profile), headless=self.headless)
                self.page = self._context.pages[0] if self._context.pages else self._context.new_page()
                self.page.set_default_timeout(self.timeout_seconds * 1000)
                return self.page
            except Exception as exc:
                last_error = exc
                self._close()
        raise InterfaceChanged(f"browser automation failed: {last_error}") from last_error

    def __exit__(self, *_args: object) -> None:
        self._close()

    def _close(self) -> None:
        if self._context is not None:
            self._context.close()
        if self._playwright is not None:
            self._playwright.stop()
        self._context = None
        self._playwright = None
