"""Two copies of the INAV Surfwing, each with one change, to find what makes it pull right.

``docs/autoland.md``, E10. Run it with the folder of the installed aircraft::

    pixi run python aircraft/surfwing-copies/make_copies.py "<X-Plane 12>/Aircraft/Extra Aircraft/NK_FPVSurfwing"

The copies go beside it. The original is only read, and an existing copy is never overwritten.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ACF = "NK_FPVSW.acf"
NAME = ("acf/_name", "INAV Surfwing")
#: Folder suffix: the aircraft's new name, and (property, old value, new value).
COPIES: dict[str, tuple[str, tuple[tuple[str, str, str], ...]]] = {
    "part58-straight": (
        "INAV Surfwing TEST part 58 straight",
        (
            ("_part/58/_part_x", "0.109999985", "0.0"),
            ("_part/58/_part_phi", "90.0", "0.0"),
            ("_part/58/_part_the", "-8.0", "0.0"),
        ),
    ),
    "prop-reversed": (
        "INAV Surfwing TEST prop reversed",
        (("_prop/0/_prop_dir", "1.0", "-1.0"),),
    ),
}


def edit(text: bytes, changes: tuple[tuple[str, str, str], ...]) -> bytes:
    """Replace each property's line; each must be there exactly once with its old value."""
    for key, old, new in changes:
        line = f"\nP {key} {old}\n".encode()
        if text.count(line) != 1:
            raise SystemExit(f"{key} is not {old} in this model: nothing written")
        text = text.replace(line, f"\nP {key} {new}\n".encode())
    return text


def main() -> None:
    source = Path(sys.argv[1])
    original = (source / ACF).read_bytes()
    made = {
        source.with_name(f"{source.name}_{suffix}"): edit(original, (*changes, (*NAME, name)))
        for suffix, (name, changes) in COPIES.items()
    }
    for folder in made:
        if folder.exists():
            raise SystemExit(f"{folder} exists already: nothing written")
    for folder, text in made.items():
        shutil.copytree(source, folder, ignore=shutil.ignore_patterns("*.acf", "*.acf~"))
        (folder / ACF).write_bytes(text)
        print(folder)


if __name__ == "__main__":
    main()
