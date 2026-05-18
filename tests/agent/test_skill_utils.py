"""Tests for agent/skill_utils.py — extract_skill_conditions metadata handling."""

from pathlib import Path

from agent.skill_utils import extract_skill_conditions, iter_skill_index_files


def test_metadata_as_dict_with_hermes():
    """Normal case: metadata is a dict containing hermes keys."""
    frontmatter = {
        "metadata": {
            "hermes": {
                "fallback_for_toolsets": ["toolset_a"],
                "requires_toolsets": ["toolset_b"],
                "fallback_for_tools": ["tool_x"],
                "requires_tools": ["tool_y"],
            }
        }
    }
    result = extract_skill_conditions(frontmatter)
    assert result["fallback_for_toolsets"] == ["toolset_a"]
    assert result["requires_toolsets"] == ["toolset_b"]
    assert result["fallback_for_tools"] == ["tool_x"]
    assert result["requires_tools"] == ["tool_y"]


def test_metadata_as_string_does_not_crash():
    """Bug case: metadata is a non-dict truthy value (e.g. a YAML string)."""
    frontmatter = {"metadata": "some text"}
    result = extract_skill_conditions(frontmatter)
    assert result == {
        "fallback_for_toolsets": [],
        "requires_toolsets": [],
        "fallback_for_tools": [],
        "requires_tools": [],
    }


def test_metadata_as_none():
    """metadata key is present but set to null/None."""
    frontmatter = {"metadata": None}
    result = extract_skill_conditions(frontmatter)
    assert result == {
        "fallback_for_toolsets": [],
        "requires_toolsets": [],
        "fallback_for_tools": [],
        "requires_tools": [],
    }


def test_metadata_missing_entirely():
    """metadata key is absent from frontmatter."""
    frontmatter = {"name": "my-skill", "description": "Does stuff."}
    result = extract_skill_conditions(frontmatter)
    assert result == {
        "fallback_for_toolsets": [],
        "requires_toolsets": [],
        "fallback_for_tools": [],
        "requires_tools": [],
    }


# ── iter_skill_index_files: backup-directory exclusion (#25113) ───────────


def _touch(path: Path, content: str = "x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def test_iter_skill_index_files_skips_bak_sibling_dir(tmp_path):
    # Live skill alongside a `.bak-<timestamp>` snapshot left over from
    # `hermes profile`/`hermes update`. The live file must be the only
    # one yielded — the backup must not shadow it.
    live = tmp_path / "core" / "my-skill" / "SKILL.md"
    bak = tmp_path / "core" / ".bak-20260510_233500" / "my-skill" / "SKILL.md"
    _touch(live, "live")
    _touch(bak, "stale")

    result = [p.read_text() for p in iter_skill_index_files(tmp_path, "SKILL.md")]
    assert result == ["live"]


def test_iter_skill_index_files_skips_backup_suffix_in_skill_name(tmp_path):
    # `<skill_name>.bak-<suffix>` pattern that the convergence skill
    # uses for in-place backups (#25113 lists both forms).
    live = tmp_path / "profiles" / "hermes-profile-convergence" / "SKILL.md"
    bak = (
        tmp_path
        / "profiles"
        / "hermes-profile-convergence.bak-skill-refinement-20260510_234206"
        / "SKILL.md"
    )
    _touch(live, "v3")
    _touch(bak, "v2")

    result = [p.read_text() for p in iter_skill_index_files(tmp_path, "SKILL.md")]
    assert result == ["v3"]


def test_iter_skill_index_files_skips_dot_backup_dir(tmp_path):
    # ``.backup-*`` is the documented sibling pattern.
    live = tmp_path / "a-skill" / "SKILL.md"
    bak = tmp_path / ".backup-20260510" / "a-skill" / "SKILL.md"
    _touch(live, "live")
    _touch(bak, "stale")

    result = [p.read_text() for p in iter_skill_index_files(tmp_path, "SKILL.md")]
    assert result == ["live"]


def test_iter_skill_index_files_keeps_legit_names_containing_bak(tmp_path):
    # The exclusion uses ``.bak-`` / ``.backup-`` (with the trailing
    # dash) so legitimate names like ``lookback-tool`` or
    # ``notebook-skill`` are NOT collateral.
    _touch(tmp_path / "lookback-tool" / "SKILL.md", "ok-1")
    _touch(tmp_path / "notebook-skill" / "SKILL.md", "ok-2")
    _touch(tmp_path / "bak-without-dot" / "SKILL.md", "ok-3")

    result = sorted(p.read_text() for p in iter_skill_index_files(tmp_path, "SKILL.md"))
    assert result == ["ok-1", "ok-2", "ok-3"]
