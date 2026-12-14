"""Smoke test: the packages import from the pixi environment."""

import bridge
import harness


def test_packages_import() -> None:
    assert bridge.__doc__
    assert harness.__doc__
