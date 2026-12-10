"""Registry clients. The protocol is what every backend must honour."""

from __future__ import annotations

import json
from typing import Protocol

from lupaxa.pypi_publisher_manager.errors import AuthenticationFailure, InterfaceChanged, PermissionFailure, UnsupportedOperation, ValidationFailure
from lupaxa.pypi_publisher_manager.models import ACTIVE, PENDING, AuthStatus, Capabilities, Discovery, Publisher, PublisherSpec

GITHUB_FORM_LABELS = ("owner", "repository", "workflow")
OPTIONAL_FORM_LABELS = ("environment",)
PUBLISHING_MARKERS = ("trusted publisher", "trusted publishing", "add a trusted publisher")


class RegistryClient(Protocol):
    """Operations one registry can perform. Bodies of concrete stubs raise NotImplementedError."""

    def capabilities(self) -> Capabilities:
        """Return the operations this registry interface currently supports."""
        raise NotImplementedError

    def status(self) -> AuthStatus:
        """Return the authenticated identity without printing session material."""
        raise NotImplementedError

    def login(self, *, interactive: bool, headless: bool) -> AuthStatus:
        """Start or resume an authenticated session."""
        raise NotImplementedError

    def logout(self) -> None:
        """Remove the stored browser session for this registry."""
        raise NotImplementedError

    def discover(self) -> Discovery:
        """List publishers the account can see. Incomplete results must say so."""
        raise NotImplementedError

    def create(self, spec: PublisherSpec) -> Publisher:
        """Create one publisher and return the record read back from the registry."""
        raise NotImplementedError

    def delete(self, publisher: Publisher) -> None:
        """Delete one publisher. This must not delete the project."""
        raise NotImplementedError

    def reread(self, publisher: Publisher) -> Publisher | None:
        """Read one publisher again. None means it is absent."""
        raise NotImplementedError


def page_is_publishing(title: str, body: str) -> bool:
    """Return whether visible page text is a Trusted Publisher management page."""
    blob = f"{title}\n{body}".lower()
    return any(marker in blob for marker in PUBLISHING_MARKERS)


def form_labels_present(labels: list[str]) -> bool:
    """Return whether the GitHub publisher form exposes the required fields."""
    folded = {label.strip().lower() for label in labels}
    has_owner = any("owner" in label for label in folded)
    has_repository = any(label.startswith("repository") for label in folded)
    has_workflow = any("workflow" in label for label in folded)
    return has_owner and has_repository and has_workflow


def assert_publishing_page(title: str, body: str, labels: list[str]) -> None:
    """Fail closed when the page is not the publishing form this tool can fill."""
    if not page_is_publishing(title, body) or not form_labels_present(labels):
        raise InterfaceChanged("the registry publishing page does not match the expected Trusted Publisher form; no changes were submitted")


def publishers_from_rows(registry: str, rows: list[dict[str, str]], *, complete: bool, inaccessible: list[str] | None = None) -> Discovery:
    """Build a discovery result from rows a backend already extracted. Missing cells stay unavailable."""
    publishers: list[Publisher] = []
    for index, row in enumerate(rows, start=1):
        unavailable_keys = [key for key in ("created", "last_used", "project_url", "management_url") if not row.get(key)]
        if "environment" not in row:
            unavailable_keys.append("environment")
        unavailable = tuple(unavailable_keys)
        status = row.get("status") or PENDING
        if status.lower() == "active":
            status = ACTIVE
        elif status.lower() == "pending":
            status = PENDING
        ownership = row.get("ownership") or "personal"
        publishers.append(
            Publisher(
                registry=registry,
                package=row.get("package") or "",
                provider=row.get("provider") or "unknown",
                status=status,
                ownership=ownership,
                organisation=row.get("organisation") or None,
                owner=row.get("owner") or "",
                repository=row.get("repository") or "",
                workflow=row.get("workflow") or "",
                environment=row.get("environment") or None,
                publisher_id=row.get("publisher_id") or f"{registry}:{index}",
                created=row.get("created") or None,
                last_used=row.get("last_used") or None,
                project_url=row.get("project_url") or None,
                repository_url=row.get("repository_url") or None,
                management_url=row.get("management_url") or None,
                unavailable=unavailable,
            )
        )
    return Discovery(registry, tuple(publishers), tuple(inaccessible or []), complete)


class MemoryRegistry:
    """An isolated registry used by tests and by explicit local backends. It never contacts PyPI."""

    def __init__(
        self,
        name: str,
        *,
        username: str | None = "tester",
        organisations: tuple[str, ...] = (),
        expired: bool = False,
        direct_edit: bool = False,
        replace_requires_delete_first: bool = False,
        organisation_publishing: bool = True,
        fail_packages: tuple[str, ...] = (),
        recover: bool = True,
    ) -> None:
        self.name = name
        self.username = username
        self.organisations = organisations
        self.expired = expired
        self.direct_edit = direct_edit
        self.replace_requires_delete_first = replace_requires_delete_first
        self.organisation_publishing = organisation_publishing
        self.fail_packages = set(fail_packages)
        self.fail_remaining = 1
        self.fail_deletes: set[str] = set()
        self.recover = recover
        self.publishers: list[Publisher] = []
        self.submitted = 0
        self.deleted = 0
        self._counter = 0
        self.denied_organisations: set[str] = set()
        self.interface_broken = False

    def capabilities(self) -> Capabilities:
        return Capabilities(self.name, True, self.organisation_publishing, True, self.direct_edit, self.replace_requires_delete_first)

    def status(self) -> AuthStatus:
        if self.username is None:
            return AuthStatus(self.name, False, None, (), self.expired, "not authenticated")
        if self.expired:
            return AuthStatus(self.name, False, None, (), True, "session expired")
        return AuthStatus(self.name, True, self.username, self.organisations, False, "authenticated")

    def login(self, *, interactive: bool, headless: bool) -> AuthStatus:
        if self.expired and headless:
            raise AuthenticationFailure(f"{self.name}: session expired; run login without --headless")
        if self.username is None and not interactive:
            raise AuthenticationFailure(f"{self.name}: authentication required")
        self.expired = False
        self.username = self.username or "tester"
        return self.status()

    def logout(self) -> None:
        self.username = None
        self.expired = False

    def discover(self) -> Discovery:
        self._require_session()
        if self.interface_broken:
            raise InterfaceChanged(f"{self.name}: publishing page structure was not recognised")
        return Discovery(self.name, tuple(self.publishers), (), True)

    def create(self, spec: PublisherSpec) -> Publisher:
        self._require_session()
        self._check_target(spec)
        if spec.package in self.fail_packages and self.fail_remaining > 0:
            self.fail_remaining -= 1
            raise ValidationFailure(f"{self.name}: simulated failure creating {spec.package}")
        self.submitted += 1
        self._counter += 1
        created = spec.as_publisher(publisher_id=f"{self.name}:{self._counter}", management_url=f"https://{self.name}.example/manage/{spec.package}")
        self.publishers.append(created)
        reread = self.reread(created)
        if reread is None:
            raise ValidationFailure(f"{self.name}: creation of {spec.package} could not be verified")
        return reread

    def delete(self, publisher: Publisher) -> None:
        self._require_session()
        if publisher.package in self.fail_deletes:
            raise ValidationFailure(f"{self.name}: simulated failure deleting {publisher.package}")
        before = len(self.publishers)
        self.publishers = [item for item in self.publishers if item.publisher_id != publisher.publisher_id]
        if len(self.publishers) == before:
            return
        self.deleted += 1
        if self.reread(publisher) is not None:
            raise ValidationFailure(f"{self.name}: deletion of {publisher.publisher_id} could not be verified")

    def update_in_place(self, publisher: Publisher, spec: PublisherSpec) -> Publisher:
        """Direct edit, only when the backend says the registry supports it."""
        if not self.direct_edit:
            raise UnsupportedOperation(f"{self.name}: direct publisher editing is not supported")
        self.delete(publisher)
        return self.create(spec)

    def reread(self, publisher: Publisher) -> Publisher | None:
        self._require_session()
        for item in self.publishers:
            if item.publisher_id == publisher.publisher_id or item.same_configuration(publisher):
                return item
        return None

    def _require_session(self) -> None:
        if self.username is None or self.expired:
            raise AuthenticationFailure(f"{self.name}: authentication required")

    def _check_target(self, spec: PublisherSpec) -> None:
        if spec.ownership == "organisation":
            if not self.organisation_publishing:
                raise UnsupportedOperation(f"{self.name}: organisation publishing is not available; personal ownership was not used")
            if not spec.organisation or spec.organisation in self.denied_organisations or spec.organisation not in self.organisations:
                raise PermissionFailure(f"{self.name}: insufficient permission for organisation {spec.organisation or '(missing)'}; personal ownership was not used")
        if spec.provider != "github-actions":
            raise UnsupportedOperation(f"{self.name}: creating {spec.provider} publishers is not supported")

    def dump(self) -> dict[str, object]:
        """Serialise the isolated registry without session secrets."""
        return {"name": self.name, "username": self.username, "organisations": list(self.organisations), "expired": self.expired, "publishers": [item.to_dict() for item in self.publishers]}

    @classmethod
    def load_state(cls, payload: dict[str, object]) -> MemoryRegistry:
        """Restore an isolated registry from a JSON object."""
        raw_organisations = payload.get("organisations", [])
        organisations = tuple(str(item) for item in raw_organisations) if isinstance(raw_organisations, list) else ()
        username = payload.get("username")
        registry = cls(
            str(payload.get("name") or "pypi"),
            username=username if isinstance(username, str) or username is None else "tester",
            organisations=organisations,
            expired=bool(payload.get("expired")),
        )
        rows = payload.get("publishers", [])
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    registry.publishers.append(_publisher_from_dict(row))
        return registry


def _publisher_from_dict(row: dict[str, object]) -> Publisher:
    def text(key: str) -> str:
        value = row.get(key)
        return "" if value is None else str(value)

    def optional(key: str) -> str | None:
        value = row.get(key)
        return None if value in (None, "") else str(value)

    return Publisher(
        registry=text("registry"),
        package=text("package"),
        provider=text("provider") or "github-actions",
        status=text("status") or PENDING,
        ownership=text("ownership") or "personal",
        organisation=optional("organisation"),
        owner=text("owner"),
        repository=text("repository"),
        workflow=text("workflow"),
        environment=optional("environment"),
        publisher_id=text("publisher_id"),
        created=optional("created"),
        last_used=optional("last_used"),
        project_url=optional("project_url"),
        repository_url=optional("repository_url"),
        management_url=optional("management_url"),
    )


def load_memory_file(path: str) -> dict[str, MemoryRegistry]:
    """Load every registry stored in an isolated JSON state file."""
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    registries = payload.get("registries") if isinstance(payload, dict) else None
    if not isinstance(registries, dict):
        raise ValidationFailure("memory state must contain a registries object")
    loaded: dict[str, MemoryRegistry] = {}
    for name, body in registries.items():
        if isinstance(body, dict):
            body.setdefault("name", name)
            loaded[str(name)] = MemoryRegistry.load_state(body)
    return loaded
