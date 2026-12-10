"""Compare a desired publisher with what a registry reported."""

from __future__ import annotations

from lupaxa.pypi_publisher_manager.models import Publisher, PublisherSpec


def difference_fields(actual: Publisher, expected: PublisherSpec) -> list[str]:
    """Name the fields that differ. An absent optional environment matches only another absence."""
    fields = {
        "package": (actual.package, expected.package),
        "owner": (actual.owner, expected.owner),
        "repository": (actual.repository, expected.repository),
        "workflow": (actual.workflow, expected.workflow),
        "environment": (actual.environment or "", expected.environment or ""),
        "ownership": (actual.ownership, expected.ownership),
        "organisation": (actual.organisation or "", expected.organisation or ""),
        "provider": (actual.provider, expected.provider),
    }
    return [name for name, (left, right) in fields.items() if left != right]


def find_equivalent(publishers: list[Publisher], spec: PublisherSpec) -> Publisher | None:
    """Return the publisher that already has this configuration, if there is exactly one."""
    wanted = spec.as_publisher(publisher_id="")
    matches = [publisher for publisher in publishers if publisher.same_configuration(wanted)]
    if len(matches) > 1:
        return matches[0]
    return matches[0] if matches else None


def find_conflicts(publishers: list[Publisher], spec: PublisherSpec) -> list[Publisher]:
    """Return publishers that occupy the same GitHub rule but do not match it.

    A different workflow on the same project is an additional publisher, not a conflict.
    """
    conflicts: list[Publisher] = []
    for publisher in publishers:
        if publisher.registry != spec.registry or publisher.package != spec.package or publisher.provider != spec.provider:
            continue
        if publisher.same_configuration(spec.as_publisher(publisher_id="")):
            continue
        same_rule = publisher.owner == spec.owner and publisher.repository == spec.repository and publisher.workflow == spec.workflow
        if same_rule:
            conflicts.append(publisher)
    return conflicts
