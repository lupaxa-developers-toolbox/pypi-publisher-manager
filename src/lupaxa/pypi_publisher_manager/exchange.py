"""Import and export publisher configuration. Credentials are never included."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import yaml

from lupaxa.pypi_publisher_manager.errors import ValidationFailure
from lupaxa.pypi_publisher_manager.models import EXPORT_FORMAT_VERSION, Publisher, PublisherSpec, redact
from lupaxa.pypi_publisher_manager.registry import _publisher_from_dict

_COLUMNS = ("registry", "package", "provider", "status", "ownership", "organisation", "owner", "repository", "workflow", "environment", "publisher_id")


def export_document(publishers: list[Publisher]) -> dict[str, object]:
    """Build a deterministic export document."""
    ordered = sorted(publishers, key=lambda item: item.identity() + (item.publisher_id,))
    return redact({"format_version": EXPORT_FORMAT_VERSION, "publishers": [item.to_dict() for item in ordered]})


def dump_document(document: dict[str, object], fmt: str) -> str:
    """Serialise an export document as JSON, YAML, or CSV."""
    if fmt == "json":
        return json.dumps(document, indent=2, sort_keys=True) + "\n"
    if fmt == "yaml":
        return str(yaml.safe_dump(document, sort_keys=True))
    if fmt == "csv":
        publishers = document.get("publishers")
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=list(_COLUMNS), extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        if isinstance(publishers, list):
            for row in publishers:
                if isinstance(row, dict):
                    writer.writerow({column: "" if row.get(column) is None else row.get(column) for column in _COLUMNS})
        return buffer.getvalue()
    raise ValidationFailure(f"unsupported export format: {fmt}")


def load_document(text: str, fmt: str) -> list[PublisherSpec]:
    """Read a JSON or YAML export, including a compatible hand-written file."""
    if fmt == "json":
        payload = json.loads(text)
    elif fmt == "yaml":
        payload = yaml.safe_load(text)
    else:
        raise ValidationFailure("import accepts json or yaml")
    if not isinstance(payload, dict):
        raise ValidationFailure("import file must be a mapping with format_version and publishers")
    version = payload.get("format_version")
    if version != EXPORT_FORMAT_VERSION:
        raise ValidationFailure(f"unsupported export format version: {version}")
    rows = payload.get("publishers")
    if not isinstance(rows, list):
        raise ValidationFailure("import file has no publishers list")
    specs: list[PublisherSpec] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValidationFailure("each publisher must be a mapping")
        publisher = _publisher_from_dict(row)
        if not publisher.package or not publisher.registry or not publisher.owner or not publisher.repository or not publisher.workflow:
            raise ValidationFailure(f"publisher entry for {publisher.package or '(missing package)'} is missing a required field")
        specs.append(
            PublisherSpec(
                publisher.registry,
                publisher.package,
                publisher.owner,
                publisher.repository,
                publisher.workflow,
                publisher.environment,
                publisher.ownership or "personal",
                publisher.organisation,
                publisher.provider or "github-actions",
                publisher.status or "Pending",
            )
        )
    return specs


def read_import(path: Path) -> list[PublisherSpec]:
    """Load an import file and choose the parser from its suffix."""
    fmt = "yaml" if path.suffix in {".yml", ".yaml"} else "json"
    return load_document(path.read_text(encoding="utf-8"), fmt)
