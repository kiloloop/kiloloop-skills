"""Write one skill's text-only plugin for Anthropic's plugin directory.

The directory refuses scripts from publishers it has not verified, so the plugin
is the skill's own SKILL.md without the sections about its script, plus the
listing files in integrations/claude-plugin/<skill>/. Nothing is written twice:
change the skill and rebuild.

Usage: python scripts/build_plugin_branch.py <skill> <empty-folder>
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Listing:
    # "## " sections of SKILL.md about files the plugin does not carry
    drop_sections: tuple[str, ...]
    # other files copied from the skill
    files: tuple[str, ...] = ()


LISTINGS = {
    "dispatch-brief": Listing(
        drop_sections=("Running the lint", "Limits"),
        files=("templates/brief.md",),
    ),
}


def without_sections(text: str, titles: tuple[str, ...]) -> str:
    """Remove each named "## " section, up to the next heading of that level."""
    kept: list[str] = []
    found: list[str] = []
    dropping = fenced = False
    for line in text.splitlines(keepends=True):
        if line.startswith("```"):
            fenced = not fenced
        elif line.startswith("## ") and not fenced:
            title = line[3:].strip()
            dropping = title in titles
            if dropping:
                found.append(title)
        if not dropping:
            kept.append(line)
    if sorted(found) != sorted(titles):
        raise ValueError(f"expected one of each section {titles}, found {found}")
    return "".join(kept).rstrip() + "\n"


def build(name: str, out: Path) -> list[Path]:
    """Write the plugin for ``name`` into ``out``, which must be empty or absent."""
    if name not in LISTINGS:
        raise ValueError(f"no listing for {name!r}; known: {', '.join(LISTINGS)}")
    if out.exists() and any(out.iterdir()):
        raise ValueError(f"{out} is not empty")

    listing = LISTINGS[name]
    skill = ROOT / "skills" / name
    source = ROOT / "integrations" / "claude-plugin" / name
    copies = {
        ".claude-plugin/plugin.json": source / "plugin.json",
        "README.md": source / "README.md",
        "PRIVACY.md": source / "PRIVACY.md",
        "LICENSE": ROOT / "LICENSE",
        **{f"skills/{name}/{file}": skill / file for file in listing.files},
    }
    instructions = without_sections(
        (skill / "SKILL.md").read_text(encoding="utf-8"), listing.drop_sections
    )

    for target, original in copies.items():
        (out / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, out / target)
    target = out / "skills" / name / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(instructions, encoding="utf-8", newline="\n")
    return sorted(path for path in out.rglob("*") if path.is_file())


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: build_plugin_branch.py <skill> <empty-folder>", file=sys.stderr)
        return 2
    try:
        written = build(argv[0], Path(argv[1]))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
