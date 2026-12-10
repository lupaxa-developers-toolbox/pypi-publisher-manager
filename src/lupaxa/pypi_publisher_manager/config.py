"""User and project configuration, and the precedence that joins them."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from lupaxa.pypi_publisher_manager.errors import ValidationFailure

BUILTIN_URLS = {"pypi": "https://pypi.org", "testpypi": "https://test.pypi.org"}
USER_CONFIG = Path.home() / ".config" / "pypi-publisher-manager" / "config.toml"
PROJECT_CONFIG_NAME = ".pypi-publisher-manager.toml"


@dataclass(frozen=True)
class RegistryDefaults:
    """Defaults that belong to one registry and are never copied onto another."""

    name: str
    url: str
    workflow: str
    environment: str | None = None
    organisation: str | None = None
    github_owner: str | None = None


@dataclass(frozen=True)
class Settings:
    """The effective configuration after precedence has been applied."""

    registries: dict[str, RegistryDefaults]
    selected: tuple[str, ...] = ("pypi",)
    output_format: str = "table"
    browser: str = "visible"
    confirm: bool = True
    timeout_seconds: float = 120
    retries: int = 1
    rate_limit_seconds: float = 0
    source: str = "built-in"

    def registry(self, name: str) -> RegistryDefaults:
        """Return one registry's defaults."""
        try:
            return self.registries[name]
        except KeyError as exc:
            raise ValidationFailure(f"unknown registry: {name}") from exc


@dataclass
class RawConfig:
    """One configuration file, before it is merged."""

    registries: dict[str, dict[str, str]] = field(default_factory=dict)
    values: dict[str, object] = field(default_factory=dict)
    path: str = ""


def built_in() -> Settings:
    """Return the defaults used when no configuration file exists."""
    registries = {name: RegistryDefaults(name, url, "") for name, url in BUILTIN_URLS.items()}
    return Settings(registries)


def load_settings(start: Path | None = None, *, user_path: Path | None = None) -> Settings:
    """Load built-in, user, project, and pyproject configuration. Later layers win per field."""
    settings = built_in()
    user = read_toml(user_path or USER_CONFIG)
    if user is not None:
        settings = merge(settings, user, source=str(user_path or USER_CONFIG))
    root = (start or Path.cwd()).resolve()
    project_file = root / PROJECT_CONFIG_NAME
    project = read_toml(project_file)
    if project is not None:
        settings = merge(settings, project, source=str(project_file))
    pyproject = _tool_table(root / "pyproject.toml")
    if pyproject is not None:
        settings = merge(settings, pyproject, source=str(root / "pyproject.toml"))
    return settings


def read_toml(path: Path) -> RawConfig | None:
    """Read a TOML file. A missing file is not an error."""
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValidationFailure(f"invalid configuration file {path}: {exc}") from exc
    return _raw_from_mapping(data, str(path))


def _tool_table(path: Path) -> RawConfig | None:
    if not path.is_file():
        return None
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValidationFailure(f"invalid configuration file {path}: {exc}") from exc
    tool = data.get("tool")
    if not isinstance(tool, dict):
        return None
    table = tool.get("pypi-publisher-manager")
    if not isinstance(table, dict):
        return None
    return _raw_from_mapping(table, str(path))


def _raw_from_mapping(data: dict[str, object], path: str) -> RawConfig:
    registries = data.get("registries")
    parsed: dict[str, dict[str, str]] = {}
    if isinstance(registries, dict):
        for name, body in registries.items():
            if isinstance(body, dict):
                parsed[str(name)] = {str(key): str(value) for key, value in body.items() if value is not None}
    values = {key: value for key, value in data.items() if key != "registries"}
    return RawConfig(parsed, values, path)


def merge(base: Settings, raw: RawConfig, *, source: str) -> Settings:
    """Overlay one file onto an existing settings object. Empty strings do not erase defaults."""
    registries = dict(base.registries)
    for name, body in raw.registries.items():
        current = registries.get(name) or RegistryDefaults(name, body.get("url") or "", body.get("workflow") or "")
        url = body.get("url") or current.url
        if url and not url.startswith("https://"):
            raise ValidationFailure(f"{source}: registry {name} must use https")
        workflow = body.get("workflow") or current.workflow
        environment = body.get("environment", current.environment or "")
        organisation = body.get("organisation", body.get("organization", current.organisation or ""))
        github_owner = body.get("github_owner", current.github_owner or "")
        registries[name] = RegistryDefaults(name, url, workflow, environment or None, organisation or None, github_owner or None)
    values = raw.values
    selected = base.selected
    if "default_registries" in values:
        selected = _string_tuple(values["default_registries"], f"{source}: default_registries")
    output_format = _string(values.get("output_format"), base.output_format)
    browser = _string(values.get("browser"), base.browser)
    if browser not in {"visible", "headless"}:
        raise ValidationFailure(f"{source}: browser must be visible or headless")
    if output_format not in {"table", "json", "yaml", "csv"}:
        raise ValidationFailure(f"{source}: output_format must be table, json, yaml, or csv")
    confirm = base.confirm if "confirm" not in values else bool(values["confirm"])
    timeout_seconds = _number(values.get("timeout_seconds"), base.timeout_seconds, f"{source}: timeout_seconds")
    retries = int(_number(values.get("retries"), base.retries, f"{source}: retries"))
    rate_limit_seconds = _number(values.get("rate_limit_seconds"), base.rate_limit_seconds, f"{source}: rate_limit_seconds")
    if retries < 0 or timeout_seconds <= 0 or rate_limit_seconds < 0:
        raise ValidationFailure(f"{source}: timeout, retries, and rate limit must be non-negative, and timeout must be positive")
    return replace(
        base,
        registries=registries,
        selected=selected,
        output_format=output_format,
        browser=browser,
        confirm=confirm,
        timeout_seconds=timeout_seconds,
        retries=retries,
        rate_limit_seconds=rate_limit_seconds,
        source=source,
    )


def apply_personal_override(spec_ownership: str | None, spec_organisation: str | None, default_organisation: str | None) -> tuple[str, str | None]:
    """An explicit personal choice wins over an organisation default. An organisation is never implied after a failure."""
    if spec_ownership == "personal":
        return "personal", None
    if spec_organisation:
        return "organisation", spec_organisation
    if spec_ownership == "organisation":
        if not default_organisation:
            raise ValidationFailure("organisation ownership needs an organisation name")
        return "organisation", default_organisation
    if default_organisation:
        return "organisation", default_organisation
    return "personal", None


def config_path_from_env() -> Path | None:
    """Return a test or operator override for the user configuration path."""
    value = os.environ.get("PYPI_PUBLISHER_MANAGER_CONFIG")
    return Path(value) if value else None


def _string(value: object, fallback: str) -> str:
    return fallback if value is None else str(value)


def _string_tuple(value: object, label: str) -> tuple[str, ...]:
    if isinstance(value, str):
        return tuple(part.strip() for part in value.split(",") if part.strip())
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return tuple(value)
    raise ValidationFailure(f"{label} must be a list of registry names")


def _number(value: object, fallback: float, label: str) -> float:
    if value is None:
        return fallback
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValidationFailure(f"{label} must be a number")
    return float(value)
