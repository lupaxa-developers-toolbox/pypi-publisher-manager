"""Filter and sort publisher records."""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable

from lupaxa.pypi_publisher_manager.models import Publisher

SORT_FIELDS = ("package", "registry", "owner", "repository", "workflow", "status", "organisation", "provider")


def matches(
    publisher: Publisher,
    *,
    status: str | None = None,
    ownership: str | None = None,
    organisation: str | None = None,
    package: str | None = None,
    owner: str | None = None,
    repository: str | None = None,
    workflow: str | None = None,
    provider: str | None = None,
    publisher_id: str | None = None,
) -> bool:
    """Return whether one publisher satisfies every supplied filter. Patterns use shell wildcards."""
    checks = (
        (publisher.status, status),
        (publisher.ownership, ownership),
        (publisher.organisation or "", organisation),
        (publisher.package, package),
        (publisher.owner, owner),
        (publisher.repository, repository),
        (publisher.workflow, workflow),
        (publisher.provider, provider),
        (publisher.publisher_id, publisher_id),
    )
    return all(not expected or fnmatch.fnmatch(actual.casefold(), expected.casefold()) for actual, expected in checks)


def select(publishers: Iterable[Publisher], **filters: str | None) -> list[Publisher]:
    """Return publishers that match every filter."""
    return [publisher for publisher in publishers if matches(publisher, **filters)]


def sort_publishers(publishers: Iterable[Publisher], field_name: str) -> list[Publisher]:
    """Sort by one supported field. Unknown fields are rejected by the caller."""
    return sorted(publishers, key=lambda publisher: str(getattr(publisher, field_name) or "").casefold())
