"""Check the text-only plugins built for Anthropic's plugin directory."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "build_plugin_branch", ROOT / "scripts" / "build_plugin_branch.py"
)
builder = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = builder
_spec.loader.exec_module(builder)

# Words that would point a reader at a file the plugin does not carry.
ABSENT = re.compile(r"\blint|\.py\b|python|scripts/|fixtures/|exit code", re.IGNORECASE)

# The directory refuses some wording, harmless or not, without saying which words.
# These patterns approximate its check from the text it has refused so far.
REFUSED = {
    "code block": r"^\s*(```|~~~)",
    "slash command": r"(?<![\w./)])/[a-z][\w-]*(:[\w-]+)?\b",
    "command-line option": r"(?<![\w-])--[a-z]",
    "variable": r"\$\{?\w",
    "install or download step": (
        r"(?i)\b(install\w*|download\w*|npm|npx|pip3?|brew|curl)\b"
    ),
    "settings or credentials": r"(?i)\b(settings|credentials?|tokens?|api keys?|hooks?)\b",
    "agent file": r"\b(CLAUDE|AGENTS)\.md\b|\.mcp\.json",
    "character code": r"&#?\w+;",
    "bare address": r"https?://|\bwww\.|\b\w+\.(com|ai|dev|io|org)\b",
}
README_LINK = re.compile(r"\[([^\]]+)\]\(https://[^)\s]+\)")


def refused_wording(text: str, *, links_allowed: bool = False) -> dict[str, str]:
    """Map each kind of refused wording in ``text`` to its first match."""
    if links_allowed:  # the address may stay, but its label is read like other text
        text = README_LINK.sub(r"\1", text)
    return {
        kind: match.group().strip()
        for kind, pattern in REFUSED.items()
        if (match := re.search(pattern, text, re.MULTILINE))
    }


@pytest.fixture(params=sorted(builder.LISTINGS))
def plugin(request: pytest.FixtureRequest, tmp_path: Path) -> tuple[str, Path]:
    out = tmp_path / "plugin"
    builder.build(request.param, out)
    return request.param, out


def test_holds_only_text_files_it_names(plugin: tuple[str, Path]) -> None:
    name, out = plugin
    files = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()}
    assert files == {
        ".claude-plugin/plugin.json",
        "LICENSE",
        "PRIVACY.md",
        "README.md",
        f"skills/{name}/SKILL.md",
        *(f"skills/{name}/{file}" for file in builder.LISTINGS[name].files),
    }
    assert not [f for f in files if not f.endswith((".md", ".json", "LICENSE"))]


def test_mentions_nothing_it_does_not_carry(plugin: tuple[str, Path]) -> None:
    _, out = plugin
    for path in out.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert not ABSENT.search(text), (path.name, ABSENT.search(text))
        assert not re.search(r"\$\{?[A-Z][A-Z0-9_]{2,}", text), path.name
        for target in re.findall(r"\]\(([^)]+)\)", text):
            local = (path.parent / target).resolve()
            assert target.startswith("https://") or (
                local.is_file() and local.is_relative_to(out.resolve())
            ), (path.name, target)


def test_text_passes_the_directory_word_check(plugin: tuple[str, Path]) -> None:
    _, out = plugin
    for path in out.rglob("*.md"):
        found = refused_wording(
            path.read_text(encoding="utf-8"),
            links_allowed=path
            == out / "README.md",  # the one file whose links may stay
        )
        assert not found, (path.name, found)


@pytest.mark.parametrize(
    ("text", "links_allowed", "kinds"),
    [
        ("Check each step of the pipeline.", False, set()),
        ("Get it with pip first.", False, {"install or download step"}),
        ("Get it with pip3 first.", False, {"install or download step"}),
        ("Two installations need it.", False, {"install or download step"}),
        ("See [the guide](https://example.com/guide).", True, set()),
        ("See [the guide](https://example.com/guide).", False, {"bare address"}),
        (
            "See [how to install it](https://example.com/guide).",
            True,
            {"install or download step"},
        ),
    ],
)
def test_word_check_reads_whole_words_and_link_labels(
    text: str, links_allowed: bool, kinds: set[str]
) -> None:
    assert refused_wording(text, links_allowed=links_allowed).keys() == kinds


def test_manifest_and_front_matter_name_the_skill(plugin: tuple[str, Path]) -> None:
    name, out = plugin
    manifest = json.loads((out / ".claude-plugin/plugin.json").read_text("utf-8"))
    instructions = (out / f"skills/{name}/SKILL.md").read_text(encoding="utf-8")
    front_matter = yaml.safe_load(instructions.split("\n---", 1)[0][3:])

    assert manifest["name"] == name
    assert manifest["author"] == {"name": "Kiloloop"}
    assert front_matter.keys() == {"name", "description"}
    assert front_matter["name"] == name
    # Its links are recorded at submission and cannot be corrected afterwards.
    for link in ("documentationUrl", "privacyPolicyUrl"):
        assert f"/claude-plugin-{name}/plugins/{name}" in manifest[link]


def test_drops_whole_sections_and_keeps_the_rest() -> None:
    text = "# T\n\n## A\n\n```\n## B\n```\n\n## B\n\nb\n\n### B1\n\n## C\n\nc\n"
    kept = "# T\n\n## A\n\n```\n## B\n```\n\n## C\n\nc\n"
    assert builder.without_sections(text, ("B",)) == kept
    with pytest.raises(ValueError, match="expected one of each"):
        builder.without_sections(text, ("B", "Renamed"))


def test_builds_a_skill_with_no_other_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    listing = tmp_path / "integrations" / "claude-plugin" / "example"
    skill = tmp_path / "skills" / "example"
    listing.mkdir(parents=True)
    skill.mkdir(parents=True)
    for path in (
        *(listing / file for file in ("plugin.json", "README.md", "PRIVACY.md")),
        skill / "SKILL.md",
        tmp_path / "LICENSE",
    ):
        path.write_text("text\n", encoding="utf-8")
    monkeypatch.setattr(builder, "ROOT", tmp_path)
    monkeypatch.setattr(
        builder, "LISTINGS", {"example": builder.Listing(drop_sections=())}
    )

    builder.build("example", tmp_path / "out")
    built = tmp_path / "out" / "skills" / "example" / "SKILL.md"
    assert built.read_text(encoding="utf-8") == "text\n"


def test_refuses_a_folder_with_files_in_it(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("mine", encoding="utf-8")
    with pytest.raises(ValueError, match="not empty"):
        builder.build("dispatch-brief", tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == ["keep.txt"]
