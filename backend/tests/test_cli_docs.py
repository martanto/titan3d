"""wiki/CLI-Reference.md lists every command, argument and option of the CLI."""

import re
from pathlib import Path
from collections.abc import Iterator

import click
import pytest

from titan3d.cli import main


TEXT = (Path(__file__).parents[2] / "wiki" / "CLI-Reference.md").read_text("utf-8")
SECTIONS = {
    part.split("`", 1)[0]: re.split(r"\n#{2,3} ", part, maxsplit=1)[0]
    for part in TEXT.split("\n### `titan3d ")[1:]
}


def commands(group: click.Group, path: str = "") -> Iterator[tuple[str, click.Command]]:
    for name, command in group.commands.items():
        full = f"{path} {name}".strip()
        if isinstance(command, click.Group):
            yield from commands(command, full)
        else:
            yield full, command


COMMANDS = dict(commands(main))


def test_every_command_has_a_section() -> None:
    assert set(SECTIONS) == set(COMMANDS)


@pytest.mark.parametrize("name", COMMANDS)
def test_options_match(name: str) -> None:
    first_cells = re.findall(r"^\| (`.+?`) \|", SECTIONS[name], re.M)
    documented = {o for cell in first_cells for o in re.findall(r"`([^`]+)`", cell)}
    expected = set()
    for p in COMMANDS[name].params:
        if isinstance(p, click.Argument):
            expected.add(f"{(p.name or '').upper()}{'...' if p.nargs == -1 else ''}")
        else:
            expected.update([*p.opts, *p.secondary_opts])
    assert documented == expected


def test_contents_link_to_the_sections() -> None:
    headings = re.findall(r"^#{2,3} (.+)$", TEXT, re.M)
    anchors = {re.sub(r"[^\w\- ]", "", h.lower()).replace(" ", "-") for h in headings}
    links = set(re.findall(r"\]\(#([^)]+)\)", TEXT))
    assert links <= anchors
