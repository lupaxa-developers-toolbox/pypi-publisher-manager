"""PEP 503 package-name normalisation."""

from __future__ import annotations

import re

_SEPARATORS = re.compile(r"[-_.]+")


def normalise_package_name(name: str) -> str:
    """Return the PEP 503 normalised form of a distribution name."""
    collapsed = _SEPARATORS.sub("-", name.strip()).lower()
    if not collapsed or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", collapsed):
        raise ValueError(f"invalid package name: {name}")
    return collapsed
