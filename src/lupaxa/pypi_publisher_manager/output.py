"""Terminal tables and machine-readable output. Diagnostics stay off stdout."""

from __future__ import annotations

import json
import sys

import yaml

from lupaxa.pypi_publisher_manager.models import STATUS_FAILED, STATUS_MISSING, OperationResult, Publisher

_COLOURS = {
    "Active": "32",
    "Pending": "33",
    "Created": "32",
    "Updated": "32",
    "Deleted": "32",
    "Matching": "32",
    "Skipped": "36",
    "Conflict": "33",
    "Duplicate": "33",
    "Missing": "33",
    "Failed": "31",
    "Unverified": "31",
    "Inaccessible": "31",
    "Unsupported": "35",
}


def emit(rows: list[dict[str, object]], *, fmt: str, colour: bool) -> None:
    """Write records to stdout in the requested format."""
    if fmt == "json":
        sys.stdout.write(json.dumps(rows, indent=2, sort_keys=True) + "\n")
        return
    if fmt == "yaml":
        sys.stdout.write(yaml.safe_dump(rows, sort_keys=True))
        return
    if fmt == "csv":
        sys.stdout.write(_csv(rows))
        return
    sys.stdout.write(render_table(rows, colour=colour))


def emit_results(results: list[OperationResult], *, fmt: str, colour: bool) -> None:
    """Write operation results and a short summary."""
    rows = [_result_row(item) for item in results]
    emit(rows, fmt=fmt, colour=colour)
    if fmt == "table":
        counts: dict[str, int] = {}
        for item in results:
            counts[item.status] = counts.get(item.status, 0) + 1
        summary = ", ".join(f"{name} {count}" for name, count in sorted(counts.items())) or "nothing to report"
        sys.stdout.write(f"\nsummary: {summary}\n")


def render_table(rows: list[dict[str, object]], *, colour: bool) -> str:
    """Render a plain-text table."""
    if not rows:
        return "no publishers\n"
    columns = list(rows[0])
    widths = {column: len(column) for column in columns}
    rendered: list[dict[str, str]] = []
    for source in rows:
        current: dict[str, str] = {}
        for column in columns:
            text = "" if source.get(column) is None else str(source.get(column))
            if colour and column == "status":
                text = _paint(text)
            current[column] = text
            widths[column] = max(widths[column], len(_strip_ansi(text)))
        rendered.append(current)
    header = "  ".join(column.ljust(widths[column]) for column in columns)
    rule = "  ".join("-" * widths[column] for column in columns)
    lines = [header, rule]
    for line in rendered:
        lines.append("  ".join(line[column].ljust(widths[column] + len(line[column]) - len(_strip_ansi(line[column]))) for column in columns))
    return "\n".join(lines) + "\n"


def publisher_row(publisher: Publisher) -> dict[str, object]:
    """Columns for the default listing."""
    return {
        "status": publisher.status,
        "registry": publisher.registry,
        "package": publisher.package,
        "ownership": publisher.ownership,
        "organisation": publisher.organisation or "",
        "owner": publisher.owner,
        "repository": publisher.repository,
        "workflow": publisher.workflow,
        "environment": publisher.environment or "",
        "provider": publisher.provider,
        "id": publisher.publisher_id,
    }


def _csv(rows: list[dict[str, object]]) -> str:
    import csv
    import io

    if not rows:
        return ""
    columns = list(rows[0])
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=columns, lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({column: "" if row.get(column) is None else row.get(column) for column in columns})
    return buffer.getvalue()


def diagnostic(message: str) -> None:
    """Write a progress or diagnostic line to stderr so stdout can stay machine-readable."""
    sys.stderr.write(message.rstrip() + "\n")


def _result_row(result: OperationResult) -> dict[str, object]:
    return {"status": result.status, "registry": result.registry, "package": result.package, "message": result.message, "publisher_id": result.publisher.publisher_id if result.publisher else ""}


def _paint(status: str) -> str:
    code = _COLOURS.get(status)
    if code is None:
        return status
    return f"\033[{code}m{status}\033[0m"


def _strip_ansi(text: str) -> str:
    return text.replace("\033[0m", "").replace("\033[31m", "").replace("\033[32m", "").replace("\033[33m", "").replace("\033[35m", "").replace("\033[36m", "")


def results_need_attention(results: list[OperationResult]) -> bool:
    """Return whether the process should exit with the differences code."""
    return any(item.status in {STATUS_MISSING, STATUS_FAILED, "Conflict", "Duplicate"} for item in results)
