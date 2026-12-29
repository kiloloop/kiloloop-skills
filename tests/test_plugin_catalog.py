"""Keep the Claude Code plugin catalog in step with the skills it lists.

Claude Code gives an installed user a new copy of a plugin only when its version
changes. A skill that ships new files under its old version therefore reaches
nobody who already has it, and nothing reports the miss.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path(".claude-plugin", "marketplace.json")
PUBLISHED_URL = "https://github.com/kiloloop/kiloloop-skills.git"


def git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        text=True,
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout


def version_key(version: str) -> tuple[int, ...]:
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), f"not X.Y.Z: {version!r}"
    return tuple(map(int, version.split(".")))


def load_plugins(root: Path) -> list[dict]:
    return json.loads((root / CATALOG).read_text(encoding="utf-8"))["plugins"]


def skill_versions(root: Path) -> dict[str, str]:
    return {
        plugin["name"]: plugin["version"]
        for plugin in load_plugins(root)
        if isinstance(plugin["source"], str)
    }


def unversioned_changes(root: Path, published: Path) -> list[str]:
    """Name each skill that differs from its published copy without a newer version."""
    released = skill_versions(published)
    problems = []
    for name, version in skill_versions(root).items():
        if name not in released or version_key(version) > version_key(released[name]):
            continue
        changed = git(
            f"--git-dir={published / '.git'}",
            "--work-tree=.",
            "status",
            "--porcelain",
            "--untracked-files=all",
            "--",
            f"skills/{name}",
            cwd=root,
        )
        if changed:
            problems.append(
                f"{name} differs from the published copy but is still {version}; "
                f"set its version in {CATALOG} to the next release:\n{changed}"
            )
    return problems


def test_catalog_lists_every_skill_once() -> None:
    plugins = load_plugins(ROOT)
    names = [plugin["name"] for plugin in plugins]
    local = {p["name"]: p["source"] for p in plugins if isinstance(p["source"], str)}
    skills = [path.name for path in (ROOT / "skills").iterdir() if path.is_dir()]

    assert len(names) == len(set(names))
    assert local == {name: f"./skills/{name}" for name in skills}
    # A plugin.json inside a skill would silently override the catalog's version.
    assert not list((ROOT / "skills").glob("*/.claude-plugin/plugin.json"))


def test_outside_plugins_use_a_full_https_address() -> None:
    # The short owner/repo form can fail where GitHub refuses the user's SSH key.
    for plugin in load_plugins(ROOT):
        if not isinstance(plugin["source"], str):
            assert plugin["source"]["url"].startswith("https://"), plugin["name"]


def test_versions_match_a_changelog_release() -> None:
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    releases = re.findall(r"^## \[(\d+\.\d+\.\d+)\]", changelog, re.MULTILINE)
    latest = max(map(version_key, releases))

    for name, version in skill_versions(ROOT).items():
        assert version in releases or version_key(version) > latest, (
            f"{name} is {version}, which is not a release in CHANGELOG.md; "
            "use the release that ships its latest change"
        )


def test_changed_skills_have_a_new_version(tmp_path: Path) -> None:
    published = tmp_path / "published"
    git("clone", "--quiet", "--depth=1", PUBLISHED_URL, str(published), cwd=tmp_path)
    if not (published / CATALOG).is_file():
        pytest.skip("no catalog has been published yet")

    problems = unversioned_changes(ROOT, published)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize(
    ("change", "version", "caught"),
    [
        ("none", "1.0.0", False),
        ("edit", "1.0.0", True),
        ("add", "1.0.0", True),
        ("delete", "1.0.0", True),
        ("edit", "0.9.0", True),
        ("edit", "1.0.1", False),
        ("edit", "1.0.10", False),
    ],
)
def test_check_catches_a_forgotten_version(
    tmp_path: Path, change: str, version: str, caught: bool
) -> None:
    def write_tree(root: Path, example_version: str) -> Path:
        skill = root / "skills" / "example"
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text("original\n", encoding="utf-8")
        (skill / "notes.md").write_text("notes\n", encoding="utf-8")
        (root / CATALOG).parent.mkdir()
        entry = {
            "name": "example",
            "source": "./skills/example",
            "version": example_version,
        }
        (root / CATALOG).write_text(json.dumps({"plugins": [entry]}), encoding="utf-8")
        return skill

    published, current = tmp_path / "published", tmp_path / "current"
    write_tree(published, "1.0.0")
    git("init", "--quiet", cwd=published)
    git("add", "--all", cwd=published)
    git(
        *("-c", "user.name=Example", "-c", "user.email=example@example.com"),
        *("-c", "commit.gpgsign=false", "commit", "--quiet", "--message=release"),
        cwd=published,
    )
    skill = write_tree(current, version)
    if change == "edit":
        (skill / "SKILL.md").write_text("changed\n", encoding="utf-8")
    elif change == "add":
        (skill / "extra.md").write_text("extra\n", encoding="utf-8")
    elif change == "delete":
        (skill / "notes.md").unlink()

    assert bool(unversioned_changes(current, published)) is caught
