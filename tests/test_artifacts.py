import os
from pathlib import Path

from devboss.config import DevbossConfig
from devboss.tools.artifacts import find_latest_report, report_path, resolve_artifacts_root
from devboss.tools.memory import repo_slug


def test_resolve_artifacts_root_handles_relative_and_absolute_paths(tmp_path):
    config = DevbossConfig()
    config.artifacts.root_dir = "runs"

    assert resolve_artifacts_root(config, tmp_path) == tmp_path / "runs"

    absolute_root = tmp_path / "absolute-artifacts"
    config.artifacts.root_dir = str(absolute_root)

    assert resolve_artifacts_root(config, tmp_path) == absolute_root


def test_report_path_uses_repo_slug_and_run_id(tmp_path):
    config = DevbossConfig()
    config.artifacts.root_dir = "runs"
    repo = tmp_path / "repo with spaces"
    repo.mkdir()

    path = report_path(config, repo, "run-1", tmp_path)

    assert path == tmp_path / "runs" / repo_slug(repo) / "run-1" / "report.md"


def test_find_latest_report_returns_newest_report(tmp_path):
    config = DevbossConfig()
    config.artifacts.root_dir = "runs"
    repo = tmp_path / "repo"
    repo.mkdir()
    root = tmp_path / "runs" / repo_slug(repo)
    older = root / "2026-01-01" / "report.md"
    newer = root / "2026-01-02" / "report.md"
    older.parent.mkdir(parents=True)
    newer.parent.mkdir(parents=True)
    older.write_text("old\n", encoding="utf-8")
    newer.write_text("new\n", encoding="utf-8")
    os.utime(older, (100, 100))
    os.utime(newer, (200, 200))

    assert find_latest_report(config, repo, tmp_path) == newer


def test_find_latest_report_returns_none_when_missing(tmp_path):
    config = DevbossConfig()
    config.artifacts.root_dir = "runs"
    repo = tmp_path / "repo"
    repo.mkdir()

    assert find_latest_report(config, repo, tmp_path) is None
