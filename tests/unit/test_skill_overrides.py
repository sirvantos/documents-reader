"""The project's changes to generated Spec Kit skills are listed and present (feature 15, R-9).

Spec Kit regenerates `.claude/skills/speckit-*` on upgrade. Every project change to them is
listed in `CLAUDE.md` («Model routing», restorable overrides) so it can be restored; these
tests keep the list and the files in step.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SKILLS = REPO / ".claude" / "skills"
PARAGRAPH = "**Project override (documents-reader):**"
ENTRY = re.compile(r"^\s*- `(speckit-[a-z]+)`: (.*)$")
FIELD = re.compile(r"`(model|context|background): ([\w-]+)`")
ROUTED_FIELDS = ("model", "context", "background")


def listed() -> dict[str, tuple[dict[str, str], bool]]:
    """Skill → (frontmatter fields, has the paragraph) from CLAUDE.md."""
    entries: dict[str, tuple[dict[str, str], bool]] = {}
    for line in (REPO / "CLAUDE.md").read_text(encoding="utf-8").splitlines():
        match = ENTRY.match(line)
        if match:
            fields = dict(FIELD.findall(match[2]))
            entries[match[1]] = (fields, "Project override" in match[2])
    return entries


def frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    result = {}
    for line in head.splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            result[key.strip()] = value.strip()
    return result


def test_the_list_names_the_known_overrides() -> None:
    entries = listed()
    assert {"speckit-clarify", "speckit-analyze", "speckit-implement"} <= set(entries)
    assert entries["speckit-clarify"] == ({"model": "fable"}, True)
    assert entries["speckit-analyze"] == (
        {"model": "fable", "context": "fork", "background": "false"},
        False,
    )
    assert entries["speckit-implement"][1]
    assert entries["speckit-plan"] == ({}, True)  # lesson L-10, feature 15 T031


def test_each_listed_override_is_in_its_skill() -> None:
    for skill, (fields, paragraph) in listed().items():
        path = SKILLS / skill / "SKILL.md"
        assert path.is_file(), skill
        head = frontmatter(path)
        for key, value in fields.items():
            assert head.get(key) == value, f"{skill}: {key}"
        if paragraph:
            assert PARAGRAPH in path.read_text(encoding="utf-8"), skill


def test_every_override_in_the_skills_is_listed() -> None:
    entries = listed()
    for path in sorted(SKILLS.glob("speckit-*/SKILL.md")):
        skill = path.parent.name
        fields, paragraph = entries.get(skill, ({}, False))
        if PARAGRAPH in path.read_text(encoding="utf-8"):
            assert paragraph, f"{skill}: paragraph not listed in CLAUDE.md"
        head = frontmatter(path)
        for key in ROUTED_FIELDS:
            if key in head:
                assert fields.get(key) == head[key], f"{skill}: {key} not listed in CLAUDE.md"


def test_the_review_skill_is_the_projects_own() -> None:
    path = SKILLS / "docreader-review" / "SKILL.md"
    assert path.is_file()
    head = frontmatter(path)
    assert head.get("name") == "docreader-review"
    assert "model" not in head  # read by reviewers on their own models
    assert len(path.read_text(encoding="utf-8").splitlines()) <= 80
