"""The licence check: what passes, what is refused, and how narrow an exception is."""

from __future__ import annotations

import pytest

from scripts.check_licences import Package, allowed, python_packages


@pytest.mark.parametrize(
    ("name", "licence", "passes"),
    [
        ("anything", "MIT", True),
        ("anything", "Apache-2.0 OR GPL-3.0-only", True),  # a choice needs one side
        ("anything", "MIT AND BSD-3-Clause", True),
        ("anything", "MIT AND GPL-3.0-only", False),  # a sum needs every part
        ("anything", "(MIT OR CC0-1.0)", True),
        ("anything", "GPL-3.0-only", False),
        ("anything", "AGPL-3.0-or-later", False),
        ("anything", "", False),  # a package that names no licence is refused
        ("psycopg", "LGPL-3.0-only", True),  # named, with its reason
        ("some-other-driver", "LGPL-3.0-only", False),  # the exception is for one package
        ("psycopg", "GPL-3.0-only", False),  # and for one licence
        ("lightningcss-linux-x64-gnu", "MPL-2.0", True),  # one tool, a package per platform
        ("hypothesis", "MPL-2.0", True),
        ("a-new-mpl-package", "MPL-2.0", False),
    ],
)
def test_a_licence_passes_only_from_the_allow_list_or_a_named_exception(
    name: str, licence: str, passes: bool
) -> None:
    assert allowed(Package(name, licence)) is passes


def test_every_installed_python_package_names_a_licence_and_it_is_allowed() -> None:
    packages = python_packages()
    assert len(packages) > 30
    assert [package for package in packages if not allowed(package)] == []
