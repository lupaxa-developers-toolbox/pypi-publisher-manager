"""Command-line interface for Trusted Publisher management."""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from lupaxa.pypi_publisher_manager.config import Settings, apply_personal_override, config_path_from_env, load_settings
from lupaxa.pypi_publisher_manager.discover import LocalProject, discover_project, discover_tree, select_publishing_workflow
from lupaxa.pypi_publisher_manager.doctor import doctor
from lupaxa.pypi_publisher_manager.errors import Cancelled, DifferenceFailure, ToolError, ValidationFailure
from lupaxa.pypi_publisher_manager.exchange import dump_document, export_document, read_import
from lupaxa.pypi_publisher_manager.filters import SORT_FIELDS, select, sort_publishers
from lupaxa.pypi_publisher_manager.models import GITHUB_ACTIONS, PERSONAL, Discovery, OperationResult, Publisher, PublisherSpec
from lupaxa.pypi_publisher_manager.normalise import normalise_package_name
from lupaxa.pypi_publisher_manager.operations import AUTO_STATUS, audit, build_plan, create_publisher, delete_publishers, execute_plan, raise_if_partial, update_publisher
from lupaxa.pypi_publisher_manager.output import diagnostic, emit, emit_results, publisher_row, results_need_attention
from lupaxa.pypi_publisher_manager.registry import MemoryRegistry, RegistryClient, load_memory_file
from lupaxa.pypi_publisher_manager.version import get_version

_MODIFYING = {"create", "delete", "update", "sync", "import"}


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a documented exit code."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not hasattr(args, "func"):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except ToolError as exc:
        diagnostic(str(exc))
        return exc.exit_code
    except KeyboardInterrupt:
        diagnostic("cancelled")
        return Cancelled.exit_code


def build_parser() -> argparse.ArgumentParser:
    """Build the command parser. Options exist only on the commands that use them."""
    parser = argparse.ArgumentParser(prog="pypi-publisher-manager", description="Manage Trusted Publishers on PyPI and TestPyPI.")
    parser.add_argument("--version", action="version", version=get_version())
    commands = parser.add_subparsers(dest="command")
    _add_login(commands)
    _add_logout(commands)
    _add_status(commands)
    _add_list(commands)
    _add_show(commands)
    _add_create(commands)
    _add_delete(commands)
    _add_update(commands)
    _add_audit(commands)
    _add_sync(commands)
    _add_export(commands)
    _add_import(commands)
    _add_config(commands)
    _add_doctor(commands)
    return parser


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument("--no-colour", "--no-color", action="store_true")
    parser.add_argument("--non-interactive", action="store_true")
    parser.add_argument("--interactive", action="store_true")


def _registries(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pypi", action="store_true")
    parser.add_argument("--testpypi", action="store_true")
    parser.add_argument("--both", action="store_true")
    parser.add_argument("--registry", action="append", default=[])


def _ownership(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--organisation", "--organization")
    parser.add_argument("--personal", action="store_true")


def _format(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--format", choices=("table", "json", "yaml", "csv"))
    parser.add_argument("--output")


def _filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project")
    parser.add_argument("--owner")
    parser.add_argument("--repository")
    parser.add_argument("--workflow")
    parser.add_argument("--environment")
    parser.add_argument("--publisher-id")
    parser.add_argument("--pending", action="store_true")
    parser.add_argument("--active", action="store_true")
    parser.add_argument("--all", action="store_true")


def _mutation(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--yes", action="store_true")
    parser.add_argument("--force", action="store_true")


def _add_login(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("login", help="Authenticate with a registry")
    _common(parser)
    _registries(parser)
    parser.add_argument("--headless", action="store_true")
    parser.set_defaults(func=_cmd_login)


def _add_logout(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("logout", help="Remove an authenticated session")
    _common(parser)
    _registries(parser)
    parser.set_defaults(func=_cmd_logout)


def _add_status(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("status", help="Show authentication and registry access")
    _common(parser)
    _registries(parser)
    _format(parser)
    parser.set_defaults(func=_cmd_status)


def _add_list(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("list", help="List Trusted Publishers")
    _common(parser)
    _registries(parser)
    _ownership(parser)
    _filters(parser)
    _format(parser)
    parser.add_argument("--provider")
    parser.add_argument("--sort", choices=SORT_FIELDS, default="package")
    parser.set_defaults(func=_cmd_list)


def _add_show(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("show", help="Inspect publisher configurations")
    _common(parser)
    _registries(parser)
    _filters(parser)
    _format(parser)
    parser.set_defaults(func=_cmd_show)


def _add_create(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("create", help="Create Trusted Publishers")
    _common(parser)
    _registries(parser)
    _ownership(parser)
    _mutation(parser)
    _format(parser)
    parser.add_argument("--project")
    parser.add_argument("--owner")
    parser.add_argument("--repository")
    parser.add_argument("--workflow")
    parser.add_argument("--environment")
    parser.add_argument("--no-environment", action="store_true")
    parser.add_argument("--pending", action="store_true")
    parser.add_argument("--active", action="store_true")
    parser.add_argument("--directory", action="append", default=[])
    parser.set_defaults(func=_cmd_create)


def _add_delete(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("delete", help="Delete Trusted Publishers")
    _common(parser)
    _registries(parser)
    _ownership(parser)
    _filters(parser)
    _mutation(parser)
    _format(parser)
    parser.set_defaults(func=_cmd_delete)


def _add_update(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("update", help="Update or replace Trusted Publishers")
    _common(parser)
    _registries(parser)
    _filters(parser)
    _mutation(parser)
    _format(parser)
    parser.add_argument("--new-owner")
    parser.add_argument("--new-repository")
    parser.add_argument("--new-workflow")
    parser.add_argument("--new-environment")
    parser.add_argument("--clear-environment", action="store_true")
    parser.set_defaults(func=_cmd_update)


def _add_audit(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("audit", help="Compare local projects with registered publishers")
    _common(parser)
    _registries(parser)
    _format(parser)
    parser.add_argument("--directory", action="append", default=[])
    parser.add_argument("--recursive", action="store_true")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.set_defaults(func=_cmd_audit)


def _add_sync(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("sync", help="Reconcile publishers with a desired configuration")
    _common(parser)
    _registries(parser)
    _ownership(parser)
    _mutation(parser)
    _format(parser)
    parser.add_argument("--directory", action="append", default=[])
    parser.add_argument("--from-file")
    parser.add_argument("--recursive", action="store_true")
    parser.add_argument("--include", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--prune", action="store_true")
    parser.set_defaults(func=_cmd_sync)


def _add_export(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("export", help="Export publisher configurations")
    _common(parser)
    _registries(parser)
    _filters(parser)
    _format(parser)
    parser.set_defaults(func=_cmd_export)


def _add_import(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("import", help="Import publisher configurations")
    _common(parser)
    _mutation(parser)
    _format(parser)
    parser.add_argument("path")
    parser.add_argument("--replace", action="store_true")
    parser.set_defaults(func=_cmd_import)


def _add_config(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("config", help="Show the effective configuration")
    _common(parser)
    _format(parser)
    parser.set_defaults(func=_cmd_config)


def _add_doctor(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser("doctor", help="Diagnose authentication, browser, and registry problems")
    _common(parser)
    _registries(parser)
    _format(parser)
    parser.add_argument("--directory")
    parser.set_defaults(func=_cmd_doctor)


def _cmd_login(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    for name, client in clients.items():
        status = client.login(interactive=not args.non_interactive, headless=bool(args.headless or (settings.browser == "headless" and not args.interactive)))
        diagnostic(f"{name}: {status.detail}")
    return 0


def _cmd_logout(args: argparse.Namespace) -> int:
    _settings, clients = _context(args)
    for client in clients.values():
        client.logout()
    diagnostic("signed out")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    _settings, clients = _context(args)
    rows = []
    for name, client in clients.items():
        current = client.status()
        rows.append(
            {
                "registry": name,
                "authenticated": current.authenticated,
                "username": current.username or "",
                "organisations": ", ".join(current.organisations),
                "expired": current.expired,
                "detail": current.detail,
            }
        )
    _write(args, rows)
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    publishers = _filtered(args)
    if args.sort:
        publishers = sort_publishers(publishers, args.sort)
    _write(args, [publisher_row(item) for item in publishers])
    if _output_format(args) == "table":
        diagnostic(f"summary: {len(publishers)} publisher(s)")
    return 0


def _cmd_show(args: argparse.Namespace) -> int:
    publishers = _filtered(args)
    if len(publishers) > 1 and not args.all and not args.publisher_id:
        raise ValidationFailure("multiple publishers match; pass --publisher-id or --all")
    _write(args, [item.to_dict() for item in publishers])
    _report_registry_differences(publishers)
    return 0


def _cmd_create(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    results = []
    for name, client in clients.items():
        spec = _spec_for(args, settings, name, discover_project(Path.cwd()))
        results.append(create_publisher(client, spec, dry_run=args.dry_run, replace=False, confirm=_confirmer(args), force=args.force))
    return _finish(args, results)


def _cmd_delete(args: argparse.Namespace) -> int:
    _settings, clients = _context(args)
    results = []
    for name, client in clients.items():
        chosen = [item for item in _collect(client.discover()) if _keeps(args, item) and item.registry == name]
        results.extend(delete_publishers(client, chosen, dry_run=args.dry_run, confirm=_confirmer(args), all_for_project=args.all))
    return _finish(args, results)


def _cmd_update(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    results = []
    for name, client in clients.items():
        chosen = [item for item in _collect(client.discover()) if _keeps(args, item) and item.registry == name]
        if len(chosen) != 1:
            raise ValidationFailure(f"{name}: select exactly one publisher to update")
        current = chosen[0]
        environment = None if args.clear_environment else args.new_environment if args.new_environment is not None else current.environment
        spec = PublisherSpec(
            name,
            current.package,
            args.new_owner or current.owner,
            args.new_repository or current.repository,
            args.new_workflow or current.workflow,
            environment,
            current.ownership,
            current.organisation,
            current.provider,
            current.status,
        )
        if current.ownership == "organisation" and not current.organisation:
            raise ValidationFailure("organisation publisher is missing its organisation name")
        results.append(update_publisher(client, current, spec, dry_run=args.dry_run, force=args.force, confirm=_confirmer(args)))
    return _finish(args, results, settings_source=settings.source)


def _cmd_audit(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    roots = [Path(path) for path in args.directory] or [Path.cwd()]
    projects = discover_tree(roots, recursive=args.recursive, include=tuple(args.include), exclude=tuple(args.exclude))
    discoveries = [_safe_discover(client) for client in clients.values()]
    results = audit(projects, discoveries, [])
    code = _finish(args, results)
    if code == 0 and results_need_attention(results):
        raise DifferenceFailure("audit found differences")
    return code


def _cmd_sync(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    if args.from_file:
        desired = read_import(Path(args.from_file))
    else:
        roots = [Path(path) for path in args.directory] or [Path.cwd()]
        projects = discover_tree(roots, recursive=args.recursive, include=tuple(args.include), exclude=tuple(args.exclude))
        desired = []
        for project in projects:
            for name in clients:
                desired.extend(_specs_from_project(args, settings, project, name))
    discoveries = [_safe_discover(client) for client in clients.values()]
    plan = build_plan(desired, discoveries, prune=args.prune)
    if args.dry_run or not args.yes:
        diagnostic(f"plan: create {len(plan.create)}, replace {len(plan.replace)}, delete {len(plan.delete)}, matching {len(plan.matching)}")
        for note in plan.notes:
            diagnostic(note)
    if args.dry_run:
        rows: list[dict[str, object]] = [{"action": "create", "registry": spec.registry, "package": spec.package} for spec in plan.create]
        rows.extend({"action": "replace", "registry": spec.registry, "package": spec.package} for _current, spec in plan.replace)
        rows.extend({"action": "delete", "registry": item.registry, "package": item.package, "id": item.publisher_id} for item in plan.delete)
        _write(args, rows or [{"action": "none", "registry": "", "package": ""}])
        return 5 if rows else 0
    results = execute_plan(clients, plan, dry_run=False, replace=args.replace, prune=args.prune, confirm=_confirmer(args), rate_limit_seconds=settings.rate_limit_seconds, force=args.force)
    return _finish(args, results)


def _cmd_export(args: argparse.Namespace) -> int:
    document = export_document(_filtered(args))
    text = dump_document(document, _output_format(args) if _output_format(args) != "table" else "json")
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
        diagnostic(f"wrote {args.output}")
    else:
        sys.stdout.write(text)
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    _settings, clients = _context(args)
    results: list[OperationResult] = []
    for spec in read_import(Path(args.path)):
        client = clients.get(spec.registry)
        if client is None:
            results.append(_skipped(spec, f"{spec.registry} was not selected"))
            continue
        results.append(create_publisher(client, spec, dry_run=args.dry_run, replace=args.replace, confirm=_confirmer(args), force=args.force))
    return _finish(args, results)


def _cmd_config(args: argparse.Namespace) -> int:
    settings = load_settings(user_path=config_path_from_env())
    rows = []
    for name, registry in sorted(settings.registries.items()):
        rows.append(
            {
                "registry": name,
                "url": registry.url,
                "workflow": registry.workflow,
                "environment": registry.environment or "",
                "organisation": registry.organisation or "",
                "github_owner": registry.github_owner or "",
                "selected": name in settings.selected,
                "source": settings.source,
                "precedence": "command line > project file > pyproject > user config > built-in",
            }
        )
    _write(args, rows)
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    settings, clients = _context(args)
    project = Path(args.directory) if args.directory else Path.cwd()
    results = doctor(settings, clients, project=project)
    return _finish(args, results)


def _context(args: argparse.Namespace) -> tuple[Settings, dict[str, RegistryClient]]:
    settings = load_settings(user_path=config_path_from_env())
    names = _selected_registries(args, settings.selected)
    for name in names:
        settings.registry(name)
    return settings, _open_clients(settings, names, headless=bool(getattr(args, "headless", False) or settings.browser == "headless"), interactive=bool(getattr(args, "interactive", False)))


_MEMORY: dict[str, dict[str, MemoryRegistry]] = {}


def _open_clients(settings: Settings, names: list[str], *, headless: bool, interactive: bool) -> dict[str, RegistryClient]:
    backend = os.environ.get("PYPI_PUBLISHER_MANAGER_BACKEND", "browser")
    if backend == "memory":
        path = os.environ["PYPI_PUBLISHER_MANAGER_STATE"]
        cached = _MEMORY.get(path)
        if cached is None:
            cached = load_memory_file(path)
            _MEMORY[path] = cached
        return {name: cached[name] for name in names if name in cached}
    from lupaxa.pypi_publisher_manager.browser import PlaywrightRegistry

    del headless, interactive
    return {name: PlaywrightRegistry(name, settings.registry(name).url, timeout_seconds=settings.timeout_seconds, retries=settings.retries) for name in names}


def _selected_registries(args: argparse.Namespace, default: tuple[str, ...]) -> list[str]:
    names: list[str] = []
    if getattr(args, "both", False):
        names.extend(["pypi", "testpypi"])
    if getattr(args, "pypi", False):
        names.append("pypi")
    if getattr(args, "testpypi", False):
        names.append("testpypi")
    names.extend(getattr(args, "registry", []) or [])
    if not names:
        names.extend(default)
    unique: list[str] = []
    for name in names:
        if name not in unique:
            unique.append(name)
    return unique


def _filtered(args: argparse.Namespace) -> list[Publisher]:
    _settings, clients = _context(args)
    found: list[Publisher] = []
    for client in clients.values():
        found.extend(item for item in _collect(client.discover()) if _keeps(args, item))
    return found


def _collect(discovery: Discovery) -> list[Publisher]:
    if not discovery.complete:
        diagnostic(f"{discovery.registry}: discovery incomplete; results are not the full set")
    for name in discovery.inaccessible:
        diagnostic(f"{discovery.registry}: inaccessible {name}")
    return list(discovery.publishers)


def _keeps(args: argparse.Namespace, publisher: Publisher) -> bool:
    status = "Pending" if getattr(args, "pending", False) else "Active" if getattr(args, "active", False) else None
    ownership = PERSONAL if getattr(args, "personal", False) else "organisation" if getattr(args, "organisation", None) and not getattr(args, "project", None) else None
    organisation = getattr(args, "organisation", None)
    if getattr(args, "personal", False):
        organisation = None
        ownership = PERSONAL
    return (
        select(
            [publisher],
            status=status,
            ownership=ownership,
            organisation=organisation,
            package=_normalised_optional(getattr(args, "project", None)),
            owner=getattr(args, "owner", None),
            repository=getattr(args, "repository", None),
            workflow=getattr(args, "workflow", None),
            provider=getattr(args, "provider", None),
            publisher_id=getattr(args, "publisher_id", None),
        )
        != []
    )


def _spec_for(args: argparse.Namespace, settings: Settings, registry: str, project: LocalProject | None) -> PublisherSpec:
    defaults = settings.registry(registry)
    package = _normalised_optional(args.project) or (project.package if project else None)
    owner = args.owner or (project.owner if project else None) or defaults.github_owner
    repository = args.repository or (project.repository if project else None)
    if getattr(args, "pending", False) and getattr(args, "active", False):
        raise ValidationFailure("pass only one of --pending and --active")
    workflow, environment = select_publishing_workflow(
        tuple(project.workflows) if project else (),
        registry,
        filename=args.workflow,
        environment=args.environment,
        no_environment=bool(getattr(args, "no_environment", False)),
        configured_workflow=defaults.workflow or None,
        configured_environment=defaults.environment,
    )
    ownership, organisation = apply_personal_override("personal" if args.personal else "organisation" if args.organisation else None, args.organisation, defaults.organisation)
    if project is not None and project.ambiguous_owner and not args.owner:
        raise ValidationFailure("repository ownership is ambiguous; pass --owner")
    if not package or not owner or not repository:
        raise ValidationFailure("package, owner, and repository are required when they cannot be read from the current directory")
    if args.pending:
        status = "Pending"
    elif getattr(args, "active", False):
        status = "Active"
    else:
        status = AUTO_STATUS
    return PublisherSpec(registry, package, owner, repository, workflow, environment, ownership, organisation, GITHUB_ACTIONS, status)


def _specs_from_project(args: argparse.Namespace, settings: Settings, project: LocalProject, registry: str) -> list[PublisherSpec]:
    try:
        return [_spec_for(args, settings, registry, project)]
    except ValidationFailure as exc:
        diagnostic(str(exc))
        return []


def _safe_discover(client: RegistryClient) -> Discovery:
    try:
        return client.discover()
    except ToolError as exc:
        diagnostic(str(exc))
        return Discovery(client.capabilities().registry, (), (), False, (str(exc),))


def _confirmer(args: argparse.Namespace) -> Callable[[str], bool]:
    def confirm(message: str) -> bool:
        if not args.quiet:
            diagnostic(message)
        if args.yes or args.dry_run:
            return True
        if args.non_interactive:
            raise Cancelled("confirmation required; pass --yes")
        answer = input("Proceed? [y/N] ")
        if answer.strip().lower() not in {"y", "yes"}:
            raise Cancelled("cancelled")
        return True

    return confirm


def _finish(args: argparse.Namespace, results: list[OperationResult], settings_source: str = "") -> int:
    del settings_source
    emit_results(results, fmt=_output_format(args), colour=_colour(args))
    try:
        raise_if_partial(results)
    except ToolError:
        raise
    if results_need_attention(results):
        return 5 if args.command in {"audit", "sync"} else 1
    return 0


def _write(args: argparse.Namespace, rows: list[dict[str, object]]) -> None:
    text_format = _output_format(args)
    if args.output:
        from lupaxa.pypi_publisher_manager.exchange import dump_document as dump

        document = {"format_version": 1, "rows": rows}
        Path(args.output).write_text(dump(document, "json" if text_format == "table" else text_format) if text_format != "csv" else _csv_rows(rows), encoding="utf-8")
        return
    emit(rows, fmt=text_format, colour=_colour(args))


def _csv_rows(rows: list[dict[str, object]]) -> str:
    emit_buffer: list[str] = []
    saved = sys.stdout
    sys.stdout = _Collector(emit_buffer)
    try:
        emit(rows, fmt="csv", colour=False)
    finally:
        sys.stdout = saved
    return "".join(emit_buffer)


def _output_format(args: argparse.Namespace) -> str:
    if getattr(args, "format", None):
        return str(args.format)
    if getattr(args, "quiet", False):
        return "json"
    settings = load_settings(user_path=config_path_from_env())
    return settings.output_format


def _colour(args: argparse.Namespace) -> bool:
    return bool(sys.stdout.isatty() and not args.no_colour and _output_format(args) == "table")


def _normalised_optional(value: str | None) -> str | None:
    if not value:
        return None
    if any(char in value for char in "*?[]"):
        return value
    return normalise_package_name(value)


def _report_registry_differences(publishers: list[Publisher]) -> None:
    by_package: dict[str, list[Publisher]] = {}
    for publisher in publishers:
        by_package.setdefault(publisher.package, []).append(publisher)
    for package, group in by_package.items():
        identities = {publisher.identity()[2:] for publisher in group}
        registries = {publisher.registry for publisher in group}
        if len(registries) > 1 and len(identities) > 1:
            diagnostic(f"{package}: PyPI and TestPyPI configuration differs")


def _skipped(spec: PublisherSpec, message: str) -> OperationResult:
    from lupaxa.pypi_publisher_manager.models import STATUS_SKIPPED, OperationResult

    return OperationResult(STATUS_SKIPPED, spec.registry, spec.package, message)


class _Collector:
    def __init__(self, parts: list[str]) -> None:
        self.parts = parts

    def write(self, text: str) -> int:
        self.parts.append(text)
        return len(text)

    def flush(self) -> None:
        return None
