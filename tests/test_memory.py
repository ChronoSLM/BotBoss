from pathlib import Path

from typer.testing import CliRunner

from devboss.cli import app
from devboss.config import MemoryConfig
from devboss.prompts import build_antigravity_implement_prompt, build_codex_review_prompt
from devboss.tools.memory import (
    append_memory_note,
    init_memory,
    load_relevant_memory,
    project_memory_path,
    repo_slug,
    write_run_summary,
)
from devboss.tools.redaction import redact_sensitive_text

runner = CliRunner()


def test_memory_init_creates_structure(tmp_path):
    config = MemoryConfig(root_dir="memory root")

    root = init_memory(config, tmp_path)

    assert root == tmp_path / "memory root"
    assert (root / "MEMORY.md").exists()
    assert (root / "decisions.md").exists()
    assert (root / "projects").is_dir()
    assert (root / "runs").is_dir()


def test_memory_disabled_returns_none(tmp_path):
    config = MemoryConfig(enabled=False, root_dir="memory")

    assert load_relevant_memory(config, tmp_path / "repo", tmp_path) is None


def test_redaction_masks_common_secret_lines_and_tokens():
    api_key = "sk-" + "example-value"
    token = "sk-" + "1234567890abcdef1234567890abcdef"
    text = f"""
OPENAI_API_KEY={api_key}
password: hunter2
normal line with {token}
"""

    redacted = redact_sensitive_text(text)

    assert api_key not in redacted
    assert "hunter2" not in redacted
    assert token not in redacted
    assert "[REDACTED" in redacted


def test_global_decision_and_project_memory_are_loaded(tmp_path):
    repo = tmp_path / "My Repo"
    repo.mkdir()
    config = MemoryConfig(root_dir="memory")
    root = init_memory(config, tmp_path)
    (root / "MEMORY.md").write_text("Global rule", encoding="utf-8")
    (root / "decisions.md").write_text("Use Codex stdin", encoding="utf-8")
    project_path = project_memory_path(config, repo, tmp_path)
    project_path.write_text("Project convention", encoding="utf-8")

    memory = load_relevant_memory(config, repo, tmp_path)

    assert "Global rule" in memory
    assert "Use Codex stdin" in memory
    assert "Project convention" in memory


def test_project_memory_is_specific_to_repo_slug(tmp_path):
    repo = tmp_path / "Repo One"
    other_repo = tmp_path / "Repo Two"
    repo.mkdir()
    other_repo.mkdir()
    config = MemoryConfig(root_dir="memory")
    init_memory(config, tmp_path)
    project_memory_path(config, repo, tmp_path).write_text("Only repo one", encoding="utf-8")

    memory = load_relevant_memory(config, other_repo, tmp_path)

    assert "Only repo one" not in memory


def test_memory_truncates_to_max_chars(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    config = MemoryConfig(root_dir="memory", max_memory_chars=80)
    root = init_memory(config, tmp_path)
    (root / "MEMORY.md").write_text("A" * 1000, encoding="utf-8")

    memory = load_relevant_memory(config, repo, tmp_path)

    assert len(memory) <= 120
    assert "truncated" in memory.lower()


def test_memory_block_is_added_to_prompts_when_provided(tmp_path):
    prompt = build_antigravity_implement_prompt(
        "task",
        tmp_path,
        memory_text="Remember narrow diffs.",
    )
    review_prompt = build_codex_review_prompt(
        "task",
        "diff",
        "file.py",
        "checks",
        memory_text="Codex stays read-only.",
    )

    assert "## Relevant Devboss Memory" in prompt
    assert "<memory>\nRemember narrow diffs.\n</memory>" in prompt
    assert "Current task instructions, safety rules" in prompt
    assert "## Relevant Devboss Memory" in review_prompt
    assert "<memory>\nCodex stays read-only.\n</memory>" in review_prompt


def test_prompt_without_memory_is_unchanged(tmp_path):
    prompt = build_antigravity_implement_prompt("task", tmp_path)

    assert "## Relevant Devboss Memory" not in prompt


def test_run_summary_is_safe_and_omits_diff(tmp_path):
    config = MemoryConfig(root_dir="memory")
    api_key = "sk-" + "example-value"
    secret_diff = f"- OPENAI_API_KEY={api_key}"

    summary_path = write_run_summary(
        config,
        base_dir=tmp_path,
        run_id="run-1",
        task="Fix login",
        verdict="BLOCKED",
        summary="Protected files modified: ['.env']",
        changed_files=[".env", "app.py"],
        checks_summary="Command: test\nExit Code: 1\nStdout: " + secret_diff,
        codex_review=None,
    )

    text = summary_path.read_text(encoding="utf-8")
    assert "Fix login" in text
    assert ".env" in text
    assert api_key not in text
    assert secret_diff not in text
    assert "Full diff" not in text


def test_memory_paths_with_spaces_and_manual_project_note(tmp_path):
    repo = tmp_path / "Repo With Spaces"
    repo.mkdir()
    config = MemoryConfig(root_dir="memory root with spaces")

    append_memory_note(config, tmp_path, "Use small commits", repo=repo, project=True)

    project_text = project_memory_path(config, repo, tmp_path).read_text(encoding="utf-8")
    assert project_text
    assert repo_slug(repo).startswith("repo-with-spaces-")
    assert "Use small commits" in project_text


def test_memory_cli_init_and_add_project(tmp_path, monkeypatch):
    repo = tmp_path / "Repo CLI"
    repo.mkdir()
    monkeypatch.chdir(tmp_path)

    init_result = runner.invoke(app, ["memory", "init"])
    add_result = runner.invoke(app, ["memory", "add", "Project CLI note", "--project", "--repo", str(repo)])

    assert init_result.exit_code == 0
    assert add_result.exit_code == 0
    expected_path = Path("~/.devboss/memory").expanduser() / "projects" / f"{repo_slug(repo)}.md"
    assert "Project CLI note" in expected_path.read_text(encoding="utf-8")
