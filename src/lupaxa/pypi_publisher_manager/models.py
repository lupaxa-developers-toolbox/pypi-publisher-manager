"""Trusted Publisher records and operation results."""

from __future__ import annotations

from dataclasses import dataclass, field

EXPORT_FORMAT_VERSION = 1
GITHUB_ACTIONS = "github-actions"
ACTIVE = "Active"
PENDING = "Pending"
PERSONAL = "personal"
ORGANISATION = "organisation"

STATUS_ACTIVE = "Active"
STATUS_PENDING = "Pending"
STATUS_MISSING = "Missing"
STATUS_MATCHING = "Matching"
STATUS_CONFLICT = "Conflict"
STATUS_DUPLICATE = "Duplicate"
STATUS_CREATED = "Created"
STATUS_UPDATED = "Updated"
STATUS_DELETED = "Deleted"
STATUS_SKIPPED = "Skipped"
STATUS_FAILED = "Failed"
STATUS_UNVERIFIED = "Unverified"
STATUS_INACCESSIBLE = "Inaccessible"
STATUS_UNSUPPORTED = "Unsupported"

SECRET_MARKERS = ("cookie", "password", "secret", "token", "session", "recovery", "otp", "totp")


def blank(value: str | None) -> str | None:
    """Treat empty strings as missing values."""
    if value is None:
        return None
    stripped = value.strip()
    return stripped or None


@dataclass(frozen=True)
class Publisher:
    """One Trusted Publisher as reported by a registry, with gaps left explicit."""

    registry: str
    package: str
    provider: str
    status: str
    ownership: str
    organisation: str | None
    owner: str
    repository: str
    workflow: str
    environment: str | None
    publisher_id: str
    created: str | None = None
    last_used: str | None = None
    project_url: str | None = None
    repository_url: str | None = None
    management_url: str | None = None
    unavailable: tuple[str, ...] = ()

    def identity(self) -> tuple[str, ...]:
        """Fields that make two publishers the same configuration."""
        return (
            self.registry,
            self.package,
            self.provider,
            self.ownership,
            self.organisation or "",
            self.owner,
            self.repository,
            self.workflow,
            self.environment or "",
        )

    def same_configuration(self, other: Publisher) -> bool:
        """Return whether both publishers describe the same publishing rule."""
        return self.identity() == other.identity()

    def to_dict(self) -> dict[str, object]:
        """Return a credential-free mapping suitable for export."""
        payload: dict[str, object] = {
            "registry": self.registry,
            "package": self.package,
            "provider": self.provider,
            "status": self.status,
            "ownership": self.ownership,
            "organisation": self.organisation,
            "owner": self.owner,
            "repository": self.repository,
            "workflow": self.workflow,
            "environment": self.environment,
            "publisher_id": self.publisher_id,
            "created": self.created,
            "last_used": self.last_used,
            "project_url": self.project_url,
            "repository_url": self.repository_url,
            "management_url": self.management_url,
            "unavailable": list(self.unavailable),
        }
        return redact(payload)


@dataclass(frozen=True)
class PublisherSpec:
    """A desired publisher, before the registry assigns an identifier."""

    registry: str
    package: str
    owner: str
    repository: str
    workflow: str
    environment: str | None = None
    ownership: str = PERSONAL
    organisation: str | None = None
    provider: str = GITHUB_ACTIONS
    status: str = PENDING

    def as_publisher(self, *, publisher_id: str, management_url: str | None = None) -> Publisher:
        """Build a publisher record from this desired configuration."""
        return Publisher(
            registry=self.registry,
            package=self.package,
            provider=self.provider,
            status=self.status,
            ownership=self.ownership,
            organisation=self.organisation,
            owner=self.owner,
            repository=self.repository,
            workflow=self.workflow,
            environment=self.environment,
            publisher_id=publisher_id,
            project_url=None,
            repository_url=f"https://github.com/{self.owner}/{self.repository}",
            management_url=management_url,
        )


@dataclass
class Discovery:
    """Publishers found for one registry, plus anything the account could not read."""

    registry: str
    publishers: tuple[Publisher, ...]
    inaccessible: tuple[str, ...] = ()
    complete: bool = True
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Capabilities:
    """What the current registry interface can actually do."""

    registry: str
    github_actions: bool = True
    organisation_publishing: bool = True
    pending_publishers: bool = True
    direct_edit: bool = False
    replace_requires_delete_first: bool = False
    extra: tuple[str, ...] = ()


@dataclass(frozen=True)
class AuthStatus:
    """Authentication state for one registry. No cookies or tokens."""

    registry: str
    authenticated: bool
    username: str | None
    organisations: tuple[str, ...] = ()
    expired: bool = False
    detail: str = ""


@dataclass(frozen=True)
class OperationResult:
    """The outcome of one publisher operation."""

    status: str
    registry: str
    package: str
    message: str
    publisher: Publisher | None = None
    before: Publisher | None = None


@dataclass
class Plan:
    """A synchronisation or dry-run plan. Nothing here has been submitted."""

    create: list[PublisherSpec] = field(default_factory=list)
    replace: list[tuple[Publisher, PublisherSpec]] = field(default_factory=list)
    delete: list[Publisher] = field(default_factory=list)
    matching: list[Publisher] = field(default_factory=list)
    conflicts: list[tuple[Publisher, PublisherSpec]] = field(default_factory=list)
    unexpected: list[Publisher] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def redact(payload: dict[str, object]) -> dict[str, object]:
    """Drop anything that could carry a credential, cookie, or session secret."""
    clean: dict[str, object] = {}
    for key, value in payload.items():
        lowered = key.lower()
        if any(marker in lowered for marker in SECRET_MARKERS):
            continue
        if isinstance(value, dict):
            clean[key] = redact(value)
        else:
            clean[key] = value
    return clean
