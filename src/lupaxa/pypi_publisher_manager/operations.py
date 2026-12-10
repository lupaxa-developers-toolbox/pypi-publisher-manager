"""Create, delete, replace, audit, and synchronise publishers."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace

from lupaxa.pypi_publisher_manager.compare import difference_fields, find_conflicts, find_equivalent
from lupaxa.pypi_publisher_manager.discover import LocalProject, WorkflowFile
from lupaxa.pypi_publisher_manager.errors import PartialFailure, UnsupportedOperation, ValidationFailure
from lupaxa.pypi_publisher_manager.models import (
    GITHUB_ACTIONS,
    STATUS_CONFLICT,
    STATUS_CREATED,
    STATUS_DELETED,
    STATUS_FAILED,
    STATUS_INACCESSIBLE,
    STATUS_MATCHING,
    STATUS_MISSING,
    STATUS_SKIPPED,
    STATUS_UNSUPPORTED,
    STATUS_UNVERIFIED,
    STATUS_UPDATED,
    Discovery,
    OperationResult,
    Plan,
    Publisher,
    PublisherSpec,
)
from lupaxa.pypi_publisher_manager.registry import RegistryClient

Confirm = Callable[[str], bool]
PENDING_PUBLISHER_LIMIT = 3
AUTO_STATUS = "auto"


def require_fields(spec: PublisherSpec) -> None:
    """Reject a publisher that cannot be submitted."""
    missing = [name for name, value in (("package", spec.package), ("owner", spec.owner), ("repository", spec.repository), ("workflow", spec.workflow), ("registry", spec.registry)) if not value]
    if spec.ownership == "organisation" and not spec.organisation:
        missing.append("organisation")
    if missing:
        raise ValidationFailure("missing required publisher fields: " + ", ".join(missing))
    if "/" in spec.workflow or spec.workflow.startswith("."):
        raise ValidationFailure(f"invalid workflow filename: {spec.workflow}")


def create_publisher(client: RegistryClient, spec: PublisherSpec, *, dry_run: bool, replace: bool, confirm: Confirm, force: bool = False) -> OperationResult:
    """Create a publisher unless an identical one already exists."""
    require_fields(spec)
    capabilities = client.capabilities()
    if spec.provider != GITHUB_ACTIONS or not capabilities.github_actions:
        return OperationResult(STATUS_UNSUPPORTED, spec.registry, spec.package, f"creating {spec.provider} publishers is not supported")
    if spec.ownership == "organisation" and not capabilities.organisation_publishing:
        raise UnsupportedOperation(f"{spec.registry}: organisation publishing is not available; personal ownership was not used")
    discovery = client.discover()
    spec = resolve_new_publisher_status(spec, list(discovery.publishers))
    existing = find_equivalent(list(discovery.publishers), spec)
    if existing is not None:
        return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "identical publisher already exists", existing)
    conflicts = find_conflicts(list(discovery.publishers), spec)
    if len(conflicts) > 1:
        raise ValidationFailure(f"{spec.package} on {spec.registry} matches multiple publishers; select one explicitly")
    if conflicts and not replace:
        return OperationResult(STATUS_CONFLICT, spec.registry, spec.package, "conflicting publisher exists", conflicts[0])
    if conflicts and replace:
        return update_publisher(client, conflicts[0], spec, dry_run=dry_run, force=force, confirm=confirm)
    _require_pending_room(list(discovery.publishers), spec)
    if dry_run:
        return OperationResult(STATUS_CREATED, spec.registry, spec.package, "dry-run: would create", spec.as_publisher(publisher_id="(new)"))
    if not confirm(_preview("create", spec)):
        return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "cancelled")
    created = client.create(spec)
    verified = client.reread(created)
    if verified is None or not verified.same_configuration(spec.as_publisher(publisher_id="")):
        return OperationResult(STATUS_UNVERIFIED, spec.registry, spec.package, "creation could not be verified", created)
    return OperationResult(STATUS_CREATED, spec.registry, spec.package, "created", verified)


def delete_publishers(client: RegistryClient, publishers: list[Publisher], *, dry_run: bool, confirm: Confirm, all_for_project: bool) -> list[OperationResult]:
    """Delete the given publishers after showing them. The project itself is never deleted."""
    if not publishers:
        return [OperationResult(STATUS_MISSING, client.capabilities().registry, "", "no matching publisher")]
    results: list[OperationResult] = []
    grouped: dict[tuple[str, str], list[Publisher]] = {}
    for publisher in publishers:
        grouped.setdefault((publisher.registry, publisher.package), []).append(publisher)
    discovery = {item.publisher_id: item for item in client.discover().publishers}
    for (registry, package), group in grouped.items():
        known = [item for item in discovery.values() if item.registry == registry and item.package == package and item.provider == GITHUB_ACTIONS]
        last = len(known) == len(group) and len(group) > 0
        warning = " this removes the last Trusted Publisher and may block future automated releases." if last else ""
        if not all_for_project and len(group) > 1 and len({item.publisher_id for item in group}) > 1:
            raise ValidationFailure(f"{package} on {registry} has multiple publishers; select one with --publisher-id or pass --all")
        for publisher in group:
            if publisher.provider != GITHUB_ACTIONS:
                results.append(OperationResult(STATUS_UNSUPPORTED, registry, package, "unsupported publishers are not deleted", publisher))
                continue
            if dry_run:
                results.append(OperationResult(STATUS_DELETED, registry, package, "dry-run: would delete." + warning, publisher))
                continue
            if not confirm(f"delete {publisher.publisher_id} {publisher.owner}/{publisher.repository} workflow {publisher.workflow}.{warning}"):
                results.append(OperationResult(STATUS_SKIPPED, registry, package, "cancelled", publisher))
                continue
            client.delete(publisher)
            if client.reread(publisher) is not None:
                results.append(OperationResult(STATUS_UNVERIFIED, registry, package, "deletion could not be verified", publisher))
            else:
                results.append(OperationResult(STATUS_DELETED, registry, package, "deleted." + warning, publisher))
    return results


def resolve_new_publisher_status(spec: PublisherSpec, publishers: list[Publisher]) -> PublisherSpec:
    """A project with no active publisher is a new pending publisher. An explicit status is kept."""
    if spec.status != AUTO_STATUS:
        return spec
    exists = any(item.registry == spec.registry and item.package == spec.package and item.status == "Active" for item in publishers)
    return replace(spec, status="Active" if exists else "Pending")


def pending_for(spec: PublisherSpec, publishers: list[Publisher]) -> list[Publisher]:
    """Pending publishers that share the ownership scope of a new publisher."""
    chosen: list[Publisher] = []
    for item in publishers:
        if item.registry != spec.registry or item.status != "Pending" or item.provider != GITHUB_ACTIONS:
            continue
        if spec.ownership == "organisation":
            if item.ownership == "organisation" and item.organisation == spec.organisation:
                chosen.append(item)
        elif item.ownership != "organisation":
            chosen.append(item)
    return chosen


def _require_pending_room(publishers: list[Publisher], spec: PublisherSpec, *, replacing: Publisher | None = None) -> None:
    """PyPI accepts 3 pending publishers. Another cannot be added until one is used or deleted."""
    if spec.status != "Pending":
        return
    pending = pending_for(spec, publishers)
    if replacing is not None and any(item.publisher_id == replacing.publisher_id for item in pending):
        return
    if len(pending) >= PENDING_PUBLISHER_LIMIT:
        raise ValidationFailure(f"{spec.registry} already has {PENDING_PUBLISHER_LIMIT} pending Trusted Publishers. No more can be created until one is used or deleted.")


def update_publisher(client: RegistryClient, current: Publisher, spec: PublisherSpec, *, dry_run: bool, force: bool, confirm: Confirm) -> OperationResult:
    """Change a publisher, or replace it when the registry cannot edit in place."""
    require_fields(spec)
    if current.provider != GITHUB_ACTIONS:
        return OperationResult(STATUS_UNSUPPORTED, spec.registry, spec.package, "this provider cannot be modified", current)
    if not difference_fields(current, spec):
        return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "unchanged", current)
    publishers = list(client.discover().publishers)
    pending = pending_for(spec, publishers)
    at_limit = spec.status == "Pending" and len(pending) >= PENDING_PUBLISHER_LIMIT
    current_is_pending = any(item.publisher_id == current.publisher_id for item in pending)
    if at_limit and not current_is_pending:
        raise ValidationFailure(f"{spec.registry} already has {PENDING_PUBLISHER_LIMIT} pending Trusted Publishers. No more can be created until one is used or deleted.")
    capabilities = client.capabilities()
    replace_first = capabilities.replace_requires_delete_first or (at_limit and current_is_pending)
    if dry_run:
        how = "edit" if capabilities.direct_edit else "replace"
        note = " the original pending publisher must be removed first." if replace_first and not capabilities.direct_edit else ""
        return OperationResult(STATUS_UPDATED, spec.registry, spec.package, f"dry-run: would {how}.{note}", spec.as_publisher(publisher_id=current.publisher_id), current)
    editor = getattr(client, "update_in_place", None)
    if capabilities.direct_edit and callable(editor) and not replace_first:
        if not confirm(_diff(current, spec)):
            return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "cancelled", current)
        updated = editor(current, spec)
        if not isinstance(updated, Publisher):
            raise ValidationFailure("update did not return a publisher")
        verified = client.reread(updated)
        if verified is None:
            return OperationResult(STATUS_UNVERIFIED, spec.registry, spec.package, "update could not be verified", updated, current)
        return OperationResult(STATUS_UPDATED, spec.registry, spec.package, "updated", verified, current)
    if replace_first:
        if not force and not at_limit:
            raise ValidationFailure("replacement must delete the original first and can interrupt publishing; pass --force to confirm that gap")
        if at_limit and not force:
            raise ValidationFailure("PyPI allows 3 pending Trusted Publishers. Replacing one deletes it before the new one can be created. Pass --force.")
        return _replace_delete_first(client, current, spec, confirm)
    return _replace_create_first(client, current, spec, confirm)


def _replace_create_first(client: RegistryClient, current: Publisher, spec: PublisherSpec, confirm: Confirm) -> OperationResult:
    if not confirm(_diff(current, spec) + "\nThe original is deleted only after the replacement has been read back. This is not an atomic registry operation."):
        return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "cancelled", current)
    try:
        created = client.create(spec)
    except Exception as exc:
        client.discover()
        return OperationResult(STATUS_FAILED, spec.registry, spec.package, f"replacement was not created; original kept: {exc}", current, current)
    verified = client.reread(created)
    if verified is None:
        return OperationResult(STATUS_UNVERIFIED, spec.registry, spec.package, "replacement could not be verified; original was kept", current, current)
    try:
        client.delete(current)
    except Exception as exc:
        return OperationResult(STATUS_FAILED, spec.registry, spec.package, f"partial: replacement exists and the original could not be deleted: {exc}", verified, current)
    if client.reread(current) is not None and not current.same_configuration(verified):
        return OperationResult(STATUS_FAILED, spec.registry, spec.package, "partial: original still present after replacement", verified, current)
    return OperationResult(STATUS_UPDATED, spec.registry, spec.package, "replaced; the registry does not provide an atomic edit", verified, current)


def _replace_delete_first(client: RegistryClient, current: Publisher, spec: PublisherSpec, confirm: Confirm) -> OperationResult:
    if not confirm(_diff(current, spec) + "\nThe original must be deleted before the replacement can be created. Publishing may be interrupted. This is not atomic."):
        return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, "cancelled", current)
    original = current
    try:
        client.delete(current)
    except Exception as exc:
        client.discover()
        return OperationResult(STATUS_FAILED, spec.registry, spec.package, f"original was not deleted: {exc}", current, current)
    try:
        created = client.create(spec)
    except Exception as exc:
        recovered = _recover(client, original)
        message = "replacement failed after the original was deleted"
        message += "; original restored" if recovered else "; original could not be restored"
        return OperationResult(STATUS_FAILED, spec.registry, spec.package, f"{message}: {exc}", original, original)
    verified = client.reread(created)
    if verified is None:
        recovered = _recover(client, original)
        note = "original restored" if recovered else "original could not be restored"
        return OperationResult(STATUS_UNVERIFIED, spec.registry, spec.package, f"replacement could not be verified; {note}", original, original)
    return OperationResult(STATUS_UPDATED, spec.registry, spec.package, "replaced after deleting the original; the registry does not provide an atomic edit", verified, original)


def _recover(client: RegistryClient, original: Publisher) -> bool:
    if not getattr(client, "recover", True):
        return False
    spec = PublisherSpec(
        original.registry,
        original.package,
        original.owner,
        original.repository,
        original.workflow,
        original.environment,
        original.ownership,
        original.organisation,
        original.provider,
        original.status,
    )
    try:
        client.create(spec)
    except Exception:
        return False
    return client.reread(spec.as_publisher(publisher_id="")) is not None


def audit(projects: list[LocalProject], discoveries: list[Discovery], specs: list[PublisherSpec]) -> list[OperationResult]:
    """Compare local or explicit expectations with registry state. This is read-only."""
    by_registry = {item.registry: item for item in discoveries}
    results: list[OperationResult] = []
    for discovery in discoveries:
        if not discovery.complete:
            results.append(OperationResult(STATUS_UNVERIFIED, discovery.registry, "", "discovery was incomplete; partial results are not treated as the full set"))
        for name in discovery.inaccessible:
            results.append(OperationResult(STATUS_INACCESSIBLE, discovery.registry, name, "project could not be read"))
    expected = list(specs)
    for project in projects:
        if not project.workflows:
            results.append(OperationResult(STATUS_MISSING, "", project.package, "publishing workflow was not found"))
        for workflow in project.workflows:
            if not workflow.oidc:
                results.append(OperationResult(STATUS_MISSING, "", project.package, f"{workflow.filename} has no id-token: write permission"))
        expected.extend(_expected_from_project(project, tuple(by_registry)))
    seen: set[tuple[str, ...]] = set()
    expected_packages = {(spec.registry, spec.package) for spec in expected}
    for spec in expected:
        found = by_registry.get(spec.registry)
        if found is None:
            results.append(OperationResult(STATUS_MISSING, spec.registry, spec.package, "registry was not queried"))
            continue
        same = find_equivalent(list(found.publishers), spec)
        if same is not None:
            seen.add(same.identity())
            results.append(OperationResult(STATUS_MATCHING, spec.registry, spec.package, "matches", same))
            continue
        conflicts = find_conflicts(list(found.publishers), spec)
        if conflicts:
            seen.add(conflicts[0].identity())
            fields = ", ".join(difference_fields(conflicts[0], spec)) or "configuration"
            results.append(OperationResult(STATUS_CONFLICT, spec.registry, spec.package, f"differs: {fields}", conflicts[0]))
        else:
            results.append(OperationResult(STATUS_MISSING, spec.registry, spec.package, "publisher is not registered"))
    for discovery in discoveries:
        identities = [item.identity() for item in discovery.publishers]
        for publisher in discovery.publishers:
            if identities.count(publisher.identity()) > 1:
                results.append(OperationResult("Duplicate", publisher.registry, publisher.package, "duplicate publisher", publisher))
            if publisher.identity() not in seen and publisher.provider == GITHUB_ACTIONS and (publisher.registry, publisher.package) in expected_packages:
                results.append(OperationResult(STATUS_CONFLICT, publisher.registry, publisher.package, "unexpected publisher", publisher))
    return results


def _expected_from_project(project: LocalProject, registries: tuple[str, ...]) -> list[PublisherSpec]:
    specs: list[PublisherSpec] = []
    workflows = {name: workflow for workflow in project.workflows for name in workflow.registries}
    for registry in registries:
        workflow: WorkflowFile | None = workflows.get(registry)
        if project.owner is None or project.repository is None:
            continue
        if project.ambiguous_owner:
            specs.append(PublisherSpec(registry, project.package, project.owner, project.repository, workflow.filename if workflow else "", None))
            continue
        filename = workflow.filename if workflow else ""
        environment = workflow.environment if workflow else None
        specs.append(PublisherSpec(registry, project.package, project.owner, project.repository, filename, environment))
    return [spec for spec in specs if spec.workflow]


def build_plan(desired: list[PublisherSpec], discoveries: list[Discovery], *, prune: bool) -> Plan:
    """Describe synchronisation changes without submitting them."""
    plan = Plan()
    by_registry = {item.registry: item for item in discoveries}
    matched: set[tuple[str, ...]] = set()
    for spec in desired:
        record = by_registry.get(spec.registry)
        if record is None:
            plan.unverified.append(f"{spec.registry}:{spec.package}")
            plan.notes.append(f"{spec.registry}: discovery incomplete; unexpected publishers will not be removed")
            continue
        if not record.complete:
            plan.unverified.append(f"{spec.registry}:{spec.package}")
            plan.notes.append(f"{spec.registry}: discovery incomplete; unexpected publishers will not be removed")
        existing = find_equivalent(list(record.publishers), spec)
        if existing is not None:
            plan.matching.append(existing)
            matched.add(existing.identity())
            continue
        conflicts = find_conflicts(list(record.publishers), spec)
        if conflicts:
            plan.conflicts.append((conflicts[0], spec))
            plan.replace.append((conflicts[0], spec))
            matched.add(conflicts[0].identity())
        else:
            plan.create.append(spec)
    if prune:
        for discovery in discoveries:
            if not discovery.complete:
                continue
            for publisher in discovery.publishers:
                if publisher.identity() not in matched and publisher.provider == GITHUB_ACTIONS:
                    plan.unexpected.append(publisher)
                    plan.delete.append(publisher)
                elif publisher.identity() not in matched:
                    plan.notes.append(f"left unsupported provider {publisher.provider} on {publisher.package} untouched")
    return plan


def execute_plan(
    clients: dict[str, RegistryClient],
    plan: Plan,
    *,
    dry_run: bool,
    replace: bool,
    prune: bool,
    confirm: Confirm,
    rate_limit_seconds: float,
    force: bool = False,
) -> list[OperationResult]:
    """Apply a plan. Independent project failures do not hide later results."""
    results: list[OperationResult] = []
    for spec in plan.create:

        def _create(client: RegistryClient, spec: PublisherSpec = spec) -> OperationResult:
            return create_publisher(client, spec, dry_run=dry_run, replace=False, confirm=confirm, force=force)

        results.append(_guarded(clients, spec.registry, _create))
        _pause(rate_limit_seconds)
    for current, spec in plan.replace:
        if not replace:
            results.append(OperationResult(STATUS_CONFLICT, spec.registry, spec.package, "conflicting publisher left unchanged; pass --replace to update it", current))
            continue

        def _replace(client: RegistryClient, current: Publisher = current, spec: PublisherSpec = spec) -> OperationResult:
            return update_publisher(client, current, spec, dry_run=dry_run, force=force, confirm=confirm)

        results.append(_guarded(clients, spec.registry, _replace))
        _pause(rate_limit_seconds)
    if prune:
        for publisher in plan.delete:
            if publisher.provider != GITHUB_ACTIONS:
                results.append(OperationResult(STATUS_UNSUPPORTED, publisher.registry, publisher.package, "unsupported publisher was not removed", publisher))
                continue

            def _delete(client: RegistryClient, publisher: Publisher = publisher) -> OperationResult:
                outcome = delete_publishers(client, [publisher], dry_run=dry_run, confirm=confirm, all_for_project=True)
                return outcome[0]

            results.append(_guarded(clients, publisher.registry, _delete))
            _pause(rate_limit_seconds)
    for publisher in plan.matching:
        results.append(OperationResult(STATUS_MATCHING, publisher.registry, publisher.package, "unchanged", publisher))
    return results


def raise_if_partial(results: list[OperationResult]) -> None:
    """Turn a mix of successes and failures into a partial-failure exit."""
    bad = [item for item in results if item.status in {STATUS_FAILED, STATUS_UNVERIFIED}]
    good = [item for item in results if item.status in {STATUS_CREATED, STATUS_UPDATED, STATUS_DELETED, STATUS_MATCHING, STATUS_SKIPPED}]
    if bad and good:
        raise PartialFailure(f"{len(bad)} operation(s) failed and {len(good)} completed")
    if bad and not good:
        raise ValidationFailure(bad[0].message)


def _guarded(clients: dict[str, RegistryClient], registry: str, action: Callable[[RegistryClient], OperationResult]) -> OperationResult:
    client = clients.get(registry)
    if client is None:
        return OperationResult(STATUS_FAILED, registry, "", f"no client for {registry}")
    try:
        return action(client)
    except Exception as exc:
        return OperationResult(STATUS_FAILED, registry, "", str(exc))


def _preview(action: str, spec: PublisherSpec) -> str:
    owner = spec.organisation if spec.ownership == "organisation" else "personal"
    environment = spec.environment or "(none)"
    return f"{action} {spec.package} on {spec.registry} as {owner}: {spec.owner}/{spec.repository} workflow {spec.workflow} environment {environment}"


def _diff(current: Publisher, spec: PublisherSpec) -> str:
    fields = difference_fields(current, spec)
    lines = [
        f"update {current.package} on {current.registry} ({', '.join(fields)})",
        f"from {current.owner}/{current.repository} {current.workflow} {current.environment or '(none)'}",
        f"to   {spec.owner}/{spec.repository} {spec.workflow} {spec.environment or '(none)'}",
    ]
    return "\n".join(lines)


def _pause(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds)
