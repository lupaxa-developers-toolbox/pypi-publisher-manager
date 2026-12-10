"""Version shape only. The literal version is allowed to move."""

from __future__ import annotations

import re

from lupaxa.pypi_publisher_manager.version import __version__, get_version


def test_version_is_dotted_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", get_version())
    assert get_version() == __version__
